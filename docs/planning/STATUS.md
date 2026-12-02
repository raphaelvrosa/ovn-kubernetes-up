# Documentation, Ontology and Knowledge Graph Initiative: Status

**Last updated**: 2026-12-02

This file is the single source of status for the initiative. The earlier plans
([documentation roadmap](roadmap/DOCUMENTATION_ROADMAP.md),
[documentation schedule](roadmap/DOCUMENTATION_SCHEDULE.md),
[revision roadmap](revision/REVISION_ROADMAP.md),
[revision schedule](revision/REVISION_SCHEDULE.md) and the
[runtime knowledge graph plan](../ontology/RUNTIME_KG_IMPLEMENTATION_PLAN.md))
are superseded and kept for history only. The evidence behind this status and the
full roadmap are in [STATUS_GAPS_AND_ROADMAP.md](STATUS_GAPS_AND_ROADMAP.md).

Update this file in the same change that moves any item below. Do not add new
status reports elsewhere.

## Phases

| Phase | Dates | Status | Gate |
| --- | --- | --- | --- |
| R0 Mergeable | 2026-12-01 to 2026-12-11 | Done except the commit split | G0: safe to open pull requests |
| R1 Truthful | 2026-12-14 to 2027-01-22 | Done locally, not pushed | G1: validators report 0 errors locally |
| R2 Complete | 2027-01-25 to 2027-03-05 | Done locally, not pushed | G2: every feature and CRD has a page |
| R3 One ontology | 2027-01-25 to 2027-03-05 | Done locally, not committed | G3: ontology rebuilt from code, drift check runs locally |
| R4 Runtime KG | 2027-03-08 to 2027-04-16 | Not started | G4: KIND must-gather import works, LLM go or no-go |
| CI integration | After G4 | Deferred | Checks run in `docs.yml` |

## R0 work

- [x] Untrack the real-cluster result files under
      `ontology/runtime-kg/testing/test-results/` and ignore `test-results*/`.
- [x] Scrub node hostnames, must-gather identifiers and personal paths from the
      remaining files (18 files).
- [x] Remove the same data from the branch tip: the import commit was amended
      with this cleanup and force-pushed to the fork.
- [x] Delete the 19 intermediate graph files at the ontology root that nothing
      references.
- [ ] Decide on the 15 graph files at the ontology root that only status reports
      reference. The reports stay, so these stay for now; R3 moves or drops them
      when it consolidates the pipelines.
- [x] Delete the 6 one-off link and heading fix scripts.
- [x] Add `--output-dir` and `--help` to `generate-coverage-matrix.py` and
      `generate-e2e-catalog.py`, so that no invocation overwrites committed files
      by accident.
- [x] Resolve the imported pages that were built but unreachable: `api-reference/crds/`,
      `testing/` and `migration-guides/` are excluded from the site until R1 and R2
      validate them; the duplicate `ci/ci-docs.md` is deleted; three links from
      published pages now point at the generated API reference.
- [x] Mark the old plans superseded and create this file.
- [ ] Split the single import commit into reviewable commits on this branch
      (see below). Done last, once the content has stopped moving.
- [x] `mkdocs build --strict` passes locally with the CI toolchain. Confirming it
      in CI is deferred with the rest of the CI work (see decisions).

## R1 work

State on 2026-12-01. The checked items are one local commit on top of the R0
commit; it is not pushed.

How to measure (run from the repository root):

```bash
python3 docs/scripts/validate-code-references.py docs/architecture docs/controllers docs/traffic-flows docs/api-reference/crds
python3 docs/scripts/validate-api-examples.py
python3 docs/scripts/stamp-validated.py --commit <code commit> --dry-run docs/architecture docs/controllers docs/traffic-flows docs/api-reference/crds
```

- [x] Rebuild `validate-code-references.py` for this repository: it checks every
      Go path (prose, links, code blocks), rejects line references, and checks
      that each function and type shown is defined in the code. Helpers:
      `go_symbols.py`, `code_ref_checks.py`.
