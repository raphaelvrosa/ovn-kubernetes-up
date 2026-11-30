---
marp: true
theme: default
paginate: true
backgroundColor: #fff
backgroundImage: url('https://marp.app/assets/hero-background.svg')
header: 'OVN-Kubernetes Documentation & Knowledge Graph Initiative'
footer: '2026 © OVN-Kubernetes Project'
---

<style>
section {
  font-size: 22px;
  line-height: 1.4;
  padding: 50px;
}
h1 {
  color: #2c3e50;
  font-size: 2.2em;
  margin-bottom: 0.5em;
}
h2 {
  color: #3498db;
  font-size: 1.6em;
  margin-bottom: 0.5em;
}
h3 {
  font-size: 1.2em;
  margin-bottom: 0.3em;
}
.columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.8rem;
}
.metric {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  padding: 1rem;
  border-radius: 6px;
  text-align: center;
  margin: 0.3rem;
}
.metric h3 {
  margin: 0;
  font-size: 2.2rem;
  color: white;
}
.metric p {
  margin: 0.3rem 0 0 0;
  font-size: 0.95rem;
}
code {
  font-size: 0.85em;
}
pre {
  font-size: 0.75em;
  line-height: 1.3;
}
ul, ol {
  margin: 0.5em 0;
}
li {
  margin: 0.3em 0;
}
table {
  font-size: 0.85em;
}
</style>

<!-- _class: lead -->
# OVN-Kubernetes Documentation & Knowledge Graph Initiative

## From Zero to Knowledge-Driven Development

**A 32-week journey transforming how we document, understand, and interact with our codebase**

---

## 🎯 The Problem

**Before this initiative:**

- ❌ **Scattered knowledge** - tribal knowledge in Slack, PRs, and people's heads
- ❌ **No controller documentation** - 26 controllers, zero comprehensive docs
- ❌ **Complex troubleshooting** - "how does traffic flow?" required reading thousands of lines of code
- ❌ **High onboarding cost** - new contributors took weeks to understand architecture
- ❌ **No visibility** - which controllers are tested? documented? maintained?

**The cost:** Developer time, bugs from misunderstanding, slow feature delivery

---

## 💡 The Vision

**Build a knowledge-driven development platform where:**

1. **Documentation is alive** - auto-generated, always in sync with code
2. **Knowledge is queryable** - SPARQL queries answer complex questions instantly
3. **AI assists development** - LLMs understand our architecture through knowledge graphs
4. **Everything is connected** - controllers ↔ CRDs ↔ tests ↔ traffic flows ↔ OVN resources

**The shift:** From documentation as afterthought → Knowledge as infrastructure

---

## 🗺️ The 32-Week Journey

**Phase 1-2: Foundation (Weeks 1-8)** ✅
- Architecture docs, C4 diagrams, controller deep-dives
- **Output:** 26 controller docs (40,000+ lines)

**Phase 3-4: Testing & Flows (Weeks 9-20)** ✅
- Test coverage analysis, traffic flow documentation
- **Output:** 23 traffic flows (14,577+ lines), test catalog

**Phase 5-6: API & Ontology (Weeks 21-32)** ✅
- CRD API references, RDF ontology generation
- **Output:** 11 API specs (17,000+ lines), knowledge graph (1,611 triples)

---

## 📊 By The Numbers

<div class="columns">
<div>

### Documentation Created

<div class="metric">
<h3>155+</h3>
<p>Documentation Files</p>
</div>

<div class="metric">
<h3>95,000+</h3>
<p>Lines of Documentation</p>
</div>

<div class="metric">
<h3>29</h3>
<p>Controllers Documented</p>
</div>

</div>
<div>

### Coverage Achieved

<div class="metric">
<h3>100%</h3>
<p>Controller Coverage</p>
</div>

<div class="metric">
<h3>23</h3>
<p>Traffic Flows Mapped</p>
</div>

<div class="metric">
<h3>11</h3>
<p>API References</p>
</div>

</div>
</div>

---

## 📚 What We Built: Documentation

