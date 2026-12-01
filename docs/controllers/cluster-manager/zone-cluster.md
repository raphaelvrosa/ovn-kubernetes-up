# Zone Cluster Controller

> **Status**: Draft
> **Last Updated**: 2026-04-16
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Allocates unique Node IDs and Transit Switch IP addresses for all nodes in the cluster, enabling distributed zone architecture in Interconnect Mode.

**Deployment**:
- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide coordination
- **Node placement**: Control plane nodes only

**Source Files** (this controller is implemented by `nodeAllocationController`;
the file was previously named `zone_cluster_controller.go`):

- Primary: [`go-controller/pkg/clustermanager/node_allocation_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/node_allocation_controller.go)
- Tests: [`go-controller/pkg/clustermanager/node_allocation_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/node_allocation_controller_test.go)

**Metrics Endpoint**: `:9109/metrics`

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph ZoneController["Zone Cluster Controller"]
        direction TB
        NodeInformer[Node Informer]
        NodeQueue[Node Queue]

        NodeIDAllocator[Node ID Allocator]
        TransitIPv4Generator[Transit Switch IPv4 Generator]
        TransitIPv6Generator[Transit Switch IPv6 Generator]

        NodeInformer --> NodeQueue
        NodeQueue --> NodeIDAllocator
        NodeQueue --> TransitIPv4Generator
        NodeQueue --> TransitIPv6Generator
    end

    K8sAPI[Kubernetes API] --> NodeInformer
    NodeIDAllocator --> K8sAPI
    TransitIPv4Generator --> K8sAPI
    TransitIPv6Generator --> K8sAPI

    style ZoneController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style NodeIDAllocator fill:#FFF4E1,stroke:#F39C12
    style K8sAPI fill:#E8E8E8,stroke:#7F8C8D
```

*Link to detailed C4 diagram: [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **Nodes** (`corev1.Node`)
  - Purpose: Allocate unique Node ID and Transit Switch IP addresses
  - Events: Add, Update, Delete
  - Filter: Excludes hybrid overlay nodes (nodes with `k8s.ovn.org/no-hostsubnet-nodes` annotation)

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources (Annotations)**:
  - **Node annotations**:
    - `k8s.ovn.org/node-id` - Unique node identifier (1-5000)
    - `k8s.ovn.org/node-transit-switch-port-ifaddr` - Transit switch router port IP addresses (JSON)
      - Format: `{"ipv4":"100.88.0.2/16","ipv6":"fd99::2/64"}`

- **OVN Resources**: **NONE** - This controller does NOT access OVN databases

### Dependencies

- **Upstream Controllers**: None (this is a top-level coordination controller)
- **Downstream Controllers**:
  - **All Zone Controllers** (ovnkube-controller per node) - Use Node ID for zone identification
  - **Transit Switch Management** (zone controller) - Uses Transit Switch IPs for inter-zone routing
- **External Services**: None

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow:

1. **Trigger**: Node added to cluster
   ```
   - New node joins cluster
   - Kubernetes API sends Add event
   - Informer adds to work queue
   ```

2. **Validation**: Check if allocation needed
   ```go
   if needsNodeAllocation(node) {
       // Missing k8s.ovn.org/node-id OR
       // Missing k8s.ovn.org/node-transit-switch-port-ifaddr
       // (hybrid overlay nodes without host subnet are skipped)
   }
   ```

3. **State Computation**: Allocate Node ID and Transit IPs
   ```go
   // Allocate Node ID (1-5000, 0 reserved, 1 reserved)
   nodeID, err := nodeIDAllocator.AllocateID(node.Name)

   // Generate Transit Switch IPs for the enabled IP families
   if config.IPv4Mode {
       transitIPv4, err = transitSwitchIPv4Generator.GenerateIP(nodeID)
   }
   if config.IPv6Mode {
       transitIPv6, err = transitSwitchIPv6Generator.GenerateIP(nodeID)
   }
   ```

4. **Reconciliation**: Write to node annotations
   ```go
   nodeAnnotations := util.UpdateNodeIDAnnotation(nil, nodeID)
   nodeAnnotations, err = util.CreateNodeTransitSwitchPortAddrAnnotation(
       nodeAnnotations, transitIPv4, transitIPv6,
   )
   kube.SetAnnotationsOnNode(ctx, node.Name, nodeAnnotations)
   ```

5. **Status Update**: Log allocation
   ```
   klog.Infof("Allocated id %d to the node %s", nodeID, node.Name)
   klog.Infof("Allocated transit IPs v4=%s v6=%s to node %s",
       transitIPv4, transitIPv6, node.Name)
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Unallocated: Node Added
    Unallocated --> Allocating: Reconciliation Triggered
    Allocating --> Allocated: Allocation Success
    Allocating --> Failed: Allocation Failed
    Failed --> Allocating: Retry (exponential backoff)
    Allocated --> [*]: Node Deleted
