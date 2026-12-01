# Uplink API Reference

> **API Version**: `k8s.ovn.org/v1alpha1`
> **Kind**: `Uplink`
> **Scope**: Cluster
> **Short Name**: `uplink`
> **Feature Flag**: `--enable-uplink` (requires `--enable-network-segmentation`)

---

## Overview

`Uplink` is a cluster-scoped Custom Resource Definition (CRD) that names an
external network path out of a node. A `ClusterUserDefinedNetwork` (CUDN)
references an Uplink by name in `spec.uplinks` so that its north-south traffic
uses that path instead of the cluster default gateway bridge.

An Uplink only *describes* the path: for each group of nodes it names the
host-visible Linux interface that carries the gateway L3 identity.
OVN-Kubernetes does not create the OVS bridge behind that interface. What each
node discovered for an Uplink is published in a separate per-node object,
[`UplinkState`](uplinkstate.md).

This page is the hand-written companion to the generated field reference in
[uplink-api-spec.md](../uplink-api-spec.md). For feature scope, deployment
models (regular nodes, SmartNIC, DPU) and end-to-end examples see
[Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md).

**Key characteristics**:

- **Cluster-scoped**, served and stored as `v1alpha1` only.
- **Status subresource**: `status` is written through `/status` by the
  cluster manager only.
- **One node config type**: `OVSBridge`.
- **Print column**: `Ready` (`.status.conditions[?(@.type=="Ready")].status`).
- **Finalizer**: `k8s.ovn.org/uplink-protection`, present while at least one
  CUDN references the Uplink.

---

## API Specification

