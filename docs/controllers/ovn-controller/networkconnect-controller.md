# Network Connect Controller

> **Last Updated**: 2026-04-17
> **Tier**: Zone-Level (ovnkube-controller)
> **Architecture Mode**: Interconnect (DEFAULT)
> **Status**: Production

---

## Overview

The **Network Connect Controller** enables inter-UDN (User Defined Network) routing by creating OVN topology that connects multiple UDNs and CUDNs (Cluster User Defined Networks) together based on `ClusterNetworkConnect` CRs.

### Purpose

Create and manage OVN logical routers, ports, policies, and routes that enable pod-to-pod and service-to-service communication across different user-defined networks that would otherwise be isolated.

### Deployment

| Property | Value |
|----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment Type** | DaemonSet (1 per node) |
| **Runs On** | Every node (per-zone) |
| **Scope** | Zone-local OVN topology |
| **Leader Election** | No (each zone manages its own resources) |
| **Metrics Port** | 9108 |

### API Versions

| Resource | Group | Version | Kind |
|----------|-------|---------|------|
| ClusterNetworkConnect | k8s.ovn.org | v1 | ClusterNetworkConnect |

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/networkconnect/controller.go` | Main controller logic (417 lines) |
| `go-controller/pkg/ovn/controller/networkconnect/topology.go` | OVN resource creation (972 lines) |
| `go-controller/pkg/ovn/controller/networkconnect/static_subnet_and_tunnel_key_generator.go` | Tunnel key and P2P subnet calculation (199 lines) |
| `go-controller/pkg/crd/clusternetworkconnect/v1/types.go` | ClusterNetworkConnect CRD types (189 lines) |

---

## Architecture

### Three-Tier Architecture

The Network Connect feature uses a **two-tier architecture** (no node-level component):

```
┌─────────────────────────────────────────────────────────────┐
│ Tier 1: Cluster Manager (ovnkube-cluster-manager)          │
│                                                             │
│  Network Connect Cluster Controller                        │
│  ├─ Watches: ClusterNetworkConnect, NAD, Namespace         │
│  ├─ Allocates: Connect subnets (per network)               │
│  ├─ Allocates: Tunnel ID for connect-router                │
│  └─ Updates: CNC annotations with allocations              │
└─────────────────────────────────────────────────────────────┘
                            │
                            │ Annotations: network-connect-subnet
                            │              connect-router-tunnel-key
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ Tier 2: Zone Controller (ovnkube-controller, THIS)         │
│                                                             │
│  Network Connect Controller (per-zone)                     │
│  ├─ Watches: ClusterNetworkConnect, Node, NAD              │
│  ├─ Creates: Connect-router (1 per CNC)                    │
│  ├─ Creates: Patch ports (connect ↔ network routers)       │
│  ├─ Creates: Routing policies (on network routers)         │
│  └─ Creates: Static routes (on connect-router)             │
└─────────────────────────────────────────────────────────────┘
                            │
                            │ OVN NBDB Operations
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ OVN Northbound Database (per-zone)                         │
│                                                             │
│  ├─ Logical_Router: connect_router_<cnc-name>              │
│  ├─ Logical_Router_Port: crtor-* and rtocr-* ports         │
│  ├─ Logical_Router_Policy: priority 9001 reroute policies  │
│  └─ Logical_Router_Static_Route: routes to pod subnets     │
└─────────────────────────────────────────────────────────────┘
```

**No Tier 3 Component**: Network Connect operates entirely at the OVN logical layer. There are no host-level configurations or iptables rules required.

### Component Diagram

```mermaid
graph TB
    subgraph "Kubernetes API"
        CNC[ClusterNetworkConnect CR]
        NODE[Node]
        NAD[NetworkAttachmentDefinition]
    end

    subgraph "Network Connect Controller"
        CNCCTRL[CNC Controller<br/>Reconciles ClusterNetworkConnect]
        NODECTRL[Node Controller<br/>Reconciles Node changes]
        NADREC[NAD Reconciler<br/>Handles NAD updates]
        CACHE[CNC Cache<br/>networkConnectState]
    end

    subgraph "OVN NBDB (per-zone)"
        CR[Logical_Router<br/>connect_router_*]
        CRPORTS[Logical_Router_Port<br/>crtor-* ports]
        NRPORTS[Logical_Router_Port<br/>rtocr-* ports]
        LRP[Logical_Router_Policy<br/>priority 9001]
        LRSR[Logical_Router_Static_Route<br/>to pod subnets]
    end

    CNC -->|watch| CNCCTRL
    NODE -->|watch| NODECTRL
    NAD -->|triggers| NADREC

    CNCCTRL -->|queue| CACHE
    NODECTRL -->|requeue CNCs| CNCCTRL
    NADREC -->|requeue CNCs| CNCCTRL

    CACHE -->|create/update| CR
    CACHE -->|create/update| CRPORTS
    CACHE -->|create/update| NRPORTS
    CACHE -->|create/update| LRP
    CACHE -->|create/update| LRSR

    CR -.->|references| CRPORTS
    LRP -.->|nexthop| CRPORTS
    LRSR -.->|nexthop| NRPORTS
```

### Watches

| Resource | Events | Purpose |
|----------|--------|---------|
| **ClusterNetworkConnect** | Add, Update, Delete | Create/update/delete connect-router and routing topology |
| **Node** | Add, Update, Delete | Update routing policies and static routes when nodes change zones or subnets |
| **NetworkAttachmentDefinition** | Add, Update, Delete | Requeue CNCs when NADs matching network selectors change |

**Update Filters**:
- **ClusterNetworkConnect**: Only process if annotations (`network-connect-subnet`, `connect-router-tunnel-key`) or `spec.connectivity` changed
- **Node**: Only process if zone annotation, subnet annotation, or node ID annotation changed
- **NAD**: NAD reconciler is triggered by network manager; requeues matching CNCs

### Manages

| OVN Resource | Ownership | Lifecycle |
|--------------|-----------|-----------|
| **Logical_Router** | 1 per ClusterNetworkConnect | Created on CNC creation, deleted on CNC deletion |
| **Logical_Router_Port** | Multiple per connected network | Created when network selected, deleted when network removed |
| **Logical_Router_Policy** | N×(N-1) per CNC (full mesh) | Created for each network pair, deleted when network removed |
| **Logical_Router_Static_Route** | Multiple per network | Created for each node subnet, deleted when network/node removed |

**ExternalIDs Ownership**:
```go
{
    "k8s.ovn.org/owner-controller": "ovnkube-network-connect-controller",
    "k8s.ovn.org/owner-type":       "ClusterNetworkConnect",
    "k8s.ovn.org/name":             "<cnc-name>",
    "k8s.ovn.org/network-id":       "<network-id>",
    "k8s.ovn.org/node-id":          "<node-id>",  // Layer3 only
    "k8s.ovn.org/router-name":      "<router-name>",
}
```

### Dependencies

**Upstream Dependencies** (Tier 1):
- **Network Connect Cluster Controller**: Provides connect subnet allocations and tunnel ID via CNC annotations

**Peer Dependencies**:
- **Network Manager**: Provides network information (topology type, subnets, router names)
- **Default Network Controller**: Creates network routers that connect-router links to
- **User Defined Network Controller**: Creates UDN routers that connect-router links to

**Downstream Dependencies**:
- None (no Tier 3 component)

---

## Reconciliation Logic

### State Machine

```mermaid
stateDiagram-v2
    [*] --> WatchingCNC: Controller Start

    WatchingCNC --> ParseAnnotations: CNC Create/Update
    WatchingCNC --> CleanupCNC: CNC Delete

    ParseAnnotations --> WaitingTunnelID: No tunnel-key annotation
    ParseAnnotations --> CreateRouter: Has tunnel-key annotation

    WaitingTunnelID --> WatchingCNC: Wait for cluster manager

    CreateRouter --> CreatePorts: Connect router created
    CreatePorts --> CreatePolicies: Ports created (local-active only)
    CreatePolicies --> CreateRoutes: Policies created
    CreateRoutes --> WatchingCNC: Sync complete

    WatchingCNC --> RequeueCNCs: Node Add/Update/Delete
    RequeueCNCs --> ParseAnnotations: Reprocess all CNCs

    WatchingCNC --> RequeueMatchingCNCs: NAD Update
    RequeueMatchingCNCs --> ParseAnnotations: Reprocess matching CNCs

    CleanupCNC --> DeletePorts: Remove network connections
    DeletePorts --> DeletePolicies: Ports deleted
    DeletePolicies --> DeleteRouter: Policies deleted
    DeleteRouter --> [*]: Cleanup complete
