# Merged ontology

`ovnk-merged.ttl` is the union of `../core.ttl`, `../handwritten/*.ttl` and
`../generated/*.ttl`, written by `docs/ontology/scripts/build_ontology.py`.
Statements are sorted and the file has no timestamp, so the same inputs give
the same bytes. Each source's `owl:Ontology` header is left out.

Do not edit it. Rebuild with `make -C docs/ontology ontology`; `make -C docs/ontology check`
fails when it is out of date.
