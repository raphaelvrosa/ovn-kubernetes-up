#!/usr/bin/env python3
"""
OVN-Kubernetes Controller Metadata Extractor
=============================================
Extracts controller metadata from Go source code using regex patterns.

This script parses controller source files to extract:
- Controller names and types (Cluster, Zone, Node)
- Watched Kubernetes resources (CRDs, core resources)
- OVSDB operations (Create, Update, Delete on NBDB/SBDB tables)
- Controller dependencies (manages, dependsOn relationships)

Requirements:
    - Python 3.8+

Usage:
    python3 extract_controller_metadata.py
"""

import re
import sys
from pathlib import Path
from typing import Dict, List, Set
from collections import defaultdict


class ControllerMetadataExtractor:
    """Extracts metadata from controller Go source files."""

    def __init__(self, repo_root: Path):
        self.repo_root = repo_root
        self.controllers_dir = repo_root / "go-controller" / "pkg" / "ovn" / "controller"
        self.metadata = defaultdict(lambda: {
            "name": "",
            "type": "",
            "location": "",
            "package": "",
            "watches": set(),
            "creates": set(),
            "modifies": set(),
            "deletes": set(),
        })

    def extract_all(self) -> Dict:
        """Extract metadata from all controllers."""
        print("=" * 80)
        print("OVN-Kubernetes Controller Metadata Extraction")
        print("=" * 80)
        print()

        if not self.controllers_dir.exists():
            print(f"❌ Controllers directory not found: {self.controllers_dir}")
            return {}

        print(f"Scanning {self.controllers_dir}")
        print()

        # Find all controller directories
        controller_dirs = [
            d for d in self.controllers_dir.iterdir()
            if d.is_dir() and not d.name.startswith("_") and d.name != "test"
        ]

        print(f"Found {len(controller_dirs)} controller packages:")
        for dir in sorted(controller_dirs):
            print(f"  - {dir.name}")
        print()

        # Extract metadata from each controller
        for controller_dir in sorted(controller_dirs):
            self._extract_controller(controller_dir)

        return dict(self.metadata)

    def _extract_controller(self, controller_dir: Path):
        """Extract metadata from a single controller directory."""
        print(f"Extracting {controller_dir.name}...")

        # Find all Go files in the controller directory
        go_files = list(controller_dir.glob("*.go"))

        if not go_files:
            print(f"  ⚠️  No Go files found")
            return

        # Initialize controller metadata
        controller_name = controller_dir.name.replace("_", "-")
        self.metadata[controller_name]["name"] = controller_name
        self.metadata[controller_name]["package"] = f"github.com/ovn-org/ovn-kubernetes/go-controller/pkg/ovn/controller/{controller_dir.name}"

        # Parse each Go file
        for go_file in go_files:
            self._parse_go_file(go_file, controller_name)

        # Print summary
        meta = self.metadata[controller_name]
        print(f"  Watches: {len(meta['watches'])} resources")
        print(f"  Creates: {len(meta['creates'])} OVN resources")
        print(f"  Modifies: {len(meta['modifies'])} OVN resources")
        print(f"  Deletes: {len(meta['deletes'])} OVN resources")
        print()

    def _parse_go_file(self, go_file: Path, controller_name: str):
        """Parse a single Go file to extract metadata."""
        try:
            content = go_file.read_text()
        except Exception as e:
            print(f"  ⚠️  Failed to read {go_file.name}: {e}")
            return

        # Extract watch operations
        self._extract_watches(content, controller_name)

        # Extract OVSDB operations
        self._extract_ovsdb_operations(content, controller_name)

    def _extract_watches(self, content: str, controller_name: str):
        """Extract watched Kubernetes resources from Go code."""
        # Pattern for watch factory watches
        # Examples:
        # - wf.AddEgressIPHandler(...)
        # - wf.AddServiceHandler(...)
        # - wf.AddPodHandler(...)

        patterns = [
            # Handler registration pattern
            r'(?:wf|watchFactory|f)\.Add(\w+)Handler',
            # Informer Get pattern
            r'(?:wf|watchFactory|f)\.(\w+)Informer\(\)',
            # Direct Watch calls
            r'Watch\(.*?&(\w+){}',
        ]

        for pattern in patterns:
            matches = re.finditer(pattern, content)
            for match in matches:
                resource_type = match.group(1)

                # Map resource type to Kubernetes kind
                kind = self._normalize_resource_type(resource_type)

                if kind:
                    self.metadata[controller_name]["watches"].add(kind)

    def _extract_ovsdb_operations(self, content: str, controller_name: str):
        """Extract OVSDB create/update/delete operations."""
        # Patterns for NBDB operations
        # Examples:
        # - nbClient.Create(&nbdb.LogicalSwitch{...})
        # - libovsdbops.CreateOrUpdateLogicalRouter(...)
        # - libovsdbops.DeleteLogicalSwitchPort(...)

        patterns = {
            "creates": [
                r'(?:nbClient|sbClient|nbdb|sbdb)\.Create\(&(?:nbdb|sbdb)\.(\w+)\{',
                r'libovsdbops\.CreateOrUpdate(\w+)\(',
                r'libovsdbops\.Create(\w+)\(',
            ],
            "modifies": [
                r'(?:nbClient|sbClient|nbdb|sbdb)\.Update\(&(?:nbdb|sbdb)\.(\w+)\{',
                r'libovsdbops\.Update(\w+)\(',
            ],
            "deletes": [
                r'(?:nbClient|sbClient|nbdb|sbdb)\.Delete\(&(?:nbdb|sbdb)\.(\w+)\{',
                r'libovsdbops\.Delete(\w+)\(',
                r'libovsdbops\.DeleteAll(\w+)s\(',  # DeleteAllLogicalSwitchPorts -> LogicalSwitchPort
            ],
        }

        for operation, pattern_list in patterns.items():
            for pattern in pattern_list:
                matches = re.finditer(pattern, content)
                for match in matches:
                    table_name = match.group(1)

                    # Normalize table name (e.g., LogicalSwitch -> Logical_Switch)
                    normalized = self._normalize_ovsdb_table(table_name)

                    if normalized:
                        self.metadata[controller_name][operation].add(normalized)

    def _normalize_resource_type(self, resource_type: str) -> str:
        """Normalize Kubernetes resource type to standard kind."""
        # Map watch handler names to Kubernetes kinds
        mappings = {
            "EgressIP": "EgressIP",
            "EgressFirewall": "EgressFirewall",
            "EgressQoS": "EgressQoS",
            "EgressService": "EgressService",
            "NetworkQoS": "NetworkQoS",
            "UserDefinedNetwork": "UserDefinedNetwork",
            "ClusterUserDefinedNetwork": "ClusterUserDefinedNetwork",
            "ClusterNetworkConnect": "ClusterNetworkConnect",
            "RouteAdvertisements": "RouteAdvertisements",
            "AdminPolicyBasedExternalRoute": "AdminPolicyBasedExternalRoute",
            "VTEP": "VTEP",
            "Pod": "Pod",
            "Service": "Service",
            "Endpoint": "Endpoints",
            "Endpoints": "Endpoints",
            "Node": "Node",
            "Namespace": "Namespace",
            "NetworkPolicy": "NetworkPolicy",
            "AdminNetworkPolicy": "AdminNetworkPolicy",
            "StatefulSet": "StatefulSet",
        }

        return mappings.get(resource_type, None)

    def _normalize_ovsdb_table(self, table_name: str) -> str:
        """Normalize OVSDB table name to standard format."""
        # Map Go struct names to OVSDB table names
        mappings = {
            # Logical switches and routers
            "LogicalSwitch": "Logical_Switch",
            "LogicalRouter": "Logical_Router",
            "LogicalSwitchPort": "Logical_Switch_Port",
            "LogicalRouterPort": "Logical_Router_Port",

            # Load balancers and NAT
            "LoadBalancer": "Load_Balancer",
            "NAT": "NAT",

            # ACLs and port groups
            "ACL": "ACL",
            "PortGroup": "Port_Group",

            # QoS
            "QoS": "QoS",

            # Address sets
            "AddressSet": "Address_Set",

            # Router policies and static routes
            "LogicalRouterPolicy": "Logical_Router_Policy",
            "LogicalRouterStaticRoute": "Logical_Router_Static_Route",

            # DHCP and DNS
            "DHCPOptions": "DHCP_Options",
            "DNS": "DNS",

            # Meters and BFD
            "Meter": "Meter",
            "BFD": "BFD",

            # SBDB resources
            "PortBinding": "Port_Binding",
            "Chassis": "Chassis",
            "DatapathBinding": "Datapath_Binding",
            "LogicalFlow": "Logical_Flow",
            "MulticastGroup": "Multicast_Group",
            "MACBinding": "MAC_Binding",
            "ServiceMonitor": "Service_Monitor",
        }

        return mappings.get(table_name, None)

    def print_summary(self):
        """Print extraction summary."""
        print()
        print("=" * 80)
        print("Extraction Summary")
        print("=" * 80)
        print()

        total_watches = sum(len(meta["watches"]) for meta in self.metadata.values())
        total_creates = sum(len(meta["creates"]) for meta in self.metadata.values())
        total_modifies = sum(len(meta["modifies"]) for meta in self.metadata.values())
        total_deletes = sum(len(meta["deletes"]) for meta in self.metadata.values())

        print(f"Controllers found: {len(self.metadata)}")
        print(f"Total watches: {total_watches}")
        print(f"Total creates: {total_creates}")
        print(f"Total modifies: {total_modifies}")
        print(f"Total deletes: {total_deletes}")
        print()

        # Print detailed breakdown
        print("Detailed Breakdown:")
        print("-" * 80)
        print(f"{'Controller':<40} {'Watches':<10} {'Creates':<10} {'Modifies':<10} {'Deletes':<10}")
        print("-" * 80)

        for name, meta in sorted(self.metadata.items()):
            print(f"{name:<40} {len(meta['watches']):<10} {len(meta['creates']):<10} {len(meta['modifies']):<10} {len(meta['deletes']):<10}")


def main():
    """Main entry point."""
    # Find repository root
    script_dir = Path(__file__).parent
    repo_root = script_dir.parent.parent.parent

    if not (repo_root / "go-controller").exists():
        print(f"❌ Repository root not found: {repo_root}")
        print(f"   Looking for: {repo_root / 'go-controller'}")
        sys.exit(1)

    # Extract metadata
    extractor = ControllerMetadataExtractor(repo_root)
    metadata = extractor.extract_all()

    # Print summary
    extractor.print_summary()

    # Save metadata for next step (RDF generation)
    output_file = script_dir.parent / "data" / "controller_metadata.json"
    output_file.parent.mkdir(parents=True, exist_ok=True)

    import json
    with open(output_file, "w") as f:
        # Convert sets to lists for JSON serialization
        serializable_metadata = {
            name: {
                **meta,
                "watches": sorted(list(meta["watches"])),
                "creates": sorted(list(meta["creates"])),
                "modifies": sorted(list(meta["modifies"])),
                "deletes": sorted(list(meta["deletes"])),
            }
            for name, meta in metadata.items()
        }
        json.dump(serializable_metadata, f, indent=2)

    print(f"Metadata saved to: {output_file}")
    print()


if __name__ == "__main__":
    main()
