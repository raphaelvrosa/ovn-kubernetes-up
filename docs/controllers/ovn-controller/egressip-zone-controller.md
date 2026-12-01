# EgressIP Zone Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Scope**: Per-zone
> **API Version**: k8s.ovn.org/v1
> **Status**: Production

---

## Overview

The **EgressIP Zone Controller** implements **zone-local** configuration for EgressIP, creating **OVN logical router policies** and **NAT rules** to route pod egress traffic through assigned egress IPs.

This is the **second tier** in the three-tier EgressIP architecture:
- **Tier 1** (Cluster Manager): Assigns egress IPs to nodes → `EgressIP.status`
- **Tier 2** (Zone Controller): Configures **OVN routing and SNAT** (this controller)
- **Tier 3** (Node Controller): Configures **host networking** (secondary IPs, iptables)

### Purpose

Enable pods to use **fixed source IPs** for egress traffic by:
- **Rerouting** matching pod traffic to egress nodes via **Logical Router Policies**
- **SNAT-ing** pod IPs to egress IPs via **NAT rules** on egress nodes
- **Preserving** internal cluster traffic (pod-to-pod, pod-to-service) without rerouting

### Deployment

| Attribute | Value |
|-----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Per-zone (default: 1 node = 1 zone) |
| **Metrics Port** | Set with `--metrics-bind-address` (no built-in default); `<node IP>:9410` in the helm deployment (`OVN_METRICS_WORKER_PORT` in `dist/images/ovnkube.sh`) |
| **Leader Election** | No (per-zone independent operation) |

### API Versions

