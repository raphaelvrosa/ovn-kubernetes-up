#!/bin/bash
#
# collect_samples.sh
# ==================
# Helper script to collect must-gather samples from various sources.
#
# Usage:
#   ./collect_samples.sh [command] [args...]
#
# Commands:
#   from-cluster    - Collect from current oc context
#   from-dir        - Copy existing must-gather
#   from-archive    - Extract from tar.gz archive
#   list            - List collected samples
#   prepare         - Prepare samples for testing

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SAMPLES_DIR="${SCRIPT_DIR}/samples"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${GREEN}INFO:${NC} $*"
}

log_warn() {
    echo -e "${YELLOW}WARN:${NC} $*"
}

log_error() {
    echo -e "${RED}ERROR:${NC} $*"
}

# Ensure samples directory exists
mkdir -p "${SAMPLES_DIR}"

cmd_from_cluster() {
    local sample_id="${1:-}"
    local sample_name="${2:-}"

    if [ -z "$sample_id" ]; then
        log_error "Usage: collect_samples.sh from-cluster <sample-id> <sample-name>"
        exit 1
    fi

    if [ -z "$sample_name" ]; then
        sample_name="$sample_id"
    fi

    log_info "Collecting must-gather from current cluster..."
    log_info "Sample ID: $sample_id"
    log_info "Sample Name: $sample_name"

    # Check oc is available
    if ! command -v oc &> /dev/null; then
        log_error "oc command not found. Please install OpenShift CLI."
        exit 1
    fi

    # Check cluster connection
    if ! oc whoami &> /dev/null; then
        log_error "Not connected to an OpenShift cluster. Run 'oc login' first."
        exit 1
    fi

    local cluster_version
    cluster_version=$(oc get clusterversion -o jsonpath='{.items[0].status.desired.version}' 2>/dev/null || echo "unknown")

    log_info "Cluster version: $cluster_version"

    # Run must-gather
    local dest_dir="${SAMPLES_DIR}/${sample_id}"

    if [ -d "$dest_dir" ]; then
        log_error "Sample directory already exists: $dest_dir"
        log_error "Remove it first or choose a different sample-id"
        exit 1
    fi

    log_info "Running must-gather (this may take several minutes)..."
    oc adm must-gather --dest-dir="$dest_dir" 2>&1 | grep -v "^$" || true

    log_info "Must-gather collected to: $dest_dir"

    # Register sample
    log_info "Registering sample..."
    python3 "${SCRIPT_DIR}/sample_manager.py" add \
        --path "$dest_dir" \
        --id "$sample_id" \
        --name "$sample_name" \
        --cluster-version "$cluster_version" \
        --notes "Collected from cluster on $(date -I)"

    log_info "Sample collected and registered successfully"
}

cmd_from_dir() {
    local source_dir="${1:-}"
    local sample_id="${2:-}"
    local sample_name="${3:-}"

    if [ -z "$source_dir" ] || [ -z "$sample_id" ]; then
        log_error "Usage: collect_samples.sh from-dir <source-dir> <sample-id> [sample-name]"
        exit 1
    fi

    if [ ! -d "$source_dir" ]; then
        log_error "Source directory does not exist: $source_dir"
        exit 1
    fi

    if [ -z "$sample_name" ]; then
        sample_name="$sample_id"
    fi

    log_info "Copying must-gather from directory..."
    log_info "Source: $source_dir"
    log_info "Sample ID: $sample_id"

    local dest_dir="${SAMPLES_DIR}/${sample_id}"

    if [ -d "$dest_dir" ]; then
        log_error "Sample directory already exists: $dest_dir"
        exit 1
    fi

    log_info "Copying files..."
    cp -r "$source_dir" "$dest_dir"

    # Register sample
    log_info "Registering sample..."
    python3 "${SCRIPT_DIR}/sample_manager.py" add \
        --path "$dest_dir" \
        --id "$sample_id" \
        --name "$sample_name" \
        --notes "Copied from $source_dir on $(date -I)"

    log_info "Sample copied and registered successfully"
}

