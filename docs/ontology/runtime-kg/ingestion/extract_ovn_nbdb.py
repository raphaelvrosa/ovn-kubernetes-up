#!/usr/bin/env python3
"""
OVN NBDB Extractor
==================
Extract OVN Northbound Database information from must-gather.

Parses OVSDB JSON format to extract:
- Logical Switch Ports (LSPs)
- Logical Switches
- Logical Routers
- ACLs
- Load Balancers
- Port Groups

Usage:
    python3 extract_ovn_nbdb.py \
        --input /path/to/must-gather \
        --output /tmp/extracted \
        --sample-id sample-001
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Dict, List, Set

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def find_must_gather_root(input_path: Path) -> Path:
    """Find the actual must-gather root directory."""
    for item in input_path.iterdir():
        if item.is_dir() and item.name.startswith("quay-io-"):
            return item
    return input_path


def parse_ovsdb_json_file(nbdb_path: Path) -> Dict:
    """Parse OVSDB JSON format file.

    Format:
    - Line 1: Header "OVSDB JSON <size> <hash>"
    - Line 2: Full schema JSON
    - Line 3+: Transaction records "OVSDB JSON <size> <hash>" followed by JSON
    """
    logger.info(f"Parsing {nbdb_path}")

    # Store current state of all objects
    lsps = {}  # UUID -> LSP data
    logical_switches = {}
    logical_routers = {}
    acls = {}
    port_groups = {}
    load_balancers = {}

    with open(nbdb_path) as f:
        lines = f.readlines()

    # Format (0-indexed):
    # Line 0: Header "OVSDB JSON <size> <hash>"
    # Line 1: Schema JSON
    # Line 2: Header "OVSDB JSON <size> <hash>"
    # Line 3: Transaction JSON
    # Line 4: Header "OVSDB JSON <size> <hash>"
    # Line 5: Transaction JSON
    # ...

    # Process transaction data lines: 3, 5, 7, 9, ...
    for line_idx in range(3, len(lines), 2):
        json_line = lines[line_idx].strip()
        if not json_line:
            continue

        try:
            data = json.loads(json_line)

            # Process Logical_Switch_Port changes
            if 'Logical_Switch_Port' in data:
                for uuid, lsp_data in data['Logical_Switch_Port'].items():
                    if isinstance(lsp_data, dict):
                        # Update or create LSP
                        if uuid not in lsps:
                            lsps[uuid] = {'uuid': uuid}
                        lsps[uuid].update(lsp_data)

            # Process Logical_Switch changes
            if 'Logical_Switch' in data:
                for uuid, ls_data in data['Logical_Switch'].items():
                    if isinstance(ls_data, dict):
                        if uuid not in logical_switches:
                            logical_switches[uuid] = {'uuid': uuid}
                        logical_switches[uuid].update(ls_data)

            # Process Logical_Router changes
            if 'Logical_Router' in data:
                for uuid, lr_data in data['Logical_Router'].items():
                    if isinstance(lr_data, dict):
                        if uuid not in logical_routers:
                            logical_routers[uuid] = {'uuid': uuid}
                        logical_routers[uuid].update(lr_data)

            # Process ACL changes
            if 'ACL' in data:
                for uuid, acl_data in data['ACL'].items():
                    if isinstance(acl_data, dict):
                        if uuid not in acls:
                            acls[uuid] = {'uuid': uuid}
                        acls[uuid].update(acl_data)

            # Process Port_Group changes
            if 'Port_Group' in data:
                for uuid, pg_data in data['Port_Group'].items():
                    if isinstance(pg_data, dict):
                        if uuid not in port_groups:
                            port_groups[uuid] = {'uuid': uuid}
                        port_groups[uuid].update(pg_data)

            # Process Load_Balancer changes
            if 'Load_Balancer' in data:
                for uuid, lb_data in data['Load_Balancer'].items():
                    if isinstance(lb_data, dict):
                        if uuid not in load_balancers:
                            load_balancers[uuid] = {'uuid': uuid}
                        load_balancers[uuid].update(lb_data)

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse line {line_idx + 1}: {e}")
        except Exception as e:
            logger.warning(f"Error processing line {line_idx + 1}: {e}")

    logger.info(f"  Parsed {len(lsps)} LSPs")
    logger.info(f"  Parsed {len(logical_switches)} logical switches")
    logger.info(f"  Parsed {len(logical_routers)} logical routers")
    logger.info(f"  Parsed {len(acls)} ACLs")
    logger.info(f"  Parsed {len(port_groups)} port groups")
    logger.info(f"  Parsed {len(load_balancers)} load balancers")

    return {
        'logical_switch_ports': list(lsps.values()),
        'logical_switches': list(logical_switches.values()),
        'logical_routers': list(logical_routers.values()),
        'acls': list(acls.values()),
        'port_groups': list(port_groups.values()),
        'load_balancers': list(load_balancers.values())
    }


def extract_nbdb_from_archive(must_gather_root: Path) -> Dict:
    """Extract NBDB from ovnk_database_store.tar.gz archive."""
    import tarfile
    import tempfile

    archive_path = must_gather_root / "network_logs" / "ovnk_database_store.tar.gz"

    if not archive_path.exists():
        logger.warning(f"Archive not found: {archive_path}")
        return {}

    logger.info(f"Extracting NBDB from {archive_path}")

    # Extract to temporary directory
    with tempfile.TemporaryDirectory() as tmpdir:
        with tarfile.open(archive_path) as tar:
            tar.extractall(tmpdir)

        # Find NBDB files
        nbdb_dir = Path(tmpdir) / "ovnk_database_store"
        nbdb_files = list(nbdb_dir.glob("*_nbdb"))

        logger.info(f"Found {len(nbdb_files)} NBDB files")

        # Merge data from all NBDB files
        # (In a distributed OVN setup, each node has a copy, but we just need one)
        all_data = {}
        for nbdb_file in nbdb_files:
            data = parse_ovsdb_json_file(nbdb_file)

            # Use first file with most data
            if not all_data or len(data.get('logical_switch_ports', [])) > len(all_data.get('logical_switch_ports', [])):
                all_data = data

        return all_data


def extract_nbdb_info(must_gather_root: Path) -> dict:
    """Extract NBDB information from must-gather."""
    nbdb_data = extract_nbdb_from_archive(must_gather_root)

    # Add summary statistics
    nbdb_data['summary'] = {
        'lsp_count': len(nbdb_data.get('logical_switch_ports', [])),
        'ls_count': len(nbdb_data.get('logical_switches', [])),
        'lr_count': len(nbdb_data.get('logical_routers', [])),
        'acl_count': len(nbdb_data.get('acls', [])),
        'pg_count': len(nbdb_data.get('port_groups', [])),
        'lb_count': len(nbdb_data.get('load_balancers', []))
    }

    logger.info("=" * 60)
    logger.info("NBDB Extraction Summary:")
    for key, value in nbdb_data['summary'].items():
        logger.info(f"  {key}: {value}")
    logger.info("=" * 60)

    return nbdb_data


def main():
    parser = argparse.ArgumentParser(description='Extract OVN NBDB from must-gather')
    parser.add_argument('--input', type=Path, required=True, help='Must-gather input directory')
    parser.add_argument('--output', type=Path, required=True, help='Output directory')
    parser.add_argument('--sample-id', required=True, help='Sample ID')

    args = parser.parse_args()

    logger.info(f"Extracting OVN NBDB from {args.input}")

    # Find must-gather root
    must_gather_root = find_must_gather_root(args.input)
    logger.info(f"Using must-gather root: {must_gather_root}")

    # Extract NBDB
    nbdb_data = extract_nbdb_info(must_gather_root)

    # Create output directory
    args.output.mkdir(parents=True, exist_ok=True)

    # Save extracted data
    output_data = {
        'sample_id': args.sample_id,
        'nbdb': nbdb_data
    }

    output_file = args.output / f"{args.sample_id}_nbdb.json"
    with open(output_file, 'w') as f:
        json.dump(output_data, f, indent=2)

    logger.info(f"Output saved to: {output_file}")

    # Print summary for integration layer to parse
    print(f"Extracted {nbdb_data['summary']['lsp_count']} LSPs and {nbdb_data['summary']['ls_count'] + nbdb_data['summary']['lr_count']} logical entities")

    return 0


if __name__ == '__main__':
    sys.exit(main())
