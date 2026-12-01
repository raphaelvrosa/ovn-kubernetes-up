# Localnet UDN Traffic Flow

A Localnet UDN connects pods to a physical network through an OVS bridge on each node. There is no
overlay, no router and no NAT: pods appear on the physical network with their own MAC and IP
addresses. Localnet is a secondary-only topology and is only available through
`ClusterUserDefinedNetwork` (or a plain NetworkAttachmentDefinition, see
[Multi-homing](../../features/multiple-networks/multi-homing.md#switched-localnet-topology)).

The topology is built per zone by `LocalnetUserDefinedNetworkController` in
`go-controller/pkg/ovn/localnet_user_defined_network_controller.go`; see the
[Localnet UDN Network Controller](../../controllers/ovn-controller/udn-localnet-network-controller.md)
page.

Object names below use `<prefix>`, the network name with `-` and `/` replaced by `.` and followed
by `_`. For the CUDN `provider-net` the network name is `cluster_udn_provider-net` and the prefix is
`cluster_udn_provider.net_`. See [UDN Traffic Flow](./udn-traffic.md#how-ovn-objects-are-named).

**Example**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: provider-net
spec:
  namespaceSelector:
    matchLabels:
      kubernetes.io/metadata.name: tenant-a
  network:
    topology: Localnet
    localnet:
      role: Secondary
      physicalNetworkName: physnet1
      subnets:
      - 192.168.1.0/24
      excludeSubnets:
      - 192.168.1.0/26
      vlan:
        mode: Access
        access:
          id: 100
```

A pod attaches with the annotation `k8s.v1.cni.cncf.io/networks: provider-net` and gets a `net1`
interface.

---

## Topology

```
        pod-a 192.168.1.70 (net1)
                 │
   ┌─────────────┴────────────────────────────┐
   │ switch  <prefix>ovn_localnet_switch      │
   │                                          │
   │ port  <prefix>ovn_localnet_port          │
   │   type=localnet  addresses=unknown       │
   │   options:network_name=physnet1          │
   │   tag_request=100                        │
   └─────────────┬────────────────────────────┘
                 │ patch port created by ovn-controller
   ┌─────────────┴────────────────────────────┐
   │ OVS bridge mapped to physnet1            │
   │ (ovn-bridge-mappings on the node)        │
   └─────────────┬────────────────────────────┘
            physical network, VLAN 100
```

- **Switch**: one per network. Each zone only has ports for the pods on its own node; pods on other
  nodes are reached through the physical network like any other host on it.
- **Localnet port**: `options:network_name` is the `physicalNetworkName` of the network, or the
  network name when a NAD does not set one. `tag_request` is set only when a VLAN is configured.
  OVN tags frames with that VLAN when they leave through the port and accepts frames with that VLAN
  coming in; pods always see untagged frames.
- **Bridge mapping**: OVN-Kubernetes does not create the bridge or the mapping for a localnet
  network. The node must have `<physical network name>:<bridge>` in
  `external_ids:ovn-bridge-mappings` of its `Open_vSwitch` row. The bridge can be the node's
  external bridge or a dedicated one.
- **Addresses**: with `subnets`, OVN-Kubernetes assigns pod IPs from them, skipping
  `excludeSubnets`, which is how addresses already used on the physical network are kept out of the
  pool. With `ipam.mode: Disabled` the pod configures its own IPs, and with `ipam.mode: DHCP` a DHCP
  server on the physical network assigns them; see
  [DHCP IPAM for Localnet Networks](../../features/user-defined-networks/dhcp-ipam-localnet.md).
  There is no OVN gateway on the subnet; a default gateway, if any, is a router on the physical
  network.

---

## Flow 1: pod to a host on the physical network

Pod A `192.168.1.70` connects to the physical host `192.168.1.200`.

| Step | Where | Action |
|------|-------|--------|
| 1 | Pod A | Destination is on-link on `net1`; sends an ARP request |
| 2 | Switch | The address is not one of its pod ports; the request is flooded and reaches the localnet port, which has `unknown` in its addresses |
| 3 | Localnet port | The frame crosses the patch port into the mapped bridge, tagged with VLAN 100 |
| 4 | Bridge | Forwards to the physical NIC |
| 5 | Physical host | Replies to pod A's MAC; the frame takes the same path back and the VLAN tag is removed at the localnet port |

The physical host sees pod A's own MAC and IP. Connections can be opened in either direction.

---

## Flow 2: pods on different nodes

Pod A on `node1` to pod B `192.168.1.71` on `node2`. In node1's zone the switch has no port for
pod B, so this is the same as Flow 1: the frame leaves through the localnet port and the physical
network switches it to node2, where it enters through node2's bridge and localnet port and is
delivered to pod B's port. No Geneve tunnel is used, so both nodes need a bridge mapping to the
same physical segment.

## Flow 3: pods on the same node

Both pods have ports on the node's copy of the switch, and the frame is switched inside `br-int`
without touching the physical network.

---

## Network policy

`NetworkPolicy` does not apply to secondary networks. `MultiNetworkPolicy` does, when
`--enable-multi-networkpolicy` is set and the network has `subnets`; it also filters traffic
arriving from the physical network. See
[Multi-network policies](../../features/multiple-networks/multi-network-policies.md).

Port security restricts each pod port to its assigned MAC (and IPs, when OVN-Kubernetes assigns
them). It can be turned off for networks without IPAM, see
[MAC Security](../../features/user-defined-networks/user-defined-networks.md#mac-security).

---

## Inspecting

```bash
# Localnet port (NB database of the node, nb-ovsdb container of its ovnkube-node pod)
ovn-nbctl --columns=name,type,options,tag_request,addresses \
  list Logical_Switch_Port cluster_udn_provider.net_ovn_localnet_port

# Pod ports on this node
ovn-nbctl lsp-list cluster_udn_provider.net_ovn_localnet_switch

# Bridge mapping, on the node
ovs-vsctl get Open_vSwitch . external_ids:ovn-bridge-mappings

# Tagged traffic on the uplink of the mapped bridge
tcpdump -i <physical-nic> -e -n vlan 100
```

---

## Troubleshooting

**Pod stays in `ContainerCreating` with `failed bridge mapping validation`.** The CNI refuses to
attach a pod to a localnet network when the node has no entry for the physical network name in
`ovn-bridge-mappings` (`checkBridgeMapping` in `go-controller/pkg/cni/cni.go`). Add the mapping on
that node, or keep the pods off nodes that are not connected to the physical network.

**Pods on the same node reach each other, nothing else answers.** The mapping exists but the bridge
has no uplink into the right segment, or the VLAN does not match what the physical switch port
carries. Capture on the uplink and check for tagged frames.

**Address conflicts.** OVN-Kubernetes only knows the addresses it assigned. Exclude ranges used by
other hosts or by a DHCP server with `excludeSubnets`, or disable OVN-Kubernetes IPAM.

**Intermittent drops of large packets.** The pod interface MTU comes from the network's `mtu`
(1500 by default for Localnet) and must not exceed the MTU of the physical network.

---

## See also

- [UDN Traffic Flow](./udn-traffic.md)
- [Layer2 UDN Traffic Flow](./udn-layer2-traffic.md)
- [Layer3 UDN Traffic Flow](./udn-layer3-traffic.md)
- [ClusterUserDefinedNetwork API](../../api-reference/crds/clusteruserdefinednetwork.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
