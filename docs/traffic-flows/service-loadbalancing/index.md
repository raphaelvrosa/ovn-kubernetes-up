# Service & Load Balancing Traffic Flows

How Kubernetes Services are implemented in OVN-Kubernetes: OVN
`Load_Balancer` rows written by the services controller, plus OpenFlow and
nftables programmed on each node for VIPs that are reached from outside the
pod network.

## Pages

| Page | Covers |
|------|--------|
| [Service Creation](service-creation.md) | From Service event to NBDB transaction; LB naming, groups, options; what the node side adds |
| [EndpointSlice Synchronization](endpoint-sync.md) | Which slices and endpoints become backends; what an endpoint change rewrites |
| [ClusterIP](clusterip-flow.md) | Pod and host traffic to a ClusterIP; session affinity; host-networked backends; `internalTrafficPolicy` |
| [NodePort](nodeport-flow.md) | Template and per-node LBs; shared vs local gateway mode; `externalTrafficPolicy` |
| [LoadBalancer](loadbalancer-flow.md) | LoadBalancer ingress IPs and `externalIPs`; ARP bypass; `externalTrafficPolicy: Local` without NodePorts |

## The model in one page

**Control plane.** The services controller
(`go-controller/pkg/ovn/controller/services/`) runs in `ovnkube-controller`.
For each Service of type `ClusterIP`, `NodePort` or `LoadBalancer` with a
ClusterIP it rebuilds the full set of load balancers from the Service and its
EndpointSlices and applies the difference in one NBDB transaction. In the
default interconnect deployment every node is a zone with its own controller
and NBDB, so each zone holds its own copy.

**Three kinds of load balancer** (`lb_config.go`):

| Kind | Name scope | Attached through | Used for |
|------|-----------|------------------|----------|
| Cluster-wide | `cluster` | group `clusterLBGroup` (all node switches and gateway routers) | ClusterIP; ExternalIP and LoadBalancer ingress VIPs with `externalTrafficPolicy: Cluster` |
| Template | `node_switch_template_IPv4/6`, `node_router_template_IPv4/6` | groups `clusterSwitchLBGroup`, `clusterRouterLBGroup` | NodePort on the default network when no per-node difference is required |
| Per-node | `node_router+switch_<node>`, `node_router_<node>`, `node_switch_<node>`, `node_local_router_<node>` | the node's switch / gateway router directly | host-networked endpoints, `externalTrafficPolicy: Local`, `internalTrafficPolicy: Local`, NodePort with a session-affinity timeout, NodePort on user-defined networks |

A plain ClusterIP Service therefore has exactly one LB per protocol, not one
per node.

**Where each VIP is load balanced:**

| Traffic | DNAT happens on |
|---------|-----------------|
| Pod → ClusterIP (or any other Service VIP) | the client's node switch |
| Host → ClusterIP | the node's gateway router, reached through the external bridge |
| External → NodePort / ExternalIP / LoadBalancer IP, shared gateway | the receiving node's gateway router, after a priority-110 flow on the external bridge |
| External → NodePort / ExternalIP / LoadBalancer IP, local gateway | host nftables DNAT to the ClusterIP, then as host → ClusterIP |
| External → VIP, `externalTrafficPolicy: Local`, host-networked local endpoint | OpenFlow DNAT on the external bridge, straight to the host |

**Node side.** `nodePortWatcher`
(`go-controller/pkg/node/gateway_shared_intf.go`) programs the external bridge
flows and the nftables objects in table `inet ovn-kubernetes`
(`go-controller/pkg/node/gateway_nftables.go`). The `OVN-KUBE-NODEPORT`,
`OVN-KUBE-EXTERNALIP`, `OVN-KUBE-ETP` and `OVN-KUBE-ITP` iptables chains are
legacy and only cleaned up.

| nftables object | Purpose |
|-----------------|---------|
| maps `nodeports-v4/-v6`, `external-ips-v4/-v6` (chain `services`) | DNAT NodePort / external VIP to ClusterIP |
| maps `nodeports-etp-local-v4/-v6`, `external-ips-etp-local-v4/-v6` (chain `services-etp`) | DNAT to the ETP-local masquerade IP |
| chain `services-etp-no-nodeport` | per-Service DNAT to local endpoints for ETP `Local` Services without NodePorts |
| map `itp-services-to-redirect-v4/-v6` (chain `services-itp`), set `itp-services-to-mark-v4/-v6` (chain `services-itp-mark`) | host traffic to `internalTrafficPolicy: Local` ClusterIPs |
| sets `mgmtport-no-snat-nodeports`, `mgmtport-no-snat-services-v4/-v6` | keep the client IP on traffic sent through the management port |
| maps `udn-mark-nodeports`, `udn-mark-external-ips-v4/-v6` (chain `udn-service-mark`) | packet mark for Services on primary user-defined networks |

## Common commands

```bash
POD=$(kubectl -n ovn-kubernetes get pod -l app=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)

# Load balancers of one Service in this node's zone
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl find load_balancer 'external_ids:"k8s.ovn.org/owner"="<ns>/<svc>"'

# Groups and their members
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer list load_balancer_group

# Services controller log lines for a Service
kubectl -n ovn-kubernetes logs $POD -c ovnkube-controller | grep '<ns>/<svc>'

# On the node
nft list table inet ovn-kubernetes
ovs-ofctl dump-flows <external-bridge>
```

## Related documentation

- [Services Controller](../../controllers/ovn-controller/services-controller.md)
- [Service Traffic Policy](../../design/service-traffic-policy.md) — per-hop walk-throughs for `externalTrafficPolicy` and `internalTrafficPolicy`
- [External IP and LoadBalancer Ingress](../../design/external-ip-and-loadbalancer-ingress.md)
- [Host -> Services using OpenFlow with shared gateway bridge](../../design/host-to-node-port-hairpin-trafficflow.md)
- [Gateway Modes](../../design/gateway-modes.md), [Masquerade IPs](../../design/masquerade-ips.md), [External Bridge OpenFlow Design](../../design/bridge-flows.md)
- [Egress Service](../egress-traffic/egressservice.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
