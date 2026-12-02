# Bugs found during the documentation and knowledge graph work

Every bug, gap and inconsistency recorded in [STATUS.md](STATUS.md) while the
pages were checked against the code (R1, R2) and the runtime graph was built
(R3, R4). Nothing in `go-controller/` was changed by this work; the product
bugs below are for maintainers to confirm and file.

Each product item was re-checked against the code on 2026-12-03 (branch
`docs/ontology-import`, based on upstream `d1130b92a`), independently of the
original note; the high-severity ones were checked twice. Line numbers are
approximate and will move; the function names are the stable reference.

Fields: **Area**, **Location**, **Status** (confirmed: the code does what is
described and the consequence follows; partly: the mechanism is real but the
consequence is narrower than first noted; recorded: noted during the work, not
re-checked), **Severity**, **Issue**, **Impact**, **Candidate solutions**,
**Test**.

## Summary

| ID | Title | Area | Severity | Status |
|---|---|---|---|---|
| PB-01 | Removing the last EgressFirewall rule leaves it enforced | EgressFirewall | High | Confirmed |
| PB-02 | A named port in a NetworkPolicy opens every port of the protocol | NetworkPolicy | High | Confirmed |
| PB-03 | EgressService startup repair deletes every interconnect reroute policy | EgressService | Medium | Confirmed |
| PB-04 | udnenabledsvc can panic on a nil service | UDN-enabled services | Medium | Confirmed |
| PB-05 | NetworkQoS startup repair never deletes stale QoS rows | NetworkQoS | Medium | Confirmed |
| PB-06 | Route import table map reset races and drops the main table | Route import | Medium | Confirmed |
| PB-07 | Managed BGP on CUDNs silently does nothing without `frr-namespace` | Managed BGP, Helm | Medium | Confirmed |
| PB-08 | AdminNetworkPolicy keeps old ACLs when an update is rejected | AdminNetworkPolicy | Low-medium | Partly |
| PB-09 | Any node annotation change rebuilds every Service | Services | Low-medium | Confirmed |
| PB-10 | VTEP status not revalidated for new nodes; `Managed` default not implemented | VTEP | Low-medium | Confirmed |
| PB-11 | One failing network stops the UplinkState sync of the others | Uplink | Low-medium | Confirmed |
| PB-12 | EgressQoS update that fails validation removes the namespace's QoS rows | EgressQoS | Low | Confirmed |
| PB-13 | UDN load balancer group filter misses network names with `-` | Services | Low | Partly |
| PB-14 | Layer2 UDN service route repair cleans the wrong router | Services | Low | Confirmed |
| PB-15 | `internalTrafficPolicy: Local` host rules need NodePort enabled | Node gateway | Low | Confirmed |
| PB-16 | CNI DEL succeeds when the OVS port cannot be removed | CNI | Low | Partly |
| PB-17 | Stale cluster router route when a gateway router IP changes | Gateway | Low | Partly |
| PB-18 | UDN programming metric on the wrong registry; three metrics never recorded | Metrics | Low | Partly |
| PB-19 | AdminNetworkPolicy node sync check uses the pod informer | AdminNetworkPolicy | Low | Partly |
| PB-20 | EgressIP error message names the wrong address set | EgressIP | Low | Confirmed |
| PB-21 | Small code issues (unused lookup, dropped error, duplicated probing, stray comment) | Various | Low | Confirmed |
| TG-01 | EgressService startup repair tests are skipped | Unit tests | Medium | Confirmed |
| TG-02 | `test/e2e/admin_network_policy.go` has no specs | E2E tests | Low | Confirmed |
| DOC-01 | EgressQoS feature page describes shared address sets | Docs | Low | Confirmed |
| DOC-02 | `pkg/crd/AGENTS.md` omits `uplink/` | Docs | Low | Confirmed |
| DOC-03 | Controller pages use a pod label Helm does not set | Docs | Low | Confirmed |
| DOC-04 | Layer3 UDN controller page calls the network "Secondary" | Docs | Low | Confirmed |
| DOC-05 | Contradictions left open in feature and C4 pages | Docs | Low | Recorded |
| DOC-06 | Coverage matrix e2e column does not show CI execution | Docs tooling | Low | Confirmed |
| ENV-01 | KIND BGP setup peers over IPv6 in IPv4-only clusters | `contrib/` | Low | Confirmed |
| NC-01 | NetworkPolicy cleanup slice handling (not a bug) | NetworkPolicy | None | Not confirmed |

