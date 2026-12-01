# Layer3 UDN Traffic Flow

> **Last Updated**: 2026-05-05
> **Topology**: Layer3 UDN (Per-Node Switches + Cluster Router)
> **Controller**: [Layer3 UDN Network Controller](../../controllers/ovn-controller/udn-layer3-network-controller.md)

---

## Overview

Layer3 UDN provides a **routed network topology** with per-node logical switches connected via a cluster router. This provides better scalability and isolation compared to Layer2, at the cost of slightly higher complexity.

**Key Characteristics**:
- **Per-node logical switches** (one switch per node)
- **Cluster router** for inter-node routing
- **Per-node subnets** (e.g., node1: 172.16.0.0/24, node2: 172.16.1.0/24)
- **Join Switch** for primary UDNs (network segmentation feature)
- **IPAM**: Per-node subnet allocation

---

## Network Topology

```
┌──────────────────────────────────────────────────────────────────────┐
│                      Layer3 UDN: tenant-a-network                    │
│                      Cluster Subnet: 172.16.0.0/16                   │
└──────────────────────────────────────────────────────────────────────┘
                                     │
                     ┌───────────────┴────────────────┐
                     │   Cluster Router               │
                     │   tenant-a-network_cluster_router │
                     │   Routes:                      │
                     │   - 172.16.0.0/24 → node1      │
                     │   - 172.16.1.0/24 → node2      │
                     └────┬──────────────────┬─────────┘
                          │                  │
           ┌──────────────▼─────┐    ┌──────▼─────────────┐
           │ Node Switch (node1)│    │ Node Switch (node2)│
           │ 172.16.0.0/24      │    │ 172.16.1.0/24      │
           └──┬──────────┬──────┘    └──┬────────────────┘
              │          │               │
       ┌──────▼───┐ ┌────▼─────┐  ┌─────▼────────┐
       │ Pod LSP  │ │ Pod LSP  │  │ Pod LSP      │
       │ pod-a    │ │ pod-b    │  │ pod-c        │
       │.16.0.5/24│ │.16.0.6/24│  │ .16.1.5/24   │
       └──────────┘ └──────────┘  └──────────────┘

External Connectivity (Primary UDN):
    Join Switch → Gateway Routers (per-node) → External Network
```

**Key Differences from Layer2**:
- ❌ **No cluster-wide switch** - Each node has its own switch
- ✅ **Cluster router** - Routes between node switches
- ✅ **Per-node subnets** - node1: /24, node2: /24, etc.
- ✅ **Join Switch** - For primary UDNs only (network segmentation)

---

## Traffic Flow 1: Same-Node Pod-to-Pod

### Scenario

Two pods on same node (node1), both attached to Layer3 UDN:
- Pod A: `172.16.0.5/24` on node1
- Pod B: `172.16.0.6/24` on node1

**Command**: `kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.0.6`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>172.16.0.5/24
    participant VethA as veth (host)
    participant OVS as OVS br-int
    participant LSP_A as LSP: pod-a
    participant LS_node1 as Node Switch<br/>172.16.0.0/24<br/>(node1)
    participant LSP_B as LSP: pod-b
    participant VethB as veth (host)
    participant PodB as Pod B<br/>172.16.0.6/24

    PodA->>VethA: ICMP Echo Request<br/>src: 172.16.0.5<br/>dst: 172.16.0.6
    VethA->>OVS: Packet enters OVS
    OVS->>LSP_A: Match iface-id
    LSP_A->>LS_node1: Forward to node switch
    Note over LS_node1: Same subnet (172.16.0.0/24)<br/>No routing needed
    LS_node1->>LS_node1: MAC lookup (0a:58:ac:10:00:06)
    LS_node1->>LSP_B: Forward to LSP pod-b
    LSP_B->>OVS: Output port
    OVS->>VethB: Deliver to veth
    VethB->>PodB: ICMP Echo Request received
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | Subnet | Action |
|------|-----------|-------|-------|--------|--------|
| 1 | Pod A | 172.16.0.5 | 172.16.0.6 | Same (/24) | Send via net1 |
| 2 | Node Switch (node1) | 172.16.0.5 | 172.16.0.6 | Same (/24) | **L2 switching** |
| 3 | Pod B | 172.16.0.5 | 172.16.0.6 | Same (/24) | Receive |

**Key Observations**:
- ✅ **Same subnet** - Both pods in 172.16.0.0/24
- ✅ **L2 switching only** - No routing needed (same switch)
- ✅ **No cluster router involved** - Local delivery

---

## Traffic Flow 2: Cross-Node Pod-to-Pod (Routing)

### Scenario

