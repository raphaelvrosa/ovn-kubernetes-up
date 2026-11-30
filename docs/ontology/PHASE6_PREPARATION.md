# Phase 6 Preparation: Ontology Generation Pipeline

**Date**: 2026-04-20
**Phase Duration**: Weeks 25-32 (8 weeks)
**Status**: 🚧 Ready to Begin

---

## Executive Summary

Phase 6 will create a machine-readable ontology of the OVN-Kubernetes system, extracting knowledge from source code, documentation, and tests to build a queryable knowledge graph. This phase represents the culmination of Phases 1-5, transforming static documentation into a dynamic, queryable knowledge base.

**Goal**: Build an automated pipeline that extracts relationships between controllers, CRDs, OVN resources, and traffic flows, then exposes them via SPARQL queries.

---

## Phase 5 Completion Summary

Before beginning Phase 6, Phase 5 has been successfully completed:

### Phase 5 Deliverables ✅

**Week 21**: CRD API References
- 11 complete CRD specifications (~17,000 lines)
- Go type definitions for all fields
- Validation rules and constraints
- Controller internals documentation

**Week 23**: Example Manifests Library
- 22 examples covering 100% of CRDs
- 54 YAML documents (multi-document examples)
- Organized by complexity, feature, and scenario
- 100% validation pass rate

**Week 24**: Migration Guides
- 7 comprehensive guides (4,076 lines)
- 3 automation scripts (validate, migrate, check-compat)
- API version stability documentation
- Compatibility matrices (K8s, OVN, OpenShift)

**Phase 5 Retrospective**: Created (docs/retrospectives/phase5-api-reference.md)

**Total Phase 5 Output**: ~50 files, 50,000+ lines

---

## Phase 6 Overview

### Objectives

1. **Design Ontology Schema**: Define classes, properties, and relationships for OVN-Kubernetes domain
2. **Build Extraction Pipeline**: Extract knowledge from source code and documentation
3. **Generate Knowledge Graph**: Transform extracted data into RDF/OWL format
4. **Enable Querying**: Provide SPARQL endpoints for knowledge discovery
5. **Validate Completeness**: Ensure ontology covers all documented components

### Expected Outcomes

| Deliverable | Description | Format |
|-------------|-------------|--------|
| **Ontology Schema** | Base ontology defining OVN-K domain | OWL/Turtle |
| **Extraction Scripts** | Automated knowledge extraction from code/docs | Python/Go |
| **Knowledge Graph** | Complete RDF graph of OVN-K system | RDF/Turtle |
| **Query Interface** | SPARQL endpoint for knowledge queries | SPARQL |
| **Documentation** | Ontology design decisions and usage guide | Markdown |

---

## Week-by-Week Plan

### Week 25-26: Ontology Schema Definition (April 20 - May 3, 2026)

**Objectives**:
- Design ontology structure (classes, properties, relationships)
- Create base ontology schema in OWL/Turtle
- Define domain-specific ontologies (Controller, CRD, OVN, Traffic Flow)
- Document design decisions
- Validate schema with reasoner

**Key Classes to Define**:

**Core Classes**:
- `ovnk:Controller` - Cluster manager, zone, or node controller
- `ovnk:CRD` - Custom Resource Definition (EgressIP, etc.)
- `ovnk:OVNResource` - NBDB/SBDB resource (Logical_Switch, etc.)
- `ovnk:TrafficFlow` - Packet flow pattern (pod-to-pod, etc.)
- `ovnk:Component` - Software component (manager, reconciler, etc.)

**Relationship Properties**:
- `ovnk:watches` - Controller watches CRD
- `ovnk:creates` - Controller creates OVN resource
- `ovnk:modifies` - Controller modifies OVN resource
- `ovnk:requires` - Component requires dependency
- `ovnk:implements` - Component implements behavior
- `ovnk:flows` - Traffic flows through component

**Data Properties**:
- `ovnk:namespace` - Go package namespace
- `ovnk:apiVersion` - CRD API version
- `ovnk:priority` - Processing priority
- `ovnk:latency` - Operation latency

**Deliverables**:
- `ontology/schema/base.ttl` - Base OVN-Kubernetes ontology
- `ontology/schema/controller.ttl` - Controller ontology
- `ontology/schema/crd.ttl` - CRD ontology
- `ontology/schema/ovn.ttl` - OVN resource ontology
- `ontology/schema/traffic-flow.ttl` - Traffic flow ontology
- `ontology/design/ADR-ONTOLOGY-001.md` - Ontology design decisions
- `ontology/examples/sparql-queries.md` - Example SPARQL queries

---

### Week 27-28: Source Code Extraction (May 4 - May 17, 2026)

**Objectives**:
- Set up tree-sitter-go for AST parsing
- Build extractors for controllers, CRDs, OVN operations
- Extract relationships from source code
- Validate extracted data quality

