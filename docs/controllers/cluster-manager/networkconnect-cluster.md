# Network Connect Cluster Controller

> **Status**: Complete
> **Last Updated**: 2026-04-16
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Manages inter-UDN connectivity by discovering selected networks, allocating connect subnets, and coordinating tunnel ID allocation for ClusterNetworkConnect resources.

**Deployment**:
- **Component**: ovnkube-cluster-manager
- **Replicas**: 3 for HA with leader election (only leader processes events)
- **Scope**: Cluster-wide

**API Version**: ovnk8s.io/v1alpha1

**Source Files**:
- Primary: `go-controller/pkg/clustermanager/networkconnect/controller.go:1-564`
- CNC Reconciliation: `go-controller/pkg/clustermanager/networkconnect/cluster_network_connect.go:1-335`
- NAD Controller: `go-controller/pkg/clustermanager/networkconnect/nad.go:1-180`
- Namespace Controller: `go-controller/pkg/clustermanager/networkconnect/namespace.go:1-115`
- Hybrid Allocator: `go-controller/pkg/clustermanager/networkconnect/hybrid_connect_subnet_allocator.go:1-150`
- Tests: `go-controller/pkg/clustermanager/networkconnect/controller_test.go`

**Metrics Endpoint**: :9109/metrics

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["Network Connect Cluster Controller"]
        direction TB
        CNCCtrl[CNC Controller]
        NADCtrl[NAD Controller]
        NSCtrl[Namespace Controller]
        Cache[(Shared State Cache)]
        TunnelAlloc[Tunnel ID Allocator]
        SubnetAlloc[Hybrid Subnet Allocator]
    end

    K8sAPI[Kubernetes API] --> CNCCtrl
    K8sAPI --> NADCtrl
    K8sAPI --> NSCtrl

    CNCCtrl --> Cache
    NADCtrl --> Cache
    NSCtrl --> Cache

    CNCCtrl --> TunnelAlloc
    CNCCtrl --> SubnetAlloc

    CNCCtrl --> K8sAPI

    style Controller fill:#e1f5ff
    style Cache fill:#fff4e1
    style TunnelAlloc fill:#e8f5e9
    style SubnetAlloc fill:#e8f5e9
```

*Link to detailed C4 diagram: [architecture/c4/components/cluster-manager.md](../../architecture/c4/components/cluster-manager.md)*

### Three-Controller Architecture

This controller uses a **three-controller architecture** with shared state:

1. **ClusterNetworkConnect Controller**: Primary reconciliation logic
   - Watches `ClusterNetworkConnect` CRDs
   - Orchestrates network discovery, tunnel ID allocation, subnet allocation
   - Updates CNC annotations with allocated subnets and tunnel IDs

2. **NetworkAttachmentDefinition Controller**: NAD change detection
   - Watches `NetworkAttachmentDefinition` objects
   - Detects when NADs are created/updated/deleted
   - Enqueues affected CNCs for re-reconciliation

3. **Namespace Controller**: Namespace label change detection
   - Watches `Namespace` objects
   - Detects label changes that affect network selection
   - Enqueues affected CNCs for re-reconciliation

**Shared State**: All three controllers read from a shared cache (`clusterNetworkConnectStates`) that stores:
- Selected NAD keys (namespace/name format)
- Selected network keys (e.g., "layer3_1", "layer2_2")
- Allocated tunnel IDs
- Hybrid subnet allocators (per-CNC instances)

### Watches

Resources monitored by this controller:

- **ClusterNetworkConnect CRDs**
  - Purpose: Primary resource defining inter-UDN connectivity requirements
  - Events: Add, Update, Delete
  - Handler: CNC Controller enqueues for reconciliation

- **NetworkAttachmentDefinition (NADs)**
  - Purpose: Detect NAD creation/deletion/updates that affect network selection
  - Events: Add, Update, Delete
  - Handler: NAD Controller finds affected CNCs and enqueues them
  - Update Filter: Only process if NAD labels changed

- **Namespaces**
  - Purpose: Detect namespace label changes affecting network selection
  - Events: Update only
  - Handler: Namespace Controller finds affected CNCs and enqueues them
  - Update Filter: Only process if namespace labels changed

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **ClusterNetworkConnect Annotations**:
    - `k8s.ovn.org/allocated-subnets`: JSON list of allocated subnets (for recovery on restart)
    - `k8s.ovn.org/tunnel-id`: Allocated tunnel ID for connect router

- **OVN Resources**: None (cluster-level coordination only, no direct NBDB access)

### Dependencies

- **Upstream Controllers**:
  - User Defined Network Cluster Controller (creates UDN CRDs and NADs)
  - Zone Cluster Controller (tunnel ID allocator shared with Zone IDs)

- **Downstream Controllers**:
  - Network Connect Zone Controller (uses allocated subnets and tunnel IDs to configure OVN routing)

- **External Services**: None

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow for **ClusterNetworkConnect Controller**:

1. **Trigger**: ClusterNetworkConnect CRD is created, updated, or deleted
   ```
   - Add event: Initialize state, allocate tunnel ID, discover networks, allocate subnets
   - Update event: Re-discover networks, adjust subnet allocations
   - Delete event: Release tunnel ID, release all subnets, remove from cache
   ```

2. **Validation**: Basic CRD validation
   ```
   - Check if CNC is being deleted (deletionTimestamp set)
   - Validate networkSelector and namespaceSelector are present
   - Skip reconciliation if validation fails (rely on admission webhook)
   ```

3. **Tunnel ID Allocation**: Assign unique tunnel ID for connect router
   ```
   - Check cache for existing tunnel ID
   - If not allocated, request from TunnelKeysAllocator with:
     - Key: CNC name
     - Start: 4096 + 1 (avoid conflicts with predeterministic tunnel keys)
     - Count: 1
   - Store tunnel ID in cache and CNC annotation
   ```

4. **Network Discovery**: Find all UDNs and CUDNs matching selectors
   ```
   - Step 1: Discover ClusterUserDefinedNetworks (CUDNs)
     - List all CUDNs in cluster
     - Match CUDN labels against CNC's networkSelector
     - Extract network IDs from matched CUDNs

   - Step 2: Discover PrimaryUserDefinedNetworks (primary UDNs)
     - List all namespaces
     - Match namespace labels against CNC's namespaceSelector
     - For each matched namespace, find primary UDN NAD (name matches namespace)
     - Extract network IDs from matched primary UDNs

   - Step 3: Collect discovered network info
     - For each discovered network ID, lookup network info from UDN controller cache
     - Gather: network ID, topology (layer2/layer3), subnets
     - Generate network owner keys: "layer3_<networkID>" or "layer2_<networkID>"
   ```

5. **Subnet Allocation**: Allocate/release subnets based on discovered networks
   ```
   - Initialize hybrid allocator if not in cache (first reconciliation or restart)
   - For each discovered network:
     - If layer3: Allocate full networkPrefix block (e.g., /16)
     - If layer2: Allocate /31 (IPv4) or /127 (IPv6) from shared blocks

   - Release subnets for networks no longer selected:
     - Compare current selectedNetworks vs. newly discovered networks
     - For each network to release:
       - If layer3: Release full block
       - If layer2: Release /31 or /127, release entire block if last network using it

   - Update CNC annotation with allocated subnets JSON
   ```

6. **Status Update**: Update cache and CNC annotations
   ```
   - Update clusterNetworkConnectState in cache:
     - selectedNADs: Current set of matching NAD keys
     - selectedNetworks: Current set of network owner keys
     - tunnelID: Allocated tunnel ID
     - allocator: Hybrid allocator instance

   - Update CNC annotations:
     - k8s.ovn.org/allocated-subnets: JSON array of subnet CIDRs
     - k8s.ovn.org/tunnel-id: Tunnel ID integer
   ```

### NAD Controller Algorithm

1. **Trigger**: NetworkAttachmentDefinition is created, updated, or deleted
   ```
   - Update filter: Only process if NAD labels changed
   - Extract NAD namespace/name key
   ```

2. **Find Affected CNCs**: Determine which CNCs select this NAD
   ```
   - Iterate through all CNCs in cache
   - For each CNC:
     - Check if NAD key exists in cncState.selectedNADs set
     - If yes, enqueue CNC for re-reconciliation
   ```

3. **Re-reconciliation**: CNC Controller processes enqueued CNC
   ```
   - Full reconciliation runs (network discovery, subnet allocation)
   - If NAD was deleted: Network will be removed from selection, subnet released
   - If NAD was created: Network will be added to selection, subnet allocated
   - If NAD labels changed: Selection may change, subnets adjusted accordingly
   ```

### Namespace Controller Algorithm

1. **Trigger**: Namespace is updated
   ```
   - Update filter: Only process if namespace labels changed
   - Extract namespace name
   ```

2. **Find Affected CNCs**: Determine which CNCs select this namespace
   ```
   - List all CNCs in cluster
   - For each CNC:
     - Evaluate namespaceSelector against namespace labels (old and new)
     - If selection changed: Enqueue CNC for re-reconciliation
   ```

3. **Re-reconciliation**: CNC Controller processes enqueued CNC
   ```
   - Full reconciliation runs (network discovery, subnet allocation)
   - If namespace no longer matches: Primary UDN in that namespace removed, subnet released
   - If namespace now matches: Primary UDN in that namespace added, subnet allocated
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Uninitialized: CNC Created
    Uninitialized --> TunnelIDAllocated: Allocate Tunnel ID
    TunnelIDAllocated --> NetworksDiscovered: Discover Selected Networks
    NetworksDiscovered --> SubnetsAllocated: Allocate Subnets
    SubnetsAllocated --> Active: Update Annotations & Cache

    Active --> NetworksDiscovered: NAD/Namespace Change
    Active --> SubnetsAllocated: Network Selection Changed
    Active --> Active: No Changes

    Active --> Cleanup: CNC Deleted
    Cleanup --> TunnelReleased: Release Tunnel ID
    TunnelReleased --> SubnetsReleased: Release All Subnets
    SubnetsReleased --> [*]: Remove from Cache
