# ClusterNetworkConnect API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `ClusterNetworkConnect`
> **Scope**: Cluster
> **Short Name**: `cnc`

---

## Overview

`ClusterNetworkConnect` is a cluster-scoped Custom Resource Definition (CRD) that enables connectivity between multiple User Defined Networks (UDNs) and/or Cluster User Defined Networks (CUDNs). By default, UDNs are completely isolated from each other. ClusterNetworkConnect creates shared network infrastructure that allows selected networks to communicate.

**Use Cases**:
- Multi-tenant environments requiring controlled inter-tenant communication
- Service mesh across multiple UDNs (shared services accessible from all tenants)
- Connecting application tiers across different UDNs (frontend → backend → database)
- Hub-and-spoke topologies (shared-services network connected to all tenant networks)
- Cross-namespace service discovery and communication

**Key Characteristics**:
- **Cluster-scoped**: Connects networks across namespaces
- **Network selectors**: Matches UDNs and CUDNs by label selectors
- **Dedicated subnets**: Uses separate connect subnets for interconnection
- **Connectivity types**: Pod-to-pod and/or ClusterIP service access
- **Bidirectional**: Enables two-way communication between connected networks

---

## API Specification

### ClusterNetworkConnect

```go
type ClusterNetworkConnect struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of the desired connectivity
    // Required: yes
    Spec ClusterNetworkConnectSpec `json:"spec"`

    // Observed status (read-only)
    Status ClusterNetworkConnectStatus `json:"status,omitempty"`
}
```

### ClusterNetworkConnectSpec

Defines which networks to connect and how.

```go
type ClusterNetworkConnectSpec struct {
    // Network selectors to match UDNs/CUDNs
    // Required: yes (1-5 entries, at most one per networkSelectionType)
    NetworkSelectors types.NetworkSelectors `json:"networkSelectors"`

    // Connect subnets for interconnection
    // Required: yes (1-2 CIDRs)
    // Immutable after creation
    ConnectSubnets []ConnectSubnet `json:"connectSubnets"`

    // Connectivity types to enable
    // Required: yes (1-2 types)
    Connectivity []ConnectivityType `json:"connectivity"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `networkSelectors` | `NetworkSelectors` | Yes | Selects which UDNs/CUDNs to connect. Only the `ClusterUserDefinedNetworks` and `PrimaryUserDefinedNetworks` selection types are accepted. The list is keyed by `networkSelectionType`, so it can hold at most one entry of each type. |
| `connectSubnets` | `[]ConnectSubnet` | Yes | CIDR ranges for interconnection infrastructure. 1 for single-stack, 2 for dual-stack. **Immutable**. |
| `connectivity` | `[]ConnectivityType` | Yes | Enabled connectivity: `"PodNetwork"` (pod-to-pod) and/or `"ServiceNetwork"` (ClusterIP services). |

### ConnectSubnet

Defines the subnet used for network interconnection.

```go
type ConnectSubnet struct {
    // CIDR for the connect subnet
    // Required: yes
    // Max length: 43
    CIDR CIDR `json:"cidr"`

    // Prefix length per connected network
    // Required: yes
    // Range: 1-127
    NetworkPrefix int32 `json:"networkPrefix"`
}
```

**Field Descriptions**:

| Field | Type | Range | Description |
|-------|------|-------|-------------|
| `cidr` | `CIDR` (string) | max length 43 | CIDR range for connect subnet (e.g., `"192.168.0.0/16"`). Must be valid network address (host bits zero). A range larger than `/16` is accepted by the schema but cannot be fully used because of the OVN 32K tunnel key limit per router. |
| `networkPrefix` | `int32` | 1-127 | Prefix length for each connected network's slice. Must be > CIDR prefix and < 32 for an IPv4 CIDR. Each Layer3 network gets /`networkPrefix` subnet. |

**Capacity Planning**:
- **Layer3 networks**: Each gets a /`networkPrefix` subnet
- **Layer2 networks**: Share a /`networkPrefix` range, split into /31 (IPv4) or /127 (IPv6) slices
- **Formula**: CIDR should contain `2 * ((L3 networks * max nodes) + L2 networks)` IPs

