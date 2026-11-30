#!/bin/bash
#
# Build Artifact Verification Script
# Verifies that the documentation build artifact is complete and correct
#
# Usage:
#   ./verify-build-artifact.sh [path/to/site]
#
# Example:
#   ./verify-build-artifact.sh site
#   ./verify-build-artifact.sh /tmp/docs-preview
#

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Configuration
SITE_DIR="${1:-site}"
FAILED_CHECKS=0
PASSED_CHECKS=0

echo "=========================================="
echo "Build Artifact Verification"
echo "=========================================="
echo "Site directory: $SITE_DIR"
echo "Date: $(date)"
echo ""

#
# Check 1: Site Directory Exists
#
echo -n "✓ Checking site directory exists... "
if [ -d "$SITE_DIR" ]; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${RED}FAIL${NC} (Directory not found)"
    ((FAILED_CHECKS++))
    echo "Exiting - site directory does not exist"
    exit 1
fi

#
# Check 2: Index File Exists
#
echo -n "✓ Checking index.html exists... "
if [ -f "$SITE_DIR/index.html" ]; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${RED}FAIL${NC}"
    ((FAILED_CHECKS++))
fi

#
# Check 3: Page Count
#
echo -n "✓ Counting HTML pages... "
PAGE_COUNT=$(find "$SITE_DIR" -name "*.html" | wc -l)
if [ $PAGE_COUNT -ge 150 ]; then
    echo -e "${GREEN}PASS${NC} ($PAGE_COUNT pages >= 150)"
    ((PASSED_CHECKS++))
elif [ $PAGE_COUNT -ge 100 ]; then
    echo -e "${YELLOW}WARN${NC} ($PAGE_COUNT pages < 150 expected)"
    ((PASSED_CHECKS++))
else
    echo -e "${RED}FAIL${NC} ($PAGE_COUNT pages < 100)"
    ((FAILED_CHECKS++))
fi

#
# Check 4: Major Sections Exist
#
echo ""
echo "Checking major sections..."
declare -a REQUIRED_SECTIONS=(
    "architecture"
    "controllers"
    "traffic-flows"
    "testing"
    "api-reference"
    "ontology"
)

for section in "${REQUIRED_SECTIONS[@]}"; do
    echo -n "  - ${section}/... "
    if [ -d "$SITE_DIR/$section" ]; then
        echo -e "${GREEN}PASS${NC}"
        ((PASSED_CHECKS++))
    else
        echo -e "${RED}FAIL${NC}"
        ((FAILED_CHECKS++))
    fi
done

#
# Check 5: Key Pages Exist
#
echo ""
echo "Checking key pages..."
declare -a KEY_PAGES=(
    "controllers/index.html"
    "traffic-flows/index.html"
    "testing/index.html"
    "ontology/SPARQL_QUERY_GUIDE/index.html"
    "api-reference/introduction/index.html"
)

for page in "${KEY_PAGES[@]}"; do
    echo -n "  - ${page}... "
    if [ -f "$SITE_DIR/$page" ]; then
        echo -e "${GREEN}PASS${NC}"
        ((PASSED_CHECKS++))
    else
        echo -e "${RED}FAIL${NC}"
        ((FAILED_CHECKS++))
    fi
done

#
# Check 6: Assets Directory
#
echo ""
echo -n "✓ Checking assets directory... "
ASSET_DIRS=$(find "$SITE_DIR" -type d -name "assets" -o -name "stylesheets" -o -name "javascripts" | wc -l)
if [ $ASSET_DIRS -ge 1 ]; then
    echo -e "${GREEN}PASS${NC} ($ASSET_DIRS asset directories found)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (No asset directories found)"
fi

#
# Check 7: Search Index
#
echo -n "✓ Checking search index... "
SEARCH_INDEX=$(find "$SITE_DIR" -name "search_index.json" -o -name "search*.json" | head -1)
if [ -n "$SEARCH_INDEX" ] && [ -f "$SEARCH_INDEX" ]; then
    SEARCH_SIZE=$(stat -f%z "$SEARCH_INDEX" 2>/dev/null || stat -c%s "$SEARCH_INDEX" 2>/dev/null)
    if [ $SEARCH_SIZE -gt 1000 ]; then
        echo -e "${GREEN}PASS${NC} ($(basename $SEARCH_INDEX), $SEARCH_SIZE bytes)"
        ((PASSED_CHECKS++))
    else
        echo -e "${YELLOW}WARN${NC} (Search index too small: $SEARCH_SIZE bytes)"
    fi
else
    echo -e "${YELLOW}WARN${NC} (Search index not found)"
fi

#
# Check 8: Image Files
#
echo -n "✓ Checking images... "
IMAGE_COUNT=$(find "$SITE_DIR" -type f \( -name "*.png" -o -name "*.jpg" -o -name "*.svg" \) | wc -l)
if [ $IMAGE_COUNT -gt 0 ]; then
    echo -e "${GREEN}PASS${NC} ($IMAGE_COUNT images found)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (No images found)"
fi

