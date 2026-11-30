# Phase 1R: Architecture & Foundation Fixes - Execution Plan

**Phase**: 1R of Revision  
**Duration**: 1 week (Weeks 3-4 of 30-week plan)  
**Status**: In Progress  
**Priority**: LOW (minimal fixes needed)

---

## Objectives

Fix minor architecture documentation issues identified in Phase 0 assessment. Scope is minimal - architecture documentation is in excellent state.

---

## Issues Identified in Phase 0

### Issue #1: Missing ovn_topology.svg Image
**File**: `docs/traffic-flows/ovn_kubernetes_traffic_flows.md:7`  
**Problem**: References `../../images/ovn_topology.svg` but file doesn't exist  
**Impact**: Visual reference missing for MicroShift OVN topology  
**Priority**: MEDIUM  
**Fix Options**:
1. Generate SVG from mermaid diagram in doc
2. Remove reference (doc has detailed text description)
3. Find original image in git history

**Recommended**: Option 2 (remove broken link) - Doc has comprehensive text description of topology

---

### Issue #2: TBD Placeholders in Architecture Index
**File**: `docs/architecture/index.md`  
**Problem**: 9 features marked as "(TBD)" in feature list  
**Features**:
1. Admin Network Policies (TBD)
2. Multicast (TBD)
3. EgressQoS (TBD)
4. EgressService (TBD)
5. User-Defined Networks (TBD)
6. Network Segmentation (TBD)
7. Multi-Homing (TBD)
8. Admin Policy Based Routes (TBD)
9. Route Advertisements (BGP) (TBD)

**Reality Check**:
- All 9 features ARE documented elsewhere (controllers, CRDs, flows)
- TBD placeholders are outdated (from Phase 1 - April 2026)
- Architecture index just needs to link to existing docs

**Impact**: Architecture index looks incomplete when features are actually documented  
**Priority**: MEDIUM  
**Fix**: Update with links to existing documentation

---

### Issue #3: NetworkAttachmentDefinition API Reference Missing
**File**: `docs/traffic-flows/advanced-flows/udn-traffic.md:612`  
**Problem**: References `../../https://github.com/k8snetworkplumbingwg/multus-cni/blob/master/docs/how-to-use.md` but doesn't exist  
**Impact**: UDN traffic flows have broken API reference  
**Priority**: HIGH (affects UDN documentation)  
**Fix Options**:
1. Create NAD API reference doc
2. Link to external Multus documentation (NAD is Multus CRD, not OVN-K specific)

**Recommended**: Option 2 (link to upstream) - NAD is external dependency

---

