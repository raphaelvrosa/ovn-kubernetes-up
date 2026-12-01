# Layer3 UDN Network Controller

> **Status**: Complete
> **Last Updated**: 2026-04-29
> **Author**: Documentation Team  
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Manages Layer3 topology for User Defined Networks (UDN) by creating per-node logical switches connected via a cluster router, enabling routed pod-to-pod communication with subnet isolation across nodes.

**Deployment**:
- **Component**: ovnkube-controller
- **Replicas**: 1 per node (DaemonSet)
- **Scope**: Per-zone (creates resources in local NBDB)
- **Network Type**: Secondary network (User Defined Network)
- **Topology**: Layer3 (routed, per-node subnets, distributed gateway)

**API Versions**:
- k8s.ovn.org/v1 (UserDefinedNetwork)
- k8s.cni.cncf.io/v1 (NetworkAttachmentDefinition)

**Source Files**:
- Primary: `go-controller/pkg/ovn/layer3_user_defined_network_controller.go`
- Base Implementation: `go-controller/pkg/ovn/base_network_controller_user_defined.go`
- Controller Manager: `go-controller/pkg/controllermanager/controller_manager.go` (`NewNetworkController`)
- Shared Node Controller: `go-controller/pkg/controllers/node/node_controller.go` (`NodeController`, `NodeHandler`)

**Metrics Endpoint**: `:9108/metrics`

**Feature Flags**: 
- `--enable-multi-network` (required)
- `--enable-network-segmentation` (for primary UDNs)

---

## Architecture

### Key Differences from Layer2

| Aspect | Layer2 UDN | Layer3 UDN |
|--------|------------|------------|
| **Topology** | Single cluster-wide switch | Per-node switches + cluster router |
| **Subnets** | One subnet for entire network | Per-node subnets |
| **Routing** | Layer2 forwarding (MAC-based) | Layer3 routing (IP-based) |
| **Broadcast Domain** | All pods in one domain | Each node is separate domain |
| **Join Switch** | Not used | Used for cluster router connections (primary UDNs) |
| **Gateway Router** | Per-node GR for external | Per-node GR + cluster router |
| **Service Controller** | Embedded | Embedded |
| **IPAM** | Cluster-wide pool | Per-node pools |

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["Layer3 UDN Network Controller"]
        direction TB
        Main[Main Controller]
        NodeMgr[Node Manager]
        PodMgr[Pod Manager]
        SvcMgr[Service Manager]
        PolicyMgr[Network Policy Manager]
        GWMgr[Gateway Manager]
        LSMgr[Logical Switch Manager]
        ClusterRouter[Cluster Router Manager]
        JoinSwitch[Join Switch Manager]
    end

    subgraph NBDB["OVN NBDB (Zone-Local)"]
        CR[Cluster Router<br/>Routes between nodes]
        JS[Join Switch<br/>CR connections]
        LS1[Node Switch 1<br/>worker-1 pods]
        LS2[Node Switch 2<br/>worker-2 pods]
        GR1[Gateway Router 1<br/>worker-1 external]
        GR2[Gateway Router 2<br/>worker-2 external]
        LSP[Logical Switch Ports<br/>pod connections]
        LRP[Logical Router Ports<br/>node connections]
        LB[Load Balancers<br/>for Services]
        ACL[ACLs<br/>NetworkPolicy]
    end

    Main --> NodeMgr
    Main --> PodMgr
    Main --> ClusterRouter
    NodeMgr --> LSMgr
    NodeMgr --> GWMgr
    NodeMgr --> JoinSwitch

    ClusterRouter --> CR
    JoinSwitch --> JS
    LSMgr --> LS1
    LSMgr --> LS2
    GWMgr --> GR1
    GWMgr --> GR2
    PodMgr --> LSP
    ClusterRouter --> LRP
    SvcMgr --> LB
    PolicyMgr --> ACL

    LSP -.->|Attached to| LS1
    LSP -.->|Attached to| LS2
    LS1 -.->|Connected via| CR
    LS2 -.->|Connected via| CR
    CR -.->|Connected to| JS
    GR1 -.->|Connected to| LS1
    GR2 -.->|Connected to| LS2

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef ovn fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff

    class Main,NodeMgr,PodMgr,SvcMgr,PolicyMgr,GWMgr,LSMgr,ClusterRouter,JoinSwitch controller
    class CR,JS,LS1,LS2,GR1,GR2,LSP,LRP,LB,ACL ovn
