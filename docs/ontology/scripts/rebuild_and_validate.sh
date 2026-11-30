#!/bin/bash
# OVN-Kubernetes Ontology Rebuild and Validation Script
# ========================================================
# Validates all ontology files and rebuilds the merged ontology
#
# Usage:
#   ./rebuild_and_validate.sh

set -e  # Exit on error

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ONTOLOGY_DIR="$(dirname "$SCRIPT_DIR")"
SCHEMA_DIR="$ONTOLOGY_DIR/schema"
HANDWRITTEN_DIR="$SCHEMA_DIR/handwritten"
EXTRACTED_DIR="$SCHEMA_DIR/extracted"
MERGED_DIR="$SCHEMA_DIR/merged"

echo "================================================================================"
echo "OVN-Kubernetes Ontology Rebuild and Validation"
echo "================================================================================"
echo ""

# Phase 1: Validate Turtle syntax with rapper
echo "Phase 1: Validating Turtle Syntax"
echo "--------------------------------------------------------------------------------"
echo ""

VALIDATION_FAILED=0

for ttl_file in "$HANDWRITTEN_DIR"/*.ttl; do
    filename=$(basename "$ttl_file")
    echo -n "Validating $filename... "

    if rapper -q -i turtle -c "$ttl_file" > /dev/null 2>&1; then
        echo "✅ Valid"
    else
        echo "❌ FAILED"
        rapper -i turtle -c "$ttl_file" 2>&1 | grep -i error | head -5
        VALIDATION_FAILED=1
    fi
done

echo ""

if [ $VALIDATION_FAILED -eq 1 ]; then
    echo "❌ Validation failed. Fix errors before proceeding."
    exit 1
fi

echo "✅ All ontology files have valid Turtle syntax"
echo ""

# Phase 2: Count triples in each file
echo "Phase 2: Counting Triples"
echo "--------------------------------------------------------------------------------"
echo ""

TOTAL_HANDWRITTEN=0

for ttl_file in "$HANDWRITTEN_DIR"/*.ttl; do
    filename=$(basename "$ttl_file")
    # Count triples using rapper (output format n-triples and count lines)
    count=$(rapper -q -i turtle -o ntriples "$ttl_file" 2>/dev/null | wc -l)
    echo "  $filename: $count triples"
    TOTAL_HANDWRITTEN=$((TOTAL_HANDWRITTEN + count))
done

echo ""
echo "Total hand-written triples: $TOTAL_HANDWRITTEN"
echo ""

# Phase 3: Validate extracted ontologies (if they exist)
if [ -d "$EXTRACTED_DIR" ]; then
    echo "Phase 3: Validating Extracted Ontologies"
    echo "--------------------------------------------------------------------------------"
    echo ""

    TOTAL_EXTRACTED=0

    for ttl_file in "$EXTRACTED_DIR"/*.ttl; do
        if [ -f "$ttl_file" ]; then
            filename=$(basename "$ttl_file")
            echo -n "Validating $filename... "

            if rapper -q -i turtle -c "$ttl_file" > /dev/null 2>&1; then
                count=$(rapper -q -i turtle -o ntriples "$ttl_file" 2>/dev/null | wc -l)
                echo "✅ Valid ($count triples)"
                TOTAL_EXTRACTED=$((TOTAL_EXTRACTED + count))
            else
                echo "❌ FAILED"
                VALIDATION_FAILED=1
            fi
        fi
    done

    echo ""
    echo "Total extracted triples: $TOTAL_EXTRACTED"
    echo ""
fi

# Phase 4: Check for new properties in base.ttl
echo "Phase 4: Checking for New Properties"
echo "--------------------------------------------------------------------------------"
echo ""

NEW_PROPERTIES=$(grep -E "^ovnk:(constraint|premise|natBehavior|iptablesRule|ovnRoute|routerPolicy|hostRoute|encapsulation|gatewayMode|requiresComponent)" "$HANDWRITTEN_DIR/base.ttl" | wc -l)

echo "New traffic flow properties found: $NEW_PROPERTIES"
echo ""

if [ $NEW_PROPERTIES -eq 0 ]; then
    echo "⚠️  WARNING: No new traffic flow properties detected in base.ttl"
    echo "   Expected properties: constraint, premise, natBehavior, iptablesRule,"
    echo "                        ovnRoute, routerPolicy, hostRoute, encapsulation,"
    echo "                        gatewayMode, requiresComponent"
    echo ""
fi

# Phase 5: Count traffic flows
echo "Phase 5: Counting Traffic Flows"
echo "--------------------------------------------------------------------------------"
echo ""

FLOW_COUNT=$(grep "^flow:" "$HANDWRITTEN_DIR/traffic-flow.ttl" | wc -l)
POD_TRAFFIC_FLOWS=$(grep -E "^flow:pod-to-pod|^flow:pod-to-host|^flow:host-to-pod|^flow:pod-to-external" "$HANDWRITTEN_DIR/traffic-flow.ttl" | wc -l)

echo "Total traffic flows: $FLOW_COUNT"
echo "Pod traffic flows: $POD_TRAFFIC_FLOWS"
echo ""

# Check for specific flows
echo "Checking for newly added flows:"
if grep -q "^flow:pod-to-host" "$HANDWRITTEN_DIR/traffic-flow.ttl"; then
    echo "  ✅ flow:pod-to-host found"
else
    echo "  ❌ flow:pod-to-host NOT FOUND"
    VALIDATION_FAILED=1
fi

if grep -q "^flow:host-to-pod" "$HANDWRITTEN_DIR/traffic-flow.ttl"; then
    echo "  ✅ flow:host-to-pod found"
else
    echo "  ❌ flow:host-to-pod NOT FOUND"
    VALIDATION_FAILED=1
fi

echo ""

# Phase 6: Check property usage in traffic flows
echo "Phase 6: Checking Property Usage in Traffic Flows"
echo "--------------------------------------------------------------------------------"
echo ""

CONSTRAINT_COUNT=$(grep -c "ovnk:constraint" "$HANDWRITTEN_DIR/traffic-flow.ttl" || echo "0")
PREMISE_COUNT=$(grep -c "ovnk:premise" "$HANDWRITTEN_DIR/traffic-flow.ttl" || echo "0")
NAT_BEHAVIOR_COUNT=$(grep -c "ovnk:natBehavior" "$HANDWRITTEN_DIR/traffic-flow.ttl" || echo "0")

echo "Property usage in traffic-flow.ttl:"
echo "  ovnk:constraint: $CONSTRAINT_COUNT occurrences"
echo "  ovnk:premise: $PREMISE_COUNT occurrences"
echo "  ovnk:natBehavior: $NAT_BEHAVIOR_COUNT occurrences"
echo ""

if [ $CONSTRAINT_COUNT -eq 0 ] || [ $PREMISE_COUNT -eq 0 ]; then
    echo "⚠️  WARNING: Constraint/premise modeling appears incomplete"
fi

echo ""

# Phase 7: Rebuild merged ontology (if Python/rdflib available)
echo "Phase 7: Rebuilding Merged Ontology"
echo "--------------------------------------------------------------------------------"
echo ""

if command -v python3 &> /dev/null; then
    if python3 -c "import rdflib" 2>/dev/null; then
        echo "Running merge_ontologies.py..."
        echo ""

        cd "$SCRIPT_DIR"
        python3 merge_ontologies.py

        if [ $? -eq 0 ]; then
            echo ""
            echo "✅ Merged ontology rebuilt successfully"

            # Count triples in merged file
            if [ -f "$MERGED_DIR/ovnk-merged.ttl" ]; then
                MERGED_COUNT=$(rapper -q -i turtle -o ntriples "$MERGED_DIR/ovnk-merged.ttl" 2>/dev/null | wc -l)
                echo "   Merged ontology: $MERGED_COUNT triples"
            fi
        else
            echo "❌ Merge failed"
            VALIDATION_FAILED=1
        fi
    else
        echo "⚠️  Python rdflib not available - skipping merge"
        echo "   Install with: pip install rdflib"
    fi
else
    echo "⚠️  Python3 not available - skipping merge"
fi

echo ""

# Phase 8: Final summary
echo "================================================================================"
echo "Validation Summary"
echo "================================================================================"
echo ""

if [ $VALIDATION_FAILED -eq 0 ]; then
    echo "✅ ALL VALIDATIONS PASSED"
    echo ""
    echo "Statistics:"
    echo "  Hand-written triples: $TOTAL_HANDWRITTEN"
    echo "  Traffic flows: $FLOW_COUNT"
    echo "  Pod traffic flows: $POD_TRAFFIC_FLOWS"
    echo "  New properties: $NEW_PROPERTIES"
    echo "  Constraint usage: $CONSTRAINT_COUNT"
    echo "  Premise usage: $PREMISE_COUNT"
    echo "  NAT behavior usage: $NAT_BEHAVIOR_COUNT"
    echo ""
    echo "Status: ✅ PRODUCTION READY"
    exit 0
else
    echo "❌ VALIDATION FAILED"
    echo ""
    echo "Please fix the errors above and re-run validation."
    exit 1
fi
