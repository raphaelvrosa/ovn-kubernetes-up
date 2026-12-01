# Pod Creation Workflow

> **Last Updated**: 2026-07-21
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document complete pod creation workflow from K8s API to OVN LSP
> **Validated Against**: KIND cluster (Kubernetes v1.35.0, OVS 3.6.2, OVN 26.03)

---

## Overview

Pod creation in OVN-Kubernetes involves multiple components working together:
1. **Kubelet** creates pod sandbox and calls CNI plugin
2. **CNI Server** (ovnkube-controller container) handles CNI ADD request
3. **Zone Controller** (ovnkube-controller container) watches Pod API and creates OVN resources
4. **ovn-controller** binds logical switch port to OVS port and signals readiness

**Key Outcome**: Pod gets network connectivity with allocated IP/MAC and connected to node switch.

---

## High-Level Flow

```
┌──────────┐      ┌─────────────┐      ┌─────────────────┐      ┌──────────┐
│          │      │             │      │                 │      │          │
│ Kubelet  │─────>│  CNI Plugin │─────>│ Zone Controller │─────>│   NBDB   │
│          │ ADD  │ (ovn-k8s-   │ Watch│ (ovnkube-       │ LSP  │          │
│          │      │  cni-overlay│ Pod  │  controller)    │Create│          │
└──────────┘      └──────┬──────┘      └─────────────────┘      └──────────┘
                         │                                             │
                         │ gRPC to                                     │
                         │ CNI server                                  │
                         ▼                                             ▼
                  ┌─────────────┐                              ┌─────────────┐
                  │ CNI Server  │     Create veth,             │             │
                  │ (ovnkube-   │     Setup netns,             │ ovn-northd  │
                  │  controller)│     Add to OVS               │             │
                  └──────┬──────┘                              └──────┬──────┘
                         │                                            │
                         ▼                                            ▼
                  ┌─────────────┐                              ┌─────────────┐
                  │             │         Bind LSP             │             │
                  │ OVS (br-int)│<────────────────────────────>│ ovn-        │
                  │             │    set ovn-installed=true     │ controller  │
                  └──────┬──────┘                              └──────┬──────┘
                         │                                            │
                         ▼                                            ▼
                  ┌─────────────┐                              ┌─────────────┐
                  │   Pod eth0  │                              │    SBDB     │
                  │  (netns)    │                              │ Port_Binding│
                  └─────────────┘                              └─────────────┘
```

---

## Detailed Workflow

### Phase 1: Pod Creation in Kubernetes

**Step 1.1**: User creates Pod manifest

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: workflow-test
  namespace: default
spec:
  containers:
  - name: test
    image: nicolaka/netshoot:latest
    command: ["sleep", "infinity"]
```

**Step 1.2**: API server validates and stores Pod

```bash
kubectl apply -f pod.yaml
# Pod is created in etcd with status Pending
```

**Step 1.3**: Scheduler assigns Pod to node

```bash
# Scheduler updates Pod with nodeName
kubectl get pod workflow-test -o yaml | grep nodeName
  nodeName: ovn-worker
