# OVN Northbound extractor

`extract_ovn_nbdb.py` reads `ovn-nbctl list <table>` dumps from a must-gather
and writes one Neo4j node per row. Shared parsing is in `ovn_dump.py`; the
router policy, static route, address set, QoS and load balancer group tables
are read by the mixin in `ovn_nbdb_tables.py`; the link statements are
`NBDB_CROSS_REFERENCES` in `ovn_cross_references.py`.

```bash
cd docs/ontology/runtime-kg
python3 extractors/extract_ovn_nbdb.py --input /path/to/must-gather --output nbdb.cql
```

## Input

`collector/collect_must_gather.py` writes one file per table and node, under
`network_logs/ovn-kubernetes/<node>/`:

```
ovn-nbctl-list-logical-switch.txt        ovn-nbctl-list-logical-router-policy.txt
ovn-nbctl-list-logical-switch-port.txt   ovn-nbctl-list-logical-router-static-route.txt
ovn-nbctl-list-logical-router.txt        ovn-nbctl-list-address-set.txt
ovn-nbctl-list-logical-router-port.txt   ovn-nbctl-list-qos.txt
ovn-nbctl-list-nat.txt                   ovn-nbctl-list-load-balancer-group.txt
ovn-nbctl-list-acl.txt                   ovn-nbctl-list-load-balancer.txt
ovn-nbctl-list-port-group.txt
```

In interconnect mode every node has its own Northbound database, so cluster-wide
rows (the transit switch, load balancers, load balancer groups, port groups,
ACLs, address sets) appear once per zone, each with its own UUID. Each row gets
`zone` = `<node>`, taken from the directory; a file found anywhere else (the
extractor globs `**/ovn-nbctl-list-<table>.txt`) gets `zone = ''`. A UUID seen
twice is written once. Switches, switch ports, routers and router ports without
a `name` are skipped with a warning.

The parser reads records separated by blank lines, one `column : value` per
line. Quoted strings are unquoted, `[]` becomes empty and `[a, b]` a list; maps
(`{k=v}`) and most columns are stored as text. A few values are parsed out of
that text into their own properties, listed below.

## Nodes

| Table | Label | Properties |
|---|---|---|
| Logical_Switch | `LogicalSwitch` | `uuid`, `zone`, `name`, `ports`, `load_balancer` (list), `load_balancer_group` (list), `qos_rules` (list), `other_config`, `external_ids` |
| Logical_Switch_Port | `LogicalSwitchPort` | `uuid`, `zone`, `name`, `addresses`, `ips` (list), `type`, `options`, `router_port`, `external_ids`, `enabled` |
| Logical_Router | `LogicalRouter` | `uuid`, `zone`, `name`, `ports`, `load_balancer` (list), `nat` (list), `load_balancer_group` (list), `policies` (list), `static_routes` (list), `external_ids`, `options` |
| Logical_Router_Port | `LogicalRouterPort` | `uuid`, `zone`, `name`, `mac`, `networks`, `options`, `peer`, `external_ids` |
| NAT | `NAT` | `uuid`, `zone`, `type`, `logical_ip`, `external_ip`, `external_mac`, `logical_port`, `owner_type`, `owner_name`, `owner_controller`, `external_ids` |
| ACL | `ACL` | `uuid`, `zone`, `action`, `direction`, `match`, `priority` (integer), `log`, `severity`, `owner_type`, `owner_name`, `owner_controller`, `address_sets` (list), `external_ids` |
| Load_Balancer | `LoadBalancer` | `uuid`, `zone`, `name`, `vips`, `backend_ips` (list), `protocol`, `owner`, `kind`, `external_ids`, `options` |
| Port_Group | `PortGroup` | `uuid`, `zone`, `name`, `ports`, `acls`, `owner_type`, `owner_name`, `owner_controller`, `external_ids` |
| Logical_Router_Policy | `LogicalRouterPolicy` | common, `priority` (integer), `match`, `action`, `nexthops` (list), `options`, `pkt_mark`, `address_sets` (list) |
| Logical_Router_Static_Route | `LogicalRouterStaticRoute` | common, `ip_prefix`, `nexthop`, `output_port`, `policy`, `route_table` |
| Address_Set | `AddressSet` | common, `name`, `addresses` (list) |
| QoS | `QoS` | common, `priority` (integer), `direction`, `match`, `action`, `bandwidth`, `address_sets` (list) |
| Load_Balancer_Group | `LoadBalancerGroup` | `uuid`, `zone`, `name`, `load_balancer` (list) |