**Example Calculation**:
```
CIDR: 192.168.0.0/16 (65,536 IPs)
NetworkPrefix: 24 (256 IPs per network)
Max nodes: 128

Capacity:
- Layer3 networks: Each needs 256 IPs → 256 networks max
- Layer2 networks: Each needs 2 IPs → 32,768 networks max (practically less)
- Mixed: 255 L3 + 128 L2 networks
```

### ConnectivityType

```go
type ConnectivityType string

const (
    // Pod-to-pod communication
    PodNetwork ConnectivityType = "PodNetwork"

    // ClusterIP service access
    ServiceNetwork ConnectivityType = "ServiceNetwork"
)
```

**Values**:

| Value | Description |
|-------|-------------|
| `PodNetwork` | Enables direct pod-to-pod communication across connected networks. Pods can reach each other using UDN IPs. |
| `ServiceNetwork` | Enables ClusterIP service access across connected networks. Pods can access services in other connected networks using ClusterIP. |

**Note**: Both can be enabled simultaneously.

### ClusterNetworkConnectStatus

Reports the observed state (read-only).

```go
type ClusterNetworkConnectStatus struct {
    // Overall status: "Success" or "Failure" (enum)
    Status StatusType `json:"status,omitempty"`

    // Detailed status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Status Values** (`status.status` enum):
- `Success`: ClusterNetworkConnect successfully applied
- `Failure`: ClusterNetworkConnect failed (check `conditions`)

**Note**: The cluster manager controller currently writes only `status.conditions`; it does not populate `status.status`, so rely on the `Accepted` condition.

**Condition Types**:

| Type | Status | Reason | Meaning |
|------|--------|--------|---------|
| `Accepted` | `True` | `ResourceAllocationSucceeded` | Validation passed and connect subnets/tunnel keys were allocated. |
| `Accepted` | `False` | `ResourceAllocationFailed` | Validation or allocation failed (for example a `connectSubnets` overlap); the message carries the error. |

---

## Examples

### Example 1: Basic Pod-to-Pod Connectivity

**Scenario**: Connect two tenant networks for pod-to-pod communication.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: tenant
          operator: In
          values:
          - tenant-a
          - tenant-b

  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24

  connectivity:
  - PodNetwork
```

**Expected Behavior**:
- Pods in `tenant-a` UDN can reach pods in `tenant-b` UDN over their primary UDN interface
- Direct pod-to-pod communication using UDN IPs (e.g., 172.16.0.5 → 172.17.0.10)
- Connect subnet `192.168.0.0/16` provides interconnection infrastructure
- Each network gets a /24 slice from connect subnet

**Before Network Connect**:
```bash
# From tenant-a pod
kubectl exec -n tenant-a pod-a -- ping 172.17.0.5
# Timeout (no route)
```

**After Network Connect**:
```bash
# From tenant-a pod
kubectl exec -n tenant-a pod-a -- ping 172.17.0.5
# Success! ✅
```

---

### Example 2: Service Access Across Networks

**Scenario**: Allow tenant-a pods to access tenant-b services.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-shared-services
spec:
  networkSelectors:
  # One entry per networkSelectionType: select both namespaces with one selector
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values:
          - tenant-a
          - shared-services

  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24

  connectivity:
  - PodNetwork
  - ServiceNetwork
```

**Expected Behavior**:
- Pods in `tenant-a` can access ClusterIP services in `shared-services` namespace
- Both pod-to-pod and pod-to-service communication enabled

**Service Access**:
```bash
# From tenant-a pod, access shared-services ClusterIP
kubectl exec -n tenant-a pod-a -- curl http://api-service.shared-services.svc.cluster.local
# Success! ✅
```

---

### Example 3: Hub-and-Spoke Topology

**Scenario**: Connect multiple tenant networks to a central shared-services network.

```yaml
# Connect tenant-a to shared-services
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-shared
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values:
          - tenant-a
          - shared-services
  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24
  connectivity:
  - PodNetwork
  - ServiceNetwork
