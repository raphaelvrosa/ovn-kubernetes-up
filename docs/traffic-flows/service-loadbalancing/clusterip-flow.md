# ClusterIP Traffic Flow

How traffic to a Service's ClusterIP is load balanced, from pods and from the
node itself. Addresses in examples are illustrative.

## Where the ClusterIP VIP is programmed

The services controller picks one of two layouts per Service
(`buildServiceLBConfigs` in
`go-controller/pkg/ovn/controller/services/lb_config.go`):

| Service | Load balancers | Applied to |
|---------|----------------|------------|
| Only pod-network endpoints, `internalTrafficPolicy: Cluster` | one cluster-wide LB per protocol, `Service_<ns>/<name>_<PROTO>_cluster` | every node switch and gateway router, through `Load_Balancer_Group` `clusterLBGroup` |
| Any host-networked endpoint, or `internalTrafficPolicy: Local` | per-node LBs, `..._node_router+switch_<node>` or separate `..._node_switch_<node>` / `..._node_router_<node>` | that node's switch and gateway router directly |

The cluster-wide LB is not attached to any switch or router itself. Node
switches and gateway routers reference `clusterLBGroup` in their
`load_balancer_group` column and inherit every LB in the group.

ExternalIPs and LoadBalancer ingress IPs of a Service with
`externalTrafficPolicy: Cluster` are added to the same LB as extra VIPs.

In the default interconnect deployment each node has its own NBDB, so the same
`_cluster` LB exists once per zone, written by that zone's
`ovnkube-controller`.

## Pod to ClusterIP

```mermaid
flowchart LR
    C[client pod] --> S1["node switch (client's node)<br/>LB: DNAT VIP to backend"]
    S1 -->|backend on same node| B1[backend pod]
    S1 -->|backend on another node| R[ovn_cluster_router]
    R --> T[transit switch / Geneve]
    T --> S2[node switch on backend's node]
    S2 --> B2[backend pod]
```

1. The client pod sends the packet to `ClusterIP:port` via its default
   gateway.
2. The packet enters the client's node logical switch. The load balancer
   applied to that switch matches the VIP, selects a backend and DNATs the
   destination to `backendIP:targetPort`. The connection is committed to
   conntrack on the client's node.
3. The packet is now ordinary pod-to-pod traffic: delivered on the same switch
   if the backend is local, otherwise routed through `ovn_cluster_router` and
   the transit switch to the backend's node.
4. The reply follows the pod-to-pod path back. On the client's node conntrack
   reverses the DNAT, so the client sees the reply coming from the ClusterIP.

The backend sees the client pod's IP as source; no SNAT is applied, with one
exception:

**Hairpin** (a pod reaching itself through its own Service): OVN SNATs the
packet to the LB's `options:hairpin_snat_ip`. `buildLB` always sets this option
to the OVN service hairpin masquerade IPs (`169.254.169.5` and `fd69::5` with
the default masquerade subnets), so the backend sees that address as the
source.

### Backend selection

`selection_fields` is empty on the LB unless session affinity with the maximum
timeout is configured, so OVN's default selection applies: a hash over the
connection's 5-tuple chooses the backend for a new connection, and conntrack
keeps established connections on their backend. This is not round-robin; a
small number of connections may land unevenly.

`sessionAffinity: ClientIP` maps as follows (`lbOpts` and `buildLB`):

| `sessionAffinityConfig.clientIP.timeoutSeconds` | LB setting |
|--------------------------------------------------|------------|
| 86400 (the Kubernetes maximum) | `selection_fields = [ip_src, ip_dst]` — stateless hashing on source and destination IP |
| any other value (default 10800) | `options:affinity_timeout=<seconds>` — OVN keeps a per-client affinity entry for that long |

### No endpoints

When a Service has no eligible endpoints the VIP remains in the LB with an
empty backend list and `options:reject=true`, so OVN rejects the connection
instead of dropping it silently. The exception is an idled Service when
`--ovn-empty-lb-events` is enabled: `reject=false`, `event=true`, and OVN
raises an empty-LB event instead (see
[Unidling Controller](../../controllers/ovn-controller/unidling-controller.md)).

## Host-networked backends

If any endpoint IP is outside the network's pod subnets (`IsHostEndpoint`),
the ClusterIP VIP moves from the cluster-wide LB to per-node LBs
(`buildPerNodeLBs`). The switch LB keeps the real endpoint addresses. On the
gateway router, a backend that is one of the node's own gateway addresses is
replaced by the host masquerade IP (`169.254.169.2` / `fd69::2` by default),
because the gateway router and the host share the node IP
(`makeNodeRouterTargetIPs`). When switch and router rules end up identical the
two are coalesced into one `node_router+switch` LB.

