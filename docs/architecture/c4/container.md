# C2: Container Diagram

> **Level**: Container (C2)
> **Last Updated**: 2026-04-16
> **Architecture Mode**: **Interconnect (DEFAULT)**
> **Description**: Shows the major components within ovn-kubernetes and their interactions

---

## ⚠️ Architecture Note

This documentation uses **Interconnect Mode** (default, distributed architecture).

**Central Mode is DEPRECATED** and will be removed. See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md).

---

## Overview

This diagram breaks down the **OVN-Kubernetes** system (Interconnect Mode) into its major containers (deployments/processes), showing how they interact with each other and external systems.

**Architecture Pattern**: **Distributed Three-Tier Controller Architecture**

**Key Characteristics**:
- **Per-node databases** - Local standalone NBDB/SBDB (no RAFT)
- **Zone controllers** - Each node runs full OVN stack
- **Distributed control** - Processing localized per node
- **Cluster coordination** - Lightweight cluster-manager for subnet allocation

---

## Container Diagram

```mermaid
graph TB
    subgraph "Kubernetes Cluster"
        K8sAPI[Kubernetes API Server<br/>📊 Control Plane<br/>etcd storage]

        subgraph "Control Plane Nodes"
            subgraph "ovnkube-control-plane Pod"
                ClusterMgr[ovnkube-cluster-manager<br/>🎯 Cluster Coordination<br/>Subnet allocation, Node IDs,<br/>Zone status consolidation]
            end

            subgraph "ovnkube-node Pod (CP)"
                CtrlCP[ovnkube-controller<br/>Zone Controller]
                NBDBCP[(nbdb<br/>Local Standalone)]
                NorthdCP[northd]
                SBDBCP[(sbdb<br/>Local Standalone)]
                OVNCtrlCP[ovn-controller]
            end

            subgraph "ovs-node Pod (CP)"
                OVSCP[ovs-daemons<br/>Virtual Switch]
            end
        end

        subgraph "Worker Node 1"
            subgraph "ovnkube-node Pod"
                Ctrl1[ovnkube-controller<br/>⚙️ Zone Controller<br/>Pod IPAM, Topology,<br/>Policies, Services]
                NBDB1[(nbdb<br/>💾 Local DB<br/>Standalone)]
                Northd1[northd<br/>🔄 NB→SB<br/>Translator]
                SBDB1[(sbdb<br/>💾 Local DB<br/>Standalone)]
                OVNCtrl1[ovn-controller<br/>📡 Flow Manager]
            end

            subgraph "ovs-node Pod"
                OVS1[ovs-daemons<br/>🔀 Virtual Switch]
            end

            CNI1[ovn-k8s-cni-overlay<br/>🔌 CNI Binary]
        end

        subgraph "Worker Node N"
            subgraph "ovnkube-node Pod "
                CtrlN[ovnkube-controller<br/>⚙️ Zone Controller]
                NDBDN[(nbdb<br/>💾 Local DB<br/>Standalone)]
                NorthdN[northd<br/>🔄 NB→SB]
                SBDBN[(sbdb<br/>💾 Local DB<br/>Standalone)]
                OVNCtrlN[ovn-controller<br/>📡 Flow Manager]
            end

            subgraph "ovs-node Pod "
                OVSN[ovs-daemons<br/>🔀 Virtual Switch]
            end

            CNIN[ovn-k8s-cni-overlay<br/>🔌 CNI Binary]
        end
    end

    subgraph "External"
        Kubelet1[Kubelet<br/>Node 1 Agent]
        KubeletN[Kubelet<br/>Node N Agent]
        ExtNet[External Networks<br/>🌐 Internet, Corp]
    end

    %% Kubernetes API interactions
    K8sAPI -.->|Watch: Nodes,<br/>Zone CRDs| ClusterMgr
    K8sAPI -.->|Watch: Pods, Services,<br/>Policies, CRDs| Ctrl1
    K8sAPI -.->|Watch: Pods, Services,<br/>Policies, CRDs| CtrlN

    ClusterMgr -->|Allocate: Pod subnets,<br/>Join IPs, Node IDs| K8sAPI
    Ctrl1 -->|Update: Pod status,<br/>CRD status| K8sAPI
    CtrlN -->|Update: Pod status,<br/>CRD status| K8sAPI

    %% CNI interactions
    Kubelet1 -->|CNI ADD/DEL| CNI1
    CNI1 -->|Request IP,<br/>Setup port| Ctrl1
    KubeletN -->|CNI ADD/DEL| CNIN
    CNIN -->|Request IP,<br/>Setup port| CtrlN

    %% Zone 1 internal flow
    Ctrl1 -->|Create: LSP, LRP,<br/>ACLs, LBs| NBDB1
    NBDB1 -->|Logical topology| Northd1
    Northd1 -->|Generate flows| SBDB1
    SBDB1 -->|Logical flows| OVNCtrl1
    OVNCtrl1 -->|OpenFlow| OVS1

    %% Zone N internal flow
    CtrlN -->|Create: LSP, LRP,<br/>ACLs, LBs| NDBDN
    NDBDN -->|Logical topology| NorthdN
    NorthdN -->|Generate flows| SBDBN
    SBDBN -->|Logical flows| OVNCtrlN
    OVNCtrlN -->|OpenFlow| OVSN

    %% Control plane node internal flow
    CtrlCP -->|Local topology| NBDBCP
    NBDBCP -->|Flows| NorthdCP
    NorthdCP -->|Translate| SBDBCP
    SBDBCP -->|Program| OVNCtrlCP
    OVNCtrlCP -->|OpenFlow| OVSCP

    %% Data plane connectivity
    OVS1 <-.->|GENEVE tunnels| OVSN
    OVS1 <-.->|GENEVE tunnels| OVSCP
    OVSN <-.->|GENEVE tunnels| OVSCP
    OVS1 <-->|Traffic| ExtNet
    OVSN <-->|Traffic| ExtNet

    %% Styling
    classDef clusterMgr fill:#E8F4F8,stroke:#4A90E2,stroke-width:3px,color:#000
    classDef controller fill:#FFF4E6,stroke:#F39C12,stroke-width:3px,color:#000
    classDef localdb fill:#E8F8F5,stroke:#27AE60,stroke-width:3px,color:#000
    classDef ovncomp fill:#F4ECF7,stroke:#8E44AD,stroke-width:2px,color:#000
    classDef k8s fill:#D6EAF8,stroke:#2874A6,stroke-width:2px,color:#000
    classDef dataplane fill:#FADBD8,stroke:#E74C3C,stroke-width:2px,color:#000

    class ClusterMgr clusterMgr
    class Ctrl1,CtrlN,CtrlCP controller
    class NBDB1,SBDB1,NDBDN,SBDBN,NBDBCP,SBDBCP localdb
    class Northd1,NorthdN,NorthdCP,OVNCtrl1,OVNCtrlN,OVNCtrlCP ovncomp
    class K8sAPI,Kubelet1,KubeletN k8s
    class OVS1,OVSN,OVSCP,CNI1,CNIN dataplane
```

