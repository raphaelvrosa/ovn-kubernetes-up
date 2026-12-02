#!/usr/bin/env python3
# ABOUT: Reference only: extracts OVN Southbound tables from a live interconnect-mode cluster
# ABOUT: via ovn-sbctl into RDF (Turtle); to be ported onto the must-gather pipeline.
"""
IC Mode OVN SBDB Extractor v2 - Complete Extraction with UUID-based URIs
=========================================================================
Extracts complete OVN SBDB state from ALL nodes in IC mode.

Extracts:
- Chassis (with UUID and encap references)
- Port_Binding (LSP→Chassis mappings)
- Datapath_Binding (NBDB↔SBDB linkage via nb_uuid)
- Encap (Geneve tunnel endpoints)

All entities use UUID-based URIs to preserve per-node isolation.

Usage:
    python3 extract_live_sbdb_ic_v2.py --output sbdb-runtime.ttl
"""

import argparse
import json
import subprocess
import sys
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
# Base for instance IRIs only (pods, switches, ...); classes and properties are ovnk: terms.
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")
OVN = Namespace("http://ovn.org/")

class ICModeSBDBExtractorV2:
    """Extracts complete OVN SBDB state from all nodes with UUID-based deduplication."""

    def __init__(self):
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('ovn', OVN)

        # UUID-based tracking
        self.processed_uuids: Set[str] = set()

        # Track chassis name → row UUID mapping for Encap linking
        self.chassis_name_to_uuid: Dict[str, str] = {}

        self.stats = {
            'nodes_queried': 0,
            'chassis': 0,
            'port_bindings': 0,
            'datapath_bindings': 0,
            'encaps': 0,
            'mac_bindings': 0,
            'multicast_groups': 0,
            'logical_flows': 0,
            'address_sets': 0,
            'port_groups': 0,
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
                return None
            return result.stdout.strip()
        except Exception as e:
            self.stats['errors'] += 1
            return None

    def extract_chassis(self, pod_name: str, node_name: str):
        """Extract chassis with UUID and encap references."""
        output = self.ovn_sbctl(pod_name, 'list Chassis')
        if not output:
            return

        current_chassis = {}

        # Add empty line at end to ensure last chassis is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_chassis and '_uuid' in current_chassis:
                    uuid = current_chassis['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_chassis = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    chassis_uri = RUNTIME[f"ovn/chassis/{uuid}"]
                    self.graph.add((chassis_uri, RDF.type, OVNK.Chassis))
                    self.graph.add((chassis_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((chassis_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'chassis_name' in current_chassis:
                        self.graph.add((chassis_uri, OVNK.chassisName, Literal(current_chassis['chassis_name'])))

                    if 'hostname' in current_chassis:
                        self.graph.add((chassis_uri, OVNK.hostname, Literal(current_chassis['hostname'])))

                    # Track chassis name → row UUID mapping for Encap linking
                    if 'chassis_name' in current_chassis:
                        self.chassis_name_to_uuid[current_chassis['chassis_name']] = uuid

                    self.stats['chassis'] += 1
                    current_chassis = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_chassis['_uuid'] = parts[1].strip()
            elif line.startswith('hostname'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_chassis['hostname'] = parts[1].strip().strip('"')
            elif line.startswith('name') and 'chassis_name' not in current_chassis:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_chassis['chassis_name'] = parts[1].strip().strip('"')

    def extract_encaps(self, pod_name: str, node_name: str):
        """Extract Geneve tunnel encapsulations."""
        output = self.ovn_sbctl(pod_name, 'list Encap')
        if not output:
            return

        current_encap = {}

        # Add empty line at end to ensure last encap is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_encap and '_uuid' in current_encap:
                    uuid = current_encap['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_encap = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    encap_uri = RUNTIME[f"ovn/encap/{uuid}"]
                    self.graph.add((encap_uri, RDF.type, OVNK.Encap))
                    self.graph.add((encap_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((encap_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'type' in current_encap:
                        self.graph.add((encap_uri, OVNK.encapType, Literal(current_encap['type'])))

                    if 'ip' in current_encap:
                        self.graph.add((encap_uri, OVNK.ip, Literal(current_encap['ip'])))

                    # Link to chassis (lookup row UUID from chassis name)
                    if 'chassis_name' in current_encap:
                        chassis_name = current_encap['chassis_name']
                        # Lookup row UUID from chassis name
                        chassis_row_uuid = self.chassis_name_to_uuid.get(chassis_name)
                        if chassis_row_uuid:
                            chassis_uri = RUNTIME[f"ovn/chassis/{chassis_row_uuid}"]
                            self.graph.add((encap_uri, OVNK.encapOf, chassis_uri))

                    self.stats['encaps'] += 1
                    current_encap = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_encap['_uuid'] = parts[1].strip()
            elif line.startswith('chassis_name'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_encap['chassis_name'] = parts[1].strip().strip('"')
            elif line.startswith('ip'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_encap['ip'] = parts[1].strip().strip('"')
            elif line.startswith('type') and 'encapType' not in current_encap:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_encap['type'] = parts[1].strip().strip('"')

    def extract_datapath_bindings(self, pod_name: str, node_name: str):
        """Extract datapath bindings (NBDB↔SBDB linkage)."""
        output = self.ovn_sbctl(pod_name, 'list Datapath_Binding')
        if not output:
            return

        current_dp = {}

        # Add empty line at end to ensure last datapath is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_dp and '_uuid' in current_dp:
                    uuid = current_dp['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_dp = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    dp_uri = RUNTIME[f"ovn/datapath/{uuid}"]
                    self.graph.add((dp_uri, RDF.type, OVNK.DatapathBinding))
                    self.graph.add((dp_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((dp_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'tunnel_key' in current_dp:
                        self.graph.add((dp_uri, OVNK.tunnelKey, Literal(int(current_dp['tunnel_key']))))

                    if 'type' in current_dp:
                        self.graph.add((dp_uri, OVNK.datapathType, Literal(current_dp['type'])))

                    # Critical: link to NBDB entity via nb_uuid
                    if 'nb_uuid' in current_dp:
                        nb_uuid = current_dp['nb_uuid']
                        nb_type = current_dp.get('type', '')

                        if nb_type == 'logical-switch':
                            nbdb_uri = RUNTIME[f"ovn/ls/{nb_uuid}"]
                        elif nb_type == 'logical-router':
                            nbdb_uri = RUNTIME[f"ovn/lr/{nb_uuid}"]
                        else:
                            nbdb_uri = RUNTIME[f"ovn/entity/{nb_uuid}"]

                        self.graph.add((dp_uri, OVNK.datapathOf, nbdb_uri))

                    self.stats['datapath_bindings'] += 1
                    current_dp = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_dp['_uuid'] = parts[1].strip()
            elif line.startswith('nb_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_dp['nb_uuid'] = parts[1].strip()
            elif line.startswith('tunnel_key'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_dp['tunnel_key'] = parts[1].strip()
            elif line.startswith('type') and 'datapathType' not in current_dp:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_dp['type'] = parts[1].strip().strip('"')

    def extract_port_bindings(self, pod_name: str, node_name: str):
        """Extract port bindings (LSP→Chassis mappings)."""
        output = self.ovn_sbctl(pod_name, 'list Port_Binding')
        if not output:
            return

        current_pb = {}

        # Add empty line at end to ensure last port binding is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_pb and '_uuid' in current_pb:
                    uuid = current_pb['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_pb = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    pb_uri = RUNTIME[f"ovn/portbinding/{uuid}"]
                    self.graph.add((pb_uri, RDF.type, OVNK.PortBinding))
                    self.graph.add((pb_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((pb_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'logical_port' in current_pb:
                        self.graph.add((pb_uri, OVNK.logicalPort, Literal(current_pb['logical_port'])))

                    if 'mac' in current_pb:
                        self.graph.add((pb_uri, OVNK.mac, Literal(current_pb['mac'])))

                    if 'type' in current_pb:
                        self.graph.add((pb_uri, OVNK.portType, Literal(current_pb['type'])))

                    if 'tunnel_key' in current_pb:
                        self.graph.add((pb_uri, OVNK.tunnelKey, Literal(int(current_pb['tunnel_key']))))

                    # Link to Chassis (if bound)
                    if 'chassis' in current_pb and current_pb['chassis']:
                        chassis_uuid = current_pb['chassis']
                        chassis_uri = RUNTIME[f"ovn/chassis/{chassis_uuid}"]
                        self.graph.add((pb_uri, OVNK.boundTo, chassis_uri))

                    # Link to Datapath_Binding
                    if 'datapath' in current_pb and current_pb['datapath']:
                        dp_uuid = current_pb['datapath']
                        dp_uri = RUNTIME[f"ovn/datapath/{dp_uuid}"]
                        self.graph.add((pb_uri, OVNK.inDatapath, dp_uri))

                    # Link to NBDB LSP by logical_port name
                    if 'logical_port' in current_pb:
                        lsp_name = current_pb['logical_port']
                        # We'll link via logical_port name - linker will resolve to UUID
                        self.graph.add((pb_uri, OVNK.bindsLogicalPort, Literal(lsp_name)))

                    self.stats['port_bindings'] += 1
                    current_pb = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pb['_uuid'] = parts[1].strip()
            elif line.startswith('logical_port'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pb['logical_port'] = parts[1].strip().strip('"')
            elif line.startswith('chassis') and 'chassis' not in current_pb:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract UUID from chassis reference
                    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    if match:
                        current_pb['chassis'] = match.group(1)
            elif line.startswith('datapath'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract UUID from datapath reference
                    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    if match:
                        current_pb['datapath'] = match.group(1)
            elif line.startswith('mac'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pb['mac'] = parts[1].strip()
            elif line.startswith('tunnel_key'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pb['tunnel_key'] = parts[1].strip()
            elif line.startswith('type') and 'portType' not in current_pb:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_pb['type'] = parts[1].strip().strip('"')

    def extract_mac_bindings(self, pod_name: str, node_name: str):
        """Extract MAC bindings (ARP/ND cache)."""
        output = self.ovn_sbctl(pod_name, 'list MAC_Binding')
        if not output:
            return

        current_mb = {}

        # Add empty line at end to ensure last MAC binding is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_mb and '_uuid' in current_mb:
                    uuid = current_mb['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_mb = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    mb_uri = RUNTIME[f"ovn/macbinding/{uuid}"]
                    self.graph.add((mb_uri, RDF.type, OVNK.MACBinding))
                    self.graph.add((mb_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((mb_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'ip' in current_mb:
                        self.graph.add((mb_uri, OVNK.ip, Literal(current_mb['ip'])))

                    if 'mac' in current_mb:
                        self.graph.add((mb_uri, OVNK.mac, Literal(current_mb['mac'])))

                    if 'logical_port' in current_mb:
                        self.graph.add((mb_uri, OVNK.onLogicalPort, Literal(current_mb['logical_port'])))

                    if 'timestamp' in current_mb:
                        self.graph.add((mb_uri, OVNK.timestamp, Literal(int(current_mb['timestamp']))))

                    # Link to Datapath_Binding
                    if 'datapath' in current_mb and current_mb['datapath']:
                        dp_uuid = current_mb['datapath']
                        dp_uri = RUNTIME[f"ovn/datapath/{dp_uuid}"]
                        self.graph.add((mb_uri, OVNK.inDatapath, dp_uri))

                    self.stats['mac_bindings'] += 1
                    current_mb = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mb['_uuid'] = parts[1].strip()
            elif line.startswith('datapath'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract UUID from datapath reference
                    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    if match:
                        current_mb['datapath'] = match.group(1)
            elif line.startswith('ip'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mb['ip'] = parts[1].strip().strip('"')
            elif line.startswith('logical_port'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mb['logical_port'] = parts[1].strip()
            elif line.startswith('mac'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mb['mac'] = parts[1].strip().strip('"')
            elif line.startswith('timestamp'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mb['timestamp'] = parts[1].strip()

    def extract_multicast_groups(self, pod_name: str, node_name: str):
        """Extract multicast groups (broadcast/multicast flood domains)."""
        output = self.ovn_sbctl(pod_name, 'list Multicast_Group')
        if not output:
            return

        current_mg = {}

        # Add empty line at end to ensure last multicast group is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_mg and '_uuid' in current_mg:
                    uuid = current_mg['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_mg = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    mg_uri = RUNTIME[f"ovn/multicastgroup/{uuid}"]
                    self.graph.add((mg_uri, RDF.type, OVNK.MulticastGroup))
                    self.graph.add((mg_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((mg_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'name' in current_mg:
                        self.graph.add((mg_uri, OVNK.name, Literal(current_mg['name'])))

                    if 'tunnel_key' in current_mg:
                        self.graph.add((mg_uri, OVNK.tunnelKey, Literal(int(current_mg['tunnel_key']))))

                    # Link to Datapath_Binding
                    if 'datapath' in current_mg and current_mg['datapath']:
                        dp_uuid = current_mg['datapath']
                        dp_uri = RUNTIME[f"ovn/datapath/{dp_uuid}"]
                        self.graph.add((mg_uri, OVNK.inDatapath, dp_uri))

                    # Link to Port_Bindings (for each port UUID in ports list)
                    if 'ports' in current_mg:
                        for port_uuid in current_mg['ports']:
                            pb_uri = RUNTIME[f"ovn/portbinding/{port_uuid}"]
                            self.graph.add((mg_uri, OVNK.containsPort, pb_uri))

                    self.stats['multicast_groups'] += 1
                    current_mg = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mg['_uuid'] = parts[1].strip()
            elif line.startswith('datapath'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract UUID from datapath reference
                    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    if match:
                        current_mg['datapath'] = match.group(1)
            elif line.startswith('name'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mg['name'] = parts[1].strip()
            elif line.startswith('ports'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract all UUIDs from ports array: [uuid1, uuid2, ...]
                    port_uuids = re.findall(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    current_mg['ports'] = port_uuids
            elif line.startswith('tunnel_key'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_mg['tunnel_key'] = parts[1].strip()

    def extract_logical_flows(self, pod_name: str, node_name: str):
        """Extract logical flows (OVN packet processing pipeline)."""
        output = self.ovn_sbctl(pod_name, 'list Logical_Flow')
        if not output:
            return

        current_lf = {}

        # Add empty line at end to ensure last logical flow is processed
        for line in (output + '\n\n').split('\n'):
            line = line.strip()
            if not line:
                if current_lf and '_uuid' in current_lf:
                    uuid = current_lf['_uuid']

                    # UUID-based deduplication
                    if uuid in self.processed_uuids:
                        current_lf = {}
                        continue

                    self.processed_uuids.add(uuid)

                    # UUID-based URI
                    lf_uri = RUNTIME[f"ovn/logicalflow/{uuid}"]
                    self.graph.add((lf_uri, RDF.type, OVNK.LogicalFlow))
                    self.graph.add((lf_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((lf_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'match' in current_lf:
                        self.graph.add((lf_uri, OVNK.flowMatch, Literal(current_lf['match'])))

                    if 'actions' in current_lf:
                        self.graph.add((lf_uri, OVNK.actions, Literal(current_lf['actions'])))

                    if 'pipeline' in current_lf:
                        self.graph.add((lf_uri, OVNK.pipeline, Literal(current_lf['pipeline'])))

                    if 'priority' in current_lf:
                        self.graph.add((lf_uri, OVNK.priority, Literal(int(current_lf['priority']))))

                    if 'table_id' in current_lf:
                        self.graph.add((lf_uri, OVNK.tableId, Literal(int(current_lf['table_id']))))

                    if 'stage_name' in current_lf:
                        self.graph.add((lf_uri, OVNK.stageName, Literal(current_lf['stage_name'])))

                    # Link to Datapath_Binding (if logical_datapath set)
                    if 'logical_datapath' in current_lf and current_lf['logical_datapath']:
                        dp_uuid = current_lf['logical_datapath']
                        dp_uri = RUNTIME[f"ovn/datapath/{dp_uuid}"]
                        self.graph.add((lf_uri, OVNK.appliedTo, dp_uri))

                    # Store logical_dp_group reference for future use
                    if 'logical_dp_group' in current_lf and current_lf['logical_dp_group']:
                        self.graph.add((lf_uri, OVNK.logicalDpGroup, Literal(current_lf['logical_dp_group'])))

                    self.stats['logical_flows'] += 1
                    current_lf = {}
                continue

            if line.startswith('_uuid'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lf['_uuid'] = parts[1].strip()
            elif line.startswith('logical_datapath'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract UUID from logical_datapath reference (if present)
                    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    if match:
                        current_lf['logical_datapath'] = match.group(1)
            elif line.startswith('logical_dp_group'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract UUID from logical_dp_group reference (if present)
                    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', value)
                    if match:
                        current_lf['logical_dp_group'] = match.group(1)
            elif line.startswith('match'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lf['match'] = parts[1].strip().strip('"')
            elif line.startswith('actions'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lf['actions'] = parts[1].strip().strip('"')
            elif line.startswith('pipeline'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lf['pipeline'] = parts[1].strip()
            elif line.startswith('priority'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lf['priority'] = parts[1].strip()
            elif line.startswith('table_id'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    current_lf['table_id'] = parts[1].strip()
            elif line.startswith('external_ids'):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    value = parts[1].strip()
                    # Extract stage-name from external_ids
                    stage_match = re.search(r'stage-name=([^\s,}]+)', value)
                    if stage_match:
                        current_lf['stage_name'] = stage_match.group(1)

    def extract_address_sets(self, pod_name: str, node_name: str):
        """Extract address sets (ACL address references)."""
        output = self.ovn_sbctl(pod_name, 'list Address_Set')
        if not output:
            return

        current_as = {}

        # Add empty line at end to ensure last address set is processed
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
                    self.graph.add((as_uri, RDF.type, OVNK.SBAddressSet))
                    self.graph.add((as_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((as_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'name' in current_as:
                        self.graph.add((as_uri, OVNK.name, Literal(current_as['name'])))

                    # Store addresses as comma-separated literal
                    if 'addresses' in current_as:
                        for addr in current_as['addresses']:
                            self.graph.add((as_uri, OVNK.address, Literal(addr)))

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
                    value = parts[1].strip()
                    # Extract addresses from array: ["addr1", "addr2", ...]
                    addresses = re.findall(r'"([^"]+)"', value)
                    current_as['addresses'] = addresses

    def extract_port_groups(self, pod_name: str, node_name: str):
        """Extract port groups (ACL port group references)."""
        output = self.ovn_sbctl(pod_name, 'list Port_Group')
        if not output:
            return

        current_pg = {}

        # Add empty line at end to ensure last port group is processed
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
                    self.graph.add((pg_uri, RDF.type, OVNK.SBPortGroup))
                    self.graph.add((pg_uri, OVNK.uuid, Literal(uuid)))
                    self.graph.add((pg_uri, OVNK.discoveredOnNode, Literal(node_name)))

                    if 'name' in current_pg:
                        self.graph.add((pg_uri, OVNK.name, Literal(current_pg['name'])))

                    # Store port names for linking to Port_Binding
                    if 'ports' in current_pg:
                        for port_name in current_pg['ports']:
                            self.graph.add((pg_uri, OVNK.includesPort, Literal(port_name)))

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
                    value = parts[1].strip()
                    # Extract port names from array: [port1, port2, ...]
                    # Port names are NOT quoted in Port_Group.ports
                    port_names = re.findall(r'([a-zA-Z0-9_\-]+)', value.strip('[]'))
                    current_pg['ports'] = port_names

    def extract_from_node(self, pod_name: str, node_name: str):
        """Extract complete SBDB state from a single node."""
        print(f"\nExtracting SBDB from {node_name} ({pod_name})...")

        # Phase 1: Independent extractions
        self.extract_chassis(pod_name, node_name)
        self.extract_encaps(pod_name, node_name)
        self.extract_datapath_bindings(pod_name, node_name)

        # Phase 2: Depends on Phase 1 (Datapath_Binding)
        self.extract_port_bindings(pod_name, node_name)
        self.extract_mac_bindings(pod_name, node_name)
        self.extract_logical_flows(pod_name, node_name)
        self.extract_address_sets(pod_name, node_name)

        # Phase 3: Depends on Phase 2 (Port_Binding)
        self.extract_multicast_groups(pod_name, node_name)
        self.extract_port_groups(pod_name, node_name)

        self.stats['nodes_queried'] += 1

    def extract_all(self):
        """Extract SBDB from all nodes."""
        nodes = self.find_ovnkube_nodes()

        if not nodes:
            print("Error: No ovnkube-node pods found", file=sys.stderr)
            return False

        print(f"\n{'='*60}")
        print(f"IC Mode SBDB Extraction v2 (UUID-based) from {len(nodes)} nodes")
        print(f"{'='*60}")

        for node_info in nodes:
            self.extract_from_node(node_info['pod'], node_info['node'])

        # Add extraction metadata
        extraction_uri = RUNTIME["extraction/sbdb-ic-v2"]
        self.graph.add((extraction_uri, RDF.type, OVNK.Extraction))
        self.graph.add((extraction_uri, OVNK.extractedAt,
                       Literal(datetime.utcnow().isoformat(), datatype=XSD.dateTime)))
        self.graph.add((extraction_uri, OVNK.extractionMode, Literal("IC-v2-UUID")))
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
    parser = argparse.ArgumentParser(description='Extract OVN SBDB from all nodes (IC mode v2 - UUID-based)')
    parser.add_argument('--output', type=Path, required=True, help='Output TTL file')

    args = parser.parse_args()

    extractor = ICModeSBDBExtractorV2()

    if not extractor.extract_all():
        return 1

    extractor.save(args.output)
    return 0


if __name__ == '__main__':
    exit(main())
