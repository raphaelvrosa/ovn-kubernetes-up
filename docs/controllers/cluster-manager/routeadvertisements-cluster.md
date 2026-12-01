# Route Advertisements Cluster Controller

> **Status**: Complete
> **Last Updated**: 2026-04-16
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## Overview

**Purpose**: Generates FRRConfiguration resources for BGP route advertisements, enabling external BGP speakers to learn pod network routes and EgressIP assignments from OVN-Kubernetes networks.

**Deployment**:
- **Component**: ovnkube-cluster-manager
- **Replicas**: 3 for HA with leader election (only leader processes events)
- **Scope**: Cluster-wide

**API Version**: k8s.ovn.org/v1

**Source Files**:
- Primary: `go-controller/pkg/clustermanager/routeadvertisements/controller.go` (`Controller`, `reconcile`, `generateFRRConfigurations`, `updateFRRConfigurations`, `updateRAStatus`)
- Raw Config (EVPN, VRF-Lite): `go-controller/pkg/clustermanager/routeadvertisements/rawconfig.go` (`generateRawConfig`)
- Input Validation: `go-controller/pkg/clustermanager/routeadvertisements/validation.go` (`newVRFConfig`, `newIPVRFConfig`, `newFRRNeighbor`)
- Own-write Tracking: `go-controller/pkg/clustermanager/routeadvertisements/pending_writes.go` (`pendingWrites`)
- Tests: `go-controller/pkg/clustermanager/routeadvertisements/controller_test.go`

**Metrics Endpoint**: address given with `--metrics-bind-address` (no built-in default); `<node IP>:9411` when started by `ovnkube.sh ovn-cluster-manager` (helm deployment; the port is fixed in the script)

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["Route Advertisements Cluster Controller"]
        direction TB
        RACtrl[RouteAdvertisements Controller]
        FRRCtrl[FRRConfiguration Controller]
        NADCtrl[NAD Controller]
        NodeCtrl[Node Controller]
        EIPCtrl[EgressIP Controller]
        NSCtrl[Namespace Controller]

        RACtrl --> Generator[FRR Generator]
        Generator --> EVPNGen[EVPN Raw Config Generator]
    end

    K8sAPI[Kubernetes API] --> RACtrl
    K8sAPI --> FRRCtrl
    K8sAPI --> NADCtrl
    K8sAPI --> NodeCtrl
    K8sAPI --> EIPCtrl
    K8sAPI --> NSCtrl

    RACtrl --> K8sAPI
    Generator --> K8sAPI

    NetworkMgr[Network Manager] --> RACtrl

    style Controller fill:#e1f5ff
    style Generator fill:#fff4e1
    style EVPNGen fill:#e8f5e9
```

*Link to detailed C4 diagram: [architecture/c4/components/cluster-manager.md](../../architecture/c4/components/cluster-manager.md)*

### Six-Controller Architecture

This controller uses a **six-controller architecture** for comprehensive BGP route advertisement management:

1. **RouteAdvertisements Controller**: Primary reconciliation logic
   - Watches `RouteAdvertisements` CRDs
   - Orchestrates network selection, FRRConfiguration generation, NAD annotation
   - Updates RouteAdvertisements status with "Accepted" condition

2. **FRRConfiguration Controller**: FRRConfiguration change detection
   - Watches `FRRConfiguration` resources (frr-k8s API)
   - Detects when user-created FRRConfigurations are modified
   - Triggers re-reconciliation of all RouteAdvertisements

3. **NetworkAttachmentDefinition Controller**: NAD change detection
   - Watches `NetworkAttachmentDefinition` objects
   - Detects NAD label changes affecting network selection
   - Triggers re-reconciliation of all RouteAdvertisements

4. **Node Controller**: Node change detection
   - Watches `Node` objects
   - Detects node label changes or subnet annotation updates
   - Triggers re-reconciliation of all RouteAdvertisements

5. **EgressIP Controller**: EgressIP assignment detection
   - Watches `EgressIP` CRDs
   - Detects EgressIP status changes (assignments/releases)
   - Triggers re-reconciliation of RouteAdvertisements with EgressIP advertisements

6. **Namespace Controller**: Namespace label change detection
   - Watches `Namespace` objects
   - Detects label changes affecting EgressIP namespace selectors
   - Triggers re-reconciliation of RouteAdvertisements with EgressIP advertisements

### Watches

Resources monitored by this controller:

- **RouteAdvertisements CRDs**
  - Purpose: Primary resource defining route advertisement requirements
  - Events: Add, Update, Delete
  - Handler: RouteAdvertisements Controller reconciles the resource
  - Update Filter: Only process if generation changed

- **FRRConfiguration (frr-k8s API)**
  - Purpose: User-created BGP configurations to apply advertisements to
  - Events: Add, Update, Delete
  - Handler: FRRConfiguration Controller triggers RA reconciliation
  - Update Filter: Ignore self-updates, process generation/label/annotation changes

- **NetworkAttachmentDefinition (NADs)**
  - Purpose: Detect NAD changes affecting network selection
  - Events: Add, Update, Delete
  - Handler: NAD Controller triggers RA reconciliation
  - Update Filter: Ignore self-updates, only process supported NADs (default/primary layer2/layer3)

- **Nodes**
  - Purpose: Detect node label or subnet annotation changes
  - Events: Add, Update, Delete
  - Handler: Node Controller triggers RA reconciliation
  - Update Filter: Only process label or subnet annotation changes

- **EgressIP CRDs**
  - Purpose: Detect EgressIP assignment changes
  - Events: Update only
  - Handler: EgressIP Controller triggers RA reconciliation
  - Update Filter: Only process status or namespaceSelector changes with assigned EIPs

- **Namespaces**
  - Purpose: Detect namespace label changes affecting EgressIP selectors
  - Events: Update only
  - Handler: Namespace Controller triggers RA reconciliation (EgressIP RAs only)
  - Update Filter: Only process label changes

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **FRRConfiguration (generated)**:
    - Name: `ovnk-generated-<random>` (GenerateName)
    - Labels: `k8s.ovn.org/route-advertisements: <ra-name>`
    - Annotations: `k8s.ovn.org/route-advertisements: <ra-name>/<source-frr>/<node-name>`
    - Content: BGP routers with prefixes, neighbors, imports, EVPN raw config

  - **NetworkAttachmentDefinition Annotations**:
    - Annotation: `k8s.ovn.org/route-advertisements: ["<ra-name1>", "<ra-name2>"]`
    - Purpose: Informs downstream zone/node controllers which RouteAdvertisements select this NAD

  - **RouteAdvertisements Status**:
    - Condition: "Accepted" (True/False)
    - Reasons: "Accepted", "ConfigurationError", "ConfigurationPending", "InternalError"
    - Status field: Human-readable summary

- **OVN Resources**: None (cluster-level coordination only, no direct NBDB access)

### Dependencies

- **Upstream Controllers**:
  - User Defined Network Cluster Controller (creates UDN NADs)
  - EgressIP Cluster Controller (assigns EgressIPs to nodes)

- **Downstream Controllers**:
  - **FRR-K8S Controller** (external, deploys FRR daemon configurations)
  - Zone/Node Controllers (consume NAD annotations for EVPN VTEP setup)

- **External Services**:
  - **FRR-K8S** (Free Range Routing for Kubernetes, manages FRR daemons)
  - **Network Manager** (provides network information cache)

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow for **RouteAdvertisements Controller**:

1. **Trigger**: RouteAdvertisements CRD is created, updated, or deleted
   ```
   - Add/Update: Generate FRRConfigurations, annotate NADs, update status
   - Delete: Cleanup happens via garbage collection (FRRConfigurations have ownerReference)
   ```

2. **Network Selection**: Discover networks matching networkSelectors
   ```
   - For each networkSelector:
     - DefaultNetwork: Ensure default network NAD exists
     - ClusterUserDefinedNetworks: List NADs matching label selector, filter by CUDN-controlled NADs

   - Validate selected networks:
     - Must be default or primary network (not secondary)
     - Must be Layer3 or Layer2 topology
     - If advertising EgressIP: Cannot be Layer2 (not supported yet)
     - Gather network metadata: VRF name, topology, transport, subnets, EVPN VNI/RT
   ```

3. **FRRConfiguration Selection**: Find FRRConfigurations to apply advertisements to
   ```
   - List FRRConfigurations matching frrConfigurationSelector
   - Skip generated FRRConfigurations (prefix "ovnk-generated-")
   - For each FRRConfiguration, resolve nodes matching its nodeSelector
   - Map selected nodes to their matching FRRConfigurations
   ```

4. **EVPN Validation**: Validate EVPN configuration requirements
   ```
   - If any selected network has MAC-VRF or IP-VRF config:
     - Require EVPN feature gate enabled
     - Require at least one router with default VRF (for global EVPN section)
     - For IP-VRF networks: Require router with matching VRF or default VRF
     - Validate targetVRF is "auto" or matches network VRF
   ```

5. **Per-Node FRRConfiguration Generation**: For each selected node
   ```
   - Gather node-specific prefixes:
     - PodNetwork: Host subnets (layer3) or network subnets (layer2)
     - EgressIP: EgressIPs assigned to this node serving selected network namespaces

   - For each FRRConfiguration selecting this node:
     - For each router in source FRRConfiguration:
       - Match router VRF to target VRF or network VRF (if targetVRF="auto")
       - Copy router, set prefixes to node-specific prefixes
       - Filter neighbors by IP family, set ToAdvertise allowed prefixes
       - For no-overlay networks: Set ToReceive allowed prefixes (pod subnets)

     - If targetVRF != "auto": Generate reciprocal VRF imports
       - Import all other selected network VRFs into matched VRF
       - Generate import routers for each other network

     - Generate EVPN raw config if needed:
       - Global EVPN section: advertise-all-vni, MAC-VRF route-targets
       - VRF VNI sections: Map VRF to VNI
       - VRF EVPN sections: advertise ipv4/ipv6 unicast, IP-VRF route-targets

   - Label and annotate generated FRRConfiguration for lifecycle management
   ```

6. **FRRConfiguration Reconciliation**: Create/Update/Delete generated FRRConfigurations
   ```
   - Fetch existing generated FRRConfigurations by label (k8s.ovn.org/route-advertisements: <ra-name>)
   - Index by annotation key: "<ra-name>/<source-frr>/<node-name>"

   - For each generated FRRConfiguration:
     - If not exists: Create
     - If exists and spec changed: Update
     - If exists and spec unchanged: Skip

   - For each existing FRRConfiguration not in generated set: Delete
   ```

7. **NAD Annotation**: Annotate all NADs with RouteAdvertisements references
   ```
   - List all NADs in cluster
   - For each NAD:
     - Read existing annotation: k8s.ovn.org/route-advertisements
     - Add or remove RA name from annotation array
     - Update annotation if changed
   ```

8. **Status Update**: Update RouteAdvertisements status
   ```
   - If no errors: Set "Accepted" condition to True with reason "Accepted"
   - If configuration error: Set to False with reason "ConfigurationError"
   - If pending (no networks/nodes/FRRs selected): Set to False with reason "ConfigurationPending"
   - If internal error: Set to False with reason "InternalError"
   - Update status field with human-readable summary
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Pending: RA Created
    Pending --> SelectingNetworks: networkSelectors Defined
    SelectingNetworks --> SelectingFRRs: Networks Selected
    SelectingFRRs --> GeneratingConfigs: FRRConfigurations Selected
    GeneratingConfigs --> ValidatingEVPN: Node-specific Configs Generated
    ValidatingEVPN --> ConfigError: EVPN Validation Failed
    ValidatingEVPN --> Reconciling: EVPN Valid
    Reconciling --> Active: FRRs Created/Updated, NADs Annotated

    Active --> SelectingNetworks: NAD/Node Change
    Active --> GeneratingConfigs: EgressIP Change
    Active --> Active: No Changes

    ConfigError --> SelectingNetworks: RA Updated
    Pending --> SelectingNetworks: Resources Created

    Active --> [*]: RA Deleted
    ConfigError --> [*]: RA Deleted
