# UserDefinedNetwork API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `UserDefinedNetwork`
> **Scope**: Namespaced
> **Short Name**: None

---

## Overview

`UserDefinedNetwork` is a namespaced Custom Resource Definition (CRD) that allows users to create secondary networks for pods within a namespace. These networks provide network isolation, custom subnets, and independent routing from the default cluster network, enabling multi-tenancy and advanced networking scenarios.

**Use Cases**:
- Multi-tenancy with network isolation between tenants
- Dedicated networks for specific application tiers (frontend, backend, database)
- Custom IP addressing schemes for regulatory compliance
- Network segmentation for security zones
- Migration from legacy networks with specific subnet requirements

**Key Characteristics**:
- **Namespace-scoped**: Each namespace can have its own UDN
- **Dual interfaces**: Pods get both default (eth0) and UDN (net1) interfaces
- **Network isolation**: UDNs isolated from each other and default network
- **Per-UDN topology**: Dedicated OVN switches, routers, gateway routers
- **Primary or Secondary**: Primary auto-assigned to all pods, Secondary requires annotation

---

## API Specification

### UserDefinedNetwork

```go
type UserDefinedNetwork struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of the desired UDN (immutable after creation)
    Spec UserDefinedNetworkSpec `json:"spec"`

    // Observed status (read-only)
    Status UserDefinedNetworkStatus `json:"status,omitempty"`
}
```

**Important**: `spec` is **immutable** after creation. To change configuration, delete and recreate the UDN.

### UserDefinedNetworkSpec

Defines the network topology and configuration.

```go
type UserDefinedNetworkSpec struct {
    // Network topology: "Layer3" or "Layer2"
    // Required: yes
    Topology NetworkTopology `json:"topology"`

    // Layer3 configuration (required if topology is Layer3)
    Layer3 *Layer3Config `json:"layer3,omitempty"`

    // Layer2 configuration (required if topology is Layer2)
    Layer2 *Layer2Config `json:"layer2,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `topology` | `string` | Yes | Network topology: `"Layer3"` (routed, most common) or `"Layer2"` (switched, flat L2). |
| `layer3` | `Layer3Config` | Conditional | Required when `topology` is `"Layer3"`. Forbidden otherwise. |
| `layer2` | `Layer2Config` | Conditional | Required when `topology` is `"Layer2"`. Forbidden otherwise. |

### Layer3Config

Configuration for Layer3 (routed) topology.

```go
type Layer3Config struct {
    // Network role: "Primary" or "Secondary"
    // Required: yes
    Role NetworkRole `json:"role"`

    // MTU for the network (default: 1400)
    // Range: 576-65536
    MTU int32 `json:"mtu,omitempty"`

    // Pod subnets (1-2 for dual-stack)
    // Required: yes
    Subnets []Layer3Subnet `json:"subnets"`

    // Join subnets for OVN topology (Primary only)
    JoinSubnets []string `json:"joinSubnets,omitempty"`
}

type Layer3Subnet struct {
    // CIDR for the subnet (e.g., "172.16.0.0/16")
    // Required: yes
    CIDR string `json:"cidr"`

    // Host subnet size (subnet assigned to each node)
    // Range: 1-127
    HostSubnet int32 `json:"hostSubnet,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `role` | `string` | Yes | `"Primary"` (auto-assigned to all pods in namespace) or `"Secondary"` (requires `k8s.v1.cni.cncf.io/networks` annotation). |
| `mtu` | `int32` | No | Maximum Transmission Unit. Default: 1400. Min: 576, Max: 65536. For IPv6, min: 1280. |
| `subnets` | `[]Layer3Subnet` | Yes | Pod network subnets. 1 for single-stack, 2 for dual-stack (one per IP family). |
| `subnets[].cidr` | `string` | Yes | CIDR range (e.g., `"172.16.0.0/16"`). Split across nodes. |
| `subnets[].hostSubnet` | `int32` | No | Subnet prefix length per node (e.g., 24 for /24 per node). Auto-assigned if omitted. |
| `joinSubnets` | `[]string` | No | OVN internal join subnets (Primary only). Auto-assigned if omitted. Advanced use only. |

### Layer2Config

Configuration for Layer2 (switched) topology.

