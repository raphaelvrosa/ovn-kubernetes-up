# NodePort Traffic Flow

How `<nodeIP>:<nodePort>` traffic reaches Service backends. NodePort involves
two layers: OVN load balancers that hold the node-IP VIPs, and node-side
OpenFlow/nftables that decide how traffic arriving at the node gets to those
load balancers. Which layer does what depends on the gateway mode and on
`externalTrafficPolicy`.

The authoritative per-hop walk-throughs, with real flow dumps, are in
[Service Traffic Policy](../../design/service-traffic-policy.md). This page
maps those paths to the objects the current code programs. Addresses are
examples; masquerade IPs are the defaults from `go-controller/pkg/config/config.go`.

A NodePort Service also has its ClusterIP VIP, handled as in
[ClusterIP](clusterip-flow.md). NodePort is only served when the node runs
with `--nodeport` and the node's `k8s.ovn.org/l3-gateway-config` annotation
has `node-port-enable` set.

## OVN load balancers

`buildServiceLBConfigs` gives every Service port with a `nodePort` a config
whose VIP is the placeholder `node`, meaning "this node's host addresses" (the
addresses in the node's `k8s.ovn.org/host-cidrs` annotation). It becomes
either template or per-node load balancers
(`go-controller/pkg/ovn/controller/services/lb_config.go`).

### Template load balancers (the common case)

Used on the default network when load balancer groups and
`Chassis_Template_Var` are in use, `externalTrafficPolicy` is `Cluster`, and
the Service has no session-affinity timeout (`hasSessionAffinityTimeOut`).
User-defined networks never use templates.

| LB | Member of group | Applies to |
|----|-----------------|------------|
| `Service_<ns>/<name>_<PROTO>_node_switch_template_IPv4` (and `IPv6`) | `clusterSwitchLBGroup` | node switches |
| `Service_<ns>/<name>_<PROTO>_node_router_template_IPv4` (and `IPv6`) | `clusterRouterLBGroup` | gateway routers with NodePort enabled |

When the switch and router rules are identical, `mergeLBs` collapses the pair
into a single LB (name suffixed `_merged`) that is a member of both groups.

The VIP key is a template reference, one per host address slot:

```text
vips    : {"^NODEIP_IPv4_0:30080"="10.244.0.5:8080,10.244.1.7:8080"}
options : {template="true", address-family=ipv4, ...}
```

`NODEIP_IPv4_<n>` / `NODEIP_IPv6_<n>` are `Chassis_Template_Var` variables
maintained by the services controller's node tracking
(`NodeIPsTemplates` in `svc_template_var.go`); on each chassis they expand to
that node's n-th host address. Backends are written inline when they are the
same on every node. If they differ, the value is a second template reference
whose variable name is derived from the LB name by `makeTemplateName`.

### Per-node load balancers

Used when templates do not apply (`externalTrafficPolicy: Local`, a
session-affinity timeout, a user-defined network, or no template/group
support). `buildPerNodeLBs` substitutes the node's host addresses for the
placeholder and attaches the LBs directly to the node's switch and gateway
router:

| LB | Content |
|----|---------|
| `..._node_router+switch_<node>` | used when router and switch rules are identical |
| `..._node_router_<node>` | router rules with normal SNAT behaviour |
| `..._node_switch_<node>` | switch rules |
| `..._node_local_router_<node>` | `externalTrafficPolicy: Local` rules; `options:skip_snat=true` |

No node-IP VIPs are generated for a node whose gateway config has NodePort
disabled.

### Host-networked backends

On the gateway router only, a backend address equal to one of the node's own
gateway addresses is replaced by the host masquerade IP (`169.254.169.2` /
`fd69::2`), in both template and per-node LBs (`makeNodeRouterTargetIPs`). See
[Host -> Services using OpenFlow with shared gateway bridge](../../design/host-to-node-port-hairpin-trafficflow.md).

## Getting traffic to the load balancer

`nodePortWatcher` (`go-controller/pkg/node/gateway_shared_intf.go`) programs
the node side for every Service with a NodePort.

### Shared gateway mode

`updateServiceFlowCache` adds two flows per NodePort and IP family to table 0
of the external bridge:

```text
cookie=<svc cookie>, priority=110, in_port=<physical port>, tcp, tp_dst=<nodePort>, actions=output:<patch port to OVN>
cookie=<svc cookie>, priority=110, in_port=<patch port to OVN>, dl_src=<bridge MAC>, tcp, tp_src=<nodePort>, actions=output:<physical port>
```

The match is on the destination port only. The packet enters the node's
gateway router, where the NodePort load balancer DNATs it to a backend; it is
then routed through the join switch and `ovn_cluster_router` to the pod,
possibly on another node.

```mermaid
flowchart LR
    X[external client] --> P[physical port]
    P --> BR["external bridge<br/>priority-110 NodePort flow"]
    BR --> GR["GR_&lt;node&gt;<br/>LB: DNAT nodeIP:nodePort"]
    GR --> J[join switch] --> CR[ovn_cluster_router] --> POD[backend pod]
```

### Local gateway mode

No per-Service bridge flow is added for this case; the bridge's default flows
deliver traffic for the node IP to the host network stack. There, nftables
DNATs the NodePort to the ClusterIP (`getNodePortNFTRules` in
`go-controller/pkg/node/gateway_nftables.go`):

```text
table inet ovn-kubernetes
  chain services    : fib daddr type local dnat ip addr . port to meta l4proto . th dport map @nodeports-v4
  map nodeports-v4  : tcp . <nodePort> : <clusterIP> . <port>
```

From there the packet follows the [host to ClusterIP](clusterip-flow.md#host-to-clusterip)
path into OVN.

The `nodeports-v4` / `nodeports-v6` elements are added in both gateway modes.
The `services` chain is called from the `prerouting` and `output` NAT hooks, so
in shared gateway mode the same element serves connections that the node
itself opens to a NodePort.

If the node was started with local gateway mode and `--allow-no-uplink` and
has no physical port on the gateway bridge, no Service flows are added to the
bridge at all.

## externalTrafficPolicy

### Cluster (default)

All eligible endpoints are backends. Gateway routers are created with
`options:lb_force_snat_ip`, so load-balanced traffic leaving the gateway
router is SNATed to a router address and the backend does not see the client
IP. This guarantees the reply returns through the same gateway router.

### Local

The source IP is preserved and only endpoints on the receiving node are used.
What is programmed depends on the kind of local endpoints:

**Local pod-network endpoints**

| Where | What |
|-------|------|
| Gateway router | `node_local_router_<node>` LB: `<nodeIP>:<nodePort>` → local endpoints, `skip_snat=true` (overrides `lb_force_snat_ip`). If the node has no local endpoints the rule stays in the regular router LB with no backends. |
| Node switch | Switch LB gets an extra VIP `<ETP-local masquerade IP>:<nodePort>` (`169.254.169.3` / `fd69::3`) → local endpoints. The `<nodeIP>:<nodePort>` VIP on the switch keeps all endpoints, so pods using a NodePort are not restricted. |
| nftables, both modes | set `mgmtport-no-snat-nodeports`: `<proto> . <nodePort>`, so traffic sent through the management port keeps its source IP |
| nftables, local gateway only | map `nodeports-etp-local-v4` / `-v6`: `<proto> . <nodePort>` → `<ETP-local masquerade IP> . <nodePort>`. Chain `services-etp` is evaluated before `services`. |

In shared gateway mode the path is the same as for `Cluster`, but the
`skip_snat` LB on the gateway router is hit. In local gateway mode the packet
goes to the host, is DNATed to the masquerade IP, routed through
`ovn-k8s-mp0` into the node switch, and the masquerade VIP on the switch LB
selects a local endpoint.

**Local host-networked endpoints** (both gateway modes)

When the Service has at least one eligible endpoint that is one of this node's
own IPs, `hostNetworkServiceOpenFlows` replaces the steering flows with a DNAT
straight to the host:

```text
priority=110, in_port=<physical port>, tcp, tp_dst=<nodePort>, actions=ct(commit,zone=<HostNodePortConntrackZone>,nat(dst=<nodeIP>:<targetPort>),table=6)
priority=110, table=6, actions=output:LOCAL
priority=110, in_port=LOCAL, tcp, tp_src=<targetPort>, actions=ct(zone=<HostNodePortConntrackZone> nat,table=7)
priority=110, table=7, actions=output:<physical port>
```

With several distinct target ports an OpenFlow `select` group spreads
connections across them. The table 6 and 7 flows carry the constant cookie
`0xe745ecf105`.

**Health checks**: for Services with `healthCheckNodePort`, the node serves the
health check on that port (`go-controller/pkg/node/healthcheck_service.go`) and
reports the number of ready local endpoints, so an external load balancer can
avoid nodes without backends.

**Host-originated traffic** to a NodePort, ExternalIP or LoadBalancer VIP is
treated as `Cluster` even when the policy is `Local`; see the note under
[Host Traffic](../../design/service-traffic-policy.md#host-traffic).

## User-defined networks

For a Service on a primary user-defined network, `reconcileUDNServiceMarkRules`
adds an element `<proto> . <nodePort>` to the verdict map `udn-mark-nodeports`
(chains `udn-service-prerouting`, `udn-service-output`, `udn-service-mark`).
It jumps to a chain that sets the network's packet mark, which steers the
packet into that network. The element is removed again when the network's pod
subnet is advertised on the node outside the default VRF
(`shouldAddUDNServiceMarkRules`). OVN load balancers for the Service are per-node and
carry the network prefix. See
[UDN traffic flows](../advanced-flows/udn-traffic.md).

## Verifying

```bash
POD=$(kubectl -n ovn-kubernetes get pod -l app=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)

# Template and per-node LBs of the Service
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,vips,options find load_balancer \
  'external_ids:"k8s.ovn.org/owner"="<ns>/<svc>"'

# What NODEIP_* expands to on this chassis
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl list chassis_template_var

# Groups referenced by the gateway router (clusterRouterLBGroup needs NodePort enabled)
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer,load_balancer_group list logical_router GR_<node>
```

On the node:

```bash
# Per-Service flows on the external bridge (breth0 in KinD)
ovs-ofctl dump-flows <external-bridge> | grep -E 'tp_(dst|src)=<nodePort>'

# nftables elements
nft list map inet ovn-kubernetes nodeports-v4
nft list map inet ovn-kubernetes nodeports-etp-local-v4
nft list set inet ovn-kubernetes mgmtport-no-snat-nodeports
```

| Observation | Likely cause |
|-------------|--------------|
| No `tp_dst=<nodePort>` flow in shared gateway mode | `--nodeport` disabled, Service network not active on the node, or (ETP `Local`) the host-network DNAT flows are installed instead |
| Template LB present but NodePort unreachable on one node | `GR_<node>` does not reference `clusterRouterLBGroup` (NodePort disabled in the node's gateway config), or `NODEIP_*` has no value for that chassis |
| Backend sees a router address instead of the client | `externalTrafficPolicy: Cluster` (expected) |
| ETP `Local` connection rejected on a node | no eligible endpoint on that node; check the Service's `healthCheckNodePort` |

## See Also

- [Service Creation](service-creation.md), [EndpointSlice Synchronization](endpoint-sync.md)
- [LoadBalancer](loadbalancer-flow.md)
- [Service Traffic Policy](../../design/service-traffic-policy.md)
- [Gateway Modes](../../design/gateway-modes.md)
- [External Bridge OpenFlow Design](../../design/bridge-flows.md)
- [Masquerade IPs](../../design/masquerade-ips.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
