#!/usr/bin/env python3
# ABOUT: Validation: pods in EgressIP namespaces without SNAT (disabled: needs
# ABOUT: relationships the extractors do not emit).
"""
Missing NAT Rules Validation
============================
Detects Pods that should have SNAT rules but don't.

Use Case: UC9 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: Pods requiring egress should have NAT rules

Common causes:
- NAT rule creation failed
- LogicalRouter misconfiguration
- EgressIP/EgressService configuration error
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class MissingNATRulesValidation(InvariantValidation):
    """Detect Pods missing required NAT rules."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "missing_nat_rules_validation"
        self.description = "Find Pods requiring SNAT but missing NAT rules"
        self.severity = "WARNING"
        self.threshold = 0
        self.remediation_template = """
Pod needs egress but has no NAT rule:
1. Check LogicalRouter NAT table: ovn-nbctl lr-nat-list <router>
2. Verify EgressIP/EgressService configuration
3. Check controller logs for NAT creation errors
4. Manually add NAT if needed (verify first!)
"""

    def get_query_string(self) -> str:
        """
        Find Pods that should have NAT rules but don't.

        This is a simplified check - in reality, not all pods need NAT.
        We check for pods with specific annotations or in namespaces with EgressIP.
        """
        return """
        // Find pods in namespaces with EgressIP configured
        MATCH (ns:Namespace)<-[:IN_NAMESPACE]-(eip:EgressIP)
        MATCH (ns)<-[:IN_NAMESPACE]-(pod:Pod)
        WHERE pod.phase = 'Running'
          AND NOT EXISTS(
            (pod)-[:MAPPED_TO]->(:LogicalSwitchPort)
                 -[:HAS_NAT]->(:NAT {type: 'snat'})
          )
        RETURN pod.namespace AS namespace,
               pod.name AS name,
               pod.ip AS pod_ip,
               eip.name AS egress_ip_name,
               pod.labels AS labels
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            pod_ip = record.get("pod_ip", "")
            egress_ip_name = record.get("egress_ip_name", "")
            labels = record.get("labels", {})

            violation = ViolationDetail(
                issue=f"Pod '{namespace}/{name}' in EgressIP namespace but has no SNAT rule",
                resource_type="Pod",
                resource_name=name,
                namespace=namespace,
                remediation=f"""Pod requires egress via EgressIP '{egress_ip_name}' but has no NAT rule.

Investigation steps:
1. Check EgressIP status:
   oc get egressip {egress_ip_name} -o yaml

2. Check LogicalRouter NAT rules:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl lr-nat-list GR_<node>

3. Check ovnkube-master logs for errors creating NAT for pod {namespace}/{name}

4. Verify pod matches EgressIP namespace selector
""",
                metadata={
                    "pod_ip": pod_ip,
                    "egress_ip_name": egress_ip_name,
                    "labels": labels
                }
            )
            violations.append(violation)

        return violations