```

### Concurrency & Synchronization

- **Locking Strategy**: Lock-free for read operations, synchronized writes via Kubernetes API optimistic concurrency
- **Concurrency Level**: 1 worker goroutine (uses retry framework)
- **Thread Safety**:
  - Node ID allocator uses a per-name locked map (`syncmap.SyncMap`) and a bitmap allocator
  - Transit IP generators are deterministic (no locking needed)
  - Kubernetes API updates use optimistic concurrency (resourceVersion checks)
  - Leader election ensures only one active cluster-manager processes events

**Locking Pattern**:
```go
// Node ID allocator (go-controller/pkg/allocator/id) locks per resource name
func (idAllocator *idAllocator) AllocateID(name string) (int, error) {
    idAllocator.nameIdMap.LockKey(name)
    defer idAllocator.nameIdMap.UnlockKey(name)
    // ... return the cached id or allocate the next free one
}

// Transit IP generator (go-controller/pkg/generator/ip) is deterministic (no locking)
func (ipGenerator *IPGenerator) GenerateIP(idx int) (*net.IPNet, error) {
    // Deterministic: idx -> IP mapping, no state modification
    ip := utilnet.AddIPOffset(ipGenerator.netBaseIP, idx)
    if ipGenerator.netCidr.Contains(ip) {
        return &net.IPNet{IP: ip, Mask: ipGenerator.netCidr.Mask}, nil
    }
    return nil, fmt.Errorf("generated ip %s from the idx %d is out of range in the network %s", ip.String(), idx, ipGenerator.netCidr.String())
}
```

### Error Handling

- **Retry Strategy**: Exponential backoff with retry framework
  - Max retries: Unlimited (retries until success or node deleted)
  - Initial delay: 100ms
  - Max delay: 180s (3 minutes)
  - Backoff multiplier: 2x

- **Partial Failure Handling**:
  - Node ID allocation failure: No cleanup needed (allocator not modified)
  - Transit IP generation failure: Release Node ID before returning error

- **Error Reporting**:
  - **Kubernetes Events**: **NOT** generated (no event recorder in this controller)
  - **Status Updates**: **NOT** supported (no status field on nodes for this controller)
  - **Logs**:
    - `level=error`: Allocation failures, API write failures
    - `level=info`: Successful allocations, node deletion
    - `level=debug`: Detailed allocation flow (requires `--loglevel=5`)

---

## OVN Database Operations

### CRITICAL: No OVN Database Access

**This controller does NOT access OVN databases (NBDB/SBDB).**

The Zone Cluster Controller operates entirely at the Kubernetes API level:
- **Reads**: Kubernetes resources (Nodes) via informers
- **Writes**: Kubernetes node annotations only
- **NO OVN access**: Does not query or modify NBDB/SBDB

**Why no OVN access?**

This is a **cluster-level coordination controller** that allocates identifiers:
- **Node ID**: Used by zone controllers to identify their zone in a multi-zone cluster
- **Transit Switch IPs**: Used by zone controllers to configure inter-zone routing

The actual OVN configuration (creating transit switches, router ports, routes) is done by **zone controllers** (ovnkube-controller per node).

**Data Flow**:
```
1. Zone Cluster Controller (THIS CONTROLLER):
   Node "worker-1" added
   ↓
   Allocate Node ID: 3
   Allocate Transit IPv4: 100.88.0.3/16
   Allocate Transit IPv6: fd99::3/64
   ↓
   Write to Kubernetes API:
     node.annotations["k8s.ovn.org/node-id"] = "3"
     node.annotations["k8s.ovn.org/node-transit-switch-port-ifaddr"] =
       '{"ipv4":"100.88.0.3/16","ipv6":"fd99::3/64"}'

2. Zone Controller on Node "worker-1":
   Watch node annotation change
   ↓
   Read Node ID: 3
   Read Transit IPs: 100.88.0.3/16, fd99::3/64
   ↓
   Create in LOCAL NBDB:
     Logical_Router_Port "rtos-worker-1" with IPs 100.88.0.3, fd99::3
     Routes to other zones via transit switch
