# No-Overlay Validation Cluster Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Cluster-Level (ovnkube-cluster-manager)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-multi-network`, `--enable-route-advertisements` and `--transport=no-overlay`

---

## Overview

**Purpose**: When the cluster default network runs with `transport=no-overlay`,
checks that at least one accepted `RouteAdvertisements` object advertises the
default network's pod subnets, and reports the result as Kubernetes events.

In no-overlay mode pod-to-pod traffic between nodes is routed by the underlay,
so it depends on the pod subnets being advertised over BGP. This controller
makes a missing or rejected advertisement visible. It is a validator only: it
creates no BGP or OVN configuration, blocks nothing, and does not look at
ClusterUserDefinedNetworks.

User-facing behaviour is described in
[No-Overlay Mode](../../features/bgp-integration/no-overlay.md).

**Deployment**:

- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Scope**: Cluster-wide; only the leader runs it
- **OVN database access**: none

## Source Code

- Primary: [`go-controller/pkg/clustermanager/nooverlay/controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/nooverlay/controller.go) (type `Controller`)
- Tests: [`go-controller/pkg/clustermanager/nooverlay/controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/nooverlay/controller_test.go)
- Wiring: `NewClusterManager` and `Start` in [`go-controller/pkg/clustermanager/clustermanager.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/clustermanager.go)

```go
func NewController(wf *factory.WatchFactory, recorder record.EventRecorder) *Controller

func (c *Controller) Start() error
func (c *Controller) Stop()
```

### When it runs

`NewClusterManager` constructs the controller only when
`util.IsRouteAdvertisementsEnabled()` is true and `config.Default.Transport`
equals `no-overlay`. It is started after the Route Advertisements controller
(and after the [Managed BGP controller](managedbgp-cluster.md), when present).

Startup validation in `go-controller/pkg/config/config.go`
(`validateNoOverlayConfig`) already refuses `transport=no-overlay` without
`enable-route-advertisements`, so in a valid configuration the controller
runs whenever the default network is no-overlay.

## Watches

| Resource | Purpose |
|----------|---------|
| `RouteAdvertisements` | Re-run validation when an RA that may affect the default network changes |

The watch uses the shared controller framework (controller name
`no-overlay-ra-watcher`, one worker). `raNeedsValidation` filters updates:

```go
func (c *Controller) raNeedsValidation(oldRA, newRA *ratypes.RouteAdvertisements) bool
```

An event triggers validation when:

- the RA is added or deleted;
- `spec.networkSelectors` changed (including starting or stopping to select
  the default network);
- `spec.advertisements` changed;
- the `Accepted` condition flipped between true and not-true.

The reconcile key is ignored: `reconcileRA` always runs the same cluster-wide
check.

## Reconciliation Logic

`Start` uses `controllerutil.StartWithInitialSync`, so the first validation
runs once the RouteAdvertisements informer has synced and before queued events
are processed. This avoids reporting a failure from an empty cache.

`validate` lists all RouteAdvertisements and looks for one that satisfies all
of the following:

1. It has a network selector with `networkSelectionType: DefaultNetwork`.
2. `spec.advertisements` contains `PodNetwork`.
3. Its status has the condition `Accepted` with status `True`.

The first match makes the configuration valid. Otherwise the result is one of
two errors:

| Situation | Error type | Event reason |
|-----------|------------|--------------|
| No RA selects the default network with `PodNetwork` | `errTypeNoRouteAdvertise` | `NoRouteAdvertisements` |
| Such RAs exist but none is accepted | `errTypeNotAccepted` | `RouteAdvertisementsNotAccepted` |

`runValidation` compares the error text with the previous result
(`lastValidationError`, guarded by a mutex) and only acts on a change:

```go
func (c *Controller) runValidation() {
    c.validationLock.Lock()
    defer c.validationLock.Unlock()

    err := c.validate()
    // ...
    // Only emit event if error state changed
    if currentError != c.lastValidationError {
        // err != nil: log and emitValidationEvent(err)
        // err == nil: log and emitReadyEvent()
        c.lastValidationError = currentError
    }
}
```

The names of the not-accepted RAs are sorted before they are put into the
error, so an unchanged set of failing RAs does not produce new events.

Two consequences of this comparison are worth knowing:

- `lastValidationError` starts empty, so a configuration that is valid at
  startup produces no event and no log line. `NoOverlayConfigurationReady` is
  only emitted on a transition from failed to valid.
- The state is in memory. After a cluster manager restart or leader change, a
  still-failing configuration is reported again once.

## Events

Events are the controller's only output. They are recorded against the
default network's NetworkAttachmentDefinition, identified by
`config.Default.ClusterDefaultNetworkNAD` (set with `--cluster-default-nad`;
when unset it resolves to the NAD named `default` in the OVN-Kubernetes
namespace).

| Type | Reason | Meaning |
|------|--------|---------|
| Warning | `NoRouteAdvertisements` | No RouteAdvertisements advertises the default network pod networks |
| Warning | `RouteAdvertisementsNotAccepted` | RAs for the default network exist (names are listed in the message) but none has `Accepted=True` |
| Warning | `NoOverlayConfigurationError` | Validation failed for another reason, for example listing RouteAdvertisements failed |
| Normal | `NoOverlayConfigurationReady` | Validation passed after having failed |

The controller sets no status or conditions on any object and has no
dedicated Prometheus metrics.

## Configuration

| Option | Effect on this controller |
|--------|---------------------------|
| `--transport=no-overlay` (`transport` in `[default]`) | Required for the controller to be created |
| `--enable-route-advertisements`, `--enable-multi-network` | Required for the controller to be created |
| `--cluster-default-nad` | Selects the NAD the events are attached to |

The controller does not read the `[no-overlay]` `routing` option. With
`routing = managed`, the RouteAdvertisements it finds is normally
`ovnk-managed-bgp-default`, created by the
[Managed BGP controller](managedbgp-cluster.md); with `routing = unmanaged`
it is one created by the administrator. A valid example of the latter is in
[No-Overlay Mode](../../features/bgp-integration/no-overlay.md).

## Testing

- **Unit**: `go-controller/pkg/clustermanager/nooverlay/controller_test.go`
  (Ginkgo suite "No-Overlay Controller"): validation outcomes, the
  `raNeedsValidation` filter, event emission including "should not spam
  events when validation stays failed" and "should emit Ready event when
  validation passes after being failed", and start/stop.
- **E2E**: `test/e2e/no_overlay.go` exercises no-overlay connectivity on the
  default network; it does not assert on this controller's events.

```bash
cd go-controller
go test ./pkg/clustermanager/nooverlay/...
```

## Troubleshooting

### Find the validation result

```bash
# Events on the default network NAD (namespace and name follow --cluster-default-nad)
kubectl get events -n ovn-kubernetes \
  --field-selector involvedObject.kind=NetworkAttachmentDefinition,involvedObject.name=default

# Controller log
kubectl logs -n ovn-kubernetes <ovnkube-control-plane-pod> -c ovnkube-cluster-manager | grep -i "no-overlay"
```

Relevant log lines are `No-overlay validation failed: ...` on a transition to
failed and `No-overlay validation passed: RouteAdvertisements configuration
is now valid` on recovery. The absence of both after startup means the first
validation passed.

### `NoRouteAdvertisements`

```bash
kubectl get routeadvertisements -o yaml
```

Check that some RA has both a `DefaultNetwork` network selector and
`PodNetwork` in `spec.advertisements`. An RA that selects the default network
but only advertises `EgressIP` does not count. With managed routing, check why
`ovnk-managed-bgp-default` is missing in
[Managed BGP Cluster Controller](managedbgp-cluster.md#troubleshooting).

### `RouteAdvertisementsNotAccepted`

The event message names the RAs. Inspect their `Accepted` condition; its
reason and message are written by the Route Advertisements controller:

```bash
kubectl get routeadvertisements <name> -o jsonpath='{.status.conditions}'
```

Continue in
[Route Advertisements Cluster Controller](routeadvertisements-cluster.md).

### Events are valid but pods cannot reach other nodes

This controller only checks that an accepted RA exists. It does not check BGP
session state or the routes that were actually learned. Inspect FRR on the
affected nodes (namespace `frr-k8s-system`, pods `frr-k8s-daemon-*`, container
`frr`), and the import of learned routes into OVN described in
[Route Import Controller](../ovn-controller/routeimport-controller.md).

## References

- [No-Overlay Mode](../../features/bgp-integration/no-overlay.md)
- [Route Advertisements](../../features/bgp-integration/route-advertisements.md)
- [Route Advertisements Cluster Controller](routeadvertisements-cluster.md)
- [Managed BGP Cluster Controller](managedbgp-cluster.md)
- [OKEP-5259: No-overlay mode](../../okeps/okep-5259-no-overlay.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
