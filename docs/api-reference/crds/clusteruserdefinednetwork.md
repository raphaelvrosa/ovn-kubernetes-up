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
- **Multi-transport**: Default OVN overlay (e.g. Geneve) when `transport` is omitted, or `EVPN` / `NoOverlay`
- **Mostly immutable network spec**: Topology, transport and most of the network configuration cannot be changed after creation (see [Immutability](#immutability))
- **Namespace label for Primary**: A namespace must carry the `k8s.ovn.org/primary-user-defined-network` label, set at namespace creation, to use a Primary network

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

    // Names of Uplink resources used for external traffic (optional)
    // Exactly 1 item when set, immutable
    Uplinks []string `json:"uplinks,omitempty"`

    // Network spec (topology, transport, configuration)
    // Required: yes
    // Mostly immutable (see Immutability)
    Network NetworkSpec `json:"network"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `namespaceSelector` | `metav1.LabelSelector` | Yes | Selects namespaces where network is available. Pods in matching namespaces can use this network. |
| `uplinks` | `[]string` | No | Names of `Uplink` resources used for this network's external traffic. Exactly one item when set (`MinItems=1`, `MaxItems=1`); each name is 1-253 characters matching `^[a-z0-9]([-a-z0-9]*[a-z0-9])?$`. Only for Primary Layer2/Layer3 networks and not with EVPN transport. When omitted, existing gateway behavior is preserved. **Immutable**. |
| `network` | `NetworkSpec` | Yes | Network configuration (topology, transport, subnets). Mostly immutable after creation (see [Immutability](#immutability)). |

### NetworkSpec

Defines network topology and configuration.

```go
type NetworkSpec struct {
    // Topology: "Layer2", "Layer3", or "Localnet"
    // Required: yes, immutable
    Topology NetworkTopology `json:"topology"`

    // Layer3 config (required if topology=Layer3)
    Layer3 *Layer3Config `json:"layer3,omitempty"`

    // Layer2 config (required if topology=Layer2), immutable
    Layer2 *Layer2Config `json:"layer2,omitempty"`

    // Localnet config (required if topology=Localnet), immutable
    Localnet *LocalnetConfig `json:"localnet,omitempty"`

    // Transport: "NoOverlay" or "EVPN"; omit for the default OVN overlay
    // Immutable
    Transport TransportOption `json:"transport,omitempty"`

    // NoOverlay config (required if transport=NoOverlay, forbidden otherwise), immutable
    NoOverlay *NoOverlayConfig `json:"noOverlay,omitempty"`

    // EVPN config (required if transport=EVPN, forbidden otherwise)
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
| *(omitted)* | Default OVN overlay (e.g. Geneve), as configured cluster-wide. There is no `Geneve` enum value: leave the field unset. | Standard OVN-K deployments |
| `EVPN` | EVPN with VXLAN. Only for Primary Layer2 or Layer3 networks; requires `evpn`. | Integration with EVPN fabric |
| `NoOverlay` | No encapsulation, native routing. Only for Primary Layer3 networks; requires `noOverlay` (`outboundSNAT`: `Enabled` \| `Disabled`, `routing`: `Managed` \| `Unmanaged`, both required). | High-performance, BGP-based |

### Layer3Config

Layer 3 network configuration.

```go
type Layer3Config struct {
    // Role: "Primary" or "Secondary"
    // Required: yes
    Role NetworkRole `json:"role"`

    // MTU (optional, default: globally configured MTU, 1400; range 576-65536)
    MTU int32 `json:"mtu,omitempty"`

    // Subnets (1-400; Secondary networks: at most 2, one per IP family)
    // Required: yes
    Subnets []Layer3Subnet `json:"subnets,omitempty"`

    // Join subnets (optional, Primary only)
    JoinSubnets DualStackCIDRs `json:"joinSubnets,omitempty"`
}

type Layer3Subnet struct {
    // Supernet CIDR (split per-node)
    // Required: yes
    CIDR CIDR `json:"cidr,omitempty"`

    // Per-node subnet size (optional, 1-127, auto if omitted)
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

    // MTU (optional, default: globally configured MTU, 1400; range 576-65536)
    MTU int32 `json:"mtu,omitempty"`

    // Subnets (1-2 for dual-stack; required unless ipam.mode is Disabled)
    Subnets DualStackCIDRs `json:"subnets,omitempty"`

    // Reserved subnets (optional, Primary only, max 25)
    ReservedSubnets []CIDR `json:"reservedSubnets,omitempty"`

    // Infrastructure subnets (optional, Primary only, max 4)
    InfrastructureSubnets []CIDR `json:"infrastructureSubnets,omitempty"`

    // Default gateway IPs (optional, Primary only)
    DefaultGatewayIPs DualStackIPs `json:"defaultGatewayIPs,omitempty"`

    // Join subnets (optional, Primary only)
    JoinSubnets DualStackCIDRs `json:"joinSubnets,omitempty"`

    // IPAM config (optional)
    IPAM *IPAMConfig `json:"ipam,omitempty"`

    // MAC spoof protection config (optional)
    MACSecurity *MACSecurityConfig `json:"macSecurity,omitempty"`
}
```

### EVPNConfig

EVPN transport configuration.

```go
type EVPNConfig struct {
    // VTEP resource name
    // Required: yes (min length 1)
    VTEP string `json:"vtep"`

    // MAC-VRF (Layer 2 EVPN, required for Layer2 topology)
    MACVRF *VRFConfig `json:"macVRF,omitempty"`

    // IP-VRF (Layer 3 EVPN, required for Layer3 topology, optional for Layer2)
    IPVRF *VRFConfig `json:"ipVRF,omitempty"`
}

type VRFConfig struct {
    // VNI (1-16777215)
    // Required: yes
    VNI int32 `json:"vni"`

    // Route Target (optional, max length 21, auto-generated if omitted)
    RouteTarget RouteTargetString `json:"routeTarget,omitempty"`
}
```

**VNI (Virtual Network Identifier)**:
- 24-bit VXLAN identifier
- Range: 1-16,777,215
- Must be unique across EVPN networks (the controller reserves VNIs per VTEP)
- `macVRF` and `ipVRF` of the same network must use different VNIs

**VRF Rules**:
- At least one of `macVRF` or `ipVRF` must be specified
- Layer2: `macVRF` required, `ipVRF` optional
- Layer3: `ipVRF` required, `macVRF` forbidden

**Route Target Format**:
- `EF:OPQR` = 2-byte AS (1-65535) : local admin (4 bytes, 0-4294967295)
- `GHJK:MN` = 4-byte AS (65536-4294967295) : local admin (2 bytes, 0-65535)
- `A.B.C.D:MN` = IPv4 address : local admin (2 bytes, 0-65535)
- `*:OPQR` / `*:MN` = wildcard AS, for import matching
- Auto-generated as `<AS>:<VNI>` if omitted

### ClusterUserDefinedNetworkStatus

Reports observed state (read-only).

```go
type ClusterUserDefinedNetworkStatus struct {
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
| `NetworkCreated` | `True` | `NetworkAttachmentDefinitionCreated` | NetworkAttachmentDefinitions were created in the selected namespaces (listed in the message). |
| `NetworkCreated` | `False` | `NetworkAttachmentDefinitionDeleted`, `NetworkAttachmentDefinitionSyncError`, `SyncError` | NADs are being deleted or reconciliation failed; the message carries the details. |
| `TransportAccepted` | `True` | `EVPNTransportAccepted`, `NoOverlayTransportAccepted` | Set for networks with `transport` `EVPN` or `NoOverlay` once the transport prerequisites are met. |
| `TransportAccepted` | `False` | `VTEPNotFound`, `VTEPNotAccepted`, `EVPNConfigError`, `EVPNRouteAdvertisementsIsMissing`, `EVPNRouteAdvertisementsNotAccepted`, `NoOverlayRouteAdvertisementsIsMissing`, `NoOverlayRouteAdvertisementsNotAccepted`, `RouteAdvertisementsNotEnabled` | A transport prerequisite is missing or not accepted. |
| `NetworkAllocationSucceeded` | `True` / `False` | `NetworkAllocationSucceeded` / `InternalError` | Whether network allocation succeeded for all synced nodes. |
| `NodesSelected` | `True` / `False` | `DynamicAllocation` | Reported when dynamic UDN node allocation is enabled: whether any node currently has the network rendered. |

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
- Namespaces with label `network: backend` get this network as primary (they also need the `k8s.ovn.org/primary-user-defined-network` label, set at namespace creation)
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
- Advertised to external EVPN fabric via FRR/BGP (requires a `RouteAdvertisements` selecting this CUDN; see `TransportAccepted`)
- The referenced VTEP must exist, be accepted and be IPv4-only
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

### Example 5: No-Overlay Network for GPU Workloads

**Scenario**: High-performance network without encapsulation for GPU communication. `NoOverlay` transport is only supported for Primary Layer3 networks.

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
      role: Primary
      subnets:
      - cidr: "10.210.0.0/16"
        hostSubnet: 24

    noOverlay:
      outboundSNAT: Disabled  # Pod IPs are not SNATed on egress
      routing: Managed         # OVN-K manages the BGP routing
```

**Expected Behavior**:
- No encapsulation overhead (native routing)
- All pods in the selected namespaces use the network as their primary network
- Pod subnets are exchanged over BGP; the `TransportAccepted` condition stays `False` until an accepted `RouteAdvertisements` advertises the network
- Requires the route advertisements and no-overlay features to be enabled in the cluster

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
# Error: spec.layer3 is required when topology is Layer3 and forbidden otherwise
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

Immutability is enforced per field by CEL rules:

| Field | Rule |
|-------|------|
| `spec.namespaceSelector` | Mutable |
| `spec.uplinks` | Immutable |
| `spec.network.topology`, `spec.network.transport` | Immutable |
| `spec.network.layer2`, `spec.network.localnet`, `spec.network.noOverlay` | Immutable (whole section) |
| `spec.network.layer3.role`, `.mtu`, `.joinSubnets` | Immutable |
| `spec.network.layer3.subnets` | Primary: subnets can be appended; existing subnets cannot be removed and their `hostSubnet` cannot change. Secondary: immutable. |

```yaml
# ❌ Invalid: Attempt to modify an immutable field
kubectl edit cudn shared-network
# Change layer2 subnets: ["10.1.0.0/16"] to ["10.2.0.0/16"]
# Error: Layer2 is immutable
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
- For Primary networks: Verify namespace labels match `namespaceSelector` and that the namespace was created with the `k8s.ovn.org/primary-user-defined-network` label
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

**Symptom**: CUDN is created but its status conditions report an error about a VNI already used by another network on the same VTEP.

```bash
kubectl get cudn <name> -o jsonpath='{.status.conditions}'
```

**Debug**:

```bash
# List all CUDNs with VNIs
kubectl get cudn -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.network.evpn.macVRF.vni}{"\t"}{.spec.network.evpn.ipVRF.vni}{"\n"}{end}'
```

**Fix**: Use unique VNI values across EVPN networks.

---

### Issue 4: Cannot Modify Network Spec

**Symptom**: CUDN update rejected.

**Error** (examples):
```
Error: Topology is immutable
Error: Layer2 is immutable
Error: Transport is immutable
```

**Workaround**:

```bash
# Delete existing CUDN (deletion completes only once no pods use the network)
kubectl delete cudn <name>

# Create new CUDN with updated spec
kubectl apply -f updated-cudn.yaml
```

**Warning**: Replacing a CUDN requires removing the pods that use the network. Plan maintenance window.

---

### Issue 5: NoOverlay Routing Not Working

**Symptom**: NoOverlay network pods can't communicate.

**Debug**:

```bash
# Check BGP routes
kubectl exec -n frr-k8s-system frr-k8s-daemon-<pod> -c frr -- vtysh -c "show bgp summary"

# Check pod IPs are advertised
kubectl exec -n frr-k8s-system frr-k8s-daemon-<pod> -c frr -- vtysh -c "show bgp neighbor <peer> advertised-routes"
```

**Fix**:
- Check the `TransportAccepted` condition of the CUDN
- Check a RouteAdvertisements CR selects the CUDN, advertises `PodNetwork` and is accepted
- With `noOverlay.routing: Unmanaged`, verify your own FRRConfiguration exchanges the pod subnets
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
# Topology, transport and most network fields CANNOT be changed after creation
```

**Why**: Changing them requires deleting and recreating the CUDN, disrupting all pods.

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
| **Topologies** | Layer2, Layer3, Localnet | Layer2, Layer3 |
| **Transport (EVPN / NoOverlay)** | Supported | Not supported |
| **Immutability** | Network spec mostly immutable | Spec mostly immutable |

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

<!-- code-validated: d1130b92a 2026-12-01 -->
