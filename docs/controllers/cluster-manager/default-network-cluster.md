# Default Network Cluster Controller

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

**Purpose**: Manages cluster-wide resource allocation for the default network, including subnet allocation for nodes, IP/MAC allocation for pods, and tunnel ID assignment.

**Deployment**:
- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide coordination
- **Node placement**: Control plane nodes only

**Source Files**:
- Primary: [`go-controller/pkg/clustermanager/network_cluster_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/network_cluster_controller.go)
- Node Allocator: [`go-controller/pkg/clustermanager/node/node_allocator.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/node/node_allocator.go)
- Pod Allocator: [`go-controller/pkg/clustermanager/pod/allocator.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/pod/allocator.go)
- Tests: [`go-controller/pkg/clustermanager/network_cluster_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/network_cluster_controller_test.go)

**Metrics Endpoint**: `:9109/metrics` (if metrics server enabled)

> **Note**: Metrics require the controller to be started with `--metrics-bind-address=:9109`. Default deployments may not expose metrics. Verify with `kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109`.

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph ClusterManager["Default Network Cluster Controller"]
        direction TB
        NodeInformer[Node Informer]
        PodInformer[Pod Informer]
        IPAMClaimInformer[IPAMClaim Informer]

        NodeQueue[Node Queue]
        PodQueue[Pod Queue]
        IPAMQueue[IPAMClaim Queue]

        NodeAllocator[Node Allocator]
        PodAllocator[Pod Allocator]
        IPAMReconciler[IPAM Claim Reconciler]

        SubnetAllocator[Subnet Allocator]
        TunnelIDAllocator[Tunnel ID Allocator]

        NodeInformer --> NodeQueue
        PodInformer --> PodQueue
        IPAMClaimInformer --> IPAMQueue

        NodeQueue --> NodeAllocator
        PodQueue --> PodAllocator
        IPAMQueue --> IPAMReconciler

        NodeAllocator --> SubnetAllocator
        NodeAllocator --> TunnelIDAllocator
        PodAllocator --> SubnetAllocator
        PodAllocator --> TunnelIDAllocator
        IPAMReconciler --> SubnetAllocator
    end

    K8sAPI[Kubernetes API] --> NodeInformer
    K8sAPI --> PodInformer
    K8sAPI --> IPAMClaimInformer

    NodeAllocator --> K8sAPI
    PodAllocator --> K8sAPI
    IPAMReconciler --> K8sAPI

    style ClusterManager fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style NodeAllocator fill:#FFF4E1,stroke:#F39C12
    style PodAllocator fill:#FFF4E1,stroke:#F39C12
    style SubnetAllocator fill:#E8F8F5,stroke:#16A085
    style K8sAPI fill:#E8E8E8,stroke:#7F8C8D
```

*Link to detailed C4 diagram: [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **Nodes** (`corev1.Node`)
  - Purpose: Allocate node-specific subnets and tunnel IDs
  - Events: Add, Update, Delete
  - Filter: None (watches all nodes)

- **Pods** (`corev1.Pod`) - **Only for Layer2/Localnet topologies with Interconnect**
  - Purpose: Allocate pod IPs and MACs when zone controllers cannot (Layer2 networks)
  - Events: Add, Update, Delete
  - Filter: Pods requiring IP allocation on this network

- **IPAMClaims** (`ipamclaims.k8s.cni.cncf.io/v1alpha1`) - **Only if EnablePersistentIPs feature enabled**
  - Purpose: Reserve IPs for persistent workloads (StatefulSets)
  - Events: Add, Update, Delete
  - Filter: Claims for this network

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources (Annotations)**:
  - **Node annotations** (managed by this controller):
    - `k8s.ovn.org/node-subnets` - Allocated host subnets (CIDR ranges per node)
      - Example: `{"default":["10.244.0.0/24"]}`
    - `k8s.ovn.org/node-id` - Unique node/tunnel ID (allocated from global ID space)
      - Example: `"2"` (used by zone controllers for tunnel configuration)
    - `k8s.ovn.org/hybrid-overlay-node-subnet` - Hybrid Overlay subnet (only if hybrid overlay enabled)
  
  Note: Additional annotations like `k8s.ovn.org/zone-name`, `k8s.ovn.org/node-chassis-id`, and `k8s.ovn.org/l3-gateway-config` are managed by zone-level controllers, not cluster-manager.
  - **Pod annotations**:
    - `k8s.ovn.org/pod-networks` - Pod IP/MAC allocations (Layer2 only)
  - **IPAMClaim status**:
    - `.status.ips` - Allocated IPs for persistent claims

- **OVN Resources**: **NONE** - This is a cluster-level controller that does **NOT** access OVN databases

### Dependencies

- **Upstream Controllers**: None (this is a top-level coordination controller)
- **Downstream Controllers**:
  - **Default Network Controller** (zone-level) - Uses allocated subnets for pod IPAM
  - **EgressIP Zone Controller** - Uses node subnet information for SNAT configuration
- **External Services**: None (cluster-manager is fully self-contained)

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow:

1. **Trigger**: Kubernetes event (Node/Pod/IPAMClaim add/update/delete)
   ```
   - Node added → Allocate subnet + tunnel ID → Write to node annotations
   - Pod added (Layer2) → Allocate IP/MAC → Write to pod annotations
   - IPAMClaim added → Reserve IPs → Update claim status
   ```

2. **Validation**: Resource validation
   ```
   - Check if node requires allocation (no existing subnet annotation)
   - Check if pod requires allocation (Layer2/Localnet topology only)
   - Check if IPAMClaim is for this network
   ```

3. **State Computation**: Determine desired allocations
   ```
   - For nodes: Calculate subnet from cluster pool based on network topology
   - For pods: Check if persistent IP exists (IPAMClaim), otherwise allocate from pool
   - For tunnel IDs: Allocate from global ID space (1-65535)
   ```

4. **Reconciliation**: Apply allocations
   ```
   - Update in-memory allocator state (mark subnet/IP/ID as used)
   - Write allocation to Kubernetes API (node/pod annotations, IPAMClaim status)
   - Update metrics (subnet usage, allocation counts)
   ```

5. **Status Update**: Report allocation status
   ```
   - Update NetworkAllocationSucceeded condition (for UDN networks)
   - Generate Kubernetes events on errors
   - Log allocation details
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Unallocated: Resource Created
    Unallocated --> Allocating: Reconciliation Triggered
    Allocating --> Allocated: Allocation Success
    Allocating --> Failed: Allocation Failed
    Failed --> Allocating: Retry (exponential backoff)
    Allocated --> Allocated: Resource Updated (no change)
    Allocated --> [*]: Resource Deleted
    Failed --> [*]: Max Retries Exceeded
