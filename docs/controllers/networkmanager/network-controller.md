# Network Controller (Meta-Controller)

> **Status**: Active (Infrastructure Controller)
> **Last Updated**: 2026-06-30
> **Author**: Phase 2R Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Meta-controller that manages the lifecycle of network controllers for both the default network and user-defined networks (UDNs). Creates, starts, stops, and deletes individual network controllers based on network configuration changes. Handles route advertisements integration for networks and maintains network reference state tracking for Dynamic UDN support.

**Deployment**:
- **Component**: `ovnkube-node` or `ovnkube-cluster-manager` (context-dependent)
- **Pod**: Varies by deployment mode
- **Replicas**: Depends on component (DaemonSet for node, Deployment for cluster-manager)
- **Scope**: Network controller lifecycle management
- **Node placement**: All nodes (node mode) or control plane (cluster-manager mode)

**Source Files**:
- Primary: [`go-controller/pkg/networkmanager/network_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/networkmanager/network_controller.go)
- Tests: [`go-controller/pkg/networkmanager/network_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/networkmanager/network_controller_test.go)

**Key Concepts**:
- **Meta-Controller**: Controller that manages other controllers
- **Network Controller**: Instance managing a specific network (default or UDN)
- **Network Lifecycle**: Create → Start → Reconcile → Stop → Cleanup
- **Route Advertisements**: BGP integration for network reachability
- **Dynamic UDN**: Feature to track node-level network references (active/inactive)

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph NetworkController["Network Controller (Meta)"]
        direction TB
        RAInformer[RouteAdvertisements Informer]
        NodeInformer[Node Informer]
        
        NetworkQueue[Network Work Queue]
        NetworkReconciler[Network Reconciler]
        
        State[Network Controller State<br/>networkControllers map<br/>networksByID map<br/>pendingNetworkRefNodes]
        
        RAInformer -.->|Optional| NetworkReconciler
        NodeInformer -.->|Optional| NetworkReconciler
    end
    
    subgraph NADController["NAD Controller"]
        EnsureNetwork[EnsureNetwork Call]
        DeleteNetwork[DeleteNetwork Call]
    end
    
    subgraph ManagedControllers["Managed Network Controllers"]
        DefaultNC[Default Network Controller]
        Layer2NC[Layer2 UDN Controller]
        Layer3NC[Layer3 UDN Controller]
        LocalnetNC[Localnet UDN Controller]
    end
    
    subgraph ControllerManager["Controller Manager"]
        NewNC[NewNetworkController]
        CleanupStale[CleanupStaleNetworks]
        ReconcileNC[Reconcile]
    end
    
    K8sAPI[Kubernetes API] --> RAInformer
    K8sAPI --> NodeInformer
    
    NADController --> EnsureNetwork
    NADController --> DeleteNetwork
    
    EnsureNetwork --> NetworkQueue
    DeleteNetwork --> NetworkQueue
    
    NetworkQueue --> NetworkReconciler
    NetworkReconciler <--> State
    
    NetworkReconciler --> NewNC
    NetworkReconciler --> CleanupStale
    NetworkReconciler --> ReconcileNC
    
    NewNC --> DefaultNC
    NewNC --> Layer2NC
    NewNC --> Layer3NC
    NewNC --> LocalnetNC
    
    DefaultNC -.->|Manages| OVN[OVN NBDB/SBDB]
    Layer2NC -.->|Manages| OVN
    Layer3NC -.->|Manages| OVN
    LocalnetNC -.->|Manages| OVN
    
    style NetworkController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style NetworkReconciler fill:#FFF4E1,stroke:#F39C12
    style ManagedControllers fill:#E8F8F5,stroke:#16A085
