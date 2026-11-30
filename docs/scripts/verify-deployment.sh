#!/bin/bash
#
# Deployment Verification Script
# Verifies that documentation has been successfully deployed to GitHub Pages
#
# Usage:
#   ./verify-deployment.sh [URL]
#
# Example:
#   ./verify-deployment.sh https://ovn-org.github.io/ovn-kubernetes/
#

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Configuration
SITE_URL="${1:-https://ovn-org.github.io/ovn-kubernetes/}"
TIMEOUT=10
FAILED_CHECKS=0
PASSED_CHECKS=0

# Test pages to verify
declare -a TEST_PAGES=(
    ""
    "architecture/"
    "controllers/"
    "traffic-flows/"
    "testing/"
    "api-reference/"
    "ontology/SPARQL_QUERY_GUIDE/"
    "controllers/cluster-manager/egressip-cluster/"
    "traffic-flows/pod-lifecycle/pod-creation/"
    "testing/unit/ginkgo-gomega/"
)

# Expected content on pages (page:expected_content)
declare -A EXPECTED_CONTENT=(
    [""]="OVN-Kubernetes"
    ["architecture/"]="Architecture"
    ["controllers/"]="Controllers"
    ["traffic-flows/"]="Traffic Flows"
    ["testing/"]="Testing"
    ["ontology/SPARQL_QUERY_GUIDE/"]="SPARQL"
)

echo "=========================================="
echo "Documentation Deployment Verification"
echo "=========================================="
echo "Site URL: $SITE_URL"
echo "Timeout: ${TIMEOUT}s"
echo "Date: $(date)"
echo ""

#
# Check 1: Site Accessibility
#
echo -n "✓ Checking site accessibility... "
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$SITE_URL")
if [ "$HTTP_CODE" -eq 200 ]; then
    echo -e "${GREEN}PASS${NC} (HTTP $HTTP_CODE)"
    ((PASSED_CHECKS++))
else
    echo -e "${RED}FAIL${NC} (HTTP $HTTP_CODE)"
    ((FAILED_CHECKS++))
fi

