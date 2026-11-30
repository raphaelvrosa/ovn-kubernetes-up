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
            Leader[Leader Election<br/>🔑 K8s Lease<br/>15s duration, 2s retry]
            WatchFactory[Watch Factory<br/>👁️ K8s API Event Listeners<br/>Nodes, CRDs, Pods]
            StatusMgr[Status Manager<br/>📊 Zone Status Consolidation<br/>EgressFirewall, EgressQoS]
            NetworkMgr[Network Manager<br/>🌐 Network Controller Lifecycle]
            Recorder[Event Recorder<br/>📢 K8s Events]
        end

        subgraph "Default Network Controllers"
            DefaultNetCtrl[Default Network Cluster Controller<br/>💾 IP/MAC Allocation<br/>Subnet assignment to nodes]
            ZoneCtrl[Zone Cluster Controller<br/>🏷️ Node ID Assignment<br/>Tunnel ID allocation]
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
            RouteAdv[Route Advertisements Controller<br/>📡 BGP Route Generation<br/>FRR configuration]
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
    DefaultNetCtrl -->|Write: Pod subnet,<br/>Join IP, MAC| Nodes
    ZoneCtrl -->|Write: Node ID,<br/>Tunnel ID| Nodes
    EgressIPCtrl -->|Write: EgressIP<br/>node assignments| Nodes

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
    RouteAdv -->|Generate FRR config| K8sAPI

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
    class DefaultNetCtrl,ZoneCtrl,EgressIPCtrl,EgressSvcCtrl,UDNCtrl,UDNClusterMgr,EndpointMirror,NetworkConnect,DNSResolver,RouteAdv controller
    class K8sAPI,Nodes,CRDS external
