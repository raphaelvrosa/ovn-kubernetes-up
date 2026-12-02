#!/usr/bin/env python3
# ABOUT: Extracts Kubernetes resources (Nodes, Pods, Services, Namespaces, policies, egress CRDs)
# ABOUT: from a must-gather and emits Neo4j Cypher statements for them.
"""
Kubernetes Resources Extractor for Runtime Knowledge Graph
============================================================
Extracts Kubernetes resources from must-gather and generates Neo4j Cypher statements.

Extracts:
- Nodes (name, internal IPs, Ready, OVN chassis ID, host masquerade IPs)
- Pods (name, namespace, IP, labels, node, phase, containers)
- Services (name, namespace, type, clusterIP, selector, ports)
- Namespaces (name, labels, annotations)
- NetworkPolicies (name, namespace, podSelector, ingress/egress rules, rule count) and the pods they select
- EgressIPs (name, egressIPs, namespaceSelector, podSelector), their assigned nodes and selected pods
- EgressFirewalls (name, namespace, egress rules)
- EgressServices (name, namespace, sourceIPBy, nodeSelector)
- AdminNetworkPolicies (name, priority, subject, rules)

Generates Neo4j Cypher CREATE statements with relationships.

Usage:
    python3 extract_k8s_resources.py --input /path/to/must-gather --output k8s_resources.cql
"""

