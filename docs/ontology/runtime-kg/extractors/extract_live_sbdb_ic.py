#!/usr/bin/env python3
"""
IC Mode OVN Southbound Database Extractor to RDF
=================================================
Extracts OVN SBDB state from ALL nodes in IC mode (distributed SBDB).

Usage:
    python3 extract_live_sbdb_ic.py --output sbdb-runtime.ttl
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")
OVN = Namespace("http://ovn.org/")

class ICModeSBDBExtractor:
    """Extracts OVN SBDB state from all nodes in IC mode."""

    def __init__(self):
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('runtime', RUNTIME)
        self.graph.bind('ovn', OVN)

        # Track processed resources
        self.processed_chassis: Set[str] = set()

        self.stats = {
            'nodes_queried': 0,
            'chassis': 0,
            'port_bindings': 0,
            'errors': 0
        }

    def find_ovnkube_nodes(self) -> List[Dict[str, str]]:
        """Find all ovnkube-node pods."""
        try:
            result = subprocess.run(
                ['kubectl', 'get', 'pods', '-n', 'ovn-kubernetes',
                 '-l', 'name=ovnkube-node', '-o', 'json'],
                capture_output=True,
                text=True,
                timeout=10
            )

            if result.returncode != 0:
                print(f"Error: Failed to get ovnkube-node pods: {result.stderr}", file=sys.stderr)
                return []

            data = json.loads(result.stdout)
            nodes = []

            for pod in data.get('items', []):
                pod_name = pod['metadata']['name']
                node_name = pod['spec']['nodeName']
                nodes.append({
                    'pod': pod_name,
                    'node': node_name
                })
                print(f"Found ovnkube-node: {pod_name} on {node_name}")

            return nodes
        except Exception as e:
            print(f"Error finding ovnkube-node pods: {e}", file=sys.stderr)
            return []

    def ovn_sbctl(self, pod_name: str, cmd: str) -> Optional[str]:
        """Execute ovn-sbctl command in specific node's SBDB."""
        try:
            full_cmd = [
                'kubectl', 'exec', '-n', 'ovn-kubernetes', pod_name,
                '-c', 'sb-ovsdb', '--',
                'ovn-sbctl'
            ] + cmd.split()

            result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                print(f"Warning: ovn-sbctl {cmd} failed on {pod_name}: {result.stderr}", file=sys.stderr)
                return None
            return result.stdout.strip()
        except Exception as e:
            print(f"Error executing ovn-sbctl {cmd} on {pod_name}: {e}", file=sys.stderr)
            self.stats['errors'] += 1
            return None

    def extract_chassis(self, pod_name: str, node_name: str):
        """Extract chassis information."""
        output = self.ovn_sbctl(pod_name, 'show')
        if not output:
            return

        current_chassis = None
        current_hostname = None

        for line in output.split('\n'):
            line = line.strip()
            if not line:
                continue

            # Parse Chassis line: "Chassis hostname"
            if line.startswith('Chassis '):
                parts = line.split()
                if len(parts) >= 2:
                    chassis_name = parts[1].strip('"')

                    # Skip if already processed
                    if chassis_name in self.processed_chassis:
                        current_chassis = None
                        continue

                    self.processed_chassis.add(chassis_name)
                    current_chassis = chassis_name
                    current_hostname = None

            elif line.startswith('hostname:') and current_chassis:
                current_hostname = line.split(':', 1)[1].strip().strip('"')

                # Create RDF triples
                chassis_uri = RUNTIME[f"ovn/chassis/{current_chassis}"]
                self.graph.add((chassis_uri, RDF.type, OVNK.Chassis))
                self.graph.add((chassis_uri, OVNK.name, Literal(current_chassis)))
                self.graph.add((chassis_uri, OVNK.discoveredOnNode, Literal(node_name)))

                if current_hostname:
                    self.graph.add((chassis_uri, OVNK.hostname, Literal(current_hostname)))

                self.stats['chassis'] += 1
                current_chassis = None

    def extract_from_node(self, pod_name: str, node_name: str):
        """Extract SBDB state from a single node."""
        print(f"\nExtracting SBDB from {node_name} ({pod_name})...")
        self.extract_chassis(pod_name, node_name)
        self.stats['nodes_queried'] += 1

    def extract_all(self):
        """Extract SBDB from all nodes."""
        nodes = self.find_ovnkube_nodes()

        if not nodes:
            print("Error: No ovnkube-node pods found", file=sys.stderr)
            return False

        print(f"\n{'='*60}")
        print(f"IC Mode SBDB Extraction from {len(nodes)} nodes")
        print(f"{'='*60}")

        for node_info in nodes:
            self.extract_from_node(node_info['pod'], node_info['node'])

        # Add extraction metadata
        extraction_uri = RUNTIME["extraction/sbdb-ic"]
        self.graph.add((extraction_uri, RDF.type, OVNK.Extraction))
        self.graph.add((extraction_uri, OVNK.extractedAt,
                       Literal(datetime.utcnow().isoformat(), datatype=XSD.dateTime)))
        self.graph.add((extraction_uri, OVNK.extractionMode, Literal("IC")))
        self.graph.add((extraction_uri, OVNK.nodesQueried, Literal(len(nodes))))

        return True

    def save(self, output_path: Path):
        """Save RDF graph to file."""
        print(f"\n{'='*60}")
        print("Extraction Statistics:")
        print(f"{'='*60}")
        for key, value in self.stats.items():
            print(f"  {key.replace('_', ' ').title()}: {value}")

        total_triples = len(self.graph)
        print(f"\nTotal triples: {total_triples}")
        print(f"{'='*60}")

        print(f"\nWriting RDF to {output_path}...")
        self.graph.serialize(destination=str(output_path), format='turtle')
        print(f"✅ Extraction complete: {output_path}")


def main():
    parser = argparse.ArgumentParser(description='Extract OVN SBDB from all nodes (IC mode)')
    parser.add_argument('--output', type=Path, required=True, help='Output TTL file')

    args = parser.parse_args()

    extractor = ICModeSBDBExtractor()

    if not extractor.extract_all():
        return 1

    extractor.save(args.output)
    return 0


if __name__ == '__main__':
    exit(main())
