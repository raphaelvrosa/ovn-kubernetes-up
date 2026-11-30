#!/bin/bash
# check-version-compatibility.sh
# Checks OVN-Kubernetes CRD API version compatibility with cluster
#
# Usage:
#   ./check-version-compatibility.sh
#   ./check-version-compatibility.sh --detailed
#
# Requirements:
#   - kubectl (with cluster access)

set -euo pipefail

# Colors
RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m'

# Flags
DETAILED=false

# Expected API versions
declare -A EXPECTED_VERSIONS=(
    ["egressips"]="k8s.ovn.org/v1"
    ["egressfirewalls"]="k8s.ovn.org/v1"
    ["egressqoses"]="k8s.ovn.org/v1"
    ["egressservices"]="k8s.ovn.org/v1"
    ["networkqoses"]="k8s.ovn.org/v1alpha1"
    ["routeadvertisements"]="k8s.ovn.org/v1"
    ["vteps"]="k8s.ovn.org/v1"
    ["userdefinednetworks"]="k8s.ovn.org/v1"
    ["clusteruserdefinednetworks"]="k8s.ovn.org/v1"
    ["clusternetworkconnects"]="k8s.ovn.org/v1"
    ["adminpolicybasedexternalroutes"]="k8s.ovn.org/v1"
)

# Usage
usage() {
    cat <<EOF
Usage: $0 [OPTIONS]

Checks OVN-Kubernetes CRD API version compatibility.

OPTIONS:
  --detailed    Show detailed information for each CRD
  -h, --help    Show this help message

Features:
  - Verifies all OVN-Kubernetes CRDs are installed
  - Checks installed API versions match expected versions
  - Detects deprecated or alpha API usage
  - Displays OVN-Kubernetes and Kubernetes versions

Examples:
  $0                  # Quick check
  $0 --detailed       # Detailed report with all CRD versions

Requirements:
  - kubectl with cluster access

Exit codes:
  0 - All versions compatible
  1 - Version incompatibility found
  2 - Missing dependencies or no cluster access
EOF
    exit 0
}

# Check dependencies
check_dependencies() {
    if ! command -v kubectl &> /dev/null; then
        echo -e "${RED}✗ kubectl not found${NC}"
        echo "  Install kubectl: https://kubernetes.io/docs/tasks/tools/"
        exit 2
    fi

    if ! kubectl cluster-info &> /dev/null; then
        echo -e "${RED}✗ Cannot connect to Kubernetes cluster${NC}"
        echo "  Check your kubeconfig and cluster connectivity"
        exit 2
    fi
}

# Get cluster versions
get_cluster_versions() {
    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  Cluster Version Information                   ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo

    # Kubernetes version
    local k8s_version=$(kubectl version --short 2>/dev/null | grep "Server Version" | awk '{print $3}')
    echo -e "Kubernetes version: ${GREEN}$k8s_version${NC}"

    # OVN-Kubernetes version (from ovnkube-node pod)
    local ovnk_pod=$(kubectl get pods -n ovn-kubernetes -l app=ovnkube-node -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || echo "")
    if [[ -n "$ovnk_pod" ]]; then
        local ovnk_version=$(kubectl exec -n ovn-kubernetes "$ovnk_pod" -- ovnkube --version 2>/dev/null | head -1 || echo "Unknown")
        echo -e "OVN-Kubernetes version: ${GREEN}$ovnk_version${NC}"
    else
        echo -e "OVN-Kubernetes version: ${YELLOW}Not found (ovnkube-node pod not running)${NC}"
    fi

    # OVN version
    if [[ -n "$ovnk_pod" ]]; then
        local ovn_version=$(kubectl exec -n ovn-kubernetes "$ovnk_pod" -- ovn-nbctl --version 2>/dev/null | head -1 || echo "Unknown")
        echo -e "OVN version: ${GREEN}$ovn_version${NC}"
    fi

    echo
}

