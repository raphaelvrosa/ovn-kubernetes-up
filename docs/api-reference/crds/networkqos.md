# NetworkQoS API Reference

> **API Version**: `k8s.ovn.org/v1alpha1`
> **Kind**: `NetworkQoS`
> **Scope**: Namespaced
> **Short Name**: None
> **Status**: ⚠️ Alpha

---

## Overview

`NetworkQoS` is a namespaced Custom Resource Definition (CRD) that provides advanced Quality of Service features for pod traffic, including DSCP marking **and** bandwidth policing/metering. Unlike EgressQoS (which only marks DSCP), NetworkQoS can enforce rate limits on traffic matching specific classifiers.

**Use Cases**:
- Rate limiting egress traffic to prevent bandwidth saturation
- DSCP marking with traffic policing for comprehensive QoS
- Per-destination bandwidth limits (e.g., limit S3 upload bandwidth)
- Protecting critical traffic from noisy neighbors
- Compliance with network bandwidth quotas

**Key Characteristics**:
- **Namespace-scoped**: Multiple NetworkQoS resources are allowed per namespace
- **DSCP marking**: Sets IP header DSCP field (0-63)
- **Bandwidth policing**: Enforces rate limits (kbps) with burst allowance
- **Classifier-based**: Matches destination (IP/pod/namespace) and ports
- **Priority-based**: 0-100 priority (higher number = higher priority)

**Status**: ⚠️ Alpha - API may change in future versions.

---

## API Specification

### NetworkQoS

```go
type NetworkQoS struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of QoS rules
    Spec Spec `json:"spec,omitempty"`

    // Observed status (read-only)
    Status Status `json:"status,omitempty"`
}
```

### Spec

Defines the QoS rules and selectors.

```go
type Spec struct {
    // Network selectors (optional, 1-5 entries when set)
    // Immutable after creation
    NetworkSelectors crdtypes.NetworkSelectors `json:"networkSelectors,omitempty"`

    // Pod selector (optional)
    PodSelector metav1.LabelSelector `json:"podSelector,omitempty"`

    // Priority (0-100, higher = more important)
    // Required: yes
    Priority int `json:"priority"`

    // Egress rules (max 20 rules)
    // Required: yes
    Egress []Rule `json:"egress"`
}
```

**Field Descriptions**:

| Field | Type | Range | Required | Description |
|-------|------|-------|----------|-------------|
| `networkSelectors` | `NetworkSelectors` | 1-5 entries | No | Selects which networks to apply QoS. Only `ClusterUserDefinedNetworks` and `NetworkAttachmentDefinitions` selection types are accepted; at most one entry per `networkSelectionType`. If omitted, the default network is used. **Immutable**. |
| `podSelector` | `metav1.LabelSelector` | - | No | Pod label selector. If omitted, applies to all pods in namespace. |
| `priority` | `int` | 0-100 | Yes | QoS priority. Higher number = higher priority. Multiple NetworkQoS resources evaluated by priority. |
| `egress` | `[]Rule` | Max 20 | Yes | List of egress rules. Within one NetworkQoS, a rule that appears later in the list takes precedence over the earlier ones. |

### Rule

Individual QoS rule with DSCP and/or bandwidth limits.

```go
type Rule struct {
    // DSCP value (0-63)
    // Required: yes
    DSCP int `json:"dscp"`

    // Classifier for matching traffic (optional)
    Classifier Classifier `json:"classifier"`

    // Bandwidth limits (optional)
    Bandwidth Bandwidth `json:"bandwidth"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `dscp` | `int` | Yes | DSCP value (0-63) to mark matched traffic. |
| `classifier` | `Classifier` | No | Traffic classifier (destination + ports). If omitted, matches all traffic. |
| `bandwidth` | `Bandwidth` | No | Bandwidth policing (rate + burst limits). If omitted, no rate limiting. |

### Classifier

Defines traffic matching criteria.

```go
type Classifier struct {
    // Destination selectors (optional, max 100 items)
    To []Destination `json:"to"`

    // Port and protocol selectors (optional)
    Ports []*Port `json:"ports"`
}
```

**Field Descriptions**:

| Field | Type | Description |
|-------|------|-------------|
| `to` | `[]Destination` | Destination selectors (IP blocks, pod selectors, namespace selectors). At most 100 entries. If omitted, matches all destinations. |
| `ports` | `[]*Port` | Port and protocol selectors. If omitted, matches all ports/protocols. |

### Destination

Specifies destination for traffic matching.

