# C4: Service Load Balancing Code Diagram

> **Level**: Code (C4) - how the services controller turns a Service into OVN load balancers

Kubernetes Services are implemented with OVN `Load_Balancer` rows. The services controller
in every `ovnkube-controller` watches Services and EndpointSlices and writes the load
balancers into its own zone's Northbound database, so each zone can load balance without
involving another zone.

This page follows the code path in `go-controller/pkg/ovn/controller/services/`. For
behaviour see [Service Creation Workflow](../../../design/service-creation-workflow.md) and
[Service Traffic Policy](../../../design/service-traffic-policy.md); for the controller see
[Services Controller](../../../controllers/ovn-controller/services-controller.md).

---

## What a Service Becomes

A Service does not map to one load balancer. `buildServiceLBConfigs()` in
`go-controller/pkg/ovn/controller/services/lb_config.go` sorts each Service port into up to
three kinds of configuration:

| Kind | Used for | Attached through |
|------|----------|------------------|
| **Cluster-wide** | Cluster IPs, plus external IPs and load balancer ingress IPs unless `externalTrafficPolicy: Local` | The load balancer group `clusterLBGroup` |
| **Template** | NodePorts of a plain NodePort service (no `externalTrafficPolicy: Local`, no affinity timeout), when template support is on | The groups `clusterSwitchLBGroup` and `clusterRouterLBGroup` |
| **Per-node** | NodePorts that cannot use templates; external IPs and ingress IPs with `externalTrafficPolicy: Local`; cluster IPs of services with host-network endpoints or `internalTrafficPolicy: Local` | Directly to the node switch and gateway router |

Cluster-wide load balancers are identical in every zone. Per-node ones differ per node
because the VIP is the node's own address (NodePort) or because the backends must be filtered
to local endpoints or rewritten for host-network endpoints.

### Load balancer groups

The default network controller creates three `Load_Balancer_Group` rows at startup
(`initLoadBalancerGroups()` in `go-controller/pkg/ovn/base_network_controller.go`) and
references them from the logical switches and routers it builds:

| Group | Referenced by |
|-------|---------------|
| `clusterLBGroup` | Node switches and gateway routers |
| `clusterSwitchLBGroup` | Node switches |
| `clusterRouterLBGroup` | Gateway routers, when NodePort is enabled in the node's gateway configuration |

Adding a load balancer to a group therefore applies it to every switch or router that
references the group, with a single row update. User-defined networks get their own groups
with network-scoped names (`GetNetworkScopedLoadBalancerGroupName()`).

If the running OVN has no `Load_Balancer_Group` table the controller falls back to listing the
node switch and gateway router on each load balancer.

### Names and ownership

`makeLBName()` names a load balancer `Service_<namespace>/<name>_<protocol>_<scope>`, with one
load balancer per protocol. The scopes:

| Scope | Built by |
|-------|----------|
| `cluster` | `buildClusterLBs()` |
| `node_switch_template_IPv4`, `node_switch_template_IPv6`, `node_router_template_IPv4`, `node_router_template_IPv6` | `buildTemplateLBs()` |
| `node_router+switch_<node>`, `node_router_<node>`, `node_switch_<node>`, `node_local_router_<node>` | `buildPerNodeLBs()` |

`node_router+switch_<node>` is used when the switch and the router need the same rules;
otherwise they get separate load balancers. `node_local_router_<node>` carries the
`externalTrafficPolicy: Local` rules and has `skip_snat` set.

Every load balancer carries `external_ids` `k8s.ovn.org/kind=Service` and
`k8s.ovn.org/owner=<namespace>/<name>`; for a user-defined network also the network name and
role (`getExternalIDsForLoadBalancer()`).

### Only the local node

`syncServiceForNetwork()` passes `buildPerNodeLBs()` and `buildTemplateLBs()` the node
information of the local node only (`state.nodeInfo`). A zone therefore holds the
cluster-wide load balancers plus the per-node and template ones of its own node, not those of
the other nodes.