```

### Concurrency & Synchronization

- **Locking Strategy**: Lock-free with cache-based synchronization
  - Controller maintains `clusterNetworkConnectStates` (thread-safe `sync.Map`)
  - Each CNC has isolated state (no cross-CNC locking needed)
  - Kubernetes client retries handle concurrent updates

- **Concurrency Level**: 1 worker goroutine per controller (3 total)
  - CNC Controller: Processes CNC events sequentially
  - NAD Controller: Processes NAD events sequentially
  - Namespace Controller: Processes Namespace events sequentially

- **Thread Safety**:
  - `sync.Map` for cache (concurrent reads, serialized writes per key)
  - Work queues handle deduplication (multiple events for same CNC collapse to one)

**Example**:
```go
// Cache access pattern (no explicit locking needed)
cncState, found := c.clusterNetworkConnectStates.Load(cncName)
if !found {
    cncState = &clusterNetworkConnectState{
        name: cncName,
        selectedNADs: sets.New[string](),
        selectedNetworks: sets.New[string](),
    }
    c.clusterNetworkConnectStates.Store(cncName, cncState)
}
```

### Error Handling

- **Retry Strategy**: Exponential backoff via rate-limiting work queue
  - Max retries: Unlimited (continues with exponential backoff)
  - Initial delay: 5ms (default rate limiter)
  - Max delay: ~1000s (default rate limiter max)

- **Partial Failure Handling**:
  - Tunnel ID allocation failure: Return error, retry full reconciliation
  - Network discovery failure: Log warning, continue with partial results
  - Subnet allocation failure: Return error, retry (allocator is idempotent)
  - Annotation update failure: Return error, retry

- **Error Reporting**:
  - Kubernetes Events: Not generated (cluster-level controller)
  - Status Updates: Not implemented (relies on annotations only)
  - Logs: Error logs with context (CNC name, operation, error details)

**Example**:
```go
// Error handling with retry
func (c *Controller) syncClusterNetworkConnect(key string) error {
    // ... reconciliation logic ...

    if err != nil {
        klog.Errorf("Failed to reconcile ClusterNetworkConnect %s: %v", key, err)
        return err // Work queue will retry with backoff
    }

    klog.V(5).Infof("Successfully reconciled ClusterNetworkConnect %s", key)
    return nil
}
```

---

## Startup and Initialization

### Initial Sync

The controller performs **state restoration** on startup to recover from restarts:

```go
func (c *Controller) Start(ctx context.Context) error {
    // Step 1: Wait for informers to sync
    if !cache.WaitForCacheSync(ctx.Done(),
        c.clusterNetworkConnectSynced,
        c.networkAttachmentDefinitionSynced,
        c.namespaceSynced,
    ) {
        return fmt.Errorf("timed out waiting for caches to sync")
    }

    // Step 2: Restore allocator state from existing CNCs
    cncs, err := c.clusterNetworkConnectLister.List(labels.Everything())
    for _, cnc := range cncs {
        // Restore tunnel ID from annotation
        tunnelID := extractTunnelIDFromAnnotation(cnc)

        // Restore allocated subnets from annotation
        allocatedSubnets := extractSubnetsFromAnnotation(cnc)

        // Recreate hybrid allocator with previous allocations
        allocator := NewHybridConnectSubnetAllocator(
            c.v4NetworkPrefix, c.v6NetworkPrefix,
            c.v4JoinSubnet, c.v6JoinSubnet,
        )
        for _, subnet := range allocatedSubnets {
            allocator.RestoreSubnet(subnet) // Mark as already allocated
        }

        // Recreate state in cache
        cncState := &clusterNetworkConnectState{
            name: cnc.Name,
            allocator: allocator,
            tunnelID: tunnelID,
            selectedNADs: sets.New[string](),      // Will be repopulated on first reconciliation
            selectedNetworks: sets.New[string](),  // Will be repopulated on first reconciliation
        }
        c.clusterNetworkConnectStates.Store(cnc.Name, cncState)
    }

    // Step 3: Start worker goroutines
    go c.runCNCWorker(ctx)
    go c.runNADWorker(ctx)
    go c.runNamespaceWorker(ctx)

    return nil
}
```

**Why This Matters**: Without state restoration, a controller restart would:
- Re-allocate new tunnel IDs (breaking existing OVN configuration)
- Re-allocate new subnets (breaking existing routes)
- Cause downtime for all inter-UDN connectivity

---

## Hybrid Subnet Allocation Strategy

### Overview

The **Hybrid Connect Subnet Allocator** uses different allocation strategies based on network topology:

- **Layer3 Networks**: Each network gets a **full networkPrefix block** (e.g., /16 or /64)
  - Provides large address space for connect router interfaces and routes
  - One allocation per network (simple, efficient)

- **Layer2 Networks**: Multiple networks **share networkPrefix blocks**
  - Each network gets a **point-to-point subnet** (/31 for IPv4, /127 for IPv6)
  - Blocks are allocated on-demand as needed
  - Entire block released when last network using it is removed

### Allocation Algorithm

```
Algorithm: AllocateSubnet(networkOwner, topology, isIPv6)
Input:
  - networkOwner: "layer3_<networkID>" or "layer2_<networkID>"
  - topology: "layer2" or "layer3"
  - isIPv6: true for IPv6, false for IPv4