Bugs found in this initiative's own tooling, all fixed, are listed at the end.

## Product bugs

### PB-01 Removing the last EgressFirewall rule leaves it enforced

- **Area**: EgressFirewall
- **Location**: `go-controller/pkg/ovn/controller/egressfirewall/egressfirewall.go`,
  `sync()` (stale ACL predicate) and `buildEgressFirewallConstruct()` (rule limit)
- **Status**: confirmed · **Severity**: high
- **Issue**: rule indexes are 0-based, but the stale-ACL predicate is
  `ruleIdx > len(ef.Spec.Egress)`, so the ACL whose index equals the new rule
  count is never selected. The limit check `i > EgressFirewallStartPriority -
  MinimumReservedEgressFirewallPriority` (10000 − 2000) admits 8001 rules.
- **Impact**: an update that removes the last rule, or several from the end,
  leaves the ACL of the old last rule in place and enforced. A common case:
  removing a trailing `Deny 0.0.0.0/0` does not unblock traffic. It clears only
  when the EgressFirewall is deleted or grows back. The extra rule allowed by
  the limit is harmless.
- **Candidate solutions**: use `ruleIdx >= len(ef.Spec.Egress)`; use `>=` in the
  limit check, or add `+kubebuilder:validation:MaxItems=8000` to the CRD.
- **Test**: update an EgressFirewall from two rules to one and assert the ACL
  with rule index 1 is gone.

### PB-02 A named port in a NetworkPolicy opens every port of the protocol

- **Area**: NetworkPolicy
- **Location**: `go-controller/pkg/ovn/gress_policy.go`, `addPortPolicy()`
- **Status**: confirmed · **Severity**: high (fails open)
- **Issue**: the port is read as `portJSON.Port.IntVal`, which is 0 for a named
  port. The protocol is added with an empty port list and the ACL match becomes
  the bare protocol (`tcp`). Kubernetes NetworkPolicy has no other path that
  resolves named ports (AdminNetworkPolicy does). The upstream named-port e2e
  specs are skipped in `test/scripts/e2e-kind.sh` as not implemented.
- **Impact**: `ports: [{port: http}]` allows all TCP ports from the selected
  peers. The policy is silently broader than written.
- **Candidate solutions**: resolve named ports per selected pod, as
  AdminNetworkPolicy does (`convertPodIPContainerPortToNNPP`); in the short
  term, drop the port with a warning event instead of widening the rule.
- **Test**: a named-port rule must not produce a bare `tcp` match.

### PB-03 EgressService startup repair deletes every interconnect reroute policy

- **Area**: EgressService
- **Location**: `go-controller/pkg/ovn/controller/egressservice/egressservice_zone.go`,
  `repair()`, `lrpICPredicate`
- **Status**: confirmed · **Severity**: medium
- **Issue**: the predicate reads the service key from the policy (`ns/name:ic`)
  and looks up `svcKeyToRemoteV4Endpoints[svcKey]`, but the maps are keyed
  `ns/name` (`cache.MetaNamespaceKeyFunc`). The lookup is empty, so every
  interconnect policy is treated as stale. The line that would record kept
  endpoints appends the *Local* slice into the *Remote* one, and is unreachable
  today.
- **Impact**: on every ovnkube-controller restart, the reroute policies for
  remote-zone endpoints of local egress services are deleted, then recreated on
  the next service sync; in between, those endpoints egress without the
  reroute.
- **Candidate solutions**: use the trimmed key (`strings.TrimSuffix(svcKey,
  interconnectSuffix)`) for the lookups and the map, and append to the Remote
  slice.
- **Test**: re-enable the skipped repair tests (TG-01) and add a valid `:ic`
  policy that must survive repair.

