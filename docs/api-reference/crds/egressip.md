# EgressIP API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `EgressIP`
> **Scope**: Cluster
> **Short Name**: `eip`

---

## Overview

`EgressIP` is a cluster-scoped Custom Resource Definition (CRD) that allows administrators to assign fixed source IP addresses to egress traffic originating from specific pods. When a pod matches the EgressIP selectors, all its outbound traffic (pod-to-external) will be Source NATted (SNAT) to the assigned EgressIP address instead of the node's IP.

**Use Cases**:
- External services with IP-based allowlisting
- Predictable source IPs for audit/compliance
- Multi-tenant environments requiring source IP separation
- Integration with external firewalls/security appliances

**Key Characteristics**:
- **Cluster-scoped**: Not namespaced, applies across multiple namespaces
- **Pod-level**: Uses label selectors to target specific pods
- **HA-capable**: Supports multiple EgressIPs with automatic assignment
- **Failover**: Automatic reassignment on node failure

---

## API Specification

### EgressIP

```go
type EgressIP struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of the desired behavior of EgressIP
    Spec EgressIPSpec `json:"spec"`

    // Observed status of EgressIP (read-only)
    Status EgressIPStatus `json:"status,omitempty"`
}
```

### EgressIPSpec

Defines the desired state of the EgressIP resource.

```go
type EgressIPSpec struct {
    // List of egress IP addresses (IPv4 and/or IPv6)
    // Required: yes
    EgressIPs []string `json:"egressIPs"`

    // Label selector for namespaces
    // Required: yes
    NamespaceSelector metav1.LabelSelector `json:"namespaceSelector"`

    // Label selector for pods (optional)
    // If not set, applies to all pods in matched namespaces
    PodSelector metav1.LabelSelector `json:"podSelector,omitempty"`

    // Label selector for the nodes that can host these EgressIPs (optional)
    // Default: {matchExpressions: [{key: k8s.ovn.org/egress-assignable, operator: Exists}]}
    EgressNodeSelector *metav1.LabelSelector `json:"egressNodeSelector,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `egressIPs` | `[]string` | Yes | List of IP addresses to use for egress traffic. Can be IPv4 (`203.0.113.10`) or IPv6 (`2001:db8::1`). Multiple IPs provide HA and load distribution. |
| `namespaceSelector` | `metav1.LabelSelector` | Yes | Selects namespaces whose pods should use these EgressIPs. Uses standard Kubernetes label selector syntax (`matchLabels`, `matchExpressions`). |
| `podSelector` | `metav1.LabelSelector` | No | Further filters pods within selected namespaces. If omitted, applies to all pods in matched namespaces. Intersects with `namespaceSelector`. |
| `egressNodeSelector` | `*metav1.LabelSelector` | No | Limits the nodes that can host the EgressIPs of this object. When omitted, the CRD default is applied: `{matchExpressions: [{key: k8s.ovn.org/egress-assignable, operator: Exists}]}`. An explicit selector replaces the default (the `egress-assignable` label is then not required). An empty selector (`{}`) matches all nodes, including control plane nodes. It does not reserve the matched nodes for this object. |

### EgressIPStatus

Reports the observed state of the EgressIP resource (read-only).

```go
type EgressIPStatus struct {
    // List of assigned egress IPs and their node assignments
    // Required (the CRD does not enable the status subresource)
    Items []EgressIPStatusItem `json:"items"`
}

type EgressIPStatusItem struct {
    // Node name where this EgressIP is assigned
    Node string `json:"node"`

    // The egress IP address assigned to this node
    EgressIP string `json:"egressIP"`
}
```

**Field Descriptions**:

| Field | Type | Description |
|-------|------|-------------|
| `items` | `[]EgressIPStatusItem` | List of EgressIP-to-node assignments. Each entry shows which EgressIP is assigned to which node. |
| `items[].node` | `string` | Name of the node hosting this EgressIP. |
| `items[].egressIP` | `string` | The IP address assigned to this node. |

---

## Examples

### Example 1: Basic EgressIP

