# Extracted Ontology Metadata

This directory contains auto-generated RDF triples extracted from OVN-Kubernetes source code, tests, and documentation during **Week 27-29** (Source Code Extraction phase).

## Files

| File | Description | Triples | Generated |
|------|-------------|---------|-----------|
| `controller_extracted.ttl` | Controller operations (watches, creates, deletes) | 32 | Week 27-28 |
| `test_doc_extracted.ttl` | Test coverage and documentation metadata | 76 | Week 29 |

**Total**: 108 triples

## Purpose

These ontologies were **automatically extracted** from:

### `controller_extracted.ttl` (Week 27-28)
**Sources**:
- `go-controller/pkg/ovn/*.go` - Zone-level controllers
- `go-controller/pkg/node/controllers/*` - Node-level controllers
- `go-controller/pkg/ovn/controller/*` - Specialized controllers

**Extracted relationships**:
- `ovnk:watches` - Controller watches Kubernetes resource (6 triples)
- `ovnk:creates` - Controller creates OVN resource (7 triples)
- `ovnk:deletes` - Controller deletes OVN resource (19 triples)

**Extraction method**: Regex-based Go code parsing

### `test_doc_extracted.ttl` (Week 29)
**Sources**:
- `test/e2e/*.go` - Ginkgo E2E tests
- `docs/controllers/**/*.md` - Controller documentation

**Extracted relationships**:
- `ovnk:hasE2ETest` - Controller has E2E test coverage (12 triples)
- `ovnk:hasDocumentation` - Controller has documentation (4 triples)
- Test metadata: testCount, testFile (24 triples)
- Doc metadata: wordCount, docStatus, hasDiagrams, hasExamples (36 triples)

**Extraction method**: Regex-based test/markdown parsing

## Coverage

**Controller Operations** (Week 27-28):
- Controllers extracted: 27
- Controllers with operations: 14 (52%)
- Coverage: 27% watches, 41% creates (vs. hand-written ontology)

**Test & Documentation** (Week 29):
- E2E test files: 7
- Controllers with E2E tests: 12 (46%)
- Documentation files: 26
- Controllers with doc mappings: 4 (15%)

## Limitations

**Known gaps** (due to regex-based extraction):
1. Indirect watch registrations not captured
2. Compound operations (CreateOrUpdate) not fully parsed
3. Cluster-level controllers not scanned (placeholder entries only)
4. Only 16% of E2E test files mapped
5. Only 15% of documentation files have controller mappings

**See**: `../../WEEK_27-28_EXTRACTION_REPORT.md` and `../../WEEK_29_TEST_DOC_REPORT.md` for details.

## Regeneration

To regenerate extracted ontologies:

```bash
# Week 27-28: Controller metadata
python3 ../../scripts/extract_controller_metadata_v2.py
python3 ../../scripts/extract_crd_metadata.py
python3 ../../scripts/generate_rdf_from_metadata.py

# Week 29: Test & documentation metadata
python3 ../../scripts/extract_test_metadata.py
python3 ../../scripts/extract_doc_metadata.py
python3 ../../scripts/generate_test_doc_rdf.py
```

**DO NOT MANUALLY EDIT** these files - they are auto-generated. Edit the source code or improve extraction scripts instead.

## Validation

Extracted triples are validated during merge process:
1. Check for conflicts with hand-written ontology
2. Verify URIs exist in base ontology
3. Flag suspicious relationships for manual review

## Related

- **Hand-written ontologies**: `../handwritten/` - Curated knowledge base
- **Merged ontology**: `../merged/` - Combination of hand-written + extracted
- **Extraction scripts**: `../../scripts/extract_*.py`
- **Source data**: `../../data/*.json`