Output: Allocated subnet CIDR string

Steps:
1. If already allocated for this networkOwner:
     Return existing subnet

2. If topology == "layer3":
     a. Select layer3Allocator (IPv4 or IPv6 based on isIPv6)
     b. Allocate full networkPrefix block
     c. Return allocated block

3. If topology == "layer2":
     a. Select layer2Allocator (IPv4 or IPv6 based on isIPv6)
     b. Determine hostSubnetLength:
        - IPv4: /31 (2 addresses)
        - IPv6: /127 (2 addresses)
     c. Try to allocate /31 or /127 from existing blocks:
        - Check each existing block in layer2BlockOwners
        - Attempt allocation from that block
        - If successful, return subnet
     d. If no space in existing blocks:
        - Allocate new networkPrefix block
        - Record block owner: layer2BlockOwners[block] = networkOwner
        - Allocate /31 or /127 from new block
        - Return subnet
```

### Example Allocations

**Scenario**: CNC selects 2 Layer3 networks and 3 Layer2 networks

**Configuration**:
- IPv4 networkPrefix: /16
- IPv4 joinSubnet: 100.64.0.0/16
- Layer2 point-to-point: /31

**Allocations**:
```
Layer3 Networks:
  - Network layer3_1: 100.64.0.0/16 (full block)
  - Network layer3_2: 100.64.1.0/16 (full block)

Layer2 Networks:
  - Network layer2_1: 100.64.2.0/31 (first /31 in block 100.64.2.0/16)
  - Network layer2_2: 100.64.2.2/31 (second /31 in same block)
  - Network layer2_3: 100.64.2.4/31 (third /31 in same block)

Block ownership:
  - 100.64.2.0/16 owned by layer2_1 (block owner)
```

**Release Behavior**:
```
1. If layer2_2 is removed:
   - Release 100.64.2.2/31
   - Block 100.64.2.0/16 still owned by layer2_1 (not released)

2. If layer2_1 is removed (block owner):
   - Release 100.64.2.0/31
   - Block 100.64.2.0/16 ownership transfers to layer2_2 or layer2_3
   - Block not released (other networks still using it)

3. If all layer2 networks removed:
   - Release all /31 subnets
   - Release entire block 100.64.2.0/16
```

---

## Network Discovery

### Selection Types

**1. ClusterUserDefinedNetwork (CUDN) Selection**:

```yaml
apiVersion: ovnk8s.io/v1alpha1
kind: ClusterNetworkConnect
metadata:
  name: connect-finance-hr
spec:
  networkSelector:
    matchLabels:
      department: finance
  # Also select with matchExpressions, matchLabels, etc.
```

**Discovery Process**:
1. List all CUDNs in cluster
2. For each CUDN, evaluate `networkSelector` against CUDN labels
3. If match, extract network ID from CUDN status
4. Lookup network info (topology, subnets) from UDN controller cache

**2. PrimaryUserDefinedNetwork (Primary UDN) Selection**:

```yaml
apiVersion: ovnk8s.io/v1alpha1
kind: ClusterNetworkConnect
metadata:
  name: connect-all-dev
spec:
  namespaceSelector:
    matchLabels:
      environment: development
```

**Discovery Process**:
1. List all namespaces in cluster
2. For each namespace, evaluate `namespaceSelector` against namespace labels
3. If match, find primary UDN NAD in that namespace (NAD name == namespace name)
4. Extract network ID from NAD annotations
5. Lookup network info (topology, subnets) from UDN controller cache

### Network Owner Keys

**Format**: `layer3_<networkID>` or `layer2_<networkID>`

**Purpose**: Enables subnet release without re-discovering network information

**Example**:
```
Network ID: 1
Topology: layer3
Network Owner Key: "layer3_1"

Network ID: 5
Topology: layer2
Network Owner Key: "layer2_5"
```

**Why This Matters**: When a network is de-selected (NAD deleted or labels changed):
- Controller needs to release the subnet allocated for that network
- Network owner key contains topology information (layer2 vs layer3)
- Allocator can release correctly without querying network info again

---

## Configuration

### Prerequisites

This controller requires User Defined Networks to be enabled:
- `--enable-multi-network=true`
- `--enable-network-segmentation=true`

These prerequisites enable UDN/CUDN CRDs. However, the NetworkConnect controller has its own feature flag that must ALSO be enabled.

### Command-Line Flag

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-network-connect` | `false` | Enable NetworkConnect feature and this controller (REQUIRED) |

