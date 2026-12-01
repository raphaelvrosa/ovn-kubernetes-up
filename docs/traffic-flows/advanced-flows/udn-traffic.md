# User Defined Network Traffic Flow

This page describes what a User Defined Network (UDN) looks like in OVN and on the node, and how
the per-topology pages fit together:

- [Layer3 UDN traffic](./udn-layer3-traffic.md): one switch per node behind a cluster router
- [Layer2 UDN traffic](./udn-layer2-traffic.md): one switch for the whole network
- [Localnet UDN traffic](./udn-localnet-traffic.md): one switch bridged to a physical network

The user-facing behaviour is documented in
[User Defined Networks](../../features/user-defined-networks/user-defined-networks.md), which is the
reference for anything not covered here.

---

## Roles

A UDN is created with a `UserDefinedNetwork` (namespace-scoped) or a `ClusterUserDefinedNetwork`
(cluster-scoped, selects namespaces). Its role decides which traffic it carries:

| | Primary | Secondary |
|---|---------|-----------|
| Attached to | Every pod created in the namespace | Pods that list it in `k8s.v1.cni.cncf.io/networks` |
| Pod interface | `ovn-udn1`, carries the default route | `net1`, `net2`, ... (named by multus) |
| Topologies | Layer3, Layer2 | Layer3, Layer2, Localnet |
| Egress to outside the cluster | Yes, through a per-node gateway router | No (Localnet reaches the physical network directly) |
| Services, NetworkPolicy, EgressIP | Yes | No. MultiNetworkPolicy applies instead |

A namespace can only host a primary UDN if it carries the label
`k8s.ovn.org/primary-user-defined-network` from the moment it is created. The role is immutable.
Localnet is only available through `ClusterUserDefinedNetwork`.

