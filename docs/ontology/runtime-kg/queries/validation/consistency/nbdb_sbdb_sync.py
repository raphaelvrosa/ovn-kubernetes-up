#!/usr/bin/env python3
# ABOUT: Validation: VIF logical switch ports without a Southbound Port_Binding,
# ABOUT: which means the Southbound DB is behind the Northbound DB.
"""
NBDB-SBDB Sync Validation
=========================
Detects inconsistencies between OVN Northbound and Southbound databases.

Use Case: UC10 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: NBDB LogicalSwitchPort state should match SBDB PortBinding state

Common causes:
- ovn-controller not syncing with NBDB
- SBDB connectivity issues
- ovn-northd not creating PortBindings
- Network partition between NBDB and SBDB
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class NBDBSBDBSyncValidation(ConsistencyValidation):
    """Detect NBDB-SBDB synchronization issues."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "nbdb_sbdb_sync_validation"
        self.description = "Find LSPs with PortBinding mismatches between NBDB and SBDB"
        self.severity = "WARNING"
        self.threshold = 0
        self.remediation_template = """
NBDB-SBDB sync issue detected:
1. Check the ovn-northd log of the zone's ovnkube-node pod:
   kubectl -n ovn-kubernetes logs <pod> -c ovn-northd
2. Compare the zone's Northbound port with its Southbound binding:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl find Port_Binding logical_port=<lsp name>
"""

    def get_query_string(self) -> str:
        """
        Find VIF LSPs (type '') that have no PortBinding in SBDB.

        ovn-northd creates a Port_Binding for every logical switch port, so a
        missing binding means the Southbound DB is behind the Northbound DB.
        """
        return """
        MATCH (lsp:LogicalSwitchPort)
        WHERE lsp.type = ''
          AND NOT EXISTS((lsp)<-[:BINDS]-(:PortBinding))
        RETURN lsp.uuid AS lsp_uuid,
               lsp.name AS lsp_name,
               lsp.addresses AS lsp_addresses,
               lsp.options AS lsp_options,
               lsp.zone AS zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            lsp_uuid = record.get("lsp_uuid", "")
            lsp_name = record.get("lsp_name", "")
            lsp_addresses = record.get("lsp_addresses", "")
            lsp_options = record.get("lsp_options", {})

            # Extract namespace and pod name
            namespace = ""
            pod_name = ""
            if "_" in lsp_name:
                parts = lsp_name.split("_", 1)
                namespace = parts[0]
                pod_name = parts[1] if len(parts) > 1 else ""

            # Try to get node from options
            node = lsp_options.get("requested-chassis", "unknown") if isinstance(lsp_options, dict) else "unknown"
            zone = record.get("zone", "")

            violation = ViolationDetail(
                issue=f"LSP '{lsp_name}' is UP in NBDB but has no PortBinding in SBDB",
                resource_type="LogicalSwitchPort",
                resource_name=lsp_name,
                resource_uuid=lsp_uuid,
                namespace=namespace,
                remediation=f"""NBDB-SBDB sync issue for LSP '{lsp_name}' (pod '{pod_name}').

1. Check that the pod is running:
   kubectl get pod {pod_name} -n {namespace}
2. Find the ovnkube-node pod of zone {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}
3. Check the binding in that zone's SBDB:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl find Port_Binding logical_port={lsp_name}
4. ovn-northd of that zone creates the binding; check its log:
   kubectl -n ovn-kubernetes logs <pod> -c ovn-northd
""",
                metadata={
                    "lsp_addresses": lsp_addresses,
                    "node": node,
                    "likely_pod": pod_name
                }
            )
            violations.append(violation)

        return violations