```

*Link to detailed C4 diagram: [C3: Network Manager Component](../../architecture/c4/components/ovn-controller.md)*

---

## Watches

Resources monitored by this controller:

### RouteAdvertisements (Conditional)
- **Type**: `RouteAdvertisements` (OVN-K CRD)
- **Purpose**: BGP route advertisement configuration for networks
- **Events**: Add, Update, Delete
- **Enabled**: Only when route advertisements feature is enabled
- **Filter**: Only process updates when status changes to "Accepted" or generation increases
- **Trigger**: Reconciles ALL running networks when RA config changes

**Update Filter** (`raNeedsUpdate`):
```go
func raNeedsUpdate(oldObj, newObj interface{}) bool {
    oldRA := oldObj.(*ratypes.RouteAdvertisements)
    newRA := newObj.(*ratypes.RouteAdvertisements)
    
    // Only reconcile if Accepted status changes
    if oldRA.Status.Condition != newRA.Status.Condition &&
       newRA.Status.Condition == "Accepted" {
        return true
    }
    
    // Only reconcile if generation increases (new config)
    if newRA.Generation > oldRA.Generation {
        return true
    }
    
    return false
}
```

---

### Node (Conditional)
- **Type**: `corev1.Node`
- **Purpose**: Track node label and zone annotation changes for route advertisements
- **Events**: Update
- **Enabled**: Only when route advertisements feature is enabled
- **Filter**: Only process updates when labels or zone annotations change
- **Trigger**: Reconciles ALL running networks when node topology changes

**Update Filter** (`nodeNeedsUpdate`):
```go
func nodeNeedsUpdate(oldObj, newObj interface{}) bool {
    oldNode := oldObj.(*corev1.Node)
    newNode := newObj.(*corev1.Node)
    
    // Check label changes
    if !reflect.DeepEqual(oldNode.Labels, newNode.Labels) {
        return true
    }
    
    // Check zone annotation changes
    if oldNode.Annotations["k8s.ovn.org/zone-name"] !=
       newNode.Annotations["k8s.ovn.org/zone-name"] {
        return true
    }
    
    return false
}
```

---

### Manual Queue (Primary Trigger)
- **Type**: Internal queue (not informer-based)
- **Purpose**: NAD controller manually enqueues networks via EnsureNetwork/DeleteNetwork calls
- **Trigger**: NAD add/update/delete events
- **Key**: Network key (namespace/name format)

**Important**: The main network reconciler does **NOT** use an informer. Networks are manually queued by the NAD controller.

---

## Creates/Manages

Resources created and managed by this controller:

### NetworkController Instances
- **Type**: Interface implementations (DefaultNetworkController, Layer2/Layer3/LocalnetUserDefinedNetworkController)
- **Creation**: Via `cm.NewNetworkController()` for each network
- **Lifecycle**: Created → Started → Reconciled → Stopped → Deleted
- **Storage**: Tracked in `networkControllers map[string]*networkControllerState`

**Network Controller Types**:
1. **DefaultNetworkController**: Manages the cluster's default network
2. **Layer2UserDefinedNetworkController**: Manages Layer 2 UDNs
3. **Layer3UserDefinedNetworkController**: Manages Layer 3 UDNs
4. **LocalnetUserDefinedNetworkController**: Manages Localnet UDNs

---

### networkControllerState Entries
- **Purpose**: Track running network controllers with metadata
- **Structure**:
  ```go
  type networkControllerState struct {
      nc               NetworkController
      stopped          bool
      stoppedAndDeleting bool
      netInfo          util.NetInfo
  }
  ```
- **Fields**:
  - `nc`: The actual network controller instance
  - `stopped`: Whether controller is stopped (but not deleted)
  - `stoppedAndDeleting`: Whether controller is being torn down (don't notify)
  - `netInfo`: Network configuration info

---

### Internal State Maps

#### networkControllers
- **Type**: `map[string]*networkControllerState`
- **Key**: NAD key (namespace/name)
- **Purpose**: Track all running network controllers
- **Usage**: Lookup network controller by NAD key

#### networksByID
- **Type**: `map[int]*networkControllerState`
- **Key**: Network ID (integer)
- **Purpose**: Reverse index for O(1) lookup by network ID
- **Usage**: Fast network lookup without iterating all controllers

#### pendingNetworkRefNodes
- **Type**: `map[string]map[string]bool` (network key → node names → active/inactive)
- **Purpose**: Track pending node reference changes for Dynamic UDN
- **Usage**: Batch HandleNetworkRefChange() calls to avoid duplicate work

---

## Reconciliation Logic

### Network Reconciliation Flow

**Trigger**: NAD controller calls `EnsureNetwork(nadKey, netInfo)` or `DeleteNetwork(nadKey)`

**Steps**:

---

#### Phase 1: Determine Compatibility
```
Check if existing network controller is compatible with desired config:

