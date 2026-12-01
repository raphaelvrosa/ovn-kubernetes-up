# Layer2 UDN Traffic Flow

> **Last Updated**: 2026-05-05
> **Topology**: Layer2 UDN (Cluster-wide Switch)
> **Controller**: [Layer2 UDN Network Controller](../../controllers/ovn-controller/udn-layer2-network-controller.md)

---

## Overview

Layer2 UDN provides a **flat Layer2 network** with a single cluster-wide logical switch, similar to a traditional VLAN. All pods across all nodes in the UDN share the same broadcast domain and can communicate directly at Layer2.

**Key Characteristics**:
- **Single logical switch** across entire cluster
- **Flat network topology** (no routing between nodes)
- **Same broadcast domain** for all pods
- **Gateway routers** for external connectivity
- **IPAM**: Cluster-wide IP allocation from single subnet pool

---

## Network Topology

```
┌────────────────────────────────────────────────────────────────────┐
│                     Layer2 UDN: tenant-a-network                   │
│                     Subnet: 172.16.0.0/16                          │
└────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┴──────────────┐
                    │ Logical Switch (cluster-wide) │
                    │ tenant-a-network_switch       │
                    │ Subnet: 172.16.0.0/16        │
                    └───────┬──────────┬───────────┘
                            │          │
                  ┌─────────┴──┐  ┌────┴──────────┐
                  │            │  │               │
           ┌──────▼─────┐ ┌───▼──────┐ ┌─────────▼────┐
           │ Pod LSP    │ │ Pod LSP  │ │ Pod LSP      │
           │ pod-a      │ │ pod-b    │ │ pod-c        │
           │ 172.16.0.5 │ │172.16.0.6│ │ 172.16.0.7   │
           │ Node: node1│ │Node:node1│ │ Node: node2  │
           └────────────┘ └──────────┘ └──────────────┘

External Connectivity:
    Logical Switch → Gateway Router (per-node) → External Network
```

**Key Points**:
- All pods connect to **same logical switch** regardless of node
- Direct L2 forwarding between pods (no routing)
- Gateway routers provide NAT for external access

---

## Traffic Flow 1: Same-Node Pod-to-Pod

### Scenario

Two pods on same node (node1), both attached to Layer2 UDN:
- Pod A: `172.16.0.5/16` on node1
- Pod B: `172.16.0.6/16` on node1

**Command**: `kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.0.6`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>172.16.0.5
    participant VethA as veth (host)
    participant OVS as OVS br-int
    participant LSP_A as LSP: pod-a
    participant LS as Logical Switch<br/>tenant-a-network_switch
    participant LSP_B as LSP: pod-b
    participant VethB as veth (host)
    participant PodB as Pod B<br/>172.16.0.6

    PodA->>VethA: ICMP Echo Request<br/>src: 172.16.0.5<br/>dst: 172.16.0.6
    VethA->>OVS: Packet enters OVS
    OVS->>LSP_A: Match iface-id
    LSP_A->>LS: Forward to switch
    Note over LS: MAC learning: 0a:58:ac:10:00:05 → LSP pod-a
    LS->>LS: Lookup dst MAC (0a:58:ac:10:00:06)
    Note over LS: Same switch, local delivery
    LS->>LSP_B: Forward to LSP pod-b
    LSP_B->>OVS: Output port
    OVS->>VethB: Deliver to veth
    VethB->>PodB: ICMP Echo Request received
    
    PodB->>VethB: ICMP Echo Reply<br/>src: 172.16.0.6<br/>dst: 172.16.0.5
    VethB->>OVS: Packet enters OVS
    OVS->>LSP_B: Match iface-id
    LSP_B->>LS: Forward to switch
    LS->>LSP_A: Forward to LSP pod-a
    LSP_A->>OVS: Output port
    OVS->>VethA: Deliver to veth
    VethA->>PodA: ICMP Echo Reply received
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | srcMAC | dstMAC | Action |
|------|-----------|-------|-------|--------|--------|--------|
| 1 | Pod A netns | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Send via net1 |
| 2 | veth (host) | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Enter OVS |
| 3 | OVS br-int | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Match iface-id |
| 4 | LSP pod-a | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Forward to switch |
| 5 | Logical Switch | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | **L2 learning** |
| 6 | LSP pod-b | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Output to pod-b |
| 7 | OVS br-int | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Deliver |
| 8 | Pod B netns | 172.16.0.5 | 172.16.0.6 | 0a:58:ac:10:00:05 | 0a:58:ac:10:00:06 | Receive |

