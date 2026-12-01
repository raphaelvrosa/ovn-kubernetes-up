# EgressService API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `EgressService`
> **Scope**: Namespaced
> **Short Name**: None

---

## Overview

`EgressService` is a namespaced Custom Resource Definition (CRD) that assigns a predictable source IP address to egress traffic originating from pods that are endpoints of a LoadBalancer Service. Unlike EgressIP (which targets pods by labels), EgressService works at the service level, ensuring all backends of a specific service use a consistent source IP for egress traffic.

**Use Cases**:
- External services with IP-based allowlists (allowlist the LoadBalancer IP)
- Service-level source IP identity for audit and compliance
- Simplify external firewall rules (one IP per service instead of per pod)
- Reuse existing LoadBalancer IPs for egress (no additional IP allocation)
- Integration with external systems requiring stable source IPs per service

**Key Characteristics**:
- **Service-level**: Targets service backends, not individual pods
- **LoadBalancer integration**: Uses Service LoadBalancer IP as egress IP
- **Higher priority**: Its reroute logical router policy has priority 101 (EgressIP reroute policies use 100)
- **Node assignment**: Selects one node to handle service egress traffic
- **Network selection**: Optional VRF/network routing for egress path (local gateway mode only)

---

## API Specification

### EgressService

```go
type EgressService struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of the desired behavior
    Spec EgressServiceSpec `json:"spec,omitempty"`

    // Observed status (read-only)
    Status EgressServiceStatus `json:"status,omitempty"`
}
```

**Important**: EgressService name must match the LoadBalancer Service name in the same namespace.

### EgressServiceSpec

Defines the egress source IP behavior.

```go
type EgressServiceSpec struct {
    // Source IP mode: "LoadBalancerIP" or "Network" (enum)
    // Not required by the schema, no default
    SourceIPBy SourceIPMode `json:"sourceIPBy,omitempty"`

    // Node selector (optional, for LoadBalancerIP mode)
    NodeSelector metav1.LabelSelector `json:"nodeSelector,omitempty"`

    // Network/VRF for egress routing (optional)
    Network string `json:"network,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `sourceIPBy` | `SourceIPMode` (string) | No | Enum `LoadBalancerIP` \| `Network`; the schema defines no default, so set it explicitly. `"LoadBalancerIP"`: Use Service LoadBalancer ingress IP as source. `"Network"`: Use outgoing interface IP (typically node IP); not supported in shared gateway mode. |
| `nodeSelector` | `metav1.LabelSelector` | No | Selects eligible nodes for LoadBalancerIP mode. If omitted, any node can be chosen. Not used in Network mode. |
| `network` | `string` | No | Network the service sends egress traffic (and ingress replies) through, typically a VRF: a routing table numeric id or name. If omitted, the default host routing is used. Implemented with host ip rules, so it only works in local gateway mode. |

### SourceIPMode

```go
type SourceIPMode string

const (
    // Use LoadBalancer IP as source IP
    SourceIPLoadBalancer SourceIPMode = "LoadBalancerIP"

    // Use outgoing interface IP as source IP
    SourceIPNetwork SourceIPMode = "Network"
)
```

**Modes**:

| Mode | Source IP | Use Case |
|------|-----------|----------|
| `LoadBalancerIP` | Service LoadBalancer ingress IP | Predictable, service-specific source IP. Requires LoadBalancer IP assignment. |
| `Network` | Outgoing interface IP (typically node IP) | Relies on the masquerade rules already in place; usually combined with `network`. Local gateway mode only. |

### EgressServiceStatus

Reports the observed state (read-only).

```go
type EgressServiceStatus struct {
    // Assigned node name (or "ALL" for Network mode)
    // Required
    Host string `json:"host"`
}
```

**Field Descriptions**:

| Field | Type | Description |
|-------|------|-------------|
| `host` | `string` | For `LoadBalancerIP` mode: Name of the node hosting the EgressService. For `Network` mode: `"ALL"` (all nodes handle egress). |

---

## Examples

### Example 1: Basic LoadBalancerIP Mode

