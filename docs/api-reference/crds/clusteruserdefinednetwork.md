# ClusterUserDefinedNetwork API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `ClusterUserDefinedNetwork`
> **Scope**: Cluster
> **Short Name**: `cudn`

---

## Overview

`ClusterUserDefinedNetwork` (CUDN) is a cluster-scoped Custom Resource Definition (CRD) that creates User Defined Networks shared across multiple namespaces. Unlike namespace-scoped UserDefinedNetwork, CUDNs allow multiple tenants to share a common network while maintaining namespace isolation for other resources.

**Use Cases**:
- Multi-tenant networks shared across departments
- Shared infrastructure networks (e.g., monitoring, logging)
- Cross-namespace service communication within trust boundaries
- EVPN-connected networks spanning multiple namespaces
- Cluster-wide secondary networks for specific workload types

**Key Characteristics**:
- **Cluster-scoped**: Created cluster-wide, selected per namespace via labels
- **Namespace selector**: Targets specific namespaces by labels
- **Multi-topology**: Supports Layer2, Layer3, and Localnet
- **Multi-transport**: Geneve (default), EVPN, or NoOverlay
- **Immutable spec**: Network configuration cannot be changed after creation

---

## API Specification

### ClusterUserDefinedNetwork

```go
type ClusterUserDefinedNetwork struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of network configuration
    // Required: yes
    Spec ClusterUserDefinedNetworkSpec `json:"spec"`

    // Observed status (read-only)
    Status ClusterUserDefinedNetworkStatus `json:"status,omitempty"`
}
```

### ClusterUserDefinedNetworkSpec

Defines which namespaces and network configuration.

```go
type ClusterUserDefinedNetworkSpec struct {
    // Namespace selector
    // Required: yes
    NamespaceSelector metav1.LabelSelector `json:"namespaceSelector"`

    // Network spec (topology, transport, configuration)
    // Required: yes
    // **Immutable**: Cannot be changed after creation
    Network NetworkSpec `json:"network"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `namespaceSelector` | `metav1.LabelSelector` | Yes | Selects namespaces where network is available. Pods in matching namespaces can use this network. |
| `network` | `NetworkSpec` | Yes | Network configuration (topology, transport, subnets). **Immutable after creation**. |

### NetworkSpec

Defines network topology and configuration.

```go
type NetworkSpec struct {
    // Topology: "Layer2", "Layer3", or "Localnet"
    // Required: yes
    Topology NetworkTopology `json:"topology"`

    // Layer3 config (required if topology=Layer3)
    Layer3 *Layer3Config `json:"layer3,omitempty"`

    // Layer2 config (required if topology=Layer2)
    Layer2 *Layer2Config `json:"layer2,omitempty"`

    // Localnet config (required if topology=Localnet)
    Localnet *LocalnetConfig `json:"localnet,omitempty"`

    // Transport: "Geneve" (default), "EVPN", or "NoOverlay"
    Transport TransportOption `json:"transport,omitempty"`

    // NoOverlay config (if transport=NoOverlay)
    NoOverlay *NoOverlayConfig `json:"noOverlay,omitempty"`

    // EVPN config (if transport=EVPN)
    EVPN *EVPNConfig `json:"evpn,omitempty"`
}
```

**Topology Options**:

| Topology | Description | Use Case |
|----------|-------------|----------|
| `Layer3` | Layer 2 segment per node, Layer 3 routing between nodes | Standard multi-node networks |
| `Layer2` | Single logical switch shared by all nodes | VM migration, Layer 2 stretching |
| `Localnet` | Connect to physical network (based on Layer2) | Integration with external networks |

**Transport Options**:

| Transport | Description | Use Case |
|-----------|-------------|----------|
| `Geneve` (default) | Geneve overlay tunnels | Standard OVN-K deployments |
| `EVPN` | EVPN with VXLAN | Integration with EVPN fabric |
| `NoOverlay` | No encapsulation, native routing | High-performance, BGP-based |

### Layer3Config

Layer 3 network configuration.

