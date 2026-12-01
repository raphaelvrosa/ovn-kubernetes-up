#!/usr/bin/env python3
"""
E2E Test Catalog Generator

Scans OVN-Kubernetes E2E tests and generates a comprehensive catalog
documenting all test suites, test cases, and features covered.

Usage:
    python3 scripts/generate-e2e-catalog.py

Output:
    docs/testing/e2e/TEST_CATALOG.md - Generated test catalog
"""

import argparse
import os
import re
import json
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Set

@dataclass
class TestCase:
    """Represents a single It() test case"""
    name: str
    line_number: int
    file: str
    table_entries: List[str] = field(default_factory=list)

@dataclass
class TestSuite:
    """Represents a Describe() test suite"""
    name: str
    features: List[str]
    line_number: int
    file: str
    test_cases: List[TestCase] = field(default_factory=list)
    sub_suites: List['TestSuite'] = field(default_factory=list)

class E2ETestCatalogGenerator:
    """Generates catalog of E2E tests from Go test files"""

    def __init__(self, test_dir: str):
        self.test_dir = Path(test_dir)
        self.suites: List[TestSuite] = []
        self.features: Dict[str, List[TestSuite]] = defaultdict(list)

        # Regex patterns
        self.describe_pattern = re.compile(
            # Only top-level containers start a suite; nested Describe and Context
            # blocks belong to the suite that encloses them.
            r'^var\s+_\s+=\s+(?:ginkgo\.)?(?:Describe|Context)(?:TableSubtree)?\s*\(\s*"([^"]+)"(?:\s*,\s*feature\.(\w+))?(?:\s*,\s*feature\.(\w+))?(?:\s*,\s*feature\.(\w+))?',
            re.MULTILINE
        )
        self.it_pattern = re.compile(
            r'(?:ginkgo\.)?It\s*\(\s*"([^"]+)"',
            re.MULTILINE
        )
        self.entry_pattern = re.compile(
            r'(?:ginkgo\.)?Entry\s*\(\s*"([^"]+)"',
            re.MULTILINE
        )

    def scan_file(self, file_path: Path) -> List[TestSuite]:
        """Scan a single Go test file for test suites and cases"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
        except Exception as e:
            print(f"Warning: Could not read {file_path}: {e}")
            return []

        suites = []

        # Find all top-level suites. A spec belongs to the last suite that starts
        # before it, so each suite owns the text up to the next suite.
        matches = list(self.describe_pattern.finditer(content))
        for index, match in enumerate(matches):
            suite_name = match.group(1)
            suite_end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
            line_number = content[:match.start()].count('\n') + 1

            # Extract features (filter None values)
            features = [f for f in [match.group(2), match.group(3), match.group(4)] if f]

            suite = TestSuite(
                name=suite_name,
                features=features,
                line_number=line_number,
                file=str(file_path.relative_to(self.test_dir.parent.parent))
            )

            # Find It() blocks inside this suite
            for it_match in self.it_pattern.finditer(content, match.start(), suite_end):
                test_name = it_match.group(1)
                it_line = content[:it_match.start()].count('\n') + 1

                test_case = TestCase(
                    name=test_name,
                    line_number=it_line,
                    file=str(file_path.relative_to(self.test_dir.parent.parent))
                )
                suite.test_cases.append(test_case)

            # Find Entry() blocks for table-driven tests
            entries = []
            for entry_match in self.entry_pattern.finditer(content, match.start(), suite_end):
                entry_name = entry_match.group(1)
                entries.append(entry_name)

            if entries:
                # Add entries to first test case if found
                if suite.test_cases:
                    suite.test_cases[0].table_entries = entries

            suites.append(suite)

            # Track by feature
            for feature in features:
                self.features[feature].append(suite)

        return suites

    def scan_directory(self):
        """Scan all Go test files in directory"""
        test_files = list(self.test_dir.glob("**/*.go"))
        print(f"Scanning {len(test_files)} test files...")

        for file_path in sorted(test_files):
            suites = self.scan_file(file_path)
            self.suites.extend(suites)

        print(f"Found {len(self.suites)} test suites")
        print(f"Found {len(self.features)} unique features")

    def generate_markdown(self, output_path: Path):
        """Generate markdown catalog"""

        # Count statistics
        total_test_cases = sum(len(s.test_cases) for s in self.suites)
        total_table_entries = sum(
            len(tc.table_entries) for s in self.suites
            for tc in s.test_cases if tc.table_entries
        )

        md = []
        md.append("# E2E Test Catalog\n")
        md.append(f"> **Generated**: {self._current_date()}\n")
        md.append("> **Auto-generated**: Do not edit manually - regenerate with `python3 docs/scripts/generate-e2e-catalog.py`\n")
        md.append("")
        md.append("---\n")

        md.append("## Overview\n")
        md.append(f"This catalog documents all E2E tests in OVN-Kubernetes.\n")
        md.append("")
        md.append("**Statistics**:\n")
        md.append(f"- **Test Suites**: {len(self.suites)}")
        md.append(f"- **Test Cases**: {total_test_cases}")
        md.append(f"- **Table Entries**: {total_table_entries}")
        md.append(f"- **Features Covered**: {len(self.features)}")
        md.append(f"- **Test Files**: {len(set(s.file for s in self.suites))}\n")
        md.append("")
        md.append("---\n")

        md.append("## Tests by Feature\n")
        for feature in sorted(self.features.keys()):
            suites = self.features[feature]
            md.append(f"### {feature}\n")
            md.append(f"**Test Suites**: {len(suites)}\n")
            md.append("")

            for suite in sorted(suites, key=lambda s: s.name):
                md.append(f"#### {suite.name}\n")
                md.append(f"- **File**: `{suite.file}`")
                md.append(f"- **Features**: {', '.join(suite.features) if suite.features else 'None'}")
                md.append(f"- **Test Cases**: {len(suite.test_cases)}\n")

                if suite.test_cases:
                    md.append("**Tests**:")
                    for tc in suite.test_cases[:10]:  # Limit to first 10
                        md.append(f"- {tc.name}")
                        if tc.table_entries:
                            md.append(f"  - **Table Entries**: {len(tc.table_entries)}")

                    if len(suite.test_cases) > 10:
                        md.append(f"- ... and {len(suite.test_cases) - 10} more tests")
                md.append("")

        md.append("---\n")

        md.append("## All Test Suites\n")
        md.append("| Suite | Features | Tests | File |")
        md.append("|-------|----------|-------|------|")

        for suite in sorted(self.suites, key=lambda s: s.name):
            features_str = ', '.join(suite.features) if suite.features else '-'
            md.append(f"| {suite.name} | {features_str} | {len(suite.test_cases)} | `{suite.file}` |")

        md.append("")
        md.append("---\n")

        md.append("## Feature Coverage Matrix\n")
        md.append("| Feature | Suites | Test Cases |")
        md.append("|---------|--------|------------|")

        for feature in sorted(self.features.keys()):
            suites = self.features[feature]
            test_count = sum(len(s.test_cases) for s in suites)
            md.append(f"| {feature} | {len(suites)} | {test_count} |")

        md.append("")
        md.append("---\n")

        md.append("## Document Control\n")
        md.append("| Date | Generator |")
        md.append("|------|-----------|")
        md.append(f"| {self._current_date()} | generate-e2e-catalog.py |\n")

        # Write to file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(md))

        print(f"Generated catalog: {output_path}")

    def generate_json(self, output_path: Path):
        """Generate JSON catalog for programmatic access"""
        data = {
            "generated": self._current_date(),
            "statistics": {
                "total_suites": len(self.suites),
                "total_test_cases": sum(len(s.test_cases) for s in self.suites),
                "total_features": len(self.features),
                "test_files": len(set(s.file for s in self.suites))
            },
            "features": {
                feature: [asdict(s) for s in suites]
                for feature, suites in self.features.items()
            },
            "suites": [asdict(s) for s in self.suites]
        }

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)

        print(f"Generated JSON catalog: {output_path}")

    def _current_date(self):
        from datetime import datetime
        return datetime.now().strftime("%Y-%m-%d")

def main():
    """Main entry point"""
    repo_root = Path(__file__).parent.parent.parent  # docs/scripts/ -> docs/ -> repo root
    test_dir = repo_root / "test" / "e2e"

    # Reason: parsing arguments before any work lets --help exit without
    # overwriting the committed catalog files.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=repo_root / "docs" / "testing" / "e2e",
        help="directory that receives TEST_CATALOG.md and test_catalog.json (default: %(default)s)",
    )
    args = parser.parse_args()

    if not test_dir.exists():
        print(f"Error: Test directory not found: {test_dir}")
        return 1

    print(f"Generating E2E test catalog from: {test_dir}")

    generator = E2ETestCatalogGenerator(str(test_dir))
    generator.scan_directory()

    # Generate markdown catalog
    md_output = args.output_dir / "TEST_CATALOG.md"
    generator.generate_markdown(md_output)

    # Generate JSON catalog
    json_output = args.output_dir / "test_catalog.json"
    generator.generate_json(json_output)

    print("\nCatalog generation complete!")
    print(f"  Markdown: {md_output}")
    print(f"  JSON: {json_output}")

    return 0

if __name__ == "__main__":
    exit(main())
