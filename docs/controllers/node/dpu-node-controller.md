# DPU Node Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Node-Level (ovnkube-node), DPU mode only
> **Architecture Mode**: Interconnect
> **Enabled By**: `--ovnkube-node-mode=dpu`

---

## Overview

On a DPU deployment the pod's VF lives on the host, while OVS and the VF
representors live on the DPU. The DPU node controller is the DPU-side half of
pod plumbing: for every pod of the node it serves, it adds the VF representor
to `br-int`, configures it for the pod's network, and reports the result back
through a pod annotation. It handles the default network and user-defined
networks.

The host-side half is the CNI server running in `dpu-host` mode. The two
sides only talk through pod annotations.

User-facing documentation:
[DPU support](../../features/hardware-offload/dpu-support.md),
[DPU gateway interface](../../features/hardware-offload/dpu-gateway-interface.md).

### Key Characteristics

| Property | Value |
|----------|-------|
| **Type** | `dpu.Controller` |
| **Package** | `go-controller/pkg/node/controllers/dpu` |
| **Runs in** | The `ovnkube` process started with `--ovnkube-node-mode=dpu` |
| **Controllers** | `dpu-pod-controller` (pods), `dpu-nad-reconciler` (NAD events) |
| **Workers** | 1 each |
| **Retries** | Unlimited (`controller.InfiniteAttempts`) |
| **Writes** | OVS ports and interfaces on `br-int`; pod annotation `k8s.ovn.org/dpu.connection-status` |
| **Metrics** | No dedicated metrics |

---

## Node modes

`config.OvnKubeNode.Mode` selects what ovnkube-node does on a machine. It is
set with `--ovnkube-node-mode` (config file key `mode` in `[ovnkubenode]`,
`OVNKUBE_NODE_MODE` for the image entrypoint) and read through
`config.IsModeFull`, `config.IsModeDPU` and `config.IsModeDPUHost`.

| | `full` (default) | `dpu` | `dpu-host` |
|---|---|---|---|
| Where it runs | Regular node | On the DPU, on behalf of a host node | On the host that owns the DPU |
| OVS client (`libovsdb.NewOVSClient`) | Yes | Yes | No, OVS does not run on the host |
| `setupOVNNode`, OVN remote, encap port | Yes | Yes | No |
| Gateway initialisation | `initGatewayMainStart` | `initGatewayMainStart` | `initGatewayDPUHost` |
| CNI server and CNI config file | Yes | No (`cni.NewCNIServer` rejects this mode) | Yes |
| Global forwarding, UDN host isolation, egress service node controller | Yes | No | Yes |
| `WatchEndpointSlices`, `WatchNodes` in the default node network controller | Yes | Yes | No |
| Stale OVS port health check | Yes | Yes | No |
| OVS/OVN metrics server | Yes | Yes | No |
| DPU node lease (only when `dpu-node-lease-renew-interval` is greater than 0) | No | Renews the lease (`RunUpdater`) | Creates and monitors it (`EnsureLease`, `RunMonitor`) |
| Management port | OVS internal port, or VF netdev plus representor when a management port netdev or device plugin resource is configured | Representor only | VF netdev only |
| **DPU node controller** | No | **Yes** | No |

In `dpu` mode the node name passed to ovnkube is the name of the host node it
serves, so `Controller.nodeName` is the host's Kubernetes node name. The node
certificate, when bootstrapped, is requested for the name in `K8S_NODE_DPU`
instead.

Mode validation in `buildOvnKubeNodeConfig`
(`go-controller/pkg/config/config.go`):

- Hybrid overlay cannot be enabled in `dpu` or `dpu-host` mode.
- `dpu` mode must not set `--ovnkube-node-mgmt-port-netdev` or
  `--ovnkube-node-mgmt-port-dp-resource-name`; the representor is derived from
  the host's node annotation.
- `dpu-host` mode must set one of them, and must set the device plugin
  resource name when network segmentation is enabled.
- `--disable-udn-arp-ndp-flood` is rejected in `dpu-host` mode
  (`validateGatewayConfig`).

Other node-mode flags in the same section: `--dpu-node-lease-renew-interval`,
`--dpu-node-lease-duration`, `--simulate-dpu`.

---

## Deployment

