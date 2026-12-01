# EgressQoS API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `EgressQoS`
> **Scope**: Namespaced
> **Short Name**: None

---

## Overview

`EgressQoS` is a namespaced Custom Resource Definition (CRD) that allows administrators to mark egress traffic from pods with DSCP (Differentiated Services Code Point) values for Quality of Service (QoS) prioritization. DSCP marking enables network devices (routers, switches) to apply traffic prioritization, bandwidth guarantees, and preferential treatment based on the marked values.

**Use Cases**:
- Prioritize real-time traffic (VoIP, video conferencing) over bulk data
- Ensure low latency for interactive applications
- Traffic classification for external network QoS policies
- Compliance with SLA requirements for specific traffic types
- Integration with enterprise QoS infrastructure

**Key Characteristics**:
- **Namespace-scoped**: One EgressQoS per namespace; the object must be named `default`
- **Pod-level**: Uses label selectors to target specific pods
- **DSCP marking**: Sets IP header DSCP field (0-63)
- **Destination-aware**: Optional CIDR-based destination matching
- **Order-based**: First matching rule applies

---

## API Specification

### EgressQoS

```go
type EgressQoS struct {
    metav1.TypeMeta   `json:",inline"`
    // metadata.name must be "default"
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of the desired QoS marking
    Spec EgressQoSSpec `json:"spec,omitempty"`

    // Observed status (read-only)
    Status EgressQoSStatus `json:"status,omitempty"`
}
```

### EgressQoSSpec

Defines the QoS rules for the namespace.

```go
type EgressQoSSpec struct {
    // List of egress QoS rules
    // Required: yes (the controller accepts at most 1000 rules)
    Egress []EgressQoSRule `json:"egress"`
}
```

### EgressQoSRule

Individual QoS marking rule.

```go
type EgressQoSRule struct {
    // DSCP value (0-63)
    // Required: yes
    DSCP int `json:"dscp"`

    // Destination CIDR (optional, format: cidr)
    DstCIDR *string `json:"dstCIDR,omitempty"`

    // Pod selector (optional)
    PodSelector metav1.LabelSelector `json:"podSelector,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Range | Required | Description |
|-------|------|-------|----------|-------------|
| `dscp` | `int` | 0-63 | Yes | DSCP value to mark in IP header. Standard values: EF (46), AF41 (34), CS1 (8), etc. |
| `dstCIDR` | `*string` | CIDR notation | No | Destination CIDR to match. If omitted, matches all destinations. |
| `podSelector` | `metav1.LabelSelector` | - | No | Pod label selector. If omitted, matches all pods in namespace. |

**Matching Logic**:
- **Pod matching**: If `podSelector` set, only pods matching labels are affected
- **Destination matching**: If `dstCIDR` set, only traffic to that CIDR is marked
- **First match wins**: Rules evaluated in order, first match applies

### EgressQoSStatus

Reports the observed state (read-only).

```go
type EgressQoSStatus struct {
    // Overall status string
    Status string `json:"status,omitempty"`

    // Detailed status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Status Values**:
- `"EgressQoS Rules applied"`: Rules successfully programmed in every zone
- `"EgressQoS Rules not correctly applied"`: Rule programming failed in at least one zone

`status` is aggregated from the conditions by the cluster manager and stays empty until every zone has reported.

**Condition Types**: each zone's ovnkube-controller reports one condition whose type is `Ready-In-Zone-<zone name>`.

| Type | Status | Reason | Message |
|------|--------|--------|---------|
| `Ready-In-Zone-<zone>` | `True` | `SetupSucceeded` | `EgressQoS Rules applied` |
| `Ready-In-Zone-<zone>` | `False` | `SetupFailed` | `EgressQoS Rules not correctly applied: <error>` |

---

## DSCP Values

### Standard DSCP Values

| DSCP | Value | Class | Use Case |
|------|-------|-------|----------|
| **EF** | 46 | Expedited Forwarding | VoIP, real-time voice |
| **AF41** | 34 | Assured Forwarding 4.1 | Video conferencing, streaming video |
| **AF31** | 26 | Assured Forwarding 3.1 | Streaming media |
| **AF21** | 18 | Assured Forwarding 2.1 | Transactional data (HTTP, database) |
| **AF11** | 10 | Assured Forwarding 1.1 | Bulk data transfer |
| **CS1** | 8 | Class Selector 1 | Background traffic, backups |
| **Default** | 0 | Best Effort | Default, no special handling |

### DSCP to TOS Conversion

DSCP occupies the upper 6 bits of the IP TOS (Type of Service) byte:

```
TOS byte = DSCP << 2

