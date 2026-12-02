#!/usr/bin/env python3
# ABOUT: Controller inference for OVN Northbound tables owned through external_ids
# ABOUT: (load balancers, address sets, port groups, router policies, static routes).
"""
OVN table controller inference

Mixed into ControllerInference (controller_inference.py); the methods only read
the external_ids they are given and return a controller name or None.
"""

from typing import Optional, Dict


class OVNTableControllerInference:
    """Infer the controller of OVN NB rows from their external_ids."""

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
