---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# APB Route Node Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Node-Level (ovnkube-node)
> **Scope**: Per-node
> **API Version**: k8s.ovn.org/v1
> **Status**: Production

---

## Overview

The **Admin Policy Based Route (APB Route) Node Controller** manages **conntrack (connection tracking) cleanup** for pods using policy-based external gateways. When gateway IPs are removed from **AdminPolicyBasedExternalRoute** policies, the controller ensures **stale conntrack entries** are deleted to prevent traffic from continuing to flow to removed gateways.

This is the **third tier** in the three-tier APB Route architecture:
- **Tier 1** (Cluster Manager): Aggregates status from zone controllers
- **Tier 2** (Zone Controller): Configures **OVN static routes** and **logical router policies**
- **Tier 3** (Node Controller): Manages **conntrack cleanup** (this controller)

### Purpose

Ensure correct ECMP (Equal Cost Multi-Path) behavior when gateway IPs change by:
- **Deleting** conntrack entries for removed gateway IPs
- **Preventing** stale connections from persisting to old gateways
- **Coordinating** with zone controller's OVN route changes

### Key Difference from APB Route Master Controller

| Feature | APB Route Master (Zone) | APB Route Node |
|---------|-------------------------|----------------|
| **Scope** | Zone-local (per-zone logical routers) | Node-local (per-node conntrack table) |
| **Managed Resource** | Logical_Router_Static_Route, Logical_Router_Policy | Conntrack entries |
| **Operation** | Creates/deletes OVN static routes | Deletes conntrack entries |
| **Client Interface** | northBoundClient (NBDB operations) | conntrackClient (conntrack operations) |
| **Gateway IP Addition** | Creates static routes in NBDB | No-op (no conntrack entry creation) |
| **Gateway IP Deletion** | Deletes static routes from NBDB | Deletes conntrack entries |

### Deployment

| Attribute | Value |
|-----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` (shared with zone controllers) |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Per-node (local conntrack table) |
| **Metrics Port** | 9107 |
| **Leader Election** | No (per-node independent operation) |

### API Versions

- **AdminPolicyBasedExternalRoute**: `k8s.ovn.org/v1` (CRD, cluster-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/apbroute/node_controller.go` | Node controller wrapper (60 lines) |
| `go-controller/pkg/ovn/controller/apbroute/external_controller.go` | Shared policy manager (830 lines) |
| `go-controller/pkg/ovn/controller/apbroute/network_client.go` | conntrackClient implementation (680 lines) |
| `go-controller/pkg/crd/adminpolicybasedroute/v1/types.go` | AdminPolicyBasedExternalRoute CRD definitions |

### Metrics Port

Exposes Prometheus metrics on port **9107** (shared with other node controllers).

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph "Cluster Manager (Tier 1)"
        SM[Status Manager]
    end

    subgraph "Zone Controller (Tier 2)"
        APBM[APB Route Master Controller]
        NBDB[OVN NBDB]
    end

    subgraph "Node Controller (Tier 3, ovnkube-node)"
        APBN[APB Route Node Controller]
        MGR[External Policy Manager]
        CTC[conntrackClient]
    end

    subgraph "Kubernetes API"
        APBR[AdminPolicyBasedExternalRoute CRD]
        NS[Namespace]
        POD[Pod]
    end

    subgraph "Linux Kernel (Node)"
        CT[Conntrack Table]
    end

    APBM -->|creates static routes| NBDB
    SM -->|aggregates status| APBR

    APBN -->|watches| APBR
    APBN -->|watches| NS
    APBN -->|watches| POD

    APBN -->|uses| MGR
    MGR -->|uses| CTC

    CTC -->|deletes entries| CT

    style APBN fill:#326CE5,stroke:#FFF,color:#FFF
    style MGR fill:#8B4513,stroke:#FFF,color:#FFF
    style CTC fill:#8B4513,stroke:#FFF,color:#FFF
```

### Watches

The APB Route node controller watches:

| Resource | Event Types | Purpose |
|----------|-------------|---------|
| **AdminPolicyBasedExternalRoute** | Add/Update/Delete | Policy changes affecting gateway IPs |
| **Namespace** | Add/Update/Delete | Namespace selector changes |
| **Pod** | Add/Update/Delete | Gateway pod or target pod changes |

### Manages

The controller manages the following Linux resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **Conntrack entries** | Per connection | ECMP connection state for gateway IPs |

### Dependencies

**Upstream** (depends on):
- **APB Route Master Controller** - Creates OVN static routes to gateways
- **Kubernetes API Server** - AdminPolicyBasedExternalRoute CRD, Namespace, Pod
- **conntrack** - Connection tracking subsystem

**Downstream** (consumed by):
- **Kernel conntrack** - Removes stale gateway IP entries
- **Kernel ECMP routing** - Uses conntrack for flow affinity

---

## Reconciliation Logic

### Policy Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> Dequeue: Policy event
    Dequeue --> GetPolicy: Get AdminPolicyBasedExternalRoute
    GetPolicy --> ParseSpec: Parse policy spec

    ParseSpec --> ProcessStaticHops: Process staticHops[]
    ParseSpec --> ProcessDynamicHops: Process dynamicHops[]

    ProcessStaticHops --> GetStaticGWIPs: Extract gateway IPs
    ProcessDynamicHops --> GetGatewayPods: Get pods matching selectors
    GetGatewayPods --> GetDynamicGWIPs: Extract IPs from pods

    GetStaticGWIPs --> GetTargetNamespaces: Match namespace selector
    GetDynamicGWIPs --> GetTargetNamespaces

    GetTargetNamespaces --> GetTargetPods: Get all pods in namespaces
    GetTargetPods --> CalculateToKeep: Union of all gateway IPs

    CalculateToKeep --> DeleteConntrack: Delete conntrack for pod
    DeleteConntrack --> [*]
```

### Pod Event Flow

```mermaid
stateDiagram-v2
    [*] --> PodEvent: Pod changed
    PodEvent --> FindPolicies: Find policies selecting pod
    FindPolicies --> NoPolicies: No policies match
    NoPolicies --> [*]: Skip

    FindPolicies --> HasPolicies: Policies match
    HasPolicies --> RequeuePolicies: Requeue each policy
    RequeuePolicies --> [*]
```

### Namespace Event Flow

```mermaid
stateDiagram-v2
    [*] --> NSEvent: Namespace changed
    NSEvent --> FindPolicies: Find policies with namespace selector
    FindPolicies --> NoPolicies: No policies match
    NoPolicies --> [*]: Skip

    FindPolicies --> HasPolicies: Policies match
    HasPolicies --> RequeuePolicies: Requeue each policy
    RequeuePolicies --> [*]
```

### Conntrack Deletion Process

```mermaid
stateDiagram-v2
    [*] --> GetPod: Get pod from lister
    GetPod --> NoOp: Pod not found / conntrack disabled
    NoOp --> [*]: Skip cleanup

    GetPod --> HasPod: Pod exists
    HasPod --> BuildAllowList: Build allowed gateway IPs
    BuildAllowList --> GetConntrackEntries: List conntrack entries for pod

    GetConntrackEntries --> FilterEntries: Filter entries to gateway IPs
    FilterEntries --> CheckAllowList: For each gateway IP
    CheckAllowList --> InAllowList: IP in allow list
    InAllowList --> KeepEntry: Keep conntrack entry

    CheckAllowList --> NotInAllowList: IP not in allow list
    NotInAllowList --> DeleteEntry: Delete conntrack entry

    KeepEntry --> [*]
    DeleteEntry --> [*]
```