---

## Sequence

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant C as services.Controller<br/>(each zone)
    participant Q as Work queue
    participant NB as Local NB database

    API->>C: Service added: onServiceAdd()
    C->>Q: One key per registered network
    API->>C: EndpointSlice added: onEndpointSliceAdd()
    C->>Q: Key of the owning Service for the slice's network

    Q->>C: syncService(key)
    C->>C: syncServiceForNetwork()
    C->>C: buildServiceLBConfigs()
    C->>C: buildClusterLBs(), buildTemplateLBs(), buildPerNodeLBs()
    alt same as the last applied set
        C->>C: Nothing to do
    else changed
        C->>NB: EnsureLBs(): one transaction
    end
```

A Service that has no endpoints yet still gets its load balancers, with empty backend lists.

---

## Code

### Event handlers and queue

**File**: `go-controller/pkg/ovn/controller/services/services_controller.go` (type `Controller`).

```go
func (c *Controller) onServiceAdd(obj interface{})
func (c *Controller) onEndpointSliceAdd(obj interface{})
func (c *Controller) syncService(key string) error
```

One controller instance serves the default network and every user-defined network of the
zone. Networks are registered with `RegisterNetwork()`, and queue keys carry the network name
(`scopedServiceQueueKey()`). Service events are queued once per registered network;
`skipServiceForNetwork()` then drops the key in the networks the Service's namespace does not
belong to. EndpointSlice events go through `enqueueServiceForEndpointSlice()`, which queues
the owning Service for the slice's network.

`syncService()` parses the key, takes the network's lock and calls `syncServiceForNetwork()`.

### `syncServiceForNetwork()`

```go
func (c *Controller) syncServiceForNetwork(state *networkState, key string) error
```

1. Reads the Service from the lister. If it is gone, or is of a type without a cluster IP
   (headless, ExternalName), it deletes the load balancers recorded for the key by calling
   `EnsureLBs()` with an empty wanted list.
2. Collects the Service's EndpointSlices for this network with
   `util.GetServiceEndpointSlices()`.
3. Calls `buildServiceLBConfigs()` and the three `build*LBs()` functions.
4. Compares the result with what it applied last time for this key (`state.alreadyApplied`,
   `LoadBalancersEqualNoUUID()`). Only if it differs does it call `EnsureLBs()` and remember
   the new set.

`state.alreadyApplied` is the controller's record of what is in OVN. At startup the repair
code in `go-controller/pkg/ovn/controller/services/repair.go` removes load balancers of
Services that no longer exist.

### `EnsureLBs()`

**File**: `go-controller/pkg/ovn/controller/services/loadbalancer.go`. There is no load
balancer manager type; these are package-level functions on the `LB` struct.

```go
func EnsureLBs(nbClient libovsdbclient.Client, service *corev1.Service, existingCacheLBs []LB, LBs []LB, netInfo util.NetInfo) error
```

Builds one Northbound transaction that creates or updates the wanted load balancers, adds
them to and removes them from switches, routers and groups according to the difference with
the cached ones, and deletes cached load balancers that are no longer wanted.

### `buildLB()`

Translates an `LB` into the Northbound row. The options it always sets:

| Option | Value |
|--------|-------|
| `reject` | `true` unless the Service is idled or in its unidling grace period (only with empty load balancer events enabled) |
| `event` | `true` for idled Services, so that OVN reports traffic to a load balancer with no backends; see [Unidling Controller](../../../controllers/ovn-controller/unidling-controller.md) |
| `skip_snat` | `true` on the `externalTrafficPolicy: Local` router load balancers |
| `neighbor_responder` | `none` |
| `hairpin_snat_ip` | The service hairpin masquerade IPs; see [Masquerade IPs](../../../design/masquerade-ips.md) |

Template load balancers additionally get `template=true` and `address-family`.

`vips` maps `<vip>:<port>` to a comma-separated list of `<backend>:<port>`.

### Session affinity

For `sessionAffinity: ClientIP`, `buildLB()` sets the option `affinity_timeout` to the
configured timeout. The exception is the Kubernetes maximum
(`MaxClientIPServiceAffinitySeconds`): then no timeout is set and `selection_fields` becomes
`ip_src`, `ip_dst`, so that OVN hashes on the address pair instead of tracking affinity.

A NodePort service with an affinity timeout does not use template load balancers.

### Templates

Template load balancers use OVN chassis template variables: one load balancer whose VIP and
backends are variables that each chassis expands to its own values. They are used when
`enable-svc-template-support` is set and the Northbound schema has `Chassis_Template_Var`
(`configureSvcTemplateSupport()` in
`go-controller/pkg/controllermanager/controller_manager.go`), and only for the default
network; user-defined networks register with `UseTemplates: false`.

---

## Example

A ClusterIP Service `my-namespace/my-service` with cluster IP `10.96.0.100`, port 80,
target port 8080 and three pod backends produces one row in every zone (addresses are
examples):

```
Load_Balancer
    name         : "Service_my-namespace/my-service_TCP_cluster"
    protocol     : tcp
    vips         : {"10.96.0.100:80"="10.244.0.5:8080,10.244.1.5:8080,10.244.2.5:8080"}
    external_ids : {"k8s.ovn.org/kind"=Service, "k8s.ovn.org/owner"="my-namespace/my-service"}
