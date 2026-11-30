#!/usr/bin/env python3
"""
Generate RDF Triples from Test and Documentation Metadata
==========================================================
Converts test_metadata.json and doc_metadata.json to Turtle format.

Requirements:
    pip install rdflib

Usage:
    python3 generate_test_doc_rdf.py
"""

import json
import sys
from pathlib import Path
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, OWL, XSD


# Ontology namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")


class TestDocRDFGenerator:
    """Generates RDF triples from test and documentation metadata."""

    def __init__(self, test_file: Path, doc_file: Path, output_file: Path):
        self.test_file = test_file
        self.doc_file = doc_file
        self.output_file = output_file
        self.graph = Graph()

        # Bind namespaces
        self.graph.bind("ovnk", OVNK)
        self.graph.bind("ctrl", CTRL)
        self.graph.bind("crd", CRD)
        self.graph.bind("rdf", RDF)
        self.graph.bind("rdfs", RDFS)
        self.graph.bind("owl", OWL)
        self.graph.bind("xsd", XSD)

    def load_metadata(self):
        """Load test and documentation metadata from JSON."""
        print("Loading metadata...")

        with open(self.test_file, "r") as f:
            self.test_metadata = json.load(f)
        print(f"  Loaded test metadata for {len(self.test_metadata)} test files")

        with open(self.doc_file, "r") as f:
            self.doc_metadata = json.load(f)
        print(f"  Loaded documentation metadata for {len(self.doc_metadata)} docs")
        print()

    def generate_test_rdf(self):
        """Generate RDF triples from test metadata."""
        print("Generating test RDF triples...")
        print("-" * 80)

        for test_key, meta in sorted(self.test_metadata.items()):
            print(f"Processing {test_key}...")

            # Add hasE2ETest relationships for each controller
            for controller_name in meta.get("controllers", []):
                controller_uri = CTRL[controller_name]
                test_file_uri = OVNK[f"test_{test_key}"]

                # Add hasE2ETest relationship
                self.graph.add((controller_uri, OVNK.hasE2ETest, test_file_uri))

                # Add test file resource
                self.graph.add((test_file_uri, RDF.type, OVNK.E2ETest))
                self.graph.add((test_file_uri, RDFS.label, Literal(f"E2E Test: {meta['file']}")))
                self.graph.add((test_file_uri, OVNK.testFile, Literal(meta["file"])))
                self.graph.add((test_file_uri, OVNK.testCount, Literal(meta["test_count"], datatype=XSD.integer)))

                print(f"  {controller_name} -> {test_key} ({meta['test_count']} tests)")

        print()

    def generate_doc_rdf(self):
        """Generate RDF triples from documentation metadata."""
        print("Generating documentation RDF triples...")
        print("-" * 80)

        for doc_key, meta in sorted(self.doc_metadata.items()):
            print(f"Processing {doc_key}...")

            # Only process if we have a controller mapping
            if meta.get("controller"):
                controller_uri = CTRL[meta["controller"]]
                doc_uri = OVNK[f"doc_{doc_key}"]

                # Add hasDocumentation relationship
                self.graph.add((controller_uri, OVNK.hasDocumentation, doc_uri))

                # Add documentation resource
                self.graph.add((doc_uri, RDF.type, OVNK.Documentation))
                self.graph.add((doc_uri, RDFS.label, Literal(f"Documentation: {doc_key}")))
                self.graph.add((doc_uri, OVNK.docFile, Literal(meta["file"])))
                self.graph.add((doc_uri, OVNK.docStatus, Literal(meta["status"] or "Unknown")))
                self.graph.add((doc_uri, OVNK.lastUpdated, Literal(meta["last_updated"])))
                self.graph.add((doc_uri, OVNK.wordCount, Literal(meta["word_count"], datatype=XSD.integer)))
                self.graph.add((doc_uri, OVNK.hasDiagrams, Literal(meta["has_diagrams"], datatype=XSD.boolean)))
                self.graph.add((doc_uri, OVNK.hasExamples, Literal(meta["has_examples"], datatype=XSD.boolean)))

                print(f"  {meta['controller']} -> {doc_key} ({meta['word_count']} words, {meta['status']})")

        print()
        print(f"Generated {len(self.graph)} RDF triples")
        print()

    def save_rdf(self):
        """Save RDF graph to Turtle file."""
        print(f"Saving RDF to {self.output_file}...")

        # Add header comment
        header = """# ============================================================================
# OVN-Kubernetes Test and Documentation Metadata
# ============================================================================
# Description: Auto-generated RDF triples from test and documentation analysis
# Generated: Week 29 (Documentation & Test Parsing Phase)
# Sources: test_metadata.json, doc_metadata.json
# ============================================================================
# This file contains:
# - ovnk:hasE2ETest (controller → test file)
# - ovnk:hasDocumentation (controller → documentation)
# - Test metadata: testCount, testFile
# - Doc metadata: docStatus, wordCount, lastUpdated, hasDiagrams, hasExamples
# ============================================================================

"""

        # Serialize to Turtle
        ttl_content = self.graph.serialize(format="turtle")

        # Write with header
        with open(self.output_file, "w") as f:
            f.write(header)
            f.write(ttl_content)

        print(f"  ✅ Saved {len(self.graph)} triples")
        print()

    def print_summary(self):
        """Print generation summary."""
        print("=" * 80)
        print("RDF Generation Summary")
        print("=" * 80)
        print()

        # Count relationships by type
        has_test_count = len(list(self.graph.triples((None, OVNK.hasE2ETest, None))))
        has_doc_count = len(list(self.graph.triples((None, OVNK.hasDocumentation, None))))

        print(f"Total triples: {len(self.graph)}")
        print(f"  - ovnk:hasE2ETest: {has_test_count}")
        print(f"  - ovnk:hasDocumentation: {has_doc_count}")
        print()

        # Count unique controllers with tests and docs
        controllers_with_tests = set(s for s, p, o in self.graph.triples((None, OVNK.hasE2ETest, None)))
        controllers_with_docs = set(s for s, p, o in self.graph.triples((None, OVNK.hasDocumentation, None)))

        print(f"Controllers with E2E tests: {len(controllers_with_tests)}")
        print(f"Controllers with documentation: {len(controllers_with_docs)}")
        print()


def main():
    """Main entry point."""
    script_dir = Path(__file__).parent
    data_dir = script_dir.parent / "data"
    output_dir = script_dir.parent / "schema"

    test_file = data_dir / "test_metadata.json"
    doc_file = data_dir / "doc_metadata.json"
    output_file = output_dir / "test_doc_extracted.ttl"

    if not test_file.exists():
        print(f"❌ Test metadata file not found: {test_file}")
        print("   Run extract_test_metadata.py first")
        sys.exit(1)

    if not doc_file.exists():
        print(f"❌ Documentation metadata file not found: {doc_file}")
        print("   Run extract_doc_metadata.py first")
        sys.exit(1)

    # Generate RDF
    generator = TestDocRDFGenerator(test_file, doc_file, output_file)
    generator.load_metadata()
    generator.generate_test_rdf()
    generator.generate_doc_rdf()
    generator.save_rdf()
    generator.print_summary()


if __name__ == "__main__":
    main()
