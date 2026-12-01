---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Services Controller

> **Status**: Complete
> **Last Updated**: 2026-04-17
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Implements Kubernetes Service load balancing by creating and managing OVN Load_Balancer resources that distribute traffic across pod endpoints using OVN's native load balancing capabilities.

**Deployment**:
- **Component**: ovnkube-controller
- **Replicas**: 1 per node (DaemonSet)
- **Scope**: Per-zone (creates Load_Balancers in local NBDB)

**API Version**: N/A (watches core Kubernetes Service and EndpointSlice resources)

**Source Files**:
- Primary: `go-controller/pkg/ovn/controller/services/services_controller.go`
- Load Balancer Operations: `go-controller/pkg/ovn/controller/services/loadbalancer.go`
- Configuration Building: `go-controller/pkg/ovn/controller/services/lb_config.go`
- Node Tracking: `go-controller/pkg/ovn/controller/services/node_info.go` (`nodeInfo`, `nodeInfoForNetwork`) and the node event handlers in `services_controller.go` (`onNodeAdd`, `onNodeUpdate`, `onNodeDelete`)
- Repair Controller: `go-controller/pkg/ovn/controller/services/repair.go`
- Template Variables: `go-controller/pkg/ovn/controller/services/svc_template_var.go`
- Tests: `go-controller/pkg/ovn/controller/services/*_test.go`

**Metrics Endpoint**: :9108/metrics

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["Services Controller"]
        direction TB
        Main[Main Controller]
        NodeTracker[Node Event Handlers]
        ConfigBuilder[LB Config Builder]
        LBReconciler[LB Reconciler]
        Repair[Repair Controller]
        TemplateManager[Template Manager]

        Main --> NodeTracker
        Main --> ConfigBuilder
        Main --> LBReconciler
        Main --> Repair
        Main --> TemplateManager
    end

    K8sAPI[Kubernetes API] --> Main
    K8sAPI --> NodeTracker

    NBDB[(Local NBDB)] <--> LBReconciler
    NBDB <--> TemplateManager
    NBDB <--> Repair

    ConfigBuilder --> LBReconciler
    NodeTracker -.->|Node Changes| Main

    style Controller fill:#e1f5ff
    style NBDB fill:#fff4e1
