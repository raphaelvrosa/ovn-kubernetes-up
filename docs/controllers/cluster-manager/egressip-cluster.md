---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# EgressIP Cluster Controller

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

**Purpose**: Manages cluster-wide Egress IP assignment to egress-capable nodes, including node selection, health monitoring, and cloud provider integration for secondary IP allocation.

**Deployment**:
- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide coordination
- **Node placement**: Control plane nodes only

**Source Files**:
- Primary: [`go-controller/pkg/clustermanager/egressip_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressip_controller.go)
- Event Handler: [`go-controller/pkg/clustermanager/egressip_event_handler.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressip_event_handler.go)
- Tests: [`go-controller/pkg/clustermanager/egressip_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressip_controller_test.go)

**Metrics Endpoint**: `:9109/metrics`

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph EgressIPController["EgressIP Cluster Controller"]
        direction TB
        NodeInformer[Egress Node Informer]
        EgressIPInformer[EgressIP Informer]
        CloudIPInformer[CloudPrivateIPConfig Informer]

        NodeQueue[Node Queue]
        EgressIPQueue[EgressIP Queue]
        CloudIPQueue[Cloud IP Queue]

        NodeAllocator[Node Allocator Cache]
        HealthChecker[Reachability Checker]
        CloudIntegration[Cloud Integration]

        NodeInformer --> NodeQueue
        EgressIPInformer --> EgressIPQueue
        CloudIPInformer --> CloudIPQueue

        NodeQueue --> NodeAllocator
        EgressIPQueue --> NodeAllocator
        CloudIPQueue --> CloudIntegration

        HealthChecker --> NodeAllocator
    end

    K8sAPI[Kubernetes API] --> NodeInformer
    K8sAPI --> EgressIPInformer
    K8sAPI --> CloudIPInformer

    NodeAllocator --> K8sAPI
    CloudIntegration --> K8sAPI

    style EgressIPController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style NodeAllocator fill:#FFF4E1,stroke:#F39C12
    style HealthChecker fill:#FFF4E1,stroke:#F39C12
    style CloudIntegration fill:#E8F8F5,stroke:#16A085
    style K8sAPI fill:#E8E8E8,stroke:#7F8C8D
```

*Link to detailed C4 diagram: [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **Egress Nodes** (`corev1.Node` with `k8s.ovn.org/egress-assignable` label)
  - Purpose: Track nodes eligible for EgressIP assignment
  - Events: Add, Update, Delete
  - Filter: Nodes with egress-assignable label, excludes hybrid overlay nodes

- **EgressIP** (`k8s.ovn.org/v1.EgressIP`)
  - Purpose: Manage EgressIP assignments to nodes
  - Events: Add, Update, Delete
  - Filter: All EgressIP objects

- **CloudPrivateIPConfig** (`cloud.network.openshift.io/v1.CloudPrivateIPConfig`) - **Cloud platforms only**
  - Purpose: Track cloud secondary IP assignments (AWS, Azure, GCP)
  - Events: Add, Update, Delete
  - Filter: All CloudPrivateIPConfig objects

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **EgressIP Status** (`.status.items[]`):
    - `node` - Node name assigned to EgressIP
    - `egressIP` - IP address assigned
  - **CloudPrivateIPConfig** (cloud platforms only):
    - Creates secondary IP allocation requests
    - Updates node assignments
    - Deletes unused allocations

- **OVN Resources**: **NONE** - This controller does NOT access OVN databases

### Dependencies

- **Upstream Controllers**: None (top-level coordination)
- **Downstream Controllers**:
  - **EgressIP Zone Controller** (per-node) - Reads EgressIP status, creates SNAT rules in local NBDB
  - **EgressIP Node Controller** (per-node) - Configures local network interfaces for EgressIP
- **External Services**:
  - **Cloud Provider APIs** (via CloudPrivateIPConfig CRD) - AWS, Azure, GCP for secondary IP allocation
  - **Node Health Endpoints** - TCP port 9 or gRPC health check port

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow:

1. **Trigger**: EgressIP object created/updated, or egress node added/removed/unhealthy
   ```
   - EgressIP created with spec.egressIPs = ["192.168.1.100"]
   - OR Node labeled with k8s.ovn.org/egress-assignable
   - OR Node becomes unreachable (health check failure)
   ```

2. **Validation**: Check assignment eligibility
   ```go
   // For each EgressIP spec IP:
   - Validate IP format
   - Check if IP is already assigned
   - Find nodes that can host this IP (label, ready, reachable, capacity)
   ```

3. **State Computation**: Determine desired assignments
   ```go
   // Node selection algorithm:
   1. Get all egress-assignable nodes (labeled + ready + reachable)
   2. Filter nodes that can host IP (based on egress IP config)
   3. Sort nodes by allocation count (least-loaded first)
   4. Assign IP to least-loaded node
   5. Update EgressIP status with assignment
   ```

4. **Reconciliation**: Apply assignments
   ```go
   // For cloud platforms:
   - Create/Update CloudPrivateIPConfig (assigns secondary IP to node)
   - Wait for cloud controller to apply change

   // For all platforms:
   - Update EgressIP.Status.Items with {Node: "worker-1", EgressIP: "192.168.1.100"}
   - Remove stale assignments (moved/deleted IPs)
   ```

5. **Status Update**: Report assignment status
   ```
   - Update EgressIP status (assigned IPs per node)
   - Generate Kubernetes events (assignment failures, cloud errors)
   - Update metrics (allocation count, unreachable nodes)
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Unassigned: EgressIP Created
    Unassigned --> Assigning: Node Available
    Assigning --> Assigned: Assignment Success
    Assigning --> Failed: No Eligible Nodes
    Failed --> Assigning: Node Becomes Available
    Assigned --> Reassigning: Node Unhealthy
    Reassigning --> Assigned: Reassignment Success
    Assigned --> [*]: EgressIP Deleted
```

### Concurrency & Synchronization

- **Locking Strategy**: Multiple mutexes for different subsystems
  - `egressIPAssignmentMutex`: Protects EgressIP status writes
  - `nodeAllocator.Mutex`: Protects node allocator cache
  - `pendingCloudPrivateIPConfigsMutex`: Protects cloud operation cache
- **Concurrency Level**:
  - 3 worker goroutines (1 per resource type: nodes, EgressIPs, cloud configs)
  - 1 health checker goroutine (periodic reachability checks)
- **Thread Safety**:
  - All cache access protected by mutexes
  - Kubernetes API updates use optimistic concurrency (resourceVersion checks)
  - Leader election ensures only one active cluster-manager

**Locking Pattern**:
```go
// Node allocator cache access
func (eIPC *egressIPClusterController) setNodeEgressReady(nodeName string, isReady bool) {
    eIPC.nodeAllocator.Lock()
    defer eIPC.nodeAllocator.Unlock()
    // ... access cache safely
}

// EgressIP assignment coordination
func (eIPC *egressIPClusterController) reconcileEgressIP(ctx context.Context, old, new *egressipv1.EgressIP) (err error) {
    eIPC.egressIPAssignmentMutex.Lock()
    defer eIPC.egressIPAssignmentMutex.Unlock()
    // ... modify EgressIP status
}
```

### Error Handling

- **Retry Strategy**: Exponential backoff with retry framework
  - Max retries: Unlimited (retries until success or resource deleted)
  - Initial delay: 100ms
  - Max delay: 180s (3 minutes)
  - Backoff multiplier: 2x

- **Partial Failure Handling**:
  - Cloud operation failures: Cache pending operations, retry on next reconciliation
  - Node health failures: Immediate reassignment to healthy nodes
  - Assignment failures: Leave EgressIP unassigned, retry when node becomes available

- **Error Reporting**:
  - **Kubernetes Events**: Generated for allocation/cloud failures
    - Event type: `Warning`
    - Reasons: `CloudAssignmentFailed`, `CloudDeletionFailed`, `CloudUpdateFailed`
  - **Status Updates**:
    - EgressIP status reflects current assignments only (failed assignments omitted)
  - **Logs**:
    - `level=error`: Allocation failures, cloud API errors, health check failures
    - `level=warn`: Node unreachable, node not ready
    - `level=info`: Successful assignments, node additions/removals
    - `level=debug` (level 5): Detailed allocation flow, health checks

---

## OVN Database Operations

### CRITICAL: No OVN Database Access

**This controller does NOT access OVN databases (NBDB/SBDB).**

The EgressIP Cluster Controller operates entirely at the Kubernetes API level:
- **Reads**: Kubernetes resources (Nodes, EgressIP CRDs, CloudPrivateIPConfig)
- **Writes**: Kubernetes resource status fields and CloudPrivateIPConfig objects
- **NO OVN access**: Does not create SNAT rules, Logical_Router_Policy, or NAT entries

**Why no OVN access?**

This is a **cluster-level coordination controller** that:
- Assigns EgressIPs to nodes (writes to `.status.items[]`)
- Monitors node health (reachability checks)
- Integrates with cloud providers (secondary IP allocation)

The actual OVN configuration (creating SNAT rules, NAT entries, Logical_Router_Policy) is done by:
- **EgressIP Zone Controller** (`ovnkube-controller` per node) - Creates SNAT in local NBDB
- **EgressIP Node Controller** (`ovnkube-node` per node) - Configures local interfaces

**Data Flow**:
```
1. EgressIP Cluster Controller (THIS CONTROLLER):
   EgressIP "my-egressip" created with spec.egressIPs=["192.168.1.100"]
   ↓
   Find eligible node: worker-1 (labeled, ready, reachable, has capacity)
   ↓
   Assign: 192.168.1.100 → worker-1
   ↓
   Write to Kubernetes API:
     EgressIP.Status.Items = [{Node: "worker-1", EgressIP: "192.168.1.100"}]

   (If cloud platform):
     Create CloudPrivateIPConfig "192.168.1.100" with spec.node="worker-1"
     Cloud controller allocates secondary IP on worker-1

2. EgressIP Zone Controller on worker-1 (per-node):
   Watch EgressIP status change
   ↓
   Read assignment: 192.168.1.100 assigned to THIS node
   ↓
   Create in LOCAL NBDB:
     NAT entry: SNAT to 192.168.1.100
     Logical_Router_Policy: Route matching traffic to EgressIP

3. EgressIP Node Controller on worker-1 (per-node):
   Watch EgressIP assignment
   ↓
   Configure local interface with 192.168.1.100
   ↓
   Setup iptables rules (packet marking for policy routing)
```

---

## Configuration

### Environment Variables

**EgressIP Feature Enable**:
- `OVN_EGRESSIP_ENABLE` - Set to `"true"` to enable EgressIP feature (default: `"false"`)

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-egress-ip` | `false` | Enable EgressIP CRD feature (must be enabled for controller to run) |
| `--egressip-reachability-total-timeout` | `1` (second) | Node reachability check timeout (0=disabled) |
| `--egressip-node-healthcheck-port` | `0` | gRPC health check port (0=use legacy TCP dial on port 9, non-zero=use gRPC) |

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current configuration
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube

# Current settings in this cluster:
# --enable-egress-ip (enabled)
# --egressip-node-healthcheck-port=9107 (gRPC health checks enabled)
# --egressip-reachability-total-timeout (not specified = default 1 second)
```

### Default Behaviors

**Node Selection**:
- **Eligibility Criteria**:
  1. Node has `k8s.ovn.org/egress-assignable` label
  2. Node is Ready (NodeReady condition=True)
  3. Node is Reachable (health check passes)
  4. Node can host IP (based on egress IP config annotation)
- **Selection Algorithm**: Least-loaded node (fewest EgressIP allocations)
- **Load Balancing**: Distributes EgressIPs evenly across eligible nodes

**Health Monitoring**:
- **Check Interval**: 5 seconds (hardcoded: `egressIPReachabilityCheckInterval`)
- **Check Methods**:
  - **gRPC** (default if port != 0): Dial node's health check port, send probe
  - **Legacy TCP** (fallback): Dial node's management IP on port 9 (discard service)
- **Unreachable Behavior**: Immediate reassignment of all EgressIPs to other nodes

**Cloud Integration** (AWS, Azure, GCP only):
- **CloudPrivateIPConfig Creation**: Automatic for each EgressIP allocation
- **Secondary IP Allocation**: Cloud controller applies CloudPrivateIPConfig to node
- **Cleanup**: CloudPrivateIPConfig deleted when EgressIP deallocated

---

## Testing Strategy

### Unit Tests

**Location**: [`go-controller/pkg/clustermanager/egressip_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressip_controller_test.go)

**Coverage**: ~80% (allocation logic, health checks, cloud integration)

**Key Test Scenarios**:

1. **EgressIP Assignment to Eligible Node**
   - File: `egressip_controller_test.go` (Context "WatchEgressNodes running with WatchEgressIP")
   - Description: Tests assignment to labeled, ready, reachable node

2. **EgressIP Reassignment on Node Failure**
   - File: `egressip_controller_test.go` (Context "WatchEgressNodes running with WatchEgressIP")
   - Description: Tests automatic reassignment when node becomes unreachable

3. **Load Balancing Across Nodes**
   - File: `egressip_controller_test.go` (Contexts "IPv4 assignment", "IPv6 assignment", "Dual-stack assignment")
   - Description: Tests least-loaded node selection

4. **Cloud Integration**
   - File: `egressip_controller_test.go` (Context "CloudPrivateIPConfig operations")
   - Description: Tests CloudPrivateIPConfig creation/update/delete

5. **Node Label Changes**
   - File: `egressip_controller_test.go` (Context "On node ADD/UPDATE/DELETE")
   - Description: Tests reassignment when egress-assignable label removed

**Example Test**:
```go
Describe("EgressIP Cluster Controller", func() {
    Context("when EgressIP is created", func() {
        It("should assign to eligible node", func() {
            // Create egress node
            node := &corev1.Node{
                ObjectMeta: metav1.ObjectMeta{
                    Name: "node1",
                    Labels: map[string]string{
                        "k8s.ovn.org/egress-assignable": "",
                    },
                },
                Status: corev1.NodeStatus{
                    Conditions: []corev1.NodeCondition{{
                        Type:   corev1.NodeReady,
                        Status: corev1.ConditionTrue,
                    }},
                },
            }

            // Create EgressIP
            egressIP := &egressipv1.EgressIP{
                ObjectMeta: metav1.ObjectMeta{Name: "eip1"},
                Spec: egressipv1.EgressIPSpec{
                    EgressIPs: []string{"192.168.1.100"},
                },
            }

            err := eIPC.reconcileEgressIP(nil, egressIP)
            Expect(err).NotTo(HaveOccurred())

            // Verify assignment
            egressIP, _ = fakeClient.EgressIPs().Get(context.TODO(), "eip1", metav1.GetOptions{})
            Expect(egressIP.Status.Items).To(HaveLen(1))
            Expect(egressIP.Status.Items[0].Node).To(Equal("node1"))
            Expect(egressIP.Status.Items[0].EgressIP).To(Equal("192.168.1.100"))
        })
    })
})
```

### Integration Tests

**OVSDB Harness Usage**: No (cluster-manager does not access OVN databases)

**Test Files**: N/A (integration tests focus on zone controllers)

### E2E Tests

**Test Files**: `test/e2e/egressip.go`

**Scenarios Covered**:
- EgressIP assignment to egress node
- Traffic egresses from assigned EgressIP
- Reassignment on node failure
- Cloud platform integration (AWS, Azure, GCP)
- Multiple EgressIPs on single node
- EgressIP with namespace/pod selectors

**Running Tests**:
```bash
# Run all EgressIP tests
make test GINKGO_FOCUS="EgressIP Cluster Controller"

# Run specific test
make test GINKGO_FOCUS="EgressIP Assignment"

# Run E2E tests for EgressIP
make test-e2e GINKGO_FOCUS="Egress IP"
```

---

## Code Examples

### EgressIP Assignment Flow

**Scenario**: Create EgressIP with spec IP `192.168.1.100`

**Expected Behavior**:
- Cluster manager finds eligible node (worker-1)
- Assigns IP to node
- Updates EgressIP status
- Zone controller on worker-1 creates SNAT rule

**Code Flow**:
```go
// 1. EgressIP created, triggers reconciliation
func (h *egressIPClusterControllerEventHandler) AddResource(ctx context.Context, obj interface{}, _ bool) error {
    switch h.objType {
    // ... EgressNodeType and CloudPrivateIPConfigType cases ...
    case factory.EgressIPType:
        eIP := obj.(*egressipv1.EgressIP)
        return h.eIPC.reconcileEgressIP(ctx, nil, eIP)
    }
    return nil
}

// 2. Find eligible nodes: matching the EgressIP's egressNodeSelector, with
//    usable host-cidrs, ready and with a confirmed successful probe
func (eIPC *egressIPClusterController) getSortedEgressData(selector labels.Selector) ([]*egressNode, map[string]egressIPNodeStatus) {
    assignableNodes := []*egressNode{}
    allAllocations := make(map[string]egressIPNodeStatus)
    for _, eNode := range eIPC.nodeAllocator.cache {
        if selector.Matches(eNode.labels) && eNode.isHostCIDRsReady && eNode.isReady && eNode.knownReachable() {
            assignableNodes = append(assignableNodes, eNode)
        }
        for ip, eipName := range eNode.allocations {
            allAllocations[ip] = egressIPNodeStatus{Node: eNode.name, Name: eipName}
        }
    }

    // Sort by allocation count (least-loaded first)
    sort.Slice(assignableNodes, func(i, j int) bool {
        return len(assignableNodes[i].allocations) < len(assignableNodes[j].allocations)
    })

    return assignableNodes, allAllocations
}

// 3. Reconcile spec against status (non-cloud path shown, abbreviated)
func (eIPC *egressIPClusterController) reconcileEgressIP(ctx context.Context, old, new *egressipv1.EgressIP) (err error) {
    eIPC.egressIPAssignmentMutex.Lock()
    defer eIPC.egressIPAssignmentMutex.Unlock()

    // ... compile and cache the egressNodeSelector, allocate the mark ...

    validSpecIPs, err := eIPC.validateEgressIPSpec(name, newEIP.Spec.EgressIPs)
    // ...
    validStatus, invalidStatus := eIPC.validateEgressIPStatus(name, status, selector)
    // ... derive ipsToAssign, statusToKeep, statusToRemove ...

    if len(statusToRemove) > 0 {
        eIPC.deleteAllocatorEgressIPAssignments(statusToRemove)
    }
    if len(ipsToAssign) > 0 {
        // assignEgressIPs picks nodes using getSortedEgressData
        statusToAdd = eIPC.assignEgressIPs(name, ipsToAssign.UnsortedList(), selector)
        statusToKeep = append(statusToKeep, statusToAdd...)
    }
    // Update allocator cache
    eIPC.addAllocatorEgressIPAssignments(name, statusToKeep)

    // 4. Write status to Kubernetes API
    if len(statusToAdd) > 0 || (len(statusToRemove) > 0 && new != nil) {
        if err := eIPC.patchEgressIP(ctx, name, eIPC.generateEgressIPPatches(name, new.Annotations, statusToKeep)...); err != nil {
            return err
        }
    }
    // ...
    return nil
}
```

**Result**: EgressIP status updated
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: my-egressip
spec:
  egressIPs:
    - 192.168.1.100
status:
  items:
    - node: worker-1
      egressIP: 192.168.1.100
```

### Validated Example (from live kind cluster)

**Scenario**: 10 EgressIP objects assigned to single egress-assignable node

**Cluster Setup**:
```bash
# Label node as egress-assignable
kubectl label node ovn-worker k8s.ovn.org/egress-assignable=""

# Verify label
kubectl get nodes -L k8s.ovn.org/egress-assignable
# NAME                EGRESS-ASSIGNABLE
# ovn-control-plane   
# ovn-worker          
# ovn-worker2
```

**Create EgressIP Objects** (example):
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: aaaa
spec:
  egressIPs:
    - 10.89.0.10
  namespaceSelector:
    matchLabels:
      name: aaaa
```

**View Assignments**:
```bash
kubectl get egressips.k8s.ovn.org -o custom-columns=NAME:.metadata.name,EGRESS_IPS:.spec.egressIPs[0],NODE:.status.items[0].node,ASSIGNED_IP:.status.items[0].egressIP
```

**Actual Output** (validated from cluster):
```
NAME   EGRESS_IPS   NODE         ASSIGNED_IP
aaaa   10.89.0.10   ovn-worker   10.89.0.10
bbbb   10.89.0.11   ovn-worker   10.89.0.11
cccc   10.89.0.12   ovn-worker   10.89.0.12
dddd   10.89.0.13   ovn-worker   10.89.0.13
eeee   10.89.0.14   ovn-worker   10.89.0.14
ffff   10.89.0.15   ovn-worker   10.89.0.15
gggg   10.89.0.16   ovn-worker   10.89.0.16
hhhh   10.89.0.17   ovn-worker   10.89.0.17
iiii   10.89.0.18   ovn-worker   10.89.0.18
jjjj   10.89.0.19   ovn-worker   10.89.0.19
```

**EgressIP Metadata Annotations**:
```bash
kubectl get egressip aaaa -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/egressip-mark}'
# Output: 50000

# All egressip-mark values (sequential)
kubectl get egressips.k8s.ovn.org -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.metadata.annotations.k8s\.ovn\.org/egressip-mark}{"\n"}{end}'
# aaaa    50000
# bbbb    50001
# cccc    50002
# dddd    50003
# eeee    50004
# ffff    50005
# gggg    50006
# hhhh    50007
# iiii    50008
# jjjj    50009
```

**Node Annotations**:
```bash
kubectl get node ovn-worker -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/bridge-egress-ips}'
```

**Output**:
```json
["10.89.0.12","10.89.0.15","10.89.0.16","10.89.0.17","10.89.0.13","10.89.0.19","10.89.0.14","10.89.0.10","10.89.0.18","10.89.0.11"]
```

**Controller Logs** (assignment flow):
```bash
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep "Successful assignment" | head -3
```

**Output**:
```
I0526 08:33:06.312844 egressip_controller.go:1383] Successful assignment of egress IP: 10.89.0.10 to network 10.89.0.0/24 on node: &{... isReady:true isReachable:true isEgressAssignable:true name:ovn-worker}
I0526 08:33:06.315952 egressip_controller.go:1383] Successful assignment of egress IP: 10.89.0.11 to network 10.89.0.0/24 on node: &{... isReady:true isReachable:true isEgressAssignable:true name:ovn-worker}
I0526 08:33:06.319398 egressip_controller.go:1383] Successful assignment of egress IP: 10.89.0.12 to network 10.89.0.0/24 on node: &{... isReady:true isReachable:true isEgressAssignable:true name:ovn-worker}
```

**Health Check Validation**:
```bash
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep -i "health check\|connected"
```

**Output**:
```
W0526 08:33:06.308542 egressip_healthcheck.go:172] Health checking using insecure connection
I0526 08:33:06.311501 egressip_healthcheck.go:197] Connected to ovn-worker (10.244.1.2:9107)
```

✅ **Validated**: gRPC health checks working on port 9107 (configured via `--egressip-node-healthcheck-port=9107`)

**IP Network Compatibility**:
- Node management IP: `10.89.0.111/24`
- EgressIP range: `10.89.0.10` through `10.89.0.19`
- Network: All IPs in same `10.89.0.0/24` subnet (shared gateway mode, same L2 network)

### Cloud Integration (CloudPrivateIPConfig)

**Scenario**: Assign EgressIP on AWS (requires secondary IP on EC2 instance)

**Expected Behavior**:
- Cluster manager creates CloudPrivateIPConfig
- Cloud controller allocates secondary IP on EC2 instance
- Cluster manager monitors CloudPrivateIPConfig status

**Code Flow**:
```go
// After assigning IP to node, record the pending cloud operations and execute them
func (eIPC *egressIPClusterController) executeCloudPrivateIPConfigChange(ctx context.Context, egressIPName string, toAssign, toRemove []egressipv1.EgressIPStatusItem) error {
    eIPC.pendingCloudPrivateIPConfigsMutex.Lock()
    defer eIPC.pendingCloudPrivateIPConfigsMutex.Unlock()
    ops := make(map[string]*cloudPrivateIPConfigOp, len(toAssign)+len(toRemove))
    for _, assignment := range toAssign {
        ops[assignment.EgressIP] = &cloudPrivateIPConfigOp{
            toAdd: assignment.Node,  // e.g., "worker-1"
        }
    }
    for _, removal := range toRemove {
        // ... set toDelete, merging with an add for the same IP (an update) ...
    }
    // ... merge ops into eIPC.pendingCloudPrivateIPConfigsOps[egressIPName] ...
    return eIPC.executeCloudPrivateIPConfigOps(ctx, egressIPName, ops)
}
```

`executeCloudPrivateIPConfigOps` then creates, updates or deletes the `CloudPrivateIPConfig` named by `ipStringToCloudPrivateIPConfigName` for each operation and emits a warning event on the EgressIP (for example `CloudUpdateFailed`) when a cloud request fails.

**Result**: CloudPrivateIPConfig created
```yaml
apiVersion: cloud.network.openshift.io/v1
kind: CloudPrivateIPConfig
metadata:
  name: 192.168.1.100
  annotations:
    k8s.ovn.org/egress-ip-owner: my-egressip
