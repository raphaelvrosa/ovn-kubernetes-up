# C4: EgressIP Allocation Code Diagram

> **Level**: Code (C4)
> **Last Updated**: 2026-04-16
> **Scenario**: EgressIP allocation and configuration flow
> **Description**: Detailed code-level flow for EgressIP from cluster-manager assignment to zone controller SNAT configuration

---

## Overview

This diagram shows the detailed code-level interactions when an EgressIP is created and assigned to nodes. The flow involves **two controllers**:

1. **EgressIP Cluster Controller** (cluster-manager): Assigns EgressIPs to nodes
2. **EgressIP Zone Controller** (ovnkube-controller per node): Configures local SNAT

**Key Characteristics**:
- Cluster-manager selects nodes based on labels and capacity
- Zone controllers watch EgressIP assignments and configure local NBDB
- Distributed configuration (each zone configures its own SNAT)
- Health monitoring for node reachability

---

## Scenario: EgressIP Creation and Assignment

**Given**:
- Kubernetes cluster with 3 worker nodes
- Node-1 labeled: `k8s.ovn.org/egress-assignable: ""`
- Node-2 labeled: `k8s.ovn.org/egress-assignable: ""`
- Namespace `production` with pods running on various nodes

**EgressIP CRD**:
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

**Expected Result**:
- Cluster-manager assigns `192.168.1.100` to Node-1 (or Node-2)
- Zone controllers:
  1. On each zone with selected pods: create a Logical_Router_Policy to reroute traffic from the local `production` pods towards the assigned node
  2. On the assigned node's zone: create NAT rules to SNAT those pods to `192.168.1.100`

---

## Code-Level Sequence Diagram

```mermaid
sequenceDiagram
    participant User as kubectl
    participant KubeAPI as kube-apiserver
    participant WF_CM as WatchFactory<br/>(Cluster Manager)
    participant EIPCluster as egressIPClusterController<br/>(cluster-manager)
    participant HealthCheck as Health Check
    participant WF_Zone as WatchFactory<br/>(Zone 1)
    participant EIPZone as EgressIPController<br/>(Zone 1)
    participant NBDB as Local NBDB<br/>(Zone 1)

    Note over User,NBDB: EgressIP Creation Phase

    User->>KubeAPI: kubectl create -f egressip.yaml
    KubeAPI-->>User: EgressIP created

    KubeAPI->>WF_CM: EgressIP ADDED event
    WF_CM->>EIPCluster: AddResource(egressIP)

    EIPCluster->>EIPCluster: Code: reconcileEgressIP(nil, egressIP)

    HealthCheck->>HealthCheck: Periodic probe of egress nodes<br/>(gRPC, or legacy dial to mgmt IP)
    HealthCheck-->>EIPCluster: node-1: reachable (cached)

    EIPCluster->>EIPCluster: Code: assignEgressIPs(name, egressIPs, selector)
    EIPCluster->>EIPCluster: Code: getSortedEgressData(selector)<br/>Nodes from allocator cache matching<br/>the egress node selector, ready and reachable:<br/>[node-1, node-2]
    EIPCluster->>EIPCluster: Check node capacity:<br/>- Current EgressIP count<br/>- Max capacity (default: unlimited)

    EIPCluster->>EIPCluster: Select node-1<br/>(lowest EgressIP count)

    EIPCluster->>KubeAPI: Patch EgressIP status<br/>status.items[0].node: "node-1"<br/>status.items[0].egressIP: "192.168.1.100"
    KubeAPI-->>EIPCluster: Success

    Note over User,NBDB: Zone Controller Configuration Phase

    KubeAPI->>WF_Zone: EgressIP UPDATED event<br/>(status changed)
    WF_Zone->>EIPZone: UpdateResource(old, new)

    EIPZone->>EIPZone: Code: reconcileEgressIP(old, new)
    EIPZone->>EIPZone: Diff old/new status.items:<br/>new item for "node-1"

    EIPZone->>EIPZone: Code: addEgressIPAssignments(...)
    EIPZone->>WF_Zone: Namespaces matching namespaceSelector,<br/>pods in those namespaces (informer cache)
    WF_Zone-->>EIPZone: [production: pod-1, pod-2, pod-3]

    EIPZone->>EIPZone: Code: addPodEgressIPAssignment(...)<br/>for each pod and status item

    EIPZone->>EIPZone: Code: createNATRuleOps(...)<br/>(egress node is local)
    EIPZone->>EIPZone: Code: createReroutePolicyOps(...)<br/>(pod is local)

    EIPZone->>NBDB: OVSDB Transaction:<br/>NAT on node-1 gateway router<br/>type: "snat"<br/>logical_ip: "10.244.1.5"<br/>external_ip: "192.168.1.100"<br/>Logical_Router_Policy on cluster router<br/>match: "ip4.src == 10.244.1.5"<br/>action: "reroute" nexthop: node-1 gateway router IP<br/>priority: 100

    NBDB-->>EIPZone: Transaction result

    Note over NBDB: northd translates to flows,<br/>ovn-controller programs OVS<br/>(not shown for brevity)
```

