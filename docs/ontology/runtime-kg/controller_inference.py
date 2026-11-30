#!/usr/bin/env python3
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

# Namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime#")


class ControllerInference:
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
    def infer_load_balancer_controller(cls, lb_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller generated this LoadBalancer.

        Based on controller documentation:
        - services-controller creates LoadBalancers for default network Services
        - udn-enabled-services-controller creates LoadBalancers for UDN Services

        Args:
            lb_external_ids: Parsed external_ids dict from LoadBalancer

        Returns:
            Controller name or None

        Examples:
            external_ids = {'k8s.ovn.org/owner': 'default/kubernetes'}
            -> 'service-zone'

            external_ids = {'k8s.ovn.org/owner': 'udn-test-ns/test-svc', 'k8s.ovn.org/network': 'test-udn'}
            -> 'udn-enabled-services-zone'
        """
        owner = lb_external_ids.get('k8s.ovn.org/owner', '')
        network = lb_external_ids.get('k8s.ovn.org/network', '')

        if not owner:
            return None

        # UDN-enabled service LoadBalancers
        if network and network != 'default':
            return 'udn-enabled-services-zone'

        # Default network service LoadBalancers
        return 'service-zone'

    @classmethod
    def infer_address_set_controller(cls, address_set_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller generated this AddressSet.

        Based on controller documentation:
        - NetworkPolicy controller creates AddressSets for peer selectors
        - AdminNetworkPolicy controller creates AddressSets for admin policies
        - EgressFirewall controller creates AddressSets for FQDN rules
        - UDN controllers create AddressSets for multi-network policies

        Args:
            address_set_external_ids: Parsed external_ids dict from Address_Set

        Returns:
            Controller name or None

        Examples:
            external_ids = {'k8s.ovn.org/owner-type': 'NetworkPolicy'}
            -> 'network-policy-zone'

            external_ids = {'k8s.ovn.org/owner-type': 'AdminNetworkPolicy'}
            -> 'admin-network-policy-cluster'

            external_ids = {'k8s.ovn.org/owner-controller': 'default-network-controller', 'k8s.ovn.org/owner-type': 'ClusterNodeIPs'}
            -> 'default-network-cluster'
        """
        owner_type = address_set_external_ids.get('k8s.ovn.org/owner-type', '')
        owner_controller = address_set_external_ids.get('k8s.ovn.org/owner-controller', '')

        # AdminNetworkPolicy AddressSets
        if owner_type == 'AdminNetworkPolicy':
            return 'admin-network-policy-cluster'

        # BaselineAdminNetworkPolicy AddressSets
        if owner_type == 'BaselineAdminNetworkPolicy':
            return 'admin-network-policy-cluster'

        # NetworkPolicy AddressSets (zone controller)
        if owner_type == 'NetworkPolicy':
            return 'network-policy-zone'

        # MultiNetworkPolicy AddressSets (UDN)
        if owner_type == 'MultiNetworkPolicy':
            return 'multi-network-policy-zone'

        # EgressFirewall AddressSets (FQDN rules)
        if owner_type == 'EgressFirewall':
            return 'egress-firewall-cluster'

        # Default network controller AddressSets (cluster-wide)
        if owner_controller == 'default-network-controller':
            return 'default-network-cluster'

        # UDN-enabled services AddressSets
        if owner_controller == 'udn-enabled-svc':
            return 'udn-enabled-services-zone'

        return None

    @classmethod
    def infer_port_group_controller(cls, port_group_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller generated this PortGroup.

        Based on controller documentation:
        - NetworkPolicy controller creates PortGroups for namespace-scoped policies
        - AdminNetworkPolicy controller creates PortGroups for cluster-wide policies
        - Default network controller creates PortGroups for cluster router ports

        Args:
            port_group_external_ids: Parsed external_ids dict from Port_Group

        Returns:
            Controller name or None

        Examples:
            external_ids = {'k8s.ovn.org/owner-type': 'Namespace'}
            -> 'network-policy-zone'

            external_ids = {'k8s.ovn.org/owner-type': 'AdminNetworkPolicy'}
            -> 'admin-network-policy-cluster'

            external_ids = {'k8s.ovn.org/owner-type': 'Cluster'}
            -> 'default-network-cluster'
        """
        owner_type = port_group_external_ids.get('k8s.ovn.org/owner-type', '')
        owner_controller = port_group_external_ids.get('k8s.ovn.org/owner-controller', '')

        # AdminNetworkPolicy PortGroups
        if owner_type == 'AdminNetworkPolicy':
            return 'admin-network-policy-cluster'

        # BaselineAdminNetworkPolicy PortGroups
        if owner_type == 'BaselineAdminNetworkPolicy':
            return 'admin-network-policy-cluster'

        # NetworkPolicy PortGroups (namespace-scoped, created per namespace for default deny)
        if owner_type == 'Namespace':
            return 'network-policy-zone'

        # MultiNetworkPolicy PortGroups (UDN)
        if owner_type == 'MultiNetworkPolicy':
            return 'multi-network-policy-zone'

        # Cluster-wide PortGroups (e.g., clusterRtrPortGroup)
        if owner_type == 'Cluster':
            return 'default-network-cluster'

        # Default network controller PortGroups
        if owner_controller == 'default-network-controller':
            return 'default-network-cluster'

        return None

    @classmethod
    def infer_router_policy_controller(cls, router_policy_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller generated this Logical_Router_Policy.

        Based on controller documentation:
        - EgressIP zone controller creates routing policies for SNAT
        - EgressService zone controller creates routing policies for service routing
        - APB Route Master controller creates policy-based routing
        - Network Connect controller creates inter-UDN routing policies
        - Default network controller creates EgressIP no-reroute policies

        Args:
            router_policy_external_ids: Parsed external_ids dict from Logical_Router_Policy

        Returns:
            Controller name or None

        Examples:
            external_ids = {'k8s.ovn.org/owner-type': 'EgressIP', 'k8s.ovn.org/owner-controller': 'default-network-controller'}
            -> 'default-network-cluster'  (EgressIP no-reroute policies managed at cluster level)

            external_ids = {'k8s.ovn.org/owner-type': 'EgressService'}
            -> 'egressservice-zone'

            external_ids = {'k8s.ovn.org/owner-type': 'ClusterNetworkConnect'}
            -> 'network-connect-zone'

            external_ids = {'k8s.ovn.org/owner-type': 'AddressSetHybridNodeRoute'}
            -> 'apbroute-master-zone'
        """
        owner_type = router_policy_external_ids.get('k8s.ovn.org/owner-type', '')
        owner_controller = router_policy_external_ids.get('k8s.ovn.org/owner-controller', '')

        # EgressIP routing policies
        # Note: EgressIP policies can be created by both cluster and zone controllers
        # - Cluster controller creates SNAT NAT rules
        # - Zone controller may create routing policies
        # - Default network controller creates no-reroute policies
        if owner_type == 'EgressIP':
            if owner_controller == 'default-network-controller':
                # No-reroute policies managed by default network controller (cluster-level)
                return 'default-network-cluster'
            # SNAT routing policies managed by zone controller
            return 'egressip-zone'

        # EgressService routing policies (zone controller)
        if owner_type == 'EgressService':
            return 'egressservice-zone'

        # ClusterNetworkConnect routing policies (inter-UDN routing)
        if owner_type == 'ClusterNetworkConnect':
            return 'network-connect-zone'

        # APB Route (hybrid overlay policy-based routing)
        if owner_type == 'AddressSetHybridNodeRoute':
            return 'apbroute-master-zone'

        # Default network controller routing policies
        if owner_controller == 'default-network-controller':
            return 'default-network-cluster'

        return None

    @classmethod
    def infer_static_route_controller(cls, static_route_external_ids: Dict[str, str]) -> Optional[str]:
        """
        Infer which controller generated this Logical_Router_Static_Route.

        Based on controller documentation:
        - Default network controller creates static routes for pod networks
        - Network Connect controller creates static routes for inter-UDN routing
        - IC (interconnect) creates transit routes between zones

        Args:
            static_route_external_ids: Parsed external_ids dict from Logical_Router_Static_Route

        Returns:
            Controller name or None

        Examples:
            external_ids = {'k8s.ovn.org/network': 'default', 'ic-node': 'ovn-worker'}
            -> 'default-network-controller'  (IC transit routes for default network)

            external_ids = {'k8s.ovn.org/owner-type': 'ClusterNetworkConnect'}
            -> 'network-connect-zone'

            external_ids = {'k8s.ovn.org/node-masquerade-subnet': ''}
            -> 'default-network-controller'  (masquerade subnet routes)
        """
        owner_type = static_route_external_ids.get('k8s.ovn.org/owner-type', '')
        network = static_route_external_ids.get('k8s.ovn.org/network', '')
        ic_node = static_route_external_ids.get('ic-node', '')
        masquerade = 'k8s.ovn.org/node-masquerade-subnet' in static_route_external_ids

        # ClusterNetworkConnect static routes (inter-UDN routing)
        if owner_type == 'ClusterNetworkConnect':
            return 'network-connect-zone'

        # IC transit routes (interconnect between zones)
        # These are created by default-network-controller for pod subnet routing
        if ic_node and network == 'default':
            return 'default-network-controller'

        # Node masquerade subnet routes
        if masquerade:
            return 'default-network-controller'

        # Default network routes
        if network == 'default':
            return 'default-network-controller'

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
