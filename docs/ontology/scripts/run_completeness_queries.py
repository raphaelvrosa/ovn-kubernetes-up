#!/usr/bin/env python3
"""
OVN-Kubernetes Ontology Completeness Queries
=============================================
Runs SPARQL completeness checks from common-queries.sparql Section 7.

Requirements:
    pip install rdflib

Usage:
    python3 run_completeness_queries.py
"""

import sys
from pathlib import Path
from rdflib import Graph


class CompletenessChecker:
    """Runs completeness validation queries against the ontology."""

    def __init__(self, schema_dir: Path):
        self.schema_dir = schema_dir
        self.graph = Graph()
        self.issues = []

    def load_ontology(self):
        """Load merged ontology."""
        merged_file = self.schema_dir / "merged" / "ovnk-merged.ttl"

        print("Loading merged ontology...")
        print(f"  Loading {merged_file.name}...", end=" ")
        self.graph.parse(merged_file, format="turtle")
        print("✅")

        print(f"\nLoaded {len(self.graph)} triples total")
        print()

    def run_queries(self):
        """Run all completeness validation queries."""
        print("=" * 80)
        print("Running Completeness Validation Queries")
        print("=" * 80)
        print()

        # Query 7.1: Controllers Without OVSDB Operations
        self._query_controllers_without_ovsdb()

        # Query 7.2: OVN Resources Without Creators
        self._query_resources_without_creators()

        # Query 7.3: Flows Without Latency Metrics
        self._query_flows_without_latency()

        # Summary
        print()
        print("=" * 80)
        print("Completeness Summary")
        print("=" * 80)

        if not self.issues:
            print("✅ All completeness checks passed!")
            return True
        else:
            print(f"Found {len(self.issues)} completeness issues:")
            for issue in self.issues:
                print(f"  ⚠️  {issue}")
            return False

    def _query_controllers_without_ovsdb(self):
        """Query 7.1: Controllers Without OVSDB Operations."""
        print("Query 7.1: Controllers Without OVSDB Operations")
        print("-" * 80)

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?controller ?label WHERE {
            ?controller a ovnk:Controller .
            ?controller rdfs:label ?label .
            ?controller ovnk:watches ?crd .
            FILTER NOT EXISTS {
                {?controller ovnk:creates ?resource} UNION
                {?controller ovnk:modifies ?resource} UNION
                {?controller ovnk:deletes ?resource}
            }
        }
        ORDER BY ?label
        """

        results = self.graph.query(query)
        result_list = list(results)

        if result_list:
            print(f"Found {len(result_list)} controllers that watch CRDs but don't create/modify/delete OVN resources:")
            for row in result_list:
                print(f"  - {row.label}")
                self.issues.append(
                    f"Controller '{row.label}' watches CRDs but has no OVSDB operations (creates/modifies/deletes)"
                )
        else:
            print("✅ All controllers that watch CRDs also perform OVSDB operations")

        print()

    def _query_resources_without_creators(self):
        """Query 7.2: OVN Resources Without Creators."""
        print("Query 7.2: OVN Resources Without Creators")
        print("-" * 80)

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?resource ?label WHERE {
            {
                ?resource a ovnk:NBDBResource .
            } UNION {
                ?resource a ?type .
                ?type rdfs:subClassOf ovnk:NBDBResource .
            }
            ?resource rdfs:label ?label .
            FILTER NOT EXISTS { ?controller ovnk:creates ?resource }
        }
        ORDER BY ?label
        """

        results = self.graph.query(query)
        result_list = list(results)

        if result_list:
            print(f"Found {len(result_list)} OVN resources with no documented creator:")
            for row in result_list:
                print(f"  - {row.label}")
            print()
            print("Note: These resources may be created dynamically or by external components")
        else:
            print("✅ All OVN resources have documented creators")

        print()

    def _query_flows_without_latency(self):
        """Query 7.3: Flows Without Latency Metrics."""
        print("Query 7.3: Flows Without Latency Metrics")
        print("-" * 80)

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?flow ?label WHERE {
            {
                ?flow a ovnk:TrafficFlow .
            } UNION {
                ?flow a ?type .
                ?type rdfs:subClassOf ovnk:TrafficFlow .
            }
            ?flow rdfs:label ?label .
            FILTER NOT EXISTS { ?flow ovnk:latency ?latency }
        }
        ORDER BY ?label
        """

        results = self.graph.query(query)
        result_list = list(results)

        if result_list:
            print(f"Found {len(result_list)} traffic flows missing latency metrics:")
            for row in result_list:
                print(f"  - {row.label}")
                self.issues.append(f"Traffic flow '{row.label}' is missing latency metric")
        else:
            print("✅ All traffic flows have latency metrics documented")

        print()

    def run_informational_queries(self):
        """Run informational queries for documentation."""
        print("=" * 80)
        print("Informational Queries")
        print("=" * 80)
        print()

        # CRD Priority Hierarchy
        self._query_crd_priority()

        # Most Complex Traffic Flows
        self._query_complex_flows()

    def _query_crd_priority(self):
        """Show CRD priority hierarchy."""
        print("CRD Priority Hierarchy (Egress)")
        print("-" * 80)

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?crd ?label ?priority WHERE {
            ?crd a ovnk:EgressCRD .
            ?crd rdfs:label ?label .
            OPTIONAL { ?crd ovnk:priority ?priority }
        }
        ORDER BY DESC(?priority)
        """

        results = self.graph.query(query)

        for row in results:
            priority = row.priority if row.priority else "100 (default)"
            print(f"  {priority:>3s}  {row.label}")

        print()

    def _query_complex_flows(self):
        """Show traffic flows by complexity (number of resources)."""
        print("Traffic Flow Complexity (by number of resources)")
        print("-" * 80)

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?flow ?label (COUNT(?resource) AS ?resourceCount) WHERE {
            {
                ?flow a ovnk:TrafficFlow .
            } UNION {
                ?flow a ?type .
                ?type rdfs:subClassOf ovnk:TrafficFlow .
            }
            ?flow rdfs:label ?label .
            ?flow ovnk:flowsThrough ?resource .
        }
        GROUP BY ?flow ?label
        ORDER BY DESC(?resourceCount)
        LIMIT 10
        """

        results = self.graph.query(query)

        for row in results:
            print(f"  {row.resourceCount:>2} resources: {row.label}")

        print()


def main():
    """Main entry point."""
    # Find schema directory
    script_dir = Path(__file__).parent
    schema_dir = script_dir.parent / "schema"

    if not schema_dir.exists():
        print(f"❌ Schema directory not found: {schema_dir}")
        sys.exit(1)

    # Run queries
    checker = CompletenessChecker(schema_dir)
    checker.load_ontology()
    success = checker.run_queries()
    checker.run_informational_queries()

    # Exit with appropriate code
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
