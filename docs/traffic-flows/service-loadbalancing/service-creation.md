# Service Creation Workflow

How a Kubernetes Service becomes OVN `Load_Balancer` rows in the northbound
database, and what the node-side gateway code programs for the same Service.

Two independent components react to every Service and EndpointSlice:

| Component | Runs in | Code | Programs |
|-----------|---------|------|----------|
| Services controller | `ovnkube-controller` | `go-controller/pkg/ovn/controller/services/` | NBDB `Load_Balancer`, `Chassis_Template_Var`, attachments to switches, routers and `Load_Balancer_Group`s |
| `nodePortWatcher` | `ovnkube-controller` (node side, same process in the default interconnect deployment) | `go-controller/pkg/node/gateway_shared_intf.go`, `go-controller/pkg/node/gateway_nftables.go` | OpenFlow on the external bridge and nftables elements in table `inet ovn-kubernetes` for NodePort, ExternalIP and LoadBalancer ingress VIPs |

The controller internals (queue, repair, node tracking) are described in
[Services Controller](../../controllers/ovn-controller/services-controller.md).
This page follows one Service through the code path.

## Which Services get load balancers

`syncServiceForNetwork` programs a Service only if
`util.ServiceTypeHasClusterIP(service)` (type `ClusterIP`, `NodePort` or
`LoadBalancer`) and `util.IsClusterIPSet(service)` are both true. Headless and
`ExternalName` Services get no load balancers; if a Service changes into one of
those, its existing load balancers are deleted.

With network segmentation enabled, each registered network (the default
network and every primary user-defined network) has its own state inside the
one controller. A Service is handled by the network that is primary for its
namespace (`skipServiceForNetwork`). The work queue key is
`<network>|<namespace>/<name>`.

## Steps

### 1. Event to queue