---

## Containers

### Cluster-Level: ovnkube-cluster-manager

**Technology**: Go
**Deployment**: Control plane only (3 replicas for HA)
**Port**: 9109 (metrics)
**Pod**: `ovnkube-control-plane`

**Purpose**: Cluster-wide resource allocation and coordination

**Key Responsibilities**:
- Allocate pod subnets to each node
- Assign node IDs and transit switch port IPs to each node
- Assign network IDs and tunnel keys for user-defined networks
- Consolidate zone statuses across all nodes (e.g., EgressFirewall, EgressQoS)
- Manage cluster-wide resources (EgressIP, UserDefinedNetworks)

**Controllers**:
1. Default Network Cluster Controller - Node subnet allocation
2. Node Allocation Controller - Node ID and transit switch port IP assignment
3. EgressIP Cluster Controller - EgressIP node allocation
4. EgressService Cluster Controller - EgressService coordination
5. EndpointSlice Mirror Controller - UDN endpoint mirroring
6. DNS Name Resolver Controller - DNS resolution for firewalls
7. User Defined Network Controller - UDN lifecycle
8. Network Connect Cluster Controller - Inter-UDN connectivity
9. Route Advertisements Controller - BGP route generation

**Kubernetes API Operations**:
- Watches: Nodes, Zone-scoped CRDs
- Updates: Node annotations (subnet allocations, IDs)
- Updates: CRD status fields (consolidated zone status)

**OVN Database Operations**: None (cluster-manager does NOT access OVN databases directly)