**Extraction Targets**:

**From Controllers** (`go-controller/pkg/ovn/controller/`):
- Controller struct definitions
- Watch() methods → `ovnk:watches` relationships
- Reconcile() methods → `ovnk:creates`, `ovnk:modifies` relationships
- Dependencies → `ovnk:requires` relationships

**From CRDs** (`go-controller/pkg/crd/`):
- Type definitions → `ovnk:CRD` instances
- Field definitions → `ovnk:hasField` properties
- Validation rules → `ovnk:validates` constraints

**From OVN Operations** (grep for `nbClient`, `sbClient`):
- `Create()` calls → `ovnk:creates` relationships
- `Update()` calls → `ovnk:modifies` relationships
- `Delete()` calls → `ovnk:deletes` relationships

**Deliverables**:
- `ontology/extractors/controller-extractor.py` - Controller AST parser
- `ontology/extractors/crd-extractor.py` - CRD type extractor
- `ontology/extractors/ovn-ops-extractor.py` - OVN operation extractor
- `ontology/data/extracted-controllers.json` - Extracted controller data
- `ontology/data/extracted-crds.json` - Extracted CRD data
- `ontology/data/extracted-ovn-ops.json` - Extracted OVN operations

---

### Week 29: Documentation & Test Parsing (May 18 - May 24, 2026)

**Objectives**:
- Parse markdown documentation for relationships
- Extract test scenarios and coverage
- Cross-validate code vs. documentation
- Identify documentation gaps

**Extraction Targets**:

**From Documentation**:
- Controller docs (`docs/controllers/`) → verify `ovnk:watches`, `ovnk:creates`
- Traffic flows (`docs/traffic-flows/`) → extract `ovnk:TrafficFlow` instances
- CRD APIs (`docs/api-reference/crds/`) → verify `ovnk:CRD` completeness

**From Tests**:
- E2E tests (`test/e2e/`) → extract test coverage
- Integration tests → extract component interactions
- Unit tests → extract component behaviors

**Deliverables**:
- `ontology/extractors/markdown-parser.py` - Documentation parser
- `ontology/extractors/test-extractor.py` - Ginkgo test spec parser
- `ontology/data/extracted-docs.json` - Documentation relationships
- `ontology/data/extracted-tests.json` - Test coverage data
- `ontology/validation/cross-validation-report.md` - Code vs. docs consistency

---

### Week 30: RDF Generation (May 25 - May 31, 2026)

**Objectives**:
- Transform extracted JSON to RDF/Turtle
- Combine all ontologies into unified graph
- Validate RDF with reasoner
- Detect inconsistencies and duplicates

**RDF Generation Process**:

1. **Load Base Ontology**: `base.ttl`, `controller.ttl`, `crd.ttl`, `ovn.ttl`, `traffic-flow.ttl`
2. **Transform Extracted Data**: JSON → RDF triples
3. **Merge Graphs**: Combine all RDF sources
4. **Validate**: Run OWL reasoner (HermiT, Pellet)
5. **Export**: Save as Turtle, N-Triples, RDF/XML

**Deliverables**:
- `ontology/generators/json-to-rdf.py` - JSON to RDF transformer
- `ontology/generators/merge-graphs.py` - RDF graph merger
- `ontology/data/ovnk-complete.ttl` - Complete OVN-Kubernetes knowledge graph
- `ontology/validation/reasoner-report.md` - Validation results
- `ontology/stats/graph-statistics.md` - Triple counts, coverage metrics

---

### Week 31: Query Interface (June 1 - June 7, 2026)

**Objectives**:
- Set up SPARQL endpoint (Apache Jena Fuseki or GraphDB)
- Create query templates for common questions
- Build web interface for query exploration
- Document query patterns

**Query Categories**:

**Controller Queries**:
- "Which controllers watch EgressIP?"
- "What OVN resources does the egressip-controller create?"
- "Which controllers have dependencies on service-controller?"

**Traffic Flow Queries**:
- "What traffic flows involve Logical_Router_Port?"
- "Which components are involved in pod-to-service traffic?"
- "What is the latency for same-node pod-to-pod traffic?"

**CRD Queries**:
- "Which CRDs are at v1alpha1?"
- "What fields are required in NetworkQoS?"
- "Which controllers watch UserDefinedNetwork?"

**Coverage Queries**:
- "Which controllers have no E2E tests?"
- "Which OVN resources are created by multiple controllers?"
- "Which traffic flows lack sequence diagrams?"

**Deliverables**:
- `ontology/query-interface/fuseki-setup.sh` - SPARQL endpoint setup
- `ontology/query-interface/templates/` - Query template library
- `ontology/query-interface/web/index.html` - Web query interface
- `ontology/docs/query-guide.md` - Query patterns documentation
- `ontology/examples/common-queries.sparql` - Example queries

