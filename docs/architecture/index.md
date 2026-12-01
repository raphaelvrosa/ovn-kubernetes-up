# OVN-Kubernetes Architecture Overview

> **Architecture Mode**: **Interconnect (DEFAULT)**
> **Last Updated**: 2026-04-16
> **Status**: Active Development

---

## ⚠️ Architecture Requirement

**ALL architecture documentation uses Interconnect Mode ONLY.**

Central Mode is **DEPRECATED** and will be removed in future releases. See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md) for mandatory requirements.

---

## Introduction

OVN-Kubernetes is a **Kubernetes networking plugin (CNI)** that provides:
- **Pod networking**: IP allocation, routing, and connectivity
- **Service load balancing**: ClusterIP, NodePort, LoadBalancer
- **Network policies**: Ingress/egress traffic control
- **Advanced features**: EgressIP, EgressFirewall, Multi-network support

**Technology Stack**:
- **OVN** (Open Virtual Network): Network virtualization control plane
- **OVS** (Open vSwitch): Software-defined data plane
- **Kubernetes**: Container orchestration

---

## Architecture Mode: Interconnect

OVN-Kubernetes **Interconnect Mode** is the **default and recommended architecture** since release 1.2.

### Key Characteristics

**Distributed Control Plane**:
- OVN databases (NBDB, SBDB) run **locally on each node**
- Each node is a "zone" (default: 1 node = 1 zone)
- No centralized RAFT database cluster
- Standalone databases per node

**Benefits**:
1. **Stability**: No RAFT split-brain, database failures isolated to single node
2. **Scale**: Linear horizontal scaling (N nodes = N zones)
3. **Performance**: Local processing, no remote database calls
4. **Security**: Infrastructure traffic contained within nodes

**Deployment**:
- **Control Plane**: `ovnkube-cluster-manager` (lightweight coordination)
- **Every Node**: `ovnkube-controller` (zone controller) + local OVN databases
- **Data Plane**: OVS on every node

See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md) for detailed requirements.

---

## C4 Architecture Model

This documentation uses the **C4 model** for architecture visualization:

```
Level 1: Context    → System in its environment
Level 2: Container  → Major components and their interactions
Level 3: Component  → Internal structure of containers
Level 4: Code       → Detailed code-level flows
```

### Navigation

**Start Here**:
- New to OVN-Kubernetes? → [C1: Context Diagram](c4/context.md)
- Want component details? → [C2: Container Diagram](c4/container.md)
- Need deep dive? → [C3: Component Diagrams](c4/components/)
- Debugging a feature? → [C4: Code Diagrams](c4/code/)

---

## C1: System Context

**File**: [c4/context.md](c4/context.md)

**What**: OVN-Kubernetes system in the Kubernetes ecosystem

**Shows**:
- External actors (Cluster Admin, App Developer)
- Kubernetes systems (API Server, etcd, Kubelet)
- OVN-Kubernetes components (high-level)
- External systems (Cloud APIs, External Networks)

**Key Diagrams**:
- System Context Diagram
- Data flows (Pod creation, Network policy enforcement)
- Deployment topology (zone architecture)

**When to read**: Getting started, understanding overall system

---

## C2: Container Breakdown

**File**: [c4/container.md](c4/container.md)

**What**: Major components within OVN-Kubernetes

**Shows**:
- **ovnkube-cluster-manager** (control plane coordination)
- **ovnkube-controller** (zone controller, per-node)
- **Local OVN databases** (NBDB, SBDB per node)
- **ovn-northd, ovn-controller** (OVN components)
- **OVS** (data plane)
- **CNI plugin** (pod network setup)

**Key Diagrams**:
- Container architecture
- Communication patterns (control plane, data plane)
- Deployment topologies (single-zone, multi-zone)
- Scaling characteristics

**When to read**: Understanding component responsibilities, troubleshooting

---

## C3: Component Deep Dive

Internal structure of major containers.

### Cluster Manager

**File**: [c4/components/cluster-manager.md](c4/components/cluster-manager.md)

**What**: Internal components of ovnkube-cluster-manager

**Shows**:
- Cluster-level controllers (Default Network, Node Allocation, EgressIP, EgressService, UDN, etc.)
- Leader election mechanism
- Subnet allocation logic
- DNS name resolution
- BGP route advertisements

**Key Diagrams**:
- Component architecture
- Node registration flow
- EgressIP assignment flow
- UserDefinedNetwork creation flow