spec:
  node: worker-1
status:
  node: worker-1
  conditions:
    - type: Assigned
      status: "True"
```

**Cloud Controller Action**:
- Allocates secondary IP `192.168.1.100` on EC2 instance for worker-1
- Updates CloudPrivateIPConfig status

---

## Troubleshooting Guide

### Common Issues

#### Issue 1: EgressIP Not Assigned (No Eligible Nodes)

**Symptoms**:
- EgressIP created but `.status.items` remains empty
- Event: `No eligible nodes found for EgressIP assignment`
- EgressIP remains unassigned indefinitely

**Diagnosis**:
```bash
# Check EgressIP status
kubectl get egressip my-egressip -o yaml

# Check for egress-assignable nodes
kubectl get nodes -l k8s.ovn.org/egress-assignable

# Check EgressIP assignments (all objects)
kubectl get egressips.k8s.ovn.org -o custom-columns=NAME:.metadata.name,EGRESS_IPS:.spec.egressIPs[0],NODE:.status.items[0].node,ASSIGNED_IP:.status.items[0].egressIP

# Check node readiness
kubectl get nodes -o wide

# Check cluster-manager logs
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep -i egressip
```

**Root Causes**:
1. No nodes labeled with `k8s.ovn.org/egress-assignable`
2. All egress nodes are NotReady or unreachable
3. No node can host the requested IP (egress IP config mismatch)

**Resolution**:
1. **Label node for egress assignment**:
   ```bash
   kubectl label node worker-1 k8s.ovn.org/egress-assignable=""

   # Verify label applied
   kubectl get node worker-1 -o jsonpath='{.metadata.labels.k8s\.ovn\.org/egress-assignable}'
   ```

2. **Check node readiness**:
   ```bash
   kubectl get node worker-1 -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}'
   # Should output: True

   # If NotReady, investigate node issues
   kubectl describe node worker-1
   ```

3. **Verify egress IP config annotation**:
   ```bash
   # Check node's egress IP config
   kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-primary-ifaddr}'

   # Ensure EgressIP IP is in the same network as node's interface
   # Example: If node has 192.168.1.10/24, EgressIP 192.168.1.100 is compatible
   ```

4. **Check health monitoring**:
   ```bash
   # Verify reachability timeout is not 0 (disabled)
   kubectl get pod -n ovn-kubernetes -l name=ovnkube-control-plane -o yaml | grep -A5 "egressip-reachability-total-timeout"

   # Check if node is reachable (test manually)
   ping <node-management-ip>
   ```

**Prevention**:
- Always label at least 2-3 nodes as egress-assignable (high availability)
- Monitor node health: `kubectl get nodes -o wide`
- Use node selectors in EgressIP to match specific nodes

---

#### Issue 2: EgressIP Reassignment Flapping (Node Unreachable)

**Symptoms**:
- EgressIP assignment changes frequently between nodes
- Events: `Node X is detected as unreachable, reassigning EgressIP`
- Metric `ovnkube_egressip_unreachable_node_total` increasing rapidly

**Diagnosis**:
```bash
# Check EgressIP status changes
kubectl get egressip my-egressip -o yaml -w

