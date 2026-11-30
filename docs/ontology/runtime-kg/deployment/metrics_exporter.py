#!/usr/bin/env python3
"""
Prometheus Metrics Exporter
============================
Exports validation metrics in Prometheus format.

Metrics:
- ovnk_validation_violations_total: Total violations by query and severity
- ovnk_validation_query_duration_seconds: Query execution time histogram
- ovnk_validation_run_status: Validation run status (1=success, 0=failure)
- ovnk_validation_run_timestamp: Last validation run timestamp
- ovnk_validation_queries_total: Total queries executed
- ovnk_validation_queries_passed: Queries that passed
- ovnk_validation_queries_failed: Queries that failed
- ovnk_validation_queries_errors: Queries that errored

Usage:
    from metrics_exporter import ValidationMetricsExporter

    exporter = ValidationMetricsExporter(cluster_name="prod-cluster")
    exporter.record_validation_run(report)
    exporter.start_http_server(port=8000)
"""

import logging
import time
from typing import Dict, Any, List, Optional
from prometheus_client import (
    Counter, Gauge, Histogram, Info,
    start_http_server, REGISTRY
)

logger = logging.getLogger(__name__)


class ValidationMetricsExporter:
    """Exports validation metrics to Prometheus."""

    def __init__(self, cluster_name: str = "unknown", port: int = 8000):
        """
        Initialize metrics exporter.

        Args:
            cluster_name: Cluster identifier for metric labels
            port: HTTP port for /metrics endpoint
        """
        self.cluster_name = cluster_name
        self.port = port
        self._http_server_started = False

        # Initialize metrics
        self._init_metrics()

    def _init_metrics(self):
        """Initialize Prometheus metrics."""

        # Counter: Total violations detected
        self.violations_total = Counter(
            'ovnk_validation_violations_total',
            'Total violations detected by validation queries',
            ['cluster', 'query', 'severity', 'category']
        )

        # Histogram: Query execution duration
        self.query_duration_seconds = Histogram(
            'ovnk_validation_query_duration_seconds',
            'Validation query execution time in seconds',
            ['cluster', 'query', 'category'],
            buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0)
        )

        # Gauge: Validation run status
        self.run_status = Gauge(
            'ovnk_validation_run_status',
            'Validation run status (1=success, 0=failure)',
            ['cluster']
        )

        # Gauge: Last validation run timestamp
        self.run_timestamp = Gauge(
            'ovnk_validation_run_timestamp',
            'Unix timestamp of last validation run',
            ['cluster']
        )

        # Gauge: Total queries executed
        self.queries_total = Gauge(
            'ovnk_validation_queries_total',
            'Total validation queries executed in last run',
            ['cluster']
        )

        # Gauge: Queries passed
        self.queries_passed = Gauge(
            'ovnk_validation_queries_passed',
            'Number of validation queries that passed',
            ['cluster']
        )

        # Gauge: Queries failed
        self.queries_failed = Gauge(
            'ovnk_validation_queries_failed',
            'Number of validation queries that failed',
            ['cluster']
        )

        # Gauge: Queries with errors
        self.queries_errors = Gauge(
            'ovnk_validation_queries_errors',
            'Number of validation queries that errored',
            ['cluster']
        )

        # Gauge: Total violations in last run
        self.total_violations = Gauge(
            'ovnk_validation_total_violations',
            'Total violations found in last validation run',
            ['cluster']
        )

        # Gauge: Validation run duration
        self.run_duration_seconds = Gauge(
            'ovnk_validation_run_duration_seconds',
            'Total duration of validation run in seconds',
            ['cluster']
        )

        # Info: Cluster metadata
        self.cluster_info = Info(
            'ovnk_validation_cluster',
            'Cluster information for validation'
        )
        self.cluster_info.info({
            'cluster_name': self.cluster_name,
            'component': 'ovn-kubernetes',
            'subsystem': 'validation'
        })

        logger.info("Prometheus metrics initialized")

    def record_validation_run(self, report: Dict[str, Any]):
        """
        Record metrics from validation run report.

        Args:
            report: Validation report dict from ValidationRunner
        """
        cluster = self.cluster_name

        # Update run-level metrics
        self.queries_total.labels(cluster=cluster).set(report.get('total_queries', 0))
        self.queries_passed.labels(cluster=cluster).set(report.get('passed', 0))
        self.queries_failed.labels(cluster=cluster).set(report.get('failed', 0))
        self.queries_errors.labels(cluster=cluster).set(report.get('errors', 0))
        self.total_violations.labels(cluster=cluster).set(report.get('total_violations', 0))
        self.run_duration_seconds.labels(cluster=cluster).set(report.get('duration_seconds', 0))
        self.run_timestamp.labels(cluster=cluster).set(time.time())

        # Determine run status
        failed = report.get('failed', 0)
        errors = report.get('errors', 0)
        status = 1 if (failed == 0 and errors == 0) else 0
        self.run_status.labels(cluster=cluster).set(status)

        # Record per-query metrics
        results = report.get('results', [])
        for result in results:
            query_name = result.get('query', 'unknown')
            category = result.get('category', 'unknown')
            severity = result.get('severity', 'UNKNOWN')
            violations = result.get('violations', 0)
            execution_time_ms = result.get('execution_time_ms', 0)

            # Record violations
            if violations > 0:
                self.violations_total.labels(
                    cluster=cluster,
                    query=query_name,
                    severity=severity,
                    category=category
                ).inc(violations)

            # Record query duration
            execution_time_sec = execution_time_ms / 1000.0
            self.query_duration_seconds.labels(
                cluster=cluster,
                query=query_name,
                category=category
            ).observe(execution_time_sec)

        logger.info(
            f"Recorded metrics for {report.get('total_queries', 0)} queries, "
            f"{report.get('total_violations', 0)} violations, "
            f"status={'success' if status == 1 else 'failure'}"
        )

    def start_http_server(self, port: Optional[int] = None):
        """
        Start HTTP server to expose /metrics endpoint.

        Args:
            port: HTTP port (default: self.port)
        """
        if self._http_server_started:
            logger.warning("HTTP server already started")
            return

        port = port or self.port

        try:
            start_http_server(port)
            self._http_server_started = True
            logger.info(f"Prometheus metrics HTTP server started on port {port}")
            logger.info(f"Metrics available at http://0.0.0.0:{port}/metrics")
        except OSError as e:
            logger.error(f"Failed to start HTTP server on port {port}: {e}")
            raise

    def get_metrics_text(self) -> str:
        """
        Get current metrics in Prometheus text format.

        Returns:
            Metrics in Prometheus exposition format
        """
        from prometheus_client import generate_latest
        return generate_latest(REGISTRY).decode('utf-8')


