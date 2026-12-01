# OVN Logical Network Topology

> **Last Updated**: 2026-05-25  
> **Architecture Level**: Control Plane / Logical Network Design  
> **Mode**: Interconnect Mode (default, 1 node = 1 zone)

---

## Overview

OVN (Open Virtual Network) provides a **logical network abstraction** layer on top of physical networking. Understanding this logical topology is essential for troubleshooting connectivity, debugging network policies, and optimizing performance.

**Key Concept:** OVN separates logical networking (how the network _should_ behave) from physical networking (how packets _actually_ flow).

**Logical Components:**
- **Logical Switches** - Layer 2 virtual networks (like VLANs)
- **Logical Routers** - Layer 3 routing between logical networks
- **Logical Ports** - Attachment points for pods, routers, and tunnels

**Physical Realization:**
- Logical topology stored in **NBDB** (Northbound Database)
- Physical bindings stored in **SBDB** (Southbound Database)
- **northd** translates NBDB → SBDB
- **ovn-controller** programs **OVS** with OpenFlow rules

---

## Interconnect Mode Topology (Default)

### High-Level Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│ Cluster: 3 Nodes (Each Node = 1 Zone)                              │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  ┌────────────────────────────────────────────────────────────┐   │
│  │ Zone 1 (worker-01)                                         │   │
│  ├────────────────────────────────────────────────────────────┤   │
│  │ [Pod A] ──> [LSP] ──> [node-local-switch]                 │   │
│  │ [Pod B] ──> [LSP] ──> [node-local-switch]                 │   │
│  │                           ↓                                 │   │
│  │                    [LRP: rtos-worker-01]                   │   │
│  │                           ↓                                 │   │
│  │                  [ovn-cluster-router]                      │   │
│  │                     (distributed router)                    │   │
│  │                           ↓                                 │   │
│  │                    [LRP: rtoj-GR-worker-01]                │   │
│  │                           ↓                                 │   │
│  │                     [join-switch]                          │   │
│  │                           ↓                                 │   │
│  │                    [LRP: jtor-worker-01]                   │   │
│  │                           ↓                                 │   │
│  │                  [GR-worker-01]                            │   │
│  │                   (gateway router)                          │   │
│  │                           ↓                                 │   │
│  │                  [external-switch]                         │   │
│  │                           ↓                                 │   │
│  │                  [Physical Network]                        │   │
│  └────────────────────────────────────────────────────────────┘   │
│                                                                     │
│  ┌────────────────────────────────────────────────────────────┐   │
│  │ transit-switch (Cross-Zone Communication)                  │   │
│  ├────────────────────────────────────────────────────────────┤   │
│  │  Remote Port (Zone 1) ←──GENEVE──→ Remote Port (Zone 2)   │   │
│  │  Remote Port (Zone 1) ←──GENEVE──→ Remote Port (Zone 3)   │   │
│  │  Remote Port (Zone 2) ←──GENEVE──→ Remote Port (Zone 3)   │   │
│  └────────────────────────────────────────────────────────────┘   │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

**Key Points:**
- Each **node** is a separate **zone** (default: 1 node = 1 zone)
- Each zone has its own **NBDB** and **SBDB** (local, standalone databases)
- **transit-switch** connects zones via **GENEVE tunnels**
- **ovn-cluster-router** is distributed across all zones
- Each zone has its own **gateway router** (GR)

---

## Logical Topology Components

### 1. Logical Switches

**Definition:** Layer 2 virtual networks (equivalent to VLANs in traditional networking)

#### A. node-local-switch (Per-Zone)

**Name Pattern:** `<hostname>` (e.g., `worker-01`, `ip-10-0-1-10`)

**Purpose:** Connect all pods on a given node

**Characteristics:**
- **1 per zone** (1 per node in default configuration)
- Pods get **LogicalSwitchPorts** on this switch
- Subnet: `/24` from cluster pod CIDR (e.g., `10.244.1.0/24` from `10.244.0.0/16`)
- Load balancers attached for Service DNAT