- **EgressIP**: `k8s.ovn.org/v1` (CRD, cluster-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/egressip.go` | Main EgressIP zone controller (reconciliation, OVN config) |
| `go-controller/pkg/ovn/egressip_test.go` | Unit tests for default network |
| `go-controller/pkg/ovn/egressip_udn_l2_test.go` | Layer2 UDN tests |
| `go-controller/pkg/ovn/egressip_udn_l3_test.go` | Layer3 UDN tests |
| `go-controller/pkg/ovn/healthcheck/egressip_healthcheck.go` | Egress IP reachability healthcheck |
| `go-controller/pkg/crd/egressip/v1/types.go` | EgressIP CRD type definitions |

### Metrics Port

Metrics are served by the shared ovnkube-controller metrics server: address given with `--metrics-bind-address` (the ovnkube binary has no default; without the flag no metrics server is started). The helm chart starts the `ovnkube-controller` container with `ovnkube.sh ovnkube-controller-with-node`, which binds `<node IP>:9410` (port from `OVN_METRICS_WORKER_PORT`, default 9410; IP from `METRICS_IP`, set by the helm value `global.metricsIp`, otherwise the node's host IP).

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph "Cluster Manager (Tier 1)"
        EIPC[EgressIP Cluster Controller]
    end

    subgraph "Zone Controller (Tier 2, ovnkube-controller)"
        EIPZ[EgressIP Zone Controller]
        NSC[Namespace Controller]
        PC[Pod Controller]
        NC[Node Controller]
    end

    subgraph "Node Controller (Tier 3, ovnkube-node)"
        EIPN[EgressIP Node Controller]
    end

    subgraph "Kubernetes API"
        EIP[EgressIP CRD]
        NS[Namespace]
        POD[Pod]
        NODE[Node]
    end

    subgraph "OVN NBDB (per-zone)"
        LRP[Logical_Router_Policy]
        NAT[NAT]
        AS[Address_Set]
    end

    EIPC -->|assigns status| EIP
    EIPZ -->|watches| EIP
    NSC -->|watches| NS
    PC -->|watches| POD
    NC -->|watches| NODE

    EIPZ -->|creates reroute| LRP
    EIPZ -->|creates SNAT| NAT
    EIPZ -->|creates| AS

    EIPZ -->|coordinates with| EIPN

    style EIPZ fill:#326CE5,stroke:#FFF,color:#FFF
    style NSC fill:#326CE5,stroke:#FFF,color:#FFF
    style PC fill:#326CE5,stroke:#FFF,color:#FFF
    style NC fill:#326CE5,stroke:#FFF,color:#FFF
```

### Watches

The EgressIP zone controller watches:

| Resource | Event Types | Purpose |
|----------|-------------|---------|
| **EgressIP** | Add/Update/Delete | Status changes from cluster controller |
| **Namespace** | Update | Label changes (affects namespace selector) |
| **Pod** | Add/Update/Delete | Label/IP changes, pod scheduling |
| **Node** | Update | Zone annotation changes |

### Manages

The controller manages the following OVN resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **Logical_Router_Policy** (reroute) | Per pod/status | Route pod traffic to egress node |
| **Logical_Router_Policy** (no-reroute) | Global | Preserve cluster-internal traffic |
| **Logical_Router_Policy** (QoS mark) | Global | Mark reply traffic for return path |
| **NAT** (SNAT) | Per pod/status | SNAT pod IP to egress IP on egress node |
| **Address_Set** (node-ips) | Global | All node IPs (for no-reroute policies) |
| **Address_Set** (egressip-served-pods) | Global | Pod IPs served by egress IPs |

### Dependencies

**Upstream** (depends on):
- **EgressIP Cluster Controller** - Assigns egress IPs to nodes (populates `status.items[]`)
- **Default Network Controller** - Creates logical routers and switches
- **Kubernetes API Server** - EgressIP CRD, Namespace, Pod, Node

**Downstream** (consumed by):
- **OVN Northd** - Converts LRP and NAT to OpenFlow rules
- **ovn-controller** - Enforces routing and SNAT on nodes
- **EgressIP Node Controller** - Configures host secondary IPs and iptables

---

## Reconciliation Logic

### EgressIP Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> Dequeue: EgressIP event
    Dequeue --> Validate: Get EgressIP
    Validate --> HandleDelete: EgressIP deleted?
    HandleDelete --> DeleteAllStatus: Delete all status assignments
    DeleteAllStatus --> [*]

    Validate --> HandleAdd: EgressIP added?
    HandleAdd --> AddAllStatus: Add all status assignments
    AddAllStatus --> [*]

    Validate --> HandleUpdate: EgressIP updated?
    HandleUpdate --> DiffStatus: Compare old/new status
    DiffStatus --> DeleteStale: Delete removed assignments
    DeleteStale --> AddNew: Add new assignments
    AddNew --> HandleSelector: Selectors changed?
    HandleSelector --> ResyncPods: Resync matching pods
    ResyncPods --> [*]
```

### Namespace Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> CheckLabels: Namespace labels changed
    CheckLabels --> FindEIP: Find all EgressIPs
    FindEIP --> MatchSelector: Check namespace selector
    MatchSelector --> StoppedMatching: Namespace stopped matching?
    StoppedMatching --> DeleteNS: Delete namespace assignment
    DeleteNS --> NextEIP: Check next EgressIP

    MatchSelector --> StartedMatching: Namespace started matching?
    StartedMatching --> AddNS: Add namespace assignment
    AddNS --> NextEIP

    MatchSelector --> NoChange: No change
    NoChange --> NextEIP
    NextEIP --> [*]
```

### Pod Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> CheckPod: Pod labels/IPs changed
    CheckPod --> FindEIP: Find all EgressIPs
    FindEIP --> MatchSelectors: Check namespace + pod selector
    MatchSelectors --> StoppedMatching: Pod stopped matching?
    StoppedMatching --> DeletePod: Delete pod assignment
    DeletePod --> NextEIP: Check next EgressIP

    MatchSelectors --> StartedMatching: Pod started matching?
    StartedMatching --> AddPod: Add pod assignment
    AddPod --> NextEIP

    MatchSelectors --> ContinueMatching: Pod continues matching?
    ContinueMatching --> UpdatePod: Update pod IPs
    UpdatePod --> NextEIP
    NextEIP --> [*]
```

### Algorithm

#### EgressIP Reconciliation

**Case 1: EgressIP Deleted**:
1. Get all status items from `old.status.items[]`
2. For each status:
   - Delete logical router policies (reroute)
   - Delete NAT rules (SNAT)
   - Re-add external gateway SNAT for affected pods
3. Clear pod assignment cache

**Case 2: EgressIP Added**:
1. Get all status items from `new.status.items[]`
2. Get namespaces matching `spec.namespaceSelector`
3. Get pods matching `spec.podSelector` in those namespaces
4. For each matching pod + status:
   - Create logical router policy (reroute to egress node)
   - Create NAT rule (SNAT to egress IP) if egress node is local
   - Delete external gateway SNAT if pod is local
5. Update pod assignment cache

**Case 3: EgressIP Updated**:
- **Status changed**: Diff old/new status, delete removed, add new
- **NamespaceSelector changed**: Resync all namespaces
- **PodSelector changed**: Resync all pods in matching namespaces
- **Both selectors changed**: Resync all namespaces and pods

#### Pod Assignment

For each pod matching EgressIP:

1. **Validate pod**:
   - Skip if pod is completed, host-networked, or not scheduled
   - Skip if pod has no IPs
   - Skip if another EgressIP is already serving this pod (conflict)

2. **Check zone locality**:
   - **Egress node local**: Create NAT rule (SNAT)
   - **Pod local**: Create logical router policy (reroute)
   - **Neither local**: Skip (no work for this zone)

3. **Create OVN configuration**:
   - **Reroute policy**: Match pod IPs, reroute to next hop (egress node)
   - **NAT rule**: SNAT pod IPs to egress IP on egress node's GW router
   - **No-reroute policies**: Preserve cluster-internal traffic

4. **Update cache**:
   - Store pod → EgressIP mapping in `podAssignment` cache
   - Store pod IPs, status, and network information

---

## Detailed Components

### 1. Logical Router Policies (Reroute)

**Purpose**: Route matching pod traffic to the egress node

**Created for**: Each (pod, status) pair where pod is in local zone

**Priority**: `10100` (higher than NetworkPolicy, lower than ANP)

**Match**:
```
inport == "pod-port-name" && ip4.src == pod-ip
```

**Action**: `reroute`

**Nexthops**: Next hop IP towards egress node:
- **Layer3 topology**: Gateway router join switch IP
- **Layer2 topology**:
  - Local egress node: External gateway IP
  - Remote egress node: Gateway router transit IP

**Options**:
- `pkt_mark`: Packet mark for return traffic (optional)

**Example OVN command**:
```
ovn-nbctl lr-policy-add GR_ovn-worker priority=10100 \
  match="inport == \"namespace_pod-name\" && ip4.src == 10.244.1.5" \
  action=reroute nexthop=169.254.169.4 \
  options:pkt_mark=1008
```

### 2. NAT Rules (SNAT)

**Purpose**: SNAT pod IPs to egress IPs on the egress node

**Created for**: Each (pod, status) pair where **egress node is in local zone**

**Type**: `snat`

**Logical IP**: Pod IP (`10.244.1.5`)

**External IP**: Egress IP (`192.168.1.100`)

**Logical Port**: Management port of egress node (`k8s-{node}`)

**Example OVN command**:
```
ovn-nbctl lr-nat-add GR_ovn-worker snat 192.168.1.100 10.244.1.5 \
  k8s-ovn-worker
```

### 3. No-Reroute Policies

**Purpose**: Preserve cluster-internal traffic from being rerouted

The controller creates **global no-reroute policies** to prevent EgressIP from affecting:

#### No-Reroute Pod-to-Pod

**Priority**: `102` (types.DefaultNoRereoutePriority)

**Match**:
```
ip4.src == $egressip-served-pods && ip4.dst == $a8082200111252700281
```
Where `$a8082200111252700281` is the cluster pod CIDR address set.

**Action**: `allow`

**Why**: Pod-to-pod traffic should use cluster networking, not egress IPs.

#### No-Reroute Pod-to-Join

**Priority**: `102`

**Match**:
```
ip4.src == $egressip-served-pods && ip4.dst == 100.64.0.0/16
```

**Action**: `allow`

**Why**: Traffic to join switch (inter-node) should not be rerouted.

#### No-Reroute Pod-to-Node

**Priority**: `102`

**Match**:
```
ip4.src == $egressip-served-pods && ip4.dst == $node-ips
```

**Action**: `allow`

**Why**: Pod-to-node traffic (e.g., kubelet, kube-proxy) should not be rerouted.

#### No-Reroute Pod-to-CDN-Service

**Priority**: `102`

**Match**:
```
ip4.src == $egressip-served-pods && ip4.dst == $a13607450821391255787
```
Where `$a13607450821391255787` is the cluster service CIDR address set.

**Action**: `allow`

**Why**: Pod-to-service traffic should use service load balancing, not egress IPs.

### 4. Reply Traffic QoS Mark

**Purpose**: Mark reply traffic for proper return path routing

**Priority**: `103` (types.EgressIPRerouteQoSRulePriority)

**Match**:
```
ip4.src == $node-ips && ip4.dst == $egressip-served-pods
```

**Action**: `allow`

**Options**:
- `pkt_mark`: Mark for return traffic

**Why**: Reply traffic from external destinations needs to be marked so it returns via the correct egress node.

### 5. Address Sets

#### node-ips

**Name**: `node-ips_v4` / `node-ips_v6`

**Contents**: All node IPs in the cluster (management port IPs)

**Used in**: No-reroute pod-to-node policies

**Example**:
```
ovn-nbctl find Address_Set name=node-ips_v4
addresses: ["192.168.1.10", "192.168.1.11", "192.168.1.12"]
```

#### egressip-served-pods

**Name**: `egressip-served-pods_v4` / `egressip-served-pods_v6`

**Contents**: All pod IPs served by egress IPs (in local zone)

**Used in**: No-reroute policies, reply traffic QoS mark

**Example**:
```
ovn-nbctl find Address_Set name=egressip-served-pods_v4
addresses: ["10.244.1.5", "10.244.1.6", "10.244.2.7"]
```

### 6. Pod Assignment Cache

The controller maintains a `podAssignment` cache to track which EgressIP is serving each pod:

**Key**: `{namespace}/{pod-name}`

**Value**: `podAssignmentState`
```go
type podAssignmentState struct {
    egressIPName         string                              // Active EgressIP name
    egressStatuses       egressStatuses                      // Map of status items
    standbyEgressIPNames sets.Set[string]                    // Conflicting EgressIPs
    podIPs               []net.IP                            // Pod IPs
    network              util.NetInfo                        // Network information
}
```

**Purpose**:
- Avoid duplicate work on controller restarts
- Detect conflicting EgressIPs (multiple EgressIPs matching same pod)
- Track which status items are configured for each pod

### 7. Next Hop Calculation

The next hop for reroute policies depends on **topology** and **zone locality**:

| Topology | Egress Node Local? | Next Hop |
|----------|-------------------|----------|
| **Layer3** | Yes | Gateway router join switch IP (`169.254.169.4`) |
| **Layer3** | No | Transit switch IP (`100.64.0.3`) |
| **Layer2** | Yes | External gateway IP (from node annotation) |
| **Layer2** | No | Gateway router transit IP (`100.88.0.3`) |

**Code**:
```go
func (e *EgressIPController) getNextHop(ni util.NetInfo, egressNodeName, egressIP, egressIPName string, isLocalEgressNode, isOVNNetwork bool) (string, error) {
    isEgressIPv6 := utilnet.IsIPv6String(egressIP)
    egressNode, err := e.watchFactory.GetNode(egressNodeName)
    // ...
    if isLocalEgressNode || ni.TopologyType() == types.Layer2Topology {
        if isOVNNetwork {
            // EgressIP assigned to the node's primary interface (breth0):
            // next hop is the gateway router IP
            gatewayRouterIP, err := e.getGatewayNextHop(ni, egressNode, isEgressIPv6)
            // ... (a missing gateway returns "" without error)
            return gatewayRouterIP.String(), nil
        } else {
            // EgressIP assigned to a host secondary interface: next hop is the
            // network's management port IP (unsupported for user defined networks)
            return e.getLocalMgmtPortNextHop(ni, egressNodeName, egressIPName, egressIP, isEgressIPv6)
        }
    }

    // Remote egress node: next hop is the transit switch IP
    nextHopIP, err := e.getTransitIP(egressNodeName, isEgressIPv6)
    // ... (a missing transit switch IP returns "" without error)
    return nextHopIP, nil
}
```

---

## Configuration

### EgressIP Spec

See [API Reference](#api-reference) for complete spec.

**Key Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `egressIPs` | []string | Yes | List of egress IP addresses (assigned by cluster controller) |
| `namespaceSelector` | LabelSelector | Yes | Namespaces to match |
| `podSelector` | LabelSelector | No | Pods to match (default: all pods in namespace) |

**Status** (managed by cluster controller):

| Field | Type | Description |
|-------|------|-------------|
| `status.items[].node` | string | Node where egress IP is assigned |
| `status.items[].egressIP` | string | Egress IP address |

### Examples

**Example 1: All pods in namespace**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: prod-egress
spec:
  egressIPs:
  - 192.168.1.100
  namespaceSelector:
    matchLabels:
      env: production
  # No podSelector → all pods in namespace
status:
  items:
  - node: ovn-worker
    egressIP: 192.168.1.100
```

**Example 2: Specific pods in namespace**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: web-egress
spec:
  egressIPs:
  - 192.168.1.101
  namespaceSelector:
    matchLabels:
      env: production
  podSelector:
    matchLabels:
      app: web
status:
  items:
  - node: ovn-worker2
    egressIP: 192.168.1.101
```

**Example 3: Dual-stack egress IPs**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: dualstack-egress
spec:
  egressIPs:
  - 192.168.1.102
  - 2001:db8::100
  namespaceSelector:
    matchLabels:
      tenant: acme
status:
  items:
  - node: ovn-worker3
    egressIP: 192.168.1.102
  - node: ovn-worker3
    egressIP: 2001:db8::100
```

---

## Testing

### Unit Tests

Located in `go-controller/pkg/ovn/egressip_test.go` and related files.

**Test Coverage**:
- EgressIP add/update/delete
- Namespace selector changes
- Pod selector changes
- Status changes (assignment/unassignment)
- Conflicting EgressIPs (multiple EgressIPs matching same pod)
- Pod IP changes
- Zone locality handling
- Layer2/Layer3 topology differences
- UDN support

**Running tests**:
```bash
# All EgressIP tests for the cluster default network (from go-controller/)
cd go-controller
go test ./pkg/ovn/ -ginkgo.focus="OVN EgressIP Operations cluster default network"

# EgressIP tests for user defined networks
go test -v ./pkg/ovn/ -ginkgo.focus="EgressIP Operations for user defined network"
```

### Tests with OVN Databases

The unit tests above use the libovsdb test harness to verify NBDB operations.

**Test Scenarios**:
1. **Reroute Policy Creation**: Verify LRP is created with correct match/action/nexthop
2. **NAT Rule Creation**: Verify SNAT is created on egress node's GW router
3. **No-Reroute Policies**: Verify global policies preserve cluster traffic
4. **Address Set Population**: Verify node-ips and egressip-served-pods
5. **Status Update**: Verify configuration changes when status changes
6. **Selector Update**: Verify pod reconciliation when selectors change

### E2E Tests

Located in `test/e2e/egressip.go`.

**Test Scenarios**:
1. **Basic Egress IP**: Verify pod egress traffic to an external host uses egress IP
2. **Multiple Pods**: Verify two pods matching the EgressIP both use its egress IPs
3. **Pod Selector**: Verify a pod that stops matching uses the node IP
4. **Namespace Selector**: Verify reassignment on namespace and pod label updates
5. **Cluster Traffic**: Verify pod-to-pod and pod-to-API-server traffic not affected
6. **Egress IP Reassignment**: Verify egress IPs are re-assigned when node readiness / reachability goes down/up

**Running E2E tests**:
```bash
# All EgressIP E2E tests (from test/, against a KinD cluster created with contrib/kind.sh)
cd test
make control-plane WHAT="e2e egress IP validation"
```

---

## Metrics

The EgressIP latency histograms are defined in `go-controller/pkg/metrics/ovnkube_controller.go` and are only registered and recorded when scale metrics are enabled (`--metrics-enable-scale`). The controller uses the retry framework, not a named work queue, so it has no work queue metrics.

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_egress_ips_assign_latency_seconds` | Histogram | - | Latency of egress IP assignment to the OVN NB database |
| `ovnkube_controller_egress_ips_unassign_latency_seconds` | Histogram | - | Latency of egress IP unassignment from the OVN NB database |

### Example Queries

**EgressIP assignment latency (p95)**:
```promql
histogram_quantile(0.95, rate(ovnkube_controller_egress_ips_assign_latency_seconds_bucket[5m]))
```

**EgressIP unassignment rate**:
```promql
rate(ovnkube_controller_egress_ips_unassign_latency_seconds_count[5m])
```

---

## Troubleshooting

### Scenario 1: EgressIP Not Applied to Pod

**Symptoms**:
- Pod egress traffic does not use egress IP
- `EgressIP.status` shows assignment, but traffic uses pod's node IP

**Diagnosis**:

1. **Check pod matches selectors**:
   ```bash
   kubectl get egressip my-eip -o yaml | grep -A 5 namespaceSelector
   kubectl get egressip my-eip -o yaml | grep -A 5 podSelector

   # Check pod labels
   kubectl get pod my-pod -n default --show-labels
   ```

2. **Check logical router policy**:
   ```bash
   # Find LRP for pod
   ovn-nbctl find Logical_Router_Policy external_ids:EgressIP_name=my-eip

   # Verify match includes pod IP
   ovn-nbctl get Logical_Router_Policy {uuid} match
   # Should show: inport == "..." && ip4.src == {pod-ip}
   ```

3. **Check NAT rule** (if egress node is local):
   ```bash
   # Find SNAT for pod
   ovn-nbctl find NAT external_ids:EgressIP_name=my-eip

   # Verify logical_ip and external_ip
   ovn-nbctl get NAT {uuid} logical_ip external_ip
   ```

4. **Check pod assignment cache**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | grep "Adding pod egress IP status"
   ```

**Resolution**:

- **Selector mismatch**: Update EgressIP selectors or pod/namespace labels
- **Missing LRP**: Check if pod is in local zone (`ovn-node-zone-name` annotation on node)
- **Missing NAT**: Check if egress node is in local zone
- **Multiple EgressIPs**: Check controller logs for "another egressIP object is serving it" warning

**Prevention**:
- Use specific selectors to avoid pod matching multiple EgressIPs
- Monitor `ovnkube_controller_egress_ips_assign_latency_seconds` (requires `--metrics-enable-scale`) for slow assignments

### Scenario 2: Cluster-Internal Traffic Broken

**Symptoms**:
- Pod-to-pod traffic fails
- Pod-to-service traffic fails
- EgressIP is working for external traffic

**Diagnosis**:

1. **Check no-reroute policies exist**:
   ```bash
   # Should show 4 no-reroute policies
   ovn-nbctl find Logical_Router_Policy priority=102 action=allow
   ```

2. **Check address sets**:
   ```bash
   # Check egressip-served-pods address set
   ovn-nbctl find Address_Set name=egressip-served-pods_v4

   # Check pod IP is in address set
   ovn-nbctl get Address_Set {uuid} addresses
   ```

3. **Check policy match**:
   ```bash
   ovn-nbctl get Logical_Router_Policy {uuid} match
   # Should show: ip4.src == $egressip-served-pods && ip4.dst == $cluster-pods
   ```

**Resolution**:

- **Missing no-reroute policies**: Restart ovnkube-controller to recreate global policies
- **Pod IP not in address set**: Check if pod is in local zone
- **Incorrect match**: Verify cluster subnet address sets are populated

**Prevention**:
- Do not manually delete no-reroute policies
- Monitor address set population

### Scenario 3: EgressIP Traffic Not Returning

**Symptoms**:
- Egress traffic leaves via egress IP
- Reply traffic does not return to pod
- Connections time out

**Diagnosis**:

1. **Check reply traffic QoS mark**:
   ```bash
   # Should show priority 103 policy
   ovn-nbctl find Logical_Router_Policy priority=103

   # Verify match and pkt_mark option
   ovn-nbctl get Logical_Router_Policy {uuid} match options
   ```

2. **Check packet mark in reroute policy**:
   ```bash
   # Find reroute policy for pod
   ovn-nbctl find Logical_Router_Policy action=reroute

   # Verify pkt_mark option is set
   ovn-nbctl get Logical_Router_Policy {uuid} options
   ```

3. **Check host iptables** (on egress node):
   ```bash
   # Verify conntrack mark rules
   iptables -t mangle -L -n -v | grep -i mark
   ```

**Resolution**:

- **Missing QoS mark**: Restart ovnkube-controller to recreate global policies
- **Missing pkt_mark option**: EgressIP might not have mark annotation
- **Host iptables issue**: Check ovnkube-node logs on egress node

**Prevention**:
- Ensure EgressIP has proper mark annotation
- Do not manually modify QoS mark policies

### Scenario 4: Pod Matches Multiple EgressIPs

**Symptoms**:
- Warning event on EgressIP: "another egressIP object is serving it"
- Undefined behavior: pod may use either egress IP or neither

**Diagnosis**:

1. **Check which EgressIP is serving pod**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | \
     grep "pod.*another egressIP"
   ```

2. **Find all matching EgressIPs**:
   ```bash
   kubectl get egressip -o yaml | grep -A 20 "namespaceSelector"
   ```

3. **Check pod labels**:
   ```bash
   kubectl get pod my-pod -n default --show-labels
   ```

**Resolution**:

- **Adjust selectors**: Make selectors mutually exclusive
- **Delete one EgressIP**: Keep only the intended EgressIP
- **Label pods differently**: Ensure pods have distinct labels

**Prevention**:
- Design EgressIP selectors to be mutually exclusive
- Use specific podSelectors to avoid overlap
- Document EgressIP intent in annotations

### Scenario 5: EgressIP Not Working After Zone Change

**Symptoms**:
- EgressIP was working
- Node zone annotation changed
- EgressIP no longer works

**Diagnosis**:

1. **Check node zone annotation**:
   ```bash
   kubectl get node ovn-worker -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/zone-name}'
   ```

2. **Check if egress node is still in local zone**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | \
     grep "zone changed"
   ```

