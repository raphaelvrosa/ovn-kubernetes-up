# Uplink Cluster Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Cluster-Level (ovnkube-cluster-manager)
> **Feature Flags**: `--enable-uplink` together with `--enable-network-segmentation` (which requires `--enable-multi-network`)

---

## Overview

**Purpose**: Owns the cluster-wide view of the Uplink feature. It does no
discovery and touches no dataplane; it reads `Uplink`, `UplinkState`,
`ClusterUserDefinedNetwork` (CUDN) and `Node` objects and:

- aggregates per-node `UplinkState` discovery into the `Ready` condition of
  each [`Uplink`](../../api-reference/crds/uplink.md);
- writes the `UplinksReady` condition on every CUDN, evaluated only for the
  nodes where the CUDN is active;
- protects an Uplink that is referenced by a CUDN with the finalizer
  `k8s.ovn.org/uplink-protection`;
- deletes stale [`UplinkState`](../../api-reference/crds/uplinkstate.md)
  objects that their node can no longer clean up itself.

**Deployment**:

| Property | Value |
|----------|-------|
| Component | `ovnkube-cluster-manager` |
| Pod / container | `ovnkube-control-plane` / `ovnkube-cluster-manager` |
| Scope | Cluster-wide, runs on the cluster manager leader |
| Databases | None. Kubernetes API only |
| Workers | One per internal queue (five queues) |
| Field manager | `clustermanager-uplink-controller` (server-side apply, forced) |

**Source Code**:

- Controller: [`go-controller/pkg/clustermanager/uplink/controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/uplink/controller.go) (type `Controller`)
- Tests: `go-controller/pkg/clustermanager/uplink/controller_test.go`
- Shared helpers: `go-controller/pkg/uplink/names.go`, `go-controller/pkg/uplink/selection.go`, `go-controller/pkg/uplink/state.go`
- Wiring: `go-controller/pkg/clustermanager/clustermanager.go`

The controller is created in `NewClusterManager` and started from the cluster
manager's `Start`, both guarded by `util.IsUplinkEnabled()`:

```go
func NewController(
	wf *factory.WatchFactory,
	ovnClient *util.OVNClusterManagerClientset,
	networkManager networkmanager.Interface,
) *Controller

func (c *Controller) Start() error
func (c *Controller) Stop()
```

---

## Watches

`NewController` builds five level-driven queues on the generic controller
framework in `go-controller/pkg/controller`. All use the default controller
rate limiter, one worker, and unlimited retries.

| Queue name | Resource | Reconciler | Enqueued on update when |
|------------|----------|------------|-------------------------|
| `clustermanager-uplink-controller` | `Uplink` | `reconcileUplink` | `spec` changed, deletion timestamp set/cleared, or the `Ready` condition changed (`uplinkNeedsUpdate`) |
| `clustermanager-uplink-state-controller` | `UplinkState` | `reconcileUplinkState` | `spec` or `status` changed (`uplinkStateNeedsUpdate`) |
| `clustermanager-uplink-cudn-controller` | `ClusterUserDefinedNetwork` | `reconcileCUDN` | `spec.uplinks` changed, deletion timestamp set/cleared, or the `UplinksReady` condition changed (`cudnNeedsUpdate`) |
| `clustermanager-uplink-node-controller` | `Node` | `reconcileNode` | Labels changed or deletion timestamp set/cleared (`nodeNeedsUpdate`) |
| `clustermanager-uplink-network-ref-controller` | none (keyed reconciler) | `reconcileNetworkRef` | The network manager reports that a network became active or inactive on a node |

Adds and deletes are always enqueued. The two "own condition changed"
triggers exist so that a status write that reaches the informer cache late
cannot leave a stale condition behind.

The fifth queue is not backed by an informer. `Start` registers a
`networkmanager.NetworkRefReconciler` with the network manager
(`RegisterNetworkRefReconciler`); each callback carries a node name and a
network name. `reconcileNetworkRef` maps a CUDN network name back to the CUDN
and enqueues it, and ignores networks that belong to a namespaced
`UserDefinedNetwork`.

---

## Reconciliation Logic

### Startup

`Start` runs `initialSync` before the workers start
(`controllerutil.StartWithInitialSync`):

1. List all `UplinkState` objects, remember each one's
   `spec.uplinkName`, and delete those that are stale (see
   [Stale UplinkState cleanup](#stale-uplinkstate-cleanup)).
2. Rebuild the in-memory index of which CUDNs reference which Uplink
   (`rebuildCUDNUplinkReferences`).
3. Add or remove the finalizer on every Uplink to match that index
   (`syncAllUplinkFinalizers`).

If startup fails, the network-ref reconciler is deregistered again.

### Uplink reconcile

```go
func (c *Controller) reconcileUplink(ctx context.Context, key string) error
```

1. **Uplink not found**: delete every `UplinkState` whose `spec.uplinkName`
   is the key.
2. **Uplink terminating**: set `Ready=False` with reason `UplinkTerminating`
   and requeue the referencing CUDNs. Nothing else is done here; the
   finalizer is handled in the CUDN reconcile.
3. **Resolve node selection** with `uplinkutil.SelectNodeConfigs` over all
   nodes. The result is a map of node name to the single selected node
   config, plus a sorted list of *conflict* nodes selected by more than one
   entry. If a selector cannot be parsed, set `Ready=False` with reason
   `InvalidSpec` and stop without retrying.
4. **Compute `Ready`** in `readyCondition`: for every selected node, look up
   the `UplinkState` named `uplinkutil.StateName(uplink, node)` and check
   that it exists, that its spec identity matches, that its `Resolved`
   condition is `True`, and that `status.type` and `status.hostInterfaceName`
   equal the selected node config.
5. Apply the condition through the `/status` subresource and requeue the
   referencing CUDNs.

A not-ready Uplink is not retried with backoff: readiness is recomputed
whenever an `UplinkState`, Node or CUDN event arrives.

### UplinkState reconcile

`reconcileUplinkState` never writes status itself. It:

- deletes the state if its `spec.nodeName` refers to a Node that no longer
  exists (a node controller that has not yet seen its own Node's deletion
  can recreate a state after it was swept);
- otherwise enqueues the owning Uplink.

For a deleted state the owning Uplink is taken from an in-memory
name-to-Uplink index. If the state was never observed, the owner is found by
forward-computing the state name of every Uplink/node pair
(`uplinkutil.UplinkForState`); if that is ambiguous or finds nothing, all
Uplinks are enqueued.

### Node reconcile

`reconcileNode` enqueues **all** Uplinks, since any of them may select the
node, and deletes the `UplinkState` objects of a Node that no longer exists.

### CUDN reconcile

```go
func (c *Controller) reconcileCUDN(ctx context.Context, key string) error
```

1. Update the CUDN-to-Uplink reference index from `spec.uplinks` (or drop
   the CUDN from it when the CUDN is gone).
2. `syncAllUplinkFinalizers`: for every Uplink,
   - referenced and not terminating: ensure the finalizer;
   - referenced and terminating: leave it (deletion stays blocked);
   - unreferenced: if terminating, delete its `UplinkState` objects, then
     remove the finalizer.
3. Compute and apply the CUDN `UplinksReady` condition
   (`updateCUDNUplinksReady`).

### Stale UplinkState cleanup

Node controllers normally remove their own states, but the responsible
`ovnkube-node` may not be running when its Node is deleted or the Uplink
selection changes. `staleUplinkState` treats a state as stale when:

- its spec has an empty `uplinkName` or `nodeName`;
- the Uplink does not exist;
- the Node does not exist;
- the Uplink no longer selects the Node (a node selected by overlapping
  entries still counts as selected).

Each deletion is logged as `Deleting stale UplinkState <name>: <reason>`.

---

## What It Writes in the API

| Object | Write | How |
|--------|-------|-----|
| `Uplink` | `status.conditions` (`Ready`) | `ApplyStatus`, field manager `clustermanager-uplink-controller` |
| `Uplink` | `metadata.finalizers` (`k8s.ovn.org/uplink-protection`) | `Apply`, same field manager |
| `ClusterUserDefinedNetwork` | `status.conditions` (`UplinksReady`) | `ApplyStatus`, same field manager |
| `UplinkState` | Delete only | Plain delete; `NotFound` is ignored |

The controller creates no objects and writes nothing to OVN or to nodes.
When it applies the Uplink `Ready` condition it only declares `Ready`, so
`Degraded` and `Referenced` conditions written by earlier versions under the
same field manager are dropped on the next apply.

---

## Status and Conditions

### Uplink `Ready` condition

The reasons, their precedence and the message format are documented with the
API in [Uplink: Status and Conditions](../../api-reference/crds/uplink.md#status-and-conditions).

The per-node detail that appears in the message comes from
`uplinkStateNotResolvedReason`:

| Situation on the node's `UplinkState` | Detail in message |
|---------------------------------------|-------------------|
| No `Resolved` condition | `HostDataReady` reason if that condition is `False`, else `ResolvedConditionMissing` |
| `Resolved=False`, reason `WaitingForDPUHost` | `HostDataReady` reason if that condition is `False`, else `WaitingForDPUHost` |
| `Resolved=False`, other reason | The `Resolved` reason |
| `Resolved=True` but `status.type` or `status.hostInterfaceName` differs from the node config | `NodeConfigMismatch` |

### CUDN `UplinksReady` condition

Computed by `cudnUplinksReadyStatus`. Checks are evaluated in this order.
The gateway mode, transport and `UplinkNotFound` checks return immediately;
the remaining ones are collected per Uplink and active node and then
summarised.

| Status | Reason | When |
|--------|--------|------|
| `True` | `UplinksReady` | The CUDN has no `spec.uplinks` (message `CUDN does not reference an Uplink`), or all checks pass (message `Uplinks are ready for all active CUDN nodes`) |
| `False` | `UplinkUnsupportedGatewayMode` | Gateway mode is not `shared` |
| `False` | `UplinkUnsupportedTransport` | The CUDN uses EVPN transport |
| `False` | `UplinkNotFound` | The referenced Uplink does not exist |
| `False` | `UplinkTerminating` | The referenced Uplink has a deletion timestamp |
| `False` | `UplinkOverlapOnNode` | An active node is selected by more than one node config |
| `False` | `UplinkNotFoundForNode` | An active node is not selected by the Uplink |
| `False` | `UplinkNotResolvedForNode` | An active node's `UplinkState` is missing, has a mismatched identity, or is not resolved for the selected node config. Also used when listing nodes or resolving node configs fails |
| `False` | `NoActiveCUDNs` | The state's `GatewayReady` is `True` with reason `NoActiveCUDNs`: no gateway result has been reported yet |
| `False` | `UplinkVRFAttachmentFailed`, `UplinkBridgeMappingFailed`, `UplinkGatewayProgrammingFailed`, `UplinkConfigurationConflict` | Propagated from the `GatewayReady` (or `HostGatewayReady`) reason of an active node's state |
| `False` | `UplinksNotReady` | The gateway condition is missing or `False` with another reason, or the failures have mixed reasons |

**Active nodes** are the nodes for which
`networkManager.NodeHasNetwork(node, util.GenerateCUDNNetworkName(cudn))`
is true. Failures on nodes where the CUDN is not active never affect the
CUDN, even when they make the Uplink itself not ready.

**Split DPU mode** is recognised by the presence of a `HostDataReady`
condition on the state. In that case `HostGatewayReady` must also be ready,
in addition to `GatewayReady`.

Per-node failures are summarised as
`F active node/uplink readiness check(s) failed; examples: <uplink>/<node>=<reason>, ...`
(at most three examples, sorted).

---

## Configuration

| Flag | Config file | Effect |
|------|-------------|--------|
| `--enable-uplink` | `[ovnkubernetesfeature] enable-uplink` | Enables the controller. Configuration validation fails with `the Uplink feature cannot be enabled without also enabling Network Segmentation` if network segmentation is off |

`util.IsUplinkEnabled()` is true only when both network segmentation and
`EnableUplink` are set. In the image entrypoint (`dist/images/ovnkube.sh`)
the flag is driven by the `OVN_UPLINK_ENABLE` environment variable; in the
Helm chart by `global.enableUplink`.

Behaviour that depends on other configuration: a CUDN with `spec.uplinks`
reports `UplinkUnsupportedGatewayMode` unless `config.Gateway.Mode` is
`shared`.

There are no controller-specific tunables and no dedicated Prometheus metrics.

---

## Testing

Unit tests in `go-controller/pkg/clustermanager/uplink/controller_test.go`
use fake clientsets and a fake network manager. Representative cases:

| Area | Tests |
|------|-------|
| Uplink readiness aggregation | `TestUplinkControllerAggregatesReadyState`, `TestUplinkControllerReportsMissingSelectedNodeState`, `TestUplinkControllerReportsBoundedPartialFailureSummary` |
| Spec problems | `TestUplinkControllerReportsOverlappingSelectors`, `TestUplinkControllerReportsInvalidSpec` |
| Finalizer | `TestUplinkControllerEnsuresFinalizerFromCUDNReference`, `TestUplinkControllerBlocksDeleteWhileReferenced`, `TestUplinkControllerRemovesFinalizerWhenCUDNIsDeleted` |
| Stale state cleanup | `TestUplinkControllerInitialSyncDeletesStaleUplinkStates`, `TestUplinkControllerDeletesStatesForDeletedNode`, `TestUplinkControllerDeletesStatesForMissingUplink` |
| CUDN `UplinksReady` | `TestUplinkControllerSetsCUDNUplinksReadyForActiveNodes`, `TestUplinkControllerIgnoresInactiveNodesForCUDNUplinksReady`, `TestUplinkControllerRequiresHostGatewayReadyInSplitDPUMode`, `TestUplinkControllerWaitsForFirstCUDNGatewayResult` |
| Cache lag recovery | `TestUplinkControllerRestoresUplinkReadinessAfterCacheLag`, `TestUplinkControllerRestoresCUDNReadinessAfterCacheLag` |

```bash
cd go-controller
go test ./pkg/clustermanager/uplink/... ./pkg/uplink/...
```

End-to-end coverage for the feature as a whole is in `test/e2e/uplink.go`
(Ginkgo label `feature.Uplink`).

---

## Troubleshooting

```bash
# What the controller wrote
kubectl get uplinks
kubectl get uplink tenant-blue -o jsonpath='{.status.conditions[?(@.type=="Ready")]}'
kubectl get clusteruserdefinednetwork blue -o jsonpath='{.status.conditions[?(@.type=="UplinksReady")]}'

# What it read
kubectl get uplinkstates --field-selector spec.uplinkName=tenant-blue -o wide

# Controller logs
kubectl logs -n ovn-kubernetes deploy/ovnkube-control-plane -c ovnkube-cluster-manager | grep -i uplink
```

| Symptom | Likely cause |
|---------|--------------|
| Neither `Ready` nor `UplinksReady` is ever written | Controller not running: check for the log line `Cluster manager Uplink controller started` and that `--enable-uplink` is set on the cluster manager |
| Uplink `Ready=True` but CUDN `UplinksReady=False` | Expected when discovery succeeded but gateway programming did not: `Ready` only covers discovery. Read `GatewayReady` on the `UplinkState` of the node named in the CUDN message |
| Uplink `Ready=False` but CUDN `UplinksReady=True` | The failing node is selected by the Uplink but the CUDN is not active there |
| `UplinksReady=False/UplinkNotFoundForNode` | The CUDN is active on a node the Uplink does not select. Extend a `nodeSelector` or label the node |
| `UplinksReady=False/UplinkUnsupportedGatewayMode` | Message `Uplink requires shared gateway mode, got <mode>` |
| Uplink stays `Terminating` | A CUDN still lists it in `spec.uplinks`; the log line `Uplink <name> is terminating and still referenced by CUDNs [...]` names them |
| `UplinkState` objects disappear | Look for `Deleting stale UplinkState <name>: <reason>`; the reason is one of `missing UplinkState identity`, `Uplink <name> is missing`, `Node <name> is missing`, `Uplink <name> no longer selects Node <name>` |

---

## References

- [Uplink API Reference](../../api-reference/crds/uplink.md)
- [UplinkState API Reference](../../api-reference/crds/uplinkstate.md)
- [Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md)
- [Uplink Node Controllers](../node/uplink-node-controller.md) (create and publish `UplinkState`)
- [UplinkState Zone Controller](../ovn-controller/uplinkstate-controller.md)
- [UserDefinedNetwork Cluster Controller](userdefinednetwork-cluster.md)
- [OKEP-6019: VRF-Lite with Shared Gateway Mode using Uplinks](../../okeps/okep-6019-vrf-lite-shared-gateway-external-bridges.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
