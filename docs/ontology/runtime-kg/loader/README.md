# Must-Gather Parser and Neo4j Loader

Orchestrates all extractors and loads runtime knowledge graph into Neo4j.

## Overview

The loader directory contains two main components:

1. **parse_must_gather.py** - Orchestrates K8s, NBDB, and SBDB extractors
2. **load_to_neo4j.py** - Loads Cypher statements into Neo4j database

## parse_must_gather.py

Unified parser that runs all three extractors in sequence and generates a complete knowledge graph.

### Features

- ✅ Auto-detects must-gather structure
- ✅ Runs K8s, NBDB, SBDB extractors in order
- ✅ Merges Cypher statements
- ✅ Handles partial must-gather (missing NBDB/SBDB)
- ✅ Progress reporting with `tqdm`
- ✅ Optional direct loading to Neo4j
- ✅ Statistics summary

### Usage

#### Extract to File

```bash
python3 parse_must_gather.py \
  --input /path/to/must-gather.local.123456789/ \
  --output runtime_graph.cql
```

#### Extract and Load to Neo4j

```bash
python3 parse_must_gather.py \
  --input /path/to/must-gather.local.123456789/ \
  --load-to-neo4j \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password
```

#### Extract to Stdout (pipe to cypher-shell)

```bash
python3 parse_must_gather.py \
  --input /path/to/must-gather/ \
  --output - | cypher-shell -u neo4j -p password
```

### Extraction Order

1. **Kubernetes Resources** (Week 1-2 extractor)
   - Namespaces, Pods, Services, NetworkPolicies, etc.

2. **OVN NBDB** (Week 3-4 extractor)
   - Logical Switches, Logical Switch Ports, Routers, NATs, ACLs, etc.

3. **OVN SBDB** (Week 5 extractor)
   - Chassis, Datapath Bindings, Port Bindings, MAC Bindings

### Output Example

```
2026-05-06 14:30:00,000 - INFO - Parsing must-gather: /path/to/must-gather/
Extracting resources: 100%|████████| 3/3 [00:05<00:00,  1.67s/it]
2026-05-06 14:30:05,000 - INFO - Extraction complete. Generated 150 Cypher statements
============================================================
Extraction Summary:
  Total Cypher statements: 150
  Total errors: 0

Kubernetes Resources:
  Pods: 25
  Services: 10
  Namespaces: 5

OVN NBDB Resources:
  Logical Switches: 7
  Logical Switch Ports: 30
  Logical Routers: 2

OVN SBDB Resources:
  Chassis: 3
  Port Bindings: 30
  Datapath Bindings: 7
============================================================
```

---

## load_to_neo4j.py

Loads Cypher statements from file into Neo4j database.

### Features

- ✅ Batch loading for performance
- ✅ Automatic index creation
- ✅ Graph validation
- ✅ Clear database option
- ✅ Error tracking
- ✅ Progress reporting

### Prerequisites

**Start Neo4j:**

```bash
# Using Docker
docker run -d \
  --name neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/password \
  neo4j:5

# Using Podman
podman run -d \
  --name neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/password \
  neo4j:5
```

Access Neo4j Browser: http://localhost:7474

### Usage

#### Basic Load

```bash
python3 load_to_neo4j.py \
  --input runtime_graph.cql \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password
```

#### Clear Database First (DESTRUCTIVE)

```bash
python3 load_to_neo4j.py \
  --input runtime_graph.cql \
  --clear-first \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password
```

**Warning:** `--clear-first` deletes all existing data in Neo4j!

#### Load with Validation

```bash
python3 load_to_neo4j.py \
  --input runtime_graph.cql \
  --validate \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password
```

#### Load Schema File with UNIQUE Constraints

**IMPORTANT for Neo4j 5.x:** When loading schema files containing UNIQUE constraints, use `--skip-auto-indexes`:

```bash
python3 load_to_neo4j.py \
  --input ../schema/neo4j_schema.cql \
  --skip-auto-indexes \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password
```

**Why `--skip-auto-indexes`?**

