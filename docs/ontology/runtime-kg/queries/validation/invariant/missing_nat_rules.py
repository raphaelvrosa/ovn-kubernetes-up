#!/usr/bin/env python3
# ABOUT: Validation: pods an EgressIP selects that lack the EgressIP SNAT on the gateway router
# ABOUT: of the node the EgressIP is assigned to. Uses [:SELECTS], [:ASSIGNED_TO] and NAT owners.
"""
Missing NAT Rules Validation
============================
Detects pods selected by an EgressIP that have no EgressIP SNAT.

Use Case: UC9 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: for every EgressIP status item (egress IP on node N) and every
running pod-network pod the EgressIP selects, the NBDB of N's zone holds a
snat NAT with external_ip = the egress IP and the external IDs
k8s.ovn.org/owner-type=EgressIP, k8s.ovn.org/name=<egressip>_<namespace>/<pod>
(getEgressIPNATDbIDs in go-controller/pkg/ovn/egressip.go).

OVN-Kubernetes writes that NAT only for default-network pods and only when the
egress IP is in the node's primary interface subnet (onPrimaryNetwork); pods
of a primary user defined network get gateway router policies instead, and an
egress IP on a secondary host interface is handled by the host. Those cases
are not checked. Each zone is assumed to be one node (the collector stores one
NBDB per node), so the egress node's NATs are the rows with zone = node name.

Common causes:
- ovnkube-controller on the egress node failed to program the NAT
- The pod changed IP and the NAT was not updated
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class MissingNATRulesValidation(InvariantValidation):
    """Detect pods missing their EgressIP SNAT."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "missing_nat_rules_validation"
        self.description = "Find pods an EgressIP selects that have no EgressIP SNAT on the egress node"
        self.severity = "WARNING"
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find (EgressIP, egress node, pod) triples without the matching SNAT row."""
        return """
        MATCH (eip:EgressIP)-[a:ASSIGNED_TO {onPrimaryNetwork: true}]->(node:Node)
        MATCH (eip)-[:SELECTS]->(pod:Pod {phase: 'Running'})
        WHERE pod.podIP <> ''
          AND NOT EXISTS {
            MATCH (ns:Namespace {name: pod.namespace})
            WHERE ns.labels CONTAINS '"k8s.ovn.org/primary-user-defined-network"'
          }
          AND NOT EXISTS {
            MATCH (nat:NAT {zone: node.name, type: 'snat', external_ip: a.egressIP, owner_type: 'EgressIP'})
            WHERE nat.owner_name = eip.name + '_' + pod.namespace + '/' + pod.name
          }
        RETURN pod.namespace AS namespace,
               pod.name AS name,
               pod.podIP AS pod_ip,
               eip.name AS egress_ip_name,
               a.egressIP AS egress_ip,
               node.name AS egress_node
        ORDER BY namespace, name
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            egress_ip_name = record.get("egress_ip_name", "")
            egress_ip = record.get("egress_ip", "")
            node = record.get("egress_node", "")

            violations.append(ViolationDetail(
                issue=(f"Pod '{namespace}/{name}' is selected by EgressIP '{egress_ip_name}' but has no SNAT "
                       f"to {egress_ip} on node '{node}'"),
                resource_type="Pod",
                resource_name=name,
                namespace=namespace,
                remediation=f"""Pod {namespace}/{name} should leave the cluster as {egress_ip} via {node}.

1. Check the EgressIP status:
   kubectl get egressip {egress_ip_name} -o yaml
2. List the EgressIP NATs on the egress node (ovnkube-node pod on {node}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={node}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find NAT external_ip={egress_ip}
3. Look for errors about the pod in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}/{name}'
""",
                metadata={
                    "pod_ip": record.get("pod_ip", ""),
                    "egress_ip_name": egress_ip_name,
                    "egress_ip": egress_ip,
                    "egress_node": node,
                }
            ))

        return violations