#
# Check 2: HTTPS Configuration
#
echo -n "✓ Checking HTTPS... "
if curl -s -I --max-time $TIMEOUT "$SITE_URL" | grep -q "HTTP/.*200"; then
    if [[ "$SITE_URL" == https://* ]]; then
        echo -e "${GREEN}PASS${NC}"
        ((PASSED_CHECKS++))
    else
        echo -e "${YELLOW}WARN${NC} (HTTP not HTTPS)"
        ((PASSED_CHECKS++))
    fi
else
    echo -e "${RED}FAIL${NC}"
    ((FAILED_CHECKS++))
fi

#
# Check 3: All Major Pages Accessible
#
echo ""
echo "Checking major pages..."
for page in "${TEST_PAGES[@]}"; do
    URL="${SITE_URL}${page}"
    echo -n "  - ${page:-index}... "

    HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$URL")

    if [ "$HTTP_CODE" -eq 200 ]; then
        echo -e "${GREEN}PASS${NC} (HTTP $HTTP_CODE)"
        ((PASSED_CHECKS++))
    else
        echo -e "${RED}FAIL${NC} (HTTP $HTTP_CODE)"
        ((FAILED_CHECKS++))
    fi
done

#
# Check 4: Content Verification
#
echo ""
echo "Verifying page content..."
for page in "${!EXPECTED_CONTENT[@]}"; do
    URL="${SITE_URL}${page}"
    EXPECTED="${EXPECTED_CONTENT[$page]}"
    echo -n "  - ${page:-index} contains '${EXPECTED}'... "

    CONTENT=$(curl -s --max-time $TIMEOUT "$URL")

    if echo "$CONTENT" | grep -q "$EXPECTED"; then
        echo -e "${GREEN}PASS${NC}"
        ((PASSED_CHECKS++))
    else
        echo -e "${RED}FAIL${NC}"
        ((FAILED_CHECKS++))
    fi
done

#
# Check 5: Search Functionality
#
echo ""
echo -n "✓ Checking search assets... "
SEARCH_JS=$(curl -s --max-time $TIMEOUT "$SITE_URL" | grep -o 'search.*\.js' | head -1)
if [ -n "$SEARCH_JS" ]; then
    echo -e "${GREEN}PASS${NC} (Found: $SEARCH_JS)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (Search JS not found)"
fi

#
# Check 6: Navigation Menu
#
echo -n "✓ Checking navigation menu... "
NAV_CONTENT=$(curl -s --max-time $TIMEOUT "$SITE_URL")
NAV_ITEMS=("Architecture" "Controllers" "Traffic Flows" "Testing" "API Reference" "Ontology")
NAV_FOUND=0

for item in "${NAV_ITEMS[@]}"; do
    if echo "$NAV_CONTENT" | grep -q "$item"; then
        ((NAV_FOUND++))
    fi
done

if [ $NAV_FOUND -ge 4 ]; then
    echo -e "${GREEN}PASS${NC} ($NAV_FOUND/6 nav items found)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (Only $NAV_FOUND/6 nav items found)"
    ((FAILED_CHECKS++))
fi

#
# Check 7: Mermaid Diagram Support
#
echo -n "✓ Checking Mermaid diagram support... "
if curl -s --max-time $TIMEOUT "${SITE_URL}controllers/" | grep -q "mermaid"; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (Mermaid not detected)"
fi

#
# Check 8: Meta Tags
#
echo -n "✓ Checking meta tags... "
META_CONTENT=$(curl -s --max-time $TIMEOUT "$SITE_URL")
META_COUNT=0

if echo "$META_CONTENT" | grep -q '<meta name="description"'; then
    ((META_COUNT++))
fi

if echo "$META_CONTENT" | grep -q '<meta property="og:'; then
    ((META_COUNT++))
fi

if [ $META_COUNT -ge 1 ]; then
    echo -e "${GREEN}PASS${NC} ($META_COUNT meta tags found)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (No meta tags found)"
fi

#
# Check 9: Favicon
#
echo -n "✓ Checking favicon... "
if curl -s --max-time $TIMEOUT "$SITE_URL" | grep -q "favicon\|ovn-inside-k8s"; then
    echo -e "${GREEN}PASS${NC}"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (Favicon not found)"
fi

#
# Check 10: Response Time
#
echo ""
echo -n "✓ Measuring response time... "
RESPONSE_TIME=$(curl -o /dev/null -s -w '%{time_total}' --max-time $TIMEOUT "$SITE_URL")
RESPONSE_MS=$(echo "$RESPONSE_TIME * 1000" | bc)

if (( $(echo "$RESPONSE_TIME < 3.0" | bc -l) )); then
    echo -e "${GREEN}PASS${NC} (${RESPONSE_MS}ms < 3000ms)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (${RESPONSE_MS}ms >= 3000ms)"
fi

#
# Check 11: Page Size
#
echo -n "✓ Checking page size... "
PAGE_SIZE=$(curl -s --max-time $TIMEOUT "$SITE_URL" | wc -c)
PAGE_SIZE_KB=$((PAGE_SIZE / 1024))

if [ $PAGE_SIZE_KB -gt 10 ] && [ $PAGE_SIZE_KB -lt 500 ]; then
    echo -e "${GREEN}PASS${NC} (${PAGE_SIZE_KB}KB)"
    ((PASSED_CHECKS++))
else
    echo -e "${YELLOW}WARN${NC} (${PAGE_SIZE_KB}KB - unusual size)"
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

if [ $FAILED_CHECKS -eq 0 ]; then
    echo -e "${GREEN}✓ All checks passed!${NC}"
    echo "Deployment verification successful."
    exit 0
elif [ $FAILED_CHECKS -le 2 ]; then
    echo -e "${YELLOW}⚠ Some checks failed but deployment appears mostly functional.${NC}"
    echo "Please review failed checks above."
    exit 0
else
    echo -e "${RED}✗ Multiple checks failed.${NC}"
    echo "Deployment may have issues. Please investigate."
    exit 1
fi
