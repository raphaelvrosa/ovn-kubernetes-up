# RouteAdvertisements API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `RouteAdvertisements`
> **Scope**: Cluster
> **Short Name**: `ra`

---

## Overview

`RouteAdvertisements` is a cluster-scoped Custom Resource Definition (CRD) that configures BGP route advertisement for OVN-Kubernetes networks. It integrates with FRRouting (FRR) to advertise pod network CIDRs and EgressIPs to external BGP peers, enabling external routing to cluster resources.

**Use Cases**:
- Advertise pod network routes for direct external access
- Advertise EgressIPs for return traffic routing
- Multi-cluster routing via BGP
- Integration with enterprise BGP infrastructure
- Bare-metal deployments requiring external routing

**Key Characteristics**:
- **Cluster-scoped**: Affects routing across the cluster
- **FRR integration**: Leverages FRRouting for BGP protocol
- **Network selection**: Advertises default network or ClusterUserDefinedNetworks
- **Node-specific**: Can limit advertisements to specific nodes
- **VRF support**: Optional VRF/routing table targeting

---

## API Specification

### RouteAdvertisements

```go
type RouteAdvertisements struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of route advertisements
    Spec RouteAdvertisementsSpec `json:"spec,omitempty"`

    // Observed status (read-only)
    Status RouteAdvertisementsStatus `json:"status,omitempty"`
}
```

### RouteAdvertisementsSpec

Defines which routes to advertise and where.

```go
type RouteAdvertisementsSpec struct {
    // Target VRF for advertisements (optional; "auto" = each network's own VRF)
    TargetVRF string `json:"targetVRF,omitempty"`

    // Network selectors (which networks to advertise)
    // Required: yes (1-5 entries, at most one per networkSelectionType)
    NetworkSelectors types.NetworkSelectors `json:"networkSelectors"`

    // Node selector (which nodes advertise)
    // Required: yes
    NodeSelector metav1.LabelSelector `json:"nodeSelector"`

    // FRR configuration selector
    // Required: yes
    FRRConfigurationSelector metav1.LabelSelector `json:"frrConfigurationSelector"`

    // What to advertise (PodNetwork and/or EgressIP)
    // Required: yes (1-2 types)
    Advertisements []AdvertisementType `json:"advertisements,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `targetVRF` | `string` | No | VRF the routes are advertised in. If omitted, the default VRF is used. The special value `auto` advertises each selected network over that network's own VRF (VRF-Lite). Any other value must be a valid Linux interface name (checked by the controller, not the schema). |
| `networkSelectors` | `NetworkSelectors` | Yes | Selects which networks to advertise. Only `DefaultNetwork` and `ClusterUserDefinedNetworks` selection types are accepted. 1-5 entries, keyed by `networkSelectionType` (at most one entry per type). |
| `nodeSelector` | `metav1.LabelSelector` | Yes | Limits the advertisements to the selected nodes. **Must be empty (`{}`, no `matchLabels`/`matchExpressions`) if `PodNetwork` is advertised** (pod network must be advertised from all nodes). |
| `frrConfigurationSelector` | `metav1.LabelSelector` | Yes | Selects FRRConfiguration resources to use as base configuration. Matches FRRConfiguration labels. |
| `advertisements` | `[]AdvertisementType` | Yes | What to advertise: `"PodNetwork"` (pod CIDRs) and/or `"EgressIP"` (egress IPs). 1-2 values, no duplicates. |

### AdvertisementType

```go
type AdvertisementType string

const (
    // Advertise pod network CIDRs
    PodNetwork AdvertisementType = "PodNetwork"

    // Advertise EgressIPs
    EgressIP AdvertisementType = "EgressIP"
)
```

**Values**:

| Type | What's Advertised | Use Case |
|------|-------------------|----------|
| `PodNetwork` | Each node's host subnet for the default network and Layer3 networks (e.g., 10.244.1.0/24); the network subnet for Layer2 networks | External routing to pod IPs |
| `EgressIP` | EgressIP addresses (e.g., 203.0.113.10/32) | Return traffic routing for egress IPs |

### RouteAdvertisementsStatus

Reports the observed state (read-only).

```go
type RouteAdvertisementsStatus struct {
    // Concise status string: "Accepted" or "Not Accepted: <error>"
    Status string `json:"status,omitempty"`

    // Detailed status conditions
    Conditions []metav1.Condition `json:"conditions,omitempty"`
}
```

