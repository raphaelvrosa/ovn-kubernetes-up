#!/bin/bash
#
# Documentation Version Management Script
# List, delete, and manage documentation versions with mike
#
# Usage:
#   ./manage-versions.sh list                    # List all versions
#   ./manage-versions.sh delete <version>        # Delete a version
#   ./manage-versions.sh set-default <version>   # Set default version
#   ./manage-versions.sh serve                   # Serve locally with version switcher
#   ./manage-versions.sh retitle <version> <title> # Change version title
#

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV_PATH="$REPO_ROOT/docs-venv"

# Parse command
COMMAND="$1"
shift || true

# Activate virtual environment
activate_venv() {
    if [ -f "$VENV_PATH/bin/activate" ]; then
        source "$VENV_PATH/bin/activate"
    else
        echo -e "${RED}Error: Virtual environment not found at: $VENV_PATH${NC}"
        exit 1
    fi
}

# Verify mike is installed
check_mike() {
    if ! command -v mike &> /dev/null; then
        echo -e "${RED}Error: Mike is not installed${NC}"
        echo "Install it with: pip install mike"
        exit 1
    fi
}

# List all versions
cmd_list() {
    echo -e "${BLUE}Deployed Documentation Versions${NC}"
    echo "=================================="
    echo ""

    if mike list 2>/dev/null; then
        echo ""
        echo "Legend:"
        echo "  * = default version"
        echo "  [alias] = version alias"
    else
        echo "No versions deployed yet."
        echo ""
        echo "Deploy your first version with:"
        echo "  ./deploy-version.sh 1.0 latest stable"
    fi
}

# Delete a version
cmd_delete() {
    VERSION="$1"

    if [ -z "$VERSION" ]; then
        echo -e "${RED}Error: Version number required${NC}"
        echo "Usage: $0 delete <version>"
        exit 1
    fi

    echo -e "${YELLOW}WARNING: This will delete version '$VERSION'${NC}"
    read -p "Are you sure? (y/N) " -n 1 -r
    echo

    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Deletion cancelled."
        exit 0
    fi

    echo ""
    echo -e "${BLUE}Deleting version $VERSION...${NC}"

    if mike delete --push "$VERSION"; then
        echo -e "${GREEN}✓ Version $VERSION deleted${NC}"
        echo ""
        echo "Updated version list:"
        mike list
    else
        echo -e "${RED}✗ Deletion failed${NC}"
        exit 1
    fi
}

# Set default version
cmd_set_default() {
    VERSION="$1"

    if [ -z "$VERSION" ]; then
        echo -e "${RED}Error: Version number required${NC}"
        echo "Usage: $0 set-default <version>"
        exit 1
    fi

    echo -e "${BLUE}Setting default version to $VERSION...${NC}"

    if mike set-default --push "$VERSION"; then
        echo -e "${GREEN}✓ Default version set to $VERSION${NC}"
        echo ""
        echo "Version list:"
        mike list
    else
        echo -e "${RED}✗ Failed to set default version${NC}"
        exit 1
    fi
}

# Serve locally with version switcher
cmd_serve() {
    echo -e "${BLUE}Starting local server with version switcher...${NC}"
    echo ""
    echo "The server will include all deployed versions."
    echo "Press Ctrl+C to stop."
    echo ""

    mike serve
}

# Retitle a version
cmd_retitle() {
    VERSION="$1"
    TITLE="$2"

    if [ -z "$VERSION" ] || [ -z "$TITLE" ]; then
        echo -e "${RED}Error: Version and title required${NC}"
        echo "Usage: $0 retitle <version> <title>"
        echo ""
        echo "Example:"
        echo "  $0 retitle 1.0 \"Version 1.0 (Stable)\""
        exit 1
    fi

    echo -e "${BLUE}Changing title of version $VERSION to \"$TITLE\"...${NC}"

    if mike retitle --push "$VERSION" "$TITLE"; then
        echo -e "${GREEN}✓ Version title updated${NC}"
        echo ""
        echo "Version list:"
        mike list
    else
        echo -e "${RED}✗ Failed to update title${NC}"
        exit 1
    fi
}

# Show usage
show_usage() {
    echo "Documentation Version Management"
    echo ""
    echo "Usage:"
    echo "  $0 list                         # List all versions"
    echo "  $0 delete <version>             # Delete a version"
    echo "  $0 set-default <version>        # Set default version"
    echo "  $0 serve                        # Serve locally with version switcher"
    echo "  $0 retitle <version> <title>    # Change version title"
    echo ""
    echo "Examples:"
    echo "  $0 list"
    echo "  $0 delete dev"
    echo "  $0 set-default 1.0"
    echo "  $0 serve"
    echo "  $0 retitle 1.0 \"Version 1.0 (Stable)\""
    echo ""
}

# Main command dispatcher
cd "$REPO_ROOT"
activate_venv
check_mike

case "$COMMAND" in
    list)
        cmd_list
        ;;
    delete)
        cmd_delete "$@"
        ;;
    set-default)
        cmd_set_default "$@"
        ;;
    serve)
        cmd_serve
        ;;
    retitle)
        cmd_retitle "$@"
        ;;
    "")
        show_usage
        exit 1
        ;;
    *)
        echo -e "${RED}Error: Unknown command '$COMMAND'${NC}"
        echo ""
        show_usage
        exit 1
        ;;
esac

exit 0
