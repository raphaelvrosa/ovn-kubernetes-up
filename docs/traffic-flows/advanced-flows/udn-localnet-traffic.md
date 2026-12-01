# Localnet UDN Traffic Flow

> **Last Updated**: 2026-05-05
> **Topology**: Localnet UDN (Direct Physical Network Connectivity)
> **Controller**: [Localnet UDN Network Controller](../../controllers/ovn-controller/udn-localnet-network-controller.md)

---

## Overview

Localnet UDN provides **direct connectivity to the physical underlay network** without NAT or overlay encapsulation. Pods can communicate directly with physical network hosts using their assigned IP addresses from the underlay subnet.

**Key Characteristics**:
- **Direct physical network access** (no overlay)
- **No NAT** - Pod IPs visible on physical network
- **VLAN tagging support** - For network segmentation
- **Provider network integration** - Legacy workloads, NFV
- **Simplest topology** - Minimal OVN configuration

---

## Network Topology

```
┌────────────────────────────────────────────────────────────────┐
│              Physical Underlay Network (VLAN 100)              │
│              192.168.1.0/24                                    │
│              (Router, DHCP server, Legacy hosts)               │
└──────────────────┬──────────────────┬──────────────────────────┘
                   │                  │
           ┌───────▼───────┐  ┌───────▼───────┐
           │ Physical NIC  │  │ Physical NIC  │
           │ Node1: ens3   │  │ Node2: ens3   │
           │ br-ex bridge  │  │ br-ex bridge  │
           └───────┬───────┘  └───────┬───────┘
                   │                  │
           ┌───────▼──────────────────▼───────────────┐
           │  Logical Switch: tenant-a-network_localnet_switch │
           │  OVN Localnet Port: tenant-a-network_localnet_port │
           │  Type: localnet                                    │
           │  network_name: physnet1                            │
           │  tag: 100 (VLAN)                                  │
           └────┬───────────────┬──────────────────────┘
                │               │
         ┌──────▼─────┐  ┌──────▼─────┐
         │ Pod LSP    │  │ Pod LSP    │
         │ pod-a      │  │ pod-b      │
         │192.168.1.10│  │192.168.1.11│
         │ Node1      │  │ Node2      │
         └────────────┘  └────────────┘
```

**Key Points**:
- ✅ **Localnet port** - Bridge between OVN and physical network
- ✅ **No Geneve tunnels** - Direct L2 access to underlay
- ✅ **Pod IPs routable** - Physical network can reach pods directly
- ⚠️  **VLAN tagging** - Optional, for network segmentation

---

## Traffic Flow 1: Pod-to-Pod (Same VLAN)

### Scenario

Two pods on different nodes, both on localnet UDN:
- Pod A: `192.168.1.10/24` on node1
- Pod B: `192.168.1.11/24` on node2
- Physical Network: VLAN 100