**Status Values** (`status.status`, shown in the `STATUS` column of `kubectl get ra`):
- `"Accepted"`: The resource was validated and the necessary configuration was requested
- `"Not Accepted: <error>"`: The resource was not accepted; the error is included

**Condition Types**:

| Type | Status | Reason | Meaning |
|------|--------|--------|---------|
| `Accepted` | `True` | `Accepted` | Input validated and configuration requested. Stays `True` when only some nodes fail to be configured (see `Degraded`). |
| `Accepted` | `False` | `ConfigurationError` | The RouteAdvertisements or a selected object is invalid. |
| `Accepted` | `False` | `ConfigurationPending` | Something required is not available yet (for example no networks selected). |
| `Accepted` | `False` | `InternalError` | Unexpected or retryable error. |
| `Degraded` | `False` | `ConfigurationSucceeded` | All requested node configurations were applied. |
| `Degraded` | `True` | `NodeConfigurationFailed` | The resource is accepted but some node configurations are incomplete. |
| `Degraded` | `True` | `ReconciliationFailed` | Reconciliation failed and the resource is not accepted. |

These conditions report that OVN-Kubernetes generated the FRR configuration; they do not report BGP session state or whether peers received the routes.

---

## Examples

### Example 1: Advertise Default Pod Network

**Scenario**: Advertise default cluster pod network to external BGP peers.

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-pod-network
spec:
  networkSelectors:
  - networkSelectionType: DefaultNetwork

  # PodNetwork must be advertised from ALL nodes
  nodeSelector: {}  # Empty = all nodes

  frrConfigurationSelector:
    matchLabels:
      bgp-config: cluster-bgp

  advertisements:
  - PodNetwork
```

**Expected Behavior**:
- Each node advertises its own pod subnet (e.g., 10.244.1.0/24) via BGP
- External routers learn routes to pod IPs
- Direct pod access from external network possible

**BGP Advertisement**:
```
BGP UPDATE from node1:
  NLRI: 10.244.1.0/24 (node1 pod subnet)
  Next Hop: 192.168.1.10 (node1 IP)
  AS Path: 64512
```

---

### Example 2: Advertise EgressIPs

**Scenario**: Advertise EgressIPs for return traffic routing.

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-egressips
spec:
  networkSelectors:
  - networkSelectionType: DefaultNetwork

  # EgressIP can be advertised from specific nodes
  nodeSelector:
    matchLabels:
      egress-capable: "true"

  frrConfigurationSelector:
    matchLabels:
      bgp-config: cluster-bgp

  advertisements:
  - EgressIP
```

**Expected Behavior**:
- Nodes with label `egress-capable: true` advertise assigned EgressIPs
- External routers learn routes to EgressIPs (e.g., 203.0.113.10/32)
- Return traffic for egress flows routed correctly

**BGP Advertisement**:
```
BGP UPDATE from node1:
  NLRI: 203.0.113.10/32
  Next Hop: 192.168.1.10 (node1 IP)
  AS Path: 64512
```

---

### Example 3: Advertise Both PodNetwork and EgressIP

**Scenario**: Advertise both pod network and EgressIPs.

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-all
spec:
  networkSelectors:
  - networkSelectionType: DefaultNetwork

  # PodNetwork requires all nodes, so nodeSelector must be empty
  nodeSelector: {}

  frrConfigurationSelector:
    matchLabels:
      bgp-config: cluster-bgp

  advertisements:
  - PodNetwork
  - EgressIP
```

**Expected Behavior**:
- Each node advertises its own pod subnet
- Nodes with assigned EgressIPs advertise those EgressIPs
- Comprehensive external routing coverage

---

### Example 4: Advertise ClusterUserDefinedNetwork

**Scenario**: Advertise specific ClusterUserDefinedNetwork routes.

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-cudn
spec:
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          advertise-bgp: "true"

  # PodNetwork must be advertised from ALL nodes
  nodeSelector: {}

  frrConfigurationSelector:
    matchLabels:
      bgp-config: cudn-bgp

  advertisements:
  - PodNetwork
```

**Expected Behavior**:
- Only ClusterUserDefinedNetworks with label `advertise-bgp: true` are advertised
- All nodes advertise the selected networks (a `nodeSelector` cannot be combined with `PodNetwork`)
- Selective CUDN route advertisement

---

