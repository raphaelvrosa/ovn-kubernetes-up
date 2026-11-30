#!/usr/bin/env python3
"""
Alertmanager Client
===================
Posts validation violations as alerts to Alertmanager.

Usage:
    from alertmanager_client import AlertmanagerClient

    client = AlertmanagerClient("http://alertmanager:9093")
    client.post_alerts(validation_results, cluster_name="prod-cluster")
"""

import os
import logging
import requests
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Alert:
    """Alertmanager alert format."""
    labels: Dict[str, str]
    annotations: Dict[str, str]
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    generatorURL: Optional[str] = None


class AlertmanagerClient:
    """Client for posting alerts to Alertmanager."""

    def __init__(self, url: str, timeout: int = 10):
        """
        Initialize Alertmanager client.

        Args:
            url: Alertmanager base URL (e.g., "http://alertmanager:9093")
            timeout: Request timeout in seconds
        """
        self.url = url.rstrip('/')
        self.alerts_endpoint = f"{self.url}/api/v2/alerts"
        self.timeout = timeout
        logger.info(f"Alertmanager client initialized: {self.url}")

    def post_alerts(
        self,
        validation_results: List[Dict[str, Any]],
        cluster_name: str = "unknown"
    ) -> bool:
        """
        Post validation violations as alerts to Alertmanager.

        Args:
            validation_results: List of validation result dicts from runner
            cluster_name: Kubernetes cluster name

        Returns:
            True if alerts posted successfully, False otherwise
        """
        alerts = self._convert_results_to_alerts(validation_results, cluster_name)

        if not alerts:
            logger.info("No alerts to post (all validations passed)")
            return True

        alert_dicts = [self._alert_to_dict(alert) for alert in alerts]

        try:
            logger.info(f"Posting {len(alerts)} alerts to Alertmanager")
            response = requests.post(
                self.alerts_endpoint,
                json=alert_dicts,
                timeout=self.timeout
            )

            if response.status_code == 200:
                logger.info(f"Successfully posted {len(alerts)} alerts")
                return True
            else:
                logger.error(
                    f"Failed to post alerts: {response.status_code} - {response.text}"
                )
                return False

        except requests.exceptions.RequestException as e:
            logger.error(f"Error posting alerts to Alertmanager: {e}")
            return False

    def _convert_results_to_alerts(
        self,
        validation_results: List[Dict[str, Any]],
        cluster_name: str
    ) -> List[Alert]:
        """Convert validation results to Alertmanager alerts."""
        alerts = []
        timestamp = datetime.now(timezone.utc).isoformat()

        for result in validation_results:
            # Skip passed validations
            if result.get("status") == "PASS":
                continue

            query_name = result.get("query", "unknown")
            status = result.get("status", "UNKNOWN")
            violations = result.get("violations", 0)
            severity = result.get("severity", "WARNING")
            category = result.get("category", "invariant")
            error = result.get("error")
            details = result.get("details", [])

            # Determine alert severity
            alert_severity = self._map_severity(severity, status)

            # Create alert
            alert = Alert(
                labels={
                    "alertname": self._alert_name(query_name),
                    "severity": alert_severity,
                    "cluster": cluster_name,
                    "component": "ovn-kubernetes",
                    "validation_query": query_name,
                    "validation_category": category,
                    "validation_status": status
                },
                annotations={
                    "summary": self._create_summary(query_name, violations, status, error),
                    "description": self._create_description(
                        query_name, violations, status, error, details
                    ),
                    "remediation": self._get_remediation_hint(query_name, details),
                    "runbook_url": f"https://github.com/ovn-org/ovn-kubernetes/blob/master/docs/ontology/runtime-kg/queries/validation/{category}/{query_name.replace('_validation', '')}.py"
                },
                startsAt=timestamp,
                generatorURL=f"ovnk-validator/{query_name}"
            )
            alerts.append(alert)

        return alerts

    def _alert_name(self, query_name: str) -> str:
        """
        Convert query name to alert name.

        Examples:
            orphaned_lsps_validation → OrphanedLSPsDetected
            nbdb_sbdb_sync_validation → NBDBSBDBSyncIssue
        """
        # Remove _validation suffix
        name = query_name.replace("_validation", "")

        # Split by underscore and capitalize
        parts = name.split("_")

        # Special handling for acronyms
        result_parts = []
        for part in parts:
            if part.upper() in ["NBDB", "SBDB", "ACL", "LSP", "IP", "NAT", "QOS"]:
                result_parts.append(part.upper())
            elif part.lower() in ["lsps", "acls", "ips"]:
                result_parts.append(part.upper())
            else:
                result_parts.append(part.capitalize())

        alert_name = "".join(result_parts)

        # Add suffix based on query type
        if "sync" in query_name or "binding" in query_name:
            alert_name += "Issue"
        else:
            alert_name += "Detected"

        return alert_name

    def _map_severity(self, validation_severity: str, status: str) -> str:
        """Map validation severity to alert severity."""
        if status == "ERROR":
            return "critical"

        severity_map = {
            "CRITICAL": "critical",
            "WARNING": "warning",
            "INFO": "info"
        }
        return severity_map.get(validation_severity.upper(), "warning")

    def _create_summary(
        self,
        query_name: str,
        violations: int,
        status: str,
        error: Optional[str]
    ) -> str:
        """Create alert summary."""
        if status == "ERROR":
            return f"Validation query '{query_name}' failed: {error or 'Unknown error'}"
        else:
            return f"{violations} violations detected by {query_name}"

    def _create_description(
        self,
        query_name: str,
        violations: int,
        status: str,
        error: Optional[str],
        details: List[Dict[str, Any]]
    ) -> str:
        """Create detailed alert description."""
        desc = []

        if status == "ERROR":
            desc.append(f"Validation query '{query_name}' encountered an error:\n")
            desc.append(f"Error: {error or 'Unknown error'}\n\n")
            desc.append("This may indicate:\n")
            desc.append("- Neo4j connectivity issues\n")
            desc.append("- Query timeout (query too slow or dataset too large)\n")
            desc.append("- Query syntax error\n\n")
            desc.append("Check ovnk-validator pod logs for details.")
        else:
            desc.append(f"Found {violations} violation(s) in OVN-Kubernetes cluster state.\n\n")

            if details:
                desc.append("Sample violations:\n")
                for i, detail in enumerate(details[:5], 1):
                    issue = detail.get("issue", "Unknown issue")
                    resource_name = detail.get("resource_name", "unknown")
                    namespace = detail.get("namespace")

                    if namespace:
                        desc.append(f"{i}. [{namespace}/{resource_name}] {issue}\n")
                    else:
                        desc.append(f"{i}. [{resource_name}] {issue}\n")

                if len(details) > 5:
                    desc.append(f"\n... and {len(details) - 5} more violation(s)\n")

        return "".join(desc)

    def _get_remediation_hint(
        self,
        query_name: str,
        details: List[Dict[str, Any]]
    ) -> str:
        """Get remediation hint from violation details."""
        if details and len(details) > 0:
            # Get remediation from first violation detail
            first_detail = details[0]
            remediation = first_detail.get("remediation", "")
            if remediation:
                # Truncate to first 500 chars for annotation
                return remediation[:500] + "..." if len(remediation) > 500 else remediation

        # Fallback generic remediation
        return f"Check validation query documentation for remediation steps: {query_name}"

    def _alert_to_dict(self, alert: Alert) -> Dict[str, Any]:
        """Convert Alert dataclass to dict for JSON serialization."""
        return {
            "labels": alert.labels,
            "annotations": alert.annotations,
            "startsAt": alert.startsAt,
            "endsAt": alert.endsAt,
            "generatorURL": alert.generatorURL
        }

    def health_check(self) -> bool:
        """Check if Alertmanager is reachable."""
        try:
            response = requests.get(f"{self.url}/-/healthy", timeout=self.timeout)
            return response.status_code == 200
        except requests.exceptions.RequestException as e:
            logger.error(f"Alertmanager health check failed: {e}")
            return False


