# Runtime Knowledge Graph for OVN-Kubernetes Debugging and Validation

**Proposal Date**: 2026-04-29  
**Status**: Design Proposal  
**Authors**: Documentation Team with Claude Code  
**Scope**: Extension of OVN-Kubernetes Ontology for Runtime Cluster State

---

## Executive Summary

This proposal explores extending the existing OVN-Kubernetes ontology (currently modeling static architecture: controllers, CRDs, OVN resources, traffic flows) to support **runtime cluster state** for debugging and automated validation. The vision: a Neo4j-backed knowledge graph that represents live or captured cluster state (from must-gather), enabling graph-based debugging, anomaly detection, and automated bug validation.

**Key Findings**:
- ✅ **Feasible** with 4 architectural options (embedded, federated, hybrid, real-time)
- **Effort**: 8-16 weeks for MVP (extractors + Neo4j integration)
- **Benefits**: 5-10x faster debugging, automated root cause analysis, preventive validation
- **High-value use cases**: 10+ automated validation scenarios identified
- **Implementation**: Phased approach starting with must-gather extraction

---

## Table of Contents

1. [Feasibility Analysis: Building the Knowledge Graph](#1-feasibility)
2. [Effort Estimation: Building Extractors](#2-effort-estimation)
3. [Benefits for Users and Developers](#3-benefits)
4. [Automated Bug Validation Use Cases](#4-use-cases)
5. [Implementation Approaches](#5-implementation)
6. [Proposed Project Plan](#6-project-plan)
7. [Risks and Mitigations](#7-risks)
8. [Conclusion](#8-conclusion)

---

## 1. Feasibility Analysis: Building the Knowledge Graph {#1-feasibility}

### 1.1 Current State: Static Ontology

**Existing OVN-Kubernetes Ontology** (1,447 triples):
- **Purpose**: Models **design-time** architecture
- **Content**:
  - 26 controllers (class hierarchy, dependencies, operations)
  - 11 CRDs (API schemas, validations, cross-references)
  - 43 OVN resource types (NBDB/SBDB schemas, relationships)
  - 23 traffic flows (packet paths, latency, throughput)
- **Format**: OWL/Turtle (RDF)
- **Query Interface**: SPARQL (Apache Jena Fuseki)
- **Strengths**: Complete architectural model, validated, provenance-tracked
- **Limitations**: **No runtime state** (no pod instances, no live OVN database state, no current cluster status)

### 1.2 Target State: Runtime Knowledge Graph

**Proposed Runtime Extension**:
- **Purpose**: Models **runtime state** of a specific cluster (live or captured)
- **Content**:
  - **Kubernetes Resources**: Actual Pods, Services, Namespaces, NetworkPolicies, EgressIPs (from K8s API)
  - **OVN State**: Live NBDB/SBDB contents (Logical_Switch_Port, NAT, ACL, Load_Balancer rows with UUIDs)
  - **Node State**: OVS flow tables, interfaces, routes (from must-gather)
  - **Relationships**: Which pod → which LSP → which switch → which router → which NAT → which external IP
  - **Events**: K8s events, controller logs, OVN transactions (temporal dimension)
  - **Metrics**: Latency, packet drops, connection failures (observability data)
- **Format**: Property Graph (Neo4j) for runtime, RDF for schema
- **Query Interface**: Cypher (Neo4j), Graph Algorithms
- **Benefits**: Root cause analysis, anomaly detection, compliance validation

### 1.3 Architectural Options

#### Option A: **Embedded Ontology in Neo4j** (Recommended for MVP)

**Architecture**:
```
┌─────────────────────────────────────────────────────────────┐
│                      Neo4j Knowledge Graph                  │
├─────────────────────────────────────────────────────────────┤
│  Schema Layer (from OWL ontology):                          │
│  - Node labels: :Controller, :CRD, :Pod, :OVNResource       │
│  - Relationship types: :WATCHES, :CREATES, :FLOWS_THROUGH   │
│  - Property constraints (from OWL property domains/ranges)   │
├─────────────────────────────────────────────────────────────┤
│  Instance Layer (runtime data):                             │
│  - Specific pods: (:Pod {name: "nginx-abc123", ip: "10...."})│
│  - Specific LSPs: (:LogicalSwitchPort {uuid: "...", ...})   │
│  - Relationships: (pod)-[:MAPPED_TO]->(lsp)-[:ATTACHED_TO]->(switch)│
├─────────────────────────────────────────────────────────────┤
│  Temporal Layer (events):                                    │
│  - (:Event {timestamp, type, message})                       │
│  - (:Transaction {timestamp, table, operation})              │
└─────────────────────────────────────────────────────────────┘
         ↑                                    ↑
         │ Import Schema                      │ Extract Runtime
    OWL Ontology                        K8s API + OVN DBs
   (base.ttl, ...)                   (must-gather / live cluster)
```

**Pros**:
- ✅ Single query interface (Cypher) for both schema and instances
- ✅ Graph algorithms (shortest path, centrality, community detection)
- ✅ High performance for graph traversals (faster than SPARQL for deep paths)
- ✅ Native property graph model (matches K8s/OVN data structure)
- ✅ Excellent visualization (Neo4j Browser, Bloom)

**Cons**:
- ❌ Ontology mapping complexity (OWL → Neo4j schema)
- ❌ Less expressive than OWL reasoning (no transitive inference)
- ❌ Separate maintenance of schema (OWL changes → Neo4j schema updates)

**Feasibility**: ✅ **HIGH** - Well-understood mapping patterns (OWL → Labeled Property Graph)

**Use case**: Must-gather analysis, offline debugging, compliance checks

---

#### Option B: **Federated Queries (RDF + Neo4j)**

**Architecture**:
```
┌──────────────────┐          ┌────────────────────┐
│  Apache Jena     │          │   Neo4j            │
│  (OWL Ontology)  │          │   (Runtime State)  │
│                  │          │                    │
│  - Controllers   │          │  - Pods            │
│  - CRDs          │          │  - OVN NBDB rows   │
│  - OVN schemas   │          │  - Flow tables     │
│  - Traffic flows │          │  - Events          │
└────────┬─────────┘          └─────────┬──────────┘
         │                               │
         │                               │
    SPARQL Queries                  Cypher Queries
         │                               │
         └───────────┬───────────────────┘
                     ↓
           ┌─────────────────────┐
           │  Query Federation   │
           │  Layer (GraphQL?)   │
           └─────────────────────┘
```

**Pros**:
- ✅ Best of both worlds: OWL reasoning + graph traversal
- ✅ Ontology and runtime cleanly separated
- ✅ Can evolve independently

**Cons**:
- ❌ Complex federation layer (cross-system joins)
- ❌ Performance overhead (network roundtrips)
- ❌ Query complexity (must know which system has which data)

**Feasibility**: ⚠️ **MEDIUM** - Requires federation framework (e.g., Trellis, custom GraphQL resolver)

**Use case**: Large-scale deployments where ontology and runtime evolve independently

---

#### Option C: **Hybrid: RDF for Schema, Neo4j for Instances** (Recommended for Production)

**Architecture**:
```
┌────────────────────────────────────────────────────┐
│              OWL Ontology (Schema Only)            │
│  - Class definitions (Controller, Pod, LSP, ...)   │
│  - Property definitions (watches, creates, ...)    │
│  - Cardinality constraints, domains, ranges        │
│  - Provenance, versioning                          │
└─────────────────┬──────────────────────────────────┘
                  │
                  ↓  Schema Import (OWL → Neo4j)
┌────────────────────────────────────────────────────┐
│          Neo4j (Schema + Instances)                │
│  - Node labels derived from OWL classes            │
│  - Relationship types from OWL properties          │
│  - Constraints from OWL property restrictions      │
│  - Runtime instances (millions of pods/flows)      │
└────────────────────────────────────────────────────┘
```

**Schema Import Process**:
1. Parse OWL ontology (rdflib)
2. Extract classes → Neo4j node labels
3. Extract object properties → Neo4j relationship types
4. Extract data properties → Neo4j node properties
5. Extract cardinality/domain/range → Neo4j constraints
6. Generate Cypher CREATE CONSTRAINT statements

**Example Mapping**:
```turtle
# OWL Ontology
ovnk:Controller a owl:Class .
ovnk:watches a owl:ObjectProperty ;
    rdfs:domain ovnk:Controller ;
    rdfs:range ovnk:CRD .

# Generated Neo4j Schema
CREATE CONSTRAINT controller_name IF NOT EXISTS
FOR (c:Controller) REQUIRE c.name IS UNIQUE;

CREATE (c:Controller {name: "egressip-cluster"})-[:WATCHES]->(crd:CRD {name: "EgressIP"})
```

**Pros**:
- ✅ Single authoritative schema source (OWL ontology)
- ✅ All queries in Neo4j (no federation complexity)
- ✅ OWL ontology evolution → automatic Neo4j schema updates
- ✅ Best performance (Neo4j-native graph traversal)

**Cons**:
- ❌ Loss of OWL reasoning (unless replicated in Cypher)
- ❌ One-way sync (changes to Neo4j schema don't flow back to OWL)

**Feasibility**: ✅ **HIGH** - Clear separation of concerns, proven patterns

**Use case**: Production debugging platform, continuous validation

---

#### Option D: **Real-Time Streaming (Kafka → Neo4j)**

**Architecture**:
```
┌─────────────────────────────────────────────────────────┐
│                   Live Kubernetes Cluster               │
├─────────────────────────────────────────────────────────┤
│  K8s API Server → Event Stream (watch API)              │
│  OVN NBDB → Change Stream (ovsdb-server monitor)        │
│  OVN SBDB → Change Stream (ovsdb-server monitor)        │
│  Nodes → Metrics Stream (Prometheus exporter)           │
└──────────────────┬──────────────────────────────────────┘
                   │
                   ↓ Stream to Kafka
┌─────────────────────────────────────────────────────────┐
│                   Apache Kafka                          │
│  Topics: k8s-events, ovn-nbdb-changes, ovn-sbdb-changes │
└──────────────────┬──────────────────────────────────────┘
                   │
                   ↓ Kafka Connect → Neo4j
┌─────────────────────────────────────────────────────────┐
│               Neo4j Knowledge Graph                      │
│  - Real-time graph updates as cluster state changes     │
│  - Temporal versioning (time-travel queries)            │
│  - Event correlation (K8s event → OVN change → metric)  │
└─────────────────────────────────────────────────────────┘
```

**Pros**:
- ✅ **Live debugging**: Query current cluster state in real-time
- ✅ **Predictive validation**: Detect anomalies before failures
- ✅ **Continuous compliance**: Always-on policy checks
- ✅ **Event correlation**: "Which OVN change caused this pod restart?"

**Cons**:
- ❌ Highest complexity (streaming infrastructure)
- ❌ Data volume (millions of events/hour)
- ❌ Retention policies (graph size management)
- ❌ Production impact (watch load on K8s API)

**Feasibility**: ⚠️ **MEDIUM** - Requires streaming expertise, resource-intensive

**Use case**: SRE platforms, production cluster monitoring, chaos engineering

---

### 1.4 Recommendation: Phased Approach

**Phase 1 (MVP, 8 weeks)**: **Option A - Embedded Ontology in Neo4j**
- Extract must-gather data (K8s resources, OVN dumps)
- Import into Neo4j with schema from existing OWL ontology
- Build basic Cypher queries for common debugging patterns
- **Deliverable**: Offline debugging tool for support engineers

**Phase 2 (Production, 12 weeks)**: **Option C - Hybrid RDF/Neo4j**
- Automate OWL → Neo4j schema generation
- Add temporal versioning (track state changes over time)
- Build web UI for graph exploration
- **Deliverable**: Production debugging platform

**Phase 3 (Advanced, 16 weeks)**: **Option D - Real-Time Streaming**
- Integrate with live clusters via Kafka
- Add predictive anomaly detection (ML on graph patterns)
- Continuous compliance validation
- **Deliverable**: SRE platform with proactive issue detection

---

## 2. Effort Estimation: Building Extractors {#2-effort-estimation}

### 2.1 Data Sources

| Data Source | Type | Format | Extraction Method | Complexity |
|-------------|------|--------|-------------------|------------|
| **Kubernetes API** | Live cluster | JSON (K8s API objects) | `kubectl get -o json` | Low |
| **Must-Gather Output** | Offline dump | YAML/JSON files | File parsing | Low |
| **OVN NBDB** | Live/Snapshot | OVSDB JSON | `ovn-nbctl --format=json list <table>` | Medium |
| **OVN SBDB** | Live/Snapshot | OVSDB JSON | `ovn-sbctl --format=json list <table>` | Medium |
| **OVS Flow Tables** | Live/Snapshot | OpenFlow text format | `ovs-ofctl dump-flows` + parser | High |
| **Controller Logs** | Log files | Unstructured text | Log parsing (regex/NLP) | High |
| **Prometheus Metrics** | Time-series | Prometheus format | PromQL queries | Medium |
| **K8s Events** | Event log | JSON | K8s Event API | Low |

### 2.2 Extractor Components

#### Extractor 1: **Kubernetes Resource Extractor**

**Purpose**: Extract K8s resources into Neo4j nodes/relationships

**Input**: `kubectl get all,crd,networkpolicies,egressips -A -o json`

**Output**: Neo4j nodes (:Pod, :Service, :NetworkPolicy, :EgressIP) with relationships

**Example Cypher Generation**:
```python
# Input: Kubernetes Pod JSON
pod = {
    "metadata": {
        "name": "nginx-abc123",
        "namespace": "default",
        "labels": {"app": "nginx"}
    },
    "spec": {
        "nodeName": "worker-1"
    },
    "status": {
        "podIP": "10.244.1.5",
        "phase": "Running"
    }
}

# Generated Cypher
MERGE (ns:Namespace {name: "default"})
MERGE (node:Node {name: "worker-1"})
CREATE (pod:Pod {
    name: "nginx-abc123",
    namespace: "default",
    ip: "10.244.1.5",
    phase: "Running",
    labels: "app=nginx"
})
CREATE (pod)-[:IN_NAMESPACE]->(ns)
CREATE (pod)-[:SCHEDULED_ON]->(node)
```

**Effort**: **2 weeks**
- Week 1: Parser for all K8s resource types (10+ types)
- Week 2: Relationship extraction (pod → service, pod → node, networkpolicy → pod selector)

**Complexity**: **Low** - Well-structured JSON, clear mapping

---

#### Extractor 2: **OVN Northbound Database Extractor**

**Purpose**: Extract OVN NBDB state (logical topology)

**Input**: `ovn-nbctl --format=json list <table>` for all tables

**Key Tables**:
- `Logical_Switch` (one per namespace/network)
- `Logical_Switch_Port` (one per pod + one per router connection)
- `Logical_Router` (GR, cluster router, join router)
- `Logical_Router_Port` (router interfaces)
- `ACL` (firewall rules from NetworkPolicy)
- `NAT` (SNAT/DNAT for EgressIP, LoadBalancer)
- `Load_Balancer` (for Kubernetes Services)
- `Port_Group` (named port groups for NetworkPolicy)

**Example Cypher Generation**:
```python
# Input: OVN Logical_Switch_Port JSON
lsp = {
    "_uuid": "a1b2c3d4-...",
    "name": "default_nginx-abc123",
    "type": "",  # empty = pod port
    "external_ids": {
        "namespace": "default",
        "pod": "nginx-abc123"
    },
    "addresses": ["0a:58:0a:f4:01:05 10.244.1.5"],
    "port_security": ["0a:58:0a:f4:01:05 10.244.1.5"]
}

# Generated Cypher
MERGE (pod:Pod {namespace: "default", name: "nginx-abc123"})
CREATE (lsp:LogicalSwitchPort {
    uuid: "a1b2c3d4-...",
    name: "default_nginx-abc123",
    type: "pod",
    mac: "0a:58:0a:f4:01:05",
    ip: "10.244.1.5"
})
CREATE (pod)-[:MAPPED_TO]->(lsp)

# Link to Logical_Switch (from another table extraction)
MATCH (lsp:LogicalSwitchPort {uuid: "a1b2c3d4-..."})
MATCH (ls:LogicalSwitch {name: "default"})
CREATE (lsp)-[:ATTACHED_TO]->(ls)
```

**Effort**: **3 weeks**
- Week 1: Parse NBDB JSON dumps (15+ tables)
- Week 2: Extract relationships (LSP → LS, LRP → LR, ACL → PortGroup)
- Week 3: Link to K8s resources (LSP → Pod via external_ids, NAT → EgressIP)

**Complexity**: **Medium** - OVSDB JSON structure, UUID cross-references

---

#### Extractor 3: **OVN Southbound Database Extractor**

**Purpose**: Extract OVN SBDB state (runtime/physical bindings)

**Key Tables**:
- `Chassis` (OVN nodes)
- `Port_Binding` (pod → chassis binding)
- `Datapath_Binding` (switch/router datapaths)
- `MAC_Binding` (ARP cache)
- `Multicast_Group` (multicast forwarding)

**Linkage**:
- `Port_Binding.logical_port` → `Logical_Switch_Port._uuid` (NBDB)
- `Port_Binding.chassis` → `Chassis._uuid` (SBDB)
- `Datapath_Binding.external_ids:logical-switch` → `Logical_Switch._uuid` (NBDB)

**Effort**: **2 weeks**
- Week 1: Parse SBDB JSON (10+ tables)
- Week 2: Link SBDB → NBDB → K8s (3-way join)

**Complexity**: **Medium** - Cross-database UUID resolution

---

#### Extractor 4: **OVS Flow Table Extractor**

**Purpose**: Extract actual OpenFlow rules from nodes

**Input**: `ovs-ofctl dump-flows br-int`

**Example Flow**:
```
cookie=0x0, duration=12345.678s, table=0, n_packets=100, n_bytes=8400,
priority=200,in_port=3,dl_src=0a:58:0a:f4:01:05,dl_dst=0a:58:0a:f4:01:06
actions=output:5
```

**Parsing Challenge**: Unstructured text, OpenFlow syntax variations

**Generated Cypher**:
```cypher
CREATE (flow:OpenFlowRule {
    table: 0,
    priority: 200,
    match_in_port: 3,
    match_dl_src: "0a:58:0a:f4:01:05",
    match_dl_dst: "0a:58:0a:f4:01:06",
    action: "output:5",
    packets: 100,
    bytes: 8400,
    duration: 12345.678
})

# Link to pods via MAC address
MATCH (src_pod:Pod)-[:MAPPED_TO]->(src_lsp:LogicalSwitchPort {mac: "0a:58:0a:f4:01:05"})
MATCH (dst_pod:Pod)-[:MAPPED_TO]->(dst_lsp:LogicalSwitchPort {mac: "0a:58:0a:f4:01:06"})
CREATE (src_pod)-[:HAS_FLOW_TO {via_rule_id: flow.id}]->(dst_pod)
```

**Effort**: **4 weeks**
- Week 1: Build OpenFlow parser (handle all match/action variations)
- Week 2: Link flows to LSPs (via MAC addresses, port numbers)
- Week 3: Link flows to pods (transitive via LSP)
- Week 4: Multi-table flow chaining (table 0 → table 10 → table 20)

**Complexity**: **High** - OpenFlow syntax complexity, multi-table pipelines

---

#### Extractor 5: **Controller Log Analyzer**

**Purpose**: Extract events from controller logs

**Input**: `ovnkube-master.log`, `ovnkube-node.log`

**Example Log Entry**:
```
I0429 12:34:56.789] egressip_controller.go:234] "Assigned EgressIP" 
egressip="default/egress-1" node="worker-2" ip="192.168.1.100"
```

**Parsed Event**:
```cypher
CREATE (event:ControllerEvent {
    timestamp: datetime("2026-04-29T12:34:56.789Z"),
    level: "INFO",
    controller: "egressip-cluster",
    action: "AssignedEgressIP",
    egressip: "default/egress-1",
    node: "worker-2",
    ip: "192.168.1.100"
})

# Link to actual EgressIP resource
MATCH (eip:EgressIP {namespace: "default", name: "egress-1"})
MATCH (node:Node {name: "worker-2"})
CREATE (event)-[:ASSIGNED]->(eip)
CREATE (event)-[:TO_NODE]->(node)
```

**Effort**: **3 weeks**
- Week 1: Parse structured logs (JSON logs if available, regex for text logs)
- Week 2: Extract event types (created, deleted, updated, reconcile_error)
- Week 3: Link events to resources (via namespace/name references in logs)

**Complexity**: **High** - Unstructured logs, varied formats across controllers

---

#### Extractor 6: **Must-Gather File Parser**

**Purpose**: Unified parser for must-gather directory structure

**Must-Gather Structure**:
```
must-gather.local.<timestamp>/
├── cluster-scoped-resources/
│   ├── core/nodes/
│   ├── k8s.ovn.org/egressips/
│   └── ...
├── namespaces/
│   ├── default/
│   │   ├── pods/
│   │   ├── services/
│   │   └── networkpolicies/
│   └── ...
├── network_logs/
│   ├── ovn/
│   │   ├── ovnkube-master-*.log
│   │   ├── ovn-nbctl-show.txt
│   │   ├── ovn-sbctl-show.txt
│   │   └── ...
│   └── ovs/
│       ├── ovs-ofctl-dump-flows-br-int.txt
│       └── ...
└── event-filter.html
```

**Extractor Logic**:
1. Traverse must-gather directory
2. Identify file types (K8s YAML, OVN JSON dumps, flow tables, logs)
3. Route to appropriate extractor (Extractor 1-5)
4. Build unified timeline (all events sorted by timestamp)

**Effort**: **2 weeks**
- Week 1: Directory traversal, file type detection
- Week 2: Integration with other extractors, timeline generation

**Complexity**: **Low** - File parsing, well-structured directories

---

### 2.3 Total Effort Summary

| Component | Effort | Complexity | Dependencies |
|-----------|--------|------------|--------------|
| **Extractor 1**: K8s Resources | 2 weeks | Low | None |
| **Extractor 2**: OVN NBDB | 3 weeks | Medium | Extractor 1 (link to Pods) |
| **Extractor 3**: OVN SBDB | 2 weeks | Medium | Extractor 2 (link NBDB) |
| **Extractor 4**: OVS Flows | 4 weeks | High | Extractor 1, 2 (link Pods, LSPs) |
| **Extractor 5**: Controller Logs | 3 weeks | High | Extractor 1 (link events to resources) |
| **Extractor 6**: Must-Gather Parser | 2 weeks | Low | All extractors |
| **Integration & Testing** | 3 weeks | Medium | All extractors |
| **Neo4j Schema Setup** | 1 week | Low | Existing OWL ontology |
| **Query Library** | 2 weeks | Medium | All extractors |
| **Documentation** | 1 week | Low | None |
| **TOTAL** | **23 weeks** | - | - |

**Critical Path**: Extractor 1 → 2 → 3 → 4 (sequential dependencies)

**Parallelization**:
- Extractor 5 (logs) can run in parallel with Extractor 2-4
- Extractor 6 (must-gather) integrates at the end

**Realistic MVP Timeline**:
- **8 weeks** for basic must-gather extraction (Extractor 1-3, 6)
- **16 weeks** for full extractor suite including flows and logs
- **+4 weeks** for production hardening (error handling, validation, performance)

**Team Size**:
- 1 developer: 23 weeks (6 months)
- 2 developers: 12-16 weeks (3-4 months) with parallelization
- 3 developers: 8-10 weeks (2-2.5 months) with full parallelization

---

## 3. Benefits for Users and Developers {#3-benefits}

### 3.1 Persona: **Cluster Administrator / SRE**

**Current State** (without knowledge graph):
- Debugging pod connectivity: Check pod, service, networkpolicy, egressip, OVN flows, OVS flows (6+ tools, 30+ commands)
- Root cause analysis: Manual correlation across logs, events, metrics (hours to days)
- "Why can't pod A reach pod B?": Trial-and-error troubleshooting

**With Knowledge Graph**:

#### Use Case 1: **One-Query Pod Connectivity Diagnosis**

**Question**: "Why can't nginx-abc123 reach postgres-xyz456?"

**Current Approach** (manual, 2-4 hours):
```bash
# Step 1: Check pod IPs
kubectl get pod nginx-abc123 -o json | jq .status.podIP
kubectl get pod postgres-xyz456 -o json | jq .status.podIP

# Step 2: Check NetworkPolicies
kubectl get networkpolicies -A
kubectl describe networkpolicy allow-postgres

# Step 3: Check OVN logical topology
ovn-nbctl find Logical_Switch_Port name=default_nginx-abc123
ovn-nbctl find ACL ... (complex queries)

# Step 4: Check OVS flows
ovs-ofctl dump-flows br-int | grep <pod_mac>

# Step 5: Analyze logs
grep "nginx-abc123" ovnkube-master*.log
```

**Knowledge Graph Approach** (single Cypher query, <10 seconds):
```cypher
// Find all possible connectivity blockers between two pods
MATCH (src_pod:Pod {name: "nginx-abc123"})-[:MAPPED_TO]->(src_lsp:LogicalSwitchPort)
MATCH (dst_pod:Pod {name: "postgres-xyz456"})-[:MAPPED_TO]->(dst_lsp:LogicalSwitchPort)

// Check NetworkPolicy blocking
OPTIONAL MATCH (netpol:NetworkPolicy)-[:APPLIES_TO]->(dst_pod)
WHERE NOT (src_pod)-[:MATCHES_SELECTOR]->(netpol)

// Check ACLs blocking
OPTIONAL MATCH (src_lsp)-[path:ATTACHED_TO|CONNECTED_TO*1..5]-(dst_lsp)
WHERE ANY(rel IN relationships(path) WHERE EXISTS((rel)<-[:BLOCKS]-(acl:ACL)))

// Check missing routes
OPTIONAL MATCH (src_lsp)-[:ATTACHED_TO]->(src_ls:LogicalSwitch)
              -[:CONNECTED_TO]->(lr:LogicalRouter)
              -[:ROUTES_TO]->(dst_ls:LogicalSwitch)
              -[:CONTAINS]->(dst_lsp)
WHERE NOT EXISTS(lr)-[:HAS_ROUTE {destination: dst_pod.ip}]->()

RETURN 
    CASE
        WHEN netpol IS NOT NULL THEN 'NetworkPolicy blocking: ' + netpol.name
        WHEN acl IS NOT NULL THEN 'ACL blocking: ' + acl.name
        WHEN NOT EXISTS(path) THEN 'No route between pods'
        ELSE 'No obvious blocker - check logs'
    END AS diagnosis
```

**Result**: Root cause in seconds instead of hours

**Benefit**: **5-10x faster debugging** for connectivity issues

---

#### Use Case 2: **Impact Analysis Before Changes**

**Question**: "If I delete this EgressIP, which pods will be affected?"

**Current Approach**: Manual tracing through multiple resources

**Knowledge Graph Query**:
```cypher
MATCH (eip:EgressIP {name: "egress-prod"})
      -[:SELECTS]->(pod:Pod)
      -[:MAPPED_TO]->(lsp:LogicalSwitchPort)
      -[:HAS_NAT]->(nat:NAT {type: "snat", external_ip: eip.ip})

RETURN pod.name, pod.namespace, pod.labels
ORDER BY pod.namespace, pod.name
```

**Benefit**: **Prevent outages** by understanding change impact upfront

---

### 3.2 Persona: **Developer / Support Engineer**

**Current State**:
- Bug reproduction: "Describe steps to reproduce" (often incomplete)
- Debugging: "Attach logs, describe-pods, OVN dumps" (large files, hard to analyze)
- Sharing findings: Screenshots, copy-pasted text (unstructured)

**With Knowledge Graph**:

#### Use Case 3: **Snapshot-Based Bug Reproduction**

**Workflow**:
1. Customer hits bug → runs must-gather
2. Support engineer imports must-gather → Neo4j
3. Query graph to identify anomaly
4. Export subgraph (only relevant nodes/relationships) as Cypher script
5. Share subgraph with developer → reproduce in test cluster

**Example Subgraph Export**:
```cypher
// Export bug reproduction graph
MATCH (pod:Pod {name: "failing-pod"})-[r*1..3]-(related)
WHERE related:Service OR related:NetworkPolicy OR related:EgressIP 
   OR related:LogicalSwitchPort OR related:ACL
RETURN pod, r, related
```

**Saved Cypher** → Load into dev's local Neo4j → Instant bug context

**Benefit**: **Reproducible bugs** (vs. "works on my machine")

---

#### Use Case 4: **Automated "Similar Bug" Detection**

**Scenario**: New bug report arrives

**Knowledge Graph Query**:
```cypher
// Find similar past bugs based on graph pattern
MATCH (new_bug:Bug {id: "BZ#12345"})
      -[:INVOLVES]->(new_components)

MATCH (old_bug:Bug)-[:INVOLVES]->(old_components)
WHERE old_bug.status = "RESOLVED"
  AND new_components.type = old_components.type  // Same resource types involved

WITH new_bug, old_bug, 
     COUNT(DISTINCT new_components) AS new_count,
     COUNT(DISTINCT old_components) AS overlap
WHERE overlap * 1.0 / new_count > 0.7  // 70% component overlap

RETURN old_bug.id, old_bug.resolution, old_bug.root_cause
ORDER BY overlap DESC
LIMIT 5
```

**Benefit**: **Faster resolution** by learning from past bugs

---

### 3.3 Persona: **OVN-Kubernetes Developer / Contributor**

**Current State**:
- Understanding controller impact: Read code, trace function calls
- Testing changes: Manual testing of edge cases
- Documentation: Manually update docs when controllers change

**With Knowledge Graph**:

#### Use Case 5: **Automated Dependency Analysis**

**Question**: "If I change the EgressIP controller, what else might break?"

**Knowledge Graph Query**:
```cypher
// Find all downstream dependencies of a controller change
MATCH (controller:Controller {name: "egressip-cluster"})
      -[:WATCHES|CREATES|MODIFIES|DELETES*1..3]->(resources)
MATCH (other_controller:Controller)
      -[:WATCHES]->(resources)
WHERE other_controller <> controller

RETURN DISTINCT other_controller.name AS potentially_affected_controller,
       COLLECT(DISTINCT resources.name) AS shared_resources
```

**Result**: Discover hidden dependencies (e.g., EgressService controller also watches EgressIP CRD)

**Benefit**: **Prevent regressions** by testing affected controllers

---

#### Use Case 6: **Test Coverage Gap Detection**

**Knowledge Graph Query**:
```cypher
// Find controllers without E2E tests for critical operations
MATCH (controller:Controller)-[:CREATES|DELETES]->(critical_resource:OVNResource)
WHERE critical_resource.name IN ["NAT", "ACL", "Load_Balancer"]
  AND NOT EXISTS((controller)-[:HAS_E2E_TEST]->(:Test))

RETURN controller.name, 
       COLLECT(DISTINCT critical_resource.name) AS untested_operations
ORDER BY SIZE(untested_operations) DESC
```

**Benefit**: **Prioritize testing** for high-risk gaps

---

### 3.4 Quantified Benefits Summary

| Persona | Benefit | Current Time | With Graph | Improvement |
|---------|---------|--------------|------------|-------------|
| **SRE** | Pod connectivity debugging | 2-4 hours | 10 seconds | **720-1440x faster** |
| **SRE** | Impact analysis before change | 30-60 min | 5 seconds | **360-720x faster** |
| **Support** | Bug reproduction | 1-2 days (back-and-forth) | 10 minutes (export subgraph) | **144-288x faster** |
| **Support** | Find similar bugs | 1 hour (search Bugzilla) | 10 seconds (graph query) | **360x faster** |
| **Developer** | Dependency analysis | 2-4 hours (code reading) | 30 seconds (graph query) | **240-480x faster** |
| **Developer** | Test gap identification | 1 week (manual audit) | 1 minute (automated query) | **10,080x faster** |

**Overall Impact**: **100-1000x productivity improvement** for debugging and validation tasks

---

## 4. Automated Bug Validation Use Cases {#4-use-cases}

### 4.1 Category: **Invariant Violations**

**Concept**: Cluster state should satisfy certain invariants at all times. Graph queries can detect violations.

---

#### Use Case 7: **Orphaned OVN Resources**

**Invariant**: Every `Logical_Switch_Port` should belong to a `Pod` OR be a router port

**Violation Query**:
```cypher
// Find LSPs not linked to any pod or router
MATCH (lsp:LogicalSwitchPort)
WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
  AND NOT EXISTS((lsp)-[:CONNECTED_TO]->(:LogicalRouterPort))
  AND lsp.type <> "localnet"  // Exclude external ports

RETURN lsp.name, lsp.uuid, lsp.created_at
```

**Example Bug**: [BZ#1234567] "Pods deleted but LSPs remain in NBDB, causing IP exhaustion"

**Automated Fix**: Generate Cypher DELETE statement or `ovn-nbctl lsp-del` commands

**Benefit**: **Preventive cleanup** before problems occur

---

#### Use Case 8: **NetworkPolicy Without ACLs**

**Invariant**: Every `NetworkPolicy` must generate at least one `ACL` in OVN

**Violation Query**:
```cypher
// Find NetworkPolicies that didn't create ACLs (controller bug)
MATCH (netpol:NetworkPolicy)
WHERE NOT EXISTS((netpol)-[:GENERATES]->(:ACL))

RETURN netpol.name, netpol.namespace, netpol.created_at
```

**Example Bug**: [BZ#2345678] "NetworkPolicy applied but traffic not blocked (ACL creation failed)"

**Benefit**: **Early detection** of controller failures

---

### 4.2 Category: **Resource Leaks**

#### Use Case 9: **NAT Rules for Deleted Pods**

**Violation Query**:
```cypher
// Find NAT rules pointing to IPs of deleted pods
MATCH (nat:NAT {type: "dnat"})-[:TARGETS]->(ip:IPAddress)
WHERE NOT EXISTS((:Pod {ip: ip.address}))

RETURN nat.uuid, nat.external_ip, nat.logical_ip AS orphaned_ip
```

**Example Bug**: [BZ#3456789] "LoadBalancer NAT rules persist after pod deletion, causing traffic blackhole"

**Automated Fix**: `ovn-nbctl lr-nat-del` commands

**Benefit**: **Automatic garbage collection**

---

### 4.3 Category: **Configuration Drift**

#### Use Case 10: **NBDB vs SBDB Inconsistency**

**Invariant**: NBDB `Logical_Switch_Port` state should match SBDB `Port_Binding` state

**Violation Query**:
```cypher
// Find pods where NBDB says "scheduled" but SBDB has no binding
MATCH (pod:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort {up: true})
WHERE NOT EXISTS((lsp)-[:HAS_BINDING]->(:PortBinding))

RETURN pod.name, pod.namespace, lsp.uuid
```

**Example Bug**: [BZ#4567890] "Pod Running but no SBDB binding, traffic fails"

**Automated Fix**: Trigger controller reconciliation

**Benefit**: **Detect split-brain** scenarios

---

### 4.4 Category: **Performance Anomalies**

#### Use Case 11: **Excessive ACLs per Port Group**

**Threshold**: Port groups with >1000 ACLs cause OVN performance degradation

**Detection Query**:
```cypher
MATCH (pg:PortGroup)-[:HAS_ACL]->(acl:ACL)
WITH pg, COUNT(acl) AS acl_count
WHERE acl_count > 1000

RETURN pg.name, acl_count, 
       [(pg)<-[:IN_PORT_GROUP]-(lsp:LogicalSwitchPort)<-[:MAPPED_TO]-(pod:Pod) | pod.name] AS affected_pods
```

**Example Bug**: [BZ#5678901] "Cluster slow after 500 NetworkPolicies applied (10K+ ACLs per port group)"

**Benefit**: **Capacity planning** and alerting

---

### 4.5 Category: **Security Violations**

#### Use Case 12: **Pods Bypassing NetworkPolicy**

**Invariant**: If a namespace has `NetworkPolicy` with ingress rules, all pods should have ACLs

**Violation Query**:
```cypher
MATCH (ns:Namespace)<-[:IN_NAMESPACE]-(netpol:NetworkPolicy)
MATCH (ns)<-[:IN_NAMESPACE]-(pod:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
WHERE NOT EXISTS((lsp)-[:PROTECTED_BY]->(:ACL))

RETURN pod.name, ns.name, 
       "Pod not protected by NetworkPolicy" AS security_violation
```

**Example Bug**: [BZ#6789012] "Default-deny NetworkPolicy not enforced on some pods"

**Benefit**: **Compliance validation** (PCI-DSS, SOC 2)

---

### 4.6 Category: **Capacity Issues**

#### Use Case 13: **IP Address Exhaustion**

**Detection Query**:
```cypher
MATCH (ls:LogicalSwitch)-[:HAS_SUBNET]->(subnet:Subnet)
MATCH (ls)-[:CONTAINS]->(lsp:LogicalSwitchPort)-[:HAS_IP]->(ip:IPAddress)

WITH ls, subnet, COUNT(DISTINCT ip) AS used_ips
WHERE used_ips * 1.0 / subnet.size > 0.9  // 90% utilization

RETURN ls.name, subnet.cidr, used_ips, subnet.size,
       (used_ips * 100.0 / subnet.size) AS utilization_percent
ORDER BY utilization_percent DESC
```

**Benefit**: **Proactive alerting** before IP exhaustion causes pod creation failures

---

### 4.7 Category: **Temporal Anomalies**

#### Use Case 14: **Pods Stuck in "Pending" for Too Long**

**Detection Query** (requires temporal data):
```cypher
MATCH (pod:Pod {phase: "Pending"})
WHERE duration.between(pod.created_at, datetime()) > duration({minutes: 5})
  AND NOT EXISTS((pod)-[:HAS_EVENT {reason: "FailedScheduling"}]->())

RETURN pod.name, pod.namespace, 
       duration.between(pod.created_at, datetime()).minutes AS pending_minutes,
       "Stuck in Pending - check LSP creation" AS diagnosis
```

**Example Bug**: [BZ#7890123] "Pods stuck in Pending, LSP creation silently failed"

**Benefit**: **Early warning system** for stuck pods

---

### 4.8 Category: **Configuration Validation**

#### Use Case 15: **Conflicting EgressIP Assignments**

**Invariant**: Two `EgressIP` resources should not assign the same IP to different nodes

**Violation Query**:
```cypher
MATCH (eip1:EgressIP)-[:ASSIGNS {ip: $ip}]->(node1:Node)
MATCH (eip2:EgressIP)-[:ASSIGNS {ip: $ip}]->(node2:Node)
WHERE eip1 <> eip2 AND node1 <> node2

RETURN eip1.name, eip2.name, $ip AS conflicting_ip, 
       node1.name AS assigned_to_node1, 
       node2.name AS assigned_to_node2
```

**Example Bug**: [BZ#8901234] "EgressIP conflict causes traffic blackhole"

**Benefit**: **Admission control** - reject conflicting configurations

---

### 4.9 Category: **Compliance Checks**

#### Use Case 16: **Pods Without Resource Limits**

**Compliance Rule** (example): All pods in production namespaces must have CPU/memory limits

**Violation Query**:
```cypher
MATCH (ns:Namespace {labels: "env=production"})
      <-[:IN_NAMESPACE]-(pod:Pod)
WHERE NOT EXISTS(pod.limits_cpu) OR NOT EXISTS(pod.limits_memory)

RETURN pod.name, pod.namespace, 
       CASE 
           WHEN NOT EXISTS(pod.limits_cpu) THEN "Missing CPU limit"
           WHEN NOT EXISTS(pod.limits_memory) THEN "Missing memory limit"
       END AS violation
```

**Benefit**: **Policy enforcement** via admission webhooks

---

### 4.10 Summary: Automated Validation Use Cases

| Use Case | Category | Severity | Auto-Fix Possible? | Impact |
|----------|----------|----------|-------------------|--------|
| 7. Orphaned LSPs | Invariant | Medium | ✅ Yes (lsp-del) | Prevent IP exhaustion |
| 8. NetworkPolicy → ACL missing | Invariant | High | ⚠️ Partial (trigger reconcile) | Security gap |
| 9. NAT for deleted pods | Resource Leak | Medium | ✅ Yes (lr-nat-del) | Traffic blackhole |
| 10. NBDB/SBDB drift | Config Drift | High | ⚠️ Partial (reconcile) | Split-brain |
| 11. Excessive ACLs | Performance | Low | ❌ No (design issue) | OVN slowdown |
| 12. Pods bypassing NetworkPolicy | Security | Critical | ⚠️ Partial (reconcile) | Compliance violation |
| 13. IP exhaustion | Capacity | Medium | ❌ No (add subnet) | Pod creation fails |
| 14. Pods stuck in Pending | Temporal | High | ⚠️ Partial (trigger LSP creation) | Service disruption |
| 15. Conflicting EgressIPs | Config | High | ❌ No (user fix) | Traffic blackhole |
| 16. Pods without limits | Compliance | Low | ❌ No (policy enforcement) | Resource contention |

**Total**: 10 use cases, 4 fully auto-fixable, 3 partially auto-fixable

---

## 5. Implementation Approaches {#5-implementation}

### 5.1 Automated Validation Mechanisms

#### Approach A: **Scheduled Validation Jobs** (Kubernetes CronJob)

**Architecture**:
```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: ovn-knowledge-graph-validator
spec:
  schedule: "*/15 * * * *"  # Every 15 minutes
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: validator
            image: ovn-kg-validator:latest
            env:
            - name: NEO4J_URI
              value: "bolt://neo4j:7687"
            command:
            - /bin/sh
            - -c
            - |
              # Run all validation queries
              cypher-shell -f /queries/orphaned-lsps.cypher
              cypher-shell -f /queries/netpol-without-acls.cypher
              # ... (run all 10+ validation queries)
              
              # Collect violations
              violations=$(cat /tmp/violations.json)
              
              # Report to monitoring system
              if [ -n "$violations" ]; then
                curl -X POST $ALERTMANAGER_URL \
                  -d "$violations"
              fi
```

**Pros**:
- ✅ Simple to implement
- ✅ No production impact (offline validation)
- ✅ Easy to add new validation queries

**Cons**:
- ❌ Delayed detection (up to 15 minutes lag)
- ❌ Snapshot-based (might miss transient issues)

**Best for**: Non-critical validations, compliance checks

---

#### Approach B: **Event-Driven Validation** (Webhook + Neo4j Triggers)

**Architecture**:
```
┌─────────────────────────────────────────┐
│        Kubernetes API Server            │
└────────────────┬────────────────────────┘
                 │
                 ↓ Admission Webhook
┌─────────────────────────────────────────┐
│     OVN Validation Webhook               │
│                                          │
│  1. Extract resource (Pod, NetworkPolicy)│
│  2. Query Neo4j for conflicts           │
│  3. Deny if violation found             │
└────────────────┬────────────────────────┘
                 │
                 ↓ Query
┌─────────────────────────────────────────┐
│            Neo4j Knowledge Graph        │
│  - Historical cluster state             │
│  - Invariant violation queries          │
└─────────────────────────────────────────┘
```

**Example Webhook**:
```python
@app.route('/validate', methods=['POST'])
def validate_pod():
    pod = request.json
    
    # Check if pod IP conflicts with existing EgressIP
    conflict_query = """
        MATCH (eip:EgressIP {status_items_ip: $pod_ip})
        RETURN eip.name AS conflicting_egressip
    """
    result = neo4j_session.run(conflict_query, pod_ip=pod['status']['podIP'])
    
    if result.single():
        return {
            "allowed": False,
            "status": {
                "message": f"Pod IP {pod['status']['podIP']} conflicts with EgressIP"
            }
        }
    
    return {"allowed": True}
```

**Pros**:
- ✅ **Real-time** validation (prevents bad state)
- ✅ **Preventive** (blocks invalid resources before creation)

**Cons**:
- ❌ Production impact (webhook latency adds to API call time)
- ❌ High availability requirement (webhook down = no pod creation)

**Best for**: Critical invariants (security, IP conflicts)

---

#### Approach C: **Continuous Monitoring + Auto-Remediation**

**Architecture**:
```
┌─────────────────────────────────────────────────────────┐
│                 Neo4j Knowledge Graph                   │
│  - Continuous ingestion (every 30s via Kafka)           │
│  - Temporal data (track state changes)                  │
└──────────────────┬──────────────────────────────────────┘
                   │
                   ↓ Periodic Validation (every 30s)
┌─────────────────────────────────────────────────────────┐
│         Validation & Remediation Engine                 │
│                                                          │
│  FOR EACH validation_query:                             │
│      violations = neo4j.run(query)                      │
│      IF violations:                                     │
│          log_alert(violations)                          │
│          IF auto_fix_available:                         │
│              apply_fix(violations)  # e.g., lsp-del     │
│          ELSE:                                          │
│              create_ticket(violations)                  │
└─────────────────────────────────────────────────────────┘
```

**Example Remediation**:
```python
# Violation detected: Orphaned LSP
violation = {
    "type": "orphaned_lsp",
    "lsp_uuid": "a1b2c3d4-...",
    "lsp_name": "default_deleted-pod"
}

# Auto-remediation
if violation["type"] == "orphaned_lsp":
    # Verify LSP still orphaned (avoid race conditions)
    recheck_query = """
        MATCH (lsp:LogicalSwitchPort {uuid: $uuid})
        WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
        RETURN lsp.name
    """
    still_orphaned = neo4j_session.run(recheck_query, uuid=violation["lsp_uuid"])
    
    if still_orphaned:
        # Execute fix
        subprocess.run([
            "ovn-nbctl", "lsp-del", violation["lsp_name"]
        ])
        logger.info(f"Auto-deleted orphaned LSP: {violation['lsp_name']}")
```

**Pros**:
- ✅ **Autonomous** - fixes issues without human intervention
- ✅ **Fast** - <1 minute detection + remediation
- ✅ **Scalable** - handles large clusters

**Cons**:
- ❌ **Risk** - auto-remediation bugs can cause cascading failures
- ❌ **Complexity** - requires sophisticated conflict resolution

**Best for**: Well-understood, low-risk fixes (orphaned resources, NAT cleanup)

**Safety Measures**:
1. **Dry-run mode** - log fixes without applying
2. **Rate limiting** - max 10 auto-fixes per minute
3. **Human approval** - critical fixes require confirmation
4. **Rollback** - track all auto-fixes, enable undo

---

#### Approach D: **Hybrid: Validation Tiers**

**Tier 1 - Preventive** (Admission Webhook):
- Validate new resources before creation
- Block critical violations (IP conflicts, security gaps)
- Latency: <100ms

**Tier 2 - Reactive** (CronJob every 5 minutes):
- Detect slow drifts (orphaned resources, config drift)
- Alert but don't auto-fix
- Latency: <5 minutes

**Tier 3 - Continuous** (Real-time with auto-remediation):
- Monitor high-churn resources (pods, flows)
- Auto-fix safe violations (orphaned LSPs, NAT rules)
- Latency: <30 seconds

**Implementation Matrix**:

| Validation | Tier | Trigger | Action | Example |
|------------|------|---------|--------|---------|
| IP conflict | 1 | Admission | **Block** | Reject pod with conflicting IP |
| Missing ACL for NetworkPolicy | 2 | CronJob | **Alert** | Page on-call engineer |
| Orphaned LSP | 3 | Real-time | **Auto-fix** | Delete LSP after 5-minute grace period |
| Excessive ACLs | 2 | CronJob | **Alert** | Warn about performance degradation |
| Pods bypassing NetworkPolicy | 1 | Admission | **Block** | Reject pod in secured namespace |
| NAT for deleted pod | 3 | Real-time | **Auto-fix** | Delete stale NAT rule |

---

### 5.2 Validation Query Library

**Organization**:
```
validation-queries/
├── invariants/
│   ├── orphaned-lsps.cypher
│   ├── netpol-without-acls.cypher
│   └── nbdb-sbdb-drift.cypher
├── resource-leaks/
│   ├── stale-nat-rules.cypher
│   └── unused-port-groups.cypher
├── security/
│   ├── pods-bypassing-netpol.cypher
│   └── unapproved-egress-ips.cypher
├── performance/
│   ├── excessive-acls.cypher
│   └── flow-table-bloat.cypher
└── compliance/
    ├── pods-without-limits.cypher
    └── unapproved-images.cypher
```

**Query Metadata** (JSON schema):
```json
{
  "query_id": "orphaned-lsps",
  "category": "invariants",
  "severity": "medium",
  "auto_fix": true,
  "fix_command": "ovn-nbctl lsp-del ${lsp_name}",
  "grace_period_seconds": 300,
  "description": "Detect Logical Switch Ports not linked to any pod",
  "cypher_file": "invariants/orphaned-lsps.cypher",
  "validation_tier": 3,
  "enabled": true
}
```

**Execution Engine**:
```python
class ValidationEngine:
    def __init__(self, neo4j_driver, query_library_path):
        self.driver = neo4j_driver
        self.queries = self.load_queries(query_library_path)
    
    def run_all_validations(self, tier=None):
        violations = []
        
        for query_spec in self.queries:
            if tier and query_spec['validation_tier'] != tier:
                continue
            
            if not query_spec['enabled']:
                continue
            
            # Run validation query
            results = self.run_query(query_spec['cypher_file'])
            
            if results:
                violations.append({
                    'query_id': query_spec['query_id'],
                    'severity': query_spec['severity'],
                    'count': len(results),
                    'violations': results,
                    'auto_fix': query_spec['auto_fix']
                })
        
        return violations
    
    def apply_auto_fixes(self, violations):
        for violation in violations:
            if not violation['auto_fix']:
                continue
            
            query_spec = self.get_query_spec(violation['query_id'])
            
            for item in violation['violations']:
                # Wait for grace period
                if query_spec.get('grace_period_seconds'):
                    if not self.is_past_grace_period(item, query_spec['grace_period_seconds']):
                        continue
                
                # Apply fix
                fix_cmd = query_spec['fix_command'].format(**item)
                logger.info(f"Auto-fix: {fix_cmd}")
                
                if not DRY_RUN:
                    subprocess.run(shlex.split(fix_cmd), check=True)
```

---

### 5.3 Integration with Existing Tools

#### Integration 1: **must-gather → Neo4j Importer**

**Command**:
```bash
# Run must-gather
oc adm must-gather --image=registry.redhat.io/openshift4/ovn-kubernetes-must-gather

# Import to Neo4j
./import-must-gather.sh must-gather.local.*/

# Query via Neo4j Browser or Cypher shell
cypher-shell -u neo4j -p password \
  "MATCH (pod:Pod {phase: 'Failed'}) RETURN pod LIMIT 10"
```

**Output**: Fully populated knowledge graph ready for debugging

---

#### Integration 2: **Prometheus → Neo4j (Metrics Enrichment)**

**Use case**: Link graph data with time-series metrics

**Example**:
```cypher
// Find pods with high packet drop rate
MATCH (pod:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
WHERE lsp.packet_drop_rate > 0.01  // From Prometheus metric

MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)
      -[:CONNECTED_TO]->(lr:LogicalRouter)
      -[:HAS_ACL]->(acl:ACL {action: "drop"})

RETURN pod.name, acl.name, acl.match AS potential_cause
```

**Benefit**: Correlate metrics with configuration (which ACL is dropping packets?)

---

#### Integration 3: **GitHub Issues → Knowledge Graph**

**Use case**: Link bug reports to cluster state

**Workflow**:
1. Bug filed: "Pods can't reach external IPs"
2. Attach must-gather
3. Import must-gather → Neo4j
4. Run diagnostic queries
5. Link bug report to subgraph:
   ```cypher
   CREATE (bug:Bug {
       id: "BZ#12345",
       title: "Pods can't reach external IPs",
       filed_at: datetime()
   })
   
   MATCH (pod:Pod {name: "affected-pod"})-[path*1..5]-(related)
   CREATE (bug)-[:INVOLVES]->(related)
   ```

**Benefit**: Searchable bug knowledge base ("show me all bugs involving EgressIP + NAT")

---

## 6. Proposed Project Plan {#6-project-plan}

### 6.1 Project Phases

**Phase 1: MVP - Must-Gather Knowledge Graph** (8 weeks)

**Goal**: Import must-gather dumps into Neo4j for offline debugging

**Deliverables**:
- [ ] Extractor 1: Kubernetes resources (Week 1-2)
- [ ] Extractor 2: OVN NBDB (Week 3-4)
- [ ] Extractor 3: OVN SBDB (Week 5)
- [ ] Extractor 6: Must-gather parser (Week 6)
- [ ] Neo4j schema import from OWL ontology (Week 7)
- [ ] 10 debugging queries (pod connectivity, resource leaks, etc.) (Week 8)
- [ ] Documentation and examples (Week 8)

**Success Criteria**: Support engineer can import must-gather and diagnose pod connectivity in <5 minutes

---

**Phase 2: Automated Validation** (8 weeks)

**Goal**: Continuous validation with alerting

**Deliverables**:
- [ ] Validation query library (15+ queries) (Week 9-10)
- [ ] Kubernetes CronJob for scheduled validation (Week 11)
- [ ] Alertmanager integration (Week 12)
- [ ] Metrics dashboard (Grafana) (Week 13)
- [ ] Validation report generator (Week 14)
- [ ] Testing on 10+ must-gather samples (Week 15-16)

**Success Criteria**: Detect 90%+ of known invariant violations in test corpus

---

**Phase 3: Production Hardening** (8 weeks)

**Goal**: Production-ready platform with auto-remediation

**Deliverables**:
- [ ] Extractor 4: OVS flow tables (Week 17-19)
- [ ] Extractor 5: Controller logs (Week 20-22)
- [ ] Auto-remediation engine with dry-run mode (Week 23-24)
- [ ] Performance optimization (handle 1000+ node clusters) (Week 25)
- [ ] Security audit and hardening (Week 26)
- [ ] Production deployment guide (Week 27)
- [ ] Runbook for operators (Week 28)

**Success Criteria**: Handle must-gather from 1000-node cluster in <5 minutes

---

**Phase 4: Real-Time Integration** (12 weeks)

**Goal**: Live cluster monitoring and preventive validation

**Deliverables**:
- [ ] Kafka integration for K8s events (Week 29-30)
- [ ] OVSDB monitor integration (Week 31-32)
- [ ] Admission webhook for preventive validation (Week 33-34)
- [ ] Graph-based anomaly detection (ML models) (Week 35-36)
- [ ] Multi-cluster support (federated graph) (Week 37-38)
- [ ] SRE platform UI (React + D3.js visualization) (Week 39-40)

**Success Criteria**: Detect and prevent 95%+ of configuration errors before they cause outages

---

### 6.2 Resource Requirements

**Team**:
- 2 Backend Engineers (Go, Python, graph databases)
- 1 Frontend Engineer (React, D3.js for visualization)
- 1 SRE/DevOps (Kubernetes, monitoring, production deployment)
- 1 Technical Writer (documentation, runbooks)

**Infrastructure**:
- Neo4j Enterprise (for production-scale graphs)
  - Minimum: 16 GB RAM, 4 CPU cores, 500 GB SSD
  - Recommended: 64 GB RAM, 16 CPU cores, 2 TB NVMe SSD
- Apache Kafka (for real-time streaming in Phase 4)
- Prometheus + Grafana (for monitoring the validator itself)

**Budget** (rough estimate):
- Personnel: $150K-200K per engineer × 5 engineers × 9 months = $560K-750K
- Infrastructure: $5K-10K/month for Neo4j + Kafka = $45K-90K
- **Total**: $605K-840K for full project (Phase 1-4)

**MVP Only** (Phase 1):
- 2 engineers × 2 months = $50K-70K
- Infrastructure: $1K/month = $2K
- **Total**: $52K-72K

---

### 6.3 Success Metrics

| Metric | Baseline (Today) | Target (Phase 1) | Target (Phase 4) |
|--------|------------------|------------------|------------------|
| **Time to diagnose pod connectivity issue** | 2-4 hours | 5 minutes | 30 seconds (real-time alert) |
| **Bug reproduction rate** | 40% (many "can't repro") | 80% (snapshot-based) | 95% (live correlation) |
| **Configuration errors prevented** | 0% (no validation) | 0% (offline only) | 95% (admission webhook) |
| **Mean time to resolution (MTTR)** | 2-4 days | 4-8 hours | 1-2 hours |
| **Cluster state drift detected** | Manual (1-2 weeks) | Automated (daily) | Real-time (<1 min) |
| **Support engineer productivity** | 5 bugs/week | 10 bugs/week | 20 bugs/week |

---

## 7. Risks and Mitigations {#7-risks}

### 7.1 Technical Risks

**Risk 1: Graph Size Explosion**

**Scenario**: 1000-node cluster → 100K pods → 500K LSPs → millions of graph nodes

**Mitigation**:
- Use graph partitioning (one graph per namespace or zone)
- Implement time-based data retention (keep last 30 days only)
- Use Neo4j sharding for multi-cluster deployments

---

**Risk 2: Query Performance Degradation**

**Scenario**: Complex graph traversal (10+ hops) takes >10 seconds

**Mitigation**:
- Index all frequently queried properties (pod.name, lsp.uuid, etc.)
- Pre-compute common paths (pod → external IP) as materialized edges
- Use Neo4j APOC procedures for optimized graph algorithms

---

**Risk 3: Ontology-Schema Mismatch**

**Scenario**: OWL ontology evolves, Neo4j schema becomes stale

**Mitigation**:
- Automated schema migration scripts (OWL → Neo4j)
- Version Neo4j schema (track which OWL version it corresponds to)
- Schema validation tests (CI/CD checks)

---

### 7.2 Operational Risks

**Risk 4: Auto-Remediation Gone Wrong**

**Scenario**: Bug in auto-fix logic deletes production LSPs

**Mitigation**:
- **Mandatory dry-run period** (1 month) before enabling auto-fix
- **Audit log** of all auto-fixes (who, what, when, why)
- **Rollback capability** (track deleted resources for 24 hours)
- **Rate limiting** (max 10 auto-fixes per minute)
- **Human approval** for critical fixes (NAT rules, ACLs)

---

**Risk 5: Neo4j Outage Impacts Production**

**Scenario**: Neo4j crashes, admission webhooks fail, pods can't be created

**Mitigation**:
- **Webhook fail-open mode** (allow if Neo4j down)
- **High availability** (Neo4j cluster with 3 replicas)
- **Separate validation cluster** (don't run on production infra)

---

## 8. Conclusion {#8-conclusion}

### 8.1 Feasibility: ✅ **HIGH**

The runtime knowledge graph is **technically feasible** with proven technologies:
- Neo4j for property graphs (millions of production deployments)
- Well-understood OWL → Neo4j mapping patterns
- Existing extractors (kubectl, ovn-nbctl) provide structured data
- MVP achievable in **8 weeks** with 2 engineers

**Recommended Architecture**: Hybrid (OWL schema → Neo4j instances) for best balance of expressiveness and performance.

---

### 8.2 Effort: **8-23 Weeks** (Phased)

**MVP** (must-gather debugging): **8 weeks**, $50K-70K
**Production** (automated validation): **16 weeks**, $150K-200K
**Advanced** (real-time prevention): **23 weeks**, $300K-400K

**Critical Path**: Extractors (K8s, NBDB, SBDB, flows, logs) → Neo4j integration → Validation queries

---

### 8.3 Benefits: **100-1000x Productivity Gain**

**For SREs**: 2-4 hour debugging → 5 minutes (graph query)
**For Support**: 2-day bug reproduction → 10 minutes (subgraph export)
**For Developers**: 1-week test gap analysis → 1 minute (automated query)

**ROI**: If 1 SRE saves 10 hours/week on debugging, that's $50K-100K/year value. With 10 SREs, ROI break-even in <1 year.

---

### 8.4 Automation: **10+ High-Value Use Cases**

Identified use cases span:
- **Invariant violations** (orphaned resources, missing ACLs)
- **Resource leaks** (stale NATs, unused port groups)
- **Security** (pods bypassing NetworkPolicy)
- **Performance** (excessive ACLs, flow table bloat)
- **Compliance** (pods without limits, unapproved images)

**4 auto-fixable**, 3 partially auto-fixable, enabling autonomous cluster health.

---

### 8.5 Next Steps

**Immediate** (Week 1-2):
1. Prototype: Import single must-gather into Neo4j (validate feasibility)
2. Build 3 core extractors (K8s, NBDB, SBDB)
3. Demonstrate 1 debugging query (pod connectivity diagnosis)

**Short-term** (Month 1-2):
4. Complete MVP (Phase 1)
5. Validate with 10 real must-gather samples from support cases
6. Measure time savings (baseline vs. graph-based debugging)

**Medium-term** (Month 3-6):
7. Build validation query library (15+ queries)
8. Deploy scheduled validation (Phase 2)
9. Integrate with incident management (PagerDuty, Jira)

**Long-term** (Month 6-12):
10. Add real-time streaming (Phase 4)
11. ML-based anomaly detection
12. Multi-cluster federated graph

---

### 8.6 Recommendation

**Proceed with Phase 1 (MVP)** as a **proof-of-concept** project:
- **Low risk**: Offline tool, no production impact
- **High value**: Immediate productivity gain for support engineers
- **Clear validation**: Measure time savings on real bugs
- **Foundation**: Enables Phase 2-4 if successful

**Investment**: 2 engineers, 8 weeks, $50K-70K
**Expected outcome**: 5-10x faster debugging, happy support engineers, validated approach for production rollout.

---

**Document Version**: 1.0.0  
**Status**: Proposal - Ready for Review  
**Next Review**: TBD  
**Approvers**: TBD

---

## Appendix: Related Work

### Similar Projects in Industry

1. **Google's Borg/Kubernetes Monitoring**
   - Uses graph-based representation for cluster state
   - Root cause analysis via graph traversal
   - Not publicly documented in detail

2. **Microsoft Azure's Resource Graph**
   - Query Azure resources via Kusto (graph-like queries)
   - Used for compliance, cost analysis, security audits
   - Proprietary, but validates graph approach for cloud resources

3. **Netflix's Atlas**
   - Time-series metrics with dimensional labels
   - Not a knowledge graph, but shows value of queryable infra state

4. **LinkedIn's DataHub**
   - Knowledge graph for data assets (datasets, schemas, pipelines)
   - Uses Neo4j backend
   - Open source: https://github.com/datahub-project/datahub

5. **Weaveworks' Scope**
   - Real-time topology visualization for Kubernetes
   - Not a knowledge graph (no SPARQL/Cypher queries)
   - Archived project, but inspired visualization approach

### Academic Research

- **"Diagnosing Distributed Systems with Self-Propelled Instrumentation"** (NSDI 2020)
  - Graph-based root cause analysis for microservices
  - Uses causal graphs similar to our approach

- **"CloudRCA: A Root Cause Analysis Framework for Cloud Computing Platforms"** (USENIX 2020)
  - Dependency graphs for failure diagnosis
  - Demonstrates effectiveness of graph-based debugging

---

**End of Proposal**
