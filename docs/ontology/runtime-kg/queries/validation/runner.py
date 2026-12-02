#!/usr/bin/env python3
# ABOUT: Runs the validation queries (Cypher checks over the runtime graph in Neo4j)
# ABOUT: enabled in config/validation-config.json and writes a JSON report.
"""
Validation Runner
=================
Executes all validation queries and generates report.

Usage:
    python3 runner.py --neo4j-url bolt://localhost:7687 \
                      --neo4j-password password \
                      --config config/validation-config.json \
                      --output results.json
"""

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import List, Dict, Any
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from neo4j import GraphDatabase
from queries.validation.base import ValidationResult

# Invariant validations (Week 9)
from queries.validation.invariant import (
    OrphanedLSPsValidation,
    OrphanedPodsValidation,
    DuplicateIPsValidation,
    MissingNATRulesValidation,
    ACLPolicyMismatchValidation
)

# Consistency validations (Week 10)
from queries.validation.consistency import (
    NBDBSBDBSyncValidation,
    DatapathBindingValidation,
    ChassisBindingValidation,
    RouterPortConnectivityValidation,
    LoadBalancerBackendValidation
)

# Configuration validations (Week 10)
from queries.validation.configuration import (
    EgressIPAssignmentValidation,
    ServiceEndpointValidation
)

# Security validations (Week 10)
from queries.validation.security import (
    NetworkPolicyCoverageValidation
)

# Performance validations (Week 10)
from queries.validation.performance import (
    PortGroupConsistencyValidation
)

# Infrastructure validations (Week 10)
from queries.validation.feature import (
    BGPSessionsValidation,
    EgressIPRerouteValidation,
    EVPNVTEPValidation,
    RouteAdvertisementsValidation
)
from queries.validation.infrastructure import (
    ChassisNodeMappingValidation,
    UnattributedOVNRowsValidation
)

# User Defined Network validations
from queries.validation.udn import (
    UDNMustHaveNADValidation,
    UDNSubnetsMustNotOverlapValidation,
    Layer3UDNMustHaveRouterValidation,
    TransitSwitchRequiredMultiNodeValidation
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class ValidationReport:
    """Complete validation run report."""
    cluster_name: str
    timestamp: str
    duration_seconds: float
    total_queries: int
    passed: int
    failed: int
    errors: int
    total_violations: int
    results: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)