```

### Reconciliation Steps

#### CNC Reconciliation (`reconcileCNC`)

```go
func (c *Controller) reconcileCNC(key string) error {
    // STEP 1: Get or create CNC state
    cncState := c.cncCache[cnc.Name]
    if !exists {
        cncState = &networkConnectState{
            name:              cnc.Name,
            connectedNetworks: sets.New[string](),
        }
        c.cncCache[cnc.Name] = cncState
    }

    // STEP 2: Create connect router (one-time operation)
    if cncState.tunnelID == 0 {
        tunnelID := ParseNetworkConnectTunnelKeyAnnotation(cnc)
        if tunnelID == 0 {
            return nil  // Wait for cluster manager to set annotation
        }
        EnsureConnectRouter(cnc, tunnelID)
        cncState.tunnelID = tunnelID
    }

    // STEP 3: Parse allocated subnets from annotation
    allocatedSubnets := ParseNetworkConnectSubnetAnnotation(cnc)
    // allocatedSubnets: map[owner]subnets
    // Example: {"layer3_1": [192.168.0.0/24], "layer2_2": [10.0.0.0/31]}

    // STEP 4: Sync network connections
    syncNetworkConnections(cnc, allocatedSubnets)
}
```

**Connect Router Creation** (one-time):
```go
router := &nbdb.LogicalRouter{
    Name: "connect_router_<cnc-name>",
    Options: map[string]string{
        "requested-tnl-key": strconv.Itoa(tunnelID),
    },
    ExternalIDs: {
        "k8s.ovn.org/name":             cnc.Name,
        "k8s.ovn.org/owner-controller": "ovnkube-network-connect-controller",
        "k8s.ovn.org/owner-type":       "ClusterNetworkConnect",
    },
}
CreateOrUpdateLogicalRouter(router)
```

#### Network Connections Sync (`syncNetworkConnections`)

```go
func (c *Controller) syncNetworkConnections(cnc, allocatedSubnets) error {
    // STEP 1: Calculate network changes
    desiredNetworks := keys(allocatedSubnets)
    connectedNetworks := cncState.connectedNetworks
    networksToCreate := desiredNetworks - connectedNetworks
    networksToDelete := connectedNetworks - desiredNetworks

    // STEP 2: For each desired network, ensure ports, policies, and routes
    for owner, subnets := range allocatedSubnets {
        netInfo := networkManager.GetNetworkByID(networkID)
        localActive := localNode != nil && networkManager.NodeHasNetwork(localNode.Name, netInfo.GetNetworkName())

        // Create/update ports (local-active: full pair; remote nodes: connect-router port only)
        ops = ensureConnectPortsOps(ops, cnc, netInfo, subnets, allNodes, localActive)

        // Create/update routing policies (local-active only)
        if localActive {
            ops = ensureRoutingPoliciesOps(ops, cncName, netInfo, allocatedSubnets, localNode)
        }

        // Create/update static routes (local-active for Layer2, all zones for Layer3)
        if netInfo.TopologyType() != Layer2 || localActive {
            ops = ensureStaticRoutesOps(ops, cnc, netInfo, subnets, allNodes)
        }

        // Transact per network
        TransactAndCheck(ops)
        cncState.connectedNetworks.Insert(owner)
    }

    // STEP 3: Cleanup deleted nodes
    DeleteLogicalRouterPortWithPredicate(connectRouterName, func(port) {
        return port.ExternalIDs["name"] == cncName && !currentNodeIDs.Has(port.ExternalIDs["node-id"])
    })
    DeleteLogicalRouterStaticRoutesWithPredicate(connectRouterName, func(route) {
        return route.ExternalIDs["name"] == cncName && !currentNodeIDs.Has(route.ExternalIDs["node-id"])
    })

    // STEP 4: Cleanup removed networks
    for owner := range networksToDelete {
        // Delete all ports for this network (both connect-router and network-router sides)
        DeleteLogicalRouterPortWithPredicate(routerName, func(port) {
            return port.ExternalIDs["name"] == cncName && port.ExternalIDs["network-id"] == networkID
        })

        // Delete all routing policies (both FROM this network and TO this network)
        DeleteLogicalRouterPoliciesWithPredicate(routerName, func(policy) {
            return policy.ExternalIDs["name"] == cncName &&
                   (policy.ExternalIDs["source-network-id"] == networkID ||
                    policy.ExternalIDs["destination-network-id"] == networkID)
        })

        // Delete all static routes for this network
        DeleteLogicalRouterStaticRoutesWithPredicate(connectRouterName, func(route) {
            return route.ExternalIDs["name"] == cncName && route.ExternalIDs["network-id"] == networkID
        })

        cncState.connectedNetworks.Delete(owner)
    }
}
```

#### Node Reconciliation (`reconcileNode`)

```go
func (c *Controller) reconcileNode(key string) error {
    // Node changes affect static routes and port types (local vs remote)
    // Requeue ALL CNCs because connect-router needs routes to all nodes across all zones
    cncs := c.cncLister.List(labels.Everything())
    for _, cnc := range cncs {
        c.cncController.Reconcile(cnc.Name)
    }
}
```

**Why requeue all CNCs on node changes?**
- Node zone change: Port type changes (local ↔ remote)
- Node subnet change: Static routes need updating
- Node add/delete: New routes or route cleanup needed
- Connect-router needs routes to **all nodes across all zones** (not just local zone)

#### NAD Reconciliation (`syncNAD`)

```go
func (c *Controller) syncNAD(key string) error {
    // NAD changes may affect which networks match CNC selectors
    nadNetwork := networkManager.GetNetInfoForNADKey(key)
    networkID := nadNetwork.GetNetworkID()

    // Find CNCs that select this network
    cncs := c.cncLister.List(labels.Everything())
    for _, cnc := range cncs {
        subnets := ParseNetworkConnectSubnetAnnotation(cnc)
        for owner := range subnets {
            ownerNetworkID := ParseNetworkOwner(owner)
            if ownerNetworkID == networkID {
                c.cncController.Reconcile(cnc.Name)  // Requeue matching CNC
                break
            }
        }
    }
}
```

### Concurrency

**Single Global Lock**:
```go
type Controller struct {
    sync.RWMutex  // Protects all controller state
    cncCache map[string]*networkConnectState
}
```

**Threadiness**: 1 worker per controller (CNC, Node, NAD reconcilers)

**Why single-threaded?**
- Complex interdependencies: Ports, policies, and routes reference each other
- Full mesh topology: N networks create N×(N-1) policies
- Transaction size control: Each network transacted separately
- Cache consistency: `connectedNetworks` tracking requires serialized access

### Error Handling

**Transient Errors** (retry with backoff):
- Network router not yet created (wait for network controller)
- Node missing annotations (wait for node controller)
- CNC missing tunnel key annotation (wait for cluster manager)

**Permanent Errors** (log warning, continue):
- Invalid owner key format: Skip network, continue with others
- Network ID not found: Skip network (may have been deleted)
- Failed to parse node annotations: Skip node, continue with others

**Cleanup Errors** (retry indefinitely):
- Failed to delete ports/policies/routes: Keep retrying until cleanup succeeds

**Suppressed Errors**:
```go
if util.IsAnnotationNotSetError(err) {
    return ovntypes.NewSuppressedError(err)  // Don't log, normal wait state
}
```

---

## Detailed Components

### 1. Connect Router

**Purpose**: Central routing hub connecting multiple UDN routers.

**Naming Convention**:
```go
routerName := "connect_router_" + cncName
// Example: "connect_router_my-network-connect"
```

**Tunnel Key Assignment**:
```go
// Allocated by cluster manager, immutable
tunnelID := ParseNetworkConnectTunnelKeyAnnotation(cnc)

router := &nbdb.LogicalRouter{
    Name: routerName,
    Options: map[string]string{
        "requested-tnl-key": strconv.Itoa(tunnelID),  // Example: "12345"
    },
}
```

**Lifecycle**:
- **Created**: On first CNC reconciliation after cluster manager sets tunnel key annotation
- **Updated**: Never (tunnel key is immutable)
- **Deleted**: When CNC is deleted

**OVN Northbound Schema**:
```
Logical_Router {
    name: "connect_router_<cnc-name>"
    options: {"requested-tnl-key": "<tunnel-id>"}
    ports: [<crtor-* ports to connected networks>]
    static_routes: [<routes to pod subnets>]
    copp: <uuid of default COPP>
    external_ids: {
        "k8s.ovn.org/name": "<cnc-name>",
        "k8s.ovn.org/owner-controller": "ovnkube-network-connect-controller",
        "k8s.ovn.org/owner-type": "ClusterNetworkConnect"
    }
}
```

### 2. Patch Ports (Router-to-Router Links)

**Purpose**: Connect network routers to the connect-router using point-to-point (/31 or /127) subnets.

**Naming Convention**:
```go
// Connect router → Network router port
connectPortName := "crtor-" + cncName + "_" + networkName [+ "_" + nodeName]
// Examples:
//   Layer2: "crtor-my-cnc_network1"
//   Layer3: "crtor-my-cnc_network1_node1"

