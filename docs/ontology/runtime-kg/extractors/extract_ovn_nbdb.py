#!/usr/bin/env python3
# ABOUT: Extracts OVN Northbound DB tables from ovn-nbctl list dumps in a must-gather
# ABOUT: and emits Neo4j Cypher CREATE statements plus cross-reference statements.
"""
OVN Northbound DB Extractor for Runtime Knowledge Graph
========================================================
Extracts OVN NBDB resources from must-gather and generates Neo4j Cypher statements.

Extracts:
- Logical_Switch (uuid, name, ports, load_balancer, load_balancer_group, qos_rules, other_config, external_ids)
- Logical_Switch_Port (uuid, name, addresses, ips, type, options, router_port, external_ids)
- Logical_Router (uuid, name, ports, load_balancer, load_balancer_group, nat, policies, static_routes,
  external_ids)
- Logical_Router_Port (uuid, name, mac, networks, options, peer)
- NAT (uuid, type, logical_ip, external_ip, external_mac, owner_type, owner_name, owner_controller)
- ACL (uuid, action, direction, match, priority, log, owner_type, owner_name, owner_controller,
  address_sets)
- Load_Balancer (uuid, name, vips, backend_ips, protocol, owner, kind, external_ids)
- Port_Group (uuid, name, ports, acls, owner_type, owner_name, owner_controller, external_ids)
- Logical_Router_Policy, Logical_Router_Static_Route, Address_Set, QoS and
  Load_Balancer_Group (ovn_nbdb_tables.py)

Generates Neo4j Cypher CREATE statements with relationships.

Usage:
    python3 extract_ovn_nbdb.py --input /path/to/must-gather --output ovn_nbdb.cql
"""