**Scenario**: Assign a single EgressIP to all pods in the `production` namespace.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  egressIPs:
  - 203.0.113.10
  namespaceSelector:
    matchLabels:
      env: production
```

**Expected Behavior**:
- All pods in namespaces with label `env=production` will use `203.0.113.10` as source IP for egress traffic
- Cluster manager assigns EgressIP to an egress-assignable node
- Gateway router on that node performs SNAT (pod IP → 203.0.113.10)

**Verification**:
```bash
# Check status
kubectl get egressip production-egressip
# NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
# production-egressip   203.0.113.10     node1           203.0.113.10

# Test from pod
kubectl exec -n production frontend-pod -- curl -s https://ifconfig.me
# Returns: 203.0.113.10
```

---

### Example 2: Multiple EgressIPs for HA

**Scenario**: Use multiple EgressIPs for high availability and load distribution.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: backend-egressip-ha
spec:
  egressIPs:
  - 203.0.113.10
  - 203.0.113.11
  - 203.0.113.12
  namespaceSelector:
    matchLabels:
      tier: backend
```

**Expected Behavior**:
- Three EgressIPs assigned to three different egress-assignable nodes (when at least three are available)
- Egress traffic of the matched pods is balanced across the assigned EgressIPs
- If a node fails, its EgressIP is reassigned to another eligible node

**Status**:
```bash
kubectl get egressip backend-egressip-ha -o yaml
# status:
#   items:
#   - egressIP: 203.0.113.10
#     node: node1
#   - egressIP: 203.0.113.11
#     node: node2
#   - egressIP: 203.0.113.12
#     node: node3
```

---

### Example 3: Namespace + Pod Selector

**Scenario**: Apply EgressIP only to specific pods within namespaces.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: api-gateway-egressip
spec:
  egressIPs:
  - 203.0.113.20
  namespaceSelector:
    matchLabels:
      tier: backend
  podSelector:
    matchLabels:
      app: api-gateway
```

**Expected Behavior**:
- Only pods with label `app=api-gateway` in namespaces with `tier=backend` use EgressIP
- Other pods in `tier=backend` namespaces use default node IP for egress

**Example Pods**:
- `backend/api-gateway-pod` (labels: `app=api-gateway`) → Uses `203.0.113.20` ✅
- `backend/database-pod` (no `app` label) → Uses node IP ❌
- `frontend/api-gateway-pod` (namespace not matched) → Uses node IP ❌

---

### Example 4: IPv6 EgressIP

**Scenario**: Use IPv6 for egress traffic.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: ipv6-egressip
spec:
  egressIPs:
  - 2001:db8:1::10
  namespaceSelector:
    matchLabels:
      ipv6-enabled: "true"
```

**Expected Behavior**:
- Egress traffic SNATted to IPv6 address `2001:db8:1::10`
- Requires IPv6-capable nodes and network
- Works with dual-stack clusters (IPv4 + IPv6)

---

### Example 5: MatchExpressions Selector

**Scenario**: Use advanced label selectors with operators.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: multi-tenant-egressip
spec:
  egressIPs:
  - 203.0.113.30
  namespaceSelector:
    matchExpressions:
    - key: tenant
      operator: In
      values:
      - tenant-a
      - tenant-b
    - key: env
      operator: NotIn
      values:
      - development
  podSelector:
    matchExpressions:
    - key: external-access
      operator: Exists
```

**Expected Behavior**:
- Matches namespaces where:
  - `tenant` label is `tenant-a` OR `tenant-b`
  - `env` label is NOT `development`
- Within matched namespaces, only pods with `external-access` label use EgressIP
- Provides fine-grained control for multi-tenant environments

---

## Node Eligibility

For an EgressIP to be assigned to a node, the node must meet these criteria:

### 1. Egress-Assignable Label

By default, a node must have the `k8s.ovn.org/egress-assignable` label:

```bash
kubectl label node node1 k8s.ovn.org/egress-assignable=""
```

**Without this label**, nodes are not considered for EgressIP assignment, unless the EgressIP sets its own `egressNodeSelector`.

The node must also carry the `k8s.ovn.org/host-cidrs` annotation (set automatically at node bootstrap).

### 2. Node Selector (Optional in EgressIP)

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: zone-specific-egressip
spec:
  egressIPs:
  - 203.0.113.40
  namespaceSelector:
    matchLabels:
      env: production
  egressNodeSelector:
    matchLabels:
      egress-zone: us-east-1a
```