---

## Code Components

### EgressIP Cluster Controller (cluster-manager)

**Files**: `go-controller/pkg/clustermanager/egressip_controller.go` (type `egressIPClusterController`) and `go-controller/pkg/clustermanager/egressip_event_handler.go` (type `egressIPClusterControllerEventHandler`)

The controller uses the retry framework rather than a workqueue. `WatchEgressIP()`, `WatchEgressNodes()` and `WatchCloudPrivateIPConfig()` register one retry handler per resource type, and all three dispatch through the same event handler.

#### `AddResource(ctx, obj, fromRetryLoop)`

```go
func (h *egressIPClusterControllerEventHandler) AddResource(ctx context.Context, obj interface{}, _ bool) error {
    switch h.objType {
    case factory.EgressNodeType:
        // ... initialise the node in the allocator cache, then addEgressNode()
    case factory.EgressIPType:
        eIP := obj.(*egressipv1.EgressIP)
        return h.eIPC.reconcileEgressIP(ctx, nil, eIP)
    case factory.CloudPrivateIPConfigType:
        // ... reconcileCloudPrivateIPConfig()
    }
    // ...
}
```

**Purpose**: Handle ADDED events for EgressIP, egress node and CloudPrivateIPConfig objects. `UpdateResource` and `DeleteResource` call `reconcileEgressIP(ctx, old, new)` and `reconcileEgressIP(ctx, old, nil)` respectively.

---

#### `reconcileEgressIP(ctx, old, new)`

```go
func (eIPC *egressIPClusterController) reconcileEgressIP(ctx context.Context, old, new *egressipv1.EgressIP) (err error) {
    eIPC.egressIPAssignmentMutex.Lock()
    defer eIPC.egressIPAssignmentMutex.Unlock()
    // ...
    validSpecIPs, err := eIPC.validateEgressIPSpec(name, newEIP.Spec.EgressIPs)
    // ...
    validStatus, invalidStatus := eIPC.validateEgressIPStatus(name, status, selector)
    // ... compute statusToKeep, statusToRemove and ipsToAssign

    if !util.PlatformTypeIsEgressIPCloudProvider() {
        // ...
        if len(ipsToAssign) > 0 {
            statusToAdd = eIPC.assignEgressIPs(name, ipsToAssign.UnsortedList(), selector)
            statusToKeep = append(statusToKeep, statusToAdd...)
        }
        eIPC.addAllocatorEgressIPAssignments(name, statusToKeep)
        if len(statusToAdd) > 0 || (len(statusToRemove) > 0 && new != nil) {
            if err := eIPC.patchEgressIP(ctx, name, eIPC.generateEgressIPPatches(name, new.Annotations, statusToKeep)...); err != nil {
                return err
            }
        }
    } else {
        // ... assign, then request the change through CloudPrivateIPConfig objects
        if err := eIPC.executeCloudPrivateIPConfigChange(ctx, name, statusToAdd, statusToRemove); err != nil {
            return err
        }
    }
    // ...
    return nil
}
```

