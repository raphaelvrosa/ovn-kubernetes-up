# ADR-002: Zone Configuration Strategies

**Status**: Implemented. There is one strategy: every node is its own zone.
Zones are not configurable.

This record describes the state of the repository and the commits that led to
it. It is reconstructed from the code and the git history, not from the
original discussion, and contains no performance figures because the
repository holds none for this decision.

## Context

In OVN interconnect a *zone* is one OVN deployment: a Northbound and
Southbound database, `ovn-northd` and the controllers writing to them.
OVN-Kubernetes originally allowed a zone to span several nodes ("multi-node
zones"), selected with a `--zone` option and a `k8s.ovn.org/zone-name` node
annotation, next to the default of one node per zone.

## Decision

Only single-node zones are supported. The zone of a node is identified by the
Kubernetes node name.

## Evidence in the repository

Git history (subjects as committed, 2026):

- `docs: describe single-node-zone topology only` — "Multi-node zones and
  non-interconnect mode are no longer supported";
- `ci, e2e: drop dead multi-node-zone leftovers`;
- `ovn: remove legacy default zone configuration` — the process zone is
  derived from the run mode identity instead of CLI or config;
- `ovn: use node identity for controller locality` — the node name passed to
  the process is the single source of locality; NB_Global zone discovery was
  removed;
- `ovn: remove obsolete node zone annotation` — the `k8s.ovn.org/zone-name`
  annotation is no longer published or consumed;
- `[config] Add zone flag back to avoid breaking existing users` — the flag
  is accepted and ignored.

Current state:

- `--zone` in `go-controller/pkg/config/config.go` has the usage text
  "DEPRECATED; no longer used and ignored. Will be removed in 2 releases."
- `util.OvnNodeZoneName` (`k8s.ovn.org/zone-name`) is kept only so that the
  node admission webhook (`go-controller/pkg/ovnwebhook/nodeadmission.go`)
  tolerates the annotation during upgrades; it may only be set to the node's
  own name.
- `ovnkube-controller` is started with `--init-ovnkube-controller <node name>`
  and treats exactly that node as local. All other nodes are handled as
  remote zone nodes (`DefaultNetworkController.addUpdateLocalNodeEvent()` /
  `addUpdateRemoteNodeEvent()` in `go-controller/pkg/ovn/master.go`).
- The Helm chart only contains the `ovnkube-single-node-zone` and
  `ovnkube-single-node-zone-dpu` node charts.
- `docs/design/topology.md` and `docs/design/architecture.md` state that each
  node is a zone of its own.

## Consequences

- The OVN databases on a node are standalone (no RAFT) and contain the
  logical ports of that node's pods only.
- Per-node objects that the upstream OVN design treats as distributed
  (cluster router, join switch) are in practice node-local; see
  [design/topology.md](../../design/topology.md).
- All pod-to-pod traffic between nodes crosses the transit switch; see
  [Topology](../topology.md#how-nodes-are-interconnected).
- Per-zone status reported in custom resource statuses is per node; the zone
  name shown there is the node name.
- Grouping nodes by rack or failure domain into shared zones is not possible.

## Related

- [ADR-001: Interconnect Mode Only](ADR-001-interconnect-mode-only.md)
- [ADR-003: Multi-Zone Deployments](ADR-003-multi-zone-deployments.md)
- [Zone cluster controller](../../controllers/cluster-manager/zone-cluster.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