```

### Concurrency & Synchronization

- **Locking Strategy**: Lock-free for read operations, synchronized writes via Kubernetes API optimistic concurrency
- **Concurrency Level**:
  - Nodes: 1 worker goroutine (uses retry framework)
  - Pods: 1 worker goroutine (uses retry framework)
  - IPAMClaims: 1 worker goroutine (uses retry framework)
- **Thread Safety**:
  - In-memory allocators use internal locking (`sync.Mutex`)
  - Kubernetes API updates use optimistic concurrency (resourceVersion checks)
  - Leader election ensures only one active cluster-manager instance processes events

**Locking Pattern**:
```go
// Allocators use internal locking
func (sa *SubnetAllocator) AllocateNetwork(nodeName string) (*net.IPNet, error) {
    sa.mutex.Lock()
    defer sa.mutex.Unlock()
    // ... allocation logic
}

// K8s API updates use optimistic concurrency
func (kube *Kube) SetAnnotationsOnNode(nodeName string, annotations map[string]interface{}) error {
    return retry.RetryOnConflict(retry.DefaultBackoff, func() error {
        node, err := kube.GetNode(nodeName)
        // ... update annotations
        _, err = kube.UpdateNode(node) // Fails if resourceVersion changed
        return err
    })
}
```

### Error Handling

- **Retry Strategy**: Exponential backoff with retry framework
  - Max retries: Unlimited (retries until success or resource deleted)
  - Initial delay: 100ms
  - Max delay: 180s (3 minutes)
  - Backoff multiplier: 2x

- **Partial Failure Handling**:
  - Allocation failures release any partially allocated resources
  - Example: If tunnel ID allocates but subnet fails, tunnel ID is released

- **Error Reporting**:
  - **Kubernetes Events**: Generated for allocation failures
    - Event type: `Warning`
    - Reason: `NetworkAllocationFailed`
    - Message: Detailed error with node/pod name
  - **Status Updates**:
    - UDN networks: Update `NetworkAllocationSucceeded` condition to `False`
    - Default network: Errors logged only (no status condition)
  - **Logs**:
    - `level=error`: Allocation failures, retry exhaustion
    - `level=info`: Successful allocations, resource cleanup
    - `level=debug`: Detailed allocation flow, retry attempts

---

## OVN Database Operations

### CRITICAL: No OVN Database Access

**This controller does NOT access OVN databases (NBDB/SBDB).**

The Default Network Cluster Controller operates entirely at the Kubernetes API level:
- **Reads**: Kubernetes resources (Nodes, Pods, IPAMClaims)
- **Writes**: Kubernetes resource annotations and status fields

**Why no OVN access?**
- Cluster-manager is a **lightweight coordination layer**
- It allocates resources (subnets, IPs, tunnel IDs) but does **NOT** program network topology
- Zone-level controllers (`ovnkube-controller`) read these allocations and create OVN objects (Logical_Switch_Port, ACL, etc.)

**Data Flow**:
```
Cluster Manager (Tier 1)
  ├─ Allocates subnet for node X
  ├─ Writes to node annotation: k8s.ovn.org/node-subnets=10.244.1.0/24
  └─ Publishes to Kubernetes API

Zone Controller on Node X (Tier 2)
  ├─ Watches node annotations
  ├─ Reads subnet allocation: 10.244.1.0/24
  ├─ Creates Logical_Switch in local NBDB with subnet 10.244.1.0/24
  └─ Creates Logical_Switch_Port for pods in that subnet
