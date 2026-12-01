# Pod Networking

## Overview

**Pod networking** in OVN-Kubernetes provides Layer 2 and Layer 3 connectivity for Kubernetes pods using OVN (Open Virtual Network) overlay networks. Each pod receives a unique IP address from the cluster's pod subnet and can communicate with any other pod in the cluster, regardless of which node it runs on.

**Key Features:**
- **IP-per-Pod Model**: Each pod gets its own IP address (no port mapping required)
- **Flat Network Namespace**: All pods can communicate directly (subject to NetworkPolicies)
- **Cross-Node Connectivity**: Pods on different nodes communicate via GENEVE tunnels
- **Dual-Stack Support**: IPv4, IPv6, or dual-stack (IPv4+IPv6)
- **Multi-Network Support**: Pods can attach to multiple networks (User Defined Networks)

---

## Architecture

### Components Involved

| Component | Role | Location |
|-----------|------|----------|
| **ovnkube-cluster-manager** | Subnet allocation (IPAM) to zones | Control plane pod |
| **ovnkube-controller (per-node)** | Pod IP allocation, OVN LSP creation | Every node |
| **CNI Plugin** | Pod interface setup (veth pair) | Every node |
| **OVN Logical Topology** | L2 switches, L3 routing | NBDB (per-node) |
| **OVS Data Plane** | Packet forwarding, tunneling | Every node (br-int) |

### High-Level Flow

**Pod Creation:**
1. **Kubelet** creates pod sandbox, calls CNI plugin
2. **CNI plugin** (`ovn-k8s-cni-overlay`) requests IP from ovnkube-controller
3. **ovnkube-controller** allocates IP from zone's subnet (IPAM)
4. **CNI plugin** creates veth pair (eth0 in pod, veth_xxx on host)
5. **OVN LSP** (Logical Switch Port) created on node-local-switch
6. **OVS port** added to br-int with `external_ids:iface-id=<pod_namespace>`
7. **ovn-controller** binds LSP to physical veth port
8. **Pod** receives IP address, default route, and DNS config

**Pod Communication:**
- **Same node**: Direct L2 switching via node-local-switch (< 50 µs latency)
- **Different nodes**: L3 routing via ovn-cluster-router → GENEVE tunnel (100-500 µs latency)
- **Cross-zone (multi-node zones)**: Via transit-switch (GENEVE between zones)

---

## Network Topology

OVN-Kubernetes creates a logical network topology that provides pod connectivity:

### Logical Switches

| Logical Switch | Purpose | Pods Connected |
|----------------|---------|----------------|
| **node-local-switch** | Per-node pod connectivity | All pods on this node |
| **join-switch** | Router interconnect | None (router ports only) |
| **transit-switch** | Cross-zone traffic (Interconnect Mode) | None (tunnel ports) |
| **external-switch** | Gateway egress | None (gateway router ports) |

**Example:**

```text
┌─────────────────────────────────────────────────────────┐
│               Node 1 (Zone fedora-0)                    │
│                                                         │
│  ┌─────────────────────────────────────────────────┐   │
│  │         node-local-switch (fedora-0)            │   │
│  │         Subnet: 10.244.1.0/24                   │   │
│  │                                                 │   │
│  │   Pod A          Pod B          Pod C          │   │
│  │  10.244.1.3    10.244.1.4     10.244.1.5      │   │
│  │   (LSP)         (LSP)           (LSP)          │   │
│  └──────────┬──────────────────────────────────────┘   │
│             │ stor (switch-to-router port)             │
│             ↓                                           │
│  ┌──────────────────────────────────────────────────┐  │
│  │        ovn-cluster-router (distributed)          │  │
│  │        10.244.0.0/16 routes                      │  │
│  └──────────┬───────────────────────────────────────┘  │
│             │ rtoj (router-to-join port)               │
└─────────────┼─────────────────────────────────────────┘
              │
     ┌────────┴─────────┐
     │   join-switch    │  (router interconnect)
     └────────┬─────────┘
              │
     ┌────────┴──────────┐
     │  transit-switch   │  (GENEVE tunnels between zones)
     └────────┬──────────┘
              │
┌─────────────┼─────────────────────────────────────────┐
│             │ Remote tunnel port (GENEVE)             │
│             ↓                                          │
│  ┌──────────────────────────────────────────────────┐ │
│  │        ovn-cluster-router (distributed)          │ │
│  │        10.244.0.0/16 routes                      │ │
│  └──────────┬───────────────────────────────────────┘ │
│             │ stor                                     │
│  ┌──────────┴──────────────────────────────────────┐  │
│  │         node-local-switch (fedora-1)            │  │
│  │         Subnet: 10.244.2.0/24                   │  │
│  │                                                 │  │
│  │   Pod D          Pod E          Pod F          │  │
│  │  10.244.2.3    10.244.2.4     10.244.2.5      │  │
│  └─────────────────────────────────────────────────┘  │
│                                                        │
│               Node 2 (Zone fedora-1)                   │
└────────────────────────────────────────────────────────┘
```

