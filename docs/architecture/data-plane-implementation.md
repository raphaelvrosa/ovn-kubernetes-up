---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Data Plane Implementation

## Overview

This document provides a comprehensive guide to the **data plane** implementation in OVN-Kubernetes, describing the physical networking components on each node that implement the logical network topology.

### Data Plane vs Control Plane

The **control plane** (described in [topology.md](topology.md)) defines the *logical* network:
- Logical Switches (node-local-switch, join-switch, transit-switch, external-switch)
- Logical Routers (ovn-cluster-router, gateway routers)
- Logical Ports and routing policies
- Stored in OVN Northbound Database (NBDB)

The **data plane** (this document) describes the *physical* implementation on each node:
- **OVS Bridges** (br-int, br-ex, br-local) - software switches implementing logical topology
- **Linux Interfaces** (veth pairs, physical NICs, OVS internal ports)
- **iptables/nftables Rules** - packet filtering and NAT
- **Routing Tables** - Linux kernel routing decisions
- **Network Namespaces** - pod network isolation

### Key Components

| Component | Purpose | Example |
|-----------|---------|---------|
| br-int | Internal OVS bridge for overlay network | Connects pods, management port, patch ports |
| br-ex | External OVS bridge for gateway (shared mode) | Connects physical NIC, gateway router |
| br-local | Local gateway bridge (local mode) | Dedicated gateway interface (eth1) |
| ovn-k8s-mp0 | Management port (OVS internal port on br-int) | Host → pod communication, health checks |
| veth pairs | Pod network interfaces | One end in pod netns, one end in br-int |
| iptables/nftables | Packet filtering and NAT | SNAT for egress, DNAT for services, packet marking |
| Routing tables | Kernel routing decisions | Service routes via special subnet (169.254.169.0/29) |

---

## OVS Bridge Topology

### Architecture Diagram: Shared Gateway Mode

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                           Node (ovn-worker)                             │
│                                                                         │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │                     Linux Network Stack                          │  │
│  │  IP: 172.18.0.3/24 (node IP on breth0)                           │  │
│  │  IP: 169.254.169.2 (special host masquerade IP)                  │  │
│  │  IP: 10.244.1.1 (ovn-k8s-mp0 management port)                    │  │
│  │                                                                  │  │
│  │  Routes:                                                         │  │
│  │    - 10.96.0.0/16 via 169.254.169.4 dev breth0  (services)      │  │
│  │    - 10.244.0.0/16 via 10.244.1.1 dev ovn-k8s-mp0 (pod subnets) │  │
│  │    - default via 172.18.0.1 dev breth0 (internet)               │  │
│  └───────┬────────────────────┬─────────────────────────────────────┘  │
│          │                    │                                         │
│     breth0 (OVS internal)  ovn-k8s-mp0 (OVS internal)                  │
│          │                    │                                         │
│  ┌───────┴────────────────────┴─────────────────────────────────────┐  │
│  │                         br-ex (OVS Bridge)                        │  │
│  │  IP: 172.18.0.3/24 (on breth0 internal port)                     │  │
│  │  IP: 169.254.169.1 (OVN masquerade IP)                           │  │
│  │                                                                   │  │
│  │  Ports:                                                           │  │
│  │    - breth0 (internal, node IP)                                  │  │
│  │    - eth0 (physical NIC to external network)                     │  │
│  │    - patch-br-ex-to-br-int (patch port to br-int)                │  │
│  │                                                                   │  │
│  │  OpenFlow Rules:                                                 │  │
│  │    - Service traffic masquerading (host ↔ OVN GR)                │  │
│  │    - MAC rewriting for fake next-hop (169.254.169.4)             │  │
│  └───────────────────┬───────────────────────────────────────────────┘  │
│                      │ patch-br-ex-to-br-int                            │
│                      │ (OVS patch port)                                 │
│  ┌───────────────────┴───────────────────────────────────────────────┐  │
│  │                         br-int (OVS Bridge)                       │  │
│  │                                                                   │  │
│  │  Ports:                                                           │  │
│  │    - ovn-k8s-mp0 (internal, management port: 10.244.1.1)         │  │
│  │    - patch-br-int-to-br-ex (patch port to br-ex)                 │  │
│  │    - veth_pod1 (veth endpoint for pod1)                          │  │
│  │    - veth_pod2 (veth endpoint for pod2)                          │  │
│  │    - ovn-fedora-0 (tunnel port to transit switch, GENEVE)        │  │
│  │                                                                   │  │
│  │  OpenFlow Tables: Managed by ovn-controller                      │  │
│  │    - Table 0: Ingress port dispatch                              │  │
│  │    - Table 8-15: ACLs, Load Balancers                            │  │
│  │    - Table 16-47: Logical flows from NBDB                        │  │
│  │    - Table 48-64: Egress processing                              │  │
│  └────────┬──────────┬─────────────────┬─────────────────────────────┘  │
│           │          │                 │                                 │
│      veth_pod1   veth_pod2      ovn-fedora-0 (GENEVE tunnel)            │
│           │          │                 │                                 │
│  ┌────────┴──┐  ┌────┴──────┐    ┌────┴─────────────────────────┐      │
│  │ Pod1 netns│  │ Pod2 netns│    │ GENEVE to other nodes        │      │
│  │           │  │           │    │ Remote IP: <other-node-ip>   │      │
│  │ IP:       │  │ IP:       │    │ VNI: <network-specific>      │      │
│  │ 10.244.1.3│  │ 10.244.1.4│    │ Encap: IP + UDP + GENEVE hdr │      │
│  │           │  │           │    └──────────────────────────────┘      │
│  │ eth0@if5  │  │ eth0@if6  │                                          │
│  │ (veth)    │  │ (veth)    │                                          │
│  └───────────┘  └───────────┘                                          │
│                                                                         │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │                    Physical NIC (eth0)                           │  │
│  │  (moved into br-ex, no IP address)                               │  │
│  │  MAC: aa:bb:cc:dd:ee:ff                                          │  │
│  └─────────────────────────┬────────────────────────────────────────┘  │
│                            │                                            │
└────────────────────────────┼────────────────────────────────────────────┘
                             │
                    ┌────────┴─────────┐
                    │ External Network │
                    │ (172.18.0.0/24)  │
                    └──────────────────┘
```

### br-int (Integration Bridge)

**Purpose:** The internal OVS bridge that implements the OVN overlay network. This is where all pod traffic is switched and routed according to OVN logical flows.

**Key Characteristics:**
- Managed entirely by `ovn-controller`
- OpenFlow rules derived from OVN Southbound Database (SBDB)
- Never directly configured by OVN-Kubernetes (except port creation)
- All pods connect here via veth pairs
- GENEVE tunnels terminate here for cross-node traffic

**Port Types:**

| Port Type | Purpose | Example |
|-----------|---------|---------|
| OVS Internal Port | Management port for host → pod communication | ovn-k8s-mp0 (10.244.1.1) |
| Veth Endpoint | Pod network interface (host side) | veth_pod1, veth_pod2 |
| Patch Port | Connection to br-ex (gateway) | patch-br-int-to-br-ex |
| Tunnel Port | GENEVE tunnels to other nodes | ovn-fedora-0, ovn-fedora-1 |
| Representor Port | SR-IOV VF representor (for SmartNICs) | pf0vf0, pf0vf1 |

**OpenFlow Table Structure:**

OVN uses a multi-stage pipeline in br-int. While ovn-controller manages all flows, understanding the structure helps with troubleshooting:

| Table Range | Purpose | Example Rules |
|-------------|---------|---------------|
| 0-7 | Ingress port dispatch, tunnel decap | Match on in_port, set metadata (network ID, datapath) |
| 8-15 | Pre-ACL, ACLs | NetworkPolicy enforcement, stateful connection tracking |
| 16-31 | Logical switch ingress | L2 lookup, broadcast/multicast, learn MACs |
| 32-47 | Logical router ingress | L3 routing decisions, NAT (DNAT for services) |
| 48-63 | Logical router egress | SNAT, ARP responder |
| 64 | Logical switch egress | Output to correct port or tunnel |

**Verification:**
```bash
# List br-int ports
ovs-vsctl list-ports br-int

