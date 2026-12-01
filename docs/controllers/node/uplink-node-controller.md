# Uplink Node Controllers

> **Last Updated**: 2026-12-01
> **Controller Type**: Node-Level (ovnkube-node)
> **Feature Flags**: `--enable-uplink` together with `--enable-network-segmentation` (which requires `--enable-multi-network`)

---

## Overview

Two node-level controllers publish the per-node
[`UplinkState`](../../api-reference/crds/uplinkstate.md) of every
[`Uplink`](../../api-reference/crds/uplink.md) that selects the local node.
They write disjoint parts of the same object and never write each other's
conditions.

| | Uplink discovery controller | UplinkState gateway status controller |
|---|---|---|
| Go type | `Controller` in package `go-controller/pkg/node/uplink` | `UplinkStateGatewayStatusController` in package `go-controller/pkg/node` |
| Job | Create/delete the local `UplinkState`; discover the host interface and OVS bridge | Aggregate the gateway programming results reported by the local CUDN gateways |
| Condition it owns | `Resolved` (`HostDataReady` on a DPU-host) | `GatewayReady` (`HostGatewayReady` on a DPU-host) |
| Reads | Netlink (link, addresses, routes), OVSDB, the Node's gateway annotation | In-memory reports from `UserDefinedNetworkGateway` |
| Programs the dataplane | No | No |

Neither controller configures bridges, flows or VRFs. That is done by each
CUDN's `UserDefinedNetworkGateway` (`go-controller/pkg/node/gateway_udn.go`),
which watches the `UplinkState` and reports its results to the gateway status
controller.

