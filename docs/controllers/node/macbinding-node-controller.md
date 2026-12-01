# MAC Binding Node Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Node-Level (ovnkube-node)
> **Architecture Mode**: Interconnect, with ovnkube-controller and ovnkube-node in the same process
> **Feature Flag**: `--disable-udn-arp-ndp-flood` (requires network segmentation)

---

## Overview

With `--disable-udn-arp-ndp-flood` the gateway bridge no longer floods ARP and
NDP replies to every user-defined network that shares an uplink. Only one
network per uplink, the *source*, resolves neighbours on the wire, and the
result lands in the `MAC_Binding` rows of the source's gateway router. The
MAC binding controller copies those rows to the gateway routers of the other
networks on the same uplink, the *followers*, so they can forward without
ever seeing the replies.

It also writes static MAC bindings for the IPs of other cluster nodes on the
followers, instead of mirroring a dynamic binding per node.

The design is described in
[OKEP-6691](../../okeps/okep-6691-scalable-arp-ndp-broadcast-udn.md).

This is the one ovnkube-node controller that talks to the OVN databases
directly.

### Key Characteristics

| Property | Value |
|----------|-------|
| **Type** | `macbinding.MACBindingController` |
| **Package** | `go-controller/pkg/node/controllers/macbinding` |
| **Pod / Container** | `ovnkube-node` / `ovnkube-controller` |
| **Reconcilers** | `mac-binding-network-reconciler`, `mac-binding-dynamic-reconciler`, `mac-binding-dynamic-refresh-reconciler`, `mac-binding-node-ips-reconciler`, `mac-binding-static-reconciler` |
| **Workers** | 1 per reconciler |
| **Reads** | SBDB `MAC_Binding`, `Port_Binding`; Kubernetes `Node`; network manager |
| **Writes** | SBDB `MAC_Binding`; NBDB `Static_MAC_Binding` |
| **Metrics** | No dedicated metrics |

---

## Deployment

