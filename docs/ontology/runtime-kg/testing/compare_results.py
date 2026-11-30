#!/usr/bin/env python3
"""
Results Comparison Tool
=======================
Compare validation test results between runs to detect regressions.

Usage:
    python3 compare_results.py \
        --baseline results-v1/test-suite-report.json \
        --current results-v2/test-suite-report.json \
        [--output comparison-report.json]
"""

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(levelname)s: %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class QueryComparison:
    """Comparison for a single query across samples."""
    query_name: str
    baseline_pass_rate: float
    current_pass_rate: float
    pass_rate_change: float
    regression: bool
    improvement: bool

    # Per-sample breakdown
    samples_regressed: List[str] = field(default_factory=list)
    samples_improved: List[str] = field(default_factory=list)
    samples_unchanged: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        """Convert to dictionary."""
        return asdict(self)


@dataclass
class SampleComparison:
    """Comparison for a single sample between runs."""
    sample_id: str
    baseline_health: float
    current_health: float
    health_change: float
    baseline_violations: int
    current_violations: int
    violations_change: int
    regression: bool
    improvement: bool

    # Query-level changes
    queries_regressed: int = 0
    queries_improved: int = 0
    new_failures: List[str] = field(default_factory=list)
    new_passes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        """Convert to dictionary."""
        return asdict(self)


@dataclass
class ComparisonReport:
    """Aggregate comparison report."""
    baseline_timestamp: str
    current_timestamp: str

    # Overall metrics
    total_samples: int
    samples_regressed: int
    samples_improved: int
    samples_unchanged: int

    avg_health_baseline: float
    avg_health_current: float
    avg_health_change: float

    total_violations_baseline: int
    total_violations_current: int
    total_violations_change: int

    # Detailed comparisons
    sample_comparisons: List[SampleComparison] = field(default_factory=list)
    query_comparisons: List[QueryComparison] = field(default_factory=list)

    # Regressions (critical)
    critical_regressions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        """Convert to dictionary."""
        d = asdict(self)
        d['sample_comparisons'] = [s.to_dict() for s in self.sample_comparisons]
        d['query_comparisons'] = [q.to_dict() for q in self.query_comparisons]
        return d


