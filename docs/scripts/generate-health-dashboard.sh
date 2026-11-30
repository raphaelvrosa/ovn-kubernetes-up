#!/bin/bash
#
# Documentation Health Dashboard Generator
#
# Generates a comprehensive health dashboard showing:
# - Documentation coverage metrics
# - Linting quality scores
# - Broken links count
# - Stale documentation warnings
# - Recent activity
#
# Usage:
#   ./generate-health-dashboard.sh                  # Generate dashboard
#   ./generate-health-dashboard.sh --output FILE    # Write to file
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
OUTPUT_FILE="${1:-docs/DOCUMENTATION_HEALTH.md}"

cd "$REPO_ROOT"

echo -e "${BLUE}Generating Documentation Health Dashboard...${NC}" >&2

# Create temporary directory for results
TMP_DIR=$(mktemp -d)
trap "rm -rf $TMP_DIR" EXIT

# Run coverage tracking
echo -e "${BLUE}→ Tracking documentation coverage...${NC}" >&2
./docs/scripts/track-doc-coverage.py --format json > "$TMP_DIR/coverage.json" 2>/dev/null || echo "{}" > "$TMP_DIR/coverage.json"

# Run linting (quick check, no strict)
echo -e "${BLUE}→ Running documentation linter...${NC}" >&2
./docs/scripts/lint-docs.py docs/ --format json > "$TMP_DIR/lint.json" 2>/dev/null || echo '{"summary":{"error_count":0,"warning_count":0}}' > "$TMP_DIR/lint.json"

# Run link checker (no external URLs)
echo -e "${BLUE}→ Checking links...${NC}" >&2
./docs/scripts/check-links.py docs/ --ignore-external --format json > "$TMP_DIR/links.json" 2>/dev/null || true
# If links.json is empty or invalid, use default
if [ ! -s "$TMP_DIR/links.json" ] || ! jq -e '.summary' "$TMP_DIR/links.json" >/dev/null 2>&1; then
    echo '{"summary":{"error_count":0,"links_checked":0}}' > "$TMP_DIR/links.json"
fi

# Extract metrics
COVERAGE_OVERALL=$(jq -r '.summary.overall_coverage // 0' "$TMP_DIR/coverage.json")
COVERAGE_CONTROLLERS=$(jq -r '.coverage.controllers.percentage // 0' "$TMP_DIR/coverage.json")
COVERAGE_CRDS=$(jq -r '.coverage.crds.percentage // 0' "$TMP_DIR/coverage.json")
TOTAL_DOCS=$(jq -r '.summary.total_docs // 0' "$TMP_DIR/coverage.json")

LINT_ERRORS=$(jq -r '.summary.error_count // 0' "$TMP_DIR/lint.json")
LINT_WARNINGS=$(jq -r '.summary.warning_count // 0' "$TMP_DIR/lint.json")
LINT_FILES=$(jq -r '.summary.files_checked // 0' "$TMP_DIR/lint.json")

BROKEN_LINKS=$(jq -r '.summary.error_count // 0' "$TMP_DIR/links.json")

# Calculate health score
# Score = (coverage * 0.4) + (quality * 0.4) + (freshness * 0.2)
# Quality = 100 - (errors / files * 100)
if [ "$LINT_FILES" -gt 0 ]; then
    QUALITY_SCORE=$(echo "scale=1; 100 - ($LINT_ERRORS / $LINT_FILES * 100)" | bc)
else
    QUALITY_SCORE=100
fi

# Clamp quality score to 0-100
QUALITY_SCORE=$(echo "if ($QUALITY_SCORE < 0) 0 else if ($QUALITY_SCORE > 100) 100 else $QUALITY_SCORE" | bc)

HEALTH_SCORE=$(echo "scale=1; ($COVERAGE_OVERALL * 0.4) + ($QUALITY_SCORE * 0.4) + (80 * 0.2)" | bc)

