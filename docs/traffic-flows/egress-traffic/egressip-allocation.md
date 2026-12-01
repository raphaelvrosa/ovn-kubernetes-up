# EgressIP Allocation Flow

> **Architecture Mode**: Interconnect (one zone per node)
> **Purpose**: Document EgressIP allocation and assignment workflow

---

## Overview

EgressIP allows pods to use a specific, predictable source IP when accessing external networks. Instead of using the node's IP for SNAT, OVN programs the gateway router to use the assigned EgressIP. This is critical for firewall rules, allowlists, and audit trails that depend on source IP.

**Key Concepts**:
- **EgressIP CR**: Defines which pods get assigned EgressIPs and which IPs to use
- **Cluster-Wide Allocation**: Cluster manager assigns EgressIPs to nodes
- **Zone-Level Programming**: Zone controllers program gateway routers with EgressIP NAT rules
- **Node Selection**: Based on `egressNodeSelector` (default: nodes labelled `k8s.ovn.org/egress-assignable`), node readiness/reachability and capacity
- **IP Assignment**: Each IP in `spec.egressIPs` is assigned to one node; on the node's primary network it is realized as gateway router SNAT for default-network pods (see [EgressIP Traffic Flow](egressip-traffic.md) for secondary host interfaces and user defined networks)

---

## EgressIP Custom Resource

**Example EgressIP CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  # Pods matching this selector get assigned EgressIP
  podSelector:
    matchLabels:
      env: production

  # Namespace selector (required)
  namespaceSelector:
    matchLabels:
      team: backend

  # List of EgressIPs to assign
  egressIPs:
  - 203.0.113.10
  - 203.0.113.11
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
  - egressIP: 203.0.113.11
    node: node2
