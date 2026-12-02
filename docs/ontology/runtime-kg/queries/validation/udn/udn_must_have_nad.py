#!/usr/bin/env python3
# ABOUT: Validation: UserDefinedNetworks without a NetworkAttachmentDefinition
# ABOUT: of the same name and namespace.
"""
UDN Must Have NAD Validation
=============================
Detects UDNs without corresponding NetworkAttachmentDefinitions.

Invariant: Every UDN must have a NAD for CNI configuration

NetworkAttachmentDefinitions (NADs) provide the CNI configuration
that Multus uses to attach pods to secondary networks (UDNs).

Common causes of violations:
- NAD controller failed to create NAD from UDN
- NAD was manually deleted
- Race condition during UDN creation
- Namespace mismatch between UDN and NAD
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class UDNMustHaveNADValidation(InvariantValidation):
    """Detect UDNs without corresponding NADs."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "udn_must_have_nad"
        self.description = "Verify every UDN has a NetworkAttachmentDefinition"
        self.severity = "CRITICAL"  # UDN without NAD = pods cannot attach
        self.threshold = 0  # Any UDN without NAD is critical
        self.remediation_template = """
UDN missing NetworkAttachmentDefinition:
1. Review the UDN status conditions for NAD creation errors
2. Look for errors in the cluster manager log:
   kubectl -n ovn-kubernetes logs deployment/ovnkube-control-plane -c ovnkube-cluster-manager
3. The cluster manager creates the NAD with the UDN's name in its namespace
"""

    def get_query_string(self) -> str:
        """
        Find UDNs without corresponding NADs.

        Checks both namespace-scoped and cluster-scoped UDNs.
        NAD should have same name and namespace as UDN.
        """
        return """
        MATCH (udn:UserDefinedNetwork)
        WHERE NOT EXISTS {
            MATCH (udn)-[:HAS_NAD]->(nad:NetworkAttachmentDefinition)
        }
        RETURN udn.namespace AS namespace,
               udn.name AS name,
               udn.topology AS topology,
               udn.role AS role,
               udn.subnets AS subnets
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            topology = record.get("topology", "")
            role = record.get("role", "")
            subnets = record.get("subnets", [])

            subnet_str = ", ".join(subnets) if subnets else "none"

            violation = ViolationDetail(
                issue=f"UDN '{namespace}/{name}' has no NetworkAttachmentDefinition - pods cannot attach to this network",
                resource_type="UserDefinedNetwork",
                resource_name=name,
                namespace=namespace,
                remediation=f"""UDN '{name}' missing NetworkAttachmentDefinition.

The cluster manager's UDN controller creates the NAD, with the UDN's name, in its namespace.

Troubleshooting:
1. Check UDN status:
   kubectl get udn {name} -n {namespace} -o yaml

2. Check for NAD in same namespace:
   kubectl get network-attachment-definitions -n {namespace}

3. Check the cluster manager log:
   kubectl -n ovn-kubernetes logs deployment/ovnkube-control-plane -c ovnkube-cluster-manager | grep '{namespace}/{name}'

4. Verify controller is watching UDN events:
   kubectl get events -n {namespace} --field-selector involvedObject.name={name}

5. If NAD missing, check controller error messages in UDN status

6. The NAD's network name is {namespace}_{name}; do not create it by hand, the controller owns it.
""",
                metadata={
                    "topology": topology,
                    "role": role,
                    "subnets": subnet_str,
                    "expected_nad_name": name,
                    "expected_nad_namespace": namespace,
                    "expected_network_name": f"{namespace}_{name.replace('-', '_')}"
                }
            )
            violations.append(violation)

        return violations