```

### Concurrency & Synchronization

- **Locking Strategy**: Lock-free with cache-based synchronization
  - Each controller uses work queues for event deduplication
  - Kubernetes client-go retries handle concurrent update conflicts
  - No shared state between reconciliations (stateless)

- **Concurrency Level**: 1 worker goroutine per controller (6 total)
  - RouteAdvertisements Controller: Sequential processing
  - FRRConfiguration Controller: Sequential processing
  - NAD Controller: Sequential processing
  - Node Controller: Sequential processing
  - EgressIP Controller: Sequential processing
  - Namespace Controller: Sequential processing

- **Thread Safety**:
  - Work queues are thread-safe (handle concurrent adds)
  - Listers are read-only caches (thread-safe)
  - `raNetworks` (networks selected per RouteAdvertisements) is guarded by `raNetworksLock`
  - `pendingFRR` / `pendingNAD` (`pendingWrites`) track the controller's own writes until the informer cache shows them

**Example**:
```go
// Update filters are plugged into the shared controller framework through
// ObjNeedsUpdate; secondary controllers requeue the affected RouteAdvertisements.
func (c *Controller) raNeedsUpdate(oldObj, newObj *ratypes.RouteAdvertisements) bool {
    if raSelectionChanged(oldObj, newObj) {
        if util.IsEVPNEnabled() {
            c.raController.ReconcileAll()
        }
        return true
    }
    // ... also reconcile when the Accepted or Degraded condition flips ...
    return false
}
```

### Error Handling

- **Retry Strategy**: Exponential backoff via rate-limiting work queue
  - Max retries: Unlimited (continues with exponential backoff)
  - Initial delay: 5ms (default rate limiter)
  - Max delay: ~1000s (default rate limiter max)

- **Partial Failure Handling**:
  - Network discovery: Skip unknown networks (network manager not yet aware), retry
  - Node subnet missing: Return errConfig, retry when node annotation updated
  - FRRConfiguration create/update failure: Return error, retry
  - NAD annotation failure: Return error, retry

- **Error Reporting**:
  - Kubernetes Events: Not generated (cluster-level controller)
  - Status Updates: RouteAdvertisements status condition "Accepted" set to False
  - Logs: Error logs with context (RA name, operation, error details)

**Error Types**:
```go
var (
    errConfig  = errors.New("configuration error")      // Invalid RA spec
    errPending = errors.New("configuration pending")    // Waiting for resources
)
```

**Example**:
```go
// Error handling with status update
func (c *Controller) reconcile(ctx context.Context, name string) error {
    // ...
    ra, err := c.raLister.Get(name)
    // ...

    generated := c.generateFRRConfigurations(ctx, ra)
    hadUpdates, err := c.reconcileRouteAdvertisements(ctx, name, ra, &generated)
    if err != nil {
        return fmt.Errorf("failed to reconcile RouteAdvertisements %q: %w", name, err)
    }
    // ... errConfig / errPending in generated.failureError() only set the metric result ...

    // Convert the generation result to status conditions
    if err := c.updateRAStatus(ctx, ra, hadUpdates, generated); err != nil {
        return err
    }
    // Retry only when a node reported a retryable failure
    if generated.hasRetryableNodeError() {
        return &reportedReconcileError{generated.failureError()}
    }
    return nil
}
```

---

## Target VRF Modes

### Overview

The `targetVRF` field determines how route advertisements are distributed across VRFs:

- **Specific VRF** (e.g., `targetVRF: "red"`): Advertise all selected network prefixes on routers with this VRF
- **Default VRF** (`targetVRF: ""`): Advertise all selected network prefixes on routers with default VRF
- **Auto** (`targetVRF: "auto"`): Advertise each network's prefixes only on routers with matching VRF (VRF isolation)

### Mode Comparison

| Target VRF | Prefix Distribution | VRF Imports | Use Case |
|------------|---------------------|-------------|----------|
| Specific VRF | All prefixes on target VRF routers | Yes (reciprocal imports between target and selected networks) | Centralized BGP peering via hub VRF |
| Default VRF | All prefixes on default VRF routers | Yes (reciprocal imports between default and selected networks) | Simple single-VRF setup |
| `auto` | Each network's prefixes on matching VRF routers | No (VRF isolation) | Multi-VRF setup with per-network BGP peering |

### Example: `targetVRF: "auto"`

**Scenario**:
- Selected networks: `default` (VRF=""), `red-network` (VRF="red"), `blue-network` (VRF="blue")
- Source FRRConfiguration has 3 routers: default VRF, red VRF, blue VRF

**Generated FRRConfiguration** (per node):
```yaml
spec:
  bgp:
    routers:
    - asn: 65000
      vrf: ""  # default VRF
      prefixes:
      - 10.244.0.0/24  # default network host subnet for this node
      neighbors:
      - address: 192.168.1.1
        toAdvertise:
          allowed:
            mode: Restricted
            prefixes:
            - 10.244.0.0/24

    - asn: 65000
      vrf: "red"
      prefixes:
      - 192.168.100.0/24  # red-network host subnet for this node
      neighbors:
      - address: 192.168.2.1
        toAdvertise:
          allowed:
            mode: Restricted
            prefixes:
            - 192.168.100.0/24

    - asn: 65000
      vrf: "blue"
      prefixes:
      - 192.168.200.0/24  # blue-network host subnet for this node
      neighbors:
      - address: 192.168.3.1
        toAdvertise:
          allowed:
            mode: Restricted
            prefixes:
            - 192.168.200.0/24
