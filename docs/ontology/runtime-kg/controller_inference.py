#!/usr/bin/env python3
# ABOUT: Infers which ovn-kubernetes controller manages a runtime resource (pod, ACL, NAT, ...)
# ABOUT: from labels, owner references and OVN external_ids; used by the live extractors.
"""
Controller Inference Module

Maps runtime resources (pods, services, ACLs, NATs, etc.) to the controllers that manage them.
This creates bridge relationships between runtime instances and architectural definitions.

Based on:
- OVN-Kubernetes controller documentation
- Label/annotation conventions
- external_ids patterns in OVN resources
- Owner references in K8s resources
"""

from typing import Optional, List, Dict, Any
from rdflib import Namespace

from controller_inference_ovn import OVNTableControllerInference

# Namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")


class ControllerInference(OVNTableControllerInference):
    """
    Infer which controller manages a given runtime resource.

    Controller mapping based on ovn-kubernetes architecture:
    - 26 controllers total (12 cluster, 14 zone)
    - Each controller watches specific CRDs/resources
    - Controllers annotate resources via labels, annotations, external_ids
    """

    # Controller URI mappings
    CONTROLLERS = {
        # Cluster Controllers (run on master, cluster-wide scope)
        'ovnkube-cluster-manager': OVNK['controller/ovnkube-cluster-manager'],
        'admin-network-policy-cluster': OVNK['controller/admin-network-policy-cluster'],
        'default-network-cluster': OVNK['controller/default-network-cluster'],
        'egress-firewall-cluster': OVNK['controller/egress-firewall-cluster'],
        'egress-gw-cluster': OVNK['controller/egress-gw-cluster'],
        'egress-ip-cluster': OVNK['controller/egress-ip-cluster'],
        'egress-qos-cluster': OVNK['controller/egress-qos-cluster'],
        'egress-service-cluster': OVNK['controller/egress-service-cluster'],
        'ipam-cluster': OVNK['controller/ipam-cluster'],
        'multi-network-policy-cluster': OVNK['controller/multi-network-policy-cluster'],
        'namespace-cluster': OVNK['controller/namespace-cluster'],
        'network-cluster': OVNK['controller/network-cluster'],
        'node-cluster': OVNK['controller/node-cluster'],

        # Zone Controllers (run on each zone, per-zone scope)
        'apbroute-master-zone': OVNK['controller/apbroute-master-zone'],
        'cni-node': OVNK['controller/cni-node'],
        'default-network-controller': OVNK['controller/default-network-controller'],
        'dns-nameresolver-zone': OVNK['controller/dns-nameresolver-zone'],
        'egress-gw-zone': OVNK['controller/egress-gw-zone'],
        'egressip-zone': OVNK['controller/egressip-zone'],
        'egress-ip-zone': OVNK['controller/egress-ip-zone'],
        'egress-qos-zone': OVNK['controller/egress-qos-zone'],
        'egressservice-zone': OVNK['controller/egressservice-zone'],
        'egress-service-zone': OVNK['controller/egress-service-zone'],
        'endpointslicemirror-zone': OVNK['controller/endpointslicemirror-zone'],
        'multi-network-policy-zone': OVNK['controller/multi-network-policy-zone'],
        'network-connect-zone': OVNK['controller/network-connect-zone'],
        'network-policy-zone': OVNK['controller/network-policy-zone'],
        'pod-zone': OVNK['controller/pod-zone'],
        'route-policy-zone': OVNK['controller/route-policy-zone'],
        'service-zone': OVNK['controller/service-zone'],
        'udn-enabled-services-zone': OVNK['controller/udn-enabled-services-zone'],
    }

    @classmethod
    def infer_pod_controller(cls, pod_metadata: Dict[str, Any]) -> Optional[str]:
        """
        Infer which controller manages this pod.

        Args:
            pod_metadata: Pod metadata dict with name, namespace, labels, annotations, owner_references

        Returns:
            Controller name (e.g., 'pod-zone') or None
        """
        namespace = pod_metadata.get('namespace', '')
        labels = pod_metadata.get('labels', {})
        annotations = pod_metadata.get('annotations', {})
        owner_refs = pod_metadata.get('owner_references', [])

        # Check if pod uses host network (not managed by OVN)
        if pod_metadata.get('host_network'):
            return None

        # Check owner references for controller-managed pods
        if owner_refs:
            kind = owner_refs[0].get('kind', '')
            owner_name = owner_refs[0].get('name', '')

            # CNI plugin pods
            if kind == 'DaemonSet' and 'ovnkube-node' in owner_name:
                return 'cni-node'

            # Master pods
            if kind == 'DaemonSet' and 'ovnkube-master' in owner_name:
                return 'ovnkube-cluster-manager'

        # Check labels for network attachment
        if 'k8s.ovn.org/network' in labels:
            network = labels['k8s.ovn.org/network']
            if network != 'default':
                # Multi-network pod
                return 'multi-network-policy-zone'

        # Default: regular pod managed by pod-zone controller
        return 'pod-zone'

    @classmethod
    def infer_service_controller(cls, service_metadata: Dict[str, Any]) -> str:
        """
        Infer which controller manages this service.

        Args:
            service_metadata: Service metadata dict

        Returns:
            Controller name (always 'service-zone' for services)
        """
        # All services are managed by service-zone controller
        return 'service-zone'

    @classmethod
    def infer_networkpolicy_controller(cls, netpol_metadata: Dict[str, Any]) -> str:
        """
        Infer which controller manages this NetworkPolicy.

        Args:
            netpol_metadata: NetworkPolicy metadata dict

        Returns:
            Controller name
        """
        labels = netpol_metadata.get('labels', {})

        # Check if multi-network policy
        if 'k8s.ovn.org/network' in labels:
            return 'multi-network-policy-zone'

        # Default NetworkPolicy
        return 'network-policy-zone'

    @classmethod
    def infer_egressip_controller(cls, egressip_metadata: Dict[str, Any]) -> str:
        """
        Infer which controller manages this EgressIP.

        Returns:
            Controller name (both cluster and zone controllers manage EgressIP)
        """
        # EgressIP managed by both cluster and zone controllers
        # Cluster controller: watches CRD, assigns IPs
        # Zone controller: programs SNAT rules
        return 'egress-ip-cluster'  # Primary controller

    @classmethod
    def infer_acl_controller(cls, acl_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller generated this ACL.

        Args:
            acl_external_ids: ACL external_ids dict from OVN

        Returns:
            Controller name or None
        """
        # Check external_ids for owner information
        owner_type = acl_external_ids.get('k8s.ovn.org/owner-type', '')
        owner_kind = acl_external_ids.get('k8s.ovn.org/owner-kind', '')

        if owner_type == 'NetworkPolicy' or owner_kind == 'NetworkPolicy':
            # NetworkPolicy ACL
            return 'network-policy-zone'

        if owner_type == 'AdminNetworkPolicy':
            return 'admin-network-policy-cluster'

        if owner_type == 'EgressFirewall':
            return 'egress-firewall-cluster'

        if owner_type == 'EgressQoS':
            return 'egress-qos-zone'

        # Default / unknown
        return None

    @classmethod
    def infer_nat_controller(cls, nat_external_ids: Dict[str, str], nat_type: str) -> Optional[str]:
        """
        Infer which controller generated this NAT rule.

        Args:
            nat_external_ids: NAT external_ids dict from OVN
            nat_type: NAT type (snat, dnat, dnat_and_snat)

        Returns:
            Controller name or None
        """
        owner_type = nat_external_ids.get('k8s.ovn.org/owner-type', '')

        if owner_type == 'EgressIP':
            return 'egress-ip-zone'

        if owner_type == 'EgressService':
            return 'egress-service-zone'

        if owner_type == 'EgressGW':
            return 'egress-gw-zone'

        # Service SNAT (for LoadBalancer hairpin)
        if nat_type == 'snat' and 'Service' in str(nat_external_ids):
            return 'service-zone'

        return None

    @classmethod
    def infer_loadbalancer_controller(cls, lb_name: str, lb_external_ids: Dict[str, str]) -> str:
        """
        Infer which controller manages this LoadBalancer.

        Args:
            lb_name: LoadBalancer name
            lb_external_ids: LoadBalancer external_ids dict from OVN

        Returns:
            Controller name (always 'service-zone' for load balancers)
        """
        # All LoadBalancers are managed by service-zone controller
        # They represent Kubernetes Services
        return 'service-zone'

    @classmethod
    def infer_lsp_controller(cls, lsp_name: str, lsp_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller created this LogicalSwitchPort.

        Args:
            lsp_name: LSP name
            lsp_external_ids: LSP external_ids dict from OVN

        Returns:
            Controller name or None
        """
        owner_kind = lsp_external_ids.get('k8s.ovn.org/owner-kind', '')
        owner_type = lsp_external_ids.get('k8s.ovn.org/owner-type', '')

        if owner_kind == 'Pod' or owner_type == 'Pod':
            return 'pod-zone'

        # Router ports created by zone controller
        if 'rtos' in lsp_name or 'stor' in lsp_name:
            return 'pod-zone'

        # Gateway router ports
        if lsp_name.startswith('jtor'):
            return 'node-cluster'

        return None

    @classmethod
    def infer_traffic_flow(cls, resource_type: str, resource_data: Dict[str, Any]) -> Optional[str]:
        """
        Infer which traffic flow pattern this resource implements.

        Args:
            resource_type: Type of resource (acl, nat, pod, service)
            resource_data: Resource-specific data for pattern matching

        Returns:
            Traffic flow name (e.g., 'pod-to-pod-same-node') or None
        """
        # Import flow namespace
        from rdflib import Namespace
        FLOW = Namespace("http://ovn-kubernetes.io/ontology/flow#")

        if resource_type == 'acl':
            match_expr = resource_data.get('match', '')
            direction = resource_data.get('direction', '')

            # Egress ACLs (from-lport)
            if direction == 'from-lport':
                if 'ip4.dst' in match_expr:
                    return 'pod-to-external'
                if 'ip4.src' in match_expr:
                    return 'pod-to-pod-cross-node'

            # Ingress ACLs (to-lport)
            if direction == 'to-lport':
                if 'ip4.src' in match_expr:
                    return 'external-to-pod'

        if resource_type == 'nat':
            nat_type = resource_data.get('type', '')
            external_ip = resource_data.get('external_ip', '')

            if nat_type == 'snat':
                return 'egress-traffic-snat'

            if nat_type == 'dnat':
                return 'ingress-traffic-dnat'

        if resource_type == 'pod':
            phase = resource_data.get('phase', '')
            if phase == 'Running':
                return 'pod-creation'
            if phase == 'Terminating':
                return 'pod-deletion'

        if resource_type == 'service':
            service_type = resource_data.get('type', '')
            if service_type == 'ClusterIP':
                return 'service-creation'
            if service_type == 'NodePort':
                return 'nodeport-ingress'
            if service_type == 'LoadBalancer':
                return 'loadbalancer-ingress'

        return None

    @classmethod
    def get_controller_uri(cls, controller_name: str):
        """
        Get the URI for a controller by name.

        Args:
            controller_name: Controller short name (e.g., 'pod-zone')

        Returns:
            URIRef for the controller or None
        """
        return cls.CONTROLLERS.get(controller_name)

    @classmethod
    def get_all_controllers(cls) -> List[str]:
        """Get list of all controller names."""
        return list(cls.CONTROLLERS.keys())


# Traffic flow URI mappings (simplified - full mappings in traffic-flow.ttl)
TRAFFIC_FLOWS = {
    # Pod flows
    'pod-creation': 'http://ovn-kubernetes.io/ontology/flow#pod-creation',
    'pod-deletion': 'http://ovn-kubernetes.io/ontology/flow#pod-deletion',
    'network-attachment': 'http://ovn-kubernetes.io/ontology/flow#network-attachment',
    'ipam-allocation': 'http://ovn-kubernetes.io/ontology/flow#ipam-allocation',

    # Service flows
    'service-creation': 'http://ovn-kubernetes.io/ontology/flow#service-creation',
    'clusterip-same-node': 'http://ovn-kubernetes.io/ontology/flow#clusterip-same-node',
    'clusterip-cross-node': 'http://ovn-kubernetes.io/ontology/flow#clusterip-cross-node',
    'nodeport-ingress': 'http://ovn-kubernetes.io/ontology/flow#nodeport-ingress',
    'loadbalancer-ingress': 'http://ovn-kubernetes.io/ontology/flow#loadbalancer-ingress',

    # Egress flows
    'egress-traffic-snat': 'http://ovn-kubernetes.io/ontology/flow#egress-ip-snat',
    'egress-service': 'http://ovn-kubernetes.io/ontology/flow#egress-service',

    # Ingress flows
    'ingress-traffic-dnat': 'http://ovn-kubernetes.io/ontology/flow#ingress-dnat',
    'external-to-pod': 'http://ovn-kubernetes.io/ontology/flow#external-to-pod',

    # Pod-to-pod flows
    'pod-to-pod-same-node': 'http://ovn-kubernetes.io/ontology/flow#pod-to-pod-same-node',
    'pod-to-pod-cross-node': 'http://ovn-kubernetes.io/ontology/flow#pod-to-pod-cross-node',
    'pod-to-external': 'http://ovn-kubernetes.io/ontology/flow#pod-to-external',
    'pod-to-host': 'http://ovn-kubernetes.io/ontology/flow#pod-to-host',
    'host-to-pod': 'http://ovn-kubernetes.io/ontology/flow#host-to-pod',
}
