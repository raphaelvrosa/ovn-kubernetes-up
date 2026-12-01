# C3: Node Infrastructure Component Diagram

> **Level**: Component (C3)
> **Last Updated**: 2026-04-16
> **Parent Container**: ovs-node pod + node-level components
> **Description**: Node-level infrastructure components for data plane and local networking

---

## Overview

This diagram shows the node-level infrastructure components that enable OVN-Kubernetes networking on each node. These components are separate from the ovnkube-controller (zone controller) and focus on the data plane and low-level networking.

**Key Components**:
- **ovs-node pod**: OVS data plane (ovs-daemons container)
- **Node-level managers**: iptables, gateway, network namespaces
- **Kernel components**: veth pairs, network namespaces, routing tables

---

## Component Diagram

```mermaid
graph TB
    subgraph "ovs-node Pod (Per Node)"
        direction TB

        subgraph "ovs-daemons Container"
            OVSVSwitchd[ovs-vswitchd<br/>🔀 Virtual Switch Daemon<br/>Packet forwarding]
            OVSDBServer[ovsdb-server<br/>💾 OVS Configuration DB<br/>Bridge, port, interface config]
            KernelModule[OVS Kernel Module<br/>⚡ Fast Path<br/>In-kernel packet processing]
        end
    end

    subgraph "ovnkube-node Pod Components (Node-Level)"
        direction TB

        subgraph "Network Configuration Managers"
            GatewayManager[Gateway Manager<br/>🚪 Gateway Configuration<br/>Shared/Local gateway modes]
            IPTablesManager[iptables/nftables Manager<br/>🔥 Firewall Rules<br/>NAT, masquerading, port forwarding]
            RoutingManager[Routing Manager<br/>🗺️ Routing Tables<br/>Policy routing, static routes]
        end

        subgraph "Interface Managers"
            VethManager[Veth Manager<br/>🔗 veth Pair Creation<br/>Pod ↔ OVS connectivity]
            NetNSManager[Network Namespace Manager<br/>📦 Pod netns Configuration<br/>IP, routes, DNS]
            BridgeManager[Bridge Manager<br/>🌉 br-int Management<br/>OVS bridge setup]
        end
    end

    subgraph "Kernel Networking"
        direction TB

        NetNS[Network Namespaces<br/>📦 Per-pod isolation<br/>Separate network stacks]
        VethPairs[veth Pairs<br/>🔗 Virtual Ethernet<br/>Pod ↔ host connectivity]
        RoutingTable[Routing Tables<br/>🗺️ Kernel routing<br/>Main, local, policy tables]
        IPTablesRules[iptables/nftables Rules<br/>🔥 Firewall & NAT<br/>DNAT, SNAT, masquerading]
    end

    subgraph "Physical Network"
        direction TB
        PhysNIC[Physical NIC<br/>🌐 eth0/ens0<br/>Node network connectivity]
        TunnelEndpoints[GENEVE Tunnel Endpoints<br/>🔀 Inter-node tunnels<br/>Overlay network]
    end

    %% OVS internal flow
    OVSVSwitchd <-->|Read config| OVSDBServer
    OVSVSwitchd <-->|Program flows| KernelModule

    %% OVN Controller → OVS
    OVNController[ovn-controller<br/>From ovnkube-node] -->|OpenFlow| OVSVSwitchd
    OVNController -.->|Query| OVSDBServer

    %% Gateway Manager
    GatewayManager -->|Configure bridge ports| BridgeManager
    GatewayManager -->|Setup routing| RoutingManager
    GatewayManager -->|Setup NAT rules| IPTablesManager

    %% Pod Setup (CNI)
    CNIServer[CNI Server<br/>From ovnkube-node] -->|Create veth| VethManager
    CNIServer -->|Configure netns| NetNSManager
    CNIServer -->|Add OVS port| BridgeManager

    %% Veth Manager
    VethManager -->|Create veth pair| VethPairs
    VethManager -->|Move to netns| NetNS

    %% Network Namespace Manager
    NetNSManager -->|Create netns| NetNS
    NetNSManager -->|Set IP address| VethPairs
    NetNSManager -->|Add routes| RoutingTable

    %% Bridge Manager
    BridgeManager -->|Add port| OVSDBServer
    BridgeManager -->|Query ports| OVSDBServer

    %% iptables Manager
    IPTablesManager -->|Program rules| IPTablesRules

    %% Routing Manager
    RoutingManager -->|Add routes| RoutingTable
    RoutingManager -->|Policy routing| RoutingTable

    %% OVS to Kernel
    KernelModule <-->|Packets| VethPairs
    KernelModule <-->|Tunnel traffic| TunnelEndpoints

    %% Physical Network
    TunnelEndpoints <-->|GENEVE/UDP| PhysNIC
    RoutingTable -->|Forward| PhysNIC
    IPTablesRules -.->|Filter/NAT| PhysNIC

    %% Styling
    classDef ovs fill:#FADBD8,stroke:#E74C3C,stroke-width:3px,color:#000
    classDef manager fill:#FFF4E6,stroke:#F39C12,stroke-width:2px,color:#000
    classDef kernel fill:#E8F8F5,stroke:#27AE60,stroke-width:2px,color:#000
    classDef physical fill:#D6EAF8,stroke:#2874A6,stroke-width:2px,color:#000
    classDef controller fill:#F4ECF7,stroke:#8E44AD,stroke-width:2px,color:#000

    class OVSVSwitchd,OVSDBServer,KernelModule ovs
    class GatewayManager,IPTablesManager,RoutingManager,VethManager,NetNSManager,BridgeManager manager
    class NetNS,VethPairs,RoutingTable,IPTablesRules kernel
    class PhysNIC,TunnelEndpoints physical
    class OVNController,CNIServer controller
```