Compatible Change:
  → Network controller exists
  → Network ID same
  → Topology same (Layer2/Layer3/Localnet)
  → Role same (Primary/Secondary)
  → IPAM type same
  → Subnets compatible (overlapping is OK)
  → Action: Update existing controller via Reconcile()

Incompatible Change:
  → Topology changed (Layer2 → Layer3)
  → Role changed (Primary → Secondary)
  → IPAM type changed
  → Subnets incompatible (completely different ranges)
  → Action: Delete old controller, create new one

No Existing Controller:
  → Action: Create new controller
```

---

#### Phase 2: Delete Incompatible or Stopped Controllers
```
If network controller incompatible OR explicitly stopped:

Delete Steps:
  1. Set stoppedAndDeleting flag (prevent notifications)
  2. Call nc.Cleanup() to remove OVN resources
  3. Remove from networkControllers map
  4. Remove from networksByID index
  5. Clear pending network reference state

Error Handling:
  → If Cleanup() fails: Return error, retry
  → Don't remove from maps until Cleanup succeeds
```

---

#### Phase 3: Gather Network Information
```
For new or updated network:

Gather Additional Info:
  → Query RouteAdvertisements CRD (if feature enabled)
  → Get advertised target routes for this network
  → Resolve NAD keys for route advertisement processing
  → Merge into netInfo object

Route Advertisement Processing:
  → If RA CRD referenced in NAD annotation:
    → Fetch RA CRD
    → Validate RA status is "Accepted"
    → If NOT Accepted: Return error (network cannot be created)
    → Extract target routes from RA spec
  → Else: No route advertisements for this network

Error Handling:
  → RA CRD not found: Return error
  → RA not Accepted: Return error (wait for admission)
```

---

#### Phase 4: Ensure Network Controller
```
Create or update network controller:

If controller does NOT exist:
  → Call cm.NewNetworkController(netInfo, ...)
  → Returns appropriate controller type (Default/Layer2/Layer3/Localnet)
  → Start controller (begin watches, start reconciliation loops)
  → Add to networkControllers map
  → Add to networksByID index

If controller exists AND compatible:
  → Call nc.Reconcile(netInfo)
  → Updates network config without restart
  → Reconciles OVN resources to match new config

Special Case: Default Network
  → Default network is NEVER deleted
  → DeleteNetwork() on default network instead calls:
    → Reconcile(DefaultNetInfo) to reset to default config
  → Ensures cluster always has working default network

Error Handling:
  → NewNetworkController() returns ErrNetworkControllerTopologyNotManaged:
    → Log at V(5) and skip (topology not supported by this component)
  → Other errors: Return for retry
```

---

#### Phase 5: Reconcile Pending Network Reference Changes (Dynamic UDN)
```
For Dynamic UDN feature:

Process pending node reference changes:
  → Iterate pendingNetworkRefNodes[networkKey]
  → For each node with pending change:
    → Check if node state actually changed (active → inactive or vice versa)
    → If YES: Call nc.HandleNetworkRefChange(node, active)
    → If NO: Skip (deduplicate redundant calls)
  → Clear pending changes for this network

Protection Logic (shouldHandleNetworkRefChange):
  → Track previous node state in networkRefStates map
  → Only call HandleNetworkRefChange if state ACTUALLY changed
  → Prevents redundant calls when pod churn doesn't change active status

Concurrency Protection:
  → networkRefLock protects pendingNetworkRefNodes map
  → Allows concurrent NotifyNetworkRefChange() calls from NAD controller
