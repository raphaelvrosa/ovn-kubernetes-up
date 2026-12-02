#!/usr/bin/env python3
# ABOUT: Validation: port groups with too many ACLs, port groups whose owning policy or namespace
# ABOUT: is gone, and policy port group members the policy no longer selects. Uses [:MEMBER_OF].
"""
PortGroup Consistency Validation
================================
Detects port groups that are too large or out of step with Kubernetes.

Use Case: Variant of UC11 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Checks, using the k8s.ovn.org/owner-type and k8s.ovn.org/name external IDs:
- excessive_acls: more than 1000 ACLs on one port group (a scale heuristic).
- stale_owner: a NetworkPolicy port group (name <ns>:<policy>) whose policy
  is not in the cluster, or a Namespace / NetpolNamespace port group (name
  <ns>) whose namespace is not; the controller should have deleted it.
- unselected_member: a port in a NetworkPolicy port group whose pod the
  policy's podSelector no longer selects.

Empty port groups and port groups without ACLs are normal (namespace port
groups, the default-deny egress group of an ingress-only policy, zones
without local pods) and are not reported.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import PerformanceValidation, ViolationDetail
from typing import List

ACL_LIMIT = 1000


class PortGroupConsistencyValidation(PerformanceValidation):
    """Detect oversized and stale port groups."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "port_group_consistency_validation"
        self.description = "Find port groups with excessive ACLs, a missing owner, or members their policy does not select"
        self.severity = "WARNING"
        self.threshold = 10
        self.acl_limit = ACL_LIMIT

    def get_query_string(self) -> str:
        """Find port groups with one of the three issues."""
        return f"""
        MATCH (pg:PortGroup)-[:HAS_ACL]->(acl:ACL)
        WITH pg, count(acl) AS acl_count
        WHERE acl_count > {ACL_LIMIT}
        RETURN 'excessive_acls' AS issue_type, pg.uuid AS pg_uuid, pg.name AS pg_name, pg.zone AS zone,
               pg.owner_type AS owner_type, pg.owner_name AS owner_name, toString(acl_count) AS detail
        UNION
        MATCH (pg:PortGroup)
        WHERE (pg.owner_type = 'NetworkPolicy'
               AND NOT EXISTS {{ MATCH (np:NetworkPolicy) WHERE pg.owner_name = np.namespace + ':' + np.name }})
           OR (pg.owner_type IN ['Namespace', 'NetpolNamespace']
               AND NOT EXISTS {{ MATCH (:Namespace {{name: pg.owner_name}}) }})
        RETURN 'stale_owner' AS issue_type, pg.uuid AS pg_uuid, pg.name AS pg_name, pg.zone AS zone,
               pg.owner_type AS owner_type, pg.owner_name AS owner_name, '' AS detail
        UNION
        MATCH (pod:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)-[:MEMBER_OF]->(pg:PortGroup {{owner_type: 'NetworkPolicy'}})
        MATCH (np:NetworkPolicy)
        WHERE pg.owner_name = np.namespace + ':' + np.name
          AND NOT EXISTS {{ MATCH (np)-[:SELECTS]->(pod) }}
        RETURN 'unselected_member' AS issue_type, pg.uuid AS pg_uuid, pg.name AS pg_name, pg.zone AS zone,
               pg.owner_type AS owner_type, pg.owner_name AS owner_name,
               pod.namespace + '/' + pod.name AS detail
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            issue_type = record.get("issue_type", "")
            pg_name = record.get("pg_name", "")
            zone = record.get("zone", "")
            owner_type = record.get("owner_type", "")
            owner_name = record.get("owner_name", "")
            detail = record.get("detail", "")

            if issue_type == "excessive_acls":
                issue = f"PortGroup '{pg_name}' ({owner_type} {owner_name}) in zone '{zone}' has {detail} ACLs"
                fix = "3. Consider consolidating the NetworkPolicies of that namespace."
            elif issue_type == "stale_owner":
                issue = (f"PortGroup '{pg_name}' in zone '{zone}' belongs to {owner_type} '{owner_name}', "
                         "which does not exist")
                fix = "3. OVN-Kubernetes deletes the port group with its owner; a stale one points at a failed cleanup."
            else:
                issue = (f"Pod '{detail}' is in PortGroup '{pg_name}' of NetworkPolicy '{owner_name}' in zone "
                         f"'{zone}' but the policy does not select it")
                fix = f"3. Compare the pod's labels with the policy's podSelector:\n   kubectl get pod -n {detail.split('/')[0]} {detail.split('/')[-1]} --show-labels"

            namespace = owner_name.split(":")[0]
            violations.append(ViolationDetail(
                issue=issue,
                resource_type="PortGroup",
                resource_name=pg_name,
                resource_uuid=record.get("pg_uuid", ""),
                namespace=namespace,
                remediation=f"""{issue}.

1. Inspect the port group in that zone (ovnkube-node pod on node {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl list Port_Group {pg_name}
2. Look for errors about the owner in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}'
{fix}
""",
                metadata={"issue_type": issue_type, "owner_type": owner_type, "owner_name": owner_name,
                          "zone": zone, "detail": detail}
            ))

        return violations