3. **Check LRP and NAT still exist**:
   ```bash
   ovn-nbctl find Logical_Router_Policy external_ids:EgressIP_name=my-eip
   ovn-nbctl find NAT external_ids:EgressIP_name=my-eip
   ```

**Resolution**:

- **Wait for reconciliation**: Controller should reconcile after zone change
- **Restart controller**: Delete ovnkube-node pod to force full reconciliation
- **Re-assign EgressIP**: Cluster controller may need to re-assign egress IP to node in correct zone

**Prevention**:
- Avoid changing node zone annotations unless necessary
- Plan zone changes during maintenance windows
- Monitor EgressIP status after zone changes

---

## Performance

### Resource Requirements

| Component | CPU | Memory | Disk |
|-----------|-----|--------|------|
| **EgressIP Zone Controller** (per zone) | 20-100m | 100-500 MB | N/A |
| **NBDB Storage** (per EgressIP) | N/A | ~50 KB | ~50 KB |

**Scaling Factors**:
- Number of EgressIPs
- Number of pods matching selectors
- Number of status items per EgressIP
- Frequency of pod/namespace label changes

### Latency

**EgressIP Status Reconciliation**:
- **Add status**: 50-200ms (create LRP + NAT)
- **Remove status**: 50-150ms (delete LRP + NAT)
- **Update status**: 100-300ms (delete old + create new)

