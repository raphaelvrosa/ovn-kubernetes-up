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
| **Started By** | Default network controller, only when `util.IsNetworkConnectEnabled()` is true (`--enable-multi-network`, `--enable-network-segmentation` and `--enable-network-connect`) |

### API Versions

| Resource | Group | Version | Kind |
|----------|-------|---------|------|
| ClusterNetworkConnect | k8s.ovn.org | v1 | ClusterNetworkConnect |

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/networkconnect/controller.go` | Controller wiring, event filters, CNC/Node/NAD/Service reconcilers |
| `go-controller/pkg/ovn/controller/networkconnect/topology.go` | OVN resource creation and cleanup (router, ports, policies, routes, load balancer group, ACLs) |
| `go-controller/pkg/ovn/controller/networkconnect/repair.go` | Startup cleanup of OVN objects that belong to deleted CNCs |
| `go-controller/pkg/ovn/controller/networkconnect/static_subnet_and_tunnel_key_generator.go` | Tunnel key and P2P subnet calculation |
| `go-controller/pkg/crd/clusternetworkconnect/v1/types.go` | ClusterNetworkConnect CRD types |

---

## Architecture

### Two-Tier Architecture

The Network Connect feature uses a **two-tier architecture** (no node-level component):

```
┌─────────────────────────────────────────────────────────────┐
│ Tier 1: Cluster Manager (ovnkube-cluster-manager)          │
│                                                             │
│  Network Connect Cluster Controller                        │
│  ├─ Watches: ClusterNetworkConnect, NAD, Namespace         │
│  ├─ Allocates: Connect subnets (per network)               │
│  ├─ Allocates: Tunnel ID for connect-router                │
│  ├─ Updates: CNC annotations with allocations              │
│  └─ Updates: CNC status condition "Accepted"               │
└─────────────────────────────────────────────────────────────┘
                            │
                            │ Annotations: k8s.ovn.org/network-connect-subnet
                            │              k8s.ovn.org/connect-router-tunnel-key
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ Tier 2: Zone Controller (ovnkube-controller, THIS)         │
│                                                             │
│  Network Connect Controller (per-zone)                     │
│  ├─ Watches: ClusterNetworkConnect, Node, Service          │
│  ├─ Notified by network manager: NAD, node+network refs    │
│  ├─ Creates: Connect-router (1 per CNC)                    │
│  ├─ Creates: Patch ports (connect ↔ network routers)       │
│  ├─ Creates: Routing policies (on network routers)         │
│  ├─ Creates: Static routes (on connect-router)             │
│  ├─ Creates: Load_Balancer_Group (ServiceNetwork)          │
│  └─ Creates: ACLs + address set (ServiceNetwork only)      │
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
│  ├─ Logical_Router_Static_Route: routes to pod subnets     │
│  ├─ Load_Balancer_Group: cnc_svc_<cnc-name>                │
│  └─ ACL (priority 500/475/450) on network switches         │
└─────────────────────────────────────────────────────────────┘
```

**No Tier 3 Component**: Network Connect operates entirely at the OVN logical layer. ovnkube-node has no network connect code.

### Component Diagram

```mermaid
graph TB
    subgraph "Kubernetes API"
        CNC[ClusterNetworkConnect CR]
        NODE[Node]
        NAD[NetworkAttachmentDefinition]
        SVC[Service]
    end

    subgraph "Network Connect Controller"
        CNCCTRL[CNC Controller<br/>Reconciles ClusterNetworkConnect]
        NODECTRL[Node Controller<br/>Reconciles Node changes]
        NADREC[NAD / network-ref Reconcilers<br/>Called by network manager]
        SVCCTRL[Service Controller<br/>Reconciles Service create/protocol change]
        CACHE[CNC Cache<br/>networkConnectState]
    end

    subgraph "OVN NBDB (per-zone)"
        CR[Logical_Router<br/>connect_router_*]
        CRPORTS[Logical_Router_Port<br/>crtor-* ports]
        NRPORTS[Logical_Router_Port<br/>rtocr-* ports]
        LRP[Logical_Router_Policy<br/>priority 9001]
        LRSR[Logical_Router_Static_Route<br/>to pod subnets]
        LBG[Load_Balancer_Group<br/>cnc_svc_*]
        ACL[ACL + Address_Set<br/>ServiceNetwork without PodNetwork]
    end

    CNC -->|watch| CNCCTRL
    NODE -->|watch| NODECTRL
    NAD -->|via network manager| NADREC
    SVC -->|watch| SVCCTRL

    CNCCTRL -->|queue| CACHE
    NODECTRL -->|requeue CNCs| CNCCTRL
    NADREC -->|requeue CNCs| CNCCTRL
    SVCCTRL -->|requeue CNCs| CNCCTRL

    CACHE -->|create/update| CR
    CACHE -->|create/update| CRPORTS
    CACHE -->|create/update| NRPORTS
    CACHE -->|create/update| LRP
    CACHE -->|create/update| LRSR
    CACHE -->|create/update| LBG
    CACHE -->|create/update| ACL

    CR -.->|references| CRPORTS
    LRP -.->|nexthop| CRPORTS
    LRSR -.->|nexthop| NRPORTS
```

### Watches

| Resource | Events | Purpose |
|----------|--------|---------|
| **ClusterNetworkConnect** | Add, Update, Delete | Create/update/delete connect-router and routing topology |
| **Node** | Add, Update, Delete | Requeue every CNC so ports and static routes follow node changes |
| **Service** | Add, Update | Requeue CNCs with `ServiceNetwork` connectivity whose connected networks contain the service |
| **NetworkAttachmentDefinition** | (no informer) | Network manager calls the registered NAD reconciler; CNCs indexed by that network ID are requeued |
| **Node + network activity** | (no informer) | Network manager calls the registered network-ref reconciler when a network becomes active/inactive on a node; CNCs indexed by that network are requeued |

**Update Filters**:
- **ClusterNetworkConnect** (`cncNeedsUpdate`): only process if the `k8s.ovn.org/network-connect-subnet` or `k8s.ovn.org/connect-router-tunnel-key` annotation changed, or `spec.connectivity` changed. Selector changes are not watched here: the cluster manager turns them into subnet annotation updates.
- **Node** (`nodeNeedsUpdate`): only process if the node subnet annotation changed, or the node ID annotation was set for the first time.
- **Service** (`serviceNeedsUpdate`): only process creates and updates that change the set of protocols in `spec.ports`. Deletes are ignored because `Load_Balancer_Group.load_balancer` is a weak reference that OVSDB garbage-collects.

### Manages

| OVN Resource | Ownership | Lifecycle |
|--------------|-----------|-----------|
| **Logical_Router** | 1 per ClusterNetworkConnect (`connect_router_<cnc>`) | Created once the tunnel key annotation is present, deleted on CNC deletion |
| **Logical_Router_Port** | Per connected network (per node for Layer3) | Created when the network is connected and active on the node, deleted when the network is removed or inactive |
| **Logical_Router_Policy** | On each locally active network router: one per destination network and IP family | Created for every other network in the subnet annotation, deleted when either network is removed |
| **Logical_Router_Static_Route** | On the connect-router: per node subnet (Layer3) or per network subnet (Layer2) | Deleted when the network/node is removed or the network is inactive on the node |
| **Load_Balancer_Group** | 1 per CNC with `ServiceNetwork` (`cnc_svc_<cnc>`) | Holds the `*_cluster` service load balancers of all connected networks; attached to each locally active network switch |
| **ACL** + **Address_Set** | Only when `ServiceNetwork` is set without `PodNetwork` | `pass-service` (500), `pass-same-network-<id>` (475), `drop-pod` (450) on connected network switches |

**ExternalIDs Ownership**:

The connect-router carries only the owner keys:

```go
{
    "k8s.ovn.org/name":             "<cnc-name>",
    "k8s.ovn.org/owner-controller": "ovnkube-network-connect-controller",
    "k8s.ovn.org/owner-type":       "ClusterNetworkConnect",
}
```

Ports, policies, routes, ACLs and the address set are built from `DbObjectIDs` (see `go-controller/pkg/libovsdb/ops/db_object_types.go`), so they additionally carry `k8s.ovn.org/id` (the primary ID) and the type-specific keys below. Only `k8s.ovn.org/name` has the prefix; the other keys are bare:

| Object | Extra keys |
|--------|-----------|
| Logical_Router_Port | `network-id`, `node-id` (`0` for Layer2), `router-name` |
| Logical_Router_Policy | `source-network-id`, `destination-network-id`, `ip-family`, `router-name` |
| Logical_Router_Static_Route | `network-id`, `node-id` (`0` for Layer2), `ip-family` |
| ACL | `type` (`pass-service`, `drop-pod`, `pass-same-network-<network-id>`) |

The `Load_Balancer_Group` has no external IDs; it is found by name.

### Dependencies

**Upstream Dependencies** (Tier 1):
- **Network Connect Cluster Controller**: Provides connect subnet allocations and tunnel ID via CNC annotations

**Peer Dependencies**:
- **Network Manager**: Provides network information (topology type, subnets, router names)
- **Default Network Controller**: Creates and starts this controller (the default network itself is never connected)
- **User Defined Network Controllers**: Create the Layer3 cluster routers and Layer2 transit routers that connect-router links to
- **Services Controller**: Creates the per-network `*_cluster` load balancers added to the CNC's load balancer group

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
    CreatePorts --> CreatePolicies: Ports created
    CreatePolicies --> CreateRoutes: Policies created
    CreateRoutes --> WatchingCNC: Sync complete

    WatchingCNC --> RequeueCNCs: Node Add/Update/Delete
    RequeueCNCs --> ParseAnnotations: Reprocess all CNCs

    WatchingCNC --> RequeueMatchingCNCs: NAD / network-ref / Service event
    RequeueMatchingCNCs --> ParseAnnotations: Reprocess matching CNCs

    CleanupCNC --> DeleteLBGAndACLs: Remove service LBG and partial-connectivity ACLs
    DeleteLBGAndACLs --> DeletePortsAndPolicies: Network router ports and policies
    DeletePortsAndPolicies --> DeleteRouter: Connect router (with its ports and routes)
    DeleteRouter --> [*]: Cleanup complete
```

