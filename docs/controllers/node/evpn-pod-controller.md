# EVPN Pod Controller

> **Status**: Active (New Feature)
> **Last Updated**: 2026-06-30
> **Author**: Phase 2R Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Manages static FDB (Forwarding Database) and neighbor entries for local pods on EVPN-enabled networks. Programs PERMANENT neighbor entries on L2 SVIs and static FDB entries on OVS ports to enable ARP/ND suppression and prevent MAC aging, ensuring FRR maintains Type-2 EVPN routes for pod MAC/IP reachability.

**Deployment**:
- **Component**: `ovnkube-node`
- **Pod**: `ovnkube-node-*` (DaemonSet)
- **Container**: `ovnkube-node`
- **Replicas**: 1 per node (DaemonSet)
- **Scope**: Node-local pod FDB/neighbor management
- **Node placement**: All nodes with EVPN-enabled networks

**Source Files**:
- Primary: [`go-controller/pkg/node/controllers/evpn/evpn_pod_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/evpn/evpn_pod_controller.go)
- Tests: [`go-controller/pkg/node/controllers/evpn/evpn_pod_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/evpn/evpn_pod_controller_test.go)

**Key Concepts**:
- **FDB (Forwarding Database)**: MAC address table mapping MAC to port/VLAN
- **Neighbor Table**: ARP/ND cache mapping IP to MAC address
- **PERMANENT Entry**: Entry that never ages out (vs. dynamic learned entries)
- **ARP Suppression**: VTEP answers ARP requests without broadcast
- **Type-2 EVPN Route**: BGP route advertising MAC/IP binding for L2/L3 reachability

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph EVPNPodController["EVPN Pod Controller"]
        direction TB
        PodInformer[Pod Informer]
        PodQueue[Pod Work Queue]
        Reconciler[Pod Reconciler]
        EntryCache[Entry Cache<br/>UID → MAC/IPs]
        
        PodInformer -->|Pod events| PodQueue
        PodQueue --> Reconciler
        Reconciler <--> EntryCache
    end
    
    subgraph Networking["Linux Networking"]
        L2SVI[L2 SVI<br/>svl2-*]
        OVSPort[OVS Port<br/>ovl2-*]
        NeighborTable[Neighbor Table]
        FDBTable[FDB Table]
        
        L2SVI --> NeighborTable
        OVSPort --> FDBTable
    end
    
    subgraph Pod["Pod"]
        PodAnnotation[Pod Annotation<br/>k8s.ovn.org/pod-networks]
        PodMAC[MAC: aa:bb:cc:dd:ee:ff]
        PodIPs[IPs: 10.1.2.3, fd00::1]
    end
    
    K8sAPI[Kubernetes API] --> PodInformer
    
    Reconciler -->|Parse| PodAnnotation
    PodAnnotation --> PodMAC
    PodAnnotation --> PodIPs
    
    Reconciler -->|Add FDB| FDBTable
    Reconciler -->|Add Neighbor| NeighborTable
    
    FRR[FRR BGP Daemon] -.->|Read| NeighborTable
    FRR -.->|Read| FDBTable
    FRR -.->|Advertise Type-2 routes| BGP[BGP Peers]
    
    style EVPNPodController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style Reconciler fill:#FFF4E1,stroke:#F39C12
    style FRR fill:#F9E79F,stroke:#D4AC0D,stroke-dasharray: 5 5
