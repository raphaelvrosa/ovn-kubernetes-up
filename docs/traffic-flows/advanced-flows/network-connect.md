# Network Connect - Traffic Between Connected UDNs

## Overview

Primary User Defined Networks (UDNs and CUDNs) are isolated from each other:
each network has its own logical switches and its own router, and nothing
routes between them. A `ClusterNetworkConnect` (CNC) removes that isolation
for a chosen set of networks.

The model is a hub, not a set of pairwise links:

- One CNC selects **N networks** with `spec.networkSelectors`. All selected
  networks become reachable from each other. No extra objects are needed for
  a full mesh.
- For each CNC, OVN-Kubernetes creates one **connect router**. Every selected
  network's router is attached to it with a point-to-point link.
- Routing **policies** on each network's router steer traffic for the other
  selected networks to the connect router. **Static routes** on the connect
  router deliver it to the destination network.
- Connectivity is not transitive across CNCs. If one CNC selects networks A
  and B and another selects B and C, A and C are not connected: policies are
  only created between networks listed in the same CNC.

This page follows a packet across that topology. For the API, the controllers
and the feature guide, see:

- [ClusterNetworkConnect API reference](../../api-reference/crds/clusternetworkconnect.md)
- [Cluster manager network connect controller](../../controllers/cluster-manager/networkconnect-cluster.md)
- [Zone network connect controller](../../controllers/ovn-controller/networkconnect-controller.md)
- [Cluster Network Connect feature guide](../../features/user-defined-networks/cluster-network-connect.md)

### Prerequisites and limits

- The feature is enabled with the `enable-network-connect` flag and requires
  network segmentation (`IsNetworkConnectEnabled` in
  `go-controller/pkg/util/multi_network.go`).
- Only primary networks are connected. Networks with the no-overlay or EVPN
  transport are rejected by the cluster manager.
- Selected networks must not have overlapping subnets, and must not mix
  IPv4-only with IPv6-only networks.
- The zone controller assumes one node per zone (the local node is the node
  whose name equals the zone name).

## The API in One Example

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenants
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
          - tenant-c
  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24
  connectivity:
  - PodNetwork
  - ServiceNetwork
```

- `networkSelectors` selects primary UDNs by namespace
  (`PrimaryUserDefinedNetworks`) or CUDNs by label
  (`ClusterUserDefinedNetworks`). The three namespaces above give a full mesh
  between three networks with a single object.
- `connectSubnets` is the address pool for the links between the connect
  router and the network routers. It is immutable and must not overlap the
  pod, join, transit, service or masquerade subnets, nor the `connectSubnets`
  of another CNC selecting the same network.
- `connectivity` lists `PodNetwork` and/or `ServiceNetwork`.

A CUDN selector uses labels on the CUDN instead of namespaces:

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: shared-services
spec:
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          connect-group: shared-services
  connectSubnets:
  - cidr: 192.169.0.0/16
    networkPrefix: 24
  connectivity:
  - ServiceNetwork
```

## What Gets Created

### Cluster manager: annotations on the CNC

The cluster manager (`syncClusterNetworkConnect` in
`go-controller/pkg/clustermanager/networkconnect/cluster_network_connect.go`)
discovers the selected networks, validates them, and writes two annotations
on the CNC. It creates no OVN objects.

| Annotation | Content |
|------------|---------|
| `k8s.ovn.org/connect-router-tunnel-key` | Tunnel key for the connect router. Allocated once per CNC. |
| `k8s.ovn.org/network-connect-subnet` | JSON map from network owner key to the subnet allocated to that network out of `connectSubnets`. |

The owner key is `layer3_<network-id>` or `layer2_<network-id>`, where the
network ID is the value of `k8s.ovn.org/network-id` on the network's NAD.

- A Layer3 network gets a whole `networkPrefix`-sized block, because it needs
  one link per node.
- A Layer2 network gets a single /31 (IPv4) or /127 (IPv6), carved from a
  `networkPrefix`-sized block shared with other Layer2 networks.