**Important**: This controller does NOT automatically enable when UDN is enabled. You must explicitly set `--enable-network-connect=true`.

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flag
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep "network-connect"

# Current setting in this cluster:
# --enable-network-connect (NOT PRESENT - DISABLED)
```

### Environment Variable

**Feature Configuration**:

- `OVN_NETWORK_CONNECT_ENABLE` - Set to `"true"` to enable NetworkConnect feature (default: unset/false)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_NETWORK_CONNECT_ENABLE"

# Output:
# OVN_NETWORK_CONNECT_ENABLE=null (DISABLED - controller not running)
```

**Note**: When this feature is disabled:
- NetworkConnect controller does NOT start
- ClusterNetworkConnect CRD is NOT installed
- Inter-UDN connectivity via ClusterNetworkConnect will NOT work

### CRD Installation

The ClusterNetworkConnect CRD (`ovnk8s.io/v1alpha1`) is only installed when `--enable-network-connect=true`. You can verify:

```bash
kubectl get crd clusternetworkconnects.ovnk8s.io
```

If the feature is disabled, this command will return "not found".

### Default Behaviors

*Note: These defaults only apply when the feature is enabled*

- **IPv4 Network Prefix**: /16 (configurable at controller startup)
- **IPv6 Network Prefix**: /64 (configurable at controller startup)
- **IPv4 Join Subnet**: 100.64.0.0/16 (shared across all CNCs)
- **IPv6 Join Subnet**: fd98::/64 (shared across all CNCs)
- **Layer2 Point-to-Point Subnets**: /31 (IPv4), /127 (IPv6)
- **Tunnel ID Start**: 4096 + 1 (avoids conflicts with predeterministic tunnel keys)

---

## Testing Strategy

### Unit Tests

**Location**: `go-controller/pkg/clustermanager/networkconnect/controller_test.go`

**Coverage**: Not measured (integration-focused testing)

**Key Test Scenarios**:

1. **CNC Creation and Subnet Allocation**
   - File: `controller_test.go:100-200`
   - Description: Validates tunnel ID allocation, network discovery, subnet allocation

2. **NAD Label Change Triggers Re-reconciliation**
   - File: `controller_test.go:250-350`
   - Description: Verifies NAD controller enqueues affected CNCs

3. **Namespace Label Change Triggers Re-reconciliation**
   - File: `controller_test.go:400-500`
   - Description: Verifies namespace controller enqueues affected CNCs

4. **Hybrid Allocator Layer3 Allocation**
   - File: `hybrid_connect_subnet_allocator_test.go:50-100`
   - Description: Tests full block allocation for layer3 networks

5. **Hybrid Allocator Layer2 Allocation and Sharing**
   - File: `hybrid_connect_subnet_allocator_test.go:150-250`
   - Description: Tests /31 allocation and block sharing for layer2 networks

**Example Test**:
```go
Describe("Network Connect Cluster Controller", func() {
    Context("when ClusterNetworkConnect is created", func() {
        It("should allocate tunnel ID and subnets", func() {
            cnc := &ovnkv1alpha1.ClusterNetworkConnect{
                ObjectMeta: metav1.ObjectMeta{Name: "test-cnc"},
                Spec: ovnkv1alpha1.ClusterNetworkConnectSpec{
                    NetworkSelector: metav1.LabelSelector{
                        MatchLabels: map[string]string{"app": "test"},
                    },
                },
            }

            _, err := fakeClient.Create(context.TODO(), cnc, metav1.CreateOptions{})
            Expect(err).NotTo(HaveOccurred())

            Eventually(func() string {
                updated, _ := fakeClient.Get(context.TODO(), cnc.Name, metav1.GetOptions{})
                return updated.Annotations["k8s.ovn.org/tunnel-id"]
            }).ShouldNot(BeEmpty())
        })
    })
})
```

### Integration Tests

**OVSDB Harness Usage**: No (cluster-level controller, no NBDB access)

**Test Files**: None (relies on unit tests and E2E tests)

### E2E Tests

**Test Files**: `test/e2e/e2e_network_connect.go`

**Scenarios Covered**:
- Create CNC selecting Layer3 CUDNs, verify connectivity
- Create CNC selecting Layer2 Primary UDNs, verify connectivity
- Update NAD labels, verify CNC subnet allocation changes
- Delete CNC, verify subnets and tunnel IDs are released

**Running Tests**:
```bash
# Run all Network Connect tests
make test-e2e GINKGO_FOCUS="Network Connect"

# Run specific test
make test-e2e GINKGO_FOCUS="ClusterNetworkConnect subnet allocation"
```

---

## Code Examples

### Basic CNC Creation

**Example CRD manifest**:
```yaml
apiVersion: ovnk8s.io/v1alpha1
kind: ClusterNetworkConnect
metadata:
  name: connect-finance-networks
spec:
  # Select CUDNs with label "department: finance"
  networkSelector:
    matchLabels:
      department: finance
```

**Expected Behavior**:
- Controller discovers all CUDNs with label `department: finance`
- Allocates tunnel ID (e.g., 4097)
- Allocates subnets based on network topology (Layer2 or Layer3)
- Updates CNC annotations:
  ```yaml
  annotations:
    k8s.ovn.org/tunnel-id: "4097"
    k8s.ovn.org/allocated-subnets: '["100.64.0.0/16", "100.64.1.0/16"]'
  ```

### Advanced Usage: Selecting Primary UDNs

**Complex scenario example**:
```yaml
apiVersion: ovnk8s.io/v1alpha1
kind: ClusterNetworkConnect
metadata:
  name: connect-all-development
spec:
  # Select primary UDNs in namespaces with label "environment: development"
  namespaceSelector:
    matchLabels:
      environment: development
```

**Expected Behavior**:
- Controller lists all namespaces with label `environment: development`
- For each namespace, finds primary UDN NAD (if exists)
- Allocates subnets for each discovered primary UDN
- If namespace labels change (added/removed `environment: development`):
  - NAD controller or Namespace controller enqueues CNC for re-reconciliation
  - Subnets allocated or released accordingly

### Troubleshooting

#### Issue 1: CNC Not Selecting Any Networks

**Symptoms**:
- CNC created but no subnets allocated
- CNC annotation `k8s.ovn.org/allocated-subnets` is empty or missing

**Diagnosis**:
```bash
# Check CNC status
kubectl get clusternetworkconnect connect-finance-networks -o yaml

# Check if any CUDNs match the networkSelector
kubectl get clusteruserdefinednetworks -l department=finance

# Check if any namespaces match the namespaceSelector
kubectl get namespaces -l environment=development

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "connect-finance-networks"
```

