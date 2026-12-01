---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Data Plane Implementation

## Overview

This page lists what OVN-Kubernetes configures on a node outside of the OVN
databases: OVS bridges and ports, the management port, pod interfaces, host
routes and nftables/iptables rules. The logical side is in
[Topology](topology.md); the difference between the gateway modes is in
[Gateway Modes](gateway-modes.md).

All of it is done by the `ovnkube` process in the `ovnkube-controller`
container of the node's `ovnkube-node` pod (node controllers and CNI server),
except for the flows and tunnel ports on `br-int`, which belong to
`ovn-controller`.

| Component | Owner | Purpose |
|-----------|-------|---------|
| `br-int` | `ovn-controller` (flows, tunnel and patch ports); `ovnkube` adds pod ports and the management port | Integration bridge implementing the logical topology |
| External bridge (e.g. `breth0`) | `ovnkube` (bridge, flows) | Uplink to the physical network, shared between the host and OVN |
| `ovn-k8s-mp0` | `ovnkube` | Management port: host ↔ pod network |
| Pod veth / VF representor | `ovnkube` CNI server | Pod attachment to `br-int` |
| nftables table `inet ovn-kubernetes` | `ovnkube` | Service, SNAT and isolation rules on the host |
| Host routes and `ip rule`s | `ovnkube` | Reaching pods and services from the host |

There is no `br-local` bridge; local gateway mode uses the same bridges as
shared gateway mode.

---

## OVS Bridge Topology

### br-int (Integration Bridge)

- Flows are programmed only by `ovn-controller` from the node's local SBDB.
  The OpenFlow table layout is an OVN implementation detail that changes
  between OVN versions; use `ovn-trace` / `ovn-detrace` and
  `ovs-appctl ofproto/trace` rather than fixed table numbers.
- Ports:
  - one port per pod interface, with `external_ids:iface-id` naming the
    logical switch port;
  - `ovn-k8s-mp0`, the management port;
  - one Geneve tunnel port per other node (created by `ovn-controller` from
    the `Chassis` rows that `ZoneChassisHandler` writes to the SBDB);
  - `patch-br-int-to-<bridge>_<node>`, the patch port to the external bridge
    (created by `ovn-controller` for the localnet port).

### External bridge

- If the gateway interface is a NIC, `util.NicToBridge()` creates the bridge
  `br<nic>`, adds the NIC as a port and moves the NIC's IP addresses and
  routes to the bridge. If the gateway interface already is an OVS bridge it
  is used as is.
- `bridgedGatewayNodeSetup()` records the bridge in
  `external_ids:ovn-bridge-mappings` under the physical network name
  `physnet` and returns the interface ID `<bridge>_<node>`, which becomes the
  name of the localnet port on `ext_<node>`.
- `ovnkube` programs the OpenFlow flows of this bridge itself
  (`go-controller/pkg/node/bridgeconfig/bridgeflows.go`). They separate host
  traffic from OVN traffic using conntrack, steer service traffic and apply
  the masquerade addresses. They are documented in
  [design/bridge-flows.md](../design/bridge-flows.md) and
  [design/masquerade-ips.md](../design/masquerade-ips.md).

```bash
ovs-vsctl show
ovs-vsctl get Open_vSwitch . external_ids:ovn-bridge-mappings
ovs-ofctl dump-flows <bridge>
```

---

## Management Port (ovn-k8s-mp0)

`ovn-k8s-mp0` is an OVS internal port on `br-int`, bound to the logical switch
port `k8s-<node>` on the node switch. It gives the host an address inside the
node subnet.

| Property | Value |
|----------|-------|
| Address | second address of the node subnet (`.2`), `util.GetNodeManagementIfAddr()` |
| Gateway | first address of the node subnet (`.1`), the router port `rtos-<node>`; a static neighbour entry for it is installed on the interface |
| Routes | each cluster subnet via `.1`; the host ETP-local masquerade IP (`169.254.169.3` by default) via `.1` |
| MTU | `--mtu` (default 1400) |

The `.1` address is the cluster router, not the management port: pods use `.1`
as their default gateway and never route through the host unless the logical
topology sends them there (local gateway mode).

What it is used for:

- **Host → pod** (kubelet probes, host-network pods): the host routes the
  cluster subnets to `ovn-k8s-mp0`. The source is SNATed to the management
  port address by the nftables chain `mgmtport-snat`, so replies from any
  node return to this node's management port. A logical ACL on the node
  switch allows traffic from the management port address to pods even when a
  NetworkPolicy isolates them (`BaseNetworkController.addAllowACLFromNode()`).
- **Pod → host**: traffic to the management port address is delivered on the
  node switch.
