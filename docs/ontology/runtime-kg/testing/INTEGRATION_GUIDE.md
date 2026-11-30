# Validation Pipeline Integration Guide

Complete guide for integrating and testing the end-to-end validation pipeline.

## Overview

The validation pipeline consists of four major components working together:

```
Must-Gather Sample
        ↓
┌───────────────────┐
│ Ingestion Pipeline│ (Weeks 1-6)
│ ├─ K8s Resources  │
│ ├─ OVN NBDB       │
│ └─ OVN SBDB       │
└───────────────────┘
        ↓
┌───────────────────┐
│   Neo4j Database  │ (Week 7-8)
│   with Schema     │
└───────────────────┘
        ↓
┌───────────────────┐
│ Validation Queries│ (Weeks 9-10)
│   (15 queries)    │
└───────────────────┘
        ↓
┌───────────────────┐
│ Reports & Metrics │ (Weeks 11-14)
│ ├─ Prometheus     │
│ ├─ Grafana        │
│ └─ HTML/PDF       │
└───────────────────┘
```

## Components

### 1. Ingestion Pipeline (Weeks 1-6)

**Location**: `../ingestion/`

**Scripts**:
- `extract_k8s_resources.py` - Kubernetes resource extraction (Weeks 1-2)
- `extract_ovn_nbdb.py` - OVN NBDB extraction (Weeks 3-4)
- `extract_ovn_sbdb.py` - OVN SBDB extraction (Week 5)
- `load_to_neo4j.py` - Neo4j bulk loader (Week 6)

**Expected Interface**:

```bash
# Kubernetes resources
python3 extract_k8s_resources.py \
    --input /path/to/must-gather \
    --output /tmp/extracted \
    --sample-id sample-001

# OVN NBDB
python3 extract_ovn_nbdb.py \
    --input /path/to/must-gather \
    --output /tmp/extracted \
    --sample-id sample-001

# OVN SBDB  
python3 extract_ovn_sbdb.py \
    --input /path/to/must-gather \
    --output /tmp/extracted \
    --sample-id sample-001

# Load to Neo4j
python3 load_to_neo4j.py \
    --input /tmp/extracted \
    --neo4j-uri bolt://localhost:7687 \
    --neo4j-user neo4j \
    --neo4j-password password
```

**Output Format**:

Scripts should print statistics to stdout:
- "Extracted N resources" (for resources)
- "Found N NBDB entries" (for NBDB)
- "Found N SBDB entries" (for SBDB)
- "Created N nodes" (for loader)
- "Created N relationships" (for loader)

### 2. Ingestion Integration Layer

**Location**: `testing/ingestion_integration.py`

**Purpose**: Provides clean interface between test suite and ingestion scripts.

**Features**:
- Subprocess execution of ingestion scripts
- Output parsing for statistics
- Error handling and timeouts
- Mock fallback when scripts missing
- Structured result format

**Usage**:

```python
from testing.ingestion_integration import IngestionPipeline

pipeline = IngestionPipeline(
    neo4j_uri="bolt://localhost:7687",
    neo4j_user="neo4j",
    neo4j_password="password"
)

stats = pipeline.ingest_sample(
    sample_path=Path("./samples/sample-001"),
    sample_id="sample-001"
)

print(f"Resources: {stats.resources_imported}")
print(f"NBDB entries: {stats.nbdb_entries_imported}")
print(f"Nodes created: {stats.nodes_created}")
```

### 3. Test Suite

**Location**: `testing/must_gather_test_suite.py`

**Purpose**: Execute validation on multiple samples and aggregate results.

**Integration**: Uses `IngestionIntegration` to run ingestion pipeline for each sample.

### 4. Validation Runner

**Location**: `queries/validation/runner.py`

**Purpose**: Execute validation queries against Neo4j database.

**Integration**: Used by test suite after ingestion completes.

## Setup Instructions

### Prerequisites

```bash
# Install Python dependencies
pip install -r ../infra/requirements.txt
pip install -r ../infra/requirements-phase2.txt

# Start Neo4j
docker run -d \
    --name neo4j-validation \
    -p 7474:7474 \
    -p 7687:7687 \
    -e NEO4J_AUTH=neo4j/password \
    neo4j:5.10.0

# Wait for Neo4j to start
sleep 30
```