---

### Zone-Level: ovnkube-controller (Per-Node)

**Technology**: Go
**Deployment**: 1 per node (DaemonSet inside ovnkube-node pod)
**Port**: 9108 (metrics)
**Pod**: `ovnkube-node`

**Purpose**: Zone-specific network topology and policy management

**Key Responsibilities**:
- Allocate pod IPs from node's subnet (IPAM for local pods)
- Create OVN logical topology for zone (switches, routers, ports)
- Implement Service load balancing via OVN Load_Balancer
- Enforce network policies via ACLs
- Manage egress traffic controls (EgressIP, EgressFirewall, EgressService)
- Configure QoS and DSCP marking
- Handle CNI ADD/DEL requests
- Create veth pairs and OVS ports for pods
- Program iptables/nftables rules
- Configure gateway routing

**Controllers**:
1. Default Network Controller - Primary network management
2. Services Controller - Service load balancing
3. Admin Network Policy Controller - ANP/BANP enforcement
4. Egress Firewall Controller - Namespace egress filtering
5. Network QoS Controller - DSCP marking and bandwidth
6. EgressService Zone Controller - Source IP control
7. Network Connect Controller - UDN interconnection
8. APB Route Controller - Policy-based routing
9. Unidling Controller - Idle service scaling
10. UDN Enabled Services Controller - Multi-network services
11. EgressIP Zone Controller - Local EgressIP configuration

**Kubernetes API Operations**:
- Watches: Pods, Services, Endpoints, NetworkPolicies, Nodes, CRDs (zone-relevant subset)
- Updates: Pod status, CRD status (zone-specific)

**OVN Database Operations** (writes to **local** NBDB):
- Creates: Logical_Switch, Logical_Router, Logical_Switch_Port, Logical_Router_Port
- Creates: Load_Balancer, ACL, Address_Set
- Updates: Logical_Router_Policy, QoS, Port_Group

---

### OVN Infrastructure: nbdb (Per-Node)

**Technology**: OVSDB
**Deployment**: 1 per node (inside ovnkube-node pod)
**Port**: 6641 (local access only)
**Mode**: **Standalone** (no RAFT, no clustering)

**Purpose**: Stores logical network topology for this zone

**Schema**:
- `Logical_Switch` - Virtual L2 switches for pod networks
- `Logical_Router` - Virtual L3 routers (node gateway)
- `Logical_Switch_Port` - Pod/VM interfaces
- `Logical_Router_Port` - Router interfaces
- `ACL` - Network policy rules
- `Load_Balancer` - Service load balancing
- `Address_Set` - IP sets for policy matching
- `Port_Group` - Grouped ports for policy efficiency
- `QoS` - Quality of Service rules

**Managed By**: ovnkube-controller (local zone controller)

**Data Scope**: Contains **only** this zone's topology (local pods, local configuration)

---

### OVN Infrastructure: northd (Per-Node)

**Technology**: C
**Deployment**: 1 per node (inside ovnkube-node pod)
**Purpose**: Translates logical config (NBDB) to physical flows (SBDB)

**Operation**:
- Watches local OVN Northbound DB
- Generates Logical_Flow entries based on topology
- Writes to local OVN Southbound DB
- Handles local topology changes
- Computes forwarding decisions

**Performance**: Processes only local zone's data (not entire cluster)

---

### OVN Infrastructure: sbdb (Per-Node)

**Technology**: OVSDB
**Deployment**: 1 per node (inside ovnkube-node pod)
**Port**: 6642 (local access only)
**Mode**: **Standalone** (no RAFT, no clustering)

**Purpose**: Stores physical network state for this zone

**Schema**:
- `Chassis` - Physical/virtual host representation
- `Datapath_Binding` - Logical to physical datapath mapping
- `Port_Binding` - Port to chassis binding
- `Logical_Flow` - OpenFlow-like logical rules
- `MAC_Binding` - ARP/ND cache entries

**Managed By**: ovn-northd (translates from local NBDB)

**Data Scope**: Contains **only** this zone's flows and bindings

---

### OVN Infrastructure: ovn-controller (Per-Node)

**Technology**: C
**Deployment**: 1 per node (inside ovnkube-node pod)
**Purpose**: Programs Open vSwitch with flows