Example annotation value (illustrative addresses, for one Layer3 and one
Layer2 network):

```json
{"layer3_3":{"ipv4":"192.168.0.0/24"},"layer2_4":{"ipv4":"192.168.1.0/31"}}
```

The cluster manager also sets the `Accepted` condition in `status.conditions`:
reason `ResourceAllocationSucceeded` with status `True`, or
`ResourceAllocationFailed` with status `False` and the error as the message.

### Zone controller: OVN objects in each zone

Each zone's network connect controller (`syncCNC` and `syncNetworkConnections`
in `go-controller/pkg/ovn/controller/networkconnect/`) reads the annotations
and programs its own northbound database. It waits until the tunnel key
annotation is present.

Names below use these placeholders:

- `<cnc>`: the CNC name.
- `<network>`: the network name. For a UDN this is `<namespace>_<udn-name>`;
  for a CUDN it is `cluster_udn_<cudn-name>`.
- `<net-prefix>`: `<network>` with `-` and `/` replaced by `.`, followed by
  `_`. This prefix scopes the network's own switches and routers.
- `<node>`: a node name.

| Object | Name | Notes |
|--------|------|-------|
| Connect router | `connect_router_<cnc>` | `options:requested-tnl-key` is the annotated tunnel key, so the router has the same key in every zone. |
| Connect router port, Layer3 | `crtor-<cnc>_<network>_<node>` | One per node where the network is active. |
| Connect router port, Layer2 | `crtor-<cnc>_<network>` | One per network. |
| Network router port, Layer3 | `rtocr-<network>_<node>_<cnc>` | On `<net-prefix>ovn_cluster_router`. Local node only. |
| Network router port, Layer2 | `rtocr-<network>_<cnc>` | On `<net-prefix>transit_router`. |
| Routing policy | priority `9001`, action `reroute` | On the network's router, one per destination network and IP family. |
| Static route | one per destination prefix | On the connect router. |
| Load balancer group | `cnc_svc_<cnc>` | Only with `ServiceNetwork`. |
| ACLs and address set | priorities `500`, `475`, `450` | Only with `ServiceNetwork` and without `PodNetwork`. |

Ports, policies and routes are programmed for every connected network
regardless of the `connectivity` list. `connectivity` controls the load
balancer group and the ACLs described under
[Service Connectivity](#service-connectivity).

**Link addressing.** Each link is a /31 (or /127). The connect router side
takes the first address and the network router side takes the second
(`GetP2PAddresses`).

- Layer3: the pair for a node is pair number `<node-id>` inside the network's
  block, where the node ID is the node's `k8s.ovn.org/node-id` annotation.
  For example, with an example block of `192.168.0.0/24` and node ID 2, the
  link is `192.168.0.4/31`: `.4` on the connect router, `.5` on the network
  router.
- Layer2: the pair is the allocated /31 itself.

Each connect router port also gets a `requested-tnl-key` computed from the
allocated subnet and node ID (`GetTunnelKey`), so every zone derives the same
value without coordination.

**Local and remote nodes (Layer3).** A zone only owns its own node's part of
a Layer3 network, so the port pair is asymmetric:

- For the **local node**, both `crtor-...` and `rtocr-...` are created and
  set as each other's `peer`.
- For a **remote node**, only the `crtor-...` port is created, without a
  peer, with `options:requested-chassis` set to that node's chassis ID (the
  `k8s.ovn.org/node-chassis-id` annotation). This makes it a remote port in
  the southbound database, which is what carries traffic to the other zone.

**Layer2.** The network's transit router and switch are distributed, so a
single peered port pair is created in each zone where the network is active.
No remote ports are used for Layer2.

**External IDs.** All of these objects are owned by controller
`ovnkube-network-connect-controller`:

| Object | `external_ids` |
|--------|----------------|
| Connect router | `k8s.ovn.org/name=<cnc>`, `k8s.ovn.org/owner-controller`, `k8s.ovn.org/owner-type=ClusterNetworkConnect` |
| Router ports | the above plus `network-id`, `node-id` (`0` for Layer2), `router-name` |
| Routing policies | the above plus `source-network-id`, `destination-network-id`, `ip-family` (`v4` or `v6`), `router-name` |
| Static routes | the above plus `network-id`, `node-id` (`0` for Layer2), `ip-family` |
| ACLs | the above plus `type` (`pass-service`, `drop-pod`, `pass-same-network-<network-id>`) |

### Topology

Two Layer3 networks `<A>` and `<B>` connected by one CNC, as seen from the
zone of `<node1>`. `<node2>` is in another zone.

```mermaid
graph TB
    podA["Pod A (ovn-udn1)"] --- swA["switch <A-prefix><node1>"]
    swA ---|"rtos-<A-prefix><node1>"| lrA["<A-prefix>ovn_cluster_router"]
    lrA ---|"rtocr-<A>_<node1>_<cnc> / crtor-<cnc>_<A>_<node1>"| cr["connect_router_<cnc>"]
    cr ---|"crtor-<cnc>_<B>_<node1> / rtocr-<B>_<node1>_<cnc>"| lrB["<B-prefix>ovn_cluster_router"]
    lrB ---|"rtos-<B-prefix><node1>"| swB["switch <B-prefix><node1>"]
    swB --- podB["Pod B (ovn-udn1)"]
    cr -.->|"crtor-<cnc>_<B>_<node2> (remote port, requested-chassis)"| n2["zone of <node2>"]
```

## Packet Walk: Same Node

Pod A is on network `<A>`, Pod B on network `<B>`, both Layer3, both on
`<node1>`. The CNC includes `PodNetwork`.

| Step | Where | What happens |
|------|-------|--------------|
| 1 | Pod A | Sends to Pod B's IP through its primary UDN interface `ovn-udn1`. Pod B is off-subnet, so the packet goes to the network's gateway. |
| 2 | Switch `<A-prefix><node1>` | Forwards to the router port. |
| 3 | `<A-prefix>ovn_cluster_router` | Policy at priority `9001` matches `inport == "rtos-<A-prefix><node1>" && ip4.dst == <B pod subnet>` and reroutes to the connect router's address on the A/`<node1>` link. |
| 4 | `rtocr-<A>_<node1>_<cnc>` to `crtor-<cnc>_<A>_<node1>` | The packet crosses the peered link into `connect_router_<cnc>`. |
| 5 | `connect_router_<cnc>` | Static route for `<node1>`'s host subnet of network B, next hop the network-router address on the B/`<node1>` link. |
| 6 | `crtor-<cnc>_<B>_<node1>` to `rtocr-<B>_<node1>_<cnc>` | The packet crosses into `<B-prefix>ovn_cluster_router`. |
| 7 | `<B-prefix>ovn_cluster_router` | Normal network B routing delivers to switch `<B-prefix><node1>`. |
| 8 | Pod B | Receives the packet on `ovn-udn1`. |

Notes:

- The CNC objects add no NAT. Policies and static routes only reroute, so Pod
  B sees Pod A's address.
- The reply takes the mirror path: B's policy matches
  `inport == "rtos-<B-prefix><node1>"` with A's pod subnet as destination,
  and the connect router has a route for `<node1>`'s host subnet of A.
- The policy match on `inport` restricts steering to traffic coming from the
  local node's pods of the source network.

**Layer2 networks.** The same walk applies with these substitutions:

- The network router is `<net-prefix>transit_router` and the switch is
  `<net-prefix>ovn_layer2_switch`.
- The policy `inport` is `trtos-<net-prefix>ovn_layer2_switch`.
- The connect router has one route for the network's whole pod subnet rather
  than one per node.

## Packet Walk: Across Nodes

Pod A is on `<node1>`, Pod B on `<node2>`, each node being its own zone.

