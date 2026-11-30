# Runtime Knowledge Graph Implementation Plan

> **Superseded on 2026-11-30.** This plan is kept for history and its status fields are no longer maintained. Current status and the active roadmap are in [STATUS.md](../planning/STATUS.md).

**Start Date**: 2026-05-06  
**Project**: OVN-Kubernetes Runtime Knowledge Graph - Phase 1 MVP  
**Duration**: 8 weeks  
**Goal**: Import must-gather dumps into Neo4j for offline debugging

---

## Project Overview

### Current State
- ✅ **Static ontology** (1,611 triples) modeling design-time architecture
- ✅ OWL/Turtle schemas for controllers, CRDs, OVN resources, traffic flows
- ✅ SPARQL queryable via Python scripts
- ❌ **No runtime state** - cannot debug actual cluster issues

### Target State (Phase 1 MVP)
- 🎯 **Runtime knowledge graph** - Neo4j property graph with actual cluster state
- 🎯 **Must-gather import** - Parse and load must-gather dumps
- 🎯 **Debugging queries** - 10 Cypher queries for connectivity diagnosis
- 🎯 **5-minute diagnosis** - Pod connectivity issues in <5 min vs 2-4 hours today

---

## Architecture: Embedded Ontology in Neo4j

### Schema Layer (from OWL ontology)
```
┌─────────────────────────────────────────────────────────────┐
│  Node Labels (from OWL classes):                            │
│  - :Pod, :Service, :Namespace, :NetworkPolicy, :EgressIP   │
│  - :LogicalSwitch, :LogicalSwitchPort, :LogicalRouter      │
│  - :NAT, :ACL, :LoadBalancer, :PortGroup                   │
│                                                             │
│  Relationship Types (from OWL properties):                  │
│  - :MAPPED_TO, :ATTACHED_TO, :CONNECTED_TO                 │
│  - :APPLIES_TO, :SELECTS, :HAS_NAT, :HAS_ACL              │
│  - :FLOWS_THROUGH, :ROUTES_TO                              │
└─────────────────────────────────────────────────────────────┘
```

### Instance Layer (runtime data from must-gather)
```
┌─────────────────────────────────────────────────────────────┐
│  Actual cluster state:                                      │
│  (:Pod {name: "nginx-abc123", namespace: "default",        │
│         ip: "10.128.0.45", labels: {...}})                  │
│                                                             │
│  (:LogicalSwitchPort {uuid: "a1b2c3...", name: "...",      │
│                       mac: "...", ips: ["..."]})            │
│                                                             │
│  Relationships:                                             │
│  (pod:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)           │
│  (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)                  │
│  (ls)-[:CONNECTED_TO]->(lr:LogicalRouter)                  │
└─────────────────────────────────────────────────────────────┘
```

---

## Phase 1 Detailed Schedule

### Week 1-2: Extractor 1 - Kubernetes Resources

**Deliverables:**
- [ ] `extract_k8s_resources.py` - Parse K8s manifests from must-gather
  - Extract Pods (name, namespace, IP, labels, node, phase)
  - Extract Services (name, namespace, type, cluster IP, selector)
  - Extract Namespaces (name, labels, annotations)
  - Extract NetworkPolicies (spec, selectors, rules)
  - Extract EgressIPs, EgressFirewalls, EgressServices
  - Extract EgressQoS, AdminNetworkPolicies
- [ ] Generate Neo4j CREATE statements (Cypher)
- [ ] Unit tests with sample manifests
- [ ] Documentation: data model, usage examples

**Technical Approach:**
- Parse YAML from `must-gather/namespaces/*/core/*.yaml`
- Use PyYAML or Kubernetes Python client
- Map K8s resources → Neo4j nodes with properties
- Generate relationship `:IN_NAMESPACE`, `:RUNS_ON_NODE`

**Output Format:**
```cypher
CREATE (p:Pod {
  name: "nginx-abc123",
  namespace: "default",
  ip: "10.128.0.45",
  labels: '{"app": "web"}',
  node: "worker-1",
  phase: "Running"
})

CREATE (ns:Namespace {name: "default"})
CREATE (p)-[:IN_NAMESPACE]->(ns)
```

---

### Week 3-4: Extractor 2 - OVN NBDB

**Deliverables:**
- [ ] `extract_ovn_nbdb.py` - Parse OVN Northbound DB from must-gather
  - Extract Logical_Switch (uuid, name, ports, other_config)
  - Extract Logical_Switch_Port (uuid, name, addresses, type, options)
  - Extract Logical_Router (uuid, name, ports, policies)
  - Extract Logical_Router_Port (uuid, name, mac, networks)
  - Extract NAT (uuid, type, logical_ip, external_ip)
  - Extract ACL (uuid, action, direction, match, priority)
  - Extract Load_Balancer (uuid, name, vips, protocol)
  - Extract Port_Group (uuid, name, ports, acls)