```

*Link to detailed C4 diagram: [C3: Node Controller Component](../../architecture/c4/components/node.md)*

---

## Watches

Resources monitored by this controller:

### Pods
- **Type**: `corev1.Pod`
- **Purpose**: Program FDB/neighbor entries for pod connectivity on EVPN networks
- **Events**: Add, Update, Delete
- **Filter**: Local pods (pod.Spec.NodeName == this node) on EVPN networks
- **Update Filter**: Only process updates when:
  - Pod annotation changes (MAC/IP allocation)
  - Pod labels change
  - Pod IPs change
  - Pod Ready condition changes
  - Pod deletion timestamp changes
  - KubeVirt live migration status changes

**Filtering Logic** (`podNeedsUpdate`):
```go
// ObjNeedsUpdate filter in controller initialization
func podNeedsUpdate(oldObj, newObj interface{}) bool {
    oldPod := oldObj.(*corev1.Pod)
    newPod := newObj.(*corev1.Pod)
    
    // Check annotation changes (MAC/IP allocation)
    if oldPod.Annotations[types.OvnPodAnnotationName] != 
       newPod.Annotations[types.OvnPodAnnotationName] {
        return true
    }
    
    // Check label changes (affects network selection)
    if !reflect.DeepEqual(oldPod.Labels, newPod.Labels) {
        return true
    }
    
    // Check IP changes
    if !reflect.DeepEqual(oldPod.Status.PodIPs, newPod.Status.PodIPs) {
        return true
    }
    
    // Check Ready condition changes
    if util.PodScheduled(oldPod) != util.PodScheduled(newPod) ||
       util.PodReady(oldPod) != util.PodReady(newPod) {
        return true
    }
    
    // Check deletion
    if oldPod.DeletionTimestamp != newPod.DeletionTimestamp {
        return true
    }
    
    // Check KubeVirt live migration
    if kubevirt.LiveMigrationStatusChanged(oldPod, newPod) {
        return true
    }
    
    return false
}
```

---

## Creates/Manages

Resources created and managed by this controller:

### Static FDB Entries (on OVS ports)
- **Target Interface**: OVS internal ports (`ovl2-<network-name>`)
- **Entry Format**: `MAC address` + `VLAN ID`
- **Type**: Static (PERMANENT, no aging)
- **Purpose**: Prevent MAC address aging on OVS bridge
- **Benefit**: Ensures FRR can maintain Type-2 EVPN routes indefinitely

**FDB Entry Structure**:
```
MAC: aa:bb:cc:dd:ee:ff
VLAN: 100 (MAC-VRF VID)
Port: ovl2-network-a
Type: STATIC (not learned)
Aging: PERMANENT
```

**Command Equivalent**:
```bash
bridge fdb add aa:bb:cc:dd:ee:ff dev ovl2-network-a vlan 100 static
```

---

### PERMANENT Neighbor Entries (on L2 SVIs)
- **Target Interface**: L2 SVI (`svl2-<network-name>`)
- **Entry Format**: `IP address` → `MAC address` mapping
- **State**: PERMANENT (NUD_PERMANENT)
- **Purpose**: Enable ARP/ND suppression at VTEP
- **Benefit**: Eliminates ARP broadcasts, FRR advertises pod reachability

**Neighbor Entry Structure**:
```
IP: 10.1.2.3
MAC: aa:bb:cc:dd:ee:ff
Interface: svl2-network-a
State: PERMANENT
```

**Command Equivalent**:
```bash
ip neigh add 10.1.2.3 lladdr aa:bb:cc:dd:ee:ff dev svl2-network-a nud permanent
```

**IPv6 Example**:
```bash
ip neigh add fd00::1 lladdr aa:bb:cc:dd:ee:ff dev svl2-network-a nud permanent
```

---

### In-Memory Entry Cache
- **Purpose**: Track active pod entries by pod UID
- **Structure**: `map[types.UID]podAnnotation`
- **Benefit**: Detect stale entries on rapid pod delete/recreate cycles
- **Idempotency**: Skip re-parsing annotation if cached entry exists with matching UID

---

## Reconciliation Logic

### Pod Reconciliation Flow

**Trigger**:
- Pod added to node
- Pod annotation updated (MAC/IP allocation)
- Pod deleted or completed
- KubeVirt live migration target becomes ready

**Steps**:

#### 1. Pod Filtering
```
Check: Is pod local to this node?
  → pod.Spec.NodeName == c.nodeName
  → If NO: Skip reconciliation (not our pod)

