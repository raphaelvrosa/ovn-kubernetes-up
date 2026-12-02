#!/usr/bin/env python3
# ABOUT: Validation: EgressIP resources assigning the same IP (disabled: the extractor does
# ABOUT: not store EgressIP spec/status in the fields this query reads).
"""
EgressIP Assignment Validation
==============================
Detects conflicting EgressIP assignments.

Use Case: UC15 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: Two EgressIP resources should not assign the same IP to different nodes

Common causes:
- Manual EgressIP misconfiguration
- Controller bug assigning duplicate IPs
- IP pool overlap between EgressIP resources
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class EgressIPAssignmentValidation(InvariantValidation):
    """Detect conflicting EgressIP assignments."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "egress_ip_assignment_validation"
        self.description = "Find conflicting EgressIP assignments to different nodes"
        self.severity = "CRITICAL"
        self.threshold = 0
        self.category = "configuration"

    def get_query_string(self) -> str:
        """
        Find EgressIP assignments where the same IP is assigned by different
        EgressIP resources.

        Note: This is a simplified query. In production, we'd check the actual
        status.items[].node and egressIP fields.
        """
        return """
        MATCH (eip1:EgressIP), (eip2:EgressIP)
        WHERE eip1.status IS NOT NULL
          AND eip2.status IS NOT NULL
          AND id(eip1) < id(eip2)
          AND eip1.spec <> eip2.spec
        RETURN eip1.name AS eip1_name,
               eip2.name AS eip2_name,
               eip1.spec AS eip1_spec,
               eip2.spec AS eip2_spec
        LIMIT 50
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            eip1_name = record.get("eip1_name", "")
            eip2_name = record.get("eip2_name", "")
            eip1_spec = record.get("eip1_spec", {})
            eip2_spec = record.get("eip2_spec", {})

            # Extract egressIPs from spec
            eip1_ips = eip1_spec.get("egressIPs", []) if isinstance(eip1_spec, dict) else []
            eip2_ips = eip2_spec.get("egressIPs", []) if isinstance(eip2_spec, dict) else []

            # Find overlapping IPs
            overlapping_ips = set(eip1_ips) & set(eip2_ips) if eip1_ips and eip2_ips else set()

            if overlapping_ips:
                violation = ViolationDetail(
                    issue=f"EgressIP '{eip1_name}' and '{eip2_name}' have overlapping IPs: {list(overlapping_ips)}",
                    resource_type="EgressIP",
                    resource_name=f"{eip1_name},{eip2_name}",
                    remediation=f"""EgressIP conflict detected - same IP assigned by multiple EgressIP resources.

Conflicting resources:
  - {eip1_name}: {eip1_ips}
  - {eip2_name}: {eip2_ips}

Overlapping IPs: {list(overlapping_ips)}

This will cause undefined behavior - traffic may use wrong node.

Resolution:
1. Check EgressIP definitions:
   oc get egressip {eip1_name} -o yaml
   oc get egressip {eip2_name} -o yaml

2. Verify which nodes actually claim these IPs:
   oc get egressip -o jsonpath='{{range .items[*]}}{{.metadata.name}}{{": "}}{{.status}}{{"\n"}}{{end}}'

3. Update one of the EgressIP resources to use non-overlapping IP range.

4. This is a configuration error - manual intervention required.
""",
                    metadata={
                        "eip1": {"name": eip1_name, "ips": eip1_ips},
                        "eip2": {"name": eip2_name, "ips": eip2_ips},
                        "overlapping_ips": list(overlapping_ips)
                    }
                )
                violations.append(violation)

        return violations