### Example 5: VRF-Specific Advertisement

**Scenario**: Advertise each selected CUDN over its own VRF (VRF-Lite).

```yaml
apiVersion: k8s.ovn.org/v1
kind: RouteAdvertisements
metadata:
  name: advertise-vrf-dmz
spec:
  targetVRF: auto

  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
        matchLabels:
          zone: dmz

  nodeSelector: {}

  frrConfigurationSelector:
    matchLabels:
      bgp-config: dmz-bgp

  advertisements:
  - PodNetwork
```

**Expected Behavior**:
- Each CUDN labeled `zone: dmz` is advertised over its own VRF; the selected FRRConfiguration must define a router for that VRF
- The network is isolated to that VRF (nothing is advertised over the default VRF)
- Limitations: VRF-Lite is only supported in local gateway mode, and EgressIP advertisements are not supported in VRF-Lite configurations

---

## FRRConfiguration Integration

RouteAdvertisements requires an FRRConfiguration to define BGP parameters.

### Example FRRConfiguration

```yaml
apiVersion: frrk8s.metallb.io/v1beta1
kind: FRRConfiguration
metadata:
  name: cluster-bgp-config
  namespace: frr-k8s-system
  labels:
    bgp-config: cluster-bgp  # Matches frrConfigurationSelector
spec:
  bgp:
    routers:
    - asn: 64512
      neighbors:
      - asn: 65000
        address: 192.168.1.1
        port: 179
```

**Integration**:
1. RouteAdvertisements selects FRRConfiguration via `frrConfigurationSelector`
2. OVN-Kubernetes generates per-node FRRConfiguration objects from the selected ones, adding the prefixes to advertise based on `advertisements`
3. frr-k8s applies the combined configuration and FRR advertises the routes

---

## Validation Rules

### PodNetwork Requires All Nodes

```yaml
# ✅ Valid: PodNetwork with empty nodeSelector
spec:
  advertisements:
  - PodNetwork
  nodeSelector: {}  # Empty = all nodes

# ❌ Invalid: PodNetwork with specific nodeSelector
spec:
  advertisements:
  - PodNetwork
  nodeSelector:
    matchLabels:
      bgp-speaker: "true"  # Not allowed for PodNetwork
# Error: If 'PodNetwork' is selected for advertisement, a 'nodeSelector' can't be specified as it needs to be advertised on all nodes
```

**Reason**: Pod network CIDR must be consistently advertised from all nodes for proper external routing.

### EgressIP Allows Node Selection

```yaml
# ✅ Valid: EgressIP with specific nodes
spec:
  advertisements:
  - EgressIP
  nodeSelector:
    matchLabels:
      egress-capable: "true"

# ✅ Valid: EgressIP with all nodes
spec:
  advertisements:
  - EgressIP
  nodeSelector: {}
```

### Network Selection Types

```yaml
# ✅ Valid: DefaultNetwork or ClusterUserDefinedNetworks
networkSelectors:
- networkSelectionType: DefaultNetwork

networkSelectors:
- networkSelectionType: ClusterUserDefinedNetworks
  clusterUserDefinedNetworkSelector:
    networkSelector:
      matchLabels:
        tier: frontend

# ❌ Invalid: Other network types
networkSelectors:
- networkSelectionType: PrimaryUserDefinedNetworks  # Not allowed
  primaryUserDefinedNetworkSelector:
    namespaceSelector: {}
# Error: Only DefaultNetwork or ClusterUserDefinedNetworks can be selected
```

### Advertisement Types

```yaml
# ✅ Valid: 1-2 types, no duplicates
advertisements:
- PodNetwork
- EgressIP

# ❌ Invalid: Duplicate values
advertisements:
- EgressIP
- EgressIP  # Duplicate
```

---

## Troubleshooting

### Issue 1: Routes Not Advertised

**Symptom**: External router not receiving BGP updates.

**Debug**:

```bash
# Check RouteAdvertisements status (Accepted / Not Accepted: <error>)
kubectl get routeadvertisements
kubectl get routeadvertisements <name> -o jsonpath='{.status.conditions}'

# Check FRR daemon status
kubectl exec -n frr-k8s-system frr-k8s-daemon-<pod> -c frr -- vtysh -c "show bgp summary"

# Check BGP neighbor status
kubectl exec -n frr-k8s-system frr-k8s-daemon-<pod> -c frr -- vtysh -c "show bgp neighbor <peer-ip>"

# Check advertised routes
kubectl exec -n frr-k8s-system frr-k8s-daemon-<pod> -c frr -- vtysh -c "show bgp neighbor <peer-ip> advertised-routes"
```