### Issue #4: RAFT Capitalization
**Original Report**: "1 RAFT capitalization diagram error"  
**Investigation**: RAFT is correctly capitalized (it's an acronym)  
**Status**: FALSE POSITIVE - No fix needed  
**Priority**: N/A

---

## Execution Tasks

### Task 1: Fix Missing Image Reference (30 min)
**File**: `docs/traffic-flows/ovn_kubernetes_traffic_flows.md`

**Action**: Remove broken image link or replace with mermaid diagram

**Current** (line 7):
```markdown
![OVN Topology](../../images/ovn_topology.svg)
```

**Option A - Remove**:
```markdown
## OVN Topology

The following describes the OVN network topology for the MicroShift deployment:
```

**Option B - Replace with Mermaid**:
```markdown
## OVN Topology

```mermaid
graph TB
    subgraph Physical["Physical Network"]
        ExtNet[External Network]
    end
    
    subgraph Host["Host (microshift-dev)"]
        brex[br-ex OVS Bridge]
        brint[br-int OVS Bridge]
        mp0[ovn-k8s-mp0<br/>Management Port]
    end
    
    subgraph OVN["OVN Logical Topology"]
        ext[ext_microshift-dev<br/>External Switch]
        gr[GR_microshift-dev<br/>Gateway Router]
        join[join<br/>Join Switch]
        cr[ovn_cluster_router<br/>Cluster Router]
        ns[microshift-dev<br/>Node Switch]
        pod1[pod-1<br/>10.42.0.12]
        pod2[pod-2<br/>10.42.0.13]
    end
    
    ExtNet --> brex
    brex --> ext
    ext --> gr
    gr --> join
    join --> cr
    cr --> ns
    ns --> pod1
    ns --> pod2
    mp0 --> cr
```
```

**Recommendation**: Option B (create inline mermaid diagram)

---

### Task 2: Update Architecture Index TBD Placeholders (1 hour)
**File**: `docs/architecture/index.md`

**Action**: Replace TBD placeholders with links to existing documentation

**Current** (example):
```markdown
- **Admin Network Policies** (TBD)
- **EgressQoS** (TBD)
- **User-Defined Networks** (TBD)
```

**Fixed**:
```markdown
- **Admin Network Policies** - Cluster-scoped policy enforcement ([Controller](../controllers/ovn-controller/adminnetworkpolicy-controller.md), [Flow](../traffic-flows/advanced-flows/adminnetworkpolicy.md), [API](../api-reference/crds/adminpolicybasedexternalroute.md))
- **EgressQoS** - DSCP marking for QoS ([Controller](../controllers/ovn-controller/networkqos-controller.md), [Flow](../traffic-flows/../../traffic-flows/egress-traffic/../../traffic-flows/egress-traffic/egressqos.md), [API](../api-reference/crds/../../traffic-flows/egress-traffic/egressqos.md))
- **User-Defined Networks** - Secondary networks ([Controller](../controllers/cluster-manager/userdefinednetwork-cluster.md), [Flow](../traffic-flows/advanced-flows/udn-traffic.md), [API](../api-reference/crds/userdefinednetwork.md))
```

**Apply to all 9 TBD placeholders**

---

### Task 3: Fix NAD API Reference Link (30 min)
**File**: `docs/traffic-flows/advanced-flows/udn-traffic.md`

**Action**: Replace broken internal link with external Multus documentation

**Current** (line ~612):
```markdown
[NetworkAttachmentDefinition](https://github.com/k8snetworkplumbingwg/multus-cni/blob/master/docs/how-to-use.md)
```

**Fixed**:
```markdown
[NetworkAttachmentDefinition](https://github.com/k8snetworkplumbingwg/network-attachment-definition-client/blob/master/README.md)
```

**Note**: NAD is a Multus CRD (k8s-networkplumbing-wg), not OVN-K specific. Linking to upstream is correct approach.

---

### Task 4: Validate Gateway Modes Documentation (1 hour)
**Files**: `docs/architecture/gateway-modes.md` (if exists)

**Action**: Verify gateway modes (Shared vs Local) are documented

**Check**:
1. Does gateway-modes.md exist?
2. Are both Shared and Local gateway modes documented?
3. Are diagrams accurate?
4. Is Interconnect Mode default mentioned?

**If missing**: Create gateway-modes.md based on Phase 1 completion summary

---

### Task 5: Check for Additional FIXME/TBD Markers (30 min)
**Scope**: All architecture docs

**Action**: Search and catalog remaining markers

```bash
grep -r "FIXME\|TBD\|TODO" docs/architecture/ --include="*.md"
```

**Fix**: Update or remove outdated markers

---

## Summary

### Effort Estimate
| Task | Effort | Priority |
|------|--------|----------|
| Fix missing image | 30 min | MEDIUM |
| Update 9 TBD placeholders | 1 hour | MEDIUM |
| Fix NAD link | 30 min | HIGH |
| Validate gateway modes | 1 hour | MEDIUM |
| Check FIXME markers | 30 min | LOW |
| **Total** | **3.5 hours** | - |

### Deliverables
- ✅ 0 broken links in architecture/traffic-flows
- ✅ 0 TBD placeholders in architecture index
- ✅ All features linked to documentation
- ✅ Gateway modes validated

### Success Criteria
- ✅ All broken links fixed
- ✅ Architecture index complete (no TBD)
- ✅ NAD reference links to upstream
- ✅ Gateway modes documented

---

## Integration with Critical Path

**Phase 1R Impact on Ontology Work**: MINIMAL

Phase 1R fixes are cosmetic/navigation improvements that don't affect:
- Controller relationships (documented in Phase 2)
- Traffic flows (fixed in Phase 4R)
- Ontology extraction (Phase 6R)

**Critical Path Remains**:
```
Phase 4R (Traffic Flows) → Phase 6R (Ontology) → Runtime KG → LLM Integration
```

Phase 1R is maintenance work that improves documentation quality but doesn't block ontology work.

---

## Next Steps

1. Execute Tasks 1-5 (estimate: 3.5 hours)
2. Run link checker to verify all fixes
3. Create Phase 1R completion report
4. Proceed to Phase 2R (Controller Review)

---

**Status**: Ready to Execute  
**Start Date**: June 29, 2026  
**Estimated Completion**: June 29, 2026 (same day)  
**Next Phase**: Phase 2R - Controller Documentation Review