**Purpose**: Compare the spec with the current status, decide which assignments to keep, remove or add, and patch `status.items`. It runs under `egressIPAssignmentMutex` because both the EgressIP and the egress node handlers call it.

---

#### `getSortedEgressData(selector)`

```go
func (eIPC *egressIPClusterController) getSortedEgressData(selector labels.Selector) ([]*egressNode, map[string]egressIPNodeStatus) {
    assignableNodes := []*egressNode{}
    allAllocations := make(map[string]egressIPNodeStatus)
    for _, eNode := range eIPC.nodeAllocator.cache {
        if selector.Matches(eNode.labels) && eNode.isHostCIDRsReady && eNode.isReady && eNode.knownReachable() {
            assignableNodes = append(assignableNodes, eNode)
        }
        // ... record existing allocations
    }
    sort.Slice(assignableNodes, func(i, j int) bool {
        return len(assignableNodes[i].allocations) < len(assignableNodes[j].allocations)
    })
    return assignableNodes, allAllocations
}
```

**Purpose**: Return the nodes eligible for assignment, sorted by how many egress IPs they already host. Nodes come from the in-memory allocator cache, not from an API list. The selector is the EgressIP's `egressNodeSelector`; when it is unset, `egressNodeSelectorFromSpec()` falls back to `DefaultEgressNodeSelector`, which matches nodes carrying the `k8s.ovn.org/egress-assignable` label.

---

#### `assignEgressIPs(name, egressIPs, selector)`

```go
func (eIPC *egressIPClusterController) assignEgressIPs(name string, egressIPs []string, selector labels.Selector) []egressipv1.EgressIPStatusItem {
    eIPC.nodeAllocator.Lock()
    defer eIPC.nodeAllocator.Unlock()
    assignments := []egressipv1.EgressIPStatusItem{}
    assignableNodes, existingAllocations := eIPC.getSortedEgressData(selector)
    // ...
    for _, egressIP := range egressIPs {
        eIP := net.ParseIP(egressIP)
        // ... skip IPs that conflict with a host address or are already allocated
        for i := 0; i < len(assignableNodes) && !assignmentSuccessful; i++ {
            eNode := assignableNodes[i]
            if eNode.getAllocationCountForEgressIP(name) > 0 {
                continue
            }
            // ... require a network on the node that can host the IP,
            // and respect the node's IP / IPv4 / IPv6 capacity
            assignments = append(assignments, egressipv1.EgressIPStatusItem{
                Node:     eNode.name,
                EgressIP: eIP.String(),
            })
            eNode.allocations[eIP.String()] = name
            assignmentSuccessful = true
            break
        }
    }
    // ... emit NoMatchingNodeFound / UnassignedRequest events when needed
    return assignments
}
```

**Purpose**: Select a node for each requested egress IP (load balancing)

**Algorithm**:
1. Take the assignable nodes in ascending order of existing allocations
2. Skip a node that already hosts another IP of the same EgressIP object
3. Skip a node with no network that can host the IP, or whose capacity is exhausted
4. Assign to the first node that passes; balancing is best effort, not guaranteed

---

#### `isReachable(nodeName, mgmtIPs, healthClient)`

```go
func (eIPC *egressIPClusterController) isReachable(nodeName string, mgmtIPs []net.IP, healthClient healthcheck.EgressIPHealthClient) bool {
    // Check if we need to do node reachability check
    if eIPC.egressIPTotalTimeout == 0 {
        return true
    }

    if eIPC.egressIPNodeHealthCheckPort == 0 {
        return isReachableLegacy(nodeName, mgmtIPs, eIPC.egressIPTotalTimeout)
    }
    return isReachableViaGRPC(mgmtIPs, healthClient, eIPC.egressIPNodeHealthCheckPort, eIPC.egressIPTotalTimeout)
}
```

**Purpose**: Check if a node is reachable for EgressIP assignment

