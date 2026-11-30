# Must-Gather Testing Framework

Automated testing framework for validation queries using real-world must-gather samples.

> **Samples are not committed.** Must-gather dumps are hundreds of megabytes and are
> deliberately kept out of the repository (`samples/` is git-ignored). Collect your own
> as described below before running the suite. Documents in this directory that mention
> `samples/sample-real-001` describe a sample that was analysed locally; it is not
> present in a fresh checkout.

## Overview

This framework enables systematic testing of validation queries against a collection of must-gather samples to:

- Verify query correctness and coverage
- Identify false positives and false negatives
- Test performance with various cluster sizes
- Validate edge cases and special configurations
- Build confidence in production deployment

## Components

### 1. Test Suite (`must_gather_test_suite.py`)

Main test runner that executes validation queries against multiple samples.

**Features**:
- Automatic sample discovery
- Neo4j database management (clear between tests)
- Ingestion pipeline execution
- Validation query execution
- Results aggregation and comparison
- Report generation

### 2. Sample Manager (`sample_manager.py`)

CLI tool for managing the must-gather sample collection.

**Operations**:
- Add new samples to collection
- List and filter samples
- Validate sample completeness
- Export sample metadata
- Remove samples from collection

### 3. Sample Registry (`sample_registry.json`)

Central registry of all must-gather samples with metadata.

**Metadata**:
- Sample ID and name
- Cluster version
- Expected violations
- Tags for categorization
- Test suite assignments

## Quick Start

### Prerequisites

```bash
# Install dependencies
pip install -r ../infra/requirements.txt
pip install -r ../infra/requirements-phase2.txt

# Start Neo4j
docker run -d \
    --name neo4j-test \
    -p 7474:7474 \
    -p 7687:7687 \
    -e NEO4J_AUTH=neo4j/password \
    neo4j:5.10.0
```

### Collect Samples

```bash
# Create samples directory
mkdir -p samples

# Option 1: Copy existing must-gather
cp -r /path/to/must-gather samples/sample-001-healthy

# Option 2: Download from cluster
oc adm must-gather --dest-dir=samples/sample-002-production
```

### Register Samples

```bash
# Add sample to registry
python3 sample_manager.py add \
    --path samples/sample-001-healthy \
    --id sample-001-healthy \
    --name "Healthy 3-node cluster" \
    --cluster-version "4.15.0" \
    --tags baseline,healthy \
    --expected-violations 0

# List registered samples
python3 sample_manager.py list

# Validate sample completeness
python3 sample_manager.py validate --id sample-001-healthy
```

### Run Tests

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
    --sample-filter "healthy|baseline" \
    --output-dir ./test-results

# Verbose output
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --verbose
```

## Sample Collection Strategy

### Minimum Sample Set (10+ samples)

To thoroughly test validation queries, collect samples covering:

1. **Baseline Healthy** (2-3 samples)
   - Clean clusters with no known issues
   - Different sizes (small, medium, large)
   - Different versions (current, n-1, n-2)

2. **Known Violations** (3-4 samples)
   - EgressIP misconfigurations
   - NetworkPolicy enforcement gaps
   - OVN database inconsistencies
   - Service endpoint mismatches

3. **Performance Testing** (1-2 samples)
   - Large clusters (50+ nodes)
   - High pod density
   - Many namespaces

4. **Feature-Specific** (2-3 samples)
   - DPU/hardware offload
   - Multicast enabled
   - User-Defined Networks (UDN)
   - Hybrid networking

5. **Edge Cases** (1-2 samples)
   - Mid-upgrade state
   - Migration scenarios
   - Degraded state

### Sample Sources

- **Lab environments**: Controlled test clusters
- **Customer cases**: Real-world issues (anonymized)
- **CI/CD environments**: Automated test runs
- **Performance labs**: Large-scale clusters
- **Feature testing**: Special configuration testing

## Sample Registry Structure

### Sample Entry

```json
{
  "id": "sample-001-healthy",
  "name": "Healthy 3-node cluster",
  "description": "Baseline healthy cluster",
  "cluster_version": "4.15.0",
  "node_count": 3,
  "collection_date": "2026-04-15",
  "source": "lab-environment",
  "tags": ["baseline", "healthy", "4.15"],
  "expected_violations": 0,
  "notes": "Used as baseline for comparison"
}
```

### Categories

Group samples by purpose:

- **baseline**: Healthy reference clusters
- **violations**: Samples with known issues
- **performance**: Large-scale testing
- **features**: Feature-specific validation
- **edge-cases**: Unusual scenarios

### Test Suites

Define test suites for different scenarios:

- **smoke**: Quick validation (2-3 samples)
- **full**: Complete testing (all samples)
- **regression**: Known violation detection

## Test Results

### Output Structure

```
test-results/
├── test-suite-report.json          # Complete JSON report
├── test-suite-summary.txt          # Human-readable summary
└── samples/                        # Per-sample results
    ├── sample-001-healthy/
    │   └── result.json
    ├── sample-002-egressip/
    │   └── result.json
    └── ...