```

---

### Route Advertisements Reconciliation

**Trigger**: RouteAdvertisements CRD updated OR Node labels/zones changed

**Flow**:

1. **Fetch All Route Advertisements**:
   ```
   → List all RA CRDs in cluster
   → Filter by status = "Accepted"
   ```

2. **Match Networks to RAs**:
   ```
   For each running network:
     → Check if network's NAD references an RA CRD
     → If YES: Fetch RA config
     → Extract target routes
   ```

3. **Reconcile ALL Running Networks**:
   ```
   → Call syncRunningNetworks()
   → Iterates all entries in networkControllers map
   → For each network: Call nc.Reconcile(updatedNetInfo)
   → Updates route advertisement config in network controller
   ```

**Why Reconcile All Networks**:
- Route advertisement config may apply to multiple networks
- Node labels/zones affect which routes are advertised on which nodes
- Simplest approach: update all networks (idempotent reconciliation)

---

### Initialization (syncAll)

**Purpose**: Clean up stale networks and start all existing networks on controller startup

**Trigger**: Controller startup

**Flow**:

1. **Cleanup Stale Networks**:
   ```
   → Call cm.CleanupStaleNetworks()
   → Removes OVN resources for networks that no longer exist
   → Ensures clean slate for controller
   ```

2. **Synchronously Start All Networks**:
   ```
   For each network (from initial NAD sync):
     → Call syncNetwork(nadKey)
     → Blocks until network created and started
   
   Reason for Synchronous:
     → Ensures downstream controllers see complete network state
     → Prevents race conditions during startup
     → All networks ready before accepting new NAD events
   ```

**Error Handling**:
- If any network fails to start: Return error, prevent controller startup
- Ensures controller only starts in healthy state

---

## State Machine

```mermaid
stateDiagram-v2
    [*] --> Idle: Controller Started
    Idle --> Gathering: EnsureNetwork Called
    Gathering --> CheckingCompatibility: Network Info Gathered
    
    CheckingCompatibility --> Compatible: Existing Network Compatible
    CheckingCompatibility --> Incompatible: Existing Network Incompatible
    CheckingCompatibility --> Creating: No Existing Network
    
    Compatible --> Reconciling: Update Existing
    Reconciling --> Active: Network Updated
    
    Incompatible --> Deleting: Delete Old Network
    Deleting --> Creating: Old Network Deleted
    
    Creating --> Starting: Network Controller Created
    Starting --> Active: Network Controller Started
    
    Active --> Active: Reconcile Called (No Change)
    Active --> Reconciling: Reconcile Called (Config Update)
    Active --> Deleting: DeleteNetwork Called
    
    Deleting --> Idle: Network Deleted
    
    Gathering --> Error: Fetch RouteAdvertisements Failed
    CheckingCompatibility --> Error: Validation Failed
    Creating --> Error: Creation Failed
    Deleting --> Error: Cleanup Failed
    Error --> Gathering: Retry (Exponential Backoff)
