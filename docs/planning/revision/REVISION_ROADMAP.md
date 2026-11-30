# OVN-Kubernetes Documentation Revision Roadmap

> **Superseded on 2026-11-30.** This plan is kept for history and its status fields are no longer maintained. Current status and the active roadmap are in [STATUS.md](../STATUS.md).

**Version**: 1.0  
**Date**: June 29, 2026  
**Status**: Draft  
**Project Duration**: 30 weeks (7.5 months)

---

## Vision

Transform the OVN-Kubernetes documentation from an excellent static reference into a **living, AI-augmented knowledge system** that combines:
- Comprehensive technical documentation (already complete)
- Runtime knowledge graph (cluster state → RDF)
- LLM-powered intelligent querying
- Continuous quality automation

This will become a **state-of-the-art reference implementation** for documentation-driven development.

---

## Guiding Principles

1. **Quality Over Speed**: Achieve 95%+ quality score before moving forward
2. **Code Accuracy First**: All documentation must match current codebase
3. **Completeness**: 100% coverage of controllers, CRDs, flows, tests
4. **Automation**: Everything that can be validated should be validated
5. **Innovation**: Push boundaries with runtime KG and LLM integration
6. **Maintainability**: Build systems that survive beyond this project

---

## Roadmap Phases

### Phase 0: Assessment & Planning (Weeks 1-2)

**Goal**: Establish accurate baseline and create detailed execution plan

**Why This Matters**: 
- Original work completed in April-May 2026 (2 months ago)
- Code may have drifted
- Need accurate gap analysis before proceeding

**Key Activities**:
1. **Documentation Inventory**
   - Catalog all 348 markdown files
   - Map to original deliverables
   - Identify orphaned/duplicated content
   - Assess navigation structure

2. **Quality Baseline**
   - Run all 5 linters (markdown, links, API examples, diagrams, code refs)
   - Categorize 83 broken links
   - Analyze 81 code reference errors
   - Review 76 API example issues
   - Validate 160+ diagrams

3. **Coverage Gaps**
   - Check controller docs vs current go-controller code
   - Validate flows vs OVN 26.03
   - Check CRDs vs current schemas
   - Verify ontology completeness

4. **Technical Accuracy**
   - Spot-check 10 controller docs
   - Validate packet flows
   - Check NetworkQoS status
   - Review architecture accuracy

**Deliverables**:
- ASSESSMENT_REPORT.md (comprehensive baseline)
- GAP_ANALYSIS.md (prioritized gaps)
- QUALITY_AUDIT.md (metrics and targets)
- REVISION_SCHEDULE.md (detailed task list)

**Success Criteria**:
- All linters run and documented
- All 83 broken links categorized
- Gap priorities established
- Schedule approved

---

### Phase 1R: Architecture & Foundation (Weeks 3-4)

**Goal**: Fix architecture foundation, ensure diagrams are perfect

**Why This Matters**: 
- Architecture is the foundation for everything else
- Diagrams are high-visibility (used in presentations)
- Phase 1 gaps identified: Gateway Modes, OVN Topology, Data Plane

**Key Activities**:
1. **Verify Interconnect Mode docs** vs current OVN-K
2. **Fix Gateway Modes** (shared vs local)
3. **Complete OVN Logical Topology** (remove FIXME markers)
4. **Validate Data Plane** (br-int, br-ex, iptables)
5. **Complete ADR-002, ADR-003** (Zone Configuration, Multi-Zone)
6. **Fix diagram issues** (RAFT capitalization, validate all 30 diagrams)
7. **Fix broken links** in architecture docs

**Deliverables**:
- Updated architecture documents
- All ADRs complete
- 0 broken links in architecture
- All diagrams validated

**Success Criteria**:
- 100% technical accuracy vs current code
- All 30 diagrams rendering correctly
- All ADRs peer-reviewed
- 0 broken internal links

---

### Phase 2R: Controller Documentation Review (Weeks 5-8)

**Goal**: Ensure all 27 controllers documented with 100% code accuracy

**Why This Matters**:
- Controllers are the heart of OVN-K
- Original Phase 2 documented 26, but Phase 6 found 27th (apbroute-zone)
- Code drift likely in 2 months
- Most complex documentation (40,000+ lines)

