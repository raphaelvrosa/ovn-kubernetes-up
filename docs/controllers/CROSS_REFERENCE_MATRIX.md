# Controller Cross-Reference Matrix

> **Last Updated**: 2026-05-05
> **Purpose**: Documents dependencies and relationships between OVN-Kubernetes controllers
> **Status**: Phase 2 Complete - 29/29 controllers (UDN controllers added 2026-05-05)

---

## Overview

This matrix shows the dependencies and relationships between the 29 OVN-Kubernetes controllers across the three-tier distributed architecture.

**How to read this document**:
- **Tier Dependencies**: Shows which Tier 1 controllers feed data to Tier 2, and Tier 2 to Tier 3
- **Resource Dependencies**: What OVN resources each controller creates/modifies
- **K8s Resource Watch**: What Kubernetes resources each controller watches
- **Feature Matrix**: Which controllers implement which features

---

## Tier 1 → Tier 2 Dependencies

| Cluster Manager Controller (Tier 1) | Allocates/Manages | Used By Zone Controller (Tier 2) | Purpose |
|--------------------------------------|-------------------|-----------------------------------|---------|
| Default Network Cluster | Host subnets, pod IPs, join subnet | Default Network Controller | Pod IPAM and topology creation |
| Zone Cluster | Node IDs, Transit Switch IPs | All zone controllers | Zone identification and inter-zone connectivity |
| EgressIP Cluster | EgressIP → Node assignments | EgressIP Zone Controller | SNAT rule creation in NBDB |
| EgressService Cluster | EgressService → Node assignments | EgressService Zone Controller | Service routing configuration |
| User Defined Network | UDN lifecycle, NAD creation | Layer2/Layer3/Localnet UDN Controllers, Network Connect Controller | UDN topology creation, Inter-UDN routing policy |
| EndpointSlice Mirror | Mirrored EndpointSlices | UDN Enabled Services Controller | Multi-network service endpoints |
| DNS Name Resolver | DNS → IP mappings | Egress Firewall Controller | FQDN-based egress rules |
| Network Connect Cluster | ClusterNetworkConnect validation | Network Connect Controller | Inter-UDN routing configuration |
| Route Advertisements | RouteAdvertisement CRs | (External FRR) | BGP route generation |

---

## Tier 2 → Tier 3 Dependencies

| Zone Controller (Tier 2) | Creates in NBDB | Used By Node Controller (Tier 3) | Purpose |
|---------------------------|-----------------|-----------------------------------|---------|
| Default Network Controller | Logical_Switch_Port | Default Node Network Controller | Pod network setup (veth, OVS port) |
| EgressIP Zone Controller | Logical_Router_Policy (SNAT) | EgressIP Node Controller | Local EgressIP interface config |
| EgressService Zone Controller | Logical_Router_Policy (routing) | EgressService Node Controller | Local nftables SNAT rules |
| APB Route Master Controller | Logical_Router_Policy (PBR) | APB Route Node Controller | Conntrack cleanup for policy routing |

**Note**: Services Controller, Network Policy controllers, and most other zone controllers operate entirely in NBDB without node-level components.

---

## OVN Resource Dependencies

### NBDB Resources by Controller