### Reconciliation Steps

#### Startup (`Start`)

`Start` registers the NAD and network-ref reconcilers with the network manager and then calls `controllerutil.StartWithInitialSync`. The initial sync is `repairStaleCNCs`, which runs once after informers sync and before workers start. It removes OVN objects owned by CNCs that no longer exist in the API, in this order: ACLs (and address sets), load balancer groups, network router ports and policies, connect routers.

#### CNC Reconciliation (`reconcileCNC` → `syncCNC`)

`reconcileCNC` takes the controller write lock, looks the CNC up in the lister and calls `cleanupCNC` if it is gone, `syncCNC` otherwise.

```go
func (c *Controller) syncCNC(cnc *networkconnectv1.ClusterNetworkConnect) error {
    // Get or create the cache entry
    cncState, exists := c.cncCache[cnc.Name]
    if !exists {
        cncState = &networkConnectState{
            name:              cnc.Name,
            connectedNetworks: sets.New[string](),
        }
        c.cncCache[cnc.Name] = cncState
    }

    // Parse allocated subnets: map[owner][]*net.IPNet,
    // e.g. {"layer3_1": [192.168.0.0/24], "layer2_2": [192.168.1.0/31]}
    allocatedSubnets, err := util.ParseNetworkConnectSubnetAnnotation(cnc)
    // ... (error handling)
    // Refresh the networkID -> CNC index used by NAD / network-ref requeues
    c.updateCNCNetworkIDsLocked(cnc.Name, networkIDsFromAllocatedSubnets(allocatedSubnets))

    // STEP 1: create the connect router (one-time operation)
    if cncState.tunnelID == 0 {
        tunnelID, err := util.ParseNetworkConnectTunnelKeyAnnotation(cnc)
        // ... (error handling)
        if tunnelID == 0 {
            // No error: the CNC update event from cluster manager triggers reconciliation again
            return nil
        }
        if err := c.ensureConnectRouter(cnc, tunnelID); err != nil {
            return fmt.Errorf("failed to ensure connect router for CNC %s: %v", cnc.Name, err)
        }
        cncState.tunnelID = tunnelID
    }

    return c.syncNetworkConnections(cnc, allocatedSubnets) // error wrapped in the real code
}
```

**Connect Router Creation** (`ensureConnectRouter`, one-time):
```go
router := &nbdb.LogicalRouter{
    Name:        routerName, // "connect_router_<cnc-name>"
    ExternalIDs: buildLRExternalIDs(cnc.Name),
    Options: map[string]string{
        "requested-tnl-key": strconv.Itoa(tunnelID),
    },
    Copp: &copp.UUID, // default COPP
}
err = libovsdbops.CreateOrUpdateLogicalRouter(c.nbClient, router, &router.ExternalIDs, &router.Options, &router.Copp)
```

#### Network Connections Sync (`syncNetworkConnections`)

The function body is long; this is its order of operations (abbreviated, not literal code):

```go
func (c *Controller) syncNetworkConnections(cnc *networkconnectv1.ClusterNetworkConnect, allocatedSubnets map[string][]*net.IPNet) error {
    // List all nodes, record c.localZoneNode (the node whose name equals c.zone)
    allNodes, currentNodeIDs, err := c.computeNodeInfo()

    // desired = owners in the annotation; connected = cncState.connectedNetworks
    networksToDelete := cncState.connectedNetworks.Difference(desiredNetworks)
    networksToCreate := desiredNetworks.Difference(cncState.connectedNetworks)

    serviceConnectivityDesired := serviceConnectivityEnabled(cnc)
    podConnectivityDesired := podConnectivityEnabled(cnc)
    partialConnectivityDesired := serviceConnectivityDesired && !podConnectivityDesired

    // Before any connectivity exists: address set + ACL definitions (ServiceNetwork without PodNetwork)
    if partialConnectivityDesired {
        partialConnState, err = c.preparePartialConnectivityACLs(cncName, allocatedSubnets)
    }
    // Create the CNC's Load_Balancer_Group "cnc_svc_<cnc>" (ServiceNetwork)
    if serviceConnectivityDesired {
        // CreateOrUpdateLoadBalancerGroup + findCNCServiceLBGroup
    }

    // One transaction per desired network; errors are collected and the loop continues
    for owner, subnets := range allocatedSubnets {
        netInfo := c.networkManager.GetNetworkByID(networkID) // unknown network: skipped
        localActive := c.localZoneNode != nil && c.networkManager.NodeHasNetwork(c.localZoneNode.Name, netInfo.GetNetworkName())
        // localActive and network router missing in NBDB: error recorded, network retried later

        if partialConnectivityDesired && localActive {
            createOps, err = c.ensurePartialConnectivityACLsOps(createOps, partialConnState, networkID)
        }
        createOps, err = c.ensureConnectPortsOps(createOps, cnc, netInfo, subnets, allNodes, localActive)
        if localActive {
            createOps, err = c.ensureRoutingPoliciesOps(createOps, cncName, netInfo, allocatedSubnets)
        }
        createOps, err = c.ensureStaticRoutesOps(createOps, cnc, netInfo, subnets, allNodes, localActive)
        if serviceConnectivityDesired {
            createOps, err = c.ensureLoadBalancerGroupOps(createOps, serviceLBG, netInfo, localActive)
        }
        // libovsdbops.TransactAndCheck(c.nbClient, createOps)
        // on success: cncState.connectedNetworks.Insert(owner)
    }

    // One transaction: connect-router ports and static routes of this CNC whose
    // node-id is neither "0" (Layer2) nor a current node ID

    // One transaction per removed network: its ports (found by network-id on every router),
    // policies whose source-network-id or destination-network-id is this network,
    // its static routes on the connect router, its LBs in the LBG and the LBG attachment
    // on its switch, and its partial-connectivity ACLs
    // on success: cncState.connectedNetworks.Delete(owner)

    // ServiceNetwork was enabled and is no longer: c.cleanupServiceConnectivity(cncName)
    // Partial connectivity was active and is no longer: c.cleanupPartialConnectivity(cncName)

    // The serviceNetworkConnectEnabled / podNetworkConnectEnabled flags in the cache
    // are only updated when no error was collected
    return utilerrors.Join(errs...)
}
```