---

## Components

### ovs-node Pod

#### ovs-vswitchd

**Purpose**: Virtual switch daemon for packet forwarding

**Technology**: C
**Deployment**: 1 per node (DaemonSet, ovs-node pod)

**Responsibilities**:
1. **Packet Forwarding**:
   - Processes packets matching OpenFlow rules
   - Fast path: Forwards to kernel module for caching
   - Slow path: Userspace processing for complex flows

2. **Flow Management**:
   - Receives OpenFlow rules from ovn-controller
   - Programs flows into kernel module
   - Manages flow table cache

3. **Tunnel Management**:
   - Creates GENEVE tunnel endpoints
   - Encapsulates/decapsulates tunnel traffic
   - Maintains tunnel state

4. **Bridge Management**:
   - Manages OVS bridges (br-int, br-ex if used)
   - Handles port additions/deletions
   - Monitors port state

**Key Bridges**:
- **br-int**: Integration bridge, connects all pod veth pairs and tunnel ports
- **br-ex**: External bridge (optional, for local gateway mode or physical network access)

**Configuration**: Stored in ovsdb-server

**Code**: Native OVS component (not ovn-kubernetes)

---

#### ovsdb-server

**Purpose**: Store OVS configuration (bridges, ports, interfaces)

**Technology**: OVSDB
**Deployment**: 1 per node (inside ovs-daemons container)

**Schema**:
- `Bridge`: OVS bridges (br-int, br-ex)
- `Port`: Bridge ports (veth, tunnel, internal)
- `Interface`: Network interfaces (configuration, statistics)
- `Open_vSwitch`: Global OVS configuration

**Managed By**:
- ovnkube-controller (adds/removes ports)
- ovn-controller (queries interfaces)
- ovs-vswitchd (queries configuration)

**Access**:
- Local socket: `/var/run/openvswitch/db.sock`
- TCP (if enabled): 6640

**Code**: Native OVS component

---

#### OVS Kernel Module

**Purpose**: Fast path packet forwarding in kernel space

**Technology**: Linux kernel module
**Module Name**: `openvswitch.ko`

**Responsibilities**:
1. **Fast Path Forwarding**:
   - Caches frequently-used flows
   - Forwards packets without userspace involvement
   - 10x-100x faster than userspace

2. **Upcalls**:
   - Sends first packet of new flow to ovs-vswitchd (upcall)
   - ovs-vswitchd installs cached flow in kernel
   - Subsequent packets use cached flow

3. **Tunnel Processing**:
   - GENEVE encapsulation/decapsulation
   - Tunnel checksum offload (if hardware supports)

**Performance**: Critical for data plane performance