### PB-04 udnenabledsvc can panic on a nil service

- **Area**: UDN-enabled services
- **Location**: `go-controller/pkg/ovn/controller/udnenabledsvc/udn_enabled_svc.go`,
  `syncService()`, `fullResync()`
- **Status**: confirmed (panic); partly (copy) · **Severity**: medium
- **Issue**: when a selected service is not found, `service` is nil, but
  `make([]string, 0, len(service.Spec.ClusterIPs))` runs before the nil check.
  Separately, `fullResync` copies cluster IPs into a zero-length slice, which
  copies nothing.
- **Impact**: ovnkube-controller crashes when a selected service (by default
  `kube-dns`) is deleted without ever having been cached, for example created
  and deleted before the worker runs, or with empty cluster IPs. The copy bug
  has almost no effect because initial add events refill the cache.
- **Candidate solutions**: handle `service == nil` first; use `slices.Clone`.
- **Test**: `syncService` for a selected key in neither the lister nor the cache
  returns without panicking.

### PB-05 NetworkQoS startup repair never deletes stale QoS rows

- **Area**: NetworkQoS
- **Location**: `go-controller/pkg/ovn/controller/network_qos/repair.go`,
  `repairNetworkQoSes()`
- **Status**: confirmed · **Severity**: medium
- **Issue**: the QoS predicate returns false for every row whose owner type is
  NetworkQoS (`==` where the address set predicate correctly uses `!=`).
  Flipping it is not enough: QoS rows are referenced by `Logical_Switch.qos_rules`,
  so they must be unbound first, as `deleteOvnQoSes()` does. The delete helper
  also swallows errors.
- **Impact**: a NetworkQoS deleted while ovnkube-controller is down leaves its
  QoS rows on the switches, pointing at address sets the repair did delete.
- **Candidate solutions**: flip the predicate, collect the stale rows and remove
  them with `deleteOvnQoSes()`.
- **Test**: seed a NetworkQoS-owned QoS on a switch with no matching object, run
  repair, and assert the row and the switch reference are gone.

### PB-06 Route import table map reset races and drops the main table

- **Area**: Route import (BGP)
- **Location**: `go-controller/pkg/ovn/routeimport/route_import.go`, `subscribe()`
- **Status**: confirmed · **Severity**: medium
- **Issue**: when the link subscription channel closes, `c.tables` is reset
  without holding the lock that its readers take (a data race). The reset also
  drops the main routing table entry for the default network, which
  re-subscribing does not restore.
- **Impact**: after a netlink link subscription drop, BGP routes learned in the
  main table are no longer imported for the default network until it is
  reconciled for another reason.
- **Candidate solutions**: take the lock around the reset; keep the default
  network's main table entry, or reconcile all networks after re-subscribing.
- **Test**: close the link channel and assert a main-table route event still
  reconciles the default network (run with `-race`).

### PB-07 Managed BGP on CUDNs silently does nothing without `frr-namespace`

- **Area**: Managed BGP, Helm chart
- **Location**: `go-controller/pkg/clustermanager/clustermanager.go` (controller
  created only when `config.ManagedBGP.FRRNamespace != ""`),
  `go-controller/pkg/config/config.go`, `helm/ovn-kubernetes/templates/ovn-setup.yaml`
  (`[bgp-managed]` written only for the default-network no-overlay case)
- **Status**: confirmed · **Severity**: medium
- **Issue**: `frr-namespace` has no default and is only required when the
  default network uses no-overlay with managed routing.
- **Impact**: a CUDN with `transport: NoOverlay` and managed routing on a cluster
  whose default network uses the overlay gets no managed FRRConfiguration or
  RouteAdvertisements, and no error or status says why.
- **Candidate solutions**: default `frr-namespace` to `frr-k8s-system`, or create
  the controller whenever route advertisements are enabled; let Helm write
  `[bgp-managed]` from its own setting; report a condition on the CUDN when
  managed routing cannot be served.
- **Test**: with route advertisements on and no `frr-namespace`, either the
  controller is created or the CUDN gets a failure condition.