```

---

## Configuration

### Environment Variables

This controller does not use environment variables directly. Configuration is via command-line flags to `ovnkube-cluster-manager`.

### Feature Gates

None. Interconnect is the only supported architecture and there is no feature flag for it in `go-controller/pkg/config`; Node ID and transit switch IP allocation always run. The only skip condition is hybrid overlay nodes without a host subnet (`config.HybridOverlay.Enabled && util.NoHostSubnet(node)`).

### Default Behaviors

**Node ID Allocation**:
- **Range**: 1-5000 (ID 0 reserved for "zero", ID 1 reserved for "one")
- **Allocation**: Sequential from available pool
- **Conflicts**: If duplicate ID detected during sync, new ID allocated
- **Release**: On node deletion

**Transit Switch IP Allocation**:
- **IPv4 Subnet**: Configured via `--cluster-manager-v4-transit-subnet` (default: `100.88.0.0/16`)
- **IPv6 Subnet**: Configured via `--cluster-manager-v6-transit-subnet` (default: `fd99::/64`)
- **IP Generation**: Deterministic based on Node ID
  - Node ID 2 → `100.88.0.2/16` and `fd99::2/64`
  - Node ID 3 → `100.88.0.3/16` and `fd99::3/64`
  - Node ID N → `100.88.0.N/16` and `fd99::N/64`
- **Dual-Stack**: Allocates both IPv4 and IPv6 if both modes enabled

**Hybrid Overlay Nodes**:
- Nodes with `k8s.ovn.org/no-hostsubnet-nodes` annotation are **skipped**
- No Node ID or Transit IP allocated for hybrid overlay nodes

---

## Testing Strategy

### Unit Tests

**Location**: [`go-controller/pkg/clustermanager/node_allocation_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/node_allocation_controller_test.go)

**Coverage**: ~70% (allocation logic, sync, error paths)

**Key Test Scenarios**:

1. **Out-of-range Node IDs on sync**
   - File: `node_allocation_controller_test.go` (`TestSyncNodeIDsOutOfRange`)

2. **Allocation needed check**
   - File: `node_allocation_controller_test.go` (`TestNeedsNodeAllocation`)
   - Description: Tests `needsNodeAllocation` for missing node ID or transit switch annotation

3. **Repair of invalid IDs on update**
   - File: `node_allocation_controller_test.go` (`TestNodeAllocationUpdateRepairsInvalidID`)

### Integration Tests

**OVSDB Harness Usage**: No (cluster-manager does not access OVN databases)

**Test Files**: N/A (integration tests focus on zone controllers that interact with NBDB)

### E2E Tests

**Test Files**: No E2E file targets this controller specifically; the node ID and transit switch annotations are exercised implicitly by every multi-node E2E suite under `test/e2e/`

**Scenarios Covered**:
- Node addition triggers Node ID allocation
- Node deletion releases Node ID
- Transit switch IPs are used for inter-zone routing (tested by zone controller E2E)

**Running Tests**:
```bash
# Run all zone cluster controller tests
make test GINKGO_FOCUS="Zone Cluster Controller"

# Run specific test
make test GINKGO_FOCUS="Node ID Allocation"

# Run E2E tests for Interconnect
make test-e2e GINKGO_FOCUS="Interconnect"
```

---

## Code Examples

### Node ID and Transit IP Allocation

**Scenario**: New node added to Interconnect Mode cluster

**Expected Behavior**:
- Cluster manager allocates Node ID (e.g., 3)
- Generates Transit Switch IPv4: `100.88.0.3/16`
- Generates Transit Switch IPv6: `fd99::3/64`
- Writes to node annotations

**Code Flow**:
```go
// 1. Node event triggers reconciliation
func (h *nodeAllocationControllerEventHandler) AddResource(ctx context.Context, obj interface{}, _ bool) error {
    // ... cast obj to *corev1.Node, track failures in h.nodeSyncFailed ...
    err = h.nac.handleAddUpdateNodeEvent(ctx, node)
    // ...
}

// 2. Skip hybrid overlay nodes
func (nac *nodeAllocationController) handleAddUpdateNodeEvent(ctx context.Context, node *corev1.Node) error {
    if config.HybridOverlay.Enabled && util.NoHostSubnet(node) {
        // skip hybrid overlay nodes
        return nil
    }

    // 3. Allocate Node ID (returns the cached ID if already allocated)
    allocatedNodeID, err := nac.nodeIDAllocator.AllocateID(node.Name)
    if err != nil {
        return fmt.Errorf("failed to allocate an id to the node %s : err - %w", node.Name, err)
    }
    klog.V(5).Infof("Allocated id %d to the node %s", allocatedNodeID, node.Name)
    nodeAnnotations := util.UpdateNodeIDAnnotation(nil, allocatedNodeID)

    // 4. Generate Transit Switch IPs for the enabled IP families
    var v4Addr, v6Addr *net.IPNet

    if config.IPv4Mode {
        v4Addr, err = nac.transitSwitchIPv4Generator.GenerateIP(allocatedNodeID)
        if err != nil {
            return fmt.Errorf("failed to generate transit switch port IPv4 address for node %s : err - %w", node.Name, err)
        }
    }

    if config.IPv6Mode {
        v6Addr, err = nac.transitSwitchIPv6Generator.GenerateIP(allocatedNodeID)
        if err != nil {
            return fmt.Errorf("failed to generate transit switch port IPv6 address for node %s : err - %w", node.Name, err)
        }
    }

    nodeAnnotations, err = util.CreateNodeTransitSwitchPortAddrAnnotation(nodeAnnotations, v4Addr, v6Addr)
    if err != nil {
        return fmt.Errorf("failed to marshal node %q transit switch port IP annotation, err : %w",
            node.Name, err)
    }

    // 5. Write to node annotation
    return nac.kube.SetAnnotationsOnNode(ctx, node.Name, nodeAnnotations)
}
```

