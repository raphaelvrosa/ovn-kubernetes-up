#!/usr/bin/env python3
"""
Deduplicated Neo4j Importer
=============================
Imports RDF to Neo4j using MERGE to avoid duplicates.

Usage:
    python3 import_deduplicated.py --rdf runtime-kg-linked.ttl --uri bolt://localhost:7687 --clear
"""

import argparse
import sys
from pathlib import Path
from collections import defaultdict
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS
from neo4j import GraphDatabase

OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime#")  # Fixed: use # not /

class DeduplicatedImporter:
    """Imports RDF to Neo4j with deduplication."""

    def __init__(self, rdf_file: Path, neo4j_uri: str, user: str = "neo4j", password: str = "ovnkubernetes"):
        self.rdf_file = rdf_file
        self.neo4j_uri = neo4j_uri
        self.user = user
        self.password = password
        self.graph = Graph()
        self.driver = None

        # Track unique nodes: {uri: (type, properties)}
        self.nodes = {}
        # Track unique relationships: {(src_uri, rel_type, dst_uri): True}
        self.relationships = set()

    def load_rdf(self):
        """Load RDF graph."""
        print(f"Loading RDF: {self.rdf_file}")
        self.graph.parse(str(self.rdf_file), format='turtle')
        print(f"Loaded {len(self.graph)} triples")

    def connect_neo4j(self):
        """Connect to Neo4j."""
        try:
            self.driver = GraphDatabase.driver(self.neo4j_uri, auth=(self.user, self.password))
            with self.driver.session() as session:
                result = session.run("RETURN 1 AS test")
                result.single()
            print(f"Connected to Neo4j at {self.neo4j_uri}")
            return True
        except Exception as e:
            print(f"Failed to connect: {e}")
            return False

    def clear_database(self):
        """Clear existing data."""
        print("Clearing database...")
        with self.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
        print("Database cleared")

    def create_constraints(self):
        """Create unique constraints."""
        print("\nCreating constraints...")

        constraints = [
            "CREATE CONSTRAINT pod_id IF NOT EXISTS FOR (n:Pod) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT node_id IF NOT EXISTS FOR (n:Node) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT namespace_id IF NOT EXISTS FOR (n:Namespace) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT service_id IF NOT EXISTS FOR (n:Service) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT lsp_id IF NOT EXISTS FOR (n:LogicalSwitchPort) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT ls_id IF NOT EXISTS FOR (n:LogicalSwitch) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT lr_id IF NOT EXISTS FOR (n:LogicalRouter) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT lrp_id IF NOT EXISTS FOR (n:LogicalRouterPort) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT chassis_id IF NOT EXISTS FOR (n:Chassis) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT route_id IF NOT EXISTS FOR (n:Route) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT policy_id IF NOT EXISTS FOR (n:RouterPolicy) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT portbinding_id IF NOT EXISTS FOR (n:PortBinding) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT datapath_id IF NOT EXISTS FOR (n:DatapathBinding) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT encap_id IF NOT EXISTS FOR (n:Encap) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT macbinding_id IF NOT EXISTS FOR (n:MACBinding) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT multicastgroup_id IF NOT EXISTS FOR (n:MulticastGroup) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT logicalflow_id IF NOT EXISTS FOR (n:LogicalFlow) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT addressset_id IF NOT EXISTS FOR (n:AddressSet) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT portgroup_id IF NOT EXISTS FOR (n:PortGroup) REQUIRE n.id IS UNIQUE",
        ]

        with self.driver.session() as session:
            for constraint in constraints:
                try:
                    session.run(constraint)
                    print(f"  ✅ {constraint.split()[2]}")
                except Exception as e:
                    print(f"  ⚠️  {constraint.split()[2]}: {e}")

    def escape_string(self, value: str) -> str:
        """Escape string for Cypher."""
        return value.replace('\\', '\\\\').replace('"', '\\"')

    def uri_to_id(self, uri: URIRef) -> str:
        """Convert URI to unique ID."""
        uri_str = str(uri)

        # Extract ID from URI path
        if '/pod/' in uri_str:
            return uri_str.split('/pod/')[-1].replace('/', '_')
        elif '/node/' in uri_str:
            return uri_str.split('/node/')[-1]
        elif '/namespace/' in uri_str:
            return uri_str.split('/namespace/')[-1]
        elif '/service/' in uri_str:
            return uri_str.split('/service/')[-1].replace('/', '_')
        elif '/ovn/ls/' in uri_str:
            return uri_str.split('/ls/')[-1]
        elif '/ovn/lsp/' in uri_str:
            return uri_str.split('/lsp/')[-1]
        elif '/ovn/lr/' in uri_str:
            return uri_str.split('/lr/')[-1]
        elif '/ovn/lrp/' in uri_str:
            return uri_str.split('/lrp/')[-1]
        elif '/ovn/chassis/' in uri_str:
            return uri_str.split('/chassis/')[-1]
        elif '/ovn/portbinding/' in uri_str:
            return uri_str.split('/portbinding/')[-1]
        elif '/ovn/datapath/' in uri_str:
            return uri_str.split('/datapath/')[-1]
        elif '/ovn/encap/' in uri_str:
            return uri_str.split('/encap/')[-1]
        elif '/ovn/macbinding/' in uri_str:
            return uri_str.split('/macbinding/')[-1]
        elif '/ovn/multicastgroup/' in uri_str:
            return uri_str.split('/multicastgroup/')[-1]
        elif '/ovn/logicalflow/' in uri_str:
            return uri_str.split('/logicalflow/')[-1]
        elif '/ovn/addressset/' in uri_str:
            return uri_str.split('/addressset/')[-1]
        elif '/ovn/portgroup/' in uri_str:
            return uri_str.split('/portgroup/')[-1]
        elif '/ovn/route/' in uri_str:
            return uri_str.split('/route/')[-1]
        elif '/ovn/policy/' in uri_str:
            return uri_str.split('/policy/')[-1]
        else:
            return uri_str.split('/')[-1]

    def get_node_type(self, uri: URIRef) -> str:
        """Get node type from RDF."""
        for _, _, obj in self.graph.triples((uri, RDF.type, None)):
            type_str = str(obj)
            if '#' in type_str:
                return type_str.split('#')[-1]
        return "Unknown"

    def collect_nodes(self):
        """Collect unique nodes from RDF."""
        print("\nCollecting nodes...")

        for subj in self.graph.subjects():
            if not isinstance(subj, URIRef):
                continue

            node_type = self.get_node_type(subj)
            if node_type in ("Unknown", "Extraction"):
                continue

            # Skip if already collected
            if subj in self.nodes:
                continue

            # Collect all properties
            properties = {'id': self.uri_to_id(subj)}

            for pred, obj in self.graph.predicate_objects(subject=subj):
                if not isinstance(obj, Literal):
                    continue

                pred_name = str(pred).split('#')[-1]
                if pred_name == 'type':
                    continue

                # Store property value
                properties[pred_name] = str(obj)

            self.nodes[subj] = (node_type, properties)

        # Count by type
        type_counts = defaultdict(int)
        for _, (node_type, _) in self.nodes.items():
            type_counts[node_type] += 1

        print(f"  Collected {len(self.nodes)} unique nodes:")
        for node_type, count in sorted(type_counts.items(), key=lambda x: -x[1])[:10]:
            print(f"    {node_type}: {count}")

    def collect_relationships(self):
        """Collect unique relationships from RDF."""
        print("\nCollecting relationships...")

        for subj, pred, obj in self.graph:
            # Skip metadata predicates
            pred_str = str(pred)
            if any(ns in pred_str for ns in ['rdf-syntax-ns', 'rdf-schema', '2002/07/owl']):
                continue

            # Skip literal objects
            if not isinstance(obj, URIRef):
                continue

            # Skip if subject or object not in nodes
            if subj not in self.nodes or obj not in self.nodes:
                continue

            # Add relationship
            rel_type = str(pred).split('#')[-1].upper()
            self.relationships.add((subj, rel_type, obj))

        # Count by type
        rel_counts = defaultdict(int)
        for _, rel_type, _ in self.relationships:
            rel_counts[rel_type] += 1

        print(f"  Collected {len(self.relationships)} unique relationships:")
        for rel_type, count in sorted(rel_counts.items(), key=lambda x: -x[1])[:10]:
            print(f"    {rel_type}: {count}")

    def import_nodes(self):
        """Import nodes using MERGE."""
        print("\nImporting nodes...")

        with self.driver.session() as session:
            batch = []
            batch_size = 100

            for uri, (node_type, properties) in self.nodes.items():
                # Build property map
                prop_map = {}
                for key, value in properties.items():
                    if isinstance(value, str):
                        prop_map[key] = self.escape_string(value)
                    else:
                        prop_map[key] = value

                # MERGE query
                cypher = f"MERGE (n:{node_type} {{id: $id}}) SET n += $props"
                batch.append((cypher, {'id': properties['id'], 'props': prop_map}))

                if len(batch) >= batch_size:
                    for query, params in batch:
                        session.run(query, params)
                    batch = []

            # Execute remaining
            for query, params in batch:
                session.run(query, params)

        print(f"  ✅ Imported {len(self.nodes)} unique nodes")

    def import_relationships(self):
        """Import relationships using MERGE."""
        print("\nImporting relationships...")

        with self.driver.session() as session:
            batch = []
            batch_size = 100

            for src_uri, rel_type, dst_uri in self.relationships:
                src_id = self.nodes[src_uri][1]['id']
                dst_id = self.nodes[dst_uri][1]['id']

                # MERGE relationship
                cypher = f"""
                MATCH (src {{id: $src_id}}), (dst {{id: $dst_id}})
                MERGE (src)-[:{rel_type}]->(dst)
                """
                batch.append((cypher, {'src_id': src_id, 'dst_id': dst_id}))

                if len(batch) >= batch_size:
                    for query, params in batch:
                        session.run(query, params)
                    batch = []

            # Execute remaining
            for query, params in batch:
                session.run(query, params)

        print(f"  ✅ Imported {len(self.relationships)} unique relationships")

    def run(self, clear: bool = True):
        """Run import process."""
        print("=" * 60)
        print("Deduplicated Neo4j Import")
        print("=" * 60)

        self.load_rdf()

        if not self.connect_neo4j():
            return False

        if clear:
            self.clear_database()

        self.create_constraints()
        self.collect_nodes()
        self.collect_relationships()
        self.import_nodes()
        self.import_relationships()

        print("\n✅ Import complete - all nodes and relationships deduplicated")
        return True

    def close(self):
        """Close connection."""
        if self.driver:
            self.driver.close()


def main():
    parser = argparse.ArgumentParser(description='Deduplicated RDF to Neo4j import')
    parser.add_argument('--rdf', type=Path, required=True, help='RDF file')
    parser.add_argument('--uri', type=str, default='bolt://localhost:7687', help='Neo4j URI')
    parser.add_argument('--user', type=str, default='neo4j', help='Username')
    parser.add_argument('--password', type=str, default='ovnkubernetes', help='Password')
    parser.add_argument('--clear', action='store_true', help='Clear database first')

    args = parser.parse_args()

    if not args.rdf.exists():
        print(f"Error: {args.rdf} not found")
        return 1

    importer = DeduplicatedImporter(args.rdf, args.uri, args.user, args.password)
    success = importer.run(clear=args.clear)
    importer.close()

    return 0 if success else 1


if __name__ == '__main__':
    exit(main())
