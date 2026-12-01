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
- **Namespace-scoped**: One EgressFirewall per namespace; the object must be named `default`
- **Rule-based**: Ordered list of Allow/Deny rules
- **First-match wins**: Rules evaluated in order, first match applies
- **DNS resolution**: Dynamic IP updates for DNS names (refreshed according to the DNS record TTL)
- **Default allow**: Traffic allowed if no rule matches
- **External traffic only**: Rules apply to traffic leaving the cluster network, not to pod-to-pod traffic

---

## API Specification

### EgressFirewall

```go
type EgressFirewall struct {
    metav1.TypeMeta   `json:",inline"`
    // metadata.name must be "default"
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
    // Required: yes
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
| `type` | `EgressFirewallRuleType` (string) | Yes | Rule action: `"Allow"` or `"Deny"` (enum). |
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
| `dnsName` | `string` | Domain name (e.g., `"api.example.com"`). Must match the pattern `^(\*\.)?([A-Za-z0-9-]+\.)*[A-Za-z0-9-]+\.?$`. A single leading wildcard label is allowed (`"*.example.com"`) and matches exactly one label; wildcard names require the DNS name resolver feature (`--enable-dns-name-resolver`). Re-resolved according to the record TTL. |
| `nodeSelector` | `metav1.LabelSelector` | Selects Kubernetes nodes by labels. Matches the host addresses of the selected nodes. |

**Validation**: Exactly one of `cidrSelector`, `dnsName`, or `nodeSelector` must be set (`MinProperties=1`, `MaxProperties=1`).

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
- `"EgressFirewall Rules applied"`: Rules successfully programmed in every zone
- `"EgressFirewall Rules not correctly applied"`: Rule programming failed in at least one zone (check `messages`)

`messages` holds one entry per zone, prefixed with the zone name (for example `<zone>: EgressFirewall Rules applied`). `status` is aggregated from them by the cluster manager and stays empty until every zone has reported.

---

## Examples

### Example 1: Allow Specific Destinations Only

**Scenario**: Allow HTTPS to specific APIs, deny all other egress.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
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
  name: default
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
  name: default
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

**Note**: Wildcard `*` matches exactly one label, and only a single `*` at the beginning of the name is allowed. Wildcard DNS names are supported when the DNS name resolver feature is enabled (`--enable-dns-name-resolver`).

---

### Example 4: Allow Access to Kubernetes Nodes

**Scenario**: Allow pods to access Kubernetes API server on nodes.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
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
  name: default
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
2. **Periodic Refresh**: Re-resolved when the **TTL** of the DNS records expires
3. **Address Set Update**: The ACL matches an OVN address set per DNS name; the address set is updated with new IPs automatically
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
# ACL matches the address set of the DNS name, which holds both IPs
match: ip4.dst == $<address-set>   # {203.0.113.10, 203.0.113.11}
```

**After DNS change** (once the TTL expires):
```bash
# IPs changed to 203.0.113.20, 203.0.113.21
# Address set automatically updated; the ACL is unchanged
match: ip4.dst == $<address-set>   # {203.0.113.20, 203.0.113.21}
```

### Limitations

- **TTL-based refresh**: Changes are picked up when the record TTL expires, not immediately
- **Resolver view**: Names are resolved by OVN-Kubernetes, not by the pod; if a pod gets a different answer, a rule may not match
- **Resolution failures**: Retried with backoff, existing IPs retained

---

## Validation Rules

### One EgressFirewall Per Namespace

The CRD schema requires `metadata.name` to be `default`, which limits each namespace to a single EgressFirewall.

```bash
# ✅ Valid: EgressFirewall named "default"
kubectl apply -f default-firewall.yaml -n backend

# ❌ Invalid: any other metadata.name
kubectl apply -f another-firewall.yaml -n backend
# Error: metadata.name in body should match '^default$'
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
# Error: spec.egress[0].to in body should have at most 1 properties

# ❌ Invalid: No fields set
to: {}
# Error: spec.egress[0].to in body should have at least 1 properties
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
kubectl get egressfirewall -n backend default -o yaml

# Check ACLs programmed (ACLs are keyed by namespace)
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=backend'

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
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=backend' | grep match

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller | grep "api.example.com"
```

**Fix**: Verify DNS reachable, check resolution successful, wait for the record TTL to expire.

---

### Issue 3: Wildcard Not Matching

**Symptom**: `*.example.com` doesn't match `sub.example.com`.

**Debug**:

Wildcard matches only **one label**:
- `*.example.com` matches `sub.example.com` ✅
- `*.example.com` does NOT match `sub.sub.example.com` ❌
- `*.example.com` does NOT match `example.com` ❌

**Fix**: Verify the DNS name resolver feature is enabled (wildcards depend on it). Use specific DNS names or CIDR if wildcard insufficient.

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
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=<namespace>' | grep match
```

**Fix**: Verify node labels, and check the node's addresses are listed in its `k8s.ovn.org/host-cidrs` annotation.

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

**Why**: Needed when the DNS server is outside the cluster network. Traffic to in-cluster DNS pods is not subject to EgressFirewall.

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
| **DNS re-resolution** | Record TTL | Not a fixed interval |
| **Max rules per namespace** | 8000 | Enforced by the controller (not by the CRD schema) |
| **ACL priority range** | 10000 down to 2001 | First rule gets 10000; each later rule gets one less |

---

## Related Resources

- **Traffic Flow Documentation**: [EgressFirewall Flow](../../traffic-flows/egress-traffic/egressfirewall.md)
- **Controller Documentation**: [EgressFirewall Controller](../../controllers/ovn-controller/egressfirewall-controller.md)
- **EgressIP**: [EgressIP API](egressip.md) - Pod-level source IP assignment
- **DNS Name Resolver**: [DNS name resolution](../../features/network-security-controls/dns-name-resolution.md) - Wildcard DNS names and CoreDNS integration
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

<!-- code-validated: d1130b92a 2026-12-01 -->