```

and its UUID in the `load_balancer` column of `clusterLBGroup`. Changing the Service to
`type: NodePort` adds, in each zone, either the template load balancers for the Service's address families or a
`node_router+switch_<node>` load balancer whose VIPs are that node's addresses with the
node port.

---

## Beyond the Northbound Database

- `ovn-northd` and `ovn-controller` turn the load balancers into flows on `br-int`. That is
  native OVN behaviour and is not described here.
- Traffic that arrives at, or starts from, the host needs additional handling outside OVN:
  per-Service OpenFlow on the external bridge and nftables rules in the table
  `inet ovn-kubernetes`. These are programmed by the node port watcher in
  `go-controller/pkg/node/gateway_shared_intf.go`, not by the services controller. See
  [C3: Node](../components/node.md#what-is-programmed-where) and
  [External IP and LoadBalancer Ingress](../../../design/external-ip-and-loadbalancer-ingress.md).
- For user-defined networks the default EndpointSlices do not carry the right addresses; the
  controller uses the mirrored slices created by the cluster manager's
  [EndpointSlice Mirror](../../../controllers/cluster-manager/endpointslicemirror-cluster.md)
  controller.

Packet walks: [ClusterIP](../../../traffic-flows/service-loadbalancing/clusterip-flow.md),
[NodePort](../../../traffic-flows/service-loadbalancing/nodeport-flow.md),
[LoadBalancer](../../../traffic-flows/service-loadbalancing/loadbalancer-flow.md).

---

## Troubleshooting

```bash
# Load balancers of one Service in a zone
kubectl -n ovn-kubernetes exec <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find Load_Balancer 'external_ids:"k8s.ovn.org/owner"="my-namespace/my-service"'

# Load balancer groups and what references them
kubectl -n ovn-kubernetes exec <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl list Load_Balancer_Group
```

Compare the `vips` column with the Service's EndpointSlices. Remember that the per-node load
balancers of a node exist only in that node's zone.

---

## References

- **Parent**: [C3: OVN Controller](../components/ovn-controller.md)
- [Services Controller](../../../controllers/ovn-controller/services-controller.md)
- [Service Creation Workflow](../../../design/service-creation-workflow.md),
  [Service Traffic Policy](../../../design/service-traffic-policy.md)
- [ovn-nb(5)](https://man7.org/linux/man-pages/man5/ovn-nb.5.html), `Load_Balancer` table

<!-- code-validated: d1130b92a 2026-12-02 -->
