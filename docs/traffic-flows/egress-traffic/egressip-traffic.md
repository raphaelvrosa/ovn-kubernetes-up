# EgressIP Traffic Flow

> **Architecture Mode**: Interconnect (one zone per node)
> **Purpose**: Show how egress traffic of pods selected by an EgressIP is steered to the egress node and SNATed

User-facing behaviour and complete NBDB/host dumps are in [EgressIP](../../features/cluster-egress-controls/egress-ip.md). How an IP gets a node is covered in [EgressIP Allocation](egressip-allocation.md). This page describes the datapath for the cluster default network and maps it to the code in `go-controller/pkg/ovn/egressip.go` (`EgressIPController`) and `go-controller/pkg/node/controllers/egressip/`.

---

## Overview

For every pod selected by an EgressIP and every item in `status.items`, `EgressIPController.addPodEgressIPAssignment` programs two things, each in the zone where it applies:

| Where | What | Created by |
|-------|------|------------|
| Cluster router in the **pod's** zone | Reroute logical router policy, priority 100, `ip4.src == <pod IP>`, next hop towards the egress node | `createReroutePolicyOps` |
| Gateway router `GR_<egress node>` in the **egress node's** zone | SNAT `<pod IP>` to `<EgressIP>` | `createNATRuleOps` |

Which next hop and which SNAT mechanism are used depends on where the EgressIP is hosted on the egress node (`util.IsOVNNetwork`):

| EgressIP belongs to | Next hop of the reroute policy | SNAT done by |
|---------------------|--------------------------------|--------------|
| The node's primary (OVN) network | Egress node local: its gateway router's join IP. Egress node remote: its transit switch IP | OVN NAT on `GR_<egress node>` |
| A secondary host network (another host interface) | Egress node remote: its transit switch IP. On the egress node's own zone: the node's management port IP, with `pkt_mark=1009` | nftables on the egress node (`ovnkube-node`) |

The second case is only supported for the cluster default network.

---

## Cluster Router Policies

All on the network's cluster router (`ovn_cluster_router` for the default network). Priorities come from `go-controller/pkg/types/const.go`.

| Priority | Match | Action | Purpose |
|----------|-------|--------|---------|
| 102 (`DefaultNoRereoutePriority`) | `ip4.src == <cluster subnet> && ip4.dst == <cluster subnet>` | allow | Pod-to-pod traffic is not rerouted |
| 102 | `ip4.src == <cluster subnet> && ip4.dst == <join subnet>` | allow | Pod-to-join-subnet traffic is not rerouted |
| 102 | `pkt.mark == 42` | allow | Replies of served pods to connections they did not initiate (marked by the QoS rule below) |
| 102 | `(ip4.src == $<egressip-served-pods> \|\| ip4.src == $<egresssvc-served-pods>) && ip4.dst == $<node IPs>` | allow, `pkt_mark=1008` | Pod-to-node-IP traffic is not rerouted and is SNATed to the node IP |
| 100 (`EgressIPReroutePriority`) | `ip4.src == <pod IP>` | reroute, one next hop per assigned egress IP | Steer the pod's remaining traffic to the egress node(s) |

- The 102 policies are created once per network by `InitClusterEgressPolicies` and `ensureDefaultNoRerouteNodePolicies`.
- A QoS rule on the node switches (priority 103, `EgressIPRerouteQoSRulePriority`, direction `from-lport`, match `ip4.src == $<egressip-served-pods> && ct.trk && ct.rpl`, action `mark=42`) marks reply packets so they hit the `pkt.mark == 42` allow policy (`createDefaultReRouteQoSRuleOps`).
- `egressip-served-pods` (`EgressIPServedPodsAddrSetName`) holds the IPs of all local pods served by any EgressIP of the network.
- When an EgressIP has several assigned IPs, each one adds a next hop to the pod's priority 100 policy (`CreateOrAddNextHopsToLogicalRouterPolicyWithPredicateOps`) and OVN balances connections between them.
- The reroute policy is identified by `external_ids` `k8s.ovn.org/owner-type=EgressIP` and `k8s.ovn.org/name=<egressip-name>_<pod-namespace>/<pod-name>`.

On every node, `addEgressNode` also adds a `src-ip` static route for each cluster subnet on the local cluster router with the local gateway router's join IP as next hop (`CreateDefaultRouteToExternal`). This is what forwards traffic of remote pods, arriving over the transit switch, to the gateway router of the egress node.

