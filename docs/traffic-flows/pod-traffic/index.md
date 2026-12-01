# Pod Traffic Flows

> **Last Updated**: 2026-06-30
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Status**: Phase 7R - **COMPLETE**
> **Purpose**: Comprehensive pod traffic flow documentation

---

## Overview

This section documents how packets flow through the OVN-Kubernetes network for pod-to-pod, pod-to-external, and pod-to-host communication patterns. These flows show the step-by-step packet transformation as traffic traverses OVN logical topology and Linux network stack.

**Architecture Context**:
- **Interconnect Mode** (default): Each node has local NBDB/SBDB - see [Architecture Overview](../../architecture/index.md)
- **Zone Controller** (per-node): Programs OVN logical topology
- **Gateway Mode**: Shared Gateway (default) - see [Gateway Modes](../../architecture/gateway-modes.md)
- **OVN Logical Components**: node switch, cluster router, gateway router, join switch, external switch - see [Logical Topology](../../architecture/topology.md)
- **Physical Components**: br-int, br-ex, ovn-k8s-mp0 - see [Data Plane Implementation](../../architecture/data-plane-implementation.md)

**Network Addressing**:
- **Cluster Network**: 10.244.0.0/16 (default, 262,144 IPs)
- **Node Subnets**: /24 per node (e.g., node1: 10.244.1.0/24, node2: 10.129.0.0/24)
- **Service Network**: 172.30.0.0/16 (default)
- **Management Port**: 10.128.x.2 (per-node management port IP)

---

## Traffic Flow Patterns

### 1. Pod to Pod (Same Node)

**Use Case**: East-west traffic between pods on the same worker node

**Example**: `pod-1` (10.128.0.5) → `pod-2` (10.128.0.6), both on node `worker-1`

**Traffic Flow**:

| step | where | srcIP:port | dstIP:port | comment |
|:-----|:------|:-----------|:-----------|:--------|
| 1 | ovn node switch | 10.128.0.5 | 10.128.0.6 | Source and destination pods connected to same node switch |

**Detailed Explanation**:

```
┌─────────────────────────────────────────────────────────┐
│ OVN Logical Topology (Node: worker-1)                  │
│                                                         │
│   ┌─────────────────────────────────────────────────┐  │
│   │ OVN Node Switch (worker-1)                      │  │
│   │ Network: 10.244.1.0/24                          │  │
│   │                                                 │  │
│   │   ┌─────────────┐        ┌─────────────┐       │  │
│   │   │   pod-1     │        │   pod-2     │       │  │
│   │   │ 10.128.0.5  │───────▶│ 10.128.0.6  │       │  │
│   │   │ (LSP port)  │        │ (LSP port)  │       │  │
│   │   └─────────────┘        └─────────────┘       │  │
│   │                                                 │  │
│   └─────────────────────────────────────────────────┘  │
│                                                         │
└─────────────────────────────────────────────────────────┘
           │                            ▲
           │ (veth pair)                │ (veth pair)
           ▼                            │
┌─────────────────────────────────────────────────────────┐
│ Physical Layer (OVS br-int)                             │
│                                                         │
│   ┌──────────────────────────────────────────────────┐ │
│   │ br-int (OVS Integration Bridge)                  │ │
│   │                                                  │ │
│   │   veth_pod1 ←────────────────────▶ veth_pod2    │ │
│   │   (external_ids:iface-id=         (iface-id=    │ │
│   │    default_pod-1)                  default_pod-2)│ │
│   │                                                  │ │
│   │   OpenFlow: Direct L2 switching between LSPs    │ │
│   └──────────────────────────────────────────────────┘ │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

**Physical Layer**:
- Both pods have veth pairs attached to OVS br-int
- OVS br-int has ports with `external_ids:iface-id` matching LSP names
- ovn-controller programmed OpenFlow rules forward directly between LSPs
- **No routing needed** - L2 switching within same logical switch
- **No encapsulation** - local switching on same node

**Pod Network Configuration**:

```bash
# Inside pod-1
$ ip route
default via 10.128.0.1 dev eth0
10.244.1.0/24 dev eth0 proto kernel scope link src 10.128.0.5

$ arp
Address                  HWtype  HWaddress           Flags Mask            Iface
10.128.0.6               ether   0a:58:0a:80:00:06   C                     eth0
10.128.0.1               ether   0a:58:0a:80:00:01   C                     eth0
```

**OVN NBDB State**:

```bash
# List logical switch ports on node switch
$ ovn-nbctl lsp-list worker-1
20d9b50e-5c97-4192-9f2c-035fd0d22109 (default_pod-1)
30e0c61f-6da8-4203-a0d2-146ge156e33a (default_pod-2)

