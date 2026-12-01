# VTEP Cluster Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Cluster-Level (ovnkube-cluster-manager)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-multi-network`, `--enable-route-advertisements`, `--enable-evpn` and `--gateway-mode=local`

---

## Overview

**Purpose**: Validates `VTEP` objects, reports the result in their `Accepted`
status condition, and protects a VTEP from deletion while an EVPN
ClusterUserDefinedNetwork (CUDN) still references it.

The controller does not allocate, assign or configure VTEP IPs. In the
implemented (`Unmanaged`) mode the addresses already exist on the nodes;
ovnkube-node discovers them and records them in the `k8s.ovn.org/vteps` node
annotation. This controller only reads that annotation to decide whether every
node has an address for the VTEP.

The API is documented in the [VTEP API Reference](../../api-reference/crds/vtep.md)
and the feature in [EVPN](../../features/bgp-integration/evpn.md).

**Deployment**:

- **Component**: `ovnkube-cluster-manager`
- **Pod**: `ovnkube-control-plane`
- **Container**: `ovnkube-cluster-manager`
- **Scope**: Cluster-wide; only the leader runs it
- **OVN database access**: none

## Source Code

- Primary: [`go-controller/pkg/clustermanager/vtep/controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/vtep/controller.go) (type `Controller`)
- Status handling: [`go-controller/pkg/clustermanager/vtep/status.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/vtep/status.go)
- Tests: [`go-controller/pkg/clustermanager/vtep/controller_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/clustermanager/vtep/controller_test.go)
- API types: [`go-controller/pkg/crd/vtep/v1/types.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/crd/vtep/v1/types.go)
- Node annotation helpers: [`go-controller/pkg/util/vtep_node_annotations.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/util/vtep_node_annotations.go)

```go
func NewController(
    wf *factory.WatchFactory,
    ovnClient *util.OVNClusterManagerClientset,
    recorder record.EventRecorder,
) *Controller

func (c *Controller) Start() error
func (c *Controller) Stop()
```

### When it runs

`NewClusterManager` in `go-controller/pkg/clustermanager/clustermanager.go`
constructs the controller when `util.IsEVPNEnabled()` is true, that is:
route advertisements are enabled (`enable-multi-network` and
`enable-route-advertisements`), `enable-evpn` is set, and the gateway mode is
`local`. It is the last controller started by the cluster manager.

## Watches

Three controllers from the shared controller framework, one worker each. All
work ends up on the VTEP queue; the other two only re-queue VTEPs.

| Controller name | Resource | Filter | Action |
|-----------------|----------|--------|--------|
| `clustermanager-vtep-controller` | `VTEP` | `vtepNeedsUpdate`: add, delete, spec change, or any update while a deletion timestamp is set | `reconcileVTEP` |
| `clustermanager-vtep-cudn-controller` | `ClusterUserDefinedNetwork` | `cudnNeedsUpdate`: creation of a CUDN with `spec.network.evpn` set. Deletions go to `onCUDNDeleted` | Re-queue the VTEP named in `spec.network.evpn.vtep` |
| `clustermanager-vtep-node-controller` | `Node` | `nodeNeedsUpdate`: the `k8s.ovn.org/vteps` annotation changed. Node deletions are always reconciled; node creations are ignored | Re-queue **all** VTEPs (`ReconcileAll`) |

Notes on the filters:

- Status-only VTEP updates are ignored, so the controller's own status writes
  do not cause another reconcile.
- CUDN updates are ignored because the CUDN spec is immutable.
- CUDN deletions are handled in the informer's delete callback rather than in
  the reconcile function, because by reconcile time the object is gone from
  the lister and the referenced VTEP name would be unknown.
- A new node without the annotation is not validated until either the
  annotation is written or something else re-queues the VTEP. Until then the
  VTEP keeps its previous condition.

## Reconciliation Logic

`reconcileVTEP` runs the steps below in order. The first failing validation
sets `Accepted=False` and ends the reconcile; later checks are not evaluated.

```go
func (c *Controller) reconcileVTEP(ctx context.Context, key string) error
```

1. **Object gone**: call `requeueConflictingVTEPs` so VTEPs whose overlap
   condition names the deleted VTEP are re-evaluated.
2. **Deletion in progress**: `handleVTEPDeletion` (see
   [Deletion protection](#deletion-protection)).
3. **Finalizer**: `ensureFinalizer` adds `k8s.ovn.org/vtep-protection` to
   every non-deleted VTEP, whether or not a CUDN references it yet.
4. **Mode gate**: if `spec.mode` is `Managed`,
   `handleManagedModeNotSupported` sets `Accepted=False` with reason
   `ManagedModeNotSupported`.
5. **Cross-VTEP overlap**: `validateCIDRsAcrossVTEPs` compares this VTEP's
   CIDRs with those of every other VTEP.
6. **IPv6 with EVPN**: `validateNoIPv6VTEPsForEVPN` rejects any IPv6 CIDR if
   at least one CUDN references the VTEP.
7. **Node IPs**: `validateNodeVTEPIPs` requires every node to have an entry
   with at least one IP for this VTEP in `k8s.ovn.org/vteps`.
8. Otherwise set `Accepted=True` with reason `Allocated`.

### Managed mode is not implemented

`Managed` is the API default for `spec.mode`, but the controller has no IP
allocator. A VTEP created without an explicit mode is therefore rejected:

```go
func (c *Controller) handleManagedModeNotSupported(ctx context.Context, vtep *vtepv1.VTEP) error
```

It records a Warning event and sets the condition message
`Managed VTEP mode is not yet implemented; only Unmanaged mode is currently supported`.
None of the later validations run for such a VTEP. Changing the mode to
`Unmanaged` is a spec change and triggers a normal reconcile.

A VTEP that the controller accepts today:

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep
spec:
  mode: Unmanaged
  cidrs:
  - "100.64.0.0/24"
```

### Cross-VTEP CIDR overlap

Overlap between the CIDRs of a single VTEP is rejected at admission by a CEL
rule. Overlap between different VTEPs can only be detected by the controller.
`validateCIDRsAcrossVTEPs` uses `util.NetworksOverlap` and, besides computing
the result for the VTEP being reconciled, re-queues the other side when its
condition is out of date:

- the other VTEP overlaps but its condition does not yet name this VTEP;
- the other VTEP no longer overlaps but its condition still names this VTEP.

This is how both VTEPs of a conflict end up `Accepted=False`, and how both
recover when one of them is edited. The condition message is the source of
truth for "who conflicts with whom"; `vtepNameInMessage` parses the bracketed
list in `CIDRs overlap with VTEPs: [vtep-a, vtep-b]` and matches whole names
only.

A VTEP that has a deletion timestamp and no finalizers left is skipped, so a
VTEP that is about to disappear from the informer cache does not cause a
false overlap.

### Node VTEP IPs

The annotation is a JSON map keyed by VTEP name:

```json
{"cluster-vtep": {"ips": ["100.64.0.1"]}}
```

`validateNodeVTEPIPs` iterates over **all** nodes and collects one error per
node that has no annotation, has an unparsable annotation, has no entry for
this VTEP, or has an entry with an empty IP list. It does not compare the IPs
with the VTEP's CIDRs; matching addresses against the CIDRs is done by
ovnkube-node when it discovers them.

The reconcile does not return an error for this failure (no rate-limited
retry). Recovery is event-driven through the node controller above.

### Deletion protection

```go
func (c *Controller) handleVTEPDeletion(ctx context.Context, vtep *vtepv1.VTEP) error
```

While any CUDN has `spec.network.evpn.vtep` equal to the VTEP's name, the
finalizer stays and the VTEP remains in `Terminating`. The controller logs
`VTEP <name> is still referenced by CUDNs [...], blocking deletion` and does
not retry; the deletion of the last referencing CUDN re-queues the VTEP
through `onCUDNDeleted`, and the finalizer is then removed.

## Resources Written in the API

| Object | Field | How |
|--------|-------|-----|
| `VTEP` | `metadata.finalizers` (`k8s.ovn.org/vtep-protection`) | Server-side apply, field manager `clustermanager-vtep-controller`, forced |
| `VTEP` | `status.conditions` (type `Accepted`) | Server-side apply on the status subresource, same field manager |
| `Event` | on the `VTEP` | Warning events, see below |

The controller creates no other objects and never writes to Nodes or CUDNs.

## Status and Conditions

One condition type, `Accepted`, set by `updateStatusCondition` in `status.go`.
The API call is skipped when status, reason and message are unchanged, and
`lastTransitionTime` is preserved when only reason or message change.

| Status | Reason | Message |
|--------|--------|---------|
| `True` | `Allocated` | `VTEP allocation succeeded` |
| `False` | `ManagedModeNotSupported` | `Managed VTEP mode is not yet implemented; only Unmanaged mode is currently supported` |
| `False` | `CIDROverlap` | `CIDRs overlap with VTEPs: [<names>]` |
| `False` | `EVPNIPv6NotSupported` | `VTEP <name> contains IPv6 CIDR <cidr> but is referenced by EVPN CUDNs [<names>]; IPv6 VTEPs are not supported for EVPN transport` |
| `False` | `AllocationFailed` | One line per failing node, for example `node <node> is missing the k8s.ovn.org/vteps annotation`, `node <node> has no entry for VTEP <name> in k8s.ovn.org/vteps annotation` or `node <node> has an empty IP list for VTEP <name>` |

The reason names `Allocated` and `AllocationFailed` are used although nothing
is allocated in unmanaged mode; they mean "every node has a VTEP IP" and
"some node does not".

**Events**: for each `False` reason above, a Warning event with the same
reason and message is recorded on the VTEP, but only when the condition is not
already in that exact state. No event is recorded on acceptance.

**Metrics**: `ovnkube_clustermanager_vtep_condition` (gauge; labels `name`,
`condition`, `status`), defined in `go-controller/pkg/metrics/cluster_manager.go`
and registered when `enable-evpn` is set. For each VTEP the series with
`status="true"` and `status="false"` are set to 1 or 0 according to the
condition. The series are deleted when the finalizer is removed.

## Configuration

There are no controller-specific options. The controller is enabled by the
combination described under [When it runs](#when-it-runs):

| Option | Required value |
|--------|----------------|
| `--enable-multi-network` | set |
| `--enable-route-advertisements` | set |
| `--enable-evpn` | set |
| `--gateway-mode` | `local` |

## Testing

- **Unit**: `go-controller/pkg/clustermanager/vtep/controller_test.go` (Ginkgo
  suite "VTEP Controller"). Contexts: "Managed mode gate", "Finalizer
  management", "Cross-VTEP CIDR overlap validation", "Node VTEP IP
  validation", "IPv6 CIDR rejection for EVPN VTEPs", "CUDN watch for finalizer
  re-evaluation", "Node watch for VTEP IP re-validation" and "VTEP condition
  metrics", plus a separate suite for `vtepNameInMessage`.
- **E2E**: `test/e2e/evpn.go` creates VTEPs through its `createVTEP` helper as
  part of the EVPN scenarios.

```bash
cd go-controller
go test ./pkg/clustermanager/vtep/...
```

## Troubleshooting

Start from the condition; the printer columns show status and reason:

```bash
kubectl get vtep
kubectl get vtep <name> -o jsonpath='{.status.conditions}'
kubectl describe vtep <name>      # includes the Warning events
kubectl logs -n ovn-kubernetes <ovnkube-control-plane-pod> -c ovnkube-cluster-manager | grep -i vtep
```

### No condition at all

The controller is not running. Check the four options under
[Configuration](#configuration); the most common miss is the gateway mode,
since `util.IsEVPNEnabled()` is false in shared gateway mode. When it runs,
the log contains `Cluster manager VTEP controller started`.

### `ManagedModeNotSupported`

The VTEP was created without `mode` (defaulted to `Managed`) or with
`mode: Managed`. Set `spec.mode: Unmanaged` and provide the VTEP addresses on
the nodes yourself.

### `CIDROverlap`

The message lists the conflicting VTEPs. Both sides are marked. Edit or
delete one of them; the other is re-evaluated automatically.

### `EVPNIPv6NotSupported`

The VTEP has an IPv6 CIDR and is referenced by a CUDN. Remove the IPv6 CIDR,
or delete the referencing CUDN. An IPv6 or dual-stack VTEP that no CUDN
references is accepted.

### `AllocationFailed`

The message names each node without a usable entry. Inspect the annotation:

```bash
kubectl get node <node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/vteps}'
```

The annotation is written by ovnkube-node, not by this controller. If a node
has no entry, check on that node that an address inside one of the VTEP's
CIDRs is configured, and look at the `ovnkube-controller` container log of
the `ovnkube-node` pod on that node (it hosts the node-side EVPN controller in
the default deployment). Because every node must have an entry, a single node
without a VTEP address keeps the VTEP at `Accepted=False`.

### VTEP stuck in `Terminating`

A CUDN still references it:

```bash
kubectl get clusteruserdefinednetwork \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.network.evpn.vtep}{"\n"}{end}'
```

Delete the referencing CUDNs; the finalizer is removed on the last deletion.

## References

- [VTEP API Reference](../../api-reference/crds/vtep.md)
- [EVPN](../../features/bgp-integration/evpn.md)
- [Route Advertisements Cluster Controller](routeadvertisements-cluster.md) (reads the same node annotation when generating FRR configuration)
- [OKEP-5088: EVPN](../../okeps/okep-5088-evpn.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