```

**Fields**:
- **podSelector**: Pods that will use the EgressIP for egress traffic
- **namespaceSelector**: Limit to pods in matching namespaces
- **egressIPs**: List of IPs to assign (must be in subnet routable to external network)
- **status.items**: Assignment of each EgressIP to a node

---

## High-Level Flow

```
┌──────────────────────────────────────────────────────────────────┐
│ User                                                             │
│   │                                                              │
│   │ kubectl apply -f egressip.yaml                               │
│   ▼                                                              │
│ ┌────────────────────┐                                           │
│ │ K8s API Server     │                                           │
│ │ (etcd)             │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressIP CR                                    │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Cluster Manager    │──────│ EgressIP         │                │
│ │ (ovnkube-cluster-  │      │ Cluster          │                │
│ │  manager)          │      │ Controller       │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Find eligible nodes (capacity, labels)            │
│          │ 2. Assign EgressIP to node                           │
│          │ 3. Update EgressIP.status                            │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐                                           │
│ │ EgressIP Status    │                                           │
│ │ items:             │                                           │
│ │ - egressIP:        │                                           │
│ │     203.0.113.10   │                                           │
│ │   node: node1      │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressIP status update                         │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Zone Controller    │──────│ EgressIP Zone    │                │
│ │ (ovnkube-          │      │ Controller       │                │
│ │  controller)       │      │                  │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Find pods matching the selectors                  │
│          │ 2. Program SNAT rules in gateway router (egress node)│
│          │ 3. Add reroute policies for pods (pod's node)        │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ NBDB (node1)       │      │ Gateway Router   │                │
│ │                    │      │ (GR_node1)       │                │
│ │ NAT rules:         │      │                  │                │
│ │ - src=10.128.0.10  │      │ SNAT:            │                │
│ │   → 203.0.113.10   │      │ Pod IP →         │                │
│ │   (for matching    │      │ 203.0.113.10     │                │
│ │    pods)           │      │                  │                │
│ └────────────────────┘      └──────────────────┘                │
└──────────────────────────────────────────────────────────────────┘
```

---

## Detailed Workflow

### Phase 1: EgressIP CR Creation

**Step 1.1**: User creates EgressIP CR

```bash
kubectl apply -f egressip.yaml
```

**Step 1.2**: API server stores EgressIP CR

```bash
kubectl get egressip production-egressip
NAME                  EGRESSIPS              ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10,203...    <none>          <none>
```

### Phase 2: Cluster Manager Assignment

**Step 2.1**: EgressIP cluster controller watches EgressIP CR

The cluster manager (`go-controller/pkg/clustermanager/`) watches EgressIP objects through the retry framework:

```go
// go-controller/pkg/clustermanager/egressip_controller.go
// WatchEgressIP starts the watching of egressip resource and calls back the
// appropriate handler logic. It also initiates the other dedicated resource
// handlers for egress IP setup: namespaces, pods.
func (eIPC *egressIPClusterController) WatchEgressIP() (*factory.Handler, error) {
    return eIPC.retryEgressIPs.WatchResource()
}
```

Add and update events are dispatched by `egressIPClusterControllerEventHandler.AddResource` / `UpdateResource` (`go-controller/pkg/clustermanager/egressip_event_handler.go`) to `egressIPClusterController.reconcileEgressIP`, which validates `spec.egressIPs`, works out which status items to keep, remove and add, and calls `assignEgressIPs` for the IPs that still need a node.

**Step 2.2**: Controller finds eligible nodes

Eligible nodes are the nodes in the allocator cache that match the EgressIP's `egressNodeSelector` (by default: label `k8s.ovn.org/egress-assignable` exists) and are ready and reachable. `getSortedEgressData` returns them sorted by number of existing allocations (see [Node Eligibility and Capacity](#node-eligibility-and-capacity)).

**Step 2.3**: Controller assigns EgressIPs to nodes

```go
func (eIPC *egressIPClusterController) assignEgressIPs(name string, egressIPs []string, selector labels.Selector) []egressipv1.EgressIPStatusItem {
    eIPC.nodeAllocator.Lock()
    defer eIPC.nodeAllocator.Unlock()
    assignments := []egressipv1.EgressIPStatusItem{}
    assignableNodes, existingAllocations := eIPC.getSortedEgressData(selector)
    // ... emit NoMatchingNodeFound and return if there are no assignable nodes
    for _, egressIP := range egressIPs {
        eIP := net.ParseIP(egressIP)
        // ... skip the IP if it conflicts with a host address (isEgressIPAddrConflict)
        // ... if the IP is already allocated to this EgressIP keep that assignment,
        //     if it is allocated to another EgressIP emit an event and skip it
        // ... on bare metal, restrict candidates to nodes with a secondary host
        //     network containing the IP, if any

        var assignmentSuccessful bool
        for i := 0; i < len(assignableNodes) && !assignmentSuccessful; i++ {
            eNode := assignableNodes[i]
            if eNode.getAllocationCountForEgressIP(name) > 0 {
                // node already hosts another IP of this EgressIP, try another node
                continue
            }
            // ... skip nodes with no network able to host the IP (util.GetEgressIPNetwork)
            // ... skip nodes whose IP / IPv4 / IPv6 capacity is exhausted
            assignments = append(assignments, egressipv1.EgressIPStatusItem{
                Node:     eNode.name,
                EgressIP: eIP.String(),
            })
            eNode.allocations[eIP.String()] = name
            assignmentSuccessful = true
            break
        }
    }
    // ... emit NoMatchingNodeFound / UnassignedRequest events if needed
    return assignments
}
```

`reconcileEgressIP` then patches the EgressIP status with the resulting items (`generateEgressIPPatches` → `patchEgressIP`). On cloud platforms the status is only updated after the corresponding `CloudPrivateIPConfig` has been confirmed (`reconcileCloudPrivateIPConfig`).

**Step 2.4**: EgressIP status updated

```bash
kubectl get egressip production-egressip
NAME                  EGRESSIPS              ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10,203...    node1,node2     203.0.113.10,203.0.113.11

kubectl get egressip production-egressip -o yaml
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
  - egressIP: 203.0.113.11
    node: node2
```

### Phase 3: Zone Controller Reacts to Status

**Step 3.1**: Zone controller watches EgressIP status

Every ovnkube-controller watches EgressIP objects (and the namespaces and pods they select). The handlers are started by the default network controller and feed the shared `EgressIPController`:

```go
// go-controller/pkg/ovn/ovn.go
// WatchEgressIP starts the watching of egressip resource and calls back the
// appropriate handler logic. It also initiates the other dedicated resource
// handlers for egress IP setup: namespaces, pods.
func (oc *DefaultNetworkController) WatchEgressIP() error {
    _, err := oc.retryEgressIPs.WatchResource()
    return err
}
```

Events end up in `EgressIPController.reconcileEgressIP` (`go-controller/pkg/ovn/egressip.go`), which diffs old and new status items and selectors, tears down what was removed (`deleteEgressIPAssignments`) and sets up what was added (`addEgressIPAssignments`). It does not process `spec.egressIPs`; that is the cluster manager's job.

**Step 3.2**: Where the EgressIP address lives

The zone controller does not run `ip addr add` and does not send ARP itself.

- **EgressIP on the node's primary (OVN) network**: the IP is the `external_ip` of the SNAT rules on the node's gateway router (Phase 4); OVN answers ARP/ND for it on the gateway router's external port and announces it with gratuitous ARP (`nat-addresses=router`). When network segmentation is enabled, ovnkube-node (`BridgeEIPAddrManager` in `go-controller/pkg/node/egressip/gateway_egressip.go`) additionally adds the IP to the external bridge interface and lists it in the node annotation `k8s.ovn.org/bridge-egress-ips`; this serves pods on user defined networks, which are SNATed by packet mark on the bridge instead of by a gateway router NAT row.
- **EgressIP on a secondary host network** (bare metal, IP belongs to a subnet of another host interface): the ovnkube-node EgressIP controller (`go-controller/pkg/node/controllers/egressip/egressip.go`, `Controller.syncEIP` → `updateEIP`) adds the IP to that interface and programs the ip rules, routes and nftables SNAT for the selected pods.

```bash
# Secondary host network case only (on the assigned node)
ip addr show eth1 | grep 203.0.113.10
```

### Phase 4: Gateway Router NAT Rules and Reroute Policies

**Step 4.1**: Zone controller programs OVN for each matching pod

For every selected pod and every status item, `addPodEgressIPAssignment` builds a single NBDB transaction. What it contains depends on whether the egress node and the pod are in the local zone:

```go
// go-controller/pkg/ovn/egressip.go
func (e *EgressIPController) addPodEgressIPAssignment(ni util.NetInfo, egressIPName string, status egressipv1.EgressIPStatusItem, mark util.EgressIPMark,
    pod *corev1.Pod, podIPs []*net.IPNet) (err error) {
    // ...
    isLocalEgressNode, loadedEgressNode := e.getNodeLocality(status.Node)
    isLocalPod, loadedPodNode := e.getNodeLocality(pod.Spec.NodeName)
    // ...
    isOVNNetwork := util.IsOVNNetwork(parsedNodeEIPConfig, eIPIP)
    nextHopIP, err := e.getNextHop(ni, status.Node, status.EgressIP, egressIPName, isLocalEgressNode, isOVNNetwork)
    // ...
    var ops []ovsdb.Operation
    if loadedEgressNode && isLocalEgressNode {
        // create NATs for CDNs only
        // create LRPs with allow action (aka GW policy marks) for L3 and L2 UDNs.
        if isOVNNetwork {
            if ni.IsDefault() {
                ops, err = e.createNATRuleOps(ni, nil, podIPs, status, egressIPName, pod.Namespace, pod.Name)
                // ...
            } else if ni.IsUserDefinedNetwork() && (ni.TopologyType() == types.Layer3Topology ||
                ni.TopologyType() == types.Layer2Topology) {
                ops, err = e.createGWMarkPolicyOps(ni, ops, podIPs, status, policyOpsMark, pod.Namespace, pod.Name, egressIPName)
                // ...
            }
        }
        // ... reroute policy for remote pods when the EIP is on a secondary host interface
    }

    routerName := ni.GetNetworkScopedClusterRouterName()

    // exec when node is local OR when pods are local or L2 UDN
    if loadedEgressNode && loadedPodNode {
        if isLocalPod || (isLocalEgressNode && ni.IsUserDefinedNetwork() && ni.TopologyType() == types.Layer2Topology) {
            ops, err = e.createReroutePolicyOps(ni, ops, podIPs, status, policyOpsMark, egressIPName, nextHopIP, routerName, pod.Namespace, pod.Name)
            // ...
        }
        if isLocalPod {
            ops, err = e.deleteExternalGWPodSNATOps(ni, ops, pod, podIPs, status, isOVNNetwork)
            // ...
        }
    }
    _, err = libovsdbops.TransactAndCheck(e.nbClient, ops)
    return err
}
```

For the default network this means:

- **Zone of the egress node**: `createNATRuleOps` adds one SNAT per pod IP to the egress node's gateway router (`buildSNATFromEgressIPStatus`: `logical_ip` = pod IP, `external_ip` = EgressIP, `logical_port` = the node's management port name).
- **Zone of the pod's node**: `createReroutePolicyOps` adds a logical router policy on the cluster router, match `ip4.src == <pod IP>`, priority `EgressIPReroutePriority` (100), action `reroute`. The next hop (`getNextHop`) is the egress node's gateway router join IP when the egress node is local, or its transit switch IP when it is in another zone. With several status items the next hops are added to the same policy.

**Step 4.2**: NBDB NAT rule created

```bash
# Check NAT rules on gateway router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.10"

# Abridged output
external_ip         : "203.0.113.10"
logical_ip          : "10.128.0.10"  # One NAT row per matching pod IP
logical_port        : k8s-node1
type                : snat

# List all NAT rules on gateway router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl lr-nat-list GR_node1

TYPE             EXTERNAL_IP        LOGICAL_IP            EXTERNAL_MAC         LOGICAL_PORT
snat             203.0.113.10       10.128.0.10                                k8s-node1
snat             203.0.113.10       10.128.0.11                                k8s-node1
```

### Phase 5: Served Pods Address Set

**Step 5.1**: Track served pods in an address set

There is no per-EgressIP port group. The IPs of all pods served by any EgressIP of a network are kept in one address set, `egressip-served-pods` (`EgressIPServedPodsAddrSetName`), maintained with `addPodIPsToAddressSet` / `deletePodIPsFromAddressSet` in `go-controller/pkg/ovn/egressip.go` when a local pod gains or loses its EgressIP assignment.

**Step 5.2**: Where the address set is used

The address set is referenced by the default "no reroute" logical router policies and QoS rules that keep traffic from served pods to cluster nodes off the EgressIP path (`ensureDefaultNoRerouteNodePolicies`, `createDefaultReRouteQoSRuleOps`). Per-pod NAT rows and reroute policies are added and removed individually as pods come and go.

---

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant K8s API Server
    participant EgressIP Cluster Controller
    participant EgressIP Zone Controller (node1)
    participant NBDB (node1)
    participant Gateway Router

    User->>K8s API Server: Create EgressIP CR
    K8s API Server->>K8s API Server: Store EgressIP CR
    K8s API Server->>EgressIP Cluster Controller: Watch: EgressIP added

    EgressIP Cluster Controller->>EgressIP Cluster Controller: Apply egress node selector (ready, reachable nodes)
    EgressIP Cluster Controller->>EgressIP Cluster Controller: Sort nodes by existing allocations
    EgressIP Cluster Controller->>EgressIP Cluster Controller: Check node network and capacity
    EgressIP Cluster Controller->>EgressIP Cluster Controller: Assign EgressIPs to nodes

    EgressIP Cluster Controller->>K8s API Server: Update EgressIP status
    K8s API Server->>EgressIP Zone Controller (node1): Watch: EgressIP status updated

    EgressIP Zone Controller (node1)->>EgressIP Zone Controller (node1): Check if assigned to node1
    EgressIP Zone Controller (node1)->>EgressIP Zone Controller (node1): Find matching pods
    EgressIP Zone Controller (node1)->>NBDB (node1): Add reroute policy per local pod (cluster router)
    EgressIP Zone Controller (node1)->>NBDB (node1): Add SNAT rule per pod IP → EgressIP (GR_node1)
    NBDB (node1)-->>EgressIP Zone Controller (node1): NAT rule created

    EgressIP Zone Controller (node1)->>Gateway Router: NAT rule programmed

    Note over Gateway Router: Egress traffic from matching pods now SNATted to 203.0.113.10
```

---

## Node Eligibility and Capacity

### Node Label: egress-assignable

**Nodes must be labelled** to be eligible for EgressIP assignment. Eligibility is a node *label* matched by the EgressIP's `egressNodeSelector`; when the selector is not set it defaults to "label `k8s.ovn.org/egress-assignable` exists" (`DefaultEgressNodeSelector` / `egressNodeSelectorFromSpec` in `go-controller/pkg/clustermanager/egressip_controller.go`).

```yaml
apiVersion: v1
kind: Node
metadata:
  name: node1
  labels:
    k8s.ovn.org/egress-assignable: ""  # Label present = assignable
```

**Mark node as assignable**:

```bash
kubectl label node node1 k8s.ovn.org/egress-assignable=""
```

**Mark node as NOT assignable** (EgressIPs are moved away):

```bash
kubectl label node node1 k8s.ovn.org/egress-assignable-
```

In addition to matching the selector, a node is only considered when it is ready, its `host-cidrs` annotation has been parsed, and it has been probed reachable by the cluster manager health check (`getSortedEgressData`).

### Node Capacity

**Default capacity**: Unlimited (`util.UnlimitedNodeCapacity`) on bare metal, where the node's EgressIP configuration is derived from its primary interface address annotation.

**Cloud platforms**: capacity comes from the `cloud.network.openshift.io/egress-ipconfig` node annotation written by the cloud network config controller (`util.GetNodeEIPConfig`). There is no user-settable capacity annotation.

**Capacity enforcement** (inside `assignEgressIPs`, per candidate node):
```go
if eNode.egressIPConfig.Capacity.IP != nil && *eNode.egressIPConfig.Capacity.IP < util.UnlimitedNodeCapacity {
    if *eNode.egressIPConfig.Capacity.IP-len(eNode.allocations) <= 0 {
        klog.V(5).Infof("Additional allocation on Node: %s exhausts it's IP capacity, trying another node", eNode.name)
        continue
    }
}
// ... the same check for Capacity.IPv4 and Capacity.IPv6 by IP family
```

---

## EgressIP Assignment Strategy

### Least-Allocated Node First

There is a single assignment algorithm. Candidate nodes are sorted in ascending order by their number of existing allocations, and each egress IP is given to the first node in that order that can host it:

```go
// go-controller/pkg/clustermanager/egressip_controller.go
func (eIPC *egressIPClusterController) getSortedEgressData(selector labels.Selector) ([]*egressNode, map[string]egressIPNodeStatus) {
    assignableNodes := []*egressNode{}
    allAllocations := make(map[string]egressIPNodeStatus)
    for _, eNode := range eIPC.nodeAllocator.cache {
        if selector.Matches(eNode.labels) && eNode.isHostCIDRsReady && eNode.isReady && eNode.knownReachable() {
            assignableNodes = append(assignableNodes, eNode)
        }
        for ip, eipName := range eNode.allocations {
            allAllocations[ip] = egressIPNodeStatus{Node: eNode.name, Name: eipName}
        }
    }
    sort.Slice(assignableNodes, func(i, j int) bool {
        return len(assignableNodes[i].allocations) < len(assignableNodes[j].allocations)
    })
    return assignableNodes, allAllocations
}
```

A node is skipped for a given IP when it already hosts another IP of the same EgressIP object, when none of its networks can host the IP (`util.GetEgressIPNetwork`), or when its capacity is exhausted. Two IPs of the same EgressIP object therefore never land on the same node, and IPs that cannot be placed stay unassigned.

**Example**:
```
EgressIPs: [203.0.113.10, 203.0.113.11, 203.0.113.12]
Eligible Nodes: [node1, node2]

Assignment:
- 203.0.113.10 → node1
- 203.0.113.11 → node2
- 203.0.113.12 → unassigned (both nodes already host an IP of this EgressIP)
```

### Egress Node Selector

**Assign only to nodes matching selector**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  egressNodeSelector:
    matchLabels:
      egress-zone: us-east-1a  # Only assign to nodes in this zone
  egressIPs:
  - 203.0.113.10
  namespaceSelector:
    matchLabels:
      team: backend
```

**Nodes must have matching label**:

```bash
kubectl label node node1 egress-zone=us-east-1a
```

A custom `egressNodeSelector` replaces the default one, so the `k8s.ovn.org/egress-assignable` label is not required on nodes selected this way.

---

## Pod Matching

### Pod Selector

**Match pods by label**:

```yaml
spec:
  podSelector:
    matchLabels:
      env: production
      tier: backend
```

**Matching logic**: the zone controller lists the pods of each matching namespace; an empty pod selector matches every pod in the namespace.

```go
// go-controller/pkg/ovn/egressip.go
func (e *EgressIPController) addNamespaceEgressIPAssignments(ni util.NetInfo, name string, statusAssignments []egressipv1.EgressIPStatusItem, mark util.EgressIPMark,
    namespace *corev1.Namespace, podSelector metav1.LabelSelector) error {
    var pods []*corev1.Pod
    var err error
    selector, err := metav1.LabelSelectorAsSelector(&podSelector)
    // ...
    if !selector.Empty() {
        pods, err = e.watchFactory.GetPodsBySelector(namespace.Name, podSelector)
        // ...
    } else {
        pods, err = e.watchFactory.GetPods(namespace.Name)
        // ...
    }
    var errs []error
    for _, pod := range pods {
        if err := e.addPodEgressIPAssignmentsWithLock(ni, name, statusAssignments, mark, pod); err != nil {
            errs = append(errs, err)
        }
    }
    return utilerrors.Join(errs...)
}
```

### Namespace Selector

**Limit to pods in matching namespaces** (`namespaceSelector` is a required field):

```yaml
spec:
  namespaceSelector:
    matchLabels:
      team: backend
  podSelector:
    matchLabels:
      env: production
```

**Combined logic**: Pod must match both selectors.

```go
// Pod must be in matching namespace AND have matching labels
func (e *EgressIPController) addEgressIPAssignments(name string, statusAssignments []egressipv1.EgressIPStatusItem, mark util.EgressIPMark, namespaceSelector, podSelector metav1.LabelSelector) error {
    namespaces, err := e.watchFactory.GetNamespacesBySelector(namespaceSelector)
    // ...
    var errs []error
    for _, namespace := range namespaces {
        ni, err := e.networkManager.GetActiveNetworkForNamespace(namespace.Name)
        // ... skip namespaces without an active network
        if err := e.addNamespaceEgressIPAssignments(ni, name, statusAssignments, mark, namespace, podSelector); err != nil {
            errs = append(errs, err)
        }
    }
    return utilerrors.Join(errs...)
}
```

Later namespace and pod changes are handled by `reconcileEgressIPNamespace` and `reconcileEgressIPPod`.

---

## Verification Commands

### Check EgressIP Status

```bash
# Get EgressIP CR
kubectl get egressip production-egressip

# Check assignments
kubectl get egressip production-egressip -o yaml | grep -A10 status

# Show which nodes have EgressIPs
kubectl get egressip -o custom-columns=NAME:.metadata.name,EGRESSIPS:.spec.egressIPs,NODES:.status.items[*].node
```

### Check Node Interface

```bash
# Only for EgressIPs hosted on a secondary host network: the IP is added to that interface
ip addr show eth1 | grep 203.0.113.10

# EgressIPs on the node's primary network: check the gateway router NAT rules (next section).
# With network segmentation enabled they are also listed in the node annotation
# k8s.ovn.org/bridge-egress-ips and added to the external bridge interface
```

### Check Gateway Router NAT Rules

```bash
# List NAT rules on gateway router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl lr-nat-list GR_node1

# Check specific EgressIP SNAT rule
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.10"
```

### Check Served Pods Address Set

```bash
# Address set holding the IPs of all pods served by any EgressIP
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find address_set external_ids:\"k8s.ovn.org/name\"=egressip-served-pods

# Reroute policies for the EgressIP on the cluster router (priority 100)
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl lr-policy-list ovn_cluster_router | grep "^ *100 "
```

### Check Pod Matching

```bash
# Find pods matching EgressIP selectors
kubectl get pods -l env=production,tier=backend -A

# Check if pod's namespace matches namespace selector
kubectl get namespace backend -o yaml | grep -A5 labels
```

---

## Common Issues

### Issue 1: EgressIP Not Assigned to Any Node

**Symptom**:
```bash
kubectl get egressip production-egressip
NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10     <none>          <none>
```

**Possible Causes**:
1. No nodes labelled egress-assignable
2. All nodes at capacity, not ready or not reachable
3. `egressNodeSelector` doesn't match any nodes

**Debug**:

```bash
# Check which nodes are egress-assignable
kubectl get nodes -l k8s.ovn.org/egress-assignable

# Check node capacity (cloud platforms only)
kubectl get nodes -o json | jq -r '.items[] | {name: .metadata.name, ipconfig: .metadata.annotations["cloud.network.openshift.io/egress-ipconfig"]}'

# Check events on the EgressIP (NoMatchingNodeFound, EgressIPConflict, UnassignedRequest)
kubectl describe egressip production-egressip

# Check cluster manager logs
kubectl logs -n ovn-kubernetes deployment/ovnkube-control-plane -c ovnkube-cluster-manager | grep -i egressip
```

**Fix**: Label nodes as egress-assignable:

```bash
kubectl label node node1 k8s.ovn.org/egress-assignable=""
```

### Issue 2: EgressIP Not Configured on Node Interface

**Symptom**: EgressIP assigned but not on interface

```bash
ip addr show eth0 | grep 203.0.113.10
# (no output - IP not configured)
```

**Possible Causes**:
1. Expected: the EgressIP is on the node's primary network and network segmentation is disabled; it is then only a gateway router SNAT external IP
2. The EgressIP is on a secondary host network and the ovnkube-node EgressIP controller failed to configure it

**Debug**:

```bash
# Check zone controller logs on node
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep -i egressip
```

**Fix**: For a primary-network EgressIP verify the NAT rules (Issue 3). For a secondary host network EgressIP check the ovnkube-node logs on the assigned node.

### Issue 3: NAT Rule Not Created

**Symptom**: EgressIP assigned and configured, but no NAT rule

**Debug**:

```bash
# Check NAT rules (nb-ovsdb container of the egress node's ovnkube-node pod)
ovn-nbctl lr-nat-list GR_<egress-node> | grep 203.0.113.10

# Check zone controller logs
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep SNAT
```

**Possible Causes**:
1. No pod matches both selectors
2. The pod is on a user defined network (no NAT row is created, see the traffic flow page)
3. The EgressIP is hosted on a secondary host interface (SNAT is done by nftables on the node)

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Packet flow with EgressIP SNAT
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic
- [EgressService](egressservice.md) - Service-level egress IP assignment
- [EgressIP Cluster Controller](../../controllers/cluster-manager/egressip-cluster.md) - Cluster-level assignment logic
- [EgressIP Zone Controller](../../controllers/ovn-controller/egressip-zone-controller.md) - Node-level programming

<!-- code-validated: d1130b92a 2026-12-02 -->
