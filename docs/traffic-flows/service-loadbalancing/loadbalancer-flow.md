# LoadBalancer Traffic Flow

How traffic to a `type: LoadBalancer` Service's ingress IPs, and to
`spec.externalIPs` of any Service, reaches the backends. The two VIP kinds are
handled identically by OVN-Kubernetes. Addresses in examples are illustrative.

## What OVN-Kubernetes does and does not do

OVN-Kubernetes does not allocate LoadBalancer IPs and does not attract traffic
for them. Something else (a cloud controller, MetalLB, an administrator) must
write `status.loadBalancer.ingress[].ip` and get packets for that IP to a
node. OVN-Kubernetes deliberately does not answer ARP or neighbor
solicitations for these VIPs. See
[External IP and LoadBalancer Ingress](../../design/external-ip-and-loadbalancer-ingress.md)
for the reasoning and the guidance for administrators.

Once a packet for the VIP arrives at a node, OVN-Kubernetes load balances it.
The VIPs it programs come from `util.GetExternalAndLBIPs`
(`go-controller/pkg/util/kube.go`):

- every parseable entry of `spec.externalIPs`;
- for `type: LoadBalancer`, every `status.loadBalancer.ingress[].ip`. Entries
  that only have a `hostname` are ignored.

A LoadBalancer Service normally also has NodePorts
(`allocateLoadBalancerNodePorts` unset or true); an external load balancer that
forwards to `<nodeIP>:<nodePort>` uses the [NodePort](nodeport-flow.md) path,
not the one on this page.

## OVN load balancers

`buildServiceLBConfigs` (`go-controller/pkg/ovn/controller/services/lb_config.go`)
places the external VIPs according to `externalTrafficPolicy`:

| Policy | Where `<externalIP>:<port>` is programmed |
|--------|-------------------------------------------|
| `Cluster` | Added to the ClusterIP config, so it shares the ClusterIP's LB: normally `Service_<ns>/<name>_<PROTO>_cluster` in `clusterLBGroup` (all node switches and gateway routers); per-node LBs if the Service has host-networked endpoints or `internalTrafficPolicy: Local` |
| `Local` | Separate per-node config. Gateway router: `..._node_local_router_<node>` with `skip_snat=true` and only local endpoints (the rule stays in the regular router LB, with no backends, on nodes without local endpoints). Node switch: the VIP with all endpoints. |

Because the VIP is also on the node switches, pods can reach a LoadBalancer or
external IP directly; that traffic is load balanced on the client's node
switch like a ClusterIP and never leaves the cluster.

## Getting traffic to the load balancer

`createLbAndExternalSvcFlows` in
`go-controller/pkg/node/gateway_shared_intf.go` programs the external bridge
per VIP and Service port. It is called once for the ingress IPs and once for
the external IPs.

### All modes: ARP/ND bypass

```text
priority=110, in_port=<physical port>, arp, arp_op=1, arp_tpa=<VIP>, actions=output:<all bridge ports except physical and OVN patch>
```

(for IPv6, a neighbor solicitation match on `nd_target`). ARP requests for the
VIP that arrive from outside are kept away from OVN and delivered to the host,
which answers only if the VIP is configured on a host interface.

### Shared gateway mode

```text
priority=110, in_port=<physical port>, tcp, nw_dst=<VIP>, tp_dst=<port>, actions=output:<patch port to OVN>
priority=110, in_port=<patch port to OVN>, dl_src=<bridge MAC>, tcp, nw_src=<VIP>, tp_src=<port>, actions=output:<physical port>
```

plus a flow from `GenerateICMPFragmentationFlow` for ICMP "fragmentation
needed" messages addressed to the VIP. The packet enters `GR_<node>`, where
the load balancer DNATs it; from there it is routed to the backend as for
NodePort.

### Local gateway mode

Only the ARP/ND bypass flow is added. Traffic for the VIP reaches the host
network stack, where nftables DNATs it to the ClusterIP
(`getExternalIPNFTRules` in `go-controller/pkg/node/gateway_nftables.go`):

```text
table inet ovn-kubernetes
  chain services       : dnat ip to ip daddr . meta l4proto . th dport map @external-ips-v4
  map external-ips-v4  : <VIP> . tcp . <port> : <clusterIP> . <port>
```