```

### Topology Example

```
Primary UDN Layer3 Network: "tenant-network"
Subnet: 10.100.0.0/16 (divided per-node)

┌─────────────────────────────────────────────────────────────┐
│                     Cluster Router                          │
│              (tenant-network-cluster-router)                │
│   Routes: 10.100.0.0/24 → worker-1                         │
│           10.100.1.0/24 → worker-2                         │
└──────────┬──────────────────────────┬───────────────────────┘
           │                          │
           │ LRP (via Join Switch)    │ LRP (via Join Switch)
           │                          │
    ┌──────▼────────┐         ┌───────▼───────┐
    │ Node Switch 1 │         │ Node Switch 2 │
    │  worker-1     │         │  worker-2     │
    │ 10.100.0.0/24 │         │ 10.100.1.0/24 │
    └───┬──┬────────┘         └────┬──┬───────┘
        │  │                       │  │
      Pod1 Pod2                  Pod3 Pod4
   .0.5  .0.6                   .1.5  .1.6

Traffic Flow: Pod1 (10.100.0.5) → Pod3 (10.100.1.5)
  1. Pod1 → Node Switch 1
  2. Node Switch 1 → Cluster Router (route lookup)
  3. Cluster Router → Node Switch 2 (via routing table)
  4. Node Switch 2 → Pod3