**Operation**:
- Connects to **local** SBDB (same node, no remote database access)
- Translates Logical_Flow to OpenFlow rules
- Programs local OVS via OpenFlow protocol
- Reports local chassis state to SBDB
- Manages GENEVE tunnel endpoints

**Performance**: Handles only **1 connection** to local SBDB (not N connections like central mode)

---

## Data Plane

### Open vSwitch (OVS): ovs-daemons

**Technology**: C/Kernel Module
**Deployment**: 1 per node (ovs-node pod)
**Purpose**: Software-defined switch for packet forwarding

**Components**:
- `ovs-vswitchd` - Userspace switching daemon
- `ovsdb-server` - Local OVS configuration database
- Kernel datapath module (or DPDK for high performance)

**Functions**:
- L2/L3 packet forwarding at line rate
- GENEVE tunnel encapsulation/decapsulation
- OpenFlow rule processing
- Traffic shaping and QoS enforcement
- Connection tracking (conntrack)
- NAT and load balancing

---

### CNI Plugin: ovn-k8s-cni-overlay

**Technology**: Go
**Deployment**: Binary installed on each node
**Invocation**: Kubelet calls for each pod ADD/DEL/CHECK

**Purpose**: Container Network Interface implementation

**Operations**:
- **CNI ADD**: Set up pod network on creation
  1. Kubelet invokes CNI with pod namespace/name
  2. CNI communicates with ovnkube-controller (zone controller)
  3. ovnkube-controller allocates IP, creates LSP in local NBDB
  4. ovnkube-controller configures OVS port
  5. CNI sets up pod network namespace and veth pair
  6. Returns IP and gateway to kubelet

- **CNI DEL**: Tear down pod network on deletion
  1. Kubelet invokes CNI DEL
  2. CNI requests ovnkube-controller to clean up
  3. ovnkube-controller removes LSP from local NBDB
  4. ovnkube-controller removes OVS port
  5. CNI removes veth pair

- **CNI CHECK**: Verify pod network health
  1. Verify veth pair exists
  2. Verify OVS port configured
  3. Verify pod IP reachable

---

## Communication Patterns

### Control Plane - Pod Creation Flow

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant CM as Cluster Manager
    participant Ctrl as ovnkube-controller<br/>(Zone)
    participant NBDB as Local NBDB
    participant Northd as northd
    participant SBDB as Local SBDB
    participant OVNCtrl as ovn-controller
    participant OVS
    participant CNI
    participant Kubelet

    Note over CM: Subnet already allocated<br/>to this node during<br/>node registration

    K8s->>Kubelet: Schedule Pod to Node X
    Kubelet->>CNI: CNI ADD request
    CNI->>Ctrl: Allocate IP for pod
    Ctrl->>NBDB: Allocate IP from node subnet<br/>Create Logical_Switch_Port
    NBDB-->>Ctrl: IP allocated, LSP created

    NBDB->>Northd: LSP topology change
    Northd->>Northd: Compute flows
    Northd->>SBDB: Write Logical_Flow, Port_Binding

    SBDB->>OVNCtrl: Flow update
    OVNCtrl->>OVS: Program OpenFlow rules

    Ctrl->>OVS: Create OVS port
    Ctrl->>CNI: IP + gateway
    CNI->>CNI: Create veth pair,<br/>configure pod netns
    CNI->>Kubelet: Network ready

    Ctrl->>K8s: Update Pod status
```

### Data Plane - Pod-to-Pod Communication (Same Node)

```mermaid
sequenceDiagram
    participant Pod1 as Pod A<br/>(Node 1)
    participant OVS1 as OVS<br/>(Node 1)
    participant Pod2 as Pod B<br/>(Node 1)

    Pod1->>OVS1: Send packet to Pod B IP
    OVS1->>OVS1: Match OpenFlow rules<br/>(local delivery)
    OVS1->>Pod2: Deliver packet
```

### Data Plane - Pod-to-Pod Communication (Different Nodes)

```mermaid
sequenceDiagram
    participant Pod1 as Pod A<br/>(Node 1)
    participant OVS1 as OVS<br/>(Node 1)
    participant OVS2 as OVS<br/>(Node 2)
    participant Pod2 as Pod B<br/>(Node 2)

    Pod1->>OVS1: Send packet to Pod B IP
    OVS1->>OVS1: Match OpenFlow rules<br/>(remote delivery)
    OVS1->>OVS1: Encapsulate in GENEVE<br/>(Tunnel to Node 2)
    OVS1->>OVS2: GENEVE tunnel packet
    OVS2->>OVS2: Decapsulate GENEVE
    OVS2->>Pod2: Deliver packet
