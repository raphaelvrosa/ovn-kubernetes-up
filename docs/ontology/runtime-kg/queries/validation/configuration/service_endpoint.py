#!/usr/bin/env python3
# ABOUT: Validation: Services without an OVN load balancer (disabled: needs a
# ABOUT: Service to LoadBalancer relationship the extractors do not emit).
"""
Service Endpoint Validation
===========================
Detects Services with selectors that don't match any Pods.

Invariant: Service selectors should match at least one running Pod

Common causes:
- Service created before Pods
- Label mismatch between Service and Pods
- Pods in CrashLoopBackOff/Error state
- Service misconfiguration
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from queries.validation.base import InvariantValidation, ViolationDetail
from typing import List


class ServiceEndpointValidation(InvariantValidation):
    """Detect Services without matching Pods."""

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "service_endpoint_validation"
        self.description = "Find Services with no matching Pod endpoints"
        self.severity = "WARNING"
        self.threshold = 3
        self.category = "configuration"

    def get_query_string(self) -> str:
        """
        Find Services that don't have corresponding LoadBalancers in OVN.

        Note: This is a simplified check. In production, we'd parse the
        Service selector and match against Pod labels.
        """
        return """
        MATCH (svc:Service)
        WHERE svc.namespace IS NOT NULL
          AND svc.spec IS NOT NULL
          AND NOT EXISTS {
            MATCH (svc)-[:HAS_LOAD_BALANCER]->(:LoadBalancer)
          }
        RETURN svc.name AS service_name,
               svc.namespace AS namespace,
               svc.spec AS spec,
               svc.type AS service_type
        LIMIT 100
        """

    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """Parse Cypher results into violations."""
        violations = []

        for record in cypher_results:
            service_name = record.get("service_name", "")
            namespace = record.get("namespace", "")
            spec = record.get("spec", {})
            service_type = record.get("service_type", "ClusterIP")

            # Extract selector from spec
            selector = {}
            if isinstance(spec, dict):
                selector = spec.get("selector", {})

            violation = ViolationDetail(
                issue=f"Service '{service_name}' in namespace '{namespace}' has no LoadBalancer in OVN",
                resource_type="Service",
                resource_name=service_name,
                namespace=namespace,
                remediation=f"""Service '{service_name}' has no corresponding LoadBalancer in OVN NBDB.

Investigation:
1. Check Service configuration:
   oc get service {service_name} -n {namespace} -o yaml

2. Check Service endpoints:
   oc get endpoints {service_name} -n {namespace}

3. Check if any Pods match the selector:
   oc get pods -n {namespace} -l {','.join([f'{k}={v}' for k, v in selector.items()]) if selector else 'app=<selector>'}

4. Check LoadBalancer in OVN NBDB:
   oc exec ovnkube-master-xxxxx -- ovn-nbctl find Load_Balancer | grep {namespace}_{service_name}

5. Check ovnkube-master logs for Service sync errors:
   oc logs -n ovn-kubernetes ovnkube-master-xxxxx | grep "Service.*{namespace}/{service_name}"

Common Causes:
- Service created but no matching Pods exist yet (expected if deployment pending)
- Label selector mismatch between Service and Pods
- Service controller failed to create LoadBalancer
- ExternalName or Headless service (expected - no LoadBalancer needed)

Resolution:
- For ClusterIP/NodePort/LoadBalancer services, verify Pods exist with matching labels
- Check Service controller logs for errors
- If Service type is ExternalName or Headless (clusterIP: None), this is expected
""",
                metadata={{
                    "selector": selector,
                    "service_type": service_type,
                    "spec": spec
                }}
            )
            violations.append(violation)

        return violations