class ValidationRunner:
    """Runs all validation queries and generates reports."""

    def __init__(self, neo4j_uri: str, neo4j_user: str, neo4j_password: str, config: Dict[str, Any]):
        """
        Initialize validation runner.

        Args:
            neo4j_uri: Neo4j connection URI
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password
            config: Validation configuration dict
        """
        self.neo4j_uri = neo4j_uri
        self.neo4j_user = neo4j_user
        self.neo4j_password = neo4j_password
        self.config = config
        self.driver = None

    def connect(self):
        """Connect to Neo4j."""
        try:
            self.driver = GraphDatabase.driver(
                self.neo4j_uri,
                auth=(self.neo4j_user, self.neo4j_password)
            )
            self.driver.verify_connectivity()
            logger.info(f"Connected to Neo4j at {self.neo4j_uri}")
        except Exception as e:
            logger.error(f"Failed to connect to Neo4j: {e}")
            raise

    def close(self):
        """Close Neo4j connection."""
        if self.driver:
            self.driver.close()

    def get_query_classes(self) -> List:
        """Get list of all validation query classes."""
        return [
            # Invariant validations (Week 9)
            OrphanedLSPsValidation,
            OrphanedPodsValidation,
            DuplicateIPsValidation,
            MissingNATRulesValidation,
            ACLPolicyMismatchValidation,

            # Consistency validations (Week 10)
            NBDBSBDBSyncValidation,
            DatapathBindingValidation,
            ChassisBindingValidation,
            RouterPortConnectivityValidation,
            LoadBalancerBackendValidation,

            # Configuration validations (Week 10)
            EgressIPAssignmentValidation,
            ServiceEndpointValidation,

            # Security validations (Week 10)
            NetworkPolicyCoverageValidation,

            # Performance validations (Week 10)
            PortGroupConsistencyValidation,

            # Infrastructure validations (Week 10)
            ChassisNodeMappingValidation,
            UnattributedOVNRowsValidation,

            # Feature validations
            EgressIPRerouteValidation,
            RouteAdvertisementsValidation,
            BGPSessionsValidation,
            EVPNVTEPValidation,

            # User Defined Network validations
            UDNMustHaveNADValidation,
            UDNSubnetsMustNotOverlapValidation,
            Layer3UDNMustHaveRouterValidation,
            TransitSwitchRequiredMultiNodeValidation
        ]

    def is_query_enabled(self, query_name: str) -> bool:
        """Check if query is enabled in config."""
        queries_config = self.config.get("queries", {})
        query_config = queries_config.get(query_name, {})
        return query_config.get("enabled", True)

    def get_disabled_reason(self, query_name: str) -> str:
        """Return the config's reason for a disabled query, or an empty string."""
        return self.config.get("queries", {}).get(query_name, {}).get("disabled_reason", "")

    def get_query_timeout(self, query_name: str) -> int:
        """Get query timeout from config."""
        queries_config = self.config.get("queries", {})
        query_config = queries_config.get(query_name, {})
        default_timeout = self.config.get("global", {}).get("default_timeout_seconds", 60)
        return query_config.get("timeout_seconds", default_timeout)

    def run_query_with_timeout(self, query_class, session, timeout: int) -> ValidationResult:
        """Run query with timeout."""
        query = query_class(session)

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(query.execute)
            try:
                result = future.result(timeout=timeout)
                return result
            except FutureTimeoutError:
                logger.error(f"Query {query.name} timed out after {timeout}s")
                return ValidationResult(
                    query=query.name,
                    status="ERROR",
                    violations=0,
                    severity=query.severity,
                    category=query.category,
                    execution_time_ms=timeout * 1000,
                    error=f"Query timeout after {timeout}s"
                )
            except Exception as e:
                logger.error(f"Query {query.name} failed: {e}")
                return ValidationResult(
                    query=query.name,
                    status="ERROR",
                    violations=0,
                    severity=query.severity,
                    category=query.category,
                    execution_time_ms=0,
                    error=str(e)
                )

    def run_all_validations(self) -> ValidationReport:
        """Execute all enabled validation queries."""
        start_time = time.time()
        results = []

        query_classes = self.get_query_classes()
        cluster_name = self.config.get("cluster_name", "unknown")

        logger.info(f"Starting validation run for cluster: {cluster_name}")
        logger.info(f"Total queries available: {len(query_classes)}")

        with self.driver.session() as session:
            for query_class in query_classes:
                # Get query name
                temp_query = query_class(session)
                query_name = temp_query.name

                # Check if enabled
                if not self.is_query_enabled(query_name):
                    reason = self.get_disabled_reason(query_name)
                    logger.info(f"Skipping disabled query: {query_name}" + (f" ({reason})" if reason else ""))
                    continue

                # Get timeout
                timeout = self.get_query_timeout(query_name)

                # Run query
                logger.info(f"Running query: {query_name} (timeout: {timeout}s)")
                result = self.run_query_with_timeout(query_class, session, timeout)

                logger.info(f"  Status: {result.status}, Violations: {result.violations}, Time: {result.execution_time_ms:.2f}ms")

                results.append(result.to_dict())

        # Calculate summary statistics
        duration = time.time() - start_time
        passed = sum(1 for r in results if r["status"] == "PASS")
        failed = sum(1 for r in results if r["status"] == "FAIL")
        errors = sum(1 for r in results if r["status"] == "ERROR")
        total_violations = sum(r["violations"] for r in results)

        report = ValidationReport(
            cluster_name=cluster_name,
            timestamp=datetime.now(timezone.utc).isoformat(),
            duration_seconds=duration,
            total_queries=len(results),
            passed=passed,
            failed=failed,
            errors=errors,
            total_violations=total_violations,
            results=results
        )

        logger.info("=" * 60)
        logger.info("Validation Run Complete")
        logger.info(f"  Total Queries: {report.total_queries}")
        logger.info(f"  Passed: {report.passed}")
        logger.info(f"  Failed: {report.failed}")
        logger.info(f"  Errors: {report.errors}")
        logger.info(f"  Total Violations: {report.total_violations}")
        logger.info(f"  Duration: {report.duration_seconds:.2f}s")
        logger.info("=" * 60)

        return report


def load_config(config_file: Path) -> Dict[str, Any]:
    """Load validation configuration from JSON file."""
    if not config_file.exists():
        logger.warning(f"Config file not found: {config_file}, using defaults")
        return {
            "cluster_name": "default",
            "queries": {},
            "global": {
                "default_timeout_seconds": 60,
                "max_concurrent_queries": 5,
                "retry_on_failure": True,
                "retry_count": 3
            }
        }

    with open(config_file, 'r') as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser(
        description='Run OVN-Kubernetes validation queries',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        '--neo4j-url',
        default='bolt://localhost:7687',
        help='Neo4j connection URL (default: bolt://localhost:7687)'
    )
    parser.add_argument(
        '--neo4j-user',
        default='neo4j',
        help='Neo4j username (default: neo4j)'
    )
    parser.add_argument(
        '--neo4j-password',
        required=True,
        help='Neo4j password'
    )
    parser.add_argument(
        '--config',
        type=Path,
        default=Path(__file__).parent / 'config' / 'validation-config.json',
        help='Validation configuration file (JSON)'
    )
    parser.add_argument(
        '--output',
        type=Path,
        help='Output file for results (JSON). If not specified, prints to stdout.'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    # Load configuration
    config = load_config(args.config)

    # Create and run validator
    runner = ValidationRunner(
        neo4j_uri=args.neo4j_url,
        neo4j_user=args.neo4j_user,
        neo4j_password=args.neo4j_password,
        config=config
    )

    try:
        runner.connect()
        report = runner.run_all_validations()

        # Output results
        report_dict = report.to_dict()
        report_json = json.dumps(report_dict, indent=2)

        if args.output:
            with open(args.output, 'w') as f:
                f.write(report_json)
            logger.info(f"Results written to: {args.output}")
        else:
            print(report_json)

        # Exit with error code if any failures
        if report.failed > 0 or report.errors > 0:
            sys.exit(1)

    except Exception as e:
        logger.error(f"Validation run failed: {e}")
        sys.exit(1)
    finally:
        runner.close()


if __name__ == '__main__':
    main()