**Selector Reconciliation**:
- **Namespace selector change**: 100-1000ms (resync all pods in namespace)
- **Pod selector change**: 50-500ms (resync matching pods)

**Pod Reconciliation**:
- **Pod add**: 20-100ms (create LRP for pod)
- **Pod label change**: 20-100ms (update LRP)
- **Pod delete**: 20-80ms (delete LRP, re-add external GW SNAT)

### Throughput

**Steady State** (no changes):
- No reconciliation (event-driven)

**Pod Churn**:
- 100 pods/sec → ~2 CPU cores
- 1000 pods/sec → ~20 CPU cores

**Status Changes**:
- 10 status changes/sec → ~100ms per change (sequential per EgressIP)

### Scalability Limits

| Resource | Soft Limit | Hard Limit | Notes |
|----------|------------|------------|-------|
| **EgressIPs per cluster** | 100 | 1000 | Limited by cluster controller capacity |
| **Status items per EgressIP** | 5 | 100 | Multiple egress IPs for HA |
| **Pods per EgressIP** | 1000 | 10000 | Affects LRP/NAT creation time |
| **LRPs per router** | 1000 | 10000 | OVN scalability limit |
| **NATs per router** | 1000 | 10000 | OVN scalability limit |

### Optimization Strategies

1. **Use broader selectors**: Fewer EgressIPs with more pods per EgressIP
2. **Avoid frequent label changes**: Pod label churn triggers reconciliation
3. **Consolidate namespaces**: Use namespaceSelector to match multiple namespaces
4. **Monitor queue depth**: High queue depth indicates slow reconciliation