---

## Code-Level Details

### Controller Structure

```go
// go-controller/pkg/ovn/controller/apbroute/node_controller.go

type ExternalGatewayNodeController struct {
    stopCh <-chan struct{}

    // Shared policy manager (also used by master controller)
    mgr *externalPolicyManager
}

// go-controller/pkg/ovn/controller/apbroute/network_client.go

// networkClient interface defines operations for gateway IP management
type networkClient interface {
    deleteGatewayIPs(podNsName ktypes.NamespacedName, toBeDeletedGWIPs, toBeKept sets.Set[string]) error
    addGatewayIPs(pod *corev1.Pod, egress *gateway_info.GatewayInfoList) (bool, error)
}

// conntrackClient implements networkClient for node controller
// It only performs conntrack cleanup (deleteGatewayIPs)
type conntrackClient struct {
    podLister corev1listers.PodLister
}
```

**Architecture Notes**:

1. **Shared Policy Manager**: Both node and master controllers use the same `externalPolicyManager` for policy reconciliation logic
2. **Different Network Clients**:
   - Master controller uses `northBoundClient` (NBDB operations)
   - Node controller uses `conntrackClient` (conntrack operations)
3. **Polymorphism**: The `networkClient` interface allows the same reconciliation logic to perform different actions (NBDB vs conntrack) based on controller type

### Key Functions

#### 1. Controller Initialization

```go
func NewExternalNodeController(
    podInformer coreinformers.PodInformer,
    namespaceInformer coreinformers.NamespaceInformer,
    apbRouteInformer adminpolicybasedrouteinformer.AdminPolicyBasedExternalRouteInformer,
    stopCh <-chan struct{},
) (*ExternalGatewayNodeController, error)
```

**Purpose**: Create and initialize the APB Route node controller.

**Process**:
1. Create `conntrackClient` with pod lister
2. Create `externalPolicyManager` with:
   - Pod, Namespace, AdminPolicyBasedExternalRoute informers
   - `conntrackClient` as the network client
   - `nil` for status update function (only master controller updates status)
3. Return controller with initialized manager

**Differences from Master Controller**:
```go
// Master controller constructor (master_controller.go)
func NewExternalMasterController(
    apbRoutePolicyClient adminpolicybasedrouteclient.Interface,
    stopCh <-chan struct{},
    podInformer coreinformers.PodInformer,
    namespaceInformer coreinformers.NamespaceInformer,
    apbRouteInformer adminpolicybasedrouteinformer.AdminPolicyBasedExternalRouteInformer,
    nodeLister corev1listers.NodeLister,
    nbClient libovsdbclient.Client,
    addressSetFactory addressset.AddressSetFactory,
    controllerName string,
    nodeName string,
) (*ExternalGatewayMasterController, error)

// Node controller constructor (node_controller.go)
func NewExternalNodeController(
    podInformer coreinformers.PodInformer,
    namespaceInformer coreinformers.NamespaceInformer,
    apbRouteInformer adminpolicybasedrouteinformer.AdminPolicyBasedExternalRouteInformer,
    stopCh <-chan struct{},
) (*ExternalGatewayNodeController, error) {

    c := &ExternalGatewayNodeController{
        stopCh: stopCh,
        mgr: newExternalPolicyManager(
            stopCh,
            podInformer,
            namespaceInformer,
            apbRouteInformer,
            &conntrackClient{podLister: podInformer.Lister()},
            nil),
    }

    return c, nil
}
// Uses conntrackClient as the network client
// Uses nil for updatePolicyStatusFunc (no status updates)
```

---

#### 2. Controller Run

```go
func (c *ExternalGatewayNodeController) Run(wg *sync.WaitGroup, threadiness int) error
```

**Purpose**: Start the controller and workers.

**Process**:
1. Log startup message
2. Delegate to `mgr.Run(wg, threadiness)`
   - Registers event handlers for Pod, Namespace, AdminPolicyBasedExternalRoute
   - Starts worker threads (policy, pod, namespace queues)
   - Waits for stop signal

**Worker Threads**:
- **Policy worker**: Processes AdminPolicyBasedExternalRoute events
- **Pod worker**: Processes Pod events (gateway pods or target pods)
- **Namespace worker**: Processes Namespace events (namespace selector changes)

---

#### 3. Gateway IP Deletion (conntrackClient)

```go
func (c *conntrackClient) deleteGatewayIPs(podNsName ktypes.NamespacedName, _, toBeKept sets.Set[string]) error
```

**Purpose**: Delete conntrack entries for removed gateway IPs.

**Parameters**:
- `podNsName`: Target pod namespace and name
- `toBeDeletedGWIPs`: Gateway IPs that were removed (UNUSED - parameter exists for interface compatibility)
- `toBeKept`: Gateway IPs that should remain (used as allow-list)

**Process**:
```go
func (c *conntrackClient) deleteGatewayIPs(podNsName ktypes.NamespacedName, _, toBeKept sets.Set[string]) error {
    // loop through all the IPs on the annotations; ARP for their MACs and form an allowlist
    return util.SyncConntrackForExternalGateways(toBeKept, nil, func() ([]*corev1.Pod, error) {
        pod, err := c.podLister.Pods(podNsName.Namespace).Get(podNsName.Name)
        return []*corev1.Pod{pod}, err
    })
}
```

**Why `toBeDeletedGWIPs` is unused**:

The conntrack sync function uses an **allow-list approach**: it resolves the MAC addresses of the gateway IPs in `toBeKept` (ECMP conntrack flows carry the next-hop MAC as a conntrack label) and deletes the pod's conntrack entries whose label does not match any of those MACs. This is more robust than explicitly tracking which IPs to delete because:
1. Handles stale entries from previous policy changes
2. Avoids race conditions if multiple policies affect the same pod
3. Ensures final state matches current policy (not just delta)

**Example**:
```go
// Policy change: Remove gateway 192.168.1.10, keep 192.168.1.20
//   podNsName:        default/my-pod
//   toBeDeletedGWIPs: {"192.168.1.10"}  // UNUSED
//   toBeKept:         {"192.168.1.20"}  // USED as allow-list
//
// SyncConntrackForExternalGateways will:
// 1. Resolve the MAC address of 192.168.1.20 and convert it to a conntrack label
// 2. For each IP of default/my-pod, delete the conntrack entries (matched on the
//    original destination IP field) whose label is not in the allow-list of MAC labels
// 3. Result: Only conntrack entries labelled with the MAC of 192.168.1.20 remain
```

---

#### 4. Gateway IP Addition (conntrackClient)

```go
func (c *conntrackClient) addGatewayIPs(_ *corev1.Pod, _ *gateway_info.GatewayInfoList) (bool, error)
```

**Purpose**: No-op for conntrack client (conntrack entries are created automatically by kernel).

**Returns**: `(true, nil)` - Always succeeds without doing anything

**Why no-op?**

Conntrack entries are created automatically by the Linux kernel when packets are sent. The node controller only needs to **delete** stale entries when gateways are removed; it does NOT need to pre-create entries when gateways are added.

