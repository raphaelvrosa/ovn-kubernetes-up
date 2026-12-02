# Runtime knowledge graph tests

Unit tests for the must-gather pipeline. They need no cluster and no Neo4j:
Neo4j is replaced by a fake driver and `kubectl` by a fake executable.

```bash
pip install -r docs/ontology/requirements.txt
python3 -m pytest docs/ontology/runtime-kg/tests          # from the repository root
make -C docs/ontology test                                # these and docs/ontology/tests
```

| File | Covers |
|---|---|
| `test_extractors.py` | Kubernetes resources extractor |
| `test_k8s_cluster_objects.py` | Label selector matching, Node and EgressIP extraction, `SELECTS` and `ASSIGNED_TO` |
| `test_ovn_links.py` | OVSDB map parsing, the parsed NBDB properties (owners, router port peers, load balancer backends) and the links built on them |
| `test_ovn_nbdb_extractor.py`, `test_ovn_sbdb_extractor.py` | OVN extractors on the `ovn-nbctl`/`ovn-sbctl` dumps in `fixtures/` |
| `test_udn_extractor.py` | UserDefinedNetwork, ClusterUserDefinedNetwork and NAD extractor |
| `test_routing_extractor.py` | RouteAdvertisements, frr-k8s and VTEP extractor and its links |
| `test_controller_extractor.py` | Controller nodes from the ontology and the `MANAGED_BY` rules |
| `test_ovn_nbdb_policy_tables.py` | NB router policies, static routes, address sets, QoS and load balancer groups, and their links |
| `test_ovn_encap.py` | SB Encap rows and the chassis to encap link |
| `test_ovn_logical_flows.py` | SB logical flows and their datapaths, directly or through a datapath group |
| `test_zones_and_links.py` | `zone` of rows dumped per node, the pod `hostNetwork` flag, and the link statements (pod to port, zone-local matches) |
| `test_kind_sample.py` | Parses `samples/kind/must-gather`: NBDB and SBDB rows are present and every pod-network pod has its port in its node's zone |
| `test_parser.py` | `loader/parse_must_gather.py` and its must-gather layout checks |
| `test_loader.py` | `loader/load_to_neo4j.py`: statement splitting, node-before-relationship ordering, batching, dry run, errors |
| `test_collector.py` | `collector/collect_must_gather.py` against a fake `kubectl`: layout written, skipped resources, failures |
| `test_schema_importer.py` | `schema/import_ontology_schema.py` |
| `test_debug_queries.py` | Names, descriptions, parameters and Cypher text of `queries/debug_queries.py` (not their results) |
| `test_validation_runner.py` | `queries/validation/runner.py` and its config: enabled and disabled checks, violations, query errors, report |
| `test_architectural_import.py` | `import_architectural_ontology.py` against a small ontology |

`fixtures/` holds one dump per OVN table the extractors read and small YAML
objects (Pod, Service, Namespace, NetworkPolicy, EgressIP).

## Against a real Neo4j

`../tests_neo4j/conftest.py` clears the database and loads the schema and the
KIND sample into Neo4j once per run.
`../tests_neo4j/test_validation_fixtures.py` runs every enabled validation
check, and for each check plants a defect in a rolled-back transaction and
expects the check to find it. `../tests_neo4j/test_debug_queries_neo4j.py`
checks the rows of every debug query (and of `run_debug_query.py`) for known
objects of the sample.

```bash
export NEO4J_PASSWORD=<pw>      # NEO4J_URL and NEO4J_USER default to bolt://localhost:7687 and neo4j
make -C docs/ontology test-neo4j
```

Start Neo4j as in [../samples/kind/README.md](../samples/kind/README.md#load-into-neo4j).
Without `NEO4J_PASSWORD` the tests fail with a message saying so.