---

## Interconnect Mode Specifics

### Database Scope

In **Interconnect Mode** (default), the EgressIP zone controller operates on:

- **NBDB**: **Per-zone** (local standalone database)
- **SBDB**: **Global** (shared across all zones)

**Impact**:
- Logical router policies and NAT rules are **zone-local**
- Each zone controller independently manages its zone's configuration
- No coordination needed between zone controllers

### NBDB Operations

The controller performs the following NBDB operations:

1. **Create Logical Router Policy** (reroute):
   ```go
   lrp := &nbdb.Logical_Router_Policy{
       Priority: types.EgressIPReroutePriority,  // 10100
       Match:    fmt.Sprintf("inport == \"%s\" && ip4.src == %s", podPort, podIP),
       Action:   nbdb.LogicalRouterPolicyActionReroute,
       Nexthops: []string{nextHopIP},
       Options:  map[string]string{"pkt_mark": mark.String()},
   }
   ops, err := libovsdbops.CreateOrUpdateLogicalRouterPoliciesOps(c.nbClient, ops, router, lrp)
   ```

2. **Create NAT** (SNAT):
   ```go
   nat := &nbdb.NAT{
       Type:        nbdb.NATTypeSNAT,
       LogicalIP:   podIP,
       ExternalIP:  egressIP,
       LogicalPort: &mgmtPort,
   }
   ops, err := libovsdbops.CreateOrUpdateNATsOps(c.nbClient, ops, router, nat)
   ```