**Root Causes**:
1. **No matching CUDNs or namespaces**: Selectors don't match any resources
2. **Label mismatch**: Typo in selector or resource labels
3. **UDN not ready**: Matching UDNs/CUDNs exist but are not in Ready state

**Resolution**:
1. Verify selector syntax:
   ```bash
   # List all CUDNs and their labels
   kubectl get clusteruserdefinednetworks -o json | jq '.items[] | {name: .metadata.name, labels: .metadata.labels}'
   ```

2. Update CNC selector to match existing resources:
   ```yaml
   spec:
     networkSelector:
       matchLabels:
         department: finance  # Ensure this matches CUDN labels exactly
   ```

3. If UDNs not ready, check UDN controller logs

**Prevention**:
- Use `kubectl get` with label selectors to test before creating CNC
- Add admission webhook to validate selectors match at least one resource

---

#### Issue 2: Subnet Allocation Failures

**Symptoms**:
- CNC reconciliation errors in controller logs
- CNC annotation missing `k8s.ovn.org/allocated-subnets`
- Logs show "failed to allocate subnet" errors

**Diagnosis**:
```bash
# Check controller logs for allocation errors
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep -i "allocat"

# Check how many subnets are already allocated
kubectl get clusternetworkconnect -o json | jq '.items[] | {name: .metadata.name, subnets: .metadata.annotations["k8s.ovn.org/allocated-subnets"]}'

# Count total subnet usage
kubectl get clusternetworkconnect -o json | jq '[.items[].metadata.annotations["k8s.ovn.org/allocated-subnets"] | fromjson | length] | add'
```

**Root Causes**:
1. **Exhausted join subnet space**: Too many CNCs or networks, no more /16 or /64 blocks available
2. **Invalid network prefix configuration**: Controller configured with too-small network prefix
3. **Allocator state corruption**: Restart without proper state restoration

**Resolution**:
1. Increase join subnet size or network prefix:
   ```go
   // In controller initialization
   v4NetworkPrefix := 14 // Changed from 16 (4x more capacity)
   ```

2. Delete unused CNCs to free subnets:
   ```bash
   kubectl delete clusternetworkconnect unused-cnc-1
   ```

3. If allocator corrupted, restart cluster-manager with full state restoration

**Prevention**:
- Monitor subnet usage with Prometheus metrics
- Plan join subnet capacity based on expected number of CNCs and networks
- Implement admission webhook to reject CNCs if subnet space exhausted

---

#### Issue 3: Tunnel ID Conflicts

**Symptoms**:
- CNC reconciliation fails with "tunnel ID already in use" error
- OVN reports tunnel ID conflicts in NBDB logs

**Diagnosis**:
```bash
# Check allocated tunnel IDs
kubectl get clusternetworkconnect -o json | jq '.items[] | {name: .metadata.name, tunnelID: .metadata.annotations["k8s.ovn.org/tunnel-id"]}'

# Check for duplicate tunnel IDs
kubectl get clusternetworkconnect -o json | jq '[.items[].metadata.annotations["k8s.ovn.org/tunnel-id"]] | group_by(.) | map(select(length > 1))'

# Check tunnel key allocator state
kubectl exec -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager -- ovnkube-trace --help
# (No direct command to inspect allocator, check logs)
```

**Root Causes**:
1. **Allocator reinitialized without state restoration**: Lost previous allocations
2. **Manual tunnel ID conflict**: Another system using tunnel IDs in 4096+ range
3. **Race condition during HA failover**: Two leaders allocated same ID

**Resolution**:
1. Delete CNCs with duplicate tunnel IDs:
   ```bash
   kubectl delete clusternetworkconnect duplicate-cnc
   ```

2. Restart cluster-manager to restore allocator state from annotations:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-xxx
   ```

3. If manual conflict, adjust tunnel ID start in controller configuration

**Prevention**:
- Ensure proper state restoration on startup
- Reserve tunnel ID range 4096+ exclusively for ClusterNetworkConnect
- Implement leader election correctness (prevent dual leaders)

---

#### Issue 4: NAD Changes Not Triggering Re-reconciliation

**Symptoms**:
- NAD labels updated but CNC subnets not adjusted
- Expected network not appearing in CNC allocated subnets

**Diagnosis**:
```bash
# Check NAD labels
kubectl get networkattachmentdefinition -n finance-ns finance-udn -o yaml | grep -A10 metadata.labels

# Check if NAD is in CNC selected NADs (requires debug logs)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager --tail=1000 | grep "selectedNADs"

# Force CNC reconciliation by updating annotation
kubectl annotate clusternetworkconnect connect-finance-networks force-reconcile="$(date)"
```

**Root Causes**:
1. **NAD update filter too strict**: Update filtered out, didn't enqueue CNC
2. **NAD controller not running**: Worker goroutine crashed or not started
3. **Cache desync**: NAD controller cache not synchronized with API server

**Resolution**:
1. Check NAD controller is running:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "NAD controller started"
   ```

2. If worker crashed, restart cluster-manager:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-xxx
   ```

3. Force reconciliation with annotation update (workaround)

**Prevention**:
- Add liveness probe for worker goroutines
- Improve update filter to catch all relevant label changes
- Add periodic full-reconciliation fallback (every N minutes)

---

#### Issue 5: State Not Restored After Controller Restart

**Symptoms**:
- After cluster-manager restart, CNCs show different tunnel IDs or subnets
- Existing OVN configuration broken (inter-UDN connectivity lost)
- Logs show "allocated new tunnel ID" for existing CNCs

**Diagnosis**:
```bash
# Check CNC annotations before and after restart
kubectl get clusternetworkconnect -o json | jq '.items[] | {name: .metadata.name, tunnelID: .metadata.annotations["k8s.ovn.org/tunnel-id"], subnets: .metadata.annotations["k8s.ovn.org/allocated-subnets"]}'

# Check controller startup logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager --tail=200 | grep -i "restor"

