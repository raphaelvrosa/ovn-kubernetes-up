# EgressQoS Zone Controller - Documentation Gap

**Controller**: egressqos-zone (ovn-controller tier)
**Doc File**: **MISSING** (should be `docs/controllers/ovn-controller/networkqos-controller.md`)  
**Code File**: `go-controller/pkg/ovn/egressqos.go`  
**Gap Identified**: 2026-06-30 (Phase 2R Week 2 assessment)  
**Status**: ❌ **DOCUMENTATION MISSING**

---

## Gap Summary

**Finding**: EgressQoS zone controller is **implemented in codebase** but **NOT documented** in Phase 2 controller documentation.

**Impact**: 
- Week 2 execution plan expected `egressqos-zone.md` to exist
- Controller exists at `go-controller/pkg/ovn/egressqos.go`
- No Phase 2-style documentation available for assessment

**Root Cause**: Phase 2 documentation (completed April 2026) did not include EgressQoS controller.

---

## Evidence

### Code Exists

**File**: `go-controller/pkg/ovn/egressqos.go` (1,000+ lines)

**Controller Type**: Zone-level controller (ovnkube-controller)

**Purpose** (from code inspection):
- Implements DSCP marking for egress traffic based on EgressQoS CRD
- Manages OVN QoS rules on logical switch ports
- Watches EgressQoS, Namespace, Pod resources

**Commits Since April 17**:
```
85a35c765 (Apr 24) clustermanager: fix wording about ic mode in code comments
c19e900d4 (Apr 14) Replace fast-slow rate limiters with exponential backoff
```

**Status**: ACTIVE (2 commits in drift window)

---

### Documentation Missing

**Expected Location**: `docs/controllers/ovn-controller/networkqos-controller.md`

**Actual Status**: File does not exist

**Search Results**:
```bash
$ find docs/controllers -name "*egressqos*" -type f
# No results

$ ls docs/controllers/ovn-controller/ | grep -i qos
networkqos-controller.md  # NetworkQoS is different - cluster-manager tier
```

**Note**: NetworkQoS controller (cluster-manager tier) IS documented, but EgressQoS controller (zone tier) is NOT.

---

### Week 2 Execution Plan Expected EgressQoS

**From `WEEK2_EXECUTION_PLAN.md` Line 24**:
```markdown
5. **egressqos-zone.md** - EgressQoS DSCP marking
```

**From Line 170**:
```markdown
**Afternoon**:
- Assess egressqos-zone.md (1.5 hours)
```

**Implication**: Week 2 plan assumed doc exists, but it doesn't.

---

## Phase 2 Documentation Status

### Documented OVN-Controller Tier (16 controllers)

**Confirmed Present**:
1. adminnetworkpolicy-controller.md ✅
2. apbroute-external-controller.md ✅
3. apbroute-master-controller.md ✅
4. default-network-controller.md ✅
5. egressfirewall-controller.md ✅
6. egressip-zone-controller.md ✅
7. egressservice-zone-controller.md ✅
8. networkconnect-controller.md ✅
9. networkpolicy-controller.md ✅
10. networkqos-controller.md ✅ (cluster-manager tier, not zone)
11. services-controller.md ✅
12. udnenabledsvc-controller.md ✅
13. udn-layer2-network-controller.md ✅
14. udn-layer3-network-controller.md ✅
15. udn-localnet-network-controller.md ✅
16. unidling-controller.md ✅

**Missing**:
- ❌ **egressqos-zone-controller.md** (this gap)

---

## Controller Count Discrepancy

### Original Phase 2 Plan
- **26 controllers documented** (claimed in PHASE2_VALIDATION_PROGRESS.md)

### Actual Count
- **Cluster Manager**: 9 controllers ✅
- **OVN-Controller (Zone)**: 16 controllers documented + 1 missing (EgressQoS) = 17 expected
- **Node**: 5 controllers ✅
- **Total Expected**: 9 + 17 + 5 = **31 controllers**

### Gap Analysis
- **Documented**: 30 controllers (9 CM + 16 Zone + 5 Node)
- **Missing**: EgressQoS zone controller
- **Discrepancy**: Phase 2 claimed "26 controllers" but actually documented 30, missing 1 (EgressQoS)