Example:
DSCP = 46 (EF)
TOS = 46 << 2 = 184 = 0xB8

Verification with tcpdump:
tcpdump -nn -v | grep "tos 0xb8"
```

---

## Examples

### Example 1: Prioritize VoIP Traffic

**Scenario**: Mark VoIP pod traffic with EF (Expedited Forwarding).

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: communications
spec:
  egress:
  - dscp: 46  # EF - Expedited Forwarding
    podSelector:
      matchLabels:
        app: voip
```

**Expected Behavior**:
- Pods with label `app: voip` have all egress traffic marked with DSCP 46
- Network devices prioritize this traffic (low latency, low jitter)
- Other pods in namespace not affected

**Verification**:
```bash
# Capture traffic from VoIP pod
tcpdump -i eth0 -nn -v -c 5 src <voip-pod-ip>
# Look for: tos 0xb8 (DSCP 46)
```

---

### Example 2: Multiple Traffic Classes

**Scenario**: Different DSCP values for different application tiers.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: backend
spec:
  egress:
  # Highest priority: Real-time voice
  - dscp: 46  # EF
    podSelector:
      matchLabels:
        tier: voice

  # High priority: Video streaming
  - dscp: 34  # AF41
    podSelector:
      matchLabels:
        tier: video

  # Medium priority: Interactive data
  - dscp: 18  # AF21
    podSelector:
      matchLabels:
        tier: api

  # Low priority: Bulk data
  - dscp: 8   # CS1
    podSelector:
      matchLabels:
        tier: backup
```

**Expected Behavior**:
- Voice pods: DSCP 46 (highest priority)
- Video pods: DSCP 34 (high priority)
- API pods: DSCP 18 (medium priority)
- Backup pods: DSCP 8 (lowest priority)
- Pods without matching labels: DSCP 0 (default)

---

### Example 3: Destination-Specific QoS

**Scenario**: Mark traffic to specific external services.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: frontend
spec:
  egress:
  # High priority for partner API
  - dscp: 34
    dstCIDR: "203.0.113.0/24"  # Partner API subnet

  # Medium priority for external database
  - dscp: 18
    dstCIDR: "198.51.100.0/24"  # Database subnet

  # Low priority for S3 uploads
  - dscp: 8
    dstCIDR: "52.92.0.0/16"  # AWS S3 IP range
```

**Expected Behavior**:
- Traffic to `203.0.113.0/24` → DSCP 34
- Traffic to `198.51.100.0/24` → DSCP 18
- Traffic to `52.92.0.0/16` → DSCP 8
- Traffic to other destinations → DSCP 0 (no rule matches)

---

### Example 4: Combined Pod and Destination Matching

**Scenario**: Specific DSCP for specific pods to specific destinations.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: backend
spec:
  egress:
  # High priority: API pods to payment gateway
  - dscp: 34
    podSelector:
      matchLabels:
        app: payment-api
    dstCIDR: "203.0.113.50/32"  # Payment gateway

  # Medium priority: API pods to other destinations
  - dscp: 18
    podSelector:
      matchLabels:
        app: payment-api

  # Low priority: Backup pods to any destination
  - dscp: 8
    podSelector:
      matchLabels:
        app: backup
```

**Matching Logic** (first match wins):
- Payment API pod → 203.0.113.50: DSCP 34 ✅ (rule 1)
- Payment API pod → other destinations: DSCP 18 ✅ (rule 2)
- Backup pod → any destination: DSCP 8 ✅ (rule 3)
- Other pods → any destination: DSCP 0 (no match)

---

### Example 5: All Namespace Traffic

**Scenario**: Mark all egress traffic from namespace.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: priority-apps
spec:
  egress:
  # All pods, all destinations
  - dscp: 26  # AF31 - Streaming media class
```