"common" is `uuid`, `zone`, `owner_type`, `owner_name`, `owner_controller`,
`network` and `external_ids`.

Parsed properties:

- `load_balancer`, `load_balancer_group`, `nat`, `policies`, `static_routes`,
  `qos_rules`: the UUIDs in those columns, as lists.
- `ips`: the IP addresses in `addresses` (`"<mac> <ip> ..."`); `router`,
  `unknown` and `dynamic` entries give none.
- `router_port`: `options:router-port` of a router-type switch port.
- `peer`: the router port named in the `peer` column, or `''`.
- `owner_type`, `owner_name`: the `k8s.ovn.org/owner-type` and
  `k8s.ovn.org/name` external IDs ovn-kubernetes sets (`NetworkPolicy` and
  `demo:allow-web` for the ACLs of NetworkPolicy demo/allow-web).
- `owner_controller`: the `k8s.ovn.org/owner-controller` external ID, such as
  `default-network-controller`, `<network>-network-controller` on a user
  defined network, or `RouteImport` on imported BGP routes.
- `network`: the `network` external ID (`default` or a network name such as
  `tenant-blue_blue`), or `''`.
- `address_sets`: the address set names the `match` references as `$<name>`,
  in order, once each.
- `pkt_mark`: `options:pkt_mark` of a router policy.
- `output_port`, `policy`: the optional column of a static route, or `''`.
- `backend_ips`: every backend IP in `vips`, once.
- `owner`, `kind`: the `k8s.ovn.org/owner` and `k8s.ovn.org/kind` external IDs
  of a load balancer (`demo/web` and `Service` for Service demo/web).

## Links

| Relationship | Rule |
|---|---|
| `(:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)` | Port has `pod=` in `external_ids` and is named `<namespace>_<pod>`, or ends with `_<namespace>_<pod>` on a user defined network |
| `(:LogicalSwitchPort)-[:ATTACHED_TO]->(:LogicalSwitch)` | The switch's `ports` contains the port's UUID |
| `(:LogicalRouterPort)-[:ATTACHED_TO]->(:LogicalRouter)` | The router's `ports` contains the port's UUID |
| `(:PortGroup)-[:HAS_ACL]->(:ACL)` | The port group's `acls` contains the ACL's UUID |
| `(:LogicalSwitchPort)-[:MEMBER_OF]->(:PortGroup)` | The port group's `ports` contains the port's UUID, same zone |
| `(:LogicalSwitchPort)-[:CONNECTED_TO]->(:LogicalRouterPort)` | Router-type switch port whose `router_port` names the router port, same zone |
| `(:LogicalRouterPort)-[:CONNECTED_TO]->(:LogicalRouterPort)` | `peer` names the other router port, same zone |
| `(:LogicalSwitchPort)-[:BACKEND_FOR]->(:LoadBalancer)` | A pod's port has an address in the load balancer's `backend_ips`; crosses zones, because a load balancer lists pods of every zone |
| `(:NetworkPolicy)-[:GENERATES]->(:ACL)` | ACL `owner_type` is `NetworkPolicy` and `owner_name` is `<namespace>:<name>` |
| `(:Service)-[:HAS_LOAD_BALANCER]->(:LoadBalancer)` | Load balancer `kind` is `Service` and `owner` is `<namespace>/<name>`; one per zone |
| `(:LogicalRouter)-[:HAS_NAT]->(:NAT)` | The router's `nat` lists the NAT's UUID, same zone |
| `(:LogicalSwitch)-[:HAS_LOAD_BALANCER]->(:LoadBalancer)`, `(:LogicalRouter)-[:HAS_LOAD_BALANCER]->(:LoadBalancer)` | The switch's or router's `load_balancer` lists the load balancer's UUID, same zone |
| `(:LogicalSwitch)-[:HAS_LOAD_BALANCER_GROUP]->(:LoadBalancerGroup)`, `(:LogicalRouter)-[:HAS_LOAD_BALANCER_GROUP]->(:LoadBalancerGroup)` | The switch's or router's `load_balancer_group` lists the group's UUID, same zone |
| `(:LoadBalancerGroup)-[:HAS_LOAD_BALANCER]->(:LoadBalancer)` | The group's `load_balancer` lists the load balancer's UUID, same zone |
| `(:LogicalRouter)-[:HAS_POLICY]->(:LogicalRouterPolicy)` | The router's `policies` lists the policy's UUID, same zone |
| `(:LogicalRouter)-[:HAS_STATIC_ROUTE]->(:LogicalRouterStaticRoute)` | The router's `static_routes` lists the route's UUID, same zone |
| `(:LogicalSwitch)-[:HAS_QOS]->(:QoS)` | The switch's `qos_rules` lists the QoS row's UUID, same zone |
| `(:ACL\|LogicalRouterPolicy\|QoS)-[:USES_ADDRESS_SET]->(:AddressSet)` | The row's `address_sets` has the address set's `name`, same zone |

