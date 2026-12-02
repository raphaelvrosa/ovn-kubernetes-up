#!/usr/bin/env python3
# ABOUT: Extracts UserDefinedNetwork, ClusterUserDefinedNetwork and NetworkAttachmentDefinition
# ABOUT: resources from a must-gather and emits Neo4j Cypher statements for them.
"""
User Defined Network Extractor
===============================
Reads from the must-gather:
- namespaces/<ns>/k8s.ovn.org/userdefinednetworks.yaml
- namespaces/<ns>/k8s.cni.cncf.io/network-attachment-definitions/*.yaml
- cluster-scoped-resources/k8s.ovn.org/clusteruserdefinednetworks/*.yaml

A UDN missing from the resource files is inferred from the
kubectl last-applied-configuration annotation of a NAD that carries the
k8s.ovn.org/user-defined-network label.

Emits:
- (:UserDefinedNetwork), (:ClusterUserDefinedNetwork), (:NetworkAttachmentDefinition)
- (:UserDefinedNetwork)-[:HAS_NAD]->(:NetworkAttachmentDefinition)   same name and namespace
- (:LogicalSwitch)-[:BELONGS_TO_UDN]->(:NetworkAttachmentDefinition)  switch name contains
  the NAD network name with '-' replaced by '.'

Usage:
    python3 extract_udn.py --input /path/to/must-gather --output udn.cql
"""

import json
import logging
import sys
from pathlib import Path
from typing import Dict, List

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extractors.cli import run_extractor_cli

logger = logging.getLogger(__name__)

UDN_LABEL = 'k8s.ovn.org/user-defined-network'
LAST_APPLIED = 'kubectl.kubernetes.io/last-applied-configuration'

# Relationship statements; they start with MATCH so the loader runs them after the nodes.
UDN_RELATIONSHIPS = [
    """// Link UserDefinedNetwork to the NAD with the same name and namespace
MATCH (udn:UserDefinedNetwork), (nad:NetworkAttachmentDefinition)
WHERE udn.name = nad.name AND udn.namespace = nad.namespace
MERGE (udn)-[:HAS_NAD]->(nad);""",
    """// Link OVN logical switches to the NAD of their network.
// NAD network names use dashes (blue_blue-network); switch names use dots
// (blue_blue.network_ovn_layer3_switch), so dashes are replaced before matching.
MATCH (ls:LogicalSwitch), (nad:NetworkAttachmentDefinition)
WHERE nad.network_name <> ''
  AND ls.name CONTAINS replace(nad.network_name, '-', '.')
MERGE (ls)-[:BELONGS_TO_UDN]->(nad);""",
]


def extract_role(spec: dict) -> str:
    """Return the role from a UDN network spec (layer3 or layer2 section)."""
    if 'layer3' in spec:
        return spec['layer3'].get('role', '')
    if 'layer2' in spec:
        return spec['layer2'].get('role', '')
    return ''


def extract_subnets(spec: dict) -> List[str]:
    """Return the subnet CIDRs from a UDN network spec (layer3 or layer2 section)."""
    subnets = []
    if 'layer3' in spec:
        # Layer3 subnets are objects with a cidr field (or plain strings)
        for subnet in spec['layer3'].get('subnets', []):
            if isinstance(subnet, dict) and subnet.get('cidr'):
                subnets.append(subnet['cidr'])
            elif isinstance(subnet, str):
                subnets.append(subnet)
    elif 'layer2' in spec:
        for subnet in spec['layer2'].get('subnets', []):
            if isinstance(subnet, str):
                subnets.append(subnet)
    return subnets


def _escape(value) -> str:
    """Escape a value for a single-quoted Cypher string literal."""
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")


def _cypher_list(values: List[str]) -> str:
    """Render a list of strings as a Cypher list literal."""
    return '[' + ', '.join(f"'{_escape(v)}'" for v in values) + ']'


def _vni(vrf) -> str:
    """Return the VNI of an EVPN MAC-VRF or IP-VRF as a Cypher integer, or null when it is absent."""
    if not vrf or vrf.get('vni') is None:
        return 'null'
    return str(int(vrf['vni']))