**Example (from validated cluster):**
```bash
ovn-nbctl lsp-list ovn-worker

# Output:
# a307610c-96be-4e96-9bf3-5f4d1de673a7 (k8s-ovn-worker)
# 337b0c95-483f-41df-90a5-29fc64bb58ff (kube-system_coredns-7d764666f9-95rp5)
# 587beb33-88b8-4cea-9017-29fe6103af7c (kube-system_coredns-7d764666f9-hx8xt)
# a7b23403-a00f-493f-add7-84da602435ef (local-path-storage_local-path-provisioner-67b8995b4b-fsgss)
# 1dd8725d-589e-4bc2-82ae-61eb2e43b223 (stor-ovn-worker)
```

**Verification:**
```bash
# List all node-local switches
ovn-nbctl ls-list

# Show switch details
ovn-nbctl list Logical_Switch <switch-name>

# List ports on switch
ovn-nbctl lsp-list <switch-name>
```

---

#### B. join-switch (Per-Zone)

**Name Pattern:** `join` or `join_<zone-name>`

**Purpose:** Connect the **ovn-cluster-router** to **gateway-router(s)**

**Characteristics:**
- **1 per zone** (can be distributed across multiple nodes if multi-node zone)
- Acts as an interconnect between cluster router and gateway router
- Subnet: `100.64.0.0/16` (default join subnet range)

**Ports:**
- **rtoj-<hostname>**: Router port from ovn-cluster-router to join-switch
- **jtor-<hostname>**: Router port from join-switch to gateway-router

**Example (from validated cluster):**
```bash
ovn-nbctl lsp-list join

# Output:
# 48a74b1c-05e4-47e0-9743-204e490698ea (jtor-GR_ovn-control-plane)
# 2ad28b84-13ce-4640-8bde-131a18811518 (jtor-ovn_cluster_router)
```

---

#### C. transit-switch (Cluster-Wide)

**Name:** `transit_switch`

**Purpose:** Enable cross-zone pod communication via GENEVE tunnels

**Characteristics:**
- **1 per cluster** (distributed, connects all zones)
- Contains **remote ports** (type: `remote`) for each zone
- GENEVE tunnel endpoints use join subnet IPs (`100.64.0.0/16`)
- Enables pod-to-pod traffic between nodes in different zones

**Ports:**
- **tstor-<hostname>**: Transit-switch-to-router port (one per zone)
- **Type: remote** ports for cross-zone GENEVE tunnels

**Example (from validated cluster):**
```bash
ovn-nbctl lsp-list transit_switch

# Output:
# 29d19c42-5d25-4640-b5e7-790befc239bc (tstor-ovn-control-plane)
# 3a071a5a-477f-4159-9c9e-346bc62053da (tstor-ovn-worker)
# 4c565f6e-1e11-4fc3-ad3f-508b2174435a (tstor-ovn-worker2)
```

**Traffic Flow (Pod on Zone 1 → Pod on Zone 2):**
```
Pod A (Zone 1) → node-local-switch (Zone 1)
  → ovn-cluster-router (distributed)
  → transit-switch (remote port: Zone 1 → GENEVE tunnel → Zone 2)
  → ovn-cluster-router (distributed)
  → node-local-switch (Zone 2) → Pod B (Zone 2)
```

---

#### D. external-switch (Per-Gateway)

**Name Pattern:** `ext_<hostname>` (e.g., `ext_worker-01`)

**Purpose:** Connect gateway-router to physical network (br-ex)

**Characteristics:**
- **1 per gateway router** (1 per node typically)
- Contains **localnet** port (connects OVN to OVS br-ex)
- Provides north-south connectivity (pod → internet)

**Ports:**
- **etor-<hostname>**: External-to-router port (gateway-router → external-switch)
- **br-ex_<hostname>**: Localnet port (type: `localnet`, connects to br-ex bridge)

**Example (from validated cluster):**
```bash
ovn-nbctl lsp-list ext_ovn-control-plane

# Output:
# 08051ccd-1bfd-4681-95ce-3181b03c5f80 (breth0_ovn-control-plane)
# 790ea7a1-90e2-42e8-8c06-b3494dfc8320 (etor-GR_ovn-control-plane)
```