def main():
    """Test metrics exporter."""
    import json

    # Configure logging
    logging.basicConfig(level=logging.INFO)

    # Example validation report
    test_report = {
        "cluster_name": "test-cluster",
        "timestamp": "2026-05-07T16:00:00.000Z",
        "duration_seconds": 12.5,
        "total_queries": 15,
        "passed": 10,
        "failed": 4,
        "errors": 1,
        "total_violations": 7,
        "results": [
            {
                "query": "orphaned_lsps_validation",
                "status": "FAIL",
                "violations": 3,
                "severity": "WARNING",
                "category": "invariant",
                "execution_time_ms": 245
            },
            {
                "query": "orphaned_pods_validation",
                "status": "PASS",
                "violations": 0,
                "severity": "CRITICAL",
                "category": "invariant",
                "execution_time_ms": 180
            },
            {
                "query": "duplicate_ips_validation",
                "status": "FAIL",
                "violations": 2,
                "severity": "CRITICAL",
                "category": "invariant",
                "execution_time_ms": 95
            },
            {
                "query": "nbdb_sbdb_sync_validation",
                "status": "ERROR",
                "violations": 0,
                "severity": "WARNING",
                "category": "consistency",
                "execution_time_ms": 30000,
                "error": "Query timeout after 30s"
            }
        ]
    }

    # Create exporter
    exporter = ValidationMetricsExporter(cluster_name="test-cluster", port=8000)

    # Record metrics
    exporter.record_validation_run(test_report)

    # Print metrics
    print("\n" + "=" * 60)
    print("Prometheus Metrics Output")
    print("=" * 60)
    print(exporter.get_metrics_text())

    # Start HTTP server
    print("\nStarting HTTP server on port 8000...")
    print("Access metrics at: http://localhost:8000/metrics")
    print("Press Ctrl+C to stop\n")

    try:
        exporter.start_http_server()
        # Keep running
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down...")


if __name__ == "__main__":
    main()