```

*Link to detailed C4 diagram: [architecture/c4/components/ovn-controller.md](../../architecture/c4/components/ovn-controller.md)*

### Watches

Resources monitored by this controller:

- **Services**
  - Purpose: Create/update/delete OVN Load_Balancers for service endpoints
  - Events: Add, Update, Delete
  - Handler: `onServiceAdd` / `onServiceUpdate` / `onServiceDelete`
  - Filter: Only ClusterIP and NodePort services (not ExternalName or Headless)

- **EndpointSlices**
  - Purpose: Update Load_Balancer backends when endpoints change
  - Events: Add, Update, Delete
  - Handler: `onEndpointSliceAdd` / `onEndpointSliceUpdate` / `onEndpointSliceDelete`
  - Filter:
    - Default network: Only EndpointSlices created by Kubernetes (not mirrored)
    - UDN: Only mirrored EndpointSlices for this network

- **Nodes**
  - Purpose: Track node switches and gateway routers for Load_Balancer attachment
  - Events: Add, Update, Delete
  - Handler: `onNodeAdd` / `onNodeUpdate` / `onNodeDelete`. For every registered network they rebuild the per-network `nodeInfo` map and enqueue all services of that network when the node information changed

### Manages

Resources created/updated by this controller:

- **OVN Logical Resources** (in local NBDB):

  - **Load_Balancer**:
    - Cluster-wide LBs: Attached to all node switches via Load_Balancer_Group
    - Per-node LBs: Attached to specific node gateway routers
    - Template LBs: Use Chassis_Template_Var for dynamic per-chassis backends
    - External IDs: `k8s.ovn.org/owner: <namespace>/<service-name>`, `k8s.ovn.org/kind: Service`

  - **Load_Balancer_Group**:
    - Cluster LB Group: Contains all node switches and gateway routers
    - Switch LB Group: Contains all node switches only
    - Router LB Group: Contains all gateway routers only

  - **Chassis_Template_Var** (if templates enabled):
    - Per-chassis template variables mapping to node IPs
    - Variables: `NODEIP_IPv4_<n>`, `NODEIP_IPv6_<n>` (one per host address, stored in the row of the local chassis)
    - Used for NodePort backends pointing to node IPs

- **Kubernetes Resources**: None (read-only controller)

### Dependencies

- **Upstream Controllers**:
  - Default Network Controller (creates node switches and gateway routers)
  - EndpointSlice Mirror Controller (creates mirrored EndpointSlices for UDNs)

- **Downstream Controllers**: None (OVN datapath consumes Load_Balancers)

- **External Services**:
  - **Local NBDB** (per-zone OVN Northbound database)
  - **OVN ovn-northd** (compiles Load_Balancers into SBDB flows)

---

## Reconciliation Logic

### Controller Initialization

**Startup Sequence** (`Run`):

1. **Node Handler Start**:
   ```
   - Register event handlers for Node changes (onNodeAdd/onNodeUpdate/onNodeDelete)
   - Build initial per-network node info map (switches, gateway routers, chassis IDs)
   - Wait for the node handler to sync
   ```

2. **Service and EndpointSlice Handlers**:
   ```
   - Register event handlers for Services
   - Register event handlers for EndpointSlices (with network filter)
   - Wait for informer cache sync
   ```

3. **Repair Controller** (`repair.runBeforeSync`, runs once on startup when `runRepair` is set):
   ```
   - List all existing Load_Balancers in NBDB
   - Find stale Load_Balancers (no corresponding Service in cache)
   - Delete stale Load_Balancers
   - Upgrade old Load_Balancer formats (if needed)
   ```

4. **Cache Initialization**:
   ```
   - Build `alreadyApplied` cache from existing NBDB Load_Balancers
   - Maps service keys to current LB configurations
   - Used for short-circuit if service config hasn't changed
   ```

5. **Initial Enqueue**:
   ```
   - Mark startup as done
   - Enqueue all services of every registered network
   ```

6. **Worker Start**:
   ```
   - Start N worker goroutines (the default network controller passes 5)
   - Each worker processes services from work queue
   - Workers run concurrently but serialize per-service
   ```

**Additional networks**: `Run` only bootstraps the default network. Primary user-defined network controllers share the same `Controller` instance and add their network with `RegisterNetwork(netInfo, NetworkOptions{...})`, which creates a per-network `networkState` (node info, `alreadyApplied` cache, repair bookkeeping), optionally runs the repair for that network, and enqueues its services. Work queue keys are scoped as `<network>|<namespace>/<name>`. `DeregisterNetwork` removes the network state.

### Service Reconciliation Algorithm

**Trigger**: Service Add/Update/Delete or EndpointSlice change

**Service Delete** (or transition to unsupported type):

1. **Load Balancer Deletion**:
   ```
   - Lookup service in `alreadyApplied` cache
   - If Load_Balancers exist:
     - Call EnsureLBs with empty desired LB list
     - EnsureLBs deletes all LBs with matching external IDs
   - Remove service from `alreadyApplied` cache
   ```

**Service Add/Update** (`syncService`):

1. **Validation**:
   ```
   - Skip if service type is ExternalName (no ClusterIP)
   - Skip if service is Headless (ClusterIP = None)
   - Skip if ClusterIP not set
   - For UDN-enabled services on default network: Configure special routing
   ```

2. **Endpoint Discovery**:
   ```
   - List EndpointSlices for service using label selector
   - Filter by network:
     - Default network: Use Kubernetes-generated EndpointSlices
     - UDN: Use mirrored EndpointSlices (created by EndpointSlice Mirror Controller)
   - Extract ready endpoints (pods with condition Ready=true)
   - Group endpoints by node (for per-node load balancers)
   ```

3. **Configuration Building** (`buildServiceLBConfigs`):
   ```
   - Determine required LB types based on service and cluster config:
     a. Cluster-wide configs: For ClusterIP (all nodes can reach)
     b. Per-node configs: For NodePort with local traffic policy
     c. Template configs: For NodePort with template variable support

   - Build LB rules:
     - Source: Service ClusterIP:Port or NodeIP:NodePort
     - Targets: Pod IPs and Ports from ready endpoints

   - Apply service-specific options:
     - Session affinity (if enabled)
     - Reject (send TCP RST if no endpoints)
     - Skip SNAT (for externalTrafficPolicy: Local)
   ```

4. **Load Balancer Building**:
   ```
   - Convert abstract configs to concrete Load_Balancer objects:

     a. Cluster LBs:
        - Name: "Service_<namespace>/<name>_<protocol>_cluster"
        - VIPs: {"<clusterIP>:<port>": "<endpoints>"}
        - Attached to: cluster Load_Balancer_Group (all switches/routers)

     b. Template LBs (if Chassis_Template_Var supported):
        - Name: "Service_<namespace>/<name>_<protocol>_node_switch_template_<family>"
                and "Service_<namespace>/<name>_<protocol>_node_router_template_<family>"
        - VIPs: {"^NODEIP_IPv4_0:30000": "<endpoints>"} (uses template vars)
        - Templates: Map chassis IDs to node IPs
        - Attached to: cluster switch / cluster router Load_Balancer_Group

     c. Per-Node LBs:
        - Name: "Service_<namespace>/<name>_<protocol>_node_router_<node>" (also node_switch_<node>,
                node_router+switch_<node>, node_local_router_<node>)
        - VIPs: {"<nodeIP>:<nodePort>": "<local-endpoints>"}
        - Attached to: specific node gateway router
   ```

5. **Short-Circuit Check**:
   ```
   - Compare built LBs with `alreadyApplied` cache
   - If identical (ignoring UUIDs), skip reconciliation
   - Avoids unnecessary NBDB transactions for no-op changes
   ```

6. **Load Balancer Reconciliation** (`EnsureLBs`):
   ```
   - Build NBDB operations:
     a. Create new Load_Balancers (if not exist)
     b. Update existing Load_Balancers (if changed)
     c. Delete stale Load_Balancers (exist in cache but not in desired state)
     d. Create/update Chassis_Template_Var (for template LBs)
     e. Attach/detach LBs to/from switches, routers, groups

   - Execute all operations in single NBDB transaction (atomic)
   - Transaction ensures no partial state visible to datapath
   ```

7. **Cache Update**:
   ```
   - Update `alreadyApplied` cache with new LB configuration
   - Cache used for future short-circuit checks
   ```

### Node Tracker Algorithm

**Purpose**: Tracks node topology changes and triggers service reconciliation. There is no separate node tracker object: the services `Controller` registers its own node event handlers and keeps the result per network in `networkState.nodeInfosByName`.

**Node Add/Update** (`onNodeAdd` / `onNodeUpdate` → `updateNodeForNetwork`, once per registered network):

1. **Change Filtering** (updates only):
   ```
   - Ignore the update unless one of these changed:
     - the node subnet annotation (for the network)
     - the L3 gateway annotation
     - the host CIDRs annotation
     - the "no host subnet" state
   ```

2. **Topology Discovery** (`nodeInfoForNetwork`):
   ```
   - Extract node information from the Node object and its annotations:
     - Node switch name (network scoped)
     - Gateway router name (network scoped, empty if the gateway is disabled)
     - Chassis ID (from the L3 gateway annotation)
     - L3 gateway addresses, host addresses, pod subnets, management IPs
   - A node without a valid host subnet for the network is removed instead
   ```

3. **Node Info Caching** (`syncNodeInfoMapForNetwork`):
   ```
   - If the node info is unchanged, stop here
   - Replace the network's nodeInfosByName map
   - Cached for use in LB config building
   ```

4. **Template Variable Update** (only when templates are in use for the network):
   ```
   - Recompute the node IP templates for the local node's chassis
     (NODEIP_IPv4_<n> / NODEIP_IPv6_<n>, one per host address)
   - Create or update the Chassis_Template_Var rows in NBDB
   - Used by template Load_Balancers for NodePort VIPs
   ```

5. **Full Service Reconciliation**:
   ```
   - Enqueue ALL services of the network for reconciliation
   - Necessary because:
     - New node may affect per-node LBs
     - Template variables changed (NodePort VIPs)
   ```

**Node Delete** (`onNodeDelete` → `removeNodeForNetwork`):

1. **Node Info Removal**:
   ```
   - Remove node from the network's nodeInfosByName map
   ```

2. **Full Service Reconciliation**:
   ```
   - Enqueue ALL services of the network for reconciliation
   - Per-node LBs for this node are no longer part of the desired state
   ```

`RequestFullSync` does the same resync for the default network on demand: it refreshes the local node info and node IP templates and enqueues all services.

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Uninitialized: Controller Start
    Uninitialized --> WaitingForNodeTracker: Register Node Handlers
    WaitingForNodeTracker --> WaitingForInformers: Node Handler Synced
    WaitingForInformers --> RunningRepair: Informers Synced
    RunningRepair --> CachingExisting: Repair Complete
    CachingExisting --> Active: Cache Initialized

    Active --> ReconcilingService: Service/EndpointSlice Event
    ReconcilingService --> Active: Service Reconciled

    Active --> FullReconciliation: Node Topology Change
    FullReconciliation --> Active: All Services Reconciled

    Active --> [*]: Stop Signal
```