---

### 2. Logical Routers

**Definition:** Layer 3 routing between logical switches and external networks

#### A. ovn-cluster-router (Distributed)

**Name:** `ovn_cluster_router`

**Purpose:** Route traffic between node-local switches and gateway routers (cluster-wide routing)

**Characteristics:**
- **Distributed router** (logically one, physically replicated across all zones)
- Connects **node-local-switch** (via `stor` ports) to **join-switch** (via `rtoj` ports)
- Handles pod-to-pod routing (same zone and cross-zone)
- Contains load balancers for Service ClusterIP DNAT

**Ports:**
- **rtos-<hostname>**: Router-to-switch port (ovn-cluster-router → node-local-switch)
- **rtoj-<hostname>**: Router-to-join port (ovn-cluster-router → join-switch)
- **rtots-<hostname>**: Router-to-transit-switch port (ovn-cluster-router → transit-switch)

**Routing Table (from validated cluster):**
```bash
ovn-nbctl lr-route-list ovn_cluster_router

# Output:
# IPv4 Routes
# Route Table <main>:
#                100.64.0.2                100.64.0.2 dst-ip
#                100.64.0.3                100.88.0.3 dst-ip
#                100.64.0.4                100.88.0.4 dst-ip
#             10.244.1.0/24                100.88.0.3 dst-ip
#             10.244.2.0/24                100.88.0.4 dst-ip
#             10.244.0.0/24                100.64.0.2 src-ip
#             10.244.0.0/16                100.64.0.2 src-ip
```

**Verification:**
```bash
# Show router details
ovn-nbctl lr-list

# Show router ports
ovn-nbctl lrp-list ovn_cluster_router

# Show routing table
ovn-nbctl lr-route-list ovn_cluster_router

# Show load balancers (Services)
ovn-nbctl lb-list
ovn-nbctl list Load_Balancer
```

---

#### B. GR-<hostname> (Gateway Router, Per-Node)

**Name Pattern:** `GR_<hostname>` (e.g., `GR_worker-01`)

**Purpose:** Route north-south traffic (pod → external, external → pod)

**Characteristics:**
- **1 per node** (each zone has its own gateway router)
- Connects **join-switch** to **external-switch**
- Handles NAT (SNAT for egress, DNAT for services)
- Contains static routes for external networks

**Ports:**
- **rtoj-GR_<hostname>**: Router-to-join port (gateway-router → join-switch)
- **rtoe-GR_<hostname>**: Router-to-external port (gateway-router → external-switch)

**NAT Rules (from validated cluster):**
```bash
ovn-nbctl lr-nat-list GR_ovn-control-plane

# Output:
# TYPE             GATEWAY_PORT          MATCH                 EXTERNAL_IP        EXTERNAL_PORT    LOGICAL_IP          EXTERNAL_MAC         LOGICAL_PORT
# snat                                                         10.89.0.110        32768-60999      10.244.0.0/16
# snat                                                         10.89.0.110        32768-60999      100.64.0.2
```

**Routing Table (validated cluster uses default routes):**

Note: Gateway routers in the validated cluster use default OVN routing (static routes not configured).

**Verification:**
```bash
# List gateway routers
ovn-nbctl lr-list | grep GR_

# Show NAT rules
ovn-nbctl lr-nat-list GR_<hostname>

# Show routing table
ovn-nbctl lr-route-list GR_<hostname>
```

---

### 3. Logical Switch Ports (LSP Types)

**Definition:** Attachment points on logical switches for pods, routers, and tunnels

#### A. Pod Port (type: default)

**Name Pattern:** `<node>_<namespace>_<pod-name>-<uid>`

**Purpose:** Connect pod veth interface to node-local-switch

**Characteristics:**
- MAC address: OVN-assigned (e.g., `02:00:00:00:00:05`)
- IP address: From pod CIDR (e.g., `10.244.1.5`)
- Attached to: node-local-switch