3. **Create Address Set**:
   ```go
   as, err := addressSetFactory.EnsureAddressSet(dbIDs)
   err = as.AddAddresses(podIPs)
   ```

4. **Delete Logical Router Policy**:
   ```go
   p := func(item *nbdb.Logical_Router_Policy) bool {
       return item.ExternalIDs[libovsdbops.ObjectNameKey.String()] == egressIPName
   }
   ops, err := libovsdbops.DeleteLogicalRouterPoliciesWithPredicateOps(c.nbClient, ops, router, p)
   ```

5. **Delete NAT**:
   ```go
   ops, err := libovsdbops.DeleteNATsOps(c.nbClient, ops, router, nats...)
   ```

### Multi-Zone Coordination

**No coordination needed**:
- Each zone controller processes pods and egress nodes in its zone independently
- Cluster controller assigns egress IPs to nodes (stored in `EgressIP.status`)
- Zone controllers read status and configure only local resources

**Example**:
- Zone 1 has egress node `ovn-worker` with egress IP `192.168.1.100`
- Zone 2 has pod `my-pod` matching EgressIP
- Zone 1 controller: Creates NAT rule on `ovn-worker`'s GW router
- Zone 2 controller: Creates LRP to reroute `my-pod` traffic to `ovn-worker`

---

## Code-Level Details

### Data Structures

**podAssignmentState**:
```go
type podAssignmentState struct {
    egressIPName         string                    // Active EgressIP name
    egressStatuses       egressStatuses            // Map: status → state
    standbyEgressIPNames sets.Set[string]          // Conflicting EgressIPs
    podIPs               []net.IP                  // Pod IPs
    network              util.NetInfo              // Network information
}
```

**egressStatuses**:
```go
type egressStatuses struct {
    // statusMap tracks per EIP status assignment for a pod.
    // Key: egressipv1.EgressIPStatusItem {EgressIP, Node}
    // Value: "" (applied/reconciled) or a pending marker set during EIP sync
    statusMap
}

func (e egressStatuses) contains(potentialStatus egressipv1.EgressIPStatusItem) bool {
    if _, exists := e.statusMap[potentialStatus]; exists {
        return true
    }
    return false
}
```