```

### Phase 2: Zone Controller Watches Pod

**Step 2.1**: Zone controller receives Pod event

The zone controller (running in the `ovnkube-controller` container) watches for Pods
assigned to nodes in its zone:

```go
// go-controller/pkg/ovn/base_network_controller_pods.go
// WatchPods starts the watching of the Pod resource and calls back the appropriate handler logic
func (bnc *BaseNetworkController) WatchPods() error {
    if bnc.podHandler != nil {
        return nil
    }

    handler, err := bnc.retryPods.WatchResource()
    if err == nil {
        bnc.podHandler = handler
    }
    return err
}
```

Pod events are delivered through the retry framework; for a pod scheduled on a node in this
zone the add path ends in `addLogicalPortToNetwork`.

**Step 2.2**: Controller allocates IP and MAC

```go
// go-controller/pkg/ovn/base_network_controller_pods.go
func (bnc *BaseNetworkController) addLogicalPortToNetwork(ctx context.Context, pod *corev1.Pod, nadKey string,
    network *nadapi.NetworkSelectionElement, enable *bool) (ops []ovsdb.Operation,
    lsp *nbdb.LogicalSwitchPort, podAnnotation *util.PodAnnotation, newlyCreatedPort bool, err error) {
    // ... wait for the node's logical switch, look up an existing LSP for the pod

    // For the default network, allocatePodAnnotation allocates the IP from the
    // node subnet (e.g., 10.244.0.0/24 → 10.244.0.3), derives the MAC with
    // util.IPAddrToHWAddr (10.244.0.3 → 0a:58:0a:f4:00:03) unless a MAC was
    // requested, and writes the k8s.ovn.org/pod-networks annotation (Step 2.3)
    podAnnotation, annotationUpdated, err = bnc.allocatePodAnnotation(
        ctx, pod, existingLSP, podDesc, nadKey, network, networkRole)
    // ... build the LSP (Step 2.4)
}
```

The MAC address is deterministically derived from the IP: `0a:58` prefix followed by each
IP octet converted to hex (`10→0a`, `244→f4`, `0→00`, `3→03`).

**Step 2.3**: Controller annotates Pod with network info

The controller sets the `k8s.ovn.org/pod-networks` annotation. This annotation includes
the `routes` array specifying all routes to be installed in the pod, and a `role` field
indicating the network role:

```yaml
annotations:
  k8s.ovn.org/pod-networks: |
    {
      "default": {
        "ip_addresses": ["10.244.0.3/24"],
        "mac_address": "0a:58:0a:f4:00:03",
        "gateway_ips": ["10.244.0.1"],
        "routes": [
          {"dest": "10.244.0.0/16", "nextHop": "10.244.0.1"},
          {"dest": "10.96.0.0/16", "nextHop": "10.244.0.1"},
          {"dest": "169.254.0.5/32", "nextHop": "10.244.0.1"},
          {"dest": "100.64.0.0/16", "nextHop": "10.244.0.1"}
        ],
        "ip_address": "10.244.0.3/24",
        "gateway_ip": "10.244.0.1",
        "role": "primary"
      }
    }
```

> **Validated** (KIND cluster, pod `workflow-test` on `ovn-worker`):
> - `ip_addresses`: `["10.244.0.3/24"]` (from node subnet 10.244.0.0/24)
> - `mac_address`: `0a:58:0a:f4:00:03` (derived from IP)
> - `gateway_ips`: `["10.244.0.1"]` (node switch router port)
> - `routes`: 4 explicit routes for pod CIDR, service CIDR, masquerade IP, and join subnet
> - `role`: `"primary"` (default network)

**Step 2.4**: Controller creates Logical Switch Port in NBDB

All of the following is set in `addLogicalPortToNetwork`
(`go-controller/pkg/ovn/base_network_controller_pods.go`), in this order:

```go
// only for a new LSP, or an existing one that already had the option
lsp.Options["iface-id-ver"] = string(pod.UID)

// unless config.Kubernetes.DisableRequestedChassis is set;
// chassisID comes from the node's chassis ID annotation
lsp.Options[libovsdbops.RequestedChassis] = chassisID

lsp.ExternalIDs = map[string]string{"namespace": pod.Namespace, "pod": "true"}
```

The controller creates the LSP on the node's logical switch with:
- **addresses**: MAC and IP pair
- **port_security**: same MAC and IP pair (enforces anti-spoofing)
- **external_ids**: `namespace=<ns>` and `pod="true"` (for the default network)
- **options**: `iface-id-ver=<pod-UID>` (stale port detection) and `requested-chassis=<chassis-UUID>` (pin to node)

**NBDB State After LSP Creation**:

```bash
$ ovn-nbctl list logical_switch_port default_workflow-test
_uuid               : <uuid>
addresses           : ["0a:58:0a:f4:00:03 10.244.0.3"]
enabled             : []
external_ids        : {namespace=default, pod="true"}
name                : "default_workflow-test"
options             : {iface-id-ver="69611cd1-cfcd-414f-afea-5669dc947fb1",
                       requested-chassis="636c9bc8-453a-4c6b-9404-201d034700dc"}