**Command**: `kubectl exec -n tenant-a pod-a -- ping -I net1 192.168.1.11`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>192.168.1.10<br/>node1
    participant OVS1 as OVS br-int<br/>node1
    participant LSP_A as LSP: pod-a
    participant LS as Localnet Switch<br/>tenant-a_localnet_switch
    participant LocalnetPort as Localnet Port<br/>type: localnet<br/>VLAN 100
    participant BrEx1 as br-ex (node1)
    participant PhysNet as Physical Network<br/>VLAN 100
    participant BrEx2 as br-ex (node2)
    participant OVS2 as OVS br-int<br/>node2
    participant LSP_B as LSP: pod-b
    participant PodB as Pod B<br/>192.168.1.11<br/>node2

    PodA->>OVS1: ICMP Request<br/>src: 192.168.1.10<br/>dst: 192.168.1.11
    OVS1->>LSP_A: Match iface-id
    LSP_A->>LS: Forward to switch
    LS->>LocalnetPort: Destination not local
    Note over LocalnetPort: Localnet port<br/>Bridges to physical
    LocalnetPort->>BrEx1: Forward to br-ex
    Note over BrEx1: Add VLAN tag: 100
    BrEx1->>PhysNet: VLAN tagged frame<br/>(802.1Q tag: 100)
    
    Note over PhysNet: Physical L2 switch<br/>forwards based on dst MAC
    
    PhysNet->>BrEx2: VLAN tagged frame
    Note over BrEx2: Remove VLAN tag
    BrEx2->>LocalnetPort: Forward to OVN
    LocalnetPort->>LS: Packet enters switch
    LS->>LSP_B: Forward to pod-b LSP
    LSP_B->>OVS2: Output port
    OVS2->>PodB: Deliver packet
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | VLAN | Encap | Comment |
|------|-----------|-------|-------|------|-------|---------|
| 1 | Pod A (node1) | 192.168.1.10 | 192.168.1.11 | - | - | Send via net1 |
| 2 | OVS br-int | 192.168.1.10 | 192.168.1.11 | - | - | Enter OVS |
| 3 | Localnet Switch | 192.168.1.10 | 192.168.1.11 | - | - | Forward |
| 4 | **Localnet Port** | 192.168.1.10 | 192.168.1.11 | - | - | **Bridge to physical** |
| 5 | br-ex (node1) | 192.168.1.10 | 192.168.1.11 | **100** | - | **Add VLAN tag** |
| 6 | **Physical Network** | 192.168.1.10 | 192.168.1.11 | **100** | - | **L2 switching** |
| 7 | br-ex (node2) | 192.168.1.10 | 192.168.1.11 | - | - | **Remove VLAN tag** |
| 8 | Localnet Port | 192.168.1.10 | 192.168.1.11 | - | - | Enter OVN |
| 9 | Pod B (node2) | 192.168.1.10 | 192.168.1.11 | - | - | Receive |

**Key Observations**:
- ✅ **No Geneve tunnel** - Traffic flows via physical network
- ✅ **VLAN tagging** - Added by br-ex, removed by remote br-ex
- ✅ **Physical L2** - Standard Ethernet switching on underlay
- ❌ **No encryption** - Traffic not encrypted (use VLAN isolation)

---

## Traffic Flow 2: Pod-to-Physical-Host

### Scenario

Pod communicates with physical host on same VLAN:
- Pod A: `192.168.1.10/24` (OVN pod)
- Physical Host: `192.168.1.50/24` (non-Kubernetes server)

**Command**: `kubectl exec -n tenant-a pod-a -- curl http://192.168.1.50`

### Sequence Diagram

```mermaid
sequenceDiagram
    participant PodA as Pod A<br/>192.168.1.10<br/>(K8s pod)
    participant LS as Localnet Switch
    participant LocalnetPort as Localnet Port
    participant PhysNet as Physical Network<br/>VLAN 100
    participant PhysHost as Physical Host<br/>192.168.1.50<br/>(Legacy server)

    PodA->>LS: HTTP GET<br/>src: 192.168.1.10<br/>dst: 192.168.1.50
    LS->>LocalnetPort: Unknown MAC (learning)
    Note over LocalnetPort: First packet: flood<br/>Next packets: learned
    LocalnetPort->>PhysNet: Forward to physical<br/>(VLAN 100 tagged)
    PhysNet->>PhysHost: L2 delivery
    
    PhysHost->>PhysNet: HTTP Response<br/>src: 192.168.1.50<br/>dst: 192.168.1.10
    Note over PhysNet: Physical network knows<br/>192.168.1.10 MAC from ARP
    PhysNet->>LocalnetPort: Forward to localnet port
    LocalnetPort->>LS: Enter OVN switch
    LS->>PodA: Deliver to pod
```

### Packet Flow Table

| Step | Component | srcIP | dstIP | Comment |
|------|-----------|-------|-------|---------|
| 1 | Pod A | 192.168.1.10 | 192.168.1.50 | HTTP GET |
| 2 | Localnet Port | 192.168.1.10 | 192.168.1.50 | Bridge to physical |
| 3 | Physical Network | 192.168.1.10 | 192.168.1.50 | Standard routing/switching |
| 4 | Physical Host | 192.168.1.10 | 192.168.1.50 | Receive (pod IP visible) |
| 5 | Physical Host | 192.168.1.50 | 192.168.1.10 | Send response |
| 6 | Physical Network | 192.168.1.50 | 192.168.1.10 | Route to pod |
| 7 | Pod A | 192.168.1.50 | 192.168.1.10 | Receive response |