**Example:**
```bash
ovn-nbctl list Logical_Switch_Port worker-01_default_nginx-abc123

# Output:
_uuid               : 1a2b3c4d-5e6f-7890-a1b2-c3d4e5f67890
name                : "worker-01_default_nginx-abc123"
addresses           : ["02:00:00:00:00:05 10.244.1.5"]
type                : ""
enabled             : true
external_ids        : {pod="true", namespace="default"}
```

---

#### B. Router Port (type: router)

**Name Pattern:** `stor-<hostname>`, `jtor-<hostname>`, `etor-<hostname>`

**Purpose:** Connect logical switch to logical router

**Characteristics:**
- **stor** (switch-to-router): node-local-switch → ovn-cluster-router
- **jtor** (join-to-router): join-switch → gateway-router
- **etor** (external-to-router): external-switch → gateway-router
- Peer: Corresponding LogicalRouterPort

**Example:**
```bash
ovn-nbctl list Logical_Switch_Port stor-worker-01

# Output:
_uuid               : 2b3c4d5e-6f7a-8901-b2c3-d4e5f6a78901
name                : "stor-worker-01"
type                : "router"
addresses           : ["router"]
options             : {router-port="rtos-worker-01"}
```

---

#### C. Remote Port (type: remote)

**Name Pattern:** `tstor-<hostname>` (transit-switch-to-router)

**Purpose:** GENEVE tunnel endpoint for cross-zone communication

**Characteristics:**
- Located on: transit-switch
- Contains: tunnel encap IP (from join subnet `100.64.0.0/16`)
- Enables: Pod communication between different zones

**Example:**
```bash
ovn-nbctl list Logical_Switch_Port tstor-worker-01

# Output:
_uuid               : 3c4d5e6f-7a8b-9012-c3d4-e5f6a7b89012
name                : "tstor-worker-01"
type                : "remote"
addresses           : ["00:00:00:00:00:01 100.64.0.2"]
options             : {requested-chassis="worker-01"}
```

---

#### D. Localnet Port (type: localnet)

**Name Pattern:** `br-ex_<hostname>`

**Purpose:** Connect OVN logical network to OVS physical bridge (br-ex)

**Characteristics:**
- Located on: external-switch
- Connects to: OVS bridge `br-ex`
- Enables: Egress to physical network

**Example:**
```bash
ovn-nbctl list Logical_Switch_Port br-ex_worker-01

# Output:
_uuid               : 4d5e6f7a-8b9c-0123-d4e5-f6a7b89c0123
name                : "br-ex_worker-01"
type                : "localnet"
addresses           : ["unknown"]
options             : {network_name="physnet"}
tag                 : 0  # VLAN tag
```

---

### 4. Logical Router Ports (LRP Types)

**Definition:** Attachment points on logical routers for switches and external networks

#### A. rtos (Router-to-Switch)

**Name Pattern:** `rtos-<hostname>`

**Purpose:** Connect ovn-cluster-router to node-local-switch

**Peer:** `stor-<hostname>` (LogicalSwitchPort on node-local-switch)

**Example:**
```bash
ovn-nbctl list Logical_Router_Port rtos-worker-01

# Output:
_uuid               : 5e6f7a8b-9c0d-1234-e5f6-a7b89c0d1234
name                : "rtos-worker-01"
mac                 : "02:00:00:00:ff:01"
networks            : ["169.254.169.1/24"]  # Router IP for this subnet
peer                : "stor-worker-01"
```

---

#### B. rtoj (Router-to-Join)

**Name Pattern:** `rtoj-<hostname>` or `rtoj-GR_<hostname>`

**Purpose:** Connect router to join-switch

**Variants:**
- `rtoj-<hostname>`: ovn-cluster-router → join-switch
- `rtoj-GR_<hostname>`: gateway-router → join-switch

**Example:**
```bash
ovn-nbctl list Logical_Router_Port rtoj-GR_worker-01

# Output:
_uuid               : 6f7a8b9c-0d1e-2345-f6a7-b89c0d1e2345
name                : "rtoj-GR_worker-01"
mac                 : "02:00:00:00:ff:02"
networks            : ["100.64.0.1/16"]  # Join subnet IP
peer                : "jtor-GR_worker-01"
```

