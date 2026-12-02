#!/usr/bin/env python3
# ABOUT: Extracts OVN Southbound DB tables from ovn-sbctl list dumps in a must-gather
# ABOUT: and emits Neo4j Cypher CREATE statements plus cross-reference statements.
"""
OVN Southbound DB Extractor for Runtime Knowledge Graph
========================================================
Extracts OVN SBDB resources from must-gather and generates Neo4j Cypher statements.

Extracts:
- Port_Binding (uuid, logical_port, chassis, datapath, type, tunnel_key, mac)
- Datapath_Binding (uuid, tunnel_key, external_ids, load_balancers)
- Chassis (uuid, name, hostname, encaps, other_config)
- Encap (uuid, chassis_name, type, ip): the tunnel endpoint of a chassis
- MAC_Binding (uuid, logical_port, mac, ip, datapath)
- Logical_Flow (uuid, pipeline, table_id, priority, stage_name, source, match, actions, datapaths),
  when the must-gather holds it; datapaths resolves a Logical_DP_Group to its datapaths

Generates Neo4j Cypher CREATE statements with relationships.

Usage:
    python3 extract_ovn_sbdb.py --input /path/to/must-gather --output ovn_sbdb.cql
"""

import logging
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extractors.cli import run_extractor_cli
from extractors.ovn_cross_references import SBDB_CROSS_REFERENCES
from extractors.ovn_dump import OVNDumpExtractor

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class OVNSBDBExtractor(OVNDumpExtractor):
    """Extracts OVN Southbound DB resources and generates Cypher statements."""

    DB_NAME = 'SBDB'
    DUMP_PATTERNS = [
        "**/network_logs/ovn-kubernetes/ovn-sbdb.txt",
        "**/network_logs/ovn-kubernetes/ovnkube-master-*/sbdb.txt",
        "**/ovn/ovn-sbdb-show.txt",
    ]

    def __init__(self, must_gather_path: Path):
        super().__init__(must_gather_path)
        self.stats = {
            'port_bindings': 0,
            'datapath_bindings': 0,
            'chassis': 0,
            'encaps': 0,
            'mac_bindings': 0,
            'logical_flows': 0,
            'relationships': 0,
            'errors': 0
        }

    def extract_all(self) -> List[str]:
        """Extract all OVN SBDB resources and return Cypher statements."""
        logger.info(f"Extracting OVN SBDB resources from: {self.must_gather_path}")

        # Extract resources in dependency order
        self.extract_chassis()
        self.extract_encaps()
        self.extract_datapath_bindings()
        self.extract_port_bindings()
        self.extract_mac_bindings()
        self.extract_logical_flows()

        # Create cross-references
        self.create_cross_references()

        logger.info(f"Extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_stats()

        return self.cypher_statements

    def extract_chassis(self):
        """Extract Chassis resources (nodes running OVN)."""
        logger.info("Extracting Chassis...")

        sbdb_files = self._find_dump_files("**/ovn-sbctl-list-chassis.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
  zone: '{self._escape_string(zone)}',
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

    def extract_encaps(self):
        """Extract Encap rows: the tunnel type and IP each chassis is reached on."""
        logger.info("Extracting Encaps...")

        for file_path in self._find_dump_files("**/ovn-sbctl-list-encap.txt"):
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
                for encap in self._parse_ovn_list_output(content, "Encap"):
                    uuid = self._safe_uuid(encap.get('_uuid', ''))
                    if not uuid:
                        continue
                    self.cypher_statements.append(f"""CREATE (e:Encap {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  chassis_name: '{self._escape_string(encap.get('chassis_name', ''))}',
  type: '{self._escape_string(encap.get('type', ''))}',
  ip: '{self._escape_string(encap.get('ip', ''))}'
}});""")
                    self.stats['encaps'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def extract_datapath_bindings(self):
        """Extract Datapath_Binding resources (logical to physical datapath mapping)."""
        logger.info("Extracting Datapath_Bindings...")

        sbdb_files = self._find_dump_files("**/ovn-sbctl-list-datapath-binding.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
  zone: '{self._escape_string(zone)}',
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

        sbdb_files = self._find_dump_files("**/ovn-sbctl-list-port-binding.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
                port_bindings = self._parse_ovn_list_output(content, "Port_Binding")

                for pb in port_bindings:
                    uuid = self._safe_uuid(pb.get('_uuid', ''))
                    if not uuid:
                        continue

                    logical_port = pb.get('logical_port', '')
                    if not logical_port:
                        logger.warning(f"Port_Binding without logical_port: {uuid}")
                        continue

                    chassis = self._reference(pb.get('chassis', ''))
                    datapath = self._reference(pb.get('datapath', ''))
                    port_type = pb.get('type', '')
                    tunnel_key = pb.get('tunnel_key', 0)
                    mac = self._json_string(pb.get('mac', []))
                    external_ids = self._json_string(pb.get('external_ids', {}))
                    options = self._json_string(pb.get('options', {}))

                    cypher = f"""CREATE (pb:PortBinding {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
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

        sbdb_files = self._find_dump_files("**/ovn-sbctl-list-mac-binding.txt")

        for file_path in sbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
                mac_bindings = self._parse_ovn_list_output(content, "MAC_Binding")

                for mb in mac_bindings:
                    uuid = self._safe_uuid(mb.get('_uuid', ''))
                    if not uuid:
                        continue

                    logical_port = mb.get('logical_port', '')
                    mac = mb.get('mac', '')
                    ip = mb.get('ip', '')
                    datapath = self._reference(mb.get('datapath', ''))

                    cypher = f"""CREATE (mb:MACBinding {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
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

    def _dp_groups(self) -> dict:
        """Return {(zone, group uuid): [datapath uuids]} from the Logical_DP_Group dumps."""
        groups = {}
        for file_path in self._find_dump_files("**/ovn-sbctl-list-logical-dp-group.txt"):
            zone = self._zone(file_path)
            for group in self._parse_ovn_list_output(file_path.read_text(), "Logical_DP_Group"):
                groups[(zone, group.get('_uuid', ''))] = self._uuid_list(group.get('datapaths', []))
        return groups

    def extract_logical_flows(self):
        """Extract Logical_Flow rows; the collector dumps them only with --logical-flows."""
        logger.info("Extracting Logical_Flows...")
        flow_files = self._find_dump_files("**/ovn-sbctl-list-logical-flow.txt")
        if not flow_files:
            return
        try:
            groups = self._dp_groups()
        except OSError as e:
            logger.error(f"Error reading Logical_DP_Group dumps: {e}")
            self.stats['errors'] += 1
            groups = {}

        for file_path in flow_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
                for flow in self._parse_ovn_list_output(content, "Logical_Flow"):
                    uuid = self._safe_uuid(flow.get('_uuid', ''))
                    if not uuid:
                        continue
                    datapath = self._reference(flow.get('logical_datapath', ''))
                    group = self._reference(flow.get('logical_dp_group', ''))
                    datapaths = [datapath] if datapath else groups.get((zone, group), [])
                    external_ids = self._parse_map(flow.get('external_ids', {}))

                    self.cypher_statements.append(f"""CREATE (lf:LogicalFlow {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  pipeline: '{self._escape_string(flow.get('pipeline', ''))}',
  table_id: {int(flow.get('table_id', 0) or 0)},
  priority: {int(flow.get('priority', 0) or 0)},
  stage_name: '{self._escape_string(external_ids.get('stage-name', ''))}',
  source: '{self._escape_string(external_ids.get('source', ''))}',
  match: '{self._escape_string(flow.get('match', ''))}',
  actions: '{self._escape_string(flow.get('actions', ''))}',
  logical_dp_group: '{self._escape_string(group)}',
  datapaths: {self._cypher_list(datapaths)}
}});""")
                    self.stats['logical_flows'] += 1

            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                self.stats['errors'] += 1

    def create_cross_references(self):
        """Create relationships between SBDB resources and NBDB/K8s resources."""
        logger.info("Creating cross-references...")
        self.cypher_statements.append(SBDB_CROSS_REFERENCES)
        self.stats['relationships'] += 1


def main():
    run_extractor_cli(OVNSBDBExtractor, 'Extract OVN SBDB resources from must-gather for Neo4j knowledge graph',
                      'OVN Southbound DB Extraction')


if __name__ == '__main__':
    main()
