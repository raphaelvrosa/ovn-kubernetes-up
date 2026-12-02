#!/usr/bin/env python3
# ABOUT: Validation: Layer3 UDNs whose logical switches have no router-type port.
# ABOUT: Uses [:HAS_NAD], [:BELONGS_TO_UDN] and [:ATTACHED_TO].
"""
Layer3 UDN Must Have Router Validation
=======================================
Detects Layer3 UDNs without router ports.

Invariant: Every Layer3 UDN must have router ports for routing

Layer3 UDNs provide IP routing between pods and external networks.
This requires router ports (jtor, stor, etor-GR) to be created.

Common causes of violations:
- UDN controller failed to create router infrastructure
- OVN database corruption or inconsistency
- Router creation race condition during UDN setup
- Manual deletion of router components
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class Layer3UDNMustHaveRouterValidation(InvariantValidation):
    """Detect Layer3 UDNs without router ports."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "layer3_udn_must_have_router"
        self.description = "Verify Layer3 UDNs have router ports for routing"
        self.severity = "CRITICAL"  # Layer3 without routing = broken networking
        self.threshold = 0  # Any Layer3 UDN without router is critical
        self.remediation_template = """
Layer3 UDN missing router infrastructure:
1. Check cluster-network-operator logs for UDN setup errors
2. Verify OVN logical router creation succeeded
3. Check for router ports: jtor, stor, etor-GR
4. Review UDN CRD status field for error messages
5. Delete and recreate UDN if router infrastructure is corrupted
"""

    def get_query_string(self) -> str:
        """
        Find Layer3 UDNs without router ports.

        A Layer3 UDN should have:
        - Join router port (jtor) - connects to cluster network
        - Switch-to-router ports (stor) - connects local switches
        - External gateway router port (etor-GR) - external connectivity
        """
        return """
        MATCH (udn:UserDefinedNetwork {topology: 'Layer3'})
              -[:HAS_NAD]->(nad:NetworkAttachmentDefinition)
        WHERE NOT EXISTS {
            MATCH (nad)<-[:BELONGS_TO_UDN]-(ls:LogicalSwitch)
                  <-[:ATTACHED_TO]-(lsp:LogicalSwitchPort {type: 'router'})
        }
        RETURN udn.namespace AS namespace,
               udn.name AS name,
               udn.topology AS topology,
               udn.subnets AS subnets,
               nad.network_name AS network_name
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            namespace = record.get("namespace", "")
            name = record.get("name", "")
            topology = record.get("topology", "")
            subnets = record.get("subnets", [])
            network_name = record.get("network_name", "")

            subnet_str = ", ".join(subnets) if subnets else "none"

            violation = ViolationDetail(
                issue=f"Layer3 UDN '{namespace}/{name}' has no router ports - routing will not work",
                resource_type="UserDefinedNetwork",
                resource_name=name,
                namespace=namespace,
                remediation=f"""Layer3 UDN '{name}' missing router infrastructure.

Expected router ports:
  - jtor-{network_name.replace('-', '.')}_* (join-to-router)
  - stor-{network_name.replace('-', '.')}_* (switch-to-router)
  - etor-GR_{network_name.replace('-', '.')}_* (external gateway)

Troubleshooting:
1. Check UDN status: kubectl get udn {name} -n {namespace} -o yaml
2. Check cluster-network-operator logs:
   kubectl logs -n openshift-network-operator deployment/network-operator
3. Verify logical router exists in OVN:
   ovn-nbctl show | grep {network_name.replace('-', '.')}
4. If corrupted, delete and recreate:
   kubectl delete udn {name} -n {namespace}
   kubectl apply -f <udn-manifest.yaml>
""",
                metadata={
                    "topology": topology,
                    "subnets": subnet_str,
                    "network_name": network_name,
                    "expected_router_ports": [
                        f"jtor-{network_name.replace('-', '.')}_*",
                        f"stor-{network_name.replace('-', '.')}_*",
                        f"etor-GR_{network_name.replace('-', '.')}_*"
                    ]
                }
            )
            violations.append(violation)

        return violations
