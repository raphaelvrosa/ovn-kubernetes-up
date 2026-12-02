#!/usr/bin/env python3
# ABOUT: Validation: running or pending pods that share a pod IP, ignoring
# ABOUT: host-network pods (pod IP equal to host IP).
"""
Duplicate IPs Validation
========================
Detects multiple Pods with the same IP address.

Invariant: Every Pod should have a unique IP address

Common causes:
- IP address pool exhaustion forcing reuse
- IPAM (IP Address Management) bug
- Stale pod entries
- Subnet overlap between clusters
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class DuplicateIPsValidation(InvariantValidation):
    """Detect Pods with duplicate IP addresses."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "duplicate_ips_validation"
        self.description = "Find Pods with duplicate IP addresses"
        self.severity = "CRITICAL"  # Duplicate IPs = traffic routing failures
        self.threshold = 0  # Any duplicate is critical
        self.remediation_template = """
Duplicate IPs detected - will cause traffic routing failures:
1. Check which pod is actually using the IP (ping, ARP)
2. Delete the pod that's not responding
3. Look for IP allocation errors in the ovnkube-controller log of the ovnkube-node
   pods on both nodes: kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller
"""

    def get_query_string(self) -> str:
        """
        Find Pods with duplicate IPs.

        Returns pairs of pods sharing the same IP.
        """
        return """
        MATCH (p1:Pod), (p2:Pod)
        WHERE p1.podIP = p2.podIP
          AND p1.podIP IS NOT NULL
          AND p1.podIP <> ''
          // Host-network pods share their node IP; they are not duplicates
          AND p1.podIP <> p1.hostIP
          AND id(p1) < id(p2)  // Avoid duplicate pairs
          AND p1.phase IN ['Running', 'Pending']
          AND p2.phase IN ['Running', 'Pending']
        RETURN p1.namespace AS ns1,
               p1.name AS name1,
               p1.nodeName AS node1,
               p2.namespace AS ns2,
               p2.name AS name2,
               p2.nodeName AS node2,
               p1.podIP AS duplicate_ip,
               p1.creationTimestamp AS created1,
               p2.creationTimestamp AS created2
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            ns1 = record.get("ns1", "")
            name1 = record.get("name1", "")
            node1 = record.get("node1", "")
            ns2 = record.get("ns2", "")
            name2 = record.get("name2", "")
            node2 = record.get("node2", "")
            dup_ip = record.get("duplicate_ip", "")
            # The extractor does not record creationTimestamp; Neo4j returns null for it
            created1 = record.get("created1") or ""
            created2 = record.get("created2") or ""

            # Determine which is older
            pod1_full = f"{ns1}/{name1}"
            pod2_full = f"{ns2}/{name2}"

            older_pod = pod1_full if created1 < created2 else pod2_full
            newer_pod = pod2_full if created1 < created2 else pod1_full

            violation = ViolationDetail(
                issue=f"Duplicate IP {dup_ip} assigned to pods '{pod1_full}' and '{pod2_full}'",
                resource_type="Pod",
                resource_name=f"{name1},{name2}",
                namespace=f"{ns1},{ns2}",
                remediation=f"""IP conflict detected: {dup_ip}
Pods affected:
  - {pod1_full} on node {node1} (created: {created1})
  - {pod2_full} on node {node2} (created: {created2})

Recommended action:
1. Verify which pod is responding: ping {dup_ip}
2. Delete the newer pod ({newer_pod}) and let it recreate with new IP
3. Check which ports carry the address on each node (ovnkube-node pod on the node:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName=<node>):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find Logical_Switch_Port 'external_ids:pod="true"' | grep -B3 '{dup_ip}'
""",
                metadata={
                    "duplicate_ip": dup_ip,
                    "pod1": {"namespace": ns1, "name": name1, "node": node1, "created": created1},
                    "pod2": {"namespace": ns2, "name": name2, "node": node2, "created": created2},
                    "older_pod": older_pod,
                    "newer_pod": newer_pod
                }
            )
            violations.append(violation)

        return violations
