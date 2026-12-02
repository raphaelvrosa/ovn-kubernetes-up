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
Check if pod was recently deleted:
1. Review ovnkube-master logs for sync errors
2. Check LSP creation timestamp vs pod deletion time
3. Run manual cleanup if needed:
   ovn-nbctl lsp-del {lsp_name}
"""

    def get_query_string(self) -> str:
        """
        Find LSPs that don't have a corresponding Pod.

        Only VIF ports (type '' in the OVN Northbound schema) can belong to a
        Pod, so router, localnet and other typed ports are skipped. Also excludes:
        - External gateway ports (names starting with 'etor-')
        - Storage ports (names starting with 'stor-')
        - Localnet ports (type = 'localnet')
        """
        return """
        MATCH (lsp:LogicalSwitchPort)
        WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
          AND lsp.type = ''
          AND NOT lsp.name STARTS WITH 'etor-'
          AND NOT lsp.name STARTS WITH 'stor-'
          AND NOT lsp.name STARTS WITH 'k8s-'
        RETURN lsp.uuid AS lsp_uuid,
               lsp.name AS lsp_name,
               lsp.addresses AS lsp_addresses,
               lsp.external_ids AS external_ids
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            lsp_uuid = record.get("lsp_uuid", "")
            lsp_name = record.get("lsp_name", "")
            lsp_addresses = record.get("lsp_addresses", "")
            external_ids = record.get("external_ids", {})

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
                remediation=f"Check if pod '{pod_name}' in namespace '{namespace}' was recently deleted. "
                           f"If confirmed orphaned, run: ovn-nbctl lsp-del {lsp_uuid}",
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