**Effect**: EgressIP only assigned to nodes with label `egress-zone=us-east-1a`. The explicit selector replaces the default, so the `k8s.ovn.org/egress-assignable` label is not required on those nodes.

---

## Validation Rules

### EgressIP Addresses

```yaml
egressIPs:
- 203.0.113.10      # ✅ Valid IPv4
- 2001:db8::1       # ✅ Valid IPv6
- 10.128.0.10       # ⚠️  Valid, but may conflict with cluster pod network
- 192.168.1.1       # ⚠️  Valid, but may conflict with node network
- invalid-ip        # ❌ Invalid: not an IP address
- 203.0.113.10/32   # ❌ Invalid: should not include CIDR notation
```

The CRD schema types `egressIPs` as plain strings; invalid values are rejected by the controller (the IP is never assigned), not at admission.

**Best Practices**:
- Use public IPs or dedicated egress IP range
- Avoid overlap with cluster pod network (e.g., `10.128.0.0/14`)
- Avoid overlap with node network (e.g., `192.168.1.0/24`)
- Ensure IPs are routable from nodes

### Selectors

```yaml
namespaceSelector:
  matchLabels:
    env: production   # ✅ Valid

namespaceSelector: {} # ⚠️  Valid: empty selector matches all namespaces
```

**Requirement**: `namespaceSelector` is a required field. The schema does not restrict its content; standard label selector semantics apply.

### Multiple EgressIPs

```yaml
egressIPs:
- 203.0.113.10
- 203.0.113.11
- 203.0.113.12
# ✅ Valid: multiple IPs for HA and load distribution
```

**Distribution**: Cluster manager distributes IPs across eligible nodes.

---

## Status Conditions

The EgressIP status reports assignment state:

### Successful Assignment

```yaml
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
```

**Meaning**: EgressIP `203.0.113.10` assigned to `node1`, active.

### Partial Assignment

```yaml
spec:
  egressIPs:
  - 203.0.113.10
  - 203.0.113.11
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
  # 203.0.113.11 not assigned (no eligible nodes)
```

**Meaning**: Only one of two EgressIPs assigned (insufficient nodes).

### No Assignment

```yaml
spec:
  egressIPs:
  - 203.0.113.10
status:
  items: []
```

**Possible Causes**:
- No nodes with `k8s.ovn.org/egress-assignable` label
- Node capacity exhausted (cloud platforms)
- `egressNodeSelector` doesn't match any nodes
- All eligible nodes are down

---

## Traffic Flow

### Same-Node Flow

**Pod on same node as EgressIP**:

```
Pod (10.128.0.10) → Node Switch → Gateway Router (SNAT) → External
  Source: 10.128.0.10 → 203.0.113.10 (EgressIP)
```

### Cross-Node Flow

**Pod on different node than EgressIP**:

```
Pod (node2, 10.128.0.20) → Transit Switch → Gateway Router (node1, SNAT) → External
  Source: 10.128.0.20 → 203.0.113.10 (EgressIP)

Via: Policy route redirects to node1 via transit switch
```

**Additional Latency**: ~2ms for cross-node redirect.

---

## Troubleshooting

### Issue 1: EgressIP Not Assigned

**Symptom**: `kubectl get egressip` shows no assigned node.

```bash
kubectl get egressip production-egressip
# NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
# production-egressip   203.0.113.10     <none>          <none>
```

**Debug**:

```bash
# Check egress-assignable nodes
kubectl get nodes -l k8s.ovn.org/egress-assignable

# If empty, label nodes
kubectl label node node1 k8s.ovn.org/egress-assignable=""

# Check cluster manager logs
kubectl logs -n ovn-kubernetes ovnkube-cluster-manager-<pod> | grep EgressIP
```

**Fix**: Label at least one node with `k8s.ovn.org/egress-assignable` (or set `egressNodeSelector` to match existing nodes).