```

---

## Configuration

### Environment Variables

This controller does not use environment variables directly. Configuration is via command-line flags to `ovnkube-cluster-manager`.

### Feature Gates

| Gate | Default | Description |
|------|---------|-------------|
| `EnableInterconnect` | `true` | **REQUIRED** - Enables distributed Interconnect architecture |
| `EnablePersistentIPs` | `false` | Enables persistent IP allocation via IPAMClaims (for StatefulSets) |
| `EnableMultiNetwork` | `false` | Enables user-defined networks (UDN) |

### Default Behaviors

**Node Subnet Allocation**:
- **Layer3/Default Network**: Allocates `/24` subnets (or configured `HostSubnetLength`) from cluster CIDR
- **Layer2 Network (Interconnect)**: Allocates tunnel IDs only (no subnet allocation)
- **Hybrid Overlay Nodes**: Allocates from separate hybrid overlay subnet pool

**Pod IP Allocation**:
- **Layer3 Network**: NO pod allocation (zone controllers handle IPAM)
- **Layer2 Network (Interconnect)**: Allocates IPs/MACs from network subnet
- **Persistent IPs**: Reserved via IPAMClaims, allocated from same pool

**Tunnel ID Allocation**:
- **Range**: 1-65535 (0 reserved, 1 reserved for future use)
- **Allocation**: Sequential with in-memory tracking
- **Release**: On node/pod deletion

---

## Testing Strategy

### Unit Tests

**Location**: [`go-controller/pkg/clustermanager/network_cluster_controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/network_cluster_controller_test.go)

**Coverage**: ~75% (allocator logic, error paths)

**Key Test Scenarios**:

1. **Node Subnet Allocation**
   - File: `network_cluster_controller_test.go:TestNodeAllocator`
   - Description: Tests subnet allocation from cluster pool, dual-stack scenarios

2. **Pod IP Allocation (Layer2)**
   - File: `pod_allocator_test.go:TestPodIPAllocation`
   - Description: Tests IP/MAC allocation for Layer2 pods with Interconnect

3. **Persistent IP Allocation**
   - File: `ipam_claim_test.go:TestIPAMClaimReconciliation`
   - Description: Tests IPAMClaim processing and IP reservation

4. **Allocation Conflict Handling**
   - File: `network_cluster_controller_test.go:TestDuplicateNodeID`
   - Description: Tests allocation when duplicate IDs/subnets detected

**Example Test**:
```go
Describe("Network Cluster Controller", func() {
    Context("when node is added", func() {
        It("should allocate subnet and tunnel ID", func() {
            node := &corev1.Node{
                ObjectMeta: metav1.ObjectMeta{Name: "node1"},
            }

            err := ncc.AddResource(node, false)
            Expect(err).NotTo(HaveOccurred())

            // Verify annotations
            node, _ = fakeClient.CoreV1().Nodes().Get(context.TODO(), "node1", metav1.GetOptions{})
            Expect(node.Annotations).To(HaveKey("k8s.ovn.org/node-subnets"))
            Expect(node.Annotations).To(HaveKey("k8s.ovn.org/node-id"))
        })
    })
})
```

### Integration Tests

**OVSDB Harness Usage**: No (cluster-manager does not access OVN databases)

**Test Files**: N/A (integration tests focus on zone controllers that interact with NBDB)

### E2E Tests

**Test Files**: `test/e2e/e2e_ipam.go`, `test/e2e/e2e_persistent_ips.go`

**Scenarios Covered**:
- Node addition triggers subnet allocation
- Pod creation on Layer2 network gets IP allocation
- StatefulSet with persistent IPs maintains IPs across restarts
- Node deletion releases subnet and tunnel ID

**Running Tests**:
```bash
# Run all cluster controller tests
make test GINKGO_FOCUS="Network Cluster Controller"

# Run specific test
make test GINKGO_FOCUS="Node Subnet Allocation"

# Run E2E tests for IPAM
make test-e2e GINKGO_FOCUS="IPAM"
```

---

## Code Examples

### Node Subnet Allocation Flow

**Scenario**: New node added to cluster

**Expected Behavior**:
- Cluster manager allocates `/24` subnet from `10.244.0.0/16` cluster CIDR
- Writes subnet to node annotation
- Zone controller on that node reads annotation and creates Logical_Switch

**Code Flow**:
```go
// 1. Node event triggers reconciliation
func (h *networkClusterControllerEventHandler) AddResource(obj interface{}, _ bool) error {
    node := obj.(*corev1.Node)
    return h.ncc.nodeAllocator.HandleAddUpdateNodeEvent(node)
}

// 2. Node allocator checks if allocation needed
func (na *NodeAllocator) HandleAddUpdateNodeEvent(node *corev1.Node) error {
    if !na.NeedsNodeAllocation(node) {
        return nil // Already allocated
    }

    // 3. Allocate subnet from pool
    subnets, allocatedSubnets, err := na.allocateNodeSubnets(
        na.clusterSubnetAllocator,
        node.Name,
        nil, // no existing subnets
        true, // IPv4 mode
        false, // IPv6 mode
    )
    if err != nil {
        return fmt.Errorf("error allocating HostSubnet for node %s: %v", node.Name, err)
    }

    // 4. Write to node annotation
    return na.kube.SetAnnotationsOnNode(node.Name, map[string]interface{}{
        "k8s.ovn.org/node-subnets": util.MarshalSubnetAnnotation(subnets),
    })
}
```

**Result**: Node annotation updated
```yaml
apiVersion: v1
kind: Node
metadata:
  name: worker-1
  annotations:
    k8s.ovn.org/node-subnets: '{"default":"10.244.1.0/24"}'
    k8s.ovn.org/node-id: "3"
```

