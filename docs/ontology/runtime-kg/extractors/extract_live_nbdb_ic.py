#!/usr/bin/env python3
"""
IC Mode OVN Northbound Database Extractor to RDF
=================================================
Extracts OVN NBDB state from ALL nodes in IC mode (distributed NBDB).

In IC mode, each node has its own NBDB instance in ovnkube-node pod's nb-ovsdb container.
This extractor queries all nodes and merges the results.

Usage:
    python3 extract_live_nbdb_ic.py --output nbdb-runtime.ttl
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")
OVN = Namespace("http://ovn.org/")

class ICModeNBDBExtractor:
    """Extracts OVN NBDB state from all nodes in IC mode."""

    def __init__(self):
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('runtime', RUNTIME)
        self.graph.bind('ovn', OVN)

        # Track processed resources to avoid duplicates
        self.processed_switches: Set[str] = set()
        self.processed_lsps: Set[str] = set()
        self.processed_routers: Set[str] = set()

        self.stats = {
            'nodes_queried': 0,
            'logical_switches': 0,
            'logical_switch_ports': 0,
            'logical_routers': 0,
            'logical_router_ports': 0,
            'router_policies': 0,
            'static_routes': 0,
            'errors': 0
        }

    def find_ovnkube_nodes(self) -> List[Dict[str, str]]:
        """Find all ovnkube-node pods (one per cluster node)."""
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

    def ovn_nbctl(self, pod_name: str, cmd: str) -> Optional[str]:
        """Execute ovn-nbctl command in specific node's NBDB."""
        try:
            full_cmd = [
                'kubectl', 'exec', '-n', 'ovn-kubernetes', pod_name,
                '-c', 'nb-ovsdb', '--',
                'ovn-nbctl'
            ] + cmd.split()

            result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                print(f"Warning: ovn-nbctl {cmd} failed on {pod_name}: {result.stderr}", file=sys.stderr)
                return None
            return result.stdout.strip()
        except Exception as e:
            print(f"Error executing ovn-nbctl {cmd} on {pod_name}: {e}", file=sys.stderr)
            self.stats['errors'] += 1
            return None

    def extract_switches(self, pod_name: str, node_name: str):
        """Extract logical switches from a node's NBDB."""
        output = self.ovn_nbctl(pod_name, 'ls-list')
        if not output:
            return

        for line in output.split('\n'):
            if not line.strip():
                continue

            # Parse: "uuid (name)"
            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            uuid = parts[0]
            name = parts[1].strip('()')

            # Skip if already processed (shared resources like join, transit_switch)
            if name in self.processed_switches:
                continue

            self.processed_switches.add(name)

            # Create RDF triples
            switch_uri = RUNTIME[f"ovn/ls/{name}"]
            self.graph.add((switch_uri, RDF.type, OVNK.LogicalSwitch))
            self.graph.add((switch_uri, OVNK.name, Literal(name)))
            self.graph.add((switch_uri, OVNK.uuid, Literal(uuid)))
            self.graph.add((switch_uri, OVNK.discoveredOnNode, Literal(node_name)))

            self.stats['logical_switches'] += 1

            # Extract LSPs on this switch
            self.extract_lsps(pod_name, node_name, name)

    def extract_lsps(self, pod_name: str, node_name: str, switch_name: str):
        """Extract logical switch ports from a switch."""
        output = self.ovn_nbctl(pod_name, f'lsp-list {switch_name}')
        if not output:
            return

        for line in output.split('\n'):
            if not line.strip():
                continue

            # Parse: "uuid (name)"
            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            uuid = parts[0]
            lsp_name = parts[1].strip('()')

            # Skip if already processed
            lsp_key = f"{switch_name}/{lsp_name}"
            if lsp_key in self.processed_lsps:
                continue

            self.processed_lsps.add(lsp_key)

            # Get LSP details
            details = self.ovn_nbctl(pod_name, f'find logical_switch_port name={lsp_name}')
            if not details:
                continue

            # Parse details
            addresses = None
            port_type = None
            router_port = None

            for detail_line in details.split('\n'):
                if detail_line.startswith('addresses'):
                    # Extract addresses from: addresses : ["0a:58:0a:f4:00:03 10.244.0.3"]
                    if ':' in detail_line:
                        addr_part = detail_line.split(':', 1)[1].strip()
                        addresses = addr_part
                elif detail_line.startswith('type'):
                    if ':' in detail_line:
                        port_type = detail_line.split(':', 1)[1].strip().strip('"')
                elif detail_line.startswith('options'):
                    # Extract router-port from: options : {router-port=rtos-ovn-worker, ...}
                    if 'router-port=' in detail_line:
                        import re
                        match = re.search(r'router-port=([^,}\s]+)', detail_line)
                        if match:
                            router_port = match.group(1)

            # Create RDF triples
            lsp_uri = RUNTIME[f"ovn/lsp/{lsp_name}"]
            self.graph.add((lsp_uri, RDF.type, OVNK.LogicalSwitchPort))
            self.graph.add((lsp_uri, OVNK.name, Literal(lsp_name)))
            self.graph.add((lsp_uri, OVNK.uuid, Literal(uuid)))
            self.graph.add((lsp_uri, OVNK.discoveredOnNode, Literal(node_name)))

            if addresses:
                self.graph.add((lsp_uri, OVNK.addresses, Literal(addresses)))

            if port_type:
                self.graph.add((lsp_uri, OVNK.portType, Literal(port_type)))

            if router_port:
                # Create connection to LRP (which connects to router)
                lrp_uri = RUNTIME[f"ovn/lrp/{router_port}"]
                self.graph.add((lsp_uri, OVNK.peerPort, lrp_uri))

            # Link LSP to LS
            switch_uri = RUNTIME[f"ovn/ls/{switch_name}"]
            self.graph.add((lsp_uri, OVNK.attachedTo, switch_uri))

            self.stats['logical_switch_ports'] += 1

    def extract_routers(self, pod_name: str, node_name: str):
        """Extract logical routers from a node's NBDB."""
        output = self.ovn_nbctl(pod_name, 'lr-list')
        if not output:
            return

        for line in output.split('\n'):
            if not line.strip():
                continue

            # Parse: "uuid (name)"
            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            uuid = parts[0]
            name = parts[1].strip('()')

            # Skip if already processed (shared routers)
            if name in self.processed_routers:
                continue

            self.processed_routers.add(name)

            # Create RDF triples
            router_uri = RUNTIME[f"ovn/lr/{name}"]
            self.graph.add((router_uri, RDF.type, OVNK.LogicalRouter))
            self.graph.add((router_uri, OVNK.name, Literal(name)))
            self.graph.add((router_uri, OVNK.uuid, Literal(uuid)))
            self.graph.add((router_uri, OVNK.discoveredOnNode, Literal(node_name)))

            self.stats['logical_routers'] += 1

            # Extract LRPs for this router
            self.extract_lrps(pod_name, node_name, name)

            # Extract router policies and routes
            self.extract_router_policies(pod_name, node_name, name)
            self.extract_static_routes(pod_name, node_name, name)

    def extract_lrps(self, pod_name: str, node_name: str, router_name: str):
        """Extract logical router ports from a router."""
        # Get LRPs via ovn-nbctl show output for this router
        output = self.ovn_nbctl(pod_name, f'lrp-list {router_name}')
        if not output:
            return

        router_uri = RUNTIME[f"ovn/lr/{router_name}"]

        for line in output.split('\n'):
            if not line.strip():
                continue

            # Parse: "uuid (name)"
            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            uuid = parts[0]
            lrp_name = parts[1].strip('()')

            # Create RDF triples
            lrp_uri = RUNTIME[f"ovn/lrp/{lrp_name}"]
            self.graph.add((lrp_uri, RDF.type, OVNK.LogicalRouterPort))
            self.graph.add((lrp_uri, OVNK.name, Literal(lrp_name)))
            self.graph.add((lrp_uri, OVNK.uuid, Literal(uuid)))

            # Link LRP to Router
            self.graph.add((lrp_uri, OVNK.attachedTo, router_uri))

            self.stats['logical_router_ports'] += 1

    def extract_router_policies(self, pod_name: str, node_name: str, router_name: str):
        """Extract router policies."""
        output = self.ovn_nbctl(pod_name, f'lr-policy-list {router_name}')
        if not output:
            return

        router_uri = RUNTIME[f"ovn/lr/{router_name}"]

        for line in output.split('\n'):
            if not line.strip() or 'Routing Policies' in line:
                continue

            # Parse policy line
            policy_id = f"{router_name}_policy_{self.stats['router_policies']}"
            policy_uri = RUNTIME[f"ovn/policy/{policy_id}"]

            self.graph.add((policy_uri, RDF.type, OVNK.RouterPolicy))
            self.graph.add((policy_uri, OVNK.match, Literal(line.strip())))
            self.graph.add((policy_uri, OVNK.appliedTo, router_uri))

            self.stats['router_policies'] += 1

    def extract_static_routes(self, pod_name: str, node_name: str, router_name: str):
        """Extract static routes."""
        output = self.ovn_nbctl(pod_name, f'lr-route-list {router_name}')
        if not output:
            return

        router_uri = RUNTIME[f"ovn/lr/{router_name}"]

        for line in output.split('\n'):
            if not line.strip() or 'IPv4 Routes' in line or 'IPv6 Routes' in line:
                continue

            # Parse route line: "10.244.0.0/24                100.88.0.3 dst-ip"
            parts = line.strip().split()
            if len(parts) < 2:
                continue

            destination = parts[0]
            nexthop = parts[1]

            route_id = f"{router_name}_route_{destination.replace('/', '_')}"
            route_uri = RUNTIME[f"ovn/route/{route_id}"]

            self.graph.add((route_uri, RDF.type, OVNK.Route))
            self.graph.add((route_uri, OVNK.destination, Literal(destination)))
            self.graph.add((route_uri, OVNK.nexthop, Literal(nexthop)))
            self.graph.add((route_uri, OVNK.appliedTo, router_uri))

            self.stats['static_routes'] += 1

    def extract_from_node(self, pod_name: str, node_name: str):
        """Extract complete NBDB state from a single node."""
        print(f"\nExtracting from {node_name} ({pod_name})...")

        self.extract_switches(pod_name, node_name)
        self.extract_routers(pod_name, node_name)

        self.stats['nodes_queried'] += 1

    def extract_all(self):
        """Extract NBDB from all nodes and merge."""
        nodes = self.find_ovnkube_nodes()

        if not nodes:
            print("Error: No ovnkube-node pods found", file=sys.stderr)
            return False

        print(f"\n{'='*60}")
        print(f"IC Mode NBDB Extraction from {len(nodes)} nodes")
        print(f"{'='*60}")

        for node_info in nodes:
            self.extract_from_node(node_info['pod'], node_info['node'])

        # Add extraction metadata
        extraction_uri = RUNTIME["extraction/nbdb-ic"]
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
    parser = argparse.ArgumentParser(description='Extract OVN NBDB from all nodes (IC mode)')
    parser.add_argument('--output', type=Path, required=True, help='Output TTL file')

    args = parser.parse_args()

    extractor = ICModeNBDBExtractor()

    if not extractor.extract_all():
        return 1

    extractor.save(args.output)
    return 0


if __name__ == '__main__':
    exit(main())