- [x] Rebuild `validate-api-examples.py`: it validates every `k8s.ovn.org` object
      in the CRD pages and in `docs/examples/` against the CRD schemas in
      `helm/ovn-kubernetes/crds`. Helper: `crd_schema.py`. It does not evaluate
      CEL rules or `format` constraints.
- [x] `architecture/`: 30 code reference errors fixed, 0 left.
- [x] `traffic-flows/`: 64 errors fixed, 0 left.
- [x] `api-reference/crds/`: all 11 pages corrected field by field against the Go
      types, the generated CRDs and the controllers.
- [x] `examples/`: the 2 invalid files fixed, plus 9 EgressFirewall and EgressQoS
      objects that must be named `default`.
- [x] `controllers/`: 79 errors fixed, 0 left. All four validated trees
      (92 pages) now report 0 code reference errors.
- [x] `controllers/index.md` lists all 34 pages and names the controllers that
      have no page yet; the "29 of 29, 100%" claims are gone.
- [x] Example validator: 0 errors on 114 objects. A top-level field left as a
      bare `spec:` with a comment is treated as elided, not as an error.
- [x] Behaviour audit of seven zone controller pages whose citations passed but
      whose prose had not been read against the code: `egressfirewall`,
      `egressservice-zone`, `networkconnect`, `networkqos`, `udnenabledsvc`,
      `unidling`, `networkpolicy`. Corrected ACL directions, matches, object
      names and external IDs, DNS handling, status conditions, flags and metric
      names; removed invented metrics and all unsourced performance tables.
- [x] Stamp the validated pages with `stamp-validated.py`: all 92 pages carry
      `<!-- code-validated: d1130b92a ... -->`. The stamp records that the code
      references were checked against that commit, not that the prose was
      audited.
- [x] `mkdocs build --strict` passes locally on the R1 changes. The system Python
      has `pip` but no `ensurepip`, so the build environment is created with
      `python3 -m venv --without-pip --system-site-packages <dir>` and
      `<dir>/bin/python -m pip install ...`.
- [x] Create the local commit.
- [ ] Push, when asked.

## R2 work

State on 2026-12-01. All of it is one local commit on top of the R1 commit; it is not pushed.

How to measure (run from the repository root):

```bash
python3 docs/scripts/generate-controller-index.py --check
python3 docs/scripts/check-feature-coverage.py
```

- [x] Controller registry `docs/controllers/controllers.yaml`: one entry per
      page with the Go file and symbol that anchor it, plus the controller types
      that have no page and why.
- [x] `generate-controller-index.py`: checks every registry entry against the
      code, fails on any controller type in `go-controller/` the registry does
      not account for and on any page not in the registry, and renders the tables
      in `controllers/index.md`. The index is no longer written by hand.
- [x] `check-feature-coverage.py` with `planning/validation/feature-coverage.yaml`:
      every row of the `AGENTS.md` feature table and every CRD kind must map to
      a page that exists.
- [x] `generate-e2e-catalog.py` fixed and the catalog regenerated. It used to
      attach every spec in a file to every suite in that file and to count
      nested containers as suites (1008 test cases reported for 275 `It` calls);
      it now reports 70 suites and 265 specs, and no line numbers.
- [x] `generate-coverage-matrix.py` reads the controller registry instead of a
      hard-coded list that named packages which do not exist.
- [x] New pages, written from the code: `Uplink` and `UplinkState` CRD pages;
      controller pages for managed BGP, no-overlay, VTEP, uplink (cluster, zone,
      node), route import, EgressQoS, DPU, MAC binding, management port device
      and hybrid overlay. 46 controller pages and 13 CRD pages in total.
- [x] Index and coverage matrix regenerated: 46 documented controllers, 17
      controller types listed without a page, 0 problems; 22 features and 13 CRD
      kinds, 0 problems.