**Key Observations**:
- ✅ **Single switch forwarding** - No routing involved
- ✅ **MAC learning** - Switch learns MAC addresses
- ✅ **Same node** - No tunnel encapsulation needed

---

## Traffic Flow 2: Cross-Node Pod-to-Pod

### Scenario

Two pods on different nodes, both attached to Layer2 UDN:
- Pod A: `172.16.0.5/16` on node1
- Pod C: `172.16.0.7/16` on node2

**Command**: `kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.0.7`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>node1<br/>172.16.0.5
    participant OVS1 as OVS node1
    participant LSP_A as LSP: pod-a
    participant LS as Logical Switch<br/>tenant-a-network_switch
    participant LSP_C as LSP: pod-c
    participant Tunnel as Geneve Tunnel<br/>node1 → node2
    participant OVS2 as OVS node2
    participant PodC as Pod C<br/>node2<br/>172.16.0.7

    PodA->>OVS1: ICMP Request<br/>src: 172.16.0.5<br/>dst: 172.16.0.7
    OVS1->>LSP_A: Match iface-id
    LSP_A->>LS: Forward to switch
    Note over LS: MAC lookup: dst on node2
    LS->>LSP_C: Forward to LSP pod-c (node2)
    LSP_C->>LS: Remote port (node2)
    Note over LS,Tunnel: Encapsulate in Geneve tunnel
    LS->>Tunnel: Tunnel to node2<br/>Outer: node1-ip → node2-ip<br/>Inner: 172.16.0.5 → 172.16.0.7
    Tunnel->>OVS2: Decapsulate Geneve
    OVS2->>LSP_C: Match iface-id
    LSP_C->>PodC: Deliver packet
    
    PodC->>OVS2: ICMP Reply<br/>src: 172.16.0.7<br/>dst: 172.16.0.5
    OVS2->>LSP_C: Match iface-id
    LSP_C->>LS: Forward to switch
    LS->>LSP_A: Forward to LSP pod-a (node1)
    Note over LS,Tunnel: Encapsulate in Geneve tunnel
    LS->>Tunnel: Tunnel to node1<br/>Outer: node2-ip → node1-ip<br/>Inner: 172.16.0.7 → 172.16.0.5
    Tunnel->>OVS1: Decapsulate Geneve
    OVS1->>LSP_A: Match iface-id
    LSP_A->>PodA: Deliver packet
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | Tunnel | Comment |
|------|-----------|-------|-------|--------|---------|
| 1 | Pod A (node1) | 172.16.0.5 | 172.16.0.7 | - | Send via net1 |
| 2 | OVS node1 | 172.16.0.5 | 172.16.0.7 | - | Enter OVS |
| 3 | LSP pod-a | 172.16.0.5 | 172.16.0.7 | - | Forward to switch |
| 4 | Logical Switch | 172.16.0.5 | 172.16.0.7 | - | **Cross-node lookup** |
| 5 | Geneve Tunnel | 172.16.0.5 | 172.16.0.7 | **node1-ip → node2-ip** | **Tunnel encapsulation** |
| 6 | OVS node2 | 172.16.0.5 | 172.16.0.7 | - | Decapsulate |
| 7 | LSP pod-c | 172.16.0.5 | 172.16.0.7 | - | Forward to pod |
| 8 | Pod C (node2) | 172.16.0.5 | 172.16.0.7 | - | Receive |

**Key Observations**:
- ✅ **Geneve tunnel** - Used for cross-node communication
- ✅ **Outer header** - Node IPs (physical network)
- ✅ **Inner header** - Pod IPs (overlay network)
- ✅ **Single logical switch** - Same switch spans both nodes

---

## Traffic Flow 3: Pod-to-Service (Load Balancing)

### Scenario