**Key Observations**:
- ✅ **Pod IP visible** - Physical host sees real pod IP (no NAT)
- ✅ **Bidirectional** - Physical host can initiate connections to pods
- ✅ **ARP/ND** - Standard Layer2 address resolution
- ⚠️  **Security** - Pod exposed to physical network (use NetworkPolicy)

---

## Traffic Flow 3: External-to-Pod (Ingress)

### Scenario

External client (on physical network) connects to pod:
- External Client: `192.168.1.200/24` (outside cluster)
- Pod A: `192.168.1.10/24` (localnet UDN)

**Connection**: `curl http://192.168.1.10:8080` (from external client)

### Sequence Diagram

```mermaid
sequenceDiagram
    participant External as External Client<br/>192.168.1.200
    participant PhysNet as Physical Network<br/>VLAN 100
    participant LocalnetPort as Localnet Port
    participant LS as Localnet Switch
    participant ACL as ACL Engine<br/>(MultiNetworkPolicy)
    participant PodA as Pod A<br/>192.168.1.10:8080

    External->>PhysNet: HTTP GET<br/>src: 192.168.1.200<br/>dst: 192.168.1.10:8080
    PhysNet->>LocalnetPort: Forward to OVN
    LocalnetPort->>LS: Enter localnet switch
    LS->>ACL: Check NetworkPolicies
    
    alt NetworkPolicy allows
        ACL->>PodA: Forward<br/>src: 192.168.1.200<br/>dst: 192.168.1.10:8080
        PodA->>PodA: Process request
        PodA->>LS: HTTP Response<br/>src: 192.168.1.10:8080<br/>dst: 192.168.1.200
        LS->>LocalnetPort: Forward
        LocalnetPort->>PhysNet: Exit to physical
        PhysNet->>External: Deliver response
    else NetworkPolicy denies
        ACL->>ACL: DROP
        Note over External: Connection timeout
    end
```

**Key Observations**:
- ✅ **Direct ingress** - External clients can reach pods directly
- ✅ **NetworkPolicy enforcement** - OVN ACLs still apply
- ⚠️  **Security risk** - Pods exposed to entire physical network
- ⚠️  **Firewall needed** - Use physical firewall + MultiNetworkPolicy

---

## VLAN Configuration

### NetworkAttachmentDefinition with VLAN

```yaml
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: provider-net
  namespace: tenant-a
spec:
  config: |
    {
      "cniVersion": "0.4.0",
      "name": "provider-net",
      "type": "ovn-k8s-cni-overlay",
      "topology": "localnet",
      "vlanID": 100,
      "netAttachDefName": "tenant-a/provider-net",
      "subnets": "192.168.1.0/24",
      "excludeSubnets": "192.168.1.1-192.168.1.50",
      "physicalNetworkName": "physnet1"
    }
```

### OVN Localnet Port Configuration

```bash
# Show localnet port
ovn-nbctl list logical_switch_port | grep -A15 provider-net_localnet_port

_uuid               : <uuid>
name                : "provider-net_localnet_port"
addresses           : ["unknown"]  # Learning port
type                : "localnet"
options             : {network_name="physnet1"}
tag_request         : 100  # VLAN tag
```

### Bridge Mapping on Node

```bash
# OVS bridge mapping (maps physnet1 to br-ex)
ovs-vsctl get Open_vSwitch . external-ids:ovn-bridge-mappings
# Output: physnet1:br-ex

# br-ex connected to physical NIC
ovs-vsctl list-ports br-ex
# Output: ens3 (physical interface)
```

---

## IPAM Considerations

### External IPAM Recommended

**Localnet UDNs typically use external IPAM**:

```yaml
# Use Whereabouts for IPAM (avoids conflicts)
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: provider-net
spec:
  config: |
    {
      "cniVersion": "0.4.0",
      "name": "provider-net",
      "type": "ovn-k8s-cni-overlay",
      "topology": "localnet",
      "ipam": {
        "type": "whereabouts",
        "range": "192.168.1.100-192.168.1.199",
        "exclude": ["192.168.1.150/32"]
      }
    }
```

