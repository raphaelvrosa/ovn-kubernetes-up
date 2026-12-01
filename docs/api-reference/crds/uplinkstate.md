# UplinkState API Reference

> **API Version**: `k8s.ovn.org/v1alpha1`
> **Kind**: `UplinkState`
> **Scope**: Cluster
> **Short Name**: none (use `uplinkstate` / `uplinkstates`)
> **Feature Flag**: `--enable-uplink` (requires `--enable-network-segmentation`)

---

## Overview

`UplinkState` is a cluster-scoped, controller-owned object that holds what one
node discovered and programmed for one [`Uplink`](uplink.md). There is one
`UplinkState` per (Uplink, selected node) pair. It is not meant to be created
or edited by users: `ovnkube-node` creates it, writes its status, and deletes
it.

It serves three consumers:

- the **cluster manager**, which aggregates it into the Uplink `Ready`
  condition and the CUDN `UplinksReady` condition;
- the **node-side UDN gateway**, which uses the resolved bridge, MAC, IPs and
  default gateways to program the CUDN gateway on the Uplink bridge;
- the **zone controller** (`ovnkube-controller`), which re-runs gateway
  reconciliation for the CUDNs that use the Uplink when the state changes.

This page is the hand-written companion to the generated field reference in
[uplink-api-spec.md](../uplink-api-spec.md). The feature documentation is
[Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md).

**Key characteristics**:

- **No status subresource**. `spec` and `status` are written through the main
  resource, so a node can create the identity and an initial status in one
  request. Schema validation of `status` therefore applies on create.
- **Selectable fields**: `spec.uplinkName` and `spec.nodeName` can be used in
  field selectors. Node-side informers watch only
  `spec.nodeName=<own node>`.
- **Print columns**: `Uplink`, `Node`, `Resolved`, and (with `-o wide`)
  `HostDataReady`.
- **Owner reference**: a controller owner reference to the Uplink with
  `blockOwnerDeletion: false`.

---

## Naming and Identity

The object name is computed by `StateName` in
`go-controller/pkg/uplink/names.go`:

```go
func StateName(uplinkName, nodeName string) string
```

- `<uplinkName>.<nodeName>` when that is at most 253 characters;
- otherwise `uplinkstate-<hash>` of the same string.

The name is only a stable key. Uplink and Node names may themselves contain
dots and long names are hashed, so the identity is never parsed from the
name: the required, immutable `spec.uplinkName` and `spec.nodeName` are the
canonical identity (`StateIdentity`, `ValidateStateIdentity` in the same
file). A state whose spec does not match the name it is stored under is
ignored by the node controller and reported as `UplinkStateIdentityError` on
the Uplink.

---

## API Specification

