#!/usr/bin/env python3
"""
Debugging Cypher Queries for OVN-Kubernetes Knowledge Graph
============================================================
Library of pre-built queries for troubleshooting connectivity,
orphaned resources, ACL issues, and more.

Each query is designed to help diagnose common OVN-Kubernetes issues
by leveraging the runtime knowledge graph.
"""

from typing import Dict, List, Optional, Any


class DebugQueries:
    """Collection of debugging queries for OVN-Kubernetes knowledge graph."""

    @staticmethod
    def pod_connectivity_path(pod1_namespace: str, pod1_name: str,
                              pod2_namespace: str, pod2_name: str) -> Dict[str, Any]:
        """
        Trace network path between two pods through OVN infrastructure.

        Shows: Pod → LSP → LogicalSwitch → LogicalRouter → ... → Pod

        Args:
            pod1_namespace: Source pod namespace
            pod1_name: Source pod name
            pod2_namespace: Destination pod namespace
            pod2_name: Destination pod name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find source pod and its network path
        MATCH (p1:Pod {namespace: $pod1_namespace, name: $pod1_name})
        MATCH (p1)-[:MAPPED_TO]->(lsp1:LogicalSwitchPort)
        MATCH (lsp1)-[:ATTACHED_TO]->(ls1:LogicalSwitch)

        // Find destination pod and its network path
        MATCH (p2:Pod {namespace: $pod2_namespace, name: $pod2_name})
        MATCH (p2)-[:MAPPED_TO]->(lsp2:LogicalSwitchPort)
        MATCH (lsp2)-[:ATTACHED_TO]->(ls2:LogicalSwitch)

        // Find router connections
        OPTIONAL MATCH (ls1)<-[:ATTACHED_TO]-(lrp1:LogicalRouterPort)-[:ATTACHED_TO]->(lr:LogicalRouter)
        OPTIONAL MATCH (lr)<-[:ATTACHED_TO]-(lrp2:LogicalRouterPort)-[:ATTACHED_TO]->(ls2)

        RETURN
            p1.namespace as src_namespace,
            p1.name as src_pod,
            p1.podIP as src_ip,
            lsp1.name as src_lsp,
            ls1.name as src_switch,
            lrp1.name as src_router_port,
            lr.name as router,
            lrp2.name as dst_router_port,
            ls2.name as dst_switch,
            lsp2.name as dst_lsp,
            p2.podIP as dst_ip,
            p2.name as dst_pod,
            p2.namespace as dst_namespace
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
    def orphaned_lsps() -> Dict[str, Any]:
        """
        Find LogicalSwitchPorts not mapped to any Pod.

        Orphaned LSPs may indicate:
        - Deleted pods whose LSPs weren't cleaned up
        - OVN resource leaks
        - Sync issues between Kubernetes and OVN

        Returns:
            Query dict with Cypher query
        """
        query = """
        // Find all LogicalSwitchPorts
        MATCH (lsp:LogicalSwitchPort)

        // Check if mapped to a pod
        WHERE NOT (lsp)<-[:MAPPED_TO]-(:Pod)

        // Exclude non-pod LSPs (router ports, etc.)
        AND lsp.type <> 'router'
        AND lsp.type <> 'localnet'
        AND lsp.type <> 'external'

        // Get parent switch info
        OPTIONAL MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)

        RETURN
            lsp.uuid as lsp_uuid,
            lsp.name as lsp_name,
            lsp.addresses as addresses,
            lsp.type as lsp_type,
            ls.name as switch_name
        ORDER BY lsp.name
        """

        return {
            'name': 'orphaned_lsps',
            'description': 'Find LogicalSwitchPorts not mapped to any Pod',
            'query': query,
            'params': {}
        }

    @staticmethod
    def missing_acls_for_pod(namespace: str, pod_name: str) -> Dict[str, Any]:
        """
        Check if a pod has expected ACLs from NetworkPolicies.

        Shows:
        - NetworkPolicies that should apply to the pod
        - ACLs that exist for the pod's LogicalSwitchPort
        - Gaps between policy and ACLs

        Args:
            namespace: Pod namespace
            pod_name: Pod name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find the pod and its LSP
        MATCH (p:Pod {namespace: $namespace, name: $pod_name})
        MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
        MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)

        // Find NetworkPolicies in same namespace
        OPTIONAL MATCH (np:NetworkPolicy {namespace: $namespace})

        // Find ACLs attached to the switch
        OPTIONAL MATCH (ls)<-[:APPLIED_TO]-(acl:ACL)

        RETURN
            p.namespace as pod_namespace,
            p.name as pod_name,
            p.labels as pod_labels,
            lsp.name as lsp_name,
            ls.name as switch_name,
            collect(DISTINCT np.name) as network_policies,
            collect(DISTINCT {
                direction: acl.direction,
                priority: acl.priority,
                match_rule: acl.match,
                action: acl.action
            }) as acls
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
        List NAT rules affecting a specific pod.

        Shows SNAT/DNAT rules that apply to pod traffic.

        Args:
            namespace: Pod namespace
            pod_name: Pod name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find the pod and its IP
        MATCH (p:Pod {namespace: $namespace, name: $pod_name})
        MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
        MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)

        // Find router connected to the switch
        MATCH (ls)<-[:ATTACHED_TO]-(lrp:LogicalRouterPort)-[:ATTACHED_TO]->(lr:LogicalRouter)

        // Find NAT rules on the router
        OPTIONAL MATCH (lr)<-[:APPLIED_TO]-(nat:NAT)
        WHERE nat.logical_ip = p.podIP OR nat.external_ip = p.podIP

        RETURN
            p.namespace as pod_namespace,
            p.name as pod_name,
            p.podIP as pod_ip,
            lr.name as router,
            collect({
                type: nat.type,
                logical_ip: nat.logical_ip,
                external_ip: nat.external_ip,
                external_mac: nat.external_mac
            }) as nat_rules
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
        Show how a Service maps to backend Pods through LoadBalancer.

        Shows: Service → LoadBalancer → Backend Pods

        Args:
            namespace: Service namespace
            service_name: Service name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find the service
        MATCH (s:Service {namespace: $namespace, name: $service_name})

        // Find LoadBalancer(s) for the service
        OPTIONAL MATCH (s)-[:BACKED_BY]->(lb:LoadBalancer)

        // Find backend pods (via selector labels)
        OPTIONAL MATCH (p:Pod {namespace: $namespace})
        WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])

        RETURN
            s.name as service_name,
            s.clusterIP as cluster_ip,
            s.type as service_type,
            s.selector as selector,
            lb.vips as lb_vips,
            collect({
                pod: p.name,
                ip: p.podIP,
                phase: p.phase,
                node: p.nodeName
            }) as backend_pods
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
        Show which pods are affected by a NetworkPolicy.

        Args:
            namespace: NetworkPolicy namespace
            policy_name: NetworkPolicy name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find the NetworkPolicy
        MATCH (np:NetworkPolicy {namespace: $namespace, name: $policy_name})

        // Find pods that match the podSelector
        OPTIONAL MATCH (p:Pod {namespace: $namespace})
        WHERE ALL(key IN keys(np.podSelector) WHERE p.labels[key] = np.podSelector[key])

        // Find their LSPs
        OPTIONAL MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)

        RETURN
            np.name as policy_name,
            np.podSelector as pod_selector,
            np.policyTypes as policy_types,
            collect({
                pod: p.name,
                ip: p.podIP,
                lsp: lsp.name,
                labels: p.labels
            }) as affected_pods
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
        Show EgressIP assignments for a namespace.

        Args:
            namespace: Namespace to check

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find EgressIP for namespace
        MATCH (eip:EgressIP)
        WHERE $namespace IN eip.namespaceSelector OR eip.namespace = $namespace

        // Find pods in namespace
        OPTIONAL MATCH (p:Pod {namespace: $namespace})

        // Find egress nodes
        OPTIONAL MATCH (n:Node)
        WHERE n.name IN eip.egressIPs

        RETURN
            eip.name as egress_ip_name,
            eip.egressIPs as egress_ips,
            eip.namespaceSelector as namespace_selector,
            collect(DISTINCT p.name) as pods,
            collect(DISTINCT n.name) as egress_nodes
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
        Show which LogicalSwitchPorts are in a PortGroup.

        PortGroups are used by NetworkPolicies to group pods.

        Args:
            port_group_name: PortGroup name

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find the PortGroup
        MATCH (pg:PortGroup {name: $port_group_name})

        // Find member LSPs
        OPTIONAL MATCH (pg)-[:CONTAINS]->(lsp:LogicalSwitchPort)

        // Find corresponding pods
        OPTIONAL MATCH (lsp)<-[:MAPPED_TO]-(p:Pod)

        RETURN
            pg.name as port_group,
            pg.external_ids as external_ids,
            collect({
                lsp: lsp.name,
                pod: p.name,
                namespace: p.namespace,
                ip: p.podIP
            }) as members
        """

        return {
            'name': 'port_group_membership',
            'description': f'Membership of PortGroup {port_group_name}',
            'query': query,
            'params': {
                'port_group_name': port_group_name
            }
        }

    @staticmethod
    def router_path_trace(src_namespace: str, dst_namespace: str) -> Dict[str, Any]:
        """
        Trace routing between two namespaces.

        Shows LogicalRouter paths between namespace networks.

        Args:
            src_namespace: Source namespace
            dst_namespace: Destination namespace

        Returns:
            Query dict with Cypher query and parameters
        """
        query = """
        // Find source namespace pods
        MATCH (p1:Pod {namespace: $src_namespace})
        WITH p1 LIMIT 1
        MATCH (p1)-[:MAPPED_TO]->(lsp1:LogicalSwitchPort)
        MATCH (lsp1)-[:ATTACHED_TO]->(ls1:LogicalSwitch)

        // Find destination namespace pods
        MATCH (p2:Pod {namespace: $dst_namespace})
        WITH p1, lsp1, ls1, p2 LIMIT 1
        MATCH (p2)-[:MAPPED_TO]->(lsp2:LogicalSwitchPort)
        MATCH (lsp2)-[:ATTACHED_TO]->(ls2:LogicalSwitch)

        // Find router path
        MATCH path = (ls1)<-[:ATTACHED_TO]-(:LogicalRouterPort)-[:ATTACHED_TO]->(:LogicalRouter)
                      <-[:ATTACHED_TO]-(:LogicalRouterPort)-[:ATTACHED_TO]->(ls2)

        RETURN
            $src_namespace as src_namespace,
            $dst_namespace as dst_namespace,
            ls1.name as src_switch,
            ls2.name as dst_switch,
            [n IN nodes(path) WHERE n:LogicalRouter | n.name] as routers,
            [n IN nodes(path) WHERE n:LogicalRouterPort | n.name] as router_ports
        """

        return {
            'name': 'router_path_trace',
            'description': f'Router path from {src_namespace} to {dst_namespace}',
            'query': query,
            'params': {
                'src_namespace': src_namespace,
                'dst_namespace': dst_namespace
            }
        }

    @staticmethod
    def nbdb_sbdb_consistency() -> Dict[str, Any]:
        """
        Check consistency between NBDB and SBDB.

        Verifies:
        - Every LogicalSwitchPort has a PortBinding
        - Every PortBinding references an existing LSP
        - Chassis assignments are valid

        Returns:
            Query dict with Cypher query
        """
        query = """
        // Find LSPs without PortBindings
        MATCH (lsp:LogicalSwitchPort)
        WHERE NOT (lsp)<-[:BINDS]-(:PortBinding)
        AND lsp.type <> 'router'
        AND lsp.type <> 'localnet'

        WITH collect({lsp: lsp.name, type: lsp.type}) as lsps_without_pb

        // Find PortBindings without LSPs
        MATCH (pb:PortBinding)
        WHERE NOT (pb)-[:BINDS]->(:LogicalSwitchPort)

        WITH lsps_without_pb, collect({pb: pb.logical_port, chassis: pb.chassis}) as pbs_without_lsp

        // Find PortBindings without valid Chassis
        MATCH (pb:PortBinding)
        WHERE pb.chassis IS NOT NULL
        AND NOT (pb)-[:BOUND_TO]->(:Chassis)

        RETURN
            lsps_without_pb as lsps_missing_port_binding,
            pbs_without_lsp as port_bindings_missing_lsp,
            collect({pb: pb.logical_port, chassis: pb.chassis}) as port_bindings_missing_chassis
        """

        return {
            'name': 'nbdb_sbdb_consistency',
            'description': 'Check NBDB-SBDB consistency',
            'query': query,
            'params': {}
        }

    @classmethod
    def list_queries(cls) -> List[str]:
        """List all available query names."""
        return [
            'pod_connectivity_path',
            'orphaned_lsps',
            'missing_acls_for_pod',
            'nat_rules_for_pod',
            'service_endpoint_mapping',
            'network_policy_impact',
            'egress_ip_assignment',
            'port_group_membership',
            'router_path_trace',
            'nbdb_sbdb_consistency'
        ]

    @classmethod
    def get_query_description(cls, query_name: str) -> str:
        """Get description of a query."""
        descriptions = {
            'pod_connectivity_path': 'Trace network path between two pods through OVN infrastructure',
            'orphaned_lsps': 'Find LogicalSwitchPorts not mapped to any Pod',
            'missing_acls_for_pod': 'Check if a pod has expected ACLs from NetworkPolicies',
            'nat_rules_for_pod': 'List NAT rules affecting a specific pod',
            'service_endpoint_mapping': 'Show how a Service maps to backend Pods',
            'network_policy_impact': 'Show which pods are affected by a NetworkPolicy',
            'egress_ip_assignment': 'Show EgressIP assignments for a namespace',
            'port_group_membership': 'Show which LogicalSwitchPorts are in a PortGroup',
            'router_path_trace': 'Trace routing between two namespaces',
            'nbdb_sbdb_consistency': 'Check consistency between NBDB and SBDB'
        }
        return descriptions.get(query_name, 'No description available')