**Layer3 destination.** Steps 1 to 4 are the same as above; all of them
happen in `<node1>`'s zone.

| Step | Where | What happens |
|------|-------|--------------|
| 5 | `connect_router_<cnc>` in `<node1>`'s zone | Static route for **`<node2>`'s** host subnet of network B, next hop the network-router address on the B/`<node2>` link. |
| 6 | `crtor-<cnc>_<B>_<node2>` in `<node1>`'s zone | This is the remote port bound to `<node2>`'s chassis. The packet leaves `<node1>` over the overlay tunnel. |
| 7 | `connect_router_<cnc>` in `<node2>`'s zone | The same port exists here as a local port peered with `rtocr-<B>_<node2>_<cnc>`. The packet crosses into `<B-prefix>ovn_cluster_router`. |
| 8 | Switch `<B-prefix><node2>`, Pod B | Normal network B delivery. |

The connect router is what makes this work across zones: it has the same
datapath tunnel key everywhere (from the CNC annotation), and each port has
the same deterministic tunnel key in every zone. This is why the connect
router needs a route for every node's host subnet, and why node changes
trigger a resync in every zone.

The reply is routed independently in `<node2>`'s zone: B's policy there
reroutes to the connect router, which has a route for `<node1>`'s host subnet
of A through the remote port `crtor-<cnc>_<A>_<node1>`.

**Layer2 destination.** No remote connect router port is involved. The
connect router in the source zone has one route for B's whole pod subnet
through `crtor-<cnc>_<B>`, which is peered with `rtocr-<B>_<cnc>` on the
local instance of `<B-prefix>transit_router`. From there the packet is
handled by network B's own Layer2 datapath, which reaches the remote pod as
described in [UDN Layer2 traffic](udn-layer2-traffic.md).

For this reason the source zone must have network B active locally for a
Layer2 destination: with dynamic UDN allocation, a Layer2 network that is not
active on the local node has its ports and route removed in that zone.

## Service Connectivity

`ServiceNetwork` makes ClusterIP services of each connected network reachable
from the other connected networks. NodePort and LoadBalancer services are
outside the scope of this setting.

What is programmed (`ensureLoadBalancerGroupOps`):

- A load balancer group `cnc_svc_<cnc>` is created.
- Each connected network's ClusterIP load balancers are added to it. These
  are the load balancers with `k8s.ovn.org/kind=Service`, the network's name
  in `k8s.ovn.org/network`, and a name ending in `_cluster`.
- The group is attached to each connected network's switch in zones where the
  network is active locally (the node switch for Layer3, the Layer2 switch
  for Layer2).

Packet walk for Pod A calling a ClusterIP of a service in network B:

1. Pod A sends to the ClusterIP.
2. On Pod A's own switch, the load balancer from `cnc_svc_<cnc>` translates
   the destination to one of B's backend pod IPs.
3. The packet now has a destination in B's pod subnet and follows the pod
   path above: policy on A's router, connect router, B's router, backend pod.

### Service-only connectivity

With `ServiceNetwork` but without `PodNetwork`, the routing is still in place
(service traffic needs it after translation), so direct pod-to-pod traffic is
blocked with ACLs on each connected network's switch. All three are
`from-lport` ACLs in tier `0`:

| Priority | `type` | Action | Match |
|----------|--------|--------|-------|
| `500` | `pass-service` | `pass` | Destination in any cluster service CIDR. |
| `475` | `pass-same-network-<network-id>` | `pass` | Destination in the switch's own network pod subnets. |
| `450` | `drop-pod` | `drop` | Destination in the address set holding all connected networks' pod subnets, and `ct.new`. |

The `ct.new` term limits the drop to new connections, so packets already
translated by the service load balancer are not dropped once their
destination has become a backend pod IP.

The ACLs for a network are written in the same transaction as its ports,
policies and routes, so a network is not briefly open to pod traffic when it
is first connected.

## Lifecycle Events