Ports, routing policies and static routes are programmed for every connected network regardless of the `connectivity` value. When only `ServiceNetwork` is requested, pod-to-pod traffic between the networks is blocked by the partial-connectivity ACLs described below, not by omitting routes.

#### CNC Deletion (`cleanupCNC`)

1. Drop the CNC from the network ID index.
2. If the CNC is not in `cncCache`, stop (stale OVN state from an earlier process is handled by `repairStaleCNCs`).
3. `cleanupNetworkConnections`: remove the service LBG from all switches and delete it (if `ServiceNetwork` was enabled); remove partial-connectivity ACLs and the address set (if they were active); delete this CNC's ports and policies from the network routers.
4. `deleteConnectRouter`: delete the connect router, which removes its ports and static routes.
5. Delete the cache entry.

#### Node Reconciliation (`reconcileNode`)

```go
func (c *Controller) reconcileNode(key string) error {
    _, err := c.nodeLister.Get(key)
    if err != nil {
        if apierrors.IsNotFound(err) {
            // Node was deleted, requeue all CNCs to update routes
            return c.requeueAllCNCs()
        }
        return err
    }
    // All nodes are processed (not just the local zone) because the connect-router
    // needs static routes to all node subnets across all zones.
    return c.requeueAllCNCs()
}
```

**Why requeue all CNCs on node changes?**
- Node subnet change: static routes need updating
- Node ID allocated: ports and routes for that node can be created
- Node add/delete: new ports/routes, or cleanup of the deleted node's ports/routes
- Connect-router needs routes to **all nodes across all zones** (not just the local zone)

#### NAD and Network Activity (`syncNAD`, `syncNetworkRef`)

