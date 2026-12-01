# C4: EgressIP Allocation Code Diagram

> **Level**: Code (C4) - the functions involved from EgressIP creation to OVN configuration

EgressIP is split across two controllers that only communicate through the EgressIP object:

1. The **EgressIP cluster controller** in `ovnkube-cluster-manager` decides which node hosts
   each egress IP and writes the decision to `status.items`.
2. The **EgressIP zone controller** in every `ovnkube-controller` reacts to `status.items` and
   programs its own Northbound database.

This page follows the code path. For behaviour and configuration see
[EgressIP](../../../features/cluster-egress-controls/egress-ip.md) and
[EgressIP design](../../../design/egressip.md); for the controllers see
[EgressIP Cluster](../../../controllers/cluster-manager/egressip-cluster.md) and
[EgressIP Zone Controller](../../../controllers/ovn-controller/egressip-zone-controller.md).

---

## Scenario

- `node-1` and `node-2` carry the label `k8s.ovn.org/egress-assignable`.
- Namespace `production` is labelled `name: production` and has pods on several nodes.
- The addresses are examples; the egress IP must belong to a network the egress node is
  attached to.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: prod-egressip
spec:
  egressIPs:
  - 192.168.1.100
  namespaceSelector:
    matchLabels:
      name: production
```

After assignment:

```yaml
status:
  items:
  - node: node-1
    egressIP: 192.168.1.100
```

`EgressIPStatus` (`go-controller/pkg/crd/egressip/v1/types.go`) only carries `items`; it has
no conditions. See the [EgressIP API reference](../../../api-reference/crds/egressip.md).

---

## Sequence

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant CM as egressIPClusterController<br/>(cluster manager)
    participant Probe as checkEgressNodesReachability<br/>(cluster manager)
    participant Z1 as EgressIPController<br/>(zone of node-1, egress node)
    participant Z3 as EgressIPController<br/>(zone of node-3, pod node)

    Probe-->>CM: Reachability of candidate nodes,<br/>cached in the allocator

    API->>CM: EgressIP added
    CM->>CM: reconcileEgressIP(nil, egressIP)
    CM->>CM: assignEgressIPs()<br/>getSortedEgressData(): assignable nodes,<br/>fewest allocations first
    CM->>API: Patch status.items: node-1, 192.168.1.100

    API->>Z1: EgressIP updated
    Z1->>Z1: reconcileEgressIP(old, new)<br/>addEgressIPAssignments()<br/>addPodEgressIPAssignment() per pod
    Z1->>Z1: NB transaction: SNAT on GR_node-1 for every selected pod,<br/>reroute policy for pods local to node-1

    API->>Z3: EgressIP updated
    Z3->>Z3: reconcileEgressIP(old, new)<br/>addPodEgressIPAssignment() per pod
    Z3->>Z3: NB transaction: reroute policy on ovn_cluster_router<br/>for pods local to node-3, next hop towards node-1
```

---

## Cluster Controller

**Files**: `go-controller/pkg/clustermanager/egressip_controller.go` (type
`egressIPClusterController`) and `go-controller/pkg/clustermanager/egressip_event_handler.go`
(type `egressIPClusterControllerEventHandler`).

The controller uses the retry framework. `WatchEgressIP()`, `WatchEgressNodes()` and
`WatchCloudPrivateIPConfig()` each register a handler, and all three dispatch through the
event handler's `AddResource()`, `UpdateResource()` and `DeleteResource()`. For EgressIP
objects these call `reconcileEgressIP(ctx, nil, new)`, `(ctx, old, new)` and
`(ctx, old, nil)`.

### The allocator cache

Every node is kept in an in-memory cache (`eIPC.nodeAllocator.cache`), refreshed by
`initEgressIPAllocator()` on each Node add and update. An entry records the node's labels,
management port IPs, egress IP configuration, the egress IPs already allocated to it, and
three health flags: host CIDRs ready (the `k8s.ovn.org/host-cidrs` annotation is set), node
ready, and reachable.
Assignment decisions are made from this cache, not from API lists.

