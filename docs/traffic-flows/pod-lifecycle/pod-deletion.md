# Pod Deletion Workflow

How the networking of a default-network pod is torn down. As with creation
there are two independent halves, both in the `ovnkube-controller` container
of the `ovnkube-node` pod on the pod's node:

- **CNI DEL** – the container runtime asks the CNI server to remove the OVS
  port and the host end of the veth.
- **Control plane** – the network controller deletes the logical switch port
  (LSP) from the node's NBDB and then releases the pod IPs.

The two are not ordered relative to each other. CNI DEL runs when the
runtime tears down the sandbox; the control-plane cleanup runs when the Pod
object is deleted from the API server or when the pod reaches a completed
phase (`Succeeded`/`Failed`), whichever comes first.

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant RT as container runtime
    participant CS as CNI server (ovnkube-controller)
    participant OVS as OVS br-int
    participant CTL as ovn-controller
    participant OC as network controller (ovnkube-controller)
    participant NB as NBDB

    RT->>CS: CNI DEL (via ovn-k8s-cni-overlay shim)
    CS->>OVS: del-port br-int (host interface)
    CS->>CS: delete host end of veth, clear QoS, flush conntrack
    CTL->>OVS: port gone, release Port_Binding, remove flows
    API->>OC: Pod deleted or completed
    OC->>NB: remove LSP from namespace port group, delete LSP
    OC->>OC: release pod IPs
```

---

## CNI DEL

Code: `go-controller/pkg/cni`.

### Shim

The runtime executes `ovn-k8s-cni-overlay` with `CNI_COMMAND=DEL`.
`Plugin.CmdDel` (`go-controller/pkg/cni/cnishim.go`) builds the request from
its environment and stdin (`newCNIRequest`) and POSTs it as JSON over HTTP
to the CNI server socket `/var/run/ovn-kubernetes/cni/ovn-cni-server.sock`
(`doCNI`).

### Server

`PodRequest.cmdDel` (`go-controller/pkg/cni/cni.go`) looks the pod up; a pod
that no longer exists is not an error. It then calls `UnconfigureInterface`
(`go-controller/pkg/cni/helper_linux.go`). In `--unprivileged-mode` the
server returns the interface info instead and the shim runs
`UnconfigureInterface` itself.

`UnconfigureInterface` does not use the pod annotation to find the port:

- Without network segmentation, or for a secondary attachment, the host
  interface name is recomputed from the sandbox ID (first 15 characters,
  plus `_<pod interface index>` for secondary attachments).
- For the primary interface with network segmentation enabled, every OVS
  interface with `external_ids:sandbox=<sandbox ID>` is removed. This also
  covers the primary user-defined network interface, which gets no DEL of
  its own.

For each host interface `deletePort`:

1. Runs `ovs-vsctl del-port br-int <interface>`. A missing port is not an
   error, and other failures are only logged, so DEL stays idempotent.
2. Deletes the host link (`util.LinkDelete`), which destroys both ends of
   the veth. SR-IOV representors are set down before the port is removed
   and are not deleted.

Afterwards `UnconfigureInterface` clears the pod's bandwidth (QoS) settings
and flushes conntrack entries for the pod IPs taken from the CNI
`prevResult` (`deletePodConntrack`). IPs that are still owned by another pod
of the same live-migrating KubeVirt VM are skipped.

### ovn-controller

With the OVS interface gone, `ovn-controller` releases the Port_Binding
(`chassis` empty, `up` false) and removes the port's flows from `br-int`.
The Port_Binding row itself disappears once the LSP is deleted from NBDB.

---

## Control plane

Code: `go-controller/pkg/ovn/ovn.go`, `go-controller/pkg/ovn/pods.go`,
`go-controller/pkg/ovn/base_network_controller_pods.go`.

The retry framework delivers a delete when the Pod object is removed, and
also treats an update to a completed pod as a delete
(`IsObjectInTerminalState`). `DefaultNetworkController.removePod` →
`removeLocalZonePod` (for a pod on this controller's node) calls
`deleteLogicalPort`. Failures are retried.

`deleteLogicalPort` does, in order:

1. Nothing for host-network pods.
2. `deletePodLogicalPort`: one NBDB transaction that removes the port from
   the namespace port group and deletes the LSP from the node switch. If the
   port is not in the controller's cache (for example after a restart), the
   LSP is looked up in NBDB by name and the IPs are taken from the pod
   annotation; a pod without annotation has nothing to delete.
3. `canCleanupPodIPResources`: checks that the allocator still records these
   IPs as owned by this pod. If another pod owns them now, the function
   stops here so the new owner's state is not touched.
4. Removes IP-keyed state: the per-pod SNAT on the gateway router when
   `config.Gateway.DisableSNATMultipleGWs` is set, and external gateway
   routes for the pod.
5. `releasePodIPs`: returns the IPs to the node switch allocator. This is
   last on purpose, so the addresses cannot be handed to a new pod while the
   old networking still exists. The release is owner-aware and is skipped
   for live-migratable pods whose IPs are not managed by this zone.

The MAC is derived from the IP, so there is nothing separate to release.
Allocation is round-robin, so the freed address is normally not the next
one handed out (see [IPAM Flow](ipam-flow.md)).

After `deleteLogicalPort`, `removeLocalZonePod` removes the pod from network
policy port groups (`deletePodNetworkPolicyMembership`).

---

## Stale logical switch ports

At startup `ovnkube-controller` reconciles the node switch against the pods
that exist: `DefaultNetworkController.syncPods` re-reserves the IPs of
existing pods and then calls `deleteStaleLogicalSwitchPorts`, which deletes
every port on the node's switch that has `external_ids:pod=true` and does
not belong to a current pod. A logical switch port that was left behind is
therefore removed by restarting `ovnkube-controller` on that node; there is
no need to delete it by hand.

On the OVS side, pod ports are created with `other_config:transient=true`
and the next CNI ADD for the same pod removes older OVS ports carrying the
same `iface-id` (see [Network Attachment Process](network-attachment.md)).

---

## Verification

```bash
# OVS port is gone
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- \
  ovs-vsctl --columns=name find interface external_ids:iface-id=<namespace>_<pod>

# LSP is gone from the node's NBDB
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl --columns=name find logical_switch_port name=<namespace>_<pod>

# Port binding is gone from the node's SBDB
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl --columns=logical_port,chassis,up find port_binding logical_port=<namespace>_<pod>

# Controller side: "Deleting pod: <namespace>/<pod>" and
# "Attempting to release IPs for pod: <namespace>/<pod>, ips: ..."
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep <pod>
```

---

## Common Issues

| Symptom | What to look at |
|---------|-----------------|
| Pod stuck in `Terminating` | Pod finalizers and node readiness first; these are Kubernetes-level. For a CNI DEL error, the runtime/kubelet log and the `ovnkube-controller` log on the node (CNI server messages are there; there is no separate CNI server container) |
| OVS port still on `br-int` after the pod is gone | CNI DEL was not run or failed; `ovnkube-controller` log for `Failed to delete pod "<namespace>/<pod>" OVS port` |
| LSP still in NBDB after the pod is gone | `ovnkube-controller` log for `deleteLogicalPort failed for pod`; the delete is retried, and a restart removes stale ports (above) |
| New pods cannot get an IP although pods were deleted | `ovnkube-controller` log for `cannot release IPs of port`; allocator state is rebuilt from pod annotations on restart |

## See Also

- [Pod Creation Workflow](pod-creation.md)
- [Network Attachment Process](network-attachment.md)
- [IPAM Flow](ipam-flow.md)
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