A pod on a primary UDN keeps `eth0` on the cluster default network, but only for kubelet health
checks: its default network attachment has role `infrastructure-locked` and ACLs drop everything
else. See
[KubeletHealthChecks for UDN pods](../../features/user-defined-networks/user-defined-networks.md#kubelethealthchecks-for-udn-pods).

**Example** (used throughout this page):

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: 172.16.0.0/16
    mtu: 1400
```

Field reference: [UserDefinedNetwork](../../api-reference/crds/userdefinednetwork.md),
[ClusterUserDefinedNetwork](../../api-reference/crds/clusteruserdefinednetwork.md).

---

## How OVN objects are named

The cluster manager turns each UDN into NetworkAttachmentDefinitions, and every
`ovnkube-controller` builds the OVN topology for the network in its own zone. Objects are found by
the network name, not by the UDN name:

| Source | Network name | Function |
|--------|--------------|----------|
| `UserDefinedNetwork` `<namespace>/<name>` | `<namespace>_<name>` | `GenerateUDNNetworkName` |
| `ClusterUserDefinedNetwork` `<name>` | `cluster_udn_<name>` | `GenerateCUDNNetworkName` |

Every OVN object of the network is prefixed with the network name in which `-` and `/` are replaced
by `.`, followed by `_` (`GetUserDefinedNetworkPrefix` in `go-controller/pkg/util/multi_network.go`).
For the example, the network name is `tenant-a_tenant-a-network` and the prefix is
`tenant.a_tenant.a.network_`.

| Object | Name | Present in |
|--------|------|-----------|
| Node switch | `<prefix><node>` | Layer3 |
| Network switch | `<prefix>ovn_layer2_switch` | Layer2 |
| Network switch | `<prefix>ovn_localnet_switch` | Localnet |
| Localnet port | `<prefix>ovn_localnet_port` | Localnet |
| Cluster router | `<prefix>ovn_cluster_router` | Layer3 |
| Transit router | `<prefix>transit_router` | Layer2, primary only |
| Transit switch | `<prefix>transit_switch` | Layer3 |
| Join switch | `<prefix>join` | Layer3, primary only |
| Gateway router | `GR_<prefix><node>` | Primary only |
| External switch | `ext_<prefix><node>` | Primary only |
| Pod port | `<nad prefix><pod namespace>_<pod name>` | All |

The pod port uses the NAD key `<nad namespace>/<nad name>` for its prefix instead of the network
name, so for the example it is `tenant.a.tenant.a.network_tenant-a_pod-a`
(`GetUserDefinedNetworkLogicalPortName`).

Switches and routers of a UDN carry these external IDs (`GenerateExternalIDsForSwitchOrRouter`):

| Key | Value |
|-----|-------|
| `k8s.ovn.org/network` | Network name |
| `k8s.ovn.org/role` | `primary` or `secondary` |
| `k8s.ovn.org/topology` | `layer3`, `layer2` or `localnet` |

Pod ports carry `pod=true`, `namespace=<pod namespace>`, `k8s.ovn.org/network`, `k8s.ovn.org/nad`
(the NAD key) and `k8s.ovn.org/topology`.

---

## Pod interfaces

For a pod in a namespace with a primary UDN, the CNI server sets up `eth0` on the default network
first and then adds a second interface named `ovn-udn1` for the primary UDN (`primaryUDNIfName` in
`go-controller/pkg/cni/cniserver.go`). Secondary attachments are separate CNI ADD calls made by
multus, with the interface names multus chooses (`net1` by default).

```bash
kubectl exec -n tenant-a pod-a -- ip addr
# eth0      10.244.1.10/24   default network, kubelet health checks only
# ovn-udn1  172.16.1.5/24    primary UDN, node subnet of the pod's node

kubectl exec -n tenant-a pod-a -- ip route
# default via 172.16.1.1 dev ovn-udn1
# 172.16.0.0/16 via 172.16.1.1 dev ovn-udn1     # UDN cluster subnet
# 10.96.0.0/16 via 172.16.1.1 dev ovn-udn1      # service CIDR
# 100.65.0.0/16 via 172.16.1.1 dev ovn-udn1     # UDN join subnet
# 10.244.0.0/16 via 10.244.1.1 dev eth0         # default network cluster subnet
```

The addresses are examples. `kubectl get pod -o wide` and `pod.status.podIPs` show the default
network IP; the UDN addresses are in the `k8s.ovn.org/pod-networks` and
`k8s.v1.cni.cncf.io/network-status` annotations.

Each interface is a veth pair whose host end is a port on `br-int`. The OVS `Interface` of a UDN
attachment has `external_ids:iface-id` equal to the pod port name, plus `k8s.ovn.org/network` and
`k8s.ovn.org/nad`:

```bash
ovs-vsctl --columns=name,external_ids find Interface \
  external_ids:iface-id=tenant.a.tenant.a.network_tenant-a_pod-a
```

---

## Traffic paths

| Traffic | Layer3 | Layer2 | Localnet |
|---------|--------|--------|----------|
| Same node | Node switch | Network switch | Network switch |
| Other node | Cluster router, transit switch, Geneve | Network switch, Geneve | Physical network |
| Outside the cluster | Primary only: join switch, gateway router | Primary only: transit router, gateway router | Physical network, no NAT |

The packet walks are on the topology pages.

### Egress from a primary UDN

Each node has a gateway router per primary UDN, attached through its own patch port to the same
external bridge as the default network (or to the bridge of an
[Uplink](../../features/user-defined-networks/uplinks.md)). Because two UDNs may use the same pod
subnet, pod traffic is not sent to the host with its own source address:

- Every network gets two masquerade IPs derived from its network ID, taken from the masquerade
  subnet (`AllocateV4MasqueradeIPs` in `go-controller/pkg/generator/udn/masquerade_ips.go`). With
  the default `169.254.0.0/17`, network ID 1 gets `169.254.0.11` for the gateway router and
  `169.254.0.12` for the management port.
- **Shared gateway mode**: the gateway router SNATs pod traffic to the gateway router masquerade IP.
  A flow on the external bridge then SNATs that masquerade IP to the node IP in conntrack and
  sends the packet out of the physical port.
- **Local gateway mode**: pod traffic leaves OVN through the network's management port. The
  cluster router (Layer3) or transit router (Layer2) SNATs it to the management port masquerade
  IP, and the host masquerades it in the `ovn-kube-udn-masq` chain of the nftables table
  `inet ovn-kubernetes`.

Networks advertised with BGP, and networks using the no-overlay or EVPN transports, change these
SNAT rules; see [BGP integration](../../features/bgp-integration/route-advertisements.md).

### Node plumbing of a primary UDN

`ovnkube-node` creates the following for each primary UDN (`UserDefinedNetworkGateway` in
`go-controller/pkg/node/gateway_udn.go`). Secondary networks get none of it.

| Item | Name |
|------|------|
| Management port | `ovn-k8s-mp<network ID>` |
| VRF | The CUDN name when it fits in an interface name, otherwise `mp<network ID>-udn-vrf` |
| VRF routes | In the table of the VRF; the management port is enslaved to the VRF |
| IP rules | Steer traffic for the network into the VRF table |
| OpenFlow | Per-network flows on the external bridge, keyed by the network's patch port |

---

## Isolation

- **Between UDNs**: each network has its own switches and routers, and no router connects two
  networks. Pod subnets may overlap. To route between primary UDNs, use a
  [ClusterNetworkConnect](network-connect.md).
- **Primary UDN and default network**: the UDN topology has no route to the default network, and
  ACLs on the pod's default network port drop everything except kubelet probes (and ports opened
  with the `k8s.ovn.org/open-default-ports` annotation). nftables rules in the `udn-isolation`
  chain stop host processes other than kubelet from reaching the pod's default network IP.
- **Services**: a ClusterIP is only reachable from the network of the namespace the Service is in.
  NodePorts, LoadBalancer IPs and external IPs are reachable across networks.

---

## Inspecting a UDN

`ovn-nbctl` runs in the `nb-ovsdb` container of the `ovnkube-node` pod of the node being inspected;
each zone only holds its own node's part of the topology.

```bash
POD=$(kubectl get pod -n ovn-kubernetes -l name=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)

# Switches and routers of the network
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl --columns=name,external_ids \
  find Logical_Switch external_ids:k8s.ovn.org/network=tenant-a_tenant-a-network
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl --columns=name,external_ids \
  find Logical_Router external_ids:k8s.ovn.org/network=tenant-a_tenant-a-network

# Pod port
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl \
  list Logical_Switch_Port tenant.a.tenant.a.network_tenant-a_pod-a

# NAT on the node's gateway router of the network
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl \
  lr-nat-list GR_tenant.a_tenant.a.network_<node>
```

```bash
# UDN and the NAD created from it
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o yaml
kubectl get net-attach-def -n tenant-a

# UDN addresses of a pod
kubectl get pod -n tenant-a pod-a \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'
```

---

## Troubleshooting

**Pod has no `ovn-udn1`.** The namespace was created without the
`k8s.ovn.org/primary-user-defined-network` label, or the pod was created before the UDN was ready.
Check the UDN status conditions and the pod events, then the CNI server log, which is part of
`ovnkube-controller`:

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep <pod-name>
```

**Pod cannot reach another pod of the same UDN.** Use the peer's UDN address, not the address in
`pod.status.podIPs`. Check that both pod ports exist on the network's switch in the zone of each
node.

**Pod on a primary UDN cannot reach outside the cluster.** Check that the gateway router
`GR_<prefix><node>` exists and has a SNAT to the network's masquerade IP, and that the management
port `ovn-k8s-mp<network ID>` and the VRF exist on the node.

---

## See also

- [Layer3 UDN Network Controller](../../controllers/ovn-controller/udn-layer3-network-controller.md)
- [Layer2 UDN Network Controller](../../controllers/ovn-controller/udn-layer2-network-controller.md)
- [Localnet UDN Network Controller](../../controllers/ovn-controller/udn-localnet-network-controller.md)
- [UDN Enabled Services Controller](../../controllers/ovn-controller/udnenabledsvc-controller.md)
- [Network Connect](network-connect.md)
- [Multi-homing](../../features/multiple-networks/multi-homing.md) for secondary networks defined with NADs

<!-- code-validated: d1130b92a 2026-12-02 -->