The packet then follows the
[host to ClusterIP](clusterip-flow.md#host-to-clusterip) path. The
`external-ips-v4` / `-v6` elements are added in both gateway modes; in shared
gateway mode they serve connections the node itself opens to the VIP.

## externalTrafficPolicy: Local

`Cluster` behaves as described for [NodePort](nodeport-flow.md#cluster-default):
the backend sees a gateway router address. With `Local` the client IP is
preserved and only endpoints on the receiving node are used.

| Local endpoints | Shared gateway | Local gateway |
|-----------------|----------------|---------------|
| Pod-network, Service has NodePorts | bridge steering flows as above; `node_local_router` LB on the gateway router (the nftables element in the next column is also installed but external traffic does not reach it) | nftables map `external-ips-etp-local-v4` / `-v6`: `<VIP> . <proto> . <port>` → `<ETP-local masquerade IP> . <nodePort>`; the packet is routed through `ovn-k8s-mp0` and hits the masquerade VIP on the node switch LB, reusing the NodePort objects |
| Pod-network, `allocateLoadBalancerNodePorts: false` | same as above | one rule per VIP and port in chain `services-etp-no-nodeport` that DNATs straight to a randomly chosen local endpoint (`numgen random mod <n> map {...}`), plus endpoint entries in sets `mgmtport-no-snat-services-v4` / `-v6` so the management port does not SNAT |
| Host-networked on this node | bridge flows DNAT to `<nodeIP>:<targetPort>` and output to `LOCAL` (tables 6 and 7), same as [NodePort](nodeport-flow.md#local) | same |

The `services-etp-no-nodeport` rule is the only per-Service nftables *rule*;
everything else is map or set elements under static rules. It is generated in
both gateway modes whenever the Service has `externalTrafficPolicy: Local`, no
NodePorts, no local host-networked endpoint and at least one local endpoint
(`generateNFTRulesForLoadBalancersWithoutNodePorts`).

The upstream walk-through is
[Service Traffic Policy](../../design/service-traffic-policy.md), including the
[`AllocateLoadBalancerNodePorts=False`](../../design/service-traffic-policy.md#allocateloadbalancernodeportsfalse)
case. Its dumps show the earlier iptables chains; the current code programs
the nftables objects named here, and the legacy `OVN-KUBE-*` iptables chains
are only cleaned up.

For Services with a `healthCheckNodePort`, the node answers health checks with
its count of ready local endpoints
(`go-controller/pkg/node/healthcheck_service.go`).

## User-defined networks

For a Service on a primary user-defined network, the VIPs are added to the
verdict maps `udn-mark-external-ips-v4` / `-v6`
(`getUDNExternalIPsMarkNFTRules`), which set the network's packet mark on
matching host traffic. The OVN load balancers are created in that network's
topology only.

## Example

```yaml
apiVersion: v1
kind: Service
metadata:
  name: web
  namespace: default
spec:
  type: LoadBalancer
  externalTrafficPolicy: Local
  selector:
    app: web
  ports:
  - name: http
    protocol: TCP
    port: 80
    targetPort: 8080
```

After the external provider sets `status.loadBalancer.ingress[0].ip`, each
zone has (default network, pod-network endpoints):

- `Service_default/web_TCP_cluster` with the ClusterIP VIP;
- per-node LBs holding the NodePort VIPs and `<ingressIP>:80`, including
  `Service_default/web_TCP_node_local_router_<node>` on nodes that have local
  endpoints.

## Verifying

```bash
kubectl -n <ns> get svc <svc> -o jsonpath='{.status.loadBalancer.ingress}{"\n"}{.spec.externalIPs}{"\n"}'

POD=$(kubectl -n ovn-kubernetes get pod -l app=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,vips,options find load_balancer \
  'external_ids:"k8s.ovn.org/owner"="<ns>/<svc>"'
```

On the node:

```bash
ovs-ofctl dump-flows <external-bridge> | grep '<VIP>'
nft list map inet ovn-kubernetes external-ips-v4
nft list map inet ovn-kubernetes external-ips-etp-local-v4
nft list chain inet ovn-kubernetes services-etp-no-nodeport
```

| Observation | Likely cause |
|-------------|--------------|
| `status.loadBalancer.ingress` empty | no LoadBalancer provider assigned an IP; nothing for OVN-Kubernetes to program |
| VIP programmed but unreachable from outside | nothing routes or answers ARP for the VIP towards a node (see the administrator guidance linked above) |
| VIP missing from every LB | ingress entry has only a `hostname`, or the IP does not parse |
| Client IP not preserved | `externalTrafficPolicy: Cluster` |
| ETP `Local`: some nodes reject | no local endpoint on that node; the external load balancer should use `healthCheckNodePort` |

## See Also

- [Service Creation](service-creation.md), [EndpointSlice Synchronization](endpoint-sync.md)
- [ClusterIP](clusterip-flow.md), [NodePort](nodeport-flow.md)
- [External IP and LoadBalancer Ingress](../../design/external-ip-and-loadbalancer-ingress.md)
- [Service Traffic Policy](../../design/service-traffic-policy.md)
- [Egress Service](../../features/cluster-egress-controls/egress-service.md) for the source IP of traffic leaving LoadBalancer Service backends

<!-- code-validated: d1130b92a 2026-12-02 -->