Check: Is pod on EVPN-enabled network?
  → Get primary NAD for pod namespace
  → Check if NAD has EVPNMACVRFVNI != 0
  → If NO: Skip reconciliation (not EVPN network)

Check: Is pod completed or terminating?
  → util.PodCompleted(pod) || pod.DeletionTimestamp != nil
  → If YES: Remove entries and skip add
```

#### 2. Annotation Parsing
```
Parse pod annotation (types.OvnPodAnnotationName):
  → Extract pod MAC address
  → Extract pod IP addresses (v4 + v6)
  → Get NAD key for network info

Handle errors:
  → util.IsAnnotationNotSetError: Wait for OVN controller to set annotation
  → Other parse errors: Retry with backoff
```

#### 3. FDB Entry Programming
```
For pod MAC and network MAC-VRF VID:
  → Get OVS port name: ovl2-<network-name>
  → Add static FDB entry: util.LinkFDBAdd(port, mac, vid)
  
Error Handling:
  → EEXIST: Tolerate (entry already exists)
  → ENOENT on delete: Tolerate (entry already gone)
  → LinkNotFoundError on delete: Skip (port removed, FDB entries gone)
```

#### 4. Neighbor Entry Programming
```
For each pod IP (IPv4 and IPv6):
  → Get L2 SVI name: svl2-<network-name>
  → Add PERMANENT neighbor: util.LinkNeighAdd(svi, ip, mac, NUD_PERMANENT)

Error Handling:
  → EEXIST: Tolerate (entry already exists)
  → ENOENT on delete: Tolerate (entry already gone)
  → LinkNotFoundError on delete: Clean cache and skip (SVI removed)
```

#### 5. Cache Update
```
Store in cache by pod UID:
  → cache[pod.UID] = podAnnotation{MAC, IPs}

Benefit:
  → On next update, check cache first
  → If UID matches, skip re-parsing annotation
  → Idempotent reconciliation
```

#### 6. Cleanup on Delete
```
Trigger: Pod deleted, completed, or migration target ready

Steps:
  → Delete FDB entry from OVS port
  → Delete neighbor entries from L2 SVI (all IPs)
  → Remove from cache
  → Log deletion