---
# Connect tenant-b to shared-services
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-b-to-shared
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values:
          - tenant-b
          - shared-services
  connectSubnets:
  - cidr: 192.169.0.0/16
    networkPrefix: 24
  connectivity:
  - PodNetwork
  - ServiceNetwork
```

**Topology**:
```
tenant-a ←→ shared-services ←→ tenant-b
     |                             |
     +-------- NO DIRECT ROUTE ----+
```

**Result**:
- `tenant-a` can access `shared-services` ✅
- `tenant-b` can access `shared-services` ✅
- `tenant-a` CANNOT directly access `tenant-b` ❌
- **Hub-and-spoke pattern** (shared services hub)

---

### Example 4: Dual-Stack Connectivity

**Scenario**: Connect networks with both IPv4 and IPv6.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: dual-stack-connect
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: tier
          operator: In
          values:
          - frontend
          - backend

  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24  # IPv4: /24 per network (8 host bits)
  - cidr: fd00:c0a8::/32
    networkPrefix: 120 # IPv6: /120 per network (8 host bits)

  connectivity:
  - PodNetwork
```

**Expected Behavior**:
- IPv4 pod-to-pod: frontend (172.16.0.5) → backend (172.17.0.10) ✅
- IPv6 pod-to-pod: frontend (fd00:172:16::5) → backend (fd00:172:17::10) ✅

**Validation**: For dual-stack, host bits must match:
```
(32 - ipv4NetworkPrefix) == (128 - ipv6NetworkPrefix)

Example:
IPv4: /24 → 32 - 24 = 8 host bits
IPv6: /120 → 128 - 120 = 8 host bits
✅ Valid (8 == 8)

IPv4: /24 → 32 - 24 = 8 host bits
IPv6: /56 → 128 - 56 = 72 host bits
❌ Invalid (8 != 72)
```

---

### Example 5: ClusterUserDefinedNetwork Selection

**Scenario**: Connect cluster-scoped UDNs.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: cluster-udn-connect
spec:
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          connect-group: production-monitoring

  connectSubnets:
  - cidr: 192.170.0.0/16
    networkPrefix: 24

  connectivity:
  - PodNetwork
  - ServiceNetwork
```

**Expected Behavior**:
- All CUDNs labeled `connect-group: production-monitoring` (the production CUDNs and the monitoring CUDN) are connected to each other
- Monitoring pods can access production pods for metrics collection

---

## Network Selectors

### NetworkSelectionType

**Supported types**:

| Type | Description |
|------|-------------|
| `ClusterUserDefinedNetworks` | Matches cluster-scoped UDNs by `clusterUserDefinedNetworkSelector.networkSelector` (label selector on the CUDN). |
| `PrimaryUserDefinedNetworks` | Matches namespace-scoped Primary UDNs by `primaryUserDefinedNetworkSelector.namespaceSelector` (namespace labels). |

The shared `NetworkSelector` type also defines `DefaultNetwork`, `SecondaryUserDefinedNetworks` and `NetworkAttachmentDefinitions`, but ClusterNetworkConnect rejects them.

`networkSelectors` holds 1 to 5 entries and is a map list keyed by `networkSelectionType`: a second entry with the same type is rejected. To select several groups of the same type, use one selector with `matchExpressions` or a shared label. The selector field must match the type (for example `primaryUserDefinedNetworkSelector` is required with, and only allowed with, `PrimaryUserDefinedNetworks`).

**Example NetworkSelectors**:

```yaml
# Select by namespace labels (PrimaryUserDefinedNetworks)
networkSelectors:
- networkSelectionType: PrimaryUserDefinedNetworks
  primaryUserDefinedNetworkSelector:
    namespaceSelector:
      matchLabels:
        tenant: tenant-a

# Select by network labels (ClusterUserDefinedNetworks)
networkSelectors:
- networkSelectionType: ClusterUserDefinedNetworks
  clusterUserDefinedNetworkSelector:
    networkSelector:
      matchLabels:
        tier: frontend
