# EndpointSlice Synchronization

How backend changes reach the OVN load balancers and the node-side rules.

There is no incremental VIP update. Every EndpointSlice event re-queues the
owning Service, and the sync rebuilds all of that Service's load balancers
from the current Service and the complete set of its EndpointSlices. If the
result equals what was applied before, nothing is written.

## Which EndpointSlices are used

`enqueueServiceForEndpointSlice`
(`go-controller/pkg/ovn/controller/services/services_controller.go`) maps a
slice to a network and a Service:

| Slice | Network | Service name taken from |
|-------|---------|-------------------------|
| Has label `kubernetes.io/service-name` | default network | that label |
| Has annotation `k8s.ovn.org/endpointslice-network` | the named user-defined network | label `k8s.ovn.org/service-name` |
| Neither | ignored | — |

The second kind are mirrored slices created for primary user-defined networks,
carrying the pods' addresses on that network; see
[EndpointSlice Mirror Controller](../../controllers/cluster-manager/endpointslicemirror-cluster.md).
During a sync, `util.GetServiceEndpointSlices` lists the slices with the same
rule, so a Service in a primary-UDN namespace is built from its mirrored
slices only.

`onEndpointSliceUpdate` ignores updates with an unchanged `resourceVersion` or
a deletion timestamp. A slice without a service label is logged at verbosity 5
and skipped until the label appears.

## Which endpoints become backends

`util.GetEndpointsForService` (`go-controller/pkg/util/util.go`) is shared by
the services controller and the node-side `nodePortWatcher`.

1. Slice ports are matched to Service ports by **port name and protocol**.
   Slice ports that match no Service port are dropped.
2. A Service port may map to several target port numbers at once (for example
   during a rolling update that changes the container port); each number is
   kept as a separate entry and all of them end up as backends of the same
   VIP.
3. For each entry, endpoints are filtered by `getSelectedEligibleEndpoints`
   (`go-controller/pkg/util/kube.go`):

```go
// go-controller/pkg/util/kube.go
func getSelectedEligibleEndpoints(endpoints []discovery.Endpoint, service *corev1.Service, condFn func(ep discovery.Endpoint) bool) []discovery.Endpoint
```

| Condition | Result |
|-----------|--------|
| `spec.publishNotReadyAddresses: true` | all endpoints are used |
| At least one endpoint is ready (`conditions.ready` true or unset) | only ready endpoints |
| No endpoint is ready | endpoints that are both serving and terminating (KEP-1669 fallback) |
| None of the above | no backends |

For per-node ("local") endpoint lists the node filter is applied first and the
readiness selection second, so the terminating fallback is evaluated per node.
Local lists are only computed when the Service has `externalTrafficPolicy:
Local` or `internalTrafficPolicy: Local`. Endpoints without `nodeName` never
appear in a local list.

Addresses are split by IP family; an IPv4 VIP only gets IPv4 backends.

## What changes in NBDB

`syncServiceForNetwork` rebuilds the cluster, template and per-node load
balancers (see [Service Creation](service-creation.md)) and compares them with
the `alreadyApplied` cache using `LoadBalancersEqualNoUUID`. On a difference,
`EnsureLBs` applies everything in one transaction.

Effects worth knowing:

- **Backend list**: the `vips` value of each affected LB is replaced.
- **No backends left**: the VIP stays in the LB with an empty backend list.
  With the default `options:reject=true` OVN rejects new connections to it.
- **LB class can change**: the first host-networked endpoint moves the
  ClusterIP config from the cluster-wide LB to per-node LBs (and back when the
  last one goes away). The old LB is deleted in the same transaction that
  creates the new one.
- **Template LBs**: backends that are the same on every node are written
  inline; if a node needs a different list (a host-networked backend on that
  node is replaced by the host masquerade IP on its gateway router), the
  backends become a `Chassis_Template_Var` reference.

The services controller does not flush conntrack entries for removed backends.
Per-node LBs are still written with empty targets when the last endpoint goes
away so that OVN can clean up the connections it tracks for that VIP.

## Node side

`nodePortWatcher` (`go-controller/pkg/node/gateway_shared_intf.go`) handles the
same events through `AddEndpointSlice`, `UpdateEndpointSlice` and
`DeleteEndpointSlice`. Each call recomputes, from all slices of the Service:

- `localEndpoints`: eligible endpoints on this node, per Service port;
- `hasLocalHostNetworkEp`: whether any of them is one of this node's own IPs.

`updateEndpointRules` then:

- rewrites the external-bridge OpenFlow for the Service when it has
  `externalTrafficPolicy: Local` and the host-network state or the local
  host-network endpoints changed;
- replaces the Service's nftables elements when the generated set differs
  (old elements are deleted before new ones are added; a failure marks the
  Service dirty so the next event retries).

`UpdateEndpointSlice` returns early when neither `endpoints` nor `ports` of the
slice changed. If an EndpointSlice event arrives before the Service was seen,
the full Service rules are installed from that event.

The load balancer health check server
(`go-controller/pkg/node/healthcheck_service.go`) also follows EndpointSlices.
For Services with a `healthCheckNodePort` it reports the number of **ready**
local endpoints (`CountLocalReadyEndpointAddresses`); terminating endpoints
may still receive traffic through the fallback above but are not counted.

## Node changes

Backends are not the only input. The services controller tracks, per network
and per node, the switch name, gateway router name, host addresses, gateway
addresses, chassis ID and whether NodePort is enabled (`nodeInfo` in
`node_info.go`). Only the local node's entry is used to build load balancers,
but a change to any tracked node's entry rewrites the local
`NODEIP_IPv4_<n>` / `NODEIP_IPv6_<n>` template variables and re-queues every
Service of that network.

## Checking

```bash
# Default-network slices of a Service
kubectl -n <ns> get endpointslice -l kubernetes.io/service-name=<svc> -o yaml

# Mirrored slices for a primary user-defined network
kubectl -n <ns> get endpointslice -l k8s.ovn.org/service-name=<svc> -o yaml

# Backends currently programmed in one zone
POD=$(kubectl -n ovn-kubernetes get pod -l app=ovnkube-node \
  --field-selector spec.nodeName=<node> -o name)
kubectl -n ovn-kubernetes exec $POD -c nb-ovsdb -- \
  ovn-nbctl --columns=name,vips find load_balancer \
  'external_ids:"k8s.ovn.org/owner"="<ns>/<svc>"'
```

If a backend is missing, compare against the eligibility table: a pod that is
not ready is left out as soon as at least one other endpoint is ready. At
verbosity 5 the controller logs `Global endpoints for <ns>/<svc>` and
`Local endpoints for <ns>/<svc>` with the lists it computed, and
`Skipping no-op change for service` when nothing was written.

## See Also

- [Service Creation](service-creation.md)
- [ClusterIP](clusterip-flow.md), [NodePort](nodeport-flow.md), [LoadBalancer](loadbalancer-flow.md)
- [Services Controller](../../controllers/ovn-controller/services-controller.md)
- [Service Traffic Policy](../../design/service-traffic-policy.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
