#!/usr/bin/env python3
# ABOUT: Validation: Port_Bindings that reference a chassis UUID with no Chassis row
# ABOUT: in the Southbound DB.
"""
Chassis Binding Validation
==========================
Detects PortBindings referencing non-existent Chassis.

Invariant: Every PortBinding.chassis should reference an existing Chassis

Common causes:
- Node deleted but PortBindings not cleaned up
- Chassis name mismatch
- ovn-controller not registered properly
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class ChassisBindingValidation(ConsistencyValidation):
    """Detect PortBindings with invalid Chassis references."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "chassis_binding_validation"
        self.description = "Find PortBindings referencing non-existent Chassis"
        self.severity = "WARNING"
        self.threshold = 5

    def get_query_string(self) -> str:
        """Find PortBindings with chassis that doesn't exist."""
        return """
        MATCH (pb:PortBinding)
        WHERE pb.chassis IS NOT NULL
          AND pb.chassis <> ''
          AND NOT EXISTS((pb)-[:ON_CHASSIS]->(:Chassis {uuid: pb.chassis}))
        RETURN pb.uuid AS pb_uuid,
               pb.logical_port AS logical_port,
               pb.chassis AS missing_chassis,
               pb.datapath AS datapath
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            pb_uuid = record.get("pb_uuid", "")
            logical_port = record.get("logical_port", "")
            missing_chassis = record.get("missing_chassis", "")
            datapath = record.get("datapath", "")

            violation = ViolationDetail(
                issue=f"PortBinding for '{logical_port}' references non-existent chassis '{missing_chassis}'",
                resource_type="PortBinding",
                resource_name=logical_port,
                resource_uuid=pb_uuid,
                remediation=f"""PortBinding references chassis '{missing_chassis}' which doesn't exist.

Investigation:
1. Check if chassis exists in SBDB:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl find Chassis name={missing_chassis}

2. List all chassis:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl list Chassis

3. Check if node was deleted:
   oc get nodes | grep {missing_chassis}

4. If node deleted, this PortBinding is orphaned and should be cleaned up.

5. If node exists but chassis missing, check ovn-controller on node:
   oc logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovn-controller
""",
                metadata={
                    "missing_chassis": missing_chassis,
                    "datapath": datapath
                }
            )
            violations.append(violation)

        return violations
