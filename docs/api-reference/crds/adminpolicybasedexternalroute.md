# AdminPolicyBasedExternalRoute API Reference

> **API Version**: `k8s.ovn.org/v1`
> **Kind**: `AdminPolicyBasedExternalRoute`
> **Scope**: Cluster
> **Short Name**: `apbexternalroute`

---

## Overview

`AdminPolicyBasedExternalRoute` is a cluster-scoped Custom Resource Definition (CRD) that allows cluster administrators to configure external gateway IPs for egress traffic from selected namespaces. Egress traffic from pods in these namespaces is routed through specified external gateway interfaces instead of the default node gateway.

**Use Cases**:
- Route namespace traffic through dedicated network appliances (firewalls, proxies)
- Multi-homed networking with different egress paths per namespace
- Integration with external routing infrastructure
- Bare-metal deployments requiring custom egress routing
- Compliance requirements for traffic inspection/filtering

**Key Characteristics**:
- **Cluster-scoped**: Affects routing across namespaces
- **Namespace selector**: Targets specific namespaces by labels
- **Static hops**: Fixed IP addresses as gateways
- **Dynamic hops**: Pod-based gateways (e.g., router pods)
- **BFD support**: Bidirectional Forwarding Detection for gateway health
- **High availability**: Multiple gateways for failover

---

## API Specification

### AdminPolicyBasedExternalRoute

```go
type AdminPolicyBasedExternalRoute struct {
    metav1.TypeMeta   `json:",inline"`
    metav1.ObjectMeta `json:"metadata,omitempty"`

    // Specification of external routing policy
    // Required: yes
    Spec AdminPolicyBasedExternalRouteSpec `json:"spec"`

    // Observed status (read-only)
    Status AdminPolicyBasedRouteStatus `json:"status,omitempty"`
}
```

### AdminPolicyBasedExternalRouteSpec

Defines which namespaces and which gateways.

```go
type AdminPolicyBasedExternalRouteSpec struct {
    // Namespace selector
    // Required: yes
    From ExternalNetworkSource `json:"from"`

    // Gateway hops (static and/or dynamic)
    // Required: yes (at least one hop)
    NextHops ExternalNextHops `json:"nextHops"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `from` | `ExternalNetworkSource` | Yes | Selects which namespaces to apply external routing. Uses label selector. |
| `nextHops` | `ExternalNextHops` | Yes | Defines external gateways. Must have at least one static or dynamic hop. |

### ExternalNetworkSource

Selects target namespaces.

```go
type ExternalNetworkSource struct {
    // Namespace label selector
    // Required: yes
    NamespaceSelector metav1.LabelSelector `json:"namespaceSelector"`
}
```

### ExternalNextHops

Defines gateway options.

```go
type ExternalNextHops struct {
    // Static gateway IPs (optional, max 1000 items)
    StaticHops []*StaticHop `json:"static,omitempty"`

    // Dynamic gateway pods (optional)
    DynamicHops []*DynamicHop `json:"dynamic,omitempty"`
}
```

**Validation**: `nextHops` must set at least one of `static` or `dynamic` (`MinProperties=1`). `static` accepts at most 1000 entries; this is an API bound, not a guarantee of dataplane capacity.

### StaticHop

Fixed IP address as gateway.

```go
type StaticHop struct {
    // Gateway IP address (IPv4 or IPv6)
    // Required: yes (max length 45, must be a valid IP)
    IP string `json:"ip"`

    // Enable BFD health checking (default: false)
    BFDEnabled bool `json:"bfdEnabled,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `ip` | `string` | Yes | External gateway IP address. Can be IPv4 (e.g., `192.168.1.1`) or IPv6 (e.g., `fd00::1`). Max length 45; malformed values are rejected at admission (`must be a valid IP address`). |
| `bfdEnabled` | `bool` | No | Enable Bidirectional Forwarding Detection for gateway health monitoring. Default: `false`. |

### DynamicHop

Pod-based gateway (e.g., router pod).

