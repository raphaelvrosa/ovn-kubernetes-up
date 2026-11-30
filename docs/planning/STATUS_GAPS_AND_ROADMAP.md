# OVN-Kubernetes Ontology Documentation Initiative: Status, Gaps and Roadmap

2026-11-30

## Summary

The branch delivers a large body of content but no working process around it: none of the three plans reflects what was executed, and none of the claimed automation exists in this repository.

- **Plans are not up to date.** The master schedule still reads "Not Started, 0%" for all 8 phases while the retrospectives call all 8 complete. The revision schedule reads "Phase 0 in progress, 0%" while its own audit says 65%. The runtime knowledge graph has reports on the same day saying 77%, 85% and 100%.
- **Documentation is broad but drifted.** 91 reference pages exist. 16% of cited Go files are missing, 25% of function names shown in code blocks do not exist in the code, and 2 of 13 CRDs and about 20 controllers have no page.
- **Ontology is real but hand-maintained.** About 2,000 statements, 38 controllers and 11 CRDs. Almost half of its distinct package paths (13 of 27) are wrong and nothing regenerates or checks it.
- **Knowledge graph was built twice and finished neither time.** Two overlapping pipelines, four Neo4j loaders, and the only real-sample run loaded 0 OVN entries. Phases 3 and 4 and all LLM integration have no code.
- **Automation is absent.** 25 scripts with no caller, no pre-commit config, no new CI workflow. The quality metrics in the reports cannot be reproduced.

Three things should happen before anything else: remove the real-cluster hostnames and personal paths from the tree, replace the stale schedules with one status file, and split the import so that reviewers get the published pages separately from the tooling.

## What is on the branch

Branch `docs/ontology-import` is one commit (`ad9324a04`, 2026-11-30) on top of master: 641 files and 430,575 added lines, all under `docs/` plus 108 lines of `mkdocs.yml`. No product code, CI workflow, Makefile or pre-commit configuration changed.

The content was merged from the `ontology` branch of the `ocp/ovn-kubernetes` fork at merge-base `4439fbd8c` (2026-06-04). Most pages were written in April and May 2026, and master has moved 1,318 commits since the merge-base.

| Area | Files | Lines | Published on the site |
| --- | --- | --- | --- |
| `docs/ontology/` (schema, runtime KG toolchain, reports, generated graphs) | 330 | 243,753 | No, excluded |
| `docs/planning/` (roadmaps, schedules, reports, retrospectives) | 132 | 63,018 | No, excluded |
| `docs/controllers/` | 36 | 50,213 | Yes |
| `docs/traffic-flows/` | 28 | 19,016 | Yes |
| `docs/testing/` | 12 | 16,642 | See Gaps |
| `docs/architecture/` (C4, ADRs, features) | 17 | 13,525 | Yes |
| `docs/api-reference/crds/` | 11 | 7,995 | See Gaps |
| `docs/scripts/` (linters, validators, generators) | 25 | 7,212 | Not applicable |
| `docs/migration-guides/` | 10 | 4,076 | See Gaps |
| `docs/examples/` (YAML manifests) | 30 | 3,173 | See Gaps |
| `docs/templates/` | 3 | 1,388 | Not applicable |

The ontology tree is 57% of the import by lines and 12 MB on disk. The planning tree is three plans and roughly 125 status reports about them.

## Plan status

None of the governing plans is up to date. Each was written once and then left while status moved into separate reports, so the plans and the reports now disagree.

| Plan | What the plan itself says | What the reports and the tree say | Up to date |
| --- | --- | --- | --- |
| `planning/roadmap/DOCUMENTATION_ROADMAP.md` (8 phases, 32 weeks) | "Status: Planning", last updated 2026-04-14, all success criteria unchecked | Retrospectives for phases 1 to 8 all say complete, dated April to May 2026 | No |
| `planning/roadmap/DOCUMENTATION_SCHEDULE.md` | Every phase "Not Started, 0%", 66 open checkboxes, start date "TBD" | Same as above | No |
| `planning/revision/REVISION_ROADMAP.md` and `REVISION_SCHEDULE.md` (30 weeks, 2026-06-29 to 2027-01-31) | "Draft", Phase 0 in progress, 0 of 30 weeks | Executed in one session on 2026-06-30. The audit in the same folder says 65%. Later reports say 1R and 3R complete, 5R, 7R and 8R assessed only | No |
| `ontology/RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md` and `RUNTIME_KG_IMPLEMENTATION_PLAN.md` | Two different phase structures (3 phases in section 1.4, 4 in section 6.1). The plan pre-ticks every Phase 1 criterion | Phase 1 built twice, Phase 2 partly, Phases 3 and 4 not started | No |
| `ontology/RUNTIME_KNOWLEDGE_GRAPH_LLM_INTEGRATION.md` | "Design Proposal" | No code | Yes, as a proposal |
| `docs/README.md` | "Phase 0, awaiting approval", describes directories that do not exist | Excluded from the site | No |

