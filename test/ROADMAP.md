# E2E test organization roadmap

**Goal:** a developer adds a spec, lane, shard or job by declaring it in one
place, and CI fails when the declaration is wrong.

- **Baseline:** [#7470](https://github.com/ovn-kubernetes/ovn-kubernetes/pull/7470)
- **Tracking issue:** [#7266](https://github.com/ovn-kubernetes/ovn-kubernetes/issues/7266)
- **Working branch:** `ci/e2e-organization`, stacked on #7470
- **Last updated:** 2026-12-07

## Where we start

#7470 fixes the timeouts and the Serial coverage, defines the 39 e2e lanes as
profiles, and shards the long ones into 67 jobs. What stays hardcoded:

| Problem | Where |
|---|---|
| What a lane runs is written three times | `test.yml` (`if` chain), `run-profile.sh` (`case`), `lane-env.sh` (shards, timeouts) |
| `target` picks the tests and also changes the cluster | `lane-env.sh`, for example the `-dynamic` suffix |
| `WHAT` is a focus, a suite name or a label, depending on its value | `e2e-cp.sh` |
| A dry run cannot see what a spec requires | `ginkgo.Skip` in spec bodies |
| Some settings are read from the environment, which other providers cannot answer | helpers in `test/e2e` |
| Other jobs do not use profiles | upgrade, dual-stack conversion, performance, DPU |
| Nothing fails when no lane runs a spec | `e2e-report-summary.sh` only reports |

Measured on run 47541028483 and, for master, run 47454597968:

| | Master | #7470 |
|---|---|---|
| Whole ovn-ci run | 198 min, without the upgrade jobs | 135 min, with them |
| All e2e jobs done after | 198 min | 85 min |
| Specs run, of 1,193 | 1,085 (run 47004977523) | 1,087 |

## Schedule

Today is 2026-12-07. The dates are estimates for one person and assume no work
from December 24 to January 3. Upstream review time is not included, and a step
opens upstream only after the steps it depends on have merged.

| Step | Target dates | Depends on |
|---|---|---|
| 0. Merge #7470 | Dec 7 – 18 | maintainer review |
| 1. Define each suite once | Dec 8 – 18 | 0 to open upstream |
| 2. Make coverage a check | Dec 21 – 23, Jan 4 – 8 | 1 |
| 3. Declare what a spec requires | Jan 11 – 22 | 1 |
| 4a. Upgrade and dual-stack conversion jobs on profiles | Jan 25 – Feb 5 | 1 |
| 4b. Performance job on profiles | Feb 8 – 19 | 4a |
| 5. Finish the documentation | Feb 22 – 26 | 1 – 4 |

## Step 0: merge #7470

- [ ] CI is green, or fails only on known flakes such as #7431.
- [ ] Maintainers have reviewed it. No more scope is added.

**Outcome:** the baseline is on master.

## Step 1: define each suite once

- [x] Write a small Go tool in its own module under `test/`, so the matrix job
      does not build the e2e suite. It replaces `e2e-matrix.sh`, `lane-env.sh`
      and `run-profile.sh`.
- [x] Add a suites file. Each suite has its selection, number of workers,
      timeout and shards.
- [x] Change profiles to explicit cluster settings plus the suites they run. A
      suite name never changes the cluster.
- [x] Reject unknown keys, unknown suites and lanes that select no spec.
- [x] Make CI and local runs call the same runner. Remove the `if` chain from
      `test.yml`.
- [x] Add `SUITE` to pick a suite, and make `WHAT` a plain Ginkgo focus.
- [x] Update the callers of the old `WHAT` values, such as the DPU workflow, in
      the same change.
- [x] Update the "add a lane" and "add a shard" documentation.
- [x] Install the tools with a command of their own, not when a lane runs.
- [x] Run a lane on a local cluster: `serial-shared-ipv4`, both suites.
- [ ] Run all the lanes in CI.

**Before the scripts are deleted,** compare old and new for every lane and
shard: the same matrix, environment and selected specs. Explain any difference
in the commit message.

Compared on 2026-12-07 for 39 lanes and 67 jobs: the matrix, the cluster settings
and the selected specs are the same.

**Outcome:** adding a lane changes one profile, and adding a shard changes only
`test/suites.yaml`.

## Step 2: make coverage a check

- [x] List the 106 specs that no lane runs, each with a reason.
- [x] Fail CI when a spec that is not on the list runs nowhere, and when a
      listed spec does run. Do not fail when a lane's report is missing because
      the lane itself failed.
- [x] Match specs without their labels, so a new label does not break the list.
- [x] Run the two managed routing specs, in a `no-overlay` suite on the managed
      lane. They were out of date, because nothing ran them.
- [x] Document the check for authors of new specs.

**Outcome:** a spec that runs nowhere cannot merge unnoticed.

## Step 3: declare what a spec requires

**3a. Settings through the deployment config.** #7470 moves five settings behind
`IsConfigurationEnabled()`.

- [x] Move the settings that OpenShift does not set: dynamic UDN allocation,
      NetworkQoS, hybrid overlay, the isolation mode and the packet size check.

The gateway mode, network segmentation and the DNS name resolver stay in the
environment. OpenShift sets those variables, and its deployment config answers
`false` for a setting it does not know, so moving them would silently skip specs
there.

**3b. No labels on the specs OpenShift runs.** Its test extension builds a test's
name from all its Ginkgo labels, and runs only the names listed in
`openshift/test/tests.go`. A new label would rename and drop a spec. We do not
change the extension, so the specs on that list, 219 today, get no new label.

**3c. Requirement labels.**

- [x] Start with gateway mode and IP family, as a trial.
- [x] Add one shared check that skips a spec when the cluster does not meet its
      `Requires:` labels, so the labels also work outside our lanes.
- [x] Derive each lane's label filter from its cluster settings.
- [x] Add a command that lists the lanes that run a given spec.
- [x] Convert the other skips that depend only on a declared setting. These keep
      `ginkgo.Skip`: the specs that OpenShift runs, skips that read the cluster,
      such as managed routing, and the checks for the DPU simulator.

**Outcome:** a dry run answers "which lanes run my spec?", except for the specs
that keep a `ginkgo.Skip`.

## Step 4: move the other jobs to profiles

- [x] **Upgrade jobs:** two profiles, and two suites that list their specs by name
      once. `check-lanes` fails when a name matches nothing. Each gateway mode runs
      as three jobs by suite, each with both stages: about 61 minutes instead of
      121, by the times of three CI runs.
- [x] **Dual-stack conversion:** a profile, and two suites.
- [ ] Measure the upgrade jobs in CI.
- [x] **Performance:** two profiles with the cluster settings. The workloads and the
      Prometheus setup stay in the workflow.

The DPU workflow keeps its own settings. The DPU simulator creates its clusters, so
a profile would describe a cluster that we do not create, and would set variables
that are not set there today, which changes the specs that run.

**Outcome:** every job that creates a cluster with our kind setup takes its settings
from a profile,
and a whole run takes less than the 135 minutes of #7470.

## Step 5: finish the documentation

Each earlier step updates the documentation it affects. This step joins it up.

- [x] Write one contributor page, `docs/developer-guide/testing.md`, with a recipe for
      each change: a spec, a lane, a suite, a setting and a job.
- [x] Give the other pages one job each, and link instead of repeating.
- [x] Generate the tables of lanes, suites and settings, and check in CI that they are
      current. The feature labels stay in `test/e2e/feature`, without a table.
- [ ] Ask a maintainer to update `AGENTS.md`, which describes tracing a spec to
      its lane by hand. `make -C test find-lanes` does that now.

**Outcome:** someone new to the project can add a spec using that page alone.

## Later

- [ ] Run the 23 specs marked "Gap" in `test/uncovered.yaml`. They need:
      no-overlay with EVPN (12), node migration with IPv6 (6), the ICMP bypass for
      network policies (3) and the DNS name resolver on user defined networks (2).
      The last two may only need a setting on a lane that exists.

## Alongside, when there is time

- [ ] Build the e2e test binary once per run, instead of once per job.
- [ ] Shorten the cluster setup of each shard. Shards cost about 13% more runner
      time than other PRs use today.

## How we know it worked

| To add | A developer changes | CI checks |
|---|---|---|
| A spec | The Go file, with feature and requirement labels | At least one lane runs it |
| A lane | One profile | Valid keys and suites, and it selects specs |
| A shard | `test/suites.yaml` | Every spec runs exactly once |
| A job | A profile, plus a short workflow entry if it has special stages | The same as a lane |

Every step must also keep these true:

- No lane loses a spec it ran before, compared lane by lane on CI reports.
- The names on the downstream list still match our specs.

## Decisions

| Date | Decision |
|---|---|
| 2026-12-07 | Replace the three lane scripts with a Go tool |
| 2026-12-07 | Use the deployment config for settings first, then `Requires:` labels |
| 2026-12-07 | Make no downstream change: the specs OpenShift runs get no new label, and the settings it sets stay in the environment |
| 2026-12-07 | Leave the 23 specs marked "Gap" for later |
| 2026-12-07 | Keep the settings of the DPU workflow where they are |
| 2026-12-07 | Each step is its own upstream PR, after #7470 |
