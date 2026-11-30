#!/usr/bin/env python3
"""
OVN-Kubernetes Test Metadata Extractor
=======================================
Extracts test metadata from Ginkgo E2E tests.

Parses test/e2e/*.go files to extract:
- Test descriptions (Describe, It, Context blocks)
- Feature tags (from feature.* imports)
- Controller/CRD associations

Requirements:
    - Python 3.8+

Usage:
    python3 extract_test_metadata.py
"""

import re
import sys
from pathlib import Path
from typing import Dict, List, Set
from collections import defaultdict
import json


# Map test files to controllers/CRDs
TEST_FILE_MAPPING = {
    "egressip.go": {
        "controllers": ["egressip-cluster-controller", "egressip-zone-controller", "egressip-node-controller"],
        "crds": ["EgressIP"],
        "features": ["EgressIP"],
    },
    "egress_firewall.go": {
        "controllers": ["egressfirewall-zone-controller"],
        "crds": ["EgressFirewall"],
        "features": ["EgressFirewall"],
    },
    "egressqos.go": {
        "controllers": ["egressqos-zone-controller"],
        "crds": ["EgressQoS"],
        "features": ["EgressQoS"],
    },
    "egress_services.go": {
        "controllers": ["egressservice-cluster-controller", "egressservice-node-controller"],
        "crds": ["EgressService"],
        "features": ["EgressService"],
    },
    "external_gateways.go": {
        "controllers": ["apbroute-zone-controller"],
        "crds": ["AdminPolicyBasedExternalRoute"],
        "features": ["ExternalGateway"],
    },
    "cluster_network_connect.go": {
        "controllers": ["clusternetworkconnect-cluster-controller", "networkconnect-zone-controller"],
        "crds": ["ClusterNetworkConnect"],
        "features": ["ClusterNetworkConnect"],
    },
    "admin_network_policy.go": {
        "controllers": ["admin-network-policy-cluster-controller", "admin-network-policy-zone-controller"],
        "crds": ["AdminNetworkPolicy"],
        "features": ["AdminNetworkPolicy"],
    },
}


class TestMetadataExtractor:
    """Extracts test metadata from E2E test files."""

    def __init__(self, repo_root: Path):
        self.repo_root = repo_root
        self.test_dir = repo_root / "test" / "e2e"
        self.metadata = defaultdict(lambda: {
            "file": "",
            "controllers": [],
            "crds": [],
            "features": [],
            "tests": [],
            "test_count": 0,
        })

    def extract_all(self) -> Dict:
        """Extract test metadata from all E2E test files."""
        print("=" * 80)
        print("OVN-Kubernetes Test Metadata Extraction")
        print("=" * 80)
        print()

        if not self.test_dir.exists():
            print(f"❌ Test directory not found: {self.test_dir}")
            return {}

        # Find all test files
        test_files = sorted(self.test_dir.glob("*.go"))

        print(f"Found {len(test_files)} test files in {self.test_dir}")
        print()

        # Extract metadata from mapped files
        for test_file in test_files:
            if test_file.name in TEST_FILE_MAPPING:
                print(f"Extracting {test_file.name}...")
                self._extract_test_file(test_file)
            elif test_file.name not in ["e2e.go", "e2e_suite_test.go", "executor.go"]:
                # Log unmapped test files
                print(f"  ⚠️  Unmapped test file: {test_file.name}")

        print()
        return dict(self.metadata)

    def _extract_test_file(self, test_file: Path):
        """Extract metadata from a single test file."""
        try:
            content = test_file.read_text()
        except Exception as e:
            print(f"  ⚠️  Failed to read {test_file.name}: {e}")
            return

        # Get mapping info
        mapping = TEST_FILE_MAPPING.get(test_file.name, {})
        file_key = test_file.stem

        # Initialize metadata
        self.metadata[file_key]["file"] = test_file.name
        self.metadata[file_key]["controllers"] = mapping.get("controllers", [])
        self.metadata[file_key]["crds"] = mapping.get("crds", [])
        self.metadata[file_key]["features"] = mapping.get("features", [])

        # Extract test blocks
        tests = self._extract_test_blocks(content)
        self.metadata[file_key]["tests"] = tests
        self.metadata[file_key]["test_count"] = len(tests)

        # Print summary
        print(f"  Controllers: {len(self.metadata[file_key]['controllers'])}")
        print(f"  CRDs: {len(self.metadata[file_key]['crds'])}")
        print(f"  Tests: {len(tests)}")
        print()

    def _extract_test_blocks(self, content: str) -> List[Dict]:
        """Extract Ginkgo test blocks (Describe, It, Context)."""
        tests = []

        # Patterns for Ginkgo test blocks
        patterns = [
            # ginkgo.Describe("description", func() { ... })
            r'ginkgo\.Describe\(\s*"([^"]+)"',
            # ginkgo.It("description", func() { ... })
            r'ginkgo\.It\(\s*"([^"]+)"',
            # ginkgo.Context("description", func() { ... })
            r'ginkgo\.Context\(\s*"([^"]+)"',
            # ginkgo.DescribeTable("description", ...)
            r'ginkgo\.DescribeTable\(\s*"([^"]+)"',
            # ginkgo.DescribeTableSubtree("description", ...)
            r'ginkgo\.DescribeTableSubtree\(\s*"([^"]+)"',
        ]

        for pattern in patterns:
            matches = re.finditer(pattern, content)
            for match in matches:
                test_desc = match.group(1)
                test_type = pattern.split(r'\.')[1].split(r'\(')[0]  # Extract "Describe", "It", etc.

                tests.append({
                    "type": test_type.replace("ginkgo\\.", ""),
                    "description": test_desc,
                })

        return tests

    def print_summary(self):
        """Print extraction summary."""
        print("=" * 80)
        print("Extraction Summary")
        print("=" * 80)
        print()

        total_tests = sum(meta["test_count"] for meta in self.metadata.values())

        print(f"Test files analyzed: {len(self.metadata)}")
        print(f"Total test blocks: {total_tests}")
        print()

        # Coverage by controller
        controllers_with_tests = set()
        for meta in self.metadata.values():
            controllers_with_tests.update(meta["controllers"])

        print(f"Controllers with E2E tests: {len(controllers_with_tests)}")
        print()

        # Detailed breakdown
        print("Detailed Breakdown:")
        print("-" * 80)
        print(f"{'Test File':<35} {'Controllers':<5} {'CRDs':<5} {'Tests':<6}")
        print("-" * 80)

        for key, meta in sorted(self.metadata.items()):
            print(f"{meta['file']:<35} {len(meta['controllers']):<5} {len(meta['crds']):<5} {meta['test_count']:<6}")

    def save_metadata(self, output_file: Path):
        """Save metadata to JSON file."""
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, "w") as f:
            json.dump(self.metadata, f, indent=2)

        print()
        print(f"Metadata saved to: {output_file}")


def main():
    """Main entry point."""
    # Find repository root
    script_dir = Path(__file__).parent
    repo_root = script_dir.parent.parent.parent

    if not (repo_root / "test" / "e2e").exists():
        print(f"❌ Repository root not found: {repo_root}")
        sys.exit(1)

    # Extract metadata
    extractor = TestMetadataExtractor(repo_root)
    metadata = extractor.extract_all()

    # Print summary
    extractor.print_summary()

    # Save metadata
    output_file = script_dir.parent / "data" / "test_metadata.json"
    extractor.save_metadata(output_file)
    print()


if __name__ == "__main__":
    main()
