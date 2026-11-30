# Phase 2R: Controller Documentation Review - Execution Plan

**Phase**: 2R of 11  
**Duration**: 4 weeks (Weeks 5-8 of 30-week plan)  
**Status**: In Progress  
**Priority**: HIGH (Critical for ontology work)

---

## Objectives

Validate all 29 controller documents for code accuracy, update for drift since April 2026, ensure controller relationships are correctly documented for Phase 6R ontology enhancement.

---

## Why This Phase is Critical

**For Ontology Work (Phase 6R)**:
1. Controller relationships define ontology structure
2. Watch/Create operations are extracted into RDF triples
3. Missing controller = missing relationships in knowledge graph
4. Inaccurate code = inaccurate ontology = broken Runtime KG

**Code Drift Risk**:
- Docs written: April 2026
- Current date: June 2026
- Drift window: **2 months** of development
- Risk: reconciliation logic changes, new watches/creates, API changes

---

## Scope: 29 Controllers (Not 26)

**Discovery**: Phase 0 found 29 controllers, not 26 as documented
- Phase 2 original completion claimed 26 controllers
- Phase 6 ontology work discovered `apbroute-zone-controller` (27th)
- Phase 0 assessment found 2 more potential controllers

**Must Investigate**:
1. Confirm actual controller count in go-controller/
2. Document missing controllers if found
3. Update ontology with all controllers for Phase 6R

---

## 4-Week Execution Plan

### Week 1 (Week 5): Cluster Manager Controllers
**Duration**: 1 week  
**Controllers**: 9 docs  
**Priority**: HIGH

**Controllers to Review**:
1. defaultnetwork-cluster.md
2. zone-cluster.md
3. egressip-cluster.md
4. userdefinednetwork-cluster.md
5. egressservice-cluster.md
6. endpointslicemirror-cluster.md
7. dns-cluster.md
8. networkconnect-cluster.md
9. routeadvertisements-cluster.md

**Tasks per Controller**:
1. Read current doc
2. Read current go-controller code (pkg/clustermanager/<controller>_controller.go)
3. Validate reconciliation logic matches doc
4. Check watches (informer.AddEventHandler calls)
5. Check creates/updates (nbClient.Create/Update calls)
6. Validate NBDB operations (LogicalRouter, LoadBalancer, etc.)
7. Update code examples if drift found
8. Fix broken cross-references
9. Update troubleshooting scenarios

**Deliverables**:
- 9 validated controller docs
- Code drift report for Week 1
- List of updated watches/creates for ontology

---

### Week 2 (Week 6): Zone Controllers (Part 1)
**Duration**: 1 week  
**Controllers**: 8 docs  
**Priority**: HIGH

**Controllers to Review**:
1. defaultnetwork-zone.md
2. adminnetworkpolicy-zone.md
3. egressfirewall-zone.md
4. egressip-zone.md
5. egressqos-zone.md
6. egressservice-zone.md
7. multicast-zone.md
8. userdefinednetwork-zone.md

**Tasks**: Same as Week 1, focus on NBDB/SBDB interactions

**Deliverables**:
- 8 validated controller docs
- Code drift report for Week 2

---

### Week 3 (Week 7): Zone Controllers (Part 2) + Node Controllers
**Duration**: 1 week  
**Controllers**: 12 docs  
**Priority**: HIGH

**Zone Controllers** (7 docs):
1. networksegmentation-zone.md
2. dns-zone.md
3. dnsnameresolver-zone.md
4. endpointslicemirror-zone.md
5. zone-interconnect-zone.md
6. apbroute-zone.md (May need to be created if missing)
7. routeadvertisements-zone.md

**Node Controllers** (5 docs):
1. gateway-node.md
2. pod-node.md
3. services-node.md
4. egressqos-node.md
5. adminnetworkpolicy-node.md

**Tasks**: Same as Week 1, validate OVS bridge operations for node controllers

**Deliverables**:
- 12 validated controller docs
- apbroute-zone.md created if missing
- Code drift report for Week 3

---

