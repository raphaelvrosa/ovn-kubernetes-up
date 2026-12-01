# OVN-Kubernetes Traffic Flows

> **Last Updated**: 2026-06-30
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Status**: Phase 7R - Complete (Updated with comprehensive pod traffic flows)
> **Purpose**: Comprehensive packet flow documentation for OVN-Kubernetes

---

## Overview

This section documents packet-level traffic flows through OVN-Kubernetes networking, showing how packets traverse the OVN logical topology and how controllers program network state.

**Key Concepts**:
- **Logical Topology**: OVN's virtualized network components (switches, routers, ports)
- **Packet Flows**: Step-by-step packet transformation as it moves through the network
- **Controller Actions**: How controllers respond to K8s API events and program NBDB/SBDB
- **OVN State**: NBDB and SBDB configuration at each step

**Architecture**:
- **Interconnect Mode** (default): Distributed zone per node
- **Multi-Node**: Traffic flows across zones via transit switch
- **Zone Isolation**: Each node has local NBDB/SBDB

---

## Traffic Flow Categories

### 1. Pod Lifecycle Flows

Pod creation, network attachment, IPAM, and deletion workflows.

| Flow | Description | Documentation |
|------|-------------|---------------|
| **Pod Creation** | CNI ADD → IPAM → LSP creation → OVS port binding | [Pod Creation](pod-lifecycle/pod-creation.md) |
| **Network Attachment** | veth pair creation, netns setup, OVS integration | [Network Attachment](pod-lifecycle/network-attachment.md) |
| **IPAM Allocation** | IP/MAC allocation from subnet, annotation updates | [IPAM Flow](pod-lifecycle/ipam-flow.md) |
| **Pod Deletion** | CNI DEL → LSP cleanup → IP release | [Pod Deletion](pod-lifecycle/pod-deletion.md) |

**Week 17**: Pod lifecycle flows ✅

---

### 2. Pod Traffic Flows

Pod-to-pod, pod-to-external, and pod-to-host traffic patterns.