cmd_from_archive() {
    local archive_file="${1:-}"
    local sample_id="${2:-}"
    local sample_name="${3:-}"

    if [ -z "$archive_file" ] || [ -z "$sample_id" ]; then
        log_error "Usage: collect_samples.sh from-archive <archive.tar.gz> <sample-id> [sample-name]"
        exit 1
    fi

    if [ ! -f "$archive_file" ]; then
        log_error "Archive file does not exist: $archive_file"
        exit 1
    fi

    if [ -z "$sample_name" ]; then
        sample_name="$sample_id"
    fi

    log_info "Extracting must-gather from archive..."
    log_info "Archive: $archive_file"
    log_info "Sample ID: $sample_id"

    local dest_dir="${SAMPLES_DIR}/${sample_id}"

    if [ -d "$dest_dir" ]; then
        log_error "Sample directory already exists: $dest_dir"
        exit 1
    fi

    log_info "Extracting archive..."
    mkdir -p "$dest_dir"
    tar -xzf "$archive_file" -C "$dest_dir" --strip-components=1

    # Register sample
    log_info "Registering sample..."
    python3 "${SCRIPT_DIR}/sample_manager.py" add \
        --path "$dest_dir" \
        --id "$sample_id" \
        --name "$sample_name" \
        --notes "Extracted from $(basename "$archive_file") on $(date -I)"

    log_info "Sample extracted and registered successfully"
}

cmd_list() {
    log_info "Listing collected samples..."
    python3 "${SCRIPT_DIR}/sample_manager.py" list
}

cmd_prepare() {
    log_info "Preparing samples for testing..."

    # Count samples
    local sample_count
    sample_count=$(find "$SAMPLES_DIR" -mindepth 1 -maxdepth 1 -type d | wc -l)

    log_info "Found $sample_count samples in $SAMPLES_DIR"

    if [ "$sample_count" -eq 0 ]; then
        log_warn "No samples found. Collect some samples first."
        exit 0
    fi

    # Validate each sample
    log_info "Validating samples..."
    for sample_dir in "$SAMPLES_DIR"/*/ ; do
        if [ -d "$sample_dir" ]; then
            sample_id=$(basename "$sample_dir")
            log_info "Validating: $sample_id"
            python3 "${SCRIPT_DIR}/sample_manager.py" validate --id "$sample_id" || true
        fi
    done

    log_info "Sample preparation complete"
    log_info ""
    log_info "Ready to run tests:"
    log_info "  python3 must_gather_test_suite.py \\"
    log_info "      --samples-dir $SAMPLES_DIR \\"
    log_info "      --neo4j-password <password> \\"
    log_info "      --output-dir ./test-results"
}

cmd_help() {
    cat <<EOF
Must-Gather Sample Collection Tool
===================================

Usage: $0 <command> [args...]

Commands:

  from-cluster <sample-id> <sample-name>
      Collect must-gather from current oc context

      Example:
        $0 from-cluster sample-001 "Production cluster"

  from-dir <source-dir> <sample-id> [sample-name]
      Copy existing must-gather directory

      Example:
        $0 from-dir /tmp/must-gather sample-002 "Test cluster"

  from-archive <archive.tar.gz> <sample-id> [sample-name]
      Extract must-gather from tar.gz archive

      Example:
        $0 from-archive must-gather.tar.gz sample-003

  list
      List all collected samples

      Example:
        $0 list

  prepare
      Validate and prepare samples for testing

      Example:
        $0 prepare

  help
      Show this help message

Samples are stored in: $SAMPLES_DIR
Registry file: ${SCRIPT_DIR}/sample_registry.json

See testing/README.md for more information.
EOF
}

# Main command dispatcher
main() {
    local command="${1:-help}"
    shift || true

    case "$command" in
        from-cluster)
            cmd_from_cluster "$@"
            ;;
        from-dir)
            cmd_from_dir "$@"
            ;;
        from-archive)
            cmd_from_archive "$@"
            ;;
        list)
            cmd_list "$@"
            ;;
        prepare)
            cmd_prepare "$@"
            ;;
        help|--help|-h)
            cmd_help
            ;;
        *)
            log_error "Unknown command: $command"
            echo ""
            cmd_help
            exit 1
            ;;
    esac
}

main "$@"
