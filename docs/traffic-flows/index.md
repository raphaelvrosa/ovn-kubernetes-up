# OVN-Kubernetes Traffic Flows

This section walks packets and control-plane events through OVN-Kubernetes
in the default interconnect deployment: every node is its own OVN zone with
a local NBDB, SBDB, `ovn-northd` and `ovn-controller`, and zones are joined
by a transit switch over Geneve.

The upstream design pages are the authoritative references and the pages in
this section link to them rather than repeat them:

- [Traffic Flows](../design/traffic-flows.md) – a diagram per flow
- [Topology](../design/topology.md) – the logical topology
- [Pod Creation Workflow](../design/pod-creation-workflow.md)
- [Gateway Modes](../design/gateway-modes.md)

---

## Traffic Flow Categories

### 1. Pod Lifecycle Flows

| Flow | Description | Documentation |
|------|-------------|---------------|
| **Pod Creation** | IP allocation and pod annotation → logical switch port → CNI ADD → port binding | [Pod Creation](pod-lifecycle/pod-creation.md) |
| **Network Attachment** | veth pair, pod netns configuration, OVS port, wait for `ovn-installed` | [Network Attachment](pod-lifecycle/network-attachment.md) |
| **IPAM** | Node subnet allocation, pod IP/MAC allocation, annotations | [IPAM Flow](pod-lifecycle/ipam-flow.md) |
| **Pod Deletion** | CNI DEL, logical switch port removal, IP release | [Pod Deletion](pod-lifecycle/pod-deletion.md) |

### 2. Pod Traffic Flows

| Flow | Description | Documentation |
|------|-------------|---------------|
| **Pod to Pod (Same Node)** | L2 delivery on the node switch | [Pod Traffic Flows](pod-traffic/index.md#1-pod-to-pod-same-node) |
| **Pod to Pod (Cross-Node)** | Node switch → `ovn_cluster_router` → `transit_switch` (Geneve) → remote zone | [Pod Traffic Flows](pod-traffic/index.md#2-pod-to-pod-cross-node) |
| **Pod to Host** | Router policy reroutes to the management port `ovn-k8s-mp0` | [Pod Traffic Flows](pod-traffic/index.md#3-pod-to-host) |
| **Pod to External** | Shared gateway: `join` → `GR_<node>` SNAT → gateway bridge. Local gateway: management port → host masquerade | [Pod Traffic Flows](pod-traffic/index.md#4-pod-to-external) |
| **Host to Pod** | Host → `ovn-k8s-mp0` (SNAT to management port IP) → node switch | [Pod Traffic Flows](pod-traffic/index.md#5-host-to-pod) |

### 3. Service & Load Balancing Flows

| Flow | Documentation |
|------|---------------|
| **Service Creation** | [Service Creation](service-loadbalancing/service-creation.md) |
| **EndpointSlice Sync** | [Endpoint Sync](service-loadbalancing/endpoint-sync.md) |
| **ClusterIP Traffic** | [ClusterIP Flow](service-loadbalancing/clusterip-flow.md) |
| **NodePort Traffic** | [NodePort Flow](service-loadbalancing/nodeport-flow.md) |
| **LoadBalancer Traffic** | [LoadBalancer Flow](service-loadbalancing/loadbalancer-flow.md) |

### 4. Egress Traffic Flows

| Flow | Documentation |
|------|---------------|
| **EgressIP Allocation** | [EgressIP Allocation](egress-traffic/egressip-allocation.md) |
| **EgressIP Traffic** | [EgressIP Traffic](egress-traffic/egressip-traffic.md) |
| **EgressFirewall** | [EgressFirewall](egress-traffic/egressfirewall.md) |
| **EgressService** | [EgressService](egress-traffic/egressservice.md) |
| **EgressQoS** | [EgressQoS](egress-traffic/egressqos.md) |

Overview: [Egress Traffic Flows](egress-traffic/index.md).

### 5. Policy and Advanced Flows

| Flow | Documentation |
|------|---------------|
| **AdminNetworkPolicy** | [AdminNetworkPolicy](advanced-flows/adminnetworkpolicy.md) |
| **User Defined Networks** | [UDN Traffic](advanced-flows/udn-traffic.md), [Layer2](advanced-flows/udn-layer2-traffic.md), [Layer3](advanced-flows/udn-layer3-traffic.md), [Localnet](advanced-flows/udn-localnet-traffic.md) |
| **Network Connect** | [Network Connect](advanced-flows/network-connect.md) |
| **BGP Route Advertisement** | [BGP Routes](advanced-flows/bgp-routes.md) |

Overview: [Advanced Flows](advanced-flows/index.md).

---

## OVN Topology Reference

Per zone (node), default network. Object names come from
`go-controller/pkg/types/const.go`.

```text
        gateway bridge (breth0 / br-ex) ── NIC
                    │
              ext_<node>            external switch
                    │
              GR_<node>             gateway router (north-south, SNAT/DNAT)
                    │
                  join              join switch
                    │
           ovn_cluster_router ───── transit_switch ── Geneve ── other zones
                    │
                 <node>             node switch
             ┌──────┼─────────┐
   <namespace>_<pod>   ...   k8s-<node>  (management port, host ovn-k8s-mp0)
```

| Object | Role |
|--------|------|
| `<node>` | Node switch: pod ports and the management port; service load balancers are attached here |
| `ovn_cluster_router` | Routes between the node switch, `join` and `transit_switch`; one instance per zone |
| `join` | Connects `ovn_cluster_router` to `GR_<node>` |
| `GR_<node>` | Gateway router for north-south traffic |
| `ext_<node>` | Connects `GR_<node>` to the gateway bridge |
| `transit_switch` | Connects the `ovn_cluster_router` instances of all zones |

See [Topology](../design/topology.md) for the full description.

---

## Reading the Flow Tables

Packet walks are written as step tables: `where` is the logical or host
component the packet is in, `src`/`dst` are the addresses at that point, and
the comment names the route, policy, NAT or load balancer that decides the
next hop. Addresses are examples.

## Inspecting OVN State

The databases are local to each node. Use the `ovnkube-node` pod on the node
of interest (`kubectl get pods -n ovn-kubernetes -o wide`):

```bash
# Northbound: logical topology, routes, policies, NAT, load balancers
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl show
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl lr-route-list ovn_cluster_router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl lr-policy-list ovn_cluster_router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl lr-nat-list GR_<node>
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl ls-lb-list <node>

# Southbound: port bindings, logical flows, ovn-trace
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- ovn-sbctl show

# OVS: bridges, ports, OpenFlow
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- ovs-vsctl show
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- ovs-ofctl dump-flows br-int

# Logs
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller
```

On the node itself: `ip addr show ovn-k8s-mp0`, `nft list table inet
ovn-kubernetes`, and `tcpdump` on the pod's host interface (named after the
first 15 characters of the sandbox ID), on `ovn-k8s-mp0`, or on the uplink
with `udp port 6081` for Geneve.

## See Also

- [Controller Documentation](../controllers/index.md)
- [OVN Northbound schema](https://www.ovn.org/support/dist-docs/ovn-nb.5.html)
- [OVN Southbound schema](https://www.ovn.org/support/dist-docs/ovn-sb.5.html)

<!-- code-validated: d1130b92a 2026-12-02 -->
