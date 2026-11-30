# Phase 2R Week 2 - Zone Controllers Part 1 - Execution Plan

**Week**: 2 of 4 (Phase 2R)
**Duration**: 1 week (5 days)
**Status**: In Progress
**Date**: June 30, 2026 (starting)

---

## Objectives

Systematically assess 8 zone controller documentation files for code drift, technical accuracy, and completeness. Validate all watches, creates, and reconciliation logic against current codebase (go-controller/pkg/ovn/).

---

## Scope: 8 Zone Controllers (Part 1)

### Controller List

1. **defaultnetwork-zone.md** - Default network zone controller
2. **adminnetworkpolicy-zone.md** - Admin Network Policy enforcement
3. **egressfirewall-zone.md** - Egress firewall ACL management
4. **egressip-zone.md** - EgressIP SNAT configuration
5. **egressqos-zone.md** - EgressQoS DSCP marking
6. **egressservice-zone.md** - EgressService load balancer backend selection
7. **multicast-zone.md** - Multicast group management
8. **userdefinednetwork-zone.md** - User-Defined Network zone management

---

## Assessment Methodology

### Per-Controller Checklist

For each controller, execute the following steps:

#### Step 1: Identify Source Code Files
```bash
# Find controller implementation
find go-controller/pkg/ovn -name "*<controller>*" -type f

# Identify main controller file
# Identify event handlers
# Identify reconciliation logic files
```

#### Step 2: Check Git History (Since April 17, 2026)
```bash
# Check commits to controller files
git log --since="2026-04-17" --oneline --no-merges -- go-controller/pkg/ovn/<controller>*.go

# Check commits to related files (if controller spans multiple files)
git log --since="2026-04-17" --oneline --no-merges -- go-controller/pkg/ovn/controller/<feature>/

# Analyze commit messages for functional changes vs cleanup
```

#### Step 3: Validate Watches
```bash
# Extract watches from code
grep -n "AddEventHandler\|Watch" go-controller/pkg/ovn/<controller>*.go

# Compare with documented watches in docs/controllers/ovn-controller/<controller>.md
# Look for:
# - New watches added
# - Watches removed
# - Watch filters changed
```

#### Step 4: Validate Creates/Updates
```bash
# Extract NBDB operations from code
grep -n "nbClient.Create\|nbClient.Update\|CreateOrUpdate" go-controller/pkg/ovn/<controller>*.go

# Compare with documented "Creates/Manages" section
# Look for:
# - New OVN resources created
# - Resources no longer created
# - Creation logic changed
```

#### Step 5: Check Reconciliation Logic
```bash
# Read reconciliation function
# Compare high-level flow with documented reconciliation logic
# Identify any new phases, error handling, or edge cases
```

#### Step 6: Verify Documentation Accuracy
- Read controller doc from start to finish
- Cross-check claims against current code
- Identify outdated sections
- Note missing features or deprecated features still documented

#### Step 7: Classify Drift Level
- **LOW**: Cleanup, refactoring, comments, minor bug fixes (<10 lines functional change)
- **MEDIUM**: New features, enhanced error handling, new watches (10-100 lines functional change)
- **HIGH**: Major refactoring, new reconciliation phases, architecture changes (>100 lines functional change)

#### Step 8: Document Findings
Create `WEEK2_<CONTROLLER>_DRIFT.md` with:
- Commit count and summary
- Drift level classification
- Specific changes requiring doc updates
- Recommended actions (update now vs defer)

---

## Quality Standards (Strict)

### Documentation Validation

**Watches Section**:
- ✅ Every watch in code must be in docs
- ✅ Every watch in docs must be in code
- ✅ Watch filters accurately described
- ✅ Event handlers correctly named

**Creates/Manages Section**:
- ✅ Every NBDB resource created in code must be documented
- ✅ Resource structure accurately described
- ✅ Example values match actual code
- ✅ Optional vs required fields correct

