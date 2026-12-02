#!/usr/bin/env python3
# ABOUT: Validation: pairs of UserDefinedNetworks whose subnets overlap,
# ABOUT: checked in Python with the ipaddress module.
"""
UDN Subnets Must Not Overlap Validation
========================================
Detects UDNs with overlapping subnet ranges.

Invariant: UDN subnets should not overlap to prevent routing conflicts

Overlapping subnets between UDNs can cause:
- Ambiguous routing decisions
- IP address conflicts
- Pods unable to communicate across UDNs (if ClusterNetworkConnect enabled)
- Unpredictable traffic flows

Common causes of violations:
- Copy-paste errors when creating UDN manifests
- Reusing subnet ranges from deleted UDNs
- Misconfigured CIDR blocks
- Lack of IP address management (IPAM) coordination
"""

import sys
from pathlib import Path
import ipaddress

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class UDNSubnetsMustNotOverlapValidation(InvariantValidation):
    """Detect UDNs with overlapping subnet ranges."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "udn_subnets_must_not_overlap"
        self.description = "Verify UDN subnets do not overlap"
        self.severity = "WARNING"  # Overlaps cause routing issues but may not break everything
        self.threshold = 0  # Any overlap should be flagged
        self.remediation_template = """
UDN subnet overlap detected:
1. Review UDN subnet allocations across all namespaces
2. Choose non-overlapping CIDR blocks for each UDN
3. Update UDN spec with new subnet
4. Consider using an IPAM system for subnet allocation
5. Document subnet allocations to prevent future conflicts
"""

    def get_query_string(self) -> str:
        """
        Find UDNs with overlapping subnets.

        Returns pairs of UDNs for manual subnet overlap checking.
        Cypher cannot do CIDR overlap calculations natively.
        """
        return """
        MATCH (udn1:UserDefinedNetwork)
        MATCH (udn2:UserDefinedNetwork)
        WHERE udn1.namespace + '/' + udn1.name < udn2.namespace + '/' + udn2.name
          AND size(udn1.subnets) > 0
          AND size(udn2.subnets) > 0
        RETURN udn1.namespace AS namespace1,
               udn1.name AS name1,
               udn1.subnets AS subnets1,
               udn2.namespace AS namespace2,
               udn2.name AS name2,
               udn2.subnets AS subnets2
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results and check for actual subnet overlaps."""
        violations = []

        for record in cypher_results:
            namespace1 = record.get("namespace1", "")
            name1 = record.get("name1", "")
            subnets1 = record.get("subnets1", [])
            namespace2 = record.get("namespace2", "")
            name2 = record.get("name2", "")
            subnets2 = record.get("subnets2", [])

            # Check for actual overlap using Python ipaddress library
            overlap_found, overlapping_pairs = self._check_subnet_overlap(subnets1, subnets2)

            if overlap_found:
                overlap_details = "\n".join([
                    f"  - {subnet1} overlaps with {subnet2}"
                    for subnet1, subnet2 in overlapping_pairs
                ])

                violation = ViolationDetail(
                    issue=f"UDN subnet overlap: '{namespace1}/{name1}' and '{namespace2}/{name2}'",
                    resource_type="UserDefinedNetwork",
                    resource_name=f"{name1} + {name2}",
                    namespace=f"{namespace1}, {namespace2}",
                    remediation=f"""Overlapping subnets detected between UDNs.

UDN 1: {namespace1}/{name1}
  Subnets: {', '.join(subnets1)}

UDN 2: {namespace2}/{name2}
  Subnets: {', '.join(subnets2)}

Overlaps:
{overlap_details}

Resolution:
1. Review both UDN configurations:
   kubectl get udn {name1} -n {namespace1} -o yaml
   kubectl get udn {name2} -n {namespace2} -o yaml

2. Choose non-overlapping CIDR blocks:
   - Option A: Change {name1} subnet to a different range
   - Option B: Change {name2} subnet to a different range

3. Update UDN spec:
   kubectl edit udn {name1} -n {namespace1}
   # OR
   kubectl edit udn {name2} -n {namespace2}

4. Verify no other UDNs use the new subnet range

5. Document subnet allocations to prevent future conflicts
""",
                    metadata={
                        "udn1": f"{namespace1}/{name1}",
                        "udn1_subnets": subnets1,
                        "udn2": f"{namespace2}/{name2}",
                        "udn2_subnets": subnets2,
                        "overlapping_pairs": [
                            {"subnet1": s1, "subnet2": s2}
                            for s1, s2 in overlapping_pairs
                        ]
                    }
                )
                violations.append(violation)

        return violations

    def _check_subnet_overlap(self, subnets1: List[str], subnets2: List[str]) -> tuple:
        """
        Check if any subnets in two lists overlap.

        Args:
            subnets1: List of CIDR strings for first UDN
            subnets2: List of CIDR strings for second UDN

        Returns:
            Tuple of (overlap_found: bool, overlapping_pairs: List[Tuple[str, str]])
        """
        overlapping_pairs = []

        for subnet1_str in subnets1:
            for subnet2_str in subnets2:
                try:
                    subnet1 = ipaddress.ip_network(subnet1_str, strict=False)
                    subnet2 = ipaddress.ip_network(subnet2_str, strict=False)

                    # Check if subnets overlap
                    if subnet1.overlaps(subnet2):
                        overlapping_pairs.append((subnet1_str, subnet2_str))

                except (ValueError, ipaddress.AddressValueError) as e:
                    # Invalid CIDR format - skip this pair
                    # Could add logging here if needed
                    continue

        return (len(overlapping_pairs) > 0, overlapping_pairs)
