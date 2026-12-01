# Gateway Modes in OVN-Kubernetes

The gateway mode decides how pod egress traffic (pod → outside the cluster)
leaves a node. It is set cluster-wide with `--gateway-mode` (`shared` or
`local`). The user-facing description, the comparison of the two modes and the
reasoning behind the cluster router routes are in
[design/gateway-modes.md](../design/gateway-modes.md); this page lists what the
code programs in each mode so that it can be checked on a node.

Example addresses used below: node subnet `10.244.0.0/24`, cluster subnet
`10.244.0.0/16`, service CIDR `10.96.0.0/16`, node IP `172.18.0.4`, default
masquerade subnet `169.254.169.0/29`.

---

## Overview

| | Shared gateway | Local gateway |
|---|---|---|
| Pod egress path | node switch → `ovn_cluster_router` → `join` → `GR_<node>` → `ext_<node>` → external bridge → NIC | node switch → `ovn_cluster_router` → management port `ovn-k8s-mp0` → host routing → external bridge → NIC |
| Where pod egress is SNATed to the node IP | OVN, on `GR_<node>` | host, nftables chain `ovn-kube-local-gw-masq` |
| Route on `ovn_cluster_router` | default route (dst-ip) via the join address of `GR_<node>` | node subnet src-ip route via the management port address |
| `--gateway-vlanid` | supported | rejected at config validation |

The mode is not a property of the OVS bridges or of the logical topology: both
modes create the same bridges, the same gateway router, external switch and
management port. With the Helm chart the mode comes from `global.gatewayMode`
(default `shared`), which sets the `OVN_GATEWAY_MODE` environment variable of
the `ovnkube-controller` container. The `ovnkube` binary itself has no default:
without `--gateway-mode` gateway functionality is disabled.

---

## Shared Physical Topology (Both Modes)

```
  br-int                                   external bridge, e.g. breth0
  ├─ pod veth ports                        ├─ breth0 (bridge internal port: node IP + host masquerade IP)
  ├─ ovn-k8s-mp0 (internal port)           ├─ eth0   (uplink, no IP)
  ├─ Geneve tunnel ports (ovn-controller)  └─ patch-breth0_<node>-to-br-int
  └─ patch-br-int-to-breth0_<node>  ◄─────────────┘ (patch pair created by ovn-controller)
```

- When the gateway interface is a plain NIC, `ovnkube` creates an OVS bridge
  named `br<interface>` for it, adds the NIC as a port and moves the NIC's
  addresses and routes to the bridge (`util.NicToBridge()`). An existing OVS
  bridge can be passed as the gateway interface instead and is used as is.
- `external_ids:ovn-bridge-mappings` on the `Open_vSwitch` row maps the
  physical network name `physnet` to that bridge
  (`bridgedGatewayNodeSetup()` in `go-controller/pkg/node/bridgeconfig`). The
  localnet port `<bridge>_<node>` on logical switch `ext_<node>` refers to it,
  and `ovn-controller` creates the patch ports for it.
- The OpenFlow flows on the external bridge are written by `ovnkube`; they are
  documented in [design/bridge-flows.md](../design/bridge-flows.md).

```bash
# in the ovs-daemons container of the node's ovs-node pod (or on the host)
ovs-vsctl show
ovs-vsctl get Open_vSwitch . external_ids:ovn-bridge-mappings   # "physnet:breth0"
```

---

## Shared Gateway Mode

Pod egress stays inside OVN until it reaches the external bridge.

```
pod 10.244.0.5 → 8.8.8.8

1. node switch <node> → ovn_cluster_router (rtos-<node>)
2. ovn_cluster_router: default route 0.0.0.0/0 via <join IP of GR_<node>>
3. join switch → GR_<node>
4. GR_<node>: SNAT 10.244.0.0/16 → node IP, route to the external next hop
5. ext_<node> → localnet port <bridge>_<node> → external bridge → uplink
```

What to look for in the node's NBDB:

```bash
ovn-nbctl lr-route-list ovn_cluster_router
#   0.0.0.0/0    <GR join IP>  dst-ip          pod egress
#   <GR join IP> <GR join IP>  dst-ip          return traffic to the same GR
#   <other node subnet>  <other node transit IP>  dst-ip   (one per other node)

ovn-nbctl lr-nat-list GR_<node>
#   snat  <node IP>  <cluster subnet>
#   snat  <node IP>  <GR join IP>
```