For detailed topology diagrams, see [topology.md](../topology.md).

---

## IP Address Management (IPAM)

### Subnet Allocation

**Cluster Subnet** (configured in cluster-manager):
- Default: `10.244.0.0/16`
- Divided into /24 per-node subnets (supports 256 nodes)
- Example: Node 0 gets `10.244.0.0/24`, Node 1 gets `10.244.1.0/24`, etc.

**Allocation Hierarchy:**

```text
ovnkube-cluster-manager
  └─> Allocates /24 subnet to each zone (node)
      └─> ovnkube-controller (per-node)
          └─> Allocates individual IPs to pods (/32 or /128)
```

**Example:**

```bash
# Cluster subnet configuration
cluster-subnet: 10.244.0.0/16

# Node 1 allocation (zone fedora-0)
node-subnet: 10.244.1.0/24
  - Management port: 10.244.1.1
  - Pod IPs: 10.244.1.2 - 10.244.1.254

# Node 2 allocation (zone fedora-1)
node-subnet: 10.244.2.0/24
  - Management port: 10.244.2.1
  - Pod IPs: 10.244.2.2 - 10.244.2.254
```

### IP Allocation Process

**When pod is created:**

1. **ovnkube-controller** reads available IPs from zone's subnet
2. **Allocates next available IP** (sequential allocation)
3. **Creates Logical_Switch_Port** in NBDB with allocated IP:
   ```
   name: my-pod_default
   addresses: ["0a:58:0a:f4:01:03 10.244.1.3"]
   port_security: ["0a:58:0a:f4:01:03 10.244.1.3"]
   ```
4. **Returns IP to CNI plugin** for interface configuration
5. **Updates IPAM allocator** (marks IP as used)

**When pod is deleted:**

1. **ovnkube-controller** deletes Logical_Switch_Port from NBDB
2. **Releases IP** back to IPAM allocator
3. **IP becomes available** for new pods (may be immediately reused)

### MAC Address Assignment

**MAC addresses** are automatically generated from the pod's IP address:

**Format**: `0a:58:<IP-octets-in-hex>`

**Examples:**
- Pod IP `10.244.1.3` → MAC `0a:58:0a:f4:01:03`
- Pod IP `10.244.2.50` → MAC `0a:58:0a:f4:02:32`

**Why this format?**
- **Deterministic**: Same IP always gets same MAC (useful for troubleshooting)
- **Unique**: No MAC address collisions
- **OUI `0a:58:00`**: Locally administered MAC (IEEE standard)

---

## Dual-Stack Networking

OVN-Kubernetes supports IPv4, IPv6, or **dual-stack** (both IPv4 and IPv6).

### Configuration

```yaml
# Enable dual-stack in cluster-manager
--cluster-subnets=10.244.0.0/16,fd00:10:244::/48
--service-subnets=10.96.0.0/16,fd00:10:96::/112
```

### Pod Addressing (Dual-Stack)

Each pod receives **two IP addresses**:

```bash
# Inside pod
$ ip addr show eth0
2: eth0@if5: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 10.244.1.3/24 scope global eth0
    inet6 fd00:10:244:1::3/64 scope global
    inet6 fe80::858:aff:fef4:103/64 scope link

# Two default routes
$ ip route show
default via 10.244.1.1 dev eth0        # IPv4 gateway (management port)
default via fd00:10:244:1::1 dev eth0  # IPv6 gateway
```

### Dual-Stack Traffic Flow

- **IPv4 traffic**: Uses ovn-cluster-router's IPv4 routes
- **IPv6 traffic**: Uses ovn-cluster-router's IPv6 routes
- **Preference**: Determined by application (dual-stack apps try IPv6 first, fallback to IPv4)

---

## Multi-Network Support (User Defined Networks)

Pods can attach to **multiple secondary networks** in addition to the primary cluster network.

### Use Cases

- **Network Isolation**: Separate traffic for storage, management, application tiers
- **Multi-Tenancy**: Different tenants use different secondary networks
- **Regulatory Compliance**: PCI/HIPAA traffic on isolated network

