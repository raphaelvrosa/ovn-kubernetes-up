# E2E lane profiles

Each file here defines one lane of the `e2e` job in
`.github/workflows/test.yml`. The file name is the lane's name: it names the
CI job (`e2e (<name>)`), its artifacts and its reports.

- `test/scripts/e2e-matrix.sh` turns the profiles into the job matrix.
- `test/scripts/lane-env.sh <profile>` derives the lane's environment. CI
  appends it to `$GITHUB_ENV`; `test/scripts/run-profile.sh` exports it for a
  local run.

To add a lane, add a profile. To change a lane, edit its profile. A key that
`e2e-matrix.sh` does not know fails the matrix job.

## Format

Flat `key: value` lines, one setting each. Lines starting with `#` are
comments; keep the reason for an unusual lane next to it.

```yaml
target: network-segmentation
gateway-mode: shared
ipfamily: dualstack
disable-snat-multiple-gws: noSnatGW
second-bridge: 1br
cni-mode: privileged
disable-udn-arp-ndp-flood: true
```

## Keys

Valid options are:

```text
target: ["shard-conformance", "no-uplink", "control-plane", "multi-homing", "node-ip-mac-migration",
         "external-gateway", "kv-live-migration", "network-segmentation",
         "network-segmentation-dynamic", "bgp", "bgp-no-overlay", "bgp-no-overlay-dynamic", "bgp-loose-isolation",
         "evpn", "traffic-flow-test-only", "tools", "serial", "bgp-managed"]
        shard-conformance: hybrid-overlay = multicast-enable = emptylb-enable = false
        control-plane: hybrid-overlay = multicast-enable = emptylb-enable = true
        targets ending in "-dynamic" run with dynamic UDN allocation enabled
gateway-mode: ["local", "shared"]
ipfamily: ["ipv4", "ipv6", "dualstack"]
disable-snat-multiple-gws: ["noSnatGW", "snatGW"]
second-bridge: ["2br", "1br"]
cni-mode: ["privileged", "unprivileged"]
num-workers : "<integer value>"
forwarding : ["", "disable-forwarding"]
dns-name-resolver : ["", "enable-dns-name-resolver"]
network-segmentation : ["", "enable-network-segmentation"]
traffic-flow-tests : "<tests range. i.e. 1-24>"
```

Further optional keys: `image_family` (`ubuntu`; Fedora when unset),
`routeadvertisements` (`advertise-default`, `true` or `managed`), `evpn`
(`enable-evpn`), `no-overlay` (`true`, `snat-enabled` or `managed`),
`advertised-udn-isolation-mode` (`loose`), `disable-udn-arp-ndp-flood`
(`true`), `skip-disruptive` (`true`: the Disruptive specs run in their own
final step) and `local-kind-registry` (`true`).


## Shards

A lane whose suites take too long for one job is split into shards:
`shards: core egressip rest cnc` makes the matrix run one job per shard, named
`e2e (<lane>/<shard>)`. What each shard runs is defined once, in the
`shard_filters` table of `test/scripts/lane-env.sh`: the suite it narrows and
the label, file or suite filters `e2e-cp.sh` applies to that suite.

The shards of a lane must together select exactly the specs of the whole lane,
each in one shard only. The `e2e shards` CI job checks every sharded lane with
a Ginkgo dry run; locally:

```shell
make -C test check-shards
test/scripts/run-profile.sh --check-shards <lane>
```

Address one shard as `<lane>/<shard>`, for example
`make -C test run-profile PROFILE=network-segmentation-shared-ipv6/core`.

## Running a lane locally

```shell
make -C test run-profile PROFILE=<name>                    # run the lane on a kind cluster
make -C test run-profile PROFILE=<name> MODE=--list-specs  # list the specs it selects
make -C test run-profile PROFILE=<name> MODE=--print-env   # print its environment
```

`--list-specs` runs each of the lane's `test/e2e` suites through Ginkgo's dry
run (`DRY_RUN=true` in `e2e-cp.sh`) with a stub kubeconfig, so it needs no
cluster. It does not list the upstream shard suites or the specs a spec skips
at run time, such as a `ginkgo.Skip` on the IP family.