**Scenario**: Use Service LoadBalancer IP as egress source IP.

```yaml
# Step 1: Create LoadBalancer Service
apiVersion: v1
kind: Service
metadata:
  name: backend-api
  namespace: backend
spec:
  type: LoadBalancer
  selector:
    app: backend
  ports:
  - port: 80
    targetPort: 8080
status:
  loadBalancer:
    ingress:
    - ip: 203.0.113.20  # Assigned by cloud provider or MetalLB
---
# Step 2: Create EgressService
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api  # Must match Service name!
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP
```

**Expected Behavior**:
- Pods backing `backend-api` Service use `203.0.113.20` as source IP for egress traffic
- One node selected to handle all egress traffic for this service
- External systems see all traffic from service backends as coming from `203.0.113.20`

**Verification**:
```bash
# Check EgressService status
kubectl get egressservice -n backend backend-api
# NAME          ASSIGNED HOST
# backend-api   node1

# Test from service backend pod
kubectl exec -n backend $(kubectl get pod -n backend -l app=backend -o name | head -1) -- curl -s https://ifconfig.me
# Returns: 203.0.113.20 ✅
```

---

### Example 2: LoadBalancerIP with Node Selector

**Scenario**: Limit EgressService to specific nodes.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: frontend-api
  namespace: frontend
spec:
  sourceIPBy: LoadBalancerIP
  nodeSelector:
    matchLabels:
      egress-zone: us-east-1a
```

**Expected Behavior**:
- EgressService IP assigned only to nodes with label `egress-zone: us-east-1a`
- Provides zone affinity for egress traffic
- Useful for compliance requirements or network topology constraints

**Use Case**: Keep egress traffic within specific network zone for regulatory compliance.

---

### Example 3: Network Mode

**Scenario**: Use the outgoing interface IP as source, routing through a specific network (local gateway mode only).

```yaml
apiVersion: v1
kind: Service
metadata:
  name: monitoring-exporter
  namespace: monitoring
spec:
  type: LoadBalancer  # EgressService only applies to LoadBalancer Services with an ingress IP
  selector:
    app: exporter
  ports:
  - port: 9090
---
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: monitoring-exporter
  namespace: monitoring
spec:
  sourceIPBy: Network
  network: "blue"  # VRF / routing table used for egress
```

**Expected Behavior**:
- Egress traffic from exporter pods leaves through the `blue` network with the IP of its outgoing interface as source
- The Service must still be of type LoadBalancer with an assigned ingress IP
- Status shows `host: "ALL"` (not tied to specific node)
- In shared gateway mode `sourceIPBy: Network` is not supported and no host is set

**Difference from Default**:
- Without EgressService: Pods use node IP (default SNAT)
- With EgressService (Network mode): Explicit configuration for routing via specific network/VRF

---

### Example 4: Custom Network/VRF

**Scenario**: Route egress traffic via specific VRF.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: database-service
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP
  network: "vrf-dmz"  # Custom VRF name
```

**Expected Behavior**:
- Egress traffic routed through `vrf-dmz` routing table
- Source IP: LoadBalancer IP
- Advanced use case for complex network topologies

**Note**: Requires VRF configuration on nodes. Works only in local gateway mode (the host ip rules are bypassed in shared gateway mode).

---

## Priority Hierarchy

EgressService has **higher priority** than EgressIP. Both features steer traffic with logical router policies on the cluster router:

```
Logical Router Policy priorities (ovn_cluster_router):
  Priority 102: No-reroute policies (pod-to-pod, pod-to-node traffic)
       ↓
  Priority 101: EgressService reroute (to the selected node)
       ↓
  Priority 100: EgressIP reroute
```

The SNAT to the LoadBalancer IP is done on the selected node's host (nftables), not by an OVN NAT entry.

### Example: EgressService Overrides EgressIP

```yaml
# EgressIP for namespace
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: backend-egressip
spec:
  egressIPs:
  - 203.0.113.10
  namespaceSelector:
    matchLabels:
      name: backend
---
# EgressService for specific service
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP  # Service LoadBalancer IP: 203.0.113.20
```