**Comparison with master controller**:
```go
// Master controller's northBoundClient.addGatewayIPs (abbreviated)
func (nb *northBoundClient) addGatewayIPs(pod *corev1.Pod, egress *gateway_info.GatewayInfoList) (bool, error) {
    if util.PodCompleted(pod) || util.PodWantsHostNetwork(pod) {
        return false, nil
    }
    // ... build podIPs from pod.Status.PodIPs; return false if there are none ...
    // ... delete per-pod SNATs when config.Gateway.DisableSNATMultipleGWs is set ...
    podNsName := ktypes.NamespacedName{Namespace: pod.Namespace, Name: pod.Name}
    return true, nb.addGWRoutesForPod(egress.Elems(), podIPs, podNsName, pod.Spec.NodeName, util.GetGatewayRouterFromNode(pod.Spec.NodeName))
}

// Node controller's conntrackClient.addGatewayIPs
// addGatewayIPs is a NOP (no operation) in the conntrack client as it does not add any entry to the conntrack table.
func (c *conntrackClient) addGatewayIPs(_ *corev1.Pod, _ *gateway_info.GatewayInfoList) (bool, error) {
    return true, nil
}
```

---

#### 5. Get Gateway IPs for Namespace

```go
func (c *ExternalGatewayNodeController) GetAdminPolicyBasedExternalRouteIPsForTargetNamespace(namespaceName string) (sets.Set[string], error)
```

**Purpose**: Get all gateway IPs (static + dynamic) for a target namespace.

**Process**:
1. Get dynamic gateway IPs:
   ```go
   gwIPs, _ := c.mgr.getDynamicGatewayIPsForTargetNamespace(namespaceName)
   ```
2. Get static gateway IPs:
   ```go
   staticIPs, _ := c.mgr.getStaticGatewayIPsForTargetNamespace(namespaceName)
   ```
3. Return union of both sets

**Use Case**: Called by annotation logic to determine which gateway IPs are managed by AdminPolicyBasedExternalRoute CRs vs annotations. This prevents duplicating gateway IPs when both CRs and annotations are used.

**Example**:
```yaml
# AdminPolicyBasedExternalRoute
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: policy1
spec:
  from:
    namespaceSelector:
      matchLabels:
        egress: "external"
  nextHops:
    staticHops:
    - ip: 192.168.1.10
    dynamicHops:
    - namespaceSelector:
        matchLabels:
          role: gateway
      podSelector:
        matchLabels:
          app: gateway
```

```go
// Get gateway IPs for namespace "app-namespace"
gwIPs, _ := c.GetAdminPolicyBasedExternalRouteIPsForTargetNamespace("app-namespace")
// Returns: {"192.168.1.10", "10.244.1.5", "10.244.2.10"}
//   - 192.168.1.10: Static hop
//   - 10.244.1.5, 10.244.2.10: IPs of gateway pods matching dynamicHops selectors
```

---

## Component Details

### 1. Conntrack Management

**Purpose**: Ensure stale conntrack entries are cleaned up when gateway IPs are removed from policies.

**Problem**: ECMP (Equal Cost Multi-Path) and Conntrack

When multiple gateway IPs are configured for a pod, the Linux kernel uses **ECMP routing** to distribute connections across gateways. The kernel creates **conntrack entries** to maintain connection affinity: once a connection is established through a specific gateway, all packets for that connection continue using the same gateway.

**Issue**: When a gateway IP is removed from the policy (e.g., gateway pod deleted, policy updated), the **OVN static routes are deleted** by the master controller, but **conntrack entries persist**. This causes:
1. New connections: Correctly use remaining gateways (OVN routes point to valid gateways)
2. Existing connections: Continue using removed gateway (conntrack entry still exists)
3. Result: Packets sent to removed gateway are dropped, connections break

**Solution**: The node controller **deletes conntrack entries** for removed gateways to force the kernel to establish new connections through valid gateways.

**Lifecycle**:

1. **Initial state**:
   ```bash
   # Policy with 3 gateways
   staticHops: [192.168.1.10, 192.168.1.20, 192.168.1.30]

   # Conntrack entries for pod 10.244.1.5
   conntrack -L | grep 10.244.1.5
   # tcp  ESTABLISHED  src=10.244.1.5 dst=8.8.8.8 sport=12345 dport=80 src=8.8.8.8 dst=192.168.1.10 sport=80 dport=12345
   # tcp  ESTABLISHED  src=10.244.1.5 dst=8.8.4.4 sport=12346 dport=80 src=8.8.4.4 dst=192.168.1.20 sport=80 dport=12346
   ```

2. **Gateway removed**:
   ```bash
   # Policy updated: remove 192.168.1.10
   staticHops: [192.168.1.20, 192.168.1.30]

   # Master controller: Deletes OVN static routes for 192.168.1.10
   # Node controller: Deletes conntrack entries for 192.168.1.10
   ```

3. **After cleanup**:
   ```bash
   # Conntrack entries for pod 10.244.1.5
   conntrack -L | grep 10.244.1.5
   # tcp  ESTABLISHED  src=10.244.1.5 dst=8.8.4.4 sport=12346 dport=80 src=8.8.4.4 dst=192.168.1.20 sport=80 dport=12346
   # Entry for 192.168.1.10 deleted!

   # New connections from pod: Only use 192.168.1.20 or 192.168.1.30
   ```

**Implementation**:

```go
// go-controller/pkg/util/external_gw_conntrack.go (abbreviated)
func SyncConntrackForExternalGateways(gwIPsToKeep sets.Set[string], isPodInLocalZone func(pod *corev1.Pod) (bool, error),
    podsGetter func() ([]*corev1.Pod, error)) error {
    // ... split gwIPsToKeep into IPv4 and IPv6 ...

    // Resolve the MAC addresses of the gateways to keep; ECMP conntrack
    // flows carry the next hop MAC as a label
    ipv4Macs, err := getIPv4Macs(ipv4IPs...)
    // ...
    ipv6Macs, err := getIPv6Macs(ipv6IPs...)
    // ...
    validNextHopMACs := [][]byte{}
    for _, mac := range append(ipv4Macs, ipv6Macs...) {
        validNextHopMACs = append(validNextHopMACs, convertMacToLabel(mac))
    }
    // With no MACs to keep, use a label that matches nothing so that every
    // labelled entry of the pods is purged
    if len(validNextHopMACs) == 0 {
        validNextHopMACs = append(validNextHopMACs, []byte("does-not-contain-anything"))
    }

    pods, err := podsGetter()
    // ...
    for _, pod := range pods {
        // ... skip pods outside the local zone when isPodInLocalZone is set ...
        podIPs, err := GetPodIPsOfNetwork(pod, &DefaultNetInfo{}, nil)
        // ...
        for _, podIP := range podIPs {
            // delete entries whose label is not in the allowlist of MACs
            _, err := DeleteConntrack(podIP.String(), 0, "", netlink.ConntrackOrigDstIP, validNextHopMACs)
            // ...
        }
    }

    return utilerrors.Join(errs...)
}
```

**Example Scenario**:

