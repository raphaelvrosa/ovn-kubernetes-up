#!/usr/bin/env python3
# ABOUT: Validation: NetworkPolicies with rules that have no ACL in some zone's NBDB.
# ABOUT: Uses NetworkPolicy.ruleCount and (:NetworkPolicy)-[:GENERATES]->(:ACL).
"""
ACL/Policy Mismatch Validation
==============================
Detects NetworkPolicies that are not enforced in a zone.

Use Case: UC8 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: OVN-Kubernetes builds ACLs for every ingress and egress rule of a
NetworkPolicy (createNetworkPolicy in go-controller/pkg/ovn), with external
IDs k8s.ovn.org/owner-type=NetworkPolicy and k8s.ovn.org/name=<ns>:<name>.
In interconnect mode each zone's ovnkube-controller handles every policy, so a
policy with at least one rule has at least one such ACL in every zone. A
policy without rules (deny-all) only adds default-deny ACLs and is skipped.

Common causes:
- ovnkube-controller failed to process the policy in that zone
- The zone's controller is not running or is behind
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class ACLPolicyMismatchValidation(InvariantValidation):
    """Detect NetworkPolicies without ACLs in a zone."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "acl_policy_mismatch_validation"
        self.description = "Find NetworkPolicies with rules but no ACLs in a zone"
        self.severity = "CRITICAL"  # Policy not enforced = security issue
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find (policy, zone) pairs where the zone has none of the policy's ACLs."""
        return """
        MATCH (ls:LogicalSwitch)
        WITH DISTINCT ls.zone AS zone
        MATCH (np:NetworkPolicy)
        WHERE np.ruleCount > 0
          AND NOT EXISTS {
            MATCH (np)-[:GENERATES]->(:ACL {zone: zone})
          }
        RETURN np.namespace AS namespace,
               np.name AS name,
               np.ruleCount AS rule_count,
               zone
        ORDER BY namespace, name, zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            zone = record.get("zone", "")

            violations.append(ViolationDetail(
                issue=f"NetworkPolicy '{namespace}/{name}' has no ACLs in zone '{zone}' - not enforced there",
                resource_type="NetworkPolicy",
                resource_name=name,
                namespace=namespace,
                remediation=f"""NetworkPolicy {namespace}/{name} has rules but no ACLs in zone {zone}.

1. List the policy's ACLs in that zone (ovnkube-node pod on node {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/name"="{namespace}:{name}"'
2. Look for errors about the policy in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}/{name}'
""",
                metadata={"rule_count": record.get("rule_count", 0), "zone": zone}
            ))

        return violations