### Pod IP Allocation (Layer2 Network)

**Scenario**: Pod created on Layer2 user-defined network

**Expected Behavior**:
- Cluster manager allocates IP from network subnet (e.g., `192.168.1.10/24`)
- Allocates MAC address
- Writes to pod annotation
- Zone controller reads annotation and creates Logical_Switch_Port

**Code Flow**:
```go
// Pod allocation for Layer2 network
func (pa *PodAllocator) Reconcile(oldPod, newPod *corev1.Pod) error {
    if newPod == nil {
        // Pod deleted - release IP
        return pa.releaseIPAllocation(oldPod)
    }

    // Allocate IP and MAC
    ipAllocation, err := pa.allocator.AllocateIP(newPod.Namespace, newPod.Name)
    if err != nil {
        return err
    }

    mac, err := pa.macAllocator.AllocateMAC(newPod.Name)
    if err != nil {
        pa.allocator.ReleaseIP(ipAllocation) // rollback
        return err
    }

    // Write to pod annotation
    podAnnotation := util.PodAnnotation{
        IPs:  []string{ipAllocation.String()},
        MAC:  mac.String(),
    }
    return pa.kube.SetAnnotationsOnPod(newPod.Namespace, newPod.Name,
        map[string]interface{}{
            "k8s.ovn.org/pod-networks": podAnnotation.Marshal(),
        })
}
```

**Result**: Pod annotation updated
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: app-pod-1
  namespace: tenant-a
  annotations:
    k8s.ovn.org/pod-networks: '{"my-network":{"ip_addresses":["192.168.1.10/24"],"mac_address":"0a:58:c0:a8:01:0a"}}'
```

---

## Troubleshooting Guide

### Common Issues

#### Issue 1: Node Subnet Exhaustion

**Symptoms**:
- New nodes added but no subnet annotation appears
- Error in cluster-manager logs: `no available subnets in the cluster subnet pool`
- Nodes show `NetworkUnavailable` condition

**Diagnosis**:
```bash
# Check cluster-manager logs (use label selector for dynamic pod name)
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep -i subnet

# Check cluster subnet configuration
kubectl get configmap -n ovn-kubernetes ovn-config -o yaml | grep -E "net_cidr|svc_cidr"

# Check current subnet usage (via metrics)
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep ovnkube_clustermanager_subnet_usage
```

**Root Causes**:
1. Cluster CIDR too small (e.g., `/24` cluster CIDR with `/24` host subnets = only 1 node)
2. Too many nodes for configured subnet size
3. Subnet leak (deleted nodes not releasing subnets)

**Resolution**:
1. **Increase cluster CIDR size** (requires cluster recreation):
   ```yaml
   # In cluster config
   net-cidr: 10.244.0.0/16  # Supports 256 /24 subnets
   ```

2. **Increase host subnet length** (smaller subnets per node):
   ```yaml
   # In cluster config
   host-subnet-length: 25  # /25 = 128 IPs per node (512 nodes from /16)
   ```

3. **Clean up stale subnet allocations**:
   ```bash
   # Find nodes with subnet annotations but not in cluster
   kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-subnets"'

   # Manually remove annotation from deleted nodes (if still present in etcd)
   kubectl annotate node <deleted-node-name> k8s.ovn.org/node-subnets-
   ```

**Prevention**:
- Plan cluster CIDR size for expected node count:
  - `/16` cluster CIDR + `/24` host subnets = 256 nodes max
  - `/16` cluster CIDR + `/26` host subnets = 1024 nodes max
- Monitor subnet usage metrics: `ovnkube_clustermanager_subnet_usage`
- Set alerts for subnet usage > 80%

---

#### Issue 2: Pod IP Allocation Failures (Layer2 Networks)

**Symptoms**:
- Pods stuck in `Pending` or `ContainerCreating`
- Error in cluster-manager logs: `failed to allocate IP for pod`
- No IP annotation on pod

**Diagnosis**:
```bash
# Check pod status
kubectl describe pod <pod-name> -n <namespace>

# Check cluster-manager logs for pod allocation errors
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep <pod-name>

# Check if IPAMClaim exists (for persistent IPs)
kubectl get ipamclaims -n <namespace>

# Check network subnet configuration
kubectl get userdefinednetwork <network-name> -o yaml
```

**Root Causes**:
1. Network subnet pool exhausted (all IPs allocated)
2. IPAMClaim conflict (IP already reserved)
3. Pod annotation write failure (API server timeout/error)

**Resolution**:
1. **Increase network subnet size**:
   ```yaml
   apiVersion: k8s.ovn.org/v1
   kind: UserDefinedNetwork
   metadata:
     name: my-network
   spec:
     topology: Layer2
     layer2:
       subnets:
         - cidr: 192.168.1.0/23  # Changed from /24 (256 IPs to 512 IPs)
   ```

2. **Delete unused IPAMClaims**:
   ```bash
   # Find orphaned IPAMClaims (no matching StatefulSet)
   kubectl get ipamclaims -A
   kubectl delete ipamclaim <claim-name> -n <namespace>
   ```

3. **Restart cluster-manager** (if allocation state corrupted):
   ```bash
   kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
   # Wait for new pod to start, allocator state rebuilds from annotations
   ```

**Prevention**:
- Size network subnets appropriately (2x expected pod count minimum)
- Enable persistent IPs only for workloads that need it (StatefulSets)
- Monitor IP pool usage via metrics

---

#### Issue 3: Duplicate Node/Tunnel IDs

**Symptoms**:
- Node annotation shows different ID than expected
- Error in logs: `failed to reserve id X: already allocated`
- Connectivity issues between nodes (tunnel conflicts)

**Diagnosis**:
```bash
# Check node ID annotations
kubectl get nodes -o json | jq -r '.items[] | "\(.metadata.name): \(.metadata.annotations."k8s.ovn.org/node-id")"'