**Alternative**: DPDK for even higher performance (userspace, bypasses kernel)

---

### Network Configuration Managers

These managers run inside the ovnkube-controller container (part of ovnkube-node pod) but manage node-level networking.

#### Gateway Manager

**Purpose**: Configure node gateway for pod ↔ external traffic

**Modes**:

1. **Shared Gateway Mode** (default):
   - Single gateway router per node
   - All pods share the gateway
   - Gateway router connects to br-int and external network

2. **Local Gateway Mode**:
   - Still one gateway router per node
   - Pod egress traffic leaves OVN through the management port and is routed by the host stack

**Responsibilities**:
1. **Gateway Router Setup**:
   - Creates gateway router ports in OVN
   - Configures gateway IP address
   - Sets up gateway MAC

2. **Bridge Configuration**:
   - Configures br-int for gateway connectivity
   - Optionally configures br-ex for physical network

3. **Routing**:
   - Adds routes for pod subnet via gateway
   - Configures default route for pods

4. **NAT** (for external connectivity):
   - Configures masquerading for pod → internet traffic
   - Uses iptables or nftables

**Code**: node side in `go-controller/pkg/node/gateway.go`, `go-controller/pkg/node/gateway_init.go`, `go-controller/pkg/node/gateway_shared_intf.go` and `go-controller/pkg/node/gateway_localnet.go`, with bridge configuration in `go-controller/pkg/node/bridgeconfig/`. The OVN gateway router itself is created by the zone controller in `go-controller/pkg/ovn/gateway.go`.

---

#### iptables/nftables Manager

**Purpose**: Manage firewall and NAT rules

**Responsibilities**:
1. **Masquerading** (SNAT):
   - Masquerade pod traffic to external networks
   - Rule: `-A POSTROUTING -s <pod-subnet> -j MASQUERADE`

2. **Service NodePort**:
   - DNAT traffic to NodePort to Service ClusterIP
   - Rule: `-A PREROUTING -p tcp --dport <nodeport> -j DNAT --to <clusterip>:<port>`

3. **Hairpin NAT**:
   - Allow pods to access Services via NodePort on same node
   - Rule: `-A POSTROUTING -s <pod-ip> -d <pod-ip> -j MASQUERADE`

4. **EgressIP SNAT**:
   - SNAT pod traffic to EgressIP
   - Rule: `-A POSTROUTING -s <pod-ip> -j SNAT --to <egressip>`

5. **Gateway Flows**:
   - Forward traffic between br-int and external network

**Tables Used**:
- **filter**: Packet filtering
- **nat**: SNAT, DNAT
- **mangle**: Packet modification (DSCP marking)

**Code**: `go-controller/pkg/node/gateway_iptables.go`, `go-controller/pkg/node/gateway_nftables.go`, `go-controller/pkg/node/iptables/`, `go-controller/pkg/node/nftables/` (helpers in `go-controller/pkg/util/iptables.go`)

---

#### Routing Manager

**Purpose**: Manage kernel routing tables

**Responsibilities**:
1. **Pod Subnet Routes**:
   - Add route for local pod subnet via br-int
   - Example: `10.244.1.0/24 dev br-int`

2. **Remote Pod Subnets**:
   - Add routes for remote node pod subnets via GENEVE tunnels
   - Handled by OVS, not kernel routing (tunnel encapsulation)

3. **Policy-Based Routing**:
   - Multiple routing tables for EgressIP, EgressService
   - ip rule: `from <pod-ip> lookup <table-id>`
   - ip route: `default via <egressip-node>`

4. **Gateway Routes**:
   - Default route via gateway router
   - Service routes via gateway

**Routing Tables**:
- **main** (table 254): Default routing table
- **local** (table 255): Local addresses
- **custom tables**: For policy-based routing (EgressIP, EgressService)

**Code**: `go-controller/pkg/node/routemanager/route_manager.go` (routes), `go-controller/pkg/node/iprulemanager/ip_rule_manager.go` (ip rules), `go-controller/pkg/node/vrfmanager/` (VRFs); EgressIP on secondary host networks uses them from `go-controller/pkg/node/controllers/egressip/`

---

### Interface Managers

#### Veth Manager

**Purpose**: Create veth pairs for pod connectivity