# Check cluster-manager logs for reachability failures
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep "unreachable"

# Check health check configuration (command-line flags)
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep egressip

# Check if EgressIP feature is enabled (environment variable)
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep OVN_EGRESSIP_ENABLE

# Test node reachability manually
# (From cluster-manager pod)
kubectl exec -it -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- bash
ping <node-management-ip>
nc -zv <node-management-ip> 9107  # gRPC health check port
```

**Root Causes**:
1. Network connectivity issues between cluster-manager and worker nodes
2. Health check timeout too aggressive (too short)
3. Node actually flapping (intermittent crashes/restarts)
4. gRPC health service not running on node

**Resolution**:
1. **Increase health check timeout**:
   ```bash
   # NOTE: EgressIP health check timeout is configured via command-line flags
   # to ovnkube-cluster-manager, not via ConfigMap.
   # To modify, update the ovnkube-control-plane deployment:
   
   # Check current configuration
   kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | \
     grep egressip-reachability-total-timeout
   
   # Modify deployment to add/change flag (requires cluster admin):
   #   --egressip-reachability-total-timeout=5s  # Increase from 1s to 5s
   ```

2. **Fix network connectivity**:
   ```bash
   # Check firewall rules on nodes
   iptables -L -n | grep 9107

   # Ensure management network is healthy
   # Check if cluster-manager can reach node management IPs
   ```

3. **Verify gRPC health service**:
   ```bash
   # On node, check if ovnkube-node is running health server
   kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "health check"

   # Test gRPC endpoint
   grpcurl -plaintext <node-mgmt-ip>:9107 list
   ```

4. **Use legacy health check** (fallback):
   ```bash
   # NOTE: Health check port is configured via command-line flags
   # to ovnkube-cluster-manager, not via ConfigMap.
   # To modify, update the ovnkube-control-plane deployment:
   
   # Check current configuration
   kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | \
     grep egressip-node-healthcheck-port
   
   # Modify deployment to add/change flag (requires cluster admin):
   #   --egressip-node-healthcheck-port=0  # 0 = use legacy TCP dial instead of gRPC
   ```

**Prevention**:
- Use stable, reliable management network
- Set appropriate health check timeout (5-10 seconds for WAN, 1-2 for LAN)
- Monitor node health metrics: `ovnkube_egressip_unreachable_node_total`
- Enable gRPC health checks on all egress nodes

---

#### Issue 3: Cloud IP Assignment Failures (AWS/Azure/GCP)

**Symptoms**:
- EgressIP assigned in Kubernetes but not working
- CloudPrivateIPConfig in `Failed` state
- Event: `CloudAssignmentFailed: could not create CloudPrivateIPConfig`

**Diagnosis**:
```bash
# Check CloudPrivateIPConfig status
kubectl get cloudprivateipconfig

