#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright The OVN-Kubernetes Contributors
# SPDX-License-Identifier: Apache-2.0

# Run an e2e lane locally from its profile in test/profiles, the way CI runs
# it, or list the specs the lane would run.
#
# Usage:
#   run-profile.sh <profile>                 create a kind cluster if there is
#                                            none, then run the lane's suites
#   run-profile.sh --print-env <profile>     print the lane's environment
#   run-profile.sh --list-specs <profile>    list the specs the lane's suites
#                                            select, with a Ginkgo dry run and
#                                            no cluster
#   run-profile.sh --check-shards <profile>  check that the lane's shards
#                                            together select exactly the specs
#                                            of the whole lane, once each
#   run-profile.sh --list-profiles           list the profiles
#   make -C test run-profile PROFILE=<name>
#
# <profile> is a profile name or a path to a profile file, optionally followed
# by /<shard> to address one shard of a sharded lane. WHAT narrows a run to one
# control-plane suite or spec, as with "make control-plane".

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PROFILES_DIR="${REPO_ROOT}/test/profiles"

usage() {
  sed -n '/^# Usage:/,/^# <profile>/p' "$0" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

mode=run
case "${1:-}" in
  --print-env) mode=print-env; shift ;;
  --list-specs) mode=list-specs; shift ;;
  --check-shards) mode=check-shards; shift ;;
  --list-profiles)
    for f in "${PROFILES_DIR}"/*.yaml; do
      basename "${f}" .yaml
    done
    exit 0
    ;;
  -h|--help|"") usage ;;
esac

profile=${1:-}
[ -n "${profile}" ] || usage
shard=""
# "<name>/<shard>" or "<path>/<shard>": split off the shard when the rest is a profile.
if [ ! -f "${profile}" ] && [[ "${profile}" == */* ]]; then
  candidate=${profile%/*}
  if [ -f "${candidate}" ] || [ -f "${PROFILES_DIR}/${candidate%.yaml}.yaml" ]; then
    shard=${profile##*/}
    profile=${candidate}
  fi
fi
if [ ! -f "${profile}" ]; then
  profile="${PROFILES_DIR}/${profile%.yaml}.yaml"
fi
if [ ! -f "${profile}" ]; then
  echo "profile not found: ${1}" >&2
  exit 1
fi

if [ "${mode}" = check-shards ]; then
  shards=$(awk -F': *' '$1 == "shards" { print $2; exit }' "${profile}")
  if [ -z "${shards}" ]; then
    echo "$(basename "${profile}" .yaml) has no shards" >&2
    exit 1
  fi
  workdir=$(mktemp -d)
  trap 'rm -rf "${workdir}"' EXIT
  # sort and comm must agree on the collation.
  export LC_ALL=C
  "$0" --list-specs "${profile}" | cut -f2 | sort > "${workdir}/lane"
  for s in ${shards}; do
    "$0" --list-specs "${profile}/${s}" | cut -f2
  done | sort > "${workdir}/shards"
  name=$(basename "${profile}" .yaml)
  # Both lists are multisets: two specs may share a name, and a spec that two
  # shards select shows up as an extra copy.
  missing=$(comm -23 "${workdir}/lane" "${workdir}/shards")
  extra=$(comm -13 "${workdir}/lane" "${workdir}/shards")
  echo "${name}: $(wc -l < "${workdir}/lane") specs in the lane, $(wc -l < "${workdir}/shards") across shards ${shards}"
  status=0
  if [ -n "${missing}" ]; then echo "  in no shard:"; sed 's/^/    /' <<< "${missing}"; status=1; fi
  if [ -n "${extra}" ]; then echo "  in more shards than the lane runs it, or not in the lane:"; sed 's/^/    /' <<< "${extra}"; status=1; fi
  exit "${status}"
fi

lane_env=$("${REPO_ROOT}/test/scripts/lane-env.sh" "${profile}" ${shard:+"${shard}"})
if [ "${mode}" = print-env ]; then
  echo "${lane_env}"
  exit 0
fi

# Export the lane's settings, then the ones CI sets for every lane.
while IFS= read -r line; do
  export "${line?}"
done <<< "${lane_env}"
export OVN_ENABLE_PERSISTENT_IPS=true
export KIND_INSTALL_INGRESS=true
export KIND_ALLOW_SYSTEM_WRITES=true
# Upstream shard suites run on several Ginkgo workers, as in CI.
export PARALLEL=true
export USE_HELM=true

