# VTEP API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `VTEP`
> **Scope**: Cluster
> **Short Name**: none (use `vtep` / `vteps`)

---

## Overview

`VTEP` (VXLAN Tunnel Endpoint) is a cluster-scoped Custom Resource Definition (CRD) that configures VXLAN tunnel endpoints for EVPN (Ethernet VPN) support in OVN-Kubernetes. It defines the IP address ranges from which per-node VTEP IPs are discovered (unmanaged mode) or allocated (managed mode). A ClusterUserDefinedNetwork with `transport: EVPN` references a VTEP by name in `spec.network.evpn.vtep`.

**Use Cases**:
- Connect Kubernetes UDNs to external EVPN networks
- Enable Layer 2 network stretching for VM migration
- Integrate Kubernetes with existing EVPN fabric
- Support multi-tenant network isolation with EVPN

**Key Characteristics**:
- **Cluster-scoped**: Referenced by name from EVPN CUDNs; several VTEPs may exist, but their CIDRs must not overlap each other
- **EVPN integration**: Works with FRRouting (FRR) for BGP/EVPN
- **IP families**: The schema accepts IPv4 and IPv6 CIDRs, but a VTEP referenced by an EVPN CUDN must be IPv4-only (IPv6 VTEPs are not supported for EVPN transport)
- **Managed or Unmanaged**: The API defines both modes; only `Unmanaged` is implemented today (see [VTEPMode](#vtepmode))
- **Per-node IPs**: Each node gets at most one VTEP IP per address family from the configured CIDRs

---

## API Specification

### VTEP

```go
type VTEP struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of VTEP configuration
    // Required: yes
    Spec VTEPSpec `json:"spec"`

    // Observed status (read-only)
    Status VTEPStatus `json:"status,omitempty"`
}
```

### VTEPSpec

Defines the desired VTEP configuration.

```go
type VTEPSpec struct {
    // IP ranges for VTEP IP discovery/allocation
    // Required: yes (1-20 CIDRs, must not overlap each other)
    CIDRs []CIDR `json:"cidrs"`

    // VTEP IP management mode (default: Managed)
    // Required: no
    Mode VTEPMode `json:"mode,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `cidrs` | `[]CIDR` | Yes | List of 1-20 IP ranges from which VTEP IPs are discovered (unmanaged) or allocated (managed). Entries must not overlap each other. Multiple CIDRs allow capacity to be expanded without recreating the VTEP. Each node receives at most one IP per address family. |
| `mode` | `VTEPMode` | No | VTEP IP management mode. Enum `Managed` \| `Unmanaged`, default `Managed`. `Unmanaged`: an external provider assigns the IPs and OVN-Kubernetes discovers them. `Managed`: OVN-Kubernetes allocates the IPs (not yet implemented; such a VTEP is reported `Accepted=False`). |

### CIDR

```go
type CIDR string  // Max length: 43
```

**Validation**:
- **MinItems**: 1 (at least one CIDR required)
- **MaxItems**: 20
- **No overlap**: CIDRs in the list must not overlap with each other (CEL rule). Overlap with another VTEP's CIDRs is detected by the controller and reported in status.
- **CIDR format**: Must be valid network address (e.g., `100.64.0.0/24`, not `100.64.0.5/24`)
- **Managed mode updates**: CIDRs are append-only. Existing entries cannot be removed, reordered, or shrunk; they can only be expanded to a wider mask, and new entries may be appended.
- **Unmanaged mode updates**: CIDRs may be freely added, removed, reordered, or resized (changing CIDRs in use may disrupt traffic).

### VTEPMode

```go
type VTEPMode string

const (
    // OVN-Kubernetes allocates and assigns VTEP IPs automatically
    VTEPModeManaged VTEPMode = "Managed"

    // External provider handles IP assignment
    VTEPModeUnmanaged VTEPMode = "Unmanaged"
)
```

**Modes**:

| Mode | Who Assigns IPs | Use Case |
|------|-----------------|----------|
| `Managed` (default) | OVN-Kubernetes | OVN-K allocates one VTEP IP per node from the CIDRs, consuming them sequentially. **Not yet implemented**: the controller sets `Accepted=False` with reason `ManagedModeNotSupported`. |
| `Unmanaged` | External provider / administrator | The VTEP IP is already configured on each node (for example on a dummy interface). ovnkube-node discovers the address that falls within the VTEP CIDRs and records it in the `k8s.ovn.org/vteps` node annotation. If several IPs on a node match, the VTEP is placed into a failed status. |

**Note**: Because `mode` defaults to `Managed` and managed mode is not implemented, set `mode: Unmanaged` explicitly.

### VTEPStatus

Reports observed state (read-only).

```go
type VTEPStatus struct {
    // Status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Condition Types**: the controller sets a single condition, `Accepted` (also shown by `kubectl get vtep` in the `ACCEPTED` and `REASON` columns).

| Type | Status | Reason | Meaning |
|------|--------|--------|---------|
| `Accepted` | `True` | `Allocated` | Every node has a VTEP IP for this VTEP. |
| `Accepted` | `False` | `AllocationFailed` | One or more nodes have no VTEP IP recorded in the `k8s.ovn.org/vteps` annotation. |
| `Accepted` | `False` | `CIDROverlap` | The CIDRs overlap with another VTEP's CIDRs. |
| `Accepted` | `False` | `EVPNIPv6NotSupported` | The VTEP has an IPv6 CIDR and is referenced by an EVPN CUDN. |
| `Accepted` | `False` | `ManagedModeNotSupported` | `mode: Managed` is not yet implemented. |

---

## Examples

### Example 1: Basic IPv4 VTEP (Unmanaged Mode)

**Scenario**: Configure VTEP with IPv4 CIDR for EVPN. VTEP IPs are already configured on the nodes.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep
spec:
  cidrs:
  - "100.64.0.0/24"
  mode: Unmanaged  # Required today: the default (Managed) is not implemented
```

**Expected Behavior**:
- ovnkube-node discovers, on each node, the address that falls within `100.64.0.0/24` (for example `100.64.0.1` on node 1, `100.64.0.2` on node 2)
- The discovered IP is recorded in the node's `k8s.ovn.org/vteps` annotation
- The VTEP reports `Accepted=True` (reason `Allocated`) once every node has a VTEP IP
- VXLAN tunnels use these IPs as source/destination for EVPN traffic

**Use Case**: Standard EVPN deployment.

---

### Example 2: IPv6 VTEP

**Scenario**: Configure VTEP with IPv6-only CIDR.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep-ipv6
spec:
  cidrs:
  - "fd00:100:64::/64"
  mode: Unmanaged
```

**Expected Behavior**:
- The object is valid under the schema
- Node IPv6 addresses within `fd00:100:64::/64` are discovered as VTEP IPs
- **Limitation**: IPv6 VTEPs are not supported for EVPN transport. As soon as an EVPN CUDN references this VTEP, it reports `Accepted=False` with reason `EVPNIPv6NotSupported`.

**Use Case**: Shown for API completeness; not usable for EVPN today.

---

### Example 3: Dual-Stack VTEP

**Scenario**: Configure VTEP with both IPv4 and IPv6 CIDRs.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep-dualstack
spec:
  cidrs:
  - "100.67.0.0/24"         # IPv4
  - "fd00:100:67::/64"      # IPv6
  mode: Unmanaged
```

**Expected Behavior**:
- Each node gets at most one VTEP IP per address family
- Node 1 → `100.67.0.1`, `fd00:100:67::1`
- Node 2 → `100.67.0.2`, `fd00:100:67::2`
- **Limitation**: the IPv6 CIDR makes this VTEP unusable for EVPN CUDNs (`EVPNIPv6NotSupported`)

**Validation**: There is no dual-stack rule on `cidrs`; any 1-20 non-overlapping CIDRs of either family are accepted.

---

### Example 4: Unmanaged Mode Node Setup

**Scenario**: External system assigns VTEP IPs, OVN-K discovers them.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep-unmanaged
spec:
  cidrs:
  - "100.68.0.0/24"
  mode: Unmanaged
```

**Expected Behavior**:
- OVN-Kubernetes does NOT allocate VTEP IPs
- The administrator or an external provider configures an IP from `100.68.0.0/24` as a primary address on a device on each node
- ovnkube-node discovers the address within the VTEP CIDRs and writes it to the `k8s.ovn.org/vteps` node annotation
- VXLAN tunnels use discovered IPs

**Use Case**: Integration with external IP management system.

**Setup Required**:
```bash
# The VTEP IP must already exist on each node, preferably on a device
# without a physical link carrier such as a dummy interface.
# Example on node:
ip link add vtep0 type dummy
ip addr add 100.68.0.5/32 dev vtep0
ip link set vtep0 up
```

---

### Example 5: Multiple CIDRs for Scalability

**Scenario**: Large or growing cluster requiring many VTEP IPs.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep-large
spec:
  cidrs:
  - "100.64.0.0/16"  # 65,536 IPs
  - "100.65.0.0/16"  # Appended later to add capacity
  mode: Unmanaged
```

**Expected Behavior**:
- Node VTEP IPs may come from any of the listed CIDRs
- Up to 20 non-overlapping CIDRs can be listed
- CIDRs can be appended later without recreating the VTEP

**Use Case**: Large-scale deployments requiring many VTEP IPs.

---

## EVPN Integration

VTEP works with EVPN to enable external connectivity for User Defined Networks.

### EVPN Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ Kubernetes Cluster (EVPN-enabled)                           │
│                                                              │
│  Node 1                        Node 2                       │
│  ┌──────────────┐             ┌──────────────┐             │
│  │ Pod (UDN)    │             │ Pod (UDN)    │             │
│  │ 10.1.1.10    │             │ 10.1.1.20    │             │
│  └──────┬───────┘             └──────┬───────┘             │
│         │                            │                      │
│    ┌────┴────┐                  ┌────┴────┐                │
│    │ OVN LS  │                  │ OVN LS  │                │
│    │ (L2)    │                  │ (L2)    │                │
│    └────┬────┘                  └────┬────┘                │
│         │                            │                      │
│    ┌────┴────┐                  ┌────┴────┐                │
│    │ VTEP    │ ←──VXLAN tunnel─→│ VTEP    │                │
│    │100.64.0.1│                  │100.64.0.2│                │
│    └────┬────┘                  └────┬────┘                │
│         │                            │                      │
└─────────┼────────────────────────────┼──────────────────────┘
          │                            │
          │     ┌──────────────────────┤
          │     │                      │
     ┌────┴─────┴────┐            ┌────┴─────┐
     │ FRR (BGP/EVPN)│            │ External  │
     │ PE Router     │←──BGP/EVPN─→│ EVPN     │
     └────────────────┘            │ Fabric   │
                                   └──────────┘
```

**Flow**:
1. Pod in UDN sends packet to another pod (same UDN, different node)
2. OVN Logical Switch forwards to VTEP
3. VTEP encapsulates packet in VXLAN with VNI (EVPN identifier)
4. VXLAN tunnel uses VTEP IPs as src/dst (`100.64.0.1` → `100.64.0.2`)
5. Receiving VTEP decapsulates and forwards to destination pod

### VTEP + UDN Example

EVPN transport is only available on `ClusterUserDefinedNetwork` (primary Layer2 or Layer3); the namespace-scoped `UserDefinedNetwork` has no `transport` or `evpn` fields.

**VTEP Configuration**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep
spec:
  cidrs:
  - "100.64.0.0/24"
  mode: Unmanaged
```

**CUDN Configuration**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: finance
spec:
  namespaceSelector:
    matchLabels:
      kubernetes.io/metadata.name: finance
  network:
    topology: Layer2
    layer2:
      role: Primary
      subnets:
      - "10.1.1.0/24"
    transport: EVPN
    evpn:
      vtep: cluster-vtep   # Name of the VTEP above
      macVRF:
        vni: 100
```

**Result**: Finance network traffic between nodes uses VXLAN tunnels with VTEP IPs as endpoints, enabling EVPN integration. A `RouteAdvertisements` selecting the CUDN is also required; see the [EVPN feature documentation](../../features/bgp-integration/evpn.md).

---

## Validation Rules

### CIDR Count

```yaml
# ✅ Valid: 1 CIDR (IPv4 or IPv6)
spec:
  cidrs:
  - "100.64.0.0/24"

# ✅ Valid: several CIDRs, same or different IP family (up to 20)
spec:
  cidrs:
  - "100.64.0.0/24"
  - "100.65.0.0/24"
  - "fd00:100::/64"

# ❌ Invalid: 0 CIDRs
spec:
  cidrs: []
# Error: Must have at least 1 CIDR

# ❌ Invalid: more than 20 CIDRs
# Error: Maximum 20 CIDRs allowed
```

### CIDR Overlap Validation

```yaml
# ✅ Valid: Non-overlapping CIDRs
spec:
  cidrs:
  - "100.64.0.0/24"
  - "100.64.1.0/24"

# ❌ Invalid: Overlapping CIDRs
spec:
  cidrs:
  - "100.64.0.0/16"
  - "100.64.1.0/24"       # Contained in the first CIDR
# Error: CIDRs must not overlap with each other
```

### Managed Mode CIDR Updates

```yaml
# Existing object
spec:
  mode: Managed
  cidrs:
  - "100.64.0.0/24"

# ✅ Valid update: widen the existing entry and/or append
spec:
  mode: Managed
  cidrs:
  - "100.64.0.0/23"
  - "100.65.0.0/24"

# ❌ Invalid update: remove, reorder or shrink an existing entry
spec:
  mode: Managed
  cidrs:
  - "100.65.0.0/24"
# Error: In managed mode, existing CIDRs must remain at the same position and can only be expanded to a wider mask; shrinking the mask or reordering is not allowed
```

### CIDR Network Address

```yaml
# ✅ Valid: Network address
spec:
  cidrs:
  - "100.64.0.0/24"  # Network address

# ❌ Invalid: Host address in CIDR
spec:
  cidrs:
  - "100.64.0.5/24"  # Should be 100.64.0.0/24
# Error: CIDR must be a valid network address
```

### Mode Validation

```yaml
# ✅ Valid under the schema: Managed (explicit), but not yet implemented
spec:
  mode: Managed

# ✅ Valid: Unmanaged
spec:
  mode: Unmanaged

# ✅ Valid: Omit mode (defaults to Managed)
spec:
  cidrs:
  - "100.64.0.0/24"
# mode defaults to Managed (not yet implemented, so the VTEP is not accepted)

# ❌ Invalid: Unknown mode
spec:
  mode: Auto
# Error: Unsupported value: "Auto": supported values: "Managed", "Unmanaged"
```

---

## Troubleshooting

### Issue 1: Nodes Not Getting VTEP IPs

**Symptom**: Nodes don't have VTEP IPs assigned.

**Debug**:

```bash
# Check VTEP resource
kubectl get vtep

# Check node VTEP IP allocation
for node in $(kubectl get nodes -o name); do
  echo "=== $node ==="
  kubectl get $node -o jsonpath='{.metadata.annotations}' | grep vtep
done

# Check the Accepted condition and its message
kubectl get vtep <name> -o jsonpath='{.status.conditions}'

# Check addresses on the node
ssh <node> "ip -br addr"
```

**Fix**:
- Verify VTEP resource exists
- Check `mode: Unmanaged` is set (`Managed`, the default, is not yet implemented: reason `ManagedModeNotSupported`)
- In unmanaged mode, verify every node has exactly one address per IP family within the VTEP CIDRs (reason `AllocationFailed` lists the nodes without one)

---

### Issue 2: CIDR Overlap Error

**Symptom**: Cannot create VTEP with several CIDRs, or the VTEP reports `Accepted=False` with reason `CIDROverlap`.

**Error** (admission, overlap inside one VTEP):
```
Error: CIDRs must not overlap with each other
```

**Debug**:

```bash
# Compare the CIDRs of all VTEPs
kubectl get vtep -o custom-columns=NAME:.metadata.name,CIDRS:.spec.cidrs
```

**Fix**: Ensure no CIDR overlaps another one, in the same VTEP or in any other VTEP:

```yaml
spec:
  cidrs:
  - "100.64.0.0/24"        # ✅
  - "100.64.1.0/24"        # ✅
```

---

### Issue 3: VXLAN Tunnels Not Established

**Symptom**: No VXLAN tunnels between nodes.

**Debug**:

```bash
# EVPN VXLAN devices are Linux kernel devices, not OVS tunnel ports
ssh <node> "ip -d link show type vxlan"

# Check VTEP IPs recorded for the node
kubectl get node <node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/vteps}'
```

**Fix**:
- Verify the VTEP reports `Accepted=True`
- Verify VTEP IPs are reachable between nodes
- Check firewall allows VXLAN port (UDP 4789)
- Verify the BGP/EVPN sessions in FRR are established

---

### Issue 4: Unmanaged Mode Not Working

**Symptom**: Unmanaged mode doesn't discover VTEP IPs.

**Debug**:

```bash
# Check mode
kubectl get vtep <name> -o jsonpath='{.spec.mode}'

# Check node VTEP IP (should be set externally)
ssh <node> "ip -br addr"
kubectl get node <node> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/vteps}'
```

**Fix**:
- Ensure the VTEP IP is configured as a primary address on a device on every node
- Verify IP is from VTEP CIDR range, and that only one address per IP family on the node matches
- Example manual configuration:
  ```bash
  ssh <node> "ip link add vtep0 type dummy && ip addr add 100.68.0.10/32 dev vtep0 && ip link set vtep0 up"
  ```

---

### Issue 5: CIDR Exhaustion

**Symptom**: New nodes not getting VTEP IPs.

**Debug**:

```bash
# Count nodes
kubectl get nodes --no-headers | wc -l

