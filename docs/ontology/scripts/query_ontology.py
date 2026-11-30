#!/usr/bin/env python3
"""
OVN-Kubernetes Ontology SPARQL Query Interface
===============================================
Run SPARQL queries against the merged OVN-Kubernetes ontology.

Features:
- Load merged ontology from TTL file
- Execute SPARQL queries with result formatting
- Provide example queries for common use cases
- Export results to JSON/CSV/Markdown formats

Requirements:
    pip install rdflib

Usage:
    # Run example queries
    python3 query_ontology.py

    # Run specific query
    python3 query_ontology.py --query "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 10"

    # Run saved query by name
    python3 query_ontology.py --example controllers

    # Export results
    python3 query_ontology.py --example test-coverage --format json
"""

import sys
import json
import argparse
from pathlib import Path
from typing import List, Dict, Any
from rdflib import Graph, Namespace
from rdflib.plugins.sparql import prepareQuery
from tabulate import tabulate


# Ontology namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")
OVN = Namespace("http://ovn-kubernetes.io/ontology/ovn#")
FLOW = Namespace("http://ovn-kubernetes.io/ontology/flow#")


class OntologyQueryInterface:
    """SPARQL query interface for OVN-Kubernetes ontology."""

    def __init__(self, ontology_file: Path):
        self.ontology_file = ontology_file
        self.graph = Graph()
        self._load_ontology()

    def _load_ontology(self):
        """Load merged ontology into RDF graph."""
        print(f"Loading ontology from {self.ontology_file}...")
        self.graph.parse(self.ontology_file, format="turtle")
        print(f"  ✅ Loaded {len(self.graph)} triples")
        print()

    def execute_query(self, query_string: str) -> List[Dict[str, Any]]:
        """Execute SPARQL query and return results."""
        try:
            results = self.graph.query(query_string)
            return [
                {str(var): str(row[var]) for var in results.vars}
                for row in results
            ]
        except Exception as e:
            print(f"❌ Query execution failed: {e}")
            return []

    def format_results(self, results: List[Dict[str, Any]], format: str = "table") -> str:
        """Format query results for display."""
        if not results:
            return "No results found."

        if format == "json":
            return json.dumps(results, indent=2)
        elif format == "csv":
            if not results:
                return ""
            headers = list(results[0].keys())
            lines = [",".join(headers)]
            for row in results:
                lines.append(",".join(str(row.get(h, "")) for h in headers))
            return "\n".join(lines)
        elif format == "markdown":
            if not results:
                return ""
            return tabulate(results, headers="keys", tablefmt="github")
        else:  # table
            if not results:
                return ""
            return tabulate(results, headers="keys", tablefmt="grid")

    def run_example_query(self, example_name: str, format: str = "table"):
        """Run a saved example query."""
        queries = get_example_queries()
        if example_name not in queries:
            print(f"❌ Unknown example query: {example_name}")
            print(f"Available examples: {', '.join(queries.keys())}")
            return

        query_info = queries[example_name]
        print("=" * 80)
        print(f"Query: {query_info['name']}")
        print("=" * 80)
        print(f"Description: {query_info['description']}")
        print()
        print("SPARQL Query:")
        print("-" * 80)
        print(query_info['query'])
        print("-" * 80)
        print()

        results = self.execute_query(query_info['query'])
        print(f"Results ({len(results)} rows):")
        print(self.format_results(results, format))
        print()

        return results