`(:LogicalSwitch)-[:BELONGS_TO_UDN]->(:NetworkAttachmentDefinition)` comes from
`extract_udn.py` and `(row)-[:MANAGED_BY]->(:Controller)` from
`extract_controllers.py` ([README.md](README.md#controllers)); the Southbound
links are in [OVN_SBDB_README.md](OVN_SBDB_README.md).

A switch or router reaches the load balancers of its Load_Balancer_Group
through the group: `HAS_LOAD_BALANCER_GROUP`, then `HAS_LOAD_BALANCER`. On the
KIND sample the cluster-wide Service load balancers are attached only that
way; the per-node ones are in the `load_balancer` column.

## Queries

The path from a pod to the router of its node:

```cypher
MATCH (p:Pod {namespace: 'demo', name: 'web-a'})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)-[:ATTACHED_TO]->(ls:LogicalSwitch)
MATCH (ls)<-[:ATTACHED_TO]-(stor:LogicalSwitchPort)-[:CONNECTED_TO]->(rtos:LogicalRouterPort)-[:ATTACHED_TO]->(lr:LogicalRouter)
RETURN lsp.name, ls.name, stor.name, rtos.name, lr.name
```

ACLs that ovn-kubernetes wrote for each NetworkPolicy:

```cypher
MATCH (np:NetworkPolicy)-[:GENERATES]->(acl:ACL)
RETURN np.namespace, np.name, acl.zone, acl.direction, acl.priority, acl.match, acl.action
```

Pods behind each Service load balancer:

```cypher
MATCH (s:Service)-[:HAS_LOAD_BALANCER]->(lb:LoadBalancer)<-[:BACKEND_FOR]-(lsp:LogicalSwitchPort)<-[:MAPPED_TO]-(p:Pod)
RETURN s.namespace, s.name, lb.zone, collect(DISTINCT p.name) AS pods
```

Rows per owner type, per zone:

```cypher
MATCH (acl:ACL)
RETURN acl.zone, acl.owner_type, count(*) AS acls
ORDER BY acl.zone, acls DESC
```

Router policies per router, by owner type, in one zone:

```cypher
MATCH (lr:LogicalRouter {zone: 'ovn-worker'})-[:HAS_POLICY]->(p:LogicalRouterPolicy)
RETURN lr.name, p.owner_type, count(*) AS policies
ORDER BY lr.name, policies DESC
```
