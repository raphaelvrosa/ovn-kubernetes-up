#!/bin/bash
# Link validation script for OVN-Kubernetes documentation
# Checks internal markdown links for validity

set -e

DOCS_DIR="${1:-docs}"
REPORT_FILE="${2:-docs/revision/LINK_VALIDATION_REPORT.md}"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo "=== OVN-Kubernetes Documentation Link Validator ==="
echo "Scanning directory: $DOCS_DIR"
echo "Report output: $REPORT_FILE"
echo ""

# Initialize counters
total_links=0
broken_links=0
valid_links=0

# Create report file
cat > "$REPORT_FILE" << 'EOF'
# Documentation Link Validation Report

**Generated**: $(date +"%Y-%m-%d %H:%M:%S")
**Scan Directory**: docs/
**Validator**: validate-links.sh

---

## Summary

EOF

# Temporary files
TEMP_LINKS=$(mktemp)
TEMP_BROKEN=$(mktemp)
TEMP_VALID=$(mktemp)

# Find all markdown files and extract links
echo "Extracting links from markdown files..."
find "$DOCS_DIR" -name "*.md" -type f | while read -r file; do
    # Extract markdown links: [text](path)
    grep -o '\[.*\]([^)]*\.md[^)]*)' "$file" 2>/dev/null | while read -r link; do
        # Extract the path from [text](path)
        path=$(echo "$link" | sed 's/.*](\([^)]*\)).*/\1/' | sed 's/#.*//')

        # Skip external links (http/https)
        if [[ "$path" =~ ^https?:// ]]; then
            continue
        fi

        # Resolve relative path
        file_dir=$(dirname "$file")
        if [[ "$path" = /* ]]; then
            # Absolute path from repo root
            target_file="$path"
        else
            # Relative path
            target_file="$file_dir/$path"
        fi

        # Normalize path
        target_file=$(readlink -m "$target_file" 2>/dev/null || echo "$target_file")

        echo "$file|$link|$target_file"
    done
done > "$TEMP_LINKS"

total_links=$(wc -l < "$TEMP_LINKS")

echo "Validating $total_links internal markdown links..."

# Check each link
while IFS='|' read -r source_file link target_file; do
    if [ -f "$target_file" ]; then
        echo "$source_file|$link|$target_file|VALID" >> "$TEMP_VALID"
        ((valid_links++))
    else
        echo "$source_file|$link|$target_file|BROKEN" >> "$TEMP_BROKEN"
        ((broken_links++))
    fi
done < "$TEMP_LINKS"

# Calculate percentages
if [ $total_links -gt 0 ]; then
    valid_pct=$((valid_links * 100 / total_links))
    broken_pct=$((broken_links * 100 / total_links))
else
    valid_pct=0
    broken_pct=0
fi

# Update summary in report
{
    echo "| Metric | Count | Percentage |"
    echo "|--------|-------|------------|"
    echo "| **Total Links** | $total_links | 100% |"
    echo "| **Valid Links** | $valid_links | $valid_pct% |"
    echo "| **Broken Links** | $broken_links | $broken_pct% |"
    echo ""
    echo "---"
    echo ""
} >> "$REPORT_FILE"

# Add broken links section
if [ $broken_links -gt 0 ]; then
    echo -e "${RED}Found $broken_links broken links!${NC}"
    {
        echo "## Broken Links ($broken_links)"
        echo ""
        echo "| Source File | Link Text | Target (Not Found) |"
        echo "|-------------|-----------|-------------------|"
    } >> "$REPORT_FILE"

    while IFS='|' read -r source link target status; do
        # Shorten paths for readability
        short_source=$(echo "$source" | sed 's|^.*/docs/||')
        short_target=$(echo "$target" | sed 's|^.*/docs/||')
        link_text=$(echo "$link" | sed 's/\[\(.*\)\](.*)/\1/')

        echo "| $short_source | $link_text | $short_target |" >> "$REPORT_FILE"
    done < "$TEMP_BROKEN"

    echo "" >> "$REPORT_FILE"
else
    echo -e "${GREEN}No broken links found!${NC}"
    echo "## Broken Links" >> "$REPORT_FILE"
    echo "" >> "$REPORT_FILE"
    echo "✅ **No broken internal links found!**" >> "$REPORT_FILE"
    echo "" >> "$REPORT_FILE"
fi

# Add statistics by directory
{
    echo "---"
    echo ""
    echo "## Statistics by Directory"
    echo ""
    echo "| Directory | Total Links | Broken Links | Valid % |"
    echo "|-----------|-------------|--------------|---------|"
} >> "$REPORT_FILE"

# Count by directory
for dir in $(find "$DOCS_DIR" -type d | sort); do
    dir_links=$(grep "^$dir/" "$TEMP_LINKS" 2>/dev/null | wc -l)
    if [ $dir_links -gt 0 ]; then
        dir_broken=$(grep "^$dir/.*BROKEN$" "$TEMP_BROKEN" 2>/dev/null | wc -l)
        dir_valid=$((dir_links - dir_broken))
        dir_valid_pct=$((dir_valid * 100 / dir_links))
        short_dir=$(echo "$dir" | sed 's|^.*/docs/||' | sed 's|^docs/||')
        [ -z "$short_dir" ] && short_dir="(root)"
        echo "| $short_dir | $dir_links | $dir_broken | $dir_valid_pct% |" >> "$REPORT_FILE"
    fi
done

{
    echo ""
    echo "---"
    echo ""
    echo "## Recommendations"
    echo ""
} >> "$REPORT_FILE"

if [ $broken_links -gt 0 ]; then
    {
        echo "**Priority**: 🔴 **HIGH** - Broken links affect user navigation"
        echo ""
        echo "**Actions**:"
        echo "1. Review broken links table above"
        echo "2. For each broken link:"
        echo "   - If target was renamed: Update link to new path"
        echo "   - If target was deleted: Remove link or update to alternative"
        echo "   - If target never existed: Fix link or create missing document"
        echo "3. Re-run validator after fixes: \`./docs/scripts/validate-links.sh\`"
        echo ""
    } >> "$REPORT_FILE"
else
    {
        echo "✅ **All internal documentation links are valid!**"
        echo ""
        echo "**Maintenance**: Run this validator regularly to catch broken links early."
        echo ""
    } >> "$REPORT_FILE"
fi

# Cleanup
rm -f "$TEMP_LINKS" "$TEMP_BROKEN" "$TEMP_VALID"

# Print summary
echo ""
echo "=== Validation Summary ==="
echo -e "Total Links:  $total_links"
echo -e "Valid Links:  ${GREEN}$valid_links${NC} ($valid_pct%)"
echo -e "Broken Links: ${RED}$broken_links${NC} ($broken_pct%)"
echo ""
echo "Report saved to: $REPORT_FILE"
echo ""

# Exit with error if broken links found
if [ $broken_links -gt 0 ]; then
    exit 1
else
    exit 0
fi