```

### Service Load Balancing Flow

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant Ctrl as ovnkube-controller<br/>(all zones)
    participant NBDB as Local NBDB<br/>(each zone)
    participant OVS as OVS<br/>(each zone)

    K8s->>Ctrl: Service created
    Ctrl->>NBDB: Create/Update Load_Balancer<br/>with endpoints
    NBDB->>NBDB: northd translates<br/>to flows
    NBDB->>OVS: ovn-controller programs<br/>load balancing flows

    Note over OVS: Packets to Service VIP<br/>are load balanced to endpoints<br/>using flows
```

---

## Deployment Topologies

### Single-Zone Deployment (Each Node = 1 Zone)

This is the **default** configuration.

```mermaid
graph TB
    subgraph "Cluster"
        CM[ovnkube-cluster-manager<br/>Control Plane<br/>3 replicas for HA]

        subgraph "Node 1 (Zone 1)"
            Ctrl1[ovnkube-controller]
            DB1[(Local NBDB/SBDB<br/>Standalone)]
            OVS1[OVS]
            Ctrl1 --> DB1
            DB1 --> OVS1
        end

        subgraph "Node 2 (Zone 2)"
            Ctrl2[ovnkube-controller]
            DB2[(Local NBDB/SBDB<br/>Standalone)]
            OVS2[OVS]
            Ctrl2 --> DB2
            DB2 --> OVS2
        end

        subgraph "Node N (Zone N)"
            CtrlN[ovnkube-controller]
            DBN[(Local NBDB/SBDB<br/>Standalone)]
            OVSN[OVS]
            CtrlN --> DBN
            DBN --> OVSN
        end
    end

    K8sAPI[Kubernetes API]

    K8sAPI -.->|Watches| CM
    K8sAPI -.->|Watches| Ctrl1
    K8sAPI -.->|Watches| Ctrl2
    K8sAPI -.->|Watches| CtrlN

    CM -->|Allocate subnets| K8sAPI

    OVS1 <-.->|GENEVE| OVS2
    OVS2 <-.->|GENEVE| OVSN
    OVS1 <-.->|GENEVE| OVSN

    style DB1 fill:#27AE60,color:#fff
    style DB2 fill:#27AE60,color:#fff
    style DBN fill:#27AE60,color:#fff
    style CM fill:#4A90E2,color:#fff
```

**Characteristics**:
- Each node is an independent zone
- Full isolation - database failure affects only one node
- Linear scaling - N nodes = N zones
- No database clustering or replication
- Default and recommended configuration

---

### Multi-Node-Per-Zone Deployment (Advanced)

Multiple nodes can be grouped into a single zone for specific use cases.

```mermaid
graph TB
    subgraph "Cluster"
        CM[ovnkube-cluster-manager<br/>Control Plane]

        subgraph "Zone 1 (Nodes 1-3)"
            Ctrl1[ovnkube-controller<br/>Zone 1]
            DB1[(NBDB/SBDB<br/>Zone 1<br/>Clustered RAFT)]
            OVS1[OVS - Node 1]
            OVS2[OVS - Node 2]
            OVS3[OVS - Node 3]
            Ctrl1 --> DB1
            DB1 --> OVS1
            DB1 --> OVS2
            DB1 --> OVS3
        end

        subgraph "Zone 2 (Nodes 4-6)"
            Ctrl2[ovnkube-controller<br/>Zone 2]
            DB2[(NBDB/SBDB<br/>Zone 2<br/>Clustered RAFT)]
            OVS4[OVS - Node 4]
            OVS5[OVS - Node 5]
            OVS6[OVS - Node 6]
            Ctrl2 --> DB2
            DB2 --> OVS4
            DB2 --> OVS5
            DB2 --> OVS6
        end
    end

    K8sAPI[Kubernetes API]

    K8sAPI -.->|Watches| CM
    K8sAPI -.->|Watches| Ctrl1
    K8sAPI -.->|Watches| Ctrl2

    OVS1 <-.->|GENEVE| OVS4
    OVS2 <-.->|GENEVE| OVS5
    OVS3 <-.->|GENEVE| OVS6

    style DB1 fill:#F39C12,color:#fff
    style DB2 fill:#F39C12,color:#fff
    style CM fill:#4A90E2,color:#fff
```