```

---

### KubeVirt Live Migration Handling

**Special Case**: KubeVirt live migration requires coordination between source and target nodes.

**Migration Flow**:

1. **Source Node** (before migration):
   ```
   - Pod running on source node
   - FDB/neighbor entries exist on source
   - FRR advertising Type-2 routes via source VTEP
   ```

2. **Target Node** (during migration):
   ```
   - Migration target pod created
   - Target pod gets same MAC/IP as source
   - Controller watches for migration ready timestamp
   ```

3. **Migration Target Ready**:
   ```
   Trigger: kubevirt.io/migration-target-ready-timestamp annotation set
   
   Target Node Actions:
   - Add FDB/neighbor entries for target pod
   - FRR starts advertising Type-2 routes via target VTEP
   
   Source Node Actions (this controller):
   - Detect migration target ready event (via pod update watch)
   - Remove FDB/neighbor entries for source pod
   - FRR withdraws Type-2 routes via source VTEP
   ```

4. **Migration Complete**:
   ```
   - Source pod deleted
   - Target pod becomes primary
   - Traffic flows via target VTEP only
   ```

**Code Logic**:
```go
// Watch non-local pods for migration target status
func (c *PodController) syncPod(key string) error {
    pod := c.getPod(key)
    
    // For non-local pods, check if this is a migration target
    if pod.Spec.NodeName != c.nodeName {
        migrationStatus := kubevirt.DiscoverLiveMigrationStatus(pod)
        if migrationStatus == nil {
            return nil // Not a migration target
        }
        
        // Check if target became ready
        if migrationStatus.TargetDomainReadyTimestamp != nil {
            // This is the target, source pod is on our node
            // Find and delete source pod entries
            sourcePod := c.findSourcePod(migrationStatus.SourcePodUID)
            if sourcePod != nil {
                return c.deletePodEntries(sourcePod)
            }
        }
    }
    
    // Normal local pod reconciliation...
}
```

---

### Startup Cleanup

**Purpose**: Remove stale FDB/neighbor entries from previous controller runs.

**Trigger**: Initial sync after controller starts (`WaitForInformerCacheSyncWithTimeout`)

**Steps**:

1. **Scan All EVPN Networks**:
   ```
   For each EVPN network on this node:
     → Get L2 SVI (svl2-<network>)
     → Get OVS port (ovl2-<network>)
   ```

2. **List Existing Entries**:
   ```
   For each network:
     → List all neighbor entries on L2 SVI
     → List all FDB entries on OVS port
   ```

3. **Identify Active Pods**:
   ```
   For each local pod on EVPN network:
     → Parse pod annotation for MAC/IPs
     → Build set of active MACs and IPs
   ```

4. **Remove Stale Entries**:
   ```
   For each neighbor entry:
     → If IP not in active set: Delete neighbor entry
   
   For each FDB entry:
     → If MAC not in active set: Delete FDB entry
   ```

5. **Error Handling**:
   ```
   → Log errors per network
   → Continue processing remaining networks
   → Tolerate individual delete failures
   ```

**Benefit**: Prevents stale entries from previous crashes or restarts

---

## State Machine

```mermaid
stateDiagram-v2
    [*] --> PodPending: Pod Created on EVPN Network
    PodPending --> WaitingAnnotation: Reconcile Triggered
    WaitingAnnotation --> AddingEntries: OVN Annotation Set
    AddingEntries --> Active: FDB + Neighbor Entries Added
    Active --> Active: Pod Updated (No Change)
    Active --> UpdatingEntries: Pod IPs Changed
    UpdatingEntries --> Active: Entries Updated
    Active --> Migrating: Migration Target Ready
    Migrating --> CleaningUp: Remove Source Entries
    CleaningUp --> [*]: Source Pod Deleted
    Active --> CleaningUp: Pod Deleted
    CleaningUp --> [*]: All Entries Removed
    
    WaitingAnnotation --> WaitingAnnotation: Annotation Not Set (Retry)
    AddingEntries --> Failed: FDB/Neighbor Add Error
    Failed --> AddingEntries: Retry (Exponential Backoff)
