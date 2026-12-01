# IPAM (IP Address Management) Flow

IPAM for the default network has two levels:

1. The cluster manager gives every node one subnet per IP family out of the
   cluster subnets and publishes it in the node annotation
   `k8s.ovn.org/node-subnets`.
2. `ovnkube-controller` on each node allocates pod IPs out of its own node
   subnet, derives the MAC from the IP, and publishes both in the pod
   annotation `k8s.ovn.org/pod-networks`.

All allocator state is in memory. The annotations are the persisted result
and are what the allocators are rebuilt from after a restart.

Addresses below are examples from a KIND cluster (`10.244.0.0/16` with `/24`
node subnets). The built-in default is `--cluster-subnets=10.128.0.0/14/23`,
that is a `/23` per node; the number after the second slash is the node
subnet prefix length.

---

## Node subnet allocation (cluster manager)

Code: `go-controller/pkg/clustermanager/node/node_allocator.go`, driven by
the network cluster controller in
`go-controller/pkg/clustermanager/network_cluster_controller.go`. See
[Network Cluster Controller](../../controllers/cluster-manager/default-network-cluster.md).

For each node add or update, `NodeAllocator.HandleAddUpdateNodeEvent` calls
`syncNodeNetworkAnnotations`, which:

1. Parses the subnets already present in `k8s.ovn.org/node-subnets`.
2. Calls `allocateNodeSubnets`. Existing subnets that are valid for the
   configured cluster subnets are marked as allocated and kept; invalid or
   surplus ones are released; a subnet is allocated for each IP family that
   is still missing. A node ends up with exactly one subnet in single-stack
   and two in dual-stack. There is no second subnet of the same family for
   pod density.
3. Writes the result with `updateNodeNetworkAnnotationsWithRetry`.

Nodes for which `util.NoHostSubnet` is true (hybrid overlay nodes not managed
by OVN-Kubernetes) get no OVN node subnet. When a node is deleted its subnets
are returned to the allocator (`CleanupNode`).

```bash
kubectl get node ovn-worker \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}'
# {"default":["10.244.0.0/24"]}

# dual-stack
# {"default":["10.244.0.0/24","fd00:10:244:1::/64"]}
```

---

## Node switch and reserved addresses (ovnkube-controller)

When `ovnkube-controller` reconciles its node it reads the node subnets and
creates the node's logical switch. At the end of
`BaseNetworkController.createNodeLogicalSwitch`
(`go-controller/pkg/ovn/base_network_controller.go`) the switch is registered
with the logical switch manager
(`LogicalSwitchManager.AddOrUpdateSwitch` in
`go-controller/pkg/ovn/logical_switch_manager/logical_switch_manager.go`),
which owns one IP allocator per subnet of the switch.

For each node subnet the following addresses are never handed to pods:

| Address (example `10.244.0.0/24`) | Why | Source |
|-----------------------------------|-----|--------|
| `10.244.0.0` | network address | `NewAllocatorCIDRRange` in `go-controller/pkg/allocator/ip/allocator.go` |
| `10.244.0.255` | broadcast address (IPv4 only) | same |
| `10.244.0.1` | node switch gateway, the `rtos-<node>` port of `ovn_cluster_router` | `util.GetNodeGatewayIfAddr`, excluded in `AddOrUpdateSwitch` |
| `10.244.0.2` | management port `ovn-k8s-mp0` | `util.GetNodeManagementIfAddr`, excluded in `AddOrUpdateSwitch` |

With hybrid overlay enabled one more address of the subnet is allocated for
the hybrid overlay distributed router IP.

---

## Pod IP and MAC allocation (ovnkube-controller)

Code: `go-controller/pkg/ovn/base_network_controller_pods.go`. The pod add
path (`DefaultNetworkController.addLogicalPort` →
`addLogicalPortToNetwork`) calls `allocatePodAnnotation`, which decides where
the addresses come from:

1. The pod already has a `k8s.ovn.org/pod-networks` entry (controller
   restart, retry): those IPs are reserved again in the allocator and reused.
2. A logical switch port for the pod already exists in NBDB: its addresses
   are reused.
3. Otherwise `assignPodAddresses` asks the logical switch manager for the
   next free IPs.

`assignPodAddresses` calls `LogicalSwitchManager.AllocateNextIPs(switchName,
owner)`, which delegates to the subnet allocator in
`go-controller/pkg/allocator/ip/subnet/allocator.go`. One IP is taken from
each subnet of the switch, so a dual-stack pod gets its IPv4 and IPv6
address in one call, and the allocator records which pod owns each address.
Allocation is round-robin over the subnet: it continues after the most
recently allocated address, so a released IP is not handed out again
immediately.

The MAC is `util.IPAddrToHWAddr` of the first allocated IP
(`go-controller/pkg/util/net.go`):