Neither is fed by an informer; the network manager calls them. Both end in `reconcileCNCsForNetworkIDs`, which requeues the CNCs listed in the `cncsByNetworkID` index (built from each CNC's subnet annotation in `syncCNC`).

```go
func (c *Controller) syncNAD(key string) error {
    // ...
    nadNetwork := c.networkManager.GetNetInfoForNADKey(key)
    if nadNetwork != nil {
        // Common path: the NAD's network is rendered, requeue CNCs by its network ID
        networkID := nadNetwork.GetNetworkID()
        if networkID == types.InvalidID {
            return nil
        }
        c.reconcileCNCsForNetworkIDs(networkID)
        return nil
    }
    // Dynamic UDN: the network can be filtered out locally. Fall back to the
    // network name and resolve matching indexed CNC network IDs.
    networkName := c.networkManager.GetNetworkNameForNADKey(key)
    c.reconcileCNCsForNetworkIDs(c.networkIDsForNetworkName(networkName)...)
    return nil
}
```

`syncNetworkRef` handles `node/networkName` keys queued when the network manager reports that a network became active or inactive on a node. It resolves the network name to indexed network IDs and requeues the matching CNCs, so remote ports and routes follow dynamic UDN allocation.

#### Service Reconciliation (`reconcileService`)

For a created service (or one whose protocol set changed), the controller resolves the primary network of the service's namespace, and requeues every CNC that has `ServiceNetwork` in `spec.connectivity` and that network in its `connectedNetworks` cache. Services in namespaces on the default network are ignored.

### Concurrency

**Single Global Lock**:
```go
type Controller struct {
    // ...
    // Single global lock protecting all controller state
    sync.RWMutex
    cncCache map[string]*networkConnectState
    cncNetworkIDs map[string]sets.Set[int]
    cncsByNetworkID map[int]sets.Set[string]
    // ...
}
```

**Threadiness**: 1 worker for each of the five queues (CNC, Node, Service controllers; NAD and network-ref reconcilers).

`reconcileCNC` holds the write lock for the whole sync; `reconcileService` holds the read lock. Node, NAD and network-ref handlers only enqueue CNC keys.

### Error Handling

**Retried through the workqueue** (rate limited; the CNC, Node and Service controllers use the framework default of 15 attempts, the NAD and network-ref reconcilers retry indefinitely):
- Network router not yet in NBDB for a locally active network: that network is skipped, the other networks are still transacted, and the joined error requeues the CNC
- Fewer `*_cluster` load balancers found than ClusterIP services expect: the LBs found are attached and the CNC is requeued
- Any failed NBDB transaction

**Not retried, waits for the next event**:
- CNC without tunnel key annotation: `syncCNC` returns nil; the annotation update from cluster manager triggers a new reconcile
- Node without node ID: the node is skipped; the node update that sets the ID requeues all CNCs

**Skipped with a log message**:
- Invalid owner key in the subnet annotation: that entry is skipped
- Network ID unknown to the network manager: that network is skipped

**Suppressed Errors** (remote node without chassis-id annotation, in `ensureConnectPortsOps`):
```go
if util.IsAnnotationNotSetError(err) {
    return nil, ovntypes.NewSuppressedError(err)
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
// Allocated by cluster manager, treated as immutable
tunnelID, err := util.ParseNetworkConnectTunnelKeyAnnotation(cnc)

router := &nbdb.LogicalRouter{
    Name: routerName,
    Options: map[string]string{
        "requested-tnl-key": strconv.Itoa(tunnelID),  // Example: "12345"
    },
}
```

**Lifecycle**:
- **Created**: On first CNC reconciliation after cluster manager sets tunnel key annotation
- **Updated**: Not after the tunnel ID is cached; a restarted controller re-applies the same router idempotently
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

The network router is `netInfo.GetNetworkScopedClusterRouterName()`: `<network>_ovn_cluster_router` for Layer3 and `<network>_transit_router` for Layer2, where `<network>` is the network-scoped name prefix.

**Naming Convention** (`getConnectRouterToNetworkRouterPortName`, `getNetworkRouterToConnectRouterPortName`):
```go
// Connect router → Network router port
// Layer2: ovntypes.ConnectRouterToRouterPrefix + cncName + "_" + networkName
// Layer3: ovntypes.ConnectRouterToRouterPrefix + cncName + "_" + networkName + "_" + nodeName
// Examples:
//   Layer2: "crtor-my-cnc_network1"
//   Layer3: "crtor-my-cnc_network1_node1"

// Network router → Connect router port
// Layer2: ovntypes.RouterToConnectRouterPrefix + networkName + "_" + cncName
// Layer3: ovntypes.RouterToConnectRouterPrefix + networkName + "_" + nodeName + "_" + cncName
// Examples:
//   Layer2: "rtocr-network1_my-cnc"
//   Layer3: "rtocr-network1_node1_my-cnc"
```

**Layer3 Port Creation** (per node, `ensureConnectPortsOps`):

For every node that has a node ID, the controller computes the P2P addresses (`GetP2PAddresses`) and the tunnel key (`GetTunnelKey`), then:

| Node | Network active on node (`NodeHasNetwork`) | Result |
|------|-------------------------------------------|--------|
| Local (`node.Name == c.zone`) | yes | Connect-router port and network-router port, each with `peer` set to the other |
| Remote | yes | Connect-router port only, no `peer`, `requested-chassis` set to the node's chassis ID; any network-router port of that name is deleted |
| Local or remote | no | Both ports are deleted |

Example for connect subnet `192.168.0.0/24` (network index 0, `networkPrefix` 24), network ID 1, `node1` with node ID 1 (local) and `node2` with node ID 2 (remote). Values are illustrative, shown in NBDB form:

```
# Local node: full port pair
Logical_Router_Port (on connect_router_my-cnc)
    name:     "crtor-my-cnc_network1_node1"
    mac:      "0a:58:c0:a8:00:02"            # derived from the first IP
    networks: ["192.168.0.2/31"]
    peer:     "rtocr-network1_node1_my-cnc"
    options:  {requested-tnl-key="2"}        # 0 * 256 + nodeID 1 + 1
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="1", node-id="1",
                   router-name="connect_router_my-cnc", ...owner keys and k8s.ovn.org/id}

Logical_Router_Port (on network1_ovn_cluster_router)
    name:     "rtocr-network1_node1_my-cnc"
    mac:      "0a:58:c0:a8:00:03"
    networks: ["192.168.0.3/31"]
    peer:     "crtor-my-cnc_network1_node1"
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="1", node-id="1",
                   router-name="network1_ovn_cluster_router", ...}

# Remote node: connect-router port only (type: remote in SB)
Logical_Router_Port (on connect_router_my-cnc)
    name:     "crtor-my-cnc_network1_node2"
    networks: ["192.168.0.4/31"]
    options:  {requested-tnl-key="3", requested-chassis="<node2 chassis-id>"}
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="1", node-id="2",
                   router-name="connect_router_my-cnc", ...}
```

Only the connect-router side gets `requested-tnl-key`; the network-router side is created with tunnel key 0, which means the option is not set.

**Layer2 Port Creation** (single port pair to the transit router):

The allocated subnet is already a /31 (or /127). The port pair is created only when the network is active on the local node; otherwise both ports are deleted from this zone's NBDB. Example for allocated subnet `192.168.1.0/31`, network ID 2:

```
Logical_Router_Port (on connect_router_my-cnc)
    name:     "crtor-my-cnc_network2"
    networks: ["192.168.1.0/31"]
    peer:     "rtocr-network2_my-cnc"
    options:  {requested-tnl-key="257"}      # 1 * 256 + subIndex 0 + 1
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="2", node-id="0",
                   router-name="connect_router_my-cnc", ...}

Logical_Router_Port (on network2_transit_router)
    name:     "rtocr-network2_my-cnc"
    networks: ["192.168.1.1/31"]
    peer:     "crtor-my-cnc_network2"
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="2", node-id="0",
                   router-name="network2_transit_router", ...}
```

**Port Cleanup**:
- **Node deleted**: connect-router ports with that `node-id` are removed
- **Network removed from CNC**: all ports with that `network-id` (on every router) are removed
- **Network no longer active on a node**: that node's ports are removed on the next reconcile

### 3. Routing Policies (Network Router)

**Purpose**: Steer traffic from source network to connect-router for destinations in other connected networks.

**Policy Characteristics**:
- **Priority**: 9001 (constant `NetworkConnectPolicyPriority`)
- **Action**: `reroute`
- **Nexthop**: Connect-router's port IP on the source network's connect subnet (first IP of the P2P pair)
- **Match**: `inport == "<router-to-switch port>" && <ip4|ip6>.dst == <destination pod subnet>`; when the destination network has several subnets of one family they are OR'd in parentheses
- **Granularity**: one policy per (source router, destination network, IP family)
- **Where**: only on network routers of networks that are active on the local node

**Full Mesh Creation**:
```
For a CNC connecting N networks, each locally active network router gets
(N-1) policies per IP family.

Example with 3 single-stack networks (net1, net2, net3), all active locally:
  net1 router: 2 policies (to net2, to net3)
  net2 router: 2 policies (to net1, to net3)
  net3 router: 2 policies (to net1, to net2)
  Total in this zone: 6 policies
```

**Layer3 Policy** (local node only). The inport is `GetNetworkScopedRouterToSwitchPortName(localNode)`, i.e. `rtos-<network>_<node>`:
```
# Traffic from net1 on node1 (node ID 1, connect subnet 192.168.0.0/24) to net2 (10.245.0.0/16)
Logical_Router_Policy (on net1_ovn_cluster_router)
    priority: 9001
    match:    inport == "rtos-net1_node1" && ip4.dst == 10.245.0.0/16
    action:   reroute
    nexthops: ["192.168.0.2"]                # connect-router port IP for node1
    external_ids: {"k8s.ovn.org/name"="my-cnc", source-network-id="1",
                   destination-network-id="2", ip-family="v4",
                   router-name="net1_ovn_cluster_router", ...}
```

**Layer2 Policy** (single policy per destination). With the transit-router Layer2 topology the inport is `trtos-<network>_ovn_layer2_switch`:
```
Logical_Router_Policy (on net2_transit_router)
    priority: 9001
    match:    inport == "trtos-net2_ovn_layer2_switch" && ip4.dst == 10.244.0.0/16
    action:   reroute
    nexthops: ["192.168.1.0"]                # connect-router port IP
    external_ids: {"k8s.ovn.org/name"="my-cnc", source-network-id="2",
                   destination-network-id="1", ip-family="v4",
                   router-name="net2_transit_router", ...}
```

The destination match uses the destination network's whole pod subnet (`dstNetwork.Subnets()`), not a per-node slice. The O(N²) policy count is intentional; the code comment expects a CNC to connect a small number of networks (around 10).

**Policy Cleanup**:
- **Network removed**: policies whose `source-network-id` or `destination-network-id` is that network are deleted from every router in this zone's NBDB
- **CNC deleted**: all policies with this CNC's name are deleted

### 4. Static Routes (Connect Router)

**Purpose**: Route traffic from connect-router to destination network's pod subnets.

**Route Characteristics**:
- **Destination**: Pod subnet (per-node for Layer3, the whole network subnet for Layer2)
- **Nexthop**: Network router's port IP on the connect subnet (second IP of the P2P pair)
- **Router**: Connect-router

**Layer3 Routes** (one per node subnet, for every node on which the network is active). The node subnet is read from the node's subnet annotation for that network:
```
# node1 (node ID 1)
Logical_Router_Static_Route (on connect_router_my-cnc)
    ip_prefix: 10.244.0.0/24                 # node1's subnet on net1
    nexthop:   192.168.0.3                   # network-router side of node1's /31
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="1", node-id="1", ip-family="v4", ...}

# node2 (node ID 2)
Logical_Router_Static_Route (on connect_router_my-cnc)
    ip_prefix: 10.244.1.0/24                 # node2's subnet on net1
    nexthop:   192.168.0.5
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="1", node-id="2", ip-family="v4", ...}
```

For a remote node the nexthop address has no network-router port in this zone; it is reached through the connect-router's remote port for that node, which shares the /31.

**Layer2 Route** (created only when the network is active on the local node):
```
Logical_Router_Static_Route (on connect_router_my-cnc)
    ip_prefix: 10.245.0.0/16                 # entire network subnet
    nexthop:   192.168.1.1                   # transit router port IP
    external_ids: {"k8s.ovn.org/name"="my-cnc", network-id="2", node-id="0", ip-family="v4", ...}
```

**Route Cleanup**:
- **Node deleted**: routes with that `node-id` are removed
- **Network removed**: all routes with that `network-id` are removed
- **Network inactive on a node** (Layer3) or on the local node (Layer2): the matching routes are removed
- **Node subnet change**: the existing route is updated in place (same DB IDs, new `ip_prefix`/`nexthop`)

**Why routes to ALL nodes across ALL zones?**
- Connect-router is zone-local but needs cluster-wide visibility
- Pod on node1 (zone1) may send to pod on node2 (zone2) via connect-router
- Without route to remote node, traffic would drop
- Static routes enable cross-zone pod communication through connect topology

### 5. Tunnel Key Allocation

**Purpose**: Deterministically calculate tunnel keys for router ports based on subnet allocation.

**Algorithm**:
```
maxNodes = 2^(TotalBits - NetworkPrefix), capped at 5000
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
    // ...
    for _, subnet := range subnets {
        generator, err := ip.NewIPGenerator(subnet.String())
        // ...
        // Two IPs forming the nodeID-th /31 or /127 of the subnet
        p2pSubnet, _, err := generator.GenerateIPPair(nodeID)
        // ...
        // First IP  -> portPairInfo.connectPortIPs (connect router port)
        // Second IP -> portPairInfo.networkPortIPs (network router port)
    }
    return portPairInfo, nil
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

The controller assumes one node per zone: the local node is the node whose name equals the controller's zone (`node.Name == c.zone`, recorded as `c.localZoneNode` by `computeNodeInfo`). The node zone annotation is not consulted and zone annotation changes do not trigger a reconcile.

**Local vs Remote Ports** (Layer3, per node, in `ensureConnectPortsOps`):

| | Network active on that node | Network not active on that node |
|---|---|---|
| **Local node** | Full port pair with peer relationship; connect-router port has the tunnel key | Both ports deleted |
| **Remote node** | Connect-router port only, with tunnel key and `requested-chassis`; network-router port deleted if present | Both ports deleted |

"Active" is `c.networkManager.NodeHasNetwork(node.Name, networkName)`, which follows dynamic UDN allocation.

**Remote Port Characteristics**:
- **No peer**: `peer` field is unset
- **requested-chassis**: Set to the remote node's chassis ID (`k8s.ovn.org/node-chassis-id` annotation)
- **OVN SB type**: `remote` (enables cross-zone tunneling)
- **Only on connect-router**: Network router port doesn't exist in this zone

**Routing Policies**: created only when the source network is active on the local node (`localActive`). For Layer3 the policy matches the local node's router-to-switch port; other nodes' policies are created by their own zone controllers.

**Static Routes** (`ensureStaticRoutesOps`):
- **Layer3**: one route per node on which the network is active, local or remote; routes for nodes where it is not active are deleted.
- **Layer2**: one route for the network's subnets when the network is active on the local node; otherwise this CNC's routes for that network are deleted.

**Load balancer group**: the network's `*_cluster` load balancers are always added to the CNC's LBG (each zone has its own NBDB), but the LBG is attached to the network's switch only when the network is active locally.

---

## Configuration

### Feature Flag

| Flag | Config file key (`[ovnkubernetesfeature]`) | Default | Notes |
|------|--------------------------------------------|---------|-------|
| `--enable-network-connect` | `enable-network-connect` | `false` | Effective only together with `--enable-multi-network` and `--enable-network-segmentation` (`util.IsNetworkConnectEnabled`) |

There are no controller-specific tuning flags (threadiness and rate limiters are fixed in `NewController`).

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
    - ServiceNetwork
```

**Field Descriptions**:
- **networkSelectors**: Which CUDNs / primary UDNs to connect (cluster manager resolves them to network IDs and writes the subnet annotation)
- **connectSubnets**: CIDR range for inter-router links (1 or 2 entries, one per IP family; immutable)
- **networkPrefix**: Prefix length of the block carved out per connected Layer3 network; each node consumes a /31 (or /127) of it
- **connectivity**: `PodNetwork` and/or `ServiceNetwork`. `ServiceNetwork` adds the connected networks' ClusterIP load balancers to all connected network switches; `ServiceNetwork` without `PodNetwork` additionally installs ACLs that drop direct pod-to-pod traffic between the networks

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
  CEL Error: "For dual-stack, networkPrefix must have matching host bits: (32 - ipv4NetworkPrefix) must equal (128 - ipv6NetworkPrefix)"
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

All files are in `go-controller/pkg/ovn/controller/networkconnect/`.

**File**: `controller_components_test.go`
- `TestCNCNeedsUpdate`, `TestNodeNeedsUpdate`, `TestServiceNeedsUpdate`: update filters
- `TestController_reconcileNode`, `TestController_syncNAD`, `TestController_syncNetworkRef`, `TestController_syncNADRequeuesCNCForFilteredNAD`: requeue paths
- `TestController_UpdateCNCNetworkIDsLocked`: network ID index
- `TestMustProcessCNCForService`, `TestController_reconcileService`: service handling

**File**: `topology_test.go`
- Router and port naming, `TestEnsureConnectRouter`, `TestDeleteConnectRouter`
- `TestCreateRouterPortOps`, `TestEnsureConnectPortsOps` (including deletion of ports for inactive remote nodes)
- `TestCreateRoutingPoliciesOps`, `TestEnsureRoutingPoliciesOps`
- `TestCreateStaticRoutesOps`, `TestEnsureStaticRoutesOps` (including deletion of routes for inactive Layer3 nodes and Layer2 networks)
- Load balancer group and partial-connectivity ACL helpers, `TestCleanupNetworkConnections`

**File**: `static_subnet_and_tunnel_key_generator_test.go`
- `TestGetLayer2SubIndex`, `TestGetP2PAddresses`, `TestGetNetworkIndexAndMaxNodes`, `TestGetTunnelKey`

**File**: `repair_test.go`
- `TestRepairStaleCNCs_*`: startup cleanup of stale routers, LBGs, ACLs, ports and policies

### Tests with OVN Databases

**File**: `go-controller/pkg/ovn/controller/networkconnect/controller_test.go` (Ginkgo suite "OVNKube Network Connect Controller Integration Tests", run against the libovsdb test harness for each IP mode)

| Context | Covers |
|---------|--------|
| CNC Lifecycle | Connect router creation with/without tunnel ID annotation, tunnel ID not updated once set, ports/policies/routes for one and several networks, deletion |
| Network Changes | Networks connected/disconnected through annotation updates, Layer2 and mixed Layer2/Layer3 transitions, policy update when a Layer3 network adds a subnet |
| Node Events | Node add/delete, node ID allocated later, node subnet annotation update, multiple zones, remote node becoming active through a network-ref event |
| Multiple CNCs | Independent handling of several CNCs |
| Repair | Stale object cleanup at startup |
| Service Connectivity | LBG creation and switch attachment, services added/removed, protocol added, ServiceNetwork enabled/disabled, headless services skipped |

### E2E Tests

**File**: `test/e2e/cluster_network_connect.go` (label `feature.NetworkConnect`)

- `ClusterNetworkConnect ClusterManagerController`: annotation allocation by the cluster manager
- `ClusterNetworkConnect ValidatingAdmissionPolicy`
- `ClusterNetworkConnect OVN-Kubernetes Controller` (this controller):
  - Pod to pod connectivity through the CNC lifecycle
  - Dynamic UDN allocation: cross-node UDN pods
  - Multiple CNCs selecting the same network: connectivity is not transitive, for pods and for services
  - Service connectivity through the CNC lifecycle, toggling connectivity types, service protocol update

`test/scripts/e2e-cp.sh` skips these specs unless `WHAT` starts with `ClusterNetworkConnect`.

**Running Tests**:
```bash
# Unit and integration tests for this package
cd go-controller
go test ./pkg/ovn/controller/networkconnect/...

# E2E tests (KinD cluster deployed with network segmentation and network connect enabled,
# e.g. contrib/kind.sh --network-connect-enable plus the network segmentation options)
cd ../test
make control-plane WHAT="ClusterNetworkConnect"
```

---

## Metrics & Observability

### Prometheus Metrics

The controller defines no metrics of its own. Its five work queues are named, so the generic workqueue metrics registered for ovnkube-controller (`go-controller/pkg/metrics/workqueue.go`) are available with the `name` label set to:

- `ovnkube-network-connect-controller` (CNC)
- `ovnkube-network-connect-node-controller`
- `ovnkube-network-connect-service-controller`
- `ovnkube-network-connect-nad`
- `ovnkube-network-connect-network-ref`

```
ovnkube_controller_workqueue_depth{name="ovnkube-network-connect-controller"}
ovnkube_controller_workqueue_adds_total{name="ovnkube-network-connect-controller"}
ovnkube_controller_workqueue_retries_total{name="ovnkube-network-connect-controller"}
ovnkube_controller_workqueue_queue_duration_seconds{name="ovnkube-network-connect-controller"}
ovnkube_controller_workqueue_work_duration_seconds{name="ovnkube-network-connect-controller"}
ovnkube_controller_workqueue_unfinished_work_seconds{name="ovnkube-network-connect-controller"}
ovnkube_controller_workqueue_longest_running_processor_seconds{name="ovnkube-network-connect-controller"}
```

### Logging

**Log Levels**:
- **Info**: controller start/stop, executed create/delete operation counts, startup repair duration
- **V(4)**: reconcile durations, CNC cleanup, waiting conditions
- **V(5)**: per-object operations (port, policy, route, LBG) and the desired/connected network sets

**Key Log Messages**:
```go
// Controller lifecycle
klog.Infof("Starting ovnkube network connect controller for zone %s", c.zone)
klog.Infof("Repairing stale ClusterNetworkConnect OVN state took %v", time.Since(start))

// CNC lifecycle
klog.V(5).Infof("Reconciling CNC %s", cncName)
klog.V(4).Infof("Reconciling CNC %s took %v", cncName, time.Since(startTime))
klog.V(4).Infof("CNC %s does not have tunnel key annotation yet, waiting for cluster manager", cnc.Name)
klog.V(4).Infof("Ensured connect router %s with tunnel ID %d", routerName, tunnelID)
klog.V(4).Infof("Cleaning up CNC %s", cncName)
klog.V(4).Infof("Cleaned up CNC %s", cncName)

// Network operations
klog.V(5).Infof("CNC %s: ensuring ports, policies and routes for network %s (new=%v)", cncName, netInfo.GetNetworkName(), isNewNetwork)
klog.Infof("CNC %s: executed %d create operations for network %s", cncName, len(createOps), netInfo.GetNetworkName())
klog.V(5).Infof("CNC %s: cleaning up network owner=%s", cncName, owner)
klog.Infof("CNC %s: executed %d delete operations for network %s", cncName, len(deleteOps), owner)

// Port, policy and route operations
klog.V(5).Infof("Created/updated router port ops %s on %s with peer %s and tunnel key %d, options %v", portName, routerName, peerPortName, tunnelKey, options)
klog.V(5).Infof("Created/updated routing policy ops on %s: %s -> %s", routerName, match, policyConfig.nexthop)
klog.V(5).Infof("Created/updated static route ops on %s: %s via %s", routerName, dstSubnet.String(), nexthop)

// Waiting conditions
klog.V(4).Infof("Network router %s for network %s does not exist yet, will retry: %v", networkRouterName, netInfo.GetNetworkName(), err)
klog.V(4).Infof("Node %s does not have node ID, skipping: %v", node.Name, err)
klog.V(4).Infof("Network with ID %d not found, skipping", networkID)
```

**Log Queries**:
```bash
# Follow CNC reconciliation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "CNC my-cnc"

# Port, policy and route operations (requires ovnkube-controller log level 5)
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -E "router port ops|routing policy ops|static route ops"

# Track cleanup
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -i "clean"
```

### Events

The zone controller emits no Kubernetes events and writes no status. The only status on a ClusterNetworkConnect is the `Accepted` condition written by the cluster manager (reason `ResourceAllocationSucceeded` or `ResourceAllocationFailed`):

```bash
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.status.conditions}'
```

### OVN Database Inspection

Each zone has its own NBDB. Run the commands below in the `nb-ovsdb` container of the `ovnkube-node` pod on the node being inspected, for example:

```bash
kubectl exec -n ovn-kubernetes ovnkube-node-xxxxx -c nb-ovsdb -- ovn-nbctl lr-list
```

Network router names are `<network>_ovn_cluster_router` (Layer3) and `<network>_transit_router` (Layer2); `net1_ovn_cluster_router` below stands for the real network-scoped name.

**Check Connect Router**:
```bash
# List connect routers
ovn-nbctl lr-list | grep connect_router

# Show connect router details
ovn-nbctl show connect_router_my-cnc

# Check tunnel key
ovn-nbctl get Logical_Router connect_router_my-cnc options:requested-tnl-key
```

**Check Ports**:
```bash
# List connect router ports
ovn-nbctl lrp-list connect_router_my-cnc

# Show port details (peer, options, external_ids)
ovn-nbctl list Logical_Router_Port crtor-my-cnc_net1_node1

# All ports owned by a CNC
ovn-nbctl find Logical_Router_Port 'external_ids:"k8s.ovn.org/name"=my-cnc'
```

**Check Policies**:
```bash
# List policies on network router
ovn-nbctl lr-policy-list net1_ovn_cluster_router

# Show policy details (priority 9001 = NetworkConnect policies)
ovn-nbctl find Logical_Router_Policy priority=9001 'external_ids:"k8s.ovn.org/name"=my-cnc'
```

**Check Static Routes**:
```bash
# List routes on connect router
ovn-nbctl lr-route-list connect_router_my-cnc

# Routes of one connected network
ovn-nbctl find Logical_Router_Static_Route 'external_ids:"k8s.ovn.org/name"=my-cnc' external_ids:network-id=1
```

**Check Service Connectivity** (`ServiceNetwork`):
```bash
# Load balancer group of the CNC and the load balancers it holds
ovn-nbctl find Load_Balancer_Group name=cnc_svc_my-cnc

# Switches the group is attached to
ovn-nbctl --columns=name,load_balancer_group list Logical_Switch

# Partial-connectivity ACLs (ServiceNetwork without PodNetwork)
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=ClusterNetworkConnect'
```

---

## Troubleshooting

`ovn-nbctl` commands are run in the `nb-ovsdb` container of the affected node's `ovnkube-node` pod (see [OVN Database Inspection](#ovn-database-inspection)).

Annotating a CNC or a node with an arbitrary key does **not** force a reconcile in this controller: the update filters only pass the subnet/tunnel-key annotations and `spec.connectivity` (CNC), or the node subnet / node ID annotations (Node). Restarting the `ovnkube-node` pod re-runs the startup repair and a full sync.

### Scenario 1: CNC Created but No Connect Router

**Symptoms**:
- ClusterNetworkConnect CR exists
- No `connect_router_*` in OVN NBDB
- Controller log (level 4): "does not have tunnel key annotation yet, waiting for cluster manager"

**Diagnosis**:
```bash
# Is the feature enabled? The controller logs this line at startup when it is
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Starting ovnkube network connect controller"

# Check CNC annotations
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.metadata.annotations}' | jq

# Expected annotations:
# {
#   "k8s.ovn.org/network-connect-subnet": "{...}",
#   "k8s.ovn.org/connect-router-tunnel-key": "<id>"
# }

# Check the Accepted condition written by cluster manager
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.status.conditions}'

# Check cluster manager logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-xxxxx -c ovnkube-cluster-manager | grep "my-cnc"
```

**Root Cause**:
- Network connect is not enabled (requires multi-network, network segmentation and network connect flags)
- Cluster manager has not written the tunnel key annotation (not running, not leader, or allocation failed; see the `Accepted` condition)

### Scenario 2: Ports Not Created for Some Networks

**Symptoms**:
- Connect router exists
- Some networks have ports, others don't

**Diagnosis**:
```bash
# List all ports on connect router
ovn-nbctl lrp-list connect_router_my-cnc

# Check which networks are allocated (owner keys are <topology>_<network-id>)
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/network-connect-subnet}' | jq

# Check if network routers exist in this zone
ovn-nbctl lr-list | grep -E "ovn_cluster_router|transit_router"

# Check controller logs for the network
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -E "does not exist yet|not found, skipping|does not have node ID"
```

**Root Cause**:
- The network is missing from the subnet annotation: the cluster manager did not select it (check `spec.networkSelectors` and the network/namespace labels)
- Network router not yet created by the network controller in this zone; the CNC is retried
- Network not active on the node (dynamic UDN allocation): for Layer3 no ports are created for that node, for Layer2 no port pair is created in this zone
- Node has no node ID annotation yet (`k8s.ovn.org/node-id`)
- Remote node has no `k8s.ovn.org/node-chassis-id` annotation yet

### Scenario 3: Routing Policies Not Created

**Symptoms**:
- Ports exist
- No priority 9001 policies on a network router
- Pods cannot communicate across networks

**Diagnosis**:
```bash
# Check policies on network router
ovn-nbctl lr-policy-list net1_ovn_cluster_router | grep 9001

# Check for policy creation in logs (log level 5)
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "routing policy ops"

# Check connectivity types
kubectl get clusternetworkconnect my-cnc -o jsonpath='{.spec.connectivity}'
```

**Root Cause**:
- Source network not active on this node: policies are only created on locally active network routers
- CNC has only one allocated network (a policy needs a second network as destination)
- Destination network unknown to the network manager in this zone: its policy is skipped
- `spec.connectivity` contains only `ServiceNetwork`: policies exist, but ACLs on the network switches drop new pod-to-pod connections between the networks by design

### Scenario 4: Static Routes Missing for Remote Nodes

**Symptoms**:
- Pods on local node can communicate across networks
- Pods on remote nodes cannot be reached
- Connect router has no route for a remote node's subnet

**Diagnosis**:
```bash
# List all routes on connect router
ovn-nbctl lr-route-list connect_router_my-cnc

# Check which node subnets have routes
ovn-nbctl find Logical_Router_Static_Route 'external_ids:"k8s.ovn.org/name"=my-cnc'

# Check controller logs for node reconciliation (log level 5)
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Reconciling node"

# Check node annotations
kubectl get node <remote-node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}' | jq
kubectl get node <remote-node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-id}'
```

**Root Cause**:
- Remote node has no subnet for that network in `k8s.ovn.org/node-subnets`: the node is skipped until the annotation update requeues the CNCs
- Remote node has no node ID yet
- The network is not active on the remote node (dynamic UDN allocation): its port and route are intentionally absent

---

## Performance

No measured CPU, memory, latency or throughput figures for this controller are recorded in the repository. What the code fixes:

### NBDB Transaction Pattern

- **CNC sync**: one transaction per desired network (ACL attachment, ports, policies, routes, LBG ops together), one for ports/routes of deleted nodes, one per removed network
- **Connect router, address set and LBG creation**: separate direct writes before the per-network loop
- **CNC delete**: service LBG cleanup, partial-connectivity cleanup, one transaction for network router ports and policies, then the connect router delete
- **Node event**: every CNC is requeued and fully re-synced (all operations are idempotent create-or-update)

### Scalability

| Factor | Behaviour |
|--------|-----------|
| Networks per CNC | Each locally active network router gets (N-1) policies per IP family, so the total grows quadratically; the code comment expects a CNC to connect a small number of networks (around 10) |
| Nodes | Layer3 ports and routes grow linearly with nodes on which the network is active |
| Node churn | Each processed node event requeues all CNCs; the CNC queue deduplicates keys and has a single worker |
| Tunnel keys | OVN allows 32K (2^15) tunnel keys per router, which is why a connect CIDR larger than /16 cannot be fully used |
| `networkPrefix` | `maxNodes = 2^(bits - networkPrefix)`, capped at 5000 |

---

## Interconnect Mode Specifics

### Database Scope

**NBDB**: **Per-Zone** (local standalone database)

```
Zone 1 (node1):
  ├─ connect_router_my-cnc (with requested-tnl-key)
  ├─ Ports: crtor-* (every node on which the network is active; remote ones have requested-chassis)
  ├─ Ports: rtocr-* (node1 only)
  ├─ Policies: on network routers of networks active on node1
  └─ Routes: to the subnets of every node on which the network is active

Zone 2 (node2):
  ├─ connect_router_my-cnc (same tunnel key)
  ├─ Ports: crtor-* (same set, node2's is the local one)
  ├─ Ports: rtocr-* (node2 only)
  ├─ Policies: on network routers of networks active on node2
  └─ Routes: same set
```

- Each zone has its own NBDB with its own copy of the connect-router
- The connect-router tunnel key comes from the CNC annotation, so it is identical in every zone
- Port tunnel keys are computed from the allocated subnet and node ID, so they are identical in every zone
- Policies are per-zone (only for locally active networks)

### NBDB Operations

The objects written per zone are the ones described under [Patch Ports](#2-patch-ports-router-to-router-links), [Routing Policies](#3-routing-policies-network-router) and [Static Routes](#4-static-routes-connect-router). All router port writes go through `createRouterPortOps`:

```go
func (c *Controller) createRouterPortOps(ops []ovsdb.Operation, routerName, portName string, ipNets []*net.IPNet, peerPortName string,
    cncName string, networkID, nodeID, tunnelKey int, remoteChassisName string) ([]ovsdb.Operation, error) {
    // ...
    port := &nbdb.LogicalRouterPort{
        Name:        portName,
        MAC:         util.IPAddrToHWAddr(ipNets[0].IP).String(),
        Networks:    util.IPNetsToStringSlice(ipNets),
        ExternalIDs: dbIndexes.GetExternalIDs(),
    }
    if peerPortName != "" {
        port.Peer = &peerPortName
    }
    options := map[string]string{}
    if tunnelKey != 0 {
        options[libovsdbops.RequestedTnlKey] = strconv.Itoa(tunnelKey)
    }
    if remoteChassisName != "" {
        options[libovsdbops.RequestedChassis] = remoteChassisName
    }
    // ...
    ops, err = libovsdbops.CreateOrUpdateLogicalRouterPortOps(c.nbClient, ops, router, port, nil)
    // ...
}
```

A connect-router port with `requested-chassis` and no peer becomes a `remote` port binding in this zone's SBDB; traffic sent to it is tunnelled to the chassis of the remote node, where that zone's controller has created the same port as the local half of a peered pair.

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

**Local-Active Networks** (in `syncNetworkConnections`):
```go
localActive := c.localZoneNode != nil && c.networkManager.NodeHasNetwork(c.localZoneNode.Name, netInfo.GetNetworkName())
```

What `localActive` gates:
- **Network router check**: only for locally active networks does the controller require the network router to exist in NBDB before building ops
- **Partial-connectivity ACLs**: attached to the network's switch only when it exists locally
- **Routing policies**: created only on locally active network routers
- **Layer2 port pair and route**: created when locally active, deleted from this zone otherwise
- **LBG attachment**: the LBG is attached to the network's switch only when locally active

Layer3 ports and routes are decided per node with `NodeHasNetwork(node.Name, networkName)`, not with `localActive`.

---

## Code-Level Details

### Data Structures

**Controller** (comments shortened):
```go
type Controller struct {
    // zone is the name of the zone that this controller manages
    zone string
    nbClient libovsdbclient.Client
    wf *factory.WatchFactory

    cncLister     networkconnectlisters.ClusterNetworkConnectLister
    nodeLister    corev1listers.NodeLister
    nadLister     nadlisters.NetworkAttachmentDefinitionLister
    serviceLister corev1listers.ServiceLister

    networkManager networkmanager.Interface
    addressSetFactory addressset.AddressSetFactory

    cncController controllerutil.Controller
    nodeController controllerutil.Controller
    nadReconciler   networkmanager.NADReconciler
    nadReconcilerID uint64
    serviceController controllerutil.Controller
    networkRefQueue controllerutil.Reconciler
    networkRefReconciler   networkmanager.NetworkRefReconciler
    networkRefReconcilerID uint64

    // Single global lock protecting all controller state
    sync.RWMutex

    // cncCache holds the state for each CNC keyed by CNC name
    cncCache map[string]*networkConnectState
    // cncNetworkIDs tracks desired owner network IDs from each CNC's subnet annotation.
    cncNetworkIDs map[string]sets.Set[int]
    // cncsByNetworkID indexes CNCs by desired owner network ID for targeted requeues.
    cncsByNetworkID map[int]sets.Set[string]

    // localZoneNode is the node in this controller's zone.
    // We only support 1 node per zone for this feature.
    localZoneNode *corev1.Node
}
```

**networkConnectState**:
```go
type networkConnectState struct {
    name string
    // tunnelID for the connect router
    tunnelID int
    // owner keys (e.g., "layer3_1", "layer2_2") for networks connected by this CNC
    connectedNetworks sets.Set[string]
    // whether ServiceNetwork connectivity was programmed (used for cleanup)
    serviceNetworkConnectEnabled bool
    // whether PodNetwork connectivity was enabled (used to detect partial connectivity)
    podNetworkConnectEnabled bool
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
func (c *Controller) ensureConnectRouter(cnc *networkconnectv1.ClusterNetworkConnect, tunnelID int) error
```
- **Purpose**: Create or update connect router with tunnel key and the default COPP
- **Called**: From `syncCNC` while the cached tunnel ID is 0
- **Idempotent**: Yes (`CreateOrUpdateLogicalRouter`)

**syncNetworkConnections**:
```go
func (c *Controller) syncNetworkConnections(cnc *networkconnectv1.ClusterNetworkConnect, allocatedSubnets map[string][]*net.IPNet) error
```
- **Purpose**: Ensure ACLs, ports, policies, routes and LBG membership for all connected networks; clean up removed nodes and networks
- **Called**: Every CNC reconciliation
- **Transactions**: One per network + one for node cleanup + one per removed network

**ensureConnectPortsOps**:
```go
func (c *Controller) ensureConnectPortsOps(ops []ovsdb.Operation, cnc *networkconnectv1.ClusterNetworkConnect, netInfo util.NetInfo,
    subnets []*net.IPNet, nodes []*corev1.Node, localActive bool) ([]ovsdb.Operation, error)
```
- **Layer3**: per node: local full pair, remote connect-router port only, delete when the network is not active on the node
- **Layer2**: one pair to the transit router when locally active, delete otherwise
- **Returns**: Accumulated ops (caller transacts)

**ensureRoutingPoliciesOps**:
```go
func (c *Controller) ensureRoutingPoliciesOps(ops []ovsdb.Operation, cncName string, srcNetwork util.NetInfo,
    allocatedSubnets map[string][]*net.IPNet) ([]ovsdb.Operation, error)
```
- **Purpose**: For each other network in the annotation, a reroute policy on the source network router
- **Match**: `inport == "<router-to-switch port>" && ip4.dst == <dst-subnet>`
- **Nexthop**: Connect-router port IP

**ensureStaticRoutesOps**:
```go
func (c *Controller) ensureStaticRoutesOps(ops []ovsdb.Operation, cnc *networkconnectv1.ClusterNetworkConnect,
    netInfo util.NetInfo, subnets []*net.IPNet, nodes []*corev1.Node, localActive bool) ([]ovsdb.Operation, error)
```
- **Layer3**: One route per node subnet (from the node subnet annotation) for nodes on which the network is active
- **Layer2**: One route per network subnet when locally active
- **Nexthop**: Network router port IP

**ensureLoadBalancerGroupOps**:
```go
func (c *Controller) ensureLoadBalancerGroupOps(ops []ovsdb.Operation,
    lbg *nbdb.LoadBalancerGroup, netInfo util.NetInfo, localActive bool) ([]ovsdb.Operation, error)
```
- **Purpose**: Add the network's ClusterIP load balancers (service LBs of that network whose name ends in `_cluster`) to the CNC's LBG and attach the LBG to the network's switch when locally active
- **Validation**: Returns an error (after building the ops) when fewer LBs are found than the ClusterIP services of the network's namespaces require, so the CNC is retried

**preparePartialConnectivityACLs** / **ensurePartialConnectivityACLsOps**:
```go
func (c *Controller) preparePartialConnectivityACLs(cncName string, allocatedSubnets map[string][]*net.IPNet) (*partialConnectivityState, error)
```
- **When**: `ServiceNetwork` without `PodNetwork`
- **Address set**: pod subnets of all connected networks
- **ACLs** (all `from-lport`, attached to the network switches): `pass` to the service CIDRs at priority 500 (`NetworkConnectPassServiceTrafficPriority`), `pass` to the network's own subnets at 475 (`NetworkConnectPassSameNetworkPriority`), `drop` of new connections (`ct.new`) to the address set at 450 (`NetworkConnectDropPodTrafficPriority`)

**GetTunnelKey**:
```go
func GetTunnelKey(connectSubnets []networkconnectv1.ConnectSubnet, allocatedSubnets []*net.IPNet, topologyType string, nodeID int) (int, error)
```
- **Layer3**: `networkIndex × maxNodes + nodeID + 1`
- **Layer2**: `networkIndex × maxNodes + subIndex + 1`
- **Deterministic**: Same inputs → same tunnel key across zones

**GetP2PAddresses**:
```go
func GetP2PAddresses(subnets []*net.IPNet, nodeID int) (*connectPortPairInfo, error)
```
- **Purpose**: Calculate /31 or /127 P2P subnet for router link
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
    if util.NetworkConnectSubnetAnnotationChanged(oldObj, newObj) || util.NetworkConnectTunnelKeyAnnotationsChanged(oldObj, newObj) {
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

    // Process if node subnet annotation changed (affects static routes)
    if util.NodeSubnetAnnotationChanged(oldObj, newObj) {
        return true
    }

    // Process if node ID annotation changed (only when it is set for the first time)
    return util.NodeIDAnnotationChanged(oldObj, newObj) && oldObj.Annotations[util.OvnNodeID] == ""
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
    - ServiceNetwork

status:
  conditions:
    - type: Accepted
      status: "True"
      lastTransitionTime: "2026-04-17T10:00:00Z"
      reason: ResourceAllocationSucceeded
      message: "All validation checks passed successfully"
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
| `spec.connectivity` | []ConnectivityType | Yes | 1 or 2 of `PodNetwork`, `ServiceNetwork`, no duplicates |
| `status.status` | enum | No | `Success` or `Failure`; the controllers in this repository do not set it |
| `status.conditions` | []Condition | No | `Accepted` condition written by the cluster manager |

**Validation Rules** (CEL markers in `types.go`, summarized):

| Scope | Rule |
|-------|------|
| `spec` | Only `ClusterUserDefinedNetworks` or `PrimaryUserDefinedNetworks` selectors can be used |
| `spec.connectSubnets` | 1 to 2 items; immutable (`self == oldSelf`); when 2 CIDRs are set they must be from different IP families |
| `spec.connectSubnets` (dual-stack) | `(32 - ipv4NetworkPrefix)` must equal `(128 - ipv6NetworkPrefix)` |
| `cidr` | Must be a valid, masked network address |
| `networkPrefix` | 1 to 127; must be longer than the CIDR prefix length; must be < 32 for an IPv4 CIDR |
| `spec.connectivity` | 1 to 2 items, no duplicates |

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

- **[Network Connect Cluster Controller](../cluster-manager/networkconnect-cluster.md)** (Tier 1): Allocates connect subnets and tunnel IDs, writes the `Accepted` condition
- **Default Network Controller** (Tier 2): Creates and starts this controller; the default network itself cannot be selected by a CNC
- **User Defined Network Controllers** (Tier 2): Create the Layer3 cluster routers and Layer2 transit routers that the connect-router links to
- **Services Controller** (Tier 2): Creates the per-network `*_cluster` load balancers that are added to the CNC's load balancer group

### Architecture Documents

- [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)
- [C2: Container Diagram](../../architecture/c4/container.md)
- [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

- [OVN Logical Routers](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_TABLE)
- [OVN Routing Policies](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_Policy_TABLE)
- [OVN Static Routes](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_Static_Route_TABLE)
- [OVN Tunnel Keys](https://www.ovn.org/support/dist-docs/ovn-architecture.7.html#Tunnel_Encapsulations)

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

<!-- code-validated: d1130b92a 2026-12-02 -->