```
# Initial setup
Pod: 10.244.1.5
Policy gateways: [192.168.1.10, 192.168.1.20, 192.168.1.30]

# Traffic flow
Pod 10.244.1.5 → 8.8.8.8
├─ OVN routes to 192.168.1.10 (ECMP selection)
└─ Conntrack entry: 10.244.1.5:12345 → 8.8.8.8:80 via 192.168.1.10

Pod 10.244.1.5 → 8.8.4.4
├─ OVN routes to 192.168.1.20 (ECMP selection)
└─ Conntrack entry: 10.244.1.5:12346 → 8.8.4.4:80 via 192.168.1.20

# Policy update: Remove 192.168.1.10
Master controller: Deletes OVN static routes for 192.168.1.10
Node controller: Calls deleteGatewayIPs(
    podNsName: "default/my-pod",
    toBeKept: {"192.168.1.20", "192.168.1.30"}
)

# Conntrack sync:
1. List conntrack entries for 10.244.1.5
2. Entry 1: gwIP=192.168.1.10 → NOT in toBeKept → DELETE
3. Entry 2: gwIP=192.168.1.20 → IN toBeKept → KEEP

# Result:
Existing connection to 8.8.8.8: BROKEN (conntrack deleted, pod retries → uses valid gateway)
Existing connection to 8.8.4.4: CONTINUES (conntrack kept, using valid gateway 192.168.1.20)
New connections: Always use valid gateways (192.168.1.20 or 192.168.1.30)
```

---

### 2. Shared Policy Manager

**Purpose**: Reuse policy reconciliation logic between master and node controllers.

**Architecture**:

The `externalPolicyManager` is a shared component used by both APB Route controllers:
- **Master controller**: Uses `northBoundClient` to create OVN resources
- **Node controller**: Uses `conntrackClient` to clean up conntrack

**Common Logic** (in externalPolicyManager):
1. Watch AdminPolicyBasedExternalRoute, Pod, Namespace
2. Build policy configuration (parse `staticHops`, `dynamicHops`, selectors)
3. Find target pods and gateway IPs
4. Call `networkClient.deleteGatewayIPs()` and `networkClient.addGatewayIPs()`

**Different Implementations** (networkClient interface):

```go
// Both clients implement the same interface (network_client.go)
type networkClient interface {
    deleteGatewayIPs(podNsName ktypes.NamespacedName, toBeDeletedGWIPs, toBeKept sets.Set[string]) error
    addGatewayIPs(pod *corev1.Pod, egress *gateway_info.GatewayInfoList) (bool, error)
}

// Master controller
type northBoundClient struct {
    routeLister adminpolicybasedroutelisters.AdminPolicyBasedExternalRouteLister
    nodeLister  corev1listers.NodeLister
    podLister   corev1listers.PodLister
    // NorthBound client interface
    nbClient libovsdbclient.Client

    // An address set factory that creates address sets
    addressSetFactory        addressset.AddressSetFactory
    externalGatewayRouteInfo *ExternalGatewayRouteInfoCache

    controllerName string

    nodeName string
}

// deleteGatewayIPs: removes the pod's static routes towards toBeDeletedGWIPs (deletePodGWRoute)
func (nb *northBoundClient) deleteGatewayIPs(podNsName ktypes.NamespacedName, toBeDeletedGWIPs, _ sets.Set[string]) error

// addGatewayIPs: adds the gateway routes for the pod (addGWRoutesForPod)
func (nb *northBoundClient) addGatewayIPs(pod *corev1.Pod, egress *gateway_info.GatewayInfoList) (bool, error)

// Node controller
type conntrackClient struct {
    podLister corev1listers.PodLister
}

// deleteGatewayIPs: deletes conntrack entries for the pod (allow-list = toBeKept)
func (c *conntrackClient) deleteGatewayIPs(podNsName ktypes.NamespacedName, _, toBeKept sets.Set[string]) error

// addGatewayIPs: no-op, the kernel creates conntrack entries automatically
func (c *conntrackClient) addGatewayIPs(_ *corev1.Pod, _ *gateway_info.GatewayInfoList) (bool, error)
```

**Benefits**:
1. **Code reuse**: Policy parsing, selector matching, event handling shared
2. **Consistency**: Both controllers react to the same events with consistent logic
3. **Maintainability**: Bug fixes in policy logic benefit both controllers

**Example**: Policy deletion

```go
// externalPolicyManager (shared), abbreviated
func (m *externalPolicyManager) syncRoutePolicy(policyName string) (sets.Set[string], error) {
    // gwIPs are used to update policy status with the latest applied config
    gwIPs := sets.New[string]()
    return gwIPs, m.routePolicySyncCache.DoWithLock(policyName, func(policyName string) error {
        updatedPolicyObj, err = m.routeLister.Get(policyName)
        // ...
        var updatedPolicy *routePolicyConfig
        if apierrors.IsNotFound(err) || !updatedPolicyObj.DeletionTimestamp.IsZero() {
            // policy deleted
            updatedPolicy = nil
            m.deletePolicyRefObjects(policyName)
        } else {
            updatedPolicy, err = m.getPolicyConfigAndUpdatePolicyRefs(updatedPolicyObj, true)
            // ...
        }

        existingPolicy, found := m.routePolicySyncCache.Load(policyName)
        // ...

        // cleans up stale gateways present in existingPolicy but not in updatedPolicy
        // and creates the new ones, through the networkClient
        err = m.updateRoutePolicy(existingPolicy, updatedPolicy)
        // ...
        return nil
    })
}

// Master controller result for a deleted policy:
// - Deletes OVN static routes for all target pods

// Node controller result for a deleted policy:
// - Deletes conntrack entries for all target pods
```

---

### 3. Policy Referenced Objects Cache

**Purpose**: Track which namespaces and pods are selected by each policy for efficient cleanup.

**Data Structure**:

```go
type policyReferencedObjects struct {
    targetNamespaces    sets.Set[string]                // Namespaces matching from.namespaceSelector
    dynamicGWNamespaces sets.Set[string]                // Namespaces matching dynamicHops[].namespaceSelector
    dynamicGWPods       sets.Set[ktypes.NamespacedName] // Pods matching dynamicHops selectors
}

// field of externalPolicyManager, guarded by policyReferencedObjectsLock
policyReferencedObjects map[string]*policyReferencedObjects // policyName → referenced objects
```

**Lifecycle**:

1. **Policy reconciliation**: Update referenced objects
   ```go
   func (m *externalPolicyManager) syncRoutePolicy(policyName) {
       // Build new policy config
       newConfig := getPolicyConfigAndUpdatePolicyRefs(policy)

       // This function updates policyReferencedObjects[policyName] with:
       // - targetNamespaces: namespaces matching from.namespaceSelector
       // - dynamicGWNamespaces: namespaces matching dynamicHops[].namespaceSelector
       // - dynamicGWPods: pods matching dynamicHops selectors
   }
   ```

2. **Namespace event**: Find affected policies
   ```go
   func (m *externalPolicyManager) getPoliciesForNamespaceChange(ns) (sets.Set[string], error) {
       policyNames := sets.New[string]()

       // Check current policies (namespace matches selector NOW)
       for _, policy := range allPolicies {
           if targetNsSel.Matches(ns.Labels) {
               policyNames.Insert(policy.Name)
           }
       }

       // Check cached policies (namespace matched selector BEFORE)
       for policyName, policyRefs := range m.policyReferencedObjects {
           if policyRefs.targetNamespaces.Has(ns.Name) ||
              policyRefs.dynamicGWNamespaces.Has(ns.Name) {
               policyNames.Insert(policyName)
           }
       }

       return policyNames, nil
   }
   ```