| Event | Cluster manager | Zone controller |
|-------|-----------------|-----------------|
| CNC created | Allocates the tunnel key and per-network subnets, writes both annotations, sets `Accepted`. | Creates `connect_router_<cnc>`, then ports, policies, routes (and the load balancer group and ACLs if applicable), one transaction per network. |
| Network starts matching | Allocates a subnet and updates the subnet annotation. | Adds the new network's objects, and adds policies towards it on the routers of the networks already connected. |
| Network stops matching or is deleted | Releases its subnet and updates the annotation. | Deletes that network's ports, its static routes, every policy with it as source or destination, its load balancers from the group, and its ACLs. |
| `connectivity` changed | No allocation change. | Adds or removes the load balancer group and the service-only ACLs. |
| Node added | Nothing. | All CNCs are requeued. New remote port and host-subnet route in every other zone; full local pair in the node's own zone. |
| Node deleted | Nothing. | Ports and routes whose `node-id` no longer matches any node are deleted from the connect router. |
| Network becomes active or inactive on a node (dynamic UDN) | Nothing. | That node's ports and routes for the network are created or deleted. |
| Service created, or its protocol set changed | Nothing. | CNCs with `ServiceNetwork` that connect the service's network are requeued so the new load balancer joins the group. |
| CNC deleted | Releases the tunnel key. | Removes the load balancer group, ACLs and address set, the ports and policies on network routers, then the connect router. |
| Zone controller restart | Nothing. | `repairStaleCNCs` removes OVN objects of CNCs that no longer exist before workers start. |

Service deletion needs no handling: the group holds weak references, so the
database drops a deleted load balancer from it.

## Verification

Replace `<ovnkube-node-pod>` with the `ovnkube-node` pod of the node under
test. Each zone has its own databases, so check the zone of the source pod
first.

### CNC status and annotations

```bash
kubectl get clusternetworkconnect tenants \
  -o jsonpath='{.status.conditions[?(@.type=="Accepted")]}'

kubectl get clusternetworkconnect tenants \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/network-connect-subnet}'

kubectl get clusternetworkconnect tenants \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/connect-router-tunnel-key}'
```

The network IDs used in owner keys and external IDs come from the NAD:

```bash
kubectl get net-attach-def -n tenant-a \
  -o jsonpath='{.items[*].metadata.annotations.k8s\.ovn\.org/network-id}'
```

### Connect router, ports and routes

```bash
# The connect router and its ports
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl show connect_router_tenants

# Static routes: one per node host subnet (Layer3) or per pod subnet (Layer2)
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl lr-route-list connect_router_tenants

# Every router port owned by the CNC, on any router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=name,networks,peer,options,external_ids \
  find Logical_Router_Port 'external_ids:"k8s.ovn.org/name"=tenants'
```

Expect a `peer` on the local node's ports and `requested-chassis` in
`options` on other nodes' ports.

### Policies on the network routers

```bash
# Layer3 network
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl lr-policy-list <net-prefix>ovn_cluster_router

# Layer2 network
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl lr-policy-list <net-prefix>transit_router

# All policies of the CNC
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=priority,match,action,nexthops,external_ids \
  find Logical_Router_Policy 'external_ids:"k8s.ovn.org/name"=tenants'
```

Expect one `9001` policy per other connected network and IP family.

### Remote ports

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl --columns=logical_port,type,chassis,tunnel_key \
  find Port_Binding logical_port=crtor-tenants_<network>_<node>
```

### Services and ACLs

```bash
# Load balancer group and the switches that use it
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find Load_Balancer_Group name=cnc_svc_tenants

kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer_group find Logical_Switch

# Service-only ACLs
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=priority,direction,action,match,external_ids \
  find ACL 'external_ids:"k8s.ovn.org/owner-type"=ClusterNetworkConnect'
```

### Datapath test

```bash
# Pod B's address on its primary UDN is in its pod-networks annotation
kubectl get pod -n tenant-b pod-b \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

