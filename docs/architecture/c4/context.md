# C1: System Context Diagram

> **Level**: Context (C1) - OVN-Kubernetes and the systems it talks to

This page places OVN-Kubernetes among the systems around it. The authoritative description of
the components is [OVN-Kubernetes Architecture](../../design/architecture.md); this page only
adds the C4 view and links to it.

OVN-Kubernetes runs in interconnect mode: a small cluster-wide control plane
(`ovnkube-cluster-manager`) and, on every node, a complete OVN stack (zone controller, OVN
databases, `ovn-northd`, `ovn-controller`) on top of Open vSwitch. Each node is its own OVN
zone in the default deployment.

---

## System Context Diagram

```mermaid
graph TB
    Admin[Cluster administrator]
    AppDev[Application developer]

    subgraph "Kubernetes"
        K8sAPI[Kubernetes API server]
        Runtime[Kubelet and container runtime<br/>on every node]
    end

    subgraph "OVN-Kubernetes"
        ClusterMgr[ovnkube-cluster-manager<br/>one active instance per cluster]
        Identity[ovnkube-identity<br/>admission webhooks]
        ZoneCtrl[ovnkube-controller<br/>one per node]
        LocalOVN[OVN NB and SB databases,<br/>ovn-northd, ovn-controller<br/>one set per node]
        OVS[Open vSwitch<br/>one per node]
    end

    subgraph "Optional integrations"
        Multus[Multus<br/>NetworkAttachmentDefinition]
        FRR[frr-k8s and FRR<br/>BGP and EVPN]
        CNCC[cloud-network-config-controller<br/>CloudPrivateIPConfig]
    end

    ExtNet[External networks]

    Admin -->|Cluster-scoped objects and CRDs| K8sAPI
    AppDev -->|Pods, Services, NetworkPolicies| K8sAPI

    K8sAPI -->|Watch| ClusterMgr
    K8sAPI -->|Watch| ZoneCtrl
    K8sAPI -->|Admission requests| Identity
    ClusterMgr -->|Node annotations, CRD status,<br/>generated objects| K8sAPI
    ZoneCtrl -->|Pod and Node annotations,<br/>CRD status| K8sAPI

    Runtime -->|CNI ADD, DEL, CHECK through<br/>the ovn-k8s-cni-overlay plugin| ZoneCtrl
    ZoneCtrl -->|Logical topology| LocalOVN
    ZoneCtrl -->|Pod and management ports on br-int,<br/>external bridge flows| OVS
    LocalOVN -->|OpenFlow| OVS

    OVS <-->|GENEVE to other nodes| OVS
    OVS <-->|Node uplink| ExtNet

    ClusterMgr -.->|FRRConfiguration| FRR
    ClusterMgr -.->|CloudPrivateIPConfig| CNCC
    ClusterMgr -.->|NetworkAttachmentDefinition| Multus
```

The arrows to the optional integrations are all Kubernetes API objects. OVN-Kubernetes does
not call cloud provider APIs or FRR directly.

---

## Actors and Systems

### Users

| Actor | Interaction |
|-------|-------------|
| **Cluster administrator** | Creates cluster-scoped configuration: EgressIP, AdminNetworkPolicy, ClusterUserDefinedNetwork, RouteAdvertisements and the other CRDs listed in the [API reference](../../api-reference/introduction.md) |
| **Application developer** | Creates Pods, Services and namespaced policy objects (NetworkPolicy, EgressFirewall, EgressQoS, UserDefinedNetwork, ...) |

### Kubernetes

| System | Interaction with OVN-Kubernetes |
|--------|--------------------------------|
| **Kubernetes API server** | The only control channel between OVN-Kubernetes components. Every component watches it and writes annotations, status and generated objects back. Components in different zones never talk to each other directly. |
| **Kubelet and container runtime** | The runtime invokes the `ovn-k8s-cni-overlay` CNI plugin for each pod sandbox. The plugin forwards the request over a Unix socket to the CNI server inside the node's `ovnkube-controller` container. |

### OVN-Kubernetes

