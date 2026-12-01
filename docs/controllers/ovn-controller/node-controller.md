# Shared Node Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Zone-Level (ovnkube-controller); a second instance runs in ovnkube-cluster-manager
> **Feature Flags**: None (always created). Per-node filtering applies only with `--enable-dynamic-udn-allocation`

---

## Overview

**Purpose**: `NodeController` is the single Node watcher shared by all
network controllers of a process. It owns the Node informer handler and the
work queues, and turns each Node event into one `ReconcileNode` call per
registered network. The network controllers (default network, Layer3 UDN,
Layer2 UDN) no longer watch Nodes themselves: they implement `NodeHandler`
and register with this controller.

It writes nothing to Kubernetes or to the OVN databases. All OVN changes are
made by the handlers.

**Why it exists**:

- one queue item per node/network pair, so a failure in one network is
  retried for that network only;
- node annotations that hold a JSON map for all networks are parsed once per
  node and shared by every handler (`NodeAnnotationCache`);
- with Dynamic UDN, the decision "does this remote node need this network"
  is taken in one place and converted into add and delete reconciles.

| Property | Value |
|----------|-------|
| Controller name | `node-topology` (queues `node-topology-node` and `node-topology-local-node`) |
| Go type | `NodeController`, package `go-controller/pkg/controllers/node` |
| Pod / container | `ovnkube-node` / `ovnkube-controller` (default interconnect deployment) |
| Instances | One per `ovnkube-controller` process, owned by `ControllerManager` |
| Workers | 15 on the shared queue, 15 on the local node queue |
| Retries | Unlimited (`controller.InfiniteAttempts`), default controller rate limiter |
| OVN databases | None directly |

## Deployment

`NewNodeController` is called in `NewControllerManager`
(`go-controller/pkg/controllermanager/controller_manager.go`) with the watch
factory, the network manager interface and the name of the node the process
runs on. The same pointer is passed to `NewDefaultNetworkController` and, from
`ControllerManager.NewNetworkController`, to
`NewLayer3UserDefinedNetworkController`, `NewLayer2UserDefinedNetworkController`
and `NewLocalnetUserDefinedNetworkController`.

`Start` is called twice and is idempotent: by `ControllerManager.Start` before
the network manager starts, and by
`DefaultNetworkController.startNodeReconciliation` before the default network
registers. `ControllerManager.Stop` calls `Stop`.

**Cluster manager instance**: `go-controller/pkg/clustermanager/clustermanager.go`
builds a second instance with `NewController(wf, "clustermanager-node", ...)`
in the `ovnkube-cluster-manager` container. It has no local node, so it has no
local node queue, and its handlers are the `networkClusterController` objects
that allocate per-node subnets and tunnel IDs. The rest of this page describes
the zone instance; the queueing and caching logic is the same.

## Source Code

| File | Content |
|------|---------|
| `go-controller/pkg/controllers/node/node_controller.go` | `NodeController`, `NodeHandler`, queues, registration, reconcile |
| `go-controller/pkg/controllers/node/node_annotation_cache.go` | `NodeAnnotationCache`: parsed annotations keyed by node and raw value |
| `go-controller/pkg/controllers/node/node_annotation_state.go` | `NodeAnnotationState` and the `*ChangedForNetworkWithState` helpers |

```go
type NodeHandler interface {
	GetNetworkName() string
	ReconcileNode(ctx context.Context, oldNode, newNode *corev1.Node, oldState, newState *NodeAnnotationState) error
	SyncNodes(nodes []*corev1.Node) error
}

func NewController(wf *factory.WatchFactory, name string, networkManager networkmanager.Interface) *NodeController
func NewNodeController(wf *factory.WatchFactory, networkManager networkmanager.Interface, nodeName string) *NodeController

func (c *NodeController) Start() error
func (c *NodeController) Stop()
func (c *NodeController) RegisterNetworkController(handler NodeHandler) error
func (c *NodeController) DeregisterNetworkController(netName string)
func (c *NodeController) ReconcileNetwork(nodeName, netName string)
func (c *NodeController) ReconcileNetworkWithPreflight(nodeName string, netName string, preflight func(NodeHandler))
func (c *NodeController) AnnotationCache() *NodeAnnotationCache
```

## Watches

| Resource | Informer | Filter |
|----------|----------|--------|
| `Node` (core/v1) | `WatchFactory.NodeCoreInformer()` | None for remote nodes: every add, update and delete is queued. Handlers decide what is relevant. |

Node is the only watched kind. Network activity per node is not watched but
queried from the network manager (`NodeHasNetwork`) during each reconcile.

## Registered Handlers

| Handler | Registers in | Deregisters in |
|---------|--------------|----------------|
| `DefaultNetworkController` | `startNodeReconciliation` (through `RegisterNodeHandler`) | `Stop`, and when the initial node wait fails |
| `Layer3UserDefinedNetworkController` | `Start`, after `init` | `Stop`, and when `run` fails |
| `Layer2UserDefinedNetworkController` | `Start`, after `init` | `Stop`, and when `run` fails |
| `networkClusterController` (cluster manager instance) | `Start`, when the network has node allocation | `Stop` |

