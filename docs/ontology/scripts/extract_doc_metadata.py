#!/usr/bin/env python3
"""
OVN-Kubernetes Documentation Metadata Extractor
================================================
Extracts documentation metadata from markdown files.

Parses docs/ directory to extract:
- Documentation status (Draft, Review, Published)
- Last updated dates
- Documentation completeness
- Links to controllers and CRDs

Requirements:
    - Python 3.8+

Usage:
    python3 extract_doc_metadata.py
"""

import re
import sys
from pathlib import Path
from typing import Dict, List, Set
from collections import defaultdict
from datetime import datetime
import json


# Map documentation files to controllers/CRDs
DOC_PATTERNS = {
    "controllers/cluster-manager/egressip-cluster.md": {
        "controller": "egressip-cluster-controller",
        "crd": "EgressIP",
    },
    "controllers/cluster-manager/egressservice-cluster.md": {
        "controller": "egressservice-cluster-controller",
        "crd": "EgressService",
    },
    "controllers/cluster-manager/networkconnect-cluster.md": {
        "controller": "clusternetworkconnect-cluster-controller",
        "crd": "ClusterNetworkConnect",
    },
    "controllers/cluster-manager/routeadvertisements-cluster.md": {
        "controller": None,  # No single controller for this
        "crd": "RouteAdvertisements",
    },
    "controllers/cluster-manager/userdefinednetwork-cluster.md": {
        "controller": "clusteruserdefinednetwork-cluster-controller",
        "crd": "ClusterUserDefinedNetwork",
    },
}


