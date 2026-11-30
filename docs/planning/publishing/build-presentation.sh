#!/bin/bash
#
# Build Documentation Showcase Presentation
# ==========================================
# Generates PDF, HTML, and/or PPTX from Markdown source using Marp CLI
#
# Usage:
#   ./build-presentation.sh           # Build PDF (default)
#   ./build-presentation.sh --all     # Build all formats
#   ./build-presentation.sh --html    # Build HTML only
#   ./build-presentation.sh --pptx    # Build PowerPoint only
#   ./build-presentation.sh --help    # Show help

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Paths
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_FILE="${SCRIPT_DIR}/DOCUMENTATION_SHOWCASE.md"
OUTPUT_DIR="${SCRIPT_DIR}"

# Output files
PDF_OUTPUT="${OUTPUT_DIR}/DOCUMENTATION_SHOWCASE.pdf"
HTML_OUTPUT="${OUTPUT_DIR}/DOCUMENTATION_SHOWCASE.html"
PPTX_OUTPUT="${OUTPUT_DIR}/DOCUMENTATION_SHOWCASE.pptx"

# Build flags
BUILD_PDF=false
BUILD_HTML=false
BUILD_PPTX=false

# Functions
print_usage() {
    cat <<EOF
Build Documentation Showcase Presentation

Usage:
    $(basename "$0") [options]

Options:
    --pdf       Build PDF presentation (default if no options)
    --html      Build HTML presentation
    --pptx      Build PowerPoint presentation
    --all       Build all formats
    --help      Show this help message

Examples:
    $(basename "$0")              # Build PDF
    $(basename "$0") --all        # Build PDF, HTML, and PPTX
    $(basename "$0") --html --pdf # Build HTML and PDF

Requirements:
    - Marp CLI: npm install -g @marp-team/marp-cli
    - Or use Docker: No installation required
EOF
}

print_step() {
    echo -e "${BLUE}==>${NC} $1"
}

print_success() {
    echo -e "${GREEN}✓${NC} $1"
}

print_error() {
    echo -e "${RED}✗${NC} $1" >&2
}

print_warning() {
    echo -e "${YELLOW}⚠${NC} $1"
}

check_marp_installed() {
    if command -v marp &> /dev/null; then
        return 0
    elif command -v npx &> /dev/null; then
        print_warning "Marp CLI not found, will use npx (recommended)"
        return 0
    elif command -v docker &> /dev/null; then
        print_warning "Marp CLI not found, will use Docker"
        return 0
    elif command -v podman &> /dev/null; then
        print_warning "Marp CLI not found, will use Podman (may have permission issues)"
        return 0
    else
        return 1
    fi
}

get_marp_command() {
    if command -v marp &> /dev/null; then
        echo "marp"
    elif command -v npx &> /dev/null; then
        echo "npx -y @marp-team/marp-cli"
    elif command -v docker &> /dev/null; then
        echo "docker run --rm -v \"${SCRIPT_DIR}:/home/marp/app\" marpteam/marp-cli"
    elif command -v podman &> /dev/null; then
        echo "podman run --rm -v \"${SCRIPT_DIR}:/home/marp/app\" marpteam/marp-cli"
    fi
}

build_pdf() {
    print_step "Building PDF presentation..."

    local marp_cmd=$(get_marp_command)

    # Use npx from docs directory for proper relative paths
    if echo "$marp_cmd" | grep -q "npx"; then
        (cd "${OUTPUT_DIR}" && $marp_cmd "$(basename "${SOURCE_FILE}")" --pdf --allow-local-files -o "$(basename "${PDF_OUTPUT}")")
    else
        $marp_cmd "${SOURCE_FILE}" --pdf --allow-local-files -o "${PDF_OUTPUT}"
    fi

    if [ $? -eq 0 ]; then
        local size=$(du -h "${PDF_OUTPUT}" | cut -f1)
        print_success "PDF generated: ${PDF_OUTPUT} (${size})"
        return 0
    else
        print_error "Failed to build PDF"
        return 1
    fi
}