By the revision calendar, today is the start of week 23 (Phase 8R), with the knowledge graph phase due on 2026-12-14 and the LLM phase on 2027-01-11. The work that should precede those phases is not done.

### Original eight phases, claimed against measured

| Phase | Claimed | Measured on this branch |
| --- | --- | --- |
| 1. Architecture | Complete, 100% accurate | 17 pages published. The C4 OVN controller page cites 6 files or packages that do not exist, the cluster manager page cites 3 |
| 2. Controllers | 29 of 29, later 38 of 38 | 34 pages. The index still says 29 of 29 and omits 5 of them. About 20 real controllers or sub-controllers have no page |
| 3. Testing | Complete, matrix updated for 38 controllers | 12 files, not in the site navigation. The e2e catalog lists 33 test files, the tree has 57. Re-running the generator gives 26 controllers, not 38 |
| 4. Traffic flows | 22 of 22 validated, 100% code verified | 28 pages published. Of 14 line references, 1 is exact today and 8 were at the merge-base |
| 5. API reference | 11 CRDs, 22 examples | 11 of 13 CRDs. All 3 pages checked field by field have errors. 2 of 30 example files fail schema validation. Not in the navigation |
| 6. Ontology | 1,447 triples, complete | Schema and SPARQL scripts exist. The weeks 31 to 32 deliverable (validator, impact analyzer, `ovnk-validate` CLI) was never built |
| 7. Publishing | 3 workflows, CODEOWNERS, versioning | None imported. The repository's own `docs.yml` and `docs-versioning.yml` already build and deploy, with a different versioning scheme from the one the papers describe |
| 8. Automation | 5 linters, 12 hooks, 3 workflows | 25 scripts with no caller. No `.pre-commit-config.yaml`, no lint workflow |

## How it was executed

The work was produced in compressed AI-assisted sessions and verified only by its own reports. The 32 planned weeks ran in April and May 2026. The 30-week revision ran in one day, and its reports cite token budgets as the reason work stopped.

**What holds up**

- Breadth: 91 reference pages across architecture, controllers, traffic flows and CRDs, with a consistent voice.
- Most file references are real: 132 of 158 unique Go paths exist.
- The pod creation flow was exact at the merge-base, so careful pages exist and the drift is recoverable.
- 40 of 42 `k8s.ovn.org` example objects pass the CRD schemas.
- The merged ontology file is in sync with its hand-written sources (248 subjects in both).
- 71 knowledge graph unit tests collect and need no cluster.

**What does not**

- 100 of 398 function names shown in code blocks are not defined anywhere in `go-controller`. Only 6 of them existed at the merge-base, so most were invented, not drifted.
- The three CRD pages checked document status conditions that the code never sets, such as `RoutesAdvertised` and `VTEPReady`. The code sets `Accepted`, and `Degraded` for RouteAdvertisements.
- Reported sizes are unreliable. The EVPN node controller page is reported as "21,800+ lines" and is 809.
- The Phase 8 baseline reports 2,419 errors while its own per-tool figures sum to 1,939. The "23.4% quality score" is the share of errors among findings. The 87.5% health score does not follow from the generator's formula.
- No page records the code commit it was validated against, so drift cannot be measured per page.

### Claimed metrics re-run today

| Check (`docs/scripts`) | Last claimed | Today, 497 files |
| --- | --- | --- |
| Internal links broken | 83 of 1,792 | 292 of 2,953, of which about 24 are in published pages |
| Diagram errors | 1 of 29 | 34 of 203, of which 27 are in pre-existing `docs/design` |
| API example errors | 76 | 107 of 935 |
| Code reference errors | 81 | 108 |
| Coverage | 100% | 12.5%, because the tool looks for `pkg/controller/*/controller.go`, a layout this repository does not use |

Two checks could not be run here. `mkdocs build --strict` fails locally because `mkdocs-material` is not installed, so the commit message's "no warnings" claim is unverified until CI runs. No Turtle file was parsed, because `rdflib` is not installed; all 48 pass a syntactic sanity check only.