### 1. Architecture Documentation
- C4 architecture diagrams (Context → Container → Component → Code)
- Decision records (ADRs)
- Component interaction maps

### 2. Controller Deep-Dives (29 controllers)
- **Cluster-level:** 9 controllers (EgressIP, EgressService, NetworkPolicy...)
- **Zone-level:** 15 controllers (services, pods, nodes, UDN networks...)
- **Node-level:** 5 controllers (gateway, mirror, hardware offload...)

---

## 📚 What We Built: Documentation (cont.)

### 3. Traffic Flow Documentation (23 flows)
- Pod-to-Pod (same/cross-zone)
- Service types (ClusterIP, NodePort, LoadBalancer)
- Egress controls (EgressIP, EgressFirewall, EgressService)
- Advanced scenarios (UDN, BGP, EVPN, multi-zone)

### 4. API References (11 CRDs)
- Complete field documentation
- Validation rules and examples
- Migration guides for breaking changes
- Version compatibility matrices

---

## 🔗 What We Built: Ontology

### OWL/RDF Knowledge Graph

**5 Interconnected Ontologies:**
1. **Base Ontology** - Core classes and properties
2. **Controller Ontology** - 29 controllers with metadata
3. **CRD Ontology** - 11 Kubernetes custom resources
4. **OVN Ontology** - 43 NBDB/SBDB resources
5. **Traffic Flow Ontology** - 23 documented flows

**1,611 RDF Triples** representing the complete system knowledge

---

## 🔗 Ontology Structure

```turtle
# Controller with rich metadata
ctrl:layer2-udn-network-controller
    a ovnk:ZoneController ;
    ovnk:topology "Layer2" ;
    ovnk:watches crd:UserDefinedNetwork ;
    ovnk:creates ovn:LogicalSwitch, ovn:LogicalSwitchPort ;
    ovnk:hasDocumentation <...controller.md> ;
    ovnk:hasTrafficFlowDocumentation <...traffic.md> ;
    ovnk:testCoverage "75.0"^^xsd:decimal ;
    ovnk:unitTestLines "1251"^^xsd:integer ;
    ovnk:e2eTestLines "4878"^^xsd:integer .
```

---

## 🔍 Queryable Knowledge: SPARQL Examples

### Find all controllers that create a specific OVN resource

```sparql
SELECT ?controller ?label WHERE {
    ?controller ovnk:creates ovn:LoadBalancer .
    ?controller rdfs:label ?label .
}
```

**Results:** Service Zone Controller, Service Cluster Controller

### Calculate test coverage metrics

```sparql
SELECT 
    (COUNT(*) AS ?total)
    (SUM(?hasTests) AS ?tested)
    ((SUM(?hasTests) * 100.0 / COUNT(*)) AS ?coverage)
WHERE {
    ?controller a ovnk:Controller .
    BIND(IF(EXISTS { ?controller ovnk:hasE2ETest ?t }, 1, 0) AS ?hasTests)
}
```

---

## 🔍 Queryable Knowledge: Complex Analysis

### Which controllers lack documentation?

```sparql
SELECT ?controller ?label WHERE {
    ?controller a ovnk:Controller .
    ?controller rdfs:label ?label .
    FILTER NOT EXISTS { ?controller ovnk:hasDocumentation ?doc }
}
```

### Show complete EgressIP system view

```sparql
SELECT ?controller ?watches ?creates ?tests WHERE {
    ?controller rdfs:label ?label .
    FILTER(CONTAINS(?label, "EgressIP"))
    OPTIONAL { ?controller ovnk:watches ?watches }
    OPTIONAL { ?controller ovnk:creates ?creates }
    OPTIONAL { ?controller ovnk:hasE2ETest ?tests }
}
```

---

## 🎯 Impact & Benefits

### For Developers
- ✅ **Faster onboarding** - comprehensive guides reduce ramp-up from weeks to days
- ✅ **Fewer bugs** - understanding traffic flows prevents logic errors
- ✅ **Better testing** - coverage visibility drives quality improvements