```

### Watches

Resources monitored by this controller:

- **Nodes**
  - Purpose: Create per-node switches, gateway routers, cluster router connections
  - Events: Add, Update, Delete
  - Handler: `Layer3UserDefinedNetworkController.ReconcileNode`, called by the shared `NodeController` (`go-controller/pkg/controllers/node/node_controller.go`) after the controller registers itself with `RegisterNodeHandler()`
  - Reconciliation: Node switch, GR, cluster router port, management port, join switch port

- **Pods**
  - Purpose: Create logical switch ports on node-specific switches
  - Events: Add, Update, Delete
  - Handler: `Layer3UserDefinedNetworkControllerEventHandler.AddResource`
  - IPAM: Allocates from node-specific subnet

- **Services** (embedded service controller)
  - Purpose: Create load balancers
  - Events: Add, Update, Delete
  - Note: Similar to Layer2, uses LB groups

- **NetworkPolicies** (for primary UDNs)
  - Purpose: Enforce ingress/egress via ACLs
  - Events: Add, Update, Delete
  - Filter: Primary UDN namespaces only

- **MultiNetworkPolicies** (if multi-network policies enabled)
  - Purpose: Enforce policies on secondary UDNs
  - Events: Add, Update, Delete
  - Filter: Secondary UDNs with multi-network policy support

- **Namespaces** (for primary UDNs or multi-network policies)
  - Purpose: Namespace-level isolation
  - Events: Add, Update, Delete

### Creates

OVN Northbound Database resources (key differences from Layer2):

1. **Cluster Router** (single, cluster-wide)
   - Name: `<network-name>-cluster-router`
   - Type: Logical router
   - Purpose: Routes traffic between node switches
   - Routing Table: Per-node subnet routes (10.100.0.0/24 → worker-1, etc.)
   - External IDs: Network name, topology type
   - COPP: Default control plane protection UUID

2. **Join Switch** (for primary UDNs only)
   - Name: `join_<network-name>`
   - Purpose: Connects cluster router to node switches
   - Condition: `IsPrimaryNetwork() && IsNetworkSegmentationEnabled()`
   - Subnet: Join switch subnet (from network config)
   - Ports: One LRP per node switch connection

3. **Node Switches** (per-node, not cluster-wide)
   - Name: `<network-name>_<node-name>`
   - Type: Logical switch per node
   - Subnet: Node-specific subnet (e.g., 10.100.0.0/24 for worker-1)
   - Purpose: Local broadcast domain for node's pods
   - IPAM: Excludes node gateway IP, management IP
   - Ports: Pod LSPs + LRP to cluster router

4. **Logical Switch Ports (LSP)**
   - Name: `<network-name>_<namespace>_<pod-name>`
   - Attached to: Node-specific switch (not cluster switch)
   - IP Allocation: From node's subnet pool
   - Similar to Layer2 otherwise

5. **Logical Router Ports (LRP)**
   - **Cluster Router → Node Switch**: One per node
     - IP: First IP in node subnet (e.g., 10.100.0.1/24)
     - MAC: Generated
     - Gateway chassis: Node's chassis
   
   - **Cluster Router → Join Switch** (primary UDNs):
     - IP: Allocated from join switch subnet
     - Purpose: Connects CR to join switch
     - One port total

6. **Gateway Routers** (per node)
   - Name: `GR_<network-name>_<node-name>`
   - Purpose: External connectivity per node
   - Connection: Connected to node switch (not cluster switch)
   - Similar to Layer2 GR otherwise

7. **Load Balancer Groups**
   - Cluster Group: Attached to all node switches + GRs
   - Switch Group: Attached to all node switches
   - Router Group: Attached to all GRs
   - **Key Difference**: Multiple switches instead of one

8. **Routing Table Entries**
   - Added to Cluster Router
   - One route per node: `<node-subnet> → <node-switch-lrp>`
   - Example: `10.100.0.0/24` via `10.100.0.1` (LRP for worker-1)
   - Updated dynamically as nodes added/removed

### Reconciliation

#### Node Reconciliation

**Layer3-Specific Node Add**:

```go
func (oc *Layer3UserDefinedNetworkController) addUpdateLocalNodeEvent(_ context.Context, node *corev1.Node, nSyncs *nodeSyncs) error {
    // Nodes without a host subnet only get a "no host subnet" entry in the
    // logical switch manager; nothing is synced when no nSyncs flag is set.

    // Advertisement state is read once so every SNAT/isolation decision agrees.
    isUDNAdvertised := util.IsPodNetworkAdvertisedAtNode(oc, node.Name)

    // (no-overlay transport with outbound SNAT only) sync the SNAT exemption
    // address set before any SNAT referencing it is created.

    // 1. Parse the node subnet annotation and create the node switch
    if nSyncs.syncNode {
        hostSubnets, err = oc.addNode(node, isUDNAdvertised)
        // on error: mark all per-node sync maps as failed and return
    }

    // 2. Create logical router port from cluster router to node switch
    if nSyncs.syncClusterRouterPort {
        err = oc.syncNodeClusterRouterPort(node, hostSubnets)
    }

    // 3. Create management port (primary UDNs)
    if util.IsNetworkSegmentationSupportEnabled() && oc.IsPrimaryNetwork() && nSyncs.syncMgmtPort {
        hostSubnets, err := util.ParseNodeHostSubnetAnnotation(node, oc.GetNetworkName())
        _, err = oc.syncNodeManagementPort(node, oc.GetNetworkScopedSwitchName(node.Name),
            oc.GetNetworkScopedClusterRouterName(), hostSubnets)
    }

    // 4. Create logical ports for pods already on a newly added node
    if nSyncs.syncNode {
        errs = append(errs, oc.addAllPodsOnNode(node.Name)...)
    }

    // 5. Create/sync the gateway router for the node (primary UDNs)
    if util.IsNetworkSegmentationSupportEnabled() && oc.IsPrimaryNetwork() && nSyncs.syncGw {
        gwManager := oc.gatewayManagerForNode(node.Name)
        oc.gatewayManagers.Store(node.Name, gwManager)
        gwConfig, err := oc.nodeGatewayConfig(node, isUDNAdvertised)
        err = gwManager.SyncGateway(node, gwConfig)
        // pods on the node are added again after a gateway sync
    }

    // 6. Sync zone interconnect
    if oc.hasInterconnectTransport() && nSyncs.syncZoneIC {
        err = oc.zoneICHandler.AddLocalZoneNode(node)
    }

    // 7. EgressIP reroute policies for the node (primary UDNs, nSyncs.syncReroute)
    // ...
}
```

Each step that fails records the node in a per-step `sync.Map` (`addNodeFailed`, `nodeClusterRouterPortFailed`, `mgmtPortFailed`, `gatewaysFailed`, `syncZoneICFailed`) so that `ReconcileNode` retries only that step on the next pass.

**Key Differences from Layer2**:
- Uses the node-specific subnet from the node's subnet annotation (allocated by cluster manager), not a cluster-wide pool
- Creates node switch (not adding to cluster switch)
- Creates cluster router port for this node

#### Pod Reconciliation

**IPAM Differences**:
- Layer2: Allocates from cluster-wide pool
- Layer3: Allocates from **node-specific** subnet

```go
// Pod on worker-1 gets IP from 10.100.0.0/24
// Pod on worker-2 gets IP from 10.100.1.0/24
podIP := allocateFromNodeSubnet(pod.Spec.NodeName, networkName)
```

**LSP Attachment**:
- Layer2: Attaches to cluster switch
- Layer3: Attaches to **node switch**

#### Join Switch Configuration (Primary UDNs)

Created during `init()` for primary UDNs:

```go
if util.IsNetworkSegmentationSupportEnabled() && oc.IsPrimaryNetwork() {
    // Create join switch
    err := oc.gatewayTopologyFactory.NewJoinSwitch(
        clusterRouter,
        oc.GetNetInfo(),
        oc.ovnClusterLRPToJoinIfAddrs,
    )
    
    // Join switch ports:
    // 1. LRP from cluster router to join switch
    // 2. Gateway router connections (via join switch)
}
```

**Purpose**: In primary UDNs, the join switch acts as a central connection point for:
- Cluster router to node switches
- Gateway routers to cluster router
- Similar to default network's join switch topology

---

## Lifecycle

### Instantiation

Created by `ControllerManager.NewNetworkController()` when topology is Layer3:

```go
// go-controller/pkg/controllermanager/controller_manager.go (NewNetworkController)
case ovntypes.Layer3Topology:
    oc, err := ovn.NewLayer3UserDefinedNetworkController(cnci, nInfo, cm.networkManager.Interface(), cm.routeImportManager,
        cm.eIPController, cm.portCache, cm.addressSetManager, cm.nodeController, cm.serviceController)
    if err != nil {
        return nil, err
    }
    return oc, nil
