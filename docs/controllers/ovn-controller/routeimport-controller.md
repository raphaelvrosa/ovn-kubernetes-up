# Route Import Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-multi-network` and `--enable-route-advertisements`

---

## Overview

**Purpose**: Copies the BGP routes that FRR installed in the node's kernel
routing tables into the OVN gateway router of the corresponding network, as
logical router static routes, and keeps the two in sync.

FRR learns routes from BGP peers and installs them in Linux: in the main table
for the cluster default network and in the network's VRF table for user
defined networks. OVN does not see kernel routes, so without this controller
the gateway routers would have no knowledge of routes learned over BGP.

This is the import half of the BGP integration. The export half, generating
FRR configuration from `RouteAdvertisements`, is done by the
[Route Advertisements Cluster Controller](../cluster-manager/routeadvertisements-cluster.md).
The feature is described in
[Route Advertisements](../../features/bgp-integration/route-advertisements.md).

**Deployment**:

- **Pod**: `ovnkube-node` (one per node)
- **Container**: `ovnkube-controller`
- **Scope**: The local node only. It reads the local kernel and writes the
  local zone's NBDB, for the gateway routers of this node
- **Instances**: One per process, shared by all network controllers
- **Workers**: 1

## Source Code

- Primary: [`go-controller/pkg/ovn/routeimport/route_import.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/routeimport/route_import.go) (unexported type `controller`, interfaces `Manager` and `Controller`)
- Tests: [`go-controller/pkg/ovn/routeimport/route_import_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/routeimport/route_import_test.go), [`go-controller/pkg/ovn/routeimport/route_import_metrics_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/routeimport/route_import_metrics_test.go)
- Metrics: [`go-controller/pkg/metrics/node_bgp.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/metrics/node_bgp.go)
- Wiring: [`go-controller/pkg/controllermanager/controller_manager.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/controllermanager/controller_manager.go)

The package exposes two interfaces. Network controllers receive the narrower
`Manager`; the controller manager owns the full `Controller`.

```go
type Manager interface {
    AddNetwork(network util.NetInfo) error
    NeedsReconciliation(network util.NetInfo) bool
    ReconcileNetwork(name string) error
    ForgetNetwork(name string)
}

type Controller interface {
    Manager
    Start() error
    Stop()
}

func New(node string, nbClient client.Client, uplinkStateLister uplinklisters.UplinkStateLister) Controller
```

### When it runs

`NewControllerManager` creates one instance when
`util.IsRouteAdvertisementsEnabled()` is true. The `UplinkState` lister is
passed only when the Uplink feature is enabled; otherwise it is `nil`.
`ControllerManager.Start` starts it after the network manager.

Networks are registered by their own controllers:

| Caller | `AddNetwork` | `ForgetNetwork` |
|--------|--------------|-----------------|
| Default network controller (`go-controller/pkg/ovn/default_network_controller.go`) | During init | On stop |
| Layer3 UDN controller (`go-controller/pkg/ovn/layer3_user_defined_network_controller.go`) | During init | On stop |
| Layer2 UDN controller (`go-controller/pkg/ovn/base_secondary_layer2_network_controller.go`) | During init, **shared gateway mode only** | On stop, shared gateway mode only |

`AddNetwork` returns an error if the network ID or name is already tracked.

## Event Sources

The controller has no Kubernetes informers of its own. Reconciliation of a
network is triggered by:

| Source | Handler | Condition |
|--------|---------|-----------|
| Netlink route events | `syncRouteUpdate` | Route protocol is BGP and the route's table is known to belong to a tracked network |
| Netlink link events | `syncLinkUpdate` | A VRF device of a tracked network appears or changes its table (`RTM_NEWLINK` only) |
| `AddNetwork` | — | Always |
| `ReconcileNetwork` | — | Called by the base network controller when `NeedsReconciliation` reports that the network's Uplink changed, and by the uplink state controller (`go-controller/pkg/ovn/uplink_state_controller.go`) for the networks of an Uplink |

Both netlink subscriptions are started by `subscribe` with `ListExisting`
set, so existing routes and links are replayed at startup. If a subscription
fails or its channel closes, it is re-established; a one-second ticker
(`subscribePeriod`) retries a subscription that could not be created.

All triggers go through `reconcile`, which enqueues the network name with a
500 ms delay (`reconcileDelay`). A burst of route events for one network
therefore collapses into a single sync.

### Mapping tables to networks

Route events carry a table ID, not a network. The controller keeps a
`tables` map (table ID to network ID) as a hint:

- the default network is mapped to the main table in `AddNetwork`;
- VRF link events map the VRF's table to the network. The network is found
  from the VRF name: an ID-derived name is parsed with
  `util.ParseNetworkIDFromVRFName`; otherwise the VRF name is taken to be a
  CUDN name (`util.GenerateCUDNNetworkName`);
- every sync refreshes the entry for its network.

A route event for a table that is not in the map is dropped. This is safe
because registering the network and the VRF appearing both trigger a full
sync.

## Reconciliation Logic

`syncNetwork` reconciles one network. It is level-driven: it never applies an
individual route event, it always compares the full kernel state with the
full OVN state.

```go
func (c *controller) syncNetwork(_ context.Context, network string) (err error)
```

1. **Look up the network.** If it was forgotten in the meantime, delete its
   metric series and stop.
2. **Find the routing table** with `getRoutingTableForNetwork`: the main
   table for the default network, otherwise the table of the VRF device named
   by `util.GetNetworkVRFName`, read from netlink. If the VRF does not exist
   yet, stop without error; the link event will trigger another sync.
3. **Decide which destinations to ignore.** Unless the network's transport is
   `no-overlay`, routes whose destination is contained in one of the
   network's own subnets are skipped: in overlay mode pod-to-pod traffic must
   stay on the overlay. In no-overlay mode those routes are exactly what
   must be imported.
4. **Decide the interface filter** with `getRouteLinkIndexFilter` (see
   [Uplink-backed networks](#uplink-backed-networks)).
5. **Read the kernel** with `getBGPRoutes`: all routes of both IP families in
   that table with protocol BGP. A multipath route yields one entry per next
   hop. Routes without a destination or without a gateway address are
   skipped. If the netlink dump fails, the sync fails and nothing is changed
   in OVN, so a partial dump can never withdraw valid routes.
6. **Read OVN** with `getOVNRoutes`: the static routes of the network's
   gateway router that carry this controller's owner external ID.
7. **Diff and transact.** Routes are compared as `(ip_prefix, nexthop)`
   pairs. Missing ones are created and stale ones deleted in a single NBDB
   transaction.

An error is returned to the reconciler, which retries the network.

## OVN Database Operations

The controller only touches `Logical_Router_Static_Route` rows on the
network's gateway router for this node (`GR_<node>` for the default network;
the network-scoped equivalent returned by
`GetNetworkScopedGWRouterName` for other networks).

Each imported route is created as:

| Column | Value |
|--------|-------|
| `ip_prefix` | Kernel route destination |
| `nexthop` | Kernel route gateway |
| `output_port` | `rtoe-<gateway router name>`, set so that IPv6 link-local next hops resolve |
| `external_ids` | `k8s.ovn.org/owner-controller=RouteImport` |

Ownership is decided by that external ID alone. Static routes on the gateway
router created by other controllers are neither read nor deleted, and a
route that was imported is removed again once the kernel no longer has it.

Creation uses `CreateLogicalRouterStaticRoutesOps` and deletion
`DeleteLogicalRouterStaticRoutesOps` from `go-controller/pkg/libovsdb/ops`;
both sets of operations are applied with one `TransactAndCheck`.

`ForgetNetwork` does not remove the imported routes. It is called when the
network controller stops; the routes disappear with the gateway router when
the network is deleted.

### Uplink-backed networks

For a network that selects an `Uplink`, the gateway router is attached only
to that Uplink's bridge, so only routes through that bridge are usable.
`getRouteLinkIndexFilter` resolves the bridge from the node's `UplinkState`
and returns its link index; `routesFromNetlinkRoute` then keeps only next
hops on that interface.

If the `UplinkState` does not exist, is not `Resolved`, has no OVS bridge, or
the bridge device is missing, **no** routes are imported for the network
(and previously imported ones are removed) until the Uplink resolves. The
uplink state controller calls `ReconcileNetwork` when that state changes.

Networks without an Uplink are not filtered by interface.

## Configuration

There are no options specific to this controller.

| Option | Effect |
|--------|--------|
| `--enable-route-advertisements` with `--enable-multi-network` | Controller is created |
| `--gateway-mode` | Layer2 UDNs are registered only in `shared` mode |
| `--enable-uplink` | Enables the per-Uplink interface filter |
| Network transport (`--transport=no-overlay` for the default network, `transport: NoOverlay` on a CUDN) | Routes to the network's own pod subnets are imported instead of ignored |

The reconcile delay, subscription retry period and netlink channel buffer are
constants in `route_import.go` and cannot be configured.

## Metrics

Defined in `go-controller/pkg/metrics/node_bgp.go` and registered when
`enable-route-advertisements` is set. All are labelled by `network`, and a
network's series are deleted when it is forgotten.

| Metric | Type | Extra labels | Meaning |
|--------|------|--------------|---------|
| `ovnkube_controller_route_import_sync_duration_seconds` | Histogram | `result` (`success`, `error`) | Duration of one `syncNetwork` run |
| `ovnkube_controller_route_import_routes` | Gauge | `source` (`bgp`, `ovn`) | Routes seen by the latest sync in the kernel table and on the gateway router |
| `ovnkube_controller_route_import_operations_total` | Counter | `op` (`add`, `delete`) | Static routes added and deleted |

After a successful transaction both `source` values are set to the kernel
count, so the two gauges differ only while a sync is pending or failing.

The controller writes no Kubernetes status, conditions or events.

## Testing

Unit tests only; they use the libovsdb test harness and mocked netlink.

- `Test_controller_syncNetwork`: UDN and CUDN import, add and remove,
  overlay versus no-overlay handling of pod subnet routes, the Uplink bridge
  filter, and the failure paths (VRF lookup, kernel dump, missing router).
- `Test_controller_syncRouteUpdate`, `Test_controller_syncLinkUpdate`:
  event filtering and table-to-network mapping.
- `Test_controller_subscribe`: netlink subscription handling.
- `TestBGPRoutesDiscardsInterruptedDump`, `TestBGPRoutesStreamsBothFamilies`.
- `Test_controller_syncNetwork_metrics`.

```bash
cd go-controller
go test ./pkg/ovn/routeimport/...
```

End-to-end coverage is indirect, through the BGP suites in
`test/e2e/route_advertisements.go` and `test/e2e/no_overlay.go`.

## Troubleshooting

The controller logs through a logger named `RouteImport`. Almost all of its
messages are at verbosity 5; at the default level only `Controller started`,
`Controller stopped` and errors appear.

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep RouteImport
```

### A BGP route is in the kernel but not on the gateway router

Compare both sides on the affected node:

```bash
# Kernel: default network uses the main table, other networks their VRF
ip route show proto bgp
ip route show vrf <vrf-name> proto bgp
ip -6 route show vrf <vrf-name> proto bgp

# OVN: routes owned by this controller
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- \
  ovn-nbctl --columns=ip_prefix,nexthop,output_port \
  find Logical_Router_Static_Route external_ids:k8s.ovn.org/owner-controller=RouteImport
```

Then check the following, in order:

1. **The route is not there as protocol BGP.** Only `proto bgp` routes are
   imported. If FRR did not install the route, look at FRR (namespace
   `frr-k8s-system`, pods `frr-k8s-daemon-*`, container `frr`).
2. **The destination is inside the network's own subnets** and the network
   is not no-overlay. Such routes are ignored by design.
3. **The network is not registered.** Layer2 UDNs are only handled in shared
   gateway mode.
4. **The VRF does not exist** or is not a VRF device. The sync stops quietly
   until a link event arrives; a device of the wrong type is logged as
   `Expected a VRF but got a different device type`.
5. **The network uses an Uplink that is not resolved.** Check the
   `UplinkState` for this node and its `Resolved` condition.
6. **The sync is failing.** Look for reconcile errors such as
   `failed to list BGP routes`, `failed to get routes from OVN` (the gateway
   router does not exist yet) or `failed to transact ops`, and at
   `ovnkube_controller_route_import_sync_duration_seconds` with
   `result="error"`.

### Stale routes on the gateway router

A route stays only as long as the kernel has it with protocol BGP in the
network's table. If `ovnkube_controller_route_import_routes` shows different
values for `source="bgp"` and `source="ovn"` for longer than a moment, the
sync is failing; see item 6 above.

### Netlink subscription errors

`Error on netlink route event subscription` and
`Error on netlink link event subscription` are logged when a subscription
reports an error. The controller resubscribes on its own, and replays
existing routes and links when it does.

## References

- [Route Advertisements](../../features/bgp-integration/route-advertisements.md)
- [No-Overlay Mode](../../features/bgp-integration/no-overlay.md)
- [Route Advertisements Cluster Controller](../cluster-manager/routeadvertisements-cluster.md)
- [No-Overlay Validation Cluster Controller](../cluster-manager/nooverlay-cluster.md)
- [OKEP-5296: BGP](../../okeps/okep-5296-bgp.md)
- [OKEP-5259: No-overlay mode](../../okeps/okep-5259-no-overlay.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