# Show LSP details
$ ovn-nbctl list logical_switch_port default_pod-1
_uuid               : 20d9b50e-5c97-4192-9f2c-035fd0d22109
addresses           : ["0a:58:0a:80:00:05 10.128.0.5"]
name                : "default_pod-1"
port_security       : ["0a:58:0a:80:00:05 10.128.0.5"]
type                : ""
```

**Performance**: ~0.1ms latency (same-node L2 switching via OVS kernel module)

**Troubleshooting**:

```bash
# Verify both pods on same node switch
$ kubectl get pods -o wide | grep worker-1

# Check OVN trace
$ ovn-trace --detailed worker-1 'inport=="default_pod-1" && eth.src==0a:58:0a:80:00:05 && ip4.src==10.128.0.5 && ip4.dst==10.128.0.6'

# Check OpenFlow rules
$ ovs-ofctl dump-flows br-int | grep 10.128.0.5
$ ovs-ofctl dump-flows br-int | grep 10.128.0.6

# Check veth pairs
$ ip link show type veth
$ ovs-vsctl show | grep veth
```

---

### 2. Pod to Pod (Cross-Node)

**Use Case**: East-west traffic between pods on different worker nodes (Interconnect Mode)

**Example**: `pod-1` on `worker-1` (10.128.0.5) → `pod-2` on `worker-2` (10.129.0.5)

**Traffic Flow**:

| step | where | srcIP:port | dstIP:port | comment |
|:-----|:------|:-----------|:-----------|:--------|
| 1 | ovn node switch (worker-1) | 10.128.0.5 | 10.129.0.5 | Pod default route to ovn cluster router 10.128.0.1 |
| 2 | ovn cluster router (worker-1) | 10.128.0.5 | 10.129.0.5 | Route lookup: 10.129.0.0/24 via transit switch |
| 3 | transit switch | 10.128.0.5 | 10.129.0.5 | Cross-zone traffic via GENEVE tunnel (worker-1→worker-2) |
| 4 | ovn cluster router (worker-2) | 10.128.0.5 | 10.129.0.5 | Route to 10.129.0.5 on local node switch |
| 5 | ovn node switch (worker-2) | 10.128.0.5 | 10.129.0.5 | Forward to destination pod |

**Detailed Explanation**:

```
┌───────────────────────────────────────────────────────────────────┐
│ Node: worker-1 (Zone 1)                                           │
│ Subnet: 10.244.1.0/24                                             │
│                                                                   │
│   ┌─────────────┐                                                │
│   │   pod-1     │                                                │
│   │ 10.128.0.5  │ Default route: 10.128.0.1 (cluster router)     │
│   └──────┬──────┘                                                │
│          │                                                        │
│   ┌──────▼──────────────────────────────────────────┐           │
│   │ OVN Node Switch (worker-1)                      │           │
│   │   LSP: default_pod-1 (10.128.0.5)               │           │
│   └──────┬──────────────────────────────────────────┘           │
│          │                                                        │
│   ┌──────▼──────────────────────────────────────────┐           │
│   │ OVN Cluster Router (Distributed)                │           │
│   │   Router Port: rtos-worker-1 (10.128.0.1)       │           │
│   │   Route: 10.129.0.0/24 → transit switch         │           │
│   └──────┬──────────────────────────────────────────┘           │
│          │                                                        │
│   ┌──────▼──────────────────────────────────────────┐           │
│   │ Transit Switch LSP (worker-1 side)              │           │
│   │   Connect to remote zone via GENEVE             │           │
│   └──────┬──────────────────────────────────────────┘           │
│          │                                                        │
└──────────┼────────────────────────────────────────────────────────┘
           │
           │ GENEVE Tunnel (UDP 6081)
           │ Outer: worker-1-IP → worker-2-IP
           │ Inner: 10.128.0.5 → 10.129.0.5
           ▼
┌───────────────────────────────────────────────────────────────────┐
│ Transit Switch (Interconnect Mode)                               │
│   Interconnects all zones in the cluster                         │
│   GENEVE encapsulation: outer IP worker-1→worker-2               │
│   VNI: transit switch network ID                                 │
└──────────┬────────────────────────────────────────────────────────┘
           │
           ▼
