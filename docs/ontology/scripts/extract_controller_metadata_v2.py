#!/usr/bin/env python3
"""
OVN-Kubernetes Controller Metadata Extractor v2
================================================
Enhanced version that scans all controller locations in the codebase.

Scans:
- Zone controllers: go-controller/pkg/ovn/*.go
- Node controllers: go-controller/pkg/node/controllers/*/
- Specialized controllers: go-controller/pkg/ovn/controller/*/

Requirements:
    - Python 3.8+

Usage:
    python3 extract_controller_metadata_v2.py
"""

import re
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple
from collections import defaultdict
import json


# Map source files to controller names from our ontology
CONTROLLER_MAPPING = {
    # Zone-level controllers (in pkg/ovn/)
    "egressip": "egressip-zone-controller",
    "egressqos": "egressqos-zone-controller",
    "base_network_controller_pods": "pod-zone-controller",
    "base_network_controller_policy": "network-policy-zone-controller",
    "base_network_controller_namespace": "namespace-zone-controller",
    "base_network_controller_multipolicy": "admin-network-policy-zone-controller",
    "default_network_controller": "node-zone-controller",
    "base_network_controller_user_defined": "userdefinednetwork-zone-controller",
    "layer3_user_defined_network_controller": "clusteruserdefinednetwork-zone-controller",

    # Node-level controllers (in pkg/node/controllers/)
    "egressip": "egressip-node-controller",
    "egressservice": "egressservice-node-controller",

    # Specialized controllers (in pkg/ovn/controller/)
    "egressfirewall": "egressfirewall-zone-controller",
    "network_qos": "networkqos-zone-controller",
    "services": "service-zone-controller",
}

# Additional controllers from cluster-manager (not in pkg/ovn or pkg/node)
CLUSTER_CONTROLLERS = [
    "egressip-cluster-controller",
    "egressservice-cluster-controller",
    "node-zone-interconnect-controller",
    "persistentips-cluster-controller",
    "ipam-cluster-controller",
    "admin-network-policy-cluster-controller",
    "namespace-cluster-controller",
    "clusteruserdefinednetwork-cluster-controller",
    "clusternetworkconnect-cluster-controller",
]


