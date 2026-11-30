# Documentation Initiative — Working Papers

This directory holds the planning, process and reporting artefacts produced by the
32-week documentation initiative described in
[DOCUMENTATION_ROADMAP.md](roadmap/DOCUMENTATION_ROADMAP.md).

These are **working papers about the documentation effort**, not documentation of
ovn-kubernetes itself. They are intentionally **not referenced from `mkdocs.yml`**
and therefore do not appear on the published site. The user-facing output of the
initiative lives in `docs/architecture/`, `docs/controllers/`, `docs/traffic-flows/`,
`docs/api-reference/`, `docs/testing/`, `docs/examples/` and `docs/migration-guides/`.

**Current status and the active roadmap are in [STATUS.md](STATUS.md).** The plans
listed below are superseded and kept for history.

The layout follows the phase structure defined by the roadmap and schedule.

## `roadmap/` — the plan

The initiative's governing documents: scope, sequencing and risk.

| Document | Purpose |
| --- | --- |
| [DOCUMENTATION_ROADMAP.md](roadmap/DOCUMENTATION_ROADMAP.md) | 8-phase, 32-week plan with per-phase deliverables |
| [DOCUMENTATION_SCHEDULE.md](roadmap/DOCUMENTATION_SCHEDULE.md) | Week-by-week task breakdown and tracking |
| [ARCHITECTURE_REQUIREMENTS.md](roadmap/ARCHITECTURE_REQUIREMENTS.md) | Requirements driving the Phase 1 architecture docs |
| [RISK_ANALYSIS.md](roadmap/RISK_ANALYSIS.md) | Risks, shortcomings and mitigations |

## `standards/` — how documentation is written and reviewed

Phase 1 Week 4 deliverables plus the contributor-facing process.

| Document | Purpose |
| --- | --- |
| [STYLE_GUIDE.md](standards/STYLE_GUIDE.md) | Writing style, structure and terminology |
| [DIAGRAM_STANDARDS.md](standards/DIAGRAM_STANDARDS.md) | C4 and Mermaid diagram conventions |
| [CONTRIBUTING_DOCS.md](standards/CONTRIBUTING_DOCS.md) | How to contribute documentation |
| [DOCUMENTATION_WORKFLOW.md](standards/DOCUMENTATION_WORKFLOW.md) | Authoring and review workflow |
| [PR_REVIEW_CHECKLIST.md](standards/PR_REVIEW_CHECKLIST.md) | Reviewer checklist for documentation PRs |

Reusable page templates live in [`docs/templates/`](../templates/).

## `publishing/` — Phase 7, documentation site and publishing

| Document | Purpose |
| --- | --- |
| [BUILD_GUIDE.md](publishing/BUILD_GUIDE.md) | Building the MkDocs site locally |
| [GITHUB_PAGES_SETUP.md](publishing/GITHUB_PAGES_SETUP.md) | GitHub Pages deployment |
| [GITHUB_PAGES_PREREQUISITES.md](publishing/GITHUB_PAGES_PREREQUISITES.md) | Prerequisites for the Pages deployment |
| [MIKE_DEPLOYMENT_GUIDE.md](publishing/MIKE_DEPLOYMENT_GUIDE.md) | Versioned deployments with `mike` |
| [VERSIONING_STRATEGY.md](publishing/VERSIONING_STRATEGY.md) | Documentation versioning policy |
| [DOCUMENTATION_SHOWCASE.md](publishing/DOCUMENTATION_SHOWCASE.md) | Marp slide deck presenting the initiative |
| [BUILD_PRESENTATION.md](publishing/BUILD_PRESENTATION.md) | How to render the slide deck |
| [PRESENTATION_README.md](publishing/PRESENTATION_README.md) | Slide deck overview and usage |

`build-presentation.sh` renders the deck. Its PDF/HTML/PPTX output is generated on
demand and git-ignored — never commit it.

## `automation/` — Phase 8, continuous maintenance

| Document | Purpose |
| --- | --- |
| [PRE_COMMIT_HOOKS.md](automation/PRE_COMMIT_HOOKS.md) | Documentation pre-commit hooks |
| [VALIDATOR_CONFIGURATION.md](automation/VALIDATOR_CONFIGURATION.md) | Linter and validator configuration |

The scripts themselves live in [`docs/scripts/`](../scripts/).

## `progress/` — execution reports

Week, month and phase completion summaries produced while the initiative ran,
including [WEEK1_SUMMARY.md](progress/WEEK1_SUMMARY.md),
[MONTH_PROGRESS_FINAL.md](progress/MONTH_PROGRESS_FINAL.md) and the
per-phase completion summaries.

## `validation/` — verification reports

Accuracy, link-health and against-cluster validation reports, including
[DOCUMENTATION_HEALTH.md](validation/DOCUMENTATION_HEALTH.md),
[DOCUMENTATION_QUALITY_AUDIT.md](validation/DOCUMENTATION_QUALITY_AUDIT.md),
[VALIDATION_REPORT.md](validation/VALIDATION_REPORT.md) and the
`*_CLUSTER_VALIDATION.md` reports that check documented behaviour against a
live cluster.

## `retrospectives/` — per-phase retrospectives

One retrospective per phase (1 through 8), plus the Phase 7 navigation design
and weekly summaries.

## `revision/` — the follow-up revision project

Plans, audits and reports from the pass that revisited and corrected the
documentation after the initial 32 weeks. See
[revision/README.md](revision/README.md).
