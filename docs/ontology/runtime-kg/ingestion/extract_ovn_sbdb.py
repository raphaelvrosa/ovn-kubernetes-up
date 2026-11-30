#!/usr/bin/env python3
"""
OVN SBDB Extractor
==================
Extract OVN Southbound Database information from must-gather.

Parses OVSDB JSON format to extract:
- Chassis (physical hosts)
- Port Bindings (LSP → Chassis mapping)
- Datapath Bindings (logical → physical mapping)
- MAC Bindings
- Encapsulation info

Usage:
    python3 extract_ovn_sbdb.py \
        --input /path/to/must-gather \
        --output /tmp/extracted \
        --sample-id sample-001
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Dict, List

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def find_must_gather_root(input_path: Path) -> Path:
    """Find the actual must-gather root directory."""
    for item in input_path.iterdir():
        if item.is_dir() and item.name.startswith("quay-io-"):
            return item
    return input_path


def parse_ovsdb_json_file(sbdb_path: Path) -> Dict:
    """Parse OVSDB JSON format file.

    Format (0-indexed):
    - Line 0: Header "OVSDB JSON <size> <hash>"
    - Line 1: Schema JSON
    - Line 2: Header "OVSDB JSON <size> <hash>"
    - Line 3: Transaction JSON
    - Line 4: Header "OVSDB JSON <size> <hash>"
    - Line 5: Transaction JSON
    - ...
    """
    logger.info(f"Parsing {sbdb_path}")

    # Store current state of all objects
    chassis = {}  # UUID -> Chassis data
    port_bindings = {}  # UUID -> Port Binding data
    datapath_bindings = {}  # UUID -> Datapath Binding data
    mac_bindings = {}  # UUID -> MAC Binding data
    encaps = {}  # UUID -> Encap data

    with open(sbdb_path) as f:
        lines = f.readlines()

    # Process transaction data lines: 3, 5, 7, 9, ...
    for line_idx in range(3, len(lines), 2):
        json_line = lines[line_idx].strip()
        if not json_line:
            continue

        try:
            data = json.loads(json_line)

            # Process Chassis changes
            if 'Chassis' in data:
                for uuid, chassis_data in data['Chassis'].items():
                    if isinstance(chassis_data, dict):
                        if uuid not in chassis:
                            chassis[uuid] = {'uuid': uuid}
                        chassis[uuid].update(chassis_data)

            # Process Port_Binding changes
            if 'Port_Binding' in data:
                for uuid, pb_data in data['Port_Binding'].items():
                    if isinstance(pb_data, dict):
                        if uuid not in port_bindings:
                            port_bindings[uuid] = {'uuid': uuid}
                        port_bindings[uuid].update(pb_data)

            # Process Datapath_Binding changes
            if 'Datapath_Binding' in data:
                for uuid, dp_data in data['Datapath_Binding'].items():
                    if isinstance(dp_data, dict):
                        if uuid not in datapath_bindings:
                            datapath_bindings[uuid] = {'uuid': uuid}
                        datapath_bindings[uuid].update(dp_data)

            # Process MAC_Binding changes
            if 'MAC_Binding' in data:
                for uuid, mac_data in data['MAC_Binding'].items():
                    if isinstance(mac_data, dict):
                        if uuid not in mac_bindings:
                            mac_bindings[uuid] = {'uuid': uuid}
                        mac_bindings[uuid].update(mac_data)

            # Process Encap changes
            if 'Encap' in data:
                for uuid, encap_data in data['Encap'].items():
                    if isinstance(encap_data, dict):
                        if uuid not in encaps:
                            encaps[uuid] = {'uuid': uuid}
                        encaps[uuid].update(encap_data)

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse line {line_idx + 1}: {e}")
        except Exception as e:
            logger.warning(f"Error processing line {line_idx + 1}: {e}")

    logger.info(f"  Parsed {len(chassis)} chassis")
    logger.info(f"  Parsed {len(port_bindings)} port bindings")
    logger.info(f"  Parsed {len(datapath_bindings)} datapath bindings")
    logger.info(f"  Parsed {len(mac_bindings)} MAC bindings")
    logger.info(f"  Parsed {len(encaps)} encaps")

    return {
        'chassis': list(chassis.values()),
        'port_bindings': list(port_bindings.values()),
        'datapath_bindings': list(datapath_bindings.values()),
        'mac_bindings': list(mac_bindings.values()),
        'encaps': list(encaps.values())
    }


def extract_sbdb_from_archive(must_gather_root: Path) -> Dict:
    """Extract SBDB from ovnk_database_store.tar.gz archive."""
    import tarfile
    import tempfile

    archive_path = must_gather_root / "network_logs" / "ovnk_database_store.tar.gz"

    if not archive_path.exists():
        logger.warning(f"Archive not found: {archive_path}")
        return {}

    logger.info(f"Extracting SBDB from {archive_path}")

    # Extract to temporary directory
    with tempfile.TemporaryDirectory() as tmpdir:
        with tarfile.open(archive_path) as tar:
            tar.extractall(tmpdir)

        # Find SBDB files
        sbdb_dir = Path(tmpdir) / "ovnk_database_store"
        sbdb_files = list(sbdb_dir.glob("*_sbdb"))

        logger.info(f"Found {len(sbdb_files)} SBDB files")

        # Merge data from all SBDB files
        # (In a distributed OVN setup, each node has a copy, we merge for complete view)
        all_chassis = {}
        all_port_bindings = {}
        all_datapath_bindings = {}
        all_mac_bindings = {}
        all_encaps = {}

        for sbdb_file in sbdb_files:
            data = parse_ovsdb_json_file(sbdb_file)

            # Merge chassis (keyed by UUID)
            for chassis in data.get('chassis', []):
                uuid = chassis.get('uuid')
                if uuid:
                    all_chassis[uuid] = chassis

            # Merge port bindings
            for pb in data.get('port_bindings', []):
                uuid = pb.get('uuid')
                if uuid:
                    all_port_bindings[uuid] = pb

            # Merge datapath bindings
            for dp in data.get('datapath_bindings', []):
                uuid = dp.get('uuid')
                if uuid:
                    all_datapath_bindings[uuid] = dp

            # Merge MAC bindings
            for mac in data.get('mac_bindings', []):
                uuid = mac.get('uuid')
                if uuid:
                    all_mac_bindings[uuid] = mac

            # Merge encaps
            for encap in data.get('encaps', []):
                uuid = encap.get('uuid')
                if uuid:
                    all_encaps[uuid] = encap

        return {
            'chassis': list(all_chassis.values()),
            'port_bindings': list(all_port_bindings.values()),
            'datapath_bindings': list(all_datapath_bindings.values()),
            'mac_bindings': list(all_mac_bindings.values()),
            'encaps': list(all_encaps.values())
        }


def extract_sbdb_info(must_gather_root: Path) -> dict:
    """Extract SBDB information from must-gather."""
    sbdb_data = extract_sbdb_from_archive(must_gather_root)

    # Add summary statistics
    sbdb_data['summary'] = {
        'chassis_count': len(sbdb_data.get('chassis', [])),
        'port_binding_count': len(sbdb_data.get('port_bindings', [])),
        'datapath_binding_count': len(sbdb_data.get('datapath_bindings', [])),
        'mac_binding_count': len(sbdb_data.get('mac_bindings', [])),
        'encap_count': len(sbdb_data.get('encaps', []))
    }

    logger.info("=" * 60)
    logger.info("SBDB Extraction Summary:")
    for key, value in sbdb_data['summary'].items():
        logger.info(f"  {key}: {value}")
    logger.info("=" * 60)

    return sbdb_data


def main():
    parser = argparse.ArgumentParser(description='Extract OVN SBDB from must-gather')
    parser.add_argument('--input', type=Path, required=True, help='Must-gather input directory')
    parser.add_argument('--output', type=Path, required=True, help='Output directory')
    parser.add_argument('--sample-id', required=True, help='Sample ID')

    args = parser.parse_args()

    logger.info(f"Extracting OVN SBDB from {args.input}")

    # Find must-gather root
    must_gather_root = find_must_gather_root(args.input)
    logger.info(f"Using must-gather root: {must_gather_root}")

    # Extract SBDB
    sbdb_data = extract_sbdb_info(must_gather_root)

    # Create output directory
    args.output.mkdir(parents=True, exist_ok=True)

    # Save extracted data
    output_data = {
        'sample_id': args.sample_id,
        'sbdb': sbdb_data
    }

    output_file = args.output / f"{args.sample_id}_sbdb.json"
    with open(output_file, 'w') as f:
        json.dump(output_data, f, indent=2)

    logger.info(f"Output saved to: {output_file}")

    # Print summary for integration layer to parse
    print(f"Extracted {sbdb_data['summary']['chassis_count']} chassis and {sbdb_data['summary']['port_binding_count']} port bindings")

    return 0


if __name__ == '__main__':
    sys.exit(main())
