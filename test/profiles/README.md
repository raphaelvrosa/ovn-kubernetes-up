# E2E lanes

A lane is a kind cluster with certain settings and the test suites that run on
it. Each file here is a profile, which defines one lane of our CI. The suites are defined in
[`test/suites.yaml`](../suites.yaml).

`test/lane` is a small Go tool that reads both. CI uses it to build the job
matrix, set the environment of each job and run the suites. Local runs use it
the same way.

## Add or change a lane

Add a file here, or edit one. The file name is the name of the lane, its CI job
`e2e (<name>)`, its artifacts and its reports.

```yaml
# Say here why the lane exists, if it is not obvious.
cluster:
  gateway-mode: local
  ip-family: dualstack
  multi-network: true
  no-overlay: true
  no-overlay-managed-routing: true
  no-overlay-outbound-snat: true
  route-advertisements: true
suites: [serial, disruptive]
```

- **`cluster`** lists the settings of the cluster. `gateway-mode` and `ip-family`
  are required. The others are off, or at the default of the kind setup, unless
  the profile sets them. `test/lane/settings.go` has the full list, with the
  variable each one sets.
- **`suites`** are the suites the lane runs, in order. A lane stops at the first
  suite that fails.
- **`split`** replaces `suites` when they take too long for one job. It names a
  split in `test/suites.yaml`, which runs the lane as several jobs named
  `e2e (<lane>/<job>)`, each on its own cluster.

- **`ci-job`** names the CI job that runs the lane, `e2e` unless it is set. The jobs
  `upgrade` and `dualstack-conversion` have steps of their own between the cluster
  setup and the suites, so `run-lane` cannot run their lanes. A lane of
  `performance`, in `.github/workflows/performance-test.yml`, has only cluster
  settings, since the workflow runs its own workloads.

Then run `make -C test check-lanes`. It needs no cluster, and CI runs it too. It
fails when:

- a profile or `test/suites.yaml` has an unknown key, setting, suite or split;
- a suite selects no spec on a lane that runs it;
- an entry in the `focus` of a suite matches no spec on any lane;
- the jobs of a split miss a spec of the lane, or run one more than once.

## Add a suite or split a lane

Both are in `test/suites.yaml`, whose comments describe the fields.

- **Add a suite** under `suites`. It selects specs by label. Add the suite to the
  profiles that run it. Use `focus` only when a label is not possible.
- **Keep specs out of the other suites** by adding their label under `opt-in`.
  Those specs then run only in suites that `include` the label.
- **Split a suite** by giving it `parts`, and listing the parts as jobs under
  `splits`. Every lane that uses the split follows.

## Add a cluster setting

Add a line to `settings` in `test/lane/settings.go`, with the variable that the
kind setup reads. If specs need to know the setting, also add it to
`test/e2e/deploymentconfig`; see the
[testing guide](../../docs/developer-guide/testing.md).

## Run a lane locally

```shell
make -C test list-lanes
make -C test list-specs LANE=<lane>   # list the specs it selects, without a cluster
make -C test print-env LANE=<lane>    # print its environment
make -C test run-lane LANE=<lane>     # run it on a kind cluster
```

`run-lane` needs `kind`, `kubectl` and `helm`, and the upstream suites also need
`e2e.test` and `ginkgo`. It does not install them, and stops when one is missing.
`make -C test install-tools` installs the versions CI uses in `/usr/local/bin`,
with `sudo`.

`LANE` can also be one job of a split lane, as in
`LANE=network-segmentation-shared-ipv6/core`. Narrow a run or a listing with:

- **`SUITE`**, one suite of the lane;
- **`WHAT`**, a Ginkgo focus within it. It applies to `test/e2e` suites only, and
  needs `SUITE` when the lane runs more than one of them. It cannot narrow a
  part that is defined by a focus of its own.

`list-specs` uses Ginkgo's dry run, which does not execute spec bodies. It
therefore includes specs that call `ginkgo.Skip` at run time, but not those whose
`requires` labels the lane does not meet. It does not list the upstream suites.
`make -C test find-lanes WHAT=<regexp>` does the reverse: it prints the lanes that
select a spec.

`run-lane` creates the kind cluster `ovn` when there is none, and records which
lane it is for.

- **The same lane**, or another of its jobs, reuses the cluster.
- **A different lane** stops, since the cluster settings differ. Delete the
  cluster with `kind delete cluster --name ovn` first.
- **A setup that did not finish** also stops until the cluster is deleted.
- **A cluster created some other way** is used with a warning, because the tool
  cannot check its settings.

The cluster uses the lane's image if it is already loaded, and one built from
source otherwise. A reused cluster keeps the image it was created with.

`make -C test test-lane LANE=<lane>` runs only the suites, on the cluster of
`KUBECONFIG`. CI uses it after its own cluster setup. With `STAGE=<name>`, the
reports of several runs of a lane stay apart, as after each stage of an upgrade.

The traffic flow lane runs `traffic-flow-tests.sh`, which uses CI's `/mnt/runner`
workspace and sets up only once per cluster. Locally it needs that directory to
be writable. Before a repeat run, delete the cluster and remove
`/mnt/runner/kubernetes-traffic-flow-tests`.