**Veth Pair**:
- **Pod side**: Placed in pod network namespace, named `eth0`
- **Host side**: Placed in host namespace, named `<pod-id>`, connected to OVS br-int

**Responsibilities**:
1. **Create Veth Pair**:
   - `ip link add <host-veth> type veth peer name eth0`

2. **Move Pod Side to Pod Namespace**:
   - `ip link set eth0 netns <pod-netns>`

3. **Configure Host Side**:
   - `ip link set <host-veth> up`
   - Add to OVS bridge: `ovs-vsctl add-port br-int <host-veth>`

4. **Set OVS External IDs**:
   - `iface-id`: Logical_Switch_Port name (pod-namespace_pod-name)
   - `iface-id-ver`: Version for idempotency

**Code**: `setupInterface()` and `ConfigureOVS()` in `go-controller/pkg/cni/helper_linux.go` (OVS command helpers in `go-controller/pkg/cni/ovs.go`). This is a set of CNI helper functions, not a manager type.

---

#### Network Namespace Manager

**Purpose**: Configure pod network namespace

**Responsibilities**:
1. **Create Network Namespace**:
   - `ip netns add <pod-netns>`

2. **Configure Pod Interface** (eth0):
   - Set IP address: `ip addr add <pod-ip>/24 dev eth0`
   - Set MTU: `ip link set eth0 mtu 1400`
   - Bring up: `ip link set eth0 up`

3. **Configure Routes**:
   - Default route: `ip route add default via <gateway-ip>`
   - Service routes (if needed): `ip route add <service-cidr> via <gateway-ip>`

4. **Configure DNS**:
   - Write `/etc/resolv.conf` in pod netns
   - Typically points to cluster DNS service (CoreDNS)

5. **Configure ARP/ND**:
   - Add static ARP entry for gateway: `ip neigh add <gateway-ip> lladdr <gateway-mac> dev eth0`

**Code**: `setupNetwork()` in `go-controller/pkg/cni/helper_linux.go`. The namespace itself is created by the container runtime, which also writes the pod's `/etc/resolv.conf`; OVN-Kubernetes only configures the interface, addresses and routes inside it.

---

#### Bridge Manager

**Purpose**: Manage OVS bridges (br-int, br-ex)

**Responsibilities**:
1. **Bridge Creation**:
   - Create br-int on node startup
   - Create br-ex (if local gateway mode or physical network integration)

2. **Port Management**:
   - Add veth host-side to br-int
   - Add tunnel ports (GENEVE) to br-int
   - Add physical NIC to br-ex (if used)

3. **Bridge Configuration**:
   - Set bridge properties (datapath-type, fail-mode)
   - Configure OpenFlow version

4. **Port Queries**:
   - List ports on bridge
   - Get port statistics

**OVS Commands**:
- `ovs-vsctl add-br br-int`
- `ovs-vsctl add-port br-int <port>`
- `ovs-vsctl del-port br-int <port>`
- `ovs-vsctl list-ports br-int`

**Code**: `go-controller/pkg/node/bridgeconfig/` (external bridge configuration and flows), `go-controller/pkg/node/openflow_manager.go`, with `ovs-vsctl`/`ovs-ofctl` wrappers in `go-controller/pkg/util/ovs.go`

---

## Kernel Networking Components

### Network Namespaces

**Purpose**: Isolate pod network stack

**Per-Pod Namespace Contents**:
- Network interfaces (eth0, lo)
- IP addresses
- Routing tables
- iptables rules (if pod uses iptables)
- Network sockets

**Benefits**:
- Isolation: Each pod has independent network stack
- Security: Pods cannot interfere with each other's networking
- Multi-tenancy: Different pods can use same IP ranges (if in different networks)

**Management**: Created by CNI, cleaned up on pod deletion

---

### veth Pairs

**Purpose**: Connect pod namespace to host namespace

**Structure**:
```
Pod Namespace          |  Host Namespace
                      |
eth0 ←→ veth pair ←→  |  ←→ <pod-id> ←→ br-int (OVS)
```

**Packet Flow**:
1. Pod sends packet to eth0
2. Packet arrives at host-side veth (<pod-id>)
3. OVS receives packet from <pod-id> port
4. OVS processes packet (forwarding, tunneling, etc.)

