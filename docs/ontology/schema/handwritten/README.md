# Hand-Written Ontology Schemas

This directory contains the manually curated OVN-Kubernetes ontology schemas created during **Week 25-26** (Ontology Schema Creation phase).

## Files

| File | Description | Triples | Version |
|------|-------------|---------|---------|
| `base.ttl` | Core ontology classes and properties | 351 | 1.0.0 |
| `controller.ttl` | 26 controller definitions with relationships | 254 | 1.0.0 |
| `crd.ttl` | 11 CRD definitions with metadata | 179 | 1.0.0 |
| `ovn.ttl` | ~35 OVN NBDB/SBDB resource types | 290 | 1.0.0 |
| `traffic-flow.ttl` | 23 documented traffic flows | 258 | 1.0.0 |

**Total**: 1,332 triples

## Purpose

These ontologies were hand-written based on:
- Documentation review (Phase 4-5)
- Architecture analysis (Phase 1-2)
- Controller deep dive (Phase 2)
- Traffic flow documentation (Phase 4)

They represent the **authoritative, curated knowledge** about OVN-Kubernetes and serve as the foundation for the merged ontology.

## Maintenance

**DO NOT DELETE** these files. They are the source of truth for the ontology structure and serve as:
1. **Reference** for extracted metadata validation
2. **Baseline** for ontology evolution tracking
3. **Backup** in case extracted data is incorrect

## Updates

To update these files:
1. Edit the .ttl file directly
2. Validate with `validate_ontology.py`
3. Regenerate merged ontology with `merge_ontologies.py`
4. Document changes in version control commit message

## Related

- **Extracted ontologies**: `../extracted/` - Auto-generated from source code
- **Merged ontology**: `../merged/` - Combination of hand-written + extracted
- **Design decisions**: `../../design/ADR-ONTOLOGY-001.md`
