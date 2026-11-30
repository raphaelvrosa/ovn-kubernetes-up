#!/usr/bin/env python3
"""
Validation Entrypoint
=====================
Main entrypoint for containerized validation runner.

Executes validation queries and optionally posts results to Alertmanager.

Usage:
    python3 validation_entrypoint.py \
        --neo4j-password <password> \
        [--alertmanager-url <url>] \
        [--output <file>]
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from queries.validation.runner import ValidationRunner, load_config
from deployment.alertmanager_client import AlertmanagerClient
from deployment.metrics_exporter import ValidationMetricsExporter

try:
    from deployment.report_generator import ReportGenerator
    REPORT_GENERATOR_AVAILABLE = True
except ImportError:
    REPORT_GENERATOR_AVAILABLE = False
    logger = logging.getLogger(__name__)
    logger.warning("Report generator dependencies not installed, reports disabled")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='OVN-Kubernetes Validation Runner',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Environment Variables:
  NEO4J_URL          Neo4j connection URL (default: bolt://neo4j:7687)
  NEO4J_USER         Neo4j username (default: neo4j)
  NEO4J_PASSWORD     Neo4j password (required if --neo4j-password not set)
  ALERTMANAGER_URL   Alertmanager URL (optional, enables alert posting)
  CONFIG_FILE        Validation config file (default: /etc/validation/validation-config.json)
  CLUSTER_NAME       Cluster name for alerts (default: unknown)
  OUTPUT_FILE        Output file for results (default: /tmp/validation-results.json)
  METRICS_PORT       Prometheus metrics HTTP port (default: 8000)
        """
    )

    # Neo4j connection
    parser.add_argument(
        '--neo4j-url',
        default=os.getenv('NEO4J_URL', 'bolt://neo4j:7687'),
        help='Neo4j connection URL'
    )
    parser.add_argument(
        '--neo4j-user',
        default=os.getenv('NEO4J_USER', 'neo4j'),
        help='Neo4j username'
    )
    parser.add_argument(
        '--neo4j-password',
        default=os.getenv('NEO4J_PASSWORD'),
        help='Neo4j password'
    )

    # Configuration
    parser.add_argument(
        '--config',
        type=Path,
        default=Path(os.getenv('CONFIG_FILE', '/etc/validation/validation-config.json')),
        help='Validation configuration file (JSON)'
    )

    # Output
    parser.add_argument(
        '--output',
        type=Path,
        default=Path(os.getenv('OUTPUT_FILE', '/tmp/validation-results.json')),
        help='Output file for results (JSON)'
    )

    # Alertmanager integration
    parser.add_argument(
        '--alertmanager-url',
        default=os.getenv('ALERTMANAGER_URL'),
        help='Alertmanager URL (enables alert posting)'
    )
    parser.add_argument(
        '--cluster-name',
        default=os.getenv('CLUSTER_NAME', 'unknown'),
        help='Cluster name for alerts'
    )

    # Prometheus metrics
    parser.add_argument(
        '--enable-metrics',
        action='store_true',
        default=bool(os.getenv('ENABLE_METRICS', '')),
        help='Enable Prometheus metrics HTTP server'
    )
    parser.add_argument(
        '--metrics-port',
        type=int,
        default=int(os.getenv('METRICS_PORT', '8000')),
        help='Prometheus metrics HTTP port (default: 8000)'
    )

    # Report generation
    parser.add_argument(
        '--generate-reports',
        action='store_true',
        default=bool(os.getenv('GENERATE_REPORTS', '')),
        help='Generate HTML/PDF reports'
    )
    parser.add_argument(
        '--report-dir',
        type=Path,
        default=Path(os.getenv('REPORT_DIR', '/reports')),
        help='Report output directory (default: /reports)'
    )
    parser.add_argument(
        '--report-format',
        default=os.getenv('REPORT_FORMAT', 'html,pdf'),
        help='Report formats: html, pdf, or html,pdf (default: html,pdf)'
    )

    # Operational flags
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )
    parser.add_argument(
        '--exit-on-failure',
        action='store_true',
        default=True,
        help='Exit with non-zero code if any failures (default: true)'
    )
    parser.add_argument(
        '--no-exit-on-failure',
        action='store_false',
        dest='exit_on_failure',
        help='Do not exit with error code on failures'
    )

    return parser.parse_args()