**Why external IPAM?**
- ✅ **Avoid conflicts** - Physical network may have DHCP server
- ✅ **Reserved IPs** - Gateway, DNS, legacy hosts use IPs
- ✅ **Coordination** - IPAM tracks both K8s and non-K8s allocations

### OVN IPAM (Alternative)

```yaml
# OVN-K8s IPAM (simpler, but requires coordination)
spec:
  config: |
    {
      "topology": "localnet",
      "subnets": "192.168.1.0/24",
      "excludeSubnets": "192.168.1.1-192.168.1.50,192.168.1.200-192.168.1.255"
    }
```

**Exclude ranges**:
- Gateway: `192.168.1.1`
- DHCP range: `192.168.1.51-192.168.1.99`
- Physical hosts: `192.168.1.200-192.168.1.254`
- K8s pods: `192.168.1.100-192.168.1.199` (OVN allocates from here)

---

## MultiNetworkPolicy on Localnet

### Policy Example

```yaml
apiVersion: k8s.cni.cncf.io/v1beta1
kind: MultiNetworkPolicy
metadata:
  name: allow-from-physical-admin
  namespace: tenant-a
spec:
  podSelector:
    matchLabels:
      app: backend
  policyTypes:
  - Ingress
  ingress:
  - from:
    - ipBlock:
        cidr: 192.168.1.0/24
        except:
        - 192.168.1.200/29  # Block untrusted range
    ports:
    - protocol: TCP
      port: 8080
```

**OVN ACL Created**:

```bash
ovn-nbctl acl-list provider-net_localnet_switch

  to-lport  1000 (inport == @pg_backend && ip4.src == 192.168.1.0/24 && ip4.src != 192.168.1.200/29 && tcp.dst == 8080) allow-related
  to-lport  1    (inport == @pg_backend) drop
```

**Key Points**:
- ✅ **ACLs enforced** - Even for physical network traffic
- ✅ **ipBlock support** - Filter by source IP ranges
- ✅ **Protects pods** - From untrusted physical network hosts

---

## Verification Commands

### Check Localnet Port

```bash
# Show localnet port
ovn-nbctl find logical_switch_port type=localnet

_uuid               : <uuid>
name                : "provider-net_localnet_port"
type                : "localnet"
options             : {network_name="physnet1"}
tag_request         : 100
addresses           : ["unknown"]
```

### Check Bridge Mapping

```bash
# Verify bridge mapping
ovs-vsctl get Open_vSwitch . external-ids:ovn-bridge-mappings
# Expected: physnet1:br-ex

# Check br-ex ports
ovs-vsctl list-ports br-ex
# Should include physical NIC (e.g., ens3)
```

### Test Connectivity

```bash
# Pod to physical host
kubectl exec -n tenant-a pod-a -- ping -I net1 -c 3 192.168.1.50

# Pod to pod (different nodes)
kubectl exec -n tenant-a pod-a -- ping -I net1 -c 3 192.168.1.11

# From physical host to pod (external)
ping 192.168.1.10  # From physical host
```

### Verify VLAN Tagging

```bash
# Capture traffic on physical NIC (node)
tcpdump -i ens3 -e -n vlan 100

# Should see VLAN-tagged frames with pod IPs
```

---

## Common Issues

### Issue 1: Pod Cannot Reach Physical Network

**Symptoms**:
- Pod cannot ping physical hosts
- Pod can reach other pods on same UDN

**Debug**:

```bash
# Check localnet port exists
ovn-nbctl find logical_switch_port type=localnet

# Check bridge mapping
ovs-vsctl get Open_vSwitch . external-ids:ovn-bridge-mappings

# Verify physnet1 → br-ex mapping exists
ovs-vsctl list-ports br-ex | grep -E "ens|eth"
```

**Cause**: Missing or incorrect bridge mapping

**Fix**:
```bash
# Set bridge mapping (as root on each node)
ovs-vsctl set Open_vSwitch . external-ids:ovn-bridge-mappings=physnet1:br-ex

# Add physical NIC to br-ex
ovs-vsctl add-port br-ex ens3
```

### Issue 2: VLAN Tag Not Applied