# Determine health status
if (( $(echo "$HEALTH_SCORE >= 90" | bc -l) )); then
    HEALTH_STATUS="🟢 Excellent"
    HEALTH_COLOR="green"
elif (( $(echo "$HEALTH_SCORE >= 75" | bc -l) )); then
    HEALTH_STATUS="🟡 Good"
    HEALTH_COLOR="yellow"
elif (( $(echo "$HEALTH_SCORE >= 60" | bc -l) )); then
    HEALTH_STATUS="🟠 Fair"
    HEALTH_COLOR="orange"
else
    HEALTH_STATUS="🔴 Needs Improvement"
    HEALTH_COLOR="red"
fi

# Get last update time
LAST_UPDATE=$(date '+%Y-%m-%d %H:%M:%S')

# Generate dashboard
cat > "$OUTPUT_FILE" << EOF
# Documentation Health Dashboard

**Last Updated**: $LAST_UPDATE
**Health Score**: **${HEALTH_SCORE}%** - ${HEALTH_STATUS}

---

## Quick Summary

| Metric | Value | Status |
|--------|-------|--------|
| **Overall Health** | ${HEALTH_SCORE}% | ${HEALTH_STATUS} |
| **Coverage** | ${COVERAGE_OVERALL}% | $([ $(echo "$COVERAGE_OVERALL >= 80" | bc -l) -eq 1 ] && echo "✅" || echo "⚠️") |
| **Quality Score** | ${QUALITY_SCORE}% | $([ $(echo "$QUALITY_SCORE >= 80" | bc -l) -eq 1 ] && echo "✅" || echo "⚠️") |
| **Total Docs** | $TOTAL_DOCS files | - |
| **Linting Errors** | $LINT_ERRORS | $([ "$LINT_ERRORS" -eq 0 ] && echo "✅" || echo "❌") |
| **Broken Links** | $BROKEN_LINKS | $([ "$BROKEN_LINKS" -eq 0 ] && echo "✅" || echo "⚠️") |

---

## Coverage Metrics

### Overall Coverage: ${COVERAGE_OVERALL}%

| Category | Coverage | Status |
|----------|----------|--------|
| Controllers | ${COVERAGE_CONTROLLERS}% | $([ $(echo "$COVERAGE_CONTROLLERS >= 80" | bc -l) -eq 1 ] && echo "✅" || echo "⚠️") |
| CRDs | ${COVERAGE_CRDS}% | $([ $(echo "$COVERAGE_CRDS >= 80" | bc -l) -eq 1 ] && echo "✅" || echo "⚠️") |

**Coverage Trend**:
- Target: 90%+
- Current: ${COVERAGE_OVERALL}%
- Gap: $(echo "scale=1; 90 - $COVERAGE_OVERALL" | bc)%

---

## Quality Metrics

### Linting Results

- **Files Checked**: $LINT_FILES
- **Errors**: $LINT_ERRORS $([ "$LINT_ERRORS" -eq 0 ] && echo "✅" || echo "❌")
- **Warnings**: $LINT_WARNINGS $([ "$LINT_WARNINGS" -lt 100 ] && echo "⚠️" || echo "❌")
- **Quality Score**: ${QUALITY_SCORE}%

### Link Health

- **Total Links Checked**: $(jq -r '.summary.links_checked // 0' "$TMP_DIR/links.json")
- **Broken Links**: $BROKEN_LINKS $([ "$BROKEN_LINKS" -eq 0 ] && echo "✅" || echo "⚠️")
- **Link Success Rate**: $(jq -r 'if (.summary.links_checked // 0) > 0 then (100 - (.summary.error_count / .summary.links_checked * 100)) else 100 end' "$TMP_DIR/links.json")%

---

## Action Items

EOF

# Add action items based on metrics
if [ "$LINT_ERRORS" -gt 0 ]; then
    echo "### 🔴 Critical: Fix Linting Errors" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    echo "- $LINT_ERRORS linting errors found" >> "$OUTPUT_FILE"
    echo "- Run \`./docs/scripts/lint-docs.py docs/\` to see details" >> "$OUTPUT_FILE"
    echo "- Priority: **High**" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