| NBDB Resource Type | Created/Modified By | Purpose |
|--------------------|---------------------|---------|
| **Logical_Switch** | Default Network Cluster, Default Network Controller, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Node switches, join switch, UDN switches (cluster-wide or per-node) |
| **Logical_Switch_Port** | Default Network Controller, User Defined Node Network Controller, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Pod logical ports, localnet ports |
| **Logical_Router** | Default Network Controller, Layer3 UDN Controller | GR_\<nodename\>, ovn_cluster_router, UDN cluster routers |
| **Logical_Router_Port** | Default Network Controller | Router port connections |
| **Logical_Router_Policy** | EgressIP Zone, EgressService Zone, APB Route Master, Network Connect, Egress Firewall | Routing rules, SNAT, PBR |
| **Logical_Router_Static_Route** | Default Network Controller, Network Connect | Static routes for pod networks |
| **Load_Balancer** | Services Controller, UDN Enabled Services Controller, Layer2 UDN Controller, Layer3 UDN Controller | Service load balancing (default and UDN networks) |
| **Load_Balancer_Group** | Layer2 UDN Controller, Layer3 UDN Controller | Efficient LB attachment to switches/routers |
| **ACL** | Network Policy, Admin Network Policy, Egress Firewall, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Policy enforcement (MultiNetworkPolicy on UDNs) |
| **QoS** | Network QoS Controller | DSCP marking, bandwidth limits |
| **NAT** | EgressIP Zone Controller | EgressIP SNAT rules |
| **Address_Set** | Network Policy, Admin Network Policy, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | IP address groups for ACLs (NetworkPolicy and MultiNetworkPolicy) |
| **Port_Group** | Network Policy, Admin Network Policy, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Logical port groups for ACLs (NetworkPolicy and MultiNetworkPolicy) |
| **COPP** | Layer2 UDN Controller, Layer3 UDN Controller | Control plane protection for UDN networks |

### SBDB Resources by Controller

| SBDB Resource Type | Created/Modified By | Purpose |
|--------------------|---------------------|---------|
| **MAC_Binding** | (Read-only by controllers) | ARP/ND cache |
| **Chassis** | (ovn-controller, not ovnkube) | Node chassis information |

**Note**: Most controllers interact with NBDB only. SBDB is primarily managed by OVN's `ovn-controller` process.

---

## Kubernetes Resource Watch Matrix

| K8s Resource | Watched By Controllers | Primary Action |
|--------------|------------------------|----------------|
| **Node** | Default Network Cluster, Zone Cluster, EgressIP Cluster, EgressService Cluster, Default Network Controller, EgressIP Zone, EgressService Zone, APB Route Master | Node lifecycle, subnet allocation, gateway setup |
| **Pod** | Default Network Controller, Network Policy, Admin Network Policy, Egress Firewall, Network QoS, Default Node Network, User Defined Node Network, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Pod IPAM, CNI, policy application (default and UDN networks) |
| **Service** | Services Controller, UDN Enabled Services Controller, Unidling Controller | Load balancer creation, endpoint tracking |
| **Endpoints** | Services Controller | Legacy endpoint tracking (deprecated) |
| **EndpointSlice** | Services Controller, UDN Enabled Services Controller, EndpointSlice Mirror | Service backend tracking |
| **Namespace** | Network Policy, Egress Firewall, Network QoS, User Defined Network Cluster, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Namespace-scoped feature management (NetworkPolicy and MultiNetworkPolicy) |
| **NetworkPolicy** | Network Policy Controller | ACL creation for network policies |
| **AdminNetworkPolicy** | Admin Network Policy Controller | Cluster-wide policy ACLs |
| **BaselineAdminNetworkPolicy** | Admin Network Policy Controller | Default-deny baseline ACLs |
| **EgressFirewall** | Egress Firewall Controller, DNS Name Resolver | Egress filtering ACLs |
| **EgressIP** | EgressIP Cluster, EgressIP Zone, EgressIP Node | SNAT configuration |
| **EgressService** | EgressService Cluster, EgressService Zone, EgressService Node | Service egress routing |
| **UserDefinedNetwork** | User Defined Network Cluster | UDN lifecycle, NAD creation |
| **ClusterUserDefinedNetwork** | User Defined Network Cluster | Cluster-scoped UDN |
| **ClusterNetworkConnect** | Network Connect Cluster, Network Connect Controller | Inter-UDN routing |
| **NetworkAttachmentDefinition** | User Defined Network Cluster, EndpointSlice Mirror, Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Secondary network attachments (created by cluster controller, consumed by UDN controllers) |
| **MultiNetworkPolicy** | Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Network policies for secondary networks |
| **IPAMClaim** | Layer2 UDN Controller, Layer3 UDN Controller, Localnet UDN Controller | Persistent IP allocations for UDN pods |
| **DNSNameResolver** | DNS Name Resolver Cluster | DNS-to-IP resolution for EgressFirewall |
| **RouteAdvertisement** | Route Advertisements Cluster | BGP route generation |
| **FRRConfiguration** | Route Advertisements Cluster | FRR daemon configuration |

