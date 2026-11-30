#!/bin/bash
#
# Documentation Version Deployment Script
# Deploys a new documentation version using mike
#
# Usage:
#   ./deploy-version.sh <version> [alias1] [alias2] ...
#
# Examples:
#   ./deploy-version.sh 1.0 latest stable
#   ./deploy-version.sh 1.1 latest
#   ./deploy-version.sh 2.0 latest stable
#   ./deploy-version.sh dev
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

# Parse arguments
VERSION="$1"
shift
ALIASES=("$@")

if [ -z "$VERSION" ]; then
    echo -e "${RED}Error: Version number required${NC}"
    echo ""
    echo "Usage: $0 <version> [alias1] [alias2] ..."
    echo ""
    echo "Examples:"
    echo "  $0 1.0 latest stable    # Deploy v1.0 as latest and stable"
    echo "  $0 1.1 latest           # Deploy v1.1 as latest"
    echo "  $0 2.0 latest stable    # Deploy v2.0, move latest and stable"
    echo "  $0 dev                  # Deploy dev version (no aliases)"
    exit 1
fi

echo -e "${BLUE}=========================================="
echo "Documentation Version Deployment"
echo -e "==========================================${NC}"
echo "Version: $VERSION"
if [ ${#ALIASES[@]} -gt 0 ]; then
    echo "Aliases: ${ALIASES[*]}"
else
    echo "Aliases: (none)"
fi
echo "Repository: $REPO_ROOT"
echo "Date: $(date)"
echo ""

# Activate virtual environment
echo -n "Activating Python virtual environment... "
if [ -f "$VENV_PATH/bin/activate" ]; then
    source "$VENV_PATH/bin/activate"
    echo -e "${GREEN}OK${NC}"
else
    echo -e "${RED}FAILED${NC}"
    echo "Virtual environment not found at: $VENV_PATH"
    echo "Please create it first: python3 -m venv docs-venv"
    exit 1
fi

# Verify mike is installed
echo -n "Checking mike installation... "
if command -v mike &> /dev/null; then
    MIKE_VERSION=$(mike --version)
    echo -e "${GREEN}OK${NC} ($MIKE_VERSION)"
else
    echo -e "${RED}FAILED${NC}"
    echo "Mike is not installed. Install it with: pip install mike"
    exit 1
fi

# Change to repository root
cd "$REPO_ROOT"

# Check if we're in a git repository
echo -n "Verifying git repository... "
if git rev-parse --git-dir > /dev/null 2>&1; then
    echo -e "${GREEN}OK${NC}"
else
    echo -e "${RED}FAILED${NC}"
    echo "Not a git repository. Mike requires git for deployment."
    exit 1
fi

# Check for uncommitted changes
echo -n "Checking for uncommitted changes... "
if git diff-index --quiet HEAD --; then
    echo -e "${GREEN}OK${NC} (working tree clean)"
else
    echo -e "${YELLOW}WARNING${NC} (uncommitted changes)"
    echo "You have uncommitted changes. Consider committing them first."
    read -p "Continue anyway? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Deployment cancelled."
        exit 1
    fi
fi

# List current versions
echo ""
echo "Current deployed versions:"
mike list 2>/dev/null || echo "  (no versions deployed yet)"
echo ""

# Build the documentation
echo -e "${BLUE}Building documentation...${NC}"
if mkdocs build --strict; then
    echo -e "${GREEN}✓ Build successful${NC}"
else
    echo -e "${RED}✗ Build failed${NC}"
    exit 1
fi

# Deploy with mike
echo ""
echo -e "${BLUE}Deploying version $VERSION with mike...${NC}"

# Build mike command
MIKE_CMD="mike deploy --push --update-aliases"

# Add version
MIKE_CMD="$MIKE_CMD $VERSION"

# Add aliases
for alias in "${ALIASES[@]}"; do
    MIKE_CMD="$MIKE_CMD $alias"
done

# Show command
echo "Command: $MIKE_CMD"
echo ""

# Execute deployment
if $MIKE_CMD; then
    echo -e "${GREEN}✓ Deployment successful${NC}"
else
    echo -e "${RED}✗ Deployment failed${NC}"
    exit 1
fi

# Set default version if this is the first deployment or if 'latest' alias is used
if [[ " ${ALIASES[*]} " =~ " latest " ]]; then
    echo ""
    echo -e "${BLUE}Setting default version to 'latest'...${NC}"
    if mike set-default --push latest; then
        echo -e "${GREEN}✓ Default version set${NC}"
    else
        echo -e "${YELLOW}⚠ Could not set default version${NC}"
    fi
fi

# Show updated version list
echo ""
echo -e "${BLUE}Updated version list:${NC}"
mike list

# Show deployment URL
echo ""
echo -e "${GREEN}=========================================="
echo "Deployment Complete!"
echo -e "==========================================${NC}"
echo "Version: $VERSION"
if [ ${#ALIASES[@]} -gt 0 ]; then
    echo "Aliases: ${ALIASES[*]}"
fi
echo ""
echo "Documentation will be available at:"
echo "  https://ovn-org.github.io/ovn-kubernetes/$VERSION/"
if [[ " ${ALIASES[*]} " =~ " latest " ]]; then
    echo "  https://ovn-org.github.io/ovn-kubernetes/ (default)"
fi
echo ""
echo "Version switcher will show all deployed versions."
echo ""

# Remind about CDN cache
echo -e "${YELLOW}Note: GitHub Pages CDN may take 5-10 minutes to update.${NC}"
echo ""

exit 0
