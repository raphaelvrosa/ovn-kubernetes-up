# Pod Traffic Flows

Packet paths for pods on the default network in the default interconnect
deployment, where every node is its own OVN zone with its own NBDB/SBDB.

The upstream design page [Traffic Flows](../../design/traffic-flows.md) is
the authoritative reference, with a diagram per flow (including service,
EgressIP and ingress flows not repeated here). This page lists the five
basic pod flows with the OVN object names and the commands to inspect them.

## Topology and names

Each zone (node) has the following logical objects. Names are fixed by
`go-controller/pkg/types/const.go`.

| Object | Name | Notes |
|--------|------|-------|
| Node switch | `<node>` | Pod ports `<namespace>_<pod>`; subnet from `k8s.ovn.org/node-subnets` |
| Switch ↔ cluster router | `stor-<node>` / `rtos-<node>` | `rtos-<node>` holds the first address of the node subnet, the pods' gateway |
| Management port | LSP `k8s-<node>`, host interface `ovn-k8s-mp0` | Second address of the node subnet |
| Cluster router | `ovn_cluster_router` | One instance per zone |
| Transit switch | `transit_switch` | Router port `rtots-<node>`, switch port `tstor-<node>`; default subnet `100.88.0.0/16` |
| Join switch | `join` | Default subnet `100.64.0.0/16`; ports `rtoj-GR_<node>` / `jtor-GR_<node>` towards the gateway router |
| Gateway router | `GR_<node>` | North-south traffic |
| External switch | `ext_<node>` | Connects `GR_<node>` to the gateway bridge (`breth0` on KIND, usually `br-ex` elsewhere) |

Example addresses used below (KIND, as in the design page): `ovn-worker`
has node IP `172.19.0.2` and pod subnet `10.244.0.0/24`; `ovn-worker2` has
node IP `172.19.0.3` and pod subnet `10.244.2.0/24`.

Run `ovn-nbctl` in the `nb-ovsdb` container and `ovn-sbctl`/`ovn-trace` in
the `sb-ovsdb` container of the `ovnkube-node` pod on the node of interest;
each node only knows its own zone plus remote ports for the other nodes.

---

## Traffic Flow Patterns

### 1. Pod to Pod (Same Node)

`10.244.0.5` → `10.244.0.8`, both on `ovn-worker`.

| step | where | src | dst | comment |
|:-----|:------|:----|:----|:--------|
| 1 | node switch `ovn-worker` | 10.244.0.5 | 10.244.0.8 | Destination is in the pod's own `/24`, so the pod ARPs for it and the switch delivers by L2 lookup |

The packet does not reach `ovn_cluster_router`, is not encapsulated and is
not NATed. Network policy ACLs on the switch still apply.

### 2. Pod to Pod (Cross-Node)

`10.244.0.5` on `ovn-worker` → `10.244.2.5` on `ovn-worker2`.

| step | where | src | dst | comment |
|:-----|:------|:----|:----|:--------|
| 1 | node switch `ovn-worker` | 10.244.0.5 | 10.244.2.5 | Pod route for the cluster subnet via `10.244.0.1` |
| 2 | `ovn_cluster_router` (ovn-worker zone) | 10.244.0.5 | 10.244.2.5 | Static route `10.244.2.0/24` via ovn-worker2's transit switch IP, out of `rtots-ovn-worker` |
| 3 | `transit_switch` | 10.244.0.5 | 10.244.2.5 | Destination port `tstor-ovn-worker2` is a `remote` port bound to ovn-worker2's chassis: Geneve tunnel (UDP 6081 by default) between the node IPs |
| 4 | `ovn_cluster_router` (ovn-worker2 zone) | 10.244.0.5 | 10.244.2.5 | Connected route for `10.244.2.0/24` via `rtos-ovn-worker2` |
| 5 | node switch `ovn-worker2` | 10.244.0.5 | 10.244.2.5 | Delivered to the pod port |

No NAT. The routes and the remote port are created by the zone interconnect
handler (`go-controller/pkg/ovn/zone_interconnect/zone_ic_handler.go`):
`AddLocalZoneNode` creates the local `rtots-`/`tstor-` pair,
`AddRemoteZoneNode` creates the remote `tstor-<node>` port and, on
`ovn_cluster_router`, static routes for the remote node's subnet and
gateway-router join IP via the remote node's transit switch IP. The transit
switch IP of each node is published in the node annotation
`k8s.ovn.org/node-transit-switch-port-ifaddr`.

```bash
ovn-nbctl lr-route-list ovn_cluster_router
ovn-nbctl lsp-list transit_switch
ovn-nbctl --columns=name,type,options find logical_switch_port type=remote
```

### 3. Pod to Host

Pod `10.244.0.5` → the IP of its own node, `172.19.0.2`.

| step | where | src | dst | comment |
|:-----|:------|:----|:----|:--------|
| 1 | node switch `ovn-worker` | 10.244.0.5 | 172.19.0.2 | Pod default route via `10.244.0.1` |
| 2 | `ovn_cluster_router` | 10.244.0.5 | 172.19.0.2 | Router policy, priority 1004: `inport == "rtos-ovn-worker" && ip4.dst == 172.19.0.2 /* ovn-worker */` reroute `10.244.0.2` |
| 3 | node switch `ovn-worker` | 10.244.0.5 | 172.19.0.2 | Out of port `k8s-ovn-worker` |
| 4 | `ovn-k8s-mp0` | 10.244.0.5 | 172.19.0.2 | Received by the host; source is still the pod IP |

The policy is installed per node IP by `AddSameNodeIPPolicy`
(`go-controller/pkg/ovn/gatewayrouter/policybasedroutes.go`). The reply
follows the host route for the cluster subnet back through `ovn-k8s-mp0`.