### `reconcileEgressIP()`

```go
func (eIPC *egressIPClusterController) reconcileEgressIP(ctx context.Context, old, new *egressipv1.EgressIP) (err error)
```

Runs under `egressIPAssignmentMutex`, because both EgressIP and Node events end up here. It:

1. validates `spec.egressIPs` (`validateEgressIPSpec()`),
2. validates the current `status.items` against the spec, the egress node selector and the
   node flags (`validateEgressIPStatus()`), which splits them into assignments to keep and to
   remove,
3. calls `assignEgressIPs()` for the IPs that have no valid assignment,
4. patches `status.items` (`patchEgressIP()`), or on cloud platforms goes through
   CloudPrivateIPConfig first (see [Cloud platforms](#cloud-platforms)).

### `getSortedEgressData()`

```go
func (eIPC *egressIPClusterController) getSortedEgressData(selector labels.Selector) ([]*egressNode, map[string]egressIPNodeStatus)
```

Returns the assignable nodes sorted by how many egress IPs they already host. A node is
assignable when it matches the selector, its host CIDRs are known, it is ready, and its last
reachability probe succeeded.

The selector is the object's `spec.egressNodeSelector`. When it is unset,
`egressNodeSelectorFromSpec()` falls back to `DefaultEgressNodeSelector`: nodes that carry the
`k8s.ovn.org/egress-assignable` label.

### `assignEgressIPs()`

```go
func (eIPC *egressIPClusterController) assignEgressIPs(name string, egressIPs []string, selector labels.Selector) []egressipv1.EgressIPStatusItem
```

For each requested IP it walks the assignable nodes in that order and takes the first node
that passes all checks:

1. The IP must not conflict with a node address and must not already be allocated.
2. The node must not already host another IP of the same EgressIP object, so the IPs of one
   object always land on different nodes.
3. The node must have a network that can host the IP.
4. The node's capacity (total, IPv4 or IPv6), when its egress IP configuration sets one,
   must not be exhausted.

Balancing is therefore best effort. When nothing can be assigned, the controller emits a
`NoMatchingNodeFound` warning event on the EgressIP; the IP stays unassigned until a node
event triggers another attempt.

### Node reachability

```go
func (eIPC *egressIPClusterController) isReachable(nodeName string, mgmtIPs []net.IP, healthClient healthcheck.EgressIPHealthClient) bool
```

`checkEgressNodesReachability()` calls `checkEgressNodesReachabilityIterate()` on a ticker of
`egressIPReachabilityCheckInterval` (5 seconds). Each iteration probes only the nodes that
could host an egress IP: they match the node selector of at least one EgressIP, have host
CIDRs and are ready. Other nodes are disconnected and their cached result is cleared.

The probe itself depends on configuration:

| Configuration | Probe |
|---------------|-------|
| `egressip-reachability-total-timeout` is `0` | None; every node counts as reachable |
| `egressip-node-healthcheck-port` set | `isReachableViaGRPC()`: connect to, or probe over the existing session, the gRPC health server that `ovnkube-controller` runs on the node's management port address |
| Port not set | `isReachableLegacy()`: TCP dial to port 9 of the management port IPs; anything other than a timeout or "no route to host" counts as reachable |

`egressip-reachability-total-timeout` defaults to 1 second and bounds a single probe.

### Reassignment

There is no standby assignment. An egress IP moves only when its node stops being a valid
host, and then it is assigned again from scratch:

- **Reachable to unreachable**: the iteration increments
  `ovnkube_clustermanager_egress_ips_node_unreachable_total` and calls `deleteEgressNode()`.
- **Node update that changes labels, readiness, host CIDRs or cloud egress IP
  configuration**: `UpdateResource()` refreshes the cache entry. If the node no longer matches
  any egress node selector it calls `deleteEgressNode()`. If it still matches, it calls
  `deleteEgressNode()` and then, only when the node is ready and reachable, `addEgressNode()`;
  items that are still valid survive the first call.
- **Node deleted**: `DeleteResource()` does the same and drops the node from the cache.

`deleteEgressNode()` calls `reconcileEgressIP()` for every EgressIP with an item on that
node. Validation now rejects that item, so it is removed from the status and
`assignEgressIPs()` looks for another node. If none qualifies, the IP stays unassigned.

When a node becomes usable again (unreachable to reachable, ready, or newly matching),
`addEgressNode()` reconciles every EgressIP whose status has fewer items than its spec has
IPs. Assignments that are already valid are not moved back.

How long a failover takes is the sum of detection (up to one probe interval plus the probe
timeout), the status patch, and each zone's reaction to it. The code gives no bound beyond
those settings.

### Cloud platforms

This repository contains no cloud provider API calls. When
`util.PlatformTypeIsEgressIPCloudProvider()` is true:

1. `reconcileEgressIP()` picks nodes with `assignEgressIPs()` but does not add them to the
   status yet. Items to remove are removed from the status first, so OVN is unwired before
   the cloud detaches the address.
2. `executeCloudPrivateIPConfigChange()` creates, updates or deletes one
   `CloudPrivateIPConfig` (API group `cloud.network.openshift.io`) per egress IP, naming the
   target node.
3. An external cloud-network-config-controller attaches or detaches the address and reports
   on the object.
4. `reconcileCloudPrivateIPConfig()` patches the EgressIP status once the outcome is known.

---

## Zone Controller

**File**: `go-controller/pkg/ovn/egressip.go` (type `EgressIPController`). One instance per
`ovnkube-controller`, shared by the default network and all user-defined networks. The network
controllers' event handlers call into it for EgressIP, namespace, pod and node events.

### `reconcileEgressIP()`

```go
func (e *EgressIPController) reconcileEgressIP(old, new *egressipv1.EgressIP) (err error)
```

Diffs the old and new `status.items`, namespace selector and pod selector. Removed items go
to `deleteEgressIPAssignments()`, added ones to `addEgressIPAssignments()`. It does not look
at `spec.egressIPs`; assignment is the cluster manager's job.

`addEgressIPAssignments()` lists the namespaces that match the namespace selector, resolves
each namespace's network, and for every matching pod and every status item ends in
`addPodEgressIPAssignment()`.

### `addPodEgressIPAssignment()`

```go
func (e *EgressIPController) addPodEgressIPAssignment(ni util.NetInfo, egressIPName string, status egressipv1.EgressIPStatusItem, mark util.EgressIPMark,
	pod *corev1.Pod, podIPs []*net.IPNet) (err error)
```

Programs one pod for one status item in a single Northbound transaction. `getNodeLocality()`
tells whether the egress node and the pod's node are the local zone's node, and that decides
what this zone writes:

| This zone hosts | Default network | Primary user-defined network |
|-----------------|-----------------|------------------------------|
| The egress node | SNAT on the node's gateway router (`createNATRuleOps()`) | Packet-mark policy on the gateway router (`createGWMarkPolicyOps()`) |
| The pod | Reroute policy on the cluster router (`createReroutePolicyOps()`) | Reroute policy; for Layer 2 topologies it is written in the egress node's zone as well |

A zone that hosts neither writes nothing for that pod.

### Reroute policy

```go
func (e *EgressIPController) createReroutePolicyOps(ni util.NetInfo, ops []ovsdb.Operation, podIPNets []*net.IPNet, status egressipv1.EgressIPStatusItem,
	mark, egressIPName, nextHopIP, routerName, podNamespace, podName string) ([]ovsdb.Operation, error)
```

One `Logical_Router_Policy` per pod IP of the egress IP's address family:

| Column | Value |
|--------|-------|
| `priority` | 100 (`types.EgressIPReroutePriority`) |
| `match` | `ip4.src == <pod-ip>` or `ip6.src == <pod-ip>` |
| `action` | `reroute` |
| `nexthops` | From `getNextHop()`, see below |
| `external_ids` | Built by `getEgressIPLRPReRouteDbIDs()` |

The next hop is not the egress IP:

- egress node in this zone, egress IP on the OVN-managed network: the egress node's gateway
  router address on the join switch,
- egress node in this zone, egress IP on a secondary host network: the node's management port
  address, so that the packet enters the host stack,
- egress node in another zone: that node's transit switch address.

The policy is created with
`libovsdbops.CreateOrAddNextHopsToLogicalRouterPolicyWithPredicateOps()`, which adds a next
hop to an existing policy for the same pod. When an EgressIP object has several IPs assigned
to different nodes, the pod's policy therefore lists one next hop per egress node and OVN
spreads the pod's connections over them. When one of those nodes is lost, its item leaves the
status and the zone controllers remove its next hop.

### SNAT

```go
func (e *EgressIPController) createNATRuleOps(ni util.NetInfo, ops []ovsdb.Operation, podIPs []*net.IPNet, status egressipv1.EgressIPStatusItem,
	egressIPName, podNamespace, podName string) ([]ovsdb.Operation, error)
```

Adds one `NAT` row per pod IP to the egress node's gateway router
(`ni.GetNetworkScopedGWRouterName(status.Node)`), built by `buildSNATFromEgressIPStatus()`:

| Column | Value |
|--------|-------|
| `type` | `snat` |
| `logical_ip` | Pod IP |
| `external_ip` | Egress IP |
| `logical_port` | The egress node's management port name (`k8s-<node-name>` on the default network) |
| `external_ids` | Built by `getEgressIPNATDbIDs()` |

### Secondary host networks

When the egress IP belongs to a host network other than the OVN-managed one, the zone
controller only reroutes the pod to the management port. The address, routes, IP rules and
nftables rules on the host are configured by the EgressIP node controller in
`go-controller/pkg/node/controllers/egressip/`; see
[EgressIP Node Controller](../../../controllers/node/egressip-node-controller.md).

---

## Packet Path

Pod on node-3, egress IP on node-1, default network, egress IP on the OVN-managed network:

```mermaid
sequenceDiagram
    participant Pod as Pod on node-3
    participant CR3 as ovn_cluster_router<br/>(zone node-3)
    participant CR1 as ovn_cluster_router<br/>(zone node-1)
    participant GR1 as GR_node-1
    participant Ext as External host

    Pod->>CR3: src: pod IP
    CR3->>CR3: Policy priority 100, ip4.src == pod IP:<br/>reroute to node-1 transit switch address
    CR3->>CR1: Transit switch, tunnelled to node-1
    CR1->>GR1: Routed to the gateway router
    GR1->>GR1: SNAT pod IP to the egress IP
    GR1->>Ext: src: egress IP
```

The complete walk-through, including replies and the other cases, is in
[EgressIP traffic flow](../../../traffic-flows/egress-traffic/egressip-traffic.md).

---

## Troubleshooting

```bash
# Which node hosts the egress IP
kubectl get egressip prod-egressip -o yaml

# Reroute policies in the zone of a pod's node
kubectl -n ovn-kubernetes exec <ovnkube-node-pod-on-pod-node> -c nb-ovsdb -- \
  ovn-nbctl lr-policy-list ovn_cluster_router

# SNAT in the zone of the egress node
kubectl -n ovn-kubernetes exec <ovnkube-node-pod-on-egress-node> -c nb-ovsdb -- \
  ovn-nbctl lr-nat-list GR_<egress-node-name>
```

Each zone only holds its own part: look for the reroute policy on the pod's node and for the
SNAT on the egress node. If `status.items` is empty, check the events on the EgressIP object
and the cluster manager log for `NoMatchingNodeFound`.

---

## References

- **Parent**: [C3: Cluster Manager](../components/cluster-manager.md),
  [C3: OVN Controller](../components/ovn-controller.md)
- [EgressIP feature](../../../features/cluster-egress-controls/egress-ip.md),
  [EgressIP design](../../../design/egressip.md)
- [EgressIP Cluster](../../../controllers/cluster-manager/egressip-cluster.md),
  [EgressIP Zone Controller](../../../controllers/ovn-controller/egressip-zone-controller.md),
  [EgressIP Node Controller](../../../controllers/node/egressip-node-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
