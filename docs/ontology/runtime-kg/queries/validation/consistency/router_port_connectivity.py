#!/usr/bin/env python3
# ABOUT: Validation: router ports whose peer switch port is missing (disabled: the
# ABOUT: extractors do not emit LogicalRouterPort.peer or [:CONNECTED_TO]).
"""
Router Port Connectivity Validation
===================================
Detects LogicalRouterPorts with invalid peer connections.

Invariant: LogicalRouterPort.peer should reference existing LogicalSwitchPort

Common causes:
- Peer port deleted but reference not updated
- Router misconfiguration
- Controller failed to create peer port
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class RouterPortConnectivityValidation(ConsistencyValidation):
    """Detect LogicalRouterPorts with invalid peer references."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "router_port_connectivity_validation"
        self.description = "Find LogicalRouterPorts with missing peer ports"
        self.severity = "WARNING"
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find LogicalRouterPorts with invalid peers."""
        return """
        MATCH (lrp:LogicalRouterPort)
        WHERE lrp.peer IS NOT NULL
          AND lrp.peer <> ''
          AND NOT EXISTS((lrp)-[:CONNECTED_TO]->(:LogicalSwitchPort {name: lrp.peer}))
        RETURN lrp.uuid AS lrp_uuid,
               lrp.name AS lrp_name,
               lrp.peer AS missing_peer,
               lrp.networks AS networks
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            lrp_uuid = record.get("lrp_uuid", "")
            lrp_name = record.get("lrp_name", "")
            missing_peer = record.get("missing_peer", "")
            networks = record.get("networks", [])

            violation = ViolationDetail(
                issue=f"LogicalRouterPort '{lrp_name}' peer '{missing_peer}' does not exist",
                resource_type="LogicalRouterPort",
                resource_name=lrp_name,
                resource_uuid=lrp_uuid,
                remediation=f"""Router port '{lrp_name}' references peer '{missing_peer}' which doesn't exist.

Investigation:
1. Check if peer port exists in NBDB:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl find Logical_Switch_Port name={missing_peer}

2. List all switch ports:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl list Logical_Switch_Port

3. Check router port configuration:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl find Logical_Router_Port name={lrp_name}

4. This usually indicates router misconfiguration or incomplete setup.

5. Check ovnkube-master logs for router creation errors.
""",
                metadata={
                    "missing_peer": missing_peer,
                    "networks": networks
                }
            )
            violations.append(violation)

        return violations