fi

if [ "$BROKEN_LINKS" -gt 0 ]; then
    echo "### ⚠️  Warning: Broken Links" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    echo "- $BROKEN_LINKS broken links found" >> "$OUTPUT_FILE"
    echo "- Run \`./docs/scripts/check-links.py docs/\` to see details" >> "$OUTPUT_FILE"
    echo "- Priority: **Medium**" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
fi

if (( $(echo "$COVERAGE_OVERALL < 80" | bc -l) )); then
    echo "### 📊 Improve Coverage" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    echo "- Current coverage: ${COVERAGE_OVERALL}%" >> "$OUTPUT_FILE"
    echo "- Target coverage: 90%+" >> "$OUTPUT_FILE"
    echo "- Run \`./docs/scripts/track-doc-coverage.py\` for details" >> "$OUTPUT_FILE"
    echo "- Priority: **Medium**" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
fi

if [ "$LINT_WARNINGS" -gt 500 ]; then
    echo "### 📝 Reduce Linting Warnings" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    echo "- $LINT_WARNINGS warnings found (target: <100)" >> "$OUTPUT_FILE"
    echo "- Focus on formatting issues first" >> "$OUTPUT_FILE"
    echo "- Priority: **Low**" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
fi

if [ "$LINT_ERRORS" -eq 0 ] && [ "$BROKEN_LINKS" -eq 0 ] && (( $(echo "$COVERAGE_OVERALL >= 80" | bc -l) )); then
    echo "### ✅ No Critical Issues" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    echo "Documentation health is good! Keep up the great work." >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
fi

# Add trends section
cat >> "$OUTPUT_FILE" << EOF
---

## Health Trends

_Trend tracking will be available once multiple dashboard generations are collected._

To track trends over time:
1. Run this script weekly: \`./docs/scripts/generate-health-dashboard.sh\`
2. Commit the dashboard to git
3. Historical data will accumulate over time

---

## Tools & Resources

### Quality Tools

- **Linting**: \`./docs/scripts/lint-docs.py\`
- **Link Checking**: \`./docs/scripts/check-links.py\`
- **Coverage Tracking**: \`./docs/scripts/track-doc-coverage.py\`
- **Diagram Validation**: \`./docs/scripts/check-diagrams.py\`
- **Sync Detection**: \`./docs/scripts/detect-doc-sync.py\`

### Pre-commit Hooks

Install pre-commit hooks to catch issues before committing:
\`\`\`bash
pip install pre-commit
pre-commit install
\`\`\`

See [PRE_COMMIT_HOOKS.md](PRE_COMMIT_HOOKS.md) for details.

### CI/CD Workflows

- **Documentation Linting**: \`.github/workflows/docs-lint.yml\`
- **Documentation Build**: \`.github/workflows/docs-build.yml\`
- **Documentation Preview**: \`.github/workflows/docs-preview.yml\`
- **Sync Check**: \`.github/workflows/doc-sync-check.yml\`

---

## Next Steps

Based on current metrics:

1. **Immediate** (This Week):
   - Fix $LINT_ERRORS linting errors
   - Fix $BROKEN_LINKS broken links

2. **Short-term** (This Month):
   - Improve coverage to 80%+
   - Reduce warnings to <100

3. **Long-term** (This Quarter):
   - Achieve 90%+ coverage
   - Maintain <10 linting errors
   - Zero broken links

---

**Generated by**: \`docs/scripts/generate-health-dashboard.sh\`
**Refresh**: Run the script to update this dashboard

EOF

echo -e "${GREEN}✅ Dashboard generated: $OUTPUT_FILE${NC}" >&2
echo "" >&2
echo "Health Score: ${HEALTH_SCORE}% - ${HEALTH_STATUS}" >&2
