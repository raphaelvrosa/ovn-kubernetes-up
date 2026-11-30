# Documentation, Ontology and Knowledge Graph Initiative: Status

**Last updated**: 2026-11-30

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
| R0 Mergeable | 2026-12-01 to 2026-12-11 | In progress | G0: safe to open pull requests |
| R1 Truthful | 2026-12-14 to 2027-01-22 | Not started | G1: validators green in CI |
| R2 Complete | 2027-01-25 to 2027-03-05 | Not started | G2: every feature and CRD has a page |
| R3 One ontology | 2027-01-25 to 2027-03-05 | Not started | G3: ontology rebuilt from code, drift check in CI |
| R4 Runtime KG | 2027-03-08 to 2027-04-16 | Not started | G4: KIND must-gather import works, LLM go or no-go |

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
- [ ] `mkdocs build --strict` green in CI. It passes locally with the CI toolchain.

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

## Open decisions

- [x] **Where the ontology and knowledge graph tooling lives.** Decided
      2026-11-30: it stays on this branch with the rest, as its own commit.
- [x] **What happens to the planning papers.** Decided 2026-11-30: they stay on
      this branch with the rest, as their own commit.
- [ ] **Which knowledge graph pipeline survives.** Recommended: the must-gather
      path, with the live-cluster linking step ported onto it.
- [ ] **Whether the documentation checks become CI.** Recommended: one reference
      checker in the existing `docs.yml` job, proposed as an explicit change to
      the `AGENTS.md` docs rule.
- [ ] **Capacity.** The dates assume one engineer at roughly half time.

## Discovered during work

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