class UDNExtractor:
    """Extracts UDN-related resources and generates Cypher statements."""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.stats = {'udns': 0, 'cluster_udns': 0, 'nads': 0, 'errors': 0}

    def extract_all(self) -> List[str]:
        """Extract all UDN resources and return Cypher statements."""
        nads = self._extract_nads()
        udns = self._extract_namespace_udns()

        # Add UDNs known only from NAD annotations, keeping one per (namespace, name)
        known = {(u['namespace'], u['name']) for u in udns}
        for inferred in self._infer_udns_from_nads(nads):
            key = (inferred['namespace'], inferred['name'])
            if key not in known:
                udns.append(inferred)
                known.add(key)

        cudns = self._extract_cluster_udns()

        statements = [self._udn_statement(u) for u in udns]
        statements += [self._cudn_statement(c) for c in cudns]
        statements += [self._nad_statement(n) for n in nads]
        if nads:
            statements += UDN_RELATIONSHIPS

        self.stats['udns'] = len(udns)
        self.stats['cluster_udns'] = len(cudns)
        self.stats['nads'] = len(nads)
        logger.info(f"UDN extraction: {len(udns)} UDNs, {len(cudns)} cluster UDNs, {len(nads)} NADs")
        return statements

    def _load_documents(self, path: Path) -> List[dict]:
        """Load all YAML documents of a file; count and log parse errors."""
        try:
            with open(path) as f:
                return [doc for doc in yaml.safe_load_all(f) if isinstance(doc, dict)]
        except Exception as e:
            logger.warning(f"Failed to parse {path}: {e}")
            self.stats['errors'] += 1
            return []

    def _extract_namespace_udns(self) -> List[Dict]:
        udns = []
        for path in sorted(self.must_gather_path.glob("namespaces/*/k8s.ovn.org/userdefinednetworks.yaml")):
            for doc in self._load_documents(path):
                if doc.get('kind') == 'UserDefinedNetwork':
                    udns.append(self._udn_from_doc(doc))
        return udns

    def _udn_from_doc(self, doc: dict) -> Dict:
        metadata, spec = doc['metadata'], doc.get('spec', {})
        return {
            'name': metadata['name'],
            'namespace': metadata['namespace'],
            'topology': spec.get('topology', ''),
            'role': extract_role(spec),
            'subnets': extract_subnets(spec),
            'labels': metadata.get('labels', {}),
        }

    def _infer_udns_from_nads(self, nads: List[Dict]) -> List[Dict]:
        """Rebuild UDNs from the last-applied annotation of NADs created for a UDN."""
        udns = []
        for nad in nads:
            if UDN_LABEL not in nad['labels']:
                continue
            last_applied = nad['annotations'].get(LAST_APPLIED, '')
            if not last_applied:
                continue
            try:
                config = json.loads(last_applied)
                if config.get('kind') == 'UserDefinedNetwork':
                    udns.append(self._udn_from_doc(config))
            except (json.JSONDecodeError, KeyError) as e:
                logger.debug(f"Could not parse UDN config from NAD {nad['name']}: {e}")
        return udns

    def _extract_cluster_udns(self) -> List[Dict]:
        cudns = []
        pattern = "cluster-scoped-resources/k8s.ovn.org/clusteruserdefinednetworks/*.yaml"
        for path in sorted(self.must_gather_path.glob(pattern)):
            for doc in self._load_documents(path):
                if doc.get('kind') != 'ClusterUserDefinedNetwork':
                    continue
                spec = doc.get('spec', {})
                network = spec.get('network', {})
                cudns.append({
                    'name': doc['metadata']['name'],
                    'topology': network.get('topology', ''),
                    'role': extract_role(network),
                    'subnets': extract_subnets(network),
                    'namespace_selector': spec.get('namespaceSelector', {}),
                    'labels': doc['metadata'].get('labels', {}),
                    'transport': network.get('transport', ''),
                    'evpn': network.get('evpn', {}) or {},
                })
        return cudns

    def _extract_nads(self) -> List[Dict]:
        nads = []
        pattern = "namespaces/*/k8s.cni.cncf.io/network-attachment-definitions/*.yaml"
        for path in sorted(self.must_gather_path.glob(pattern)):
            for doc in self._load_documents(path):
                if doc.get('kind') != 'NetworkAttachmentDefinition':
                    continue
                metadata = doc['metadata']
                annotations = metadata.get('annotations', {})
                cni_config = {}
                config_str = doc.get('spec', {}).get('config', '')
                if config_str:
                    try:
                        cni_config = json.loads(config_str)
                    except json.JSONDecodeError:
                        logger.warning(f"Failed to parse CNI config for {metadata['name']}")
                nads.append({
                    'name': metadata['name'],
                    'namespace': metadata['namespace'],
                    'network_name': annotations.get('k8s.ovn.org/network-name', ''),
                    'network_id': annotations.get('k8s.ovn.org/network-id', ''),
                    'cni_type': cni_config.get('type', ''),
                    'cni_subnets': cni_config.get('subnets', ''),
                    'cni_join_subnet': cni_config.get('joinSubnet', ''),
                    'topology': cni_config.get('topology', ''),
                    'role': cni_config.get('role', ''),
                    'transport': cni_config.get('transport', ''),
                    'evpn': cni_config.get('evpn', {}) or {},
                    'labels': metadata.get('labels', {}),
                    'annotations': annotations,
                })
        return nads

    def _udn_statement(self, udn: Dict) -> str:
        return f"""CREATE (udn:UserDefinedNetwork {{
  name: '{_escape(udn['name'])}',
  namespace: '{_escape(udn['namespace'])}',
  topology: '{_escape(udn['topology'])}',
  role: '{_escape(udn['role'])}',
  subnets: {_cypher_list(udn['subnets'])},
  labels: '{_escape(json.dumps(udn['labels']))}'
}});"""

    def _cudn_statement(self, cudn: Dict) -> str:
        evpn = cudn['evpn']
        return f"""CREATE (cudn:ClusterUserDefinedNetwork {{
  name: '{_escape(cudn['name'])}',
  topology: '{_escape(cudn['topology'])}',
  role: '{_escape(cudn['role'])}',
  subnets: {_cypher_list(cudn['subnets'])},
  namespace_selector: '{_escape(json.dumps(cudn['namespace_selector']))}',
  labels: '{_escape(json.dumps(cudn['labels']))}',
  transport: '{_escape(cudn['transport'])}',
  evpn_vtep: '{_escape(evpn.get('vtep', ''))}',
  mac_vrf_vni: {_vni(evpn.get('macVRF'))},
  mac_vrf_route_target: '{_escape((evpn.get('macVRF') or {}).get('routeTarget', ''))}',
  ip_vrf_vni: {_vni(evpn.get('ipVRF'))},
  ip_vrf_route_target: '{_escape((evpn.get('ipVRF') or {}).get('routeTarget', ''))}'
}});"""

    def _nad_statement(self, nad: Dict) -> str:
        evpn = json.dumps(nad['evpn'], sort_keys=True) if nad['evpn'] else ''
        return f"""CREATE (nad:NetworkAttachmentDefinition {{
  name: '{_escape(nad['name'])}',
  namespace: '{_escape(nad['namespace'])}',
  network_name: '{_escape(nad['network_name'])}',
  network_id: '{_escape(nad['network_id'])}',
  cni_type: '{_escape(nad['cni_type'])}',
  cni_subnets: '{_escape(nad['cni_subnets'])}',
  cni_join_subnet: '{_escape(nad['cni_join_subnet'])}',
  topology: '{_escape(nad['topology'])}',
  role: '{_escape(nad['role'])}',
  transport: '{_escape(nad['transport'])}',
  evpn: '{_escape(evpn)}',
  labels: '{_escape(json.dumps(nad['labels']))}'
}});"""


if __name__ == '__main__':
    run_extractor_cli(UDNExtractor, 'Extract User Defined Network resources from must-gather',
                      'User Defined Network Extraction')