```go
type Layer2Config struct {
    // Network role: "Secondary" (Layer2 only supports Secondary)
    // Required: yes
    Role NetworkRole `json:"role"`

    // MTU for the network (default: 1400)
    MTU int32 `json:"mtu,omitempty"`

    // Pod subnets (1-2 for dual-stack)
    Subnets []string `json:"subnets,omitempty"`

    // Reserved subnets for static IP assignment
    ReservedSubnets []string `json:"reservedSubnets,omitempty"`

    // Infrastructure subnets for OVN internal use
    InfrastructureSubnets []string `json:"infrastructureSubnets,omitempty"`

    // Default gateway IPs (Primary only)
    DefaultGatewayIPs []string `json:"defaultGatewayIPs,omitempty"`

    // Join subnets for OVN topology (Primary only)
    JoinSubnets []string `json:"joinSubnets,omitempty"`

    // IPAM configuration
    IPAM *IPAMConfig `json:"ipam,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `role` | `string` | Yes | Must be `"Secondary"` for Layer2 (Primary not supported). |
| `mtu` | `int32` | No | MTU. Default: 1400. |
| `subnets` | `[]string` | Conditional | Pod subnets. Required if IPAM enabled. 1-2 CIDRs. |
| `reservedSubnets` | `[]string` | No | CIDRs reserved for static IP assignment (1-25 entries). Must be within `subnets`. |
| `infrastructureSubnets` | `[]string` | No | CIDRs for OVN infrastructure (1-4 entries). Must be within `subnets`. Cannot overlap with `reservedSubnets`. |
| `defaultGatewayIPs` | `[]string` | No | Default gateway IPs (Primary only). Must be in `infrastructureSubnets`. |
| `joinSubnets` | `[]string` | No | OVN join subnets (Primary only). |
| `ipam` | `IPAMConfig` | No | IPAM configuration. |

### IPAMConfig

IPAM (IP Address Management) configuration for Layer2 networks.

```go
type IPAMConfig struct {
    // IPAM mode: "Enabled" or "Disabled"
    Mode IPAMMode `json:"mode,omitempty"`

    // IP lifecycle: "Persistent"
    Lifecycle NetworkIPAMLifecycle `json:"lifecycle,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Values | Description |
|-------|------|--------|-------------|
| `mode` | `string` | `"Enabled"`, `"Disabled"` | `"Enabled"`: OVN assigns IPs. `"Disabled"`: User manages IPs (Secondary only, disables network policies/services). Default: `"Enabled"`. |
| `lifecycle` | `string` | `"Persistent"` | IP persistence via `ipamclaims.k8s.cni.cncf.io`. Reuses IPs across pod restarts. Only with `mode: Enabled`. |

### UserDefinedNetworkStatus

Reports the observed state (read-only).

```go
type UserDefinedNetworkStatus struct {
    // Status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Condition Types**:
- `NetworkReady`: UDN successfully created and operational
- `NetworkFailed`: UDN creation or operation failed

---

## Examples

### Example 1: Basic Layer3 Primary Network

**Scenario**: Create a primary UDN for all pods in a namespace.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: 172.16.0.0/16
```

**Expected Behavior**:
- All new pods in `tenant-a` namespace get two interfaces:
  - `eth0`: Default cluster network (10.128.x.x)
  - `net1`: UDN network (172.16.x.x)
- Each node gets a /24 subnet from 172.16.0.0/16
- Pods can communicate within UDN via `net1`
- Pods isolated from other UDNs

**Verification**:
```bash
# Check UDN created
kubectl get userdefinednetwork -n tenant-a
# NAME               TOPOLOGY   ROLE     AGE
# tenant-a-network   Layer3     Primary  1m

# Create pod and check interfaces
kubectl run -n tenant-a test-pod --image=nginx
kubectl exec -n tenant-a test-pod -- ip addr
# Should show eth0 (10.128.x.x) and net1 (172.16.x.x)
```

---

### Example 2: Layer3 with Custom MTU and Host Subnet

**Scenario**: Customize MTU and per-node subnet size.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: backend-network
  namespace: backend
spec:
  topology: Layer3
  layer3:
    role: Primary
    mtu: 1500
    subnets:
    - cidr: 172.17.0.0/16
      hostSubnet: 24  # /24 per node (254 IPs)
```

**Expected Behavior**:
- MTU set to 1500 for all UDN interfaces
- Each node gets exactly a /24 subnet (172.17.0.0/24, 172.17.1.0/24, etc.)
- Supports up to 256 nodes (172.17.0.0/16 with /24 per node)

**Host Subnet Calculation**:
- CIDR: 172.17.0.0/16 (65,536 IPs)
- Host subnet: /24 (256 IPs per node)
- Max nodes: 65,536 / 256 = 256 nodes

---

### Example 3: Layer3 Secondary Network

**Scenario**: Create a secondary network that requires explicit pod annotation.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: storage-network
  namespace: backend
spec:
  topology: Layer3
  layer3:
    role: Secondary
    subnets:
    - cidr: 172.18.0.0/16
```