3. **Pod event**: Find affected policies
   ```go
   func (m *externalPolicyManager) getPoliciesForPodChange(pod) (sets.Set[string], error) {
       policyNames := sets.New[string]()

       // Check current policies (pod matches selector NOW)
       for _, policy := range allPolicies {
           if targetNsSel.Matches(podNs.Labels) ||
              (gwNsSel.Matches(podNs.Labels) && gwPodSel.Matches(pod.Labels)) {
               policyNames.Insert(policy.Name)
           }
       }

       // Check cached policies (pod matched selector BEFORE)
       for policyName, policyRefs := range m.policyReferencedObjects {
           if policyRefs.targetNamespaces.Has(podNs.Name) ||
              policyRefs.dynamicGWPods.Has(getPodNamespacedName(pod)) {
               policyNames.Insert(policyName)
           }
       }

       return policyNames, nil
   }
   ```

**Why needed?**

Without the cache, when a namespace/pod changes, the controller would only know about policies that **currently** match the namespace/pod. It wouldn't know about policies that **previously** matched and need cleanup.

**Example**:

```yaml
# Policy
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: policy1
spec:
  from:
    namespaceSelector:
      matchLabels:
        egress: "external"
  nextHops:
    staticHops:
    - ip: 192.168.1.10
```

```
# Initial state
Namespace "app-ns": labels={egress: "external"}
policyReferencedObjects["policy1"].targetNamespaces = {"app-ns"}

# Namespace label removed
Namespace "app-ns": labels={} (egress label removed)

# Without cache:
getPoliciesForNamespaceChange("app-ns"):
  - Check current policies: policy1.from.namespaceSelector does NOT match app-ns
  - Result: [] (empty set)
  - Problem: policy1 is NOT requeued, conntrack entries NOT cleaned up!

# With cache:
getPoliciesForNamespaceChange("app-ns"):
  - Check current policies: policy1.from.namespaceSelector does NOT match app-ns
  - Check cached policies: policyReferencedObjects["policy1"].targetNamespaces contains "app-ns"
  - Result: ["policy1"]
  - Success: policy1 is requeued, conntrack entries cleaned up!
```

---

### 4. Namespace and Pod Event Handling

**Purpose**: Requeue affected policies when namespaces or pods change.

**Namespace Changes**:

When a namespace's labels change, it may:
1. Start matching a policy's `from.namespaceSelector` → Add gateway routes for pods
2. Stop matching a policy's `from.namespaceSelector` → Remove gateway routes for pods
3. Start matching a policy's `dynamicHops[].namespaceSelector` → Add gateway IPs
4. Stop matching a policy's `dynamicHops[].namespaceSelector` → Remove gateway IPs

The controller must find all affected policies and requeue them for reconciliation.

**Process**:
```go
func (m *externalPolicyManager) syncNamespace(namespace *corev1.Namespace, routeQueue workqueue.TypedRateLimitingInterface[string]) error {
    policyKeys, err := m.getPoliciesForNamespaceChange(namespace)
    if err != nil {
        return err
    }

    klog.V(5).Infof("APB queuing policies: %v for namespace: %s", policyKeys, namespace.Name)
    for policyKey := range policyKeys {
        routeQueue.Add(policyKey)
    }

    return nil
}
```

**Pod Changes**:

When a pod changes (labels, IPs, deletion), it may:
1. Start matching a policy's target namespace → Add gateway routes for pod
2. Stop matching a policy's target namespace → Remove gateway routes for pod
3. Start matching a policy's `dynamicHops` selectors → Add pod IPs as gateways
4. Stop matching a policy's `dynamicHops` selectors → Remove pod IPs as gateways
5. IPs change (multus network) → Update gateway IPs in static routes

The controller must find all affected policies and requeue them.

**Process**:
```go
func (m *externalPolicyManager) syncPod(pod *corev1.Pod, routeQueue workqueue.TypedRateLimitingInterface[string]) error {
    policyKeys, err := m.getPoliciesForPodChange(pod)
    if err != nil {
        return err
    }
    klog.V(5).Infof("APB queuing policies: %v for pod: %s/%s", policyKeys, pod.Namespace, pod.Name)
    for policyName := range policyKeys {
        routeQueue.Add(policyName)
    }

    return nil
}
```

**Update Filters**:

Not all pod/namespace changes require policy reconciliation. The controller filters updates to avoid unnecessary work:

**Namespace**:
```go
func (m *externalPolicyManager) onNamespaceUpdate(oldObj, newObj interface{}) {
    // ... type assertions to *corev1.Namespace ...
    if oldNamespace.ResourceVersion == newNamespace.ResourceVersion || !newNamespace.GetDeletionTimestamp().IsZero() {
        return // Skip: no change or being deleted
    }
    m.namespaceQueue.Add(newNamespace)
}
```

**Pod**:
```go
func (m *externalPolicyManager) onPodUpdate(oldObj, newObj interface{}) {
    // ... type assertions to *corev1.Pod (o = old, n = new) ...

    // if labels AND assigned Pod IPs AND the multus network status annotations AND
    // pod PodReady condition AND deletion timestamp (PodTerminating) are
    // the same, skip processing changes to the pod.
    if reflect.DeepEqual(o.Labels, n.Labels) &&
        reflect.DeepEqual(o.Status.PodIPs, n.Status.PodIPs) &&
        reflect.DeepEqual(o.Annotations[nettypes.NetworkStatusAnnot], n.Annotations[nettypes.NetworkStatusAnnot]) &&
        reflect.DeepEqual(v1pod.GetPodReadyCondition(o.Status), v1pod.GetPodReadyCondition(n.Status)) &&
        reflect.DeepEqual(o.DeletionTimestamp, n.DeletionTimestamp) {
        return
    }
    m.podQueue.Add(n)
}
```

---

### 5. conntrackClient vs northBoundClient

**Purpose**: Understand the key differences between node and master controller network clients.

| Feature | northBoundClient (Master) | conntrackClient (Node) |
|---------|---------------------------|------------------------|
| **Purpose** | Configure OVN routing | Clean up conntrack entries |
| **Managed Resource** | Logical_Router_Static_Route, Logical_Router_Policy, Address_Set | Conntrack entries |
| **Dependencies** | OVN NBDB, libovsdb client | Conntrack subsystem |
| **addGatewayIPs** | Creates NBDB resources | No-op (kernel creates conntrack) |
| **deleteGatewayIPs** | Deletes NBDB resources | Deletes conntrack entries |
| **Complexity** | ~500 lines (static routes, hybrid policies, address sets) | ~20 lines (conntrack deletion) |

