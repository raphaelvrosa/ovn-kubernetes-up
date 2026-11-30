#!/bin/bash
# migrate-networkqos-v1alpha1-to-v1.sh
# Migrates NetworkQoS resources from v1alpha1 to v1 (FUTURE - v1 not yet available)
#
# Usage:
#   ./migrate-networkqos-v1alpha1-to-v1.sh <v1alpha1-manifest.yaml> > <v1-manifest.yaml>
#   ./migrate-networkqos-v1alpha1-to-v1.sh networkqos-old.yaml > networkqos-new.yaml
#
# Requirements:
#   - yq (https://github.com/mikefarah/yq)

set -euo pipefail

# Colors
RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
NC='\033[0m'

# Usage
usage() {
    cat <<EOF
Usage: $0 <v1alpha1-manifest.yaml> > <v1-manifest.yaml>

Migrates NetworkQoS resources from v1alpha1 to v1 API version.

⚠️  WARNING: NetworkQoS v1 is not yet available (planned Q3 2026)
This script is provided for future use when v1 is released.

Expected changes in v1:
  - apiVersion: k8s.ovn.org/v1alpha1 → k8s.ovn.org/v1
  - spec.egress → spec.egressRules (field rename)
  - bandwidth.rate → bandwidth.rateLimitKbps (explicit unit)
  - bandwidth.burst → bandwidth.burstKilobits (explicit unit)
  - classifier.to → classifier.destinations (clearer naming)
  - priority field becomes required (no default)

Example:
  $0 networkqos-v1alpha1.yaml > networkqos-v1.yaml
  kubectl apply -f networkqos-v1.yaml

Requirements:
  - yq v4+ (https://github.com/mikefarah/yq#install)

Exit codes:
  0 - Migration successful
  1 - Migration failed (invalid input)
  2 - Missing dependencies
EOF
    exit 0
}

# Check dependencies
check_dependencies() {
    if ! command -v yq &> /dev/null; then
        echo -e "${RED}✗ yq not found${NC}" >&2
        echo "  Install: https://github.com/mikefarah/yq#install" >&2
        exit 2
    fi

    # Check yq version (need v4+)
    local yq_version=$(yq --version | grep -oP 'version \K[0-9]+' | head -1)
    if [[ $yq_version -lt 4 ]]; then
        echo -e "${RED}✗ yq version 4+ required (found version $yq_version)${NC}" >&2
        exit 2
    fi
}

# Validate input
validate_input() {
    local file="$1"

    if [[ ! -f "$file" ]]; then
        echo -e "${RED}✗ File not found: $file${NC}" >&2
        exit 1
    fi

    # Check if it's a valid YAML
    if ! yq eval '.' "$file" &> /dev/null; then
        echo -e "${RED}✗ Invalid YAML syntax in $file${NC}" >&2
        exit 1
    fi

    # Check if it's a NetworkQoS v1alpha1 resource
    local api_version=$(yq eval '.apiVersion' "$file")
    local kind=$(yq eval '.kind' "$file")

    if [[ "$kind" != "NetworkQoS" ]]; then
        echo -e "${RED}✗ Not a NetworkQoS resource (kind: $kind)${NC}" >&2
        exit 1
    fi

    if [[ "$api_version" != "k8s.ovn.org/v1alpha1" ]]; then
        echo -e "${YELLOW}⚠ Not a v1alpha1 NetworkQoS (apiVersion: $api_version)${NC}" >&2
        echo -e "${YELLOW}  Proceeding anyway, but double-check output${NC}" >&2
    fi
}

# Main migration function
migrate() {
    local file="$1"

    echo "# Migrated from NetworkQoS v1alpha1 to v1 on $(date)" >&2
    echo "# Source file: $file" >&2
    echo "# ⚠️  WARNING: This is a PREVIEW migration based on expected v1 changes" >&2
    echo "# ⚠️  Actual v1 API may differ when released (Q3 2026)" >&2
    echo "" >&2

    yq eval '
      # Change API version to v1
      .apiVersion = "k8s.ovn.org/v1" |

      # Rename spec.egress → spec.egressRules
      .spec.egressRules = .spec.egress |
      del(.spec.egress) |

      # Ensure priority is set (required in v1, default to 100 if missing)
      .spec.priority //= 100 |

      # Transform each egress rule
      .spec.egressRules |= map(
        # Rename bandwidth.rate → bandwidth.rateLimitKbps
        if .bandwidth.rate then
          .bandwidth.rateLimitKbps = .bandwidth.rate |
          del(.bandwidth.rate)
        else . end |

        # Rename bandwidth.burst → bandwidth.burstKilobits
        if .bandwidth.burst then
          .bandwidth.burstKilobits = .bandwidth.burst |
          del(.bandwidth.burst)
        else . end |

        # Rename classifier.to → classifier.destinations
        if .classifier.to then
          .classifier.destinations = .classifier.to |
          del(.classifier.to)
        else . end
      ) |

      # Add v1 migration annotation
      .metadata.annotations."k8s.ovn.org/migrated-from" = "v1alpha1" |
      .metadata.annotations."k8s.ovn.org/migration-date" = (now | strftime("%Y-%m-%d"))
    ' "$file"

    echo "" >&2
    echo -e "${GREEN}✓ Migration complete${NC}" >&2
    echo -e "${YELLOW}⚠  Review the output before applying to cluster${NC}" >&2
}

# Main
main() {
    if [[ $# -eq 0 ]] || [[ "$1" == "-h" ]] || [[ "$1" == "--help" ]]; then
        usage
    fi

    local file="$1"

    check_dependencies
    validate_input "$file"
    migrate "$file"
}

main "$@"