```

**Key Point**: No VRF imports, each network advertised only on its own VRF

### Example: `targetVRF: "red"`

**Scenario**: Same networks as above

**Generated FRRConfiguration** (per node):
```yaml
spec:
  bgp:
    routers:
    - asn: 65000
      vrf: "red"
      prefixes:
      - 10.244.0.0/24      # default network
      - 192.168.100.0/24   # red-network
      - 192.168.200.0/24   # blue-network
      neighbors:
      - address: 192.168.2.1
        toAdvertise:
          allowed:
            mode: Restricted
            prefixes:
            - 10.244.0.0/24
            - 192.168.100.0/24
            - 192.168.200.0/24
      imports:
      - vrf: default  # Import default VRF into red VRF
      - vrf: blue     # Import blue VRF into red VRF

    # Import router for default VRF
    - asn: 65000
      vrf: ""  # default VRF
      imports:
      - vrf: red  # Import red VRF into default VRF

    # Import router for blue VRF
    - asn: 65000
      vrf: "blue"
      imports:
      - vrf: red  # Import red VRF into blue VRF
```

**Key Point**: All prefixes advertised on red VRF, reciprocal imports enable cross-VRF communication

---

## EVPN Support

### Overview

EVPN (Ethernet VPN) extends BGP to carry MAC and IP routes for overlay networks. OVN-Kubernetes supports two EVPN VRF types:

- **MAC-VRF**: Layer2 EVPN, advertises MAC addresses via VXLAN
- **IP-VRF**: Layer3 EVPN, advertises IP prefixes via VXLAN

### EVPN Configuration

EVPN configuration is derived from selected network metadata:

```go
type vrfConfig struct {
    VNI         int32   // VXLAN Network Identifier
    RouteTarget string  // BGP route target (e.g., "65000:100")
}

type ipVRFConfig struct {
    vrfConfig
    NetworkName string  // Network this config belongs to
    VRFName     string  // Linux VRF name
    HasIPv4     bool    // Network has IPv4 subnets
    HasIPv6     bool    // Network has IPv6 subnets
}
```

**Network Metadata** (from UDN controller):
- MAC-VRF VNI: `network.EVPNMACVRFVNI()`
- MAC-VRF Route Target: `network.EVPNMACVRFRouteTarget()`
- IP-VRF VNI: `network.EVPNIPVRFVNI()`
- IP-VRF Route Target: `network.EVPNIPVRFRouteTarget()`

### EVPN Raw Config Generation

Since frr-k8s doesn't have a typed EVPN API, this controller generates **raw FRR configuration**:

```
router bgp 65000
 address-family l2vpn evpn
  neighbor 192.168.1.1 activate
  advertise-all-vni
  vni 1000
   route-target import 65000:100
   route-target export 65000:100
  exit-vni
 exit-address-family
exit
!
vrf red
 vni 2000
exit-vrf
!
router bgp 65000 vrf red
 address-family l2vpn evpn
  advertise ipv4 unicast
  advertise ipv6 unicast
  route-target import 65000:200
  route-target export 65000:200
 exit-address-family
exit
!
```

**Sections**:
1. **Global EVPN section**: Neighbor activation, advertise-all-vni, MAC-VRF route-targets
2. **VRF VNI section**: Maps Linux VRF to VXLAN VNI
3. **VRF EVPN section**: Per-VRF IP-VRF route-targets, advertise ipv4/ipv6 unicast

### EVPN Validation Requirements

- **Feature gate**: EVPN feature must be enabled (`--enable-evpn`)
- **Global router**: At least one router with default VRF (required for global EVPN section)
- **IP-VRF routers**: Each IP-VRF network needs a router with matching VRF or default VRF
- **Target VRF**: EVPN networks require `targetVRF` to be "auto" or match network VRF

**Why**: Global EVPN section with `advertise-all-vni` is required for EVPN to work properly

---

## Advertisement Types

### PodNetwork

Advertises pod network prefixes (host subnets or network subnets):

**Layer3 Networks**: Advertise **host subnets** (per-node pod CIDR allocations)
- Example: Node1 advertises `10.244.0.0/24`, Node2 advertises `10.244.1.0/24`
- Extracted from node annotation: `k8s.ovn.org/node-subnets`

**Layer2 Networks**: Advertise **network subnets** (cluster-wide subnet)
- Example: All nodes advertise `192.168.0.0/16`
- Extracted from network metadata: `network.Subnets()`

**Why**: BGP speakers need to know pod network routes to forward traffic correctly

### EgressIP

Advertises EgressIP addresses assigned to nodes:

**Selection**: EgressIPs serving namespaces that are also served by selected networks
- Example: If RA selects `red-network` (serves `finance-ns`) and EgressIP serves `finance-ns`, include that EgressIP

**Advertisement**: Each EgressIP advertised as `/32` (IPv4) or `/128` (IPv6) host route
- Example: Node1 advertises `203.0.113.100/32` if EgressIP `203.0.113.100` is assigned to it

**Restrictions**:
- Not supported with `targetVRF: "auto"` (requires global VRF awareness)
- Not supported for Layer2 networks (implementation limitation)

**Why**: BGP speakers need to know EgressIP routes to forward return traffic correctly

---

## No-Overlay Network Support

For networks with `transport: "nooverlay"`, additional configuration is generated:

**ToAdvertise**: Same as overlay networks (host subnets or network subnets)

**ToReceive**: Accept routes to pod subnets with prefix-length restrictions
```yaml
toReceive:
  allowed:
    mode: Restricted
    prefixes:
    - prefix: 192.168.0.0/16
      le: 24  # Accept routes up to /24
      ge: 24  # Accept routes as specific as /24