**Symptoms**:
- Traffic reaches wrong VLAN
- Physical network sees untagged frames

**Debug**:

```bash
# Check VLAN tag on localnet port
ovn-nbctl get logical_switch_port provider-net_localnet_port tag_request

# Capture traffic
tcpdump -i ens3 -e -n | grep vlan
```

**Cause**: `vlanID` not set in NAD or set to 0

**Fix**: Update NAD with correct `vlanID`

### Issue 3: IP Address Conflicts

**Symptoms**:
- Pod gets IP already in use
- Intermittent connectivity

**Debug**:

```bash
# Check pod IP
kubectl get pod -n tenant-a pod-a -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# Scan physical network for IP
nmap -sn 192.168.1.0/24  # From physical host

# Check excludeSubnets
kubectl get nad -n tenant-a provider-net -o yaml | grep excludeSubnets
```

**Cause**: OVN IPAM conflicts with DHCP server or static IPs

**Fix**: Use external IPAM (Whereabouts) or proper excludeSubnets

---

## Performance Considerations

**Localnet Topology Performance**:
- ✅ **Lowest overhead** - No overlay encapsulation
- ✅ **Line-rate** - Physical NIC speed (1Gbps, 10Gbps, etc.)
- ⚠️  **Physical network dependency** - Limited by underlay capacity
- ✅ **No CPU overhead** - OVN does minimal processing

**Optimization Tips**:
1. **Use SR-IOV** - Bypass kernel for highest performance
2. **VLAN offload** - Enable on physical NIC
3. **Jumbo frames** - MTU 9000 on physical network

---

## Security Considerations

**Localnet Security Risks**:
- ⚠️  **Pod exposure** - Pods visible to entire physical network
- ⚠️  **No encryption** - Traffic not encrypted (use VLAN isolation)
- ⚠️  **External ingress** - Physical hosts can attack pods
- ⚠️  **IP spoofing** - Physical network may allow spoofing

**Mitigation**:
1. **Use MultiNetworkPolicy** - Block untrusted sources
2. **VLAN isolation** - Separate VLANs for different tenants
3. **Physical firewall** - Filter at network edge
4. **Port security** - Enable on OVN LSPs
5. **TLS encryption** - Encrypt application traffic

---

## Use Cases

### 1. Provider Networks

**Cloud provider networks where pods need physical IPs**:
```
Physical network: 203.0.113.0/24 (public IPs)
Pods: 203.0.113.100-203.0.113.199
External clients: Access pods directly via public IP
```

### 2. Legacy Application Migration

**Application requires L2 adjacency to physical servers**:
```
Legacy DB: 192.168.1.50 (physical server)
App pod: 192.168.1.100 (localnet UDN)
Requirement: Same L2 segment for licensing/discovery
```

### 3. NFV Workloads

**Network function virtualization requiring provider network access**:
```
VNF pod: Connects to physical network equipment
Example: Router, firewall, load balancer
Requires: Direct L2 access to physical ports
```

---

## Layer2 vs Layer3 vs Localnet Comparison

| Aspect | Layer2 | Layer3 | Localnet |
|--------|--------|--------|----------|
| **Overlay** | Yes (Geneve) | Yes (Geneve) | **No** |
| **NAT** | Yes | Yes | **No** |
| **Pod IP Visibility** | Overlay only | Overlay only | **Physical network** |
| **Performance** | Good | Good | **Best** |
| **VLAN Support** | No | No | **Yes** |
| **Use Case** | Isolated overlay | Scalable routing | Provider networks |
| **Security** | High (isolated) | High (isolated) | **Low (exposed)** |

---

## See Also

- [Localnet UDN Network Controller](../../controllers/ovn-controller/udn-localnet-network-controller.md)
- [Layer2 UDN Traffic Flow](./udn-layer2-traffic.md) - Overlay comparison
- [Layer3 UDN Traffic Flow](./udn-layer3-traffic.md) - Routed overlay
- [UDN Traffic Flow](./udn-traffic.md) - General UDN overview

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-05 | Documentation Team | Localnet UDN traffic flow documentation |

<!-- code-validated: d1130b92a 2026-12-01 -->
