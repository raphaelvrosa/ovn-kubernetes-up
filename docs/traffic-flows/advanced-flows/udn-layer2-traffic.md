# Layer2 UDN Traffic Flow

A Layer2 UDN puts every pod of the network, on every node, on one logical switch with one subnet.
There are no per-node subnets, so a pod (or a KubeVirt VM) can keep its address when it moves to
another node. The topology is built per zone by `Layer2UserDefinedNetworkController` in
`go-controller/pkg/ovn/layer2_user_defined_network_controller.go`; see the
[Layer2 UDN Network Controller](../../controllers/ovn-controller/udn-layer2-network-controller.md)
page.

Object names below use `<prefix>`, the network name with `-` and `/` replaced by `.` and followed
by `_`. For the UDN `tenant-a/tenant-a-network` it is `tenant.a_tenant.a.network_`. See
[UDN Traffic Flow](./udn-traffic.md#how-ovn-objects-are-named).

**Example**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  topology: Layer2
  layer2:
    role: Primary
    subnets:
    - 172.16.0.0/16
```

---

## Topology

Each node runs its own OVN zone and holds its own copy of the topology.

```
   pod-a 172.16.0.5 (node1)   pod-b 172.16.0.6 (node1)   pod-c 172.16.0.7 (node2)
            │                          │                          ┆ Geneve
   ┌────────┴──────────────────────────┴──────────────────────────┴───────┐
   │ switch  <prefix>ovn_layer2_switch   172.16.0.0/16                    │
   └────────────────────────────────┬─────────────────────────────────────┘
                                    │ primary role only
                  stotr-<switch> / trtos-<switch> (172.16.0.1)
   ┌────────────────────────────────┴─────────────────────────────────────┐
   │ transit router  <prefix>transit_router                               │
   └────────────────────────────────┬─────────────────────────────────────┘
                 trtor-GR_<prefix>node1 / rtotr-GR_<prefix>node1
   ┌────────────────────────────────┴─────────────────────────────────────┐
   │ gateway router  GR_<prefix>node1                                     │
   └────────────────────────────────┬─────────────────────────────────────┘
   ┌────────────────────────────────┴─────────────────────────────────────┐
   │ external switch  ext_<prefix>node1                                   │
   └────────────────────────────────┬─────────────────────────────────────┘
                              external bridge
```

- **Switch**: `other_config:subnet` is the whole network subnet. Unless the network uses the
  no-overlay or EVPN transport, the switch is configured as an interconnect transit switch, so it
  has the same tunnel key in every zone, and each zone creates a port for every pod of the network,
  including pods on other nodes. Traffic to a pod on another node is sent to that node over Geneve.
- **Addresses** are allocated by the cluster manager from the single subnet and recorded in the
  pod's `k8s.ovn.org/pod-networks` annotation.
- **Secondary role**: the switch is all there is. No router, no gateway address, no Services and
  no path out of the network.
- **Primary role**: the switch is connected to a transit router, which holds the gateway address
  of the subnet (the first address by default) with a MAC that is the same on every node. The
  transit router has a point-to-point link to the gateway router of each node, addressed from the
  network's transit subnet. The node's management port `ovn-k8s-mp<network ID>` is a port of the
  switch as well.

Deployments created with the older primary Layer2 topology, which had no transit router, must be
migrated before upgrading; see
[Primary Layer2 upgrade prerequisite](../../features/user-defined-networks/user-defined-networks.md#primary-layer2-upgrade-prerequisite).

---

## Flow 1: pods on the same node

Pod A `172.16.0.5` and pod B `172.16.0.6` are both on `node1`.

| Step | Where | Action |
|------|-------|--------|
| 1 | Pod A | Destination is on-link; resolves pod B's MAC and sends on the UDN interface |
| 2 | `br-int` | The veth's `iface-id` maps the packet to pod A's port on `<prefix>ovn_layer2_switch` |
| 3 | Switch | Port security, ACLs, then L2 lookup of pod B's MAC |
| 4 | `br-int` | Output to pod B's veth |

Pod MACs are not learned: with IPAM, the MAC and IPs of each pod are set on its port and OVN
answers ARP for them.

---

## Flow 2: pods on different nodes

Pod A `172.16.0.5` on `node1`, pod C `172.16.0.7` on `node2`. Both are in the same subnet, so no
router is involved.

| Step | Where | Action |
|------|-------|--------|
| 1 | Pod A | Destination is on-link; resolves pod C's MAC and sends on the UDN interface |
| 2 | Switch (node1 zone) | L2 lookup finds pod C's port, which in this zone stands for a pod on node2 |
| 3 | `br-int` on node1 | Geneve-encapsulates to node2 |
| 4 | Switch (node2 zone) | Delivers to pod C's local port |

IP and MAC addresses are unchanged end to end.

---

## Flow 3: pod to outside the cluster (primary role)

Pod A `172.16.0.5` on `node1` connects to `203.0.113.50`. The network's ID is 1, so with the
default masquerade subnet its gateway router masquerade IP is `169.254.0.11`.

**Shared gateway mode**

| Step | Where | Source IP | Action |
|------|-------|-----------|--------|
| 1 | Pod A | 172.16.0.5 | Default route via `ovn-udn1` to the gateway `172.16.0.1` |
| 2 | Switch | 172.16.0.5 | Forwards to the transit router port |
| 3 | Transit router | 172.16.0.5 | Routes to the gateway router of the pod's node |
| 4 | Gateway router `GR_<prefix>node1` | 169.254.0.11 | SNAT to the network's masquerade IP |
| 5 | External switch `ext_<prefix>node1` | 169.254.0.11 | Leaves OVN through the network's patch port into the external bridge |
| 6 | External bridge | node1 IP | Flow matching the patch port and the masquerade source commits to conntrack with SNAT to the node IP and outputs to the physical port |

**Local gateway mode**: the transit router sends the traffic to the node's management port and
SNATs it to the management port masquerade IP (`169.254.0.12` for network ID 1). It arrives on
`ovn-k8s-mp1` in the network's VRF, is routed by the host, and is masqueraded in the nftables chain
`ovn-kube-udn-masq`.

See [Egress from a primary UDN](./udn-traffic.md#egress-from-a-primary-udn) for the masquerade
addresses and [Node plumbing of a primary UDN](./udn-traffic.md#node-plumbing-of-a-primary-udn)
for the host side.

---

## Flow 4: pod to ClusterIP (primary role)

The service controller programs the Services of the UDN's namespaces into load balancers that belong
to the network's own load balancer groups (`<prefix>clusterLBGroup`, `<prefix>clusterSwitchLBGroup`,
`<prefix>clusterRouterLBGroup`). The switch references the first two, so the ClusterIP is DNATed to
a UDN endpoint address on the switch, and delivery to the endpoint is Flow 1 or Flow 2. The
ClusterIP comes from the cluster's service CIDR, not from the UDN subnet.

---

## Network policy

- **Primary role**: `NetworkPolicy` objects in the UDN's namespaces apply to the UDN interface,
  as they would on the default network.
- **Secondary role**: `NetworkPolicy` does not apply. Use `MultiNetworkPolicy`, which requires
  `--enable-multi-networkpolicy` and a network with IPAM; see
  [Multi-network policies](../../features/multiple-networks/multi-network-policies.md).

---

## Inspecting

Run against the NB database of the node of interest (`nb-ovsdb` container of its `ovnkube-node`
pod):

```bash
# Switch, its subnet and ports
ovn-nbctl get Logical_Switch tenant.a_tenant.a.network_ovn_layer2_switch other_config
ovn-nbctl lsp-list tenant.a_tenant.a.network_ovn_layer2_switch

# Primary role only: transit router and the node's gateway router
ovn-nbctl lrp-list tenant.a_tenant.a.network_transit_router
ovn-nbctl lr-route-list tenant.a_tenant.a.network_transit_router
ovn-nbctl lr-nat-list GR_tenant.a_tenant.a.network_<node>

# Load balancer groups of the network
ovn-nbctl --columns=name find Load_Balancer_Group name=tenant.a_tenant.a.network_clusterLBGroup
```

---

## Troubleshooting

**Same-node traffic works, cross-node does not.** In the source node's zone, check that the switch
has a port for the destination pod. Then check Geneve connectivity between the nodes (UDP port
6081) and that the path MTU leaves room for the encapsulation: the UDN `mtu` must be smaller than
the MTU of the node network.

**Pod-to-pod works, egress does not (primary role).** Check that the transit router has a port to
the node's gateway router, that the gateway router has a SNAT to the network's masquerade IP, and
on the node that the management port and the VRF exist.

**ClusterIP does not answer (primary role).** Check that the Service has a mirrored EndpointSlice
with UDN addresses (see
[EndpointSlices mirror controller](../../features/user-defined-networks/user-defined-networks.md#endpointslices-mirror-controller-for-user-defined-networks))
and that the switch references the network's load balancer groups.

---

## See also

- [UDN Traffic Flow](./udn-traffic.md)
- [Layer3 UDN Traffic Flow](./udn-layer3-traffic.md)
- [Localnet UDN Traffic Flow](./udn-localnet-traffic.md)
- [Layer2 transit router design](../../okeps/okep-5094-layer2-transit-router.md)
- [Live Migration](../../features/live-migration.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
