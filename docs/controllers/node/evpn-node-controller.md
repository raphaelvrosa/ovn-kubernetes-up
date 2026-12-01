# EVPN Node Controller

> **Status**: Active (New Feature)
> **Last Updated**: 2026-06-29
> **Author**: Phase 2R Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## Overview

**Purpose**: Manages EVPN (Ethernet VPN) infrastructure on each node for BGP-based Layer 2/Layer 3 VXLAN networking. Reconciles VTEP (VXLAN Tunnel Endpoint) custom resources by creating and managing Linux network devices (bridges, VXLANs, SVIs) and OVS ports, and maintains static FDB and neighbor entries for pods on EVPN networks to enable ARP/ND suppression and Type-2 route advertisement via FRR.

**Deployment**:
- **Component**: `ovnkube-node`
- **Pod**: `ovnkube-node-*` (DaemonSet)
- **Container**: `ovnkube-node`
- **Replicas**: 1 per node (DaemonSet)
- **Scope**: Node-local EVPN infrastructure management
- **Node placement**: All nodes with EVPN-enabled networks

**Source Files**:
- Primary: [`go-controller/pkg/node/controllers/evpn/evpn_node_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/evpn/evpn_node_controller.go)
- Utils: [`go-controller/pkg/node/controllers/evpn/utils.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/evpn/utils.go)
- Tests: [`go-controller/pkg/node/controllers/evpn/evpn_node_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/evpn/evpn_node_controller_test.go)

**Key Concepts**:
- **EVPN (Ethernet VPN)**: BGP-based VPN technology for Layer 2/Layer 3 VXLAN networks
- **VTEP (VXLAN Tunnel Endpoint)**: Custom resource defining VXLAN tunnel endpoints
- **VID (VLAN ID)**: VLAN identifier mapping to VNI (VXLAN Network Identifier)
- **SVI (Switched Virtual Interface)**: Layer 3 interface for routing on EVPN networks
- **MAC-VRF**: MAC Virtual Routing and Forwarding instance
- **IP-VRF**: IP Virtual Routing and Forwarding instance
- **FRR**: Free Range Routing software suite for BGP routing

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph EVPNNodeController["EVPN Node Controller"]
        direction TB
        VTEPController[VTEP Controller]
        NADReconciler[NAD Reconciler]
        PodController[Pod Controller]
        
        VTEPInformer[VTEP Informer]
        NodeInformer[Node Informer]
        PodInformer[Pod Informer]
        NADInformer[NAD Informer]
        
        NDM[NetLink Device Manager]
        OVSClient[OVS Client]
        
        VTEPInformer --> VTEPController
        NodeInformer --> VTEPController
        NADInformer --> NADReconciler
        PodInformer --> PodController
        
        VTEPController --> NDM
        VTEPController --> OVSClient
        NADReconciler --> VTEPController
        PodController --> OVSClient
    end
    
    subgraph LinuxNetworking["Linux Networking Stack"]
        EVPNBridge[EVPN Bridge<br/>evbr-*]
        VXLAN4[VXLAN IPv4<br/>evx4-*]
        VXLAN6[VXLAN IPv6<br/>evx6-*]
        L3SVI[L3 SVI<br/>svl3-*]
        L2SVI[L2 SVI<br/>svl2-*]
    end
    
    subgraph OVS["Open vSwitch"]
        BrInt[br-int]
        OVSPort[OVS Port<br/>ovl2-*]
    end
    
    K8sAPI[Kubernetes API] --> VTEPInformer
    K8sAPI --> NodeInformer
    K8sAPI --> PodInformer
    K8sAPI --> NADInformer
    
    NDM --> EVPNBridge
    NDM --> VXLAN4
    NDM --> VXLAN6
    NDM --> L3SVI
    NDM --> L2SVI
    
    OVSClient --> BrInt
    BrInt --> OVSPort
    
    VTEPController -->|Write annotations| K8sAPI
    
    FRR[FRR BGP Daemon] -.->|Reads FDB/Neighbor| L2SVI
    FRR -.->|Advertises Type-2 routes| EVPNBridge
    
    style EVPNNodeController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style VTEPController fill:#FFF4E1,stroke:#F39C12
    style NDM fill:#E8F8F5,stroke:#16A085
    style FRR fill:#F9E79F,stroke:#D4AC0D,stroke-dasharray: 5 5
```

*Link to detailed C4 diagram: [C3: Node Controller Component](../../architecture/c4/components/node.md)*

---

### Sub-Controllers

The EVPN Node Controller operates **three independent sub-controllers**:

#### 1. VTEP Controller
**Purpose**: Manages VTEP infrastructure lifecycle

**Responsibilities**:
- Discover or validate VTEP IP addresses from node addresses
- Create EVPN bridge and dual-stack VXLAN devices with VID-VNI mappings
- Provision L2 and L3 SVIs for each EVPN network
- Create OVS internal ports on br-int with MAC-VRF logical switch port references
- Handle synthetic reconcile triggers (node address changes, annotation invalidation)
- Cleanup all devices when VTEPs are deleted or become invalid

#### 2. NAD Reconciler
**Purpose**: Synchronize VTEP state with active networks

**Responsibilities**:
- Triggered when NetworkAttachmentDefinitions referencing a VTEP are added/removed
- Reconcile VTEP to update VID/VNI mappings
- Manage SVI and OVS port lifecycle based on active EVPN networks
- Ensure only networks in use have corresponding Linux devices

#### 3. Pod Controller
**Purpose**: Program FDB and neighbor entries for pod connectivity

**Responsibilities**:
- For local pods on EVPN networks: program PERMANENT static FDB entries on OVS ports
- Add neighbor entries on L2 SVIs using pod MAC/IP annotations
- Enable ARP/ND suppression
- Ensure FRR advertises Type-2 EVPN routes for pod reachability
- Handle KubeVirt live migration (remove source pod entries when target becomes ready)
- Clean stale entries from previous controller runs

---

## Watches

Resources monitored by this controller:

### VTEP Custom Resources
- **Type**: `VTEP` (Custom Resource)
- **Purpose**: Define VXLAN tunnel endpoints for EVPN networks
- **Events**: Add, Update, Delete
- **Filter**: VTEPs assigned to this node
- **Handler**: VTEP Controller reconciliation

### Node Resources
- **Type**: `corev1.Node`
- **Purpose**: Track node address changes for VTEP IP discovery
- **Events**: Update
- **Filter**: Updates to node annotations (address changes)
- **Handler**: Synthetic VTEP reconciliation trigger

### Pods (Local)
- **Type**: `corev1.Pod`
- **Purpose**: Program FDB/neighbor entries for pod connectivity
- **Events**: Add, Update, Delete
- **Filter**: Local pods on EVPN networks (EVPNMACVRFVNI != 0)
- **Handler**: Pod Controller FDB/neighbor programming

### NetworkAttachmentDefinitions
- **Type**: `NetworkAttachmentDefinition` (Multus)
- **Purpose**: Track active EVPN networks for VTEP reconciliation
- **Events**: Add, Update, Delete
- **Filter**: NADs referencing VTEPs
- **Handler**: NAD Reconciler (triggers VTEP reconciliation)

---

## Creates/Manages

Resources created and managed by this controller:

### Linux Network Devices (via NetLink Device Manager)

#### EVPN Bridge (`evbr-*`)
- **Purpose**: Layer 2 bridge for EVPN VXLAN traffic
- **Naming**: `evbr-<vtep-name>`
- **Type**: Linux bridge
- **Ownership**: NDM alias-based ownership (EVPN controller owns)

#### VXLAN Devices (Dual-Stack)
- **IPv4 Device**: `evx4-<vtep-name>`
- **IPv6 Device**: `evx6-<vtep-name>`
- **Purpose**: VXLAN tunnel endpoints with VNI filtering
- **Configuration**: VID-VNI mappings for network segmentation
- **Attached to**: EVPN bridge (`evbr-*`)

#### L3 SVIs (`svl3-*`)
- **Purpose**: IP-VRF routing interfaces for Layer 3 EVPN networks
- **Naming**: `svl3-<network-name>`
- **Type**: VLAN sub-interface on EVPN bridge
- **Function**: IP routing, gateway for pods

#### L2 SVIs (`svl2-*`)
- **Purpose**: MAC-VRF ARP/ND suppression interfaces for Layer 2 EVPN networks
- **Naming**: `svl2-<network-name>`
- **Type**: VLAN sub-interface on EVPN bridge
- **Function**: ARP suppression via static neighbor entries

---

### OVS Resources

#### Internal Ports on br-int (`ovl2-*`)
- **Purpose**: Connect OVN logical switches to EVPN bridge
- **Naming**: `ovl2-<network-name>`
- **Type**: OVS internal port
- **Configuration**: `iface-id` external_id set to MAC-VRF logical switch port name
- **Connection**: Attached to br-int, connects to EVPN bridge via Linux networking

---

### Static FDB Entries
- **Purpose**: Prevent MAC address aging on OVS ports
- **Configuration**: Static FDB entries for pod MACs with VLAN tag (macvrfVID)
- **Target**: OVS ports (`ovl2-*`)
- **Persistence**: PERMANENT entries programmed by Pod Controller

---

### Static Neighbor Entries
- **Purpose**: Enable ARP/ND suppression, maintain FRR Type-2 routes
- **Configuration**: PERMANENT neighbor entries on L2 SVIs
- **Mapping**: Pod IP → Pod MAC
- **Target**: L2 SVI interfaces (`svl2-*`)
- **Benefit**: Eliminates ARP broadcasts, enables FRR to advertise pod reachability

---

### Node Annotations

#### `k8s.ovn.org/node-vteps`
- **Purpose**: Store discovered VTEP IP addresses
- **Format**: JSON string with VTEP name → IPs mapping
- **Field Manager**: `node-vtep-controller` (prevents reconciliation loops)
- **Usage**: Persistent storage of VTEP IPs across controller restarts

---

## Reconciliation Logic

### VTEP Controller Reconciliation

**Trigger**:
- VTEP CR added/updated/deleted
- Node annotation changes (address updates)
- Synthetic reconcile keys (invalidation events)

**Steps**:

1. **VTEP IP Discovery/Validation**
   ```
   - Query node address manager for available IPs
   - Discover VTEP IPs based on VTEP mode (auto-discovery vs manual)
   - Validate existing VTEP annotation against current addresses
   - Update node annotation if IPs changed (field manager: node-vtep-controller)
   ```

2. **EVPN Bridge & VXLAN Creation**
   ```
   - Create EVPN bridge (evbr-<vtep-name>) via NDM
   - Create dual-stack VXLAN devices:
     - IPv4: evx4-<vtep-name>
     - IPv6: evx6-<vtep-name>
   - Configure VNI filter and VID-VNI mappings based on active NADs
   - Attach VXLAN devices to EVPN bridge
   ```

3. **SVI and OVS Port Provisioning**
   ```
   For each active EVPN network:
     - Create L3 SVI (svl3-<network>) for IP-VRF routing
     - Create L2 SVI (svl2-<network>) for MAC-VRF ARP suppression
     - Create OVS internal port (ovl2-<network>) on br-int
     - Set iface-id external_id to MAC-VRF logical switch port name
     - Connect OVS port to EVPN bridge
   ```

4. **Cleanup on Delete**
   ```
   - Remove all OVS ports (ovl2-*)
   - Remove all SVIs (svl3-*, svl2-*)
   - Remove VXLAN devices (evx4-*, evx6-*)
   - Remove EVPN bridge (evbr-*)
   - Clear node VTEP annotation
   ```

---

### NAD Reconciler

**Trigger**:
- NetworkAttachmentDefinition added/removed for EVPN network

**Steps**:

1. **NAD Change Detection**
   ```
   - Detect NADs referencing this VTEP being added/removed
   - Identify affected EVPN networks
   ```

2. **VTEP Reconciliation**
   ```
   - Trigger VTEP controller to reconcile affected VTEP
   - Update VID/VNI mappings for new/removed networks
   - Create/delete SVIs and OVS ports for network changes
   ```

---

### Pod Controller Reconciliation

**Trigger**:
- Local pod added/updated/deleted on EVPN network
- Pod annotation changes (IP/MAC allocation)
- Pod completion or deletion
- KubeVirt live migration status changes

**Steps**:

1. **Pod Filtering**
   ```
   - Check if pod is local (pod.Spec.NodeName == this node)
   - Check if primary network is EVPN-enabled (EVPNMACVRFVNI != 0)
   - Skip if not local or not EVPN
   ```

2. **Annotation Parsing**
   ```
   - Extract pod MAC from annotation (types.OvnPodAnnotationName)
   - Extract pod IPs from annotation (all IPs for pod)
   - Get primary NAD key for network information
   ```

3. **Entry Programming (Add/Update)**
   ```
   - Add static FDB entry on OVS port:
     - MAC: pod MAC address
     - VLAN: macvrfVID (from network config)
     - Type: PERMANENT (no aging)
   
   - Add PERMANENT neighbor entries on L2 SVI:
     For each pod IP:
       - IP: pod IP address
       - MAC: pod MAC address
       - Interface: svl2-<network>
       - State: PERMANENT
   
   - Cache entries by pod UID (detect stale entries on rapid delete/recreate)
   ```

4. **Entry Removal (Delete)**
   ```
   Conditions for removal:
   - Pod deleted or not found (IsNotFound error)
   - Pod completed (util.PodCompleted)
   - KubeVirt live migration target ready (remove source pod entries)
   
   Steps:
   - Delete FDB entry from OVS port
   - Delete neighbor entries from L2 SVI
   - Remove from cache
   ```

5. **Idempotency Check**
   ```
   - If cached entries exist with matching UID:
     - Skip annotation parsing
     - Ensure neighbors are present without re-adding
     - Prevents duplicate work on no-op updates
   ```

6. **Startup Cleanup**
   ```
   On initial sync:
   - Scan all EVPN networks
   - List all neighbor/FDB entries
   - Remove stale entries not associated with active local pods
   - Prevents leftover entries from previous controller crashes
   ```

---

### State Machine

```mermaid
stateDiagram-v2
    [*] --> VTEPPending: VTEP CR Created
    VTEPPending --> DiscoveringIPs: Reconcile Triggered
    DiscoveringIPs --> CreatingDevices: VTEP IPs Discovered
    CreatingDevices --> Active: Bridge/VXLAN/SVIs Created
    Active --> Active: NAD Added (Add SVI)
    Active --> Active: NAD Removed (Delete SVI)
    Active --> Active: Pod Added (Add FDB/Neighbor)
    Active --> Active: Pod Deleted (Remove FDB/Neighbor)
    Active --> CleaningUp: VTEP Deleted
    CleaningUp --> [*]: All Devices Removed
    
    DiscoveringIPs --> Failed: No IPs Available
    CreatingDevices --> Failed: Device Creation Error
    Failed --> DiscoveringIPs: Retry (Exponential Backoff)
```

---

## Error Handling

### FDB Entry Errors
- **EEXIST**: Tolerated (entry already exists, idempotent)
- **ENOENT on delete**: Tolerated (entry already removed)
- **OVS port not found on delete**: Skip FDB cleanup (interface gone, entries implicitly removed)

### Neighbor Entry Errors
- **Add failure**: Return error, trigger retry
- **ENOENT on delete**: Tolerated (already removed)
- **SVI not found on delete**: Clean cache and return (interface gone, neighbors implicitly removed)

### Annotation Errors
- **`IsAnnotationNotSetError`**: No retry, wait for next event (annotation not yet set)
- **Parsing failures**: Return error, trigger retry

### Network Discovery Errors
- **`GetPrimaryNADForNamespace` failure**: Return error, retry
- **NAD is default network**: Skip reconciliation (not EVPN)
- **EVPNMACVRFVNI == 0**: Skip reconciliation (network not EVPN-enabled)

### KubeVirt Live Migration Errors
- **`DiscoverLiveMigrationStatus` failure**: Return error, retry
- **Migration status nil or target not ready**: Return early (no action needed)

### Stale Entry Cleanup
- **Per-network cleanup failures**: Log errors, continue processing remaining networks
- **Individual delete failures**: Tolerate, continue cleanup

### Device Creation Errors
- **Link not found during reconciliation**: Rate-limited retry
- **EEXIST during device creation**: Tolerated (device already exists)
- **VTEPModeManaged rejection**: Non-retriable validation error
- **Hybrid overlay VXLAN port conflict**: Non-retriable validation error

### Cache Synchronization
- **Informer cache sync timeout**: Return error, prevent startup
- **Wait for cache sync**: Timeout enforced (`WaitForInformerCacheSyncWithTimeout`)

---

## Code Flow

### Main Reconciliation Loop

Both the VTEP reconciliation and the pod FDB/neighbor reconciliation are methods of the same `Controller` type in package `evpn` (`evpn_node_controller.go` and `evpn_pod_controller.go`).

```go
// VTEP reconciliation (log statements omitted)
func (c *Controller) reconcile(_ context.Context, key string) (err error) {
    switch key {
    case reconcileVTEPAnnotationChange:
        // node annotation changed, reset the cached annotation to re-read
        c.vtepsAnnotation = nil
        fallthrough
    case reconcileNodeAddressChange:
        return c.reconcileNodeAddressChange(key == reconcileVTEPAnnotationChange)
    }

    start := time.Now()
    deleted := false
    defer func() {
        if deleted {
            // drop the per-VTEP timeseries last: observing the duration here
            // would recreate the series we just removed
            metrics.DeleteEVPNVTEPMetrics(key)
            return
        }
        result := "success"
        if err != nil {
            result = "error"
        }
        metrics.RecordEVPNVTEPReconcile(key, result, time.Since(start))
    }()

    vtep, err := c.watchFactory.VTEPInformer().Lister().Get(key)
    if err != nil {
        if apierrors.IsNotFound(err) {
            if err := c.deleteVTEPDevices(key); err != nil {
                return fmt.Errorf("failed to clean up deleted VTEP %s devices: %w", key, err)
            }
            if err := c.setVTEPAnnotation(key, nil, nil); err != nil {
                return fmt.Errorf("failed to clear VTEP %s annotation: %w", key, err)
            }
            // only once the annotation is cleared too: a failed update is
            // retried and must show as an error, not as a completed deletion
            deleted = true
            return nil
        }
        return err
    }
    if vtep.Spec.Mode == vtepv1.VTEPModeManaged {
        if err := c.deleteVTEPDevices(key); err != nil {
            return fmt.Errorf("failed to clean up unsupported VTEP %s devices: %w", key, err)
        }
        if err := c.setVTEPAnnotation(key, nil, nil); err != nil {
            return fmt.Errorf("failed to clear VTEP %s annotation: %w", key, err)
        }
        // nothing is programmed for an unsupported VTEP and nothing will be
        // until its mode changes, so drop its series as for a deleted one
        deleted = true
        return nil
    }

    if config.HybridOverlay.Enabled && config.HybridOverlay.VXLANPort == config.DefaultVXLANPort {
        return fmt.Errorf("hybrid overlay is enabled with VXLAN port %d which conflicts with EVPN VXLAN; "+
            "configure a different hybrid-overlay-vxlan-port to avoid the conflict", config.DefaultVXLANPort)
    }

    vtepIPv4, vtepIPv6, err := c.discoverUnmanagedVTEPIPs(vtep)
    if err != nil {
        return fmt.Errorf("failed to discover VTEP %s IPs: %w", vtep.Name, err)
    }
    if vtepIPv4 == nil && vtepIPv6 == nil {
        if err := c.deleteVTEPDevices(key); err != nil {
            return fmt.Errorf("failed to clean up VTEP %s devices while its IPs are unavailable: %w", key, err)
        }
        // unlike the branches above the VTEP is still live and will be
        // programmed again once an address appears, so report no usage rather
        // than dropping the series or leaving a stale count behind
        metrics.RecordEVPNVTEPUsage(key, 0, 0)
        return nil
    }

    networks, err := c.ensureDevices(vtep, vtepIPv4, vtepIPv6)
    if err != nil {
        return err
    }

    if err := c.reconcileOVSPorts(vtep.Name, GetEVPNBridgeName(vtep.Name), networks); err != nil {
        var linkNotFound netlink.LinkNotFoundError
        if errors.As(err, &linkNotFound) {
            return nil
        }
        return fmt.Errorf("failed to reconcile VTEP %s OVS ports: %w", vtep.Name, err)
    }

    return nil
}

// Bridge, VXLAN devices and SVIs for one VTEP
func (c *Controller) ensureDevices(vtep *vtepv1.VTEP, vtepIPv4, vtepIPv6 net.IP) ([]evpnNetworkInfo, error) {
    bridgeName := GetEVPNBridgeName(vtep.Name)


    err := c.ndm.EnsureLink(netlinkdevicemanager.DeviceConfig{
        Link: &netlink.Bridge{
            LinkAttrs:       netlink.LinkAttrs{Name: bridgeName},
            VlanFiltering:   ptr.To(true),
            VlanDefaultPVID: ptr.To(uint16(0)),
        },
    })
    if err != nil {
        return nil, fmt.Errorf("failed to apply VTEP %s bridge %s: %w", vtep.Name, bridgeName, err)
    }

    networks, err := c.collectEVPNNetworks(vtep.Name)
    if err != nil {
        return nil, fmt.Errorf("failed to collect VTEP %s EVPN networks: %w", vtep.Name, err)
    }

    mappings := c.getVIDVNIMappings(networks)
    // One VLAN per MAC-VRF and per IP-VRF, bounded at 4094 by the single VXLAN
    // device. Recorded here, before programming, deliberately: this is a
    // distance-to-ceiling gauge, and the case it exists to catch is the one
    // where the mappings are rejected for exceeding the limit. Recording only
    // on success would leave the gauge stuck below the threshold in exactly
    // that case, so an alert on it would never fire. A failed reconcile is
    // visible separately through the reconcile duration metric's result label.
    metrics.RecordEVPNVTEPUsage(vtep.Name, len(networks), len(mappings))
    if vtepIPv4 != nil {
        vxlan4Name := GetEVPNVXLANName(vtep.Name, utilnet.IPv4)
        if err := c.ensureVXLAN(vxlan4Name, bridgeName, vtepIPv4, mappings); err != nil {
            return nil, fmt.Errorf("failed to configure VTEP %s IPv4 VXLAN device: %w", vtep.Name, err)
        }
    } else {
        // Cover losing ipv4 vtep IP
        if err := c.ndm.DeleteLink(GetEVPNVXLANName(vtep.Name, utilnet.IPv4)); err != nil {
            return nil, fmt.Errorf("failed to delete VTEP %s IPv4 VXLAN device: %w", vtep.Name, err)
        }
    }

    if vtepIPv6 != nil {
        vxlan6Name := GetEVPNVXLANName(vtep.Name, utilnet.IPv6)
        if err := c.ensureVXLAN(vxlan6Name, bridgeName, vtepIPv6, mappings); err != nil {
            return nil, fmt.Errorf("failed to configure VTEP %s IPv6 VXLAN device: %w", vtep.Name, err)
        }
    } else {
        // Cover losing ipv6 vtep IP
        if err := c.ndm.DeleteLink(GetEVPNVXLANName(vtep.Name, utilnet.IPv6)); err != nil {
            return nil, fmt.Errorf("failed to delete VTEP %s IPv6 VXLAN device: %w", vtep.Name, err)
        }
    }

    if err := c.reconcileSVIs(bridgeName, networks); err != nil {
        return nil, fmt.Errorf("failed to reconcile VTEP %s SVIs: %w", vtep.Name, err)
    }

    return networks, nil
}
```

Pod reconciliation (`reconcilePod`) is described in [EVPN Pod Controller](evpn-pod-controller.md).

---

## Troubleshooting

### Issue #1: VTEP not creating devices

**Symptoms**:
- VTEP CR exists but no `evbr-*`, `evx4-*`, `evx6-*` devices on node
- Node annotation `k8s.ovn.org/node-vteps` not set

**Diagnosis**:
```bash
# Check VTEP CR
kubectl get vtep -o yaml

# Check node annotations
kubectl get node <node-name> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-vteps}'

# Check ovnkube-node logs
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-node | grep -i vtep
```

**Common Causes**:
1. **No available node IPs**: Node address manager returns no IPs
2. **VTEP mode mismatch**: VTEPModeManaged not supported
3. **Hybrid overlay conflict**: VXLAN port name conflicts with hybrid overlay

**Resolution**:
- Verify node has valid IP addresses assigned
- Check VTEP mode configuration (should not be VTEPModeManaged)
- Ensure hybrid overlay is disabled if using EVPN

---

### Issue #2: Pods not reachable via EVPN

**Symptoms**:
- Pods have IPs but cannot communicate over EVPN network
- BGP routes not advertised for pod IPs

**Diagnosis**:
```bash
# Check FDB entries on OVS port
bridge fdb show dev ovl2-<network>

# Check neighbor entries on L2 SVI
ip neigh show dev svl2-<network>

# Check FRR BGP routes
vtysh -c "show bgp l2vpn evpn"
```

**Common Causes**:
1. **Pod annotation missing**: OVN controller hasn't annotated pod with MAC/IP
2. **FDB/neighbor entries missing**: Pod controller failed to program entries
3. **FRR not running**: BGP daemon not advertising Type-2 routes

**Resolution**:
```bash
# Check pod annotation
kubectl get pod <pod> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# Manually verify FDB programming
bridge fdb show | grep <pod-mac>

# Check FRR status
systemctl status frr
```

---

### Issue #3: Stale FDB/neighbor entries after pod deletion

**Symptoms**:
- Deleted pod MAC/IP still in FDB/neighbor tables
- FRR advertising routes for non-existent pods

**Diagnosis**:
```bash
# List all neighbor entries on L2 SVI
ip neigh show dev svl2-<network>

# List all FDB entries on OVS port
bridge fdb show dev ovl2-<network>

# Check for stale pods
kubectl get pods -A | grep Terminating
```

**Common Causes**:
1. **Pod controller missed delete event**: Informer missed pod deletion
2. **Cleanup failed**: FDB/neighbor delete returned error
3. **Controller restart**: Stale entries from before restart

**Resolution**:
```bash
# Restart ovnkube-node to trigger cleanup
kubectl delete pod -n ovn-kubernetes ovnkube-node-<xxx>

# Manual cleanup (if needed)
ip neigh del <pod-ip> dev svl2-<network>
bridge fdb del <pod-mac> dev ovl2-<network> vlan <vid>
```

---

### Issue #4: KubeVirt live migration leaves duplicate entries

**Symptoms**:
- Live migrated pod has FDB/neighbor entries on both source and target nodes
- BGP routes point to old node

**Diagnosis**:
```bash
# Check pod migration status
kubectl get pod <pod> -o jsonpath='{.metadata.annotations.kubevirt\.io/migration-target-ready-timestamp}'

# Verify FDB entries on source node
bridge fdb show | grep <pod-mac>
```

**Common Causes**:
1. **Source pod entries not removed**: Pod controller missed migration target ready event
2. **Migration status not detected**: KubeVirt annotation missing or not monitored

**Resolution**:
- Ensure KubeVirt live migration annotations are present
- Check pod controller logs for migration detection
- Manually remove stale entries on source node if needed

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
- **VTEP CRD**: Defines VXLAN tunnel endpoint configuration
- **NetworkAttachmentDefinition**: References EVPN networks
- **Pod Annotations**: Provides MAC/IP allocation for FDB/neighbor programming

### Peer Components
- **EVPN Pod Controller** ([evpn-pod-controller.md](evpn-pod-controller.md)): Manages static FDB and neighbor entries
- **Network Manager**: Provides EVPN network configuration (VTEP name, VID, VNI)
- **Default Node Network Controller**: Allocates IPs for pods on EVPN networks

### Downstream Components
- **FRR (Free Range Routing)**: Consumes FDB/neighbor entries to advertise BGP EVPN Type-2 routes
- **OVN Logical Switches**: Connected via OVS internal ports for pod connectivity
- **Linux Kernel**: Provides netlink FDB and neighbor table infrastructure

### Infrastructure
- **NetLink Device Manager (NDM)**: Manages Linux device lifecycle with alias-based ownership
- **OVS Client**: Manages OVS internal port lifecycle via libovsdbclient
- **Node Address Manager**: Provides VTEP IP discovery and change callbacks

---

## Performance Considerations

### Device Creation Overhead
- **VTEP reconciliation**: Creates 2+ bridges, 2+ VXLAN devices, N SVIs (N = number of EVPN networks)
- **Per-network overhead**: 2 SVIs (L2 + L3) + 1 OVS port per EVPN network
- **Mitigation**: Lazy creation only for active networks (NAD reconciler)

### FDB/Neighbor Entry Scale
- **Per-pod overhead**: 1 FDB entry + N neighbor entries (N = number of pod IPs)
- **Scale limit**: ~10,000 pods per node with dual-stack (20,000 neighbor entries)
- **Mitigation**: PERMANENT entries prevent kernel aging overhead

### Reconciliation Rate
- **Pod churn**: High pod churn (frequent add/delete) causes frequent FDB/neighbor updates
- **Mitigation**: Cache-based idempotency prevents duplicate work on no-op updates

### KubeVirt Live Migration
- **Migration impact**: Requires 2x reconciliation (source removal + target addition)
- **Mitigation**: Dedicated watch for migration status changes (efficient filtering)

---

## Security Considerations

### Node Annotation Permissions
- **Field Manager**: `node-vtep-controller` prevents other controllers from modifying VTEP annotation
- **Risk**: Malicious VTEP annotation could redirect VXLAN traffic
- **Mitigation**: RBAC restricts node annotation updates to ovnkube-node service account

### FDB/Neighbor Poisoning
- **Risk**: Incorrect FDB/neighbor entries could redirect pod traffic
- **Mitigation**: Entries sourced from trusted pod annotations written by OVN controller

### VTEP IP Spoofing
- **Risk**: Malicious VTEP IPs could intercept VXLAN traffic
- **Mitigation**: VTEP IPs sourced from node address manager (trusted source)

---

## Future Enhancements

### Planned Features
1. **Prometheus Metrics**: Add VTEP reconciliation latency, FDB/neighbor counts
2. **Multi-VTEP Support**: Support multiple VTEPs per node for redundancy
3. **Dynamic VNI Allocation**: Allocate VNIs dynamically instead of static configuration
4. **BGP Integration**: Direct FRR configuration instead of relying on FDB/neighbor consumption

### Known Limitations
1. **Single VTEP per Node**: Only one VTEP CR per node currently supported
2. **No VTEP Failover**: No automatic failover to backup VTEP on failure
3. **Manual VID/VNI Mapping**: Requires manual configuration in VTEP CR

---

**Document Version**: 1.0  
**Status**: Active (Phase 2R New Controller Documentation)  
**Last Updated**: 2026-06-29

<!-- code-validated: d1130b92a 2026-12-02 -->
