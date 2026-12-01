# C3: Cluster Manager Component Diagram

> **Level**: Component (C3) - inside the `ovnkube-cluster-manager` container

`ovnkube-cluster-manager` is the only cluster-wide OVN-Kubernetes controller process. It runs
in the `ovnkube-control-plane` Deployment on control plane nodes, behind leader election, and
handles everything that must be decided once for the whole cluster: which subnet a node gets,
which node hosts an egress IP, which tunnel key a network uses. It only talks to the
Kubernetes API and never connects to an OVN database.

Everything it starts is wired up in `NewClusterManager()` and `ClusterManager.Start()` in
`go-controller/pkg/clustermanager/clustermanager.go`. Each controller has its own page under
[Controllers](../../../controllers/index.md#cluster-level-controllers-ovnkube-cluster-manager);
this page shows how they fit together.

---

## Component Diagram

```mermaid
graph TB
    K8sAPI[Kubernetes API server]

    subgraph "ovnkube-cluster-manager"
        Leader[Leader election<br/>Lease ovn-kubernetes-master]
        WF[Watch factory<br/>shared informers]
        NodeCtrl[Node controller<br/>one reconcile per network]
        NetMgr[Network manager<br/>NAD controller]
        StatusMgr[Status manager<br/>per-zone status consolidation]

        subgraph "Always started"
            DefaultNet[Default network cluster controller<br/>node subnets]
            NodeAlloc[Node allocation controller<br/>node ID, transit switch address]
        end

        subgraph "Per user-defined network"
            UDNNet[networkClusterController<br/>one instance per network]
        end

        subgraph "Feature controllers"
            EIP[EgressIP cluster]
            ESvc[EgressService cluster]
            UDN[User defined network]
            EPSMirror[EndpointSlice mirror]
            DNS[DNS name resolver]
            CNC[Network connect cluster]
            RA[Route advertisements]
            MBGP[Managed BGP]
            NoOv[No-overlay]
            VTEP[VTEP]
            Uplink[Uplink cluster]
        end
    end

    K8sAPI -.->|Lease| Leader
    K8sAPI -.->|List and watch| WF
    WF --> NodeCtrl
    NodeCtrl --> DefaultNet
    NodeCtrl --> UDNNet
    WF --> NodeAlloc
    WF --> NetMgr
    NetMgr -->|start and stop| UDNNet
    UDN -->|NetworkAttachmentDefinition| K8sAPI
    DefaultNet -->|Node annotations| K8sAPI
    NodeAlloc -->|Node annotations| K8sAPI
    UDNNet -->|Node annotations| K8sAPI
    StatusMgr -->|CRD status| K8sAPI
    EIP -->|EgressIP status,<br/>CloudPrivateIPConfig| K8sAPI
    RA -->|FRRConfiguration| K8sAPI
```

Feature controllers that only read and write their own objects are drawn without arrows.

---

## Core Infrastructure

### Leader election

Leader election is set up in `go-controller/cmd/ovnkube/ovnkube.go` with client-go's
`leaderelection` package:

- Lock: a Lease (`resourcelock.LeasesResourceLock`) named `ovn-kubernetes-master` in
  `config.Kubernetes.OVNConfigNamespace`
- Timings: the `ClusterMgrHA` configuration (`cluster-manager-ha-election-lease-duration`,
  `cluster-manager-ha-election-renew-deadline`, `cluster-manager-ha-election-retry-period`),
  defaulting to 137, 107 and 26 seconds in `go-controller/pkg/config/config.go`

The cluster manager is started from the `OnStartedLeading` callback, so only the instance
that holds the lease runs it.

### Watch factory

`go-controller/pkg/factory/factory.go` provides the shared informers. Which informers exist
depends on the enabled features; the controllers below register their handlers on it.

### Node controller

`go-controller/pkg/controllers/node/` is a single Node watcher that fans each node event out
to one reconcile per registered network, so that a cluster with many networks does not run one
Node handler per network. The default network cluster controller and every per-network
controller register with it. See [Node Controller](../../../controllers/ovn-controller/node-controller.md).

### Network manager

`go-controller/pkg/networkmanager/` turns NetworkAttachmentDefinitions into network
configurations. When multi-network support is enabled, `networkmanager.NewForCluster()` gives
the cluster manager a NAD controller that calls back into
`ClusterManager.NewNetworkController()` for each network, which creates a
`networkClusterController` through the `userDefinedNetworkClusterManager`
(`go-controller/pkg/clustermanager/user_defined_network_cluster_manager.go`). The tunnel key
allocator created in `NewClusterManager()` is shared between it and the network connect
controller. See
[NAD Controller](../../../controllers/networkmanager/nad-controller.md) and
[Network Controller](../../../controllers/networkmanager/network-controller.md).

### Status manager

`go-controller/pkg/clustermanager/status_manager/` consolidates status that zones report
separately into the status of the object. It has one manager per enabled resource type:
AdminPolicyBasedExternalRoute, EgressFirewall, EgressQoS, NetworkQoS, and
AdminNetworkPolicy / BaselineAdminNetworkPolicy. A zone tracker
(`go-controller/pkg/clustermanager/status_manager/zone_tracker/`) follows the set of zones so
that results from zones that no longer exist are dropped.

---

## Controllers

| Controller | Started when | What it decides |
|------------|--------------|-----------------|
| [Default Network Cluster](../../../controllers/cluster-manager/default-network-cluster.md) | Always | Host subnet of each node for the default network, written to `k8s.ovn.org/node-subnets`; hybrid overlay subnet when hybrid overlay is enabled |
| [Zone Cluster (node allocation)](../../../controllers/cluster-manager/zone-cluster.md) | Always | Node ID (`k8s.ovn.org/node-id`) and the transit switch port address derived from it (`k8s.ovn.org/node-transit-switch-port-ifaddr`) |
| Per-network `networkClusterController` | Multi-network enabled, one per network | The same node-level allocation for a user-defined network; for topologies whose subnet spans nodes it allocates pod addresses as well. Same type as the default network cluster controller. |
| [EgressIP Cluster](../../../controllers/cluster-manager/egressip-cluster.md) | EgressIP enabled | Which node hosts each egress IP; node reachability checks. See [C4: EgressIP Allocation](../code/egressip-allocation.md) |
| [EgressService Cluster](../../../controllers/cluster-manager/egressservice-cluster.md) | EgressService enabled | Which node an EgressService egresses from. It is handed the same reachability check the EgressIP controller uses. |
| [User Defined Network](../../../controllers/cluster-manager/userdefinednetwork-cluster.md) | Network segmentation enabled | Renders UserDefinedNetwork and ClusterUserDefinedNetwork objects into NetworkAttachmentDefinitions and reports their status |
| [EndpointSlice Mirror](../../../controllers/cluster-manager/endpointslicemirror-cluster.md) | Network segmentation enabled | Mirrored EndpointSlices that carry primary user-defined network addresses |
| [DNS Name Resolver](../../../controllers/cluster-manager/dnsnameresolver-cluster.md) | DNS name resolver enabled | DNSNameResolver objects for the DNS names used in EgressFirewall rules. It does not resolve names itself. |
| [Network Connect Cluster](../../../controllers/cluster-manager/networkconnect-cluster.md) | Network connect enabled | Subnets and tunnel keys for ClusterNetworkConnect |
| [Route Advertisements](../../../controllers/cluster-manager/routeadvertisements-cluster.md) | Route advertisements enabled | FRRConfiguration objects generated from RouteAdvertisements |
| [Managed BGP](../../../controllers/cluster-manager/managedbgp-cluster.md) | Route advertisements enabled and a managed FRR namespace configured | Base FRRConfiguration and managed RouteAdvertisements |
| [No-Overlay](../../../controllers/cluster-manager/nooverlay-cluster.md) | Route advertisements enabled and the default network transport is no-overlay | Checks that the default network is advertised and reports events |
| [VTEP](../../../controllers/cluster-manager/vtep-cluster.md) | EVPN enabled | VTEP validation and status |
| [Uplink Cluster](../../../controllers/cluster-manager/uplink-cluster.md) | Uplink enabled | Uplink and ClusterUserDefinedNetwork uplink conditions |

When empty load balancer events are enabled (`config.Kubernetes.OVNEmptyLbEvents`),
`NewClusterManager()` also creates the unidled-at annotation controller from
`go-controller/pkg/ovn/controller/unidling/`; see
[Unidling Controller](../../../controllers/ovn-controller/unidling-controller.md).

The registry in [Controllers](../../../controllers/index.md) is checked against the code and is
the place to look for the current list.

---

## Data Flows

### Node registration

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant Net as Default network<br/>cluster controller
    participant Alloc as Node allocation<br/>controller
    participant Zones as ovnkube-controller<br/>(every zone)

    K8s->>Net: Node added
    Net->>Net: Allocate host subnet from the cluster subnets
    Net->>K8s: Annotate node: k8s.ovn.org/node-subnets
    K8s->>Alloc: Node added
    Alloc->>Alloc: Allocate node ID, derive transit switch address
    Alloc->>K8s: Annotate node: k8s.ovn.org/node-id,<br/>k8s.ovn.org/node-transit-switch-port-ifaddr
    K8s->>Zones: Node updated
    Zones->>Zones: Local zone: build the node's topology<br/>Other zones: add it as a remote node
```

The two controllers work independently; neither waits for the other. Allocations survive a
restart because both re-read the annotations of existing nodes when they sync.

### EgressIP assignment

The cluster manager chooses the node and writes it to the EgressIP status; the zone
controllers react to the status. The functions involved are walked through in
[C4: EgressIP Allocation](../code/egressip-allocation.md).

### User-defined network creation

```mermaid
sequenceDiagram
    participant User
    participant K8s as Kubernetes API
    participant UDN as User defined network<br/>controller
    participant NM as Network manager<br/>(NAD controller)
    participant NCC as networkClusterController<br/>(new instance)

    User->>K8s: Create UserDefinedNetwork
    K8s->>UDN: UDN added
    UDN->>K8s: Create NetworkAttachmentDefinition
    K8s->>NM: NAD added
    NM->>NCC: Create and start controller for the network
    NCC->>K8s: Per-node annotations for the network
    NCC-->>UDN: Network status (subsystem condition)
    UDN->>K8s: Update UDN status
```

The user defined network controller and the network manager are only coupled through the
NetworkAttachmentDefinition. A NAD written by hand for a secondary network takes the same
path from the third step on.

---

## Metrics

Cluster manager metrics use the `ovnkube_clustermanager_` prefix and are defined in
`go-controller/pkg/metrics/cluster_manager.go`. `dist/images/ovnkube.sh` binds the endpoint
to port 9411.

| Metric | Description |
|--------|-------------|
| `ovnkube_clustermanager_leader` | 1 on the instance that holds the lease |
| `ovnkube_clustermanager_num_v4_host_subnets`, `ovnkube_clustermanager_num_v6_host_subnets` | Host subnets the cluster subnets can provide |
| `ovnkube_clustermanager_allocated_v4_host_subnets`, `ovnkube_clustermanager_allocated_v6_host_subnets` | Host subnets allocated to nodes |
| `ovnkube_clustermanager_num_egress_ips` | Number of defined egress IP addresses |
| `ovnkube_clustermanager_egress_ips_node_unreachable_total` | Times assigned egress IPs were unreachable |
| `ovnkube_clustermanager_egress_ips_rebalance_total` | Times assigned egress IPs had to move to a different node |
| `ovnkube_clustermanager_user_defined_networks`, `ovnkube_clustermanager_cluster_user_defined_networks` | UserDefinedNetwork and ClusterUserDefinedNetwork objects |

The full list is in [ovnkube-control-plane metrics](../../../observability/metrics/ovnkube-control-plane.md).

---

## References

- **Parent**: [C2: Container Diagram](../container.md)
- **Related**: [C3: OVN Controller](ovn-controller.md), [C3: Node](node.md)
- [Controllers](../../../controllers/index.md)
- [OVN-Kubernetes Architecture](../../../design/architecture.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
