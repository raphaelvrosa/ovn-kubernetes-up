#!/usr/bin/env python3
"""
ValidationEngine - Automated validation and remediation for OVN-Kubernetes knowledge graph

Implements the Hybrid Validation Tiers from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md Section 5.1:
- Tier 1: Preventive (Admission Webhook) - <100ms
- Tier 2: Reactive (CronJob every 5 minutes) - Alert only
- Tier 3: Continuous (Real-time with auto-remediation) - <30 seconds

Usage:
    # Run all queries
    python3 validation_engine.py --all

    # Run specific category
    python3 validation_engine.py --category invariants

    # Run specific tier
    python3 validation_engine.py --tier 2

    # Run single query
    python3 validation_engine.py --query validation-queries/invariants/orphaned-lsps.json

    # Dry-run (no auto-fix)
    python3 validation_engine.py --all --dry-run
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from neo4j import GraphDatabase

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Audit log for all auto-fixes
AUDIT_LOG_PATH = "validation_audit.log"
audit_logger = logging.getLogger('audit')
audit_handler = logging.FileHandler(AUDIT_LOG_PATH)
audit_handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
audit_logger.addHandler(audit_handler)
audit_logger.setLevel(logging.INFO)


class ValidationEngine:
    """
    Validation engine for OVN-Kubernetes knowledge graph.

    Executes validation queries against Neo4j and optionally applies auto-fixes.
    """

    def __init__(self, neo4j_uri: str, neo4j_user: str, neo4j_password: str,
                 query_library_path: str, dry_run: bool = False):
        """
        Initialize validation engine.

        Args:
            neo4j_uri: Neo4j bolt URI (e.g., bolt://localhost:7687)
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password
            query_library_path: Path to validation-queries directory
            dry_run: If True, log fixes without applying
        """
        self.driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
        self.query_library_path = Path(query_library_path)
        self.dry_run = dry_run
        self.queries: List[Dict[str, Any]] = []
        self.auto_fix_count = 0
        self.auto_fix_limit_per_minute = 10
        self.auto_fix_window_start = time.time()

        # Prometheus metrics (in-memory, can export to pushgateway)
        self.metrics = {
            'queries_total': 0,
            'violations_total': 0,
            'autofixes_total': 0,
            'errors_total': 0
        }

        self._load_queries()

    def _load_queries(self) -> None:
        """Load all query metadata files from library."""
        if not self.query_library_path.exists():
            raise FileNotFoundError(f"Query library not found: {self.query_library_path}")

        # Find all .json metadata files
        for json_file in self.query_library_path.rglob('*.json'):
            try:
                with open(json_file, 'r') as f:
                    query_spec = json.load(f)

                # Resolve cypher_file path relative to metadata file
                cypher_path = json_file.parent / query_spec['cypher_file']
                if not cypher_path.exists():
                    logger.warning(f"Cypher file not found: {cypher_path}")
                    continue

                query_spec['_metadata_path'] = str(json_file)
                query_spec['_cypher_path'] = str(cypher_path)
                self.queries.append(query_spec)

                logger.debug(f"Loaded query: {query_spec['query_id']}")

            except Exception as e:
                logger.error(f"Failed to load {json_file}: {e}")
                self.metrics['errors_total'] += 1

        logger.info(f"Loaded {len(self.queries)} validation queries")

    def run_query(self, cypher_path: str) -> List[Dict[str, Any]]:
        """
        Execute Cypher query from file and return results.

        Args:
            cypher_path: Path to .cypher file

        Returns:
            List of result dictionaries
        """
        with open(cypher_path, 'r') as f:
            cypher = f.read()

        with self.driver.session() as session:
            result = session.run(cypher)
            return [dict(record) for record in result]

    def run_all_validations(self, category: Optional[str] = None,
                           tier: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Run all enabled validation queries.

        Args:
            category: Filter by category (invariants, resource-leaks, security, performance, compliance)
            tier: Filter by validation tier (1, 2, 3)

        Returns:
            List of violation reports
        """
        violations = []

        for query_spec in self.queries:
            # Apply filters
            if not query_spec.get('enabled', True):
                logger.debug(f"Skipping disabled query: {query_spec['query_id']}")
                continue

            if category and query_spec.get('category') != category:
                continue

            if tier is not None and query_spec.get('validation_tier') != tier:
                continue

            # Execute query
            try:
                logger.info(f"Running validation: {query_spec['query_id']}")
                self.metrics['queries_total'] += 1

                start_time = time.time()
                results = self.run_query(query_spec['_cypher_path'])
                elapsed_ms = (time.time() - start_time) * 1000

                if results:
                    violation_count = len(results)
                    self.metrics['violations_total'] += violation_count

                    logger.warning(f"  ✗ {violation_count} violations found ({elapsed_ms:.2f}ms)")

                    violations.append({
                        'query_id': query_spec['query_id'],
                        'category': query_spec.get('category'),
                        'severity': query_spec.get('severity'),
                        'description': query_spec.get('description'),
                        'count': violation_count,
                        'violations': results,
                        'auto_fix': query_spec.get('auto_fix', False),
                        'query_spec': query_spec,
                        'elapsed_ms': elapsed_ms
                    })
                else:
                    logger.info(f"  ✓ No violations ({elapsed_ms:.2f}ms)")

            except Exception as e:
                logger.error(f"  ✗ Query failed: {e}")
                self.metrics['errors_total'] += 1

        return violations

    def apply_auto_fixes(self, violations: List[Dict[str, Any]]) -> None:
        """
        Apply auto-fixes for violations where auto_fix=true.

        Args:
            violations: List of violation reports from run_all_validations()
        """
        if self.dry_run:
            logger.info("DRY-RUN MODE: Logging fixes without applying")

        for violation in violations:
            if not violation['auto_fix']:
                logger.info(f"  → Manual fix required for {violation['query_id']}")
                self._log_manual_fix_steps(violation)
                continue

            query_spec = violation['query_spec']
            fix_command_template = query_spec.get('fix_command')

            if not fix_command_template:
                logger.warning(f"  → auto_fix=true but no fix_command: {violation['query_id']}")
                continue

            grace_period = query_spec.get('grace_period_seconds', 0)

            for item in violation['violations']:
                # Rate limiting
                if not self._check_rate_limit():
                    logger.error("Auto-fix rate limit exceeded (10/minute). Stopping.")
                    return

                # Build fix command from template
                try:
                    fix_command = self._render_fix_command(fix_command_template, item)
                except Exception as e:
                    logger.error(f"  → Failed to render fix command: {e}")
                    continue

                # Apply grace period
                if grace_period > 0:
                    logger.info(f"  → Waiting {grace_period}s grace period before fix...")
                    if not self.dry_run:
                        time.sleep(grace_period)

                # Execute fix
                if self.dry_run:
                    logger.info(f"  → [DRY-RUN] Would execute: {fix_command}")
                    audit_logger.info(f"DRY-RUN | {violation['query_id']} | {fix_command} | {json.dumps(item)}")
                else:
                    logger.info(f"  → Executing fix: {fix_command}")
                    try:
                        result = subprocess.run(
                            fix_command,
                            shell=True,
                            capture_output=True,
                            text=True,
                            timeout=30
                        )

                        if result.returncode == 0:
                            logger.info(f"    ✓ Fix applied successfully")
                            audit_logger.info(f"SUCCESS | {violation['query_id']} | {fix_command} | {json.dumps(item)}")
                            self.metrics['autofixes_total'] += 1
                            self.auto_fix_count += 1
                        else:
                            logger.error(f"    ✗ Fix failed: {result.stderr}")
                            audit_logger.error(f"FAILED | {violation['query_id']} | {fix_command} | {result.stderr}")
                            self.metrics['errors_total'] += 1

                    except subprocess.TimeoutExpired:
                        logger.error(f"    ✗ Fix timed out after 30s")
                        audit_logger.error(f"TIMEOUT | {violation['query_id']} | {fix_command}")
                        self.metrics['errors_total'] += 1

                    except Exception as e:
                        logger.error(f"    ✗ Fix execution failed: {e}")
                        audit_logger.error(f"ERROR | {violation['query_id']} | {fix_command} | {str(e)}")
                        self.metrics['errors_total'] += 1

    def _render_fix_command(self, template: str, item: Dict[str, Any]) -> str:
        """
        Render fix command template with violation data.

        Args:
            template: Command template with ${var} placeholders
            item: Violation item dictionary

        Returns:
            Rendered command string
        """
        import re

        def replace_var(match):
            var_name = match.group(1)
            if var_name not in item:
                raise ValueError(f"Missing variable in violation data: {var_name}")
            return str(item[var_name])

        return re.sub(r'\$\{(\w+)\}', replace_var, template)

    def _check_rate_limit(self) -> bool:
        """
        Check if auto-fix rate limit (10/minute) is exceeded.

        Returns:
            True if within limit, False if exceeded
        """
        now = time.time()
        elapsed = now - self.auto_fix_window_start

        if elapsed >= 60:
            # Reset window
            self.auto_fix_window_start = now
            self.auto_fix_count = 0
            return True

        return self.auto_fix_count < self.auto_fix_limit_per_minute

    def _log_manual_fix_steps(self, violation: Dict[str, Any]) -> None:
        """Log manual fix steps for violations requiring human intervention."""
        query_spec = violation['query_spec']
        manual_steps = query_spec.get('manual_fix_steps', [])

        if manual_steps:
            logger.info(f"  → Manual fix steps for {violation['query_id']}:")
            for step in manual_steps:
                logger.info(f"      {step}")

    def print_summary(self, violations: List[Dict[str, Any]]) -> None:
        """Print validation summary report."""
        print("\n" + "="*80)
        print("VALIDATION SUMMARY")
        print("="*80)
        print(f"Queries executed:  {self.metrics['queries_total']}")
        print(f"Violations found:  {self.metrics['violations_total']}")
        print(f"Auto-fixes applied: {self.metrics['autofixes_total']}")
        print(f"Errors:            {self.metrics['errors_total']}")
        print("="*80)

        if violations:
            print("\nVIOLATIONS BY SEVERITY:")
            by_severity = {}
            for v in violations:
                severity = v['severity']
                by_severity.setdefault(severity, []).append(v)

            for severity in ['critical', 'high', 'medium', 'low']:
                if severity in by_severity:
                    print(f"\n{severity.upper()}:")
                    for v in by_severity[severity]:
                        auto_fix_status = "AUTO-FIX" if v['auto_fix'] else "MANUAL"
                        print(f"  - {v['query_id']}: {v['count']} violations [{auto_fix_status}]")
                        print(f"    {v['description']}")
        else:
            print("\n✓ No violations detected!")

        print("="*80)
        print(f"\nAudit log: {AUDIT_LOG_PATH}")
        print()

    def close(self) -> None:
        """Close Neo4j connection."""
        self.driver.close()


def main():
    parser = argparse.ArgumentParser(
        description='OVN-Kubernetes Knowledge Graph Validation Engine',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    # Neo4j connection
    parser.add_argument('--neo4j-uri', default='bolt://localhost:7687',
                       help='Neo4j bolt URI (default: bolt://localhost:7687)')
    parser.add_argument('--neo4j-user', default='neo4j',
                       help='Neo4j username (default: neo4j)')
    parser.add_argument('--neo4j-password', default='ovnkubernetes',
                       help='Neo4j password (default: ovnkubernetes)')

    # Query selection
    parser.add_argument('--query', type=str,
                       help='Run single query (path to .json metadata file)')
    parser.add_argument('--category', type=str,
                       choices=['invariants', 'resource-leaks', 'security', 'performance', 'compliance'],
                       help='Run all queries in category')
    parser.add_argument('--tier', type=int, choices=[1, 2, 3],
                       help='Run all queries in validation tier (1=preventive, 2=reactive, 3=continuous)')
    parser.add_argument('--all', action='store_true',
                       help='Run all enabled queries')

    # Execution options
    parser.add_argument('--dry-run', action='store_true',
                       help='Log fixes without applying')
    parser.add_argument('--no-auto-fix', action='store_true',
                       help='Skip auto-fix (report only)')
    parser.add_argument('--query-library', default='validation-queries',
                       help='Path to validation-queries directory (default: validation-queries)')

    args = parser.parse_args()

    # Validate arguments
    if not any([args.query, args.category, args.tier, args.all]):
        parser.error("Must specify one of: --query, --category, --tier, --all")

    # Initialize engine
    try:
        engine = ValidationEngine(
            neo4j_uri=args.neo4j_uri,
            neo4j_user=args.neo4j_user,
            neo4j_password=args.neo4j_password,
            query_library_path=args.query_library,
            dry_run=args.dry_run
        )
    except Exception as e:
        logger.error(f"Failed to initialize validation engine: {e}")
        sys.exit(1)

    try:
        # Run validations
        if args.query:
            # Single query mode
            # Load query metadata
            with open(args.query, 'r') as f:
                query_spec = json.load(f)

            query_path = Path(args.query)
            cypher_path = query_path.parent / query_spec['cypher_file']

            logger.info(f"Running single query: {query_spec['query_id']}")
            results = engine.run_query(str(cypher_path))

            violations = []
            if results:
                violations.append({
                    'query_id': query_spec['query_id'],
                    'category': query_spec.get('category'),
                    'severity': query_spec.get('severity'),
                    'description': query_spec.get('description'),
                    'count': len(results),
                    'violations': results,
                    'auto_fix': query_spec.get('auto_fix', False),
                    'query_spec': query_spec
                })
        else:
            # Multi-query mode
            violations = engine.run_all_validations(
                category=args.category,
                tier=args.tier
            )

        # Apply auto-fixes
        if violations and not args.no_auto_fix:
            engine.apply_auto_fixes(violations)

        # Print summary
        engine.print_summary(violations)

        # Exit code
        if violations:
            sys.exit(1)  # Violations found
        else:
            sys.exit(0)  # All clean

    finally:
        engine.close()


if __name__ == '__main__':
    main()
