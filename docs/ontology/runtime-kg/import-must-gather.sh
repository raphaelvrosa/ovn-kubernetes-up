#!/bin/bash
#
# Unified Must-Gather Knowledge Graph Importer
# ==============================================
# Imports OVN-Kubernetes must-gather data into Neo4j knowledge graph
#
# Usage:
#   ./import-must-gather.sh [--live | --must-gather <directory>]
#
# Options:
#   --live                Import from live cluster (default)
#   --must-gather <dir>   Import from must-gather directory (NOT IMPLEMENTED YET)
#   --skip-neo4j          Skip Neo4j import (generate RDF only)
#   --neo4j-uri <uri>     Neo4j connection URI (default: bolt://localhost:7687)
#   --neo4j-user <user>   Neo4j username (default: neo4j)
#   --neo4j-password <pw> Neo4j password (default: ovnkubernetes)
#

set -e  # Exit on error

# Default values
MODE="live"
MUST_GATHER_DIR=""
SKIP_NEO4J=false
NEO4J_URI="bolt://localhost:7687"
NEO4J_USER="neo4j"
NEO4J_PASSWORD="ovnkubernetes"

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --live)
            MODE="live"
            shift
            ;;
        --must-gather)
            MODE="must-gather"
            MUST_GATHER_DIR="$2"
            shift 2
            ;;
        --skip-neo4j)
            SKIP_NEO4J=true
            shift
            ;;
        --neo4j-uri)
            NEO4J_URI="$2"
            shift 2
            ;;
        --neo4j-user)
            NEO4J_USER="$2"
            shift 2
            ;;
        --neo4j-password)
            NEO4J_PASSWORD="$2"
            shift 2
            ;;
        --help|-h)
            grep "^#" "$0" | grep -v "^#!/" | sed 's/^# \?//'
            exit 0
            ;;
        *)
            echo "Error: Unknown option $1"
            echo "Use --help for usage information"
            exit 1
            ;;
    esac
done

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXTRACTORS_DIR="$SCRIPT_DIR/extractors"
NEO4J_DIR="$SCRIPT_DIR/neo4j"

# Output files
K8S_RDF="$SCRIPT_DIR/runtime-kg-k8s.ttl"
NBDB_RDF="$SCRIPT_DIR/runtime-kg-nbdb.ttl"
SBDB_RDF="$SCRIPT_DIR/runtime-kg-sbdb.ttl"
LINKED_RDF="$SCRIPT_DIR/runtime-kg-linked.ttl"

echo "============================================================"
echo "OVN-Kubernetes Knowledge Graph Import"
echo "============================================================"
echo "Mode: $MODE"
echo "Neo4j URI: $NEO4J_URI"
echo "Skip Neo4j: $SKIP_NEO4J"
echo "============================================================"
echo ""

# Validate must-gather directory if in must-gather mode
if [[ "$MODE" == "must-gather" ]]; then
    if [[ -z "$MUST_GATHER_DIR" ]]; then
        echo "Error: --must-gather requires a directory argument"
        exit 1
    fi

    if [[ ! -d "$MUST_GATHER_DIR" ]]; then
        echo "Error: Must-gather directory not found: $MUST_GATHER_DIR"
        exit 1
    fi

    echo "⚠️  Must-gather mode NOT YET IMPLEMENTED"
    echo "Currently only --live mode is supported"
    echo ""
    echo "To use --live mode, ensure:"
    echo "  1. kubectl is configured with cluster access"
    echo "  2. OVN-Kubernetes is deployed in ovn-kubernetes namespace"
    echo "  3. Neo4j is running at $NEO4J_URI"
    echo ""
    exit 1
fi

# Step 1: Extract Kubernetes resources
echo "Step 1/5: Extracting Kubernetes resources..."
echo "------------------------------------------------------------"
python3 "$EXTRACTORS_DIR/extract_live_k8s.py" \
    --output "$K8S_RDF"

if [[ $? -ne 0 ]]; then
    echo "❌ Failed to extract K8s resources"
    exit 1
fi
echo "✅ K8s extraction complete"
echo ""

# Step 2: Extract OVN NBDB
echo "Step 2/5: Extracting OVN Northbound Database..."
echo "------------------------------------------------------------"
python3 "$EXTRACTORS_DIR/extract_live_nbdb_ic_v3.py" \
    --output "$NBDB_RDF"

if [[ $? -ne 0 ]]; then
    echo "❌ Failed to extract NBDB"
    exit 1
fi
echo "✅ NBDB extraction complete"
echo ""

# Step 3: Extract OVN SBDB
echo "Step 3/5: Extracting OVN Southbound Database..."
echo "------------------------------------------------------------"
python3 "$EXTRACTORS_DIR/extract_live_sbdb_ic_v2.py" \
    --output "$SBDB_RDF"

if [[ $? -ne 0 ]]; then
    echo "❌ Failed to extract SBDB"
    exit 1
fi
echo "✅ SBDB extraction complete"
echo ""

# Step 4: Link graphs
echo "Step 4/5: Linking runtime knowledge graph..."
echo "------------------------------------------------------------"
python3 "$SCRIPT_DIR/link_runtime_graph.py" \
    --k8s "$K8S_RDF" \
    --nbdb "$NBDB_RDF" \
    --sbdb "$SBDB_RDF" \
    --output "$LINKED_RDF"

if [[ $? -ne 0 ]]; then
    echo "❌ Failed to link graphs"
    exit 1
fi
echo "✅ Graph linking complete"
echo ""

# Step 5: Import to Neo4j
if [[ "$SKIP_NEO4J" == "false" ]]; then
    echo "Step 5/5: Importing to Neo4j..."
    echo "------------------------------------------------------------"
    python3 "$NEO4J_DIR/import_deduplicated.py" \
        --rdf "$LINKED_RDF" \
        --uri "$NEO4J_URI" \
        --user "$NEO4J_USER" \
        --password "$NEO4J_PASSWORD" \
        --clear

    if [[ $? -ne 0 ]]; then
        echo "❌ Failed to import to Neo4j"
        exit 1
    fi
    echo "✅ Neo4j import complete"
else
    echo "Step 5/5: Skipping Neo4j import (--skip-neo4j specified)"
fi

echo ""
echo "============================================================"
echo "✅ Knowledge Graph Import Complete"
echo "============================================================"
echo ""
echo "Generated files:"
echo "  - K8s resources:    $K8S_RDF"
echo "  - NBDB resources:   $NBDB_RDF"
echo "  - SBDB resources:   $SBDB_RDF"
echo "  - Linked graph:     $LINKED_RDF"
echo ""

if [[ "$SKIP_NEO4J" == "false" ]]; then
    echo "Neo4j database:"
    echo "  - URI: $NEO4J_URI"
    echo "  - Status: Ready for queries"
    echo ""
    echo "Try querying with:"
    echo "  cypher-shell -u $NEO4J_USER -p $NEO4J_PASSWORD"
    echo ""
    echo "Example query:"
    echo "  MATCH (pod:Pod)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)"
    echo "  RETURN pod.name, lsp.name LIMIT 5"
fi

echo ""
echo "See PROPOSAL_IMPLEMENTATION_AUDIT.md for validation queries"
echo "============================================================"