```go
type Layer3Config struct {
    // Role: "Primary" or "Secondary"
    // Required: yes
    Role NetworkRole `json:"role"`

    // MTU (optional, default: 1400)
    MTU int32 `json:"mtu,omitempty"`

    // Subnets (1-2 for dual-stack)
    // Required: yes
    Subnets []Layer3Subnet `json:"subnets"`

    // Join subnets (optional, Primary only)
    JoinSubnets DualStackCIDRs `json:"joinSubnets,omitempty"`
}

type Layer3Subnet struct {
    // Supernet CIDR (split per-node)
    // Required: yes
    CIDR CIDR `json:"cidr"`

    // Per-node subnet size (optional, auto if omitted)
    HostSubnet int32 `json:"hostSubnet,omitempty"`
}
```

### Layer2Config

Layer 2 network configuration.

```go
type Layer2Config struct {
    // Role: "Primary" or "Secondary"
    // Required: yes
    Role NetworkRole `json:"role"`

    // MTU (optional, default: 1400)
    MTU int32 `json:"mtu,omitempty"`

    // Subnets (optional, 1-2 for dual-stack)
    Subnets DualStackCIDRs `json:"subnets,omitempty"`

    // Reserved subnets (optional, max 25)
    ReservedSubnets []CIDR `json:"reservedSubnets,omitempty"`

    // Infrastructure subnets (optional, max 4)
    InfrastructureSubnets []CIDR `json:"infrastructureSubnets,omitempty"`

    // Default gateway IPs (optional, Primary only)
    DefaultGatewayIPs DualStackIPs `json:"defaultGatewayIPs,omitempty"`

    // Join subnets (optional, Primary only)
    JoinSubnets DualStackCIDRs `json:"joinSubnets,omitempty"`

    // IPAM config (optional)
    IPAM *IPAMConfig `json:"ipam,omitempty"`
}
```

### EVPNConfig

EVPN transport configuration.

```go
type EVPNConfig struct {
    // VTEP resource name
    // Required: yes
    VTEP string `json:"vtep"`

    // MAC-VRF (Layer 2 EVPN, required for Layer2 topology)
    MACVRF *VRFConfig `json:"macVRF,omitempty"`

    // IP-VRF (Layer 3 EVPN, required for Layer3 topology)
    IPVRF *VRFConfig `json:"ipVRF,omitempty"`
}

type VRFConfig struct {
    // VNI (1-16777215)
    // Required: yes
    VNI int32 `json:"vni"`

    // Route Target (optional, auto-generated if omitted)
    RouteTarget RouteTargetString `json:"routeTarget,omitempty"`
}
```

**VNI (Virtual Network Identifier)**:
- 24-bit VXLAN identifier
- Range: 1-16,777,215
- Must be unique cluster-wide

**Route Target Format**:
- `EF:OPQR` = 2-byte AS (1-65535) : local admin (4 bytes, 0-4294967295)
- `GHJK:MN` = 4-byte AS (65536-4294967295) : local admin (2 bytes, 0-65535)
- `A.B.C.D:MN` = IPv4 address : local admin (2 bytes, 0-65535)
- Auto-generated as `<AS>:<VNI>` if omitted

### ClusterUserDefinedNetworkStatus

Reports observed state (read-only).

```go
type ClusterUserDefinedNetworkStatus struct {
    // Status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Condition Types**:
- `NetworkReady`: Network successfully created and available
- `NetworkFailed`: Network creation failed

---

## Examples

### Example 1: Basic Layer3 Primary Network

**Scenario**: Shared Layer3 network across multiple namespaces.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: shared-backend-network
spec:
  namespaceSelector:
    matchLabels:
      network: backend

  network:
    topology: Layer3
    layer3:
      role: Primary
      subnets:
      - cidr: "10.100.0.0/16"
        hostSubnet: 24  # Each node gets /24 subnet
```

**Expected Behavior**:
- Namespaces with label `network: backend` get this network as primary
- All pods in matching namespaces automatically attached
- Node 1 pods: `10.100.0.0/24`
- Node 2 pods: `10.100.1.0/24`
- Layer 3 routing between nodes

**Use Case**: Shared backend network for multiple microservice namespaces.

---

### Example 2: Layer2 Primary with Custom Gateway

**Scenario**: Layer2 network with specific default gateway.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: shared-layer2-network
spec:
  namespaceSelector:
    matchLabels:
      tier: frontend

  network:
    topology: Layer2
    layer2:
      role: Primary
      subnets:
      - "192.168.100.0/24"
      defaultGatewayIPs:
      - "192.168.100.1"
      infrastructureSubnets:
      - "192.168.100.0/28"  # Reserve IPs for infrastructure