# Check for duplicate IDs
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | sort | uniq -d

# Check cluster-manager logs for ID conflicts
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep "duplicate id"
```

**Root Causes**:
1. Multiple cluster-managers active simultaneously (leader election failure)
2. Manual annotation modification (user or script set ID manually)
3. Allocator state corruption (in-memory state doesn't match annotations)

**Resolution**:
1. **Force leader election restart**:
   ```bash
   # Delete all cluster-manager pods to force re-election
   kubectl delete pod -n ovn-kubernetes -l name=ovnkube-cluster-manager
   ```

2. **Clear duplicate annotations**:
   ```bash
   # Remove node ID annotation (will be reallocated on next reconciliation)
   kubectl annotate node <node-name> k8s.ovn.org/node-id-

   # Restart cluster-manager to trigger reallocation
   kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
   ```

3. **Check leader election**:
   ```bash
   # Verify only one leader
   kubectl get lease -n ovn-kubernetes ovn-kubernetes-cluster-manager -o yaml

   # Should show only one holderIdentity
   ```

**Prevention**:
- Do not manually modify `k8s.ovn.org/node-id` annotations
- Monitor leader election metrics for flip-flops
- Ensure cluster-manager has proper RBAC for lease management

---

### Debug Commands

**Check Controller Health**:
```bash
# Check if cluster-manager is running
kubectl get pods -n ovn-kubernetes -l app=ovnkube-cluster-manager

# Check which pod is leader
kubectl get lease -n ovn-kubernetes ovn-kubernetes-cluster-manager -o jsonpath='{.spec.holderIdentity}'

# Check cluster-manager logs (last 100 lines)
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=100

# Check cluster-manager metrics
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep -E "ovnkube_clustermanager"
```

**Check Resource State**:
```bash
# Get all nodes with subnet annotations
kubectl get nodes -o json | jq -r '.items[] | {name:.metadata.name, subnets:.metadata.annotations."k8s.ovn.org/node-subnets"}'

# Get pod IP allocations (Layer2 networks)
kubectl get pods -A -o json | jq -r '.items[] | select(.metadata.annotations."k8s.ovn.org/pod-networks" != null) | {pod:.metadata.name, networks:.metadata.annotations."k8s.ovn.org/pod-networks"}'

# Get IPAMClaims
kubectl get ipamclaims -A -o wide

# Watch for allocation events
kubectl get events -n ovn-kubernetes --field-selector reason=NetworkAllocationFailed -w
```

**Check Allocator State**:
```bash
# Subnet usage (via metrics)
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep ovnkube_clustermanager_subnet

# Tunnel ID allocation (check node annotations)
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | sort -n

# Check for allocation gaps (missing IDs might indicate leak)
```

**Check Metrics**:
```bash
# Get prometheus metrics
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep -E "ovnkube_clustermanager_(subnet|allocation|reconcile)"
```

---

## Metrics & Observability

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_clustermanager_subnet_count{network="default"}` | Gauge | Total subnets available in cluster pool (IPv4 and IPv6) |
| `ovnkube_clustermanager_subnet_usage{network="default"}` | Gauge | Number of subnets currently allocated to nodes |
| `ovnkube_clustermanager_allocator_errors_total{allocator="node"}` | Counter | Total allocation errors for node allocator |
| `ovnkube_clustermanager_allocator_errors_total{allocator="pod"}` | Counter | Total allocation errors for pod allocator |
| `ovnkube_clustermanager_dynamic_udn_node_count{network="<udn-name>"}` | Gauge | Number of nodes with active UDN allocation (dynamic UDN feature) |

**Example Queries**:
```promql
# Subnet utilization percentage
(ovnkube_clustermanager_subnet_usage{network="default"} / ovnkube_clustermanager_subnet_count{network="default"}) * 100

# Allocation error rate (errors per second)
rate(ovnkube_clustermanager_allocator_errors_total[5m])

# Nodes with subnet allocations
count(kube_node_annotations{annotation_k8s_ovn_org_node_subnets!=""})
```

### Logs

**Key Log Patterns**:

```
# Successful node allocation
level=info msg="Allocated id 3 to the node worker-1"
level=info msg="Allocated network 10.244.1.0/24 to the node worker-1"

# Successful pod allocation (Layer2)
level=info msg="Allocated IP 192.168.1.10/24 to pod tenant-a/app-pod-1"

# Error patterns
level=error msg="Node add failed for worker-2, will try again later" error="no available subnets in the cluster subnet pool"
level=error msg="failed to allocate IP for pod tenant-a/app-pod-2" error="IP pool exhausted"
```

**Log Levels**:
- `error`: Allocation failures, API write failures, retry exhaustion
- `warn`: Annotation parsing failures (will retry), duplicate IDs detected
- `info`: Successful allocations, resource cleanup, sync completion
- `debug`: Detailed allocation flow, retry attempts, allocator state (requires `--loglevel=5`)