| Flow | Description | Documentation |
|------|-------------|---------------|
| **Pod to Pod (Same Node)** | East-west via node switch | [Pod Traffic Flows](pod-traffic/index.md#1-pod-to-pod-same-node) |
| **Pod to Pod (Cross-Node)** | East-west via transit switch (Interconnect Mode) | [Pod Traffic Flows](pod-traffic/index.md#2-pod-to-pod-cross-node) |
| **Pod to Host** | Pod → ovn-k8s-mp0 → host | [Pod Traffic Flows](pod-traffic/index.md#3-pod-to-host) |
| **Pod to External** | Pod → cluster router → SNAT → external | [Pod Traffic Flows](pod-traffic/index.md#4-pod-to-external) |
| **Host to Pod** | Host → ovn-k8s-mp0 → pod | [Pod Traffic Flows](pod-traffic/index.md#5-host-to-pod) |

> **Note**: All pod traffic flows are documented comprehensively in the [Pod Traffic Flows](pod-traffic/index.md) document with step-by-step packet transformations, OVN topology diagrams, and troubleshooting guides.

**Reference**: [MicroShift Traffic Flows](ovn_kubernetes_traffic_flows.md) (historical single-node reference)

---

### 3. Service & Load Balancing Flows

Service creation, EndpointSlice sync, and load balancer programming.

| Flow | Description | Documentation |
|------|-------------|---------------|
| **Service Creation** | Service → controller → Load_Balancer NBDB | [Service Creation](service-loadbalancing/service-creation.md) |
| **EndpointSlice Sync** | EP updates → LB VIP updates | [Endpoint Sync](service-loadbalancing/endpoint-sync.md) |
| **ClusterIP Traffic** | Pod → LB DNAT → backend pod | [ClusterIP Flow](service-loadbalancing/clusterip-flow.md) |
| **NodePort Traffic** | External → NodePort → LB DNAT → pod | [NodePort Flow](service-loadbalancing/nodeport-flow.md) |
| **LoadBalancer Traffic** | External → ExternalIP → LB → pod | [LoadBalancer Flow](service-loadbalancing/loadbalancer-flow.md) |

**Week 18**: Service load balancing flows 📋

---

### 4. Egress Traffic Flows

EgressIP, EgressFirewall, EgressService, and EgressQoS traffic handling.

| Flow | Description | Documentation |
|------|-------------|---------------|
| **EgressIP Allocation** | Cluster manager → zone controller → SNAT | [EgressIP Allocation](egress-traffic/egressip-allocation.md) |
| **EgressIP Traffic** | Pod → cluster router → SNAT (EgressIP) → external | [Egress Traffic Flows](egress-traffic/index.md) |
| **EgressFirewall** | ACL evaluation → allow/deny → egress | [Egress Traffic Flows](egress-traffic/index.md) |
| **EgressService** | Service → designated node → SNAT → external | [Egress Traffic Flows](egress-traffic/index.md) |
| **EgressQoS** | DSCP marking on egress traffic | [Egress Traffic Flows](egress-traffic/index.md) |

> **Note**: Comprehensive egress traffic flows documented in [Egress Traffic Flows](egress-traffic/index.md).

**Week 19**: Egress traffic flows 📋

---

### 5. Policy Enforcement Flows

NetworkPolicy, AdminNetworkPolicy, and Multi-Network Policy ACL generation.

| Flow | Description | Documentation |
|------|-------------|---------------|
| **NetworkPolicy Creation** | Policy → controller → ACL NBDB | [Advanced Flows](advanced-flows/index.md) |
| **AdminNetworkPolicy** | ANP → priority-based ACLs | [AdminNetworkPolicy](advanced-flows/adminnetworkpolicy.md) |
| **ACL Evaluation** | Packet → ACL match → allow/deny | [Advanced Flows](advanced-flows/index.md) |
| **Multi-Network Policy** | UDN-specific policies | [Advanced Flows](advanced-flows/index.md) |

**Week 20**: Advanced flows 📋

---

### 6. Advanced Features

User-Defined Networks, Network Connectivity, and BGP route advertisements.

| Flow | Description | Documentation |
|------|-------------|---------------|
| **UDN Creation** | UDN → NAD → secondary network topology | [UDN Traffic](advanced-flows/udn-traffic.md) |
| **UDN Traffic (General)** | Pod on UDN → secondary topology → pod | [UDN Traffic](advanced-flows/udn-traffic.md) |
| **Layer2 UDN Traffic** | Cluster-wide switch, flat L2 network, same broadcast domain | [Layer2 UDN](advanced-flows/udn-layer2-traffic.md) ✅ |
| **Layer3 UDN Traffic** | Per-node switches, cluster router, routed inter-node traffic | [Layer3 UDN](advanced-flows/udn-layer3-traffic.md) ✅ |
| **Localnet UDN Traffic** | Direct physical network access, no overlay, VLAN tagging | [Localnet UDN](advanced-flows/udn-localnet-traffic.md) ✅ |
| **Network Connect** | Inter-UDN routing via ClusterNetworkConnect | [Network Connect](advanced-flows/network-connect.md) |
| **BGP Route Advertisement** | Cluster manager → FRR → BGP peers | [BGP Routes](advanced-flows/bgp-routes.md) |

**Week 20**: Advanced flows ✅ (Updated 2026-05-05)

---

## OVN Topology Reference

### Interconnect Mode Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│ Cluster Manager (ovnkube-cluster-manager)                           │
│ - Subnet allocation                                                 │
│ - Zone coordination                                                 │
│ - EgressIP assignment                                               │
└─────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────────┐
│ Zone Controller (ovnkube-controller, per-node)                      │
│ - NBDB/SBDB (local, standalone)                                    │
│ - Network topology                                                  │
│ - Service LB programming                                            │
│ - Policy enforcement                                                │
└─────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
              ┌──────────────────────────────┐
              │ OVN Logical Topology         │
              │ (per zone)                   │
              ├──────────────────────────────┤
              │ ext_node1 (external switch)  │
              │       │                      │
              │   GR_node1 (gateway router)  │
              │       │                      │
              │   join (join switch)         │
              │       │                      │
              │   ovn_cluster_router         │
              │       │                      │
              │   node1 (node switch)        │
              │   ├── pod1                   │
              │   └── pod2                   │
              └──────────────────────────────┘
                              │
                              ▼
              ┌──────────────────────────────┐
              │ Transit Switch               │
              │ (interconnects zones)        │
              │ - Cross-zone traffic         │
              │ - GENEVE tunnels            │
              └──────────────────────────────┘
```

**Components**:
- **ext_node** - External switch connected to br-ex
- **GR_node** - Gateway router for north-south traffic
- **join** - Join switch connecting gateway router to cluster router
- **ovn_cluster_router** - Distributed router for pod routing
- **node_switch** - Node-level switch for pods
- **Transit Switch** - Zone interconnection (Interconnect Mode only)

---

## Reading Traffic Flows

### Flow Table Format

Traffic flows are documented using step-by-step tables:

| step | where | srcIP:port | dstIP:port | comment |
|:-----|:------|:-----------|:-----------|:--------|
| 1 | ovn node switch | 10.128.0.2 | 10.128.0.3 | Pod default route to cluster router |
| 2 | ovn cluster router | 10.128.0.2 | 10.128.0.3 | Route to destination pod |
| 3 | ovn node switch | 10.128.0.2 | 10.128.0.3 | Forward to destination pod |

**Columns**:
- **step**: Sequential step number
- **where**: OVN component or physical component
- **srcIP:port**: Source IP and port
- **dstIP:port**: Destination IP and port
- **comment**: Transformation or action at this step

### OVN Command Reference

Common commands used to inspect OVN state:

```bash
# List logical switches
ovn-nbctl ls-list

# List logical routers
ovn-nbctl lr-list

# Show logical switch ports
ovn-nbctl lsp-list <switch-name>

# Show load balancers on switch
ovn-nbctl ls-lb-list <switch-name>

# Show router policies
ovn-nbctl lr-policy-list <router-name>

# Show router routes
ovn-nbctl lr-route-list <router-name>

# Show logical topology
ovn-nbctl show

# List load balancers
ovn-nbctl lb-list

# Show load balancer details
ovn-nbctl list load_balancer <uuid>
```

**Accessing OVN Commands**:

In Interconnect Mode, NBDB is local to each node:

```bash
# Get ovnkube-node pod on target node
kubectl get pods -n ovn-kubernetes -o wide | grep node1

# Exec into northd container
kubectl exec -it -n ovn-kubernetes ovnkube-node-<id> -c northd -- bash

# Run ovn-nbctl commands
ovn-nbctl show
```

---

## Network Namespaces

### Pod Network Setup

Each pod has:
- **netns**: Network namespace (unique to pod)
- **veth pair**: Virtual ethernet pair
  - Host side: connected to br-int OVS bridge
  - Pod side: eth0 in pod namespace
- **OVS port**: OVS port on br-int with external_ids

**Example**:

```bash
# List pod network namespaces
ip netns list

# Show veth pairs
ip link show type veth

# Show OVS ports
ovs-vsctl show
```

### Management Port (ovn-k8s-mp0)

Host-to-pod and pod-to-host traffic uses the management port:

```bash
# Show management port
ip addr show ovn-k8s-mp0

# Example:
# ovn-k8s-mp0: flags=4163<UP,BROADCAST,RUNNING,MULTICAST>  mtu 1500
#         inet 10.128.0.2  netmask 255.255.255.0
```

---

## Debugging Tools

### OVS Flow Inspection

```bash
# Dump br-int flows
ovs-ofctl dump-flows br-int

# Dump br-ex flows
ovs-appctl bridge/dump-flows br-ex

# Show OVS bridge
ovs-vsctl show
```

### OVN Trace

Simulate packet through OVN logical topology:

```bash
# Trace pod-to-pod packet
ovn-trace --detailed <switch-name> 'inport=="pod1" && eth.src==<mac> && ip4.src==10.128.0.2 && ip4.dst==10.128.0.3'

# Trace service traffic
ovn-trace --detailed <switch-name> 'inport=="pod1" && eth.src==<mac> && ip4.src==10.128.0.2 && ip4.dst==10.96.0.1'
```

### tcpdump on Interfaces

```bash
# Capture on veth pair (host side)
tcpdump -i <veth-host> -nn

# Capture on ovn-k8s-mp0
tcpdump -i ovn-k8s-mp0 -nn

# Capture on br-int (OVS mirror)
ovs-vsctl -- --id=@m create mirror name=mirror1 \
  -- add bridge br-int mirrors @m \
  -- --id=@eth0 get port eth0 \
  -- set mirror mirror1 select-dst-port=@eth0 output-port=@eth0
```

---

## See Also

### Related Documentation

- [Architecture Overview](../architecture/index.md) - OVN-Kubernetes architecture
- [Controller Documentation](../controllers/index.md) - Controller implementation details
- [NBDB Schema Reference](https://www.ovn.org/support/dist-docs/ovn-nb.5.html) - OVN Northbound database schema
- [SBDB Schema Reference](https://www.ovn.org/support/dist-docs/ovn-sb.5.html) - OVN Southbound database schema

### External Resources

- [OVN Architecture](https://docs.ovn.org/en/latest/intro/index.html)
- [OVS Documentation](https://www.openvswitch.org/support/dist-docs/)
- [Kubernetes Networking](https://kubernetes.io/docs/concepts/services-networking/)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial traffic flows index (Phase 4, Week 17) |

---

**Phase 4 Progress**: Week 17 of 20 (5%)
**Next**: Pod creation workflow and network attachment flows

<!-- code-validated: d1130b92a 2026-12-01 -->