# Check specific CloudPrivateIPConfig
kubectl describe cloudprivateipconfig 192.168.1.100

# Check cluster-manager logs
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep -i cloudprivateipconfig

# Check cloud controller logs (platform-specific)
kubectl logs -n openshift-cloud-network-config-controller cloud-network-config-controller-XXX
```

**Root Causes**:
1. Cloud provider quota limits (max secondary IPs per instance exceeded)
2. IAM permissions missing for cloud controller
3. IP address already in use in cloud VPC
4. Node does not exist in cloud provider (node was deleted)

**Resolution**:
1. **Check cloud provider quotas**:
   ```bash
   # AWS: Check max secondary IPs per instance type
   aws ec2 describe-instance-types --instance-type m5.large | grep SecondaryIpAddressCount

   # Azure: Check secondary IP limits
   az network nic show --name <nic-name> --resource-group <rg> | grep ipConfigurations
   ```

2. **Verify IAM permissions** (AWS example):
   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Action": [
         "ec2:AssignPrivateIpAddresses",
         "ec2:UnassignPrivateIpAddresses",
         "ec2:DescribeInstances"
       ],
       "Resource": "*"
     }]
   }
   ```

3. **Check IP address availability**:
   ```bash
   # AWS: Check if IP is available in subnet
   aws ec2 describe-subnets --subnet-id <subnet-id> | grep AvailableIpAddressCount

   # Verify IP not already assigned
   aws ec2 describe-network-interfaces --filters "Name=addresses.private-ip-address,Values=192.168.1.100"
   ```

