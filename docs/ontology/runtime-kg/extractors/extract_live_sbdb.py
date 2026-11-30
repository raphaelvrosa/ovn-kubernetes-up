#!/usr/bin/env python3
"""
Live OVN Southbound Database Extractor to RDF
==============================================
Extracts OVN SBDB state from live cluster using ovn-sbctl and generates RDF triples.

Usage:
    python3 extract_live_sbdb.py --output sbdb-runtime.ttl [--ovnkube-pod ovnkube-node-xxx]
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

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")
OVN = Namespace("http://ovn.org/")

class LiveSBDBExtractor:
    """Extracts OVN SBDB state from live cluster to RDF."""

    def __init__(self, ovnkube_pod: Optional[str] = None):
        self.ovnkube_pod = ovnkube_pod
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('runtime', RUNTIME)
        self.graph.bind('ovn', OVN)
        self.stats = {
            'chassis': 0,
            'port_bindings': 0,
            'datapath_bindings': 0,
            'mac_bindings': 0,
            'errors': 0
        }

    def find_ovnkube_pod(self) -> str:
        """Find an ovnkube pod to execute commands."""
        if self.ovnkube_pod:
            return self.ovnkube_pod

        try:
            # Try ovnkube-control-plane first (has ovn-sbctl)
            result = subprocess.run(
                ['kubectl', 'get', 'pods', '-n', 'ovn-kubernetes', '-l', 'name=ovnkube-control-plane', '-o', 'jsonpath={.items[0].metadata.name}'],
                capture_output=True,
                text=True,
                timeout=10
            )
            if result.returncode == 0 and result.stdout.strip():
                pod = result.stdout.strip()
                print(f"Using ovnkube pod: {pod}")
                return pod
        except Exception as e:
            print(f"Warning: Could not find ovnkube pod: {e}", file=sys.stderr)

        return "ovnkube-control-plane-d7bc95d8f-qfpwz"  # fallback

    def ovn_sbctl(self, cmd: str) -> Optional[str]:
        """Execute ovn-sbctl command in ovnkube pod."""
        try:
            full_cmd = [
                'kubectl', 'exec', '-n', 'ovn-kubernetes', self.ovnkube_pod,
                '-c', 'ovnkube-cluster-manager', '--',
                'ovn-sbctl'
            ] + cmd.split()

            result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                print(f"Warning: ovn-sbctl {cmd} failed: {result.stderr}", file=sys.stderr)
                return None
            return result.stdout
        except Exception as e:
            print(f"Error executing ovn-sbctl {cmd}: {e}", file=sys.stderr)
            self.stats['errors'] += 1
            return None

    def extract_chassis(self):
        """Extract Chassis resources."""
        print("Extracting Chassis...")

        output = self.ovn_sbctl("show")
        if not output:
            return

        current_chassis = None
        for line in output.split('\n'):
            line = line.strip()
            if line.startswith('Chassis '):
                # Parse: Chassis "<name>"
                parts = line.split('"')
                if len(parts) >= 2:
                    name = parts[1]

                    chassis_uri = RUNTIME[f"ovn/chassis/{name}"]
                    self.graph.add((chassis_uri, RDF.type, OVNK.Chassis))
                    self.graph.add((chassis_uri, RDFS.label, Literal(name)))
                    self.graph.add((chassis_uri, OVNK.name, Literal(name)))

                    current_chassis = chassis_uri
                    self.stats['chassis'] += 1

            elif line.startswith('hostname: ') and current_chassis:
                hostname = line.split('hostname: ')[1].strip('"')
                self.graph.add((current_chassis, OVNK.hostname, Literal(hostname)))

            elif line.startswith('Encap ') and current_chassis:
                # Parse encapsulation type
                if 'geneve' in line.lower():
                    self.graph.add((current_chassis, OVNK.encapsulation, Literal("geneve")))

        print(f"  Extracted {self.stats['chassis']} chassis")

    def extract_port_bindings(self):
        """Extract Port_Binding resources."""
        print("Extracting Port Bindings...")

        output = self.ovn_sbctl("show")
        if not output:
            return

        current_chassis = None
        for line in output.split('\n'):
            line = line.strip()
            if line.startswith('Chassis '):
                parts = line.split('"')
                if len(parts) >= 2:
                    chassis_name = parts[1]
                    current_chassis = RUNTIME[f"ovn/chassis/{chassis_name}"]

            elif line.startswith('Port_Binding ') and current_chassis:
                # Parse: Port_Binding "<name>"
                parts = line.split('"')
                if len(parts) >= 2:
                    port_name = parts[1]

                    pb_uri = RUNTIME[f"ovn/pb/{port_name}"]
                    self.graph.add((pb_uri, RDF.type, OVNK.PortBinding))
                    self.graph.add((pb_uri, RDFS.label, Literal(port_name)))
                    self.graph.add((pb_uri, OVNK.name, Literal(port_name)))
                    self.graph.add((pb_uri, OVNK.boundTo, current_chassis))

                    self.stats['port_bindings'] += 1

        print(f"  Extracted {self.stats['port_bindings']} port bindings")

    def extract_datapath_bindings(self):
        """Extract Datapath_Binding resources (count only)."""
        print("Extracting Datapath Bindings...")

        output = self.ovn_sbctl("show")
        if not output:
            return

        # Count datapath mentions
        datapath_count = output.count('datapath')
        self.stats['datapath_bindings'] = datapath_count

        print(f"  Found {datapath_count} datapath bindings")

    def add_metadata(self):
        """Add extraction metadata."""
        extraction_uri = RUNTIME["extraction/sbdb"]
        self.graph.add((extraction_uri, RDF.type, OVNK.Extraction))
        self.graph.add((extraction_uri, OVNK.extractedAt, Literal(datetime.utcnow().isoformat(), datatype=XSD.dateTime)))
        self.graph.add((extraction_uri, OVNK.extractionType, Literal("live-ovn-sbdb")))
        self.graph.add((extraction_uri, OVNK.chassisCount, Literal(self.stats['chassis'], datatype=XSD.integer)))
        self.graph.add((extraction_uri, OVNK.portBindingCount, Literal(self.stats['port_bindings'], datatype=XSD.integer)))

    def extract_all(self) -> Graph:
        """Extract all SBDB resources and return RDF graph."""
        print("=" * 60)
        print("Live OVN SBDB Extraction to RDF")
        print("=" * 60)

        self.ovnkube_pod = self.find_ovnkube_pod()

        self.extract_chassis()
        self.extract_port_bindings()
        self.extract_datapath_bindings()
        self.add_metadata()

        print("\n" + "=" * 60)
        print("Extraction Statistics:")
        print("=" * 60)
        for resource_type, count in self.stats.items():
            if resource_type != 'errors' or count > 0:
                print(f"  {resource_type.replace('_', ' ').title()}: {count}")
        print(f"\nTotal triples: {len(self.graph)}")
        print("=" * 60)

        return self.graph


def main():
    parser = argparse.ArgumentParser(
        description='Extract OVN SBDB state from live cluster to RDF'
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path('sbdb-runtime.ttl'),
        help='Output RDF file (Turtle format)'
    )
    parser.add_argument(
        '--ovnkube-pod',
        type=str,
        help='Specific ovnkube pod to use (auto-detected if not specified)'
    )

    args = parser.parse_args()

    extractor = LiveSBDBExtractor(ovnkube_pod=args.ovnkube_pod)
    graph = extractor.extract_all()

    # Serialize to Turtle
    print(f"\nWriting RDF to {args.output}...")
    graph.serialize(destination=str(args.output), format='turtle')
    print(f"✅ Extraction complete: {args.output}")

    sys.exit(0 if extractor.stats['errors'] == 0 else 1)


if __name__ == '__main__':
    main()
