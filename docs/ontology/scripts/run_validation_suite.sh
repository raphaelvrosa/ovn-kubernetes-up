#!/bin/bash
# Runtime Knowledge Graph Validation Suite
# Extracts cluster state and validates against ontology

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ONTOLOGY_DIR="$(dirname "$SCRIPT_DIR")"
RUNTIME_KG_DIR="$ONTOLOGY_DIR/runtime-kg"
OUTPUT_DIR="${OUTPUT_DIR:-/tmp/ontology-validation}"

echo "================================================================================"
echo "Runtime Knowledge Graph Validation Suite"
echo "================================================================================"
echo ""

# Create output directory
mkdir -p "$OUTPUT_DIR"

# Step 1: Extract Kubernetes resources
echo "[1/6] Extracting Kubernetes resources..."
python3 "$RUNTIME_KG_DIR/extractors/extract_live_k8s.py" \
    --output "$OUTPUT_DIR/k8s-runtime.ttl"
echo ""

# Step 2: Extract OVN NBDB
echo "[2/6] Extracting OVN NBDB..."
python3 "$RUNTIME_KG_DIR/extractors/extract_live_nbdb.py" \
    --output "$OUTPUT_DIR/nbdb-runtime.ttl"
echo ""

# Step 3: Extract OVN SBDB
echo "[3/6] Extracting OVN SBDB..."
python3 "$RUNTIME_KG_DIR/extractors/extract_live_sbdb.py" \
    --output "$OUTPUT_DIR/sbdb-runtime.ttl"
echo ""

# Step 4: Link graphs
echo "[4/6] Linking runtime graphs..."
python3 "$RUNTIME_KG_DIR/link_runtime_graph.py" \
    --k8s "$OUTPUT_DIR/k8s-runtime.ttl" \
    --nbdb "$OUTPUT_DIR/nbdb-runtime.ttl" \
    --sbdb "$OUTPUT_DIR/sbdb-runtime.ttl" \
    --output "$OUTPUT_DIR/runtime-kg-linked.ttl"
echo ""

# Step 5: Validate constraints
echo "[5/6] Validating traffic flow constraints..."
python3 "$RUNTIME_KG_DIR/validate_traffic_flows.py" \
    --ontology "$ONTOLOGY_DIR/schema/merged/ovnk-merged.ttl"
echo ""

# Step 6: Summary
echo "[6/6] Validation Summary"
echo "================================================================================"
echo "  Extraction output: $OUTPUT_DIR"
echo "  K8s resources: $OUTPUT_DIR/k8s-runtime.ttl"
echo "  NBDB state: $OUTPUT_DIR/nbdb-runtime.ttl"
echo "  SBDB state: $OUTPUT_DIR/sbdb-runtime.ttl"
echo "  Linked graph: $OUTPUT_DIR/runtime-kg-linked.ttl"
echo "================================================================================"
echo ""
echo "✅ Validation suite complete"
