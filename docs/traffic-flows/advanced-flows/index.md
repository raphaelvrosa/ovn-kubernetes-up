# Advanced Traffic Flows

The pages in this section follow traffic through features that go beyond the cluster default
network: cluster-scoped policy, User Defined Networks, connections between them, and BGP. All of
them describe the interconnect architecture, where every node runs its own OVN zone and
`ovnkube-controller` (in the `ovnkube-node` pod) programs the NB database of that zone.

| Page | Follows |
|------|---------|
| [AdminNetworkPolicy](adminnetworkpolicy.md) | How ANP and BANP rules become OVN ACLs and where they sit in the path of a packet |
| [User Defined Networks](udn-traffic.md) | Roles, pod interfaces, OVN object naming, egress and node plumbing of a UDN |
| [Layer3 UDN](udn-layer3-traffic.md) | Per-node switches behind a cluster router |
| [Layer2 UDN](udn-layer2-traffic.md) | One switch for the whole network, with a transit router for primary networks |
| [Localnet UDN](udn-localnet-traffic.md) | One switch bridged to a physical network |
| [Network Connect](network-connect.md) | Traffic between primary UDNs connected by a ClusterNetworkConnect |
| [BGP Route Advertisement](bgp-routes.md) | From a RouteAdvertisements object to routes on the provider network and back |

---

## AdminNetworkPolicy

`AdminNetworkPolicy` (ANP) and `BaselineAdminNetworkPolicy` (BANP) are cluster-scoped
(`policy.networking.k8s.io/v1alpha1`). Their rules become OVN ACLs on a port group of the subject
pods, in a different ACL tier than NetworkPolicy:

| Tier | Contents | ACL priority |
|------|----------|--------------|
| 1 | ANP rules | `30000 - spec.priority * 100 - <rule index>` |
| 2 | NetworkPolicy | |
| 3 | BANP rules | `1750 - <rule index>` |

OVN evaluates tier 1 first. An ANP `Allow` or `Deny` is final; `Pass` and no match continue with
NetworkPolicy, and traffic no NetworkPolicy decides on reaches the BANP. OVN-Kubernetes supports
ANP priorities 0-99, and the only BANP allowed is the one named `default`.

Details: [AdminNetworkPolicy traffic flow](adminnetworkpolicy.md),
[AdminNetworkPolicy Controller](../../controllers/ovn-controller/adminnetworkpolicy-controller.md),
[feature documentation](../../features/network-security-controls/admin-network-policy.md).

---

## User Defined Networks

A UDN gives the pods of one or more namespaces their own OVN topology, isolated from the default
network and from other UDNs.

- A **primary** UDN replaces the default network for all pod traffic. The pod gets `ovn-udn1` with
  the default route and keeps `eth0` on the default network for kubelet health checks only. Each
  node has a gateway router, a management port and a VRF for the network.
- A **secondary** UDN is an extra interface (`net1`, ...) for pods that ask for it. It has no
  gateway router and carries only traffic between pods of that network, except for Localnet, which
  reaches the physical network directly.

OVN objects of a UDN are named after the network name (`<namespace>_<name>` for a
UserDefinedNetwork, `cluster_udn_<name>` for a ClusterUserDefinedNetwork), not after the UDN
object; see [how OVN objects are named](udn-traffic.md#how-ovn-objects-are-named).

| Topology | Roles | OVN topology | Page |
|----------|-------|--------------|------|
| Layer3 | Primary, Secondary | Node switches, cluster router, transit switch | [Layer3 UDN](udn-layer3-traffic.md) |
| Layer2 | Primary, Secondary | One switch; transit router when primary | [Layer2 UDN](udn-layer2-traffic.md) |
| Localnet | Secondary | One switch with a localnet port | [Localnet UDN](udn-localnet-traffic.md) |

**Example**:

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
```

The namespace must have the `k8s.ovn.org/primary-user-defined-network` label from its creation.

Details: [UDN traffic flow](udn-traffic.md),
[feature documentation](../../features/user-defined-networks/user-defined-networks.md).

---

## Network Connect

Primary UDNs are isolated from each other. A `ClusterNetworkConnect` (CNC) connects the networks it
selects:

- One connect router per CNC (`connect_router_<cnc-name>`) with a port pair to each selected
  network's router
- Priority 9001 reroute policies on each network router steer traffic for the other connected
  networks to the connect router
- Static routes on the connect router send traffic to the destination network's router
- OVN objects carry the CNC name in the `k8s.ovn.org/name` external ID

**Example**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values:
          - tenant-a
          - tenant-b
  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24
  connectivity:
  - PodNetwork
```

```bash
# Connect router and its static routes to each network
ovn-nbctl lr-route-list connect_router_tenant-a-to-tenant-b

# Reroute policies on the network routers
ovn-nbctl find Logical_Router_Policy priority=9001
```

Details: [Network Connect traffic flow](network-connect.md),
[Network Connect Controller](../../controllers/ovn-controller/networkconnect-controller.md).

---

## BGP Route Advertisement

OVN-Kubernetes does not speak BGP itself. A `RouteAdvertisements` object selects networks (the
cluster default network and ClusterUserDefinedNetworks) and what to advertise for them:

| Advertisement | Prefixes |
|---------------|----------|
| `PodNetwork` | The pod subnets of the selected networks |
| `EgressIP` | The EgressIPs assigned to each node |

From it the cluster manager generates `ovnk-generated-*` `FRRConfiguration` objects, and FRR-k8s
runs the BGP sessions on the nodes. In the other direction, routes that FRR learns and installs in
the kernel are copied to the network's gateway router by the route import controller.
`ovnkube-controller` changes SNAT and isolation for advertised networks. Service LoadBalancer IPs
are not advertised by OVN-Kubernetes, and BGP session parameters such as timers come from the
user's `FRRConfiguration`, not from OVN-Kubernetes.

Details: [BGP route advertisement flow](bgp-routes.md),
[Route Advertisements](../../features/bgp-integration/route-advertisements.md),
[Route Import Controller](../../controllers/ovn-controller/routeimport-controller.md).

---

## See also

- [Pod Lifecycle Flows](../pod-lifecycle/index.md)
- [Service Load Balancing](../service-loadbalancing/index.md)
- [Egress Traffic Flows](../egress-traffic/index.md)
- [Architecture Overview](../../architecture/index.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