// Network router → Connect router port
networkPortName := "rtocr-" + networkName [+ "_" + nodeName] + "_" + cncName
// Examples:
//   Layer2: "rtocr-network1_my-cnc"
//   Layer3: "rtocr-network1_node1_my-cnc"
```

**Layer3 Port Creation** (per-node):
```go
// Local node: full port pair
if isLocalNode && localActive {
    // Connect router side
    connectPort := &nbdb.LogicalRouterPort{
        Name: "crtor-my-cnc_network1_node1",
        MAC: "0a:58:c0:a8:00:00",  // Derived from first IP
        Networks: ["192.168.0.0/31"],  // P2P subnet
        Peer: &networkPortName,  // "rtocr-network1_node1_my-cnc"
        Options: {"requested-tnl-key": "1025"},  // Calculated tunnel key
        ExternalIDs: {
            "k8s.ovn.org/name": "my-cnc",
            "k8s.ovn.org/network-id": "1",
            "k8s.ovn.org/node-id": "1",
            "k8s.ovn.org/router-name": "connect_router_my-cnc",
        },
    }

    // Network router side
    networkPort := &nbdb.LogicalRouterPort{
        Name: "rtocr-network1_node1_my-cnc",
        MAC: "0a:58:c0:a8:00:01",  // Derived from second IP
        Networks: ["192.168.0.1/31"],  // P2P subnet
        Peer: &connectPortName,  // "crtor-my-cnc_network1_node1"
        ExternalIDs: {
            "k8s.ovn.org/name": "my-cnc",
            "k8s.ovn.org/network-id": "1",
            "k8s.ovn.org/node-id": "1",
            "k8s.ovn.org/router-name": "network1_cluster_router_local",
        },
    }
}

// Remote node: connect-router port only (type: remote in SB)
if !isLocalNode {
    connectPort := &nbdb.LogicalRouterPort{
        Name: "crtor-my-cnc_network1_node2",
        Networks: ["192.168.0.2/31"],  // P2P subnet for remote node
        Peer: nil,  // No peer (remote port)
        Options: {
            "requested-tnl-key": "1026",
            "requested-chassis": "chassis-uuid-node2",  // Makes it type: remote
        },
        ExternalIDs: {
            "k8s.ovn.org/name": "my-cnc",
            "k8s.ovn.org/network-id": "1",
            "k8s.ovn.org/node-id": "2",
            "k8s.ovn.org/router-name": "connect_router_my-cnc",
        },
    }
    // Network router port deleted if exists (cleanup from when node was local)
}
```

**Layer2 Port Creation** (single port pair):
```go
// Layer2: single port pair to transit router (distributed router)
connectPort := &nbdb.LogicalRouterPort{
    Name: "crtor-my-cnc_network2",
    MAC: "0a:58:0a:00:00:00",
    Networks: ["10.0.0.0/127"],  // P2P subnet
    Peer: &networkPortName,  // "rtocr-network2_my-cnc"
    Options: {"requested-tnl-key": "2048"},
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/network-id": "2",
        "k8s.ovn.org/node-id": "0",  // 0 for Layer2
        "k8s.ovn.org/router-name": "connect_router_my-cnc",
    },
}

networkPort := &nbdb.LogicalRouterPort{
    Name: "rtocr-network2_my-cnc",
    MAC: "0a:58:0a:00:00:01",
    Networks: ["10.0.0.1/127"],
    Peer: &connectPortName,
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/network-id": "2",
        "k8s.ovn.org/node-id": "0",
        "k8s.ovn.org/router-name": "network2_cluster_router",
    },
}
```

**Port Cleanup**:
- **Node deleted**: Ports with matching node-id are removed
- **Network removed from CNC**: All ports for that network (across all routers) are removed
- **Node zone change**: Old zone deletes local ports, new zone creates local ports

### 3. Routing Policies (Network Router)

**Purpose**: Steer traffic from source network to connect-router for destinations in other connected networks.

**Policy Characteristics**:
- **Priority**: 9001 (constant `NetworkConnectPolicyPriority`)
- **Action**: `reroute` (change next hop without changing destination)
- **Nexthop**: Connect-router's port IP on the connect subnet
- **Match**: Inbound from local switch AND destination in remote network's pod subnet

**Full Mesh Creation**:
```
For CNC connecting N networks:
  Total policies = N × (N-1)

Example with 3 networks (net1, net2, net3):
  net1 router: 2 policies (to net2, to net3)
  net2 router: 2 policies (to net1, to net3)
  net3 router: 2 policies (to net1, to net2)
  Total: 6 policies
```

**Layer3 Policy Creation** (local node only):
```go
// Traffic from net1 (10.244.0.0/24) to net2 (10.245.0.0/24)
policy := &nbdb.LogicalRouterPolicy{
    Priority: 9001,
    Match: `inport == "rtos-net1_node1" && ip4.dst == 10.245.0.0/24`,
    Action: "reroute",
    Nexthops: ["192.168.0.0"],  // Connect-router port IP
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/source-network-id": "1",
        "k8s.ovn.org/destination-network-id": "2",
        "k8s.ovn.org/ip-family": "v4",
        "k8s.ovn.org/router-name": "net1_cluster_router_local",
    },
}
// Created on net1_cluster_router_local
```

**Layer2 Policy Creation** (single policy):
```go
policy := &nbdb.LogicalRouterPolicy{
    Priority: 9001,
    Match: `inport == "rtos-net2" && ip4.dst == 10.244.0.0/24`,
    Action: "reroute",
    Nexthops: ["10.0.0.0"],  // Connect-router port IP
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/source-network-id": "2",
        "k8s.ovn.org/destination-network-id": "1",
        "k8s.ovn.org/ip-family": "v4",
        "k8s.ovn.org/router-name": "net2_cluster_router",
    },
}
// Created on net2_cluster_router (distributed)
```

**Why O(N²) is acceptable?**
- Typical use case: 5-10 connected networks
- Policies are lightweight (no address sets)
- Full mesh is necessary for complete connectivity
- Transacted per network to keep transaction sizes bounded

**Policy Cleanup**:
- **Network removed**: Delete policies FROM that network AND TO that network on all routers
- **Node zone change**: Old zone deletes policies, new zone creates policies (Layer3 only)

### 4. Static Routes (Connect Router)

**Purpose**: Route traffic from connect-router to destination network's pod subnets.

**Route Characteristics**:
- **Destination**: Pod subnet (per-node for Layer3, aggregate for Layer2)
- **Nexthop**: Network router's port IP on the connect subnet
- **Router**: Connect-router

**Layer3 Route Creation** (per-node):
```go
// Route to node1's subnet on net1
route := &nbdb.LogicalRouterStaticRoute{
    IPPrefix: "10.244.0.0/26",  // Node1's subnet slice
    Nexthop: "192.168.0.1",  // Network router port IP
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/network-id": "1",
        "k8s.ovn.org/node-id": "1",
        "k8s.ovn.org/ip-family": "v4",
    },
}
// Created on connect_router_my-cnc

// Route to node2's subnet on net1
route := &nbdb.LogicalRouterStaticRoute{
    IPPrefix: "10.244.0.64/26",  // Node2's subnet slice
    Nexthop: "192.168.0.3",  // Different nexthop (node2's network port IP)
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/network-id": "1",
        "k8s.ovn.org/node-id": "2",
        "k8s.ovn.org/ip-family": "v4",
    },
}
```

**Layer2 Route Creation** (aggregate):
```go
route := &nbdb.LogicalRouterStaticRoute{
    IPPrefix: "10.245.0.0/24",  // Entire network subnet
    Nexthop: "10.0.0.1",  // Transit router port IP
    ExternalIDs: {
        "k8s.ovn.org/name": "my-cnc",
        "k8s.ovn.org/network-id": "2",
        "k8s.ovn.org/node-id": "0",  // 0 for Layer2
        "k8s.ovn.org/ip-family": "v4",
    },
}
```

**Route Cleanup**:
- **Node deleted**: Routes with matching node-id removed
- **Network removed**: All routes for that network removed
- **Node subnet change**: Existing routes updated with new IPPrefix/Nexthop

**Why routes to ALL nodes across ALL zones?**
- Connect-router is zone-local but needs cluster-wide visibility
- Pod on node1 (zone1) may send to pod on node2 (zone2) via connect-router
- Without route to remote node, traffic would drop
- Static routes enable cross-zone pod communication through connect topology

### 5. Tunnel Key Allocation

**Purpose**: Deterministically calculate tunnel keys for router ports based on subnet allocation.

**Algorithm**:
```
maxNodes = 2^(TotalBits - NetworkPrefix)
  Example: NetworkPrefix=24 → maxNodes = 2^(32-24) = 256

networkIndex = position of network subnet in connect CIDR range
  Example: 192.168.5.0/24 in 192.168.0.0/16 → networkIndex = 5

Layer3 Tunnel Key:
  tunnelKey = networkIndex × maxNodes + nodeID + 1
  Example: networkIndex=5, nodeID=10 → 5×256 + 10 + 1 = 1291

Layer2 Tunnel Key:
  subIndex = position of /31 subnet within /NetworkPrefix block
  tunnelKey = networkIndex × maxNodes + subIndex + 1
  Example: networkIndex=5, subIndex=3 → 5×256 + 3 + 1 = 1284
```

**Why +1?**
- Ensures tunnel keys are always > 0
- OVN reserves tunnel key 0 as invalid/unset

**Deterministic Properties**:
- Same subnet allocation → same tunnel key
- No coordination needed between zones
- No tunnel key conflicts across networks
- Supports up to 32K ports per router (OVN limit: 2^15)

**Example Calculation**:
```go
// Connect CIDR: 192.168.0.0/16, NetworkPrefix: 24
// Network subnet: 192.168.3.0/24, NodeID: 5

