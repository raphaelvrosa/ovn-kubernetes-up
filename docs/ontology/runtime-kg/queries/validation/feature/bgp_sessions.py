#!/usr/bin/env python3
# ABOUT: Validation: nodes that OVN-Kubernetes generated an FRRConfiguration for but that have no
# ABOUT: established BGP session in the frr-k8s BGPSessionState objects.
"""
BGP Sessions Validation
=======================
A node with a generated FRRConfiguration advertises its routes only over an
established BGP session. frr-k8s reports each session as a BGPSessionState.
A node with some sessions down and one established is not reported: a peer
of another address family may be configured on purpose. Nothing is reported
when the must-gather holds no BGPSessionState at all.
"""

import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail


class BGPSessionsValidation(ConsistencyValidation):
    """Find configured nodes without an established BGP session."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "bgp_sessions_validation"
        self.description = "Find nodes with a generated FRRConfiguration and no established BGP session"
        self.severity = "CRITICAL"
        self.threshold = 0
        self.category = "feature"

    def get_query_string(self) -> str:
        return """
        MATCH (:FRRConfiguration)-[:CONFIGURES]->(n:Node)
        WITH DISTINCT n
        WHERE EXISTS { MATCH (:BGPSessionState) }
          AND NOT EXISTS { MATCH (:BGPSessionState {bgpStatus: 'Established'})-[:SESSION_ON]->(n) }
        OPTIONAL MATCH (s:BGPSessionState)-[:SESSION_ON]->(n)
        RETURN n.name AS node, collect(s.peer + ' ' + s.bgpStatus) AS sessions
        ORDER BY node
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        violations = []
        for record in cypher_results:
            node, sessions = record.get("node", ""), record.get("sessions", [])
            violations.append(ViolationDetail(
                issue=f"Node '{node}' has no established BGP session (sessions: {', '.join(sessions) or 'none'})",
                resource_type="Node",
                resource_name=node,
                remediation=f"""Routes of node {node} are not advertised to any BGP peer.

1. List the sessions frr-k8s reports for the node:
   kubectl get bgpsessionstates -A -o wide | grep {node}
2. Check the BGP state in FRR on the node:
   kubectl -n frr-k8s-system get pods -o wide --field-selector spec.nodeName={node}
   kubectl -n frr-k8s-system exec <pod> -c frr -- vtysh -c 'show bgp summary'
""",
                metadata={"sessions": sessions}
            ))
        return violations