---

## Packet Flow: EgressIP on the Primary Network

Example values: EgressIP `203.0.113.10` assigned to `node1`, external destination `198.51.100.10`.

### Pod on the egress node

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | Pod on node1 | 10.128.0.10 | 198.51.100.10 | |
| 2 | Node switch `node1` | 10.128.0.10 | 198.51.100.10 | To the cluster router |
| 3 | Cluster router | 10.128.0.10 | 198.51.100.10 | Priority 100 policy: reroute to the join IP of `GR_node1` |
| 4 | Join switch, `GR_node1` | 10.128.0.10 | 198.51.100.10 | |
| 5 | `GR_node1` SNAT | **203.0.113.10** | 198.51.100.10 | EgressIP NAT row |
| 6 | External switch, `breth0`, physical NIC | 203.0.113.10 | 198.51.100.10 | |

### Pod on another node

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | Pod on node2 | 10.128.1.10 | 198.51.100.10 | |
| 2 | Cluster router, node2 zone | 10.128.1.10 | 198.51.100.10 | Priority 100 policy: reroute to node1's transit switch IP |
| 3 | Transit switch (Geneve to node1) | 10.128.1.10 | 198.51.100.10 | |
| 4 | Cluster router, node1 zone | 10.128.1.10 | 198.51.100.10 | No policy for this pod here; the cluster-subnet `src-ip` route sends it to `GR_node1` |
| 5 | `GR_node1` SNAT | **203.0.113.10** | 198.51.100.10 | EgressIP NAT row |
| 6 | External switch, `breth0`, physical NIC | 203.0.113.10 | 198.51.100.10 | |

### Return traffic

The reply is addressed to the EgressIP. `GR_node1` answers ARP/ND for it (it is a NAT external IP of the router), reverses the SNAT from conntrack and routes the packet to the pod IP through the join switch and the cluster router, and over the transit switch if the pod is on another node.

The EgressIP NAT row (`buildSNATFromEgressIPStatus`):

| Column | Value |
|--------|-------|
| `type` | `snat` |
| `logical_ip` | pod IP |
| `external_ip` | EgressIP |
| `logical_port` | `k8s-<egress node>` |
| `external_ids` | `k8s.ovn.org/owner-type=EgressIP`, `k8s.ovn.org/name=<egressip-name>_<pod-namespace>/<pod-name>` |

The external switch port that faces the gateway router is configured with `nat-addresses=router` (`go-controller/pkg/ovn/gateway.go`), so OVN sends gratuitous ARPs for the NAT external IPs. That is how neighbours learn the new location when an EgressIP moves to another node.

This path is the same in shared and local gateway mode: primary-network EgressIP traffic always leaves through the gateway router, not through the host routing table.

---

## Packet Flow: EgressIP on a Secondary Host Interface

When the EgressIP belongs to the subnet of another host interface of the egress node, the traffic leaves OVN through the egress node's management port and the host does the rest. Implemented by the `ovnkube-node` EgressIP controller (`go-controller/pkg/node/controllers/egressip/`).

| Step | Where | Comment |
|------|-------|---------|
| 1 | Cluster router, pod's zone | Priority 100 policy: reroute to the egress node's transit switch IP (pod remote) or to its management port IP with `pkt_mark=1009` (pod local) |
| 2 | Cluster router, egress node zone | For remote pods a second priority 100 policy reroutes to the management port IP with `pkt_mark=1009` (`types.EgressIPSecondaryInterfaceMark`) |
| 3 | Host, `ovn-k8s-mp0` | `ip rule` priority 6000 `from <pod IP>` selects routing table `<interface index> + <routing table ID start>` (`util.CalculateRouteTableID`), which holds the routes of the egress interface |
| 4 | Host, nftables chain `egress-ip-snat` | `snat to ip saddr . meta oifname map @egress-ip-snat-v4`: `<pod IP> . <interface>` to `<EgressIP>` |
| 5 | Secondary interface | Leaves with the EgressIP, which the controller added as an address on that interface |

Supporting host configuration, all in table `inet ovn-kubernetes`:

- Chain `egress-ip-sec-filter` (postrouting): drops packets from the cluster subnets that still carry mark 1009, so traffic rerouted before the SNAT element exists does not leak with the pod IP.
- Chain `egress-ip-connmark` (prerouting, local gateway mode) saves and restores mark 1008 in conntrack, and an `ip rule` at priority 4999 sends `fwmark 1008` traffic to the main table, so pod-to-node-IP traffic bypasses the priority 6000 rules.

