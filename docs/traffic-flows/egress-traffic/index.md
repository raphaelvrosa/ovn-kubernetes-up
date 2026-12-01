# Egress Traffic Flows

> **Architecture Mode**: Interconnect (one zone per node)
> **Purpose**: Entry point for the datapath of the egress features

These pages describe how the egress CRDs change pod-to-external traffic and which OVN and host objects implement them. User-facing documentation is under [Cluster Egress Controls](../../features/cluster-egress-controls/index.md) and [Egress Firewall](../../features/network-security-controls/egress-firewall.md).

---

## Pages

| Page | Content |
|------|---------|
| [EgressIP Allocation](egressip-allocation.md) | How cluster-manager assigns the IPs of an EgressIP to nodes and how the zones react to the status |
| [EgressIP Traffic Flow](egressip-traffic.md) | Reroute policies, gateway router SNAT, secondary host interfaces, failover |
| [EgressFirewall](egressfirewall.md) | Rule-to-ACL translation, DNS name address sets, evaluation order |
| [EgressService](egressservice.md) | Node selection, reroute to the management port, host SNAT and `ip rule` entries |
| [EgressQoS](egressqos.md) | Rule-to-QoS translation and DSCP marking on the node switch |

---

## Feature Comparison

| | EgressIP | EgressFirewall | EgressService | EgressQoS |
|---|----------|----------------|---------------|-----------|
| Scope | Cluster | Namespace, name `default` | Namespace, name of the LoadBalancer Service | Namespace, name `default` |
| Selects | Namespaces and pods by label | All pods of the namespace | Endpoints of the Service | Pods of the namespace by label |
| Effect | Source IP = EgressIP | Allow or drop by destination | Source IP = LoadBalancer IP, and/or routing through a host network (VRF) | DSCP marking |
| Enable flag | `--enable-egress-ip` | `--enable-egress-firewall` | `--enable-egress-service` | `--enable-egress-qos` |

## Where Each Feature Is Implemented

| Feature | cluster-manager | ovnkube-controller (NBDB of each zone) | ovnkube-node (host) |
|---------|-----------------|----------------------------------------|---------------------|
| EgressIP | Assigns IPs to nodes, writes `status.items`, health-checks egress nodes | Cluster router: priority 100 reroute policy per pod, priority 102 allow policies. Gateway router of the egress node: SNAT per pod | Only for IPs on a secondary host interface (address, `ip rule` priority 6000, nftables `egress-ip-snat`) and for user defined networks (address on the external bridge, mark-based SNAT flows) |
| EgressFirewall | - | ACLs on the namespace port group, priority 10000 minus rule index; address sets for DNS names | - |
| EgressService | Selects the node, writes `status.host`, labels the node | Cluster router: priority 101 reroute policy per endpoint towards the selected node's management port | nftables `egress-services` SNAT to the LoadBalancer IP; `ip rule` priority 5000 when `spec.network` is set |
| EgressQoS | - | QoS rows on the node switches, priority 1000 minus rule index; one address set per rule | - |

No OVN NAT is used for EgressService, and neither EgressFirewall nor EgressQoS creates port groups of its own.

## Interactions

- **EgressIP and EgressService**: both use reroute policies on the cluster router. EgressService uses priority 101 and EgressIP priority 100, so a pod selected by both leaves with the LoadBalancer IP. Both share the priority 102 allow policies that keep pod-to-pod, pod-to-service and pod-to-node-IP traffic off the egress path.
- **EgressFirewall**: evaluated on the pod's node switch before the packet reaches the cluster router, so it applies regardless of EgressIP or EgressService.
- **EgressQoS**: marks on the pod's node switch; SNAT further along the path does not change the DSCP value.

---

## Common Commands

Run OVN commands in the `nb-ovsdb` container of the `ovnkube-node` pod of the relevant node (each node has its own NBDB), and host commands in its `ovnkube-controller` container.

```bash
# EgressIP
kubectl get egressip
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl lr-policy-list ovn_cluster_router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl lr-nat-list GR_<node-name>

# EgressFirewall
kubectl get egressfirewall -A
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find ACL external_ids:\"k8s.ovn.org/owner-type\"=EgressFirewall external_ids:\"k8s.ovn.org/name\"=<namespace>

# EgressService
kubectl get egressservice -A
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl find Logical_Router_Policy priority=101
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- nft list chain inet ovn-kubernetes egress-services

# EgressQoS
kubectl get egressqos -A
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=<namespace>

# cluster-manager logs (EgressIP and EgressService node selection)
kubectl logs -n ovn-kubernetes deployment/ovnkube-control-plane -c ovnkube-cluster-manager
```

---

## See Also

- Controllers: [EgressIP cluster](../../controllers/cluster-manager/egressip-cluster.md), [EgressIP zone](../../controllers/ovn-controller/egressip-zone-controller.md), [EgressIP node](../../controllers/node/egressip-node-controller.md), [EgressFirewall](../../controllers/ovn-controller/egressfirewall-controller.md), [EgressService cluster](../../controllers/cluster-manager/egressservice-cluster.md), [EgressService zone](../../controllers/ovn-controller/egressservice-zone-controller.md), [EgressService node](../../controllers/node/egressservice-node-controller.md), [EgressQoS](../../controllers/ovn-controller/egressqos-controller.md)
- CRDs: [EgressIP](../../api-reference/crds/egressip.md), [EgressFirewall](../../api-reference/crds/egressfirewall.md), [EgressService](../../api-reference/crds/egressservice.md), [EgressQoS](../../api-reference/crds/egressqos.md)
- [Service Load Balancing](../service-loadbalancing/index.md)
- [Pod Lifecycle Flows](../pod-lifecycle/index.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
