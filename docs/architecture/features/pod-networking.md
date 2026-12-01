# Pod Networking

## Overview

Every pod that is not host-networked gets an address from the subnet of the
node it runs on, a logical switch port on that node's logical switch and an
interface plugged into `br-int`. Pods on the same node are switched locally;
pods on different nodes reach each other through the cluster router and the
transit switch over Geneve.

This page is an architectural summary of the cluster default network. Details
live in:

- step-by-step pod add sequence, annotation format and failure modes: [design/pod-creation-workflow.md](../../design/pod-creation-workflow.md)
- logical topology and naming: [Topology](../topology.md)
- node-side interfaces and rules: [Data Plane Implementation](../data-plane-implementation.md)
- controllers: [Default network controller](../../controllers/ovn-controller/default-network-controller.md), [Default node network controller](../../controllers/node/default-node-network-controller.md), [Default network cluster controller](../../controllers/cluster-manager/default-network-cluster.md)
- user-defined networks: [features/user-defined-networks](../../features/user-defined-networks/user-defined-networks.md), secondary attachments: [multi-homing](../../features/multiple-networks/multi-homing.md)

---

## Architecture

| Component | Role |
|-----------|------|
| `ovnkube-cluster-manager` | Allocates a subnet per node out of `--cluster-subnets` and writes it to the node annotation `k8s.ovn.org/node-subnets` |
| `ovnkube-controller`, zone part (per node) | For pods scheduled to its node: allocates pod IPs from the node subnet, writes the `k8s.ovn.org/pod-networks` pod annotation, creates the logical switch port |
| `ovnkube-controller`, CNI server (same process) | Serves CNI ADD/DEL from the `ovn-k8s-cni-overlay` shim over a Unix socket; creates the pod interface and the OVS port |
| `ovn-controller` | Binds the OVS port to the logical port and programs flows |

The control plane step and the CNI step are decoupled: CNI ADD waits for the
pod annotation, and the controller does not wait for CNI.

---

## IP Address Management (IPAM)

- `--cluster-subnets` entries have the form
  `<cidr>/<host subnet prefix length>`, e.g. `10.128.0.0/14/23`. For IPv4 the
  host prefix length defaults to 24 if omitted; for IPv6 it must be 64. There
  is no built-in default cluster subnet.
- In each node subnet the first address (`.1`) is the cluster router port
  `rtos-<node>` and the pods' default gateway
  (`util.GetNodeGatewayIfAddr()`); the second (`.2`) is the management port
  (`util.GetNodeManagementIfAddr()`). With hybrid overlay enabled a third
  address is reserved.
- Pod addresses are allocated by the `ovnkube-controller` of the pod's node
  from an in-memory allocator for the node switch; on restart it is rebuilt
  from the existing pod annotations.
- The pod MAC is derived from the first IP (`util.IPAddrToHWAddr()`), which
  gives the `0a:58:<ip bytes>` form.
- Dual-stack: with an IPv4 and an IPv6 cluster subnet each node gets one
  subnet per family and each pod one address per family; all objects below
  carry both.

The result is stored on the pod (example from the design page):

```yaml
annotations:
  k8s.ovn.org/pod-networks: |
    {"default": {"ip_addresses": ["10.244.0.3/24"], "mac_address": "0a:58:0a:f4:00:03",
                 "gateway_ips": ["10.244.0.1"], "routes": [...], "role": "primary"}}
```

---

## Pod Lifecycle and Networking

### Pod Startup

1. The pod is scheduled; the `ovnkube-controller` on that node allocates
   addresses, annotates the pod and, in one NBDB transaction, creates the
   logical switch port and adds it to the namespace port group. Controllers on
   other nodes do not create a port for it.
2. The container runtime calls the CNI shim, which forwards the request to
   the CNI server. The server waits for the annotation, creates the veth
   pair, configures addresses and routes in the pod, adds the host end to
   `br-int` with `external_ids:iface-id=<namespace>_<pod>`, and waits until
   `ovn-controller` reports the port as installed.
3. CNI returns the result to the runtime.

The logical switch port:

| Field | Value |
|-------|-------|
| `name` | `<namespace>_<pod>` |
| switch | `<node>` |
| `addresses`, `port_security` | pod MAC and IPs |
| `external_ids` | `namespace=<namespace>`, `pod=true` |
| `options` | `iface-id-ver=<pod UID>`, `requested-chassis=<node chassis ID>` |

### Pod Deletion

CNI DEL removes the OVS port and the interface; the controller deletes the
logical switch port and releases the addresses once the pod is completed or
deleted. The details, including address release timing, are in the design
page and on the default network controller page.

---

## Traffic Flows

| Case | Path |
|------|------|
| Same node | pod port → node switch `<node>` → pod port |
| Different nodes | node switch → `ovn_cluster_router` → `transit_switch` → Geneve tunnel between the node IPs → remote `transit_switch` → remote `ovn_cluster_router` → remote node switch |
| To a service | DNAT by the load balancers on the node switch, then one of the two cases above |
| To outside the cluster | depends on the gateway mode, see [Gateway Modes](../gateway-modes.md) |
| From the host | through the management port `ovn-k8s-mp0` |

Pod MTU defaults to 1400 (`--mtu`); the physical network has to carry the
Geneve overhead on top of that. Full packet walks:
[traffic flows](../../traffic-flows/index.md).

---

## Security Considerations

- Without any policy, all pods of the default network can reach each other.
  Isolation is added with [Network Policies](network-policies.md) or by
  placing namespaces in user-defined networks.
- Port security on the logical switch port restricts the pod to its allocated
  MAC and IP addresses.

---

## Troubleshooting

`<node>` is the node hosting the pod; OVN commands run in that node's
`ovnkube-node` pod.

```bash
# 1. did the controller process the pod?
kubectl get pod <pod> -n <namespace> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'
kubectl -n ovn-kubernetes logs <ovnkube-node-pod> -c ovnkube-controller | grep <namespace>/<pod>

# 2. logical port (container nb-ovsdb)
ovn-nbctl --columns=name,addresses,port_security,options,up find Logical_Switch_Port name=<namespace>_<pod>

# 3. binding (container sb-ovsdb)
ovn-sbctl --columns=logical_port,chassis,up find Port_Binding logical_port=<namespace>_<pod>

# 4. OVS port on the node
ovs-vsctl --columns=name,external_ids,ofport find Interface external_ids:iface-id=<namespace>_<pod>

# 5. cross-node reachability: routes to the other node and its remote port (container nb-ovsdb)
ovn-nbctl lr-route-list ovn_cluster_router
ovn-nbctl lsp-list transit_switch
```

| Symptom | Usual place to look |
|---------|---------------------|
| Pod stuck in `ContainerCreating`, CNI timeout waiting for annotation | step 1: node has no `k8s.ovn.org/node-subnets` yet, subnet exhausted, or controller errors |
| Annotation present, CNI timeout waiting for the port | steps 3–4: `ovn-controller` not running or not connected to the local SBDB |
| Same-node traffic fails | steps 2–4 for both pods; ACLs from network policies |
| Cross-node traffic fails | step 5 on both nodes; Geneve (UDP 6081 by default) between node IPs; MTU |

<!-- code-validated: d1130b92a 2026-12-02 -->