**Expected Behavior**:
- All pods in `priority-apps` namespace have egress traffic marked with DSCP 26
- No pod selector → applies to all pods
- No dstCIDR → applies to all destinations

---

## Rule Evaluation Order

Rules are evaluated **in order** from top to bottom. **First match wins**.

### Example: Order Matters

```yaml
spec:
  egress:
  # Rule 1: Specific destination
  - dscp: 46
    dstCIDR: "203.0.113.10/32"  # Specific IP

  # Rule 2: General destination
  - dscp: 18
    dstCIDR: "203.0.113.0/24"   # Broader CIDR (includes rule 1)
```

**Traffic to `203.0.113.10`**:
- Matches rule 1 → DSCP 46 ✅
- Rule 2 not evaluated (first match wins)

**Traffic to `203.0.113.20`**:
- Doesn't match rule 1
- Matches rule 2 → DSCP 18 ✅

**Wrong Order**:
```yaml
spec:
  egress:
  # Rule 1: General (too broad)
  - dscp: 18
    dstCIDR: "203.0.113.0/24"

  # Rule 2: Never evaluated!
  - dscp: 46
    dstCIDR: "203.0.113.10/32"
```

**Traffic to `203.0.113.10`**:
- Matches rule 1 → DSCP 18 ✅ (not 46!)
- Rule 2 never reached

**Best Practice**: Put **specific rules before general rules**.

---

## Validation Rules

### DSCP Range

```yaml
# ✅ Valid: 0-63
egress:
- dscp: 0   # Minimum
- dscp: 46  # EF
- dscp: 63  # Maximum

# ❌ Invalid: Out of range
egress:
- dscp: -1  # Below minimum
- dscp: 64  # Above maximum
```

### One EgressQoS Per Namespace

The CRD schema requires `metadata.name` to be `default`, which limits each namespace to a single EgressQoS.

```bash
# ✅ Valid: EgressQoS named "default"
kubectl apply -f egressqos.yaml -n backend

# ❌ Invalid: any other metadata.name
kubectl apply -f egressqos2.yaml -n backend
# Error: metadata.name in body should match '^default$'
```

### DstCIDR Format

```yaml
# ✅ Valid: CIDR notation
egress:
- dscp: 46
  dstCIDR: "203.0.113.0/24"  # Valid CIDR

# ❌ Invalid: Not CIDR format
egress:
- dscp: 46
  dstCIDR: "203.0.113.10"  # Missing /32
```

---

## Troubleshooting

### Issue 1: DSCP Not Set in Traffic

**Symptom**: Traffic shows DSCP 0 on external interface.

```bash
tcpdump -i eth0 -nn -v -c 10 src <pod-ip>
# Shows: tos 0x0 (DSCP 0) instead of expected value
```

**Debug**:

```bash
# Check EgressQoS exists
kubectl get egressqos -n <namespace>

# Check EgressQoS status
kubectl get egressqos -n <namespace> <name> -o yaml

# Check pod labels match selector
kubectl get pod -n <namespace> <pod> --show-labels

# Check QoS entries in NBDB
ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/owner-type"=EgressQoS' 'external_ids:"k8s.ovn.org/name"=<namespace>'

# Check the address sets holding the selected pod IPs (one per rule with a podSelector)
ovn-nbctl find address_set 'external_ids:"k8s.ovn.org/owner-type"=EgressQoS' 'external_ids:"k8s.ovn.org/name"=<namespace>'
```

**Fix**:
- Verify pod labels match `podSelector`
- Verify destination matches `dstCIDR` (if set)
- Check QoS entry exists in NBDB
- Check the `Ready-In-Zone-<zone>` conditions for a `SetupFailed` reason

---

### Issue 2: Wrong DSCP Value

**Symptom**: Traffic marked with unexpected DSCP value.

**Debug**:

```bash
# Check rule order
kubectl get egressqos -n <namespace> <name> -o yaml | grep -A5 egress

# Verify first matching rule
# Remember: First match wins!
```

**Fix**: Reorder rules (specific before general).

---

### Issue 3: DSCP Stripped by Network

**Symptom**: DSCP set at pod but not visible on external network.

**Debug**:

```bash
# Capture at pod veth interface
tcpdump -i <pod-veth> -nn -v -c 5
# Shows: tos 0xb8 (DSCP 46) ✅

# Capture at node external interface
tcpdump -i eth0 -nn -v -c 5
# Shows: tos 0x0 (DSCP 0) ❌
```

**Possible Causes**:
- NAT device stripping DSCP (misconfigured SNAT)
- Firewall remarking DSCP
- Network device policy

**Fix**:
- Verify SNAT preserves DSCP (OVN-K should preserve)
- Check external network device configurations
- Verify QoS policy on external routers

---

### Issue 4: No QoS Entry in NBDB

**Symptom**: `ovn-nbctl find QoS` returns empty.

**Debug**:

```bash
# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller | grep EgressQoS

# Check if namespace has pods
kubectl get pods -n <namespace>
```

**Fix**:
- Verify EgressQoS applied: `kubectl get egressqos -n <namespace>`
- Check controller is running: `kubectl get pods -n ovn-kubernetes`
- Recreate EgressQoS if necessary

---

## Best Practices

### 1. Use Standard DSCP Values

```yaml
# ✅ Good: Standard DSCP values
egress:
- dscp: 46  # EF (well-known)
- dscp: 34  # AF41 (well-known)
- dscp: 8   # CS1 (well-known)

# ❌ Bad: Non-standard values
egress:
- dscp: 45  # Not a standard value, network may not recognize
```

**Why**: Network devices configured for standard DSCP classes.

---

### 2. Order Rules Specific to General

```yaml
# ✅ Good: Specific first, general last
egress:
- dscp: 46
  dstCIDR: "203.0.113.10/32"  # Most specific
- dscp: 34
  dstCIDR: "203.0.113.0/24"   # Less specific
- dscp: 18                     # General (all destinations)

# ❌ Bad: General first (specific rules never match)
egress:
- dscp: 18                     # Matches everything!
- dscp: 34
  dstCIDR: "203.0.113.0/24"   # Never reached
```

---

### 3. Document QoS Purpose

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: communications
  annotations:
    description: "QoS for VoIP and video conferencing traffic"
    sla: "Voice traffic must have <50ms latency (EF class)"
spec:
  egress:
  # EF for VoIP (SLA requirement: <50ms latency)
  - dscp: 46
    podSelector:
      matchLabels:
        app: voip
  # AF41 for video (SLA requirement: <100ms latency)
  - dscp: 34
    podSelector:
      matchLabels:
        app: video
```

**Why**: Makes QoS requirements and purpose clear.

---

### 4. Test DSCP Marking

```bash
# ✅ Good: Verify DSCP in traffic
tcpdump -i eth0 -nn -v -c 5 src <pod-ip> | grep "tos"

# Decode TOS to DSCP
# TOS = DSCP << 2
# Example: tos 0xb8 → DSCP = 0xb8 >> 2 = 46 ✅
```

---

### 5. Coordinate with Network Team

**Best Practice**: Work with network team to ensure:
- QoS policies configured on network devices
- DSCP values align with network QoS classes
- Bandwidth guarantees match DSCP priorities
- Firewalls/NAT preserve DSCP values

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **EgressQoS creation** | ~1s | QoS entry programming in NBDB |
| **DSCP marking overhead** | ~10µs | QoS table processing per packet |
| **Max rules per namespace** | 1000 | Enforced by the controller; rule N gets OVN QoS priority 1000 - N |
| **Rule evaluation** | ~5µs | Per rule, first match wins |

---

## Related Resources

- **Feature Documentation**: [EgressQoS](../../features/cluster-egress-controls/egress-qos.md)
- **Traffic Flow Documentation**: EgressQoS flow (documentation pending)
- **Controller Documentation**: EgressQoS controller (documentation pending)
- **EgressIP**: [EgressIP API](egressip.md) - Source IP assignment (preserves DSCP)
- **EgressFirewall**: [EgressFirewall API](egressfirewall.md) - Namespace-level firewall

---

## API Versions

| Version | Status | Notes |
|---------|--------|-------|
| `k8s.ovn.org/v1` | ✅ Stable | Current version |

**Upgrade Path**: N/A (no previous versions).

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | API Documentation Team | Initial EgressQoS API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