def get_example_queries() -> Dict[str, Dict[str, str]]:
    """Get example SPARQL queries demonstrating ontology capabilities."""
    return {
        # Basic Queries
        "controllers": {
            "name": "List All Controllers",
            "description": "Get all controllers with labels and types",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?type
WHERE {
    {
        ?controller a ovnk:ClusterController .
        BIND("Cluster" AS ?type)
    } UNION {
        ?controller a ovnk:ZoneController .
        BIND("Zone" AS ?type)
    } UNION {
        ?controller a ovnk:NodeController .
        BIND("Node" AS ?type)
    }
    ?controller rdfs:label ?label .
}
ORDER BY ?type ?label
"""
        },

        "crds": {
            "name": "List All CRDs",
            "description": "Get all Custom Resource Definitions with API details",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?crd ?label ?apiGroup ?apiVersion
WHERE {
    ?crd a ovnk:CRD .
    ?crd rdfs:label ?label .
    OPTIONAL { ?crd ovnk:apiGroup ?apiGroup }
    OPTIONAL { ?crd ovnk:apiVersion ?apiVersion }
}
ORDER BY ?label
"""
        },

        "ovn-resources": {
            "name": "List All OVN Resources",
            "description": "Get all OVN NBDB and SBDB resources",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?resource ?label ?database
WHERE {
    ?resource a ovnk:OVNResource .
    ?resource rdfs:label ?label .
    OPTIONAL { ?resource ovnk:database ?database }
}
ORDER BY ?database ?label
"""
        },

        "traffic-flows": {
            "name": "List All Traffic Flows",
            "description": "Get all documented traffic flows with protocols",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?flow ?label ?protocol
WHERE {
    ?flow a ovnk:TrafficFlow .
    ?flow rdfs:label ?label .
    OPTIONAL { ?flow ovnk:protocol ?protocol }
}
ORDER BY ?label
"""
        },

        # Relationship Queries
        "controller-watches": {
            "name": "Controller Watch Relationships",
            "description": "Show which controllers watch which Kubernetes/CRD resources",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?controllerLabel ?resource ?resourceLabel
WHERE {
    ?controller ovnk:watches ?resource .
    ?controller rdfs:label ?controllerLabel .
    ?resource rdfs:label ?resourceLabel .
}
ORDER BY ?controllerLabel ?resourceLabel
"""
        },

        "controller-creates": {
            "name": "Controller Create Relationships",
            "description": "Show which controllers create which OVN resources",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?controllerLabel ?resource ?resourceLabel
WHERE {
    ?controller ovnk:creates ?resource .
    ?controller rdfs:label ?controllerLabel .
    ?resource rdfs:label ?resourceLabel .
}
ORDER BY ?controllerLabel ?resourceLabel
"""
        },

        "controller-deletes": {
            "name": "Controller Delete Relationships",
            "description": "Show which controllers delete which OVN resources",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?controllerLabel ?resource ?resourceLabel
WHERE {
    ?controller ovnk:deletes ?resource .
    ?controller rdfs:label ?controllerLabel .
    ?resource rdfs:label ?resourceLabel .
}
ORDER BY ?controllerLabel ?resourceLabel
"""
        },

        # Test Coverage Queries
        "test-coverage": {
            "name": "E2E Test Coverage",
            "description": "Show controllers with E2E test coverage",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?testFile ?testCount
WHERE {
    ?controller ovnk:hasE2ETest ?testBlock .
    ?controller rdfs:label ?label .
    OPTIONAL { ?testBlock ovnk:testFile ?testFile }
    OPTIONAL { ?testBlock ovnk:testCount ?testCount }
}
ORDER BY ?label
"""
        },

        "untested-controllers": {
            "name": "Controllers Without E2E Tests",
            "description": "Find controllers that lack E2E test coverage",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?type
WHERE {
    {
        ?controller a ovnk:ClusterController .
        BIND("Cluster" AS ?type)
    } UNION {
        ?controller a ovnk:ZoneController .
        BIND("Zone" AS ?type)
    } UNION {
        ?controller a ovnk:NodeController .
        BIND("Node" AS ?type)
    }
    ?controller rdfs:label ?label .
    FILTER NOT EXISTS { ?controller ovnk:hasE2ETest ?test }
}
ORDER BY ?type ?label
"""
        },

        # Documentation Queries
        "doc-coverage": {
            "name": "Documentation Coverage",
            "description": "Show controllers with documentation and quality metrics",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?docStatus ?wordCount ?hasDiagrams ?hasExamples
WHERE {
    ?controller ovnk:hasDocumentation ?doc .
    ?controller rdfs:label ?label .
    OPTIONAL { ?doc ovnk:docStatus ?docStatus }
    OPTIONAL { ?doc ovnk:wordCount ?wordCount }
    OPTIONAL { ?doc ovnk:hasDiagrams ?hasDiagrams }
    OPTIONAL { ?doc ovnk:hasExamples ?hasExamples }
}
ORDER BY ?label
"""
        },

        "undocumented-controllers": {
            "name": "Controllers Without Documentation",
            "description": "Find controllers that lack documentation metadata",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?type
WHERE {
    {
        ?controller a ovnk:ClusterController .
        BIND("Cluster" AS ?type)
    } UNION {
        ?controller a ovnk:ZoneController .
        BIND("Zone" AS ?type)
    } UNION {
        ?controller a ovnk:NodeController .
        BIND("Node" AS ?type)
    }
    ?controller rdfs:label ?label .
    FILTER NOT EXISTS { ?controller ovnk:hasDocumentation ?doc }
}
ORDER BY ?type ?label
"""
        },

        # Complex Queries
        "egressip-full": {
            "name": "EgressIP Complete Analysis",
            "description": "Complete view of EgressIP controllers (watches, creates, tests, docs)",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX ctrl: <http://ovn-kubernetes.io/ontology/controller#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?controller ?label ?type ?watches ?creates ?hasTest ?hasDoc
WHERE {
    {
        ?controller a ovnk:ClusterController .
        BIND("Cluster" AS ?type)
    } UNION {
        ?controller a ovnk:ZoneController .
        BIND("Zone" AS ?type)
    } UNION {
        ?controller a ovnk:NodeController .
        BIND("Node" AS ?type)
    }
    ?controller rdfs:label ?label .
    FILTER(CONTAINS(?label, "EgressIP"))
    OPTIONAL { ?controller ovnk:watches ?watches }
    OPTIONAL { ?controller ovnk:creates ?creates }
    BIND(EXISTS { ?controller ovnk:hasE2ETest ?t } AS ?hasTest)
    BIND(EXISTS { ?controller ovnk:hasDocumentation ?d } AS ?hasDoc)
}
ORDER BY ?type ?label
"""
        },

        "resource-ownership": {
            "name": "OVN Resource Ownership",
            "description": "Show which controllers are responsible for each OVN resource",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?resource ?resourceLabel ?controller ?controllerLabel ?operation
WHERE {
    ?resource a ovnk:OVNResource .
    ?resource rdfs:label ?resourceLabel .
    {
        ?controller ovnk:creates ?resource .
        BIND("creates" AS ?operation)
    } UNION {
        ?controller ovnk:modifies ?resource .
        BIND("modifies" AS ?operation)
    } UNION {
        ?controller ovnk:deletes ?resource .
        BIND("deletes" AS ?operation)
    }
    ?controller rdfs:label ?controllerLabel .
}
ORDER BY ?resourceLabel ?operation ?controllerLabel
"""
        },

        "completeness": {
            "name": "Ontology Completeness Metrics",
            "description": "Calculate coverage metrics for controllers",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

SELECT
    (COUNT(*) AS ?totalControllers)
    (SUM(?hasWatches) AS ?controllersWithWatches)
    (SUM(?hasCreates) AS ?controllersWithCreates)
    (SUM(?hasDeletes) AS ?controllersWithDeletes)
    (SUM(?hasTests) AS ?controllersWithTests)
    (SUM(?hasDocs) AS ?controllersWithDocs)
WHERE {
    {
        { ?controller a ovnk:ClusterController }
        UNION { ?controller a ovnk:ZoneController }
        UNION { ?controller a ovnk:NodeController }
    }
    BIND(IF(EXISTS { ?controller ovnk:watches ?w }, 1, 0) AS ?hasWatches)
    BIND(IF(EXISTS { ?controller ovnk:creates ?c }, 1, 0) AS ?hasCreates)
    BIND(IF(EXISTS { ?controller ovnk:deletes ?d }, 1, 0) AS ?hasDeletes)
    BIND(IF(EXISTS { ?controller ovnk:hasE2ETest ?t }, 1, 0) AS ?hasTests)
    BIND(IF(EXISTS { ?controller ovnk:hasDocumentation ?doc }, 1, 0) AS ?hasDocs)
}
"""
        },

        # Traffic Flow Queries
        "flow-components": {
            "name": "Traffic Flow Components",
            "description": "Show which components are involved in each traffic flow",
            "query": """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?flow ?flowLabel ?component ?componentLabel
WHERE {
    ?flow a ovnk:TrafficFlow .
    ?flow rdfs:label ?flowLabel .
    ?flow ovnk:involves ?component .
    ?component rdfs:label ?componentLabel .
}
ORDER BY ?flowLabel ?componentLabel
"""
        },

        # Provenance Queries
        "provenance-summary": {
            "name": "Provenance Summary",
            "description": "Show triple counts by source (hand-written vs extracted)",
            "query": """
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

SELECT ?source ?creator (COUNT(*) AS ?tripleCount)
WHERE {
    ?prov a ovnk:Provenance .
    ?prov dcterms:source ?source .
    ?prov dcterms:creator ?creator .
    OPTIONAL { ?prov ovnk:tripleCount ?tripleCount }
}
GROUP BY ?source ?creator
ORDER BY ?source
"""
        }
    }