# Check CRD versions
check_crd_versions() {
    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  CRD API Version Check                         ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo

    local total_crds=0
    local missing_crds=0
    local version_mismatch=0
    local alpha_crds=0

    for crd_name in "${!EXPECTED_VERSIONS[@]}"; do
        ((total_crds++))
        local expected_version="${EXPECTED_VERSIONS[$crd_name]}"
        local full_crd_name="${crd_name}.k8s.ovn.org"

        # Check if CRD exists
        if ! kubectl get crd "$full_crd_name" &> /dev/null; then
            echo -e "${RED}✗ $crd_name: NOT INSTALLED${NC}"
            ((missing_crds++))
            continue
        fi

        # Get installed versions
        local installed_versions=$(kubectl get crd "$full_crd_name" -o jsonpath='{.spec.versions[?(@.served==true)].name}' 2>/dev/null || echo "")

        if [[ "$DETAILED" == true ]]; then
            echo -e "${BLUE}━━━ $crd_name ━━━${NC}"
            echo -e "  Full name: $full_crd_name"
            echo -e "  Expected:  $expected_version"
            echo -e "  Installed: $installed_versions"
        fi

        # Check if expected version is served
        if [[ ! " $installed_versions " =~ " ${expected_version#k8s.ovn.org/} " ]]; then
            echo -e "${RED}✗ $crd_name: Version mismatch (expected $expected_version, got $installed_versions)${NC}"
            ((version_mismatch++))
        else
            # Check if it's alpha
            if [[ "$expected_version" =~ v1alpha ]]; then
                echo -e "${YELLOW}⚠  $crd_name: Alpha API ($expected_version) - not recommended for production${NC}"
                ((alpha_crds++))
            else
                if [[ "$DETAILED" == true ]]; then
                    echo -e "  ${GREEN}✓ Compatible${NC}"
                else
                    echo -e "${GREEN}✓ $crd_name: $expected_version${NC}"
                fi
            fi
        fi

        if [[ "$DETAILED" == true ]]; then
            echo
        fi
    done

    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo

    # Summary
    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  Summary                                       ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo
    echo -e "Total CRDs checked: $total_crds"
    echo -e "${GREEN}Compatible: $((total_crds - missing_crds - version_mismatch))${NC}"

    if [[ $alpha_crds -gt 0 ]]; then
        echo -e "${YELLOW}Alpha APIs: $alpha_crds (not recommended for production)${NC}"
    fi

    if [[ $missing_crds -gt 0 ]]; then
        echo -e "${RED}Missing: $missing_crds${NC}"
    fi

    if [[ $version_mismatch -gt 0 ]]; then
        echo -e "${RED}Version mismatches: $version_mismatch${NC}"
    fi

    echo

    # Return status
    if [[ $missing_crds -gt 0 ]] || [[ $version_mismatch -gt 0 ]]; then
        echo -e "${RED}✗ Compatibility check failed${NC}"
        echo
        echo "Next steps:"
        echo "  1. Verify OVN-Kubernetes is installed correctly"
        echo "  2. Check if CRD versions match your OVN-Kubernetes release"
        echo "  3. Review compatibility matrix: docs/migration-guides/compatibility-matrix.md"
        exit 1
    elif [[ $alpha_crds -gt 0 ]]; then
        echo -e "${YELLOW}⚠ Compatibility check passed with warnings${NC}"
        echo
        echo "Warnings:"
        echo "  - $alpha_crds alpha API(s) detected (not recommended for production)"
        echo "  - See docs/migration-guides/api-versions.md for stability guarantees"
        exit 0
    else
        echo -e "${GREEN}✓ All CRD versions are compatible${NC}"
        exit 0
    fi
}

# Check for resource usage
check_resource_usage() {
    if [[ "$DETAILED" != true ]]; then
        return
    fi

    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  Resource Usage                                ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo

    for crd_name in "${!EXPECTED_VERSIONS[@]}"; do
        local resource_count=$(kubectl get "$crd_name" --all-namespaces --no-headers 2>/dev/null | wc -l || echo "0")
        if [[ $resource_count -gt 0 ]]; then
            echo -e "  $crd_name: ${GREEN}$resource_count resources${NC}"
        fi
    done

    echo
}

# Parse arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --detailed)
            DETAILED=true
            shift
            ;;
        -h|--help)
            usage
            ;;
        *)
            echo -e "${RED}Unknown option: $1${NC}"
            usage
            ;;
    esac
done

# Main
main() {
    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  OVN-Kubernetes Version Compatibility Checker  ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo

    check_dependencies
    get_cluster_versions
    check_crd_versions
    check_resource_usage
}

main