---

#### C. rtoe (Router-to-External)

**Name Pattern:** `rtoe-GR_<hostname>`

**Purpose:** Connect gateway-router to external-switch (physical network)

**Peer:** `etor-GR_<hostname>` (LogicalSwitchPort on external-switch)

**Example:**
```bash
ovn-nbctl list Logical_Router_Port rtoe-GR_worker-01

# Output:
_uuid               : 7a8b9c0d-1e2f-3456-a7b8-9c0d1e2f3456
name                : "rtoe-GR_worker-01"
mac                 : "02:00:00:00:ff:03"
networks            : ["192.168.1.10/24"]  # Node IP (gateway IP)
gateway_chassis     : []
peer                : "etor-GR_worker-01"
```

---

## NBDB Schema Mapping

### Overview

The OVN Northbound Database (NBDB) stores the logical network topology. Key tables:

| NBDB Table | Purpose | Example |
|------------|---------|---------|
| `Logical_Switch` | Layer 2 networks | node-local-switch, join-switch, transit-switch |
| `Logical_Router` | Layer 3 routers | ovn-cluster-router, GR_worker-01 |
| `Logical_Switch_Port` | Ports on switches | Pod ports, router ports, remote ports |
| `Logical_Router_Port` | Ports on routers | rtos, rtoj, rtoe |
| `Load_Balancer` | Service load balancing | ClusterIP, NodePort |
| `ACL` | NetworkPolicy rules | Ingress/egress policies |
| `Address_Set` | IP address groups | NetworkPolicy selectors |
| `Port_Group` | LSP groups | Policy enforcement |
| `NAT` | SNAT/DNAT rules | EgressIP, Service external IPs |
| `Logical_Router_Policy` | Routing policies | EgressIP reroute, APBR |

### Querying NBDB

```bash
# List all logical switches
ovn-nbctl ls-list

# List all logical routers
ovn-nbctl lr-list

# Show complete topology
ovn-nbctl show

# Query specific table
ovn-nbctl list Logical_Switch
ovn-nbctl list Logical_Router
ovn-nbctl list Logical_Switch_Port
ovn-nbctl list Load_Balancer

# Find resources by property
ovn-nbctl find Logical_Switch_Port type=router
ovn-nbctl find Logical_Router_Port networks~=169.254.169.1

# JSON output (for parsing)
ovn-nbctl --format=json list Logical_Switch
```

---

## Traffic Flow Examples

### Example 1: Pod-to-Pod (Same Node)

**Scenario:** Pod A (10.244.1.5) → Pod B (10.244.1.10) on worker-01

```
1. Pod A eth0 (10.244.1.5)
   └─> Packet: src=10.244.1.5, dst=10.244.1.10
   
2. veth pair to OVS br-int
   └─> OVN LogicalSwitchPort lookup: worker-01_default_podA
   
3. Logical Switch: worker-01 (node-local-switch)
   ├─> Destination 10.244.1.10 is on same switch
   ├─> Lookup LogicalSwitchPort: worker-01_default_podB
   └─> Forward directly to Pod B port
   
4. OVS br-int
   └─> veth pair to Pod B
   
5. Pod B eth0 (10.244.1.10)
   └─> Packet delivered
```

**Key Point:** No router involved - pure Layer 2 switching within node-local-switch.

**Latency:** < 50µs

---

### Example 2: Pod-to-Pod (Different Nodes)

**Scenario:** Pod A (10.244.1.5) on worker-01 → Pod B (10.244.2.10) on worker-02

