# C1: System Context Diagram

> **Level**: Context (C1)
> **Last Updated**: 2026-04-16
> **Architecture Mode**: **Interconnect (DEFAULT)**
> **Description**: Shows ovn-kubernetes within the Kubernetes ecosystem

---

## ⚠️ Architecture Note

This documentation uses **Interconnect Mode** (default, distributed architecture).

**Central Mode is DEPRECATED** and will be removed. See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md).

---

## Overview

This diagram shows how **OVN-Kubernetes** (Interconnect Mode) fits within the Kubernetes ecosystem and interacts with external systems.

**Key Characteristics**:
- **Distributed control plane** - databases and controllers run per-node
- **Zone-based architecture** - each node is a zone (default)
- **Local databases** - no centralized Raft cluster
- **Better stability, scale, and performance**

---

## System Context Diagram

```mermaid
graph TB
    subgraph "External Users"
        Admin[👤 Cluster Administrator<br/>Configures network policies,<br/>CRDs, and cluster resources]
        AppDev[👤 Application Developer<br/>Deploys workloads<br/>and services]
    end

    subgraph "Kubernetes Control Plane"
        K8sAPI[Kubernetes API Server<br/>📊 Cluster state management]
        etcd[(etcd<br/>💾 Cluster data store)]
        Kubelet[Kubelet<br/>🖥️ Node agent<br/>Pod lifecycle management]
    end

    subgraph "OVN-Kubernetes System - Interconnect Mode"
        direction TB
        ClusterMgr[ovnkube-cluster-manager<br/>🎯 Cluster coordination<br/>Subnet allocation, zone management]
        ZoneCtrl[ovnkube-controller zones<br/>⚙️ Zone controllers per node<br/>Network topology, policies]
        LocalDB[(Local OVN Databases<br/>💾 Per-node NBDB/SBDB<br/>Standalone, no Raft)]
        DataPlane[OVS Data Plane<br/>🔀 Per-node packet forwarding]
    end

    subgraph "External Connectivity"
        ExtNet[External Networks<br/>🌐 Internet, corporate networks]
        Cloud[Cloud Provider APIs<br/>☁️ AWS, Azure, GCP]
    end

    %% User interactions
    Admin -->|Creates CRDs, policies| K8sAPI
    AppDev -->|Deploys Pods, Services| K8sAPI

    %% Kubernetes interactions
    K8sAPI <-->|State storage| etcd
    K8sAPI -->|Watch: Nodes, CRDs| ClusterMgr
    K8sAPI -->|Watch: Pods, Services,<br/>Endpoints, Policies| ZoneCtrl
    Kubelet -->|CNI ADD/DEL requests| ZoneCtrl

    %% OVN-Kubernetes internal
    ClusterMgr -->|Allocates subnets,<br/>node IDs| K8sAPI
    ZoneCtrl -->|Configures topology| LocalDB
    ZoneCtrl -->|Updates status| K8sAPI
    LocalDB -->|Programs flows| DataPlane

    %% External connectivity
    DataPlane <-->|GENEVE tunnels| DataPlane
    DataPlane <-->|Traffic| ExtNet
    ZoneCtrl -.->|EgressIP cloud integration| Cloud

    %% Styling
    classDef ovnk fill:#4A90E2,stroke:#2E5C8A,stroke-width:3px,color:#fff
    classDef k8s fill:#326CE5,stroke:#1A4D8F,stroke-width:2px,color:#fff
    classDef user fill:#27AE60,stroke:#1E8449,stroke-width:2px,color:#fff
    classDef external fill:#95A5A6,stroke:#7F8C8D,stroke-width:2px

    class ClusterMgr,ZoneCtrl,LocalDB,DataPlane ovnk
    class K8sAPI,etcd,Kubelet k8s
    class Admin,AppDev user
    class ExtNet,Cloud external
```

---

## Components

### Users & Actors

| Actor | Role | Interaction |
|-------|------|-------------|
| **Cluster Administrator** | Manages cluster networking | Creates network CRDs (EgressIP, EgressFirewall, NetworkPolicy, etc.) |
| **Application Developer** | Deploys applications | Creates Pods and Services requiring network connectivity |

### Kubernetes Systems

| System | Purpose | Interaction with OVN-Kubernetes |
|--------|---------|--------------------------------|
| **Kubernetes API Server** | Cluster control plane | Provides watch API for Pods, Services, Nodes, CRDs |
| **etcd** | Kubernetes data store | Stores cluster state (read by K8s API, not directly by OVN-K) |
| **Kubelet** | Node agent | Invokes CNI (ovnkube-controller) for pod network setup |