4. **Clean up failed CloudPrivateIPConfig**:
   ```bash
   # Delete failed CloudPrivateIPConfig to allow retry
   kubectl delete cloudprivateipconfig 192.168.1.100

   # Cluster manager will recreate it on next reconciliation
   ```

**Prevention**:
- Plan EgressIP allocation within cloud instance limits
- Use cloud-native EgressIP ranges (subnet CIDR of nodes)
- Monitor CloudPrivateIPConfig conditions: `kubectl get cloudprivateipconfig`
- Set up alerts for `CloudAssignmentFailed` events

---

### Debug Commands

**Check Controller Health**:
```bash
# Check if cluster-manager is running
kubectl get pods -n ovn-kubernetes -l app=ovnkube-cluster-manager

# Check which pod is leader
kubectl get lease -n ovn-kubernetes ovn-kubernetes-cluster-manager -o jsonpath='{.spec.holderIdentity}'

# Check cluster-manager logs (EgressIP)
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=100 | grep -i egressip

# Check cluster-manager metrics
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep ovnkube_egressip
```

**Check Resource State**:
```bash
# Get all EgressIPs with assignments
kubectl get egressip -A -o json | jq -r '.items[] | {name:.metadata.name, spec:.spec.egressIPs, status:.status.items}'

# Get all egress-assignable nodes
kubectl get nodes -l k8s.ovn.org/egress-assignable -o wide

# Check node egress IP config
kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-primary-ifaddr}'

# Get CloudPrivateIPConfig status (cloud platforms)
kubectl get cloudprivateipconfig -o wide
```

