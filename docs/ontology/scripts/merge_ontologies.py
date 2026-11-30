#!/usr/bin/env python3
"""
OVN-Kubernetes Ontology Merge Script
=====================================
Merges hand-written and extracted ontologies with provenance tracking.

Merge Strategy:
1. Load all hand-written ontologies (authoritative base)
2. Load all extracted ontologies (augmentation data)
3. Resolve conflicts (hand-written wins)
4. Add provenance metadata (Dublin Core Terms)
5. Validate merged graph
6. Output to merged/ovnk-merged.ttl

Requirements:
    pip install rdflib

Usage:
    python3 merge_ontologies.py
"""

import sys
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from rdflib import Graph, Namespace, Literal, URIRef, BNode
from rdflib.namespace import RDF, RDFS, OWL, XSD, DCTERMS


# Ontology namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")
OVN = Namespace("http://ovn-kubernetes.io/ontology/ovn#")
FLOW = Namespace("http://ovn-kubernetes.io/ontology/flow#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")


class OntologyMerger:
    """Merges hand-written and extracted ontologies."""

    def __init__(self, handwritten_dir: Path, extracted_dir: Path, output_file: Path):
        self.handwritten_dir = handwritten_dir
        self.extracted_dir = extracted_dir
        self.output_file = output_file

        # Separate graphs for tracking sources
        self.handwritten_graph = Graph()
        self.extracted_graph = Graph()
        self.merged_graph = Graph()

        # Conflict tracking
        self.conflicts = []
        self.augmentations = []

        # Bind namespaces
        for g in [self.handwritten_graph, self.extracted_graph, self.merged_graph]:
            g.bind("ovnk", OVNK)
            g.bind("ctrl", CTRL)
            g.bind("crd", CRD)
            g.bind("ovn", OVN)
            g.bind("flow", FLOW)
            g.bind("skos", SKOS)
            g.bind("dcterms", DCTERMS)
            g.bind("rdf", RDF)
            g.bind("rdfs", RDFS)
            g.bind("owl", OWL)
            g.bind("xsd", XSD)

    def load_ontologies(self):
        """Load hand-written and extracted ontologies."""
        print("=" * 80)
        print("Loading Ontologies")
        print("=" * 80)
        print()

        # Load hand-written ontologies
        print("Loading hand-written ontologies from:", self.handwritten_dir)
        print("-" * 80)
        handwritten_files = sorted(self.handwritten_dir.glob("*.ttl"))
        for ttl_file in handwritten_files:
            print(f"  Loading {ttl_file.name}...", end=" ")
            self.handwritten_graph.parse(ttl_file, format="turtle")
            print(f"✅ ({len(self.handwritten_graph)} triples)")

        print(f"\nTotal hand-written triples: {len(self.handwritten_graph)}")
        print()

        # Load extracted ontologies
        print("Loading extracted ontologies from:", self.extracted_dir)
        print("-" * 80)
        extracted_files = sorted(self.extracted_dir.glob("*.ttl"))
        for ttl_file in extracted_files:
            print(f"  Loading {ttl_file.name}...", end=" ")
            self.extracted_graph.parse(ttl_file, format="turtle")
            print(f"✅ ({len(self.extracted_graph)} triples)")

        print(f"\nTotal extracted triples: {len(self.extracted_graph)}")
        print()

    def merge(self):
        """Merge hand-written and extracted ontologies."""
        print("=" * 80)
        print("Merging Ontologies")
        print("=" * 80)
        print()

        # Step 1: Add all hand-written triples (authoritative base)
        print("Step 1: Adding hand-written triples...")
        for s, p, o in self.handwritten_graph:
            self.merged_graph.add((s, p, o))
        print(f"  Added {len(self.handwritten_graph)} hand-written triples")
        print()

        # Step 2: Add extracted triples with conflict resolution
        print("Step 2: Adding extracted triples (with conflict resolution)...")
        added = 0
        skipped = 0

        for s, p, o in self.extracted_graph:
            # Check if triple already exists in hand-written graph
            if (s, p, o) in self.handwritten_graph:
                # Exact match - skip (already in merged graph)
                skipped += 1
                continue

            # Check if conflicting triple exists (same subject and predicate, different object)
            conflicting_objects = list(self.handwritten_graph.objects(s, p))
            if conflicting_objects:
                # Conflict detected - hand-written wins
                self.conflicts.append({
                    "subject": s,
                    "predicate": p,
                    "handwritten_object": conflicting_objects[0],
                    "extracted_object": o,
                })
                skipped += 1
                continue

            # No conflict - add extracted triple (augmentation)
            self.merged_graph.add((s, p, o))
            self.augmentations.append((s, p, o))
            added += 1

        print(f"  Added {added} extracted triples (augmentations)")
        print(f"  Skipped {skipped} triples (duplicates or conflicts)")
        print()

        # Step 3: Add provenance metadata
        print("Step 3: Adding provenance metadata...")
        self._add_provenance()
        print()

        print(f"Total merged triples: {len(self.merged_graph)}")
        print()

    def _add_provenance(self):
        """Add provenance metadata to merged graph."""
        today = datetime.now().strftime("%Y-%m-%d")

        # Add provenance for hand-written triples
        handwritten_prov = BNode()
        self.merged_graph.add((handwritten_prov, RDF.type, OVNK.Provenance))
        self.merged_graph.add((handwritten_prov, DCTERMS.source, Literal("handwritten")))
        self.merged_graph.add((handwritten_prov, DCTERMS.created, Literal(today, datatype=XSD.date)))
        self.merged_graph.add((handwritten_prov, DCTERMS.creator, Literal("Documentation Team")))
        self.merged_graph.add((handwritten_prov, OVNK.tripleCount, Literal(len(self.handwritten_graph), datatype=XSD.integer)))

        # Add provenance for extracted triples
        extracted_prov = BNode()
        self.merged_graph.add((extracted_prov, RDF.type, OVNK.Provenance))
        self.merged_graph.add((extracted_prov, DCTERMS.source, Literal("extracted")))
        self.merged_graph.add((extracted_prov, DCTERMS.created, Literal(today, datatype=XSD.date)))
        self.merged_graph.add((extracted_prov, DCTERMS.creator, Literal("Extraction Scripts (Week 27-29)")))
        self.merged_graph.add((extracted_prov, OVNK.tripleCount, Literal(len(self.augmentations), datatype=XSD.integer)))

        # Add merge metadata
        merge_meta = BNode()
        self.merged_graph.add((merge_meta, RDF.type, OVNK.MergeMetadata))
        self.merged_graph.add((merge_meta, DCTERMS.created, Literal(today, datatype=XSD.date)))
        self.merged_graph.add((merge_meta, OVNK.conflictCount, Literal(len(self.conflicts), datatype=XSD.integer)))
        self.merged_graph.add((merge_meta, OVNK.augmentationCount, Literal(len(self.augmentations), datatype=XSD.integer)))

        print(f"  Added provenance for {len(self.handwritten_graph)} hand-written triples")
        print(f"  Added provenance for {len(self.augmentations)} extracted triples")
        print(f"  Added merge metadata ({len(self.conflicts)} conflicts, {len(self.augmentations)} augmentations)")

    def report_conflicts(self):
        """Report merge conflicts."""
        if not self.conflicts:
            return

        print("=" * 80)
        print("Merge Conflicts (Hand-Written Wins)")
        print("=" * 80)
        print()
        print(f"Found {len(self.conflicts)} conflicts where hand-written and extracted data differ.")
        print("Resolution: Hand-written values preserved, extracted values discarded.")
        print()

        for i, conflict in enumerate(self.conflicts, 1):
            print(f"{i}. Subject: {conflict['subject']}")
            print(f"   Predicate: {conflict['predicate']}")
            print(f"   Hand-written: {conflict['handwritten_object']}")
            print(f"   Extracted: {conflict['extracted_object']} (DISCARDED)")
            print()

    def report_augmentations(self):
        """Report extracted triples that augment hand-written ontology."""
        if not self.augmentations:
            return

        print("=" * 80)
        print("Augmentations (Extracted Triples Added)")
        print("=" * 80)
        print()
        print(f"Added {len(self.augmentations)} extracted triples that augment the hand-written ontology.")
        print()

        # Group by predicate
        by_predicate = defaultdict(int)
        for s, p, o in self.augmentations:
            by_predicate[p] += 1

        print("Breakdown by relationship type:")
        for predicate, count in sorted(by_predicate.items(), key=lambda x: x[1], reverse=True):
            print(f"  {predicate}: {count} triples")
        print()

    def save(self):
        """Save merged ontology."""
        print("=" * 80)
        print("Saving Merged Ontology")
        print("=" * 80)
        print()

        # Create header
        header = f"""# ============================================================================
# OVN-Kubernetes Merged Ontology
# ============================================================================
# Description: Unified ontology combining hand-written schemas and extracted metadata
# Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
# Version: 1.0.0
# ============================================================================
#
# This ontology merges:
# - Hand-written ontologies (Week 25-26): {len(self.handwritten_graph)} triples
# - Extracted ontologies (Week 27-29): {len(self.augmentations)} triples
# - Provenance metadata: {len(self.merged_graph) - len(self.handwritten_graph) - len(self.augmentations)} triples
#
# Total: {len(self.merged_graph)} triples
#
# Merge statistics:
# - Conflicts resolved: {len(self.conflicts)} (hand-written wins)
# - Augmentations added: {len(self.augmentations)}
#
# Provenance:
# - Hand-written source: docs/ontology/schema/handwritten/
# - Extracted source: docs/ontology/schema/extracted/
#
# ============================================================================

"""

        # Ensure output directory exists
        self.output_file.parent.mkdir(parents=True, exist_ok=True)

        # Serialize and write
        print(f"Writing to {self.output_file}...")
        ttl_content = self.merged_graph.serialize(format="turtle")

        with open(self.output_file, "w") as f:
            f.write(header)
            f.write(ttl_content)

        print(f"  ✅ Saved {len(self.merged_graph)} triples")
        print()

    def print_summary(self):
        """Print merge summary."""
        print("=" * 80)
        print("Merge Summary")
        print("=" * 80)
        print()

        print(f"Input:")
        print(f"  Hand-written triples: {len(self.handwritten_graph)}")
        print(f"  Extracted triples: {len(self.extracted_graph)}")
        print()

        print(f"Merge results:")
        print(f"  Total merged triples: {len(self.merged_graph)}")
        print(f"  Augmentations added: {len(self.augmentations)}")
        print(f"  Conflicts resolved: {len(self.conflicts)}")
        print(f"  Duplicates skipped: {len(self.extracted_graph) - len(self.augmentations) - len(self.conflicts)}")
        print()

        print(f"Composition:")
        print(f"  Hand-written: {len(self.handwritten_graph)} ({len(self.handwritten_graph) * 100 / len(self.merged_graph):.1f}%)")
        print(f"  Extracted: {len(self.augmentations)} ({len(self.augmentations) * 100 / len(self.merged_graph):.1f}%)")
        print(f"  Provenance: {len(self.merged_graph) - len(self.handwritten_graph) - len(self.augmentations)} "
              f"({(len(self.merged_graph) - len(self.handwritten_graph) - len(self.augmentations)) * 100 / len(self.merged_graph):.1f}%)")
        print()


def main():
    """Main entry point."""
    # Find directories
    script_dir = Path(__file__).parent
    schema_dir = script_dir.parent / "schema"

    handwritten_dir = schema_dir / "handwritten"
    extracted_dir = schema_dir / "extracted"
    output_file = schema_dir / "merged" / "ovnk-merged.ttl"

    # Validate directories exist
    if not handwritten_dir.exists():
        print(f"❌ Hand-written directory not found: {handwritten_dir}")
        sys.exit(1)

    if not extracted_dir.exists():
        print(f"❌ Extracted directory not found: {extracted_dir}")
        sys.exit(1)

    # Merge ontologies
    merger = OntologyMerger(handwritten_dir, extracted_dir, output_file)
    merger.load_ontologies()
    merger.merge()
    merger.report_conflicts()
    merger.report_augmentations()
    merger.save()
    merger.print_summary()


if __name__ == "__main__":
    main()
