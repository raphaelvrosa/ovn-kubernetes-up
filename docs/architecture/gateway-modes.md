# Gateway Modes in OVN-Kubernetes

> **Last Updated**: 2026-07-20  
> **Architecture Level**: Data Plane Configuration  
> **Applies To**: Interconnect Mode (default)  
> **Validated Against**: KIND cluster (3 nodes, OVN_GATEWAY_MODE=local, v1.35.0, OVS 3.6.2)

---

## Overview

Gateway modes define how egress traffic (Pod → External Network) is NAT-translated and routed out of the node. Both modes share the **same physical bridge topology** (`breth0` with the node's physical NIC as a port). The difference is **where SNAT happens** and **how the packet exits the OVN logical pipeline**.

**Two Gateway Modes:**
1. **Shared Gateway** (Default) — Pod egress stays inside the OVN logical pipeline through the gateway router (GR). SNAT is performed by OVN (`ct_snat`) on the GR.
2. **Local Gateway** — Pod egress exits OVN early via the management port (`ovn-k8s-mp0`) into the host network stack. SNAT is performed by nftables masquerade rules on the host.

**Why Gateway Modes Matter:**
- Determines where egress SNAT is performed (OVN vs host nftables)
- Affects how service (ClusterIP) traffic is routed from the host
- Influences load balancer, EgressIP, and NodePort behavior
- Changes the role of the management port (ovn-k8s-mp0) in the data path

---

## Shared Physical Topology (Both Modes)

Both gateway modes create the same physical bridge layout during node initialization. The node's primary NIC (eth0) is placed under OVS control:

```
┌─────────────────────────────────────────────────────────────────┐
│ Node (both shared and local gateway modes)                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌────────────────────────────────────────────────────────┐     │
│  │ br-int (OVS Integration Bridge, fail_mode: secure)     │     │
│  │  - pod veth ports                                      │     │
│  │  - ovn-k8s-mp0 (management port, 10.244.X.2/24)       │     │
│  │  - geneve tunnel ports (to other nodes)                │     │
│  │  - patch-br-int-to-breth0_<node>                       │     │
│  └────────────────────────────────────────────────────────┘     │
│                          ↕ (patch port)                          │
│  ┌────────────────────────────────────────────────────────┐     │
│  │ breth0 (OVS External Bridge, fail_mode: standalone)    │     │
│  │  - breth0 internal port (node IP + masquerade IPs)     │     │
│  │  - eth0 (physical NIC, no IP, managed by OVS)         │     │
│  │  - patch-breth0_<node>-to-br-int                       │     │
│  └────────────────────────────────────────────────────────┘     │
│                          ↕ (physical)                            │
│                    [eth0 — no IP address]                        │
│                          ↕                                       │
│                   [Physical Network]                             │
└─────────────────────────────────────────────────────────────────┘
```

**Key points shared between both modes:**
- eth0 is OVS-managed (no IP address, pure forwarding port on breth0)
- Node IP lives on the `breth0` internal port (OVS moves it from eth0 during init)
- br-int and breth0 are connected via OVS patch ports
- The bridge name is `br<interface>` (e.g., `breth0` for eth0)
- The bridge mapping `physnet:breth0` connects OVN's external logical switch to the physical bridge

**Verified from running cluster (ovn-worker node, 172.18.0.4):**

```bash
$ ovs-vsctl show
# Bridge breth0
#     fail_mode: standalone
#     Port eth0
#         Interface eth0
#     Port breth0
#         Interface breth0
#             type: internal
#     Port patch-breth0_ovn-worker-to-br-int
#         Interface patch-breth0_ovn-worker-to-br-int
#             type: patch
#             options: {peer=patch-br-int-to-breth0_ovn-worker}
# Bridge br-int
#     fail_mode: secure
#     datapath_type: system
#     Port ovn-k8s-mp0
#         Interface ovn-k8s-mp0
#             type: internal
#     Port patch-br-int-to-breth0_ovn-worker
#         Interface patch-br-int-to-breth0_ovn-worker
#             type: patch
#             options: {peer=patch-breth0_ovn-worker-to-br-int}
#     Port ovn-23a300-0            (geneve tunnel)
#     Port ovn-7d5822-0            (geneve tunnel)
#     Port 0796b0bb84bb8d9         (pod veth)
#     Port 61e1324c159e20b         (pod veth)
#     Port afef13d840e5ebc         (pod veth)

$ ovs-vsctl get open_vswitch . external_ids:ovn-bridge-mappings
# "physnet:breth0"
```

---

## Shared Gateway Mode (Default)

### Architecture

**Definition**: Pod egress traffic stays inside OVN's logical pipeline all the way through the gateway router (GR\_\<node\>). SNAT is performed by OVN's conntrack (`ct_snat`) on the gateway router.

**Key Characteristic**: OVN handles both routing and SNAT for pod egress. The host's iptables/nftables are used for service routing (kube-proxy or equivalent).

### Traffic Flow: Pod → Internet

**Example:** Pod (10.244.0.5) accesses external IP (8.8.8.8)

```
1. Pod eth0 (10.244.0.5)
   └─> Packet: src=10.244.0.5, dst=8.8.8.8

2. veth pair → br-int → OVN logical switch (ovn-worker)

3. OVN Logical Switch → Cluster Router
   ├─> Port: stor-ovn-worker → rtos-ovn-worker (10.244.0.1)
   ├─> Cluster router src-ip route: 10.244.0.0/16 → join switch
   └─> Exit via rtoj-ovn_cluster_router (100.64.0.1)

4. Join Switch → Gateway Router (GR_ovn-worker)
   ├─> Port: jtor-GR_ovn-worker → rtoj-GR_ovn-worker (100.64.0.4)
   ├─> GR SNAT: ct_snat(src=10.244.0.5 → src=192.168.1.10)
   ├─> GR default route: 0.0.0.0/0 → physical gateway
   └─> Exit via rtoe-GR_ovn-worker (node IP)

5. External Switch (ext_ovn-worker)
   ├─> Port: etor-GR_ovn-worker → breth0_ovn-worker (localnet)
   └─> Localnet maps to breth0 via physnet bridge mapping

6. breth0 → eth0 → Physical Network
   └─> Packet: src=192.168.1.10 (node IP), dst=8.8.8.8
```

**Key Points:**
- SNAT happens in OVN (ct_snat on the gateway router), not on the host
- Pod IP is translated to node IP by OVN before the packet reaches the host
- The packet enters the physical network already NATted

### Configuration

**Default Behavior:** Shared gateway is the default mode — no explicit configuration needed.

### Advantages

| Benefit | Description |
|---------|-------------|
| **Simplicity** | Default configuration, no additional setup |
| **Single Interface** | No need for secondary NICs or VLANs |
| **Wide Compatibility** | Works with all cloud providers (AWS, Azure, GCP) |
| **Easy Troubleshooting** | Single egress path through OVN to trace |

### Disadvantages

| Limitation | Description |
|------------|-------------|
| **OVS Manages Physical NIC** | Kernel loses direct control of eth0 |
| **Single Failure Domain** | OVS issues affect node connectivity |

### Use Cases

**Recommended For:**
- Standard Kubernetes deployments (default)
- Public cloud environments (AWS, Azure, GCP)
- Single-network nodes (one physical interface)
- Development and test environments

---

## Local Gateway Mode

### Architecture

**Definition**: Pod egress traffic exits the OVN logical pipeline **early** via the management port (`ovn-k8s-mp0`) into the host's network stack. SNAT is performed by **nftables masquerade rules** on the host, and the packet is then routed out via `breth0` using the host's routing table.

**Key Characteristic**: OVN routes local pod traffic to the management port instead of through the gateway router. The host's nftables handle SNAT. The gateway router (GR\_\<node\>) still exists and handles service load balancing and host-originated service traffic.

### OVN Logical Topology

The OVN logical topology in local gateway mode (per-node zone in interconnect mode):

```
┌──────────────────────────────────────────────────────────────────────┐
│ OVN Logical Topology (ovn-worker zone)                               │
│                                                                      │
│  ┌──────────────────────────────────────────────────────────┐       │
│  │ Logical Switch: ovn-worker (node switch)                  │       │
│  │  Ports:                                                   │       │
│  │   - k8s-ovn-worker (ovn-k8s-mp0, 10.244.0.2)  ←─ mp0    │       │
│  │   - pod ports (10.244.0.x)                                │       │
│  │   - stor-ovn-worker → rtos-ovn-worker (to cluster router)│       │
│  └──────────────────────────────────────────────────────────┘       │
│                          ↕                                           │
│  ┌──────────────────────────────────────────────────────────┐       │
│  │ Logical Router: ovn_cluster_router                        │       │
│  │  Ports:                                                   │       │
│  │   - rtos-ovn-worker (10.244.0.1/24) → node switch        │       │
│  │   - rtoj-ovn_cluster_router (100.64.0.1/16) → join       │       │
│  │   - rtots-ovn-worker (100.88.0.4/16) → transit switch    │       │
│  │  Key src-ip Routes (local gateway mode):                  │       │
│  │   - 10.244.0.0/24 → 10.244.0.2 src-ip  ← TO MP0!        │       │
│  │   - 10.244.0.0/16 → 100.64.0.4 src-ip  ← to GR (remote) │       │
│  └──────────────────────────────────────────────────────────┘       │
│                          ↕                                           │
│  ┌──────────────────────────────────────────────────────────┐       │
│  │ Logical Switch: join                                      │       │
│  │  Ports:                                                   │       │
│  │   - jtor-ovn_cluster_router (to cluster router)           │       │
│  │   - jtor-GR_ovn-worker (to gateway router)               │       │
│  └──────────────────────────────────────────────────────────┘       │
│                          ↕                                           │
│  ┌──────────────────────────────────────────────────────────┐       │
│  │ Logical Router: GR_ovn-worker (gateway router)            │       │
│  │  Ports:                                                   │       │
│  │   - rtoj-GR_ovn-worker (100.64.0.4/16) → join            │       │
│  │   - rtoe-GR_ovn-worker (172.18.0.4/16) → ext switch      │       │
│  │  NAT: SNAT 10.244.0.0/16 → 172.18.0.4 (for remote pods) │       │
│  │  Services: ct_lb_mark (load balancing for ClusterIPs)     │       │
│  │  Options: lb_force_snat_ip=router_ip                      │       │
│  └──────────────────────────────────────────────────────────┘       │
│                          ↕                                           │
│  ┌──────────────────────────────────────────────────────────┐       │
│  │ Logical Switch: ext_ovn-worker (external switch)          │       │
│  │  Ports:                                                   │       │
│  │   - etor-GR_ovn-worker (from gateway router)             │       │
│  │   - breth0_ovn-worker (localnet:physnet → breth0 bridge) │       │
│  └──────────────────────────────────────────────────────────┘       │
│                                                                      │
│  ┌──────────────────────────────────────────────────────────┐       │
│  │ Logical Switch: transit_switch (interconnect)             │       │
│  │   (connects zones in IC mode)                             │       │
│  └──────────────────────────────────────────────────────────┘       │
└──────────────────────────────────────────────────────────────────────┘
```

**The critical route** that makes local gateway mode work:

```
10.244.0.0/24 → 10.244.0.2 src-ip    (local pod subnet → management port)
```

This `src-ip` policy route matches traffic by **source IP**. When a pod (10.244.0.5) sends to any external destination, the cluster router matches the source against this /24 route and forwards the packet to the management port (10.244.0.2) — **bypassing the gateway router entirely**.

**Verified from running cluster (ovn-worker):**

```bash
$ ovn-nbctl lr-route-list ovn_cluster_router
# IPv4 Routes
# Route Table <main>:
#            10.244.0.0/24                10.244.0.2 src-ip    ← local pods → mp0
#            10.244.0.0/16                100.64.0.4 src-ip    ← remote pods → GR
#            10.244.1.0/24                100.88.0.3 dst-ip    ← worker2 pods via transit
#            10.244.2.0/24                100.88.0.2 dst-ip    ← ctrl-plane pods via transit
#               100.64.0.2                100.88.0.2 dst-ip
#               100.64.0.3                100.88.0.3 dst-ip
#               100.64.0.4                100.64.0.4 dst-ip
```

### Traffic Flow: Pod → Internet (Local Gateway)

**Example:** Pod (10.244.0.5) on ovn-worker accesses external website (8.8.8.8)

```
1. Pod eth0 (10.244.0.5)
   └─> Packet: src=10.244.0.5, dst=8.8.8.8

2. veth pair → br-int → OVN logical switch (ovn-worker)

3. OVN Logical Switch → Cluster Router
   ├─> Port: stor-ovn-worker → rtos-ovn-worker (10.244.0.1)
   ├─> src-ip route match: src 10.244.0.5 ∈ 10.244.0.0/24
   ├─> Route: 10.244.0.0/24 → 10.244.0.2 (management port)
   └─> Forward back to node switch → k8s-ovn-worker port

4. Management Port (ovn-k8s-mp0)
   ├─> Packet enters host network stack: src=10.244.0.5, dst=8.8.8.8
   └─> Host routing table consulted

5. Host Routing Decision
   ├─> Route: default via 172.18.0.1 dev breth0
   └─> Packet forwarded to breth0

6. nftables Masquerade (table inet ovn-kubernetes)
   ├─> Chain: ovn-kube-local-gw-masq (postrouting, priority srcnat+1)
   ├─> Jump to ovn-kube-pod-subnet-masq
   ├─> Rule: ip saddr 10.244.0.0/24 masquerade
   └─> SNAT: src=10.244.0.5 → src=172.18.0.4 (breth0 IP)

7. breth0 → eth0 → Physical Network
   └─> Packet: src=172.18.0.4 (node IP), dst=8.8.8.8
       Routed via 172.18.0.1 (default gateway)
```

### Traffic Flow: Host → Service (ClusterIP)

Host-originated service traffic uses the gateway router via masquerade link-local addresses on breth0:

```
1. Host process sends to ClusterIP (e.g., 10.96.0.10:53)

2. Host Routing Decision
   ├─> Route: 10.96.0.0/16 via 169.254.0.4 dev breth0 src 169.254.0.2
   └─> 169.254.0.4 = dummy next-hop masquerade IP (PERMANENT ARP on breth0)

3. breth0 → ext_ovn-worker → GR_ovn-worker (rtoe port)

4. Gateway Router (GR_ovn-worker)
   ├─> ct_lb_mark: DNAT to backend pod (e.g., 10.244.0.3:53)
   ├─> force_snat_for_lb: SNAT to router IP
   └─> Route to backend via join → cluster router → node switch

5. Reply traffic routed back via GR → ext switch → breth0
```

### Traffic Flow: Host → Pod (via mp0)

```
1. Host process sends to pod IP (e.g., 10.244.0.5)

2. Host Routing Decision
   ├─> Route: 10.244.0.0/16 via 10.244.0.1 dev ovn-k8s-mp0
   └─> 10.244.0.1 = cluster router port (PERMANENT ARP on mp0)

3. ovn-k8s-mp0 → br-int → OVN switch (ovn-worker) → pod port

4. nftables mgmtport-snat (for reply routing)
   ├─> Chain: mgmtport-snat (postrouting, priority srcnat)
   ├─> oifname == "ovn-k8s-mp0": SNAT to 10.244.0.2
   └─> Ensures replies return via mp0 to the host
```

### Masquerade IP Addresses

Local gateway mode uses a configurable masquerade subnet for link-local communication between the host and the OVN gateway router. In this validated cluster, `OVN_V4_MASQUERADE_SUBNET=169.254.0.0/17`:

| Address | Role | Location |
|---------|------|----------|
| 169.254.0.1 | OVN masquerade IP | PERMANENT ARP on breth0; used by OVN for masquerade traffic |
| 169.254.0.2 | Host masquerade IP | IP address on breth0 internal port; source for host→GR service traffic |
| 169.254.0.3 | ETP local masquerade IP | Reachable via ovn-k8s-mp0; used for externalTrafficPolicy=Local |
| 169.254.0.4 | Dummy next-hop IP | PERMANENT ARP on breth0; next-hop for service routes (10.96.0.0/16) |
| 169.254.0.5 | Service hairpin IP | Used for OVN service hairpin traffic |

**Verified from running cluster (ovn-worker):**

```bash
$ ip addr show breth0
# breth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
#     inet 172.18.0.4/16 brd 172.18.255.255 scope global breth0
#     inet 169.254.0.2/17 brd 169.254.127.255 scope global breth0

$ ip neigh show dev breth0
# 169.254.0.1 lladdr 0a:58:a9:fe:00:01 PERMANENT
# 169.254.0.4 lladdr 0a:58:a9:fe:00:04 PERMANENT
# 172.18.0.1 lladdr f6:fc:f1:ba:8a:23 REACHABLE
```

### Management Port (ovn-k8s-mp0)

The management port is the host's entry point into the OVN logical network. In local gateway mode, it serves as the **primary egress path for local pod traffic**.

| Property | Value (ovn-worker) |
|----------|-------------------|
| **Interface** | ovn-k8s-mp0 (OVS internal port on br-int) |
| **IP Address** | 10.244.0.2/24 (in the node's pod subnet) |
| **OVN Identity** | Port `k8s-ovn-worker` on logical switch `ovn-worker` |
| **Gateway** | 10.244.0.1 (cluster router port, PERMANENT ARP) |

**Routes via ovn-k8s-mp0:**
```bash
$ ip route show dev ovn-k8s-mp0
# 10.244.0.0/24 proto kernel scope link src 10.244.0.2    (local pod subnet)
# 10.244.0.0/16 via 10.244.0.1                            (all pods via cluster router)
# 169.254.0.3 via 10.244.0.1                              (ETP local masquerade IP)
```

**Policy routing (table 7):**
```bash
$ ip rule show
# 30:   from all fwmark 0x1745ec lookup 7
# 5999: from all fwmark 0x3f0 lookup main

$ ip route show table 7
# 10.96.0.0/16 via 10.244.0.1 dev ovn-k8s-mp0
```

Table 7 provides an alternative service routing path through `ovn-k8s-mp0` for packets marked with fwmark `0x1745ec`, used for specific internal traffic policy scenarios.

### nftables Rules (table `inet ovn-kubernetes`)

Local gateway mode creates a native nftables table `inet ovn-kubernetes` with masquerade and SNAT chains. These rules are **not visible through legacy iptables commands** — only through `nft list ruleset`.

**Verified from running cluster (ovn-worker):**

```bash
$ nft list table inet ovn-kubernetes

# --- Pod egress masquerade ---
# chain ovn-kube-local-gw-masq {
#     comment "OVN local gateway masquerade"
#     type nat hook postrouting priority srcnat + 1; policy accept;
#     ip saddr 169.254.0.1 masquerade          ← OVN masquerade IP
#     jump ovn-kube-pod-subnet-masq            ← pod subnet masquerade
#     jump ovn-kube-udn-masq                   ← UDN masquerade
# }
#
# chain ovn-kube-pod-subnet-masq {
#     ip saddr 10.244.0.0/24 masquerade        ← LOCAL pods get masqueraded
# }
#
# chain ovn-kube-udn-masq {
#     comment "OVN UDN masquerade"
#     ip saddr != 169.254.0.0/29 ip daddr != 10.96.0.0/16
#         ip saddr 169.254.0.0/17 masquerade   ← UDN masquerade IPs
# }
#
# --- Management port SNAT (host → pod replies) ---
# chain mgmtport-snat {
#     comment "OVN SNAT to Management Port"
#     type nat hook postrouting priority srcnat; policy accept;
#     oifname != "ovn-k8s-mp0" return          ← only for mp0 traffic
#     meta l4proto . th dport @mgmtport-no-snat-nodeports return
#     ip saddr 10.244.0.2 return               ← skip if already mp0 IP
#     ip daddr . meta l4proto . th dport @mgmtport-no-snat-services-v4 return
#     ip saddr @mgmtport-no-snat-subnets-v4 return
#     snat ip to 10.244.0.2                    ← SNAT to mp0 IP
# }
#
# --- ICMP filtering ---
# chain no-pmtud {
#     comment "Block egress needs frag/packet too big to remote k8s nodes"
#     type filter hook output priority filter; policy accept;
#     ip daddr @remote-node-ips-v4
#         icmp type destination-unreachable icmp code 4 drop
# }
#
# --- Egress IP enforcement ---
# chain ovn-kube-egress-ip {
#     comment "OVN egress IP traffic handling"
#     type filter hook postrouting priority srcnat + 1; policy accept;
#     ip saddr 10.244.0.0/16 meta mark 0x000003f1 drop
# }
```

**iptables mangle (CONNMARK for service reply routing):**

```bash
$ iptables -t mangle -L PREROUTING -n -v
# mark 0x3f0 → CONNMARK save     (save mark to connection tracking)
# mark 0x0   → CONNMARK restore  (restore mark on reply packets)
```

### Configuration

**Enable Local Gateway Mode:**

Local gateway mode is enabled via the `OVN_GATEWAY_MODE` environment variable in the ovnkube-node DaemonSet:

```yaml
# ovnkube-node DaemonSet env vars
- name: OVN_GATEWAY_MODE
  value: local
```

Or via CLI flag: `--gateway-mode=local`

**Optional flags (auto-detected if not set):**
- `--gateway-interface` — Network interface for the gateway bridge. Defaults to the interface with the default route. **Note:** `--gateway-vlanid` is only valid for shared gateway mode.
- `--gateway-nexthop` — External default gateway IP. Auto-detected from the default route.

**Verified from running cluster:**

```bash
$ kubectl get daemonset ovnkube-node -n ovn-kubernetes -o yaml | grep -A1 OVN_GATEWAY
# - name: OVN_GATEWAY_MODE
#   value: local
# - name: OVN_GATEWAY_OPTS
#   (empty — no extra flags, auto-detected)
```

**Masquerade subnet configuration:**

```bash
$ kubectl get daemonset ovnkube-node -n ovn-kubernetes -o yaml | grep -A1 MASQUERADE
# - name: OVN_V4_MASQUERADE_SUBNET
#   value: 169.254.0.0/17
```

The default masquerade subnet is `169.254.169.0/29`. This cluster overrides it to `169.254.0.0/17` for UDN support.

### Verification

**1. Confirm gateway mode:**

```bash
kubectl get daemonset ovnkube-node -n ovn-kubernetes \
  -o jsonpath='{.spec.template.spec.containers[*].env}' | \
  grep -o '"OVN_GATEWAY_MODE","value":"[^"]*"'
# "OVN_GATEWAY_MODE","value":"local"
```

**2. Check OVS bridge topology (same as shared gateway):**

```bash
ovs-vsctl show
# Bridge breth0
#     Port breth0        (internal, has node IP)
#     Port eth0          (physical NIC, no IP)
#     Port patch-breth0_<node>-to-br-int
```

**3. Verify IP addresses:**

```bash
# eth0 should have NO IP (OVS-managed):
ip addr show eth0
# eth0: master ovs-system, no inet address

# Node IP should be on breth0:
ip addr show breth0
# inet 172.18.0.4/16 scope global breth0
# inet 169.254.0.2/17 scope global breth0    ← masquerade IP

# Management port should have pod subnet IP:
ip addr show ovn-k8s-mp0
# inet 10.244.0.2/24 scope global ovn-k8s-mp0
```

**4. Verify cluster router src-ip route to management port:**

```bash
ovn-nbctl lr-route-list ovn_cluster_router | grep src-ip
# 10.244.0.0/24    10.244.0.2 src-ip     ← local pods → mp0
# 10.244.0.0/16    100.64.0.4 src-ip     ← remote pods → GR
```

**5. Verify nftables masquerade rules:**

```bash
nft list chain inet ovn-kubernetes ovn-kube-pod-subnet-masq
# ip saddr 10.244.0.0/24 masquerade
```

**6. Verify host routes:**

```bash
ip route show
# default via 172.18.0.1 dev breth0
# 10.96.0.0/16 via 169.254.0.4 dev breth0 src 169.254.0.2   ← services via GR
# 10.244.0.0/16 via 10.244.0.1 dev ovn-k8s-mp0               ← pods via mp0
# 169.254.0.0/17 dev breth0 proto kernel scope link src 169.254.0.2
```

**7. Verify gateway router NAT (for service/remote traffic):**

```bash
ovn-nbctl lr-nat-list GR_ovn-worker
# TYPE  EXTERNAL_IP   EXTERNAL_PORT   LOGICAL_IP
# snat  172.18.0.4    32768-60999     10.244.0.0/16
# snat  172.18.0.4    32768-60999     100.64.0.4
```

### Advantages

| Benefit | Description |
|---------|-------------|
| **OVN Handles Services** | ClusterIP load balancing done by OVN gateway router, not iptables |
| **Consistent NAT** | nftables masquerade provides predictable pod SNAT behavior |
| **Host Stack Routing** | Pod egress uses host routing table (full kernel routing features) |
| **Simpler OVN Pipeline** | Pod traffic exits OVN early, reducing logical pipeline hops |

### Disadvantages

| Limitation | Description |
|------------|-------------|
| **OVS Manages Physical NIC** | Same as shared gateway — eth0 is OVS-controlled |
| **nftables Dependency** | Requires nftables on the host (not just iptables) |
| **Dual NAT Paths** | Local pods use nftables, service traffic uses OVN — two paths to debug |
| **nft Required for Inspection** | `iptables -L` does not show the masquerade rules; must use `nft list ruleset` |

### Use Cases

**Recommended For:**
- Deployments requiring OVN-based service load balancing
- Environments where host routing features are needed for egress
- Clusters using User-Defined Networks (UDN) with masquerade
- Clusters using EgressIP or EgressService features

**Note:** Local gateway mode does NOT require a secondary NIC or a dedicated gateway subnet. It uses the same physical topology as shared gateway mode.

---

## Comparison Matrix

| Feature | Shared Gateway | Local Gateway |
|---------|----------------|---------------|
| **Default Mode** | Yes | No (set `OVN_GATEWAY_MODE=local`) |
| **Physical Bridge Topology** | breth0 with eth0 | Same: breth0 with eth0 |
| **eth0 Management** | OVS-managed (no IP) | Same: OVS-managed (no IP) |
| **Node IP Location** | breth0 internal port | Same: breth0 internal port |
| **Secondary NIC Required** | No | No |
| **Pod Egress Path** | OVN pipeline → GR → ext switch → breth0 | OVN → mp0 → host → nftables → breth0 |
| **Pod SNAT Mechanism** | OVN `ct_snat` on GR | nftables masquerade on host |
| **SNAT IP** | Node IP (from GR external port) | Node IP (from breth0, via masquerade) |
| **Service Routing (Host)** | iptables/kube-proxy | OVN GR via 169.254.0.x on breth0 |
| **Masquerade IPs (169.254.x.x)** | Not used for service routing | Used for host→GR service path |
| **Management Port Role** | Host↔Pod communication | Primary pod egress path + host↔pod |
| **nftables Table** | Not created | `inet ovn-kubernetes` with masq chains |
| **Cluster Router Pod Route** | src-ip → GR (via join) | src-ip → mp0 (management port) |

---

## Choosing a Gateway Mode

### Decision Tree

```
START: What gateway mode should I use?

├─ Using the default deployment?
│  └─> Shared Gateway (default, no config needed)
│
├─ Need OVN-based service load balancing (no kube-proxy)?
│  └─> Local Gateway (GR handles ClusterIP routing)
│
├─ Using User-Defined Networks (UDN)?
│  └─> Local Gateway (required for UDN masquerade)
│
├─ Need EgressIP or EgressService features?
│  └─> Local Gateway (better integration with OVN NAT)
│
├─ Using host routing features for egress (policy routing, etc.)?
│  └─> Local Gateway (pod traffic enters host stack)
│
└─ Default/Unsure?
   └─> Shared Gateway (recommended default)
```

### Recommendation Summary

| Scenario | Recommended Mode | Rationale |
|----------|-----------------|-----------|
| **Default K8s deployment** | Shared Gateway | Default, simpler, widely tested |
| **OVN-based services** | Local Gateway | GR handles ClusterIP load balancing |
| **UDN clusters** | Local Gateway | Required for UDN masquerade |
| **EgressIP/EgressService** | Local Gateway | Better OVN NAT integration |
| **Development/Test** | Shared Gateway | Lower complexity |
| **Public Cloud (AWS/Azure/GCP)** | Shared Gateway | Simpler, widely compatible |

---

## Troubleshooting

### Local Gateway Issues

#### Problem: Pod Cannot Reach External Network

**Debug Steps:**

```bash
# 1. Verify gateway mode is local
kubectl get ds ovnkube-node -n ovn-kubernetes \
  -o jsonpath='{.spec.template.spec.containers[*].env}' | grep GATEWAY_MODE

# 2. Check cluster router has src-ip route to mp0
ovn-nbctl lr-route-list ovn_cluster_router | grep src-ip
# Expected: 10.244.X.0/24 → 10.244.X.2 src-ip

# 3. Check ovn-k8s-mp0 is UP with correct IP
ip addr show ovn-k8s-mp0
# Expected: inet 10.244.X.2/24

# 4. Check nftables masquerade rules exist
nft list chain inet ovn-kubernetes ovn-kube-pod-subnet-masq
# Expected: ip saddr 10.244.X.0/24 masquerade
# NOTE: iptables -L will NOT show these rules!

# 5. Check host default route via breth0
ip route show default
# Expected: default via <gateway> dev breth0

# 6. Check breth0 has node IP
ip addr show breth0
# Expected: inet <node-IP>/<mask>

# 7. Trace packet from pod (tcpdump on breth0)
tcpdump -i breth0 -n host 8.8.8.8
# Should see packets with src=<node-IP> (after masquerade)
```

**Common Fixes:**
- Missing nftables rules: Restart ovnkube-node pod
- Wrong cluster router route: Check `ovn-nbctl lr-route-list ovn_cluster_router` for the src-ip route
- mp0 down: Check `ip link show ovn-k8s-mp0`

#### Problem: Host Cannot Reach ClusterIP Services

**Debug Steps:**

```bash
# 1. Check service route via masquerade next-hop
ip route show 10.96.0.0/16
# Expected: 10.96.0.0/16 via 169.254.0.4 dev breth0

# 2. Check masquerade ARP entries
ip neigh show dev breth0 | grep 169.254
# Expected: 169.254.0.4 lladdr <mac> PERMANENT

# 3. Check GR has load balancer rules
ovn-nbctl lr-lb-list GR_<node>
# Expected: Service backends listed

# 4. Check breth0 has masquerade IP
ip addr show breth0 | grep 169.254
# Expected: inet 169.254.X.2/<mask>
```

#### Problem: nftables Rules Not Visible

**Symptoms:** `iptables -t nat -L` shows no masquerade rules

**Root Cause:** Local gateway mode uses **native nftables** (table `inet ovn-kubernetes`), not iptables-nft. The legacy iptables commands do not display native nftables rules.

**Fix:** Always use `nft list ruleset` or `nft list table inet ovn-kubernetes` to inspect local gateway NAT rules.

### Shared Gateway Issues

#### Problem: Pod Cannot Reach Internet

**Debug Steps:**

```bash
# 1. Check GR has SNAT rules
ovn-nbctl lr-nat-list GR_<node>
# Expected: snat rule for pod CIDR → node IP

# 2. Check cluster router routes to GR (not mp0)
ovn-nbctl lr-route-list ovn_cluster_router | grep src-ip
# Expected: 10.244.X.0/16 → <GR-join-IP> src-ip (NOT mp0 IP)

# 3. Check br-ex/breth0 exists and has eth0
ovs-vsctl show | grep -A 5 "Bridge breth0"

# 4. Check node IP is on breth0
ip addr show breth0
# Expected: inet <node-IP>

# 5. Check eth0 has NO IP
ip addr show eth0
# Expected: NO inet address
```

#### Problem: Node Lost Network After OVS Restart

**Symptoms:** Node unreachable after `systemctl restart openvswitch`

**Root Cause:** breth0 configuration lost, eth0 no longer connected

**Fix:**

```bash
# 1. Check if breth0 exists
ovs-vsctl show

# 2. If breth0 missing, restart ovnkube-node (auto-recreates):
kubectl delete pod ovnkube-node-<node> -n ovn-kubernetes

# 3. Emergency recovery (SSH via console/IPMI):
ovs-vsctl add-port breth0 eth0
ip addr del <node-ip>/<mask> dev eth0
ip addr add <node-ip>/<mask> dev breth0
ip link set breth0 up
ip route add default via <gateway> dev breth0
```

---

## Advanced Topics

### User-Defined Networks with Outbound SNAT

**Added**: June 2026 (commits 1ba247874, 2fbcc1f88)

**Use Case:** Cluster UDN (CUDN) pods require outbound SNAT for external connectivity

In local gateway mode, UDN masquerade is handled by the `ovn-kube-udn-masq` nftables chain:

```
chain ovn-kube-udn-masq {
    ip saddr != 169.254.0.0/29 ip daddr != 10.96.0.0/16
        ip saddr 169.254.0.0/17 masquerade
}
```

UDN pods use masquerade IPs from the broader `169.254.0.0/17` subnet (offset by network ID) for external connectivity while maintaining UDN isolation.

### Combining Local Gateway with EgressIP

**Use Case:** Pods in specific namespaces need dedicated egress IP addresses

**Architecture:**
- Local gateway provides base egress via ovn-k8s-mp0 → nftables masquerade
- EgressIP overrides the SNAT IP for matching pods with OVN-level NAT rules

**Configuration:**
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: tenant-a-egress
spec:
  egressIPs:
  - 192.168.1.20  # IP from node's network
  namespaceSelector:
    matchLabels:
      tenant: tenant-a
  nodeSelector:
    matchLabels:
      egress-capable: "true"
```

The nftables chain `ovn-kube-egress-ip` enforces egress IP policy:
```
chain ovn-kube-egress-ip {
    ip saddr 10.244.0.0/16 meta mark 0x3f1 drop
}
```

---

## Summary

**Shared Gateway (Default):**
- Pod egress: OVN pipeline → GR (`ct_snat`) → ext switch → breth0 → eth0
- Service routing: iptables/kube-proxy
- SNAT: OVN conntrack on gateway router
- Use for: Default deployments, cloud environments

**Local Gateway:**
- Pod egress: OVN → ovn-k8s-mp0 → host nftables masquerade → breth0 → eth0
- Service routing: OVN GR via 169.254.0.x masquerade IPs on breth0
- SNAT: nftables (`ip saddr 10.244.X.0/24 masquerade`)
- Use for: OVN-based services, UDN, EgressIP, host routing needs

**Both modes share the same physical topology:** breth0 bridge with eth0 as port, node IP on breth0 internal port, br-int for OVN logical processing.

---

## References

- [OVN-Kubernetes Architecture](./index.md)
- [Node Infrastructure](./c4/components/node.md)
- [Data Plane Implementation](./data-plane-implementation.md)
- [EgressIP Documentation](../api-reference/egress-ip-api-spec.md)
- [OVS Documentation](https://www.openvswitch.org/)

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-25 | Documentation Team | Initial gateway modes documentation |
| 2.0 | 2026-07-20 | Documentation Team | Major rewrite: validated against running KIND cluster. Fixed local gateway topology (same breth0 bridge, not br-local), corrected SNAT mechanism (nftables masquerade via mp0, not iptables or OVN ct_snat), added OVN logical topology, nftables chains, masquerade IP addressing, management port role, verified commands and outputs |

<!-- code-validated: d1130b92a 2026-12-01 -->
