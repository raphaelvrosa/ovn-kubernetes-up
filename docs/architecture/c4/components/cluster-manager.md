# C3: Cluster Manager Component Diagram

> **Level**: Component (C3)
> **Last Updated**: 2026-04-16
> **Parent Container**: ovnkube-cluster-manager
> **Description**: Internal structure of the ovnkube-cluster-manager container

---

## Overview

The **ovnkube-cluster-manager** is a cluster-level coordinator that handles resource allocation and consolidation across all nodes/zones. This diagram shows its internal components (controllers) and their responsibilities.

**Key Characteristics**:
- Runs on control plane nodes only (3 replicas for HA)
- Uses leader election (only one active replica)
- Does NOT directly access OVN databases
- Lightweight and minimal cluster-wide coordination

---

## Component Diagram

```mermaid
graph TB
    subgraph "ovnkube-cluster-manager Container"
        direction TB

        subgraph "Core Infrastructure"
            Leader[Leader Election<br/>🔑 K8s Lease]
            WatchFactory[Watch Factory<br/>👁️ K8s API Event Listeners<br/>Nodes, CRDs, Pods]
            StatusMgr[Status Manager<br/>📊 Zone Status Consolidation<br/>EgressFirewall, EgressQoS]
            NetworkMgr[Network Manager<br/>🌐 Network Controller Lifecycle]
            Recorder[Event Recorder<br/>📢 K8s Events]
        end

        subgraph "Default Network Controllers"
            DefaultNetCtrl[Default Network Cluster Controller<br/>💾 networkClusterController<br/>Subnet assignment to nodes]
            ZoneCtrl[Node Allocation Controller<br/>🏷️ Node ID Assignment<br/>Transit switch port IPs]
        end

        subgraph "Egress Traffic Controllers"
            EgressIPCtrl[EgressIP Cluster Controller<br/>🔀 EgressIP Node Allocation<br/>Finds available nodes]
            EgressSvcCtrl[EgressService Controller<br/>🎯 EgressService Coordination<br/>Source IP management]
        end

        subgraph "User-Defined Network Controllers"
            UDNCtrl[User Defined Network Controller<br/>🔧 UDN Lifecycle<br/>Network CRD management]
            UDNClusterMgr[UDN Cluster Manager<br/>📦 Multi-network coordination]
            EndpointMirror[EndpointSlice Mirror Controller<br/>🔄 UDN Endpoint Mirroring]
            NetworkConnect[Network Connect Controller<br/>🔗 Inter-UDN Connectivity]
        end

        subgraph "Additional Features"
            DNSResolver[DNS Name Resolver Controller<br/>🌐 DNS Resolution for Firewalls]
            RouteAdv[Route Advertisements Controller<br/>📡 BGP Route Generation<br/>FRRConfiguration objects]
            ManagedBGP[Managed BGP Controller<br/>Managed FRR and RouteAdvertisements]
            NoOverlay[No-Overlay Controller<br/>No-overlay transport validation]
            Uplink[Uplink Controller<br/>Uplink CRD]
            VTEP[VTEP Controller<br/>EVPN VTEP CRD status]
        end
    end

    subgraph "External Systems"
        K8sAPI[Kubernetes API Server]
        Nodes[Cluster Nodes<br/>Annotations]
        CRDS[Custom Resources<br/>EgressIP, UDN, NetworkConnect]
    end

    %% Leader Election
    K8sAPI -.->|Acquire/Renew Lease| Leader
    Leader -->|Active Leader Controls| DefaultNetCtrl
    Leader -->|Active Leader Controls| ZoneCtrl
    Leader -->|Active Leader Controls| EgressIPCtrl

    %% Watch Factory interactions
    WatchFactory -.->|Watch Nodes| K8sAPI
    WatchFactory -.->|Watch CRDs| K8sAPI
    WatchFactory -->|Node Events| DefaultNetCtrl
    WatchFactory -->|Node Events| ZoneCtrl
    WatchFactory -->|Node Events| EgressIPCtrl
    WatchFactory -->|EgressIP CRD Events| EgressIPCtrl
    WatchFactory -->|EgressService CRD Events| EgressSvcCtrl
    WatchFactory -->|UDN CRD Events| UDNCtrl
    WatchFactory -->|NetworkConnect CRD Events| NetworkConnect
    WatchFactory -->|Pod Events| UDNCtrl

    %% Controller to Node annotation updates
    DefaultNetCtrl -->|Write: Node subnets,<br/>network ID| Nodes
    ZoneCtrl -->|Write: Node ID,<br/>transit switch port address| Nodes

    %% Controller to CRD status updates
    EgressIPCtrl -->|Update Status| CRDS
    EgressSvcCtrl -->|Update Status| CRDS
    UDNCtrl -->|Update Status| CRDS
    NetworkConnect -->|Update Status| CRDS

    %% Status Manager consolidation
    DefaultNetCtrl -.->|Zone status| StatusMgr
    ZoneCtrl -.->|Zone status| StatusMgr
    EgressIPCtrl -.->|Zone status| StatusMgr
    StatusMgr -->|Consolidated Status| CRDS

    %% Network Manager interactions
    NetworkMgr -->|Manage UDN controllers| UDNClusterMgr
    NetworkMgr -->|Network lifecycle| UDNCtrl
    NetworkConnect -->|Tunnel key allocation| NetworkMgr

    %% Route Advertisements
    RouteAdv -.->|Query networks| NetworkMgr
    RouteAdv -->|Generate FRRConfiguration| K8sAPI

    %% Event Recorder
    DefaultNetCtrl -.->|Post events| Recorder
    EgressIPCtrl -.->|Post events| Recorder
    UDNCtrl -.->|Post events| Recorder
    Recorder -->|Create events| K8sAPI

    %% DNS Resolver
    DNSResolver -.->|Watch EgressFirewall| WatchFactory
    DNSResolver -->|Resolve DNS names| DNSResolver
    DNSResolver -->|Update DNSNameResolver CRD| K8sAPI

    %% Styling
    classDef core fill:#E8F4F8,stroke:#4A90E2,stroke-width:3px,color:#000
    classDef controller fill:#FFF4E6,stroke:#F39C12,stroke-width:2px,color:#000
    classDef external fill:#D6EAF8,stroke:#2874A6,stroke-width:2px,color:#000

    class Leader,WatchFactory,StatusMgr,NetworkMgr,Recorder core
    class DefaultNetCtrl,ZoneCtrl,EgressIPCtrl,EgressSvcCtrl,UDNCtrl,UDNClusterMgr,EndpointMirror,NetworkConnect,DNSResolver,RouteAdv,ManagedBGP,NoOverlay,Uplink,VTEP controller
    class K8sAPI,Nodes,CRDS external
```

