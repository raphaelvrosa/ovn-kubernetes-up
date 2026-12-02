#!/usr/bin/env python3
# ABOUT: Validation: Nodes without a Chassis and Chassis without a Node (disabled: the
# ABOUT: Kubernetes extractor does not extract Nodes).
"""
Chassis-Node Mapping Validation
===============================
Detects mismatches between Chassis in SBDB and Nodes in Kubernetes.

Invariant: Every active Node should have a corresponding Chassis in SBDB

Common causes:
- ovn-controller not running on Node
- Chassis registration failed
- Node joined but OVN not initialized
- Node deleted but Chassis still in SBDB
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class ChassisNodeMappingValidation(ConsistencyValidation):
    """Detect Nodes without Chassis or Chassis without Nodes."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "chassis_node_mapping_validation"
        self.description = "Find Node-Chassis mapping inconsistencies"
        self.severity = "WARNING"
        self.threshold = 0
        self.category = "infrastructure"

    def get_query_string(self) -> str:
        """
        Find two types of mismatches:
        1. Nodes without Chassis (OVN not initialized)
        2. Chassis without Nodes (stale Chassis)
        """
        return """
        // Find Nodes without Chassis
        MATCH (node:Node)
        WHERE NOT EXISTS {
            MATCH (chassis:Chassis {name: node.name})
        }
        RETURN 'node_without_chassis' AS issue_type,
               node.name AS node_name,
               node.status AS node_status,
               NULL AS chassis_name,
               NULL AS chassis_hostname

        UNION

        // Find Chassis without Nodes
        MATCH (chassis:Chassis)
        WHERE NOT EXISTS {
            MATCH (node:Node {name: chassis.name})
        }
        AND NOT EXISTS {
            MATCH (node:Node {name: chassis.hostname})
        }
        RETURN 'chassis_without_node' AS issue_type,
               NULL AS node_name,
               NULL AS node_status,
               chassis.name AS chassis_name,
               chassis.hostname AS chassis_hostname
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            issue_type = record.get("issue_type", "")
            node_name = record.get("node_name", "")
            node_status = record.get("node_status", {})
            chassis_name = record.get("chassis_name", "")
            chassis_hostname = record.get("chassis_hostname", "")

            if issue_type == "node_without_chassis":
                # Extract node ready status
                node_ready = "Unknown"
                if isinstance(node_status, dict):
                    conditions = node_status.get("conditions", [])
                    for condition in conditions:
                        if isinstance(condition, dict) and condition.get("type") == "Ready":
                            node_ready = condition.get("status", "Unknown")
                            break

                violation = ViolationDetail(
                    issue=f"Node '{node_name}' has no corresponding Chassis in SBDB",
                    resource_type="Node",
                    resource_name=node_name,
                    remediation=f"""Node '{node_name}' exists but has no Chassis registration in OVN SBDB.

Node Ready Status: {node_ready}

Investigation:
1. Check if ovn-controller is running on the node:
   oc get pods -n ovn-kubernetes -l app=ovnkube-node --field-selector spec.nodeName={node_name}

2. Check ovn-controller logs on the node:
   oc logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovn-controller

3. Check if Chassis exists with different name:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl list Chassis

4. Verify OVN configuration on node:
   oc exec ovnkube-node-xxxxx -- ovs-vsctl get open_vswitch . external_ids:system-id

5. Check if node is cordoned or NotReady:
   oc get node {node_name}

Common Causes:
- ovn-controller pod not running or in CrashLoopBackOff
- OVS/OVN not initialized on node yet (transient during node bootstrap)
- Node just joined cluster and OVN setup pending
- Network connectivity issue between node and SBDB

Resolution:
- If node is Ready but no Chassis: Check ovn-controller logs for errors
- If node is NotReady: Address node readiness issues first
- If node just joined: Wait for ovnkube-node initialization to complete
- Restart ovnkube-node pod if Chassis registration stuck
""",
                    metadata={
                        "issue_type": "node_without_chassis",
                        "node_ready": node_ready,
                        "node_status": node_status
                    }
                )
            else:  # chassis_without_node
                violation = ViolationDetail(
                    issue=f"Chassis '{chassis_name}' has no corresponding Node in Kubernetes",
                    resource_type="Chassis",
                    resource_name=chassis_name,
                    remediation=f"""Chassis '{chassis_name}' exists in SBDB but no matching Node found.

Chassis Hostname: {chassis_hostname or 'N/A'}

Investigation:
1. Check if node was deleted:
   oc get node {chassis_name}
   oc get node {chassis_hostname or chassis_name}

2. Check Chassis details:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl find Chassis name={chassis_name}

3. List all nodes:
   oc get nodes

4. Check if PortBindings still reference this Chassis:
   oc exec ovnkube-master-xxxxx -- ovn-sbctl find Port_Binding chassis={chassis_name}

Common Causes:
- Node was deleted but Chassis not cleaned up from SBDB
- Node renamed but Chassis still has old name
- Stale Chassis from previous cluster lifecycle

Resolution:
- If node was deleted and no PortBindings reference this Chassis:
  Manually delete stale Chassis (usually auto-cleaned after timeout):
  oc exec ovnkube-master-xxxxx -- ovn-sbctl chassis-del {chassis_name}

- If PortBindings still reference this Chassis:
  Investigate why Pods are bound to deleted node before cleanup

- Check ovn-northd logs for cleanup errors:
  oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep "Chassis.*{chassis_name}"
""",
                    metadata={
                        "issue_type": "chassis_without_node",
                        "chassis_hostname": chassis_hostname
                    }
                )

            violations.append(violation)

        return violations