**When to read**: Debugging cluster-wide coordination, subnet issues

---

### OVN Controller (Zone Controller)

**File**: [c4/components/ovn-controller.md](c4/components/ovn-controller.md)

**What**: Internal components of ovnkube-controller (zone controller)

**Shows**:
- 20+ components and controllers
- Pod & endpoint management
- Service load balancing (Services Controller)
- Policy enforcement (NetworkPolicy, ANP, EgressFirewall)
- Egress traffic management (EgressIP Zone, EgressQoS)
- Multi-network support (UDN)
- Zone interconnect handling

**Key Diagrams**:
- Component architecture
- Pod creation flow (CNI ADD)
- NetworkPolicy enforcement flow
- Service load balancing flow

**When to read**: Debugging pod networking, policies, services

---

### Node Infrastructure

**File**: [c4/components/node.md](c4/components/node.md)

**What**: Node-level infrastructure (OVS, kernel networking)

**Shows**:
- **ovs-vswitchd** (virtual switch daemon)
- **ovsdb-server** (OVS configuration DB)
- **OVS kernel module** (fast path)
- Network configuration managers (gateway, iptables, routing)
- Interface managers (veth, netns, bridge)
- Kernel networking (namespaces, routing tables, iptables)

**Key Diagrams**:
- Node infrastructure architecture
- Pod packet transmission (same node, different node)
- Pod external traffic (egress)

**When to read**: Debugging data plane, packet forwarding, connectivity

---

## C4: Code-Level Flows

Detailed code interactions for specific scenarios.

### Service Load Balancing

**File**: [c4/code/service-load-balancing.md](c4/code/service-load-balancing.md)

**What**: Kubernetes Service implementation using OVN Load_Balancer

**Shows**:
- Service creation flow (Services Controller)
- EndpointSlice processing
- Load_Balancer creation in NBDB
- OVN flow translation (northd)
- Packet flow (load balanced traffic)
- Session affinity (ClientIP)

**Key Code**:
- `Controller.syncService()` and `Controller.syncServiceForNetwork()` in `go-controller/pkg/ovn/controller/services/services_controller.go`
- `EnsureLBs()` in `go-controller/pkg/ovn/controller/services/loadbalancer.go`
- `libovsdbops.CreateOrUpdateLoadBalancersOps()`

**When to read**: Debugging Services, load balancing, endpoint issues

---

### EgressIP Allocation

**File**: [c4/code/egressip-allocation.md](c4/code/egressip-allocation.md)

**What**: EgressIP allocation from cluster-manager to zone controller

**Shows**:
- EgressIP Cluster Controller (node selection, assignment)
- EgressIP Zone Controller (SNAT configuration)
- Logical_Router_Policy creation (reroute)
- NAT SNAT creation
- Cloud platform integration (CloudPrivateIPConfig)
- High availability (multiple nodes)

**Key Code**:
- `egressIPClusterController.reconcileEgressIP()` and `assignEgressIPs()` in `go-controller/pkg/clustermanager/egressip_controller.go`
- `EgressIPController.reconcileEgressIP()` and `addPodEgressIPAssignment()` in `go-controller/pkg/ovn/egressip.go`
- `createReroutePolicyOps()`, `createNATRuleOps()`

**When to read**: Debugging EgressIP, SNAT, egress traffic

---

## Component Hierarchy

