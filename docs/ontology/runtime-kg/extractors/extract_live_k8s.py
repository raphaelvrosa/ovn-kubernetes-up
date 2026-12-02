#!/usr/bin/env python3
# ABOUT: Reference only: extracts Kubernetes resources from a live cluster via kubectl into RDF
# ABOUT: (Turtle), inferring managing controllers; to be ported onto the must-gather pipeline.
"""
Live Kubernetes Resource Extractor to RDF
==========================================
Extracts Kubernetes resources from live cluster using kubectl and generates RDF triples.

Usage:
    python3 extract_live_k8s.py --output k8s-runtime.ttl [--namespace default]
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

# Add parent directory to path for controller_inference import
sys.path.insert(0, str(Path(__file__).parent.parent))
from controller_inference import ControllerInference

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
# Base for instance IRIs only (pods, switches, ...); classes and properties are ovnk: terms.
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime#")
K8S = Namespace("http://kubernetes.io/")

class LiveK8sExtractor:
    """Extracts Kubernetes resources from live cluster to RDF."""

    def __init__(self, namespace: Optional[str] = None):
        self.namespace = namespace
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('k8s', K8S)
        self.stats = {
            'pods': 0,
            'services': 0,
            'namespaces': 0,
            'networkpolicies': 0,
            'egressips': 0,
            'egressservices': 0,
            'nodes': 0,
            'errors': 0
        }

    def kubectl_get(self, resource_type: str, namespace: Optional[str] = None) -> List[Dict]:
        """Execute kubectl get and return JSON."""
        try:
            cmd = ['kubectl', 'get', resource_type, '-o', 'json']
            if namespace:
                cmd.extend(['-n', namespace])
            else:
                cmd.append('--all-namespaces')

            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                print(f"Warning: Failed to get {resource_type}: {result.stderr}", file=sys.stderr)
                return []

            data = json.loads(result.stdout)
            return data.get('items', [])
        except Exception as e:
            print(f"Error getting {resource_type}: {e}", file=sys.stderr)
            self.stats['errors'] += 1
            return []

    def safe_get(self, obj: Dict, path: str, default: Any = None) -> Any:
        """Safely get nested dict value."""
        keys = path.split('.')
        current = obj
        for key in keys:
            if isinstance(current, dict):
                current = current.get(key)
                if current is None:
                    return default
            else:
                return default
        return current if current is not None else default

    def extract_namespaces(self):
        """Extract Namespace resources."""
        print("Extracting Namespaces...")
        namespaces = self.kubectl_get('namespaces')

        for ns in namespaces:
            name = ns['metadata']['name']
            ns_uri = RUNTIME[f"namespace/{name}"]

            self.graph.add((ns_uri, RDF.type, OVNK.Namespace))
            self.graph.add((ns_uri, RDFS.label, Literal(name)))
            self.graph.add((ns_uri, OVNK.name, Literal(name)))

            # Add labels
            labels = self.safe_get(ns, 'metadata.labels', {})
            for key, value in labels.items():
                self.graph.add((ns_uri, OVNK.hasLabel, Literal(f"{key}={value}")))

            # Add annotations
            annotations = self.safe_get(ns, 'metadata.annotations', {})
            for key, value in annotations.items():
                if 'k8s.ovn.org' in key or 'ovn' in key:
                    self.graph.add((ns_uri, OVNK.hasAnnotation, Literal(f"{key}={value}")))

            # Add status
            phase = self.safe_get(ns, 'status.phase', 'Unknown')
            self.graph.add((ns_uri, OVNK.phase, Literal(phase)))

            self.stats['namespaces'] += 1

        print(f"  Extracted {self.stats['namespaces']} namespaces")

    def extract_nodes(self):
        """Extract Node resources."""
        print("Extracting Nodes...")
        nodes = self.kubectl_get('nodes')

        for node in nodes:
            name = node['metadata']['name']
            node_uri = RUNTIME[f"node/{name}"]

            self.graph.add((node_uri, RDF.type, OVNK.Node))
            self.graph.add((node_uri, RDFS.label, Literal(name)))
            self.graph.add((node_uri, OVNK.name, Literal(name)))

            # Add IPs
            addresses = self.safe_get(node, 'status.addresses', [])
            for addr in addresses:
                if addr['type'] == 'InternalIP':
                    self.graph.add((node_uri, OVNK.internalIP, Literal(addr['address'])))
                elif addr['type'] == 'Hostname':
                    self.graph.add((node_uri, OVNK.hostname, Literal(addr['address'])))

            # Add conditions
            conditions = self.safe_get(node, 'status.conditions', [])
            for condition in conditions:
                if condition['type'] == 'Ready':
                    self.graph.add((node_uri, OVNK.ready, Literal(condition['status'] == 'True', datatype=XSD.boolean)))

            # Add labels
            labels = self.safe_get(node, 'metadata.labels', {})
            for key, value in labels.items():
                self.graph.add((node_uri, OVNK.hasLabel, Literal(f"{key}={value}")))

            self.stats['nodes'] += 1

        print(f"  Extracted {self.stats['nodes']} nodes")

    def extract_pods(self):
        """Extract Pod resources."""
        print("Extracting Pods...")
        pods = self.kubectl_get('pods', self.namespace)

        for pod in pods:
            name = pod['metadata']['name']
            ns = pod['metadata']['namespace']
            pod_uri = RUNTIME[f"pod/{ns}/{name}"]

            self.graph.add((pod_uri, RDF.type, OVNK.Pod))
            self.graph.add((pod_uri, RDFS.label, Literal(f"{ns}/{name}")))
            self.graph.add((pod_uri, OVNK.name, Literal(name)))
            self.graph.add((pod_uri, OVNK.namespace, Literal(ns)))

            # Link to namespace
            ns_uri = RUNTIME[f"namespace/{ns}"]
            self.graph.add((pod_uri, OVNK.inNamespace, ns_uri))

            # Add pod IP
            pod_ip = self.safe_get(pod, 'status.podIP')
            if pod_ip:
                self.graph.add((pod_uri, OVNK.podIP, Literal(pod_ip)))

            # Add host IP and node
            host_ip = self.safe_get(pod, 'status.hostIP')
            if host_ip:
                self.graph.add((pod_uri, OVNK.hostIP, Literal(host_ip)))

            node_name = self.safe_get(pod, 'spec.nodeName')
            if node_name:
                node_uri = RUNTIME[f"node/{node_name}"]
                self.graph.add((pod_uri, OVNK.scheduledOn, node_uri))

            # Add phase
            phase = self.safe_get(pod, 'status.phase', 'Unknown')
            self.graph.add((pod_uri, OVNK.phase, Literal(phase)))

            # Add labels
            labels = self.safe_get(pod, 'metadata.labels', {})
            for key, value in labels.items():
                self.graph.add((pod_uri, OVNK.hasLabel, Literal(f"{key}={value}")))

            # Add OVN annotations
            annotations = self.safe_get(pod, 'metadata.annotations', {})
            for key, value in annotations.items():
                if 'k8s.ovn.org' in key:
                    self.graph.add((pod_uri, OVNK.hasAnnotation, Literal(f"{key}={value}")))

            # BRIDGE: Infer managing controller
            pod_metadata = {
                'namespace': ns,
                'name': name,
                'labels': labels,
                'annotations': annotations,
                'owner_references': self.safe_get(pod, 'metadata.ownerReferences', []),
                'host_network': self.safe_get(pod, 'spec.hostNetwork', False)
            }
            controller_name = ControllerInference.infer_pod_controller(pod_metadata)
            if controller_name:
                controller_uri = ControllerInference.get_controller_uri(controller_name)
                if controller_uri:
                    self.graph.add((pod_uri, OVNK.managedBy, controller_uri))

            # BRIDGE: Infer traffic flow
            traffic_flow = ControllerInference.infer_traffic_flow('pod', {
                'phase': phase,
                'pod_ip': pod_ip
            })
            if traffic_flow:
                from controller_inference import TRAFFIC_FLOWS
                flow_uri = URIRef(TRAFFIC_FLOWS.get(traffic_flow, ''))
                if flow_uri:
                    self.graph.add((pod_uri, OVNK.implementsTrafficFlow, flow_uri))

            self.stats['pods'] += 1

        print(f"  Extracted {self.stats['pods']} pods")

    def extract_services(self):
        """Extract Service resources."""
        print("Extracting Services...")
        services = self.kubectl_get('services', self.namespace)

        for svc in services:
            name = svc['metadata']['name']
            ns = svc['metadata']['namespace']
            svc_uri = RUNTIME[f"service/{ns}/{name}"]

            self.graph.add((svc_uri, RDF.type, OVNK.Service))
            self.graph.add((svc_uri, RDFS.label, Literal(f"{ns}/{name}")))
            self.graph.add((svc_uri, OVNK.name, Literal(name)))
            self.graph.add((svc_uri, OVNK.namespace, Literal(ns)))

            # Link to namespace
            ns_uri = RUNTIME[f"namespace/{ns}"]
            self.graph.add((svc_uri, OVNK.inNamespace, ns_uri))

            # Add cluster IP
            cluster_ip = self.safe_get(svc, 'spec.clusterIP')
            if cluster_ip and cluster_ip != 'None':
                self.graph.add((svc_uri, OVNK.clusterIP, Literal(cluster_ip)))

            # Add type
            svc_type = self.safe_get(svc, 'spec.type', 'ClusterIP')
            self.graph.add((svc_uri, OVNK.serviceType, Literal(svc_type)))

            # Add selector
            selector = self.safe_get(svc, 'spec.selector', {})
            for key, value in selector.items():
                self.graph.add((svc_uri, OVNK.selector, Literal(f"{key}={value}")))

            self.stats['services'] += 1

        print(f"  Extracted {self.stats['services']} services")

    def extract_networkpolicies(self):
        """Extract NetworkPolicy resources."""
        print("Extracting NetworkPolicies...")
        netpols = self.kubectl_get('networkpolicies.networking.k8s.io', self.namespace)

        for netpol in netpols:
            name = netpol['metadata']['name']
            ns = netpol['metadata']['namespace']
            netpol_uri = RUNTIME[f"networkpolicy/{ns}/{name}"]

            self.graph.add((netpol_uri, RDF.type, OVNK.NetworkPolicy))
            self.graph.add((netpol_uri, RDFS.label, Literal(f"{ns}/{name}")))
            self.graph.add((netpol_uri, OVNK.name, Literal(name)))
            self.graph.add((netpol_uri, OVNK.namespace, Literal(ns)))

            # Link to namespace
            ns_uri = RUNTIME[f"namespace/{ns}"]
            self.graph.add((netpol_uri, OVNK.inNamespace, ns_uri))

            # Add pod selector
            pod_selector = self.safe_get(netpol, 'spec.podSelector.matchLabels', {})
            for key, value in pod_selector.items():
                self.graph.add((netpol_uri, OVNK.podSelector, Literal(f"{key}={value}")))

            # Add policy types
            policy_types = self.safe_get(netpol, 'spec.policyTypes', [])
            for policy_type in policy_types:
                self.graph.add((netpol_uri, OVNK.policyType, Literal(policy_type)))

            self.stats['networkpolicies'] += 1

        print(f"  Extracted {self.stats['networkpolicies']} network policies")

    def extract_egressips(self):
        """Extract EgressIP CRD resources."""
        print("Extracting EgressIPs...")
        egressips = self.kubectl_get('egressips.k8s.ovn.org')

        for eip in egressips:
            name = eip['metadata']['name']
            eip_uri = RUNTIME[f"egressip/{name}"]

            self.graph.add((eip_uri, RDF.type, OVNK.EgressIP))
            self.graph.add((eip_uri, RDFS.label, Literal(name)))
            self.graph.add((eip_uri, OVNK.name, Literal(name)))

            # Add egress IPs
            egress_ips = self.safe_get(eip, 'spec.egressIPs', [])
            for ip in egress_ips:
                self.graph.add((eip_uri, OVNK.egressIP, Literal(ip)))

            # Add namespace selector
            ns_selector = self.safe_get(eip, 'spec.namespaceSelector.matchLabels', {})
            for key, value in ns_selector.items():
                self.graph.add((eip_uri, OVNK.namespaceSelector, Literal(f"{key}={value}")))

            # Add pod selector
            pod_selector = self.safe_get(eip, 'spec.podSelector.matchLabels', {})
            for key, value in pod_selector.items():
                self.graph.add((eip_uri, OVNK.podSelector, Literal(f"{key}={value}")))

            # Add status
            status_items = self.safe_get(eip, 'status.items', [])
            for item in status_items:
                node = item.get('node')
                eip_addr = item.get('egressIP')
                if node and eip_addr:
                    node_uri = RUNTIME[f"node/{node}"]
                    self.graph.add((eip_uri, OVNK.assignedTo, node_uri))
                    self.graph.add((eip_uri, OVNK.assignedIP, Literal(eip_addr)))

            self.stats['egressips'] += 1

        print(f"  Extracted {self.stats['egressips']} egress IPs")

    def extract_egressservices(self):
        """Extract EgressService CRD resources."""
        print("Extracting EgressServices...")
        egresssvcs = self.kubectl_get('egressservices.k8s.ovn.org')

        for esvc in egresssvcs:
            name = esvc['metadata']['name']
            ns = esvc['metadata']['namespace']
            esvc_uri = RUNTIME[f"egressservice/{ns}/{name}"]

            self.graph.add((esvc_uri, RDF.type, OVNK.EgressService))
            self.graph.add((esvc_uri, RDFS.label, Literal(f"{ns}/{name}")))
            self.graph.add((esvc_uri, OVNK.name, Literal(name)))
            self.graph.add((esvc_uri, OVNK.namespace, Literal(ns)))

            # Link to namespace
            ns_uri = RUNTIME[f"namespace/{ns}"]
            self.graph.add((esvc_uri, OVNK.inNamespace, ns_uri))

            # Add source IP by
            source_ip_by = self.safe_get(esvc, 'spec.sourceIPBy')
            if source_ip_by:
                self.graph.add((esvc_uri, OVNK.sourceIPBy, Literal(source_ip_by)))

            # Add node selector
            node_selector = self.safe_get(esvc, 'spec.nodeSelector.matchLabels', {})
            for key, value in node_selector.items():
                self.graph.add((esvc_uri, OVNK.nodeSelector, Literal(f"{key}={value}")))

            self.stats['egressservices'] += 1

        print(f"  Extracted {self.stats['egressservices']} egress services")

    def add_metadata(self):
        """Add extraction metadata."""
        extraction_uri = RUNTIME["extraction/k8s"]
        self.graph.add((extraction_uri, RDF.type, OVNK.Extraction))
        self.graph.add((extraction_uri, OVNK.extractedAt, Literal(datetime.utcnow().isoformat(), datatype=XSD.dateTime)))
        self.graph.add((extraction_uri, OVNK.extractionType, Literal("live-kubernetes")))
        self.graph.add((extraction_uri, OVNK.podCount, Literal(self.stats['pods'], datatype=XSD.integer)))
        self.graph.add((extraction_uri, OVNK.serviceCount, Literal(self.stats['services'], datatype=XSD.integer)))
        self.graph.add((extraction_uri, OVNK.namespaceCount, Literal(self.stats['namespaces'], datatype=XSD.integer)))

    def extract_all(self) -> Graph:
        """Extract all resources and return RDF graph."""
        print("=" * 60)
        print("Live Kubernetes Resource Extraction to RDF")
        print("=" * 60)

        self.extract_namespaces()
        self.extract_nodes()
        self.extract_pods()
        self.extract_services()
        self.extract_networkpolicies()
        self.extract_egressips()
        self.extract_egressservices()
        self.add_metadata()

        print("\n" + "=" * 60)
        print("Extraction Statistics:")
        print("=" * 60)
        for resource_type, count in self.stats.items():
            if resource_type != 'errors' or count > 0:
                print(f"  {resource_type.capitalize()}: {count}")
        print(f"\nTotal triples: {len(self.graph)}")
        print("=" * 60)

        return self.graph


def main():
    parser = argparse.ArgumentParser(
        description='Extract Kubernetes resources from live cluster to RDF'
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path('k8s-runtime.ttl'),
        help='Output RDF file (Turtle format)'
    )
    parser.add_argument(
        '--namespace',
        type=str,
        help='Extract pods/services from specific namespace only'
    )

    args = parser.parse_args()

    extractor = LiveK8sExtractor(namespace=args.namespace)
    graph = extractor.extract_all()

    # Serialize to Turtle
    print(f"\nWriting RDF to {args.output}...")
    graph.serialize(destination=str(args.output), format='turtle')
    print(f"✅ Extraction complete: {args.output}")

    sys.exit(0 if extractor.stats['errors'] == 0 else 1)


if __name__ == '__main__':
    main()