- IPv4: `0a:58` followed by the four address bytes, e.g. `10.244.0.5` →
  `0a:58:0a:f4:00:05`.
- IPv6-only: `0a:58` followed by the first four bytes of the SHA-256 of the
  address string.

There is no MAC allocator; the MAC lives and dies with the IP.

`allocatePodAnnotation` then adds gateways and routes
(`AddRoutesGatewayIP` in `go-controller/pkg/allocator/pod/pod_annotation.go`)
and writes the annotation with `updatePodAnnotationWithRetry`. If anything
fails after the IPs were newly allocated, they are released again.

Example annotation (single-stack):

```json
{
  "default": {
    "ip_addresses": ["10.244.0.5/24"],
    "mac_address": "0a:58:0a:f4:00:05",
    "gateway_ips": ["10.244.0.1"],
    "routes": [
      {"dest": "10.244.0.0/16", "nextHop": "10.244.0.1"},
      {"dest": "10.96.0.0/16", "nextHop": "10.244.0.1"},
      {"dest": "169.254.0.5/32", "nextHop": "10.244.0.1"},
      {"dest": "100.64.0.0/16", "nextHop": "10.244.0.1"}
    ],
    "ip_address": "10.244.0.5/24",
    "gateway_ip": "10.244.0.1",
    "role": "primary"
  }
}
```

The routes are, in order: each cluster subnet, each service CIDR, the
service hairpin masquerade IP, and the join subnet, all via the node switch
gateway. In dual-stack `ip_addresses`, `gateway_ips` and `routes` carry
entries for both families and the singular `ip_address`/`gateway_ip` fields
are omitted.

---

## Release

On pod deletion `DefaultNetworkController.deleteLogicalPort` deletes the
logical switch port first and calls `releasePodIPs` last, so an address
cannot be given to a new pod while the old port still exists. The release is
owner-aware: the allocator only frees an address that is still recorded for
that pod. See [Pod Deletion Workflow](pod-deletion.md).

---

## Sequence

```mermaid
sequenceDiagram
    participant CM as ovnkube-cluster-manager
    participant API as Kubernetes API
    participant OC as ovnkube-controller (node)
    participant NB as NBDB (node)

    API->>CM: Node add/update
    CM->>CM: allocateNodeSubnets
    CM->>API: annotate node k8s.ovn.org/node-subnets
    API->>OC: Node update
    OC->>NB: create node logical switch
    OC->>OC: AddOrUpdateSwitch (exclude gateway and management IPs)
    API->>OC: Pod scheduled on this node
    OC->>OC: AllocateNextIPs, IPAddrToHWAddr
    OC->>API: annotate pod k8s.ovn.org/pod-networks
    OC->>NB: create logical switch port
```

---

## Verification

```bash
# Node subnets
kubectl get nodes -o custom-columns='NAME:.metadata.name,SUBNETS:.metadata.annotations.k8s\.ovn\.org/node-subnets'

# Pod addresses as allocated
kubectl get pod <pod> -n <namespace> \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# MAC seen in the pod matches the annotation
kubectl exec <pod> -n <namespace> -- ip link show eth0

# Each pod add is logged by ovnkube-controller on the pod's node
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep "addLogicalPort took"
```

---

## Subnet exhaustion

When a node subnet has no free address, `AllocateNextIPs` fails with

```text
failed to allocate new IPs for <switch>: subnet address pool exhausted
```

The pod add fails, the pod is retried by the controller's retry framework,
no annotation is written, and CNI ADD eventually times out waiting for it
(see [Pod Creation Workflow](pod-creation.md#common-issues)). The error is in
the `ovnkube-controller` log of the pod's node.

A `/24` node subnet holds 252 pod addresses (256 minus network, broadcast,
gateway and management port). The node subnet size is the host prefix length
of `--cluster-subnets`.

---

## Common issues

| Symptom | Likely cause | Check |
|---------|--------------|-------|
| Pod has no `k8s.ovn.org/pod-networks` annotation | `ovnkube-controller` on the node is not running, the node has no `k8s.ovn.org/node-subnets` yet, or the subnet is exhausted | `ovnkube-controller` log of the node; node annotation |
| Node has no `k8s.ovn.org/node-subnets` | Cluster manager not running, or cluster subnets exhausted | `kubectl logs -n ovn-kubernetes deploy/ovnkube-control-plane -c ovnkube-cluster-manager` |
| Pod MAC is not `0a:58:<ip>` | A MAC was requested for the pod, or the pod is IPv6-only (hash-based MAC) | pod annotation `mac_address` |

## See Also

- [Pod Creation Workflow](pod-creation.md)
- [Network Attachment Process](network-attachment.md)
- [Pod Creation Workflow (design)](../../design/pod-creation-workflow.md)
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md)
- [Network Cluster Controller](../../controllers/cluster-manager/default-network-cluster.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
