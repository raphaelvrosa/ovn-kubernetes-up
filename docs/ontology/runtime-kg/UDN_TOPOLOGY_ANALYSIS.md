# User Defined Network (UDN) Topology Analysis

## Overview

This document explains how to infer and visualize User Defined Network (UDN) connectivity in OVN-Kubernetes clusters using the Runtime Knowledge Graph validation pipeline.

## UDN Networks in This Cluster

### 1. BLUE Network (Namespace-Scoped)

**Configuration:**
- **Namespace:** `blue`
- **Network Name:** `blue_blue-network`
- **CIDR:** `103.103.0.0/16` (with /24 host subnets)
- **Join Subnet:** `100.65.0.0/16` (for cross-node communication)
- **Topology:** Layer3 (routed)
- **Role:** Primary
- **Network ID:** 1

**Infrastructure Components:**
- 13 Logical Switch Ports total:
  - 6 remote tunnel ports (cross-node connectivity)
  - 5 router ports (jtor, stor, etor-GR, tstor)
  - 1 localnet port (br-ex for external connectivity)
  - 1 k8s port (API server connectivity)

**Logical Switches:**
- `blue_blue.network_join` - Join switch for cluster integration
- `blue_blue.network_transit_switch` - Cross-node pod communication
- `blue_blue.network_worker-1` - Per-node local switch
- `ext_blue_blue.network_worker-1` - External connectivity

### 2. GREEN Network (Namespace-Scoped)

**Configuration:**
- **Namespace:** `green`
- **Network Name:** `green_green-network`
- **CIDR:** `203.203.0.0/16` (with /24 host subnets)
- **Join Subnet:** `100.65.0.0/16`
- **Topology:** Layer3 (routed)
- **Role:** Primary
- **Network ID:** 2

**Infrastructure:** Same pattern as BLUE (13 LSPs with identical architecture)

### 3. COLORED-ENTERPRISE Network (Cluster-Scoped)

**Configuration:**
- **Namespaces:** `red`, `yellow` (via namespace selector)
- **Network Name:** `cluster_udn_colored.enterprise`
- **CIDR:** `192.168.0.0/16`
- **Topology:** Layer2 (switched, no routing)
- **Role:** Primary
- **IPAM:** Persistent lifecycle

**Infrastructure Components:**
- 8 Logical Switch Ports total:
  - 4 remote tunnel ports
  - 2 router ports (simplified Layer2 routing)
  - 1 localnet port
  - 1 k8s port

**Logical Switches:**
- `cluster_udn_colored.enterprise_ovn_layer2_switch` - Main Layer2 switch
- `ext_cluster_udn_colored.enterprise_worker-1` - External

## UDN Architecture Patterns

### Layer3 UDN Architecture (Blue/Green)

```
┌──────────────────────────────────────────────────────────────────┐
│                    UDN: blue_blue-network                        │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ Node 1 (worker-0)                                 │   │
│  │  • blue_blue.network_worker-0 (local switch)     │   │
│  │  • tstor-worker-0 (transit switch port)          │   │
│  │  • Pods get IPs from 103.103.X.0/24 subnet             │   │
│  └─────────────────────────────────────────────────────────┘   │
│                            │                                     │
│                            ▼                                     │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ Transit Infrastructure                                  │   │
│  │  • blue_blue.network_transit_switch                     │   │
│  │  • Connects all node transit switch ports               │   │
│  │  • Uses join subnet 100.65.0.0/16 for tunnels          │   │
│  └─────────────────────────────────────────────────────────┘   │
│                            │                                     │
│                            ▼                                     │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ Routing Infrastructure                                  │   │
│  │  • jtor (join-to-router): Connects join→router         │   │
│  │  • stor (switch-to-router): Connects local switch→router│   │
│  │  • etor-GR (gateway router): External connectivity      │   │
│  │  • k8s-blue: Kubernetes API integration                │   │
│  └─────────────────────────────────────────────────────────┘   │
│                            │                                     │
│                            ▼                                     │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ External Connectivity                                   │   │
│  │  • br-ex_blue (localnet): Bridge to external network   │   │
│  │  • ext_blue switches: External-facing switches         │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

### Layer2 UDN Architecture (Colored-Enterprise)

```
┌──────────────────────────────────────────────────────────────────┐
│          UDN: cluster_udn_colored.enterprise (Layer2)            │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ All Nodes Share Single Layer2 Switch                   │   │
│  │  • cluster_udn_colored.enterprise_ovn_layer2_switch     │   │
│  │  • No routing - pure Layer2 switching                  │   │
│  │  • Pods get IPs from 192.168.0.0/16                    │   │
│  └─────────────────────────────────────────────────────────┘   │
│                            │                                     │
│                            ▼                                     │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ Simplified Routing (for external access only)          │   │
│  │  • stotr (switch-to-router): Layer2→Router             │   │
│  │  • etor-GR (gateway router): External connectivity      │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

## Inferring UDN Connectivity