totalBits := 32
maxNodes := 1 << (32 - 24) = 256

// Network index from subnet position
networkPrefixSubnet := 192.168.3.0/24
networkIndex := getSubnetIndexInParent(192.168.0.0, 192.168.3.0/24) = 3

// Tunnel key
tunnelKey := 3 × 256 + 5 + 1 = 774
```

### 6. P2P Subnet Allocation

**Purpose**: Allocate /31 (IPv4) or /127 (IPv6) point-to-point subnets for inter-router links.

**Allocation Algorithm**:
```go
func GetP2PAddresses(subnets []*net.IPNet, nodeID int) (*connectPortPairInfo, error) {
    generator := ip.NewIPGenerator(subnet.String())

    // Generate /31 or /127 subnet for this nodeID
    p2pSubnet, _, err := generator.GenerateIPPair(nodeID)

    // First IP: connect router port
    firstIP := p2pSubnet.IP

    // Second IP: network router port
    secondIP := p2pSubnet.IP + 1

    return &connectPortPairInfo{
        connectPortIPs: [firstIP/31],
        networkPortIPs: [secondIP/31],
    }
}
```

**Example Allocations**:
```
Network subnet: 192.168.0.0/24 (Layer3)
NetworkPrefix: 24

Node 0: 192.168.0.0/31  (connect: .0, network: .1)
Node 1: 192.168.0.2/31  (connect: .2, network: .3)
Node 2: 192.168.0.4/31  (connect: .4, network: .5)
...
Node 127: 192.168.0.254/31  (connect: .254, network: .255)
```

**Dual-Stack Handling**:
```go
// CNC has CEL validation: (32 - IPv4NetworkPrefix) == (128 - IPv6NetworkPrefix)
// This ensures maxNodes is consistent across IP families

// IPv4: 192.168.0.0/16, NetworkPrefix: 24
// IPv6: fd00::/112, NetworkPrefix: 120
// Both: (32-24) == (128-120) = 8 bits = 256 maxNodes

portPairInfo := GetP2PAddresses([192.168.0.0/24, fd00::/120], nodeID=5)
// connectPortIPs: [192.168.0.10/31, fd00::a/127]
// networkPortIPs: [192.168.0.11/31, fd00::b/127]
```

### 7. Interconnect Mode Handling

**Local vs Remote Ports**:
```go
func ensureConnectPortsOps(cnc, netInfo, nodes, localActive) {
    for _, node := range nodes {
        isLocalNode := util.GetNodeZone(node) == c.zone

        if isLocalNode {
            if !localActive {
                // Network not active on local node, delete ports
                DeleteLogicalRouterPort(connectPortName)
                DeleteLogicalRouterPort(networkPortName)
                continue
            }
            // Create full port pair with peer relationship
            CreateRouterPort(connectRouter, connectPortName, peer=networkPortName, tunnelKey)
            CreateRouterPort(networkRouter, networkPortName, peer=connectPortName)
        } else {
            // Remote node: create connect-router port only
            chassisID := util.ParseNodeChassisIDAnnotation(node)
            CreateRouterPort(connectRouter, connectPortName,
                options={"requested-chassis": chassisID}, tunnelKey)
            // Delete network-router port if exists (cleanup)
            DeleteLogicalRouterPort(networkPortName)
        }
    }
}
```

**Remote Port Characteristics**:
- **No peer**: `peer` field is nil
- **requested-chassis**: Set to remote node's chassis UUID
- **OVN SB type**: `remote` (enables cross-zone tunneling)
- **Only on connect-router**: Network router port doesn't exist in this zone

**Why remote ports on connect-router?**
- Connect-router needs ports to ALL nodes for static routes
- Static routes reference port IPs as nexthops
- Without remote ports, routes to remote nodes would have no nexthop
- OVN automatically tunnels traffic from remote ports to the correct chassis

**Routing Policies and Local-Active**:
```go
if localActive {
    ensureRoutingPoliciesOps(...)  // Create policies on network router
} else {
    // Network not active locally, no policies created
    // Another zone where the network is active will create policies
}
```

**Static Routes and Topology**:
```go
// Layer2: only create routes if network is local-active
if netInfo.TopologyType() == Layer2Topology && !localActive {
    // Skip route creation, transit router not in this zone
    return ops, nil
}

// Layer3: always create routes (need routes to all nodes across zones)
if netInfo.TopologyType() == Layer3Topology {
    ensureStaticRoutesOps(...)  // Create routes for all nodes
}
```

**Zone Transition Example**:
```
Initial State (node1 in zone1):
  Zone1 Controller:
    - Creates full port pair (connect ↔ net1 routers)
    - Creates routing policies on net1 router
    - Creates static routes for node1 subnet

  Zone2 Controller:
    - Creates remote port on connect-router
    - No network router port
    - No routing policies
    - Creates static route for node1 subnet

Node1 Moves to Zone2:
  Zone1 Controller (via node annotation change):
    - Deletes full port pair
    - Deletes routing policies
    - Static route remains (still routes to node1, now remote)

  Zone2 Controller (via node annotation change):
    - Deletes remote port
    - Creates full port pair
    - Creates routing policies
    - Updates static route (now local nexthop)
```

---

## Configuration

### ClusterNetworkConnect Spec

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: my-network-connect
  annotations:
    # Set by cluster manager during reconciliation
    k8s.ovn.org/network-connect-subnet: '{"layer3_1":{"ipv4":"192.168.0.0/24"},"layer3_2":{"ipv4":"192.168.1.0/24"}}'
    k8s.ovn.org/connect-router-tunnel-key: "12345"
spec:
  networkSelectors:
    - networkSelectionType: ClusterUserDefinedNetworks
      clusterUserDefinedNetworkSelector:
        networkSelector:
          matchLabels:
            env: production
    - networkSelectionType: PrimaryUserDefinedNetworks
      primaryUserDefinedNetworkSelector:
        namespaceSelector:
          matchLabels:
            tenant: finance

  connectSubnets:
    - cidr: "192.168.0.0/16"
      networkPrefix: 24
    - cidr: "fd00::/112"
      networkPrefix: 120

  connectivity:
    - PodNetwork
    - ClusterIPServiceNetwork
```

**Field Descriptions**:
- **networkSelectors**: Which UDNs/CUDNs to connect (cluster manager resolves to network IDs)
- **connectSubnets**: CIDR range for inter-router links, must not overlap with pod/service/node subnets
- **networkPrefix**: Subnet size per network (must contain 2× IPs per node for Layer3)
- **connectivity**: Types of connectivity to enable (PodNetwork creates routes, ClusterIPServiceNetwork adds load balancer config)

### Connect Subnet Sizing

**Formula**:
```
Total IPs needed = 2 × (NumLayer3Networks × MaxNodes + NumLayer2Networks)

Recommended networkPrefix values:
  10 nodes:    /26 (64 IPs → 32 /31 pairs)
  100 nodes:   /23 (512 IPs → 256 /31 pairs)
  1000 nodes:  /20 (4096 IPs → 2048 /31 pairs)
  5000 nodes:  /17 (32768 IPs → 16384 /31 pairs)
```

**Example Calculation**:
```
Scenario: Connect 5 Layer3 networks + 2 Layer2 networks, 100 nodes

Layer3 needs: 5 networks × 100 nodes × 2 IPs = 1000 IPs
Layer2 needs: 2 networks × 2 IPs = 4 IPs
Total: 1004 IPs → Use /22 (1024 IPs)

connectSubnets:
  - cidr: "192.168.0.0/22"    # 1024 IPs
    networkPrefix: 30         # 4 IPs per /30 block → 256 blocks
```

**Dual-Stack Requirement**:
```
CEL Validation: (32 - IPv4NetworkPrefix) == (128 - IPv6NetworkPrefix)

Example:
  IPv4: cidr: "192.168.0.0/16", networkPrefix: 24  (32-24 = 8 bits)
  IPv6: cidr: "fd00::/112", networkPrefix: 120     (128-120 = 8 bits)
  Both: 2^8 = 256 maxNodes ✓

Invalid:
  IPv4: networkPrefix: 24  (8 bits)
  IPv6: networkPrefix: 112 (16 bits)
  CEL Error: "networkPrefix must have matching host bits"
```

### Annotations (Cluster Manager → Zone Controller)

**network-connect-subnet**:
```json
{
  "layer3_1": {
    "ipv4": "192.168.0.0/24",
    "ipv6": "fd00::/120"
  },
  "layer2_2": {
    "ipv4": "192.168.1.0/31",
    "ipv6": "fd00::100/127"
  }
}
```

**connect-router-tunnel-key**:
```
"12345"
```

**Owner Key Format**:
```
"layer3_<network-id>" or "layer2_<network-id>"
```

---

## Testing

### Unit Tests

**File**: `go-controller/pkg/ovn/controller/networkconnect/controller_components_test.go`

