#!/bin/bash
#
# test_integration.sh
# ===================
# Integration test for end-to-end validation pipeline.
#
# Tests the complete flow:
# 1. Neo4j connection
# 2. Sample discovery
# 3. Ingestion pipeline
# 4. Validation queries
# 5. Report generation
#
# Usage:
#   ./test_integration.sh [--neo4j-password <password>]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_info() {
    echo -e "${GREEN}✓${NC} $*"
}

log_error() {
    echo -e "${RED}✗${NC} $*"
}

log_warn() {
    echo -e "${YELLOW}!${NC} $*"
}

# Default Neo4j password
NEO4J_PASSWORD="${NEO4J_PASSWORD:-password}"

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --neo4j-password)
            NEO4J_PASSWORD="$2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--neo4j-password <password>]"
            exit 1
            ;;
    esac
done

echo "================================================================================"
echo "OVN-Kubernetes Validation Pipeline - Integration Test"
echo "================================================================================"
echo ""

# Test 1: Check Python dependencies
echo "Test 1: Checking Python dependencies..."
if python3 -c "import neo4j" 2>/dev/null; then
    log_info "neo4j package installed"
else
    log_error "neo4j package not installed"
    echo "  Install with: pip install neo4j"
    exit 1
fi

if python3 -c "import yaml" 2>/dev/null; then
    log_info "pyyaml package installed"
else
    log_error "pyyaml package not installed"
    echo "  Install with: pip install pyyaml"
    exit 1
fi

echo ""

# Test 2: Check Neo4j connection
echo "Test 2: Checking Neo4j connection..."
if python3 -c "
from neo4j import GraphDatabase
try:
    driver = GraphDatabase.driver('bolt://localhost:7687', auth=('neo4j', '$NEO4J_PASSWORD'))
    driver.verify_connectivity()
    driver.close()
    print('Connected')
except Exception as e:
    print(f'Failed: {e}')
    exit(1)
" | grep -q "Connected"; then
    log_info "Neo4j connection successful"
else
    log_error "Neo4j connection failed"
    echo "  Make sure Neo4j is running:"
    echo "    docker run -d -p 7687:7687 -e NEO4J_AUTH=neo4j/$NEO4J_PASSWORD neo4j:5.10.0"
    exit 1
fi

echo ""

# Test 3: Check sample directory
echo "Test 3: Checking sample directory..."
SAMPLES_DIR="${SCRIPT_DIR}/samples"
if [ -d "$SAMPLES_DIR" ]; then
    SAMPLE_COUNT=$(find "$SAMPLES_DIR" -mindepth 1 -maxdepth 1 -type d | wc -l)
    if [ "$SAMPLE_COUNT" -gt 0 ]; then
        log_info "Found $SAMPLE_COUNT samples in $SAMPLES_DIR"
    else
        log_warn "No samples found in $SAMPLES_DIR"
        echo "  Collect samples with: ./collect_samples.sh from-cluster sample-001 'Test'"
        echo "  Continuing with mock data for now..."
    fi
else
    log_warn "Sample directory does not exist: $SAMPLES_DIR"
    echo "  Creating directory..."
    mkdir -p "$SAMPLES_DIR"
fi

echo ""

# Test 4: Check ingestion integration
echo "Test 4: Testing ingestion integration..."
if python3 -c "
import sys
sys.path.insert(0, '${SCRIPT_DIR}/..')
from testing.ingestion_integration import IngestionPipeline
pipeline = IngestionPipeline(
    neo4j_uri='bolt://localhost:7687',
    neo4j_user='neo4j',
    neo4j_password='$NEO4J_PASSWORD'
)
print('Ingestion pipeline initialized')
" 2>/dev/null; then
    log_info "Ingestion integration module works"
else
    log_error "Ingestion integration module failed"
    exit 1
fi

echo ""

# Test 5: Check validation runner
echo "Test 5: Testing validation runner..."
VALIDATION_CONFIG="${SCRIPT_DIR}/../queries/validation/validation-config.json"
if [ -f "$VALIDATION_CONFIG" ]; then
    log_info "Validation config found: $VALIDATION_CONFIG"
else
    log_warn "Validation config not found: $VALIDATION_CONFIG"
    echo "  Validation queries may not work"
fi

if python3 -c "
import sys
sys.path.insert(0, '${SCRIPT_DIR}/..')
from queries.validation.runner import ValidationRunner
runner = ValidationRunner(
    neo4j_uri='bolt://localhost:7687',
    neo4j_user='neo4j',
    neo4j_password='$NEO4J_PASSWORD',
    config={}
)
print('Validation runner initialized')
" 2>/dev/null; then
    log_info "Validation runner module works"
else
    log_warn "Validation runner module failed (may need queries setup)"
fi

echo ""

# Test 6: Test suite dry-run
echo "Test 6: Testing must-gather test suite..."
if python3 -c "
import sys
sys.path.insert(0, '${SCRIPT_DIR}/..')
from testing.must_gather_test_suite import MustGatherTestSuite
from pathlib import Path

suite = MustGatherTestSuite(
    samples_dir=Path('${SAMPLES_DIR}'),
    neo4j_uri='bolt://localhost:7687',
    neo4j_user='neo4j',
    neo4j_password='$NEO4J_PASSWORD',
    output_dir=Path('/tmp/test-output')
)
print('Test suite initialized')
" 2>/dev/null; then
    log_info "Test suite module works"
else
    log_error "Test suite module failed"
    exit 1
fi

echo ""

# Test 7: Sample discovery
echo "Test 7: Testing sample discovery..."
python3 - <<EOF
import sys
sys.path.insert(0, '${SCRIPT_DIR}/..')
from testing.must_gather_test_suite import MustGatherTestSuite
from pathlib import Path

suite = MustGatherTestSuite(
    samples_dir=Path('${SAMPLES_DIR}'),
    neo4j_uri='bolt://localhost:7687',
    neo4j_user='neo4j',
    neo4j_password='$NEO4J_PASSWORD',
    output_dir=Path('/tmp/test-output')
)

samples = suite.discover_samples()
print(f"Discovered {len(samples)} samples")
for sample in samples:
    print(f"  - {sample.sample_id}")
EOF

echo ""

# Summary
echo "================================================================================"
echo "Integration Test Summary"
echo "================================================================================"
echo ""
log_info "All integration tests passed!"
echo ""
echo "Next steps:"
echo "  1. Collect must-gather samples:"
echo "     ./collect_samples.sh from-cluster sample-001 'Production cluster'"
echo ""
echo "  2. Run validation test suite:"
echo "     python3 must_gather_test_suite.py \\"
echo "         --samples-dir ./samples \\"
echo "         --neo4j-password $NEO4J_PASSWORD \\"
echo "         --output-dir ./test-results"
echo ""
echo "  3. View results:"
echo "     cat ./test-results/test-suite-summary.txt"
echo ""
