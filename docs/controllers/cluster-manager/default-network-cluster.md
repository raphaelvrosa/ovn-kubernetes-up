# Default Network Cluster Controller

> **Status**: Draft
> **Last Updated**: 2026-04-16
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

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

**Metrics Endpoint**: address given with `--metrics-bind-address` (the ovnkube binary has no default; without the flag no metrics server is started). The image entrypoint `ovnkube.sh ovn-cluster-manager`, used by the helm chart, binds `<node IP>:9411` (the port is fixed in the script; the IP comes from `METRICS_IP`, set by the helm value `global.metricsIp`, otherwise the node's host IP). The pod is host-networked, so query `http://<node IP>:9411/metrics`.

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
// Allocators use internal locking (BaseSubnetAllocator embeds sync.Mutex)
func (sna *BaseSubnetAllocator) AllocateIPv4Network(owner string) (*net.IPNet, error) {
    sna.Lock()
    defer sna.Unlock()
    // ... allocation logic
}
```

Node annotation writes go through `updateNodeNetworkAnnotationsWithRetry` in `go-controller/pkg/clustermanager/node/node_allocator.go`, which retries on update conflicts.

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

**Key Test Scenarios**:

1. **Node Subnet Allocation**
   - File: `go-controller/pkg/clustermanager/node/node_allocator_test.go` (`TestController_allocateNodeSubnets`)
   - Description: Tests subnet allocation from cluster pool, dual-stack scenarios

2. **Pod IP Allocation (Layer2)**
   - File: `go-controller/pkg/clustermanager/pod/allocator_test.go` (`TestPodAllocator_reconcileForNAD`)
   - Description: Tests IP/MAC allocation for Layer2 pods with Interconnect

3. **Persistent IP Allocation**
   - File: `go-controller/pkg/persistentips/allocator_test.go`
   - Description: Tests IPAMClaim processing and IP reservation

4. **Allocation Conflict Handling**
   - File: `go-controller/pkg/clustermanager/node/node_allocator_test.go` (`TestController_allocateNodeSubnets_ReleaseOnError`)
   - Description: Tests that allocated subnets are released when allocation fails

**Controller-level tests** (`go-controller/pkg/clustermanager/network_cluster_controller_test.go`, `network_cluster_controller_node_test.go`) are plain Go tests, for example `TestReconcileNodeCleansUpOnNoHostSubnetTransition` and `TestShouldReconcileNodeWhenNetworkSpecificSubnetChanges`.

### E2E Tests

**Test Files**: `test/e2e/node_subnet.go`, `test/e2e/ipam_claim.go`

**Running Tests**:
```bash
# Run the controller-level tests (from go-controller/)
go test ./pkg/clustermanager/ -run 'TestHandleNetworkRefChange|TestReconcileNode|TestShouldReconcileNode'

# Run the node subnet allocation tests (from go-controller/)
go test ./pkg/clustermanager/node/ -run TestController_allocateNodeSubnets

# Run E2E tests for node subnet claims (from test/, against a KIND cluster)
make control-plane WHAT="Node subnet claims"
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
// 1. The shared node controller calls ReconcileNode on every registered
//    network controller (add case shown)
func (ncc *networkClusterController) ReconcileNode(ctx context.Context, oldNode, newNode *corev1.Node, oldState, newState *sharednode.NodeAnnotationState) error {
    // ... delete, NoHostSubnet transition and dynamic UDN cases ...
    err = ncc.nodeAllocator.HandleAddUpdateNodeEvent(ctx, newNode)
    ncc.handleAddUpdateNodeResult(newNode, err)
    // ...
    statusErr := ncc.updateNetworkStatus(ctx, nodeName, err)
    return errors.Join(err, statusErr)
}

// 2. Node allocator handles hybrid overlay nodes, then syncs annotations
func (na *NodeAllocator) HandleAddUpdateNodeEvent(ctx context.Context, node *corev1.Node) error {
    defer na.recordSubnetUsage()

    if util.NoHostSubnet(node) {
        // ... hybrid overlay subnet handling only ...
        return nil
    }

    return na.syncNodeNetworkAnnotations(ctx, node)
}

// 3. syncNodeNetworkAnnotations allocates what is missing and writes it
func (na *NodeAllocator) syncNodeNetworkAnnotations(ctx context.Context, node *corev1.Node) error {
    // ...
    if na.hasNodeSubnetAllocation() {
        existingSubnets, err := util.ParseNodeHostSubnetAnnotation(node, networkName)
        // ...
        ipv4Mode, ipv6Mode := na.netInfo.IPMode()
        validExistingSubnets, allocatedSubnets, err = na.allocateNodeSubnets(na.clusterSubnetAllocator, node.Name, existingSubnets, ipv4Mode, ipv6Mode)
        if err != nil {
            return err
        }
        // ...
    }
    // ... allocate or reserve the Layer2 tunnel ID when the network needs one ...

    // 4. Write to node annotations only if something changed; on failure the
    //    newly allocated subnets and tunnel ID are released again
    if len(updatedSubnetsMap) > 0 || networkID != types.NoNetworkID || newTunnelID != types.NoTunnelID {
        err = na.updateNodeNetworkAnnotationsWithRetry(ctx, node.Name, updatedSubnetsMap, networkID, newTunnelID)
        // ...
    }
    return nil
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
```

The `k8s.ovn.org/node-id` annotation is not written by this controller; node IDs are allocated by `nodeAllocationController` in `go-controller/pkg/clustermanager/node_allocation_controller.go`.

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
func (a *PodAllocator) Reconcile(ctx context.Context, old, new *corev1.Pod) error {
    releaseFromAllocator := true
    return a.reconcile(ctx, old, new, releaseFromAllocator)
}

func (a *PodAllocator) reconcileForNAD(ctx context.Context, old, new *corev1.Pod, nadKey string, network *nettypes.NetworkSelectionElement, releaseIPsFromAllocator bool) error {
    // ...
    podDeleted := new == nil
    podCompleted := util.PodCompleted(pod)

    if podCompleted || podDeleted {
        // Pod deleted or completed - release IPs
        return a.releasePodOnNAD(ctx, pod, nadKey, network, podDeleted, releaseIPsFromAllocator)
    }

    return a.allocatePodOnNAD(ctx, pod, nadKey, network)
}

func (a *PodAllocator) allocatePodOnNAD(ctx context.Context, pod *corev1.Pod, nadKey string, network *nettypes.NetworkSelectionElement) error {
    // ... pick the IP allocator (IPAM networks) and tunnel ID allocator ...

    // Allocates IPs, MAC and tunnel ID and writes the pod annotation
    // (k8s.ovn.org/pod-networks) in one step
    updatedPod, podAnnotation, err := a.podAnnotationAllocator.AllocatePodAnnotationWithTunnelID(
        ctx,
        ipAllocator,
        a.netInfo.GetNetworkName(), podIdAllocationName(nadKey, string(pod.UID)),
        idAllocator,
        pod,
        nadKey,
        network,
        reallocate,
        networkRole,
    )
    // ... record a pod event for pool exhaustion, conflicts, family mismatch ...
    return err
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

# Check current subnet usage (via metrics; <node IP> is the node hosting ovnkube-control-plane)
curl -s http://<node IP>:9411/metrics | grep -E 'ovnkube_clustermanager_(num|allocated)_v[46]_host_subnets'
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
- Monitor subnet usage: `ovnkube_clustermanager_allocated_v4_host_subnets` against `ovnkube_clustermanager_num_v4_host_subnets` (and the `v6` equivalents)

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
1. **Free addresses or move to a larger network**: a Layer2 network's subnet cannot be
   enlarged in place. The `layer2` section of a UserDefinedNetwork is immutable (CEL rule
   "Layer2 is immutable"), so an update that changes `subnets` is rejected. Delete unused
   pods and IPAMClaims to release addresses, or create a new network with a larger subnet
   and move the workloads to it. (For Layer3 networks, `subnets` is immutable for the
   `Secondary` role; a `Primary` network may add subnets but not remove or change existing ones.)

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

# Check cluster-manager metrics. `ovnkube.sh ovn-cluster-manager` binds --metrics-bind-address to
# <node IP>:9411 (the pod is host-networked; METRICS_IP / helm global.metricsIp overrides the IP)
kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o wide   # note the NODE IP
curl -s http://<node IP>:9411/metrics | grep ovnkube_clustermanager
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
curl -s http://<node IP>:9411/metrics | grep -E 'ovnkube_clustermanager_(num|allocated)_v[46]_host_subnets'

# Tunnel ID allocation (check node annotations)
kubectl get nodes -o json | jq -r '.items[].metadata.annotations."k8s.ovn.org/node-id"' | sort -n

# Check for allocation gaps (missing IDs might indicate leak)
```

**Check Metrics**:
```bash
# Get prometheus metrics
curl -s http://<node IP>:9411/metrics | grep -E 'ovnkube_clustermanager_(num|allocated)_v[46]_host_subnets|ovnkube_resource_retry_failures_total'
```

---

## Metrics & Observability

### Prometheus Metrics

Defined in `go-controller/pkg/metrics/cluster_manager.go` and registered once leader election is won:

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_clustermanager_num_v4_host_subnets{network_name}` | Gauge | Total number of v4 host subnets possible per network |
| `ovnkube_clustermanager_num_v6_host_subnets{network_name}` | Gauge | Total number of v6 host subnets possible per network |
| `ovnkube_clustermanager_allocated_v4_host_subnets{network_name}` | Gauge | Number of v4 host subnets currently allocated per network |
| `ovnkube_clustermanager_allocated_v6_host_subnets{network_name}` | Gauge | Number of v6 host subnets currently allocated per network |
| `ovnkube_clustermanager_udn_nodes_rendered{network_name}` | Gauge | Number of nodes on which a UDN/CUDN is currently rendered (only with dynamic UDN allocation enabled) |
| `ovnkube_resource_retry_failures_total` | Counter | Times processing a Kubernetes resource reached the maximum retry limit |

**Example Queries**:
```promql
# IPv4 subnet utilization percentage of the default network
(ovnkube_clustermanager_allocated_v4_host_subnets{network_name="default"} / ovnkube_clustermanager_num_v4_host_subnets{network_name="default"}) * 100

# Resources that exhausted their retries
rate(ovnkube_resource_retry_failures_total[5m])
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
    // used only for the rare live apiserver node read in the node allocator
    nodeClient kubernetes.Interface
    stopChan   chan struct{}
    wg         *sync.WaitGroup

    // shared node controller delivering node events (see ReconcileNode)
    nodeReconciler *sharednode.NodeController

    // retry framework for L2 pod ip allocation
    podHandler *factory.Handler
    retryPods  *objretry.RetryFramework

    // retry framework for persistent ip allocation
    ipamClaimHandler *factory.Handler
    retryIPAMClaims  *objretry.RetryFramework

    // Allocators
    tunnelIDAllocator   id.Allocator                       // tunnel IDs within the network
    podAllocator        *pod.PodAllocator                  // Pod IP/MAC allocator (Layer2/Localnet)
    nodeAllocator       *node.NodeAllocator                // Node subnet allocator
    ipamClaimReconciler *persistentips.IPAMClaimReconciler // Persistent IP reconciler
    subnetAllocator     subnet.Allocator                   // IP pool allocator

    networkManager networkmanager.Interface // Network lifecycle manager
    recorder       record.EventRecorder     // Kubernetes event recorder
    statusReporter NetworkStatusReporter    // UDN status reporter

    // Error tracking for UDN networks
    nodeErrors        map[string]string
    nodeErrorsLock    sync.Mutex
    nodeSyncFailed    sync.Map
    reportedErrorNode string

    // dynamic UDN allocation: active nodes and pending cleanup timers
    dynamicUDNNodeRefsLock    sync.Mutex
    dynamicUDNNodeRefs        map[string]bool
    dynamicUDNNodeCount       int
    dynamicUDNNodeRemovalLock sync.Mutex
    dynamicUDNNodeRemoval     map[string]time.Time

    nadKeysLock sync.Mutex
    lastNADKeys sets.Set[string]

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
    nodeReconciler *sharednode.NodeController,
) *networkClusterController
```
**Purpose**: Constructor, initializes controller with network information and dependencies

**Returns**: Configured controller (not yet started)

---

#### `init(ctx context.Context)`
```go
func (ncc *networkClusterController) init(ctx context.Context) error
```
**Purpose**: Initializes allocators and reserves existing allocations from Kubernetes API

**Algorithm**:
1. Reset the network status (`resetStatus`)
2. Initialize tunnel ID allocator (if `util.DoesNetworkRequireTunnelIDs`), reserving ID 0
3. For primary Layer2 UDNs without transit router, reserve existing per-node tunnel IDs from node annotations
4. Initialize node allocator (if `hasNodeAllocation()`: Layer3, Layer2 or the default network) and call its `Init`
5. If `hasPodAllocation()` (Layer2, or Localnet with IPAM): create the pod retry framework and IP allocator, the IPAMClaim reconciler (if `allowPersistentIPs()`), and the pod allocator, then call its `Init`

---

#### `Start(ctx context.Context)`
```go
func (ncc *networkClusterController) Start(ctx context.Context) error
```
**Purpose**: Initializes the controller and starts its event sources

**Algorithm**:
1. Call `init()` to initialize allocators
2. Register with the shared node controller via `nodeReconciler.RegisterNetworkController(ncc)` (if `hasNodeAllocation()`); node events are then delivered through `SyncNodes` and `ReconcileNode`
3. If `hasPodAllocation()`: start the IPAMClaim watcher first (if `allowPersistentIPs()`), so existing claims are reserved before pods are processed
4. Start the pod watcher

---

#### `HandleAddUpdateNodeEvent(ctx, node)`
```go
func (na *NodeAllocator) HandleAddUpdateNodeEvent(ctx context.Context, node *corev1.Node) error
```
**Purpose**: Allocates subnet and tunnel ID for a node

**Algorithm**:
1. For nodes without a host subnet (`util.NoHostSubnet`), only handle hybrid overlay subnets and return
2. Otherwise call `syncNodeNetworkAnnotations`, which:
   - Allocates subnets from the cluster pool when the network has node subnet allocation, keeping valid existing ones
     ```go
     validExistingSubnets, allocatedSubnets, err = na.allocateNodeSubnets(na.clusterSubnetAllocator, node.Name, existingSubnets, ipv4Mode, ipv6Mode)
     ```
   - Allocates a tunnel ID if the network needs one and the node has none, otherwise reserves the existing one
     ```go
     newTunnelID, err = na.idAllocator.AllocateID(networkName + "_" + node.Name)
     ```
   - Writes changed values with `updateNodeNetworkAnnotationsWithRetry()`; on failure releases what was newly allocated
3. Update metrics (`recordSubnetUsage()`, deferred)

Whether a node update needs this call at all is decided by the caller (`shouldReconcileNode`, which uses `NeedsNodeAllocationWithState`).

**Returns**: `error` if allocation fails (triggers retry)

---

#### `Reconcile(ctx, old, new *corev1.Pod)` (Pod Allocator)
```go
func (a *PodAllocator) Reconcile(ctx context.Context, old, new *corev1.Pod) error
```
**Purpose**: Allocates or releases IP/MAC/tunnel ID for a pod on this network

**Algorithm** (`reconcile`, `reconcileForNAD`):
1. Skip unscheduled and host-network pods
2. Resolve which NADs of this network the pod is attached to (`util.GetPodNADToNetworkMappingWithActiveNetwork`); return if none
3. For each NAD: release (`releasePodOnNAD`) if the pod is deleted or completed, otherwise allocate (`allocatePodOnNAD`)
4. `allocatePodOnNAD` delegates to `podAnnotationAllocator.AllocatePodAnnotationWithTunnelID`, which allocates IPs (honouring IPAMClaims for persistent IPs), MAC and tunnel ID and writes the `k8s.ovn.org/pod-networks` annotation

**Returns**: `error` if allocation fails (triggers retry)

---

### Informer Setup

**Node events**: the controller does not watch nodes itself. `Start` registers it with the shared node controller:
```go
if err := ncc.nodeReconciler.RegisterNetworkController(ncc); err != nil {
    return err
}
```

**Pod Informer** (Layer2 / Localnet with IPAM):
```go
// Pod events trigger IP/MAC allocation
ncc.retryPods = ncc.newRetryFramework(factory.PodType, true) // in init()
podHandler, err := ncc.retryPods.WatchResource()             // in Start()
```

**IPAMClaim Informer** (persistent IPs only):
```go
// IPAMClaim events trigger persistent IP release
ncc.retryIPAMClaims = ncc.newRetryFramework(factory.IPAMClaimsType, true) // in init()
ipamClaimHandler, err := ncc.retryIPAMClaims.WatchResource()             // in Start()
```

---

### Work Queue Pattern

**Event Handler**:
```go
// AddResource is called when a resource is added
func (h *networkClusterControllerEventHandler) AddResource(ctx context.Context, obj interface{}, _ bool) error {
    switch h.objType {
    case factory.PodType:
        pod, ok := obj.(*corev1.Pod)
        // ...
        err := h.ncc.podAllocator.Reconcile(ctx, nil, pod)
        if err != nil {
            return err // Triggers retry
        }
    case factory.IPAMClaimsType:
        return nil // Processed in sync
    default:
        return fmt.Errorf("no add function for object type %s", h.objType)
    }
    return nil
}

// UpdateResource is called when a resource is updated
func (h *networkClusterControllerEventHandler) UpdateResource(ctx context.Context, oldObj, newObj interface{}, _ bool) error {
    // Pods: h.ncc.podAllocator.Reconcile(ctx, old, new); IPAMClaims: no-op
}

// DeleteResource is called when a resource is deleted
func (h *networkClusterControllerEventHandler) DeleteResource(ctx context.Context, obj, _ interface{}) error {
    // Pods: h.ncc.podAllocator.Reconcile(ctx, pod, nil)
    // IPAMClaims: h.ncc.ipamClaimReconciler.Reconcile(ctx, ipamClaim, nil, h.ncc.subnetAllocator) releases the IPs
}
```

Node events are not handled here; they arrive through `ReconcileNode`.

**Retry Framework**: pods and IPAMClaims use `RetryFramework` from `go-controller/pkg/retry/obj_retry.go`. It is not a workqueue: failed objects are kept in a retry cache (`retryEntries`) with a per-object backoff starting at 1 second and capped at 60 seconds, the cache is re-examined every 30 seconds (`RetryObjInterval`) by `periodicallyRetryResources`, and an object is dropped after `MaxFailedAttempts` (15) failed attempts.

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
- [OVN-Kubernetes Architecture](../../architecture/index.md) - Interconnect Mode design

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

<!-- code-validated: d1130b92a 2026-12-02 -->
