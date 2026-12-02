#!/usr/bin/env python3
# ABOUT: Generates the Neo4j schema (constraints, indexes, relationship notes) from the
# ABOUT: merged ontology docs/ontology/schema/merged/ovnk-merged.ttl; --apply loads it.
"""
OWL Ontology to Neo4j Schema Importer
======================================
Converts OWL ontology (Turtle files) to Neo4j schema constraints and indexes.

Extracts:
- owl:Class → Neo4j node label constraints
- owl:ObjectProperty → relationship type patterns
- owl:DatatypeProperty → node property constraints
- rdfs:domain, rdfs:range → type constraints

Generates Cypher schema creation script.

Usage:
    python3 import_ontology_schema.py --ontology-dir ../../schema/merged --output neo4j_schema.cql
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple
from collections import defaultdict

try:
    from rdflib import Graph, Namespace, RDF, RDFS, OWL, XSD
    from rdflib.term import URIRef, Literal
except ImportError:
    print("ERROR: rdflib not installed. Install with: pip install rdflib")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")


class OntologySchemaImporter:
    """Imports OWL ontology and generates Neo4j schema."""

    def __init__(self, ontology_path: Path):
        self.ontology_path = ontology_path
        self.graph = Graph()
        self.cypher_statements = []
        self.stats = {
            'classes': 0,
            'object_properties': 0,
            'datatype_properties': 0,
            'constraints': 0,
            'indexes': 0
        }

    def load_ontology(self):
        """Load OWL ontology from Turtle file."""
        logger.info(f"Loading ontology from: {self.ontology_path}")

        if not self.ontology_path.exists():
            logger.error(f"Ontology file not found: {self.ontology_path}")
            raise FileNotFoundError(f"Ontology file not found: {self.ontology_path}")

        try:
            self.graph.parse(self.ontology_path, format='turtle')
            logger.info(f"Loaded ontology with {len(self.graph)} triples")
        except Exception as e:
            logger.error(f"Failed to parse ontology: {e}")
            raise

    def extract_schema(self) -> List[str]:
        """Extract schema from ontology and generate Cypher statements."""
        logger.info("Extracting schema from ontology...")

        # Extract classes and generate constraints
        self._extract_classes()

        # Extract object properties and generate relationship patterns
        self._extract_object_properties()

        # Extract datatype properties and generate indexes
        self._extract_datatype_properties()

        logger.info(f"Schema extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_stats()

        return self.cypher_statements

    def _extract_classes(self):
        """Extract OWL classes and generate node label constraints."""
        logger.info("Extracting OWL classes...")

        # Find all classes
        # Sorted so that the generated schema file is stable between runs
        classes = sorted(set(self.graph.subjects(RDF.type, OWL.Class)))

        for cls in classes:
            class_name = self._get_local_name(cls)
            if not class_name:
                continue

            # Skip OWL built-in classes
            if class_name in ['Thing', 'Nothing']:
                continue

            # Generate comment for documentation
            comment = self._get_comment(cls)
            if comment:
                self.cypher_statements.append(f"// {class_name}: {comment}")

            # For key entity types, create unique constraints
            # Determine if this should have a unique constraint
            if self._should_have_unique_constraint(class_name):
                constraint = self._generate_unique_constraint(class_name)
                if constraint:
                    self.cypher_statements.append(constraint)
                    self.stats['constraints'] += 1

            # Create index on uuid/name (common properties)
            index = self._generate_index(class_name)
            if index:
                self.cypher_statements.append(index)
                self.stats['indexes'] += 1

            self.stats['classes'] += 1

    def _extract_object_properties(self):
        """Extract OWL object properties and document relationship patterns."""
        logger.info("Extracting OWL object properties...")

        # Find all object properties
        object_props = sorted(set(self.graph.subjects(RDF.type, OWL.ObjectProperty)))

        for prop in object_props:
            prop_name = self._get_local_name(prop)
            if not prop_name:
                continue

            # Get domain and range
            domain = self._get_domain(prop)
            range_val = self._get_range(prop)
            comment = self._get_comment(prop)

            # Generate relationship pattern comment
            domain_name = self._get_local_name(domain) if domain else "Any"
            range_name = self._get_local_name(range_val) if range_val else "Any"

            # Reason: the extractors write the types recorded as ovnk:neo4jRelationship; a
            # name derived from the property (hasQoS -> HAS_QO_S) can differ from them.
            recorded = sorted(str(v) for v in self.graph.objects(prop, OVNK.neo4jRelationship))
            for relationship in recorded or [self._to_relationship_name(prop_name)]:
                relationship_pattern = f"// Relationship: (:{domain_name})-[:{relationship}]->(:{range_name})"
                if comment:
                    relationship_pattern += f" - {comment}"
                self.cypher_statements.append(relationship_pattern)
            self.stats['object_properties'] += 1

    def _extract_datatype_properties(self):
        """Extract OWL datatype properties and document expected properties."""
        logger.info("Extracting OWL datatype properties...")

        # Find all datatype properties
        datatype_props = sorted(set(self.graph.subjects(RDF.type, OWL.DatatypeProperty)))

        # Group by domain (class)
        properties_by_class = defaultdict(list)

        for prop in datatype_props:
            prop_name = self._get_local_name(prop)
            if not prop_name:
                continue

            domain = self._get_domain(prop)
            domain_name = self._get_local_name(domain) if domain else "Unknown"

            range_val = self._get_range(prop)
            range_name = self._get_local_name(range_val) if range_val else "string"

            properties_by_class[domain_name].append((prop_name, range_name))
            self.stats['datatype_properties'] += 1

        # Generate property documentation
        for class_name, props in sorted(properties_by_class.items()):
            if props:
                self.cypher_statements.append(f"// Properties for {class_name}: {', '.join(p[0] for p in props)}")

    def _should_have_unique_constraint(self, class_name: str) -> bool:
        """Determine if a class should have a unique constraint."""
        # Key entity types that should have unique identifiers
        unique_classes = {
            'Pod', 'Service', 'Namespace', 'Node',
            'LogicalSwitch', 'LogicalSwitchPort', 'LogicalRouter', 'LogicalRouterPort',
            'Chassis', 'PortBinding', 'DatapathBinding',
            'NetworkPolicy', 'EgressIP', 'EgressFirewall'
        }
        return class_name in unique_classes

    def _generate_unique_constraint(self, class_name: str) -> str:
        """Generate unique constraint for a class."""
        # Most resources are uniquely identified by (namespace, name) or uuid
        if class_name in ['Pod', 'Service', 'NetworkPolicy', 'EgressFirewall', 'EgressService']:
            # Namespaced resources
            constraint = f"""CREATE CONSTRAINT {class_name.lower()}_unique IF NOT EXISTS