### PB-08 AdminNetworkPolicy keeps old ACLs when an update is rejected

- **Area**: AdminNetworkPolicy
- **Location**: `go-controller/pkg/ovn/controller/admin_network_policy/admin_network_policy.go`,
  `syncAdminNetworkPolicy()`, `ensureAdminNetworkPolicy()`
- **Status**: partly · **Severity**: low-medium
- **Issue**: an update to a priority above 99 returns
  `ErrorANPPriorityUnsupported` before touching the database or the cache, sets
  the status to failed and is not retried. Subjects and peers are resolved on
  the default network only, which is a scope limit rather than a regression.
- **Impact**: the previous ACLs stay enforced while the status reports the
  policy as failed.
- **Candidate solutions**: clear the policy's ACLs when the update is rejected,
  or document that the last good configuration stays; document the
  default-network-only scope.
- **Test**: create at priority 5, update to 150, and assert the chosen behaviour.

### PB-09 Any node annotation change rebuilds every Service

- **Area**: Services
- **Location**: `go-controller/pkg/ovn/controller/services/services_controller.go`,
  `onNodeUpdate()`, `updateNodeForNetwork()`, `removeNodeForNetwork()`
- **Status**: confirmed · **Severity**: low-medium (performance)
- **Issue**: a change to any node's subnet, gateway or host CIDR annotations
  re-queues every Service of the network, although the builders use only the
  local node.
- **Impact**: CPU churn proportional to the number of Services on every remote
  node change; Northbound writes are skipped when nothing changed. Noticeable
  in large clusters during scale-up or node churn.
- **Candidate solutions**: re-queue all Services only for the local node; keep
  updating the node map for remote nodes.
- **Test**: a remote node annotation change enqueues no Service.

### PB-10 VTEP status not revalidated for new nodes; `Managed` default not implemented

- **Area**: VTEP (EVPN)
- **Location**: `go-controller/pkg/clustermanager/vtep/controller.go`,
  `nodeNeedsUpdate()`, `validateNodeVTEPIPs()`, `reconcileVTEP()`;
  `go-controller/pkg/crd/vtep/v1/types.go` (`+kubebuilder:default=Managed`)
- **Status**: confirmed · **Severity**: low-medium
- **Issue**: node creations are ignored, so a new node without the
  `k8s.ovn.org/vteps` annotation does not re-run validation. `Managed` mode, the
  API default, is rejected with `ManagedModeNotSupported`.
- **Impact**: `Accepted=True` stays while a new node has no VTEP address (until
  the annotation appears). A VTEP created without `mode: Unmanaged` is never
  usable.
- **Candidate solutions**: treat node creation as an update; default the CRD to
  `Unmanaged` until `Managed` exists, or document it.
- **Test**: add a node without the annotation and assert `Accepted=False`.

### PB-11 One failing network stops the UplinkState sync of the others

- **Area**: Uplink
- **Location**: `go-controller/pkg/ovn/uplink_state_controller.go`,
  `reconcileUplinkNetworks()`
- **Status**: confirmed · **Severity**: low-medium
- **Issue**: the loop over networks returns on the first route import error
  (returned for a network route import does not know); the order is unsorted.
- **Impact**: the remaining networks miss their gateway sync until the
  rate-limited retry. Layer2 networks are registered with route import only in
  shared gateway mode, so a Layer2 uplink network in local gateway mode may
  fail every time (not verified to be reachable).
- **Candidate solutions**: collect errors with `errors.Join` and continue; skip
  networks route import does not know.
- **Test**: a route import fake failing for network A must not block network B.

### PB-12 EgressQoS update that fails validation removes the namespace's QoS rows

- **Area**: EgressQoS
- **Location**: `go-controller/pkg/ovn/egressqos.go`, `syncEgressQoS()`,
  `addEgressQoS()`, `cloneEgressQoS()`
- **Status**: confirmed · **Severity**: low
- **Issue**: the old rows are removed (`cleanEgressQoSNS`) before the new spec is
  validated. The CRD validates DSCP values and CIDRs, so failures need an
  invalid selector operator or too many rules.