def list_example_queries():
    """List all available example queries."""
    queries = get_example_queries()
    print("=" * 80)
    print("Available Example Queries")
    print("=" * 80)
    print()

    categories = {
        "Basic Queries": ["controllers", "crds", "ovn-resources", "traffic-flows"],
        "Relationship Queries": ["controller-watches", "controller-creates", "controller-deletes"],
        "Test Coverage": ["test-coverage", "untested-controllers"],
        "Documentation": ["doc-coverage", "undocumented-controllers"],
        "Complex Analysis": ["egressip-full", "resource-ownership", "completeness"],
        "Traffic Flows": ["flow-components"],
        "Provenance": ["provenance-summary"]
    }

    for category, query_names in categories.items():
        print(f"📁 {category}")
        print("-" * 80)
        for name in query_names:
            if name in queries:
                print(f"  • {name:30s} - {queries[name]['description']}")
        print()


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Query OVN-Kubernetes ontology with SPARQL"
    )
    parser.add_argument(
        "--ontology",
        type=Path,
        default=Path(__file__).parent.parent / "schema" / "merged" / "ovnk-merged.ttl",
        help="Path to merged ontology file (default: ../schema/merged/ovnk-merged.ttl)"
    )
    parser.add_argument(
        "--example",
        type=str,
        help="Run example query by name (use --list to see available)"
    )
    parser.add_argument(
        "--query",
        type=str,
        help="Execute custom SPARQL query"
    )
    parser.add_argument(
        "--format",
        choices=["table", "json", "csv", "markdown"],
        default="table",
        help="Output format (default: table)"
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all available example queries"
    )

    args = parser.parse_args()

    # List queries and exit
    if args.list:
        list_example_queries()
        return

    # Validate ontology file
    if not args.ontology.exists():
        print(f"❌ Ontology file not found: {args.ontology}")
        sys.exit(1)

    # Initialize query interface
    interface = OntologyQueryInterface(args.ontology)

    # Run example query
    if args.example:
        interface.run_example_query(args.example, args.format)
        return

    # Run custom query
    if args.query:
        print("Executing custom query...")
        print()
        results = interface.execute_query(args.query)
        print(f"Results ({len(results)} rows):")
        print(interface.format_results(results, args.format))
        return

    # No query specified - run default demo
    print("=" * 80)
    print("OVN-Kubernetes Ontology Query Interface")
    print("=" * 80)
    print()
    print("Usage:")
    print("  --list                  List all example queries")
    print("  --example <name>        Run example query")
    print("  --query <SPARQL>        Run custom SPARQL query")
    print("  --format <format>       Output format (table, json, csv, markdown)")
    print()
    print("Examples:")
    print("  python3 query_ontology.py --list")
    print("  python3 query_ontology.py --example controllers")
    print("  python3 query_ontology.py --example test-coverage --format json")
    print()
    print("Running default demo (3 example queries)...")
    print()

    # Run a few demo queries
    for example in ["controllers", "test-coverage", "completeness"]:
        interface.run_example_query(example, args.format)


if __name__ == "__main__":
    main()
