# UserDefinedNetwork API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `UserDefinedNetwork`
> **Scope**: Namespaced
> **Short Name**: `udn`

---

## Overview

`UserDefinedNetwork` is a namespaced Custom Resource Definition (CRD) that allows users to create primary or secondary networks for pods within a namespace. These networks provide network isolation, custom subnets, and independent routing from the default cluster network, enabling multi-tenancy and advanced networking scenarios.

**Use Cases**:
- Multi-tenancy with network isolation between tenants
- Dedicated networks for specific application tiers (frontend, backend, database)
- Custom IP addressing schemes for regulatory compliance
- Network segmentation for security zones
- Migration from legacy networks with specific subnet requirements

**Key Characteristics**:
- **Namespace-scoped**: Each namespace can have its own UDN (at most one Primary UDN per namespace)
- **Dual interfaces**: With a Primary UDN, pods keep `eth0` on the default network (used only for kubelet health checks) and get `ovn-udn1` as their primary interface; Secondary UDNs are attached as additional interfaces (`net1`, ...)
- **Namespace label for Primary**: A namespace must carry the `k8s.ovn.org/primary-user-defined-network` label, set at namespace creation, to host a Primary UDN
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

    // Specification of the desired UDN (mostly immutable after creation)
    // Required: yes
    Spec UserDefinedNetworkSpec `json:"spec"`

    // Observed status (read-only)
    Status UserDefinedNetworkStatus `json:"status,omitempty"`
}
```

**Important**: Most of `spec` is **immutable** after creation, enforced by CEL rules in the CRD: `topology`, the whole `layer2` section, and `layer3.role`, `layer3.mtu` and `layer3.joinSubnets`. The exception is `layer3.subnets` on a Primary network: subnets can be appended, but existing ones cannot be removed and their `hostSubnet` cannot change. To change anything else, delete and recreate the UDN.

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
| `topology` | `NetworkTopology` (string) | Yes | Network topology: `"Layer3"` (routed, one subnet per node) or `"Layer2"` (one logical switch shared by all nodes). Enum `Layer2` \| `Layer3`. **Immutable**. |
| `layer3` | `Layer3Config` | Conditional | Required when `topology` is `"Layer3"`. Forbidden otherwise. |
| `layer2` | `Layer2Config` | Conditional | Required when `topology` is `"Layer2"`. Forbidden otherwise. **Immutable**. |

### Layer3Config

Configuration for Layer3 (routed) topology.

```go
type Layer3Config struct {
    // Network role: "Primary" or "Secondary"
    // Required: yes, immutable
    Role NetworkRole `json:"role"`

    // MTU for the network (default: globally configured MTU, 1400)
    // Range: 576-65536, immutable
    MTU int32 `json:"mtu,omitempty"`

    // Pod subnets (1-400; Secondary networks: at most 2, one per IP family)
    // Required: yes
    Subnets []Layer3Subnet `json:"subnets,omitempty"`

    // Join subnets for OVN topology (Primary only, immutable)
    JoinSubnets DualStackCIDRs `json:"joinSubnets,omitempty"`
}