---

### Week 32: Validation & Documentation (June 8 - June 14, 2026)

**Objectives**:
- Validate ontology completeness
- Cross-check against Phase 1-5 documentation
- Create ontology usage guide
- Phase 6 retrospective

**Validation Checks**:

| Check | Method | Expected |
|-------|--------|----------|
| **Controller Coverage** | SPARQL query | 26/26 controllers |
| **CRD Coverage** | SPARQL query | 11/11 CRDs |
| **OVN Resource Coverage** | SPARQL query | ~50 resource types |
| **Traffic Flow Coverage** | SPARQL query | 23 documented flows |
| **Documentation Links** | SPARQL query | 100% linked |

**Deliverables**:
- `ontology/validation/completeness-report.md` - Coverage validation
- `ontology/docs/ontology-guide.md` - User guide
- `ontology/docs/sparql-tutorial.md` - Query tutorial
- `docs/retrospectives/phase6-ontology.md` - Phase 6 retrospective
- `ontology/README.md` - Ontology overview and quick start

---

## Technical Stack

### Required Tools

| Tool | Purpose | Installation |
|------|---------|--------------|
| **Python 3.9+** | Extraction scripts | `python3 --version` |
| **tree-sitter** | AST parsing | `pip install tree-sitter tree-sitter-go` |
| **rdflib** | RDF generation | `pip install rdflib` |
| **Apache Jena Fuseki** | SPARQL endpoint | Download from jena.apache.org |
| **HermiT/Pellet** | OWL reasoner | Java-based, download binaries |
| **jq** | JSON processing | `apt install jq` |

### File Structure

```
docs/ontology/
├── README.md                           # Overview and quick start
├── PHASE6_PREPARATION.md               # This document
├── schema/                             # Ontology schemas
│   ├── base.ttl                        # Base OVN-K ontology
│   ├── controller.ttl                  # Controller ontology
│   ├── crd.ttl                         # CRD ontology
│   ├── ovn.ttl                         # OVN resource ontology
│   └── traffic-flow.ttl                # Traffic flow ontology
├── extractors/                         # Extraction scripts
│   ├── controller-extractor.py
│   ├── crd-extractor.py
│   ├── ovn-ops-extractor.py
│   ├── markdown-parser.py
│   └── test-extractor.py
├── generators/                         # RDF generation
│   ├── json-to-rdf.py
│   └── merge-graphs.py
├── data/                               # Extracted data
│   ├── extracted-controllers.json
│   ├── extracted-crds.json
│   ├── extracted-ovn-ops.json
│   ├── extracted-docs.json
│   ├── extracted-tests.json
│   └── ovnk-complete.ttl               # Final knowledge graph
├── query-interface/                    # SPARQL querying
│   ├── fuseki-setup.sh
│   ├── templates/                      # Query templates
│   └── web/                            # Web interface
├── validation/                         # Validation reports
│   ├── reasoner-report.md
│   ├── cross-validation-report.md
│   └── completeness-report.md
├── docs/                               # Documentation
│   ├── ontology-guide.md
│   ├── query-guide.md
│   └── sparql-tutorial.md
├── design/                             # Design decisions
│   └── ADR-ONTOLOGY-001.md
└── examples/                           # Examples
    ├── sparql-queries.md
    └── common-queries.sparql
```

---

## Success Criteria

### Quantitative Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| **Controller Coverage** | 100% (26/26) | SPARQL count query |
| **CRD Coverage** | 100% (11/11) | SPARQL count query |
| **OVN Resource Coverage** | 90%+ (~50 types) | SPARQL count query |
| **Traffic Flow Coverage** | 100% (23 flows) | SPARQL count query |
| **Watch Relationships** | 100% extracted | Compare to controller docs |
| **Create Relationships** | 90%+ extracted | Grep validation |
| **Documentation Cross-refs** | 100% linked | Automated check |

### Qualitative Metrics

| Criterion | Description | Validation |
|-----------|-------------|------------|
| **Query Accuracy** | Queries return correct results | Manual spot-checks |
| **Ontology Consistency** | No reasoner errors | HermiT/Pellet validation |
| **Documentation Quality** | Clear usage guide and examples | Peer review |
| **Extraction Completeness** | No major gaps in knowledge | Cross-validation |
| **Maintainability** | Pipeline can be re-run on updates | Test run |

---

## Risks & Mitigations

### Risk 1: AST Parsing Complexity

**Risk**: Go AST parsing may miss complex patterns (reflection, dynamic dispatch)

**Mitigation**:
- Focus on common patterns first (struct definitions, method calls)
- Manual review of edge cases
- Document extraction limitations

### Risk 2: Ontology Design Complexity

**Risk**: Over-engineering ontology schema (too many classes/properties)

