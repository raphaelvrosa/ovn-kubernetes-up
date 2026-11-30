#!/usr/bin/env python3
"""
Debug Query Runner for OVN-Kubernetes Knowledge Graph
======================================================
CLI tool to run predefined debugging queries against Neo4j.

Usage:
    # Pod connectivity path
    python3 run_debug_query.py connectivity \\
        --pod1 default/nginx \\
        --pod2 kube-system/coredns

    # Orphaned LSPs
    python3 run_debug_query.py orphaned-lsps

    # Service endpoints
    python3 run_debug_query.py service-endpoints \\
        --namespace default \\
        --service my-service

    # List all queries
    python3 run_debug_query.py list
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

try:
    from neo4j import GraphDatabase
except ImportError:
    print("ERROR: neo4j driver not installed. Install with: pip install neo4j")
    sys.exit(1)

from debug_queries import DebugQueries


class QueryRunner:
    """Runs debugging queries against Neo4j."""

    def __init__(self, uri: str, user: str, password: str):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))

    def close(self):
        """Close Neo4j connection."""
        self.driver.close()

    def run_query(self, query_dict: dict, output_format: str = 'table') -> None:
        """
        Execute a query and display results.

        Args:
            query_dict: Query dictionary with 'query' and 'params'
            output_format: Output format ('table', 'json', 'csv')
        """
        print(f"\n{'=' * 80}")
        print(f"Query: {query_dict['name']}")
        print(f"Description: {query_dict['description']}")
        print(f"{'=' * 80}\n")

        with self.driver.session() as session:
            result = session.run(query_dict['query'], query_dict['params'])
            records = list(result)

            if not records:
                print("No results found.\n")
                return

            if output_format == 'json':
                self._output_json(records)
            elif output_format == 'csv':
                self._output_csv(records)
            else:
                self._output_table(records)

    def _output_table(self, records):
        """Output results as a formatted table."""
        if not records:
            return

        # Get column headers
        headers = list(records[0].keys())

        # Calculate column widths
        widths = {}
        for header in headers:
            widths[header] = len(str(header))
            for record in records:
                value = record[header]
                if value is None:
                    value = ''
                # Handle complex types
                if isinstance(value, (list, dict)):
                    value_str = json.dumps(value, indent=2)
                else:
                    value_str = str(value)
                widths[header] = max(widths[header], len(value_str))

        # Print header
        header_line = ' | '.join(h.ljust(widths[h]) for h in headers)
        print(header_line)
        print('-' * len(header_line))

        # Print rows
        for record in records:
            row = []
            for header in headers:
                value = record[header]
                if value is None:
                    value = ''
                elif isinstance(value, (list, dict)):
                    value = json.dumps(value)
                else:
                    value = str(value)
                row.append(value.ljust(widths[header]))
            print(' | '.join(row))

        print(f"\nTotal results: {len(records)}\n")

    def _output_json(self, records):
        """Output results as JSON."""
        results = []
        for record in records:
            row = {}
            for key in record.keys():
                value = record[key]
                # Convert Neo4j types to JSON-serializable types
                if hasattr(value, '__dict__'):
                    value = dict(value)
                row[key] = value
            results.append(row)

        print(json.dumps(results, indent=2))
        print(f"\nTotal results: {len(records)}\n")

    def _output_csv(self, records):
        """Output results as CSV."""
        import csv
        import io

        if not records:
            return

        output = io.StringIO()
        headers = list(records[0].keys())
        writer = csv.DictWriter(output, fieldnames=headers)

        writer.writeheader()
        for record in records:
            row = {}
            for key in headers:
                value = record[key]
                if value is None:
                    value = ''
                elif isinstance(value, (list, dict)):
                    value = json.dumps(value)
                else:
                    value = str(value)
                row[key] = value
            writer.writerow(row)

        print(output.getvalue())
        print(f"\nTotal results: {len(records)}\n")


def parse_pod_arg(pod_arg: str) -> tuple:
    """Parse namespace/pod argument."""
    parts = pod_arg.split('/')
    if len(parts) != 2:
        raise ValueError(f"Invalid pod format: {pod_arg}. Expected: namespace/podname")
    return parts[0], parts[1]


def main():
    parser = argparse.ArgumentParser(
        description='Run debugging queries against OVN-Kubernetes knowledge graph',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # List all available queries
  python3 run_debug_query.py list

  # Pod connectivity path
  python3 run_debug_query.py connectivity \\
    --pod1 default/nginx \\
    --pod2 kube-system/coredns

  # Orphaned LSPs
  python3 run_debug_query.py orphaned-lsps

  # Service endpoints
  python3 run_debug_query.py service-endpoints \\
    --namespace default --service my-service

  # NetworkPolicy impact
  python3 run_debug_query.py network-policy \\
    --namespace default --policy deny-all

  # NBDB-SBDB consistency
  python3 run_debug_query.py consistency
"""
    )

    parser.add_argument(
        'query',
        choices=[
            'list', 'connectivity', 'orphaned-lsps', 'missing-acls',
            'nat-rules', 'service-endpoints', 'network-policy',
            'egress-ip', 'port-group', 'router-path', 'consistency'
        ],
        help='Query to run'
    )

    # Pod arguments
    parser.add_argument('--pod1', help='Source pod (namespace/name)')
    parser.add_argument('--pod2', help='Destination pod (namespace/name)')

    # Common arguments
    parser.add_argument('--namespace', help='Namespace')
    parser.add_argument('--pod', help='Pod name')
    parser.add_argument('--service', help='Service name')
    parser.add_argument('--policy', help='NetworkPolicy name')
    parser.add_argument('--port-group', help='PortGroup name')

    # Neo4j connection
    parser.add_argument(
        '--neo4j-url',
        default='bolt://localhost:7687',
        help='Neo4j connection URL (default: bolt://localhost:7687)'
    )
    parser.add_argument(
        '--neo4j-user',
        default='neo4j',
        help='Neo4j username (default: neo4j)'
    )
    parser.add_argument(
        '--neo4j-password',
        help='Neo4j password (or set NEO4J_PASSWORD env var)'
    )

    # Output format
    parser.add_argument(
        '--format',
        choices=['table', 'json', 'csv'],
        default='table',
        help='Output format (default: table)'
    )

    args = parser.parse_args()

    # List queries
    if args.query == 'list':
        print("\nAvailable Queries:")
        print("=" * 80)
        for query_name in DebugQueries.list_queries():
            desc = DebugQueries.get_query_description(query_name)
            print(f"\n{query_name}")
            print(f"  {desc}")
        print()
        return

    # Get Neo4j password
    import os
    password = args.neo4j_password or os.environ.get('NEO4J_PASSWORD')
    if not password:
        print("ERROR: Neo4j password required. Use --neo4j-password or set NEO4J_PASSWORD env var")
        sys.exit(1)

    # Create query runner
    runner = QueryRunner(args.neo4j_url, args.neo4j_user, password)

    try:
        # Build query based on command
        query_dict = None

        if args.query == 'connectivity':
            if not args.pod1 or not args.pod2:
                print("ERROR: --pod1 and --pod2 required for connectivity query")
                sys.exit(1)
            ns1, name1 = parse_pod_arg(args.pod1)
            ns2, name2 = parse_pod_arg(args.pod2)
            query_dict = DebugQueries.pod_connectivity_path(ns1, name1, ns2, name2)

        elif args.query == 'orphaned-lsps':
            query_dict = DebugQueries.orphaned_lsps()

        elif args.query == 'missing-acls':
            if not args.namespace or not args.pod:
                print("ERROR: --namespace and --pod required for missing-acls query")
                sys.exit(1)
            query_dict = DebugQueries.missing_acls_for_pod(args.namespace, args.pod)

        elif args.query == 'nat-rules':
            if not args.namespace or not args.pod:
                print("ERROR: --namespace and --pod required for nat-rules query")
                sys.exit(1)
            query_dict = DebugQueries.nat_rules_for_pod(args.namespace, args.pod)

        elif args.query == 'service-endpoints':
            if not args.namespace or not args.service:
                print("ERROR: --namespace and --service required for service-endpoints query")
                sys.exit(1)
            query_dict = DebugQueries.service_endpoint_mapping(args.namespace, args.service)

        elif args.query == 'network-policy':
            if not args.namespace or not args.policy:
                print("ERROR: --namespace and --policy required for network-policy query")
                sys.exit(1)
            query_dict = DebugQueries.network_policy_impact(args.namespace, args.policy)

        elif args.query == 'egress-ip':
            if not args.namespace:
                print("ERROR: --namespace required for egress-ip query")
                sys.exit(1)
            query_dict = DebugQueries.egress_ip_assignment(args.namespace)

        elif args.query == 'port-group':
            if not args.port_group:
                print("ERROR: --port-group required for port-group query")
                sys.exit(1)
            query_dict = DebugQueries.port_group_membership(args.port_group)

        elif args.query == 'router-path':
            if not args.pod1 or not args.pod2:
                print("ERROR: --pod1 and --pod2 required for router-path query")
                sys.exit(1)
            ns1, _ = parse_pod_arg(args.pod1)
            ns2, _ = parse_pod_arg(args.pod2)
            query_dict = DebugQueries.router_path_trace(ns1, ns2)

        elif args.query == 'consistency':
            query_dict = DebugQueries.nbdb_sbdb_consistency()

        # Run query
        if query_dict:
            runner.run_query(query_dict, args.format)

    finally:
        runner.close()


if __name__ == '__main__':
    main()