# Show port details
ovs-vsctl show

# Count OpenFlow rules (typical: 500-5000 depending on pod count)
ovs-ofctl dump-flows br-int | wc -l

# Show tunnel port details
ovs-vsctl list interface ovn-fedora-0
```

---

### br-ex (External Bridge - Shared Gateway Mode)

**Purpose:** The external bridge that connects the node's physical NIC to the OVN Gateway Router. This bridge handles all north-south traffic (pod ↔ external network).

**Key Characteristics:**
- Only used in **Shared Gateway Mode** (default)
- Physical NIC (e.g., eth0) is moved into this bridge
- Node IP address moves from physical NIC to OVS internal port (breth0)
- OVN Gateway Router (GR) connects here via patch port
- OpenFlow rules handle service traffic masquerading

**Port Types:**

| Port Type | Purpose | Example |
|-----------|---------|---------|
| OVS Internal Port | Node IP address, host networking | breth0 (172.18.0.3) |
| Physical Port | Uplink to external network | eth0 (no IP) |
| Patch Port | Connection to br-int (gateway router) | patch-br-ex-to-br-int |

**Special IP Addresses:**

OVN uses a dedicated `/29` subnet for service traffic masquerading. This avoids dependency on external gateway ARP:

| IPv4 | IPv6 | Purpose |
|------|------|---------|
| 169.254.169.1 | fd69::1 | OVN masquerade IP (on GR) |
| 169.254.169.2 | fd69::2 | Host masquerade IP (on host stack) |
| 169.254.169.3 | fd69::3 | Local ETP masquerade IP (reserved) |
| 169.254.169.4 | fd69::4 | Fake next-hop for service CIDR routes |

**Service Traffic Flow:**

When the host accesses a Kubernetes service (e.g., `curl 10.96.146.87:80`):

1. **Host routing table** matches `10.96.0.0/16 via 169.254.169.4 dev breth0`
2. **Host stack** ARPs for 169.254.169.4 (static ARP entry: aa:bb:cc:00:00:01)
3. **Packet enters br-ex** with dst_mac = aa:bb:cc:00:00:01
4. **OpenFlow rules** in br-ex:
   - Rewrite src_mac to host's real MAC (for return traffic)
   - Rewrite dst_mac to GR's MAC
   - Send to patch port (br-ex → br-int)
5. **Packet enters OVN GR** on br-int
6. **OVN Load Balancer** DNATs to pod IP (e.g., 10.244.1.3:80)
7. **Return traffic** reverse-masqueraded back to host

**OpenFlow Rules Example:**

```bash
# Service traffic from host (match on service CIDR destination)
priority=500,ip,nw_dst=10.96.0.0/16 actions=mod_dl_src:<host-mac>,mod_dl_dst:<gr-mac>,output:patch-br-ex-to-br-int

# Return traffic from GR to host
priority=500,ip,in_port=patch-br-ex-to-br-int,nw_dst=169.254.169.2 actions=mod_dl_dst:<host-mac>,output:breth0
```

**Verification:**
```bash
# Check node IP is on breth0 (not eth0)
ip addr show breth0

# Verify eth0 has no IP
ip addr show eth0

# Check static ARP entries for fake next-hop
ip neigh show dev breth0 | grep 169.254.169

# Dump OpenFlow rules for service masquerading
ovs-ofctl dump-flows br-ex | grep 169.254.169
```

---

### br-local (Local Gateway Mode)

**Purpose:** A dedicated gateway bridge for **Local Gateway Mode**, providing network isolation between overlay and external traffic.

**Key Characteristics:**
- Only used in **Local Gateway Mode** (not default)
- Uses a separate physical interface (e.g., eth1) dedicated to gateway traffic
- Node IP remains on primary interface (eth0)
- Provides stronger network segmentation
- Useful for security-sensitive environments or multi-interface nodes

**Comparison: Shared vs Local Gateway:**

| Aspect | Shared Gateway (br-ex) | Local Gateway (br-local) |
|--------|------------------------|--------------------------|
| Physical NIC | Single NIC (eth0) moved to br-ex | Dual NIC: eth0 (node), eth1 (gateway) |
| Node IP | Moved to breth0 (OVS internal port) | Remains on eth0 (Linux stack) |
| Traffic Isolation | Overlay + gateway share NIC | Overlay (eth0) and gateway (eth1) separate |
| Performance | Lower latency (no extra hop) | Extra hop through host routing stack |
| Use Case | Default, single-NIC nodes | Multi-NIC nodes, security-sensitive |

See [gateway-modes.md](gateway-modes.md) for detailed comparison and migration guide.

---

## Management Port (ovn-k8s-mp0)

### Purpose

The **management port** (`ovn-k8s-mp0`) is an OVS internal port on `br-int` that provides:
1. **Host → Pod Communication** - Direct access from node to pods
2. **Pod → Host Communication** - Pods reaching node services (kubelet, node-local-dns)
3. **Health Checks** - Kubelet liveness/readiness probes to pods
4. **Routing Table Anchor** - Routes for pod subnets point here

### IP Configuration

The management port is assigned an IP from each node's subnet:

**Example:**
- Node subnet: `10.244.1.0/24` (from cluster subnet `10.244.0.0/16`)
- Management port IP: `10.244.1.1/24`
- Pods: `10.244.1.2`, `10.244.1.3`, ... (IPAM assigns sequentially)

**Verification (from validated cluster):**
```bash
# Show management port IP
ip addr show ovn-k8s-mp0

# Example output (ovn-control-plane):
# 8: ovn-k8s-mp0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400 qdisc noqueue state UNKNOWN group default qlen 1000
#     link/ether 0a:58:0a:f4:00:02 brd ff:ff:ff:ff:ff:ff
#     inet 10.244.0.2/24 brd 10.244.0.255 scope global ovn-k8s-mp0
#        valid_lft forever preferred_lft forever
#     inet6 fe80::858:aff:fef4:2/64 scope link proto kernel_ll
#        valid_lft forever preferred_lft forever

# Check it's an OVS internal port on br-int
ovs-vsctl list-ports br-int | grep ovn-k8s-mp0
# Output: ovn-k8s-mp0
```

### Use Cases

#### 1. Host → Pod Traffic

When a process on the node (e.g., kubelet health check) connects to a pod:

**Packet Flow:**
```text
Host (10.244.1.1) → ovn-k8s-mp0 → br-int → pod veth → pod (10.244.1.3)
```

**Example:**
```bash
# From node, curl a pod directly
curl http://10.244.1.3:8080/healthz

# Packet trace:
# 1. Host kernel routes to ovn-k8s-mp0 (matches 10.244.1.0/24 route)
# 2. Packet enters br-int via ovn-k8s-mp0 port
# 3. OVN logical switch (node-local-switch) L2 forwards to pod's LSP
# 4. Packet egresses via pod's veth pair into pod netns
```

**Routing table entry (from validated cluster - ovn-control-plane):**
```bash
$ ip route show | grep ovn-k8s-mp0
10.244.0.0/24 dev ovn-k8s-mp0 proto kernel scope link src 10.244.0.2
10.244.0.0/16 via 10.244.0.1 dev ovn-k8s-mp0
169.254.0.3 via 10.244.0.1 dev ovn-k8s-mp0
```

#### 2. Pod → Host Traffic

When a pod connects to the node (e.g., kubelet API, node-local-dns):

**Packet Flow:**
```text
Pod (10.244.1.3) → veth → br-int → ovn-k8s-mp0 → Host (10.244.1.1)
```

**Example:**
```bash
# From pod, curl kubelet API
kubectl exec -it my-pod -- curl -k https://10.244.1.1:10250/healthz

