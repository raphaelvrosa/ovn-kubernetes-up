# Documentation, Ontology and Knowledge Graph Initiative: Status

**Last updated**: 2026-12-01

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
| R1 Truthful | 2026-12-14 to 2027-01-22 | In progress, started early | G1: validators report 0 errors locally |
| R2 Complete | 2027-01-25 to 2027-03-05 | Not started | G2: every feature and CRD has a page |
| R3 One ontology | 2027-01-25 to 2027-03-05 | Not started | G3: ontology rebuilt from code, drift check runs locally |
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

### Known wrong content that the validators do not catch

Found while fixing citations; each still needs a rewrite or a decision.

- `traffic-flows/egress-traffic/egressservice.md`: packet tables, NBDB and SBDB
  sections and the EgressIP interaction describe a gateway-router SNAT design
  the code does not have (real: reroute policy to the host management port and
  nftables SNAT on the node).
- `traffic-flows/advanced-flows/network-connect.md`: examples, workflow table and
  diagrams describe a from/to static-route model (real: a connect router per
  ClusterNetworkConnect).
- `traffic-flows/advanced-flows/bgp-routes.md`: workflow tables and the MetalLB
  and failover sections are not audited.
- `traffic-flows/service-loadbalancing/` (`clusterip-flow`, `nodeport-flow`,
  `loadbalancer-flow`, `index`): show a per-node load balancer for plain
  ClusterIP services (real: one cluster-wide load balancer in a group).
- `traffic-flows/pod-lifecycle/` (`index`, `pod-deletion`): `kubectl logs -c
  cni-server` names a container that does not exist.
- `architecture/c4/components/node.md`: iptables and routing examples.
- `architecture/c4/code/egressip-allocation.md`: the high-availability bullets
  and failover times.
- Performance tables on the 11 CRD pages and scalability figures on the C4 code
  pages have no source in the repository.
- Metrics port on controller pages: some say 9410, some dropped the claim; not
  checked against the Helm values.
- The first 650 lines of `controllers/ovn-controller/networkpolicy-controller.md`
  were spot-checked only.
- Passed the validator but prose not read against the code: `architecture/`
  `topology.md`, `gateway-modes.md`, `adrs/`, `features/`, `c4/context.md`; the
  `udn-*` traffic flow pages; `egressip-traffic.md`.
- Pre-existing pages outside the import: `features/bgp-integration/route-advertisements.md`
  has an example the API rejects (`DefaultNetwork` with a CUDN selector);
  `features/bgp-integration/no-overlay.md` overstates CUDN immutability;
  `features/cluster-egress-controls/egress-qos.md` shows old `external_ids`.
- `examples/by-feature/vtep/basic-ipv4-managed.yaml` now uses Unmanaged mode
  (Managed is not implemented) but keeps its file name.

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