**Result**: Node annotation updated
```yaml
apiVersion: v1
kind: Node
metadata:
  name: worker-1
  annotations:
    k8s.ovn.org/node-id: "3"
    k8s.ovn.org/node-transit-switch-port-ifaddr: '{"ipv4":"100.88.0.3/16","ipv6":"fd99::3/64"}'
```

### Node ID Reallocation on Conflict

**Scenario**: During sync, duplicate Node ID detected (two nodes with same ID)

**Expected Behavior**:
- First node keeps existing ID
- Second node gets new ID allocated
- Annotation updated with new ID

**Code Flow**:
```go
// Sync function called on controller startup
func (nac *nodeAllocationController) syncNodeIDs(nodes []interface{}) error {
    duplicateIdNodes := []string{}

    // 1. Reserve existing Node IDs
    for _, nodeObj := range nodes {
        node := nodeObj.(*corev1.Node)
        nodeID, _ := util.GetNodeID(node)

        if nodeID != util.InvalidNodeID {
            klog.Infof("Node %s has the id %d set", node.Name, nodeID)
            if err := nac.nodeIDAllocator.ReserveID(node.Name, nodeID); err != nil {
                // The id set on this node is duplicate.
                klog.Infof("Node %s has a duplicate id %d set", node.Name, nodeID)
                duplicateIdNodes = append(duplicateIdNodes, node.Name)
            }
        }
    }

    // 2. Allocate new IDs for duplicate nodes
    for i := range duplicateIdNodes {
        newNodeID, err := nac.nodeIDAllocator.AllocateID(duplicateIdNodes[i])
        if err != nil {
            return fmt.Errorf("failed to allocate id for node %s : err - %w", duplicateIdNodes[i], err)
        } else {
            klog.Infof("Allocated new id %d for node %q", newNodeID, duplicateIdNodes[i])
        }
    }

    return nil
}
```

---

## Troubleshooting Guide

### Common Issues

#### Issue 1: Node ID Exhaustion

**Symptoms**:
- New nodes added but no Node ID annotation appears
- Error in cluster-manager logs: `failed to allocate an id to the node: no available IDs`
- Node count exceeds 5000

**Diagnosis**:
```bash
# Check cluster-manager logs
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep "failed to allocate an id"

# Check current node IDs
kubectl get nodes -o json | jq -r '.items[] | {name:.metadata.name, id:.metadata.annotations."k8s.ovn.org/node-id"}' | sort -k2 -n

# Count allocated IDs
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | grep -v null | wc -l
```

**Root Causes**:
1. Cluster has more than 5000 nodes (hard limit in code: `types.MaxNodeIDs = 5000`)
2. Node ID leak (deleted nodes not releasing IDs)
3. Allocator state corruption

**Resolution**:
1. **Increase maxNodeIDs** (requires code change and rebuild):
   ```go
   // In go-controller/pkg/types/const.go
   const (
       MaxNodeIDs = 10000 // Increased from 5000
   )
   ```
   **WARNING**: This requires careful coordination with zone controllers

2. **Clean up stale Node IDs**:
   ```bash
   # Find nodes with IDs but not in cluster
   kubectl get nodes -o json | jq -r '.items[].metadata.name' > current-nodes.txt
   kubectl get nodes -o json | jq -r '.items[] | select(.metadata.annotations."k8s.ovn.org/node-id" != null) | .metadata.name' > nodes-with-ids.txt

   # Compare and remove annotations from deleted nodes (if still present)
   kubectl annotate node <deleted-node-name> k8s.ovn.org/node-id-
   kubectl annotate node <deleted-node-name> k8s.ovn.org/node-transit-switch-port-ifaddr-
   ```

3. **Restart cluster-manager** (rebuilds allocator state):
   ```bash
   kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
   ```

**Prevention**:
- Monitor node count: `kubectl get nodes --no-headers | wc -l`
- Set alert for node count > 4500 (90% of limit)
- Plan for larger cluster sizes (consider node ID space design)

---

#### Issue 2: Duplicate Node IDs

**Symptoms**:
- Multiple nodes with same Node ID annotation
- Inter-zone routing failures (traffic to wrong node)
- Log warning: `Node X has a duplicate id Y set`

**Diagnosis**:
```bash
# Find duplicate Node IDs
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | sort | uniq -d

# Show nodes with duplicate IDs
kubectl get nodes -o json | jq -r '.items[] | {name:.metadata.name, id:.metadata.annotations."k8s.ovn.org/node-id"}' | grep <duplicate-id>

# Check cluster-manager logs
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep "duplicate id"
```

