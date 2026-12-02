# Network Attachment Definition (NAD) Controller

> **Status**: Active (Infrastructure Controller)
> **Last Updated**: 2026-06-30
> **Author**: Phase 2R Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## Overview

**Purpose**: Manages Network Attachment Definitions (NADs) and their corresponding networks. Handles namespace-scoped NADs that define cluster-scoped networks, ensuring multiple NADs can reference the same network if compatible. Implements Dynamic UDN allocation to filter inactive networks on nodes, tracks primary NADs per namespace, manages network ID and tunnel key allocation/annotation, and coordinates CNC (ClusterNetworkConnect) connectivity for network-to-network connections.

**Deployment**:
- **Component**: `ovnkube-node` or `ovnkube-cluster-manager` (context-dependent)
- **Pod**: Varies by deployment mode
- **Replicas**: Depends on component (DaemonSet for node, Deployment for cluster-manager)
- **Scope**: NAD lifecycle and network coordination
- **Node placement**: All nodes (node mode) or control plane (cluster-manager mode)

**Source Files**:
- Primary: [`go-controller/pkg/networkmanager/nad_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/networkmanager/nad_controller.go)
- Tests: [`go-controller/pkg/networkmanager/nad_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/networkmanager/nad_controller_test.go)

**Key Concepts**:
- **NAD (Network Attachment Definition)**: Multus CRD defining secondary networks
- **Dynamic UDN**: Feature to filter inactive networks on nodes based on pod/EgressIP activity
- **Primary NAD**: First NAD in a namespace for a given network (owns network lifecycle)
- **CNC (ClusterNetworkConnect)**: CRD connecting networks for transitive connectivity
- **Network ID**: Unique identifier for cluster-scoped networks
- **Tunnel Key**: VXLAN VNI or Geneve VNI for network segmentation

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph NADController["NAD Controller"]
        direction TB
        NADInformer[NAD Informer]
        CNCInformer[CNC Informer]
        NSInformer[Namespace Informer]
        UDNInformer[UDN Informer]
        CUDNInformer[CUDN Informer]
        NodeInformer[Node Informer]
        
        NADQueue[NAD Work Queue]
        Reconciler[NAD Reconciler]
        
        Cache[NAD Cache<br/>nads map<br/>nadsByNetwork<br/>primaryNADs]
        
        NetworkIDAllocator[Network ID Allocator]
        TunnelKeyAllocator[Tunnel Key Allocator]
        
        PodTracker[Pod Tracker]
        EgressIPTracker[EgressIP Tracker]
        
        NADInformer --> NADQueue
        NADQueue --> Reconciler
        Reconciler <--> Cache
        Reconciler --> NetworkIDAllocator
        Reconciler --> TunnelKeyAllocator
        
        CNCInformer -.->|Dynamic UDN| Reconciler
        PodTracker -.->|Network Refs| Reconciler
        EgressIPTracker -.->|Network Refs| Reconciler
    end
    
    subgraph NetworkController["Network Controller"]
        EnsureNetwork[EnsureNetwork]
        DeleteNetwork[DeleteNetwork]
    end
    
    K8sAPI[Kubernetes API] --> NADInformer
    K8sAPI --> CNCInformer
    K8sAPI --> NSInformer
    K8sAPI --> UDNInformer
    K8sAPI --> CUDNInformer
    K8sAPI --> NodeInformer
    
    Reconciler -->|Create/Delete| NetworkController
    Reconciler -->|Annotate| K8sAPI
    
    style NADController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style Reconciler fill:#FFF4E1,stroke:#F39C12
    style NetworkController fill:#E8F8F5,stroke:#16A085