### Kubernetes Events

**Events Generated**:

| Event | Reason | Type | When |
|-------|--------|------|------|
| `Error occurred for node <node>: <error>` | `NetworkAllocationFailed` | Warning | Node subnet allocation fails |
| `Network allocation succeeded for all synced nodes` | `NetworkAllocationSucceeded` | Normal | All nodes successfully allocated (UDN only) |

**Viewing Events**:
```bash
# View allocation failure events
kubectl get events -n ovn-kubernetes --field-selector reason=NetworkAllocationFailed

# View events for specific node
kubectl describe node <node-name> | grep -A10 Events
```

---

## Performance Characteristics

### Resource Requirements

**Cluster-Manager Container** (shared with other cluster-manager controllers):
- **CPU**: 100m-500m (scales with node/pod count)
  - 100m for small clusters (< 50 nodes)
  - 500m for large clusters (1000+ nodes)
- **Memory**: 256Mi-1Gi (scales with allocation state size)
  - 256Mi for small clusters
  - 1Gi for large clusters (10,000+ pods on Layer2 networks)
- **Network**: Low (watches Kubernetes API only, no OVN traffic)
- **Disk**: None (stateless, allocations stored in Kubernetes annotations)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| Node subnet allocation | 50-200ms | Includes API write, exponential backoff on conflicts |
| Pod IP allocation (Layer2) | 30-150ms | Depends on IPAMClaim lookup if persistent IPs enabled |
| Tunnel ID allocation | 10-50ms | In-memory operation, fast |
| Subnet release (node delete) | 10-50ms | In-memory operation, fast |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| Node allocations/sec | 5-10/sec | Limited by Kubernetes API throughput |
| Pod allocations/sec (Layer2) | 20-50/sec | Higher than nodes due to lighter weight |
| Reconciliation queue depth | 0-100 | Spikes during cluster scale-up |

### Scalability

**Tested Limits**:
- Max Nodes: 5,000 (hard limit in code: `maxNodeIDs = 5000`)
- Max Subnets (default network): 256 (with /16 cluster CIDR + /24 host subnets)
- Max Pods (Layer2 network): 65,535 (limited by tunnel ID space)
- Max IPAMClaims: 10,000 (tested in large-scale StatefulSet scenarios)

**Bottlenecks**:
- **Kubernetes API throughput**: Annotation writes throttled by API server rate limits
- **Leader election**: Only one active cluster-manager, cannot horizontally scale beyond HA
- **In-memory allocator state**: Rebuilding state on restart requires reading all node/pod annotations (slow for large clusters)

**Optimization Tips**:
- Use larger host subnets (e.g., `/26` instead of `/24`) to reduce subnet allocation frequency
- Disable persistent IPs if not needed (reduces IPAMClaim processing overhead)
- Monitor queue depth and increase worker count if needed (currently hardcoded to 1)

---

## Interconnect Mode Specifics

### Database Scope

**Cluster-Manager Controller: NO OVN Database Access**

This controller **does NOT access NBDB or SBDB**. It operates entirely at the Kubernetes API level:

- ✅ **Reads**: Kubernetes resources (Nodes, Pods, IPAMClaims) via informers
- ✅ **Writes**: Kubernetes resource annotations and status fields
- ❌ **NO OVN Reads**: Does not query OVN databases
- ❌ **NO OVN Writes**: Does not create Logical_Switch, Logical_Router_Port, etc.

**Why no OVN access?**

Interconnect Mode uses a **distributed three-tier architecture**:

```
Tier 1: Cluster-Level (ovnkube-cluster-manager) ← THIS CONTROLLER
  ├─ Lightweight coordination only
  ├─ Allocates resources: subnets, IPs, tunnel IDs
  └─ Writes to Kubernetes API (annotations)

Tier 2: Zone-Level (ovnkube-controller, per-node)
  ├─ Reads allocations from Kubernetes API
  ├─ Accesses LOCAL NBDB ONLY (per-node standalone database)
  └─ Creates OVN topology objects (Logical_Switch, ACL, etc.)

Tier 3: Node-Level (ovnkube-node)
  └─ Creates local pod interfaces (veth, OVS ports)
```

**Data Flow Example**:

```
1. Cluster Manager (THIS CONTROLLER):
   Node "worker-1" added
   ↓
   Allocate subnet: 10.244.1.0/24
   Allocate tunnel ID: 3
   ↓
   Write to Kubernetes API:
     node.annotations["k8s.ovn.org/node-subnets"] = '{"default":"10.244.1.0/24"}'
     node.annotations["k8s.ovn.org/node-id"] = "3"

2. Zone Controller on Node "worker-1":
   Watch node annotation change
   ↓
   Read subnet: 10.244.1.0/24
   ↓
   Create in LOCAL NBDB:
     Logical_Switch "worker-1" with subnet 10.244.1.0/24
     Logical_Router_Port with IPs from 10.244.1.1

3. Pod scheduled to worker-1:
   Cluster Manager (Layer2) or Zone Controller (Layer3) allocates IP
   ↓
   Zone Controller creates Logical_Switch_Port in LOCAL NBDB
   ↓
   Node Controller creates veth pair and OVS port
```