**Test Coverage**:
- `cncNeedsUpdate`: Update filter logic (annotations, connectivity, selectors)
- `nodeNeedsUpdate`: Node update filter logic (zone, subnet, node ID changes)
- Tunnel key calculation (Layer3, Layer2, edge cases)
- P2P subnet allocation (IPv4, IPv6, dual-stack)
- Network index calculation (various CIDR/prefix combinations)

**File**: `go-controller/pkg/ovn/controller/networkconnect/static_subnet_and_tunnel_key_generator_test.go`

**Test Coverage**:
- `GetNetworkIndexAndMaxNodes`: Subnet position calculation
- `GetTunnelKey`: Layer3 and Layer2 tunnel key generation
- `GetP2PAddresses`: /31 and /127 subnet allocation
- Edge cases: Max nodes, large network indices, dual-stack

### Integration Tests

**Test Scenarios** (with OVSDB harness):

1. **Single CNC, Single Network**:
   - Create CNC with 1 Layer3 network
   - Verify: 1 connect-router, 2 ports per node, 0 policies (need 2+ networks)

2. **Single CNC, Multiple Networks**:
   - Create CNC with 2 Layer3 networks
   - Verify: Full mesh (2 policies per router), static routes to all nodes

3. **Layer2 Network Connection**:
   - Create CNC with 1 Layer2 network
   - Verify: Single port pair to transit router, aggregate route

4. **Node Addition**:
   - Add node after CNC creation
   - Verify: New ports and routes created for new node

5. **Network Removal**:
   - Remove network from CNC selector
   - Verify: Ports, policies, and routes cleaned up

6. **Zone Transition**:
   - Change node zone annotation
   - Verify: Ports transition from local to remote, policies removed in old zone

### E2E Tests

**File**: `test/e2e/cluster_network_connect.go`

**Test Scenarios**:

1. **Pod-to-Pod Connectivity**:
   - Create 2 UDNs with pods
   - Create CNC connecting them
   - Verify: Pods can ping each other across networks

2. **Service Connectivity** (ClusterIPServiceNetwork):
   - Create service in network1
   - Create CNC with ClusterIPServiceNetwork connectivity
   - Verify: Pods in network2 can access service in network1

3. **Multi-Network Mesh**:
   - Create 3 UDNs with pods
   - Create CNC connecting all 3
   - Verify: Full mesh connectivity (each pod can reach all others)

4. **Network Isolation**:
   - Create 2 CNCs (net1↔net2, net3↔net4)
   - Verify: net1 cannot reach net3 (different CNCs)

5. **Dynamic Network Updates**:
   - Start with CNC connecting net1↔net2
   - Add net3 to CNC selector
   - Verify: net3 can now reach net1 and net2

**Running Tests**:
```bash
# Unit tests
make test GINKGO_FOCUS="Network Connect Controller"

# Integration tests
make test GINKGO_FOCUS="NetworkConnect"

# E2E tests
make test-e2e GINKGO_FOCUS="ClusterNetworkConnect"

# Specific scenario
make test-e2e GINKGO_FOCUS="should enable pod-to-pod communication across networks"
```

---

## Metrics & Observability

### Prometheus Metrics

**Endpoint**: `http://ovnkube-node:9108/metrics`

**Controller-Specific Metrics**:
```
# CNC reconciliation latency
ovnkube_controller_networkconnect_reconcile_duration_seconds{cnc="my-cnc"} 0.234

# CNC reconciliation errors
ovnkube_controller_networkconnect_reconcile_errors_total{cnc="my-cnc"} 3

# Node reconciliation latency
ovnkube_controller_networkconnect_node_reconcile_duration_seconds{node="node1"} 0.045

# NAD reconciliation latency
ovnkube_controller_networkconnect_nad_reconcile_duration_seconds{nad="ns1/nad1"} 0.012

# Queue depth
ovnkube_controller_networkconnect_queue_depth{controller="cnc"} 2
ovnkube_controller_networkconnect_queue_depth{controller="node"} 0
ovnkube_controller_networkconnect_queue_depth{controller="nad"} 1

# NBDB transaction latency
ovnkube_libovsdb_transaction_duration_seconds{operation="create_router"} 0.056
ovnkube_libovsdb_transaction_duration_seconds{operation="create_ports"} 0.123
ovnkube_libovsdb_transaction_duration_seconds{operation="create_policies"} 0.089
```

**General Metrics**:
```
# Controller running status
ovnkube_controller_ready{controller="networkconnect"} 1

# Workqueue metrics
workqueue_depth{name="networkconnect_cnc"} 2
workqueue_adds_total{name="networkconnect_cnc"} 145
workqueue_retries_total{name="networkconnect_cnc"} 8
```

### Logging

**Log Levels**:
- **V(4)**: Major operations (CNC creation, network connections, cleanup)
- **V(5)**: Detailed operations (port creation, policy creation, route creation)

**Key Log Messages**:
```go
// CNC lifecycle
klog.V(4).Infof("Reconciling CNC %s", cncName)
klog.V(4).Infof("CNC %s does not have tunnel key annotation yet, waiting for cluster manager", cncName)
klog.V(4).Infof("Ensured connect router %s with tunnel ID %d", routerName, tunnelID)
klog.V(4).Infof("Cleaning up CNC %s", cncName)
klog.V(4).Infof("Cleaned up CNC %s", cncName)

// Network operations
klog.V(5).Infof("CNC %s: ensuring ports, policies and routes for network %s (new=%v)", cncName, networkName, isNewNetwork)
klog.Infof("CNC %s: executed %d create operations for network %s", cncName, len(ops), networkName)
klog.V(5).Infof("CNC %s: cleaning up network owner=%s", cncName, owner)
klog.Infof("CNC %s: executed %d delete operations for network %s", cncName, len(ops), owner)

// Port operations
klog.V(5).Infof("Created/updated router port ops %s on %s with peer %s and tunnel key %d", portName, routerName, peerPortName, tunnelKey)

// Policy operations
klog.V(5).Infof("Created/updated routing policy ops on %s: %s -> %s", routerName, match, nexthop)

// Route operations
klog.V(5).Infof("Created/updated static route ops on %s: %s via %s", routerName, dstSubnet, nexthop)

// Node operations
klog.V(5).Infof("Reconciling node %s for network connect", nodeName)
klog.Infof("No local node found for zone %s, skipping routing policy creation for Layer3 network %s", zone, networkName)

// Errors
klog.Warningf("Failed parsing CNC %s subnet annotation: %v", cncName, err)
klog.V(4).Infof("Network router %s does not exist yet, will retry: %v", routerName, err)
klog.V(4).Infof("Node %s does not have node ID, skipping: %v", nodeName, err)
```

**Structured Logging Example**:
```bash
# Follow CNC reconciliation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "CNC my-cnc"

# Check port creation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "router port ops"

# Monitor policy creation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "routing policy"

# Track cleanup
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "cleaning up"
```

### Events

**Kubernetes Events** (on ClusterNetworkConnect):
```yaml
# Success events
Type: Normal
Reason: ConnectRouterCreated
Message: "Created connect router connect_router_my-cnc with tunnel ID 12345"

Type: Normal
Reason: NetworkConnected
Message: "Connected network layer3_1 to CNC my-cnc"

Type: Normal
Reason: PoliciesCreated
Message: "Created 6 routing policies for full mesh connectivity"

# Warning events
Type: Warning
Reason: TunnelKeyMissing
Message: "Waiting for cluster manager to allocate tunnel key"

Type: Warning
Reason: NetworkRouterNotFound
Message: "Network router net1_cluster_router_local does not exist yet, will retry"

Type: Warning
Reason: NodeIDMissing
Message: "Node node1 does not have node ID annotation, skipping"

# Error events
Type: Warning
Reason: PortCreationFailed
Message: "Failed to create router port crtor-my-cnc_net1_node1: transaction error"

Type: Warning
Reason: CleanupFailed
Message: "Failed to cleanup network connections for CNC my-cnc: deletion error"
```

### OVN Database Inspection

**Check Connect Router**:
```bash
# List connect routers
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-list | grep connect_router

# Show connect router details
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-list connect_router_my-cnc

# Check tunnel key
ovn-nbctl --db=tcp:127.0.0.1:6641 get Logical_Router connect_router_my-cnc options:requested-tnl-key
```

**Check Ports**:
```bash
# List connect router ports
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-list connect_router_my-cnc

# Show port details
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-get-external-ids crtor-my-cnc_net1_node1

# Check peer relationship
ovn-nbctl --db=tcp:127.0.0.1:6641 get Logical_Router_Port crtor-my-cnc_net1_node1 peer
```

**Check Policies**:
```bash
# List policies on network router
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-policy-list net1_cluster_router_local

# Show policy details (priority 9001 = NetworkConnect policies)
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Policy priority=9001 external_ids:name=my-cnc
```

**Check Static Routes**:
```bash
# List routes on connect router
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-route-list connect_router_my-cnc

# Show route details
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route external_ids:name=my-cnc external_ids:network-id=1
```

---

## Troubleshooting

### Scenario 1: CNC Created but No Connect Router

**Symptoms**:
- ClusterNetworkConnect CR exists
- No `connect_router_*` in OVN NBDB
- Controller logs: "waiting for cluster manager to allocate tunnel key"