The cluster subnet SNAT is not created when `--disable-snat-multiple-gws` is
set (default network only); per-pod SNAT entries are managed instead
(`DefaultNetworkController.AddPodSNATOps()`). The SNAT port range comes from
`--ephemeral-port-range`.

The default route is used for Layer 3 networks on the Geneve overlay. EVPN and
no-overlay transports and Layer 2 topologies keep a per-node-subnet src-ip
route to the gateway router instead (`usesDefaultEgressRoute()` in
`go-controller/pkg/ovn/gateway.go`).

---

## Local Gateway Mode

Pod egress leaves OVN through the management port and is routed and
masqueraded by the host.

```
pod 10.244.0.5 → 8.8.8.8

1. node switch <node> → ovn_cluster_router (rtos-<node>)
2. ovn_cluster_router: src-ip route 10.244.0.0/24 via 10.244.0.2 (management port)
3. back to node switch <node> → port k8s-<node> → host interface ovn-k8s-mp0
4. host routing table: default route via the external bridge
5. nftables: masquerade to the node IP (chain ovn-kube-local-gw-masq)
6. external bridge → uplink
```

### Cluster router route

`BaseNetworkController.syncNodeManagementPort()` adds, in local gateway mode
only, one src-ip static route per node subnet with the management port address
as next hop:

```bash
ovn-nbctl lr-route-list ovn_cluster_router | grep src-ip
#   10.244.0.0/24   10.244.0.2  src-ip
```

