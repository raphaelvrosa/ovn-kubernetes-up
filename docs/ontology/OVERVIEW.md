# Documentation, ontology and runtime graph: an overview

This page explains, for an engineer new to it, what the documentation,
ontology and knowledge graph work in this repository is, how its parts fit,
and where it stands. Detailed status and decisions are in
[docs/planning/STATUS.md](../planning/STATUS.md); this page is the map.

## The problem

Debugging OVN-Kubernetes means connecting three worlds:

1. **Kubernetes objects**: pods, Services, NetworkPolicies, EgressIPs,
   UserDefinedNetworks, RouteAdvertisements and the other CRDs.
2. **OVN state**: rows in the OVN Northbound and Southbound databases (logical
   switches, routers, ACLs, NAT, router policies, port bindings, ...). In
   interconnect mode every node is its own zone with its own databases.
3. **The code**: more than fifty controllers in `go-controller/` that read the
   first and write the second.

A symptom ("this pod's traffic does not leave with its EgressIP") is explained
by a missing or wrong OVN row, written (or not) by one controller, because of
some Kubernetes object. Finding that chain by hand means reading YAML, dumps
of OVN tables from every node, and Go code. The work described here makes the
chain explicit and checkable.

## The pieces

```
  go-controller/ (code)          docs/ (pages)               a cluster
        |                             |                          |
        | generators, checks          | validators               | collector or must-gather
        v                             v                          v
  ontology (RDF)  <-- controller registry + pages      must-gather directory
  "what exists and who                                           |
   writes what"                                                  | extractors
        |                                                        v
        +-------- controllers, owner types ------------>  runtime graph (Neo4j)
                                                         "what this cluster has"
                                                                 |
                                                   validation checks, debug queries
```

### 1. Documentation checked against the code

Controller pages (`docs/controllers/`), CRD pages
(`docs/api-reference/crds/`), architecture and traffic-flow pages are kept
true by scripts in `docs/scripts/`:

- `validate-code-references.py` checks that every Go path, function and type a
  page cites exists.
- `validate-api-examples.py` validates every `k8s.ovn.org` object in the pages
  and in `docs/examples/` against the CRD schemas.
- `docs/controllers/controllers.yaml` is the **controller registry**: one entry
  per controller with the Go file and type that anchor it.
  `generate-controller-index.py` fails if the code has a controller the
  registry does not account for, and writes `docs/controllers/index.md`.
- `check-feature-coverage.py` fails if a feature of the `AGENTS.md` table or a
  CRD kind has no page.

### 2. The ontology: what exists and who writes what

The ontology (`docs/ontology/schema/`, in RDF/Turtle) is a model of
OVN-Kubernetes itself, not of one cluster. Most of it is generated from the
code, so it cannot drift silently:

| Part | Source | Holds |
|---|---|---|
| `generated/controllers.ttl` | the controller registry | 56 controllers, their Go types, docs pages, tests |
| `generated/crds.ttl` | `helm/ovn-kubernetes/crds`, `go-controller/pkg/crd` | 13 CRDs and their fields |
| `generated/ovn-nbdb.ttl`, `ovn-sbdb.ttl` | `go-controller/pkg/nbdb`, `pkg/sbdb` | every OVN table as a class |
| `handwritten/controller-relations.ttl` | read from the code, with a source comment per entry | what each controller watches, which OVN tables it writes, and which OVN **owner types** it writes |
| `handwritten/traffic-flow.ttl`, `ovn-topology.ttl` | written by hand | 22 traffic flows, OVN topology roles |
| `core.ttl` | written by hand | the classes and properties everything uses |

`make -C docs/ontology ontology` regenerates and merges it into
`schema/merged/ovnk-merged.ttl`; `make -C docs/ontology check` fails when a
generated file is out of date, a term is undeclared, a path does not exist, or
an **owner type** that the code declares (in
`go-controller/pkg/libovsdb/ops/db_object_types.go`) has no controller. The
last check is what keeps the link from OVN rows to controllers honest: every
row OVN-Kubernetes writes carries `k8s.ovn.org/owner-type` in its external
IDs, and the ontology records which controllers write each one.

Query it with SPARQL: `python3 docs/ontology/scripts/query_ontology.py`; see
[SPARQL_QUERY_GUIDE.md](SPARQL_QUERY_GUIDE.md).

### 3. The runtime graph: what one cluster has

`docs/ontology/runtime-kg/` turns the state of one cluster into a Neo4j graph:

1. **Collect.** `collector/collect_must_gather.py` reads a live cluster with
   `kubectl` into a must-gather directory: Kubernetes and frr-k8s objects (no
   secrets or config maps) and, from every node, dumps of 13 Northbound and 5
   Southbound OVN tables. An existing must-gather in the same layout works too.
2. **Extract.** `loader/parse_must_gather.py` runs the extractors under
   `extractors/`. Each turns objects and table rows into Cypher statements:
   nodes (`Pod`, `LogicalSwitchPort`, `LogicalRouterPolicy`,
   `RouteAdvertisements`, ...) and relationships between them (`MAPPED_TO`
   from a pod to its port, `HAS_POLICY` from a router to its policies, ...).
   OVN rows carry their `zone`, and links between rows stay inside one zone.
   The controllers of the ontology become `Controller` nodes, and every OVN
   row is linked to the controllers that write its owner type (`MANAGED_BY`).
3. **Load.** `loader/load_to_neo4j.py` loads the schema and the statements
   into Neo4j.