**Reconciliation Logic**:
- ✅ Steps match actual code flow
- ✅ Error handling cases covered
- ✅ Edge cases documented
- ✅ State machine accurate

**Code Examples**:
- ✅ Syntax valid
- ✅ Functions exist in current code
- ✅ API calls match current signature
- ✅ Variable names consistent with codebase

---

## Week 2 Schedule

### Day 1 (June 30) - Controllers 1-2
**Morning**:
- Create Week 2 execution plan ✅
- Assess defaultnetwork-zone.md (2 hours)

**Afternoon**:
- Assess adminnetworkpolicy-zone.md (1.5 hours)

**Expected Output**:
- 2 drift assessment reports
- Findings documented

---

### Day 2 (July 1) - Controllers 3-4
**Morning**:
- Assess egressfirewall-zone.md (1.5 hours)

**Afternoon**:
- Assess egressip-zone.md (2 hours)

**Expected Output**:
- 2 drift assessment reports
- 4/8 controllers assessed (50%)

---

### Day 3 (July 2) - Controllers 5-6
**Morning**:
- Assess egressqos-zone.md (1.5 hours)

**Afternoon**:
- Assess egressservice-zone.md (1.5 hours)

**Expected Output**:
- 2 drift assessment reports
- 6/8 controllers assessed (75%)

---

### Day 4 (July 3) - Controllers 7-8
**Morning**:
- Assess multicast-zone.md (1.5 hours)

**Afternoon**:
- Assess userdefinednetwork-zone.md (2 hours)

**Expected Output**:
- 2 drift assessment reports
- 8/8 controllers assessed (100%)

---

### Day 5 (July 4) - Consolidation & Fixes
**Morning**:
- Create WEEK2_SUMMARY.md
- Identify high-priority drift fixes
- Update cross-reference matrix

**Afternoon**:
- Apply critical fixes (if any HIGH drift found)
- OR proceed to Week 3 planning

**Expected Output**:
- Week 2 completion report
- Decision on immediate fixes vs deferred

---

## Drift Fix Strategy

### Immediate Fix Criteria
Fix during Week 2 if:
- ✅ Documented watch no longer exists (broken reference)
- ✅ Documented NBDB resource structure wrong (misleading)
- ✅ Reconciliation logic fundamentally changed (inaccurate)
- ✅ Code examples don't compile (broken)

### Defer to Phase 7R Criteria
Defer if:
- ⏳ New feature added but doc still accurate for existing features
- ⏳ Cleanup/refactoring that doesn't change behavior
- ⏳ Enhanced error handling (original error handling still documented)
- ⏳ Minor improvements (additional logging, metrics, comments)

---

## Success Criteria

### Week 2 Goals
- ✅ All 8 zone controllers assessed
- ✅ Drift level classified for each
- ✅ Findings documented in detail
- ✅ Critical fixes applied (if needed)
- ✅ Cross-reference validation complete

### Quality Metrics
- ✅ 100% watch coverage validated
- ✅ 100% creates coverage validated
- ✅ Reconciliation logic accuracy verified
- ✅ Code examples tested

### Documentation Deliverables
- ✅ 8 drift assessment reports (WEEK2_<CONTROLLER>_DRIFT.md)
- ✅ 1 summary report (WEEK2_SUMMARY.md)
- ✅ Updated controllers (if high drift found)
- ✅ Cross-reference matrix updated

---

## Integration with Phase 2R

### Week 1 Completion
- ✅ 9 Cluster Manager controllers assessed
- ✅ 5 new controllers documented (113,400 lines)
- ✅ 14/14 Week 1 controllers complete

### Week 2 Contribution
- Add 8 zone controller assessments
- Total assessed: 17 controllers (Cluster Manager + Zone Part 1)
- Remaining: Zone Part 2 (7) + Node (5) = 12 controllers

### Phase 2R Progress After Week 2
- ✅ Cluster Manager: 9/9 (100%)
- ✅ Zone Part 1: 8/8 (100%)
- ⏳ Zone Part 2: 0/7 (0%)
- ⏳ Node: 0/5 (0%)
- **Total**: 17/29 documented controllers (59%)