Two pods on different nodes, both attached to Layer3 UDN:
- Pod A: `172.16.0.5/24` on node1 (subnet: 172.16.0.0/24)
- Pod C: `172.16.1.5/24` on node2 (subnet: 172.16.1.0/24)

**Command**: `kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.1.5`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>node1<br/>172.16.0.5/24
    participant LS1 as Node Switch<br/>node1<br/>172.16.0.0/24
    participant LRP1 as Router Port<br/>rtos-node1<br/>172.16.0.1
    participant CR as Cluster Router<br/>tenant-a_cluster_router
    participant RT as Routing Table<br/>172.16.1.0/24 → node2
    participant LRP2 as Router Port<br/>rtos-node2<br/>172.16.1.1
    participant LS2 as Node Switch<br/>node2<br/>172.16.1.0/24
    participant PodC as Pod C<br/>node2<br/>172.16.1.5/24

    PodA->>LS1: ICMP Request<br/>src: 172.16.0.5<br/>dst: 172.16.1.5
    LS1->>LS1: Destination not local
    LS1->>LRP1: Route to cluster router
    LRP1->>CR: Forward packet
    CR->>RT: Lookup destination: 172.16.1.5
    Note over RT: Match: 172.16.1.0/24 → node2<br/>Next-hop: rtos-node2
    RT->>LRP2: Route to node2
    LRP2->>LS2: Forward to node2 switch
    Note over LS2,PodC: Geneve tunnel:<br/>node1-ip → node2-ip
    LS2->>PodC: Deliver packet
    
    PodC->>LS2: ICMP Reply<br/>src: 172.16.1.5<br/>dst: 172.16.0.5
    LS2->>LRP2: Route to cluster router
    LRP2->>CR: Forward packet
    CR->>RT: Lookup destination: 172.16.0.5
    Note over RT: Match: 172.16.0.0/24 → node1<br/>Next-hop: rtos-node1
    RT->>LRP1: Route to node1
    LRP1->>LS1: Forward to node1 switch
    Note over LS1,PodA: Geneve tunnel:<br/>node2-ip → node1-ip
    LS1->>PodA: Deliver packet
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | Tunnel | Comment |
|------|-----------|-------|-------|--------|---------|
| 1 | Pod A (node1) | 172.16.0.5 | 172.16.1.5 | - | Send via net1 |
| 2 | Node Switch (node1) | 172.16.0.5 | 172.16.1.5 | - | Different subnet |
| 3 | Router Port (rtos-node1) | 172.16.0.5 | 172.16.1.5 | - | Gateway: 172.16.0.1 |
| 4 | **Cluster Router** | 172.16.0.5 | 172.16.1.5 | - | **Routing decision** |
| 5 | Routing Table | 172.16.0.5 | 172.16.1.5 | - | Match: 172.16.1.0/24 → node2 |
| 6 | Router Port (rtos-node2) | 172.16.0.5 | 172.16.1.5 | - | Next-hop: 172.16.1.1 |
| 7 | **Geneve Tunnel** | 172.16.0.5 | 172.16.1.5 | **node1-ip → node2-ip** | **Encapsulation** |
| 8 | Node Switch (node2) | 172.16.0.5 | 172.16.1.5 | - | Decapsulated |
| 9 | Pod C (node2) | 172.16.0.5 | 172.16.1.5 | - | Receive |

**Key Observations**:
- ✅ **Different subnets** - Routing required
- ✅ **Cluster router routes** - Based on per-node subnet routes
- ✅ **Geneve tunnel** - Between nodes (like Layer2)
- ✅ **Routing Table**:
  ```
  172.16.0.0/24 via 172.16.0.1 (rtos-node1)
  172.16.1.0/24 via 172.16.1.1 (rtos-node2)
  172.16.2.0/24 via 172.16.2.1 (rtos-node3)
  ```

---

## Traffic Flow 3: Pod-to-External via Join Switch (Primary UDN)

### Scenario

Pod A (on primary UDN) accesses external destination:
- Pod A: `172.16.0.5/24` on node1
- External: `203.0.113.50`
- **Primary UDN** with Join Switch enabled