**Week 5-6: Cluster Manager (9 controllers)**
- Default Network, Zone, EgressIP
- UDN, EgressService, EndpointSlice Mirror
- DNS, NetworkConnect, Route Advertisements
- Check reconciliation loops vs current code
- Validate NBDB/SBDB operations
- Update code examples

**Week 7: OVN Controller (12 controllers)**
- Zone controllers tier
- Validate against OVN 26.03
- Update troubleshooting sections

**Week 8: Node + Missing Controller**
- 5 node controllers
- Document apbroute-zone-controller (27th)
- Final verification

**Deliverables**:
- 27 controller docs updated
- apbroute-zone-controller documented
- All code examples tested
- 0 broken internal links

**Success Criteria**:
- 100% code accuracy (reconciliation logic)
- All NBDB/SBDB operations validated
- All troubleshooting scenarios tested
- 27/27 controllers complete

---

### Phase 3R: Testing Documentation Update (Weeks 9-10)

**Goal**: Update test coverage to 100%, refresh metrics

**Why This Matters**:
- Original Phase 3 analyzed 329 test files
- Test suite likely grew
- E2E mapping was only 16% (needs 100%)

**Key Activities**:
1. **Re-run test catalog generator**
   - Count current test files
   - Extract all Ginkgo test blocks
   - Update catalog

2. **Expand E2E mapping to 100%**
   - Original: 7 files mapped (16%)
   - Target: All test files mapped
   - Update TEST_FILE_MAPPING

3. **Re-run coverage matrix**
   - All 27 controllers
   - Unit + Integration + E2E
   - Identify gaps

4. **Update testing guides**
   - New Ginkgo/Gomega patterns
   - Infrastructure changes
   - Best practices

**Deliverables**:
- Updated test catalog (100% files)
- Coverage matrix (27 controllers)
- Updated testing guides
- Current metrics

**Success Criteria**:
- 100% test file coverage
- Coverage matrix for all 27 controllers
- Current test count documented

---

### Phase 4R: Traffic Flow Validation (Weeks 11-13)

**Goal**: Validate all 23 flow docs against OVN 26.03 in lab

**Why This Matters**:
- Traffic flows are complex (14,577 lines)
- OVN changes can break packet flows
- Performance metrics may have changed
- Users rely on this for troubleshooting

**Week 11: Pod Lifecycle (6 docs)**
- Verify MAC derivation (0a:58:IP-in-hex)
- Test IPAM allocation
- Measure timing (target: ~550ms)
- Validate packet flow tables

**Week 12: Service & Egress (12 docs)**
- Validate DNAT priorities (100, 120, 125)
- Check session affinity (ct_label.label)
- Verify EgressIP/Service/QoS interactions
- Test BGP with FRR/MetalLB

**Week 13: Advanced Flows (5 docs)**
- ANP ACL priorities (32000 - priority*100)
- UDN dual interfaces (eth0 + net1)
- Network Connect routing
- Cross-feature scenarios

**Deliverables**:
- 23 flow docs validated
- All packet flows tested in lab
- Performance metrics updated
- All OVN commands verified

**Success Criteria**:
- 100% flow accuracy vs OVN 26.03
- All commands tested with real output
- Performance metrics re-measured
- All troubleshooting scenarios validated

---

### Phase 5R: API Reference Enhancement (Weeks 14-16)

**Goal**: Update CRD docs, validate all examples, fix 76 API errors

**Why This Matters**:
- CRDs are the user API surface
- NetworkQoS status unknown (v1alpha1 or v1?)
- 76 API example validation errors
- Examples must work in current K8s

**Week 14: CRD Validation**
- Check 11 CRDs vs current schemas
- Update kubebuilder annotations
- Verify Go type definitions
- Check NetworkQoS v1 status

**Week 15: Example Validation**
- Test all 22 examples
- Fix 76 API validation errors
- Add CRD schemas to validator
- Ensure kubectl apply succeeds

**Week 16: Migration Updates**
- Update compatibility matrix
- Test migration scripts
- Update version requirements
- NetworkQoS v1 migration (if released)

**Deliverables**:
- 11 CRD docs updated
- 22 examples validated
- 0 API validation errors
- Migration guides current