- **Pod egress in local gateway mode**: see
  [Gateway Modes](gateway-modes.md#local-gateway-mode).
- **Services with `internalTrafficPolicy: Local` from the host**: packets
  marked `0x1745ec` are looked up in routing table 7, which routes the service
  CIDRs to `ovn-k8s-mp0` (`initMgmPortRoutingRules()`, `ip rule` priority 30).

`mgmtport-snat` (table `inet ovn-kubernetes`, `type nat hook postrouting
priority srcnat`) returns without SNAT when the packet does not leave through
the management port, when the destination port is in
`mgmtport-no-snat-nodeports`, when the source already is the management port
address, when destination/protocol/port is in `mgmtport-no-snat-services-v4`
/ `-v6`, or when the source is in `mgmtport-no-snat-subnets-v4` / `-v6`.
Everything else is SNATed to the management port address. The legacy iptables
chain `OVN-KUBE-SNAT-MGMTPORT` is only removed, never populated.

On DPU and some accelerated setups the management port is a netdev or VF
representor instead of an OVS internal port; see
[design/gateway-accelerated-interface-configuration.md](../design/gateway-accelerated-interface-configuration.md).

```bash
ip addr show ovn-k8s-mp0
ip route show dev ovn-k8s-mp0
ip neigh show dev ovn-k8s-mp0
nft list chain inet ovn-kubernetes mgmtport-snat
ip rule show; ip route show table 7
```

---

## Pod Interface Configuration

The end-to-end sequence (controller allocates addresses and writes the
`k8s.ovn.org/pod-networks` annotation, CNI waits for it and plumbs the
interface) is described in
[design/pod-creation-workflow.md](../design/pod-creation-workflow.md). The
node-side steps for a veth-backed pod are in
`go-controller/pkg/cni/helper_linux.go`:

1. `setupInterface()` creates the veth pair inside the pod network namespace
   and moves the host end to the host namespace. The host end is named after
   the first 15 characters of the sandbox (container) ID for the default
   network; for additional interfaces a suffix replaces the tail of that name.
   The pod end is named as requested by the runtime (`eth0` for the default
   network; `ovn-udn1` for a primary user-defined network; the Multus-assigned
   name such as `net1` for secondary attachments).
2. `setupNetwork()` sets MAC, addresses, gateway and additional routes inside
   the pod from the annotation. The default gateway is the `.1` address of
   the node subnet.
3. `ConfigureOVS()` adds the host end to `br-int` and sets these
   `external_ids` on the OVS `Interface`: `iface-id` (the logical switch port
   name, `<namespace>_<pod>` on the default network), `iface-id-ver` (pod
   UID), `attached_mac`, `ip_addresses`, `sandbox`, and `pod-if-name`. Any
   older OVS port with the same `iface-id` is removed first.
4. `ovn-controller` sees the `iface-id`, claims the matching `Port_Binding`
   and installs flows. The CNI ADD only returns once the port is reported up.

With `--unprivileged-mode` the CNI shim binary performs steps 1–3 itself
instead of the CNI server.

SR-IOV/VF-backed pods go through `setupSriovInterface()` instead: the VF is
moved into the pod and its representor is plugged into `br-int`.

When `enable-udp-aggregation` is set in the config, `setupVethUDPAggregationHost()`
enables `rx-gro` and `rx-udp-gro-forwarding` on the host veth and writes a
`gro_flush_timeout` of 50 µs (`50000` ns).

For a pod with several interfaces on the same non-primary network,
`setupNetwork()` sets `arp_ignore=1`, `arp_announce=2` and `rp_filter=2` on
the interface and adds source-based routing rules inside the pod.

```bash
ovs-vsctl --columns=name,external_ids find Interface external_ids:iface-id=<namespace>_<pod>
ovn-sbctl --columns=logical_port,chassis,up find Port_Binding logical_port=<namespace>_<pod>
```

---

## iptables/nftables Configuration

`ovnkube` manages its host rules in the nftables table `inet ovn-kubernetes`
(`OVNKubernetesNFTablesName` in `go-controller/pkg/node/nftables/helpers.go`).
Chains, sets and maps and where they are defined:

| Object | Kind | Purpose | Defined in |
|--------|------|---------|------------|
| `mgmtport-snat` | chain | SNAT host traffic entering OVN through the management port | `managementport/port_linux.go` |
| `mgmtport-no-snat-nodeports`, `mgmtport-no-snat-services-v4`/`-v6`, `mgmtport-no-snat-subnets-v4`/`-v6` | sets | Exemptions from that SNAT | `go-controller/pkg/types/const.go` |
| `ovn-kube-local-gw-masq`, `ovn-kube-pod-subnet-masq`, `ovn-kube-udn-masq` | chains | Local gateway mode masquerade | `go-controller/pkg/node/gateway_nftables.go` |
| `nodeports-v4`/`-v6`, `nodeports-etp-local-v4`/`-v6`, `external-ips-v4`/`-v6`, `external-ips-etp-local-v4`/`-v6` | maps/sets | NodePort, ExternalIP and LoadBalancer handling for host traffic, including `externalTrafficPolicy: Local` | `gateway_nftables.go` |
| `itp-services-to-mark-v4`/`-v6`, `itp-services-to-redirect-v4`/`-v6` | set/map | `internalTrafficPolicy: Local` handling | `gateway_nftables.go` |
| `services-etp-no-nodeport` | chain | ETP=Local services without node ports | `gateway_nftables.go` |
| `no-pmtud` with sets `remote-node-ips-v4`/`-v6` | chain (filter, output) | Drops locally generated ICMP "fragmentation needed" / ICMPv6 "packet too big" towards other cluster nodes | `go-controller/pkg/node/node_nftables.go` |
| `udn-service-prerouting`, `udn-service-output`, `udn-service-mark`, `udn-bgp-drop`, maps `udn-mark-nodeports`, `udn-mark-external-ips-v4`/`-v6` | chains/maps | Service traffic for user-defined networks | `go-controller/pkg/node/gateway_shared_intf.go` |
| `udn-isolation` with `udn-open-ports-*`, `udn-pod-default-ips-v4`/`-v6` | chain/sets | Default-network isolation of primary UDN pods | `go-controller/pkg/node/udn_isolation.go` |
| `egress-ip-snat`, `egress-ip-connmark`, `egress-ip-sec-filter` | chains | EgressIP on secondary host interfaces | `go-controller/pkg/types/const.go`, [EgressIP node controller](../controllers/node/egressip-node-controller.md) |

A second table, `ovn-kubernetes-egressip` (netdev family, chain
`egressip-drop`), is used to block ARP/NDP replies for egress IPs on the
uplink during shutdown (`SetupEgressIPARPBlockNFT()`).

iptables is still used for a few things: forwarding rules in the `filter`
table (for the management port in local gateway mode and for the masquerade
and service subnets), and clean-up of the legacy service chains
`OVN-KUBE-NODEPORT`, `OVN-KUBE-EXTERNALIP`, `OVN-KUBE-ETP` and `OVN-KUBE-ITP`,
which are no longer populated (`go-controller/pkg/node/gateway_iptables.go`).

```bash
nft list table inet ovn-kubernetes
nft list set inet ovn-kubernetes mgmtport-no-snat-nodeports
```

---

## Routing Tables

Routes that `ovnkube` maintains in the host's main table (through the route
manager, `go-controller/pkg/node/routemanager`):