**Command**: `kubectl exec -n tenant-a pod-a -- curl --interface net1 http://203.0.113.50`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>172.16.0.5/24
    participant LS1 as Node Switch<br/>node1
    participant CR as Cluster Router
    participant JS as Join Switch<br/>(Primary UDN only)
    participant GR1 as Gateway Router<br/>GR_node1
    participant NAT as NAT Rules
    participant Ext as External<br/>203.0.113.50

    PodA->>LS1: HTTP GET<br/>src: 172.16.0.5<br/>dst: 203.0.113.50
    LS1->>CR: Route to cluster router
    CR->>CR: Lookup: no match in UDN routes
    Note over CR: Default route → Join Switch
    CR->>JS: Forward to Join Switch
    Note over JS: Join Switch connects<br/>cluster router to GRs
    JS->>GR1: Forward to Gateway Router (node1)
    GR1->>NAT: Check NAT rules
    Note over NAT: SNAT: 172.16.0.0/16 → node1-ip
    NAT->>Ext: src: node1-ip<br/>dst: 203.0.113.50
    
    Ext->>NAT: HTTP Response<br/>src: 203.0.113.50<br/>dst: node1-ip
    NAT->>GR1: Un-SNAT<br/>src: 203.0.113.50<br/>dst: 172.16.0.5
    GR1->>JS: Route back
    JS->>CR: Forward to cluster router
    CR->>LS1: Route to node1 switch
    LS1->>PodA: Deliver packet
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | Comment |
|------|-----------|-------|-------|---------|
| 1 | Pod A | 172.16.0.5 | 203.0.113.50 | Send HTTP GET |
| 2 | Cluster Router | 172.16.0.5 | 203.0.113.50 | Default route |
| 3 | **Join Switch** | 172.16.0.5 | 203.0.113.50 | **Primary UDN only** |
| 4 | Gateway Router | 172.16.0.5 | 203.0.113.50 | Pre-SNAT |
| 5 | NAT | **192.168.1.10** | 203.0.113.50 | **SNAT** |
| 6 | External | 192.168.1.10 | 203.0.113.50 | Receive |
| 7 | NAT | 203.0.113.50 | **172.16.0.5** | **Un-SNAT** |
| 8 | Pod A | 203.0.113.50 | 172.16.0.5 | Receive response |

**Key Observations**:
- ✅ **Join Switch** - Only for primary UDNs (network segmentation feature)
- ✅ **Connects cluster router to GRs** - Topology component
- ❌ **Secondary UDNs** - No join switch (direct GR connection)

---

## Traffic Flow 4: Secondary UDN (No Join Switch)

### Scenario

Secondary UDN (not primary):
- Pod A on secondary UDN accessing external

**Topology Difference**:

```
Primary UDN:
  Node Switch → Cluster Router → Join Switch → Gateway Router → External

Secondary UDN:
  Node Switch → Cluster Router → Gateway Router → External
                                  ↑ (No Join Switch)
```

**Key Difference**: Secondary UDNs skip Join Switch, go directly to Gateway Router

---

## IPAM and Address Allocation

### Per-Node Subnet Allocation

**Layer3 UDN uses per-node subnets**:

```
Cluster Subnet: 172.16.0.0/16

Per-Node Allocation:
  node1: 172.16.0.0/24  (254 usable addresses)
  node2: 172.16.1.0/24  (254 usable addresses)
  node3: 172.16.2.0/24  (254 usable addresses)
  ...
  node256: 172.16.255.0/24

Pod allocations (per node):
  node1:
    - pod-a: 172.16.0.5
    - pod-b: 172.16.0.6
  node2:
    - pod-c: 172.16.1.5
    - pod-d: 172.16.1.6
```

**Key Characteristics**:
- ✅ **Per-node IP pools** - Each node has dedicated subnet
- ✅ **Scalability** - Supports up to 256 nodes (with /24 subnets)
- ✅ **Isolation** - Node failures don't affect other nodes' IPAM
- ⚠️  **Subnet exhaustion** - Each node limited to 254 pods (with /24)

---

## Cluster Router Routing Table

### Static Routes

**Cluster router maintains routes to all node switches**:

```bash
# Show cluster router routes
ovn-nbctl lr-route-list tenant-a-network_cluster_router

IPv4 Routes
Route Table <main>:
              172.16.0.0/24             172.16.0.1 dst-ip (rtos-node1)
              172.16.1.0/24             172.16.1.1 dst-ip (rtos-node2)
              172.16.2.0/24             172.16.2.1 dst-ip (rtos-node3)
         0.0.0.0/0                 100.64.0.4 dst-ip rtoj-ovn_cluster_router (Join Switch)
```

**Route Components**:
- **Destination**: Per-node subnet (e.g., 172.16.0.0/24)
- **Next-hop**: Router port on cluster router (e.g., 172.16.0.1)
- **Output port**: Router port name (e.g., rtos-node1)
- **Default route**: Via Join Switch (primary UDNs only)

---

## Verification Commands

### Check Cluster Router

```bash
# Show cluster router
ovn-nbctl list logical_router | grep -A20 tenant-a-network_cluster_router

name                : "tenant-a-network_cluster_router"
ports               : [<lrp-uuid1>, <lrp-uuid2>, <lrp-uuid-join>]
static_routes       : [<route-uuid1>, <route-uuid2>]
external_ids        : {
    "k8s.ovn.org/topology"="Layer3"
}
```

### Check Node Switch