**Health Check Methods**:
1. **gRPC**: used when `egressip-node-healthcheck-port` is set; `isReachableViaGRPC()` connects to, or probes, the node's health server on its management port IPs
2. **Legacy**: used when the port is not set; `isReachableLegacy()` dials the management port IPs until `egressip-reachability-total-timeout` expires

A total timeout of `0` disables the check and every node is treated as reachable.

---

### EgressIP Zone Controller (ovnkube-controller)

**File**: `go-controller/pkg/ovn/egressip.go` (type `EgressIPController`)

The default network controller's event handlers (`go-controller/pkg/ovn/default_network_controller.go`) call into this controller for EgressIP, namespace, pod and node events.

#### `reconcileEgressIP(old, new)`

```go
func (e *EgressIPController) reconcileEgressIP(old, new *egressipv1.EgressIP) (err error) {
    // ... diff old and new status items, namespace selector and pod selector
    // removed statuses: e.deleteEgressIPAssignments(name, statusToRemove)
    // added statuses:   e.addEgressIPAssignments(name, statusToAdd, mark, namespaceSelector, podSelector)
    // ...
}
```

**Purpose**: Configure the local NBDB for changes in an EgressIP's status and selectors. It does not process `spec.egressIPs`; that is the cluster manager's job.

`addEgressIPAssignments()` lists the namespaces matching the namespace selector, resolves each namespace's active network, and calls `addNamespaceEgressIPAssignments()`, which walks the matching pods and ends in `addPodEgressIPAssignment()` for each pod and status item.

---

#### `addPodEgressIPAssignment(ni, egressIPName, status, mark, pod, podIPs)`

```go
func (e *EgressIPController) addPodEgressIPAssignment(ni util.NetInfo, egressIPName string, status egressipv1.EgressIPStatusItem, mark util.EgressIPMark,
    pod *corev1.Pod, podIPs []*net.IPNet) (err error) {
    // ...
    isLocalEgressNode, loadedEgressNode := e.getNodeLocality(status.Node)
    isLocalPod, loadedPodNode := e.getNodeLocality(pod.Spec.NodeName)
    // ...
    nextHopIP, err := e.getNextHop(ni, status.Node, status.EgressIP, egressIPName, isLocalEgressNode, isOVNNetwork)
    // ...
    var ops []ovsdb.Operation
    if loadedEgressNode && isLocalEgressNode {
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
        // ...
    }
    // ...
    if loadedEgressNode && loadedPodNode {
        if isLocalPod || (isLocalEgressNode && ni.IsUserDefinedNetwork() && ni.TopologyType() == types.Layer2Topology) {
            ops, err = e.createReroutePolicyOps(ni, ops, podIPs, status, policyOpsMark, egressIPName, nextHopIP, routerName, pod.Namespace, pod.Name)
            // ...
        }
        // ...
    }
    _, err = libovsdbops.TransactAndCheck(e.nbClient, ops)
    return err
}
```

**Purpose**: Program one pod for one status item in a single NBDB transaction. What each zone writes depends on locality:

- **Zone of the egress node**: SNAT on that node's gateway router (default network), or a packet-mark policy for user-defined networks
- **Zone of the pod's node**: reroute policy on the cluster router that steers the pod's egress traffic towards the egress node

---

#### `createReroutePolicyOps(...)`

```go
func (e *EgressIPController) createReroutePolicyOps(ni util.NetInfo, ops []ovsdb.Operation, podIPNets []*net.IPNet, status egressipv1.EgressIPStatusItem,
    mark, egressIPName, nextHopIP, routerName, podNamespace, podName string) ([]ovsdb.Operation, error) {
    isEgressIPv6 := utilnet.IsIPv6String(status.EgressIP)
    ipFamily := getEIPIPFamily(isEgressIPv6)
    options := make(map[string]string)
    // ...
    dbIDs := getEgressIPLRPReRouteDbIDs(egressIPName, podNamespace, podName, ipFamily, ni.GetNetworkName(), e.controllerName)
    p := libovsdbops.GetPredicate[*nbdb.LogicalRouterPolicy](dbIDs, nil)
    var err error
    for _, podIPNet := range util.MatchAllIPNetFamily(isEgressIPv6, podIPNets) {
        lrp := nbdb.LogicalRouterPolicy{
            Match:       fmt.Sprintf("%s.src == %s", ipFamilyName(isEgressIPv6), podIPNet.IP.String()),
            Priority:    types.EgressIPReroutePriority,
            Nexthops:    []string{nextHopIP},
            Action:      nbdb.LogicalRouterPolicyActionReroute,
            ExternalIDs: dbIDs.GetExternalIDs(),
            Options:     options,
        }
        ops, err = libovsdbops.CreateOrAddNextHopsToLogicalRouterPolicyWithPredicateOps(e.nbClient, ops, routerName, &lrp, p)
        // ...
    }
    return ops, nil
}
```

