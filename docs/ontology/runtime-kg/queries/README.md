# Debugging queries

`debug_queries.py` holds seven parameterised Cypher queries about one pod,
service, policy, EgressIP or port group; `run_debug_query.py` runs one of them
against Neo4j and prints the rows. The validation checks are separate, in
[validation/](validation/README.md).

```bash
cd docs/ontology/runtime-kg
python3 queries/run_debug_query.py list
export NEO4J_PASSWORD=<pw>          # or pass --neo4j-password
python3 queries/run_debug_query.py connectivity --pod1 demo/web-a --pod2 demo/web-b
python3 queries/run_debug_query.py connectivity --pod1 demo/web-a --pod2 demo/web-b --format json
```

Options: `--neo4j-url` (default `bolt://localhost:7687`), `--neo4j-user`
(default `neo4j`), `--neo4j-password` (or `NEO4J_PASSWORD`), `--format`
`table` (default), `json` or `csv`.

## Queries

Each query follows only the relationships listed in
[../QUERY_WRITING_GUIDE.md](../QUERY_WRITING_GUIDE.md). In interconnect mode
every node is its own zone: a pod's port, its node switch and the cluster
router it reaches carry the node's `zone`, and cluster-wide rows (load
balancers, load balancer groups, port groups, ACLs) repeat in every zone.
`tests_neo4j/test_debug_queries_neo4j.py` checks each query's rows on the KIND
sample.

| Command | Arguments | Returns |
|---|---|---|
| `connectivity` | `--pod1 NS/NAME --pod2 NS/NAME` | One row per pair of pod ports: port, IPs, node switch, the router port its router-type switch port is `CONNECTED_TO`, and the router, for both pods. Across zones it adds the transit switch, the destination node's transit port, and the remote port of that name in the source zone (null when missing). A pod on a primary UDN has a port on the default network too, so it gives two rows |
| `missing-acls` | `--namespace --pod` | Per pod port: the port groups it is `MEMBER_OF` and their ACLs (`HAS_ACL`), the NetworkPolicies that `SELECTS` the pod, and those whose port group lacks the port |
| `nat-rules` | `--namespace --pod` | NAT rows in any zone whose `logical_ip` or `external_ip` is one of the pod's port IPs, with the router that `HAS_NAT` them (an EgressIP SNAT is on the egress node's gateway router). Subnet-wide SNATs are not matched, so a pod without pod-specific NAT gives no rows |
| `service-endpoints` | `--namespace --service` | One row per load balancer of the Service (one per zone): VIPs, backend pods through `BACKEND_FOR`, backend IPs no pod port holds, and the switches and routers that hold it, in their `load_balancer` column (`Label:name`) or through a Load_Balancer_Group (`Label:name via <group>`) |
| `network-policy` | `--namespace --policy` | The pods the policy `SELECTS`, each port with whether it is in the policy's port group, and the ACLs it `GENERATES` in each zone |
| `egress-ip` | `--namespace` | Per EgressIP that `SELECTS` pods of the namespace: its addresses, the node each is `ASSIGNED_TO`, and each selected pod with its EgressIP SNAT rows and their router (an empty list means none was found) |
| `port-group` | `--port-group NAME` | One row per zone: owner, member ports with their pod (null for ports such as `k8s-<node>`), and the number of ACLs |

Port group names are generated hashes; `missing-acls` lists the ones a pod is
in, or find one with
`MATCH (pg:PortGroup) RETURN pg.name, pg.owner_type, pg.owner_name`.

There is no namespace-to-namespace router path query: in OVN-Kubernetes the
path depends on the nodes and networks of the two pods, which `connectivity`
shows.

## From Python

Each `DebugQueries` method returns a dict with `name`, `description`, `query`
and `params`:

```python
import sys
sys.path.insert(0, "docs/ontology/runtime-kg/queries")
from debug_queries import DebugQueries
from neo4j import GraphDatabase

q = DebugQueries.pod_connectivity_path("demo", "web-a", "demo", "web-b")
with GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "<pw>")) as driver:
    with driver.session() as session:
        for record in session.run(q["query"], q["params"]):
            print(record.data())
```

A new query is a static method returning the same dict, added to
`list_queries()` and `get_query_description()`, a sub-command in
`run_debug_query.py`, a test in `tests/test_debug_queries.py`, and a test of its rows on the
KIND sample in `tests_neo4j/test_debug_queries_neo4j.py`.

## Read-only Cypher

`run_cypher_readonly.py` runs one arbitrary Cypher query and prints its rows as
JSON. It opens a READ session and a read transaction, so Neo4j refuses any
statement that writes; use it to give a person or a tool (such as an LLM) query
access without write access:

```bash
NEO4J_PASSWORD=<pw> python3 queries/run_cypher_readonly.py \
    "MATCH (p:Pod {namespace: 'demo'}) RETURN p.name, p.nodeName"
```

`tests_neo4j/test_run_cypher_readonly.py` checks that reads return rows and
writes are refused.
