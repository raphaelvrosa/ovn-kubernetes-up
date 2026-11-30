#!/usr/bin/env python3
"""
Documentation Coverage Tracker

Tracks documentation coverage across the codebase:
- Controllers with documentation
- CRDs with API reference
- E2E tests with documentation
- Traffic flows coverage
- Overall documentation health

Usage:
    ./track-doc-coverage.py
    ./track-doc-coverage.py --format json
    ./track-doc-coverage.py --output coverage-report.md

Exit Codes:
    0 - Always (this is a reporting tool)
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Set, Optional


@dataclass
class CoverageMetrics:
    """Documentation coverage metrics"""
    total_controllers: int = 0
    documented_controllers: int = 0
    total_crds: int = 0
    documented_crds: int = 0
    total_e2e_tests: int = 0
    documented_e2e_tests: int = 0
    total_traffic_flows: int = 0  # Expected flows
    documented_traffic_flows: int = 0
    total_docs: int = 0
    linting_errors: int = 0
    broken_links: int = 0

    def controller_coverage(self) -> float:
        """Calculate controller documentation coverage percentage"""
        if self.total_controllers == 0:
            return 100.0
        return (self.documented_controllers / self.total_controllers) * 100

    def crd_coverage(self) -> float:
        """Calculate CRD documentation coverage percentage"""
        if self.total_crds == 0:
            return 100.0
        return (self.documented_crds / self.total_crds) * 100

    def e2e_coverage(self) -> float:
        """Calculate E2E test documentation coverage percentage"""
        if self.total_e2e_tests == 0:
            return 100.0
        return (self.documented_e2e_tests / self.total_e2e_tests) * 100

    def traffic_flow_coverage(self) -> float:
        """Calculate traffic flow documentation coverage percentage"""
        if self.total_traffic_flows == 0:
            return 100.0
        return (self.documented_traffic_flows / self.total_traffic_flows) * 100

    def overall_coverage(self) -> float:
        """Calculate overall documentation coverage percentage"""
        total_items = (self.total_controllers + self.total_crds +
                      self.total_e2e_tests + self.total_traffic_flows)
        if total_items == 0:
            return 100.0

        documented_items = (self.documented_controllers + self.documented_crds +
                          self.documented_e2e_tests + self.documented_traffic_flows)
        return (documented_items / total_items) * 100


class DocCoverageTracker:
    """Tracks documentation coverage"""

    # Controller file patterns
    CONTROLLER_PATTERNS = [
        'pkg/controller/*/controller.go',
        'pkg/controller/*/*_controller.go'
    ]

    # CRD file patterns
    CRD_PATTERNS = [
        'config/crd/**/*.yaml'
    ]

    # E2E test patterns
    E2E_TEST_PATTERNS = [
        'test/e2e/*_test.go'
    ]

    # Expected traffic flow categories
    TRAFFIC_FLOW_CATEGORIES = [
        'pod-lifecycle',
        'service-load-balancing',
        'egress-traffic',
        'network-policy',
        'multi-network',
        'hybrid-overlay'
    ]

    def __init__(self, base_path: Path = Path('.')):
        self.base_path = base_path.resolve()
        self.metrics = CoverageMetrics()
        self.controllers_found: Set[str] = set()
        self.controllers_documented: Set[str] = set()
        self.crds_found: Set[str] = set()
        self.crds_documented: Set[str] = set()

    def find_controllers(self) -> None:
        """Find all controller implementations"""
        for pattern in self.CONTROLLER_PATTERNS:
            for file_path in self.base_path.glob(pattern):
                # Extract controller name from path
                controller_name = self.extract_controller_name(file_path)
                if controller_name:
                    self.controllers_found.add(controller_name)

        self.metrics.total_controllers = len(self.controllers_found)

    def extract_controller_name(self, file_path: Path) -> Optional[str]:
        """Extract controller name from file path"""
        # pkg/controller/egressip/controller.go → egressip
        parts = file_path.parts
        if 'controller' in parts:
            idx = parts.index('controller')
            if idx + 1 < len(parts):
                return parts[idx + 1]
        return None

    def check_controller_docs(self) -> None:
        """Check which controllers have documentation"""
        docs_dir = self.base_path / 'docs' / 'controllers'
        if not docs_dir.exists():
            return

        # Name mappings (code → doc)
        name_mappings = {
            'egressip': 'egress-ip-controller',
            'egressfirewall': 'egress-firewall-controller',
            'egressservice': 'egress-service-controller',
            'egressqos': 'egress-qos-controller',
            'networkpolicy': 'network-policy-controller',
            'adminnetworkpolicy': 'admin-network-policy-controller',
            'hybrid': 'hybrid-overlay-controller'
        }

        for controller in self.controllers_found:
            # Check for exact match or mapped name
            doc_name = name_mappings.get(controller, controller)
            doc_file = docs_dir / f"{doc_name}.md"

            if doc_file.exists():
                self.controllers_documented.add(controller)

        self.metrics.documented_controllers = len(self.controllers_documented)

    def find_crds(self) -> None:
        """Find all CRD definitions"""
        for pattern in self.CRD_PATTERNS:
            for file_path in self.base_path.glob(pattern):
                # Extract CRD name from filename
                # k8s.ovn.org_egressips.yaml → egressips
                crd_name = self.extract_crd_name(file_path)
                if crd_name:
                    self.crds_found.add(crd_name)

        self.metrics.total_crds = len(self.crds_found)

    def extract_crd_name(self, file_path: Path) -> Optional[str]:
        """Extract CRD name from filename"""
        # k8s.ovn.org_egressips.yaml → egressips
        filename = file_path.name
        match = re.match(r'.*_([^.]+)\..*\.yaml$', filename)
        if match:
            return match.group(1)
        return None

    def check_crd_docs(self) -> None:
        """Check which CRDs have API reference documentation"""
        api_ref_dir = self.base_path / 'docs' / 'api-reference' / 'crds'
        if not api_ref_dir.exists():
            return

        for crd in self.crds_found:
            # Singular form for doc names
            doc_name = self.singularize_crd_name(crd)
            doc_file = api_ref_dir / f"{doc_name}.md"

            if doc_file.exists():
                self.crds_documented.add(crd)

        self.metrics.documented_crds = len(self.crds_documented)

    def singularize_crd_name(self, plural_name: str) -> str:
        """Convert plural CRD name to singular for doc filename"""
        # Simple singularization (handles most cases)
        if plural_name.endswith('ies'):
            return plural_name[:-3] + 'y'
        elif plural_name.endswith('es'):
            return plural_name[:-2]
        elif plural_name.endswith('s'):
            return plural_name[:-1]
        return plural_name

    def count_e2e_tests(self) -> None:
        """Count E2E test files"""
        for pattern in self.E2E_TEST_PATTERNS:
            test_files = list(self.base_path.glob(pattern))
            self.metrics.total_e2e_tests = len(test_files)

        # Check for E2E testing documentation
        testing_docs_dir = self.base_path / 'docs' / 'testing'
        if testing_docs_dir.exists():
            e2e_docs = list(testing_docs_dir.glob('e2e-*.md'))
            self.metrics.documented_e2e_tests = len(e2e_docs)

    def count_traffic_flows(self) -> None:
        """Count traffic flow documentation"""
        flows_dir = self.base_path / 'docs' / 'traffic-flows'
        if not flows_dir.exists():
            self.metrics.total_traffic_flows = len(self.TRAFFIC_FLOW_CATEGORIES)
            return

        # Expected flows based on categories
        self.metrics.total_traffic_flows = len(self.TRAFFIC_FLOW_CATEGORIES)

        # Count documented flows
        flow_docs = list(flows_dir.glob('*.md'))
        # Exclude index.md
        flow_docs = [f for f in flow_docs if f.name != 'index.md']
        self.metrics.documented_traffic_flows = len(flow_docs)

    def count_total_docs(self) -> None:
        """Count total documentation files"""
        docs_dir = self.base_path / 'docs'
        if docs_dir.exists():
            all_docs = list(docs_dir.glob('**/*.md'))
            self.metrics.total_docs = len(all_docs)

    def gather_quality_metrics(self) -> None:
        """Gather quality metrics from linting results"""
        # This would ideally read from linting artifacts
        # For now, we'll skip this or read from recent runs
        pass

    def generate_report(self) -> str:
        """Generate coverage report"""
        report = []
        report.append("# Documentation Coverage Report")
        report.append("")
        report.append(f"**Generated**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        report.append(f"**Repository**: {self.base_path.name}")
        report.append("")

        # Overall summary
        report.append("## Overall Summary")
        report.append("")
        report.append(f"**Overall Coverage**: {self.metrics.overall_coverage():.1f}%")
        report.append(f"**Total Documentation Files**: {self.metrics.total_docs}")
        report.append("")

        # Coverage by category
        report.append("## Coverage by Category")
        report.append("")
        report.append("| Category | Documented | Total | Coverage |")
        report.append("|----------|------------|-------|----------|")

        report.append(f"| Controllers | {self.metrics.documented_controllers} | "
                     f"{self.metrics.total_controllers} | "
                     f"{self.metrics.controller_coverage():.1f}% |")

        report.append(f"| CRDs | {self.metrics.documented_crds} | "
                     f"{self.metrics.total_crds} | "
                     f"{self.metrics.crd_coverage():.1f}% |")

        report.append(f"| E2E Tests | {self.metrics.documented_e2e_tests} | "
                     f"{self.metrics.total_e2e_tests} | "
                     f"{self.metrics.e2e_coverage():.1f}% |")

        report.append(f"| Traffic Flows | {self.metrics.documented_traffic_flows} | "
                     f"{self.metrics.total_traffic_flows} | "
                     f"{self.metrics.traffic_flow_coverage():.1f}% |")

        report.append("")

        # Details: Controllers
        if self.controllers_found:
            report.append("## Controller Documentation Status")
            report.append("")

            documented = sorted(self.controllers_documented)
            undocumented = sorted(self.controllers_found - self.controllers_documented)

            if documented:
                report.append("### ✅ Documented Controllers")
                report.append("")
                for controller in documented:
                    report.append(f"- {controller}")
                report.append("")

            if undocumented:
                report.append("### ❌ Undocumented Controllers")
                report.append("")
                for controller in undocumented:
                    report.append(f"- {controller}")
                report.append("")

        # Details: CRDs
        if self.crds_found:
            report.append("## CRD API Reference Status")
            report.append("")

            documented = sorted(self.crds_documented)
            undocumented = sorted(self.crds_found - self.crds_documented)

            if documented:
                report.append("### ✅ Documented CRDs")
                report.append("")
                for crd in documented:
                    report.append(f"- {crd}")
                report.append("")

            if undocumented:
                report.append("### ❌ Missing API Reference")
                report.append("")
                for crd in undocumented:
                    report.append(f"- {crd}")
                report.append("")

        # Recommendations
        report.append("## Recommendations")
        report.append("")

        if self.metrics.controller_coverage() < 100:
            missing = self.metrics.total_controllers - self.metrics.documented_controllers
            report.append(f"- **Controllers**: Document {missing} remaining controller(s)")

        if self.metrics.crd_coverage() < 100:
            missing = self.metrics.total_crds - self.metrics.documented_crds
            report.append(f"- **CRDs**: Create API reference for {missing} CRD(s)")

        if self.metrics.traffic_flow_coverage() < 100:
            missing = self.metrics.total_traffic_flows - self.metrics.documented_traffic_flows
            report.append(f"- **Traffic Flows**: Document {missing} traffic flow(s)")

        if self.metrics.overall_coverage() >= 90:
            report.append(f"- ✅ **Excellent coverage** ({self.metrics.overall_coverage():.1f}%) - maintain current quality")
        elif self.metrics.overall_coverage() >= 75:
            report.append(f"- ⚠️  **Good coverage** ({self.metrics.overall_coverage():.1f}%) - continue improving")
        else:
            report.append(f"- ❌ **Coverage needs improvement** ({self.metrics.overall_coverage():.1f}%) - prioritize documentation")

        report.append("")

        return "\n".join(report)

    def generate_json_report(self) -> str:
        """Generate JSON coverage report"""
        data = {
            'timestamp': datetime.now().isoformat(),
            'summary': {
                'overall_coverage': round(self.metrics.overall_coverage(), 2),
                'total_docs': self.metrics.total_docs
            },
            'coverage': {
                'controllers': {
                    'documented': self.metrics.documented_controllers,
                    'total': self.metrics.total_controllers,
                    'percentage': round(self.metrics.controller_coverage(), 2)
                },
                'crds': {
                    'documented': self.metrics.documented_crds,
                    'total': self.metrics.total_crds,
                    'percentage': round(self.metrics.crd_coverage(), 2)
                },
                'e2e_tests': {
                    'documented': self.metrics.documented_e2e_tests,
                    'total': self.metrics.total_e2e_tests,
                    'percentage': round(self.metrics.e2e_coverage(), 2)
                },
                'traffic_flows': {
                    'documented': self.metrics.documented_traffic_flows,
                    'total': self.metrics.total_traffic_flows,
                    'percentage': round(self.metrics.traffic_flow_coverage(), 2)
                }
            },
            'details': {
                'controllers': {
                    'documented': sorted(self.controllers_documented),
                    'undocumented': sorted(self.controllers_found - self.controllers_documented)
                },
                'crds': {
                    'documented': sorted(self.crds_documented),
                    'undocumented': sorted(self.crds_found - self.crds_documented)
                }
            }
        }
        return json.dumps(data, indent=2)

    def run(self) -> None:
        """Run coverage tracking"""
        print("Scanning codebase for documentation coverage...", file=sys.stderr)

        self.find_controllers()
        self.check_controller_docs()

        self.find_crds()
        self.check_crd_docs()

        self.count_e2e_tests()
        self.count_traffic_flows()
        self.count_total_docs()
        self.gather_quality_metrics()

        print("Coverage analysis complete.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(
        description='Track documentation coverage across codebase',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    parser.add_argument('--format', choices=['text', 'json'], default='text',
                       help='Output format (default: text)')
    parser.add_argument('--output', type=str,
                       help='Output file (default: stdout)')

    args = parser.parse_args()

    # Create tracker and run
    tracker = DocCoverageTracker()
    tracker.run()

    # Generate report
    if args.format == 'json':
        report = tracker.generate_json_report()
    else:
        report = tracker.generate_report()

    # Output
    if args.output:
        with open(args.output, 'w') as f:
            f.write(report)
        print(f"Report written to: {args.output}", file=sys.stderr)
    else:
        print(report)


if __name__ == '__main__':
    main()
