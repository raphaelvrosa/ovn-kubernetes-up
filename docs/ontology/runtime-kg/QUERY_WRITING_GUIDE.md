# Writing Cypher for the runtime graph

What `loader/parse_must_gather.py` puts into Neo4j, and how to query it. The
labels, properties and relationships below are the ones the extractors in
`extractors/` write, including their link statements; nothing else is in the
graph. Examples use the KIND sample ([samples/kind](samples/kind/README.md))
and return rows on it.

## Node labels and properties

Each label is the local name of an `ovnk:` class in the merged ontology
(`ovnk:neo4jLabel` records the mapping; `make -C docs/ontology check` fails if
an extractor writes a label the ontology does not model).

| Label | Properties |
|---|---|
| `Node` | `name`, `internalIPs` (list), `ready` (boolean), `chassisID`, `hostMasqueradeIPs` (list), `egressAssignable` (boolean), `labels` |
| `Namespace` | `name`, `labels`, `annotations` |
| `Pod` | `name`, `namespace`, `podIP`, `hostIP`, `nodeName`, `hostNetwork` (boolean), `phase`, `labels`, `annotations`, `containerNames`, `containerImages` |
| `Service` | `name`, `namespace`, `type`, `clusterIP`, `selector`, `ports` |
| `NetworkPolicy` | `name`, `namespace`, `podSelector`, `policyTypes`, `ingress`, `egress`, `ruleCount` (integer) |
| `EgressIP` | `name`, `egressIPs` (list), `namespaceSelector`, `podSelector`, `statusItems`, `mark` |
| `EgressFirewall` | `name`, `namespace`, `egressRules` |
| `EgressService` | `name`, `namespace`, `sourceIPBy`, `nodeSelector`, `host` |
| `AdminNetworkPolicy` | `name`, `priority` (integer), `subject`, `ingress`, `egress` |
| `UserDefinedNetwork` | `name`, `namespace`, `topology`, `role`, `subnets` (list), `labels` |
| `ClusterUserDefinedNetwork` | `name`, `topology`, `role`, `subnets` (list), `namespace_selector`, `labels`, `transport`, `evpn_vtep`, `mac_vrf_vni` (integer or null), `mac_vrf_route_target`, `ip_vrf_vni` (integer or null), `ip_vrf_route_target` |
| `NetworkAttachmentDefinition` | `name`, `namespace`, `network_name`, `network_id`, `cni_type`, `cni_subnets`, `cni_join_subnet`, `topology`, `role`, `transport`, `evpn`, `labels` |
| `LogicalSwitch` | `uuid`, `zone`, `name`, `ports`, `load_balancer` (list), `load_balancer_group` (list), `qos_rules` (list), `other_config`, `external_ids` |
| `LogicalSwitchPort` | `uuid`, `zone`, `name`, `addresses`, `ips` (list), `type`, `enabled`, `options`, `router_port`, `external_ids` |
| `LogicalRouter` | `uuid`, `zone`, `name`, `ports`, `load_balancer` (list), `load_balancer_group` (list), `nat` (list), `policies` (list), `static_routes` (list), `options`, `external_ids` |
| `LogicalRouterPort` | `uuid`, `zone`, `name`, `mac`, `networks`, `options`, `peer`, `external_ids` |
| `NAT` | `uuid`, `zone`, `type`, `logical_ip`, `external_ip`, `external_mac`, `logical_port`, `owner_type`, `owner_name`, `owner_controller`, `external_ids` |
| `ACL` | `uuid`, `zone`, `action`, `direction`, `match`, `priority` (integer), `log`, `severity`, `owner_type`, `owner_name`, `owner_controller`, `address_sets` (list), `external_ids` |
| `LoadBalancer` | `uuid`, `zone`, `name`, `vips`, `backend_ips` (list), `protocol`, `owner`, `kind`, `options`, `external_ids` |
| `PortGroup` | `uuid`, `zone`, `name`, `ports`, `acls`, `owner_type`, `owner_name`, `owner_controller`, `external_ids` |
| `LogicalRouterPolicy` | `uuid`, `zone`, `owner_type`, `owner_name`, `owner_controller`, `network`, `external_ids`, `priority` (integer), `match`, `action`, `nexthops` (list), `options`, `pkt_mark`, `address_sets` (list) |
| `LogicalRouterStaticRoute` | `uuid`, `zone`, `owner_type`, `owner_name`, `owner_controller`, `network`, `external_ids`, `ip_prefix`, `nexthop`, `output_port`, `policy`, `route_table` |
| `AddressSet` | `uuid`, `zone`, `owner_type`, `owner_name`, `owner_controller`, `network`, `external_ids`, `name`, `addresses` (list) |
| `QoS` | `uuid`, `zone`, `owner_type`, `owner_name`, `owner_controller`, `network`, `external_ids`, `priority` (integer), `direction`, `match`, `action`, `bandwidth`, `address_sets` (list) |
| `LoadBalancerGroup` | `uuid`, `zone`, `name`, `load_balancer` (list) |
| `Chassis` | `uuid`, `zone`, `name`, `hostname`, `encaps`, `other_config`, `external_ids` |
| `Encap` | `uuid`, `zone`, `chassis_name`, `type`, `ip` |
| `DatapathBinding` | `uuid`, `zone`, `tunnel_key` (integer), `load_balancers`, `external_ids` |
| `PortBinding` | `uuid`, `zone`, `logical_port`, `datapath`, `chassis`, `tunnel_key` (integer), `type`, `mac`, `options`, `external_ids` |
| `MACBinding` | `uuid`, `zone`, `logical_port`, `ip`, `mac`, `datapath` |
| `LogicalFlow` | `uuid`, `zone`, `pipeline`, `table_id` (integer), `priority` (integer), `stage_name`, `source`, `match`, `actions`, `logical_dp_group`, `datapaths` (list) |
| `RouteAdvertisements` | `name`, `targetVRF`, `advertisements` (list), `networkSelectors`, `nodeSelector`, `frrConfigurationSelector`, `status`, `accepted` (boolean), `acceptedReason`, `acceptedMessage`, `degraded` (boolean), `degradedReason`, `degradedMessage` |
| `FRRConfiguration` | `namespace`, `name`, `routeAdvertisements`, `source`, `node`, `labels`, `routers`, `rawConfig` |
| `FRRNodeState` | `name`, `runningConfig`, `lastConversionResult`, `lastReloadResult` |
| `BGPSessionState` | `namespace`, `name`, `node`, `peer`, `vrf`, `bgpStatus`, `bfdStatus` |
| `VTEP` | `name`, `cidrs` (list), `mode`, `accepted` (boolean), `acceptedReason`, `acceptedMessage` |
| `Controller` | `id`, `name`, `layer`, `network`, `ownerTypes` (list), `ownerControllers` (list), `ownerKinds` (list) |

