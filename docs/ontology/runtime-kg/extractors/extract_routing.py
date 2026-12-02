#!/usr/bin/env python3
# ABOUT: Extracts RouteAdvertisements, frr-k8s FRRConfiguration/FRRNodeState/BGPSessionState and VTEP
# ABOUT: objects from a must-gather, with their links to nodes, NADs and ClusterUserDefinedNetworks.
"""
Route advertisement and EVPN extractor
======================================
Reads from the must-gather:
- cluster-scoped-resources/k8s.ovn.org/routeadvertisements/*.yaml
- cluster-scoped-resources/k8s.ovn.org/vteps/*.yaml
- cluster-scoped-resources/frrk8s.metallb.io/frrnodestates/*.yaml
- namespaces/<ns>/frrk8s.metallb.io/frrconfigurations/*.yaml
- namespaces/<ns>/frrk8s.metallb.io/bgpsessionstates/*.yaml
- node k8s.ovn.org/vteps and NAD k8s.ovn.org/route-advertisements annotations
- the evpn.vtep field of ClusterUserDefinedNetworks

Emits:
- (:RouteAdvertisements), (:FRRConfiguration), (:FRRNodeState), (:BGPSessionState), (:VTEP)
- (:RouteAdvertisements)-[:PRODUCES]->(:FRRConfiguration)       generated for it
- (:FRRConfiguration)-[:DERIVED_FROM]->(:FRRConfiguration)      the selected source it copies
- (:FRRConfiguration)-[:CONFIGURES]->(:Node)                    the node it was generated for
- (:Node)-[:HAS_FRR_STATE]->(:FRRNodeState)                     same name
- (:BGPSessionState)-[:SESSION_ON]->(:Node)
- (:RouteAdvertisements)-[:ADVERTISES]->(:NetworkAttachmentDefinition)
- (:Node)-[:HAS_VTEP_ADDRESS {ips}]->(:VTEP)
- (:ClusterUserDefinedNetwork)-[:USES_VTEP]->(:VTEP)

Usage:
    python3 extract_routing.py --input /path/to/must-gather --output routing.cql
"""

import json
import logging
import sys
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extractors.cli import run_extractor_cli
from extractors.extract_udn import _cypher_list, _escape

logger = logging.getLogger(__name__)

# Keys written by the cluster-manager RouteAdvertisements controller
# (go-controller/pkg/types/const.go). On a generated FRRConfiguration the label
# names the RouteAdvertisements and the annotation is <ra>/<source>/<node>; on a
# NAD the annotation is a JSON list of RouteAdvertisements names.
RA_KEY = "k8s.ovn.org/route-advertisements"
# Node annotation {"<vtep>": {"ips": [...]}} (go-controller/pkg/util/vtep_node_annotations.go)
VTEPS_ANNOTATION = "k8s.ovn.org/vteps"

FRR_GROUP = "frrk8s.metallb.io"

FRR_LINKS = [
    """MATCH (ra:RouteAdvertisements), (f:FRRConfiguration)
WHERE f.routeAdvertisements = ra.name
CREATE (ra)-[:PRODUCES]->(f);""",
    """MATCH (f:FRRConfiguration), (src:FRRConfiguration)
WHERE f.source <> '' AND src.namespace = f.namespace AND src.name = f.source
CREATE (f)-[:DERIVED_FROM]->(src);""",
    """MATCH (f:FRRConfiguration), (n:Node)
WHERE f.node <> '' AND n.name = f.node
CREATE (f)-[:CONFIGURES]->(n);""",
    """MATCH (n:Node), (s:FRRNodeState)
WHERE s.name = n.name
CREATE (n)-[:HAS_FRR_STATE]->(s);""",
    """MATCH (s:BGPSessionState), (n:Node)
WHERE n.name = s.node
CREATE (s)-[:SESSION_ON]->(n);""",
    """MATCH (cudn:ClusterUserDefinedNetwork), (v:VTEP)
WHERE cudn.evpn_vtep = v.name
CREATE (cudn)-[:USES_VTEP]->(v);""",
]


def _condition(status: Dict, kind: str) -> Dict:
    """Return the condition of the given type, or an empty dict."""
    for condition in (status or {}).get('conditions', []) or []:
        if condition.get('type') == kind:
            return condition
    return {}