#
# Check 9: CSS Files
#
echo -n "✓ Checking CSS files... "
CSS_COUNT=$(find "$SITE_DIR" -name "*.css" | wc -l)
if [ $CSS_COUNT -gt 0 ]; then
    echo -e "${GREEN}PASS${NC} ($CSS_COUNT CSS files)"
    ((PASSED_CHECKS++))
else
    echo -e "${RED}FAIL${NC} (No CSS files found)"
    ((FAILED_CHECKS++))
fi

#
# Check 10: JavaScript Files
#
echo -n "✓ Checking JavaScript files... "
JS_COUNT=$(find "$SITE_DIR" -name "*.js" | wc -l)
if [ $JS_COUNT -gt 0 ]; then
    echo -e "${GREEN}PASS${NC} ($JS_COUNT JS files)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (No JS files found)"
fi

#
# Check 11: Mermaid References
#
echo -n "✓ Checking Mermaid diagram support... "
MERMAID_COUNT=$(grep -r "mermaid" "$SITE_DIR"/*.html 2>/dev/null | wc -l)
if [ $MERMAID_COUNT -gt 0 ]; then
    echo -e "${GREEN}PASS${NC} ($MERMAID_COUNT mermaid references)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (No mermaid references found)"
fi

#
# Check 12: Sitemap
#
echo -n "✓ Checking sitemap... "
if [ -f "$SITE_DIR/sitemap.xml" ] || [ -f "$SITE_DIR/sitemap.xml.gz" ]; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (Sitemap not found - optional)"
fi

#
# Check 13: 404 Page
#
echo -n "✓ Checking 404 page... "
if [ -f "$SITE_DIR/404.html" ]; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (404 page not found - optional)"
fi

#
# Check 14: Build Size
#
echo ""
echo -n "✓ Calculating build size... "
if command -v du &> /dev/null; then
    BUILD_SIZE=$(du -sh "$SITE_DIR" 2>/dev/null | cut -f1)
    echo -e "${GREEN}PASS${NC} (${BUILD_SIZE})"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (Cannot calculate size)"
fi

#
# Check 15: File Permissions
#
echo -n "✓ Checking file permissions... "
UNREADABLE=$(find "$SITE_DIR" -type f ! -perm -444 2>/dev/null | wc -l)
if [ $UNREADABLE -eq 0 ]; then
    echo -e "${GREEN}PASS${NC} (All files readable)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} ($UNREADABLE files not world-readable)"
fi

#
# Check 16: Content Validation (Sample)
#
echo ""
echo "Validating content (sample pages)..."

# Check index.html has expected content
echo -n "  - index.html contains 'OVN-Kubernetes'... "
if grep -q "OVN-Kubernetes" "$SITE_DIR/index.html" 2>/dev/null; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${RED}FAIL${NC}"
    ((FAILED_CHECKS++))
fi

# Check controllers page
if [ -f "$SITE_DIR/controllers/index.html" ]; then
    echo -n "  - controllers/index.html contains 'Controller'... "
    if grep -q "Controller" "$SITE_DIR/controllers/index.html"; then
        echo -e "${GREEN}PASS${NC}"
        ((PASSED_CHECKS++))
    else
        echo -e "${RED}FAIL${NC}"
        ((FAILED_CHECKS++))
    fi
fi

# Check SPARQL guide
if [ -f "$SITE_DIR/ontology/SPARQL_QUERY_GUIDE/index.html" ]; then
    echo -n "  - ontology/SPARQL_QUERY_GUIDE/index.html contains 'SPARQL'... "
    if grep -q "SPARQL" "$SITE_DIR/ontology/SPARQL_QUERY_GUIDE/index.html"; then
        echo -e "${GREEN}PASS${NC}"
        ((PASSED_CHECKS++))
    else
        echo -e "${RED}FAIL${NC}"
        ((FAILED_CHECKS++))
    fi
fi

#
# Summary
#
echo ""
echo "=========================================="
echo "Verification Summary"
echo "=========================================="
echo -e "Passed: ${GREEN}${PASSED_CHECKS}${NC}"
echo -e "Failed: ${RED}${FAILED_CHECKS}${NC}"
TOTAL_CHECKS=$((PASSED_CHECKS + FAILED_CHECKS))
if [ $TOTAL_CHECKS -gt 0 ]; then
    SUCCESS_RATE=$((PASSED_CHECKS * 100 / TOTAL_CHECKS))
    echo "Success Rate: ${SUCCESS_RATE}%"
fi
echo ""
echo "Build artifact statistics:"
echo "  - HTML pages: $PAGE_COUNT"
echo "  - Images: $IMAGE_COUNT"
echo "  - CSS files: $CSS_COUNT"
echo "  - JS files: $JS_COUNT"
echo "  - Total size: ${BUILD_SIZE:-unknown}"
echo ""

if [ $FAILED_CHECKS -eq 0 ]; then
    echo -e "${GREEN}✓ All checks passed!${NC}"
    echo "Build artifact is complete and correct."
    exit 0
elif [ $FAILED_CHECKS -le 2 ]; then
    echo -e "${YELLOW}⚠ Some checks failed but build appears mostly complete.${NC}"
    echo "Please review failed checks above."
    exit 0
else
    echo -e "${RED}✗ Multiple checks failed.${NC}"
    echo "Build artifact may be incomplete or corrupted."
    exit 1
fi