Things to know before writing a query:

- **Strings, not maps.** Kubernetes labels, annotations, selectors, rules and
  ports are stored as JSON text (`labels` is `{"app": "web"}`); OVN columns
  such as `ports`, `addresses`, `external_ids` and `options` are stored as the
  text `ovn-nbctl` printed. `keys(p.labels)` or `p.labels.app` fail; use
  `CONTAINS`, `STARTS WITH` or `=` on the text, or the parsed properties
  (`owner_type`, `owner_name`, `owner_controller`, `network`, `owner`, `kind`,
  `router_port`, `peer`, `pkt_mark`) and the list properties marked above,
  which work with `IN`.
- **Zones.** Every OVN row has `zone`, the node whose databases it was read
  from. Cluster-wide rows (load balancers, load balancer groups, port groups,
  ACLs, address sets, the transit switch) exist once per zone, so group or
  filter by `zone`.
- **References are UUIDs.** `PortBinding.chassis`, `PortBinding.datapath` and
  `MACBinding.datapath` hold the UUID of the row they point to, or `''`; the
  reference lists (`load_balancer`, `load_balancer_group`, `nat`, `policies`,
  `static_routes`, `qos_rules`, `LogicalFlow.datapaths`) hold UUIDs too.
- **Logical flows are optional.** The collector dumps Logical_Flow and
  Logical_DP_Group only with `--logical-flows`, so `LogicalFlow` is empty
  unless the must-gather has them; the KIND sample has none.