class ControllerMetadataExtractorV2:
    """Enhanced controller metadata extractor."""

    def __init__(self, repo_root: Path):
        self.repo_root = repo_root
        self.metadata = defaultdict(lambda: {
            "name": "",
            "type": "",
            "location": "",
            "package": "",
            "files": [],
            "watches": set(),
            "creates": set(),
            "modifies": set(),
            "deletes": set(),
        })

    def extract_all(self) -> Dict:
        """Extract metadata from all controllers."""
        print("=" * 80)
        print("OVN-Kubernetes Controller Metadata Extraction v2")
        print("=" * 80)
        print()

        # Extract from zone-level controllers
        self._extract_zone_controllers()

        # Extract from node-level controllers
        self._extract_node_controllers()

        # Extract from specialized controllers
        self._extract_specialized_controllers()

        # Add cluster-level controllers (placeholder - these are in cluster-manager)
        self._add_cluster_controllers()

        return dict(self.metadata)

    def _extract_zone_controllers(self):
        """Extract zone-level controllers from pkg/ovn/."""
        print("Scanning zone-level controllers (pkg/ovn/)...")
        print("-" * 80)

        ovn_dir = self.repo_root / "go-controller" / "pkg" / "ovn"

        if not ovn_dir.exists():
            print(f"❌ Directory not found: {ovn_dir}")
            return

        # Key zone controller files
        zone_files = [
            "egressip.go",
            "egressqos.go",
            "base_network_controller_pods.go",
            "base_network_controller_policy.go",
            "base_network_controller_namespace.go",
            "base_network_controller_multipolicy.go",
            "default_network_controller.go",
            "base_network_controller_user_defined.go",
            "layer3_user_defined_network_controller.go",
        ]

        for filename in zone_files:
            filepath = ovn_dir / filename
            if filepath.exists():
                base_name = filename.replace(".go", "")
                controller_name = CONTROLLER_MAPPING.get(base_name, base_name)

                print(f"  Extracting {filename} -> {controller_name}...")
                self._parse_go_file(filepath, controller_name, "master", "zone")
            else:
                print(f"  ⚠️  File not found: {filename}")

        print()

    def _extract_node_controllers(self):
        """Extract node-level controllers from pkg/node/controllers/."""
        print("Scanning node-level controllers (pkg/node/controllers/)...")
        print("-" * 80)

        node_controllers_dir = self.repo_root / "go-controller" / "pkg" / "node" / "controllers"

        if not node_controllers_dir.exists():
            print(f"❌ Directory not found: {node_controllers_dir}")
            return

        # Scan each controller directory
        for controller_dir in sorted(node_controllers_dir.iterdir()):
            if not controller_dir.is_dir():
                continue

            controller_name = CONTROLLER_MAPPING.get(controller_dir.name, f"{controller_dir.name}-node-controller")
            print(f"  Extracting {controller_dir.name}/ -> {controller_name}...")

            # Parse all Go files in the directory
            for go_file in controller_dir.glob("*.go"):
                if "test" not in go_file.name:
                    self._parse_go_file(go_file, controller_name, "node", "node")

        print()

    def _extract_specialized_controllers(self):
        """Extract specialized controllers from pkg/ovn/controller/."""
        print("Scanning specialized controllers (pkg/ovn/controller/)...")
        print("-" * 80)

        controller_dir = self.repo_root / "go-controller" / "pkg" / "ovn" / "controller"

        if not controller_dir.exists():
            print(f"❌ Directory not found: {controller_dir}")
            return

        # Scan each controller subdirectory
        for subdir in sorted(controller_dir.iterdir()):
            if not subdir.is_dir() or subdir.name.startswith("_"):
                continue

            controller_name = CONTROLLER_MAPPING.get(subdir.name, f"{subdir.name}-zone-controller")
            print(f"  Extracting {subdir.name}/ -> {controller_name}...")

            # Parse all Go files in the subdirectory
            for go_file in subdir.glob("*.go"):
                if "test" not in go_file.name:
                    self._parse_go_file(go_file, controller_name, "master", "zone")

        print()

    def _add_cluster_controllers(self):
        """Add cluster-level controllers (placeholder for now)."""
        print("Adding cluster-level controllers...")
        print("-" * 80)

        for controller_name in CLUSTER_CONTROLLERS:
            if controller_name not in self.metadata:
                self.metadata[controller_name]["name"] = controller_name
                self.metadata[controller_name]["type"] = "cluster"
                self.metadata[controller_name]["location"] = "cluster-manager"
                self.metadata[controller_name]["package"] = "github.com/ovn-org/ovn-kubernetes/go-controller/pkg/clustermanager"
                print(f"  Added {controller_name} (placeholder)")

        print()

    def _parse_go_file(self, go_file: Path, controller_name: str, location: str, controller_type: str):
        """Parse a Go file to extract metadata."""
        try:
            content = go_file.read_text()
        except Exception as e:
            print(f"    ⚠️  Failed to read {go_file.name}: {e}")
            return

        # Initialize controller if not exists
        if not self.metadata[controller_name]["name"]:
            self.metadata[controller_name]["name"] = controller_name
            self.metadata[controller_name]["type"] = controller_type
            self.metadata[controller_name]["location"] = location

        self.metadata[controller_name]["files"].append(str(go_file.relative_to(self.repo_root)))

        # Extract watches
        self._extract_watches(content, controller_name)

        # Extract OVSDB operations
        self._extract_ovsdb_operations(content, controller_name)

    def _extract_watches(self, content: str, controller_name: str):
        """Extract watched Kubernetes resources."""
        # Patterns for resource watches
        patterns = [
            # AddHandler patterns
            r'\.Add(\w+)Handler\(',
            # Get resource patterns
            r'\.(\w+)Informer\(\)',
            # Watch patterns
            r'WatchResource.*?&(\w+){}',
            r'WatchResource.*?&v1\.(\w+){}',
            # ListWatch patterns
            r'ListWatch.*?&(\w+){}',
        ]

        for pattern in patterns:
            matches = re.finditer(pattern, content)
            for match in matches:
                resource_type = match.group(1)
                kind = self._normalize_resource_type(resource_type)
                if kind:
                    self.metadata[controller_name]["watches"].add(kind)

    def _extract_ovsdb_operations(self, content: str, controller_name: str):
        """Extract OVSDB operations."""
        # Patterns for libovsdbops operations
        operation_patterns = {
            "creates": [
                r'libovsdbops\.Create(\w+)\(',
                r'libovsdbops\.CreateOrUpdate(\w+)\(',
                r'libovsdbops\.CreateOrUpdate(\w+)s\(',
                r'libovsdbops\.CreateOrUpdate(\w+)WithPredicate',
                r'libovsdbops\.CreateOrAdd(\w+)',
                r'libovsdbutil\.Create(\w+)\(',
            ],
            "modifies": [
                r'libovsdbops\.Update(\w+)\(',
                r'libovsdbops\.Update(\w+)s\(',
            ],
            "deletes": [
                r'libovsdbops\.Delete(\w+)\(',
                r'libovsdbops\.Delete(\w+)s\(',
                r'libovsdbops\.Delete(\w+)WithPredicate',
                r'libovsdbops\.DeleteAll(\w+)s\(',
            ],
        }

        for operation, pattern_list in operation_patterns.items():
            for pattern in pattern_list:
                matches = re.finditer(pattern, content)
                for match in matches:
                    resource_name = match.group(1)

                    # Handle plural forms (DeleteLogicalSwitchPorts -> LogicalSwitchPort)
                    if resource_name.endswith('s') and operation == "deletes":
                        resource_name = resource_name[:-1]

                    # Normalize to OVSDB table name
                    table_name = self._normalize_ovsdb_table(resource_name)

                    if table_name:
                        self.metadata[controller_name][operation].add(table_name)

        # Also check for direct nbClient/sbClient calls
        direct_patterns = {
            "creates": [r'(?:nbClient|sbClient)\.Create\(&(?:nbdb|sbdb)\.(\w+)\{'],
            "modifies": [r'(?:nbClient|sbClient)\.Update\(&(?:nbdb|sbdb)\.(\w+)\{'],
            "deletes": [r'(?:nbClient|sbClient)\.Delete\(&(?:nbdb|sbdb)\.(\w+)\{'],
        }

        for operation, pattern_list in direct_patterns.items():
            for pattern in pattern_list:
                matches = re.finditer(pattern, content)
                for match in matches:
                    table_name = self._normalize_ovsdb_table(match.group(1))
                    if table_name:
                        self.metadata[controller_name][operation].add(table_name)

    def _normalize_resource_type(self, resource_type: str) -> str:
        """Normalize Kubernetes resource type to standard kind."""
        mappings = {
            # CRDs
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

            # Core resources
            "Pod": "Pod",
            "Service": "Service",
            "Endpoint": "Endpoints",
            "Endpoints": "Endpoints",
            "Node": "Node",
            "Namespace": "Namespace",
            "NetworkPolicy": "NetworkPolicy",
            "AdminNetworkPolicy": "AdminNetworkPolicy",
            "BaselineAdminNetworkPolicy": "BaselineAdminNetworkPolicy",
            "StatefulSet": "StatefulSet",
        }

        return mappings.get(resource_type, None)

    def _normalize_ovsdb_table(self, table_name: str) -> str:
        """Normalize OVSDB table name."""
        # Handle special cases first
        special_cases = {
            "NextHopsFromLogicalRouterPolicy": "Logical_Router_Policy",
            "NextHopFromLogicalRouterPolicies": "Logical_Router_Policy",
            "LogicalRouterPolicies": "Logical_Router_Policy",
            "LogicalRouterPolicy": "Logical_Router_Policy",
            "LogicalSwitchPorts": "Logical_Switch_Port",
            "LogicalSwitchPort": "Logical_Switch_Port",
            "LogicalRouterPorts": "Logical_Router_Port",
            "LogicalRouterPort": "Logical_Router_Port",
            "LogicalSwitches": "Logical_Switch",
            "LogicalSwitch": "Logical_Switch",
            "LogicalRouters": "Logical_Router",
            "LogicalRouter": "Logical_Router",
            "LoadBalancers": "Load_Balancer",
            "LoadBalancer": "Load_Balancer",
            "NATs": "NAT",
            "NAT": "NAT",
            "ACLs": "ACL",
            "ACL": "ACL",
            "PortGroups": "Port_Group",
            "PortGroup": "Port_Group",
            "QoSes": "QoS",
            "QoS": "QoS",
            "AddressSets": "Address_Set",
            "AddressSet": "Address_Set",
            "StaticRoutes": "Logical_Router_Static_Route",
            "StaticRoute": "Logical_Router_Static_Route",
            "DefaultRoute": "Logical_Router_Static_Route",
            "DHCPOptions": "DHCP_Options",
            "DNS": "DNS",
            "Meters": "Meter",
            "Meter": "Meter",
            "BFD": "BFD",
        }

        return special_cases.get(table_name, None)

    def print_summary(self):
        """Print extraction summary."""
        print()
        print("=" * 80)
        print("Extraction Summary")
        print("=" * 80)
        print()

        # Count by type
        cluster_count = sum(1 for m in self.metadata.values() if m["type"] == "cluster")
        zone_count = sum(1 for m in self.metadata.values() if m["type"] == "zone")
        node_count = sum(1 for m in self.metadata.values() if m["type"] == "node")

        print(f"Controllers found: {len(self.metadata)}")
        print(f"  - Cluster controllers: {cluster_count}")
        print(f"  - Zone controllers: {zone_count}")
        print(f"  - Node controllers: {node_count}")
        print()

        # Total operations
        total_watches = sum(len(m["watches"]) for m in self.metadata.values())
        total_creates = sum(len(m["creates"]) for m in self.metadata.values())
        total_modifies = sum(len(m["modifies"]) for m in self.metadata.values())
        total_deletes = sum(len(m["deletes"]) for m in self.metadata.values())

        print(f"Total operations extracted:")
        print(f"  - Watches: {total_watches}")
        print(f"  - Creates: {total_creates}")
        print(f"  - Modifies: {total_modifies}")
        print(f"  - Deletes: {total_deletes}")
        print()

        # Detailed breakdown
        print("Detailed Breakdown:")
        print("-" * 80)
        print(f"{'Controller':<50} {'Type':<10} {'Watch':<6} {'Create':<6} {'Modify':<6} {'Delete':<6}")
        print("-" * 80)

        for name in sorted(self.metadata.keys()):
            meta = self.metadata[name]
            print(f"{name:<50} {meta['type']:<10} {len(meta['watches']):<6} {len(meta['creates']):<6} {len(meta['modifies']):<6} {len(meta['deletes']):<6}")

    def save_metadata(self, output_file: Path):
        """Save metadata to JSON file."""
        # Convert sets to lists for JSON serialization
        serializable_metadata = {
            name: {
                **meta,
                "watches": sorted(list(meta["watches"])),
                "creates": sorted(list(meta["creates"])),
                "modifies": sorted(list(meta["modifies"])),
                "deletes": sorted(list(meta["deletes"])),
            }
            for name, meta in self.metadata.items()
        }

        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, "w") as f:
            json.dump(serializable_metadata, f, indent=2)

        print(f"Metadata saved to: {output_file}")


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
    extractor = ControllerMetadataExtractorV2(repo_root)
    metadata = extractor.extract_all()

    # Print summary
    extractor.print_summary()

    # Save metadata
    output_file = script_dir.parent / "data" / "controller_metadata.json"
    extractor.save_metadata(output_file)
    print()


if __name__ == "__main__":
    main()
