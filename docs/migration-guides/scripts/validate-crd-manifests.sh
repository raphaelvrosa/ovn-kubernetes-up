#!/bin/bash
# validate-crd-manifests.sh
# Validates OVN-Kubernetes CRD manifests for syntax, API version, and field correctness
#
# Usage:
#   ./validate-crd-manifests.sh <file-or-directory>
#   ./validate-crd-manifests.sh manifests/
#   ./validate-crd-manifests.sh egressip.yaml
#
# Requirements:
#   - kubectl
#   - yq (https://github.com/mikefarah/yq)
#   - jq

set -euo pipefail

# Colors for output
RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Counters
TOTAL_FILES=0
TOTAL_DOCS=0
VALID_DOCS=0
ERROR_DOCS=0
WARN_DOCS=0

# Supported CRD API versions
declare -A SUPPORTED_VERSIONS=(
    ["EgressIP"]="k8s.ovn.org/v1"
    ["EgressFirewall"]="k8s.ovn.org/v1"
    ["EgressQoS"]="k8s.ovn.org/v1"
    ["EgressService"]="k8s.ovn.org/v1"
    ["NetworkQoS"]="k8s.ovn.org/v1alpha1"
    ["RouteAdvertisements"]="k8s.ovn.org/v1"
    ["VTEP"]="k8s.ovn.org/v1"
    ["UserDefinedNetwork"]="k8s.ovn.org/v1"
    ["ClusterUserDefinedNetwork"]="k8s.ovn.org/v1"
    ["ClusterNetworkConnect"]="k8s.ovn.org/v1"
    ["AdminPolicyBasedExternalRoute"]="k8s.ovn.org/v1"
)

