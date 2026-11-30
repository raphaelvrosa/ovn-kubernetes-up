#!/usr/bin/env python3
"""
Kubernetes Resources Extractor
===============================
Extract Kubernetes resources from must-gather sample.

Minimal implementation for Week 18 validation testing.

Usage:
    python3 extract_k8s_resources.py \
        --input /path/to/must-gather \
        --output /tmp/extracted \
        --sample-id sample-001
"""

import argparse
import json
import logging
import sys
import yaml
from pathlib import Path
from typing import Dict, List

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def find_must_gather_root(input_path: Path) -> Path:
    """Find the actual must-gather root directory."""
    # Handle both direct must-gather path and wrapper directory
    if (input_path / "quay-io-openshift-origin-must-gather-sha256-3acc9b82acb2f43b2a10a6598145fdd1d53f1c4b31899e5f2266f6c246865eb8").exists():
        return input_path / "quay-io-openshift-origin-must-gather-sha256-3acc9b82acb2f43b2a10a6598145fdd1d53f1c4b31899e5f2266f6c246865eb8"

    # Look for any quay-io directory
    for item in input_path.iterdir():
        if item.is_dir() and item.name.startswith("quay-io-"):
            return item

    # Assume input_path is already the root
    return input_path


def extract_pods(must_gather_root: Path) -> List[Dict]:
    """Extract pod resources."""
    pods = []

    # Find all pod YAML files
    namespaces_dir = must_gather_root / "namespaces"
    if not namespaces_dir.exists():
        logger.warning(f"Namespaces directory not found: {namespaces_dir}")
        return pods

    for ns_dir in namespaces_dir.iterdir():
        if not ns_dir.is_dir():
            continue

        pods_dir = ns_dir / "pods"
        if not pods_dir.exists():
            continue

        # Pods can be in:
        # 1. pods/*.yaml (direct)
        # 2. pods/<pod-name>/<pod-name>.yaml (subdirectories)
        for pod_file in pods_dir.glob("*.yaml"):
            try:
                with open(pod_file) as f:
                    pod_data = yaml.safe_load(f)
                    if pod_data and pod_data.get('kind') == 'Pod':
                        pods.append({
                            'kind': 'Pod',
                            'name': pod_data['metadata']['name'],
                            'namespace': pod_data['metadata']['namespace'],
                            'node': pod_data['spec'].get('nodeName', ''),
                            'phase': pod_data['status'].get('phase', ''),
                            'pod_ip': pod_data['status'].get('podIP', ''),
                            'labels': pod_data['metadata'].get('labels', {}),
                            'annotations': pod_data['metadata'].get('annotations', {}),
                            'containers': [c['name'] for c in pod_data['spec'].get('containers', [])],
                            'data': pod_data
                        })
            except Exception as e:
                logger.warning(f"Failed to parse {pod_file}: {e}")

        # Check subdirectories for pod YAML files
        for pod_subdir in pods_dir.iterdir():
            if not pod_subdir.is_dir():
                continue
            for pod_file in pod_subdir.glob("*.yaml"):
                try:
                    with open(pod_file) as f:
                        pod_data = yaml.safe_load(f)
                        if pod_data and pod_data.get('kind') == 'Pod':
                            pods.append({
                                'kind': 'Pod',
                                'name': pod_data['metadata']['name'],
                                'namespace': pod_data['metadata']['namespace'],
                                'node': pod_data['spec'].get('nodeName', ''),
                                'phase': pod_data['status'].get('phase', ''),
                                'pod_ip': pod_data['status'].get('podIP', ''),
                                'labels': pod_data['metadata'].get('labels', {}),
                                'annotations': pod_data['metadata'].get('annotations', {}),
                                'containers': [c['name'] for c in pod_data['spec'].get('containers', [])],
                                'host_network': pod_data['spec'].get('hostNetwork', False),
                                'data': pod_data
                            })
                except Exception as e:
                    logger.warning(f"Failed to parse {pod_file}: {e}")

    logger.info(f"Extracted {len(pods)} pods")
    return pods


