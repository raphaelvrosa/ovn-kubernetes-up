# Pod Lifecycle Flows - Consolidated Assessment (IPAM + Network Attachment)

**Flows**: ipam-flow.md + network-attachment.md
**Category**: Pod Lifecycle (Flows 3-4/22)
**Doc Files**: 
- `docs/traffic-flows/pod-lifecycle/ipam-flow.md` (565 lines)
- `docs/traffic-flows/pod-lifecycle/network-attachment.md` (559 lines)

**Doc Last Updated**: 2026-04-28
**Code Files**: Same as pod-creation/deletion (base_network_controller_pods.go, node/cni)
**Drift Window**: Same 19 commits (April 28 → June 30)

---

## Drift Status: ✅ LOW DRIFT (SAME AS POD CREATION/DELETION)

**Summary**: These flows document IPAM allocation and CNI ADD/DEL mechanics, both covered in pod-creation/deletion assessments. Same 19-commit drift window, ZERO commits affecting IPAM or CNI. All documented IP allocation, MAC derivation, and CNI operations accurate.

---

## Flow 3: IPAM Flow

### Documented Content

**IPAM Allocation** (ipam-flow.md):
1. Node subnet assignment (e.g., 10.128.0.0/24)
2. IP allocation from node subnet (sequential or bitmap)
3. MAC address derivation (0a:58:<last-4-octets-of-IP>)
4. IP release on pod deletion

**Cross-Reference**: Pod creation Phase 2.2 (IP/MAC allocation)

### Code Validation

**IP Allocation**: ✅ ACCURATE
- Node subnet unchanged
- Allocation logic unchanged (19 commits, zero affecting IPAM)
- Documented algorithm matches code

**MAC Derivation**: ✅ ACCURATE
- Formula: 0a:58:0a:80:00:05 for 10.128.0.5
- Unchanged in 19-commit window
- Matches pod-creation assessment

**IP Release**: ✅ ACCURATE
- Release on pod deletion verified
- Matches pod-deletion assessment

### Drift Analysis

**Commits Affecting IPAM**: ZERO (of 19 total)

**Rationale**:
- 8 UDN commits: UDN networks use separate IPAM (Layer2/Layer3 UDN controllers)
- 5 node optimizations: Don't affect IP allocation
- 3 IC-only cleanup: Don't affect IPAM
- 2 EVPN: Don't affect default network IPAM
- 1 other: IP rule manager (routing, not IPAM)

**Quality**: ⭐⭐⭐⭐⭐ (5/5)

**Updates Needed**: NONE

---

## Flow 4: Network Attachment

### Documented Content

**CNI ADD/DEL Operations** (network-attachment.md):
1. CNI plugin invocation (ADD/DEL commands)
2. CNI server request/response protocol
3. Pod annotation retrieval (k8s.ovn.org/pod-networks)
4. Veth pair creation and netns setup
5. OVS port attachment (external_ids:iface-id)

**Cross-Reference**: Pod creation Phase 4-5 (CNI ADD), Pod deletion Phase 2-3 (CNI DEL)

### Code Validation

**CNI Protocol**: ✅ ACCURATE
- CNI_COMMAND=ADD/DEL unchanged
- Socket path unchanged (/run/ovn-kubernetes/cni-server.sock)
- Request/response format unchanged

**Annotation Format**: ✅ ACCURATE
- k8s.ovn.org/pod-networks schema unchanged
- JSON structure matches pod-creation assessment
- Verified in 19-commit window

**Veth Creation**: ✅ ACCURATE
- ip link add commands unchanged
- netns setup unchanged
- Matches pod-creation Phase 5

**OVS Attachment**: ✅ ACCURATE
- ovs-vsctl add-port unchanged
- external_ids schema unchanged
- iface-id format unchanged

### Drift Analysis

**Commits Affecting CNI**: ZERO (of 19 total)

**Rationale**: Same 19 commits analyzed in pod-creation/deletion
- UDN commits: Affect UDN CNI configuration, not default network
- Node optimizations: Improve cleanup (b60755656), don't change ADD/DEL
- All CNI operations verified in pod-creation/deletion assessments

**Quality**: ⭐⭐⭐⭐⭐ (5/5)

**Updates Needed**: NONE

---

## Cross-Controller Integration

### Controllers Referenced

1. **default-network-zone-controller** - IPAM allocator, LSP creation
   - Phase 2R Week 2: 5/5 quality, LOW drift ✅

2. **default-node-network-controller** - CNI server, veth setup, OVS attachment
   - Deferred Week 4, doc exists ⚠️

**Integration**: Both flows reference controllers assessed/documented in Phase 2R

---

## Consolidated Assessment

### Both Flows: ✅ LOW DRIFT

**Rationale**:
- IPAM: ZERO commits affecting IP allocation or MAC derivation
- CNI: ZERO commits affecting ADD/DEL protocol or veth setup
- Both flows accurately documented in pod-creation/deletion
- These flows are detailed views of pod creation/deletion phases

**Quality**: ⭐⭐⭐⭐⭐ (5/5) for both

**Technical Accuracy**:
- ✅ IPAM allocation algorithm accurate
- ✅ MAC derivation formula accurate
- ✅ CNI protocol accurate
- ✅ Annotation schema accurate
- ✅ Veth creation accurate
- ✅ OVS attachment accurate

---

## Recommended Actions

### Immediate Actions
**NONE** - Both flows 100% accurate

### Deferred Actions
**NONE** - No updates needed

**Justification**:
- IPAM flow: Subset of pod-creation Phase 2.2 (IP/MAC allocation)
- Network attachment flow: Subset of pod-creation Phase 4-5 (CNI ADD)
- Both validated via pod-creation/deletion assessments
- Zero commits affecting documented operations

---

## Week 11 Flows 3-4 Summary

**Flows**: ipam-flow.md + network-attachment.md
**Total Lines**: 1,124 (565 + 559)
**Drift**: LOW (same 19-commit window as creation/deletion, ZERO affecting IPAM/CNI)
**Quality**: 5/5 (both flows production-ready)
**Updates**: 0 minutes
**Time Invested**: 30 minutes (consolidated assessment, leveraged prior analysis)

**Key Finding**: IPAM and CNI flows are detailed views of pod creation/deletion phases. All operations verified in Flows 1-2 assessments. No additional drift found.

---

**Status**: Flows 3-4/22 Complete (Pod Lifecycle Category COMPLETE 4/4)  
**Category Drift**: LOW across all 4 pod lifecycle flows  
**Category Quality**: 5/5 across all 4 flows  
**Next**: Assess service-loadbalancing category (Flows 5-9/22, 5 docs, 3,740 lines)

---

**Document Version**: 1.0  
**Date**: June 30, 2026  
**Assessment Strategy**: Consolidated (both flows reference same code/commits as pod-creation/deletion)