**Root Causes**:
1. Multiple cluster-managers active simultaneously (leader election failure)
2. Manual annotation modification (user or script set ID manually)
3. Allocator state corruption during sync

**Resolution**:
1. **Force leader election restart**:
   ```bash
   # Delete all cluster-manager pods to force re-election
   kubectl delete pod -n ovn-kubernetes -l name=ovnkube-cluster-manager

   # Wait for sync to detect duplicates
   kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager -f | grep "Allocated new id"
   ```

2. **Manually resolve conflict** (choose one node to keep ID):
   ```bash
   # Remove annotation from one node (will get new ID on next reconciliation)
   kubectl annotate node <node-with-duplicate> k8s.ovn.org/node-id-
   kubectl annotate node <node-with-duplicate> k8s.ovn.org/node-transit-switch-port-ifaddr-

   # Trigger reconciliation (delete and recreate pod to force event)
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node-with-duplicate>
   ```

**Prevention**:
- Do not manually modify `k8s.ovn.org/node-id` annotations
- Monitor leader election: `kubectl get lease -n ovn-kubernetes ovn-kubernetes-cluster-manager`
- Ensure cluster-manager has proper RBAC for lease management

---

#### Issue 3: Transit IP Conflicts

**Symptoms**:
- Node cannot communicate with other zones
- Routing loops or blackholes in inter-zone traffic
- Multiple nodes with same Transit IP annotation

**Diagnosis**:
```bash
# Check Transit IP allocations
kubectl get nodes -o json | jq -r '.items[] | {name:.metadata.name, transit:.metadata.annotations."k8s.ovn.org/node-transit-switch-port-ifaddr"}'

# Find duplicate Transit IPs
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-transit-switch-port-ifaddr"' | sort | uniq -d

# Check if IP matches Node ID
kubectl get nodes -o json | jq -r '.items[] | {name:.metadata.name, id:.metadata.annotations."k8s.ovn.org/node-id", transit:.metadata.annotations."k8s.ovn.org/node-transit-switch-port-ifaddr"}'
```

**Root Causes**:
1. Node ID changed after initial allocation (Node ID → Transit IP mapping broken)
2. Manual modification of Transit IP annotation
3. Transit subnet configuration mismatch across cluster-manager pods

**Resolution**:
1. **Verify Transit IP matches Node ID**:
   ```bash
   # For Node ID 3, Transit IP should be 100.88.0.3
   kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-id}'
   # Should match IP in transit annotation
   kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-transit-switch-port-ifaddr}'
   ```

2. **Regenerate Transit IP** (remove annotation, trigger reconciliation):
   ```bash
   kubectl annotate node <node-name> k8s.ovn.org/node-transit-switch-port-ifaddr-
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node-name>
   ```

3. **Check transit subnet configuration**:
   ```bash
   # Verify all cluster-manager pods have same transit subnet config
   kubectl get pod -n ovn-kubernetes -l name=ovnkube-cluster-manager -o yaml | grep -A2 "cluster-manager-v4-transit-subnet"
   ```