---

## Components

### Core Infrastructure

#### Leader Election

**Purpose**: Ensure only one cluster-manager replica is active

**Mechanism**:
- Uses a Kubernetes Lease lock (`resourcelock.LeasesResourceLock`) in the OVN-Kubernetes config namespace (`config.Kubernetes.OVNConfigNamespace`)
- Lease name: `ovn-kubernetes-master`
- Timings come from the `ClusterMgrHA` config section (`cluster-manager-ha-election-lease-duration`, `-renew-deadline`, `-retry-period`); the built-in defaults are 137, 107 and 26 seconds

**Behavior**:
- Only the leader executes controller logic
- Standby replicas watch for leader failure
- Automatic failover on leader crash or network partition
- Failover time is bounded by the configured lease duration

**Code**: leader election is set up directly in `go-controller/cmd/ovnkube/ovnkube.go` with client-go's `leaderelection` package; the timing defaults live in `go-controller/pkg/config/config.go` (`HAConfig`)

---

#### Watch Factory

**Purpose**: Listen to Kubernetes API events for relevant resources

**Watched Resources**:
- **Nodes**: Node add/update/delete events
- **Pods**: For UDN controller (pod network associations)
- **Services**: For unidling controller
- **Namespaces**: For UDN namespace-scoping
- **CRDs**:
  - EgressIP
  - EgressFirewall (for DNS resolution)
  - EgressQoS
  - EgressService
  - UserDefinedNetwork
  - ClusterUserDefinedNetwork
  - ClusterNetworkConnect
  - NetworkAttachmentDefinition
  - DNSNameResolver

