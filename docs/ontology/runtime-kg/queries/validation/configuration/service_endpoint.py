#!/usr/bin/env python3
# ABOUT: Validation: Services with a cluster IP that have no OVN load balancer in some zone.
# ABOUT: Uses Service.type, Service.clusterIP and (:Service)-[:HAS_LOAD_BALANCER]->(:LoadBalancer).
"""
Service Endpoint Validation
===========================
Detects Services that OVN does not implement in a zone.

Invariant: the services controller of every zone creates load balancers
(k8s.ovn.org/kind=Service, k8s.ovn.org/owner=<namespace>/<name>) for every
Service of type ClusterIP, NodePort or LoadBalancer whose cluster IP is set,
also when it has no endpoints. Headless Services (clusterIP None) and
ExternalName Services get none (syncServiceForNetwork in
go-controller/pkg/ovn/controller/services).

Common causes:
- The zone's ovnkube-controller failed to sync the Service
- The zone's controller is not running or is behind
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class ServiceEndpointValidation(InvariantValidation):
    """Detect Services without a load balancer in a zone."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "service_endpoint_validation"
        self.description = "Find Services with a cluster IP that have no OVN load balancer in a zone"
        self.severity = "WARNING"
        self.threshold = 3
        self.category = "configuration"

    def get_query_string(self) -> str:
        """Find (Service, zone) pairs without a load balancer."""
        return """
        MATCH (ls:LogicalSwitch)
        WITH DISTINCT ls.zone AS zone
        MATCH (svc:Service)
        WHERE svc.type IN ['ClusterIP', 'NodePort', 'LoadBalancer']
          AND NOT svc.clusterIP IN ['', 'None']
          AND NOT EXISTS {
            MATCH (svc)-[:HAS_LOAD_BALANCER]->(:LoadBalancer {zone: zone})
          }
        RETURN svc.name AS service_name,
               svc.namespace AS namespace,
               svc.type AS service_type,
               zone
        ORDER BY namespace, service_name, zone
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            service_name = record.get("service_name", "")
            namespace = record.get("namespace", "")
            zone = record.get("zone", "")

            violations.append(ViolationDetail(
                issue=f"Service '{namespace}/{service_name}' has no OVN load balancer in zone '{zone}'",
                resource_type="Service",
                resource_name=service_name,
                namespace=namespace,
                remediation=f"""Service {namespace}/{service_name} is not implemented in zone {zone}.

1. Check the Service:
   kubectl get service {service_name} -n {namespace} -o yaml
2. Look for its load balancers in that zone (ovnkube-node pod on node {zone}:
   kubectl -n ovn-kubernetes get pods -l app=ovnkube-node --field-selector spec.nodeName={zone}):
   kubectl -n ovn-kubernetes exec <pod> -c nb-ovsdb -- ovn-nbctl find Load_Balancer 'external_ids:"k8s.ovn.org/owner"="{namespace}/{service_name}"'
3. Look for sync errors in that pod's controller log:
   kubectl -n ovn-kubernetes logs <pod> -c ovnkube-controller | grep '{namespace}/{service_name}'
""",
                metadata={"service_type": record.get("service_type", ""), "zone": zone}
            ))

        return violations
