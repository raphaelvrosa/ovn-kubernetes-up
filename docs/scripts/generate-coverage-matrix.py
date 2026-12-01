#!/usr/bin/env python3
"""
Test Coverage Matrix Generator

Analyzes test coverage across OVN-Kubernetes controllers and generates
a comprehensive coverage matrix showing which controllers have unit tests,
integration tests, and E2E tests.

Usage:
    python3 scripts/generate-coverage-matrix.py

Output:
    docs/testing/coverage/matrix.md - Test coverage matrix
    docs/testing/coverage/gaps.md - Gap analysis and recommendations
"""

import argparse
import os
import re
import json
import yaml
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass, field
from typing import List, Dict, Set, Optional

@dataclass
class Controller:
    """Represents a controller with its test coverage"""
    name: str
    tier: str  # cluster, zone, node
    package_path: str
    sources: List[str] = field(default_factory=list)
    e2e_features: List[str] = field(default_factory=list)
    extra_tests: List[str] = field(default_factory=list)
    unit_tests: List[str] = field(default_factory=list)
    has_ovsdb_harness: bool = False
    e2e_tests: List[str] = field(default_factory=list)
    test_file_count: int = 0
    ovsdb_harness_usage: int = 0

@dataclass
class CoverageStats:
    """Overall coverage statistics"""
    total_controllers: int = 0
    controllers_with_unit_tests: int = 0
    controllers_with_integration_tests: int = 0
    controllers_with_e2e_tests: int = 0
    controllers_with_full_coverage: int = 0
    controllers_with_no_tests: int = 0