def extract_services(must_gather_root: Path) -> List[Dict]:
    """Extract service resources."""
    services = []

    namespaces_dir = must_gather_root / "namespaces"
    if not namespaces_dir.exists():
        return services

    for ns_dir in namespaces_dir.iterdir():
        if not ns_dir.is_dir():
            continue

        # Look for services in multiple locations
        for services_pattern in ["services.yaml", "core/services.yaml", "services/*.yaml"]:
            for svc_file in ns_dir.glob(services_pattern):
                try:
                    with open(svc_file) as f:
                        content = yaml.safe_load(f)

                        # Handle both list format (items: [...]) and individual documents
                        docs_to_process = []
                        if content:
                            # Handle ServiceList, List, or individual Service
                            if 'items' in content:
                                docs_to_process = content['items']
                            elif content.get('kind') == 'Service':
                                docs_to_process = [content]

                        for doc in docs_to_process:
                            if doc and doc.get('kind') == 'Service':
                                services.append({
                                    'kind': 'Service',
                                    'name': doc['metadata']['name'],
                                    'namespace': doc['metadata']['namespace'],
                                    'cluster_ip': doc['spec'].get('clusterIP', ''),
                                    'type': doc['spec'].get('type', 'ClusterIP'),
                                    'ports': doc['spec'].get('ports', []),
                                    'selector': doc['spec'].get('selector', {}),
                                    'data': doc
                                })
                except Exception as e:
                    logger.warning(f"Failed to parse {svc_file}: {e}")

    logger.info(f"Extracted {len(services)} services")
    return services


def extract_nodes(must_gather_root: Path) -> List[Dict]:
    """Extract node resources."""
    nodes = []

    # Try cluster-scoped-resources location first (standard location)
    nodes_dir = must_gather_root / "cluster-scoped-resources" / "core" / "nodes"
    if not nodes_dir.exists():
        # Fall back to nodes directory
        nodes_dir = must_gather_root / "nodes"
        if not nodes_dir.exists():
            logger.warning("Nodes directory not found")
            return nodes

    for node_file in nodes_dir.glob("*.yaml"):
        try:
            with open(node_file) as f:
                node_data = yaml.safe_load(f)
                if node_data and node_data.get('kind') == 'Node':
                    # Extract node addresses for easy lookup
                    addresses_dict = {}
                    for addr in node_data.get('status', {}).get('addresses', []):
                        addresses_dict[addr.get('type', '')] = addr.get('address', '')

                    nodes.append({
                        'kind': 'Node',
                        'name': node_data['metadata']['name'],
                        'labels': node_data['metadata'].get('labels', {}),
                        'annotations': node_data['metadata'].get('annotations', {}),
                        'addresses': node_data['status'].get('addresses', []),
                        'hostname': addresses_dict.get('Hostname', ''),
                        'internal_ip': addresses_dict.get('InternalIP', ''),
                        'conditions': node_data['status'].get('conditions', []),
                        'data': node_data
                    })
        except Exception as e:
            logger.warning(f"Failed to parse {node_file}: {e}")

    logger.info(f"Extracted {len(nodes)} nodes")
    return nodes


def main():
    parser = argparse.ArgumentParser(description='Extract Kubernetes resources from must-gather')
    parser.add_argument('--input', type=Path, required=True, help='Must-gather input directory')
    parser.add_argument('--output', type=Path, required=True, help='Output directory')
    parser.add_argument('--sample-id', required=True, help='Sample ID')

    args = parser.parse_args()

    logger.info(f"Extracting Kubernetes resources from {args.input}")

    # Find must-gather root
    must_gather_root = find_must_gather_root(args.input)
    logger.info(f"Using must-gather root: {must_gather_root}")

    # Extract resources
    pods = extract_pods(must_gather_root)
    services = extract_services(must_gather_root)
    nodes = extract_nodes(must_gather_root)

    # Create output directory
    args.output.mkdir(parents=True, exist_ok=True)

    # Save extracted data
    output_data = {
        'sample_id': args.sample_id,
        'pods': pods,
        'services': services,
        'nodes': nodes
    }

    output_file = args.output / f"{args.sample_id}_k8s_resources.json"
    with open(output_file, 'w') as f:
        json.dump(output_data, f, indent=2)

    logger.info(f"Extracted {len(pods) + len(services) + len(nodes)} resources total")
    logger.info(f"Output saved to: {output_file}")

    # Print summary for integration layer to parse
    print(f"Extracted {len(pods) + len(services) + len(nodes)} resources")

    return 0


if __name__ == '__main__':
    sys.exit(main())