---

## User Defined Networks

For a pod on a primary user defined network no NAT row is created. Instead `createGWMarkPolicyOps` adds a policy on the network's gateway router on the egress node: priority 95 (`EgressIPSNATMarkPriority`), match `ip4.src == <pod IP> && pkt.mark == 0`, action allow with `pkt_mark=<mark>`. The mark is the value of the EgressIP's `k8s.ovn.org/egressip-mark` annotation, allocated by cluster-manager.

On the egress node, `ovnkube-node` (`BridgeEIPAddrManager` in `go-controller/pkg/node/egressip/gateway_egressip.go`, active when network segmentation is enabled) adds the EgressIP as an address on the external bridge, records it in the node annotation `k8s.ovn.org/bridge-egress-ips`, and the bridge gets a priority 105 OpenFlow flow per mark that SNATs matching packets to the EgressIP before sending them to the physical port.

---

## Failover

Cluster-manager probes egress nodes every 5 seconds (`egressIPReachabilityCheckInterval`); the probe timeout is `--egressip-reachability-total-timeout` (default 1 second, 0 disables the check). When a node becomes unreachable, not ready, or stops matching the egress node selector, its IPs are removed from `status.items` and reassigned if another node can host them (see [EgressIP Allocation](egressip-allocation.md)).

Each zone then reacts to the status change: the old next hop is removed from the pods' reroute policies and the new one is added, and the SNAT rows move to the new egress node's gateway router. Connections that were SNATed on the old node do not survive.

Because zones apply the change independently, traffic can reach the egress node before its SNAT exists. For the primary network the external bridge has flows that drop non-SNATed packets from other nodes' pod subnets (see "Dealing with non SNATed traffic" in the feature page); for secondary interfaces the `egress-ip-sec-filter` chain does the same.

---

## Verification Commands

```bash
# Assignment
kubectl get egressip <name> -o jsonpath='{.status.items}'

# In the pod's zone: reroute policy and the allow policies
kubectl exec -n ovn-kubernetes <ovnkube-node-pod-of-pod-node> -c nb-ovsdb -- \
  ovn-nbctl lr-policy-list ovn_cluster_router

# In the egress node's zone: SNAT rows
kubectl exec -n ovn-kubernetes <ovnkube-node-pod-of-egress-node> -c nb-ovsdb -- \
  ovn-nbctl --columns=logical_ip,external_ip,logical_port,external_ids \
  find NAT type=snat external_ip='"<egress-ip>"'

# Served pods address set
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=egressip-served-pods

# Secondary host interface case, on the egress node
kubectl exec -n ovn-kubernetes <ovnkube-node-pod-of-egress-node> -c ovnkube-controller -- \
  nft list map inet ovn-kubernetes egress-ip-snat-v4
kubectl exec -n ovn-kubernetes <ovnkube-node-pod-of-egress-node> -c ovnkube-controller -- \
  ip rule show priority 6000
```

---

## Common Issues

| Symptom | Check |
|---------|-------|
| Traffic leaves with the node IP | `status.items` empty (see allocation page); the pod or its namespace does not match the selectors; no priority 100 policy for the pod IP in the pod's zone |
| Traffic to another pod, a service or a node IP is expected to use the EgressIP | By design it does not: the priority 102 policies exempt it |
| Connections from a pod on another node fail | No SNAT row for the pod on `GR_<egress node>`; `ovnkube-controller` logs on the egress node |
| Replies never arrive | The external network does not deliver the EgressIP to the egress node (the IP must be in a subnet of the hosting interface) |
| Secondary interface: traffic dropped on the egress node | Missing element in `egress-ip-snat-v4`/`-v6`; packets are then dropped by `egress-ip-sec-filter` |

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep -i egressip
```

---

## See Also

- [EgressIP feature](../../features/cluster-egress-controls/egress-ip.md)
- [EgressIP Allocation](egressip-allocation.md) - EgressIP assignment workflow
- [EgressIP CRD](../../api-reference/crds/egressip.md)
- [EgressIP Zone Controller](../../controllers/ovn-controller/egressip-zone-controller.md)
- [EgressIP Node Controller](../../controllers/node/egressip-node-controller.md)
- [EgressService](egressservice.md) - Service-level egress source IP
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic

<!-- code-validated: d1130b92a 2026-12-02 -->