```go
type DynamicHop struct {
    // Pod label selector
    // Required: yes
    PodSelector metav1.LabelSelector `json:"podSelector"`

    // Namespace label selector
    // Required: yes
    NamespaceSelector metav1.LabelSelector `json:"namespaceSelector"`

    // Multus network attachment name (optional, default: "")
    NetworkAttachmentName string `json:"networkAttachmentName,omitempty"`

    // Enable BFD health checking (default: false)
    BFDEnabled bool `json:"bfdEnabled,omitempty"`
}
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `podSelector` | `metav1.LabelSelector` | Yes | Selects gateway pods by labels. |
| `namespaceSelector` | `metav1.LabelSelector` | Yes | Selects namespaces containing gateway pods. |
| `networkAttachmentName` | `string` | No | Multus network name used to look up the gateway IP in the pod's `k8s.v1.cni.cncf.io/network-status` annotation. Default: `""`; when empty, the pod must use `hostNetwork: true` and its node IP is used as the gateway. |
| `bfdEnabled` | `bool` | No | Enable BFD health checking. Default: `false`. |

### AdminPolicyBasedRouteStatus

Reports observed state (read-only).

```go
type AdminPolicyBasedRouteStatus struct {
    // Last transition time
    LastTransitionTime metav1.Time `json:"lastTransitionTime,omitempty"`

    // Human-readable status messages
    Messages []string `json:"messages,omitempty"`

    // Overall status: "Success" or "Fail"
    Status StatusType `json:"status,omitempty"`
}
```

**Status Values**:
- `Success`: Policy applied successfully in every zone
- `Fail`: Policy application failed in at least one zone

`messages` holds one entry per zone, for example `<zone>: configured external gateway IPs: 192.168.100.1` or `<zone>: <zone> failed to apply policy: <error>`. `status` is aggregated from these messages by the cluster manager and stays empty until every zone has reported.

---

## Examples

### Example 1: Static Gateway for DMZ Namespace

**Scenario**: Route all traffic from `dmz` namespace through external firewall.

```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: dmz-external-routing
spec:
  from:
    namespaceSelector:
      matchLabels:
        zone: dmz

  nextHops:
    static:
    - ip: 192.168.100.1  # External firewall IP
```

**Expected Behavior**:
- All pods in namespaces with label `zone: dmz` route egress traffic to 192.168.100.1
- External firewall handles all DMZ egress traffic

**Verification**:
```bash
# Check the policy status
kubectl get apbexternalroute dmz-external-routing
# STATUS should be Success

# Test connectivity (routes are programmed in OVN, not inside the pod)
kubectl exec -n dmz pod1 -- ping 8.8.8.8
# Traffic goes through 192.168.100.1
```

---

### Example 2: Multiple Static Gateways for HA

**Scenario**: Use multiple gateways for high availability.

```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: prod-ha-routing
spec:
  from:
    namespaceSelector:
      matchLabels:
        env: production

  nextHops:
    static:
    - ip: 192.168.100.1  # Primary gateway
      bfdEnabled: true    # Health check
    - ip: 192.168.100.2  # Secondary gateway
      bfdEnabled: true
    - ip: 192.168.100.3  # Tertiary gateway
      bfdEnabled: true
```

**Expected Behavior**:
- Three external gateways configured
- BFD monitors gateway health
- ECMP routing across gateways
- Automatic failover if gateway fails

**BFD Health Check**:
- OVN sends BFD packets to each gateway
- If gateway doesn't respond (timeout: typically 3x interval), mark as down
- Traffic redirected to healthy gateways

---

### Example 3: Dynamic Gateway with Router Pods

**Scenario**: Use router pods as dynamic gateways.

```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: tenant-dynamic-routing
spec:
  from:
    namespaceSelector:
      matchLabels:
        tenant: tenant-a

  nextHops:
    dynamic:
    - podSelector:
        matchLabels:
          app: gateway-router
      namespaceSelector:
        matchLabels:
          role: infrastructure
      bfdEnabled: true
```

**Expected Behavior**:
- Pods with label `app: gateway-router` in `role: infrastructure` namespaces act as gateways
- Dynamic discovery: as router pods are added/removed, routing updates
- BFD monitors router pod health

**Router Pod Requirements**:
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: gateway-router
  namespace: infrastructure
  labels:
    app: gateway-router
spec:
  hostNetwork: true  # If no networkAttachmentName
  containers:
  - name: router
    image: quay.io/frrouting/frr:latest
    # Router configuration
```

---

### Example 4: Dynamic Gateway with Multus Network

**Scenario**: Gateway pod with dedicated network interface.

