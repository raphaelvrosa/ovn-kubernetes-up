#!/bin/bash
# Build validation runner Docker image
#
# Usage:
#   ./build-image.sh [TAG]
#
# Examples:
#   ./build-image.sh v1.0.0
#   ./build-image.sh latest

set -e

# Configuration
IMAGE_NAME="${IMAGE_NAME:-quay.io/ovn-kubernetes/validation-runner}"
TAG="${1:-v1.0.0}"
FULL_IMAGE="${IMAGE_NAME}:${TAG}"

# Change to repo root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

echo "======================================"
echo "Building Validation Runner Image"
echo "======================================"
echo "Image: ${FULL_IMAGE}"
echo "Context: ${REPO_ROOT}"
echo ""

# Check if Dockerfile exists
if [ ! -f "Dockerfile" ]; then
    echo "ERROR: Dockerfile not found in ${REPO_ROOT}"
    exit 1
fi

# Build image
echo "Building image..."
docker build \
    --tag "${FULL_IMAGE}" \
    --file Dockerfile \
    --label "org.opencontainers.image.created=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --label "org.opencontainers.image.version=${TAG}" \
    --label "org.opencontainers.image.source=https://github.com/ovn-org/ovn-kubernetes" \
    --label "org.opencontainers.image.title=OVN-Kubernetes Validation Runner" \
    --label "org.opencontainers.image.description=Runtime Knowledge Graph validation queries" \
    .

echo ""
echo "======================================"
echo "Build Complete!"
echo "======================================"
echo "Image: ${FULL_IMAGE}"
echo ""
echo "To test locally:"
echo "  docker run --rm ${FULL_IMAGE} --help"
echo ""
echo "To push to registry:"
echo "  docker push ${FULL_IMAGE}"
echo ""
echo "Or use push-image.sh:"
echo "  ./deployment/push-image.sh ${TAG}"
echo ""