**Check Allocator State**:
```bash
# Get EgressIP allocation count per node (via metrics)
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep ovnkube_egressip_allocations_total

# Check health status
curl localhost:9109/metrics | grep ovnkube_egressip_unreachable_node_total

# Watch EgressIP status changes
kubectl get egressip -A -w
```

**Test Reachability**:
```bash
# Test node reachability from cluster-manager pod
kubectl exec -it -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- bash

# Legacy health check (TCP)
nc -zv <node-mgmt-ip> 9

# gRPC health check
grpcurl -plaintext <node-mgmt-ip>:9107 grpc.health.v1.Health/Check
```

---

## Metrics & Observability

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_egressip_allocations_total` | Gauge | Total number of EgressIP allocations across all nodes |
| `ovnkube_egressip_unreachable_node_total` | Counter | Total number of times a node was detected as unreachable |

**Example Queries**:
```promql
# EgressIP allocation count
ovnkube_egressip_allocations_total

# Rate of unreachable node detections
rate(ovnkube_egressip_unreachable_node_total[5m])

# Nodes with EgressIP assignments (from kube-state-metrics)
count(kube_node_labels{label_k8s_ovn_org_egress_assignable=""})
```

### Logs

**Key Log Patterns**:

```
# Successful assignment
level=info msg="EgressIP: my-egressip assigned to node: worker-1 with IP: 192.168.1.100"

# Node added
level=info msg="Node: worker-1 has been labeled, adding it for egress assignment"
level=info msg="Egress node: worker-1 about to be initialized"

# Node removed (unreachable)
level=warn msg="Node: worker-1 is detected as unreachable, deleting it from egress assignment"
level=error msg="Failed reachability check for worker-1"

# Cloud errors
level=error msg="cloud add request failed for CloudPrivateIPConfig: 192.168.1.100, err: quota exceeded"