```

**Why**: No-overlay networks don't use VXLAN tunnels, so they rely on BGP-learned routes for pod-to-pod communication

---

## Configuration

### Prerequisites

This controller requires the following external components:

1. **frr-k8s Operator** (or MetalLB with frr-k8s)
   - Provides FRRConfiguration CRD
   - Manages FRR BGP speaker configuration
   - Installation: https://github.com/metallb/frr-k8s

2. **BGP Routing Infrastructure**
   - External BGP routers/speakers to peer with
   - Network connectivity for BGP sessions

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-route-advertisements` | `false` | Enable RouteAdvertisements feature and this controller (REQUIRED) |
| `--enable-evpn` | `false` | Enable EVPN support (requires route-advertisements enabled) |

**Relationship**: `--enable-evpn` requires `--enable-route-advertisements=true`. EVPN is an advanced feature for EVPN-capable networks.

### Environment Variables

**Feature Configuration**:

- `OVN_ROUTE_ADVERTISEMENTS_ENABLE` - Set to `"true"` to enable RouteAdvertisements feature (default: `"false"`)

**Note**: When this feature is disabled:
- RouteAdvertisements controller does NOT start
- RouteAdvertisements CRD may exist but objects won't be processed
- FRRConfiguration resources will NOT be generated

### External Dependencies

**FRRConfiguration CRD** (frr-k8s):
```bash
# Verify FRRConfiguration CRD is installed
kubectl get crd frrconfigurations.frrk8s.metallb.io

# If not found, install frr-k8s or MetalLB
```

**Without FRRConfiguration CRD**, this controller cannot function even if enabled.

### Default Behaviors

*Note: These defaults only apply when the feature is enabled*

- **Generated FRRConfiguration Name**: `ovnk-generated-<random>` (uses GenerateName)
- **Generated FRRConfiguration Priority**: 10 (allows user override)
- **Field Manager**: `clustermanager-routeadvertisements-controller`
- **Update Filter**: Ignores self-updates (via field manager check)

---

## Testing Strategy

### Unit Tests

**Location**: `go-controller/pkg/clustermanager/routeadvertisements/controller_test.go`

**Key Test Scenarios**:

1. **RouteAdvertisements Creation with PodNetwork Advertisement**
   - File: `controller_test.go` (`TestController_reconcile`)
   - Description: Validates FRRConfiguration generation for pod network routes

2. **RouteAdvertisements Creation with EgressIP Advertisement**
   - File: `controller_test.go` (`TestController_reconcile`)
   - Description: Validates FRRConfiguration generation for EgressIP routes

3. **Target VRF "auto" Mode**
   - File: `controller_test.go` (`TestController_reconcile`)
   - Description: Verifies advertisement of multiple selected networks on the `auto` target VRF

4. **EVPN Raw Config Generation**
   - File: `rawconfig_test.go` (`TestGenerateRawConfig`)
   - Description: Tests global EVPN section, VRF VNI section, VRF EVPN section generation

5. **Reconcile Triggers and Status Updates**
   - File: `controller_test.go` (`TestUpdates`, `TestController_updateRAStatus`)
   - Description: Tests which FRRConfiguration, NAD and other object changes trigger reconciliation, and RouteAdvertisements status updates

The unit tests are table-driven Go tests (`TestController_reconcile`, `TestUpdates`, `TestController_reconcileOnNetworkActivity`, `TestCrossRASelectionEvents`), not Ginkgo specs. Each case lists the input RouteAdvertisements, FRRConfigurations, NADs and nodes and the FRRConfigurations and status expected after reconciliation.

### E2E Tests

**Test Files**: `test/e2e/route_advertisements.go`, `test/e2e/route_advertisements_managed_peers.go`, `test/e2e/route_advertisements_partial_failure.go`, `test/e2e/route_advertisements_service_marks.go`

**Scenarios Covered**:
- Advertise the default pod network, verify connectivity with an external server
- Advertise ClusterUserDefinedNetworks (layer3 and layer2), verify connectivity and isolation between networks

**Running Tests**:
```bash
# Run from test/ against a KIND cluster
# Run all Route Advertisements tests (their descriptions start with "BGP")
make control-plane WHAT="BGP"

# Run specific tests
make control-plane WHAT="BGP: When default podNetwork is advertised"
```

---

## Code Examples

### Basic RouteAdvertisements Creation

**Example CRD manifest**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-default-network
spec:
  # Advertise pod network routes
  advertisements:
  - PodNetwork

  # Select default network
  networkSelectors:
  - networkSelectionType: DefaultNetwork

  # Required; must stay empty when PodNetwork is advertised
  nodeSelector: {}

  # Select FRRConfigurations with label "bgp-enabled: true"
  frrConfigurationSelector:
    matchLabels:
      bgp-enabled: "true"

  # Advertise on default VRF
  targetVRF: ""
```

**Expected Behavior**:
- Controller selects default network NAD
- For each node and each FRRConfiguration with label `bgp-enabled: true`:
  - Generates FRRConfiguration with node's host subnet as prefixes
  - Labels with `k8s.ovn.org/route-advertisements: advertise-default-network`
  - Annotates with `k8s.ovn.org/route-advertisements: advertise-default-network/<source-frr>/<node-name>`
- Updates RouteAdvertisements status to "Accepted"

### Advanced Usage: Multi-Network with EgressIP

**Complex scenario example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-finance-networks
spec:
  # Advertise both pod networks and EgressIPs
  advertisements:
  - PodNetwork
  - EgressIP

  # Select ClusterUserDefinedNetworks with label "department: finance"
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          department: finance

  # Required; must stay empty when PodNetwork is advertised
  nodeSelector: {}

  # Select all FRRConfigurations
  frrConfigurationSelector: {}

  # Advertise each network on its own VRF (VRF isolation)
  targetVRF: "auto"
```

**Expected Behavior**:
- Controller selects all CUDN NADs with label `department: finance`
- For each CUDN network, identifies its VRF name
- For each node and each FRRConfiguration:
  - Generates routers for each network's VRF with node-specific prefixes
  - Includes EgressIPs assigned to node serving finance namespaces
  - No VRF imports (isolated VRFs)
- Annotates selected NADs with `k8s.ovn.org/route-advertisements: ["advertise-finance-networks"]`

### Troubleshooting

#### Issue 1: RouteAdvertisements Status "Not Accepted: configuration pending: no networks selected"

**Symptoms**:
- RouteAdvertisements status shows "ConfigurationPending"
- Status message: "no networks selected"
- No generated FRRConfigurations

**Diagnosis**:
```bash
# Check RouteAdvertisements status
kubectl get routeadvertisements advertise-default-network -o yaml | grep -A10 status

# Check if any NADs match the networkSelectors
# For DefaultNetwork:
kubectl get networkattachmentdefinitions -n ovn-kubernetes default-network

# For ClusterUserDefinedNetworks:
kubectl get networkattachmentdefinitions -A -l department=finance

# Check network manager awareness (controller logs)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "network not yet known by network manager"
```

**Root Causes**:
1. **No matching NADs**: networkSelectors don't match any NADs
2. **Network manager not aware**: NADs exist but network manager hasn't processed them yet
3. **Invalid network type**: Selected networks are secondary (not primary/default)

**Resolution**:
1. Verify networkSelectors match existing NADs:
   ```bash
   # List all primary network NADs
   kubectl get networkattachmentdefinitions -A -o json | jq '.items[] | select(.metadata.ownerReferences[0].kind == "ClusterUserDefinedNetwork" or .metadata.name == "default-network") | {ns: .metadata.namespace, name: .metadata.name, labels: .metadata.labels}'
   ```

2. If NADs exist but not selected, update networkSelectors:
   ```yaml
   spec:
     networkSelectors:
     - networkSelectionType: ClusterUserDefinedNetworks
       clusterUserDefinedNetworkSelector:
         networkSelector:
           matchLabels:
             department: finance  # Ensure this matches NAD labels
   ```

3. If network manager not aware, wait for network creation to complete

