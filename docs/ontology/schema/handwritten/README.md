# Hand-written ontology files

| File | Content |
|---|---|
| `ovn-topology.ttl` | OVN topology roles (`ovn:`), typed by the generated OVN table classes |
| `traffic-flow.ttl` | Traffic flows (`flow:`) and the roles and controllers along them |
| `controller-relations.ttl` | `watches`, `creates`, `modifies`, `deletes`, `manages`, `dependsOn`, `registersWith` and `notifies` relations, each confirmed in the Go code |
| `neo4j-labels.ttl` | `ovnk:neo4jLabel` of each OVN table class the must-gather extractors write to Neo4j |

These files use terms but do not declare them: every `ovnk:` class and property
lives in `../core.ttl` or a generated file. Every `ctrl:`, `crd:`, `ovn:` and
`flow:` individual they refer to must be defined somewhere in the schema.

After editing, run `make -C docs/ontology ontology check` from the repository root.