**Features**:
- Event filtering and caching
- Efficient list-watch implementation
- Retry on API server failures
- Resync on connection loss

**Code**: `go-controller/pkg/factory/factory.go`

---

#### Status Manager

**Purpose**: Consolidate per-zone statuses into cluster-wide status

**Functionality**:
- Collects status from all zones (nodes)
- Computes aggregated status for cluster-scoped CRDs
- Examples:
  - EgressFirewall: Ready when all zones are ready
  - EgressQoS: Applied count across all zones
  - AdminNetworkPolicy: Enforcement status across zones

**Code**: `go-controller/pkg/clustermanager/status_manager/`

---

#### Network Manager

**Purpose**: Manage lifecycle of network controllers

**Responsibilities**:
- Create/delete network controllers for UserDefinedNetworks
- Allocate tunnel keys for multi-network
- Coordinate between primary and secondary networks
- Provide network interface to other controllers

**Code**: `go-controller/pkg/networkmanager/`

---

#### Event Recorder

**Purpose**: Post Kubernetes events for operational visibility

**Event Types**:
- Node subnet allocation success/failure
- EgressIP assignment changes
- UserDefinedNetwork creation/deletion
- Error conditions and warnings

**Code**: Standard Kubernetes `record.EventRecorder` interface

---

### Default Network Controllers

#### Default Network Cluster Controller

**Purpose**: Allocate per-node subnets for the default network

The cluster manager has one `networkClusterController` type. `newDefaultNetworkClusterController()` instantiates it for the default network; the UDN Cluster Manager instantiates the same type for each user-defined network. Node-level allocation is delegated to `NodeAllocator`.