`onServiceAdd`, `onServiceUpdate` and `onServiceDelete` enqueue the Service key
for every registered network that does not skip it. `onEndpointSliceAdd`,
`onEndpointSliceUpdate` and `onEndpointSliceDelete` resolve the owning Service
and enqueue the same key, so Service and EndpointSlice changes converge on one
sync function. Updates with an unchanged `resourceVersion` or a deletion
timestamp are ignored.

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
func (c *Controller) onServiceAdd(obj interface{})
func (c *Controller) onEndpointSliceAdd(obj interface{})
func (c *Controller) syncService(key string) error
```

### 2. Abstract configuration

`buildServiceLBConfigs` (`lb_config.go`) reads the Service and its
EndpointSlices and returns three lists of `lbConfig`, one entry per Service
port and VIP class:

| List | What goes in it |
|------|-----------------|
| `clusterConfigs` | ClusterIPs, plus ExternalIPs and LoadBalancer ingress IPs when `externalTrafficPolicy` is not `Local` — provided no endpoint is host-networked and `internalTrafficPolicy` is not `Local` |
| `templateConfigs` | NodePort, when load balancer groups and templates are in use, `externalTrafficPolicy` is not `Local` and no session-affinity timeout applies |
| `perNodeConfigs` | NodePort that cannot use templates; ExternalIPs and LoadBalancer ingress IPs with `externalTrafficPolicy: Local`; the ClusterIP config when any endpoint is host-networked or `internalTrafficPolicy: Local` |

An endpoint counts as host-networked when its IP is outside the network's pod
subnets (`IsHostEndpoint` in `utils.go`). Endpoint eligibility is described in
[EndpointSlice Synchronization](endpoint-sync.md).

### 3. Concrete load balancers

Three builders expand the configs into `LB` structs, one per protocol:

| Builder | LB name (`Service_<ns>/<name>_<PROTO>_<scope>`) | Attached to |
|---------|--------------------------------------------------|-------------|
| `buildClusterLBs` | `..._cluster` | `Load_Balancer_Group` `clusterLBGroup` |
| `buildTemplateLBs` | `..._node_switch_template_IPv4`, `..._node_router_template_IPv4` (and `IPv6`) | groups `clusterSwitchLBGroup` and `clusterRouterLBGroup` |
| `buildPerNodeLBs` | `..._node_router+switch_<node>`, or separately `..._node_router_<node>`, `..._node_local_router_<node>`, `..._node_switch_<node>` | the node's switch and/or gateway router directly |

Notes on the names:

- The name comes from `makeLBName`. For a user-defined network it is prefixed
  with the network scope (`GetNetworkScopedLoadBalancerName`), as are the group
  names.
- `mergeLBs` joins template or per-node LBs whose protocol, options and rules
  are identical and appends `_merged` to the name.
- `node_router+switch` is used when the switch rules and the router rules for
  a node are identical; otherwise separate LBs are built.
- `node_local_router` holds the `externalTrafficPolicy: Local` VIPs and is the
  only LB with `skip_snat=true`.

If load balancer groups are not available (the OVN schema has no
`Load_Balancer_Group` table), `buildClusterLBs` attaches the cluster LB
directly to the node switches and gateway routers it knows about, and NodePort
always uses per-node LBs.

In the default interconnect deployment each node is its own zone and runs its
own `ovnkube-controller` and NBDB. The node list passed to the builders
contains only the local node (`localNodeInfo`), so "per-node" LBs exist once
per NBDB, for that node.

### 4. How the groups reach switches and routers

The network controller, not the services controller, creates the three groups
(`initLoadBalancerGroups` in `go-controller/pkg/ovn/base_network_controller.go`)
and references them from the topology:

| Logical object | `load_balancer_group` column |
|----------------|------------------------------|
| Node logical switch (Layer 2 UDN: the network's switch) | `clusterLBGroup`, `clusterSwitchLBGroup` |
| Gateway router `GR_<node>` | `clusterLBGroup`, plus `clusterRouterLBGroup` only if the node's gateway config has NodePort enabled |

An LB added to a group therefore applies to every switch or router that
references the group without any per-LB attachment.

### 5. NBDB row contents

`buildLB` (`loadbalancer.go`) turns an `LB` into the NBDB row:

| Column | Value |
|--------|-------|
| `name` | as above |
| `protocol` | `tcp`, `udp` or `sctp` |
| `vips` | `"<vip>:<port>" = "<backend>:<port>,..."`; for template LBs the key and/or value are `^<template>` references |
| `external_ids` | `k8s.ovn.org/kind=Service`, `k8s.ovn.org/owner=<namespace>/<name>`; for user-defined networks also `k8s.ovn.org/network` and `k8s.ovn.org/role` |
| `options:reject` | `true`, unless empty-LB events apply (below) |
| `options:event` | `false`, unless empty-LB events apply |
| `options:skip_snat` | `true` only on `node_local_router` LBs |
| `options:neighbor_responder` | `none` |
| `options:hairpin_snat_ip` | the OVN service hairpin masquerade IPs (`169.254.169.5 fd69::5` with the default masquerade subnets) |
| `options:affinity_timeout` | set for `sessionAffinity: ClientIP` when the timeout is not the maximum (86400) |
| `selection_fields` | `ip_src`, `ip_dst` for `sessionAffinity: ClientIP` with the maximum timeout; otherwise empty |
| `options:template`, `options:address-family` | `true` and `ipv4`/`ipv6` on template LBs |

Empty-LB events: when `--ovn-empty-lb-events` is set and the Service carries an
`*/idled-at` annotation, `lbOpts` sets `reject=false` and `event=true`. During
the unidling grace period `reject=false` is kept. See
[Unidling Controller](../../controllers/ovn-controller/unidling-controller.md).

### 6. Transaction

If the built list equals the cached one (`LoadBalancersEqualNoUUID` against
`alreadyApplied`), nothing is written. Otherwise `EnsureLBs` builds a single
NBDB transaction that:

1. creates or updates the wanted `Load_Balancer` rows (existing rows are
   matched by name and keep their UUID),
2. creates or updates the `Chassis_Template_Var` variables the LBs reference,
3. adds/removes the LBs to/from logical switches, logical routers and groups,
4. deletes LBs previously applied for this Service that are no longer wanted,
   together with their template variables.

```go
// go-controller/pkg/ovn/controller/services/loadbalancer.go
func EnsureLBs(nbClient libovsdbclient.Client, service *corev1.Service, existingCacheLBs []LB, LBs []LB, netInfo util.NetInfo) error
```

On failure the key is requeued with rate limiting up to `maxRetries` (15)
times, then dropped with a warning.

### 7. From NBDB to the datapath

`ovn-northd` turns the load balancers into southbound logical flows for every
switch and router datapath they apply to, and `ovn-controller` turns those into
OpenFlow on `br-int`. That part is OVN, not OVN-Kubernetes code; table numbers
and action names depend on the OVN version.

### 8. Node side

`nodePortWatcher.AddService` runs for the same Service on every node where the
Service's network is active. It only matters for VIPs reachable from outside
the pod network:

- **OpenFlow on the external bridge** (`updateServiceFlowCache`): in shared
  gateway mode, priority-110 flows steer NodePort, ExternalIP and LoadBalancer
  ingress traffic from the physical port to the OVN patch port and the replies
  back. For `externalTrafficPolicy: Local` Services with host-networked
  endpoints on this node, flows DNAT directly to the host instead (both gateway
  modes).
- **nftables** (`getGatewayNFTRules`): map and set elements that DNAT NodePort,
  ExternalIP and LoadBalancer ingress traffic arriving in the host network
  stack, and the `internalTrafficPolicy: Local` host rules.

The node side is only set up when `--nodeport` is enabled
(`config.Gateway.NodeportEnable`). Details per VIP type are in
[NodePort](nodeport-flow.md) and [LoadBalancer](loadbalancer-flow.md).

## Example

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx
  namespace: default
spec:
  type: ClusterIP
  selector:
    app: nginx
  ports:
  - name: http
    protocol: TCP
    port: 80
    targetPort: 8080
```

