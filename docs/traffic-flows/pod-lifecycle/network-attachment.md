# Pod Network Attachment Process

What CNI ADD does on the node for a regular (veth) pod on the default
network: create the veth pair, configure the pod network namespace, plug the
host end into `br-int` and wait for `ovn-controller`. It is the node-side
half of [Pod Creation Workflow](pod-creation.md); the authoritative overview
is the upstream design page
[Pod Creation Workflow](../../design/pod-creation-workflow.md#interface-plumbing).

All code is in `go-controller/pkg/cni/helper_linux.go` unless noted. It runs
in the CNI server, inside the `ovnkube-controller` container of the
`ovnkube-node` pod. With `--unprivileged-mode` the same functions run in the
`ovn-k8s-cni-overlay` shim process instead.

Examples use pod IP `10.244.0.5/24`, gateway `10.244.0.1`, pod netns
`cni-1a2b3c4d` and sandbox ID starting with `1a2b3c4d5e6f7a8`.

---

## Entry point

`getCNIResult` (`go-controller/pkg/cni/cni.go`) calls `ConfigureInterface`
with a `PodInterfaceInfo` built from the pod's `k8s.ovn.org/pod-networks`
annotation (IPs, MAC, gateways, routes, MTU). `ConfigureInterface`:

1. Opens the pod netns given by the runtime.
2. Calls `setupInterface` (veth case) or `setupSriovInterface` (when the CNI
   configuration carries a device ID).
3. Calls `ConfigureOVS`, unless running in DPU-host mode. If it fails, the
   OVS port and host interface are removed again (`deletePort`).
4. If the pod has IPv6 addresses, disables DAD on the pod interface and
   waits up to 10 seconds for the addresses to leave the tentative state.

---

## Step 1: veth pair

`setupInterface` enters the pod netns and calls `ip.SetupVethWithName` from
the CNI plugins library. The pair is created **inside the pod netns** and the
host end is moved out to the host namespace; nothing is moved into the pod.

- Pod end: the interface name requested by the runtime (`eth0`), with the
  MAC from the pod annotation and the MTU from `PodInterfaceInfo`
  (`config.Default.MTU` is 1400 unless configured otherwise).
- Host end, default network: the first 15 characters of the sandbox ID
  (15 is the kernel interface name limit). It is not named `veth…`.
- Host end, other networks: sandbox ID prefix plus `_<pod interface index>`,
  truncated to 15 characters.

```bash
# Host side
ip link show 1a2b3c4d5e6f7a8
# Pod side
ip netns exec cni-1a2b3c4d ip link show eth0
```

## Step 2: addresses and routes in the pod netns

Still inside the pod netns, `setupNetwork`:

1. Brings the link up.
2. Returns early, without configuring addresses or routes, for interfaces
   flagged `SkipIPConfig` (live-migratable KubeVirt pods).
3. Adds every IP from the annotation to the interface.
4. Adds a default route for each gateway in the annotation.
5. Adds every route listed in the annotation.

For a default-network pod the resulting table looks like this (cluster
subnet, service CIDR, hairpin masquerade IP and join subnet routes come from
the annotation; values depend on the cluster configuration):

```bash
$ ip netns exec cni-1a2b3c4d ip route
default via 10.244.0.1 dev eth0
10.96.0.0/16 via 10.244.0.1 dev eth0
10.244.0.0/24 dev eth0 proto kernel scope link src 10.244.0.5
10.244.0.0/16 via 10.244.0.1 dev eth0
100.64.0.0/16 via 10.244.0.1 dev eth0
169.254.0.5 via 10.244.0.1 dev eth0
```

`10.244.0.1` is the address of `ovn_cluster_router` on this node's logical
switch (port `rtos-<node>`).

No static neighbour entry is installed in the pod. The pod resolves the
gateway with ARP/ND, which OVN answers on the node's logical switch. The
gateway MAC is predictable because the router port MAC is
`util.IPAddrToHWAddr` of its IP (`10.244.0.1` → `0a:58:0a:f4:00:01`):

```bash
$ ip netns exec cni-1a2b3c4d ip neigh
10.244.0.1 dev eth0 lladdr 0a:58:0a:f4:00:01 REACHABLE
```

## Step 3: OVS port

`ConfigureOVS` computes the `iface-id` (`util.GetIfaceId`, that is
`<namespace>_<pod>`), removes stale OVS ports that still carry the same
`iface-id` (`deleteStalePodPorts`), and calls `addOrUpdatePodPort`.

In the CNI server `addOrUpdatePodPort` uses libovsdb: one OVSDB transaction
creates the port on `br-int` with `other_config:transient=true` and sets the
interface `external_ids`, so `ovn-controller` never sees the port without its
`iface-id`. Without an OVS client (unprivileged shim) the same is done with a
single `ovs-vsctl` invocation, equivalent to:

```bash
ovs-vsctl --may-exist add-port br-int 1a2b3c4d5e6f7a8 other_config:transient=true \
  -- set interface 1a2b3c4d5e6f7a8 \
       external_ids:attached_mac=0a:58:0a:f4:00:05 \
       external_ids:iface-id=default_nginx-pod \
       external_ids:iface-id-ver=<pod-uid> \
       external_ids:sandbox=<sandbox-id> \
       external_ids:pod-if-name=eth0 \
       external_ids:ip_addresses=10.244.0.5/24
```

`transient=true` lets OVS drop the port after a hard reboot, when the veth no
longer exists. The meaning of each key is listed in
[Pod Creation Workflow](pod-creation.md#ovs-port-and-binding). For
user-defined networks the keys `k8s.ovn.org/network` and `k8s.ovn.org/nad`
are added as well.

`ConfigureOVS` then clears and, if the pod has the
`kubernetes.io/ingress-bandwidth` / `kubernetes.io/egress-bandwidth`
annotations, applies bandwidth limits on the host interface.

## Step 4: wait for ovn-installed

`waitForPodInterface` (`go-controller/pkg/cni/ovs.go`) polls the OVS
interface every 200 ms until one of:

- `external_ids:ovn-installed` is `true` – `ovn-controller` has bound the
  port and installed its flows; CNI ADD succeeds.
- `external_ids:iface-id` no longer matches – a later CNI ADD took the port
  over; this request fails.
- The pod was deleted, replaced (UID changed) or its annotation MAC changed
  (`checkCancelSandbox`); this request fails.
- The request context expires (two minutes from the start of the CNI
  request); the error is
  `timed out waiting for OVS port binding (ovn-installed) for <mac> <ips>`.

The time spent waiting is accumulated in the counter
`interface_up_wait_seconds_total` (`MetricOvsInterfaceUpWait` in
`go-controller/pkg/metrics/ovs.go`).

---

## Sequence

```mermaid
sequenceDiagram
    participant CS as CNI server
    participant NS as pod netns
    participant OVS as OVS br-int
    participant CTL as ovn-controller

    CS->>NS: create veth pair in pod netns, move host end to host
    CS->>NS: add IPs, default route, annotation routes
    CS->>OVS: add port + external_ids in one transaction
    CTL->>OVS: sees iface-id, claims Port_Binding, installs flows
    CTL->>OVS: set external_ids ovn-installed=true
    CS->>OVS: poll until ovn-installed=true
    CS->>CS: IPv6 only: wait for addresses to settle
```

---

## Verification

```bash
# On the node: host end of the veth and its peer index
ip -d link show <first-15-chars-of-sandbox-id>

# In the pod
kubectl exec <pod> -- ip addr show eth0
kubectl exec <pod> -- ip route
kubectl exec <pod> -- ip neigh

# OVS interface of the pod
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c ovn-controller -- \
  ovs-vsctl --columns=name,ofport,external_ids find interface \
  external_ids:iface-id=<namespace>_<pod>
```

---

## Common Issues

### CNI ADD times out on ovn-installed

The OVS interface exists with the right `iface-id` but has no
`ovn-installed`. See
[Pod Creation Workflow – Port not bound](pod-creation.md#port-not-bound).

### Pod cannot reach its gateway

Check, in this order: the port binding is `up` in SBDB; the pod has the
default route via the `.1` address of the node subnet; `ip neigh` in the pod
shows the gateway with the MAC derived from its IP. A `FAILED` or
`INCOMPLETE` neighbour entry means ARP is not answered, which points at the
port not being bound or at a `port_security` mismatch (pod using a MAC or IP
other than the ones in the LSP `addresses`).

### Leftover host interface

A host interface named after an old sandbox ID that is still on `br-int`
means CNI DEL for that sandbox did not complete. Ports with the same
`iface-id` are removed by the next CNI ADD for the pod
(`deleteStalePodPorts`); see [Pod Deletion Workflow](pod-deletion.md).

---

## See Also

- [Pod Creation Workflow](pod-creation.md)
- [IPAM Flow](ipam-flow.md)
- [Pod Deletion Workflow](pod-deletion.md)
- [Pod Creation Workflow (design)](../../design/pod-creation-workflow.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
