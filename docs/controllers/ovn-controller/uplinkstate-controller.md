# UplinkState Zone Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Feature Flags**: `--enable-uplink` together with `--enable-network-segmentation` (which requires `--enable-multi-network`)

---

## Overview

**Purpose**: Bridges [`UplinkState`](../../api-reference/crds/uplinkstate.md)
changes into the existing node/network reconciliation path of
`ovnkube-controller`. It does not discover, create or write `UplinkState`
(`ovnkube-node` owns that) and it does not write to the OVN Northbound
database itself. When the `UplinkState` of the local node changes, it:

1. asks the BGP route import manager to reconcile every network that uses
   the affected Uplink, and
2. marks the gateway of each such network as needing a sync on the local
   node and queues a node reconciliation for that node/network pair.

The Layer2 and Layer3 User Defined Network controllers then rebuild the
gateway configuration from the `UplinkState` as part of their normal node
reconcile.

**Why it exists**: for a CUDN with `spec.uplinks`, the gateway router's MAC,
IP addresses and next hops come from the `UplinkState`, not from node
annotations. A change in that object produces no Node event, so without this
controller the network controllers would not notice it.

| Property | Value |
|----------|-------|
| Controller name | `uplink-state-controller` |
| Go type | `uplinkStateController` (unexported, package `ovn`) |
| Pod / container | `ovnkube-node` / `ovnkube-controller` (default interconnect deployment) |
| Instances | One per zone, owned by the default network controller |
| Workers | 1 |
| Retries | Unlimited, default controller rate limiter |
| OVN databases | None directly |

**Source Code**:

- Controller: [`go-controller/pkg/ovn/uplink_state_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/uplink_state_controller.go)
- Tests: `go-controller/pkg/ovn/uplink_state_controller_test.go`
- Wiring: `go-controller/pkg/ovn/default_network_controller.go`
- Consumer of the gateway sync: `go-controller/pkg/ovn/uplink_gateway.go`

---

## Deployment and Lifecycle

There is a single instance per `ovnkube-controller` process, even though it
acts on behalf of every Uplink-backed User Defined Network. It is created
inside the default network controller constructor when
`util.IsUplinkEnabled()` is true:

```go
func newUplinkStateController(
	uplinkStateInformer uplinkinformer.UplinkStateInformer,
	networkManager networkmanager.Interface,
	nodeReconciler *nodecontroller.NodeController,
	routeImportManager routeimport.Manager,
	nodeName string,
) *uplinkStateController

func (c *uplinkStateController) Start() error
func (c *uplinkStateController) Stop()
```

It is started by the default network controller right after node
reconciliation has started, wrapped in `WithSyncDurationMetric("uplink state", ...)`,
and stopped in the default network controller's `Stop`.

---

## Watches

| Resource | Events | Filter |
|----------|--------|--------|
| `UplinkState` (`k8s.ovn.org/v1alpha1`) | Add, Update, Delete | Updates are reconciled only when `spec` or `status` changed (`reflect.DeepEqual`) |

The controller reads networks through `networkmanager.Interface`; it has no
informer on CUDNs, NADs, Uplinks or Nodes.

The `UplinkState` informer of the `ovnkube-controller` watch factory is
created with a field selector on `spec.nodeName` equal to the local node, so
states of other nodes are not delivered. `syncUplinkState` still compares
`spec.nodeName` with its own node name and ignores anything else.

---

## Reconciliation Logic

```go
func (c *uplinkStateController) syncUplinkState(_ context.Context, key string) error
```

The queue key is the `UplinkState` name.

**State present**:

1. Read `spec.uplinkName` and `spec.nodeName` (`uplinkutil.StateIdentity`).
   Return if either is empty or the node is not the local node.
2. Remember `key -> uplinkName` in `uplinkByStateKey`.
3. Call `reconcileUplinkNetworks(uplinkName)`.

**State deleted**:

1. Look up the Uplink name remembered for the key. State names are opaque
   and cannot be parsed back into an Uplink name.
2. If the key is unknown, call `reconcileUplinkNetworks("")`, which covers
   **every** network that has an Uplink.
3. Otherwise reconcile that Uplink's networks and, only after success,
   forget the key. A failed reconcile keeps the mapping so the retry still
   targets the right Uplink.

`uplinkByStateKey` is not protected by a lock; it relies on the single
worker.

### Selecting and reconciling networks

```go
func (c *uplinkStateController) reconcileUplinkNetworks(uplinkName string) error
```

`uplinkNetworkNames` iterates the networks known to the network manager
(`DoWithLock`) and collects those whose `NetInfo.Uplink()` is non-empty and,
when an Uplink name was given, equal to it. `Uplink()` returns an empty
string for the default network and whenever the feature is disabled.

For each selected network:

1. If a route import manager is configured, call
   `routeImportManager.ReconcileNetwork(networkName)`. An error aborts the
   loop and the key is retried.
2. If `networkManager.NodeHasNetwork(localNode, networkName)` is false, skip
   the gateway sync: the network is not active on this node.
3. Otherwise call `requestNetworkGatewaySync`.

### Requesting the gateway sync

```go
func (c *uplinkStateController) requestNetworkGatewaySync(nodeName, networkName string)
```

This uses `NodeController.ReconcileNetworkWithPreflight` from
`go-controller/pkg/controllers/node/node_controller.go`. Under the handler
lock for the network it runs a preflight against the registered network
controller, then queues a reconcile for the node/network pair.

The preflight calls `MarkGatewaySyncNeeded(nodeName)` if the handler
implements it:

```go
type gatewaySyncHandler interface {
	MarkGatewaySyncNeeded(nodeName string)
}
```

`Layer2UserDefinedNetworkController` and `Layer3UserDefinedNetworkController`
implement it by storing the node in their `gatewaysFailed` map. That is the
same flag those controllers set after a failed gateway sync, so the next
node reconcile runs the gateway sync even though no node annotation changed.
If no handler is registered for the network yet, the preflight is skipped
and only the reconcile is queued.

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant USC as uplinkStateController
    participant RIM as routeimport.Manager
    participant NC as NodeController
    participant UDN as Layer2/Layer3 UDN controller

    API->>USC: UplinkState add/update/delete (local node)
    USC->>USC: networks whose Uplink() matches
    USC->>RIM: ReconcileNetwork(network)
    USC->>NC: ReconcileNetworkWithPreflight(node, network)
    NC->>UDN: MarkGatewaySyncNeeded(node)
    NC->>UDN: ReconcileNode (queued)
    UDN->>UDN: uplinkGatewayConfig(node) from UplinkState
```

---

## What Happens Downstream

The controller's effect in the Northbound database is indirect. During the
node reconcile it triggers, the UDN controllers call `uplinkGatewayConfig`
(`go-controller/pkg/ovn/uplink_gateway.go`):

```go
func (oc *BaseNetworkController) uplinkGatewayConfig(node *corev1.Node) (*util.L3GatewayConfig, bool, error)
```

It reads the `UplinkState` for the network's Uplink and the node, and:

- returns an error `waiting for UplinkState <name> for uplink "<uplink>" on node "<node>"`
  while the state does not exist;
- requires the node's chassis ID annotation to be parseable;
- requires `status.type` to be `OVSBridge`, the `Resolved` condition to be
  `True` and `status.ovsBridge.name` to be set
  (`uplinkutil.ValidateOVSBridgeState`);
- builds the L3 gateway configuration from `status.macAddress`,
  `status.ipAddresses` and `status.defaultGateways`, failing with
  `UplinkState has no gateway IP addresses` when there are none.

The route import side uses the same `UplinkState` to filter BGP routes for
an Uplink-backed network (`go-controller/pkg/ovn/routeimport/route_import.go`).

---

## Configuration

| Flag | Config file | Effect |
|------|-------------|--------|
| `--enable-uplink` | `[ovnkubernetesfeature] enable-uplink` | The controller is only created when this and network segmentation are both enabled (`util.IsUplinkEnabled()`) |

There are no controller-specific flags.

---

## Status, Events and Metrics

The controller writes no status, conditions or Kubernetes events. The
conditions on `UplinkState` are written by `ovnkube-node`; see
[UplinkState conditions](../../api-reference/crds/uplinkstate.md#conditions).

There are no dedicated Prometheus metrics. The only metric it touches is the
generic controller sync-duration gauge (`MetricOVNKubeControllerSyncDuration`),
recorded once at startup with the resource label `uplink state`.

Log lines emitted by the controller itself: `Starting uplink-state-controller`
and `Stopping uplink-state-controller`.

---

## Testing

Unit tests in `go-controller/pkg/ovn/uplink_state_controller_test.go` use a
stub network manager and a recording route import manager:

| Test | Covers |
|------|--------|
| `TestReconcileUplinkNetworksReconcilesRouteImport` | Networks with a matching Uplink are handed to the route import manager |
| `TestSyncUplinkStateDeleteUsesCachedUplink` | A deleted state is mapped back to its Uplink through the remembered key |

The gateway configuration derived from `UplinkState` is covered by
`go-controller/pkg/ovn/uplink_gateway_test.go`.

```bash
cd go-controller
go test ./pkg/ovn/ -run 'UplinkState|UplinkNetworks'
```

End-to-end coverage is in `test/e2e/uplink.go` (Ginkgo label
`feature.Uplink`); for example the spec
`reprograms an active CUDN when the selected Uplink configuration changes`
depends on this controller to propagate a changed `UplinkState` into OVN.

---

## Troubleshooting

This controller has no state of its own to inspect, so troubleshooting means
confirming its input and the downstream result.

```bash
# Input: the local node's UplinkState
kubectl get uplinkstates --field-selector spec.nodeName=worker-a -o wide

# The controller started (default interconnect deployment)
kubectl logs -n ovn-kubernetes <ovnkube-node pod on worker-a> -c ovnkube-controller | grep uplink-state-controller

# Downstream: gateway errors that mention the UplinkState
kubectl logs -n ovn-kubernetes <ovnkube-node pod on worker-a> -c ovnkube-controller | grep UplinkState
```

| Symptom | Likely cause |
|---------|--------------|
| No `Starting uplink-state-controller` line | `--enable-uplink` or network segmentation is not enabled for `ovnkube-controller` |
| Gateway sync of an Uplink CUDN fails on a node; log shows `waiting for UplinkState ...` | The node has not published its `UplinkState`. See [Uplink Node Controllers](../node/uplink-node-controller.md) |
| Log shows `uplink state ... is not resolved` or `has no resolved OVS bridge` | The state exists but `Resolved` is not `True`; read its conditions |
| Log shows `UplinkState has no gateway IP addresses` | `status.ipAddresses` is empty: the host interface has no usable address |
| `UplinkState` changed but the gateway router did not | Check whether the network is active on the node (`NodeHasNetwork`); inactive networks are skipped by design |

---

## References

- [UplinkState API Reference](../../api-reference/crds/uplinkstate.md)
- [Uplink API Reference](../../api-reference/crds/uplink.md)
- [Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md)
- [Uplink Node Controllers](../node/uplink-node-controller.md) (publish `UplinkState`)
- [Uplink Cluster Controller](../cluster-manager/uplink-cluster.md) (aggregates readiness)
- [UDN Layer3 Network Controller](udn-layer3-network-controller.md) and
  [UDN Layer2 Network Controller](udn-layer2-network-controller.md) (run the gateway sync)
- [OKEP-6019: VRF-Lite with Shared Gateway Mode using Uplinks](../../okeps/okep-6019-vrf-lite-shared-gateway-external-bridges.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
