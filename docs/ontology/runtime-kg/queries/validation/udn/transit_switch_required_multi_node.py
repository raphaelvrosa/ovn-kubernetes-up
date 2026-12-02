#!/usr/bin/env python3
# ABOUT: Validation: multi-node UDNs without a transit switch (disabled: detects node
# ABOUT: switches by an AWS host-name pattern).
"""
Transit Switch Required for Multi-Node UDN Validation
======================================================
Detects multi-node UDNs without transit switches.

Invariant: UDNs with pods on multiple nodes must have a transit switch

Transit switches enable cross-node pod communication within a UDN:
- Connect remote tunnel ports from each node
- Use GENEVE/STT tunnels with join subnet IPs
- Enable pod-to-pod traffic across physical nodes

Without a transit switch, pods on different nodes cannot communicate
even though they're in the same UDN.

Common causes of violations:
- Transit switch creation failed during UDN setup
- OVN database corruption
- Race condition in multi-node UDN initialization
- Manual deletion of transit infrastructure
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class TransitSwitchRequiredMultiNodeValidation(InvariantValidation):
    """Detect multi-node UDNs without transit switches."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "transit_switch_required_multi_node"
        self.description = "Verify multi-node UDNs have transit switches"
        self.severity = "CRITICAL"  # No transit switch = no cross-node communication
        self.threshold = 0  # Any multi-node UDN without transit is critical
        self.remediation_template = """
Multi-node UDN missing transit switch:
1. Check UDN controller logs for transit switch creation errors
2. Verify OVN logical switches include transit_switch
3. Check for remote tunnel ports on transit switch
4. Verify GENEVE tunnel encapsulation is configured
5. Recreate UDN if transit infrastructure is missing
"""

    def get_query_string(self) -> str:
        """
        Find multi-node UDNs without transit switches.

        Multi-node detection:
        - UDN has pods on more than one node
        OR
        - UDN has node-specific switches on multiple nodes

        Transit switch naming: {network}_transit_switch
        """
        return """
        MATCH (udn:UserDefinedNetwork)-[:HAS_NAD]->(nad:NetworkAttachmentDefinition)

        // Find UDN with multiple node switches (indicates multi-node deployment)
        OPTIONAL MATCH (nad)<-[:BELONGS_TO_UDN]-(node_ls:LogicalSwitch)
        WHERE node_ls.name =~ '.*_ip-.*'
        WITH udn, nad, count(DISTINCT node_ls) as node_count
        WHERE node_count > 1
          AND NOT EXISTS {
              MATCH (nad)<-[:BELONGS_TO_UDN]-(transit_ls:LogicalSwitch)
              WHERE transit_ls.name CONTAINS 'transit_switch'
          }

        RETURN udn.namespace AS namespace,
               udn.name AS name,
               udn.topology AS topology,
               nad.network_name AS network_name,
               node_count AS node_count
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            topology = record.get("topology", "")
            network_name = record.get("network_name", "")
            node_count = record.get("node_count", 0)

            expected_transit_switch = f"{network_name.replace('-', '.')}_transit_switch"

            violation = ViolationDetail(
                issue=f"Multi-node UDN '{namespace}/{name}' has no transit switch - cross-node pod communication will fail",
                resource_type="UserDefinedNetwork",
                resource_name=name,
                namespace=namespace,
                remediation=f"""Multi-node UDN '{name}' missing transit switch.

Detected {node_count} nodes with UDN switches - requires transit switch for cross-node communication.

Expected transit switch: {expected_transit_switch}

Transit switch should have:
  - Remote tunnel ports from each node
  - GENEVE encapsulation using join subnet
  - tstor (transit-switch-to-router) ports

Troubleshooting:
1. Check UDN status:
   kubectl get udn {name} -n {namespace} -o yaml

2. List all switches for this UDN:
   ovn-nbctl ls-list | grep {network_name.replace('-', '.')}

3. Check for transit switch:
   ovn-nbctl show {expected_transit_switch}

4. Verify remote ports exist:
   ovn-nbctl lsp-list {expected_transit_switch}

5. Check cluster-network-operator logs:
   kubectl logs -n openshift-network-operator deployment/network-operator | grep transit

6. If missing, delete and recreate UDN:
   kubectl delete udn {name} -n {namespace}
   kubectl apply -f <udn-manifest.yaml>

7. Verify pods can communicate across nodes after recreation
""",
                metadata={
                    "topology": topology,
                    "network_name": network_name,
                    "node_count": node_count,
                    "expected_transit_switch": expected_transit_switch,
                    "impact": "pods on different nodes cannot communicate"
                }
            )
            violations.append(violation)

        return violations
