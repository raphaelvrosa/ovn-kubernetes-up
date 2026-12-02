# Neo4j schema from the ontology

`import_ontology_schema.py` reads the merged ontology
(`docs/ontology/schema/merged/ovnk-merged.ttl`) and writes the Neo4j
constraints and indexes for the runtime graph. Its output is committed as
`neo4j_schema.cql`; load that file before any data (see
[../README.md](../README.md#pipeline)).

```bash
cd docs/ontology/runtime-kg
python3 schema/import_ontology_schema.py --output schema/neo4j_schema.cql
python3 loader/load_to_neo4j.py --input schema/neo4j_schema.cql --skip-auto-indexes --neo4j-password <pw>
```

| Option | Meaning |
|---|---|
| `--output` | File to write (required) |
| `--ontology-dir` | Directory holding `ovnk-merged.ttl` (default `docs/ontology/schema/merged`) |
| `--ontology-file` | A specific Turtle file instead |
| `--apply` | Also load the written file into Neo4j through the loader; needs `--neo4j-password` |
| `--neo4j-url`, `--neo4j-user`, `--neo4j-password` | Connection for `--apply` |
| `--verbose` | Debug logging |

Regenerate the file after changing the ontology. No test or `make check` step
compares it with a fresh run, so check with `git diff` after regenerating.

## What the file contains

Statements, all with `IF NOT EXISTS`:

- **Uniqueness constraints**, for a fixed list of classes in the script:
  `uuid` for Chassis, DatapathBinding, LogicalRouter, LogicalRouterPort,
  LogicalSwitch, LogicalSwitchPort and PortBinding; `(namespace, name)` for Pod,
  Service, NetworkPolicy and EgressFirewall; `name` for Namespace, Node and
  EgressIP. Other labels, including ACL, NAT, LoadBalancer and PortGroup, have
  no constraint.
- **Indexes**: `Pod.namespace`, `Service.namespace`, `LogicalSwitchPort.name`,
  `PortBinding.logical_port`, `Chassis.hostname`.

Comments, which Neo4j ignores:

- one line per `owl:Class` with its `rdfs:comment`;
- `// Relationship:` lines for every `owl:ObjectProperty`, with its domain and
  range. The relationship name there is the property name in upper snake case
  (`bindsPort` becomes `BINDS_PORT`). It is not always the type the extractors
  write: that is the property's `ovnk:neo4jRelationship` (`BINDS` for
  `bindsPort`), listed in [../QUERY_WRITING_GUIDE.md](../QUERY_WRITING_GUIDE.md#relationships);
- `// Properties for <Class>:` lines grouping `owl:DatatypeProperty` terms by domain.

The constraints are why the schema is loaded with `--skip-auto-indexes`, before
the data: Neo4j 5 creates a uniqueness constraint together with its own index
and cannot create one on a property that already has a plain index.

## Checking a database

```cypher
SHOW CONSTRAINTS
```

```cypher
SHOW INDEXES
```

`tests/test_schema_importer.py` tests the generator.
