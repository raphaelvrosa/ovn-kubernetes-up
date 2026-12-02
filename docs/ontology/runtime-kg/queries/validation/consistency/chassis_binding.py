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
               pb.datapath AS datapath,
               pb.zone AS zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            pb_uuid = record.get("pb_uuid", "")
            logical_port = record.get("logical_port", "")
            missing_chassis = record.get("missing_chassis", "")
            datapath = record.get("datapath", "")
            zone = record.get("zone", "")

            violation = ViolationDetail(
                issue=f"PortBinding for '{logical_port}' references non-existent chassis '{missing_chassis}'",
                resource_type="PortBinding",
                resource_name=logical_port,
                resource_uuid=pb_uuid,
                remediation=f"""PortBinding references chassis '{missing_chassis}' which doesn't exist.

The chassis column holds a Chassis row UUID of zone {zone}'s SBDB.

1. Find the ovnkube-node pod of zone {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}
2. Look for the chassis and list the ones that exist:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl list Chassis {missing_chassis}
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl --columns=_uuid,name,hostname list Chassis
3. Check whether the node it belonged to was deleted:
   kubectl get nodes
4. On a node that exists, check the ovn-controller log of its ovnkube-node pod:
   kubectl -n ovn-kubernetes logs <pod> -c ovn-controller
""",
                metadata={
                    "missing_chassis": missing_chassis,
                    "datapath": datapath
                }
            )
            violations.append(violation)

        return violations