```
OVN-Kubernetes System
│
├── Control Plane (ovnkube-cluster-manager)
│   ├── Default Network Cluster Controller
│   ├── Node Allocation Controller
│   ├── EgressIP Cluster Controller
│   ├── EgressService Controller
│   ├── UDN Controller
│   ├── EndpointSlice Mirror Controller
│   ├── DNS Name Resolver Controller
│   ├── Network Connect Controller
│   ├── Route Advertisements Controller
│   ├── Managed BGP, No-Overlay, Uplink and VTEP Controllers (feature-gated)
│   ├── (shared: Status Manager, Network Manager)
│
├── Zone Controller (ovnkube-controller, per-node)
│   ├── Pod handling (LSP creation, IP allocation)
│   ├── Services Controller (Load Balancing)
│   ├── Network Policy Controller
│   ├── Admin Network Policy Controller
│   ├── Egress Firewall Controller
│   ├── EgressIP Zone Controller
│   ├── EgressService Zone Controller
│   ├── EgressQoS Controller
│   ├── NetworkQoS Controller
│   ├── UDN Layer2 Zone Controller
│   ├── UDN Layer3 Zone Controller
│   ├── UDN Localnet Zone Controller
│   ├── UDN Enabled Services Controller
│   ├── Network Connect Zone Controller
│   ├── APB Route Zone Controller
│   ├── Unidling Controller
│   ├── Multicast support
│   ├── Route Import Controller
│   ├── Zone Interconnect Handler
│   └── Zone Chassis Handler
│
├── Node Controllers (per-node)
│   ├── Default Node Network Controller
│   ├── Gateway Controller
│   ├── CNI Server
│   ├── EgressIP Node Controller
│   ├── EgressService Node Controller
│   ├── EVPN Node Controller
│   ├── EVPN Pod Controller
│   ├── APB Route Node Controller
│   └── UserDefinedNode Network Controller
│
├── OVN Infrastructure (per-node)
│   ├── nbdb (Local OVN Northbound DB, standalone)
│   ├── sbdb (Local OVN Southbound DB, standalone)
│   ├── northd (NBDB → SBDB translator)
│   └── ovn-controller (Flow programming)
│
└── Data Plane (per-node)
    ├── ovs-vswitchd (Virtual switch daemon)
    ├── ovsdb-server (OVS config DB)
    ├── OVS kernel module (Fast path)
    └── Kernel networking (veth, netns, iptables, routing)
```

---

## Data Flow Examples

### Pod-to-Pod (Same Node)

```
Pod A → veth → OVS br-int → OVS flows (local) → veth → Pod B
```

**Latency**: < 50 µs
**Components**: OVS only (no tunnel, no routing)

---

### Pod-to-Pod (Different Node)

```
Pod A → veth → OVS br-int (Node 1) → GENEVE tunnel →
OVS br-int (Node 2) → veth → Pod B
```

**Latency**: 100-500 µs
**Components**: OVS + tunnel encapsulation/decapsulation

---

### Pod-to-Service (ClusterIP)

```
Pod A → OVS br-int → Load_Balancer flow (select backend) →
DNAT to backend pod IP → (same as Pod-to-Pod)
```

**Latency**: +10-20 µs (load balancing overhead)
**Components**: OVS + OVN Load_Balancer

---

### Pod-to-External (with EgressIP)

```
Pod A (Node 1) → OVS → Gateway Router → Logical_Router_Policy (reroute) →
GENEVE tunnel to EgressIP node → Gateway Router (Node 2) →
NAT SNAT (to EgressIP) → Physical NIC → Internet
```

**Latency**: +100-200 µs (reroute + tunnel + SNAT)
**Components**: OVS + OVN routing + NAT

---

## Interconnect Mode vs Central Mode

| Aspect | Interconnect Mode (DEFAULT) | Central Mode (DEPRECATED) |
|--------|----------------------------|--------------------------|
| **Databases** | Local per node (standalone) | Centralized (RAFT cluster) |
| **ovn-controller** | Connects to local SBDB | Connects to centralized SBDB |
| **Controllers** | ovnkube-controller per node | ovnkube-master on control plane |
| **IPAM** | Distributed (per zone) | Centralized |
| **Failure Domain** | Per node | Entire cluster |
| **RAFT Overhead** | None | RAFT commits for every change |
| **Scale** | Linear (N nodes = N zones) | Limited by SBDB connections |
| **Performance** | Local processing | Centralized processing |
| **Status** | **DEFAULT** | **DEPRECATED** |

**Migration**: Central mode is deprecated. All new deployments MUST use Interconnect mode.

---

## Deployment Patterns

### Standard Deployment (Each Node = 1 Zone)

**Default and recommended**:
- Each node runs full OVN stack (controller + databases)
- Maximum isolation and simplicity
- Linear scaling

**Pods**:
- **Control Plane**: `ovnkube-control-plane` (ovnkube-cluster-manager)
- **All Nodes**: `ovnkube-node` (ovnkube-controller + nbdb + sbdb + northd + ovn-controller)
- **All Nodes**: `ovs-node` (ovs-daemons)

---

### Multi-Node-Per-Zone (Advanced)

**Multiple nodes share a zone**:
- Zone databases become clustered (RAFT within zone)
- Use case: Rack-based or datacenter-based zoning
- More complex, requires manual configuration

**Not the default** - only for specific requirements.

---

## Key Technologies

