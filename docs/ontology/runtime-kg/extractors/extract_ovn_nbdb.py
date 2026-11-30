#!/usr/bin/env python3
"""
OVN Northbound DB Extractor for Runtime Knowledge Graph
========================================================
Extracts OVN NBDB resources from must-gather and generates Neo4j Cypher statements.

Extracts:
- Logical_Switch (uuid, name, ports, other_config, external_ids)
- Logical_Switch_Port (uuid, name, addresses, type, options, external_ids)
- Logical_Router (uuid, name, ports, policies, external_ids)
- Logical_Router_Port (uuid, name, mac, networks, options)
- NAT (uuid, type, logical_ip, external_ip, external_mac)
- ACL (uuid, action, direction, match, priority, log)
- Load_Balancer (uuid, name, vips, protocol, external_ids)
- Port_Group (uuid, name, ports, acls, external_ids)

Generates Neo4j Cypher CREATE statements with relationships.

Usage:
    python3 extract_ovn_nbdb.py --input /path/to/must-gather --output ovn_nbdb.cql
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
import subprocess

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class OVNNBDBExtractor:
    """Extracts OVN Northbound DB resources and generates Cypher statements."""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.cypher_statements = []
        self.stats = {
            'logical_switches': 0,
            'logical_switch_ports': 0,
            'logical_routers': 0,
            'logical_router_ports': 0,
            'nats': 0,
            'acls': 0,
            'load_balancers': 0,
            'port_groups': 0,
            'relationships': 0,
            'errors': 0
        }
        # Track UUIDs to avoid duplicates
        self.seen_uuids: Set[str] = set()

    def extract_all(self) -> List[str]:
        """Extract all OVN NBDB resources and return Cypher statements."""
        logger.info(f"Extracting OVN NBDB resources from: {self.must_gather_path}")

        # Extract resources in dependency order
        self.extract_logical_switches()
        self.extract_logical_switch_ports()
        self.extract_logical_routers()
        self.extract_logical_router_ports()
        self.extract_nats()
        self.extract_acls()
        self.extract_load_balancers()
        self.extract_port_groups()

        # Create cross-references (LSP → Pod, etc.)
        self.create_cross_references()

        logger.info(f"Extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_stats()

        return self.cypher_statements

    def _log_stats(self):
        """Log extraction statistics."""
        logger.info("=" * 60)
        logger.info("OVN NBDB Extraction Statistics:")
        for resource_type, count in self.stats.items():
            if resource_type != 'errors' or count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")
        logger.info("=" * 60)

    def _find_nbdb_files(self, pattern: str) -> List[Path]:
        """Find OVN NBDB files matching pattern in must-gather."""
        try:
            # Common must-gather paths for NBDB data
            patterns = [
                f"**/network_logs/ovn-kubernetes/ovn-nbdb.txt",
                f"**/network_logs/ovn-kubernetes/ovnkube-master-*/nbdb.txt",
                f"**/ovn/ovn-nbdb-show.txt",
                pattern
            ]

            files = []
            for p in patterns:
                files.extend(list(self.must_gather_path.glob(p)))

            logger.debug(f"Found {len(files)} NBDB files")
            return files
        except Exception as e:
            logger.error(f"Error finding NBDB files: {e}")
            return []

    def _parse_ovn_list_output(self, content: str, table_name: str) -> List[Dict]:
        """Parse output from 'ovn-nbctl list <table>' command."""
        records = []
        current_record = {}

        for line in content.split('\n'):
            line = line.strip()
            if not line:
                if current_record:
                    records.append(current_record)
                    current_record = {}
                continue

            # Parse key-value pairs
            # Format: _uuid               : a1b2c3d4-...
            #         name                : "value"
            match = re.match(r'^(\w+)\s*:\s*(.+)$', line)
            if match:
                key = match.group(1)
                value = match.group(2).strip()

                # Clean up value
                if value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]  # Remove quotes
                elif value == '[]':
                    value = []
                elif value.startswith('[') and value.endswith(']'):
                    # Parse list - basic handling
                    value = value[1:-1].split(',')
                    value = [v.strip().strip('"') for v in value if v.strip()]

                current_record[key] = value

        if current_record:
            records.append(current_record)

        return records

    def _escape_string(self, s: str) -> str:
        """Escape string for Cypher (handle quotes, newlines)."""
        if s is None:
            return ""
        return str(s).replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"').replace("\n", "\\n")

    def _json_string(self, obj: Any) -> str:
        """Convert Python object to JSON string for storage in Neo4j."""
        return json.dumps(obj) if obj else "{}"

    def _safe_uuid(self, uuid: str) -> str:
        """Ensure UUID is valid and not already seen."""
        if not uuid or uuid in self.seen_uuids:
            return None
        self.seen_uuids.add(uuid)
        return uuid

    def extract_logical_switches(self):
        """Extract Logical_Switch resources."""
        logger.info("Extracting Logical_Switches...")

        # In a real must-gather, we'd parse from ovn-nbctl output files
        # For now, we'll look for JSON dumps or parse text output
        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-logical-switch.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                switches = self._parse_ovn_list_output(content, "Logical_Switch")

                for switch in switches:
                    uuid = self._safe_uuid(switch.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = switch.get('name', '')
                    if not name:
                        logger.warning(f"Logical_Switch without name: {uuid}")
                        continue

                    ports = self._json_string(switch.get('ports', []))
                    other_config = self._json_string(switch.get('other_config', {}))
                    external_ids = self._json_string(switch.get('external_ids', {}))

                    cypher = f"""CREATE (ls:LogicalSwitch {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  ports: '{self._escape_string(ports)}',
  other_config: '{self._escape_string(other_config)}',
  external_ids: '{self._escape_string(external_ids)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['logical_switches'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_logical_switch_ports(self):
        """Extract Logical_Switch_Port resources."""
        logger.info("Extracting Logical_Switch_Ports...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-logical-switch-port.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                ports = self._parse_ovn_list_output(content, "Logical_Switch_Port")

                for port in ports:
                    uuid = self._safe_uuid(port.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = port.get('name', '')
                    if not name:
                        logger.warning(f"Logical_Switch_Port without name: {uuid}")
                        continue

                    addresses = self._json_string(port.get('addresses', []))
                    port_type = port.get('type', '')
                    options = self._json_string(port.get('options', {}))
                    external_ids = self._json_string(port.get('external_ids', {}))
                    enabled = port.get('enabled', True)

                    cypher = f"""CREATE (lsp:LogicalSwitchPort {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  addresses: '{self._escape_string(addresses)}',
  type: '{self._escape_string(port_type)}',
  options: '{self._escape_string(options)}',
  external_ids: '{self._escape_string(external_ids)}',
  enabled: {str(enabled).lower()}
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['logical_switch_ports'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_logical_routers(self):
        """Extract Logical_Router resources."""
        logger.info("Extracting Logical_Routers...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-logical-router.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                routers = self._parse_ovn_list_output(content, "Logical_Router")

                for router in routers:
                    uuid = self._safe_uuid(router.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = router.get('name', '')
                    if not name:
                        logger.warning(f"Logical_Router without name: {uuid}")
                        continue

                    ports = self._json_string(router.get('ports', []))
                    policies = self._json_string(router.get('policies', []))
                    external_ids = self._json_string(router.get('external_ids', {}))
                    options = self._json_string(router.get('options', {}))

                    cypher = f"""CREATE (lr:LogicalRouter {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  ports: '{self._escape_string(ports)}',
  policies: '{self._escape_string(policies)}',
  external_ids: '{self._escape_string(external_ids)}',
  options: '{self._escape_string(options)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['logical_routers'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_logical_router_ports(self):
        """Extract Logical_Router_Port resources."""
        logger.info("Extracting Logical_Router_Ports...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-logical-router-port.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                ports = self._parse_ovn_list_output(content, "Logical_Router_Port")

                for port in ports:
                    uuid = self._safe_uuid(port.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = port.get('name', '')
                    if not name:
                        logger.warning(f"Logical_Router_Port without name: {uuid}")
                        continue

                    mac = port.get('mac', '')
                    networks = self._json_string(port.get('networks', []))
                    options = self._json_string(port.get('options', {}))
                    external_ids = self._json_string(port.get('external_ids', {}))

                    cypher = f"""CREATE (lrp:LogicalRouterPort {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  mac: '{self._escape_string(mac)}',
  networks: '{self._escape_string(networks)}',
  options: '{self._escape_string(options)}',
  external_ids: '{self._escape_string(external_ids)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['logical_router_ports'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_nats(self):
        """Extract NAT resources."""
        logger.info("Extracting NAT rules...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-nat.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                nats = self._parse_ovn_list_output(content, "NAT")

                for nat in nats:
                    uuid = self._safe_uuid(nat.get('_uuid', ''))
                    if not uuid:
                        continue

                    nat_type = nat.get('type', '')
                    logical_ip = nat.get('logical_ip', '')
                    external_ip = nat.get('external_ip', '')
                    external_mac = nat.get('external_mac', '')
                    logical_port = nat.get('logical_port', '')
                    external_ids = self._json_string(nat.get('external_ids', {}))

                    cypher = f"""CREATE (nat:NAT {{
  uuid: '{self._escape_string(uuid)}',
  type: '{self._escape_string(nat_type)}',
  logical_ip: '{self._escape_string(logical_ip)}',
  external_ip: '{self._escape_string(external_ip)}',
  external_mac: '{self._escape_string(external_mac)}',
  logical_port: '{self._escape_string(logical_port)}',
  external_ids: '{self._escape_string(external_ids)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['nats'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_acls(self):
        """Extract ACL resources."""
        logger.info("Extracting ACLs...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-acl.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                acls = self._parse_ovn_list_output(content, "ACL")

                for acl in acls:
                    uuid = self._safe_uuid(acl.get('_uuid', ''))
                    if not uuid:
                        continue

                    action = acl.get('action', '')
                    direction = acl.get('direction', '')
                    match = acl.get('match', '')
                    priority = acl.get('priority', 0)
                    log = acl.get('log', False)
                    severity = acl.get('severity', '')
                    external_ids = self._json_string(acl.get('external_ids', {}))

                    cypher = f"""CREATE (acl:ACL {{
  uuid: '{self._escape_string(uuid)}',
  action: '{self._escape_string(action)}',
  direction: '{self._escape_string(direction)}',
  match: '{self._escape_string(match)}',
  priority: {priority},
  log: {str(log).lower()},
  severity: '{self._escape_string(severity)}',
  external_ids: '{self._escape_string(external_ids)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['acls'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_load_balancers(self):
        """Extract Load_Balancer resources."""
        logger.info("Extracting Load_Balancers...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-load-balancer.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                lbs = self._parse_ovn_list_output(content, "Load_Balancer")

                for lb in lbs:
                    uuid = self._safe_uuid(lb.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = lb.get('name', '')
                    vips = self._json_string(lb.get('vips', {}))
                    protocol = lb.get('protocol', '')
                    external_ids = self._json_string(lb.get('external_ids', {}))
                    options = self._json_string(lb.get('options', {}))

                    cypher = f"""CREATE (lb:LoadBalancer {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  vips: '{self._escape_string(vips)}',
  protocol: '{self._escape_string(protocol)}',
  external_ids: '{self._escape_string(external_ids)}',
  options: '{self._escape_string(options)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['load_balancers'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_port_groups(self):
        """Extract Port_Group resources."""
        logger.info("Extracting Port_Groups...")

        nbdb_files = self._find_nbdb_files("**/ovn-nbctl-list-port-group.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                port_groups = self._parse_ovn_list_output(content, "Port_Group")

                for pg in port_groups:
                    uuid = self._safe_uuid(pg.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = pg.get('name', '')
                    ports = self._json_string(pg.get('ports', []))
                    acls = self._json_string(pg.get('acls', []))
                    external_ids = self._json_string(pg.get('external_ids', {}))

                    cypher = f"""CREATE (pg:PortGroup {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  ports: '{self._escape_string(ports)}',
  acls: '{self._escape_string(acls)}',
  external_ids: '{self._escape_string(external_ids)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['port_groups'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def create_cross_references(self):
        """Create relationships between NBDB resources and K8s resources."""
        logger.info("Creating cross-references...")

        # LSP → Pod matching by name pattern
        # Pattern: <namespace>_<pod-name>
        # Example: default_nginx-abc123 → Pod{namespace: "default", name: "nginx-abc123"}

        # Note: This would require parsing LSP names and matching to pods
        # For now, we create a placeholder relationship query

        relationship = """// Link Logical_Switch_Port to Pod by name pattern
// Pattern: LSP.name = "<namespace>_<pod-name>"
// Example: "default_nginx-abc123" → Pod{namespace: "default", name: "nginx-abc123"}
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS '_'
WITH lsp, split(lsp.name, '_') AS parts
WHERE size(parts) >= 2
WITH lsp, parts[0] AS namespace,
     substring(lsp.name, size(parts[0]) + 1, size(lsp.name)) AS pod_name
MATCH (p:Pod {namespace: namespace, name: pod_name})
MERGE (p)-[:MAPPED_TO]->(lsp);

// Link Logical_Switch_Port to Logical_Switch
// This requires parsing the 'ports' array in Logical_Switch
// For now, we create a basic pattern
MATCH (lsp:LogicalSwitchPort)
MATCH (ls:LogicalSwitch)
WHERE ls.ports CONTAINS lsp.uuid
CREATE (lsp)-[:ATTACHED_TO]->(ls);

// Link Logical_Router_Port to Logical_Router
MATCH (lrp:LogicalRouterPort)
MATCH (lr:LogicalRouter)
WHERE lr.ports CONTAINS lrp.uuid
CREATE (lrp)-[:ATTACHED_TO]->(lr);

// Link NAT to Logical_Router
// NATs are typically attached to routers via external_ids
MATCH (nat:NAT)
MATCH (lr:LogicalRouter)
WHERE lr.external_ids CONTAINS nat.uuid OR nat.external_ids CONTAINS lr.uuid
CREATE (lr)-[:HAS_NAT]->(nat);

// Link ACL to Port_Group
MATCH (acl:ACL)
MATCH (pg:PortGroup)
WHERE pg.acls CONTAINS acl.uuid
CREATE (pg)-[:HAS_ACL]->(acl);

// Link Load_Balancer to Logical_Switch
// LBs are attached to switches via external_ids or options
MATCH (lb:LoadBalancer)
MATCH (ls:LogicalSwitch)
WHERE ls.external_ids CONTAINS lb.uuid OR lb.external_ids CONTAINS ls.uuid
CREATE (ls)-[:HAS_LOAD_BALANCER]->(lb);
"""

        self.cypher_statements.append(relationship)
        self.stats['relationships'] += 1


def main():
    parser = argparse.ArgumentParser(
        description='Extract OVN NBDB resources from must-gather for Neo4j knowledge graph'
    )
    parser.add_argument(
        '--input',
        required=True,
        type=Path,
        help='Path to must-gather directory'
    )
    parser.add_argument(
        '--output',
        required=True,
        type=Path,
        help='Output file for Cypher statements (.cql)'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    # Validate input path
    if not args.input.exists():
        logger.error(f"Must-gather path does not exist: {args.input}")
        sys.exit(1)

    if not args.input.is_dir():
        logger.error(f"Must-gather path is not a directory: {args.input}")
        sys.exit(1)

    # Extract resources
    extractor = OVNNBDBExtractor(args.input)
    cypher_statements = extractor.extract_all()

    # Write output
    logger.info(f"Writing Cypher statements to: {args.output}")
    with open(args.output, 'w') as f:
        f.write("// OVN Northbound DB Extraction\n")
        f.write(f"// Source: {args.input}\n")
        f.write(f"// Generated: {__file__}\n")
        f.write("//\n\n")

        for statement in cypher_statements:
            f.write(statement)
            f.write("\n\n")

    logger.info(f"✓ Successfully wrote {len(cypher_statements)} Cypher statements")
    logger.info(f"✓ Output file: {args.output}")

    if extractor.stats['errors'] > 0:
        logger.warning(f"⚠ Completed with {extractor.stats['errors']} errors")
        sys.exit(1)
    else:
        logger.info("✓ Extraction completed successfully with no errors")


if __name__ == '__main__':
    main()