**Expected Behavior**:
- Pods do NOT automatically get `net1` interface
- Only pods with annotation get the interface

**Pod Annotation**:
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: database-pod
  namespace: backend
  annotations:
    k8s.v1.cni.cncf.io/networks: storage-network
spec:
  containers:
  - name: postgres
    image: postgres:13
```

**Result**:
- `database-pod` gets `net1` (172.18.x.x) from `storage-network`
- Other pods in `backend` namespace without annotation do NOT get `net1`

---

### Example 4: Dual-Stack Layer3 Network

**Scenario**: Support both IPv4 and IPv6.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: dual-stack-network
  namespace: frontend
spec:
  topology: Layer3
  layer3:
    role: Primary
    mtu: 1400
    subnets:
    - cidr: 172.19.0.0/16
    - cidr: fd00:172:19::/48
```

**Expected Behavior**:
- Pods get both IPv4 (172.19.x.x) and IPv6 (fd00:172:19::x) addresses on `net1`
- Supports dual-stack communication
- MTU must be >= 1280 for IPv6

**Verification**:
```bash
kubectl exec -n frontend pod1 -- ip addr show net1
# inet 172.19.0.5/24
# inet6 fd00:172:19::5/64
```

---

### Example 5: Layer2 Secondary Network with Disabled IPAM

**Scenario**: Layer2 network where users manage IPs manually.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: legacy-network
  namespace: migration
spec:
  topology: Layer2
  layer2:
    role: Secondary
    mtu: 1500
    ipam:
      mode: Disabled
```

**Expected Behavior**:
- Pods get `net1` interface with MAC address only (no IP assigned by OVN)
- Users must configure IP addresses manually in pods
- **Limitation**: NetworkPolicy, Services, and IP-based features disabled

**Manual IP Configuration** (in pod):
```bash
# Inside pod
ip addr add 192.168.100.10/24 dev net1
ip route add default via 192.168.100.1 dev net1
```

**Use Case**: Migrating legacy applications that manage their own IPs.

---

### Example 6: Layer2 with Reserved Subnets

**Scenario**: Reserve IP ranges for static assignment.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: database-network
  namespace: backend
spec:
  topology: Layer2
  layer2:
    role: Secondary
    subnets:
    - 172.20.0.0/16
    reservedSubnets:
    - 172.20.1.0/24   # Reserved for databases
    - 172.20.2.0/24   # Reserved for caches
```

**Expected Behavior**:
- OVN will NOT automatically assign IPs from 172.20.1.0/24 and 172.20.2.0/24
- These ranges available for static IP assignment
- Rest of 172.20.0.0/16 used for dynamic allocation

**Static IP Assignment** (using annotations):
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: postgres-primary
  annotations:
    k8s.v1.cni.cncf.io/networks: |
      [
        {
          "name": "database-network",
          "ips": ["172.20.1.10"]
        }
      ]
spec:
  # ...
```

---

## Network Isolation

### Default Behavior

**UDNs are isolated by default**:

```
Namespace: tenant-a
  UDN: tenant-a-network (172.16.0.0/16)
  Pod A: 172.16.0.5

Namespace: tenant-b
  UDN: tenant-b-network (172.17.0.0/16)
  Pod B: 172.17.0.5

Result:
  Pod A → Pod B (via net1): ❌ BLOCKED (no route between UDNs)
```

### Cross-UDN Communication

To enable communication between UDNs, use **ClusterNetworkConnect**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork:
    name: tenant-a-network
    namespace: tenant-a
  toNetwork:
    name: tenant-b-network
    namespace: tenant-b
```

**After Network Connect**:
```
Pod A → Pod B (via net1): ✅ ALLOWED
```

See: [ClusterNetworkConnect API](clusternetworkconnect.md)

---

## Validation Rules

### Topology and Config Consistency

```yaml
# ✅ Valid: Layer3 with layer3 config
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: 172.16.0.0/16

# ❌ Invalid: Layer3 without layer3 config
spec:
  topology: Layer3
  layer2:  # Wrong config type
    role: Secondary

# ❌ Invalid: Both layer3 and layer2 configs
spec:
  topology: Layer3
  layer3: {...}
  layer2: {...}  # Forbidden
```

### Dual-Stack Subnets

```yaml
# ✅ Valid: Different IP families
subnets:
- cidr: 172.16.0.0/16      # IPv4
- cidr: fd00:172:16::/48   # IPv6

# ❌ Invalid: Same IP family
subnets:
- cidr: 172.16.0.0/16
- cidr: 172.17.0.0/16  # Both IPv4
```