```go
type Destination struct {
    // Pod selector (optional)
    PodSelector *metav1.LabelSelector `json:"podSelector,omitempty"`

    // Namespace selector (optional)
    NamespaceSelector *metav1.LabelSelector `json:"namespaceSelector,omitempty"`

    // IP block (optional)
    IPBlock *IPBlock `json:"ipBlock,omitempty"`
}

type IPBlock struct {
    // CIDR or single IP address
    // Required: yes
    CIDR CIDR `json:"cidr"`

    // CIDRs or single IPs excluded from cidr (optional, max 25 items)
    Except []CIDR `json:"except,omitempty"`
}

type CIDR string  // CIDR or IP address, max length: 49
```

**Field Descriptions**:

| Field | Type | Description |
|-------|------|-------------|
| `podSelector` | `*metav1.LabelSelector` | Selects destination pods by labels. Can combine with `namespaceSelector`. |
| `namespaceSelector` | `*metav1.LabelSelector` | Selects destination namespaces. Can combine with `podSelector`. |
| `ipBlock` | `*IPBlock` | Destination selected by `cidr` (a CIDR or a single IP address, IPv4 or IPv6), with optional `except` exclusions (max 25). **Cannot combine** with pod/namespace selectors. |

**Validation**: Cannot specify both `ipBlock` and `podSelector`/`namespaceSelector`.

### Port

Port and protocol specification.

```go
type Port struct {
    // Protocol: "TCP", "UDP", or "SCTP" (optional)
    Protocol string `json:"protocol"`

    // Port number (1-65535, optional)
    Port *int32 `json:"port"`
}
```

### Bandwidth

Bandwidth policing configuration.

```go
type Bandwidth struct {
    // Rate limit in kbps (1-4294967295)
    Rate uint32 `json:"rate"`

    // Burst allowance in kilobits (1-4294967295)
    Burst uint32 `json:"burst"`
}
```

**Field Descriptions**:

| Field | Type | Range | Description |
|-------|------|-------|-------------|
| `rate` | `uint32` | 1-4,294,967,295 kbps | Maximum sustained rate. Traffic exceeding this rate is dropped. |
| `burst` | `uint32` | 1-4,294,967,295 kb | Burst allowance. Allows short bursts above `rate`. Requires `rate` to be set. |

### Status

Reports the observed state (read-only).

```go
type Status struct {
    // Concise status string
    Status string `json:"status,omitempty"`

    // Per-zone conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Status Values** (aggregated by the cluster manager once every zone has reported):
- `"NetworkQoS Destinations applied"`: Applied in every zone
- `"NetworkQoS Destinations not correctly applied"`: Failed in at least one zone

**Condition Types**: each zone reports one condition of type `Ready-In-Zone-<zone name>`, with status `True` and reason `Success`, or status `False` and reason `Failed` (the message carries the error).

**Policing Behavior** (`Bandwidth`):
- **Rate**: Maximum sustained bandwidth (e.g., 10,000 kbps = 10 Mbps)
- **Burst**: Token bucket size allowing short bursts (e.g., 1,000 kb = 1 Mb burst)
- **Drop**: Traffic exceeding rate+burst is dropped

---

## Examples

### Example 1: DSCP Marking with Rate Limiting

**Scenario**: Limit S3 upload bandwidth to 10 Mbps with DSCP marking.

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: s3-upload-limit
  namespace: backup
spec:
  priority: 50

  egress:
  - dscp: 8  # CS1 - Background traffic
    classifier:
      to:
      - ipBlock:
          cidr: 52.92.0.0/16  # AWS S3 IP range
      ports:
      - protocol: TCP
        port: 443
    bandwidth:
      rate: 10000   # 10 Mbps
      burst: 2000   # 2 Mb burst
```

**Expected Behavior**:
- Traffic to S3 (52.92.0.0/16:443) marked with DSCP 8
- Rate limited to 10 Mbps sustained, 2 Mb burst
- Traffic exceeding limits is dropped

**Use Case**: Prevent backup jobs from saturating network bandwidth.

---

### Example 2: Multi-Tier Priority QoS

**Scenario**: Different QoS for different traffic types.

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: multi-tier-qos
  namespace: backend
spec:
  priority: 75  # High priority

  egress:
  # Rule 1: VoIP - highest priority, no rate limit
  - dscp: 46  # EF
    classifier:
      to:
      - podSelector:
          matchLabels:
            tier: voice

  # Rule 2: Database - high priority, moderate limit
  - dscp: 34  # AF41
    classifier:
      to:
      - podSelector:
          matchLabels:
            app: postgres
      ports:
      - protocol: TCP
        port: 5432
    bandwidth:
      rate: 50000  # 50 Mbps
      burst: 5000

  # Rule 3: Bulk data - low priority, strict limit
  - dscp: 8  # CS1
    classifier:
      to:
      - namespaceSelector:
          matchLabels:
            tier: storage
    bandwidth:
      rate: 5000  # 5 Mbps
      burst: 1000