- [x] `api-reference/crds/` published in the site navigation (CRD Guides), after
      removing the 11 performance tables that had no source.
- [x] New pages stamped; both validators report 0 errors; `mkdocs build --strict`
      passes.
- [x] Local commit of the items above.
- [x] `testing/`: all eight hand-written pages rewritten against the real test
      setup (make targets, helpers, harness, fakes, mockery); invented counts,
      percentages and helper functions removed. Published under Developer Guide
      as "Testing Reference".
- [x] `migration-guides/`: reduced to what is true. Deleted the NetworkQoS
      v1alpha1 to v1 guide and script (no v1 exists), the compatibility matrix
      and the deprecated fields page (invented releases and deprecations) and a
      CRD manifest script that could not run. `api-versions.md` now lists the
      13 real kinds and is published under API Reference; the template stays
      reachable by link only.
- [x] Controller types without a page, decided on 2026-12-01: `NodeController`
      gets its own page (`controllers/ovn-controller/node-controller.md`); the
      pod and EgressIP trackers are a section of the NAD controller page; the
      CSR approver and the node helpers get no page. Every type left without a
      page carries a `kind` in the registry (reconciler, helper, wiring, client,
      database-model), which the generator enforces.
- [x] Test commands on the controller pages: 26 pages corrected. Make targets
      that do not exist (`test-e2e`, `test-go`, `test-integration`,
      `test-e2e-openshift`) are replaced by `go test`, `hack/test-go.sh focus`
      and `make control-plane WHAT=...`; every focus string and `-run` name was
      matched against real test descriptions, and commands with no matching test
      were deleted. The commands were checked by reading the tests, not by
      running them. `validate-code-references.py` now rejects a `make` target
      that no Makefile in the repository defines.
- [x] Manual testing steps on nine controller pages corrected against the code
      and the CRDs (labels, nftables table and set names, object fields,
      lookups by `external_ids` in place of invented object names). Example IPs,
      interface names and table IDs in them remain illustrative.
- [x] API examples outside the CRD pages: `validate-api-examples.py` only
      covered `api-reference/` and `examples/` by default, so the R1 result of 0
      errors did not include the controller, architecture and traffic flow
      pages. With those trees added it reported 120 errors in 56 examples on 26
      pages; all are fixed (ClusterNetworkConnect examples rewritten from a
      from/to model to the real API, UDN subnets and roles, required
      selectors, `default` names). The validator now covers every published
      tree by default, reads manifests inside here-documents, and skips
      template files. It still does not evaluate CEL rules; those were checked
      by hand for the examples touched.
- [x] `traffic-flows/advanced-flows/network-connect.md` rewritten from the code:
      one connect router per ClusterNetworkConnect, real port, policy, route,
      load balancer group and ACL names and priorities. Not run against a live
      cluster; the cross-node overlay hop is described only as far as the code
      shows.
- [x] Prose corrected against the code: primary UDN pods use `ovn-udn1` and the
      Primary and Secondary roles (four traffic flow pages); EgressFirewall
      allows unmatched traffic and uses priority `10000 - rule index` (three
      pages); `sourceIPBy: Network`; UDN subnet immutability; the
      ClusterNetworkConnect kind name; the LoadBalancer status example.
- [x] Testing sections of the controller pages: invented example tests,
      scenario lists with no matching spec, coverage percentages, test file
      line counts and "Integration Tests" sections implying a separate suite
      are removed or corrected on 28 pages. What remains was matched against
      real specs and test functions.
