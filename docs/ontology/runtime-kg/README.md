# Runtime Knowledge Graph

Turns an OVN-Kubernetes must-gather into a Neo4j graph of Kubernetes objects and
OVN Northbound/Southbound rows, and checks that graph for known inconsistencies.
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

# 1. Extract: Kubernetes YAML, ovn-nbctl/ovn-sbctl "list" dumps, UDNs and NADs -> Cypher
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

`parse_must_gather.py --load-to-neo4j --neo4j-password <pw>` does steps 1 and 3 in one go.
`load_to_neo4j.py --clear-first` deletes the whole database and asks for confirmation first.

## Layout

| Path | What it is |
|------|------------|
| `extractors/extract_k8s_resources.py` | Pods, Services, Namespaces, NetworkPolicies, EgressIPs, EgressFirewalls, EgressServices, AdminNetworkPolicies |
| `extractors/extract_ovn_nbdb.py`, `extract_ovn_sbdb.py` | OVN tables from `ovn-nbctl list` / `ovn-sbctl list` dumps; shared parsing in `ovn_dump.py`, linking statements in `ovn_cross_references.py` |
| `extractors/extract_udn.py` | UserDefinedNetwork, ClusterUserDefinedNetwork, NetworkAttachmentDefinition |
| `extractors/cli.py` | `--input/--output` entry point each extractor uses when run alone |
| `loader/parse_must_gather.py` | Runs all extractors over one must-gather |
| `loader/load_to_neo4j.py` | The only loader: splits statements, loads nodes before relationships, `--dry-run` |
| `schema/import_ontology_schema.py` | The only schema generator; output committed as `schema/neo4j_schema.cql` |
| `queries/validation/` | The validation system: `runner.py`, one class per check, `config/validation-config.json` |
| `queries/debug_queries.py`, `run_debug_query.py` | Parameterised lookups for one pod, service or policy |
| `tests/` | `python3 -m pytest docs/ontology/runtime-kg/tests` (no Neo4j needed) |

### Validation

`config/validation-config.json` enables nine checks that work on the graph the
extractors produce: orphaned logical switch ports, pods without a port, duplicate
pod IPs, NBDB/SBDB port binding sync, dangling chassis and datapath bindings, and
three UDN checks. The other ten are disabled; each entry's `disabled_reason` names
the node or relationship the extractors do not emit yet. Checks only read the
graph and print suggested remediation; nothing changes a cluster or database.

## Not wired into the pipeline

- **Live-cluster reference** (to be ported onto the must-gather pipeline):
  `extractors/extract_live_k8s.py`, `extract_live_nbdb.py`, `extract_live_sbdb.py`
  (kubectl/ovn-nbctl/ovn-sbctl against a running cluster, RDF output),
  `controller_inference.py` + `controller_inference_ovn.py` (which controller owns
  a resource) and `link_runtime_graph.py` (joins the three RDF graphs). They emit
  `ovnk:` terms; instance IRIs keep the `http://ovn-kubernetes.io/runtime#` base
  (`runtime/` for the SBDB extractor). Their controller IRIs (`ovnk:controller/<name>`)
  do not yet follow the `ctrl:<slug>` registry names.
- **Sample graphs** `runtime-kg-{k8s,nbdb,sbdb,linked}.ttl`: output of those scripts
  on a three-node KIND cluster, rewritten onto declared `ovnk:` terms and `ctrl:` controllers.
- `import_architectural_ontology.py`: loads controllers, CRDs, traffic flows and
  `ovnk:watches` relations from the merged ontology as `:ArchitecturalEntity` nodes.
- `validation-queries/`: Cypher queries written for the live-cluster graph
  (`MAPPEDTO`, `GENERATEDBY`, `discoveredOnNode`); no runner executes them.
