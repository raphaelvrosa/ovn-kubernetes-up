# Running the runtime graph and debugging with it

How to bring up Neo4j, check that a must-gather loaded correctly, and use the
graph to look at one pod, service or policy. The pipeline itself is described in
[README.md](README.md); the example output below comes from the KIND sample in
[samples/kind](samples/kind/README.md).

## Setup

- **Cluster**: a KIND cluster built with `contrib/kind.sh`; its kubeconfig is
  `~/ovn.conf`. Use `kubectl`. In this deployment every node runs its own OVN
  Northbound and Southbound databases (interconnect, one zone per node) inside
  its `ovnkube-node` pod; the control-plane pod `ovnkube-control-plane` runs
  only `ovnkube-cluster-manager`.
- **Must-gather**: `collector/collect_must_gather.py --kubeconfig ~/ovn.conf --output DIR`.
  It writes the Kubernetes objects and, for every node, the `ovn-nbctl list` and
  `ovn-sbctl list` dumps under `DIR/network_logs/ovn-kubernetes/<node>/`.
  `DIR` must not exist yet.
- **Neo4j**: a Neo4j 5 container, started as in
  [samples/kind/README.md](samples/kind/README.md#load-into-neo4j). It listens
  on `bolt://localhost:7687` (the default `--neo4j-url` of every script) and
  serves Neo4j Browser on `http://localhost:7474`.
- **Python**: `pip install -r docs/ontology/requirements.txt`.

Password handling differs per script: `load_to_neo4j.py`, `parse_must_gather.py`
and `queries/validation/runner.py` take `--neo4j-password`;
`queries/run_debug_query.py` also reads `NEO4J_PASSWORD`; `make -C docs/ontology test-neo4j`
reads only `NEO4J_PASSWORD`.

## Loading again

The extractors write `CREATE` statements and the schema has uniqueness
constraints (for example one `Pod` per namespace and name, one `LogicalSwitch`
per `uuid`), so loading a second must-gather on top of the first fails with
constraint errors and `load_to_neo4j.py` exits 1. Start from an empty database:

```bash
python3 loader/load_to_neo4j.py --input graph.cql --clear-first --neo4j-password <pw>
```

`--clear-first` asks for `yes` and then deletes every node and relationship;
constraints and indexes stay. Load `schema/neo4j_schema.cql` with
`--skip-auto-indexes` before the data, as the README shows: Neo4j 5 cannot add a
uniqueness constraint on a property that already has a plain index, and the
loader creates such indexes unless told not to.

`make -C docs/ontology test-neo4j` also clears the database it points at.

## Checking a load

`load_to_neo4j.py --validate` prints node, relationship, pod, port, binding and
chassis counts after loading. To see every label and relationship type:

```cypher
MATCH (n) RETURN labels(n)[0] AS label, count(*) AS count ORDER BY count DESC
```

```cypher
MATCH ()-[r]->() RETURN type(r) AS relationship, count(*) AS count ORDER BY count DESC
```

Compare the result with the relationship list in
[QUERY_WRITING_GUIDE.md](QUERY_WRITING_GUIDE.md#relationships). Some types
form only when the cluster has the objects behind them; on the KIND sample
router-port-to-router-port `CONNECTED_TO` is absent.

If a must-gather loads but whole layers are missing, run
`parse_must_gather.py --verbose`: it logs how many files each extractor found
and how many objects it extracted. OVN rows are read from files named
`ovn-nbctl-list-<table>.txt` and `ovn-sbctl-list-<table>.txt`. A row's `zone`
is the `<node>` directory of `network_logs/ovn-kubernetes/<node>/` it was read
from, and is empty for a file anywhere else. `BINDS` (PortBinding to
LogicalSwitchPort) and `BINDS_TO` (MACBinding to PortBinding) only link rows of
the same zone.

## Looking at one pod

From the pod to its port, switch, port binding and chassis:

```cypher
MATCH (p:Pod {namespace: 'demo', name: 'web-a'})
OPTIONAL MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
OPTIONAL MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)
OPTIONAL MATCH (pb:PortBinding)-[:BINDS]->(lsp)
OPTIONAL MATCH (pb)-[:ON_CHASSIS]->(ch:Chassis)
RETURN p.nodeName, p.podIP, lsp.name, lsp.zone, ls.name, pb.zone, ch.hostname
```

On the sample this returns `ovn-worker`, `10.244.1.3`, `demo_web-a`, and zone,
switch, binding zone and chassis host all `ovn-worker`. A null column shows
which link is missing:

| Null from | Meaning | Look at |
|---|---|---|
| `lsp.name` | No port named `<namespace>_<pod>` (or `..._<namespace>_<pod>` on a UDN) with `pod=` in its `external_ids` | `ovnkube-controller` container of the node's `ovnkube-node` pod |
| `ls.name` | The port is not in any switch's `ports` | the node's Northbound database (`nb-ovsdb` container) |
| `pb.zone` | No `Port_Binding` with that `logical_port` in the same zone | `ovn-northd` container of the node's `ovnkube-node` pod |
| `ch.hostname` | The binding's `chassis` UUID is empty or not in the zone's Chassis table | `ovn-controller` container on that node |

The same checks over the whole graph; each returns no rows on the healthy sample:

```cypher
// Pods on the pod network without a port
MATCH (p:Pod)
WHERE p.hostNetwork = false AND NOT (p)-[:MAPPED_TO]->(:LogicalSwitchPort)
RETURN p.namespace, p.name, p.nodeName, p.phase
```

```cypher
// Pod ports without a port binding in their zone
MATCH (p:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
WHERE NOT (:PortBinding)-[:BINDS]->(lsp)
RETURN p.namespace, p.name, lsp.name, lsp.zone
```

```cypher
// Port bindings whose chassis is not in the graph
MATCH (pb:PortBinding)
WHERE pb.chassis <> '' AND NOT (pb)-[:ON_CHASSIS]->(:Chassis)
RETURN pb.logical_port, pb.zone, pb.chassis
```

`queries/validation/runner.py` runs these kinds of checks, and others, as
configured in `queries/validation/config/validation-config.json`.

## Services and policies

A Service links to its load balancers (`HAS_LOAD_BALANCER`, one per zone), and
each pod port that backs one links to it (`BACKEND_FOR`). A NetworkPolicy links
to the pods it selects (`SELECTS`) and to the ACLs built for it (`GENERATES`).

```cypher
// Service demo/web: VIPs and backend pods per zone
MATCH (s:Service {namespace: 'demo', name: 'web'})-[:HAS_LOAD_BALANCER]->(lb:LoadBalancer)
OPTIONAL MATCH (lb)<-[:BACKEND_FOR]-(:LogicalSwitchPort)<-[:MAPPED_TO]-(p:Pod)
RETURN lb.zone, lb.vips, collect(p.name) AS pods
```

```cypher
// NetworkPolicy demo/allow-web: selected pods and the ACLs in each zone
MATCH (np:NetworkPolicy {namespace: 'demo', name: 'allow-web'})-[:GENERATES]->(acl:ACL)
OPTIONAL MATCH (np)-[:SELECTS]->(p:Pod)
RETURN acl.zone, acl.direction, acl.priority, acl.match, acl.action, collect(p.name) AS pods
```

```cypher
// Pods selected by a policy whose port is in none of the policy's port groups
// (no rows on the healthy sample)
MATCH (np:NetworkPolicy)-[:SELECTS]->(p:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
WHERE NOT EXISTS {
    MATCH (lsp)-[:MEMBER_OF]->(pg:PortGroup)
    WHERE pg.owner_type = 'NetworkPolicy' AND pg.owner_name = np.namespace + ':' + np.name
}
RETURN np.namespace, np.name, p.name, lsp.zone
```

```cypher
// Switches of each primary UDN, per zone
MATCH (ls:LogicalSwitch)-[:BELONGS_TO_UDN]->(nad:NetworkAttachmentDefinition)
RETURN nad.namespace, nad.name, ls.zone, collect(ls.name) AS switches
```

Labels and selectors are stored as JSON strings, so match them with
`CONTAINS` (`p.labels CONTAINS '"app": "web"'`), not as maps.

Every zone holds its own copy of cluster-wide rows (load balancers, port
groups, ACLs), so expect one result per node.

## Comparing with the cluster

The graph is a snapshot. To compare a row with the live database, run the
same `list` command the collector ran, in the node's `ovnkube-node` pod:

```bash
kubectl --kubeconfig ~/ovn.conf -n ovn-kubernetes get pods -l app=ovnkube-node -o wide
kubectl --kubeconfig ~/ovn.conf -n ovn-kubernetes exec <ovnkube-node pod> -c nb-ovsdb -- \
    ovn-nbctl list Logical_Switch_Port
kubectl --kubeconfig ~/ovn.conf -n ovn-kubernetes exec <ovnkube-node pod> -c nb-ovsdb -- \
    ovn-sbctl list Port_Binding
```

## Connection problems

- `Failed to connect to Neo4j`: the container is not running or not published
  on 7687; check `docker ps`.
- Authentication errors: use the password given in `NEO4J_AUTH` when the
  container was created.
- `--neo4j-password is required unless --dry-run is given`: `load_to_neo4j.py`
  does not read `NEO4J_PASSWORD`.
