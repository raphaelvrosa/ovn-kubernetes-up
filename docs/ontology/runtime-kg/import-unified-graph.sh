#!/bin/bash
# Unified Knowledge Graph Import Pipeline
# =========================================
# Imports both architectural (design-time) and runtime (cluster state) layers
# into Neo4j, creating a unified graph with bridge relationships.
#
# Usage:
#   ./import-unified-graph.sh --live
#   ./import-unified-graph.sh --must-gather /path/to/must-gather.local.*/
#
# Options:
#   --live                  Extract from live cluster (kubectl, ovn-nbctl, ovn-sbctl)
#   --must-gather PATH      Extract from must-gather directory
#   --skip-architectural    Skip architectural layer import (runtime only)
#   --skip-runtime          Skip runtime layer import (architectural only)
#   --skip-neo4j            Skip Neo4j import (extract RDF only)
#   --clear                 Clear existing data before import
#   --neo4j-uri URI         Neo4j URI (default: bolt://localhost:7687)
#   --neo4j-user USER       Neo4j username (default: neo4j)
#   --neo4j-password PASS   Neo4j password (default: ovnkubernetes)

set -e  # Exit on error

# Default values
MODE=""
MUST_GATHER_PATH=""
SKIP_ARCHITECTURAL=false
SKIP_RUNTIME=false
SKIP_NEO4J=false
CLEAR=false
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
            MUST_GATHER_PATH="$2"
            shift 2
            ;;
        --skip-architectural)
            SKIP_ARCHITECTURAL=true
            shift
            ;;
        --skip-runtime)
            SKIP_RUNTIME=true
            shift
            ;;
        --skip-neo4j)
            SKIP_NEO4J=true
            shift
            ;;
        --clear)
            CLEAR=true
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
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 --live | --must-gather PATH [options]"
            exit 1
            ;;
    esac
done

# Validate mode
if [ -z "$MODE" ]; then
    echo "Error: Must specify --live or --must-gather PATH"
    echo "Usage: $0 --live | --must-gather PATH [options]"
    exit 1
fi

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."  # Go to ontology root

echo "========================================================================"
echo "UNIFIED KNOWLEDGE GRAPH IMPORT PIPELINE"
echo "========================================================================"
echo "Mode: $MODE"
echo "Architectural layer: $([ "$SKIP_ARCHITECTURAL" = true ] && echo "SKIP" || echo "IMPORT")"
echo "Runtime layer: $([ "$SKIP_RUNTIME" = true ] && echo "SKIP" || echo "IMPORT")"
echo "Neo4j: $([ "$SKIP_NEO4J" = true ] && echo "SKIP" || echo "IMPORT")"
echo "Clear existing: $CLEAR"
echo "Neo4j URI: $NEO4J_URI"
echo "========================================================================"
echo ""

# Track timing
START_TIME=$(date +%s)

# =============================================================================
# Phase 1: Import Architectural Layer
# =============================================================================

if [ "$SKIP_ARCHITECTURAL" = false ]; then
    echo "┌────────────────────────────────────────────────────────────────────┐"
    echo "│ Phase 1: Importing Architectural Layer                            │"
    echo "└────────────────────────────────────────────────────────────────────┘"
    echo ""

    ARCH_START=$(date +%s)

    python3 runtime-kg/import_architectural_ontology.py \
        --ontology schema/merged/ovnk-merged.ttl \
        --neo4j-uri "$NEO4J_URI" \
        --neo4j-user "$NEO4J_USER" \
        --neo4j-password "$NEO4J_PASSWORD" \
        $([ "$CLEAR" = true ] && echo "--clear" || echo "")

    ARCH_END=$(date +%s)
    ARCH_TIME=$((ARCH_END - ARCH_START))

    echo ""
    echo "✓ Architectural layer imported in ${ARCH_TIME}s"
    echo ""
else
    echo "⊘ Skipping architectural layer import"
    echo ""
fi

# =============================================================================
# Phase 2: Import Runtime Layer
# =============================================================================