All zone handlers deregister through `BaseNetworkController.DeregisterNodeHandler`.
The localnet UDN controller receives the `NodeController` pointer and uses its
annotation cache, but does not register a handler.

Registering the same network name twice panics (`duplicate node handler
registration for network`).

## Reconciliation Logic

### Queues and keys

There are two queues with the same reconcile function, `reconcileNode`:

- **Shared queue** (`node-topology-node`): a `controller.Controller` on the
  Node informer. Informer events add the plain node name as key.
- **Local node queue** (`node-topology-local-node`): a `controller.Reconciler`
  without informer, used only for the node the process runs on. Network
  controllers wait for their local node during startup, and this queue keeps
  that node from waiting behind remote nodes.

Keys have two forms. `scopedNodeQueueKey` builds `<node>|<network>`; a key
without the separator means "all networks".

### From one node event to per-network calls

1. A Node add or update reaches `nodeNeedsReconcile`. For a remote node it
   returns true and the node name is queued on the shared queue. For the
   local node it calls `ReconcileNetwork` for every registered network, which
   queues `<node>|<network>` keys on the local node queue, and returns false.
   Node deletes are always queued on the shared queue by node name.
2. A worker runs `reconcileNode` with the plain node name. It does no work
   itself: it calls `ReconcileNetwork(nodeName, networkName)` for every
   registered handler and returns. `ReconcileNetwork` picks the local node
   queue or the shared queue by node name.
3. A worker runs `reconcileNode` with a scoped key. It takes the per-network
   lock, loads the handler (a missing handler is not an error) and calls
   `reconcileNodeLocked`.

The work queue deduplicates equal keys, so several events for the same node
and network collapse into one reconcile.

### reconcileNodeLocked

The reconcile is level-driven. The new node comes from the informer lister,
the old node from the controller's own cache of the last successfully applied
node for that network.

1. If the node is not found in the lister, only a delete is reconciled.
2. For a remote node of a user defined network with
   `--enable-dynamic-udn-allocation` (`shouldFilterByRemoteNetworkActivity`),
   the cached activity is compared with `networkManager.NodeHasNetwork`:
    - active to inactive: the node is marked for delete reconciliation and
      only the delete runs;
    - inactive to active: the node is marked so the next call is an add.

   The local node and the default network are never filtered.
3. If a delete is needed, `reconcileDelete` calls
   `handler.ReconcileNode(ctx, oldNode, nil, oldState, nil)`. `oldNode` is
   the cached node, otherwise the latest informer object seen, otherwise a
   stub `Node` that has only the name. On success the per-network entries of
   the node are removed, and the annotation cache entry is removed once no
   network references the node.
4. Otherwise `reconcileUpdate` calls
   `handler.ReconcileNode(ctx, oldNode, newNode, oldState, newState)`.
   `oldNode` and `oldState` are nil when the node is marked as needing
   reconciliation (after registration, or when it became active), so the
   handler treats the call as an add. On success `newNode` becomes the cached
   node and the mark is removed.

A pending delete is reconciled before the add or update of the same key.

### Cached state

All maps below are protected by `stateMu`, keyed by network and then node,
and removed for a network by `DeregisterNetworkController`.

| Field | Content |
|-------|---------|
| `nodeCache` | Last node object for which `ReconcileNode` succeeded. Source of `oldNode`. |
| `latestInformerNodeCache` | Latest node object passed to a handler, also when it failed. Used only as `oldNode` for a delete when `nodeCache` has no entry. |
| `nodeReconciliation` | Nodes to treat as new. The boolean is true when a delete is pending. |
| `nodeActive` | Node/network pairs that are active. |
| `nodeNetworks` | Reverse index of `nodeActive` (node to networks), used to know when a node has no network left. |
| `annotationCache` | `NodeAnnotationCache`, keyed by node only. |

Cached node pointers are informer objects and must not be modified.

### Annotation cache and state

`NodeAnnotationCache` keeps, per node and annotation, the raw string and its
parsed value. A lookup is a hit only when the raw string is unchanged, so an
annotation update that does not touch a JSON map costs no parsing. It covers
the network ID, Layer2 tunnel ID, L3 gateway config and node subnets
annotations.

`NodeAnnotationState` is the parse-once view of one node object that is
passed to handlers, with the accessors `Subnets(netName)` and
`TunnelID(netName)`. Handlers compare two states with:

```go
func NodeSubnetAnnotationChangedForNetworkWithState(oldState, newState *NodeAnnotationState, netName string) bool
func TunnelIDAnnotationChangedForNetworkWithState(oldState, newState *NodeAnnotationState, netName string) bool
func GatewayAnnotationChangedForNetworkWithState(oldState, newState *NodeAnnotationState, netName string) bool
```