Pod A accesses a Service with ClusterIP backed by 2 endpoints:
- Service: `tenant-a-service` with ClusterIP `172.16.1.100:80`
- Endpoint 1: Pod B `172.16.0.6:8080` on node1
- Endpoint 2: Pod C `172.16.0.7:8080` on node2

**Command**: `kubectl exec -n tenant-a pod-a -- curl http://172.16.1.100`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>172.16.0.5
    participant LS as Logical Switch<br/>tenant-a-network_switch
    participant LB as Load Balancer<br/>tenant-a-service
    participant PodB as Pod B<br/>172.16.0.6
    participant PodC as Pod C<br/>172.16.0.7

    PodA->>LS: HTTP GET<br/>src: 172.16.0.5:ephemeral<br/>dst: 172.16.1.100:80
    LS->>LB: Match VIP: 172.16.1.100:80
    Note over LB: Load Balancer Group<br/>Attached to switch
    LB->>LB: Select backend:<br/>172.16.0.6:8080 (50%) or<br/>172.16.0.7:8080 (50%)
    
    alt Backend: Pod B (same node)
        LB->>PodB: DNAT to 172.16.0.6:8080<br/>src: 172.16.0.5:ephemeral<br/>dst: 172.16.0.6:8080
        PodB->>LB: HTTP Response<br/>src: 172.16.0.6:8080<br/>dst: 172.16.0.5:ephemeral
        LB->>PodA: Un-DNAT<br/>src: 172.16.1.100:80<br/>dst: 172.16.0.5:ephemeral
    else Backend: Pod C (different node)
        LB->>PodC: DNAT to 172.16.0.7:8080<br/>(via Geneve tunnel)
        PodC->>LB: HTTP Response<br/>(via Geneve tunnel)
        LB->>PodA: Un-DNAT
    end
```

### Packet Flow Table (Backend on Same Node)

| Step | Component | srcIP:Port | dstIP:Port | Action |
|------|-----------|------------|------------|--------|
| 1 | Pod A | 172.16.0.5:12345 | 172.16.1.100:80 | Send HTTP GET |
| 2 | Logical Switch | 172.16.0.5:12345 | 172.16.1.100:80 | Forward |
| 3 | Load Balancer | 172.16.0.5:12345 | 172.16.1.100:80 | **Match VIP** |
| 4 | Load Balancer | 172.16.0.5:12345 | **172.16.0.6:8080** | **DNAT (select backend)** |
| 5 | LSP pod-b | 172.16.0.5:12345 | 172.16.0.6:8080 | Deliver to pod-b |
| 6 | Pod B | 172.16.0.5:12345 | 172.16.0.6:8080 | Process request |
| 7 | Pod B | 172.16.0.6:8080 | 172.16.0.5:12345 | Send response |
| 8 | Load Balancer | **172.16.1.100:80** | 172.16.0.5:12345 | **Un-DNAT (restore VIP)** |
| 9 | Pod A | 172.16.1.100:80 | 172.16.0.5:12345 | Receive response |

**Key Observations**:
- ✅ **Load Balancer attached to switch** - Via Load Balancer Group
- ✅ **DNAT/Un-DNAT** - VIP translated to backend IP
- ✅ **Cross-node support** - Backend selection works across nodes
- ✅ **Connection tracking** - OVN tracks connections for stateful LB

---

## Traffic Flow 4: Pod-to-External (SNAT via Gateway Router)

### Scenario

Pod A accesses external destination:
- Pod A: `172.16.0.5/16` on node1
- External: `203.0.113.50` (internet host)

**Command**: `kubectl exec -n tenant-a pod-a -- curl --interface net1 http://203.0.113.50`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>172.16.0.5
    participant LS as Logical Switch<br/>tenant-a-network_switch
    participant GR as Gateway Router<br/>tenant-a-network_GR_node1
    participant NAT as NAT Rules
    participant ExtSwitch as External Switch
    participant External as External Host<br/>203.0.113.50

    PodA->>LS: HTTP GET<br/>src: 172.16.0.5<br/>dst: 203.0.113.50
    LS->>GR: Route to gateway router<br/>(default route via GR)
    GR->>NAT: Check NAT rules
    Note over NAT: SNAT rule:<br/>172.16.0.0/16 → node1-ip
    NAT->>GR: Apply SNAT<br/>src: node1-ip<br/>dst: 203.0.113.50
    GR->>ExtSwitch: Forward to external switch
    ExtSwitch->>External: src: node1-ip<br/>dst: 203.0.113.50
    
    External->>ExtSwitch: HTTP Response<br/>src: 203.0.113.50<br/>dst: node1-ip
    ExtSwitch->>GR: Forward to GR
    GR->>NAT: Check connection tracking
    NAT->>GR: Un-SNAT<br/>src: 203.0.113.50<br/>dst: 172.16.0.5
    GR->>LS: Route to switch
    LS->>PodA: Deliver<br/>src: 203.0.113.50<br/>dst: 172.16.0.5
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | Comment |
|------|-----------|-------|-------|---------|
| 1 | Pod A | 172.16.0.5 | 203.0.113.50 | Send HTTP GET |
| 2 | Logical Switch | 172.16.0.5 | 203.0.113.50 | Forward to GR |
| 3 | Gateway Router | 172.16.0.5 | 203.0.113.50 | Pre-SNAT |
| 4 | NAT (SNAT) | **192.168.1.10** (node1-ip) | 203.0.113.50 | **SNAT applied** |
| 5 | External Switch | 192.168.1.10 | 203.0.113.50 | Exit node |
| 6 | External | 192.168.1.10 | 203.0.113.50 | Receive |
| 7 | External | 203.0.113.50 | 192.168.1.10 | Send response |
| 8 | NAT (Un-SNAT) | 203.0.113.50 | **172.16.0.5** | **Un-SNAT (restore pod IP)** |
| 9 | Pod A | 203.0.113.50 | 172.16.0.5 | Receive response |