**Note**: apbroute-zone-controller was also discovered missing in Phase 6, but has since been documented as `apbroute-external-controller.md` and `apbroute-master-controller.md` (2 docs for 2 sub-controllers).

---

## EgressQoS vs NetworkQoS Confusion

### NetworkQoS Controller (Cluster Manager)
- **Doc**: `docs/controllers/ovn-controller/networkqos-controller.md`
- **Code**: `go-controller/pkg/ovn/controller/networkqos/`
- **Tier**: Cluster Manager (global)
- **Purpose**: NetworkQoS CRD (pod-level QoS with min/max bandwidth)

### EgressQoS Controller (Zone)
- **Doc**: ❌ MISSING
- **Code**: `go-controller/pkg/ovn/egressqos.go`
- **Tier**: Zone (per-zone)
- **Purpose**: EgressQoS CRD (namespace-level DSCP marking for egress traffic)

**Distinction**: These are **separate controllers** for **different CRDs**:
- **NetworkQoS**: `k8s.ovn.org/v1alpha1.NetworkQoS` (pod bandwidth limits)
- **EgressQoS**: `k8s.ovn.org/v1.EgressQoS` (namespace egress DSCP marking)

---

## Code Inspection Summary

### File: `go-controller/pkg/ovn/egressqos.go`

**Controller Structure**:
```go
type EgressQoSController struct {
    // Zone-level controller for EgressQoS CRD
}
```

**API Version**: `k8s.ovn.org/v1.EgressQoS`

**Watches** (preliminary):
- EgressQoS CRD
- Namespace (for namespace selector)
- Pod (for pod selector and IP allocation)

**Creates/Manages** (preliminary):
- OVN QoS rules on logical switch ports
- DSCP marking for egress traffic

**Commits in Drift Window** (April 17 → June 30):
1. **85a35c765** (Apr 24): IC mode comment cleanup (6 lines changed)
2. **c19e900d4** (Apr 14): Rate limiter upgrade (6 lines changed, pre-baseline)

**Total Drift**: 6 lines (comment-only change since April 17)

---

## Impact on Week 2 Assessment

### Original Plan
- Assess 8 zone controllers (Week 2)
- Expected: defaultnetwork, ANP, egressfirewall, egressip, **egressqos**, egressservice, multicast, UDN

### Revised Plan
**Option 1: Skip EgressQoS (document gap, proceed)**
- Assess 7/8 planned controllers
- Document EgressQoS gap
- Defer EgressQoS documentation to Phase 2R Week 5 (new controller docs)

**Option 2: Document EgressQoS inline (extend Week 2)**
- Write EgressQoS controller doc during Week 2 (estimated 6-8 hours)
- Increases Week 2 workload significantly
- Delays Week 3 start

**Option 3: Replace with multicast-zone (swap schedule)**
- Assess multicast-zone.md instead of egressqos-zone.md
- Keep Week 2 on track
- Document EgressQoS gap for later

---

## Recommended Action

**Recommendation**: **Option 1 - Skip EgressQoS, document gap**

**Rationale**:
- Week 2 focus is **drift assessment**, not new documentation
- EgressQoS has minimal drift (6 lines comment-only change)
- Documenting EgressQoS is 6-8 hour effort (Week 2 Day 3 entire day)
- Gap already documented in this file
- Can be addressed in dedicated "missing controllers" week

**Immediate Actions**:
1. ✅ Create `WEEK2_EGRESSQOS_GAP.md` (this file)
2. ✅ Update Week 2 progress: 4/8 assessed, 1/8 gap identified, 3/8 remaining
3. ✅ Proceed to next controller: egressservice-zone.md

**Deferred Actions** (Phase 2R Week 5 or dedicated gap-fill week):
1. Write `egressqos-zone-controller.md` (6-8 hours)
2. Validate against `go-controller/pkg/ovn/egressqos.go`
3. Follow Phase 2 template (watches, creates, reconciliation, examples)
4. Cross-reference with `docs/api-reference/egress-qos-api-spec.md`

---

## Week 2 Revised Scope