**Diagnosis**:
```bash
# Check CNC annotations
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.metadata.annotations}' | jq

# Expected annotations:
# {
#   "k8s.ovn.org/network-connect-subnet": "{...}",
#   "k8s.ovn.org/connect-router-tunnel-key": "12345"
# }

# Check cluster manager logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxxxx -c ovnkube-cluster-manager | grep "my-cnc"
```

**Root Cause**:
- Cluster manager has not allocated tunnel ID yet
- Tunnel ID annotation missing or invalid

**Resolution**:
```bash
# Check cluster manager controller status
kubectl get pods -n ovn-kubernetes -l app=ovnkube-control-plane

# Check if cluster manager is leader
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxxxx -c ovnkube-cluster-manager | grep "leader election"

# Force reconciliation by updating CNC
kubectl annotate clusternetworkconnect my-cnc force-reconcile="$(date +%s)" --overwrite
```

**Prevention**:
- Ensure cluster manager is running and has elected a leader
- Check for cluster manager errors in logs
- Verify CNC spec is valid (CEL validation passed)

### Scenario 2: Ports Not Created for Some Networks

**Symptoms**:
- Connect router exists
- Some networks have ports, others don't
- Controller logs: "network router does not exist yet"

**Diagnosis**:
```bash
# List all ports on connect router
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-list connect_router_my-cnc

# Check which networks are connected
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/network-connect-subnet}' | jq

# Check if network routers exist
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-list | grep cluster_router

# Check controller logs for network
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "net1"
```

**Root Cause**:
- Network router not yet created by network controller
- Network not active on this node (Layer2)
- NAD not found for selected network

**Resolution**:
```bash
# Check if network exists in network manager
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "GetNetworkByID"

# For UDN, check UserDefinedNetwork CR
kubectl get userdefinednetwork -A

# For NAD-based networks, check NAD
kubectl get network-attachment-definitions -A

# Wait for network controller to create router
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Created network router"

# Force CNC reconciliation after network is ready
kubectl annotate clusternetworkconnect my-cnc force-reconcile="$(date +%s)" --overwrite
```

**Prevention**:
- Ensure networks exist before creating CNC
- Check network controller logs for errors
- Verify NAD/UDN CRs are valid

### Scenario 3: Routing Policies Not Created

**Symptoms**:
- Ports exist
- No routing policies on network routers
- Pods cannot communicate across networks

**Diagnosis**:
```bash
# Check policies on network router
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-policy-list net1_cluster_router_local | grep 9001

# Check if network is local-active
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "local-active"

# Check for policy creation errors
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "routing policy"
```

**Root Cause**:
- Network not local-active (Layer3 network not scheduled on this node)
- CNC has only 1 network selected (need 2+ for policies)
- Policy creation transaction failed

**Resolution**:
```bash
# For Layer3, check if network has pods on this node
kubectl get pods -A -o wide | grep <node-name>

# Check network manager state
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "NodeHasNetwork"

# If network should be active, check network controller
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "network1"

# For full mesh, ensure CNC selects 2+ networks
kubectl get clusternetworkconnect my-cnc -o yaml | grep networkSelectors -A 20

# Force reconciliation
kubectl annotate clusternetworkconnect my-cnc force-reconcile="$(date +%s)" --overwrite
```

**Prevention**:
- Ensure CNC selects at least 2 networks
- Verify networks are active on nodes (have pods scheduled)
- Check NBDB transaction limits (increase if hitting timeouts)

### Scenario 4: Static Routes Missing for Remote Nodes

**Symptoms**:
- Pods on local node can communicate across networks
- Pods on remote nodes cannot be reached
- Connect router has routes for local node only

**Diagnosis**:
```bash
# List all routes on connect router
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-route-list connect_router_my-cnc

# Check which node subnets have routes
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route external_ids:name=my-cnc

# Check controller logs for node reconciliation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Reconciling node"

# Check if nodes have required annotations
kubectl get nodes -o custom-columns=NAME:.metadata.name,ZONE:.metadata.annotations.k8s\.ovn\.org/zone-name,SUBNET:.metadata.annotations.k8s\.ovn\.org/node-subnets
```

**Root Cause**:
- Node missing subnet annotation
- Node reconciliation not triggered
- Remote node not visible to this zone's node lister

**Resolution**:
```bash
# Check if node has subnet annotation
kubectl get node <remote-node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}' | jq

# If missing, check default network controller on that node
kubectl logs -n ovn-kubernetes ovnkube-node-<remote-node> -c ovnkube-controller | grep "node subnet"

# Force node reconciliation in this zone
kubectl annotate node <remote-node> force-reconcile="$(date +%s)" --overwrite

# Force CNC reconciliation
kubectl annotate clusternetworkconnect my-cnc force-reconcile="$(date +%s)" --overwrite
```

**Prevention**:
- Ensure default network controller is running on all nodes
- Verify node subnet annotations are set
- Check node informer is receiving updates

### Scenario 5: Zone Transition Leaves Stale Ports

**Symptoms**:
- Node moved from zone1 to zone2
- Both local and remote ports exist on connect router
- Duplicate port errors in logs

**Diagnosis**:
```bash
# List all ports for this network on connect router
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-list connect_router_my-cnc | grep "net1_node1"

# Check port ExternalIDs
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-get-external-ids crtor-my-cnc_net1_node1

# Check node zone annotation
kubectl get node node1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/zone-name}'

# Check controller logs in both zones
kubectl logs -n ovn-kubernetes ovnkube-node-<zone1> -c ovnkube-controller | grep "node1"
kubectl logs -n ovn-kubernetes ovnkube-node-<zone2> -c ovnkube-controller | grep "node1"
```

**Root Cause**:
- Old zone didn't cleanup ports when node left
- New zone created ports before old zone cleaned up
- Concurrent reconciliation in both zones

**Resolution**:
```bash
# Manually delete stale port (temporary fix)
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-del crtor-my-cnc_net1_node1

# Force CNC reconciliation in both zones
kubectl annotate clusternetworkconnect my-cnc force-reconcile="$(date +%s)" --overwrite

# Wait for both zones to converge
sleep 10

# Verify port state
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-list connect_router_my-cnc | grep "net1_node1"
```

**Prevention**:
- Don't change node zone annotations manually (let cluster manager do it)
- Ensure controller watches are receiving node updates
- Increase reconciliation delay to allow cleanup before recreation

---

## Performance

### Resource Requirements

**CPU**:
- **Baseline**: 10-20m (idle with 5 CNCs)
- **Reconciliation**: 50-100m per CNC
- **Node Change**: 20-50m (requeues all CNCs)

**Memory**:
- **Baseline**: 50-100 MB
- **Per CNC**: +10 MB (cache, state tracking)
- **Per Connected Network**: +5 MB (policy/route data)

**NBDB Transaction Load**:
- **CNC Create**: 1 transaction (router) + N transactions (networks)
- **Network Add**: 1 transaction (ports, policies, routes per network)
- **Node Add**: 1 transaction per CNC (new ports and routes)
- **CNC Delete**: 1 transaction (cleanup all)

### Latency

**Reconciliation Latency** (single CNC):
```
CNC with 2 networks, 10 nodes:
  - Router creation: 50-100ms
  - Port creation (20 ports): 200-400ms
  - Policy creation (2 policies): 50-100ms
  - Route creation (20 routes): 150-300ms
  Total: 450-900ms
```

**Full Mesh Latency** (CNC with N networks, M nodes):
```
Ports: N × M × 2 ports (Layer3) or N × 2 ports (Layer2)
Policies: N × (N-1) policies per zone
Routes: N × M routes (Layer3) or N routes (Layer2)

Example: 5 networks, 100 nodes
  Ports: 5 × 100 × 2 = 1000 ports
  Policies: 5 × 4 = 20 policies per zone
  Routes: 5 × 100 = 500 routes
  Estimated latency: 10-20 seconds
```

**Node Change Latency**:
```
Requeue all CNCs: O(numCNCs)
Each CNC reconciles: O(numNetworks × numNodes)

Example: 10 CNCs, 5 networks each, 100 nodes
  Total reconciliations: 10 CNCs
  Total port updates: 10 × 5 × 2 = 100 port checks
  Total route updates: 10 × 5 × 1 = 50 route updates
  Estimated latency: 5-10 seconds
```

### Throughput

**Reconciliation Throughput**:
- **CNCs per second**: 1-2 (single-threaded)
- **Networks per second**: 5-10 (transacted per network)
- **Nodes per second**: 10-20 (requeues all CNCs)

**Steady-State Load**:
```
10 CNCs × 5 networks = 50 network connections
Reconciliation every 10 minutes (config changes)
Load: 5 reconciliations/minute = 0.08 RPS
```

**Burst Load** (node rolling update):
```
100 nodes × 1 node update/second = 100 node events/second
Each node event requeues all CNCs: 10 CNCs
Queue depth: 1000 items
Processing time: 1000 items / 1 item/second = 16 minutes
```

### Scalability