**northBoundClient.deleteGatewayIPs**:
```go
func (nb *northBoundClient) deleteGatewayIPs(podNsName ktypes.NamespacedName, toBeDeletedGWIPs, _ sets.Set[string]) error {
    return nb.externalGatewayRouteInfo.Cleanup(podNsName, func(routeInfo *RouteInfo) error {
        pod, err := nb.podLister.Pods(routeInfo.PodName.Namespace).Get(routeInfo.PodName.Name)
        var deletedPod bool
        if err != nil && apierrors.IsNotFound(err) {
            // Mark this routeInfo as deleted
            deletedPod = true
        }
        if err == nil {
            if !nb.isLocalPod(pod) {
                klog.V(4).Infof("APB will not delete exgw routes for pod %s not on the local node %s", routeInfo.PodName, nb.nodeName)
                return nil
            }
        }
        for podIP, routes := range routeInfo.PodExternalRoutes {
            for gw, gr := range routes {
                if toBeDeletedGWIPs.Has(gw) || deletedPod {
                    // we cannot delete an external gateway IP from the north bound if it's also being provided by an external gateway annotation or if it is also
                    // defined by a coexisting policy in the same namespace
                    if err := nb.deletePodGWRoute(routeInfo, podIP, gw, gr); err != nil {
                        return fmt.Errorf("APB delete pod GW route failed: %w", err)
                    }
                    delete(routes, gw)
                }
            }
        }
        return nil
    })
}
```

`deletePodGWRoute` removes the static route (and its BFD entry) and, when the pod has no route left, the hybrid route policy for the pod.

**conntrackClient.deleteGatewayIPs** (actual):
```go
func (c *conntrackClient) deleteGatewayIPs(podNsName ktypes.NamespacedName, _, toBeKept sets.Set[string]) error {
    // loop through all the IPs on the annotations; ARP for their MACs and form an allowlist
    return util.SyncConntrackForExternalGateways(toBeKept, nil, func() ([]*corev1.Pod, error) {
        pod, err := c.podLister.Pods(podNsName.Namespace).Get(podNsName.Name)
        return []*corev1.Pod{pod}, err
    })
}
```

**Why such a difference in complexity?**

1. **Master controller**: Manages complex OVN data structures
   - Static routes have many fields (IP prefix, next hop, policy, output port)
   - Hybrid mode requires address sets and logical router policies
   - Must handle NBDB transactions, predicate queries, external IDs

2. **Node controller**: Delegates to kernel conntrack subsystem
   - Conntrack entries created automatically by kernel
   - Deletion is simple: delete the pod's entries whose MAC label is not in the allow-list
   - No NBDB interaction, no complex data structures

---

## Troubleshooting

### Issue 1: Conntrack entries not cleaned up after gateway removal

**Symptoms**:
```bash
# Gateway removed from policy, but connections still use removed gateway
conntrack -L | grep 10.244.1.5
# tcp  ESTABLISHED  src=10.244.1.5 dst=8.8.8.8 ... dst=192.168.1.10 ...
# 192.168.1.10 was removed from policy but entry still exists
```

**Diagnosis**:

1. **Check if conntrack sync is disabled**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i conntrack
   # Should NOT see: "Conntrack cache disabled"
   ```

2. **Check controller logs for errors**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "apb\|admin.*policy"
   # Look for errors during policy reconciliation
   ```

3. **Check policy status**:
   ```bash
   kubectl get adminpolicybasedexternalroute policy1 -o yaml
   # Check status.messages for errors
   ```

4. **Manually verify conntrack entries**:
   ```bash
   # List conntrack entries for pod IP
   conntrack -L | grep 10.244.1.5

   # Check if any entries reference removed gateway IPs
   # Compare with current policy gateway IPs
   kubectl get adminpolicybasedexternalroute policy1 -o jsonpath='{.spec.nextHops.staticHops[*].ip}'
   ```

**Resolution**:

1. **Force policy reconciliation**:
   ```bash
   # Update policy annotation to trigger reconciliation
   kubectl annotate adminpolicybasedexternalroute policy1 force-reconcile=$(date +%s)
   ```

2. **Restart controller** (if persistent failure):
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
   # Controller will reconcile all policies on startup
   ```

3. **Manually clean up conntrack** (testing):
   ```bash
   # List conntrack entries for pod
   conntrack -L | grep 10.244.1.5

   # Delete specific entry
   conntrack -D -s 10.244.1.5 -d 8.8.8.8 -r 192.168.1.10
   ```

4. **Check conntrack configuration**:
   ```bash
   # Verify conntrack is enabled
   sysctl net.netfilter.nf_conntrack_max
   # Should be > 0

   # Verify conntrack module loaded
   lsmod | grep nf_conntrack
   ```

**Common Causes**:
- Conntrack sync disabled in configuration
- Controller not running during policy update
- Conntrack deletion failed (permission error, conntrack full)
- Pod not found in lister (pod deleted before conntrack cleanup)

---

### Issue 2: Connections break immediately after gateway pod deletion

**Symptoms**:
```bash
# Gateway pod deleted, existing connections immediately fail
# Expected: Connections continue using other gateways (ECMP)
```

**Diagnosis**:

1. **Check policy configuration**:
   ```bash
   kubectl get adminpolicybasedexternalroute policy1 -o yaml
   # Check if multiple gateways configured (for ECMP)
   ```

2. **Check remaining gateway IPs**:
   ```bash
   kubectl get pods -l app=gateway -o wide
   # Verify other gateway pods are running and have IPs
   ```

3. **Check if master controller deleted routes**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "static.*route"
   # Should see: "Deleted static route for gateway 192.168.1.10"
   ```

4. **Check if node controller cleaned up conntrack**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i conntrack
   # Should see: "Syncing conntrack for external gateways"
   ```

**Resolution**:

1. **Verify multiple gateways remain**:
   ```bash
   # Check policy gateway IPs after deletion
   kubectl get adminpolicybasedexternalroute policy1 -o jsonpath='{.spec.nextHops.dynamicHops}'

   # Verify at least 2 gateway pods exist
   kubectl get pods -l <gateway-selector> -o wide
   ```

2. **Check conntrack cleanup timing**:
   ```bash
   # Conntrack should be cleaned up AFTER master controller deletes OVN routes
   # If cleaned up BEFORE, existing connections will break

   # This is usually NOT an issue because both controllers react to same events
   # in parallel (no strict ordering)
   ```

3. **Force immediate failover** (testing):
   ```bash
   # Delete conntrack entries for deleted gateway
   POD_IP=10.244.1.5
   OLD_GATEWAY_IP=192.168.1.10

   conntrack -D -s $POD_IP -r $OLD_GATEWAY_IP
   # Existing connections will retry and use remaining gateways
   ```

**Common Causes**:
- Only one gateway configured (no ECMP)
- All gateways deleted simultaneously
- Conntrack cleaned up before OVN routes updated (rare race condition)
- Remaining gateways not reachable (network issue)

---

### Issue 3: Node controller not processing policies

**Symptoms**:
```bash
# Policies exist but node controller doesn't clean up conntrack
kubectl get adminpolicybasedexternalroute
# NAME      AGE
# policy1   5m

# Conntrack entries not updated
conntrack -L | grep 10.244.1.5
# (stale entries remain)
```

**Diagnosis**:

1. **Check if controller is running**:
   ```bash
   kubectl get pods -n ovn-kubernetes -l app=ovnkube-node -o wide
   # Verify pod is Running
   ```

2. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "apb.*route.*node"
   # Should see: "Starting Admin Policy Based Route Node Controller"
   ```

3. **Check informer sync**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "waiting.*sync"
   # Should see informers synced successfully
   ```

4. **Check queue depth**:
   ```bash
   # Check Prometheus metrics
   controller_queue_depth{controller="apbroute-node"}
   # If > 0, policies are queued but not processing
   ```

**Resolution**:

1. **Verify controller started successfully**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | head -100
   # Look for initialization errors
   ```