---

## Feature Implementation Matrix

| Feature | Tier 1 Controller | Tier 2 Controller | Tier 3 Controller | Status |
|---------|-------------------|-------------------|-------------------|--------|
| **Pod Networking** | Default Network Cluster | Default Network Controller | Default Node Network Controller | ✅ Core |
| **Service Load Balancing** | - | Services Controller | - | ✅ Core |
| **Network Policies** | - | Network Policy, Admin Network Policy | - | ✅ Core |
| **Egress Firewall** | DNS Name Resolver | Egress Firewall Controller | - | ✅ GA |
| **EgressIP** | EgressIP Cluster | EgressIP Zone | EgressIP Node | ✅ GA |
| **EgressService** | EgressService Cluster | EgressService Zone | EgressService Node | ✅ GA |
| **User Defined Networks** | User Defined Network | Layer2/Layer3/Localnet UDN Controllers | User Defined Node Network | ✅ GA |
| **Network Segmentation** | Network Connect Cluster | Network Connect Controller | - | ✅ GA |
| **QoS (DSCP, bandwidth)** | - | Network QoS Controller | - | ✅ GA |
| **Multi-network Services** | EndpointSlice Mirror | UDN Enabled Services Controller | - | ✅ GA |
| **External Gateway PBR** | - | APB Route Master | APB Route Node | ✅ GA |
| **Idle Service Scaling** | - | Unidling Controller | - | ✅ GA |
| **BGP Route Advertisement** | Route Advertisements | - | - | ✅ Tech Preview |

---

## Controller Communication Patterns

### Cluster Manager ↔ Zone Controller

**Communication Method**: Kubernetes API + NBDB

```
Cluster Manager                    Zone Controller
      ↓                                  ↓
   Update Node                       Watch Node
   annotation/status                 annotation/status
      ↓                                  ↓
   Allocate subnet              Read subnet, create LSP
```

**Example**: Default Network Cluster allocates `10.128.2.0/23` to `node2`, Default Network Controller on node2 reads annotation and creates `Logical_Switch "node2"`.

### Zone Controller ↔ Node Controller

**Communication Method**: NBDB + Local files

```
Zone Controller                    Node Controller
      ↓                                  ↓
   Create LSP in NBDB              Watch OVN SBDB
      ↓                                  ↓
   LSP binding to chassis          Create veth, OVS port
```

**Example**: Zone controller creates LSP for pod, node controller detects binding and creates local network interface.

### Zone Controller ↔ Zone Controller (Same Node)

**Communication Method**: Shared NBDB client

Controllers on the same node share a single NBDB connection pool and can see each other's changes immediately.

**Example**: Services Controller creates `Load_Balancer`, Network Policy Controller references it in ACL `apply-after-lb` tier.

---

## Common Cross-References

### Most Referenced Controllers

1. **Default Network Controller** (12 references) - Core networking foundation
2. **Services Controller** (8 references) - Load balancing integration
3. **Default Network Cluster** (7 references) - Subnet allocation source
4. **Network Policy Controller** (6 references) - Policy enforcement integration
5. **Layer2/Layer3/Localnet UDN Controllers** (New) - Secondary network topology

### Most Referenced External Docs

Controllers frequently reference these non-existent docs (candidates for future work):

| Missing Doc | Referenced By | Purpose |
|-------------|---------------|---------|
| `design/network-manager.md` | User Defined Network, EndpointSlice Mirror | Network Manager design |
| `design/dns-name-resolver.md` | DNS Name Resolver | DNS resolution design |
| `api/userdefinednetwork.md` | User Defined Network | UDN API reference |
| `api/egressfirewall-controller.md` | DNS Name Resolver | EgressFirewall API reference |
| `features/multi-network.md` | UDN Enabled Services, User Defined Node Network | Multi-network feature guide |

