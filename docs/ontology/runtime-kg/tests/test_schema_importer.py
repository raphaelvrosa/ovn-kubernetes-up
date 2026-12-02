#!/usr/bin/env python3
# ABOUT: Unit tests for the ontology to Neo4j schema generator
# ABOUT: (schema/import_ontology_schema.py).
"""
Unit tests for OWL to Neo4j schema importer
"""

import pytest
from pathlib import Path
import sys
import tempfile

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from schema.import_ontology_schema import OntologySchemaImporter


@pytest.fixture
def merged_ontology():
    """Return path to merged ontology file."""
    # Navigate from tests dir to schema/merged
    # tests dir: docs/ontology/runtime-kg/tests
    # schema dir: docs/ontology/schema/merged
    tests_dir = Path(__file__).parent
    ontology_dir = tests_dir.parent.parent / "schema" / "merged"
    ontology_path = ontology_dir / "ovnk-merged.ttl"
    if not ontology_path.exists():
        pytest.skip(f"Merged ontology not found: {ontology_path}")
    return ontology_path


class TestOntologySchemaImporter:
    """Test cases for OntologySchemaImporter."""

    def test_load_ontology(self, merged_ontology):
        """Test loading merged ontology."""
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()

        # Should have loaded triples
        assert len(importer.graph) > 1000

    def test_load_ontology_nonexistent(self):
        """Test loading non-existent ontology file."""
        importer = OntologySchemaImporter(Path("/nonexistent/file.ttl"))

        with pytest.raises(FileNotFoundError):
            importer.load_ontology()

    def test_extract_schema(self, merged_ontology):
        """Test extracting schema from ontology."""
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()
        statements = importer.extract_schema()

        # Should generate statements
        assert len(statements) > 0
        assert importer.stats['classes'] > 0
        assert importer.stats['object_properties'] > 0

    def test_extract_classes(self, merged_ontology):
        """Test extracting OWL classes."""
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()
        importer._extract_classes()

        # Should have found classes
        assert importer.stats['classes'] > 20

        # Should have generated some constraints
        assert importer.stats['constraints'] > 0

    def test_extract_object_properties(self, merged_ontology):
        """Test extracting OWL object properties."""
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()
        importer._extract_object_properties()

        # Should have found object properties
        assert importer.stats['object_properties'] > 10

        # Should have relationship pattern comments
        relationship_comments = [s for s in importer.cypher_statements if 'Relationship:' in s]
        assert len(relationship_comments) > 0

    def test_extract_datatype_properties(self, merged_ontology):
        """Test extracting OWL datatype properties."""
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()
        importer._extract_datatype_properties()

        # Should have found datatype properties
        assert importer.stats['datatype_properties'] > 10

        # Should have property documentation comments
        property_comments = [s for s in importer.cypher_statements if 'Properties for' in s]
        assert len(property_comments) > 0

    def test_generate_unique_constraint_namespaced(self, merged_ontology):
        """Test generating unique constraint for namespaced resources."""
        importer = OntologySchemaImporter(merged_ontology)

        # Namespaced resources (namespace, name)
        constraint = importer._generate_unique_constraint('Pod')
        assert 'pod_unique' in constraint
        assert 'n.namespace, n.name' in constraint

    def test_generate_unique_constraint_uuid(self, merged_ontology):
        """Test generating unique constraint for UUID-based resources."""
        importer = OntologySchemaImporter(merged_ontology)

        # OVN resources (uuid)
        constraint = importer._generate_unique_constraint('LogicalSwitch')
        assert 'logicalswitch_uuid_unique' in constraint
        assert 'n.uuid' in constraint

    def test_generate_unique_constraint_namespace(self, merged_ontology):
        """Test generating unique constraint for Namespace."""
        importer = OntologySchemaImporter(merged_ontology)

        constraint = importer._generate_unique_constraint('Namespace')
        assert 'namespace_unique' in constraint
        assert 'n.name IS UNIQUE' in constraint

    def test_generate_index(self, merged_ontology):
        """Test generating indexes."""
        importer = OntologySchemaImporter(merged_ontology)

        # LogicalSwitchPort should have index on name
        index = importer._generate_index('LogicalSwitchPort')
        assert index is not None
        assert 'logicalswitchport_name' in index
        assert 'n.name' in index

        # PortBinding should have index on logical_port
        index = importer._generate_index('PortBinding')
        assert index is not None
        assert 'logical_port' in index

        # Chassis should have index on hostname
        index = importer._generate_index('Chassis')
        assert index is not None
        assert 'hostname' in index

    def test_get_local_name(self, merged_ontology):
        """Test extracting local name from URI."""
        from rdflib.term import URIRef

        importer = OntologySchemaImporter(merged_ontology)

        # Test with hash separator
        uri = URIRef("http://example.org/ontology#Pod")
        assert importer._get_local_name(uri) == "Pod"

        # Test with slash separator
        uri = URIRef("http://example.org/ontology/Service")
        assert importer._get_local_name(uri) == "Service"

    def test_relationship_comments_use_the_recorded_neo4j_relationship(self, merged_ontology):
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()
        importer._extract_object_properties()
        comments = [s for s in importer.cypher_statements if 'Relationship:' in s]
        assert any('-[:HAS_QOS]->(:QoS)' in s for s in comments)
        assert not any('HAS_QO_S' in s for s in comments)
        # A property recorded with two relationship types documents both.
        assert any('-[:HAS_DATAPATH]->' in s for s in comments)
        assert any('-[:IN_DATAPATH]->' in s for s in comments)

    def test_to_relationship_name(self, merged_ontology):
        """Test converting property name to relationship name."""
        importer = OntologySchemaImporter(merged_ontology)

        # camelCase to UPPER_CASE
        assert importer._to_relationship_name('mappedTo') == 'MAPPED_TO'
        assert importer._to_relationship_name('attachedTo') == 'ATTACHED_TO'
        assert importer._to_relationship_name('hasDocumentation') == 'HAS_DOCUMENTATION'

    def test_should_have_unique_constraint(self, merged_ontology):
        """Test determining which classes should have unique constraints."""
        importer = OntologySchemaImporter(merged_ontology)

        # Key entity types
        assert importer._should_have_unique_constraint('Pod') is True
        assert importer._should_have_unique_constraint('Service') is True
        assert importer._should_have_unique_constraint('LogicalSwitch') is True
        assert importer._should_have_unique_constraint('Chassis') is True

        # Non-key types
        assert importer._should_have_unique_constraint('Component') is False
        assert importer._should_have_unique_constraint('Controller') is False

    def test_schema_statements_format(self, merged_ontology):
        """Test that generated schema statements have correct format."""
        importer = OntologySchemaImporter(merged_ontology)
        importer.load_ontology()
        statements = importer.extract_schema()

        # Check for constraint statements
        constraints = [s for s in statements if s.startswith('CREATE CONSTRAINT')]
        assert len(constraints) > 0

        # Check for index statements
        indexes = [s for s in statements if s.startswith('CREATE INDEX')]
        assert len(indexes) > 0

        # Check for comment statements
        comments = [s for s in statements if s.startswith('//')]
        assert len(comments) > 0

        # Constraint format check
        for constraint in constraints:
            assert 'IF NOT EXISTS' in constraint
            assert 'FOR (n:' in constraint
            assert 'REQUIRE' in constraint

    def test_output_file_generation(self, merged_ontology):
        """Test generating output file."""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.cql', delete=False) as f:
            output_path = Path(f.name)

        try:
            importer = OntologySchemaImporter(merged_ontology)
            importer.load_ontology()
            statements = importer.extract_schema()

            # Write to file
            with open(output_path, 'w') as f:
                for statement in statements:
                    f.write(statement)
                    f.write("\n")

            # Verify file exists and has content
            assert output_path.exists()
            content = output_path.read_text()
            assert len(content) > 0
            assert 'CREATE CONSTRAINT' in content or 'CREATE INDEX' in content

        finally:
            if output_path.exists():
                output_path.unlink()


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
