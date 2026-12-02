# OVN Southbound extractor

`extract_ovn_sbdb.py` reads `ovn-sbctl list <table>` dumps from a must-gather
and writes one Neo4j node per row. Shared parsing is in `ovn_dump.py`; the link
statements are `SBDB_CROSS_REFERENCES` in `ovn_cross_references.py`.

```bash
cd docs/ontology/runtime-kg
python3 extractors/extract_ovn_sbdb.py --input /path/to/must-gather --output sbdb.cql
```

## Input

`collector/collect_must_gather.py` writes one file per table and node:

```
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-chassis.txt
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-encap.txt
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-datapath-binding.txt
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-port-binding.txt
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-mac-binding.txt
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-logical-flow.txt       (with --logical-flows)
network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-logical-dp-group.txt   (with --logical-flows)
```

Logical flows are large (about 1,600 rows and 800 KB per zone on a small KIND
cluster), so the collector dumps Logical_Flow and Logical_DP_Group only with
`--logical-flows`. Without the Logical_Flow dump the extractor writes no
`LogicalFlow` nodes; the KIND sample has none.

In interconnect mode every node has its own Southbound database, so the same
logical port or chassis appears in several zones under different UUIDs. Each
row gets `zone` = `<node>`, taken from the directory; a file found anywhere
else (the extractor globs `**/ovn-sbctl-list-<table>.txt`) gets `zone = ''`.
A UUID seen twice is written once.

The parser reads records separated by blank lines, one `column : value` per
line. Quoted strings are unquoted, `[]` becomes empty and `[a, b]` a list; maps
(`{k=v}`) stay as their text.

## Nodes

| Table | Label | Properties |
|---|---|---|
| Chassis | `Chassis` | `uuid`, `zone`, `name`, `hostname`, `encaps`, `other_config`, `external_ids` |
| Encap | `Encap` | `uuid`, `zone`, `chassis_name`, `type`, `ip` (the tunnel endpoint of the chassis) |
| Datapath_Binding | `DatapathBinding` | `uuid`, `zone`, `tunnel_key` (integer), `external_ids`, `load_balancers` |
| Port_Binding | `PortBinding` | `uuid`, `zone`, `logical_port`, `chassis`, `datapath`, `type`, `tunnel_key` (integer), `mac`, `external_ids`, `options` |
| MAC_Binding | `MACBinding` | `uuid`, `zone`, `logical_port`, `mac`, `ip`, `datapath` |
| Logical_Flow | `LogicalFlow` | `uuid`, `zone`, `pipeline`, `table_id` (integer), `priority` (integer), `stage_name`, `source`, `match`, `actions`, `logical_dp_group`, `datapaths` (list) |

`PortBinding.chassis`, `PortBinding.datapath` and `MACBinding.datapath` are the
UUID of the referenced row, or `''` when the column is empty.
`LogicalFlow.stage_name` and `source` are the `stage-name` and `source`
external IDs. `LogicalFlow.datapaths` is the flow's `logical_datapath`, or,
when that is empty, the `datapaths` of the Logical_DP_Group in its
`logical_dp_group` column, read from the same zone. A zone's Chassis
table also lists the other nodes' chassis (`other_config` has
`is-remote="true"`), so `Chassis.hostname` repeats across zones.

## Links

| Relationship | Rule |
|---|---|
| `(:PortBinding)-[:BINDS]->(:LogicalSwitchPort)` | `logical_port` equals the port `name`, same `zone` |
| `(:PortBinding)-[:ON_CHASSIS]->(:Chassis)` | `chassis` equals the Chassis `uuid` |
| `(:PortBinding)-[:HAS_DATAPATH]->(:DatapathBinding)` | `datapath` equals the DatapathBinding `uuid` |
| `(:MACBinding)-[:BINDS_TO]->(:PortBinding)` | same `logical_port`, same `zone` |
| `(:MACBinding)-[:IN_DATAPATH]->(:DatapathBinding)` | `datapath` equals the DatapathBinding `uuid` |
| `(:LogicalFlow)-[:IN_DATAPATH]->(:DatapathBinding)` | `datapaths` has the DatapathBinding `uuid`, same `zone` |
| `(:DatapathBinding)-[:BINDS]->(:LogicalSwitch)` | the datapath's `external_ids` mention `logical-switch` and contain the switch `uuid` |
| `(:DatapathBinding)-[:BINDS]->(:LogicalRouter)` | the same with `logical-router` |
| `(:Chassis)-[:RUNS_ON]->(:Node)` | `hostname` equals the Node `name` |
| `(:Chassis)-[:HAS_ENCAP]->(:Encap)` | `chassis_name` equals the Chassis `name`, same zone |

`BINDS` only reaches logical switch ports. Bindings of logical router ports
(`rtos-*`, `rtoj-*`, `rtoe-*`) and the `cr-*` chassis-redirect bindings have
no `BINDS`; on the KIND sample these are the `patch`, `l3gateway` and
`chassisredirect` bindings left without one.

## Queries

Where each pod's port is bound:

```cypher
MATCH (p:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)<-[:BINDS]-(pb:PortBinding)-[:ON_CHASSIS]->(ch:Chassis)
RETURN p.namespace, p.name, pb.zone, ch.hostname
ORDER BY p.namespace, p.name
```

Port bindings per type and zone:

```cypher
MATCH (pb:PortBinding)
RETURN pb.zone, pb.type, count(*) AS bindings
ORDER BY pb.zone, bindings DESC
```

Which logical switch or router each datapath implements, in one zone:

```cypher
MATCH (dp:DatapathBinding {zone: 'ovn-worker'})-[:BINDS]->(x)
RETURN dp.tunnel_key, labels(x)[0] AS kind, x.name
ORDER BY dp.tunnel_key
```

Learned MAC bindings and the port they were learned on:

```cypher
MATCH (mb:MACBinding)-[:BINDS_TO]->(pb:PortBinding)
RETURN mb.zone, mb.ip, mb.mac, pb.logical_port
```

Logical flows per stage on the datapath of one switch (needs a must-gather
collected with `--logical-flows`):

```cypher
MATCH (lf:LogicalFlow)-[:IN_DATAPATH]->(:DatapathBinding)-[:BINDS]->(ls:LogicalSwitch {name: 'ovn-worker', zone: 'ovn-worker'})
RETURN lf.pipeline, lf.table_id, lf.stage_name, count(*) AS flows
ORDER BY lf.pipeline, lf.table_id
```