### For Users
- ✅ **Troubleshooting guides** - diagnose issues without reading source code
- ✅ **Best practices** - example manifests for every feature
- ✅ **Migration paths** - clear guides for API changes

### For Project Health
- ✅ **Knowledge preservation** - tribal knowledge → documented knowledge
- ✅ **Quality metrics** - test coverage, documentation coverage tracked
- ✅ **Automation ready** - structured data enables CI/CD integration

---

## 📈 Quality Metrics Dashboard

```
OVN-Kubernetes Documentation Health Report
Generated: 2026-05-05

Controller Documentation Coverage:    100% (29/29) ████████████ 
CRD API Reference Coverage:          100% (11/11) ████████████
Traffic Flow Documentation:          100% (23/23) ████████████
Test Coverage Tracking:               44.8% (13/29) █████░░░░░░░
Unit Test Lines:                      28,000+ lines
E2E Test Lines:                       35,000+ lines

Documentation Quality:
  - Total Lines:                      95,000+
  - Code Examples:                    500+
  - Diagrams (Mermaid/PlantUML):      150+
  - Internal Links:                   1,200+ (validated)
```

---

## 🚀 The Road Ahead: Runtime Knowledge Graph

### Next Evolution: From Static Ontology → Runtime Debugging

**Current State:**
- ✅ Static ontology (1,611 triples) - architecture model
- ✅ SPARQL queries - design-time questions

**Next Phase:**
- 🚀 **Runtime Knowledge Graph** - capture actual cluster state
- 🚀 **Neo4j property graph** - for must-gather analysis
- 🚀 **Graph-based debugging** - root cause in seconds, not hours

---

## 🚀 The Road Ahead: Natural Language Debugging

### Vision: Ask Questions in Plain English

**Instead of learning Cypher:**
```cypher
MATCH (pod:Pod)-[:MAPPED_TO]->(lsp)
MATCH (netpol)-[:APPLIES_TO]->(pod)
WHERE NOT (src)-[:MATCHES_SELECTOR]->(netpol)
```

**Just ask:** *"Why can't nginx reach postgres?"*

LLM generates query → executes → explains result in English

---

## 🤖 LLM Use Case: Pod Connectivity Diagnosis

### From Hours → Seconds

**Scenario:** "Why can't nginx-abc123 reach postgres-xyz456?"

**Current Workflow** (2-4 hours):
1. Check pod IPs manually
2. Search through NetworkPolicies
3. Query OVN database with complex commands
4. Check OVS flow tables
5. Analyze logs, piece together the puzzle

**With LLM + Knowledge Graph** (<10 seconds):
- Ask in plain English
- LLM queries Neo4j graph automatically
- Returns: *"NetworkPolicy 'allow-postgres' only allows app=api, but nginx has app=web"*
- Suggests 3 fix options with YAML examples

---

## 🤖 Runtime Knowledge Graph Architecture

### How It Works

```mermaid
graph TD
    A[Must-Gather Dump] -->|Extract| B[Neo4j Knowledge Graph]
    C[Live Cluster State] -->|Stream| B
    B -->|Graph Query| D[Cypher/SPARQL]
    B -->|LLM Query| E[Natural Language]
    
    E -->|1. Understand Question| F[Claude Sonnet]
    F -->|2. Generate Cypher| G[Query Neo4j]
    G -->|3. Return Results| F
    F -->|4. Explain in English| H[User]
    
    style B fill:#667eea
    style F fill:#764ba2
```

**Data Sources:** K8s API, OVN NBDB/SBDB, OVS flows, logs, events

---

## 🔮 Implementation Approach

### Hybrid Architecture (3 Pipelines)

**Pipeline 1: Symbolic Templates** (<1s, 99% accuracy)
- Simple queries: "List pods in namespace X"
- Regex → template → execute
- 50+ predefined templates

**Pipeline 2: Graph-RAG** (3-5s, 90% accuracy)
- Medium complexity: "Why is nginx slow?"
- Graph query + vector search docs + LLM synthesis
- ChromaDB for document embeddings

**Pipeline 3: Agentic System** (5-10s, 85% accuracy)
- Complex debugging: multi-hop reasoning
- ReAct loop with tool calling
- LangChain + Claude Sonnet/Opus