┌───────────────────────────────────────────────────────────────────┐
│ Node: worker-2 (Zone 2)                                           │
│ Subnet: 10.129.0.0/24                                             │
│                                                                   │
│   ┌──────────────────────────────────────────────────┐           │
│   │ Transit Switch LSP (worker-2 side)              │           │
│   │   GENEVE decapsulation                           │           │
│   └──────┬──────────────────────────────────────────┘           │
│          │                                                        │
│   ┌──────▼──────────────────────────────────────────┐           │
│   │ OVN Cluster Router (Distributed)                │           │
│   │   Router Port: rtos-worker-2 (10.129.0.1)       │           │
│   │   Route: 10.129.0.0/24 → local node switch      │           │
│   └──────┬──────────────────────────────────────────┘           │
│          │                                                        │
│   ┌──────▼──────────────────────────────────────────┐           │
│   │ OVN Node Switch (worker-2)                      │           │
│   │   LSP: default_pod-2 (10.129.0.5)               │           │
│   └──────┬──────────────────────────────────────────┘           │
│          │                                                        │
│   ┌──────▼──────┐                                                │
│   │   pod-2     │                                                │
│   │ 10.129.0.5  │                                                │
│   └─────────────┘                                                │
│                                                                   │
└───────────────────────────────────────────────────────────────────┘
```

**Physical Layer (GENEVE Tunneling)**:

```
worker-1:
  pod-1 (10.128.0.5)
    ↓ veth pair
  br-int (OVS)
    ↓ ovn-controller encapsulates
  GENEVE tunnel (ovn-worker2-0)
    ↓ UDP 6081, outer IP: worker-1 → worker-2
  Physical NIC (eth0)
    ───────────────────────────────────▶  Physical Network
                                              ↓
worker-2:                                     ↓
  Physical NIC (eth0)                        ↓
    ↓ receives encapsulated packet  ◀────────┘
  GENEVE tunnel (ovn-worker1-0)
    ↓ ovn-controller decapsulates
  br-int (OVS)
    ↓ veth pair
  pod-2 (10.129.0.5)
```

**OVN NBDB State**:

```bash
# Cluster router routes (on any node)
$ ovn-nbctl lr-route-list ovn_cluster_router
IPv4 Routes
Route Table <main>:
             10.244.1.0/24         10.244.1.2 src-ip (worker-1 via mgmt port)
             10.129.0.0/24         10.129.0.2 src-ip (worker-2 via mgmt port)
             
# Transit switch ports
$ ovn-nbctl lsp-list transit-switch
transit-switch-worker-1
transit-switch-worker-2
```

**Performance**: 
- **Latency**: ~0.5-2ms (includes GENEVE encap/decap + network RTT)
- **Throughput**: Up to 10 Gbps (limited by physical NIC bandwidth)

**Troubleshooting**:

```bash
# Check transit switch ports
$ ovn-nbctl lsp-list transit-switch

# Verify GENEVE tunnel on worker-1
$ ovs-vsctl list interface ovn-worker2-0
$ ip -d link show ovn-worker2-0

# Check tunnel traffic
$ tcpdump -i eth0 udp port 6081 -n

# Trace cross-node packet
$ ovn-trace --detailed worker-1 'inport=="default_pod-1" && eth.src==0a:58:0a:80:00:05 && ip4.src==10.128.0.5 && ip4.dst==10.129.0.5'

# Check OpenFlow tunnel rules
$ ovs-ofctl dump-flows br-int table=0 | grep tun
```

---

### 3. Pod to Host

**Use Case**: 
- Pods connecting to Kubernetes API server via Service IP
- Pods connecting to kubelet for health checks
- Pods accessing node-local services

**Example**: `pod-1` (10.128.0.5) → host node IP (192.168.1.10)

**Traffic Flow**:

| step | where | srcIP:port | dstIP:port | comment |
|:-----|:------|:-----------|:-----------|:--------|
| 1 | ovn node switch | 10.128.0.5 | 192.168.1.10 | Pod default route to ovn cluster router 10.128.0.1 |
| 2 | ovn cluster router | 10.128.0.5 | 192.168.1.10 | Router policy: dst==host-IP → reroute to management port 10.244.1.2 |
| 3 | ovn-k8s-mp0 | 10.128.0.5 | 192.168.1.10 | Packet delivered to host via management port |
| 4 | host network | 10.128.0.5 | 192.168.1.10 | Linux routing delivers to local process |

**Detailed Explanation**:

```
┌─────────────────────────────────────────────────────────────┐
│ Pod Network Namespace                                       │
│                                                             │
│   ┌─────────────┐                                          │
│   │   pod-1     │                                          │
│   │ 10.128.0.5  │  Target: host 192.168.1.10              │
│   │             │  Default route: 10.128.0.1              │
│   └──────┬──────┘                                          │
│          │                                                  │
└──────────┼──────────────────────────────────────────────────┘
           │ (veth pair)
           ▼