```

---

## Error Handling

### Network Creation Errors

#### ErrNetworkControllerTopologyNotManaged
- **Error**: Topology type not supported by this controller component
- **Handling**: Log at V(5), skip network (not an error)
  ```go
  if errors.Is(err, ErrNetworkControllerTopologyNotManaged) {
      klog.V(5).Infof("Network %s topology not managed by this controller", nadKey)
      return nil // Not our responsibility
  }
  ```

#### Other Creation Errors
- **Handling**: Return error, trigger retry with exponential backoff

---

### Network Deletion Errors

#### Cleanup Failure
- **Error**: `nc.Cleanup()` returns error
- **Handling**: Return error, DO NOT remove from maps, retry
  ```go
  if err := nc.Cleanup(); err != nil {
      return fmt.Errorf("failed to cleanup network %s: %w", nadKey, err)
  }
  // Only remove from maps after successful cleanup
  delete(c.networkControllers, nadKey)
  ```

**Reason**: Prevents network state desync (controller thinks network deleted but OVN resources remain)

---

### Route Advertisement Errors

#### RA CRD Not Found
- **Error**: NAD references RA CRD that doesn't exist
- **Handling**: Return error, prevent network creation
  ```go
  ra, err := c.raLister.RouteAdvertisements(namespace).Get(raName)
  if err != nil {
      return fmt.Errorf("RouteAdvertisements %s not found: %w", raName, err)
  }
  ```

#### RA Not Accepted
- **Error**: RA CRD exists but status != "Accepted"
- **Handling**: Return error, wait for admission controller to accept
  ```go
  if ra.Status.Condition != "Accepted" {
      return fmt.Errorf("RouteAdvertisements %s not Accepted (status: %s)", raName, ra.Status.Condition)
  }
  ```

**Reason**: Prevents creating networks with invalid route advertisement config

---

### Concurrent Reference Change Handling

#### Race Condition Protection
- **Problem**: Multiple NotifyNetworkRefChange() calls for same network
- **Solution**: `networkRefLock` protects pendingNetworkRefNodes map
- **Deduplication**: `shouldHandleNetworkRefChange()` checks previous state

#### State Tracking
- **Map**: `networkRefStates[networkKey][nodeName] = activeState`
- **Purpose**: Remember last known active/inactive state per node
- **Logic**: Only call HandleNetworkRefChange if state actually changed

---

### Default Network Protection

#### Never Delete Default Network
- **Logic**: DeleteNetwork() called on default network
- **Action**: Reset to default config instead of deleting
  ```go
  if isDefaultNetwork(nadKey) {
      // Don't delete, reconcile to default config
      return c.ensureNetwork(nadKey, DefaultNetInfo)
  }
  ```

**Reason**: Cluster must always have working default network

---

## Code Flow

### Main Reconciliation

```go
// Network Controller Reconciliation
func (c *NetworkController) syncNetwork(nadKey string) error {
    netInfo, exists := c.getNetworkInfo(nadKey)
    if !exists {
        // Network deleted, cleanup
        return c.deleteNetwork(nadKey)
    }
    
    // Phase 1: Check compatibility
    existingNC, hasExisting := c.networkControllers[nadKey]
    
    if hasExisting {
        compatible, err := isCompatible(existingNC.netInfo, netInfo)
        if err != nil {
            return err
        }
        
        if !compatible {
            // Phase 2: Delete incompatible network
            if err := c.deleteNetwork(nadKey); err != nil {
                return err
            }
            hasExisting = false // Proceed to create new
        }
    }
    
    // Phase 3: Gather additional network info (route advertisements)
    if c.raFeatureEnabled {
        raInfo, err := c.gatherRouteAdvertisements(netInfo)
        if err != nil {
            return fmt.Errorf("failed to gather route advertisements: %w", err)
        }
        netInfo = mergeRouteAdvertisements(netInfo, raInfo)
    }
    
    // Phase 4: Ensure network controller
    if !hasExisting {
        // Create new network controller
        nc, err := c.cm.NewNetworkController(netInfo, c.watchFactory, ...)
        if err != nil {
            if errors.Is(err, ErrNetworkControllerTopologyNotManaged) {
                klog.V(5).Infof("Topology %s not managed by this controller", netInfo.Topology)
                return nil
            }
            return fmt.Errorf("failed to create network controller: %w", err)
        }
        
        // Start network controller
        if err := nc.Start(); err != nil {
            return fmt.Errorf("failed to start network controller: %w", err)
        }
        
        // Add to maps
        state := &networkControllerState{
            nc:      nc,
            netInfo: netInfo,
        }
        c.networkControllers[nadKey] = state
        c.networksByID[netInfo.NetworkID] = state
        
        klog.Infof("Created and started network controller for %s", nadKey)
    } else {
        // Update existing network controller
        if err := existingNC.nc.Reconcile(netInfo); err != nil {
            return fmt.Errorf("failed to reconcile network controller: %w", err)
        }
        existingNC.netInfo = netInfo
        
        klog.V(5).Infof("Reconciled network controller for %s", nadKey)
    }
    
    // Phase 5: Reconcile pending network reference changes
    if c.dynamicUDNEnabled {
        if err := c.reconcileNetworkRefChanges(nadKey); err != nil {
            return fmt.Errorf("failed to reconcile network ref changes: %w", err)
        }
    }
    
    return nil
}

// Delete network controller
func (c *NetworkController) deleteNetwork(nadKey string) error {
    state, exists := c.networkControllers[nadKey]
    if !exists {
        return nil // Already deleted
    }
    
    // Special case: Default network never deleted
    if isDefaultNetwork(nadKey) {
        klog.V(5).Infof("Default network cannot be deleted, reconciling to default config")
        return c.syncNetwork(nadKey) // Reset to default
    }
    
    // Set stoppedAndDeleting flag to prevent notifications
    state.stoppedAndDeleting = true
    
    // Cleanup network controller (removes OVN resources)
    if err := state.nc.Cleanup(); err != nil {
        return fmt.Errorf("failed to cleanup network %s: %w", nadKey, err)
    }
    
    // Remove from maps
    delete(c.networkControllers, nadKey)
    delete(c.networksByID, state.netInfo.NetworkID)
    
    // Clear pending network reference state
    c.networkRefLock.Lock()
    delete(c.pendingNetworkRefNodes, nadKey)
    delete(c.networkRefStates, nadKey)
    c.networkRefLock.Unlock()
    
    klog.Infof("Deleted network controller for %s", nadKey)
    return nil
}

