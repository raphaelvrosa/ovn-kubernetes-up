# VTEP API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `VTEP`
> **Scope**: Cluster
> **Short Name**: `vtep`

---

## Overview

`VTEP` (VXLAN Tunnel Endpoint) is a cluster-scoped Custom Resource Definition (CRD) that configures VXLAN tunnel endpoints for EVPN (Ethernet VPN) support in OVN-Kubernetes. It defines the IP address ranges from which VTEP IPs are allocated on nodes to enable EVPN connectivity for User Defined Networks (UDNs).

**Use Cases**:
- Connect Kubernetes UDNs to external EVPN networks
- Enable Layer 2 network stretching for VM migration
- Integrate Kubernetes with existing EVPN fabric
- Support multi-tenant network isolation with EVPN
- Replace Geneve with VXLAN for reduced overhead

**Key Characteristics**:
- **Cluster-scoped**: Single VTEP configuration for the entire cluster
- **EVPN integration**: Works with FRRouting (FRR) for BGP/EVPN
- **Dual-stack support**: IPv4, IPv6, or both
- **Managed or Unmanaged**: Automatic or external VTEP IP allocation
- **Per-node allocation**: Each node gets a VTEP IP from the configured CIDR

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
    // IP ranges for VTEP allocation
    // Required: yes
    CIDRs DualStackCIDRs `json:"cidrs"`

    // VTEP IP management mode (default: Managed)
    // Required: no
    Mode VTEPMode `json:"mode,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `cidrs` | `DualStackCIDRs` | Yes | List of IP ranges (1-2 CIDRs) for VTEP IP allocation. Single CIDR for IPv4-only or IPv6-only. Two CIDRs (one per IP family) for dual-stack. |
| `mode` | `VTEPMode` | No | VTEP IP management mode. Default: `Managed` (OVN-K assigns IPs). `Unmanaged` (external system assigns IPs). |

### DualStackCIDRs

```go
// 1-2 CIDRs (one per IP family)
type DualStackCIDRs []CIDR