**Characteristics**:
- Multiple nodes share a zone (manual configuration required)
- Zone databases become clustered (RAFT within zone)
- Use case: Rack-based or datacenter-based zoning
- More complex, only for specific requirements
- **Not the default** - requires explicit configuration

---

## Scaling Characteristics

| Component | Scaling | Instances | HA Mechanism | Notes |
|-----------|---------|-----------|--------------|-------|
| **ovnkube-cluster-manager** | Vertical | 3 replicas | Leader election (K8s lease) | Lightweight, minimal CPU/memory |
| **ovnkube-controller** | Horizontal | 1 per node | N/A (active-active per zone) | Scales linearly with nodes |
| **nbdb** | Horizontal | 1 per node | N/A (standalone per node) | No RAFT overhead |
| **sbdb** | Horizontal | 1 per node | N/A (standalone per node) | Handles only 1 connection (local ovn-controller) |
| **northd** | Horizontal | 1 per node | N/A (active per zone) | Processes only local zone data |
| **ovn-controller** | Horizontal | 1 per node | N/A (active per node) | One per node required |
| **OVS** | Horizontal | 1 per node | N/A (active per node) | Data plane, one per node required |

**Scaling Benefits**:
- **Linear horizontal scaling**: Adding nodes adds zones proportionally
- **No centralized bottleneck**: Each zone is self-contained
- **Reduced blast radius**: Database failure impacts only one node
- **Better performance**: Controllers process only zone-relevant data

---

## Resource Requirements

### ovnkube-cluster-manager

- **CPU**: 100m-500m (lightweight)
- **Memory**: 256Mi-1Gi
- **Disk**: Minimal (logs only)
- **Network**: Low bandwidth (watches nodes, updates annotations)

### ovnkube-controller (per node)

- **CPU**: 200m-1 core (depends on pod churn)
- **Memory**: 512Mi-2Gi (depends on local pod count)
- **Disk**: Minimal (logs only)
- **Network**: Moderate (watches K8s API for policies/services)

### nbdb (per node)

- **CPU**: 100m-500m
- **Memory**: 256Mi-1Gi (depends on local topology complexity)
- **Disk**: 1Gi-5Gi (persistent storage for database)
- **Network**: Low (local access only)

### sbdb (per node)

- **CPU**: 100m-500m
- **Memory**: 256Mi-1Gi
- **Disk**: 1Gi-5Gi (persistent storage for database)
- **Network**: Low (local access only)

### northd (per node)

- **CPU**: 100m-300m
- **Memory**: 128Mi-512Mi
- **Disk**: Minimal
- **Network**: N/A (local NBDB ↔ SBDB)

### ovn-controller (per node)

- **CPU**: 200m-500m (depends on flow count)
- **Memory**: 256Mi-1Gi
- **Disk**: Minimal
- **Network**: Low (local SBDB access only)

### OVS (per node)

- **CPU**: 500m-4 cores (depends on traffic volume)
- **Memory**: 512Mi-2Gi
- **Disk**: Minimal
- **Network**: High (data plane packet forwarding)

---

## High Availability

### Active-Passive (Leader Election)

**ovnkube-cluster-manager**:
- 3 replicas on control plane nodes
- Leader election via Kubernetes lease
- Only one replica is active (writes to K8s API)
- Others are in standby watching for leader failure
- Automatic failover on leader crash

**Behavior**:
- Lease duration: 15 seconds
- Retry period: 2 seconds
- Failover time: ~10-20 seconds

### Active-Active (No Leader Election)

**ovnkube-controller**:
- 1 instance per node (all active)
- Each processes only its zone's pods/topology
- No coordination needed between zones
- Independent failure domains

**nbdb/sbdb**:
- 1 standalone instance per node
- No replication or clustering (default)
- Database failure affects only local node
- No quorum or RAFT overhead

**ovn-controller**:
- 1 instance per node (all active)
- Connects to local SBDB only
- Programs local OVS only

**OVS**:
- 1 instance per node (all active)
- Data plane forwarding
- Critical for network connectivity

---

## Interconnect Mode Benefits

Reference: `docs/architecture/index.md`