┌─────────────────────────────────────────────────────────────┐
│ OVN Logical Topology                                        │
│                                                             │
│   ┌──────────────────────────────────────┐                │
│   │ OVN Node Switch (worker-1)           │                │
│   │   LSP: default_pod-1                 │                │
│   └──────┬───────────────────────────────┘                │
│          │                                                  │
│   ┌──────▼───────────────────────────────┐                │
│   │ OVN Cluster Router                   │                │
│   │                                      │                │
│   │   Router Policy (priority 1004):     │                │
│   │   match: inport == "rtos-worker-1"   │                │
│   │          && ip4.dst == 192.168.1.10  │                │
│   │   action: reroute → 10.244.1.2       │                │
│   │           (management port nexthop)  │                │
│   └──────┬───────────────────────────────┘                │
│          │                                                  │
│   ┌──────▼───────────────────────────────┐                │
│   │ Management Port LSP                  │                │
│   │   Name: stor-worker-1                │                │
│   │   IP: 10.244.1.2                     │                │
│   └──────┬───────────────────────────────┘                │
│          │                                                  │
└──────────┼──────────────────────────────────────────────────┘
           │ (OVS br-int internal port)
           ▼
┌─────────────────────────────────────────────────────────────┐
│ Host Network Namespace                                      │
│                                                             │
│   ovn-k8s-mp0: 10.244.1.2/24                               │
│   │                                                         │
│   └─▶ Linux routing table                                  │
│       └─▶ Local delivery to 192.168.1.10                   │
│           (kubelet, kube-apiserver, etc.)                   │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

**OVN NBDB Configuration**:

```bash
# Router policy for pod-to-host traffic
$ ovn-nbctl lr-policy-list ovn_cluster_router
Routing Policies
      1004 inport == "rtos-worker-1" && ip4.dst == 192.168.1.10 reroute 10.244.1.2
      1004 inport == "rtos-worker-2" && ip4.dst == 192.168.1.20 reroute 10.129.0.2
```

**Management Port Configuration**:

```bash
# Host interface ovn-k8s-mp0
$ ip addr show ovn-k8s-mp0
ovn-k8s-mp0: flags=4163<UP,BROADCAST,RUNNING,MULTICAST>  mtu 1500
        inet 10.244.1.2  netmask 255.255.255.0  broadcast 10.244.1.255
        inet6 fe80::743a:81ff:fe5a:5d7  prefixlen 64  scopeid 0x20<link>
        ether 76:3a:81:5a:05:d7  txqueuelen 1000  (Ethernet)

# OVS port for ovn-k8s-mp0
$ ovs-vsctl show | grep -A5 ovn-k8s-mp0
    Port ovn-k8s-mp0
        Interface ovn-k8s-mp0
            type: internal
```

**Why This Design**:
- Management port provides **bidirectional** pod ↔ host connectivity
- Router policy ensures pod traffic to host IPs routes via management port instead of external gateway
- **No SNAT** - source IP preserved as pod IP (10.128.0.5) for visibility in logs/ACLs
- Enables kubelet health checks, metrics scraping, and API server access

**Performance**: ~0.2ms latency (local routing via management port)

**Troubleshooting**:

```bash
# Verify router policy exists
$ ovn-nbctl lr-policy-list ovn_cluster_router | grep $(hostname -i)

# Check management port LSP
$ ovn-nbctl list logical_switch_port | grep stor-worker-1

# Check management port on host
$ ip addr show ovn-k8s-mp0
$ ovs-vsctl list interface ovn-k8s-mp0

# Test from pod
$ kubectl exec pod-1 -- curl -k https://192.168.1.10:6443

# Capture traffic on management port
$ tcpdump -i ovn-k8s-mp0 -n host 10.128.0.5
```

---

### 4. Pod to External

**Use Case**:
- Package installation (yum/dnf/apt)
- External API calls (AWS, GCP, third-party services)
- Internet-bound traffic
- Egress to external networks

**Example**: `pod-1` (10.128.0.5) → external Internet (8.8.8.8)

**Gateway Mode**: Shared Gateway (default) - see [Gateway Modes](../../architecture/gateway-modes.md)

**Traffic Flow**:

| step | where | srcIP:port | dstIP:port | comment |
|:-----|:------|:-----------|:-----------|:--------|
| 1 | ovn node switch | 10.128.0.5 | 8.8.8.8 | Pod default route to ovn cluster router 10.128.0.1 |
| 2 | ovn cluster router | 10.128.0.5 | 8.8.8.8 | Static route: src-ip route to management port nexthop 10.244.1.2 |
| 3 | ovn-k8s-mp0 | 10.128.0.5 | 8.8.8.8 | Packet delivered to host network stack |
| 4 | host network | 10.128.0.5 | 8.8.8.8 | Host default route + iptables MASQUERADE |
| 5 | eth0 (physical NIC) | 192.168.1.10 | 8.8.8.8 | SNAT to host IP, forward to external network |

**Detailed Explanation**:

```
┌─────────────────────────────────────────────────────────────────┐
│ Pod Network                                                     │
│                                                                 │
│   ┌─────────────┐                                              │
│   │   pod-1     │  dst: 8.8.8.8 (external Internet)            │
│   │ 10.128.0.5  │  default route: 10.128.0.1                   │
│   └──────┬──────┘                                              │
│          │                                                      │
└──────────┼──────────────────────────────────────────────────────┘
           │ (veth pair)
           ▼
┌─────────────────────────────────────────────────────────────────┐
│ OVN Logical Topology                                            │
│                                                                 │
│   ┌──────────────────────────────┐                            │
│   │ OVN Node Switch (worker-1)   │                            │
│   └──────┬───────────────────────┘                            │
│          │                                                      │
│   ┌──────▼───────────────────────┐                            │
│   │ OVN Cluster Router           │                            │
│   │                              │                            │
│   │   Static Route (src-ip):     │                            │
│   │   10.244.1.0/24 → 10.244.1.2 │ (via management port)      │
│   │                              │                            │
│   │   Reasoning: Pod subnet is   │                            │
│   │   not routable externally,   │                            │
│   │   route to host for NAT      │                            │
│   └──────┬───────────────────────┘                            │
│          │                                                      │
└──────────┼──────────────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│ Host Network Namespace                                          │
│                                                                 │
│   ovn-k8s-mp0 (10.244.1.2) receives packet                     │
│   │                                                             │
│   └─▶ Linux routing: default via 192.168.1.1 dev eth0         │
│       │                                                         │
│       └─▶ iptables POSTROUTING chain                           │
│           │                                                     │
│           └─▶ MASQUERADE rule:                                 │
│               -A POSTROUTING -s 10.244.0.0/16 -j MASQUERADE    │
│               │                                                 │
│               ├─▶ SNAT: 10.128.0.5 → 192.168.1.10             │
│               │   (conntrack state created)                    │
│               │                                                 │
│   ┌───────────▼─────────┐                                      │
│   │ eth0 (physical NIC) │                                      │
│   │ 192.168.1.10        │ ────────────▶ External (8.8.8.8)    │
│   └─────────────────────┘                                      │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**OVN NBDB Configuration**:

```bash
# Static route in cluster router (src-ip route)
$ ovn-nbctl lr-route-list ovn_cluster_router
IPv4 Routes
Route Table <main>:
             10.244.1.0/24                 10.244.1.2 src-ip
             10.129.0.0/24                 10.129.0.2 src-ip
```

**iptables MASQUERADE Rule**:

```bash
# MASQUERADE rule for pod cluster network
$ iptables-save -t nat | grep MASQUERADE
-A POSTROUTING -s 10.244.0.0/16 -j MASQUERADE

# Detailed view
$ iptables -t nat -L POSTROUTING -n -v
Chain POSTROUTING (policy ACCEPT)
 pkts bytes target     prot opt in     out     source               destination
12345  890K MASQUERADE  all  --  *      *       10.244.0.0/16        0.0.0.0/0
```

**Return Traffic (Reply Path)**:

```
External (8.8.8.8) → 192.168.1.10:ephemeral-port
   │
   └─▶ eth0 (physical NIC on worker-1)
       │
       └─▶ iptables CONNTRACK
           │ (reverse DNAT: 192.168.1.10:ephemeral → 10.128.0.5:original-port)
           │
           └─▶ ovn-k8s-mp0
               │
               └─▶ OVN cluster router
                   │
                   └─▶ OVN node switch
                       │
                       └─▶ pod-1 (10.128.0.5)
```

**Why This Design**:
- Pod cluster network (10.244.0.0/16) is **RFC1918 private** - not routable on Internet
- MASQUERADE provides **dynamic SNAT** to node's external IP
- **Stateful NAT** (Linux conntrack) ensures replies reach correct pod
- **Source IP hiding** for security and address conservation
- Works with **dynamic node IPs** (cloud environments)

**Performance**: 
- **Latency**: ~1-5ms (includes NAT processing + external network RTT)
- **Throughput**: Up to 10 Gbps (limited by physical NIC)

**Troubleshooting**:

```bash
# Verify router static route (src-ip)
$ ovn-nbctl lr-route-list ovn_cluster_router | grep src-ip

# Check iptables MASQUERADE rule
$ iptables -t nat -L POSTROUTING -n -v | grep 10.128.0.0

# Check conntrack entries for pod
$ conntrack -L | grep 10.128.0.5

# Test from pod
$ kubectl exec pod-1 -- ping -c 3 8.8.8.8
$ kubectl exec pod-1 -- curl -I https://google.com

# Capture on management port (pre-NAT, pod IP visible)
$ tcpdump -i ovn-k8s-mp0 -n host 10.128.0.5