FOR (n:{class_name}) REQUIRE (n.namespace, n.name) IS UNIQUE;"""
        elif class_name == 'Namespace':
            constraint = f"""CREATE CONSTRAINT {class_name.lower()}_unique IF NOT EXISTS
FOR (n:{class_name}) REQUIRE n.name IS UNIQUE;"""
        elif class_name in ['LogicalSwitch', 'LogicalSwitchPort', 'LogicalRouter', 'LogicalRouterPort',
                            'Chassis', 'PortBinding', 'DatapathBinding', 'NAT', 'ACL', 'LoadBalancer', 'PortGroup']:
            # OVN resources identified by UUID
            constraint = f"""CREATE CONSTRAINT {class_name.lower()}_uuid_unique IF NOT EXISTS
FOR (n:{class_name}) REQUIRE n.uuid IS UNIQUE;"""
        elif class_name == 'Node':
            constraint = f"""CREATE CONSTRAINT {class_name.lower()}_unique IF NOT EXISTS
FOR (n:{class_name}) REQUIRE n.name IS UNIQUE;"""
        else:
            # Default: assume uuid or name
            constraint = f"""CREATE CONSTRAINT {class_name.lower()}_id_unique IF NOT EXISTS
FOR (n:{class_name}) REQUIRE n.name IS UNIQUE;"""

        return constraint

    def _generate_index(self, class_name: str) -> str:
        """Generate index for a class."""
        # Generate indexes on commonly queried fields
        if class_name in ['Pod', 'Service']:
            # Index on namespace for namespace-scoped queries
            return f"CREATE INDEX {class_name.lower()}_namespace IF NOT EXISTS FOR (n:{class_name}) ON (n.namespace);"
        elif class_name in ['LogicalSwitchPort']:
            # Index on name for LSP → Pod matching
            return f"CREATE INDEX {class_name.lower()}_name IF NOT EXISTS FOR (n:{class_name}) ON (n.name);"
        elif class_name in ['PortBinding']:
            # Index on logical_port for PB → LSP matching
            return f"CREATE INDEX {class_name.lower()}_logical_port IF NOT EXISTS FOR (n:{class_name}) ON (n.logical_port);"
        elif class_name in ['Chassis']:
            # Index on hostname for Chassis → Node matching
            return f"CREATE INDEX {class_name.lower()}_hostname IF NOT EXISTS FOR (n:{class_name}) ON (n.hostname);"

        # No index needed for other classes
        return None

    def _get_local_name(self, uri: URIRef) -> str:
        """Extract local name from URI."""
        if not uri:
            return None

        uri_str = str(uri)

        # Split on # or /
        if '#' in uri_str:
            return uri_str.split('#')[-1]
        elif '/' in uri_str:
            return uri_str.split('/')[-1]

        return uri_str

    def _get_domain(self, prop: URIRef) -> URIRef:
        """Get domain of a property."""
        domains = list(self.graph.objects(prop, RDFS.domain))
        return domains[0] if domains else None

    def _get_range(self, prop: URIRef) -> URIRef:
        """Get range of a property."""
        ranges = list(self.graph.objects(prop, RDFS.range))
        return ranges[0] if ranges else None

    def _get_comment(self, resource: URIRef) -> str:
        """Get rdfs:comment for a resource."""
        comments = list(self.graph.objects(resource, RDFS.comment))
        return str(comments[0]) if comments else None

    def _to_relationship_name(self, prop_name: str) -> str:
        """Convert property name to relationship name (UPPER_CASE)."""
        # Convert camelCase to UPPER_CASE
        import re
        # Insert underscore before uppercase letters
        s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', prop_name)
        s2 = re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1)
        return s2.upper()

    def _log_stats(self):
        """Log extraction statistics."""
        logger.info("=" * 60)
        logger.info("Schema Extraction Statistics:")
        logger.info(f"  Classes: {self.stats['classes']}")
        logger.info(f"  Object Properties: {self.stats['object_properties']}")
        logger.info(f"  Datatype Properties: {self.stats['datatype_properties']}")
        logger.info(f"  Constraints: {self.stats['constraints']}")
        logger.info(f"  Indexes: {self.stats['indexes']}")
        logger.info("=" * 60)


def display_path(path: Path) -> str:
    """Return path relative to the repository root when it is inside it."""
    repo_root = Path(__file__).resolve().parents[4]
    try:
        return str(path.resolve().relative_to(repo_root))
    except ValueError:
        return str(path)


def main():
    parser = argparse.ArgumentParser(
        description='Import OWL ontology schema to Neo4j',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Generate schema from merged ontology
  python3 import_ontology_schema.py \\
    --ontology-dir ../../schema/merged \\
    --output neo4j_schema.cql

  # Generate and apply to Neo4j
  python3 import_ontology_schema.py \\
    --ontology-dir ../../schema/merged \\
    --output neo4j_schema.cql \\
    --apply \\
    --neo4j-url bolt://localhost:7687 \\
    --neo4j-user neo4j \\
    --neo4j-password password
"""
    )
    parser.add_argument(
        '--ontology-dir',
        type=Path,
        default=Path(__file__).parent.parent.parent / "schema" / "merged",
        help='Path to ontology directory (default: ../../schema/merged)'
    )
    parser.add_argument(
        '--ontology-file',
        type=Path,
        help='Specific ontology file to load (default: ovnk-merged.ttl in ontology-dir)'
    )
    parser.add_argument(
        '--output',
        required=True,
        type=Path,
        help='Output file for Cypher schema statements (.cql)'
    )
    parser.add_argument(
        '--apply',
        action='store_true',
        help='Apply schema to Neo4j database'
    )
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
        help='Neo4j password (required if --apply)'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    # Determine ontology file
    if args.ontology_file:
        ontology_path = args.ontology_file
    else:
        ontology_path = args.ontology_dir / "ovnk-merged.ttl"

    if not ontology_path.exists():
        logger.error(f"Ontology file not found: {ontology_path}")
        sys.exit(1)

    # Create importer and load ontology
    importer = OntologySchemaImporter(ontology_path)

    try:
        importer.load_ontology()
        cypher_statements = importer.extract_schema()
    except Exception as e:
        logger.error(f"Failed to extract schema: {e}")
        sys.exit(1)

    # Write output
    logger.info(f"Writing Cypher schema to: {args.output}")
    with open(args.output, 'w') as f:
        f.write("// ABOUT: Neo4j constraints and indexes generated by import_ontology_schema.py.\n")
        f.write(f"// ABOUT: Source: {display_path(ontology_path)}\n")
        f.write("//\n")
        f.write("// This schema defines constraints and indexes based on the OWL ontology.\n")
        f.write("// It ensures data consistency and improves query performance.\n")
        f.write("//\n\n")

        for statement in cypher_statements:
            f.write(statement)
            f.write("\n")
            if not statement.startswith('//'):
                f.write("\n")  # Extra newline after Cypher statements

    logger.info(f"✓ Successfully wrote {len(cypher_statements)} schema statements")
    logger.info(f"✓ Output file: {args.output}")

    # Apply to Neo4j if requested
    if args.apply:
        if not args.neo4j_password:
            logger.error("--neo4j-password required when using --apply")
            sys.exit(1)

        logger.info("Applying schema to Neo4j...")

        # Import here to avoid dependency if not needed
        try:
            sys.path.insert(0, str(Path(__file__).parent.parent))
            from loader.load_to_neo4j import Neo4jLoader
        except ImportError:
            logger.error("Failed to import Neo4j loader")
            sys.exit(1)

        try:
            loader = Neo4jLoader.connect(args.neo4j_url, args.neo4j_user, args.neo4j_password)
        except Exception as e:
            logger.error(f"Failed to connect to Neo4j: {e}")
            sys.exit(1)

        try:

            # Execute schema statements
            loader.load_cypher_file(args.output, batch_size=1)  # Schema statements should not be batched
            logger.info("✓ Successfully applied schema to Neo4j")

        except Exception as e:
            logger.error(f"Failed to apply schema to Neo4j: {e}")
            sys.exit(1)
        finally:
            loader.close()


if __name__ == '__main__':
    main()