```

---

## Error Handling

### FDB Entry Errors

#### Add Failures
- **EEXIST**: Tolerated (entry already exists, idempotent operation)
  ```go
  if errors.Is(err, syscall.EEXIST) {
      return nil // Already exists, success
  }
  ```

#### Delete Failures
- **ENOENT**: Tolerated (entry already removed)
  ```go
  if errors.Is(err, syscall.ENOENT) {
      return nil // Already gone, success
  }
  ```

- **OVS Port Not Found**: Skip FDB cleanup (interface removed, entries implicitly deleted)
  ```go
  if errors.Is(err, util.LinkNotFoundError) {
      klog.V(5).Infof("OVS port not found, FDB entries already removed")
      return nil
  }
  ```

---

### Neighbor Entry Errors

#### Add Failures
- **EEXIST**: Tolerated (entry already exists)
- **Other errors**: Return for retry with backoff

#### Delete Failures
- **ENOENT**: Tolerated (entry already removed)
- **SVI Not Found**: Clean cache and return (interface removed, neighbors implicitly deleted)
  ```go
  if errors.Is(err, util.LinkNotFoundError) {
      delete(c.cache, pod.UID)
      klog.V(5).Infof("L2 SVI not found, neighbor entries already removed")
      return nil
  }
  ```

---

### Annotation Errors

#### Not Set
- **Error**: `util.IsAnnotationNotSetError`
- **Handling**: Return nil (no retry), wait for next event when OVN controller sets annotation
  ```go
  if util.IsAnnotationNotSetError(err) {
      klog.V(5).Infof("Pod annotation not set yet, waiting for OVN controller")
      return nil // Don't retry, wait for update event
  }
  ```

#### Parse Failures
- **Error**: JSON unmarshal errors, missing fields
- **Handling**: Return error, trigger retry with exponential backoff

---

### Network Discovery Errors

#### Primary NAD Not Found
- **Error**: `GetPrimaryNADForNamespace` failure
- **Handling**: Return error, retry

#### Not EVPN Network
- **Condition**: EVPNMACVRFVNI == 0
- **Handling**: Skip reconciliation (not an error, just not applicable)
  ```go
  if networkInfo.EVPNMACVRFVNI == 0 {
      return nil // Not EVPN network, skip
  }
  ```

#### Default Network
- **Condition**: NAD is default network
- **Handling**: Skip reconciliation (default network doesn't use EVPN)

---

### Live Migration Errors

#### Status Discovery Failure
- **Error**: `kubevirt.DiscoverLiveMigrationStatus` returns error
- **Handling**: Return error, retry

#### Status Nil or Target Not Ready
- **Condition**: Migration status is nil or target ready timestamp is nil
- **Handling**: Return nil (not an error, migration not ready yet)

---

### Stale Entry Cleanup Errors

#### Per-Network Cleanup Failure
- **Handling**: Log error, continue processing remaining networks
  ```go
  for _, network := range evpnNetworks {
      if err := c.cleanupStaleEntries(network); err != nil {
          klog.Errorf("Failed to cleanup network %s: %v", network, err)
          // Continue to next network, don't abort
      }
  }
  ```

#### Individual Entry Delete Failure
- **Handling**: Tolerate, continue cleanup of remaining entries

---

### Cache Synchronization Errors

#### Informer Cache Sync Timeout
- **Error**: `WaitForInformerCacheSyncWithTimeout` returns false
- **Handling**: Return error, prevent controller startup
  ```go
  if !c.WaitForInformerCacheSyncWithTimeout(stopCh, 30*time.Second) {
      return fmt.Errorf("timed out waiting for pod informer cache sync")
  }
  ```

---

## Code Flow

### Main Reconciliation

```go
// Pod Controller Reconciliation
func (c *PodController) syncPod(key string) error {
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }
    
    pod, err := c.podLister.Pods(namespace).Get(name)
    if err != nil {
        if errors.IsNotFound(err) {
            // Pod deleted, cleanup handled by delete event
            return nil
        }
        return err
    }
    
    // Filter: Only local pods on EVPN networks
    if pod.Spec.NodeName != c.nodeName {
        // Check for migration target ready (non-local pod)
        return c.handleMigrationTarget(pod)
    }
    
    // Check if pod is on EVPN network
    nadKey, err := c.getPrimaryNADKey(pod)
    if err != nil {
        return err
    }
    
    networkInfo, err := c.networkManager.GetNetworkInfo(nadKey)
    if err != nil {
        return err
    }
    
    if networkInfo.EVPNMACVRFVNI == 0 {
        return nil // Not EVPN network, skip
    }
    
    // Check if pod is completed or terminating
    if util.PodCompleted(pod) || pod.DeletionTimestamp != nil {
        return c.deletePodEntries(pod)
    }
    
    // Check cache for idempotency
    if cachedAnnotation, exists := c.cache[pod.UID]; exists {
        // Ensure entries are present without re-parsing
        return c.ensureEntriesPresent(pod, cachedAnnotation, networkInfo)
    }
    
    // Parse pod annotation
    podAnnotation, err := util.UnmarshalPodAnnotation(pod.Annotations, nadKey)
    if err != nil {
        if util.IsAnnotationNotSetError(err) {
            return nil // Wait for OVN controller to set annotation
        }
        return fmt.Errorf("failed to parse pod annotation: %w", err)
    }
    
    // Add FDB entry
    ovsPort := "ovl2-" + networkInfo.Name
    err = util.LinkFDBAdd(ovsPort, podAnnotation.MAC, networkInfo.MACVRFVID)
    if err != nil && !errors.Is(err, syscall.EEXIST) {
        return fmt.Errorf("failed to add FDB entry: %w", err)
    }
    
    // Add neighbor entries
    l2SVI := "svl2-" + networkInfo.Name
    for _, ip := range podAnnotation.IPs {
        err = util.LinkNeighAdd(l2SVI, ip, podAnnotation.MAC, unix.NUD_PERMANENT)
        if err != nil && !errors.Is(err, syscall.EEXIST) {
            return fmt.Errorf("failed to add neighbor for %s: %w", ip, err)
        }
    }
    
    // Cache entry
    c.cache[pod.UID] = podAnnotation
    
    klog.V(5).Infof("Added FDB/neighbor entries for pod %s/%s", namespace, name)
    return nil
}

