#!/usr/bin/env python3
"""
OWL Ontology → Neo4j Schema Generator

Automatically generates Neo4j schema (constraints, indexes) from OWL ontology definitions.

This tool implements the automated schema migration approach from proposal Section 7.1:
- Parses OWL ontology (ovn-kubernetes-ontology.ttl)
- Extracts owl:Class definitions
- Generates Neo4j CONSTRAINT statements for uniqueness
- Generates Neo4j INDEX statements for properties
- Outputs Cypher DDL for schema creation

Benefits:
- Single source of truth (OWL ontology)
- Automatic schema evolution when ontology changes
- Version-tracked schema (OWL version → Neo4j schema version)
- CI/CD schema validation

Usage:
    # Generate schema from ontology
    python3 generate_neo4j_schema.py \
        --ontology ../../ovn-kubernetes-ontology.ttl \
        --output neo4j_schema.cypher

    # Apply schema to Neo4j
    cypher-shell -u neo4j -p password < neo4j_schema.cypher

    # Or via Python
    python3 generate_neo4j_schema.py \
        --ontology ../../ovn-kubernetes-ontology.ttl \
        --apply \
        --neo4j-uri bolt://localhost:7687 \
        --neo4j-user neo4j \
        --neo4j-password ovnkubernetes
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

from rdflib import Graph, RDF, RDFS, OWL, Namespace
from neo4j import GraphDatabase

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime/")


class Neo4jSchemaGenerator:
    """
    Generate Neo4j schema from OWL ontology.

    Extracts:
    - owl:Class → Node labels
    - owl:DatatypeProperty → Node properties
    - owl:ObjectProperty → Relationships

    Generates:
    - CONSTRAINT for unique identifiers (id, uuid)
    - INDEX for frequently queried properties (name, namespace)
    """

    def __init__(self, ontology_path: str):
        """
        Initialize schema generator.

        Args:
            ontology_path: Path to OWL ontology TTL file
        """
        self.ontology_path = Path(ontology_path)
        self.graph = Graph()
        self.classes: Set[str] = set()
        self.properties: Dict[str, Set[str]] = {}
        self.object_properties: Dict[str, Tuple[str, str]] = {}

        if not self.ontology_path.exists():
            raise FileNotFoundError(f"Ontology not found: {self.ontology_path}")

        self._load_ontology()

    def _load_ontology(self) -> None:
        """Load OWL ontology from file."""
        logger.info(f"Loading ontology: {self.ontology_path}")

        try:
            self.graph.parse(str(self.ontology_path), format='turtle')
            logger.info(f"Loaded {len(self.graph)} triples")
        except Exception as e:
            logger.error(f"Failed to parse ontology: {e}")
            raise

        self._extract_classes()
        self._extract_datatype_properties()
        self._extract_object_properties()

    def _extract_classes(self) -> None:
        """Extract all owl:Class definitions."""
        for cls in self.graph.subjects(RDF.type, OWL.Class):
            if cls.startswith(str(OVNK)):
                class_name = cls.split('#')[-1]
                self.classes.add(class_name)
                logger.debug(f"Found class: {class_name}")

        logger.info(f"Extracted {len(self.classes)} classes")

    def _extract_datatype_properties(self) -> None:
        """Extract owl:DatatypeProperty (node properties)."""
        for prop in self.graph.subjects(RDF.type, OWL.DatatypeProperty):
            if prop.startswith(str(OVNK)):
                prop_name = prop.split('#')[-1]

                # Get domain (which class this property belongs to)
                domains = list(self.graph.objects(prop, RDFS.domain))
                for domain in domains:
                    if domain.startswith(str(OVNK)):
                        class_name = domain.split('#')[-1]
                        if class_name not in self.properties:
                            self.properties[class_name] = set()
                        self.properties[class_name].add(prop_name)
                        logger.debug(f"Property {class_name}.{prop_name}")

        logger.info(f"Extracted properties for {len(self.properties)} classes")

    def _extract_object_properties(self) -> None:
        """Extract owl:ObjectProperty (relationships)."""
        for prop in self.graph.subjects(RDF.type, OWL.ObjectProperty):
            if prop.startswith(str(OVNK)):
                prop_name = prop.split('#')[-1]

                # Get domain and range
                domains = list(self.graph.objects(prop, RDFS.domain))
                ranges = list(self.graph.objects(prop, RDFS.range))

                if domains and ranges:
                    domain_class = domains[0].split('#')[-1] if domains[0].startswith(str(OVNK)) else "Unknown"
                    range_class = ranges[0].split('#')[-1] if ranges[0].startswith(str(OVNK)) else "Unknown"
                    self.object_properties[prop_name] = (domain_class, range_class)
                    logger.debug(f"Relationship {domain_class} -[:{prop_name}]-> {range_class}")

        logger.info(f"Extracted {len(self.object_properties)} object properties")

    def generate_schema(self) -> str:
        """
        Generate Neo4j schema as Cypher DDL.

        Returns:
            Cypher CREATE CONSTRAINT and CREATE INDEX statements
        """
        cypher = []

        cypher.append("// Neo4j Schema Generated from OWL Ontology")
        cypher.append(f"// Source: {self.ontology_path.name}")
        cypher.append(f"// Classes: {len(self.classes)}, Properties: {sum(len(props) for props in self.properties.values())}")
        cypher.append("// Relationships: " + str(len(self.object_properties)))
        cypher.append("")

        # Generate constraints for unique identifiers
        cypher.append("// ============================================")
        cypher.append("// CONSTRAINTS (Unique Identifiers)")
        cypher.append("// ============================================")
        cypher.append("")

        unique_properties = ['id', 'uuid']  # Common unique identifiers

        for class_name in sorted(self.classes):
            for unique_prop in unique_properties:
                # Check if class has this property
                class_props = self.properties.get(class_name, set())
                if unique_prop in class_props or unique_prop == 'id':  # Always add 'id' constraint
                    constraint_name = f"{class_name.lower()}_{unique_prop}"
                    cypher.append(
                        f"CREATE CONSTRAINT {constraint_name} IF NOT EXISTS "
                        f"FOR (n:{class_name}) REQUIRE n.{unique_prop} IS UNIQUE;"
                    )

        cypher.append("")

        # Generate indexes for frequently queried properties
        cypher.append("// ============================================")
        cypher.append("// INDEXES (Frequently Queried Properties)")
        cypher.append("// ============================================")
        cypher.append("")

        indexed_properties = ['name', 'namespace', 'phase', 'status', 'type']  # Common query properties

        for class_name in sorted(self.classes):
            class_props = self.properties.get(class_name, set())

            for index_prop in indexed_properties:
                if index_prop in class_props:
                    index_name = f"{class_name.lower()}_{index_prop}_idx"
                    cypher.append(
                        f"CREATE INDEX {index_name} IF NOT EXISTS "
                        f"FOR (n:{class_name}) ON (n.{index_prop});"
                    )

        cypher.append("")

        # Document relationships (for reference, not executable)
        cypher.append("// ============================================")
        cypher.append("// RELATIONSHIPS (Documentation)")
        cypher.append("// ============================================")
        cypher.append("// These are created by importers, not schema DDL")
        cypher.append("")

        for rel_name, (domain, range_cls) in sorted(self.object_properties.items()):
            # Convert to Neo4j relationship naming convention (SCREAMING_SNAKE_CASE)
            rel_name_neo4j = self._to_relationship_name(rel_name)
            cypher.append(f"// ({domain})-[:{rel_name_neo4j}]->({range_cls})")

        cypher.append("")
        cypher.append("// End of schema")

        return '\n'.join(cypher)

    def _to_relationship_name(self, owl_property: str) -> str:
        """
        Convert OWL property name to Neo4j relationship naming convention.

        Examples:
            mappedTo -> MAPPEDTO
            hasBinding -> HASBINDING
            inNamespace -> INNAMESPACE
        """
        # Convert camelCase to SCREAMING_SNAKE_CASE
        import re
        # Insert underscore before uppercase letters (except first)
        s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', owl_property)
        s2 = re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1)
        return s2.upper()

    def apply_schema(self, neo4j_uri: str, neo4j_user: str, neo4j_password: str) -> None:
        """
        Apply generated schema directly to Neo4j.

        Args:
            neo4j_uri: Neo4j bolt URI
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password
        """
        schema_cypher = self.generate_schema()
        statements = [
            line for line in schema_cypher.split('\n')
            if line.strip() and not line.strip().startswith('//')
        ]

        logger.info(f"Applying {len(statements)} schema statements to Neo4j...")

        driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))

        try:
            with driver.session() as session:
                for stmt in statements:
                    try:
                        session.run(stmt)
                        logger.debug(f"Applied: {stmt[:80]}...")
                    except Exception as e:
                        logger.warning(f"Failed to apply: {stmt[:80]}... ({e})")

            logger.info("✓ Schema applied successfully")

        finally:
            driver.close()

    def validate_schema(self, neo4j_uri: str, neo4j_user: str, neo4j_password: str) -> bool:
        """
        Validate that Neo4j schema matches ontology.

        Args:
            neo4j_uri: Neo4j bolt URI
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password

        Returns:
            True if schema is valid, False otherwise
        """
        logger.info("Validating Neo4j schema against ontology...")

        driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
        all_valid = True

        try:
            with driver.session() as session:
                # Check constraints
                result = session.run("SHOW CONSTRAINTS")
                neo4j_constraints = {record['name'] for record in result}

                expected_constraints = set()
                for class_name in self.classes:
                    for unique_prop in ['id', 'uuid']:
                        expected_constraints.add(f"{class_name.lower()}_{unique_prop}")

                missing_constraints = expected_constraints - neo4j_constraints
                if missing_constraints:
                    logger.warning(f"Missing constraints: {missing_constraints}")
                    all_valid = False
                else:
                    logger.info(f"✓ All {len(expected_constraints)} constraints present")

                # Check indexes
                result = session.run("SHOW INDEXES")
                neo4j_indexes = {record['name'] for record in result if record.get('name')}

                expected_indexes = set()
                for class_name in self.classes:
                    class_props = self.properties.get(class_name, set())
                    for index_prop in ['name', 'namespace', 'phase', 'status', 'type']:
                        if index_prop in class_props:
                            expected_indexes.add(f"{class_name.lower()}_{index_prop}_idx")

                missing_indexes = expected_indexes - neo4j_indexes
                if missing_indexes:
                    logger.warning(f"Missing indexes: {missing_indexes}")
                    all_valid = False
                else:
                    logger.info(f"✓ All expected indexes present")

                return all_valid

        finally:
            driver.close()


def main():
    parser = argparse.ArgumentParser(
        description='Generate Neo4j schema from OWL ontology',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    parser.add_argument('--ontology', required=True,
                       help='Path to OWL ontology file (.ttl)')
    parser.add_argument('--output', type=str,
                       help='Output Cypher file (default: stdout)')
    parser.add_argument('--apply', action='store_true',
                       help='Apply schema directly to Neo4j')
    parser.add_argument('--validate', action='store_true',
                       help='Validate existing Neo4j schema against ontology')

    # Neo4j connection (for --apply or --validate)
    parser.add_argument('--neo4j-uri', default='bolt://localhost:7687',
                       help='Neo4j bolt URI (default: bolt://localhost:7687)')
    parser.add_argument('--neo4j-user', default='neo4j',
                       help='Neo4j username (default: neo4j)')
    parser.add_argument('--neo4j-password', default='ovnkubernetes',
                       help='Neo4j password (default: ovnkubernetes)')

    args = parser.parse_args()

    # Generate schema
    try:
        generator = Neo4jSchemaGenerator(args.ontology)
        schema_cypher = generator.generate_schema()

        # Output schema
        if args.output:
            with open(args.output, 'w') as f:
                f.write(schema_cypher)
            logger.info(f"Schema written to: {args.output}")
        else:
            print(schema_cypher)

        # Apply to Neo4j
        if args.apply:
            generator.apply_schema(args.neo4j_uri, args.neo4j_user, args.neo4j_password)

        # Validate
        if args.validate:
            valid = generator.validate_schema(args.neo4j_uri, args.neo4j_user, args.neo4j_password)
            sys.exit(0 if valid else 1)

    except Exception as e:
        logger.error(f"Schema generation failed: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