```

*Link to detailed C4 diagram: [C3: Network Manager Component](../../architecture/c4/components/ovn-controller.md)*

---

## Watches

Resources monitored by this controller:

### NetworkAttachmentDefinition (Primary)
- **Type**: `NetworkAttachmentDefinition` (Multus CRD)
- **Purpose**: Define secondary networks for pods
- **Events**: Add, Update, Delete
- **Filter**: OVN-K specific NADs (parsed successfully with OVN config)
- **Scope**: Namespace-scoped resource defining cluster-scoped networks

**Main Reconciliation Loop**: NAD informer triggers primary sync loop

---

### ClusterNetworkConnect (Conditional)
- **Type**: `ClusterNetworkConnect` (OVN-K CRD)
- **Purpose**: Track network-to-network connectivity for Dynamic UDN
- **Events**: Add, Update, Delete
- **Enabled**: Only when Dynamic UDN feature is enabled
- **Usage**: Transitive network activity tracking (if network A connects to B, B is active even without local pods)

---

### Pod (Conditional - via PodTrackerController)
- **Type**: `corev1.Pod`
- **Purpose**: Track pod references to networks for Dynamic UDN
- **Enabled**: Only when Dynamic UDN feature is enabled
- **Handler**: PodTrackerController triggers NAD reconciliation on pod add/delete

---

### EgressIP (Conditional - via EgressIPTrackerController)
- **Type**: `EgressIP` (OVN-K CRD)
- **Purpose**: Track EgressIP references to networks for Dynamic UDN
- **Enabled**: Only when Dynamic UDN AND EgressIP features are enabled
- **Handler**: EgressIPTrackerController triggers NAD reconciliation on EgressIP add/delete

---

### Namespace
- **Type**: `corev1.Namespace`
- **Purpose**: Check for primary UDN labels
- **Events**: Add, Update
- **Usage**: Determine if namespace has primary UDN network

---

### UserDefinedNetwork
- **Type**: `UserDefinedNetwork` (OVN-K CRD)
- **Purpose**: Network segmentation support
- **Enabled**: Only when network segmentation feature is enabled
- **Usage**: UDN lifecycle coordination

---

### ClusterUserDefinedNetwork
- **Type**: `ClusterUserDefinedNetwork` (OVN-K CRD)
- **Purpose**: Cluster-scoped UDN support
- **Enabled**: Only when network segmentation feature is enabled
- **Usage**: CUDN lifecycle coordination

---

### Node (Conditional)
- **Type**: `corev1.Node`
- **Purpose**: Retrieve network ID from legacy node annotations
- **Usage**: Migration from old annotation format
- **Scope**: Read-only (NodeCoreInformer)

---

## Creates/Manages

Resources created and managed by this controller:

### Network Objects (via Network Controller)
- **Type**: Internal network controller instances
- **Creation**: Via `networkController.EnsureNetwork(nadKey, netInfo)`
- **Deletion**: Via `networkController.DeleteNetwork(nadKey)`
- **Lifecycle**: NAD controller decides when to create/delete, network controller implements

---

### NAD Annotations

#### Network ID Annotation
- **Key**: `k8s.ovn.org/network-id`
- **Format**: Integer (1-65535 range)
- **Purpose**: Unique cluster-wide network identifier
- **Management**: Allocated by cluster-manager, read by nodes
- **Example**: `"42"`

#### Network Name Annotation
- **Key**: `k8s.ovn.org/network-name`
- **Format**: String (network name derived from NAD)
- **Purpose**: Human-readable network identifier
- **Example**: `"tenant-a-network"`

#### Tunnel Keys Annotation (Cluster-Manager Mode Only)
- **Key**: `k8s.ovn.org/tunnel-keys`
- **Format**: JSON map of node names to tunnel keys
- **Purpose**: Per-node VXLAN/Geneve VNI allocation
- **Example**: `{"node-1": 1001, "node-2": 1002}`

---

### Internal Cache State

#### NADs Map (`nads`)
- **Structure**: `map[nadKey]*nadInfo`
- **Purpose**: Track all NADs known to controller
- **Contents**: NAD metadata, network config, status

#### NADs By Network (`nadsByNetwork`)
- **Structure**: `map[networkName][]nadKey`
- **Purpose**: Find all NADs referencing a network
- **Usage**: Enforce network compatibility across NADs

#### Primary NADs (`primaryNADs`)
- **Structure**: `map[namespace]nadKey`
- **Purpose**: Track first NAD per namespace (owns network lifecycle)
- **Usage**: Only primary NAD creates network, secondary NADs reuse

---

## Reconciliation Logic

### Multi-Phase Reconciliation Flow

NAD reconciliation operates in **7 phases**:

---

#### Phase 1: Parse NAD
```
Extract network config from NAD:
  → Parse NAD annotation (network-attachment-definition-client)
  → Extract OVN-specific config (topology, subnets, role)
  → Validate config syntax

Error Handling:
  → Non-OVN NADs: Ignore (not our responsibility)
  → Parse errors: Record Kubernetes event, skip reconciliation
```

---

#### Phase 2: Dynamic UDN Filtering (if enabled)
```
Determine if network should be rendered on this node:

Check Pod Activity:
  → Query PodTrackerController: Are there pods using this network on this node?
  → If YES: Network is ACTIVE

Check EgressIP Activity (if EgressIP enabled):
  → Query EgressIPTrackerController: Are there EgressIPs using this network on this node?
  → If YES: Network is ACTIVE

Check CNC Connectivity (if CNC enabled):
  → Query CNC informer: Is this network connected to another active network?
  → If YES: Network is ACTIVE (transitive connectivity)

Check Grace Period:
  → If network was previously ACTIVE but now INACTIVE:
    → Start grace period timer (configurable, default 5 minutes)
    → Network remains ACTIVE during grace period
    → After grace period: Network becomes INACTIVE

Result:
  → ACTIVE: Proceed to ensure network
  → INACTIVE: Proceed to delete network
```

**Benefit**: Dynamic UDN reduces per-node resource usage by only creating networks where actually needed.

---

#### Phase 3: Handle Network Transitions
```
Detect network configuration changes:

Case 1: NAD switches networks
  → Old NAD referenced network A, new NAD references network B
  → Action: Delete network A, create network B