The Go types live in
[`go-controller/pkg/crd/uplink/v1alpha1/types.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/crd/uplink/v1alpha1/types.go);
the generated CRD manifest is `helm/ovn-kubernetes/crds/k8s.ovn.org_uplinks.yaml`.

### Uplink

```go
type Uplink struct {
	metav1.TypeMeta   `json:",inline"`
	metav1.ObjectMeta `json:"metadata,omitempty"`

	Spec   UplinkSpec   `json:"spec"`
	Status UplinkStatus `json:"status,omitempty"`
}
```

### UplinkSpec

```go
type UplinkSpec struct {
	NodeConfigs []UplinkNodeConfig `json:"nodeConfigs"`
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `nodeConfigs` | `[]UplinkNodeConfig` | Yes | Mappings of nodes to uplink configuration. 1 to 64 entries, atomic list. A node may be selected by at most one entry. |

### UplinkNodeConfig

```go
type UplinkNodeConfig struct {
	Type              UplinkType           `json:"type"`
	NodeSelector      metav1.LabelSelector `json:"nodeSelector"`
	HostInterfaceName InterfaceName        `json:"hostInterfaceName"`
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `type` | `UplinkType` | Yes | Node config type. Enum with a single value, `OVSBridge`. |
| `nodeSelector` | `metav1.LabelSelector` | Yes | Selects the nodes this entry applies to. An empty selector (`{}`) matches all nodes. |
| `hostInterfaceName` | `InterfaceName` | Yes | Host-visible Linux interface that carries the gateway L3 identity for this uplink. |

What `hostInterfaceName` refers to depends on the node:

| Deployment | `hostInterfaceName` is |
|------------|------------------------|
| Non-accelerated node | Typically the OVS bridge Linux interface (its name usually matches the bridge name) |
| SmartNIC accelerated node | The VF/SF netdevice; the OVS bridge is resolved through its representor |
| DPU deployment | The DPU-host PF (or VF) interface whose DPU-side representor is attached to the OVS bridge |

### UplinkType and InterfaceName

```go
type UplinkType string

const (
	UplinkTypeOVSBridge UplinkType = "OVSBridge"
)

type InterfaceName string
```

`InterfaceName` is validated as a Linux interface name: 1 to 15 characters
matching `^[^/\s]+$` (no `/`, no whitespace).

### UplinkStatus

```go
type UplinkStatus struct {
	Conditions []metav1.Condition `json:"conditions,omitempty" patchMergeKey:"type" patchStrategy:"merge"`
}
```

`conditions` is a map-type list keyed by `type`. The only condition type
written today is `Ready` (constant `UplinkConditionReady`); see
[Status and Conditions](#status-and-conditions).

---

## Validation Rules

### Schema validation (API server)

The Uplink CRD carries no CEL (`x-kubernetes-validations`) rules. Everything
the API server enforces comes from the structural schema:

| Path | Rule |
|------|------|
| `spec` | Required |
| `spec.nodeConfigs` | Required, `minItems: 1`, `maxItems: 64` |
| `spec.nodeConfigs[].type` | Required, enum `OVSBridge` |
| `spec.nodeConfigs[].nodeSelector` | Required (standard `LabelSelector` schema) |
| `spec.nodeConfigs[].hostInterfaceName` | Required, `minLength: 1`, `maxLength: 15`, pattern `^[^/\s]+$` |

### Controller validation (reported in status)

The following are not rejected at admission. They are evaluated by the
controllers and surface as conditions:

- **Invalid label selector**. A `nodeSelector` that passes the schema but
  cannot be converted to a selector (for example an `In` expression with no
  values) makes the cluster manager set `Ready=False` with reason
  `InvalidSpec`. This is not retried; fixing the spec triggers a new
  reconcile.
- **Overlapping node configs**. If two entries of the same Uplink select the
  same node, that node is treated as a conflict: the Uplink reports
  `Ready=False` with reason `NodeSelectorOverlap`, and the node's
  `UplinkState` reports reason `NodeSelectorOverlap` on its discovery
  condition. Nodes selected by exactly one entry are unaffected.
- **Existence of the interface and bridge**. Checked on each selected node by
  the node controller and reported on the `UplinkState`, not on admission.

### Constraints on the referencing CUDN

`ClusterUserDefinedNetwork.spec.uplinks` has its own validation, defined in
`go-controller/pkg/crd/userdefinednetwork/v1/cudn.go`:

- Exactly one item (`minItems: 1`, `maxItems: 1`), each 1 to 253 characters
  matching `^[a-z0-9]([-a-z0-9]*[a-z0-9])?$`. Name the Uplink accordingly
  (lowercase alphanumerics and `-`, no dots) or it cannot be referenced.
- Immutable (`uplinks is immutable`).
- Only for primary `Layer2` or primary `Layer3` networks
  (`spec.uplinks is supported only for primary Layer2 and Layer3 networks`).
- Not with EVPN transport (`spec.uplinks is not supported with EVPN transport`).

---

## Examples

### Example 1: One node group

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: Uplink
metadata:
  name: tenant-blue
spec:
  nodeConfigs:
  - type: OVSBridge
    nodeSelector:
      matchLabels:
        example.com/tenant-blue-uplink: "true"
    hostInterfaceName: ovsbr1
```

### Example 2: Different interfaces per node group

The two selectors must not match the same node.

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: Uplink
metadata:
  name: tenant-red
spec:
  nodeConfigs:
  - type: OVSBridge
    nodeSelector:
      matchLabels:
        example.com/rack: a
    hostInterfaceName: ovsbr-red
  - type: OVSBridge
    nodeSelector:
      matchLabels:
        example.com/rack: b
    hostInterfaceName: ens2f0v1
```

### Example 3: All nodes

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: Uplink
metadata:
  name: shared-external
spec:
  nodeConfigs:
  - type: OVSBridge
    nodeSelector: {}
    hostInterfaceName: ovsbr1
```

### Example 4: CUDN referencing an Uplink

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: blue
spec:
  namespaceSelector:
    matchLabels:
      kubernetes.io/metadata.name: blue
  uplinks:
  - tenant-blue
  network:
    topology: Layer3
    layer3:
      role: Primary
      subnets:
      - cidr: 10.200.0.0/16
        hostSubnet: 24
```

---

## Status and Conditions

`status.conditions` is written by the cluster manager Uplink controller
(`go-controller/pkg/clustermanager/uplink/controller.go`) using server-side
apply with field manager `clustermanager-uplink-controller`. See
[Uplink Cluster Controller](../../controllers/cluster-manager/uplink-cluster.md).

### `Ready`

`Ready=True` means every node selected by the Uplink has an `UplinkState`
whose discovery is resolved for the selected node config. It says nothing
about per-CUDN gateway programming; that is reported on the `UplinkState`
`GatewayReady` condition and on the CUDN `UplinksReady` condition.

| Status | Reason | Meaning |
|--------|--------|---------|
| `True` | `Ready` | Message `all N selected node(s) are resolved` |
| `False` | `NoMatchingNodes` | Message `no nodes match any Uplink nodeConfig` |
| `False` | `InvalidSpec` | A `nodeSelector` could not be parsed. Message `Uplink is not ready because its spec is not accepted` |
| `False` | `NodeSelectorOverlap` | At least one node is selected by more than one entry |
| `False` | `MissingUplinkState` | At least one selected node has no `UplinkState` yet |
| `False` | `UplinkStateNotResolved` | At least one `UplinkState` is not resolved, or its `status.type` / `status.hostInterfaceName` does not yet match the selected node config |
| `False` | `UplinkStateIdentityError` | An `UplinkState` with the expected name carries a different `spec.uplinkName` or `spec.nodeName` |
| `False` | `UplinkTerminating` | The Uplink has a deletion timestamp. Message `Uplink is terminating and cannot accept new CUDN references` |

When several nodes fail for different reasons, the condition reason is the
first present in this order: `NodeSelectorOverlap`, `MissingUplinkState`,
`UplinkStateNotResolved`, `UplinkStateIdentityError`. The message has the form
`F of N selected node(s) have readiness failures; examples: <node>=<detail>, ...`
with at most three examples, sorted. `<detail>` is the per-node cause, for
example the `UplinkState` `Resolved` reason (`HostInterfaceNotFound`,
`BridgeNotFound`, ...), `ResolvedConditionMissing`, `NodeConfigMismatch`, or
`MissingUplinkState`.

### Related condition on the CUDN

The same controller writes the `UplinksReady` condition on every CUDN. Its
reasons are listed in
[Uplink Cluster Controller](../../controllers/cluster-manager/uplink-cluster.md#cudn-uplinksready-condition).

---

## Lifecycle

- **Creation**. Each `ovnkube-node` whose Node matches exactly one (or more
  than one) entry creates an `UplinkState` for itself, with a controller
  owner reference to the Uplink (`blockOwnerDeletion: false`).
- **Spec changes**. Node controllers rediscover on every spec change. A node
  that is no longer selected deletes its `UplinkState`.
- **Deletion while referenced**. The cluster manager keeps the finalizer
  `k8s.ovn.org/uplink-protection` on an Uplink for as long as a CUDN lists it
  in `spec.uplinks`. A deleted Uplink therefore stays in `Terminating` with
  `Ready=False/UplinkTerminating`, and referencing CUDNs report
  `UplinksReady=False/UplinkTerminating`. Since `spec.uplinks` is immutable,
  the reference is released by deleting the CUDN.
- **Deletion when unreferenced**. The cluster manager deletes the Uplink's
  `UplinkState` objects and removes the finalizer.

---

## Troubleshooting

```bash
# Aggregate status
kubectl get uplink
kubectl get uplink tenant-blue -o jsonpath='{.status.conditions[?(@.type=="Ready")]}'

# Per-node state of this Uplink
kubectl get uplinkstates --field-selector spec.uplinkName=tenant-blue -o wide
```

| Symptom | Where to look |
|---------|---------------|
| No `status` at all | The feature flag is off, or the cluster manager is not running the controller. Check for `Cluster manager Uplink controller started` in the `ovnkube-cluster-manager` container of the `ovnkube-control-plane` pod. |
| `Ready=False`, `NoMatchingNodes` | Compare `spec.nodeConfigs[].nodeSelector` with `kubectl get nodes --show-labels`. |
| `Ready=False`, `MissingUplinkState` | The node named in the message has not created its `UplinkState`. Check the `ovnkube-controller` container of that node's `ovnkube-node` pod (default interconnect deployment) for `failed to create UplinkState`. |
| `Ready=False`, `UplinkStateNotResolved` | The message example carries the node and its cause; read that node's `UplinkState` conditions. See [UplinkState](uplinkstate.md#conditions). |
| Uplink stuck in `Terminating` | A CUDN still references it. List them with `kubectl get clusteruserdefinednetworks -o custom-columns=NAME:.metadata.name,UPLINKS:.spec.uplinks`. |
| CUDN `NetworkCreated=False` with message `spec.uplinks is set but the Uplink feature is disabled, ignoring this CUDN` | `--enable-uplink` is not set on the cluster manager. |

---

## References

- [UplinkState API Reference](uplinkstate.md)
- [Generated Uplink API field reference](../uplink-api-spec.md)
- [Uplinks for User Defined Networks](../../features/user-defined-networks/uplinks.md) (feature documentation)
- [ClusterUserDefinedNetwork API](clusteruserdefinednetwork.md)
- [OKEP-6019: VRF-Lite with Shared Gateway Mode using Uplinks](../../okeps/okep-6019-vrf-lite-shared-gateway-external-bridges.md)
- Controllers: [Uplink Cluster Controller](../../controllers/cluster-manager/uplink-cluster.md),
  [Uplink Node Controllers](../../controllers/node/uplink-node-controller.md),
  [UplinkState Zone Controller](../../controllers/ovn-controller/uplinkstate-controller.md)

## API Versions

| Version | Served | Storage | Notes |
|---------|--------|---------|-------|
| `k8s.ovn.org/v1alpha1` | Yes | Yes | Only version |

<!-- code-validated: d1130b92a 2026-12-02 -->
