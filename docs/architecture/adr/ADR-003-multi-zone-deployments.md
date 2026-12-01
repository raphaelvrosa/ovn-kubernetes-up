---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# ADR-003: Multi-Zone Deployment Guide

**Status**: Not applicable. Multi-node zones are not supported, so there is
nothing to deploy or configure.

Every OVN-Kubernetes cluster is already a multi-zone deployment in the OVN
sense: each node is one zone (see
[ADR-002](ADR-002-zone-configuration-strategies.md)). What earlier versions
of this page described — grouping several nodes into a zone with a zone node
label, RAFT-clustered per-zone databases, a zone ConfigMap and designated
database leader nodes — does not exist in the code, the container image
entrypoint (`dist/images/ovnkube.sh`) or the Helm chart.

## What is true today

- **Zone membership**: fixed, one node per zone, zone name = node name. The
  `--zone` flag is deprecated and ignored.
- **Databases**: one standalone `nb-ovsdb` and `sb-ovsdb` container per node
  in the `ovnkube-node` pod, reached by the other containers through local
  Unix sockets. No RAFT, no leader election between database servers.
- **Deployment**: the Helm chart with `values-single-node-zone.yaml` (or
  `values-single-node-zone-dpu.yaml` for DPUs). KinD clusters created with
  `contrib/kind.sh` use the same layout.
- **Adding or removing a node**: no zone configuration is involved.
  `ovnkube-cluster-manager` allocates the node's subnet, node ID, join and
  transit switch addresses as node annotations; every other node's
  `ovnkube-controller` then adds a remote chassis, a remote transit switch
  port and static routes for it, and removes them when the node is deleted
  (`ZoneInterconnectHandler` and `ZoneChassisHandler` in
  `go-controller/pkg/ovn/zone_interconnect`).

## Checking a cluster

```bash
POD=<ovnkube-node pod of a node>

# standalone database: the command reports that the server is not clustered
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-appctl -t /var/run/ovn/ovnnb_db.ctl cluster/status OVN_Northbound

# one tstor- port per node; the local one has type router, the others type remote
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- ovn-nbctl lsp-list transit_switch

# local chassis plus one remote chassis per other node
kubectl -n ovn-kubernetes exec $POD -c sb-ovsdb -- ovn-sbctl show
```

## Related

- [ADR-001: Interconnect Mode Only](ADR-001-interconnect-mode-only.md)
- [ADR-002: Zone Configuration Strategies](ADR-002-zone-configuration-strategies.md)
- [Topology](../topology.md)
- [design/architecture.md](../../design/architecture.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