```

**Matching Logic**:
- **PrimaryUserDefinedNetworks**: Finds namespaces matching `namespaceSelector`, then selects Primary UDNs in those namespaces
- **ClusterUserDefinedNetworks**: Directly selects CUDNs matching `networkSelector`

---

## Connect Subnet Allocation

### How Connect Subnets Work

1. **CIDR Allocation**: Admin specifies a CIDR (e.g., `192.168.0.0/16`)
2. **Network Slicing**: Each connected Layer3 network gets a /`networkPrefix` subnet
3. **Per-Node Subnets**: Within each network's slice, nodes get /31 (IPv4) or /127 (IPv6) subnets
4. **Layer2 Handling**: Layer2 networks share a slice, each gets /31 or /127

**Example**:
```yaml
connectSubnets:
- cidr: 192.168.0.0/16       # 65,536 IPs
  networkPrefix: 24           # 256 IPs per network

Connected networks:
- tenant-a (Layer3): 192.168.0.0/24
- tenant-b (Layer3): 192.168.1.0/24
- tenant-c (Layer2): 192.168.2.0/31, 192.168.2.2/31, ...
```

### Capacity Planning Guidelines

**Recommended `networkPrefix` based on max nodes**:

| Max Nodes | Recommended networkPrefix | IPs per Network | Max L3 Networks (with /16 CIDR) |
|-----------|--------------------------|----------------|--------------------------------|
| 10 | /26 | 64 | 1,024 |
| 100 | /23 | 512 | 128 |
| 1,000 | /20 | 4,096 | 16 |
| 5,000 | /17 | 32,768 | 2 |

**Formula**:
- Each Layer3 network needs: `2 * max_nodes` IPs (for /31 per node)
- `networkPrefix` should contain: `4 * max_nodes` IPs (for safety margin)

---

## Validation Rules

### Connect Subnet Immutability

```yaml
# ✅ Valid: Initial creation
spec:
  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24

# ❌ Invalid: Cannot change after creation
spec:
  connectSubnets:
  - cidr: 192.169.0.0/16  # Changed!
    networkPrefix: 24
# Error: connectSubnets is immutable
```

**Workaround**: Delete and recreate ClusterNetworkConnect.

### CIDR Must Be Masked Network Address

```yaml
# ✅ Valid: Host bits zero
connectSubnets:
- cidr: 192.168.0.0/16  # Correct network address

# ❌ Invalid: Host bits set
connectSubnets:
- cidr: 192.168.1.5/16  # Should be 192.168.0.0/16
```

### NetworkPrefix Constraints

```yaml
# ✅ Valid: networkPrefix > CIDR prefix
connectSubnets:
- cidr: 192.168.0.0/16
  networkPrefix: 24  # 24 > 16

# ❌ Invalid: networkPrefix <= CIDR prefix
connectSubnets:
- cidr: 192.168.0.0/16
  networkPrefix: 16  # 16 == 16, invalid

# ❌ Invalid: networkPrefix >= 32 for IPv4
connectSubnets:
- cidr: 192.168.0.0/16
  networkPrefix: 32  # Too large
```

### Dual-Stack Host Bits Matching

```yaml
# ✅ Valid: Matching host bits
connectSubnets:
- cidr: 192.168.0.0/16
  networkPrefix: 24  # 32 - 24 = 8 host bits
- cidr: fd00:c0a8::/32
  networkPrefix: 120 # 128 - 120 = 8 host bits

# ❌ Invalid: Mismatched host bits
connectSubnets:
- cidr: 192.168.0.0/16
  networkPrefix: 24  # 32 - 24 = 8 host bits
- cidr: fd00:c0a8::/32
  networkPrefix: 64  # 128 - 64 = 64 host bits (8 != 64)
```

### Network Selection Types

```yaml
# ✅ Valid: Only allowed types, one entry per type
networkSelectors:
- networkSelectionType: ClusterUserDefinedNetworks
  clusterUserDefinedNetworkSelector:
    networkSelector: {}
