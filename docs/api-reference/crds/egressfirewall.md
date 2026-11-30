# EgressFirewall API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `EgressFirewall`
> **Scope**: Namespaced
> **Short Name**: None

---

## Overview

`EgressFirewall` is a namespaced Custom Resource Definition (CRD) that controls egress traffic from pods in a namespace to external destinations. It acts as a namespace-level firewall, allowing or denying outbound traffic based on destination CIDR, DNS name, or node selector.

**Use Cases**:
- Restrict pod egress to approved destinations only
- Block access to specific external services or IP ranges
- Implement namespace-level network segmentation
- Compliance requirements (e.g., prevent data exfiltration)
- Multi-tenant isolation

**Key Characteristics**:
- **Namespace-scoped**: One EgressFirewall per namespace
- **Rule-based**: Ordered list of Allow/Deny rules
- **First-match wins**: Rules evaluated in order, first match applies
- **DNS resolution**: Dynamic IP updates for DNS names (5 min refresh)
- **Default allow**: Traffic allowed if no rule matches

---

## API Specification

### EgressFirewall

```go
type EgressFirewall struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of the desired behavior
    Spec EgressFirewallSpec `json:"spec"`

    // Observed status (read-only)
    Status EgressFirewallStatus `json:"status,omitempty"`
}
```

### EgressFirewallSpec

Defines the egress firewall rules for the namespace.

```go
type EgressFirewallSpec struct {
    // List of egress firewall rules
    // Required: yes (at least one rule)
    Egress []EgressFirewallRule `json:"egress"`
}
```

### EgressFirewallRule

Individual firewall rule.

```go
type EgressFirewallRule struct {
    // Rule type: "Allow" or "Deny"
    // Required: yes
    Type EgressFirewallRuleType `json:"type"`

    // Destination specification
    // Required: yes
    To EgressFirewallDestination `json:"to"`

    // Port and protocol restrictions (optional)
    Ports []EgressFirewallPort `json:"ports,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `type` | `string` | Yes | Rule action: `"Allow"` or `"Deny"`. |
| `to` | `EgressFirewallDestination` | Yes | Destination specification (CIDR, DNS name, or node selector). Must specify exactly one. |
| `ports` | `[]EgressFirewallPort` | No | Port and protocol restrictions. If omitted, applies to all ports/protocols. |

### EgressFirewallDestination

Specifies the traffic destination (exactly one field must be set).

```go
type EgressFirewallDestination struct {
    // CIDR range (e.g., "192.0.2.0/24")
    CIDRSelector string `json:"cidrSelector,omitempty"`

    // DNS name (e.g., "api.example.com" or "*.example.com")
    DNSName string `json:"dnsName,omitempty"`

    // Kubernetes node selector
    NodeSelector *metav1.LabelSelector `json:"nodeSelector,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Description |
|-------|------|-------------|
| `cidrSelector` | `string` | CIDR range (e.g., `"203.0.113.0/24"`, `"0.0.0.0/0"` for all). IPv4 or IPv6. |
| `dnsName` | `string` | Fully qualified domain name (e.g., `"api.example.com"`). Supports wildcard prefix (`"*.example.com"`). Resolved every 5 minutes. |
| `nodeSelector` | `metav1.LabelSelector` | Selects Kubernetes nodes by labels. Matches node IPs (internal and external). |

**Validation**: Exactly one of `cidrSelector`, `dnsName`, or `nodeSelector` must be set.

### EgressFirewallPort

Port and protocol specification.

```go
type EgressFirewallPort struct {
    // Protocol: "TCP", "UDP", or "SCTP"
    // Required: yes
    Protocol string `json:"protocol"`

    // Port number (1-65535)
    // Required: yes
    Port int32 `json:"port"`
}
```

**Field Descriptions**:

| Field | Type | Range | Description |
|-------|------|-------|-------------|
| `protocol` | `string` | `TCP`, `UDP`, `SCTP` | Transport protocol (case-sensitive). |
| `port` | `int32` | 1-65535 | Destination port number. |