```
1. Pod A eth0 (10.244.1.5)
   └─> Packet: src=10.244.1.5, dst=10.244.2.10
   
2. veth pair to OVS br-int (worker-01)
   └─> OVN LogicalSwitchPort lookup: worker-01_default_podA
   
3. Logical Switch: worker-01 (node-local-switch)
   ├─> Destination 10.244.2.10 NOT on local switch
   ├─> Send to router port: stor-worker-01
   └─> Forward to ovn-cluster-router
   
4. Logical Router: ovn_cluster_router
   ├─> Routing table lookup: 10.244.2.0/24 → 169.254.169.3 (worker-02)
   ├─> Next-hop requires cross-zone communication
   └─> Forward to transit-switch
   
5. Logical Switch: transit_switch
   ├─> Remote port: tstor-worker-01 (100.64.0.2)
   ├─> Remote port: tstor-worker-02 (100.64.0.3)
   └─> GENEVE encapsulation: 100.64.0.2 → 100.64.0.3
   
6. GENEVE Tunnel (worker-01 → worker-02)
   └─> Encapsulated packet: src=100.64.0.2, dst=100.64.0.3
                            [inner: src=10.244.1.5, dst=10.244.2.10]
   
7. OVS br-int (worker-02)
   └─> GENEVE decapsulation, restore original packet
   
8. Logical Router: ovn_cluster_router (worker-02 zone replica)
   ├─> Routing table: 10.244.2.0/24 is local
   └─> Forward to rtos-worker-02
   
9. Logical Switch: worker-02 (node-local-switch)
   ├─> Destination 10.244.2.10 is on this switch
   └─> Forward to worker-02_default_podB
   
10. veth pair to Pod B
    └─> Pod B eth0 (10.244.2.10)
```

**Key Points:**
- ovn-cluster-router determines cross-zone routing
- transit-switch provides GENEVE tunnel path
- Join subnet IPs (100.64.0.0/16) used for tunnel endpoints

**Latency:** 100-500µs (includes tunnel encap/decap)

---

### Example 3: Pod-to-Service (ClusterIP)

**Scenario:** Pod A (10.244.1.5) → Service ClusterIP (172.30.0.100:80) → Backend Pod B (10.244.2.10:8080)

```
1. Pod A eth0 (10.244.1.5)
   └─> Packet: src=10.244.1.5, dst=172.30.0.100:80
   
2. veth pair to OVS br-int (worker-01)
   └─> OVN LogicalSwitchPort lookup
   
3. Logical Switch: worker-01 (node-local-switch)
   ├─> Load_Balancer attached to switch
   ├─> VIP lookup: 172.30.0.100:80
   ├─> Backend selection: 10.244.2.10:8080 (round-robin or session affinity)
   ├─> DNAT: dst=172.30.0.100:80 → dst=10.244.2.10:8080
   └─> Forward to router (now destination is pod IP)
   
4. Continue as Pod-to-Pod flow (Example 2)
   └─> Traffic routed to worker-02 via transit-switch
   
5. Return Path (Pod B → Pod A)
   ├─> Pod B responds to src=10.244.1.5
   ├─> OVN reverse-DNAT: src=10.244.2.10:8080 → src=172.30.0.100:80
   └─> Pod A sees response from 172.30.0.100:80 (not backend IP)
```

**Key Points:**
- Load balancing (DNAT) happens at first logical switch
- Connection tracking maintains session state for reverse NAT
- Backend selection algorithms: round-robin, session affinity (ClientIP)

**Latency:** +10-20µs for load balancing (vs direct pod-to-pod)

---

### Example 4: Pod-to-External (via Gateway)

**Scenario:** Pod A (10.244.1.5) on worker-01 → Internet (8.8.8.8)