# Check VTEP CIDR capacity
# /24 = 256 IPs (minus network/broadcast)
# /16 = 65,536 IPs
kubectl get vtep <name> -o jsonpath='{.spec.cidrs}'
```

**Fix**: Append another CIDR to `spec.cidrs` (up to 20), or widen an existing one.

---

## Best Practices

### 1. Use Appropriate CIDR Size

```yaml
# ✅ Good: /24 for small clusters (<200 nodes)
spec:
  cidrs:
  - "100.64.0.0/24"  # 256 IPs

# ✅ Good: /16 for large clusters (thousands of nodes)
spec:
  cidrs:
  - "100.64.0.0/16"  # 65,536 IPs
```

**Rule of Thumb**: CIDR should support (number of nodes + 20% growth).

---

### 2. Use Non-Overlapping CIDRs

```yaml
# ✅ Good: VTEP CIDR doesn't overlap pod/service CIDRs
VTEP CIDR:    100.64.0.0/16
Pod CIDR:     10.128.0.0/14
Service CIDR: 172.30.0.0/16
```

**Why**: Avoids routing conflicts.

---

### 3. Set the Mode Explicitly

```yaml
# ✅ Good: Unmanaged is the only implemented mode
spec:
  mode: Unmanaged
```

**Why**: Omitting `mode` defaults to `Managed`, which is not yet implemented and leaves the VTEP `Accepted=False`.

---

### 4. Document External IP Assignment (Unmanaged Mode)

```yaml
# ✅ Good: Document external IP assignment process
metadata:
  annotations:
    external-ip-manager: "node provisioning playbook"
    ip-assignment-process: "See docs/evpn-setup.md"