def main():
    """Test Alertmanager client."""
    import json

    # Configure logging
    logging.basicConfig(level=logging.INFO)

    # Example validation results
    test_results = [
        {
            "query": "orphaned_lsps_validation",
            "status": "FAIL",
            "violations": 3,
            "severity": "WARNING",
            "category": "invariant",
            "execution_time_ms": 245,
            "details": [
                {
                    "issue": "LSP 'default_nginx-abc' exists but no matching pod found",
                    "resource_type": "LogicalSwitchPort",
                    "resource_name": "default_nginx-abc",
                    "namespace": "default",
                    "remediation": "Check if pod was recently deleted..."
                }
            ]
        },
        {
            "query": "orphaned_pods_validation",
            "status": "PASS",
            "violations": 0,
            "severity": "CRITICAL",
            "category": "invariant",
            "execution_time_ms": 180
        }
    ]

    # Test alert conversion
    alertmanager_url = os.getenv("ALERTMANAGER_URL", "http://alertmanager:9093")
    client = AlertmanagerClient(alertmanager_url)

    alerts = client._convert_results_to_alerts(test_results, "test-cluster")
    print(f"\nGenerated {len(alerts)} alerts:")
    for alert in alerts:
        print(json.dumps(client._alert_to_dict(alert), indent=2))


if __name__ == "__main__":
    main()