class CoverageMatrixGenerator:
    """Generates test coverage matrix for OVN-Kubernetes controllers"""

    def __init__(self, repo_root: str):
        self.repo_root = Path(repo_root)
        self.controllers: List[Controller] = []
        self.stats = CoverageStats()

        # Controller definitions (from the controller registry)
        self.controller_defs = self._load_controller_definitions()

    # Go packages that hold several controllers; only test files named after
    # the controller's own source files count there.
    SHARED_PACKAGES = (
        "go-controller/pkg/ovn",
        "go-controller/pkg/node",
        "go-controller/pkg/clustermanager",
        "go-controller/pkg/networkmanager",
    )

    def _load_controller_definitions(self) -> List[Dict]:
        """Load controller definitions from docs/controllers/controllers.yaml"""
        registry = yaml.safe_load(
            (self.repo_root / "docs/controllers/controllers.yaml").read_text(encoding="utf-8"))
        definitions = []
        for entry in registry["controllers"]:
            sources = [entry["source"]] + [extra["source"] for extra in entry.get("also", [])]
            definitions.append({
                "name": entry["name"],
                "tier": entry["tier"],
                "package": str(Path(entry["source"]).parent),
                "sources": sources,
                "e2e_features": entry.get("e2e_features", []),
                "tests": entry.get("tests", []),
            })
        return definitions

    def _test_files(self, controller: Controller) -> List[Path]:
        """Return the unit test files that belong to a controller"""
        extra = [self.repo_root / test for test in controller.extra_tests]
        package_path = self.repo_root / controller.package_path
        if not package_path.exists():
            return extra
        test_files = sorted(package_path.glob("*_test.go"))
        if controller.package_path in self.SHARED_PACKAGES:
            stems = {Path(source).stem for source in controller.sources}
            test_files = [t for t in test_files if any(t.name.startswith(stem) for stem in stems)]
        return sorted(set(test_files) | {t for t in extra if t.exists()})

    def analyze_coverage(self):
        """Analyze test coverage for all controllers"""
        print("Analyzing test coverage...")

        for ctrl_def in self.controller_defs:
            controller = Controller(
                name=ctrl_def["name"],
                tier=ctrl_def["tier"],
                package_path=ctrl_def["package"],
                sources=ctrl_def["sources"],
                e2e_features=ctrl_def["e2e_features"],
                extra_tests=ctrl_def["tests"]
            )

            # Find test files
            self._find_unit_tests(controller)

            # Check for OVSDB harness usage
            self._check_ovsdb_harness(controller)

            # Find E2E tests
            self._find_e2e_tests(controller)

            self.controllers.append(controller)

        # Calculate statistics
        self._calculate_stats()

        print(f"Analyzed {len(self.controllers)} controllers")

    def _find_unit_tests(self, controller: Controller):
        """Find unit test files for controller"""
        test_files = self._test_files(controller)
        controller.test_file_count = len(test_files)

        for test_file in test_files:
            controller.unit_tests.append(str(test_file.relative_to(self.repo_root)))

    def _check_ovsdb_harness(self, controller: Controller):
        """Check if controller tests use OVSDB harness"""
        test_files = self._test_files(controller)

        for test_file in test_files:
            try:
                with open(test_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                    # Check for libovsdb test harness usage
                    if 'libovsdbtest.NewNBTestHarness' in content or \
                       'libovsdbtest.NewSBTestHarness' in content or \
                       'libovsdbtest.TestSetup' in content:
                        controller.has_ovsdb_harness = True

                        # Count harness usages
                        controller.ovsdb_harness_usage += content.count('NewNBTestHarness')
                        controller.ovsdb_harness_usage += content.count('NewSBTestHarness')

            except Exception as e:
                print(f"Warning: Could not read {test_file}: {e}")

    def _find_e2e_tests(self, controller: Controller):
        """Find E2E tests related to controller"""
        # Load E2E test catalog
        catalog_path = self.repo_root / "docs/testing/e2e/test_catalog.json"

        if not catalog_path.exists():
            return

        try:
            with open(catalog_path, 'r', encoding='utf-8') as f:
                catalog = json.load(f)

            # The registry names the e2e feature labels that exercise each controller
            for feature in controller.e2e_features:
                for suite in catalog.get("features", {}).get(feature, []):
                    controller.e2e_tests.append(suite["name"])

        except Exception as e:
            print(f"Warning: Could not load E2E catalog: {e}")

    def _calculate_stats(self):
        """Calculate coverage statistics"""
        self.stats.total_controllers = len(self.controllers)

        for controller in self.controllers:
            has_unit = len(controller.unit_tests) > 0
            has_integration = controller.has_ovsdb_harness
            has_e2e = len(controller.e2e_tests) > 0

            if has_unit:
                self.stats.controllers_with_unit_tests += 1
            if has_integration:
                self.stats.controllers_with_integration_tests += 1
            if has_e2e:
                self.stats.controllers_with_e2e_tests += 1
            if has_unit and has_integration and has_e2e:
                self.stats.controllers_with_full_coverage += 1
            if not has_unit and not has_integration and not has_e2e:
                self.stats.controllers_with_no_tests += 1

    def generate_matrix(self, output_path: Path):
        """Generate coverage matrix markdown"""
        md = []

        md.append("# Test Coverage Matrix\n")
        md.append(f"> **Generated**: {self._current_date()}\n")
        md.append("> **Auto-generated**: Regenerate with `python3 docs/scripts/generate-coverage-matrix.py`\n")
        md.append("")
        md.append("---\n")

        # Overview
        md.append("## Overview\n")
        md.append("This matrix shows test coverage across all OVN-Kubernetes controllers.\n")
        md.append("")

        # Statistics
        md.append("**Coverage Statistics**:\n")
        md.append(f"- **Total Controllers**: {self.stats.total_controllers}")
        md.append(f"- **With Unit Tests**: {self.stats.controllers_with_unit_tests} ({self._percent(self.stats.controllers_with_unit_tests, self.stats.total_controllers)})")
        md.append(f"- **With Integration Tests**: {self.stats.controllers_with_integration_tests} ({self._percent(self.stats.controllers_with_integration_tests, self.stats.total_controllers)})")
        md.append(f"- **With E2E Tests**: {self.stats.controllers_with_e2e_tests} ({self._percent(self.stats.controllers_with_e2e_tests, self.stats.total_controllers)})")
        md.append(f"- **Full Coverage** (all 3 types): {self.stats.controllers_with_full_coverage} ({self._percent(self.stats.controllers_with_full_coverage, self.stats.total_controllers)})")
        md.append(f"- **No Tests**: {self.stats.controllers_with_no_tests} ({self._percent(self.stats.controllers_with_no_tests, self.stats.total_controllers)})\n")
        md.append("")
        md.append("---\n")

        # Matrix by tier
        for tier_name, tier_label in [("cluster-manager", "Tier 1: Cluster Manager"),
                                        ("zone", "Tier 2: Zone Controllers"),
                                        ("node", "Tier 3: Node Controllers"),
                                        ("network-manager", "Network Manager")]:
            md.append(f"## {tier_label}\n")
            md.append("")
            md.append("| Controller | Unit Tests | Integration | E2E Tests | Coverage |")
            md.append("|------------|------------|-------------|-----------|----------|")

            tier_controllers = [c for c in self.controllers if c.tier == tier_name]

            for controller in sorted(tier_controllers, key=lambda c: c.name):
                unit_mark = "✅" if len(controller.unit_tests) > 0 else "❌"
                integration_mark = "✅" if controller.has_ovsdb_harness else "❌"
                e2e_mark = "✅" if len(controller.e2e_tests) > 0 else "❌"

                coverage_score = sum([
                    1 if len(controller.unit_tests) > 0 else 0,
                    1 if controller.has_ovsdb_harness else 0,
                    1 if len(controller.e2e_tests) > 0 else 0
                ])
                coverage_pct = f"{(coverage_score / 3) * 100:.0f}%"

                unit_detail = f"{unit_mark} ({controller.test_file_count} files)"
                integration_detail = f"{integration_mark}"
                if controller.has_ovsdb_harness:
                    integration_detail += f" ({controller.ovsdb_harness_usage} uses)"
                e2e_detail = f"{e2e_mark}"
                if len(controller.e2e_tests) > 0:
                    e2e_detail += f" ({len(controller.e2e_tests)} suites)"

                md.append(f"| {controller.name} | {unit_detail} | {integration_detail} | {e2e_detail} | {coverage_pct} |")

            md.append("")

        md.append("---\n")

        # Legend
        md.append("## Legend\n")
        md.append("")
        md.append("- **Unit Tests**: `*_test.go` files in the controller's package; in packages shared by several controllers, only files named after the controller's source files")
        md.append("- **Integration**: Tests using OVSDB harness (libovsdbtest)")
        md.append("- **E2E Tests**: suites in `test/e2e/` that carry a feature label mapped to the controller in `docs/controllers/controllers.yaml`")
        md.append("- **Coverage**: Percentage of test types present (Unit + Integration + E2E) / 3\n")
        md.append("")

        md.append("**Coverage Levels**:")
        md.append("- **100%**: All 3 test types present")
        md.append("- **67%**: 2 of 3 test types present")
        md.append("- **33%**: 1 of 3 test types present")
        md.append("- **0%**: No tests\n")
        md.append("")

        md.append("---\n")

        # See Also
        md.append("## See Also\n")
        md.append("")
        md.append("- [Gap Analysis](gaps.md) - Coverage gaps and recommendations")
        md.append("- [Testing Documentation](../index.md) - Testing patterns and guides")
        md.append("- [Controller Documentation](../../controllers/index.md) - Controller implementation details\n")
        md.append("")

        md.append("---\n")

        md.append("## Document Control\n")
        md.append("")
        md.append("| Version | Date | Generator | Changes |")
        md.append("|---------|------|-----------|---------|")
        md.append(f"| - | {self._current_date()} | generate-coverage-matrix.py | Generated |\n")

        # Write file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(md))

        print(f"Generated coverage matrix: {output_path}")

    def generate_gap_analysis(self, output_path: Path):
        """Generate gap analysis and recommendations"""
        md = []

        md.append("# Test Coverage Gap Analysis\n")
        md.append(f"> **Generated**: {self._current_date()}\n")
        md.append("> **Purpose**: Identify testing gaps and provide recommendations\n")
        md.append("")
        md.append("---\n")

        md.append("## Executive Summary\n")
        md.append("")

        # Find gaps
        no_unit = [c for c in self.controllers if len(c.unit_tests) == 0]
        no_integration = [c for c in self.controllers if not c.has_ovsdb_harness]
        no_e2e = [c for c in self.controllers if len(c.e2e_tests) == 0]
        no_tests = [c for c in self.controllers if len(c.unit_tests) == 0 and not c.has_ovsdb_harness and len(c.e2e_tests) == 0]

        # Count unique controllers with any gap
        controllers_with_gaps = set()
        for c in no_unit + no_integration + no_e2e:
            controllers_with_gaps.add(c.name)

        md.append(f"**Coverage Gaps Identified**: {len(controllers_with_gaps)} controllers with gaps\n")
        md.append("")
        md.append(f"- **Missing Unit Tests**: {len(no_unit)} controllers")
        md.append(f"- **Missing Integration Tests**: {len(no_integration)} controllers")
        md.append(f"- **Missing E2E Tests**: {len(no_e2e)} controllers")
        md.append(f"- **No Tests At All**: {len(no_tests)} controllers ⚠️\n")
        md.append("")

        if len(no_tests) == 0:
            md.append("✅ **Good News**: All controllers have at least one type of test coverage!\n")
        else:
            md.append("⚠️ **Critical**: Some controllers have no test coverage at all.\n")

        md.append("")
        md.append("---\n")

        # Gap details
        md.append("## Coverage Gaps by Type\n")
        md.append("")

        # No unit tests
        if no_unit:
            md.append(f"### Controllers Missing Unit Tests ({len(no_unit)})\n")
            md.append("")
            for controller in sorted(no_unit, key=lambda c: c.name):
                md.append(f"- **{controller.name}** ({controller.tier})")
                md.append(f"  - Package: `{controller.package_path}`")
                md.append(f"  - Recommendation: Add unit tests for core logic\n")
            md.append("")

        # No integration tests
        if no_integration:
            md.append(f"### Controllers Missing Integration Tests ({len(no_integration)})\n")
            md.append("")
            for controller in sorted(no_integration, key=lambda c: c.name):
                md.append(f"- **{controller.name}** ({controller.tier})")
                md.append(f"  - Package: `{controller.package_path}`")
                if controller.tier == "zone":
                    md.append(f"  - Recommendation: Add OVSDB harness tests for NBDB/SBDB interactions\n")
                else:
                    md.append(f"  - Note: Node controllers may not need OVSDB harness tests\n")
            md.append("")

        # No E2E tests
        if no_e2e:
            md.append(f"### Controllers Missing E2E Tests ({len(no_e2e)})\n")
            md.append("")
            for controller in sorted(no_e2e, key=lambda c: c.name):
                md.append(f"- **{controller.name}** ({controller.tier})")
                md.append(f"  - Package: `{controller.package_path}`")
                md.append(f"  - Recommendation: Add end-to-end tests for user-facing features\n")
            md.append("")

        md.append("---\n")

        # Recommendations
        md.append("## Recommendations\n")
        md.append("")

        md.append("### Priority 1: Critical Gaps (No Tests)\n")
        md.append("")
        if no_tests:
            for controller in sorted(no_tests, key=lambda c: c.name):
                md.append(f"- [ ] **{controller.name}**: Add basic unit tests")
        else:
            md.append("✅ No critical gaps - all controllers have some test coverage!\n")
        md.append("")

        md.append("### Priority 2: Integration Test Coverage\n")
        md.append("")
        md.append("Controllers that interact with NBDB/SBDB should have integration tests:\n")
        md.append("")
        for controller in sorted(no_integration, key=lambda c: c.name):
            if controller.tier == "zone":
                md.append(f"- [ ] **{controller.name}**: Add OVSDB harness tests")
        md.append("")

        md.append("### Priority 3: E2E Test Coverage\n")
        md.append("")
        md.append("User-facing features should have E2E tests:\n")
        md.append("")
        for controller in sorted(no_e2e[:5], key=lambda c: c.name):  # Top 5
            md.append(f"- [ ] **{controller.name}**: Add E2E test scenarios")
        if len(no_e2e) > 5:
            md.append(f"- ... and {len(no_e2e) - 5} more controllers\n")
        md.append("")

        md.append("---\n")

        # Best Practices
        md.append("## Testing Best Practices\n")
        md.append("")

        md.append("### When to Write Unit Tests\n")
        md.append("")
        md.append("✅ **Always write unit tests for**:")
        md.append("- Business logic (IPAM, allocation algorithms)")
        md.append("- State machines and reconciliation loops")
        md.append("- Data transformations")
        md.append("- Error handling paths\n")
        md.append("")

        md.append("### When to Write Integration Tests\n")
        md.append("")
        md.append("✅ **Write integration tests when controller**:")
        md.append("- Writes to NBDB/SBDB (use OVSDB harness)")
        md.append("- Interacts with multiple K8s resources")
        md.append("- Has complex state synchronization")
        md.append("- Implements leader election\n")
        md.append("")

        md.append("### When to Write E2E Tests\n")
        md.append("")
        md.append("✅ **Write E2E tests for**:")
        md.append("- User-facing features (Services, NetworkPolicy, EgressIP)")
        md.append("- Multi-component workflows")
        md.append("- Cross-node traffic scenarios")
        md.append("- Regression prevention for critical bugs\n")
        md.append("")

        md.append("---\n")

        # Testing guides
        md.append("## Testing Guides\n")
        md.append("")
        md.append("**Unit Testing**:")
        md.append("- [Ginkgo/Gomega Patterns](../unit/ginkgo-gomega.md)")
        md.append("- [OVSDB Test Harness](../unit/ovsdb-harness.md)")
        md.append("- [Table-Driven Tests](../unit/table-driven-tests.md)")
        md.append("- [Mocking Patterns](../unit/mocking.md)\n")
        md.append("")
        md.append("**Integration Testing**:")
        md.append("- [Integration Testing Overview](../integration/index.md)")
        md.append("- [libovsdb Operations](../integration/libovsdb-operations.md)\n")
        md.append("")
        md.append("**E2E Testing**:")
        md.append("- [E2E Testing Patterns](../e2e/index.md)")
        md.append("- [E2E Test Catalog](../e2e/TEST_CATALOG.md)\n")
        md.append("")

        md.append("---\n")

        md.append("## Document Control\n")
        md.append("")
        md.append("| Version | Date | Generator | Changes |")
        md.append("|---------|------|-----------|---------|")
        md.append(f"| - | {self._current_date()} | generate-coverage-matrix.py | Generated |\n")

        # Write file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(md))

        print(f"Generated gap analysis: {output_path}")

    def _percent(self, count: int, total: int) -> str:
        """Calculate percentage"""
        if total == 0:
            return "0%"
        return f"{(count / total) * 100:.0f}%"

    def _current_date(self):
        """Get current date"""
        from datetime import datetime
        return datetime.now().strftime("%Y-%m-%d")

def main():
    """Main entry point"""
    repo_root = Path(__file__).parent.parent.parent  # docs/scripts/ -> docs/ -> repo root

    # Reason: parsing arguments before any work lets --help exit without
    # overwriting the committed matrix and gap files.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=repo_root / "docs/testing/coverage",
        help="directory that receives matrix.md and gaps.md (default: %(default)s)",
    )
    args = parser.parse_args()

    print(f"Generating test coverage matrix from: {repo_root}")

    generator = CoverageMatrixGenerator(str(repo_root))
    generator.analyze_coverage()

    # Generate matrix
    matrix_output = args.output_dir / "matrix.md"
    generator.generate_matrix(matrix_output)

    # Generate gap analysis
    gaps_output = args.output_dir / "gaps.md"
    generator.generate_gap_analysis(gaps_output)

    print("\nCoverage analysis complete!")
    print(f"  Matrix: {matrix_output}")
    print(f"  Gap Analysis: {gaps_output}")

    return 0

if __name__ == "__main__":
    exit(main())
