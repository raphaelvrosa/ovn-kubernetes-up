#!/usr/bin/env python3
# ABOUT: Validation: NetworkPolicies without ACLs (disabled: needs a
# ABOUT: NetworkPolicy to ACL relationship the extractors do not emit).
"""
ACL/Policy Mismatch Validation
==============================
Detects NetworkPolicies that didn't generate ACLs in OVN.

Use Case: UC8 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: Every NetworkPolicy must generate at least one ACL in OVN

Common causes:
- Controller failed to process NetworkPolicy
- NetworkPolicy has invalid selector (matches no pods)
- ACL creation failed in OVN database
- Controller reconciliation loop stuck
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class ACLPolicyMismatchValidation(InvariantValidation):
    """Detect NetworkPolicies without corresponding ACLs."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "acl_policy_mismatch_validation"
        self.description = "Find NetworkPolicies that didn't create ACLs in OVN"
        self.severity = "CRITICAL"  # Policy not enforced = security issue
        self.threshold = 0
        self.remediation_template = """
NetworkPolicy exists but no ACLs created - policy NOT enforced:
1. Check if NetworkPolicy selector matches any pods
2. Review ovnkube-master logs for ACL creation errors
3. Verify OVN database connectivity
4. Check NetworkPolicy spec for syntax errors
"""

    def get_query_string(self) -> str:
        """
        Find NetworkPolicies that don't have corresponding ACLs.

        Note: This is a simplified check. In reality, we'd need to verify
        the ACLs match the policy spec.
        """
        return """
        MATCH (netpol:NetworkPolicy)
        WHERE netpol.spec IS NOT NULL
          AND NOT EXISTS((netpol)-[:GENERATES]->(:ACL))
        RETURN netpol.namespace AS namespace,
               netpol.name AS name,
               netpol.spec AS spec,
               netpol.creationTimestamp AS created_at
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            spec = record.get("spec", {})
            created_at = record.get("created_at", "")

            # Try to extract selector from spec
            pod_selector = spec.get("podSelector", {}) if isinstance(spec, dict) else {}

            violation = ViolationDetail(
                issue=f"NetworkPolicy '{namespace}/{name}' has no ACLs - policy not enforced",
                resource_type="NetworkPolicy",
                resource_name=name,
                namespace=namespace,
                remediation=f"""NetworkPolicy '{name}' is not being enforced (no ACLs created).

Investigation steps:
1. Check if policy selector matches any pods:
   oc get pods -n {namespace} --selector='{pod_selector}'

2. Check ovnkube-master logs for errors:
   oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep {name}

3. Verify NetworkPolicy spec is valid:
   oc get networkpolicy {name} -n {namespace} -o yaml

4. Check if controller is processing NetworkPolicy events:
   oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep NetworkPolicy

5. If controller stuck, restart:
   oc rollout restart deployment/ovnkube-master -n ovn-kubernetes

⚠️  WARNING: This is a security issue - pods may not be protected!
""",
                metadata={
                    "spec": spec,
                    "created_at": created_at,
                    "pod_selector": pod_selector
                }
            )
            violations.append(violation)

        return violations