- [x] Prose audit of the remaining imported pages, each read against the code
      (and the Helm chart and `dist/images/ovnkube.sh` for deployment facts):
      `traffic-flows/` (egress, service load balancing, pod lifecycle, pod
      traffic, the UDN, BGP and AdminNetworkPolicy flows and the indexes),
      `architecture/` (index, topology, gateway modes, data plane, the three
      ADRs, the three feature pages, the seven C4 pages), and on the controller
      pages the metrics sections, `services-controller.md`, the first half of
      `networkpolicy-controller.md` and the AdminNetworkPolicy lookup commands.
      Most pages were rewritten and are much shorter. Removed throughout:
      central mode and multi-node zones, a `cni-server` container, iptables
      rules the code only cleans up, invented object names, metrics, events and
      log lines, MetalLB and cloud provider guides, and every latency, scale and
      failover figure. Metrics endpoints now follow `ovnkube.sh` (cluster
      manager 9411, `ovnkube-controller` 9410, OVN 9476, OVS exporter 9310, on
      the node IP). Nothing was run against a live cluster; each agent's list
      of statements taken from OVN behaviour or upstream design pages, not from
      this repository's code, is under "Known wrong content" below.
- [x] `traffic-flows/ovn_kubernetes_traffic_flows.md` (the MicroShift walk) deleted with
      its nav entry; `design/traffic-flows.md` covers the subject.
- [ ] Push, when asked.

### Noticed while writing the R2 pages

Documented as coded; each needs a maintainer's look.

- Route import `subscribe`: the link-event goroutine resets `c.tables` without
  holding the lock when the channel closes; possible data race.
- EgressQoS: the spec is validated after the old QoS rows are removed, so an
  update that fails validation leaves the namespace without QoS rows.
- VTEP: node creations are filtered out, so a new node without the VTEP
  annotation leaves a stale `Accepted=True`; `Managed` mode (the API default)
  is not implemented.
- Managed BGP: with managed routing only on CUDNs, the controller is not
  created unless `frr-namespace` is set, and the Helm chart only writes the
  `[bgp-managed]` section for the default network case.
- UplinkState zone controller: one failing network aborts the loop over the
  remaining networks until the retry.
- `features/cluster-egress-controls/egress-qos.md` says rules without a pod
  selector share the namespace address sets; the code creates one per rule.
- `go-controller/pkg/crd/AGENTS.md` does not list `uplink/` in its CRD table.
- The e2e coverage column of the coverage matrix is a mapping of feature labels
  to controllers kept in `controllers.yaml`; it says a labelled suite exists,
  not that a CI lane runs it.

### Possible product bugs noticed while reading the code

Documented as coded; nothing in `go-controller/` was changed. Each needs a
maintainer's look and, if confirmed, its own issue.

- EgressFirewall `sync`: the stale-ACL predicate uses `ruleIdx > len(ef.Spec.Egress)`,
  so the ACL whose index equals the new rule count is not selected when one rule
  is removed from the end. The rule limit check (`i > 8000`) admits 8001 rules.
- NetworkQoS `repair.go`: the QoS predicate looks inverted, so startup repair
  may never delete stale QoS rows, only address sets.
- `udnenabledsvc`: `fullResync` builds a zero-length slice and then `copy`s into
  it, which copies nothing; `syncService` may dereference a nil service when a
  selected service that was never cached is deleted.

- NetworkPolicy `gressPolicy.addPortPolicy` reads `Port.IntVal`, which is 0 for
  a named port, so a rule with a named port appears to match every port of
  that protocol. Highest priority to confirm.
- NetworkPolicy `cleanupNetworkPolicy`: on a `DeleteAddressSet` failure it keeps
  `np.peerAddressSets[i:]`, assigned inside the `range` over the same slice.
- AdminNetworkPolicy: subjects and peers are resolved only on the default
  network; an update to a priority above 99 may leave the old ACLs programmed
  while the status says `SetupFailed`.
- EgressService zone repair (`egressservice_zone.go`, `lrpICPredicate`): remote
  endpoints are appended to the Local slice and stored as the Remote one.
- EgressIP `ensureDefaultNoRerouteNodePolicies`: the "address set not found"
  error prints the EgressService set name twice.
- Services `_getLBsCommon` (`loadbalancer.go`): the UDN group filter uses
  `HasPrefix(item.Name, netInfo.GetNetworkName())`, but group names use the
  scoped prefix, so `blue` also matches `blue2_...` and names with `-` or `/`
  never match.
