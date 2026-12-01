# Pod Creation Workflow

How a pod on the default network gets its networking, from scheduling to a
bound OVS port, in the default interconnect deployment (one zone per node).

The upstream design page
[Pod Creation Workflow](../../design/pod-creation-workflow.md) is the
authoritative description, including the end-to-end timeline diagram and
failure modes. This page is a condensed walk through the same path with the
code entry points and the commands to observe each step.

Addresses and outputs are examples from a KIND cluster (pod `workflow-test`
in namespace `default` on node `ovn-worker`, node subnet `10.244.0.0/24`).

---

## Overview

Pod networking is two loosely coupled halves that both run in the
`ovnkube-controller` container of the `ovnkube-node` pod on the pod's node:

1. **Control plane** – the network controller watches pods, allocates the
   IP and MAC, writes the `k8s.ovn.org/pod-networks` annotation and creates
   the logical switch port (LSP) in the node's NBDB.
2. **CNI ADD** – the container runtime runs the `ovn-k8s-cni-overlay` shim,
   which forwards the request to the CNI server. The CNI server waits for
   the annotation, plumbs the interface and waits for `ovn-controller` to
   bind the port.

The annotation is the hand-off between the two. The halves are triggered
independently (pod scheduled / sandbox created) and may start in either
order.

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant OC as network controller (ovnkube-controller)
    participant NB as NBDB
    participant RT as container runtime
    participant SH as ovn-k8s-cni-overlay (shim)
    participant CS as CNI server (ovnkube-controller)
    participant OVS as OVS br-int
    participant CTL as ovn-controller

    API->>OC: Pod scheduled on this node
    OC->>OC: allocate IP, derive MAC
    OC->>API: annotate pod k8s.ovn.org/pod-networks
    OC->>NB: create LSP (namespace_pod)
    RT->>SH: CNI ADD
    SH->>CS: HTTP POST over Unix socket
    CS->>CS: wait for pod annotation
    CS->>CS: create veth, configure pod netns
    CS->>OVS: add port with external_ids (iface-id, iface-id-ver, ...)
    NB-->>CTL: LSP reaches SBDB via ovn-northd
    CTL->>OVS: claim port, install flows, set ovn-installed=true
    CS->>CS: observe ovn-installed=true
    CS-->>SH: CNI result
    SH-->>RT: CNI result
```

---

## Phase 1: Control plane

Code: `go-controller/pkg/ovn/ovn.go`, `go-controller/pkg/ovn/pods.go`,
`go-controller/pkg/ovn/base_network_controller_pods.go`. See also
[Default Network Controller](../../controllers/ovn-controller/default-network-controller.md).

### Pod event

Pods are watched through the retry framework (`BaseNetworkController.WatchPods`).
`DefaultNetworkController.ensurePod` ignores pods that are not scheduled
yet; when the scheduler sets `spec.nodeName` the update triggers the port
setup. Only the controller of the pod's own node creates the port
(`ensureLocalZonePod` → `addLogicalPort`); controllers on other nodes treat
the pod as remote. Host-network pods get no logical switch port.

### IP, MAC and annotation

`addLogicalPort` calls `addLogicalPortToNetwork`, which waits for the node's
logical switch and then calls `allocatePodAnnotation`. That allocates the
addresses (see [IPAM Flow](ipam-flow.md)), adds gateways and routes, and
writes the pod annotation:

```json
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

The routes cover the cluster subnets, the service CIDR, the service hairpin
masquerade IP and the join subnet, all via the node switch gateway
(`AddRoutesGatewayIP` in `go-controller/pkg/allocator/pod/pod_annotation.go`).

### Logical switch port

`addLogicalPortToNetwork` builds the LSP and `addLogicalPort` commits it in
one NBDB transaction together with the namespace port group membership:

| LSP field | Value |
|-----------|-------|
| `name` | `<namespace>_<pod>` |
| switch | the node's logical switch, named after the node |
| `addresses` | `"<mac> <ip> [<ip>]"` |
| `port_security` | same as `addresses` |
| `external_ids` | `namespace=<namespace>`, `pod=true` |
| `options:iface-id-ver` | pod UID |
| `options:requested-chassis` | the node's chassis ID from the node annotation `k8s.ovn.org/node-chassis-id` (not set when `config.Kubernetes.DisableRequestedChassis` is true) |