spec:
  mode: Unmanaged
```

**Why**: Clarifies who manages VTEP IPs.

---

### 5. Monitor VTEP Status

```bash
# ✅ Good: Monitor VTEP acceptance
kubectl get vtep -o custom-columns=\
  NAME:.metadata.name,\
  MODE:.spec.mode,\
  CIDRS:.spec.cidrs,\
  ACCEPTED:.status.conditions[?(@.type=="Accepted")].status,\
  REASON:.status.conditions[?(@.type=="Accepted")].reason

# Alert if ACCEPTED != True
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **VTEP creation** | ~2s | CIDR validation + initial setup |
| **VXLAN encapsulation overhead** | 50 bytes | VXLAN (8) + UDP (8) + IP (20) + Ethernet (14) |
| **EVPN convergence** | ~5s | BGP route advertisement + tunnel setup |

---

## EVPN vs Geneve

| Feature | EVPN (with VTEP) | Geneve (default) |
|---------|------------------|------------------|
| **Encapsulation** | VXLAN | Geneve |
| **Overhead** | 50 bytes | 38 bytes |
| **External integration** | ✅ Standard EVPN fabric | ❌ OVN-specific |
| **VM migration** | ✅ Layer 2 stretching | ❌ Geneve-only |
| **Multi-tenant** | ✅ VNI per tenant | ✅ VNI per network |
| **Use case** | External EVPN fabric integration | Standard OVN-K deployments |

**When to Use EVPN/VTEP**:
- Need to integrate with existing EVPN fabric
- Require Layer 2 network stretching (VM migration)
- Want to eliminate double encapsulation (VXLAN + Geneve)

**When to Use Geneve**:
- Standard Kubernetes deployments without external EVPN
- No requirement for external network integration

---

## Related Resources

- **EVPN Enhancement**: [OKEP-5088 EVPN Support](../../okeps/okep-5088-evpn.md)
- **EVPN Feature**: [EVPN Documentation](../../features/bgp-integration/evpn.md)
- **ClusterUserDefinedNetwork**: [ClusterUserDefinedNetwork API](clusteruserdefinednetwork.md) - CUDNs reference a VTEP for EVPN transport
- **FRRouting**: [FRR Website](https://frrouting.org/) - BGP/EVPN implementation
- **VXLAN**: [RFC 7348](https://datatracker.ietf.org/doc/html/rfc7348) - VXLAN specification

---

## API Versions

| Version | Status | Notes |
|---------|--------|-------|
| `k8s.ovn.org/v1` | ✅ Stable | Current version |

**Upgrade Path**: N/A (new CRD in this version).

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | API Documentation Team | Initial VTEP API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
