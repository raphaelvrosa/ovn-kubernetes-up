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
               ls.external_ids AS external_ids,
               ls.zone AS zone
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

1. Find the ovnkube-node pod of zone {record.get("zone", "")}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={record.get("zone", "")}
2. Check for the datapath in that zone's SBDB:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl find Datapath_Binding external_ids:logical-switch={ls_uuid}
3. ovn-northd of that zone creates it; check its log:
   kubectl -n ovn-kubernetes logs <pod> -c ovn-northd
""",
                metadata={
                    "external_ids": external_ids
                }
            )
            violations.append(violation)

        return violations
