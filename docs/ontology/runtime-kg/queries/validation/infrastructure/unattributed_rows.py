#!/usr/bin/env python3
# ABOUT: Validation: OVN rows whose k8s.ovn.org/owner-type no controller of the ontology writes, so the
# ABOUT: graph cannot tell which controller owns them. Uses (row)-[:MANAGED_BY]->(:Controller).
"""
Unattributed OVN Rows Validation
================================
Every k8s.ovn.org/owner-type value the code writes is recorded on the
controllers that write it (ovnk:writesOwnerType in
docs/ontology/schema/handwritten/controller-relations.ttl), and the graph links
each row to them with MANAGED_BY.

A row with an owner type and no MANAGED_BY link means one of:
- the cluster runs an ovn-kubernetes version with an owner type this ontology
  does not know;
- a row of the default network names a UDN network controller as its owner
  controller, or the other way round.
"""

import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail


class UnattributedOVNRowsValidation(ConsistencyValidation):
    """Find OVN rows with an owner type that no controller writes."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "unattributed_ovn_rows_validation"
        self.description = "Find OVN rows whose owner type no known controller writes"
        self.severity = "WARNING"
        self.threshold = 0
        self.category = "infrastructure"

    def get_query_string(self) -> str:
        """One result per row kind, owner type, owner controller and zone."""
        return """
        MATCH (row)
        WHERE row.owner_type IS NOT NULL AND row.owner_type <> ''
          AND NOT EXISTS { MATCH (row)-[:MANAGED_BY]->(:Controller) }
        RETURN labels(row)[0] AS label, row.owner_type AS owner_type, row.owner_controller AS owner_controller,
               row.zone AS zone, count(*) AS rows, collect(row.owner_name)[0..5] AS examples
        ORDER BY label, owner_type, zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        violations = []
        for record in cypher_results:
            label, owner_type = record.get("label", ""), record.get("owner_type", "")
            owner_controller, zone = record.get("owner_controller", "") or "", record.get("zone", "") or ""
            violations.append(ViolationDetail(
                issue=(f"{record.get('rows')} {label} row(s) in zone '{zone}' with owner type '{owner_type}' "
                       f"and owner controller '{owner_controller}' have no known controller"),
                resource_type=label,
                resource_name=owner_type,
                remediation=f"""No controller in the ontology writes owner type {owner_type} for {owner_controller}.

1. Check that the owner type exists in the ovn-kubernetes version the cluster runs:
   grep -n '"{owner_type}"' go-controller/pkg/libovsdb/ops/db_object_types.go
2. Find the code that writes it and record the controller with ovnk:writesOwnerType in
   docs/ontology/schema/handwritten/controller-relations.ttl, then run make -C docs/ontology ontology check.
3. Examples of the rows: {', '.join(e for e in record.get('examples', []) if e)}
""",
                metadata={"zone": zone, "owner_controller": owner_controller, "rows": record.get("rows")}
            ))
        return violations