**Mitigation**:
- Start with minimal viable ontology
- Iterate based on query needs
- Follow existing ontology patterns (FOAF, Dublin Core)

### Risk 3: Data Quality Issues

**Risk**: Extracted data may be incomplete or incorrect

**Mitigation**:
- Cross-validate code vs. documentation
- Manual spot-checks of extracted data
- Reasoner validation to catch inconsistencies

### Risk 4: Tool Setup Complexity

**Risk**: SPARQL endpoint and reasoner setup may be complex

**Mitigation**:
- Use Docker containers for tool isolation
- Provide setup scripts with error handling
- Document troubleshooting steps

### Risk 5: Scope Creep

**Risk**: Phase 6 is 8 weeks (longest phase) with many deliverables

**Mitigation**:
- Prioritize core functionality over nice-to-haves
- Time-box each week strictly
- Cut optional features if needed (e.g., web interface)

---

## Dependencies on Previous Phases

Phase 6 builds directly on Phases 1-5:

**Phase 1 (Architecture)**:
- C4 diagrams provide component structure
- ADRs document design decisions
- Architecture overview provides system context

**Phase 2 (Controllers)**:
- 26 controller docs provide watch/create relationships
- Controller code locations known
- Dependencies documented

**Phase 3 (Testing)**:
- E2E test catalog provides test coverage
- Coverage matrix shows gaps
- Test patterns documented

**Phase 4 (Traffic Flows)**:
- 23 traffic flow docs provide flow relationships
- Packet flow tables provide latency data
- Component interactions documented

**Phase 5 (API Reference)**:
- 11 CRD API specs provide field definitions
- Examples provide usage patterns
- Validation rules documented

**Without Phases 1-5, Phase 6 would not be possible.**

---

## Phase 6 Kickoff Checklist

### Before Week 25

- [x] Phase 5 complete and retrospective created
- [ ] Python 3.9+ installed and verified
- [ ] tree-sitter and tree-sitter-go installed
- [ ] rdflib installed (`pip install rdflib`)
- [ ] Apache Jena Fuseki downloaded (optional for Week 31)
- [ ] ontology/ directory structure created
- [ ] Review OWL/Turtle syntax (W3C specs)
- [ ] Review existing ontologies (FOAF, Dublin Core, SKOS)
- [ ] Identify example SPARQL queries to support

### Week 25 Preparation

- [ ] Create `ontology/schema/` directory
- [ ] Set up base ontology template
- [ ] Identify controller relationships to model
- [ ] Identify CRD relationships to model
- [ ] Create ADR-ONTOLOGY-001 template

---

## Expected Challenges

### 1. Ontology Design

**Challenge**: Balancing expressiveness vs. simplicity in ontology design

**Approach**:
- Start minimal, iterate based on query needs
- Follow established ontology patterns
- Document design rationale in ADRs

### 2. Code Extraction

**Challenge**: Go code patterns vary (reflection, interfaces, dynamic dispatch)

**Approach**:
- Focus on common patterns (80/20 rule)
- Manual extraction for edge cases
- Document extraction limitations

### 3. Cross-Validation

**Challenge**: Ensuring code and documentation agree

**Approach**:
- Automated cross-validation where possible
- Manual review of discrepancies
- Update documentation when code is authoritative

### 4. SPARQL Learning Curve

**Challenge**: SPARQL is a specialized query language

**Approach**:
- Provide query templates for common patterns
- Document query structure clearly
- Include many examples

---

## Next Steps

### Immediate (Week 25 Start)

1. ✅ Phase 5 retrospective complete
2. ✅ Phase 6 preparation document created
3. ⏳ Install ontology tooling (tree-sitter, rdflib)
4. ⏳ Create ontology directory structure
5. ⏳ Begin base ontology schema design

### Week 25 Tasks (Ontology Schema Definition)

1. Design base ontology classes and properties
2. Create controller ontology
3. Create CRD ontology
4. Create OVN resource ontology
5. Create traffic flow ontology
6. Document design decisions (ADR-ONTOLOGY-001)
7. Write example SPARQL queries
8. Validate schema with reasoner

---

## Conclusion

Phase 6 represents the culmination of the documentation initiative, transforming static documentation into a queryable knowledge graph. By extracting relationships from code, documentation, and tests, we create a machine-readable representation of the entire OVN-Kubernetes system.

**Key Value**:
- Automated documentation consistency checking
- Complex relationship queries (e.g., "What breaks if I change this controller?")
- Foundation for future AI/ML analysis
- Living knowledge base that evolves with the codebase

**Phase 6 is ready to begin.**

---

**Status**: ✅ Preparation Complete
**Next Action**: Begin Week 25-26 (Ontology Schema Definition)
**Expected Completion**: June 14, 2026 (8 weeks from start)
