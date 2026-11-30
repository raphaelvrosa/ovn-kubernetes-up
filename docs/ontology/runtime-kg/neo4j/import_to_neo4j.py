#!/usr/bin/env python3
"""
Import Runtime Knowledge Graph to Neo4j
========================================
Converts RDF runtime graph to Neo4j-compatible Cypher and imports via py2neo.

Usage:
    python3 import_to_neo4j.py --rdf runtime-kg-linked.ttl --uri bolt://localhost:7687
"""

import argparse
import sys
from pathlib import Path
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS
try:
    from neo4j import GraphDatabase
    HAS_NEO4J = True
except ImportError:
    HAS_NEO4J = False
    print("Warning: neo4j driver not available, will generate Cypher file only")

OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")

class Neo4jImporter:
    """Imports RDF graph to Neo4j."""

    def __init__(self, rdf_file: Path, neo4j_uri: str = None, user: str = "neo4j", password: str = "ovnkubernetes"):
        self.rdf_file = rdf_file
        self.neo4j_uri = neo4j_uri
        self.user = user
        self.password = password
        self.graph = Graph()
        self.driver = None
        self.cypher_statements = []

    def load_rdf(self):
        """Load RDF graph."""
        print(f"Loading RDF: {self.rdf_file}")
        self.graph.parse(str(self.rdf_file), format='turtle')
        print(f"Loaded {len(self.graph)} triples")

    def connect_neo4j(self):
        """Connect to Neo4j."""
        if not HAS_NEO4J or not self.neo4j_uri:
            return False

        try:
            self.driver = GraphDatabase.driver(self.neo4j_uri, auth=(self.user, self.password))
            # Test connection
            with self.driver.session() as session:
                result = session.run("RETURN 1 AS test")
                result.single()
            print(f"Connected to Neo4j at {self.neo4j_uri}")
            return True
        except Exception as e:
            print(f"Failed to connect to Neo4j: {e}")
            return False

    def clear_database(self):
        """Clear existing data."""
        if not self.driver:
            return

        print("Clearing existing data...")
        with self.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
        print("Database cleared")

    def escape_string(self, value: str) -> str:
        """Escape string for Cypher."""
        return value.replace('\\', '\\\\').replace('"', '\\"').replace("'", "\\'")

    def uri_to_id(self, uri: URIRef) -> str:
        """Convert URI to Neo4j node ID."""
        uri_str = str(uri)
        # Extract meaningful ID from URI - use UUID directly (no prefix)
        if '/pod/' in uri_str:
            return uri_str.split('/pod/')[-1].replace('/', '_')
        elif '/node/' in uri_str:
            return uri_str.split('/node/')[-1]
        elif '/ovn/ls/' in uri_str:
            return uri_str.split('/ls/')[-1]  # UUID only
        elif '/ovn/lsp/' in uri_str:
            return uri_str.split('/lsp/')[-1]  # UUID only
        elif '/ovn/lr/' in uri_str:
            return uri_str.split('/lr/')[-1]  # UUID only
        elif '/ovn/lrp/' in uri_str:
            return uri_str.split('/lrp/')[-1]  # UUID only
        elif '/ovn/chassis/' in uri_str:
            return uri_str.split('/chassis/')[-1]  # UUID only
        elif '/ovn/portbinding/' in uri_str:
            return uri_str.split('/portbinding/')[-1]  # UUID only
        elif '/ovn/datapath/' in uri_str:
            return uri_str.split('/datapath/')[-1]  # UUID only
        elif '/ovn/encap/' in uri_str:
            return uri_str.split('/encap/')[-1]  # UUID only
        elif '/namespace/' in uri_str:
            return f"ns_{uri_str.split('/namespace/')[-1]}"
        elif '/service/' in uri_str:
            return uri_str.split('/service/')[-1].replace('/', '_')
        else:
            # Generic fallback
            return uri_str.split('/')[-1].replace('-', '_').replace('.', '_')

    def get_node_type(self, uri: URIRef) -> str:
        """Get Neo4j node label from RDF type."""
        # Query for type
        for _, _, obj in self.graph.triples((uri, RDF.type, None)):
            type_str = str(obj)
            if '#' in type_str:
                return type_str.split('#')[-1]
        return "Unknown"

    def generate_nodes(self):
        """Generate node CREATE statements."""
        print("\nGenerating nodes...")

        nodes_by_type = {}

        # Collect all nodes
        for subj in self.graph.subjects():
            if isinstance(subj, URIRef):
                node_type = self.get_node_type(subj)
                if node_type == "Unknown" or node_type == "Extraction":
                    continue

                if node_type not in nodes_by_type:
                    nodes_by_type[node_type] = []

                # Collect properties
                properties = {'id': self.uri_to_id(subj)}
                for pred, obj in self.graph.predicate_objects(subject=subj):
                    pred_name = str(pred).split('#')[-1]
                    if pred_name == 'type':
                        continue
                    if isinstance(obj, Literal):
                        prop_value = str(obj)
                        # Handle special characters
                        if isinstance(obj.value, str):
                            properties[pred_name] = self.escape_string(prop_value)
                        else:
                            properties[pred_name] = prop_value

                nodes_by_type[node_type].append((subj, properties))

        # Generate Cypher for each type
        for node_type, nodes in nodes_by_type.items():
            print(f"  Creating {len(nodes)} {node_type} nodes...")

            for uri, props in nodes:
                # Build property string
                prop_parts = []
                for key, value in props.items():
                    if isinstance(value, str):
                        prop_parts.append(f'{key}: "{value}"')
                    else:
                        prop_parts.append(f'{key}: {value}')

                props_str = ", ".join(prop_parts)
                cypher = f"CREATE (:{node_type} {{{props_str}}});"
                self.cypher_statements.append(cypher)

        total_nodes = sum(len(nodes) for nodes in nodes_by_type.values())
        print(f"  Generated {total_nodes} node CREATE statements")

    def generate_relationships(self):
        """Generate relationship CREATE statements."""
        print("\nGenerating relationships...")

        rel_count = 0

        for subj, pred, obj in self.graph:
            # Skip RDF/RDFS/OWL metadata
            pred_str = str(pred)
            if any(ns in pred_str for ns in ['rdf-syntax-ns', 'rdf-schema', '2002/07/owl']):
                continue

            # Skip if object is literal
            if isinstance(obj, Literal):
                continue

            # Skip if subject or object not a URI
            if not isinstance(subj, URIRef) or not isinstance(obj, URIRef):
                continue

            # Create relationship
            src_id = self.uri_to_id(subj)
            dst_id = self.uri_to_id(obj)
            rel_type = str(pred).split('#')[-1].upper()

            cypher = f"MATCH (src {{id: \"{src_id}\"}}), (dst {{id: \"{dst_id}\"}}) CREATE (src)-[:{rel_type}]->(dst);"
            self.cypher_statements.append(cypher)
            rel_count += 1

        print(f"  Generated {rel_count} relationship CREATE statements")

    def execute_cypher(self):
        """Execute Cypher statements in Neo4j."""
        if not self.driver:
            print("\nNo Neo4j connection, skipping execution")
            return

        print(f"\nExecuting {len(self.cypher_statements)} Cypher statements...")

        with self.driver.session() as session:
            # Execute in batches
            batch_size = 100
            for i in range(0, len(self.cypher_statements), batch_size):
                batch = self.cypher_statements[i:i+batch_size]
                for stmt in batch:
                    try:
                        session.run(stmt)
                    except Exception as e:
                        print(f"Error executing: {stmt[:100]}...")
                        print(f"  {e}")

                if (i + batch_size) % 1000 == 0:
                    print(f"  Executed {i + batch_size} statements...")

        print("✅ Import complete")

    def save_cypher(self, output_file: Path):
        """Save Cypher statements to file."""
        print(f"\nSaving Cypher to {output_file}...")
        with open(output_file, 'w') as f:
            f.write("// Neo4j Import - Runtime Knowledge Graph\n")
            f.write(f"// Source: {self.rdf_file}\n")
            f.write(f"// Statements: {len(self.cypher_statements)}\n\n")
            for stmt in self.cypher_statements:
                f.write(stmt + "\n")
        print(f"✅ Cypher saved: {output_file}")

    def run(self, clear: bool = False, save_file: Path = None):
        """Run import process."""
        print("=" * 60)
        print("Neo4j Import from Runtime Knowledge Graph")
        print("=" * 60)

        self.load_rdf()

        connected = self.connect_neo4j()

        if connected and clear:
            self.clear_database()

        self.generate_nodes()
        self.generate_relationships()

        if save_file:
            self.save_cypher(save_file)

        if connected:
            self.execute_cypher()

        if self.driver:
            self.driver.close()


def main():
    parser = argparse.ArgumentParser(description='Import RDF to Neo4j')
    parser.add_argument('--rdf', type=Path, required=True, help='RDF file (Turtle)')
    parser.add_argument('--uri', type=str, default='bolt://localhost:7687', help='Neo4j URI')
    parser.add_argument('--user', type=str, default='neo4j', help='Neo4j username')
    parser.add_argument('--password', type=str, default='ovnkubernetes', help='Neo4j password')
    parser.add_argument('--clear', action='store_true', help='Clear database before import')
    parser.add_argument('--output', type=Path, help='Save Cypher to file')

    args = parser.parse_args()

    if not args.rdf.exists():
        print(f"Error: RDF file not found: {args.rdf}")
        sys.exit(1)

    importer = Neo4jImporter(args.rdf, args.uri, args.user, args.password)
    importer.run(clear=args.clear, save_file=args.output)


if __name__ == '__main__':
    main()
