#!/usr/bin/env python3
# ABOUT: Validation: pods not covered by any port group in a namespace with NetworkPolicies
# ABOUT: (disabled: needs [:MEMBER_OF] relationships the extractors do not emit).
"""
NetworkPolicy Coverage Validation
=================================
Detects Pods that bypass NetworkPolicy rules.

Use Case: UC12 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: Pods in namespaces with NetworkPolicies should have PortGroup membership

Common causes:
- Label selector mismatch
- NetworkPolicy not applied yet
- PortGroup creation failed
- Pod created before NetworkPolicy
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import SecurityValidation, ViolationDetail
from typing import List


class NetworkPolicyCoverageValidation(SecurityValidation):
    """Detect Pods bypassing NetworkPolicy rules."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "network_policy_coverage_validation"
        self.description = "Find Pods not covered by NetworkPolicy in protected namespaces"
        self.severity = "WARNING"
        self.threshold = 0

    def get_query_string(self) -> str:
        """
        Find Pods in namespaces with NetworkPolicies that don't have PortGroup membership.

        This indicates the Pod may be bypassing security rules.
        """
        return """
        MATCH (pod:Pod)
        WHERE pod.namespace IS NOT NULL
          AND EXISTS {
            MATCH (np:NetworkPolicy {namespace: pod.namespace})
          }
          AND NOT EXISTS {
            MATCH (pod)-[:MAPPED_TO]->(:LogicalSwitchPort)-[:MEMBER_OF]->(:PortGroup)
          }
        RETURN pod.name AS pod_name,
               pod.namespace AS namespace,
               pod.labels AS labels,
               pod.status AS status
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            pod_name = record.get("pod_name", "")
            namespace = record.get("namespace", "")
            labels = record.get("labels", {})
            status = record.get("status", {})

            violation = ViolationDetail(
                issue=f"Pod '{pod_name}' in namespace '{namespace}' may be bypassing NetworkPolicy",
                resource_type="Pod",
                resource_name=pod_name,
                namespace=namespace,
                remediation=f"""Pod '{pod_name}' is not a member of any PortGroup but namespace has NetworkPolicies.

Security Risk: This pod may not have network policy enforcement applied.

Investigation:
1. Check NetworkPolicies in namespace:
   oc get networkpolicy -n {namespace}

2. Check Pod labels:
   oc get pod {pod_name} -n {namespace} --show-labels

3. Check if labels match any NetworkPolicy selector:
   oc get networkpolicy -n {namespace} -o yaml

4. Check PortGroups for this pod:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl find Port_Group | grep {pod_name}

5. Check ovnkube-master logs for PortGroup creation errors:
   oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep "PortGroup.*{namespace}"

Resolution:
- If labels don't match any NetworkPolicy, this may be expected
- If labels should match, check controller logs for errors
- Verify NetworkPolicy spec.podSelector matches pod labels
""",
                metadata={{
                    "labels": labels,
                    "status": status,
                    "has_network_policies": True,
                    "has_port_group_membership": False
                }}
            )
            violations.append(violation)

        return violations