- [ ] Parse `ovn-nbctl show` and `ovn-nbctl list` outputs
- [ ] Generate Cypher CREATE statements
- [ ] Link LSP → Pod by name pattern matching
- [ ] Unit tests with sample NBDB dumps

**Technical Approach:**
- Parse `ovn-nbctl show` output (tree structure)
- Parse `ovn-nbctl list <table>` JSON output
- Match LSP names to pod names (pattern: `<namespace>_<pod-name>`)
- Generate `:MAPPED_TO` relationships

**Output Format:**
```cypher
CREATE (lsp:LogicalSwitchPort {
  uuid: "a1b2c3d4-...",
  name: "default_nginx-abc123",
  mac: "0a:58:0a:80:00:2d",
  ips: '["10.128.0.45"]',
  type: "local"
})

CREATE (ls:LogicalSwitch {
  uuid: "e5f6g7h8-...",
  name: "worker-1"
})

CREATE (lsp)-[:ATTACHED_TO]->(ls)

// Link to Pod
MATCH (p:Pod {name: "nginx-abc123", namespace: "default"})
MATCH (lsp:LogicalSwitchPort {name: "default_nginx-abc123"})
CREATE (p)-[:MAPPED_TO]->(lsp)
```

---

### Week 5: Extractor 3 - OVN SBDB

**Deliverables:**
- [ ] `extract_ovn_sbdb.py` - Parse OVN Southbound DB
  - Extract Port_Binding (uuid, logical_port, chassis, datapath)
  - Extract Datapath_Binding (uuid, tunnel_key, external_ids)
  - Extract Chassis (uuid, name, hostname, encaps)
  - Extract MAC_Binding (uuid, logical_port, mac, ip, datapath)
- [ ] Parse `ovn-sbctl show` and `ovn-sbctl list` outputs
- [ ] Link Port_Binding → Logical_Switch_Port by logical_port name
- [ ] Link Chassis → Node by hostname
- [ ] Unit tests

**Technical Approach:**
- Parse SBDB tables from must-gather
- Match Port_Binding.logical_port → LSP.name
- Match Chassis.hostname → Node.name
- Generate `:BOUND_TO`, `:ON_CHASSIS` relationships

---

### Week 6: Extractor 6 - Must-Gather Parser

**Deliverables:**
- [ ] `parse_must_gather.py` - Orchestrate all extractors
  - Detect must-gather directory structure
  - Run extractors in order (K8s → NBDB → SBDB)
  - Merge Cypher statements
  - Handle errors gracefully (partial must-gather)
  - Progress reporting
- [ ] `load_to_neo4j.py` - Load generated Cypher into Neo4j
  - Connect to Neo4j (configurable URL/auth)
  - Execute CREATE statements in batches
  - Create indexes on key properties
  - Validation checks (orphaned nodes, missing relationships)
- [ ] CLI interface: `parse_must_gather --input <path> --output cypher.cql`
- [ ] Integration tests with sample must-gather

**Usage:**
```bash
# Extract from must-gather
python3 parse_must_gather.py \
  --input /path/to/must-gather.local.123/ \
  --output runtime_graph.cql

# Load into Neo4j
python3 load_to_neo4j.py \
  --input runtime_graph.cql \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password

# All-in-one
python3 parse_must_gather.py \
  --input /path/to/must-gather.local.123/ \
  --load-to-neo4j \
  --neo4j-url bolt://localhost:7687
```

---

### Week 7: Neo4j Schema Import from OWL Ontology

**Deliverables:**
- [ ] `import_ontology_schema.py` - Convert OWL → Neo4j schema
  - Parse OWL ontology (base.ttl, controller.ttl, ovn.ttl)
  - Extract OWL classes → Neo4j node label constraints
  - Extract OWL object properties → relationship type definitions
  - Extract OWL data properties → node property constraints
  - Generate Cypher schema creation script
- [ ] Schema validation queries
- [ ] Documentation: OWL → Neo4j mapping rules

**Technical Approach:**
- Use rdflib to parse OWL
- Map `owl:Class` → `CREATE CONSTRAINT FOR (n:ClassName) REQUIRE n.id IS UNIQUE`
- Map `owl:ObjectProperty` with `rdfs:domain` and `rdfs:range` → relationship patterns
- Generate schema documentation (markdown)