### Concurrency & Synchronization

- **Locking Strategy**: Multiple locks for different data structures, held per network in `networkState`
  - **nodeInfoRWLock**: Protects `nodeInfosByName`, `nodeInfo`, `nodeIPv4Templates`, `nodeIPv6Templates`
  - **alreadyAppliedRWLock**: Protects `alreadyApplied` cache
  - **Lock order**: If both needed, always take `nodeInfoRWLock` first, then `alreadyAppliedRWLock`
  - **Work queue**: Rate-limiting queue with deduplication (per-service serialization)

- **Concurrency Level**: 5 worker goroutines (the `workers` argument of `Run`)
  - Each worker processes services from shared queue
  - Workers do NOT process same service concurrently (queue guarantees)
  - Safe to modify `alreadyApplied[key]` without lock across workers (key uniquely hashed to one worker)

- **Thread Safety**:
  - **NBDB client**: Thread-safe, transactions provide isolation
  - **Informer listers**: Read-only, thread-safe
  - **Work queue**: Thread-safe, handles concurrent adds

**Example**:
```go
// Lock order example (state is the *networkState of the service's network)
state.nodeInfoRWLock.RLock()
defer state.nodeInfoRWLock.RUnlock()

// ... use state.nodeInfosByName ...

state.alreadyAppliedRWLock.RLock()
existingLBs := state.alreadyApplied[key]
state.alreadyAppliedRWLock.RUnlock()

state.alreadyAppliedRWLock.Lock()
state.alreadyApplied[key] = newLBs
state.alreadyAppliedRWLock.Unlock()
```

### Error Handling

- **Retry Strategy**: Exponential backoff via rate-limiting queue
  - Max retries: 15 (sequence: 5ms, 10ms, 20ms, 40ms, 80ms, ..., 82s)
  - After max retries: Drop from queue, log warning
  - Rate limiter: Per-item exponential backoff with base delay 5ms

- **Partial Failure Handling**:
  - **NBDB transaction failure**: Retry service reconciliation with backoff
  - **EndpointSlice not found**: Skip this EndpointSlice, use others
  - **Template creation failure**: Retry entire service reconciliation
  - **Load_Balancer attachment failure**: Retry entire transaction

- **Error Reporting**:
  - Kubernetes Events: Generated for persistent failures (via event recorder)
  - Service Status: Not updated (Service status controlled by endpoints controller)
  - Logs: Error logs with service key, operation, error details
  - Metrics: Requeue counter, sync latency histogram