### EgressFirewallStatus

Reports the status of the EgressFirewall (read-only).

```go
type EgressFirewallStatus struct {
    // Overall status string
    Status string `json:"status,omitempty"`

    // List of status messages or errors
    Messages []string `json:"messages,omitempty"`
}
```

**Status Values**:
- `"EgressFirewall Rules applied"`: Rules successfully programmed
- `"EgressFirewall Rules failed"`: Rule programming failed (check `messages`)

---

## Examples

### Example 1: Allow Specific Destinations Only

**Scenario**: Allow HTTPS to specific APIs, deny all other egress.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: backend-firewall
  namespace: backend
spec:
  egress:
  # Rule 1: Allow DNS queries
  - type: Allow
    to:
      cidrSelector: 10.96.0.10/32  # kube-dns ClusterIP
    ports:
    - protocol: UDP
      port: 53

  # Rule 2: Allow HTTPS to partner API
  - type: Allow
    to:
      dnsName: api.partner.com
    ports:
    - protocol: TCP
      port: 443

  # Rule 3: Allow HTTPS to internal service
  - type: Allow
    to:
      cidrSelector: 192.0.2.0/24
    ports:
    - protocol: TCP
      port: 443

  # Rule 4: Deny all other traffic (default deny)
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Expected Behavior**:
- DNS queries to `10.96.0.10` (kube-dns) → Allowed
- HTTPS to `api.partner.com` → Allowed
- HTTPS to `192.0.2.x` → Allowed
- All other traffic → Denied

---

### Example 2: Block Specific Destinations

**Scenario**: Block access to specific external services, allow everything else.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: frontend-firewall
  namespace: frontend
spec:
  egress:
  # Rule 1: Deny access to social media
  - type: Deny
    to:
      dnsName: "*.facebook.com"

  - type: Deny
    to:
      dnsName: "*.twitter.com"

  # Rule 2: Deny access to known malicious IPs
  - type: Deny
    to:
      cidrSelector: 198.51.100.0/24  # Example malicious range

  # Rule 3: Allow all other traffic
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0
```

**Expected Behavior**:
- Traffic to `*.facebook.com` → Denied
- Traffic to `*.twitter.com` → Denied
- Traffic to `198.51.100.x` → Denied
- All other traffic → Allowed

---

### Example 3: DNS Wildcard Matching

**Scenario**: Allow access to all subdomains of example.com.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: api-firewall
  namespace: api
spec:
  egress:
  # Allow all *.example.com subdomains
  - type: Allow
    to:
      dnsName: "*.example.com"
    ports:
    - protocol: TCP
      port: 443

  # Deny all other traffic
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Wildcard Behavior**:
- `sub1.example.com` → Allowed ✅
- `sub2.example.com` → Allowed ✅
- `sub.sub1.example.com` → Denied ❌ (wildcard matches only one label)
- `example.com` → Denied ❌ (wildcard doesn't match base domain)

**Note**: Wildcard `*` matches exactly one label.

---

### Example 4: Allow Access to Kubernetes Nodes

**Scenario**: Allow pods to access Kubernetes API server on nodes.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: kube-system-firewall
  namespace: kube-system
spec:
  egress:
  # Allow access to master nodes (API server)
  - type: Allow
    to:
      nodeSelector:
        matchLabels:
          node-role.kubernetes.io/control-plane: ""
    ports:
    - protocol: TCP
      port: 6443

  # Allow access to all nodes (kubelet)
  - type: Allow
    to:
      nodeSelector: {}  # Matches all nodes
    ports:
    - protocol: TCP
      port: 10250

  # Deny other traffic
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Expected Behavior**:
- HTTPS to control-plane nodes on port 6443 → Allowed (API server)
- HTTPS to any node on port 10250 → Allowed (kubelet)
- All other traffic → Denied

---

### Example 5: Port-Specific Rules

**Scenario**: Allow HTTP/HTTPS, deny all other protocols/ports.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: web-firewall
  namespace: web
spec:
  egress:
  # Allow HTTP to anywhere
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0
    ports:
    - protocol: TCP
      port: 80

  # Allow HTTPS to anywhere
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0
    ports:
    - protocol: TCP
      port: 443

  # Deny all other traffic (other ports/protocols)
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Expected Behavior**:
- HTTP (port 80) → Allowed
- HTTPS (port 443) → Allowed
- SSH (port 22) → Denied
- Any other port → Denied

---

## Rule Evaluation Order

Rules are evaluated **in order** from top to bottom. **First match wins**.

### Example: Order Matters

```yaml
spec:
  egress:
  # Evaluated first
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0  # Allow all

  # Never reached!
  - type: Deny
    to:
      dnsName: malicious.com