```bash
# Show node1 switch
ovn-nbctl list logical_switch | grep -A15 tenant-a-network_node1

name                : "tenant-a-network_node1"
ports               : [<lsp-uuid1>, <lsp-uuid2>]
other_config        : {subnet="172.16.0.0/24"}
external_ids        : {
    "k8s.ovn.org/node"="node1"
}
```

### Check Routing Table

```bash
# Show cluster router routes
ovn-nbctl lr-route-list tenant-a-network_cluster_router

# Verify per-node subnet routes
ovn-nbctl lr-route-list tenant-a-network_cluster_router | grep "172.16"
```

### Test Cross-Node Connectivity

```bash
# Pod on node1 pings pod on node2
kubectl exec -n tenant-a pod-a -- ping -I net1 -c 3 172.16.1.5

# Trace packet through cluster router
ovn-trace --detailed 'inport=="tenant-a_pod-a_net1" && eth.src==0a:58:ac:10:00:05 && ip4.src==172.16.0.5 && ip4.dst==172.16.1.5 && ip.ttl==64'
```

---

## Common Issues

### Issue 1: Cross-Node Communication Fails (Routing)

**Symptoms**:
- Same-node pods can communicate
- Cross-node pods cannot communicate
- No route to host error

**Debug**:

```bash
# Check cluster router routes
ovn-nbctl lr-route-list tenant-a-network_cluster_router

# Verify router ports exist
ovn-nbctl lrp-list tenant-a-network_cluster_router

# Check node switch connection to router
ovn-nbctl lsp-list tenant-a-network_node1 | grep rtos
```

**Cause**: Missing routes in cluster router for per-node subnets

**Fix**: Verify node reconciliation completed, check controller logs

### Issue 2: Join Switch Issues (Primary UDN)

**Symptoms**:
- Pod-to-pod works
- Pod-to-external fails
- Primary UDN only

**Debug**:

```bash
# Check if Join Switch exists
ovn-nbctl ls-list | grep join_tenant-a-network

# Check Join Switch ports
ovn-nbctl lsp-list join_tenant-a-network

# Verify default route via Join Switch
ovn-nbctl lr-route-list tenant-a-network_cluster_router | grep "0.0.0.0/0"
```

**Cause**: Join Switch not created (network segmentation disabled)

**Fix**: Verify `util.IsNetworkSegmentationSupportEnabled()` returns true

### Issue 3: Subnet Exhaustion on Node

**Symptoms**:
- New pods fail to get IP addresses
- Only affects specific node
- IPAM allocation errors

**Debug**:

```bash
# Check pod count on node
kubectl get pods --all-namespaces -o wide | grep <node-name> | grep tenant-a | wc -l

# Check subnet size
ovn-nbctl get logical_switch tenant-a-network_<node> other_config:subnet

# Example: /24 = 254 usable IPs
```

**Cause**: Node subnet too small for pod count

**Fix**: Use larger per-node subnets (e.g., /22 for 1,022 IPs per node)

---

## Performance Considerations

**Layer3 Topology Performance**:
- ✅ **Scalability**: Better than Layer2 (per-node switches)
- ✅ **Isolation**: Node failures isolated
- ⚠️  **Cross-node latency**: Slightly higher (routing overhead)
- ✅ **Broadcast domain**: Limited to per-node (no cluster-wide ARP flooding)

**Optimization Tips**:
1. **Right-size subnets** - Balance between node count and pods-per-node
2. **Use nodeAffinity** - Co-locate communicating pods when possible
3. **Monitor routing table** - Large clusters may have many routes

---

## Layer2 vs Layer3 Comparison

| Aspect | Layer2 UDN | Layer3 UDN |
|--------|-----------|------------|
| **Switches** | 1 cluster-wide | Per-node |
| **Routing** | None (L2 only) | Cluster router |
| **Subnets** | Single /16 | Per-node /24 |
| **IPAM** | Cluster-wide pool | Per-node pools |
| **Scalability** | ~10K pods | ~250K pods |
| **Broadcast** | Cluster-wide | Per-node only |
| **Join Switch** | No | Primary UDNs only |
| **Use Case** | Simple, flat network | Large-scale, multi-node |

---

## See Also

- [Layer3 UDN Network Controller](../../controllers/ovn-controller/udn-layer3-network-controller.md)
- [Layer2 UDN Traffic Flow](./udn-layer2-traffic.md) - Comparison with Layer2
- [Localnet UDN Traffic Flow](./udn-localnet-traffic.md) - Physical network integration
- [UDN Traffic Flow](./udn-traffic.md) - General UDN overview

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-05 | Documentation Team | Layer3 UDN traffic flow documentation |

<!-- code-validated: d1130b92a 2026-12-01 -->