Case 2: Network config changes (incompatible)
  → Topology changes (Layer2 → Layer3)
  → Subnet changes (incompatible ranges)
  → Action: Delete old network, create new network

Case 3: Network config changes (compatible)
  → Minor updates (MTU, DNS)
  → Action: Update existing network (no delete/recreate)

Validation:
  → Check if multiple NADs reference same network
  → Ensure all NADs have compatible config
  → Record event if incompatibility detected
```

---

#### Phase 4: Allocate/Reserve Network IDs and Tunnel Keys (Cluster-Manager Mode Only)
```
For Primary NAD (first NAD in namespace for this network):

Network ID Allocation:
  → Check if network ID already allocated (from annotation)
  → If NOT: Allocate new ID from networkIDAllocator (range: 1-65535)
  → Annotate NAD with k8s.ovn.org/network-id
  
Tunnel Key Allocation (per-node):
  → For each node in cluster:
    → Check if tunnel key allocated for this node
    → If NOT: Allocate from tunnelKeysAllocator (per-network VNI space)
  → Annotate NAD with k8s.ovn.org/tunnel-keys (JSON map)

For Secondary NADs (reusing existing network):
  → Skip allocation (use existing network's IDs/keys)
  → Read annotations from primary NAD
```

**Cluster-Manager vs Node Mode**:
- **Cluster-Manager**: Allocates IDs and tunnel keys, annotates NADs
- **Node**: Reads annotations from NADs, does NOT allocate

---

#### Phase 5: Update Internal Caches
```
Update nads map:
  → nads[nadKey] = nadInfo{config, network, status}

Update nadsByNetwork:
  → nadsByNetwork[networkName] = append(list, nadKey)

Update primaryNADs:
  → If first NAD in namespace for this network:
    → primaryNADs[namespace] = nadKey
  → Else: Skip (not primary)

Benefit:
  → Fast lookup: Find all NADs for a network (compatibility checks)
  → Primary tracking: Identify which NAD owns network lifecycle
```

---

#### Phase 6: Ensure or Delete Network (via networkController)
```
Decision Logic:

If network should exist (NAD active, compatible config):
  → networkController.EnsureNetwork(nadKey, netInfo)
  → Network controller creates/updates network instance
  → Creates OVN logical topology for network

If network should NOT exist (NAD deleted, Dynamic UDN inactive):
  → networkController.DeleteNetwork(nadKey)
  → Network controller cleans up network instance
  → Removes OVN logical topology for network

Idempotency:
  → EnsureNetwork called multiple times = idempotent (no-op if exists)
  → DeleteNetwork called on non-existent = idempotent (no error)
```

---

#### Phase 7: Notify Registered Reconcilers
```
For Dynamic UDN feature:

Notify Pod Tracker:
  → "Network X is now active/inactive"
  → Pod tracker updates pod placement decisions

Notify EgressIP Tracker:
  → "Network Y is now active/inactive"
  → EgressIP tracker updates SNAT placement decisions

Benefit:
  → Coordinated lifecycle: Pod/EgressIP controllers react to network state changes
  → Feedback loop: Pod activity influences network state, network state influences pod scheduling
```

---

### Dynamic UDN Grace Period

**Problem**: Network rapidly toggling active/inactive causes churn

**Solution**: Grace period delays network deletion

**Implementation**: there is no per-NAD struct. `nadController` keeps two fields, `markedForRemoval map[string]time.Time` (NAD key to the time the grace period ends) and `dynamicallyRemovedNADs sets.Set[string]` (NADs already removed locally). The grace period is `config.OVNKubernetesFeature.UDNDeletionGracePeriod` (`--udn-deletion-grace-period`, default 120s).

```go
func (c *nadController) setMarkedForRemovalLocked(key string) {
    if c.dynamicallyRemovedNADs.Has(key) {
        return
    }
    if _, ok := c.markedForRemoval[key]; ok {
        return
    }
    if c.markedForRemoval == nil {
        c.markedForRemoval = map[string]time.Time{}
    }
    removalTime := time.Now().Add(config.OVNKubernetesFeature.UDNDeletionGracePeriod)
    c.markedForRemoval[key] = removalTime

    // ensure we reconcile later
    stopCh := c.stopChan
    go func() {
        klog.V(5).Infof("Scheduling to remove nad %q after %v", key, removalTime)
        timer := time.NewTimer(time.Until(removalTime))
        defer timer.Stop()

        select {
        case <-stopCh:
            return
        case <-timer.C:
            shouldReconcile := false
            c.Lock()
            if rt, ok := c.markedForRemoval[key]; ok && time.Now().After(rt) {
                shouldReconcile = true
            }
            c.Unlock()
            if shouldReconcile {
                c.reconcile(key)
            }
        }
    }()
}
```

When the timer fires the NAD key is requeued and `syncNAD` decides: if activity returned in the meantime (`nodeHasNetworkNoLock`), the pending removal is cleared with `clearDynamicRemovalStateLocked`; otherwise the network is torn down locally while the NAD caches stay aligned with the informer.

**Benefit**: Prevents rapid create/delete cycles when pods come and go quickly

---

### CNC Connectivity Tracking

**Purpose**: Track transitive network activity via ClusterNetworkConnect

**Example Scenario**:
```
Network A: Has local pods on this node (ACTIVE)
Network B: No local pods on this node
Network C: No local pods on this node

CNC-1: Connects Network A to Network B
CNC-2: Connects Network B to Network C

Result:
  → Network A: ACTIVE (has pods)
  → Network B: ACTIVE (connected to A via CNC-1)
  → Network C: ACTIVE (connected to B via CNC-2, transitive)

Without CNC tracking:
  → Network B and C would be INACTIVE (deleted)
  → CNC connectivity would break (no network to connect to)
```

**Implementation**:
- CNC informer watches ClusterNetworkConnect CRs
- On CNC add/update: Mark connected networks as ACTIVE
- Transitive closure computed: If A→B and B→C, then A, B, C all ACTIVE

---

## Pod and EgressIP trackers

With [Dynamic UDN](../../features/user-defined-networks/dynamic-udn.md) a
network is rendered on a node only while something on that node uses it. Two
helper controllers in `go-controller/pkg/networkmanager` compute "which NAD is
needed on which node" and report every change to the NAD controller:
`PodTrackerController` (`pod_tracker.go`) and `EgressIPTrackerController`
(`egressip_tracker.go`).

### When they are created

`newController` in `nad_controller.go` creates them, so each process that has
a NAD controller (`ovnkube-cluster-manager`, `ovnkube-controller` and
`ovnkube-node`) has its own pair:

| Tracker | Condition |
|---------|-----------|
| `PodTrackerController` | A `ControllerManager` was passed and `--enable-dynamic-udn-allocation` is set |
| `EgressIPTrackerController` | The same, and `--enable-egress-ip` is set |

Both receive `nadController.OnNetworkRefChange` as callback and
`nadController.GetPrimaryNADForNamespace` to resolve the primary NAD of a
namespace. Each also registers a NAD reconciler with `RegisterNADReconciler`,
so it is told when a NAD changes.

```go
func NewPodTrackerController(
	name string,
	wf watchFactory,
	onNetworkRefChange func(node, nad string, active bool),
	primaryNADForNamespace func(namespace string) (string, error),
) *PodTrackerController

func NewEgressIPTrackerController(
	name string, wf watchFactory,
	onNetworkRefChange func(nodeName, nadName string, present bool),
	primaryNADForNamespace func(namespace string) (string, error),
) *EgressIPTrackerController
```

### What they watch and cache

| | `PodTrackerController` | `EgressIPTrackerController` |
|---|---|---|
| Watches | Pods | EgressIPs and Namespaces |
| Ignored events | Unscheduled pods; host-network pods without a network selection annotation; updates that change neither the node, the completed state nor that annotation | EgressIP updates that change neither `spec.namespaceSelector` nor `status.items`; Namespace updates that do not change labels |
| NADs of an object | The primary NAD of the pod's namespace (if not the default network) plus every NAD in the pod's network selection annotation | The primary NAD of every namespace selected by an EgressIP |
| Cache | `nodeNADToPodCache`: node, NAD key, set of pod keys; `podToNodeNAD` as reverse index | `cache`: node, set of NAD keys |
| Node of an entry | `pod.Spec.NodeName` | Each node in the EgressIP `status.items` |
| Workers | 1 | 1 per watched kind |

On a NAD change the pod tracker requeues all pods of the NAD's namespace, and
the EgressIP tracker requeues the namespace. EgressIP events are also turned
into namespace reconciles, so `reconcileNamespace` is the only place where
the EgressIP cache is changed.

A completed pod is removed from the cache; a terminating pod stays until all
its containers have stopped. Both trackers answer `NodeHasNAD(node, nad)`
from their cache.

### When they call back

`OnNetworkRefChange(node, nad, active)` is called only on a transition, after
the tracker has released its cache lock:

- pod tracker: `active=true` when the first pod using the NAD appears on the
  node, `active=false` when the last one is deleted, completes, moves or stops
  selecting the NAD. Further pods for the same node and NAD cause no call;
- EgressIP tracker: `active=true` when an EgressIP serving a namespace is
  assigned to a node that had no entry for that namespace's primary NAD,
  `active=false` when no assignment on that node needs it any more or the
  namespace is deleted.

### What the callback does

`OnNetworkRefChange` ignores NADs of the default network, and NADs it does
not know yet unless a `UserDefinedNetwork` or `ClusterUserDefinedNetwork`
owns them. For the network of the
NAD and every network connected to it through a ClusterNetworkConnect it:

1. calls every reconciler registered with `RegisterNetworkRefReconciler`;
2. if the node is the controller's own node (`filterNADsOnNode`, set for
   `ovnkube-controller` and `ovnkube-node`): requeues the NAD and all known
   NADs of those networks. `syncNAD` then calls `filter`, which asks
   `nodeHasNAD`. If the node is active the network is ensured; otherwise the
   NAD is marked for removal and the network is torn down locally after
   `--udn-deletion-grace-period`, unless activity returns first;
3. for any other node (always, in the cluster manager): calls
   `networkController.NotifyNetworkRefChange`. The network reconcile then
   calls `HandleNetworkRefChange(ctx, node, active)` on the running network
   controller, once per change of state. The OVN network controllers respond
   by queueing a node reconcile on the
   [shared node controller](../ovn-controller/node-controller.md), which adds
   or removes the remote node for that network.

`NodeHasNetwork(node, networkName)` is the query side of the same data: true
if any NAD of the network, or of a connected network, has a pod or EgressIP
reference on the node. It always returns true when Dynamic UDN is disabled
and for the default network.

### Initial sync

`nadController.Start` starts the trackers after the NAD (and CNC) initial
sync and before the network controller, so the caches are filled before any
network controller is created. Each tracker's `Start` runs `syncAll` before
its workers start: the pod tracker adds every scheduled, not completed pod,
and the EgressIP tracker reconciles every namespace. Callbacks are invoked
during `syncAll` as well. Objects that fail in `syncAll` are logged and
skipped; they are handled again by the workers.

Unit tests are in `pod_tracker_test.go` and `egressip_tracker_test.go`.

---

## State Machine

```mermaid
stateDiagram-v2
    [*] --> Parsing: NAD Created
    Parsing --> Ignored: Non-OVN NAD
    Ignored --> [*]
    
    Parsing --> FilteringDynamicUDN: OVN NAD Parsed
    FilteringDynamicUDN --> Active: Network Has Activity
    FilteringDynamicUDN --> Inactive: No Activity
    
    Active --> AllocatingIDs: Primary NAD (Cluster-Manager)
    AllocatingIDs --> UpdatingCache: IDs Allocated
    Active --> UpdatingCache: Secondary NAD (Skip Allocation)
    
    UpdatingCache --> EnsuringNetwork: Network Should Exist
    EnsuringNetwork --> NetworkCreated: Network Created
    NetworkCreated --> NetworkCreated: NAD Updated (No Change)
    
    Inactive --> GracePeriod: Network Became Inactive
    GracePeriod --> Active: Activity Resumed
    GracePeriod --> DeletingNetwork: Grace Period Expired
    
    NetworkCreated --> TransitionDetected: Config Change
    TransitionDetected --> DeletingNetwork: Incompatible Change
    DeletingNetwork --> EnsuringNetwork: New Network Created
    
    NetworkCreated --> DeletingNetwork: NAD Deleted
    DeletingNetwork --> [*]: Network Removed
```

---

## Error Handling

### NAD Parsing Errors

#### Non-OVN NAD
- **Detection**: NAD config doesn't match OVN format
- **Handling**: Ignore, skip reconciliation (not our responsibility)
  ```go
  if !isOVNNAD(nad) {
      klog.V(5).Infof("NAD %s is not OVN, ignoring", nadKey)
      return nil
  }
  ```

#### Parse Errors
- **Detection**: JSON unmarshal fails, missing required fields
- **Handling**: Record Kubernetes event, skip reconciliation
  ```go
  if err := parseNAD(nad); err != nil {
      c.recorder.Eventf(nad, corev1.EventTypeWarning, "ParseError", 
          "Failed to parse NAD config: %v", err)
      return nil // Don't retry, wait for user to fix NAD
  }
  ```

---

### Network Compatibility Errors

#### Multiple NADs, Incompatible Config
- **Detection**: Two NADs reference same network with different topology/subnets
- **Handling**: Record event on secondary NAD, use primary NAD's config
  ```go
  if !isCompatible(primaryConfig, secondaryConfig) {
      c.recorder.Eventf(secondaryNAD, corev1.EventTypeWarning, "IncompatibleConfig",
          "NAD config incompatible with primary NAD %s", primaryNADKey)
      return nil // Ignore secondary NAD's config
  }
  ```

---

### Dynamic UDN Errors

#### GetPrimaryNADForNamespace Failure
- **Error**: Cannot determine primary NAD
- **Handling**: Return error, retry with backoff

#### PodTracker/EgressIPTracker Not Available
- **Condition**: Dynamic UDN enabled but trackers not initialized
- **Handling**: Fall back to "always active" mode (disable filtering)

---

### Network ID Allocation Errors

#### Allocation Exhaustion
- **Error**: networkIDAllocator returns "no IDs available"
- **Handling**: Return error, retry, record event
  ```go
  networkID, err := c.networkIDAllocator.Allocate(networkName)
  if err != nil {
      c.recorder.Eventf(nad, corev1.EventTypeWarning, "AllocationFailed",
          "Failed to allocate network ID: %v", err)
      return fmt.Errorf("network ID allocation failed: %w", err)
  }
  ```

#### Tunnel Key Allocation Failure
- **Error**: tunnelKeysAllocator returns error
- **Handling**: Partial allocation rollback, retry

---

### CNC Reconciliation Errors

#### CNC Not Accepted
- **Condition**: ClusterNetworkConnect CR exists but status != Accepted
- **Handling**: Skip connectivity tracking until Accepted
  ```go
  if cnc.Status.Condition != "Accepted" {
      klog.V(5).Infof("CNC %s not Accepted, skipping", cncKey)
      return nil
  }
  ```

---

### Grace Period Errors

#### Timer Failures
- **Handling**: Tolerate timer errors, use time.Now() comparisons as fallback

#### Rapid Delete/Recreate
- **Detection**: NAD deleted and recreated within grace period
- **Handling**: Clear markedForRemoval flag, treat as new NAD

---

## Code Flow

### Main Reconciliation

```go
// NAD Controller Reconciliation (entry point of the work queue)
func (c *nadController) sync(ctx context.Context, key string) error {
    startTime := time.Now()
    klog.V(5).Infof("%s: sync NAD %s", c.name, key)
    defer func() {
        klog.V(4).Infof("%s: finished syncing NAD %s, took %v", c.name, key, time.Since(startTime))
    }()

    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        klog.Errorf("%s: failed splitting key %s: %v", c.name, key, err)
        return nil
    }

    nad, err := c.nadLister.NetworkAttachmentDefinitions(namespace).Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return err
    }

    return c.syncNAD(ctx, key, nad)
}

