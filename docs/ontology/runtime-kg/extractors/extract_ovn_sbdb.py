#!/usr/bin/env python3
"""
OVN Southbound DB Extractor for Runtime Knowledge Graph
========================================================
Extracts OVN SBDB resources from must-gather and generates Neo4j Cypher statements.

Extracts:
- Port_Binding (uuid, logical_port, chassis, datapath, type, tunnel_key, mac)
- Datapath_Binding (uuid, tunnel_key, external_ids, load_balancers)
- Chassis (uuid, name, hostname, encaps, other_config)
- MAC_Binding (uuid, logical_port, mac, ip, datapath)

Generates Neo4j Cypher CREATE statements with relationships.

Usage:
    python3 extract_ovn_sbdb.py --input /path/to/must-gather --output ovn_sbdb.cql
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Dict, List, Any, Optional, Set

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class OVNSBDBExtractor:
    """Extracts OVN Southbound DB resources and generates Cypher statements."""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.cypher_statements = []
        self.stats = {
            'port_bindings': 0,
            'datapath_bindings': 0,
            'chassis': 0,
            'mac_bindings': 0,
            'relationships': 0,
            'errors': 0
        }
        # Track UUIDs to avoid duplicates
        self.seen_uuids: Set[str] = set()

    def extract_all(self) -> List[str]:
        """Extract all OVN SBDB resources and return Cypher statements."""
        logger.info(f"Extracting OVN SBDB resources from: {self.must_gather_path}")

        # Extract resources in dependency order
        self.extract_chassis()
        self.extract_datapath_bindings()
        self.extract_port_bindings()
        self.extract_mac_bindings()

        # Create cross-references
        self.create_cross_references()

        logger.info(f"Extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_stats()

        return self.cypher_statements

    def _log_stats(self):
        """Log extraction statistics."""
        logger.info("=" * 60)
        logger.info("OVN SBDB Extraction Statistics:")
        for resource_type, count in self.stats.items():
            if resource_type != 'errors' or count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")
        logger.info("=" * 60)

    def _find_sbdb_files(self, pattern: str) -> List[Path]:
        """Find OVN SBDB files matching pattern in must-gather."""
        try:
            # Common must-gather paths for SBDB data
            patterns = [
                f"**/network_logs/ovn-kubernetes/ovn-sbdb.txt",
                f"**/network_logs/ovn-kubernetes/ovnkube-master-*/sbdb.txt",
                f"**/ovn/ovn-sbdb-show.txt",
                pattern
            ]

            files = []
            for p in patterns:
                files.extend(list(self.must_gather_path.glob(p)))

            logger.debug(f"Found {len(files)} SBDB files")
            return files
        except Exception as e:
            logger.error(f"Error finding SBDB files: {e}")
            return []

    def _parse_ovn_list_output(self, content: str, table_name: str) -> List[Dict]:
        """Parse output from 'ovn-sbctl list <table>' command."""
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

    def extract_chassis(self):
        """Extract Chassis resources (nodes running OVN)."""
        logger.info("Extracting Chassis...")

        sbdb_files = self._find_sbdb_files("**/ovn-sbctl-list-chassis.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                chassis_list = self._parse_ovn_list_output(content, "Chassis")

                for chassis in chassis_list:
                    uuid = self._safe_uuid(chassis.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = chassis.get('name', '')
                    hostname = chassis.get('hostname', '')

                    if not name:
                        logger.warning(f"Chassis without name: {uuid}")
                        continue

                    encaps = self._json_string(chassis.get('encaps', []))
                    other_config = self._json_string(chassis.get('other_config', {}))
                    external_ids = self._json_string(chassis.get('external_ids', {}))

                    cypher = f"""CREATE (ch:Chassis {{
  uuid: '{self._escape_string(uuid)}',
  name: '{self._escape_string(name)}',
  hostname: '{self._escape_string(hostname)}',
  encaps: '{self._escape_string(encaps)}',
  other_config: '{self._escape_string(other_config)}',
  external_ids: '{self._escape_string(external_ids)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['chassis'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_datapath_bindings(self):
        """Extract Datapath_Binding resources (logical to physical datapath mapping)."""
        logger.info("Extracting Datapath_Bindings...")

        sbdb_files = self._find_sbdb_files("**/ovn-sbctl-list-datapath-binding.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                datapaths = self._parse_ovn_list_output(content, "Datapath_Binding")

                for dp in datapaths:
                    uuid = self._safe_uuid(dp.get('_uuid', ''))
                    if not uuid:
                        continue

                    tunnel_key = dp.get('tunnel_key', 0)
                    external_ids = self._json_string(dp.get('external_ids', {}))
                    load_balancers = self._json_string(dp.get('load_balancers', []))

                    cypher = f"""CREATE (dp:DatapathBinding {{
  uuid: '{self._escape_string(uuid)}',
  tunnel_key: {tunnel_key},
  external_ids: '{self._escape_string(external_ids)}',
  load_balancers: '{self._escape_string(load_balancers)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['datapath_bindings'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_port_bindings(self):
        """Extract Port_Binding resources (logical port to physical location binding)."""
        logger.info("Extracting Port_Bindings...")

        sbdb_files = self._find_sbdb_files("**/ovn-sbctl-list-port-binding.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                port_bindings = self._parse_ovn_list_output(content, "Port_Binding")

                for pb in port_bindings:
                    uuid = self._safe_uuid(pb.get('_uuid', ''))
                    if not uuid:
                        continue

                    logical_port = pb.get('logical_port', '')
                    if not logical_port:
                        logger.warning(f"Port_Binding without logical_port: {uuid}")
                        continue

                    chassis = pb.get('chassis', '')
                    datapath = pb.get('datapath', '')
                    port_type = pb.get('type', '')
                    tunnel_key = pb.get('tunnel_key', 0)
                    mac = self._json_string(pb.get('mac', []))
                    external_ids = self._json_string(pb.get('external_ids', {}))
                    options = self._json_string(pb.get('options', {}))

                    cypher = f"""CREATE (pb:PortBinding {{
  uuid: '{self._escape_string(uuid)}',
  logical_port: '{self._escape_string(logical_port)}',
  chassis: '{self._escape_string(chassis)}',
  datapath: '{self._escape_string(datapath)}',
  type: '{self._escape_string(port_type)}',
  tunnel_key: {tunnel_key},
  mac: '{self._escape_string(mac)}',
  external_ids: '{self._escape_string(external_ids)}',
  options: '{self._escape_string(options)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['port_bindings'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_mac_bindings(self):
        """Extract MAC_Binding resources (ARP/ND cache)."""
        logger.info("Extracting MAC_Bindings...")

        sbdb_files = self._find_sbdb_files("**/ovn-sbctl-list-mac-binding.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                mac_bindings = self._parse_ovn_list_output(content, "MAC_Binding")

                for mb in mac_bindings:
                    uuid = self._safe_uuid(mb.get('_uuid', ''))
                    if not uuid:
                        continue

                    logical_port = mb.get('logical_port', '')
                    mac = mb.get('mac', '')
                    ip = mb.get('ip', '')
                    datapath = mb.get('datapath', '')

                    cypher = f"""CREATE (mb:MACBinding {{
  uuid: '{self._escape_string(uuid)}',
  logical_port: '{self._escape_string(logical_port)}',
  mac: '{self._escape_string(mac)}',
  ip: '{self._escape_string(ip)}',
  datapath: '{self._escape_string(datapath)}'
}});"""

                    self.cypher_statements.append(cypher)
                    self.stats['mac_bindings'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def create_cross_references(self):
        """Create relationships between SBDB resources and NBDB/K8s resources."""
        logger.info("Creating cross-references...")

        # Port_Binding → Logical_Switch_Port by logical_port name
        # Chassis → Node by hostname
        # Port_Binding → Chassis by chassis UUID
        # Port_Binding → Datapath_Binding by datapath UUID

        relationship = """// Link Port_Binding to Logical_Switch_Port by logical_port name
// Port_Binding.logical_port = Logical_Switch_Port.name
MATCH (pb:PortBinding)
MATCH (lsp:LogicalSwitchPort {name: pb.logical_port})
CREATE (pb)-[:BINDS]->(lsp);

// Link Port_Binding to Chassis by chassis UUID
MATCH (pb:PortBinding)
WHERE pb.chassis <> ''
MATCH (ch:Chassis {uuid: pb.chassis})
CREATE (pb)-[:ON_CHASSIS]->(ch);

// Link Port_Binding to Datapath_Binding by datapath UUID
MATCH (pb:PortBinding)
WHERE pb.datapath <> ''
MATCH (dp:DatapathBinding {uuid: pb.datapath})
CREATE (pb)-[:HAS_DATAPATH]->(dp);

// Link Chassis to Node by hostname
// Chassis.hostname matches Node.metadata.name
MATCH (ch:Chassis)
WHERE ch.hostname <> ''
MATCH (n:Node {name: ch.hostname})
CREATE (ch)-[:RUNS_ON]->(n);

// Link MAC_Binding to Port_Binding by logical_port
MATCH (mb:MACBinding)
WHERE mb.logical_port <> ''
MATCH (pb:PortBinding {logical_port: mb.logical_port})
CREATE (mb)-[:BINDS_TO]->(pb);

// Link MAC_Binding to Datapath_Binding by datapath UUID
MATCH (mb:MACBinding)
WHERE mb.datapath <> ''
MATCH (dp:DatapathBinding {uuid: mb.datapath})
CREATE (mb)-[:IN_DATAPATH]->(dp);

// Link Datapath_Binding to Logical_Switch by external_ids
// Datapath external_ids contain logical-switch UUID
MATCH (dp:DatapathBinding)
WHERE dp.external_ids CONTAINS 'logical-switch'
MATCH (ls:LogicalSwitch)
WHERE dp.external_ids CONTAINS ls.uuid
CREATE (dp)-[:BINDS]->(ls);

// Link Datapath_Binding to Logical_Router by external_ids
// Datapath external_ids contain logical-router UUID
MATCH (dp:DatapathBinding)
WHERE dp.external_ids CONTAINS 'logical-router'
MATCH (lr:LogicalRouter)
WHERE dp.external_ids CONTAINS lr.uuid
CREATE (dp)-[:BINDS]->(lr);
"""

        self.cypher_statements.append(relationship)
        self.stats['relationships'] += 1


def main():
    parser = argparse.ArgumentParser(
        description='Extract OVN SBDB resources from must-gather for Neo4j knowledge graph'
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
    extractor = OVNSBDBExtractor(args.input)
    cypher_statements = extractor.extract_all()

    # Write output
    logger.info(f"Writing Cypher statements to: {args.output}")
    with open(args.output, 'w') as f:
        f.write("// OVN Southbound DB Extraction\n")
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