```

**Expected Behavior**:
- Single Layer 2 broadcast domain across all nodes
- Default gateway: `192.168.100.1`
- IPs `192.168.100.0-192.168.100.15` reserved for infrastructure
- Pods get IPs from `192.168.100.16-192.168.100.254`

**Use Case**: Layer 2 stretching for VM migration scenarios.

---

### Example 3: EVPN Layer2 Network

**Scenario**: EVPN-based Layer2 network for external connectivity.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: evpn-finance-network
spec:
  namespaceSelector:
    matchLabels:
      department: finance

  network:
    topology: Layer2
    transport: EVPN

    layer2:
      role: Primary
      subnets:
      - "10.200.0.0/24"

    evpn:
      vtep: cluster-vtep  # Reference to VTEP CR
      macVRF:
        vni: 1000
        routeTarget: "65000:1000"
      ipVRF:
        vni: 1001
        routeTarget: "65000:1001"
```

**Expected Behavior**:
- Layer 2 network using EVPN/VXLAN instead of Geneve
- MAC-VRF VNI: 1000 (Layer 2 EVPN)
- IP-VRF VNI: 1001 (Layer 3 EVPN routing)
- Advertised to external EVPN fabric via FRR/BGP
- Finance pods can communicate with external EVPN networks

**Use Case**: Integration with existing EVPN datacenter fabric.

---

### Example 4: Dual-Stack Layer3 Network

**Scenario**: IPv4 and IPv6 dual-stack network.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: dualstack-monitoring
spec:
  namespaceSelector:
    matchLabels:
      monitoring: "true"

  network:
    topology: Layer3
    layer3:
      role: Primary
      subnets:
      - cidr: "10.150.0.0/16"
        hostSubnet: 24
      - cidr: "fd00:150::/48"
        hostSubnet: 64
```

**Expected Behavior**:
- Each node gets both IPv4 (/24) and IPv6 (/64) subnets
- Node 1: `10.150.0.0/24`, `fd00:150:0::/64`
- Node 2: `10.150.1.0/24`, `fd00:150:0:1::/64`
- Pods get dual-stack IPs

**Use Case**: Future-proof monitoring infrastructure with IPv6 support.

---

### Example 5: Secondary Network for GPU Workloads

**Scenario**: High-performance secondary network for GPU communication.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: gpu-rdma-network
spec:
  namespaceSelector:
    matchLabels:
      accelerator: gpu

  network:
    topology: Layer3
    transport: NoOverlay  # No encapsulation overhead

    layer3:
      role: Secondary
      subnets:
      - cidr: "100.64.0.0/16"
        hostSubnet: 24

    noOverlay:
      outboundSNAT: Disabled  # Direct routing
      routing: Managed         # OVN-K manages routing
```

**Expected Behavior**:
- No encapsulation overhead (native routing)
- Pods require annotation: `k8s.v1.cni.cncf.io/networks: gpu-rdma-network`
- High performance for GPU-to-GPU communication
- BGP advertises routes to network fabric

**Use Case**: Machine learning workloads requiring low-latency GPU interconnect.

---

### Example 6: Localnet for External Integration

**Scenario**: Connect to physical network via VLAN.

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: external-vlan-network
spec:
  namespaceSelector:
    matchLabels:
      external-access: "true"

  network:
    topology: Localnet
    localnet:
      role: Secondary
      physicalNetworkName: "external-net"  # OVS bridge-mapping
      subnets:
      - "192.168.50.0/24"
      vlan:
        mode: Access
        access:
          id: 100  # VLAN 100
```

**Expected Behavior**:
- Connects to physical network via VLAN 100
- OVS bridge mapping: `external-net` → physical interface
- Pods get IPs from `192.168.50.0/24`
- Direct Layer 2 connectivity to external network

**Use Case**: Integration with legacy physical infrastructure.

---

## Namespace Selection

ClusterUserDefinedNetwork uses label selectors to target namespaces.

### Example: Multiple Namespaces

```yaml
# CUDN
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: shared-database-network
spec:
  namespaceSelector:
    matchLabels:
      database-tier: shared

  network:
    topology: Layer3
    layer3:
      role: Secondary
      subnets:
      - cidr: "10.99.0.0/16"
---
# Namespace 1
apiVersion: v1
kind: Namespace
metadata:
  name: mysql-cluster
  labels:
    database-tier: shared  # Matches CUDN selector
