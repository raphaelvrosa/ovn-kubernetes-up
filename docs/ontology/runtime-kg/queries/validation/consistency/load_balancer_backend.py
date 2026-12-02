#!/usr/bin/env python3
# ABOUT: Validation: load balancers whose backends match no Pod (disabled: needs a
# ABOUT: [:BACKEND_FOR] relationship the extractors do not emit).
"""
LoadBalancer Backend Validation
===============================
Detects LoadBalancer VIPs pointing to non-existent backends.

Invariant: LoadBalancer backend IPs should match existing Pod IPs

Common causes:
- Pod deleted but LoadBalancer not updated
- Service endpoint controller lag
- LoadBalancer misconfiguration
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class LoadBalancerBackendValidation(ConsistencyValidation):
    """Detect LoadBalancers with invalid backend references."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "load_balancer_backend_validation"
        self.description = "Find LoadBalancer backends pointing to non-existent pods"
        self.severity = "WARNING"
        self.threshold = 5

    def get_query_string(self) -> str:
        """
        Find LoadBalancer backends that don't match any Pod IP.

        Note: This is a simplified check. In reality, we'd parse the vips
        field to extract backend IPs and match them.
        """
        return """
        MATCH (lb:LoadBalancer)
        WHERE lb.vips IS NOT NULL
          AND NOT EXISTS(
            (:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)-[:BACKEND_FOR]->(lb)
          )
        RETURN lb.uuid AS lb_uuid,
               lb.name AS lb_name,
               lb.vips AS vips,
               lb.protocol AS protocol
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            lb_uuid = record.get("lb_uuid", "")
            lb_name = record.get("lb_name", "")
            vips = record.get("vips", {})
            protocol = record.get("protocol", "tcp")

            violation = ViolationDetail(
                issue=f"LoadBalancer '{lb_name}' may have invalid backends",
                resource_type="LoadBalancer",
                resource_name=lb_name,
                resource_uuid=lb_uuid,
                remediation=f"""LoadBalancer '{lb_name}' backend check needed.

Investigation:
1. Check LoadBalancer VIPs and backends:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl find Load_Balancer name={lb_name}

2. Check corresponding Service:
   oc get service -A | grep {lb_name}

3. Check Service endpoints:
   oc get endpoints -A | grep {lb_name}

4. Verify pods backing the service are running:
   oc get pods -A -l <service-selector>

5. Check ovnkube-master logs for LoadBalancer sync errors.
""",
                metadata={
                    "vips": vips,
                    "protocol": protocol
                }
            )
            violations.append(violation)

        return violations