// syncNAD, abbreviated. The steps are in the real order.
func (c *nadController) syncNAD(ctx context.Context, key string, nad *nettypes.NetworkAttachmentDefinition) (syncErr error) {
    // ... deferred: reconcile CNCs when this NAD's network mapping changed ...

    c.Lock()
    defer c.Unlock()

    previousNetworkName := c.nads[key]
    // ...

    // Phase 1: Dynamic UDN grace period. An expired removal is treated like a
    // delete for rendering, unless activity returned in the meantime.
    deleteTime, setforDeletion := c.markedForRemoval[key]
    removalExpired := setforDeletion && time.Now().After(deleteTime)
    if removalExpired && c.usesLocalDynamicFiltering() && c.nodeHasNetworkNoLock(c.filterNADsOnNode, previousNetworkName) {
        c.clearDynamicRemovalStateLocked(key)
        removalExpired = false
    }
    if removalExpired {
        dynamicDelete = nad != nil
        nad = nil
        // ... deferred: record the NAD in c.dynamicallyRemovedNADs on success ...
    }

    // Phase 2: Parse NAD. Non OVN-K NADs are ignored, invalid configs only
    // record an "InvalidConfig" event (no retry).
    if nad != nil {
        nadNetwork, err = util.ParseNADInfo(nad)
        if err != nil {
            // ...
            return nil
        }
        nadNetworkName = nadNetwork.GetNetworkName()
        c.dynamicFilterNADs[key] = nadRequiresDynamicFiltering(nad)
    }

    // ... deferred: c.notifyReconcilers(key) runs after every sync ...

    // Phase 3: Only one primary NAD per namespace
    primaryNAD := c.primaryNADs[namespace]
    if nadNetwork != nil && nadNetwork.IsPrimaryNetwork() && primaryNAD != "" && primaryNAD != key {
        return fmt.Errorf("%s: NAD %s is primary for the namespace, NAD %s can't be primary", c.name, primaryNAD, key)
    }

    // Phase 4: Network transitions. Several NADs may define the same network
    // as long as their configs are compatible.
    if nadNetworkName != c.nads[key] {
        oldNetwork = c.networkController.getNetwork(c.nads[key])
    }
    currentNetwork := c.networkController.getNetwork(nadNetworkName)
    switch {
    case currentNetwork == nil:
        // the NAD refers to a new network, ensure it
        ensureNetwork = util.NewMutableNetInfo(nadNetwork)
    case util.AreNetworksCompatible(currentNetwork, nadNetwork):
        // existing compatible network: keep references to all its NADs
        ensureNetwork = util.NewMutableNetInfo(nadNetwork)
        // ...
    // ... only NAD of an incompatible network: replace the network ...
    default:
        err = fmt.Errorf("%s: NAD %s CNI config does not match that of network %s", c.name, key, nadNetworkName)
    }

    // remove the NAD reference from the old network and delete the network if
    // it is no longer referenced
    if oldNetwork != nil {
        // ... c.networkController.DeleteNetwork(oldNetworkName) or EnsureNetwork(oldNetwork) ...
    }

    // Phase 5: Network ID and tunnel key annotations. Cluster manager allocates
    // and annotates; other modes read the annotations. Skipped for dynamic deletes
    // so IDs are only released on a true NAD/network delete.
    if !dynamicDelete {
        if err := c.handleNetworkAnnotations(ctx, ensureNetwork, nad, key, previousNetworkName); err != nil {
            return err
        }
    }

    // this was a nad delete
    if ensureNetwork == nil {
        // ... on a true delete clean c.nads, c.primaryNADs, c.dynamicFilterNADs, c.nadsByNetwork ...
        return err
    }

    // wait until the cluster manager allocates an ID for the network
    if ensureNetwork.GetNetworkID() == types.InvalidID {
        return nil
    }

    // Phase 6: Update internal caches (before filtering, trackers depend on them)
    c.nads[key] = networkName
    c.addNADToNetworkLocked(networkName, key)
    // ... track or untrack c.primaryNADs[namespace] ...

    // Phase 7: Dynamic UDN filtering (only when this controller filters for a node)
    shouldNetworkExist := true
    if c.usesLocalDynamicFiltering() {
        shouldFilter, err := c.filter(nad)
        if err != nil {
            return fmt.Errorf("%s: failed filtering NAD %s: %w", c.name, key, err)
        }
        if shouldFilter {
            c.setMarkedForRemovalLocked(key) // start grace period
            shouldNetworkExist = false
        } else {
            c.clearDynamicRemovalStateLocked(key)
        }
    }

    // Phase 8: Ensure network
    if shouldNetworkExist {
        ensureNetwork.AddNADs(key)
        c.networkController.EnsureNetwork(ensureNetwork)
    }
    return nil
}