if [ "$SKIP_RUNTIME" = false ]; then
    echo "┌────────────────────────────────────────────────────────────────────┐"
    echo "│ Phase 2: Importing Runtime Layer                                  │"
    echo "└────────────────────────────────────────────────────────────────────┘"
    echo ""

    RUNTIME_START=$(date +%s)

    # Use existing import-must-gather.sh for runtime extraction
    if [ "$MODE" = "live" ]; then
        ./runtime-kg/import-must-gather.sh --live \
            --neo4j-uri "$NEO4J_URI" \
            --neo4j-user "$NEO4J_USER" \
            --neo4j-password "$NEO4J_PASSWORD" \
            $([ "$SKIP_NEO4J" = true ] && echo "--skip-neo4j" || echo "")
    else
        ./runtime-kg/import-must-gather.sh --must-gather "$MUST_GATHER_PATH" \
            --neo4j-uri "$NEO4J_URI" \
            --neo4j-user "$NEO4J_USER" \
            --neo4j-password "$NEO4J_PASSWORD" \
            $([ "$SKIP_NEO4J" = true ] && echo "--skip-neo4j" || echo "")
    fi

    RUNTIME_END=$(date +%s)
    RUNTIME_TIME=$((RUNTIME_END - RUNTIME_START))

    echo ""
    echo "✓ Runtime layer imported in ${RUNTIME_TIME}s"
    echo ""
else
    echo "⊘ Skipping runtime layer import"
    echo ""
fi

# =============================================================================
# Phase 3: Validate Unified Graph
# =============================================================================

if [ "$SKIP_NEO4J" = false ]; then
    echo "┌────────────────────────────────────────────────────────────────────┐"
    echo "│ Phase 3: Validating Unified Graph                                 │"
    echo "└────────────────────────────────────────────────────────────────────┘"
    echo ""

    # Query Neo4j to validate both layers
    python3 << EOF
import sys
sys.path.insert(0, 'runtime-kg')
from neo4j import GraphDatabase

driver = GraphDatabase.driver("$NEO4J_URI", auth=("$NEO4J_USER", "$NEO4J_PASSWORD"))

with driver.session() as session:
    # Count architectural entities
    result = session.run("MATCH (n:ArchitecturalEntity) RETURN labels(n)[0] as label, count(*) as count")
    print("Architectural Entities:")
    arch_total = 0
    for record in result:
        count = record['count']
        arch_total += count
        print(f"  {record['label']}: {count}")

    # Count runtime entities (nodes without ArchitecturalEntity label)
    result = session.run("""
        MATCH (n)
        WHERE NOT n:ArchitecturalEntity
        RETURN labels(n)[0] as label, count(*) as count
        ORDER BY count DESC
        LIMIT 10
    """)
    print("\nRuntime Entities (top 10):")
    runtime_total = 0
    for record in result:
        count = record['count']
        runtime_total += count
        print(f"  {record['label']}: {count}")

    # Count bridge relationships (arch nodes might not have ArchitecturalEntity label if from RDF)
    result = session.run("""
        MATCH (runtime)-[r:MANAGEDBY|GENERATEDBY|INSTANCEOF|IMPLEMENTSTRAFFICFLOW]->(arch)
        WHERE arch:ArchitecturalEntity OR arch:Controller OR arch:CRD
        RETURN type(r) as rel_type, count(*) as count
    """)
    print("\nBridge Relationships (Runtime → Architectural):")
    bridge_total = 0
    for record in result:
        count = record['count']
        bridge_total += count
        print(f"  {record['rel_type']}: {count}")

    print(f"\n{'='*70}")
    print(f"UNIFIED GRAPH SUMMARY")
    print(f"{'='*70}")
    print(f"Architectural entities: {arch_total}")
    print(f"Runtime entities: {runtime_total}")
    print(f"Bridge relationships: {bridge_total}")
    print(f"Total nodes: {arch_total + runtime_total}")
    print(f"{'='*70}")

driver.close()
EOF

    echo ""
fi

# =============================================================================
# Summary
# =============================================================================

END_TIME=$(date +%s)
TOTAL_TIME=$((END_TIME - START_TIME))

echo ""
echo "========================================================================"
echo "UNIFIED GRAPH IMPORT COMPLETE"
echo "========================================================================"
echo "Total time: ${TOTAL_TIME}s"
[ "$SKIP_ARCHITECTURAL" = false ] && echo "  Architectural: ${ARCH_TIME}s"
[ "$SKIP_RUNTIME" = false ] && echo "  Runtime: ${RUNTIME_TIME}s"
echo "========================================================================"
echo ""
echo "Next steps:"
echo "  1. Run unified queries: runtime-kg/validation-queries/unified/"
echo "  2. Query Neo4j Browser: http://localhost:7474"
echo "  3. Example query:"
echo "     MATCH (pod:Pod)-[:MANAGEDBY]->(controller:Controller)"
echo "     RETURN pod.name, controller.name LIMIT 5"
echo ""
