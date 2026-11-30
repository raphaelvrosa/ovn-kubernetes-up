#!/usr/bin/env python3
"""
Must-Gather Test Suite
======================
Test validation queries against multiple must-gather samples.

Automates:
- Sample discovery and registration
- Neo4j database setup per sample
- Ingestion pipeline execution
- Validation query execution
- Results collection and comparison
- Report generation

Usage:
    python3 must_gather_test_suite.py \
        --samples-dir /path/to/samples \
        --neo4j-password <password> \
        [--output-dir /path/to/results]
"""

import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from queries.validation.runner import ValidationRunner, load_config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class SampleMetadata:
    """Metadata for a must-gather sample."""
    sample_id: str
    sample_name: str
    sample_path: Path
    cluster_name: str
    cluster_version: str
    collection_date: str
    node_count: int = 0
    pod_count: int = 0
    size_mb: float = 0.0
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary with paths as strings."""
        d = asdict(self)
        d['sample_path'] = str(self.sample_path)
        return d


@dataclass
class TestResult:
    """Results for a single sample test."""
    sample_id: str
    success: bool
    ingestion_duration_seconds: float = 0.0
    validation_duration_seconds: float = 0.0
    total_duration_seconds: float = 0.0

    # Ingestion metrics
    ingestion_success: bool = False
    resources_imported: int = 0
    nbdb_entries_imported: int = 0
    sbdb_entries_imported: int = 0

    # Validation metrics
    validation_success: bool = False
    total_queries: int = 0
    queries_passed: int = 0
    queries_failed: int = 0
    queries_errored: int = 0
    total_violations: int = 0
    health_score: float = 0.0

    # Errors
    errors: List[str] = field(default_factory=list)

    # Detailed results
    validation_results: Dict = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)


@dataclass
class TestSuiteReport:
    """Aggregated results for all samples."""
    timestamp: str
    total_samples: int
    successful_samples: int
    failed_samples: int
    total_duration_seconds: float

    samples: List[SampleMetadata] = field(default_factory=list)
    results: List[TestResult] = field(default_factory=list)

    # Aggregate metrics
    avg_health_score: float = 0.0
    min_health_score: float = 0.0
    max_health_score: float = 0.0

    total_violations: int = 0
    avg_violations_per_sample: float = 0.0

    # Query consistency
    query_consistency: Dict[str, Dict[str, int]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        d = asdict(self)
        d['samples'] = [s.to_dict() for s in self.samples]
        d['results'] = [r.to_dict() for r in self.results]
        return d


class MustGatherTestSuite:
    """Test suite for must-gather samples."""

    def __init__(
        self,
        samples_dir: Path,
        neo4j_uri: str,
        neo4j_user: str,
        neo4j_password: str,
        output_dir: Path,
        validation_config: Optional[Path] = None
    ):
        """Initialize test suite."""
        self.samples_dir = samples_dir
        self.neo4j_uri = neo4j_uri
        self.neo4j_user = neo4j_user
        self.neo4j_password = neo4j_password
        self.output_dir = output_dir
        self.validation_config = validation_config or \
            Path(__file__).parent.parent / "queries" / "validation" / "validation-config.json"

        # Ensure output directory exists
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Load validation config
        self.config = load_config(self.validation_config)

        logger.info(f"Initialized test suite")
        logger.info(f"  Samples directory: {self.samples_dir}")
        logger.info(f"  Neo4j URI: {self.neo4j_uri}")
        logger.info(f"  Output directory: {self.output_dir}")

    def discover_samples(self) -> List[SampleMetadata]:
        """Discover must-gather samples in samples directory."""
        logger.info("Discovering must-gather samples...")

        samples = []

        # Look for must-gather directories (contain quay-io-* or cluster-scoped-resources)
        for sample_dir in self.samples_dir.iterdir():
            if not sample_dir.is_dir():
                continue

            # Check for must-gather markers
            if not self._is_must_gather_dir(sample_dir):
                logger.debug(f"Skipping non-must-gather directory: {sample_dir.name}")
                continue

            # Extract metadata
            metadata = self._extract_metadata(sample_dir)
            if metadata:
                samples.append(metadata)
                logger.info(f"  Found sample: {metadata.sample_id} ({metadata.cluster_name})")

        logger.info(f"Discovered {len(samples)} samples")
        return samples

    def _is_must_gather_dir(self, path: Path) -> bool:
        """Check if directory looks like a must-gather sample."""
        # Check for common must-gather markers
        markers = [
            "quay-io-*",
            "cluster-scoped-resources",
            "namespaces",
            "*/cluster-scoped-resources",
        ]

        for marker in markers:
            if list(path.glob(marker)):
                return True

        return False

    def _extract_metadata(self, sample_dir: Path) -> Optional[SampleMetadata]:
        """Extract metadata from must-gather sample."""
        try:
            sample_id = sample_dir.name

            # Try to extract cluster info from clusterversion
            cluster_name = "unknown"
            cluster_version = "unknown"
            collection_date = "unknown"

            # Look for clusterversion file
            cv_files = list(sample_dir.glob("**/clusterversions.yaml")) + \
                      list(sample_dir.glob("**/clusterversions/*.yaml"))

            if cv_files:
                # Parse first clusterversion file for metadata
                # For now, use simple heuristics
                cv_content = cv_files[0].read_text()
                if "name:" in cv_content:
                    # Extract cluster name from version resource
                    for line in cv_content.split('\n'):
                        if 'name:' in line and 'version' not in line.lower():
                            cluster_name = line.split('name:')[1].strip()
                            break

            # Calculate size
            size_mb = sum(f.stat().st_size for f in sample_dir.rglob('*') if f.is_file()) / (1024 * 1024)

            # Count nodes and pods (heuristic)
            node_files = list(sample_dir.glob("**/nodes/*.yaml"))
            pod_files = list(sample_dir.glob("**/pods/*.yaml"))

            return SampleMetadata(
                sample_id=sample_id,
                sample_name=sample_id,
                sample_path=sample_dir,
                cluster_name=cluster_name,
                cluster_version=cluster_version,
                collection_date=collection_date,
                node_count=len(node_files),
                pod_count=len(pod_files),
                size_mb=round(size_mb, 2)
            )

        except Exception as e:
            logger.warning(f"Failed to extract metadata from {sample_dir}: {e}")
            return None

    def test_sample(self, sample: SampleMetadata) -> TestResult:
        """Test a single must-gather sample."""
        logger.info("=" * 80)
        logger.info(f"Testing sample: {sample.sample_id}")
        logger.info("=" * 80)

        result = TestResult(
            sample_id=sample.sample_id,
            success=False
        )

        start_time = time.time()

        try:
            # Step 1: Clear Neo4j database
            logger.info("Step 1: Clearing Neo4j database...")
            self._clear_neo4j_database()

            # Step 2: Run ingestion pipeline
            logger.info("Step 2: Running ingestion pipeline...")
            ingestion_start = time.time()
            ingestion_success, ingestion_stats = self._run_ingestion(sample)
            result.ingestion_duration_seconds = time.time() - ingestion_start
            result.ingestion_success = ingestion_success

            if ingestion_stats:
                result.resources_imported = ingestion_stats.get('resources', 0)
                result.nbdb_entries_imported = ingestion_stats.get('nbdb_entries', 0)
                result.sbdb_entries_imported = ingestion_stats.get('sbdb_entries', 0)

            if not ingestion_success:
                result.errors.append("Ingestion pipeline failed")
                return result

            # Step 3: Run validation queries
            logger.info("Step 3: Running validation queries...")
            validation_start = time.time()
            validation_success, validation_report = self._run_validation(sample)
            result.validation_duration_seconds = time.time() - validation_start
            result.validation_success = validation_success

            if validation_report:
                result.total_queries = validation_report.get('total_queries', 0)
                result.queries_passed = validation_report.get('passed', 0)
                result.queries_failed = validation_report.get('failed', 0)
                result.queries_errored = validation_report.get('errors', 0)
                result.total_violations = validation_report.get('total_violations', 0)
                result.health_score = validation_report.get('health_score', 0.0)
                result.validation_results = validation_report

            if not validation_success:
                result.errors.append("Validation queries failed")
                # Don't return yet - we still got results

            # Success if both ingestion and validation ran (even with violations)
            result.success = ingestion_success and validation_success

        except Exception as e:
            logger.error(f"Test failed for sample {sample.sample_id}: {e}", exc_info=True)
            result.errors.append(f"Exception: {str(e)}")

        finally:
            result.total_duration_seconds = time.time() - start_time
            logger.info(f"Sample test completed in {result.total_duration_seconds:.2f}s")

        return result

    def _clear_neo4j_database(self):
        """Clear all data from Neo4j database."""
        from neo4j import GraphDatabase

        driver = GraphDatabase.driver(
            self.neo4j_uri,
            auth=(self.neo4j_user, self.neo4j_password)
        )

        try:
            with driver.session() as session:
                # Delete all nodes and relationships
                session.run("MATCH (n) DETACH DELETE n")
                logger.info("  Neo4j database cleared")
        finally:
            driver.close()

    def _run_ingestion(self, sample: SampleMetadata) -> tuple[bool, Optional[Dict]]:
        """Run ingestion pipeline for a sample."""
        logger.info(f"  Ingesting sample: {sample.sample_path}")

        try:
            # Import ingestion integration
            from testing.ingestion_integration import IngestionPipeline

            # Create pipeline instance
            pipeline = IngestionPipeline(
                neo4j_uri=self.neo4j_uri,
                neo4j_user=self.neo4j_user,
                neo4j_password=self.neo4j_password
            )

            # Run ingestion
            ingestion_stats = pipeline.ingest_sample(
                sample_path=sample.sample_path,
                sample_id=sample.sample_id
            )

            if not ingestion_stats.success:
                logger.error(f"  Ingestion failed: {ingestion_stats.errors}")
                return False, None

            # Convert to expected format
            stats = {
                'resources': ingestion_stats.resources_imported,
                'nbdb_entries': ingestion_stats.nbdb_entries_imported,
                'sbdb_entries': ingestion_stats.sbdb_entries_imported,
                'nodes_created': ingestion_stats.nodes_created,
                'relationships_created': ingestion_stats.relationships_created
            }

            return True, stats

        except Exception as e:
            logger.error(f"  Ingestion exception: {e}", exc_info=True)
            return False, None

    def _run_validation(self, sample: SampleMetadata) -> tuple[bool, Optional[Dict]]:
        """Run validation queries against a sample."""
        try:
            runner = ValidationRunner(
                neo4j_uri=self.neo4j_uri,
                neo4j_user=self.neo4j_user,
                neo4j_password=self.neo4j_password,
                config=self.config
            )

            runner.connect()

            try:
                report = runner.run_all_validations()
                return True, report.to_dict()
            finally:
                runner.close()

        except Exception as e:
            logger.error(f"  Validation failed: {e}")
            return False, None

    def run_all_tests(self, samples: List[SampleMetadata]) -> TestSuiteReport:
        """Run tests on all samples."""
        logger.info("=" * 80)
        logger.info(f"Running test suite on {len(samples)} samples")
        logger.info("=" * 80)

        suite_start = time.time()

        results = []
        for i, sample in enumerate(samples, 1):
            logger.info(f"\nTesting sample {i}/{len(samples)}: {sample.sample_id}")
            result = self.test_sample(sample)
            results.append(result)

            # Save intermediate results
            self._save_sample_result(sample, result)

        total_duration = time.time() - suite_start

        # Generate aggregated report
        report = self._generate_report(samples, results, total_duration)

        logger.info("=" * 80)
        logger.info("Test Suite Complete")
        logger.info("=" * 80)

        return report

    def _save_sample_result(self, sample: SampleMetadata, result: TestResult):
        """Save individual sample result to file."""
        sample_result_dir = self.output_dir / "samples" / sample.sample_id
        sample_result_dir.mkdir(parents=True, exist_ok=True)

        # Save result JSON
        result_file = sample_result_dir / "result.json"
        with open(result_file, 'w') as f:
            json.dump(result.to_dict(), f, indent=2)

        logger.debug(f"  Saved result to {result_file}")

    def _generate_report(
        self,
        samples: List[SampleMetadata],
        results: List[TestResult],
        total_duration: float
    ) -> TestSuiteReport:
        """Generate aggregated test suite report."""
        successful = sum(1 for r in results if r.success)
        failed = len(results) - successful

        # Calculate aggregate metrics
        health_scores = [r.health_score for r in results if r.validation_success]
        avg_health = sum(health_scores) / len(health_scores) if health_scores else 0.0
        min_health = min(health_scores) if health_scores else 0.0
        max_health = max(health_scores) if health_scores else 0.0

        total_violations = sum(r.total_violations for r in results)
        avg_violations = total_violations / len(results) if results else 0.0

        # Calculate query consistency
        query_consistency = self._calculate_query_consistency(results)

        report = TestSuiteReport(
            timestamp=datetime.utcnow().isoformat() + 'Z',
            total_samples=len(samples),
            successful_samples=successful,
            failed_samples=failed,
            total_duration_seconds=round(total_duration, 2),
            samples=samples,
            results=results,
            avg_health_score=round(avg_health, 2),
            min_health_score=round(min_health, 2),
            max_health_score=round(max_health, 2),
            total_violations=total_violations,
            avg_violations_per_sample=round(avg_violations, 2),
            query_consistency=query_consistency
        )

        return report

    def _calculate_query_consistency(self, results: List[TestResult]) -> Dict[str, Dict[str, int]]:
        """Calculate how consistently queries pass/fail across samples."""
        consistency = {}

        # Aggregate results per query
        for result in results:
            if not result.validation_results:
                continue

            for query_result in result.validation_results.get('results', []):
                query_name = query_result.get('query', 'unknown')
                status = query_result.get('status', 'unknown')

                if query_name not in consistency:
                    consistency[query_name] = {
                        'passed': 0,
                        'failed': 0,
                        'error': 0
                    }

                if status == 'passed':
                    consistency[query_name]['passed'] += 1
                elif status == 'failed':
                    consistency[query_name]['failed'] += 1
                else:
                    consistency[query_name]['error'] += 1

        return consistency

    def save_report(self, report: TestSuiteReport):
        """Save test suite report to files."""
        logger.info(f"Saving test suite report to {self.output_dir}")

        # Save JSON report
        json_file = self.output_dir / "test-suite-report.json"
        with open(json_file, 'w') as f:
            json.dump(report.to_dict(), f, indent=2)
        logger.info(f"  JSON report: {json_file}")

        # Save text summary
        summary_file = self.output_dir / "test-suite-summary.txt"
        with open(summary_file, 'w') as f:
            self._write_text_summary(f, report)
        logger.info(f"  Text summary: {summary_file}")

    def _write_text_summary(self, f, report: TestSuiteReport):
        """Write human-readable text summary."""
        f.write("=" * 80 + "\n")
        f.write("Must-Gather Test Suite Report\n")
        f.write("=" * 80 + "\n\n")

        f.write(f"Timestamp: {report.timestamp}\n")
        f.write(f"Total Duration: {report.total_duration_seconds:.2f}s\n\n")

        f.write("Summary:\n")
        f.write(f"  Total Samples: {report.total_samples}\n")
        f.write(f"  Successful: {report.successful_samples}\n")
        f.write(f"  Failed: {report.failed_samples}\n\n")

        f.write("Health Metrics:\n")
        f.write(f"  Average Health Score: {report.avg_health_score}%\n")
        f.write(f"  Min Health Score: {report.min_health_score}%\n")
        f.write(f"  Max Health Score: {report.max_health_score}%\n\n")

        f.write("Violations:\n")
        f.write(f"  Total Violations: {report.total_violations}\n")
        f.write(f"  Average per Sample: {report.avg_violations_per_sample:.1f}\n\n")

        f.write("Sample Results:\n")
        f.write("-" * 80 + "\n")
        for result in report.results:
            status = "✓ PASS" if result.success else "✗ FAIL"
            f.write(f"{status} | {result.sample_id}\n")
            f.write(f"       Health: {result.health_score}% | ")
            f.write(f"Violations: {result.total_violations} | ")
            f.write(f"Duration: {result.total_duration_seconds:.1f}s\n")
            if result.errors:
                for error in result.errors:
                    f.write(f"       Error: {error}\n")
            f.write("\n")


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='Must-Gather Test Suite for Validation Queries',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        '--samples-dir',
        type=Path,
        required=True,
        help='Directory containing must-gather samples'
    )

    parser.add_argument(
        '--neo4j-uri',
        default='bolt://localhost:7687',
        help='Neo4j connection URI'
    )

    parser.add_argument(
        '--neo4j-user',
        default='neo4j',
        help='Neo4j username'
    )

    parser.add_argument(
        '--neo4j-password',
        required=True,
        help='Neo4j password'
    )

    parser.add_argument(
        '--output-dir',
        type=Path,
        default=Path('./test-results'),
        help='Output directory for test results'
    )

    parser.add_argument(
        '--validation-config',
        type=Path,
        help='Validation config file (JSON)'
    )

    parser.add_argument(
        '--sample-filter',
        help='Filter samples by name pattern (regex)'
    )

    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    return parser.parse_args()


def main():
    """Main entrypoint."""
    args = parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info("=" * 80)
    logger.info("Must-Gather Test Suite")
    logger.info("=" * 80)

    # Create test suite
    suite = MustGatherTestSuite(
        samples_dir=args.samples_dir,
        neo4j_uri=args.neo4j_uri,
        neo4j_user=args.neo4j_user,
        neo4j_password=args.neo4j_password,
        output_dir=args.output_dir,
        validation_config=args.validation_config
    )

    # Discover samples
    samples = suite.discover_samples()

    if not samples:
        logger.error("No must-gather samples found")
        sys.exit(1)

    # Filter samples if requested
    if args.sample_filter:
        import re
        pattern = re.compile(args.sample_filter)
        samples = [s for s in samples if pattern.search(s.sample_id)]
        logger.info(f"Filtered to {len(samples)} samples matching '{args.sample_filter}'")

    # Run tests
    report = suite.run_all_tests(samples)

    # Save report
    suite.save_report(report)

    # Print summary
    logger.info("\n" + "=" * 80)
    logger.info("Test Suite Summary")
    logger.info("=" * 80)
    logger.info(f"Total Samples: {report.total_samples}")
    logger.info(f"Successful: {report.successful_samples}")
    logger.info(f"Failed: {report.failed_samples}")
    logger.info(f"Average Health Score: {report.avg_health_score}%")
    logger.info(f"Total Violations: {report.total_violations}")
    logger.info(f"Duration: {report.total_duration_seconds:.2f}s")
    logger.info("=" * 80)

    # Exit with failure if any tests failed
    sys.exit(0 if report.failed_samples == 0 else 1)


if __name__ == '__main__':
    main()