`NodeControllerManager.Start` creates and starts the controller near the end
of node start-up, only when `config.IsModeDPU()` is true:

```go
func NewController(
	wf factory.NodeWatchFactory,
	kube kube.Interface,
	kclient kubernetes.Interface,
	networkMgr networkmanager.Interface,
	ovsClient libovsdbclient.Client,
	nodeName string,
) *Controller
```

In DPU mode the node-side network manager is started whenever multi-network
is enabled (`isNetworkManagerRequiredForNode`), which is what lets the
controller resolve NADs.

In the Helm charts the DPU side is the `ovnkube-node-dpu` DaemonSet
(chart `ovnkube-single-node-zone-dpu`), whose `ovnkube-controller` container
runs `ovnkube-controller-with-node` with `OVNKUBE_NODE_MODE=dpu`. The host
side is the `ovnkube-node-dpu-host` DaemonSet with a single `ovnkube-node`
container.

---

## Source Code

- [`go-controller/pkg/node/controllers/dpu/dpu_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/dpu/dpu_controller.go) - `Controller`, start/stop, pod and NAD reconcile entry points, bootstrap from OVS
- [`go-controller/pkg/node/controllers/dpu/dpu_util.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/dpu/dpu_util.go) - per-pod reconcile, representor add/delete, status annotation
- [`go-controller/pkg/node/controllers/dpu/nad_pod_index.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/dpu/nad_pod_index.go) - NAD to pod index
- [`go-controller/pkg/node/controllers/dpu/dpu_util_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/dpu/dpu_util_test.go) - unit tests
- [`go-controller/pkg/util/dpu_annotations.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/util/dpu_annotations.go) - annotation types and helpers
- [`go-controller/pkg/controllermanager/node_controller_manager.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/controllermanager/node_controller_manager.go) - construction

---

## Watches

| Source | Trigger | Filter |
|--------|---------|--------|
| Pod informer (cluster-wide in DPU mode) | add, update, delete | `dpuPodNeedsUpdate`: updates of pods on other nodes are dropped; for this node only a change of the `k8s.ovn.org/dpu.connection-details` annotation, the `k8s.ovn.org/pod-networks` annotation, or `spec.nodeName` is queued |
| Network manager NAD reconciler (`RegisterNADReconciler`) | NAD add, update, delete | `reconcileNAD` requeues only the pods indexed under that NAD |

The NAD path never writes anything itself; `reconcileDPUPod` is the only
writer of representors and annotations.

---

## Pod annotations

Both annotations are JSON maps keyed by NAD key (`default` for the cluster
default network, `<namespace>/<nad>` otherwise, with an index suffix when a
pod references the same NAD more than once).

| Annotation | Written by | Content |
|------------|-----------|---------|
| `k8s.ovn.org/dpu.connection-details` | Host-side CNI (`dpu-host` mode) | `pfId`, `vfId`, `sandboxId`, optional `vfNetdevName` |
| `k8s.ovn.org/dpu.connection-status` | This controller | `Status` (`Ready`), optional `Reason` |

The host-side CNI waits for the status of its NAD to become `Ready` before it
finishes plumbing the sandbox.

---

## Reconciliation Logic

### Initial sync

`Start` registers the NAD reconciler and calls
`controller.StartWithInitialSync` with `bootstrapDPUPodMapFromOVS`, which runs
before any worker:

1. Lists OVS interfaces that carry both `sandbox` and `vf-netdev-name`
   external IDs.
2. Builds, for each pod of this node, the set of NADs already reported
   `Ready`.
3. For every interface whose pod UID (`iface-id-ver`) no longer exists, sets
   the representor link down and deletes the port from `br-int`.
4. For the rest, derives the pod key from `iface-id` (`podKeyFromIfaceID`) and
   records a `dpuConnectionState` in `podStates`. If the pod does not already
   report that NAD as `Ready`, the entry is flagged `revalidate`.

### Per-pod reconcile

`reconcileDPUPod` looks the pod up in the lister. A pod that is gone, is
scheduled on another node, or is host-networked is treated as a deletion. If
the cached state belongs to a different pod UID with the same name, that
state is torn down first. All work for one pod runs under the `podStates` key
lock.

