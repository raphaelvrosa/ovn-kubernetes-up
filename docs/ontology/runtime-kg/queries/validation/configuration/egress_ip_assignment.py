#!/usr/bin/env python3
# ABOUT: Validation: egress IPs requested by two EgressIP objects, and egress IPs no node holds.
# ABOUT: Uses EgressIP.egressIPs and (:EgressIP)-[:ASSIGNED_TO {egressIP}]->(:Node).
"""
EgressIP Assignment Validation
==============================
Detects conflicting and unassigned egress IPs.

Use Case: UC15 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariants:
- An address appears in spec.egressIPs of at most one EgressIP object.
  ovnkube-cluster-manager assigns an address to only one of them, so the
  other object's pods do not get it.
- Every address in spec.egressIPs has a status item that assigns it to a
  node in the cluster. Without one, no node serves it, for example because
  no node is labelled k8s.ovn.org/egress-assignable or none can host it.

Common causes:
- The same address configured in two EgressIP objects
- No egress-assignable node, or the address outside every node's subnets
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class EgressIPAssignmentValidation(InvariantValidation):
    """Detect duplicated and unassigned egress IPs."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "egress_ip_assignment_validation"
        self.description = "Find egress IPs requested twice or assigned to no node"
        self.severity = "CRITICAL"
        self.threshold = 0
        self.category = "configuration"

    def get_query_string(self) -> str:
        """Find duplicate and unassigned egress IPs."""
        return """
        MATCH (a:EgressIP), (b:EgressIP)
        WHERE a.name < b.name
        UNWIND a.egressIPs AS ip
        WITH a, b, ip
        WHERE ip IN b.egressIPs
        RETURN 'duplicate' AS issue_type, ip AS egress_ip, [a.name, b.name] AS egress_ip_names
        UNION
        MATCH (eip:EgressIP)
        UNWIND eip.egressIPs AS ip
        WITH eip, ip
        WHERE NOT EXISTS {
            MATCH (eip)-[r:ASSIGNED_TO]->(:Node)
            WHERE r.egressIP = ip
          }
        RETURN 'unassigned' AS issue_type, ip AS egress_ip, [eip.name] AS egress_ip_names
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            issue_type = record.get("issue_type", "")
            egress_ip = record.get("egress_ip", "")
            names = record.get("egress_ip_names", [])
            get_cmds = "\n".join(f"   kubectl get egressip {n} -o yaml" for n in names)

            if issue_type == "duplicate":
                issue = f"Egress IP {egress_ip} is requested by EgressIPs {', '.join(names)}"
                fix = "3. Keep the address in one EgressIP object only."
            else:
                issue = f"Egress IP {egress_ip} of EgressIP '{names[0]}' is not assigned to any node"
                fix = ("3. Check that a node is labelled k8s.ovn.org/egress-assignable and has a subnet that "
                       "holds the address:\n   kubectl get nodes -l k8s.ovn.org/egress-assignable")

            violations.append(ViolationDetail(
                issue=issue,
                resource_type="EgressIP",
                resource_name=",".join(names),
                remediation=f"""{issue}.

1. Compare spec.egressIPs and status.items:
{get_cmds}
2. Look for assignment errors in the cluster manager log:
   kubectl -n ovn-kubernetes logs deployment/ovnkube-control-plane -c ovnkube-cluster-manager | grep '{egress_ip}'
{fix}
""",
                metadata={"issue_type": issue_type, "egress_ip": egress_ip, "egress_ip_names": names}
            ))

        return violations
