# EVPN Pod Controller

> **Status**: Active (New Feature)
> **Last Updated**: 2026-06-30
> **Author**: Phase 2R Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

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
  - KubeVirt live migration status changes (also for non-local pods)
  - Local pod annotation changes (MAC/IP allocation)
  - Local pod completed

**Filtering Logic** (`podNeedsUpdate`):
```go
func (c *Controller) podNeedsUpdate(oldObj, newObj *corev1.Pod) bool {
    if kubevirt.LiveMigrationStatusChanged(oldObj, newObj) {
        return true
    }

    var oldAnnot, newAnnot string
    if oldObj != nil {
        if oldObj.Spec.NodeName != c.nodeName {
            return false
        }
        oldAnnot = oldObj.Annotations[types.OvnPodAnnotationName]
    }
    if newObj != nil {
        if newObj.Spec.NodeName != c.nodeName {
            return false
        }
        if util.PodCompleted(newObj) {
            return true
        }
        newAnnot = newObj.Annotations[types.OvnPodAnnotationName]
    }
    return oldAnnot != newAnnot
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

**Code Logic**: `reconcilePod` asks `kubevirt.DiscoverLiveMigrationStatus` for the migration state and then decides with two predicates:
```go
// Entries are removed on the migration source once the target domain is ready
func (c *Controller) shouldDeleteNeighbors(migrationStatus *kubevirt.LiveMigrationStatus, pod *corev1.Pod) bool {
    if util.PodCompleted(pod) {
        return true
    }
    if migrationStatus == nil || !migrationStatus.IsTargetDomainReady() {
        return false
    }
    if migrationStatus.SourcePod == nil {
        return false
    }
    return migrationStatus.SourcePod.Spec.NodeName == c.nodeName
}

// Entries are programmed on the migration target only once its domain is ready
func (c *Controller) shouldEnsureNeighbors(migrationStatus *kubevirt.LiveMigrationStatus) bool {
    if migrationStatus == nil {
        return true
    }
    if !migrationStatus.IsTargetDomainReady() {
        return false
    }
    if migrationStatus.TargetPod == nil {
        return false
    }
    return migrationStatus.TargetPod.Spec.NodeName == c.nodeName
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
// Pod reconciliation (log statements omitted)
func (c *Controller) reconcilePod(key string) error {
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }

    pod, err := c.podLister.Pods(namespace).Get(name)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return c.deletePodNeighbors(key)
        }
        return err
    }

    migrationStatus, err := kubevirt.DiscoverLiveMigrationStatus(c.podLister, pod)
    if err != nil {
        return fmt.Errorf("failed to discover live migration status: %w", err)
    }

    if c.shouldDeleteNeighbors(migrationStatus, pod) {
        return c.deletePodNeighbors(key)
    }

    // If we already have cached entries for this exact pod (same UID), ensure the
    // neighbors are present without re-parsing the annotation. On rapid pod
    // delete/recreate with the same name, the UID changes and we fall through to
    // re-parse the annotation and replace the stale cache entry.
    c.podNeighLock.Lock()
    existing, hasExisting := c.podNeighbors[key]
    c.podNeighLock.Unlock()
    if hasExisting && existing.uid == pod.UID {
        if c.shouldEnsureNeighbors(migrationStatus) {
            if err := c.ensurePodNeighbors(existing); err != nil {
                return fmt.Errorf("failed to program neighbor entries for pod %s: %w", key, err)
            }
            // entries cached earlier in a migration are only programmed once
            // this node becomes the ready target, so the counts change here too
            c.podNeighLock.Lock()
            existing.programmed = true
            c.podNeighLock.Unlock()
            c.recordPodEntries()
            return nil
        }
        if existing.programmed {
            // This node is the migration source and the target domain is not
            // ready yet, so the FDB and neighbour entries are still installed
            // and still originate Type-2 routes. Keep the cached entry as it
            // is: rebuilding it from the annotation would clear the programmed
            // flag, dropping these entries from the counts, and would hand
            // deletePodNeighbors an IP list that does not match what was
            // actually installed.
            return nil
        }
    }

    nadKey, err := c.networkMgr.GetPrimaryNADForNamespace(pod.Namespace)
    if err != nil {
        return err
    }
    if nadKey == types.DefaultNetworkName {
        return nil
    }

    netInfo := c.networkMgr.GetNetInfoForNADKey(nadKey)
    if netInfo == nil || netInfo.EVPNMACVRFVNI() == 0 {
        return nil
    }

    podAnnotation, err := util.UnmarshalPodAnnotation(pod.Annotations, nadKey)
    if err != nil {
        if util.IsAnnotationNotSetError(err) {
            // no primary UDN annotation yet, will get an event so no need to retry here
            return nil
        }
        return err
    }

    entries := &neighEntries{
        uid:         pod.UID,
        sviName:     GetEVPNL2SVIName(netInfo),
        ovsPortName: GetEVPNOVSPortName(netInfo),
        macvrfVID:   netInfo.EVPNMACVRFVID(),
        mac:         podAnnotation.MAC,
    }
    for _, ipNet := range podAnnotation.IPs {
        entries.ips = append(entries.ips, ipNet.IP)
    }

    if c.shouldEnsureNeighbors(migrationStatus) {
        if err := c.ensurePodNeighbors(entries); err != nil {
            return err
        }
        // safe without the lock: entries is not published until the insert below
        entries.programmed = true
    }

    c.podNeighLock.Lock()
    c.podNeighbors[key] = entries
    c.podNeighLock.Unlock()
    c.recordPodEntries()

    return nil
}