```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: multus-gateway-routing
spec:
  from:
    namespaceSelector:
      matchLabels:
        tier: backend

  nextHops:
    dynamic:
    - podSelector:
        matchLabels:
          app: edge-router
      namespaceSelector:
        matchLabels:
          name: routers
      networkAttachmentName: external-network
      bfdEnabled: true
```

**Expected Behavior**:
- Gateway pod's IP on `external-network` interface used as next hop
- Supports multi-homed gateway pods

**Multus NetworkAttachmentDefinition**:
```yaml
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: external-network
  namespace: routers
spec:
  config: |
    {
      "cniVersion": "0.3.1",
      "type": "macvlan",
      "master": "eth1",
      "ipam": {
        "type": "static"
      }
    }
```

---

### Example 5: Combined Static and Dynamic Hops

**Scenario**: Use both static and dynamic gateways.

```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: hybrid-routing
spec:
  from:
    namespaceSelector:
      matchLabels:
        egress-policy: custom

  nextHops:
    static:
    - ip: 192.168.100.1  # Static gateway
      bfdEnabled: true

    dynamic:
    - podSelector:
        matchLabels:
          app: gateway-router
      namespaceSelector:
        matchLabels:
          role: infrastructure
      bfdEnabled: true
```

**Expected Behavior**:
- Traffic is balanced (ECMP) across the static and dynamic gateways; the API has no primary/backup ordering
- A gateway detected as down by BFD is no longer used
- BFD monitors both gateway types

---

## BFD (Bidirectional Forwarding Detection)

### How BFD Works

1. **Probe Interval**: OVN sends BFD packets to gateway (e.g., every 1 second)
2. **Timeout**: If no response after 3x interval (e.g., 3 seconds), mark gateway as down
3. **Routing Update**: Remove failed gateway from routing table
4. **Failover**: Traffic redirected to remaining healthy gateways

### BFD Configuration

```yaml
nextHops:
  static:
  - ip: 192.168.100.1
    bfdEnabled: true  # Enable BFD health check
```

**OVN Programming**:
```bash
# Check BFD sessions
ovn-nbctl list BFD

# Output:
_uuid               : <bfd-uuid>
dst_ip              : "192.168.100.1"
logical_port        : "rtoe-GR_node1"
status              : "up"  # or "down"
```

**Benefits**:
- Faster failover than static routing (sub-second detection)
- Automated gateway health monitoring
- No manual intervention required

---

## Routing Behavior

### Traffic Flow with External Gateway

**Without AdminPolicyBasedExternalRoute**:
```
Pod → Node switch → Gateway router → Default node gateway → External
```

**With AdminPolicyBasedExternalRoute**:
```
Pod → Node switch → Gateway router → External gateway IP → External
```

### Example Flow

**Setup**:
- Namespace: `dmz` (label: `zone: dmz`)
- AdminPolicyBasedExternalRoute: gateway `192.168.100.1`
- Pod: `dmz/app-pod` (IP: 10.128.0.10)

**Packet Flow**:
```
1. Pod (10.128.0.10) sends to 8.8.8.8
2. Node switch
3. Gateway router: Route lookup → external gateway 192.168.100.1
4. Packet forwarded to 192.168.100.1
5. External gateway handles routing to 8.8.8.8
```

**OVN Routing**:
```bash
# Check routes in gateway router
ovn-nbctl lr-route-list GR_node1

# Shows:
0.0.0.0/0  192.168.100.1 (external gateway)
```

---

## Validation Rules

### Minimum One Hop

```yaml
# ✅ Valid: At least one static hop
nextHops:
  static:
  - ip: 192.168.100.1

# ✅ Valid: At least one dynamic hop
nextHops:
  dynamic:
  - podSelector: {...}
    namespaceSelector: {...}

# ❌ Invalid: No hops
nextHops: {}
# Error: spec.nextHops in body should have at least 1 properties
```

### IP Address Format

```yaml
# ✅ Valid: IPv4
static:
- ip: 192.168.100.1

# ✅ Valid: IPv6
static:
- ip: fd00:192:168::1

# ❌ Invalid: Not an IP
static:
- ip: gateway.example.com  # DNS name not supported
# Error: must be a valid IP address
```

---

## Troubleshooting