def _is_true(condition: Dict) -> str:
    return str(condition.get('status') == 'True').lower()


class RoutingExtractor:
    """Extracts route advertisement, frr-k8s and VTEP objects and generates Cypher statements."""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.stats = {'route_advertisements': 0, 'frr_configurations': 0, 'frr_node_states': 0,
                      'bgp_session_states': 0, 'vteps': 0, 'errors': 0}

    def extract_all(self) -> List[str]:
        """Extract all objects and return Cypher statements; links only when objects were found."""
        statements: List[str] = []
        statements += [self._ra_statement(doc) for _, doc in self._docs(
            "cluster-scoped-resources/k8s.ovn.org/routeadvertisements/*.yaml", 'RouteAdvertisements')]
        statements += [self._frr_configuration_statement(doc) for _, doc in self._docs(
            f"namespaces/*/{FRR_GROUP}/frrconfigurations/*.yaml", 'FRRConfiguration')]
        statements += [self._frr_node_state_statement(doc) for _, doc in self._docs(
            f"cluster-scoped-resources/{FRR_GROUP}/frrnodestates/*.yaml", 'FRRNodeState')]
        statements += [self._bgp_session_statement(doc) for _, doc in self._docs(
            f"namespaces/*/{FRR_GROUP}/bgpsessionstates/*.yaml", 'BGPSessionState')]
        statements += [self._vtep_statement(doc) for _, doc in self._docs(
            "cluster-scoped-resources/k8s.ovn.org/vteps/*.yaml", 'VTEP')]
        if statements:
            statements += FRR_LINKS
        statements += self._advertises_statements()
        statements += self._vtep_address_statements()
        return statements

    def _docs(self, pattern: str, kind: str) -> Iterator[Tuple[Path, Dict]]:
        """Yield (path, document) for every YAML document of the given kind."""
        for path in sorted(self.must_gather_path.glob(pattern)):
            try:
                documents = list(yaml.safe_load_all(path.read_text(encoding='utf-8')))
            except yaml.YAMLError as e:
                logger.warning(f"Failed to parse {path}: {e}")
                self.stats['errors'] += 1
                continue
            for doc in documents:
                if isinstance(doc, dict) and doc.get('kind') == kind:
                    yield path, doc

    def _ra_statement(self, doc: Dict) -> str:
        spec, status = doc.get('spec', {}) or {}, doc.get('status', {}) or {}
        accepted, degraded = _condition(status, 'Accepted'), _condition(status, 'Degraded')
        self.stats['route_advertisements'] += 1
        return f"""CREATE (ra:RouteAdvertisements {{
  name: '{_escape(doc['metadata']['name'])}',
  targetVRF: '{_escape(spec.get('targetVRF', ''))}',
  advertisements: {_cypher_list(spec.get('advertisements', []) or [])},
  networkSelectors: '{_escape(json.dumps(spec.get('networkSelectors', []), sort_keys=True))}',
  nodeSelector: '{_escape(json.dumps(spec.get('nodeSelector', {}), sort_keys=True))}',
  frrConfigurationSelector: '{_escape(json.dumps(spec.get('frrConfigurationSelector', {}), sort_keys=True))}',
  status: '{_escape(status.get('status', ''))}',
  accepted: {_is_true(accepted)},
  acceptedReason: '{_escape(accepted.get('reason', ''))}',
  acceptedMessage: '{_escape(accepted.get('message', ''))}',
  degraded: {_is_true(degraded)},
  degradedReason: '{_escape(degraded.get('reason', ''))}',
  degradedMessage: '{_escape(degraded.get('message', ''))}'
}});"""

    def _frr_configuration_statement(self, doc: Dict) -> str:
        """A generated configuration names its RouteAdvertisements, source and node; a source names none."""
        metadata, spec = doc['metadata'], doc.get('spec', {}) or {}
        origin = (metadata.get('annotations', {}) or {}).get(RA_KEY, '')
        ra_name, source, node = (origin.split('/', 2) + ['', '', ''])[:3] if origin else ('', '', '')
        self.stats['frr_configurations'] += 1
        return f"""CREATE (f:FRRConfiguration {{
  namespace: '{_escape(metadata['namespace'])}',
  name: '{_escape(metadata['name'])}',
  routeAdvertisements: '{_escape(ra_name)}',
  source: '{_escape(source)}',
  node: '{_escape(node)}',
  labels: '{_escape(json.dumps(metadata.get('labels', {}) or {}, sort_keys=True))}',
  routers: '{_escape(json.dumps((spec.get('bgp', {}) or {}).get('routers', []), sort_keys=True))}',
  rawConfig: '{_escape((spec.get('raw', {}) or {}).get('rawConfig', ''))}'
}});"""

    def _frr_node_state_statement(self, doc: Dict) -> str:
        status = doc.get('status', {}) or {}
        self.stats['frr_node_states'] += 1
        return f"""CREATE (s:FRRNodeState {{
  name: '{_escape(doc['metadata']['name'])}',
  runningConfig: '{_escape(status.get('runningConfig', ''))}',
  lastConversionResult: '{_escape(status.get('lastConversionResult', ''))}',
  lastReloadResult: '{_escape(status.get('lastReloadResult', ''))}'
}});"""

    def _bgp_session_statement(self, doc: Dict) -> str:
        metadata, status = doc['metadata'], doc.get('status', {}) or {}
        self.stats['bgp_session_states'] += 1
        return f"""CREATE (s:BGPSessionState {{
  namespace: '{_escape(metadata['namespace'])}',
  name: '{_escape(metadata['name'])}',
  node: '{_escape(status.get('node', ''))}',
  peer: '{_escape(status.get('peer', ''))}',
  vrf: '{_escape(status.get('vrf', ''))}',
  bgpStatus: '{_escape(status.get('bgpStatus', ''))}',
  bfdStatus: '{_escape(status.get('bfdStatus', ''))}'
}});"""

    def _vtep_statement(self, doc: Dict) -> str:
        spec = doc.get('spec', {}) or {}
        accepted = _condition(doc.get('status', {}), 'Accepted')
        self.stats['vteps'] += 1
        return f"""CREATE (v:VTEP {{
  name: '{_escape(doc['metadata']['name'])}',
  cidrs: {_cypher_list(spec.get('cidrs', []) or [])},
  mode: '{_escape(spec.get('mode', ''))}',
  accepted: {_is_true(accepted)},
  acceptedReason: '{_escape(accepted.get('reason', ''))}',
  acceptedMessage: '{_escape(accepted.get('message', ''))}'
}});"""

    def _json_annotation(self, doc: Dict, key: str, path: Path):
        """Return the parsed JSON annotation, None when absent; count an error when malformed."""
        value = (doc['metadata'].get('annotations', {}) or {}).get(key)
        if value is None:
            return None
        try:
            return json.loads(value)
        except json.JSONDecodeError as e:
            logger.error(f"{path}: annotation {key} is not JSON: {e}")
            self.stats['errors'] += 1
            return None

    def _advertises_statements(self) -> List[str]:
        statements = []
        pattern = "namespaces/*/k8s.cni.cncf.io/network-attachment-definitions/*.yaml"
        for path, nad in self._docs(pattern, 'NetworkAttachmentDefinition'):
            for ra_name in self._json_annotation(nad, RA_KEY, path) or []:
                statements.append(f"""MATCH (ra:RouteAdvertisements {{name: '{_escape(ra_name)}'}})
MATCH (nad:NetworkAttachmentDefinition {{namespace: '{_escape(nad['metadata']['namespace'])}', name: '{_escape(nad['metadata']['name'])}'}})
CREATE (ra)-[:ADVERTISES]->(nad);""")
        return statements

    def _vtep_address_statements(self) -> List[str]:
        statements = []
        for path, node in self._docs("cluster-scoped-resources/core/nodes/*.yaml", 'Node'):
            for vtep, entry in sorted((self._json_annotation(node, VTEPS_ANNOTATION, path) or {}).items()):
                statements.append(f"""MATCH (n:Node {{name: '{_escape(node['metadata']['name'])}'}})
MATCH (v:VTEP {{name: '{_escape(vtep)}'}})
CREATE (n)-[:HAS_VTEP_ADDRESS {{ips: {_cypher_list((entry or {}).get('ips', []) or [])}}}]->(v);""")
        return statements


if __name__ == '__main__':
    run_extractor_cli(RoutingExtractor, 'Extract route advertisement and EVPN resources from must-gather',
                      'Route Advertisement and EVPN Extraction')
