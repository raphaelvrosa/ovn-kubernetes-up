#!/usr/bin/env python3
# ABOUT: Library of parameterised Cypher queries for investigating one pod, service or policy
# ABOUT: in the runtime graph; cluster-wide checks live in queries/validation.
"""
Debugging Cypher Queries for OVN-Kubernetes Knowledge Graph
============================================================
Library of pre-built queries for troubleshooting connectivity,
ACL, NAT and policy issues.

Each query follows only the labels and relationships the extractors write
(see ../QUERY_WRITING_GUIDE.md). In interconnect mode every node is its own
zone: a pod's port, its node switch and the cluster router it reaches all
carry the node's `zone`, while cluster-wide rows (load balancers, port
groups, ACLs) are repeated in every zone.
"""

from typing import Dict, List, Any


class DebugQueries:
    """Collection of debugging queries for OVN-Kubernetes knowledge graph."""

    @staticmethod
    def pod_connectivity_path(pod1_namespace: str, pod1_name: str,
                              pod2_namespace: str, pod2_name: str) -> Dict[str, Any]:
        """
        Trace the logical path between two pods through OVN infrastructure.

        Shows: Pod → LSP → node switch → router-type LSP -[:CONNECTED_TO]->
        router port → cluster router, for both pods. When the pods are in
        different zones, the packet leaves the source zone's router through
        the transit switch, so the row also names the destination node's
        transit port and the remote port with that name that the source
        zone's transit switch must hold (null when it is missing).

        A pod on a primary user defined network has a port on its network
        and one on the default network, so it gives one row per pair of
        ports; rows whose routers differ are on different networks.

        Args:
            pod1_namespace: Source pod namespace
            pod1_name: Source pod name
            pod2_namespace: Destination pod namespace
            pod2_name: Destination pod name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (p1:Pod {namespace: $pod1_namespace, name: $pod1_name})
              -[:MAPPED_TO]->(lsp1:LogicalSwitchPort)-[:ATTACHED_TO]->(ls1:LogicalSwitch)
        MATCH (p2:Pod {namespace: $pod2_namespace, name: $pod2_name})
              -[:MAPPED_TO]->(lsp2:LogicalSwitchPort)-[:ATTACHED_TO]->(ls2:LogicalSwitch)

        // Each node switch reaches its cluster router through a router-type port.
        OPTIONAL MATCH (ls1)<-[:ATTACHED_TO]-(:LogicalSwitchPort {type: 'router'})
                       -[:CONNECTED_TO]->(lrp1:LogicalRouterPort)-[:ATTACHED_TO]->(lr1:LogicalRouter)
        OPTIONAL MATCH (ls2)<-[:ATTACHED_TO]-(:LogicalSwitchPort {type: 'router'})
                       -[:CONNECTED_TO]->(lrp2:LogicalRouterPort)-[:ATTACHED_TO]->(lr2:LogicalRouter)

        // Across zones: the destination router's port on its transit switch,
        // and the remote port of the same name in the source zone.
        // right() rather than ENDS WITH, as in extractors/ovn_cross_references.py.
        OPTIONAL MATCH (lr2)<-[:ATTACHED_TO]-(:LogicalRouterPort)
                       <-[:CONNECTED_TO]-(tp2:LogicalSwitchPort {type: 'router'})-[:ATTACHED_TO]->(ts2:LogicalSwitch)
        WHERE ls1.zone <> ls2.zone AND right(ts2.name, 14) = 'transit_switch'
        OPTIONAL MATCH (remote:LogicalSwitchPort {name: tp2.name, zone: ls1.zone, type: 'remote'})
                       -[:ATTACHED_TO]->(:LogicalSwitch {name: ts2.name, zone: ls1.zone})

        RETURN
            p1.namespace AS src_namespace,
            p1.name AS src_pod,
            p1.nodeName AS src_node,
            ls1.zone AS src_zone,
            lsp1.ips AS src_ips,
            lsp1.name AS src_lsp,
            ls1.name AS src_switch,
            lrp1.name AS src_router_port,
            lr1.name AS src_router,
            ts2.name AS transit_switch,
            tp2.name AS dst_transit_port,
            remote.name AS remote_port_in_src_zone,
            lr2.name AS dst_router,
            lrp2.name AS dst_router_port,
            ls2.name AS dst_switch,
            lsp2.name AS dst_lsp,
            lsp2.ips AS dst_ips,
            ls2.zone AS dst_zone,
            p2.nodeName AS dst_node,
            p2.name AS dst_pod,
            p2.namespace AS dst_namespace
        ORDER BY src_lsp, dst_lsp
        """

        return {
            'name': 'pod_connectivity_path',
            'description': f'Network path from {pod1_namespace}/{pod1_name} to {pod2_namespace}/{pod2_name}',
            'query': query,
            'params': {
                'pod1_namespace': pod1_namespace,
                'pod1_name': pod1_name,
                'pod2_namespace': pod2_namespace,
                'pod2_name': pod2_name
            }
        }

    @staticmethod
    def missing_acls_for_pod(namespace: str, pod_name: str) -> Dict[str, Any]:
        """
        Show the ACLs that apply to a pod and the policies that lack its port.

        OVN-Kubernetes puts ACLs on port groups, not on switches: one row per
        port of the pod lists the port groups the port is in (in the port's
        zone) and their ACLs, the NetworkPolicies that select the pod, and
        those of them whose port group does not contain the port. A pod on a
        primary user defined network also has a default-network port, which
        policy port groups do not hold.

        Args:
            namespace: Pod namespace
            pod_name: Pod name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (p:Pod {namespace: $namespace, name: $pod_name})
              -[:MAPPED_TO]->(lsp:LogicalSwitchPort)-[:ATTACHED_TO]->(ls:LogicalSwitch)
        OPTIONAL MATCH (np:NetworkPolicy)-[:SELECTS]->(p)
        WITH p, lsp, ls, collect(DISTINCT np) AS policies

        RETURN
            p.namespace AS pod_namespace,
            p.name AS pod_name,
            p.labels AS pod_labels,
            lsp.name AS lsp_name,
            ls.name AS switch_name,
            ls.zone AS zone,
            [np IN policies | np.name] AS network_policies,
            [np IN policies WHERE NOT EXISTS {
                MATCH (lsp)-[:MEMBER_OF]->(pg:PortGroup {owner_type: 'NetworkPolicy'})
                WHERE pg.owner_name = np.namespace + ':' + np.name
             } | np.name] AS policies_missing_port_group,
            [(lsp)-[:MEMBER_OF]->(pg:PortGroup) |
                {name: pg.name, owner_type: pg.owner_type, owner_name: pg.owner_name}] AS port_groups,
            [(lsp)-[:MEMBER_OF]->(pg:PortGroup)-[:HAS_ACL]->(acl:ACL) | {
                port_group: pg.name,
                direction: acl.direction,
                priority: acl.priority,
                match_rule: acl.match,
                action: acl.action,
                owner_type: acl.owner_type,
                owner_name: acl.owner_name
            }] AS acls
        ORDER BY lsp_name
        """

        return {
            'name': 'missing_acls_for_pod',
            'description': f'Check ACLs for pod {namespace}/{pod_name}',
            'query': query,
            'params': {
                'namespace': namespace,
                'pod_name': pod_name
            }
        }

    @staticmethod
    def nat_rules_for_pod(namespace: str, pod_name: str) -> Dict[str, Any]:
        """
        List NAT rules that name one of a pod's IPs, in any zone.

        Matches NAT rows whose logical_ip or external_ip equals an address of
        the pod's ports, with the router whose nat column holds them. An
        EgressIP SNAT sits on the egress node's gateway router, so it is
        usually in another zone than the pod. Subnet-wide SNATs (logical_ip
        a CIDR, such as the cluster subnet on each gateway router) are not
        matched. A pod with no pod-specific NAT gives no rows.

        Args:
            namespace: Pod namespace
            pod_name: Pod name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (p:Pod {namespace: $namespace, name: $pod_name})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
        UNWIND lsp.ips AS ip
        MATCH (nat:NAT)
        WHERE nat.logical_ip = ip OR nat.external_ip = ip
        OPTIONAL MATCH (lr:LogicalRouter)-[:HAS_NAT]->(nat)

        RETURN
            p.namespace AS pod_namespace,
            p.name AS pod_name,
            p.nodeName AS pod_node,
            ip AS pod_ip,
            nat.zone AS zone,
            lr.name AS router,
            nat.type AS type,
            nat.logical_ip AS logical_ip,
            nat.external_ip AS external_ip,
            nat.logical_port AS logical_port,
            nat.owner_type AS owner_type,
            nat.owner_name AS owner_name
        ORDER BY zone, router, logical_ip
        """

        return {
            'name': 'nat_rules_for_pod',
            'description': f'NAT rules for pod {namespace}/{pod_name}',
            'query': query,
            'params': {
                'namespace': namespace,
                'pod_name': pod_name
            }
        }

    @staticmethod
    def service_endpoint_mapping(namespace: str, service_name: str) -> Dict[str, Any]:
        """
        Show how a Service maps to backend Pods through its load balancers.

        Shows: Service -[:HAS_LOAD_BALANCER]-> LoadBalancer (one copy per
        zone) <-[:BACKEND_FOR]- pod port, one row per load balancer. Also
        lists backend IPs that no pod port holds (host-network endpoints, or
        stale backends) and the switches and routers that hold the load
        balancer, in their load_balancer column or through a
        Load_Balancer_Group (shown as Label:name via group).

        Args:
            namespace: Service namespace
            service_name: Service name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (s:Service {namespace: $namespace, name: $service_name})-[:HAS_LOAD_BALANCER]->(lb:LoadBalancer)
        OPTIONAL MATCH (lb)<-[:BACKEND_FOR]-(lsp:LogicalSwitchPort)<-[:MAPPED_TO]-(p:Pod)
        WITH s, lb, collect(CASE WHEN p IS NULL THEN null ELSE {
            pod: p.name,
            namespace: p.namespace,
            node: p.nodeName,
            lsp: lsp.name,
            ips: [ip IN lsp.ips WHERE ip IN lb.backend_ips]
        } END) AS backend_pods
        WITH s, lb, backend_pods,
             reduce(ips = [], bp IN backend_pods | ips + bp.ips) AS pod_ips

        RETURN
            s.name AS service_name,
            s.namespace AS namespace,
            s.clusterIP AS cluster_ip,
            s.type AS service_type,
            s.selector AS selector,
            lb.zone AS zone,
            lb.name AS load_balancer,
            lb.vips AS lb_vips,
            lb.backend_ips AS backend_ips,
            backend_pods,
            [ip IN lb.backend_ips WHERE NOT ip IN pod_ips] AS backends_without_pod_port,
            [(holder)-[:HAS_LOAD_BALANCER]->(lb) WHERE holder:LogicalSwitch OR holder:LogicalRouter |
                labels(holder)[0] + ':' + holder.name] +
            [(holder)-[:HAS_LOAD_BALANCER_GROUP]->(g:LoadBalancerGroup)-[:HAS_LOAD_BALANCER]->(lb) |
                labels(holder)[0] + ':' + holder.name + ' via ' + g.name] AS attached_to
        ORDER BY zone, load_balancer
        """

        return {
            'name': 'service_endpoint_mapping',
            'description': f'Service {namespace}/{service_name} endpoint mapping',
            'query': query,
            'params': {
                'namespace': namespace,
                'service_name': service_name
            }
        }

    @staticmethod
    def network_policy_impact(namespace: str, policy_name: str) -> Dict[str, Any]:
        """
        Show which pods a NetworkPolicy selects and the ACLs built for it.

        The pods come from SELECTS (the selector is matched when the graph
        is built). Each selected pod port says whether it is in the policy's
        port group in its own zone; the ACLs come from GENERATES, one copy
        per zone.

        Args:
            namespace: NetworkPolicy namespace
            policy_name: NetworkPolicy name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (np:NetworkPolicy {namespace: $namespace, name: $policy_name})
        OPTIONAL MATCH (np)-[:SELECTS]->(p:Pod)
        OPTIONAL MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
        WITH np, collect(CASE WHEN p IS NULL THEN null ELSE {
            pod: p.name,
            node: p.nodeName,
            lsp: lsp.name,
            zone: lsp.zone,
            ips: lsp.ips,
            in_policy_port_group: EXISTS {
                MATCH (lsp)-[:MEMBER_OF]->(pg:PortGroup {owner_type: 'NetworkPolicy'})
                WHERE pg.owner_name = np.namespace + ':' + np.name
            }
        } END) AS affected_pods

        RETURN
            np.name AS policy_name,
            np.namespace AS namespace,
            np.podSelector AS pod_selector,
            np.policyTypes AS policy_types,
            affected_pods,
            [(np)-[:GENERATES]->(acl:ACL) | {
                zone: acl.zone,
                direction: acl.direction,
                priority: acl.priority,
                match_rule: acl.match,
                action: acl.action
            }] AS acls
        """

        return {
            'name': 'network_policy_impact',
            'description': f'Pods affected by NetworkPolicy {namespace}/{policy_name}',
            'query': query,
            'params': {
                'namespace': namespace,
                'policy_name': policy_name
            }
        }

    @staticmethod
    def egress_ip_assignment(namespace: str) -> Dict[str, Any]:
        """
        Show the EgressIPs that select pods of a namespace.

        One row per EgressIP: its addresses, the node each one is assigned
        to (ASSIGNED_TO), and each selected pod of the namespace with the
        SNAT rows OVN-Kubernetes created for it (owner EgressIP, named
        <egressip>_<namespace>/<pod>) and the router holding them. A pod with
        an empty snat list has no EgressIP SNAT in any collected zone.

        Args:
            namespace: Namespace to check

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (eip:EgressIP)-[:SELECTS]->(p:Pod {namespace: $namespace})
        OPTIONAL MATCH (nat:NAT {owner_type: 'EgressIP'})
        WHERE nat.owner_name = eip.name + '_' + p.namespace + '/' + p.name
        OPTIONAL MATCH (lr:LogicalRouter)-[:HAS_NAT]->(nat)
        WITH eip, p, collect(CASE WHEN nat IS NULL THEN null ELSE {
            zone: nat.zone,
            router: lr.name,
            logical_ip: nat.logical_ip,
            external_ip: nat.external_ip
        } END) AS snat
        WITH eip, collect({pod: p.name, ip: p.podIP, node: p.nodeName, snat: snat}) AS pods

        RETURN
            eip.name AS egress_ip_name,
            eip.egressIPs AS egress_ips,
            eip.namespaceSelector AS namespace_selector,
            eip.podSelector AS pod_selector,
            [(eip)-[a:ASSIGNED_TO]->(n:Node) |
                {egress_ip: a.egressIP, node: n.name, on_primary_network: a.onPrimaryNetwork}] AS assignments,
            pods
        ORDER BY egress_ip_name
        """

        return {
            'name': 'egress_ip_assignment',
            'description': f'EgressIP assignment for namespace {namespace}',
            'query': query,
            'params': {
                'namespace': namespace
            }
        }

    @staticmethod
    def port_group_membership(port_group_name: str) -> Dict[str, Any]:
        """
        Show which LogicalSwitchPorts are in a PortGroup, per zone.

        PortGroups are used by NetworkPolicies to group pods. Every zone has
        its own copy, holding only the ports of that zone; ports that are not
        a pod's (management ports, for example) show a null pod.

        Args:
            port_group_name: PortGroup name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        MATCH (pg:PortGroup {name: $port_group_name})
        OPTIONAL MATCH (lsp:LogicalSwitchPort)-[:MEMBER_OF]->(pg)
        OPTIONAL MATCH (p:Pod)-[:MAPPED_TO]->(lsp)
        WITH pg, collect(CASE WHEN lsp IS NULL THEN null ELSE {
            lsp: lsp.name,
            pod: p.name,
            namespace: p.namespace,
            ips: lsp.ips
        } END) AS members

        RETURN
            pg.name AS port_group,
            pg.zone AS zone,
            pg.owner_type AS owner_type,
            pg.owner_name AS owner_name,
            members,
            COUNT { (pg)-[:HAS_ACL]->(:ACL) } AS acl_count
        ORDER BY zone
        """

        return {
            'name': 'port_group_membership',
            'description': f'Membership of PortGroup {port_group_name}',
            'query': query,
            'params': {
                'port_group_name': port_group_name
            }
        }

    @classmethod
    def list_queries(cls) -> List[str]:
        """List all available query names."""
        return [
            'pod_connectivity_path',
            'missing_acls_for_pod',
            'nat_rules_for_pod',
            'service_endpoint_mapping',
            'network_policy_impact',
            'egress_ip_assignment',
            'port_group_membership'
        ]

    @classmethod
    def get_query_description(cls, query_name: str) -> str:
        """Get description of a query."""
        descriptions = {
            'pod_connectivity_path': 'Trace network path between two pods through OVN infrastructure',
            'missing_acls_for_pod': 'Show the ACLs on a pod\'s port groups and the policies missing its port',
            'nat_rules_for_pod': 'List NAT rules that name one of a pod\'s IPs',
            'service_endpoint_mapping': 'Show how a Service maps to backend Pods',
            'network_policy_impact': 'Show which pods are affected by a NetworkPolicy',
            'egress_ip_assignment': 'Show EgressIP assignments for a namespace',
            'port_group_membership': 'Show which LogicalSwitchPorts are in a PortGroup'
        }
        return descriptions.get(query_name, 'No description available')
