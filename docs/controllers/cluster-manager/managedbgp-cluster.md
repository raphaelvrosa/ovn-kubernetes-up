# Managed BGP Cluster Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Cluster-Level (ovnkube-cluster-manager)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-multi-network` and `--enable-route-advertisements`, plus `frr-namespace` set in the `[bgp-managed]` config section

---

## Overview

**Purpose**: For no-overlay networks with `managed` routing, creates and keeps
in place the BGP objects that form an internal full-mesh iBGP fabric between
the cluster nodes: one base `FRRConfiguration` listing every node as a
neighbor, and up to two `RouteAdvertisements` objects that advertise the pod
networks of the managed networks.

The controller does not program FRR or OVN itself. It only writes API objects;
the [Route Advertisements controller](routeadvertisements-cluster.md) consumes
them and generates the per-node `FRRConfiguration` objects that frr-k8s applies.

User-facing behaviour is described in
[No-Overlay Mode](../../features/bgp-integration/no-overlay.md); this page
covers what the controller does.

**Deployment**:

- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Scope**: Cluster-wide; only the leader runs it
- **OVN database access**: none

## Source Code

- Primary: [`go-controller/pkg/clustermanager/managedbgp/controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/managedbgp/controller.go) (type `Controller`)
- Tests: [`go-controller/pkg/clustermanager/managedbgp/controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/managedbgp/controller_test.go)
- Wiring: `NewClusterManager` and `Start` in [`go-controller/pkg/clustermanager/clustermanager.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/clustermanager.go)

```go
func NewController(
    wf *factory.WatchFactory,
    frrClient frrclientset.Interface,
    raClient raclientset.Interface,
    cudnClient cudnclientset.Interface,
) (*Controller, error)

func (c *Controller) Start() error
func (c *Controller) Stop()
```

### When it runs

`NewClusterManager` constructs the controller only when both hold:

1. `util.IsRouteAdvertisementsEnabled()` is true (`enable-multi-network` and
   `enable-route-advertisements`).
2. `config.ManagedBGP.FRRNamespace` is not empty.

It is started immediately before the Route Advertisements controller and
stopped together with it.

Being constructed does not mean it creates anything. Each reconcile decides
from the current configuration and CUDNs whether managed objects are wanted
(see [Reconciliation Logic](#reconciliation-logic)).

## Watches

| Resource | Handler | Reconciles when |
|----------|---------|-----------------|
| `Node` | `onNodeUpdate` / `nodeNeedsUpdate` | Node added or deleted, or its IPv4/IPv6 InternalIP (`util.GetNodeInternalAddrs`) changed |
| `RouteAdvertisements` | `onRAUpdate` / `raNeedsUpdate` | A managed RA (name prefix `ovnk-managed-bgp-`) is deleted, has its spec changed, or is created by someone else |
| `FRRConfiguration` | `onFRRUpdate` / `frrNeedsUpdate` | The object named `ovnk-managed-bgp` is deleted, created by someone else, or has its spec or `k8s.ovn.org/managed-bgp` label changed |
| `ClusterUserDefinedNetwork` | `reconcileCUDN` / `cudnNeedsUpdate` | A managed CUDN is added or deleted, or its `k8s.ovn.org/managed-bgp` label is added, removed or set to a non-empty value by someone else. Only registered when network segmentation is enabled |

The Node, RouteAdvertisements and FRRConfiguration handlers do not use
per-object keys. They all enqueue the single key `""` on one reconciler
(`managed-bgp-controller-config`, one worker), so every trigger results in one
full recomputation.

Events caused by the controller's own writes are filtered with `isOwnUpdate`,
which checks the object's managed fields for the field manager
`clustermanager-managed-bgp-controller`.

## Reconciliation Logic

`ensureManagedConfiguration` is the only reconcile function for the managed
objects:

```go
func (c *Controller) ensureManagedConfiguration(ctx context.Context, _ string) error {
    cdnManaged := isCDNManaged()
    managedCUDNs, err := c.getManagedCUDNs()
    // ...
    hasManaged := cdnManaged || len(managedCUDNs) > 0

    // base FRRConfiguration: ensureBaseFRRConfiguration if hasManaged,
    //   cleanupBaseFRRConfigurations otherwise
    // CDN RouteAdvertisements: ensureManagedRouteAdvertisement(ctx, true) if cdnManaged,
    //   deleteManagedRA(ctx, true) otherwise
    // CUDN RouteAdvertisements: ensureManagedRouteAdvertisement(ctx, false) if any managed CUDN,
    //   deleteManagedRA(ctx, false) otherwise
    return nil
}
```

What counts as "managed":

- **Cluster default network** (`isCDNManaged`): `config.Default.Transport` is
  `no-overlay` and `config.NoOverlay.Routing` is `managed`.
- **CUDN** (`isCUDNManaged`): `spec.network.transport` is `NoOverlay`,
  `spec.network.noOverlay` is set and `spec.network.noOverlay.routing` is
  `Managed`.

Because the delete branches run whenever nothing is managed, the controller
also removes leftover managed objects after managed routing is turned off.
Deletes tolerate `NotFound`.

### Base FRRConfiguration

`ensureBaseFRRConfiguration` builds the desired spec from the node informer:

1. Fail if `config.ManagedBGP.Topology` is not `full-mesh`.
2. For every node, add one neighbor per InternalIP family, each with
   `config.ManagedBGP.ASNumber` as the remote ASN. Nodes without an InternalIP
   contribute nothing.
3. Sort neighbors by address so the spec is stable.
4. Create the object if missing; otherwise update it when the spec differs or
   the `k8s.ovn.org/managed-bgp` label is missing.

Local and remote ASN are the same value, so the sessions are iBGP. The same
neighbor list (including the node's own address) is written for all nodes; the
Route Advertisements controller filters a node's own InternalIPs out of the
neighbors when it derives the per-node configuration from this specific
object.

### CUDN labelling

`reconcileCUDN` runs on its own controller (`managed-bgp-controller-cudn`). For
a managed CUDN it calls `ensureManagedNetworkLabel`, which merge-patches the
label `k8s.ovn.org/managed-bgp: ""` onto the CUDN, and then enqueues the
config reconcile. The shared CUDN RouteAdvertisements selects managed CUDNs by
this label. The label is never removed by the controller: the CUDN transport
is immutable, so a managed CUDN stays managed until it is deleted.

### Startup

`Start` starts the reconcilers and, when the default network is managed,
enqueues one config reconcile so the default-network RouteAdvertisements
exists before any informer event arrives. With only managed CUDNs, the first
reconcile is triggered by the CUDN informer's initial adds.

## Resources Created in the API

All names derive from `types.ManagedBGPConfigurationName` (`ovnk-managed-bgp`).

| Object | Name | Namespace | When |
|--------|------|-----------|------|
| `FRRConfiguration` | `ovnk-managed-bgp` | `frr-namespace` from `[bgp-managed]` | Default network or any CUDN is managed |
| `RouteAdvertisements` | `ovnk-managed-bgp-default` | cluster-scoped | Default network is managed |
| `RouteAdvertisements` | `ovnk-managed-bgp-cudn` | cluster-scoped | At least one CUDN is managed |

The base FRRConfiguration, shown for a two-node single-stack cluster with the
default AS number:

```yaml
apiVersion: frrk8s.metallb.io/v1beta1
kind: FRRConfiguration
metadata:
  name: ovnk-managed-bgp
  namespace: frr-k8s-system
  labels:
    k8s.ovn.org/managed-bgp: ""
spec:
  nodeSelector: {}
  bgp:
    routers:
    - asn: 64512
      neighbors:
      - address: 172.18.0.2
        asn: 64512
      - address: 172.18.0.3
        asn: 64512
```

The default-network RouteAdvertisements:

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: ovnk-managed-bgp-default
spec:
  networkSelectors:
  - networkSelectionType: DefaultNetwork
  advertisements:
  - PodNetwork
  frrConfigurationSelector:
    matchLabels:
      k8s.ovn.org/managed-bgp: ""
  nodeSelector: {}
```

The CUDN RouteAdvertisements differs only in its name and network selector:

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: ovnk-managed-bgp-cudn
spec:
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          k8s.ovn.org/managed-bgp: ""
  advertisements:
  - PodNetwork
  frrConfigurationSelector:
    matchLabels:
      k8s.ovn.org/managed-bgp: ""
  nodeSelector: {}
```

Manual edits to the spec of these objects are reverted, and deleted objects
are recreated, on the resulting informer event.

## Configuration

These options are read from the config file only; there are no CLI flags for
the `[no-overlay]` and `[bgp-managed]` sections.

| Section | Key | Used for |
|---------|-----|----------|
| `[default]` | `transport` | `no-overlay` makes the default network a candidate (also available as `--transport`) |
| `[no-overlay]` | `routing` | `managed` makes the default network managed |
| `[bgp-managed]` | `frr-namespace` | Namespace of the base FRRConfiguration. Empty means the controller is not created |
| `[bgp-managed]` | `topology` | Must be `full-mesh` |
| `[bgp-managed]` | `as-number` | ASN for the router and all neighbors. Defaults to `64512`; `0`, `23456`, `65535` and `4294967295` are rejected at startup |

Startup validation (`validateNoOverlayConfig` in
`go-controller/pkg/config/config.go`) requires `topology` and a valid
`frr-namespace` only when the **default network** uses `transport=no-overlay`
with `routing=managed`. A cluster that uses managed routing only for CUDNs
must still set `frr-namespace` and `topology = full-mesh` in `[bgp-managed]`:
without the namespace the controller is not created, and without the topology
`ensureBaseFRRConfiguration` returns an error on every reconcile.

The Helm chart writes the `[bgp-managed]` section only when both
`global.enableNoOverlay` and `global.enableNoOverlayManagedRouting` are set
(`helm/ovn-kubernetes/templates/ovn-setup.yaml`).

## Status and Metrics

The controller writes no status, conditions or Kubernetes events, and has no
dedicated Prometheus metrics. Whether the managed RouteAdvertisements were
accepted is reported by the Route Advertisements controller on the RA status,
and for the default network by the
[No-Overlay validation controller](nooverlay-cluster.md).

## Testing

- **Unit**: `go-controller/pkg/clustermanager/managedbgp/controller_test.go`
  (Ginkgo suite "Managed BGP Controller"). It covers base FRRConfiguration
  content for IPv4, IPv6 and dual-stack nodes, node add/delete/IP change,
  drift repair of the FRRConfiguration and the RouteAdvertisements, cleanup
  when managed mode is disabled, the unsupported-topology error, and the
  `nodeNeedsUpdate` / `cudnNeedsUpdate` filters.
- **E2E**: `test/e2e/no_overlay.go` ("should reconcile RA CR if manually
  deleted in managed mode", "should reconcile FRRConfiguration if manually
  deleted in managed mode").

```bash
cd go-controller
go test ./pkg/clustermanager/managedbgp/...
```

## Troubleshooting

### Managed objects are not created

```bash
kubectl get frrconfiguration -n frr-k8s-system ovnk-managed-bgp
kubectl get routeadvertisements ovnk-managed-bgp-default ovnk-managed-bgp-cudn
kubectl logs -n ovn-kubernetes <ovnkube-control-plane-pod> -c ovnkube-cluster-manager | grep -i "managed"
```

- No `Starting managed BGP controller` log line: the controller was not
  constructed. Check `enable-route-advertisements`, `enable-multi-network`
  and `frr-namespace` in the `ovnkube-config` ConfigMap.
- `failed to ensure base FRRConfiguration: unsupported managed BGP topology`:
  `topology` in `[bgp-managed]` is empty or not `full-mesh`.
- `failed to create base FRRConfiguration`: the API server rejected the
  create; the wrapped error says why. Check that the namespace named by
  `frr-namespace` exists.
- A CUDN is not picked up: check that it has `transport: NoOverlay` with
  `noOverlay.routing: Managed` and that it carries the
  `k8s.ovn.org/managed-bgp` label with an empty value.

### Sessions are not established

The controller's job ends at the API objects. If they exist, continue with
the per-node FRRConfigurations generated by the Route Advertisements
controller and with FRR itself (namespace `frr-k8s-system`, pods
`frr-k8s-daemon-*`, container `frr`). See
[Route Advertisements Cluster Controller](routeadvertisements-cluster.md).

## References

- [No-Overlay Mode](../../features/bgp-integration/no-overlay.md)
- [Route Advertisements](../../features/bgp-integration/route-advertisements.md)
- [Route Advertisements Cluster Controller](routeadvertisements-cluster.md)
- [No-Overlay Validation Controller](nooverlay-cluster.md)
- [OKEP-5259: No-overlay mode](../../okeps/okep-5259-no-overlay.md)
- [OKEP-5296: BGP](../../okeps/okep-5296-bgp.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
