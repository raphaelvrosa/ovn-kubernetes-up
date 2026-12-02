#!/usr/bin/env python3
# ABOUT: Validation: logical switches without a Southbound Datapath_Binding.
# ABOUT: Uses the (:DatapathBinding)-[:BINDS]->(:LogicalSwitch) link from the SBDB extractor.
"""
Datapath Binding Validation
===========================
Detects LogicalSwitches without DatapathBindings in SBDB.

Invariant: Every LogicalSwitch in NBDB should have a DatapathBinding in SBDB

Common causes:
- ovn-northd not creating datapath bindings
- SBDB database corruption
- Network partition
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class DatapathBindingValidation(ConsistencyValidation):
    """Detect LogicalSwitches without DatapathBindings."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "datapath_binding_validation"
        self.description = "Find LogicalSwitches without DatapathBindings in SBDB"
        self.severity = "CRITICAL"  # No datapath = no traffic flow
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find LogicalSwitches without DatapathBindings."""
        return """
        MATCH (ls:LogicalSwitch)
        WHERE NOT EXISTS((ls)<-[:BINDS]-(:DatapathBinding))
        RETURN ls.uuid AS ls_uuid,
               ls.name AS ls_name,
               ls.external_ids AS external_ids
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            ls_uuid = record.get("ls_uuid", "")
            ls_name = record.get("ls_name", "")
            external_ids = record.get("external_ids", {})

            violation = ViolationDetail(
                issue=f"LogicalSwitch '{ls_name}' has no DatapathBinding - traffic cannot flow",
                resource_type="LogicalSwitch",
                resource_name=ls_name,
                resource_uuid=ls_uuid,
                remediation=f"""LogicalSwitch '{ls_name}' has no datapath - traffic will not work.

Investigation:
1. Check if DatapathBinding exists in SBDB:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl find Datapath_Binding external_ids:logical-switch={ls_uuid}

2. Check ovn-northd logs for errors:
   oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep "northd.*{ls_name}"

3. Verify SBDB is accessible:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl show

4. This is usually caused by ovn-northd failure. Check ovn-northd status.
""",
                metadata={
                    "external_ids": external_ids
                }
            )
            violations.append(violation)

        return violations