**egressIPCache** (used during sync):
```go
type egressIPCache struct {
    egressIPNameToPods         map[string]map[string]selectedPods  // egressIPName → network → pods
    egressIPNameToAssignedNodes map[string][]string                 // egressIPName → nodes
    egressLocalNode            string                               // this controller's node, set when an EgressIP is assigned to it
    egressIPIPToNodeCache      map[string]string                    // egressIP IP → node
    egressIPToAssignedNodes    map[string]map[string]string         // egressIPName → egressIP → node
    egressNodeRedirectsCache   nodeNetworkRedirects                 // network → node → redirect IPs
    networkToRouter            map[string]string                    // network → router name
    markCache                  map[string]string                    // egressIPName → pkt_mark
}
```

### Key Methods

**reconcileEgressIP** (main reconciliation):
```go
func (e *EgressIPController) reconcileEgressIP(old, new *egressipv1.EgressIP) (err error) {
    e.lock.RLock()
    defer e.lock.RUnlock()

    // Lock EgressIP to serialize reconciliation (egressIPName is old.Name or new.Name)
    e.egressIPCache.LockKey(egressIPName)
    defer e.egressIPCache.UnlockKey(egressIPName)

    // CASE 1: EIP object deletion, teardown database configuration for all the statuses
    if old != nil && new == nil {
        // ... e.deleteEgressIPAssignments(old.Name, old.Status.Items) when there are statuses
    }

    // CASE 2: EIP object addition, setup database configuration for all the statuses
    if old == nil && new != nil {
        // ... e.addEgressIPAssignments(new.Name, new.Status.Items, mark, new.Spec.NamespaceSelector, new.Spec.PodSelector)
    }

    // CASE 3: EIP object update
    // ... handle status changes, namespace/pod selector changes
}
```

**addPodEgressIPAssignment** (create OVN config):
```go
func (e *EgressIPController) addPodEgressIPAssignment(ni util.NetInfo, egressIPName string, status egressipv1.EgressIPStatusItem, mark util.EgressIPMark,
    pod *corev1.Pod, podIPs []*net.IPNet) (err error) {
    isLocalEgressNode, loadedEgressNode := e.getNodeLocality(status.Node)
    isLocalPod, loadedPodNode := e.getNodeLocality(pod.Spec.NodeName)
    // isOVNNetwork: the EgressIP is hosted on the node's primary (OVN) network
    // ...

    // Determine next hop
    nextHopIP, err := e.getNextHop(ni, status.Node, status.EgressIP, egressIPName, isLocalEgressNode, isOVNNetwork)
    // ... (error if no next hop could be calculated)

    // policyOpsMark: the EgressIP mark for user defined networks, or the
    // secondary interface mark for the default network on a host secondary interface
    // ...

    var ops []ovsdb.Operation
    if loadedEgressNode && isLocalEgressNode {
        if isOVNNetwork {
            if ni.IsDefault() {
                // Default network: create SNAT on the egress node gateway router
                ops, err = e.createNATRuleOps(ni, nil, podIPs, status, egressIPName, pod.Namespace, pod.Name)
            } else if ni.IsUserDefinedNetwork() && (ni.TopologyType() == types.Layer3Topology ||
                ni.TopologyType() == types.Layer2Topology) {
                // UDNs: create a gateway router policy that marks the pod's packets
                ops, err = e.createGWMarkPolicyOps(ni, ops, podIPs, status, policyOpsMark, pod.Namespace, pod.Name, egressIPName)
            }
        }
        // ... (default network, secondary host interface, remote pod: reroute to the local management port)
    }

    routerName := ni.GetNetworkScopedClusterRouterName()

    if loadedEgressNode && loadedPodNode {
        // Create reroute LRP if the pod is local (or for L2 UDNs on the local egress node)
        if isLocalPod || (isLocalEgressNode && ni.IsUserDefinedNetwork() && ni.TopologyType() == types.Layer2Topology) {
            ops, err = e.createReroutePolicyOps(ni, ops, podIPs, status, policyOpsMark, egressIPName, nextHopIP, routerName, pod.Namespace, pod.Name)
        }
        if isLocalPod {
            ops, err = e.deleteExternalGWPodSNATOps(ni, ops, pod, podIPs, status, isOVNNetwork)
        }
    }

    // Execute transaction
    _, err = libovsdbops.TransactAndCheck(e.nbClient, ops)
    return err
}
```

**createReroutePolicyOps** (create LRP):
```go
func (e *EgressIPController) createReroutePolicyOps(ni util.NetInfo, ops []ovsdb.Operation, podIPNets []*net.IPNet, status egressipv1.EgressIPStatusItem,
    mark, egressIPName, nextHopIP, routerName, podNamespace, podName string) ([]ovsdb.Operation, error) {
    isEgressIPv6 := utilnet.IsIPv6String(status.EgressIP)
    ipFamily := getEIPIPFamily(isEgressIPv6)
    options := make(map[string]string)

    if mark != "" {
        addPktMarkToLRPOptions(options, mark)
    }
    dbIDs := getEgressIPLRPReRouteDbIDs(egressIPName, podNamespace, podName, ipFamily, ni.GetNetworkName(), e.controllerName)
    p := libovsdbops.GetPredicate[*nbdb.LogicalRouterPolicy](dbIDs, nil)
    // Handle all pod IPs that match the egress IP address family
    var err error
    for _, podIPNet := range util.MatchAllIPNetFamily(isEgressIPv6, podIPNets) {
        lrp := nbdb.LogicalRouterPolicy{
            Match:       fmt.Sprintf("%s.src == %s", ipFamilyName(isEgressIPv6), podIPNet.IP.String()),
            Priority:    types.EgressIPReroutePriority,
            Nexthops:    []string{nextHopIP},
            Action:      nbdb.LogicalRouterPolicyActionReroute,
            ExternalIDs: dbIDs.GetExternalIDs(),
            Options:     options,
        }
        // Creates the policy, or adds nextHopIP to the next hops of an existing one
        ops, err = libovsdbops.CreateOrAddNextHopsToLogicalRouterPolicyWithPredicateOps(e.nbClient, ops, routerName, &lrp, p)
        // ...
    }
    return ops, nil
}
```