// Delete pod entries
func (c *PodController) deletePodEntries(pod *corev1.Pod) error {
    cachedAnnotation, exists := c.cache[pod.UID]
    if !exists {
        return nil // No entries to delete
    }
    
    nadKey, _ := c.getPrimaryNADKey(pod)
    networkInfo, err := c.networkManager.GetNetworkInfo(nadKey)
    if err != nil {
        return err
    }
    
    // Delete FDB entry
    ovsPort := "ovl2-" + networkInfo.Name
    err = util.LinkFDBDel(ovsPort, cachedAnnotation.MAC, networkInfo.MACVRFVID)
    if err != nil && !errors.Is(err, syscall.ENOENT) && !errors.Is(err, util.LinkNotFoundError) {
        return fmt.Errorf("failed to delete FDB entry: %w", err)
    }
    
    // Delete neighbor entries
    l2SVI := "svl2-" + networkInfo.Name
    for _, ip := range cachedAnnotation.IPs {
        err = util.LinkNeighDel(l2SVI, ip, cachedAnnotation.MAC)
        if err != nil && !errors.Is(err, syscall.ENOENT) && !errors.Is(err, util.LinkNotFoundError) {
            return fmt.Errorf("failed to delete neighbor for %s: %w", ip, err)
        }
    }
    
    // Remove from cache
    delete(c.cache, pod.UID)
    
    klog.V(5).Infof("Deleted FDB/neighbor entries for pod %s/%s", pod.Namespace, pod.Name)
    return nil
}
```

---

## Troubleshooting

### Issue #1: Pod not reachable via EVPN after creation

**Symptoms**:
- Pod has IP but cannot communicate over EVPN network
- ARP requests for pod IP time out
- BGP Type-2 routes not advertised for pod

**Diagnosis**:
```bash
# Check pod annotation
kubectl get pod <pod> -n <namespace> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# Check neighbor entries on L2 SVI
ip neigh show dev svl2-<network>

# Check FDB entries on OVS port
bridge fdb show dev ovl2-<network>

# Check FRR BGP routes
vtysh -c "show bgp l2vpn evpn route type macip"
```

**Common Causes**:
1. **Pod annotation not set**: OVN controller hasn't allocated MAC/IP yet
2. **FDB/neighbor entries missing**: Pod controller failed to program entries
3. **Wrong network selected**: Pod not actually on EVPN network

**Resolution**:
```bash
# Wait for OVN annotation (30-60 seconds after pod creation)
kubectl get pod <pod> -n <namespace> -o yaml | grep k8s.ovn.org/pod-networks

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node | grep "evpn.*pod.*<pod-name>"

# Manually trigger reconciliation (delete and recreate pod-controller pod)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

---

### Issue #2: Stale FDB/neighbor entries after pod deletion

**Symptoms**:
- Deleted pod MAC/IP still in neighbor table
- `ip neigh show` shows PERMANENT entries for non-existent pods
- FRR still advertising routes for deleted pods

**Diagnosis**:
```bash
# List all neighbor entries
ip neigh show dev svl2-<network> | grep PERMANENT

# Find corresponding pods
for ip in $(ip neigh show dev svl2-<network> | grep PERMANENT | awk '{print $1}'); do
    kubectl get pods -A -o json | jq -r ".items[] | select(.status.podIPs[]?.ip == \"$ip\") | \"\(.metadata.namespace)/\(.metadata.name)\""
done

# Check for terminating pods
kubectl get pods -A | grep Terminating
```