# Usage function
usage() {
    cat <<EOF
Usage: $0 <file-or-directory>

Validates OVN-Kubernetes CRD manifests for:
  - YAML syntax errors
  - Correct API version (k8s.ovn.org/v1 or v1alpha1)
  - Required fields presence
  - Field value validation (CIDR, IP, DSCP, etc.)

Examples:
  $0 manifests/                  # Validate all YAML files in directory
  $0 egressip.yaml               # Validate single file
  $0 .                           # Validate current directory

Requirements:
  - kubectl
  - yq (https://github.com/mikefarah/yq)
  - jq

Exit codes:
  0 - All validations passed
  1 - Validation errors found
  2 - Missing dependencies
EOF
    exit 0
}

# Check dependencies
check_dependencies() {
    local missing=0

    if ! command -v yq &> /dev/null; then
        echo -e "${RED}✗ yq not found${NC}"
        echo "  Install: https://github.com/mikefarah/yq#install"
        missing=1
    fi

    if ! command -v jq &> /dev/null; then
        echo -e "${RED}✗ jq not found${NC}"
        echo "  Install: sudo apt-get install jq (or equivalent)"
        missing=1
    fi

    if ! command -v kubectl &> /dev/null; then
        echo -e "${YELLOW}⚠ kubectl not found (some validations disabled)${NC}"
    fi

    if [[ $missing -eq 1 ]]; then
        exit 2
    fi
}

# Validate IP address
validate_ip() {
    local ip="$1"
    if [[ $ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
        local IFS='.'
        read -ra octets <<< "$ip"
        for octet in "${octets[@]}"; do
            if ((octet > 255)); then
                return 1
            fi
        done
        return 0
    fi
    return 1
}

# Validate CIDR
validate_cidr() {
    local cidr="$1"
    if [[ $cidr =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]]; then
        local ip="${cidr%/*}"
        local prefix="${cidr#*/}"
        if validate_ip "$ip" && ((prefix >= 0 && prefix <= 32)); then
            return 0
        fi
    fi
    return 1
}

# Validate DSCP value
validate_dscp() {
    local dscp="$1"
    if [[ $dscp =~ ^[0-9]+$ ]] && ((dscp >= 0 && dscp <= 63)); then
        return 0
    fi
    return 1
}

# Validate a single YAML document
validate_document() {
    local doc_num="$1"
    local yaml_doc="$2"
    local file="$3"
    local errors=()
    local warnings=()

    # Extract fields
    local api_version=$(echo "$yaml_doc" | yq eval '.apiVersion // ""' -)
    local kind=$(echo "$yaml_doc" | yq eval '.kind // ""' -)
    local name=$(echo "$yaml_doc" | yq eval '.metadata.name // ""' -)
    local namespace=$(echo "$yaml_doc" | yq eval '.metadata.namespace // ""' -)

    # Skip non-OVN-Kubernetes resources
    if [[ ! "$api_version" =~ ^k8s\.ovn\.org/ ]]; then
        return 0
    fi

    ((TOTAL_DOCS++))

    echo -e "${BLUE}━━━ Document #$doc_num: $kind/$name ${NC}"

    # Validate API version
    if [[ -z "$api_version" ]]; then
        errors+=("Missing apiVersion")
    elif [[ -n "$kind" ]] && [[ -n "${SUPPORTED_VERSIONS[$kind]}" ]]; then
        if [[ "$api_version" != "${SUPPORTED_VERSIONS[$kind]}" ]]; then
            errors+=("Invalid apiVersion '$api_version' for $kind (expected '${SUPPORTED_VERSIONS[$kind]}')")
        fi
    fi

    # Validate kind
    if [[ -z "$kind" ]]; then
        errors+=("Missing kind")
    elif [[ -z "${SUPPORTED_VERSIONS[$kind]}" ]]; then
        warnings+=("Unknown kind '$kind' (not in OVN-Kubernetes CRD list)")
    fi

    # Validate metadata
    if [[ -z "$name" ]]; then
        errors+=("Missing metadata.name")
    fi

    # Kind-specific validations
    case "$kind" in
        EgressIP)
            # Validate egressIPs field
            local egress_ips=$(echo "$yaml_doc" | yq eval '.spec.egressIPs[]? // ""' -)
            if [[ -z "$egress_ips" ]]; then
                errors+=("EgressIP: Missing spec.egressIPs")
            else
                while IFS= read -r ip; do
                    if [[ -n "$ip" ]] && ! validate_ip "$ip"; then
                        errors+=("EgressIP: Invalid IP address '$ip'")
                    fi
                done <<< "$egress_ips"
            fi
            ;;

        EgressFirewall)
            # Validate namespace
            if [[ -z "$namespace" ]]; then
                errors+=("EgressFirewall: Missing metadata.namespace (EgressFirewall is namespaced)")
            fi

            # Validate egress rules
            local egress_count=$(echo "$yaml_doc" | yq eval '.spec.egress | length' -)
            if [[ "$egress_count" == "0" ]] || [[ "$egress_count" == "null" ]]; then
                errors+=("EgressFirewall: Missing or empty spec.egress rules")
            fi
            ;;

        EgressQoS)
            # Validate namespace
            if [[ -z "$namespace" ]]; then
                errors+=("EgressQoS: Missing metadata.namespace (EgressQoS is namespaced)")
            fi

            # Validate DSCP values
            local dscp_values=$(echo "$yaml_doc" | yq eval '.spec.egress[].dscp // ""' -)
            while IFS= read -r dscp; do
                if [[ -n "$dscp" ]] && ! validate_dscp "$dscp"; then
                    errors+=("EgressQoS: Invalid DSCP value '$dscp' (must be 0-63)")
                fi
            done <<< "$dscp_values"
            ;;

        NetworkQoS)
            # Check API version (should be v1alpha1)
            if [[ "$api_version" != "k8s.ovn.org/v1alpha1" ]]; then
                errors+=("NetworkQoS: Must use v1alpha1 API (v1 not yet available)")
            fi

            # Validate namespace
            if [[ -z "$namespace" ]]; then
                errors+=("NetworkQoS: Missing metadata.namespace (NetworkQoS is namespaced)")
            fi

            # Validate priority
            local priority=$(echo "$yaml_doc" | yq eval '.spec.priority // ""' -)
            if [[ -z "$priority" ]]; then
                warnings+=("NetworkQoS: Missing spec.priority (should be explicit)")
            elif ! [[ "$priority" =~ ^[0-9]+$ ]] || ((priority < 0 || priority > 100)); then
                errors+=("NetworkQoS: Invalid priority '$priority' (must be 0-100)")
            fi

            # Validate DSCP values
            local dscp_values=$(echo "$yaml_doc" | yq eval '.spec.egress[].dscp // ""' -)
            while IFS= read -r dscp; do
                if [[ -n "$dscp" ]] && ! validate_dscp "$dscp"; then
                    errors+=("NetworkQoS: Invalid DSCP value '$dscp' (must be 0-63)")
                fi
            done <<< "$dscp_values"
            ;;

        UserDefinedNetwork|ClusterUserDefinedNetwork)
            # Validate topology
            local topology=$(echo "$yaml_doc" | yq eval '.spec.network.topology // ""' -)
            if [[ -z "$topology" ]]; then
                errors+=("$kind: Missing spec.network.topology")
            elif [[ ! "$topology" =~ ^(Layer2|Layer3|Localnet)$ ]]; then
                errors+=("$kind: Invalid topology '$topology' (must be Layer2, Layer3, or Localnet)")
            fi

            # Validate subnet CIDRs
            local cidrs=$(echo "$yaml_doc" | yq eval '.spec.network.layer3.subnets[]?.cidr // ""' -)
            while IFS= read -r cidr; do
                if [[ -n "$cidr" ]] && ! validate_cidr "$cidr"; then
                    errors+=("$kind: Invalid CIDR '$cidr'")
                fi
            done <<< "$cidrs"
            ;;
    esac

    # Print results
    local status="✅"
    if [[ ${#errors[@]} -gt 0 ]]; then
        status="❌"
        ((ERROR_DOCS++))
        for error in "${errors[@]}"; do
            echo -e "  ${RED}✗ $error${NC}"
        done
    fi

    if [[ ${#warnings[@]} -gt 0 ]]; then
        if [[ "$status" == "✅" ]]; then
            status="⚠️ "
            ((WARN_DOCS++))
        fi
        for warning in "${warnings[@]}"; do
            echo -e "  ${YELLOW}⚠ $warning${NC}"
        done
    fi

    if [[ ${#errors[@]} -eq 0 ]] && [[ ${#warnings[@]} -eq 0 ]]; then
        ((VALID_DOCS++))
        echo -e "  ${GREEN}✓ Valid${NC}"
    fi

    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo
}

# Validate a single file
validate_file() {
    local file="$1"

    ((TOTAL_FILES++))

    echo -e "${GREEN}Validating: $file${NC}"
    echo

    # Check YAML syntax
    if ! yq eval '.' "$file" &> /dev/null; then
        echo -e "${RED}✗ YAML syntax error in $file${NC}"
        ((ERROR_DOCS++))
        return 1
    fi

    # Split multi-document YAML and validate each document
    local doc_num=1
    while IFS= read -r -d '' doc; do
        if [[ -n "$doc" ]]; then
            validate_document "$doc_num" "$doc" "$file"
            ((doc_num++))
        fi
    done < <(yq eval -N '.' "$file" | awk 'BEGIN{RS="---\n";ORS="\0"} NF{print}')
}

# Main function
main() {
    if [[ $# -eq 0 ]] || [[ "$1" == "-h" ]] || [[ "$1" == "--help" ]]; then
        usage
    fi

    local target="$1"

    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  OVN-Kubernetes CRD Manifest Validator        ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo

    check_dependencies
    echo

    if [[ -f "$target" ]]; then
        # Single file
        validate_file "$target"
    elif [[ -d "$target" ]]; then
        # Directory - find all YAML files
        while IFS= read -r file; do
            validate_file "$file"
        done < <(find "$target" -type f \( -name "*.yaml" -o -name "*.yml" \))
    else
        echo -e "${RED}✗ '$target' not found${NC}"
        exit 1
    fi

    # Print summary
    echo -e "${BLUE}╔════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║  Validation Summary                            ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════╝${NC}"
    echo
    echo -e "Total files:   $TOTAL_FILES"
    echo -e "Total docs:    $TOTAL_DOCS"
    echo -e "${GREEN}Valid docs:    $VALID_DOCS${NC}"
    if [[ $WARN_DOCS -gt 0 ]]; then
        echo -e "${YELLOW}Warnings:      $WARN_DOCS${NC}"
    fi
    if [[ $ERROR_DOCS -gt 0 ]]; then
        echo -e "${RED}Errors:        $ERROR_DOCS${NC}"
    fi
    echo

    if [[ $ERROR_DOCS -gt 0 ]]; then
        echo -e "${RED}✗ Validation failed with $ERROR_DOCS errors${NC}"
        exit 1
    elif [[ $WARN_DOCS -gt 0 ]]; then
        echo -e "${YELLOW}⚠ Validation passed with $WARN_DOCS warnings${NC}"
        exit 0
    else
        echo -e "${GREEN}✓ All manifests are valid!${NC}"
        exit 0
    fi
}

main "$@"