**Purpose**: Create (or add a next hop to) the Logical_Router_Policy that reroutes pod traffic

**Logical_Router_Policy**:
- **Priority**: 100 (`types.EgressIPReroutePriority`)
- **Match**: `ip4.src == <pod-ip>`
- **Action**: `reroute`
- **Nexthops**: chosen by `getNextHop()`, not the egress IP itself: the egress node's gateway router IP when the egress node is local, the egress node's transit switch IP when it is in another zone, or the management port IP when the egress IP lives on a secondary host interface

---

#### `createNATRuleOps(...)`

```go
func (e *EgressIPController) createNATRuleOps(ni util.NetInfo, ops []ovsdb.Operation, podIPs []*net.IPNet, status egressipv1.EgressIPStatusItem,
    egressIPName, podNamespace, podName string) ([]ovsdb.Operation, error) {
    nats := make([]*nbdb.NAT, 0, len(podIPs))
    // ... for each pod IP of the same family as the egress IP:
    //     nat, err = e.buildSNATFromEgressIPStatus(ni, podIP.IP, status, egressIPName, podNamespace, podName)
    gwRouter := &nbdb.LogicalRouter{
        Name: ni.GetNetworkScopedGWRouterName(status.Node),
    }
    ops, err = libovsdbops.CreateOrUpdateNATsOps(e.nbClient, ops, gwRouter, nats...)
    // ...
    return ops, nil
}
```

**Purpose**: Create SNAT rules for the pod on the egress node's gateway router

**NAT Object** (built by `buildSNATFromEgressIPStatus()` via `libovsdbops.BuildSNAT()`):
- **Type**: `snat`
- **Logical_IP**: Pod IP (e.g., 10.244.1.5)
- **External_IP**: EgressIP (e.g., 192.168.1.100)
- **Logical_Port**: the egress node's management port name

---

#### Node and cloud integration

The zone controller does not call any cloud provider API and does not configure addresses on node interfaces.

- **Cloud platforms**: the cluster manager creates, updates and deletes `CloudPrivateIPConfig` objects in `executeCloudPrivateIPConfigChange()`. An external cloud-network-config-controller acts on those objects, and `reconcileCloudPrivateIPConfig()` updates the EgressIP status once the outcome is known.
- **Secondary host interfaces**: the ovnkube-node EgressIP controller in `go-controller/pkg/node/controllers/egressip/` (`syncEIP()`) configures the address, IP rules, routes and nftables rules on the node when an egress IP is hosted on a non-OVN host network.

---

## NBDB Schema

### Logical_Router_Policy Table

```
Logical_Router_Policy {
    uuid        : "lrp-uuid-123"
    priority    : 100
    match       : "ip4.src == 10.244.1.5"
    action      : "reroute"
    nexthops    : ["100.64.0.2"]   # egress node's gateway router IP (or its transit switch IP from another zone)
    external_ids: { ... }          # built by getEgressIPLRPReRouteDbIDs()
}
```

**Purpose**: Reroute traffic from pod to EgressIP node. The policy is attached to the cluster router (`ovn_cluster_router`).

**Logical Flow** (generated by northd):
```
table=lr_in_policy, priority=100, match=(ip4.src == 10.244.1.5), action=(reroute(100.64.0.2))
```

---

### NAT Table