**Result**:
- **backend-api pods** (service backends): Use `203.0.113.20` (EgressService) ✅
- **Other backend pods** (not service backends): Use `203.0.113.10` (EgressIP)

**Why**: The EgressService reroute policy has priority 101, the EgressIP reroute policy has priority 100. Higher priority wins.

---

## Naming Convention

**Critical**: EgressService `metadata.name` **must match** the LoadBalancer Service name.

```yaml
# ✅ Correct: Names match
apiVersion: v1
kind: Service
metadata:
  name: backend-api  # Service name
  namespace: backend
spec:
  type: LoadBalancer
---
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api  # Same name! ✅
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP

# ❌ Incorrect: Names don't match
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-egress  # Different name! ❌
  namespace: backend
```

**Reason**: Controller finds matching Service by name in the same namespace.

---

## Validation Rules

### SourceIPBy Values

```yaml
# ✅ Valid: Allowed values
spec:
  sourceIPBy: LoadBalancerIP

spec:
  sourceIPBy: Network

# ❌ Invalid: Other values
spec:
  sourceIPBy: NodeIP  # Not a valid mode
```

### LoadBalancerIP Requires LoadBalancer Service

```yaml
# ✅ Valid: LoadBalancer Service + LoadBalancerIP mode
Service type: LoadBalancer
EgressService sourceIPBy: LoadBalancerIP

# ⚠️  Not rejected, but ignored: ClusterIP Service
Service type: ClusterIP
EgressService sourceIPBy: LoadBalancerIP
# The EgressService is not processed until the Service is a LoadBalancer with an ingress IP
```

**Fix**: Change Service to `type: LoadBalancer`. This applies to both `sourceIPBy` modes.

### Name Matching

```yaml
# ✅ Valid: Names match
Service.metadata.name: backend-api
EgressService.metadata.name: backend-api

# ❌ Invalid: Names don't match
Service.metadata.name: backend-api
EgressService.metadata.name: backend-service
# EgressService will not apply
```

---

## Troubleshooting

### Issue 1: EgressService Not Using LoadBalancer IP

**Symptom**: Service backend pods still use node IP or EgressIP.

```bash
kubectl exec -n backend <pod> -- curl -s https://ifconfig.me
# Returns: 192.168.1.10 (node IP) instead of 203.0.113.20 (LoadBalancer IP)
```

**Debug**:

```bash
# Check EgressService status
kubectl get egressservice -n backend

# Check Service has LoadBalancer IP
kubectl get svc -n backend backend-api
# STATUS: LoadBalancer, EXTERNAL-IP: 203.0.113.20

# Check reroute policies on the cluster router (priority 101)
ovn-nbctl lr-policy-list ovn_cluster_router | grep "^ *101"

# Check the node selected for the service carries the egress-service label
kubectl get nodes -l egress-service.k8s.ovn.org/backend-backend-api=
```

**Fix**:
- Verify EgressService name matches Service name
- Verify Service type is `LoadBalancer` with assigned external IP
- Check EgressService status for assigned host
- Check the ovnkube-node logs on the assigned host if the SNAT is not applied

---

### Issue 2: No Node Assigned

**Symptom**: EgressService status shows no host.

```bash
kubectl get egressservice -n backend backend-api
# NAME          ASSIGNED HOST
# backend-api   <none>
```

**Debug**:

```bash
# Check nodeSelector matches nodes
kubectl get nodes -l <nodeSelector-label>

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-cluster-manager-<pod> | grep -i egressservice
```

**Fix**:
- Remove or adjust `nodeSelector` to match available nodes
- Verify at least one node is ready and matches selector

---

### Issue 3: Service Has No LoadBalancer IP

**Symptom**: EgressService created but Service has no external IP.

```bash
kubectl get svc -n backend backend-api
# TYPE: LoadBalancer, EXTERNAL-IP: <pending>
```

**Debug**:

```bash
# Check Service events
kubectl describe svc -n backend backend-api

# Check cloud provider or MetalLB
kubectl get svc -A | grep LoadBalancer
```