---
# Namespace 2
apiVersion: v1
kind: Namespace
metadata:
  name: postgres-cluster
  labels:
    database-tier: shared  # Matches CUDN selector
```

**Result**:
- Both `mysql-cluster` and `postgres-cluster` namespaces get the network
- Pods in both namespaces use annotation to attach:
  ```yaml
  annotations:
    k8s.v1.cni.cncf.io/networks: shared-database-network
  ```

---

## Validation Rules

### Topology and Configuration Matching

```yaml
# ✅ Valid: Layer3 topology with layer3 config
network:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: "10.1.0.0/16"

# ❌ Invalid: Layer3 topology without layer3 config
network:
  topology: Layer3
  layer2:  # Wrong config for topology
    role: Primary
# Error: spec.layer3 is required when topology is Layer3
```

### Transport and Topology Compatibility

```yaml
# ✅ Valid: EVPN with Layer3 Primary
network:
  topology: Layer3
  transport: EVPN
  layer3:
    role: Primary
    subnets:
    - cidr: "10.1.0.0/16"
  evpn:
    vtep: cluster-vtep
    ipVRF:
      vni: 100

# ❌ Invalid: EVPN with Secondary network
network:
  topology: Layer3
  transport: EVPN
  layer3:
    role: Secondary  # EVPN requires Primary
# Error: transport 'EVPN' is only supported for Layer2 or Layer3 primary networks
```

### EVPN VRF Requirements

```yaml
# ✅ Valid: Layer2 EVPN with macVRF
network:
  topology: Layer2
  transport: EVPN
  layer2:
    role: Primary
    subnets: ["10.1.0.0/24"]
  evpn:
    vtep: cluster-vtep
    macVRF:
      vni: 100

# ❌ Invalid: Layer2 EVPN without macVRF
network:
  topology: Layer2
  transport: EVPN
  layer2:
    role: Primary
    subnets: ["10.1.0.0/24"]
  evpn:
    vtep: cluster-vtep
    ipVRF:  # Layer2 requires macVRF, not ipVRF
      vni: 100
# Error: spec.evpn.macVRF field is required for Layer2 topology when transport is 'EVPN'
```

### Immutability

```yaml
# After creation, network spec CANNOT be changed
# ❌ Invalid: Attempt to modify network spec
kubectl edit cudn shared-network
# Change subnets: ["10.1.0.0/16"] to ["10.2.0.0/16"]
# Error: Network spec is immutable
```

**Workaround**: Delete and recreate ClusterUserDefinedNetwork.

---

## Troubleshooting

### Issue 1: Pods Not Attaching to CUDN

**Symptom**: Pods in matching namespace don't get CUDN network.

**Debug**:

```bash
# Check namespace labels
kubectl get namespace <namespace> --show-labels

# Check CUDN selector
kubectl get cudn <name> -o jsonpath='{.spec.namespaceSelector}'

# Check pod annotation (for Secondary networks)
kubectl get pod <pod> -n <namespace> -o jsonpath='{.metadata.annotations}'
```

**Fix**:
- For Primary networks: Verify namespace labels match `namespaceSelector`
- For Secondary networks: Add annotation to pod:
  ```yaml
  metadata:
    annotations:
      k8s.v1.cni.cncf.io/networks: <cudn-name>
  ```

---

### Issue 2: EVPN Configuration Error

**Symptom**: CUDN with EVPN fails validation.

**Error**:
```
Error: spec.evpn.macVRF field is required for Layer2 topology when transport is 'EVPN'
```

**Fix**: Add correct VRF configuration:

```yaml
# Layer2 EVPN requires macVRF
network:
  topology: Layer2
  transport: EVPN
  evpn:
    vtep: cluster-vtep
    macVRF:  # Required for Layer2
      vni: 100

# Layer3 EVPN requires ipVRF
network:
  topology: Layer3
  transport: EVPN
  evpn:
    vtep: cluster-vtep
    ipVRF:  # Required for Layer3
      vni: 200
```

---

### Issue 3: VNI Conflict

**Symptom**: CUDN creation fails with VNI error.

**Error**:
```
Error: VNI 100 already in use by another EVPN network
```

**Debug**:

```bash
# List all CUDNs with VNIs
kubectl get cudn -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.network.evpn.macVRF.vni}{"\t"}{.spec.network.evpn.ipVRF.vni}{"\n"}{end}'
```

**Fix**: Use unique VNI values cluster-wide.

---

### Issue 4: Cannot Modify Network Spec

**Symptom**: CUDN update rejected.

**Error**:
```
Error: Network spec is immutable
```

**Workaround**:

```bash
# Delete existing CUDN (disrupts existing pods!)
kubectl delete cudn <name>