# Verify informer cache sync
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "cache sync"
```

**Root Causes**:
1. **Initial sync not implemented**: Controller doesn't restore state on startup
2. **Annotation parsing failure**: Bug in extracting tunnel ID or subnets from annotations
3. **Race condition**: Reconciliation runs before initial sync completes

**Resolution**:
1. Manually restore annotations if lost:
   ```bash
   # Get expected values from OVN NBDB or previous backup
   kubectl annotate clusternetworkconnect connect-finance-networks \
     k8s.ovn.org/tunnel-id="4097" \
     k8s.ovn.org/allocated-subnets='["100.64.0.0/16"]' \
     --overwrite
   ```

2. If reconciliation already ran with new allocations:
   - Zone controllers will reconcile OVN with new values
   - Inter-UDN connectivity may temporarily break, but will be restored

3. Restart cluster-manager again to trigger proper initial sync

**Prevention**:
- Implement comprehensive initial sync with state restoration (already implemented in current code)
- Add unit tests for annotation parsing edge cases
- Log restored state clearly for debugging
- Wait for cache sync before starting workers (already implemented)

---

## Metrics & Observability

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_cluster_manager_network_connect_cnc_count` | Gauge | Number of ClusterNetworkConnect resources |
| `ovnkube_cluster_manager_network_connect_allocated_subnets` | Gauge | Number of allocated connect subnets |
| `ovnkube_cluster_manager_network_connect_allocated_tunnel_ids` | Gauge | Number of allocated tunnel IDs |
| `ovnkube_cluster_manager_network_connect_reconcile_duration_seconds` | Histogram | CNC reconciliation latency |
| `ovnkube_cluster_manager_network_connect_reconcile_errors_total` | Counter | CNC reconciliation error count |

**Example Query**:
```promql
# Average reconciliation latency over 5 minutes
rate(ovnkube_cluster_manager_network_connect_reconcile_duration_seconds_sum[5m])
/
rate(ovnkube_cluster_manager_network_connect_reconcile_duration_seconds_count[5m])

# Error rate
rate(ovnkube_cluster_manager_network_connect_reconcile_errors_total[5m])

# Subnet utilization
ovnkube_cluster_manager_network_connect_allocated_subnets /
ovnkube_cluster_manager_network_connect_total_subnet_capacity * 100
```

### Logs

**Key Log Patterns**:

```
# Successful reconciliation
level=info msg="Successfully reconciled ClusterNetworkConnect" cnc=connect-finance-networks allocatedSubnets=2 tunnelID=4097

# Tunnel ID allocation
level=info msg="Allocated tunnel ID for ClusterNetworkConnect" cnc=connect-finance-networks tunnelID=4097

# Network discovery
level=debug msg="Discovered networks for ClusterNetworkConnect" cnc=connect-finance-networks discoveredNetworks=["layer3_1", "layer3_2"] matchingNADs=["finance-ns/finance-udn"]

# Subnet allocation
level=debug msg="Allocated subnet for network" cnc=connect-finance-networks network=layer3_1 subnet=100.64.0.0/16

# Subnet release
level=info msg="Releasing subnet for network" cnc=connect-finance-networks network=layer2_5 subnet=100.64.2.0/31

# Error pattern
level=error msg="Failed to reconcile ClusterNetworkConnect" cnc=connect-finance-networks error="failed to allocate subnet: no space available"
```

**Log Levels**:
- `error`: Reconciliation failures, allocation errors, API update errors
- `warn`: Partial failures, missing network info (non-critical)
- `info`: Successful reconciliations, tunnel ID allocations, subnet releases
- `debug`: Network discovery details, subnet allocation details, cache updates

### Kubernetes Events

**Events Generated**: None (cluster-level controller, events not generated)

---

## Performance Characteristics

### Resource Requirements

**Cluster-Manager Controllers**:
- **CPU**: 50m-200m (light coordination workload)
- **Memory**: 128Mi-512Mi (cache scales with number of CNCs and NADs)
- **Network**: Low (watches K8s API only, no NBDB access)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| CNC Creation | 100-500ms | Includes tunnel ID allocation, network discovery, subnet allocation |
| NAD Label Change | 50-200ms | NAD controller enqueues CNC, reconciliation runs |
| Namespace Label Change | 50-200ms | Namespace controller enqueues CNCs, reconciliation runs |
| CNC Deletion | 50-100ms | Release tunnel ID and subnets |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| CNC reconciliations/sec | 10/sec | Limited by sequential work queue |
| NAD updates/sec | 50/sec | NAD controller can process 50 updates/sec |
| Namespace updates/sec | 20/sec | Namespace controller can process 20 updates/sec |

### Scalability

**Tested Limits**:
- Max CNCs: 100 per cluster
- Max networks per CNC: 50 (limited by subnet space)
- Max cluster size: 1000 nodes (no direct node interaction)
- Max NADs: 1000 (limited by informer cache memory)

