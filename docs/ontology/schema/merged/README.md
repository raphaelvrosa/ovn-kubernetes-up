# Merged Ontology

This directory contains the **unified OVN-Kubernetes ontology** that combines hand-written schemas with auto-extracted metadata, created during **Week 30** (RDF Merging phase).

## Files

| File | Description | Triples | Generated |
|------|-------------|---------|-----------|
| `ovnk-merged.ttl` | Complete merged ontology with provenance | TBD | Week 30 |

**Total**: TBD triples (hand-written: 1,332 + extracted: 108 + merge metadata)

## Purpose

The merged ontology serves as the **single source of truth** for OVN-Kubernetes knowledge representation, combining:

1. **Hand-written schemas** (`../handwritten/`):
   - Curated class hierarchy
   - Property definitions
   - Controller/CRD/OVN resource instances
   - Traffic flow documentation

2. **Extracted metadata** (`../extracted/`):
   - Source code relationships (watches, creates, deletes)
   - Test coverage data (hasE2ETest)
   - Documentation metadata (hasDocumentation, wordCount)

3. **Merge metadata**:
   - Provenance tracking (dcterms:source)
   - Conflict resolution notes
   - Merge timestamps

## Structure

The merged ontology includes:

### From Hand-Written Ontologies
- **Base classes**: Controller, CRD, OVNResource, TrafficFlow, Component
- **Properties**: watches, creates, modifies, deletes, manages, dependsOn, flowsThrough, involves
- **26 controllers** with full metadata
- **11 CRDs** with API schemas
- **~35 OVN resources** (NBDB/SBDB)
- **23 traffic flows** with latency/throughput data

### From Extracted Ontologies
- **Operational relationships**: Additional watches, creates, deletes from source code analysis
- **Test coverage**: E2E test links for 12 controllers
- **Documentation links**: Documentation metadata for 4 controllers

### Merge Enhancements
- **Provenance**: Each triple tagged with source (hand-written vs. extracted)
- **Conflict resolution**: Where hand-written and extracted differ, hand-written takes precedence
- **Augmentation**: Extracted triples add to (not replace) hand-written relationships

## Provenance Tracking

Every triple includes provenance metadata using Dublin Core Terms:

```turtle
# Hand-written triple
ctrl:egressip-cluster-controller ovnk:watches crd:EgressIP .
# Provenance
[] dcterms:source "handwritten" ;
   dcterms:created "2026-04-20" ;
   dcterms:creator "Documentation Team" .

# Extracted triple
ctrl:egressip-node-controller ovnk:watches ovnk:Node .
# Provenance
[] dcterms:source "extracted" ;
   dcterms:created "2026-04-20" ;
   dcterms:creator "extract_controller_metadata_v2.py" .
```

## Usage

### Loading into SPARQL Endpoint

```bash
# Apache Jena Fuseki
fuseki-server --update --mem /ovnk
curl -X POST -H "Content-Type: text/turtle" \
  --data-binary @ovnk-merged.ttl \
  http://localhost:3030/ovnk/data
```

### Querying with rdflib (Python)

```python
from rdflib import Graph

g = Graph()
g.parse("ovnk-merged.ttl", format="turtle")

# Query all controllers
query = """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
SELECT ?controller ?label WHERE {
    ?controller a ovnk:Controller .
    ?controller rdfs:label ?label .
}
"""
for row in g.query(query):
    print(f"{row.controller} - {row.label}")
```

### Using in Documentation

The merged ontology can be queried to auto-generate:
- Controller reference tables
- CRD API documentation
- Traffic flow diagrams
- Test coverage reports

## Regeneration

To regenerate the merged ontology:

```bash
cd "$(git rev-parse --show-toplevel)"
source docs-venv/bin/activate
python3 docs/ontology/scripts/merge_ontologies.py
```

This will:
1. Load all hand-written ontologies from `../handwritten/`
2. Load all extracted ontologies from `../extracted/`
3. Merge with conflict resolution (hand-written wins)
4. Add provenance metadata
5. Validate merged graph
6. Output to `ovnk-merged.ttl`

## Validation

The merged ontology is validated with:

```bash
python3 docs/ontology/scripts/validate_ontology.py merged/ovnk-merged.ttl
python3 docs/ontology/scripts/run_completeness_queries.py merged/ovnk-merged.ttl
```

Expected validation results:
- ✅ All hand-written classes and properties present
- ✅ All extracted relationships valid
- ✅ No conflicting triples (hand-written takes precedence)
- ✅ Provenance metadata complete

## Updates

**DO NOT MANUALLY EDIT** this file. To update:

1. **For structural changes**: Edit hand-written ontologies in `../handwritten/`
2. **For extracted data**: Improve extraction scripts or update source code
3. **Regenerate**: Run `merge_ontologies.py`
4. **Validate**: Run validation scripts
5. **Commit**: Version control all three directories (handwritten, extracted, merged)

## Version Control

All three ontology directories are tracked in git:
- `handwritten/` - Manually versioned (semantic versioning)
- `extracted/` - Regenerated on each extraction run (timestamped)
- `merged/` - Regenerated when either input changes (timestamped)

**Recommended workflow**:
1. Update hand-written ontologies as needed
2. Run extraction scripts weekly/monthly
3. Regenerate merged ontology
4. Validate and commit all changes together

## Related

- **Hand-written ontologies**: `../handwritten/` - Curated source of truth
- **Extracted ontologies**: `../extracted/` - Auto-generated metadata
- **Merge script**: `../../scripts/merge_ontologies.py`
- **Design decisions**: `../../design/ADR-ONTOLOGY-001.md`
- **Week 30 report**: `../../WEEK_30_RDF_MERGING_REPORT.md`