### Issue 1: Traffic Not Routed Through External Gateway

**Symptom**: Traffic still uses default node gateway.

**Debug**:

```bash
# Check AdminPolicyBasedExternalRoute status
kubectl get adminpolicybasedexternalroute

# Check namespace labels match selector
kubectl get namespace <namespace> --show-labels

# Check routes in gateway router
ovn-nbctl lr-route-list GR_node1

# Should show external gateway IP
```

**Fix**:
- Verify namespace labels match `from.namespaceSelector`
- Check external gateway IP is reachable from nodes
- Verify BFD status if enabled

---

### Issue 2: BFD Shows Gateway Down

**Symptom**: BFD status shows "down".

**Debug**:

```bash
# Check BFD sessions
ovn-nbctl list BFD

# _uuid: <uuid>
# dst_ip: "192.168.100.1"
# status: "down"

# Check network connectivity
ping -c 3 192.168.100.1
```

**Fix**:
- Verify external gateway is operational
- Check network path (firewall rules, routing)
- Verify gateway supports BFD protocol
- If gateway doesn't support BFD, set `bfdEnabled: false`

---

### Issue 3: Dynamic Hop Pods Not Found

**Symptom**: No gateway pods matched by selectors.

**Debug**:

```bash
# Check which pods match selectors
kubectl get pods -l <podSelector-label> -n <namespace>

# Should return gateway pods
```

**Fix**:
- Verify gateway pods exist and have correct labels
- Check `namespaceSelector` matches namespace labels
- Verify pods are in Running state

---

### Issue 4: Multus Network Not Found

**Symptom**: Dynamic hop with `networkAttachmentName` fails.

**Debug**:

```bash
# Check NetworkAttachmentDefinition exists
kubectl get network-attachment-definitions -n <namespace>

# Check pod has network attached
kubectl get pod <gateway-pod> -o jsonpath='{.metadata.annotations}'
```

**Fix**:
- Create NetworkAttachmentDefinition in gateway pod namespace
- Verify `networkAttachmentName` matches NAD name
- Check gateway pod has annotation `k8s.v1.cni.cncf.io/networks: <nad-name>`

---

## Best Practices

### 1. Use BFD for Production

```yaml
# ✅ Good: Enable BFD for automatic failover
static:
- ip: 192.168.100.1
  bfdEnabled: true
```

**Why**: Faster failover, automated health monitoring.

---

### 2. Deploy Multiple Gateways for HA

```yaml
# ✅ Good: Multiple gateways with BFD
static:
- ip: 192.168.100.1
  bfdEnabled: true
- ip: 192.168.100.2
  bfdEnabled: true
```

**Why**: Redundancy, automatic failover.

---

### 3. Use Descriptive Namespace Labels

```yaml
# ✅ Good: Clear labeling
metadata:
  labels:
    zone: dmz
    egress-policy: external-firewall
```

**Why**: Makes selector matching explicit.

---

### 4. Monitor Gateway Health

```bash
# ✅ Good: Monitor BFD status
ovn-nbctl list BFD

# Alert on status: "down"
```

---

### 5. Document External Gateway Configuration

```yaml
metadata:
  annotations:
    external-gateway: "Cisco ASA firewall (192.168.100.1)"
    failover-gateway: "192.168.100.2"
    bfd-interval: "1s"
```

**Why**: Tracks external dependencies.

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **Policy creation** | ~1-2s | Route programming in gateway routers |
| **BFD detection time** | ~3s | 3x probe interval (1s default) |
| **Failover time** | ~3-5s | BFD detection + route update |
| **Max static hops** | 1000 | API bound per policy (`MaxItems`), not a dataplane capacity guarantee |

---

## Related Resources

- **EgressIP**: [EgressIP API](egressip.md) - Pod-level source IP (different use case)
- **Multus**: [Multus CNI](https://github.com/k8snetworkplumbingwg/multus-cni) - Multiple network interfaces
- **BFD**: [OVN BFD](https://www.openvswitch.org/support/dist-docs/ovn-nb.5.html#BFD_TABLE) - Health monitoring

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
| 1.0 | 2026-04-20 | API Documentation Team | Initial AdminPolicyBasedExternalRoute API reference (Phase 5, Week 21) |

<!-- code-validated: d1130b92a 2026-12-01 -->