# Packet trace:
# 1. Pod routes to default gateway (10.244.1.1, the management port)
# 2. Packet enters br-int via pod's veth
# 3. OVN logical switch forwards to ovn-k8s-mp0 LSP
# 4. Packet egresses via ovn-k8s-mp0 into host network stack
# 5. Host kernel delivers to kubelet process
```

**Pod routing table:**
```bash
# Inside pod netns
$ ip route show
default via 10.244.1.1 dev eth0  # Management port is default gateway
10.244.1.0/24 dev eth0 proto kernel scope link src 10.244.1.3
```

#### 3. Service Traffic with InternalTrafficPolicy: Local

For services with `internalTrafficPolicy: Local`, traffic from pods to the service is **routed through ovn-k8s-mp0** to preserve source IP:

**Packet Flow:**
```text
Pod (10.244.1.3) → br-int → ovn-k8s-mp0 → Host iptables (DNAT) → ovn-k8s-mp0 → br-int → Pod (10.244.1.5)
```

**Why?** OVN Load Balancers don't preserve source IP for `internalTrafficPolicy: Local`. By routing through the host, iptables can DNAT while preserving the pod's source IP.

**iptables rules:**
```bash
# Mark packets destined for ITP=Local service
-A OVN-KUBE-NODEPORT -d 10.96.146.87/32 -p tcp -m tcp --dport 80 -j MARK --set-xmark 0x1/0xffffffff

# Route marked packets to custom routing table 7
ip rule show
# 1000: from all fwmark 0x1 lookup 7

# Table 7 routes back to ovn-k8s-mp0
ip route show table 7
# 10.244.1.0/24 via 10.244.1.1 dev ovn-k8s-mp0
```

### sysctl Configuration

The management port requires specific sysctl settings:

```bash
# Enable IP forwarding (required for routing pod traffic)
sysctl -w net.ipv4.conf.ovn-k8s-mp0.forwarding=1
sysctl -w net.ipv6.conf.ovn-k8s-mp0.forwarding=1

# Relaxed reverse path filtering (allow asymmetric routing)
# Required because pod traffic may arrive on ovn-k8s-mp0 but return via different interface
sysctl -w net.ipv4.conf.ovn-k8s-mp0.rp_filter=2

# Verification
sysctl -a | grep ovn-k8s-mp0
```

### Troubleshooting

**Problem:** Host cannot reach pods

**Diagnosis:**
```bash
# 1. Check management port exists and has IP
ip addr show ovn-k8s-mp0

# 2. Check route to pod subnet
ip route get 10.244.1.3

# 3. Check OVS port is up
ovs-vsctl get interface ovn-k8s-mp0 link_state
# Should output: "up"

# 4. Ping pod from host
ping -c 3 10.244.1.3

# 5. If ping fails, check OVN logical port
ovn-nbctl show | grep ovn-k8s-mp0
# Should show LSP for management port on node-local-switch
```

**Problem:** Pods cannot reach node

**Diagnosis:**
```bash
# 1. From pod, check default route
kubectl exec -it my-pod -- ip route show
# Should have: default via 10.244.1.1 (management port IP)

# 2. From pod, ping management port
kubectl exec -it my-pod -- ping -c 3 10.244.1.1

# 3. From pod, test kubelet API
kubectl exec -it my-pod -- curl -k https://10.244.1.1:10250/healthz

# 4. Check host firewall is not blocking
iptables -L INPUT -n -v | grep 10.244.1.1
```

---

## Pod Interface Configuration

### veth Pair Overview

Every pod uses a **veth (virtual ethernet) pair** to connect to the OVN overlay network:

- **One end (eth0)** - Inside pod's network namespace
- **Other end (veth_xxx)** - Plugged into br-int on the host

**Naming Convention:**
- Pod side: Always named `eth0` (standard CNI)
- Host side: Generated name, format varies by interface type:
  - Regular veth: `veth<random>`
  - Named pattern: `<pod-name>_<namespace>` (if < 15 chars)

**Example:**
```bash
# Host side: List veth interfaces in br-int
ovs-vsctl list-ports br-int | grep veth

# Output:
# vethab12cd34
# veth98765fed

# Pod side: Inside pod netns
kubectl exec -it my-pod -- ip link show

# Output:
# 1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN
# 2: eth0@if5: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400 qdisc noqueue state UP
#     link/ether 0a:58:0a:f4:01:03 brd ff:ff:ff:ff:ff:ff link-netnsid 0
#
# Note: "@if5" means peer is interface index 5 on host
```

### Creation Process

When a pod is scheduled to a node, the **ovnkube-node** CNI plugin (`/opt/cni/bin/ovn-k8s-cni-overlay`) performs these steps:

#### 1. Create veth Pair

```go
// From: go-controller/pkg/cni/helper_linux.go
func setupInterface(netns ns.NetNS, containerID, ifName string, ifInfo *PodInterfaceInfo) (*current.Interface, *current.Interface, error) {
    // ...
    err := netns.Do(func(hostNS ns.NetNS) error {
        // create the veth pair in the container and move host end into host netns
        // ...
        contIface.Mac = ifInfo.MAC.String()
        hostVeth, containerVeth, err := ip.SetupVethWithName(ifName, hostIface.Name, ifInfo.MTU, contIface.Mac, hostNS)
        // ...
        err = setupNetwork(link, ifInfo)
        // ...
    })
    // ...
}
```

`ip.SetupVethWithName` comes from the CNI plugins library (`github.com/containernetworking/plugins/pkg/ip`).

**Actual execution:**
```bash
# Conceptually equivalent to:
ip link add veth_host type veth peer name eth0 netns <pod-netns-id>

# Set MTU (typically 1400 to account for GENEVE overhead)
ip link set dev veth_host mtu 1400
ip netns exec <pod-netns-id> ip link set dev eth0 mtu 1400

# Set MAC address (assigned by OVN IPAM)
ip netns exec <pod-netns-id> ip link set dev eth0 address 0a:58:0a:f4:01:03
```

#### 2. Configure Pod Side (Inside netns)

```bash
# Assign IP address (from OVN IPAM)
ip netns exec <pod-netns-id> ip addr add 10.244.1.3/24 dev eth0

# Bring interface up
ip netns exec <pod-netns-id> ip link set dev eth0 up

# Add default route via management port (ovn-k8s-mp0 IP)
ip netns exec <pod-netns-id> ip route add default via 10.244.1.1 dev eth0

# Add route for pod subnet (link scope)
ip netns exec <pod-netns-id> ip route add 10.244.1.0/24 dev eth0 proto kernel scope link src 10.244.1.3
```

#### 3. Configure Host Side

```bash
# Bring host veth up
ip link set dev veth_host up

# Add to br-int
ovs-vsctl add-port br-int veth_host

# Set OVN external_ids (links to logical port)
ovs-vsctl set interface veth_host external_ids:iface-id=my-pod_default

# The iface-id must match the Logical Switch Port (LSP) name in OVN NBDB
# This is how ovn-controller maps the physical port to the logical topology
```

#### 4. OVN Controller Binds Port

Once `iface-id` is set, `ovn-controller` (running on the node):

1. **Reads SBDB** - Finds Port_Binding for LSP `my-pod_default`
2. **Binds to veth_host** - Creates OpenFlow rules in br-int
3. **Updates SBDB** - Sets `chassis` column to current node
4. **Installs flows** - Table 0 rules for ingress/egress on this port

**Verification:**
```bash
# Check OVN knows about the port
ovn-sbctl show | grep my-pod_default

# Example output:
#     Port_Binding "my-pod_default"
#         chassis = "fedora-0"
#         datapath = <uuid>
#         port_security = ["0a:58:0a:f4:01:03 10.244.1.3"]

