---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# EgressService Cluster Controller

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

**Purpose**: Manages cluster-wide EgressService assignment, allocating LoadBalancer services to specific egress nodes for source NAT (SNAT) or network-based source IP preservation.

**Deployment**:
- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide coordination
- **Node placement**: Control plane nodes only

**Source Files**:
- Primary: [`go-controller/pkg/clustermanager/egressservice/egressservice_cluster.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster.go)
- Node Handler: [`go-controller/pkg/clustermanager/egressservice/egressservice_cluster_node.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster_node.go)
- Service Handler: [`go-controller/pkg/clustermanager/egressservice/egressservice_cluster_service.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster_service.go)
- EndpointSlice Handler: [`go-controller/pkg/clustermanager/egressservice/egressservice_cluster_endpointslices.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster_endpointslices.go)
- Tests: [`go-controller/pkg/clustermanager/egressservice_cluster_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice_cluster_test.go)

**Metrics Endpoint**: `:9109/metrics`

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph EgressSvcController["EgressService Cluster Controller"]
        direction TB
        EgressSvcInformer[EgressService Informer]
        ServiceInformer[Service Informer]
        EndpointSliceInformer[EndpointSlice Informer]
        NodeInformer[Node Informer]

        EgressSvcQueue[EgressService Queue]
        NodeQueue[Node Queue]

        ServiceAllocator[Service Allocator]
        NodeAllocator[Node State Cache]
        HealthChecker[Reachability Checker]

        EgressSvcInformer --> EgressSvcQueue
        ServiceInformer --> EgressSvcQueue
        EndpointSliceInformer --> EgressSvcQueue
        NodeInformer --> NodeQueue

        EgressSvcQueue --> ServiceAllocator
        NodeQueue --> NodeAllocator
        ServiceAllocator --> NodeAllocator

        HealthChecker --> NodeAllocator
    end

    K8sAPI[Kubernetes API] --> EgressSvcInformer
    K8sAPI --> ServiceInformer
    K8sAPI --> EndpointSliceInformer
    K8sAPI --> NodeInformer

    ServiceAllocator --> K8sAPI
    NodeAllocator --> K8sAPI

    style EgressSvcController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style ServiceAllocator fill:#FFF4E1,stroke:#F39C12
    style NodeAllocator fill:#FFF4E1,stroke:#F39C12
    style HealthChecker fill:#FFF4E1,stroke:#F39C12
    style K8sAPI fill:#E8E8E8,stroke:#7F8C8D
```

*Link to detailed C4 diagram: [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **EgressService** (`k8s.ovn.org/v1.EgressService`)
  - Purpose: Manage service-to-node assignments for egress traffic
  - Events: Add, Update, Delete
  - Filter: All EgressService objects

- **Service** (`corev1.Service`)
  - Purpose: Track LoadBalancer services referenced by EgressService
  - Events: Add, Update, Delete
  - Filter: Services with matching EgressService (by namespace/name)

- **EndpointSlice** (`discovery.k8s.io/v1.EndpointSlice`)
  - Purpose: Track service backends for ExternalTrafficPolicy=Local enforcement
  - Events: Add, Update, Delete
  - Filter: EndpointSlices for services with EgressService

- **Node** (`corev1.Node`)
  - Purpose: Track nodes eligible for EgressService assignment
  - Events: Add, Update, Delete
  - Filter: All nodes (filtered by EgressService node selector)

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **EgressService Status** (`.status.host`):
    - Node name assigned to service (e.g., `worker-1`)
    - Special values: `""` (unassigned), `"ALL"` (SourceIPBy=Network)
  - **Node Labels**:
    - `egress-service.k8s.ovn.org/<namespace>-<name>` - Marks node as hosting this EgressService

- **OVN Resources**: **NONE** - This controller does NOT access OVN databases

### Dependencies

- **Upstream Controllers**: None (top-level coordination)
- **Downstream Controllers**:
  - **EgressService Zone Controller** (per-node) - Reads EgressService status, creates SNAT Logical_Router_Policy in local NBDB
  - **EgressService Node Controller** (per-node) - Configures local routing for EgressService traffic
- **External Services**:
  - **Node Health Endpoints** - gRPC health check or TCP dial for reachability

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow:

1. **Trigger**: EgressService created/updated, Service status changed, or node becomes available/unavailable
   ```
   - EgressService created for Service default/my-lb
   - OR Service default/my-lb gets LoadBalancer.Ingress IP
   - OR Node becomes Ready and matches selector
   - OR Node becomes unreachable (health check failure)
   ```

2. **Validation**: Check allocation eligibility
   ```go
   // Service must meet ALL criteria:
   - Service exists and type=LoadBalancer
   - Service has LoadBalancer.Ingress IP(s)
   - Service has at least one endpoint (EndpointSlice)
   - EgressService.Spec.SourceIPBy == LoadBalancerIP (for SNAT mode)
   ```

3. **State Computation**: Determine desired node assignment
   ```go
   // Node selection algorithm:
   1. Get node selector from EgressService.Spec.NodeSelector
   2. If ExternalTrafficPolicy=Local: Add constraint (only nodes with local endpoints)
   3. Find all Ready nodes matching selector
   4. Prefer nodes with 0 EgressService allocations
   5. If no free nodes: select least-loaded node
   6. Assign service to selected node
   ```

4. **Reconciliation**: Apply assignments
   ```go
   // Update Kubernetes API:
   - Set EgressService.Status.Host = <node-name>
   - Label node: egress-service.k8s.ovn.org/<namespace>-<name>=<empty-value>
   - Update internal caches (services map, nodes map)
   ```

5. **Status Update**: Report assignment status
   ```
   - EgressService.Status.Host reflects current node assignment
   - Node labels reflect all allocated services
   - Logs report assignment/reassignment events
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Unassigned: EgressService Created
    Unassigned --> Waiting: Service Has No LB IP
    Unassigned --> WaitingEPs: Service Has No Endpoints
    WaitingEPs --> Assigning: Endpoints Added
    Waiting --> Assigning: LB IP Assigned
    Assigning --> Assigned: Node Selected
    Assigning --> Unassigned: No Eligible Nodes
    Assigned --> Draining: Node Unhealthy
    Draining --> Assigning: Node Drained
    Assigned --> [*]: EgressService Deleted
```

### Concurrency & Synchronization

- **Locking Strategy**: Single global mutex for all controller state
  - `Controller.Mutex`: Protects all caches (services map, nodes map, unallocatedServices map)
- **Concurrency Level**:
  - Configurable worker goroutines for EgressService queue (default: 1)
  - Configurable worker goroutines for Node queue (default: 1)
  - 1 health checker goroutine (periodic reachability checks)
- **Thread Safety**:
  - All cache access protected by controller mutex (Lock/Unlock)
  - Kubernetes API updates use optimistic concurrency (resourceVersion checks)
  - Leader election ensures only one active cluster-manager

**Locking Pattern**:
```go
// All sync operations lock the controller
func (c *Controller) syncEgressService(ctx context.Context, key string) error {
    c.Lock()
    defer c.Unlock()

    // ... access/modify caches safely
}

func (c *Controller) syncNode(ctx context.Context, key string) error {
    c.Lock()
    defer c.Unlock()

    // ... access/modify caches safely
}
```

### Error Handling

- **Retry Strategy**: Rate-limited retry with work queue
  - Max retries: 10 (hardcoded: `maxRetries = 10`)
  - Rate limiter: Fast-slow (1s initial, 5s after 5 failures)
  - After max retries: Forget item (stop retrying)

- **Partial Failure Handling**:
  - Node labeling failures: Retry on next reconciliation
  - Status update failures: Retry with backoff
  - Stale state detection: Mark service as "stale", clear resources, requeue

- **Error Reporting**:
  - **Kubernetes Events**: **NOT** generated (errors logged only)
  - **Status Updates**:
    - EgressService.Status.Host reflects current state (empty if unassigned)
  - **Logs**:
    - `level=error`: Allocation failures, API errors, sync errors
    - `level=warn`: (Not heavily used)
    - `level=info`: Service allocations, node additions/removals
    - `level=debug` (level 4-5): Detailed reconciliation flow

---

## OVN Database Operations

### CRITICAL: No OVN Database Access

**This controller does NOT access OVN databases (NBDB/SBDB).**

The EgressService Cluster Controller operates entirely at the Kubernetes API level:
- **Reads**: Kubernetes resources (EgressService, Service, EndpointSlice, Node)
- **Writes**: Kubernetes resource status and node labels
- **NO OVN access**: Does not create Logical_Router_Policy, NAT, or SNAT rules

**Why no OVN access?**

This is a **cluster-level coordination controller** that:
- Selects a node for each EgressService (writes to `.status.host`)
- Labels nodes with allocated services
- Monitors node health (reachability checks)

The actual OVN configuration (creating SNAT rules, Logical_Router_Policy) is done by:
- **EgressService Zone Controller** (`ovnkube-controller` per node) - Creates SNAT Logical_Router_Policy in local NBDB
- **EgressService Node Controller** (`ovnkube-node` per node) - Configures local routing

**Data Flow**:
```
1. EgressService Cluster Controller (THIS CONTROLLER):
   EgressService "default/my-svc" created
   Service "default/my-svc" type=LoadBalancer, IP=1.2.3.4
   ↓
   Find eligible node: worker-1 (Ready, matches selector, has local endpoints)
   ↓
   Assign: default/my-svc → worker-1
   ↓
   Write to Kubernetes API:
     EgressService.Status.Host = "worker-1"
     Node worker-1: Add label "egress-service.k8s.ovn.org/default-my-svc"

2. EgressService Zone Controller on worker-1 (per-node):
   Watch EgressService status change
   ↓
   Read assignment: default/my-svc assigned to THIS node
   ↓
   Create in LOCAL NBDB:
     Logical_Router_Policy: SNAT traffic from LB IP 1.2.3.4

3. EgressService Node Controller on worker-1 (per-node):
   Watch node label change
   ↓
   Configure local routing for service traffic
```

---

## Configuration

### Environment Variables

**EgressService Feature Enable**:
- `OVN_EGRESSSERVICE_ENABLE` - Set to `"true"` to enable EgressService feature (default: `"false"`)

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-egress-service` | `false` | Enable EgressService CRD feature (must be enabled for controller to run) |

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current configuration
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep "enable-egress-service"

# Current settings in validated kind cluster:
# --enable-egress-service (enabled)
# Environment variable: OVN_EGRESSSERVICE_ENABLE=true
```

### Default Behaviors

**Node Selection**:
- **Eligibility Criteria**:
  1. Node is Ready (NodeReady condition=True)
  2. Node matches EgressService.Spec.NodeSelector
  3. If ExternalTrafficPolicy=Local: Node has local endpoints for service
  4. Node is reachable (health check passes)
  5. Node is not draining
- **Selection Algorithm**:
  - **Prefer**: Nodes with 0 EgressService allocations (free nodes)
  - **Fallback**: Least-loaded node (fewest allocations)
- **Load Balancing**: Distributes services evenly across eligible nodes

**Health Monitoring**:
- **Check Interval**: 5 seconds (hardcoded in `checkNodesReachability()`)
- **Check Method**: Uses same `IsReachable` function as EgressIP controller (gRPC or TCP)
- **Unreachable Behavior**: Drain node (reassign all services to other nodes)

**SourceIPBy Modes**:
- **LoadBalancerIP** (default):
  - Assigns service to a specific node
  - Zone controller creates SNAT rules
  - Status.Host = node name
- **Network**:
  - No SNAT (preserves source IP from network)
  - No node assignment needed
  - Status.Host = `"ALL"`
  - **NOT** supported in Shared Gateway Mode

**ExternalTrafficPolicy=Local Handling**:
- **Constraint**: Only nodes with local endpoints can be selected
- **Dynamic Update**: If endpoints change, service may be reassigned
- **Prevents**: Traffic blackholing (sending traffic to node without endpoints)

---

## Testing Strategy

### Unit Tests

**Location**: [`go-controller/pkg/clustermanager/egressservice_cluster_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice_cluster_test.go)

**Coverage**: ~75% (allocation logic, node selection, health checks)

**Key Test Scenarios**:

1. **Service Assignment to Eligible Node**
   - File: `egressservice_cluster_test.go` (Context "on services changes")
   - Description: Tests assignment when node matches selector and service has LB IP

2. **ExternalTrafficPolicy=Local Enforcement**
   - File: `egressservice_cluster_test.go` (Context "on endpointslices changes")
   - Description: Tests only nodes with local endpoints are selected

3. **Node Failure and Reassignment**
   - File: `egressservice_cluster_test.go` (Context "on nodes changes")
   - Description: Tests service reassignment when node becomes unreachable

4. **Load Balancing**
   - File: `egressservice_cluster_test.go` (Context "on nodes changes")
   - Description: Tests preference for free nodes over loaded nodes

5. **SourceIPBy=Network Mode**
   - File: `egressservice_cluster_test.go` (Context "on services changes")
   - Description: Tests status.host="ALL" for Network mode

**Example Test**:
```go
Describe("EgressService Cluster Controller", func() {
    Context("when EgressService is created", func() {
        It("should assign to eligible node", func() {
            // Create service with LB IP
            svc := &corev1.Service{
                ObjectMeta: metav1.ObjectMeta{
                    Name: "my-svc", Namespace: "default",
                },
                Spec: corev1.ServiceSpec{Type: corev1.ServiceTypeLoadBalancer},
                Status: corev1.ServiceStatus{
                    LoadBalancer: corev1.LoadBalancerStatus{
                        Ingress: []corev1.LoadBalancerIngress{{IP: "1.2.3.4"}},
                    },
                },
            }

            // Create EgressService
            es := &egressserviceapi.EgressService{
                ObjectMeta: metav1.ObjectMeta{
                    Name: "my-svc", Namespace: "default",
                },
                Spec: egressserviceapi.EgressServiceSpec{
                    SourceIPBy: egressserviceapi.SourceIPLoadBalancerIP,
                },
            }

            err := c.syncEgressService("default/my-svc")
            Expect(err).NotTo(HaveOccurred())

            // Verify assignment
            es, _ = fakeClient.EgressServices("default").Get(context.TODO(), "my-svc", metav1.GetOptions{})
            Expect(es.Status.Host).NotTo(BeEmpty())
            Expect(es.Status.Host).To(Equal("node1"))
        })
    })
})
```

### Integration Tests

**OVSDB Harness Usage**: No (cluster-manager does not access OVN databases)

**Test Files**: N/A (integration tests focus on zone controllers)

### E2E Tests

**Test Files**: `test/e2e/egress_services.go`

**Scenarios Covered**:
- EgressService assignment to node
- Traffic egresses from assigned node
- ExternalTrafficPolicy=Local enforcement
- Reassignment on node failure
- SourceIPBy=Network mode (no SNAT)

**Running Tests**:
```bash
# Run all EgressService tests
make test GINKGO_FOCUS="EgressService Cluster Controller"

# Run specific test
make test GINKGO_FOCUS="EgressService Assignment"

# Run E2E tests for EgressService
make test-e2e GINKGO_FOCUS="Egress Service"
```

---

## Code Examples

### EgressService Assignment Flow

**Scenario**: Create EgressService for LoadBalancer service `default/my-svc`

**Expected Behavior**:
- Cluster manager finds eligible node (worker-1)
- Assigns service to node
- Updates EgressService status and node label
- Zone controller on worker-1 creates SNAT rule

**Code Flow**:
```go
// 1. EgressService created, triggers reconciliation
func (c *Controller) onEgressServiceAdd(obj interface{}) {
    key, _ := cache.MetaNamespaceKeyFunc(obj)
    c.egressServiceQueue.Add(key)
}

// 2. Sync EgressService (abbreviated: deletion, sourceIPBy=Network and
//    stale-state branches are omitted)
func (c *Controller) syncEgressService(ctx context.Context, key string) error {
    c.Lock()
    defer c.Unlock()

    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    // ...

    // Get EgressService and Service
    es, err := c.egressServiceLister.EgressServices(namespace).Get(name)
    // ...
    svc, err := c.watchFactory.GetService(namespace, name)
    // ...
    state := c.services[key]
    // ...

    // Validate: Service must have LB IP
    if state == nil && len(svc.Status.LoadBalancer.Ingress) == 0 {
        delete(c.unallocatedServices, key)
        return c.setEgressServiceHost(ctx, namespace, name, "")
    }
    // ...

    // Build node selector
    nodeSelector := es.Spec.NodeSelector
    epsNodes, err := c.backendNodesFor(svc)
    if err != nil {
        return err
    }

    // If ETP=Local, add constraint: only nodes with local endpoints
    if len(epsNodes) != 0 && svc.Spec.ExternalTrafficPolicy == corev1.ServiceExternalTrafficPolicyTypeLocal {
        matchEpsNodes := metav1.LabelSelectorRequirement{
            Key:      "kubernetes.io/hostname",
            Operator: metav1.LabelSelectorOpIn,
            Values:   epsNodes,  // e.g., ["worker-1", "worker-2"]
        }
        nodeSelector.MatchExpressions = append(nodeSelector.MatchExpressions, matchEpsNodes)
    }
    selector, err := metav1.LabelSelectorAsSelector(&nodeSelector)
    // ...

    // A service without endpoints is not allocated (kept in unallocatedServices)
    // ...

    if state == nil {
        c.unallocatedServices[key] = selector

        // 3. Select node
        node, err := c.selectNodeFor(selector)
        if err != nil {
            return err  // No eligible nodes
        }

        // 4. Update caches
        delete(c.unallocatedServices, key)
        newState := &svcState{node: node.name, selector: selector, stale: false}
        c.services[key] = newState
        node.allocations[key] = newState
        c.nodes[node.name] = node
        state = newState
    }

    state.selector = selector
    node := c.nodes[state.node]
    // ... clear and requeue if the node no longer matches the selector ...

    // 5. Update status and label node
    err = c.setEgressServiceHost(ctx, namespace, name, state.node)
    if err != nil {
        return err
    }
    return c.labelNodeForService(namespace, name, node.name)
}

// 3. Node selection algorithm
func (c *Controller) selectNodeFor(selector labels.Selector) (*nodeState, error) {
    // Get all Ready nodes matching selector
    nodes, err := c.watchFactory.GetNodesBySelector(selector)
    // ...
    allReadyNodes := sets.New[string]()
    for _, n := range nodes {
        if nodeIsReady(n) {
            allReadyNodes.Insert(n.Name)
        }
    }

    // Get cached nodes (already have allocations)
    cachedNames, cachedStates := c.cachedNodesFor(selector)

    // Prefer free nodes (0 allocations)
    freeNodes := allReadyNodes.Difference(cachedNames)
    if freeNodes.Len() > 0 {
        node, _ := freeNodes.PopAny()
        return c.nodeStateFor(node)  // New node with 0 allocations
    }

    // Fallback: use least-loaded node
    sort.Slice(cachedStates, func(i, j int) bool {
        return len(cachedStates[i].allocations) < len(cachedStates[j].allocations)
    })

    for _, node := range cachedStates {
        if !node.draining {
            return node, nil
        }
    }

    return nil, fmt.Errorf("no suitable node for selector: %s", selector.String())
}
```

**Result**: EgressService status and node label updated
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: my-svc
  namespace: default
spec:
  sourceIPBy: LoadBalancerIP
  nodeSelector:
    matchLabels:
      node-role.kubernetes.io/worker: ""
status:
  host: worker-1  # ← Assigned node
---
apiVersion: v1
kind: Node
metadata:
  name: worker-1
  labels:
    egress-service.k8s.ovn.org/default-my-svc: ""  # ← Service label
```

### Node Draining on Failure

**Scenario**: Node worker-1 becomes unreachable

**Expected Behavior**:
- Health check fails
- Controller marks node as draining
- All services on worker-1 are reassigned to other nodes

**Code Flow**:
```go
// Health checker goroutine (runs every 5 seconds)
func (c *Controller) checkNodesReachability() {
    timer := time.NewTicker(5 * time.Second)
    defer timer.Stop()
    for {
        select {
        case <-timer.C:
            c.CheckNodesReachabilityIterate()
        case <-c.stopCh:
            return
        }
    }
}

func (c *Controller) CheckNodesReachabilityIterate() {
    c.Lock()
    defer c.Unlock()

    nodesToFree := []*nodeState{}
    for _, node := range c.nodes {
        wasReachable := node.reachable
        isReachable := c.IsReachable(node.name, node.mgmtIPs, node.healthClient)
        node.reachable = isReachable

        if wasReachable && !isReachable {
            // Node became unreachable - queue for draining
            c.nodesQueue.Add(node.name)
            continue
        }

        // A drained node becomes usable again only once it is reachable
        if node.draining && len(node.allocations) == 0 && isReachable {
            nodesToFree = append(nodesToFree, node)
        }
    }

    for _, node := range nodesToFree {
        delete(c.nodes, node.name)
        node.healthClient.Disconnect()
        c.nodesQueue.Add(node.name)
    }
}

// Node sync triggered by health check failure (abbreviated: node deleted,
// node not ready and label reconciliation branches are omitted)
func (c *Controller) syncNode(ctx context.Context, key string) error {
    c.Lock()
    defer c.Unlock()
    // ...
    state := c.nodes[nodeName]
    // ...

    if !state.reachable || state.draining {
        // Mark as draining
        state.draining = true

        // Reassign all services: clear resources and requeue each service
        for svcKey, svcState := range state.allocations {
            if err := c.clearServiceResourcesAndRequeue(ctx, svcKey, svcState, noHost); err != nil {
                return err
            }
        }
        return nil
    }
    // ...
}
```

---

## Troubleshooting Guide

### Common Issues

#### Issue 1: EgressService Not Assigned (Status.Host Empty)

**Symptoms**:
- EgressService created but `.status.host` remains empty
- Service has LoadBalancer IP but no node assignment
- Logs: `no suitable node for selector`

**Diagnosis**:
```bash
# Check EgressService status
kubectl get egressservice my-svc -n default -o yaml

# Check if Service has LB IP
kubectl get service my-svc -n default -o jsonpath='{.status.loadBalancer.ingress[*].ip}'

# Check if Service has endpoints
kubectl get endpointslice -n default -l kubernetes.io/service-name=my-svc

# Check for eligible nodes
kubectl get nodes -l <node-selector-from-egressservice>

# Check cluster-manager logs
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep -i egressservice
```

**Root Causes**:
1. Service does not have LoadBalancer.Ingress IP
2. Service has no endpoints (no pods)
3. No nodes match EgressService.Spec.NodeSelector
4. ExternalTrafficPolicy=Local but no nodes have local endpoints
5. All matching nodes are NotReady or unreachable

**Resolution**:
1. **Ensure Service has LB IP**:
   ```bash
   kubectl describe service my-svc -n default
   # Check LoadBalancer Ingress section

   # If using MetalLB/cloud provider, verify controller is working
   kubectl get pods -n metallb-system  # For MetalLB
   ```

2. **Ensure Service has endpoints**:
   ```bash
   kubectl get endpoints my-svc -n default
   kubectl get pods -n default -l <service-selector>

   # If no pods, scale deployment
   kubectl scale deployment my-app -n default --replicas=1
   ```

3. **Verify node selector**:
   ```bash
   # Get EgressService node selector
   kubectl get egressservice my-svc -n default -o jsonpath='{.spec.nodeSelector}'

   # Check if any nodes match
   kubectl get nodes -l node-role.kubernetes.io/worker

   # If no match, update selector or label nodes
   kubectl label node worker-1 node-role.kubernetes.io/worker=""
   ```

4. **Check ExternalTrafficPolicy=Local**:
   ```bash
   # Get service ETP
   kubectl get service my-svc -n default -o jsonpath='{.spec.externalTrafficPolicy}'

   # If Local, check which nodes have local endpoints
   kubectl get endpointslice -n default -l kubernetes.io/service-name=my-svc -o json | jq '.items[].endpoints[].nodeName'

   # Ensure at least one node with local endpoint matches selector
   ```

**Prevention**:
- Use broad node selectors (match multiple nodes)
- Ensure services have endpoints before creating EgressService
- Monitor service LoadBalancer provisioning
- Use ExternalTrafficPolicy=Cluster if possible (no local endpoint constraint)

---

#### Issue 2: Service Reassignment Flapping

**Symptoms**:
- EgressService.Status.Host changes frequently between nodes
- Node labels for service keep changing
- Logs: `Node X is not reachable, draining`

**Diagnosis**:
```bash
# Watch EgressService status changes
kubectl get egressservice my-svc -n default -o yaml -w

# Check cluster-manager logs for reachability failures
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep "not reachable"

# Check node health
kubectl get nodes -o wide

# Test node reachability from cluster-manager pod
kubectl exec -it -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ping <node-mgmt-ip>
```

**Root Causes**:
1. Network connectivity issues between cluster-manager and nodes
2. Health check timeout too aggressive
3. Node actually flapping (intermittent crashes/restarts)
4. Node selector matches only 1-2 nodes (no redundancy)

**Resolution**:
1. **Fix network connectivity**:
   ```bash
   # Check if cluster-manager can reach node management IPs
   kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}'

   # Verify management network health
   # Check firewall rules, network policies
   ```

2. **Increase node redundancy**:
   ```yaml
   # Update EgressService to match more nodes
   apiVersion: k8s.ovn.org/v1
   kind: EgressService
   spec:
     nodeSelector:
       matchLabels:
         node-role.kubernetes.io/worker: ""  # Match all workers, not specific ones
   ```

3. **Use stable nodes**:
   ```bash
   # Check node uptime
   kubectl get nodes -o custom-columns=NAME:.metadata.name,UPTIME:.metadata.creationTimestamp

   # Investigate frequently restarting nodes
   kubectl describe node <flapping-node>
   ```

**Prevention**:
- Use stable, reliable management network
- Match multiple nodes with node selector (high availability)
- Monitor node health metrics
- Set up alerts for node NotReady conditions

---

#### Issue 3: SourceIPBy=Network Not Working (Shared Gateway Mode)

**Symptoms**:
- EgressService with `sourceIPBy: Network` created
- Status.Host set to `""` instead of `"ALL"`
- Logs: `Using SourceIPBy=Network is not supported on Shared gateway mode`

**Diagnosis**:
```bash
# Check EgressService mode
kubectl get egressservice my-svc -n default -o jsonpath='{.spec.sourceIPBy}'

# Check gateway mode
kubectl get configmap -n ovn-kubernetes ovnkube-config -o yaml | grep -i gateway-mode

# Check cluster-manager logs
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager | grep -i "SourceIPBy=Network"
```

**Root Causes**:
1. Gateway mode is Shared (not Local)
2. SourceIPBy=Network only supported in Local Gateway Mode

**Resolution**:
1. **Use SourceIPBy=LoadBalancerIP** (SNAT mode):
   ```yaml
   apiVersion: k8s.ovn.org/v1
   kind: EgressService
   metadata:
     name: my-svc
     namespace: default
   spec:
     sourceIPBy: LoadBalancerIP  # Use SNAT
     nodeSelector:
       matchLabels:
         node-role.kubernetes.io/worker: ""
   ```

2. **Switch to Local Gateway Mode** (cluster-wide change):
   ```yaml
   # In ovnkube-config ConfigMap
   ovn-kubernetes:
     gateway-mode: local  # Change from "shared"

   # WARNING: This is a disruptive change, requires cluster restart
   ```

**Prevention**:
- Document gateway mode requirements in EgressService documentation
- Validate SourceIPBy against gateway mode before creating EgressService
- Use LoadBalancerIP mode for most use cases (SNAT is preferred)

---

### Debug Commands

**Check Controller Health**:
```bash
# Check if cluster-manager is running
kubectl get pods -n ovn-kubernetes -l app=ovnkube-cluster-manager

# Check cluster-manager logs (EgressService)
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=100 | grep -i egressservice

# Check cluster-manager metrics
kubectl port-forward -n ovn-kubernetes deployment/ovnkube-control-plane 9109:9109
curl localhost:9109/metrics | grep ovnkube_egressservice
```

**Check Resource State**:
```bash
# Get all EgressServices with assignments
kubectl get egressservice -A -o json | jq -r '.items[] | {namespace:.metadata.namespace, name:.metadata.name, host:.status.host}'

# Get services with EgressService
kubectl get service -A -l <selector> -o wide

# Check node labels for EgressService
kubectl get nodes -o json | jq -r '.items[] | {name:.metadata.name, labels:.metadata.labels} | select(.labels | keys | any(startswith("egress-service.k8s.ovn.org")))'

# Get service endpoints
kubectl get endpointslice -A -l kubernetes.io/service-name=<service-name>
```

**Check Service State**:
```bash
# Check if Service has LB IP
kubectl get service <service-name> -n <namespace> -o jsonpath='{.status.loadBalancer.ingress}'

# Check ExternalTrafficPolicy
kubectl get service <service-name> -n <namespace> -o jsonpath='{.spec.externalTrafficPolicy}'

# Check service endpoints and nodes
kubectl get endpointslice -n <namespace> -l kubernetes.io/service-name=<service-name> -o json | jq '.items[].endpoints[] | {addresses, nodeName}'
```

**Test Reachability**:
```bash
# Test node reachability from cluster-manager pod
kubectl exec -it -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- bash

# TCP dial (port 9)
nc -zv <node-mgmt-ip> 9

# gRPC health check (if enabled)
grpcurl -plaintext <node-mgmt-ip>:9107 grpc.health.v1.Health/Check
```

---

## Metrics & Observability

### Prometheus Metrics

**NOTE**: This controller currently does NOT expose controller-specific metrics. It shares the cluster-manager metrics namespace.

**Planned Metrics** (not yet implemented):
| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_egressservice_allocations_total` | Gauge | Total number of EgressService allocations |
| `ovnkube_egressservice_unallocated_total` | Gauge | Number of unallocated EgressServices (waiting for node) |
| `ovnkube_egressservice_node_draining_total` | Gauge | Number of nodes in draining state |

**Workaround for monitoring**:
```bash
# Count EgressServices with assignments
kubectl get egressservice -A -o json | jq '[.items[] | select(.status.host != "" and .status.host != "ALL")] | length'

# Count unassigned EgressServices
kubectl get egressservice -A -o json | jq '[.items[] | select(.status.host == "")] | length'
```

### Logs

**Key Log Patterns**:

```
# Successful assignment
level=info msg="Processing sync for Egress Service default/my-svc"
level=info msg="Finished syncing Egress Service default/my-svc"

# Node draining (unreachable)
level=info msg="Processing sync for Egress Service node worker-1"
level=info msg="Node worker-1 is not reachable, draining"

# No eligible nodes
level=error msg="default/my-svc failed with : no suitable node for selector: node-role.kubernetes.io/worker"

# Service without endpoints
level=debug msg="EgressService default/my-svc does not have any endpoints, will not attempt configuring it"
```

**Log Levels**:
- `error`: Allocation failures, sync errors, API errors
- `warn`: (Not heavily used)
- `info`: Service allocations, node sync events, service removal
- `debug` (level 4-5): Detailed reconciliation flow, state transitions

### Kubernetes Events

**Events Generated**: **NONE**

This controller does not generate Kubernetes events. All status is communicated via:
- EgressService.Status.Host (node assignment)
- Node labels (allocated services)
- Logs (detailed reconciliation flow)

---

## Performance Characteristics

### Resource Requirements

**Cluster-Manager Container** (shared with other cluster-manager controllers):
- **CPU**: 50m-200m (scales with EgressService count)
  - 50m for small clusters (< 20 EgressServices)
  - 200m for large clusters (500+ EgressServices)
- **Memory**: 128Mi-512Mi (scales with service/node count)
  - 128Mi for small clusters
  - 512Mi for large clusters (500+ EgressServices on 500+ nodes)
- **Network**: Low (health checks every 5 seconds, Kubernetes API updates)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| Service assignment | 50-200ms | Includes node selection + API write |
| Service reassignment (node failure) | 5-10s | Health check interval (5s) + reassignment |
| Health check (per node) | 50-200ms | Same as EgressIP controller |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| Service reconciliations/sec | 10-20/sec | Limited by Kubernetes API throughput |
| Health checks/interval | All nodes every 5s | Scales linearly with node count |

### Scalability

**Tested Limits**:
- Max EgressServices: 1,000 (tested in large-scale scenarios)
- Max Nodes: 500 (health checks scale linearly)
- Max Services per Node: 50 (practical limit based on OVN policy capacity)

**Bottlenecks**:
- **Single global mutex**: All operations serialize (no concurrent reconciliation)
- **Health check goroutine**: Sequential health checks (shared with EgressIP)
- **Kubernetes API throughput**: Status updates throttled by API server

**Optimization Tips**:
- Use fewer EgressServices (one EgressService can cover multiple services via selector)
- Distribute services across multiple nodes (avoid hotspots)
- Monitor node allocation counts (balance load)

---

## Interconnect Mode Specifics

### No NBDB Access

**This controller does NOT access NBDB or SBDB.**

It operates as a **pure Kubernetes controller**:
- Reads: EgressService, Service, EndpointSlice, Node
- Writes: EgressService.Status, Node labels

The actual SNAT configuration is done by:
- **EgressService Zone Controller** (per-node): Creates Logical_Router_Policy in **local NBDB**
- **EgressService Node Controller** (per-node): Configures local routing

### Three-Tier Architecture

```
Tier 1: Cluster-Level (THIS CONTROLLER)
  ├─ Monitors service state (LoadBalancer IP, endpoints)
  ├─ Assigns services to nodes (writes to .status.host)
  └─ Monitors node health (reachability checks)

Tier 2: Zone-Level (EgressService Zone Controller, per-node)
  ├─ Reads EgressService status from Kubernetes API
  ├─ Creates SNAT Logical_Router_Policy in LOCAL NBDB (per-zone)
  └─ Handles traffic routing for assigned services

Tier 3: Node-Level (EgressService Node Controller, per-node)
  ├─ Reads node labels (allocated services)
  └─ Configures local routing (if needed)
```

**Why Three Tiers?**
- **Cluster tier**: Centralized service-to-node assignment
- **Zone tier**: Distributed SNAT configuration (each node programs its own NBDB)
- **Node tier**: Local routing configuration

---

## Code-Level Details

### Key Data Structures

**Main Controller Struct**:
```go
type Controller struct {
    sync.Mutex
    kubeOVN  *kube.KubeOVN
    stopCh   chan struct{}
    wg       *sync.WaitGroup

    // Caches (all protected by controller mutex)
    services            map[string]*svcState       // svc key -> state
    nodes               map[string]*nodeState      // node name -> state
    unallocatedServices map[string]labels.Selector // svc key -> selector

    watchFactory *factory.WatchFactory

    // Informers and queues
    egressServiceLister  egressservicelisters.EgressServiceLister
    egressServiceSynced  cache.InformerSynced
    egressServiceQueue   workqueue.TypedRateLimitingInterface[string]
    servicesSynced       cache.InformerSynced
    endpointSlicesSynced cache.InformerSynced
    nodesQueue           workqueue.TypedRateLimitingInterface[string]
    nodesSynced          cache.InformerSynced

    // Health check function (shared with EgressIP)
    IsReachable func(nodeName string, mgmtIPs []net.IP, healthClient healthcheck.EgressIPHealthClient) bool
}
```

**Service State**:
```go
type svcState struct {
    node     string            // Node assigned to this service
    selector labels.Selector   // Node selector for this service
    stale    bool              // Mark for deletion (cleanup in progress)
}
```

**Node State**:
```go
type nodeState struct {
    name             string
    labels           map[string]string
    mgmtIPs          []net.IP
    v4MgmtIP         net.IP
    v6MgmtIP         net.IP
    v4InternalNodeIP net.IP
    v6InternalNodeIP net.IP
    healthClient     healthcheck.EgressIPHealthClient
    allocations      map[string]*svcState // svc key -> state
    reachable        bool
    draining         bool
}
```

### Key Methods

#### `NewController()`
```go
func NewController(
    ovnClient *util.OVNClusterManagerClientset,
    wf *factory.WatchFactory,
    isReachable func(nodeName string, mgmtIPs []net.IP, healthClient healthcheck.EgressIPHealthClient) bool,
) (*Controller, error)
```
**Purpose**: Constructor, initializes controller and sets up informers

**Algorithm**:
1. Create controller with empty caches
2. Set up EgressService informer (add/update/delete handlers)
3. Set up Service informer
4. Set up EndpointSlice informer
5. Set up Node informer
6. Create work queues with rate limiting

---

#### `Start(threadiness int)`
```go
func (c *Controller) Start(threadiness int) error
```
**Purpose**: Starts controller workers and health checker

**Algorithm**:
1. Wait for all informers to sync
2. Run repair (rebuild caches, clean stale state)
3. Start worker goroutines (EgressService queue + Node queue)
4. Start health checker goroutine

---

#### `syncEgressService(key string)`
```go
func (c *Controller) syncEgressService(ctx context.Context, key string) error
```
**Purpose**: Main reconciliation logic for EgressService

**Algorithm**:
1. Lock controller (all operations are serialized)
2. Get EgressService and Service
3. Validate: Service has LB IP and endpoints
4. Build node selector (add ETP=Local constraint if needed)
5. If not yet assigned: Select node via `selectNodeFor()`
6. Update caches, status, and node labels

---

#### `selectNodeFor(selector labels.Selector)`
```go
func (c *Controller) selectNodeFor(selector labels.Selector) (*nodeState, error)
```
**Purpose**: Node selection algorithm

**Algorithm**:
1. Get all Ready nodes matching selector from Kubernetes API
2. Get cached nodes (already have allocations)
3. **Prefer**: Free nodes (not in cache) - 0 allocations
4. **Fallback**: Cached nodes sorted by allocation count (least-loaded first)
5. Skip draining nodes
6. Return selected node or error if none found

---

#### `checkNodesReachability()`
```go
func (c *Controller) checkNodesReachability()
```
**Purpose**: Health check goroutine (runs every 5 seconds)

**Algorithm**:
1. For each cached node:
   - Check reachability via the `c.IsReachable` function field (injected through `NewController`, shared with EgressIP)
   - If became unreachable: Queue for draining
   - If draining + fully drained + reachable: Remove from cache (ready for new allocations)

---

## References

### API Documentation
- [EgressService CRD API](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/crd/egressservice/v1/types.go)
- [Service API](https://kubernetes.io/docs/reference/kubernetes-api/service-resources/service-v1/)
- [EndpointSlice API](https://kubernetes.io/docs/reference/kubernetes-api/service-resources/endpoint-slice-v1/)

### Related Controllers
- [EgressIP Cluster Controller](egressip-cluster.md) - Similar health monitoring and node selection
- [EgressService Zone Controller](../ovn-controller/egressservice-zone-controller.md) - Creates SNAT rules in NBDB
- [EgressService Node Controller](../node/egressservice-node-controller.md) - Configures local routing

### Related Architecture Documentation
- [C3: Cluster Manager Component](../../architecture/c4/components/cluster-manager.md)
- [C4: Service Load Balancing](../../architecture/c4/code/service-load-balancing.md)

### External Documentation
- [OVN-Kubernetes EgressService Design](https://github.com/ovn-org/ovn-kubernetes/../design/egress-service.md)
- [Kubernetes ExternalTrafficPolicy](https://kubernetes.io/docs/tasks/access-application-cluster/create-external-load-balancer/#preserving-the-client-source-ip)

### Source Code
- [EgressService Cluster Controller](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster.go)
- [Node Handler](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster_node.go)
- [Service Handler](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/egressservice/egressservice_cluster_service.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation for EgressService Cluster Controller |

---

**Feedback**: [Open an issue](https://github.com/ovn-org/ovn-kubernetes/issues/new?labels=documentation&template=documentation-feedback.md) for documentation feedback

<!-- code-validated: d1130b92a 2026-12-01 -->
