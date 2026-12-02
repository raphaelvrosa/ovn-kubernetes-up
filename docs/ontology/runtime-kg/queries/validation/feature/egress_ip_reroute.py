#!/usr/bin/env python3
# ABOUT: Validation: every pod an assigned EgressIP selects has its priority-100 reroute policy, with
# ABOUT: nexthops, in its own zone; without it the pod's traffic leaves through its own node.
"""
EgressIP Reroute Validation
===========================
The EgressIP zone controller (go-controller/pkg/ovn/egressip.go) adds, in the
zone of each selected pod, a Logical_Router_Policy on the network's cluster
router: priority 100, action reroute, k8s.ovn.org/owner-type=EgressIP and
k8s.ovn.org/name=<egressip>_<namespace>/<pod>, with nexthops towards the
egress node. In interconnect mode a zone is named after its node.

Only EgressIPs assigned to at least one node are checked; an unassigned
EgressIP is reported by egress_ip_assignment_validation.
"""

import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail


class EgressIPRerouteValidation(ConsistencyValidation):
    """Find selected pods without an EgressIP reroute policy, or with one that has no nexthop."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "egress_ip_reroute_validation"
        self.description = "Find pods an assigned EgressIP selects that have no reroute policy in their zone"
        self.severity = "CRITICAL"
        self.threshold = 0
        self.category = "feature"

    def get_query_string(self) -> str:
        return """
        MATCH (eip:EgressIP)-[:ASSIGNED_TO]->(:Node)
        WITH DISTINCT eip
        MATCH (eip)-[:SELECTS]->(p:Pod)
        WHERE p.nodeName <> ''
        OPTIONAL MATCH (policy:LogicalRouterPolicy {owner_type: 'EgressIP', priority: 100})
        WHERE policy.owner_name = eip.name + '_' + p.namespace + '/' + p.name
          AND policy.zone IN [p.nodeName, '']
        WITH eip, p, collect(policy) AS policies
        WHERE size(policies) = 0 OR any(policy IN policies WHERE size(policy.nexthops) = 0)
        RETURN eip.name AS egress_ip, p.namespace AS namespace, p.name AS pod, p.nodeName AS node,
               size(policies) AS policies
        ORDER BY egress_ip, namespace, pod
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        violations = []
        for record in cypher_results:
            eip, ns, pod, node = (record.get(k, "") for k in ("egress_ip", "namespace", "pod", "node"))
            problem = "no reroute policy" if record.get("policies") == 0 else "a reroute policy without nexthops"
            violations.append(ViolationDetail(
                issue=f"Pod {ns}/{pod} selected by EgressIP '{eip}' has {problem} in zone '{node}'",
                resource_type="Pod",
                resource_name=pod,
                namespace=ns,
                remediation=f"""Traffic of {ns}/{pod} is not sent to the egress node of {eip}.

1. Check the EgressIP status and the pod's labels:
   kubectl get egressip {eip} -o yaml
2. List the EgressIP policies in the pod's zone (ovnkube-node pod on node {node}):
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={node}
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find Logical_Router_Policy \\
       external_ids:k8s.ovn.org/owner-type=EgressIP priority=100
3. Look for errors about the EgressIP in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep -i egressip
""",
                metadata={"egress_ip": eip, "node": node, "policies": record.get("policies")}
            ))
        return violations