### MTU with IPv6

```yaml
# ✅ Valid: MTU >= 1280 for IPv6
spec:
  topology: Layer3
  layer3:
    mtu: 1400
    subnets:
    - cidr: fd00:172:16::/48

# ❌ Invalid: MTU < 1280 for IPv6
spec:
  topology: Layer3
  layer3:
    mtu: 1200  # Too small for IPv6
    subnets:
    - cidr: fd00:172:16::/48
```

### Host Subnet Size

```yaml
# ✅ Valid: hostSubnet > CIDR prefix
subnets:
- cidr: 172.16.0.0/16
  hostSubnet: 24  # 24 > 16, creates /24 subnets

# ❌ Invalid: hostSubnet <= CIDR prefix
subnets:
- cidr: 172.16.0.0/16
  hostSubnet: 16  # 16 == 16, invalid

# ❌ Invalid: hostSubnet >= 32 for IPv4
subnets:
- cidr: 172.16.0.0/16
  hostSubnet: 32  # Too large
```

### Layer2 Role Restriction

```yaml
# ✅ Valid: Layer2 with Secondary
spec:
  topology: Layer2
  layer2:
    role: Secondary

# ❌ Invalid: Layer2 with Primary (not supported in this version)
spec:
  topology: Layer2
  layer2:
    role: Primary  # Not allowed
```

### IPAM Disabled Restrictions

```yaml
# ✅ Valid: IPAM Disabled with Secondary, no subnets
spec:
  topology: Layer2
  layer2:
    role: Secondary
    ipam:
      mode: Disabled
    # subnets omitted

# ❌ Invalid: IPAM Disabled with subnets
spec:
  topology: Layer2
  layer2:
    role: Secondary
    ipam:
      mode: Disabled
    subnets:
    - 172.16.0.0/16  # Forbidden with Disabled IPAM

# ❌ Invalid: IPAM Disabled with Primary
spec:
  topology: Layer2
  layer2:
    role: Primary  # Must be Secondary for Disabled IPAM
    ipam:
      mode: Disabled
```

---

## Troubleshooting

### Issue 1: Pod Missing net1 Interface

**Symptom**: Pod only has `eth0`, no `net1`.

```bash
kubectl exec -n tenant-a pod1 -- ip addr
# Only shows eth0, net1 missing
```

**Debug**:

```bash
# Check UDN exists
kubectl get userdefinednetwork -n tenant-a

# Check UDN role
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o jsonpath='{.spec.layer3.role}'

# If Secondary, check pod annotation
kubectl get pod -n tenant-a pod1 -o jsonpath='{.metadata.annotations}'

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server | grep UDN
```

**Fix**:
- **Primary network**: Recreate pod (UDN may have been created after pod)
- **Secondary network**: Add annotation `k8s.v1.cni.cncf.io/networks: <udn-name>`
- Verify UDN status: `kubectl get userdefinednetwork -n <namespace> <name> -o yaml`

---

### Issue 2: Cross-UDN Traffic Blocked

**Symptom**: Cannot ping pod in another UDN.

```bash
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Timeout
```

**Debug**:

```bash
# Check if ClusterNetworkConnect exists
kubectl get clusternetworkconnect

# Check routes in UDN router
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router | grep 172.17.0.0
```

**Fix**: Create `ClusterNetworkConnect` to enable cross-UDN routing.

---

### Issue 3: Spec Immutability Error

**Symptom**: Cannot update UDN spec.

```bash
kubectl edit userdefinednetwork -n tenant-a tenant-a-network
# Error: spec is immutable
```

**Explanation**: UDN spec cannot be modified after creation (enforced by validation webhook).

**Fix**: Delete and recreate UDN (will require pod recreation).

```bash
# Delete UDN (pods will lose net1)
kubectl delete userdefinednetwork -n tenant-a tenant-a-network

# Recreate pods lose network attachment
# Recreate UDN with new spec
kubectl apply -f new-udn.yaml

# Recreate pods to get new net1
kubectl delete pod -n tenant-a --all
```

---

### Issue 4: MTU Mismatch

**Symptom**: Packet loss or connectivity issues with large packets.

**Debug**:

```bash
# Check UDN MTU
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o jsonpath='{.spec.layer3.mtu}'

# Check actual interface MTU in pod
kubectl exec -n tenant-a pod1 -- ip link show net1 | grep mtu
```