## Gaps

The first three gaps block a pull request; the rest decide whether the content can be trusted and kept current.

| # | Gap | Evidence | Area |
| --- | --- | --- | --- |
| 1 | Real-cluster data and personal paths are committed | 3 tracked result files under `ontology/runtime-kg/testing/test-results/` hold 8 AWS internal hostnames and 54 `openshift-*` namespace names. `/home/raprosa/...` appears in 8 files. The `samples/` ignore rule does not cover them because they are already tracked | Hygiene |
| 2 | The import is one 430,575-line commit | 57% is ontology tooling and generated graphs, 15% is status reports. 7 files exceed 500 KB | Hygiene |
| 3 | No single source of status | Three plans, about 125 reports, contradictory completion figures | Planning |
| 4 | Published pages contain invented or stale code detail | 26 missing Go files, 100 undefined function names, line references 1 of 14 exact | Docs |
| 5 | API reference is wrong where it matters | Wrong `connectivity` enum for ClusterNetworkConnect, VTEP CIDR limit given as 2 (code: 20), invented status conditions, Uplink and UplinkState undocumented | Docs |
| 6 | Feature coverage is incomplete | No page in any tree for No-Overlay, KubeVirt, Hybrid Overlay, DPU or Multicast. No controller page for EgressQoS, managed BGP, no-overlay, VTEP or uplink | Docs |
| 7 | 28 imported pages are built but unreachable | All 11 CRD pages, the testing tree, the migration guides and a stale duplicate `ci/ci-docs.md` are in neither the navigation nor the exclude list | Site |
| 8 | Two examples cannot be applied | `clusternetworkconnect/basic-pod-to-pod.yaml` uses fields that do not exist. `edge-computing/low-latency-networking.yaml` sets `transport: NoOverlay` on a UDN | Docs |
| 9 | Automation is not wired and partly broken | No caller for any script. The coverage and sync scripts assume another repository layout. The completeness checker fails 34 of 34 pages against its own template. Two generators overwrite committed files on any invocation | Automation |
| 10 | The standards conflict with this repository's rules | The papers promise lint CI, pre-commit hooks and pytest for docs. `AGENTS.md` says the website is validated by the docs build and manual checks only | Process |
| 11 | The ontology does not track the code | 13 of 27 package paths wrong. 5 cluster manager controllers and 2 CRDs missing. 17 of 39 NBDB tables covered, 8 of 39 SBDB tables. The version label went from 1.2.0 back to 1.1.0 | Ontology |
| 12 | Two ontologies, and the data uses neither | Runtime instances are typed `ovnk:Pod`, `ovnk:LogicalFlow` and others that `base.ttl` never declares. The `runtime:` ontology re-declares the same concepts under another IRI | Ontology |
| 13 | The knowledge graph has two half-finished pipelines | 4 Neo4j loaders, 3 schema generators, 2 validation systems. The newer importer marks must-gather input "NOT IMPLEMENTED YET". The only real-sample run imported 0 OVN entries and scored 0.0 | Knowledge graph |
| 14 | Unsafe auto-remediation default | `validation_engine.py` runs fix commands built from graph data with `shell=True`, and dry-run is opt-in | Knowledge graph |
| 15 | Planned and never started | `ovnk-validate` CLI and impact analyzer, OVS flow and log extractors, real-time phase, all LLM integration, any CI drift check | Knowledge graph |
| 16 | 13 orphaned intermediate graph files | Versioned `.ttl` and `.cypher` files at the ontology root that no doc or script references, about 5.4 MB with their siblings | Hygiene |

## Roadmap

The proposal replaces the 30-week revision plan with five phases over 20 weeks, ordered so that nothing new is built on content that has not been checked against the code.

```mermaid
gantt
    title Proposed roadmap, 2026-12-01 to 2027-04-16
    dateFormat YYYY-MM-DD
    axisFormat %b %d
    section Hygiene
    R0 Mergeable (2 weeks)            :r0, 2026-12-01, 2026-12-11
    G0 safe to open pull requests     :milestone, 2026-12-11, 0d
    section Docs
    R1 Truthful (4 working weeks)     :r1, 2026-12-14, 2027-01-22
    G1 validators green in CI         :milestone, 2027-01-22, 0d
    R2 Complete (6 weeks)             :r2, 2027-01-25, 2027-03-05
    G2 every feature and CRD has a page :milestone, 2027-03-05, 0d
    section Ontology
    R3 One ontology (6 weeks, parallel to R2) :r3, 2027-01-25, 2027-03-05
    G3 ontology rebuilt from code, drift check in CI :milestone, 2027-03-05, 0d
    section Knowledge graph
    R4 Runtime KG (6 weeks)           :r4, 2027-03-08, 2027-04-16
    G4 KIND must-gather import works, LLM go or no-go :milestone, 2027-04-16, 0d
```