// Dynamic UDN network activity check: a NAD is filtered when it is subject to
// dynamic filtering and the network is not active on this node.
func (c *nadController) filter(nad *nettypes.NetworkAttachmentDefinition) (bool, error) {
    if !nadRequiresDynamicFiltering(nad) {
        return false, nil
    }

    ourNode := c.filterNADsOnNode

    if c.nodeHasNAD(ourNode, nad) {
        return false, nil
    }

    return true, nil
}
```

Network activity itself is not computed in `syncNAD`. The pod and EgressIP trackers (`pod_tracker.go`, `egressip_tracker.go`) call `OnNetworkRefChange` when a network becomes active or inactive on a node; `nodeHasNAD` / `nodeHasNetworkNoLock` then answer whether the node has the network directly or through a CNC-connected network (`cncConnectedNetworks`).

---

## Troubleshooting

### Issue #1: NAD created but network not working

**Symptoms**:
- NAD exists in cluster
- Pods cannot attach to network
- No network devices created

**Diagnosis**:
```bash
# Check NAD
kubectl get net-attach-def <nad> -n <namespace> -o yaml

# Check NAD annotations (should have network-id, network-name)
kubectl get net-attach-def <nad> -n <namespace> -o jsonpath='{.metadata.annotations}'

# Check ovnkube-node logs
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep -i "nad.*<nad-name>"