| Destination | Via | Purpose |
|-------------|-----|---------|
| each cluster subnet | node subnet `.1` on `ovn-k8s-mp0` | host → pods |
| each service CIDR | dummy next-hop masquerade IP (`169.254.169.4` / `fd69::4` by default) on the external bridge | host → services; the bridge flows hand the traffic to the gateway router |
| host ETP-local masquerade IP | node subnet `.1` on `ovn-k8s-mp0` | `externalTrafficPolicy: Local` |

The dummy next hop does not exist; `ovnkube` installs a static neighbour entry
for it on the external bridge so the kernel can send the packet, and the
bridge flows take over from there.

Other tables:

- table 7: service CIDRs via `ovn-k8s-mp0` for fwmark `0x1745ec` (see above);
- one VRF and routing table per primary user-defined network on the node,
  managed by the
  [UserDefinedNode network controller](../controllers/node/userdefinednode-network-controller.md);
- tables used for EgressIP on secondary interfaces, managed by the
  [EgressIP node controller](../controllers/node/egressip-node-controller.md).

```bash
ip route show
ip route get <pod IP>
ip route get <service IP>
ip rule show
```

---

## Verification Commands

```bash
# OVS
ovs-vsctl show
ovs-vsctl list-ports br-int
ovs-ofctl dump-flows <external bridge>
ovs-appctl ofproto/trace br-int in_port=<port>,ip,nw_src=<src>,nw_dst=<dst>
ovs-appctl dpctl/dump-conntrack | grep <ip>

# host
ip addr show ovn-k8s-mp0
ip route show; ip rule show; ip route show table 7
nft list table inet ovn-kubernetes

# OVN (nb-ovsdb / sb-ovsdb containers of the node's ovnkube-node pod)
ovn-nbctl show
ovn-sbctl show
ovn-sbctl find Port_Binding logical_port=<namespace>_<pod>
```

---

## References

- [design/bridge-flows.md](../design/bridge-flows.md)
- [design/masquerade-ips.md](../design/masquerade-ips.md)
- [design/pod-creation-workflow.md](../design/pod-creation-workflow.md)
- [design/gateway-modes.md](../design/gateway-modes.md)
- [Default Node Network Controller](../controllers/node/default-node-network-controller.md)
- [Topology](topology.md), [Gateway Modes](gateway-modes.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
