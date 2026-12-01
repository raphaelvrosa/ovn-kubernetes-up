# BGP Route Advertisement

This page follows a BGP advertisement from the `RouteAdvertisements` object to
the route on the provider network, and shows how traffic for an advertised
network enters and leaves a node. It is a map of which component does what;
the user-facing behaviour, API examples and troubleshooting transcripts are in
[Route Advertisements](../../features/bgp-integration/route-advertisements.md),
which is authoritative.

## What is advertised, and by whom

OVN-Kubernetes does not speak BGP. [FRR-k8s](https://github.com/metallb/frr-k8s)
runs FRR on every node and is configured through `FRRConfiguration` objects.
OVN-Kubernetes generates additional `FRRConfiguration` objects from
`RouteAdvertisements` (RA) objects and adapts the OVN and host data path of the
networks that are advertised.

An RA can advertise two things (`spec.advertisements`,
`go-controller/pkg/crd/routeadvertisements/v1/types.go`):

| Value | Prefixes advertised from a node |
|-------|---------------------------------|
| `PodNetwork` | The node's host subnet for the default network and Layer 3 networks; the whole network subnet for Layer 2 networks |
| `EgressIP` | Each EgressIP currently assigned to that node (`status.items`), as a host route, when the EgressIP selects a namespace served by a selected network |

Only the cluster default network and `ClusterUserDefinedNetworks` can be
selected. Service `LoadBalancer` IPs are **not** advertised by OVN-Kubernetes;
there is no advertisement type for them. If a LoadBalancer implementation that
uses FRR-k8s is installed, its own `FRRConfiguration` objects are merged by
FRR-k8s with the ones described here.

The feature requires interconnect mode and the `enable-route-advertisements`
feature flag.

## Components

| Component | Runs in | Role |
|-----------|---------|------|
| [RouteAdvertisements controller](../../controllers/cluster-manager/routeadvertisements-cluster.md) | `ovnkube-cluster-manager` (pod `ovnkube-control-plane`) | Generates per-node `FRRConfiguration` objects, annotates the selected NADs, sets RA status |
| [Managed BGP controller](../../controllers/cluster-manager/managedbgp-cluster.md) | `ovnkube-cluster-manager` | Only for no-overlay networks with managed routing: creates the base `FRRConfiguration` `ovnk-managed-bgp` and the RAs, see [No-Overlay Mode](../../features/bgp-integration/no-overlay.md) |
| FRR-k8s / FRR | DaemonSet `frr-k8s-daemon`, container `frr` (namespace `frr-k8s-system` in the KinD and Helm setups of this repository) | Merges all `FRRConfiguration` objects that apply to the node, runs the BGP sessions, installs learned routes in the kernel |
| Network controllers | `ovnkube-controller` (pod `ovnkube-node`) | Read the NAD annotations and change SNAT and isolation for advertised networks |
| [Route import controller](../../controllers/ovn-controller/routeimport-controller.md) | `ovnkube-controller` | Copies kernel routes with protocol `bgp` to the network's gateway router |
| Node gateway | `ovnkube-controller` | OVS flows on the external bridge, nftables, ip rules and VRF routes for advertised networks |

## Export workflow

| Step | Who | What |
|------|-----|------|
| 1 | User | Creates one or more `FRRConfiguration` objects that define the BGP peering (and what to receive). They double as templates |
| 2 | User | Creates a `RouteAdvertisements` object selecting networks (`networkSelectors`), nodes (`nodeSelector`), templates (`frrConfigurationSelector`) and a `targetVRF` |
| 3 | RA controller | `generateFRRConfigurations`: for every selected node and every selected template that applies to that node, builds one `FRRConfiguration` containing the template's routers that match the target VRF, with `prefixes` and each neighbor's `toAdvertise` set to the node's prefixes from the table above |
| 4 | RA controller | `updateFRRConfigurations`: deletes obsolete generated objects, then creates or updates the desired ones in the template's namespace |
| 5 | RA controller | `applyNADUpdates`: records on the NADs of the selected networks which RAs select them (`k8s.ovn.org/route-advertisements`) and how the pod network is advertised (`k8s.ovn.org/route-advertisements-intent`) |
| 6 | RA controller | `updateRAStatus`: sets the `Accepted` and `Degraded` conditions and `status.status` |
| 7 | FRR-k8s | Renders the merged FRR configuration on each node; FRR advertises the prefixes over the sessions defined by the template |
| 8 | `ovnkube-controller` on each node | Reacts to the NAD annotations and reconfigures OVN and the host (next sections) |

Generated objects are named `ovnk-generated-<suffix>`, carry the label
`k8s.ovn.org/route-advertisements=<ra name>` and the annotation
`k8s.ovn.org/route-advertisements=<ra name>/<template name>/<node name>`, and
select their node through the `kubernetes.io/hostname` label. They are never
used as templates themselves.

Neighbors addressed by IP are only sent prefixes of the same IP family;
neighbors defined by interface (unnumbered) are sent both families. The
generated object does not configure route reception, except that for
no-overlay networks the pod subnets are added to the neighbors' `toReceive`.

`Accepted=True` means the configuration was requested. FRR applies it
asynchronously, so it does not prove that sessions are up or that routes are
reachable. See
[Acceptance and partial node failures](../../features/bgp-integration/route-advertisements.md#acceptance-and-partial-node-failures)
for the meaning of each condition reason.

Example, taken from the feature documentation (it relies on a template
labelled `use-for-advertisements: default`):

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: default
spec:
  targetVRF: default
  advertisements:
  - PodNetwork
  - EgressIP
  nodeSelector: {}
  frrConfigurationSelector:
    matchLabels:
      use-for-advertisements: default
  networkSelectors:
  - networkSelectionType: DefaultNetwork
```

When `PodNetwork` is advertised the `nodeSelector` must be empty (enforced by
a CEL rule on the CRD): pod subnets have to be advertised from all nodes. An
RA that only advertises `EgressIP` may select a subset of nodes. `EgressIP` is
rejected with `targetVRF: auto` and for Layer 2 networks.

## Import workflow

Route reception is configured by the user in the `FRRConfiguration` templates
(`toReceive`). OVN-Kubernetes only acts once FRR has installed a route:

| Step | Who | What |
|------|-----|------|
| 1 | FRR | Installs the learned route in the kernel with protocol `bgp`: in the main table for the default VRF, in the VRF table of a CUDN otherwise |
| 2 | Route import controller | Receives the netlink update and reconciles the network that maps to that table |
| 3 | Route import controller | Creates a `Logical_Router_Static_Route` on the network's gateway router of the local node (`GR_<node>` for the default network) with `external_ids` `k8s.ovn.org/owner-controller=RouteImport`; removes it when the kernel route goes away |

In local gateway mode pod egress traffic is routed by the host, so it uses the
kernel routes directly. The gateway router routes matter for shared gateway
mode.

## Data path of an advertised network

Advertising a pod network changes two things on every node: north-south
ingress traffic addressed to pod IPs must be accepted, and pod egress traffic
must leave with the pod IP as source.

### Ingress: provider network to pod

Example: the default network is advertised, node `ovn-worker` owns the host
subnet `10.244.1.0/24` and the provider router learned that prefix from it.

| Step | Where | Shared gateway | Local gateway |
|------|-------|----------------|---------------|
| 1 | Provider router | Routes the packet for `10.244.1.5` to `ovn-worker` (BGP route) | same |
| 2 | External bridge, table 0 | Flow with priority 300 matching `nw_dst=10.244.1.0/24` from the physical port outputs to the network's patch port | Flow with priority 300 outputs to `LOCAL` (the host) |
| 3 | | Gateway router → `ovn_cluster_router` → node switch | Host routing sends it to the management port (`ovn-k8s-mp0`; for a CUDN an ip rule `from all to <subnet>` with priority 2000 selects the network's VRF table first) |
| 4 | Pod | Receives the packet; destination was never translated | same |

No DNAT is involved: the destination is the pod IP end to end.

### Egress: pod to provider network

| Step | Where | What |
|------|-------|------|
| 1 | Pod | Sends to an external destination |
| 2 | Shared gateway: gateway router | The SNAT to the node IP is conditional for an advertised network: it only matches destinations in the cluster node IPs address set, so only pod-to-node traffic is still SNATed. Everything else leaves with the pod IP. The next hop comes from the gateway router routes, including the imported BGP routes |
| 2 | Local gateway: host | The masquerade rule in nftables chain `ovn-kube-pod-subnet-masq` (table `inet ovn-kubernetes`) gets the extra condition `ip daddr @remote-node-ips-v4` / `ip6 daddr @remote-node-ips-v6`, with the same effect. The host routes the packet using the kernel routes installed by FRR |
| 3 | Provider network | Sees the pod IP as source and routes replies back with the advertised prefix |

EgressIP SNAT is not changed by route advertisement. Advertising an EgressIP
only makes the provider network route that address to the node it is assigned
to; how the address is applied to traffic is described in
[EgressIP Traffic Flow](../egress-traffic/egressip-traffic.md). The EgressIP is
announced over the sessions of the selected templates even when it is assigned
to a different interface than the one those sessions use, in which case the
advertisement is not useful.

### Isolation of advertised CUDNs

CUDNs advertised into the same VRF stay isolated from each other: traffic from
one CUDN to another CUDN's subnet leaves towards the provider network and, if
it is routed back, is dropped. On the host this is done by the nftables chain
`udn-bgp-drop` and the sets `advertised-udn-subnets-v4`/`-v6`; in OVN by ACLs
owned by the default network controller (`go-controller/pkg/ovn/udn_isolation.go`).
Setting `advertised-udn-isolation-mode` to `loose` allows the routed-back
traffic. Details are in
[CUDN isolation](../../features/bgp-integration/route-advertisements.md#cudn-isolation).

For VRF-Lite (an RA whose target VRF is the network's own VRF; local gateway
mode only) and EVPN see the feature pages
[Route Advertisements](../../features/bgp-integration/route-advertisements.md)
and [EVPN](../../features/bgp-integration/evpn.md).

## What happens when things move

OVN-Kubernetes sets no BGP timers. How fast a peer notices a dead node depends
on the session parameters in the user's `FRRConfiguration` templates and on
the peer.

- **Node goes away**: its BGP sessions drop and its peers withdraw the routes
  learned from it. A node's host subnet belongs to that node only, so nothing
  is re-advertised elsewhere. When the Node object is deleted or stops being
  selected, the RA controller deletes its generated `FRRConfiguration` objects.
- **EgressIP moves to another node**: the EgressIP reassignment itself is done
  by the EgressIP controllers. The RA controller watches EgressIPs
  (`reconcileEgressIPs`), removes the address from the old node's generated
  objects (`withdrawMovedEgressIPs`) and only then publishes it in the new
  node's object. If that withdrawal fails, the new advertisement is held back
  and the RA reports `Degraded`.
- **Network or template changes**: any change to RAs, templates, NADs, nodes,
  EgressIPs or namespaces requeues the affected RAs and the generated objects
  are recomputed.

## Verification

```bash
# RA status (short name: ra)
kubectl get ra
kubectl get ra <name> -o jsonpath='{.status.conditions}'

# FRRConfigurations generated for an RA
kubectl get frrconfiguration -A -l k8s.ovn.org/route-advertisements=<ra name>

# Annotations written on a selected network's NAD
kubectl get net-attach-def -n <namespace> <nad> -o jsonpath='{.metadata.annotations}'

# FRR-k8s result per node, and the FRR daemon itself
kubectl get frrnodestates
kubectl exec -n frr-k8s-system <frr-k8s-daemon-pod> -c frr -- vtysh -c "show bgp summary"
kubectl exec -n frr-k8s-system <frr-k8s-daemon-pod> -c frr -- vtysh -c "show bgp ipv4"

# Routes learned over BGP in the node's kernel (add "vrf <name>" for a CUDN)
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- ip route show proto bgp

# The same routes imported into the gateway router
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl lr-route-list GR_<node>

# Ingress flows for advertised subnets (breth0 is the external bridge name in KinD)
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- \
  ovs-ofctl dump-flows breth0 table=0 | grep priority=300

# Host SNAT and isolation rules
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- \
  nft list table inet ovn-kubernetes
```

Worked examples with output are in the
[troubleshooting section](../../features/bgp-integration/route-advertisements.md#troubleshooting)
of the feature documentation.

## See Also

- [Route Advertisements](../../features/bgp-integration/route-advertisements.md) - feature documentation
- [No-Overlay Mode](../../features/bgp-integration/no-overlay.md) and [EVPN](../../features/bgp-integration/evpn.md)
- [RouteAdvertisements CRD](../../api-reference/crds/routeadvertisements.md)
- [EgressIP Traffic Flow](../egress-traffic/egressip-traffic.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
