#!/usr/bin/env python3
"""
Live OVN Northbound Database Extractor to RDF
==============================================
Extracts OVN NBDB state from live cluster using ovn-nbctl and generates RDF triples.

Usage:
    python3 extract_live_nbdb.py --output nbdb-runtime.ttl [--ovnkube-pod ovnkube-node-xxx]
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

class LiveNBDBExtractor:
    """Extracts OVN NBDB state from live cluster to RDF."""

    def __init__(self, ovnkube_pod: Optional[str] = None):
        self.ovnkube_pod = ovnkube_pod
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('runtime', RUNTIME)
        self.graph.bind('ovn', OVN)
        self.stats = {
            'logical_switches': 0,
            'logical_switch_ports': 0,
            'logical_routers': 0,
            'logical_router_ports': 0,
            'acls': 0,
            'nat_rules': 0,
            'load_balancers': 0,
            'port_groups': 0,
            'errors': 0
        }

    def find_ovnkube_pod(self) -> str:
        """Find an ovnkube pod to execute commands."""
        if self.ovnkube_pod:
            return self.ovnkube_pod

        try:
            # Try ovnkube-control-plane first (has ovn-nbctl)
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

    def ovn_nbctl(self, cmd: str) -> Optional[str]:
        """Execute ovn-nbctl command in ovnkube pod."""
        try:
            full_cmd = [
                'kubectl', 'exec', '-n', 'ovn-kubernetes', self.ovnkube_pod,
                '-c', 'ovnkube-cluster-manager', '--',
                'ovn-nbctl'
            ] + cmd.split()

            result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                print(f"Warning: ovn-nbctl {cmd} failed: {result.stderr}", file=sys.stderr)
                return None
            return result.stdout
        except Exception as e:
            print(f"Error executing ovn-nbctl {cmd}: {e}", file=sys.stderr)
            self.stats['errors'] += 1
            return None

    def ovn_nbctl_list(self, table: str) -> List[Dict]:
        """Execute ovn-nbctl list and parse JSON output."""
        output = self.ovn_nbctl(f"--format=json list {table}")
        if not output:
            return []

        try:
            data = json.loads(output)
            if isinstance(data, dict) and 'data' in data:
                # Handle OVSDB JSON-RPC format
                return data['data']
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            # Fallback: parse text output
            print(f"Warning: Could not parse JSON for {table}, skipping", file=sys.stderr)
            return []

    def parse_uuid_set(self, value: Any) -> List[str]:
        """Parse OVN UUID set format."""
        if isinstance(value, list):
            result = []
            for item in value:
                if isinstance(item, list) and len(item) == 2 and item[0] == 'uuid':
                    result.append(item[1])
                elif isinstance(item, str):
                    result.append(item)
            return result
        elif isinstance(value, str):
            return [value]
        return []

    def extract_logical_switches(self):
        """Extract Logical_Switch resources."""
        print("Extracting Logical Switches...")

        # Use show command for easier parsing
        output = self.ovn_nbctl("show")
        if not output:
            return

        current_switch = None
        for line in output.split('\n'):
            line = line.strip()
            if line.startswith('switch '):
                # Parse: switch <uuid> (<name>)
                parts = line.split()
                if len(parts) >= 3:
                    uuid = parts[1]
                    name = parts[2].strip('()')

                    ls_uri = RUNTIME[f"ovn/ls/{name}"]
                    self.graph.add((ls_uri, RDF.type, OVNK.LogicalSwitch))
                    self.graph.add((ls_uri, RDFS.label, Literal(name)))
                    self.graph.add((ls_uri, OVNK.name, Literal(name)))
                    self.graph.add((ls_uri, OVNK.uuid, Literal(uuid)))

                    current_switch = ls_uri
                    self.stats['logical_switches'] += 1

            elif line.startswith('port ') and current_switch:
                # Parse: port <name>
                parts = line.split()
                if len(parts) >= 2:
                    port_name = parts[1]
                    lsp_uri = RUNTIME[f"ovn/lsp/{port_name}"]

                    self.graph.add((lsp_uri, RDF.type, OVNK.LogicalSwitchPort))
                    self.graph.add((lsp_uri, RDFS.label, Literal(port_name)))
                    self.graph.add((lsp_uri, OVNK.name, Literal(port_name)))
                    self.graph.add((lsp_uri, OVNK.attachedTo, current_switch))

                    self.stats['logical_switch_ports'] += 1

        print(f"  Extracted {self.stats['logical_switches']} logical switches")
        print(f"  Extracted {self.stats['logical_switch_ports']} logical switch ports")

    def extract_logical_routers(self):
        """Extract Logical_Router resources."""
        print("Extracting Logical Routers...")

        output = self.ovn_nbctl("show")
        if not output:
            return

        current_router = None
        for line in output.split('\n'):
            line = line.strip()
            if line.startswith('router '):
                # Parse: router <uuid> (<name>)
                parts = line.split()
                if len(parts) >= 3:
                    uuid = parts[1]
                    name = parts[2].strip('()')

                    lr_uri = RUNTIME[f"ovn/lr/{name}"]
                    self.graph.add((lr_uri, RDF.type, OVNK.LogicalRouter))
                    self.graph.add((lr_uri, RDFS.label, Literal(name)))
                    self.graph.add((lr_uri, OVNK.name, Literal(name)))
                    self.graph.add((lr_uri, OVNK.uuid, Literal(uuid)))

                    current_router = lr_uri
                    self.stats['logical_routers'] += 1

            elif line.startswith('port ') and current_router:
                # Parse: port <name>
                parts = line.split()
                if len(parts) >= 2:
                    port_name = parts[1]
                    lrp_uri = RUNTIME[f"ovn/lrp/{port_name}"]

                    self.graph.add((lrp_uri, RDF.type, OVNK.LogicalRouterPort))
                    self.graph.add((lrp_uri, RDFS.label, Literal(port_name)))
                    self.graph.add((lrp_uri, OVNK.name, Literal(port_name)))
                    self.graph.add((lrp_uri, OVNK.attachedTo, current_router))

                    self.stats['logical_router_ports'] += 1

            elif line.startswith('nat ') and current_router:
                # Parse NAT rules
                self.stats['nat_rules'] += 1

        print(f"  Extracted {self.stats['logical_routers']} logical routers")
        print(f"  Extracted {self.stats['logical_router_ports']} logical router ports")
        print(f"  Found {self.stats['nat_rules']} NAT rules")

    def extract_router_policies(self):
        """Extract router policies."""
        print("Extracting Router Policies...")

        output = self.ovn_nbctl("lr-policy-list ovn_cluster_router")
        if not output:
            return

        policy_count = 0
        for line in output.split('\n'):
            line = line.strip()
            if line and not line.startswith('Routing'):
                # Parse policy line
                parts = line.split()
                if len(parts) >= 2:
                    priority = parts[0]

                    policy_uri = RUNTIME[f"ovn/policy/{policy_count}"]
                    self.graph.add((policy_uri, RDF.type, OVNK.RouterPolicy))
                    self.graph.add((policy_uri, OVNK.priority, Literal(int(priority), datatype=XSD.integer)))
                    self.graph.add((policy_uri, OVNK.match, Literal(line)))

                    lr_uri = RUNTIME["ovn/lr/ovn_cluster_router"]
                    self.graph.add((policy_uri, OVNK.appliedTo, lr_uri))

                    policy_count += 1

        print(f"  Extracted {policy_count} router policies")

    def extract_routes(self):
        """Extract static routes."""
        print("Extracting Static Routes...")

        output = self.ovn_nbctl("lr-route-list ovn_cluster_router")
        if not output:
            return

        route_count = 0
        for line in output.split('\n'):
            line = line.strip()
            if line and not line.startswith('IPv') and not line.startswith('Route'):
                # Parse route line
                parts = line.split()
                if len(parts) >= 2:
                    destination = parts[0]
                    nexthop = parts[1]
                    route_type = parts[2] if len(parts) > 2 else "dst-ip"

                    route_uri = RUNTIME[f"ovn/route/{route_count}"]
                    self.graph.add((route_uri, RDF.type, OVNK.Route))
                    self.graph.add((route_uri, OVNK.destination, Literal(destination)))
                    self.graph.add((route_uri, OVNK.nexthop, Literal(nexthop)))
                    self.graph.add((route_uri, OVNK.routeType, Literal(route_type)))

                    lr_uri = RUNTIME["ovn/lr/ovn_cluster_router"]
                    self.graph.add((route_uri, OVNK.appliedTo, lr_uri))

                    route_count += 1

        print(f"  Extracted {route_count} static routes")

    def add_metadata(self):
        """Add extraction metadata."""
        extraction_uri = RUNTIME["extraction/nbdb"]
        self.graph.add((extraction_uri, RDF.type, OVNK.Extraction))
        self.graph.add((extraction_uri, OVNK.extractedAt, Literal(datetime.utcnow().isoformat(), datatype=XSD.dateTime)))
        self.graph.add((extraction_uri, OVNK.extractionType, Literal("live-ovn-nbdb")))
        self.graph.add((extraction_uri, OVNK.logicalSwitchCount, Literal(self.stats['logical_switches'], datatype=XSD.integer)))
        self.graph.add((extraction_uri, OVNK.logicalRouterCount, Literal(self.stats['logical_routers'], datatype=XSD.integer)))

    def extract_all(self) -> Graph:
        """Extract all NBDB resources and return RDF graph."""
        print("=" * 60)
        print("Live OVN NBDB Extraction to RDF")
        print("=" * 60)

        self.ovnkube_pod = self.find_ovnkube_pod()

        self.extract_logical_switches()
        self.extract_logical_routers()
        self.extract_router_policies()
        self.extract_routes()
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
        description='Extract OVN NBDB state from live cluster to RDF'
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path('nbdb-runtime.ttl'),
        help='Output RDF file (Turtle format)'
    )
    parser.add_argument(
        '--ovnkube-pod',
        type=str,
        help='Specific ovnkube pod to use (auto-detected if not specified)'
    )

    args = parser.parse_args()

    extractor = LiveNBDBExtractor(ovnkube_pod=args.ovnkube_pod)
    graph = extractor.extract_all()

    # Serialize to Turtle
    print(f"\nWriting RDF to {args.output}...")
    graph.serialize(destination=str(args.output), format='turtle')
    print(f"✅ Extraction complete: {args.output}")

    sys.exit(0 if extractor.stats['errors'] == 0 else 1)


if __name__ == '__main__':
    main()