```

**Constructor** (`NewLayer3UserDefinedNetworkController`):

1. Create address set factory (IPv4/IPv6)
2. Create logical switch manager (per-node switches)
3. Initialize base controller structs, reusing the shared `PortCache`, `AddressSetManager` and the node annotation cache of the shared `NodeController`
4. Initialize gateway topology factory
5. Create the zone interconnect handler
6. Keep a reference to the shared services controller (primary UDNs with network segmentation enabled)
7. Create the pod annotation allocator (when this controller allocates pod annotations)
8. Initialize retry frameworks (pods; namespaces and network policies for primary UDNs; namespaces and multi-network policies when multi-network policy is enabled). Nodes are not handled through a retry framework.

### Execution

#### Start Phase

```go
func (oc *Layer3UserDefinedNetworkController) Start(ctx context.Context) error {
    klog.Infof("Start %s UDN controller for network %s", oc.TopologyType(), oc.GetNetworkName())
    if err := oc.init(ctx); err != nil {
        return err
    }
    if err := oc.RegisterNodeHandler(); err != nil {
        return err
    }
    if err := oc.run(ctx); err != nil {
        oc.DeregisterServiceNetwork()
        oc.DeregisterNodeHandler()
        return err
    }
    return nil
}
```

**Init Phase** (`oc.init()`):

1. **Gather Join Switch IPs** (for primary UDNs)
   - Allocate IPs for cluster router → join switch connection
   - Store in `oc.ovnClusterLRPToJoinIfAddrs`

2. **Create Default COPP**
   - Router control plane protection
   - Shared across all routers

3. **Create Cluster Router**
   - Name: `<network-name>-cluster-router`
   - Type: Distributed logical router
   - Routes: Initially empty, added per node

4. **Create Join Switch** (primary UDNs only)
   - Condition: `util.IsNetworkSegmentationSupportEnabled() && oc.IsPrimaryNetwork()`
   - Connects cluster router to gateway routers
   - Similar to default network join switch

5. **Setup Cluster Port Groups** (primary UDNs)
   - For network policy enforcement
   - Cluster-wide port groups

6. **Sync Default Multicast Policies** (primary UDNs)
   - Default allow/deny multicast rules

7. **Initialize Load Balancer Groups** (if supported)
   - Cluster, switch, router LB groups
   - Attached as nodes added

8. **Ensure no-overlay SNAT exemption address set**
   - Only when the network uses no-overlay transport with outbound SNAT enabled

**Node registration** (`oc.RegisterNodeHandler()`): registers the controller with the shared `NodeController`, which then calls `ReconcileNode` for every node.

**Run Phase** (`oc.run()`):

1. `WatchNamespaces()`
2. `waitForLocalZoneNodeLogicalSwitches()` - wait until the local zone node switches exist
3. `RegisterServiceNetwork(true)` when `oc.svcController != nil` (primary UDNs with network segmentation enabled). The network is registered with the shared services controller with a repair pass, LB groups when available, and LB templates disabled.
4. `WatchPods()`
5. Enqueue the network on the EgressIP controller (`enqueueEgressIPNetwork`)
6. `WatchMultiNetworkPolicy()` (secondary networks with multi-network policy enabled) or `WatchNetworkPolicy()` (primary UDNs)
7. Add the network to the route import manager
8. Start the NetworkQoS controller (if `EnableNetworkQoS`)

### Termination

#### Stop Phase

```go
func (oc *Layer3UserDefinedNetworkController) Stop() {
    // returns early if oc.stopChan is already nil
    klog.Infof("Stop %s UDN controller of network %s", oc.TopologyType(), oc.GetNetworkName())
    oc.unregisterEgressIPNetwork()
    oc.DeregisterServiceNetwork()
    oc.DeregisterNodeHandler()
    close(oc.stopChan)
    oc.stopChan = nil
    oc.cancelableCtx.Cancel()
    oc.wg.Wait()

    // remove policy, multi-network policy, pod and namespace handlers
    // from the watch factory, and forget the network in the route import manager
    // ...
}
```

**Stop Sequence**:
1. Unregister from the EgressIP controller, the shared services controller and the shared node controller
2. Close stop channel
3. Cancel context
4. Wait for all workers
5. Remove the watch factory handlers and forget the network in the route import manager

#### Cleanup Phase

```go
func (oc *Layer3UserDefinedNetworkController) Cleanup(_ context.Context) error {
    netName := oc.GetNetworkName()
    oc.unregisterEgressIPNetwork()

    // Cleanup-only (dummy) controller for a stale primary UDN: discover
    // and delete gateway routers from the NB DB.
    if oc.IsPrimaryNetwork() && oc.GetNetworkID() == types.InvalidID {
        err = cleanupGatewayRoutersForNetworkFromDB(oc.nbClient, oc.GetNetInfo(),
            oc.GetNetworkScopedClusterRouterName(), oc.GetNetworkScopedJoinSwitchName())
    }

    // Build ops deleting every logical switch owned by the network
    ops, err = libovsdbops.DeleteLogicalSwitchesWithPredicateOps(oc.nbClient, ops, /* network external ID == netName */)

    // Cleanup gateway managers
    oc.gatewayManagers.Range(func(nodeName, value any) bool {
        // value.(*GatewayManager).Cleanup(), errors are logged
        return true
    })

    // Build ops deleting every logical router, policy entity and QoS row owned by the network
    ops, err = libovsdbops.DeleteLogicalRoutersWithPredicateOps(oc.nbClient, ops, /* network external ID == netName */)
    ops, err = cleanupPolicyLogicalEntities(oc.nbClient, ops, oc.controllerName)
    ops, err = libovsdbops.DeleteQoSesWithPredicateOps(oc.nbClient, ops, /* network external ID == netName */)
    _, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)

    // Address sets, EgressIP address set, interconnect transit switch,
    // load balancers, load balancer groups, no-overlay SNAT exemption address set
    // ...
    return nil
}
```

**Cleanup Sequence**:
1. Unregister the network from the EgressIP controller
2. For a cleanup-only controller of a stale primary UDN, delete gateway routers discovered in the NB DB
3. Delete all logical switches of the network (their ports, including pod and management ports, are removed with them)
4. Clean up the per-node gateway managers (gateway routers)
5. Delete all logical routers of the network (cluster router and its ports/routes)
6. Delete port groups and ACLs (`cleanupPolicyLogicalEntities`) and QoS rows
7. Delete address sets (`AddressSetManager.CleanupForController`) and the EgressIP served-pods address set
8. Clean up the zone interconnect transit switch (`zoneICHandler.Cleanup`)
9. Delete load balancers owned by the network and the load balancer groups
10. Delete the no-overlay SNAT exemption address set

---

## Data Flow

### Pod-to-Pod Traffic (Different Nodes)

```mermaid
sequenceDiagram
    participant P1 as Pod1<br/>10.100.0.5<br/>worker-1
    participant NS1 as Node Switch 1<br/>worker-1
    participant CR as Cluster Router
    participant NS2 as Node Switch 2<br/>worker-2
    participant P2 as Pod2<br/>10.100.1.6<br/>worker-2

    P1->>NS1: Send to 10.100.1.6
    NS1->>NS1: Lookup: dst not local
    NS1->>CR: Forward via LRP<br/>(default route)
    CR->>CR: Route lookup:<br/>10.100.1.0/24 → worker-2
    CR->>NS2: Forward via LRP to NS2
    NS2->>NS2: Lookup: dst is Pod2
    NS2->>P2: Deliver