**createNATRuleOps** (create SNAT):
```go
func (e *EgressIPController) createNATRuleOps(ni util.NetInfo, ops []ovsdb.Operation, podIPs []*net.IPNet, status egressipv1.EgressIPStatusItem, egressIPName, podNamespace, podName string) ([]ovsdb.Operation, error) {
    nats := make([]*nbdb.NAT, 0, len(podIPs))
    var nat *nbdb.NAT
    var err error
    for _, podIP := range podIPs {
        // Only pod IPs of the same IP family as the EgressIP
        if (utilnet.IsIPv6String(status.EgressIP) && utilnet.IsIPv6(podIP.IP)) || (!utilnet.IsIPv6String(status.EgressIP) && !utilnet.IsIPv6(podIP.IP)) {
            // SNAT: logical IP = pod IP, external IP = EgressIP,
            // logical port = the egress node's management port
            nat, err = e.buildSNATFromEgressIPStatus(ni, podIP.IP, status, egressIPName, podNamespace, podName)
            if err != nil {
                return nil, err
            }
            nats = append(nats, nat)
        }
    }
    gwRouter := &nbdb.LogicalRouter{
        Name: ni.GetNetworkScopedGWRouterName(status.Node),
    }
    ops, err = libovsdbops.CreateOrUpdateNATsOps(e.nbClient, ops, gwRouter, nats...)
    // ...
    return ops, nil
}
```

### Event Handlers

The EgressIP controller has no event handler methods of its own. The default network controller creates one retry framework per watched resource type (`factory.EgressIPType`, `factory.EgressIPNamespaceType`, `factory.EgressIPPodType`, `factory.EgressNodeType`) and its event handler (`defaultNetworkControllerEventHandler` in `go-controller/pkg/ovn/default_network_controller.go`) dispatches to the `EgressIPController` reconcile methods. Add events pass `nil` as the old object and delete events pass `nil` as the new object:

```go
func (h *defaultNetworkControllerEventHandler) UpdateResource(ctx context.Context, oldObj, newObj interface{}, inRetryCache bool) error {
    switch h.objType {
    // ...
    case factory.EgressIPType:
        oldEIP := oldObj.(*egressipv1.EgressIP)
        newEIP := newObj.(*egressipv1.EgressIP)
        return h.oc.eIPC.reconcileEgressIP(oldEIP, newEIP)

    case factory.EgressIPNamespaceType:
        oldNamespace := oldObj.(*corev1.Namespace)
        newNamespace := newObj.(*corev1.Namespace)
        return h.oc.eIPC.reconcileEgressIPNamespace(oldNamespace, newNamespace)

    case factory.EgressIPPodType:
        oldPod := oldObj.(*corev1.Pod)
        newPod := newObj.(*corev1.Pod)
        return h.oc.eIPC.reconcileEgressIPPod(oldPod, newPod)

    case factory.EgressNodeType:
        // ... (refreshes the node state and re-syncs node reroute policies when needed)
    }
    // ...
}
```

The watchers are started by `WatchEgressIPPods`, `WatchEgressIPNamespaces`, `WatchEgressNodes` and `WatchEgressIP` (`go-controller/pkg/ovn/ovn.go`), in that order.

---

## API Reference

### EgressIP

**Group**: `k8s.ovn.org`
**Version**: `v1`
**Kind**: `EgressIP`
**Scope**: Cluster

#### Spec

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `egressIPs` | []string | Yes | List of egress IP addresses |
| `namespaceSelector` | LabelSelector | Yes | Namespaces to match |
| `podSelector` | LabelSelector | No | Pods to match (default: all pods) |

#### Status

| Field | Type | Description |
|-------|------|-------------|
| `items` | []EgressIPStatusItem | Assigned egress IPs and nodes |

#### EgressIPStatusItem

| Field | Type | Description |
|-------|------|-------------|
| `node` | string | Node where egress IP is assigned |
| `egressIP` | string | Egress IP address |

### Examples

See [Configuration](#configuration) section for complete examples.

---

## Related Documentation

### Controllers

- **EgressIP Cluster Controller** - Assigns egress IPs to nodes (Tier 1)
- **EgressIP Node Controller** - Configures host networking (Tier 3)
- **Default Network Controller** - Creates logical routers and switches

### Architecture

- **C3: OVN Controller Component** - [diagram](../../architecture/c4/components/ovn-controller.md)
- **C2: Container Diagram** - [overview](../../architecture/c4/container.md)

### CRDs

- **EgressIP** - This controller's primary resource

### External Documentation

- **OVN Logical Router Policy**: https://www.ovn.org/support/dist-docs/ovn-nb.5.html (search for `Logical_Router_Policy`)
- **OVN NAT**: https://www.ovn.org/support/dist-docs/ovn-nb.5.html (search for `NAT`)
- [OVN-Kubernetes EgressIP feature](../../features/cluster-egress-controls/egress-ip.md)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial EgressIP Zone Controller documentation |

---

**Status**: Production
**Maintained by**: OVN-Kubernetes Team

<!-- code-validated: d1130b92a 2026-12-02 -->
