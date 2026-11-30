# Phase 2R Week 3 - Zone Controllers Part 2 - Execution Plan

**Week**: 3 of 4 (Phase 2R)
**Duration**: 1 week (5 days)
**Status**: Starting
**Date**: June 30, 2026

---

## Objectives

Assess remaining 7 zone controller documentation files for code drift, technical accuracy, and completeness. Focus on UDN controllers (4) and remaining zone controllers (3).

---

## Scope: 7 Zone Controllers (Part 2)

### Controller List

1. **udn-layer2-network-controller.md** - Layer 2 User-Defined Networks (flat topology)
2. **udn-layer3-network-controller.md** - Layer 3 User-Defined Networks (routed topology)
3. **udn-localnet-network-controller.md** - Localnet UDN (physical network integration)
4. **udnenabledsvc-controller.md** - UDN-enabled Services
5. **networkpolicy-controller.md** - NetworkPolicy enforcement (Kubernetes native)
6. **services-controller.md** - Service load balancer management
7. **unidling-controller.md** - Service unidling for idle pods

---

## Assessment Methodology

Following Week 2's proven methodology:

### Per-Controller Checklist

#### Step 1: Identify Source Code Files
```bash
find go-controller/pkg/ovn -name "*<controller>*" -type f
```

#### Step 2: Check Git History (Since April 17, 2026)
```bash
git log --since="2026-04-17" --oneline --no-merges -- go-controller/pkg/ovn/<files>
```

#### Step 3: Validate Watches
```bash
grep -n "AddEventHandler\|Watch" <controller-files>
```

#### Step 4: Validate Creates/Updates
```bash
grep -n "nbClient.Create\|CreateOrUpdate" <controller-files>
```

#### Step 5: Check Reconciliation Logic
- Read reconciliation functions
- Compare with documented flow

#### Step 6: Verify Documentation Accuracy
- Cross-check all claims against current code
- Identify outdated sections

#### Step 7: Classify Drift Level
- **LOW**: Cleanup, refactoring, minor fixes (<10 lines functional)
- **MEDIUM**: New features, enhanced error handling (10-100 lines)
- **HIGH**: Major refactoring, architecture changes (>100 lines)

#### Step 8: Document Findings
Create `WEEK3_<CONTROLLER>_DRIFT.md`

---

## Quality Standards (Week 2 Proven)

### Strict Validation Checklist

**Watches Section**:
- ✅ Every watch in code must be in docs
- ✅ Every watch in docs must be in code
- ✅ Watch filters accurately described

**Creates/Manages Section**:
- ✅ Every NBDB resource created in code must be documented
- ✅ Resource structure accurately described

**Reconciliation Logic**:
- ✅ Steps match actual code flow
- ✅ Error handling cases covered

**Code Examples**:
- ✅ Syntax valid
- ✅ Functions exist in current code

---

## Week 3 Schedule

### Day 1 (June 30) - UDN Layer2 & Layer3

**Morning**:
- Create Week 3 execution plan ✅
- Assess udn-layer2-network-controller.md (2 hours)

**Afternoon**:
- Assess udn-layer3-network-controller.md (2 hours)

**Expected Output**:
- 2 drift assessment reports (UDN Layer2, Layer3)

---

### Day 2 (July 1) - UDN Localnet & UDNEnabledSvc

**Morning**:
- Assess udn-localnet-network-controller.md (1.5 hours)

**Afternoon**:
- Assess udnenabledsvc-controller.md (1.5 hours)

**Expected Output**:
- 2 drift assessment reports (Localnet, UDNEnabledSvc)
- 4/7 controllers assessed (57%)

---

### Day 3 (July 2) - NetworkPolicy & Services

**Morning**:
- Assess networkpolicy-controller.md (1.5 hours)

**Afternoon**:
- Assess services-controller.md (2 hours)

**Expected Output**:
- 2 drift assessment reports
- 6/7 controllers assessed (86%)

---

### Day 4 (July 3) - Unidling & Summary

**Morning**:
- Assess unidling-controller.md (1 hour)

**Afternoon**:
- Create WEEK3_SUMMARY.md
- Consolidate findings

**Expected Output**:
- 1 drift assessment report (Unidling)
- Week 3 completion report
- 7/7 controllers assessed (100%)

---

### Day 5 (July 4) - Planning & Transition

**Morning**:
- Review Week 3 findings
- Identify high-priority drift fixes (if any)

**Afternoon**:
- Plan Week 4 (Node Controllers + Cross-reference validation)
- Update Phase 2R progress tracking

**Expected Output**:
- Week 4 execution plan
- Phase 2R mid-point review

---

## Expected Drift Patterns (Based on Week 2)

### Pattern 1: IC-Only Cleanup (Expected 70-80%)
- Central mode branch removal
- Interconnect-only assumptions

### Pattern 2: Rate Limiter Upgrade (Expected 10-20%)
- Exponential backoff adoption
- Centralized DefaultRateLimiter[T]()

### Pattern 3: UDN-Specific Enhancements (Expected 10-20%)
- Dynamic UDN filtering (grace periods)
- Network transitions
- CNC connectivity tracking

### Pattern 4: Test Additions (Expected 10-20%)
- Coverage improvements
- No production code changes

---

## UDN Controllers - Special Considerations

### UDN Architecture Background

**UDN Types**:
- **Layer2**: Flat network (single switch, no routing)
- **Layer3**: Routed network (per-node switches, cluster router)
- **Localnet**: Physical network integration (external connectivity)

**Shared Components**:
- NAD (NetworkAttachmentDefinition) reconciliation
- Network filtering (dynamic UDN)
- ID allocation (network IDs, subnet allocation)