# Capture on physical uplink (post-NAT, node IP visible)
$ tcpdump -i eth0 -n host 192.168.1.10 and dst 8.8.8.8
```

---

### 5. Host to Pod

**Use Case**:
- Kubelet health checks (livenessProbe, readinessProbe)
- Node-local services accessing pods
- Debugging from host (curl, ping, netcat)
- Prometheus metrics scraping from node exporter

**Example**: host (192.168.1.10) → `pod-1` (10.128.0.5)

**Traffic Flow**:

| step | where | srcIP:port | dstIP:port | comment |
|:-----|:------|:-----------|:-----------|:--------|
| 1 | ovn-k8s-mp0 | 192.168.1.10 | 10.128.0.5 | iptables SNAT to ovn-k8s-mp0 IP 10.244.1.2 |
| 2 | ovn cluster router | 10.244.1.2 | 10.128.0.5 | Route to 10.128.0.5 on local node switch |
| 3 | ovn node switch | 10.244.1.2 | 10.128.0.5 | Forward to destination pod LSP |

**Detailed Explanation**:

```
┌─────────────────────────────────────────────────────────────────┐
│ Host Network Namespace                                          │
│                                                                 │
│   Host process (192.168.1.10) targets pod 10.128.0.5           │
│   │                                                             │
│   └─▶ Linux routing: 10.244.1.0/24 via ovn-k8s-mp0            │
│       │                                                         │
│       └─▶ iptables POSTROUTING:                                │
│           -A POSTROUTING -o ovn-k8s-mp0 -j OVN-KUBE-SNAT-MGMTPORT │
│           │                                                     │
│           └─▶ SNAT to management port IP:                      │
│               192.168.1.10 → 10.244.1.2                        │
│               │                                                 │
│   ┌───────────▼─────────┐                                      │
│   │ ovn-k8s-mp0         │                                      │
│   │ 10.244.1.2/24       │                                      │
│   └───────────┬─────────┘                                      │
│               │                                                 │
└───────────────┼─────────────────────────────────────────────────┘
                │ (OVS br-int internal port)
                ▼
┌─────────────────────────────────────────────────────────────────┐
│ OVN Logical Topology                                            │
│                                                                 │
│   ┌──────────────────────────────┐                            │
│   │ Management Port LSP          │                            │
│   │   Name: stor-worker-1        │                            │
│   │   Src: 10.244.1.2            │ (SNATed from host IP)      │
│   │   Dst: 10.128.0.5            │                            │
│   └──────┬───────────────────────┘                            │
│          │                                                      │
│   ┌──────▼───────────────────────┐                            │
│   │ OVN Cluster Router           │                            │
│   │   Route: 10.244.1.0/24 via   │                            │
│   │          rtos-worker-1        │                            │
│   └──────┬───────────────────────┘                            │
│          │                                                      │
│   ┌──────▼───────────────────────┐                            │
│   │ OVN Node Switch (worker-1)   │                            │
│   │   LSP: default_pod-1         │                            │
│   └──────┬───────────────────────┘                            │
│          │                                                      │
└──────────┼──────────────────────────────────────────────────────┘
           │ (veth pair)
           ▼
┌─────────────────────────────────────────────────────────────────┐
│ Pod Network Namespace                                           │
│                                                                 │
│   ┌─────────────┐                                              │
│   │   pod-1     │  Receives packet from 10.244.1.2             │
│   │ 10.128.0.5  │  (management port IP, not raw host IP)       │
│   └─────────────┘                                              │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**iptables SNAT Configuration**:

```bash
# SNAT rule for traffic to ovn-k8s-mp0
$ iptables-save -t nat | grep ovn-k8s-mp0
-A POSTROUTING -o ovn-k8s-mp0 -j OVN-KUBE-SNAT-MGMTPORT
-A OVN-KUBE-SNAT-MGMTPORT -o ovn-k8s-mp0 -m comment --comment "OVN SNAT to Management Port" -j SNAT --to-source 10.244.1.2

# Detailed chain
$ iptables -t nat -L OVN-KUBE-SNAT-MGMTPORT -n -v
Chain OVN-KUBE-SNAT-MGMTPORT (1 references)
 pkts bytes target     prot opt in     out     source               destination
 1234  123K SNAT       all  --  *      ovn-k8s-mp0  0.0.0.0/0       0.0.0.0/0    to:10.244.1.2
```

**Why SNAT is Required**:
- Host IP (192.168.1.10) is **not in OVN routing table** - OVN doesn't know how to route back
- OVN cluster router only has routes for pod subnets (10.244.1.0/24, 10.129.0.0/24, etc.)
- SNAT to management port IP (10.244.1.2) makes traffic **appear** to originate from OVN network
- Pod sees source IP as 10.244.1.2 (not raw host IP), but this is transparent
- Reply traffic routes correctly through OVN topology back to management port

**Host Routing Configuration**:

```bash
# Route for pod subnet via management port
$ ip route show | grep 10.128.0.0
10.244.1.0/24 dev ovn-k8s-mp0 proto kernel scope link src 10.244.1.2
```

**Performance**: ~0.2ms latency (local routing + SNAT overhead)