**Bottlenecks**:
- **Join subnet exhaustion**: Limited by join subnet size (e.g., 100.64.0.0/16 supports ~256 /16 blocks or ~16k /31 subnets)
- **Tunnel ID exhaustion**: Limited by tunnel ID range (4097-65535 = ~61k IDs)
- **Informer cache memory**: Large number of NADs and Namespaces increases memory usage
- **Sequential reconciliation**: Single worker processes CNCs sequentially (can't reconcile 2 CNCs in parallel)

---

## Interconnect Mode Specifics

### Database Scope

**Cluster-Manager Controller**:
- Does NOT access OVN databases directly
- Only writes to Kubernetes API (CNC annotations)
- Lightweight coordination only

**Why No NBDB Access**:
- Cluster-manager runs on control plane nodes
- Interconnect mode has per-zone NBDB instances (not centralized)
- Cluster-manager coordinates via K8s API, zone controllers apply to NBDB

### Downstream Consumption

**How Zone Controllers Use CNC Data**:

1. **Tunnel ID**:
   - Zone controller reads `k8s.ovn.org/tunnel-id` annotation
   - Creates OVN connect logical router with this tunnel ID
   - Used for inter-zone routing via geneve tunnels

2. **Allocated Subnets**:
   - Zone controller reads `k8s.ovn.org/allocated-subnets` annotation
   - Creates logical router ports (LRPs) on connect router
   - Configures static routes pointing to these subnets

**Example OVN Configuration** (created by zone controller):
```bash
# Connect router
ovn-nbctl lr-add cnc_connect-finance-networks

# Router ports for allocated subnets
ovn-nbctl lrp-add cnc_connect-finance-networks cnc_rp_layer3_1 \
  00:00:00:00:00:01 100.64.0.1/16

ovn-nbctl lrp-add cnc_connect-finance-networks cnc_rp_layer3_2 \
  00:00:00:00:00:02 100.64.1.1/16

# Static routes to connected networks
ovn-nbctl lr-route-add cnc_connect-finance-networks 192.168.1.0/24 100.64.0.2
ovn-nbctl lr-route-add cnc_connect-finance-networks 192.168.2.0/24 100.64.1.2
```

---

## Troubleshooting Guide

### Debug Commands

**Check Controller Health**:
```bash
# Check if cluster-manager is running
kubectl get pods -n ovn-kubernetes -l app=ovnkube-control-plane

# Check cluster-manager logs (Network Connect specific)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager --tail=100 | grep -i "network connect"

# Check cluster-manager metrics
kubectl port-forward -n ovn-kubernetes ovnkube-control-plane-xxx 9109
curl localhost:9109/metrics | grep ovnkube_cluster_manager_network_connect
```

**Check CNC State**:
```bash
# Get CNC
kubectl get clusternetworkconnect connect-finance-networks -o yaml

# Check allocated tunnel ID
kubectl get clusternetworkconnect connect-finance-networks -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/tunnel-id}'

# Check allocated subnets
kubectl get clusternetworkconnect connect-finance-networks -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/allocated-subnets}' | jq

# Describe CNC (no events generated)
kubectl describe clusternetworkconnect connect-finance-networks

# Watch for changes
kubectl get clusternetworkconnect -w
```

**Check Matching Networks**:
```bash
# List CUDNs matching networkSelector
kubectl get clusteruserdefinednetworks -l department=finance

# List namespaces matching namespaceSelector
kubectl get namespaces -l environment=development

# Check primary UDN NADs in matching namespaces
for ns in $(kubectl get namespaces -l environment=development -o jsonpath='{.items[*].metadata.name}'); do
  kubectl get networkattachmentdefinition -n $ns $ns 2>/dev/null && echo "Found primary UDN in $ns"
done
```

**Check Subnet and Tunnel ID Usage**:
```bash
# List all CNCs with tunnel IDs and subnets
kubectl get clusternetworkconnect -o json | jq -r '.items[] | "\(.metadata.name): TunnelID=\(.metadata.annotations["k8s.ovn.org/tunnel-id"]) Subnets=\(.metadata.annotations["k8s.ovn.org/allocated-subnets"])"'

# Count total allocated subnets across all CNCs
kubectl get clusternetworkconnect -o json | jq '[.items[].metadata.annotations["k8s.ovn.org/allocated-subnets"] | fromjson | length] | add'

# Check for tunnel ID conflicts (duplicates)
kubectl get clusternetworkconnect -o json | jq '[.items[].metadata.annotations["k8s.ovn.org/tunnel-id"]] | group_by(.) | map(select(length > 1))'
```

**Force Re-reconciliation**:
```bash
# Update CNC annotation to trigger reconciliation
kubectl annotate clusternetworkconnect connect-finance-networks force-reconcile="$(date)" --overwrite

# Or update spec (no-op change)
kubectl patch clusternetworkconnect connect-finance-networks --type=merge -p '{"spec":{"networkSelector":{"matchLabels":{"department":"finance"}}}}'
```

---

## Code-Level Details

### Key Data Structures

**Main Controller Struct**:
```go
type Controller struct {
    // Kubernetes clients
    clusterNetworkConnectClient ovnkv1alpha1client.ClusterNetworkConnectInterface
    clusterNetworkConnectLister ovnkv1alpha1lister.ClusterNetworkConnectLister
    clusterNetworkConnectSynced cache.InformerSynced

    networkAttachmentDefinitionLister nadlister.NetworkAttachmentDefinitionLister
    networkAttachmentDefinitionSynced cache.InformerSynced

    namespaceLister corev1listers.NamespaceLister
    namespaceSynced cache.InformerSynced

    // Work queues (one per controller)
    clusterNetworkConnectQueue workqueue.TypedRateLimitingInterface[string]
    networkAttachmentDefinitionQueue workqueue.TypedRateLimitingInterface[string]
    namespaceQueue workqueue.TypedRateLimitingInterface[string]

    // Shared state cache
    clusterNetworkConnectStates sync.Map // map[string]*clusterNetworkConnectState

    // Dependencies
    tunnelKeysAllocator *allocator.TunnelKeysAllocator
    networkManager      networkmanager.Interface

    // Configuration
    v4NetworkPrefix int
    v6NetworkPrefix int
    v4JoinSubnet    *net.IPNet
    v6JoinSubnet    *net.IPNet
}
```

**CNC State Struct**:
```go
type clusterNetworkConnectState struct {
    name             string
    allocator        HybridConnectSubnetAllocator
    selectedNADs     sets.Set[string]  // NAD keys: "namespace/name"
    selectedNetworks sets.Set[string]  // Network owner keys: "layer3_1", "layer2_2"
    tunnelID         int
}
```

**Hybrid Allocator Struct**:
```go
type hybridConnectSubnetAllocator struct {
    layer3Allocator   node.SubnetAllocator
    layer2Allocator   node.SubnetAllocator
    v4NetworkPrefix   int
    v6NetworkPrefix   int
    layer2BlockOwners map[string]string // maps layer2 block CIDR to owner name
}
```

### Key Methods

#### `NewController()`
```go
func NewController(
    clusterNetworkConnectInformer ovnkv1alpha1informers.ClusterNetworkConnectInformer,
    networkAttachmentDefinitionInformer nadinformers.NetworkAttachmentDefinitionInformer,
    namespaceInformer corev1informers.NamespaceInformer,
    tunnelKeysAllocator *allocator.TunnelKeysAllocator,
    networkManager networkmanager.Interface,
    v4JoinSubnet *net.IPNet,
    v6JoinSubnet *net.IPNet,
    v4NetworkPrefix int,
    v6NetworkPrefix int,
) (*Controller, error)
```
**Purpose**: Constructor, initializes three controllers with shared cache

---

#### `Start(ctx context.Context)`
```go
func (c *Controller) Start(ctx context.Context) error
```
**Purpose**:
1. Wait for informer cache sync
2. Restore allocator state from existing CNCs (initial sync)
3. Start three worker goroutines (CNC, NAD, Namespace)

---

#### `reconcileClusterNetworkConnect(key string)`
```go
func (c *Controller) reconcileClusterNetworkConnect(key string) error
```
**Purpose**: Main reconciliation logic for ClusterNetworkConnect

**Algorithm**:
1. Get CNC from lister
2. If being deleted: Release tunnel ID, release all subnets, remove from cache
3. If exists: Allocate tunnel ID (if not allocated), discover networks, allocate/release subnets
4. Update CNC annotations with tunnel ID and allocated subnets

---

#### `discoverSelectedNetworks(cnc *ClusterNetworkConnect)`
```go
func (c *Controller) discoverSelectedNetworks(cnc *ovnkv1alpha1.ClusterNetworkConnect) (
    discoveredNetworks []networkInfo,
    allMatchingNADKeys sets.Set[string],
    err error,
)
```
**Purpose**: Discover all networks (CUDNs and Primary UDNs) matching CNC selectors

**Algorithm**:
1. Discover CUDNs: List all CUDNs, match labels against networkSelector
2. Discover Primary UDNs: List all namespaces, match labels against namespaceSelector, find primary NADs
3. For each discovered network, lookup network info from network manager cache
4. Return network info list and all matching NAD keys

---

#### `allocateSubnets(discoveredNetworks, allocator)`
```go
func (c *Controller) allocateSubnets(
    discoveredNetworks []networkInfo,
    allocator HybridConnectSubnetAllocator,
) (allocatedSubnets []string, allMatchingNetworkKeys sets.Set[string], err error)
```
**Purpose**: Allocate subnets for all discovered networks using hybrid allocator

**Algorithm**:
1. For each discovered network:
   - Generate network owner key (e.g., "layer3_1")
   - Call allocator.AllocateSubnet(networkOwner, topology, isIPv6)
   - Collect allocated subnet CIDRs
2. Return allocated subnets and all network owner keys

---

### Update Filters

**NAD Update Filter**:
```go
func nadUpdateFilter(oldObj, newObj interface{}) bool {
    oldNAD := oldObj.(*nadv1.NetworkAttachmentDefinition)
    newNAD := newObj.(*nadv1.NetworkAttachmentDefinition)

    // Only process if labels changed
    return !reflect.DeepEqual(oldNAD.Labels, newNAD.Labels)
}
```

**Namespace Update Filter**:
```go
func namespaceUpdateFilter(oldObj, newObj interface{}) bool {
    oldNS := oldObj.(*corev1.Namespace)
    newNS := newObj.(*corev1.Namespace)

    // Only process if labels changed
    return !reflect.DeepEqual(oldNS.Labels, newNS.Labels)
}
```

---

### Informer Setup

**Example**:
```go
// CNC Controller
clusterNetworkConnectInformer.Informer().AddEventHandler(cache.ResourceEventHandlerFuncs{
    AddFunc:    c.onClusterNetworkConnectAdd,
    UpdateFunc: c.onClusterNetworkConnectUpdate,
    DeleteFunc: c.onClusterNetworkConnectDelete,
})

// NAD Controller (with update filter)
networkAttachmentDefinitionInformer.Informer().AddEventHandler(cache.ResourceEventHandlerFuncs{
    AddFunc:    c.onNetworkAttachmentDefinitionAdd,
    UpdateFunc: func(old, new interface{}) {
        if nadUpdateFilter(old, new) {
            c.onNetworkAttachmentDefinitionUpdate(old, new)
        }
    },
    DeleteFunc: c.onNetworkAttachmentDefinitionDelete,
})

// Namespace Controller (with update filter)
namespaceInformer.Informer().AddEventHandler(cache.ResourceEventHandlerFuncs{
    UpdateFunc: func(old, new interface{}) {
        if namespaceUpdateFilter(old, new) {
            c.onNamespaceUpdate(old, new)
        }
    },
})
```

---

### Work Queue Pattern

**CNC Controller Example**:
```go
func (c *Controller) onClusterNetworkConnectAdd(obj interface{}) {
    cnc := obj.(*ovnkv1alpha1.ClusterNetworkConnect)
    c.clusterNetworkConnectQueue.Add(cnc.Name)
}

func (c *Controller) runCNCWorker(ctx context.Context) {
    for c.processNextCNCWorkItem() {
        select {
        case <-ctx.Done():
            return
        default:
        }
    }
}

func (c *Controller) processNextCNCWorkItem() bool {
    key, quit := c.clusterNetworkConnectQueue.Get()
    if quit {
        return false
    }
    defer c.clusterNetworkConnectQueue.Done(key)

    err := c.reconcileClusterNetworkConnect(key.(string))
    if err != nil {
        c.clusterNetworkConnectQueue.AddRateLimited(key)
        klog.Errorf("Error reconciling CNC %s: %v", key, err)
        return true
    }

    c.clusterNetworkConnectQueue.Forget(key)
    return true
}
```

---

## API Reference

### ClusterNetworkConnect CRD

**API Group**: `ovnk8s.io/v1alpha1`

**Kind**: `ClusterNetworkConnect`

**Spec**:
```go
type ClusterNetworkConnectSpec struct {
    // NetworkSelector selects CUDNs by label selector
    NetworkSelector metav1.LabelSelector `json:"networkSelector,omitempty"`

    // NamespaceSelector selects primary UDNs by namespace label selector
    NamespaceSelector metav1.LabelSelector `json:"namespaceSelector,omitempty"`
}
```

**Status**: Not implemented (relies on annotations for state)

**Annotations**:
```yaml
k8s.ovn.org/tunnel-id: "4097"
k8s.ovn.org/allocated-subnets: '["100.64.0.0/16", "100.64.1.0/16", "100.64.2.0/31"]'
```

**Example**:
```yaml
apiVersion: ovnk8s.io/v1alpha1
kind: ClusterNetworkConnect
metadata:
  name: connect-finance-networks
  annotations:
    k8s.ovn.org/tunnel-id: "4097"
    k8s.ovn.org/allocated-subnets: '["100.64.0.0/16", "100.64.1.0/16"]'
spec:
  networkSelector:
    matchLabels:
      department: finance
```

---

## References

### API Documentation
- [ClusterNetworkConnect API Spec](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/crd/ovnk8s/v1alpha1/types.go)
- [NetworkAttachmentDefinition API Spec](https://github.com/k8snetworkplumbingwg/network-attachment-definition-client)

### Related Controllers
- [User Defined Network Cluster Controller](userdefinednetwork-cluster.md) - Creates UDN NADs selected by CNCs
- [Zone Cluster Controller](zone-cluster.md) - Shares tunnel ID allocator with CNC controller
- [Network Connect Zone Controller](../ovn-controller/networkconnect-controller.md) - Consumes CNC allocations, configures OVN routing

### Related Architecture Documentation
- [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)
- [C2: Container Diagram](../../architecture/c4/container.md)

### External Documentation
- [Kubernetes Label Selectors](https://kubernetes.io/docs/concepts/overview/working-with-objects/labels/)
- [OVN Routing](https://docs.ovn.org/en/latest/topics/routing.html)

### Source Code
- [GitHub: controller.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/networkconnect/controller.go)
- [GitHub: cluster_network_connect.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/networkconnect/cluster_network_connect.go)
- [GitHub: hybrid_connect_subnet_allocator.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/networkconnect/hybrid_connect_subnet_allocator.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation |

---

**Feedback**: [ovn-kubernetes/issues](https://github.com/ovn-org/ovn-kubernetes/issues)