- **Impact**: a bad update removes the namespace's DSCP marking and is retried
  forever. An existing TODO notes it.
- **Candidate solutions**: validate before cleaning; on a validation error keep
  the old rows and report it.
- **Test**: an invalid update keeps the old QoS rows.

### PB-13 UDN load balancer group filter misses network names with `-`

- **Area**: Services
- **Location**: `go-controller/pkg/ovn/controller/services/loadbalancer.go`,
  `_getLBsCommon()`
- **Status**: partly · **Severity**: low
- **Issue**: groups are matched with `strings.HasPrefix(item.Name,
  netInfo.GetNetworkName())`, but group names use the network prefix in which
  `-` and `/` become `.`. Over-matching (`blue` and `blue2_...`) is harmless
  because groups are only attached to load balancers already filtered by
  network.
- **Impact**: for networks whose name contains `-`, existing load balancers show
  no groups, so a Service whose wanted groups shrink keeps a stale membership.
- **Candidate solutions**: compare with the network's scoped group names, or use
  `util.GetUserDefinedNetworkPrefix()`.
- **Test**: a UDN named `ns-a_blue` has its load balancer groups populated.

### PB-14 Layer2 UDN service route repair cleans the wrong router

- **Area**: Services
- **Location**: `go-controller/pkg/ovn/controller/services/repair.go`,
  `runBeforeSync()`, against `configureUDNEnabledServiceRoute()` and
  `cleanupUDNEnabledServiceRoute()` in `services_controller.go`
- **Status**: confirmed · **Severity**: low
- **Issue**: for Layer2 networks, repair deletes UDN-enabled service routes on
  the gateway router, while add and cleanup use the cluster router (the
  transit router for Layer2).
- **Impact**: routes of UDN-enabled services removed while the controller was
  down stay on the transit router (a /32 to the management IP); it matters if
  the cluster IP is reused.
- **Candidate solutions**: always use `GetNetworkScopedClusterRouterName()`;
  optionally sweep gateway routers once for older topologies.
- **Test**: a stale route on the Layer2 transit router is removed by repair.

### PB-15 `internalTrafficPolicy: Local` host rules need NodePort enabled

- **Area**: Node gateway
- **Location**: `go-controller/pkg/node/gateway_nftables.go` (existing FIXME),
  gated in `gateway_shared_intf.go` and `gateway_init.go`
- **Status**: confirmed · **Severity**: low (non-default setting)
- **Issue**: `initGatewayNFTables` runs only when NodePort is enabled, but also
  creates the rules for `internalTrafficPolicy: Local`.
- **Impact**: with NodePort disabled, the host rules for
  `internalTrafficPolicy: Local` are never created.
- **Candidate solutions**: move the internal traffic policy chains out of the
  NodePort gate.
- **Test**: with NodePort disabled, the internal traffic policy sets and rules
  exist.

### PB-16 CNI DEL succeeds when the OVS port cannot be removed

- **Area**: CNI
- **Location**: `go-controller/pkg/cni/helper_linux.go`, `deletePort()`
- **Status**: partly · **Severity**: low
- **Issue**: `ovs-vsctl del-port` and link delete failures are only logged.
- **Impact**: an OVS port row leaks when OVSDB is unavailable during DEL; no
  periodic sweep was found. A re-added pod with the same interface ID cleans
  its own old port, so this is a slow leak, not a correctness problem.
- **Candidate solutions**: return the error (other than "no such port") so the
  kubelet retries DEL, or sweep orphaned `br-int` ports at startup.
- **Test**: with a failing OVS command fake, DEL returns an error (or a sweep
  removes the port).

### PB-17 Stale cluster router route when a gateway router IP changes

- **Area**: Gateway
- **Location**: `go-controller/pkg/ovn/gateway.go`,
  `updateClusterRouterStaticRoutes()` (existing FIXME)
- **Status**: partly · **Severity**: low
- **Issue**: the route predicate matches the new prefix, so the old /32 route to
  the previous gateway router IP is never removed. The "TBD" on a startup race
  in `syncPods` (`pods.go`) is stale: the informer runs the sync before the add
  handler is registered.
