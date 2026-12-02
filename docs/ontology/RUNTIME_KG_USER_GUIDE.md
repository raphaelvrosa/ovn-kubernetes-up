# Runtime knowledge graph

The runtime knowledge graph holds the state of one cluster in Neo4j: Kubernetes
objects, frr-k8s objects and OVN Northbound/Southbound rows, linked to each
other and to the controllers of the ontology that write them. Node labels are
the local names of the classes of the merged ontology
(`docs/ontology/schema/merged/ovnk-merged.ttl`): the label `LogicalSwitchPort`
is `ovnk:LogicalSwitchPort`.

The graph is built from a must-gather directory. A live cluster is read into
the same layout with `runtime-kg/collector/collect_must_gather.py`, so both go
through the same extractors. Only ovn-kubernetes state is collected: the
Kubernetes API and the OVN databases, not the node dataplane (`ip`, `nft`,
`vtysh`).

Install the Python packages once: `pip install -r docs/ontology/requirements.txt`.

## Build and check the graph

From `docs/ontology/runtime-kg`:

```bash
# A live cluster (skip for an existing must-gather); --logical-flows adds SB logical flows
python3 collector/collect_must_gather.py --kubeconfig ~/ovn.conf --output /tmp/mg

python3 loader/parse_must_gather.py --input /tmp/mg --output graph.cql
python3 loader/load_to_neo4j.py --input schema/neo4j_schema.cql --skip-auto-indexes --neo4j-password <pw>
python3 loader/load_to_neo4j.py --input graph.cql --neo4j-password <pw>
python3 queries/validation/runner.py --neo4j-password <pw> --output report.json
```

[runtime-kg/README.md](runtime-kg/README.md) describes the pipeline.
[runtime-kg/samples/kind/README.md](runtime-kg/samples/kind/README.md) shows how
to build a KIND cluster with `contrib/kind.sh`, run Neo4j as a container and
regenerate the committed sample under `runtime-kg/samples/kind/must-gather`,
which loads without a cluster.

## Further reading

- [runtime-kg/QUERY_WRITING_GUIDE.md](runtime-kg/QUERY_WRITING_GUIDE.md): node labels,
  properties and relationships in the graph, and how to write Cypher for them
- [runtime-kg/queries/README.md](runtime-kg/queries/README.md): debugging queries run
  with `run_debug_query.py`
- [runtime-kg/queries/validation/README.md](runtime-kg/queries/validation/README.md): the
  validation checks
- [runtime-kg/TROUBLESHOOTING_GUIDE.md](runtime-kg/TROUBLESHOOTING_GUIDE.md): Neo4j setup,
  checking a load, and problems with it
- [SPARQL_QUERY_GUIDE.md](SPARQL_QUERY_GUIDE.md): querying the ontology itself