**Deployment**: both run in `ovnkube-node`. In the default interconnect
deployment that is the `ovnkube-controller` container of the `ovnkube-node`
pod, one instance per node. In a split DPU deployment an instance runs on
the DPU and another on the DPU-host, with different responsibilities (see
[Node modes](#node-modes)).

**Source Code**:

- Discovery: [`go-controller/pkg/node/uplink/controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/uplink/controller.go), tests `go-controller/pkg/node/uplink/controller_test.go`
- Gateway status: [`go-controller/pkg/node/uplink_state_gateway_status_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/uplink_state_gateway_status_controller.go), tests `go-controller/pkg/node/uplink_state_gateway_status_controller_test.go`
- Wiring: `go-controller/pkg/controllermanager/node_controller_manager.go`
- Shared helpers: `go-controller/pkg/uplink/names.go`, `go-controller/pkg/uplink/selection.go`

Both are constructed in `NewNodeControllerManager` when
`util.IsUplinkEnabled()` is true:

```go
func NewController(nodeName string, wf factory.NodeWatchFactory, ovnClient *util.OVNNodeClientset, ovsClient libovsdbclient.Client) *Controller

func NewUplinkStateGatewayStatusController(
	nodeName string,
	uplinkClient uplinkclientset.Interface,
	uplinkStateInformer uplinkinformers.UplinkStateInformer,
) *UplinkStateGatewayStatusController
```

The gateway status controller is started first, before the network manager,
so that it exists when the per-network gateways come up. The discovery
controller is started after the network manager and before the default node
network controller. The gateway status controller instance is also handed to
every `UserDefinedNetworkGateway`.

---

## Node modes

`config.OvnKubeNode.Mode` decides which side does what.

| Mode | Discovery controller | Gateway status controller |
|------|----------------------|---------------------------|
| `full` | Discovers host data with netlink and the bridge with OVSDB. Writes all discovery fields and `Resolved`. Field manager `ovnkube-node-uplink-controller` | Writes `GatewayReady`. Field manager `ovnkube-node-uplink-gateway-controller` |
| `dpu-host` | Discovers host data with netlink only (no OVS client). Writes `type`, `hostInterfaceName`, `macAddress`, `ipAddresses`, `defaultGateways`, `hostFunction` and `HostDataReady`. Field manager `ovnkube-node-uplink-controller-dpu-host` | Writes `HostGatewayReady`. Field manager `ovnkube-node-uplink-host-gateway-controller` |
| `dpu` | Reads host data from the `UplinkState` status, resolves the bridge, writes `type`, `ovsBridge` and `Resolved`. Field manager `ovnkube-node-uplink-controller-dpu` | Writes `GatewayReady`. Field manager `ovnkube-node-uplink-gateway-controller` |

All status writes are server-side apply with `Force: true`, so the two sides
of a split DPU deployment co-own one object without overwriting each other.

---

## Uplink discovery controller

### Watches

Three queues, each with one worker, unlimited retries and
`discoveryRateLimiter()`: the default controller rate limiter with the
per-item exponential backoff capped at 30 seconds, because retries are what
re-poll host and OVS state.

| Queue name | Resource | Reconciler | Enqueued on update when |
|------------|----------|------------|-------------------------|
| `ovnkube-node-uplink-controller` | `Uplink` | `reconcileUplink` | `spec` changed or deletion timestamp set/cleared |
| `ovnkube-node-uplink-state-controller` | `UplinkState` | `reconcileUplinkState` | `spec`, `status`, labels, annotations or owner references changed |
| `ovnkube-node-uplink-node-controller` | `Node` | `reconcileNode` | Local node only: labels, the L3 gateway annotation, the chassis ID annotation, or the deletion timestamp changed |

The node watch factory creates the `UplinkState` informer with the field
selector `spec.nodeName=<local node>`.

Additional triggers that are not Kubernetes events:

- **OVS bridge add/delete**. When the process has an OVS client, `Start`
  registers a cache event handler; any add or delete in the OVS `Bridge`
  table re-runs discovery for all local states (`handleOVSBridgeEvent`).
- **Missing default gateway**. While the host interface has an address in an
  IP family but no default gateway for it, the state is re-polled every 30
  seconds (`repollMissingDefaultGateways`). This is not an error and does
  not change any condition. The DPU side does not re-poll; it is driven by
  the DPU-host's status updates.
- **Failed discovery**. Every failure returns an error after writing the
  condition, so the rate-limited retry re-polls netlink and OVSDB, which
  produce no Kubernetes events.

### Reconciliation Logic

```go
func (c *Controller) reconcileUplink(_ context.Context, key string) error
```

1. Uplink not found: delete the local state `uplinkutil.StateName(key, node)`.
2. Select the node config for the local Node (`uplinkutil.SelectNodeConfig`).
   If no entry selects the node, delete the local state.
3. `ensureUplinkState`: create the state if missing, with
   `spec.uplinkName`/`spec.nodeName`, a controller owner reference to the
   Uplink (`blockOwnerDeletion: false`), and the node config's `type` and
   `hostInterfaceName` in `status` (the DPU side does not seed
   `hostInterfaceName`). For an existing state, labels, annotations and
   owner references are brought back to the desired value with an update.
   A state whose spec identity does not match is ignored with the warning
   `Ignoring Uplink "<uplink>" on node "<node>": ...`.
4. If several entries select the node, write the owned condition as `False`
   with reason `NodeSelectorOverlap` and return the error.
5. Otherwise enqueue the state for discovery.

`reconcileNode` enqueues all Uplinks when the local Node changes.

```go
func (c *Controller) reconcileUplinkState(_ context.Context, key string) error
```

For a state that was deleted, `reconcileOwnerOfDeletedUplinkState` finds the
owning Uplink by forward-computing state names and re-enqueues it
(rate-limited) so the state is recreated, unless the Uplink is terminating.

For an existing state, discovery proceeds in this order; the first failure
writes the owned condition with the reason shown and returns the error for
retry:

| Step | Applies to | Failure reason |
|------|-----------|----------------|
| Re-select the node config; delete the state if the node is no longer selected | all | `NodeSelectorOverlap` |
| Host data from `status` (`hostInterfaceStateFromStatus`): `hostInterfaceName` must match the node config, `macAddress` must parse, at least one IP address | `dpu` | `WaitingForDPUHost` |
| Host data from netlink (`netlinkHostInterfaceDiscoverer.Discover`): link, usable MAC, IP addresses, default gateways, and on a DPU-host the SR-IOV host function | `full`, `dpu-host` | `HostInterfaceNotFound`, `InvalidHostInterface`, `GatewayInfoUnavailable` |
| **DPU-host stops here** and writes `HostDataReady=True`, reason `HostDataDiscovered` | `dpu-host` | |
| Default gateway bridge from the Node's `k8s.ovn.org/l3-gateway-config` annotation (`defaultGatewayBridgeName`) | `full`, `dpu` | `GatewayInfoUnavailable` |
| Resolve the OVS bridge | `full`, `dpu` | `BridgeNotFound` |
| Validate the bridge (`validateBridgeUplink`) | `full`, `dpu` | `BridgeInvalid`, `DefaultGatewayBridgeUnsupported`, `BridgeUplinkNotFound`, `InvalidHostInterface` |
| Write `Resolved=True`, reason `Resolved` | `full`, `dpu` | |

**Bridge resolution in full mode** (`defaultOVSBridgeResolver.Resolve`), in
order:

1. an OVS bridge named like the host interface;
2. the bridge that has a port or interface with that name;
3. the bridge that has the interface's representor
   (`util.GetNetdeviceRepresentorName`), for SmartNIC VF/SF interfaces.

**Bridge resolution on a DPU**:

1. If the DPU-host published `status.hostFunction`, `ResolveByHostFunction`
   finds the representor of that PF/VF and its bridge. The representor must
   peer with the published host MAC when that MAC is readable.
2. If there is no host function, or step 1 fails (logged as a warning),
   `ResolveByHostMAC` scans every bridge except `br-int` for a representor
   whose host peer MAC is the published MAC.

The `Resolved` message records which path succeeded:
`Uplink DPU bridge discovery succeeded via host function` or `... via host MAC`.

**Bridge validation** rejects `br-int`, rejects the node's default shared
gateway bridge, and requires a discoverable physical uplink port
(`BridgeUplink`): the single `system`-type port of the bridge (host-facing
representors are ignored on a DPU), else the bridge's `bridge-uplink`
external ID, else the bridge name without its `br` prefix; the resulting
name must exist as an OVS interface. In full mode the host interface must
not itself be that physical uplink port.

**Default gateways** (`defaultGatewaysForLink`) are the distinct next hops
of the lowest-metric default routes that leave through the host interface,
per IP family, keeping only the highest-weight next hops. Routes are read
from the VRF table when the interface is enslaved to a VRF, otherwise from
the main table. More than 256 distinct next hops fails discovery with
`GatewayInfoUnavailable`.

### What it writes

| Object | Write |
|--------|-------|
| `UplinkState` | Create (identity, owner reference, initial status) |
| `UplinkState` | Update of labels, annotations, owner references when they drift |
| `UplinkState` | Server-side apply of the status fields and the condition its mode owns |
| `UplinkState` | Delete when the Uplink is gone or no longer selects the node |

Status is only applied when the desired status differs from the cached one.
In the split DPU modes the comparison starts from the current status so that
fields owned by the peer are preserved.

---

## UplinkState gateway status controller

### Purpose

Several CUDNs on a node can use the same Uplink. Each one programs its own
gateway and may succeed or fail independently. This controller folds those
per-network results into a single condition on the `UplinkState`, without
serializing or owning any dataplane work.

### Inputs

| Input | Source |
|-------|--------|
| `ReportNetworkResult` | Called by `UserDefinedNetworkGateway` after each gateway reconcile of a network that has an Uplink, with the `UplinkState` UID and configuration fingerprint the reconcile observed and its error (or nil) |
| `ReportNetworkDeleted` | Called from the gateway's `Cleanup`. On success the network is removed from the aggregate; on failure it is recorded as a failed result |
| `SyncNetworks` | Called by `NodeControllerManager.CleanupStaleNetworks` with the valid networks; drops results for networks that are gone and seeds publication |
| `UplinkState` informer | Queue `uplink-state-gateway-status-controller`, one worker; tracks object lifecycle only and makes no API calls |

```go
func (c *UplinkStateGatewayStatusController) ReportNetworkResult(
	network util.NetInfo,
	observedUID k8stypes.UID,
	observedFingerprint uplinkGatewayFingerprint,
	reconcileErr error,
)
```

Publication is done by a separate keyed reconciler,
`uplink-state-gateway-status-publisher`, with two workers. Every trigger
enqueues the state name with a 100 ms delay so that reports from several
networks sharing an Uplink collapse into one write. API calls use a 30
second timeout and are retried independently of gateway programming.

### Guarding against stale reports

A report describes gateway programming against a specific version of the
discovered configuration. Two identifiers keep old results from being
published against a newer object:

- **UID**. A deleted and recreated `UplinkState` has a new UID. Results that
  observed another UID are discarded, and deleting the state retires the
  in-memory aggregate so queued publications for the old object are dropped.
- **Fingerprint** (`uplinkGatewayFingerprint` in `gateway_udn.go`): host
  interface name, bridge name, MAC, IP addresses, default gateways and host
  function. When the fingerprint of the current state differs from the one a
  result observed, the result is discarded; when a result arrives for a new
  fingerprint, results recorded for the previous one are cleared. On a
  DPU-host the bridge and host function are excluded, since the DPU owns and
  consumes them.

The informer filter (`uplinkStateNeedsUpdate`) ignores updates that only
change `GatewayReady`/`HostGatewayReady`, so the controller's own writes do
not feed back, but it does react when its condition is missing from the
object and republishes it.

### Condition computation

`gatewayCondition` produces the condition from the recorded per-network
results:

| Recorded results | Status | Reason |
|------------------|--------|--------|
| None | `True` | `NoActiveCUDNs` |
| All succeeded | `True` | `GatewayConfigured` |
| At least one failed | `False` | First present of `UplinkConfigurationConflict`, `UplinkVRFAttachmentFailed`, `UplinkBridgeMappingFailed`, `UplinkGatewayProgrammingFailed` |

A failure's reason is the one attached by the gateway code with
`newUplinkGatewayError`; an error without one counts as
`UplinkGatewayProgrammingFailed`. The failure message lists at most three
networks, each as `<network>=<reason>: <error>` with the error truncated to
160 characters.

The write is a server-side apply of only the condition, pinned to the
observed object UID. It is skipped when the same status, reason and message
were already applied or are already on the object.

---

## Configuration

| Flag | Config file | Effect |
|------|-------------|--------|
| `--enable-uplink` | `[ovnkubernetesfeature] enable-uplink` | Both controllers are created only when this and network segmentation are enabled |

The node mode (`full`, `dpu`, `dpu-host`) selects the behaviour described in
[Node modes](#node-modes). The intervals mentioned on this page (30 second
backoff cap, 30 second default-gateway re-poll, 100 ms publication delay,
30 second API timeout) are constants in the source, not flags.

There are no dedicated Prometheus metrics and no Kubernetes events for
either controller; conditions on the `UplinkState` are the observable
output.

---

## Testing

| Area | Location | Examples |
|------|----------|----------|
| Discovery, full mode | `go-controller/pkg/node/uplink/controller_test.go` | `TestNodeUplinkControllerPublishesResolvedState`, `TestNodeUplinkControllerRejectsDefaultGatewayBridge`, `TestNodeUplinkControllerRecreatesDeletedState`, `TestOVSBridgeEventsRediscoverUplinkStates` |
| Discovery, split DPU | same file | `TestNodeUplinkControllerDPUHostPublishesHostData`, `TestNodeUplinkControllerDPUUsesHostState`, `TestNodeUplinkControllerDPUBridgeResolutionPath` |
| Default gateways | same file | `TestDefaultGatewaysForLink`, `TestNetlinkHostInterfaceDiscovererDefaultGatewayLimit`, `TestNodeUplinkControllerRepollsWhileDefaultGatewaysMissing` |
| Gateway status aggregation | `go-controller/pkg/node/uplink_state_gateway_status_controller_test.go` | `TestUplinkStateGatewayStatusControllerAggregatesReportedNetworks`, `TestUplinkStateGatewayStatusControllerBatchesStatusForNetworksSharingUplink` |
| Stale report rejection | same file | `TestUplinkStateGatewayStatusControllerRejectsOldConfigurationResult`, `TestUplinkStateGatewayStatusControllerOldCompletionDoesNotUpdateRecreatedLifecycle` |
| CRD admission | `test/crd-integration/uplinkstate_test.go` | `status.defaultGateways` bounds and the ownership admission policy |
| End to end | `test/e2e/uplink.go` (label `feature.Uplink`) | `recreates an UplinkState deleted out of band`, `keeps one writer per condition and recovers a missing host interface` |

```bash
cd go-controller
go test ./pkg/node/uplink/...
go test ./pkg/node/ -run 'UplinkState|UplinkGateway'
```

---

## Troubleshooting

```bash
# Local state and all four conditions
kubectl get uplinkstates --field-selector spec.nodeName=worker-a -o wide
kubectl get uplinkstate tenant-blue.worker-a -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.reason}: {.message}{"\n"}{end}'

# Who wrote what (field managers)
kubectl get uplinkstate tenant-blue.worker-a -o yaml --show-managed-fields

# Controller logs (default interconnect deployment)
kubectl logs -n ovn-kubernetes <ovnkube-node pod on worker-a> -c ovnkube-controller | grep -i uplink

# Discovery inputs, on the node
ip -d link show ovsbr1
ip route show default
ovs-vsctl show
kubectl get node worker-a -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/l3-gateway-config}'
```

| Symptom | Cause and check |
|---------|-----------------|
| No `UplinkState` for the node | The Uplink does not select the node (compare labels), or the controller is not running: look for `OVN-Kubernetes node Uplink controller started` |
| `Resolved=False/HostInterfaceNotFound` | Message `host interface <name> was not found: ...`. The interface named in the node config does not exist on this node |
| `Resolved=False/InvalidHostInterface` | Either `host interface <name> has no usable MAC address`, or `host interface <name> is the physical uplink port for OVS bridge <bridge>`: point `hostInterfaceName` at the bridge interface (or VF), not at the physical NIC enslaved to the bridge |
| `Resolved=False/BridgeNotFound` | No bridge, port or representor matches the host interface. On a DPU the message is `failed to find DPU bridge for host MAC <mac>` |
| `Resolved=False/BridgeUplinkNotFound` | The bridge has no single `system` port, no `bridge-uplink` external ID, and its name does not yield an existing interface. OVS-level bonds are not supported as the uplink port |
| `Resolved=False/DefaultGatewayBridgeUnsupported` | The interface resolves to the bridge in the node's `k8s.ovn.org/l3-gateway-config` annotation; use a separate bridge |
| `Resolved=False/GatewayInfoUnavailable` with `default shared gateway bridge is not available for node` | The Node's gateway annotation is not populated yet; the controller reconciles again when it changes |
| `Resolved=False/WaitingForDPUHost` | Message is `waiting for DPU-host state for interface ...`, `... MAC address ...` or `... IP addresses ...`. Check `HostDataReady` and the `ovnkube-node` logs on the DPU-host |
| `GatewayReady` condition absent | No result and no sync has been published yet, or the state was just recreated; the controller republishes a missing condition on the next event |
| `GatewayReady=False` | The message carries the CUDN network name and error. Fix the cause; the gateway retries and the next result replaces the failed one |
| Log line `UplinkState <name> was deleted, reconciling Uplink <uplink> to recreate it` | Something deleted the state out of band; the controller recreates it |

---

## References

- [UplinkState API Reference](../../api-reference/crds/uplinkstate.md)
- [Uplink API Reference](../../api-reference/crds/uplink.md)
- [Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md)
- [DPU support](../../features/hardware-offload/dpu-support.md)
- [Uplink Cluster Controller](../cluster-manager/uplink-cluster.md) (aggregates readiness, removes stale states)
- [UplinkState Zone Controller](../ovn-controller/uplinkstate-controller.md) (triggers OVN gateway sync)
- [User Defined Node Network Controller](userdefinednode-network-controller.md) (owns the per-network gateway)
- [OKEP-6019: VRF-Lite with Shared Gateway Mode using Uplinks](../../okeps/okep-6019-vrf-lite-shared-gateway-external-bridges.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
