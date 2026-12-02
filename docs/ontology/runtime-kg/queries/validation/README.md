# OVN-Kubernetes Validation Queries

Checks that read the runtime knowledge graph (a must-gather loaded into Neo4j,
see `../../README.md`) and report inconsistencies between Kubernetes objects,
the OVN Northbound DB and the OVN Southbound DB. They only read the graph; each
violation carries suggested commands, written for this repository's deployment
(namespace `ovn-kubernetes`, one `ovnkube-node` pod per node with the
containers `nb-ovsdb`, `ovn-northd`, `ovnkube-controller` and `ovn-controller`,
and the `ovnkube-control-plane` deployment with `ovnkube-cluster-manager`).

In interconnect mode every node runs its own OVN databases. The collector
stores each node's dumps under `network_logs/ovn-kubernetes/<node>/`, and
every OVN row in the graph has a `zone` property with that node name. Checks
that compare OVN rows stay inside one zone.

## Checks

All 24 checks are enabled in `config/validation-config.json`.

| Check | Reports | Uses |
|-------|---------|------|
| `orphaned_lsps_validation` | VIF switch ports with a pod key in `external_ids` that no pod maps to | `[:MAPPED_TO]` |
| `orphaned_pods_validation` | Running or pending pod-network pods without a switch port | port names |
| `duplicate_ips_validation` | Two pods with the same pod IP | `Pod.podIP` |
| `missing_nat_rules_validation` | Running default-network pods an EgressIP selects without the EgressIP SNAT (`owner-type=EgressIP`, `name=<eip>_<ns>/<pod>`) in the egress node's zone; only egress IPs on the node's primary interface subnet | `[:SELECTS]`, `[:ASSIGNED_TO {egressIP, onPrimaryNetwork}]`, `NAT.owner_*` |
| `acl_policy_mismatch_validation` | NetworkPolicies with at least one rule and no ACL (`owner-type=NetworkPolicy`, `name=<ns>:<policy>`) in some zone | `NetworkPolicy.ruleCount`, `[:GENERATES]` |
| `nbdb_sbdb_sync_validation` | VIF switch ports without a Southbound port binding | `[:BINDS]` |
| `datapath_binding_validation` | Logical switches without a datapath binding | `[:BINDS]` |
| `chassis_binding_validation` | Port bindings whose chassis UUID matches no Chassis row | `[:ON_CHASSIS]` |
| `router_port_connectivity_validation` | Router-type switch ports whose `options:router-port`, or router ports whose `peer`, names no router port in the zone | `[:CONNECTED_TO]` |
| `load_balancer_backend_validation` | Load balancer backends that are neither a pod port address, a node InternalIP nor the host masquerade IP | `LoadBalancer.backend_ips`, `[:BACKEND_FOR]`, `Node.internalIPs`, `Node.hostMasqueradeIPs` |
| `egress_ip_assignment_validation` | Egress IPs listed by two EgressIP objects, and egress IPs no status item assigns to a node | `EgressIP.egressIPs`, `[:ASSIGNED_TO]` |
| `service_endpoint_validation` | ClusterIP, NodePort and LoadBalancer Services with a cluster IP and no load balancer (`kind=Service`, `owner=<ns>/<name>`) in some zone | `[:HAS_LOAD_BALANCER]` |
| `network_policy_coverage_validation` | Running pods a NetworkPolicy selects whose ports are not in the policy's port group | `[:SELECTS]`, `[:MEMBER_OF]` |
| `port_group_consistency_validation` | Port groups with more than 1000 ACLs, port groups whose NetworkPolicy or namespace is gone, and policy port group members the policy does not select | `PortGroup.owner_*`, `[:MEMBER_OF]`, `[:SELECTS]` |
| `chassis_node_mapping_validation` | Nodes without a Chassis, Chassis whose hostname is no Node, and Chassis whose name differs from the node's `k8s.ovn.org/node-chassis-id` | `[:RUNS_ON]`, `Node.chassisID` |
| `unattributed_ovn_rows_validation` | OVN rows with an owner type and no controller, per label, owner type, owner controller and zone | `owner_type`, `owner_controller`, `[:MANAGED_BY]` |
| `egress_ip_reroute_validation` | Pods an assigned EgressIP selects without the priority-100 reroute policy (`owner-type=EgressIP`, `name=<eip>_<ns>/<pod>`) in their node's zone, or with one that has no nexthops | `[:ASSIGNED_TO]`, `[:SELECTS]`, `LogicalRouterPolicy.owner_*`, `nexthops` |
| `route_advertisements_validation` | RouteAdvertisements not accepted or degraded, accepted ones without a generated FRRConfiguration, and nodes whose FRRNodeState conversion or reload did not succeed | `RouteAdvertisements.accepted`, `degraded`, `[:PRODUCES]`, `[:HAS_FRR_STATE]` |
| `bgp_sessions_validation` | Nodes a generated FRRConfiguration configures with no `Established` BGPSessionState | `[:CONFIGURES]`, `[:SESSION_ON]`, `BGPSessionState.bgpStatus` |
| `evpn_vtep_validation` | EVPN ClusterUserDefinedNetworks whose VTEP is missing or not accepted, nodes without an address for a VTEP such a network uses, and two ClusterUserDefinedNetworks with the same MAC-VRF or IP-VRF VNI | `[:USES_VTEP]`, `[:HAS_VTEP_ADDRESS]`, `VTEP.accepted`, `mac_vrf_vni`, `ip_vrf_vni` |
| `transit_switch_required_multi_node` | In a multi-zone graph, zones that have a Layer3 network's node switch `<prefix><node>` but not its `<prefix>transit_switch` | `Node`, `NetworkAttachmentDefinition.topology` |
| `udn_must_have_nad` | UserDefinedNetworks without their NetworkAttachmentDefinition | `[:HAS_NAD]` |
| `udn_subnets_must_not_overlap` | UserDefinedNetworks with overlapping subnets | `UserDefinedNetwork.subnets` |
| `layer3_udn_must_have_router` | Layer3 UserDefinedNetworks whose switches have no router-type port | `[:BELONGS_TO_UDN]`, `[:ATTACHED_TO]` |