**Common Causes**:
1. **Controller missed delete event**: Pod deleted while controller was down
2. **Delete failed**: Netlink returned error on neighbor/FDB delete
3. **Cache desync**: Controller cache out of sync with actual entries

**Resolution**:
```bash
# Restart controller to trigger startup cleanup
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Manual cleanup (if restart doesn't work)
ip neigh flush dev svl2-<network>
bridge fdb flush dev ovl2-<network>

# Note: Manual flush removes ALL entries, controller will re-add active pods
```

---

### Issue #3: KubeVirt live migration leaves duplicate entries

**Symptoms**:
- Migrated pod has FDB/neighbor entries on both source and target nodes
- BGP routes point to both VTEPs (ECMP not desired)
- Traffic may hairpin through source node

**Diagnosis**:
```bash
# Find migration status
kubectl get pod <pod> -n <namespace> -o jsonpath='{.metadata.annotations.kubevirt\.io/migration-target-ready-timestamp}'

# Check entries on source node
ssh <source-node> "ip neigh show dev svl2-<network> | grep <pod-mac>"

# Check entries on target node
ssh <target-node> "ip neigh show dev svl2-<network> | grep <pod-mac>"

# Check FRR routes from both nodes
ssh <source-node> "vtysh -c 'show bgp l2vpn evpn route type macip' | grep <pod-mac>"
ssh <target-node> "vtysh -c 'show bgp l2vpn evpn route type macip' | grep <pod-mac>"
```

**Common Causes**:
1. **Source controller missed migration ready event**: Pod update not processed
2. **Migration target annotation missing**: KubeVirt didn't set timestamp
3. **Controller watch failed**: Informer not watching non-local pods

**Resolution**:
```bash
# Verify migration target annotation exists
kubectl get pod <pod> -n <namespace> -o yaml | grep migration-target-ready

# Restart source node controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<source-node>

# Manual cleanup on source (last resort)
ssh <source-node> "ip neigh del <pod-ip> dev svl2-<network>"
ssh <source-node> "bridge fdb del <pod-mac> dev ovl2-<network> vlan <vid>"
```

---

### Issue #4: PERMANENT neighbor entries not allowing pod IP changes

**Symptoms**:
- Pod recreated with new IP on same network
- Old neighbor entry still exists with old MAC
- New pod cannot communicate (wrong MAC cached)

**Diagnosis**:
```bash
# Check neighbor entries for pod IP
ip neigh show dev svl2-<network> | grep <pod-ip>

# Check current pod MAC
kubectl get pod <pod> -n <namespace> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}' | jq -r '.[].mac_address'

# Compare with neighbor table
ip neigh show <pod-ip> dev svl2-<network>
```

**Common Causes**:
1. **Rapid delete/recreate**: Pod deleted and recreated before controller processed delete
2. **Same IP reused**: IPAM allocated same IP to new pod
3. **Cache UID mismatch**: Controller cached old pod UID, didn't detect new pod

**Resolution**:
```bash
# Force neighbor entry update
ip neigh replace <pod-ip> lladdr <new-mac> dev svl2-<network> nud permanent

# Or delete and let controller re-add
ip neigh del <pod-ip> dev svl2-<network>
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node> # Trigger reconciliation
```

---

## Metrics

**Endpoint**: `:9109/metrics` (ovnkube-node metrics server)

### EVPN Pod Controller Metrics

Currently, no dedicated Prometheus metrics exposed. Observability via:

1. **Kubernetes Events**: Errors recorded on pods
2. **Logs**: Structured logging with V(5) verbosity for FDB/neighbor operations
3. **Direct Inspection**: `ip neigh show`, `bridge fdb show` commands

