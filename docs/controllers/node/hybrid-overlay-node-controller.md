# Hybrid Overlay Node Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Node-Level (ovnkube-node, and the standalone `hybrid-overlay-node` binary)
> **Architecture Mode**: Interconnect
> **Feature Flag**: `--enable-hybrid-overlay`

---

## Overview

Hybrid overlay connects pods on OVN-Kubernetes nodes with pods on nodes that
are excluded from the OVN overlay (selected by `--no-hostsubnet-nodes`),
using VXLAN tunnels. See the
[Hybrid Overlay feature documentation](../../features/hybrid-overlay.md) for
requirements and subnet ownership.

The node side is one wrapper type, `controller.Node`, that feeds node and pod
events to an OS- and role-specific implementation of the internal
`nodeController` interface:

| Implementation | File | Runs in | Role |
|----------------|------|---------|------|
| `NodeController` (Linux) | `node_linux.go`, `ovn_node_linux.go` | ovnkube-node on OVN nodes | Builds the `br-ext` bridge, VXLAN port and OpenFlow flows towards hybrid overlay nodes |
| `HONodeController` (Linux) | `ho_node_linux.go` | `hybrid-overlay-node` binary on a Linux hybrid overlay node | Annotates its node with the distributed router MAC; strips OVN pod annotations |
| `NodeController` (Windows) | `ho_node_windows.go`, `overlay_windows.go` | `hybrid-overlay-node` binary on a Windows node | Creates the HNS overlay network and remote subnet policies |

### Key Characteristics

| Property | Value |
|----------|-------|
| **Package** | `go-controller/hybrid-overlay/pkg/controller` |
| **Pod / Container (OVN nodes)** | `ovnkube-node` / `ovnkube-controller` |
| **Event handlers** | `node`, `pod` (`informer.NewDefaultEventHandler`) |
| **Networks** | Cluster default network, IPv4 |
| **Writes (OVN node)** | OVS bridge `br-ext`, ports `int`, `ext`, `ext-vxlan`, OpenFlow flows, kernel routes via `ovn-k8s-mp0` |
| **Writes (hybrid overlay node)** | Node annotation `k8s.ovn.org/hybrid-overlay-distributed-router-gateway-mac`; removal of pod annotation `k8s.ovn.org/pod-networks` |
| **Metrics** | No dedicated metrics |

---

## Deployment

```go
func NewNode(
	kube kube.Interface,
	nodeName string,
	nodeInformer cache.SharedIndexInformer,
	podInformer cache.SharedIndexInformer,
	eventHandlerCreateFunction informer.EventHandlerCreateFunction,
	isHONode bool,
) (*Node, error)

func (n *Node) Run(stopCh <-chan struct{})
```

There are two call sites:

- **ovnkube-node.** `DefaultNodeNetworkController.Start`
  (`go-controller/pkg/node/default_node_network_controller.go`) calls `NewNode`
  with `isHONode=false` when `config.HybridOverlay.Enabled` is set, and runs it
  in a goroutine. When the feature is disabled, the same code path instead
  removes a possibly stale `br-ext` bridge and the `int` port on `br-int`.
- **`hybrid-overlay-node` binary.**
  `go-controller/hybrid-overlay/cmd/hybrid-overlay-node/hybrid-overlay-node.go`
  calls `NewNode` with `isHONode=true`. It takes a `--node` flag for the node
  name, and `--windows-service` to run as a Windows service.

On Linux, `newNodeController` picks `HONodeController` or `NodeController`
from `isHONode`. On Windows the build provides a single `NodeController`.

### Configuration

`config.HybridOverlay` (`HybridOverlayConfig` in
`go-controller/pkg/config/config.go`), config file section `[hybridoverlay]`:

| CLI flag | Config key | Meaning |
|----------|-----------|---------|
| `--enable-hybrid-overlay` | `enabled` | Enables the feature |
| `--hybrid-overlay-cluster-subnets` | `cluster-subnets` | Subnets for hybrid overlay nodes, `CIDR/hostsubnetlength` entries |
| `--hybrid-overlay-vxlan-port` | `hybrid-overlay-vxlan-port` | VXLAN UDP port, default 4789, must not exceed 65535 |

Related: `--no-hostsubnet-nodes` (`[kubernetes]` section) is the label
selector that marks nodes as hybrid overlay nodes (`util.NoHostSubnet`).

Deployment wiring: `OVN_HYBRID_OVERLAY_ENABLE` and
`OVN_HYBRID_OVERLAY_NET_CIDR` in `dist/images/ovnkube.sh`; Helm values
`global.enableHybridOverlay` and `global.hybridOverlayNetCidr`.