class DocMetadataExtractor:
    """Extracts documentation metadata from markdown files."""

    def __init__(self, repo_root: Path):
        self.repo_root = repo_root
        self.docs_dir = repo_root / "docs"
        self.metadata = defaultdict(lambda: {
            "file": "",
            "controller": None,
            "crd": None,
            "status": "",
            "last_updated": "",
            "author": "",
            "word_count": 0,
            "section_count": 0,
            "has_diagrams": False,
            "has_examples": False,
        })

    def extract_all(self) -> Dict:
        """Extract documentation metadata from all markdown files."""
        print("=" * 80)
        print("OVN-Kubernetes Documentation Metadata Extraction")
        print("=" * 80)
        print()

        if not self.docs_dir.exists():
            print(f"❌ Documentation directory not found: {self.docs_dir}")
            return {}

        # Find all controller documentation files
        controller_docs = []
        for pattern in DOC_PATTERNS.keys():
            doc_path = self.docs_dir / pattern
            if doc_path.exists():
                controller_docs.append((pattern, doc_path))

        # Also scan directories for additional docs
        additional_docs = self._find_controller_docs()
        controller_docs.extend(additional_docs)

        print(f"Found {len(controller_docs)} documentation files")
        print()

        # Extract metadata from each file
        for pattern, doc_path in controller_docs:
            print(f"Extracting {pattern}...")
            self._extract_doc_file(pattern, doc_path)

        print()
        return dict(self.metadata)

    def _find_controller_docs(self) -> List[tuple]:
        """Find additional controller documentation files."""
        additional = []

        # Scan controller directories
        controller_dirs = [
            "controllers/cluster-manager",
            "controllers/ovn-controller",
            "controllers/node",
        ]

        for dir_path in controller_dirs:
            full_path = self.docs_dir / dir_path
            if full_path.exists():
                for md_file in full_path.glob("*.md"):
                    if md_file.name not in ["index.md", "CROSS_REFERENCE_MATRIX.md"]:
                        rel_path = md_file.relative_to(self.docs_dir)
                        pattern = str(rel_path).replace("\\", "/")
                        if pattern not in DOC_PATTERNS:
                            additional.append((pattern, md_file))

        return additional

    def _extract_doc_file(self, pattern: str, doc_path: Path):
        """Extract metadata from a single documentation file."""
        try:
            content = doc_path.read_text()
        except Exception as e:
            print(f"  ⚠️  Failed to read {doc_path.name}: {e}")
            return

        # Use pattern as key
        key = doc_path.stem

        # Initialize metadata
        self.metadata[key]["file"] = str(doc_path.relative_to(self.repo_root))

        # Get mapped controller/CRD if available
        if pattern in DOC_PATTERNS:
            self.metadata[key]["controller"] = DOC_PATTERNS[pattern].get("controller")
            self.metadata[key]["crd"] = DOC_PATTERNS[pattern].get("crd")

        # Extract frontmatter metadata
        self._extract_frontmatter(content, key)

        # Extract content statistics
        self._extract_content_stats(content, key)

        # Print summary
        meta = self.metadata[key]
        print(f"  Status: {meta['status']}")
        print(f"  Last Updated: {meta['last_updated']}")
        print(f"  Word Count: {meta['word_count']}")
        print(f"  Sections: {meta['section_count']}")
        print()

    def _extract_frontmatter(self, content: str, key: str):
        """Extract YAML frontmatter metadata."""
        # Extract status
        status_match = re.search(r'>\s*\*\*Status\*\*:\s*(\w+)', content)
        if status_match:
            self.metadata[key]["status"] = status_match.group(1)

        # Extract last updated
        updated_match = re.search(r'>\s*\*\*Last Updated\*\*:\s*([^\n]+)', content)
        if updated_match:
            self.metadata[key]["last_updated"] = updated_match.group(1).strip()

        # Extract author
        author_match = re.search(r'>\s*\*\*Author\*\*:\s*([^\n]+)', content)
        if author_match:
            self.metadata[key]["author"] = author_match.group(1).strip()

    def _extract_content_stats(self, content: str, key: str):
        """Extract content statistics."""
        # Word count (approximate)
        words = re.findall(r'\b\w+\b', content)
        self.metadata[key]["word_count"] = len(words)

        # Section count (## headers)
        sections = re.findall(r'^##\s+', content, re.MULTILINE)
        self.metadata[key]["section_count"] = len(sections)

        # Check for diagrams
        has_diagrams = "```mermaid" in content or "```plantuml" in content
        self.metadata[key]["has_diagrams"] = has_diagrams

        # Check for examples
        has_examples = "```yaml" in content or "```bash" in content
        self.metadata[key]["has_examples"] = has_examples

    def print_summary(self):
        """Print extraction summary."""
        print("=" * 80)
        print("Extraction Summary")
        print("=" * 80)
        print()

        total_words = sum(meta["word_count"] for meta in self.metadata.values())
        docs_with_diagrams = sum(1 for meta in self.metadata.values() if meta["has_diagrams"])
        docs_with_examples = sum(1 for meta in self.metadata.values() if meta["has_examples"])

        print(f"Documentation files analyzed: {len(self.metadata)}")
        print(f"Total words: {total_words:,}")
        print(f"Documents with diagrams: {docs_with_diagrams}")
        print(f"Documents with examples: {docs_with_examples}")
        print()

        # Status breakdown
        status_counts = defaultdict(int)
        for meta in self.metadata.values():
            status = meta["status"] or "Unknown"
            status_counts[status] += 1

        print("Status Breakdown:")
        for status, count in sorted(status_counts.items()):
            print(f"  {status}: {count}")
        print()

        # Detailed breakdown
        print("Detailed Breakdown:")
        print("-" * 80)
        print(f"{'Document':<40} {'Status':<12} {'Words':<8} {'Sections':<9}")
        print("-" * 80)

        for key, meta in sorted(self.metadata.items()):
            status = meta["status"] or "Unknown"
            print(f"{key:<40} {status:<12} {meta['word_count']:<8} {meta['section_count']:<9}")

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

    if not (repo_root / "docs").exists():
        print(f"❌ Repository root not found: {repo_root}")
        sys.exit(1)

    # Extract metadata
    extractor = DocMetadataExtractor(repo_root)
    metadata = extractor.extract_all()

    # Print summary
    extractor.print_summary()

    # Save metadata
    output_file = script_dir.parent / "data" / "doc_metadata.json"
    extractor.save_metadata(output_file)
    print()


if __name__ == "__main__":
    main()