```

---

## Components

### Core Infrastructure

#### Leader Election

**Purpose**: Ensure only one cluster-manager replica is active

**Mechanism**:
- Uses Kubernetes lease object in `kube-system` namespace
- Lease name: `ovn-kubernetes-cluster-manager`
- Lease duration: 15 seconds
- Retry period: 2 seconds
- Renew deadline: 10 seconds

**Behavior**:
- Only the leader executes controller logic
- Standby replicas watch for leader failure
- Automatic failover on leader crash or network partition
- Failover time: ~10-20 seconds

**Code**: `go-controller/pkg/util/leader_election.go`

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

**Purpose**: Allocate subnets and IPs for the default network

**Responsibilities**:
1. **Pod Subnet Allocation**:
   - Allocates /24 subnet (configurable) to each node
   - Writes to Node annotation: `k8s.ovn.org/node-subnets`
   - Ensures no subnet conflicts
   - Supports IPv4, IPv6, and dual-stack

2. **Join Subnet IP Allocation**:
   - Allocates IP for node's gateway router to join switch
   - Writes to Node annotation: `k8s.ovn.org/node-join-subnets`

3. **MAC Address Allocation**:
   - Allocates unique MAC for node's gateway router
   - Writes to Node annotation: `k8s.ovn.org/node-gateway-router-lrp-ifaddr`

4. **Hybrid Overlay Subnet** (if enabled):
   - Allocates hybrid overlay subnet for Windows nodes
   - Writes to Node annotation: `k8s.ovn.org/hybrid-overlay-node-subnet`

**Code**: `go-controller/pkg/clustermanager/default_cluster_controller.go`

**Kubernetes API Operations**:
- Watches: Nodes
- Updates: Node annotations (subnet allocations)

**Allocation Strategy**:
- Sequential allocation from cluster CIDR
- Persistent across restarts (reads existing allocations)
- Conflict detection and resolution

---

#### Zone Cluster Controller

**Purpose**: Assign Node IDs and Tunnel IDs for zone identification

**Responsibilities**:
1. **Node ID Allocation**:
   - Allocates unique integer ID to each node
   - Used for zone identification
   - Writes to Node annotation: `k8s.ovn.org/zone-id`
   - Range: 1 to 65535

2. **Tunnel ID Allocation**:
   - Allocates tunnel IDs for GENEVE tunnels
   - Ensures unique IDs cluster-wide
   - Used for inter-zone connectivity

**Code**: `go-controller/pkg/clustermanager/zone_cluster_controller.go`

**Kubernetes API Operations**:
- Watches: Nodes
- Updates: Node annotations (zone ID, tunnel ID)

---

### Egress Traffic Controllers

#### EgressIP Cluster Controller

**Purpose**: Allocate EgressIPs to nodes based on capacity and labels

**Responsibilities**:
1. **Node Selection**:
   - Finds nodes with `k8s.ovn.org/egress-assignable: ""` label
   - Checks node capacity for EgressIPs
   - Considers node health and reachability

2. **EgressIP Assignment**:
   - Assigns EgressIPs to selected nodes
   - Writes to EgressIP CRD status
   - Balances EgressIPs across nodes

3. **Cloud Integration** (AWS, Azure, GCP):
   - Validates cloud capacity for secondary IPs
   - Does NOT allocate cloud IPs (done by zone controller)

**Code**: `go-controller/pkg/clustermanager/egressip/`

**Kubernetes API Operations**:
- Watches: Nodes, EgressIP CRDs
- Updates: EgressIP status (node assignments)

**Health Checks**:
- gRPC health check to nodes (if enabled)
- Legacy TCP check to management IPs
- Timeout: Configurable (default: 1 second)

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
- Manage UDN-specific cluster controllers (subnet allocation per UDN)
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
1. **DNS Resolution**:
   - Watches EgressFirewall CRDs with DNS names
   - Resolves DNS names to IP addresses
   - Periodically re-resolves (TTL-based)

2. **DNSNameResolver CRD Management**:
   - Creates DNSNameResolver CRDs for each unique DNS name
   - Updates resolved IPs in CRD status
   - Zone controllers consume these CRDs

**Code**: `go-controller/pkg/clustermanager/dnsnameresolver/`

**Kubernetes API Operations**:
- Watches: EgressFirewall CRDs
- Creates/Updates: DNSNameResolver CRDs

**Resolution Strategy**:
- Uses system DNS resolver
- TTL-based refresh
- Handles resolution failures gracefully

---

#### Route Advertisements Controller

**Purpose**: Generate BGP route advertisements for FRR

**Responsibilities**:
1. **Route Discovery**:
   - Discovers routes to advertise (pod subnets, service IPs)
   - Queries all networks (default + UDNs)

2. **FRR Configuration Generation**:
   - Generates FRR BGP configuration
   - Writes to ConfigMap for FRR daemon consumption

3. **Dynamic Updates**:
   - Updates routes on network changes
   - Handles node additions/removals

**Code**: `go-controller/pkg/clustermanager/routeadvertisements/`

**Kubernetes API Operations**:
- Watches: Nodes, Networks
- Updates: ConfigMap with FRR config

**Feature Flag**: `EnableRouteAdvertisements`

---

## Data Flows

### Node Registration Flow

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant Leader as Leader Election
    participant DefaultCtrl as Default Network Controller
    participant ZoneCtrl as Zone Controller
    participant Node as Node Annotation

    K8s->>WF: Node Added Event
    WF->>Leader: Check if active leader
    Leader-->>DefaultCtrl: Leader active

    DefaultCtrl->>DefaultCtrl: Allocate pod subnet<br/>from cluster CIDR
    DefaultCtrl->>DefaultCtrl: Allocate join subnet IP
    DefaultCtrl->>DefaultCtrl: Allocate gateway MAC
    DefaultCtrl->>Node: Write annotations:<br/>pod-subnet, join-subnet, MAC

    WF->>ZoneCtrl: Node Added Event
    ZoneCtrl->>ZoneCtrl: Allocate Node ID
    ZoneCtrl->>ZoneCtrl: Allocate Tunnel ID
    ZoneCtrl->>Node: Write annotations:<br/>zone-id, tunnel-id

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

    EgressIPCtrl->>K8s: List nodes with<br/>egress-assignable label
    K8s-->>EgressIPCtrl: Node list

    EgressIPCtrl->>HealthCheck: Check node reachability
    HealthCheck-->>EgressIPCtrl: Reachable nodes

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
- **Failover**: ~10-20 seconds on leader failure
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
- **Impact**: ~10-20 second delay in processing events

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
| `ovnkube_clustermanager_leader_status` | Gauge | 1 if this replica is leader, 0 otherwise |
| `ovnkube_clustermanager_subnet_allocations_total` | Counter | Total subnet allocations |
| `ovnkube_clustermanager_egressip_assignments_total` | Counter | Total EgressIP assignments |
| `ovnkube_clustermanager_egressip_node_health_total` | Counter | EgressIP node health check results |
| `ovnkube_clustermanager_udn_count` | Gauge | Number of UserDefinedNetworks |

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