### OVN-Kubernetes System (Interconnect Mode)

| Component | Deployment | Purpose |
|-----------|------------|---------|
| **ovnkube-cluster-manager** | Control plane nodes | Cluster-wide coordination: subnet allocation, node ID assignment, zone status consolidation |
| **ovnkube-controller zones** | Every node (per-zone controller) | Translates K8s objects to OVN topology, manages local network configuration |
| **Local OVN Databases** | Every node (NBDB + SBDB) | Per-node local databases (standalone, no RAFT) storing zone-specific topology |
| **OVS Data Plane** | Every node | Software switch for packet forwarding and GENEVE tunnel management |

### External Systems

| System | Purpose | Integration |
|--------|---------|-------------|
| **External Networks** | Connectivity to outside world | Destination for egress, source for ingress traffic |
| **Cloud Provider APIs** | Cloud integration | Used for EgressIP secondary IP allocation (AWS, Azure, GCP) |

---

## Key Architecture Characteristics

### Distributed Control Plane

```mermaid
graph LR
    subgraph "Traditional (Centralized)"
        direction TB
        C1[All Nodes] -->|Connect to| DB1[(Central Database<br/>RAFT Cluster)]
    end

    subgraph "Interconnect (Distributed)"
        direction TB
        N1[Node 1] --> DB2[(Local DB)]
        N2[Node 2] --> DB3[(Local DB)]
        N3[Node N] --> DB4[(Local DB)]
    end

    style DB1 fill:#E74C3C
    style DB2,DB3,DB4 fill:#27AE60
```

**Benefits**:
- **Stability**: No RAFT split-brain, failures isolated to single node
- **Scale**: Linear scaling - each node manages only itself
- **Performance**: Reduced data processing per controller
- **Security**: Traffic contained within nodes

---

## Data Flows

### Pod Creation Flow (Interconnect Mode)

```mermaid
sequenceDiagram
    participant Dev as App Developer
    participant API as Kubernetes API
    participant CM as Cluster Manager
    participant ZC as Zone Controller<br/>(ovnkube-controller)
    participant Kubelet
    participant LocalDB as Local OVN DB
    participant OVS

    Dev->>API: kubectl create pod
    API->>CM: Pod Create Event
    Note over CM: Subnet already allocated<br/>to this node
    API->>ZC: Pod Create Event (watch)
    ZC->>LocalDB: Allocate IP, Create LSP
    LocalDB-->>ZC: IP allocated
    API->>Kubelet: Schedule Pod to node
    Kubelet->>ZC: CNI ADD request
    ZC->>LocalDB: Configure LSP
    LocalDB->>OVS: Program flows
    ZC->>Kubelet: Network ready (IP, gateway)
    Kubelet->>API: Pod Running
```

### Network Policy Enforcement Flow

```mermaid
sequenceDiagram
    participant Admin as Cluster Admin
    participant API as Kubernetes API
    participant ZC as Zone Controller
    participant LocalDB as Local NBDB/SBDB
    participant OVS

    Admin->>API: Create EgressFirewall
    API->>ZC: EgressFirewall Event (all zones)
    ZC->>LocalDB: Create ACLs for local pods
    LocalDB->>LocalDB: northd translates to flows
    LocalDB->>OVS: ovn-controller programs flows
    ZC->>API: Update Status: Ready
```

---

## Deployment Topology (Interconnect)

### Zone Architecture

```mermaid
graph TB
    subgraph "Zone 1 (Node 1)"
        ZC1[ovnkube-controller]
        DB1[(NBDB/SBDB<br/>Standalone)]
        OVS1[OVS]
        ZC1 --> DB1
        DB1 --> OVS1
    end

    subgraph "Zone 2 (Node 2)"
        ZC2[ovnkube-controller]
        DB2[(NBDB/SBDB<br/>Standalone)]
        OVS2[OVS]
        ZC2 --> DB2
        DB2 --> OVS2
    end

    subgraph "Zone N (Node N)"
        ZC3[ovnkube-controller]
        DB3[(NBDB/SBDB<br/>Standalone)]
        OVS3[OVS]
        ZC3 --> DB3
        DB3 --> OVS3
    end

    CM[ovnkube-cluster-manager<br/>Control Plane]
    K8sAPI[Kubernetes API]

    K8sAPI -.->|Watches| CM
    K8sAPI -.->|Watches| ZC1
    K8sAPI -.->|Watches| ZC2
    K8sAPI -.->|Watches| ZC3

    OVS1 <-.->|GENEVE| OVS2
    OVS2 <-.->|GENEVE| OVS3
    OVS1 <-.->|GENEVE| OVS3

    style DB1,DB2,DB3 fill:#27AE60,color:#fff
    style CM fill:#4A90E2,color:#fff
```