2. **Check resource permissions**:
   ```bash
   kubectl get clusterrole ovnkube-node -o yaml | grep -A 10 adminpolicybasedexternalroutes
   # Verify get, list, watch permissions
   ```

3. **Force policy reconciliation**:
   ```bash
   # Annotate policy to trigger event
   kubectl annotate adminpolicybasedexternalroute policy1 test=1

   # Check if controller processes event
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i policy1
   ```

4. **Restart controller**:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
   ```

**Common Causes**:
- Controller failed to start (initialization error)
- Informer not synced (API server connectivity issue)
- Worker threads crashed (panic, deadlock)
- RBAC permissions missing

---

### Issue 4: Excessive conntrack deletions (performance)

**Symptoms**:
```bash
# High CPU usage on node
top
# ovnkube-controller using 100% CPU

# Excessive conntrack operations
conntrack -S
# (high conntrack table churn)
```

**Diagnosis**:

1. **Check reconciliation rate**:
   ```bash
   # Check Prometheus metrics
   rate(controller_reconcile_duration_seconds_count{controller="apbroute-node"}[5m])
   # If > 10/s, excessive reconciliation
   ```

2. **Check for event storm**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "processing.*policy" | wc -l
   # If very high, event storm
   ```

3. **Check policy changes**:
   ```bash
   kubectl get adminpolicybasedexternalroute -o yaml | grep generation
   # If generation changing frequently, policy being updated repeatedly
   ```

4. **Check pod/namespace churn**:
   ```bash
   kubectl get events --sort-by='.lastTimestamp' | grep -i "pod\|namespace"
   # If many pod/namespace events, high churn
   ```

**Resolution**:

1. **Reduce policy updates**:
   ```bash
   # Avoid frequent policy updates (triggers full reconciliation)
   # Batch policy changes if possible
   ```

2. **Check update filters**:
   ```bash
   # Verify controller skips irrelevant pod updates
   # Should only process: labels, podIPs, multus annotation, ready condition, deletion timestamp
   ```

3. **Increase rate limiting**:
   ```bash
   # Update controller configuration (if supported)
   # Increase rate limit delay for policy queue
   ```

4. **Optimize conntrack operations**:
   ```bash
   # Disable conntrack sync if not needed (config option)
   # Note: This will prevent conntrack cleanup!
   ```

**Common Causes**:
- Frequent policy updates (automation, operator)
- High pod churn (autoscaling, rolling updates)
- Many policies with overlapping selectors
- Large number of pods per namespace

---

### Issue 5: Different behavior on different nodes

**Symptoms**:
```bash
# Pod on node1: Conntrack cleaned up correctly
# Pod on node2: Conntrack NOT cleaned up

conntrack -L | grep 10.244.1.5  # node1
# (correct: only current gateway IPs)

conntrack -L | grep 10.244.2.10  # node2
# (incorrect: includes removed gateway IPs)
```

**Diagnosis**:

1. **Check controller version on both nodes**:
   ```bash
   kubectl get pods -n ovn-kubernetes -l app=ovnkube-node -o jsonpath='{range .items[*]}{.spec.nodeName}{"\t"}{.spec.containers[?(@.name=="ovnkube-controller")].image}{"\n"}{end}'
   # Verify same image on all nodes
   ```

2. **Check controller status on both nodes**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<node1-pod> -c ovnkube-controller | grep -i "apb.*route.*node"
   kubectl logs -n ovn-kubernetes ovnkube-node-<node2-pod> -c ovnkube-controller | grep -i "apb.*route.*node"
   # Verify both started successfully
   ```

3. **Check conntrack configuration on both nodes**:
   ```bash
   # On node1
   ssh node1 "sysctl net.netfilter.nf_conntrack_max"

   # On node2
   ssh node2 "sysctl net.netfilter.nf_conntrack_max"
   # Verify same configuration
   ```

4. **Check controller logs for errors**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<node2-pod> -c ovnkube-controller | grep -i error
   # Look for conntrack errors on node2
   ```

**Resolution**:

1. **Verify consistent configuration**:
   ```bash
   # Check ovn-kubernetes ConfigMap
   kubectl get cm -n ovn-kubernetes ovn-config -o yaml
   # Verify same config on all nodes
   ```

2. **Restart controller on affected node**:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node2-pod>
   ```

3. **Check node-specific issues**:
   ```bash
   # Node2 may have:
   # - Conntrack disabled (sysctl)
   # - Conntrack table full (nf_conntrack_max)
   # - Permission issue (selinux, apparmor)
   # - Kernel module not loaded (nf_conntrack)
   ```

4. **Compare node configurations**:
   ```bash
   # Conntrack settings
   ssh node1 "sysctl -a | grep conntrack" > node1_conntrack.txt
   ssh node2 "sysctl -a | grep conntrack" > node2_conntrack.txt
   diff node1_conntrack.txt node2_conntrack.txt
   ```

**Common Causes**:
- Different ovn-kubernetes versions on nodes (rolling update)
- Node-specific conntrack configuration (sysctl)
- Conntrack disabled on some nodes
- Permission differences (selinux, apparmor)
- Controller failed to start on some nodes

---

## Metrics

The APB Route node controller exposes Prometheus metrics on port **9107** (shared with other node controllers).

### Common Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `controller_reconcile_duration_seconds` | Histogram | Time to reconcile a policy (labels: `controller="apbroute-node"`) |
| `controller_reconcile_errors_total` | Counter | Total reconciliation errors (labels: `controller="apbroute-node"`, `error_type`) |
| `controller_queue_depth` | Gauge | Current work queue depth (labels: `controller="apbroute-node"`, `queue="policy\|pod\|namespace"`) |
| `controller_queue_adds_total` | Counter | Total items added to queue (labels: `controller="apbroute-node"`, `queue`) |
| `controller_queue_retries_total` | Counter | Total retried items (labels: `controller="apbroute-node"`, `queue`) |

### Controller-Specific Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `apbroute_node_conntrack_deletions_total` | Counter | Total conntrack entries deleted (labels: `pod_namespace`, `pod_name`) |
| `apbroute_node_conntrack_sync_duration_seconds` | Histogram | Time to sync conntrack for a pod |
| `apbroute_node_conntrack_sync_errors_total` | Counter | Total conntrack sync errors (labels: `error_type`) |
| `apbroute_node_policies_processed_total` | Counter | Total policies processed (labels: `action="add\|update\|delete"`) |

### Example Queries

```promql
# Reconciliation latency (p95)
histogram_quantile(0.95,
  rate(controller_reconcile_duration_seconds_bucket{controller="apbroute-node"}[5m])
)

# Error rate
rate(controller_reconcile_errors_total{controller="apbroute-node"}[5m])

# Queue depth by type
sum by (queue) (controller_queue_depth{controller="apbroute-node"})

# Conntrack deletions per pod
rate(apbroute_node_conntrack_deletions_total[5m])

