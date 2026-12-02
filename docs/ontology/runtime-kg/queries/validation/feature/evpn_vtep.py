#!/usr/bin/env python3
# ABOUT: Validation: EVPN networks whose VTEP is missing or not accepted, nodes without an address for a
# ABOUT: VTEP an EVPN network uses, and VNIs used by more than one network.
"""
EVPN VTEP Validation
====================
A ClusterUserDefinedNetwork with transport EVPN names a VTEP in evpn.vtep.
The cluster-manager VTEP controller accepts the VTEP, and the EVPN node
controller writes each node's tunnel endpoint addresses to the node's
k8s.ovn.org/vteps annotation (go-controller/pkg/node/controllers/evpn). A VNI
identifies one MAC-VRF or IP-VRF and must not be reused.
"""

import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail


class EVPNVTEPValidation(ConsistencyValidation):
    """Find EVPN networks and nodes without a usable VTEP, and reused VNIs."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "evpn_vtep_validation"
        self.description = "Find EVPN networks without an accepted VTEP, nodes without a VTEP address, reused VNIs"
        self.severity = "CRITICAL"
        self.threshold = 0
        self.category = "feature"

    def get_query_string(self) -> str:
        return """
        MATCH (c:ClusterUserDefinedNetwork {transport: 'EVPN'})
        OPTIONAL MATCH (c)-[:USES_VTEP]->(v:VTEP)
        WITH c, v WHERE v IS NULL OR NOT v.accepted
        RETURN 'vtep_unusable' AS issue_type, c.name AS name, c.evpn_vtep AS vtep, '' AS node
        UNION
        MATCH (c:ClusterUserDefinedNetwork {transport: 'EVPN'})-[:USES_VTEP]->(v:VTEP {accepted: true})
        MATCH (n:Node)
        WHERE NOT EXISTS { MATCH (n)-[:HAS_VTEP_ADDRESS]->(v) }
        RETURN 'node_without_address' AS issue_type, c.name AS name, v.name AS vtep, n.name AS node
        UNION
        MATCH (a:ClusterUserDefinedNetwork), (b:ClusterUserDefinedNetwork)
        WHERE a.name < b.name
          AND any(vni IN [a.mac_vrf_vni, a.ip_vrf_vni] WHERE vni IS NOT NULL AND vni IN [b.mac_vrf_vni, b.ip_vrf_vni])
        RETURN 'duplicate_vni' AS issue_type, a.name + ', ' + b.name AS name, '' AS vtep, '' AS node
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        violations = []
        for record in cypher_results:
            issue, name = record.get("issue_type", ""), record.get("name", "")
            vtep, node = record.get("vtep", "") or "", record.get("node", "") or ""
            if issue == "vtep_unusable":
                text = f"EVPN network '{name}' uses VTEP '{vtep}', which is missing or not accepted"
                steps = f"""1. Check the VTEP and its Accepted condition:
   kubectl get vtep {vtep} -o yaml
2. Check the network's evpn section:
   kubectl get clusteruserdefinednetwork {name} -o yaml"""
            elif issue == "node_without_address":
                text = f"Node '{node}' has no address for VTEP '{vtep}' used by EVPN network '{name}'"
                steps = f"""1. Check the node annotation the EVPN node controller writes:
   kubectl get node {node} -o jsonpath='{{.metadata.annotations.k8s\\.ovn\\.org/vteps}}'
2. For an Unmanaged VTEP, the node needs an address inside the VTEP CIDRs:
   kubectl get vtep {vtep} -o jsonpath='{{.spec.cidrs}}'
3. Look for EVPN errors in the node's ovnkube-controller log:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={node}
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep -i evpn"""
            else:
                text = f"EVPN networks {name} use the same VNI"
                steps = """1. Compare the VNIs of the networks:
   kubectl get clusteruserdefinednetworks -o yaml | grep -n vni"""
            violations.append(ViolationDetail(
                issue=text,
                resource_type="ClusterUserDefinedNetwork",
                resource_name=name,
                remediation=f"""{text}.

{steps}
""",
                metadata={"issue_type": issue, "vtep": vtep, "node": node}
            ))
        return violations