# Create new CUDN with updated spec
kubectl apply -f updated-cudn.yaml
```

**Warning**: Deleting CUDN disrupts all pods using the network. Plan maintenance window.

---

### Issue 5: NoOverlay Routing Not Working

**Symptom**: NoOverlay network pods can't communicate.

**Debug**:

```bash
# Check BGP routes
kubectl exec -n metallb-system frr-<pod> -- vtysh -c "show bgp summary"

# Check pod IPs are advertised
kubectl exec -n metallb-system frr-<pod> -- vtysh -c "show bgp neighbor <peer> advertised-routes"
```

**Fix**:
- Verify `noOverlay.routing: Managed` is set
- Check RouteAdvertisements CR is configured
- Verify BGP session established

---

## Best Practices

### 1. Use Descriptive Namespace Labels

```yaml
# ✅ Good: Clear labeling
metadata:
  labels:
    network-tier: backend
    department: finance
    security-zone: dmz
```

**Why**: Makes CUDN namespace selection explicit and maintainable.

---

### 2. Reserve Infrastructure Subnets

```yaml
# ✅ Good: Reserve IPs for infrastructure
layer2:
  subnets: ["10.1.0.0/24"]
  infrastructureSubnets: ["10.1.0.0/28"]  # Reserve first 16 IPs
```

**Why**: Prevents pod IP conflicts with gateway/infrastructure IPs.

---

### 3. Use Unique VNIs Per Network

```yaml
# ✅ Good: Unique VNIs
evpn:
  macVRF:
    vni: 1000  # Unique
  ipVRF:
    vni: 1001  # Unique, different from macVRF
```

**Why**: VNI conflicts break EVPN routing.

---

### 4. Document CUDN Purpose

```yaml
# ✅ Good: Document network purpose
metadata:
  annotations:
    purpose: "Shared backend network for microservices"
    owner: "platform-team@example.com"
    evpn-fabric: "datacenter-1"
```

**Why**: Clarifies network intent for operators.

---

### 5. Plan for Immutability

```yaml
# ✅ Good: Plan network spec carefully before creation
# Network spec CANNOT be changed after creation
```

**Why**: Changing CUDN requires deletion and recreation, disrupting all pods.

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **CUDN creation** | ~2-3s | Network programming across nodes |
| **Namespace matching** | ~500ms | Label selector evaluation |
| **Pod attachment (Geneve)** | ~1s | OVN LSP creation + tunnel setup |
| **Pod attachment (EVPN)** | ~2s | OVN + FRR EVPN programming |
| **Max CUDNs per cluster** | ~100 | Practical limit (OVN scalability) |
| **Max namespaces per CUDN** | ~1000 | Label selector scalability |

---

## CUDN vs UDN

| Feature | ClusterUserDefinedNetwork | UserDefinedNetwork |
|---------|---------------------------|---------------------|
| **Scope** | Cluster-wide | Namespace-scoped |
| **Sharing** | Multiple namespaces | Single namespace |
| **Selection** | Label selector | N/A (created in namespace) |
| **Use case** | Shared networks (multi-tenant, infrastructure) | Isolated per-namespace networks |
| **Immutability** | Network spec immutable | Network spec immutable |

**When to Use CUDN**:
- Need to share network across multiple namespaces
- Multi-tenant scenarios with trust boundaries
- Cluster-wide infrastructure networks

**When to Use UDN**:
- Single-namespace isolation required
- No need for cross-namespace sharing

---

## Related Resources

- **UserDefinedNetwork**: [UserDefinedNetwork API](userdefinednetwork.md) - Namespace-scoped networks
- **VTEP**: [VTEP API](vtep.md) - EVPN tunnel endpoints
- **ClusterNetworkConnect**: [ClusterNetworkConnect API](clusternetworkconnect.md) - UDN interconnection
- **EVPN Enhancement**: [OKEP-5088 EVPN](../../okeps/okep-5088-evpn.md)
- **UDN Enhancement**: [OKEP-5193 User Defined Networks](../../okeps/okep-5193-user-defined-networks.md)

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial ClusterUserDefinedNetwork API reference (Phase 5, Week 21) |
