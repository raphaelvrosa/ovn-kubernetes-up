# Controller Inventory - Phase 2R

**Date**: June 29, 2026  
**Status**: Initial Inventory Complete  
**Finding**: 30 documented controllers vs 25 controller files

---

## Summary

**Code (go-controller/)**: 25 *_controller.go files  
**Docs (docs/controllers/)**: 30 markdown files  
**Status**: 5 docs may represent subcomponents or deprecated controllers - REQUIRES INVESTIGATION

---

## Mapping: Code → Documentation

### Cluster Manager Tier (9 docs, 6 code files)

| Code File | Doc File | Status |
|-----------|----------|--------|
| `go-controller/pkg/clustermanager/network_cluster_controller.go` | `docs/controllers/cluster-manager/default-network-cluster.md` | ✅ MAPPED |
| `go-controller/pkg/clustermanager/zone_cluster_controller.go` | `docs/controllers/cluster-manager/zone-cluster.md` | ✅ MAPPED |
| `go-controller/pkg/clustermanager/egressip_controller.go` | `docs/controllers/cluster-manager/egressip-cluster.md` | ✅ MAPPED |
| ??? | `docs/controllers/cluster-manager/userdefinednetwork-cluster.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/cluster-manager/egressservice-cluster.md` | ⚠️ UNKNOWN CODE |
| `go-controller/pkg/clustermanager/endpointslicemirror/endpointslice_mirror_controller.go` | `docs/controllers/cluster-manager/endpointslicemirror-cluster.md` | ✅ MAPPED |
| ??? | `docs/controllers/cluster-manager/dnsnameresolver-cluster.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/cluster-manager/networkconnect-cluster.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/cluster-manager/routeadvertisements-cluster.md` | ⚠️ UNKNOWN CODE |

**FINDING**: 6 cluster manager docs may be handled in base_network_controller or are subcomponents

---

### OVN Controller Tier (Zone) (16 docs, ~12 code files)