**Key Observations**:
- ✅ **Gateway Router per node** - Each node has its own GR for the UDN
- ✅ **SNAT to node IP** - Pod IP hidden behind node IP
- ✅ **Connection tracking** - OVN tracks connections for reply traffic
- ✅ **No EgressIP** - Unless configured, uses node IP

---

## MultiNetworkPolicy Enforcement

### Scenario

MultiNetworkPolicy blocks traffic from pod-a to pod-b:

```yaml
apiVersion: k8s.cni.cncf.io/v1beta1
kind: MultiNetworkPolicy
metadata:
  name: deny-from-pod-a
  namespace: tenant-a
spec:
  podSelector:
    matchLabels:
      app: pod-b
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: allowed-app  # pod-a does NOT have this label
```

### Traffic Flow with NetworkPolicy

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>172.16.0.5<br/>app: pod-a
    participant LS as Logical Switch
    participant ACL as ACL Engine
    participant PG as Port Group<br/>pod-b ports
    participant PodB as Pod B<br/>172.16.0.6<br/>app: pod-b

    PodA->>LS: ICMP Request<br/>src: 172.16.0.5<br/>dst: 172.16.0.6
    LS->>ACL: Check ACLs
    Note over ACL: Priority 1000<br/>Port Group: pod-b<br/>Action: drop<br/>Match: from != allowed-app
    ACL->>ACL: Evaluate match
    Note over ACL: pod-a NOT in allowed set
    ACL->>PodA: DROP (no response)
    
    Note over PodA: Timeout waiting for reply
```

**NBDB ACL**:

```bash
ovn-nbctl acl-list tenant-a-network_switch

  to-lport  1000 (inport == @pg_deny_from_pod_a && ip4.src != $as_allowed_app) drop
```

**Key Points**:
- ✅ **ACLs on logical switch** - Applied to switch ports
- ✅ **Port Groups** - Group of LSPs matching pod selector
- ✅ **Address Sets** - IP addresses of pods matching selector
- ✅ **Priority-based** - Higher priority = evaluated first

---

## IPAM and Address Allocation

### Cluster-Wide IPAM

**Layer2 UDN uses cluster-wide IPAM**:

```
Subnet: 172.16.0.0/16 (65,536 addresses)

Allocation:
  Reserved: 172.16.0.1 (gateway)
  Available: 172.16.0.2 - 172.16.255.254