- Services `repair.runBeforeSync` deletes UDN-enabled-service routes from the
  gateway router for Layer 2 networks while the add and cleanup paths use the
  cluster router name.
- Services node tracker: a change to any node's tracked annotations re-queues
  every Service, although only the local node feeds the builders.
- `gateway_nftables.go` (existing FIXME): `initGatewayNFTables` runs only with
  NodePort enabled but also backs `internalTrafficPolicy: Local`.
- `PodRequest.deletePort` only logs `ovs-vsctl del-port` and link delete
  failures, so CNI DEL succeeds with the OVS port left behind.
- `updateClusterRouterStaticRoutes` (existing FIXME): stale routes stay when the
  gateway router port IP changes. `syncPods` carries a "TBD" on a startup race
  in IP reservation.
- `ovnkube_controller_udn_nbdb_programmed_duration_seconds` is registered on the
  OVN registry (port 9476). Three NetworkPolicy and pod selector latency
  histograms are registered and never recorded.
- AdminNetworkPolicy controller (`admin_network_policy_controller.go`): the
  Node cache sync check is set from the Pod informer
  (`anpNodeSynced = podInformer.Informer().HasSynced`), so the controller can
  start before the Node cache has synced. Confirmed in the code.
- Small: `ensureTransitSwitch` does an unused `GetLogicalSwitch`;
  `setupPMTUDNFTChain` drops the underlying error; the cluster manager copies
  the reachability closure for EgressService ("ugly hack" TODO), so probing is
  duplicated; a duplicated comment line on `NADExternalID` in `types/const.go`.

### Known wrong content that the validators do not catch

The list from the citation pass is cleared by the prose audit above. What is
left:

- Statements the audit took from OVN behaviour or upstream design pages, not
  from this repository's code: backend selection hashing, hairpin SNAT and
  reject on empty backends; `ovn-installed` handling by ovn-controller and
  northd setting `up`; the "+1000" northd ACL priority offset; VLAN handling at
  a localnet port; the EgressService return path; the breth0 flows that drop
  non-SNATed EgressIP traffic; the host to ClusterIP path. Example command
  outputs are illustrative, and which container ships `nft`, `ip`, `ovs-ofctl`
  and `curl` was not checked.
- Not pinned down: the cluster router policy or route that sends UDN traffic to
  the gateway router; whether EgressIP on a Layer 2 primary UDN is supported
  (the code handles it, the upstream feature page says no); the order of the
  pod annotation write and the LSP creation (two C4 pages show opposite
  orders).
- Controller pages, outside the sections audited: troubleshooting scenarios and
  log samples; environment variable tables on `default-network-controller.md`
  and `services-controller.md`; pod label selectors such as
  `-l app=ovnkube-cluster-manager` (the Helm label is
  `name: ovnkube-control-plane`); "Author", "Document Control" and "Last
  Updated" blocks; `udn-layer3-network-controller.md` calls the type
  "Secondary network".
- `egressservice-zone`: the startup repair specs are under `XContext` and do
  not run. `test/e2e/admin_network_policy.go` has no specs.
- Upstream pages that predate the import are out of scope and were not
  audited or edited (decision 2026-12-02).

## R3 work

Started 2026-12-02. Gate G3: one make target rebuilds the ontology from the
code and a local drift check passes. Met locally on 2026-12-02:
`make -C docs/ontology ontology check test` regenerates with no diff, reports
0 problems (3,800 triples, 116 classes, 142 properties, 56 controllers, 13
CRDs) and passes 209 tests. The Makefile needs the pinned packages in
`ontology/requirements.txt`. No Cypher has run against a real Neo4j; all
loader and validation tests use fake drivers.