**Properties**:
- MTU: Typically 1400 (to account for GENEVE overhead, 1500 - 100)
- MAC address: Assigned by OVN (Logical_Switch_Port.addresses)

---

### Routing Tables

**Purpose**: Kernel IP routing

**Key Routes**:
- **Pod subnet**: `10.244.1.0/24 dev br-int proto kernel scope link src 10.244.1.1`
- **Service CIDR**: Via gateway router
- **Default route**: Via node's default gateway (or via gateway router for pods)

**Policy Routing** (for EgressIP, EgressService):
- Multiple routing tables (table 1000+)
- ip rule selects table based on source IP
- Table contains routes to EgressIP node or EgressService node

**Management**: Managed by ovnkube-controller (gateway manager, routing manager)

---

### iptables/nftables Rules

**Purpose**: Firewall and NAT at kernel level

**Key Chains**:
- **nat/PREROUTING**: DNAT for Services (NodePort, LoadBalancer)
- **nat/POSTROUTING**: SNAT/masquerading for pod egress
- **filter/FORWARD**: Forwarding rules
- **mangle/PREROUTING**: DSCP marking (EgressQoS)

**Example Rules**:
```bash
# Masquerade pod traffic
-A POSTROUTING -s 10.244.0.0/16 ! -d 10.244.0.0/16 -j MASQUERADE

# NodePort DNAT
-A PREROUTING -p tcp -m tcp --dport 30000 -j DNAT --to-destination 10.96.0.10:80

# EgressIP SNAT
-A POSTROUTING -s 10.244.1.5 -j SNAT --to 192.168.1.100
```

---

## Physical Network Components

### Physical NIC

**Purpose**: Node's network interface for external connectivity

**Typical Names**: eth0, ens0, ens192, etc.

**Responsibilities**:
- Carry tunnel traffic (GENEVE UDP port 6081)
- Carry external traffic (pod → internet, NodePort ingress)
- Management traffic (SSH, kubelet → API server)

**Configuration**:
- IP address: Node IP (from DHCP or static)
- Routes: Default route to external gateway
- MTU: Typically 1500 (or higher for jumbo frames)

---

### GENEVE Tunnel Endpoints

**Purpose**: Overlay network connectivity between nodes

**Protocol**: GENEVE (Generic Network Virtualization Encapsulation)
**Port**: UDP 6081

**Tunnel Creation**:
- OVN ovn-controller creates tunnel ports in OVS
- Tunnel port name: `ovn-<remote-node-name>-0`
- Tunnel endpoint: Remote node's IP address

**Packet Flow** (Pod A on Node 1 → Pod B on Node 2):
1. Pod A sends packet to Pod B IP
2. OVS on Node 1 matches flow, encapsulates in GENEVE
3. GENEVE packet sent to Node 2 IP (UDP 6081)
4. Node 2 receives GENEVE packet, decapsulates
5. OVS on Node 2 forwards to Pod B veth

**Encapsulation**:
```
Original Packet: [Pod A IP] → [Pod B IP]
GENEVE Packet:   [Node 1 IP] → [Node 2 IP] [UDP 6081] [GENEVE Header] [Pod A IP] → [Pod B IP]
```

**MTU Considerations**:
- Pod MTU: 1400 (1500 - 100 for GENEVE overhead)
- Or use jumbo frames on physical network (MTU 9000) to avoid pod MTU reduction

---

## Data Flows

### Pod Packet Transmission (Same Node)

```mermaid
sequenceDiagram
    participant PodA as Pod A (10.244.1.5)
    participant VethA as veth (host side)
    participant OVS as OVS br-int
    participant VethB as veth (host side)
    participant PodB as Pod B (10.244.1.6)

    PodA->>VethA: Send packet to 10.244.1.6
    VethA->>OVS: Packet arrives at port
    OVS->>OVS: Match flow (same switch)
    OVS->>VethB: Forward to Pod B port
    VethB->>PodB: Deliver packet
```

---