| Phase | Dates | Gate |
| --- | --- | --- |
| R0 Mergeable | 2026-12-01 to 2026-12-11 | G0 |
| R1 Truthful | 2026-12-14 to 2027-01-22 (holiday break inside) | G1 |
| R2 Complete | 2027-01-25 to 2027-03-05 | G2 |
| R3 One ontology | 2027-01-25 to 2027-03-05, parallel to R2 | G3 |
| R4 Runtime KG | 2027-03-08 to 2027-04-16 | G4 |

R0 is the only phase that must finish before a pull request; R4 does not start unless G3 holds, because a runtime graph typed against a stale ontology repeats the current problem.

| Phase | Work | Exit criterion |
| --- | --- | --- |
| R0 Mergeable, 2 weeks | Untrack the 3 real-cluster result files and scrub hostnames and personal paths. Delete the 13 orphaned graph files and the one-off fix scripts. Split into pull requests: published pages, examples, tooling. Write one `STATUS.md` and mark the old schedules superseded. Put the 28 unreachable pages in the navigation or the exclude list. Add argument parsing to the two generators | No real-cluster identifiers in `git grep`. Each pull request under 60,000 lines. `mkdocs build --strict` green in CI |
| R1 Truthful, 4 working weeks | Fix the 26 missing paths and 100 undefined function names, replacing line numbers with symbol names. Correct the ClusterNetworkConnect, VTEP and RouteAdvertisements pages and audit the other 8. Fix the 2 invalid examples. Add a "validated at commit" stamp per page. Repoint `validate-code-references.py` and the example validator at this layout and run them in `docs.yml` | Both validators report 0 errors on published pages and run on every docs pull request |
| R2 Complete, 6 weeks | Pages for Uplink and UplinkState, EgressQoS, managed BGP, no-overlay, VTEP, uplink, DPU, multicast, KubeVirt and hybrid overlay. Generate the controller index from the code, not by hand. Regenerate the test catalog | Every row of the `AGENTS.md` feature table and every CRD kind maps to a page. Index count equals the generated count |
| R3 One ontology, 6 weeks, parallel to R2 | Merge the `runtime:` classes into `ovnk:` and declare every type the data uses. Generate CRD individuals from the Go types and NBDB and SBDB classes from the libovsdb models. Fix the 13 package paths. Keep one loader, one schema generator and one validation system. Make auto-fix dry-run by default and remove `shell=True`. Pin `rdflib` in one requirements file | A single make target rebuilds the ontology from the code. A CI job parses it and fails on drift. 71 existing tests pass, plus tests for the kept loader |
| R4 Runtime KG, 6 weeks | Must-gather import on the surviving pipeline, checked on a KIND must-gather that can be committed. Port the 15 validation queries. Decide on the `ovnk-validate` CLI. One-week LLM retrieval spike with a written go or no-go | Import of the KIND sample loads NBDB and SBDB entries and links every pod to its port. Each query has a passing and a failing fixture. LLM decision recorded |

Deliberately out of scope until G4: real-time streaming, admission webhooks, multi-cluster, a web UI and PDF or ebook export.

## Open decisions

Four choices change the shape of R0 and R3, so they should be settled in the first week. My recommendation is first in each.

- [ ] **Where the ontology and knowledge graph tooling lives.** Recommended: keep it out of the first upstream pull request and propose it separately, with an OKEP, since it is a new capability and not documentation. Alternative: a `contrib/` directory or a separate repository.
- [ ] **What happens to the planning papers.** Recommended: keep the three plans and one new status file, and drop the 125 reports from the upstream change, leaving them on the fork branch. Alternative: keep everything under `docs/planning/` as today.
- [ ] **Which knowledge graph pipeline survives.** Recommended: the May must-gather path, because it has the 71 tests and parses directories, with the July linking step ported onto it. Alternative: the July live-cluster path.
- [ ] **Whether the documentation checks become CI.** Recommended: one reference checker added to the existing `docs.yml` job, proposed to maintainers as an explicit change to the `AGENTS.md` docs rule. Alternative: keep them as local tools only.

The roadmap dates assume one engineer at roughly half time with AI assistance, and upstream review of about one week per pull request.