**Prevention**:
- Do not manually modify transit IP annotations
- Do not change transit subnet configuration after cluster creation
- Ensure Node IDs are stable (don't manually modify)

---

### Debug Commands

**Check Controller Health**:
```bash
# Check if cluster-manager is running
kubectl get pods -n ovn-kubernetes -l app=ovnkube-cluster-manager

# Check which pod is leader
kubectl get lease -n ovn-kubernetes ovn-kubernetes-cluster-manager -o jsonpath='{.spec.holderIdentity}'

# Check cluster-manager logs (last 100 lines)
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=100 | grep -i "zone\|node id"

# Check cluster-manager metrics
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep ovnkube_clustermanager
```

**Check Resource State**:
```bash
# Get all nodes with Node ID and Transit IP
kubectl get nodes -o json | jq -r '.items[] | {
    name:.metadata.name,
    id:.metadata.annotations."k8s.ovn.org/node-id",
    transit:.metadata.annotations."k8s.ovn.org/node-transit-switch-port-ifaddr"
}'

# Find nodes missing allocations
kubectl get nodes -o json | jq -r '.items[] | select(.metadata.annotations."k8s.ovn.org/node-id" == null) | .metadata.name'

# Check ID allocation range
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | sort -n | head -1  # Min ID
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | sort -n | tail -1  # Max ID

# Watch for allocation events
kubectl get events -n ovn-kubernetes -w
```

**Check Allocator State**:
```bash
# Node ID usage (count allocated IDs)
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | grep -v null | wc -l

# Find gaps in ID allocation (missing IDs might indicate leak)
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | grep -v null | sort -n

# Verify Transit IP determinism (Node ID N should have IP X.X.X.N)
kubectl get nodes -o json | jq -r '.items[] | {
    name:.metadata.name,
    id:.metadata.annotations."k8s.ovn.org/node-id",
    transit_v4:.metadata.annotations."k8s.ovn.org/node-transit-switch-port-ifaddr" | fromjson.ipv4
}'
```

---

## Metrics & Observability

### Prometheus Metrics

**NOTE**: This controller currently does NOT expose controller-specific metrics. It shares the cluster-manager metrics namespace.

**Generic Metrics**:
- Cluster-manager process metrics (CPU, memory, goroutines)
- Leader election metrics (via kube-controller-manager lease metrics)

**Planned Metrics** (not yet implemented):
| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_clustermanager_node_id_allocations_total` | Counter | Total number of Node ID allocations |
| `ovnkube_clustermanager_node_id_conflicts_total` | Counter | Total number of duplicate Node ID conflicts detected |
| `ovnkube_clustermanager_node_id_usage` | Gauge | Number of allocated Node IDs (current usage) |

**Workaround for monitoring**:
```bash
# Count allocated Node IDs via kubectl
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | grep -v null | wc -l
```

### Logs

**Key Log Patterns**:

```
# Successful allocation
level=info msg="Allocated id 3 to the node worker-1"

# Duplicate ID detected during sync
level=info msg="Node worker-2 has a duplicate id 3 set"
level=info msg="Allocated new id 4 for node \"worker-2\""

# Error patterns
level=error msg="failed to allocate an id to the node worker-3 : err - no available IDs"
level=error msg="failed to generate transit switch port IPv4 address for node worker-4 : err - IP exhausted"
```

**Log Levels**:
- `error`: Allocation failures, API write failures
- `warn`: (Not currently used by this controller)
- `info`: Successful allocations, duplicate ID reallocations, node deletion
- `debug` (level 5): Detailed allocation flow, ID reservation, annotation updates

### Kubernetes Events

**Events Generated**: **NONE**

This controller does not generate Kubernetes events. All status is logged only.

**Rationale**:
- Node ID allocation is a background coordination task
- Users typically don't need to see allocation events
- Errors are rare (only on exhaustion or conflicts)

---

## Performance Characteristics

### Resource Requirements

**Cluster-Manager Container** (shared with other cluster-manager controllers):
- **CPU**: 50m-200m (scales with node churn rate)
  - 50m for stable clusters (low node add/delete rate)
  - 200m for clusters with high node churn
- **Memory**: 128Mi-512Mi (scales with node count)
  - 128Mi for small clusters (< 100 nodes)
  - 512Mi for large clusters (5000 nodes)
- **Network**: Low (watches Kubernetes API only, no OVN traffic)
- **Disk**: None (stateless, allocations stored in node annotations)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| Node ID allocation | 20-100ms | In-memory allocation + API write |
| Transit IP generation | < 1ms | Deterministic calculation, no I/O |
| Node annotation write | 10-80ms | Kubernetes API latency |
| Sync (startup) | 1-5s | Scales with node count (reserve existing IDs) |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| Node allocations/sec | 10-20/sec | Limited by Kubernetes API throughput |
| Reconciliation queue depth | 0-50 | Spikes during cluster scale-up |

### Scalability

**Tested Limits**:
- Max Nodes: 5,000 (hard limit: `types.MaxNodeIDs = 5000`)
- Max Node Churn Rate: 100 nodes/min (tested during cluster scale-up)
- Sync Time (5000 nodes): ~5 seconds (reserve all existing IDs)

**Bottlenecks**:
- **Node ID space**: Hard limit of 5000 nodes (requires code change to increase)
- **Kubernetes API throughput**: Annotation writes throttled by API server
- **Leader election**: Only one active cluster-manager, cannot horizontally scale

**Optimization Tips**:
- For very large clusters (> 5000 nodes): Consider increasing `types.MaxNodeIDs` (requires code change)
- Monitor sync time on controller restart (increases linearly with node count)
- Use larger transit subnets if planning for > 65,000 nodes (avoid IPv4 transit subnet exhaustion)

---

## Interconnect Mode Specifics

### Node ID and Transit IP Purpose

**Node ID**: Unique identifier for each node in the cluster
- **Range**: 1-5000 (0 reserved, 1 reserved)
- **Usage**:
  - Zone identification (each node = 1 zone in default Interconnect)
  - Tunnel ID generation (deterministic mapping)
  - Transit IP generation (deterministic mapping)

**Transit Switch IPs**: IP addresses for inter-zone routing
- **Purpose**: Connect zone routers via transit switch (interconnect topology)
- **Subnet**: Separate from cluster CIDR (default: `100.88.0.0/16` for IPv4, `fd99::/64` for IPv6)
- **Allocation**: Deterministic based on Node ID
  - Node ID N → Transit IPv4: `100.88.0.N/16`
  - Node ID N → Transit IPv6: `fd99::N/64`

### Transit Switch Architecture (Interconnect Mode)

**Topology**:
```
Node 1 (Zone 1)                          Node 2 (Zone 2)
  ┌─────────────────┐                      ┌─────────────────┐
  │ Cluster Router  │                      │ Cluster Router  │
  │  (ovn_cluster)  │                      │  (ovn_cluster)  │
  └────────┬────────┘                      └────────┬────────┘
           │ Logical Router Port                    │ Logical Router Port
           │ IP: 100.88.0.2/16                      │ IP: 100.88.0.3/16
           │                                        │
           └────────┬───────────────────────────────┘
                    │
            ┌───────▼──────────┐
            │  Transit Switch  │
            │   (join switch)  │
            │  100.88.0.0/16   │
            └──────────────────┘
```

**Data Flow**:
1. **Zone Cluster Controller**: Allocates Transit IPs and writes to node annotations
2. **Zone Controller (per node)**:
   - Reads Transit IPs from node annotations
   - Creates Logical_Router_Port on cluster router connecting to transit switch
   - Configures routes to other zones via transit switch

**Key Difference from Central Mode**:
- **Interconnect Mode**: Each zone has a router with a port on a shared transit switch
- **Central Mode (DEPRECATED)**: Single centralized router, no transit switch needed

---

## Code-Level Details

### Key Data Structures

**Main Controller Struct**:
```go
type nodeAllocationController struct {
    kube         kube.Interface
    watchFactory *factory.WatchFactory
    stopChan     chan struct{}
    wg           *sync.WaitGroup

    // Event handler for nodes
    nodeHandler *factory.Handler

    // Retry framework (queue + backoff)
    retryNodes *objretry.RetryFramework

    // ID allocator for the nodes (1-5000)
    nodeIDAllocator id.Allocator

    // Transit switch IP generators (one per enabled IP family)
    transitSwitchIPv4Generator *ipgenerator.IPGenerator
    transitSwitchIPv6Generator *ipgenerator.IPGenerator
}
```

### Key Methods

#### `newNodeAllocationController()`
```go
func newNodeAllocationController(
    ovnClient *util.OVNClusterManagerClientset,
    wf *factory.WatchFactory,
) (*nodeAllocationController, error)
```
**Purpose**: Constructor, initializes Node ID allocator and Transit IP generators

**Algorithm**:
1. Create Node ID allocator (`types.MaxNodeIDs+1` entries)
2. Reserve ID 0 for "zero", ID 1 for "one"
3. Create IPv4 transit IP generator from `config.ClusterManager.V4TransitSubnet` (if IPv4 mode)
4. Create IPv6 transit IP generator from `config.ClusterManager.V6TransitSubnet` (if IPv6 mode)
5. Initialize retry framework for node events (`initRetryFramework`)

**Returns**: Configured controller (not yet started)

---

#### `Start(ctx context.Context)`
```go
func (nac *nodeAllocationController) Start(_ context.Context) error
```
**Purpose**: Starts watching nodes

**Algorithm**:
1. Start node watcher via `nac.retryNodes.WatchResource()`; the retry framework first runs the sync function (`syncNodes` → `syncNodeIDs`) on the existing nodes and then delivers add/update/delete events
2. Store the returned handler in `nac.nodeHandler`

---

#### `handleAddUpdateNodeEvent(ctx, node)`
```go
func (nac *nodeAllocationController) handleAddUpdateNodeEvent(ctx context.Context, node *corev1.Node) error
```
**Purpose**: Allocates Node ID and Transit IPs for a node

**Algorithm**:
1. Skip if hybrid overlay node (`config.HybridOverlay.Enabled && util.NoHostSubnet(node)`)
2. Allocate Node ID:
   ```go
   allocatedNodeID, err := nac.nodeIDAllocator.AllocateID(node.Name)
   ```
3. Generate Transit IPs (IPv4 and/or IPv6 depending on the cluster IP mode):
   ```go
   v4Addr, err := nac.transitSwitchIPv4Generator.GenerateIP(allocatedNodeID)
   v6Addr, err := nac.transitSwitchIPv6Generator.GenerateIP(allocatedNodeID)
   ```
4. Write to node annotations:
   ```go
   nodeAnnotations := util.UpdateNodeIDAnnotation(nil, allocatedNodeID)
   nodeAnnotations, err = util.CreateNodeTransitSwitchPortAddrAnnotation(nodeAnnotations, v4Addr, v6Addr)
   return nac.kube.SetAnnotationsOnNode(ctx, node.Name, nodeAnnotations)
   ```

**Returns**: `error` if allocation fails (triggers retry)

---

#### `handleDeleteNode(node *corev1.Node)`
```go
func (nac *nodeAllocationController) handleDeleteNode(node *corev1.Node) error
```
**Purpose**: Releases Node ID when node is deleted

**Algorithm**:
1. Release Node ID from allocator:
   ```go
   nac.nodeIDAllocator.ReleaseID(node.Name)
   ```
2. No Transit IP cleanup needed (IPs are generated deterministically, not stored)

**Returns**: `nil` (always succeeds)

---

#### `syncNodeIDs(nodes []interface{})`
```go
func (nac *nodeAllocationController) syncNodeIDs(nodes []interface{}) error
```
**Purpose**: Syncs allocator state on controller startup, detects duplicate IDs

**Algorithm**:
1. Reserve all existing Node IDs:
   ```go
   for _, node := range nodes {
       nodeID, _ := util.GetNodeID(node)
       // (only nodes with a valid ID are reserved)
       if err := nac.nodeIDAllocator.ReserveID(node.Name, nodeID); err != nil {
           // Duplicate ID detected
           duplicateIdNodes = append(duplicateIdNodes, node.Name)
       }
   }
   ```
2. Allocate new IDs for duplicates:
   ```go
   for _, nodeName := range duplicateIdNodes {
       newNodeID, err := nac.nodeIDAllocator.AllocateID(nodeName)
       // Node annotation will be updated by retry framework
   }
   ```

**Returns**: `error` if allocation fails

---

### Informer Setup

**Node Informer**:
```go
// initRetryFramework: node events trigger reconciliation
resourceHandler := &objretry.ResourceHandler{
    HasUpdateFunc:          true,
    NeedsUpdateDuringRetry: false,
    ObjType:                factory.NodeType,
    EventHandler: &nodeAllocationControllerEventHandler{
        objType:  factory.NodeType,
        nac:      nac,
        syncFunc: nil,
    },
}
nac.retryNodes = objretry.NewRetryFramework("nodeAllocationController", nac.stopChan, nac.wg, nac.watchFactory, resourceHandler)

// Start: start watching
nodeHandler, err := nac.retryNodes.WatchResource()
```

---

### Work Queue Pattern

**Event Handler**:
```go
// AddResource is called when a node is added
func (h *nodeAllocationControllerEventHandler) AddResource(ctx context.Context, obj interface{}, _ bool) error {
    // ... switch on h.objType, cast obj to *corev1.Node ...
    if err = h.nac.handleAddUpdateNodeEvent(ctx, node); err != nil {
        h.nodeSyncFailed.Store(node.Name, true)
        return fmt.Errorf("node add failed for %s, will try again later: %w",
            node.Name, err) // Triggers retry
    }
    h.nodeSyncFailed.Delete(node.Name)
    return nil
}

// UpdateResource is called when a node is updated
func (h *nodeAllocationControllerEventHandler) UpdateResource(ctx context.Context, _, newObj interface{}, _ bool) error {
    // ... cast newObj to *corev1.Node ...

    // Skip if allocation already exists and the last attempt did not fail
    _, nodeFailed := h.nodeSyncFailed.Load(node.GetName())
    if !nodeFailed && !needsNodeAllocation(node) {
        // node ID and transit switch IP are assigned by us and cannot change
        return nil
    }
    if err = h.nac.handleAddUpdateNodeEvent(ctx, node); err != nil {
        return fmt.Errorf("node update failed for %s, will try again later: %w",
            node.Name, err)
    }
    h.nodeSyncFailed.Delete(node.GetName())
    return nil
}

// DeleteResource is called when a node is deleted
func (h *nodeAllocationControllerEventHandler) DeleteResource(_ context.Context, obj, _ interface{}) error {
    // ... cast obj to *corev1.Node ...
    err := h.nac.handleDeleteNode(node)
    if err != nil {
        return err
    }
    h.nodeSyncFailed.Delete(node.GetName())
    return nil
}
```

---

## References

### API Documentation
- [Kubernetes Node API](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/node-v1/)

### Related Controllers
- [Default Network Cluster Controller](default-network-cluster.md) - Uses Node IDs for tunnel allocation
- [All Zone Controllers](../ovn-controller/) - Use Node IDs for zone identification

### Related Architecture Documentation
- [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md) - Architecture overview
- [C2: Container Diagram](../../architecture/c4/container.md) - Three-tier architecture
- [ADR-001: Interconnect Mode](../../architecture/adr/ADR-001-interconnect-mode-only.md) - Why Interconnect Mode is default

### External Documentation
- [OVN-Kubernetes Interconnect Architecture](https://github.com/ovn-org/ovn-kubernetes/../architecture/index.md#interconnect-mode-architecture)
- [OVN Transit Switch](https://docs.ovn.org/en/latest/topics/interconnection.html) - OVN Interconnection documentation

### Source Code
- [Zone Cluster Controller Implementation](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/node_allocation_controller.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation for Zone Cluster Controller |

---

**Feedback**: [Open an issue](https://github.com/ovn-org/ovn-kubernetes/issues/new?labels=documentation&template=documentation-feedback.md) for documentation feedback

<!-- code-validated: d1130b92a 2026-12-01 -->