# Check OpenFlow rules for this port
ovs-ofctl dump-flows br-int | grep "metadata=0x.*,in_port=$(ovs-vsctl get interface veth_host ofport)"
```

### UDP Packet Aggregation (GRO)

OVN-Kubernetes optimizes UDP performance using **Generic Receive Offload (GRO)**:

```go
// From: go-controller/pkg/cni/helper_linux.go
func setupVethUDPAggregationHost(ifname string) error {
    e.Change(ifname, map[string]bool{
        "rx-gro":                true,
        "rx-udp-gro-forwarding": true,
    })
    // Set GRO flush timeout: 50 microseconds
    os.WriteFile("/sys/class/net/"+ifname+"/gro_flush_timeout", []byte("50000\n"), 0644)
}
```

**Purpose:** Aggregate multiple small UDP packets (e.g., DNS queries) into a single large packet for the kernel network stack, reducing CPU overhead.

**Impact:** Up to 40% reduction in CPU usage for UDP-heavy workloads (measured with iperf3).

**Verification:**
```bash
# Check GRO is enabled on host veth
ethtool -k veth_host | grep generic-receive-offload
# generic-receive-offload: on

# Check flush timeout
cat /sys/class/net/veth_host/gro_flush_timeout
# 50000  (nanoseconds)
```

### Pod Network Namespace Configuration

**Inside the pod:**

```bash
# View from inside pod
$ ip addr show
1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536
    inet 127.0.0.1/8 scope host lo
2: eth0@if5: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 10.244.1.3/24 brd 10.244.1.255 scope global eth0

$ ip route show
default via 10.244.1.1 dev eth0
10.244.1.0/24 dev eth0 proto kernel scope link src 10.244.1.3

$ ip neigh show
10.244.1.1 dev eth0 lladdr 0a:58:0a:f4:01:01 REACHABLE  # Management port MAC
```

**From host (requires nsenter):**

```bash
# Find pod's netns
POD_PID=$(docker inspect --format '{{.State.Pid}}' <container-id>)

# Or using crictl
POD_PID=$(crictl inspect <container-id> | jq -r '.info.pid')

# Enter pod's network namespace
nsenter -t $POD_PID -n ip addr show eth0
nsenter -t $POD_PID -n ip route show
nsenter -t $POD_PID -n ss -tulnp  # Show listening sockets
```

### Multi-Interface Pods (Secondary Networks / UDN)

Pods attached to **User Defined Networks (UDN)** or **secondary networks** via Multus have multiple interfaces:

**Example Pod:**
- `eth0` - Primary network (OVN default cluster network)
- `net1` - Secondary UDN (blue network, 103.103.0.0/16)
- `net2` - Secondary UDN (green network, 203.203.0.0/16)

**Configuration:**

```bash
# Inside pod
$ ip addr show
1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536
2: eth0@if5: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 10.244.1.3/24 dev eth0  # Primary network
3: net1@if6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 103.103.1.3/16 dev net1  # Blue UDN
4: net2@if7: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    inet 203.203.1.3/16 dev net2  # Green UDN

$ ip route show
default via 10.244.1.1 dev eth0  # Default still via primary
103.103.0.0/16 dev net1 proto kernel scope link src 103.103.1.3
203.203.0.0/16 dev net2 proto kernel scope link src 203.203.1.3
```

**Special sysctl for Multi-Interface:**

To prevent ARP flux and routing issues when multiple interfaces are on the same pod:

```bash
# Applied by CNI plugin to each secondary interface
sysctl -w net.ipv4.conf.net1.arp_ignore=1      # Only reply if ARP request is for this interface's IP
sysctl -w net.ipv4.conf.net1.arp_announce=2    # Use source IP from this interface when sending ARP
sysctl -w net.ipv4.conf.net1.rp_filter=2       # Loose reverse path filtering
```

**Policy-Based Routing (for secondary UDNs with routes):**

If a secondary network has custom routes, policy-based routing ensures traffic egresses the correct interface:

```bash
# Inside pod (conceptual, managed by CNI)
# Force traffic from net1's IP to use table 101
ip rule add from 103.103.1.3 table 101

# Table 101 routes via net1's gateway
ip route add default via 103.103.1.1 dev net1 table 101
ip route add 103.103.0.0/16 dev net1 proto kernel scope link src 103.103.1.3 table 101
```

---

## iptables/nftables Configuration

OVN-Kubernetes uses a **hybrid iptables + nftables** configuration:

- **iptables:** Legacy rules for basic NAT and filtering
- **nftables:** Modern rules for service handling, packet marking, UDN support

Both coexist because netfilter processes them in a unified pipeline.

### iptables: NAT Table

**Purpose:** Source NAT (SNAT) for egress traffic, packet marking for service routing.

#### POSTROUTING Chain (SNAT for Egress)

```bash
# View NAT table
sudo iptables -t nat -L -n -v

# Key chains:
# - POSTROUTING: SNAT for pods going to internet
# - OVN-KUBE-EGRESS-IP-MULTI-NIC: EgressIP SNAT on multi-NIC nodes
# - OVN-KUBE-SNAT-MGMTPORT: SNAT for traffic via management port
```

**Example Rules:**

```bash
# SNAT pod traffic to internet (not service CIDR, not pod CIDR)
-A POSTROUTING -s 10.244.0.0/16 ! -d 10.244.0.0/16 ! -d 10.96.0.0/16 -j MASQUERADE

# SNAT via management port (for host->service->pod with ITP=Local)
-A OVN-KUBE-SNAT-MGMTPORT -o ovn-k8s-mp0 -m comment --comment "SNAT to ovn-k8s-mp0 IP" -j MASQUERADE

# EgressIP SNAT (if EgressIP feature enabled)
-A OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.5/32 -m mark --mark 0x3f0 -j SNAT --to-source 172.18.0.100
```

#### PREROUTING Chain (DNAT for NodePorts - Deprecated)

Historically, iptables DNAT'ed NodePort/ExternalIP traffic to ClusterIP. Modern OVN-Kubernetes uses OpenFlow for this, but legacy rules may remain:

```bash
# Legacy: DNAT NodePort to ClusterIP
-A PREROUTING -m addrtype --dst-type LOCAL -j OVN-KUBE-NODEPORT
-A OVN-KUBE-NODEPORT -p tcp -m tcp --dport 30015 -j DNAT --to-destination 10.96.146.87:80
```

### iptables: Filter Table

**Purpose:** Packet filtering, mostly delegated to OVN ACLs (NetworkPolicies).

```bash
# View filter table
sudo iptables -L -n -v

# Key chains:
# - INPUT: Traffic to node itself
# - FORWARD: Traffic routed through node (mostly handled by OVN)
# - OUTPUT: Traffic from node processes
```

**Example Rules:**

```bash
# Allow established connections
-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT

# Allow traffic to management port (from pods)
-A INPUT -i ovn-k8s-mp0 -j ACCEPT

# Allow kubelet API (port 10250) from pods
-A INPUT -p tcp --dport 10250 -s 10.244.0.0/16 -j ACCEPT

# Drop invalid packets
-A INPUT -m conntrack --ctstate INVALID -j DROP

# Default policy: ACCEPT (OVN handles most filtering)
```

### nftables: OVN-Kubernetes Tables

**Purpose:** Modern packet filtering and marking for services, UDNs, and EgressIP.

**Table Structure:**

```bash
# View nftables ruleset
sudo nft list ruleset

# OVN-Kubernetes creates:
# - Table: ovn-kubernetes (family: ip, ip6)
#   - Chain: mgmtport-snat
#   - Chain: ovn-kube-pod-subnet-masq
#   - Chain: ovn-kube-udn-masq
#   - Sets: mgmtport-no-snat-nodeports, mgmtport-no-snat-services-v4, mgmtport-no-snat-services-v6
#   - Maps: udn-mark-nodeports, udn-mark-external-ips-v4, udn-mark-external-ips-v6
```

#### nftables: Service SNAT Preservation

For services with `externalTrafficPolicy: Local`, source IP must be preserved when traffic enters via management port:

**Problem:** Without special handling, traffic from host → service (ClusterIP) → pod would be SNAT'ed to management port IP (10.244.1.1), losing the original source.

**Solution:** nftables sets that exempt specific services from SNAT:

```bash
# nft list table ip ovn-kubernetes