**Example**:
```go
// Retry handling
func (c *Controller) handleErr(err error, key string) {
    // key is "<network>|<namespace>/<name>"
    networkName, serviceKey := parseScopedServiceQueueKey(key)
    // ...
    if err == nil {
        // ... (ends the config duration recording)
        c.queue.Forget(key)
        return
    }

    metrics.MetricRequeueServiceCount.Inc()

    if c.queue.NumRequeues(key) < maxRetries {
        klog.V(2).InfoS("Error syncing service, retrying", "service", klog.KRef(ns, name), "err", err)
        c.queue.AddRateLimited(key) // Exponential backoff
        return
    }

    klog.Warningf("Dropping service %q out of the queue for network=%s: %v", serviceKey, networkName, err)
    c.queue.Forget(key)
    utilruntime.HandleError(err)
}
```

---

## Load Balancer Types

### Cluster-Wide Load Balancers

**Purpose**: Distribute ClusterIP traffic across all pod endpoints

**Characteristics**:
- Attached to cluster Load_Balancer_Group (includes all switches and routers)
- VIP: Service ClusterIP and Port
- Backends: All ready pod endpoints (regardless of node)
- Created for: All services with ClusterIP

**Example**:
```
Service: default/nginx (ClusterIP: 10.96.100.10, Port: 80)
Endpoints: 10.244.0.5:8080 (node1), 10.244.1.10:8080 (node2)

Load_Balancer:
  Name: Service_default/nginx_TCP_cluster
  VIPs: {"10.96.100.10:80": "10.244.0.5:8080,10.244.1.10:8080"}
  Protocol: TCP
  External_IDs: {"k8s.ovn.org/owner": "default/nginx", "k8s.ovn.org/kind": "Service"}
  Attached to: cluster_lb_group
```

### Template Load Balancers

**Purpose**: Distribute NodePort traffic using template variables for per-chassis backends

**Characteristics**:
- Uses Chassis_Template_Var for dynamic VIP resolution
- VIP: Template variable referencing node IP (e.g., `^NODEIP_IPv4_0:30000`)
- Backends: All ready pod endpoints
- Created for: NodePort services when templates supported

**Example**:
```
Service: default/nginx (NodePort: 30000)
Chassis_Template_Var:
  - chassis1: {NODEIP_IPv4_0: 192.168.1.10}
  - chassis2: {NODEIP_IPv4_0: 192.168.1.20}

Load_Balancer:
  Name: Service_default/nginx_TCP_node_router_template_IPv4
  VIPs: {"^NODEIP_IPv4_0:30000": "10.244.0.5:8080,10.244.1.10:8080"}
  Protocol: TCP
  Options: {"template": "true", "address_family": "ipv4"}
  External_IDs: {"k8s.ovn.org/owner": "default/nginx"}
  Attached to: cluster router Load_Balancer_Group

Effective VIPs per chassis:
  - On chassis1: 192.168.1.10:30000 → 10.244.0.5:8080,10.244.1.10:8080
  - On chassis2: 192.168.1.20:30000 → 10.244.0.5:8080,10.244.1.10:8080
```

**Why Templates**: Avoids creating per-node Load_Balancers for every NodePort service (reduces NBDB bloat)

### Per-Node Load Balancers

**Purpose**: Distribute NodePort traffic to local endpoints only (externalTrafficPolicy: Local)

**Characteristics**:
- Attached to specific node gateway router
- VIP: Node external IP and NodePort
- Backends: Only endpoints on THIS node
- Created for: NodePort services with `externalTrafficPolicy: Local`

**Example**:
```
Service: default/nginx (NodePort: 30000, externalTrafficPolicy: Local)
Node: worker-1 (IP: 192.168.1.10)
Local Endpoints: 10.244.0.5:8080, 10.244.0.6:8080

Load_Balancer:
  Name: Service_default/nginx_TCP_node_router_worker-1
  VIPs: {"192.168.1.10:30000": "10.244.0.5:8080,10.244.0.6:8080"}
  Protocol: TCP
  Options: {"skip_snat": "true"} // Preserve source IP
  External_IDs: {"k8s.ovn.org/owner": "default/nginx"}
  Attached to: GR_worker-1 (gateway router)
```

**Why Per-Node**:
- Preserves source IP (no SNAT)
- Ensures local traffic policy (traffic stays on node where it arrives)

---

## Load Balancer Options

### Session Affinity

**Service Spec**: `sessionAffinity: ClientIP`, `sessionAffinityConfig.clientIP.timeoutSeconds: 10800`

**OVN Configuration**:
```
Load_Balancer Options: {"affinity_timeout": "10800"}
```

**Behavior**: OVN tracks client IP and consistently routes to same backend for duration

### Reject on No Endpoints

**Service Spec**: (Always enabled for better UX)

**OVN Configuration**:
```
Load_Balancer Options: {"reject": "true"}
```

**Behavior**: OVN sends TCP RST (or ICMP port unreachable for UDP) if no backends available

### Skip SNAT

**Service Spec**: `externalTrafficPolicy: Local`

**OVN Configuration**:
```
Load_Balancer Options: {"skip_snat": "true"}
```

**Behavior**: OVN does not SNAT traffic, preserving original source IP

### Empty LB Events

**Service Spec**: (Enabled when service has no endpoints)

**OVN Configuration**:
```
Load_Balancer Options: {"event": "true"}
```

