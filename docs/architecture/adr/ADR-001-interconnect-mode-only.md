# ADR-001: Interconnect Mode as Default and Only Supported Architecture

**Status**: Implemented. Central mode no longer exists in the code base.

This record describes the state of the repository and points at the commits
that removed central mode. It is reconstructed from the code and the git
history; it is not a transcript of the original design discussion, and it
deliberately carries no benchmark or availability figures because the
repository contains none for this decision.

## Context

OVN-Kubernetes used to support two control plane layouts:

- **Central mode**: one RAFT-clustered pair of OVN Northbound/Southbound
  databases and one `ovnkube-master` for the whole cluster; every node's
  `ovn-controller` connected to the central Southbound database.
- **Interconnect mode**: OVN databases, `ovn-northd` and an
  `ovnkube-controller` per zone, with zones connected through a transit
  switch.

## Decision

Interconnect mode with one zone per node is the only architecture. Central
mode was first deprecated and then removed.

## Evidence in the repository

Git history (subjects as committed):

- merge of pull request #6303, branch `deprecate_central_mode` (May 2026);
- April 2026 series removing central mode from code, images, tests and docs,
  for example `node: remove central-mode branches from core controllers`,
  `dist: remove central-mode ovn-master command from ovnkube.sh`,
  `e2e: remove central-mode coverage`,
  `docs: remove central-mode from design docs`;
- `Remove central mode leftover code` and the merge of pull request #6416
  (May 2026), which also dropped master leader election and the Helm RAFT
  leader alerts;
- `config, tools: remove central-mode remnants` (July 2026): OVN NB and SB
  clients connect only to local Unix sockets.

Current state:

- `docs/design/architecture.md` opens with "OVN-Kubernetes uses interconnect
  mode" and describes no alternative.
- The Helm chart only ships single-node-zone deployments
  (`values-single-node-zone.yaml`, `values-single-node-zone-dpu.yaml`).
- There is no flag to select a mode. The run mode of an `ovnkube` process is
  given by `--init-cluster-manager`, `--init-ovnkube-controller` and
  `--init-node` (`go-controller/pkg/config/config.go`).

## Rationale

The reasons the project documents for the interconnect architecture are listed
in [design/architecture.md](../../design/architecture.md#why-do-we-need-interconnect-mode-in-ovn-kubernetes):
no RAFT and a per-node failure domain for the databases, one Southbound
connection per database instead of one per node, each `ovnkube-controller`
processing mostly node-relevant objects, and database traffic that stays on
the node.

## Consequences

- Every node runs `nb-ovsdb`, `sb-ovsdb`, `ovn-northd`, `ovnkube-controller`
  and `ovn-controller` (containers of the `ovnkube-node` pod). The control
  plane runs only `ovnkube-cluster-manager`.
- OVN database contents differ per node. Debugging a pod means looking at the
  databases of the node that hosts it.
- Features that need a cluster-wide view are split into a cluster-manager part
  and a per-zone part, and per-zone status is aggregated by the cluster
  manager (for example EgressFirewall and EgressQoS status).
- Cross-node connectivity is built by each `ovnkube-controller` in its own
  databases (transit switch, remote ports, remote chassis, static routes); see
  [Topology](../topology.md#how-nodes-are-interconnected).
- The current code contains no migration path from a central-mode cluster.

## Related

- [ADR-002: Zone Configuration Strategies](ADR-002-zone-configuration-strategies.md)
- [ADR-003: Multi-Zone Deployments](ADR-003-multi-zone-deployments.md)
- [Architecture overview](../index.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
