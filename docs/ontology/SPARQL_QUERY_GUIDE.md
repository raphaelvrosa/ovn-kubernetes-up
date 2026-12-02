# Querying the ontology with SPARQL

`docs/ontology/schema/merged/ovnk-merged.ttl` is one RDF graph of the
controllers, CRDs, OVN tables, OVN topology roles and traffic flows of
OVN-Kubernetes. [schema/README.md](schema/README.md) explains how it is built;
this page explains how to query it.

Install the Python packages once:

```bash
pip install -r docs/ontology/requirements.txt
```

## query_ontology.py

`scripts/query_ontology.py` loads the merged file and runs a named example or
an ad hoc query. It reads the merged file by its absolute path, so it works from
any directory.

```bash
python3 docs/ontology/scripts/query_ontology.py --list                  # named examples, by category
python3 docs/ontology/scripts/query_ontology.py --example crds          # run one
python3 docs/ontology/scripts/query_ontology.py --example crds --format markdown
python3 docs/ontology/scripts/query_ontology.py --query 'SELECT ?kind WHERE { ?crd a ovnk:CRD ; ovnk:kind ?kind }'
```

| Option | Meaning |
|---|---|
| `--list` | Print the named examples (defined in `scripts/ontology_queries.py`) |
| `--example NAME` | Run a named example |
| `--query SPARQL` | Run an ad hoc query |
| `--format` | `table` (default), `json`, `csv` or `markdown` |
| `--ontology FILE` | Query another Turtle file instead of the merged one |

`--list`, `--example` and `--query` are mutually exclusive and one is required.
Every query, named or ad hoc, gets these prefixes put in front of it, so the
queries below leave them out:

```text
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX ctrl: <http://ovn-kubernetes.io/ontology/controller#>
PREFIX crd:  <http://ovn-kubernetes.io/ontology/crd#>
PREFIX ovn:  <http://ovn-kubernetes.io/ontology/ovn#>
PREFIX flow: <http://ovn-kubernetes.io/ontology/flow#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
```

If the merged file is missing, the script says so; build it with
`make -C docs/ontology ontology`.

## What is in the graph

Every class and property is in the `ovnk:` namespace and declared in
`schema/core.ttl` or a generated file. Individuals use the other prefixes.

| Subject | Typed as | Useful properties |
|---|---|---|
| Controllers (`ctrl:`) | `ovnk:Controller` and one of `ovnk:ClusterController`, `ovnk:ZoneController`, `ovnk:NodeController`, `ovnk:IdentityController` | `rdfs:label`, `ovnk:runsIn`, `ovnk:watches`, `ovnk:creates`, `ovnk:modifies`, `ovnk:deletes`, `ovnk:manages`, `ovnk:dependsOn`, `ovnk:registersWith`, `ovnk:notifies`, `ovnk:sourceFile`, `ovnk:goSymbol`, `ovnk:hasUnitTest`, `ovnk:hasE2EFeature`, `ovnk:hasDocumentation` |
| CRDs (`crd:`) | `ovnk:CRD` | `ovnk:kind`, `ovnk:apiGroup`, `ovnk:apiVersion`, `ovnk:scope`, `ovnk:plural`, `ovnk:hasField`, `ovnk:goPackage`, `ovnk:hasDocumentation` |
| OVN table classes (`ovnk:ACL`, `ovnk:LogicalSwitchPort`, ...) | `rdfs:subClassOf ovnk:NBDBResource` or `ovnk:SBDBResource` | `ovnk:ovsdbDatabase`, `ovnk:ovsdbTable`, `ovnk:hasColumn`, `ovnk:neo4jLabel` |
| OVN topology roles (`ovn:`) | an OVN table class | `ovnk:namePattern`, `ovnk:attachedTo`, `ovnk:connectedTo`, `ovnk:sourceFile` |
| Traffic flows (`flow:`) | a subclass of `ovnk:TrafficFlow` | `ovnk:hasSource`, `ovnk:hasDestination`, `ovnk:flowsThrough`, `ovnk:involves`, `ovnk:hasTrafficFlowDocumentation` |
| Kubernetes kinds (`ovnk:Pod`, `ovnk:EgressIP`, ...) | `rdfs:subClassOf ovnk:KubernetesResource` | `ovnk:definedByCRD`, `ovnk:neo4jLabel` |