### Example: Pod with Multiple Networks

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: multi-net-pod
  annotations:
    k8s.v1.cni.cncf.io/networks: blue,green
spec:
  containers:
  - name: app
    image: nginx
```

**Resulting interfaces:**

```bash
# Inside multi-net-pod
$ ip addr show
1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536
2: eth0@if5: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 10.244.1.3/24 dev eth0  # Primary cluster network
3: net1@if6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 103.103.1.3/16 dev net1  # Secondary network "blue"
4: net2@if7: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 203.203.1.3/16 dev net2  # Secondary network "green"
```

**Routing:**

- **Default route**: Via eth0 (primary network)
- **Secondary networks**: Direct routes only (no default route)
- **Policy-based routing**: Traffic from net1's IP egresses via net1

For detailed UDN architecture, see [User Defined Networks documentation](../../features/user-defined-networks/user-defined-networks.md).

---

## Pod Lifecycle and Networking

### Pod Startup

**Timeline:**

```text
0 ms:  Kubelet creates pod sandbox
5 ms:  CNI ADD called (ovn-k8s-cni-overlay)
10 ms: IP allocation from ovnkube-controller
15 ms: veth pair creation
20 ms: Logical_Switch_Port creation in NBDB
25 ms: OVS port added to br-int
30 ms: ovn-controller binds LSP to port (OpenFlow rules)
35 ms: IP configuration in pod netns
40 ms: Pod networking ready
```

**Total CNI ADD duration**: 30-50 ms (typical)

### Pod Deletion

**Timeline:**

```text
0 ms:  Kubelet requests pod deletion
5 ms:  CNI DEL called (ovn-k8s-cni-overlay)
10 ms: OVS port removed from br-int
15 ms: Logical_Switch_Port deleted from NBDB
20 ms: IP released back to IPAM
25 ms: veth pair deleted
30 ms: Pod networking cleaned up
```

**Total CNI DEL duration**: 20-40 ms (typical)

### Network Readiness

A pod is considered **network ready** when:

1. ✅ veth pair created and connected to br-int
2. ✅ IP address assigned to pod's eth0
3. ✅ Default route configured (via management port)
4. ✅ Logical_Switch_Port bound to physical port (chassis set in SBDB)
5. ✅ OpenFlow rules installed in br-int

**Verification:**

```bash
# Check pod has IP
kubectl get pod my-pod -o jsonpath='{.status.podIP}'

# Check CNI succeeded
kubectl describe pod my-pod | grep -A5 "Status:"

# Check OVN LSP exists and is bound
ovn-sbctl show | grep my-pod_default
# Should show: chassis = "fedora-0"

# Check OVS port exists
ovs-vsctl list-ports br-int | grep veth
```

---

## Traffic Flows

### Pod-to-Pod (Same Node)

**Path**: Pod A → veth → br-int (L2 switch) → veth → Pod B

**Packet Flow:**

```text
Pod A (10.244.1.3)
  ↓ eth0 (send to 10.244.1.4)
veth_a (OVS port 5)
  ↓ br-int ingress
OVN Logical Switch (node-local-switch)
  ↓ L2 lookup (dst MAC = 0a:58:0a:f4:01:04)
  ↓ Output to LSP for Pod B
veth_b (OVS port 6)
  ↓ br-int egress
Pod B (10.244.1.4)
  ↓ eth0 (receive)
```

**Latency**: < 50 µs  
**Overhead**: None (pure L2 switching)

---

### Pod-to-Pod (Different Nodes)

**Path**: Pod A → br-int → GENEVE tunnel → br-int → Pod B

**Packet Flow:**

```text
Pod A (10.244.1.3, Node 1)
  ↓ eth0 (send to 10.244.2.5)
veth_a
  ↓ br-int (Node 1)
OVN Logical Switch (node-local-switch-fedora-0)
  ↓ L3 lookup (dst IP = 10.244.2.5, different subnet)
  ↓ Route to ovn-cluster-router
OVN Logical Router (ovn-cluster-router)
  ↓ Routing decision: 10.244.2.0/24 via transit-switch
  ↓ Output to transit-switch
Transit Switch
  ↓ Remote port for Node 2
GENEVE Tunnel (Node 1 → Node 2)
  Outer IP: <node1-ip> → <node2-ip>
  Inner IP: 10.244.1.3 → 10.244.2.5
  ↓ Network
br-int (Node 2)
  ↓ Tunnel decap
Transit Switch (Node 2)
  ↓ Route to node-local-switch-fedora-1
OVN Logical Switch (node-local-switch-fedora-1)
  ↓ L2 lookup (dst MAC for 10.244.2.5)