Each returns false when either state is nil or when the annotation is not set
or fails to parse on either side. Parse errors other than "not set" are
logged.

The state for the old node is built without updating the cache, so an older
snapshot cannot replace the latest parsed value. The network controllers get
the cache through `AnnotationCache()`.

### Ordering and locking

- **Per-network lock**: `handlers` is a `syncmap.SyncMap` and registration,
  deregistration, `reconcileNode` for a scoped key and the preflight of
  `ReconcileNetworkWithPreflight` all run under `DoWithLock(netName)`. A
  network therefore reconciles one node at a time, while different networks
  proceed in parallel on the queue workers.
- **`stateMu`**: read/write lock for the maps listed above.
- **`startMu`**: makes `Start` idempotent.
- The annotation cache locks per node.

### Sync on registration

`RegisterNetworkController` stores the handler and runs `bootstrapNetwork`
while holding the per-network lock:

1. list all nodes and call `handler.SyncNodes(nodes)`, the handler's initial
   full-network sync;
2. mark every node as needing reconciliation, so its first call is an add;
3. reconcile the local node synchronously with `reconcileNodeLocked`. If that
   fails, a warning is logged and the node is queued on the local node queue;
   registration itself does not fail;
4. queue every other node as `<node>|<network>`.

If listing nodes or `SyncNodes` fails, the handler is removed again and the
error is returned to the network controller's `Start`.

### Requesting a node reconcile

Other controllers do not touch the queues; they call:

| Caller | Call | Reason |
|--------|------|--------|
| `BaseNetworkController.HandleNetworkRefChange` and the Layer2/Layer3 overrides | `ReconcileNetwork` | Dynamic UDN: a network became active or inactive on a node. Layer2/Layer3 first mark a node that became active for interconnect sync. |
| `BaseNetworkController.doReconcile` | `ReconcileNetworkWithPreflight` | Network configuration changed in a way that affects the local node (advertisement or subnets). |
| `uplinkStateController.requestNetworkGatewaySync` | `ReconcileNetworkWithPreflight` | `UplinkState` of the local node changed; calls `MarkGatewaySyncNeeded` on the handler. See [UplinkState Zone Controller](uplinkstate-controller.md). |

The preflight function runs under the per-network lock before the key is
queued. Callers use it to set a "dirty" mark in the handler that an in-flight
`ReconcileNode` for the same network cannot clear afterwards.

### Errors and retries

An error returned by a handler is returned to the work queue, which re-adds
the same `<node>|<network>` key with the rate limiter of
`controller.DefaultRateLimiter`. There is no retry limit. Other networks of
the same node are not affected. After a failed update the cached node is left
unchanged, so the next attempt compares against the last good state. Informer
lister errors other than NotFound are retried in the same way.

There are no dedicated Prometheus metrics for this controller.

## Testing

Unit tests, in `go-controller/pkg/controllers/node/`:

- `node_controller_test.go`: start failure, bootstrap failure, duplicate
  registration, deregistration cleanup, key round trip, per-network scoping,
  preflight serialization, Dynamic UDN active/inactive transitions, delete
  fallbacks, local node queue routing and retries.
- `node_annotation_cache_test.go`: cache hit, miss and stale raw value, node
  removal, old snapshots not overwriting the cache.

```bash
cd go-controller
go test ./pkg/controllers/node/...
```

The network controller unit tests in `go-controller/pkg/ovn` and
`go-controller/pkg/clustermanager` build a real `NodeController` and exercise
it together with the handlers.

## Troubleshooting

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep node-topology
```

| Log or error text | Meaning |
|-------------------|---------|
| `Controller node-topology-node: error found while processing <node>\|<network>` | A handler returned an error for a remote node; the key is retried. |
| `Controller node-topology-local-node: error found while processing ...` | Same for the local node. |
| `node-topology: failed to reconcile local node ... for network ..., retrying` | The synchronous local node reconcile at registration failed, for example because node annotations are not set yet. |
| `node-topology: failed to delete node ... for network ...` | The delete reconcile of a handler failed; the add or update of that key waits for it. |
| `node-topology: failed to bootstrap network ...` | Listing nodes or `SyncNodes` failed; the network controller did not start. |
| `failed to start UDN node topology controller` | `Start` failed in `ControllerManager.Start`. |
| `failed waiting for local node ... logical switch ... for network ...` | The default network controller did not see its local node switch after registering. |

In the cluster manager instance the controller name is `clustermanager-node`
and the container is `ovnkube-cluster-manager`.

## References

- [Default Network Controller](default-network-controller.md)
- [Layer3 UDN Network Controller](udn-layer3-network-controller.md)
- [Layer2 UDN Network Controller](udn-layer2-network-controller.md)
- [NAD Controller](../networkmanager/nad-controller.md) (source of `NodeHasNetwork`)
- [Dynamic UDN](../../features/user-defined-networks/dynamic-udn.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
