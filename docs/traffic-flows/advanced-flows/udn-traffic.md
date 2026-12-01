# User Defined Network Traffic Flow

> **Last Updated**: 2026-05-05
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document UDN traffic flow and network isolation
> **See Also**: [Layer2 UDN](./udn-layer2-traffic.md) | [Layer3 UDN](./udn-layer3-traffic.md) | [Localnet UDN](./udn-localnet-traffic.md)

---

## Overview

User Defined Networks (UDN) allow creating secondary networks for tenant isolation, custom routing, and multi-tenancy. Each UDN has its own subnet, routing table, and network policies, providing complete network isolation from the default cluster network and other UDNs.

**Key Concepts**:
- **Secondary Network**: Additional network beyond default cluster network
- **Network Isolation**: UDNs isolated from each other (no cross-UDN traffic by default)
- **Per-UDN Subnets**: Each UDN has dedicated subnet (e.g., 172.16.0.0/16)
- **Per-UDN Topology**: Dedicated OVN logical switches and routers per UDN
- **Namespace-Scoped**: UDN applies to entire namespace

---

## UserDefinedNetwork Custom Resource

**Example UserDefinedNetwork CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  # Topology mode
  topology: Layer3

  # Primary network (pods get primary + UDN interfaces)
  layer3:
    role: Primary
    subnets:
    - 172.16.0.0/16  # UDN subnet

    # MTU for UDN
    mtu: 1400

    # IP family
    ipv4Mode: true
    ipv6Mode: false
```

**Spec Fields**:
- **topology**: Layer3 or Layer2
- **role**: Primary (pods get both default + UDN) or Secondary (UDN only)
- **subnets**: IP subnets for UDN
- **mtu**: MTU for UDN interfaces
- **ipv4Mode/ipv6Mode**: IP family support

**Topology Modes**:
- **Layer3**: Routed network (most common, supports network policies) - [Traffic Flow Details](./udn-layer3-traffic.md)
- **Layer2**: Switched network (flat L2 domain, no routing) - [Traffic Flow Details](./udn-layer2-traffic.md)
- **Localnet**: Direct physical network connectivity (provider networks) - [Traffic Flow Details](./udn-localnet-traffic.md)

---

## UDN Network Topology

**With UDN, each namespace gets additional network**:

```
┌─────────────────────────────────────────────────────────────────┐
│ Namespace: tenant-a                                             │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ Pod          │                                               │
│  │ tenant-a-pod │                                               │
│  │              │                                               │
│  │ Interfaces:  │                                               │
│  │ - eth0:      │                                               │
│  │   10.128.0.10│ ◄──── Default cluster network                 │
│  │               │       (cluster subnet: 10.128.0.0/14)        │
│  │ - net1:      │                                               │
│  │   172.16.0.5 │ ◄──── UDN (tenant-a-network)                  │
│  └──────┬───────┘       (UDN subnet: 172.16.0.0/16)             │
│         │                                                       │
│         │ eth0 → Default Network                                │
│         │        ├─ Node Switch (node1)                         │
│         │        ├─ Cluster Router (ovn_cluster_router)         │
│         │        └─ Gateway Router (GR_node1)                   │
│         │                                                       │
│         │ net1 → UDN Network                                    │
│         │        ├─ UDN Switch (tenant-a-network_node1)         │
│         │        ├─ UDN Router (tenant-a-network_ovn_cluster_router) │
│         │        └─ UDN Gateway Router (tenant-a-network_GR_node1)   │
│         │                                                       │
└─────────┴───────────────────────────────────────────────────────┘

ISOLATION:
- Default network (10.128.0.0/14) ≠ UDN (172.16.0.0/16)
- tenant-a UDN ≠ tenant-b UDN (separate topologies)
- Cross-UDN traffic requires Network Connect (see network-connect.md)
```

---

## OVN Topology for UDN

### Default Network (Cluster Network)

**Existing topology**:
```
Node Switch (node1) → Cluster Router (ovn_cluster_router) → Gateway Router (GR_node1)
```

### UDN Network (tenant-a-network)

**Additional topology per UDN**:
```
UDN Switch (tenant-a-network_node1)
  ↓
UDN Cluster Router (tenant-a-network_ovn_cluster_router)
  ↓
UDN Gateway Router (tenant-a-network_GR_node1)
  ↓
(Optional) External switch for UDN egress
```

**NBDB Objects**:

```bash
# Default network
Logical_Switch: node1
Logical_Router: ovn_cluster_router
Logical_Router: GR_node1

