# ABOUT: Node and EgressIP extraction for the Kubernetes extractor, plus the SELECTS links from
# ABOUT: EgressIPs and NetworkPolicies to pods and the ASSIGNED_TO link from EgressIPs to Nodes.

import logging
from typing import Dict, Iterable, List

from extractors.k8s_selectors import (MASQUERADE_SUBNET_ANNOTATION, PRIMARY_IFADDR_ANNOTATION, host_masquerade_ips,
                                      normalize_ip, on_networks, primary_networks, selector_matches)

logger = logging.getLogger(__name__)

CHASSIS_ID_ANNOTATION = "k8s.ovn.org/node-chassis-id"
# Node label that makes a node eligible for EgressIP assignment when an EgressIP has no
# egressNodeSelector (go-controller/pkg/clustermanager/egressip_controller.go).
EGRESS_ASSIGNABLE_LABEL = "k8s.ovn.org/egress-assignable"
# Packet mark cluster manager allocates to an EgressIP; OVN and the node use it for
# user defined networks (go-controller/pkg/util/egressip_annotation.go).
EGRESSIP_MARK_ANNOTATION = "k8s.ovn.org/egressip-mark"


class K8sClusterObjectsMixin:
    """Node and EgressIP extraction for K8sResourceExtractor.

    The host class provides the YAML helpers, cypher_statements and stats, and
    fills namespace_labels (name -> labels) and pods (namespace, name, labels,
    hostNetwork) before extract_networkpolicies and extract_egressips run, and
    nodes (name -> primary interface subnets) in extract_nodes.
    """

    def _cypher_list(self, values: Iterable[str]) -> str:
        """Render strings as a Cypher list literal."""
        return '[' + ', '.join(f"'{self._escape_string(v)}'" for v in values) + ']'

    def extract_nodes(self):
        """Extract Node resources: name, internal IPs, readiness and OVN annotations."""
        logger.info("Extracting Nodes...")

        for file_path in self._find_yaml_files("**/cluster-scoped-resources/core/nodes/*.yaml"):
            node = self._load_yaml(file_path)
            if not node or node.get('kind') != 'Node':
                continue

            metadata = node.get('metadata', {})
            status = node.get('status', {})
            name = metadata.get('name')
            if not name:
                logger.warning(f"Node without name in {file_path}")
                continue

            annotations = metadata.get('annotations', {}) or {}
            labels = metadata.get('labels', {}) or {}
            internal_ips = [normalize_ip(a.get('address', '')) for a in status.get('addresses', [])
                            if a.get('type') == 'InternalIP']
            ready = any(c.get('type') == 'Ready' and c.get('status') == 'True'
                        for c in status.get('conditions', []))
            masquerade_ips = host_masquerade_ips(annotations.get(MASQUERADE_SUBNET_ANNOTATION, ''))
            self.nodes[name] = primary_networks(annotations.get(PRIMARY_IFADDR_ANNOTATION, ''))

            cypher = f"""CREATE (n:Node {{
  name: '{self._escape_string(name)}',
  internalIPs: {self._cypher_list(internal_ips)},
  ready: {str(ready).lower()},
  chassisID: '{self._escape_string(annotations.get(CHASSIS_ID_ANNOTATION, ''))}',
  hostMasqueradeIPs: {self._cypher_list(masquerade_ips)},
  egressAssignable: {str(EGRESS_ASSIGNABLE_LABEL in labels).lower()},
  labels: '{self._escape_string(self._json_string(labels))}'
}});"""

            self.cypher_statements.append(cypher)
            self.stats['nodes'] += 1

    def _selected_pods(self, namespaces: List[str], pod_selector: Dict) -> List[Dict]:
        """Return the pod-network pods in namespaces whose labels match pod_selector.

        Host-network pods are left out: they have no OVN port or address, so
        neither EgressIP nor NetworkPolicy changes OVN for them.
        """
        return [pod for pod in self.pods
                if pod['namespace'] in namespaces and not pod['hostNetwork']
                and selector_matches(pod_selector, pod['labels'])]

    def _selects_statements(self, match_owner: str, alias: str, pods: List[Dict]) -> List[str]:
        """Return one (owner)-[:SELECTS]->(pod) statement per pod; match_owner binds alias."""
        return [f"""{match_owner}
MATCH (p:Pod {{namespace: '{self._escape_string(pod['namespace'])}', name: '{self._escape_string(pod['name'])}'}})
CREATE ({alias})-[:SELECTS]->(p);""" for pod in pods]

    def extract_egressips(self):
        """Extract EgressIP resources, the nodes their status assigns and the pods they select."""
        logger.info("Extracting EgressIPs...")

        # Find EgressIP YAML files
        eip_files = self._find_yaml_files("**/cluster-scoped-resources/k8s.ovn.org/egressips/*.yaml")

        for file_path in eip_files:
            eip_data = self._load_yaml(file_path)
            if not eip_data or eip_data.get('kind') != 'EgressIP':
                continue

            metadata = eip_data.get('metadata', {})
            spec = eip_data.get('spec', {})
            status = eip_data.get('status', {})

            name = metadata.get('name')

            if not name:
                logger.warning(f"EgressIP without name in {file_path}")
                continue

            egress_ips = [normalize_ip(ip) for ip in spec.get('egressIPs', [])]
            namespace_selector = spec.get('namespaceSelector', {})
            pod_selector = spec.get('podSelector', {})
            items = status.get('items', []) or []

            cypher = f"""CREATE (eip:EgressIP {{
  name: '{self._escape_string(name)}',
  egressIPs: {self._cypher_list(egress_ips)},
  namespaceSelector: '{self._escape_string(self._json_string(namespace_selector))}',
  podSelector: '{self._escape_string(self._json_string(pod_selector))}',
  statusItems: '{self._escape_string(self._json_string(items))}',
  mark: '{self._escape_string((metadata.get('annotations', {}) or {}).get(EGRESSIP_MARK_ANNOTATION, ''))}'
}});"""

            self.cypher_statements.append(cypher)
            self.stats['egressips'] += 1

            match_eip = f"MATCH (eip:EgressIP {{name: '{self._escape_string(name)}'}})"
            for item in items:
                self._assign_statement(match_eip, item)

            try:
                namespaces = [ns for ns, labels in self.namespace_labels.items()
                              if selector_matches(namespace_selector, labels)]
                pods = self._selected_pods(namespaces, pod_selector)
            except ValueError as e:
                logger.error(f"EgressIP {name}: {e}")
                self.stats['errors'] += 1
                continue
            self.cypher_statements.extend(self._selects_statements(match_eip, 'eip', pods))

    def _assign_statement(self, match_eip: str, item: Dict):
        """Link an EgressIP to the node one status item assigns an address to.

        onPrimaryNetwork tells whether the address is in the node's primary
        interface subnet (util.IsOVNNetwork): only then does OVN-Kubernetes put
        an SNAT for the default network on the node's gateway router. The
        cloud egress IP configuration annotation is not read. A status item
        naming a node the must-gather does not hold yields no link.
        """
        node = item.get('node', '')
        if node not in self.nodes:
            logger.warning(f"EgressIP status names node {node!r}, which is not in the must-gather")
            return
        egress_ip = normalize_ip(item.get('egressIP', ''))
        on_primary = on_networks(egress_ip, self.nodes[node])
        self.cypher_statements.append(f"""{match_eip}
MATCH (n:Node {{name: '{self._escape_string(node)}'}})
CREATE (eip)-[:ASSIGNED_TO {{egressIP: '{self._escape_string(egress_ip)}', onPrimaryNetwork: {str(on_primary).lower()}}}]->(n);""")
