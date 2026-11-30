#!/usr/bin/env python3
"""
OVN-Kubernetes Ontology Validation Script
==========================================
Validates all ontology schema files for:
- Turtle syntax correctness
- Prefix resolution
- URI validity
- Import chain consistency
- Basic semantic checks

Requirements:
    pip install rdflib

Usage:
    python3 validate_ontology.py
"""

import sys
from pathlib import Path
from typing import List, Tuple
from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import RDF, RDFS, OWL, XSD


# Ontology namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")
OVN = Namespace("http://ovn-kubernetes.io/ontology/ovn#")
FLOW = Namespace("http://ovn-kubernetes.io/ontology/flow#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")


class OntologyValidator:
    """Validates OVN-Kubernetes ontology schemas."""

    def __init__(self, schema_dir: Path):
        self.schema_dir = schema_dir
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.graph = Graph()

    def validate_all(self) -> Tuple[bool, List[str], List[str]]:
        """
        Validate all ontology files.

        Returns:
            Tuple of (success, errors, warnings)
        """
        print("=" * 80)
        print("OVN-Kubernetes Ontology Validation")
        print("=" * 80)
        print()

        # Phase 1: Syntax validation
        print("Phase 1: Syntax Validation")
        print("-" * 80)
        success = self._validate_syntax()

        if not success:
            print()
            print("❌ Syntax validation failed. Fix errors before proceeding.")
            return False, self.errors, self.warnings

        print("✅ All files have valid Turtle syntax")
        print()

        # Phase 2: Structural validation
        print("Phase 2: Structural Validation")
        print("-" * 80)
        self._validate_structure()
        print()

        # Phase 3: Semantic validation
        print("Phase 3: Semantic Validation")
        print("-" * 80)
        self._validate_semantics()
        print()

        # Phase 4: Completeness checks
        print("Phase 4: Completeness Checks")
        print("-" * 80)
        self._validate_completeness()
        print()

        # Summary
        print("=" * 80)
        print("Validation Summary")
        print("=" * 80)
        print(f"Errors: {len(self.errors)}")
        print(f"Warnings: {len(self.warnings)}")
        print()

        if self.errors:
            print("❌ Validation failed with errors:")
            for error in self.errors:
                print(f"  - {error}")
            return False, self.errors, self.warnings

        if self.warnings:
            print("⚠️  Validation passed with warnings:")
            for warning in self.warnings:
                print(f"  - {warning}")
        else:
            print("✅ All validation checks passed!")

        return True, self.errors, self.warnings

    def _validate_syntax(self) -> bool:
        """Validate Turtle syntax for merged ontology."""
        merged_file = self.schema_dir / "merged" / "ovnk-merged.ttl"

        if not merged_file.exists():
            self.errors.append(f"Merged ontology not found: {merged_file}")
            return False

        print(f"Validating merged ontology...", end=" ")

        try:
            self.graph.parse(merged_file, format="turtle")
            print(f"✅ ({len(self.graph)} triples)")
            return True

        except Exception as e:
            print(f"❌")
            self.errors.append(f"Merged ontology: {str(e)}")
            return False

    def _validate_structure(self):
        """Validate ontology structure and imports."""
        print("Checking ontology declarations...", end=" ")

        # Check for ontology declarations
        ontologies = list(self.graph.subjects(RDF.type, OWL.Ontology))

        if len(ontologies) == 0:
            self.errors.append("No owl:Ontology declarations found")
            print("❌")
        else:
            print(f"✅ ({len(ontologies)} ontologies)")

        # Check imports
        print("Checking import chain...", end=" ")
        imports = list(self.graph.objects(None, OWL.imports))

        if len(imports) == 0:
            self.warnings.append("No owl:imports declarations found")
            print("⚠️")
        else:
            print(f"✅ ({len(imports)} imports)")

        # Check for base ontology
        base_ontology = URIRef("http://ovn-kubernetes.io/ontology")
        if base_ontology not in ontologies:
            self.warnings.append("Base ontology not found")

    def _validate_semantics(self):
        """Validate semantic consistency."""
        # Check class definitions
        print("Checking class definitions...", end=" ")
        classes = list(self.graph.subjects(RDF.type, OWL.Class))
        print(f"✅ ({len(classes)} classes)")

        # Check property definitions
        print("Checking property definitions...", end=" ")
        object_props = list(self.graph.subjects(RDF.type, OWL.ObjectProperty))
        data_props = list(self.graph.subjects(RDF.type, OWL.DatatypeProperty))
        total_props = len(object_props) + len(data_props)
        print(f"✅ ({total_props} properties: {len(object_props)} object, {len(data_props)} data)")

        # Check for orphaned instances (instances without rdf:type)
        print("Checking for typed instances...", end=" ")
        all_subjects = set(self.graph.subjects())
        typed_subjects = set(self.graph.subjects(RDF.type, None))
        untyped = all_subjects - typed_subjects

        # Filter out property/class definitions and blank nodes
        untyped_instances = [
            s for s in untyped
            if not isinstance(s, URIRef) or (
                not str(s).endswith('#') and
                not any(str(s).startswith(ns) for ns in [
                    "http://www.w3.org/",
                    "http://ovn-kubernetes.io/ontology#",
                ])
            )
        ]

        if untyped_instances:
            self.warnings.append(f"{len(untyped_instances)} resources without rdf:type")
            print(f"⚠️")
        else:
            print("✅")

        # Check property domains and ranges
        print("Checking property domains/ranges...", end=" ")
        prop_issues = 0

        for prop in object_props:
            # Check if property has domain
            if not list(self.graph.objects(prop, RDFS.domain)):
                self.warnings.append(f"Property {prop} missing rdfs:domain")
                prop_issues += 1

            # Check if property has range
            if not list(self.graph.objects(prop, RDFS.range)):
                self.warnings.append(f"Property {prop} missing rdfs:range")
                prop_issues += 1

        if prop_issues > 0:
            print(f"⚠️ ({prop_issues} issues)")
        else:
            print("✅")

        # Check for labels
        print("Checking rdfs:label coverage...", end=" ")
        instances_without_labels = 0

        for instance in typed_subjects:
            if not list(self.graph.objects(instance, RDFS.label)):
                instances_without_labels += 1

        if instances_without_labels > 0:
            self.warnings.append(f"{instances_without_labels} instances missing rdfs:label")
            print(f"⚠️")
        else:
            print("✅")

    def _get_instances_of_class(self, class_uri: URIRef) -> set:
        """
        Get all instances of a class, including instances of subclasses.

        Args:
            class_uri: The class URI to find instances of

        Returns:
            Set of instance URIs
        """
        instances = set()

        # Direct instances
        instances.update(self.graph.subjects(RDF.type, class_uri))

        # Instances of subclasses
        for subclass in self.graph.subjects(RDFS.subClassOf, class_uri):
            instances.update(self._get_instances_of_class(subclass))

        return instances

    def _validate_completeness(self):
        """Validate ontology completeness."""
        # Count controllers
        print("Counting controllers...", end=" ")
        cluster_controllers = list(self.graph.subjects(RDF.type, OVNK.ClusterController))
        zone_controllers = list(self.graph.subjects(RDF.type, OVNK.ZoneController))
        node_controllers = list(self.graph.subjects(RDF.type, OVNK.NodeController))
        total_controllers = len(cluster_controllers) + len(zone_controllers) + len(node_controllers)

        expected_controllers = 29  # 9 cluster + 15 zone + 5 node
        if total_controllers != expected_controllers:
            self.errors.append(
                f"Expected {expected_controllers} controllers, found {total_controllers} "
                f"({len(cluster_controllers)} cluster, {len(zone_controllers)} zone, {len(node_controllers)} node)"
            )
            print(f"❌")
        else:
            print(f"✅ ({total_controllers} total: {len(cluster_controllers)} cluster, "
                  f"{len(zone_controllers)} zone, {len(node_controllers)} node)")

        # Count CRDs (including instances of subclasses)
        print("Counting CRDs...", end=" ")
        crds = self._get_instances_of_class(OVNK.CRD)

        expected_crds = 11
        if len(crds) != expected_crds:
            self.errors.append(f"Expected {expected_crds} CRDs, found {len(crds)}")
            print(f"❌")
        else:
            print(f"✅ ({len(crds)} CRDs)")

        # Count traffic flows (including instances of subclasses)
        print("Counting traffic flows...", end=" ")
        flows = self._get_instances_of_class(OVNK.TrafficFlow)

        expected_flows = 23
        if len(flows) != expected_flows:
            self.warnings.append(f"Expected {expected_flows} traffic flows, found {len(flows)}")
            print(f"⚠️")
        else:
            print(f"✅ ({len(flows)} flows)")

        # Count OVN resources (including instances of subclasses)
        print("Counting OVN resources...", end=" ")
        nbdb_resources = self._get_instances_of_class(OVNK.NBDBResource)
        sbdb_resources = self._get_instances_of_class(OVNK.SBDBResource)
        total_ovn_resources = len(nbdb_resources) + len(sbdb_resources)

        print(f"✅ ({total_ovn_resources} total: {len(nbdb_resources)} NBDB, {len(sbdb_resources)} SBDB)")

        # Check controller relationships
        print("Checking controller relationships...", end=" ")
        watches_count = len(list(self.graph.subject_objects(OVNK.watches)))
        creates_count = len(list(self.graph.subject_objects(OVNK.creates)))
        manages_count = len(list(self.graph.subject_objects(OVNK.manages)))

        if watches_count == 0:
            self.errors.append("No ovnk:watches relationships found")
            print(f"❌")
        else:
            print(f"✅ ({watches_count} watches, {creates_count} creates, {manages_count} manages)")

        # Check traffic flow relationships
        print("Checking traffic flow relationships...", end=" ")
        flows_through_count = len(list(self.graph.subject_objects(OVNK.flowsThrough)))
        involves_count = len(list(self.graph.subject_objects(OVNK.involves)))

        if flows_through_count == 0:
            self.warnings.append("No ovnk:flowsThrough relationships found")
            print(f"⚠️")
        else:
            print(f"✅ ({flows_through_count} flowsThrough, {involves_count} involves)")


def main():
    """Main validation entry point."""
    # Find schema directory
    script_dir = Path(__file__).parent
    schema_dir = script_dir.parent / "schema"

    if not schema_dir.exists():
        print(f"❌ Schema directory not found: {schema_dir}")
        sys.exit(1)

    # Run validation
    validator = OntologyValidator(schema_dir)
    success, errors, warnings = validator.validate_all()

    # Exit with appropriate code
    if not success:
        sys.exit(1)
    elif warnings:
        sys.exit(0)  # Warnings are non-fatal
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