```
1. Pod A eth0 (10.244.1.5)
   └─> Packet: src=10.244.1.5, dst=8.8.8.8
   
2. veth pair to OVS br-int (worker-01)
   └─> OVN LogicalSwitchPort lookup
   
3. Logical Switch: worker-01 (node-local-switch)
   ├─> Destination 8.8.8.8 NOT in pod CIDR
   └─> Forward to router port: stor-worker-01
   
4. Logical Router: ovn_cluster_router
   ├─> Routing table: default route → 100.64.0.1 (join-switch)
   └─> Forward to rtoj-worker-01
   
5. Logical Switch: join (join-switch)
   ├─> Forward to jtor-GR_worker-01
   └─> Enter gateway router
   
6. Logical Router: GR_worker-01 (gateway router)
   ├─> Routing table: default route → 192.168.1.1 (physical gateway)
   ├─> NAT SNAT rule: src=10.244.1.5 → src=192.168.1.10 (node IP)
   └─> Forward to rtoe-GR_worker-01
   
7. Logical Switch: ext_worker-01 (external-switch)
   └─> Forward to br-ex_worker-01 (localnet port)
   
8. OVS br-ex (physical bridge)
   ├─> Packet: src=192.168.1.10, dst=8.8.8.8
   ├─> iptables POSTROUTING: MASQUERADE (additional SNAT if needed)
   └─> Forward to eth0 (or breth0 in shared gateway mode)
   
9. Physical Network
   └─> Routed via 192.168.1.1 (default gateway) → Internet
```

**Key Points:**
- Default route sends traffic to gateway-router (GR)
- SNAT converts pod IP to node IP (for return path routing)
- iptables adds additional NAT if needed (shared gateway mode)

**Latency:** 200-500µs (includes logical routing + gateway processing)

---

## Interconnect Mode vs Central Mode

### Architecture Comparison

| Aspect | Interconnect Mode (Default) | Central Mode (DEPRECATED) |
|--------|----------------------------|--------------------------|
| **Databases** | Local per zone (standalone NBDB/SBDB) | Centralized (RAFT cluster) |
| **Zones** | Each node = 1 zone (default) | All nodes = 1 zone |
| **transit-switch** | ✅ Yes (cross-zone tunnels) | ❌ No (single zone) |
| **ovn-cluster-router** | Distributed across zones | Distributed within single zone |
| **Failure Domain** | Per-zone (isolated) | Entire cluster (RAFT failure = outage) |
| **IPAM** | Distributed (per-zone controller) | Centralized (ovnkube-master) |
| **Scale** | Linear (N zones) | Limited (SBDB connections) |
| **Performance** | Local processing | Centralized bottleneck |

**Migration Path:** Central Mode is **DEPRECATED** - all new deployments use Interconnect Mode.

---

## Advanced Topics

### Multi-Node-Per-Zone Configuration

**Default:** 1 node = 1 zone (each node has standalone NBDB/SBDB)

**Advanced:** Multiple nodes share a zone (zone databases become RAFT cluster)

**Use Cases:**
- Rack-based zoning (all nodes in rack-01 = zone-01)
- Datacenter-based zoning (all nodes in DC-west = zone-west)
- Reduce transit-switch overhead (intra-zone traffic bypasses tunnels)

**Trade-offs:**
- Fewer zones → fewer tunnel endpoints
- Shared database → RAFT coordination overhead
- Failure domain increases (zone failure affects multiple nodes)

**Not recommended** unless you have specific rack/DC requirements.

---

### User-Defined Networks (UDN)

**Architecture:** Each UDN creates its own logical topology (separate from default network)

**Components per UDN:**
- **UDN switches:** `<namespace>_<udn-name>_<node>` (per-node pod switches)
- **UDN routers:** `<namespace>_<udn-name>_router` (dedicated UDN router)
- **Transit switch:** `<namespace>_<udn-name>_transit` (cross-node)
- **Join switch:** `<namespace>_<udn-name>_join` (gateway interconnect)

**Example (UDN "blue" in namespace "tenant-a"):**
```
tenant-a_blue_worker-01 (node-local-switch)
  → tenant-a_blue_router (UDN router)
  → tenant-a_blue_transit (cross-node tunnels)
  → tenant-a_blue_join (gateway interconnect)
  → GR_worker-01 (gateway router, shared with default network)
```

**Isolation:** UDNs are completely isolated - no cross-UDN traffic without explicit routing.

**See:** [User-Defined Networks Documentation](../features/user-defined-networks/) for details.

---

## Troubleshooting Commands

### Query Logical Topology