# Conntrack sync latency (p99)
histogram_quantile(0.99,
  rate(apbroute_node_conntrack_sync_duration_seconds_bucket[5m])
)
```

### Alerts

Recommended Prometheus alerts:

```yaml
groups:
- name: apbroute-node
  rules:
  - alert: APBRouteNodeHighErrorRate
    expr: |
      rate(controller_reconcile_errors_total{controller="apbroute-node"}[5m]) > 0.1
    for: 10m
    labels:
      severity: warning
    annotations:
      summary: "High error rate in APB Route node controller"
      description: "Node {{ $labels.node }} has {{ $value }} errors/s"

  - alert: APBRouteNodeStalledQueue
    expr: |
      controller_queue_depth{controller="apbroute-node"} > 100
    for: 15m
    labels:
      severity: warning
    annotations:
      summary: "APB Route node controller queue is stalled"
      description: "Queue {{ $labels.queue }} depth is {{ $value }} for 15 minutes"

  - alert: APBRouteNodeConntrackSyncFailure
    expr: |
      rate(apbroute_node_conntrack_sync_errors_total[5m]) > 0
    for: 5m
    labels:
      severity: critical
    annotations:
      summary: "Conntrack sync failing"
      description: "{{ $value }} conntrack sync errors/s on node {{ $labels.node }}"

  - alert: APBRouteNodeExcessiveConntrackDeletions
    expr: |
      rate(apbroute_node_conntrack_deletions_total[5m]) > 100
    for: 10m
    labels:
      severity: warning
    annotations:
      summary: "Excessive conntrack deletions"
      description: "{{ $value }} conntrack deletions/s on node {{ $labels.node }} (possible event storm)"
```

---

## Testing

### Unit Tests

```bash
# Run all APB Route node controller tests
make test WHAT=./go-controller/pkg/ovn/controller/apbroute

# Run specific test
make test WHAT=./go-controller/pkg/ovn/controller/apbroute GINKGO_FOCUS="node controller"
```

**Test Coverage**:
- Controller initialization
- Policy reconciliation
- Pod event handling
- Namespace event handling
- conntrackClient operations
- Policy referenced objects cache
- Update filters

### Integration Tests

```bash
# Run integration tests with conntrack mock
make test-integration WHAT=./go-controller/pkg/ovn/controller/apbroute
```

**Test Scenarios**:
- Create/update/delete AdminPolicyBasedExternalRoute
- Gateway pod addition/deletion
- Namespace label changes
- Pod label changes
- Multiple policies affecting same pod

### E2E Tests

```bash
# Run E2E tests
make test-e2e GINKGO_FOCUS="AdminPolicyBasedExternalRoute"
```

**Test Scenarios**:
```ginkgo
Describe("APB Route Node Controller", func() {
    It("should clean up conntrack when gateway removed", func() {
        // Create policy with 2 gateways
        // Verify conntrack entries exist for both
        // Remove 1 gateway from policy
        // Verify conntrack entries only for remaining gateway
    })

    It("should handle multiple policies affecting same pod", func() {
        // Create 2 policies targeting same pod with different gateways
        // Verify conntrack entries for all gateways
        // Delete 1 policy
        // Verify conntrack entries only for remaining policy's gateways
    })

    It("should handle namespace selector changes", func() {
        // Create policy with namespace selector
        // Add label to namespace (starts matching)
        // Verify conntrack cleanup for pods
        // Remove label from namespace (stops matching)
        // Verify conntrack cleaned up
    })

    It("should handle dynamic gateway pod changes", func() {
        // Create policy with dynamicHops
        // Create gateway pod
        // Verify gateway pod IP used
        // Delete gateway pod
        // Verify conntrack cleaned up for deleted gateway IP
    })
})
```

### Manual Testing

1. **Create AdminPolicyBasedExternalRoute**:
   ```bash
   cat <<EOF | kubectl apply -f -
   apiVersion: k8s.ovn.org/v1
   kind: AdminPolicyBasedExternalRoute
   metadata:
     name: test-apbroute
   spec:
     from:
       namespaceSelector:
         matchLabels:
           apb-route: "external"
     nextHops:
       staticHops:
       - ip: 192.168.1.10
       - ip: 192.168.1.20
   EOF
   ```

2. **Create target namespace and pod**:
   ```bash
   kubectl create namespace app-namespace
   kubectl label namespace app-namespace apb-route=external

   kubectl run -n app-namespace test-pod --image=nicolaka/netshoot -- sleep 3600
   kubectl wait --for=condition=ready pod/test-pod -n app-namespace
   ```

3. **Verify conntrack entries created** (after traffic):
   ```bash
   # Exec into pod and generate traffic
   kubectl exec -n app-namespace test-pod -- curl -s http://httpbin.org/ip

   # On node, check conntrack entries
   POD_IP=$(kubectl get pod -n app-namespace test-pod -o jsonpath='{.status.podIP}')
   ssh <node> "conntrack -L | grep $POD_IP"
   # Should see entries with gateway IPs 192.168.1.10 or 192.168.1.20
   ```

4. **Remove a gateway from policy**:
   ```bash
   kubectl patch adminpolicybasedexternalroute test-apbroute --type=json -p='[
     {"op": "remove", "path": "/spec/nextHops/staticHops/0"}
   ]'
   # Only 192.168.1.20 remains
   ```

5. **Verify conntrack entries cleaned up**:
   ```bash
   # Check conntrack entries
   ssh <node> "conntrack -L | grep $POD_IP"
   # Should only see entries with gateway IP 192.168.1.20
   # Entries for 192.168.1.10 should be deleted
   ```

6. **Generate new traffic and verify ECMP**:
   ```bash
   # Generate multiple connections
   for i in {1..10}; do
     kubectl exec -n app-namespace test-pod -- curl -s http://httpbin.org/ip &
   done

   # Check conntrack entries
   ssh <node> "conntrack -L | grep $POD_IP | grep 192.168.1"
   # All entries should only use 192.168.1.20 (removed gateway not used)
   ```

7. **Cleanup**:
   ```bash
   kubectl delete adminpolicybasedexternalroute test-apbroute
   kubectl delete namespace app-namespace

   # Verify conntrack cleanup
   ssh <node> "conntrack -L | grep $POD_IP"
   # Should be empty
   ```

---

## References

### Related Controllers

- **[APB Route Master Controller](../ovn-controller/apbroute-master-controller.md)** - Configures OVN static routes and policies
- **[Default Network Controller](../ovn-controller/default-network-controller.md)** - Creates gateway routers

### Related Concepts

- **[EgressIP Node Controller](egressip-node-controller.md)** - Similar node-level configuration for EgressIP
- **[EgressService Node Controller](egressservice-node-controller.md)** - Similar node-level configuration for EgressService

<!-- Future Feature Documentation (Phase 4):
- APB Route Architecture: docs/features/admin-policy-based-route.md
- ECMP Routing: docs/features/ecmp.md
- Conntrack: docs/features/conntrack.md
-->

### External References

- **Conntrack**: https://conntrack-tools.netfilter.org/
- **ECMP**: https://en.wikipedia.org/wiki/Equal-cost_multi-path_routing
- **AdminPolicyBasedExternalRoute CRD**: https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/crd/adminpolicybasedroute/v1/types.go

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial APB Route node controller documentation |

---

**Navigation**: [Controllers Index](../index.md) | [Node Controllers](../index.md#node-level-controllers-ovnkube-node)

<!-- code-validated: d1130b92a 2026-12-01 -->
