#!/usr/bin/env python3
"""
OWL Ontology to Neo4j Schema Generator
========================================
Generates Neo4j schema (constraints, indexes) from OWL ontology.

Usage:
    python3 owl_to_neo4j_schema.py --ontology ../../schema/merged/ovnk-merged.ttl --output neo4j-schema.cypher
"""

import argparse
import sys
from pathlib import Path
from rdflib import Graph, Namespace
from rdflib.namespace import RDF, RDFS, OWL

OVNK = Namespace("http://ovn-kubernetes.io/ontology#")

class Neo4jSchemaGenerator:
    """Generates Neo4j schema from OWL ontology."""

    def __init__(self, ontology_file: Path):
        self.ontology_file = ontology_file
        self.graph = Graph()
        self.cypher_statements = []

    def load_ontology(self):
        """Load OWL ontology."""
        print(f"Loading ontology: {self.ontology_file}")
        self.graph.parse(str(self.ontology_file), format='turtle')
        print(f"Loaded {len(self.graph)} triples")

    def generate_node_constraints(self):
        """Generate uniqueness constraints for node labels."""
        print("\nGenerating node constraints...")

        # Query for OWL classes
        query = """
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT DISTINCT ?cls ?label
        WHERE {
            ?cls a owl:Class .
            OPTIONAL { ?cls rdfs:label ?label }
        }
        """

        class_count = 0
        for row in self.graph.query(query):
            class_name = str(row.cls).split('#')[-1]

            # Generate constraint on name property
            constraint = f"CREATE CONSTRAINT {class_name}_name IF NOT EXISTS FOR (n:{class_name}) REQUIRE n.name IS UNIQUE;"
            self.cypher_statements.append(constraint)
            class_count += 1

        print(f"  Generated {class_count} node constraints")

    def generate_indexes(self):
        """Generate indexes for common properties."""
        print("\nGenerating indexes...")

        # Common node types that need indexes
        indexed_types = [
            ('Pod', ['namespace', 'podIP']),
            ('Node', ['internalIP', 'hostname']),
            ('LogicalSwitchPort', ['uuid']),
            ('LogicalSwitch', ['uuid']),
            ('Chassis', ['hostname']),
        ]

        index_count = 0
        for node_type, properties in indexed_types:
            for prop in properties:
                index = f"CREATE INDEX {node_type}_{prop} IF NOT EXISTS FOR (n:{node_type}) ON (n.{prop});"
                self.cypher_statements.append(index)
                index_count += 1

        print(f"  Generated {index_count} indexes")

    def generate_schema(self) -> list:
        """Generate complete Neo4j schema."""
        print("=" * 60)
        print("Neo4j Schema Generation from OWL Ontology")
        print("=" * 60)

        self.load_ontology()
        self.generate_node_constraints()
        self.generate_indexes()

        print("\n" + "=" * 60)
        print(f"Generated {len(self.cypher_statements)} Cypher statements")
        print("=" * 60)

        return self.cypher_statements


def main():
    parser = argparse.ArgumentParser(
        description='Generate Neo4j schema from OWL ontology'
    )
    parser.add_argument(
        '--ontology',
        type=Path,
        required=True,
        help='OWL ontology file (Turtle format)'
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path('neo4j-schema.cypher'),
        help='Output Cypher file'
    )

    args = parser.parse_args()

    if not args.ontology.exists():
        print(f"Error: Ontology file not found: {args.ontology}", file=sys.stderr)
        sys.exit(1)

    generator = Neo4jSchemaGenerator(args.ontology)
    statements = generator.generate_schema()

    # Write to file
    print(f"\nWriting schema to {args.output}...")
    with open(args.output, 'w') as f:
        f.write("// Neo4j Schema Generated from OWL Ontology\n")
        f.write(f"// Source: {args.ontology}\n")
        f.write(f"// Statements: {len(statements)}\n\n")
        for stmt in statements:
            f.write(stmt + "\n")

    print(f"✅ Schema generation complete: {args.output}")
    sys.exit(0)


if __name__ == '__main__':
    main()