```
NAT {
    uuid        : "nat-uuid-456"
    type        : "snat"
    logical_ip  : "10.244.1.5"
    external_ip : "192.168.1.100"
    logical_port: "k8s-node-1"     # egress node's management port
    external_ids: { ... }          # built by getEgressIPNATDbIDs()
}
```

**Purpose**: SNAT pod traffic to EgressIP

**Logical Flow** (generated by northd):
```
table=lr_out_snat, priority=100, match=(ip4.src == 10.244.1.5), action=(ct_snat(192.168.1.100))
```

---

## EgressIP CRD Status

**Before Assignment**:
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
status: {}
```

**After Assignment**:
```yaml
status:
  items:
  - node: node-1
    egressIP: 192.168.1.100
```

`EgressIPStatus` (`go-controller/pkg/crd/egressip/v1/types.go`) only carries `items`; it has no conditions.

---

## Packet Flow (EgressIP Traffic)

```mermaid
sequenceDiagram
    participant Pod as Pod<br/>(10.244.1.5)<br/>production namespace
    participant OVS1 as OVS br-int<br/>(Node 1 - pod node)
    participant GR1 as ovn_cluster_router<br/>(Node 1 zone)
    participant OVS2 as OVS br-int<br/>(Node 2 - EgressIP node)
    participant GR2 as Gateway Router<br/>(Node 2 - has EgressIP)
    participant Internet as Internet

    Note over Pod,Internet: Pod on Node 1, EgressIP assigned to Node 2

    Pod->>OVS1: Send packet to 8.8.8.8<br/>src: 10.244.1.5
    OVS1->>GR1: Forward to cluster router

    GR1->>GR1: Match Logical_Router_Policy:<br/>ip4.src == 10.244.1.5<br/>Action: reroute nexthop = Node 2 transit switch IP

    Note over GR1: Reroute to Node 2 (EgressIP node)

    GR1->>OVS2: GENEVE tunnel to Node 2<br/>src: 10.244.1.5, dst: 8.8.8.8
    OVS2->>GR2: Forward to gateway router

    GR2->>GR2: Match NAT SNAT:<br/>ip4.src == 10.244.1.5<br/>Action: ct_snat(192.168.1.100)

    GR2->>GR2: SNAT: src = 192.168.1.100

    GR2->>Internet: Packet<br/>src: 192.168.1.100, dst: 8.8.8.8

    Note over Internet: Internet sees source IP = 192.168.1.100

    Internet->>GR2: Response<br/>dst: 192.168.1.100
    GR2->>GR2: Reverse SNAT: dst = 10.244.1.5
    GR2->>OVS2: dst: 10.244.1.5
    OVS2->>OVS1: GENEVE tunnel to Node 1
    OVS1->>Pod: Deliver response
```

---

## High Availability

### Multiple Nodes for Same EgressIP

**EgressIP CRD**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: prod-egressip-ha
spec:
  egressIPs:
  - 192.168.1.100
  - 192.168.1.101  # Backup EgressIP
  namespaceSelector:
    matchLabels:
      name: production
```

**Status** (both assigned):
```yaml
status:
  items:
  - node: node-1
    egressIP: 192.168.1.100
  - node: node-2
    egressIP: 192.168.1.101
```

**Behavior**:
- Pods are assigned to **one** EgressIP (primary)
- If primary node fails, cluster-manager reassigns pods to backup EgressIP
- Automatic failover on node failure

---

### Node Failure Detection

**Health Check**: `checkEgressNodesReachability()` in `go-controller/pkg/clustermanager/egressip_controller.go` runs the iteration below on a ticker (`egressIPReachabilityCheckInterval`, 5 seconds):
```go
func checkEgressNodesReachabilityIterate(eIPC *egressIPClusterController) {
    // ...
    for _, eNode := range eIPC.nodeAllocator.cache {
        // Only probe nodes that could actually host an EgressIP
        if selectors.Matches(eNode.labels) && eNode.isHostCIDRsReady && eNode.isReady {
            wasReachable := eNode.knownReachable()
            isReachable := eIPC.isReachable(eNode.name, eNode.mgmtIPs, eNode.healthClient)
            if wasReachable && !isReachable {
                reAddOrDelete[eNode.name] = true
            } else if !wasReachable && isReachable {
                reAddOrDelete[eNode.name] = false
            }
            // ...
        }
        // ...
    }
    // ...
    for nodeName, shouldDelete := range reAddOrDelete {
        if shouldDelete {
            // ...
            if err := eIPC.deleteEgressNode(ctx, nodeName); err != nil {
                // ...
            }
        } else {
            // ... queue the node on retryEgressNodes so it is added back
        }
    }
    // ...
}
```