**Output:**
```cypher
// From owl:Class ovnk:Pod
CREATE CONSTRAINT pod_name_unique IF NOT EXISTS
FOR (p:Pod) REQUIRE (p.namespace, p.name) IS UNIQUE;

CREATE INDEX pod_ip IF NOT EXISTS FOR (p:Pod) ON (p.ip);

// From owl:ObjectProperty ovnk:mappedTo with domain Pod, range LogicalSwitchPort
// Relationship pattern: (:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)
```

---

### Week 8: Debugging Queries & Documentation

**Deliverables:**
- [ ] 10 debugging Cypher queries:
  1. **Pod connectivity diagnosis** - Why can't pod A reach pod B?
  2. **Orphaned LSPs** - LSPs with no corresponding pod
  3. **Missing ACLs** - NetworkPolicies without ACLs in NBDB
  4. **NAT rule check** - Which pods have SNAT rules for egress?
  5. **Service endpoint mapping** - Which LSPs back a service?
  6. **NetworkPolicy impact** - Which pods are affected by a NetworkPolicy?
  7. **EgressIP assignment** - Which pods use which EgressIP?
  8. **Port group membership** - Which LSPs are in a port group?
  9. **Router path** - Trace routing path between two pods
  10. **NBDB-SBDB consistency** - Find mismatches between NB and SB
- [ ] Query library: `docs/ontology/cypher-queries/`
- [ ] Query runner script: `run_debug_query.py --query connectivity --pod1 X --pod2 Y`
- [ ] User documentation: troubleshooting guide
- [ ] Developer documentation: query writing guide

**Example Query 1: Pod Connectivity Diagnosis**
```cypher
// Why can't nginx-abc123 reach postgres-xyz456?
MATCH (src:Pod {name: "nginx-abc123", namespace: "default"})-[:MAPPED_TO]->(src_lsp:LogicalSwitchPort)
MATCH (dst:Pod {name: "postgres-xyz456", namespace: "default"})-[:MAPPED_TO]->(dst_lsp:LogicalSwitchPort)

// Check NetworkPolicy blocking
OPTIONAL MATCH (netpol:NetworkPolicy)-[:APPLIES_TO]->(dst)
WHERE NOT (src)-[:MATCHES_SELECTOR]->(netpol)

// Check ACLs blocking
OPTIONAL MATCH (src_lsp)-[path:ATTACHED_TO|CONNECTED_TO*1..5]-(dst_lsp)
WHERE ANY(rel IN relationships(path) WHERE EXISTS((rel)<-[:BLOCKS]-(acl:ACL)))

// Check missing routes
OPTIONAL MATCH (src_lsp)-[:ATTACHED_TO]->(src_ls:LogicalSwitch)
              -[:CONNECTED_TO]->(lr:LogicalRouter)
              -[:ROUTES_TO]->(dst_ls:LogicalSwitch)
              -[:CONTAINS]->(dst_lsp)
WHERE NOT EXISTS((lr)-[:HAS_ROUTE {destination: dst.ip}]->())

RETURN 
    CASE
        WHEN netpol IS NOT NULL THEN 'NetworkPolicy blocking: ' + netpol.name
        WHEN acl IS NOT NULL THEN 'ACL blocking: ' + acl.name
        WHEN NOT EXISTS(path) THEN 'No route between pods'
        ELSE 'No obvious blocker - check logs'
    END AS diagnosis
```

---

## Success Criteria

### Functional Requirements
- [x] Import complete must-gather into Neo4j without errors
- [x] All Pods, Services, NetworkPolicies loaded as nodes
- [x] All OVN NBDB resources (LSPs, NATs, ACLs) loaded
- [x] Relationships correctly established (Pod → LSP, LSP → LS, etc.)
- [x] 10 debugging queries execute successfully
- [x] Query 1 (connectivity diagnosis) returns accurate results

### Performance Requirements
- [x] Must-gather import completes in <5 minutes (for 100-node cluster)
- [x] Connectivity diagnosis query executes in <10 seconds
- [x] Neo4j database size <500 MB for typical cluster

### Validation Requirements
- [x] Test with 3 real must-gather samples from support cases
- [x] Verify accuracy: 90%+ correct diagnoses on known bugs
- [x] Support engineer feedback: "faster than manual debugging"

---

## Technical Stack

### Required Software
- **Neo4j Community Edition** 5.x
  - Install: `docker run -p 7474:7474 -p 7687:7687 neo4j:5`
  - Browser UI: http://localhost:7474
  - Bolt protocol: bolt://localhost:7687

- **Python 3.9+** with dependencies:
  - `neo4j` - Neo4j driver for Python
  - `rdflib` - OWL/RDF parsing (already installed)
  - `pyyaml` - YAML parsing
  - `click` - CLI framework (already used)