---

## 🎬 Live Demo: Query Ontology

```bash
# Query controller test coverage
python3 scripts/query_ontology.py --example test-coverage

Controller                    | Coverage | Tests
Layer2 UDN Network           | 75%      | 6,129
Layer3 UDN Network           | 78%      | 6,311
EgressIP Cluster             | 82%      | 3,370

# Custom SPARQL query
python3 scripts/query_ontology.py --query \
  "SELECT ?c WHERE { ?c ovnk:creates ovn:LoadBalancer }"
```

**Available:** 50+ example queries, custom SPARQL, JSON/CSV/Markdown output

---

## 📋 Next Steps: Phased Roadmap

### Phase 1: MVP - Must-Gather Debugging (8 weeks)
**Goal:** Import must-gather → Neo4j for offline debugging

- Extractors: K8s resources, OVN NBDB/SBDB, must-gather parser
- Neo4j schema import from OWL ontology
- 10 debugging queries (connectivity, leaks, etc.)
- **Success:** Diagnose pod connectivity in <5 minutes

### Phase 2: LLM Integration (6 weeks)
**Goal:** Natural language interface

- Hybrid system: Templates + Graph-RAG + Agentic
- Question classifier + safety guardrails
- Claude Sonnet API integration
- **Success:** 90% accuracy on common questions

---

## 📋 Next Steps: Production & Beyond

### Phase 3: Production Hardening (4 weeks)
**Goal:** Production-ready with auto-remediation

- Extract OVS flows + controller logs
- Auto-remediation engine (dry-run mode)
- Performance: handle 1000-node clusters
- Security audit + production deployment guide

### Phase 4: Real-Time Integration (12 weeks)
**Goal:** Live monitoring + preventive validation

- Kafka for K8s events, OVSDB monitor
- Admission webhook (prevent bad configs before deploy)
- Anomaly detection (ML models on graph)
- SRE UI with graph visualization (React + D3.js)

---

## 📊 Expected Impact: Runtime Knowledge Graph

### Success Metrics (Baseline → Phase 1 → Phase 4)

| Metric | Today | MVP (8 wks) | Production |
|--------|-------|-------------|------------|
| **Time to diagnose connectivity** | 2-4 hrs | 5 min | 30 sec |
| **Bug reproduction rate** | 40% | 80% | 95% |
| **Config errors prevented** | 0% | 0% | 95% |
| **MTTR (Mean Time to Resolution)** | 2-4 days | 4-8 hrs | 1-2 hrs |

**Key Benefits:**
- 🚀 5-10x faster debugging (hours → minutes)
- 🎯 Snapshot-based bug reproduction (no more "can't repro")
- 🛡️ Preventive validation (catch errors before deployment)

---

## 🎓 Lessons Learned

### What Worked Well
✅ **Incremental approach** - 32-week plan kept scope manageable  
✅ **Automation first** - scripts for extraction reduced manual work  
✅ **Standards-based** - OWL/RDF enables tool ecosystem  
✅ **Test-driven docs** - validating links/examples caught errors early  

### Challenges Overcome
⚠️ **Scale** - 95K+ lines, needed organizational structure  
⚠️ **Consistency** - templates and linters maintained quality  
⚠️ **Maintenance** - provenance tracking shows what's auto vs. manual  

---

## 💬 Community Impact

### Open Source Contribution
- **Documentation Excellence** - Setting standards for Kubernetes ecosystem
- **Reproducible Methodology** - Other projects can adopt our tooling
- **Knowledge Graphs for Code** - Novel application of semantic web to DevOps

### Potential Publications
- Conference talk: "Knowledge Graphs for Cloud-Native Development"
- Blog series: "32 Weeks to Comprehensive Documentation"
- Research paper: "LLM-Assisted Development with RDF Ontologies"

---

## 🙏 Acknowledgments

