#!/usr/bin/env python3
"""
User Defined Network Extractor
===============================
Extract UserDefinedNetwork and ClusterUserDefinedNetwork resources from must-gather.

Extracts:
- UserDefinedNetwork (namespace-scoped UDNs)
- ClusterUserDefinedNetwork (cluster-scoped UDNs)
- NetworkAttachmentDefinition (CNI configuration)

Usage:
    python3 extract_udn.py \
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
    for item in input_path.iterdir():
        if item.is_dir() and item.name.startswith("quay-io-"):
            return item
    return input_path


def extract_namespace_scoped_udns(must_gather_root: Path) -> List[Dict]:
    """Extract namespace-scoped UserDefinedNetwork resources."""
    udns = []

    namespaces_dir = must_gather_root / "namespaces"
    if not namespaces_dir.exists():
        logger.warning(f"Namespaces directory not found: {namespaces_dir}")
        return udns

    for ns_dir in namespaces_dir.iterdir():
        if not ns_dir.is_dir():
            continue

        # Look for UDN resources in k8s.ovn.org directory
        udn_dir = ns_dir / "k8s.ovn.org"
        if not udn_dir.exists():
            continue

        udn_file = udn_dir / "userdefinednetworks.yaml"
        if udn_file.exists():
            try:
                with open(udn_file) as f:
                    # Handle both single document and multi-document YAML
                    for doc in yaml.safe_load_all(f):
                        if doc and doc.get('kind') == 'UserDefinedNetwork':
                            udns.append({
                                'kind': 'UserDefinedNetwork',
                                'name': doc['metadata']['name'],
                                'namespace': doc['metadata']['namespace'],
                                'topology': doc['spec'].get('topology', ''),
                                'role': extract_role(doc['spec']),
                                'subnets': extract_subnets(doc['spec']),
                                'labels': doc['metadata'].get('labels', {}),
                                'annotations': doc['metadata'].get('annotations', {}),
                                'data': doc
                            })
            except Exception as e:
                logger.warning(f"Failed to parse {udn_file}: {e}")

    logger.info(f"Extracted {len(udns)} namespace-scoped UDNs from CRD files")
    return udns


def infer_udns_from_nads(nads: List[Dict]) -> List[Dict]:
    """Infer UserDefinedNetwork resources from NetworkAttachmentDefinitions.

    NADs contain the original UDN configuration in last-applied-configuration annotation.
    """
    udns = []

    for nad in nads:
        # Check if this NAD was created by a UDN
        labels = nad.get('labels', {})
        if 'k8s.ovn.org/user-defined-network' not in labels:
            continue

        # Try to parse original UDN config from annotation
        data = nad.get('data', {})
        annotations = data.get('metadata', {}).get('annotations', {})
        last_applied = annotations.get('kubectl.kubernetes.io/last-applied-configuration', '')

        if last_applied:
            try:
                udn_config = json.loads(last_applied)
                if udn_config.get('kind') == 'UserDefinedNetwork':
                    udns.append({
                        'kind': 'UserDefinedNetwork',
                        'name': udn_config['metadata']['name'],
                        'namespace': udn_config['metadata']['namespace'],
                        'topology': udn_config['spec'].get('topology', ''),
                        'role': extract_role(udn_config['spec']),
                        'subnets': extract_subnets(udn_config['spec']),
                        'labels': udn_config['metadata'].get('labels', {}),
                        'annotations': udn_config['metadata'].get('annotations', {}),
                        'source': 'inferred_from_nad',
                        'data': udn_config
                    })
            except (json.JSONDecodeError, KeyError) as e:
                logger.debug(f"Could not parse UDN config from NAD {nad['name']}: {e}")

    if udns:
        logger.info(f"Inferred {len(udns)} UDNs from NAD annotations")

    return udns


def extract_cluster_scoped_udns(must_gather_root: Path) -> List[Dict]:
    """Extract cluster-scoped ClusterUserDefinedNetwork resources."""
    cudns = []

    cudn_dir = must_gather_root / "cluster-scoped-resources" / "k8s.ovn.org" / "clusteruserdefinednetworks"
    if not cudn_dir.exists():
        logger.warning(f"ClusterUserDefinedNetwork directory not found: {cudn_dir}")
        return cudns

    for cudn_file in cudn_dir.glob("*.yaml"):
        try:
            with open(cudn_file) as f:
                doc = yaml.safe_load(f)
                if doc and doc.get('kind') == 'ClusterUserDefinedNetwork':
                    cudns.append({
                        'kind': 'ClusterUserDefinedNetwork',
                        'name': doc['metadata']['name'],
                        'topology': doc['spec'].get('network', {}).get('topology', ''),
                        'role': extract_role(doc['spec'].get('network', {})),
                        'subnets': extract_subnets(doc['spec'].get('network', {})),
                        'namespace_selector': doc['spec'].get('namespaceSelector', {}),
                        'labels': doc['metadata'].get('labels', {}),
                        'annotations': doc['metadata'].get('annotations', {}),
                        'data': doc
                    })
        except Exception as e:
            logger.warning(f"Failed to parse {cudn_file}: {e}")

    logger.info(f"Extracted {len(cudns)} cluster-scoped UDNs")
    return cudns


def extract_network_attachment_definitions(must_gather_root: Path) -> List[Dict]:
    """Extract NetworkAttachmentDefinition resources."""
    nads = []

    namespaces_dir = must_gather_root / "namespaces"
    if not namespaces_dir.exists():
        return nads

    for ns_dir in namespaces_dir.iterdir():
        if not ns_dir.is_dir():
            continue

        # Look for NAD resources in k8s.cni.cncf.io directory
        nad_dir = ns_dir / "k8s.cni.cncf.io" / "network-attachment-definitions"
        if not nad_dir.exists():
            continue

        for nad_file in nad_dir.glob("*.yaml"):
            try:
                with open(nad_file) as f:
                    for doc in yaml.safe_load_all(f):
                        if doc and doc.get('kind') == 'NetworkAttachmentDefinition':
                            # Parse CNI config
                            cni_config = {}
                            config_str = doc['spec'].get('config', '')
                            if config_str:
                                try:
                                    cni_config = json.loads(config_str)
                                except json.JSONDecodeError:
                                    logger.warning(f"Failed to parse CNI config for {doc['metadata']['name']}")

                            nads.append({
                                'kind': 'NetworkAttachmentDefinition',
                                'name': doc['metadata']['name'],
                                'namespace': doc['metadata']['namespace'],
                                'network_name': doc['metadata'].get('annotations', {}).get('k8s.ovn.org/network-name', ''),
                                'network_id': doc['metadata'].get('annotations', {}).get('k8s.ovn.org/network-id', ''),
                                'cni_type': cni_config.get('type', ''),
                                'cni_subnets': cni_config.get('subnets', ''),
                                'cni_join_subnet': cni_config.get('joinSubnet', ''),
                                'topology': cni_config.get('topology', ''),
                                'role': cni_config.get('role', ''),
                                'labels': doc['metadata'].get('labels', {}),
                                'data': doc
                            })
            except Exception as e:
                logger.warning(f"Failed to parse {nad_file}: {e}")

    logger.info(f"Extracted {len(nads)} NetworkAttachmentDefinitions")
    return nads


def extract_role(spec: dict) -> str:
    """Extract role from UDN spec (handles both layer2 and layer3)."""
    if 'layer3' in spec:
        return spec['layer3'].get('role', '')
    elif 'layer2' in spec:
        return spec['layer2'].get('role', '')
    return ''


def extract_subnets(spec: dict) -> List[str]:
    """Extract subnets from UDN spec (handles both layer2 and layer3)."""
    subnets = []

    if 'layer3' in spec:
        subnet_list = spec['layer3'].get('subnets', [])
        for subnet in subnet_list:
            if isinstance(subnet, dict):
                cidr = subnet.get('cidr', '')
                if cidr:
                    subnets.append(cidr)
            elif isinstance(subnet, str):
                subnets.append(subnet)
    elif 'layer2' in spec:
        subnet_list = spec['layer2'].get('subnets', [])
        for subnet in subnet_list:
            if isinstance(subnet, str):
                subnets.append(subnet)

    return subnets


def main():
    parser = argparse.ArgumentParser(description='Extract UDN resources from must-gather')
    parser.add_argument('--input', type=Path, required=True, help='Must-gather input directory')
    parser.add_argument('--output', type=Path, required=True, help='Output directory')
    parser.add_argument('--sample-id', required=True, help='Sample ID')

    args = parser.parse_args()

    logger.info(f"Extracting UDN resources from {args.input}")

    # Find must-gather root
    must_gather_root = find_must_gather_root(args.input)
    logger.info(f"Using must-gather root: {must_gather_root}")

    # Extract UDN resources
    namespace_udns = extract_namespace_scoped_udns(must_gather_root)
    cluster_udns = extract_cluster_scoped_udns(must_gather_root)
    nads = extract_network_attachment_definitions(must_gather_root)

    # Infer UDNs from NADs if not found directly
    inferred_udns = infer_udns_from_nads(nads)

    # Merge direct and inferred UDNs (avoid duplicates)
    existing_udn_keys = {(u['namespace'], u['name']) for u in namespace_udns}
    for inferred in inferred_udns:
        key = (inferred['namespace'], inferred['name'])
        if key not in existing_udn_keys:
            namespace_udns.append(inferred)
            existing_udn_keys.add(key)

    # Create output directory
    args.output.mkdir(parents=True, exist_ok=True)

    # Save extracted data
    output_data = {
        'sample_id': args.sample_id,
        'namespace_scoped_udns': namespace_udns,
        'cluster_scoped_udns': cluster_udns,
        'network_attachment_definitions': nads,
        'summary': {
            'namespace_udn_count': len(namespace_udns),
            'cluster_udn_count': len(cluster_udns),
            'nad_count': len(nads)
        }
    }

    output_file = args.output / f"{args.sample_id}_udn.json"
    with open(output_file, 'w') as f:
        json.dump(output_data, f, indent=2)

    logger.info(f"Extracted {len(namespace_udns)} namespace-scoped UDNs")
    logger.info(f"Extracted {len(cluster_udns)} cluster-scoped UDNs")
    logger.info(f"Extracted {len(nads)} NetworkAttachmentDefinitions")
    logger.info(f"Output saved to: {output_file}")

    # Print summary for integration layer to parse
    print(f"Extracted {len(namespace_udns) + len(cluster_udns)} UDNs and {len(nads)} NADs")

    return 0


if __name__ == '__main__':
    sys.exit(main())