**Responsibilities**:
1. **Node Subnet Allocation**:
   - Allocates a host subnet (size set by the cluster subnet's host prefix) to each node
   - Writes to Node annotation: `k8s.ovn.org/node-subnets`
   - Ensures no subnet conflicts
   - Supports IPv4, IPv6, and dual-stack

2. **Network ID**:
   - Writes the network's ID to Node annotation: `k8s.ovn.org/network-ids`

3. **Hybrid Overlay Subnet** (if enabled and hybrid overlay cluster subnets are configured):
   - Allocates hybrid overlay subnet for Windows nodes
   - Writes to Node annotation: `k8s.ovn.org/hybrid-overlay-node-subnet`

**Code**: `go-controller/pkg/clustermanager/network_cluster_controller.go` (controller) and `go-controller/pkg/clustermanager/node/node_allocator.go` (`NodeAllocator.HandleAddUpdateNodeEvent()`)

**Kubernetes API Operations**:
- Watches: Nodes (through the shared node controller in `go-controller/pkg/controllers/node/`)
- Updates: Node annotations (subnet allocations)

**Allocation Strategy**:
- Allocation from the cluster CIDR by the subnet allocator in `go-controller/pkg/clustermanager/node/subnet_allocator.go`
- Persistent across restarts (existing annotations are re-reserved in `NodeAllocator.Sync()`)

---

#### Node Allocation Controller

**Purpose**: Assign node IDs and the addresses derived from them

**Responsibilities**:
1. **Node ID Allocation**:
   - Allocates a unique integer ID to each node
   - Writes to Node annotation: `k8s.ovn.org/node-id`

2. **Transit Switch Port Address**:
   - Generates the node's transit switch port IPv4/IPv6 address from the node ID
   - Writes to Node annotation: `k8s.ovn.org/node-transit-switch-port-ifaddr`
   - Used for inter-zone connectivity

**Code**: `go-controller/pkg/clustermanager/node_allocation_controller.go` (`nodeAllocationController.handleAddUpdateNodeEvent()`)

**Kubernetes API Operations**:
- Watches: Nodes
- Updates: Node annotations (node ID, transit switch port address)

---

### Egress Traffic Controllers

#### EgressIP Cluster Controller

**Purpose**: Allocate EgressIPs to nodes based on capacity and labels

**Responsibilities**:
1. **Node Selection**:
   - Finds nodes matching the EgressIP's egress node selector (by default, nodes with the `k8s.ovn.org/egress-assignable` label)
   - Checks node capacity for EgressIPs
   - Considers node health and reachability

2. **EgressIP Assignment**:
   - Assigns EgressIPs to selected nodes
   - Writes to EgressIP CRD status
   - Balances EgressIPs across nodes

3. **Cloud Integration** (AWS, Azure, GCP, OpenStack):
   - Respects the per-node capacity from the node's egress IP config annotation
   - Requests the cloud assignment by creating `CloudPrivateIPConfig` objects, which an external cloud-network-config-controller acts on; no cloud API is called from this repository

4. **Packet Mark Allocation**:
   - Allocates a mark per EgressIP object (used for user-defined networks)

**Code**: `go-controller/pkg/clustermanager/egressip_controller.go` (`egressIPClusterController`) and `go-controller/pkg/clustermanager/egressip_event_handler.go`

**Kubernetes API Operations**:
- Watches: Nodes, EgressIP CRDs, CloudPrivateIPConfig (cloud platforms)
- Updates: EgressIP status (node assignments), CloudPrivateIPConfig objects

**Health Checks**:
- gRPC health check to nodes (if `egressip-node-healthcheck-port` is set)
- Legacy dial check to management port IPs otherwise
- Timeout: `egressip-reachability-total-timeout` (default: 1 second; 0 disables the check)

---

#### EgressService Controller

**Purpose**: Coordinate EgressService source IP allocation

**Responsibilities**:
1. **Node Selection**:
   - Finds nodes matching EgressService node selector
   - Validates node health

2. **Source IP Allocation**:
   - Determines source IPs for egress traffic
   - Updates EgressService status

3. **Health Monitoring**:
   - Monitors node reachability for EgressService
   - Reallocates on node failure

**Code**: `go-controller/pkg/clustermanager/egressservice/`

**Kubernetes API Operations**:
- Watches: Nodes, EgressService CRDs
- Updates: EgressService status (node assignments, IPs)

---

### User-Defined Network Controllers

#### User Defined Network Controller

**Purpose**: Manage lifecycle of UserDefinedNetwork CRDs

**Responsibilities**:
1. **UDN Creation**:
   - Validates UDN spec (subnets, MTU, etc.)
   - Creates NetworkAttachmentDefinition
   - Signals network manager to start network controller

2. **UDN Deletion**:
   - Cleans up NetworkAttachmentDefinition
   - Signals network manager to stop network controller
   - Ensures no pods are using the network

3. **Status Management**:
   - Reports network readiness
   - Updates subsystem conditions (control plane, zone)

**Code**: `go-controller/pkg/clustermanager/userdefinednetwork/`

**Kubernetes API Operations**:
- Watches: UserDefinedNetwork, ClusterUserDefinedNetwork, Pods, Namespaces, NADs
- Updates: UDN status, NAD creation/deletion

---

#### UDN Cluster Manager

**Purpose**: Coordinate multi-network controllers

**Responsibilities**:
- Create a `networkClusterController` per user-defined network (subnet allocation per UDN) when the network manager calls `NewNetworkController()`
- Coordinate between primary and secondary networks
- Report UDN network status

**Code**: `go-controller/pkg/clustermanager/user_defined_network_cluster_manager.go`

---

#### EndpointSlice Mirror Controller

**Purpose**: Mirror EndpointSlices across User-Defined Networks

**Responsibilities**:
1. **Cross-Network Service Discovery**:
   - Copies EndpointSlices from primary network to UDNs
   - Enables Services to work across networks

2. **Filtering**:
   - Only mirrors relevant Services
   - Filters by network annotations

**Code**: `go-controller/pkg/clustermanager/endpointslicemirror/`

**Kubernetes API Operations**:
- Watches: EndpointSlices, Services
- Creates: EndpointSlices in UDN namespaces

---

#### Network Connect Controller

**Purpose**: Manage inter-UDN connectivity via ClusterNetworkConnect CRD

**Responsibilities**:
1. **Tunnel Key Allocation**:
   - Allocates tunnel keys for UDN interconnection
   - Ensures unique keys across all networks

2. **Connection Setup**:
   - Validates source and target networks
   - Updates ClusterNetworkConnect status

3. **Connection Teardown**:
   - Releases tunnel keys
   - Cleans up interconnection

**Code**: `go-controller/pkg/clustermanager/networkconnect/`

**Kubernetes API Operations**:
- Watches: ClusterNetworkConnect CRDs
- Updates: ClusterNetworkConnect status

---

### Additional Features

#### DNS Name Resolver Controller

**Purpose**: Resolve DNS names in EgressFirewall rules

**Responsibilities**:
1. **DNSNameResolver Object Management**:
   - Watches EgressFirewall CRDs with DNS names
   - Creates one DNSNameResolver object for each unique DNS name and deletes it when no EgressFirewall uses the name
   - The controller does not resolve names itself; the resolved addresses are written to the object's status by the cluster DNS component, and zone controllers consume them

**Code**: `go-controller/pkg/clustermanager/dnsnameresolver/`

**Kubernetes API Operations**:
- Watches: EgressFirewall CRDs
- Creates/Updates: DNSNameResolver CRDs

---

#### Route Advertisements Controller

**Purpose**: Generate BGP route advertisements for FRR

**Responsibilities**:
1. **Route Discovery**:
   - Discovers routes to advertise (pod subnets, service IPs)
   - Queries all networks (default + UDNs)

2. **FRR Configuration Generation**:
   - Generates `FRRConfiguration` objects (frr-k8s API) from RouteAdvertisements
   - frr-k8s applies them to the FRR daemons

3. **Dynamic Updates**:
   - Updates routes on network changes
   - Handles node additions/removals

**Code**: `go-controller/pkg/clustermanager/routeadvertisements/`

**Kubernetes API Operations**:
- Watches: RouteAdvertisements, FRRConfiguration, NADs, Nodes, Namespaces
- Creates/Updates: FRRConfiguration objects; updates RouteAdvertisements status

**Feature Flag**: `EnableRouteAdvertisements`

---

#### Other controllers started by `NewClusterManager()`

| Controller | Code | Started when |
|------------|------|--------------|
| Managed BGP | `go-controller/pkg/clustermanager/managedbgp/` | Route advertisements enabled and a managed FRR namespace is configured |
| No-Overlay | `go-controller/pkg/clustermanager/nooverlay/` | Route advertisements enabled and the default transport is no-overlay |
| Uplink | `go-controller/pkg/clustermanager/uplink/` | Uplink feature enabled |
| VTEP | `go-controller/pkg/clustermanager/vtep/` | EVPN enabled |

---

## Data Flows

### Node Registration Flow

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant Leader as Leader Election
    participant DefaultCtrl as Default Network Cluster Controller
    participant ZoneCtrl as Node Allocation Controller
    participant Node as Node Annotation

    K8s->>WF: Node Added Event
    WF->>Leader: Check if active leader
    Leader-->>DefaultCtrl: Leader active

    DefaultCtrl->>DefaultCtrl: Allocate node subnet<br/>from cluster CIDR
    DefaultCtrl->>Node: Write annotations:<br/>node-subnets, network-ids

    WF->>ZoneCtrl: Node Added Event
    ZoneCtrl->>ZoneCtrl: Allocate Node ID
    ZoneCtrl->>ZoneCtrl: Generate transit switch port address
    ZoneCtrl->>Node: Write annotations:<br/>node-id, node-transit-switch-port-ifaddr

    Node->>K8s: Updated Node object
```

---

### EgressIP Assignment Flow

```mermaid
sequenceDiagram
    participant Admin as Cluster Admin
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant EgressIPCtrl as EgressIP Controller
    participant HealthCheck as Health Check
    participant Node as Node

    Admin->>K8s: Create EgressIP CRD
    K8s->>WF: EgressIP Created Event
    WF->>EgressIPCtrl: New EgressIP

    HealthCheck-->>EgressIPCtrl: Periodic reachability results<br/>(cached per node)
    EgressIPCtrl->>EgressIPCtrl: Assignable nodes from cache:<br/>match egress node selector,<br/>ready and reachable

    EgressIPCtrl->>EgressIPCtrl: Select node(s)<br/>based on capacity
    EgressIPCtrl->>K8s: Update EgressIP status<br/>with node assignment
```

---

### UserDefinedNetwork Creation Flow

```mermaid
sequenceDiagram
    participant Admin as Platform Admin
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant UDNCtrl as UDN Controller
    participant NetworkMgr as Network Manager
    participant NAD as NetworkAttachmentDefinition

    Admin->>K8s: Create UserDefinedNetwork
    K8s->>WF: UDN Created Event
    WF->>UDNCtrl: New UDN

    UDNCtrl->>UDNCtrl: Validate UDN spec<br/>(subnet, MTU, role)
    UDNCtrl->>NAD: Create NAD in namespace

    UDNCtrl->>NetworkMgr: Start network controller<br/>for UDN
    NetworkMgr-->>UDNCtrl: Controller started

    UDNCtrl->>K8s: Update UDN status:<br/>Ready condition
```

---

## Scaling & Performance

### Resource Requirements

- **CPU**: 100m-500m (lightweight)
- **Memory**: 256Mi-1Gi (small cache, no OVN DB access)
- **Network**: Low bandwidth (watches nodes, updates annotations)

### High Availability

- **Replicas**: 3 (on control plane nodes)
- **Leader Election**: Active-passive (1 active leader)
- **Failover**: bounded by the leader election lease duration
- **Consistency**: Leader writes to K8s API (serialized)

### Bottlenecks

- **None expected**: Cluster-manager is lightweight
- **Node count**: Scales linearly (O(N) node watches)
- **EgressIP count**: Minimal impact (simple node selection)
- **UDN count**: Each UDN creates a new network controller (managed by network manager)

---

## Error Handling

### Leader Election Failures

- **Symptom**: No active leader, controllers not running
- **Detection**: Lease not renewed
- **Recovery**: Standby replica becomes leader automatically
- **Impact**: events are not processed until a new leader acquires the lease

### Node Allocation Failures

- **Symptom**: Node without subnet annotation
- **Detection**: Missing annotation in node object
- **Recovery**: Retry on next reconciliation
- **Impact**: Pods cannot be scheduled to node

### EgressIP Health Check Failures

- **Symptom**: EgressIP not assigned despite available nodes
- **Detection**: Health check timeouts
- **Recovery**: Try alternative nodes
- **Impact**: EgressIP not functional until healthy node found

---

## Metrics

All metrics exposed on port 9109 (`/metrics` endpoint).

### Key Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_clustermanager_leader` | Gauge | 1 if this replica is leader, 0 otherwise |
| `ovnkube_clustermanager_num_v4_host_subnets` / `num_v6_host_subnets` | Gauge | Total host subnets possible per network |
| `ovnkube_clustermanager_allocated_v4_host_subnets` / `allocated_v6_host_subnets` | Gauge | Host subnets allocated to nodes |
| `ovnkube_clustermanager_num_egress_ips` | Gauge | Number of defined egress IP addresses |
| `ovnkube_clustermanager_egress_ips_node_unreachable_total` | Counter | Times an assigned egress node was found unreachable |
| `ovnkube_clustermanager_user_defined_networks` | Gauge | Number of UserDefinedNetworks |

Metrics are defined in `go-controller/pkg/metrics/cluster_manager.go`.

---

## References

- **Parent**: [C2 Container Diagram](../container.md) - ovnkube-cluster-manager container
- **Next Level**: Internal controller logic (Week 5+ deep dive)
- **Code**: `go-controller/pkg/clustermanager/`
- **Related**:
  - [C3: OVN Controller](ovn-controller.md) - Zone controller components
  - [C3: Node](node.md) - Node-level components

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C3 Component - Cluster Manager (Interconnect Mode) |

<!-- code-validated: d1130b92a 2026-12-01 -->