```

**Problem**: Deny rule never evaluated because Allow rule matches first.

**Correct Order**:

```yaml
spec:
  egress:
  # Specific deny first
  - type: Deny
    to:
      dnsName: malicious.com

  # General allow last
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0
```

**Best Practice**: Put specific rules before general rules, denies before allows.

---

## DNS Name Resolution

### How It Works

1. **Initial Resolution**: When EgressFirewall created, DNS names resolved to IPs
2. **Periodic Refresh**: Re-resolved every **5 minutes**
3. **ACL Update**: ACLs updated with new IPs automatically
4. **Multiple IPs**: DNS names resolving to multiple IPs matched against all

### Example

```yaml
spec:
  egress:
  - type: Allow
    to:
      dnsName: api.example.com  # Resolves to 203.0.113.10, 203.0.113.11
```

**Initial**:
```bash
# ACL created for both IPs
match: ip4.dst == {203.0.113.10, 203.0.113.11}
```

**After DNS change** (5 min later):
```bash
# IPs changed to 203.0.113.20, 203.0.113.21
# ACL automatically updated
match: ip4.dst == {203.0.113.20, 203.0.113.21}
```

### Limitations

- **5-minute refresh**: Changes not immediate
- **DNS TTL ignored**: Uses 5-minute interval regardless of TTL
- **Resolution failures**: Logged, existing IPs retained

---

## Validation Rules

### One EgressFirewall Per Namespace

```bash
# ✅ Valid: One EgressFirewall in namespace
kubectl apply -f backend-firewall.yaml -n backend

# ❌ Invalid: Second EgressFirewall in same namespace
kubectl apply -f another-firewall.yaml -n backend
# Error: Only one EgressFirewall allowed per namespace
```

### Destination Field (Exactly One)

```yaml
# ✅ Valid: CIDR only
to:
  cidrSelector: 192.0.2.0/24

# ✅ Valid: DNS name only
to:
  dnsName: api.example.com

# ✅ Valid: Node selector only
to:
  nodeSelector:
    matchLabels:
      role: master

# ❌ Invalid: Multiple fields set
to:
  cidrSelector: 192.0.2.0/24
  dnsName: api.example.com
# Error: Only one destination type allowed

# ❌ Invalid: No fields set
to: {}
# Error: Must specify cidrSelector, dnsName, or nodeSelector
```

### Protocol Values

```yaml
# ✅ Valid protocols
ports:
- protocol: TCP  # Case-sensitive!
- protocol: UDP
- protocol: SCTP

# ❌ Invalid protocols
ports:
- protocol: tcp  # Must be uppercase
- protocol: ICMP  # Not supported
```

### Port Range

```yaml
# ✅ Valid port
ports:
- protocol: TCP
  port: 443

# ❌ Invalid ports
ports:
- protocol: TCP
  port: 0  # Below minimum (1)
- protocol: TCP
  port: 70000  # Above maximum (65535)
```

---

## Troubleshooting

### Issue 1: Traffic Not Blocked

**Symptom**: Pod can access denied destination.

```bash
kubectl exec -n backend pod1 -- curl https://blocked.com
# Should fail but succeeds
```

**Debug**:

```bash
# Check EgressFirewall exists
kubectl get egressfirewall -n backend

# Check status
kubectl get egressfirewall -n backend backend-firewall -o yaml