**Limits**:
- **Max CNCs per cluster**: 100 (reasonable, not hard limit)
- **Max networks per CNC**: 10-20 (full mesh complexity O(N²))
- **Max nodes per cluster**: 5000 (OVN routing table size)
- **Max tunnel keys per router**: 32K (OVN limit 2^15)

**Scaling Factors**:

| Factor | Impact | Mitigation |
|--------|--------|------------|
| Number of CNCs | Linear (each CNC independent) | Per-CNC caching |
| Networks per CNC | Quadratic (full mesh policies) | Limit to 10-20 networks |
| Nodes per CNC | Linear (ports and routes scale) | Transaction batching |
| Node update frequency | High (requeues all CNCs) | Rate limiting, node annotation stability |

**Performance Tuning**:
```yaml
# Increase threadiness (experimental, may cause conflicts)
--network-connect-threads=2

# Adjust rate limiter
--network-connect-rate-limit-qps=10
--network-connect-rate-limit-burst=20

# Increase transaction timeout
--nbdb-transaction-timeout=30s

# Increase reconciliation delay (reduce churn)
--network-connect-reconcile-delay=5s
```

---

## Interconnect Mode Specifics

### Database Scope

**NBDB**: **Per-Zone** (local standalone database)

```
Zone 1:
  ├─ connect_router_my-cnc (with requested-tnl-key)
  ├─ Ports: crtor-* (all nodes, local and remote)
  ├─ Ports: rtocr-* (local node only)
  ├─ Policies: On net1 router (local-active only)
  └─ Routes: To all nodes across all zones

Zone 2:
  ├─ connect_router_my-cnc (same tunnel key)
  ├─ Ports: crtor-* (all nodes, local and remote)
  ├─ Ports: rtocr-* (different local node)
  ├─ Policies: On net1 router (different local node)
  └─ Routes: To all nodes across all zones
```

**Key Differences from Central Mode**:
- Each zone has its own NBDB with its own copy of connect-router
- Tunnel keys must be identical across zones (ensures traffic routing works)
- Ports are created in multiple zones but with different `requested-chassis` options
- Policies are per-zone (only for local-active networks)
- Routes are cluster-wide (all zones have routes to all nodes)

### NBDB Operations

**Connect Router Creation** (per-zone):
```go
router := &nbdb.LogicalRouter{
    Name: "connect_router_my-cnc",
    Options: {"requested-tnl-key": "12345"},  // Same across zones
}
CreateOrUpdateLogicalRouter(c.nbClient, router)
// Creates in local NBDB only
```

**Local Port Pair Creation** (local node only):
```go
if isLocalNode && localActive {
    // Connect router side (local NBDB)
    connectPort := &nbdb.LogicalRouterPort{
        Name: "crtor-my-cnc_net1_node1",
        Networks: ["192.168.0.0/31"],
        Peer: &networkPortName,
        Options: {"requested-tnl-key": "1025"},
    }

    // Network router side (local NBDB)
    networkPort := &nbdb.LogicalRouterPort{
        Name: "rtocr-net1_node1_my-cnc",
        Networks: ["192.168.0.1/31"],
        Peer: &connectPortName,
    }

    CreateOrUpdateLogicalRouterPort(c.nbClient, ..., connectPort)
    CreateOrUpdateLogicalRouterPort(c.nbClient, ..., networkPort)
}
```

**Remote Port Creation** (remote nodes):
```go
if !isLocalNode {
    // Only create connect router side port
    connectPort := &nbdb.LogicalRouterPort{
        Name: "crtor-my-cnc_net1_node2",
        Networks: ["192.168.0.2/31"],
        Options: {
            "requested-tnl-key": "1026",
            "requested-chassis": "chassis-uuid-node2",  // Remote chassis
        },
    }
    CreateOrUpdateLogicalRouterPort(c.nbClient, ..., connectPort)
    // No network router port created (not in this zone)
}
```

**OVN Southbound Mapping**:
```
NBDB (Zone1):
  Logical_Router_Port: crtor-my-cnc_net1_node2
    options: requested-chassis = "chassis-uuid-node2"

SBDB (Zone1):
  Port_Binding: crtor-my-cnc_net1_node2
    type: remote
    chassis: <empty, not bound locally>
    tunnel_key: 1026

SBDB (Zone2):
  Port_Binding: crtor-my-cnc_net1_node2
    type: patch
    chassis: chassis-uuid-node2
    tunnel_key: 1026
```

**Why remote ports work**:
- OVN creates tunnel between chassis when remote port is referenced
- Static routes point to remote port IPs as nexthops
- Traffic automatically tunneled to the chassis hosting the remote port
- No need for distributed logical router ports (DGP)

### Cross-Zone Coordination

**Tunnel Key Consistency**:
```
Cluster Manager (Tier 1):
  - Allocates tunnel ID once per CNC
  - Stores in CNC annotation: "connect-router-tunnel-key": "12345"
  - All zones read same annotation

Zone Controllers (Tier 2):
  - Each zone creates connect-router with same tunnel key
  - OVN ensures tunnel keys match across zones in SBDB
  - Traffic routing works because tunnel keys are identical
```

**Subnet Allocation Consistency**:
```
Cluster Manager (Tier 1):
  - Allocates connect subnets per network
  - Annotation: {"layer3_1": {"ipv4": "192.168.0.0/24"}}
  - All zones read same subnet allocations

Zone Controllers (Tier 2):
  - Calculate tunnel keys deterministically from subnet position
  - Same subnet → same tunnel key in all zones
  - P2P subnet allocation is deterministic by nodeID
```

**No Zone-to-Zone Communication**:
- Zone controllers don't communicate directly
- All coordination via CNC annotations (written by cluster manager)
- Each zone independently creates same logical topology
- OVN ensures consistency in southbound (tunneling layer)

### Zone Locality

**Local-Active Networks**:
```go
localActive := localNode != nil &&
               networkManager.NodeHasNetwork(localNode.Name, netInfo.GetNetworkName())

if localActive {
    // Create full port pair (connect ↔ network routers)
    ensureConnectPortsOps(..., localActive=true)

    // Create routing policies on network router
    ensureRoutingPoliciesOps(...)
} else {
    // Network not active locally
    // Delete local ports if they exist
    DeleteLogicalRouterPort(connectPortName)
    DeleteLogicalRouterPort(networkPortName)

    // No routing policies created (another zone handles this)
}
```

**Why local-active matters?**
- **Layer3**: Network router is per-node, only exists if network is active on node
- **Layer2**: Transit router is distributed, but may not have local switch
- **Policies**: Only created where network router exists
- **Ports**: Full pair only created where both routers exist

**Layer2 Special Case**:
```go
// Layer2: transit router is distributed, exists in all zones
// But we still need to check if network has local pods

if netInfo.TopologyType() == Layer2Topology && !localActive {
    // No local pods on this network, don't create ports
    // Another zone with local pods will create the port pair
    return ops, nil
}
```

---

## Code-Level Details

### Data Structures

**Controller**:
```go
type Controller struct {
    zone           string                        // Zone name (e.g., "local")
    nbClient       libovsdbclient.Client         // NBDB client
    wf             *factory.WatchFactory         // Watch factory
    cncLister      networkconnectlisters.ClusterNetworkConnectLister
    nodeLister     corev1listers.NodeLister
    nadLister      nadlisters.NetworkAttachmentDefinitionLister
    networkManager networkmanager.Interface      // Network info provider

    cncController  controllerutil.Controller     // CNC reconciler
    nodeController controllerutil.Controller     // Node reconciler
    nadReconciler  networkmanager.NADReconciler  // NAD reconciler

    sync.RWMutex                                 // Global lock
    cncCache       map[string]*networkConnectState  // CNC state cache
}
```

**networkConnectState**:
```go
type networkConnectState struct {
    name              string           // CNC name
    tunnelID          int              // Connect router tunnel key
    connectedNetworks sets.Set[string] // Owner keys (e.g., "layer3_1")
}
```

**connectPortPairInfo**:
```go
type connectPortPairInfo struct {
    connectPortIPs []*net.IPNet  // First IP of P2P subnet (connect router)
    networkPortIPs []*net.IPNet  // Second IP of P2P subnet (network router)
}
```

### Key Methods

**ensureConnectRouter**:
```go
func (c *Controller) ensureConnectRouter(
    cnc *networkconnectv1.ClusterNetworkConnect,
    tunnelID int,
) error
```
- **Purpose**: Create or update connect router with tunnel key
- **Called**: Once per CNC on first reconciliation
- **OVN**: Creates `Logical_Router` with `requested-tnl-key` option
- **Idempotent**: Yes (CreateOrUpdateLogicalRouter)

**syncNetworkConnections**:
```go
func (c *Controller) syncNetworkConnections(
    cnc *networkconnectv1.ClusterNetworkConnect,
    allocatedSubnets map[string][]*net.IPNet,
) error
```
- **Purpose**: Ensure ports, policies, and routes for all connected networks
- **Called**: Every CNC reconciliation
- **Algorithm**: Calculate desired vs connected networks, create/update/delete
- **Transactions**: One per network + one for node cleanup + one per deleted network