- **Optional CRDs.** The collector skips a resource the cluster does not
  serve, so RouteAdvertisements, VTEP, FRRConfiguration, FRRNodeState and
  BGPSessionState exist only where those CRDs are installed. The KIND sample
  has them.
- **Controllers come from the ontology.** `Controller` nodes are read from
  `docs/ontology/schema/merged/ovnk-merged.ttl`, not from the must-gather, so
  every graph has the same ones.

## Relationships

The rule behind each one is in [extractors/README.md](extractors/README.md),
[extractors/OVN_NBDB_README.md](extractors/OVN_NBDB_README.md#links) and
[extractors/OVN_SBDB_README.md](extractors/OVN_SBDB_README.md#links).

| Relationship | From → To |
|---|---|
| `IN_NAMESPACE` | Pod, Service, NetworkPolicy, EgressFirewall, EgressService → Namespace |
| `SELECTS` | NetworkPolicy, EgressIP → Pod (pod-network pods their selectors match) |
| `ASSIGNED_TO` | EgressIP → Node, with properties `egressIP` and `onPrimaryNetwork` |
| `MAPPED_TO` | Pod → LogicalSwitchPort |
| `ATTACHED_TO` | LogicalSwitchPort → LogicalSwitch; LogicalRouterPort → LogicalRouter |
| `CONNECTED_TO` | LogicalSwitchPort (router type) → LogicalRouterPort; LogicalRouterPort → LogicalRouterPort (`peer`) |
| `MEMBER_OF` | LogicalSwitchPort → PortGroup |
| `HAS_ACL` | PortGroup → ACL |
| `GENERATES` | NetworkPolicy → ACL |
| `BACKEND_FOR` | LogicalSwitchPort (of a pod) → LoadBalancer |
| `HAS_LOAD_BALANCER` | Service → LoadBalancer (by `owner`, one per zone); LogicalSwitch, LogicalRouter, LoadBalancerGroup → LoadBalancer (its `load_balancer` column, same zone) |
| `HAS_LOAD_BALANCER_GROUP` | LogicalSwitch, LogicalRouter → LoadBalancerGroup (its `load_balancer_group` column, same zone) |
| `HAS_NAT` | LogicalRouter → NAT (its `nat` column, same zone) |
| `HAS_POLICY` | LogicalRouter → LogicalRouterPolicy (its `policies` column, same zone) |
| `HAS_STATIC_ROUTE` | LogicalRouter → LogicalRouterStaticRoute (its `static_routes` column, same zone) |
| `HAS_QOS` | LogicalSwitch → QoS (its `qos_rules` column, same zone) |
| `USES_ADDRESS_SET` | ACL, LogicalRouterPolicy, QoS → AddressSet (named as `$<name>` in its `match`, same zone) |
| `MANAGED_BY` | OVN row → Controller (by `owner_type`, by `owner_controller` when it has no owner type, a LoadBalancer by `kind`) |
| `BINDS` | PortBinding → LogicalSwitchPort; DatapathBinding → LogicalSwitch or LogicalRouter |
| `ON_CHASSIS` | PortBinding → Chassis |
| `HAS_DATAPATH` | PortBinding → DatapathBinding |
| `BINDS_TO` | MACBinding → PortBinding |
| `IN_DATAPATH` | MACBinding → DatapathBinding; LogicalFlow → DatapathBinding (each of its `datapaths`, same zone) |
| `RUNS_ON` | Chassis → Node |
| `HAS_ENCAP` | Chassis → Encap (`chassis_name`, same zone) |
| `HAS_NAD` | UserDefinedNetwork → NetworkAttachmentDefinition |
| `BELONGS_TO_UDN` | LogicalSwitch → NetworkAttachmentDefinition |
| `PRODUCES` | RouteAdvertisements → FRRConfiguration (generated for it) |
| `DERIVED_FROM` | FRRConfiguration → FRRConfiguration (the selected one a generated one copies) |
| `CONFIGURES` | FRRConfiguration → Node (the node it was generated for) |
| `HAS_FRR_STATE` | Node → FRRNodeState (same name) |
| `SESSION_ON` | BGPSessionState → Node |
| `ADVERTISES` | RouteAdvertisements → NetworkAttachmentDefinition |
| `HAS_VTEP_ADDRESS` | Node → VTEP, with property `ips` |
| `USES_VTEP` | ClusterUserDefinedNetwork → VTEP |

A switch or router reaches the load balancers it shares through a
Load_Balancer_Group in two steps, `HAS_LOAD_BALANCER_GROUP` then
`HAS_LOAD_BALANCER`; on the KIND sample the cluster-wide Service load
balancers are attached only that way. Not in the graph: a link from a logical switch to the router
ports on it other than through a router-type switch port, and from a logical
flow to the Northbound row it was built from.

## Constraints and indexes

`schema/neo4j_schema.cql` makes `uuid` unique for Chassis, DatapathBinding,
LogicalRouter, LogicalRouterPort, LogicalSwitch, LogicalSwitchPort and
PortBinding; `(namespace, name)` unique for Pod, Service, NetworkPolicy and
EgressFirewall; and `name` unique for Namespace, Node and EgressIP. It indexes
`Pod.namespace`, `Service.namespace`, `LogicalSwitchPort.name`,
`PortBinding.logical_port` and `Chassis.hostname`. Run `SHOW CONSTRAINTS` and
`SHOW INDEXES` to see what a database has. Start a query from one of these
properties when you can, and check the plan with `EXPLAIN` or `PROFILE`.

## Patterns

Pod to port to switch, for the pods of one namespace:

```cypher
MATCH (p:Pod {namespace: 'demo'})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)-[:ATTACHED_TO]->(ls:LogicalSwitch)
RETURN p.name, p.podIP, lsp.name, ls.name, ls.zone
```

The Southbound side of a pod's port: binding, chassis and datapath:

```cypher
MATCH (p:Pod {namespace: 'demo', name: 'web-b'})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
MATCH (pb:PortBinding)-[:BINDS]->(lsp)
MATCH (pb)-[:ON_CHASSIS]->(ch:Chassis)
MATCH (pb)-[:HAS_DATAPATH]->(dp:DatapathBinding)
RETURN lsp.name, pb.zone, ch.hostname, dp.tunnel_key
```

Ports per switch in one zone:

```cypher
MATCH (lsp:LogicalSwitchPort)-[:ATTACHED_TO]->(ls:LogicalSwitch {zone: 'ovn-worker'})
RETURN ls.name, count(lsp) AS ports
ORDER BY ports DESC
```

Routers and their ports in one zone:

```cypher
MATCH (lrp:LogicalRouterPort)-[:ATTACHED_TO]->(lr:LogicalRouter {zone: 'ovn-worker'})
RETURN lr.name, collect(lrp.name) AS ports
```

Pods on the pod network, per node:

```cypher
MATCH (p:Pod {hostNetwork: false})
RETURN p.nodeName, count(*) AS pods
ORDER BY pods DESC
```

Pods with a label, matched on the JSON text:

```cypher
MATCH (p:Pod) WHERE p.labels CONTAINS '"app": "web"'
RETURN p.namespace, p.name
```

A Service, its load balancer in each zone, and the pods behind it:

```cypher
MATCH (s:Service {namespace: 'demo', name: 'web'})-[:HAS_LOAD_BALANCER]->(lb:LoadBalancer)
OPTIONAL MATCH (lb)<-[:BACKEND_FOR]-(:LogicalSwitchPort)<-[:MAPPED_TO]-(p:Pod)
RETURN lb.zone, lb.name, lb.backend_ips, collect(p.name) AS pods
```

A NetworkPolicy, the pods it selects, and the ACLs built for it:

```cypher
MATCH (np:NetworkPolicy {namespace: 'demo', name: 'allow-web'})
OPTIONAL MATCH (np)-[:SELECTS]->(p:Pod)
OPTIONAL MATCH (np)-[:GENERATES]->(acl:ACL)
RETURN np.ruleCount, collect(DISTINCT p.name) AS pods, count(DISTINCT acl) AS acls
```

Which port groups a pod's port is in, and who owns them:

```cypher
MATCH (p:Pod {namespace: 'demo', name: 'web-a'})-[:MAPPED_TO]->(:LogicalSwitchPort)-[:MEMBER_OF]->(pg:PortGroup)
RETURN pg.zone, pg.owner_type, pg.owner_name
```

NAT rows on each gateway router, such as the EgressIP SNATs on the egress node:

```cypher
MATCH (lr:LogicalRouter)-[:HAS_NAT]->(nat:NAT)
RETURN nat.zone, lr.name, nat.type, nat.logical_ip, nat.external_ip, nat.owner_type, nat.owner_name
ORDER BY nat.zone, lr.name
```

EgressIPs, the node each address is assigned to, and the pods they select:

```cypher
MATCH (eip:EgressIP)
OPTIONAL MATCH (eip)-[a:ASSIGNED_TO]->(n:Node)
OPTIONAL MATCH (eip)-[:SELECTS]->(p:Pod)
RETURN eip.name, a.egressIP, a.onPrimaryNetwork, n.name, collect(p.name) AS pods
```

The EgressIP reroute policies (`owner_name` is `<egressip>_<namespace>/<pod>`),
in the zone of each selected pod:

```cypher
MATCH (lr:LogicalRouter)-[:HAS_POLICY]->(p:LogicalRouterPolicy {owner_type: 'EgressIP', priority: 100})
RETURN p.owner_name, p.zone, lr.name, p.nexthops, p.pkt_mark
```

A Service load balancer a node switch reaches through its load balancer group:

```cypher
MATCH (ls:LogicalSwitch {name: 'ovn-worker', zone: 'ovn-worker'})-[:HAS_LOAD_BALANCER_GROUP]->(g:LoadBalancerGroup)
      -[:HAS_LOAD_BALANCER]->(lb:LoadBalancer {owner: 'demo/web'})
RETURN g.name, lb.name
```

The addresses in the address sets a QoS row matches on:

```cypher
MATCH (q:QoS {zone: 'ovn-worker'})-[:USES_ADDRESS_SET]->(a:AddressSet)
RETURN q.owner_name, a.owner_name, a.network, a.addresses
```

Static routes and the controller that writes them, such as routes imported
over BGP:

```cypher
MATCH (lr:LogicalRouter)-[:HAS_STATIC_ROUTE]->(r:LogicalRouterStaticRoute)-[:MANAGED_BY]->(c:Controller)
RETURN r.zone, lr.name, r.ip_prefix, r.nexthop, c.id
ORDER BY r.zone, lr.name
```

Route advertisements, the FRRConfigurations generated for them, and the BGP
sessions of each node:

```cypher
MATCH (ra:RouteAdvertisements)-[:PRODUCES]->(f:FRRConfiguration)-[:CONFIGURES]->(n:Node)
OPTIONAL MATCH (s:BGPSessionState)-[:SESSION_ON]->(n)
RETURN ra.name, ra.accepted, n.name, collect(DISTINCT s.peer + ' ' + s.bgpStatus) AS sessions
```

Things that should not exist (empty on the healthy sample), with a pattern
predicate or an `EXISTS` subquery:

```cypher
MATCH (p:Pod {hostNetwork: false})
WHERE NOT (p)-[:MAPPED_TO]->(:LogicalSwitchPort)
RETURN p.namespace, p.name
```

```cypher
MATCH (pb:PortBinding)
WHERE pb.chassis <> '' AND NOT EXISTS { MATCH (pb)-[:ON_CHASSIS]->(:Chassis) }
RETURN pb.logical_port, pb.zone
```

## Where queries live

- `queries/debug_queries.py`: parameterised lookups, run with
  `queries/run_debug_query.py` ([queries/README.md](queries/README.md));
  `tests_neo4j/test_debug_queries_neo4j.py` checks their rows on the KIND sample.
- `queries/validation/`: the checks `runner.py` runs.