# Check ACLs programmed
ovn-nbctl find ACL external_ids:egressfirewall=backend-firewall

# Check pod in port group
ovn-nbctl get port_group backend_egress_firewall ports

# Test with tcpdump
tcpdump -i eth0 -nn host blocked.com
```

**Fix**: Verify rule order (deny before allow), check ACLs exist, verify pod in namespace.

---

### Issue 2: DNS Name Not Resolving

**Symptom**: Traffic to DNS name blocked even though allowed.

**Debug**:

```bash
# Check DNS resolution
nslookup api.example.com

# Check ACL has IPs
ovn-nbctl find ACL external_ids:egressfirewall=backend-firewall | grep match

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node | grep "DNS.*api.example.com"
```

**Fix**: Verify DNS reachable, check resolution successful, wait 5 min for refresh.

---

### Issue 3: Wildcard Not Matching

**Symptom**: `*.example.com` doesn't match `sub.example.com`.

**Debug**:

Wildcard matches only **one label**:
- `*.example.com` matches `sub.example.com` ✅
- `*.example.com` does NOT match `sub.sub.example.com` ❌
- `*.example.com` does NOT match `example.com` ❌

**Fix**: Use specific DNS names or CIDR if wildcard insufficient.

---

### Issue 4: Node Selector Not Working

**Symptom**: NodeSelector rule not matching node IPs.

**Debug**:

```bash
# Check which nodes match selector
kubectl get nodes -l node-role.kubernetes.io/control-plane

# Check node IPs
kubectl get node <node-name> -o jsonpath='{.status.addresses}'

# Verify ACL has node IPs
ovn-nbctl find ACL external_ids:egressfirewall=<name> | grep match
```

**Fix**: Verify node labels, check both internal and external IPs included.

---

## Best Practices

### 1. Always Allow DNS First

```yaml
spec:
  egress:
  # ✅ Good: Allow DNS first
  - type: Allow
    to:
      cidrSelector: 10.96.0.10/32  # kube-dns
    ports:
    - protocol: UDP
      port: 53

  # ... other rules ...
```

**Why**: DNS required for dnsName resolution and application functionality.

---

### 2. Specific Rules Before General

```yaml
spec:
  egress:
  # ✅ Good order: specific → general
  - type: Deny
    to:
      dnsName: malicious.com  # Specific

  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0  # General
```

---

### 3. Explicit Default Deny

```yaml
spec:
  egress:
  # Allow specific destinations
  - type: Allow
    to:
      dnsName: api.example.com

  # ✅ Good: Explicit default deny at end
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Why**: Makes intent clear, even though default is allow without match.

---

### 4. Document Rule Purpose

```yaml
spec:
  egress:
  # Allow partner API access (ticket PROD-123)
  - type: Allow
    to:
      dnsName: api.partner.com
    ports:
    - protocol: TCP
      port: 443
```

**Why**: Comments help future maintainers understand rules.

---

### 5. Test Before Deny-All

```bash
# ✅ Good: Test allow rules first
# Start with only allow rules, verify traffic works
# Then add deny-all as last rule
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **ACL programming** | ~1s | Per EgressFirewall creation |
| **ACL match latency** | ~20µs | ACL table lookup |
| **DNS re-resolution** | 5 min | Fixed interval |
| **Max rules per namespace** | ~100 | Practical limit |
| **ACL priority range** | 1000-2000 | Higher priority than default |

---

## Related Resources

- **Traffic Flow Documentation**: [EgressFirewall Flow](../../traffic-flows/egress-traffic/egressfirewall.md)
- **Controller Documentation**: [EgressFirewall Controller](../../controllers/ovn-controller/egressfirewall-controller.md)
- **EgressIP**: [EgressIP API](egressip.md) - Pod-level source IP assignment
- **NetworkPolicy**: [NetworkPolicy](../../features/network-security-controls/network-policy.md) - Pod-level ingress/egress policies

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial EgressFirewall API reference (Phase 5, Week 21) |