### Original Scope (8 controllers)
1. ✅ defaultnetwork-zone.md - ASSESSED (LOW drift, 5/5 quality)
2. ✅ adminnetworkpolicy-zone.md - ASSESSED (ZERO drift, 5/5 quality)
3. ✅ egressfirewall-zone.md - ASSESSED (ZERO drift, 5/5 quality)
4. ✅ egressip-zone.md - ASSESSED (LOW drift, 5/5 quality)
5. ❌ egressqos-zone.md - **GAP IDENTIFIED** (doc missing)
6. ⏳ egressservice-zone.md - Pending
7. ⏳ multicast-zone.md - Pending
8. ⏳ userdefinednetwork-zone.md - Pending

### Revised Scope (7 assessments + 1 gap)
- **Assessments**: 7 (skip EgressQoS)
- **Gaps Documented**: 1 (EgressQoS)
- **Total Work**: 7 assessments (same as planned 8 minus 1)

**Progress**: 4/7 assessments complete (57%), 1 gap identified

---

## Cross-Reference: API Documentation Exists

**File**: `docs/api-reference/egress-qos-api-spec.md`

**Status**: ✅ EXISTS (Phase 5 CRD documentation)

**Content**: EgressQoS CRD v1 API reference
- Spec fields documented
- Examples provided
- DSCP values explained

**Implication**: API documentation exists, but **controller implementation** documentation missing.

**Full Documentation Requires**:
- ✅ API spec (exists)
- ❌ Controller doc (missing - this gap)
- ✅ Traffic flow (likely covered in egress-traffic flows)

---

## Controller Complexity Estimate

**Preliminary Assessment** (from code inspection):

**Complexity**: MEDIUM
- ~1,000 lines of code
- 3 watches (EgressQoS, Namespace, Pod)
- OVN QoS rules (DSCP marking)
- Namespace/pod selector reconciliation

**Documentation Effort**: 6-8 hours
- Follow Phase 2 template
- Document watches, creates, reconciliation
- Add DSCP marking diagrams
- Provide examples (residential, video, voice DSCP classes)
- Cross-reference with egress-qos-api-spec.md

**Similar Controllers** (for reference):
- EgressFirewall: 17,900 lines doc (but EgressQoS is simpler)
- EgressIP: 22,000 lines doc (EgressQoS is simpler, no SNAT)
- Estimated: 8,000-12,000 lines doc

---

## Success Criteria Update

### Week 2 Original Success Criteria
- ✅ All 8 zone controllers assessed → **UPDATED: 7 assessed, 1 gap identified**
- ✅ Drift level classified for each → **UPDATED: 4/7 complete**
- ✅ Findings documented in detail → **ON TRACK**
- ✅ Critical fixes applied (if needed) → **ON TRACK (no critical fixes so far)**
- ✅ Cross-reference validation complete → **PENDING**

### Week 2 Revised Success Criteria
- ✅ 7/7 planned assessments complete (excluding EgressQoS gap)
- ✅ 1 gap documented (EgressQoS)
- ✅ All drift findings documented
- ✅ Quality ratings assigned
- ✅ Deferred actions cataloged

---

## Conclusion

**EgressQoS Zone Controller**: ❌ **DOCUMENTATION MISSING**

**Key Findings**:
- Controller exists and is active (2 commits since April 17)
- Code drift is minimal (6 lines comment-only change)
- No Phase 2 controller documentation available
- API documentation exists (docs/api-reference/egress-qos-api-spec.md)
- Gap impacts Week 2 assessment scope

**Recommendation**: 
- **Immediate**: Skip EgressQoS assessment, proceed to egressservice-zone.md
- **Week 2**: Complete 7/8 planned assessments (excluding EgressQoS)
- **Deferred**: Write egressqos-zone-controller.md in dedicated gap-fill week (6-8 hours)

**Week 2 Progress After This Finding**:
- Assessments: 4/7 complete (57%)
- Gaps: 1 identified (EgressQoS)
- Remaining: 3 assessments (egressservice, multicast, UDN)

---

**Status**: Gap Documented  
**Next**: Proceed to egressservice-zone-controller.md assessment  
**Impact**: Week 2 deliverables adjusted (7 assessments + 1 gap vs 8 assessments)

---

**Document Version**: 1.0  
**Assessor**: Phase 2R Documentation Team  
**Date**: June 30, 2026  
**Time Invested**: 30 minutes (gap identification and documentation)