In Neo4j 5.x, creating a UNIQUE constraint automatically creates a backing index on the same property. This means:

1. If a regular index already exists on a property
2. And you try to create a UNIQUE constraint on that same property
3. Neo4j will fail with: `ERROR: There already exists an index (:NodeLabel {property}). A constraint cannot be created until the index has been dropped.`

The `--skip-auto-indexes` flag prevents the loader from creating regular indexes before processing the schema file. This allows UNIQUE constraints to be created successfully, which then implicitly create their own backing indexes.

**When to use `--skip-auto-indexes`:**
- ✅ When loading schema files from `import_ontology_schema.py`
- ✅ When loading any .cql file containing `CREATE CONSTRAINT ... REQUIRE ... IS UNIQUE`
- ❌ When loading runtime data files (use auto-indexes for performance)

### Indexes Created

The loader automatically creates indexes on:

**Kubernetes:**
- `(Pod)` on `(namespace, name)`
- `(Service)` on `(namespace, name)`
- `(Namespace)` on `(name)`

**OVN NBDB:**
- `(LogicalSwitchPort)` on `(uuid)`, `(name)`
- `(LogicalSwitch)` on `(uuid)`
- `(LogicalRouter)` on `(uuid)`

**OVN SBDB:**
- `(PortBinding)` on `(uuid)`, `(logical_port)`
- `(Chassis)` on `(uuid)`, `(hostname)`
- `(DatapathBinding)` on `(uuid)`

### Output Example

```
2026-05-06 14:35:00,000 - INFO - Connected to Neo4j at bolt://localhost:7687
Creating indexes: 100%|████████| 12/12 [00:02<00:00,  5.23it/s]
2026-05-06 14:35:02,000 - INFO - ✓ Created 12 indexes
2026-05-06 14:35:02,000 - INFO - Loading 150 Cypher statements...
  CREATE statements: 140
  MATCH/MERGE statements: 10
Creating nodes: 100%|████████| 140/140 [00:03<00:00, 42.15it/s]
Creating relationships: 100%|████████| 10/10 [00:01<00:00,  8.33it/s]
2026-05-06 14:35:06,000 - INFO - ✓ Loaded 150 statements
============================================================
Neo4j Loading Statistics:
  Statements executed: 150
  Nodes created: 140
  Relationships created: 85
  Errors: 0
============================================================
Validation Results:
  Total nodes: 140
  Total relationships: 85
  Pods: 25
  Logical Switch Ports: 30
  Port Bindings: 30
  Chassis: 3
  Orphaned LSPs (no pod): 5
  Orphaned PortBindings (no LSP): 0
============================================================
```

---

## Complete Workflow

### Step-by-Step

```bash
# 1. Start Neo4j
docker run -d --name neo4j -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/password neo4j:5

# 2. Parse must-gather and load to Neo4j (all-in-one)
python3 parse_must_gather.py \
  --input /path/to/must-gather.local.123456789/ \
  --load-to-neo4j \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password

# 3. Open Neo4j Browser
open http://localhost:7474
```

### Alternative: Two-Step Process

```bash
# Step 1: Extract to file
python3 parse_must_gather.py \
  --input /path/to/must-gather/ \
  --output runtime_graph.cql

# Step 2: Load to Neo4j
python3 load_to_neo4j.py \
  --input runtime_graph.cql \
  --clear-first \
  --validate \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-user neo4j \
  --neo4j-password password
```

---

## Troubleshooting

### Issue: "Cannot connect to Neo4j"

**Cause:** Neo4j not running or wrong URL

**Fix:**
```bash
# Check if Neo4j is running
docker ps | grep neo4j

# Check Neo4j logs
docker logs neo4j

# Verify port is listening
netstat -an | grep 7687
```

### Issue: "Authentication failed"

**Cause:** Wrong username/password

**Fix:** Default credentials are `neo4j/neo4j` on first start. Change password via Neo4j Browser.

### Issue: "ModuleNotFoundError: No module named 'neo4j'"

**Cause:** neo4j Python package not installed

**Fix:**
```bash
source docs-venv/bin/activate
pip install neo4j
```

