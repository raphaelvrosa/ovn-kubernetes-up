#!/usr/bin/env python3
# ABOUT: Validation: running pods a NetworkPolicy selects whose port is not in the policy's port group.
# ABOUT: Uses (:NetworkPolicy)-[:SELECTS]->(:Pod), [:MAPPED_TO] and (:LogicalSwitchPort)-[:MEMBER_OF]->(:PortGroup).
"""
NetworkPolicy Coverage Validation
=================================
Detects pods that bypass a NetworkPolicy that selects them.

Use Case: UC12 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: the zone of a pod adds the pod's logical switch port to the port
group of every NetworkPolicy that selects it. That port group has external
IDs k8s.ovn.org/owner-type=NetworkPolicy and k8s.ovn.org/name=<ns>:<name>
(libovsdbops.PortGroupNetworkPolicy); the policy's ACLs apply to it. On a
primary user defined network the member is the pod's port on that network,
so any port of the pod counts.

Common causes:
- ovnkube-controller failed to add the pod to the port group
- The pod's labels changed and the update was not processed
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import SecurityValidation, ViolationDetail
from typing import List


class NetworkPolicyCoverageValidation(SecurityValidation):
    """Detect selected pods missing from their NetworkPolicy's port group."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "network_policy_coverage_validation"
        self.description = "Find running pods a NetworkPolicy selects that are not in its port group"
        self.severity = "WARNING"
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find (policy, pod) pairs where no port of the pod is in the policy's port group."""
        return """
        MATCH (np:NetworkPolicy)-[:SELECTS]->(pod:Pod {phase: 'Running'})
        WHERE EXISTS { MATCH (pod)-[:MAPPED_TO]->(:LogicalSwitchPort) }
          AND NOT EXISTS {
            MATCH (pod)-[:MAPPED_TO]->(:LogicalSwitchPort)-[:MEMBER_OF]->(pg:PortGroup {owner_type: 'NetworkPolicy'})
            WHERE pg.owner_name = np.namespace + ':' + np.name
          }
        RETURN pod.name AS pod_name,
               pod.namespace AS namespace,
               pod.nodeName AS node,
               np.name AS policy_name
        ORDER BY namespace, pod_name, policy_name
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            pod_name = record.get("pod_name", "")
            namespace = record.get("namespace", "")
            node = record.get("node", "")
            policy = record.get("policy_name", "")

            violations.append(ViolationDetail(
                issue=f"Pod '{namespace}/{pod_name}' is selected by NetworkPolicy '{policy}' but is not in its port group",
                resource_type="Pod",
                resource_name=pod_name,
                namespace=namespace,
                remediation=f"""Pod {namespace}/{pod_name} may not be protected by NetworkPolicy {policy}.

1. Check the pod's labels against the policy's podSelector:
   kubectl get pod {pod_name} -n {namespace} --show-labels
   kubectl get networkpolicy {policy} -n {namespace} -o yaml
2. List the policy's port group on the pod's node (ovnkube-node pod on {node}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={node}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/name"="{namespace}:{policy}"'
3. Look for errors about the pod in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}/{pod_name}'
""",
                metadata={"policy": policy, "node": node}
            ))

        return violations