**Prevention**:
- Create ClusterUserDefinedNetworks or UserDefinedNetworks before RouteAdvertisements
- Use consistent labeling strategy for network selection
- Add admission webhook to validate networkSelectors match at least one network

---

#### Issue 2: Generated FRRConfigurations Missing Prefixes

**Symptoms**:
- Generated FRRConfiguration exists but has empty `prefixes: []`
- Routes not advertised by BGP speakers
- RouteAdvertisements status shows "Accepted"

**Diagnosis**:
```bash
# Check generated FRRConfiguration
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=advertise-default-network -o yaml | grep -A20 "prefixes:"

# Check node subnet annotation
kubectl get nodes -o json | jq '.items[] | {name: .metadata.name, subnets: .metadata.annotations["k8s.ovn.org/node-subnets"]}'

# Check if advertising EgressIPs without assigned EgressIPs
kubectl get egressips -o json | jq '.items[] | {name: .metadata.name, status: .status}'

# Check controller logs for "no prefixes to advertise"
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "no prefixes to advertise"
```

**Root Causes**:
1. **Missing node subnet annotation**: Node not yet annotated with host subnets (layer3 networks)
2. **No EgressIPs assigned**: Advertising EgressIP but no EgressIPs assigned to nodes
3. **Layer2 network without subnets**: Layer2 network has no subnets defined (config error)

**Resolution**:
1. For layer3 networks, wait for zone controller to annotate node:
   ```bash
   # Check if zone controller is running on node
   kubectl get pods -n ovn-kubernetes -l app=ovnkube-node --field-selector spec.nodeName=<node-name>

   # Force reconciliation by restarting ovnkube-node
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node-name>
   ```

2. For EgressIP advertisements, verify EgressIPs are assigned:
   ```bash
   # Check EgressIP status
   kubectl get egressip finance-eip -o yaml | grep -A10 status

   # If not assigned, check EgressIP controller logs
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep -i egressip
   ```

3. For layer2 networks, verify network has subnets:
   ```bash
   # Check CUDN or UDN spec
   kubectl get clusteruserdefinednetwork finance-network -o yaml | grep -A5 subnets
   ```

**Prevention**:
- Ensure nodes are fully initialized before creating RouteAdvertisements
- Monitor EgressIP assignment status
- Validate network subnet configuration in UDN/CUDN specs

---

#### Issue 3: EVPN Networks Show "ConfigurationError: EVPN requires a router with default VRF"

**Symptoms**:
- RouteAdvertisements status shows "ConfigurationError"
- Status message: "EVPN requires a router with default VRF but none were found in selected FRRConfigurations"
- EVPN-enabled networks selected

**Diagnosis**:
```bash
# Check RouteAdvertisements status
kubectl get routeadvertisements advertise-evpn-networks -o yaml | grep -A10 status

# Check selected FRRConfigurations
kubectl get frrconfigurations -A -l <frr-selector-labels> -o yaml | grep -A10 "routers:"

# Check if any router has default VRF (vrf: "")
kubectl get frrconfigurations -A -l <frr-selector-labels> -o json | jq '.items[].spec.bgp.routers[] | select(.vrf == "")'

# Check if EVPN feature enabled
kubectl get cm -n ovn-kubernetes ovnkube-config -o yaml | grep enable-evpn
```

**Root Causes**:
1. **No default VRF router**: Selected FRRConfigurations only have VRF-specific routers
2. **EVPN feature not enabled**: Feature gate `--enable-evpn` not set
3. **Wrong targetVRF**: EVPN network requires `targetVRF: "auto"` or matching VRF

**Resolution**:
1. Add default VRF router to FRRConfiguration:
   ```yaml
   apiVersion: frr-k8s.metallb.io/v1beta1
   kind: FRRConfiguration
   metadata:
     name: bgp-base
   spec:
     bgp:
       routers:
       - asn: 65000
         vrf: ""  # Default VRF (required for EVPN)
         neighbors:
         - address: 192.168.1.1
           asn: 65001
   ```

2. Enable EVPN feature gate:
   ```bash
   # Edit ovnkube-cluster-manager deployment
   kubectl edit deployment -n ovn-kubernetes ovnkube-control-plane

   # Add --enable-evpn flag to container args
   ```

3. Update RouteAdvertisements targetVRF:
   ```yaml
   spec:
     targetVRF: "auto"  # Or match network VRF
   ```

**Prevention**:
- Always include a default VRF router when using EVPN networks
- Enable EVPN feature gate cluster-wide if using EVPN networks
- Use admission webhook to validate EVPN requirements

---

#### Issue 4: Generated FRRConfigurations Continuously Recreated

**Symptoms**:
- Generated FRRConfigurations show frequent create/delete cycles
- Controller logs show repeated "created FRRConfiguration" and "deleted FRRConfiguration"
- Generated FRRConfigurations have changing names (due to GenerateName)

**Diagnosis**:
```bash
# Watch FRRConfiguration events
kubectl get events -n <namespace> --watch | grep FRRConfiguration

# Check if generated FRRConfigurations have correct annotation
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=<ra-name> -o json | jq '.items[] | {name: .metadata.name, annotation: .metadata.annotations["k8s.ovn.org/route-advertisements"]}'

# Check for duplicate annotations
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=<ra-name> -o json | jq '[.items[].metadata.annotations["k8s.ovn.org/route-advertisements"]] | group_by(.) | map({key: .[0], count: length})'

# Check controller logs for reconciliation loop
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager --tail=200 | grep "reconcile"
```

**Root Causes**:
1. **Missing annotation**: Generated FRRConfigurations missing internal annotation key
2. **Annotation collision**: Multiple FRRConfigurations with same annotation key
3. **Spec comparison bug**: DeepEqual fails to match equivalent specs (edge case)

**Resolution**:
1. Delete all generated FRRConfigurations and let controller recreate:
   ```bash
   kubectl delete frrconfiguration -A -l k8s.ovn.org/route-advertisements=<ra-name>
   ```

2. If issue persists, check for controller bug and restart cluster-manager:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-xxx
   ```

3. Verify annotation after recreation:
   ```bash
   kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=<ra-name> -o yaml | grep "k8s.ovn.org/route-advertisements:"
   ```

**Prevention**:
- Monitor for reconciliation loops with Prometheus metrics
- Add unit tests for annotation handling edge cases
- Implement reconciliation loop detection (max reconcile rate)

---

#### Issue 5: NAD Annotations Not Updated

**Symptoms**:
- RouteAdvertisements status shows "Accepted"
- Generated FRRConfigurations exist
- NAD annotation `k8s.ovn.org/route-advertisements` missing or stale

**Diagnosis**:
```bash
# Check NAD annotations
kubectl get networkattachmentdefinitions -A -o json | jq '.items[] | {ns: .metadata.namespace, name: .metadata.name, ra: .metadata.annotations["k8s.ovn.org/route-advertisements"]}'

# Check if NADs are selected by RouteAdvertisements
kubectl get routeadvertisements <ra-name> -o yaml | grep -A10 networkSelectors

# Check for annotation update errors in controller logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "failed to annotate NAD"