### Issue: "Must-gather path is not a directory"

**Cause:** Wrong path or path is a tar.gz file

**Fix:** Extract must-gather first:
```bash
tar -xzf must-gather.local.123456789.tar.gz
python3 parse_must_gather.py --input must-gather.local.123456789/ --output out.cql
```

### Issue: Nested Must-Gather Structure

**Cause:** Must-gather archives often have nested directory structure:
```
must-gather.local.123/
  quay-io-openshift-origin-must-gather-sha256-abc/
    namespaces/
    cluster-scoped-resources/
    network_logs/
```

**Symptoms:** Parser reports "Expected directories not found" but suggests a nested path

**Fix:** Use the inner directory path suggested by the parser:
```bash
python3 parse_must_gather.py \
  --input must-gather.local.123/quay-io-openshift-origin-must-gather-sha256-abc/ \
  --output out.cql
```

The parser now automatically detects nested structures and provides the correct path to use.

### Issue: "Orphaned nodes" in validation

**Cause:** Relationships not created due to UUID mismatches

**Fix:** Check that all three extractors ran successfully. UUIDs must be consistent across NBDB/SBDB.

---

## Performance

### Extraction Performance

| Cluster Size | Pods | Nodes | Must-Gather Size | Extraction Time |
|--------------|------|-------|------------------|-----------------|
| Small (10 nodes) | 100 | 10 | ~500 MB | ~10s |
| Medium (50 nodes) | 500 | 50 | ~2 GB | ~45s |
| Large (100 nodes) | 1000 | 100 | ~5 GB | ~2min |

### Loading Performance

| Statements | Nodes | Relationships | Loading Time (batch=100) |
|------------|-------|---------------|--------------------------|
| 500 | 450 | 250 | ~15s |
| 2000 | 1800 | 1000 | ~45s |
| 5000 | 4500 | 2500 | ~2min |

**Tips for Performance:**
- Increase `--batch-size` for faster loading (default: 100)
- Use SSD for Neo4j data directory
- Allocate more memory to Neo4j (edit `NEO4J_HEAP_MEMORY`)

---

## Validation Queries

After loading, run validation queries in Neo4j Browser:

### Check Node Counts

```cypher
CALL db.labels() YIELD label
CALL apoc.cypher.run('MATCH (n:'+label+') RETURN count(n) as count', {})
YIELD value
RETURN label, value.count as count
ORDER BY count DESC
```

### Find Orphaned Resources

```cypher
// Pods without LSP
MATCH (p:Pod)
WHERE NOT (p)-[:MAPPED_TO]->(:LogicalSwitchPort)
RETURN p.name, p.namespace

// LSPs without Pod
MATCH (lsp:LogicalSwitchPort)
WHERE NOT (lsp)<-[:MAPPED_TO]-(:Pod)
RETURN lsp.name

// PortBindings without Chassis
MATCH (pb:PortBinding)
WHERE pb.chassis = '' OR NOT (pb)-[:ON_CHASSIS]->(:Chassis)
RETURN pb.logical_port
```

### Verify Complete Chains

```cypher
// Pod → Node chain
MATCH path = (p:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
             <-[:BINDS]-(pb:PortBinding)
             -[:ON_CHASSIS]->(ch:Chassis)
             -[:RUNS_ON]->(n:Node)
RETURN count(path)
```

---

## See Also

- **K8s Extractor**: `../extractors/extract_k8s_resources.py`
- **NBDB Extractor**: `../extractors/extract_ovn_nbdb.py`
- **SBDB Extractor**: `../extractors/extract_ovn_sbdb.py`
- **Test Suite**: `../tests/test_parser.py`
- **Implementation Plan**: `../RUNTIME_KG_IMPLEMENTATION_PLAN.md`

## References

- **Neo4j Python Driver**: https://neo4j.com/docs/python-manual/current/
- **Neo4j Cypher Manual**: https://neo4j.com/docs/cypher-manual/current/
- **Neo4j Browser Guide**: https://neo4j.com/docs/browser-manual/current/