With pod-network endpoints only, this produces one LB in each zone's NBDB
(example addresses):

```text
name         : "Service_default/nginx_TCP_cluster"
protocol     : tcp
vips         : {"10.96.0.100:80"="10.244.0.5:8080,10.244.1.7:8080"}
external_ids : {"k8s.ovn.org/kind"=Service, "k8s.ovn.org/owner"="default/nginx"}
```

It is a member of `clusterLBGroup` and has no direct switch or router
attachment.

## Inspecting

Run against one node's NBDB (`nb-ovsdb` container of that node's
`ovnkube-node` pod):

```bash
POD=$(kubectl -n ovn-kubernetes get pod -l app=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)

# All LBs owned by a Service
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl find load_balancer 'external_ids:"k8s.ovn.org/owner"="default/nginx"'

# Group membership and which switch/router references which group
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer list load_balancer_group
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer_group list logical_switch <node>
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,load_balancer,load_balancer_group list logical_router GR_<node>

# Template variables used by template LBs
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl list chassis_template_var

# Controller view (verbosity 5 logs the built configs and LBs)
kubectl -n ovn-kubernetes logs $POD -c ovnkube-controller | grep 'default/nginx'
```

Controller metrics: `ovnkube_controller_sync_service_total`,
`ovnkube_controller_sync_service_latency_seconds`,
`ovnkube_controller_requeue_service_total`.

## See Also

- [EndpointSlice Synchronization](endpoint-sync.md)
- [ClusterIP](clusterip-flow.md), [NodePort](nodeport-flow.md), [LoadBalancer](loadbalancer-flow.md)
- [Services Controller](../../controllers/ovn-controller/services-controller.md)
- [Service Traffic Policy](../../design/service-traffic-policy.md)
- [External IP and LoadBalancer Ingress](../../design/external-ip-and-loadbalancer-ingress.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