import logging
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extractors.cli import run_extractor_cli
from extractors.ovn_cross_references import NBDB_CROSS_REFERENCES
from extractors.ovn_dump import LB_KIND_KEY, LB_OWNER_KEY, OVNDumpExtractor, lb_backend_ips, lsp_ips
from extractors.ovn_nbdb_tables import OVNNBDBTablesMixin, address_sets

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class OVNNBDBExtractor(OVNNBDBTablesMixin, OVNDumpExtractor):
    """Extracts OVN Northbound DB resources and generates Cypher statements."""

    DB_NAME = 'NBDB'
    DUMP_PATTERNS = [
        "**/network_logs/ovn-kubernetes/ovn-nbdb.txt",
        "**/network_logs/ovn-kubernetes/ovnkube-master-*/nbdb.txt",
        "**/ovn/ovn-nbdb-show.txt",
    ]

    def __init__(self, must_gather_path: Path):
        super().__init__(must_gather_path)
        self.stats = {
            'logical_switches': 0,
            'logical_switch_ports': 0,
            'logical_routers': 0,
            'logical_router_ports': 0,
            'nats': 0,
            'acls': 0,
            'load_balancers': 0,
            'port_groups': 0,
            'router_policies': 0,
            'static_routes': 0,
            'address_sets': 0,
            'qos_rules': 0,
            'load_balancer_groups': 0,
            'relationships': 0,
            'errors': 0
        }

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
        self.extract_router_policies()
        self.extract_static_routes()
        self.extract_address_sets()
        self.extract_qos()
        self.extract_load_balancer_groups()

        # Create cross-references (LSP → Pod, etc.)
        self.create_cross_references()

        logger.info(f"Extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_stats()

        return self.cypher_statements

    def extract_logical_switches(self):
        """Extract Logical_Switch resources."""
        logger.info("Extracting Logical_Switches...")

        # In a real must-gather, we'd parse from ovn-nbctl output files
        # For now, we'll look for JSON dumps or parse text output
        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-logical-switch.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(name)}',
  ports: '{self._escape_string(ports)}',
  load_balancer: {self._cypher_list(self._uuid_list(switch.get('load_balancer', [])))},
  load_balancer_group: {self._cypher_list(self._uuid_list(switch.get('load_balancer_group', [])))},
  qos_rules: {self._cypher_list(self._uuid_list(switch.get('qos_rules', [])))},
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-logical-switch-port.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
                    router_port = self._parse_map(port.get('options', {})).get('router-port', '')

                    cypher = f"""CREATE (lsp:LogicalSwitchPort {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(name)}',
  addresses: '{self._escape_string(addresses)}',
  ips: {self._cypher_list(lsp_ips(port.get('addresses', [])))},
  type: '{self._escape_string(port_type)}',
  options: '{self._escape_string(options)}',
  router_port: '{self._escape_string(router_port)}',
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-logical-router.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
                    external_ids = self._json_string(router.get('external_ids', {}))
                    options = self._json_string(router.get('options', {}))

                    cypher = f"""CREATE (lr:LogicalRouter {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(name)}',
  ports: '{self._escape_string(ports)}',
  load_balancer: {self._cypher_list(self._uuid_list(router.get('load_balancer', [])))},
  nat: {self._cypher_list(self._uuid_list(router.get('nat', [])))},
  load_balancer_group: {self._cypher_list(self._uuid_list(router.get('load_balancer_group', [])))},
  policies: {self._cypher_list(self._uuid_list(router.get('policies', [])))},
  static_routes: {self._cypher_list(self._uuid_list(router.get('static_routes', [])))},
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-logical-router-port.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
                    peer = self._reference(port.get('peer', ''))

                    cypher = f"""CREATE (lrp:LogicalRouterPort {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(name)}',
  mac: '{self._escape_string(mac)}',
  networks: '{self._escape_string(networks)}',
  options: '{self._escape_string(options)}',
  peer: '{self._escape_string(peer)}',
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-nat.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
                    owner = self._owner(nat)

                    cypher = f"""CREATE (nat:NAT {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  type: '{self._escape_string(nat_type)}',
  logical_ip: '{self._escape_string(logical_ip)}',
  external_ip: '{self._escape_string(external_ip)}',
  external_mac: '{self._escape_string(external_mac)}',
  logical_port: '{self._escape_string(logical_port)}',
  owner_type: '{self._escape_string(owner['owner_type'])}',
  owner_name: '{self._escape_string(owner['owner_name'])}',
  owner_controller: '{self._escape_string(owner['owner_controller'])}',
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-acl.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
                    owner = self._owner(acl)

                    cypher = f"""CREATE (acl:ACL {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  action: '{self._escape_string(action)}',
  direction: '{self._escape_string(direction)}',
  match: '{self._escape_string(match)}',
  priority: {priority},
  log: {str(log).lower()},
  severity: '{self._escape_string(severity)}',
  owner_type: '{self._escape_string(owner['owner_type'])}',
  owner_name: '{self._escape_string(owner['owner_name'])}',
  owner_controller: '{self._escape_string(owner['owner_controller'])}',
  address_sets: {self._cypher_list(address_sets(match))},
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-load-balancer.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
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
                    lb_ids = self._parse_map(lb.get('external_ids', {}))
                    backend_ips = lb_backend_ips(self._parse_map(lb.get('vips', {})))

                    cypher = f"""CREATE (lb:LoadBalancer {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(name)}',
  vips: '{self._escape_string(vips)}',
  backend_ips: {self._cypher_list(backend_ips)},
  protocol: '{self._escape_string(protocol)}',
  owner: '{self._escape_string(lb_ids.get(LB_OWNER_KEY, ''))}',
  kind: '{self._escape_string(lb_ids.get(LB_KIND_KEY, ''))}',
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

        nbdb_files = self._find_dump_files("**/ovn-nbctl-list-port-group.txt")

        for file_path in nbdb_files:
            try:
                content = file_path.read_text()
                zone = self._zone(file_path)
                port_groups = self._parse_ovn_list_output(content, "Port_Group")

                for pg in port_groups:
                    uuid = self._safe_uuid(pg.get('_uuid', ''))
                    if not uuid:
                        continue

                    name = pg.get('name', '')
                    ports = self._json_string(pg.get('ports', []))
                    acls = self._json_string(pg.get('acls', []))
                    external_ids = self._json_string(pg.get('external_ids', {}))
                    owner = self._owner(pg)

                    cypher = f"""CREATE (pg:PortGroup {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(name)}',
  ports: '{self._escape_string(ports)}',
  acls: '{self._escape_string(acls)}',
  owner_type: '{self._escape_string(owner['owner_type'])}',
  owner_name: '{self._escape_string(owner['owner_name'])}',
  owner_controller: '{self._escape_string(owner['owner_controller'])}',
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
        self.cypher_statements.append(NBDB_CROSS_REFERENCES)
        self.stats['relationships'] += 1


def main():
    run_extractor_cli(OVNNBDBExtractor, 'Extract OVN NBDB resources from must-gather for Neo4j knowledge graph',
                      'OVN Northbound DB Extraction')


if __name__ == '__main__':
    main()