port_security       : ["0a:58:0a:f4:00:03 10.244.0.3"]
type                : ""
up                  : false
```

> **Validated** (KIND cluster):
> - `external_ids` contains `namespace=default` and `pod="true"` (not `k8s.ovn.org/*` keys)
> - `options` contains `iface-id-ver` (pod UID) and `requested-chassis` (node chassis UUID)
> - `enabled` is `[]` (empty list, not `true`) — OVN treats empty as implicitly enabled
> - `up: false` initially because OVS port is not yet bound

**LSP Naming Convention**: `<namespace>_<pod-name>` (e.g., `default_workflow-test`).

### Phase 3: Kubelet Creates Pod Sandbox

**Step 3.1**: Kubelet calls CRI to create pod sandbox

```bash
# Kubelet invokes container runtime (e.g., containerd)
crictl runp pod-sandbox.json
```

**Step 3.2**: Container runtime creates network namespace

```bash
# CRI creates a netns for the pod
# Example netns path (KIND cluster):
# /var/run/netns/cni-af6d247d-b9ae-2f00-a37c-3ba4f0e6dd4b
```

### Phase 4: CNI Plugin Invocation

**Step 4.1**: Kubelet calls CNI plugin (ovn-k8s-cni-overlay)

The CNI configuration on disk determines which plugin binary to invoke:

```json
{
  "cniVersion": "1.1.0",
  "name": "ovn-kubernetes",
  "type": "ovn-k8s-cni-overlay",
  "ipam": {},
  "dns": {}
}
```

> **Validated** (KIND cluster): CNI spec version is `1.1.0` (CNI specification 1.1).

Kubelet invokes the CNI binary with environment variables:

```bash
CNI_COMMAND=ADD \
CNI_CONTAINERID=<container-id> \
CNI_NETNS=/var/run/netns/cni-af6d247d-b9ae-2f00-a37c-3ba4f0e6dd4b \
CNI_IFNAME=eth0 \
CNI_PATH=/opt/cni/bin \
/opt/cni/bin/ovn-k8s-cni-overlay
```

**Step 4.2**: CNI plugin sends request to CNI Server

The CNI plugin binary is a lightweight shim that forwards requests to the CNI server
running inside the `ovnkube-controller` container via a Unix socket:

```go
// go-controller/cmd/ovn-k8s-cni-overlay/ovn-k8s-cni-overlay.go
// Connects to CNI server socket

// go-controller/pkg/cni/types.go
const ServerRunDir string = "/var/run/ovn-kubernetes/cni/"
const serverSocketName string = "ovn-cni-server.sock"
const serverSocketPath string = ServerRunDir + "/" + serverSocketName
```

**Step 4.3**: CNI Server retrieves Pod annotations and configures interface

```go
// go-controller/pkg/cni/cni.go
func (pr *PodRequest) cmdAdd(kubeAuth *KubeAPIAuth, clientset *ClientSet, ovsClient client.Client) (*Response, error) {
    // ... look up the pod (UID-aware) and resolve the NAD key

    // Wait for the pod-networks annotation and get the IP address and MAC address of the pod
    pod, annotations, podNADAnnotation, err := getPodWithAnnotations(
        pr.ctx, clientset, namespace, podName, pr.nadKey, pr.PodUID, true, annotCondFn)
    // ...

    // Build interface info from pod annotation
    podInterfaceInfo, err := pr.buildPodInterfaceInfo(annotations, podNADAnnotation, netdevName)
    // ...

    // Configure the interface (veth, netns, OVS); skipped in unprivileged mode,
    // where the shim does it from the returned PodInterfaceInfo
    response.Result, err = getCNIResult(pr, ovsClient, clientset, podInterfaceInfo)
    // ...
}

func getCNIResult(pr *PodRequest, ovsClient client.Client, getter PodInfoGetter, podInterfaceInfo *PodInterfaceInfo) (*current.Result, error) {
    // ConfigureInterface: creates veth, moves to netns, adds to OVS
    interfacesArray, err := podRequestInterfaceOps.ConfigureInterface(pr, ovsClient, getter, podInterfaceInfo)
    // ... builds CNI result with IPs and gateway
}
```

### Phase 5: Network Namespace Setup

**Step 5.1**: CNI Server creates veth pair

The host end of the veth pair uses the first 15 characters of the pod's sandbox ID as the
interface name (OVS interface names are limited to 15 characters):

```bash
# Example: sandbox ID 12939f8d3d906f0675c2d7a8733a4c0fe8ec128ca5506f329ffb91987e544369
# Host veth name: 12939f8d3d906f0  (first 15 chars)
ip link add 12939f8d3d906f0 type veth peer name eth0
```

> **Validated** (KIND cluster): OVS interface name is `12939f8d3d906f0` (truncated sandbox ID),
> not a `veth*` pattern.

**Step 5.2**: Move pod end to pod netns

```bash
# Move eth0 to pod's network namespace
ip link set eth0 netns /var/run/netns/cni-af6d247d-b9ae-2f00-a37c-3ba4f0e6dd4b

# Set eth0 up in pod netns
ip netns exec <pod-netns> ip link set eth0 up

# Set MAC address
ip netns exec <pod-netns> ip link set eth0 address 0a:58:0a:f4:00:03
```

**Step 5.3**: Configure IP and routes in pod netns

The CNI server configures the pod's IP address and installs all routes from the
`k8s.ovn.org/pod-networks` annotation:

```bash
# Assign IP address to eth0 in pod netns
ip addr add 10.244.0.3/24 dev eth0

# Default route via gateway
ip route add default via 10.244.0.1 dev eth0

# Pod CIDR route (cross-node pod traffic)
ip route add 10.244.0.0/16 via 10.244.0.1 dev eth0

# Service CIDR route
ip route add 10.96.0.0/16 via 10.244.0.1 dev eth0

# Masquerade IP route (for SNAT return traffic)
ip route add 169.254.0.5 via 10.244.0.1 dev eth0

# Join subnet route (for inter-node transit)
ip route add 100.64.0.0/16 via 10.244.0.1 dev eth0
```

**Pod Network Configuration** (inside pod):

```bash
(pod)$ ip addr show eth0
2: eth0@if10: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400 qdisc noqueue state UP
    link/ether 0a:58:0a:f4:00:03 brd ff:ff:ff:ff:ff:ff link-netnsid 0
    inet 10.244.0.3/24 brd 10.244.0.255 scope global eth0
       valid_lft forever preferred_lft forever

(pod)$ ip route
default via 10.244.0.1 dev eth0
10.96.0.0/16 via 10.244.0.1 dev eth0
10.244.0.0/24 dev eth0 proto kernel scope link src 10.244.0.3
10.244.0.0/16 via 10.244.0.1 dev eth0
100.64.0.0/16 via 10.244.0.1 dev eth0
169.254.0.5 via 10.244.0.1 dev eth0
```

> **Validated** (KIND cluster):
> - MTU is `1400` (Geneve encapsulation overhead subtracted from 1500)
> - 6 routes total: default, pod CIDR, service CIDR, masquerade IP, join subnet, plus kernel route
> - No static ARP entry for gateway — ARP is dynamically resolved via OVN's router port
>   (the gateway MAC `0a:58:0a:f4:00:01` is learned normally, shown as `REACHABLE` not `PERMANENT`)

**Step 5.4**: Attach host veth end to OVS br-int

The CNI server adds the host-side veth to br-int and sets external_ids for OVN port binding
and CNI readiness tracking:

```go
// go-controller/pkg/cni/helper_linux.go
func ConfigureOVS(ctx context.Context, ovsClient client.Client, namespace, podName, podIfName, hostIfaceName string,
    ifInfo *PodInterfaceInfo, sandboxID, deviceID string, isVFIO bool, getter PodInfoGetter) error {

    ifaceID := util.GetIfaceId(namespace, podName)
    // ...
    initialPodUID := ifInfo.PodUID
    // ... remove stale OVS ports that carry the same iface-id (deleteStalePodPorts)

    // Add the new sandbox's OVS port, tag the port as transient so stale
    // pod ports are scrubbed on hard reboot
    extIDs := map[string]string{
        "attached_mac": ifInfo.MAC.String(),
        "iface-id":     ifaceID,
        "iface-id-ver": initialPodUID,
        "sandbox":      sandboxID,
    }
    // ... also sets pod-if-name and ip_addresses (plus network/NAD IDs for UDNs)

    if err := addOrUpdatePodPort(ovsClient, hostIfaceName, extIDs, useDPDK, ifInfo.MTU, stripDefaultNetIDs); err != nil {
        return err
    }
    // ... apply pod bandwidth limits, then wait for ovn-installed (Step 6.4)
}
```

**OVS Interface Configuration**:

```bash
$ ovs-vsctl list interface 12939f8d3d906f0
name            : "12939f8d3d906f0"
type            : ""
ofport          : 5
mtu             : 1400
link_state      : up
status          : {driver_name=veth, driver_version="1.0"}
external_ids    : {
    attached_mac="0a:58:0a:f4:00:03",
    iface-id="default_workflow-test",
    iface-id-ver="69611cd1-cfcd-414f-afea-5669dc947fb1",
    ip_addresses="10.244.0.3/24",
    ovn-installed="true",
    ovn-installed-ts="1784626958272",
    pod-if-name="eth0",
    sandbox="12939f8d3d906f0675c2d7a8733a4c0fe8ec128ca5506f329ffb91987e544369"
}
```

> **Validated** (KIND cluster):
> - Interface `type` is `""` (empty, standard veth) — not `"internal"`
> - `external_ids` contains 8 fields:
>   - `attached_mac`: pod MAC address
>   - `iface-id`: LSP name (`<namespace>_<pod-name>`) — the key that links OVS to OVN
>   - `iface-id-ver`: pod UID — used for stale port detection
>   - `ip_addresses`: pod IP with CIDR notation
>   - `ovn-installed`: set to `"true"` by ovn-controller after port binding completes
>   - `ovn-installed-ts`: timestamp (epoch ms) when ovn-controller set ovn-installed
>   - `pod-if-name`: the interface name inside the pod (`eth0`)
>   - `sandbox`: full container sandbox ID

### Phase 6: OVN Port Binding

**Step 6.1**: ovn-controller detects OVS port with iface-id

The `ovn-controller` daemon (running in the `ovn-controller` container) continuously
monitors OVS for interfaces with `external_ids:iface-id`. When it detects
`iface-id=default_workflow-test`, it matches this to the LSP in NBDB.

**Step 6.2**: ovn-controller claims port in SBDB

ovn-controller updates the SBDB Port_Binding to claim the port for this node's chassis.
It also verifies `iface-id-ver` matches between the OVS interface and the LSP options
to prevent binding stale ports from previous pod incarnations.

**SBDB State After Binding**:

```bash
$ ovn-sbctl list port_binding default_workflow-test
_uuid               : <uuid>
chassis             : 789baf7d-f678-42aa-a0e4-b85427878d64
logical_port        : "default_workflow-test"
mac                 : ["0a:58:0a:f4:00:03 10.244.0.3"]
external_ids        : {namespace=default, pod="true"}
options             : {iface-id-ver="69611cd1-cfcd-414f-afea-5669dc947fb1",
                       requested-chassis="636c9bc8-453a-4c6b-9404-201d034700dc"}
port_security       : ["0a:58:0a:f4:00:03 10.244.0.3"]
requested_chassis   : 789baf7d-f678-42aa-a0e4-b85427878d64
tunnel_key          : 4
type                : ""
up                  : true
```

> **Validated** (KIND cluster):
> - `chassis` is populated with the node's chassis UUID
> - `requested_chassis` is set (from LSP `options:requested-chassis`, resolved to chassis UUID)
> - `external_ids` mirrors the NBDB LSP external_ids: `{namespace=default, pod="true"}`
> - `options` mirrors the NBDB LSP options: `iface-id-ver` and `requested-chassis`
> - `tunnel_key: 4` — unique datapath-local identifier for this port
> - `up: true` after binding

**Step 6.3**: ovn-controller signals readiness and programs flows

After binding, ovn-controller does two things:

1. **Sets `ovn-installed=true`** on the OVS interface's `external_ids` — this signals to the
   CNI server (which is polling this field) that port binding is complete and the pod's
   network is ready.

2. **Programs OpenFlow rules** in br-int for this port:

```bash
$ ovs-ofctl dump-flows br-int | grep "in_port=5"
# table=0: classify incoming traffic from pod port
actions=load:0x14->NXM_NX_REG13[0..15],load:0x3->NXM_NX_REG11[],
        load:0x6->NXM_NX_REG12[],load:0x3->OXM_OF_METADATA[],
        load:0x4->NXM_NX_REG14[],load:0->NXM_NX_REG13[16..31],
        resubmit(,8)
```

The OpenFlow entry loads OVN-internal registers (datapath metadata, logical port numbers)
and resubmits to table 8 for further pipeline processing.

**Step 6.4**: CNI Server detects ovn-installed

The CNI server polls the OVS interface's `external_ids:ovn-installed` field. Once it
reads `"true"`, the CNI ADD operation is complete:

```go
// go-controller/pkg/cni/ovs.go (waitForPodInterface, called from ConfigureOVS)
columns := []string{"external-ids:iface-id", "external-ids:ovn-installed"}
// Polls until ovn-installed=true or timeout
```

### Phase 7: NBDB Update (LSP Status)

**Step 7.1**: ovn-controller updates LSP status in NBDB

After port binding, ovn-controller (via the SBDB) updates the NBDB LSP `up` field:

**NBDB LSP After Full Setup**:

```bash
$ ovn-nbctl list logical_switch_port default_workflow-test
_uuid               : <uuid>
addresses           : ["0a:58:0a:f4:00:03 10.244.0.3"]
enabled             : []
external_ids        : {namespace=default, pod="true"}
name                : "default_workflow-test"
options             : {iface-id-ver="69611cd1-cfcd-414f-afea-5669dc947fb1",
                       requested-chassis="636c9bc8-453a-4c6b-9404-201d034700dc"}
port_security       : ["0a:58:0a:f4:00:03 10.244.0.3"]
up                  : true        # ← Changed from false to true
```

### Phase 8: Pod Becomes Running

**Step 8.1**: CNI Server returns success to Kubelet

Once `ovn-installed=true` is detected, the CNI server returns a CNI result. The result
follows the CNI 1.1.0 specification:

```json
{
  "cniVersion": "1.1.0",
  "interfaces": [
    {
      "name": "eth0",
      "mac": "0a:58:0a:f4:00:03",
      "sandbox": "/var/run/netns/cni-af6d247d-b9ae-2f00-a37c-3ba4f0e6dd4b"
    }
  ],
  "ips": [
    {
      "interface": 1,
      "address": "10.244.0.3/24",
      "gateway": "10.244.0.1"
    }
  ]
}
```

Kubelet then records the CNI result as a pod annotation:

```yaml
annotations:
  k8s.v1.cni.cncf.io/network-status: |
    [{
      "name": "ovn-kubernetes",
      "interface": "eth0",
      "ips": ["10.244.0.3"],
      "mac": "0a:58:0a:f4:00:03",
      "default": true,
      "dns": {}
    }]
```

**Step 8.2**: Kubelet starts container

```bash
# Container runtime starts the actual container in the prepared netns
crictl start <container-id>
```

**Step 8.3**: Pod status becomes Running

```bash
$ kubectl get pod workflow-test -o wide
NAME            READY   STATUS    RESTARTS   AGE   IP           NODE
workflow-test   1/1     Running   0          30s   10.244.0.3   ovn-worker
```

---

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant K8s API Server
    participant Zone Controller
    participant NBDB
    participant Kubelet
    participant CNI Plugin
    participant CNI Server
    participant OVS
    participant ovn-controller
    participant SBDB

    K8s API Server->>Zone Controller: Pod created (Watch event)
    Zone Controller->>Zone Controller: Allocate IP: 10.244.0.3
    Zone Controller->>Zone Controller: Derive MAC: 0a:58:0a:f4:00:03
    Zone Controller->>K8s API Server: Annotate Pod (k8s.ovn.org/pod-networks)
    Zone Controller->>NBDB: Create LSP (default_workflow-test)
    Note over NBDB: LSP up=false, options={iface-id-ver, requested-chassis}

    K8s API Server->>Kubelet: Schedule Pod to ovn-worker
    Kubelet->>Kubelet: Create pod sandbox (netns)
    Kubelet->>CNI Plugin: CNI ADD request
    CNI Plugin->>CNI Server: Forward via Unix socket
    CNI Server->>K8s API Server: Get Pod annotations
    K8s API Server-->>CNI Server: Return annotation (IP, MAC, routes)

    CNI Server->>CNI Server: Create veth pair
    CNI Server->>CNI Server: Move eth0 to pod netns
    CNI Server->>CNI Server: Configure IP + 6 routes in pod netns
    CNI Server->>OVS: Add veth to br-int with external_ids
    Note over OVS: iface-id, iface-id-ver, sandbox, attached_mac, ip_addresses, pod-if-name

    ovn-controller->>OVS: Detect new port (iface-id match)
    ovn-controller->>SBDB: Claim port (set chassis)
    SBDB-->>ovn-controller: Port bound (up=true)
    ovn-controller->>OVS: Program OpenFlow rules
    ovn-controller->>OVS: Set ovn-installed=true

    CNI Server->>CNI Server: Poll ovn-installed=true (detected)
    CNI Server-->>CNI Plugin: CNI result (IP, MAC, interface)
    CNI Plugin-->>Kubelet: CNI ADD success

    Kubelet->>Kubelet: Start container
    Kubelet->>K8s API Server: Update Pod status (Running)
```

---

## Key Identifiers and Cross-References

The pod creation workflow uses several identifiers that link entities across subsystems:

| Identifier | Where Set | Where Used | Purpose |
|-----------|-----------|------------|---------|
| `iface-id` | OVS Interface external_ids | ovn-controller | Links OVS port to NBDB LSP |
| `iface-id-ver` | NBDB LSP options + OVS external_ids | ovn-controller | Stale port detection (pod UID) |
| `requested-chassis` | NBDB LSP options | ovn-controller | Pin LSP to specific node |
| `sandbox` | OVS Interface external_ids | CNI server | Track container sandbox |
| `ovn-installed` | OVS Interface external_ids | CNI server | Readiness signal |
| `attached_mac` | OVS Interface external_ids | CNI server | Pod MAC tracking |
| `pod-if-name` | OVS Interface external_ids | CNI server | Identify interface by NAD |
| `tunnel_key` | SBDB Port_Binding | ovn-controller | Datapath-local port number |

---

## Verification Commands

### Verify Pod Network Setup

```bash
# 1. Check Pod IP allocation (annotation)
kubectl get pod workflow-test -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}' | jq .

# 2. Check LSP in NBDB
kubectl exec -n ovn-kubernetes ovnkube-node-<id> -c nb-ovsdb -- \
  ovn-nbctl list logical_switch_port default_workflow-test

# 3. Check OVS interface and external_ids
kubectl exec -n ovn-kubernetes ovnkube-node-<id> -c ovn-controller -- \
  ovs-vsctl list interface <iface-name>

# 4. Check port binding in SBDB
kubectl exec -n ovn-kubernetes ovnkube-node-<id> -c sb-ovsdb -- \
  ovn-sbctl list port_binding default_workflow-test

# 5. Check pod connectivity
kubectl exec workflow-test -- ping -c 1 10.244.0.1

# 6. Check CNI network-status annotation
kubectl get pod workflow-test -o jsonpath='{.metadata.annotations.k8s\.v1\.cni\.cncf\.io/network-status}' | jq .
```

> **Container names** in the ovnkube-node pod (KIND cluster):
> `nb-ovsdb`, `sb-ovsdb`, `ovn-northd`, `ovnkube-controller`, `ovn-controller`, `ovs-metrics-exporter`

### Debug Pod Network Issues

```bash
# Check ovnkube-controller logs (includes CNI server)
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller

# Check ovn-controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovn-controller

# Check OVS flows for pod port
kubectl exec -n ovn-kubernetes ovnkube-node-<id> -c ovn-controller -- \
  ovs-ofctl dump-flows br-int | grep in_port=<ofport>

# Verify pod netns (from node)
ip netns exec <pod-netns> ip addr
ip netns exec <pod-netns> ip route
ip netns exec <pod-netns> ip neigh
```

---

## Common Issues

### Issue 1: LSP Created but up=false

**Symptom**: Logical Switch Port in NBDB shows `up: false`

**Cause**: ovn-controller hasn't bound the port yet (OVS port missing or `iface-id` mismatch)

**Debug**:
```bash
# Check if OVS port has iface-id matching the LSP name
ovs-vsctl get interface <iface> external_ids:iface-id

# Check iface-id-ver matches between OVS and LSP
ovs-vsctl get interface <iface> external_ids:iface-id-ver
ovn-nbctl get logical_switch_port <lsp-name> options:iface-id-ver

# Check SBDB port_binding
ovn-sbctl list port_binding | grep <lsp-name>
```

**Resolution**: Usually self-heals once ovn-controller processes the port. If not, check
ovn-controller logs for binding errors.

### Issue 2: CNI Timeout (ovn-installed never set)

**Symptom**: Pod stuck in `ContainerCreating`, CNI logs show "waiting for OVS port binding (ovn-installed)"

**Cause**: ovn-controller cannot bind the port — NBDB LSP may not exist yet, or there is
an `iface-id-ver` mismatch between the OVS interface and the LSP options.

**Debug**:
```bash
# Check if LSP exists in NBDB
ovn-nbctl find logical_switch_port name=<namespace>_<pod>

# Check if ovn-installed is set on OVS interface
ovs-vsctl get interface <iface> external_ids:ovn-installed

# Check ovn-controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovn-controller | grep <pod-name>
```

### Issue 3: IP Allocation Failure

**Symptom**: Pod stuck in ContainerCreating, no `k8s.ovn.org/pod-networks` annotation

**Cause**: Zone controller IPAM exhausted or not running

**Debug**:
```bash
# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep IPAM

# Check node subnet allocation
kubectl get node <node> -o yaml | grep "k8s.ovn.org/node-subnets"
```

**Resolution**: Ensure ovnkube-controller is running and node has an allocated subnet.

---

## See Also

- [Pod Deletion](pod-deletion.md) - Cleanup workflow (LSP removal, OVS port cleanup)
- [Gateway Modes](../../architecture/gateway-modes.md) - North-south traffic after pod creation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial pod creation workflow |
| 2.0 | 2026-07-21 | Documentation Team | Validated against KIND cluster; fixed external_ids, options, OVS interface details, routes, CNI version, source paths, container names, ARP behavior |

<!-- code-validated: d1130b92a 2026-12-01 -->