**Reassignment Flow**:
1. Cluster-manager detects node-1 is unhealthy
2. Removes node-1 from EgressIP status
3. Assigns EgressIP to node-2 (healthy node)
4. Zone controller on node-2 configures SNAT
5. Pods now egress via node-2

**Failover Time**: ~10-30 seconds (depends on health check interval)

---

## Cloud Provider Integration

This repository contains no cloud provider SDK calls. On cloud platforms (`util.PlatformTypeIsEgressIPCloudProvider()`), the cluster manager drives the cloud through `CloudPrivateIPConfig` objects (API group `cloud.network.openshift.io`):

1. `reconcileEgressIP()` picks nodes with `assignEgressIPs()` but does not patch the EgressIP status yet
2. `executeCloudPrivateIPConfigChange()` creates, updates or deletes one `CloudPrivateIPConfig` per egress IP, naming the target node
3. An external cloud-network-config-controller attaches or detaches the address on the node's cloud network interface and reports the result on the object
4. `reconcileCloudPrivateIPConfig()` (watched via `WatchCloudPrivateIPConfig()`) patches the EgressIP status once the assignment is confirmed, which triggers the zone controllers

The per-node capacity used during assignment comes from the node's egress IP configuration annotation, parsed by `util.GetNodeEIPConfig()`.

---

## Troubleshooting

### Check EgressIP Assignment

```bash
kubectl get egressip prod-egressip -o yaml
```

**Look for**:
- `status.items[].node`: Which node is assigned

---

### Check Logical_Router_Policy

```bash
# On EgressIP node
ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Logical_Router_Policy priority=100
```

**Expected**:
```
_uuid               : lrp-uuid-123
priority            : 100
match               : "ip4.src == 10.244.1.5"
action              : reroute
nexthops            : ["100.64.0.2"]
```

---

### Check NAT Rules

```bash
ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find NAT type=snat external_ip="192.168.1.100"
```

**Expected**:
```
_uuid       : nat-uuid-456
type        : snat
logical_ip  : "10.244.1.5"
external_ip : "192.168.1.100"
```

---

### Verify Traffic

**From pod in production namespace**:
```bash
kubectl exec -it pod-1 -n production -- curl ifconfig.me
```

**Expected**: `192.168.1.100` (EgressIP, not node IP)

---

## Performance Characteristics

### Latency Overhead

- **Same node** (pod on EgressIP node): < 50 µs (no reroute)
- **Different node** (pod rerouted): +100-200 µs (GENEVE tunnel + SNAT)

### Throughput

- **No bottleneck**: EgressIP is distributed (not centralized NAT gateway)
- **Throughput**: Limited by node NIC (typically 1-10 Gbps)

---

## References

- **Parent**: [C3: Cluster Manager](../components/cluster-manager.md) - EgressIP Cluster Controller
- **Parent**: [C3: OVN Controller](../components/ovn-controller.md) - EgressIP Zone Controller
- **Code**:
  - Cluster Controller: `go-controller/pkg/clustermanager/egressip_controller.go`, `go-controller/pkg/clustermanager/egressip_event_handler.go`
  - Zone Controller: `go-controller/pkg/ovn/egressip.go`
  - Node Controller (secondary host interfaces): `go-controller/pkg/node/controllers/egressip/`
- **CRD**: `go-controller/pkg/crd/egressip/v1/types.go`

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C4 Code - EgressIP Allocation (Interconnect Mode) |

<!-- code-validated: d1130b92a 2026-12-01 -->
