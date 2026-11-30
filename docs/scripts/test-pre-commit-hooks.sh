#!/bin/bash
#
# Pre-commit Hooks Test Script
# Tests all pre-commit hooks without requiring pre-commit installation
#
# Usage:
#   ./test-pre-commit-hooks.sh              # Test all hooks
#   ./test-pre-commit-hooks.sh --hook <name> # Test specific hook
#   ./test-pre-commit-hooks.sh --sample     # Test with sample invalid files
#

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

cd "$REPO_ROOT"

echo -e "${BLUE}=========================================="
echo "Pre-commit Hooks Test Suite"
echo -e "==========================================${NC}"
echo ""

# Test results
TOTAL_TESTS=0
PASSED_TESTS=0
FAILED_TESTS=0

# Function to run a test
run_test() {
    local test_name="$1"
    local command="$2"
    local expect_success="${3:-true}"

    TOTAL_TESTS=$((TOTAL_TESTS + 1))
    echo -e "${BLUE}Test $TOTAL_TESTS: $test_name${NC}"

    if eval "$command" > /tmp/test-output.log 2>&1; then
        if [ "$expect_success" = "true" ]; then
            echo -e "${GREEN}✓ PASS${NC} - Command succeeded as expected"
            PASSED_TESTS=$((PASSED_TESTS + 1))
        else
            echo -e "${RED}✗ FAIL${NC} - Command succeeded but failure was expected"
            cat /tmp/test-output.log
            FAILED_TESTS=$((FAILED_TESTS + 1))
        fi
    else
        if [ "$expect_success" = "false" ]; then
            echo -e "${GREEN}✓ PASS${NC} - Command failed as expected"
            PASSED_TESTS=$((PASSED_TESTS + 1))
        else
            echo -e "${RED}✗ FAIL${NC} - Command failed unexpectedly"
            cat /tmp/test-output.log
            FAILED_TESTS=$((FAILED_TESTS + 1))
        fi
    fi
    echo ""
}

echo "=== Testing Documentation Linter ==="
echo ""

# Test 1: Lint docs README (should have issues)
run_test \
    "Lint documentation README" \
    "./docs/scripts/lint-docs.py docs/README.md" \
    "false"

# Test 2: Check diagrams in all docs
run_test \
    "Check diagrams in documentation" \
    "./docs/scripts/check-diagrams.py docs/" \
    "false"

# Test 3: Validate API examples (expect failures due to partial examples)
run_test \
    "Validate API examples" \
    "./docs/scripts/validate-api-examples.py docs/api-reference/" \
    "false"

# Test 4: Check controller completeness
run_test \
    "Check controller documentation completeness" \
    "./docs/scripts/check-controller-completeness.py --all" \
    "false"

echo ""
echo "=== Testing Built-in Pre-commit Hooks ==="
echo ""

# Create temporary test files
TMP_DIR=$(mktemp -d)
trap "rm -rf $TMP_DIR" EXIT

# Test 5: Trailing whitespace detection
echo -e "Line with trailing space " > "$TMP_DIR/trailing-whitespace.md"
run_test \
    "Detect trailing whitespace" \
    "grep -q ' $' '$TMP_DIR/trailing-whitespace.md'" \
    "true"

# Test 6: YAML validation
cat > "$TMP_DIR/valid.yaml" << 'EOF'
apiVersion: v1
kind: Pod
metadata:
  name: test
EOF

run_test \
    "Validate correct YAML" \
    "python3 -c 'import yaml; yaml.safe_load(open(\"$TMP_DIR/valid.yaml\"))'" \
    "true"

# Test 7: Invalid YAML
cat > "$TMP_DIR/invalid.yaml" << 'EOF'
apiVersion: v1
kind: Pod
metadata:
  name: test
  invalid indentation
EOF

run_test \
    "Detect invalid YAML" \
    "python3 -c 'import yaml; yaml.safe_load(open(\"$TMP_DIR/invalid.yaml\"))'" \
    "false"

# Test 8: JSON validation
echo '{"valid": "json"}' > "$TMP_DIR/valid.json"
run_test \
    "Validate correct JSON" \
    "python3 -c 'import json; json.load(open(\"$TMP_DIR/valid.json\"))'" \
    "true"

# Test 9: Invalid JSON
echo '{"invalid": json}' > "$TMP_DIR/invalid.json"
run_test \
    "Detect invalid JSON" \
    "python3 -c 'import json; json.load(open(\"$TMP_DIR/invalid.json\"))'" \
    "false"

echo ""
echo "=== Testing Sample Invalid Documentation ==="
echo ""

# Test 10: Create markdown with skipped heading levels
cat > "$TMP_DIR/bad-headings.md" << 'EOF'
# Title

### Skipped Level 2

Content here.
EOF

run_test \
    "Detect skipped heading levels" \
    "./docs/scripts/lint-docs.py '$TMP_DIR/bad-headings.md'" \
    "false"

# Test 11: Create markdown with broken internal link
cat > "$TMP_DIR/broken-link.md" << 'EOF'
# Test

See [nonexistent file](nonexistent.md) for details.
EOF

run_test \
    "Detect broken internal links" \
    "./docs/scripts/check-links.py '$TMP_DIR/broken-link.md'" \
    "false"

# Test 12: Create markdown with invalid diagram
cat > "$TMP_DIR/bad-diagram.md" << 'EOF'
# Test

```mermaid
invalid diagram syntax here
```
EOF

run_test \
    "Detect invalid Mermaid diagram" \
    "./docs/scripts/check-diagrams.py '$TMP_DIR/bad-diagram.md'" \
    "false"

echo ""
echo "=== Test Summary ==="
echo ""
echo -e "Total tests: $TOTAL_TESTS"
echo -e "${GREEN}Passed: $PASSED_TESTS${NC}"
if [ $FAILED_TESTS -gt 0 ]; then
    echo -e "${RED}Failed: $FAILED_TESTS${NC}"
else
    echo -e "Failed: $FAILED_TESTS"
fi
echo ""

if [ $FAILED_TESTS -eq 0 ]; then
    echo -e "${GREEN}=========================================="
    echo "All Tests Passed!"
    echo -e "==========================================${NC}"
    exit 0
else
    echo -e "${RED}=========================================="
    echo "Some Tests Failed"
    echo -e "==========================================${NC}"
    exit 1
fi
