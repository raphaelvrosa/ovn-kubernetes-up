#!/usr/bin/env python3
"""
Unified Knowledge Graph Validation Queries - Execution Script

Runs all unified validation queries against Neo4j database and displays results.

Usage:
    python3 run_unified_queries.py [--query QUERY_ID]

Examples:
    # Run all unified queries
    python3 run_unified_queries.py

    # Run specific query
    python3 run_unified_queries.py --query impact-analysis

    # Run with custom parameters
    python3 run_unified_queries.py --query impact-analysis --controller pod-zone
"""

import argparse
import json
import os
from pathlib import Path
from typing import Dict, Any, List, Optional

from neo4j import GraphDatabase


class UnifiedQueryRunner:
    """Execute unified validation queries against Neo4j."""

    def __init__(self, uri: str = "bolt://localhost:7687",
                 user: str = "neo4j", password: str = "ovnkubernetes"):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.query_dir = Path(__file__).parent

    def load_query(self, query_id: str) -> tuple[str, Dict[str, Any]]:
        """Load query from .cypher file and metadata from .json file."""
        cypher_file = self.query_dir / f"{query_id}.cypher"
        json_file = self.query_dir / f"{query_id}.json"

        if not cypher_file.exists():
            raise FileNotFoundError(f"Query file not found: {cypher_file}")

        with open(cypher_file) as f:
            query = f.read()

        metadata = {}
        if json_file.exists():
            with open(json_file) as f:
                metadata = json.load(f)

        return query, metadata

    def execute_query(self, query_id: str, parameters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Execute query and return results."""
        query, metadata = self.load_query(query_id)

        # Merge parameters from metadata and command line
        params = metadata.get('parameters', {}).copy()
        if parameters:
            params.update(parameters)

        results = []
        with self.driver.session() as session:
            result = session.run(query, **params)
            for record in result:
                results.append(dict(record))

        return results, metadata

    def run_impact_analysis(self, controller_name: str = "pod-zone"):
        """Run impact analysis query."""
        print(f"\n{'=' * 80}")
        print(f"QUERY 1: Impact Analysis - {controller_name}")
        print('=' * 80)

        results, metadata = self.execute_query('impact-analysis', {'controller_name': controller_name})

        if not results:
            print(f"⚠️  No results - controller '{controller_name}' not found or manages no pods")
            return

        for record in results:
            print(f"\n📊 **Impact Assessment**:")
            print(f"   Controller: {record.get('controller', 'Unknown')}")
            print(f"   Type: {record.get('controller_type', 'N/A')}")
            print(f"   Risk: {record.get('risk_assessment', 'Unknown')}")
            print(f"\n📈 **Affected Resources**:")
            print(f"   Running Pods: {record.get('affected_running_pods', 0)}")
            print(f"   Namespaces: {record.get('affected_namespace_count', 0)}")
            print(f"   Sample Namespaces: {record.get('namespaces', [])}")
            print(f"   Sample Pods: {record.get('sample_pod_names', [])}")

    def run_test_coverage_vs_usage(self):
        """Run test coverage vs usage query."""
        print(f"\n{'=' * 80}")
        print("QUERY 2: Test Coverage vs Production Usage")
        print('=' * 80)

        results, metadata = self.execute_query('test-coverage-vs-usage')

        if not results:
            print("✅ All controllers managing pods have E2E test coverage!")
            return

        print(f"\n⚠️  Found {len(results)} controllers with high usage but no E2E tests:\n")
        for i, record in enumerate(results, 1):
            print(f"{i}. {record.get('controller', 'Unknown')}")
            print(f"   Production Pods: {record.get('production_pods_managed', 0)}")
            print(f"   Priority: {record.get('priority', 'Unknown')}")
            print(f"   Recommended Action: {record.get('recommended_action', 'N/A')}")
            print()

    def run_root_cause_with_docs(self, source_pod: str = "test-pod-worker1",
                                   source_namespace: str = "default"):
        """Run root cause with docs query."""
        print(f"\n{'=' * 80}")
        print(f"QUERY 3: Root Cause Analysis - {source_namespace}/{source_pod}")
        print('=' * 80)

        results, metadata = self.execute_query('root-cause-with-docs', {
            'source_pod': source_pod,
            'source_namespace': source_namespace
        })

        if not results:
            print(f"⚠️  No blocking ACLs found for {source_namespace}/{source_pod}")
            return

        for record in results:
            diagnosis = record.get('diagnosis', {})
            runtime = diagnosis.get('runtime_issue', {})
            arch = diagnosis.get('architectural_context', {})
            actions = diagnosis.get('recommended_actions', [])

            print(f"\n🔴 **Runtime Issue**:")
            print(f"   Pod: {runtime.get('pod', 'Unknown')}")
            print(f"   IP: {runtime.get('pod_ip', 'Unknown')}")
            print(f"   Phase: {runtime.get('pod_phase', 'Unknown')}")
            print(f"   Blocking ACL: {runtime.get('blocking_acl_match', 'N/A')}")
            print(f"   Action: {runtime.get('blocking_acl_action', 'N/A')}")

            print(f"\n🏗️  **Architectural Context**:")
            print(f"   Responsible Controller: {arch.get('responsible_controller', 'Unknown')}")
            print(f"   Source Code: {arch.get('source_code_file', 'N/A')}")
            print(f"   Documentation: {arch.get('documentation_url', 'N/A')}")
            print(f"   Has E2E Tests: {arch.get('has_e2e_tests', False)}")

            print(f"\n💡 **Recommended Actions**:")
            for action in actions:
                print(f"   - {action}")

    def run_architectural_drift(self):
        """Run architectural drift detection query."""
        print(f"\n{'=' * 80}")
        print("QUERY 4: Architectural Drift Detection")
        print('=' * 80)

        results, metadata = self.execute_query('architectural-drift')

        if not results:
            print("✅ No drift detected!")
            return

        for record in results:
            report = record.get('drift_report', {})
            summary = report.get('summary', {})
            sample_acls = report.get('sample_undocumented_acls', [])

            print(f"\n📊 **Drift Summary**:")
            print(f"   Undocumented ACLs: {summary.get('total_undocumented_acls', 0)}")
            print(f"   Undocumented NATs: {summary.get('total_undocumented_nats', 0)}")
            print(f"   Total Drift: {summary.get('total_drift', 0)}")
            print(f"   Severity: {summary.get('severity', 'Unknown')}")

            if sample_acls:
                print(f"\n📝 **Sample Undocumented ACLs**:")
                for acl in sample_acls[:3]:
                    print(f"   - UUID: {acl.get('uuid', 'N/A')}")
                    print(f"     Match: {acl.get('match', 'N/A')}")
                    print(f"     Action: {acl.get('action', 'N/A')}")

    def run_controller_resource_summary(self, limit: int = 10):
        """Run controller resource summary query."""
        print(f"\n{'=' * 80}")
        print(f"QUERY 5: Controller Resource Summary (Top {limit})")
        print('=' * 80)

        # Modify query to add LIMIT
        query, metadata = self.load_query('controller-resource-summary')
        if 'LIMIT' not in query:
            query = query.rstrip() + f"\nLIMIT {limit}"

        results = []
        with self.driver.session() as session:
            result = session.run(query)
            for record in result:
                results.append(dict(record))

        if not results:
            print("⚠️  No controllers found")
            return

        print(f"\nFound {len(results)} active controllers:\n")
        for i, record in enumerate(results, 1):
            resources = record.get('runtime_resources', {})
            print(f"{i}. {record.get('controller', 'Unknown')}")
            print(f"   Type: {record.get('controller_type', 'N/A')}")
            print(f"   Status: {record.get('operational_status', 'Unknown')}")
            print(f"   Managed Pods: {resources.get('managed_pods', 0)}")
            print(f"   Generated ACLs: {resources.get('generated_acls', 0)}")
            print(f"   Generated NATs: {resources.get('generated_nats', 0)}")
            print(f"   Total Resources: {resources.get('total_resources', 0)}")
            print()

    def run_all_queries(self):
        """Run all unified queries."""
        self.run_impact_analysis()
        self.run_test_coverage_vs_usage()
        self.run_root_cause_with_docs()
        self.run_architectural_drift()
        self.run_controller_resource_summary()

    def close(self):
        """Close database connection."""
        self.driver.close()


def main():
    parser = argparse.ArgumentParser(description='Run unified knowledge graph validation queries')
    parser.add_argument('--query', choices=[
        'all', 'impact-analysis', 'test-coverage-vs-usage',
        'root-cause-with-docs', 'architectural-drift', 'controller-resource-summary'
    ], default='all', help='Query to run (default: all)')
    parser.add_argument('--controller', default='pod-zone', help='Controller name for impact-analysis')
    parser.add_argument('--pod', default='test-pod-worker1', help='Pod name for root-cause-with-docs')
    parser.add_argument('--namespace', default='default', help='Namespace for root-cause-with-docs')
    parser.add_argument('--limit', type=int, default=10, help='Result limit for controller-resource-summary')

    args = parser.parse_args()

    runner = UnifiedQueryRunner()

    try:
        if args.query == 'all':
            runner.run_all_queries()
        elif args.query == 'impact-analysis':
            runner.run_impact_analysis(args.controller)
        elif args.query == 'test-coverage-vs-usage':
            runner.run_test_coverage_vs_usage()
        elif args.query == 'root-cause-with-docs':
            runner.run_root_cause_with_docs(args.pod, args.namespace)
        elif args.query == 'architectural-drift':
            runner.run_architectural_drift()
        elif args.query == 'controller-resource-summary':
            runner.run_controller_resource_summary(args.limit)

        print(f"\n{'=' * 80}")
        print("✅ Query execution complete!")
        print('=' * 80)

    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

    finally:
        runner.close()

    return 0


if __name__ == '__main__':
    exit(main())