---

### Issue 2: Pod Not Using EgressIP

**Symptom**: Pod still uses node IP instead of EgressIP.

```bash
kubectl exec -n production frontend-pod -- curl -s https://ifconfig.me
# Returns: 192.168.1.10 (node IP) instead of 203.0.113.10 (EgressIP)
```

**Debug**:

```bash
# Check if pod namespace matches selector
kubectl get namespace production -o jsonpath='{.metadata.labels}'

# Check EgressIP status
kubectl get egressip production-egressip -o yaml

# Check NAT rules on gateway router
ovn-nbctl lr-nat-list GR_node1 | grep 203.0.113.10

```

**Fix**: Verify namespace/pod labels match EgressIP selectors, check NAT rules exist.

---

### Issue 3: Cross-Node Traffic Not Working

**Symptom**: Pods on different nodes can't use EgressIP.

**Debug**:

```bash
# Check transit switch exists
ovn-nbctl show | grep transit

# Check policy routes
ovn-nbctl lr-policy-list ovn_cluster_router | grep reroute

# Check tunnel connectivity
ovs-vsctl show | grep genev_sys
```

**Fix**: Verify transit switch, check Geneve tunnels, verify node connectivity.

---

### Issue 4: EgressIP Failover Slow

**Symptom**: After node failure, traffic disrupted for >1 min.

**Debug**:

```bash
# Check cluster manager detection time
kubectl logs -n ovn-kubernetes ovnkube-cluster-manager-<pod> | grep "node.*down"

# Check reassignment
kubectl get egressip -w
```

**Expected**: Detection time depends on the node health check (`--egressip-reachability-total-timeout`, default 1 second), followed by reassignment.

**If slower**: Check cluster manager responsiveness, kube-apiserver latency.

---

## Best Practices

### 1. Use Dedicated EgressIP Range

```yaml
# ✅ Good: Dedicated public IP range
spec:
  egressIPs:
  - 203.0.113.10  # Public range, dedicated for egress

# ❌ Bad: Overlap with cluster network
spec:
  egressIPs:
  - 10.128.0.100  # Conflicts with pod network
```

### 2. Label Nodes for Egress

```bash
# ✅ Good: Explicitly label egress nodes
kubectl label node node1 egress-zone=us-east-1a

# Use in EgressIP
spec:
  egressNodeSelector:
    matchLabels:
      egress-zone: us-east-1a
```

### 3. Multiple IPs for HA

```yaml
# ✅ Good: Multiple IPs across nodes
spec:
  egressIPs:
  - 203.0.113.10
  - 203.0.113.11
  - 203.0.113.12

# ❌ Risky: Single IP (SPOF)
spec:
  egressIPs:
  - 203.0.113.10
```

### 4. Monitor Capacity

```bash
# Monitor current usage
kubectl get egressip -o json | jq -r '.items[].status.items[] | select(.node == "node1")'
```

### 5. Document External Allowlists

```yaml
# ✅ Good: Document which IPs are allowlisted where
metadata:
  annotations:
    purpose: "EgressIP for production API calls to partner-api.example.com"
    allowlisted-at: "partner-api.example.com (allowlist ID: PROD-123)"
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **EgressIP assignment** | ~5s | Cluster manager + zone controller + interface config |
| **SNAT latency (same-node)** | ~100µs | Gateway router NAT processing |
| **SNAT latency (cross-node)** | ~2ms | Transit tunnel + NAT processing |
| **Max pods per EgressIP** | Unlimited | Limited by NAT port exhaustion (64k ports/IP) |

---

## Related Resources

- **Traffic Flow Documentation**: [EgressIP Traffic Flow](../../traffic-flows/egress-traffic/egressip-traffic.md)
- **Controller Documentation**: [EgressIP Zone Controller](../../controllers/ovn-controller/egressip-zone-controller.md)
- **EgressService**: [EgressService API](egressservice.md) - Service-level egress (higher priority)
- **EgressFirewall**: [EgressFirewall API](egressfirewall.md) - Namespace-level egress firewall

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial EgressIP API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
