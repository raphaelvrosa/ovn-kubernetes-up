# ABOUT: NB table extraction for Logical_Router_Policy, Logical_Router_Static_Route, Address_Set, QoS and
# ABOUT: Load_Balancer_Group, mixed into the NBDB extractor; rows carry zone, owner and referenced address sets.

import logging
import re
from typing import Dict, Iterator, List, Tuple

logger = logging.getLogger(__name__)

NETWORK_KEY = "network"

# An address set is referenced in a match as $<name>; OVN-Kubernetes names are a<hash>.
_ADDRESS_SET_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_.]*)")


def address_sets(match: str) -> List[str]:
    """Return the address set names a match expression references, in order, without duplicates."""
    return list(dict.fromkeys(_ADDRESS_SET_RE.findall(match or "")))


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class OVNNBDBTablesMixin:
    """Extraction of the NB tables EgressIP, route advertisements and services write.

    The host class (OVNNBDBExtractor) provides the dump helpers, stats and
    cypher_statements.
    """

    def _rows(self, dump_name: str, table: str) -> Iterator[Tuple[str, str, Dict]]:
        """Yield (zone, uuid, record) for every new row of a table dump; count unreadable files."""
        for file_path in self._find_dump_files(f"**/{dump_name}"):
            try:
                content = file_path.read_text()
            except OSError as e:
                logger.error(f"Error reading {file_path}: {e}")
                self.stats['errors'] += 1
                continue
            zone = self._zone(file_path)
            for record in self._parse_ovn_list_output(content, table):
                uuid = self._safe_uuid(record.get('_uuid', ''))
                if uuid:
                    yield zone, uuid, record

    def _common(self, zone: str, uuid: str, record: Dict) -> str:
        """Cypher properties every row of these tables carries: identity, zone, owner and network."""
        owner = self._owner(record)
        network = self._parse_map(record.get('external_ids', {})).get(NETWORK_KEY, '')
        return f"""  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  owner_type: '{self._escape_string(owner['owner_type'])}',
  owner_name: '{self._escape_string(owner['owner_name'])}',
  owner_controller: '{self._escape_string(owner['owner_controller'])}',
  network: '{self._escape_string(network)}',
  external_ids: '{self._escape_string(self._json_string(record.get('external_ids', {})))}'"""

    def _scalar(self, value) -> str:
        """Return an optional scalar column as a string ('' when unset)."""
        if isinstance(value, list):
            return value[0] if len(value) == 1 else ''
        return value or ''

    def extract_router_policies(self):
        """Extract Logical_Router_Policy rows (EgressIP reroute and no-reroute policies, ...)."""
        for zone, uuid, policy in self._rows("ovn-nbctl-list-logical-router-policy.txt", "Logical_Router_Policy"):
            match = policy.get('match', '')
            self.cypher_statements.append(f"""CREATE (p:LogicalRouterPolicy {{
{self._common(zone, uuid, policy)},
  priority: {_int(policy.get('priority'))},
  match: '{self._escape_string(match)}',
  action: '{self._escape_string(policy.get('action', ''))}',
  nexthops: {self._cypher_list(self._uuid_list(policy.get('nexthops', [])))},
  options: '{self._escape_string(self._json_string(policy.get('options', {})))}',
  pkt_mark: '{self._escape_string(self._parse_map(policy.get('options', {})).get('pkt_mark', ''))}',
  address_sets: {self._cypher_list(address_sets(match))}
}});""")
            self.stats['router_policies'] += 1

    def extract_static_routes(self):
        """Extract Logical_Router_Static_Route rows (gateway, management port, imported BGP routes, ...)."""
        for zone, uuid, route in self._rows("ovn-nbctl-list-logical-router-static-route.txt",
                                            "Logical_Router_Static_Route"):
            self.cypher_statements.append(f"""CREATE (r:LogicalRouterStaticRoute {{
{self._common(zone, uuid, route)},
  ip_prefix: '{self._escape_string(route.get('ip_prefix', ''))}',
  nexthop: '{self._escape_string(route.get('nexthop', ''))}',
  output_port: '{self._escape_string(self._scalar(route.get('output_port')))}',
  policy: '{self._escape_string(self._scalar(route.get('policy')))}',
  route_table: '{self._escape_string(route.get('route_table', ''))}'
}});""")
            self.stats['static_routes'] += 1

    def extract_address_sets(self):
        """Extract Address_Set rows."""
        for zone, uuid, address_set in self._rows("ovn-nbctl-list-address-set.txt", "Address_Set"):
            self.cypher_statements.append(f"""CREATE (a:AddressSet {{
{self._common(zone, uuid, address_set)},
  name: '{self._escape_string(address_set.get('name', ''))}',
  addresses: {self._cypher_list(self._uuid_list(address_set.get('addresses', [])))}
}});""")
            self.stats['address_sets'] += 1

    def extract_qos(self):
        """Extract QoS rows (EgressIP reply marking, EgressQoS, NetworkQoS)."""
        for zone, uuid, qos in self._rows("ovn-nbctl-list-qos.txt", "QoS"):
            match = qos.get('match', '')
            self.cypher_statements.append(f"""CREATE (q:QoS {{
{self._common(zone, uuid, qos)},
  priority: {_int(qos.get('priority'))},
  direction: '{self._escape_string(qos.get('direction', ''))}',
  match: '{self._escape_string(match)}',
  action: '{self._escape_string(qos.get('action', ''))}',
  bandwidth: '{self._escape_string(qos.get('bandwidth', ''))}',
  address_sets: {self._cypher_list(address_sets(match))}
}});""")
            self.stats['qos_rules'] += 1

    def extract_load_balancer_groups(self):
        """Extract Load_Balancer_Group rows, through which switches and routers share load balancers."""
        for zone, uuid, group in self._rows("ovn-nbctl-list-load-balancer-group.txt", "Load_Balancer_Group"):
            self.cypher_statements.append(f"""CREATE (g:LoadBalancerGroup {{
  uuid: '{self._escape_string(uuid)}',
  zone: '{self._escape_string(zone)}',
  name: '{self._escape_string(group.get('name', ''))}',
  load_balancer: {self._cypher_list(self._uuid_list(group.get('load_balancer', [])))}
}});""")
            self.stats['load_balancer_groups'] += 1