# Check network controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep -i "network.*<network-name>"
```

**Common Causes**:
1. **NAD parse error**: Invalid JSON in NAD config
2. **Network ID not allocated**: Cluster-manager hasn't annotated NAD yet
3. **Dynamic UDN filtered**: Network inactive on this node (no pods)

**Resolution**:
```bash
# Fix NAD config
kubectl edit net-attach-def <nad> -n <namespace>

# Check cluster-manager logs (if ID not allocated)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<xxx> -c ovnkube-cluster-manager | grep "network-id"

# Check Dynamic UDN status (if filtered)
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "Dynamic UDN"
```

---

### Issue #2: Multiple NADs for same network, second NAD not working

**Symptoms**:
- Primary NAD works fine
- Secondary NAD in different namespace doesn't work
- Event on secondary NAD: "IncompatibleConfig"

**Diagnosis**:
```bash
# Find all NADs for network
kubectl get net-attach-def -A -o json | jq -r '.items[] | select(.spec.config | contains("\"name\":\"my-network\"")) | "\(.metadata.namespace)/\(.metadata.name)"'

# Check compatibility
kubectl get net-attach-def <primary-nad> -n <primary-ns> -o yaml
kubectl get net-attach-def <secondary-nad> -n <secondary-ns> -o yaml

