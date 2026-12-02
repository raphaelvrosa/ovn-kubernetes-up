#!/usr/bin/env python3
# ABOUT: Validation: load balancer backends that are neither a pod's port address nor a node address.
# ABOUT: Uses LoadBalancer.backend_ips, (:LogicalSwitchPort)-[:BACKEND_FOR]->(:LoadBalancer) and Node IPs.
"""
LoadBalancer Backend Validation
===============================
Detects load balancer backends that point at nothing in the cluster.

Invariant: every backend IP in a Load_Balancer's vips is one of
- the address of a pod's logical switch port ([:BACKEND_FOR]),
- a node InternalIP (endpoints of host-network pods, such as kube-apiserver),
- a node's host masquerade IP, which a gateway router load balancer uses in
  place of an endpoint on the node itself (makeNodeRouterTargetIPs).

EndpointSlices are not in the must-gather, so the check cannot tell whether a
backend is still a ready endpoint, only whether it still exists.

Common causes:
- Pod deleted but the load balancer not updated
- Services controller lagging behind endpoint changes
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import ConsistencyValidation, ViolationDetail
from typing import List


class LoadBalancerBackendValidation(ConsistencyValidation):
    """Detect load balancer backends that match no pod port or node."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "load_balancer_backend_validation"
        self.description = "Find LoadBalancer backends that are neither a pod port address nor a node address"
        self.severity = "WARNING"
        self.threshold = 5

    def get_query_string(self) -> str:
        """Find (load balancer, backend IP) pairs that resolve to nothing."""
        return """
        MATCH (lb:LoadBalancer)
        UNWIND lb.backend_ips AS ip
        WITH lb, ip
        WHERE NOT EXISTS {
            MATCH (:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)-[:BACKEND_FOR]->(lb)
            WHERE ip IN lsp.ips
          }
          AND NOT EXISTS {
            MATCH (n:Node)
            WHERE ip IN n.internalIPs OR ip IN n.hostMasqueradeIPs
          }
        RETURN lb.uuid AS lb_uuid,
               lb.name AS lb_name,
               lb.owner AS owner,
               lb.zone AS zone,
               ip AS backend_ip
        ORDER BY lb_name, zone, backend_ip
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            lb_name = record.get("lb_name", "")
            owner = record.get("owner", "")
            zone = record.get("zone", "")
            backend_ip = record.get("backend_ip", "")
            namespace, _, service = owner.partition("/")

            violations.append(ViolationDetail(
                issue=f"LoadBalancer '{lb_name}' in zone '{zone}' has backend {backend_ip}, which is no pod or node",
                resource_type="LoadBalancer",
                resource_name=lb_name,
                resource_uuid=record.get("lb_uuid", ""),
                namespace=namespace,
                remediation=f"""Backend {backend_ip} of {lb_name} (zone {zone}) matches no pod port or node.

1. Compare with the Service's endpoints:
   kubectl get endpointslices -n {namespace or '<namespace>'} -l kubernetes.io/service-name={service or '<service>'} -o wide
2. Check the load balancer in that zone (ovnkube-node pod on node {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl list Load_Balancer {record.get("lb_uuid", "")}
3. Look for service sync errors in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{owner}'
""",
                metadata={"owner": owner, "zone": zone, "backend_ip": backend_ip}
            ))

        return violations