veth_b
  ↓
Pod B (10.244.2.5, Node 2)
```

**Latency**: 100-500 µs  
**Overhead**: GENEVE encap/decap + tunnel forwarding

**Encapsulation:**

```text
┌───────────────────────────────────────────────────┐
│ Outer Ethernet Header                             │
├───────────────────────────────────────────────────┤
│ Outer IP Header (Node 1 IP → Node 2 IP)          │
├───────────────────────────────────────────────────┤
│ UDP Header (src port: random, dst port: 6081)    │
├───────────────────────────────────────────────────┤
│ GENEVE Header (VNI: network identifier)          │
├───────────────────────────────────────────────────┤
│ Inner Ethernet Header (Pod A MAC → Pod B MAC)    │
├───────────────────────────────────────────────────┤
│ Inner IP Header (10.244.1.3 → 10.244.2.5)        │
├───────────────────────────────────────────────────┤
│ TCP/UDP Header + Payload                         │
└───────────────────────────────────────────────────┘
```

**MTU Considerations:**

- Physical NIC MTU: 1500 bytes
- GENEVE overhead: ~100 bytes (IP + UDP + GENEVE headers)
- **Pod MTU**: 1400 bytes (to avoid fragmentation)

---

## Data Plane Implementation

The pod networking logical topology is implemented by the **data plane** on each node.

For detailed data plane documentation, see:
- [Data Plane Implementation](../data-plane-implementation.md) - OVS bridges, veth pairs, routing tables
- [Topology](../topology.md) - OVN logical switches, routers, ports

**Key Data Plane Components:**

| Component | Purpose | Example |
|-----------|---------|---------|
| **br-int** | OVS integration bridge | Connects all pod veth pairs |
| **veth pairs** | Pod network interfaces | One end in pod netns, one in br-int |
| **ovn-k8s-mp0** | Management port | Host ↔ pod communication (10.244.1.1) |
| **GENEVE tunnels** | Cross-node tunneling | ovn-fedora-0, ovn-fedora-1 |
| **OpenFlow rules** | Packet forwarding | Programmed by ovn-controller from SBDB |

---

## Performance Optimization

### Latency Optimization

**Same-Node Communication:**
- Use **pod affinity** to co-locate frequently communicating pods
- Reduces latency from 100-500 µs (cross-node) to < 50 µs (same-node)

**Example:**

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: frontend
spec:
  affinity:
    podAffinity:
      requiredDuringSchedulingIgnoredDuringExecution:
      - labelSelector:
          matchLabels:
            app: backend
        topologyKey: kubernetes.io/hostname
  containers:
  - name: nginx
    image: nginx
```

### Throughput Optimization

**Enable UDP GRO (Generic Receive Offload):**
- Automatically enabled by CNI plugin on veth interfaces
- Aggregates small UDP packets into large packets for kernel stack
- **Impact**: Up to 40% CPU reduction for UDP-heavy workloads

**Enable Hardware Offloading (if available):**

```bash
# On physical NIC
ethtool -K eth0 tso on gso on gro on tx on rx on

# Verify
ethtool -k eth0 | grep -E 'tcp-segmentation-offload|generic-receive-offload'
```

**Use Jumbo Frames (if network supports):**

```bash
# Set physical NIC MTU to 9000
ip link set dev eth0 mtu 9000

# Set OVS bridge MTU
ovs-vsctl set interface br-int mtu_request=9000

# Pods will get MTU 8900 (9000 - GENEVE overhead)
```

**Impact**: Up to 20% throughput improvement for large transfers.

---

## Troubleshooting

### Pod Cannot Get IP Address

**Symptoms:**
- Pod stuck in `ContainerCreating` state
- CNI error: "failed to allocate IP"

**Diagnosis:**

```bash
# 1. Check CNI logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller

# 2. Check if zone's subnet is full (254 pods on node)
ovn-nbctl show | grep "10.244.1." | wc -l

# 3. Check ovnkube-controller is running
kubectl get pods -n ovn-kubernetes | grep ovnkube-node
```

**Resolution:**
- If subnet full, add more nodes or increase subnet size
- If ovnkube-controller crashed, check logs and restart pod

---

### Pod-to-Pod Communication Fails (Same Node)

**Symptoms:**
- Pods on same node cannot ping each other

**Diagnosis:**