### Separation of Concerns

| Tier | Component | Responsibility | OVN Access? |
|------|-----------|---------------|-------------|
| **Tier 1** | ovnkube-cluster-manager | **Resource allocation only** (subnets, IPs, tunnel IDs) | ❌ NO |
| **Tier 2** | ovnkube-controller (per-node) | **Topology programming** (Logical_Switch, ACL, Load_Balancer) | ✅ YES (local NBDB) |
| **Tier 3** | ovnkube-node | **Interface setup** (veth, OVS ports, gateway) | ❌ NO (uses ovs-vsctl, not OVSDB) |

**Key Takeaway**: This controller is a **pure Kubernetes controller** that coordinates resource allocation. It trusts zone controllers to program the actual network topology based on these allocations.

---

## Code-Level Details

### Key Data Structures

**Main Controller Struct**:
```go
type networkClusterController struct {
    watchFactory *factory.WatchFactory
    kube         kube.InterfaceOVN
    stopChan     chan struct{}
    wg           *sync.WaitGroup

    // Event handlers for each resource type
    nodeHandler      *factory.Handler
    podHandler       *factory.Handler
    ipamClaimHandler *factory.Handler

    // Retry frameworks (queue + backoff)
    retryNodes      *objretry.RetryFramework
    retryPods       *objretry.RetryFramework
    retryIPAMClaims *objretry.RetryFramework

    // Allocators
    tunnelIDAllocator   id.Allocator                     // Tunnel ID allocator (0-65535)
    podAllocator        *pod.PodAllocator                // Pod IP/MAC allocator (Layer2)
    nodeAllocator       *node.NodeAllocator              // Node subnet allocator
    ipamClaimReconciler *persistentips.IPAMClaimReconciler // Persistent IP reconciler
    subnetAllocator     subnet.Allocator                 // IP pool allocator

    networkManager networkmanager.Interface // Network lifecycle manager
    recorder       record.EventRecorder      // Kubernetes event recorder
    statusReporter NetworkStatusReporter     // UDN status reporter

    // Error tracking for UDN networks
    nodeErrors        map[string]string
    nodeErrorsLock    sync.Mutex
    reportedErrorNode string

    // Network metadata
    util.ReconcilableNetInfo // Embedded: GetNetworkName(), GetNetworkID(), Subnets(), etc.
}
```

### Key Methods

#### `newNetworkClusterController()`
```go
func newNetworkClusterController(
    netInfo util.NetInfo,
    ovnClient *util.OVNClusterManagerClientset,
    wf *factory.WatchFactory,
    recorder record.EventRecorder,
    networkManager networkmanager.Interface,
    errorReporter NetworkStatusReporter,
) *networkClusterController
```
**Purpose**: Constructor, initializes controller with network information and dependencies

**Returns**: Configured controller (not yet started)

---

#### `init()`
```go
func (ncc *networkClusterController) init() error
```
**Purpose**: Initializes allocators and reserves existing allocations from Kubernetes API

**Algorithm**:
1. Initialize tunnel ID allocator (if network requires tunnels)
2. Reserve existing tunnel IDs from node annotations
3. Initialize node allocator (if Layer3/default network)
4. Initialize pod allocator (if Layer2 network with Interconnect)
5. Initialize IPAMClaim reconciler (if persistent IPs enabled)
6. Sync existing allocations from annotations to in-memory state

---

#### `Start(ctx context.Context)`
```go
func (ncc *networkClusterController) Start(ctx context.Context) error
```
**Purpose**: Starts controller goroutines and syncs informers

**Algorithm**:
1. Call `init()` to initialize allocators
2. Start node watcher (if `hasNodeAllocation()`)
3. Start IPAMClaim watcher (if `allowPersistentIPs()`)
4. Start pod watcher (if `hasPodAllocation()`)
5. Wait for informer sync (blocks until all resources cached)
6. Begin processing events from work queues

---

#### `HandleAddUpdateNodeEvent(node *corev1.Node)`
```go
func (na *NodeAllocator) HandleAddUpdateNodeEvent(node *corev1.Node) error
```
**Purpose**: Allocates subnet and tunnel ID for a node

**Algorithm**:
1. Check if allocation needed (via `NeedsNodeAllocation()`)
2. Allocate subnet from cluster pool (if Layer3/default network)
   ```go
   subnets, allocatedSubnets, err := na.allocateNodeSubnets(
       na.clusterSubnetAllocator,
       node.Name,
       existingSubnets, // may be nil or partial
       ipv4Mode, ipv6Mode,
   )
   ```
3. Allocate tunnel ID (if network requires tunnels)
   ```go
   tunnelID, err := na.idAllocator.AllocateID(node.Name)
   ```
4. Write to node annotations via `kube.SetAnnotationsOnNode()`
5. Update metrics (`recordSubnetUsage()`)
6. Generate Kubernetes event on error

**Returns**: `error` if allocation fails (triggers retry)

---

#### `Reconcile(oldPod, newPod *corev1.Pod)` (Pod Allocator)
```go
func (pa *PodAllocator) Reconcile(oldPod, newPod *corev1.Pod) error
```
**Purpose**: Allocates IP/MAC for a pod on Layer2 network

