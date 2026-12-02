#!/usr/bin/env python3
# ABOUT: Validation: RouteAdvertisements that are not accepted or are degraded, accepted ones with no
# ABOUT: generated FRRConfiguration, and nodes whose FRR failed to convert or reload its configuration.
"""
Route Advertisements Validation
===============================
The cluster-manager RouteAdvertisements controller sets the Accepted and
Degraded conditions and generates one FRRConfiguration per selected node
(go-controller/pkg/clustermanager/routeadvertisements/controller.go); frr-k8s
reports in FRRNodeState whether it converted and reloaded the result.
"""

import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail


class RouteAdvertisementsValidation(ConsistencyValidation):
    """Find route advertisements that do not reach FRR."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "route_advertisements_validation"
        self.description = "Find RouteAdvertisements not accepted, degraded, without configuration, or not loaded"
        self.severity = "CRITICAL"
        self.threshold = 0
        self.category = "feature"

    def get_query_string(self) -> str:
        return """
        MATCH (ra:RouteAdvertisements)
        WHERE NOT ra.accepted OR ra.degraded
        RETURN CASE WHEN NOT ra.accepted THEN 'not_accepted' ELSE 'degraded' END AS issue_type,
               ra.name AS name,
               CASE WHEN NOT ra.accepted THEN ra.acceptedReason + ': ' + ra.acceptedMessage
                    ELSE ra.degradedReason + ': ' + ra.degradedMessage END AS detail
        UNION
        MATCH (ra:RouteAdvertisements {accepted: true})
        WHERE NOT EXISTS { MATCH (ra)-[:PRODUCES]->(:FRRConfiguration) }
        RETURN 'no_configuration' AS issue_type, ra.name AS name, '' AS detail
        UNION
        MATCH (n:Node)-[:HAS_FRR_STATE]->(s:FRRNodeState)
        WHERE s.lastConversionResult <> 'success' OR s.lastReloadResult <> 'success'
        RETURN 'frr_not_loaded' AS issue_type, n.name AS name,
               'conversion: ' + s.lastConversionResult + ', reload: ' + s.lastReloadResult AS detail
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        violations = []
        for record in cypher_results:
            issue, name, detail = record.get("issue_type", ""), record.get("name", ""), record.get("detail", "")
            if issue == "frr_not_loaded":
                violations.append(ViolationDetail(
                    issue=f"FRR on node '{name}' did not load its configuration ({detail})",
                    resource_type="Node",
                    resource_name=name,
                    remediation=f"""frr-k8s on {name} could not apply the generated configuration.

1. Read the result frr-k8s reports:
   kubectl get frrnodestate {name} -o yaml
2. Check the frr-k8s pod on the node:
   kubectl -n frr-k8s-system get pods -o wide --field-selector spec.nodeName={name}
   kubectl -n frr-k8s-system logs <pod> -c frr-k8s
""",
                    metadata={"issue_type": issue}
                ))
                continue
            what = {"not_accepted": "is not accepted", "degraded": "is degraded",
                    "no_configuration": "is accepted but has no generated FRRConfiguration"}[issue]
            violations.append(ViolationDetail(
                issue=f"RouteAdvertisements '{name}' {what}" + (f" ({detail})" if detail.strip(": ") else ""),
                resource_type="RouteAdvertisements",
                resource_name=name,
                remediation=f"""The routes RouteAdvertisements {name} selects are not advertised.

1. Read its conditions:
   kubectl get routeadvertisements {name} -o yaml
2. List the FRRConfigurations generated for it:
   kubectl get frrconfigurations -A -l k8s.ovn.org/route-advertisements={name}
3. Look for errors in the cluster manager log:
   kubectl -n ovn-kubernetes logs deploy/ovnkube-control-plane -c ovnkube-cluster-manager | grep -i routeadvertisements
""",
                metadata={"issue_type": issue}
            ))
        return violations