# Reassignment
level=info msg="Node: worker-1 is detected as reachable and ready again, adding it to egress assignment"
```

**Log Levels**:
- `error`: Allocation failures, cloud API errors, node unreachable
- `warn`: Node initialization issues, node not ready, egress IP config warnings
- `info`: Successful assignments, node additions/removals, reassignments
- `debug` (level 5): Detailed health checks, allocator state, cloud operations

### Kubernetes Events

**Events Generated**:

| Event | Reason | Type | When |
|-------|--------|------|------|
| `egress IP: X for object EgressIP: Y could not be created` | `CloudAssignmentFailed` | Warning | CloudPrivateIPConfig creation fails |
| `egress IP: X for object EgressIP: Y could not be deleted` | `CloudDeletionFailed` | Warning | CloudPrivateIPConfig deletion fails |
| `egress IP: X for object EgressIP: Y could not be updated` | `CloudUpdateFailed` | Warning | CloudPrivateIPConfig update fails |
| `egress IP: X previously failed on deleted node Y, will retry assignment` | `CloudAssignmentRetry` | Warning | Retrying after node deletion |

**Viewing Events**:
```bash
# View all EgressIP events
kubectl get events -n ovn-kubernetes --field-selector involvedObject.kind=EgressIP

# View events for specific EgressIP
kubectl describe egressip my-egressip | grep -A10 Events
```

---

## Performance Characteristics

### Resource Requirements

**Cluster-Manager Container** (shared with other cluster-manager controllers):
- **CPU**: 100m-500m (scales with EgressIP count and node churn)
  - 100m for small clusters (< 50 EgressIPs)
  - 500m for large clusters (1000+ EgressIPs)
- **Memory**: 256Mi-1Gi (scales with node count and EgressIP count)
  - 256Mi for small clusters
  - 1Gi for large clusters (1000+ EgressIPs on 1000+ nodes)
- **Network**: Low (health checks every 5 seconds, Kubernetes API updates)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| EgressIP assignment | 100-500ms | Includes node selection + API write |
| EgressIP reassignment (node failure) | 5-10s | Health check interval (5s) + reassignment |
| Cloud IP allocation | 5-30s | Depends on cloud provider API latency |
| Health check (per node) | 50-200ms | TCP dial or gRPC probe |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| EgressIP reconciliations/sec | 10-20/sec | Limited by Kubernetes API throughput |
| Health checks/interval | All nodes every 5s | Scales linearly with node count |
| Cloud operations/sec | 1-5/sec | Limited by cloud provider API rate limits |

### Scalability

**Tested Limits**:
- Max EgressIPs: 10,000 (tested in large-scale scenarios)
- Max Egress Nodes: 1,000 (health checks scale linearly)
- Max EgressIPs per Node: 100 (practical limit based on cloud quotas)
- Health Check Overhead: ~100ms per node per 5s interval

**Bottlenecks**:
- **Health check goroutine**: Sequential health checks (1 goroutine for all nodes)
- **Cloud provider rate limits**: AWS/Azure/GCP API throttling
- **Kubernetes API throughput**: Status updates throttled by API server

**Optimization Tips**:
- Use fewer EgressIPs (reuse IPs across namespaces)
- Distribute EgressIPs across multiple nodes (avoid hotspots)
- Increase health check interval if flapping occurs
- Monitor cloud provider quotas (secondary IPs per instance)

---

## Interconnect Mode Specifics

### No NBDB Access

**This controller does NOT access NBDB or SBDB.**

It operates as a **pure Kubernetes controller**:
- Reads: Nodes, EgressIP CRDs, CloudPrivateIPConfig
- Writes: EgressIP.Status, CloudPrivateIPConfig

The actual SNAT configuration is done by:
- **EgressIP Zone Controller** (per-node): Creates NAT entries in **local NBDB**
- **EgressIP Node Controller** (per-node): Configures local interfaces

### Three-Tier Architecture

```
Tier 1: Cluster-Level (THIS CONTROLLER)
  ├─ Monitors node health (reachability checks)
  ├─ Assigns EgressIPs to nodes (writes to .status)
  └─ Integrates with cloud providers (CloudPrivateIPConfig)

Tier 2: Zone-Level (EgressIP Zone Controller, per-node)
  ├─ Reads EgressIP status from Kubernetes API
  ├─ Creates SNAT rules in LOCAL NBDB (per-zone)
  └─ Creates Logical_Router_Policy for routing

Tier 3: Node-Level (EgressIP Node Controller, per-node)
  ├─ Reads EgressIP assignments
  ├─ Configures local interfaces with EgressIP
  └─ Sets up iptables rules (packet marking)
```

**Why Three Tiers?**
- **Cluster tier**: Centralized node selection and health monitoring
- **Zone tier**: Distributed SNAT configuration (each node programs its own NBDB)
- **Node tier**: Local interface and routing configuration

---

## Code-Level Details

### Key Data Structures

**Main Controller Struct**:
```go
type egressIPClusterController struct {
    recorder record.EventRecorder
    stopChan chan struct{}
    wg       *sync.WaitGroup
    kube     *kube.KubeOVN

    // Synchronization mutexes
    egressIPAssignmentMutex           *sync.Mutex
    pendingCloudPrivateIPConfigsMutex *sync.Mutex

    // Cache of pending cloud operations
    pendingCloudPrivateIPConfigsOps map[string]map[string]*cloudPrivateIPConfigOp

    // Node allocator (tracks egress nodes and their allocations)
    nodeAllocator nodeAllocator

    // Packet mark allocator (for policy routing)
    markAllocator id.Allocator

    watchFactory *factory.WatchFactory

    // Health check configuration
    egressIPTotalTimeout        int
    reachabilityCheckInterval   time.Duration
    egressIPNodeHealthCheckPort int

    // Retry frameworks
    retryEgressNodes          *objretry.RetryFramework
    retryEgressIPs            *objretry.RetryFramework
    retryCloudPrivateIPConfig *objretry.RetryFramework

    // Each EgressIP's compiled egressNodeSelector
    egressIPNodeSelectorsMu sync.RWMutex
    egressIPNodeSelectors   map[string]labels.Selector

    // Event handlers
    egressNodeHandler           *factory.Handler
    egressIPHandler             *factory.Handler
    cloudPrivateIPConfigHandler *factory.Handler
}
```

**Node Allocator Cache**:
```go
type nodeAllocator struct {
    *sync.Mutex
    cache map[string]*egressNode  // nodeName -> egressNode (all cluster nodes)
}