Types are defined in
[`go-controller/pkg/crd/uplink/v1alpha1/types.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/crd/uplink/v1alpha1/types.go);
the generated CRD manifest is
`helm/ovn-kubernetes/crds/k8s.ovn.org_uplinkstates.yaml`.

### UplinkState

```go
type UplinkState struct {
	metav1.TypeMeta   `json:",inline"`
	metav1.ObjectMeta `json:"metadata,omitempty"`

	Spec   UplinkStateSpec   `json:"spec"`
	Status UplinkStateStatus `json:"status,omitempty"`
}
```

### UplinkStateSpec

```go
type UplinkStateSpec struct {
	UplinkName string `json:"uplinkName"`
	NodeName   string `json:"nodeName"`
}
```

| Field | Required | Validation | Description |
|-------|----------|------------|-------------|
| `uplinkName` | Yes | 1 to 253 characters; CEL `self == oldSelf` (`uplinkName is immutable`) | The Uplink this state belongs to |
| `nodeName` | Yes | 1 to 253 characters; CEL `self == oldSelf` (`nodeName is immutable`) | The node this state belongs to |

### UplinkStateStatus

```go
type UplinkStateStatus struct {
	Type              UplinkType         `json:"type,omitempty"`
	HostInterfaceName InterfaceName      `json:"hostInterfaceName,omitempty"`
	OVSBridge         *OVSBridgeStatus   `json:"ovsBridge,omitempty"`
	MACAddress        MACAddress         `json:"macAddress,omitempty"`
	HostFunction      *HostFunction      `json:"hostFunction,omitempty"`
	IPAddresses       []IPAddressCIDR    `json:"ipAddresses,omitempty"`
	DefaultGateways   []IPAddress        `json:"defaultGateways,omitempty"`
	Conditions        []metav1.Condition `json:"conditions,omitempty" patchMergeKey:"type" patchStrategy:"merge"`
}

type HostFunction struct {
	PFID int32  `json:"pfID"`
	VFID *int32 `json:"vfID,omitempty"`
}

type OVSBridgeStatus struct {
	Name string `json:"name,omitempty"`
}
```

All status fields are optional.

| Field | Validation | Description |
|-------|------------|-------------|
| `type` | Enum `OVSBridge` | Type of the matched Uplink node config |
| `hostInterfaceName` | 1 to 15 characters, pattern `^[^/\s]+$` | The host interface selected by the Uplink spec. In split DPU mode only the DPU-host writes it, as confirmation of which interface the published MAC/IP data belongs to |
| `ovsBridge.name` | 1 to 15 characters, pattern `^[^/\s]+$` | Resolved OVS bridge used for OVN bridge mappings and flows |
| `macAddress` | Pattern `^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$` | MAC of the host interface, used for the OVN gateway interface |
| `hostFunction.pfID` | Required inside `hostFunction`, minimum 0 | Index of the physical function backing the host interface |
| `hostFunction.vfID` | Minimum 0 | Index of the virtual function on that PF; absent when the interface is the PF itself |
| `ipAddresses` | At most 2 items, atomic list; each at most 64 characters and CEL `isCIDR(self)` (`must be a valid CIDR`) | Host-side shared gateway IP addresses of the host interface |
| `defaultGateways` | At most 256 items, atomic list; each at most 64 characters and CEL `isIP(self)` (`must be a valid IP address`) | Next hops of the host interface's default routes (see below) |
| `conditions` | Map list keyed by `type` | Discovery and gateway programming state |

`hostFunction` is published only by a DPU-host, best-effort, and only for
SR-IOV capable functions. It lets the DPU resolve the representor and its
OVS bridge directly; when it is absent or does not resolve, the DPU falls
back to scanning bridges by host MAC.

`defaultGateways` holds the distinct next hops of the **lowest-metric**
default routes of the host interface, per IP family, keeping only the next
hops with the **highest weight**. Weights are not represented, so lighter
next hops of an unequal-weight multipath route are omitted. When the
interface is enslaved to a VRF, the routes are read from the VRF's table.
The 256 limit is the total across both families; if the host has more
distinct next hops, discovery fails with reason `GatewayInfoUnavailable`
instead of publishing a subset. An empty list is valid and is not an error.

---

## Conditions

Each condition has exactly one writer per node. The constants are
`UplinkStateCondition*` and `UplinkStateReason*` in `types.go`.

| Condition | Meaning | Writer (full mode) | Writer (split DPU mode) |
|-----------|---------|--------------------|-------------------------|
| `Resolved` | Host interface and OVS bridge discovery succeeded | Discovery controller | Discovery controller on the DPU |
| `HostDataReady` | Host interface data (MAC, IPs, gateways) was discovered | not published | Discovery controller on the DPU-host |
| `GatewayReady` | Aggregate result of CUDN gateway programming on this Uplink and node | Gateway status controller | Gateway status controller on the DPU |
| `HostGatewayReady` | Host-side share of gateway programming | not published | Gateway status controller on the DPU-host |

Writers use server-side apply with one field manager each:

| Field manager | Writes |
|---------------|--------|
| `ovnkube-node-uplink-controller` | Full mode: all discovery status fields and `Resolved` |
| `ovnkube-node-uplink-controller-dpu` | DPU: `type`, `ovsBridge`, `Resolved` |
| `ovnkube-node-uplink-controller-dpu-host` | DPU-host: `type`, `hostInterfaceName`, `macAddress`, `ipAddresses`, `defaultGateways`, `hostFunction`, `HostDataReady` |
| `ovnkube-node-uplink-gateway-controller` | `GatewayReady` |
| `ovnkube-node-uplink-host-gateway-controller` | DPU-host: `HostGatewayReady` |

### `Resolved` and `HostDataReady` reasons

Set by the discovery controller in `go-controller/pkg/node/uplink/controller.go`.
The condition message is the underlying error text.

| Status | Reason | Cause |
|--------|--------|-------|
| `True` | `Resolved` | Message `Uplink discovery succeeded`, or on a DPU `Uplink DPU bridge discovery succeeded via host function` / `... via host MAC` |
| `True` | `HostDataDiscovered` | `HostDataReady` only. Message `Uplink host interface data discovered` |
| `False` | `NodeSelectorOverlap` | Several node configs of the Uplink select this node |
| `False` | `HostInterfaceNotFound` | `hostInterfaceName` does not exist on the node |
| `False` | `InvalidHostInterface` | The interface has no usable MAC address, or (full mode) it is itself the physical uplink port of the resolved bridge |
| `False` | `GatewayInfoUnavailable` | IP addresses or routes could not be read, the default-gateway limit was exceeded, or the node's `k8s.ovn.org/l3-gateway-config` annotation is missing or has no bridge. Also the fallback reason for unclassified errors |
| `False` | `BridgeNotFound` | No OVS bridge could be resolved from the host interface (or, on a DPU, from the host function / host MAC) |
| `False` | `BridgeUplinkNotFound` | The resolved bridge has no discoverable physical uplink port |
| `False` | `BridgeInvalid` | The resolved bridge is `br-int` |
| `False` | `DefaultGatewayBridgeUnsupported` | The resolved bridge is the node's default shared gateway bridge |
| `False` | `WaitingForDPUHost` | DPU only: the DPU-host has not yet published `hostInterfaceName`, `macAddress` and at least one IP address for the selected interface |

### `GatewayReady` and `HostGatewayReady` reasons

Set by `UplinkStateGatewayStatusController` in
`go-controller/pkg/node/uplink_state_gateway_status_controller.go`.

| Status | Reason | Cause |
|--------|--------|-------|
| `True` | `NoActiveCUDNs` | Message `No active CUDN gateways have reported programming` |
| `True` | `GatewayConfigured` | Message `Uplink gateway programming succeeded for N reported active CUDN(s)` |
| `False` | `UplinkConfigurationConflict` | The Uplink gateway interface is already attached to a different VRF |
| `False` | `UplinkVRFAttachmentFailed` | The gateway interface could not be attached to or detached from the CUDN VRF |
| `False` | `UplinkBridgeMappingFailed` | Preparing the resolved OVS bridge for the CUDN failed (bridge configuration, bridge ports, static FDB entry or OVN bridge mappings) |
| `False` | `UplinkGatewayProgrammingFailed` | Any other gateway programming failure (default reason) |

With several failing CUDNs the reason is the first present in the order
listed above. The message has the form
`F of N reported active CUDN(s) have failed Uplink gateway configuration; examples: <network>=<reason>: <error>, ...`
with at most three examples, each error truncated to 160 characters.

---

## Example

A resolved state on a regular (full mode) node:

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: UplinkState
metadata:
  name: tenant-blue.worker-a
spec:
  uplinkName: tenant-blue
  nodeName: worker-a
status:
  type: OVSBridge
  hostInterfaceName: ovsbr1
  ovsBridge:
    name: ovsbr1
  macAddress: 02:42:ac:1c:00:02
  ipAddresses:
  - 172.28.0.2/16
  defaultGateways:
  - 172.28.0.1
  conditions:
  - type: Resolved
    status: "True"
    reason: Resolved
    message: Uplink discovery succeeded
    lastTransitionTime: "2026-12-01T10:00:00Z"
  - type: GatewayReady
    status: "True"
    reason: GatewayConfigured
    message: Uplink gateway programming succeeded for 1 reported active CUDN(s)
    lastTransitionTime: "2026-12-01T10:00:05Z"
```

---

## Lifecycle and Access Control

| Event | Actor | Action |
|-------|-------|--------|
| Uplink selects the node | Node discovery controller | Creates the `UplinkState` and starts discovery |
| Discovery input changes | Node discovery controller | Re-applies status |
| CUDN gateway programmed / failed / removed | Node gateway status controller | Re-applies `GatewayReady` (or `HostGatewayReady`) |
| Uplink no longer selects the node, or Uplink is gone | Node discovery controller | Deletes its own state |
| State deleted out of band | Node discovery controller | Recreates it, unless the Uplink is terminating |
| Node object deleted, Uplink deleted, or selection changed while the node controller is not running | Cluster manager | Deletes the stale state |

Cleanup does not rely on garbage collection through the owner reference: the
cluster manager deletes states explicitly, which is why the reference does
not block owner deletion.

When the `ovnkube-identity` chart is enabled, the
`ValidatingAdmissionPolicy` named `ovnkube-uplinkstate-ownership`
(`helm/ovn-kubernetes/charts/ovnkube-identity/templates/uplinkstate-admission-policy.yaml`)
restricts writes:

- updates are allowed only for the user `system:ovn-node:<spec.nodeName>`;
- an update may not change finalizers, and may not change owner references
  other than setting `blockOwnerDeletion` to `false`;
- an OVN node identity may delete only its own state; other deleters (cluster
  manager, garbage collector) are governed by RBAC.

---

## Troubleshooting

```bash
# All states, with the HostDataReady column
kubectl get uplinkstates -o wide

# States of one Uplink, or of one node
kubectl get uplinkstates --field-selector spec.uplinkName=tenant-blue
kubectl get uplinkstates --field-selector spec.nodeName=worker-a

# Conditions of one state
kubectl get uplinkstate tenant-blue.worker-a -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.reason}: {.message}{"\n"}{end}'
```

| Observation | Interpretation |
|-------------|----------------|
| No `UplinkState` for a selected node | The node controller did not create it. In the default interconnect deployment check the `ovnkube-controller` container of that node's `ovnkube-node` pod for `OVN-Kubernetes node Uplink controller started`. |
| `Resolved=False` with a `Bridge*` reason | The cause is in OVS on the node that owns `Resolved` (the DPU in split DPU mode). Compare `ovs-vsctl show` on that node with `hostInterfaceName`. |
| `Resolved=False/WaitingForDPUHost` | Read `HostDataReady` on the same object; its reason is the DPU-host-side cause. |
| `Resolved=True` but `defaultGateways` empty | The host interface has no default route. This is valid; the controller re-polls every 30 seconds while an address family that has an IP lacks a gateway. |
| `GatewayReady=True/NoActiveCUDNs` while a CUDN is active on the node | No CUDN gateway has reported a result yet; the CUDN reports `UplinksReady=False` with reason `NoActiveCUDNs` until the first result. |
| `GatewayReady=False` | The message names the failing CUDN network(s) and the error. Discovery `Resolved` is unaffected by gateway failures. |
| State keeps reappearing after `kubectl delete` | Expected: the owning node recreates it while its Uplink still selects the node. |

---

## References

- [Uplink API Reference](uplink.md)
- [Generated Uplink API field reference](../uplink-api-spec.md)
- [Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md)
- [DPU support](../../features/hardware-offload/dpu-support.md)
- [OKEP-6019: VRF-Lite with Shared Gateway Mode using Uplinks](../../okeps/okep-6019-vrf-lite-shared-gateway-external-bridges.md)
- Controllers: [Uplink Node Controllers](../../controllers/node/uplink-node-controller.md),
  [Uplink Cluster Controller](../../controllers/cluster-manager/uplink-cluster.md),
  [UplinkState Zone Controller](../../controllers/ovn-controller/uplinkstate-controller.md)
- CRD admission tests: `test/crd-integration/uplinkstate_test.go`

## API Versions

| Version | Served | Storage | Notes |
|---------|--------|---------|-------|
| `k8s.ovn.org/v1alpha1` | Yes | Yes | Only version |

<!-- code-validated: d1130b92a 2026-12-02 -->