## internalTrafficPolicy: Local

Also handled with per-node LBs:

- On the **node switch**, the ClusterIP VIP only lists endpoints on that node
  (`makeNodeSwitchTargetIPs`). A pod on a node without a local endpoint gets
  the VIP with no backends, i.e. a reject.
- On the **gateway router**, the ClusterIP VIP keeps all endpoints.
- ExternalIP, LoadBalancer ingress and NodePort VIPs are never filtered by
  `internalTrafficPolicy`.

Host-originated traffic to an `internalTrafficPolicy: Local` ClusterIP is
handled in nftables (`getITPLocalNFTRules` in
`go-controller/pkg/node/gateway_nftables.go`):

| Local endpoints on this node | nftables element | Effect |
|------------------------------|------------------|--------|
| host-networked | map `itp-services-to-redirect-v4` / `-v6`, used by chain `services-itp` | `redirect` to the target port on the host |
| pod-network or none | set `itp-services-to-mark-v4` / `-v6`, used by chain `services-itp-mark` | packet mark `0x1745ec`, which routes the packet through the management port `ovn-k8s-mp0` to the node switch, where the filtered LB applies |

See [Service Traffic Policy](../../design/service-traffic-policy.md#internal-traffic-policy)
for the upstream walk-through. That document shows the earlier iptables
chains; the current code programs the nftables objects above.

## Host to ClusterIP

Traffic from the node's own network namespace (kubelet, host-networked pods)
does not pass through a node switch. The host has a route for the service CIDR
via a masquerade next hop on the external bridge; OpenFlow on that bridge
SNATs the host's address to the host masquerade IP and hands the packet to the
node's gateway router, where the same load balancers (inherited from
`clusterLBGroup`, or the per-node router LB) perform the DNAT.

The full design, including the masquerade addresses and the hairpin case where
the backend is on the same host, is in
[Host -> Services using OpenFlow with shared gateway bridge](../../design/host-to-node-port-hairpin-trafficflow.md)
and [Masquerade IPs](../../design/masquerade-ips.md).

## User-defined networks

A Service in a namespace whose primary network is a user-defined network is
programmed in that network only: LB and group names carry the network prefix,
the LBs have `external_ids` `k8s.ovn.org/network` and `k8s.ovn.org/role`, and
the backends come from mirrored EndpointSlices (see
[EndpointSlice Synchronization](endpoint-sync.md)).

Default-network Services listed in `--udn-allowed-default-services` (default
`default/kubernetes,kube-system/kube-dns`) are made reachable from primary
user-defined networks in shared gateway mode by a static route for the
ClusterIP on the UDN's cluster router pointing at the node's management port
IP (`configureUDNEnabledServiceRoute`), not by a load balancer in the UDN. See
[UDN Enabled Services Controller](../../controllers/ovn-controller/udnenabledsvc-controller.md).

## Verifying

```bash
POD=$(kubectl -n ovn-kubernetes get pod -l app=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)

# LBs for the Service in this zone
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl find load_balancer 'external_ids:"k8s.ovn.org/owner"="<ns>/<svc>"'

# The cluster-wide LB is reached through the group, not ls-lb-list
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer find load_balancer_group name=clusterLBGroup
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer_group list logical_switch <node>

# Logical flows generated for the VIP on the node switch
kubectl -n ovn-kubernetes exec $POD -c sb-ovsdb -- \
  ovn-sbctl lflow-list <node> | grep '<clusterIP>'

# Host-side internalTrafficPolicy objects (run on the node)
nft list table inet ovn-kubernetes | grep -A5 'itp-services'
```

To trace a specific connection use
[ovnkube-trace](../../troubleshooting/ovnkube-trace.md).

Quick interpretation:

| Observation | Meaning |
|-------------|---------|
| No LB with the Service as owner | Service is headless/`ExternalName`, or belongs to another network, or the sync is failing (check `ovnkube-controller` logs for `Error syncing service`) |
| VIP present with empty backends | no eligible endpoints (see [EndpointSlice Synchronization](endpoint-sync.md)), or `internalTrafficPolicy: Local` with no endpoint on this node |
| `_cluster` LB missing but `node_*` LBs present | the Service has a host-networked endpoint or `internalTrafficPolicy: Local` |

## See Also

- [Service Creation](service-creation.md)
- [EndpointSlice Synchronization](endpoint-sync.md)
- [NodePort](nodeport-flow.md), [LoadBalancer](loadbalancer-flow.md)
- [Services Controller](../../controllers/ovn-controller/services-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