def main():
    """Main entrypoint."""
    args = parse_args()

    # Configure logging level
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info("=" * 60)
    logger.info("OVN-Kubernetes Runtime Knowledge Graph Validator")
    logger.info("=" * 60)

    # Validate required arguments
    if not args.neo4j_password:
        logger.error("Neo4j password is required (--neo4j-password or NEO4J_PASSWORD env)")
        sys.exit(1)

    # Load configuration
    logger.info(f"Loading configuration from: {args.config}")
    config = load_config(args.config)
    logger.info(f"Cluster: {args.cluster_name}")

    # Create validation runner
    logger.info(f"Connecting to Neo4j: {args.neo4j_url}")
    runner = ValidationRunner(
        neo4j_uri=args.neo4j_url,
        neo4j_user=args.neo4j_user,
        neo4j_password=args.neo4j_password,
        config=config
    )

    try:
        # Connect to Neo4j
        runner.connect()

        # Run validations
        logger.info("Starting validation run...")
        report = runner.run_all_validations()

        # Write results to file
        report_dict = report.to_dict()
        report_json = json.dumps(report_dict, indent=2)

        logger.info(f"Writing results to: {args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)

        # Rotate previous results for diff comparison
        previous_output = args.output.parent / f"{args.output.stem}.previous.json"
        if args.output.exists():
            import shutil
            shutil.copy2(args.output, previous_output)
            logger.debug(f"Saved previous results to: {previous_output}")

        with open(args.output, 'w') as f:
            f.write(report_json)

        # Print summary
        logger.info("=" * 60)
        logger.info("Validation Summary")
        logger.info("=" * 60)
        logger.info(f"  Cluster:          {report.cluster_name}")
        logger.info(f"  Total Queries:    {report.total_queries}")
        logger.info(f"  Passed:           {report.passed}")
        logger.info(f"  Failed:           {report.failed}")
        logger.info(f"  Errors:           {report.errors}")
        logger.info(f"  Total Violations: {report.total_violations}")
        logger.info(f"  Duration:         {report.duration_seconds:.2f}s")
        logger.info("=" * 60)

        # Export Prometheus metrics if enabled
        if args.enable_metrics:
            logger.info(f"Exporting Prometheus metrics on port {args.metrics_port}")
            metrics_exporter = ValidationMetricsExporter(
                cluster_name=args.cluster_name,
                port=args.metrics_port
            )
            metrics_exporter.record_validation_run(report_dict)

            try:
                metrics_exporter.start_http_server()
                logger.info(f"Metrics available at http://0.0.0.0:{args.metrics_port}/metrics")
                logger.info("Metrics server will remain active (CronJob mode)")
            except Exception as e:
                logger.error(f"Failed to start metrics HTTP server: {e}")
        else:
            logger.info("Metrics export disabled (use --enable-metrics to enable)")

        # Generate reports if enabled
        if args.generate_reports:
            if not REPORT_GENERATOR_AVAILABLE:
                logger.warning("Report generation requested but dependencies not installed")
                logger.warning("Install with: pip install -r infra/requirements-phase2.txt")
            else:
                logger.info("Generating validation reports...")
                try:
                    report_generator = ReportGenerator()

                    # Parse requested formats
                    formats = [fmt.strip().lower() for fmt in args.report_format.split(',')]

                    # Ensure report directory exists
                    args.report_dir.mkdir(parents=True, exist_ok=True)

                    # Generate executive summary
                    if 'html' in formats or 'pdf' in formats:
                        logger.info("Generating executive summary...")
                        exec_html = report_generator.generate_executive_summary_html(report_dict)
                        exec_html_path = args.report_dir / 'executive-summary.html'
                        with open(exec_html_path, 'w') as f:
                            f.write(exec_html)
                        logger.info(f"  Executive summary (HTML): {exec_html_path}")

                        if 'pdf' in formats:
                            exec_pdf_path = args.report_dir / 'executive-summary.pdf'
                            report_generator.html_to_pdf(exec_html_path, exec_pdf_path)
                            logger.info(f"  Executive summary (PDF): {exec_pdf_path}")

                    # Generate detailed report
                    if 'html' in formats or 'pdf' in formats:
                        logger.info("Generating detailed report...")
                        detail_html = report_generator.generate_detailed_report_html(report_dict)
                        detail_html_path = args.report_dir / 'detailed-report.html'
                        with open(detail_html_path, 'w') as f:
                            f.write(detail_html)
                        logger.info(f"  Detailed report (HTML): {detail_html_path}")

                        if 'pdf' in formats:
                            detail_pdf_path = args.report_dir / 'detailed-report.pdf'
                            report_generator.html_to_pdf(detail_html_path, detail_pdf_path)
                            logger.info(f"  Detailed report (PDF): {detail_pdf_path}")

                    # Generate diff report if previous results exist
                    previous_output = args.output.parent / f"{args.output.stem}.previous.json"
                    if previous_output.exists():
                        logger.info("Generating diff report...")
                        try:
                            current_report = report_generator.load_report(args.output)
                            previous_report = report_generator.load_report(previous_output)

                            diff_html = report_generator.generate_diff_report_html(
                                current_report, previous_report
                            )
                            diff_html_path = args.report_dir / 'diff-report.html'
                            with open(diff_html_path, 'w') as f:
                                f.write(diff_html)
                            logger.info(f"  Diff report (HTML): {diff_html_path}")

                            if 'pdf' in formats:
                                diff_pdf_path = args.report_dir / 'diff-report.pdf'
                                report_generator.html_to_pdf(diff_html_path, diff_pdf_path)
                                logger.info(f"  Diff report (PDF): {diff_pdf_path}")
                        except Exception as e:
                            logger.warning(f"Could not generate diff report: {e}")
                    else:
                        logger.info("No previous results found, skipping diff report")

                    logger.info("Report generation complete")

                except Exception as e:
                    logger.error(f"Failed to generate reports: {e}", exc_info=True)
        else:
            logger.info("Report generation disabled (use --generate-reports to enable)")

        # Post to Alertmanager if configured
        if args.alertmanager_url:
            logger.info(f"Posting alerts to Alertmanager: {args.alertmanager_url}")
            alertmanager = AlertmanagerClient(args.alertmanager_url)

            # Health check first
            if not alertmanager.health_check():
                logger.warning("Alertmanager health check failed, alerts may not be posted")

            # Post alerts
            success = alertmanager.post_alerts(
                validation_results=report_dict.get("results", []),
                cluster_name=args.cluster_name
            )

            if success:
                logger.info("Alerts posted successfully")
            else:
                logger.error("Failed to post alerts to Alertmanager")
        else:
            logger.info("Alertmanager URL not configured, skipping alert posting")

        # Determine exit code
        exit_code = 0
        if args.exit_on_failure:
            if report.failed > 0 or report.errors > 0:
                logger.warning("Validation failures detected, exiting with error code")
                exit_code = 1
            else:
                logger.info("All validations passed")

        logger.info("Validation run complete")
        sys.exit(exit_code)

    except KeyboardInterrupt:
        logger.info("Validation run interrupted by user")
        sys.exit(130)

    except Exception as e:
        logger.error(f"Validation run failed: {e}", exc_info=True)
        sys.exit(1)

    finally:
        runner.close()


if __name__ == '__main__':
    main()