build_html() {
    print_step "Building HTML presentation..."

    local marp_cmd=$(get_marp_command)

    # Use npx from docs directory for proper relative paths
    if echo "$marp_cmd" | grep -q "npx"; then
        (cd "${OUTPUT_DIR}" && $marp_cmd "$(basename "${SOURCE_FILE}")" --html --allow-local-files -o "$(basename "${HTML_OUTPUT}")")
    else
        $marp_cmd "${SOURCE_FILE}" --html --allow-local-files -o "${HTML_OUTPUT}"
    fi

    if [ $? -eq 0 ]; then
        local size=$(du -h "${HTML_OUTPUT}" | cut -f1)
        print_success "HTML generated: ${HTML_OUTPUT} (${size})"
        return 0
    else
        print_error "Failed to build HTML"
        return 1
    fi
}

build_pptx() {
    print_step "Building PowerPoint presentation..."

    local marp_cmd=$(get_marp_command)

    # Use npx from docs directory for proper relative paths
    if echo "$marp_cmd" | grep -q "npx"; then
        (cd "${OUTPUT_DIR}" && $marp_cmd "$(basename "${SOURCE_FILE}")" --pptx --allow-local-files -o "$(basename "${PPTX_OUTPUT}")")
    else
        $marp_cmd "${SOURCE_FILE}" --pptx --allow-local-files -o "${PPTX_OUTPUT}"
    fi

    if [ $? -eq 0 ]; then
        local size=$(du -h "${PPTX_OUTPUT}" | cut -f1)
        print_success "PPTX generated: ${PPTX_OUTPUT} (${size})"
        return 0
    else
        print_error "Failed to build PPTX"
        return 1
    fi
}

# Parse arguments
if [ $# -eq 0 ]; then
    # Default: build PDF
    BUILD_PDF=true
else
    while [ $# -gt 0 ]; do
        case "$1" in
            --pdf)
                BUILD_PDF=true
                shift
                ;;
            --html)
                BUILD_HTML=true
                shift
                ;;
            --pptx)
                BUILD_PPTX=true
                shift
                ;;
            --all)
                BUILD_PDF=true
                BUILD_HTML=true
                BUILD_PPTX=true
                shift
                ;;
            --help|-h)
                print_usage
                exit 0
                ;;
            *)
                print_error "Unknown option: $1"
                print_usage
                exit 1
                ;;
        esac
    done
fi

# Main execution
main() {
    echo ""
    echo "============================================"
    echo "  Documentation Showcase Presentation"
    echo "============================================"
    echo ""

    # Check source file exists
    if [ ! -f "${SOURCE_FILE}" ]; then
        print_error "Source file not found: ${SOURCE_FILE}"
        exit 1
    fi

    print_step "Source: ${SOURCE_FILE}"
    echo ""

    # Check if Marp is available
    if ! check_marp_installed; then
        print_error "No presentation build tools found!"
        echo ""
        echo "Install one of these tools:"
        echo ""
        echo "  1. npm (for npx - recommended): dnf install npm"
        echo "  2. Marp CLI: npm install -g @marp-team/marp-cli"
        echo "  3. Docker/Podman (may have permission issues)"
        echo ""
        echo "Or use VS Code extension: marp-team.marp-vscode"
        exit 1
    fi

    # Build requested formats
    local build_count=0
    local success_count=0

    if $BUILD_PDF; then
        build_count=$((build_count + 1))
        if build_pdf; then
            success_count=$((success_count + 1))
        fi
        echo ""
    fi

    if $BUILD_HTML; then
        build_count=$((build_count + 1))
        if build_html; then
            success_count=$((success_count + 1))
        fi
        echo ""
    fi

    if $BUILD_PPTX; then
        build_count=$((build_count + 1))
        if build_pptx; then
            success_count=$((success_count + 1))
        fi
        echo ""
    fi

    # Summary
    echo "============================================"
    if [ $success_count -eq $build_count ]; then
        print_success "All builds completed successfully! (${success_count}/${build_count})"
        echo ""
        echo "Next steps:"
        echo "  - Review the presentation"
        echo "  - Test in your presentation software"
        echo "  - Share with your team"
        echo ""
        if $BUILD_HTML; then
            echo "Open HTML presentation:"
            echo "  firefox ${HTML_OUTPUT}"
            echo "  google-chrome ${HTML_OUTPUT}"
            echo ""
        fi
        exit 0
    else
        print_error "Some builds failed (${success_count}/${build_count} succeeded)"
        exit 1
    fi
}

# Run main
main