table ip ovn-kubernetes {
    # Set of NodePorts that should NOT be SNAT'ed when entering via ovn-k8s-mp0
    set mgmtport-no-snat-nodeports {
        type inet_proto . inet_service
        elements = { tcp . 30015, tcp . 32326 }  # Example: NodePorts for ETP=Local services
    }

    # Set of ClusterIP:Port destinations that should NOT be SNAT'ed
    set mgmtport-no-snat-services-v4 {
        type ipv4_addr . inet_proto . inet_service
        elements = {
            10.96.146.87 . tcp . 80,    # ClusterIP service with ETP=Local
            10.96.200.50 . tcp . 8080
        }
    }

    # Chain that handles SNAT via management port
    chain mgmtport-snat {
        type nat hook postrouting priority srcnat; policy accept;

        # Only SNAT if:
        # 1. Output interface is ovn-k8s-mp0 (entering OVN overlay)
        # 2. Destination is NOT in no-snat sets (preserve source IP)
        oifname "ovn-k8s-mp0" \
            ip daddr . meta l4proto . th dport != @mgmtport-no-snat-services-v4 \
            masquerade
    }
}
```

**How it works:**

1. **Service defined** with `externalTrafficPolicy: Local`, NodePort 30015
2. **ovnkube-node adds** `tcp . 30015` to `mgmtport-no-snat-nodeports` set
3. **Host sends** traffic to `10.96.146.87:80` (ClusterIP)
4. **Routing** sends via ovn-k8s-mp0 (route table 7, fwmark-based)
5. **nftables match fails** (`ip daddr . meta l4proto . th dport != @mgmtport-no-snat-services-v4`)
6. **Packet NOT SNAT'ed** - source IP preserved (e.g., host IP or pod IP)
7. **Pod receives** traffic with real source IP for logging/authorization

#### nftables: UDN Packet Marking

User Defined Networks (UDNs) use packet marks to route traffic to the correct secondary network:

```bash
table ip ovn-kubernetes {
    # Map: NodePort → UDN mark chain
    map udn-mark-nodeports {
        type inet_proto . inet_service : verdict
        elements = {
            tcp . 31000 : jump udn-mark-0x400  # NodePort 31000 → blue UDN
        }
    }

    # Chain that sets packet mark for blue UDN
    chain udn-mark-0x400 {
        meta mark set 0x400
        ct mark set meta mark
    }

    # PREROUTING hook to mark UDN traffic
    chain prerouting {
        type filter hook prerouting priority filter; policy accept;

        # Check if NodePort matches a UDN service
        meta l4proto . th dport vmap @udn-mark-nodeports
    }
}
```

**UDN Packet Mark Values:**

| UDN Network | Packet Mark | CT Mark | Purpose |
|-------------|-------------|---------|---------|
| Default (primary) | 0x0 | 0x1 | Default cluster network |
| Blue UDN | 0x400 | 0x400 | Secondary network (103.103.0.0/16) |
| Green UDN | 0x800 | 0x800 | Secondary network (203.203.0.0/16) |

**How it works:**

1. **Traffic arrives** at NodePort 31000 (blue UDN service)
2. **nftables PREROUTING** matches `tcp . 31000` in `udn-mark-nodeports` map
3. **Jump to** `udn-mark-0x400` chain
4. **Set packet mark** `0x400` and connection tracking mark
5. **OVS OpenFlow rules** in br-int match on `ct_mark=0x400`
6. **Redirect traffic** to blue UDN's patch port (e.g., `patch-br-int-to-blue-udn`)
7. **Packet enters** blue UDN's isolated OVN topology

### OVN-KUBE Chain Naming Convention

| Chain Name | Table | Purpose |
|------------|-------|---------|
| OVN-KUBE-NODEPORT | nat / PREROUTING | Legacy DNAT for NodePorts (deprecated) |
| OVN-KUBE-EXTERNALIP | nat / PREROUTING | Legacy DNAT for ExternalIPs (deprecated) |
| OVN-KUBE-SNAT-MGMTPORT | nat / POSTROUTING | SNAT for traffic via ovn-k8s-mp0 |
| OVN-KUBE-EGRESS-IP-MULTI-NIC | nat / POSTROUTING | EgressIP SNAT on multi-NIC nodes |
| mgmtport-snat | nftables / nat POSTROUTING | Modern SNAT via management port |
| ovn-kube-pod-subnet-masq | nftables / nat POSTROUTING | SNAT for pod subnet masquerading |
| ovn-kube-udn-masq | nftables / nat POSTROUTING | SNAT for UDN egress traffic |

### Packet Flow Example: Host → Service (ETP=Local)

**Scenario:** Host process accesses service `10.96.146.87:80` with `externalTrafficPolicy: Local`

**Expected:** Source IP preserved (not SNAT'ed to management port IP)

**Packet Flow:**

```text
1. Host process: connect(10.96.146.87:80)
   src: 172.18.0.3:12345
   dst: 10.96.146.87:80

2. Host routing: Matches "10.96.0.0/16 via 169.254.169.4 dev breth0"
   (No change)

3. OpenFlow in br-ex: Masquerade and send to GR
   src: 169.254.169.2:12345  (host masquerade IP)
   dst: 10.96.146.87:80
   → patch-br-ex-to-br-int

4. OVN GR Load Balancer: DNAT to pod IP
   src: 169.254.169.2:12345
   dst: 10.244.1.5:8080  (backend pod)

5. iptables PREROUTING: Check if should route via ovn-k8s-mp0
   Match: dst=10.96.146.87:80 in mgmtport-no-snat-services-v4
   Action: Mark packet (fwmark 0x1)

6. Policy routing: fwmark 0x1 → table 7
   Table 7: 10.244.1.0/24 via 10.244.1.1 dev ovn-k8s-mp0

7. nftables mgmtport-snat chain: Should we SNAT?
   Check: dst 10.96.146.87:80 in @mgmtport-no-snat-services-v4? YES
   Action: Skip MASQUERADE (preserve src IP)