- **Impact**: negligible; gateway router IPs almost never change.
- **Candidate solutions**: delete the route by the old IP when the annotation
  changes; remove the stale TBD comment.
- **Test**: change the gateway router port IP and assert the old route is gone.

### PB-18 UDN programming metric on the wrong registry; three metrics never recorded

- **Area**: Metrics
- **Location**: `go-controller/pkg/metrics/ovn.go`, `pkg/metrics/ovnkube_controller.go`
- **Status**: partly (registry), confirmed (unused metrics) · **Severity**: low
- **Issue**: `ovnkube_controller_udn_nbdb_programmed_duration_seconds` is
  registered on the OVN registry (served on port 9476 only when node mode runs
  in the same process). `RecordNetpolPeerNamespaceEvent`,
  `RecordPodSelectorAddrSetPodEvent` and `RecordPodSelectorAddrSetNamespaceEvent`
  have no callers.
- **Impact**: a standalone ovnkube-controller records the UDN metric but never
  exposes it; three registered histograms stay empty.
- **Candidate solutions**: register the UDN metric with the controller
  performance metrics; wire or remove the three recorders.
- **Test**: after registering controller metrics, the UDN histogram is gatherable
  from the default registry.

### PB-19 AdminNetworkPolicy node sync check uses the pod informer

- **Area**: AdminNetworkPolicy
- **Location**: `go-controller/pkg/ovn/controller/admin_network_policy/admin_network_policy_controller.go`
- **Status**: partly · **Severity**: low
- **Issue**: `anpNodeSynced = podInformer.Informer().HasSynced`, and the field is
  not in the cache sync wait list.
- **Impact**: none today, because the shared watch factory syncs the node
  informer before controllers start.
- **Candidate solutions**: use `nodeInformer.Informer().HasSynced` and add it to
  the wait list.
- **Test**: covered by existing tests.

### PB-20 EgressIP error message names the wrong address set

- **Area**: EgressIP
- **Location**: `go-controller/pkg/ovn/egressip.go`,
  `ensureDefaultNoRerouteNodePolicies()`
- **Status**: confirmed · **Severity**: low
- **Issue**: the "address set not found" error prints the EgressService served
  pods set twice instead of the EgressIP one; the IPv6 message prints no names.
- **Impact**: misleading log line.
- **Candidate solutions**: print `ipv4EgressIPServedPodsAS`; add the names to the
  IPv6 message.
- **Test**: none needed.

### PB-21 Small code issues

- **Area**: various · **Status**: confirmed · **Severity**: low
- **Issues and solutions**:
  - `pkg/ovn/zone_interconnect/zone_ic_handler.go`, `ensureTransitSwitch`: the
    `GetLogicalSwitch` result is unused; remove the lookup or use it.
  - `pkg/node/node_nftables.go`, `setupPMTUDNFTChain`: "failed to get nftables
    helper" drops the underlying error; wrap it with `%w`.
  - `pkg/clustermanager/clustermanager.go` ("ugly hack" TODO): EgressService
    copies the EgressIP reachability closure, so with both features on each
    node is probed twice; share one prober.
  - `pkg/types/const.go`: a stray "key for network name external-id" comment
    line above `NADExternalID`; remove it.

## Test gaps

### TG-01 EgressService startup repair tests are skipped

- **Location**: `go-controller/pkg/ovn/egressservices_test.go`,
  `ginkgo.XContext("on startup repair", ...)`, from commit `5c2e6d234`
  ("Temp: skip esvc test")
- **Status**: confirmed · **Severity**: medium
- **Issue and impact**: the repair specs do not run, which is how PB-03 went
  unnoticed.
- **Candidate solution**: fix PB-03 and change `XContext` back to `Context`.

### TG-02 `test/e2e/admin_network_policy.go` has no specs

- **Status**: confirmed · **Severity**: low
- **Issue**: the file holds only a license header and the package line.
  AdminNetworkPolicy is exercised by `test/conformance/network_policy_v2_test.go`;
  which CI lane runs that was not checked.