```bash
# 1. Check OVS ports exist for both pods
ovs-vsctl list-ports br-int

# 2. Check OVN Logical Switch Ports exist
ovn-nbctl show | grep -A5 node-local-switch

# 3. Check OpenFlow rules
ovs-ofctl dump-flows br-int | grep "nw_dst=10.244.1.4"

# 4. Packet trace (simulate pod→pod traffic)
ovs-appctl ofproto/trace br-int in_port=5,ip,nw_src=10.244.1.3,nw_dst=10.244.1.4
```

**Common Causes:**
- veth pair not created correctly (check with `ip link show`)
- OVS port not added to br-int (check with `ovs-vsctl show`)
- OVN LSP not bound to chassis (check with `ovn-sbctl show`)

---

### Pod-to-Pod Communication Fails (Different Nodes)

**Symptoms:**
- Pods on different nodes cannot ping each other
- Cross-node traffic drops

**Diagnosis:**

```bash
# 1. Check GENEVE tunnel exists
ovs-vsctl list interface ovn-fedora-1
# Should show: type=geneve, remote_ip=<other-node-ip>

# 2. Check tunnel is up
ovs-vsctl get interface ovn-fedora-1 link_state
# Should output: "up"

# 3. Check physical network allows GENEVE (UDP port 6081)
tcpdump -i eth0 -n 'udp port 6081'

# 4. Check OVN routing
ovn-nbctl lr-route-list ovn-cluster-router
# Should have route: 10.244.2.0/24 via <transit-switch>

# 5. Packet trace (cross-node)
ovn-trace --detailed node-local-switch \
  'inport == "pod-a_default" && \
   ip4.src == 10.244.1.3 && ip4.dst == 10.244.2.5'
```

**Common Causes:**
- Firewall blocking GENEVE (UDP 6081)
- MTU mismatch (pod MTU > physical MTU - 100)
- Tunnel port down (ovn-controller not running on remote node)

---

## Security Considerations

### Default Network Behavior

**By default (no NetworkPolicies):**
- ✅ All pods can communicate with all other pods
- ✅ All pods can reach all Services
- ✅ All pods can reach external IPs (egress SNAT'ed)

**This is the Kubernetes "flat network" model** - intentionally permissive.

### Enforcing Network Isolation

To restrict pod-to-pod traffic, use **NetworkPolicies**:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-ingress
  namespace: production
spec:
  podSelector: {}
  policyTypes:
  - Ingress
  # No ingress rules = deny all ingress
```

For detailed NetworkPolicy documentation, see [network-policies.md](network-policies.md).

### Port Security

OVN enforces **port security** to prevent:
- MAC spoofing (pod cannot change its MAC address)
- IP spoofing (pod cannot send packets with different source IP)
- ARP spoofing (pod cannot claim another pod's IP)

**Enforcement:**

```bash
# Check port security on LSP
ovn-nbctl get Logical_Switch_Port my-pod_default port_security
# Output: ["0a:58:0a:f4:01:03 10.244.1.3"]

# This means:
# - Pod MUST use MAC 0a:58:0a:f4:01:03
# - Pod MUST use source IP 10.244.1.3
# - Packets violating this are dropped
```

---

## Related Documentation

- **[Topology](../topology.md)** - OVN logical network topology (switches, routers, ports)
- **[Data Plane Implementation](../data-plane-implementation.md)** - Physical implementation (OVS, veth pairs, routing)
- **[Gateway Modes](../gateway-modes.md)** - Shared vs Local gateway configuration
- **[Network Policies](network-policies.md)** - Traffic filtering and isolation
- **[User Defined Networks](../../features/user-defined-networks/user-defined-networks.md)** - Secondary networks for multi-network pods

---

## Summary

OVN-Kubernetes pod networking provides:

✅ **IP-per-Pod** - Unique IP for every pod from cluster subnet  
✅ **Flat Namespace** - Direct pod-to-pod communication (subject to policies)  
✅ **Cross-Node** - GENEVE tunnels for cross-node traffic  
✅ **Dual-Stack** - IPv4, IPv6, or both  
✅ **Multi-Network** - Pods can attach to multiple secondary networks  
✅ **High Performance** - < 50 µs same-node, 100-500 µs cross-node latency  
✅ **Security** - Port security (MAC/IP anti-spoofing), NetworkPolicy enforcement  

**Key Technologies:**
- **OVN**: Logical network topology (switches, routers, LSPs)
- **OVS**: Data plane packet forwarding
- **GENEVE**: Overlay tunnel protocol for cross-node traffic
- **IPAM**: Hierarchical IP allocation (cluster-manager → controller → pod)

For implementation details, see [topology.md](../topology.md) and [data-plane-implementation.md](../data-plane-implementation.md).

<!-- code-validated: d1130b92a 2026-12-01 -->