```bash
# Show complete logical topology
ovn-nbctl show

# List all switches
ovn-nbctl ls-list

# List all routers
ovn-nbctl lr-list

# Show switch details
ovn-nbctl lsp-list <switch-name>

# Show router details
ovn-nbctl lrp-list <router-name>

# Show routing table
ovn-nbctl lr-route-list <router-name>

# Show NAT rules
ovn-nbctl lr-nat-list <router-name>

# Show load balancers
ovn-nbctl lb-list
ovn-nbctl list Load_Balancer

# Show ACLs (NetworkPolicies)
ovn-nbctl acl-list <switch-name>
ovn-nbctl list ACL

# Show address sets (NetworkPolicy selectors)
ovn-nbctl list Address_Set
```

---

### Trace Packet Path

**OVN Trace Tool:** Simulate packet flow through logical topology

```bash
# Trace pod-to-pod packet
ovn-trace --detailed \
  worker-01 \
  'inport == "worker-01_default_podA" && eth.src == 02:00:00:00:00:05 && ip4.src == 10.244.1.5 && ip4.dst == 10.244.2.10'

# Trace pod-to-service packet
ovn-trace --detailed \
  worker-01 \
  'inport == "worker-01_default_podA" && eth.src == 02:00:00:00:00:05 && ip4.src == 10.244.1.5 && ip4.dst == 172.30.0.100 && tcp.dst == 80'

# Trace pod-to-external packet
ovn-trace --detailed \
  worker-01 \
  'inport == "worker-01_default_podA" && eth.src == 02:00:00:00:00:05 && ip4.src == 10.244.1.5 && ip4.dst == 8.8.8.8'

# Output shows:
#   - Logical switches traversed
#   - Logical routers and routing decisions
#   - Load balancing (if service)
#   - NAT rules applied
#   - Final egress port
```

---

### Verify Connectivity

```bash
# Check pod has LogicalSwitchPort
ovn-nbctl find Logical_Switch_Port \
  external_ids:pod=true \
  external_ids:namespace=<namespace> \
  external_ids:name=<pod-name>

# Check switch has router port
ovn-nbctl lsp-list <switch-name> | grep router

# Check router has routes
ovn-nbctl lr-route-list ovn_cluster_router

# Check load balancer for service
ovn-nbctl lb-list | grep <service-name>
ovn-nbctl list Load_Balancer <lb-uuid>

# Check NAT rules for EgressIP
ovn-nbctl lr-nat-list GR_<hostname> | grep <egressip>
```

---

## Summary

**Key Concepts:**
- OVN provides **logical network abstraction** (switches, routers, ports)
- **Interconnect Mode** (default): Each node = 1 zone with local databases
- **transit-switch** enables cross-zone pod communication via GENEVE
- **ovn-cluster-router** handles cluster-wide routing (distributed)
- **gateway-router** (per-node) handles north-south traffic (egress/ingress)

**NBDB Schema:**
- `Logical_Switch` → Layer 2 networks
- `Logical_Router` → Layer 3 routing
- `Logical_Switch_Port` → Attachment points (pods, routers, tunnels)
- `Logical_Router_Port` → Router connections
- `Load_Balancer` → Service load balancing
- `ACL` / `Port_Group` → NetworkPolicy enforcement

**Traffic Flows:**
- **Same node:** node-local-switch only (L2 switching)
- **Different zones:** node-local-switch → ovn-cluster-router → transit-switch (GENEVE) → ovn-cluster-router → node-local-switch
- **Service:** Load_Balancer DNAT at first switch, then pod-to-pod routing
- **External:** ovn-cluster-router → join-switch → gateway-router (SNAT) → external-switch (localnet) → physical network

---

## References

- [OVN-Kubernetes Architecture](./index.md)
- [Gateway Modes](./gateway-modes.md)
- [Data Plane Implementation](./data-plane-implementation.md)
- [Node Infrastructure](./c4/components/node.md)
- [OVN Documentation](https://www.ovn.org/)
- [OVN Interconnect](https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html)

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-25 | Documentation Team | Initial OVN logical topology documentation (Interconnect Mode) |

<!-- code-validated: d1130b92a 2026-12-01 -->