### OVN (Open Virtual Network)

**What**: Network virtualization control plane

**Components**:
- **NBDB** (Northbound DB): Stores logical network topology (switches, routers, ports)
- **SBDB** (Southbound DB): Stores physical bindings and flows
- **northd**: Translates NBDB logical config to SBDB physical flows
- **ovn-controller**: Programs OVS with flows from SBDB

**Benefits**: Declarative networking, powerful ACLs, built-in load balancing

---

### OVS (Open vSwitch)

**What**: Software-defined data plane

**Components**:
- **ovs-vswitchd**: Userspace daemon for packet forwarding
- **ovsdb-server**: Configuration database
- **Kernel module**: Fast path for packet processing

**Features**: OpenFlow, GENEVE tunnels, connection tracking, NAT

---

### GENEVE (Generic Network Virtualization Encapsulation)

**What**: Overlay network tunnel protocol

**Why**: Allows pod-to-pod communication across nodes without requiring routable pod IPs

**Encapsulation**:
```
[Outer IP Header (Node 1 → Node 2)]
[UDP Header (port 6081)]
[GENEVE Header]
[Inner IP Header (Pod A → Pod B)]
[Payload]
```

**MTU**: Pod MTU typically 1400 (1500 - 100 for GENEVE overhead)

---

## Performance Characteristics

### Latency

| Path | Typical Latency |
|------|-----------------|
| Pod → Pod (same node) | < 50 µs |
| Pod → Pod (different node) | 100-500 µs |
| Pod → Service (same node backend) | < 100 µs |
| Pod → Service (different node backend) | 200-600 µs |
| Pod → External | 1-10 ms |

### Throughput

| Path | Typical Throughput |
|------|-------------------|
| Pod → Pod (same node) | 10-40 Gbps |
| Pod → Pod (different node) | 1-10 Gbps |
| Pod → External | 1-10 Gbps |

**Optimization**: Use DPDK for OVS to achieve near line-rate (40 Gbps+)

---

## Scaling Limits

| Resource | Limit | Notes |
|----------|-------|-------|
| **Nodes** | 1000+ | Tested at scale |
| **Pods per node** | 250 | Default, configurable |
| **Services** | 10,000+ | Each creates 1-3 Load_Balancers |
| **Endpoints per Service** | 1,000+ | OVN scales well |
| **NetworkPolicies** | 1,000+ | Per-zone processing |
| **EgressIPs** | 100+ | Limited by node capacity |

---

## Security Model

### Trust Boundaries

**Trusted**:
- Kubernetes control plane (API Server, etcd)
- OVN-Kubernetes controllers (cluster-manager, ovnkube-controller)
- OVN databases (NBDB, SBDB)

**Semi-Trusted**:
- OVS data plane (programmed by trusted controllers)

**Untrusted**:
- User workloads (pods)
- External networks

### Security Features

- **Network Policies**: Isolate pod traffic (ingress/egress)
- **Admin Network Policies**: Cluster-wide enforcement
- **Egress Firewalls**: Control outbound traffic
- **Zone Isolation**: Database failure doesn't expose other zones
- **Local Database Access**: Reduced attack surface (no remote DB access)

---

## Monitoring & Observability

### Metrics

**Exposed on**:
- ovnkube-cluster-manager: port 9109 (`/metrics`)
- ovnkube-controller: port 9108 (`/metrics`)
- ovnkube-node: port 9107 (`/metrics`)

**Key Metrics**:
- `ovnkube_clustermanager_leader_status`: Leader election status
- `ovnkube_controller_pod_creation_latency`: Pod network setup latency
- `ovnkube_controller_service_sync_duration`: Service reconciliation duration
- `ovnkube_node_cni_request_duration`: CNI ADD/DEL duration

### Logs

**Log Levels**: `0` (info), `2` (debug), `4` (trace)

**Key Logs**:
- ovnkube-controller: Pod events, Service events, Policy events
- ovnkube-node: CNI ADD/DEL, OVS port management
- ovnkube-cluster-manager: Subnet allocation, EgressIP assignment

---

## Troubleshooting Entry Points

### Pod Connectivity Issues

1. [C3: OVN Controller](c4/components/ovn-controller.md) - Pod Controller
2. [C3: Node Infrastructure](c4/components/node.md) - veth, OVS
3. Check CNI logs: `kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller`

### Service Not Working