import json
import logging
import sys
from pathlib import Path
from typing import Dict, List, Any, Optional
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extractors.cli import run_extractor_cli
from extractors.extract_k8s_cluster import K8sClusterObjectsMixin

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class K8sResourceExtractor(K8sClusterObjectsMixin):
    """Extracts Kubernetes resources and generates Cypher statements."""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.cypher_statements = []
        # Kept while extracting, for the selector links of NetworkPolicies and EgressIPs
        self.namespace_labels: Dict[str, Dict[str, str]] = {}
        self.pods: List[Dict[str, Any]] = []
        self.nodes: Dict[str, list] = {}
        self.stats = {
            'nodes': 0,
            'pods': 0,
            'services': 0,
            'namespaces': 0,
            'networkpolicies': 0,
            'egressips': 0,
            'egressfirewalls': 0,
            'egressservices': 0,
            'adminnetworkpolicies': 0,
            'errors': 0
        }

    def extract_all(self) -> List[str]:
        """Extract all Kubernetes resources and return Cypher statements."""
        logger.info(f"Extracting Kubernetes resources from: {self.must_gather_path}")

        # Extract in order: Namespaces first (referenced by other resources),
        # then Nodes and Pods, which the EgressIP and NetworkPolicy links need
        self.extract_namespaces()
        self.extract_nodes()
        self.extract_pods()
        self.extract_services()
        self.extract_networkpolicies()
        self.extract_egressips()
        self.extract_egressfirewalls()
        self.extract_egressservices()
        self.extract_adminnetworkpolicies()

        logger.info(f"Extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_stats()

        return self.cypher_statements

    def _log_stats(self):
        """Log extraction statistics."""
        logger.info("=" * 60)
        logger.info("Extraction Statistics:")
        for resource_type, count in self.stats.items():
            if resource_type != 'errors' or count > 0:
                logger.info(f"  {resource_type.capitalize()}: {count}")
        logger.info("=" * 60)

    def _find_yaml_files(self, pattern: str) -> List[Path]:
        """Find YAML files matching pattern in must-gather."""
        try:
            files = list(self.must_gather_path.glob(pattern))
            logger.debug(f"Found {len(files)} files matching {pattern}")
            return files
        except Exception as e:
            logger.error(f"Error finding files {pattern}: {e}")
            return []

    def _load_yaml(self, file_path: Path) -> Optional[Dict]:
        """Load and parse YAML file."""
        try:
            with open(file_path, 'r') as f:
                # Handle multiple YAML documents in one file
                docs = list(yaml.safe_load_all(f))
                # Return first non-None document
                for doc in docs:
                    if doc:
                        return doc
                return None
        except Exception as e:
            logger.error(f"Error loading {file_path}: {e}")
            self.stats['errors'] += 1
            return None

    def _escape_string(self, s: str) -> str:
        """Escape string for Cypher (handle quotes, newlines)."""
        if s is None:
            return ""
        return s.replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"').replace("\n", "\\n")

    def _json_string(self, obj: Any) -> str:
        """Convert Python object to JSON string for storage in Neo4j."""
        return json.dumps(obj) if obj else "{}"

    def extract_namespaces(self):
        """Extract Namespace resources."""
        logger.info("Extracting Namespaces...")

        # Find namespace YAML files
        ns_files = self._find_yaml_files("**/namespaces/**/core/namespace.yaml")
        ns_files.extend(self._find_yaml_files("**/namespaces/**/namespaces.yaml"))

        for file_path in ns_files:
            ns_data = self._load_yaml(file_path)
            if not ns_data or ns_data.get('kind') != 'Namespace':
                continue

            metadata = ns_data.get('metadata', {})
            name = metadata.get('name')

            if not name:
                logger.warning(f"Namespace without name in {file_path}")
                continue

            self.namespace_labels[name] = metadata.get('labels', {}) or {}
            labels = self._json_string(metadata.get('labels', {}))
            annotations = self._json_string(metadata.get('annotations', {}))

            cypher = f"""CREATE (ns:Namespace {{
  name: '{self._escape_string(name)}',
  labels: '{self._escape_string(labels)}',
  annotations: '{self._escape_string(annotations)}'
}});"""

            self.cypher_statements.append(cypher)
            self.stats['namespaces'] += 1

    def extract_pods(self):
        """Extract Pod resources."""
        logger.info("Extracting Pods...")

        # Find pod YAML files
        pod_files = self._find_yaml_files("**/namespaces/**/core/pods/*.yaml")
        pod_files.extend(self._find_yaml_files("**/namespaces/**/pods.yaml"))

        for file_path in pod_files:
            pod_data = self._load_yaml(file_path)
            if not pod_data or pod_data.get('kind') != 'Pod':
                continue

            metadata = pod_data.get('metadata', {})
            spec = pod_data.get('spec', {})
            status = pod_data.get('status', {})

            name = metadata.get('name')
            namespace = metadata.get('namespace', 'default')

            if not name:
                logger.warning(f"Pod without name in {file_path}")
                continue

            labels = self._json_string(metadata.get('labels', {}))
            annotations = self._json_string(metadata.get('annotations', {}))

            pod_ip = status.get('podIP', '')
            host_ip = status.get('hostIP', '')
            node_name = spec.get('nodeName', '')
            host_network = bool(spec.get('hostNetwork', False))
            phase = status.get('phase', 'Unknown')
            self.pods.append({'namespace': namespace, 'name': name, 'hostNetwork': host_network,
                              'labels': metadata.get('labels', {}) or {}})

            # Extract container info
            containers = spec.get('containers', [])
            container_names = [c.get('name', '') for c in containers]
            container_images = [c.get('image', '') for c in containers]

            cypher = f"""CREATE (p:Pod {{
  name: '{self._escape_string(name)}',
  namespace: '{self._escape_string(namespace)}',
  podIP: '{self._escape_string(pod_ip)}',
  hostIP: '{self._escape_string(host_ip)}',
  nodeName: '{self._escape_string(node_name)}',
  hostNetwork: {str(host_network).lower()},
  phase: '{self._escape_string(phase)}',
  labels: '{self._escape_string(labels)}',
  annotations: '{self._escape_string(annotations)}',
  containerNames: '{self._escape_string(self._json_string(container_names))}',
  containerImages: '{self._escape_string(self._json_string(container_images))}'
}});"""

            self.cypher_statements.append(cypher)

            # Create relationship to namespace
            relationship = f"""MATCH (p:Pod {{name: '{self._escape_string(name)}', namespace: '{self._escape_string(namespace)}'}})
MATCH (ns:Namespace {{name: '{self._escape_string(namespace)}'}})
CREATE (p)-[:IN_NAMESPACE]->(ns);"""

            self.cypher_statements.append(relationship)

            self.stats['pods'] += 1

    def extract_services(self):
        """Extract Service resources."""
        logger.info("Extracting Services...")

        # Find service YAML files
        svc_files = self._find_yaml_files("**/namespaces/**/core/services/*.yaml")
        svc_files.extend(self._find_yaml_files("**/namespaces/**/services.yaml"))

        for file_path in svc_files:
            svc_data = self._load_yaml(file_path)
            if not svc_data or svc_data.get('kind') != 'Service':
                continue

            metadata = svc_data.get('metadata', {})
            spec = svc_data.get('spec', {})

            name = metadata.get('name')
            namespace = metadata.get('namespace', 'default')

            if not name:
                logger.warning(f"Service without name in {file_path}")
                continue

            svc_type = spec.get('type', 'ClusterIP')
            cluster_ip = spec.get('clusterIP', '')
            selector = self._json_string(spec.get('selector', {}))
            ports = self._json_string(spec.get('ports', []))

            cypher = f"""CREATE (s:Service {{
  name: '{self._escape_string(name)}',
  namespace: '{self._escape_string(namespace)}',
  type: '{self._escape_string(svc_type)}',
  clusterIP: '{self._escape_string(cluster_ip)}',
  selector: '{self._escape_string(selector)}',
  ports: '{self._escape_string(ports)}'
}});"""

            self.cypher_statements.append(cypher)

            # Create relationship to namespace
            relationship = f"""MATCH (s:Service {{name: '{self._escape_string(name)}', namespace: '{self._escape_string(namespace)}'}})
MATCH (ns:Namespace {{name: '{self._escape_string(namespace)}'}})
CREATE (s)-[:IN_NAMESPACE]->(ns);"""

            self.cypher_statements.append(relationship)

            self.stats['services'] += 1

    def extract_networkpolicies(self):
        """Extract NetworkPolicy resources."""
        logger.info("Extracting NetworkPolicies...")

        # Find NetworkPolicy YAML files
        np_files = self._find_yaml_files("**/namespaces/**/networking.k8s.io/networkpolicies/*.yaml")

        for file_path in np_files:
            np_data = self._load_yaml(file_path)
            if not np_data or np_data.get('kind') != 'NetworkPolicy':
                continue

            metadata = np_data.get('metadata', {})
            spec = np_data.get('spec', {})

            name = metadata.get('name')
            namespace = metadata.get('namespace', 'default')

            if not name:
                logger.warning(f"NetworkPolicy without name in {file_path}")
                continue

            pod_selector = self._json_string(spec.get('podSelector', {}))
            policy_types = self._json_string(spec.get('policyTypes', []))
            ingress = self._json_string(spec.get('ingress', []))
            egress = self._json_string(spec.get('egress', []))
            # OVN-Kubernetes builds ACLs for every ingress and egress rule,
            # whatever policyTypes says (createNetworkPolicy).
            rule_count = len(spec.get('ingress') or []) + len(spec.get('egress') or [])

            cypher = f"""CREATE (np:NetworkPolicy {{
  name: '{self._escape_string(name)}',
  namespace: '{self._escape_string(namespace)}',
  podSelector: '{self._escape_string(pod_selector)}',
  policyTypes: '{self._escape_string(policy_types)}',
  ingress: '{self._escape_string(ingress)}',
  egress: '{self._escape_string(egress)}',
  ruleCount: {rule_count}
}});"""

            self.cypher_statements.append(cypher)

            # Create relationship to namespace
            relationship = f"""MATCH (np:NetworkPolicy {{name: '{self._escape_string(name)}', namespace: '{self._escape_string(namespace)}'}})
MATCH (ns:Namespace {{name: '{self._escape_string(namespace)}'}})
CREATE (np)-[:IN_NAMESPACE]->(ns);"""

            self.cypher_statements.append(relationship)

            self.stats['networkpolicies'] += 1

            match_np = (f"MATCH (np:NetworkPolicy {{name: '{self._escape_string(name)}', "
                        f"namespace: '{self._escape_string(namespace)}'}})")
            try:
                pods = self._selected_pods([namespace], spec.get('podSelector', {}))
            except ValueError as e:
                logger.error(f"NetworkPolicy {namespace}/{name}: {e}")
                self.stats['errors'] += 1
                continue
            self.cypher_statements.extend(self._selects_statements(match_np, 'np', pods))

    def extract_egressfirewalls(self):
        """Extract EgressFirewall resources."""
        logger.info("Extracting EgressFirewalls...")

        # Find EgressFirewall YAML files
        ef_files = self._find_yaml_files("**/namespaces/**/k8s.ovn.org/egressfirewalls/*.yaml")

        for file_path in ef_files:
            ef_data = self._load_yaml(file_path)
            if not ef_data or ef_data.get('kind') != 'EgressFirewall':
                continue

            metadata = ef_data.get('metadata', {})
            spec = ef_data.get('spec', {})

            name = metadata.get('name')
            namespace = metadata.get('namespace', 'default')

            if not name:
                logger.warning(f"EgressFirewall without name in {file_path}")
                continue

            egress_rules = self._json_string(spec.get('egress', []))

            cypher = f"""CREATE (ef:EgressFirewall {{
  name: '{self._escape_string(name)}',
  namespace: '{self._escape_string(namespace)}',
  egressRules: '{self._escape_string(egress_rules)}'
}});"""

            self.cypher_statements.append(cypher)

            # Create relationship to namespace
            relationship = f"""MATCH (ef:EgressFirewall {{name: '{self._escape_string(name)}', namespace: '{self._escape_string(namespace)}'}})
MATCH (ns:Namespace {{name: '{self._escape_string(namespace)}'}})
CREATE (ef)-[:IN_NAMESPACE]->(ns);"""

            self.cypher_statements.append(relationship)

            self.stats['egressfirewalls'] += 1

    def extract_egressservices(self):
        """Extract EgressService resources."""
        logger.info("Extracting EgressServices...")

        # Find EgressService YAML files
        es_files = self._find_yaml_files("**/namespaces/**/k8s.ovn.org/egressservices/*.yaml")

        for file_path in es_files:
            es_data = self._load_yaml(file_path)
            if not es_data or es_data.get('kind') != 'EgressService':
                continue

            metadata = es_data.get('metadata', {})
            spec = es_data.get('spec', {})
            status = es_data.get('status', {})

            name = metadata.get('name')
            namespace = metadata.get('namespace', 'default')

            if not name:
                logger.warning(f"EgressService without name in {file_path}")
                continue

            source_ip_by = spec.get('sourceIPBy', 'LoadBalancerIP')
            node_selector = self._json_string(spec.get('nodeSelector', {}))
            host = status.get('host', '')

            cypher = f"""CREATE (es:EgressService {{
  name: '{self._escape_string(name)}',
  namespace: '{self._escape_string(namespace)}',
  sourceIPBy: '{self._escape_string(source_ip_by)}',
  nodeSelector: '{self._escape_string(node_selector)}',
  host: '{self._escape_string(host)}'
}});"""

            self.cypher_statements.append(cypher)

            # Create relationship to namespace
            relationship = f"""MATCH (es:EgressService {{name: '{self._escape_string(name)}', namespace: '{self._escape_string(namespace)}'}})
MATCH (ns:Namespace {{name: '{self._escape_string(namespace)}'}})
CREATE (es)-[:IN_NAMESPACE]->(ns);"""

            self.cypher_statements.append(relationship)

            self.stats['egressservices'] += 1

    def extract_adminnetworkpolicies(self):
        """Extract AdminNetworkPolicy resources."""
        logger.info("Extracting AdminNetworkPolicies...")

        # Find AdminNetworkPolicy YAML files
        anp_files = self._find_yaml_files("**/cluster-scoped-resources/policy.networking.k8s.io/adminnetworkpolicies/*.yaml")

        for file_path in anp_files:
            anp_data = self._load_yaml(file_path)
            if not anp_data or anp_data.get('kind') != 'AdminNetworkPolicy':
                continue

            metadata = anp_data.get('metadata', {})
            spec = anp_data.get('spec', {})

            name = metadata.get('name')

            if not name:
                logger.warning(f"AdminNetworkPolicy without name in {file_path}")
                continue

            priority = spec.get('priority', 0)
            subject = self._json_string(spec.get('subject', {}))
            ingress = self._json_string(spec.get('ingress', []))
            egress = self._json_string(spec.get('egress', []))

            cypher = f"""CREATE (anp:AdminNetworkPolicy {{
  name: '{self._escape_string(name)}',
  priority: {priority},
  subject: '{self._escape_string(subject)}',
  ingress: '{self._escape_string(ingress)}',
  egress: '{self._escape_string(egress)}'
}});"""

            self.cypher_statements.append(cypher)

            self.stats['adminnetworkpolicies'] += 1


def main():
    run_extractor_cli(K8sResourceExtractor,
                      'Extract Kubernetes resources from must-gather for Neo4j knowledge graph',
                      'Kubernetes Resources Extraction')


if __name__ == '__main__':
    main()