**Success Criteria**:
- 100% CRD-to-code accuracy
- All examples tested in live cluster
- 0 validation errors
- Current compatibility matrix

---

### Phase 6R: Ontology Review & Enhancement (Weeks 17-19)

**Goal**: 27 controllers in ontology, >90% extraction coverage

**Why This Matters**:
- Ontology is foundation for KG and LLM
- Missing apbroute-zone-controller
- Test mapping only 16% (needs 100%)
- Doc mapping only 15% (needs 100%)
- Extraction coverage: 27% watches (target >90%)

**Week 17: Ontology Accuracy**
- Add apbroute-zone-controller (27th)
- Review 1,447 triples
- Validate vs current controllers
- Test 17 SPARQL queries

**Week 18: Extraction Improvement**
- Extend TEST_FILE_MAPPING to 100%
- Extend DOC_PATTERNS to 100%
- Re-run extraction pipeline
- Measure coverage improvement

**Week 19: Validation & Provenance**
- Ensure 100% provenance tracking
- Validate merged ontology
- Update SPARQL query guide
- Generate coverage reports

**Deliverables**:
- 27 controllers in ontology
- 100% test file mapping
- 100% doc mapping
- Improved extraction coverage

**Success Criteria**:
- 27 controllers documented
- >90% watches extracted
- >70% creates extracted
- 0 RDF validation errors

---

### Phase 7R: Publishing & Deployment (Weeks 20-21)

**Goal**: 95% quality score, <10 broken links, live deployment

**Why This Matters**:
- Quality score only 23.4% (target 95%)
- 83 broken links hurt credibility
- Site not yet deployed (blocked on GitHub Pages)
- Users need versioned docs

**Week 20: Quality Improvements**
- Fix 83 broken links (prioritize internal)
- Resolve 81 code reference warnings
- Fix 681 heading hierarchy errors
- Address validator issues
- Target: 95% quality score

**Week 21: Deployment**
- Deploy to GitHub Pages (or alternative)
- Test mike multi-version system
- Set up version aliases (latest, stable)
- Generate PDF/ebook
- Test PR preview builds

**Deliverables**:
- <10 broken links remaining
- 95% quality score achieved
- Live documentation site
- Multi-version system working

**Success Criteria**:
- 95% quality score
- 0 broken internal links
- Live, versioned documentation
- PDF generation working

---

### Phase 8R: Automation & Maintenance (Weeks 22-23)

**Goal**: All automation validated and integrated

**Why This Matters**:
- 5 linters, 12 hooks, 27 checks built but need validation
- CI/CD workflows need testing
- Health dashboard needs automation
- Sustainability requires good automation

**Key Activities**:
1. **Validate Linters in CI/CD**
   - Markdown linter
   - Link checker
   - API example validator
   - Diagram validator
   - Code reference validator

2. **Test Pre-commit Hooks**
   - Install and test all 12 hooks
   - Validate on real commits
   - Performance check (<2s)

3. **Health Monitoring**
   - Auto-generate dashboard
   - Weekly automation
   - Alert thresholds

4. **Documentation**
   - Maintenance procedures
   - Contributor onboarding
   - Troubleshooting guide

**Deliverables**:
- All linters in CI/CD
- Pre-commit hooks validated
- Health dashboard automated
- Maintenance documentation

**Success Criteria**:
- All automation working
- <2s local validation time
- Health dashboard auto-updating
- Complete onboarding guide

---

### Knowledge Graph Implementation (Weeks 24-27)

**Goal**: Runtime KG from live cluster state

**Why This Matters**:
- Current ontology is static (code-based)
- Runtime KG enables:
  - Impact analysis (what breaks if I change X?)
  - Cluster validation (is my config correct?)
  - Anomaly detection (cluster state vs expected)
  - Temporal queries (how did cluster evolve?)

**Week 24: Design**
- Define runtime ontology extensions
- Design cluster state capture
- Plan static + runtime merge
- Temporal versioning strategy

**Week 25-26: Implementation**
- Build kubectl extractor
- Build ovn-nbctl extractor
- Build ovn-sbctl extractor
- Create runtime RDF generator
- Implement merging logic

