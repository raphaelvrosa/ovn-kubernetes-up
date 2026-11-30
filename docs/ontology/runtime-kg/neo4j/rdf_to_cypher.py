#!/usr/bin/env python3
"""
RDF to Cypher Converter
========================
Converts RDF triples to Neo4j Cypher CREATE statements.

Usage:
    python3 rdf_to_cypher.py --rdf runtime-kg-linked.ttl --output import.cypher
"""

import argparse
import sys
from pathlib import Path
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS

OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")

class RDFToCypherConverter:
    """Converts RDF to Cypher CREATE statements."""

    def __init__(self, rdf_file: Path):
        self.rdf_file = rdf_file
        self.graph = Graph()
        self.cypher_statements = []
        self.node_ids = {}  # URI -> Neo4j variable name

    def load_rdf(self):
        """Load RDF graph."""
        print(f"Loading RDF: {self.rdf_file}")
        self.graph.parse(str(self.rdf_file), format='turtle')
        print(f"Loaded {len(self.graph)} triples")

    def escape_string(self, value: str) -> str:
        """Escape string for Cypher."""
        return value.replace('"', '\\"').replace("'", "\\'")

    def uri_to_var(self, uri: URIRef) -> str:
        """Convert URI to Neo4j variable name."""
        if uri in self.node_ids:
            return self.node_ids[uri]

        # Extract last part of URI
        uri_str = str(uri)
        var_name = uri_str.split('/')[-1].replace('-', '_').replace('.', '_')
        var_name = f"n{len(self.node_ids)}_{var_name[:20]}"  # Limit length
        self.node_ids[uri] = var_name
        return var_name

    def generate_nodes(self):
        """Generate CREATE statements for nodes."""
        print("\nGenerating node CREATE statements...")

        # Group nodes by type
        query = """
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

        SELECT ?node ?type
        WHERE {
            ?node rdf:type ?type .
        }
        """

        node_count = 0
        for row in self.graph.query(query):
            node_uri = row.node
            node_type = str(row.type).split('#')[-1]

            # Skip ontology metadata
            if 'Extraction' in node_type:
                continue

            var_name = self.uri_to_var(node_uri)

            # Collect properties
            properties = {}
            for p, o in self.graph.predicate_objects(subject=node_uri):
                prop_name = str(p).split('#')[-1]

                if prop_name == 'type':
                    continue

                if isinstance(o, Literal):
                    properties[prop_name] = f'"{self.escape_string(str(o))}"'

            # Generate CREATE statement
            props_str = ", ".join([f"{k}: {v}" for k, v in properties.items()])
            if props_str:
                cypher = f"CREATE ({var_name}:{node_type} {{{props_str}}});"
            else:
                cypher = f"CREATE ({var_name}:{node_type});"

            self.cypher_statements.append(cypher)
            node_count += 1

        print(f"  Generated {node_count} node CREATE statements")

    def generate_relationships(self):
        """Generate CREATE statements for relationships."""
        print("\nGenerating relationship CREATE statements...")

        # Find all object properties (relationships)
        relationship_count = 0
        processed = set()

        for s, p, o in self.graph:
            # Skip if predicate is RDF/RDFS/OWL metadata
            pred_str = str(p)
            if any(ns in pred_str for ns in ['rdf-syntax-ns', 'rdf-schema', '2002/07/owl']):
                continue

            # Skip if object is a literal
            if isinstance(o, Literal):
                continue

            # Skip if subject or object not in our nodes
            if s not in self.node_ids or o not in self.node_ids:
                continue

            # Create unique key
            key = (s, p, o)
            if key in processed:
                continue
            processed.add(key)

            src_var = self.node_ids[s]
            dst_var = self.node_ids[o]
            rel_type = str(p).split('#')[-1].upper()

            cypher = f"MATCH (src), (dst) WHERE id(src) = id({src_var}) AND id(dst) = id({dst_var}) CREATE (src)-[:{rel_type}]->(dst);"
            self.cypher_statements.append(cypher)
            relationship_count += 1

        print(f"  Generated {relationship_count} relationship CREATE statements")

    def convert(self) -> list:
        """Convert RDF to Cypher."""
        print("=" * 60)
        print("RDF to Cypher Conversion")
        print("=" * 60)

        self.load_rdf()
        self.generate_nodes()
        self.generate_relationships()

        print("\n" + "=" * 60)
        print(f"Generated {len(self.cypher_statements)} Cypher statements")
        print("=" * 60)

        return self.cypher_statements


def main():
    parser = argparse.ArgumentParser(
        description='Convert RDF to Neo4j Cypher'
    )
    parser.add_argument(
        '--rdf',
        type=Path,
        required=True,
        help='RDF file (Turtle format)'
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path('import.cypher'),
        help='Output Cypher file'
    )

    args = parser.parse_args()

    if not args.rdf.exists():
        print(f"Error: RDF file not found: {args.rdf}", file=sys.stderr)
        sys.exit(1)

    converter = RDFToCypherConverter(args.rdf)
    statements = converter.convert()

    # Write to file
    print(f"\nWriting Cypher to {args.output}...")
    with open(args.output, 'w') as f:
        f.write("// Neo4j Import Statements\n")
        f.write(f"// Source: {args.rdf}\n")
        f.write(f"// Statements: {len(statements)}\n\n")
        for stmt in statements:
            f.write(stmt + "\n")

    print(f"✅ Conversion complete: {args.output}")
    sys.exit(0)


if __name__ == '__main__':
    main()
