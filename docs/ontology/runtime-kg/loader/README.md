# Must-gather parser and Neo4j loader

`parse_must_gather.py` runs the four extractors (Kubernetes, OVN NBDB, OVN SBDB,
UDN) over one must-gather directory and collects their Cypher statements.
`load_to_neo4j.py` loads a `.cql` file into Neo4j. The steps in order are in
[../README.md](../README.md#pipeline).

## parse_must_gather.py

```bash
cd docs/ontology/runtime-kg
python3 loader/parse_must_gather.py --input /path/to/must-gather --output graph.cql
python3 loader/parse_must_gather.py --input /path/to/must-gather --output -          # statements to stdout
python3 loader/parse_must_gather.py --input /path/to/must-gather --load-to-neo4j --neo4j-password <pw>
```

| Option | Meaning |
|---|---|
| `--input` | Must-gather directory (required) |
| `--output FILE` | Write the statements; `-` writes them to stdout |
| `--load-to-neo4j` | Load the statements with the loader, nodes before relationships |
| `--neo4j-url`, `--neo4j-user`, `--neo4j-password` | Connection; defaults `bolt://localhost:7687` and `neo4j`; the password is required with `--load-to-neo4j` |
| `--verbose` | Debug logging |

One of `--output` and `--load-to-neo4j` is required. `--load-to-neo4j` loads
only the extracted data: it neither loads `schema/neo4j_schema.cql` nor creates
the loader's default indexes, so load the schema first.

Before extracting, the parser checks that `--input` holds at least one of
`namespaces/`, `cluster-scoped-resources/` and `network_logs/`. If it holds none
but a directory up to two levels below does (an unpacked must-gather archive
usually has one more level), it prints that path and exits. A directory missing
some of the three is accepted with a warning.

The command exits 1 when an extractor counted errors, after writing or loading
what it extracted.

## load_to_neo4j.py

```bash
python3 loader/load_to_neo4j.py --input graph.cql --dry-run
python3 loader/load_to_neo4j.py --input schema/neo4j_schema.cql --skip-auto-indexes --neo4j-password <pw>
python3 loader/load_to_neo4j.py --input graph.cql --validate --neo4j-password <pw>
```

| Option | Meaning |
|---|---|
| `--input` | `.cql` file (required) |
| `--dry-run` | Parse and count node and relationship statements; no connection |
| `--neo4j-url`, `--neo4j-user`, `--neo4j-password` | Connection; the password is required unless `--dry-run` (`NEO4J_PASSWORD` is not read) |
| `--batch-size` | Statements per progress-bar step (default 100); each statement runs in its own auto-commit transaction |
| `--clear-first` | Ask for `yes`, then delete every node and relationship before loading; constraints and indexes stay |
| `--skip-auto-indexes` | Do not create the loader's default indexes; use it when loading the schema file |
| `--validate` | After loading, print counts of nodes, relationships, pods, ports, bindings and chassis, plus ports with no pod and bindings with no port |
| `--verbose` | Debug logging |

How a file is read: lines that are blank or start with `//` are dropped, and a
statement ends at a line ending with `;`. Lines are joined with spaces, so a
string literal must not depend on a line break. Statements that start with
`MATCH` or `MERGE` are treated as relationship statements and run after all
others, because they match nodes from every extractor.

Unless `--skip-auto-indexes` is given, the loader first creates its own indexes
(on pod and service namespace and name, namespace name, and the uuid or name of
the main OVN tables). Neo4j 5 cannot then add a uniqueness constraint on the
same property, which is why the schema file is loaded with
`--skip-auto-indexes` and before any data.

A failed statement is logged and counted; the load continues, and the command
exits 1 at the end if any statement failed. Loading the same must-gather twice
without `--clear-first` fails this way on the uniqueness constraints.

## Problems

| Message | Cause |
|---|---|
| `Path does not exist` / `Path is not a directory` | `--input` is wrong, or is an archive that is not unpacked yet |
| `Must-gather data found in nested directory` | Rerun with the path it prints |
| `Failed to connect to Neo4j` | Neo4j is not running or not published on the URL; see [../TROUBLESHOOTING_GUIDE.md](../TROUBLESHOOTING_GUIDE.md) |
| `--neo4j-password is required unless --dry-run is given` | Pass the password; the loader does not read `NEO4J_PASSWORD` |
| `No module named 'neo4j'` (inside `Failed to connect`), `'tqdm'` or `'yaml'` | `pip install -r docs/ontology/requirements.txt` |