// Reconcile all running networks (route advertisements update)
func (c *NetworkController) syncRunningNetworks() error {
    // Gather all route advertisements
    allRAs, err := c.gatherAllRouteAdvertisements()
    if err != nil {
        return err
    }
    
    // Reconcile each running network
    for nadKey, state := range c.networkControllers {
        if state.stoppedAndDeleting {
            continue // Skip networks being torn down
        }
        
        // Update netInfo with new route advertisements
        netInfo := state.netInfo
        if raInfo, ok := allRAs[nadKey]; ok {
            netInfo = mergeRouteAdvertisements(netInfo, raInfo)
        }
        
        // Reconcile network controller
        if err := state.nc.Reconcile(netInfo); err != nil {
            klog.Errorf("Failed to reconcile network %s: %v", nadKey, err)
            // Continue processing other networks
        }
        
        // Update state
        state.netInfo = netInfo
    }
    
    return nil
}
```

---

## Troubleshooting

### Issue #1: Network not created after NAD added

**Symptoms**:
- NAD exists and annotated with network-id
- No network controller running (no OVN resources)
- No errors in NAD controller logs

**Diagnosis**:
```bash
# Check network controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "network controller"

# Check if network was queued
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "EnsureNetwork.*<nad-name>"

# Check for topology not managed error
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "topology.*not managed"
```

**Common Causes**:
1. **Topology not managed**: Node component doesn't handle this topology (e.g., cluster-manager-only topology)
2. **Route advertisement not accepted**: RA CRD referenced but not accepted
3. **Creation error**: Network controller creation failed

**Resolution**:
```bash
# Check RA CRD status (if applicable)
kubectl get routeadvertisements -A -o yaml | grep -A 5 "status:"

# Check NAD annotation for RA reference
kubectl get net-attach-def <nad> -n <namespace> -o jsonpath='{.metadata.annotations}'

# Force reconciliation (restart controller)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<xxx>
```

---

### Issue #2: Network not updating after NAD config change

**Symptoms**:
- NAD updated with new config (e.g., different subnets)
- Network controller still using old config
- Pods get IPs from old subnet range

**Diagnosis**:
```bash
# Check if network controller was reconciled
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "Reconciled network.*<nad-name>"

# Check compatibility decision
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "compatible.*<nad-name>"

# Check OVN logical switch subnets
ovn-nbctl --no-leader-only ls-list
ovn-nbctl --no-leader-only get Logical_Switch <network> other_config
```

**Common Causes**:
1. **Incompatible change**: Config change requires delete/recreate (not reconcile)
2. **Reconcile not called**: Network controller exists but Reconcile() not called
3. **Reconcile failed silently**: Error during reconciliation not surfaced

**Resolution**:
```bash
# Check for incompatible change (should see delete then create)
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep -A 5 "incompatible.*<nad-name>"

# Force delete and recreate
kubectl delete net-attach-def <nad> -n <namespace>
kubectl apply -f <updated-nad.yaml>
```

---

### Issue #3: All networks reconciling frequently (route advertisements)

**Symptoms**:
- Logs show "Reconciled network" for all networks repeatedly
- High CPU usage on network controller
- No functional issues but performance impact

**Diagnosis**:
```bash
# Check RouteAdvertisements updates
kubectl get routeadvertisements -A -w

# Check Node label/zone changes
kubectl get nodes -w -o json | jq -r '.metadata.labels, .metadata.annotations."k8s.ovn.org/zone-name"'

# Check reconciliation rate
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "syncRunningNetworks" | tail -20
```

**Common Causes**:
1. **RA CRD frequent updates**: RouteAdvertisements CRD being updated repeatedly
2. **Node label churn**: Node labels changing frequently (e.g., autoscaler)
3. **Informer watch restart**: Watch connection resets triggering full reconciliation

**Resolution**:
```bash
# Check RA update source
kubectl get routeadvertisements -A -o yaml | grep -A 3 "managedFields:"

# Reduce RA update frequency (if user-controlled)
# OR disable route advertisements feature if not needed
```

---

### Issue #4: Default network deleted, cluster broken

**Symptoms**:
- Pods cannot get IPs
- Cluster networking completely broken
- Logs show "DeleteNetwork called on default network"

**Diagnosis**:
```bash
# Check if default network controller exists
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep "default.*network controller"