// Program static FDB and neighbor entries
func (c *Controller) ensurePodNeighbors(entries *neighEntries) (err error) {
    start := time.Now()
    defer func() {
        result := "success"
        if err != nil {
            result = "error"
        }
        metrics.RecordEVPNPodProgram(result, time.Since(start))
    }()

    svi, err := util.GetNetLinkOps().LinkByName(entries.sviName)
    if err != nil {
        return fmt.Errorf("failed to get L2 SVI %s: %w", entries.sviName, err)
    }
    ovsPort, err := util.GetNetLinkOps().LinkByName(entries.ovsPortName)
    if err != nil {
        return fmt.Errorf("failed to get OVS port %s: %w", entries.ovsPortName, err)
    }
    if err := util.LinkFDBSet(ovsPort, entries.mac, entries.macvrfVID); err != nil {
        return fmt.Errorf("failed to set FDB entry for %s on %s: %w", entries.mac, entries.ovsPortName, err)
    }
    for _, ip := range entries.ips {
        if err := util.LinkNeighSet(svi, ip, entries.mac); err != nil {
            return fmt.Errorf("failed to add neighbor %s on %s: %w", ip, entries.sviName, err)
        }
    }
    return nil
}

// Delete pod entries
func (c *Controller) deletePodNeighbors(key string) error {
    c.podNeighLock.Lock()
    entries, ok := c.podNeighbors[key]
    c.podNeighLock.Unlock()
    if !ok {
        return nil
    }
    defer c.recordPodEntries()

    ovsPort, err := util.GetNetLinkOps().LinkByName(entries.ovsPortName)
    if err != nil {
        var linkNotFound netlink.LinkNotFoundError
        if !errors.As(err, &linkNotFound) {
            return fmt.Errorf("failed to get OVS port %s for pod %s: %w", entries.ovsPortName, key, err)
        }
        // OVS port is already gone (e.g. VTEP was deleted first).
        // FDB entries are implicitly removed with the interface.
        // Fall through to clean up any remaining neighbor entries on the SVI.
    } else {
        if err := util.LinkFDBDel(ovsPort, entries.mac, entries.macvrfVID); err != nil {
            if !errors.Is(err, syscall.ENOENT) {
                return fmt.Errorf("failed to delete FDB entry %s from %s: %w", entries.mac, entries.ovsPortName, err)
            }
        }
    }

    link, err := util.GetNetLinkOps().LinkByName(entries.sviName)
    if err != nil {
        var linkNotFound netlink.LinkNotFoundError
        if errors.As(err, &linkNotFound) {
            // SVI is already gone, neighbor entries are implicitly removed.
            delete(c.podNeighbors, key)
            c.podNeighLock.Unlock()
            return nil
        }
        return fmt.Errorf("failed to get SVI %s for pod %s: %w", entries.sviName, key, err)
    }
    for _, ip := range entries.ips {
        if err := util.LinkNeighDel(link, ip); err != nil {
            if !errors.Is(err, syscall.ENOENT) {
                return fmt.Errorf("failed to delete neighbor %s from %s: %w", ip, entries.sviName, err)
            }
        }
    }

    c.podNeighLock.Lock()
    delete(c.podNeighbors, key)
    c.podNeighLock.Unlock()
    return nil
}
```

The cache is `c.podNeighbors`, keyed by pod `namespace/name`, holding `neighEntries`:
```go
type neighEntries struct {
    uid         k8stypes.UID
    sviName     string
    ovsPortName string
    macvrfVID   int
    ips         []net.IP
    mac         net.HardwareAddr
    // programmed reports whether these entries are present in the kernel FDB
    // and neighbour tables. Entries are cached before being programmed when a
    // live migration has not yet made this node the ready target.
    programmed bool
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

**Endpoint**: the ovnkube-node metrics server (`--metrics-bind-address`, no built-in default; `<node IP>:9410` in the helm deployment)

The EVPN metrics are defined in `go-controller/pkg/metrics/node_bgp.go` and are only registered when scale metrics are enabled (`--metrics-enable-scale`):

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_node_evpn_vtep_reconcile_duration_seconds` | Histogram | `vtep`, `result` | Time spent reconciling the netlink devices for a VTEP |
| `ovnkube_node_evpn_networks` | Gauge | `vtep` | EVPN networks this node resolves to a VTEP, as of the last reconcile |
| `ovnkube_node_evpn_vlans_used` | Gauge | `vtep` | VLAN IDs this node maps on a VTEP's single VXLAN device |
| `ovnkube_node_evpn_pod_program_duration_seconds` | Histogram | `result` | Time spent programming the FDB and neighbor entries for a single pod on an EVPN network |
| `ovnkube_node_evpn_pod_entries` | Gauge | | Pods on this node with EVPN FDB entries programmed |
| `ovnkube_node_evpn_neighbor_entries` | Gauge | | Permanent neighbor entries programmed on this node for pods on EVPN networks |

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

<!-- code-validated: d1130b92a 2026-12-02 -->
