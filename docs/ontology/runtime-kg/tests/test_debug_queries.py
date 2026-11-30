#!/usr/bin/env python3
"""
Unit tests for debugging queries
"""

import pytest
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from queries.debug_queries import DebugQueries


class TestDebugQueries:
    """Test cases for DebugQueries."""

    def test_list_queries(self):
        """Test listing all available queries."""
        queries = DebugQueries.list_queries()

        assert isinstance(queries, list)
        assert len(queries) == 10

        # Check all expected queries are present
        expected = [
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

        for query_name in expected:
            assert query_name in queries

    def test_get_query_description(self):
        """Test getting query descriptions."""
        desc = DebugQueries.get_query_description('pod_connectivity_path')
        assert 'network path' in desc.lower()

        desc = DebugQueries.get_query_description('orphaned_lsps')
        assert 'logicalswitchport' in desc.lower()

    def test_pod_connectivity_path(self):
        """Test pod_connectivity_path query generation."""
        query_dict = DebugQueries.pod_connectivity_path(
            'default', 'nginx',
            'kube-system', 'coredns'
        )

        # Check structure
        assert 'name' in query_dict
        assert 'description' in query_dict
        assert 'query' in query_dict
        assert 'params' in query_dict

        # Check name
        assert query_dict['name'] == 'pod_connectivity_path'

        # Check params
        assert query_dict['params']['pod1_namespace'] == 'default'
        assert query_dict['params']['pod1_name'] == 'nginx'
        assert query_dict['params']['pod2_namespace'] == 'kube-system'
        assert query_dict['params']['pod2_name'] == 'coredns'

        # Check query contains expected patterns
        query = query_dict['query']
        assert 'MATCH' in query
        assert 'Pod' in query
        assert 'LogicalSwitchPort' in query
        assert 'LogicalSwitch' in query
        assert 'LogicalRouter' in query
        assert 'RETURN' in query

    def test_orphaned_lsps(self):
        """Test orphaned_lsps query generation."""
        query_dict = DebugQueries.orphaned_lsps()

        # Check structure
        assert query_dict['name'] == 'orphaned_lsps'
        assert query_dict['params'] == {}

        # Check query
        query = query_dict['query']
        assert 'LogicalSwitchPort' in query
        assert 'NOT' in query
        assert 'MAPPED_TO' in query
        assert 'Pod' in query

    def test_missing_acls_for_pod(self):
        """Test missing_acls_for_pod query generation."""
        query_dict = DebugQueries.missing_acls_for_pod('default', 'nginx')

        # Check structure
        assert query_dict['name'] == 'missing_acls_for_pod'

        # Check params
        assert query_dict['params']['namespace'] == 'default'
        assert query_dict['params']['pod_name'] == 'nginx'

        # Check query
        query = query_dict['query']
        assert 'NetworkPolicy' in query
        assert 'ACL' in query
        assert 'LogicalSwitch' in query

    def test_nat_rules_for_pod(self):
        """Test nat_rules_for_pod query generation."""
        query_dict = DebugQueries.nat_rules_for_pod('production', 'app-123')

        # Check structure
        assert query_dict['name'] == 'nat_rules_for_pod'

        # Check params
        assert query_dict['params']['namespace'] == 'production'
        assert query_dict['params']['pod_name'] == 'app-123'

        # Check query
        query = query_dict['query']
        assert 'NAT' in query
        assert 'LogicalRouter' in query

    def test_service_endpoint_mapping(self):
        """Test service_endpoint_mapping query generation."""
        query_dict = DebugQueries.service_endpoint_mapping('default', 'my-service')

        # Check structure
        assert query_dict['name'] == 'service_endpoint_mapping'

        # Check params
        assert query_dict['params']['namespace'] == 'default'
        assert query_dict['params']['service_name'] == 'my-service'

        # Check query
        query = query_dict['query']
        assert 'Service' in query
        assert 'LoadBalancer' in query
        assert 'Pod' in query
        assert 'selector' in query

    def test_network_policy_impact(self):
        """Test network_policy_impact query generation."""
        query_dict = DebugQueries.network_policy_impact('default', 'deny-all')

        # Check structure
        assert query_dict['name'] == 'network_policy_impact'

        # Check params
        assert query_dict['params']['namespace'] == 'default'
        assert query_dict['params']['policy_name'] == 'deny-all'

        # Check query
        query = query_dict['query']
        assert 'NetworkPolicy' in query
        assert 'podSelector' in query

    def test_egress_ip_assignment(self):
        """Test egress_ip_assignment query generation."""
        query_dict = DebugQueries.egress_ip_assignment('production')

        # Check structure
        assert query_dict['name'] == 'egress_ip_assignment'

        # Check params
        assert query_dict['params']['namespace'] == 'production'

        # Check query
        query = query_dict['query']
        assert 'EgressIP' in query
        assert 'Node' in query

    def test_port_group_membership(self):
        """Test port_group_membership query generation."""
        query_dict = DebugQueries.port_group_membership('my-port-group')

        # Check structure
        assert query_dict['name'] == 'port_group_membership'

        # Check params
        assert query_dict['params']['port_group_name'] == 'my-port-group'

        # Check query
        query = query_dict['query']
        assert 'PortGroup' in query
        assert 'LogicalSwitchPort' in query
        assert 'CONTAINS' in query

    def test_router_path_trace(self):
        """Test router_path_trace query generation."""
        query_dict = DebugQueries.router_path_trace('default', 'kube-system')

        # Check structure
        assert query_dict['name'] == 'router_path_trace'

        # Check params
        assert query_dict['params']['src_namespace'] == 'default'
        assert query_dict['params']['dst_namespace'] == 'kube-system'

        # Check query
        query = query_dict['query']
        assert 'LogicalRouter' in query
        assert 'LogicalRouterPort' in query
        assert 'path' in query

    def test_nbdb_sbdb_consistency(self):
        """Test nbdb_sbdb_consistency query generation."""
        query_dict = DebugQueries.nbdb_sbdb_consistency()

        # Check structure
        assert query_dict['name'] == 'nbdb_sbdb_consistency'
        assert query_dict['params'] == {}

        # Check query
        query = query_dict['query']
        assert 'LogicalSwitchPort' in query
        assert 'PortBinding' in query
        assert 'Chassis' in query

    def test_all_queries_have_required_fields(self):
        """Test that all queries return proper structure."""
        queries = [
            DebugQueries.pod_connectivity_path('ns1', 'pod1', 'ns2', 'pod2'),
            DebugQueries.orphaned_lsps(),
            DebugQueries.missing_acls_for_pod('ns', 'pod'),
            DebugQueries.nat_rules_for_pod('ns', 'pod'),
            DebugQueries.service_endpoint_mapping('ns', 'svc'),
            DebugQueries.network_policy_impact('ns', 'policy'),
            DebugQueries.egress_ip_assignment('ns'),
            DebugQueries.port_group_membership('pg'),
            DebugQueries.router_path_trace('ns1', 'ns2'),
            DebugQueries.nbdb_sbdb_consistency()
        ]

        for query_dict in queries:
            # Check all required fields
            assert 'name' in query_dict
            assert 'description' in query_dict
            assert 'query' in query_dict
            assert 'params' in query_dict

            # Check types
            assert isinstance(query_dict['name'], str)
            assert isinstance(query_dict['description'], str)
            assert isinstance(query_dict['query'], str)
            assert isinstance(query_dict['params'], dict)

            # Check query is not empty
            assert len(query_dict['query']) > 0

            # Check query contains basic Cypher keywords
            query = query_dict['query']
            assert 'MATCH' in query or 'match' in query

    def test_query_naming_convention(self):
        """Test that query names follow snake_case convention."""
        queries = DebugQueries.list_queries()

        for query_name in queries:
            # Should be snake_case (lowercase with underscores)
            assert query_name.islower() or '_' in query_name
            assert ' ' not in query_name
            assert '-' not in query_name


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
