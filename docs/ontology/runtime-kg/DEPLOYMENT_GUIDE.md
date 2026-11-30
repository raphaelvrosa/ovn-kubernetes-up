# Runtime Knowledge Graph Deployment Guide

Complete guide to deploying and using the OVN-Kubernetes runtime knowledge graph.

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Installation](#installation)
3. [Deployment](#deployment)
4. [Verification](#verification)
5. [Usage](#usage)
6. [Maintenance](#maintenance)
7. [Troubleshooting](#troubleshooting)

---

## Prerequisites

### System Requirements

- **Python**: 3.9 or later
- **Neo4j**: 5.0 or later
- **Memory**: 4GB RAM minimum (8GB recommended for production)
- **Disk**: 10GB minimum (scales with cluster size)

### Software Dependencies

```bash
# Python packages
pip install neo4j pyyaml rdflib tqdm

# Or install from requirements.txt
cd docs/ontology/runtime-kg
pip install -r requirements.txt
```

### Neo4j Installation

#### Option 1: Docker (Recommended for Testing)

```bash
docker run -d \
  --name ovnk-neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/yourpassword \
  -v $(pwd)/neo4j-data:/data \
  neo4j:5.26
```

#### Option 2: Native Installation

```bash
# Ubuntu/Debian
wget -O - https://debian.neo4j.com/neotechnology.gpg.key | sudo apt-key add -
echo 'deb https://debian.neo4j.com stable latest' | sudo tee /etc/apt/sources.list.d/neo4j.list
sudo apt-get update
sudo apt-get install neo4j

# Start Neo4j
sudo systemctl start neo4j
```

#### Option 3: Neo4j Desktop

Download from https://neo4j.com/download/

---

## Installation

### 1. Clone Repository

```bash
git clone https://github.com/ovn-org/ovn-kubernetes.git
cd ovn-kubernetes/docs/ontology/runtime-kg
```

### 2. Install Python Dependencies

```bash
pip install -r requirements.txt
```

### 3. Verify Installation

```bash
# Test Neo4j connection
python3 -c "from neo4j import GraphDatabase; print('Neo4j driver OK')"

# Test YAML parsing
python3 -c "import yaml; print('YAML OK')"

# Test RDF parsing
python3 -c "from rdflib import Graph; print('RDFLib OK')"
```

---

## Deployment

### Step 1: Collect Must-Gather

```bash
# On OpenShift cluster
oc adm must-gather --image=quay.io/openshift/origin-must-gather

# Extract to known location
MUST_GATHER_DIR=/path/to/must-gather-TIMESTAMP
```

### Step 2: Extract Runtime Data

```bash
cd docs/ontology/runtime-kg/loader

# Parse must-gather and generate Cypher statements
python3 parse_must_gather.py \
  --input $MUST_GATHER_DIR \
  --output runtime_data.cql
```

**Expected output:**
```
Validating must-gather directory...
✓ Found namespaces/
✓ Found ovnkube-master pod
Extracting resources...
  Extracting Kubernetes Resources: 100%
  Extracting OVN Northbound DB: 100%
  Extracting OVN Southbound DB: 100%

Extraction Statistics:
  Pods: 145
  Services: 67
  LogicalSwitchPorts: 145
  LogicalSwitches: 23
  ...

✓ Generated: runtime_data.cql (14,523 Cypher statements)
```

### Step 3: Generate Neo4j Schema

```bash
cd ../schema

# Generate schema from OWL ontology
python3 import_ontology_schema.py \
  --ontology-dir ../../schema/merged \
  --output neo4j_schema.cql
```

**Expected output:**
```
Loading ontology from: docs/ontology/schema/merged/ovnk-merged.ttl
Loaded ontology with 1611 triples
Extracting schema from ontology...

Schema Extraction Statistics:
  Classes: 30
  Object Properties: 20
  Datatype Properties: 17
  Constraints: 13
  Indexes: 5

✓ Successfully wrote 61 schema statements
✓ Output file: neo4j_schema.cql
```

### Step 4: Load Schema to Neo4j

**IMPORTANT:** Use `--skip-auto-indexes` when loading schema files with UNIQUE constraints.

```bash
# Set Neo4j password
export NEO4J_PASSWORD=yourpassword

# Load schema (skip auto-indexes to allow constraints to create their own indexes)
cd ../loader
python3 load_to_neo4j.py \
  --input ../schema/neo4j_schema.cql \
  --skip-auto-indexes \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password $NEO4J_PASSWORD
```

**Why `--skip-auto-indexes`?**

In Neo4j 5.x, UNIQUE constraints automatically create backing indexes. If regular indexes are created first (which the loader does by default), constraint creation fails with "index already exists" error. The `--skip-auto-indexes` flag prevents this conflict.

**Expected output:**
```
Connecting to Neo4j at bolt://localhost:7687...
✓ Connected successfully
Skipping automatic index creation (--skip-auto-indexes specified)
Note: Schema file should define its own constraints/indexes
Loading Cypher file: ../schema/neo4j_schema.cql
Creating nodes: 100%
Creating relationships: 100%

Statistics:
  Nodes created: 0
  Relationships created: 0
  Constraints created: 4
  Indexes created: 1 (from constraints)

✓ Load complete
```

### Step 5: Load Runtime Data to Neo4j

```bash
python3 load_to_neo4j.py \
  --input runtime_data.cql \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password $NEO4J_PASSWORD \
  --batch-size 100
```

**Expected output:**
```
Connecting to Neo4j at bolt://localhost:7687...
✓ Connected successfully
Loading Cypher file: runtime_data.cql
Creating nodes: 100% |████████████████| 8734/8734
Creating relationships: 100% |████████| 5789/5789

Statistics:
  Nodes created: 8734
  Relationships created: 5789
  Properties set: 42156
  Time elapsed: 127.3s

✓ Load complete
```

---

## Verification

### Check Neo4j Browser

Open http://localhost:7474

**Login:**
- Username: `neo4j`
- Password: `yourpassword`

### Verify Schema

```cypher
// Show all constraints
SHOW CONSTRAINTS

// Show all indexes
SHOW INDEXES
```

**Expected constraints:**
- `pod_unique` on (namespace, name)
- `service_unique` on (namespace, name)
- `logicalswitch_uuid_unique` on uuid
- ... (13 total)

**Expected indexes:**
- `pod_namespace` on namespace
- `logicalswitchport_name` on name
- ... (5 total)

### Verify Data Loading

```cypher
// Count all nodes
MATCH (n)
RETURN labels(n)[0] as type, count(*) as count
ORDER BY count DESC
```

**Expected output (example):**
```
type                    | count
------------------------|------
Pod                     | 145
LogicalSwitchPort       | 145
Service                 | 67
LogicalSwitch           | 23
Node                    | 6
...
```

### Verify Relationships

```cypher
// Count all relationships
MATCH ()-[r]->()
RETURN type(r) as relationship, count(*) as count
ORDER BY count DESC
```

**Expected output:**
```
relationship  | count
--------------|------
MAPPED_TO     | 145
ATTACHED_TO   | 290
BINDS         | 145
RUNS_ON       | 145
...
```

### Run Sample Query

```cypher
// Find a pod and its OVN infrastructure
MATCH (p:Pod {namespace: 'default'})
WITH p LIMIT 1
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)
OPTIONAL MATCH (lsp)<-[:BINDS]-(pb:PortBinding)
OPTIONAL MATCH (pb)-[:BOUND_TO]->(ch:Chassis)
RETURN p.name, lsp.name, ls.name, ch.hostname
```

**Expected:** Should return pod with full OVN path.

---

## Usage

### Running Debugging Queries

```bash
cd docs/ontology/runtime-kg/queries

# List available queries
python3 run_debug_query.py list

# Check pod connectivity
python3 run_debug_query.py connectivity \
  --pod1 default/nginx-abc123 \
  --pod2 default/postgres-xyz456 \
  --neo4j-password $NEO4J_PASSWORD

# Find orphaned resources
python3 run_debug_query.py orphaned-lsps \
  --neo4j-password $NEO4J_PASSWORD

# Check service endpoints
python3 run_debug_query.py service-endpoints \
  --namespace default \
  --service my-service \
  --neo4j-password $NEO4J_PASSWORD
```

### Custom Queries

```bash
# Using cypher-shell
cypher-shell -u neo4j -p $NEO4J_PASSWORD

# Execute query
neo4j> MATCH (p:Pod {namespace: 'default'}) RETURN count(p);
```

### Exporting Results

```bash
# Export to JSON
python3 run_debug_query.py orphaned-lsps \
  --format json \
  --neo4j-password $NEO4J_PASSWORD > orphaned.json

# Export to CSV
python3 run_debug_query.py orphaned-lsps \
  --format csv \
  --neo4j-password $NEO4J_PASSWORD > orphaned.csv
```

---

## Maintenance

### Updating Data

To refresh with new must-gather data:

```bash
# 1. Clear existing data
cypher-shell -u neo4j -p $NEO4J_PASSWORD <<EOF
MATCH (n) DETACH DELETE n;
EOF

# 2. Re-apply schema (constraints/indexes)
cd docs/ontology/runtime-kg/loader
python3 load_to_neo4j.py \
  --input ../schema/neo4j_schema.cql \
  --neo4j-password $NEO4J_PASSWORD

# 3. Parse new must-gather
python3 parse_must_gather.py \
  --input /path/to/new-must-gather \
  --output runtime_data.cql

# 4. Load new data
python3 load_to_neo4j.py \
  --input runtime_data.cql \
  --neo4j-password $NEO4J_PASSWORD
```

### Backup and Restore

```bash
# Backup
neo4j-admin dump --database=neo4j --to=/backup/neo4j-backup.dump

# Restore
neo4j-admin load --from=/backup/neo4j-backup.dump --database=neo4j --force
```

### Performance Tuning

**Neo4j Configuration** (`neo4j.conf`):

```properties
# Increase heap size for large clusters
dbms.memory.heap.initial_size=2g
dbms.memory.heap.max_size=4g

# Increase page cache
dbms.memory.pagecache.size=2g

# Enable query logging
dbms.logs.query.enabled=true
dbms.logs.query.threshold=1s
```

**Query Optimization:**

```cypher
// Profile slow queries
PROFILE MATCH (p:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN count(*)

// Add missing indexes
CREATE INDEX pod_phase IF NOT EXISTS FOR (p:Pod) ON (p.phase);
CREATE INDEX node_name IF NOT EXISTS FOR (n:Node) ON (n.name);
```

---

## Troubleshooting

### Issue: Cannot Connect to Neo4j

**Symptoms:**
```
ERROR: Unable to connect to Neo4j at bolt://localhost:7687
```

**Solutions:**

1. Check Neo4j is running:
   ```bash
   docker ps | grep neo4j
   # or
   sudo systemctl status neo4j
   ```

2. Check port is accessible:
   ```bash
   nc -zv localhost 7687
   ```

3. Check credentials:
   ```bash
   cypher-shell -u neo4j -p yourpassword
   ```

### Issue: Constraint Violations During Load

**Symptoms:**
```
ERROR: Node already exists with label `Pod` and property `namespace` = 'default', `name` = 'nginx'
```

**Cause:** Duplicate data in must-gather or data already loaded.

**Solution:**
```bash
# Clear existing data and reload
cypher-shell -u neo4j -p $NEO4J_PASSWORD <<EOF
MATCH (n) DETACH DELETE n;
EOF
```

### Issue: Out of Memory During Load

**Symptoms:**
```
ERROR: Java heap space
```

**Solution:** Increase Neo4j heap size in `neo4j.conf`:
```properties
dbms.memory.heap.max_size=8g
```

### Issue: Slow Queries

**Diagnosis:**
```cypher
PROFILE MATCH (p:Pod {namespace: 'default'}) RETURN p
```

**Look for:** "AllNodesScan" instead of "NodeIndexSeek"

**Solution:** Add missing indexes:
```cypher
CREATE INDEX pod_namespace IF NOT EXISTS FOR (p:Pod) ON (p.namespace);
```

### Issue: Missing Relationships

**Symptoms:** Queries return NULL for expected relationships.

**Diagnosis:**
```cypher
// Check if LSPs exist
MATCH (lsp:LogicalSwitchPort) RETURN count(lsp)

// Check if Pods are mapped
MATCH (p:Pod)
OPTIONAL MATCH (p)-[:MAPPED_TO]->(lsp)
WHERE lsp IS NULL
RETURN p.namespace, p.name
```

**Cause:** Must-gather incomplete or parsing failed.

**Solution:** Re-run extractor with verbose logging:
```bash
python3 parse_must_gather.py \
  --input $MUST_GATHER_DIR \
  --output runtime_data.cql \
  --verbose
```

---

## Production Deployment Checklist

- [ ] Neo4j installed and configured
- [ ] Sufficient memory allocated (8GB+ for production)
- [ ] Backup strategy in place
- [ ] Monitoring configured
- [ ] Schema applied successfully
- [ ] Sample data loaded and verified
- [ ] All constraints created
- [ ] All indexes created
- [ ] Sample queries tested
- [ ] Documentation accessible to team
- [ ] Access controls configured
- [ ] Network security configured (firewall rules)

---

## Architecture Diagram

```
┌─────────────────────┐
│   Must-Gather       │
│   (OpenShift)       │
└──────────┬──────────┘
           │
           │ extract
           ▼
┌─────────────────────┐
│  parse_must_gather  │
│     (Python)        │
└──────────┬──────────┘
           │
           │ generates
           ▼
┌─────────────────────┐     ┌──────────────────┐
│  runtime_data.cql   │     │ neo4j_schema.cql │
│  (Cypher)           │     │ (from OWL)       │
└──────────┬──────────┘     └────────┬─────────┘
           │                         │
           │ load                    │ apply
           ▼                         ▼
┌──────────────────────────────────────┐
│           Neo4j Database             │
│  ┌────────────────────────────────┐  │
│  │  Nodes: Pod, Service, LSP...   │  │
│  │  Relationships: MAPPED_TO...   │  │
│  │  Constraints & Indexes         │  │
│  └────────────────────────────────┘  │
└──────────┬───────────────────────────┘
           │
           │ query
           ▼
┌─────────────────────┐
│  run_debug_query.py │
│  (CLI Tool)         │
└─────────────────────┘
```

---

## Next Steps

After successful deployment:

1. **Explore the data**: Run sample queries from `queries/README.md`
2. **Learn Cypher**: Follow `QUERY_WRITING_GUIDE.md`
3. **Troubleshoot issues**: Use `TROUBLESHOOTING_GUIDE.md`
4. **Customize queries**: Add custom queries to `queries/debug_queries.py`
5. **Automate**: Integrate with CI/CD for continuous graph updates

---

## Support and Resources

- **Documentation**: `docs/ontology/runtime-kg/`
- **Query Examples**: `queries/README.md`
- **Troubleshooting**: `TROUBLESHOOTING_GUIDE.md`
- **Query Writing**: `QUERY_WRITING_GUIDE.md`
- **Neo4j Docs**: https://neo4j.com/docs/
- **Cypher Reference**: https://neo4j.com/docs/cypher-manual/current/

---

## FAQ

**Q: How often should I refresh the knowledge graph?**

A: After significant cluster changes or when debugging issues. For continuous monitoring, consider daily updates.

**Q: Can I query the graph while loading data?**

A: Yes, but performance may be degraded. Consider loading during maintenance windows for large clusters.

**Q: What cluster sizes are supported?**

A: Tested with clusters up to 1000 pods. Larger clusters may require memory tuning.

**Q: Can I use this with vanilla Kubernetes?**

A: Partially. The K8s resource extraction works, but OVN-specific queries require OVN-Kubernetes.

**Q: How do I contribute new queries?**

A: Add methods to `queries/debug_queries.py` and tests to `tests/test_debug_queries.py`.
