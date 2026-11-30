#!/usr/bin/env python3
"""
Neo4j Knowledge Graph Validation
==================================
Runs validation queries against Neo4j to verify ontology data integrity.

Usage:
    python3 validate_neo4j.py --uri bolt://localhost:7687
"""

import argparse
from neo4j import GraphDatabase

class Neo4jValidator:
    """Validates knowledge graph in Neo4j."""

    def __init__(self, uri: str, user: str = "neo4j", password: str = "ovnkubernetes"):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.results = []

    def run_query(self, name: str, query: str, expected_min: int = 0):
        """Run query and collect results."""
        print(f"\n[Query] {name}")
        print(f"  Cypher: {query[:100]}...")

        with self.driver.session() as session:
            result = session.run(query)
            records = list(result)

            print(f"  Results: {len(records)} rows")

            if len(records) >= expected_min:
                print(f"  ✅ PASS (expected >= {expected_min})")
                self.results.append((name, True, len(records)))
            else:
                print(f"  ❌ FAIL (expected >= {expected_min}, got {len(records)})")
                self.results.append((name, False, len(records)))

            return records

    def validate_all(self):
        """Run all validation queries."""
        print("=" * 60)
        print("Neo4j Knowledge Graph Validation")
        print("=" * 60)

        # Query 1: Count all nodes
        self.run_query(
            "Total Nodes",
            "MATCH (n) RETURN count(n) AS count",
            expected_min=100
        )

        # Query 2: Count all relationships
        self.run_query(
            "Total Relationships",
            "MATCH ()-[r]->() RETURN count(r) AS count",
            expected_min=10
        )

        # Query 3: Pod nodes
        self.run_query(
            "Pod Nodes",
            "MATCH (p:Pod) RETURN p.id AS id, p.name AS name LIMIT 10",
            expected_min=3
        )

        # Query 4: Node nodes
        self.run_query(
            "Kubernetes Nodes",
            "MATCH (n:Node) RETURN n.id AS id, n.name AS name",
            expected_min=3
        )

        # Query 5: LogicalSwitch nodes
        self.run_query(
            "Logical Switches",
            "MATCH (ls:LogicalSwitch) RETURN ls.id AS id, ls.name AS name",
            expected_min=3
        )

        # Query 6: Pod → LSP relationships
        records = self.run_query(
            "Pod → LSP Relationships",
            """
            MATCH (p:Pod)-[r:MAPPEDTO]->(lsp:LogicalSwitchPort)
            RETURN p.id AS pod, lsp.id AS lsp
            LIMIT 10
            """,
            expected_min=1
        )
        if records:
            for rec in records[:3]:
                print(f"    {rec['pod']} → {rec['lsp']}")

        # Query 7: Pod → Node relationships
        records = self.run_query(
            "Pod → Node Scheduling",
            """
            MATCH (p:Pod)-[r:SCHEDULEDON]->(n:Node)
            RETURN p.name AS pod, n.name AS node
            LIMIT 10
            """,
            expected_min=3
        )
        if records:
            for rec in records[:5]:
                print(f"    {rec['pod']} scheduled on {rec['node']}")

        # Query 8: LSP → LS relationships
        records = self.run_query(
            "LSP → LS Attachments",
            """
            MATCH (lsp:LogicalSwitchPort)-[r:ATTACHEDTO]->(ls:LogicalSwitch)
            RETURN lsp.id AS lsp, ls.name AS switch
            LIMIT 10
            """,
            expected_min=3
        )
        if records:
            for rec in records[:3]:
                print(f"    {rec['lsp']} attached to {rec['switch']}")

        # Query 9: Pod connectivity analysis
        records = self.run_query(
            "Pod Connectivity Paths",
            """
            MATCH (p1:Pod)-[:MAPPEDTO]->(lsp1:LogicalSwitchPort)
                  -[:ATTACHEDTO]->(ls:LogicalSwitch)
                  <-[:ATTACHEDTO]-(lsp2:LogicalSwitchPort)
                  <-[:MAPPEDTO]-(p2:Pod)
            WHERE p1 <> p2
            RETURN p1.name AS pod1, p2.name AS pod2, ls.name AS switch
            LIMIT 5
            """,
            expected_min=1
        )
        if records:
            for rec in records[:3]:
                print(f"    {rec['pod1']} ↔ {rec['pod2']} via {rec['switch']}")

        # Query 10: Orphaned LSPs (resource leak detection)
        records = self.run_query(
            "Orphaned LSPs (no pod)",
            """
            MATCH (lsp:LogicalSwitchPort)
            WHERE NOT (lsp)<-[:MAPPEDTO]-(:Pod)
              AND NOT lsp.id CONTAINS 'stor-'
              AND NOT lsp.id CONTAINS 'jtor-'
              AND NOT lsp.id CONTAINS 'tstor-'
            RETURN lsp.id AS orphaned_lsp
            LIMIT 10
            """,
            expected_min=0  # Should be 0 or few orphans
        )
        if records:
            print(f"    ⚠️  Found {len(records)} orphaned LSPs")
            for rec in records[:3]:
                print(f"      - {rec['orphaned_lsp']}")

        # Query 11: Namespace distribution
        records = self.run_query(
            "Pods per Namespace",
            """
            MATCH (p:Pod)-[:INNAMESPACE]->(ns:Namespace)
            RETURN ns.name AS namespace, count(p) AS pod_count
            ORDER BY pod_count DESC
            """,
            expected_min=1
        )
        if records:
            for rec in records[:5]:
                print(f"    {rec['namespace']}: {rec['pod_count']} pods")

        # Query 12: Router topology
        records = self.run_query(
            "Router Policies",
            """
            MATCH (rp:RouterPolicy)-[:APPLIEDTO]->(lr:LogicalRouter)
            RETURN rp.priority AS priority, lr.name AS router
            ORDER BY priority DESC
            LIMIT 5
            """,
            expected_min=1
        )
        if records:
            for rec in records[:3]:
                print(f"    Priority {rec['priority']} on {rec['router']}")

        # Summary
        print("\n" + "=" * 60)
        print("Validation Summary")
        print("=" * 60)

        passed = sum(1 for _, success, _ in self.results if success)
        failed = sum(1 for _, success, _ in self.results if not success)

        for name, success, count in self.results:
            status = "✅" if success else "❌"
            print(f"{status} {name}: {count} results")

        print()
        print(f"Total Queries: {len(self.results)}")
        print(f"Passed: {passed} ✅")
        print(f"Failed: {failed} ❌")
        print()

        if failed == 0:
            print("✅ ALL VALIDATIONS PASSED")
            return True
        else:
            print(f"❌ {failed} VALIDATIONS FAILED")
            return False

    def close(self):
        """Close Neo4j connection."""
        self.driver.close()


def main():
    parser = argparse.ArgumentParser(description='Validate Neo4j knowledge graph')
    parser.add_argument('--uri', type=str, default='bolt://localhost:7687', help='Neo4j URI')
    parser.add_argument('--user', type=str, default='neo4j', help='Neo4j username')
    parser.add_argument('--password', type=str, default='ovnkubernetes', help='Neo4j password')

    args = parser.parse_args()

    validator = Neo4jValidator(args.uri, args.user, args.password)

    try:
        success = validator.validate_all()
        validator.close()
        return 0 if success else 1
    except Exception as e:
        print(f"\n❌ Validation failed: {e}")
        validator.close()
        return 1


if __name__ == '__main__':
    exit(main())