- networkSelectionType: PrimaryUserDefinedNetworks
  primaryUserDefinedNetworkSelector:
    namespaceSelector: {}

# ❌ Invalid: Other types not allowed
networkSelectors:
- networkSelectionType: SecondaryUserDefinedNetworks  # Not supported
  secondaryUserDefinedNetworkSelector:
    namespaceSelector: {}
    networkSelector: {}
# Error: Only ClusterUserDefinedNetworks or PrimaryUserDefinedNetworks can be selected
```

### Connectivity Types

```yaml
# ✅ Valid: 1-2 types, no duplicates
connectivity:
- PodNetwork
- ServiceNetwork

# ❌ Invalid: Duplicate values
connectivity:
- PodNetwork
- PodNetwork  # Duplicate
```

---

## Troubleshooting

### Issue 1: Networks Not Connected

**Symptom**: Pods cannot reach each other despite ClusterNetworkConnect.

```bash
kubectl exec -n tenant-a pod-a -- ping 172.17.0.5
# Timeout
```

**Debug**:

```bash
# Check ClusterNetworkConnect status
kubectl get clusternetworkconnect tenant-a-to-tenant-b -o yaml

# Check if networks matched
kubectl get clusternetworkconnect tenant-a-to-tenant-b -o jsonpath='{.status.conditions}'

# Check routes in UDN routers
# Router names are scoped by network: <namespace>_<udn-name> with '-' replaced by '.'
ovn-nbctl lr-route-list tenant.a_tenant.a.network_ovn_cluster_router
ovn-nbctl lr-route-list tenant.b_tenant.b.network_ovn_cluster_router
```

**Fix**:
- Verify `networkSelectors` match actual UDNs/namespaces
- Check that both networks are Primary or selected by ClusterUserDefinedNetworks
- Verify `connectivity` includes `PodNetwork`

---

### Issue 2: Connect Subnet Overlap

**Symptom**: ClusterNetworkConnect is created but reports `Accepted=False` with reason `ResourceAllocationFailed` and an overlap message. Overlaps are checked by the controller, not at admission.

**Error** (condition message, abbreviated):
```
selected networks overlap with cluster network connect subnets: ...
```

**Debug**:

```bash
# Check UDN pod subnets
kubectl get userdefinednetwork -A -o jsonpath='{.items[*].spec.layer3.subnets}'

# Check service CIDR
kubectl cluster-info dump | grep service-cluster-ip-range

# Check node subnets
kubectl get nodes -o jsonpath='{.items[*].spec.podCIDR}'
```

**Fix**: Choose `connectSubnets.cidr` that doesn't overlap with:
- UDN pod subnets (e.g., 172.16.0.0/16)
- Service CIDR (e.g., 10.96.0.0/12)
- Node pod CIDRs (e.g., 10.128.0.0/14)
- Join subnets (typically 100.64.0.0/16)

**Recommended**: Use private range not used elsewhere (e.g., 192.168.0.0/16, 10.240.0.0/16).

---

### Issue 3: Service Access Not Working

**Symptom**: Pods can reach each other but not services.

```bash
# Pod-to-pod works
kubectl exec -n tenant-a pod-a -- ping 172.17.0.5
# Success ✅

# Pod-to-service fails
kubectl exec -n tenant-a pod-a -- curl http://api.tenant-b.svc.cluster.local
# Timeout ❌
```

**Debug**:

```bash
# Check connectivity includes ServiceNetwork
kubectl get clusternetworkconnect -o jsonpath='{.spec.connectivity}'

# Check service exists in target namespace
kubectl get svc -n tenant-b api
```

**Fix**: Add `ServiceNetwork` to `connectivity`:

```yaml
connectivity:
- PodNetwork
- ServiceNetwork  # Add this
```

---

### Issue 4: Capacity Exhausted

**Symptom**: New networks cannot be connected.

**Debug**:

```bash
# Check how many networks currently connected
kubectl get clusternetworkconnect -o yaml | grep networkSelectors

