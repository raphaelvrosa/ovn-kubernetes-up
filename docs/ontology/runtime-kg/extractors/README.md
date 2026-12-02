# Must-gather extractors

Each extractor reads one part of a must-gather directory and returns Cypher
statements: `CREATE` for nodes, then `MATCH ... CREATE`/`MERGE` statements that
link them. `loader/parse_must_gather.py` runs all six and the loader runs node
statements before link statements, because links match nodes from every
extractor.

| Extractor | Reads | Writes |
|---|---|---|
| `extract_k8s_resources.py` (with `extract_k8s_cluster.py`) | Kubernetes YAML | Namespace, Node, Pod, Service, NetworkPolicy, EgressIP, EgressFirewall, EgressService, AdminNetworkPolicy |
| `extract_ovn_nbdb.py` (with `ovn_nbdb_tables.py`) | `ovn-nbctl list` dumps | see [OVN_NBDB_README.md](OVN_NBDB_README.md) |
| `extract_ovn_sbdb.py` | `ovn-sbctl list` dumps | see [OVN_SBDB_README.md](OVN_SBDB_README.md) |
| `extract_udn.py` | UDN, CUDN and NAD YAML | UserDefinedNetwork, ClusterUserDefinedNetwork, NetworkAttachmentDefinition |
| `extract_routing.py` | RouteAdvertisements, VTEP and frr-k8s YAML; Node and NAD annotations | RouteAdvertisements, FRRConfiguration, FRRNodeState, BGPSessionState, VTEP |
| `extract_controllers.py` | the merged ontology, `docs/ontology/schema/merged/ovnk-merged.ttl` | Controller, and `MANAGED_BY` from OVN rows |

`ovn_dump.py` is the shared parser for the OVN dumps and `ovn_cross_references.py`
holds the OVN link statements. `k8s_selectors.py` holds the label selector
matching and Node annotation parsing the Kubernetes extractor uses. `extract_live_*.py` in this directory are the
live-cluster RDF extractors, which the pipeline does not use; see
[../../RUNTIME_KG_USER_GUIDE.md](../../RUNTIME_KG_USER_GUIDE.md).

Every label and property an extractor writes is listed in
[../QUERY_WRITING_GUIDE.md](../QUERY_WRITING_GUIDE.md).

## Running one extractor

Normally `parse_must_gather.py` runs them. Each extractor except
`extract_controllers.py` also runs alone through `cli.py`:

```bash
cd docs/ontology/runtime-kg
python3 extractors/extract_k8s_resources.py --input /path/to/must-gather --output k8s.cql [--verbose]
python3 extractors/extract_udn.py --input /path/to/must-gather --output udn.cql
python3 extractors/extract_routing.py --input /path/to/must-gather --output routing.cql
```

`--input` and `--output` are required. The command exits 1 if `--input` is not a
directory or the extractor counted errors (for example a YAML file it could not
parse); it still writes what it extracted.

## Kubernetes resources

Paths are globs under the must-gather directory, in the layout
`collector/collect_must_gather.py` writes:

| Kind | Files |
|---|---|
| Namespace | `**/namespaces/**/core/namespace.yaml`, `**/namespaces/**/namespaces.yaml` |
| Node | `**/cluster-scoped-resources/core/nodes/*.yaml` |
| Pod | `**/namespaces/**/core/pods/*.yaml`, `**/namespaces/**/pods.yaml` |
| Service | `**/namespaces/**/core/services/*.yaml`, `**/namespaces/**/services.yaml` |
| NetworkPolicy | `**/namespaces/**/networking.k8s.io/networkpolicies/*.yaml` |
| EgressFirewall | `**/namespaces/**/k8s.ovn.org/egressfirewalls/*.yaml` |
| EgressService | `**/namespaces/**/k8s.ovn.org/egressservices/*.yaml` |
| EgressIP | `**/cluster-scoped-resources/k8s.ovn.org/egressips/*.yaml` |
| AdminNetworkPolicy | `**/cluster-scoped-resources/policy.networking.k8s.io/adminnetworkpolicies/*.yaml` |

Each file is read for its first YAML document, which must be a single object of
the expected `kind`; other files, and objects without `metadata.name`, are
skipped with a log line. Labels, annotations, selectors, rules, ports and
container lists are stored as JSON strings; `EgressIP.egressIPs` and the Node
address properties are lists.

Links written by the Kubernetes extractor itself:

- `IN_NAMESPACE` from Pod, Service, NetworkPolicy, EgressFirewall and EgressService
  to their Namespace.
- `(:NetworkPolicy)-[:SELECTS]->(:Pod)`: pod-network pods of the policy's
  namespace that its `podSelector` matches.
- `(:EgressIP)-[:SELECTS]->(:Pod)`: pod-network pods in namespaces its
  `namespaceSelector` matches, filtered by its `podSelector`.
- `(:EgressIP)-[:ASSIGNED_TO]->(:Node)`: one per status item, with properties
  `egressIP` and `onPrimaryNetwork` (whether the address is in the node's
  primary interface subnet, from the `k8s.ovn.org/node-primary-ifaddr`
  annotation). A status item naming a node not in the must-gather gives no link.

Selectors are matched in Python while extracting, with `matchLabels` and the
`In`, `NotIn`, `Exists` and `DoesNotExist` operators; an unknown operator is
counted as an error. Host-network pods are never selected.

`Node` gets `internalIPs`, `ready`, `chassisID` (from `k8s.ovn.org/node-chassis-id`),
`hostMasqueradeIPs` (from `k8s.ovn.org/node-masquerade-subnet`), `labels`, and
`egressAssignable` (whether it has the `k8s.ovn.org/egress-assignable` label).
`EgressIP` gets `mark` from its `k8s.ovn.org/egressip-mark` annotation (`''`
when unset).

