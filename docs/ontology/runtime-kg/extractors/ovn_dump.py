#!/usr/bin/env python3
# ABOUT: Base class for the OVN NBDB/SBDB must-gather extractors: finds ovn-nbctl/ovn-sbctl
# ABOUT: "list <table>" dumps, parses their records and escapes values for Cypher.

import ipaddress
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

logger = logging.getLogger(__name__)

# external_ids keys OVN-Kubernetes writes (go-controller/pkg/libovsdb/ops/db_object_ids.go
# and go-controller/pkg/types/const.go).
OWNER_TYPE_KEY = "k8s.ovn.org/owner-type"
OWNER_NAME_KEY = "k8s.ovn.org/name"
OWNER_CONTROLLER_KEY = "k8s.ovn.org/owner-controller"
LB_OWNER_KEY = "k8s.ovn.org/owner"
LB_KIND_KEY = "k8s.ovn.org/kind"


def _ip_or_none(text: str) -> Optional[str]:
    """Return text as a compressed IP address, or None if it is not one."""
    try:
        return ipaddress.ip_address(text).compressed
    except ValueError:
        return None


def lsp_ips(addresses: Any) -> List[str]:
    """Return the IP addresses in a Logical_Switch_Port addresses column.

    Each entry is "<mac> <ip> [<ip>...]"; the keywords router, unknown and
    dynamic carry no static address and yield nothing.
    """
    if not isinstance(addresses, list):
        return []
    ips = []
    for entry in addresses:
        for token in entry.split()[1:]:
            ip = _ip_or_none(token.split('/')[0])
            if ip and ip not in ips:
                ips.append(ip)
    return ips


def _backend_ip(backend: str) -> Optional[str]:
    """Return the IP of one load balancer backend: ip, ip:port or [ipv6]:port."""
    if backend.startswith('['):
        return _ip_or_none(backend[1:].split(']')[0])
    if backend.count(':') == 1:
        return _ip_or_none(backend.split(':')[0])
    return _ip_or_none(backend)


def lb_backend_ips(vips: Dict[str, str]) -> List[str]:
    """Return every backend IP of a Load_Balancer vips map, once, in order.

    A VIP with no endpoints has an empty backend list, and node port templates
    use ^variables resolved per chassis; neither yields an address.
    """
    ips = []
    for backends in vips.values():
        for backend in backends.split(','):
            ip = _backend_ip(backend.strip())
            if ip and ip not in ips:
                ips.append(ip)
    return ips


class OVNDumpExtractor:
    """
    Shared parsing for extractors that read 'ovn-nbctl list' / 'ovn-sbctl list' output.

    Subclasses set DUMP_PATTERNS (whole-database dump files searched for every
    table) and DB_NAME, and keep a seen_uuids set so that a row found in more
    than one file is emitted once.
    """

    DUMP_PATTERNS: List[str] = []
    DB_NAME = ""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.cypher_statements: List[str] = []
        self.seen_uuids: Set[str] = set()

    def _log_stats(self):
        """Log extraction statistics."""
        logger.info("=" * 60)
        logger.info(f"OVN {self.DB_NAME} Extraction Statistics:")
        for resource_type, count in self.stats.items():
            if resource_type != 'errors' or count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")
        logger.info("=" * 60)

    def _find_dump_files(self, pattern: str) -> List[Path]:
        """Find the whole-database dumps plus the per-table files matching pattern."""
        try:
            files = []
            for p in self.DUMP_PATTERNS + [pattern]:
                files.extend(list(self.must_gather_path.glob(p)))

            logger.debug(f"Found {len(files)} {self.DB_NAME} files")
            return files
        except Exception as e:
            logger.error(f"Error finding {self.DB_NAME} files: {e}")
            return []

    def _parse_ovn_list_output(self, content: str, table_name: str) -> List[Dict]:
        """Parse output from 'ovn-nbctl list <table>' / 'ovn-sbctl list <table>'."""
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

    def _uuid_list(self, value: Any) -> List[str]:
        """Return a set-of-references column as a list of UUIDs.

        The list parser gives a list for "[a, b]" and "[]"; a lone value it
        leaves as a string.
        """
        if isinstance(value, list):
            return [v for v in value if v]
        return [value] if value else []

    def _cypher_list(self, values: Iterable[str]) -> str:
        """Render strings as a Cypher list literal."""
        return '[' + ', '.join(f"'{self._escape_string(v)}'" for v in values) + ']'

    def _parse_map(self, value: Any) -> Dict[str, str]:
        """Parse an OVSDB map as ovn-*ctl list prints it, e.g. {a=b, "k8s.ovn.org/name"="x,y"}.

        The list parser keeps a map as its raw text. Keys and values are bare
        words or double-quoted strings with backslash escapes; a quoted value
        may contain commas. Anything that is not a {...} string gives {}.
        """
        if not isinstance(value, str) or not (value.startswith('{') and value.endswith('}')):
            return {}
        result: Dict[str, str] = {}
        key: Optional[str] = None
        token: List[str] = []
        quoted = escaped = False
        for char in value[1:-1] + ',':
            if quoted:
                if escaped:
                    token.append(char)
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == '"':
                    quoted = False
                else:
                    token.append(char)
            elif char == '"':
                quoted = True
            elif char == '=' and key is None:
                key, token = ''.join(token).strip(), []
            elif char == ',':
                if key is not None:
                    result[key] = ''.join(token).strip()
                key, token = None, []
            else:
                token.append(char)
        return result

    def _owner(self, record: Dict) -> Dict[str, str]:
        """Return the k8s.ovn.org owner-type, name and owner-controller external IDs of a row ('' when unset)."""
        external_ids = self._parse_map(record.get('external_ids', {}))
        return {'owner_type': external_ids.get(OWNER_TYPE_KEY, ''),
                'owner_name': external_ids.get(OWNER_NAME_KEY, ''),
                'owner_controller': external_ids.get(OWNER_CONTROLLER_KEY, '')}

    def _zone(self, file_path: Path) -> str:
        """Return the zone of a dump file: the node directory under network_logs/ovn-kubernetes/.

        In interconnect mode every node runs its own NBDB and SBDB, so the
        collector stores each node's dumps in network_logs/ovn-kubernetes/<node>/.
        A dump stored anywhere else belongs to no known zone and gets ''.
        """
        parts = file_path.parent.parts
        if len(parts) >= 3 and parts[-3:-1] == ("network_logs", "ovn-kubernetes"):
            return parts[-1]
        return ""

    def _reference(self, value) -> str:
        """Return an optional single-row reference column as a UUID string, or ''.

        ovn-*ctl prints an unset optional reference as [], which the list
        parser turns into an empty list.
        """
        if isinstance(value, list):
            return value[0] if len(value) == 1 else ""
        return value or ""

    def _safe_uuid(self, uuid: str) -> Optional[str]:
        """Return uuid if it is set and not seen before, else None."""
        if not uuid or uuid in self.seen_uuids:
            return None
        self.seen_uuids.add(uuid)
        return uuid