### Week 4 (Week 8): Cross-Reference Validation + Missing Controllers
**Duration**: 1 week  
**Scope**: Investigation + final validation  
**Priority**: CRITICAL

**Task 1: Controller Count Verification (1 day)**
- Search go-controller/ for all *_controller.go files
- Compare against 29 documented controllers
- Investigate any discrepancies
- Document findings

**Task 2: apbroute-zone-controller Investigation (1 day)**
- Check if docs/controllers/zone-controller/apbroute-zone.md exists
- If missing, create full controller documentation
- Validate against go-controller/pkg/zonecontroller/apbroute_zone_controller.go
- Add to ontology backlog for Phase 6R

**Task 3: Cross-Reference Validation (2 days)**
- Validate all traffic flow → controller links
- Validate all API reference → controller links
- Validate all architecture → controller links
- Fix broken cross-references
- Create cross-reference matrix

**Task 4: Relationship Documentation (1 day)**
- Document controller dependencies (which controllers depend on others)
- Document NBDB/SBDB object ownership (which controller creates which resources)
- Document watch→reconcile flows for ontology
- Create relationship map for Phase 6R

**Deliverables**:
- Confirmed controller count (29 or higher)
- apbroute-zone.md created if missing
- Cross-reference matrix (all links validated)
- Controller relationship map (for ontology)
- PHASE2R_COMPLETE.md summary

---

## Validation Checklist (Per Controller)

### Code Accuracy
- [ ] Reconciliation logic matches current code
- [ ] All watches (informer.AddEventHandler) documented
- [ ] All creates/updates (nbClient/sbClient calls) documented
- [ ] NBDB/SBDB operations match current schema
- [ ] Error handling scenarios accurate
- [ ] Metrics and observability current

### Documentation Quality
- [ ] Code examples compile and run
- [ ] Cross-references valid (no broken links)
- [ ] Troubleshooting scenarios tested
- [ ] Mermaid diagrams render correctly
- [ ] OVN command outputs current (OVN 26.03)

### Ontology Preparation
- [ ] All watches cataloged for extraction
- [ ] All creates cataloged for extraction
- [ ] Controller relationships documented
- [ ] NBDB/SBDB object ownership clear

---

## Code Drift Detection Strategy

### Automated Checks
1. **Controller File Modification Dates**
   ```bash
   find go-controller/pkg -name "*_controller.go" -printf "%T+ %p\n" | sort -r
   ```
   - If modified after April 17, 2026 → HIGH RISK of drift

2. **Watch/Create Count Comparison**
   ```bash
   grep -c "AddEventHandler" go-controller/pkg/clustermanager/egressip_controller.go
   grep -c "nbClient.Create" go-controller/pkg/clustermanager/egressip_controller.go
   ```
   - Compare against documented counts in docs

3. **NBDB Schema Changes**
   ```bash
   git log --since="2026-04-17" --oneline -- go-controller/pkg/ovn/
   ```
   - Check for NBDB/SBDB model changes

### Manual Review
- Read reconciliation logic in code vs doc narrative
- Check for new edge cases or error paths
- Validate timing/performance metrics
- Test troubleshooting procedures

---

## Known Issues to Address (from Phase 0)

### Issue #1: apbroute-zone-controller Missing Doc
**Status**: Phase 6 found it in code, no Phase 2 doc exists  
**Action**: Week 4 - Create full documentation  
**Priority**: CRITICAL (blocks ontology)

### Issue #2: Controller Count Discrepancy
**Status**: Phase 2 claimed 26, Phase 6 found 27, Phase 0 suspects 29  
**Action**: Week 4 - Systematic inventory  
**Priority**: CRITICAL (affects ontology coverage)

### Issue #3: Code Reference Validator Warnings
**Status**: 81 warnings in Phase 0  
**Action**: Weeks 1-3 - Fix during controller review  
**Priority**: HIGH (affects code example accuracy)

### Issue #4: Broken Controller Cross-References
**Status**: Unknown extent (not measured in Phase 0)  
**Action**: Week 4 - Cross-reference validation  
**Priority**: MEDIUM (affects navigation)