Known limits:

- EndpointSlices are not collected, so `load_balancer_backend_validation`
  checks that a backend still exists, not that it is a ready endpoint.
- `missing_nat_rules_validation` does not read the cloud egress IP
  configuration annotation, and treats each zone as one node.
- `transit_switch_required_multi_node` does not check Layer2 networks, which
  have no transit switch.
- `bgp_sessions_validation` reports nothing when the must-gather has no
  BGPSessionState, and does not report a node with one established session
  and others down.
- `unattributed_ovn_rows_validation` depends on the owner types recorded with
  `ovnk:writesOwnerType` in
  `docs/ontology/schema/handwritten/controller-relations.ttl`; an owner type
  of another ovn-kubernetes version shows up as unattributed.

## Usage

```bash
cd docs/ontology/runtime-kg
python3 queries/validation/runner.py --neo4j-password <pw> --output report.json
```

`--config` selects another configuration file, `--neo4j-url` and
`--neo4j-user` default to `bolt://localhost:7687` and `neo4j`.

Run one check from Python:

```python
from neo4j import GraphDatabase
from queries.validation.invariant import OrphanedLSPsValidation

driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "<pw>"))
with driver.session() as session:
    result = OrphanedLSPsValidation(session).execute()
    for detail in result.details:
        print(detail.issue)
driver.close()
```

## Configuration

Each entry of `config/validation-config.json`:

- `enabled`: whether the runner runs the check
- `severity`: WARNING or CRITICAL
- `threshold`: the check fails when it finds more violations than this (0 = any)
- `timeout_seconds`: maximum query time

A check that cannot run on the graph the extractors produce is disabled with
a `disabled_reason` naming what is missing; none is disabled today.

## Output

The runner writes one JSON report: totals (`total_queries`, `passed`,
`failed`, `errors`, `total_violations`) and per check its `status`,
`violations`, `severity`, `category`, `execution_time_ms` and `details`
(`issue`, `resource_type`, `resource_name`, `resource_uuid`, `namespace`,
`remediation`, `metadata`).

## Testing

`docs/ontology/runtime-kg/tests_neo4j/test_validation_fixtures.py` loads the
KIND sample (`../../samples/kind/`) into Neo4j and, for every enabled check,
asserts that it reports nothing on the healthy sample and that it finds the
defect a Cypher mutation plants in a rolled-back transaction. Every enabled
check must have an entry in its `MUTATIONS` table.

```bash
NEO4J_PASSWORD=<pw> make -C docs/ontology test-neo4j
```

## Adding a check

1. Subclass one of the bases in `base.py` (`InvariantValidation`,
   `ConsistencyValidation`, `PerformanceValidation`, `SecurityValidation`),
   set `name`, `description`, `severity` and `threshold` (and `category` when
   it differs from the base's, as the `feature/` checks do), and implement
   `get_query_string()` and `parse_results()` returning `ViolationDetail`s.
2. Export it from its package `__init__.py` and add it to
   `ValidationRunner.get_query_classes()` in `runner.py`.
3. Add its entry to `config/validation-config.json`.
4. Add a mutation for it to `MUTATIONS` in the fixture test.
5. If it needs a node label or relationship the extractors do not write yet,
   add it to the extractors and declare it in `docs/ontology/schema/core.ttl`
   (`make -C docs/ontology check` fails otherwise).
