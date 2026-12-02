#!/usr/bin/env python3
# ABOUT: Validation: Nodes without a Chassis, Chassis without a Node, and Chassis whose name is not
# ABOUT: the node's k8s.ovn.org/node-chassis-id. Uses (:Chassis)-[:RUNS_ON]->(:Node) by hostname.
"""
Chassis-Node Mapping Validation
===============================
Detects mismatches between SBDB Chassis rows and Kubernetes Nodes.

Invariants:
- Every Node has a Chassis whose hostname is the node name, in at least one
  zone's SBDB. In interconnect mode each zone's SBDB holds its own chassis
  and a remote copy (other_config is-remote=true) of every other node's.
- Every Chassis hostname is a Node name.
- A Chassis's name (the OVS system-id) equals the k8s.ovn.org/node-chassis-id
  annotation of its Node; a different name is a chassis left over from
  before the node was rebuilt.

Common causes:
- ovn-controller or ovnkube-node not running on the node
- Node deleted or re-created while its old Chassis stayed in the SBDB
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List

LOOKUP_POD = """   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={node}"""


class ChassisNodeMappingValidation(ConsistencyValidation):
    """Detect Nodes without Chassis, Chassis without Nodes and stale Chassis names."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "chassis_node_mapping_validation"
        self.description = "Find Node-Chassis mapping inconsistencies"
        self.severity = "WARNING"
        self.threshold = 0
        self.category = "infrastructure"

    def get_query_string(self) -> str:
        """Find the three kinds of mismatch."""
        return """
        MATCH (node:Node)
        WHERE NOT EXISTS { MATCH (:Chassis)-[:RUNS_ON]->(node) }
        RETURN 'node_without_chassis' AS issue_type, node.name AS node_name, node.ready AS node_ready,
               '' AS chassis_name, '' AS zone
        UNION
        MATCH (chassis:Chassis)
        WHERE NOT EXISTS { MATCH (chassis)-[:RUNS_ON]->(:Node) }
        RETURN 'chassis_without_node' AS issue_type, chassis.hostname AS node_name, NULL AS node_ready,
               chassis.name AS chassis_name, chassis.zone AS zone
        UNION
        MATCH (chassis:Chassis)-[:RUNS_ON]->(node:Node)
        WHERE node.chassisID <> '' AND chassis.name <> node.chassisID
        RETURN 'chassis_id_mismatch' AS issue_type, node.name AS node_name, node.ready AS node_ready,
               chassis.name AS chassis_name, chassis.zone AS zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            issue_type = record.get("issue_type", "")
            node = record.get("node_name", "") or ""
            chassis = record.get("chassis_name", "") or ""
            zone = record.get("zone", "") or ""

            if issue_type == "node_without_chassis":
                violations.append(ViolationDetail(
                    issue=f"Node '{node}' has no Chassis in any SBDB",
                    resource_type="Node",
                    resource_name=node,
                    remediation=f"""Node {node} (Ready: {record.get('node_ready')}) has no OVN chassis.

1. Find the ovnkube-node pod on the node and check that it runs:
{LOOKUP_POD.format(node=node)}
2. Check ovn-controller, which registers the chassis:
   kubectl -n ovn-kubernetes logs <pod> -c ovn-controller
3. List the chassis that pod's SBDB knows:
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl list Chassis
""",
                    metadata={"issue_type": issue_type, "node_ready": record.get("node_ready")}
                ))
            elif issue_type == "chassis_without_node":
                violations.append(ViolationDetail(
                    issue=f"Chassis '{chassis}' (hostname '{node}') in zone '{zone}' has no Node",
                    resource_type="Chassis",
                    resource_name=chassis,
                    remediation=f"""Chassis {chassis} in zone {zone} names host {node}, which is not a Node.

1. Check whether the node was deleted or renamed:
   kubectl get nodes
2. Inspect the chassis in that zone (ovnkube-node pod on node {zone}):
{LOOKUP_POD.format(node=zone)}
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl list Chassis {chassis}
3. Look for node deletion handling in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{node}'
""",
                    metadata={"issue_type": issue_type, "zone": zone}
                ))
            else:
                violations.append(ViolationDetail(
                    issue=(f"Chassis '{chassis}' of node '{node}' in zone '{zone}' does not match the node's "
                           "k8s.ovn.org/node-chassis-id"),
                    resource_type="Chassis",
                    resource_name=chassis,
                    remediation=f"""Chassis {chassis} in zone {zone} is not the chassis node {node} reports.

1. Compare with the node annotation:
   kubectl get node {node} -o jsonpath='{{.metadata.annotations.k8s\\.ovn\\.org/node-chassis-id}}'
2. List the chassis rows for the host in that zone (ovnkube-node pod on node {zone}):
{LOOKUP_POD.format(node=zone)}
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-sbctl find Chassis hostname={node}
3. Look for errors about the node in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{node}'
""",
                    metadata={"issue_type": issue_type, "zone": zone}
                ))

        return violations