**Note**: These are placeholders for future documentation in Phase 4-5.

---

## Known Documentation Issues

### Broken Cross-References

The following cross-references need fixing:

| Source File | Broken Link | Should Be |
|-------------|-------------|-----------|
| `cluster-manager/default-network-cluster.md:1190` | `../ovn-controller/default-network.md` | `../ovn-controller/default-network-controller.md` |
| `cluster-manager/egressip-cluster.md:1229` | `../ovn-controller/egressip-zone-controller.md` | `../ovn-controller/egressip-zone-controller.md` |
| `cluster-manager/egressip-cluster.md:1230` | `../node/egressip-node.md` | `../node/egressip-node-controller.md` |
| `cluster-manager/egressservice-cluster.md:1201` | `../ovn-controller/egressservice-zone.md` | `../ovn-controller/egressservice-zone-controller.md` |
| `cluster-manager/egressservice-cluster.md:1202` | `../node/egressservice-node.md` | `../node/egressservice-node-controller.md` |
| `cluster-manager/userdefinednetwork-cluster.md:2181` | `endpointslice-mirror-cluster.md` | `endpointslicemirror-cluster.md` |
| `cluster-manager/endpointslicemirror-cluster.md:1298` | `../zone/services-zone.md` | `../ovn-controller/services-controller.md` |
| `cluster-manager/dnsnameresolver-cluster.md:1214` | `../zone/egressfirewall-zone.md` | `../ovn-controller/egressfirewall-controller.md` |

**Action Required**: Fix these 8 broken links in controller documentation.

---

## Architecture Pattern Summary

### Watch-Queue-Reconcile Pattern

**Used By**: All 29 controllers

```go
Informer → EventHandler → WorkQueue → Worker → Reconcile → OVN/K8s API
```

### Repair-On-Startup Pattern

**Used By**: 21 controllers (all zone and node controllers, including UDN controllers)

```go
Controller Start → Sync All Resources → Repair OVN State → Start Event Loop
```

**Not Used By**: Cluster Manager controllers (stateless allocation only)

### Leader Election Pattern

**Used By**: 9 Cluster Manager controllers only

```go
Leader Lease → Only Leader Reconciles → Standby Waits
```

**Not Used By**: Zone and node controllers (per-node, no leader election needed)

---

## Testing Cross-References

| Test Type | Controllers with Tests | Coverage |
|-----------|------------------------|----------|
| **Unit Tests** | All 29 controllers | 100% |
| **Integration Tests** (OVSDB harness) | 23 controllers (all Tier 2 including UDNs, some Tier 1) | 79% |
| **E2E Tests** | 18 controllers (feature-level tests including UDNs) | 62% |

**Note**: Phase 3 Testing Documentation (Week 13-16, starting next) will provide full test catalog.

---

## Document Maintenance

### Updating This Matrix

When adding a new controller:
1. Add row to appropriate tier dependency table
2. Add OVN resources to resource matrix
3. Add K8s resources to watch matrix
4. Update feature matrix if implementing new feature
5. Update cross-reference counts

### Validation

Run these checks to validate the matrix:

```bash
# Check for broken controller links
python3 scripts/validate_controller_links.py

# Verify all controllers listed
ls -1 docs/controllers/*/  | wc -l  # Should be 29

# Check for missing cross-references
grep -r '\[.*Controller\]' docs/controllers/ | grep -v '\.md:' | wc -l
```

---

## References

- [Controller Index](index.md) - Master list of all controllers
- [C2 Container Diagram](../architecture/c4/container.md) - System architecture
- [C3 Component Diagrams](../architecture/c4/components/) - Detailed component views
- [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md) - Interconnect mode requirements

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial cross-reference matrix (Phase 2 complete) |
| 1.1 | 2026-05-05 | Documentation Team | Added Layer2/Layer3/Localnet UDN Network Controllers (29 total) |

<!-- code-validated: d1130b92a 2026-12-02 -->