`ovnk:watches`, `ovnk:creates` and the other write relations point at classes
(`ovnk:Pod`, `ovnk:ACL`), not at individuals.

## Examples

Each query below was run against the merged file and returns rows.

Controllers per kind:

```sparql
SELECT ?type (COUNT(?controller) AS ?count)
WHERE {
    VALUES ?type { ovnk:ClusterController ovnk:ZoneController ovnk:NodeController ovnk:IdentityController }
    ?controller a ?type .
}
GROUP BY ?type
ORDER BY DESC(?count)
```

Controllers whose label mentions egress:

```sparql
SELECT ?controller ?label
WHERE {
    ?controller a ovnk:Controller ; rdfs:label ?label .
    FILTER REGEX(?label, "egress", "i")
}
ORDER BY ?label
```

Controllers that watch Pods, with the process they run in:

```sparql
SELECT ?controller ?process
WHERE {
    ?controller ovnk:watches ovnk:Pod ; ovnk:runsIn ?p .
    ?p rdfs:label ?process .
}
ORDER BY ?process ?controller
```

Who writes ACLs, and how:

```sparql
SELECT ?controller ?operation
WHERE {
    VALUES ?operation { ovnk:creates ovnk:modifies ovnk:deletes ovnk:manages }
    ?controller ?operation ovnk:ACL .
}
ORDER BY ?controller ?operation
```

Columns of the Logical_Switch_Port table, from the libovsdb models:

```sparql
SELECT ?column
WHERE { ovnk:LogicalSwitchPort ovnk:hasColumn ?column . }
ORDER BY ?column
```

Logical router roles and the names ovn-kubernetes gives them:

```sparql
SELECT ?role ?pattern
WHERE { ?role a ovnk:LogicalRouter ; ovnk:namePattern ?pattern . }
ORDER BY ?role
```

Ports connected to each other in the OVN topology:

```sparql
SELECT ?a ?b
WHERE { ?a ovnk:connectedTo ?b . }
ORDER BY ?a
```

Traffic flows that pass through the cluster router, with their documentation page:

```sparql
SELECT ?flow ?page
WHERE {
    ?flow ovnk:flowsThrough ovn:ClusterRouter ;
          ovnk:hasTrafficFlowDocumentation ?page .
}
ORDER BY ?flow
```

Controllers with an E2E feature label for which the ontology records no unit test file:

```sparql
SELECT ?controller ?label
WHERE {
    ?controller a ovnk:Controller ; rdfs:label ?label ; ovnk:hasE2EFeature ?feature .
    FILTER NOT EXISTS { ?controller ovnk:hasUnitTest ?test }
}
GROUP BY ?controller ?label
ORDER BY ?label
```

Kubernetes kinds defined by a CRD, with the CRD's API reference page:

```sparql
SELECT ?kind ?crd ?page
WHERE {
    ?kind ovnk:definedByCRD ?crd .
    OPTIONAL { ?crd ovnk:hasDocumentation ?page }
}
ORDER BY ?kind
```

Neo4j relationship type behind each ontology property (see
[runtime-kg/QUERY_WRITING_GUIDE.md](runtime-kg/QUERY_WRITING_GUIDE.md)):

```sparql
SELECT ?property ?relationship
WHERE { ?property ovnk:neo4jRelationship ?relationship . }
ORDER BY ?relationship
```

## From Python

```python
from rdflib import Graph

g = Graph().parse("docs/ontology/schema/merged/ovnk-merged.ttl", format="turtle")
query = """
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?controller ?label WHERE { ?controller a ovnk:ClusterController ; rdfs:label ?label . }
"""
for row in g.query(query):
    print(row.label, row.controller)
```

Outside `query_ontology.py` the prefixes are not added for you.

## When a query returns nothing

- Check the term exists: `--query 'SELECT ?p ?o WHERE { ovnk:Pod ?p ?o }'`
  lists everything said about a class. A term that `make -C docs/ontology check`
  does not know is not in the graph.
- Controllers live in `ctrl:` (`.../ontology/controller#`), OVN roles in `ovn:`;
  `ovnk:` is only for classes and properties.
- Write relations point at classes: `?c ovnk:creates ovnk:ACL`, not at an ACL role.

## Other queries in this directory

- `examples/common-queries.sparql` holds the named examples as one file to read;
  no script or test reads it, so `scripts/ontology_queries.py` is the source.