# Calculate capacity:
# CIDR: /16 = 65,536 IPs
# networkPrefix: /24 = 256 IPs per network
# Max networks: 65,536 / 256 = 256
```

**Fix**:
- Use a longer `networkPrefix` (smaller per-network slice) if the planned node count allows it
- A CIDR larger than /16 does not help: OVN's tunnel key limit means it cannot be fully used
- **Note**: `connectSubnets` immutable, requires ClusterNetworkConnect recreation

---

## Best Practices

### 1. Plan Connect Subnets Carefully

```yaml
# ✅ Good: Large enough for growth
connectSubnets:
- cidr: 192.168.0.0/16  # 65,536 IPs (largest fully usable size)
  networkPrefix: 24      # 256 IPs per network → 256 networks

# ❌ Risky: Tight capacity
connectSubnets:
- cidr: 192.168.0.0/20  # 4,096 IPs
  networkPrefix: 24      # 256 IPs per network → 16 networks
```

**Why**: `connectSubnets` is immutable; plan for 2-3x current needs.

---

### 2. Use Hub-and-Spoke for Scalability

```yaml
# ✅ Good: Hub-and-spoke (N connects)
# shared-services ←→ tenant-a
# shared-services ←→ tenant-b
# shared-services ←→ tenant-c

# ❌ Bad: Full mesh (N*(N-1)/2 connects)
# tenant-a ←→ tenant-b
# tenant-a ←→ tenant-c
# tenant-b ←→ tenant-c
```

**Why**: Hub-and-spoke scales linearly (N connects), full mesh scales quadratically.

---

### 3. Document Connectivity Purpose

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: frontend-to-backend
  annotations:
    purpose: "Allow frontend apps to access backend APIs"
    ticket: "INFRA-123"
spec:
  # ...
```

**Why**: Makes intent clear, aids troubleshooting.

---

### 4. Use NetworkPolicy for Access Control

```yaml
# ClusterNetworkConnect enables routing
# NetworkPolicy controls access within connected networks

---
# Enable connectivity
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchExpressions:
        - key: tenant
          operator: In
          values:
          - tenant-a
          - tenant-b
  connectSubnets:
  - cidr: 192.168.0.0/16
    networkPrefix: 24
  connectivity:
  - PodNetwork
---
# Control access with NetworkPolicy
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-tenant-a-on-port-8080
  namespace: tenant-b
spec:
  podSelector:
    matchLabels:
      app: api
  ingress:
  - from:
    - ipBlock:
        cidr: 172.16.0.0/16  # tenant-a UDN subnet
    ports:
    - protocol: TCP
      port: 8080
```

**Why**: Defense-in-depth (connectivity + access control).

---

### 5. Monitor Connect Subnet Utilization

```bash
# ✅ Good: Periodically check capacity
kubectl get clusternetworkconnect -o yaml | \
  grep -A2 connectSubnets | \
  grep cidr

# Calculate current usage vs. capacity
# Alert when utilization > 75%
```

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **ClusterNetworkConnect creation** | ~2s | Network selection + subnet allocation + route programming |
| **Cross-network latency (same-node)** | ~300µs | Connect subnet routing overhead |
| **Cross-network latency (cross-node)** | ~2.5ms | Transit + connect subnet overhead |
| **Max connected networks** | ~32K | OVN tunnel key limit |
| **Route programming per network** | ~500ms | Adds routes to all connected networks |

---

## Related Resources

- **Traffic Flow Documentation**: [Network Connect Flow](../../traffic-flows/advanced-flows/network-connect.md)
- **Controller Documentation**: [Network Connect Controller](../../controllers/ovn-controller/networkconnect-controller.md)
- **UserDefinedNetwork**: [UserDefinedNetwork API](userdefinednetwork.md) - Create UDNs
- **ClusterUserDefinedNetwork**: [ClusterUserDefinedNetwork API](clusteruserdefinednetwork.md) - Cluster-scoped UDNs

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial ClusterNetworkConnect API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