type egressNode struct {
    egressIPConfig   *util.ParsedNodeEgressIPConfiguration
    mgmtIPs          []net.IP
    allocations      map[string]string  // egressIP -> egressIPName
    healthClient     healthcheck.EgressIPHealthClient
    isReady          bool
    isReachable      *bool      // nil = unknown, true/false = last probe result
    isHostCIDRsReady bool       // host-cidrs annotation present and usable
    name             string
    labels           labels.Set // matched against each EgressIP's egressNodeSelector
}
```

### Key Methods

#### `newEgressIPController()`
```go
func newEgressIPController(ovnClient *util.OVNClusterManagerClientset, wf *factory.WatchFactory, recorder record.EventRecorder) *egressIPClusterController
```
**Purpose**: Constructor, initializes node allocator and health checker

**Algorithm**:
1. Create node allocator cache
2. Initialize mark allocator (packet marking for policy routing)
3. Configure health check parameters
4. Initialize retry frameworks

---

#### `Start()`
```go
func (eIPC *egressIPClusterController) Start() error
```
**Purpose**: Starts controller goroutines

**Algorithm**:
1. Start egress node watcher (`WatchEgressNodes`; all nodes are tracked, eligibility is decided per EgressIP by its `egressNodeSelector`)
2. Start EgressIP watcher (EgressIP CRDs)
3. Start CloudPrivateIPConfig watcher (cloud platforms only)
4. Log health check configuration

---

#### `reconcileEgressIP(ctx, old, new *egressipv1.EgressIP)`
```go
func (eIPC *egressIPClusterController) reconcileEgressIP(ctx context.Context, old, new *egressipv1.EgressIP) (err error)
```
**Purpose**: Main reconciliation logic for EgressIP assignment

**Algorithm**:
1. Lock egressIPAssignmentMutex (prevent concurrent status updates)
2. Compile the `egressNodeSelector` (`egressNodeSelectorFromSpec`); an invalid selector emits an `InvalidEgressNodeSelector` event and stops
3. Validate spec IPs (`validateEgressIPSpec`) and current status items (`validateEgressIPStatus`)
4. Remove invalid/stale assignments from the allocator cache
5. Assign unassigned IPs with `assignEgressIPs` (uses `getSortedEgressData`, least-loaded first)
6. Non-cloud platforms: patch EgressIP status (`patchEgressIP`)
7. Cloud platforms: execute cloud operations (`executeCloudPrivateIPConfigChange`); status is written when the CloudPrivateIPConfig is reconciled

---

#### `checkEgressNodesReachability()`
```go
func (eIPC *egressIPClusterController) checkEgressNodesReachability()
```
**Purpose**: Periodic health check goroutine (ticks every `reachabilityCheckInterval`, calling `checkEgressNodesReachabilityIterate`)

**Algorithm**:
1. For each node in the allocator cache:
   - If it matches at least one EgressIP's node selector, has usable host-cidrs and is ready: probe it via `isReachable` (gRPC, or legacy dial when no health check port is set)
   - Otherwise disconnect its health client and reset its reachability to unknown
2. For nodes that became unreachable:
   - Increment unreachable metric
   - Call `deleteEgressNode` to reassign their EgressIPs
3. For newly reachable nodes:
   - Requeue the node through the egress node retry framework
4. For nodes whose first probe failed: call `addEgressNode` to re-evaluate unassigned EgressIPs

---

#### `isReachableViaGRPC()`
```go
func isReachableViaGRPC(mgmtIPs []net.IP, healthClient healthcheck.EgressIPHealthClient, healthCheckPort, totalTimeout int) bool
```
**Purpose**: gRPC-based health check

**Algorithm**:
1. Check if gRPC session is connected
2. If not connected: attempt to connect (with timeout)
3. If connected: send gRPC probe
4. Return true if connection/probe succeeds

---

#### `executeCloudPrivateIPConfigChange()`
```go
func (eIPC *egressIPClusterController) executeCloudPrivateIPConfigChange(ctx context.Context, egressIPName string, toAssign, toRemove []egressipv1.EgressIPStatusItem) error
```
**Purpose**: Manages CloudPrivateIPConfig lifecycle (cloud platforms)

**Algorithm**:
1. Compute per-IP operations (`cloudPrivateIPConfigOp` with `toAdd` / `toDelete`; both set means update)
2. Merge them into `pendingCloudPrivateIPConfigsOps` so pending changes stay tracked
3. Call `executeCloudPrivateIPConfigOps`, which for each operation:
   - **Add**: Create CloudPrivateIPConfig with spec.node=<assigned-node>
   - **Update**: Update CloudPrivateIPConfig spec.node (move to different node)
   - **Delete**: Delete CloudPrivateIPConfig

---

## References

### API Documentation
- [EgressIP CRD API](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/crd/egressip/v1/types.go)
- [CloudPrivateIPConfig CRD](https://github.com/openshift/api/blob/master/cloudnetwork/v1/types_cloudprivateipconfig.go)

### Related Controllers
- [EgressIP Zone Controller](../ovn-controller/egressip-zone-controller.md) - Creates SNAT rules in NBDB
- [EgressIP Node Controller](../node/egressip-node-controller.md) - Configures local interfaces

### Related Architecture Documentation
- [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)
- [C4: EgressIP Allocation](../../architecture/c4/code/egressip-allocation.md)

### External Documentation
- [OVN-Kubernetes EgressIP Design](https://github.com/ovn-org/ovn-kubernetes/../design/egress-ip.md)
- [AWS Secondary IP Addresses](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/MultipleIP.html)

### Source Code
- [EgressIP Cluster Controller](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressip_controller.go)
- [EgressIP Event Handler](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressip_event_handler.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation for EgressIP Cluster Controller |

---

**Feedback**: [Open an issue](https://github.com/ovn-org/ovn-kubernetes/issues/new?labels=documentation&template=documentation-feedback.md) for documentation feedback

<!-- code-validated: d1130b92a 2026-12-01 -->
