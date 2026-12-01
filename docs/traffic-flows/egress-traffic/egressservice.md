# EgressService Traffic Flow

> **Architecture Mode**: Interconnect (one zone per node)
> **Purpose**: Show how the egress traffic of a LoadBalancer Service's endpoints is steered and SNATed by EgressService

The user-facing behaviour, the full NBDB/host walk-through and a MetalLB example are in [Egress Service](../../features/cluster-egress-controls/egress-service.md). This page summarizes the datapath and maps it to the code.

---

## Overview

An `EgressService` is namespaced and must have the same name and namespace as a `LoadBalancer` Service. It affects only traffic from the Service's endpoint pods to destinations outside the cluster; pod-to-pod, pod-to-service and pod-to-node traffic is not changed.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api      # must match the name and namespace of the LoadBalancer Service
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP  # Or: Network
  nodeSelector:
    matchLabels:
      egress-zone: us-east-1a
```

**Spec fields**:
- **sourceIPBy**:
  - `LoadBalancerIP`: Use Service's LoadBalancer external IP as source
  - `Network`: No IP is allocated and no SNAT to the LoadBalancer IP is done; the source IP is set by the masquerade rules of the host network the traffic leaves through (typically the IP of the outgoing node interface)
- **nodeSelector** (optional): Restrict the nodes that can be selected to handle the service's traffic (applies when `sourceIPBy: LoadBalancerIP`)
- **network** (optional): Host routing table (e.g. a VRF) used for the service's egress traffic and the corresponding ingress replies

**Status**: `status.host` is the name of the selected node, `ALL` for `sourceIPBy: Network`, or empty when no node is allocated.

Three controllers cooperate:

| Component | Code | Role |
|-----------|------|------|
| `ovnkube-cluster-manager` | `go-controller/pkg/clustermanager/egressservice/` | Selects the node, writes `status.host`, labels the node |
| `ovnkube-controller` (per zone) | `go-controller/pkg/ovn/controller/egressservice/` | Reroute logical router policies on the cluster router |
| `ovnkube-node` | `go-controller/pkg/node/controllers/egressservice/` | nftables SNAT and `ip rule` entries on the host |

No OVN NAT is created for an EgressService and the gateway router is not involved: the traffic leaves OVN through the selected node's management port and is routed and SNATed by the host network stack.

---

## Node Selection (cluster-manager)

`Controller.syncEgressService` in `egressservice_cluster.go`:

1. If `sourceIPBy` is `Network`, no node is selected. `status.host` is set to `ALL` (`types.EgressServiceNoSNATHost`) in local gateway mode; in shared gateway mode an error is logged and the host is left empty.
2. If the Service has no LoadBalancer ingress IP, or no eligible endpoints (`backendNodesFor`), `status.host` is cleared.
3. Otherwise `spec.nodeSelector` is used. When the Service has `externalTrafficPolicy: Local` a `kubernetes.io/hostname In <endpoint nodes>` requirement is appended. `selectNodeFor` picks a ready matching node with no allocations, or else the non-draining matching node with the fewest allocations.
4. `status.host` is set to the node (`setEgressServiceHost`) and the node is labelled `egress-service.k8s.ovn.org/<svc-namespace>-<svc-name>: ""` (`labelNodeForService`).

```go
// go-controller/pkg/clustermanager/egressservice/egressservice_cluster_node.go
func (c *Controller) selectNodeFor(selector labels.Selector) (*nodeState, error)
```

Nodes holding allocations are health-checked with the EgressIP health client (`checkNodesReachability`). A node that is unreachable, not ready, deleted, or no longer matches the selector loses its services: the label and `status.host` are cleared and the services are requeued so another node is selected.

OVN-Kubernetes does not add the LoadBalancer IP to any interface and does not announce it. The LoadBalancer provider must attract ingress traffic for the Service only to the labelled node, otherwise replies to SNATed connections arrive on a node without the conntrack entry.

---

## Steering in OVN (ovnkube-controller)

`Controller.syncEgressService` in `egressservice_zone.go` does nothing (and removes existing configuration) when `status.host` is empty or `ALL`, the Service is missing, or it has no ingress IP. Otherwise it computes the endpoints with `allEndpointsFor`:

```go
// go-controller/pkg/ovn/controller/egressservice/egressservice_zone_service.go
func (c *Controller) allEndpointsFor(svc *corev1.Service) (
    v4LocalEndpoints, v6LocalEndpoints, v4RemoteEndpoints, v6RemoteEndpoints sets.Set[string],
    err error)
