# OVN-Kubernetes ontology schema

One ontology, in one schema namespace, `ovnk:` (`http://ovn-kubernetes.io/ontology#`).
Individuals use `ctrl:` (controllers), `crd:` (CRDs), `ovn:` (OVN topology roles)
and `flow:` (traffic flows), all under `http://ovn-kubernetes.io/ontology/`.

## Layout

```
core.ttl                              hand-written: upper classes, Kubernetes resource classes,
                                      process individuals and every ovnk: property
handwritten/ovn-topology.ttl          hand-written OVN topology roles (ovn:)
handwritten/traffic-flow.ttl          hand-written traffic flows (flow:)
handwritten/controller-relations.ttl  hand-written relations between controllers, kinds and OVN tables
handwritten/neo4j-labels.ttl          Neo4j node label of each OVN table class the extractors use
generated/controllers.ttl             from docs/controllers/controllers.yaml
generated/crds.ttl                    from helm/ovn-kubernetes/crds/*.yaml and go-controller/pkg/crd
generated/ovn-nbdb.ttl                from go-controller/pkg/nbdb/*.go
generated/ovn-sbdb.ttl                from go-controller/pkg/sbdb/*.go
merged/ovnk-merged.ttl                union of all of the above; the file tools read
```

Only `core.ttl` and the generated files declare `ovnk:` terms. A hand-written
file that needs a new class or property adds it to `core.ttl`, with an
`rdfs:label` and a one-sentence `rdfs:comment`.

Hand-written files use plain string, integer and boolean literals and no blank
nodes, so that the build can write them back deterministically.

## Commands

Run from the repository root (`PYTHON` defaults to `python3`):

```
make -C docs/ontology ontology   # run the three generators, then build merged/ovnk-merged.ttl
make -C docs/ontology check      # scripts/check_ontology.py: drift, undeclared terms, dangling
                                 # references, labels, paths, extractor labels
make -C docs/ontology test       # pytest over docs/ontology/tests and runtime-kg/tests
```

Never edit `generated/` or `merged/` by hand; `make check` fails when they differ
from a fresh run. To query the merged file, see `scripts/query_ontology.py --list`.