4. **Check and ask.** `queries/validation/runner.py` runs 24 validation checks
   (orphaned ports, NB/SB drift, EgressIP reroute policies, route
   advertisements, BGP sessions, EVPN VTEPs, rows no known controller owns,
   ...) and prints each violation with remediation steps.
   `queries/run_debug_query.py` answers 7 common questions (the path between
   two pods, the ACLs of a pod, the NAT of a pod, a Service's endpoints, ...).
   `queries/run_cypher_readonly.py` runs any query without write access.

Only ovn-kubernetes state is collected: the Kubernetes API and the OVN
databases. The node dataplane (`ip`, `nft`, `vtysh`, OVS flows) is not.

## A worked example

EgressIP `demo-egress` selects pods `demo/web-a` (on node `ovn-worker`) and
`demo/web-b` (on `ovn-worker2`), and is assigned to `ovn-worker2`. Users say
web-a's traffic leaves with the node address instead of the EgressIP.

1. **The check.** `egress_ip_reroute_validation` looks, for every pod an
   assigned EgressIP selects, for a priority-100 `LogicalRouterPolicy` with
   owner type `EgressIP` and name `demo-egress_demo/web-a` in the pod's zone.
   It reports: *Pod demo/web-a selected by EgressIP 'demo-egress' has no
   reroute policy in zone 'ovn-worker'*, with the `ovn-nbctl` command to
   confirm it on the node.
2. **The graph.** One query shows what exists:

   ```cypher
   MATCH (lr:LogicalRouter)-[:HAS_POLICY]->(p:LogicalRouterPolicy {owner_type: 'EgressIP', priority: 100})
   RETURN p.zone, lr.name, p.owner_name, p.nexthops
   ```

   web-b has its policy on `ovn_cluster_router` in zone `ovn-worker2`; web-a
   has none in `ovn-worker`. The SNAT for web-a on `GR_ovn-worker2` exists, so
   only the step that sends web-a's traffic to the egress node is missing.
3. **The owner.** Following `MANAGED_BY` from web-b's policy, or asking the
   ontology which controller writes owner type `EgressIP`, gives
   `ctrl:egressip-zone-controller`: Go type `EgressIPController` in
   `go-controller/pkg/ovn/egressip.go`, documented in
   [controllers/ovn-controller/egressip-zone-controller.md](../controllers/ovn-controller/egressip-zone-controller.md),
   tested in `go-controller/pkg/ovn/egressip_test.go`. That is where to look
   next, and its page explains when it creates the policy.

`tests_neo4j/test_validation_fixtures.py` plants exactly this defect (and one
for each other check) in the committed KIND sample and checks that it is found.

## Where it stands

Done (branch `docs/ontology-import`, one commit per phase):

- **Pages checked against the code**: 0 code reference errors in the four
  validated trees (`architecture/`, `traffic-flows/`, `api-reference/crds/`,
  `controllers/`) and 0 invalid API examples; 47 controller pages and 13 CRD
  pages; the controller index and feature coverage are generated and checked.
  Pages outside those trees (planning history, templates, OKEPs) are not
  validated.
- **One ontology** rebuilt from the code, with a drift check.
- **Runtime graph** from a must-gather or a live cluster, tested on a committed
  must-gather of a three-node KIND cluster
  (`runtime-kg/samples/kind/must-gather`, 1.6 MB) with EgressIPs, a user
  defined network, a BGP-advertised network and an EVPN network.
- **Tests**: `make -C docs/ontology test` (unit tests) and `test-neo4j` (the
  sample loaded into a real Neo4j: every check passes on the healthy sample and
  finds its planted defect).

Decided against, or deferred:

- **An LLM on top of the graph: no-go for now.** An experiment
  ([R4_LLM_SPIKE.md](../planning/R4_LLM_SPIKE.md)) gave the same model 20
  troubleshooting questions on a cluster with five planted faults, once with
  the raw must-gather and once with the graph. Both scored 40 of 40; the graph
  only made answers cheaper. On a cluster this small the graph's value is the
  checks, which need no LLM.
- **Node dataplane dumps**: later.
- **Live streaming** (updating the graph from watches instead of reloading a
  snapshot): later. The extractors write each snapshot into an empty graph.
- **CI**: a future goal; the checks run locally.

Known limits:

- `MANAGED_BY` is as precise as the owner type: when two controllers write the
  same owner type, a row links to both.
- The feature checks see the control plane only: for example, they find a
  missing reroute policy, not a missing address on the egress node's
  interface.
- SB logical flows are collected only on request (`--logical-flows`), because
  they are large.
- The KIND sample is small; nothing has been measured on a production-size
  must-gather.

## Try it

- Build a KIND cluster, run Neo4j and regenerate or load the sample:
  [runtime-kg/samples/kind/README.md](runtime-kg/samples/kind/README.md).
- Collect, load and check a cluster:
  [RUNTIME_KG_USER_GUIDE.md](RUNTIME_KG_USER_GUIDE.md).
- Write queries: [runtime-kg/QUERY_WRITING_GUIDE.md](runtime-kg/QUERY_WRITING_GUIDE.md).
- The checks: [runtime-kg/queries/validation/README.md](runtime-kg/queries/validation/README.md).
- The ontology layout: [schema/README.md](schema/README.md).
- Why it is built this way: [design/ADR-ONTOLOGY-001.md](design/ADR-ONTOLOGY-001.md)
  (written before the rebuild; its status note says what changed).