- [x] One schema namespace: `ontology/schema/core.ttl` replaces `base.ttl`,
      `udn-runtime.ttl` and `runtime-kg/schema/runtime-ontology.ttl`. The
      `runtime:` and `udn:` classes and properties are merged into `ovnk:`;
      unsourced properties (latency, throughput, test coverage, iptables
      rules, stability) are gone. Every class and property has a label and a
      comment. Cypher labels and relationship types of the must-gather
      extractors are declared with `ovnk:neo4jLabel` / `ovnk:neo4jRelationship`.
- [x] Controllers generated from `controllers/controllers.yaml`
      (`generate_controllers.py`): 47 documented plus 9 reconcilers and helpers
      without a page. The registry has a `runs_in` list, set from the code on
      `node-controller` (zone, cluster manager), `apbroute-external-controller`
      (zone, node), `nad-controller` and `network-controller` (all three).
      Undocumented `Controller` symbols are named after their package
      (`ctrl:routemanager`).
- [x] CRD individuals generated from the CRD manifests and Go API packages
      (`generate_crds.py`, 13 kinds).
- [x] NBDB and SBDB table classes generated from the libovsdb models
      (`generate_ovn_tables.py`, 39 each; Southbound name clashes get an `SB`
      prefix).
- [x] Hand-written parts checked against the code: `ovn-topology.ttl` (69 roles
      with name patterns and source files; 21 of 40 old roles removed, the
      `rtos-`/`stor-` ports were swapped), `traffic-flow.ttl` (22 flows linked
      to their pages; EVPN and external gateway flows dropped for lack of a
      page), `controller-relations.ttl` (new, every relation re-derived from
      the code; watches for all documented controllers except route import,
      which has no informer).
- [x] `make -C docs/ontology ontology` rebuilds everything; `make -C
      docs/ontology check` fails on drift, parse errors, undeclared terms,
      dangling references, missing labels, old namespaces, missing paths and
      undeclared extractor labels.
- [x] Runtime tooling: one pipeline (must-gather extractors, `parse_must_gather.py`,
      `load_to_neo4j.py` with `--dry-run`), one Neo4j schema generator
      (`schema/import_ontology_schema.py`), one validation system
      (`queries/validation/`, read-only; 9 checks enabled, 10 disabled with a
      reason). The live extractors, `link_runtime_graph.py` and
      `controller_inference.py` stay as reference for the R4 port. Deleted:
      `ingestion/`, `neo4j/`, `tools/`, deployment and infra code, the
      Dockerfile, `validation_engine.py` and `validate_traffic_flows.py` (the
      two `shell=True` users), older live extractors, 15 graph files at the
      ontology root, the superseded ontology scripts. Python under
      `runtime-kg/` went from about 22,500 to 12,600 lines.
- [x] One requirements file, `ontology/requirements.txt`, with exact pins.
- [x] Tests: 206 pass (86 before R3). Fixed on the way: the loader sent the
      cross-reference Cypher as one multi-statement call, and the validation
      CLI crashed on start.

- [x] Review after the model change (2026-12-02): the R3 items above were
      re-checked against the code and the roadmap. Fixed in the review: the
      CSR approver runs in a fourth process, `ovnkube-identity`
      (`ovnk:OVNKubeIdentity`, `ovnk:IdentityController`), and every
      controller now has `runsIn` (the registry requires `runs_in` on
      undocumented reconcilers and helpers); helpers are labelled
      `package.Symbol`; generated table classes have comments and the check
      no longer exempts them; generated, hand-written and query files open
      with `ABOUT:` lines; `controllers/networkmanager/nad-controller.md` now
      states which NADs `OnNetworkRefChange` ignores. Check: 0 problems
      (3,800 triples, 116 classes); 209 tests pass.

Open after R3, for R4 or a decision:

- Instance IRIs in the live extractors and sample graphs still use
  `http://ovn-kubernetes.io/runtime#`; only classes and properties moved.
- `controller_inference.py` maps about 30 controller names that are not
  registry slugs.