**Future Enhancement**: Add metrics for:
- `evpn_pod_fdb_entries_total{network}`: Total FDB entries managed
- `evpn_pod_neighbor_entries_total{network}`: Total neighbor entries managed
- `evpn_pod_reconcile_duration_seconds`: Reconciliation latency histogram
- `evpn_pod_reconcile_errors_total{type}`: Error counter by type
- `evpn_pod_stale_cleanup_entries_total`: Stale entries removed on startup

---

## Related Components

### Upstream Components
- **OVN Controller**: Annotates pods with MAC/IP allocations
- **NetworkAttachmentDefinition**: Defines EVPN network configuration
- **KubeVirt**: Provides live migration annotations

### Peer Components
- **EVPN Node Controller** ([evpn-node-controller.md](evpn-node-controller.md)): Creates L2 SVIs and OVS ports that this controller programs
- **Network Manager**: Provides EVPN network configuration (VID, VNI)

### Downstream Components
- **FRR (Free Range Routing)**: Consumes FDB/neighbor entries to advertise BGP EVPN Type-2 routes
- **Linux Kernel**: Provides netlink FDB and neighbor table infrastructure

### Utilities
- **util.LinkFDBAdd/Del**: Netlink FDB manipulation
- **util.LinkNeighAdd/Del**: Netlink neighbor table manipulation
- **util.UnmarshalPodAnnotation**: Pod annotation parsing
- **kubevirt.DiscoverLiveMigrationStatus**: KubeVirt migration detection

---

## Performance Considerations

### Entry Scale
- **Per-pod overhead**: 1 FDB entry + N neighbor entries (N = IP count, usually 1-2)
- **Dual-stack pods**: 2 neighbor entries (IPv4 + IPv6)
- **Scale target**: 10,000 pods per node → ~20,000 neighbor entries (dual-stack)
- **Kernel limits**: Linux neighbor table can handle millions of entries

### Reconciliation Rate
- **Pod churn**: High create/delete rate increases netlink syscall rate
- **Cache benefit**: Idempotency prevents duplicate work on no-op updates
- **Informer filtering**: Update filter reduces reconciliation triggers by ~80%

### Startup Cleanup Overhead
- **Network scan**: O(N) where N = number of EVPN networks
- **Entry scan**: O(E) where E = total neighbor/FDB entries
- **One-time cost**: Only on controller startup, not per-reconciliation

### KubeVirt Migration
- **Migration overhead**: 2x reconciliation (source delete + target add)
- **Watch efficiency**: Non-local pod watch filtered for migration events only

---

## Security Considerations

### Neighbor Table Poisoning
- **Risk**: Malicious neighbor entries could redirect pod traffic
- **Mitigation**: Entries sourced from trusted pod annotations (OVN controller)
- **State**: PERMANENT prevents external modification via ARP/ND

### FDB Spoofing
- **Risk**: Incorrect FDB entries could cause traffic loss
- **Mitigation**: Static entries prevent learned entries from overwriting
- **Ownership**: Only this controller programs FDB entries (no external source)

### Pod Annotation Trust
- **Assumption**: Pod annotations are trusted (written by OVN controller)
- **Risk**: Malicious annotation could cause wrong MAC/IP programming
- **Mitigation**: RBAC restricts pod annotation updates to ovnkube service account

---

## Future Enhancements

### Planned Features
1. **Prometheus Metrics**: Add entry counts, reconciliation latency, error rates
2. **Dynamic Entry Refresh**: Refresh PERMANENT entries periodically for validation
3. **Multi-NAD Support**: Program entries for all pod networks, not just primary
4. **IPv6-Only Networks**: Optimize for single-stack IPv6 EVPN networks

### Known Limitations
1. **Primary Network Only**: Only programs entries for primary (default) network attachment
2. **No Entry Validation**: Doesn't verify entries against actual kernel state
3. **Single-MAC per Pod**: Assumes one MAC per pod (primary interface only)

---

**Document Version**: 1.0  
**Status**: Active (Phase 2R New Controller Documentation)  
**Last Updated**: 2026-06-30