### Tools & Technologies
- **RDFLib** - Python library for RDF manipulation
- **OWL/Turtle** - W3C standards for ontologies
- **SPARQL** - Query language for semantic data
- **MkDocs Material** - Beautiful documentation sites
- **tree-sitter** - Code parsing for metadata extraction

### Inspiration
- C4 Model, Architectural Decision Records, Semantic Web, RAG architectures

---

<!-- _class: lead -->

# Questions?

## Resources

📖 **Documentation:** `docs/`  
🔗 **Ontology:** `docs/ontology/`  
📊 **Queries:** `docs/ontology/examples/common-queries.sparql`  
🤖 **Scripts:** `docs/ontology/scripts/`  

## Get Involved

- Try the SPARQL queries
- Suggest new documentation areas
- Contribute to LLM integration POC

**Let's build knowledge-driven development together!**

---

<!-- _class: lead -->

# Appendix: Technical Deep Dive

*Additional slides for technical audience*

---

## Appendix A: Ontology Architecture

### Three-Tier Structure

1. **Handwritten Layer** (`schema/handwritten/`)
   - Curated class definitions
   - Property specifications
   - Controller instances with metadata
   - Traffic flow instances

2. **Extracted Layer** (`schema/extracted/`)
   - Auto-generated from source code
   - Test coverage metrics
   - Documentation links
   - Git metadata

---

## Appendix A: Ontology Architecture (cont.)

3. **Merged Layer** (`schema/merged/`)
   - Combines handwritten + extracted
   - Conflict resolution (handwritten wins)
   - Provenance tracking (Dublin Core)
   - Single source of truth (1,611 triples)

### Merge Strategy
```python
for triple in extracted_graph:
    if triple in handwritten_graph:
        # Conflict: skip extracted, use handwritten
        conflicts.append(triple)
    else:
        # Augmentation: add extracted data
        merged_graph.add(triple)
        augmentations.append(triple)
```

---

## Appendix B: Metadata Extraction Pipeline

```mermaid
graph TD
    A[Go Source Code] -->|tree-sitter| B[AST Parsing]
    B --> C[Controller Metadata]
    C --> D[RDF Generation]
    
    E[CRD YAML] -->|PyYAML| F[Schema Parsing]
    F --> G[CRD Metadata]
    G --> D
    
    H[E2E Tests] -->|Regex| I[Test Parsing]
    I --> J[Coverage Metadata]
    J --> D
    
    K[Markdown Docs] -->|Frontmatter| L[Doc Metadata]
    L --> D
    
    D --> M[Extracted RDF]
    N[Handwritten RDF] --> O[Merge Script]
    M --> O
    O --> P[Merged Ontology]
```

---

## Appendix C: Example SPARQL Queries

### Find untested controllers
```sparql
SELECT ?controller ?label WHERE {
    ?controller a ovnk:Controller .
    ?controller rdfs:label ?label .
    FILTER NOT EXISTS { ?controller ovnk:hasE2ETest ?test }
}
ORDER BY ?label
```

### Calculate average test coverage by controller type
```sparql
SELECT ?type (AVG(?coverage) AS ?avgCoverage) WHERE {
    ?controller a ?type .
    ?controller ovnk:testCoverage ?coverage .
    FILTER(?type IN (ovnk:ClusterController, ovnk:ZoneController, ovnk:NodeController))
}
GROUP BY ?type
```

---

## Appendix D: Validation Pipeline

### 4-Phase Validation

1. **Syntax Validation** - RDFLib parsing
2. **Structural Validation** - Ontology declarations, imports
3. **Semantic Validation** - Classes, properties, domains, ranges
4. **Completeness Validation** - Expected counts, relationships

### Current Results
- ✅ 1,611 triples validated
- ✅ 29 controllers, 11 CRDs, 23 flows, 43 OVN resources
- ✅ 39 watches, 47 creates, 4 manages relationships
- ⚠️ 2 minor warnings (acceptable)

---

## Appendix E: Tooling Stack

### Extraction & Processing
- **tree-sitter-go** - Parse controller source code
- **PyYAML** - Parse CRD definitions
- **rdflib** - RDF graph manipulation
- **click** - CLI interfaces