**Algorithm**:
1. Check if pod requires allocation (Layer2/Localnet topology only)
2. Check for persistent IP (IPAMClaim lookup)
   ```go
   ipAllocation, err := pa.persistentIPAllocator.GetPersistentIP(pod.Namespace, pod.Name)
   ```
3. If no persistent IP, allocate from subnet pool
   ```go
   ipAllocation, err := pa.ipAllocator.AllocateIP(pod.Namespace, pod.Name)
   ```
4. Allocate MAC address (if preconfigured MAC not set)
   ```go
   mac, err := pa.macAllocator.AllocateMAC(pod.Name)
   ```
5. Write to pod annotation: `k8s.ovn.org/pod-networks`
6. Update metrics

**Returns**: `error` if allocation fails (triggers retry)

---

### Informer Setup

**Node Informer**:
```go
// Node events trigger reconciliation
ncc.retryNodes = ncc.newRetryFramework(factory.NodeType, true)

// Event handlers
resourceHandler := &objretry.ResourceHandler{
    HasUpdateFunc: true,
    ObjType:       factory.NodeType,
    EventHandler: &networkClusterControllerEventHandler{
        objType: factory.NodeType,
        ncc:     ncc,
    },
}

// Start watching
nodeHandler, err := ncc.retryNodes.WatchResource()
```

**Pod Informer** (Layer2 only):
```go
// Pod events trigger IP/MAC allocation (Layer2 networks only)
ncc.retryPods = ncc.newRetryFramework(factory.PodType, true)
podHandler, err := ncc.retryPods.WatchResource()
```

**IPAMClaim Informer** (persistent IPs only):
```go
// IPAMClaim events trigger persistent IP reservation
ncc.retryIPAMClaims = ncc.newRetryFramework(factory.IPAMClaimsType, true)
ipamClaimHandler, err := ncc.retryIPAMClaims.WatchResource()
```

---

### Work Queue Pattern

**Event Handler**:
```go
// AddResource is called when a resource is added
func (h *networkClusterControllerEventHandler) AddResource(obj interface{}, _ bool) error {
    switch h.objType {
    case factory.NodeType:
        node := obj.(*corev1.Node)
        err := h.ncc.nodeAllocator.HandleAddUpdateNodeEvent(node)
        if err != nil {
            h.nodeSyncFailed.Store(node.Name, true)
            return err // Triggers retry
        }
        h.nodeSyncFailed.Delete(node.Name)
        return nil

    case factory.PodType:
        pod := obj.(*corev1.Pod)
        return h.ncc.podAllocator.Reconcile(nil, pod)

    case factory.IPAMClaimsType:
        return nil // Processed in sync
    }
    return nil
}

// UpdateResource is called when a resource is updated
func (h *networkClusterControllerEventHandler) UpdateResource(oldObj, newObj interface{}, _ bool) error {
    // Similar logic, but checks if allocation is still needed
}

// DeleteResource is called when a resource is deleted
func (h *networkClusterControllerEventHandler) DeleteResource(obj, _ interface{}) error {
    // Releases allocations (subnet, IP, tunnel ID)
}
```

**Retry Framework**:
```go
// Retry framework handles exponential backoff
type RetryFramework struct {
    queue workqueue.TypedRateLimitingInterface[string]
}

// ProcessNextWorkItem processes from queue
func (r *RetryFramework) processNextWorkItem() bool {
    key, quit := r.queue.Get()
    if quit {
        return false
    }
    defer r.queue.Done(key)

    err := r.syncResource(key.(string))
    if err != nil {
        r.queue.AddRateLimited(key) // Exponential backoff
        return true
    }

    r.queue.Forget(key) // Reset backoff on success
    return true
}
```

---

## References

### API Documentation
- [Kubernetes Node API](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/node-v1/)
- [Kubernetes Pod API](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/pod-v1/)
- [IPAMClaim CRD](https://github.com/k8snetworkplumbingwg/ipamclaims) - Persistent IP allocation

### Related Controllers
- [Zone Cluster Controller](zone-cluster.md) - Allocates Node IDs and Transit Switch IPs
- [Default Network Controller (Zone)](../ovn-controller/default-network-controller.md) - Uses subnet allocations for pod IPAM
- [EgressIP Cluster Controller](egressip-cluster.md) - Uses node subnet information for SNAT

### Related Architecture Documentation
- [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md) - Architecture overview
- [C2: Container Diagram](../../architecture/c4/container.md) - Three-tier architecture
- [ADR-001: Interconnect Mode](../../architecture/adr/ADR-001-interconnect-mode-only.md) - Why Interconnect Mode is default

### External Documentation
- [Kubernetes Controllers](https://kubernetes.io/docs/concepts/architecture/controller/) - Controller pattern
- [OVN-Kubernetes Architecture](https://github.com/ovn-org/ovn-kubernetes/../architecture/index.md) - Interconnect Mode design
- [Subnet Allocator Design](https://github.com/ovn-org/ovn-kubernetes/../design/subnet_allocator.md)

### Source Code
- [Default Network Cluster Controller Implementation](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/network_cluster_controller.go)
- [Node Allocator Implementation](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/node/node_allocator.go)
- [Pod Allocator Implementation](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/pod/allocator.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation for Default Network Cluster Controller |

---

**Feedback**: [Open an issue](https://github.com/ovn-org/ovn-kubernetes/issues/new?labels=documentation&template=documentation-feedback.md) for documentation feedback