# UDN (tenant-a-network)
Logical_Switch: tenant-a-network_node1
Logical_Router: tenant-a-network_ovn_cluster_router
Logical_Router: tenant-a-network_GR_node1
```

---

## Pod with UDN - Dual Interfaces

### CNI ADD for UDN Pod

**When pod is created in namespace with UDN**:

```bash
# Pod gets two interfaces:
# 1. eth0: Default cluster network
# 2. net1: UDN network
```

**CNI server creates both**:

```go
// go-controller/pkg/cni/cni.go
func (pr *PodRequest) cmdAdd() (*Response, error) {
    // 1. Create eth0 on default network
    defaultResult := pr.addDefaultInterface()

    // 2. Check if namespace has UDN
    udn := pr.getUserDefinedNetwork()
    if udn != nil {
        // Create net1 on UDN
        udnResult := pr.addUDNInterface(udn)
    }

    return result, nil
}
```

**Pod netns after creation**:

```bash
# In pod netns
ip addr

1: lo: <LOOPBACK,UP,LOWER_UP>
    inet 127.0.0.1/8

2: eth0@if10: <BROADCAST,MULTICAST,UP,LOWER_UP>
    inet 10.128.0.10/24 brd 10.128.0.255 scope global eth0
    # Default cluster network

3: net1@if11: <BROADCAST,MULTICAST,UP,LOWER_UP>
    inet 172.16.0.5/16 brd 172.16.255.255 scope global net1
    # UDN (tenant-a-network)

# Routes
ip route

default via 10.128.0.1 dev eth0       # Default via cluster network
10.128.0.0/24 dev eth0 scope link     # Cluster network
172.16.0.0/16 dev net1 scope link     # UDN network
```

---

## Traffic Flow - Within UDN

### Scenario: Pod-to-Pod within Same UDN

**Two pods in tenant-a namespace, both on tenant-a-network UDN**:

```bash
# Pod A (172.16.0.5) → Pod B (172.16.0.6) via net1
kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.0.6
```

**Packet Flow Table**:

| Step | Where | srcIP | dstIP | Interface | Comment |
|------|-------|-------|-------|-----------|---------|
| 1 | Pod A netns | 172.16.0.5 | 172.16.0.6 | net1 | Pod sends via UDN interface |
| 2 | veth (host) | 172.16.0.5 | 172.16.0.6 | - | Packet enters OVS |
| 3 | OVS br-int | 172.16.0.5 | 172.16.0.6 | - | Port on UDN switch |
| 4 | UDN Switch (tenant-a-network_node1) | 172.16.0.5 | 172.16.0.6 | - | **UDN switch, NOT default** |
| 5 | UDN Switch (routing) | 172.16.0.5 | 172.16.0.6 | - | Same switch, local delivery |
| 6 | OVS br-int | 172.16.0.5 | 172.16.0.6 | - | Output to Pod B veth |
| 7 | Pod B netns | 172.16.0.5 | 172.16.0.6 | net1 | Pod B receives |

**Key Observations**:
- **UDN switch used**: tenant-a-network_node1 (NOT default node1 switch)
- **Isolation**: Traffic stays within UDN, never touches default network
- **No routing**: Same switch, direct L2 forwarding

---

## Traffic Flow - UDN to External

### Scenario: Pod Egress via UDN

**Pod accesses external destination via UDN**:

```bash
# Pod A sends to external via net1
kubectl exec -n tenant-a pod-a -- curl --interface net1 http://203.0.113.50
```

**Packet Flow Table**:

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | Pod A netns | 172.16.0.5 | 203.0.113.50 | Send via net1 |
| 2 | UDN Switch (tenant-a-network_node1) | 172.16.0.5 | 203.0.113.50 | UDN switch |
| 3 | UDN Cluster Router | 172.16.0.5 | 203.0.113.50 | Route to UDN GR |
| 4 | UDN Gateway Router | 172.16.0.5 | 203.0.113.50 | **SNAT** |
| 5 | UDN Gateway Router (post-SNAT) | **<node-ip>** | 203.0.113.50 | Source changed |
| 6 | External switch | <node-ip> | 203.0.113.50 | Exit node |
| 7 | External | <node-ip> | 203.0.113.50 | Destination receives |

**Key Observations**:
- **Separate gateway router**: UDN has own GR (tenant-a-network_GR_node1)
- **SNAT**: UDN traffic SNATted to node IP (or UDN-specific EgressIP if configured)
- **Isolation**: UDN egress separate from default network egress

---

## Default Network vs UDN Traffic

### Routing Decision

**Pod with dual interfaces routes based on destination**:

```bash
# In pod netns
ip route