type CIDR string  // Max length: 43
```

**Validation**:
- **MinItems**: 1 (at least one CIDR required)
- **MaxItems**: 2 (at most two CIDRs for dual-stack)
- **Dual-stack rule**: If 2 CIDRs specified, they must be from different IP families (one IPv4, one IPv6)
- **CIDR format**: Must be valid network address (e.g., `100.64.0.0/24`, not `100.64.0.5/24`)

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
| `Managed` (default) | OVN-Kubernetes | Standard EVPN deployments. OVN-K automatically allocates VTEP IPs from CIDR to each node. |
| `Unmanaged` | External system (e.g., MetalLB, cloud provider) | Custom IP allocation. OVN-K discovers existing VTEP IPs on nodes without allocating them. |

### VTEPStatus

Reports observed state (read-only).

```go
type VTEPStatus struct {
    // Status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Condition Types**:
- `VTEPReady`: VTEP configuration applied successfully
- `VTEPFailed`: VTEP configuration failed

---

## Examples

### Example 1: Basic IPv4 VTEP (Managed Mode)

**Scenario**: Configure VTEP with IPv4 CIDR for EVPN.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep
spec:
  cidrs:
  - "100.64.0.0/24"
  mode: Managed  # Optional, default is Managed
```

**Expected Behavior**:
- OVN-Kubernetes allocates one VTEP IP per node from `100.64.0.0/24`
- Node 1 → `100.64.0.1`
- Node 2 → `100.64.0.2`
- Node 3 → `100.64.0.3`
- VXLAN tunnels use these IPs as source/destination for EVPN traffic

**Use Case**: Standard EVPN deployment with automatic VTEP IP management.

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
```

**Expected Behavior**:
- Nodes get IPv6 VTEP IPs from `fd00:100:64::/64`
- Node 1 → `fd00:100:64::1`
- Node 2 → `fd00:100:64::2`
- VXLAN tunnels use IPv6 as transport

**Use Case**: IPv6-only EVPN fabric.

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
```

**Expected Behavior**:
- Each node gets both an IPv4 and IPv6 VTEP IP
- Node 1 → `100.67.0.1`, `fd00:100:67::1`
- Node 2 → `100.67.0.2`, `fd00:100:67::2`
- VXLAN tunnels can use either IPv4 or IPv6

**Use Case**: Mixed IPv4/IPv6 EVPN fabric.

**Validation**: The two CIDRs must be from different IP families (one IPv4, one IPv6).

---

### Example 4: Unmanaged Mode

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
- External system (e.g., MetalLB, cloud controller) assigns IPs from `100.68.0.0/24` to nodes
- OVN-Kubernetes discovers existing VTEP IPs on nodes via `ovn-encap-ip` configuration
- VXLAN tunnels use discovered IPs

**Use Case**: Integration with external IP management system.

**Setup Required**:
```bash
# External system must configure VTEP interfaces and IPs on each node
# Example on node:
ovs-vsctl set Open_vSwitch . external_ids:ovn-encap-ip="100.68.0.5"
```

---

### Example 5: Large VTEP CIDR for Scalability

**Scenario**: Large cluster requiring many VTEP IPs.

```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep-large
spec:
  cidrs:
  - "100.64.0.0/16"  # 65,536 IPs
```

**Expected Behavior**:
- CIDR supports up to 65,536 nodes (theoretical)
- Each node allocated one IP from range
- Room for future cluster expansion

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

**UDN Configuration**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: finance-udn
  namespace: finance
spec:
  topology: Layer2
  layer2:
    subnets:
    - "10.1.1.0/24"
```

**VTEP Configuration**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: cluster-vtep
spec:
  cidrs:
  - "100.64.0.0/24"
```

**Result**: Finance UDN traffic between nodes uses VXLAN tunnels with VTEP IPs as endpoints, enabling EVPN integration.

---

## Validation Rules

### CIDR Count

```yaml
# ✅ Valid: 1 CIDR (IPv4 or IPv6)
spec:
  cidrs:
  - "100.64.0.0/24"

# ✅ Valid: 2 CIDRs (dual-stack)
spec:
  cidrs:
  - "100.64.0.0/24"
  - "fd00:100::/64"

# ❌ Invalid: 0 CIDRs
spec:
  cidrs: []
# Error: Must have at least 1 CIDR

# ❌ Invalid: 3 CIDRs
spec:
  cidrs:
  - "100.64.0.0/24"
  - "fd00:100::/64"
  - "192.168.0.0/24"
# Error: Maximum 2 CIDRs allowed
```

### Dual-Stack Validation

```yaml
# ✅ Valid: Different IP families
spec:
  cidrs:
  - "100.64.0.0/24"        # IPv4
  - "fd00:100::/64"        # IPv6

# ❌ Invalid: Same IP family (both IPv4)
spec:
  cidrs:
  - "100.64.0.0/24"        # IPv4
  - "192.168.0.0/24"       # IPv4
# Error: When 2 CIDRs are set, they must be from different IP families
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
# ✅ Valid: Managed (explicit)
spec:
  mode: Managed

# ✅ Valid: Unmanaged
spec:
  mode: Unmanaged

# ✅ Valid: Omit mode (defaults to Managed)
spec:
  cidrs:
  - "100.64.0.0/24"
# mode defaults to Managed

# ❌ Invalid: Unknown mode
spec:
  mode: Auto
# Error: Mode must be "Managed" or "Unmanaged"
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

# Check OVS configuration on node
ssh <node> "ovs-vsctl get Open_vSwitch . external_ids:ovn-encap-ip"
```

**Fix**:
- Verify VTEP resource exists
- Check `mode: Managed` is set (or omitted, defaults to Managed)
- Verify CIDR has available IPs
- Restart ovnkube-node pods:
  ```bash
  kubectl delete pod -n ovn-kubernetes -l app=ovnkube-node
  ```

---

### Issue 2: Dual-Stack Validation Error

**Symptom**: Cannot create VTEP with 2 CIDRs.

**Error**:
```
Error: When 2 CIDRs are set, they must be from different IP families
```

**Debug**:

```bash
# Check CIDR IP families
kubectl get vtep <name> -o jsonpath='{.spec.cidrs}'
```

**Fix**: Ensure one CIDR is IPv4 and the other is IPv6:

```yaml
spec:
  cidrs:
  - "100.64.0.0/24"        # IPv4 ✅
  - "fd00:100:64::/64"     # IPv6 ✅
```

---

### Issue 3: VXLAN Tunnels Not Established

**Symptom**: No VXLAN tunnels between nodes.

**Debug**:

```bash
# Check OVS tunnel ports on node
ssh <node> "ovs-vsctl show | grep -A5 'type: vxlan'"

# Check VTEP IPs
ssh <node> "ovs-vsctl get Open_vSwitch . external_ids:ovn-encap-ip"

# Check tunnel status
ssh <node> "ovs-ofctl dump-ports br-int | grep vxlan"
```

**Fix**:
- Verify VTEP IPs are reachable between nodes
- Check firewall allows VXLAN port (UDP 4789)
- Verify OVN configuration:
  ```bash
  ovn-nbctl show | grep encap
  ```

---

### Issue 4: Unmanaged Mode Not Working

**Symptom**: Unmanaged mode doesn't discover VTEP IPs.

**Debug**:

```bash
# Check mode
kubectl get vtep <name> -o jsonpath='{.spec.mode}'

# Check node VTEP IP (should be set externally)
ssh <node> "ovs-vsctl get Open_vSwitch . external_ids:ovn-encap-ip"
```

**Fix**:
- Ensure external system has configured `ovn-encap-ip` on nodes
- Verify IP is from VTEP CIDR range
- Example manual configuration:
  ```bash
  ssh <node> "ovs-vsctl set Open_vSwitch . external_ids:ovn-encap-ip=100.68.0.10"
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

**Fix**: Use larger CIDR or remove unused node allocations.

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

### 3. Use Managed Mode for Standard Deployments

```yaml
# ✅ Good: Let OVN-K handle VTEP IP allocation
spec:
  mode: Managed  # or omit (defaults to Managed)
```

**Why**: Simplifies operations, automatic per-node allocation.

---

### 4. Document External IP Assignment (Unmanaged Mode)

```yaml
# ✅ Good: Document external IP assignment process
metadata:
  annotations:
    external-ip-manager: "MetalLB v0.13.7"
    ip-assignment-process: "See docs/evpn-setup.md"
spec:
  mode: Unmanaged
```

**Why**: Clarifies who manages VTEP IPs.

---

### 5. Monitor VTEP Status

```bash
# ✅ Good: Monitor VTEP readiness
kubectl get vtep -o custom-columns=\
  NAME:.metadata.name,\
  MODE:.spec.mode,\
  CIDRS:.spec.cidrs,\
  READY:.status.conditions[?(@.type=="VTEPReady")].status

# Alert if READY != True
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **VTEP creation** | ~2s | CIDR validation + initial setup |
| **VTEP IP allocation (per node)** | ~1s | In Managed mode |
| **VXLAN encapsulation overhead** | 50 bytes | VXLAN (8) + UDP (8) + IP (20) + Ethernet (14) |
| **EVPN convergence** | ~5s | BGP route advertisement + tunnel setup |
| **Max VTEP IPs per cluster** | 65,536 | /16 CIDR limit (practical limit) |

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
- **Multi-VTEP**: [Multi-VTEP Documentation](../../features/multiple-networks/multi-vtep.md)
- **UserDefinedNetwork**: [UserDefinedNetwork API](userdefinednetwork.md) - UDNs used with EVPN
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