type Layer3Subnet struct {
    // CIDR for the subnet (e.g., "172.16.0.0/16")
    // Required: yes
    CIDR CIDR `json:"cidr,omitempty"`

    // Host subnet size (subnet assigned to each node)
    // Range: 1-127
    HostSubnet int32 `json:"hostSubnet,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `role` | `NetworkRole` (string) | Yes | `"Primary"` (auto-assigned to all pods in namespace) or `"Secondary"` (requires `k8s.v1.cni.cncf.io/networks` annotation). **Immutable**. |
| `mtu` | `int32` | No | Maximum Transmission Unit. Default: the globally configured MTU (1400). Min: 576, Max: 65536. With an IPv6 subnet, min: 1280. **Immutable**. |
| `subnets` | `[]Layer3Subnet` | Yes | Pod network subnets, 1-400 entries. Each IP family can have multiple subnets; subnets must not overlap, contain each other or repeat, and subnets of the same IP family must use the same `hostSubnet`. Secondary networks may define at most 2 subnets (one per IP family) and cannot change them. On Primary networks subnets can be appended later; existing subnets cannot be removed. |
| `subnets[].cidr` | `CIDR` (string) | Yes | CIDR range (e.g., `"172.16.0.0/16"`), max length 43. Split across nodes. |
| `subnets[].hostSubnet` | `int32` | No | Subnet prefix length per node (e.g., 24 for /24 per node). Range 1-127; must be longer than the CIDR prefix and < 32 for IPv4. Auto-assigned if omitted. **Immutable**. |
| `joinSubnets` | `DualStackCIDRs` (`[]CIDR`) | No | OVN internal join subnets (Primary only). 1-2 CIDRs, one per IP family. Auto-assigned if omitted. Advanced use only. **Immutable**. |

### Layer2Config

Configuration for Layer2 (switched) topology.

```go
type Layer2Config struct {
    // Network role: "Primary" or "Secondary"
    // Required: yes
    Role NetworkRole `json:"role"`

    // MTU for the network (default: globally configured MTU, 1400)
    // Range: 576-65536
    MTU int32 `json:"mtu,omitempty"`

    // Pod subnets (1-2 for dual-stack)
    Subnets DualStackCIDRs `json:"subnets,omitempty"`

    // Reserved subnets for static IP assignment (Primary only, 1-25)
    ReservedSubnets []CIDR `json:"reservedSubnets,omitempty"`

    // Infrastructure subnets for OVN internal use (Primary only, 1-4)
    InfrastructureSubnets []CIDR `json:"infrastructureSubnets,omitempty"`

    // Default gateway IPs (Primary only, 1-2)
    DefaultGatewayIPs DualStackIPs `json:"defaultGatewayIPs,omitempty"`

    // Join subnets for OVN topology (Primary only)
    JoinSubnets DualStackCIDRs `json:"joinSubnets,omitempty"`

    // IPAM configuration
    IPAM *IPAMConfig `json:"ipam,omitempty"`

    // MAC spoof protection configuration
    MACSecurity *MACSecurityConfig `json:"macSecurity,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `role` | `NetworkRole` (string) | Yes | `"Primary"` or `"Secondary"`. |
| `mtu` | `int32` | No | MTU. Default: the globally configured MTU (1400). Min: 576, Max: 65536. With an IPv6 subnet, min: 1280. |
| `subnets` | `DualStackCIDRs` (`[]CIDR`) | Conditional | Pod subnets. Required when `ipam.mode` is `Enabled` or unset; must be omitted when `ipam.mode` is `Disabled`. 1-2 CIDRs, one per IP family. |
| `reservedSubnets` | `[]CIDR` | No | CIDRs reserved for static IP assignment, excluded from automatic allocation (1-25 entries). Primary only. Must be masked network addresses within `subnets`. |
| `infrastructureSubnets` | `[]CIDR` | No | CIDRs for OVN infrastructure (1-4 entries). Primary only. Must be masked network addresses within `subnets`. Cannot overlap with `reservedSubnets`. |
| `defaultGatewayIPs` | `DualStackIPs` (`[]IP`) | No | Default gateway IPs (Primary only). 1-2 IPs, one per IP family, one for every subnet. Must belong to `subnets`, and to `infrastructureSubnets` when that field is set. |
| `joinSubnets` | `DualStackCIDRs` (`[]CIDR`) | No | OVN join subnets (Primary only). 1-2 CIDRs, one per IP family. |
| `ipam` | `IPAMConfig` | No | IPAM configuration. |
| `macSecurity` | `MACSecurityConfig` | No | MAC spoof protection. `macSecurity.mode` (required when the section is set) is `Enabled` or `Disabled`. `Disabled` is only supported for Secondary networks with `ipam.mode: Disabled`. |

The whole `layer2` section is **immutable** after creation.

### IPAMConfig

IPAM (IP Address Management) configuration for Layer2 networks.

```go
type IPAMConfig struct {
    // IPAM mode: "Enabled", "Disabled" or "DHCP" (DHCP is rejected for Layer2)
    Mode IPAMMode `json:"mode,omitempty"`

    // IP lifecycle: "Persistent"
    Lifecycle NetworkIPAMLifecycle `json:"lifecycle,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Values | Description |
|-------|------|--------|-------------|
| `mode` | `string` | `"Enabled"`, `"Disabled"`, `"DHCP"` | `"Enabled"`: OVN assigns IPs. `"Disabled"`: User manages IPs (Secondary only, disables network policies/services). `"DHCP"` is part of the enum but is only supported for Localnet topology (ClusterUserDefinedNetwork); it is rejected for Layer2. Default: `"Enabled"`. |
| `lifecycle` | `string` | `"Persistent"` | IP persistence via `ipamclaims.k8s.cni.cncf.io`. Reuses IPs across pod restarts. Only with `mode: Enabled`. |

When `ipam` is set, at least one of its fields must be set (`MinProperties=1`).

### UserDefinedNetworkStatus

Reports the observed state (read-only).

```go
type UserDefinedNetworkStatus struct {
    // Status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`

    // Name of the Linux VRF device created for this network on the nodes
    // (populated for primary networks, max length 15)
    VRFName *string `json:"vrfName,omitempty"`
}
```

**Condition Types**:

| Type | Status | Reason | Meaning |
|------|--------|--------|---------|
| `NetworkCreated` | `True` | `NetworkAttachmentDefinitionCreated` | The NetworkAttachmentDefinition for the UDN has been created. |
| `NetworkCreated` | `False` | `NetworkAttachmentDefinitionDeleted` | The NetworkAttachmentDefinition is being deleted. |
| `NetworkCreated` | `False` | `SyncError` | Reconciliation failed; the message carries the error. |
| `NetworkAllocationSucceeded` | `True` | `NetworkAllocationSucceeded` | Network allocation succeeded for all synced nodes. |
| `NetworkAllocationSucceeded` | `False` | `InternalError` | Network allocation failed for at least one node. |
| `NodesSelected` | `True` / `False` | `DynamicAllocation` | Reported when dynamic UDN node allocation is enabled: whether any node currently has the network rendered. |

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
- The `tenant-a` namespace must have been created with the `k8s.ovn.org/primary-user-defined-network` label
- All new pods in `tenant-a` namespace get two interfaces:
  - `eth0`: Default cluster network (only used for kubelet health checks)
  - `ovn-udn1`: UDN network (172.16.x.x), the pod's primary interface
- Each node gets a /24 subnet from 172.16.0.0/16
- Pods can communicate within UDN via `ovn-udn1`
- Pods isolated from other UDNs

**Verification**:
```bash
# Check UDN created
kubectl get userdefinednetwork -n tenant-a
# NAME               AGE
# tenant-a-network   1m

# Create pod and check interfaces
kubectl run -n tenant-a test-pod --image=nginx
kubectl exec -n tenant-a test-pod -- ip addr
# Should show eth0 (default network) and ovn-udn1 (172.16.x.x)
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
- Pods get both IPv4 (172.19.x.x) and IPv6 (fd00:172:19::x) addresses on `ovn-udn1`
- Supports dual-stack communication
- MTU must be >= 1280 for IPv6

**Verification**:
```bash
kubectl exec -n frontend pod1 -- ip addr show ovn-udn1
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

### Example 6: Primary Layer2 with Reserved Subnets

**Scenario**: Reserve IP ranges for static assignment. `reservedSubnets` is only supported for Primary networks.

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: database-network
  namespace: backend
spec:
  topology: Layer2
  layer2:
    role: Primary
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

**Static IP Assignment** (primary UDN, requires the `--enable-preconfigured-udn-addresses` feature):
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: postgres-primary
  namespace: backend
  annotations:
    v1.multus-cni.io/default-network: |
      {"name": "default", "namespace": "ovn-kubernetes", "ips": ["172.20.1.10"]}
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
  Pod A → Pod B: ❌ BLOCKED (no route between UDNs)
```

### Cross-UDN Communication

To enable communication between UDNs, use **ClusterNetworkConnect**:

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
        - key: kubernetes.io/metadata.name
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

ClusterNetworkConnect only selects Primary UDNs and CUDNs.

**After Network Connect**:
```
Pod A → Pod B: ✅ ALLOWED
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

# ❌ Invalid for Layer3 Secondary and for Layer2 (any role): Same IP family
# ✅ Valid for Layer3 Primary: several subnets per IP family are allowed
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

### Layer2 Roles

```yaml
# ✅ Valid: Layer2 with Secondary
spec:
  topology: Layer2
  layer2:
    role: Secondary
    subnets:
    - 172.16.0.0/16

# ✅ Valid: Layer2 with Primary
spec:
  topology: Layer2
  layer2:
    role: Primary
    subnets:
    - 172.16.0.0/16

# ❌ Invalid: Primary-only fields on a Secondary network
spec:
  topology: Layer2
  layer2:
    role: Secondary
    subnets:
    - 172.16.0.0/16
    reservedSubnets:  # Also joinSubnets, infrastructureSubnets, defaultGatewayIPs
    - 172.16.1.0/24
# Error: reservedSubnets is only supported for Primary network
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

### Issue 1: Pod Missing UDN Interface

**Symptom**: Pod only has `eth0`, no `ovn-udn1` (Primary) or `net1` (Secondary).

```bash
kubectl exec -n tenant-a pod1 -- ip addr
# Only shows eth0, UDN interface missing
```

**Debug**:

```bash
# Check UDN exists
kubectl get userdefinednetwork -n tenant-a

# Check UDN role
kubectl get userdefinednetwork -n tenant-a tenant-a-network -o jsonpath='{.spec.layer3.role}'

# If Secondary, check pod annotation
kubectl get pod -n tenant-a pod1 -o jsonpath='{.metadata.annotations}'

# Check ovnkube-controller logs on the pod's node
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller | grep <pod-name>
```

**Fix**:
- **Primary network**: Verify the namespace has the `k8s.ovn.org/primary-user-defined-network` label (it must be set when the namespace is created), then recreate pod (UDN may have been created after pod)
- **Secondary network**: Add annotation `k8s.v1.cni.cncf.io/networks: <udn-name>`
- Verify UDN status: `kubectl get userdefinednetwork -n <namespace> <name> -o yaml`

---

### Issue 2: Cross-UDN Traffic Blocked

**Symptom**: Cannot ping pod in another UDN.

```bash
kubectl exec -n tenant-a pod-a -- ping 172.17.0.5
# Timeout
```

**Debug**:

```bash
# Check if ClusterNetworkConnect exists
kubectl get clusternetworkconnect

# Check routes in UDN router
ovn-nbctl lr-route-list tenant.a_tenant.a.network_ovn_cluster_router | grep 172.17.0.0
```

**Fix**: Create `ClusterNetworkConnect` to enable cross-UDN routing.

---

### Issue 3: Spec Immutability Error

**Symptom**: Cannot update UDN spec.

```bash
kubectl edit userdefinednetwork -n tenant-a tenant-a-network
# Error (examples): Topology is immutable / Layer2 is immutable / role is immutable / mtu is immutable
```

**Explanation**: Most UDN spec fields cannot be modified after creation (enforced by CEL validation rules in the CRD). Appending subnets to a Primary Layer3 network is allowed.

**Fix**: Delete and recreate UDN (will require pod recreation).

```bash
# Delete UDN (deletion is blocked while pods still use the network, so remove those pods first)
kubectl delete userdefinednetwork -n tenant-a tenant-a-network

# Recreate UDN with new spec
kubectl apply -f new-udn.yaml

# Recreate pods so they attach to the new network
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
kubectl exec -n tenant-a pod1 -- ip link show ovn-udn1 | grep mtu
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
- Primary Layer3 network: append another subnet to `spec.layer3.subnets` (same `hostSubnet` as the existing subnets of that IP family)
- Otherwise recreate the UDN with a larger CIDR or a smaller host subnet (e.g., /25 = 128 IPs per node); `hostSubnet` and Secondary subnets are immutable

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
    role: Primary  # All pods get ovn-udn1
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
| **Pod UDN interface attachment** | ~200ms | CNI ADD for second interface |
| **Within-UDN latency (same-node)** | ~200µs | Direct L2/L3 forwarding |
| **Within-UDN latency (cross-node)** | ~2ms | Transit switch overhead |
| **Cross-UDN latency (with Network Connect)** | ~2ms | Router-to-router forwarding |
| **Primary UDNs per namespace** | 1 | A namespace can have only one primary network |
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

<!-- code-validated: d1130b92a 2026-12-01 -->
