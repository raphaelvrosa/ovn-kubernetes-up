#!/bin/bash
# Push validation runner Docker image to registry
#
# Usage:
#   ./push-image.sh [TAG]
#
# Prerequisites:
#   - Docker/Podman logged in to quay.io
#   - Image already built with build-image.sh
#
# Examples:
#   ./push-image.sh v1.0.0
#   ./push-image.sh latest

set -e

# Configuration
IMAGE_NAME="${IMAGE_NAME:-quay.io/ovn-kubernetes/validation-runner}"
TAG="${1:-v1.0.0}"
FULL_IMAGE="${IMAGE_NAME}:${TAG}"

echo "======================================"
echo "Pushing Validation Runner Image"
echo "======================================"
echo "Image: ${FULL_IMAGE}"
echo ""

# Check if image exists locally
if ! docker image inspect "${FULL_IMAGE}" >/dev/null 2>&1; then
    echo "ERROR: Image ${FULL_IMAGE} not found locally"
    echo ""
    echo "Build the image first:"
    echo "  ./deployment/build-image.sh ${TAG}"
    exit 1
fi

# Check registry login
echo "Checking registry authentication..."
if ! docker info | grep -q "quay.io"; then
    echo "WARNING: Not logged in to quay.io"
    echo ""
    echo "Login to quay.io:"
    echo "  docker login quay.io"
    echo ""
    read -p "Continue anyway? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

# Push image
echo "Pushing image to registry..."
docker push "${FULL_IMAGE}"

echo ""
echo "======================================"
echo "Push Complete!"
echo "======================================"
echo "Image: ${FULL_IMAGE}"
echo ""
echo "To deploy to Kubernetes:"
echo "  cd deployment/k8s"
echo "  kubectl apply -k ."
echo ""
echo "Or with OpenShift:"
echo "  oc apply -k deployment/k8s"
echo ""