default via 10.128.0.1 dev eth0             # Default route → cluster network
10.128.0.0/14 dev eth0 scope link           # Cluster pods → eth0
172.16.0.0/16 dev net1 scope link           # UDN pods → net1
```

**Example routing**:
- **10.128.0.20** (cluster pod) → Route via **eth0** (default network)
- **172.16.0.6** (UDN pod) → Route via **net1** (UDN network)
- **203.0.113.50** (external) → Route via **eth0** (default route)

**To force UDN egress**:

```bash
# Add specific route for external CIDR via UDN
ip route add 203.0.113.0/24 via 172.16.0.1 dev net1

# Or use --interface flag
curl --interface net1 http://203.0.113.50
```

---

## Network Isolation

### Cross-UDN Isolation

**By default, UDNs are isolated from each other**:

```
Tenant A (UDN: tenant-a-network, subnet: 172.16.0.0/16)
  Pod A: 172.16.0.5

Tenant B (UDN: tenant-b-network, subnet: 172.17.0.0/16)
  Pod B: 172.17.0.5

Pod A → Pod B:  BLOCKED (no route between UDNs)
```

**Why isolated?**
- Different logical switches (tenant-a-network_node1 vs tenant-b-network_node1)
- Different cluster routers (tenant-a-network_ovn_cluster_router vs tenant-b-network_ovn_cluster_router)
- No routes between UDN routers

**To enable cross-UDN traffic**: Use Network Connect (see [network-connect.md](network-connect.md)).

### UDN to Default Network Isolation

**UDN pods CANNOT reach default network pods via UDN interface**:

```
Pod A (UDN: 172.16.0.5, Default: 10.128.0.10)
Pod B (Default only: 10.128.0.20)

Pod A (via net1) → Pod B:  BLOCKED (UDN switch has no route to default)
Pod A (via eth0) → Pod B:  ALLOWED (both on default network)
```

**Workaround**: Pod A can reach Pod B via eth0 (default interface).

---

## NBDB State for UDN

### UDN Logical Switch

```bash
# Show UDN switch
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list logical_switch | grep -A10 tenant-a-network

_uuid               : <udn-switch-uuid>
name                : "tenant-a-network_node1"
ports               : [<pod-lsp-uuid1>, <pod-lsp-uuid2>]
external_ids        : {
    "k8s.ovn.org/udn"="tenant-a/tenant-a-network"
}
other_config        : {
    subnet="172.16.0.0/16"
}
```

### UDN Logical Switch Ports

```bash
# Show LSP for UDN pod
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list logical_switch_port | grep -A15 "tenant-a_pod-a"

_uuid               : <lsp-uuid>
name                : "tenant-a_pod-a_net1"  # UDN interface
addresses           : ["0a:58:ac:10:00:05 172.16.0.5"]
external_ids        : {
    "k8s.ovn.org/pod-name"="pod-a",
    "k8s.ovn.org/namespace"="tenant-a",
    "k8s.ovn.org/udn"="tenant-a-network",
    "k8s.ovn.org/udn-interface"="net1"
}
port_security       : ["0a:58:ac:10:00:05 172.16.0.5"]
```

### UDN Logical Routers

```bash
# UDN cluster router
ovn-nbctl list logical_router | grep -A10 tenant-a-network_ovn_cluster_router

name: "tenant-a-network_ovn_cluster_router"
ports: [<router-ports>]
static_routes: [<routes>]
external_ids: {
    "k8s.ovn.org/udn"="tenant-a/tenant-a-network"
}

# UDN gateway router
ovn-nbctl list logical_router | grep -A10 tenant-a-network_GR_node1

name: "tenant-a-network_GR_node1"
nat: [<nat-rules>]
static_routes: [<routes>]
```

---

## OVS Port for UDN Interface

### Multiple veth Pairs per Pod

**Pod with UDN has two veth pairs**:

```bash
# On host
ip link show type veth

10: veth1a2b3c4d@if9: ...   # eth0 (default network)
11: veth5e6f7g8h@if10: ...  # net1 (UDN network)
```

### OVS Ports with UDN External IDs

```bash
# Show OVS port for UDN interface
ovs-vsctl list interface veth5e6f7g8h

_uuid               : <interface-uuid>
external_ids        : {
    "iface-id"="tenant-a_pod-a_net1",
    "k8s.ovn.org/udn"="tenant-a-network"
}
```

**iface-id links to UDN LSP**: `tenant-a_pod-a_net1`

---

## Verification Commands

### Check UserDefinedNetwork

```bash
# List UDNs in namespace
kubectl get userdefinednetwork -n tenant-a

# Show UDN details
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o yaml

# Check subnet
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o jsonpath='{.spec.layer3.subnets}'
```

### Check Pod Interfaces

```bash
# Get pod IPs
kubectl get pod -n tenant-a pod-a -o wide