8. Packet to pod:
   src: 169.254.169.2:12345  (PRESERVED - not SNAT'ed to 10.244.1.1)
   dst: 10.244.1.5:8080

9. Pod receives request with source IP = 169.254.169.2 (host masquerade)
   Application logs show correct source for authorization
```

### Verification Commands

```bash
# List all iptables NAT rules
sudo iptables -t nat -L -n -v

# List all iptables filter rules
sudo iptables -L -n -v

# List all nftables rules
sudo nft list ruleset

# Show specific nftables table
sudo nft list table ip ovn-kubernetes

# Show nftables set contents (service no-SNAT list)
sudo nft list set ip ovn-kubernetes mgmtport-no-snat-services-v4

# Show packet/byte counters for specific chain
sudo iptables -t nat -L OVN-KUBE-SNAT-MGMTPORT -n -v

# Trace packet through iptables (requires iptables >= 1.6.2)
sudo iptables -t raw -A PREROUTING -d 10.96.146.87 -j TRACE
sudo iptables -t raw -A OUTPUT -d 10.96.146.87 -j TRACE
# Then check: /var/log/kern.log or dmesg
```

---

## Routing Tables

### Main Routing Table

The primary routing table on each node contains routes for:
1. **Pod subnets** - Via management port (ovn-k8s-mp0)
2. **Service CIDR** - Via fake next-hop on gateway bridge
3. **Default route** - Via external gateway (internet)
4. **Direct routes** - Local subnets (link scope)

**Example:**

```bash
$ ip route show
default via 172.18.0.1 dev breth0 proto static metric 100         # Internet
10.96.0.0/16 via 169.254.169.4 dev breth0 mtu 1400                # Services (fake next-hop)
10.244.0.0/16 via 10.244.1.1 dev ovn-k8s-mp0                      # All pod subnets in cluster
10.244.1.0/24 dev ovn-k8s-mp0 proto kernel scope link src 10.244.1.1  # Local pods (this node)
169.254.169.0/29 dev breth0 proto kernel scope link src 169.254.169.2 # Service masquerade subnet
172.18.0.0/24 dev breth0 proto kernel scope link src 172.18.0.3   # Node subnet (external network)
```

**Key Routes Explained:**

| Route | Via | Device | Purpose |
|-------|-----|--------|---------|
| `default via 172.18.0.1` | 172.18.0.1 | breth0 | Internet-bound traffic (pod egress after SNAT) |
| `10.96.0.0/16 via 169.254.169.4` | 169.254.169.4 | breth0 | Service CIDR routed to fake next-hop, OpenFlow handles actual forwarding to GR |
| `10.244.0.0/16 via 10.244.1.1` | 10.244.1.1 | ovn-k8s-mp0 | All pod subnets in cluster (host → any pod) |
| `10.244.1.0/24 dev ovn-k8s-mp0` | - | ovn-k8s-mp0 | Local pods on this node (link scope, no gateway) |
| `169.254.169.0/29 dev breth0` | - | breth0 | Special masquerade subnet for service traffic |

### Policy-Based Routing (Custom Tables)

OVN-Kubernetes uses policy-based routing (PBR) via `ip rule` for:
1. **Service traffic with ITP=Local** - Route via management port
2. **Multi-interface UDN pods** - Egress via correct interface

#### Table 7: Service Routing via Management Port

For services with `internalTrafficPolicy: Local`, packets are routed through ovn-k8s-mp0 to preserve source IP.

**Configuration:**

```bash
# Show ip rules
$ ip rule show
0:      from all lookup local
1000:   from all fwmark 0x1 lookup 7        # Marked packets → table 7
32766:  from all lookup main
32767:  from all lookup default

# Show table 7 routes
$ ip route show table 7
10.244.0.0/16 via 10.244.1.1 dev ovn-k8s-mp0  # All pods reachable via management port
```

**How it works:**

1. **iptables marks packet** (fwmark 0x1) for ITP=Local service traffic
2. **ip rule matches fwmark 0x1** → lookup table 7
3. **Table 7** routes to ovn-k8s-mp0 instead of OVN GR
4. **Packet enters OVN** via management port with original source IP
5. **OVN Load Balancer DNATs** to local pod
6. **Pod receives** request with source IP preserved

#### Table 100+: Multi-Interface UDN Pod Routing

For pods with multiple secondary UDN interfaces, each interface gets its own routing table to ensure **source IP-based routing**.

**Example:** Pod with 3 interfaces (eth0, net1, net2)

```bash
# Inside pod netns

# Show ip rules (source-based routing)
$ ip rule show
0:      from all lookup local
100:    from 103.103.1.3 lookup 101        # Traffic from net1 IP → table 101
101:    from 203.203.1.3 lookup 102        # Traffic from net2 IP → table 102
32766:  from all lookup main
32767:  from all lookup default

# Table 101: Routes for net1 (blue UDN)
$ ip route show table 101
default via 103.103.1.1 dev net1
103.103.0.0/16 dev net1 proto kernel scope link src 103.103.1.3

# Table 102: Routes for net2 (green UDN)
$ ip route show table 102
default via 203.203.1.1 dev net2
203.203.0.0/16 dev net2 proto kernel scope link src 203.203.1.3
```

**Why needed:** Without policy-based routing, the kernel might send replies via the wrong interface:

**Problem:**
```text
Request arrives on net1: src 103.103.2.5 → dst 103.103.1.3
Reply without PBR: src 103.103.1.3 → dst 103.103.2.5 via eth0 (WRONG!)
Reply with PBR: src 103.103.1.3 → dst 103.103.2.5 via net1 (CORRECT)
```

**Solution:** `ip rule from 103.103.1.3 lookup 101` forces replies from net1's IP to egress via net1.

### Static ARP Entries

For the fake next-hop (169.254.169.4), static ARP entries prevent ARP requests:

```bash
# Show static ARP entries
$ ip neigh show dev breth0
169.254.169.4 lladdr aa:bb:cc:00:00:01 PERMANENT  # Fake next-hop for services

# Add static ARP (done by ovnkube-node)
ip neigh add 169.254.169.4 lladdr aa:bb:cc:00:00:01 dev breth0
```

**Why needed:** The fake next-hop (169.254.169.4) doesn't exist, so ARP requests would fail. Static ARP entry provides a MAC address for OpenFlow to rewrite.

### Route Propagation

**How routes are added:**

1. **ovn-controller** reads NBDB for cluster subnet configuration
2. **ovnkube-node** (node controller) reads pod subnet allocation for this node
3. **Routing manager** (`go-controller/pkg/node/routemanager`) adds routes:

```go
// From: go-controller/pkg/node/routemanager/route_manager.go
func (c *Controller) addRoute(r *netlink.Route) error {
    r, err := validateAndNormalizeRoute(r)
    if err != nil {
        return err
    }
    if c.hasRouteInStore(r) {
        // already managed - nothing to do
        return nil
    }
    err = c.netlinkAddRoute(r)
    if err != nil {
        return err
    }
    c.addRouteToStore(r)
    return nil
}
```

Callers build a `netlink.Route` and pass it to `Controller.Add()`. The controller keeps the route in its store and re-applies it on its periodic sync and on netlink route events.

**Example: Adding pod subnet route**

```bash
# Conceptually equivalent to:
ip route add 10.244.0.0/16 via 10.244.1.1 dev ovn-k8s-mp0 mtu 1400
ip route add 10.244.1.0/24 dev ovn-k8s-mp0 proto kernel scope link src 10.244.1.1
```

### Troubleshooting

**Problem:** Host cannot reach pods on other nodes

```bash
# 1. Check route to remote pod
ip route get 10.244.2.5

# Should output: 10.244.2.5 via 10.244.1.1 dev ovn-k8s-mp0

# 2. Ping remote pod from host
ping -c 3 10.244.2.5

# 3. If fails, check OVN routing
ovn-nbctl lr-route-list ovn-cluster-router

# 4. Verify transit switch connectivity (Interconnect mode)
ovn-nbctl show | grep transit
```

**Problem:** Service traffic not routing correctly

```bash
# 1. Check service CIDR route
ip route get 10.96.146.87

# Should output: 10.96.146.87 via 169.254.169.4 dev breth0

# 2. Verify fake next-hop ARP entry
ip neigh show dev breth0 | grep 169.254.169.4

# 3. Check OpenFlow rules in br-ex
ovs-ofctl dump-flows br-ex | grep 169.254.169

# 4. Test service access from host
curl http://10.96.146.87:80
```

**Problem:** Policy-based routing not working (ITP=Local)

```bash
# 1. Check ip rules
ip rule show | grep fwmark

# Should have: from all fwmark 0x1 lookup 7

# 2. Check table 7 routes
ip route show table 7

# 3. Verify iptables marks packets
sudo iptables -t mangle -L -n -v | grep 10.96.146.87

# 4. Check nftables no-SNAT set
sudo nft list set ip ovn-kubernetes mgmtport-no-snat-services-v4
```

---

## Advanced Topics

### VRF Support (Virtual Routing and Forwarding)

OVN-Kubernetes supports **VRF** for advanced network isolation on multi-network pods.

**When used:**
- **User Defined Networks (UDN)** with strict Layer 3 isolation
- **Multi-tenant clusters** requiring separate routing domains
- **Compliance requirements** for network segmentation

**How it works:**

1. **VRF device created** for each secondary network
2. **Pod interfaces** (net1, net2) enslaved to VRF
3. **Routing tables** associated with VRF
4. **Kernel routes traffic** based on VRF membership

**Example VRF Configuration:**

```bash
# Create VRF for blue UDN (VRF table ID 1001)
ip link add blue-vrf type vrf table 1001
ip link set blue-vrf up

# Enslave pod interface to VRF
ip link set net1 master blue-vrf

# Add routes to VRF table 1001
ip route add default via 103.103.1.1 dev net1 table 1001
ip route add 103.103.0.0/16 dev net1 proto kernel scope link src 103.103.1.3 table 1001

# Automatic rule added by kernel
ip rule show
# 1000:   from all lookup [l3mdev-table]  # Matches VRF table
```

**Traffic Flow with VRF:**

```text
Pod sends packet: src 103.103.1.3, dst 103.103.2.5, out dev net1
↓
Kernel checks net1 is enslaved to blue-vrf
↓
Lookup routing table 1001 (blue-vrf's table)
↓
Route found: 103.103.0.0/16 dev net1
↓
Packet egresses net1 (stays in blue UDN)
```

**Verification:**

```bash
# List VRF devices
ip -br link show type vrf

# Show VRF routing table
ip route show vrf blue-vrf

# Show which interfaces are in VRF
ip link show master blue-vrf

# Test connectivity within VRF
ip vrf exec blue-vrf ping 103.103.2.5
```

### Multi-Network Interface Binding

For **SmartNICs** and **SR-IOV**, pod interfaces can be bound directly to hardware VFs (Virtual Functions):

**SR-IOV Pod Interface:**

```text
┌─────────────────────────────────┐
│          Pod Netns              │
│                                 │
│  eth0 (veth) ───┐               │
│                 │               │
│  net1 (VF) ─────┼──────────┐    │
│                 │          │    │
└─────────────────┼──────────┼────┘
                  │          │
         ┌────────┴──┐  ┌────┴───────────┐
         │  br-int   │  │  Physical NIC  │
         │  (OVS)    │  │  VF Passthrough│
         └───────────┘  └────────────────┘
```

**Configuration:**

```bash
# Host side: VF representor added to br-int
ovs-vsctl add-port br-int pf0vf1 -- set interface pf0vf1 external_ids:iface-id=my-pod_sriov

# Inside pod: VF device directly accessible
$ ip link show
2: eth0@if5: <BROADCAST,MULTICAST,UP> mtu 1400  # Veth (primary)
3: net1: <BROADCAST,MULTICAST,UP> mtu 9000      # VF (SR-IOV, no veth pair!)
    link/ether fa:16:3e:ab:cd:ef

# Pod can configure VF directly (for DPDK, etc.)
```

**Benefits:**
- **Lower latency** (no veth overhead)
- **Higher throughput** (up to 100 Gbps for RDMA)
- **Hardware offload** (checksum, TSO, RSS)

### Performance Tuning

#### 1. MTU Optimization

**Default MTU:** 1400 (accounts for GENEVE overhead: 1500 - 50 - 50 = 1400)

**Jumbo frames** (MTU 9000) on physical network:

```bash
# Set physical NIC MTU
ip link set dev eth0 mtu 9000

# Set OVS bridge MTU
ovs-vsctl set interface breth0 mtu_request=9000
ovs-vsctl set interface br-ex mtu_request=9000

# Set management port MTU
ip link set dev ovn-k8s-mp0 mtu 8950  # Leave room for GENEVE

# Set pod MTU (via CNI config)
# Pods will get MTU 8900 (9000 - GENEVE overhead)
```

**Impact:** Up to 20% throughput improvement for large transfers (iperf3 TCP).

#### 2. Offloading Features

**TCP Segmentation Offload (TSO):**

```bash
# Enable on physical NIC (if supported)
ethtool -K eth0 tso on
ethtool -K eth0 gso on
ethtool -K eth0 gro on

# Enable on veth interfaces (for host-pod traffic)
ethtool -K veth_host tso on gso on gro on

# Verify
ethtool -k eth0 | grep -E 'tcp-segmentation-offload|generic-segmentation-offload|generic-receive-offload'
```

**Checksum Offload:**

```bash
# Enable on physical NIC
ethtool -K eth0 rx on tx on

# Verify
ethtool -k eth0 | grep checksum
```

**Impact:** Reduces CPU usage by 30-50% for high-throughput workloads.

#### 3. Interrupt Coalescing and Queue Tuning

**Increase RX/TX queues:**

```bash
# Show current queue count
ethtool -l eth0

# Set to number of CPUs
ethtool -L eth0 combined 8  # For 8-CPU node

# Configure interrupt coalescing (reduce interrupt rate)
ethtool -C eth0 adaptive-rx on adaptive-tx on
```

#### 4. OVS Performance Options

**Enable DPDK (Data Plane Development Kit):**

For ultra-low latency (<10 µs), use OVS-DPDK instead of kernel datapath:

```bash
# Configure OVS to use DPDK
ovs-vsctl set Open_vSwitch . other_config:dpdk-init=true
ovs-vsctl set Open_vSwitch . other_config:dpdk-socket-mem="2048,2048"

# Add physical port as DPDK port (requires binding to vfio-pci driver)
ovs-vsctl add-port br-ex dpdk0 -- set Interface dpdk0 type=dpdk options:dpdk-devargs=0000:03:00.0

# Restart OVS
systemctl restart openvswitch
```

**Megaflows tuning:**

```bash
# Increase megaflow cache (for high connection rate)
ovs-vsctl set Open_vSwitch . other_config:max-idle=30000
ovs-vsctl set Open_vSwitch . other_config:max-revalidator=500ms

# Check megaflow stats
ovs-appctl dpctl/show
```

---

## Verification Commands

### OVS Bridge and Port Verification

```bash
# List all OVS bridges
ovs-vsctl list-br

# Show detailed bridge and port configuration
ovs-vsctl show

# List ports on specific bridge
ovs-vsctl list-ports br-int
ovs-vsctl list-ports br-ex

# Get port ofport number (OpenFlow port ID)
ovs-vsctl get interface veth_host ofport

# Check port is actually up
ovs-vsctl get interface ovn-k8s-mp0 link_state
# Output: "up"

# Show port statistics
ovs-ofctl dump-ports br-int veth_host

# Check patch port peer
ovs-vsctl get interface patch-br-int-to-br-ex options:peer
# Output: "patch-br-ex-to-br-int"
```

### Interface and Address Verification

```bash
# Show all interfaces and IP addresses
ip addr show

# Show specific interface
ip addr show ovn-k8s-mp0

# Show all veth pairs (pod interfaces)
ip -br link show type veth

# Find peer of a veth interface
ip link show veth_host
# Output: ... peer_ifindex 7 ...
# Then: ip link show | grep "^7:"

# Check interface is up
ip link show dev ovn-k8s-mp0 | grep "state UP"

# Show interface MTU
ip link show dev eth0 | grep mtu
```

### Routing and ARP Verification

```bash
# Show main routing table
ip route show

# Show specific routing table
ip route show table 7

# Test route lookup for destination
ip route get 10.244.2.5
ip route get 10.96.146.87

# Show all routing tables
ip route show table all

# List ip rules (policy-based routing)
ip rule show

# Show ARP cache
ip neigh show

# Show static ARP entries
ip neigh show dev breth0 | grep PERMANENT

# Flush ARP cache (for troubleshooting)
ip neigh flush dev breth0
```

### OpenFlow Rules Verification

```bash
# Dump all flows on br-int (warning: can be thousands of rules)
ovs-ofctl dump-flows br-int

# Dump flows for specific table
ovs-ofctl dump-flows br-int table=0
ovs-ofctl dump-flows br-int table=16

# Dump flows matching specific criteria
ovs-ofctl dump-flows br-int "ip,nw_dst=10.244.1.3"
ovs-ofctl dump-flows br-int "in_port=5"  # Port 5 (e.g., veth_host)

# Show flow stats (packet/byte counters)
ovs-ofctl dump-flows br-int --no-names

# Dump flows on br-ex (gateway)
ovs-ofctl dump-flows br-ex
```

### OVN Logical Topology Verification

```bash
# Show all OVN resources on this node
ovn-nbctl show

# List logical switches
ovn-nbctl ls-list

# Show logical switch details
ovn-nbctl ls-show node-local-switch

# List logical routers
ovn-nbctl lr-list

# Show logical router details
ovn-nbctl lr-show ovn-cluster-router

# Show logical switch port for pod
ovn-nbctl lsp-get-addresses my-pod_default
# Output: 0a:58:0a:f4:01:03 10.244.1.3

# Show port binding (SBDB)
ovn-sbctl show | grep my-pod_default

# Check port is bound to this chassis
ovn-sbctl find port_binding logical_port=my-pod_default
# Should show: chassis = <this-node-chassis-id>
```

### Packet Capture and Tracing

#### Capture Traffic on Interfaces

```bash
# Capture on physical NIC
tcpdump -i eth0 -n -v -s0 -w /tmp/eth0.pcap

# Capture on OVS internal port
tcpdump -i breth0 -n -v "host 10.96.146.87"

# Capture on management port
tcpdump -i ovn-k8s-mp0 -n -v "src 10.244.1.3"

# Capture on pod veth (host side)
tcpdump -i veth_host -n -v

# Capture inside pod netns
POD_PID=$(crictl inspect <container-id> | jq -r '.info.pid')
nsenter -t $POD_PID -n tcpdump -i eth0 -n -v
```

#### OVS Packet Tracing (ofproto/trace)

Simulate packet flow through OpenFlow pipeline:

```bash
# Trace packet from host to pod (via management port)
ovs-appctl ofproto/trace br-int \
  in_port=ovn-k8s-mp0,dl_src=0a:58:0a:f4:01:01,dl_dst=0a:58:0a:f4:01:03,\
  ip,nw_src=10.244.1.1,nw_dst=10.244.1.3,nw_proto=6,tp_src=12345,tp_dst=80

# Trace GENEVE packet from remote node
ovs-appctl ofproto/trace br-int \
  in_port=ovn-fedora-0,tun_id=5,\
  dl_src=0a:58:0a:f4:02:05,dl_dst=0a:58:0a:f4:01:03,\
  ip,nw_src=10.244.2.5,nw_dst=10.244.1.3,nw_proto=6,tp_src=54321,tp_dst=8080

# Output shows:
# - Which OpenFlow tables matched
# - Actions taken at each stage
# - Final output port or drop decision
```

#### OVN Logical Packet Tracing (ovn-trace)

Trace packet through OVN logical topology (before OpenFlow conversion):

```bash
# Trace pod-to-pod on same node (L2 switch)
ovn-trace --detailed node-local-switch \
  'inport == "my-pod1_default" && \
   eth.src == 0a:58:0a:f4:01:03 && eth.dst == 0a:58:0a:f4:01:04 && \
   ip4.src == 10.244.1.3 && ip4.dst == 10.244.1.4 && \
   tcp.src == 12345 && tcp.dst == 80'

# Trace pod-to-external (via gateway router)
ovn-trace --detailed node-local-switch \
  'inport == "my-pod_default" && \
   eth.src == 0a:58:0a:f4:01:03 && eth.dst == 0a:58:0a:f4:01:01 && \
   ip4.src == 10.244.1.3 && ip4.dst == 8.8.8.8 && \
   tcp.src == 12345 && tcp.dst == 53'

# Output shows:
# - Logical switch ingress/egress pipeline
# - Logical router ingress/egress pipeline
# - ACL matches
# - NAT transformations (SNAT, DNAT)
# - Final output port
```

### iptables/nftables Verification

```bash
# List iptables NAT rules with counters
sudo iptables -t nat -L -n -v

# List iptables filter rules
sudo iptables -L -n -v

# Show specific chain
sudo iptables -t nat -L OVN-KUBE-SNAT-MGMTPORT -n -v

# List all nftables rules
sudo nft list ruleset

# Show specific nftables table
sudo nft list table ip ovn-kubernetes

# Show nftables set contents
sudo nft list set ip ovn-kubernetes mgmtport-no-snat-services-v4

# Count rules
sudo iptables -t nat -S | wc -l
sudo nft list table ip ovn-kubernetes | grep "elements" | wc -l
```

### Connection Tracking (conntrack)

```bash
# Show all active connections
conntrack -L

# Filter for specific IP
conntrack -L | grep 10.244.1.3

# Show connection tracking stats
conntrack -S

# Count connections by state
conntrack -L | awk '{print $4}' | sort | uniq -c

# Delete specific connection (force re-establishment)
conntrack -D -s 10.244.1.3 -p tcp --dport 80
```

### Performance and Statistics

```bash
# OVS datapath stats
ovs-dpctl show

# OVS flow cache stats (megaflows)
ovs-appctl dpctl/dump-flows

# Interface packet stats
ip -s link show dev ovn-k8s-mp0

# Ethtool statistics
ethtool -S eth0

# OVS interface statistics
ovs-vsctl get interface ovn-k8s-mp0 statistics

# Check for packet drops
ip -s -s link show dev eth0 | grep -E "RX|TX|drop|error"
```

### End-to-End Connectivity Tests

```bash
# 1. Host to local pod
ping -c 3 10.244.1.3

# 2. Host to remote pod
ping -c 3 10.244.2.5

# 3. Host to service
curl http://10.96.146.87:80

# 4. Pod to pod (same node)
kubectl exec -it pod1 -- ping -c 3 10.244.1.4

# 5. Pod to pod (different node)
kubectl exec -it pod1 -- ping -c 3 10.244.2.5

# 6. Pod to service
kubectl exec -it pod1 -- curl http://10.96.146.87:80

# 7. Pod to external (internet)
kubectl exec -it pod1 -- curl https://www.google.com

# 8. Pod to host (via management port)
kubectl exec -it pod1 -- curl -k https://10.244.1.1:10250/healthz

# 9. External to NodePort
curl http://<node-external-ip>:30015
```

---

## Summary

The OVN-Kubernetes data plane implements the logical network topology defined in OVN's Northbound Database using:

**Key Components:**
- **br-int:** OVS integration bridge implementing OVN overlay (pod switching/routing)
- **br-ex:** OVS external bridge for gateway in shared mode (north-south traffic)
- **ovn-k8s-mp0:** Management port enabling host ↔ pod communication
- **veth pairs:** Pod network interfaces connecting pod netns to br-int
- **iptables/nftables:** Packet filtering, NAT, and service routing
- **Routing tables:** Kernel routing for pod subnets, services, and internet

**Traffic Patterns:**
1. **Pod → Pod (same node):** veth → br-int (L2 switch) → veth
2. **Pod → Pod (different node):** veth → br-int → GENEVE tunnel → remote br-int → veth
3. **Pod → Service:** veth → br-int → OVN Load Balancer (DNAT) → br-int → veth
4. **Pod → External:** veth → br-int → GR (SNAT) → br-ex → eth0 → internet
5. **Host → Pod:** ovn-k8s-mp0 → br-int → veth
6. **Host → Service:** breth0 → br-ex (OpenFlow masquerade) → br-int → OVN GR (LB) → veth

**For More Information:**
- Logical topology: [topology.md](topology.md)
- Gateway modes: [gateway-modes.md](gateway-modes.md)
- OVN architecture: [Architecture Overview](index.md)
- Traffic flows: [/docs/traffic-flows/](/docs/traffic-flows/)

<!-- code-validated: d1130b92a 2026-12-01 -->
