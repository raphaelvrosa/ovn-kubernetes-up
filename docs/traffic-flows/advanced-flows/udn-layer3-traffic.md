# Layer3 UDN Traffic Flow

A Layer3 UDN has the same shape as the cluster default network: every node gets its own subnet and
logical switch, and a cluster router routes between them. The topology is built per zone by
`Layer3UserDefinedNetworkController` in
`go-controller/pkg/ovn/layer3_user_defined_network_controller.go`; see the
[Layer3 UDN Network Controller](../../controllers/ovn-controller/udn-layer3-network-controller.md)
page.

Object names below use `<prefix>`, the network name with `-` and `/` replaced by `.` and followed
by `_`. For the UDN `tenant-a/tenant-a-network` it is `tenant.a_tenant.a.network_`. See
[UDN Traffic Flow](./udn-traffic.md#how-ovn-objects-are-named).

---

## Topology

Each node runs its own OVN zone, so the picture below is what the NB database of `node1` holds.
Other nodes appear only as remote ports on the transit switch.

```
            pod-a 172.16.1.5        pod-b 172.16.1.6
                   │                       │
        ┌──────────┴───────────────────────┴──────────┐
        │ node switch  <prefix>node1   172.16.1.0/24  │
        └──────────────────────┬──────────────────────┘
                               │ stor-<prefix>node1 / rtos-<prefix>node1 (172.16.1.1)
        ┌──────────────────────┴──────────────────────┐
        │ cluster router  <prefix>ovn_cluster_router  │
        └───────┬──────────────────────────────┬──────┘
                │                              │ primary role only
   ┌────────────┴─────────────┐    ┌───────────┴────────────┐
   │ transit switch           │    │ join switch            │
   │ <prefix>transit_switch   │    │ <prefix>join           │
   └────────────┬─────────────┘    └───────────┬────────────┘
                │ Geneve                       │
          other nodes              ┌───────────┴────────────┐
                                   │ gateway router         │
                                   │ GR_<prefix>node1       │
                                   └───────────┬────────────┘
                                   ┌───────────┴────────────┐
                                   │ external switch        │
                                   │ ext_<prefix>node1      │
                                   └───────────┬────────────┘
                                         external bridge
```

- **Node subnets** are carved out of the UDN's `subnets` by the cluster manager, one per node and
  IP family, with the prefix length given by `hostSubnet`. They are
  published in the node annotation `k8s.ovn.org/node-subnets` under the network name. Pods get
  their address from the subnet of the node they run on.
- **Transit switch**: created unless the network uses the no-overlay or EVPN transport. The local
  node connects its cluster router to it; every other node is a port of type `remote` plus a static
  route on the cluster router for that node's subnet.
- **Join switch, gateway router, external switch, management port**: created only when the UDN has
  role `Primary`. A secondary Layer3 UDN consists of the node switches, the cluster router and the
  transit switch, and nothing else.

---

## Flow 1: pods on the same node

Pod A `172.16.1.5` and pod B `172.16.1.6` are both on `node1`.

| Step | Where | Action |
|------|-------|--------|
| 1 | Pod A | Destination is in its own /24; resolves pod B's MAC and sends on the UDN interface |
| 2 | `br-int` | The veth's `iface-id` maps the packet to pod A's port on `<prefix>node1` |
| 3 | Node switch | Port security, ACLs, then L2 lookup of pod B's MAC |
| 4 | `br-int` | Output to pod B's veth |

OVN switches do not learn MACs for pod ports: the pod's MAC and IPs are set in the `addresses`
column of its port, and ARP for a pod IP is answered by OVN.

---

## Flow 2: pods on different nodes

Pod A `172.16.1.5` on `node1`, pod C `172.16.2.5` on `node2`.

| Step | Where | Action |
|------|-------|--------|
| 1 | Pod A | Destination is outside its /24; sends to the gateway `172.16.1.1` |
| 2 | Node switch `<prefix>node1` | Forwards to the router port |
| 3 | Cluster router (node1 zone) | Static route for `172.16.2.0/24` points to node2's transit switch port address |
| 4 | Transit switch | node2's port is of type `remote`; the packet is Geneve-encapsulated to node2 |
| 5 | Cluster router (node2 zone) | Entered from the transit switch; `172.16.2.0/24` is directly connected |
| 6 | Node switch `<prefix>node2` | Delivers to pod C |

The source address is unchanged. The reply takes the same path in reverse.

---

## Flow 3: pod to outside the cluster (primary role)

Pod A `172.16.1.5` on `node1` connects to `203.0.113.50`. The network's ID is 1, so with the
default masquerade subnet its gateway router masquerade IP is `169.254.0.11`.

**Shared gateway mode**

| Step | Where | Source IP | Action |
|------|-------|-----------|--------|
| 1 | Pod A | 172.16.1.5 | Default route via `ovn-udn1` to `172.16.1.1` |
| 2 | Cluster router | 172.16.1.5 | Sends traffic from the node's subnet to the node's gateway router over the join switch |
| 3 | Gateway router `GR_<prefix>node1` | 169.254.0.11 | SNAT to the network's masquerade IP |
| 4 | External switch `ext_<prefix>node1` | 169.254.0.11 | Leaves OVN through the network's patch port into the external bridge |
| 5 | External bridge | node1 IP | Flow matching the patch port and the masquerade source commits to conntrack with SNAT to the node IP and outputs to the physical port |

Replies are un-NATed in the same two places and routed back to the pod.

**Local gateway mode**

| Step | Where | Source IP | Action |
|------|-------|-----------|--------|
| 1 | Pod A | 172.16.1.5 | Default route via `ovn-udn1` |
| 2 | Cluster router | 169.254.0.12 | Sends traffic from the node's subnet to the management port; packets leaving through it are SNATed to the management port masquerade IP |
| 3 | Host, `ovn-k8s-mp1` | 169.254.0.12 | Packet arrives in the network's VRF and is routed with the VRF's table |
| 4 | Host nftables | node IP | `ovn-kube-udn-masq` chain masquerades sources in the masquerade subnet |

The per-network masquerade IP is what keeps two UDNs with the same pod subnet apart in the host's
conntrack. See [Egress from a primary UDN](./udn-traffic.md#egress-from-a-primary-udn) for how the
addresses are derived.

An EgressIP that selects the pod replaces the node IP as the final source address. Advertising the
network with BGP changes these SNAT rules; see
[Route advertisements](../../features/bgp-integration/route-advertisements.md).

### Secondary role

A secondary Layer3 UDN has no gateway router, join switch or management port, so there is no path
from it to the outside of the cluster or to the host, and Services do not work on it. Pods reach
only other pods of the same network; everything else leaves through the pod's primary network
interface.

---

## Flow 4: pod to ClusterIP (primary role)

The service controller programs the Services of the UDN's namespaces into load balancers that belong
to the network's own load balancer groups (`<prefix>clusterLBGroup`, `<prefix>clusterSwitchLBGroup`,
`<prefix>clusterRouterLBGroup`). The node switch references the first two, so the ClusterIP is
DNATed to a UDN endpoint address on the client's node switch, and the rest of the path is Flow 1
or Flow 2. The ClusterIP comes from the cluster's service CIDR, not from the UDN subnet, and the
endpoints are taken from the mirrored EndpointSlices that carry the UDN addresses (see
[EndpointSlices mirror controller](../../features/user-defined-networks/user-defined-networks.md#endpointslices-mirror-controller-for-user-defined-networks)).

---

## Inspecting

Run against the NB database of the node of interest (`nb-ovsdb` container of its `ovnkube-node`
pod):

```bash
# Node switch and its subnet
ovn-nbctl get Logical_Switch tenant.a_tenant.a.network_<node> other_config

# Cluster router ports and routes
ovn-nbctl lrp-list tenant.a_tenant.a.network_ovn_cluster_router
ovn-nbctl lr-route-list tenant.a_tenant.a.network_ovn_cluster_router
ovn-nbctl lr-policy-list tenant.a_tenant.a.network_ovn_cluster_router

# Transit switch: one router port for the local node, one remote port per other node
ovn-nbctl lsp-list tenant.a_tenant.a.network_transit_switch

# Primary role only
ovn-nbctl lsp-list tenant.a_tenant.a.network_join
ovn-nbctl lr-nat-list GR_tenant.a_tenant.a.network_<node>
```

```bash
# Per-node subnets of the network
kubectl get node <node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}'
```

---

## Troubleshooting

**Same-node traffic works, cross-node does not.** In the source node's zone, check that the cluster
router has a static route for the destination node's subnet and that the transit switch has a
`remote` port for that node. Both are created from the remote node's annotations, so a node that
has no subnet for this network yet has neither.

**Pods on one node get no address.** The node has no entry for the network in
`k8s.ovn.org/node-subnets`. The cluster subnet may have no free host subnet left; a primary Layer3
UDN can be extended with another cluster subnet, see
[Expanding a Primary Layer3 UDN](../../features/user-defined-networks/user-defined-networks.md#expanding-a-primary-layer3-udn-with-additional-cluster-subnets).

**Pod-to-pod works, egress does not (primary role).** Check the gateway router and its NAT, the
join switch, and on the node the management port `ovn-k8s-mp<network ID>` and the VRF. See
[Node plumbing of a primary UDN](./udn-traffic.md#node-plumbing-of-a-primary-udn).

---

## See also

- [UDN Traffic Flow](./udn-traffic.md)
- [Layer2 UDN Traffic Flow](./udn-layer2-traffic.md)
- [Localnet UDN Traffic Flow](./udn-localnet-traffic.md)
- [User Defined Networks](../../features/user-defined-networks/user-defined-networks.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
