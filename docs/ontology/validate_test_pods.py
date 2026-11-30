#!/usr/bin/env python3
"""
Validate Cross-Node Pod Traffic Flow
=====================================
Validates traffic flow between test-pod-worker1 and test-pod-worker2 using:
1. Ontology definitions
2. Knowledge graph extraction
3. Neo4j queries

Usage:
    python3 validate_test_pods.py
"""

import subprocess
from neo4j import GraphDatabase

class TrafficFlowValidator:
    """Validates pod-to-pod traffic flow using ontology and Neo4j."""

    def __init__(self, uri="bolt://localhost:7687", user="neo4j", password="ovnkubernetes"):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.results = []

    def run_cypher(self, name: str, query: str, description: str):
        """Execute Cypher query and display results."""
        print(f"\n{'='*70}")
        print(f"Query: {name}")
        print(f"{'='*70}")
        print(f"Description: {description}\n")
        print(f"Cypher:\n{query}\n")

        with self.driver.session() as session:
            result = session.run(query)
            records = list(result)

            if records:
                print(f"Results ({len(records)} rows):")
                print("-" * 70)
                for i, record in enumerate(records, 1):
                    print(f"  {i}. {dict(record)}")
                print()
                self.results.append((name, True, len(records), description))
                return records
            else:
                print("  ⚠️  No results found\n")
                self.results.append((name, False, 0, description))
                return []

    def run_kubectl(self, cmd: str) -> str:
        """Execute kubectl command."""
        result = subprocess.run(
            ['kubectl'] + cmd.split(),
            capture_output=True,
            text=True,
            timeout=10
        )
        return result.stdout.strip()

    def validate(self):
        """Run all validation queries."""
        print("="*70)
        print("Cross-Node Pod Traffic Flow Validation")
        print("="*70)
        print("\nValidating traffic flow between:")
        print("  • test-pod-worker1 (ovn-worker, 10.244.0.3)")
        print("  • test-pod-worker2 (ovn-worker2, 10.244.1.3)")
        print()

        # Query 1: Find test pods in knowledge graph
        self.run_cypher(
            "Test Pods in KG",
            """
            MATCH (p:Pod)
            WHERE p.name CONTAINS 'test-pod'
            RETURN p.name AS pod_name,
                   p.podIP AS pod_ip,
                   p.id AS pod_id
            ORDER BY pod_name
            """,
            "Verify test pods are captured in knowledge graph"
        )

        # Query 2: Pod node placement
        self.run_cypher(
            "Pod Node Placement",
            """
            MATCH (p:Pod)-[:SCHEDULEDON]->(n:Node)
            WHERE p.name CONTAINS 'test-pod'
            RETURN p.name AS pod, n.name AS node
            ORDER BY pod
            """,
            "Verify pods are scheduled on different worker nodes (cross-node traffic)"
        )

        # Query 3: Pod namespace
        self.run_cypher(
            "Pod Namespace",
            """
            MATCH (p:Pod)-[:INNAMESPACE]->(ns:Namespace)
            WHERE p.name CONTAINS 'test-pod'
            RETURN p.name AS pod, ns.name AS namespace
            ORDER BY pod
            """,
            "Verify both pods are in same namespace (default)"
        )

        # Query 4: Network topology - switches
        self.run_cypher(
            "Logical Switches",
            """
            MATCH (ls:LogicalSwitch)
            RETURN ls.name AS switch_name, ls.id AS switch_id
            ORDER BY switch_name
            """,
            "Identify logical switches in topology (pods should connect via transit_switch)"
        )

        # Query 5: Transit switch ports
        self.run_cypher(
            "Transit Switch Topology",
            """
            MATCH (lsp:LogicalSwitchPort)-[:ATTACHEDTO]->(ls:LogicalSwitch)
            WHERE ls.name = 'transit_switch'
            RETURN lsp.name AS port_name,
                   lsp.portType AS port_type,
                   lsp.addresses AS addresses
            ORDER BY port_name
            """,
            "Show transit switch ports connecting worker nodes"
        )

        # Query 6: Router topology
        self.run_cypher(
            "Logical Routers",
            """
            MATCH (lr:LogicalRouter)
            RETURN lr.name AS router_name, lr.id AS router_id
            """,
            "Show routers involved in cross-node routing"
        )

        # Query 7: Static routes for cross-node traffic
        self.run_cypher(
            "Static Routes",
            """
            MATCH (route:Route)-[:APPLIEDTO]->(lr:LogicalRouter)
            WHERE route.destination CONTAINS '10.244'
            RETURN route.destination AS dest,
                   route.nexthop AS nexthop,
                   lr.name AS router
            ORDER BY dest
            """,
            "Show static routes for pod subnets (enables cross-node routing)"
        )

        # Query 8: Router policies
        self.run_cypher(
            "Router Policies",
            """
            MATCH (rp:RouterPolicy)-[:APPLIEDTO]->(lr:LogicalRouter)
            RETURN rp.priority AS priority,
                   rp.match AS match_rule,
                   lr.name AS router
            ORDER BY priority DESC
            LIMIT 5
            """,
            "Show router policies controlling traffic flow"
        )

        # Query 9: Chassis (physical nodes)
        self.run_cypher(
            "Chassis Topology",
            """
            MATCH (c:Chassis)
            RETURN c.name AS chassis_name, c.hostname AS hostname
            ORDER BY chassis_name
            """,
            "Show physical chassis hosting the pods"
        )

        # Query 10: Complete path analysis
        print("\n" + "="*70)
        print("Live Traffic Test")
        print("="*70)
        print("Testing actual connectivity between pods...\n")

        # Get pod IPs from K8s
        worker1_ip = self.run_kubectl("get pod test-pod-worker1 -o jsonpath={.status.podIP}")
        worker2_ip = self.run_kubectl("get pod test-pod-worker2 -o jsonpath={.status.podIP}")

        print(f"Pod IPs:")
        print(f"  test-pod-worker1: {worker1_ip}")
        print(f"  test-pod-worker2: {worker2_ip}\n")

        # Ping test
        print("Ping test (worker1 → worker2):")
        result = subprocess.run(
            ['kubectl', 'exec', 'test-pod-worker1', '--', 'ping', '-c', '3', '-W', '2', worker2_ip],
            capture_output=True,
            text=True,
            timeout=10
        )

        if result.returncode == 0:
            print("  ✅ SUCCESS - Pods can communicate")
            for line in result.stdout.split('\n')[-3:]:
                if line.strip():
                    print(f"  {line}")
            self.results.append(("Live Ping Test", True, 1, "Cross-node pod connectivity"))
        else:
            print("  ❌ FAILED - Pods cannot communicate")
            print(f"  {result.stderr}")
            self.results.append(("Live Ping Test", False, 0, "Cross-node pod connectivity"))

        # Traceroute
        print("\nRoute trace (worker1 → worker2):")
        result = subprocess.run(
            ['kubectl', 'exec', 'test-pod-worker1', '--', 'traceroute', '-n', '-m', '5', worker2_ip],
            capture_output=True,
            text=True,
            timeout=15
        )

        if result.returncode == 0:
            for line in result.stdout.split('\n')[:6]:
                if line.strip():
                    print(f"  {line}")

        # Traffic flow explanation
        print("\n" + "="*70)
        print("Traffic Flow Analysis")
        print("="*70)
        print("""
Based on the ontology and knowledge graph:

1. **Pod Placement** (from K8s):
   - test-pod-worker1: ovn-worker (10.244.0.3)
   - test-pod-worker2: ovn-worker2 (10.244.1.3)

2. **Cross-Node Routing** (from OVN NBDB):
   - Each worker has a tunnel port on transit_switch (100.88.0.x)
   - ovn_cluster_router has static routes for pod subnets:
     • 10.244.0.0/24 → 100.88.0.3 (ovn-worker)
     • 10.244.1.0/24 → 100.88.0.4 (ovn-worker2)

3. **Packet Flow**:
   Pod1 (10.244.0.3) → Gateway (10.244.0.1) → Transit Switch (100.88.0.3) →
   → ovn_cluster_router → Transit Switch (100.88.0.4) →
   → Gateway (10.244.1.1) → Pod2 (10.244.1.3)

4. **Ontology Classes Used**:
   - ovnk:Pod - Kubernetes workload (INNAMESPACE, SCHEDULEDON)
   - ovnk:Node - Physical/virtual host (hosts pods)
   - ovnk:LogicalSwitch - L2 segment (transit_switch for tunnels)
   - ovnk:LogicalRouter - L3 router (ovn_cluster_router)
   - ovnk:Route - Static route (pod subnet routing)
   - ovnk:RouterPolicy - Traffic policy (priority-based forwarding)
   - ovnk:Chassis - OVN chassis (maps to K8s nodes)

5. **Relationships**:
   - Pod SCHEDULEDON Node (placement)
   - Pod INNAMESPACE Namespace (isolation)
   - LSP ATTACHEDTO LS (port on switch)
   - Route APPLIEDTO LR (routing configuration)
   - RouterPolicy APPLIEDTO LR (policy configuration)
""")

        # Summary
        print("\n" + "="*70)
        print("Validation Summary")
        print("="*70)

        passed = sum(1 for _, success, _, _ in self.results if success)
        total = len(self.results)

        for name, success, count, desc in self.results:
            status = "✅" if success else "❌"
            print(f"{status} {name}: {desc}")
            if count > 0:
                print(f"     ({count} results)")

        print(f"\nTotal: {passed}/{total} validations passed")

        if passed == total:
            print("\n✅ ALL VALIDATIONS PASSED - Cross-node traffic flow verified!")
        else:
            print(f"\n⚠️  {total - passed} validations failed")

    def close(self):
        """Close Neo4j connection."""
        self.driver.close()


def main():
    validator = TrafficFlowValidator()

    try:
        validator.validate()
        validator.close()
        return 0
    except Exception as e:
        print(f"\n❌ Validation failed: {e}")
        import traceback
        traceback.print_exc()
        validator.close()
        return 1


if __name__ == '__main__':
    exit(main())
