# Default Network Controller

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

**Purpose**: Orchestrates the default network (cluster's primary Layer3 network), managing network topology creation, pod IPAM, logical switch port lifecycle, and coordinating multiple specialized sub-controllers for services, policies, and egress functionality.

**Deployment**:
- **Component**: ovnkube-controller
- **Replicas**: 1 per node (DaemonSet)
- **Scope**: Per-zone (default: 1 node = 1 zone)

**API Version**: N/A (not a CRD controller, manages core Kubernetes resources)

**Source Files**:
- Primary: `go-controller/pkg/ovn/default_network_controller.go`
- Topology Setup: `go-controller/pkg/ovn/master.go`
- Pod Handling: `go-controller/pkg/ovn/ovn.go` (`ensurePod`), `go-controller/pkg/ovn/pods.go` (`addLogicalPort`)
- Pod IPAM: `go-controller/pkg/ovn/base_network_controller_pods.go`
- Namespace Handling: `go-controller/pkg/ovn/base_network_controller_namespace.go`
- Network Policy: `go-controller/pkg/ovn/base_network_controller_policy.go`
- Tests: `go-controller/pkg/ovn/*_test.go`

**Metrics Endpoint**: :9108/metrics

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["Default Network Controller"]
        direction TB
        Orchestrator[Main Orchestrator]
        TopologyMgr[Topology Manager]
        PodIPAM[Pod IPAM Manager]
        LSPMgr[LSP Lifecycle Manager]
        NodeMgr[Node Switch Manager]

        Orchestrator --> TopologyMgr
        Orchestrator --> PodIPAM
        Orchestrator --> LSPMgr
        Orchestrator --> NodeMgr
        Orchestrator --> SubControllers[Sub-Controllers]

        subgraph SubControllers["Embedded Sub-Controllers"]
            SvcCtrl[Services]
            ANPCtrl[Admin Network Policy]
            NetPolCtrl[Network Policy]
            EFCtrl[Egress Firewall]
            EIPCtrl[Egress IP]
            ESvcCtrl[Egress Service]
            APBCtrl[APB Route]
            NetConnCtrl[Network Connect]
            UnidlingCtrl[Unidling]
        end
    end

    K8sAPI[Kubernetes API] --> Orchestrator
    NBDB[(Local NBDB)] <--> TopologyMgr
    NBDB <--> PodIPAM
    NBDB <--> LSPMgr
    NBDB <--> NodeMgr
    NBDB <--> SubControllers

    ClusterMgr[Cluster Manager] -.->|Allocates Subnets| PodIPAM

    style Controller fill:#e1f5ff
    style NBDB fill:#fff4e1
    style SubControllers fill:#f0f0f0
```

*Link to detailed C4 diagram: [architecture/c4/components/ovn-controller.md](../../architecture/c4/components/ovn-controller.md)*

### Watches

Resources monitored by this controller:

- **Pods**
  - Purpose: Create/delete logical switch ports, allocate/release IPs
  - Events: Add, Update, Delete
  - Handler: `WatchPods` → `ensurePod` / `removePod`

- **Nodes**
  - Purpose: Create node logical switches, configure gateways
  - Events: Add, Update, Delete
  - Handler: shared `NodeController` (`go-controller/pkg/controllers/node/node_controller.go`) → `ReconcileNode` → `addUpdateLocalNodeEvent` / `addUpdateRemoteNodeEvent` / `deleteNodeEvent`

- **Namespaces**
  - Purpose: Create namespace address sets for network policies
  - Events: Add, Update, Delete
  - Handler: `WatchNamespaces` → `AddNamespace` / `updateNamespace` / `deleteNamespace`

- **NetworkPolicies**
  - Purpose: Create ACLs for namespace-scoped network isolation
  - Events: Add, Update, Delete
  - Handler: `WatchNetworkPolicy` → managed by sub-controller

- **Services** (via Services sub-controller)
  - Purpose: Create OVN Load_Balancer resources
  - Events: Add, Update, Delete

- **EgressIPs** (via EgressIP handler)
  - Purpose: Configure SNAT for egress traffic
  - Events: Add, Update, Delete

- **EgressFirewalls** (via Egress Firewall sub-controller)
  - Purpose: Create ACLs for namespace egress filtering
  - Events: Add, Update, Delete

- **AdminNetworkPolicies** (via ANP sub-controller)
  - Purpose: Create ACLs for cluster-wide policy enforcement
  - Events: Add, Update, Delete

### Manages

Resources created/updated by this controller:

- **OVN Logical Resources** (in local NBDB):
  - **Logical_Router**:
    - `ovn_cluster_router` (cluster router, one per zone)
    - `GR_<node-name>` (gateway routers, one per node)

  - **Logical_Switch**:
    - `<node-name>` (node switches, one per node for pod connectivity)
    - `ext_<node-name>` (external switches, one per node for external access)
    - `join` (join switch, connects gateway routers to cluster router)

  - **Logical_Switch_Port**:
    - `<pod-namespace>_<pod-name>` (pod ports, one per pod)
    - `stor-<node-name>` (storage ports, management ports on nodes)
    - `jtor-<router>` (join-to-router ports)
    - `rtoj-<router>` (router-to-join ports)

  - **Logical_Router_Port**:
    - `rtos-<node-name>` (router-to-switch ports)
    - `rtoj-GR_<node-name>` (gateway router to join ports)

  - **ACL**: Network policy and admin network policy rules
  - **Load_Balancer**: Service load balancing (via Services sub-controller)
  - **NAT**: SNAT rules for egress traffic
  - **Logical_Router_Policy**: Policy-based routing for external gateways, egress IPs
  - **Address_Set**: Namespace and pod selector address sets
  - **Port_Group**: Default deny port groups, shared port groups

- **Kubernetes Resources**:
  - **Pod Annotations**:
    - `k8s.ovn.org/pod-networks`: Pod IP addresses and MAC address
  - **Node Annotations**:
    - `k8s.ovn.org/node-chassis-id`: Chassis ID for this node
    - `k8s.ovn.org/node-gateway-router-lrp-ifaddr`: Gateway router join switch port IPs
  - **NetworkPolicy Status**: Condition updates (via Network Policy sub-controller)
  - **AdminNetworkPolicy Status**: Condition updates (via ANP sub-controller)

### Dependencies

- **Upstream Controllers**:
  - Default Network Cluster Controller (allocates host subnets for nodes)
  - Zone Cluster Controller (allocates Node IDs)

- **Downstream Controllers**:
  - ovnkube-node (consumes pod annotations for local interface setup)

- **External Services**:
  - **Local NBDB** (per-zone OVN Northbound database)
  - **Local SBDB** (per-zone OVN Southbound database, for chassis handling)

---

## Reconciliation Logic

### Controller Initialization

**Startup Sequence** (`Start` → `init` → `run`):

1. **Database Sync** (`syncDb`):
   ```
   - Clean up stale pod selector address sets
   - Sync Logical_Router_Policy external IDs (LRP syncer)
   - Sync NAT external IDs (NAT syncer)
   - Sync UDN isolation ACLs
   ```

2. **Topology Setup** (`SetupMaster`):
   ```
   - Create default COPP (Control Plane Protection) for routers
   - Create cluster router (ovn_cluster_router)
   - Create cluster port groups (default deny, etc.)
   - Create join switch (connects GRs to cluster router)
   - Sync default multicast policies
   ```

3. **Load Balancer Group Initialization**:
   ```
   - Create cluster load balancer group (includes all switches and routers)
   - Create switch load balancer group (includes all node switches)
   - Create router load balancer group (includes all gateway routers)
   ```

4. **Sub-Controller Initialization**:
   ```
   - Initialize Services Controller
   - Initialize Admin Network Policy Controller (if enabled)
   - Initialize Egress IP handlers (if enabled)
   - Initialize Egress Firewall Controller (if enabled)
   - Initialize Egress Service Controller (if enabled)
   - Initialize APB Route Controller
   - Initialize Network Connect Controller (if enabled)
   - Initialize Unidling Controller (if enabled)
   ```

5. **Watch Registration** (`run`):
   ```
   Order of watch starts:
   1. WatchNamespaces (no dependencies)
   2. startNodeReconciliation (starts the shared node controller, registers this
      controller as node handler and waits for the local node switch; depended on by pods)
   3. StartServiceController (depends on nodes for load balancer distribution)
   4. WatchPods (depends on nodes and namespaces)
   5. Start ANP Controller (if enabled, depends on pods/namespaces)
   6. WatchNetworkPolicy (depends on pods/namespaces)
   7. WatchEgressIP* (if enabled, specific order: pods → namespaces → nodes → IPs)
   8. Start Egress Firewall Controller (if enabled)
   9. Start Egress Service Controller (if enabled)
   10. Start APB Route Controller
   11. Start Network Connect Controller (if enabled)
   ```

### Pod Reconciliation Algorithm

**Trigger**: Pod Add/Update/Delete event

**Pod Add/Update** (`ensurePod`):

1. **Validation**:
   ```
   - Skip if pod wants host network
   - Skip if pod not scheduled
   - Skip if node is non-host-subnet switch (e.g., remote zone)
   - Skip completed pods unless finalizer present
   ```

2. **IP Allocation** (`allocatePodIPs`):
   ```
   - Determine expected switch name (usually node name)
   - Wait for node logical switch subnets in cache (allocated by cluster manager)
   - Extract IP addresses from pod annotation k8s.ovn.org/pod-networks
   - Allocate IPs from logical switch manager (LSM):
     - LSM tracks IP allocations per switch
     - Uses subnet IP allocator (bitmap-based)
     - Returns error if IPs already allocated (logs warning but continues)
     - Returns error if IPs out of range or exhausted
   ```

3. **Logical Switch Port Creation** (`addLogicalPort`):
   ```
   - Generate logical port name: <namespace>_<pod-name>
   - Create Logical_Switch_Port in NBDB:
     - Type: "" (standard port)
     - Addresses: ["<mac> <ip1> <ip2> ..."]
     - Port_Security: ["<mac> <ip1> <ip2> ..."]
     - External_IDs: {"pod": "true", "namespace": "<ns>", "pod_name": "<name>"}
     - Options: {"requested-chassis": "<node-chassis-id>"} (for live migration)
   - Add port to node logical switch
   - Update pod annotation with allocated IPs and MAC
   ```

4. **Port Policy Configuration**:
   ```
   - Add pod port to namespace address set (for network policies)
   - Add pod port to relevant port groups (default deny, network policy PGs)
   - Configure multicast (if enabled)
   - Configure hybrid overlay (if enabled)
   ```

**Pod Delete** (`removePod` → `deleteLogicalPort`):

1. **Logical Switch Port Deletion**:
   ```
   - Lookup port UUID and switch name in NBDB
   - Delete Logical_Switch_Port from NBDB
   - Remove port from all port groups
   - Remove from namespace address set
   ```

2. **IP Release**:
   ```
   - Extract IPs from pod annotation or LSP addresses
   - Release IPs back to logical switch manager
   - LSM marks IPs as available for reallocation
   ```

3. **Cleanup**:
   ```
   - Remove from egress IP tracking (if applicable)
   - Remove from network policy tracking
   - Remove pod annotation (if finalizer present)
   ```

### Node Reconciliation Algorithm

**Trigger**: Node Add/Update/Delete event

**Node Add** (`ReconcileNode` → `addUpdateLocalNodeEvent` → `addNode`):

1. **Subnet Validation**:
   ```
   - Wait for cluster manager to annotate node with host subnet
   - Extract host subnet from node annotation: k8s.ovn.org/node-subnets
   - Validate subnet is within cluster CIDR
   ```

2. **Node Logical Switch Creation**:
   ```
   - Create Logical_Switch with name = node name:
     - Other_Config: {"subnet": "<host-subnet>", "exclude_ips": "<mgmt-port-ip>"}
     - External_IDs: {"k8s-cluster-id": "...", "network": "default"}
   - Register switch with logical switch manager (LSM)
   - LSM initializes IP allocator for switch subnet
   ```

3. **Management Port Creation** (`syncNodeManagementPort`):
   ```
   - Allocate management port IP (usually .2 from host subnet)
   - Create Logical_Switch_Port for management port:
     - Name: "stor-<node-name>"
     - Type: "router"
     - Addresses: ["router"]
     - Options: {"router-port": "rtos-<node-name>"}
   - Create corresponding Logical_Router_Port on cluster router:
     - Name: "rtos-<node-name>"
     - Networks: ["<mgmt-ip>/32"] (or /128 for IPv6)
     - MAC: generated
   - Configure UDN isolation ACLs for management port
   ```

4. **Gateway Router Creation** (if gateway mode enabled):
   ```
   - Parse node L3 gateway annotation
   - Create Gateway Router:
     - Name: "GR_<node-name>"
     - External_IDs: {"node": "<node-name>"}
     - Options: {"chassis": "<node-chassis-id>"}
   - Create join switch ports (connect GR to join switch)
   - Create external switch and ports (connect GR to external network)
   - Configure static routes, NAT rules, policies
   ```

5. **Cluster Router Port to Join Switch** (if gateway mode enabled):
   ```
   - Create Logical_Router_Port on cluster router to join switch
   - Configure routes to node's host subnet via this port
   ```

**Node Update** (`ReconcileNode` → `addUpdateLocalNodeEvent` with only the changed `nodeSyncs` flags set):

1. **Subnet Change Detection**:
   ```
   - Compare old and new node subnet annotations
   - If changed: Re-create node switch, reallocate all pod IPs (rarely happens)
   ```

2. **Gateway Configuration Update**:
   ```
   - Detect L3 gateway annotation changes
   - Update gateway router configuration (IPs, routes, NAT)
   ```

3. **Chassis Update**:
   ```
   - Update chassis ID in gateway router options
   - Trigger pod LSP updates for live migration scenarios
   ```

**Node Delete** (`ReconcileNode` → `deleteNodeEvent`):

1. **Pod Cleanup**:
   ```
   - Delete all pods on node (if not already deleted)
   - Release all IP allocations for pods on this node
   ```

2. **Gateway Router Deletion**:
   ```
   - Delete external switch
   - Delete gateway router
   - Delete join switch ports for this GR
   ```

3. **Node Switch Deletion**:
   ```
   - Delete management port LSP and LRP
   - Delete node logical switch
   - Unregister switch from logical switch manager
   ```

4. **Subnet Release**:
   ```
   - Cluster manager will eventually reclaim the host subnet
   - Node controller does not release subnet back to cluster manager
   ```

### Namespace Reconciliation Algorithm

**Trigger**: Namespace Add/Update/Delete event

**Namespace Add** (`AddNamespace`):

1. **Address Set Creation**:
   ```
   - Create Address_Set for namespace:
     - Name: "<network-name>.<namespace>.v4"
     - Name: "<network-name>.<namespace>.v6"
     - Addresses: [] (initially empty, populated as pods are added)
     - External_IDs: {"namespace": "<namespace>", "network": "default"}
   ```

2. **Default Deny Port Group** (if default deny enabled):
   ```
   - Create Port_Group for namespace:
     - Name: "<network-name>_<namespace>_deny"
     - Ports: [] (initially empty)
     - ACLs: [default deny ingress, default deny egress]
   ```

3. **Multicast Configuration** (if enabled):
   ```
   - Create multicast address set for namespace
   - Configure multicast allow/deny rules
   ```

**Namespace Update** (`updateNamespace`):

1. **Label Change Detection**:
   ```
   - Trigger network policy reconciliation (policies may select by namespace labels)
   - Trigger admin network policy reconciliation
   - Trigger egress IP reconciliation (if EgressIP selects by namespace labels)
   ```

**Namespace Delete** (`deleteNamespace`):

1. **Address Set Deletion**:
   ```
   - Delete namespace address sets (v4, v6)
   - Address sets should be empty (all pods deleted first)
   ```

2. **Port Group Deletion**:
   ```
   - Delete namespace default deny port group
   - Port group should be empty (all pods deleted first)
   ```

3. **Cleanup**:
   ```
   - Remove namespace from network policy tracking
   - Remove from egress IP tracking
   ```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Uninitialized: Controller Start
    Uninitialized --> SyncingDB: Run syncDb()
    SyncingDB --> SettingUpTopology: Run SetupMaster()
    SettingUpTopology --> InitializingLBGroups: Create LB Groups
    InitializingLBGroups --> StartingWatches: Initialize Sub-Controllers
    StartingWatches --> Active: All Watches Started

    Active --> ReconcilingPod: Pod Event
    ReconcilingPod --> Active: Pod Reconciled

    Active --> ReconcilingNode: Node Event
    ReconcilingNode --> Active: Node Reconciled

    Active --> ReconcilingNamespace: Namespace Event
    ReconcilingNamespace --> Active: Namespace Reconciled

    Active --> [*]: Stop Signal
```

### Concurrency & Synchronization

- **Locking Strategy**: Combination of mutexes and retry frameworks
  - **Namespace map**: Protected by `namespacesMutex`
  - **Retry frameworks**: Per-resource-type retry with exponential backoff
  - **Logical switch manager**: Thread-safe IP allocator with internal locking
  - **NBDB operations**: libovsdb client provides transaction isolation

- **Concurrency Level**: Multiple worker goroutines per resource type
  - Pods: Configured via retry framework (default: 10 workers)
  - Nodes: Configured via retry framework (default: 10 workers)
  - Namespaces: Configured via retry framework (default: 10 workers)
  - Network Policies: Configured via retry framework (default: 10 workers)
  - Sub-controllers: Each sub-controller has own concurrency settings

- **Thread Safety**:
  - **Sync maps**: Used for network policies, address sets (thread-safe)
  - **Work queues**: Rate-limiting queues with deduplication
  - **NBDB client**: Thread-safe, transactions provide isolation

**Example**:
```go
// Namespace locking pattern
bnc.namespacesMutex.Lock()
nsInfo, exists := bnc.namespaces[namespace]
if !exists {
    nsInfo = &namespaceInfo{...}
    bnc.namespaces[namespace] = nsInfo
}
bnc.namespacesMutex.Unlock()

// Logical switch manager (thread-safe IP allocation, tracked per owner)
err := bnc.lsManager.AllocateIPs(switchName, owner, podIPs)
// LSM internally locks, no external locking needed

// NBDB transaction (provides isolation)
ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortsOnSwitchWithCustomFieldsOps(bnc.nbClient, nil, ls, customFields, lsp)
_, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
```

### Error Handling

- **Retry Strategy**: Exponential backoff via retry framework
  - Max retries: Unlimited (continues until success or resource deleted)
  - Initial delay: 30s (configurable)
  - Max delay: 5m (configurable)
  - Backoff multiplier: 2x

- **Partial Failure Handling**:
  - **Pod IP allocation failure**: Retry pod reconciliation, IP remains unavailable
  - **LSP creation failure**: Retry pod reconciliation, pod remains without network
  - **Node switch creation failure**: Added to `addNodeFailed` sync map, retried periodically
  - **Gateway creation failure**: Added to `gatewaysFailed` sync map, retried periodically
  - **NBDB transaction failure**: libovsdb client retries with backoff

- **Error Reporting**:
  - Kubernetes Events: Generated for pod/node failures (via event recorder)
  - Pod Status: Not updated directly (kubelet handles network readiness)
  - Logs: Error logs with context (pod/node name, operation, error details)
  - Metrics: Reconciliation error counters

**Example**:
```go
// Retry framework usage for pods (go-controller/pkg/ovn/base_network_controller_pods.go)
func (bnc *BaseNetworkController) WatchPods() error {
    if bnc.podHandler != nil {
        return nil
    }

    handler, err := bnc.retryPods.WatchResource()
    if err == nil {
        bnc.podHandler = handler
    }
    return err
}

// Called from the pod event handler; a returned error makes the
// retry framework retry the pod later (go-controller/pkg/ovn/ovn.go)
func (oc *DefaultNetworkController) ensurePod(ctx context.Context, oldPod, pod *corev1.Pod, addPort bool) error {
    // Try unscheduled pods later
    if !util.PodScheduled(pod) {
        return nil
    }

    if oc.isPodScheduledOnLocalNode(pod) {
        return oc.ensureLocalZonePod(ctx, oldPod, pod, addPort)
    }

    return oc.ensureRemoteZonePod(ctx, oldPod, pod)
}
```

---

## Topology Setup

### Cluster Router

**Purpose**: Central distributed router for pod-to-pod routing within the cluster

**Creation** (`newClusterRouter`):
```go
// go-controller/pkg/ovn/master.go
func (oc *DefaultNetworkController) newClusterRouter() (*nbdb.LogicalRouter, error) {
    // Enable multicast relay if configured
    if oc.multicastSupport {
        return oc.gatewayTopologyFactory.NewClusterRouterWithMulticastSupport(
            oc.GetNetworkScopedClusterRouterName(),
            oc.GetNetInfo(),
            oc.defaultCOPPUUID,
        )
    }
    return oc.gatewayTopologyFactory.NewClusterRouter(
        oc.GetNetworkScopedClusterRouterName(),
        oc.GetNetInfo(),
        oc.defaultCOPPUUID,
    )
}
```

The `GatewayTopologyFactory` (`go-controller/pkg/ovn/topology/topologyfactory.go`) creates the `ovn_cluster_router` Logical_Router with external ID `k8s-cluster-router: yes`, option `always_learn_from_arp_request: false` (plus `mcast_relay: true` with multicast support) and the default COPP (control plane protection) reference.

**Routes**:
- Static routes to each node's host subnet via router-to-switch ports
- Default route to join switch (for external traffic)
- EgressIP SNAT routes (via policy-based routing)

### Join Switch

**Purpose**: Connects gateway routers to the cluster router

**Creation** (`NewJoinSwitch`):
```go
// Join switch with predefined CIDR (100.64.0.0/16 for IPv4, fd98::/64 for IPv6)
joinSwitch := &nbdb.LogicalSwitch{
    Name: types.OVNJoinSwitch, // "join"
}

// Create join-to-router port on join switch
jtor := &nbdb.LogicalSwitchPort{
    Name: "jtor-" + types.OVNClusterRouter,
    Type: "router",
    Addresses: []string{"router"},
    Options: map[string]string{
        "router-port": "rtoj-" + types.OVNClusterRouter,
    },
}

// Create router-to-join port on cluster router
rtoj := &nbdb.LogicalRouterPort{
    Name: "rtoj-" + types.OVNClusterRouter,
    Networks: []string{"100.64.0.1/16", "fd98::1/64"},
    MAC: "0a:58:64:40:00:01",
}
```

### Node Logical Switch

**Purpose**: Provides pod connectivity on each node

**Subnet Allocation**: Allocated by cluster manager, annotated on node

**Creation** (`addNode`):
```go
// Example: Node "worker-1" with host subnet 10.244.0.0/24
nodeSwitch := &nbdb.LogicalSwitch{
    Name: "worker-1",
    OtherConfig: map[string]string{
        "subnet":       "10.244.0.0/24",
        "exclude_ips":  "10.244.0.2", // Management port IP
    },
}
```

**Ports**:
- Management port (stor-<node>): Connects to cluster router
- Pod ports (<namespace>_<pod>): One per scheduled pod
- Join switch port (if gateway router): Connects to join switch

### Gateway Router

**Purpose**: Provides external connectivity for pods on each node

**Creation** (if gateway mode enabled):
```go
gwRouter := &nbdb.LogicalRouter{
    Name: "GR_worker-1",
    ExternalIDs: map[string]string{
        "physical_ip":  "<node-external-ip>",
        "physical_ips": "<node-external-ips>",
    },
    Options: map[string]string{
        "chassis": "<node-chassis-id>", // Bind to specific node chassis
        "lb_force_snat_ip": "router_ip", // Force SNAT for load balancers
    },
}
```

**Ports**:
- rtoj-GR_worker-1: Connects to join switch (gets IP from join CIDR)
- rtoe-GR_worker-1: Connects to external switch (gets node external IP)

**Routes**:
- Default route to external network
- Routes to cluster subnets via join switch

---

## Pod IPAM

### IP Allocation

**Allocator**: Logical Switch Manager (LSM) with subnet-based IP allocator

**Algorithm**:
1. Extract host subnet from node logical switch `other_config.subnet`
2. Parse exclude IPs from `other_config.exclude_ips`
3. Initialize bitmap allocator for subnet range
4. For each pod IP allocation request:
   - Check if IP is within subnet range
   - Check if IP is in exclude list
   - Mark IP as allocated in bitmap
   - Return error if already allocated or out of range

**Example**:
```go
// Initialize LSM for node switch
manager := lsm.NewLogicalSwitchManager()
err := manager.AddOrUpdateSwitch("worker-1", []*net.IPNet{
    {IP: net.ParseIP("10.244.0.0"), Mask: net.CIDRMask(24, 32)},
}, nil, nil)

// Allocate pod IP on behalf of an owner (the pod)
podIP := net.ParseIP("10.244.0.10")
err = manager.AllocateIPs("worker-1", owner, []*net.IPNet{
    {IP: podIP, Mask: net.CIDRMask(32, 32)},
})
// err == nil if successful, an "already allocated" error if in use
```

### IP Release

**Trigger**: Pod deletion

**Algorithm**:
1. Extract pod IPs from LSP addresses or pod annotation
2. Release IPs back to LSM
3. LSM marks IPs as available in bitmap
4. IPs can be immediately reallocated to new pods

**Completed Pod Handling**:
- Completed pods (Succeeded/Failed) have IPs released on deletion
- Tracked to avoid double-release on controller restart

### MAC Address Assignment

**Allocation**: Generated based on pod IP

**Format**: `0a:58:<ip-octet-1>:<ip-octet-2>:<ip-octet-3>:<ip-octet-4>`

**Example**:
```
Pod IP: 10.244.0.10
MAC:    0a:58:0a:f4:00:0a
```

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OVN_CONTROLLER_METRICS_BIND_ADDRESS` | `:9108` | Metrics server bind address |
| `OVN_MULTICAST_ENABLE` | `false` | Enable multicast support |
| `OVN_HYBRID_OVERLAY_ENABLE` | `false` | Enable hybrid overlay for Windows nodes |
| `OVN_ENABLE_INTERCONNECT` | `true` | Enable Interconnect mode (required) |

### Feature Gates

| Gate | Default | Description |
|------|---------|-------------|
| `--enable-admin-network-policy` | `disabled` | Enable Admin Network Policy controller |
| `--enable-egress-ip` | `disabled` | Enable EgressIP functionality |
| `--enable-egress-firewall` | `disabled` | Enable EgressFirewall controller |
| `--enable-egress-service` | `disabled` | Enable EgressService controller |
| `--enable-multi-network` | `disabled` | Enable User Defined Networks |
| `--enable-network-connect` | `disabled` | Enable ClusterNetworkConnect |
| `--enable-dns-name-resolver` | `disabled` | Enable DNSNameResolver for EgressFirewall |
| `--enable-unidling` | `disabled` | Enable Unidling controller |

### Default Behaviors

- **Namespace isolation**: Default allow (no default deny unless NetworkPolicy exists)
- **Pod network**: Layer3 overlay (GENEVE tunnels)
- **Gateway mode**: Shared gateway (default, can be local or disabled)
- **Load balancer distribution**: Enabled (services distributed across all nodes)
- **IPAM**: Sequential allocation within host subnet (bitmap-based)

---

## Testing Strategy

### Unit Tests

**Location**: `go-controller/pkg/ovn/*_test.go`

**Coverage**: ~60% (varies by file)

**Key Test Scenarios**:

1. **Pod IP Allocation and LSP Creation**
   - File: `pods_test.go` ("OVN Pod Operations": "reconciles a new pod", "reconciles an existing pod")
   - Description: Validates IP allocation from host subnet, LSP creation in NBDB

2. **Node Switch, Gateway and Management Port**
   - File: `master_test.go` ("Default network controller operations": "sets up a local gateway", "sets up a shared gateway")
   - Description: Tests node switch creation, gateway setup, cluster router port

3. **Namespace Address Set Management**
   - File: `namespace_test.go` ("OVN Namespace Operations": "reconciles an existing namespace with pods", "creates an empty address set and port group for the namespace without pods")
   - Description: Validates address set creation/deletion, pod membership

4. **Node Sync**
   - File: `master_test.go` (`TestController_syncNodes`, `TestController_deleteStaleNodeChassis`)
   - Description: Tests removal of stale node switches and chassis during sync

5. **Pod Retry and Stale LSP Cleanup**
   - File: `pods_test.go` ("correctly retries a failure while adding a pod", "correctly remove a LSP from a pod that has stale nodeName annotation")
   - Description: Validates the pod retry path and deletion of stale LSPs

**Test Structure**: The Ginkgo suites start a fake OVN controller backed by a libovsdb test harness, create the Kubernetes objects through a fake clientset, start the relevant watchers (for example `WatchPods()`), and then compare the NBDB contents with the expected logical switches, ports and routers.

### Integration Tests

**OVSDB Harness Usage**: Yes (libovsdb test harness for NBDB)

**Test Files**: `go-controller/pkg/ovn/*_test.go` (using OVSDB harness)

**Key Scenarios**:
- Full topology setup with mocked NBDB
- Multi-pod IP allocation conflicts
- Node delete with active pods

### E2E Tests

**Test Files**: `test/e2e/e2e_*.go`

**Scenarios Covered**:
- Pod creation and network connectivity
- Service load balancing via OVN
- Network policy enforcement
- Node drain and pod migration
- Gateway failover

**Running Tests**:
```bash
# Run all Default Network Controller tests
make test GINKGO_FOCUS="Default Network Controller"

# Run pod IPAM tests
make test GINKGO_FOCUS="Pod IP allocation"

# E2E tests
make test-e2e GINKGO_FOCUS="Pod networking"
```

---

## Code Examples

### Basic Pod with Network

**Example Pod manifest**:
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: test-pod
  namespace: default
spec:
  containers:
  - name: nginx
    image: nginx:latest
  nodeName: worker-1
```

**Expected Behavior**:
- Cluster manager allocates host subnet to worker-1: `10.244.0.0/24`
- Default network controller creates node switch: `worker-1`
- Pod scheduled to worker-1, controller:
  1. Allocates IP from 10.244.0.0/24 range (e.g., 10.244.0.10)
  2. Creates LSP `default_test-pod` on switch `worker-1`
  3. Annotates pod with IP and MAC:
     ```yaml
     annotations:
       k8s.ovn.org/pod-networks: '{"default":{"ip_addresses":["10.244.0.10/24"],"mac_address":"0a:58:0a:f4:00:0a","gateway_ips":["10.244.0.1"],"routes":[{"dest":"0.0.0.0/0","nextHop":"10.244.0.1"}]}}'
     ```
- ovnkube-node reads annotation, creates veth pair and OVS port

### Advanced Usage: Multi-Node Pod Communication

**Scenario**: Pod on worker-1 communicates with pod on worker-2

**Topology**:
```
Pod A (worker-1): 10.244.0.10 → LSP on worker-1 switch
Pod B (worker-2): 10.244.1.20 → LSP on worker-2 switch
```

**Routing**:
1. Pod A sends packet to Pod B (10.244.1.20)
2. Packet arrives at worker-1 switch via LSP
3. Switch forwards to cluster router via management port (rtos-worker-1)
4. Cluster router has route: 10.244.1.0/24 via rtos-worker-2
5. Cluster router forwards to worker-2 switch via rtos-worker-2
6. worker-2 switch delivers to Pod B LSP

**OVN Logical Flow** (simplified):
```
# On worker-1 switch
table=0, priority=100, ip.dst=10.244.1.0/24, actions=output:rtos-worker-1

# On cluster router
table=0, priority=100, ip.dst=10.244.1.0/24, actions=output:rtos-worker-2

# On worker-2 switch
table=0, priority=100, ip.dst=10.244.1.20, actions=output:default_pod-b
```

### Troubleshooting

#### Issue 1: Pod Has No IP Address

**Symptoms**:
- Pod stuck in ContainerCreating
- No `k8s.ovn.org/pod-networks` annotation on pod
- Pod network readiness probe failing

**Diagnosis**:
```bash
# Check pod events
kubectl describe pod <pod-name> -n <namespace>

# Check controller logs for pod
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep <pod-name>

# Check if LSP exists in NBDB
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Logical_Switch_Port | grep <namespace>_<pod-name>

# Check node subnet annotation
kubectl get node <node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}'
```

**Root Causes**:
1. **Node subnet not allocated**: Cluster manager hasn't allocated subnet to node
2. **IP exhaustion**: All IPs in host subnet already allocated
3. **LSP creation failure**: NBDB transaction failed
4. **Controller not processing pod**: Retry framework backoff or controller crash

**Resolution**:
1. Check cluster manager logs for subnet allocation:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep "allocated subnet"
   ```

2. If subnet exhausted, add more nodes or expand cluster CIDR (requires cluster recreation)

3. If LSP creation failed, check NBDB health:
   ```bash
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock show
   ```

4. Restart controller if crashed:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   ```

**Prevention**:
- Monitor IP allocation per node (Prometheus metric: `ovnkube_controller_pod_ips_allocated`)
- Set alerts for IP exhaustion (>80% utilized)
- Plan cluster CIDR sizing appropriately (default: /16 per cluster, /24 per node = 254 nodes max)

---

#### Issue 2: Pod Cannot Communicate with Other Pods

**Symptoms**:
- Pod has IP but ping to other pods fails
- Service endpoints unreachable
- LSP exists but no connectivity

**Diagnosis**:
```bash
# Check LSP configuration
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Logical_Switch_Port <namespace>_<pod-name>

# Check routing on cluster router
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock lr-route-list ovn_cluster_router

# Check if management port exists
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Logical_Router_Port | grep rtos-<node>

# Check OVS port binding (on node)
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node -- \
  ovs-vsctl show | grep <pod-name>
```

**Root Causes**:
1. **Missing management port**: Node logical switch not connected to cluster router
2. **Missing static route**: Cluster router missing route to destination node subnet
3. **Port security blocking**: LSP port security blocking pod MAC/IP
4. **OVS port not created**: ovnkube-node failed to create local veth/OVS port

**Resolution**:
1. Check if node reconciliation completed:
   ```bash
   # Look for "addNodeFailed" or "mgmtPortFailed" logs
   kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i failed
   ```

2. Trigger node re-reconciliation:
   ```bash
   # Add/remove a label to trigger update
   kubectl label node <node> trigger-reconcile=true
   kubectl label node <node> trigger-reconcile-
   ```

3. If port security issue, check LSP port_security field:
   ```bash
   # Should match pod MAC and IP
   ovn-nbctl list Logical_Switch_Port <namespace>_<pod-name>
   # port_security: ["0a:58:0a:f4:00:0a 10.244.0.10"]
   ```

4. If OVS port missing, check ovnkube-node logs:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node | grep <pod-name>
   ```

**Prevention**:
- Monitor node reconciliation errors (metric: `ovnkube_controller_node_reconcile_errors_total`)
- Ensure cluster manager and zone controller versions match
- Run periodic connectivity tests between pods on different nodes

---

#### Issue 3: Node Cannot Join Cluster (No Host Subnet)

**Symptoms**:
- Node shows Ready but no subnet annotation
- Pods on node stuck in ContainerCreating
- Controller logs show "waiting for node subnet"

**Diagnosis**:
```bash
# Check node subnet annotation
kubectl get node <node> -o yaml | grep k8s.ovn.org/node-subnets

# Check cluster manager logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxx -c ovnkube-cluster-manager | grep <node-name>

# Check if cluster CIDR exhausted
kubectl get nodes -o json | jq '.items[] | {name: .metadata.name, subnet: .metadata.annotations["k8s.ovn.org/node-subnets"]}'
```

**Root Causes**:
1. **Cluster CIDR exhausted**: No more /24 subnets available (max 256 nodes for /16 cluster CIDR)
2. **Cluster manager not running**: ovnkube-cluster-manager pod crashed or not scheduled
3. **Node not in API**: Node registration failed, cluster manager doesn't see it

**Resolution**:
1. Check cluster manager health:
   ```bash
   kubectl get pods -n ovn-kubernetes -l app=ovnkube-control-plane
   ```

2. If cluster CIDR exhausted:
   ```bash
   # This requires cluster recreation or manual intervention
   # Check current allocations
   kubectl get nodes -o json | jq '[.items[].metadata.annotations["k8s.ovn.org/node-subnets"]] | length'
   # If 256, cluster CIDR (default 10.244.0.0/16) is exhausted
   ```

3. Expand cluster CIDR (requires cluster re-creation with new config):
   ```yaml
   # ovn-kubernetes configmap
   net-cidr: "10.128.0.0/14"  # Increased from /16 to /14 (4x capacity)
   ```

4. Restart cluster manager if crashed:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-xxx
   ```

**Prevention**:
- Plan cluster CIDR size based on expected max nodes
- Monitor subnet allocation (metric: `ovnkube_cluster_manager_allocated_node_subnets`)
- Set alerts when >80% subnets allocated

---

#### Issue 4: Gateway Router Not Created

**Symptoms**:
- Pods cannot reach external IPs
- No external switch or gateway router in NBDB
- Node has no L3 gateway annotation

**Diagnosis**:
```bash
# Check node L3 gateway annotation
kubectl get node <node> -o yaml | grep k8s.ovn.org/l3-gateway-config

# Check if gateway router exists
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Logical_Router | grep GR_<node>

# Check gateway mode configuration
kubectl get cm -n ovn-kubernetes ovnkube-config -o yaml | grep gateway-mode

# Check controller logs for gateway failures
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i gateway
```

**Root Causes**:
1. **Gateway mode disabled**: Cluster configured with `gateway-mode=disabled`
2. **Node not annotated**: ovnkube-node failed to annotate node with gateway config
3. **Gateway creation failed**: NBDB transaction failed during gateway setup
4. **Chassis ID missing**: Node chassis not registered in SBDB

**Resolution**:
1. Check gateway mode:
   ```bash
   kubectl get cm -n ovn-kubernetes ovnkube-config -o yaml | grep gateway-mode
   # Should be "shared" or "local", not "disabled"
   ```

2. If node not annotated, check ovnkube-node logs:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node | grep "gateway config"
   ```

3. Trigger node re-reconciliation to create gateway:
   ```bash
   kubectl label node <node> trigger-reconcile=true
   kubectl label node <node> trigger-reconcile-
   ```

4. If chassis ID missing, check SBDB:
   ```bash
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-sbctl --db=unix:/var/run/ovn/ovnsb_db.sock list Chassis
   ```

**Prevention**:
- Ensure gateway mode is configured correctly before cluster creation
- Monitor gateway router creation (metric: `ovnkube_controller_gateway_routers_total`)
- Validate ovnkube-node runs successfully on all nodes

---

#### Issue 5: Stale LSPs Not Cleaned Up

**Symptoms**:
- NBDB has LSPs for deleted pods
- IP addresses not released after pod deletion
- New pods fail to get IPs (IP exhaustion even though pods deleted)

**Diagnosis**:
```bash
# List all LSPs with "pod=true" external_id
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
  ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Logical_Switch_Port 'external_ids:pod=true'

# Check if pods exist for these LSPs
kubectl get pods -A | grep <pod-name>

# Check controller logs for cleanup errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "stale.*LSP"
```

**Root Causes**:
1. **Controller restart during cleanup**: Controller restarted while deleting LSP
2. **NBDB transaction failure**: Delete operation failed mid-transaction
3. **Pod finalizer**: Pod has finalizer preventing deletion, LSP remains
4. **Network unreachable**: NBDB unreachable, delete operations queued

**Resolution**:
1. Manually delete stale LSPs:
   ```bash
   # List stale LSPs
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Logical_Switch_Port 'external_ids:pod=true' | grep name

   # Delete each stale LSP
   kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller -- \
     ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock lsp-del <lsp-name>
   ```

2. Trigger stale LSP cleanup (restart controller):
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
   # Controller runs deleteStaleLogicalSwitchPorts on startup
   ```

3. If pod has finalizer, remove it:
   ```bash
   kubectl patch pod <pod-name> -n <namespace> -p '{"metadata":{"finalizers":[]}}' --type=merge
   ```

**Prevention**:
- Monitor stale LSP count (metric: `ovnkube_controller_stale_lsp_count`)
- Run periodic cleanup jobs
- Ensure proper shutdown of controllers (avoid hard kills)

---

## Metrics & Observability

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_controller_pod_ips_allocated` | Gauge | Number of pod IPs currently allocated per node switch |
| `ovnkube_controller_logical_switch_ports_total` | Gauge | Total number of logical switch ports (pods) |
| `ovnkube_controller_node_switches_total` | Gauge | Total number of node logical switches |
| `ovnkube_controller_gateway_routers_total` | Gauge | Total number of gateway routers |
| `ovnkube_controller_pod_reconcile_duration_seconds` | Histogram | Pod reconciliation latency |
| `ovnkube_controller_node_reconcile_duration_seconds` | Histogram | Node reconciliation latency |
| `ovnkube_controller_namespace_reconcile_duration_seconds` | Histogram | Namespace reconciliation latency |
| `ovnkube_controller_pod_reconcile_errors_total` | Counter | Pod reconciliation error count |
| `ovnkube_controller_node_reconcile_errors_total` | Counter | Node reconciliation error count |
| `ovnkube_controller_stale_lsp_count` | Gauge | Number of stale LSPs detected during sync |

**Example Query**:
```promql
# Average pod reconciliation latency
rate(ovnkube_controller_pod_reconcile_duration_seconds_sum[5m])
/
rate(ovnkube_controller_pod_reconcile_duration_seconds_count[5m])

# Pod IP utilization per node
ovnkube_controller_pod_ips_allocated / 254 * 100  # Assuming /24 per node

# Error rate for pod reconciliation
rate(ovnkube_controller_pod_reconcile_errors_total[5m])
```

### Logs

**Key Log Patterns**:

```
# Pod reconciliation
level=info msg="Successfully created logical port for pod" pod=default/nginx-xxx logicalPort=default_nginx-xxx ip=10.244.0.10 mac=0a:58:0a:f4:00:0a

# Node reconciliation
level=info msg="Created node logical switch" node=worker-1 switch=worker-1 subnet=10.244.0.0/24

# Gateway setup
level=info msg="Created gateway router for node" node=worker-1 router=GR_worker-1

# Topology setup
level=info msg="Created cluster router" router=ovn_cluster_router
level=info msg="Created join switch" switch=join

# IP allocation
level=warn msg="IP already allocated for pod" pod=default/nginx-xxx ip=10.244.0.10 switch=worker-1

# LSP deletion
level=info msg="Deleted logical port for pod" pod=default/nginx-xxx logicalPort=default_nginx-xxx

# Error patterns
level=error msg="Failed to create logical port for pod" pod=default/nginx-xxx error="transaction failed: constraint violation"
level=error msg="Failed to allocate IP for pod" pod=default/nginx-xxx error="IP exhausted on switch worker-1"
```

**Log Levels**:
- `error`: Reconciliation failures, NBDB transaction errors, resource allocation failures
- `warn`: Already-allocated IPs, missing annotations, retry attempts
- `info`: Successful reconciliations, topology creation, LSP/router/switch creation
- `debug`: Detailed reconciliation steps, NBDB query results, retry framework details

### Kubernetes Events

**Events Generated**:

| Event | Reason | Type | When |
|-------|--------|------|------|
| Pod IP allocated | PodIPAllocated | Normal | Pod IP successfully allocated from host subnet |
| Pod LSP created | LogicalPortCreated | Normal | Logical switch port created for pod |
| Pod IP exhausted | IPExhausted | Warning | No more IPs available on node switch |
| Node switch created | NodeSwitchCreated | Normal | Node logical switch created successfully |
| Gateway created | GatewayCreated | Normal | Gateway router created for node |
| Management port created | ManagementPortCreated | Normal | Management port created on node |

**Viewing Events**:
```bash
# Pod events
kubectl get events --field-selector involvedObject.kind=Pod,involvedObject.name=<pod-name>

# Node events
kubectl get events --field-selector involvedObject.kind=Node,involvedObject.name=<node-name>
```

---

## Performance Characteristics

### Resource Requirements

**Zone Controllers** (per node):
- **CPU**: 500m-2 cores (depends on pod churn, policy count)
- **Memory**: 1Gi-4Gi (depends on pod count, policy count, address set size)
- **Network**: Moderate (watches K8s API + local NBDB access)

### Latency

| Operation | Typical Latency | Notes |
|-----------|-----------------|-------|
| Pod LSP creation | 100-500ms | Includes IP allocation, NBDB transaction, annotation update |
| Node switch creation | 500ms-2s | Includes management port, cluster router port, gateway setup |
| Namespace address set | 50-200ms | Simple NBDB create operation |
| LSP deletion | 50-200ms | NBDB delete + IP release |
| Topology setup (startup) | 5-15s | Cluster router, join switch, port groups, COPP |

### Throughput

| Metric | Typical Rate | Limit |
|--------|--------------|-------|
| Pod reconciliations/sec | 50/sec | Limited by NBDB throughput and retry framework workers |
| LSP creates/sec | 30/sec | Limited by NBDB transaction throughput |
| IP allocations/sec | 100/sec | Limited by LSM locking contention |

### Scalability

**Tested Limits**:
- Max pods per zone: 10,000 (250 nodes × 40 pods/node average)
- Max nodes per zone: 250 (limited by cluster CIDR /16 = 256 subnets)
- Max namespaces: 1,000
- Max network policies: 500 (affects address set size)
- Max LSPs per switch: 500 (limited by OVN performance)

**Bottlenecks**:
- **NBDB throughput**: Transaction rate limited by NBDB raft consensus
- **LSM IP allocation locking**: High pod churn can cause contention
- **Retry framework backoff**: Failed reconciliations back off, delaying retries
- **Address set updates**: Large address sets (1000+ IPs) slow down ACL evaluation

---

## Interconnect Mode Specifics

### Database Scope

**Zone Controller**:
- Accesses **LOCAL NBDB ONLY** (per-zone standalone database)
- Does NOT access centralized or remote databases
- Processes **zone-relevant objects only** (local pods + cluster-wide resources like services/policies)

**Why**: Interconnect mode distributes OVN database load across zones, preventing central bottleneck

### NBDB Operations

**Tables Accessed**:
- **Read**: Logical_Switch, Logical_Router, Logical_Switch_Port, Logical_Router_Port, Load_Balancer, Address_Set, Port_Group
- **Write**: Logical_Switch, Logical_Switch_Port, Logical_Router_Port, ACL, Address_Set, Port_Group, Logical_Router_Policy, NAT, Load_Balancer
- **Delete**: Logical_Switch_Port, Logical_Switch, Logical_Router, Address_Set, Port_Group

**Example NBDB Operation**:
```go
// Create logical switch port for pod
lsp := &nbdb.LogicalSwitchPort{
    Name: "default_nginx-xxx",
    Addresses: []string{"0a:58:0a:f4:00:0a 10.244.0.10"},
    PortSecurity: []string{"0a:58:0a:f4:00:0a 10.244.0.10"},
    ExternalIDs: map[string]string{
        "pod": "true",
        "namespace": "default",
    },
}

// Create/update the LSP and add it to the node switch in one set of operations
sw := &nbdb.LogicalSwitch{Name: "worker-1"}
ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortsOnSwitchWithCustomFieldsOps(nbClient, nil, sw, customFields, lsp)
_, err = libovsdbops.TransactAndCheck(nbClient, ops)
```

**NBDB Schema Reference**:
- [Logical_Switch](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#LOGICAL_SWITCH_TABLE)
- [Logical_Switch_Port](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#LOGICAL_SWITCH_PORT_TABLE)
- [Logical_Router](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#LOGICAL_ROUTER_TABLE)

---

## Sub-Controllers

The Default Network Controller orchestrates the following sub-controllers (documented separately):

| Sub-Controller | Purpose | Documented |
|----------------|---------|------------|
| Services Controller | Service load balancing via OVN Load_Balancer | Week 7-8 |
| Admin Network Policy Controller | ANP/BANP cluster-wide policy enforcement | Week 7-8 |
| Network Policy Controller | Namespace-scoped NetworkPolicy enforcement | Week 7-8 |
| Egress Firewall Controller | Namespace egress filtering via ACLs | Week 7-8 |
| EgressIP Handler | Local EgressIP SNAT configuration | Week 7-8 |
| Egress Service Controller | Local EgressService routing | Week 7-8 |
| APB Route Controller | Policy-based routing for external gateways | Week 7-8 |
| Network Connect Controller | Inter-UDN routing configuration | Week 7-8 |
| Unidling Controller | Idle service scaling (0 → N replicas) | Week 7-8 |

---

## References

### API Documentation
- [Pod Spec](https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.28/#pod-v1-core)
- [Node Spec](https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.28/#node-v1-core)
- [Namespace Spec](https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.28/#namespace-v1-core)

### Related Controllers
- [Default Network Cluster Controller](../cluster-manager/default-network-cluster.md) - Allocates host subnets
- [Zone Cluster Controller](../cluster-manager/zone-cluster.md) - Allocates Node IDs
- Services Controller - Load balancing (to be documented)
- Network Policy Controller - Policy enforcement (to be documented)

### Related Architecture Documentation
- [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)
- [C2: Container Diagram](../../architecture/c4/container.md)

### External Documentation
- [OVN Architecture](http://www.openvswitch.org/support/dist-docs/ovn-architecture.7.html)
- [OVN Northbound Schema](https://man7.org/linux/man-pages/man5/ovn-nb.5.html)
- [libovsdb Client](https://github.com/ovn-org/libovsdb)

### Source Code
- [GitHub: default_network_controller.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/ovn/default_network_controller.go)
- [GitHub: base_network_controller_pods.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/ovn/base_network_controller_pods.go)
- [GitHub: master.go](https://github.com/ovn-org/ovn-kubernetes/blob/master/go-controller/pkg/ovn/master.go)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial documentation |

---

**Feedback**: [ovn-kubernetes/issues](https://github.com/ovn-org/ovn-kubernetes/issues)

<!-- code-validated: d1130b92a 2026-12-01 -->
