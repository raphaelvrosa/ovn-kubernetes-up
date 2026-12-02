#!/usr/bin/env python3
# ABOUT: Base class for the OVN NBDB/SBDB must-gather extractors: finds ovn-nbctl/ovn-sbctl
# ABOUT: "list <table>" dumps, parses their records and escapes values for Cypher.

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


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

    def _safe_uuid(self, uuid: str) -> Optional[str]:
        """Return uuid if it is set and not seen before, else None."""
        if not uuid or uuid in self.seen_uuids:
            return None
        self.seen_uuids.add(uuid)
        return uuid