**Fix**: Ensure MTU consistent across:
- UDN spec (`spec.layer3.mtu` or `spec.layer2.mtu`)
- Physical network (node NICs)
- Underlay network (Geneve overhead: typically -100 from node MTU)

---

### Issue 5: Subnet Exhaustion

**Symptom**: New pods fail to get IP addresses.

```bash
kubectl get pod -n tenant-a
# pod3   0/1   ContainerCreating   (waiting for IP)
```

**Debug**:

```bash
# Check subnet size and host subnet
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o yaml

# Calculate capacity:
# CIDR: 172.16.0.0/16 = 65,536 IPs
# Host subnet: /24 = 256 IPs per node
# Max nodes: 256

# Check how many nodes
kubectl get nodes | wc -l
```

**Fix**:
- Use larger CIDR (e.g., /15 instead of /16)
- Use smaller host subnet (e.g., /25 = 128 IPs per node)
- **Note**: Spec immutable, requires UDN recreation

---

## Best Practices

### 1. Use Non-Overlapping Subnets

```yaml
# ✅ Good: Distinct subnets for each UDN
# tenant-a: 172.16.0.0/16
# tenant-b: 172.17.0.0/16
# tenant-c: 172.18.0.0/16

# ❌ Bad: Overlapping subnets
# tenant-a: 172.16.0.0/16
# tenant-b: 172.16.0.0/17  # Overlaps with tenant-a
```

**Why**: Prevents routing conflicts and simplifies network troubleshooting.

---

### 2. Document Network Purpose

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: database-network
  namespace: backend
  annotations:
    description: "Isolated network for database tier, supports PostgreSQL and Redis"
    compliance: "PCI-DSS compliant subnet range"
spec:
  # ...
```

**Why**: Helps operations team understand network purpose and requirements.

---

### 3. Plan for Growth

```yaml
# ✅ Good: Room for growth
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: 172.16.0.0/16
      hostSubnet: 25  # 128 IPs per node, supports 512 nodes

# ❌ Risky: Tight capacity
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: 172.16.0.0/24
      hostSubnet: 28  # 16 IPs per node, supports 16 nodes
```

**Calculation**:
- Plan for 2-3x current node count
- Consider pod density per node
- Account for future scaling

---

### 4. Use Primary for Namespace-Wide, Secondary for Selective

```yaml
# ✅ Good: Primary for all pods in tenant namespace
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-network
  namespace: tenant-a
spec:
  topology: Layer3
  layer3:
    role: Primary  # All pods get net1
    subnets:
    - cidr: 172.16.0.0/16

# ✅ Good: Secondary for specific pods (e.g., storage)
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: storage-network
  namespace: backend
spec:
  topology: Layer3
  layer3:
    role: Secondary  # Only annotated pods get net1
    subnets:
    - cidr: 172.19.0.0/16
```

---

### 5. Set Appropriate MTU

```yaml
# ✅ Good: MTU accounts for encapsulation overhead
spec:
  topology: Layer3
  layer3:
    mtu: 1400  # Default, safe for most deployments
    # Node MTU: 1500
    # Geneve overhead: ~100
    # UDN MTU: 1400

# For jumbo frames:
spec:
  topology: Layer3
  layer3:
    mtu: 8900
    # Node MTU: 9000
    # UDN MTU: 8900
```

**Formula**: UDN MTU = Node MTU - Encapsulation Overhead (~100 for Geneve)

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **UDN creation** | ~5s | NBDB programming + SBDB distribution |
| **Pod net1 attachment** | ~200ms | CNI ADD for second interface |
| **Within-UDN latency (same-node)** | ~200µs | Direct L2/L3 forwarding |
| **Within-UDN latency (cross-node)** | ~2ms | Transit switch overhead |
| **Cross-UDN latency (with Network Connect)** | ~2ms | Router-to-router forwarding |
| **Max UDNs per namespace** | ~10 | Practical limit |
| **Max pods per UDN** | Unlimited | Limited by subnet size |

---

## Related Resources

- **Traffic Flow Documentation**: [UDN Traffic Flow](../../traffic-flows/advanced-flows/udn-traffic.md)
- **Controller Documentation**: [UDN Zone Controller](../../controllers/ovn-controller/udnenabledsvc-controller.md)
- **ClusterNetworkConnect**: [ClusterNetworkConnect API](clusternetworkconnect.md) - Cross-UDN connectivity
- **ClusterUserDefinedNetwork**: [ClusterUserDefinedNetwork API](clusteruserdefinednetwork.md) - Cluster-scoped UDNs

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial UserDefinedNetwork API reference (Phase 5, Week 21) |