```

Endpoint readiness is not checked. An endpoint address is only used if it is the status IP of a non-host-networked pod in the Service's namespace that runs on the endpoint's `nodeName` (`util.EgressServicePodIPs`). Endpoints are split into those on nodes of the local zone and those on remote zones.

For each endpoint a reroute logical router policy is created on the cluster router (`createOrUpdateLogicalRouterPoliciesOps`):

| Field | Value |
|-------|-------|
| `priority` | 101 (`types.EgressSVCReroutePriority`) |
| `match` | `ip4.src == <endpoint IP>` / `ip6.src == <endpoint IP>` |
| `action` | `reroute` |
| `nexthops` | one IP, see below |
| `external_ids` | `EgressSVC=<namespace>/<name>` (local endpoints) or `EgressSVC=<namespace>/<name>:ic` (remote endpoints) |

| Selected node | Endpoint | Policy in this zone |
|---------------|----------|---------------------|
| In local zone | In local zone | next hop = selected node's management port IP |
| In local zone | In remote zone | next hop = selected node's management port IP, `:ic` key |
| In remote zone | In local zone | next hop = selected node's transit switch IP |
| In remote zone | In remote zone | none |

So with one zone per node, the endpoint's zone sends the packet over the transit switch to the selected node's zone, and the selected node's zone has an `:ic` policy that reroutes it to the management port.

The IPs of local endpoints are also added to the `egresssvc-served-pods` address set (`EgressServiceServedPodsAddrSetName`). The priority 102 (`types.DefaultNoRereoutePriority`) allow policies shared with EgressIP use this address set so that pod-to-node-IP traffic is not rerouted; the other 102 policies exempt pod-to-pod and pod-to-join-subnet traffic.

```bash
# On the zone of an endpoint or of the selected node
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=priority,match,action,nexthops,external_ids \
  find Logical_Router_Policy priority=101

kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find Address_Set external_ids:name=egresssvc-served-pods
```

---

## Host Configuration (ovnkube-node)

`Controller.syncEgressService` in `egressservice_node.go` configures a service when `shouldConfigureEgressSVC` is true: `status.host` is this node or `ALL`, and the Service is a LoadBalancer with an ingress IP.

**SNAT** (only when `status.host` is this node). The controller owns the chain `egress-services` in table `inet ovn-kubernetes` (type nat, hook postrouting, SNAT priority):

```text
mark == 0x3f0 return                               # comment "DoNotSNAT"
snat to ip saddr map @egress-service-snat-v4
snat to ip6 saddr map @egress-service-snat-v6
```

Each map element is `<endpoint IP> : <LoadBalancer ingress IP>` with the service key `<namespace>/<name>` as comment. All endpoints of the service are added, whichever node they run on. Only the address family rules for the cluster's IP families are created.

**ip rules** (only when `spec.network` is set). For every endpoint IP and every ClusterIP of the Service:

```text
ip rule add prio 5000 from <IP> table <spec.network>
```

When the Service has `externalTrafficPolicy: Local`, a rule `from <host ETP-local masquerade IP> sport <nodePort> table <spec.network>` is added per node port so that replies to ingress traffic use the same table. When `status.host` is `ALL` only endpoints running on this node are considered and no SNAT elements are written.

```bash
# On the selected node
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- \
  nft list chain inet ovn-kubernetes egress-services
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- \
  nft list map inet ovn-kubernetes egress-service-snat-v4
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller -- \
  ip rule show priority 5000