Pod allocations (any node):
  - pod-a (node1): 172.16.0.5
  - pod-b (node1): 172.16.0.6
  - pod-c (node2): 172.16.0.7
  - pod-d (node3): 172.16.0.8
```

**Key Characteristics**:
- ✅ **Single IP pool** - All nodes allocate from same range
- ✅ **No per-node subnets** - Unlike Layer3 UDN
- ✅ **IPAM controller** - Tracks allocations cluster-wide
- ✅ **IP reuse** - IPs released when pods deleted

---

## Verification Commands

### Check Logical Switch

```bash
# Show Layer2 UDN switch
ovn-nbctl list logical_switch | grep -A20 tenant-a-network_switch

_uuid               : <uuid>
name                : "tenant-a-network_switch"
ports               : [<lsp-uuid1>, <lsp-uuid2>, <lsp-uuid3>]
other_config        : {subnet="172.16.0.0/16"}
external_ids        : {
    "k8s.ovn.org/topology"="Layer2"
}
```

### Check Pod LSP

```bash
# Show LSP for pod-a
ovn-nbctl list logical_switch_port | grep -A15 "tenant-a_pod-a"

name                : "tenant-a_pod-a_net1"
addresses           : ["0a:58:ac:10:00:05 172.16.0.5"]
external_ids        : {
    "k8s.ovn.org/pod"="tenant-a/pod-a",
    "k8s.ovn.org/network"="tenant-a-network"
}
```

### Test Connectivity

```bash
# Same-node connectivity
kubectl exec -n tenant-a pod-a -- ping -I net1 -c 3 172.16.0.6

# Cross-node connectivity
kubectl exec -n tenant-a pod-a -- ping -I net1 -c 3 172.16.0.7

# Check MAC learning
ovn-sbctl dump-flows | grep "table=8" | grep "dl_dst=0a:58:ac:10:00:06"
```

---

## Common Issues

### Issue 1: Cross-Node Communication Fails

**Symptoms**:
- Same-node pods can communicate
- Cross-node pods cannot communicate
- `tcpdump` shows no Geneve traffic

**Debug**:

```bash
# Check tunnel ports
ovs-vsctl list interface ovn-<remote-node-uuid>-0

# Check Geneve port
ovs-vsctl list interface ovn-encap

# Verify remote chassis
ovn-sbctl list chassis
```

**Cause**: Geneve tunnel not established between nodes

**Fix**: Verify network connectivity between nodes, check OVN chassis

### Issue 2: Load Balancer Not Working

**Symptoms**:
- Direct pod IP works
- Service ClusterIP times out

**Debug**:

```bash
# Check Load Balancer
ovn-nbctl list load_balancer | grep tenant-a-network

# Check Load Balancer Group
ovn-nbctl list load_balancer_group | grep tenant-a-network

# Check LB attached to switch
ovn-nbctl get logical_switch tenant-a-network_switch load_balancer_group
```

**Cause**: Load Balancer not attached to switch via LB Group

**Fix**: Verify LB Group exists and is attached to switch

---

## Performance Considerations

**Layer2 Topology Performance**:
- ✅ **Same-node**: Minimal overhead (veth + OVS)
- ⚠️  **Cross-node**: Geneve encapsulation overhead (~50 bytes)
- ✅ **Scalability**: Single switch scales to ~10,000 ports
- ⚠️  **Broadcast domain**: All pods share broadcast domain (ARP flooding)

**Optimization Tips**:
1. **Limit broadcast traffic** - Avoid unnecessary ARP requests
2. **Use nodeAffinity** - Co-locate pods that communicate frequently
3. **Monitor MTU** - Account for Geneve overhead (MTU - 50)

---

## See Also

- [Layer2 UDN Network Controller](../../controllers/ovn-controller/udn-layer2-network-controller.md)
- [Layer3 UDN Traffic Flow](./udn-layer3-traffic.md) - Comparison with Layer3 topology
- [Localnet UDN Traffic Flow](./udn-localnet-traffic.md) - Physical network integration
- [UDN Traffic Flow](./udn-traffic.md) - General UDN overview

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-05 | Documentation Team | Layer2 UDN traffic flow documentation |

<!-- code-validated: d1130b92a 2026-12-01 -->
