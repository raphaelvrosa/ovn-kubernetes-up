#!/usr/bin/env python3
# ABOUT: Validation: zones of a multi-zone cluster where a Layer3 user defined network has its node
# ABOUT: switch but no transit switch. Uses Node names, NADs, [:BELONGS_TO_UDN] and switch zones.
"""
Transit Switch Required for Multi-Node UDN Validation
======================================================
Detects Layer3 networks that cannot reach other zones from one zone.

Invariant: in interconnect mode the zone controller of a Layer3 network
creates, in its zone, the node switch <prefix><node> and the transit switch
<prefix>transit_switch (zone_ic_handler.go, getTransitSwitchName), where
<prefix> is the network name with '-' and '/' replaced by '.' followed by '_'
(GetUserDefinedNetworkPrefix). Pods reach other zones only through the
transit switch, so a zone that has the node switch but not the transit
switch cuts its pods off from the rest of the network.

The check applies when the graph holds more than one zone (an interconnect
cluster). Layer2 networks are not checked: their topology has no
transit_switch.

Common causes:
- The network controller in that zone failed during setup
- The transit switch was deleted
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class TransitSwitchRequiredMultiNodeValidation(InvariantValidation):
    """Detect zones where a Layer3 UDN has a node switch but no transit switch."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "transit_switch_required_multi_node"
        self.description = "Verify every zone of a multi-zone cluster has the transit switch of each Layer3 UDN"
        self.severity = "CRITICAL"  # No transit switch = no cross-node communication
        self.threshold = 0

    def get_query_string(self) -> str:
        """Find (network, zone) pairs with a node switch and no transit switch."""
        return """
        MATCH (any:LogicalSwitch)
        WITH count(DISTINCT any.zone) AS zones
        WHERE zones > 1
        MATCH (nad:NetworkAttachmentDefinition {topology: 'layer3'})
        WITH DISTINCT nad.network_name AS network_name,
             replace(replace(nad.network_name, '-', '.'), '/', '.') + '_' AS prefix
        MATCH (node:Node)
        MATCH (node_ls:LogicalSwitch {name: prefix + node.name})
        WHERE NOT EXISTS {
            MATCH (:LogicalSwitch {name: prefix + 'transit_switch', zone: node_ls.zone})
          }
        RETURN network_name,
               node.name AS node_name,
               node_ls.zone AS zone,
               prefix + 'transit_switch' AS expected_transit_switch
        ORDER BY network_name, zone
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            network_name = record.get("network_name", "")
            node = record.get("node_name", "")
            zone = record.get("zone", "")
            expected = record.get("expected_transit_switch", "")

            violations.append(ViolationDetail(
                issue=f"Layer3 network '{network_name}' has no transit switch in zone '{zone}' - "
                      f"pods on {node} cannot reach other nodes",
                resource_type="LogicalSwitch",
                resource_name=expected,
                remediation=f"""Zone {zone} has the node switch of {network_name} but not {expected}.

1. List the network's switches in that zone (ovnkube-node pod on node {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl ls-list
2. Look for errors about the network in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{network_name}'
""",
                metadata={"network_name": network_name, "node": node, "zone": zone,
                          "expected_transit_switch": expected}
            ))

        return violations