---

## Risk Register

### Risk #1: Zone Controllers Have Higher Drift Than Cluster Manager
**Probability**: MEDIUM (same timeframe, but zone tier may have more activity)
**Impact**: MEDIUM (more fixes needed, timeline extends)
**Mitigation**: Established deferral pattern from Week 1, can defer cosmetic fixes

### Risk #2: Complex Zone Controllers Take Longer to Assess
**Probability**: MEDIUM (defaultnetwork-zone, UDN-zone are complex)
**Impact**: LOW (schedule has buffer, can adjust daily allocation)
**Mitigation**: Start with complex controllers (defaultnetwork-zone Day 1)

### Risk #3: Code Examples in Docs Are Outdated
**Probability**: MEDIUM (2 months since docs written)
**Impact**: HIGH (broken examples reduce doc usability)
**Mitigation**: Test code examples as part of assessment, flag for immediate fix

---

## Cross-Reference Validation

### Week 2 Validation Scope

**Traffic Flow → Zone Controller Links**:
- Check traffic flow docs reference correct zone controllers
- Validate flow descriptions match controller reconciliation logic
- Example: ../../traffic-flows/egress-traffic/../../traffic-flows/egress-traffic/egressip-traffic.md → egressip-zone.md

**API Reference → Zone Controller Links**:
- Verify CRD docs link to correct controllers
- Example: crds/egressip.md → egressip-zone.md

**Architecture → Zone Controller Links**:
- Validate C4 diagrams show correct zone controllers
- Example: c4/components/zone-controller.md → all 15 zone controllers

---

## Tools & Commands Reference

### Git History
```bash
# Controller commits since April 17
git log --since="2026-04-17" --oneline --no-merges -- go-controller/pkg/ovn/<pattern>

# Show diff for specific commit
git show <commit-hash> --stat
git show <commit-hash> -- go-controller/pkg/ovn/<file>

# Find when file last modified
git log -1 --format="%ai" -- go-controller/pkg/ovn/<file>
```

### Code Analysis
```bash
# Find watches
grep -rn "AddEventHandler" go-controller/pkg/ovn/<controller>*.go

# Find creates
grep -rn "nbClient.Create\|CreateOrUpdate" go-controller/pkg/ovn/<controller>*.go

# Find reconciliation functions
grep -n "func.*Reconcile\|func.*sync" go-controller/pkg/ovn/<controller>*.go

# Count lines changed
git diff 6617c2a2c HEAD -- go-controller/pkg/ovn/<file> | grep -E "^\+" | wc -l
```

### Documentation Validation
```bash
# Check watch consistency
diff <(grep -A 20 "## Watches" docs/controllers/ovn-controller/<controller>.md | grep "^-") \
     <(grep "AddEventHandler" go-controller/pkg/ovn/<controller>*.go)

# Check broken links
find docs/controllers/ovn-controller -name "*.md" -exec grep -l "<controller>" {} \;
```

---

## Adherence to User Guidance

**"Keep being strict"**:
- ✅ Zero tolerance for undocumented watches/creates
- ✅ Every claim in docs verified against code
- ✅ No assumptions - read actual code, don't infer

**"Paying attention to the details"**:
- ✅ Check exact function signatures
- ✅ Validate struct field names
- ✅ Verify OVN resource naming conventions
- ✅ Test code examples for syntax errors

**"Consistent with the documentation"**:
- ✅ Follow Week 1 drift assessment format
- ✅ Use same terminology (watches, creates, reconciliation)
- ✅ Maintain 5-point quality rating system
- ✅ Keep LOW/MEDIUM/HIGH drift classification

---

**Status**: Week 2 Execution Plan Complete  
**Next**: Begin defaultnetwork-zone.md assessment  
**Approach**: Strict, detailed, consistent

---

**Document Version**: 1.0  
**Date**: June 30, 2026  
**Owner**: Phase 2R Documentation Team