Traffic to the IP of a **different** node is not covered by this policy. It
leaves like external traffic (flow 4) and crosses the underlay; see the
design page.

```bash
ovn-nbctl lr-policy-list ovn_cluster_router
ip addr show ovn-k8s-mp0
```

### 4. Pod to External

Pod `10.244.0.5` → `8.8.8.8`. The path depends on the gateway mode; see
[Gateway Modes](../../design/gateway-modes.md).

**Shared gateway mode (default)** – the packet stays in OVN and is SNATed by
the gateway router:

| step | where | src | dst | comment |
|:-----|:------|:----|:----|:--------|
| 1 | node switch `ovn-worker` | 10.244.0.5 | 8.8.8.8 | Pod default route via `10.244.0.1` |
| 2 | `ovn_cluster_router` | 10.244.0.5 | 8.8.8.8 | Default route `0.0.0.0/0` via the join IP of `GR_ovn-worker` |
| 3 | `join` switch | 10.244.0.5 | 8.8.8.8 | |
| 4 | `GR_ovn-worker` | 172.19.0.2 | 8.8.8.8 | SNAT of the cluster subnet to the node IP; default route to the external next hop out of `rtoe-GR_ovn-worker` |
| 5 | `ext_ovn-worker` → gateway bridge → NIC | 172.19.0.2 | 8.8.8.8 | Leaves the node |

The cluster-router route is created by
`GatewayManager.updateClusterRouterStaticRoutes` and the SNAT by
`updateGWRouterNAT` (`go-controller/pkg/ovn/gateway.go`). With
`config.Gateway.DisableSNATMultipleGWs` the cluster-subnet SNAT is replaced
by one SNAT per pod.

**Local gateway mode** – the packet leaves OVN through the management port
and is routed and masqueraded by the host:

| step | where | src | dst | comment |
|:-----|:------|:----|:----|:--------|
| 1 | node switch `ovn-worker` | 10.244.0.5 | 8.8.8.8 | Pod default route via `10.244.0.1` |
| 2 | `ovn_cluster_router` | 10.244.0.5 | 8.8.8.8 | `src-ip` route for the node subnet `10.244.0.0/24` via `10.244.0.2` |
| 3 | `ovn-k8s-mp0` | 10.244.0.5 | 8.8.8.8 | Enters the host network stack |
| 4 | host | 172.19.0.2 | 8.8.8.8 | Host routing table picks the egress interface; masquerade in the nftables table `inet ovn-kubernetes` (chains `ovn-kube-local-gw-masq` and `ovn-kube-pod-subnet-masq`) |

```bash
ovn-nbctl lr-route-list ovn_cluster_router
ovn-nbctl lr-nat-list GR_<node>
ovn-nbctl lr-route-list GR_<node>
# local gateway mode, on the node
nft list table inet ovn-kubernetes
```

### 5. Host to Pod

A host process on `ovn-worker` → pod `10.244.0.5`.

| step | where | src | dst | comment |
|:-----|:------|:----|:----|:--------|
| 1 | host | 172.19.0.2 | 10.244.0.5 | Route out of `ovn-k8s-mp0`: the node subnet is directly connected, the rest of the cluster subnet is routed via `10.244.0.1` |
| 2 | host, nftables chain `mgmtport-snat` | 10.244.0.2 | 10.244.0.5 | Postrouting SNAT to the management port IP |
| 3 | node switch `ovn-worker` | 10.244.0.2 | 10.244.0.5 | Enters on port `k8s-ovn-worker`; a pod on the same node is delivered by L2 |

The pod sees the management port IP of the node as source. For a pod on
another node the packet goes from the node switch to `ovn_cluster_router`
and continues as in flow 2 from step 2.

The `mgmtport-snat` chain is in the nftables table `inet ovn-kubernetes`
(`go-controller/pkg/node/managementport/port_linux.go`). It skips traffic
that must keep its source, such as `externalTrafficPolicy: Local` service
traffic. The older iptables chain `OVN-KUBE-SNAT-MGMTPORT` is only removed
by current code, never populated.

```bash
ip route show dev ovn-k8s-mp0
nft list chain inet ovn-kubernetes mgmtport-snat
```

---

## Debugging Tools

```bash
# Logical topology of the node's zone
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl show

# Trace a packet through the logical pipeline of the zone (pod on this node)
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-trace --ct new <node> \
  'inport == "<namespace>_<pod>" && eth.src == <pod-mac> && eth.dst == <gateway-mac> && ip4.src == <pod-ip> && ip4.dst == <dst-ip> && ip.ttl == 64'

# Geneve traffic between nodes (on the node, underlay interface)
tcpdump -ni <uplink> udp port 6081

# Host side of the management port
tcpdump -ni ovn-k8s-mp0 host <pod-ip>

# OpenFlow on br-int
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- \
  ovs-ofctl dump-flows br-int | grep <pod-ip>
```

`ovn-trace` stops at the zone boundary: for a cross-node flow it ends with
the output to the remote `tstor-<node>` port, and the trace has to be
continued in the destination node's zone.

The pod interface MTU is `config.Default.MTU` (1400 unless configured), which
leaves room for the Geneve encapsulation on a 1500-byte underlay.

## See Also

- [Traffic Flows (design)](../../design/traffic-flows.md)
- [Topology (design)](../../design/topology.md)
- [Gateway Modes (design)](../../design/gateway-modes.md)
- [Pod Lifecycle Flows](../pod-lifecycle/index.md)
- [Service Load Balancing](../service-loadbalancing/index.md)
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