## User defined networks

| Kind | Files |
|---|---|
| UserDefinedNetwork | `namespaces/*/k8s.ovn.org/userdefinednetworks.yaml` (all UDNs of a namespace in one file) |
| ClusterUserDefinedNetwork | `cluster-scoped-resources/k8s.ovn.org/clusteruserdefinednetworks/*.yaml` |
| NetworkAttachmentDefinition | `namespaces/*/k8s.cni.cncf.io/network-attachment-definitions/*.yaml` |

A UDN missing from the UDN files is rebuilt from the
`kubectl.kubernetes.io/last-applied-configuration` annotation of a NAD that
carries the `k8s.ovn.org/user-defined-network` label.

A ClusterUserDefinedNetwork gets `transport` and, from `spec.network.evpn`,
`evpn_vtep`, `mac_vrf_vni`, `mac_vrf_route_target`, `ip_vrf_vni` and
`ip_vrf_route_target` (a VNI is an integer, or null when the VRF is not set).
A NAD gets `transport` and `evpn` (the CNI config's `evpn` as JSON text) from
its CNI config. Links:

- `(:UserDefinedNetwork)-[:HAS_NAD]->(:NetworkAttachmentDefinition)`: same name and namespace.
- `(:LogicalSwitch)-[:BELONGS_TO_UDN]->(:NetworkAttachmentDefinition)`: the switch
  name contains the NAD's `network_name` with `-` replaced by `.` (NAD
  `tenant-blue_blue` matches switch `tenant.blue_blue_ovn-worker`).

## Route advertisements and EVPN

| Kind | Files |
|---|---|
| RouteAdvertisements | `cluster-scoped-resources/k8s.ovn.org/routeadvertisements/*.yaml` |
| VTEP | `cluster-scoped-resources/k8s.ovn.org/vteps/*.yaml` |
| FRRNodeState | `cluster-scoped-resources/frrk8s.metallb.io/frrnodestates/*.yaml` |
| FRRConfiguration | `namespaces/*/frrk8s.metallb.io/frrconfigurations/*.yaml` |
| BGPSessionState | `namespaces/*/frrk8s.metallb.io/bgpsessionstates/*.yaml` |

`RouteAdvertisements` and `VTEP` carry their `Accepted` (and for
RouteAdvertisements `Degraded`) condition as a boolean with its reason and
message. A generated FRRConfiguration has the annotation
`k8s.ovn.org/route-advertisements` = `<ra>/<source>/<node>`, split into
`routeAdvertisements`, `source` and `node`; on any other FRRConfiguration they
are `''`. Links:

- `(:RouteAdvertisements)-[:PRODUCES]->(:FRRConfiguration)`: the configuration's `routeAdvertisements` is its name.
- `(:FRRConfiguration)-[:DERIVED_FROM]->(:FRRConfiguration)`: the `source` configuration in the same namespace.
- `(:FRRConfiguration)-[:CONFIGURES]->(:Node)`: the `node` it was generated for.
- `(:Node)-[:HAS_FRR_STATE]->(:FRRNodeState)`: same name.
- `(:BGPSessionState)-[:SESSION_ON]->(:Node)`: the session's `status.node`.
- `(:RouteAdvertisements)-[:ADVERTISES]->(:NetworkAttachmentDefinition)`: the
  NAD's `k8s.ovn.org/route-advertisements` annotation, a JSON list, names it.
- `(:Node)-[:HAS_VTEP_ADDRESS {ips}]->(:VTEP)`: one per entry of the node's
  `k8s.ovn.org/vteps` annotation (`{"<vtep>": {"ips": [...]}}`).
- `(:ClusterUserDefinedNetwork)-[:USES_VTEP]->(:VTEP)`: the network's `evpn_vtep`.

The `PRODUCES`, `DERIVED_FROM`, `CONFIGURES`, `HAS_FRR_STATE`, `SESSION_ON`
and `USES_VTEP` statements are written only when at least one of these
objects was found. An annotation that is not JSON is counted as an error.

## Controllers

`extract_controllers.py` reads no must-gather file. It writes one
`Controller` per `ctrl:` individual of the merged ontology, with `ownerTypes`,
`ownerControllers` and `ownerKinds` from `ovnk:writesOwnerType`,
`ovnk:writesOwnerController` and `ovnk:writesOwnerKind`, which are recorded in
`docs/ontology/schema/handwritten/controller-relations.ttl`.
`docs/ontology/scripts/check_ontology.py` checks the recorded owner types
against `go-controller/pkg/libovsdb/ops/db_object_types.go`. `network` is
`default` for the default network controller, `udn` for the user defined
network controllers, and `''` otherwise.

`(row)-[:MANAGED_BY]->(:Controller)` links:

- a row with an `owner_type` to every controller whose `ownerTypes` has it,
  keeping default-network rows (`owner_controller` is
  `default-network-controller`) and user defined network rows apart;
- a row without an `owner_type` to the controllers whose `ownerControllers`
  has its `owner_controller`;
- a `LoadBalancer` to the controllers whose `ownerKinds` has its `kind`.

A row can have several `MANAGED_BY` links, since several controllers write
some owner types.

## Adding a resource type

Add the extraction method and its `extract_all()` call, a test in `tests/`, and
the label and properties to the ontology: the class in `docs/ontology/schema`
and its `ovnk:neo4jLabel` in `schema/handwritten/neo4j-labels.ttl`.
`make -C docs/ontology check` fails while an extractor writes a label or
relationship the ontology does not model.
