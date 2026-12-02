#!/usr/bin/env python3
# ABOUT: Validation: VIF logical switch ports that no Pod maps to (stale ports
# ABOUT: left after pod deletion).
"""
Orphaned LSPs Validation
========================
Detects LogicalSwitchPorts that are not mapped to any Pod.

Use Case: UC7 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: Every local LSP should belong to a Pod

Common causes:
- Pod deleted but LSP not cleaned up (controller sync failure)
- LSP created prematurely before pod creation
- Controller reconciliation loop stuck
"""

import sys
from pathlib import Path

# Add parent directories to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class OrphanedLSPsValidation(InvariantValidation):
    """Detect LSPs without corresponding Pods."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "orphaned_lsps_validation"
        self.description = "Find LogicalSwitchPorts not mapped to any Pod"
        self.severity = "WARNING"
        self.threshold = 5  # Alert if more than 5 orphaned LSPs
        self.remediation_template = """
Check if the pod was recently deleted:
1. Look for errors about the pod in the ovnkube-controller log of the zone's
   ovnkube-node pod: kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller
2. Once the port is confirmed orphaned, delete it in that zone:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl lsp-del <lsp name>
"""

    def get_query_string(self) -> str:
        """
        Find LSPs that don't have a corresponding Pod.

        Only VIF ports (type '' in the OVN Northbound schema) that the network
        controllers create for a pod, marked with a pod key in external_ids, can belong
        to a Pod; an EVPN MAC-VRF port (macvrf-<switch>) is a VIF port without
        it. Router, localnet and other typed ports are skipped. Also excludes:
        - External gateway ports (names starting with 'etor-')
        - Storage ports (names starting with 'stor-')
        - Localnet ports (type = 'localnet')
        """
        return """
        MATCH (lsp:LogicalSwitchPort)
        WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
          AND lsp.type = ''
          AND lsp.external_ids CONTAINS 'pod='
          AND NOT lsp.name STARTS WITH 'etor-'
          AND NOT lsp.name STARTS WITH 'stor-'
          AND NOT lsp.name STARTS WITH 'k8s-'
        RETURN lsp.uuid AS lsp_uuid,
               lsp.name AS lsp_name,
               lsp.addresses AS lsp_addresses,
               lsp.external_ids AS external_ids,
               lsp.zone AS zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            lsp_uuid = record.get("lsp_uuid", "")
            lsp_name = record.get("lsp_name", "")
            lsp_addresses = record.get("lsp_addresses", "")
            external_ids = record.get("external_ids", {})
            zone = record.get("zone", "")

            # Try to extract namespace and pod name from LSP name
            # Format is typically: namespace_podname
            namespace = ""
            pod_name = ""
            if "_" in lsp_name:
                parts = lsp_name.split("_", 1)
                namespace = parts[0]
                pod_name = parts[1] if len(parts) > 1 else ""

            violation = ViolationDetail(
                issue=f"LSP '{lsp_name}' exists but no matching pod found",
                resource_type="LogicalSwitchPort",
                resource_name=lsp_name,
                resource_uuid=lsp_uuid,
                namespace=namespace,
                remediation=f"""Check if pod '{pod_name}' in namespace '{namespace}' was recently deleted.

1. Find the ovnkube-node pod of zone {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}
2. Look for errors about the pod in its controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}/{pod_name}'
3. Once the port is confirmed orphaned, delete it:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl lsp-del {lsp_name}
""",
                metadata={
                    "lsp_addresses": lsp_addresses,
                    "external_ids": external_ids,
                    "likely_pod_name": pod_name
                }
            )
            violations.append(violation)

        return violations


if __name__ == "__main__":
    # Quick test (requires Neo4j connection)
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(
        "bolt://localhost:7687",
        auth=("neo4j", "testpassword")
    )

    with driver.session() as session:
        validator = OrphanedLSPsValidation(session)
        result = validator.execute()

        print(f"Query: {result.query}")
        print(f"Status: {result.status}")
        print(f"Violations: {result.violations}")
        print(f"Execution Time: {result.execution_time_ms:.2f}ms")

        if result.violations > 0:
            print("\nDetails:")
            for detail in result.details:
                print(f"  - {detail.issue}")

    driver.close()