class ResultsComparator:
    """Compare validation test results."""

    def __init__(self, baseline_file: Path, current_file: Path):
        """Initialize comparator."""
        self.baseline_file = baseline_file
        self.current_file = current_file

        # Load reports
        with open(baseline_file) as f:
            self.baseline = json.load(f)

        with open(current_file) as f:
            self.current = json.load(f)

        logger.info(f"Loaded baseline: {baseline_file}")
        logger.info(f"  Samples: {self.baseline['total_samples']}")
        logger.info(f"  Avg Health: {self.baseline['avg_health_score']}%")

        logger.info(f"Loaded current: {current_file}")
        logger.info(f"  Samples: {self.current['total_samples']}")
        logger.info(f"  Avg Health: {self.current['avg_health_score']}%")

    def compare(self) -> ComparisonReport:
        """Perform full comparison."""
        logger.info("Comparing results...")

        # Compare samples
        sample_comparisons = self._compare_samples()

        # Compare queries
        query_comparisons = self._compare_queries()

        # Calculate aggregate metrics
        samples_regressed = sum(1 for s in sample_comparisons if s.regression)
        samples_improved = sum(1 for s in sample_comparisons if s.improvement)
        samples_unchanged = len(sample_comparisons) - samples_regressed - samples_improved

        avg_health_change = self.current['avg_health_score'] - self.baseline['avg_health_score']
        violations_change = self.current['total_violations'] - self.baseline['total_violations']

        # Identify critical regressions
        critical_regressions = []
        for sc in sample_comparisons:
            if sc.regression and sc.health_change < -10:
                critical_regressions.append(
                    f"{sc.sample_id}: Health dropped {sc.health_change:.1f}% "
                    f"({sc.baseline_health}% → {sc.current_health}%)"
                )

        report = ComparisonReport(
            baseline_timestamp=self.baseline['timestamp'],
            current_timestamp=self.current['timestamp'],
            total_samples=len(sample_comparisons),
            samples_regressed=samples_regressed,
            samples_improved=samples_improved,
            samples_unchanged=samples_unchanged,
            avg_health_baseline=self.baseline['avg_health_score'],
            avg_health_current=self.current['avg_health_score'],
            avg_health_change=round(avg_health_change, 2),
            total_violations_baseline=self.baseline['total_violations'],
            total_violations_current=self.current['total_violations'],
            total_violations_change=violations_change,
            sample_comparisons=sample_comparisons,
            query_comparisons=query_comparisons,
            critical_regressions=critical_regressions
        )

        return report

    def _compare_samples(self) -> List[SampleComparison]:
        """Compare individual samples."""
        comparisons = []

        # Build index of baseline results
        baseline_results = {
            r['sample_id']: r
            for r in self.baseline['results']
        }

        # Build index of current results
        current_results = {
            r['sample_id']: r
            for r in self.current['results']
        }

        # Compare common samples
        common_samples = set(baseline_results.keys()) & set(current_results.keys())

        for sample_id in common_samples:
            baseline = baseline_results[sample_id]
            current = current_results[sample_id]

            health_change = current['health_score'] - baseline['health_score']
            violations_change = current['total_violations'] - baseline['total_violations']

            # Determine if regression or improvement
            regression = health_change < -5 or violations_change > 5
            improvement = health_change > 5 or violations_change < -5

            # Identify query-level changes
            new_failures, new_passes = self._compare_sample_queries(baseline, current)

            comparison = SampleComparison(
                sample_id=sample_id,
                baseline_health=baseline['health_score'],
                current_health=current['health_score'],
                health_change=round(health_change, 2),
                baseline_violations=baseline['total_violations'],
                current_violations=current['total_violations'],
                violations_change=violations_change,
                regression=regression,
                improvement=improvement,
                queries_regressed=len(new_failures),
                queries_improved=len(new_passes),
                new_failures=new_failures,
                new_passes=new_passes
            )

            comparisons.append(comparison)

        return comparisons

    def _compare_sample_queries(self, baseline: Dict, current: Dict) -> tuple:
        """Compare query results within a sample."""
        new_failures = []
        new_passes = []

        # Build query status maps
        baseline_queries = {
            qr['query']: qr['status']
            for qr in baseline.get('validation_results', {}).get('results', [])
        }

        current_queries = {
            qr['query']: qr['status']
            for qr in current.get('validation_results', {}).get('results', [])
        }

        # Find status changes
        for query_name in set(baseline_queries.keys()) & set(current_queries.keys()):
            baseline_status = baseline_queries[query_name]
            current_status = current_queries[query_name]

            if baseline_status == 'passed' and current_status == 'failed':
                new_failures.append(query_name)
            elif baseline_status == 'failed' and current_status == 'passed':
                new_passes.append(query_name)

        return new_failures, new_passes

    def _compare_queries(self) -> List[QueryComparison]:
        """Compare query performance across all samples."""
        comparisons = []

        # Aggregate query stats from both runs
        baseline_query_stats = self._aggregate_query_stats(self.baseline)
        current_query_stats = self._aggregate_query_stats(self.current)

        # Compare common queries
        common_queries = set(baseline_query_stats.keys()) & set(current_query_stats.keys())

        for query_name in common_queries:
            baseline_stats = baseline_query_stats[query_name]
            current_stats = current_query_stats[query_name]

            baseline_pass_rate = baseline_stats['passed'] / baseline_stats['total'] * 100
            current_pass_rate = current_stats['passed'] / current_stats['total'] * 100
            pass_rate_change = current_pass_rate - baseline_pass_rate

            # Determine regression/improvement
            regression = pass_rate_change < -10
            improvement = pass_rate_change > 10

            # Find which samples regressed/improved for this query
            samples_regressed, samples_improved, samples_unchanged = \
                self._find_query_sample_changes(query_name)

            comparison = QueryComparison(
                query_name=query_name,
                baseline_pass_rate=round(baseline_pass_rate, 1),
                current_pass_rate=round(current_pass_rate, 1),
                pass_rate_change=round(pass_rate_change, 1),
                regression=regression,
                improvement=improvement,
                samples_regressed=samples_regressed,
                samples_improved=samples_improved,
                samples_unchanged=samples_unchanged
            )

            comparisons.append(comparison)

        return comparisons

    def _aggregate_query_stats(self, report: Dict) -> Dict[str, Dict]:
        """Aggregate query statistics across all samples."""
        stats = {}

        for result in report['results']:
            for query_result in result.get('validation_results', {}).get('results', []):
                query_name = query_result['query']
                status = query_result['status']

                if query_name not in stats:
                    stats[query_name] = {
                        'total': 0,
                        'passed': 0,
                        'failed': 0,
                        'error': 0
                    }

                stats[query_name]['total'] += 1
                if status == 'passed':
                    stats[query_name]['passed'] += 1
                elif status == 'failed':
                    stats[query_name]['failed'] += 1
                else:
                    stats[query_name]['error'] += 1

        return stats

    def _find_query_sample_changes(self, query_name: str) -> tuple:
        """Find which samples changed for a specific query."""
        regressed = []
        improved = []
        unchanged = []

        # Build result maps
        baseline_results = {r['sample_id']: r for r in self.baseline['results']}
        current_results = {r['sample_id']: r for r in self.current['results']}

        common_samples = set(baseline_results.keys()) & set(current_results.keys())

        for sample_id in common_samples:
            baseline = baseline_results[sample_id]
            current = current_results[sample_id]

            # Find query in results
            baseline_query = self._find_query_result(baseline, query_name)
            current_query = self._find_query_result(current, query_name)

            if baseline_query and current_query:
                baseline_status = baseline_query['status']
                current_status = current_query['status']

                if baseline_status == 'passed' and current_status == 'failed':
                    regressed.append(sample_id)
                elif baseline_status == 'failed' and current_status == 'passed':
                    improved.append(sample_id)
                else:
                    unchanged.append(sample_id)

        return regressed, improved, unchanged

    def _find_query_result(self, sample_result: Dict, query_name: str) -> Optional[Dict]:
        """Find a specific query result in a sample."""
        for qr in sample_result.get('validation_results', {}).get('results', []):
            if qr['query'] == query_name:
                return qr
        return None