`NodeControllerManager.initNodeMacBindingController` creates the controller
when `config.Gateway.DisableUDNARPNDPFlood` is set, after the default node
network controller exists (it needs that controller's OpenFlow manager).
`NodeControllerManager.Start` then runs `Run` in a goroutine.

```go
func NewMACBindingController(
	nbClient libovsdbclient.Client,
	sbClient libovsdbclient.Client,
	watchFactory factory.NodeWatchFactory,
	networkManager networkmanager.Interface,
	uplinkSourceProvider uplinkSourceProvider,
	nodeName string,
) *MACBindingController

func (c *MACBindingController) Run(stopCh <-chan struct{}) error
```

Requirements enforced elsewhere:

| Requirement | Where |
|-------------|-------|
| Network segmentation must be enabled | `validateGatewayConfig` in `go-controller/pkg/config/config.go` |
| Not supported in `dpu-host` node mode | `validateGatewayConfig` |
| The process must also run ovnkube-controller, so the NB and SB clients can be shared with the node side | `go-controller/cmd/ovnkube/ovnkube.go` (`disable-udn-arp-ndp-flood requires controller mode`) |
| SBDB `MAC_Binding` table is monitored, with a client index on `logical_port` | `go-controller/pkg/libovsdb/libovsdb.go` |
| NBDB `Static_MAC_Binding` has a client index on `logical_port` | `go-controller/pkg/libovsdb/libovsdb.go` |

### Configuration

| Mechanism | Setting |
|-----------|---------|
| CLI flag | `--disable-udn-arp-ndp-flood` |
| Config file | `disable-udn-arp-ndp-flood` in the `[gateway]` section |
| Image entrypoint (`dist/images/ovnkube.sh`) | `OVN_DISABLE_UDN_ARP_NDP_FLOOD=true` |
| Helm | `global.disableUDNARPNDPFlood` |
| KinD (`contrib/kind.sh`) | `--disable-udn-arp-ndp-flood` |

---

## Source Code

- [`mac_binding_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/macbinding/mac_binding_controller.go) - type, constructor, `Run`, reconciler entry points, locked accessors
- [`mac_binding_networks.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/macbinding/mac_binding_networks.go) - source/follower allocation
- [`mac_binding_dynamic.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/macbinding/mac_binding_dynamic.go) - mirroring of SBDB `MAC_Binding` rows, SBDB event handlers
- [`mac_binding_node_ips.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/macbinding/mac_binding_node_ips.go) - node IP to MAC map, node event handler
- [`mac_binding_static.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/macbinding/mac_binding_static.go) - NBDB `Static_MAC_Binding` rows
- [`go-controller/pkg/libovsdb/ops/mac_binding.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/libovsdb/ops/mac_binding.go) - `IsMacBindingControllerOwned`
- Tests: the `*_test.go` files next to each source file

---

## Concepts

**Port.** The controller identifies a network on this node by the name of its
gateway router external port, `rtoe-<gateway router name>`
(`util.GetNetworkScopedGWRouterExtPortName`).

**Tracked networks.** `shouldTrackNetwork` accepts the default network and
primary networks with Layer 2 or Layer 3 topology.

**Uplink groups.** Networks are grouped by `NetInfo.Uplink()`:

- The default group (`""`) contains the cluster default network (CDN) and
  every tracked network without a dedicated uplink. The CDN is always the
  source.
- A dedicated uplink group has a source designated by the node's OpenFlow
  manager, read through `uplinkSourceProvider.GetMacBindingSourceForUplinks`.
  Changes are pushed with the callback registered by `RegisterUplinkCallback`,
  which lands in `ReconcileUplinkSource`.

**Followers map.** `followers` maps each source port to the set of follower
ports. Ports whose uplink has no known source yet are parked under the key
`unknown`; while that bucket is non-empty, or the source cache has been
invalidated, network events trigger a full reconcile.

---

## Watches

| Source | Event | Action |
|--------|-------|--------|
| Network manager (`RegisterNetworkRefReconciler`) | Network reference change for this node | Queue the network |
| Network manager (`RegisterNADReconciler`) | NAD add/update | Queue the network (NAD deletes are ignored; removal is driven by `Port_Binding` events) |
| OpenFlow manager callback | New source designated for an uplink | Invalidate the source cache, queue the network |
| SBDB `Port_Binding` add/delete on an `rtoe-` port of a tracked topology | | Queue the network |
| SBDB `MAC_Binding` add/update on a source port that has followers | | Queue `<source>\|<ip>` on the dynamic queue when the MAC changed, on the refresh queue when only the timestamp changed |
| `Node` add, delete, or update of internal IPs / gateway MAC (any node), or of the local node's `k8s.ovn.org/l3-gateway-config` | | Queue the default uplink on the node IPs queue |

`Run` queues a full network reconcile (empty key) before registering for
events.

---

## Reconciliation Logic

### Networks

```go
func (c *MACBindingController) processNetworks(networks ...string) error
```

1. Collects the external GR port and uplink of each named network, or of all
   tracked networks when called without arguments.
2. Keeps only ports that have a `Port_Binding` in SBDB (`validatePorts`).
3. Computes ports to add and remove relative to what is tracked.
4. `updateFollowers` applies the changes to the `followers` map: removed
   ports are dropped, followers whose source disappeared or whose uplink
   changed are re-homed, new ports join the source of their uplink, and ports
   without a source go to `unknown`.
5. Every new follower is queued on the dynamic and static queues so it
   catches up on what its source already knows.
6. Every removed port is queued on the static queue for cleanup.
7. After the first full reconcile, a one-time repair deletes
   controller-owned static bindings on ports that no longer exist.

A single-network event is escalated to a full reconcile when the network may
be a new source for parked followers, or when its port is currently a source
with followers.

### Dynamic bindings

Keys are either `<source>|<ip>` (one binding to all followers) or
`<follower>` (all of the source's bindings to one follower).

- `syncDynamicMacBinding` reads the source's `MAC_Binding` row for the IP and
  writes it to every follower. IPs of a disabled address family and node IPs
  (which are covered statically) are skipped.
- `syncDynamicMacBindingsFromSourceToFollower` lists all `MAC_Binding` rows of
  the source through the `logical_port` index and writes them to one follower.
- `setDynamicMacBindings` builds one SBDB transaction: a missing row is
  created with the follower's datapath and the source's timestamp; a row with
  a different MAC is updated; a row with the same MAC is updated only if the
  mirrored timestamp is newer.

New bindings and timestamp refreshes use separate queues so refresh traffic
does not delay first-time resolution. If mirroring a binding takes longer
than a threshold relative to the source row's timestamp, or the source row is
already gone, a warning starting with `Excessive delay mirroring MAC
bindings` is logged at most once per minute.

| Reconciler | Rate limiter | Max attempts |
|------------|--------------|--------------|
| `mac-binding-dynamic-reconciler` | Exponential, 5 ms base, 10 s cap | 16 |
| `mac-binding-dynamic-refresh-reconciler` | Fixed 10 s | 7 |
| network, node IPs, static | Not set in `ReconcilerConfig` | Unlimited |

### Node IPs and static bindings

`syncNodeIPsForUplink` recomputes the `ip -> mac` map for an uplink. Only the
default uplink is implemented; `getOnLinkNodeIPs` returns nothing for
dedicated uplinks. For the default uplink, `getDefaultOnLinkNodeIPs` takes
each node's internal IPs and the gateway MAC from its
`k8s.ovn.org/l3-gateway-config` annotation, and keeps IPs that fall inside the
local node's gateway subnets. If two nodes claim the same IP, the smallest
MAC wins. Added, changed and removed IPs are queued as `<uplink>|<ip>` on the
static queue.

`syncStaticMacBinding` then, for one IP:

- creates or updates the `Static_MAC_Binding` on every follower of the
  uplink's source;
- only updates (never creates) it on a non-CDN source, which may still hold
  bindings from a time when it was a follower;
- deletes it from both when the IP is no longer a node IP.

`syncFollowerStaticMacBindings` handles a whole port: a current follower gets
the full set (after `reapStaticMacBindings` removes controller-owned rows
that are no longer current); a port that is no longer tracked has its
controller-owned rows removed. The CDN port is never a target.

Rows are written with `override_dynamic_mac` set to true.

### Ownership of static bindings

`Static_MAC_Binding` has no `external_ids` column, so ownership is defined by
a rule instead of a label:

```go
func IsMacBindingControllerOwned(port, ip string) bool
```

A binding is owned by this controller when its port starts with `rtoe-` and
its IP is not one of the gateway's own static-binding IPs
(`config.IsGatewayStaticMACBindingIP`). `CreateOrUpdateStaticMacBinding`
refuses such rows from other callers, and the controller may delete any such
row it does not recognise.

---

## What it creates in OVN

| Database | Table | Rows |
|----------|-------|------|
| SBDB | `MAC_Binding` | One per (follower port, IP) mirrored from the source, with the source's MAC and timestamp |
| NBDB | `Static_MAC_Binding` | One per (follower port, on-link node IP), `override_dynamic_mac=true` |

The controller has no delete path for mirrored `MAC_Binding` rows. Gateway
router MAC bindings are subject to the age threshold
`types.GRMACBindingAgeThreshold` (300 seconds).

---

## Testing

Unit tests use the standard `testing` package:

| File | Tests |
|------|-------|
| `mac_binding_controller_test.go` | `TestReconcileUplinkSource` |
| `mac_binding_networks_test.go` | `TestReconcileNetworks`, `TestUpdateFollowers` |
| `mac_binding_dynamic_test.go` | `TestReconcileMacBindingsForIPFromSource`, `TestReconcileMacBindingsForFollower`, `TestSetMacBindings`, `TestRegisterSouthBoundEventHandlers` |
| `mac_binding_node_ips_test.go` | `TestSyncNodeIPsForUplink`, `TestOnNodeIPsChange` |
| `mac_binding_static_test.go` | `TestSyncStaticMacBindingsToFollower`, `TestDeleteStaticMacBindingsForFollower`, `TestRepairStaticMacBindings` |

```bash
cd go-controller
go test ./pkg/node/controllers/macbinding/...
```

E2E coverage is in `test/e2e/network_segmentation_noflood.go` and needs a
cluster deployed with the flag.

---

## Troubleshooting

Confirm the controller is running and look for backlog warnings:

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | \
  grep -e "MAC Binding controller" -e "Excessive delay mirroring MAC bindings"
```

Compare the source and a follower. The CDN source port on a node is
`rtoe-GR_<node>`:

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl find MAC_Binding logical_port=rtoe-GR_<node>
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl find MAC_Binding logical_port=<follower port>
```

Static node IP bindings on a follower:

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find Static_MAC_Binding logical_port=<follower port>
```

Things to keep in mind:

- A follower with no rows may be parked without a source. This happens for
  dedicated-uplink networks until the OpenFlow manager designates one.
- A port is tracked only once its `Port_Binding` exists in SBDB.
- Node IPs never appear as mirrored dynamic rows; they are expected in
  `Static_MAC_Binding` instead.
- Static bindings are only produced for the default uplink.
- Most per-operation logging is at verbosity 5.

---

## References

- [OKEP-6691: Scalable ARP and NDP broadcast handling for UDN](../../okeps/okep-6691-scalable-arp-ndp-broadcast-udn.md)
- [Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md)
- [Default Node Network Controller](default-node-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