| Code File | Doc File | Status |
|-----------|----------|--------|
| `go-controller/pkg/ovn/default_network_controller.go` | `docs/controllers/ovn-controller/default-network-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/controller/admin_network_policy/admin_network_policy_controller.go` | `docs/controllers/ovn-controller/adminnetworkpolicy-controller.md` | ✅ MAPPED |
| ??? | `docs/controllers/ovn-controller/egressfirewall-controller.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/ovn-controller/egressip-zone-controller.md` | ⚠️ UNKNOWN CODE |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_controller.go` | `docs/controllers/ovn-controller/networkqos-controller.md` | ✅ MAPPED |
| ??? | `docs/controllers/ovn-controller/egressservice-zone-controller.md` | ⚠️ UNKNOWN CODE |
| `go-controller/pkg/ovn/controller/services/services_controller.go` | `docs/controllers/ovn-controller/services-controller.md` | ✅ MAPPED |
| ??? | `docs/controllers/ovn-controller/networkpolicy-controller.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/ovn-controller/networkconnect-controller.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/ovn-controller/udnenabledsvc-controller.md` | ⚠️ UNKNOWN CODE |
| `go-controller/pkg/ovn/layer2_user_defined_network_controller.go` | `docs/controllers/ovn-controller/udn-layer2-network-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/layer3_user_defined_network_controller.go` | `docs/controllers/ovn-controller/udn-layer3-network-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/localnet_user_defined_network_controller.go` | `docs/controllers/ovn-controller/udn-localnet-network-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/controller/unidling/unidled_annotation_controller.go` | `docs/controllers/ovn-controller/unidling-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/controller/apbroute/master_controller.go` | `docs/controllers/ovn-controller/apbroute-master-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/base_network_controller.go` | ??? | ⚠️ UNKNOWN DOC |
| `go-controller/pkg/ovn/base_secondary_layer2_network_controller.go` | ??? | ⚠️ UNKNOWN DOC |

**FINDING**: Many documented controllers may be logical subcomponents handled in base_network_controller

---

### Node Tier (5 docs, 5 code files)

| Code File | Doc File | Status |
|-----------|----------|--------|
| `go-controller/pkg/node/default_node_network_controller.go` | `docs/controllers/node/default-node-network-controller.md` | ✅ MAPPED |
| `go-controller/pkg/node/user_defined_node_network_controller.go` | `docs/controllers/node/userdefinednode-network-controller.md` | ✅ MAPPED |
| `go-controller/pkg/ovn/controller/apbroute/node_controller.go` | `docs/controllers/node/apbroute-node-controller.md` | ✅ MAPPED |
| ??? | `docs/controllers/node/egressip-node-controller.md` | ⚠️ UNKNOWN CODE |
| ??? | `docs/controllers/node/egressservice-node-controller.md` | ⚠️ UNKNOWN CODE |

**FINDING**: EgressIP and EgressService node controllers may be subcomponents of default_node_network_controller

---

### Other Controllers (Found in Code, Not Categorized)

| Code File | Doc File | Status |
|-----------|----------|--------|
| `go-controller/pkg/controllers/node/node_controller.go` | ??? | ⚠️ NO DOC |
| `go-controller/pkg/metrics/ovnkube_controller.go` | ??? | ⚠️ NO DOC (Metrics only?) |
| `go-controller/pkg/networkmanager/nad_controller.go` | ??? | ⚠️ NO DOC |
| `go-controller/pkg/networkmanager/network_controller.go` | ??? | ⚠️ NO DOC |
| `go-controller/pkg/node/controllers/evpn/evpn_node_controller.go` | ??? | ⚠️ NO DOC |
| `go-controller/pkg/node/controllers/evpn/evpn_pod_controller.go` | ??? | ⚠️ NO DOC |
| `go-controller/pkg/ovn/controller/apbroute/external_controller.go` | ??? | ⚠️ NO DOC |

**FINDING**: 7 controller files found with NO documentation!

---

## Critical Findings

### Finding #1: 7 Undocumented Controllers
**Code files exist with NO documentation**:
1. `controllers/node/node_controller.go`
2. `metrics/ovnkube_controller.go` (may be metrics-only)
3. `networkmanager/nad_controller.go`
4. `networkmanager/network_controller.go`
5. `node/controllers/evpn/evpn_node_controller.go`
6. `node/controllers/evpn/evpn_pod_controller.go`
7. `ovn/controller/apbroute/external_controller.go`

**Impact**: CRITICAL - Missing controllers = missing ontology nodes

---

### Finding #2: Documentation May Use Logical Grouping
**Hypothesis**: Base controllers (base_network_controller) implement multiple logical features documented separately

**Example**: base_network_controller.go may implement:
- EgressIP logic (documented as egressip-zone-controller.md)
- EgressFirewall logic (documented as egressfirewall-controller.md)
- NetworkPolicy logic (documented as networkpolicy-controller.md)

**Validation Needed**: Read base_network_controller.go to understand scope

---

### Finding #3: EVPN Controllers Are New
**EVPN Controllers Found**:
- `evpn_node_controller.go`
- `evpn_pod_controller.go`

**Status**: NO documentation exists  
**Likely Reason**: EVPN feature added after April 2026 docs completion  
**Impact**: HIGH - New feature needs documentation

---

### Finding #4: Network Manager Controllers Missing
**Controllers Found**:
- `nad_controller.go` (NetworkAttachmentDefinition)
- `network_controller.go`

**Status**: NO documentation  
**Likely Reason**: Infrastructure controllers, not feature controllers  
**Impact**: MEDIUM - May not need user-facing docs but needed for ontology

---

## Next Steps

### Immediate (Week 1 - Day 1)
1. **Read base_network_controller.go** to understand scope
   - Does it implement multiple logical features?
   - How does it relate to documented controllers?

2. **Read networkmanager controllers**
   - What do nad_controller and network_controller do?
   - Are they infrastructure or feature controllers?

3. **Read EVPN controllers**
   - What is EVPN feature?
   - When was it added?
   - Does it need user documentation?

4. **Create documentation plan**
   - Which 7 undocumented controllers need docs?
   - Which documented controllers are actually subcomponents?
   - Update controller count: 30? 35+?

---

### Week 1 Revised Approach

**Original Plan**: Review 9 Cluster Manager controller docs  
**New Plan**: FIRST understand controller architecture, THEN review docs

**Day 1**: Controller architecture investigation
- Read base_network_controller.go
- Read networkmanager controllers
- Read EVPN controllers
- Create true controller map

**Day 2-5**: Review documented controllers against code
- Focus on cluster manager tier
- Validate code-to-doc mapping
- Update for drift

---

## Controller Count Status

**Original Claims**:
- Phase 2 completion: "26 controllers"
- Phase 6 ontology: "27 controllers" (found apbroute-zone)
- Phase 0 assessment: "29 controllers suspected"

**Phase 2R Reality** (so far):
- 30 documented controllers
- 25 *_controller.go files
- 7 undocumented code files
- **Estimated True Count**: 32-37 controllers (pending investigation)

**Status**: INVESTIGATION ONGOING

---

## Impact on Timeline

**Original Phase 2R**: 4 weeks for 29 controllers  
**Reality**: May need 5-6 weeks for 35+ controllers + create missing docs

**Options**:
1. Accelerate by parallelizing with Workflow (user has budget)
2. Defer EVPN/NetworkManager docs to Phase 7R
3. Document only critical controllers for ontology

**Recommendation**: Investigate Day 1, decide Day 2 based on findings

---

**Status**: Inventory Complete, Investigation Pending  
**Next**: Read base_network_controller.go to understand architecture  
**Date**: June 29, 2026