```

**Expected Behavior**:
- VoIP: DSCP 46, no rate limit (critical)
- Database: DSCP 34, 50 Mbps limit
- Bulk data: DSCP 8, 5 Mbps limit (lowest priority)

---

### Example 3: Per-Destination Rate Limiting

**Scenario**: Limit traffic to different external services.

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: external-limits
  namespace: frontend
spec:
  priority: 50

  egress:
  # Partner API: Higher bandwidth
  - dscp: 34
    classifier:
      to:
      - ipBlock:
          cidr: 203.0.113.0/24
    bandwidth:
      rate: 100000  # 100 Mbps
      burst: 10000

  # Public CDN: Lower bandwidth
  - dscp: 18
    classifier:
      to:
      - ipBlock:
          cidr: 198.51.100.0/24
    bandwidth:
      rate: 20000  # 20 Mbps
      burst: 2000
```

---

### Example 4: Pod-Specific QoS

**Scenario**: Apply QoS only to specific pods.

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: critical-app-qos
  namespace: production
spec:
  podSelector:
    matchLabels:
      criticality: high

  priority: 90  # Very high priority

  egress:
  - dscp: 46  # EF - Expedited Forwarding
    classifier:
      to:
      - ipBlock:
          cidr: 0.0.0.0/0  # All destinations
    bandwidth:
      rate: 1000000  # 1 Gbps
      burst: 100000
```

**Expected Behavior**:
- Only pods with label `criticality: high` get QoS
- Other pods in namespace not affected

---

### Example 5: NetworkQoS with ClusterUserDefinedNetwork

**Scenario**: Apply QoS on specific CUDN.

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: cudn-qos
  namespace: backend
spec:
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          network: production

  priority: 60

  egress:
  - dscp: 34
    bandwidth:
      rate: 50000
      burst: 5000
```

**Expected Behavior**:
- QoS applied only on pods using CUDN with label `network: production`
- Other networks unaffected

---

## Priority Evaluation

Multiple NetworkQoS resources in a namespace are evaluated by priority:

```
Priority Hierarchy:
  Priority 100: Highest (evaluated first)
       ↓
  Priority 75
       ↓
  Priority 50
       ↓
  Priority 0: Lowest (evaluated last)
```

### Example: Multiple NetworkQoS

```yaml
# High priority NetworkQoS
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: critical-qos
  namespace: backend
spec:
  priority: 90  # Higher
  egress:
  - dscp: 46
    classifier:
      to:
      - ipBlock:
          cidr: 203.0.113.10/32  # Critical service
---
# Lower priority NetworkQoS
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: default-qos
  namespace: backend
spec:
  priority: 50  # Lower
  egress:
  - dscp: 18
    classifier:
      to:
      - ipBlock:
          cidr: 0.0.0.0/0  # All traffic
```

**Evaluation**:
- Traffic to `203.0.113.10` → Matches `critical-qos` (priority 90) → DSCP 46 ✅
- Traffic to other IPs → Matches `default-qos` (priority 50) → DSCP 18

---

## Validation Rules

### Priority Range

```yaml
# ✅ Valid: 0-100
spec:
  priority: 0    # Minimum
  priority: 50   # Medium
  priority: 100  # Maximum

# ❌ Invalid: Out of range
spec:
  priority: -1   # Below minimum
  priority: 101  # Above maximum
```

### Max Rules Per NetworkQoS

```yaml
# ✅ Valid: ≤ 20 rules
spec:
  egress:
  - dscp: 46  # Rule 1
  - dscp: 34  # Rule 2
  # ... up to rule 20

# ❌ Invalid: > 20 rules
spec:
  egress:
  - dscp: 46
  # ... 21 rules total
# Error: spec.egress: Too many: 21: must have at most 20 items
```

### Destination Exclusivity

```yaml
# ✅ Valid: ipBlock only
classifier:
  to:
  - ipBlock:
      cidr: 203.0.113.0/24

# ✅ Valid: podSelector + namespaceSelector
classifier:
  to:
  - podSelector:
      matchLabels:
        app: api
    namespaceSelector:
      matchLabels:
        tier: backend

# ❌ Invalid: ipBlock + podSelector
classifier:
  to:
  - ipBlock:
      cidr: 203.0.113.0/24
    podSelector:  # Cannot combine!
      matchLabels:
        app: api
```

### NetworkSelectors Immutability

```yaml
# After creation, networkSelectors cannot be changed
# Error: networkSelector is immutable
```

**Workaround**: Delete and recreate NetworkQoS.

---

## Troubleshooting

### Issue 1: Bandwidth Limit Not Applied

**Symptom**: Traffic exceeds configured rate limit.

**Debug**:

```bash
# Check NetworkQoS status
kubectl get networkqos -n <namespace>

# Check QoS entries (the bandwidth column holds rate and burst)
ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS'

# Monitor actual bandwidth
iftop -i <interface>
```