- `validation-queries/` is kept as reference without a runner;
  `invariants/orphaned-lsps.json` still carries an `auto_fix` `lsp-del`
  command as inert data.
- Guides and reports under `ontology/` and `ontology/runtime-kg/` still
  describe deleted scripts (`DEPLOYMENT_GUIDE.md`, `TROUBLESHOOTING_GUIDE.md`,
  `UNIFIED_KNOWLEDGE_GRAPH_USER_GUIDE.md`, `RUNTIME_KG_USER_GUIDE.md`,
  `design/ADR-ONTOLOGY-001.md`, `queries/README.md`, `tests/README.md`,
  `validation-queries/README.md`, `validation-queries/unified/README.md`), and
  `testing/` and `deployment/` hold only orphaned guides.
- The 12 reference queries in `runtime-kg/validation-queries/` have no
  `ABOUT:` lines; R4 ports or drops them.

## R3 inputs decided during R2

- The ontology `Controller` class is built from `docs/controllers/controllers.yaml`,
  not from the controller pages as `ontology/scripts/extract_doc_metadata.py`
  does today. A page is an optional description link on a node. The `kind`
  field selects what is modelled: reconcilers and helpers become nodes (helpers
  own host state the runtime graph imports), wiring, clients and database
  models do not.
- `NodeController` and the trackers run in more than one process (cluster
  manager and zone; the trackers also in ovnkube-node). The registry has one
  tier per entry, so R3 needs a way to express "runs in" as a list.
- The node controller page and the tracker section list the verified
  registration and notification relationships to seed the ontology.

## Commit split

Decided on 2026-11-30: everything stays together on one branch,
`docs/ontology-import`, and the import is split into commits at the end rather
than into separate pull requests. The planned commit boundaries, with added
lines against master after the R0 cleanup:

| # | Content | Lines |
| --- | --- | --- |
| 1 | `architecture/`, `traffic-flows/`, `templates/`, navigation in `mkdocs.yml` | about 34,000 |
| 2 | `controllers/` | about 50,000 |
| 3 | `api-reference/crds/`, `examples/`, `migration-guides/` | about 15,000 |
| 4 | `testing/` and `scripts/` | about 23,000 |
| 5 | `ontology/` | about 163,000 |
| 6 | `planning/` | about 63,000 |

## Decisions

All settled on 2026-11-30.

- **Ontology and knowledge graph tooling:** stays on this branch with the rest,
  as its own commit.
- **Planning papers:** stay on this branch with the rest, as their own commit.
- **Knowledge graph pipeline:** the must-gather path survives, with the
  live-cluster linking step ported onto it (R3 and R4).
- **CI integration:** end of the queue. No phase adds or changes a workflow.
  Validators and drift checks are built and run locally; wiring them into
  `docs.yml`, and the matching change to the `AGENTS.md` docs rule, happen after
  R4. Gates G1 and G3 are therefore met by a clean local run.
- **Capacity:** the dates assume one engineer at roughly half time.

## Discovered during work

- On 2026-12-01 the working tree was found re-created without symbolic links
  and executable bits (10 links such as `CLAUDE.md` and `docs/governance/*`
  deleted, 113 scripts no longer executable). Both were restored from the index;
  no content was lost. If `git status` shows mode changes or deleted links
  outside `docs/`, restore them before committing.

- The assessment counted 13 unreferenced graph files; the exact count was 19.
- Personal paths appeared in 10 files, not 8.
- `docs/scripts/check_links.py` duplicates `check-links.py` and was only called
  by the deleted fix scripts. Left in place for R1, which consolidates the
  validators.
- Two reports still name a reviewer by GitHub handle
  (`progress/UDN_CONTROLLERS_COMPLETION_SUMMARY.md`,
  `validation/VERIFICATION_REPORT_UDN_CONTROLLERS.md`). Left as is.
- `docs/README.md` still describes "Phase 0, awaiting approval" and directories
  that do not exist. It is excluded from the site; rewrite it in R1.