**ensureConnectPortsOps**:
```go
func (c *Controller) ensureConnectPortsOps(
    ops []ovsdb.Operation,
    cnc *networkconnectv1.ClusterNetworkConnect,
    netInfo util.NetInfo,
    subnets []*net.IPNet,
    nodes []*corev1.Node,
    localActive bool,
) ([]ovsdb.Operation, error)
```
- **Purpose**: Build OVS operations to create ports
- **Layer3**: Creates 2 ports per node (local: full pair, remote: connect-router only)
- **Layer2**: Creates 2 ports total (single pair to transit router)
- **Returns**: Accumulated ops (caller transacts)

**ensureRoutingPoliciesOps**:
```go
func (c *Controller) ensureRoutingPoliciesOps(
    ops []ovsdb.Operation,
    cncName string,
    srcNetwork util.NetInfo,
    allocatedSubnets map[string][]*net.IPNet,
    localNode *corev1.Node,
) ([]ovsdb.Operation, error)
```
- **Purpose**: Build OVS operations to create routing policies
- **Full Mesh**: For each destination network, create policy on source network router
- **Match**: `inport == "<rtos-port>" && ip4.dst == <dst-subnet>`
- **Nexthop**: Connect-router port IP
- **Returns**: Accumulated ops

**ensureStaticRoutesOps**:
```go
func (c *Controller) ensureStaticRoutesOps(
    ops []ovsdb.Operation,
    cnc *networkconnectv1.ClusterNetworkConnect,
    netInfo util.NetInfo,
    subnets []*net.IPNet,
    nodes []*corev1.Node,
) ([]ovsdb.Operation, error)
```
- **Purpose**: Build OVS operations to create static routes
- **Layer3**: One route per node subnet
- **Layer2**: One route for entire network subnet
- **Destination**: Pod subnet (from node annotation or network config)
- **Nexthop**: Network router port IP
- **Returns**: Accumulated ops

**GetTunnelKey**:
```go
func GetTunnelKey(
    connectSubnets []networkconnectv1.ConnectSubnet,
    allocatedSubnets []*net.IPNet,
    topologyType string,
    nodeID int,
) (int, error)
```
- **Purpose**: Calculate tunnel key for router port
- **Layer3**: `networkIndex × maxNodes + nodeID + 1`
- **Layer2**: `networkIndex × maxNodes + subIndex + 1`
- **Deterministic**: Same inputs → same tunnel key across zones

**GetP2PAddresses**:
```go
func GetP2PAddresses(
    subnets []*net.IPNet,
    nodeID int,
) (*connectPortPairInfo, error)
```
- **Purpose**: Calculate /31 or /127 P2P subnet for router link
- **Algorithm**: Use IP generator to get nodeID-th /31 subnet
- **Returns**: First IP (connect router), Second IP (network router)

### Update Filters

**cncNeedsUpdate**:
```go
func cncNeedsUpdate(oldObj, newObj *networkconnectv1.ClusterNetworkConnect) bool {
    // Always process create/delete
    if oldObj == nil || newObj == nil {
        return true
    }

    // Process if annotations changed (cluster manager updates)
    if util.NetworkConnectSubnetAnnotationChanged(oldObj, newObj) ||
       util.NetworkConnectTunnelKeyAnnotationsChanged(oldObj, newObj) {
        return true
    }

    // Process if connectivity changed
    if !reflect.DeepEqual(oldObj.Spec.Connectivity, newObj.Spec.Connectivity) {
        return true
    }

    return false
}
```

**nodeNeedsUpdate**:
```go
func nodeNeedsUpdate(oldObj, newObj *corev1.Node) bool {
    // Always process create/delete
    if oldObj == nil || newObj == nil {
        return true
    }

    // Process if zone annotation changed (affects port types)
    if util.NodeZoneAnnotationChanged(oldObj, newObj) {
        return true
    }

    // Process if subnet annotation changed (affects routes)
    if util.NodeSubnetAnnotationChanged(oldObj, newObj) {
        return true
    }

    // Process if node ID added (node initialization)
    return util.NodeIDAnnotationChanged(oldObj, newObj) &&
           oldObj.Annotations[util.OvnNodeID] == ""
}
```

---

## API Reference

### ClusterNetworkConnect CRD

**Group**: `k8s.ovn.org`
**Version**: `v1`
**Kind**: `ClusterNetworkConnect`
**Scope**: Cluster

**Spec**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: my-network-connect
spec:
  # Network selectors (which UDNs/CUDNs to connect)
  networkSelectors:
    - networkSelectionType: ClusterUserDefinedNetworks
      clusterUserDefinedNetworkSelector:
        networkSelector:
          matchLabels:
            app: production

    - networkSelectionType: PrimaryUserDefinedNetworks
      primaryUserDefinedNetworkSelector:
        namespaceSelector:
          matchLabels:
            tenant: finance

  # Connect subnets (for inter-router links)
  connectSubnets:
    - cidr: "192.168.0.0/16"
      networkPrefix: 24
    - cidr: "fd00::/112"
      networkPrefix: 120

  # Connectivity types
  connectivity:
    - PodNetwork
    - ClusterIPServiceNetwork

status:
  status: Success
  conditions:
    - type: Ready
      status: "True"
      lastTransitionTime: "2026-04-17T10:00:00Z"
      reason: TopologyCreated
      message: "Network connectivity established"
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `spec.networkSelectors` | []NetworkSelector | Yes | Selects which UDNs/CUDNs to connect |
| `spec.networkSelectors[].networkSelectionType` | enum | Yes | Type: `ClusterUserDefinedNetworks` or `PrimaryUserDefinedNetworks` |
| `spec.networkSelectors[].clusterUserDefinedNetworkSelector` | object | Conditional | CUDN selector (if type=ClusterUserDefinedNetworks) |
| `spec.networkSelectors[].primaryUserDefinedNetworkSelector` | object | Conditional | PUDN selector (if type=PrimaryUserDefinedNetworks) |
| `spec.connectSubnets` | []ConnectSubnet | Yes | CIDR ranges for inter-router links (max 2, one per IP family) |
| `spec.connectSubnets[].cidr` | CIDR | Yes | Base CIDR (e.g., "192.168.0.0/16") |
| `spec.connectSubnets[].networkPrefix` | int32 | Yes | Prefix length per network (e.g., 24) |
| `spec.connectivity` | []ConnectivityType | Yes | Types: `PodNetwork`, `ClusterIPServiceNetwork` |
| `status.status` | enum | No | Overall status: `Success` or `Failure` |
| `status.conditions` | []Condition | No | Detailed conditions |

**Validation Rules** (CEL):
```yaml
# Only CUDN or PUDN selectors allowed
!self.networkSelectors.exists(i, i.networkSelectionType != 'ClusterUserDefinedNetworks' && i.networkSelectionType != 'PrimaryUserDefinedNetworks')

# connectSubnets is immutable
self.connectSubnets == oldSelf.connectSubnets

# Max 2 CIDRs, one per IP family
size(self.connectSubnets) <= 2

# If 2 CIDRs, must be different IP families
size(self.connectSubnets) != 2 || cidr(self.connectSubnets[0].cidr).ip().family() != cidr(self.connectSubnets[1].cidr).ip().family()

# Dual-stack: matching host bits
(32 - ipv4NetworkPrefix) == (128 - ipv6NetworkPrefix)

# networkPrefix > CIDR prefix
self.networkPrefix > cidr(self.cidr).prefixLength()

# Connectivity no duplicates
self.connectivity.all(x, self.connectivity.exists_one(y, x == y))
```

**Annotations** (set by cluster manager):
```yaml
annotations:
  # Allocated connect subnets per network
  k8s.ovn.org/network-connect-subnet: |
    {
      "layer3_1": {"ipv4": "192.168.0.0/24", "ipv6": "fd00::/120"},
      "layer3_2": {"ipv4": "192.168.1.0/24", "ipv6": "fd00::100/120"},
      "layer2_3": {"ipv4": "192.168.2.0/31", "ipv6": "fd00::200/127"}
    }

  # Connect router tunnel key
  k8s.ovn.org/connect-router-tunnel-key: "12345"
```

---

## References

### Related Controllers

- **Network Connect Cluster Controller** (Tier 1): Allocates connect subnets and tunnel IDs
- **Default Network Controller** (Tier 2): Creates default network routers that CNC connects to
- **User Defined Network Controller** (Tier 2): Creates UDN routers that CNC connects to

### Architecture Documents

- [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)
- [C2: Container Diagram](../../architecture/c4/container.md)
- [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

- [OVN Logical Routers](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_TABLE)
- [OVN Routing Policies](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_Policy_TABLE)
- [OVN Static Routes](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_Static_Route_TABLE)
- [OVN Tunnel Keys](https://www.ovn.org/support/dist-docs/ovn-architecture.7.html#Tunnel_Encapsulations)
- [Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)

### Code References

- [Network Connect Controller](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/networkconnect/controller.go)
- [Topology Management](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/networkconnect/topology.go)
- [Tunnel Key Generator](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/networkconnect/static_subnet_and_tunnel_key_generator.go)
- [ClusterNetworkConnect CRD](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/crd/clusternetworkconnect/v1/types.go)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Network Connect Controller documentation |
