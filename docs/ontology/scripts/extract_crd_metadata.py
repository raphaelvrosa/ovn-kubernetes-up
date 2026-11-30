#!/usr/bin/env python3
"""
OVN-Kubernetes CRD Metadata Extractor
======================================
Extracts CRD metadata from Go type definitions.

Parses Go struct definitions with kubebuilder annotations to extract:
- CRD name, scope, shortName
- Spec fields and types
- Field comments and validation rules

Requirements:
    - Python 3.8+

Usage:
    python3 extract_crd_metadata.py
"""

import re
import sys
from pathlib import Path
from typing import Dict, List
from collections import defaultdict
import json


CRD_MAPPING = {
    "egressip": "EgressIP",
    "egressfirewall": "EgressFirewall",
    "egressqos": "EgressQoS",
    "egressservice": "EgressService",
    "networkqos": "NetworkQoS",
    "userdefinednetwork": "UserDefinedNetwork",
    "clusternetworkconnect": "ClusterNetworkConnect",
    "routeadvertisements": "RouteAdvertisements",
    "adminpolicybasedroute": "AdminPolicyBasedExternalRoute",
    "vtep": "VTEP",
}


class CRDMetadataExtractor:
    """Extracts CRD metadata from Go source files."""

    def __init__(self, repo_root: Path):
        self.repo_root = repo_root
        self.crd_dir = repo_root / "go-controller" / "pkg" / "crd"
        self.metadata = defaultdict(lambda: {
            "name": "",
            "kind": "",
            "apiVersion": "",
            "scope": "",
            "shortName": "",
            "fields": [],
            "validations": [],
        })

    def extract_all(self) -> Dict:
        """Extract metadata from all CRDs."""
        print("=" * 80)
        print("OVN-Kubernetes CRD Metadata Extraction")
        print("=" * 80)
        print()

        if not self.crd_dir.exists():
            print(f"❌ CRD directory not found: {self.crd_dir}")
            return {}

        # Scan each CRD directory
        for crd_dir in sorted(self.crd_dir.iterdir()):
            if not crd_dir.is_dir() or crd_dir.name == "types":
                continue

            crd_name = CRD_MAPPING.get(crd_dir.name, crd_dir.name)

            print(f"Extracting {crd_dir.name}/ -> {crd_name}...")

            # Find types.go file
            types_file = None
            for subdir in crd_dir.iterdir():
                if subdir.is_dir():
                    candidate = subdir / "types.go"
                    if candidate.exists():
                        types_file = candidate
                        break

            if types_file:
                self._extract_crd(types_file, crd_name)
            else:
                print(f"  ⚠️  No types.go found")

        print()
        return dict(self.metadata)

    def _extract_crd(self, types_file: Path, crd_name: str):
        """Extract metadata from a CRD types.go file."""
        try:
            content = types_file.read_text()
        except Exception as e:
            print(f"  ⚠️  Failed to read {types_file}: {e}")
            return

        self.metadata[crd_name]["name"] = crd_name

        # Extract kubebuilder annotations
        self._extract_annotations(content, crd_name)

        # Extract spec fields
        self._extract_spec_fields(content, crd_name)

        # Extract validation comments
        self._extract_validations(content, crd_name)

        # Print summary
        meta = self.metadata[crd_name]
        print(f"  Kind: {meta['kind']}")
        print(f"  Scope: {meta['scope']}")
        print(f"  Fields: {len(meta['fields'])}")
        print(f"  Validations: {len(meta['validations'])}")
        print()

    def _extract_annotations(self, content: str, crd_name: str):
        """Extract kubebuilder annotations."""
        # Find resource annotations
        resource_match = re.search(r'\+kubebuilder:resource:([^\n]+)', content)
        if resource_match:
            resource_line = resource_match.group(1)

            # Extract shortName
            short_name_match = re.search(r'shortName=(\w+)', resource_line)
            if short_name_match:
                self.metadata[crd_name]["shortName"] = short_name_match.group(1)

            # Extract scope
            scope_match = re.search(r'scope=(\w+)', resource_line)
            if scope_match:
                self.metadata[crd_name]["scope"] = scope_match.group(1)

        # Determine kind from type definition
        type_match = re.search(rf'type ({crd_name}|[A-Z]\w+) struct', content, re.IGNORECASE)
        if type_match:
            self.metadata[crd_name]["kind"] = type_match.group(1)

        # Extract API version from package declaration
        pkg_match = re.search(r'package (v\w+)', content)
        if pkg_match:
            version = pkg_match.group(1)
            self.metadata[crd_name]["apiVersion"] = f"k8s.ovn.org/{version}"

    def _extract_spec_fields(self, content: str, crd_name: str):
        """Extract spec fields from the Spec struct."""
        # Find the Spec struct definition
        spec_pattern = rf'type {crd_name}Spec struct\s*{{\s*([^}}]+)}}'
        spec_match = re.search(spec_pattern, content, re.DOTALL | re.IGNORECASE)

        if not spec_match:
            return

        spec_body = spec_match.group(1)

        # Extract fields
        field_pattern = r'//\s*([^\n]+)\n\s*(?://\s*[^\n]+\n\s*)*(\w+)\s+([^\s`]+)'
        for match in re.finditer(field_pattern, spec_body):
            field_comment = match.group(1).strip()
            field_name = match.group(2)
            field_type = match.group(3)

            self.metadata[crd_name]["fields"].append({
                "name": field_name,
                "type": field_type,
                "comment": field_comment,
            })

    def _extract_validations(self, content: str, crd_name: str):
        """Extract validation comments."""
        # Look for validation-related comments
        validation_patterns = [
            r'This field is mandatory',
            r'This field is optional',
            r'must be.*?(?:\.|$)',
            r'can be.*?(?:\.|$)',
            r'required.*?(?:\.|$)',
        ]

        for pattern in validation_patterns:
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                validation = match.group(0)
                if validation not in self.metadata[crd_name]["validations"]:
                    self.metadata[crd_name]["validations"].append(validation)

    def print_summary(self):
        """Print extraction summary."""
        print("=" * 80)
        print("Extraction Summary")
        print("=" * 80)
        print()

        print(f"CRDs found: {len(self.metadata)}")
        print()

        # Detailed breakdown
        print("Detailed Breakdown:")
        print("-" * 80)
        print(f"{'CRD':<40} {'Scope':<12} {'Version':<20} {'Fields':<8}")
        print("-" * 80)

        for name, meta in sorted(self.metadata.items()):
            print(f"{name:<40} {meta['scope']:<12} {meta['apiVersion']:<20} {len(meta['fields']):<8}")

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

    if not (repo_root / "go-controller").exists():
        print(f"❌ Repository root not found: {repo_root}")
        sys.exit(1)

    # Extract metadata
    extractor = CRDMetadataExtractor(repo_root)
    metadata = extractor.extract_all()

    # Print summary
    extractor.print_summary()

    # Save metadata
    output_file = script_dir.parent / "data" / "crd_metadata.json"
    extractor.save_metadata(output_file)
    print()


if __name__ == "__main__":
    main()