| Component | Where it runs | Purpose |
|-----------|---------------|---------|
| **ovnkube-cluster-manager** | `ovnkube-control-plane` Deployment on control plane nodes, behind leader election | Cluster-wide allocation (node subnets, node IDs, transit switch addresses, EgressIP node assignment, ...) and consolidation of per-zone status. It does not connect to any OVN database. See [C3: Cluster Manager](components/cluster-manager.md). |
| **ovnkube-identity** | DaemonSet on control plane nodes | Admission webhooks that restrict what each `ovnkube-node` identity may change. See [Node Identity](../../features/infrastructure-security-controls/node-identity.md). |
| **ovnkube-controller** | `ovnkube-node` DaemonSet, every node | One process that runs both the zone controllers (Kubernetes objects to the local OVN Northbound database) and the node controllers (CNI server, gateway, management port, host routes and nftables). See [C3: OVN Controller](components/ovn-controller.md) and [C3: Node](components/node.md). |
| **OVN databases, ovn-northd, ovn-controller** | `ovnkube-node` DaemonSet, every node | Standard OVN: `ovn-northd` turns the Northbound contents into logical flows in the Southbound database and `ovn-controller` turns those into OpenFlow on `br-int`. |
| **Open vSwitch** | `ovs-node` DaemonSet, every node | Data plane: `br-int`, the external bridge and the tunnels to other nodes. |

The exact pods and containers are in [C2: Container Diagram](container.md).

### External systems

| System | Integration |
|--------|-------------|
| **External networks** | Reached through the node's uplink and external bridge. How traffic leaves the node depends on the [gateway mode](../../design/gateway-modes.md). |
| **Multus** | Needed for secondary networks. OVN-Kubernetes reads NetworkAttachmentDefinitions and generates them for UserDefinedNetwork objects. See [User Defined Networks](../../features/user-defined-networks/user-defined-networks.md). |
| **frr-k8s / FRR** | For [route advertisements](../../features/bgp-integration/route-advertisements.md), [EVPN](../../features/bgp-integration/evpn.md) and [no-overlay](../../features/bgp-integration/no-overlay.md) the cluster manager generates `FRRConfiguration` objects that frr-k8s applies to FRR on the nodes. |
| **cloud-network-config-controller** | On cloud platforms the EgressIP cluster controller creates `CloudPrivateIPConfig` objects and waits for this external controller to attach the address. See [C4: EgressIP Allocation](code/egressip-allocation.md). |

---

## Zones

A zone is one OVN deployment: one Northbound database, one Southbound database and one
`ovn-northd`. In the default deployment (the `ovnkube-single-node-zone` Helm chart) every node
is a zone, the databases are standalone, and they are reached over Unix sockets only.

Zones are stitched together by the zone controllers rather than by the `ovn-ic` daemon. For
each node in another zone, the local zone controller creates a remote chassis in its own
Southbound database and a remote port on the transit switch in its own Northbound database,
using addresses that the cluster manager published as node annotations. OVN then tunnels
traffic for those ports to the remote node (GENEVE by default).

See [OVN-Kubernetes Architecture](../../design/architecture.md#interconnect-mode-architecture)
for the rationale and [Topology](../../design/topology.md) for the logical topology.

---

## Data Flows

### Pod creation

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant ZC as ovnkube-controller<br/>(pod's node)
    participant NB as Local NB database
    participant RT as Container runtime
    participant OVS as br-int

    Note over API,ZC: The node already has its subnet from the cluster manager
    API->>ZC: Pod scheduled to this node (watch)
    ZC->>NB: Allocate IPs, create Logical_Switch_Port
    ZC->>API: Set k8s.ovn.org/pod-networks on the pod
    RT->>ZC: CNI ADD (through ovn-k8s-cni-overlay)
    ZC->>ZC: Wait for the pod-networks annotation
    ZC->>OVS: Create veth, add host end to br-int with iface-id
    ZC->>ZC: Wait for ovn-installed on the OVS interface
    ZC-->>RT: CNI result (addresses, routes)
```

Full walk-through: [Pod Creation Workflow](../../design/pod-creation-workflow.md).

### Policy and service objects

```mermaid
sequenceDiagram
    participant User
    participant API as Kubernetes API
    participant ZC as ovnkube-controller<br/>(every zone)
    participant NB as Local NB database
    participant CM as ovnkube-cluster-manager

    User->>API: Create a Service, NetworkPolicy, EgressFirewall, ...
    API->>ZC: Watch event in every zone
    ZC->>NB: Create load balancers, ACLs, address sets, ...
    Note over NB: ovn-northd and ovn-controller program br-int
    ZC->>API: Per-zone status (for CRDs that have it)
    CM->>API: Consolidated status
```

For CRDs whose status is reported per zone, such as EgressFirewall, the cluster manager's
status manager combines the per-zone results into the object's status.

---

## References

- **Next level**: [C2: Container Diagram](container.md)
- [OVN-Kubernetes Architecture](../../design/architecture.md) (authoritative)
- [Topology](../../design/topology.md), [Gateway Modes](../../design/gateway-modes.md)
- [Controllers](../../controllers/index.md) - one page per controller
- [OVN Interconnection](https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html)

<!-- code-validated: d1130b92a 2026-12-02 -->