```

### Pod-to-Pod Traffic (Same Node)

```mermaid
sequenceDiagram
    participant P1 as Pod1<br/>10.100.0.5<br/>worker-1
    participant NS1 as Node Switch 1<br/>worker-1
    participant P2 as Pod2<br/>10.100.0.6<br/>worker-1

    P1->>NS1: Send to 10.100.0.6
    NS1->>NS1: Lookup: dst is local Pod2
    NS1->>P2: Deliver (L2 forwarding)
```

**Key Difference**: Same-node traffic stays within node switch (L2), cross-node traffic goes through cluster router (L3).

---

## Configuration

### Network Configuration

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: example-layer3-network
spec:
  topology: Layer3
  layer3:
    role: Primary  # or Secondary
    subnets:
    - 10.100.0.0/16
    # Per-node subnets carved from this range:
    # worker-1: 10.100.0.0/24
    # worker-2: 10.100.1.0/24
    # ...
    mtu: 1400
    ipamLifecycle: Persistent
```

**Subnet Allocation**:
- Layer2: Single subnet used cluster-wide
- Layer3: Parent subnet carved into /24 per-node subnets (default)

### Feature Flags

| Flag | Required | Description |
|------|----------|-------------|
| `--enable-multi-network` | Yes | Enable UDN support |
| `--enable-network-segmentation` | No | Required for primary UDNs with join switch |