```bash
$ ovn-nbctl list logical_switch_port default_workflow-test
addresses           : ["0a:58:0a:f4:00:03 10.244.0.3"]
external_ids        : {namespace=default, pod="true"}
name                : "default_workflow-test"
options             : {iface-id-ver="69611cd1-cfcd-414f-afea-5669dc947fb1",
                       requested-chassis="636c9bc8-453a-4c6b-9404-201d034700dc"}
port_security       : ["0a:58:0a:f4:00:03 10.244.0.3"]
up                  : false
```

`up` stays `false` until `ovn-controller` binds the port in Phase 2.

Other objects are added in the same pod add depending on configuration, for
example a per-pod SNAT on the gateway router when
`config.Gateway.DisableSNATMultipleGWs` is set, and DHCP options for
live-migratable (KubeVirt) pods.

---

## Phase 2: CNI ADD

Code: `go-controller/pkg/cni`. The interface work is described step by step
in [Network Attachment Process](network-attachment.md).

### Shim

`ovnkube-controller` writes the CNI configuration `10-ovn-kubernetes.conf`
(network name `ovn-kubernetes`, type `ovn-k8s-cni-overlay`, `cniVersion`
`1.1.0`) into the CNI configuration directory (`WriteCNIConfig` in
`go-controller/pkg/config/cni.go`). The container runtime (directly or
through Multus) executes the `ovn-k8s-cni-overlay` binary with the usual
`CNI_COMMAND`, `CNI_CONTAINERID`, `CNI_NETNS`, `CNI_IFNAME` environment.

The binary is a shim (`Plugin.CmdAdd` in `go-controller/pkg/cni/cnishim.go`).
It packs its environment and stdin configuration into a JSON request and
POSTs it over HTTP to the CNI server's Unix socket
`/var/run/ovn-kubernetes/cni/ovn-cni-server.sock`.

### CNI server

The CNI server is started by the node network controller inside
`ovnkube-controller` (`cni.NewCNIServer` in
`go-controller/pkg/node/default_node_network_controller.go`). Each request is
handled with a two-minute deadline (`handleCNIRequest` in
`go-controller/pkg/cni/cniserver.go`). `PodRequest.cmdAdd`
(`go-controller/pkg/cni/cni.go`):

1. Looks up the pod and checks its UID against the one in the request.
2. Waits for the `k8s.ovn.org/pod-networks` annotation
   (`getPodWithAnnotations`, polling every 200 ms until the deadline).
3. Builds a `PodInterfaceInfo` from the annotation.
4. Calls `getCNIResult` → `ConfigureInterface`, which creates the veth,
   configures the pod namespace, adds the OVS port and waits for
   `ovn-installed` (next section).

With `--unprivileged-mode` the server stops after step 3 and returns the
interface info; the shim then performs step 4 itself.

### OVS port and binding

`ConfigureOVS` (`go-controller/pkg/cni/helper_linux.go`) adds the host end
of the veth to `br-int`. The host interface is named after the first 15
characters of the sandbox ID. The interface `external_ids` it writes are:

| Key | Value | Used by |
|-----|-------|---------|
| `iface-id` | LSP name `<namespace>_<pod>` | `ovn-controller`, to bind the OVS port to the LSP |
| `iface-id-ver` | pod UID | `ovn-controller`, compared with the LSP `options:iface-id-ver` so a port of a previous pod with the same name is not bound |
| `attached_mac` | pod MAC | informational |
| `ip_addresses` | pod IPs with prefix length | informational |
| `sandbox` | sandbox ID | CNI DEL, to find the port again |
| `pod-if-name` | interface name in the pod (`eth0`) | CNI server, to tell several interfaces of one pod apart |

`ovn-northd` turns the LSP into a Port_Binding and logical flows in SBDB.
`ovn-controller` sees the OVS interface with a matching `iface-id`, claims
the Port_Binding for its chassis, installs the OpenFlow flows and then sets
`external_ids:ovn-installed=true` on the OVS interface. `waitForPodInterface`
(`go-controller/pkg/cni/ovs.go`) polls for that key every 200 ms; when it
appears CNI ADD returns. `ovn-northd` then reports the binding back as
`up: true` on the NBDB LSP.