```

### Report Contents

**Test Suite Report**:
- Overall success/failure rate
- Health score statistics (avg, min, max)
- Total violations across all samples
- Query consistency analysis
- Per-sample detailed results

**Sample Result**:
- Ingestion metrics (resources imported)
- Validation metrics (queries passed/failed)
- Health score
- Violations count
- Execution timing
- Detailed violation list

### Interpreting Results

#### Success Criteria

✅ **Healthy samples** should have:
- Health score ≥ 95%
- Zero or minimal violations
- All critical queries passing

✅ **Violation samples** should have:
- Violations matching expected count
- Specific queries failing as expected
- No false positives

✅ **Performance samples** should:
- Complete within reasonable time
- Not cause memory issues
- Scale linearly with cluster size

#### Failure Investigation

❌ **False Positives**:
- Query reports violations that don't exist
- → Refine query logic
- → Update expected thresholds

❌ **False Negatives**:
- Query misses known violations
- → Enhance query coverage
- → Add missing validation logic

❌ **Query Errors**:
- Query fails to execute
- → Fix Cypher syntax
- → Handle missing data

❌ **Performance Issues**:
- Queries timeout on large clusters
- → Optimize query performance
- → Add indexes
- → Paginate results

## Query Refinement Workflow

### 1. Identify Issues

Run test suite and review results:

```bash
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password

# Review summary
cat test-results/test-suite-summary.txt
```

### 2. Investigate Failures

```bash
# Export sample metadata
python3 sample_manager.py export \
    --id sample-002-egressip \
    --output sample-002-metadata.json

# Review detailed results
cat test-results/samples/sample-002-egressip/result.json | jq
```

### 3. Refine Queries

Edit validation queries:

```bash
# Edit query
vi ../queries/validation/pod_validation.cypher

# Update config if needed
vi ../queries/validation/validation-config.json
```

### 4. Retest

```bash
# Test single sample
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --sample-filter "sample-002-egressip"

# Run full regression suite
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --sample-filter "violation"
```

### 5. Update Expected Values

If violations are legitimate:

```bash
# Update registry
vi sample_registry.json

# Update expected_violations count
```

## Performance Testing

### Testing Strategy

1. **Baseline** (small cluster): 3-5 nodes
   - Establish baseline query times
   - All queries should complete < 1 second

2. **Medium** (medium cluster): 10-20 nodes
   - Query times should scale linearly
   - All queries should complete < 5 seconds

3. **Large** (large cluster): 50-100+ nodes
   - Identify performance bottlenecks
   - Optimize slow queries
   - Set reasonable timeouts

### Performance Metrics

Track for each query:
- Execution time (ms)
- Memory usage
- Result set size
- Scaling factor (time vs. cluster size)

### Optimization Techniques

If queries are too slow:

1. **Add Indexes**
   ```cypher
   CREATE INDEX FOR (p:Pod) ON (p.name)
   CREATE INDEX FOR (n:Node) ON (n.name)
   ```

2. **Limit Result Sets**
   ```cypher
   // Add LIMIT for sample violations
   RETURN issue LIMIT 100
   ```

3. **Use Query Hints**
   ```cypher
   // Force specific execution plan
   USING INDEX p:Pod(name)
   ```

4. **Optimize Patterns**
   ```cypher
   // Avoid expensive operations
   // - Multiple OPTIONALs
   // - Cartesian products
   // - Deep traversals
   ```

## Continuous Integration

### Automated Testing

Add to CI/CD pipeline:

```yaml
# .github/workflows/validation-tests.yml
name: Validation Tests