---

## Troubleshooting

### Common Issues

#### Issue 1: Cross-Node Pod Communication Fails

**Symptoms**:
- Pods on different nodes can't reach each other
- Same-node communication works

**Diagnosis**:
```bash
# Check cluster router exists
ovn-nbctl find Logical_Router name=<network-name>-cluster-router

# Check routing table
ovn-nbctl lr-route-list <network-name>-cluster-router

# Verify routes for each node subnet
# Should see: 10.100.0.0/24 via 10.100.0.1 (worker-1)
#             10.100.1.0/24 via 10.100.1.1 (worker-2)
```

**Common Causes**:
1. Missing route in cluster router
2. Node switch not connected to cluster router
3. LRP missing between cluster router and node switch

**Fix**:
- Verify node add succeeded (check logs)
- Recreate node switch connection (delete/re-add node)

#### Issue 2: Pod Gets Wrong IP Subnet

**Symptoms**:
- Pod on worker-1 gets IP from worker-2's subnet

**Diagnosis**:
```bash
# Check node subnet allocation
ovn-nbctl find Logical_Switch name=<network-name>_worker-1 other_config

# Verify pod's node name matches
kubectl get pod <pod> -o json | jq .spec.nodeName
```

**Common Causes**:
1. Pod scheduled to different node
2. Node subnet allocation failure
3. IPAM cache corruption