def format_comparison_report(report: ComparisonReport) -> str:
    """Format comparison report as human-readable text."""
    lines = []

    lines.append("=" * 80)
    lines.append("Validation Test Results Comparison")
    lines.append("=" * 80)
    lines.append("")

    lines.append(f"Baseline: {report.baseline_timestamp}")
    lines.append(f"Current:  {report.current_timestamp}")
    lines.append("")

    lines.append("Overall Summary:")
    lines.append(f"  Total Samples: {report.total_samples}")
    lines.append(f"  Regressed:     {report.samples_regressed}")
    lines.append(f"  Improved:      {report.samples_improved}")
    lines.append(f"  Unchanged:     {report.samples_unchanged}")
    lines.append("")

    lines.append("Health Score:")
    lines.append(f"  Baseline: {report.avg_health_baseline}%")
    lines.append(f"  Current:  {report.avg_health_current}%")
    change_indicator = "↗" if report.avg_health_change > 0 else "↘" if report.avg_health_change < 0 else "→"
    lines.append(f"  Change:   {change_indicator} {report.avg_health_change:+.2f}%")
    lines.append("")

    lines.append("Total Violations:")
    lines.append(f"  Baseline: {report.total_violations_baseline}")
    lines.append(f"  Current:  {report.total_violations_current}")
    change_indicator = "↗" if report.total_violations_change > 0 else "↘" if report.total_violations_change < 0 else "→"
    lines.append(f"  Change:   {change_indicator} {report.total_violations_change:+d}")
    lines.append("")

    if report.critical_regressions:
        lines.append("⚠️  CRITICAL REGRESSIONS:")
        lines.append("-" * 80)
        for regression in report.critical_regressions:
            lines.append(f"  • {regression}")
        lines.append("")

    lines.append("Sample Comparisons:")
    lines.append("-" * 80)
    for sc in sorted(report.sample_comparisons, key=lambda x: x.health_change):
        status = "✗ REGRESSED" if sc.regression else "✓ IMPROVED" if sc.improvement else "→ UNCHANGED"
        lines.append(f"{status} | {sc.sample_id}")
        lines.append(f"         Health: {sc.baseline_health}% → {sc.current_health}% ({sc.health_change:+.1f}%)")
        lines.append(f"         Violations: {sc.baseline_violations} → {sc.current_violations} ({sc.violations_change:+d})")
        if sc.new_failures:
            lines.append(f"         New failures: {', '.join(sc.new_failures[:3])}")
        if sc.new_passes:
            lines.append(f"         New passes: {', '.join(sc.new_passes[:3])}")
        lines.append("")

    lines.append("Query Comparisons:")
    lines.append("-" * 80)
    for qc in sorted(report.query_comparisons, key=lambda x: x.pass_rate_change):
        status = "✗ REGRESSED" if qc.regression else "✓ IMPROVED" if qc.improvement else "→ STABLE"
        lines.append(f"{status} | {qc.query_name}")
        lines.append(f"         Pass Rate: {qc.baseline_pass_rate}% → {qc.current_pass_rate}% ({qc.pass_rate_change:+.1f}%)")
        if qc.samples_regressed:
            lines.append(f"         Regressed in: {len(qc.samples_regressed)} samples")
        if qc.samples_improved:
            lines.append(f"         Improved in: {len(qc.samples_improved)} samples")
        lines.append("")

    lines.append("=" * 80)

    return "\n".join(lines)


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='Compare validation test results between runs'
    )

    parser.add_argument(
        '--baseline',
        type=Path,
        required=True,
        help='Baseline test suite report (JSON)'
    )

    parser.add_argument(
        '--current',
        type=Path,
        required=True,
        help='Current test suite report (JSON)'
    )

    parser.add_argument(
        '--output',
        type=Path,
        help='Output file for comparison report (JSON)'
    )

    parser.add_argument(
        '--text-output',
        type=Path,
        help='Output file for text summary'
    )

    parser.add_argument(
        '--fail-on-regression',
        action='store_true',
        help='Exit with error code if regressions detected'
    )

    return parser.parse_args()


def main():
    """Main entrypoint."""
    args = parse_args()

    # Create comparator
    comparator = ResultsComparator(
        baseline_file=args.baseline,
        current_file=args.current
    )

    # Perform comparison
    report = comparator.compare()

    # Save JSON report
    if args.output:
        with open(args.output, 'w') as f:
            json.dump(report.to_dict(), f, indent=2)
        logger.info(f"JSON report saved to {args.output}")

    # Generate text summary
    text_summary = format_comparison_report(report)

    if args.text_output:
        with open(args.text_output, 'w') as f:
            f.write(text_summary)
        logger.info(f"Text summary saved to {args.text_output}")
    else:
        print("\n" + text_summary)

    # Exit with error if regressions and flag set
    if args.fail_on_regression and report.samples_regressed > 0:
        logger.error(f"Detected {report.samples_regressed} regressions")
        sys.exit(1)

    sys.exit(0)


if __name__ == '__main__':
    main()