### Load Neo4j Schema

```bash
# Load ontology schema (Week 7)
cd ../infra/schema
python3 load_schema.py \
    --neo4j-uri bolt://localhost:7687 \
    --neo4j-password password \
    --schema-file ovn-kubernetes-schema.cypher
```

### Prepare Ingestion Scripts

**Option 1: Use existing scripts** (if available from Weeks 1-6)

```bash
# Verify ingestion directory exists
ls -la ../ingestion/

# Should contain:
# - extract_k8s_resources.py
# - extract_ovn_nbdb.py
# - extract_ovn_sbdb.py
# - load_to_neo4j.py
```

**Option 2: Use mock ingestion** (for testing framework)

The integration layer automatically falls back to mock data when scripts are missing. This allows testing the framework before ingestion scripts are fully implemented.

Mock behavior:
- Counts YAML files as resources
- Looks for NBDB/SBDB marker files
- Returns realistic statistics
- Creates mock Neo4j data

### Collect Samples

```bash
# Method 1: From running cluster
./collect_samples.sh from-cluster sample-001 "Production cluster"

# Method 2: From existing must-gather
./collect_samples.sh from-dir /path/to/must-gather sample-002 "Test cluster"

# Method 3: From archive
./collect_samples.sh from-archive must-gather.tar.gz sample-003

# Verify samples
./collect_samples.sh list
./collect_samples.sh prepare
```

## Running Integration Tests

### Quick Integration Test

```bash
# Run integration test suite
./test_integration.sh --neo4j-password password
```

This tests:
1. ✓ Python dependencies installed
2. ✓ Neo4j connection works
3. ✓ Sample directory exists
4. ✓ Ingestion integration module loads
5. ✓ Validation runner module loads
6. ✓ Test suite module loads
7. ✓ Sample discovery works

### Full Validation Test

```bash
# Run on all samples
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --output-dir ./test-results

# Run on specific samples
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --sample-filter "sample-001" \
    --output-dir ./test-results-001

# Verbose output
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --verbose
```

### Review Results

```bash
# Text summary
cat test-results/test-suite-summary.txt

# JSON report
cat test-results/test-suite-report.json | jq

# Per-sample results
cat test-results/samples/sample-001/result.json | jq
```

## Integration Workflow

### 1. Single Sample Test

Test with one sample first to verify everything works:

```bash
# Collect sample
./collect_samples.sh from-cluster sample-test "Test cluster"

# Run test on single sample
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --sample-filter "sample-test" \
    --output-dir ./test-single \
    --verbose

# Review results
cat ./test-single/test-suite-summary.txt
```

### 2. Smoke Test

Quick test with 2-3 samples:

```bash
# Collect baseline samples
./collect_samples.sh from-cluster sample-001 "Healthy baseline"
./collect_samples.sh from-cluster sample-002 "Test cluster"

# Run smoke test
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --sample-filter "sample-001|sample-002" \
    --output-dir ./test-smoke
```

### 3. Full Test Suite

Test with all samples:

```bash
# Collect 10+ samples (see sample_registry.json for categories)

# Run full test
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --output-dir ./test-full

# Generate comparison if running multiple times
python3 compare_results.py \
    --baseline ./test-full-v1/test-suite-report.json \
    --current ./test-full-v2/test-suite-report.json \
    --text-output ./comparison.txt
```

## Troubleshooting

### Issue: "Ingestion script not found"

**Symptom**: Warnings like "Extractor script not found: .../extract_k8s_resources.py"

**Cause**: Ingestion scripts from Weeks 1-6 not in expected location

**Solutions**:

1. **Use mock ingestion** (temporary):
   - Integration layer automatically falls back to mock
   - Allows testing framework without real ingestion
   - Generates realistic sample data

2. **Create ingestion directory structure**:
   ```bash
   mkdir -p ../ingestion
   # Add ingestion scripts to this directory
   ```

3. **Specify custom ingestion directory**:
   ```python
   pipeline = IngestionPipeline(
       neo4j_uri="...",
       ingestion_dir=Path("/custom/path/to/ingestion")
   )
   ```

### Issue: "Neo4j connection failed"

**Symptom**: Cannot connect to Neo4j

**Solutions**:

```bash
# Check if Neo4j is running
docker ps | grep neo4j

# Start Neo4j
docker run -d \
    --name neo4j-validation \
    -p 7687:7687 \
    -e NEO4J_AUTH=neo4j/password \
    neo4j:5.10.0

# Check logs
docker logs neo4j-validation

# Verify connection
python3 -c "
from neo4j import GraphDatabase
driver = GraphDatabase.driver('bolt://localhost:7687', auth=('neo4j', 'password'))
driver.verify_connectivity()
print('Connected!')
"
```

### Issue: "Validation queries fail"

**Symptom**: All validation queries return errors

**Causes**:
1. Schema not loaded
2. No data in Neo4j
3. Query syntax errors

**Solutions**:

```bash
# 1. Verify schema loaded
docker exec neo4j-validation \
    cypher-shell -u neo4j -p password \
    "CALL db.schema.visualization()"

# 2. Check if data exists
docker exec neo4j-validation \
    cypher-shell -u neo4j -p password \
    "MATCH (n) RETURN count(n)"

# 3. Test individual query
cd ../queries/validation
python3 runner.py \
    --neo4j-password password \
    --query pod_validation
```

### Issue: "Sample discovery finds no samples"

**Symptom**: Test suite reports 0 samples discovered

**Cause**: Samples directory empty or invalid structure

**Solutions**:

```bash
# Check directory
ls -la testing/samples/

# Collect samples
cd testing
./collect_samples.sh from-cluster sample-001 "Test"

# Verify sample structure
./collect_samples.sh validate --id sample-001
```

### Issue: "Import errors when running test suite"

**Symptom**: ModuleNotFoundError for testing modules

**Cause**: Python path not set correctly

**Solution**:

```bash
# Run from testing directory
cd testing
python3 must_gather_test_suite.py ...

# Or set PYTHONPATH
export PYTHONPATH=/path/to/runtime-kg:$PYTHONPATH
python3 testing/must_gather_test_suite.py ...
```

## Development Workflow

### Adding New Validation Queries

1. Create query in `../queries/validation/`
2. Add to `validation-config.json`
3. Test on single sample
4. Run full regression suite
5. Update expected violations if needed

```bash
# Test new query
cd ../queries/validation
python3 runner.py \
    --neo4j-password password \
    --query my_new_validation

# Run regression
cd ../../testing
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --sample-filter "violation"
```

### Debugging Failed Tests

```bash
# 1. Run single sample with verbose
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --sample-filter "sample-002" \
    --verbose

# 2. Inspect Neo4j data
docker exec -it neo4j-validation \
    cypher-shell -u neo4j -p password

# 3. Run validation manually
cd ../queries/validation
python3 runner.py --neo4j-password password

# 4. Check sample result
cat test-results/samples/sample-002/result.json | jq .validation_results
```

### Performance Profiling

```bash
# Profile ingestion
time python3 -c "
from pathlib import Path
from testing.ingestion_integration import IngestionPipeline

pipeline = IngestionPipeline(
    neo4j_uri='bolt://localhost:7687',
    neo4j_user='neo4j',
    neo4j_password='password'
)

stats = pipeline.ingest_sample(
    sample_path=Path('./samples/sample-large'),
    sample_id='sample-large'
)
print(f'Duration: {stats.duration_seconds}s')
"

# Profile validation
time cd ../queries/validation && python3 runner.py \
    --neo4j-password password
```

## Next Steps

### Week 17: Current Focus

- [x] Create ingestion integration layer
- [x] Update test suite to use real ingestion
- [x] Create integration test script
- [x] Document setup and usage
- [ ] Collect 10+ must-gather samples
- [ ] Run initial validation tests
- [ ] Identify query issues

### Week 18: Query Refinement

- [ ] Analyze false positives
- [ ] Analyze false negatives
- [ ] Optimize slow queries
- [ ] Update expected violations
- [ ] Performance tuning

### Week 19+: Production Deployment

- [ ] CI/CD integration
- [ ] Automated testing
- [ ] Sample artifact storage
- [ ] Documentation updates
- [ ] Production deployment guide

## See Also

- [Testing Framework README](README.md)
- [Sample Registry](sample_registry.json)
- [Validation Queries](../queries/validation/README.md)
- [Deployment Guide](../deployment/README.md)