**Fix**:
- Restart ovnkube-controller on node
- Clear IPAM cache

#### Issue 3: Join Switch Missing (Primary UDN)

**Symptoms**:
- Primary UDN doesn't create join switch
- Gateway router connections fail

**Diagnosis**:
```bash
# Check join switch exists
ovn-nbctl find Logical_Switch name=join_<network-name>

# Check network segmentation is enabled
kubectl get configmap -n ovn-kubernetes ovnkube-config -o yaml | grep network-segmentation
```

**Common Causes**:
1. `--enable-network-segmentation` not set
2. Network configured as secondary (not primary)

**Fix**:
- Enable network segmentation feature flag
- Set `layer3.role: Primary` in UserDefinedNetwork

### Debug Commands

```bash
# Show cluster router
ovn-nbctl lr-list | grep <network-name>
ovn-nbctl lr-route-list <network-name>-cluster-router

# Show node switches
ovn-nbctl find Logical_Switch name~"<network-name>_"

# Show cluster router ports
ovn-nbctl find Logical_Router_Port name~"rtos-<network-name>_"

# Show join switch (primary UDNs)
ovn-nbctl show join_<network-name>

# Verify pod IP is from correct node subnet
ovn-nbctl find Logical_Switch_Port name=<network-name>_<namespace>_<pod-name>
```

---

## Metrics

Same metrics as Layer2 UDN, exported on `:9108/metrics`.

---

## Testing

### Unit Tests

**Test Files** (1,433+ lines of Layer3-specific tests):
- `go-controller/pkg/ovn/layer3_user_defined_network_controller_test.go` - Layer3 UDN controller unit tests (primary test suite)
- `go-controller/pkg/ovn/base_network_controller_user_defined_test.go` - Base UDN controller shared logic (247 lines)
- `go-controller/pkg/clustermanager/user_defined_network_unit_test.go` - UDN resource management tests
- `go-controller/pkg/networkmanager/nad_controller_test.go` - NAD processing tests
- `go-controller/pkg/node/user_defined_node_network_controller_test.go` - Node-level UDN tests
- `go-controller/pkg/node/gateway_udn_test.go` - UDN gateway configuration tests

**Test Scenarios Covered**:

1. **Pod Lifecycle with Per-Node Subnets**:
   - Pod creation on Layer3 UDN (gets IP from node-specific /24 subnet)
   - Pod allocation on different nodes with different subnet ranges
   - Multi-homed pod operations (default + Layer3 secondary)
   - Pod migration and IP reallocation

2. **Network Topology**:
   - Secondary UDN (dual interfaces: eth0 + net1)
   - Primary UDN (single interface: eth0 on UDN, no default network)
   - Join Switch creation for primary UDNs (network segmentation enabled)
   - Cluster Router creation and LRP attachment for each node
   - Interconnect (IC) cluster scenarios

3. **Routing and Inter-Node Traffic**:
   - Cluster router routing table population (per-node /24 routes)
   - Cross-node pod-to-pod routing via cluster router
   - Join Switch connectivity to Gateway Routers (primary UDNs only)
   - Dynamic route updates on node add/remove

4. **Gateway Modes**:
   - Shared Gateway (SGW) mode with external connectivity
   - Local Gateway (LGW) mode
   - Per-pod SNAT enablement for external traffic

5. **IPAM Per-Node Allocation**:
   - Automatic per-node /24 subnet allocation from cluster /16
   - IP allocation within node subnet range (e.g., node1: 172.17.0.0/24, node2: 172.17.1.0/24)
   - IP release and reallocation on pod churn

**Test Coverage**: ~78% (Layer3-specific logic + base controller shared code)

**Running Unit Tests**:
```bash
# Run all Layer3 UDN controller tests
cd go-controller
make test-go WHAT=./pkg/ovn TEST_ARGS="-ginkgo.focus='layer 3 network'"

# Run specific test suites
make test-go WHAT=./pkg/ovn TEST_ARGS="-ginkgo.focus='layer3.*user.*defined'"
make test-go WHAT=./pkg/ovn TEST_ARGS="-ginkgo.focus='Join Switch'"
```

### E2E Tests