```bash
$ ovs-vsctl --columns=name,external_ids list interface 12939f8d3d906f0
name                : "12939f8d3d906f0"
external_ids        : {attached_mac="0a:58:0a:f4:00:03", iface-id=default_workflow-test,
                       iface-id-ver="69611cd1-cfcd-414f-afea-5669dc947fb1",
                       ip_addresses="10.244.0.3/24", ovn-installed="true",
                       ovn-installed-ts="1784626958272", pod-if-name=eth0,
                       sandbox="12939f8d3d906f0675c2d7a8733a4c0fe8ec128ca5506f329ffb91987e544369"}

$ ovn-sbctl find port_binding logical_port=default_workflow-test
chassis             : 789baf7d-f678-42aa-a0e4-b85427878d64
logical_port        : "default_workflow-test"
mac                 : ["0a:58:0a:f4:00:03 10.244.0.3"]
up                  : true
```

### Result

`getCNIResult` returns both interfaces (host end and pod end) and one IP
entry per pod address with its gateway. See the example result in the
[design page](../../design/pod-creation-workflow.md#interface-plumbing). The
runtime then starts the containers.

---

## Verification Commands

`<ovnkube-node-pod>` is the `ovnkube-node` pod on the pod's node. Its
containers are `nb-ovsdb`, `sb-ovsdb`, `ovn-northd`, `ovnkube-controller`,
`ovn-controller` and `ovs-metrics-exporter`.

```bash
# 1. Annotation written by the controller
kubectl get pod workflow-test \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# 2. LSP in the node's NBDB
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl list logical_switch_port default_workflow-test

# 3. OVS interface and its external_ids
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- \
  ovs-vsctl --columns=name,ofport,external_ids find interface \
  external_ids:iface-id=default_workflow-test

# 4. Port binding in the node's SBDB
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl find port_binding logical_port=default_workflow-test

# 5. Controller and CNI server log for the pod
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep workflow-test

# 6. Binding log
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller | grep default_workflow-test
```

Latency of the two halves is exported as the histograms
`ovnkube_controller_pod_creation_latency_seconds` (scheduled → LSP
configured) and `ovnkube_node_cni_request_duration_seconds` (CNI server
request, labelled by command).

---

## Common Issues

### No pod annotation

**Symptom**: pod stays in `ContainerCreating`; the runtime reports a CNI
error containing `timed out waiting for annotations` after two minutes.

**Cause**: the controller has not written `k8s.ovn.org/pod-networks`:
`ovnkube-controller` on the node is not running or is backlogged, the node
has no logical switch yet (no `k8s.ovn.org/node-subnets` annotation), or the
node subnet is exhausted.

**Check**: the `ovnkube-controller` log for the pod (`addLogicalPort failed
for <namespace>/<pod>`), and the node's `k8s.ovn.org/node-subnets`
annotation. See [IPAM Flow](ipam-flow.md#subnet-exhaustion).

### Port not bound

**Symptom**: pod stays in `ContainerCreating`; the CNI error contains
`timed out waiting for OVS port binding (ovn-installed)`.

**Cause**: `ovn-controller` did not bind the port: the LSP is missing from
NBDB, `iface-id-ver` on the OVS interface differs from the LSP option, the
LSP's `requested-chassis` is another node, or `ovn-northd`/`ovn-controller`
are not running or not connected to SBDB.

**Check**:

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=name,options,up find logical_switch_port name=<namespace>_<pod>
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- \
  ovs-vsctl --columns=name,external_ids find interface external_ids:iface-id=<namespace>_<pod>
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller | grep <namespace>_<pod>
```

### Sandbox replaced

**Symptom**: CNI error `OVS sandbox port <name> is no longer active
(probably due to a subsequent CNI ADD)` or `pod OVN annotations changed`.

**Cause**: a newer sandbox for the same pod took over the `iface-id`, or the
pod was recreated with the same name. The older request is cancelled on
purpose; the newer one proceeds.

---

## See Also

- [Pod Creation Workflow (design)](../../design/pod-creation-workflow.md)
- [Network Attachment Process](network-attachment.md)
- [IPAM Flow](ipam-flow.md)
- [Pod Deletion Workflow](pod-deletion.md)
- [Gateway Modes (design)](../../design/gateway-modes.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