---

## Success Criteria

### Technical Accuracy
- ✅ 100% code-to-doc match (reconciliation logic)
- ✅ 100% watch/create accuracy (all extracted)
- ✅ 100% NBDB/SBDB operation accuracy
- ✅ 0 code example compilation errors
- ✅ All troubleshooting scenarios validated

### Documentation Quality
- ✅ 0 broken internal links in controller docs
- ✅ All Mermaid diagrams rendering
- ✅ All code examples tested
- ✅ Consistent documentation style

### Ontology Preparation
- ✅ All 29 controllers documented
- ✅ All watches cataloged
- ✅ All creates cataloged
- ✅ Controller relationship map created
- ✅ Ready for Phase 6R ontology work

---

## Integration with Critical Path

**Phase 2R Impact on Ontology**: HIGH

Phase 2R validates controller relationships that become ontology triples:
```
Controller watches Resource → ovnk:watches relationship
Controller creates NBDB object → ovnk:creates relationship
Controller depends on Controller → ovnk:dependsOn relationship
```

**Without Phase 2R**:
- Missing controllers = missing ontology nodes
- Inaccurate watches = incorrect relationships
- Unknown dependencies = broken knowledge graph

**After Phase 2R**:
- ✅ Complete controller inventory for ontology
- ✅ Accurate watch/create operations for extraction
- ✅ Documented relationships for Runtime KG

---

## Deliverables

### Documentation Updates
- 29 controller docs validated and updated
- apbroute-zone.md created (if missing)
- Code examples updated for current APIs

### Analysis Reports
- PHASE2R_WEEK1_DRIFT_REPORT.md (Cluster Manager)
- PHASE2R_WEEK2_DRIFT_REPORT.md (Zone Part 1)
- PHASE2R_WEEK3_DRIFT_REPORT.md (Zone Part 2 + Node)
- PHASE2R_WEEK4_VALIDATION_REPORT.md (Cross-references)
- PHASE2R_COMPLETE.md (Final summary)

### Ontology Artifacts
- controller-relationships.md (dependency map)
- controller-watches.csv (for ontology extraction)
- controller-creates.csv (for ontology extraction)
- nbdb-ownership.md (which controller owns which NBDB objects)

---

## Next Steps

### Immediate: Start Week 1 (Cluster Manager)
**Controllers**: 9 docs  
**Approach**: Sequential validation, one controller at a time  
**Tool**: Code reference validator + manual review

**Week 1 Controller Order** (by dependency):
1. defaultnetwork-cluster (foundational)
2. zone-cluster (depends on defaultnetwork)
3. egressip-cluster
4. userdefinednetwork-cluster
5. egressservice-cluster
6. endpointslicemirror-cluster
7. dns-cluster
8. networkconnect-cluster
9. routeadvertisements-cluster

---

## Risk Register

### Risk 1: Significant Code Drift
**Probability**: MEDIUM (2 months since docs)  
**Impact**: HIGH (ontology accuracy)  
**Mitigation**: Automated drift detection first, prioritize high-drift controllers

### Risk 2: More Than 29 Controllers Exist
**Probability**: LOW  
**Impact**: HIGH (missing ontology nodes)  
**Mitigation**: Systematic inventory in Week 4

### Risk 3: NBDB Schema Changes
**Probability**: MEDIUM (OVN 26.03 update recent)  
**Impact**: HIGH (NBDB operation accuracy)  
**Mitigation**: Check git log for NBDB model changes first

### Risk 4: Broken Cross-References
**Probability**: MEDIUM  
**Impact**: MEDIUM (navigation quality)  
**Mitigation**: Automated link checker + manual validation

---

**Phase 2R Status**: Ready to Execute  
**Start Date**: June 29, 2026  
**Estimated Completion**: July 27, 2026 (4 weeks)  
**Next Phase**: Phase 3R - Testing Documentation Update

---

**Document Version**: 1.0  
**Date**: June 29, 2026  
**Status**: Phase 2R Ready to Start - Week 1 Begins Now