**Troubleshooting**:

```bash
# Verify host route to pod subnet
$ ip route get 10.128.0.5
10.128.0.5 dev ovn-k8s-mp0 src 10.244.1.2

# Check iptables SNAT rule
$ iptables -t nat -L POSTROUTING -n -v | grep ovn-k8s-mp0

# Test from host
$ curl http://10.128.0.5:8080
$ ping 10.128.0.5

# Capture on management port (host side)
$ tcpdump -i ovn-k8s-mp0 -n dst 10.128.0.5

# Check from inside pod (sees source as 10.244.1.2)
$ kubectl exec pod-1 -- tcpdump -i eth0 -n src 10.244.1.2
```

---

## OVN Topology Reference

### Interconnect Mode Logical Topology

See [Logical Topology](../../architecture/topology.md) for comprehensive documentation.

```
┌─────────────────────────────────────────────────────────────┐
│ ovn_cluster_router (Distributed Router)                    │
│                                                             │
│   Router Ports:                                             │
│   - rtos-worker-1: 10.128.0.1/24 (node1 gateway)           │
│   - rtos-worker-2: 10.129.0.1/24 (node2 gateway)           │
│                                                             │
│   Routes (src-ip routes for egress via mgmt port):         │
│   - 10.244.1.0/24 → 10.244.1.2 src-ip                      │
│   - 10.129.0.0/24 → 10.129.0.2 src-ip                      │
│                                                             │
│   Router Policies (pod-to-host traffic):                    │
│   - priority 1004: dst==<host-ip> → reroute mgmt-port-ip   │
│                                                             │
└──────┬──────────────────────────┬───────────────────────────┘
       │                          │
       │                          │ (transit switch for cross-node)
       │                          │
┌──────▼──────────┐        ┌──────▼──────────┐
│ Node Switch     │        │ Node Switch     │
│ (worker-1)      │        │ (worker-2)      │
│ 10.244.1.0/24   │        │ 10.129.0.0/24   │
│                 │        │                 │
│ LSPs:           │        │ LSPs:           │
│ - pod-1         │        │ - pod-3         │
│ - pod-2         │        │ - pod-4         │
│ - stor-worker-1 │        │ - stor-worker-2 │
│   (mgmt port    │        │   (mgmt port    │
│    10.244.1.2)  │        │    10.129.0.2)  │
└─────────────────┘        └─────────────────┘
```

### Physical Network Components

See [Data Plane Implementation](../../architecture/data-plane-implementation.md) for details.

```
┌─────────────────────────────────────────────────────────────┐
│ Host Network Namespace                                      │
│                                                             │
│   Physical NIC: eth0 (192.168.1.10/24)                     │
│   │                                                         │
│   ├─▶ br-ex (external bridge, Shared Gateway Mode)         │
│   │   └─▶ breth0 (internal port with node IP)              │
│   │                                                         │
│   └─▶ ovn-k8s-mp0 (management port, 10.244.1.2/24)         │
│       │                                                     │
│       └─▶ OVS br-int (integration bridge)                  │
│           │                                                 │
│           ├─▶ veth pairs to pod network namespaces         │
│           │   - veth_pod1 ↔ pod-1 eth0                     │
│           │   - veth_pod2 ↔ pod-2 eth0                     │
│           │                                                 │
│           ├─▶ patch-br-int-to-br-ex (patch port)           │
│           │                                                 │
│           └─▶ ovn-worker2-0 (GENEVE tunnel, UDP 6081)      │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## Performance Metrics

### Latency by Traffic Pattern

| Traffic Pattern | Average Latency | Factors |
|----------------|-----------------|---------|
| Pod-to-Pod (same node) | ~0.1ms | OVS kernel module L2 switching |
| Pod-to-Pod (cross-node) | ~0.5-2ms | GENEVE encap/decap + network RTT + tunnel overhead |
| Pod-to-Host | ~0.2ms | OVN router policy + management port local delivery |
| Pod-to-External | ~1-5ms | SNAT overhead + external network RTT |
| Host-to-Pod | ~0.2ms | SNAT + OVN routing via management port |

### Throughput by Traffic Pattern

| Traffic Pattern | Typical Throughput | Bottleneck |
|----------------|-------------------|------------|
| Pod-to-Pod (same node) | ~40 Gbps | CPU (OVS kernel module, kernel networking) |
| Pod-to-Pod (cross-node) | ~10 Gbps | Physical NIC bandwidth, GENEVE overhead (~5-10%) |
| Pod-to-External | ~10 Gbps | Physical NIC bandwidth, NAT conntrack table size |

**Tuning Considerations**:
- **OVS Kernel Module**: Faster than OVS-DPDK for small packets (<1500 MTU)
- **GENEVE Overhead**: ~50 bytes per packet (IP + UDP + GENEVE headers)
- **MTU Considerations**: Reduce pod MTU to 1450 to avoid fragmentation with GENEVE
- **NAT Conntrack**: Tune `nf_conntrack_max` for high-connection workloads

---

## Debugging Tools

### OVN Trace

Simulate packet flow through OVN logical topology:

```bash
# Pod-to-pod same node
ovn-trace --detailed worker-1 'inport=="default_pod-1" && eth.src==0a:58:0a:80:00:05 && ip4.src==10.128.0.5 && ip4.dst==10.128.0.6'