**Expected Complexity**:
- UDN controllers are newer (added 2025-2026)
- May have more recent changes than older controllers
- Cross-controller coordination (NAD → Network → Layer2/3/Localnet)

---

## Success Criteria

### Week 3 Goals
- ✅ All 7 zone controllers assessed
- ✅ Drift level classified for each
- ✅ Findings documented in detail
- ✅ Critical fixes applied (if needed)
- ✅ Quality ratings assigned

### Quality Metrics
- ✅ 100% watch coverage validated
- ✅ 100% creates coverage validated
- ✅ Reconciliation logic accuracy verified
- ✅ Code examples tested

### Documentation Deliverables
- ✅ 7 drift assessment reports
- ✅ 1 summary report (WEEK3_SUMMARY.md)
- ✅ Updated controllers (if high drift found)

---

## Integration with Phase 2R

### Week 2 Completion
- ✅ 5 Zone Part 1 controllers assessed
- ✅ 2 gaps identified (EgressQoS, Multicast)
- ✅ 1 scope clarification (UDN = 4 controllers)

### Week 3 Contribution
- Add 7 Zone Part 2 controller assessments
- Total assessed: 21 controllers (9 CM + 5 Zone Part 1 + 7 Zone Part 2)
- Remaining: Node controllers (5)

### Phase 2R Progress After Week 3
- ✅ Cluster Manager: 9/9 (100%)
- ✅ Zone Part 1: 5/5 (100%)
- ✅ Zone Part 2: 7/7 (100%) ← Week 3 target
- ⏳ Node: 0/5 (0%)
- **Total**: 21/31 documented controllers (68%)

---

## Risk Register

### Risk #1: UDN Controllers More Complex Than Week 2
**Probability**: MEDIUM
**Impact**: MEDIUM (assessments take longer)
**Mitigation**: Allocated 2 hours per UDN controller (vs 1.5h for simpler controllers)

### Risk #2: UDN Cross-Controller Dependencies
**Probability**: MEDIUM
**Impact**: LOW (dependencies complicate assessment)
**Mitigation**: Assess in order (Layer2 → Layer3 → Localnet → UDNEnabledSvc) to understand progression

### Risk #3: Recent UDN Changes (2025-2026 feature)
**Probability**: MEDIUM
**Impact**: MEDIUM (more drift expected)
**Mitigation**: Expect LOW-MEDIUM drift vs Week 2's ZERO-LOW drift

### Risk #4: Services Controller Complexity
**Probability**: HIGH
**Impact**: MEDIUM (services controller is large, 2000+ lines)
**Mitigation**: Allocated 2 hours (longest assessment in Week 3)

---

## Cross-Reference Validation Preview

**Week 4 Task**: Validate cross-references discovered during Week 3

**Examples**:
- UDN Layer2 doc → Network controller (NAD reconciliation)
- UDN Layer3 doc → Default network controller (cluster router)
- Services doc → UDN controllers (UDN service integration)
- NetworkPolicy doc → AdminNetworkPolicy doc (ACL priority comparison)

**Action**: Note cross-references during Week 3 for validation in Week 4

---

## Tools & Commands Reference

### Git History
```bash
# Controller commits since April 17
git log --since="2026-04-17" --oneline --no-merges -- go-controller/pkg/ovn/<pattern>

# Show commit details
git show <commit-hash> --stat
```

### Code Analysis
```bash
# Find watches
grep -rn "AddEventHandler" go-controller/pkg/ovn/<files>

# Find creates
grep -rn "CreateOrUpdate" go-controller/pkg/ovn/<files>

# Find reconciliation functions
grep -n "func.*sync\|func.*reconcile" go-controller/pkg/ovn/<files>
```

### UDN-Specific
```bash
# Find UDN source files
find go-controller/pkg/ovn -path "*udn*" -name "*.go" | grep -v test

# Check Network controller (meta-controller)
ls go-controller/pkg/ovn/controller/networkmanager/
```

---

## Adherence to User Guidance

**"Keep being strict"**:
- ✅ Zero tolerance for undocumented watches/creates
- ✅ Every claim verified against code
- ✅ No assumptions

**"Paying attention to the details"**:
- ✅ Check exact function signatures
- ✅ Validate struct field names
- ✅ Verify OVN resource naming conventions

**"Consistent with the documentation"**:
- ✅ Follow Week 2 drift assessment format
- ✅ Use same terminology
- ✅ Maintain 5-point quality rating system
- ✅ Keep LOW/MEDIUM/HIGH drift classification

---

## Week 2 Lessons Applied

### What to Continue
1. ✅ Strict validation (verify every claim via code)
2. ✅ Pattern recognition (IC-only cleanup, rate limiter)
3. ✅ Detailed reports (2,500 word assessments)
4. ✅ Quality rating (5-point scale)

### What to Improve
1. ✅ Pre-validate file existence (avoid gaps)
2. ✅ Check controller structure (standalone vs embedded)
3. ✅ Verify controller count before planning

### Week 3 Improvements
- ✅ UDN controllers pre-validated (4 separate docs confirmed)
- ✅ Services controller complexity noted (allocated 2 hours)
- ✅ NetworkPolicy/Unidling controllers confirmed standalone

---

**Status**: Week 3 Execution Plan Complete  
**Next**: Begin udn-layer2-network-controller.md assessment  
**Approach**: Strict, detailed, consistent (Week 2 methodology)

---

**Document Version**: 1.0  
**Date**: June 30, 2026  
**Owner**: Phase 2R Documentation Team
