# C3: OVN Controller Component Diagram

> **Level**: Component (C3) - the zone controllers inside the `ovnkube-controller` container

"OVN controller" on this page means the zone-level half of `ovnkube-controller`: the Go code
under `go-controller/pkg/ovn/` that translates Kubernetes objects into rows of the zone's OVN
Northbound database. It is not the native `ovn-controller` daemon, which is a separate
container in the same pod (see [C2](../container.md)).

In the default deployment `ovnkube-controller` runs once per node in the `ovnkube-node` pod
and each node is a zone, so every zone controller owns the databases of exactly one node. The
same process also runs the node-level controllers described in [C3: Node](node.md).

Each controller has its own page under
[Controllers](../../../controllers/index.md#zone-level-controllers-ovnkube-controller). This page
shows how they are wired together.

---

## Component Diagram

```mermaid
graph TB
    K8sAPI[Kubernetes API server]
    NBDB[(Local NB database)]
    SBDB[(Local SB database)]

    subgraph "ovnkube-controller: zone controllers"
        CM[ControllerManager<br/>process wiring]
        WF[Watch factory]
        NetMgr[Network manager]
        NodeCtrl[Node controller]

        subgraph "Default network controller"
            Topo[Topology<br/>cluster router, join switch,<br/>node switch, gateway router]
            Pods[Pod handling<br/>IPAM, logical switch ports]
            ZoneIC[Zone interconnect handler<br/>and zone chassis handler]
            NP[NetworkPolicy and multicast]
            Feature[Feature controllers<br/>see table below]
        end

        UDNCtrl[Layer3, Layer2 and Localnet<br/>network controllers<br/>one per user-defined network]
        EIP[EgressIP zone controller<br/>shared by all networks]
        RouteImport[Route import controller]
    end

    K8sAPI -.->|List and watch| WF
    CM --> NetMgr
    NetMgr -->|start and stop| UDNCtrl
    WF --> NodeCtrl
    NodeCtrl --> Topo
    NodeCtrl --> UDNCtrl
    Topo --> NBDB
    Pods --> NBDB
    Pods -->|k8s.ovn.org/pod-networks| K8sAPI
    NP --> NBDB
    Feature --> NBDB
    UDNCtrl --> NBDB
    EIP --> NBDB
    RouteImport --> NBDB
    ZoneIC --> NBDB
    ZoneIC -->|Chassis| SBDB
```

---

## Process Wiring

`ControllerManager` (`go-controller/pkg/controllermanager/controller_manager.go`) is created
for `--init-ovnkube-controller`. `ControllerManager.Start()`:

1. starts the watch factory,
2. creates the EgressIP zone controller (`ovn.NewEIPController()`), which is shared by the
   default network and every user-defined network,
3. creates the default network controller (`ovn.NewDefaultNetworkController()`),
4. starts the shared node controller and the network manager, which creates one
   `Layer3UserDefinedNetworkController`, `Layer2UserDefinedNetworkController` or
   `LocalnetUserDefinedNetworkController` per user-defined network through
   `ControllerManager.NewNetworkController()`,
5. starts the route import manager when route advertisements are enabled,
6. starts the default network controller. The network manager is started first so that
   NetworkAttachmentDefinition state is available to it.

### Database clients

The zone controllers reach the local databases through libovsdb clients created by
`NewNBClient()` and `NewSBClient()` in `go-controller/pkg/libovsdb/libovsdb.go`. Table
operations live in `go-controller/pkg/libovsdb/ops/` and the generated models in
`go-controller/pkg/nbdb/` and `go-controller/pkg/sbdb/`. In the default deployment both
databases are reached over Unix sockets.

Almost everything is written to the Northbound database. The Southbound database is read
(for example port bindings, to learn when a pod's port is up) and written for `Chassis` rows
of remote nodes.

### Shared helpers

| Helper | Code | Used for |
|--------|------|----------|
| Watch factory | `go-controller/pkg/factory/factory.go` | Shared informers and handler registration |
| Retry framework | `go-controller/pkg/retry/` | Add, update and delete handling with retries for the resource types the network controllers watch directly |
| Address sets | `go-controller/pkg/ovn/address_set/` | `Address_Set` rows used by policies, EgressFirewall, EgressIP and others |
| Logical switch manager | `go-controller/pkg/ovn/logical_switch_manager/` | Per-switch subnets and pod IP allocation |
| Gateway topology factory | `go-controller/pkg/ovn/topology/topologyfactory.go` | Cluster router, transit router and join switch constructors |
| Gateway manager | `go-controller/pkg/ovn/gateway.go` | Per-node gateway router, its ports, routes and NAT |
| External ID syncers | `go-controller/pkg/ovn/external_ids_syncer/` | One-time migration of `external_ids` on logical router policies and NAT rows at startup |
| DNS name resolver | `go-controller/pkg/ovn/dns_name_resolver/` | Address sets for EgressFirewall DNS names, either resolved locally or read from DNSNameResolver objects |

---

## Default Network Controller

`DefaultNetworkController` (`go-controller/pkg/ovn/default_network_controller.go`) owns the
default network of the zone. See
[Default Network Controller](../../../controllers/ovn-controller/default-network-controller.md).

### Topology

`init()` creates the three load balancer groups and calls `SetupMaster()`
(`go-controller/pkg/ovn/master.go`), which builds the per-network objects:

- the cluster router `ovn_cluster_router`,
- the join switch `join`, which connects gateway routers to the cluster router.

For the local node the node handlers then create the node switch `<node-name>` and the
gateway router `GR_<node-name>`. Both gateway modes use one gateway router per node; see
[Topology](../../../design/topology.md) and [Gateway Modes](../../../design/gateway-modes.md).

### Zone interconnect

Two handlers in `go-controller/pkg/ovn/zone_interconnect/` connect the zone to the rest of
the cluster:

- `ZoneInterconnectHandler` (`zone_ic_handler.go`) maintains the transit switch
  `transit_switch`. `AddLocalZoneNode()` connects the local cluster router to it.
  `AddRemoteZoneNode()` adds a remote port for a node in another zone and static routes on
  the cluster router towards that node's subnets, using the node ID, transit switch address
  and subnets from the node's annotations.
- `ZoneChassisHandler` (`chassis_handler.go`) writes the Southbound `Chassis` row of each
  remote node, marked with `other_config:is-remote=true`, so that OVN builds a tunnel to it.

This is what replaces the `ovn-ic` daemon of a native OVN interconnect deployment. Nothing is
exchanged between zones except what is published on Node objects.

### Pods

Pod handling is driven by the Pod watch, not by CNI requests. For a pod scheduled to a node
of this zone, `addLogicalPortToNetwork()` in
`go-controller/pkg/ovn/base_network_controller_pods.go`:

1. allocates addresses from the node switch subnet and writes them, with the MAC address
   and gateways, to the pod's `k8s.ovn.org/pod-networks` annotation (`allocatePodAnnotation()`),
2. creates the `Logical_Switch_Port` named `<namespace>_<pod-name>` on the node switch with
   those addresses.

The CNI server in the node half of the process waits for that annotation before it plumbs the
interface. See [Pod Creation Workflow](../../../design/pod-creation-workflow.md).

### NetworkPolicy and multicast

Both are methods of the base network controller, not standalone controllers:
`go-controller/pkg/ovn/base_network_controller_policy.go` (see
[Network Policy Controller](../../../controllers/ovn-controller/networkpolicy-controller.md)) and
`go-controller/pkg/ovn/base_network_controller_multicast.go` (see
[Multicast](../../../features/multicast.md)).

---

## Controllers

Started by the default network controller unless noted. The right-hand column names the
feature switch checked in the code.

| Controller | Started when | Northbound objects |
|------------|--------------|--------------------|
| [Services](../../../controllers/ovn-controller/services-controller.md) | Always | `Load_Balancer`, membership in `Load_Balancer_Group`; see [C4: Service Load Balancing](../code/service-load-balancing.md) |
| [Network Policy](../../../controllers/ovn-controller/networkpolicy-controller.md) | Always | `ACL`, `Port_Group`, `Address_Set` |
| [Admin Network Policy](../../../controllers/ovn-controller/adminnetworkpolicy-controller.md) | `EnableAdminNetworkPolicy` | `ACL`, `Port_Group`, `Address_Set` |
| [Egress Firewall](../../../controllers/ovn-controller/egressfirewall-controller.md) | `EnableEgressFirewall` | `ACL`, `Address_Set` |
| [EgressIP Zone](../../../controllers/ovn-controller/egressip-zone-controller.md) | `EnableEgressIP`; created by `ControllerManager` | `Logical_Router_Policy`, `NAT`; see [C4: EgressIP Allocation](../code/egressip-allocation.md) |
| [EgressService Zone](../../../controllers/ovn-controller/egressservice-zone-controller.md) | `EnableEgressService` | `Logical_Router_Policy` |
| [EgressQoS](../../../controllers/ovn-controller/egressqos-controller.md) | `EnableEgressQoS` | `QoS`, `Address_Set` |
| [Network QoS](../../../controllers/ovn-controller/networkqos-controller.md) | `EnableNetworkQoS` | `QoS` |
| [APB Route Master](../../../controllers/ovn-controller/apbroute-master-controller.md) | Created always, run with `EnableMultiExternalGateway` | Routes for AdminPolicyBasedExternalRoute |
| [Network Connect](../../../controllers/ovn-controller/networkconnect-controller.md) | Network connect enabled | Connect router, policies and routes |
| [Unidling](../../../controllers/ovn-controller/unidling-controller.md) | `config.Kubernetes.OVNEmptyLbEvents` | None; turns OVN empty load balancer events into Kubernetes events |
| [UDN Enabled Services](../../../controllers/ovn-controller/udnenabledsvc-controller.md) | Network segmentation enabled; started by `ControllerManager` | `Address_Set` of default network services reachable from user-defined networks |
| [Route Import](../../../controllers/ovn-controller/routeimport-controller.md) | Route advertisements enabled; started by `ControllerManager` | Static routes on gateway routers |
| [UplinkState](../../../controllers/ovn-controller/uplinkstate-controller.md) | Uplink enabled | None directly; triggers gateway and route import reconciliation |
| [Layer3](../../../controllers/ovn-controller/udn-layer3-network-controller.md), [Layer2](../../../controllers/ovn-controller/udn-layer2-network-controller.md), [Localnet](../../../controllers/ovn-controller/udn-localnet-network-controller.md) network controllers | One per user-defined network, created by the network manager | The network's own switches, routers and ports |

The registry in [Controllers](../../../controllers/index.md) is checked against the code and is
the place to look for the current list.

---

## Data Flows

### Pod creation

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant Zone as Zone controller<br/>(pod handling)
    participant NB as Local NB database
    participant CNI as CNI server<br/>(node half, same process)
    participant RT as Container runtime

    K8s->>Zone: Pod scheduled to this node
    Zone->>Zone: Allocate IPs from the node switch subnet
    Zone->>K8s: Annotate pod: k8s.ovn.org/pod-networks
    Zone->>NB: Create Logical_Switch_Port <namespace>_<pod-name>
    RT->>CNI: CNI ADD
    CNI->>CNI: Wait for the annotation, plumb the interface
    CNI-->>RT: Result
```

### NetworkPolicy

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant NP as NetworkPolicy handling<br/>(every zone)
    participant NB as Local NB database

    K8s->>NP: NetworkPolicy added
    NP->>NB: Port_Group for the policy, ACLs on it,<br/>Address_Sets for peers
    K8s->>NP: Pod events
    NP->>NB: Add local pods' ports to the Port_Group,<br/>update Address_Sets
```

Every zone programs the policy, but only the ports of its own pods join the port group.
Peer address sets hold addresses of pods in any zone. Details:
[Network Policy Controller](../../../controllers/ovn-controller/networkpolicy-controller.md).

### Services

See [C4: Service Load Balancing](../code/service-load-balancing.md).

---

## References

- **Parent**: [C2: Container Diagram](../container.md)
- **Related**: [C3: Cluster Manager](cluster-manager.md), [C3: Node](node.md)
- [Controllers](../../../controllers/index.md)
- [OVN-Kubernetes Architecture](../../../design/architecture.md), [Topology](../../../design/topology.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