- **Candidate solutions**: delete the file, or add specs.

## Documentation and tooling issues outside the audited pages

| ID | Location | Status | Issue | Candidate solution |
|---|---|---|---|---|
| DOC-01 | `docs/features/cluster-egress-controls/egress-qos.md` | Confirmed | Says rules without a pod selector share the namespace's address sets; `createASForEgressQoSRule` creates one address set per rule (keyed by priority) | Rewrite the paragraph from the code |
| DOC-02 | `go-controller/pkg/crd/AGENTS.md` | Confirmed | The CRD table lists `routeadvertisements/` and `vtep/` but not `uplink/` | Add the `uplink/` row |
| DOC-03 | 4 controller pages under `docs/controllers/` | Confirmed | Commands use `-l app=ovnkube-cluster-manager`; the Helm chart labels the deployment `name: ovnkube-control-plane` | Use the Helm labels |
| DOC-04 | `docs/controllers/*/udn-layer3-network-controller.md` | Confirmed | Calls the network type "Secondary network"; the controller also serves primary UDNs | Say "user defined network (primary or secondary)" |
| DOC-05 | feature and C4 architecture pages | Recorded | Open contradictions: whether EgressIP on a Layer2 primary UDN is supported (the code handles it, the feature page says no); two C4 pages show the pod annotation write and the port creation in opposite orders; the router policy or route that sends UDN traffic to the gateway router is not pinned down | Settle each against the code and fix the pages |
| DOC-06 | `docs/scripts/generate-coverage-matrix.py` | Confirmed | The e2e column maps feature labels to controllers; it shows a labelled suite exists, not that a CI lane runs it | Label the column accordingly, or derive it from the CI lanes |
| ENV-01 | `contrib/frr-k8s/patches/0001-Improvements-to-the-demo.patch`, used by `contrib/kind-common.sh` | Confirmed | `receive-all` gets an IPv6 neighbor whenever the FRR container has an IPv6 address on the dual-stack KIND docker network, also in IPv4-only clusters; those BGP sessions stay `Active` | Pass `-frr-ipv6` only when `PLATFORM_IPV6_SUPPORT` is true |

## Not confirmed

- **NC-01** NetworkPolicy `cleanupNetworkPolicy`
  (`go-controller/pkg/ovn/base_network_controller_policy.go`): the note said
  `np.peerAddressSets[i:]` is assigned inside the `range` over the same slice.
  It is followed at once by `return`, and the kept tail includes the failed set
  for the retry. Correct; style only.

## Found and fixed in this initiative's own tooling

These were bugs in `docs/ontology/` and `docs/scripts/`; each is fixed and has a
test.

| Bug | Effect | Fix |
|---|---|---|
| Graph extractors did not record the OVN zone | Ports present in every zone (`tstor-*`) were bound across zones: 145 bindings for 103 rows | Zone on every row; name-based links stay in one zone |
| Empty OVN references stored as the text `[]` | `chassis_binding` check: 42 false positives on real data | Store `''` |
| Pod link used `ENDS WITH` on an indexed property | Intermittent load failure: Neo4j planned it on a range index | Compare with `right()`; a test guards it |
| Router to NAT and load balancer links matched `external_ids` | Zero links | Follow the `nat`, `load_balancer` and group columns |
| `orphaned_lsps` treated every VIF port as a pod port | False positive on the EVPN MAC-VRF port | Require the pod key in `external_ids` |
| Neo4j schema generator derived relationship names | Wrong names in comments (`HAS_QO_S`) | Use `ovnk:neo4jRelationship` |
| Loader sent several statements in one call; validation CLI crashed on start | Cross references and checks did not run | Split statements; fixed start-up |
| Query library metadata proposed `ovn-nbctl lsp-del` as an automatic fix for "orphaned" ports, many of them infrastructure ports | Unsafe if ever wired up | Library deleted |
| e2e catalog attached every spec in a file to every suite in it | 1008 test cases reported for 275 `It` calls | Generator fixed: 70 suites, 265 specs |