on:
  pull_request:
    paths:
    - 'docs/ontology/runtime-kg/queries/**'

jobs:
  test:
    runs-on: ubuntu-latest
    services:
      neo4j:
        image: neo4j:5.10.0
        env:
          NEO4J_AUTH: neo4j/password
        ports:
        - 7687:7687

    steps:
    - uses: actions/checkout@v3

    - name: Set up Python
      uses: actions/setup-python@v4
      with:
        python-version: '3.11'

    - name: Install dependencies
      run: |
        pip install -r docs/ontology/runtime-kg/infra/requirements.txt

    - name: Download test samples
      run: |
        # Download from artifact storage
        ./scripts/download-test-samples.sh

    - name: Run validation tests
      run: |
        cd docs/ontology/runtime-kg/testing
        python3 must_gather_test_suite.py \
          --samples-dir ./samples \
          --neo4j-password password \
          --output-dir ./results

    - name: Upload results
      uses: actions/upload-artifact@v3
      with:
        name: test-results
        path: docs/ontology/runtime-kg/testing/results
```

### Regression Detection

Compare results across runs:

```bash
# Run current
python3 must_gather_test_suite.py \
    --samples-dir ./samples \
    --neo4j-password password \
    --output-dir ./results-current

# Compare with baseline
python3 compare_results.py \
    --baseline ./results-baseline/test-suite-report.json \
    --current ./results-current/test-suite-report.json
```

## Troubleshooting

### Common Issues

#### 1. "No samples found"

**Cause**: Samples directory is empty or invalid structure

**Solution**:
```bash
# Verify directory
ls -la samples/

# Check for must-gather markers
find samples/ -name "cluster-scoped-resources"

# Add samples
python3 sample_manager.py add --path /path/to/must-gather --id test-001 --name "Test"
```

#### 2. "Neo4j connection failed"

**Cause**: Neo4j not running or wrong credentials

**Solution**:
```bash
# Check Neo4j status
docker ps | grep neo4j

# Start Neo4j
docker start neo4j-test

# Verify credentials
docker logs neo4j-test | grep password
```

#### 3. "Ingestion failed"

**Cause**: Sample missing required files

**Solution**:
```bash
# Validate sample
python3 sample_manager.py validate --id sample-001

# Check for OVN data
find samples/sample-001 -name "ovn-nbctl*"
```

#### 4. "Validation timeout"

**Cause**: Query too slow for large cluster

**Solution**:
```bash
# Increase timeout in config
vi ../queries/validation/validation-config.json

# Or optimize query
vi ../queries/validation/<slow-query>.cypher
```

## Best Practices

### Sample Management

1. **Organize samples** by version and purpose
2. **Document each sample** with clear metadata
3. **Anonymize** customer data before adding
4. **Version control** sample registry
5. **Archive old samples** as versions change

### Testing Workflow

1. **Start with smoke tests** (2-3 samples)
2. **Add regression tests** for each bug fix
3. **Run full suite** before releases
4. **Track performance** trends over time
5. **Update expected values** when intentional

### Query Development

1. **Test on small sample** first
2. **Verify on known violations**
3. **Check false positives** on healthy samples
4. **Performance test** on large clusters
5. **Document query intent** and edge cases

## See Also

- [Validation Query Library](../queries/validation/README.md)
- Query Development Guide (TBD)
- Ingestion Pipeline (TBD)
- Neo4j Schema (TBD)