**Fix**:
- Verify `rate` and `burst` values are set
- Check pod matches `podSelector`
- Check destination matches `classifier.to`
- Verify priority is higher than conflicting NetworkQoS

---

### Issue 2: DSCP Not Marked

**Symptom**: Traffic shows DSCP 0.

**Debug**:

```bash
# Check DSCP in traffic
tcpdump -i eth0 -nn -v -c 10 src <pod-ip> | grep "tos"

# Check QoS programming
ovn-nbctl find QoS dscp=<expected-value>
```

**Fix**: Same as EgressQoS troubleshooting (see [EgressQoS API](egressqos.md)).

---

### Issue 3: Wrong Priority Evaluation

**Symptom**: Lower priority NetworkQoS taking effect instead of higher.

**Debug**:

```bash
# List all NetworkQoS with priorities
kubectl get networkqos -n <namespace> -o custom-columns=\
  NAME:.metadata.name,PRIORITY:.spec.priority

# Check which rule matches
# Higher priority number = higher precedence
```

**Fix**: Adjust priorities to ensure correct evaluation order.

---

## Best Practices

### 1. Use Priority for Layered QoS

```yaml
# ✅ Good: High priority for critical, low for general
# Critical services: priority 90
# Normal services: priority 50
# Background/bulk: priority 10
```

---

### 2. Set Reasonable Rate Limits

```yaml
# ✅ Good: Leave headroom for bursts
bandwidth:
  rate: 10000   # 10 Mbps sustained
  burst: 2000   # 2 Mb burst (20% of 1s rate)

# ❌ Risky: No burst allowance
bandwidth:
  rate: 10000
  # burst omitted (0 is not a valid value, minimum is 1): may drop legitimate bursts
```

**Rule of Thumb**: Burst = 10-20% of rate * 1 second

---

### 3. Monitor Drops Due to Policing

```bash
# ✅ Good: Review the configured rate limits
ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS' | grep bandwidth

# Alert on excessive drops (may indicate too-strict limits)
```

---

### 4. Combine DSCP and Bandwidth Carefully

```yaml
# ✅ Good: High DSCP + generous bandwidth for critical
- dscp: 46  # High priority
  bandwidth:
    rate: 100000  # High limit

# ✅ Good: Low DSCP + strict bandwidth for bulk
- dscp: 8  # Low priority
  bandwidth:
    rate: 5000  # Low limit
```

**Why**: DSCP indicates priority, bandwidth enforces limits. Align both.

---

### 5. Test Before Production

```bash
# ✅ Good: Test rate limiting in non-production
# Use iperf3 to verify actual throughput matches expected rate
iperf3 -c <destination> -b 20M  # Test 20 Mbps
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **NetworkQoS creation** | ~1-2s | Meter + QoS programming |
| **DSCP marking overhead** | ~10µs | Per packet |
| **Metering overhead** | ~20µs | Token bucket check per packet |
| **Max rules per NetworkQoS** | 20 | Hard limit (`MaxItems`) |

---

## Comparison: NetworkQoS vs EgressQoS

| Feature | NetworkQoS (v1alpha1) | EgressQoS (v1) |
|---------|----------------------|----------------|
| **DSCP marking** | ✅ Yes | ✅ Yes |
| **Bandwidth policing** | ✅ Yes (rate + burst) | ❌ No |
| **Priority** | 0-100 (multi-QoS support) | N/A (single per namespace) |
| **Destination matching** | IP, pod, namespace selectors | CIDR only |
| **Port matching** | ✅ Yes | ❌ No |
| **Network selection** | CUDN, NAD | Default only |
| **Max rules** | 20 per NetworkQoS | 1000 |
| **API stability** | ⚠️ Alpha | ✅ Stable |

**When to Use NetworkQoS**:
- Need bandwidth policing/rate limiting
- Advanced destination matching (pod/namespace selectors)
- Multiple QoS policies with priority hierarchy
- CUDN-specific QoS

**When to Use EgressQoS**:
- Only need DSCP marking (no rate limiting)
- Stable API required (production)
- Simple CIDR-based destination matching sufficient

---

## Related Resources

- **Feature Documentation**: [NetworkQoS overview](../../features/network-qos/overview.md), [usage guide](../../features/network-qos/usage-guide.md)
- **EgressQoS**: [EgressQoS API](egressqos.md) - Stable DSCP marking (no bandwidth policing)
- **NetworkPolicy**: [Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/) - ACL-based filtering

---

## API Versions

| Version | Status | Notes |
|---------|--------|-------|
| `k8s.ovn.org/v1alpha1` | ⚠️ Alpha | Current version. API may change. |

**Stability**: Alpha - Use with caution in production. API may change in future versions without backward compatibility guarantees.

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | API Documentation Team | Initial NetworkQoS API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