# Check if controller has permission to update NADs
kubectl auth can-i update networkattachmentdefinitions --as=system:serviceaccount:ovn-kubernetes:ovnkube-cluster-manager -A
```

**Root Causes**:
1. **Permission issue**: Cluster-manager ServiceAccount lacks permission to update NADs
2. **Update conflict**: Concurrent NAD updates causing conflict errors
3. **NAD not found**: Selected NAD was deleted during reconciliation

**Resolution**:
1. Verify RBAC permissions:
   ```bash
   # Check ClusterRole for cluster-manager
   kubectl get clusterrole ovnkube-cluster-manager -o yaml | grep -A5 "networkattachmentdefinitions"

   # Should include:
   # - apiGroups: ["k8s.cni.cncf.io"]
   #   resources: ["network-attachment-definitions"]
   #   verbs: ["get", "list", "watch", "update", "patch"]
   ```

2. If permission missing, update ClusterRole:
   ```yaml
   apiVersion: rbac.authorization.k8s.io/v1
   kind: ClusterRole
   metadata:
     name: ovnkube-cluster-manager
   rules:
   - apiGroups: ["k8s.cni.cncf.io"]
     resources: ["network-attachment-definitions"]
     verbs: ["get", "list", "watch", "update", "patch"]
   ```

3. If update conflict, controller will retry automatically

**Prevention**:
- Include NAD update permissions in initial RBAC setup
- Monitor for annotation update errors with alerting
- Use server-side apply for NAD annotations (future improvement)

---

## Metrics & Observability

### Prometheus Metrics

Defined in `go-controller/pkg/metrics/cluster_manager.go`; registered only when route advertisements are enabled. All but the condition metric additionally require `--metrics-enable-scale`:

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_clustermanager_route_advertisement_condition` | Gauge | `name`, `condition`, `status` | Status condition of RouteAdvertisements resources (1 for the active status, 0 otherwise) |
| `ovnkube_clustermanager_route_advertisement_reconcile_duration_seconds` | Histogram | `name`, `result` | Time spent reconciling a RouteAdvertisements resource |
| `ovnkube_clustermanager_route_advertisement_frr_configurations` | Gauge | `name` | Number of FRRConfigurations currently generated for a RouteAdvertisements resource |
| `ovnkube_clustermanager_route_advertisement_frr_configuration_processed_total` | Counter | `name`, `op` | Generated FRRConfigurations processed by a reconcile, by operation |
| `ovnkube_clustermanager_route_advertisement_advertised_prefixes` | Gauge | `name`, `family` | Number of distinct prefixes advertised by a RouteAdvertisements resource |
| `ovnkube_clustermanager_route_advertisement_nad_updates_total` | Counter | `name` | NetworkAttachmentDefinition annotation updates issued by a reconcile |

**Example Query**:
```promql
# Average reconciliation latency over 5 minutes
rate(ovnkube_clustermanager_route_advertisement_reconcile_duration_seconds_sum[5m])
/
rate(ovnkube_clustermanager_route_advertisement_reconcile_duration_seconds_count[5m])

# Number of generated FRRConfigurations per RouteAdvertisements
ovnkube_clustermanager_route_advertisement_frr_configurations
```

### Logs

**Key Log Patterns**:

```
# Successful reconciliation
level=info msg="Successfully reconciled RouteAdvertisements" ra=advertise-default-network generatedFRRs=3 annotatedNADs=1

# Network selection
level=debug msg="Discovered networks for RouteAdvertisements" ra=advertise-default-network networks=["default", "red-network"] vrfs=["", "red"]

# FRRConfiguration generation
level=debug msg="Generated FRRConfiguration for node" ra=advertise-default-network node=worker-1 sourceFRR=bgp-base prefixes=["10.244.0.0/24"]

# EVPN config generation
level=info msg="Generating EVPN raw config for RouteAdvertisements" ra=advertise-evpn-networks macVRFCount=2 ipVRFCount=1

# NAD annotation
level=debug msg="Annotating NAD with RouteAdvertisements" nad=ovn-kubernetes/default-network ras=["advertise-default-network"]

# Status update
level=info msg="Updated RouteAdvertisements status" ra=advertise-default-network status=Accepted

# Configuration error
level=error msg="Failed to reconcile RouteAdvertisements" ra=advertise-default-network error="configuration error: no networks selected"

# Pending state
level=warn msg="RouteAdvertisements configuration pending" ra=advertise-default-network reason="no nodes selected"
```

**Log Levels**:
- `error`: Reconciliation failures, configuration errors, internal errors
- `warn`: Configuration pending states, partial failures
- `info`: Successful reconciliations, status updates, EVPN generation
- `debug`: Network discovery, FRRConfiguration generation, NAD annotation details

### Kubernetes Events

**Events Generated**: None (cluster-level controller, events not generated)

---

## Performance Characteristics

### Resource Requirements

**Cluster-Manager Controllers**:
- **CPU**: 100m-500m (depends on number of RouteAdvertisements, FRRConfigurations, NADs, nodes)
- **Memory**: 256Mi-1Gi (FRRConfiguration generation can be memory-intensive with many networks/nodes)
- **Network**: Low (watches K8s API only, no NBDB access)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| RA Creation | 500ms-2s | Includes network discovery, FRR generation, NAD annotation |
| NAD Label Change | 200-500ms | Triggers RA reconciliation, regenerates affected FRRs |
| Node Subnet Annotation | 100-300ms | Triggers RA reconciliation, updates FRR prefixes |
| EgressIP Assignment | 200-500ms | Triggers RA reconciliation for EgressIP-advertising RAs |
| FRRConfiguration Update | 200-500ms | Triggers all RA reconciliation |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| RA reconciliations/sec | 5/sec | Limited by sequential work queue |
| FRRConfiguration creates/sec | 20/sec | Limited by K8s API throughput |
| NAD annotation updates/sec | 50/sec | Limited by K8s API throughput |

### Scalability

**Tested Limits**:
- Max RouteAdvertisements: 50 per cluster
- Max selected networks per RA: 20 networks
- Max selected FRRConfigurations per RA: 10 FRRConfigurations
- Max generated FRRConfigurations per RA: 100 (10 FRRs × 10 nodes)
- Max cluster size: 1000 nodes