**Week 27: Validation**
- Runtime-specific SPARQL queries
- Impact analysis queries
- Change detection
- Test on live cluster

**Deliverables**:
- Runtime extraction pipeline
- Extended ontology
- Temporal query support
- Cluster state validators

**Success Criteria**:
- Live cluster state → RDF working
- Temporal queries functional
- Impact analysis accurate
- Validated on real clusters

---

### LLM Interconnection (Weeks 28-30)

**Goal**: RAG pipeline for ontology-aware Q&A

**Why This Matters**:
- 155,289 words + ontology + runtime state = information overload
- Users need natural language interface
- LLM can combine docs + ontology + cluster state
- Enables: "Why is pod X not getting IP?" → answers from all sources

**Week 28: RAG Design**
- Architecture (embeddings + vector store + SPARQL)
- Select embedding model
- Select vector store (Chroma, Weaviate, Qdrant)
- Design SPARQL bridge

**Week 29: Implementation**
- Generate embeddings for all docs
- Build ontology-aware retrieval
- Hybrid search (vector + SPARQL)
- Prompt templates

**Week 30: Validation**
- Test Q&A accuracy
- Validate technical correctness
- Precision/recall metrics
- Example queries

**Deliverables**:
- RAG pipeline working
- Ontology-aware Q&A
- Hybrid search
- Accuracy benchmarks

**Success Criteria**:
- >90% technically correct answers
- Sub-second query response
- Citations to source docs/ontology
- Example use cases documented

---

## Milestones

| Milestone | Week | Description |
|-----------|------|-------------|
| **M0: Assessment Complete** | 2 | Baseline established, gaps documented |
| **M1: Foundation Fixed** | 4 | Architecture docs 100% accurate |
| **M2: Controllers Complete** | 8 | 27/27 controllers documented |
| **M3: Testing Updated** | 10 | 100% test coverage mapped |
| **M4: Flows Validated** | 13 | All flows tested in lab |
| **M5: APIs Current** | 16 | CRDs and examples validated |
| **M6: Ontology Enhanced** | 19 | >90% extraction coverage |
| **M7: Site Deployed** | 21 | 95% quality, live docs |
| **M8: Automation Complete** | 23 | All systems operational |
| **M9: Runtime KG Live** | 27 | Cluster state → RDF working |
| **M10: LLM Integrated** | 30 | Q&A system validated |

---

## Success Metrics

### Quality Metrics
- Documentation Health: 95%+ (baseline: 87.5%)
- Quality Score: 95%+ (baseline: 23.4%)
- Broken Links: <10 (baseline: 83)
- Validation Errors: <50 (baseline: 158)

### Coverage Metrics
- Controllers: 27/27 (baseline: 26/26 + 1 missing)
- CRDs: 11/11 validated
- Traffic Flows: 23/23 verified
- Test Mapping: 100% (baseline: 16%)
- Ontology Extraction: >90% watches (baseline: 27%)

### Innovation Metrics
- Runtime KG: Implemented
- LLM Q&A: >90% accuracy
- Deployment: Live, versioned site

---

## Risk Register

| Risk | Impact | Mitigation |
|------|--------|------------|
| Code drift since April | High | Prioritize accuracy audit early |
| GitHub Pages access blocked | Medium | Alternative: Cloudflare Pages |
| NetworkQoS v1 unknown | Low | Check status, keep both scenarios |
| Extraction coverage <90% | Medium | Manual augmentation, focus high-value |

---

## Dependencies

1. **GitHub Pages Access** (Phase 7R)
   - Required for deployment
   - Mitigation: Alternative hosting ready

2. **Test Cluster Access** (Phase 4R)
   - Required for flow validation
   - Should be available in lab

3. **OVN-K Latest Build** (All phases)
   - Required for accuracy
   - Use local build if needed

---

## Next Steps

1. ✅ Create revision directory structure
2. ✅ Write roadmap (this document)
3. ⏳ Write detailed schedule
4. ⏳ Begin Phase 0 assessment
5. ⏳ Run all linters
6. ⏳ Analyze broken links

---

**Document Control**:
- Version: 1.0
- Date: June 29, 2026
- Status: Draft
- Owner: Documentation Team
- Next Review: After Phase 0 completion