# Compare configs (topology, subnets, role must match)
```

**Common Causes**:
1. **Incompatible topology**: Primary is Layer2, secondary is Layer3
2. **Incompatible subnets**: Different CIDR ranges
3. **Incompatible MTU**: Different MTU values

**Resolution**:
```bash
# Make secondary NAD config match primary
kubectl edit net-attach-def <secondary-nad> -n <secondary-ns>

# OR delete secondary and recreate with compatible config
kubectl delete net-attach-def <secondary-nad> -n <secondary-ns>
kubectl apply -f <corrected-nad.yaml>
```

---

### Issue #3: Dynamic UDN grace period causing network to persist

**Symptoms**:
- All pods deleted from network
- Network devices still exist on node
- Network eventually deleted after 5 minutes

**Diagnosis**:
```bash
# Check NAD controller cache
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "grace period"

# Check network activity
kubectl get pods -A -o json | jq -r '.items[] | select(.metadata.annotations."k8s.v1.cni.cncf.io/networks" | contains("my-network")) | "\(.metadata.namespace)/\(.metadata.name)"'
```

**Common Causes**:
1. **Grace period set too high**: Default 5 minutes may be too long
2. **Pods rapidly cycling**: Pods keep coming and going, resetting grace period

**Resolution**:
```bash
# Wait for grace period to expire (5 minutes default)
# OR adjust grace period via ovnkube-node config