### Pod Packet Transmission (Different Node)

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>Node 1
    participant OVS1 as OVS br-int<br/>Node 1
    participant Tunnel as GENEVE Tunnel
    participant OVS2 as OVS br-int<br/>Node 2
    participant PodB as Pod B<br/>Node 2

    PodA->>OVS1: Send packet to Pod B IP
    OVS1->>OVS1: Match flow<br/>(remote delivery)
    OVS1->>Tunnel: Encapsulate in GENEVE<br/>(dst: Node 2 IP)
    Tunnel->>OVS2: GENEVE packet
    OVS2->>OVS2: Decapsulate GENEVE
    OVS2->>PodB: Deliver packet
```

---

### Pod External Traffic (Egress)

```mermaid
sequenceDiagram
    participant Pod as Pod (10.244.1.5)
    participant OVS as OVS br-int
    participant IPTables as iptables (nat)
    participant NIC as Physical NIC
    participant Internet as Internet

    Pod->>OVS: Send packet to 8.8.8.8
    OVS->>OVS: Match flow (external)
    OVS->>IPTables: Forward to kernel
    IPTables->>IPTables: MASQUERADE<br/>(SNAT to node IP)
    IPTables->>NIC: src: Node IP → dst: 8.8.8.8
    NIC->>Internet: Packet

    Internet->>NIC: Response (dst: Node IP)
    NIC->>IPTables: Packet
    IPTables->>IPTables: Reverse NAT<br/>(DNAT to pod IP)
    IPTables->>OVS: dst: 10.244.1.5
    OVS->>Pod: Deliver response
```

---

## Performance Characteristics

### Latency

| Path | Latency | Notes |
|------|---------|-------|
| Pod → Pod (same node) | < 50 µs | OVS fast path, no tunnel |
| Pod → Pod (different node) | 100-500 µs | Depends on network, GENEVE overhead |
| Pod → Service (same node backend) | < 100 µs | OVS load balancing |
| Pod → Service (different node backend) | 200-600 µs | Load balancing + tunnel |
| Pod → External | 1-10 ms | Depends on external network, NAT overhead minimal |

### Throughput

| Path | Throughput | Bottleneck |
|------|------------|------------|
| Pod → Pod (same node) | 10-40 Gbps | OVS software forwarding |
| Pod → Pod (different node) | 1-10 Gbps | Physical NIC, GENEVE overhead |
| Pod → External | 1-10 Gbps | Physical NIC, iptables |

**Optimization**: Use DPDK for OVS to achieve near line-rate (40 Gbps+)

### Packet Processing

- **OVS Kernel Fast Path**: 10M+ pps (packets per second)
- **OVS Userspace (ovs-vswitchd)**: 1M pps
- **DPDK OVS**: 50M+ pps

---

## Resource Requirements

### ovs-vswitchd

- **CPU**: 500m-2 cores (depends on packet rate)
- **Memory**: 512Mi-1Gi
- **Critical**: High packet rate requires more CPU

### ovsdb-server

- **CPU**: 100m-200m
- **Memory**: 256Mi-512Mi
- **I/O**: Persistent storage for database

### OVS Kernel Module

- **CPU**: Included in kernel CPU usage
- **Memory**: Kernel memory (flow cache)

---

## References

### Component Diagrams

- **Parent**: [C2 Container Diagram](../container.md) - ovs-node pod
- **Related**:
  - [C3: Cluster Manager](cluster-manager.md) - Cluster coordination
  - [C3: OVN Controller](ovn-controller.md) - Zone controller

### Architecture Documentation

- **[Gateway Modes](../../gateway-modes.md)** - Shared vs Local gateway configuration, bridge topology
- **[Topology](../../topology.md)** - OVN logical network topology (switches, routers, ports)
- **[Data Plane Implementation](../../data-plane-implementation.md)** - Physical implementation details (OVS bridges, veth pairs, iptables, routing)

### Feature Documentation

- **[Pod Networking](../../features/pod-networking.md)** - IP allocation, pod connectivity, IPAM
- **[Network Policies](../../features/network-policies.md)** - OVN ACL implementation for NetworkPolicies
- **[Egress Firewall](../../features/egress-firewall.md)** - External traffic filtering

### External Documentation

- **OVS Documentation**: https://docs.openvswitch.org/
- **GENEVE RFC**: https://datatracker.ietf.org/doc/html/rfc8926

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C3 Component - Node Infrastructure (Interconnect Mode) |

<!-- code-validated: d1130b92a 2026-12-01 -->