# Pod-to-pod cross-node
ovn-trace --detailed worker-1 'inport=="default_pod-1" && eth.src==0a:58:0a:80:00:05 && ip4.src==10.128.0.5 && ip4.dst==10.129.0.5'

# Pod-to-external
ovn-trace --detailed worker-1 'inport=="default_pod-1" && eth.src==0a:58:0a:80:00:05 && ip4.src==10.128.0.5 && ip4.dst==8.8.8.8'

# Pod-to-host
ovn-trace --detailed worker-1 'inport=="default_pod-1" && eth.src==0a:58:0a:80:00:05 && ip4.src==10.128.0.5 && ip4.dst==192.168.1.10'
```

### tcpdump Capture Points

```bash
# Inside pod network namespace
kubectl exec -it pod-1 -- tcpdump -i eth0 -n

# On veth host side
POD_VETH=$(ip link | grep -A1 "veth.*@if.*" | head -1 | awk '{print $2}' | cut -d@ -f1)
tcpdump -i $POD_VETH -n

# On OVS br-int (requires mirror setup)
ovs-vsctl -- --id=@m create mirror name=mirror1 select-all=true output-port=LOCAL \
  -- set bridge br-int mirrors=@m
tcpdump -i br-int -n

# On management port
tcpdump -i ovn-k8s-mp0 -n

# On physical uplink
tcpdump -i eth0 -n

# GENEVE tunnel traffic (cross-node packets)
tcpdump -i eth0 udp port 6081 -n -vv
```

### OVS Flow Inspection

```bash
# Dump all flows on br-int
ovs-ofctl dump-flows br-int

# Filter by pod MAC address
POD_MAC="0a:58:0a:80:00:05"
ovs-ofctl dump-flows br-int | grep $POD_MAC

# Filter by pod IP
POD_IP="10.128.0.5"
ovs-ofctl dump-flows br-int | grep $POD_IP

# Check flow statistics
ovs-ofctl dump-flows br-int --names

# Check specific OpenFlow table
ovs-ofctl dump-flows br-int table=0  # Ingress port dispatch
ovs-ofctl dump-flows br-int table=16 # Logical switch ingress
ovs-ofctl dump-flows br-int table=32 # Logical router ingress
```

### Connectivity Testing

```bash
# Pod-to-pod same node
kubectl exec pod-1 -- ping -c 3 10.128.0.6

# Pod-to-pod cross-node
kubectl exec pod-1 -- ping -c 3 10.129.0.5

# Pod-to-host
kubectl exec pod-1 -- curl -k https://192.168.1.10:6443/healthz

# Pod-to-external
kubectl exec pod-1 -- ping -c 3 8.8.8.8
kubectl exec pod-1 -- curl -I https://www.google.com

# Host-to-pod
curl http://10.128.0.5:8080
ping 10.128.0.5
```

---

## See Also

### Related Documentation

- [Architecture Overview](../../architecture/index.md) - OVN-Kubernetes Interconnect Mode architecture
- [Logical Topology](../../architecture/topology.md) - OVN logical network components
- [Gateway Modes](../../architecture/gateway-modes.md) - Shared vs Local gateway configuration
- [Data Plane Implementation](../../architecture/data-plane-implementation.md) - Physical network components
- [Pod Lifecycle Flows](../pod-lifecycle/index.md) - Pod creation, IPAM, deletion workflows
- [Service Load Balancing](../service-loadbalancing/index.md) - Service traffic flows
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md) - Zone controller pod handling

### External Resources

- [OVN Architecture](https://docs.ovn.org/en/latest/intro/index.html) - OVN logical network concepts
- [OVS Documentation](https://www.openvswitch.org/support/dist-docs/) - OpenFlow and OVS internals
- [GENEVE RFC 8926](https://datatracker.ietf.org/doc/html/rfc8926) - GENEVE tunnel encapsulation
- [Kubernetes Networking](https://kubernetes.io/docs/concepts/services-networking/) - K8s networking model

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-06-30 | Documentation Team | Initial pod traffic flows (Phase 7R) |

---

**Status**: ✅ **COMPLETE** - All pod traffic patterns documented with architecture alignment

<!-- code-validated: d1130b92a 2026-12-01 -->