```go
func (c *Controller) handleAddOrUpdateDPUPod(ctx context.Context, podKey string, pod *corev1.Pod, clientSet cni.PodInfoGetter) error
```

1. Parses the connection-details annotation and records the pod under every
   NAD it asks for in the NAD index.
2. Builds the desired state per NAD: the network must be known to the network
   manager (unknown networks are skipped until a NAD event requeues the pod),
   and the representor name is resolved with
   `util.GetDPUOps().GetPortRepresentor(pfId, vfId)`.
3. If nothing is desired, falls through to `handleDeleteDPUPod`.
4. Compares the tracked NADs with the desired ones:
   - no longer desired, or representor/sandbox changed: validate the port and
     schedule it for deletion;
   - flagged `revalidate`: keep the port, configure it again;
   - tracked but missing from OVS: untrack so that it is added again;
   - otherwise keep.
5. Calls `reconcileDPUConnStatus` so the status annotation lists exactly the
   NADs that remain configured. This happens before ports are deleted so the
   host is never told a deleted representor is ready.
6. Sets the stale representors down and deletes their ports from `br-int`.
7. For each desired NAD not tracked any more, `addDPUPodForNAD` builds the
   interface info from the pod's OVN annotation and calls `addRepPort`.

`addRepPort` resolves the representor's device address, calls
`cni.ConfigureOVS` with a two-minute timeout and then sets the NAD's status
to `Ready`. If either step fails on a freshly created port the port is
removed again; a port being revalidated after a restart is left in place and
stays tracked for the next retry.

`handleDeleteDPUPod` validates each tracked representor, clears the status
annotation (when the pod still exists with the same UID), deletes the ports in
one OVSDB transaction and only then drops the pod from `podStates`, so a
failed attempt can be retried.

`validateRepPort` refuses to delete an OVS port whose `sandbox` or NAD
external IDs do not match what the controller expects. That case is logged as
an error and the port is left alone.

---

## What it creates on the node

- An OVS port and interface on `br-int` for each pod NAD, named after the VF
  representor, configured by `cni.ConfigureOVS` (which sets, among others, the
  `iface-id`, `iface-id-ver`, `sandbox` and `vf-netdev-name` external IDs the
  bootstrap relies on).
- Link state changes on representors: set down before a port is deleted.

In the API it writes only the `k8s.ovn.org/dpu.connection-status` pod
annotation.

---

## Testing

Ginkgo specs under `Node DPU tests` in `dpu_util_test.go` cover representor
add and delete, the status annotation, bootstrap from OVS (including orphan
cleanup and revalidation), pod re-creation with the same name, NAD deletion,
the NAD index and `dpuPodNeedsUpdate`.

```bash
cd go-controller
go test ./pkg/node/controllers/dpu/...
```

---

## Troubleshooting

Pod stuck in `ContainerCreating` on a DPU host: compare the two annotations.

```bash
kubectl get pod <pod> -n <namespace> \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/dpu\.connection-details}'
kubectl get pod <pod> -n <namespace> \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/dpu\.connection-status}'
```

- No connection details: the problem is on the host side (CNI in the
  `ovnkube-node` container of the `ovnkube-node-dpu-host` pod).
- Details present but no `Ready` status for the NAD: look at the DPU side.

DPU-side logs (in the DPU cluster):

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-dpu-pod> -c ovnkube-controller | grep -i "representor\|DPU"
```

Useful messages from this package include `Adding VF representor`,
`failed to get VF representor for pod`, `DPU bootstrap: removing orphaned
representor` and `belongs to sandbox ... leaving it in place`.

List the representor ports the controller manages:

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-dpu-pod> -c ovnkube-controller -- \
  ovs-vsctl --columns=name,external_ids find Interface external_ids:vf-netdev-name!=\"\"
```

A UDN pod whose NAD is not yet known to the network manager is skipped
without error (logged at verbosity 5 as `Network of NAD ... not found`) and is
requeued when the NAD event arrives.

---

## References

- [DPU support](../../features/hardware-offload/dpu-support.md)
- [DPU gateway interface configuration](../../features/hardware-offload/dpu-gateway-interface.md)
- [Management Port Device Controller](mgmtportdevice-node-controller.md)
- [Default Node Network Controller](default-node-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
