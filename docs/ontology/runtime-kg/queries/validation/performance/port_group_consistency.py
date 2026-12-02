#!/usr/bin/env python3
# ABOUT: Validation: port groups with too many ACLs, or ACLs without ports (disabled:
# ABOUT: port group membership is not extracted as relationships).
"""
PortGroup Consistency Validation
================================
Detects PortGroups with excessive ACL counts or inconsistent membership.

Use Case: Variant of UC11 from RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
Invariant: PortGroups should have reasonable ACL counts (< 1000)

Common causes:
- Too many NetworkPolicies in namespace
- ACL cleanup not happening
- PortGroup explosion from label combinations
- Controller bug not pruning old ACLs
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import PerformanceValidation, ViolationDetail
from typing import List


class PortGroupConsistencyValidation(PerformanceValidation):
    """Detect PortGroups with performance issues."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "port_group_consistency_validation"
        self.description = "Find PortGroups with excessive ACLs or inconsistencies"
        self.severity = "WARNING"
        self.threshold = 10
        self.acl_limit = 1000  # Arbitrary threshold for "excessive"

    def get_query_string(self) -> str:
        """
        Find PortGroups with issues:
        1. Excessive ACL counts (> 1000 ACLs)
        2. No ports (empty PortGroup)
        3. No ACLs (PortGroup with no rules)
        """
        return """
        MATCH (pg:PortGroup)
        OPTIONAL MATCH (pg)-[:HAS_ACL]->(acl:ACL)
        OPTIONAL MATCH (lsp:LogicalSwitchPort)-[:MEMBER_OF]->(pg)
        WITH pg,
             count(DISTINCT acl) AS acl_count,
             count(DISTINCT lsp) AS port_count,
             collect(DISTINCT acl.uuid)[0..10] AS sample_acls
        WHERE acl_count > 1000
           OR (acl_count = 0 AND port_count > 0)
           OR (port_count = 0 AND acl_count > 0)
        RETURN pg.uuid AS pg_uuid,
               pg.name AS pg_name,
               pg.external_ids AS external_ids,
               acl_count,
               port_count,
               sample_acls
        LIMIT 50
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            pg_uuid = record.get("pg_uuid", "")
            pg_name = record.get("pg_name", "")
            external_ids = record.get("external_ids", {})
            acl_count = record.get("acl_count", 0)
            port_count = record.get("port_count", 0)
            sample_acls = record.get("sample_acls", [])

            # Determine issue type
            if acl_count > self.acl_limit:
                issue_type = "excessive_acls"
                issue = f"PortGroup '{pg_name}' has {acl_count} ACLs (exceeds {self.acl_limit} threshold)"
                severity = "WARNING"
            elif acl_count == 0 and port_count > 0:
                issue_type = "no_acls"
                issue = f"PortGroup '{pg_name}' has {port_count} ports but no ACLs"
                severity = "INFO"
            elif port_count == 0 and acl_count > 0:
                issue_type = "no_ports"
                issue = f"PortGroup '{pg_name}' has {acl_count} ACLs but no ports (orphaned)"
                severity = "WARNING"
            else:
                continue  # Skip if no issues

            # Extract namespace from external_ids
            namespace = ""
            if isinstance(external_ids, dict):
                namespace = external_ids.get("k8s.ovn.org/namespace", "")

            violation = ViolationDetail(
                issue=issue,
                resource_type="PortGroup",
                resource_name=pg_name,
                resource_uuid=pg_uuid,
                namespace=namespace,
                remediation=f"""PortGroup '{pg_name}' has consistency or performance issues.

Issue Type: {issue_type}
ACL Count: {acl_count}
Port Count: {port_count}

Investigation:
1. Check PortGroup details:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl find Port_Group name={pg_name}

2. List ACLs in PortGroup:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl list ACL | grep {pg_uuid}

3. Check NetworkPolicies in namespace:
   oc get networkpolicy -n {namespace if namespace else '<unknown>'}

4. Check if PortGroup is referenced:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl --columns=name,ports list Port_Group {pg_uuid}

Analysis:
- Excessive ACLs (>{self.acl_limit}): Can degrade OVS flow processing performance.
  This typically happens with many NetworkPolicies in a namespace.

- PortGroup with no ACLs: May indicate NetworkPolicy not fully applied yet, or
  a transient state during policy updates. Usually resolves automatically.

- PortGroup with no ports: Orphaned PortGroup from deleted Pods. Should be
  cleaned up by controller but may need manual intervention.

Resolution:
- For excessive ACLs: Review NetworkPolicy design - consider consolidating policies
- For orphaned PortGroups: Verify cleanup logic in ovnkube-master
- Check ovnkube-master logs for errors:
  oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep "PortGroup.*{pg_name}"
""",
                metadata={{
                    "acl_count": acl_count,
                    "port_count": port_count,
                    "issue_type": issue_type,
                    "sample_acls": sample_acls[:5],  # First 5 ACL UUIDs
                    "external_ids": external_ids
                }}
            )
            violations.append(violation)

        return violations
