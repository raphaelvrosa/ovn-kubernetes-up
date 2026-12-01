# OVN Logical Network Topology

This page describes the OVN logical objects that `ovnkube-controller` creates
for the **cluster default network** and how they are named, so that the output
of `ovn-nbctl show` on a node can be read. The overview diagram is in
[design/topology.md](../design/topology.md).

Every node is its own OVN zone with its own Northbound and Southbound database
(see [Architecture](index.md#architecture-mode-interconnect)). All names below
are what you find in the NBDB **of one node**; `<node>` is the Kubernetes node
name. Run the commands in the `nb-ovsdb` container of that node's
`ovnkube-node` pod.

---

## Objects in one node's NBDB

```
        pods, k8s-<node> (management port)
                    │
            switch  <node>                      node switch, node subnet
                    │ stor-<node> / rtos-<node>
            router  ovn_cluster_router
              │                     │
              │ rtoj-ovn_cluster_router / jtor-ovn_cluster_router
              │                     │
              │             switch  join
              │                     │ jtor-GR_<node> / rtoj-GR_<node>
              │             router  GR_<node>   gateway router
              │                     │ rtoe-GR_<node> / etor-GR_<node>
              │             switch  ext_<node>
              │                     │ <bridge>_<node>  (localnet)
              │                 external bridge (e.g. breth0)
              │
              │ rtots-<node> / tstor-<node>
      switch  transit_switch ── tstor-<other-node> (type remote), one per other node
```

### Logical switches

| Switch | Name | Created in | Purpose |
|--------|------|------------|---------|
| Node switch | `<node>` | `BaseNetworkController.createNodeLogicalSwitch()` | Holds the logical switch ports of the pods on this node and the management port. `other_config:subnet` is the node subnet. |
| Join switch | `join` | `GatewayTopologyFactory.NewJoinSwitch()` | Connects `ovn_cluster_router` to the gateway router. |
| External switch | `ext_<node>` | `GatewayManager.addExternalSwitch()` | Connects the gateway router to the external OVS bridge through a `localnet` port. |
| Transit switch | `transit_switch` | `ZoneInterconnectHandler` (`go-controller/pkg/ovn/zone_interconnect`) | Carries traffic between nodes. `other_config:interconn-ts` is set, and the tunnel key is requested as `BaseTransitSwitchTunnelKey` + network ID so that it is identical in every zone. |

Only the local node's switch, gateway router and external switch exist in a
node's NBDB. Other nodes are represented only on the transit switch.

### Logical routers

| Router | Name | Purpose |
|--------|------|---------|
| Cluster router | `ovn_cluster_router` | Routes between the node switch, the join switch and the transit switch. Each zone has its own instance holding only its own node subnet as a connected route. |
| Gateway router | `GR_<node>` | North-south traffic. Bound to the node with `options:chassis`; also sets `lb_force_snat_ip=router_ip`, `always_learn_from_arp_request=false`, `dynamic_neigh_routers=false` and, for the default network, `snat-ct-zone=0` (`GatewayManager.createGWRouter()`). |

### Ports

| Logical router port | Peer logical switch port | Connects |
|---------------------|--------------------------|----------|
| `rtos-<node>` on `ovn_cluster_router` (address `.1` of the node subnet) | `stor-<node>` on `<node>` | cluster router ↔ node switch |
| `rtoj-ovn_cluster_router` | `jtor-ovn_cluster_router` on `join` | cluster router ↔ join switch |
| `rtoj-GR_<node>` on `GR_<node>` | `jtor-GR_<node>` on `join` | gateway router ↔ join switch |
| `rtoe-GR_<node>` on `GR_<node>` (node IP and MAC of the external bridge) | `etor-GR_<node>` on `ext_<node>` | gateway router ↔ external switch |
| `rtots-<node>` on `ovn_cluster_router` | `tstor-<node>` on `transit_switch` | cluster router ↔ transit switch |

The prefixes are constants in `go-controller/pkg/types/const.go`
(`RouterToSwitchPrefix`, `SwitchToRouterPrefix`, `GWRouterToJoinSwitchPrefix`,
`JoinSwitchToGWRouterPrefix`, `GWRouterToExtSwitchPrefix`,
`EXTSwitchToGWRouterPrefix`, `RouterToTransitSwitchPrefix`,
`TransitSwitchToRouterPrefix`).

Other logical switch ports:

| Port | Switch | Type | Notes |
|------|--------|------|-------|
| `<namespace>_<pod>` | `<node>` | (empty) | One per pod on this node (`util.GetLogicalPortName()`). `external_ids` contains `pod=true` and `namespace=<namespace>`; `port_security` is the pod MAC and IPs. |
| `k8s-<node>` | `<node>` | (empty) | Management port, address `.2` of the node subnet. Bound to the `ovn-k8s-mp0` interface on the host. |
| `<bridge>_<node>` | `ext_<node>` | `localnet` | `options:network_name=physnet`, addresses `unknown`. `<bridge>` is the external OVS bridge, e.g. `breth0`. |
| `tstor-<other-node>` | `transit_switch` | `remote` | One per other node, see below. |

### Addresses

| Subnet | Default | Used for |
|--------|---------|----------|
| Join subnet | `100.64.0.0/16`, `fd98::/64` | `rtoj-ovn_cluster_router` and one address per node for `rtoj-GR_<node>` (node annotation `k8s.ovn.org/node-gateway-router-lrp-ifaddrs`) |
| Transit switch subnet | `100.88.0.0/16`, `fd97::/64` | One address per node for `rtots-<node>` / `tstor-<node>` (node annotation `k8s.ovn.org/node-transit-switch-port-ifaddr`) |
| Node subnet | from `--cluster-subnets` | Node switch; node annotation `k8s.ovn.org/node-subnets` |

All three are allocated by `ovnkube-cluster-manager` and published as node
annotations; each `ovnkube-controller` reads the annotations of all nodes to
build its local view.

---

## How nodes are interconnected

There is no `ovn-ic` daemon and no interconnect database. Each
`ovnkube-controller` writes the cross-zone objects into its own NBDB and SBDB
itself (`ZoneInterconnectHandler`, `ZoneChassisHandler`).

For the **local** node (`ZoneInterconnectHandler.AddLocalZoneNode()`):

- router port `rtots-<node>` on `ovn_cluster_router` with the node's transit
  switch address;
- switch port `tstor-<node>` on `transit_switch`, type `router`.

For every **other** node (`ZoneInterconnectHandler.AddRemoteZoneNode()`):

- a `Chassis` row for the node in the local SBDB (created by
  `ZoneChassisHandler`), with the node's Geneve encap IP;
- switch port `tstor-<other-node>` on `transit_switch`, type `remote`,
  addresses = MAC and transit switch address of that node,
  `options:requested-chassis` = that node's chassis ID
  (annotation `k8s.ovn.org/node-chassis-id`);
- static routes on `ovn_cluster_router`, tagged `external_ids:ic-node=<other-node>`:
  the other node's subnet via its transit switch address and, for the default
  network, that node's gateway router join address (`/32`) via the same next hop.

The `tstor-*` ports of all nodes request the node ID
(annotation `k8s.ovn.org/node-id`) as tunnel key, so the port key means the
same node in every zone.

The Geneve tunnels run between node IPs (UDP port 6081 by default). The
transit switch addresses are next hops inside the logical network, not tunnel
endpoints.

Example from the comment block at the top of
`go-controller/pkg/ovn/zone_interconnect/zone_ic_handler.go`, seen from node
`ovn-worker` with `ovn-worker3` as a remote node:

```text
$ ovn-nbctl show transit_switch
    port tstor-ovn-worker
       type: router
       router-port: rtots-ovn-worker
    port tstor-ovn-worker3
       type: remote
       addresses: ["0a:58:a8:fe:00:02 100.88.0.2/16 fd97::2/64"]

$ ovn-nbctl lr-route-list ovn_cluster_router
   10.244.0.0/24   100.88.0.2 dst-ip     (ovn-worker3 subnet)
   100.64.0.2/32   100.88.0.2 dst-ip     (ovn-worker3 gateway router join IP)
```

---

## Routes on the cluster router

Besides the connected node subnet and the routes to other nodes above,
`ovn_cluster_router` carries the route that decides where pod egress goes.
It depends on the gateway mode; the rationale is in
[design/gateway-modes.md](../design/gateway-modes.md#pod-egress-routing-on-the-cluster-router).

| Gateway mode | Route | Effect |
|--------------|-------|--------|
| shared | `0.0.0.0/0` (and `::/0`) dst-ip via the join address of `GR_<node>` (`GatewayManager.createDefaultEgressRoute()`) | Pod egress goes to the gateway router. |
| local | `<node subnet>` src-ip via the management port address (`BaseNetworkController.syncNodeManagementPort()`) | Pod egress goes to the host through `ovn-k8s-mp0`. |

In both modes there is a route to the local gateway router's join address via
itself, so that return traffic goes back to the same gateway router
(`GatewayManager.updateClusterRouterStaticRoutes()`).

The gateway router has routes for the cluster subnets via the join address of
`ovn_cluster_router`, and SNATs to the node IP its own join address and
(unless `--disable-snat-multiple-gws` is set) the cluster subnets
(`GatewayManager.updateGWRouterStaticRoutes()`, `GatewayManager.updateGWRouterNAT()`).

Features add logical router policies on `ovn_cluster_router`; their priorities
are constants in `go-controller/pkg/types/const.go` (for example
`EgressIPReroutePriority` 100, `EgressSVCReroutePriority` 101,
`DefaultNoRereoutePriority` 102, `NodeSubnetPolicyPriority` 1004).

---

## Packet paths

Summaries only; full walks are in [Traffic flows](../traffic-flows/index.md).

| Case | Path through the logical topology |
|------|-----------------------------------|
| Pod → pod, same node | node switch `<node>` only (L2). |
| Pod → pod, other node | `<node>` → `ovn_cluster_router` (static route for the remote node subnet) → `transit_switch` → remote port `tstor-<other-node>` → Geneve to the other node → that node's `transit_switch` → its `ovn_cluster_router` → its node switch. |
| Pod → ClusterIP | Load balancers are attached to the node switch (through load balancer groups), so DNAT to a backend happens on `<node>`; then as pod → pod. |
| Pod → external, shared gateway | `<node>` → `ovn_cluster_router` (default route) → `join` → `GR_<node>` (SNAT to node IP) → `ext_<node>` → localnet port → external bridge. |
| Pod → external, local gateway | `<node>` → `ovn_cluster_router` (src-ip route) → back to `<node>` → `k8s-<node>` → host `ovn-k8s-mp0` → host routing and masquerade. See [Gateway Modes](gateway-modes.md). |

---

## Other networks

User-defined networks get their own set of objects with network-scoped names:
the names above are prefixed with the network name in which `-` and `/` are
replaced by `.`, followed by `_` (`util.GetUserDefinedNetworkPrefix()`), and
the objects carry `external_ids` `k8s.ovn.org/network` and
`k8s.ovn.org/topology`. Layer 2 networks use one switch named
`<prefix>ovn_layer2_switch` instead of per-node switches and a transit switch.
The details are on the controller pages:
[Layer 3](../controllers/ovn-controller/udn-layer3-network-controller.md),
[Layer 2](../controllers/ovn-controller/udn-layer2-network-controller.md),
[Localnet](../controllers/ovn-controller/udn-localnet-network-controller.md).

---

## Inspecting the topology

```bash
POD=<ovnkube-node pod on the node of interest>
NB="kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- ovn-nbctl"
SB="kubectl -n ovn-kubernetes exec $POD -c sb-ovsdb -- ovn-sbctl"

$NB show                                   # whole logical topology of this zone
$NB lsp-list <node>                        # pods and management port
$NB lsp-list transit_switch                # one tstor- port per node
$NB lr-route-list ovn_cluster_router       # egress route, routes to other nodes
$NB lr-route-list GR_<node>
$NB lr-nat-list GR_<node>
$NB find Logical_Switch_Port external_ids:pod=true external_ids:namespace=<namespace>
$SB show                                   # local chassis plus one remote chassis per other node
```

`ovn-trace` runs against the SBDB (for example in the `sb-ovsdb` container). The
datapath is the node switch name and the pod port is `<namespace>_<pod>`:

```bash
ovn-trace <node> 'inport == "<namespace>_<pod>" && eth.src == <pod MAC> && ip4.src == <pod IP> && ip4.dst == <destination IP> && ip.ttl == 64'
```

A trace stops at the transit switch remote port when the destination is on
another node; continue it in that node's SBDB.

---

## References

- [design/topology.md](../design/topology.md)
- [design/architecture.md](../design/architecture.md)
- [Gateway Modes](gateway-modes.md)
- [Data Plane Implementation](data-plane-implementation.md)
- [OVN interconnection](https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html)

<!-- code-validated: d1130b92a 2026-12-02 -->
