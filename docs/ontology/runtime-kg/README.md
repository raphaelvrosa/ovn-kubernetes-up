# Runtime Knowledge Graph

Turns an OVN-Kubernetes must-gather into a Neo4j graph of Kubernetes objects and
OVN Northbound/Southbound rows, linked to the controllers that write them, and
checks that graph for known inconsistencies.
Node labels match the `ovnk:` class names in
`docs/ontology/schema/merged/ovnk-merged.ttl`.

Requirements: `pip install -r docs/ontology/requirements.txt`, and a Neo4j 5 server
for the steps that load or query.

## Pipeline

```
must-gather ──► extractors/*  ──► loader/parse_must_gather.py ──► graph.cql ──► loader/load_to_neo4j.py ──► Neo4j
                                                                                     ▲
docs/ontology/schema/merged/ovnk-merged.ttl ──► schema/import_ontology_schema.py ──► schema/neo4j_schema.cql
```

```bash
cd docs/ontology/runtime-kg

# 1. Extract: Kubernetes YAML, ovn-nbctl/ovn-sbctl "list" dumps, UDNs and NADs,
#    route advertisement and frr-k8s objects, and the controllers of the ontology -> Cypher
python3 loader/parse_must_gather.py --input /path/to/must-gather --output graph.cql

# 2. Check what would be loaded, without connecting
python3 loader/load_to_neo4j.py --input graph.cql --dry-run

# 3. Load the schema, then the data
python3 loader/load_to_neo4j.py --input schema/neo4j_schema.cql --skip-auto-indexes --neo4j-password <pw>
python3 loader/load_to_neo4j.py --input graph.cql --validate --neo4j-password <pw>

# 4. Validate
python3 queries/validation/runner.py --neo4j-password <pw> --output report.json

# Investigate one object
python3 queries/run_debug_query.py list
python3 queries/run_debug_query.py connectivity --pod1 ns/a --pod2 ns/b --neo4j-password <pw>
```

`parse_must_gather.py --load-to-neo4j --neo4j-password <pw>` extracts and loads
the data in one go (steps 1 and the second command of 3). It does not load the
schema: load `schema/neo4j_schema.cql` first, as in step 3.
`load_to_neo4j.py --clear-first` deletes the whole database and asks for confirmation first.

## Layout

| Path | What it is |
|------|------------|
| `collector/collect_must_gather.py` | Writes a must-gather in the layout the extractors read, from a running cluster: Kubernetes objects (including RouteAdvertisements, VTEP and frr-k8s objects when served) and per-node OVN table dumps; `--logical-flows` adds the Southbound Logical_Flow and Logical_DP_Group tables |
| `extractors/extract_k8s_resources.py` | Pods, Services, Namespaces, NetworkPolicies, EgressFirewalls, EgressServices, AdminNetworkPolicies |
| `extractors/extract_k8s_cluster.py` | Nodes and EgressIPs, and the `SELECTS` and `ASSIGNED_TO` links, for the Kubernetes extractor |
| `extractors/k8s_selectors.py` | Label selector matching and Node annotation parsing used by the Kubernetes extractor |
| `extractors/extract_ovn_nbdb.py`, `extract_ovn_sbdb.py` | OVN tables from `ovn-nbctl list` / `ovn-sbctl list` dumps; shared parsing in `ovn_dump.py`, router policies, static routes, address sets, QoS and load balancer groups in `ovn_nbdb_tables.py`, linking statements in `ovn_cross_references.py` |
| `extractors/extract_udn.py` | UserDefinedNetwork, ClusterUserDefinedNetwork, NetworkAttachmentDefinition |
| `extractors/extract_routing.py` | RouteAdvertisements, FRRConfiguration, FRRNodeState, BGPSessionState, VTEP and their links |
| `extractors/extract_controllers.py` | Controller nodes from the merged ontology, and `MANAGED_BY` from OVN rows to the controllers that write them |
| `extractors/cli.py` | `--input/--output` entry point each extractor uses when run alone |
| `loader/parse_must_gather.py` | Runs all extractors over one must-gather |
| `loader/load_to_neo4j.py` | The only loader: splits statements, loads nodes before relationships, `--dry-run` |
| `schema/import_ontology_schema.py` | The only schema generator; output committed as `schema/neo4j_schema.cql` |
| `queries/validation/` | The validation system: `runner.py`, one class per check, `config/validation-config.json` |
| `queries/debug_queries.py`, `run_debug_query.py` | Parameterised lookups for one pod, service or policy |
| `tests/` | `python3 -m pytest docs/ontology/runtime-kg/tests` (no Neo4j needed) |
| `tests_neo4j/` | Validation checks and debug queries against the KIND sample in a real Neo4j: `make -C docs/ontology test-neo4j` |

### Validation

`config/validation-config.json` enables all 24 checks; they are listed in
[queries/validation/README.md](queries/validation/README.md).
`tests_neo4j/test_validation_fixtures.py` runs each one on the KIND sample, where
it must pass, and after a mutation that plants its defect, which it must report.
Checks only read the graph and print suggested remediation; nothing changes a
cluster or database.

## Not wired into the pipeline

- `import_architectural_ontology.py`: loads controllers, CRDs, traffic flows and
  `ovnk:watches` relations from the merged ontology as `:ArchitecturalEntity` nodes.