**Key Points**:
- Each node = 1 zone (default)
- Each zone has local standalone databases
- Zones interconnect via GENEVE tunnels
- No database replication or RAFT

---

## Boundaries & Constraints

### System Boundary

**Inside OVN-Kubernetes (Interconnect) control**:
- Per-zone network topology
- Zone-local policies and ACLs
- Pod IP allocation within assigned subnets
- Service load balancing
- Inter-zone connectivity (GENEVE)

**Outside OVN-Kubernetes control**:
- Kubernetes API and scheduler
- Physical network infrastructure
- Subnet allocation to nodes (done by cluster-manager)
- External networks and routing

### Architecture Constraints

| Constraint | Impact | Reason |
|------------|--------|--------|
| **One zone per node (default)** | Each node runs full OVN stack | Simplified deployment, maximum isolation |
| **Local databases only** | No cross-node database access | Performance, failure isolation |
| **Subnet pre-allocation** | Cluster manager assigns subnets upfront | Enables distributed IP allocation |
| **GENEVE for inter-zone** | Tunnel overhead in packet size | OVN standard for network virtualization |

---

## External Dependencies

| Dependency | Version | Purpose | Criticality | Notes |
|------------|---------|---------|-------------|-------|
| Kubernetes API | 1.24+ | Resource watches, status updates | **Critical** | Must support CRD v1 |
| OVN | 22.03+ | Network virtualization | **Critical** | Interconnect features required |
| Open vSwitch | 2.17+ | Data plane | **Critical** | GENEVE tunnel support |
| Cloud Provider SDK | Varies | EgressIP cloud integration | Optional | AWS, Azure, GCP |

---

## Security Context

### Trust Boundaries

```mermaid
graph TB
    subgraph "Trusted - Control Plane"
        K8s[Kubernetes API]
        CM[Cluster Manager]
        etcd[(etcd)]
    end

    subgraph "Trusted - Zone Controllers"
        ZC[ovnkube-controller<br/>per node]
        DB[(Local DB<br/>per node)]
    end

    subgraph "Semi-Trusted - Data Plane"
        OVS[OVS per node]
    end

    subgraph "Untrusted"
        Pods[User Workloads]
        ExtNet[External Networks]
    end

    ZC -.->|Enforces policies| OVS
    OVS -.->|Isolates| Pods
    Pods <-.->|Filtered traffic| ExtNet

    style Pods,ExtNet fill:#E74C3C,color:#fff
    style ZC,DB fill:#27AE60,color:#fff
```

**Security Features**:
- Network policies isolate untrusted workloads
- Egress firewalls control outbound traffic
- Admin network policies provide cluster-wide enforcement
- Zone isolation contains breaches
- Local database access reduces attack surface

---

## Interconnect Mode Benefits

Reference: `docs/architecture/index.md`

### 1. Stability
- **No RAFT**: Eliminates split-brain and consensus issues
- **Failure isolation**: Database failure affects only one node
- **Simpler operations**: No cluster rebalancing

### 2. Scale
- **Linear scaling**: Each SBDB handles 1 connection (local ovn-controller)
- **No bottleneck**: No centralized database
- **Horizontal growth**: Add nodes without database scaling concerns

### 3. Performance
- **Local processing**: Controller processes only node-relevant objects
- **Reduced latency**: No remote database calls
- **Lighter control plane**: Cluster manager does minimal work

### 4. Security
- **Traffic containment**: ovn-controller ↔ SBDB traffic stays local
- **Reduced chatter**: No cross-node infrastructure traffic for DB
- **Better isolation**: Compromised node doesn't expose other nodes' topologies

---

## References

- **Next Level**: [C2 Container Diagram](container.md) - Component breakdown
- **Architecture Details**: [docs/architecture/index.md](../../architecture/index.md)
- **Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)
- **OVN Interconnect**: https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html
- **Kubernetes Networking**: https://kubernetes.io/docs/concepts/services-networking/

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C1 Context - Interconnect Mode |

<!-- code-validated: d1130b92a 2026-12-01 -->
