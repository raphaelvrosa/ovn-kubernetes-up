#!/usr/bin/env python3
# ABOUT: Validation: running or pending pod-network pods without a logical switch
# ABOUT: port named <namespace>_<pod>.
"""
Orphaned Pods Validation
========================
Detects Pods that don't have corresponding LogicalSwitchPorts.

Invariant: Every Running/Pending Pod should have an LSP

Common causes:
- LSP creation failed (controller error)
- OVN database connectivity issues
- Controller not watching pod events
- Network attachment failure
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class OrphanedPodsValidation(InvariantValidation):
    """Detect Pods without corresponding LSPs."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "orphaned_pods_validation"
        self.description = "Find Pods not mapped to any LogicalSwitchPort"
        self.severity = "CRITICAL"  # Pod without LSP = no networking
        self.threshold = 0  # Any orphaned pod is critical
        self.remediation_template = """
Pod has no LSP - networking will not work:
1. Check pod events: kubectl describe pod <pod> -n <namespace>
2. Look for errors about the pod in the ovnkube-controller log of the ovnkube-node
   pod on its node: kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller
"""

    def get_query_string(self) -> str:
        """
        Find Pods that don't have an LSP.

        Only checks Running and Pending pods (not Succeeded/Failed/Unknown).
        Excludes host-networked pods (they don't use OVN networking). The
        extractor does not record hostNetwork; such pods are recognised by their
        pod IP being the node IP. Pods without an IP yet are skipped the same way.
        """
        return """
        MATCH (pod:Pod)
        WHERE NOT EXISTS {
            MATCH (lsp:LogicalSwitchPort)
            WHERE lsp.name = pod.namespace + '_' + pod.name
        }
          AND pod.phase IN ['Running', 'Pending']
          AND pod.podIP <> pod.hostIP
        RETURN pod.namespace AS namespace,
               pod.name AS name,
               pod.phase AS phase,
               pod.nodeName AS node,
               pod.podIP AS ip,
               pod.creationTimestamp AS created_at
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            phase = record.get("phase", "")
            node = record.get("node", "")
            ip = record.get("ip", "")
            created_at = record.get("created_at", "")

            issue_msg = f"Pod '{namespace}/{name}' in phase '{phase}' has no LSP"
            if ip:
                issue_msg += f" (expected IP: {ip})"

            violation = ViolationDetail(
                issue=issue_msg,
                resource_type="Pod",
                resource_name=name,
                namespace=namespace,
                remediation=f"""Pod {namespace}/{name} has no logical switch port, so no pod network.

1. Check the pod's events:
   kubectl describe pod {name} -n {namespace}
2. Find the ovnkube-node pod on node {node}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={node}
3. Look for errors about the pod in its controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}/{name}'
4. Check whether the port exists under another name:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find Logical_Switch_Port 'external_ids:pod="true"' | grep '{name}'
""",
                metadata={
                    "phase": phase,
                    "node": node,
                    "ip": ip or "unassigned",
                    "created_at": created_at,
                    "expected_lsp_name": f"{namespace}_{name}"
                }
            )
            violations.append(violation)

        return violations