# Exec into pod and check interfaces
kubectl exec -n tenant-a pod-a -- ip addr

# Check routes
kubectl exec -n tenant-a pod-a -- ip route
```

### Check UDN Logical Switch

```bash
# Show UDN switch
ovn-nbctl list logical_switch | grep tenant-a-network

# Show LSPs on UDN switch
ovn-nbctl ls-list | grep tenant-a-network
```

### Test UDN Connectivity

```bash
# Ping another pod in same UDN via net1
kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.0.6

# Test cross-UDN (should fail)
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Timeout (no route)
```

---

## Common Issues

### Issue 1: Pod Has No net1 Interface

**Symptom**: Pod only has eth0, no net1

**Possible Causes**:
1. Namespace doesn't have UDN
2. UDN not applied to pod
3. CNI server error

**Debug**:

```bash
# Check UDN exists in namespace
kubectl get userdefinednetwork -n <namespace>

# Check pod events
kubectl describe pod -n <namespace> <pod>

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server | grep UDN
```

**Fix**: Create UDN in namespace, recreate pod.

### Issue 2: UDN Pod Can't Reach Other UDN Pods

**Symptom**: Ping fails between UDN pods

**Possible Causes**:
1. Using wrong interface (eth0 instead of net1)
2. UDN switch not created
3. Port security blocking

**Debug**:

```bash
# Check interface used
kubectl exec -n <namespace> <pod> -- ip route get <dest-ip>

# Check UDN switch exists
ovn-nbctl ls-list | grep <udn-name>

# Check LSP port security
ovn-nbctl list logical_switch_port | grep <pod-name>
```

**Fix**: Use `-I net1` flag, verify UDN switch exists.

### Issue 3: UDN Egress Not Working

**Symptom**: Pod can't reach external destinations via net1

**Possible Causes**:
1. No default route via UDN
2. UDN gateway router not configured
3. SNAT not applied

**Debug**:

```bash
# Check routes in pod
kubectl exec -n <namespace> <pod> -- ip route

# Check UDN gateway router
ovn-nbctl list logical_router | grep <udn-name>_GR

# Check NAT rules
ovn-nbctl lr-nat-list <udn-name>_GR_<node>
```

**Fix**: Add route via UDN, verify UDN GR exists.

---

## Best Practices

### 1. Use Non-Overlapping Subnets

```yaml
# ✅ Good: UDN subnets don't overlap with default or other UDNs
spec:
  layer3:
    subnets:
    - 172.16.0.0/16  # tenant-a

# ❌ Bad: Overlaps with default cluster network
spec:
  layer3:
    subnets:
    - 10.128.0.0/16  # Conflicts with default
```

### 2. Use Descriptive UDN Names

```yaml
# ✅ Good: Clear naming convention
metadata:
  name: tenant-a-isolated-network
  namespace: tenant-a
```

### 3. Document Interface Usage

```yaml
# ✅ Good: Document which interface for what purpose
# In pod annotation or documentation:
# - eth0: Default cluster network (service mesh, monitoring)
# - net1: UDN (tenant-specific applications)
```

---

## Topology-Specific Traffic Flows

For detailed traffic flow documentation specific to each topology, see:

- **[Layer2 UDN Traffic Flow](./udn-layer2-traffic.md)** - Cluster-wide switch, flat network, same broadcast domain
- **[Layer3 UDN Traffic Flow](./udn-layer3-traffic.md)** - Per-node switches, cluster router, routed inter-node traffic
- **[Localnet UDN Traffic Flow](./udn-localnet-traffic.md)** - Direct physical network access, no overlay, VLAN support

## See Also

### Controllers
- [Layer2 UDN Network Controller](../../controllers/ovn-controller/udn-layer2-network-controller.md)
- [Layer3 UDN Network Controller](../../controllers/ovn-controller/udn-layer3-network-controller.md)
- [Localnet UDN Network Controller](../../controllers/ovn-controller/udn-localnet-network-controller.md)
- [UDN Enabled Services Controller](../../controllers/ovn-controller/udnenabledsvc-controller.md)

### Features
- [Network Connect](network-connect.md) - UDN interconnection
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md) - Comparison with default network

### API Reference
- [ClusterUserDefinedNetwork](../../api-reference/userdefinednetwork-api-spec.md) - Cluster-scoped UDNs
- [NetworkAttachmentDefinition](https://github.com/k8snetworkplumbingwg/multus-cni/blob/master/docs/how-to-use.md) - NAD specification

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial UDN traffic flow (Phase 4, Week 20) |
| 1.1 | 2026-05-05 | Documentation Team | Added topology-specific traffic flow links |

<!-- code-validated: d1130b92a 2026-12-01 -->