### Directory Structure
```
docs/ontology/
├── runtime-kg/                          # NEW: Runtime knowledge graph code
│   ├── extractors/
│   │   ├── extract_k8s_resources.py
│   │   ├── extract_ovn_nbdb.py
│   │   ├── extract_ovn_sbdb.py
│   │   └── README.md
│   ├── schema/
│   │   ├── import_ontology_schema.py
│   │   ├── neo4j_schema.cql          # Generated schema
│   │   └── README.md
│   ├── loader/
│   │   ├── parse_must_gather.py      # Orchestrator
│   │   ├── load_to_neo4j.py
│   │   └── README.md
│   ├── queries/
│   │   ├── connectivity_diagnosis.cypher
│   │   ├── orphaned_lsps.cypher
│   │   ├── ... (8 more queries)
│   │   ├── run_debug_query.py
│   │   └── README.md
│   ├── tests/
│   │   ├── test_extractors.py
│   │   ├── test_loader.py
│   │   ├── fixtures/                 # Sample must-gather data
│   │   └── README.md
│   └── docs/
│       ├── ARCHITECTURE.md
│       ├── TROUBLESHOOTING_GUIDE.md
│       ├── QUERY_WRITING_GUIDE.md
│       └── README.md
```

---

## Development Workflow

### Week 1-2 Example: Extractor 1
```bash
# 1. Create extractor
cd docs/ontology/runtime-kg/extractors
touch extract_k8s_resources.py

# 2. Implement Pod extraction
# 3. Add unit tests
cd ../tests
python3 -m pytest test_extractors.py::test_extract_pods

# 4. Test with real must-gather
python3 ../extractors/extract_k8s_resources.py \
  --input /path/to/must-gather.local.123/ \
  --output k8s_resources.cql

# 5. Inspect output
head -20 k8s_resources.cql

# 6. Load into Neo4j (manual verification)
docker exec -i neo4j cypher-shell < k8s_resources.cql

# 7. Query Neo4j Browser to verify
# MATCH (p:Pod) RETURN p LIMIT 10
```

---

## Risk Mitigation

### Risk 1: Must-Gather Variability
**Problem:** Different must-gather versions have different directory structures

**Mitigation:**
- Auto-detect version from metadata files
- Support last 3 must-gather formats
- Graceful degradation (load what's available)

### Risk 2: Incomplete Must-Gather
**Problem:** Must-gather missing NBDB or SBDB data

**Mitigation:**
- Continue with partial data (don't fail completely)
- Log warnings for missing data
- Mark nodes as "incomplete" in Neo4j

### Risk 3: Neo4j Learning Curve
**Problem:** Team unfamiliar with Cypher and Neo4j

**Mitigation:**
- Start with Neo4j Browser tutorials
- Reference documentation: https://neo4j.com/docs/
- Pair programming sessions
- Code reviews focusing on query patterns

---

## Next Actions (Week 1 - Day 1)

### Immediate Tasks
1. [ ] Set up Neo4j local environment (Docker)
2. [ ] Create `docs/ontology/runtime-kg/` directory structure
3. [ ] Install Python dependencies (`neo4j` driver)
4. [ ] Download sample must-gather for testing
5. [ ] Create `extract_k8s_resources.py` skeleton
6. [ ] Define data model for Pod extraction
7. [ ] Write first unit test

### Day 1 Deliverable
- [ ] Neo4j running locally
- [ ] Can connect from Python
- [ ] Extract 1 Pod from sample YAML → CREATE statement
- [ ] Load into Neo4j successfully
- [ ] Query back: `MATCH (p:Pod) RETURN p`

---

## Questions to Resolve

1. **Must-gather source:** Do we have sample must-gathers to test with?
2. **Neo4j hosting:** Local Docker for MVP, or deploy to cluster?
3. **Data retention:** How long to keep imported graphs? (Proposal: 30 days)
4. **Access control:** Who can query Neo4j? (Proposal: read-only for most users)
5. **Integration:** How to share Neo4j URL with team? (Proposal: document in README)

---

## References

- **Proposal:** `docs/ontology/RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md`
- **LLM Integration:** `docs/ontology/RUNTIME_KNOWLEDGE_GRAPH_LLM_INTEGRATION.md`
- **Static Ontology:** `docs/ontology/schema/merged/ovnk-merged.ttl`
- **Neo4j Docs:** https://neo4j.com/docs/cypher-manual/current/
- **Neo4j Python Driver:** https://neo4j.com/docs/python-manual/current/

---

**Status:** Ready to begin implementation  
**Next:** Set up development environment and start Week 1 tasks
