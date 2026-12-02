#!/usr/bin/env python3
# ABOUT: Validation: router-type switch ports and router ports whose peer router port is missing
# ABOUT: from their zone. Uses LogicalSwitchPort.router_port, LogicalRouterPort.peer and [:CONNECTED_TO].
"""
Router Port Connectivity Validation
===================================
Detects broken links between OVN switches and routers.

Invariants (within one zone's NBDB):
- A Logical_Switch_Port of type router names, in options:router-port, the
  Logical_Router_Port it is patched to (stor-<node> -> rtos-<node>); that
  router port must exist.
- A Logical_Router_Port with a peer (router-to-router links, such as a
  Layer2 network's gateway router port and its transit router port) names a
  router port that must exist.

Common causes:
- Router port deleted while its switch-side port was left behind
- A topology change that removed one side of the link
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class RouterPortConnectivityValidation(ConsistencyValidation):
    """Detect ports whose peer router port does not exist."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "router_port_connectivity_validation"
        self.description = "Find router-type switch ports and router ports whose peer router port is missing"
        self.severity = "WARNING"
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find ports with a peer name but no [:CONNECTED_TO] link."""
        return """
        MATCH (lsp:LogicalSwitchPort {type: 'router'})
        WHERE lsp.router_port <> ''
          AND NOT EXISTS { MATCH (lsp)-[:CONNECTED_TO]->(:LogicalRouterPort) }
        RETURN 'LogicalSwitchPort' AS port_type, lsp.uuid AS uuid, lsp.name AS name,
               lsp.router_port AS missing_peer, lsp.zone AS zone
        UNION
        MATCH (lrp:LogicalRouterPort)
        WHERE lrp.peer <> ''
          AND NOT EXISTS { MATCH (lrp)-[:CONNECTED_TO]->(:LogicalRouterPort) }
        RETURN 'LogicalRouterPort' AS port_type, lrp.uuid AS uuid, lrp.name AS name,
               lrp.peer AS missing_peer, lrp.zone AS zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            port_type = record.get("port_type", "")
            name = record.get("name", "")
            missing_peer = record.get("missing_peer", "")
            zone = record.get("zone", "")
            table = "Logical_Switch_Port" if port_type == "LogicalSwitchPort" else "Logical_Router_Port"

            violations.append(ViolationDetail(
                issue=f"{port_type} '{name}' in zone '{zone}' points to router port '{missing_peer}', which does not exist",
                resource_type=port_type,
                resource_name=name,
                resource_uuid=record.get("uuid", ""),
                remediation=f"""{name} is patched to {missing_peer}, which is missing in zone {zone}.

1. Check both ports in that zone (ovnkube-node pod on node {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl list {table} {name}
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl list Logical_Router_Port {missing_peer}
2. Look for topology errors in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{missing_peer}'
""",
                metadata={"missing_peer": missing_peer, "zone": zone}
            ))

        return violations