1. [C4: Service Load Balancing](c4/code/service-load-balancing.md)
2. Check Load_Balancer: `ovn-nbctl list Load_Balancer`
3. Check endpoints: `kubectl get endpointslices`

### NetworkPolicy Not Enforcing

1. [C3: OVN Controller](c4/components/ovn-controller.md) - NetworkPolicy Controller
2. Check ACLs: `ovn-nbctl list ACL`
3. Check Address_Sets: `ovn-nbctl list Address_Set`

### EgressIP Not Working

1. [C4: EgressIP Allocation](c4/code/egressip-allocation.md)
2. Check assignment: `kubectl get egressip -o yaml`
3. Check reroute policy: `ovn-nbctl find Logical_Router_Policy priority=101`
4. Check NAT: `ovn-nbctl find NAT type=snat`

---

## Feature Documentation

Detailed feature documentation (Week 5+ deliverables):

### Networking Features

- **Pod Networking** → [Pod Networking](features/pod-networking.md)
- **Service Load Balancing** → [C4: Service Load Balancing](c4/code/service-load-balancing.md)
- **Network Policies** → [Network Policies](features/network-policies.md)
- **Admin Network Policies** (TBD)
- **Multicast** (TBD)

### Egress Features

- **EgressIP** → [C4: EgressIP Allocation](c4/code/egressip-allocation.md)
- **EgressFirewall** → [Egress Firewall](features/egress-firewall.md)
- **EgressQoS** (TBD)
- **EgressService** (TBD)

### Multi-Network Features

- **User-Defined Networks** (TBD)
- **Network Segmentation** (TBD)
- **Multi-Homing** (TBD)

### Advanced Features

- **Admin Policy Based Routes** (TBD)
- **Route Advertisements (BGP)** (TBD)
- **Hybrid Overlay** (TBD)

---

## API Reference

CRD documentation (Week 13+ deliverables):

- [EgressIP](../api-reference/egress-ip-api-spec.md)
- [EgressFirewall](../api-reference/egress-firewall-api-spec.md)
- [AdminNetworkPolicy](../features/network-security-controls/admin-network-policy.md)
- [UserDefinedNetwork](../api-reference/userdefinednetwork-api-spec.md)
- [RouteAdvertisements](../api-reference/routeadvertisements-api-spec.md)

---

## Design Documents

Architecture decision records and design docs:

- [Architecture Requirements](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md) - **MANDATORY Interconnect Mode**
- [Architecture Design](../architecture/index.md) - Detailed Interconnect Mode explanation
- [OVN Interconnect](https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html) - OVN feature

**ADRs** (Architecture Decision Records):
- [ADR-001: Interconnect Mode Only](adr/ADR-001-interconnect-mode-only.md) - Central Mode deprecated, Interconnect Mode is the only supported architecture
- [ADR-002: Zone Configuration Strategies](adr/ADR-002-zone-configuration-strategies.md) - Single-node zones (default) vs. multi-node zones (advanced)
- [ADR-003: Multi-Zone Deployments](adr/ADR-003-multi-zone-deployments.md) - Implementation guide for multi-node zone configuration

---

## Contributing

Want to contribute to architecture documentation?

- [Documentation Style Guide](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/STYLE_GUIDE.md)
- [Contributing Guidelines](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/CONTRIBUTING_DOCS.md)
- [Controller Template](../templates/controller-template.md)
- [CRD Template](../templates/crd-template.md)

---

## Additional Resources

### External Documentation

- **OVN**: https://www.ovn.org/
- **OVS**: https://www.openvswitch.org/
- **Kubernetes Networking**: https://kubernetes.io/docs/concepts/services-networking/
- **GENEVE**: https://datatracker.ietf.org/doc/html/rfc8926

### Code Repository

- **GitHub**: https://github.com/ovn-org/ovn-kubernetes
- **Issues**: https://github.com/ovn-org/ovn-kubernetes/issues

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial architecture overview (Interconnect Mode) |

---

**Next Steps**:

1. **New to OVN-Kubernetes?** → Start with [C1: Context Diagram](c4/context.md)
2. **Want to understand components?** → Read [C2: Container Diagram](c4/container.md)
3. **Deep dive into controllers?** → Explore [C3: Component Diagrams](c4/components/)
4. **Debugging a specific feature?** → Check [C4: Code Diagrams](c4/code/)

<!-- code-validated: d1130b92a 2026-12-01 -->