### From Must-Gather Data

The validation pipeline extracts UDN connectivity from:

1. **UserDefinedNetwork CRDs** (`k8s.ovn.org/v1`)
   - Network configuration (CIDR, topology, role)
   - Namespace selection (namespace-scoped vs cluster-scoped)

2. **NetworkAttachmentDefinition CRDs** (`k8s.cni.cncf.io/v1`)
   - CNI configuration
   - Network IDs and names
   - Join subnet configuration

3. **OVN NBDB Logical Switches**
   - Logical switch external_ids contain:
     - `k8s.ovn.org/network`: Network name
     - `k8s.ovn.org/topology`: layer2 or layer3
     - `k8s.ovn.org/role`: primary or secondary

4. **OVN NBDB Logical Switch Ports**
   - Naming convention reveals UDN membership
   - Port type indicates function (router, remote, localnet)

### Neo4j Queries for UDN Analysis

See `queries/analytics/udn_topology.cypher` for Cypher queries to:
- List all UDN logical switches
- Show UDN infrastructure by network
- Visualize router topology
- Map cross-node connectivity
- Show pod-to-LSP relationships

### Key Indicators

**UDN LSP Naming Patterns:**
- `{network}_transit_switch` - Transit switch for cross-node communication
- `{network}_join` - Join switch connecting to cluster network
- `{network}_ip-{node}` - Per-node local switch
- `ext_{network}_ip-{node}` - External-facing switch
- `jtor-{network}` - Join-to-router port
- `stor-{network}` - Switch-to-router port
- `etor-GR_{network}` - External gateway router port
- `k8s-{network}` - Kubernetes API connectivity port
- `br-ex_{network}` - Bridge to external network (localnet)

**Remote Tunnel Ports:**
- Type: `remote`
- Pattern: `{network}_tstor-{node}` (transit switch to router)
- Function: GENEVE/STT tunnels for cross-node pod communication

## UDN Isolation Guarantees

### Network Isolation

- Each UDN has dedicated logical switches and routers
- Pod traffic in different UDNs cannot cross without explicit routing
- ACLs can be applied per-UDN for additional security
- External connectivity is per-UDN configurable

### IP Address Spaces

- **Blue:** 103.103.0.0/16 (completely isolated)
- **Green:** 203.203.0.0/16 (completely isolated)
- **Colored-Enterprise:** 192.168.0.0/16 (shared between red/yellow)
- No IP overlap = network isolation at IP layer

### Cross-UDN Communication

To enable communication between UDNs, you would need:
1. Explicit routing configuration in OVN logical routers
2. ACL rules permitting cross-UDN traffic
3. Network policies allowing inter-UDN connectivity

By default, UDNs are **completely isolated** from each other.

## Validation Queries

The validation pipeline can detect UDN misconfigurations:

1. **Missing UDN Infrastructure**
   - Namespace has UDN configured but no logical switches created
   - Missing router ports for Layer3 UDNs

2. **Inconsistent Network IDs**
   - Multiple UDNs with same network ID
   - Network ID mismatch between NAD and logical switches

3. **Pod LSP Mismatches**
   - Pods in UDN namespace without corresponding LSPs
   - LSPs without corresponding pods (stale LSPs)

4. **Transit Switch Issues**
   - Missing transit switch for multi-node UDN
   - Remote tunnel ports not connected properly

## Example: Tracing Blue Network Pod Communication

**Scenario:** Pod `app-0` in namespace `blue` on node1 sends packet to pod `app-1` on node2

**Path:**
```
1. app-0 (103.103.1.10)
   └─> blue_blue.network_ip-node1 (local switch)
       └─> blue_blue.network_tstor-node1 (transit port)
           └─> GENEVE tunnel (100.65.X.Y join subnet)
               └─> blue_blue.network_tstor-node2 (remote port)
                   └─> blue_blue.network_ip-node2 (local switch)
                       └─> app-1 (103.103.2.10)
```

**Validation:**
- Verify LSPs exist for both pods
- Verify transit switch ports exist for both nodes
- Verify remote tunnel ports are bound to correct chassis
- Verify datapath bindings link logical→physical

## Next Steps for UDN Analysis

1. **Extract UDN CRDs** - Add UDN/NAD extraction to ingestion pipeline
2. **Create UDN Nodes** - Model UDNs as first-class nodes in Neo4j
3. **Pod→UDN Relationships** - Link pods to their UDN based on namespace labels
4. **UDN Validation Queries** - Detect UDN-specific misconfigurations
5. **Cross-UDN Routing Analysis** - Detect and validate intentional cross-UDN routes

## References

- [OVN-Kubernetes UDN Documentation](../../docs/user-defined-networks/)
- [NetworkAttachmentDefinition CRD](../../docs/https://github.com/k8snetworkplumbingwg/multus-cni/blob/master/docs/how-to-use.md)
- [UserDefinedNetwork CRD](../../docs/api-reference/userdefinednetwork-api-spec.md)