### Validation & Quality
- **rdflib.plugins.sparql** - SPARQL query engine
- **markdownlint** - Markdown validation
- **pre-commit** - Git hooks for quality gates

---

## Appendix E: Tooling Stack (cont.)

### Documentation Site
- **MkDocs Material** - Documentation theme
- **mike** - Multi-version documentation
- **mermaid** - Diagram rendering
- **plantuml** - UML diagrams

### Future: LLM Integration
- **LangChain / LlamaIndex** - RAG frameworks
- **ChromaDB / Pinecone** - Vector databases
- **OpenAI / Anthropic APIs** - LLM providers
- **Jena Fuseki** - SPARQL endpoint

---

## Appendix F: Performance Metrics

### Extraction Performance
- Parse 26 controller files: ~12 seconds
- Parse 11 CRD definitions: ~2 seconds
- Parse 450+ test files: ~45 seconds
- Generate RDF triples: ~8 seconds
- **Total pipeline runtime: ~67 seconds**

### Query Performance (1,611 triples)
- Simple SELECT: <10ms
- Relationship traversal: <50ms
- Aggregations: <100ms
- Complex analytics: <500ms

*All queries sub-second on laptop (no database needed)*

---

## Appendix G: Storage & Scalability

### Current Size
- Handwritten ontology: ~3,500 lines Turtle
- Extracted metadata: ~15,000 triples (compressed)
- Merged ontology: ~150KB (Turtle), ~400KB (RDF/XML)
- Total documentation: ~12MB

### Scaling Projections
- **10x controllers (290):** ~15,000 triples → GraphDB recommended
- **100x triples (160K):** SPARQL endpoint required
- **LLM embeddings:** ~500MB vector database
- **Full text search:** Elasticsearch integration

---

## Appendix H: ROI Analysis

### Time Investment
- 32 weeks × 10 hours/week = **320 hours total**
- Automation scripts: 80 hours
- Documentation writing: 180 hours
- Ontology design: 40 hours
- Validation & testing: 20 hours

### Time Saved (Annual)
- Onboarding (4 new devs/year): 6 weeks → 2 weeks = **16 weeks saved**
- Bug investigation (10 incidents/year): 8h → 2h each = **60 hours saved**
- Architecture reviews: 4h → 1h each (monthly) = **36 hours saved**

**ROI: 320 hours invested → 700+ hours saved annually**

---

## Appendix I: Runtime Knowledge Graph Architecture

### Neo4j Property Graph Model

**Node Labels** (from OWL classes):
- `:Pod`, `:Service`, `:NetworkPolicy`, `:EgressIP`
- `:LogicalSwitchPort`, `:LogicalSwitch`, `:LogicalRouter`
- `:NAT`, `:ACL`, `:LoadBalancer`

**Relationships** (from OWL properties):
- `(:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)`
- `(:NetworkPolicy)-[:APPLIES_TO]->(:Pod)`
- `(:LogicalRouter)-[:HAS_NAT]->(:NAT)`
- `(:Pod)-[:FLOWS_THROUGH]->(:Switch)-[:CONNECTED_TO]->(:Router)`

**Runtime State:**
- Actual UUIDs, IPs, names from live cluster
- Temporal dimension (events, transactions)
- Metrics (latency, drops, failures)

---

## Appendix J: LLM Integration Tech Stack

### Recommended Tools

**LLM Providers:**
- Claude Sonnet 4.6 (cost-effective, $0.003/1k tokens)
- Claude Opus 4.7 (complex reasoning, $0.015/1k tokens)
- GPT-4 Turbo (alternative, $0.01/1k tokens)

**Frameworks:**
- LangChain (agent orchestration, tool calling)
- ChromaDB (vector embeddings for docs)
- FastAPI (REST API for debugging queries)

**Architecture:**
- Hybrid: Symbolic templates + Graph-RAG + Agentic
- Safety: Read-only queries, input validation
- Cost control: Cache queries, fallback to templates

---

<!-- _class: lead -->

# Thank You!

**Questions, ideas, or want to contribute?**

Let's make knowledge-driven development a reality.