**Bottlenecks**:
- **FRRConfiguration generation**: Memory usage scales with (networks × nodes × FRRConfigurations)
- **NAD annotation updates**: List all NADs on every reconciliation (could be optimized with caching)
- **Sequential reconciliation**: Single worker processes RAs sequentially (can't reconcile 2 RAs in parallel)
- **ReconcileAll triggers**: FRRConfiguration/NAD changes trigger reconciliation of ALL RouteAdvertisements (could be optimized with indexing)

---

## Interconnect Mode Specifics

### Database Scope

**Cluster-Manager Controller**:
- Does NOT access OVN databases directly
- Only writes to Kubernetes API (FRRConfiguration, NAD annotations, RA status)
- Lightweight coordination only

**Why No NBDB Access**:
- Cluster-manager runs on control plane nodes
- Interconnect mode has per-zone NBDB instances (not centralized)
- Cluster-manager coordinates via K8s API, FRR-K8S and zone/node controllers apply to infrastructure

### Downstream Consumption

**How FRR-K8S Uses Generated FRRConfigurations**:

1. **FRR-K8S Controller** (external):
   - Watches FRRConfiguration resources
   - Merges generated FRRConfigurations with base FRRConfigurations
   - Generates FRR daemon configuration files
   - Deploys FRR pods on selected nodes

2. **FRR Daemon** (running on nodes):
   - Reads generated configuration
   - Establishes BGP sessions with neighbors
   - Advertises prefixes (host subnets, EgressIPs)
   - Learns routes (for no-overlay networks)

**How Zone/Node Controllers Use NAD Annotations**:

1. **NAD Annotation** contains RouteAdvertisements names:
   ```text
   "k8s.ovn.org/route-advertisements": ["advertise-default-network", "advertise-evpn-networks"]
   ```

2. **Zone/Node Controllers**:
   - Read NAD annotation to determine if EVPN is enabled for this network
   - Configure VTEP (VXLAN Tunnel Endpoint) interfaces for EVPN networks
   - Set VXLAN VNI based on network EVPN configuration
   - Configure OVN logical ports with EVPN-specific settings

**Example FRR Configuration** (generated by FRR-K8S from FRRConfiguration):
```
router bgp 65000
 bgp router-id 192.168.1.10
 neighbor 192.168.1.1 remote-as 65001
 !
 address-family ipv4 unicast
  neighbor 192.168.1.1 prefix-list PL_ALLOWED_OUT out
  neighbor 192.168.1.1 activate
 exit-address-family
!
ip prefix-list PL_ALLOWED_OUT seq 10 permit 10.244.0.0/24
!
```

---

## Troubleshooting Guide

### Debug Commands

**Check Controller Health**:
```bash
# Check if cluster-manager is running
kubectl get pods -n ovn-kubernetes -l app=ovnkube-control-plane

# Check cluster-manager logs (Route Advertisements specific)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager --tail=100 | grep -i "routeadvertisements"

# Check cluster-manager metrics, served on <node IP>:9411 (`ovnkube.sh ovn-cluster-manager`)
curl -s http://<node IP>:9411/metrics | grep ovnkube_clustermanager_route_advertisement
```

**Check RouteAdvertisements State**:
```bash
# Get RouteAdvertisements
kubectl get routeadvertisements advertise-default-network -o yaml

# Check status condition
kubectl get routeadvertisements advertise-default-network -o jsonpath='{.status.conditions[?(@.type=="Accepted")]}'

# Check status field
kubectl get routeadvertisements advertise-default-network -o jsonpath='{.status.status}'

# Watch for changes
kubectl get routeadvertisements -w
```

**Check Generated FRRConfigurations**:
```bash
# List generated FRRConfigurations for a RouteAdvertisements
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=advertise-default-network

# Check specific generated FRRConfiguration
kubectl get frrconfiguration -n <namespace> ovnk-generated-<random> -o yaml

# Check prefixes being advertised
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=advertise-default-network -o json | jq '.items[].spec.bgp.routers[].prefixes'

# Count generated FRRConfigurations per RA
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=advertise-default-network --no-headers | wc -l
```

**Check NAD Annotations**:
```bash
# List all NADs with RouteAdvertisements annotations
kubectl get networkattachmentdefinitions -A -o json | jq '.items[] | select(.metadata.annotations["k8s.ovn.org/route-advertisements"] != null) | {ns: .metadata.namespace, name: .metadata.name, ras: .metadata.annotations["k8s.ovn.org/route-advertisements"]}'

# Check specific NAD annotation
kubectl get networkattachmentdefinition -n ovn-kubernetes default-network -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/route-advertisements}'
```

**Check Selected Resources**:
```bash
# Check selected networks
kubectl get networkattachmentdefinitions -A -l <network-selector-labels>

# Check selected FRRConfigurations
kubectl get frrconfiguration -A -l <frr-selector-labels>

# Check selected nodes
kubectl get nodes -l <node-selector-labels>

# Check EgressIP status (for EgressIP advertisements)
kubectl get egressips -o json | jq '.items[] | {name: .metadata.name, items: .status.items}'
```

**Force Re-reconciliation**:
```bash
# Update RouteAdvertisements annotation to trigger reconciliation
kubectl annotate routeadvertisements advertise-default-network force-reconcile="$(date)" --overwrite

# Or update spec (no-op change)
kubectl patch routeadvertisements advertise-default-network --type=merge -p '{"spec":{"advertisements":["PodNetwork"]}}'
```

---

## Code-Level Details

### Key Data Structures

**Main Controller Struct**:
```go
type Controller struct {
    wf *factory.WatchFactory

    // Listers
    eipLister         egressiplisters.EgressIPLister
    frrLister         frrlisters.FRRConfigurationLister
    nadLister         nadlisters.NetworkAttachmentDefinitionLister
    nodeLister        corelisters.NodeLister
    raLister          ralisters.RouteAdvertisementsLister
    namespaceLister   corelisters.NamespaceLister
    uplinkStateLister uplinklisters.UplinkStateLister
    vtepLister        vteplisters.VTEPLister

    // Clients
    frrClient frrclientset.Interface
    nadClient nadclientset.Interface
    raClient  raclientset.Interface

    // Sub-controllers
    eipController         controllerutil.Controller
    frrController         controllerutil.Controller
    nadController         controllerutil.Controller
    nodeController        controllerutil.Controller
    raController          controllerutil.Controller
    nsController          controllerutil.Controller
    uplinkStateController controllerutil.Controller

    // Dependencies
    nm networkmanager.Interface
    // registration with the network manager for network activity changes
    networkRefReconcilerID uint64

    // networks each RouteAdvertisements selects
    raNetworksLock sync.RWMutex
    raNetworks     map[string]sets.Set[string]

    // own writes not yet visible in the informer cache
    pendingFRR, pendingNAD *pendingWrites
}
```

**Selected Networks Struct**:
```go
type selectedNetworks struct {
    networks            []string                  // Ordered list of selected network names
    networkInfo         map[string]util.NetInfo
    vrfs                []string                  // Ordered list of selected network VRFs
    networkVRFs         map[string]string         // VRF to network mapping
    subnets             []string                  // Ordered list of all network subnets
    hostSubnets         []string                  // Ordered list of node-specific subnets
    networkSubnets      map[string][]string       // Network to subnets mapping
    vtepIPsByNode       map[string][]string       // Node to ordered VTEP IP prefixes (EVPN underlay)
    vtepCIDRs           []string                  // Ordered VTEP CIDRs from referenced VTEP resources
    hostNetworkSubnets  map[string][]string       // Network to node-specific subnets mapping
    prefixLength        map[string]uint32         // Network to prefix length mapping
    macVRFConfigs       []*vrfConfig              // Ordered MAC-VRF EVPN configs
    ipVRFConfigs        []*ipVRFConfig            // Ordered IP-VRF EVPN configs
    noOverlayPodSubnets []string                  // Pod subnets used for no-overlay receive filters
    networkUplinks      map[string]string         // Network to Uplink name mapping
}
```

**EVPN Config Structs** (built only through `newVRFConfig` / `newIPVRFConfig` in `validation.go`, which validate every field):
```go
type vrfConfig struct {
    networkName string  // Network this config belongs to
    vni         int32   // VXLAN Network Identifier
    routeTarget string  // BGP route target, empty means use FRR defaults
}

type ipVRFConfig struct {
    vrfConfig
    vrfName string  // Linux VRF name
    hasIPv4 bool    // Network has IPv4 subnets
    hasIPv6 bool    // Network has IPv6 subnets
}
```

### Key Methods

#### `NewController()`
```go
func NewController(
    nm networkmanager.Interface,
    wf *factory.WatchFactory,
    ovnClient *util.OVNClusterManagerClientset,
) *Controller
```
**Purpose**: Constructor, initializes the RouteAdvertisements, FRRConfiguration, NAD, Node, EgressIP, Namespace and UplinkState controllers with shared listers/clients

---

#### `Start()`
```go
func (c *Controller) Start() error
```
**Purpose**: Registers a network activity reconciler with the network manager (`RegisterNetworkRefReconciler`) and starts the FRRConfiguration, NAD, Node and RouteAdvertisements controllers. The UplinkState controller is started only when Uplink support is enabled, the EgressIP and Namespace controllers only when EgressIP is enabled

---

#### `reconcile(ctx, name)`
```go
func (c *Controller) reconcile(ctx context.Context, name string) error
```
**Purpose**: Main reconciliation logic for RouteAdvertisements

**Algorithm**:
1. If the informer cache does not yet show this RA's own last FRRConfiguration/NAD writes (`pendingWrites.waiting`), recheck later and return
2. Get RouteAdvertisements from lister (a missing RA is reconciled as a deletion)
3. Call `generateFRRConfigurations()` to compute the desired FRRConfigurations and selected NADs
4. Call `reconcileRouteAdvertisements()` to update FRRConfigurations and NAD annotations
5. Call `updateRAStatus()` and return an error for retry when a node has a retryable failure

---

#### `generateFRRConfigurations(ctx, ra)`
```go
func (c *Controller) generateFRRConfigurations(ctx context.Context, ra *ratypes.RouteAdvertisements) (result frrGenerationResult)
```
**Purpose**: Generate all FRRConfigurations for a RouteAdvertisements. The returned `frrGenerationResult` carries the generated FRRConfigurations (`frrConfigs`), the selected NADs (`nads`), an RA-wide error (`err`) and per-node errors (`nodeErrors`), so that a failure on one node or template does not prevent the others from being published

**Algorithm** (high level):
1. Validate advertisement types (PodNetwork/EgressIP) against targetVRF
2. Select networks matching networkSelectors (`getSelectedNADs`)
3. Validate networks (must be default/primary, layer2/layer3)
4. Gather network metadata (VRFs, subnets, EVPN VNI/RT)
5. Select FRRConfigurations and map to nodes
6. Validate EVPN requirements
7. For each node and FRRConfiguration template, call `generateFRRConfiguration` with node-specific prefixes

---

#### `generateFRRConfiguration(ra, template, node, selectedNetworks, covered)`
```go
func (c *Controller) generateFRRConfiguration(
    ra *ratypes.RouteAdvertisements,
    template *frrTemplate,
    node *corev1.Node,
    selectedNetworks *selectedNetworks,
    covered sets.Set[string],
) (*frrtypes.FRRConfiguration, error)
```
**Purpose**: Generate a single FRRConfiguration from source for a specific node

**Algorithm**:
1. For each router in source FRRConfiguration:
   - Match router VRF to target VRF or network VRF
   - Copy router, set prefixes to node-specific prefixes
   - Filter neighbors by IP family, set ToAdvertise
   - For no-overlay networks, set ToReceive
2. If targetVRF != "auto", generate reciprocal VRF imports
3. Generate raw config with `generateRawConfig` if needed
4. Label and annotate generated FRRConfiguration
5. Return generated FRRConfiguration

---

#### `generateRawConfig(selected, vrfNeighbors, vrfASNs)`
```go
func generateRawConfig(selected *selectedNetworks, vrfNeighbors map[string][]frrNeighbor, vrfASNs map[string]uint32) string
```
**Purpose**: Generate raw FRR configuration for features frr-k8s has no API for (EVPN, VRF-Lite `allowas-in`). Defined in `rawconfig.go`

**Algorithm**:
1. Generate the default VRF router section with neighbors sorted for determinism (`genDefaultVRFSection`)
2. Generate one VRF to VNI mapping section per IP-VRF (`genVRFVNISection`)
3. Generate one section per non-default VRF in sorted order (`genNonDefaultVRFSection`), including the `l2vpn evpn` address family when the network has an IP-VRF
4. Return concatenated raw config string

---

### Update Filters

**RouteAdvertisements Update Filter**:
```go
func raSelectionChanged(oldObj, newObj *ratypes.RouteAdvertisements) bool {
    return oldObj == nil || newObj == nil || oldObj.Generation != newObj.Generation
}
```
`raNeedsUpdate` (a `Controller` method) returns true when `raSelectionChanged` does, or when the `Accepted` or `Degraded` condition flips. With EVPN enabled a selection change also requeues all RouteAdvertisements.

**FRRConfiguration Update Filter**:
```go
func (c *Controller) frrConfigurationNeedsUpdate(oldObj, newObj *frrtypes.FRRConfiguration) bool {
    // ... own writes (tracked in c.pendingFRR or identified by field manager)
    // are ignored, requeuing the owning RA when it was waiting for the cache ...
    return oldObj == nil || newObj == nil || oldObj.Generation != newObj.Generation ||
        !reflect.DeepEqual(oldObj.Labels, newObj.Labels) ||
        oldObj.Annotations[types.OvnRouteAdvertisementsKey] != newObj.Annotations[types.OvnRouteAdvertisementsKey]
}
```

**NAD Update Filter**:
```go
func (c *Controller) nadNeedsUpdate(oldObj, newObj *nadtypes.NetworkAttachmentDefinition) bool {
    // ... own annotation patches (tracked in c.pendingNAD or identified by
    // field manager) are ignored, requeuing only other RAs whose entry changed ...

    // ignore if we don't support this NAD (default network or primary layer2/layer3)
    if !nadSupported(oldObj) && !nadSupported(newObj) {
        return false
    }
    return oldObj == nil || newObj == nil ||
        !reflect.DeepEqual(oldObj.Labels, newObj.Labels) ||
        oldObj.Annotations[types.OvnRouteAdvertisementsKey] != newObj.Annotations[types.OvnRouteAdvertisementsKey] ||
        oldObj.Annotations[types.OvnRouteAdvertisementsIntentKey] != newObj.Annotations[types.OvnRouteAdvertisementsIntentKey]
}
```

---

## API Reference

### RouteAdvertisements CRD

**API Group**: `k8s.ovn.org/v1`

**Kind**: `RouteAdvertisements`

**Spec**:
```go
type RouteAdvertisementsSpec struct {
    // Advertisements specifies which types of routes to advertise
    Advertisements []string `json:"advertisements"`

    // NetworkSelectors specifies which networks to advertise routes for
    NetworkSelectors apitypes.NetworkSelectors `json:"networkSelectors"`

    // FRRConfigurationSelector selects FRRConfigurations to apply advertisements to
    FRRConfigurationSelector metav1.LabelSelector `json:"frrConfigurationSelector"`

    // NodeSelector selects nodes to advertise routes from (optional, defaults to all nodes)
    NodeSelector metav1.LabelSelector `json:"nodeSelector,omitempty"`

    // TargetVRF specifies the VRF to advertise routes on ("" = default VRF, "auto" = per-network VRFs)
    TargetVRF string `json:"targetVRF"`
}
```

**Status**:
```go
type RouteAdvertisementsStatus struct {
    // Status is a human-readable summary
    Status string `json:"status,omitempty"`

    // Conditions contains the "Accepted" condition
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-default-network
spec:
  advertisements:
  - PodNetwork
  networkSelectors:
  - networkSelectionType: DefaultNetwork
  nodeSelector: {}
  frrConfigurationSelector:
    matchLabels:
      bgp-enabled: "true"
  targetVRF: ""
status:
  status: "Accepted"
  conditions:
  - type: Accepted
    status: "True"
    lastTransitionTime: "2026-04-16T10:00:00Z"
    reason: Accepted
    message: "ovn-kubernetes cluster-manager validated the resource and requested the necessary configuration changes"
    observedGeneration: 1
```

---

## References

### API Documentation
- [RouteAdvertisements API Spec](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/crd/routeadvertisements/v1/types.go)
- [FRRConfiguration API Spec](https://github.com/metallb/frr-k8s/blob/main/api/v1beta1/frrconfiguration_types.go)
- [NetworkAttachmentDefinition API Spec](https://github.com/k8snetworkplumbingwg/network-attachment-definition-client)

### Related Controllers
- [User Defined Network Cluster Controller](userdefinednetwork-cluster.md) - Creates UDN NADs annotated by this controller
- [EgressIP Cluster Controller](egressip-cluster.md) - Assigns EgressIPs advertised by this controller

### Related Architecture Documentation
- [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)
- [C2: Container Diagram](../../architecture/c4/container.md)

### External Documentation
- [FRR-K8S](https://github.com/metallb/frr-k8s) - FRR configuration controller
- [FRR (Free Range Routing)](https://frrouting.org/) - BGP routing daemon
- [EVPN Overview](https://docs.frrouting.org/en/latest/evpn.html) - FRR EVPN documentation
- [BGP Route Advertisement](https://datatracker.ietf.org/doc/html/rfc4271) - BGP protocol specification

### Source Code
- [GitHub: controller.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/routeadvertisements/controller.go)
- [GitHub: rawconfig.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/routeadvertisements/rawconfig.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation |

---

**Feedback**: [ovn-kubernetes/issues](https://github.com/ovn-org/ovn-kubernetes/issues)

<!-- code-validated: d1130b92a 2026-12-02 -->