**Test Files** (same network segmentation suite as Layer2, covers both topologies):
- `test/e2e/network_segmentation.go` (2,517 lines) - Main UDN E2E test suite
- `test/e2e/network_segmentation_services.go` (569 lines) - Service load balancing on Layer3
- `test/e2e/network_segmentation_policy.go` (454 lines) - MultiNetworkPolicy enforcement
- `test/e2e/network_segmentation_endpointslices_mirror.go` (308 lines) - EndpointSlice mirroring

**E2E Test Scenarios Covered**:

1. **Layer3 Primary UDN**:
   - Pod creation with primary UDN (`role: Primary`, `topology: layer3`)
   - Network-status annotation validation (interface `ovn-udn1`)
   - Per-node IP allocation verification (pods on node1 get 172.17.0.x, node2 get 172.17.1.x)
   - Cluster router routing table validation

2. **Cross-Node Pod-to-Pod Connectivity**:
   - Pod on node1 (172.17.0.10) → Pod on node2 (172.17.1.20)
   - Packet flow: LSP → node1 switch → cluster router → node2 switch → LSP
   - Geneve tunnel encapsulation between nodes
   - IPv4 and IPv6 dual-stack routing

3. **Join Switch Integration** (Primary UDNs with network segmentation):
   - Join Switch creation and attachment to cluster router
   - Gateway Router connectivity via Join Switch
   - External traffic routing: Pod → Cluster Router → Join Switch → GR → External
   - SNAT policy application at Gateway Router

4. **Service Load Balancing on Layer3**:
   - ClusterIP service with endpoints across multiple nodes (different subnets)
   - Service-to-pod routing across node boundaries
   - Load balancer group attachment to cluster router
   - Endpoint mirroring for cross-network service access

5. **Multicast Support**:
   - Multicast UDP traffic between nodes on Layer3 UDN
   - IGMP query reception and forwarding via cluster router

6. **CRD Types**:
   - NAD-based Layer3 UDN creation
   - UserDefinedNetwork CRD with `topology: layer3`
   - ClusterUserDefinedNetwork for multi-namespace Layer3 networks

**Running E2E Tests**:
```bash
# Run Layer3-specific tests
cd test/e2e
make test-e2e FOCUS="L3 primary UDN"

# Run routing tests
make test-e2e FOCUS="layer3.*network"

# Run Join Switch tests (network segmentation enabled)
make test-e2e FOCUS="primary.*layer3"
```

### Integration Tests

Layer3 UDN controller integration coverage:

- **Cluster Router + Per-Node Switches**: Verified via E2E tests that exercise cluster router routing across node switches
- **Join Switch + Gateway Routers**: Tested with network segmentation feature enabled (primary UDNs only)
- **IPAM Controller**: Per-node subnet allocation and IP assignment
- **Service Controller**: Load balancer synchronization with cluster router

**Integration Coverage**: Comprehensive E2E coverage validates full stack integration (Cluster Manager → OVN Controller → OVN NBDB/SBDB → OVS flows)

---

## Related Components

### Upstream Dependencies

- [UserDefinedNetwork Cluster Controller](../cluster-manager/userdefinednetwork-cluster.md) - Creates NADs
- [UDN Enabled Services Controller](udnenabledsvc-controller.md) - Cross-network service access

### Downstream Consumers

- **EgressIP Controller**: Uses gateway routers for SNAT
- **Network Connect Controller**: Uses cluster router for inter-UDN routing

### Shared Resources

- **Port Cache**: Shared LSP cache
- **Watch Factory**: Multiplexed informers
- **NBDB Client**: Shared libovsdb client

---

## References

- [User Defined Networks Feature Guide](../../api-reference/userdefinednetwork-api-spec.md)
- [Layer3 UDN Network Controller Source](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/layer3_user_defined_network_controller.go)
- [Base UDN Controller Source](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/base_network_controller_user_defined.go)
- [UserDefinedNetwork CRD API](../../api-reference/userdefinednetwork-api-spec.md)

---

**Document Version**: 1.0.0  
**Last Validated**: 2026-04-29  
**Source Code Version**: main branch

<!-- code-validated: d1130b92a 2026-12-01 -->