kubectl exec -n tenant-a pod-a -- ip route get <pod-b-ip>
kubectl exec -n tenant-a pod-a -- ping -c 3 <pod-b-ip>
```

`ip route get` should show the route leaving through `ovn-udn1`.

## Troubleshooting

### `Accepted` is `False`

The condition message carries the cluster manager's error. Messages produced
by validation include:

- `cluster subnets overlap with cluster network connect subnets`
- `selected networks overlap with cluster network connect subnets`
- `can not connect selected networks: selected networks have overlapping subnets`
- `IP family conflict: ...`
- `connectSubnets overlap detected between CNC <cnc> and CNC <other> ...`
- `network <network> has transport type <transport> that is not supported for networkConnect`
- `failed to allocate Layer3 subnet for network <network>` (the pool in
  `connectSubnets` is exhausted)

```bash
kubectl logs -n ovn-kubernetes deploy/ovnkube-control-plane \
  -c ovnkube-cluster-manager | grep "CNC tenants"
```

### Annotations present, no connect router

The zone controller logs at verbosity 4
`CNC <cnc> does not have tunnel key annotation yet, waiting for cluster manager`
until the annotation appears. If the annotation is there, look for errors
from the sync:

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller \
  | grep "CNC tenants"
```

A successful sync logs
`CNC <cnc>: executed <n> create operations for network <network>`.

### A network is missing from the connect router

- `network router <router> for network <network> does not exist yet`: the
  network's own topology is not created in this zone yet. The CNC is retried.
- The network is not in the subnet annotation: it is not selected. Check the
  selector, that the network is a primary network, and for CUDN selectors
  that the labels are on the CUDN.
- With dynamic UDN allocation the network is only wired on nodes where it is
  active. A Layer3 node without pods of that network has no port and no
  route for it.

### Same node works, cross node does not

- In the source zone, check that the route for the destination node's host
  subnet exists on `connect_router_<cnc>`. It is created only once the
  destination node has its host subnet for that network.
- Check the remote port for the destination node. It needs the destination
  node's `k8s.ovn.org/node-id` and `k8s.ovn.org/node-chassis-id` annotations.
- In the destination zone, check that the port pair for its own node is
  peered and that the policies for the reply direction exist.

### Service reachable, pod IP not (or the reverse)

- Pod IPs blocked while services work is the expected result of
  `connectivity: [ServiceNetwork]` alone. Look for the `drop-pod` ACL.
- ClusterIP not reachable: check that `ServiceNetwork` is listed, that
  `cnc_svc_<cnc>` contains the service's load balancers and that it is
  attached to the **client's** switch. The controller reports
  `found <n> ClusterIP LBs but expected <m>` and retries while the services
  controller is still creating them.

### NetworkPolicy

The CNC objects do not change NetworkPolicy evaluation. A policy in the
destination namespace that does not allow the source network's pod subnet
still drops the traffic at the destination pod.

## References

- [ClusterNetworkConnect API reference](../../api-reference/crds/clusternetworkconnect.md)
- [Cluster manager network connect controller](../../controllers/cluster-manager/networkconnect-cluster.md)
- [Zone network connect controller](../../controllers/ovn-controller/networkconnect-controller.md)
- [Cluster Network Connect feature guide](../../features/user-defined-networks/cluster-network-connect.md)
- [OKEP-5224: Connecting UserDefinedNetworks](../../okeps/okep-5224-connecting-udns/okep-5224-connecting-udns.md)
- [UDN traffic flows](udn-traffic.md), [Layer3](udn-layer3-traffic.md), [Layer2](udn-layer2-traffic.md)
- Source: `go-controller/pkg/ovn/controller/networkconnect/topology.go`,
  `go-controller/pkg/ovn/controller/networkconnect/controller.go`,
  `go-controller/pkg/ovn/controller/networkconnect/repair.go`,
  `go-controller/pkg/util/network_connect.go`
- End-to-end tests: `test/e2e/cluster_network_connect.go`

<!-- code-validated: d1130b92a 2026-12-02 -->