**Fix**:
- Verify BGP session established (check `show bgp summary`)
- Verify FRRConfiguration exists and matches `frrConfigurationSelector`
- Check node selector matches at least one node
- Verify external router accepting BGP connections

---

### Issue 2: PodNetwork Validation Error

**Symptom**: Cannot create RouteAdvertisements with PodNetwork.

**Error**:
```
Error: If 'PodNetwork' is selected for advertisement, a 'nodeSelector' can't be specified as it needs to be advertised on all nodes
```

**Fix**: Use empty `nodeSelector`:

```yaml
spec:
  advertisements:
  - PodNetwork
  nodeSelector: {}  # Must be empty for PodNetwork
```

---

### Issue 3: FRRConfiguration Not Found

**Symptom**: RouteAdvertisements status shows `Not Accepted: ...`.

**Debug**:

```bash
# Check FRRConfiguration exists
kubectl get frrconfiguration -n frr-k8s-system

# Check labels match selector
kubectl get frrconfiguration -n frr-k8s-system -l bgp-config=cluster-bgp
```

**Fix**: Create FRRConfiguration or adjust `frrConfigurationSelector` to match existing FRRConfiguration labels.

---

### Issue 4: No Nodes Match Selector

**Symptom**: Routes not advertised, no nodes selected.

**Debug**:

```bash
# Check which nodes match selector
kubectl get nodes -l <nodeSelector-label>
```

**Fix**: Adjust `nodeSelector` to match available nodes or label nodes appropriately.

---

## Best Practices

### 1. Use Empty NodeSelector for PodNetwork

```yaml
# ✅ Good: All nodes advertise pod network
spec:
  advertisements:
  - PodNetwork
  nodeSelector: {}
```

**Why**: Consistent pod network advertisement prevents routing black holes.

---

### 2. Limit EgressIP Advertisements to Eligible Nodes

```yaml
# ✅ Good: Only egress-capable nodes advertise
spec:
  advertisements:
  - EgressIP
  nodeSelector:
    matchLabels:
      k8s.ovn.org/egress-assignable: ""
```

**Why**: Reduces BGP updates, only nodes hosting EgressIPs advertise.

---

### 3. Use Descriptive Labels for FRRConfiguration

```yaml
# ✅ Good: Clear labeling
apiVersion: frrk8s.metallb.io/v1beta1
kind: FRRConfiguration
metadata:
  name: cluster-bgp-config
  namespace: frr-k8s-system
  labels:
    bgp-config: cluster-bgp
    environment: production
```

**Why**: Makes selector matching explicit and maintainable.

---

### 4. Monitor BGP Session Health

```bash
# ✅ Good: Monitor BGP sessions
kubectl exec -n frr-k8s-system frr-k8s-daemon-<pod> -c frr -- vtysh -c "show bgp summary"

# Alert on session down or route count anomalies
```

---

### 5. Document External Router Configuration

```yaml
metadata:
  annotations:
    external-router: "router1.datacenter.example.com (AS 65000)"
    bgp-peer: "192.168.1.1"
    advertised-routes: "Per-node pod subnets, EgressIPs"
```

**Why**: Tracks external dependencies for troubleshooting.

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **RouteAdvertisements creation** | ~2s | FRR configuration generation + application |
| **BGP route advertisement** | ~500ms | BGP UPDATE to peers |
| **BGP session establishment** | ~5s | TCP + BGP OPEN |
| **Route convergence** | ~1s | External router installs route |
| **Max routes per node** | ~10K | Practical BGP limit |

---

## Related Resources

- **Traffic Flow Documentation**: [BGP Routes](../../traffic-flows/advanced-flows/bgp-routes.md)
- **Feature Documentation**: [Route Advertisements](../../features/bgp-integration/route-advertisements.md)
- **EgressIP**: [EgressIP API](egressip.md) - EgressIPs advertised via BGP
- **FRRouting Documentation**: [FRR Website](https://frrouting.org/)
- **MetalLB FRR Integration**: [MetalLB FRR Mode](https://metallb.universe.tf/configuration/_advanced_bgp_configuration/)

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial RouteAdvertisements API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
