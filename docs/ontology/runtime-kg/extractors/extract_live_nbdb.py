#!/usr/bin/env python3
# ABOUT: Reference only: extracts OVN Northbound tables from a live interconnect-mode cluster
# ABOUT: via ovn-nbctl into RDF (Turtle); to be ported onto the must-gather pipeline.
"""
IC Mode OVN NBDB Extractor v3 - UUID-Based Deduplication
=========================================================
Fixes per-node resource isolation by using UUID instead of name for deduplication.

Key changes:
- UUID-based deduplication (preserves per-node instances of "shared" resources)
- UUID-based resource URIs
- Remote port tunnel relationship extraction
- Proper handling of ovn_cluster_router, transit_switch, join per node

Usage:
    python3 extract_live_nbdb_ic_v3.py --output nbdb-runtime.ttl
"""

import argparse
import json
import subprocess
import sys
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

# Add parent directory to path for controller_inference import
sys.path.insert(0, str(Path(__file__).parent.parent))
from controller_inference import ControllerInference

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
# Base for instance IRIs only (pods, switches, ...); classes and properties are ovnk: terms.
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime#")
OVN = Namespace("http://ovn.org/")

class ICModeNBDBExtractorV3:
    """Extracts OVN NBDB state from all nodes with UUID-based deduplication."""

    def __init__(self):
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('ovn', OVN)

        # UUID-based tracking (not name-based!)
        self.processed_uuids: Set[str] = set()

        # Track remote ports for later tunnel connection
        self.remote_ports: List[Dict] = []

        # Track LRPs for node-aware peerPort linking
        self.lrps: List[Dict] = []

        self.stats = {
            'nodes_queried': 0,
            'logical_switches': 0,
            'logical_switch_ports': 0,
            'logical_routers': 0,
            'logical_router_ports': 0,
            'router_policies': 0,
            'static_routes': 0,
            'acls': 0,
            'nats': 0,
            'load_balancers': 0,
            'address_sets': 0,
            'port_groups': 0,
            'tunnel_connections': 0,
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
                return None
            return result.stdout.strip()
        except Exception as e:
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

            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            uuid = parts[0]
            name = parts[1].strip('()')

            # UUID-based deduplication (NOT name-based!)
            if uuid in self.processed_uuids:
                continue

            self.processed_uuids.add(uuid)

            # UUID-based URI
            switch_uri = RUNTIME[f"ovn/ls/{uuid}"]
            self.graph.add((switch_uri, RDF.type, OVNK.LogicalSwitch))
            self.graph.add((switch_uri, OVNK.uuid, Literal(uuid)))
            self.graph.add((switch_uri, OVNK.name, Literal(name)))
            self.graph.add((switch_uri, OVNK.discoveredOnNode, Literal(node_name)))

            self.stats['logical_switches'] += 1

            # Extract LSPs on this switch
            self.extract_lsps(pod_name, node_name, name, uuid)

    def extract_lsps(self, pod_name: str, node_name: str, switch_name: str, switch_uuid: str):
        """Extract logical switch ports from a switch."""
        output = self.ovn_nbctl(pod_name, f'lsp-list {switch_name}')
        if not output:
            return

        switch_uri = RUNTIME[f"ovn/ls/{switch_uuid}"]

        for line in output.split('\n'):
            if not line.strip():
                continue

            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            lsp_uuid = parts[0]
            lsp_name = parts[1].strip('()')

            # UUID-based deduplication
            if lsp_uuid in self.processed_uuids:
                continue

            self.processed_uuids.add(lsp_uuid)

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
                    if ':' in detail_line:
                        addresses = detail_line.split(':', 1)[1].strip()
                elif detail_line.startswith('type'):
                    if ':' in detail_line:
                        port_type = detail_line.split(':', 1)[1].strip().strip('"')
                elif detail_line.startswith('options'):
                    if 'router-port=' in detail_line:
                        match = re.search(r'router-port=([^,}\s]+)', detail_line)
                        if match:
                            router_port = match.group(1)

            # Create RDF triples with UUID-based URI
            lsp_uri = RUNTIME[f"ovn/lsp/{lsp_uuid}"]
            self.graph.add((lsp_uri, RDF.type, OVNK.LogicalSwitchPort))
            self.graph.add((lsp_uri, OVNK.uuid, Literal(lsp_uuid)))
            self.graph.add((lsp_uri, OVNK.name, Literal(lsp_name)))
            self.graph.add((lsp_uri, OVNK.discoveredOnNode, Literal(node_name)))

            if addresses:
                self.graph.add((lsp_uri, OVNK.addresses, Literal(addresses)))

            if port_type:
                self.graph.add((lsp_uri, OVNK.portType, Literal(port_type)))

            # Link LSP to LS
            self.graph.add((lsp_uri, OVNK.attachedTo, switch_uri))

            # Store LSP metadata for later peerPort linking
            if router_port:
                self.graph.add((lsp_uri, OVNK.routerPortOption, Literal(router_port)))

            # Track remote ports for tunnel connections
            if port_type == 'remote':
                self.remote_ports.append({
                    'lsp_uri': lsp_uri,
                    'lsp_name': lsp_name,
                    'source_switch_uuid': switch_uuid,
                    'source_switch_name': switch_name,
                    'source_node': node_name
                })

            self.stats['logical_switch_ports'] += 1

    def extract_routers(self, pod_name: str, node_name: str):
        """Extract logical routers from a node's NBDB."""
        output = self.ovn_nbctl(pod_name, 'lr-list')
        if not output:
            return

        for line in output.split('\n'):
            if not line.strip():
                continue

            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            uuid = parts[0]
            name = parts[1].strip('()')

            # UUID-based deduplication (NOT name-based!)
            if uuid in self.processed_uuids:
                continue

            self.processed_uuids.add(uuid)

            # UUID-based URI
            router_uri = RUNTIME[f"ovn/lr/{uuid}"]
            self.graph.add((router_uri, RDF.type, OVNK.LogicalRouter))
            self.graph.add((router_uri, OVNK.uuid, Literal(uuid)))
            self.graph.add((router_uri, OVNK.name, Literal(name)))
            self.graph.add((router_uri, OVNK.discoveredOnNode, Literal(node_name)))

            self.stats['logical_routers'] += 1

            # Extract LRPs for this router
            self.extract_lrps(pod_name, node_name, name, uuid)

            # Extract router policies and routes
            self.extract_router_policies(pod_name, node_name, name, uuid)
            self.extract_static_routes(pod_name, node_name, name, uuid)

    def extract_lrps(self, pod_name: str, node_name: str, router_name: str, router_uuid: str):
        """Extract logical router ports from a router."""
        output = self.ovn_nbctl(pod_name, f'lrp-list {router_name}')
        if not output:
            return

        router_uri = RUNTIME[f"ovn/lr/{router_uuid}"]

        for line in output.split('\n'):
            if not line.strip():
                continue

            parts = line.strip().split(' ', 1)
            if len(parts) != 2:
                continue

            lrp_uuid = parts[0]
            lrp_name = parts[1].strip('()')

            # UUID-based deduplication
            if lrp_uuid in self.processed_uuids:
                continue

            self.processed_uuids.add(lrp_uuid)

            # UUID-based URI (not name-based!)
            lrp_uri = RUNTIME[f"ovn/lrp/{lrp_uuid}"]
            self.graph.add((lrp_uri, RDF.type, OVNK.LogicalRouterPort))
            self.graph.add((lrp_uri, OVNK.uuid, Literal(lrp_uuid)))
            self.graph.add((lrp_uri, OVNK.name, Literal(lrp_name)))
            self.graph.add((lrp_uri, OVNK.discoveredOnNode, Literal(node_name)))

            # Link LRP to Router
            self.graph.add((lrp_uri, OVNK.attachedTo, router_uri))

            # Track LRP for node-aware peerPort linking
            self.lrps.append({
                'lrp_uri': lrp_uri,
                'lrp_name': lrp_name,
                'lrp_uuid': lrp_uuid,
                'node_name': node_name
            })

            self.stats['logical_router_ports'] += 1

    def extract_router_policies(self, pod_name: str, node_name: str, router_name: str, router_uuid: str):
        """Extract Logical_Router_Policy entries with full metadata including external_ids."""
        # Use 'list Logical_Router_Policy' to get full details including external_ids
        output = self.ovn_nbctl(pod_name, 'list Logical_Router_Policy')
        if not output:
            return

        router_uri = RUNTIME[f"ovn/lr/{router_uuid}"]
        current_policy = {}

        # Add empty line at end to ensure last policy is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_policy and '_uuid' in current_policy:
                    uuid = current_policy['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_policy = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    policy_uri = RUNTIME[f"ovn/routerpolicy/{uuid}"]
                    self.graph.add((policy_uri, RDF.type, OVNK.LogicalRouterPolicy))
                    self.graph.add((policy_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((policy_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'priority' in current_policy:
                        self.graph.add((policy_uri, OVNK.priority, Literal(current_policy['priority'])))

                    if 'match' in current_policy:
                        self.graph.add((policy_uri, OVNK.match, Literal(current_policy['match'])))

                    if 'action' in current_policy:
                        self.graph.add((policy_uri, OVNK.action, Literal(current_policy['action'])))

                    if 'nexthop' in current_policy and current_policy['nexthop'] not in ['[]', '']:
                        self.graph.add((policy_uri, OVNK.nexthop, Literal(current_policy['nexthop'])))

                    # Parse external_ids for controller inference
                    external_ids_dict = {}
                    if 'external_ids' in current_policy:
                        ext_ids = current_policy['external_ids']
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value

                    # BRIDGE: Infer generating controller based on owner-type
                    controller_name = ControllerInference.infer_router_policy_controller(external_ids_dict)
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((policy_uri, OVNK.generatedBy, controller_uri))

                    self.stats['router_policies'] += 1
                    current_policy = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_policy['_uuid'] = parts[1].strip()
            elif line.startswith('priority'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_policy['priority'] = parts[1].strip()
            elif line.startswith('match'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_policy['match'] = parts[1].strip().strip('"')
            elif line.startswith('action'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_policy['action'] = parts[1].strip()
            elif line.startswith('nexthop') and not line.startswith('nexthops'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_policy['nexthop'] = parts[1].strip()
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_policy['external_ids'] = parts[1].strip()

    def extract_static_routes(self, pod_name: str, node_name: str, router_name: str, router_uuid: str):
        """Extract Logical_Router_Static_Route entries with full metadata including external_ids."""
        # Use 'list Logical_Router_Static_Route' to get full details including external_ids
        output = self.ovn_nbctl(pod_name, 'list Logical_Router_Static_Route')
        if not output:
            return

        router_uri = RUNTIME[f"ovn/lr/{router_uuid}"]
        current_route = {}

        # Add empty line at end to ensure last route is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_route and '_uuid' in current_route:
                    uuid = current_route['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_route = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    route_uri = RUNTIME[f"ovn/staticroute/{uuid}"]
                    self.graph.add((route_uri, RDF.type, OVNK.LogicalRouterStaticRoute))
                    self.graph.add((route_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((route_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'ip_prefix' in current_route:
                        self.graph.add((route_uri, OVNK.destination, Literal(current_route['ip_prefix'])))

                    if 'nexthop' in current_route:
                        self.graph.add((route_uri, OVNK.nexthop, Literal(current_route['nexthop'])))

                    if 'output_port' in current_route and current_route['output_port'] not in ['[]', '']:
                        self.graph.add((route_uri, OVNK.outputPort, Literal(current_route['output_port'])))

                    # Parse external_ids for controller inference
                    external_ids_dict = {}
                    if 'external_ids' in current_route:
                        ext_ids = current_route['external_ids']
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value

                    # BRIDGE: Infer generating controller based on external_ids
                    controller_name = ControllerInference.infer_static_route_controller(external_ids_dict)
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((route_uri, OVNK.generatedBy, controller_uri))

                    self.stats['static_routes'] += 1
                    current_route = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_route['_uuid'] = parts[1].strip()
            elif line.startswith('ip_prefix'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_route['ip_prefix'] = parts[1].strip().strip('"')
            elif line.startswith('nexthop'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_route['nexthop'] = parts[1].strip().strip('"')
            elif line.startswith('output_port'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_route['output_port'] = parts[1].strip().strip('"')
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_route['external_ids'] = parts[1].strip()

    def create_lsp_lrp_connections(self):
        """Create peerPort relationships between LSPs and LRPs (node-aware)."""
        print(f"\nCreating LSP→LRP peerPort connections...")

        # Query for all LSPs with routerPortOption property
        query = """
            SELECT ?lsp ?lsp_name ?lsp_node ?router_port WHERE {
                ?lsp a ovnk:LogicalSwitchPort ;
                     ovnk:name ?lsp_name ;
                     ovnk:discoveredOnNode ?lsp_node ;
                     ovnk:routerPortOption ?router_port .
            }
        """

        results = list(self.graph.query(query))
        connected = 0

        for row in results:
            lsp_uri = row[0]
            lsp_node = str(row[2])
            router_port_name = str(row[3])

            # Find LRP with matching name AND node
            matching_lrp = None
            for lrp_info in self.lrps:
                if lrp_info['lrp_name'] == router_port_name and lrp_info['node_name'] == lsp_node:
                    matching_lrp = lrp_info
                    break

            if matching_lrp:
                self.graph.add((lsp_uri, OVNK.peerPort, matching_lrp['lrp_uri']))
                connected += 1
            else:
                print(f"  Warning: No LRP found for {router_port_name} on node {lsp_node}")

        print(f"  Connected {connected} LSP→LRP peerPort relationships")

    def create_tunnel_connections(self):
        """Create tunnel relationships between remote ports and target switches."""
        print(f"\nCreating tunnel connections from {len(self.remote_ports)} remote ports...")

        for remote_port in self.remote_ports:
            lsp_name = remote_port['lsp_name']

            # Extract target node from port name
            # Pattern: tstor-ovn-worker2 → target is ovn-worker2
            match = re.search(r'tstor-(.+)$', lsp_name)
            if not match:
                # Try other patterns
                match = re.search(r'([a-z]+-[a-z0-9-]+)$', lsp_name)

            if not match:
                continue

            target_node = match.group(1)

            # Find target switch (transit_switch on target node)
            target_switch_name = remote_port['source_switch_name']  # Usually transit_switch

            # Query for switch with matching name and discoveredOnNode
            query = f"""
                SELECT ?switch WHERE {{
                    ?switch a ovnk:LogicalSwitch ;
                            ovnk:name "{target_switch_name}" ;
                            ovnk:discoveredOnNode "{target_node}" .
                }}
            """

            results = list(self.graph.query(query))
            if results:
                target_switch_uri = results[0][0]
                lsp_uri = remote_port['lsp_uri']

                # Create tunnel relationship
                self.graph.add((lsp_uri, OVNK.tunnelsTo, target_switch_uri))
                self.stats['tunnel_connections'] += 1

                print(f"  Tunnel: {remote_port['source_node']} → {target_node}")

    def extract_acls(self, pod_name: str, node_name: str):
        """Extract ACL (Access Control List) entries."""
        output = self.ovn_nbctl(pod_name, 'list ACL')
        if not output:
            return

        current_acl = {}

        # Add empty line at end to ensure last ACL is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_acl and '_uuid' in current_acl:
                    uuid = current_acl['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_acl = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    acl_uri = RUNTIME[f"ovn/acl/{uuid}"]
                    self.graph.add((acl_uri, RDF.type, OVNK.ACL))
                    self.graph.add((acl_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((acl_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'action' in current_acl:
                        self.graph.add((acl_uri, OVNK.action, Literal(current_acl['action'])))

                    if 'direction' in current_acl:
                        self.graph.add((acl_uri, OVNK.direction, Literal(current_acl['direction'])))

                    if 'match' in current_acl:
                        self.graph.add((acl_uri, OVNK.flowMatch, Literal(current_acl['match'])))

                    if 'priority' in current_acl:
                        self.graph.add((acl_uri, OVNK.priority, Literal(int(current_acl['priority']))))

                    if 'tier' in current_acl:
                        self.graph.add((acl_uri, OVNK.tier, Literal(int(current_acl['tier']))))

                    if 'log' in current_acl:
                        self.graph.add((acl_uri, OVNK.log, Literal(current_acl['log'].lower() == 'true')))

                    # Extract external_ids (contains k8s metadata)
                    external_ids_dict = {}
                    if 'external_ids' in current_acl:
                        ext_ids = current_acl['external_ids']
                        # Parse external_ids dictionary-like string
                        import re
                        # Extract key=value pairs
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value
                            if key == 'k8s.ovn.org/name':
                                self.graph.add((acl_uri, OVNK.name, Literal(value)))
                            elif key == 'k8s.ovn.org/owner-type':
                                self.graph.add((acl_uri, OVNK.ownerType, Literal(value)))
                            elif key == 'k8s.ovn.org/id':
                                self.graph.add((acl_uri, OVNK.k8sId, Literal(value)))

                    # BRIDGE: Infer generating controller
                    controller_name = ControllerInference.infer_acl_controller(external_ids_dict)
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((acl_uri, OVNK.generatedBy, controller_uri))

                    # BRIDGE: Infer traffic flow
                    traffic_flow = ControllerInference.infer_traffic_flow('acl', {
                        'match': current_acl.get('match', ''),
                        'direction': current_acl.get('direction', '')
                    })
                    if traffic_flow:
                        from controller_inference import TRAFFIC_FLOWS
                        flow_uri = URIRef(TRAFFIC_FLOWS.get(traffic_flow, ''))
                        if flow_uri:
                            self.graph.add((acl_uri, OVNK.implementsTrafficFlow, flow_uri))

                    self.stats['acls'] += 1
                    current_acl = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['_uuid'] = parts[1].strip()
            elif line.startswith('action'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['action'] = parts[1].strip()
            elif line.startswith('direction'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['direction'] = parts[1].strip()
            elif line.startswith('match'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['match'] = parts[1].strip().strip('"')
            elif line.startswith('priority'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['priority'] = parts[1].strip()
            elif line.startswith('tier'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['tier'] = parts[1].strip()
            elif line.startswith('log') and 'log' not in current_acl:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['log'] = parts[1].strip()
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_acl['external_ids'] = parts[1].strip()

    def extract_nats(self, pod_name: str, node_name: str):
        """Extract NAT (Network Address Translation) entries."""
        output = self.ovn_nbctl(pod_name, 'list NAT')
        if not output:
            return

        current_nat = {}

        # Add empty line at end to ensure last NAT is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_nat and '_uuid' in current_nat:
                    uuid = current_nat['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_nat = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    nat_uri = RUNTIME[f"ovn/nat/{uuid}"]
                    self.graph.add((nat_uri, RDF.type, OVNK.NAT))
                    self.graph.add((nat_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((nat_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'type' in current_nat:
                        self.graph.add((nat_uri, OVNK.natType, Literal(current_nat['type'])))

                    if 'external_ip' in current_nat:
                        self.graph.add((nat_uri, OVNK.externalIP, Literal(current_nat['external_ip'])))

                    if 'logical_ip' in current_nat:
                        self.graph.add((nat_uri, OVNK.logicalIP, Literal(current_nat['logical_ip'])))

                    if 'logical_port' in current_nat and current_nat['logical_port'] != '[]':
                        self.graph.add((nat_uri, OVNK.logicalPort, Literal(current_nat['logical_port'])))

                    if 'external_port_range' in current_nat:
                        self.graph.add((nat_uri, OVNK.externalPortRange, Literal(current_nat['external_port_range'])))

                    if 'priority' in current_nat:
                        self.graph.add((nat_uri, OVNK.priority, Literal(int(current_nat['priority']))))

                    # Parse external_ids for controller inference
                    external_ids_dict = {}
                    if 'external_ids' in current_nat:
                        ext_ids = current_nat['external_ids']
                        import re
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value

                    # BRIDGE: Infer generating controller
                    controller_name = ControllerInference.infer_nat_controller(
                        external_ids_dict,
                        current_nat.get('type', '')
                    )
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((nat_uri, OVNK.generatedBy, controller_uri))

                    # BRIDGE: Infer traffic flow
                    traffic_flow = ControllerInference.infer_traffic_flow('nat', {
                        'type': current_nat.get('type', ''),
                        'external_ip': current_nat.get('external_ip', '')
                    })
                    if traffic_flow:
                        from controller_inference import TRAFFIC_FLOWS
                        flow_uri = URIRef(TRAFFIC_FLOWS.get(traffic_flow, ''))
                        if flow_uri:
                            self.graph.add((nat_uri, OVNK.implementsTrafficFlow, flow_uri))

                    self.stats['nats'] += 1
                    current_nat = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['_uuid'] = parts[1].strip()
            elif line.startswith('type') and 'type' not in current_nat:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['type'] = parts[1].strip()
            elif line.startswith('external_ip'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['external_ip'] = parts[1].strip().strip('"')
            elif line.startswith('logical_ip'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['logical_ip'] = parts[1].strip().strip('"')
            elif line.startswith('logical_port'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['logical_port'] = parts[1].strip()
            elif line.startswith('external_port_range'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['external_port_range'] = parts[1].strip().strip('"')
            elif line.startswith('priority'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_nat['priority'] = parts[1].strip()

    def extract_load_balancers(self, pod_name: str, node_name: str):
        """Extract Load_Balancer entries (K8s Services)."""
        output = self.ovn_nbctl(pod_name, 'list Load_Balancer')
        if not output:
            return

        current_lb = {}

        # Add empty line at end to ensure last LB is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_lb and '_uuid' in current_lb:
                    uuid = current_lb['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_lb = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    lb_uri = RUNTIME[f"ovn/lb/{uuid}"]
                    self.graph.add((lb_uri, RDF.type, OVNK.LoadBalancer))
                    self.graph.add((lb_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((lb_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'name' in current_lb:
                        self.graph.add((lb_uri, OVNK.name, Literal(current_lb['name'])))

                    if 'protocol' in current_lb and current_lb['protocol'] != '[]':
                        self.graph.add((lb_uri, OVNK.protocol, Literal(current_lb['protocol'])))

                    if 'vips' in current_lb and current_lb['vips'] != '{}':
                        self.graph.add((lb_uri, OVNK.vips, Literal(current_lb['vips'])))

                    # Parse external_ids (contains k8s service metadata)
                    external_ids_dict = {}
                    if 'external_ids' in current_lb:
                        ext_ids = current_lb['external_ids']
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value
                            if key == 'k8s.ovn.org/owner':
                                self.graph.add((lb_uri, OVNK.k8sOwner, Literal(value)))

                    # BRIDGE: Infer generating controller based on owner field
                    controller_name = ControllerInference.infer_load_balancer_controller(external_ids_dict)
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((lb_uri, OVNK.generatedBy, controller_uri))

                    self.stats['load_balancers'] += 1
                    current_lb = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lb['_uuid'] = parts[1].strip()
            elif line.startswith('name'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lb['name'] = parts[1].strip().strip('"')
            elif line.startswith('protocol'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lb['protocol'] = parts[1].strip()
            elif line.startswith('vips'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lb['vips'] = parts[1].strip()
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lb['external_ids'] = parts[1].strip()

    def extract_address_sets(self, pod_name: str, node_name: str):
        """Extract Address_Set entries (used by NetworkPolicy, AdminNetworkPolicy for IP address groups)."""
        output = self.ovn_nbctl(pod_name, 'list Address_Set')
        if not output:
            return

        current_as = {}

        # Add empty line at end to ensure last AddressSet is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_as and '_uuid' in current_as:
                    uuid = current_as['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_as = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    as_uri = RUNTIME[f"ovn/addressset/{uuid}"]
                    self.graph.add((as_uri, RDF.type, OVNK.AddressSet))
                    self.graph.add((as_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((as_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'name' in current_as:
                        self.graph.add((as_uri, OVNK.name, Literal(current_as['name'])))

                    if 'addresses' in current_as and current_as['addresses'] != '[]':
                        self.graph.add((as_uri, OVNK.addresses, Literal(current_as['addresses'])))

                    # Parse external_ids for controller inference
                    external_ids_dict = {}
                    if 'external_ids' in current_as:
                        ext_ids = current_as['external_ids']
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value

                    # BRIDGE: Infer generating controller based on owner-type
                    controller_name = ControllerInference.infer_address_set_controller(external_ids_dict)
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((as_uri, OVNK.generatedBy, controller_uri))

                    self.stats['address_sets'] += 1
                    current_as = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_as['_uuid'] = parts[1].strip()
            elif line.startswith('name'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_as['name'] = parts[1].strip().strip('"')
            elif line.startswith('addresses'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_as['addresses'] = parts[1].strip()
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_as['external_ids'] = parts[1].strip()

    def extract_port_groups(self, pod_name: str, node_name: str):
        """Extract Port_Group entries (used by NetworkPolicy, AdminNetworkPolicy for logical port groups)."""
        output = self.ovn_nbctl(pod_name, 'list Port_Group')
        if not output:
            return

        current_pg = {}

        # Add empty line at end to ensure last PortGroup is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_pg and '_uuid' in current_pg:
                    uuid = current_pg['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_pg = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    pg_uri = RUNTIME[f"ovn/portgroup/{uuid}"]
                    self.graph.add((pg_uri, RDF.type, OVNK.PortGroup))
                    self.graph.add((pg_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((pg_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'name' in current_pg:
                        self.graph.add((pg_uri, OVNK.name, Literal(current_pg['name'])))

                    if 'ports' in current_pg and current_pg['ports'] != '[]':
                        self.graph.add((pg_uri, OVNK.ports, Literal(current_pg['ports'])))

                    if 'acls' in current_pg and current_pg['acls'] != '[]':
                        self.graph.add((pg_uri, OVNK.acls, Literal(current_pg['acls'])))

                    # Parse external_ids for controller inference
                    external_ids_dict = {}
                    if 'external_ids' in current_pg:
                        ext_ids = current_pg['external_ids']
                        for match in re.finditer(r'([^,{}]+)=([^,{}]+)', ext_ids):
                            key = match.group(1).strip().strip('"')
                            value = match.group(2).strip().strip('"')
                            external_ids_dict[key] = value

                    # BRIDGE: Infer generating controller based on owner-type
                    controller_name = ControllerInference.infer_port_group_controller(external_ids_dict)
                    if controller_name:
                        controller_uri = ControllerInference.get_controller_uri(controller_name)
                        if controller_uri:
                            self.graph.add((pg_uri, OVNK.generatedBy, controller_uri))

                    self.stats['port_groups'] += 1
                    current_pg = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pg['_uuid'] = parts[1].strip()
            elif line.startswith('name'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pg['name'] = parts[1].strip().strip('"')
            elif line.startswith('ports'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pg['ports'] = parts[1].strip()
            elif line.startswith('acls'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pg['acls'] = parts[1].strip()
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pg['external_ids'] = parts[1].strip()

    def extract_from_node(self, pod_name: str, node_name: str):
        """Extract complete NBDB state from a single node."""
        print(f"\nExtracting from {node_name} ({pod_name})...")

        self.extract_switches(pod_name, node_name)
        self.extract_routers(pod_name, node_name)
        self.extract_acls(pod_name, node_name)
        self.extract_nats(pod_name, node_name)
        self.extract_load_balancers(pod_name, node_name)
        self.extract_address_sets(pod_name, node_name)
        self.extract_port_groups(pod_name, node_name)

        self.stats['nodes_queried'] += 1

    def extract_all(self):
        """Extract NBDB from all nodes and create interconnections."""
        nodes = self.find_ovnkube_nodes()

        if not nodes:
            print("Error: No ovnkube-node pods found", file=sys.stderr)
            return False

        print(f"\n{'='*60}")
        print(f"IC Mode NBDB Extraction v3 (UUID-based) from {len(nodes)} nodes")
        print(f"{'='*60}")

        # Extract from all nodes
        for node_info in nodes:
            self.extract_from_node(node_info['pod'], node_info['node'])

        # Create LSP→LRP peerPort connections (node-aware)
        self.create_lsp_lrp_connections()

        # Create inter-node tunnel connections
        self.create_tunnel_connections()

        # Add extraction metadata
        extraction_uri = RUNTIME["extraction/nbdb-ic-v3"]
        self.graph.add((extraction_uri, RDF.type, OVNK.Extraction))
        self.graph.add((extraction_uri, OVNK.extractedAt,
                       Literal(datetime.utcnow().isoformat(), datatype=XSD.dateTime)))
        self.graph.add((extraction_uri, OVNK.extractionMode, Literal("IC-v4-UUID-LRP")))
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
    parser = argparse.ArgumentParser(description='Extract OVN NBDB from all nodes (IC mode v3 - UUID-based)')
    parser.add_argument('--output', type=Path, required=True, help='Output TTL file')

    args = parser.parse_args()

    extractor = ICModeNBDBExtractorV3()

    if not extractor.extract_all():
        return 1

    extractor.save(args.output)
    return 0


if __name__ == '__main__':
    exit(main())
