# Pod Lifecycle Traffic Flows

This section follows a pod on the default network from creation to deletion
in the default interconnect deployment (one OVN zone per node). The upstream
design page [Pod Creation Workflow](../../design/pod-creation-workflow.md) is
the authoritative description of the creation path; the pages here add the
code entry points, the IPAM details and the deletion path.

| Page | What it covers |
|------|----------------|
| [Pod Creation Workflow](pod-creation.md) | Control plane (IP allocation, pod annotation, logical switch port) and CNI ADD, in order |
| [Network Attachment Process](network-attachment.md) | What CNI ADD does on the node: veth, pod netns, OVS port, wait for `ovn-installed` |
| [IPAM Flow](ipam-flow.md) | Node subnet allocation by the cluster manager, per-pod IP and MAC allocation by `ovnkube-controller` |
| [Pod Deletion Workflow](pod-deletion.md) | CNI DEL, logical switch port removal, IP release, stale port cleanup |

## Who does what

| Component | Where it runs | Role in the pod lifecycle |
|-----------|---------------|---------------------------|
| Cluster manager | `ovnkube-cluster-manager` container, `ovnkube-control-plane` pod | Allocates each node's subnet and writes `k8s.ovn.org/node-subnets` |
| Network controller | `ovnkube-controller` container, `ovnkube-node` pod | Watches pods, allocates IP/MAC, writes `k8s.ovn.org/pod-networks`, creates and deletes the logical switch port in the local NBDB |
| CNI server | same `ovnkube-controller` container (node side of the same process) | Serves CNI ADD/DEL on `/var/run/ovn-kubernetes/cni/ovn-cni-server.sock`, plumbs the veth and the OVS port |
| CNI shim | `ovn-k8s-cni-overlay` binary on the host | Invoked by the container runtime, forwards the request to the CNI server |
| `ovn-northd`, `ovn-controller` | containers of the same name in `ovnkube-node` | Turn the logical switch port into flows on `br-int`, bind the port and set `ovn-installed` |

There is no separate CNI server container: CNI server messages are in the
`ovnkube-controller` container log.

## Order of events

Creation:

1. The pod is scheduled; `ovnkube-controller` on that node allocates the IP
   and MAC, writes the pod annotation and creates the logical switch port
   `<namespace>_<pod>` on the node's logical switch.
2. The container runtime creates the sandbox and calls CNI ADD.
3. The CNI server waits for the pod annotation, creates the veth pair,
   configures the pod namespace and adds the host end to `br-int` with
   `external_ids:iface-id=<namespace>_<pod>`.
4. `ovn-controller` binds the port and sets `external_ids:ovn-installed=true`
   on the OVS interface; CNI ADD returns.

Steps 1 and 2 are independent and can happen in either order; the pod
annotation is the synchronisation point.

Deletion:

1. The container runtime calls CNI DEL; the CNI server removes the OVS port
   and deletes the host end of the veth.
2. When the Pod object is deleted, or the pod reaches a completed phase,
   `ovnkube-controller` deletes the logical switch port and then releases
   the pod IPs.

## Quick reference

In the commands below `<ovnkube-node-pod>` is the `ovnkube-node` pod running
on the pod's node (`kubectl get pods -n ovn-kubernetes -o wide`).

```bash
# Pod annotation written by ovnkube-controller
kubectl get pod <pod> -n <namespace> \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# Node subnet written by the cluster manager
kubectl get node <node> \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-subnets}'

# Logical switch port in the node's NBDB
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl list logical_switch_port <namespace>_<pod>

# Port binding in the node's SBDB
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl find port_binding logical_port=<namespace>_<pod>

# OVS interface of the pod
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- \
  ovs-vsctl --columns=name,external_ids find interface \
  external_ids:iface-id=<namespace>_<pod>

# Controller and CNI server log
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller

# Port binding and flow installation log
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller
```

## Troubleshooting entry points

| Symptom | First check | Details |
|---------|-------------|---------|
| Pod stuck in `ContainerCreating`, no `k8s.ovn.org/pod-networks` annotation | `ovnkube-controller` log for the pod; node has `k8s.ovn.org/node-subnets` | [Pod Creation](pod-creation.md#common-issues), [IPAM](ipam-flow.md#subnet-exhaustion) |
| Pod stuck in `ContainerCreating`, annotation present | OVS interface exists but has no `ovn-installed`; `ovn-controller` log | [Pod Creation](pod-creation.md#common-issues) |
| Pod running but unreachable | Port binding `up`, pod routes, gateway neighbour entry | [Network Attachment](network-attachment.md#common-issues) |
| Logical switch port left behind | Restart of `ovnkube-controller` removes stale pod ports | [Pod Deletion](pod-deletion.md#stale-logical-switch-ports) |

## See Also

- [Pod Creation Workflow (design)](../../design/pod-creation-workflow.md)
- [Traffic Flows (design)](../../design/traffic-flows.md)
- [Pod Traffic Flows](../pod-traffic/index.md)
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md)
- [Network Cluster Controller](../../controllers/cluster-manager/default-network-cluster.md)
- [Default Node Network Controller](../../controllers/node/default-node-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