```

---

## Packet Flow (`sourceIPBy: LoadBalancerIP`)

Example values: endpoint pod `10.244.1.6` on `node2`, selected node `node1`, LoadBalancer ingress IP `203.0.113.20`, external destination `198.51.100.50`.

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | Pod on node2 | 10.244.1.6 | 198.51.100.50 | Pod sends to its default gateway |
| 2 | Cluster router, node2 zone | 10.244.1.6 | 198.51.100.50 | Priority 101 policy reroutes to node1's transit switch IP |
| 3 | Transit switch (Geneve to node1) | 10.244.1.6 | 198.51.100.50 | |
| 4 | Cluster router, node1 zone | 10.244.1.6 | 198.51.100.50 | Priority 101 `:ic` policy reroutes to node1's management port IP |
| 5 | node1 host, `ovn-k8s-mp0` | 10.244.1.6 | 198.51.100.50 | Host routing (table `spec.network` if set) |
| 6 | node1 host, nftables `egress-services` | **203.0.113.20** | 198.51.100.50 | SNAT from the map |
| 7 | node1 egress interface | 203.0.113.20 | 198.51.100.50 | Interface chosen by the host routing table |

If the endpoint runs on the selected node, steps 2-4 collapse into one policy that reroutes directly to the management port.

The reply is addressed to the LoadBalancer IP and must arrive on node1. The host conntrack entry created in step 6 reverses the SNAT and the host routes the packet to the pod through `ovn-k8s-mp0` and the cluster router.

Because the SNAT is installed by `ovnkube-node` independently of the OVN policies, traffic can briefly reach the selected node before its SNAT element exists and leave with the pod IP; see "Dealing with non SNATed traffic" in the feature page.

---

## `sourceIPBy: Network`

- `status.host` is `ALL`; no node is selected and the node label is not set.
- `ovnkube-controller` creates no logical router policies; traffic leaves through each endpoint's own node as usual.
- Each `ovnkube-node` adds the priority 5000 `ip rule` entries for its local endpoints (and the Service ClusterIPs) when `spec.network` is set, and no SNAT elements.
- The source IP is whatever the masquerade rules of that host network produce.
- Local gateway mode only. In shared gateway mode cluster-manager logs `Using SourceIPBy=Network is not supported on Shared gateway mode` and leaves the host empty.
- The Service must still be type `LoadBalancer` with an ingress IP for `ovnkube-node` to configure it.

---

## Interaction with EgressIP

EgressIP reroute policies on the cluster router use priority 100 (`types.EgressIPReroutePriority`), EgressService policies use 101. For a pod selected by an EgressIP that is also an endpoint of an EgressService with `sourceIPBy: LoadBalancerIP`, the EgressService policy wins and the traffic leaves with the LoadBalancer IP.

---

## Troubleshooting

```bash
# Selected node and label
kubectl get egressservice -n <namespace> <name> -o jsonpath='{.status.host}'
kubectl get nodes -l egress-service.k8s.ovn.org/<namespace>-<name>=

# Service must be a LoadBalancer with an ingress IP
kubectl get svc -n <namespace> <name> -o jsonpath='{.status.loadBalancer.ingress}'
```

| Symptom | Check |
|---------|-------|
| `status.host` empty | Service has no ingress IP or no eligible endpoints; no ready node matches `nodeSelector` (cluster-manager returns `no suitable node for selector`); `sourceIPBy: Network` in shared gateway mode |
| Traffic leaves with the node IP | No priority 101 policy for the pod IP in the pod's zone: the EndpointSlice endpoint has no `nodeName`, or its address is not a pod IP of the Service's namespace |
| Traffic leaves with the pod IP | Element missing from `egress-service-snat-v4`/`-v6` on the selected node |
| Replies are lost | Ingress for the LoadBalancer IP is not attracted exclusively to the labelled node |
| Traffic uses the wrong interface | `ip rule show priority 5000` and `ip route show table <spec.network>` on the node |

---

## See Also

- [Egress Service feature](../../features/cluster-egress-controls/egress-service.md)
- [EgressService CRD](../../api-reference/crds/egressservice.md)
- [EgressService Cluster Controller](../../controllers/cluster-manager/egressservice-cluster.md)
- [EgressService Zone Controller](../../controllers/ovn-controller/egressservice-zone-controller.md)
- [EgressService Node Controller](../../controllers/node/egressservice-node-controller.md)
- [EgressIP Traffic Flow](egressip-traffic.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