**Behavior**: OVN generates events visible in SBDB for monitoring

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OVN_CONTROLLER_METRICS_BIND_ADDRESS` | `:9108` | Metrics server bind address |

### Feature Gates

| Gate | Default | Description |
|------|---------|-------------|
| N/A | N/A | No feature gates, always enabled |

### Default Behaviors

- **Load Balancer Groups**: Enabled if OVN version supports (recommended)
- **Template Variables**: Enabled if OVN version supports Chassis_Template_Var
- **Worker count**: 4 workers
- **Retry limit**: 15 retries with exponential backoff

---

## Testing Strategy

### Unit Tests

**Location**: `go-controller/pkg/ovn/controller/services/*_test.go`

**Coverage**: ~70%

**Key Test Scenarios**:

1. **Service Creation with ClusterIP**
   - File: `services_controller_test.go` (`TestSyncServices`)
   - Description: Validates cluster-wide Load_Balancer creation for ClusterIP service

2. **Service with NodePort**
   - File: `services_controller_test.go` (`TestSyncServices`), `lb_config_test.go` (`Test_buildPerNodeLBs`, `Test_buildTemplateLBs_multipleTargetPorts`)
   - Description: Tests template or per-node Load_Balancer creation for NodePort

3. **Endpoint Selection**
   - File: `lb_config_test.go` (`Test_getEndpointsForService`)
   - Description: Validates which endpoints become Load_Balancer backends

4. **Load_Balancer Reconciliation and Session Affinity**
   - File: `loadbalancer_test.go` (`TestEnsureStaleLBs`, `TestEnsureLBs`)
   - Description: Tests Load_Balancer creation and stale cleanup, including session affinity options

5. **LB Config Building**
   - File: `lb_config_test.go` (`Test_buildServiceLBConfigs`, `Test_buildClusterLBs`)
   - Description: Validates the per-service configuration

6. **Multi-Network Registration**
   - File: `services_controller_test.go` (`TestSharedServiceControllerNetworkRegistration`, `TestNodeChangedPredicates`)
   - Description: Validates registering networks with the shared controller and the node change filters

**Test Structure**: The controller tests are table-driven Go tests rather than Ginkgo specs. `TestSyncServices` in `services_controller_test.go` defines cases such as "create service from Single Stack Service without endpoints", "transition to endpoints, create nodeport" and "deleting a node should not leave stale load balancers". Each case seeds a libovsdb test harness with initial NBDB data, creates the Service and EndpointSlice objects, calls `syncService` and compares the resulting NBDB contents (Load_Balancers, switches, routers, groups and template variables) with the expected state.

### Integration Tests

**OVSDB Harness Usage**: Yes (libovsdb test harness for NBDB)

**Test Files**: `go-controller/pkg/ovn/controller/services/*_test.go` (using OVSDB harness)

**Key Scenarios**:
- Full service lifecycle with mocked NBDB
- Concurrent service updates
- Node topology changes triggering full sync

### E2E Tests

**Test Files**: `test/e2e/e2e_*.go`

**Scenarios Covered**:
- ClusterIP service load balancing across pods
- NodePort service accessibility from external
- Session affinity persistence
- Service with externalTrafficPolicy: Local
- Service endpoint updates

**Running Tests**:
```bash
# Run all Services Controller tests
make test GINKGO_FOCUS="Services Controller"

# Run specific test
make test GINKGO_FOCUS="ClusterIP load balancing"

# E2E tests
make test-e2e GINKGO_FOCUS="Service"
```

---

## Code Examples

### Basic ClusterIP Service

**Example Service manifest**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx
  namespace: default
spec:
  selector:
    app: nginx
  ports:
  - port: 80
    targetPort: 8080
    protocol: TCP
  clusterIP: 10.96.100.10
```

**Expected Behavior**:
- Controller creates cluster-wide Load_Balancer:
  ```
  Name: Service_default/nginx_TCP_cluster
  VIPs: {"10.96.100.10:80": "<pod-endpoints>"}
  Attached to: cluster_lb_group
  ```
- All pods in cluster can reach nginx via ClusterIP 10.96.100.10:80
- Traffic distributed across nginx pod endpoints

### Advanced Usage: NodePort with Local Traffic Policy

**Complex scenario example**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx
  namespace: default
spec:
  selector:
    app: nginx
  type: NodePort
  externalTrafficPolicy: Local
  ports:
  - port: 80
    targetPort: 8080
    protocol: TCP
    nodePort: 30000
```

**Expected Behavior**:
- Controller creates:
  1. Cluster-wide LB for ClusterIP
  2. Per-node LBs (one per node with nginx pods):
     ```
     Name: Service_default/nginx_TCP_node_router_worker-1
     VIPs: {"192.168.1.10:30000": "<local-pod-endpoints>"}
     Options: {"skip_snat": "true"}
     Attached to: GR_worker-1
     ```
- External traffic to NodePort:
  - Arrives at any node IP:30000
  - Routed only to pods on THAT node (local traffic policy)
  - Source IP preserved (skip_snat)
- If no local pods, traffic dropped (no SNAT to other nodes)

### Troubleshooting

#### Issue 1: Service ClusterIP Not Reachable

**Symptoms**:
- Pods cannot connect to service ClusterIP
- DNS resolution works but connection times out
- Service has endpoints

**Diagnosis**:
```bash
# Check if service has endpoints
kubectl get endpointslices -l kubernetes.io/service-name=<service-name> -n <namespace>

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep <service-name>

# Check if Load_Balancer exists in NBDB
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Load_Balancer 'external_ids:k8s.ovn.org/owner="<namespace>/<service-name>"'

# Check Load_Balancer VIPs
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Load_Balancer | grep -A10 <service-name>
```

**Root Causes**:
1. **Load_Balancer not created**: Controller failed to reconcile service
2. **Empty VIPs**: Service has no ready endpoints, but reject option not set
3. **Load_Balancer not attached**: LB exists but not in Load_Balancer_Group
4. **NBDB transaction failure**: Controller failed to commit LB to NBDB

**Resolution**:
1. Check controller for reconciliation errors:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Error syncing service.*<service-name>"
   ```

2. Trigger service re-reconciliation:
   ```bash
   # Update service annotation to trigger reconciliation
   kubectl annotate service <service-name> -n <namespace> force-reconcile="$(date)"
   ```

3. If Load_Balancer exists but VIPs empty:
   ```bash
   # Check EndpointSlices
   kubectl get endpointslices -l kubernetes.io/service-name=<service-name> -n <namespace> -o yaml
   # Ensure endpoints have condition Ready=true
   ```

4. Restart controller if persistent failure:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   ```

**Prevention**:
- Monitor service reconciliation errors (metric: `ovnkube_controller_service_reconcile_errors_total`)
- Set alerts for services with no Load_Balancers after 5 minutes
- Ensure EndpointSlice controller is running correctly

---

#### Issue 2: NodePort Not Accessible from External

**Symptoms**:
- External traffic to NodeIP:NodePort times out
- ClusterIP works fine
- Pods can reach each other

**Diagnosis**:
```bash
# Check if NodePort service
kubectl get service <service-name> -n <namespace> -o yaml | grep type

# Check if template or per-node LBs exist
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Load_Balancer 'external_ids:k8s.ovn.org/owner="<namespace>/<service-name>"' | grep -E "template|node_"

# Check gateway router has LB attached
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock lr-lb-list GR_<node>

# Check Chassis_Template_Var for node IPs
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Chassis_Template_Var
```

**Root Causes**:
1. **Template LB not created**: OVN version doesn't support Chassis_Template_Var
2. **Per-node LB missing**: externalTrafficPolicy: Local but no LB on gateway router
3. **Template variable not set**: Node IP not populated in Chassis_Template_Var
4. **Gateway router not created**: Node has no external connectivity

**Resolution**:
1. Check OVN version for template support:
   ```bash
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl --version
   # Chassis_Template_Var requires OVN 22.09+
   ```

2. If templates not supported, check per-node LBs:
   ```bash
   # Should have one LB per node attached to gateway router
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl lr-lb-list GR_<node> | grep <service-name>
   ```

3. If externalTrafficPolicy: Local, check local endpoints:
   ```bash
   # Service must have endpoints on this node
   kubectl get endpointslices -l kubernetes.io/service-name=<service-name> -n <namespace> -o yaml | grep nodeName
   ```

4. Verify gateway router exists:
   ```bash
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl lr-list | grep GR_<node>
   ```

**Prevention**:
- Ensure OVN version supports required features before enabling NodePort
- Monitor template variable creation for new nodes
- Set alerts for NodePort services without template/per-node LBs

---

#### Issue 3: Session Affinity Not Working

**Symptoms**:
- Service configured with sessionAffinity: ClientIP
- Requests from same client routed to different backends
- Load balancing appears random

**Diagnosis**:
```bash
# Check service session affinity config
kubectl get service <service-name> -n <namespace> -o yaml | grep -A5 sessionAffinity

# Check Load_Balancer options in NBDB
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Load_Balancer 'external_ids:k8s.ovn.org/owner="<namespace>/<service-name>"' | grep -i options

# Check if affinity_timeout is set
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Load_Balancer | grep -A10 <service-name> | grep affinity
```

**Root Causes**:
1. **affinity_timeout not set**: Controller didn't set option on Load_Balancer
2. **Session timeout expired**: Client waited longer than timeout, affinity reset
3. **Source IP changed**: Client IP changed (e.g., NAT pool rotation)
4. **Load_Balancer recreated**: Controller deleted and recreated LB, losing affinity state

**Resolution**:
1. Verify timeout value in service spec:
   ```yaml
   spec:
     sessionAffinity: ClientIP
     sessionAffinityConfig:
       clientIP:
         timeoutSeconds: 10800  # 3 hours
   ```

2. Trigger service reconciliation to apply affinity:
   ```bash
   kubectl annotate service <service-name> -n <namespace> force-reconcile="$(date)"
   ```

3. Check OVN datapath affinity state (SBDB):
   ```bash
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-sbctl --db=unix:/var/run/ovn/ovnsb_db.sock list Load_Balancer | grep -A20 <service-name>
   ```

4. If affinity state lost, restart may be needed:
   ```bash
   # This clears OVN affinity state (drastic, only if necessary)
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   ```

**Prevention**:
- Set sessionAffinityConfig.clientIP.timeoutSeconds explicitly (default: 10800)
- Avoid frequent service updates (causes LB recreation)
- Monitor LB recreation frequency

---

#### Issue 4: Stale Load_Balancers After Service Deletion

**Symptoms**:
- Service deleted but Load_Balancer still exists in NBDB
- NBDB shows Load_Balancers with no corresponding Service
- Resource leak in NBDB

**Diagnosis**:
```bash
# List all Load_Balancers with k8s.ovn.org/owner external ID
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Load_Balancer 'external_ids:k8s.ovn.org/owner!=""'

# Check if services exist for these owners
kubectl get service -A | grep <service-name>

# Check controller logs for deletion errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "failed to delete load balancers"
```

**Root Causes**:
1. **Controller crashed during deletion**: NBDB transaction incomplete
2. **NBDB transaction failure**: Delete operation failed mid-transaction
3. **Controller not watching service**: Event handler not registered
4. **Repair controller not run**: Cleanup not executed on startup

**Resolution**:
1. Manually delete stale Load_Balancers:
   ```bash
   # List stale LBs
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Load_Balancer 'external_ids:k8s.ovn.org/owner="<namespace>/<service-name>"'

   # Delete each stale LB by UUID
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock destroy Load_Balancer <uuid>
   ```

2. Trigger repair controller (restart controller):
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   # Repair controller runs on startup and cleans stale LBs
   ```

3. Check `alreadyApplied` cache consistency:
   ```bash
   # Cache should be empty for deleted services
   # Restart controller to rebuild cache from NBDB
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   ```

**Prevention**:
- Monitor stale Load_Balancer count (metric: `ovnkube_controller_stale_lb_count`)
- Run periodic cleanup jobs
- Ensure proper shutdown of controllers (avoid hard kills)
- Repair controller should run on every startup

---

#### Issue 5: Endpoints Not Updated in Load_Balancer

**Symptoms**:
- EndpointSlice updated (pod added/removed)
- Load_Balancer VIPs not updated
- Traffic still routed to old endpoints (404 or connection refused)

**Diagnosis**:
```bash
# Check EndpointSlices for service
kubectl get endpointslices -l kubernetes.io/service-name=<service-name> -n <namespace> -o yaml

# Check Load_Balancer VIPs
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Load_Balancer | grep -A10 <service-name>

# Check controller logs for endpoint reconciliation
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "EndpointSlice.*<service-name>"

# Check work queue for service
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Processing sync for service.*<service-name>"
```

**Root Causes**:
1. **EndpointSlice not triggering reconciliation**: Event handler not called or filtered out
2. **Service reconciliation failing**: Error during syncService, retries exhausted
3. **Short-circuit preventing update**: `alreadyApplied` cache incorrectly thinks LB unchanged
4. **For UDN**: Mirrored EndpointSlice not created yet

**Resolution**:
1. Check if EndpointSlice events are received:
   ```bash
   # Should see "onEndpointSliceAdd/Update" logs
   kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller --tail=100 | grep EndpointSlice
   ```

2. Trigger service reconciliation manually:
   ```bash
   kubectl annotate service <service-name> -n <namespace> force-reconcile="$(date)"
   ```

3. For UDN services, check EndpointSlice Mirror Controller:
   ```bash
   # Check if mirrored EndpointSlices exist
   kubectl get endpointslices -A -l 'k8s.ovn.org/network!=default'
   ```

4. Clear `alreadyApplied` cache (restart controller):
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   ```

**Prevention**:
- Monitor EndpointSlice reconciliation lag (metric: `ovnkube_controller_endpointslice_reconcile_lag_seconds`)
- Ensure EndpointSlice controller is healthy
- For UDN, ensure EndpointSlice Mirror Controller is running

---

## Metrics & Observability

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_controller_service_sync_count_total` | Counter | Total number of service reconciliations |
| `ovnkube_controller_service_sync_latency_seconds` | Histogram | Service reconciliation latency |
| `ovnkube_controller_service_requeue_count_total` | Counter | Number of service requeues (errors) |
| `ovnkube_controller_load_balancers_total` | Gauge | Total number of Load_Balancers in NBDB |
| `ovnkube_controller_stale_lb_count` | Gauge | Number of stale Load_Balancers detected during repair |
| `ovnkube_controller_service_endpoints_total` | Gauge | Total number of endpoints across all services |

**Example Query**:
```promql
# Average service reconciliation latency
rate(ovnkube_controller_service_sync_latency_seconds_sum[5m])
/
rate(ovnkube_controller_service_sync_latency_seconds_count[5m])

# Service error rate
rate(ovnkube_controller_service_requeue_count_total[5m])

# Load Balancer count per zone
ovnkube_controller_load_balancers_total
```

### Logs

**Key Log Patterns**:

```
# Service reconciliation
level=info msg="Processing sync for service default/nginx for network=default"
level=info msg="Built service default/nginx LB cluster-wide configs: [{ClusterIP tcp [{10.96.100.10 80}] [{10.244.0.5 8080}]}]"
level=info msg="Finished syncing service nginx on namespace default for network=default: 150ms"

# Load_Balancer creation
level=debug msg="Creating Load_Balancer Service_default/nginx_TCP_cluster"
level=debug msg="Attaching Load_Balancer to cluster_lb_group"

# EndpointSlice update
level=debug msg="EndpointSlice default/nginx-abc added for network=default"
level=debug msg="Enqueuing service default/nginx for EndpointSlice change"

# Node topology change
level=info msg="Node worker-1 switch/router topology changed, requesting full sync"
level=info msg="Full sync requested, enqueuing all services"

# Error patterns
level=error msg="Error syncing service, retrying" service="default/nginx" err="transaction failed"
level=warn msg="Dropping service default/nginx out of queue: max retries exceeded"
```

**Log Levels**:
- `error`: Reconciliation failures, NBDB transaction errors
- `warn`: Max retries exceeded, stale resources detected
- `info`: Service reconciliation lifecycle, topology changes
- `debug`: Detailed LB config building, NBDB operations

### Kubernetes Events

**Events Generated**:

| Event | Reason | Type | When |
|-------|--------|------|------|
| Load Balancer created | LoadBalancerCreated | Normal | Load_Balancer successfully created for service |
| Load Balancer updated | LoadBalancerUpdated | Normal | Load_Balancer VIPs updated |
| Failed to sync service | FailedToSyncService | Warning | Service reconciliation failed after max retries |

**Viewing Events**:
```bash
# Service events
kubectl get events --field-selector involvedObject.kind=Service,involvedObject.name=<service-name> -n <namespace>
```

---

## Performance Characteristics

### Resource Requirements

**Zone Controllers** (per node):
- **CPU**: 200m-1 core (depends on service count, endpoint churn)
- **Memory**: 512Mi-2Gi (depends on service count, Load_Balancer count)
- **Network**: Moderate (watches K8s API + local NBDB access)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| Service reconciliation | 50-300ms | Includes config building, NBDB transaction |
| Load_Balancer creation | 100-500ms | NBDB create + attachment to LB groups |
| Endpoint update | 50-200ms | NBDB update VIPs |
| Full sync (all services) | 5-30s | Triggered by node topology change |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| Service reconciliations/sec | 20/sec | Limited by NBDB throughput and worker count |
| EndpointSlice updates/sec | 50/sec | Limited by work queue deduplication |

### Scalability

**Tested Limits**:
- Max services per zone: 5,000
- Max endpoints per service: 500
- Max Load_Balancers per zone: 15,000 (3 per service average)
- Max nodes per zone: 250

**Bottlenecks**:
- **NBDB throughput**: Transaction rate limited by NBDB raft consensus
- **Full sync duration**: All services reconciled on node change (scales with service count)
- **alreadyApplied cache size**: Memory scales with service count × LB per service
- **Work queue size**: High endpoint churn can cause queue backlog

---

## Interconnect Mode Specifics

### Database Scope

**Zone Controller**:
- Accesses **LOCAL NBDB ONLY** (per-zone standalone database)
- Creates Load_Balancers in local NBDB
- Load_Balancers distributed to local zone's datapaths

**Why**: Interconnect mode distributes load balancer configuration across zones, preventing central bottleneck

### NBDB Operations

**Tables Accessed**:
- **Read**: Load_Balancer, Load_Balancer_Group, Logical_Switch, Logical_Router, Chassis_Template_Var
- **Write**: Load_Balancer, Chassis_Template_Var
- **Delete**: Load_Balancer, Chassis_Template_Var

**Example NBDB Operation**:
```go
// Create cluster-wide Load_Balancer for service
lb := &nbdb.LoadBalancer{
    Name: "Service_default/nginx_TCP_cluster",
    Protocol: &nbdb.LoadBalancerProtocolTCP,
    Vips: map[string]string{
        "10.96.100.10:80": "10.244.0.5:8080,10.244.1.10:8080",
    },
    Options: map[string]string{
        "reject": "true",
    },
    ExternalIDs: map[string]string{
        "k8s.ovn.org/owner": "default/nginx",
        "k8s.ovn.org/kind":  "Service",
    },
}

ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
_, err = libovsdbops.TransactAndCheck(nbClient, ops)

// Attach to Load_Balancer_Group
lbGroup := &nbdb.LoadBalancerGroup{Name: "cluster_lb_group"}
ops, err = libovsdbops.AddLoadBalancersToGroupOps(nbClient, nil, lbGroup, lb)
_, err = libovsdbops.TransactAndCheck(nbClient, ops)
```

**NBDB Schema Reference**:
- [Load_Balancer](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#LOAD_BALANCER_TABLE)
- [Load_Balancer_Group](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#LOAD_BALANCER_GROUP_TABLE)
- [Chassis_Template_Var](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#CHASSIS_TEMPLATE_VAR_TABLE)

---

## References

### API Documentation
- [Service Spec](https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.28/#service-v1-core)
- [EndpointSlice Spec](https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.28/#endpointslice-v1-discovery)

### Related Controllers
- [Default Network Controller](default-network-controller.md) - Creates node switches and gateway routers
- [EndpointSlice Mirror Controller](../cluster-manager/endpointslicemirror-cluster.md) - Creates mirrored EndpointSlices for UDNs

### Related Architecture Documentation
- [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)
- [C2: Container Diagram](../../architecture/c4/container.md)

### External Documentation
- [Kubernetes Services](https://kubernetes.io/docs/concepts/services-networking/service/)
- [OVN Load Balancing](http://www.openvswitch.org/support/dist-docs/ovn-nb.5.html#Load_Balancer_TABLE)
- [OVN Load Balancer Groups](http://www.openvswitch.org/support/dist-docs/ovn-nb.5.html#Load_Balancer_Group_TABLE)

### Source Code
- [GitHub: services_controller.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/services/services_controller.go)
- [GitHub: loadbalancer.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/services/loadbalancer.go)
- [GitHub: lb_config.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/services/lb_config.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial documentation |

---

**Feedback**: [ovn-kubernetes/issues](https://github.com/ovn-org/ovn-kubernetes/issues)

<!-- code-validated: d1130b92a 2026-12-01 -->
