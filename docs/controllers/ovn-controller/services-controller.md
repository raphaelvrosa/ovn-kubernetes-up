---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Services Controller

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

**Metrics Endpoint**: address given with `--metrics-bind-address` (the ovnkube binary has no default; without the flag no metrics server is started). The helm chart starts the `ovnkube-controller` container with `ovnkube.sh ovnkube-controller-with-node`, which binds `<node IP>:9410` (port from `OVN_METRICS_WORKER_PORT`, default 9410; IP from `METRICS_IP`, set by the helm value `global.metricsIp`, otherwise the node's host IP).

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
  - Filter: none in the handlers; every service is enqueued for every registered network. `syncServiceForNetwork` removes the load balancers of services without a cluster IP (ExternalName, headless) and builds them for ClusterIP, NodePort and LoadBalancer services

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
  - Although the map holds all nodes, load balancers are only built for the local node (`state.nodeInfo`, the node this ovnkube-controller runs on); remote nodes are handled by their own zone

### Manages

Resources created/updated by this controller:

- **OVN Logical Resources** (in local NBDB):

  - **Load_Balancer**:
    - Cluster-wide LBs: added to the `clusterLBGroup` Load_Balancer_Group
    - Template LBs: added to `clusterSwitchLBGroup` / `clusterRouterLBGroup`; use Chassis_Template_Var for the per-chassis node IP
    - Per-node LBs: attached directly to the local node's switch and/or gateway router
    - External IDs: `k8s.ovn.org/owner: <namespace>/<service-name>`, `k8s.ovn.org/kind: Service` (plus the network name and role for user-defined networks)

  - **Load_Balancer_Group** (membership only): the controller adds and removes its load balancers to/from `clusterLBGroup`, `clusterSwitchLBGroup` and `clusterRouterLBGroup` (names are network scoped for user-defined networks). The groups themselves are created and attached to switches and routers by the network controller.

  - **Chassis_Template_Var** (if templates enabled):
    - Node IP variables `NODEIP_IPv4_<n>`, `NODEIP_IPv6_<n>` (one per host address, stored in the row of the local chassis), used as NodePort VIPs
    - Per-service target variables (`makeLBTargetTemplateName`) when the backends of a template LB differ per node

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
   - In the state of a primary user-defined network, a default-network service listed as
     UDN-enabled only gets a static route (configureUDNEnabledServiceRoute); no LBs are built
   - If the service is gone, has no cluster IP type (ExternalName) or has no ClusterIP set
     (headless): delete its load balancers (see above)
   ```

2. **Endpoint Discovery**:
   ```
   - List the EndpointSlices of the service for this network (util.GetServiceEndpointSlices):
     - Default network: Kubernetes-generated EndpointSlices
     - UDN: mirrored EndpointSlices (created by the EndpointSlice Mirror Controller)
   - util.GetEndpointsForService returns the eligible endpoints per service port, and per
     node when externalTrafficPolicy or internalTrafficPolicy is Local
   ```

3. **Configuration Building** (`buildServiceLBConfigs`), per service port:
   ```
   - NodePort config (VIP = placeholder for the node's host addresses):
       template config if LB groups and templates are in use, ETP is not Local and there is
       no session affinity timeout; otherwise per-node config
   - ExternalIPs and LoadBalancer ingress IPs:
       with ETP=Local a separate per-node config; otherwise they are added to the ClusterIP VIPs
   - ClusterIP config:
       per-node config if any endpoint is host-networked or ITP=Local; otherwise cluster config
   ```

4. **Load Balancer Building** (one LB per protocol and scope):
   ```
     a. Cluster LBs (buildClusterLBs):
        - Name: "Service_<namespace>/<name>_<protocol>_cluster"
        - VIPs: {"<clusterIP>:<port>": "<endpoints>"}
        - Attached to: clusterLBGroup (or, without LB groups, the local node switch and
          gateway router)

     b. Template LBs (buildTemplateLBs):
        - Name: "Service_<namespace>/<name>_<protocol>_node_switch_template_<family>"
                and "Service_<namespace>/<name>_<protocol>_node_router_template_<family>"
        - VIPs: {"^NODEIP_IPv4_0:30000": "<endpoints>"} (the key is a template reference)
        - Attached to: clusterSwitchLBGroup / clusterRouterLBGroup

     c. Per-Node LBs (buildPerNodeLBs), for the local node only:
        - "..._node_router+switch_<node>" when the switch and router rules are identical
        - otherwise "..._node_switch_<node>", "..._node_router_<node>" and, for ETP=Local
          rules that have local endpoints, "..._node_local_router_<node>" (skip_snat=true)
        - Attached to: the node switch and/or the node gateway router

     LBs with the same protocol, options and rules are merged (mergeLBs); the merged LB keeps
     the first name with the suffix "_merged" and all attachments.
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


### Error Handling

- **Retry Strategy**: Exponential backoff via rate-limiting queue
  - Max retries: 15 (sequence: 5ms, 10ms, 20ms, 40ms, 80ms, ..., 82s)
  - After max retries: Drop from queue, log warning
  - Rate limiter: maximum of a per-item exponential backoff (base delay 5ms) and a token bucket (`newRatelimiter`)

- **Partial Failure Handling**:
  - **NBDB transaction failure**: Retry service reconciliation with backoff
  - **EndpointSlice not found**: Skip this EndpointSlice, use others
  - **Template creation failure**: Retry entire service reconciliation
  - **Load_Balancer attachment failure**: Retry entire transaction

- **Error Reporting**:
  - Kubernetes Events: none are emitted by this controller
  - Service Status: Not updated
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
- Added to the `clusterLBGroup` Load_Balancer_Group (the network controller attaches that group to the node switches and gateway routers)
- VIP: Service ClusterIP and Port
- Backends: All eligible pod endpoints (regardless of node)
- Created for: ClusterIP VIPs (plus ExternalIPs / LoadBalancer IPs when ETP is not Local) of services that have no host-networked endpoints and no `internalTrafficPolicy: Local`

**Example**:
```
Service: default/nginx (ClusterIP: 10.96.100.10, Port: 80)
Endpoints: 10.244.0.5:8080 (node1), 10.244.1.10:8080 (node2)

Load_Balancer:
  Name: Service_default/nginx_TCP_cluster
  VIPs: {"10.96.100.10:80": "10.244.0.5:8080,10.244.1.10:8080"}
  Protocol: TCP
  External_IDs: {"k8s.ovn.org/owner": "default/nginx", "k8s.ovn.org/kind": "Service"}
  Attached to: clusterLBGroup
```

### Template Load Balancers

**Purpose**: Distribute NodePort traffic using template variables for per-chassis backends

**Characteristics**:
- Uses Chassis_Template_Var for dynamic VIP resolution
- VIP: Template variable referencing node IP (e.g., `^NODEIP_IPv4_0:30000`)
- Backends: All eligible pod endpoints; if they differ per node (for example host-networked endpoints), a second per-service template variable holds the per-chassis backends
- Created for: NodePort services when Load_Balancer_Groups and templates are in use, `externalTrafficPolicy` is not `Local` and there is no session affinity timeout. User-defined networks do not use templates (see [NodePort flow](../../traffic-flows/service-loadbalancing/nodeport-flow.md))

**Example**:
```
Service: default/nginx (NodePort: 30000)
Chassis_Template_Var:
  - chassis1: {NODEIP_IPv4_0: 192.168.1.10}
  - chassis2: {NODEIP_IPv4_0: 192.168.1.20}

Load_Balancer:
  Name: Service_default/nginx_TCP_node_switch_template_IPv4_merged
  VIPs: {"^NODEIP_IPv4_0:30000": "10.244.0.5:8080,10.244.1.10:8080"}
  Protocol: TCP
  Options: {"template": "true", "address-family": "ipv4", ...}
  External_IDs: {"k8s.ovn.org/owner": "default/nginx", "k8s.ovn.org/kind": "Service"}
  Attached to: clusterSwitchLBGroup and clusterRouterLBGroup
  (the switch and router template LBs have identical rules here, so mergeLBs collapses them)

Effective VIPs per chassis:
  - On chassis1: 192.168.1.10:30000 → 10.244.0.5:8080,10.244.1.10:8080
  - On chassis2: 192.168.1.20:30000 → 10.244.0.5:8080,10.244.1.10:8080
```

**Why Templates**: Avoids creating per-node Load_Balancers for every NodePort service (reduces NBDB bloat)

### Per-Node Load Balancers

**Purpose**: Hold the rules that are specific to one node. Each ovnkube-controller only builds them for its local node.

**Created for** (`buildPerNodeLBs`):
- NodePort VIPs when templates are not used (ETP=Local, session affinity timeout, no template/group support)
- ExternalIPs and LoadBalancer ingress IPs with `externalTrafficPolicy: Local`
- ClusterIP VIPs of services with host-networked endpoints or `internalTrafficPolicy: Local`

**Load balancers per node and protocol**:

| Name suffix | Attached to | Content |
|-------------|-------------|---------|
| `node_router+switch_<node>` | node switch and gateway router | Used when the switch and router rules are identical |
| `node_switch_<node>` | node switch | Switch rules. For ETP=Local NodePorts it also has the host ETP-local masquerade IP as VIP with local endpoints only; for ITP=Local the ClusterIP rule only has local endpoints |
| `node_router_<node>` | gateway router | Router rules; host-networked endpoints of the local node are replaced by the host masquerade IP |
| `node_local_router_<node>` | gateway router | ETP=Local rules that have local endpoints, with `skip_snat=true` |

**Example**:
```
Service: default/nginx (NodePort: 30000, externalTrafficPolicy: Local)
Node: worker-1 (IP: 192.168.1.10)
Local Endpoints: 10.244.0.5:8080, 10.244.0.6:8080

Load_Balancer:
  Name: Service_default/nginx_TCP_node_local_router_worker-1
  VIPs: {"192.168.1.10:30000": "10.244.0.5:8080,10.244.0.6:8080"}
  Protocol: TCP
  Options: {"skip_snat": "true", ...} // Preserve source IP
  External_IDs: {"k8s.ovn.org/owner": "default/nginx", "k8s.ovn.org/kind": "Service"}
  Attached to: GR_worker-1 (gateway router)
```

If the node has no local endpoints, the rule stays in the regular `node_router_<node>` LB with no backends. See the [NodePort flow](../../traffic-flows/service-loadbalancing/nodeport-flow.md) for the datapath.

---

## Load Balancer Options

`buildLB` (`loadbalancer.go`) always writes `reject`, `event`, `skip_snat`, `neighbor_responder=none` and `hairpin_snat_ip=<V4 and V6 OVN service hairpin masquerade IPs>`.

### Session Affinity

**Service Spec**: `sessionAffinity: ClientIP`, `sessionAffinityConfig.clientIP.timeoutSeconds: 10800`

**OVN Configuration**:
```
Load_Balancer Options: {"affinity_timeout": "10800"}
```

If the timeout is the maximum allowed value (`MaxClientIPServiceAffinitySeconds`), no `affinity_timeout` is set; the LB uses `selection_fields` `ip_src`, `ip_dst` instead.

### Reject on No Endpoints

**OVN Configuration**: `reject=true` by default (`lbOpts`). It is set to `false` only when `--ovn-empty-lb-events` is enabled and the service is idled or in its unidling grace period.

### Skip SNAT

**OVN Configuration**: `skip_snat=true` only on the `node_local_router_<node>` load balancer (`externalTrafficPolicy: Local` rules); `false` on all others.

### Empty LB Events

**OVN Configuration**: `event=true` only when `--ovn-empty-lb-events` (`config.Kubernetes.OVNEmptyLbEvents`) is enabled and the service is idled or in its unidling grace period; otherwise `false`.

### Template

Template LBs additionally get `template=true` and `address-family=ipv4|ipv6`.

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OVN_METRICS_WORKER_PORT` | `9410` | Port of the metrics server (`--metrics-bind-address`) when the container is started with `ovnkube.sh ovnkube-controller-with-node` |

### Default Behaviors

- **Load Balancer Groups**: Used when the network controller created the cluster Load_Balancer_Group (`useLBGroups` argument of `Run`)
- **Template Variables**: Used when the `svcTemplateSupport` value of the network controller is true (`useTemplates` argument of `Run`)
- **Worker count**: 5 workers (`StartServiceController`)
- **Retry limit**: 15 retries with exponential backoff

---

## Testing Strategy

### Unit Tests

**Location**: `go-controller/pkg/ovn/controller/services/*_test.go`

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

### E2E Tests

**Test Files**: `test/e2e/service.go`

**Scenarios Covered**:
- Traffic distribution to multiple endpoints with named target ports
- NodePort service queries for TCP and UDP
- Session affinity after backend deletion
- Service with externalTrafficPolicy: Local
- Service connectivity during a rolling update that changes the target port

**Running Tests**:
```bash
# Run all Services Controller tests (from go-controller/)
cd go-controller
go test ./pkg/ovn/controller/services/...

# Run specific test
go test ./pkg/ovn/controller/services/ -run Test_buildClusterLBs

# E2E tests (from test/, against a KinD cluster created with contrib/kind.sh)
cd ../test
make control-plane WHAT="Services"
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
  Attached to: clusterLBGroup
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
- Each ovnkube-controller creates, for its own node:
  1. Cluster-wide LB for the ClusterIP
  2. Per-node LBs; on a node with nginx pods the gateway router gets:
     ```
     Name: Service_default/nginx_TCP_node_local_router_worker-1
     VIPs: {"192.168.1.10:30000": "<local-pod-endpoints>"}
     Options: {"skip_snat": "true", ...}
     Attached to: GR_worker-1
     ```
- External traffic to NodePort:
  - Routed only to pods on the node where it arrives (local traffic policy)
  - Source IP preserved (skip_snat)
- On a node without local pods the rule has no backends (in `node_router_<node>`), so the connection is rejected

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
- Monitor service requeues (metric: `ovnkube_controller_requeue_service_total`)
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
- Ensure EndpointSlice controller is healthy
- For UDN, ensure EndpointSlice Mirror Controller is running

---

## Metrics & Observability

### Prometheus Metrics

Defined in `go-controller/pkg/metrics/ovnkube_controller.go`:

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_controller_sync_service_total` | Counter | Number of times a service is synced with OVN load balancers |
| `ovnkube_controller_sync_service_latency_seconds` | Histogram | Latency of syncing a service with the OVN load balancers |
| `ovnkube_controller_requeue_service_total` | Counter | Number of times a service is requeued after failing to sync with OVN |

**Example Query**:
```promql
# Average service sync latency
rate(ovnkube_controller_sync_service_latency_seconds_sum[5m])
/
rate(ovnkube_controller_sync_service_latency_seconds_count[5m])

# Service requeue (error) rate
rate(ovnkube_controller_requeue_service_total[5m])
```

### Logs

**Key Log Patterns**:

```
# Service reconciliation (V(5))
Processing sync for service default/nginx for network=default
Finished syncing service nginx on namespace default for network=default : 1.5ms
Skipping no-op change for service default/nginx for network=default

# Node topology change
Node worker-1 switch + router changed, syncing services in network "default"
Full service sync requested for network=default

# Error patterns
"Error syncing service, retrying" service="default/nginx" err="..."
Dropping service "default/nginx" out of the queue for network=default: ...
```

### Kubernetes Events

The controller does not emit Kubernetes events.

---

## Interconnect Mode Specifics

### Database Scope

**Zone Controller**:
- Accesses **LOCAL NBDB ONLY** (per-zone standalone database)
- Creates Load_Balancers in local NBDB
- Load_Balancers distributed to local zone's datapaths

**Why**: Interconnect mode distributes load balancer configuration across zones, preventing central bottleneck

### NBDB Operations

**Tables Accessed** (`EnsureLBs`, one transaction per service):
- **Read**: Load_Balancer, Chassis_Template_Var
- **Write**: Load_Balancer, Chassis_Template_Var, and the `load_balancer` column of Logical_Switch, Logical_Router and Load_Balancer_Group (attachment)
- **Delete**: Load_Balancer, Chassis_Template_Var variables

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

**Feedback**: [ovn-kubernetes/issues](https://github.com/ovn-org/ovn-kubernetes/issues)

<!-- code-validated: d1130b92a 2026-12-02 -->