Why this has to be a src-ip route (and why shared mode can use a default route)
is explained in
[design/gateway-modes.md](../design/gateway-modes.md#pod-egress-routing-on-the-cluster-router).

### Host nftables rules

`initLocalGateway()` (`go-controller/pkg/node/gateway_localnet.go`) installs,
in table `inet ovn-kubernetes`:

```text
chain ovn-kube-local-gw-masq {
    comment "OVN local gateway masquerade"
    type nat hook postrouting priority srcnat + 1; policy accept;
    ip saddr <OVN masquerade IP> masquerade
    jump ovn-kube-pod-subnet-masq
    jump ovn-kube-udn-masq                 # only with network segmentation enabled
}

chain ovn-kube-pod-subnet-masq {
    ip saddr <node subnet> masquerade
}

chain ovn-kube-udn-masq {
    comment "OVN UDN masquerade"
    ip saddr != <default network masquerade IPs> ip daddr != <service CIDR> ip saddr <UDN masquerade range> masquerade
}
```

The base chain is registered at priority 101, i.e. after the `mgmtport-snat`
chain, which hooks postrouting at the standard source NAT priority. For a pod
network advertised with BGP the pod subnet rule is narrowed to destinations in
the `remote-node-ips-v4` / `remote-node-ips-v6` sets, and with no-overlay
outbound SNAT an exemption set is consulted first
(`getLocalGatewayPodSubnetMasqueradeNFTRule()`).

The same function also inserts iptables `filter` rules that allow forwarding
to and from the management port (`initLocalGatewayIPTFilterRules()`).

```bash
nft list chain inet ovn-kubernetes ovn-kube-local-gw-masq
nft list chain inet ovn-kubernetes ovn-kube-pod-subnet-masq
```

These are native nftables rules; `iptables -t nat -L` does not show them.

---

## Configured in both modes

The following are not specific to a gateway mode, although they are often
noticed first on local gateway clusters.

### Management port

| Property | Value |
|----------|-------|
| Host interface | `ovn-k8s-mp0`, OVS internal port on `br-int` |
| Address | `.2` of the node subnet (`util.GetNodeManagementIfAddr()`) |
| Logical port | `k8s-<node>` on the node switch |
| Next hop | `.1` of the node subnet (router port `rtos-<node>`), with a static neighbour entry |

Traffic that the host sends into OVN through `ovn-k8s-mp0` is SNATed to the
management port address by the nftables chain `mgmtport-snat` (postrouting,
source NAT priority), except for the cases its `return` rules list: traffic
not leaving through the management port, node ports in
`mgmtport-no-snat-nodeports`, traffic already sourced from the management port
address, services in `mgmtport-no-snat-services-v4` / `-v6` and source subnets
in `mgmtport-no-snat-subnets-v4` / `-v6`. See
`go-controller/pkg/node/managementport/port_linux.go`.

### Host to service traffic and masquerade IPs

Host-originated traffic to a service CIDR is routed to the external bridge with
the dummy next-hop masquerade IP (`configureSvcRouteViaInterface()` with
`DummyNextHopIPs()`), where OpenFlow rewrites it and hands it to the gateway
router, which load-balances it. Defaults from `go-controller/pkg/config/config.go`:

| Address (IPv4 / IPv6) | Config field |
|-----------------------|--------------|
| `169.254.169.1` / `fd69::1` | `V4OVNMasqueradeIP` / `V6OVNMasqueradeIP` |
| `169.254.169.2` / `fd69::2` | `V4HostMasqueradeIP` / `V6HostMasqueradeIP` |
| `169.254.169.3` / `fd69::3` | `V4HostETPLocalMasqueradeIP` / `V6HostETPLocalMasqueradeIP` |
| `169.254.169.4` / `fd69::4` | `V4DummyNextHopMasqueradeIP` / `V6DummyNextHopMasqueradeIP` |
| `169.254.169.5` / `fd69::5` | `V4OVNServiceHairpinMasqueradeIP` / `V6OVNServiceHairpinMasqueradeIP` |

The subnet is changed with `--gateway-v4-masquerade-subnet` /
`--gateway-v6-masquerade-subnet`; user-defined networks need a larger subnet
than the default `/29`, because each network gets its own masquerade
addresses. How the addresses are used is described in
[design/masquerade-ips.md](../design/masquerade-ips.md) and
[design/bridge-flows.md](../design/bridge-flows.md).

```bash
ip route show <service CIDR>          # via <dummy next hop> dev <external bridge>
ip neigh show dev <external bridge>   # permanent entries for the masquerade next hops
```

### Routing table 7

`initMgmPortRoutingRules()` creates routing table 7 with a route for each
service CIDR via the node subnet `.1` on `ovn-k8s-mp0`, and an `ip rule` with
priority 30 that sends packets with fwmark `0x1745ec` (`OVNKubeITPMark`) to
it. It is used for host traffic to services with
`internalTrafficPolicy: Local`. `ovn-k8s-mp0` is put in loose `rp_filter`
mode for the return traffic.

```bash
ip rule show | grep 0x1745ec       # 30: from all fwmark 0x1745ec lookup 7
ip route show table 7
```

---

## Configuration

```bash
--gateway-mode=shared|local
--gateway-interface=<interface or OVS bridge>   # default: interface holding the default route
--gateway-nexthop=<ip>                          # default: taken from the default route
--gateway-vlanid=<id>                           # shared mode only
--allow-no-uplink                               # local mode: allow an external bridge without uplink port
```

Helm:

```yaml
global:
  gatewayMode: "shared"
```

The mode in use on a node is recorded in the `mode` field of the node
annotation `k8s.ovn.org/l3-gateway-config`:

```bash
kubectl get node <node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/l3-gateway-config}'
```

---

## Troubleshooting pod egress

Run the `ovn-nbctl` commands in the `nb-ovsdb` container of the node's
`ovnkube-node` pod; run `ip`, `nft` and `ovs-vsctl` on the node.

| Check | Shared | Local |
|-------|--------|-------|
| Egress route on `ovn_cluster_router` | `ovn-nbctl lr-route-list ovn_cluster_router` shows `0.0.0.0/0` via the GR join IP | shows `<node subnet>` src-ip via the management port IP |
| SNAT | `ovn-nbctl lr-nat-list GR_<node>` has an `snat` row for the pod's subnet (or pod IP) | `nft list chain inet ovn-kubernetes ovn-kube-pod-subnet-masq` has the node subnet |
| Exit point | `ovn-nbctl lsp-list ext_<node>` shows the localnet port; `ovs-vsctl get Open_vSwitch . external_ids:ovn-bridge-mappings` | `ip addr show ovn-k8s-mp0` is up with the `.2` address; `ip route show default` |
| On the wire | `tcpdump -ni <uplink> host <destination>` shows the node IP as source | same |

If objects are missing after a restart of OVS or of the node, restart the
`ovnkube-node` pod of that node; `ovnkube` re-creates the bridge
configuration, flows and nftables rules at start-up.

---

## References

- [design/gateway-modes.md](../design/gateway-modes.md)
- [design/bridge-flows.md](../design/bridge-flows.md)
- [design/masquerade-ips.md](../design/masquerade-ips.md)
- [Topology](topology.md)
- [Data Plane Implementation](data-plane-implementation.md)
- [Default Node Network Controller](../controllers/node/default-node-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