# Check default network logical switch
ovn-nbctl --no-leader-only ls-list | grep ovn-default
```

**Common Causes**:
1. **Bug**: DeleteNetwork called on default network without protection
2. **Manual deletion**: Operator manually deleted default NAD

**Resolution**:
```bash
# Network controller should auto-recreate default network
# If not, restart network controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<xxx>

# Verify default network recreated
ovn-nbctl --no-leader-only ls-list | grep ovn-default

# If still broken, restart all ovnkube components
kubectl delete pod -n ovn-kubernetes --all
```

---

## Metrics

**Endpoint**: `:9109/metrics` (component metrics server)

### Network Controller Metrics

Currently, no dedicated Prometheus metrics exposed. Observability via:

1. **Logs**: Structured logging with V(5) for network lifecycle events
2. **Network Count**: Count entries in `networkControllers` map
3. **OVN Resources**: Query OVN databases for logical switches/routers

**Future Enhancement**: Add metrics for:
- `network_controllers_total{topology}`: Count of running network controllers by topology
- `network_controller_reconcile_duration_seconds`: Reconciliation latency histogram
- `network_controller_reconcile_errors_total{type}`: Error counter by type
- `network_controller_lifecycle_events_total{event}`: Created/deleted/reconciled counters

---

## Related Components

### Upstream Components
- **NAD Controller** ([nad-controller.md](nad-controller.md)): Calls EnsureNetwork/DeleteNetwork to trigger network lifecycle
- **RouteAdvertisements**: CRD defining BGP route advertisement config
- **Node**: Kubernetes Node resource (labels, zone annotations)

### Managed Components (Downstream)
- **Default Network Controller**: Manages cluster default network
- **Layer2 UDN Controller**: Manages Layer 2 user-defined networks
- **Layer3 UDN Controller**: Manages Layer 3 user-defined networks
- **Localnet UDN Controller**: Manages Localnet user-defined networks

### Controller Manager
- **NewNetworkController**: Factory for creating network controller instances
- **CleanupStaleNetworks**: Cleanup routine for orphaned OVN resources
- **Reconcile**: Update method for network controller config

---

## Performance Considerations

### Reconciliation Rate
- **Trigger**: NAD add/update/delete, RouteAdvertisements update, Node update
- **Frequency**: High NAD churn causes frequent reconciliations
- **Mitigation**: Idempotent reconciliation (no-op if config unchanged)

### syncRunningNetworks Overhead
- **Cost**: Iterates ALL network controllers, calls Reconcile() on each
- **Trigger**: Single RouteAdvertisements or Node update
- **Impact**: O(N) where N = number of networks
- **Mitigation**: Reconcile() is cheap if config unchanged (NBDB transactions only on changes)

### Network ID Indexing
- **Data Structure**: `networksByID` map for O(1) lookup
- **Benefit**: Fast network lookup without iterating all controllers
- **Maintained**: Updated on every network create/delete

---

## Security Considerations

### Network Controller Permissions
- **RBAC**: Network controller has broad OVN NBDB/SBDB permissions
- **Isolation**: Each network controller isolated (cannot access other networks' resources)
- **Protection**: Network ID uniqueness enforced by allocator

### Route Advertisement Validation
- **Admission Control**: RA CRD must be "Accepted" before use
- **Protection**: Prevents misconfigured route advertisements from breaking networks

---

## Future Enhancements

### Planned Features
1. **Prometheus Metrics**: Add network count, reconciliation latency, error rates
2. **Incremental Route Advertisement Reconciliation**: Only reconcile affected networks instead of all
3. **Network Controller Health Checks**: Periodic validation of managed networks
4. **Graceful Shutdown**: Cleanly stop all network controllers on component shutdown

### Known Limitations
1. **syncRunningNetworks Scales Poorly**: O(N) reconciliation on every RA/Node update
2. **No Network Controller Status**: No CRD status field showing network controller state
3. **Default Network Special Casing**: Default network has different lifecycle than UDNs

---

**Document Version**: 1.0  
**Status**: Active (Phase 2R New Controller Documentation)  
**Last Updated**: 2026-06-30