Hybrid overlay cannot be combined with `dpu` or `dpu-host` node mode; config
validation rejects it.

---

## Source Code

- [`node.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/hybrid-overlay/pkg/controller/node.go) - `Node`, `NewNode`, `Run`, event filters
- [`node_linux.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/hybrid-overlay/pkg/controller/node_linux.go) - `NodeController` struct, `newNodeController`
- [`ovn_node_linux.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/hybrid-overlay/pkg/controller/ovn_node_linux.go) - `NodeController` methods
- [`ho_node_linux.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/hybrid-overlay/pkg/controller/ho_node_linux.go) - `HONodeController`
- [`ho_node_windows.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/hybrid-overlay/pkg/controller/ho_node_windows.go) - Windows `NodeController`
- [`go-controller/hybrid-overlay/pkg/types/types.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/hybrid-overlay/pkg/types/types.go) - annotations, VNI, init states
- Tests: `ovn_node_linux_test.go`, `ho_node_linux_test.go`

```go
type nodeController interface {
	AddPod(*corev1.Pod) error
	DeletePod(*corev1.Pod) error
	AddNode(*corev1.Node) error
	DeleteNode(*corev1.Node) error
	RunFlowSync(<-chan struct{})
	EnsureHybridOverlayBridge(node *corev1.Node) error
}
```

---

## Watches

| Resource | Add/update goes to | Delete goes to | Update filter |
|----------|--------------------|----------------|---------------|
| `Node` | `AddNode` | `DeleteNode` | `nodeChanged`: subnet, first internal IP, distributed router MAC or IP annotation, or `NoHostSubnet` membership changed |
| `Pod` | `AddPod` (only pods with `spec.nodeName` equal to this node) | `DeletePod` | `podChanged`: IPs or MAC in the default network pod annotation changed |

### Node annotations

| Annotation | Set by | Used for |
|------------|--------|----------|
| `k8s.ovn.org/hybrid-overlay-node-subnet` | ovnkube-cluster-manager (`hybridOverlayNodeEnsureSubnet`) | Pod subnet of a hybrid overlay node |
| `k8s.ovn.org/hybrid-overlay-distributed-router-gateway-mac` | ovnkube-controller for OVN nodes (`handleHybridOverlayPort`); `HONodeController` for Linux hybrid overlay nodes | Destination MAC for tunnelled traffic |
| `k8s.ovn.org/hybrid-overlay-distributed-router-gateway-ip` | ovnkube-controller (`allocateHybridOverlayDRIP`) | IP of the node's hybrid overlay port |

The OVN-side logical topology (the `int-<node>` logical port, router policies
and routes) is created by the default network controller in
`go-controller/pkg/ovn/hybrid.go`, not by this controller.

---

## Reconciliation Logic: NodeController on OVN nodes

`Run` starts the node handler, the pod handler and the flow sync loop.

### Local node

`AddNode` for the local node calls `EnsureHybridOverlayBridge`, then, once,
replays `AddPod` for every local pod. Initialisation progresses through
`InitialStartup`, `DistributedRouterInitialized` and `PodsInitialized`.

`EnsureHybridOverlayBridge`:

1. Reads the gateway router IPv4 address and waits for the node's logical
   switch subnet (`getLocalNodeSubnet`, up to 300 seconds).
2. Requires the distributed router MAC and IP annotations on the node. If the
   MAC annotation is missing it returns without error and is retried on the
   next node event; a missing IP annotation is an error.
3. Creates `br-ext` with `fail_mode=secure` and pins its MAC address.
4. Creates the patch pair `int` (on `br-int`, with
   `external-ids:iface-id=int-<node>`) and `ext` (on `br-ext`).
5. Adds the VXLAN port `ext-vxlan` on `br-ext` with flow-based remote IP and
   key and the configured destination port.
6. Adds kernel routes to the hybrid overlay subnets via the distributed
   router IP on `ovn-k8s-mp0` (`createOrReplaceRoutes`): one per configured
   cluster subnet, or one per node with a hybrid overlay subnet annotation
   when no cluster subnet is configured.
7. Stores the base flows under cache key `0x0`: default drops in tables 0, 1,
   2, 10 and 20, the ARP responder for the distributed router IP, dispatch of
   incoming VXLAN traffic to table 10, ARP handling for external gateways in
   table 2, and return-path fix-ups for host-network and NodePort traffic.