# Force network deletion (restart ovnkube-node)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<xxx>
```

---

### Issue #4: Network ID exhausted, new NADs failing

**Symptoms**:
- New NAD created
- Event: "AllocationFailed: Failed to allocate network ID"
- NAD has no network-id annotation

**Diagnosis**:
```bash
# Check network ID usage
kubectl get net-attach-def -A -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/network-id"' | sort -n | uniq | wc -l

# Network ID range is 1-65535, check how many allocated
```

**Common Causes**:
1. **Too many networks**: More than 65,535 networks created
2. **Network ID leak**: Deleted NADs not releasing IDs

**Resolution**:
```bash
# Delete unused NADs to free IDs
kubectl get net-attach-def -A # Identify unused NADs
kubectl delete net-attach-def <unused-nad> -n <namespace>

# Restart cluster-manager to reclaim IDs
kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-<xxx>
```

---

## Metrics

**Endpoint**: the metrics server of the hosting process (`--metrics-bind-address`, no built-in default): `<node IP>:9411` for ovnkube-cluster-manager and `<node IP>:9410` for ovnkube-controller when started by the image's `ovnkube.sh` (helm deployment)

### NAD Controller Metrics

Currently, no dedicated Prometheus metrics exposed. Observability via:

1. **Kubernetes Events**: Parse errors, compatibility errors, allocation failures
2. **Logs**: Structured logging with V(5) for NAD reconciliation
3. **NAD Annotations**: Check network-id, network-name, tunnel-keys


---

## Related Components

### Upstream Components
- **NetworkAttachmentDefinition**: Multus CRD defining networks
- **ClusterNetworkConnect**: OVN-K CRD for network connectivity
- **UserDefinedNetwork**: OVN-K CRD for namespace-scoped UDNs
- **ClusterUserDefinedNetwork**: OVN-K CRD for cluster-scoped UDNs

### Peer Components
- **Network Controller** ([network-controller.md](network-controller.md)): Implements network lifecycle (EnsureNetwork, DeleteNetwork)
- **Pod Tracker Controller**: Tracks pod references to networks (Dynamic UDN)
- **EgressIP Tracker Controller**: Tracks EgressIP references to networks (Dynamic UDN)

### Downstream Components
- **OVN Logical Topology**: Network controller creates OVN resources based on NAD config
- **Pod CNI**: Multus delegates to OVN-K CNI for pod attachment

### Allocators
- **Network ID Allocator**: Allocates/releases cluster-wide network IDs (1-65535)
- **Tunnel Keys Allocator**: Allocates/releases per-node VXLAN/Geneve VNIs

---

## Performance Considerations

### NAD Reconciliation Rate
- **Trigger**: NAD add/update/delete, pod add/delete, EgressIP add/delete, CNC add/delete
- **Scale**: High NAD churn can cause frequent reconciliations
- **Mitigation**: Cache-based idempotency, reconcile only on meaningful changes

### Dynamic UDN Overhead
- **Cost**: Additional checks (pod tracker, EgressIP tracker, CNC tracker)
- **Benefit**: Reduces per-node network creation (only create where needed)
- **Trade-off**: Slight reconciliation overhead for significant resource savings

### Grace Period Impact
- **Delay**: 5-minute default grace period delays network deletion
- **Benefit**: Prevents rapid create/delete cycles
- **Tuning**: Adjustable via configuration (shorter for low-latency, longer for stability)

---

## Security Considerations

### NAD Annotation Trust
- **Assumption**: NAD annotations (network-id, tunnel-keys) are trusted
- **RBAC**: Restrict NAD update permissions to cluster-manager
- **Risk**: Malicious annotation could redirect traffic

### Network ID Allocation
- **Uniqueness**: Network ID allocator ensures cluster-wide uniqueness
- **Exhaustion**: 65,535 network limit (sufficient for most use cases)
- **Protection**: Only cluster-manager can allocate IDs

---

## Future Enhancements

### Planned Features
1. **Prometheus Metrics**: Add reconciliation latency, error rates, active network count
2. **Dynamic Grace Period**: Adjust grace period based on network activity patterns
3. **Multi-Primary NADs**: Support multiple primary NADs per namespace (advanced use case)
4. **Network ID Compaction**: Reclaim unused network IDs more aggressively

### Known Limitations
1. **Primary NAD Requirement**: Each network needs exactly one primary NAD
2. **Network ID Range**: 65,535 networks max (1-65535 range)
3. **Grace Period Global**: Same grace period for all networks (not per-network)

---

**Document Version**: 1.0  
**Status**: Active (Phase 2R New Controller Documentation)  
**Last Updated**: 2026-06-30

<!-- code-validated: d1130b92a 2026-12-02 -->