**Fix**:
- Wait for cloud provider to assign IP
- If using MetalLB, verify MetalLB configuration and IP pool
- EgressService is not applied until the Service has an ingress IP (in either mode)

---

### Issue 4: Priority Conflict with EgressIP

**Symptom**: Unclear which source IP will be used.

**Debug**:

```bash
# Check reroute policies and priorities
ovn-nbctl lr-policy-list ovn_cluster_router

# EgressService reroute policies have priority 101
# EgressIP reroute policies have priority 100
```

**Expected**: EgressService (priority 101) overrides EgressIP (priority 100) for service backend pods.

---

## Best Practices

### 1. Use LoadBalancerIP for External Allowlisting

```yaml
# ✅ Good: Single IP for external allowlisting
spec:
  sourceIPBy: LoadBalancerIP

# Why: External service can allowlist one IP (LoadBalancer IP)
# Instead of allowlisting multiple pod/node IPs
```

---

### 2. Match EgressService Name to Service Name

```yaml
# ✅ Good: Explicit naming convention
metadata:
  name: backend-api  # Matches Service name
  namespace: backend
  annotations:
    service: backend-api  # Document relationship
```

---

### 3. Use NodeSelector for Zone Affinity

```yaml
# ✅ Good: Keep egress in specific zone
spec:
  sourceIPBy: LoadBalancerIP
  nodeSelector:
    matchLabels:
      topology.kubernetes.io/zone: us-east-1a

# Why: Compliance, network topology, reduced latency
```

---

### 4. Document External Allowlists

```yaml
metadata:
  annotations:
    external-allowlist: "partner-api.example.com (allowlist ID: SVC-123)"
    loadbalancer-ip: "203.0.113.20"
spec:
  sourceIPBy: LoadBalancerIP
```

**Why**: Track which external systems allowlist this IP.

---

### 5. Monitor EgressService Assignment

```bash
# ✅ Good: Monitor assigned nodes
kubectl get egressservice -A -o custom-columns=\
  NAME:.metadata.name,\
  NAMESPACE:.metadata.namespace,\
  MODE:.spec.sourceIPBy,\
  HOST:.status.host

# Alert if host is <none> for LoadBalancerIP mode
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **EgressService creation** | ~1s | Node assignment + NAT programming |
| **SNAT latency (same-node)** | ~100µs | Gateway router NAT processing |
| **SNAT latency (cross-node)** | ~2ms | Redirect to assigned node + NAT |

---

## Comparison: EgressService vs EgressIP

| Feature | EgressService | EgressIP |
|---------|---------------|----------|
| **Scope** | Service-level (service backends) | Pod-level (label selector) |
| **Source IP** | Service LoadBalancer IP or node IP | Dedicated egress IP |
| **Reroute policy priority** | 101 (higher) | 100 (lower) |
| **Use Case** | Service identity, external allowlists | Multi-tenancy, pod-level control |
| **Node assignment** | One node (LoadBalancerIP mode) | Distributed across nodes |
| **Service integration** | Tight (requires Service) | Independent of Services |

**When to Use EgressService**:
- Need service-level source IP (not pod-level)
- Reuse LoadBalancer IP for egress
- Simplify external allowlisting (one IP per service)

**When to Use EgressIP**:
- Need pod-level source IP control
- Multiple services share same egress IP
- Tenant-level isolation

---

## Related Resources

- **Feature Documentation**: [EgressService](../../features/cluster-egress-controls/egress-service.md)
- **Traffic Flow Documentation**: [EgressService Flow](../../traffic-flows/egress-traffic/egressservice.md)
- **Controller Documentation**: [EgressService Controller](../../controllers/ovn-controller/egressservice-zone-controller.md)
- **EgressIP**: [EgressIP API](egressip.md) - Pod-level egress IP (lower priority)
- **Service**: [Kubernetes Services](https://kubernetes.io/docs/concepts/services-networking/service/) - LoadBalancer Service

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial EgressService API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