### 1. Stability
- **No RAFT consensus**: Eliminates split-brain issues
- **Failure isolation**: Database crash affects only one node
- **Simpler operations**: No database cluster rebalancing
- **Faster recovery**: Node restart doesn't impact other zones

### 2. Scale
- **Linear scaling**: Each SBDB handles only 1 connection (local ovn-controller)
- **No centralized bottleneck**: Each zone is independent
- **Horizontal growth**: Add nodes without database scaling concerns
- **Large clusters**: Tested at 1000+ node scale

### 3. Performance
- **Local processing**: Controllers process only zone-relevant objects
  - NetworkPolicies: Only pods in same namespace
  - Services: All services (cluster-wide load balancing)
  - EgressFirewall: Only local pods
- **Reduced latency**: No remote database calls
- **Lighter control plane**: Cluster-manager does minimal work
- **Faster pod creation**: Local NBDB writes, no RAFT commits

### 4. Security
- **Traffic containment**: ovn-controller ↔ SBDB traffic stays local to node
- **Reduced attack surface**: No exposed centralized database
- **Better isolation**: Compromised node doesn't expose other zones' topologies
- **No cross-zone database traffic**: GENEVE tunnels for data plane only

---

## Interconnect Architecture Details

### Zone Concept

A **zone** is a single OVN deployment with its own databases.

**Default**: 1 node = 1 zone
- Each node runs standalone NBDB/SBDB
- No database replication
- Full isolation

**Advanced**: N nodes = 1 zone (manual configuration)
- Multiple nodes share clustered NBDB/SBDB (RAFT within zone)
- Use case: Rack-based or datacenter-based failure domains

### Inter-Zone Connectivity

Zones are interconnected using **OVN-managed GENEVE tunnels**.

**How it works**:
1. Each zone's ovnkube-controller discovers other nodes via K8s API
2. Each zone configures its local NBDB with remote zone information
3. OVN northd creates transit switch topology
4. ovn-controller sets up GENEVE tunnels to other nodes
5. Packets between zones are encapsulated in GENEVE

**Note**: ovn-kubernetes does NOT use the `ovn-ic` daemon. The ovnkube-controller replaces ovn-ic functionality.

### Subnet Allocation

**Cluster-manager allocates** subnets upfront during node registration:
- **Pod subnet**: /24 (or configurable) for pod IPs on this node
- **Join subnet IP**: IP for node's gateway router to join switch
- **Transit subnet IP**: IP for inter-zone connectivity

**Zone controller uses** allocated subnets:
- Allocates pod IPs from pod subnet (local IPAM)
- Configures gateway router with join subnet IP
- Configures transit switch with transit subnet IP

**Benefits**:
- Distributed IP allocation (no central IPAM)
- No subnet conflicts
- Fast pod IP allocation (local only)

---

## Comparison to Central Mode (DEPRECATED)

| Aspect | Interconnect Mode (Default) | Central Mode (DEPRECATED) |
|--------|----------------------------|--------------------------|
| **Databases** | Local per node (standalone) | Centralized on control plane (RAFT cluster) |
| **ovn-controller** | Connects to local SBDB | Connects to centralized SBDB (3-5 replicas) |
| **Controllers** | ovnkube-controller per node | ovnkube-master on control plane only |
| **IPAM** | Distributed (per zone) | Centralized (ovnkube-master) |
| **Failure Domain** | Per node | Entire cluster (database) |
| **RAFT Overhead** | None | RAFT commits for every change |
| **Scale** | Linear (N nodes = N zones) | Limited by SBDB connection count |
| **Performance** | Local processing | Centralized processing of all pods |
| **Complexity** | Higher (more components per node) | Lower (centralized control) |

**Migration**: Central mode is deprecated. New clusters MUST use Interconnect mode. Existing clusters should plan migration.

---

## References

- **Previous Level**: [C1 Context Diagram](context.md) - System context
- **Next Level**: C3 Component Diagrams - controller internals:
  [Cluster Manager](components/cluster-manager.md),
  [OVN Controller](components/ovn-controller.md),
  [Node](components/node.md)
- **Architecture Details**: [docs/architecture/index.md](../../architecture/index.md)
- **Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)
- **OVN Interconnect**: https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C2 Container - Interconnect Mode |

<!-- code-validated: d1130b92a 2026-12-01 -->