# The control-plane suites of a lane, one WHAT per line in the order CI runs
# them; "*" is the whole suite. Mirrors the "Run Tests",
# "Run ClusterNetworkConnect tests" and "Run Disruptive tests" steps of the
# e2e job in .github/workflows/test.yml.
control_plane_suites() {
  # A shard runs the one suite it narrows.
  if [ -n "${E2E_SHARD_SUITE}" ]; then
    echo "${E2E_SHARD_SUITE}"
    return
  fi
  case "${TARGET}" in
    control-plane|bgp|bgp-no-overlay|bgp-no-overlay-dynamic|bgp-loose-isolation) echo "*" ;;
    multi-homing) echo "Multi Homing" ;;
    node-ip-mac-migration) echo "Node IP and MAC address migration" ;;
    external-gateway) echo "External Gateway" ;;
    kv-live-migration) echo "Kubevirt Virtual Machines|Localnet DHCP IPAM" ;;
    network-segmentation*) printf '%s\n' "Network Segmentation" "ClusterNetworkConnect" ;;
    evpn) echo "EVPN" ;;
    serial|bgp-managed)
      echo "Serial"
      if [ "${SKIP_DISRUPTIVE}" = true ]; then
        echo "Disruptive"
      fi
      ;;
  esac
}

TARGET=$(awk -F': *' '$1 == "target" { print $2; exit }' "${profile}")

if [ "${mode}" = list-specs ]; then
  suites=${WHAT:-$(control_plane_suites)}
  if [ -z "${suites}" ]; then
    echo "${JOB_NAME}: target ${TARGET} runs no test/e2e suite (upstream shards and tools are not listed)" >&2
    exit 0
  fi
  workdir=$(mktemp -d)
  trap 'rm -rf "${workdir}"' EXIT
  # The suite only checks that the current context is a kind one; nothing
  # connects to this server in a dry run.
  cat > "${workdir}/kubeconfig" <<'EOF'
apiVersion: v1
kind: Config
clusters:
- cluster: {server: "https://127.0.0.1:1"}
  name: kind-ovn
contexts:
- context: {cluster: kind-ovn, user: kind-ovn}
  name: kind-ovn
current-context: kind-ovn
users:
- name: kind-ovn
  user: {token: dry-run}
EOF
  i=0
  while IFS= read -r what; do
    i=$((i + 1))
    [ "${what}" = "*" ] && what=""
    DRY_RUN=true KUBECONFIG="${workdir}/kubeconfig" make -C "${REPO_ROOT}/test" control-plane \
      WHAT="${what}" JOB_NAME="${JOB_NAME}-${i}" E2E_REPORT_DIR="${workdir}/${i}" < /dev/null > "${workdir}/${i}.log" 2>&1 || {
        cat "${workdir}/${i}.log" >&2
        exit 1
      }
    jq -r --arg what "${what:-<all>}" '.[] | .SpecReports[]? | select(.LeafNodeType == "It" and .State == "passed")
      | "\($what)\t" + ((.ContainerHierarchyTexts + [.LeafNodeText]) | join(" "))' \
      "${workdir}/${i}/${JOB_NAME}-${i}_report.json"
  done <<< "${suites}"
  exit 0
fi

echo "=== Lane ${JOB_NAME} (target ${TARGET}) ==="
if ! kind get clusters 2>/dev/null | grep -qx ovn; then
  make -C "${REPO_ROOT}/test" install-kind
else
  echo "=== Kind cluster 'ovn' already exists, skipping setup ==="
fi

if [ -n "${TRAFFIC_FLOW_TESTS}" ]; then
  make -C "${REPO_ROOT}/test" traffic-flow-tests WHAT="setup"
fi

case "${TARGET}" in
  shard-conformance) make -C "${REPO_ROOT}/test" shard-conformance ;;
  no-uplink) make -C "${REPO_ROOT}/test" shard-network ;;
  tools)
    make -C "${REPO_ROOT}/go-controller" build
    make -C "${REPO_ROOT}/test" tools
    ;;
  traffic-flow-test-only) ;;
  *)
    if [ -n "${WHAT:-}" ]; then
      make -C "${REPO_ROOT}/test" control-plane WHAT="${WHAT}"
    else
      while IFS= read -r what; do
        [ "${what}" = "*" ] && what=""
        make -C "${REPO_ROOT}/test" control-plane WHAT="${what}" < /dev/null
      done <<< "$(control_plane_suites)"
    fi
    ;;
esac

# Follow-up suites that CI runs in their own steps; skipped when WHAT narrows the run.
if [ -z "${WHAT:-}" ]; then
  # Network policy conformance runs on the IPv4 and dual-stack lanes only.
  if { [ "${TARGET}" = shard-conformance ] || [ "${TARGET}" = control-plane ]; } && [ "${PLATFORM_IPV4_SUPPORT}" = true ]; then
    make -C "${REPO_ROOT}/test" conformance
  fi
  if [ -n "${TRAFFIC_FLOW_TESTS}" ]; then
    make -C "${REPO_ROOT}/test" traffic-flow-tests WHAT="run"
  fi
fi

echo "=== Lane ${JOB_NAME} complete ==="
