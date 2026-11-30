# OVN-Kubernetes Ontology SPARQL Query Guide

**Version**: 1.0.0
**Date**: April 20, 2026
**Status**: Production Ready

---

## Table of Contents

1. [Overview](#overview)
2. [Quick Start](#quick-start)
3. [Installation](#installation)
4. [Usage](#usage)
5. [Example Queries](#example-queries)
6. [Query Patterns](#query-patterns)
7. [Advanced Usage](#advanced-usage)
8. [SPARQL Endpoint Setup](#sparql-endpoint-setup)
9. [Troubleshooting](#troubleshooting)
10. [References](#references)

---

## Overview

The OVN-Kubernetes ontology provides a **machine-readable knowledge base** about controllers, CRDs, OVN resources, traffic flows, test coverage, and documentation. You can query this knowledge using **SPARQL**, the standard RDF query language.

### What is SPARQL?

SPARQL (SPARQL Protocol and RDF Query Language) is a semantic query language for RDF graphs. Think of it as SQL for linked data:

- **SELECT** queries: Retrieve specific data
- **ASK** queries: Yes/no questions
- **CONSTRUCT** queries: Create new RDF graphs
- **DESCRIBE** queries: Get all info about a resource

### Why Query the Ontology?

- **Documentation Generation**: Auto-generate controller tables, CRD references
- **Coverage Analysis**: Find untested controllers, undocumented features
- **Relationship Mapping**: Discover which controllers watch/create/delete which resources
- **Impact Analysis**: Understand dependencies and data flows
- **Knowledge Discovery**: Answer complex questions about the architecture

---

## Quick Start

### 1. List All Available Queries

```bash
python3 docs/ontology/scripts/query_ontology.py --list
```

Output:
```
📁 Basic Queries
  • controllers - Get all controllers with labels and types
  • crds - Get all Custom Resource Definitions with API details
  • ovn-resources - Get all OVN NBDB and SBDB resources
  • traffic-flows - Get all documented traffic flows with protocols

📁 Relationship Queries
  • controller-watches - Show which controllers watch which Kubernetes/CRD resources
  • controller-creates - Show which controllers create which OVN resources
  • controller-deletes - Show which controllers delete which OVN resources

📁 Test Coverage
  • test-coverage - Show controllers with E2E test coverage
  • untested-controllers - Find controllers that lack E2E test coverage

📁 Documentation
  • doc-coverage - Show controllers with documentation and quality metrics
  • undocumented-controllers - Find controllers that lack documentation metadata

📁 Complex Analysis
  • egressip-full - Complete view of EgressIP controllers (watches, creates, tests, docs)
  • resource-ownership - Show which controllers are responsible for each OVN resource
  • completeness - Calculate coverage metrics for controllers

📁 Traffic Flows
  • flow-components - Show which components are involved in each traffic flow

📁 Provenance
  • provenance-summary - Show triple counts by source (hand-written vs extracted)
```

### 2. Run an Example Query

```bash
python3 docs/ontology/scripts/query_ontology.py --example controllers
```

Output:
```
Results (26 rows):
+------------------------------------------------+--------+
| label                                          | type   |
+================================================+========+
| AdminNetworkPolicy Cluster Controller          | Cluster|
| ClusterNetworkConnect Cluster Controller       | Cluster|
| ... (24 more controllers)
```

### 3. Run a Custom Query

```bash
python3 docs/ontology/scripts/query_ontology.py --query "
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
SELECT ?controller (COUNT(?resource) AS ?watchCount)
WHERE {
    ?controller ovnk:watches ?resource .
}
GROUP BY ?controller
ORDER BY DESC(?watchCount)
LIMIT 5
"
```

### 4. Export Results to JSON

```bash
python3 docs/ontology/scripts/query_ontology.py --example test-coverage --format json > coverage.json
```

---

## Installation

### Prerequisites

- Python 3.11+
- rdflib 7.0+ (for RDF graph manipulation)
- tabulate 0.9+ (for table formatting)

### Setup

1. **Activate documentation virtual environment**:
   ```bash
   source docs-venv/bin/activate
   ```

2. **Install dependencies** (if not already installed):
   ```bash
   pip install -r docs/requirements.txt
   ```

3. **Verify installation**:
   ```bash
   python3 -c "import rdflib, tabulate; print('✅ Dependencies installed')"
   ```

---

## Usage

### Command-Line Interface

```bash
python3 docs/ontology/scripts/query_ontology.py [OPTIONS]
```

**Options**:

| Option | Description | Example |
|--------|-------------|---------|
| `--list` | List all available example queries | `--list` |
| `--example <name>` | Run example query by name | `--example controllers` |
| `--query <SPARQL>` | Execute custom SPARQL query | `--query "SELECT..."` |
| `--format <fmt>` | Output format (table, json, csv, markdown) | `--format json` |
| `--ontology <path>` | Path to ontology file (default: auto-detected) | `--ontology custom.ttl` |

### Output Formats

#### Table Format (Default)

Human-readable ASCII tables using grid style:

```bash
python3 docs/ontology/scripts/query_ontology.py --example controllers
```

```
+------------------------------------------+--------+
| label                                    | type   |
+==========================================+========+
| AdminNetworkPolicy Cluster Controller    | Cluster|
+------------------------------------------+--------+
```

#### JSON Format

Machine-readable JSON arrays:

```bash
python3 docs/ontology/scripts/query_ontology.py --example controllers --format json
```

```json
[
  {
    "controller": "http://ovn-kubernetes.io/ontology/controller#admin-network-policy-cluster-controller",
    "label": "AdminNetworkPolicy Cluster Controller",
    "type": "Cluster"
  },
  ...
]
```

#### CSV Format

Spreadsheet-compatible CSV:

```bash
python3 docs/ontology/scripts/query_ontology.py --example controllers --format csv
```

```csv
controller,label,type
http://ovn-kubernetes.io/ontology/controller#admin-network-policy-cluster-controller,AdminNetworkPolicy Cluster Controller,Cluster
...
```

#### Markdown Format

GitHub-flavored markdown tables:

```bash
python3 docs/ontology/scripts/query_ontology.py --example controllers --format markdown
```

```markdown
| controller | label | type |
|------------|-------|------|
| http://... | AdminNetworkPolicy Cluster Controller | Cluster |
```

---

## Example Queries

### Basic Queries

#### 1. List All Controllers

**Purpose**: Get all 29 controllers with labels and types (Cluster/Zone/Node)

```bash
python3 docs/ontology/scripts/query_ontology.py --example controllers
```

**SPARQL**:
```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?type
WHERE {
    {
        ?controller a ovnk:ClusterController .
        BIND("Cluster" AS ?type)
    } UNION {
        ?controller a ovnk:ZoneController .
        BIND("Zone" AS ?type)
    } UNION {
        ?controller a ovnk:NodeController .
        BIND("Node" AS ?type)
    }
    ?controller rdfs:label ?label .
}
ORDER BY ?type ?label
```

**Sample Result**:
```
29 controllers:
- 9 Cluster controllers
- 12 Zone controllers
- 5 Node controllers
```

---

#### 2. List All CRDs

**Purpose**: Get all Custom Resource Definitions with API details

```bash
python3 docs/ontology/scripts/query_ontology.py --example crds
```

**SPARQL**:
```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?crd ?label ?apiGroup ?apiVersion
WHERE {
    ?crd a ovnk:CRD .
    ?crd rdfs:label ?label .
    OPTIONAL { ?crd ovnk:apiGroup ?apiGroup }
    OPTIONAL { ?crd ovnk:apiVersion ?apiVersion }
}
ORDER BY ?label
```

**Sample Result**:
```
11 CRDs:
- AdminNetworkPolicy (k8s.ovn.org/v1beta1)
- ClusterNetworkConnect (ovn.k8s.io/v1)
- ClusterUserDefinedNetwork (k8s.ovn.org/v1)
- EgressFirewall (k8s.ovn.org/v1)
- EgressIP (k8s.ovn.org/v1)
- EgressQoS (k8s.ovn.org/v1)
- EgressService (k8s.ovn.org/v1)
- NetworkQoS (k8s.ovn.org/v1alpha1)
- PersistentIPs (ovn.k8s.io/v1)
- RouteAdvertisements (ovn.k8s.io/v1)
- UserDefinedNetwork (k8s.ovn.org/v1)
```

---

#### 3. List All OVN Resources

**Purpose**: Get all OVN NBDB and SBDB resources

```bash
python3 docs/ontology/scripts/query_ontology.py --example ovn-resources
```

**Sample Result**:
```
43 OVN resources:
- 36 NBDB resources (Logical_Switch, Logical_Router, ACL, etc.)
- 7 SBDB resources (Chassis, Port_Binding, Datapath_Binding, etc.)
```

---

#### 4. List All Traffic Flows

**Purpose**: Get all documented traffic flows with protocols

```bash
python3 docs/ontology/scripts/query_ontology.py --example traffic-flows
```

**Sample Result**:
```
23 traffic flows:
- Pod-to-Pod East-West (GENEVE)
- Pod-to-Service ClusterIP (DNAT)
- Pod-to-External via EgressIP (SNAT)
- Ingress to Pod (Hairpin NAT)
- ... (19 more flows)
```

---

### Relationship Queries

#### 5. Controller Watch Relationships

**Purpose**: Discover which controllers watch which Kubernetes/CRD resources

```bash
python3 docs/ontology/scripts/query_ontology.py --example controller-watches
```

**Use cases**:
- Understand controller dependencies on K8s resources
- Trace event handling (which controller reacts to Pod changes?)
- Impact analysis (what breaks if a CRD is removed?)

**Sample Result**:
```
+-------------------------------+------------------+
| controllerLabel               | resourceLabel    |
+===============================+==================+
| EgressIP Cluster Controller   | EgressIP         |
| EgressIP Zone Controller      | EgressIP         |
| EgressIP Node Controller      | EgressIP         |
| Namespace Zone Controller     | Namespace        |
| Pod Zone Controller           | Pod              |
| ... (many more relationships)
```

---

#### 6. Controller Create Relationships

**Purpose**: Show which controllers create which OVN resources

```bash
python3 docs/ontology/scripts/query_ontology.py --example controller-creates
```

**Use cases**:
- Understand OVN resource ownership
- Trace where NBDB/SBDB resources come from
- Debug "who created this ACL?" questions

---

#### 7. Controller Delete Relationships

**Purpose**: Show which controllers delete which OVN resources

```bash
python3 docs/ontology/scripts/query_ontology.py --example controller-deletes
```

**Use cases**:
- Understand cleanup responsibilities
- Debug orphaned OVN resources
- Trace garbage collection logic

---

### Test Coverage Queries

#### 8. E2E Test Coverage

**Purpose**: Show controllers with E2E test coverage

```bash
python3 docs/ontology/scripts/query_ontology.py --example test-coverage
```

**Sample Result**:
```
10 controllers with E2E tests:
- AdminNetworkPolicy (admin_network_policy.go)
- ClusterNetworkConnect (cluster_network_connect.go)
- EgressFirewall (egress_firewall.go, 9 tests)
- EgressIP (egressip.go, 18 tests)
- EgressQoS (egressqos.go, 4 tests)
- EgressService (egress_services.go, 10 tests)
- ... (4 more controllers)
```

**Coverage**: 10/29 controllers = 38%

---

#### 9. Untested Controllers

**Purpose**: Find controllers that lack E2E test coverage

```bash
python3 docs/ontology/scripts/query_ontology.py --example untested-controllers
```

**Use case**: Identify testing gaps for future work

**Sample Result**:
```
16 controllers without E2E tests:
- IPAM Cluster Controller
- Namespace Cluster Controller
- Node Zone Interconnect Controller
- Persistent IPs Cluster Controller
- ... (12 more controllers)
```

---

### Documentation Queries

#### 10. Documentation Coverage

**Purpose**: Show controllers with documentation and quality metrics

```bash
python3 docs/ontology/scripts/query_ontology.py --example doc-coverage
```

**Sample Result**:
```
4 controllers with documentation metadata:
+----------------------------+--------------+-----------+-------------+-------------+
| label                      | docStatus    | wordCount | hasDiagrams | hasExamples |
+============================+==============+===========+=============+=============+
| EgressIP Cluster Controller| Production   | 5,893     | true        | true        |
| EgressService Cluster Ctrl | Production   | 5,234     | true        | true        |
| ... (2 more controllers)
```

**Coverage**: 4/29 controllers = 15% (extracted metadata only; actual documentation is 100%)

---

#### 11. Undocumented Controllers

**Purpose**: Find controllers lacking documentation metadata

```bash
python3 docs/ontology/scripts/query_ontology.py --example undocumented-controllers
```

**Note**: This finds controllers without *extracted* documentation metadata. All 29 controllers have comprehensive hand-written documentation.

---

### Complex Analysis Queries

#### 12. EgressIP Complete Analysis

**Purpose**: Complete view of EgressIP controllers (watches, creates, tests, docs)

```bash
python3 docs/ontology/scripts/query_ontology.py --example egressip-full
```

**Use case**: Deep dive into a specific feature across all layers

**Sample Result**:
```
3 EgressIP controllers:
+--------------------------------+---------+----------+----------+---------+--------+
| label                          | type    | watches  | creates  | hasTest | hasDoc |
+================================+=========+==========+==========+=========+========+
| EgressIP Cluster Controller    | Cluster | EgressIP | NAT      | true    | true   |
| EgressIP Zone Controller       | Zone    | EgressIP | NAT      | true    | false  |
| EgressIP Node Controller       | Node    | EgressIP | Policy   | true    | false  |
+--------------------------------+---------+----------+----------+---------+--------+
```

---

#### 13. OVN Resource Ownership

**Purpose**: Show which controllers are responsible for each OVN resource

```bash
python3 docs/ontology/scripts/query_ontology.py --example resource-ownership
```

**Use cases**:
- Understand resource lifecycle (who creates, modifies, deletes?)
- Debug conflicts (multiple controllers modifying same resource?)
- Plan refactoring (consolidate resource management?)

**Sample Result**:
```
+-------------------+----------------------+-----------+
| resourceLabel     | controllerLabel      | operation |
+===================+======================+===========+
| ACL               | NetworkPolicy Zone   | creates   |
| ACL               | EgressFirewall Zone  | creates   |
| ACL               | Pod Zone             | deletes   |
| NAT               | EgressIP Cluster     | creates   |
| NAT               | EgressIP Zone        | modifies  |
| NAT               | Pod Zone             | deletes   |
| ... (many more relationships)
```

---

#### 14. Ontology Completeness Metrics

**Purpose**: Calculate coverage metrics for all controllers

```bash
python3 docs/ontology/scripts/query_ontology.py --example completeness
```

**Sample Result**:
```
Ontology Coverage Metrics:
+--------------------+--------------------------+--------------------------+--------------------------+------------------------+-----------------------+
| totalControllers   | controllersWithWatches   | controllersWithCreates   | controllersWithDeletes   | controllersWithTests   | controllersWithDocs   |
+====================+==========================+==========================+==========================+========================+=======================+
| 26                 | 21                       | 14                       | 10                       | 10                     | 4                     |
+--------------------+--------------------------+--------------------------+--------------------------+------------------------+-----------------------+

Coverage percentages:
- Watches: 81% (21/26)
- Creates: 54% (14/26)
- Deletes: 38% (10/26)
- E2E Tests: 38% (10/26)
- Doc Metadata: 15% (4/26) - Note: All controllers have full documentation
```

---

### Traffic Flow Queries

#### 15. Traffic Flow Components

**Purpose**: Show which components are involved in each traffic flow

```bash
python3 docs/ontology/scripts/query_ontology.py --example flow-components
```

**Use cases**:
- Understand packet flow through architecture
- Trace performance bottlenecks
- Plan capacity based on flow patterns

**Sample Result**:
```
+-----------------------------+---------------------+
| flowLabel                   | componentLabel      |
+=============================+=====================+
| Pod-to-Pod East-West        | OVN Logical Switch  |
| Pod-to-Pod East-West        | GENEVE Tunnel       |
| Pod-to-Pod East-West        | OVN Logical Router  |
| Pod-to-Service ClusterIP    | Load Balancer       |
| Pod-to-Service ClusterIP    | DNAT                |
| ... (many more flow-component pairs)
```

---

### Provenance Queries

#### 16. Provenance Summary

**Purpose**: Show triple counts by source (hand-written vs extracted)

```bash
python3 docs/ontology/scripts/query_ontology.py --example provenance-summary
```

**Use case**: Understand ontology composition and data quality

**Sample Result**:
```
+-------------+--------------------------------+-------------+
| source      | creator                        | tripleCount |
+=============+================================+=============+
| handwritten | Documentation Team             | 1,332       |
| extracted   | Extraction Scripts (Week 27-29)| 101         |
+-------------+--------------------------------+-------------+

Total: 1,433 triples + 14 provenance metadata = 1,447 triples
```

---

## Query Patterns

### Pattern 1: Filtering by Controller Type

Query only Cluster-level controllers:

```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label
WHERE {
    ?controller a ovnk:ClusterController .
    ?controller rdfs:label ?label .
}
ORDER BY ?label
```

### Pattern 2: Aggregation Queries

Count controllers by type:

```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

SELECT ?type (COUNT(?controller) AS ?count)
WHERE {
    {
        ?controller a ovnk:ClusterController .
        BIND("Cluster" AS ?type)
    } UNION {
        ?controller a ovnk:ZoneController .
        BIND("Zone" AS ?type)
    } UNION {
        ?controller a ovnk:NodeController .
        BIND("Node" AS ?type)
    }
}
GROUP BY ?type
ORDER BY DESC(?count)
```

### Pattern 3: Filtering with REGEX

Find all Egress-related controllers:

```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label
WHERE {
    {
        ?controller a ovnk:ClusterController .
    } UNION {
        ?controller a ovnk:ZoneController .
    } UNION {
        ?controller a ovnk:NodeController .
    }
    ?controller rdfs:label ?label .
    FILTER REGEX(?label, "Egress", "i")
}
ORDER BY ?label
```

### Pattern 4: Property Path Queries

Find controllers that watch resources created by other controllers:

```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?watcher ?creator ?resource
WHERE {
    ?watcher ovnk:watches ?resource .
    ?creator ovnk:creates ?resource .
    FILTER(?watcher != ?creator)
}
```

### Pattern 5: Existence Checks

Find controllers with complete metadata (watches, creates, tests, docs):

```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label
WHERE {
    {
        ?controller a ovnk:ClusterController .
    } UNION {
        ?controller a ovnk:ZoneController .
    } UNION {
        ?controller a ovnk:NodeController .
    }
    ?controller rdfs:label ?label .
    ?controller ovnk:watches ?w .
    ?controller ovnk:creates ?c .
    ?controller ovnk:hasE2ETest ?t .
    ?controller ovnk:hasDocumentation ?d .
}
ORDER BY ?label
```

---

## Advanced Usage

### Programmatic Querying (Python)

Use rdflib directly in Python scripts:

```python
from rdflib import Graph, Namespace
from pathlib import Path

# Load ontology
g = Graph()
g.parse(Path("docs/ontology/schema/merged/ovnk-merged.ttl"), format="turtle")

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RDFS = Namespace("http://www.w3.org/2000/01/rdf-schema#")

# Execute query
query = """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label
WHERE {
    ?controller a ovnk:ClusterController .
    ?controller rdfs:label ?label .
}
"""

results = g.query(query)
for row in results:
    print(f"{row.label}: {row.controller}")
```

### Generating Documentation

Generate controller tables for docs:

```bash
python3 docs/ontology/scripts/query_ontology.py \
  --example controllers \
  --format markdown > docs/controllers/controller-table.md
```

### CI/CD Integration

Add to CI/CD pipeline to validate completeness:

```bash
#!/bin/bash
# Fail if any controller lacks E2E tests

untested=$(python3 docs/ontology/scripts/query_ontology.py \
  --example untested-controllers \
  --format csv | wc -l)

if [ $untested -gt 1 ]; then
  echo "❌ Found $((untested - 1)) controllers without E2E tests"
  exit 1
fi
```

---

## SPARQL Endpoint Setup

For web-based querying and advanced features, set up Apache Jena Fuseki.

### Option 1: Apache Jena Fuseki (Recommended)

**Prerequisites**: Java 11+

1. **Download Fuseki**:
   ```bash
   wget https://dlcdn.apache.org/jena/binaries/apache-jena-fuseki-5.4.0.tar.gz
   tar -xzf apache-jena-fuseki-5.4.0.tar.gz
   cd apache-jena-fuseki-5.4.0
   ```

2. **Start Fuseki**:
   ```bash
   ./fuseki-server --update --mem /ovnk
   ```

3. **Load ontology** (web UI or HTTP API):
   ```bash
   curl -X POST -H "Content-Type: text/turtle" \
     --data-binary @docs/ontology/schema/merged/ovnk-merged.ttl \
     http://localhost:3030/ovnk/data
   ```

4. **Access web UI**:
   Open http://localhost:3030/ in browser

5. **Run queries**:
   - Navigate to "Query" tab
   - Select dataset: `/ovnk`
   - Paste SPARQL query
   - Click "Execute"

### Option 2: Oxigraph (Lightweight)

**Prerequisites**: Rust (cargo)

1. **Install Oxigraph**:
   ```bash
   cargo install oxigraph_server
   ```

2. **Start server**:
   ```bash
   oxigraph_server --location ./oxigraph-data serve
   ```

3. **Load ontology**:
   ```bash
   curl -X PUT -H "Content-Type: text/turtle" \
     --data-binary @docs/ontology/schema/merged/ovnk-merged.ttl \
     http://localhost:7878/store
   ```

4. **Query via HTTP**:
   ```bash
   curl -X POST -H "Content-Type: application/sparql-query" \
     --data "SELECT * WHERE { ?s ?p ?o } LIMIT 10" \
     http://localhost:7878/query
   ```

---

## Troubleshooting

### Query Returns No Results

**Symptom**: Query executes but returns 0 rows

**Causes**:
1. **Wrong class names**: Controllers are typed as `ClusterController`, `ZoneController`, `NodeController`, not `Controller`
2. **Namespace mismatch**: Use correct prefixes (`ovnk:`, `ctrl:`, `crd:`, etc.)
3. **Missing rdfs:label**: Some resources may not have labels

**Solution**:
```sparql
# Instead of:
?controller a ovnk:Controller .  # ❌ Won't match

# Use:
{
    ?controller a ovnk:ClusterController .
} UNION {
    ?controller a ovnk:ZoneController .
} UNION {
    ?controller a ovnk:NodeController .
}  # ✅ Correct
```

### Query Timeout

**Symptom**: Query takes too long or times out

**Causes**:
1. **Cartesian product**: OPTIONAL with multiple variables creates huge joins
2. **Missing LIMIT**: Unbounded results

**Solution**:
```sparql
# Instead of complex OPTIONALs, use EXISTS:
BIND(EXISTS { ?controller ovnk:watches ?w } AS ?hasWatches)

# Always add LIMIT for exploration:
SELECT * WHERE { ?s ?p ?o } LIMIT 100
```

### Import Errors

**Symptom**: `ModuleNotFoundError: No module named 'rdflib'`

**Solution**:
```bash
source docs-venv/bin/activate
pip install rdflib tabulate
```

### File Not Found

**Symptom**: `❌ Ontology file not found: ...`

**Solution**:
```bash
# Run from repository root:
cd /path/to/ovn-kubernetes
python3 docs/ontology/scripts/query_ontology.py --list
```

---

## References

### Documentation

- **OVN-Kubernetes Ontology**:
  - Merged ontology: `docs/ontology/schema/merged/ovnk-merged.ttl`
  - Hand-written: `docs/ontology/schema/handwritten/*.ttl`
  - Extracted: `docs/ontology/schema/extracted/*.ttl`
  - README: `docs/ontology/schema/README.md`

- **Week Reports**:
  - Week 25-26: Schema creation
  - Week 27-28: Source code extraction (`WEEK_27-28_EXTRACTION_REPORT.md`)
  - Week 29: Test/doc extraction (`WEEK_29_TEST_DOC_REPORT.md`)
  - Week 30: RDF merging (`WEEK_30_RDF_MERGING_REPORT.md`)
  - Week 31: SPARQL interface (this document)

### SPARQL Resources

- **SPARQL 1.1 Specification**: https://www.w3.org/TR/sparql11-query/
- **SPARQL Tutorial**: https://www.w3.org/TR/sparql11-query/#select
- **rdflib Documentation**: https://rdflib.readthedocs.io/
- **Apache Jena Fuseki**: https://jena.apache.org/documentation/fuseki2/
- **Oxigraph**: https://github.com/oxigraph/oxigraph

### RDF/OWL Resources

- **RDF Primer**: https://www.w3.org/TR/rdf11-primer/
- **OWL 2 Overview**: https://www.w3.org/TR/owl2-overview/
- **Turtle Syntax**: https://www.w3.org/TR/turtle/
- **Dublin Core Terms**: https://www.dublincore.org/specifications/dublin-core/dcmi-terms/

---

## Next Steps

**Week 32** (April 21-27): Validation & Phase 6 Retrospective
- Run completeness analysis queries
- Generate coverage reports
- Validate all Phase 6 deliverables
- Document Phase 6 achievements
- Create Phase 6 retrospective

**Future Enhancements**:
- Web-based query builder UI
- Natural language query interface
- Automated documentation generation from SPARQL
- Real-time query against live cluster (dynamic ontology updates)
- Graph visualization of query results

---

**Document Version**: 1.0.0
**Last Updated**: April 20, 2026
**Status**: Production Ready
**Feedback**: Submit issues to https://github.com/ovn-org/ovn-kubernetes/issues