When already initialised, a change of the distributed router IP or MAC
annotation goes through `handleHybridOverlayMACIPChange`, which replaces the
routes and rewrites the cached flows (`recalculateFlowCache`).

### Remote nodes

`AddNode` for another node first makes sure the local bridge is initialised,
then calls `hybridOverlayNodeUpdate`:

- A node that does not match `NoHostSubnet`, or that lacks a subnet, internal
  IP or distributed router MAC, is cleaned up through `DeleteNode`.
- Otherwise three flows are cached under a cookie derived from the node name
  (`nameToCookie`): an ARP responder for the remote subnet, and two table 0
  flows that send traffic for the remote subnet to `ext-vxlan` with tunnel ID
  `HybridOverlayVNI` (4097), the remote node IP as tunnel destination and the
  remote distributed router MAC as destination MAC. The higher priority one
  rewrites the source of traffic coming from the gateway router IP to the
  distributed router IP.
- With no configured cluster subnets, a kernel route to the remote subnet is
  added.

`DeleteNode` drops the node's flows from the cache and, with no configured
cluster subnets, deletes the route.

### Pods

`AddPod` ignores host-network pods and removes flows for completed pods or
pods without an OVN annotation. For each IPv4 pod IP it caches one table 10
flow, keyed by a cookie derived from the IP (`podIPToCookie`), that rewrites
the MACs and outputs to `ext`. IPv6 addresses are skipped. `DeletePod` removes
the cache entries.

### Flow sync

All flows live in `flowCache`. `RunFlowSync` calls `syncFlows` at start, every
30 seconds, and whenever `requestFlowSync` signals. `syncFlows` dumps table 20
of `br-ext` to preserve learned flows that belong to a cached pod, then
replaces all flows on the bridge with the cache content
(`util.ReplaceOFFlows`).

---

## Reconciliation Logic: HONodeController on Linux hybrid overlay nodes

- `AddNode`, for its own node only: finds the host interface that carries the
  node's internal IP and writes that interface's MAC as the distributed
  router MAC annotation. Nothing is done while the node IP is unchanged.
- `AddPod`, for pods on its own node: removes the `k8s.ovn.org/pod-networks`
  annotation if present.
- `DeleteNode`, `DeletePod`, `RunFlowSync` and `EnsureHybridOverlayBridge` are
  no-ops.

`util.SetExecWithoutOVS` is used by the binary, so this path does not depend
on OVS being installed.

---

## Windows variant

On Windows, `NodeController` (`ho_node_windows.go`) implements the same
interface with the Host Networking Service. `AddNode` initialises the local
node (`initSelf`) by creating an overlay HNS network for its hybrid overlay
subnet, and for other nodes adds remote subnet policies
(`AddRemoteSubnetPolicy` in `overlay_windows.go`); `DeleteNode` removes them.
Pod events and flow sync are no-ops.

---

## Testing

Ginkgo specs named `Hybrid Overlay Node Linux Operations`:

- `ovn_node_linux_test.go`: local bridge setup, local and remote pods, tunnels
  for Windows nodes, updates of the distributed router IP and MAC, a node
  switching to hybrid overlay.
- `ho_node_linux_test.go`: MAC annotation on the node, removal of pod
  annotations.

```bash
cd go-controller
go test ./hybrid-overlay/pkg/controller/...
```

The specs are wrapped in `ovntest.OnSupportedPlatformsIt`.

---

## Troubleshooting

Check the node annotations the controller depends on:

```bash
kubectl get node <node> -o yaml | grep hybrid-overlay
```

- OVN node without the MAC annotation: `EnsureHybridOverlayBridge` logs
  `does not have DRMAC annotation yet` and waits.
- OVN node without the IP annotation: the error is `hybrid overlay not
  initialized on <node>, it was not assigned an interface address`.

Controller logs on an OVN node:

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep -i "hybrid overlay"
```

`Hybrid overlay setup complete for node` marks successful bridge setup;
`Setting up hybrid overlay tunnel to node` is logged per remote node.

Inspect the bridge and flows on the node:

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- ovs-vsctl list-ports br-ext
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- ovs-ofctl dump-flows br-ext
```

Things to keep in mind:

- Manual flow changes on `br-ext` are overwritten by the next sync.
- A remote node only gets tunnel flows when it matches
  `--no-hostsubnet-nodes` and has subnet, internal IP and MAC available.
- Pod flows are IPv4 only.

---

## References

- [Hybrid Overlay feature documentation](../../features/hybrid-overlay.md)
- [Default Node Network Controller](default-node-network-controller.md)
- [Default Network Controller](../ovn-controller/default-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
