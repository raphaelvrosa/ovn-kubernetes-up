# Network QoS Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Scope**: Per-zone
> **API Version**: k8s.ovn.org/v1alpha1
> **Status**: Production

---

## Overview

The **Network QoS Controller** provides **DSCP marking** and **bandwidth policing** for pod egress traffic based on **destination**, **protocol**, and **port** classifiers.

Unlike EgressQoS (which applies to entire namespaces), NetworkQoS provides **fine-grained traffic control** with:
- **Pod-level source selection** via podSelector
- **Flexible destination matching** (CIDR, pod/namespace selectors)
- **Protocol/port classification** (TCP/UDP/SCTP with specific ports)
- **Per-rule bandwidth limits** (rate + burst in kbps)
- **Multi-network support** (default network, UDN, NAD)

### Purpose

Traffic engineering and quality of service for Kubernetes pods:
- **DSCP marking** for differentiated services (voice, video, data)
- **Bandwidth policing** to prevent traffic spikes
- **Destination-based** QoS policies (e.g., database traffic gets priority)
- **Multi-tenant** isolation with namespace-scoped policies

### Deployment

| Attribute | Value |
|-----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Per-zone (default: 1 node = 1 zone) |
| **Metrics Port** | 9108 |
| **Leader Election** | No (per-zone independent operation) |

### API Versions

- **NetworkQoS**: `k8s.ovn.org/v1alpha1` (CRD, namespace-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/network_qos/network_qos_controller.go` | Main controller initialization and event handlers |
| `go-controller/pkg/ovn/controller/network_qos/network_qos.go` | NetworkQoS reconciliation logic |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_pod.go` | Pod event handling |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_namespace.go` | Namespace event handling |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_node.go` | Node event handling (zone changes) |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_ovnnb.go` | OVN NBDB operations (QoS, Address_Set) |
| `go-controller/pkg/ovn/controller/network_qos/types.go` | Data structures and state management |
| `go-controller/pkg/ovn/controller/network_qos/utils.go` | Helper functions (match generation) |
| `go-controller/pkg/ovn/controller/network_qos/repair.go` | Startup repair and reconciliation |
| `go-controller/pkg/ovn/controller/network_qos/metrics.go` | Prometheus metrics |
| `go-controller/pkg/crd/networkqos/v1alpha1/types.go` | NetworkQoS CRD type definitions |

### Metrics Port

Exposes Prometheus metrics on port **9108** (shared with other zone controllers).

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph "Zone Controller (ovnkube-controller)"
        NQC[Network QoS Controller]
        NC[Namespace Controller]
        PC[Pod Controller]
        NodeC[Node Controller]
    end

    subgraph "Kubernetes API"
        NQOS[NetworkQoS CRD]
        NS[Namespace]
        POD[Pod]
        NODE[Node]
        NAD[NetworkAttachmentDefinition]
    end

    subgraph "OVN NBDB (per-zone)"
        QOS[QoS]
        AS[Address_Set]
        LSW[Logical_Switch]
    end

    NQC -->|watches| NQOS
    NC -->|watches| NS
    PC -->|watches| POD
    NodeC -->|watches| NODE
    NQC -->|reads| NAD

    NQC -->|creates/updates| QOS
    NQC -->|creates/updates| AS
    NQC -->|binds QoS to| LSW

    style NQC fill:#326CE5,stroke:#FFF,color:#FFF
    style NC fill:#326CE5,stroke:#FFF,color:#FFF
    style PC fill:#326CE5,stroke:#FFF,color:#FFF
    style NodeC fill:#326CE5,stroke:#FFF,color:#FFF
```

### Watches

The Network QoS controller consists of **four sub-controllers**, each watching specific resources:

| Sub-Controller | Watches | Triggers |
|----------------|---------|----------|
| **NetworkQoS** | NetworkQoS CRD | Add/Update/Delete NetworkQoS |
| **Namespace** | Namespace | Label changes (affects destination selectors) |
| **Pod** | Pod | Pod creation/deletion, label/IP changes |
| **Node** | Node | Zone annotation changes |

### Manages

The controller manages the following resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **QoS** | Per-rule | DSCP marking and bandwidth policing in OVN |
| **Address_Set** | Per-source/destination | Source and destination IP sets for QoS match |
| **Logical_Switch.qos_rules** | Per-switch | Binds QoS rules to logical switches |
| **NetworkQoS.Status** | Per-zone | Reports zone-specific readiness |

### Dependencies

**Upstream** (depends on):
- **Kubernetes API Server** - NetworkQoS CRD, Namespace, Pod, Node, NAD
- **OVN NBDB** - Logical switches must exist

**Downstream** (consumed by):
- **OVN Northd** - Converts QoS to OpenFlow rules
- **ovn-controller** - Enforces QoS on pod ports

---

## Reconciliation Logic

### NetworkQoS Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> Dequeue: NetworkQoS event
    Dequeue --> Validate: Get NetworkQoS
    Validate --> CheckNetwork: NetworkQoS exists?
    CheckNetwork --> ParseSelectors: Network managed by this controller
    ParseSelectors --> InitAddressSets: Parse pod/namespace selectors
    InitAddressSets --> ResyncPods: Create source/dest address sets
    ResyncPods --> CreateQoS: Add matching pod IPs
    CreateQoS --> BindToSwitches: Create OVN QoS objects
    BindToSwitches --> CleanupStale: Bind to logical switches
    CleanupStale --> UpdateStatus: Remove stale QoS/address sets
    UpdateStatus --> [*]: Update Ready-In-Zone condition

    Validate --> Delete: NetworkQoS deleted
    CheckNetwork --> Delete: Network not managed
    Delete --> RemoveQoS: Delete all QoS rules
    RemoveQoS --> RemoveAddressSets: Delete address sets
    RemoveAddressSets --> [*]: Remove from cache
```

### Algorithm

1. **NetworkQoS Event**:
   - Dequeue NetworkQoS namespace/name from queue
   - Acquire lock on NetworkQoS key
   - Fetch NetworkQoS from lister

2. **Validation**:
   - If NetworkQoS is deleted → cleanup (step 8)
   - Parse networkSelectors to determine if this controller manages the network
   - If network not managed → cleanup

3. **Selector Parsing**:
   - Parse `spec.podSelector` → source pod selector
   - Parse `spec.egress[].classifier.to[]` → destination selectors
   - Parse `spec.egress[].classifier.ports[]` → protocol/port classifiers

4. **Address Set Initialization**:
   - **Source address set**:
     - If podSelector is empty → use namespace address set (shared with NetworkPolicy)
     - Otherwise → create new address set for matching pods
   - **Destination address sets**:
     - For each rule with pod/namespace selector → create destination address set

5. **Pod Resync**:
   - List all pods in cluster
   - For each pod:
     - **Source matching**: If pod.namespace == nqos.namespace && pod matches podSelector:
       - Add pod IPs to source address set
       - Determine logical switch based on pod's node and topology
       - Bind QoS to logical switch (if not already bound)
     - **Destination matching**: For each rule, if pod matches destination selector:
       - Add pod IPs to destination address set

6. **QoS Creation**:
   - For each egress rule (index 0-19):
     - **Priority**: `10000 + nqos.spec.priority * 10 + ruleIndex`
     - **Direction**: `to-lport` (egress from pod = ingress to logical port)
     - **Match**: `(ip4.src == {$srcAddrSet} || ip6.src == {$srcAddrSet}) && <destination> && <protocol/port>`
     - **Action**: DSCP marking (0-63)
     - **Bandwidth**: rate/burst policing (kbps/kilobits)
   - Create/update QoS objects in NBDB via libovsdb

7. **Switch Binding**:
   - **Layer3 topology**: Bind QoS to logical switches only where matching source pods exist
   - **Layer2/Localnet topology**: Bind QoS to all switches in the network
   - Add QoS UUIDs to `Logical_Switch.qos_rules`

8. **Cleanup**:
   - Find QoS rules with stale rule indices (> len(egress rules))
   - Find address sets not referenced by current NetworkQoS
   - Remove QoS from logical switches
   - Delete stale QoS and address sets

9. **Status Update**:
   - Update NetworkQoS status with condition `Ready-In-Zone-{zone}`
   - Status: `True` (success) or `False` (failure with error message)

### Pod Event Handling

When a pod is added/updated/deleted:

1. **Determine Affected NetworkQoSes**:
   - Find NetworkQoSes in pod's namespace where pod matches podSelector (source)
   - Find NetworkQoSes where pod matches any egress destination selector

2. **Enqueue NetworkQoSes**:
   - Add each affected NetworkQoS to the NetworkQoS queue
   - NetworkQoS reconciliation will resync pod IPs

### Namespace Event Handling

When namespace labels change:

1. **Find Affected NetworkQoSes**:
   - Find NetworkQoSes with destination selectors that reference namespaceSelector

2. **Enqueue NetworkQoSes**:
   - Add each affected NetworkQoS to the NetworkQoS queue
   - NetworkQoS reconciliation will resync pods in the changed namespace

### Node Event Handling

When node zone annotation changes:

1. **Find Affected Pods**:
   - List all pods on the node

2. **Enqueue NetworkQoSes**:
   - Find NetworkQoSes affected by those pods
   - Reconcile to handle pod zone changes (source pods must be in local zone)

---

## Detailed Components

### 1. Priority Calculation

The OVN QoS priority determines evaluation order (higher priority = evaluated first):

**Formula**:
```
OVN_Priority = 10000 + (NetworkQoS.spec.priority * 10) + ruleIndex
```

**Example**:
```
NetworkQoS priority = 50
  Rule 0: 10000 + (50 * 10) + 0 = 10500
  Rule 1: 10000 + (50 * 10) + 1 = 10501
  Rule 2: 10000 + (50 * 10) + 2 = 10502

NetworkQoS priority = 80
  Rule 0: 10000 + (80 * 10) + 0 = 10800
  Rule 1: 10000 + (80 * 10) + 1 = 10801
```

**Priority Range**:
- NetworkQoS priority: 0-100 (validated by CRD)
- Rule index: 0-19 (max 20 rules per NetworkQoS)
- **Total range**: 10000-11019

**Evaluation Order** (higher priority first):
1. NetworkQoS with higher `spec.priority`
2. Within same NetworkQoS, earlier rules (index 0, 1, 2...)

**Code**:
```go
func getQoSRulePriority(qosPriority, ruleIndex int) int {
    return 10000 + qosPriority*10 + ruleIndex
}
```

### 2. Address Set Management

Address sets store source and destination IP addresses:

#### Source Address Set

**If podSelector is empty**:
- Uses **namespace address set** (shared with NetworkPolicy controller)
- Name: `{namespace}_v4` / `{namespace}_v6`
- Contains: All pod IPs in the namespace

**If podSelector is set**:
- Creates **dedicated address set**
- Name: `{namespace}:{nqosName}_src_0_v4` / `{namespace}:{nqosName}_src_0_v6`
- Contains: Pod IPs matching podSelector in NetworkQoS namespace

#### Destination Address Sets

For each egress rule with pod/namespace selector:
- Name: `{namespace}:{nqosName}_{ruleIndex}_{destIndex}_v4` / `{namespace}:{nqosName}_{ruleIndex}_{destIndex}_v6`
- Contains: Pod IPs matching destination selector

**Code**:
```go
func GetNetworkQoSAddrSetDbIDs(nqosNamespace, nqosName, ruleIndex, ipBlockIndex, controller string) *libovsdbops.DbObjectIDs {
    return libovsdbops.NewDbObjectIDs(libovsdbops.AddressSetNetworkQoS, controller,
        map[libovsdbops.ExternalIDKey]string{
            libovsdbops.ObjectNameKey:  joinMetaNamespaceAndName(nqosNamespace, nqosName, ":"),
            libovsdbops.RuleIndex:      ruleIndex,      // "src" or rule index
            libovsdbops.IpBlockIndexKey: ipBlockIndex,  // "0" for src, dest index
        })
}
```

### 3. QoS Match Generation

The OVN QoS `match` field determines which traffic is affected:

**Source Match** (always required):
```
(ip4.src == {$namespace:nqosName_src_0_v4} || ip6.src == {$namespace:nqosName_src_0_v6})
```

**Destination Match** (per rule):

**IPBlock**:
```
ip4.dst == 10.244.0.0/16 && ip4.dst != {10.244.0.0,10.244.0.255}
```

**Pod/Namespace Selector**:
```
ip4.dst == {$namespace:nqosName_0_0_v4} || ip6.dst == {$namespace:nqosName_0_0_v6}
```

**No destination** (empty `classifier.to`):
```
ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0
```

**Protocol/Port Match**:
```
tcp && tcp.dst == 8080
udp && udp.dst == {53,5353}
tcp || udp  // no port specified
(tcp && tcp.dst == 8080) || (udp && udp.dst == 53)  // multiple protocols
```

**Full Example**:
```
(ip4.src == {$default:my-qos_src_0_v4} || ip6.src == {$default:my-qos_src_0_v6}) &&
(ip4.dst == {$default:my-qos_0_0_v4} || ip6.dst == {$default:my-qos_0_0_v6}) &&
tcp && tcp.dst == 8080
```

**Code**:
```go
func generateNetworkQoSMatch(qosState *networkQoSState, rule *GressRule, ipv4Enabled, ipv6Enabled bool) string {
    match := addressSetToMatchString(qosState.SrcAddrSet, trafficDirSource, ipv4Enabled, ipv6Enabled)
    classiferMatchString := rule.Classifier.ToQosMatchString(ipv4Enabled, ipv6Enabled)
    if classiferMatchString != "" {
        match = match + " && " + classiferMatchString
    }
    return match
}
```

### 4. Switch Binding Strategy

The controller binds QoS rules to logical switches based on **topology type**:

#### Layer3 Topology (Default)

- **One logical switch per node**: `{network}_node-{nodeName}`
- **Bind only when source pods exist**: QoS is bound to a switch only if there are matching source pods on that node
- **Dynamic binding**: When last pod is removed, QoS is unbound from the switch

**Why?**: Reduces unnecessary QoS rules on switches without matching pods.

**Code**:
```go
func (nqosState *networkQoSState) configureSourcePod(ctrl *Controller, pod *corev1.Pod, addresses []string) error {
    switchName := ctrl.getLogicalSwitchName(pod.Spec.NodeName)

    val, loaded := nqosState.SwitchRefs.Load(switchName)
    if !loaded {
        // First pod on this switch, bind QoS
        if err := ctrl.addQoSToLogicalSwitch(nqosState, switchName); err != nil {
            return err
        }
    }

    podList := append(val.([]string), fullPodName)
    nqosState.SwitchRefs.Store(switchName, podList)
    return nil
}
```

#### Layer2 / Localnet Topology

- **One logical switch per network**: `{network}_l2switch` or `{network}_localnet`
- **Bind to all switches**: QoS is bound to the single logical switch for the network

**Why?**: There's only one switch, so all pods are on the same switch.

#### User Defined Networks (UDN)

- **Topology determined by UDN spec**: Layer2, Layer3, or Localnet
- **Switch naming**: `{networkName}_node-{nodeName}` or `{networkName}_l2switch`

### 5. Multi-Network Support

The controller supports multiple network types via `spec.networkSelectors`:

| Network Type | Selector Field | Description |
|--------------|----------------|-------------|
| **Default Network** | `networkSelectionType: DefaultNetwork` | Primary cluster network |
| **Primary UDN** | `primaryUserDefinedNetworkSelector` | Primary user defined networks (namespace-scoped) |
| **Secondary UDN** | `secondaryUserDefinedNetworkSelector` | Secondary networks (multi-homed pods) |
| **Cluster UDN** | `clusterUserDefinedNetworkSelector` | Cluster-scoped user defined networks |
| **NAD** | `networkAttachmentDefinitionSelector` | Arbitrary NetworkAttachmentDefinitions |

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: my-qos
  namespace: default
spec:
  # Apply to default network and primary UDNs
  networkSelectors:
  - networkSelectionType: DefaultNetwork
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchLabels:
          tenant: acme
  priority: 50
  egress:
  - dscp: 46
    # ...
```

**Controller Filtering**:
```go
func (c *Controller) networkManagedByMe(networkSelectors crdtypes.NetworkSelectors) (bool, error) {
    // Multi-network disabled or no selectors → default network only
    if c.nadLister == nil || len(networkSelectors) == 0 {
        return c.IsDefault(), nil
    }

    for _, networkSelector := range networkSelectors {
        switch networkSelector.NetworkSelectionType {
        case crdtypes.DefaultNetwork:
            return c.IsDefault(), nil
        case crdtypes.PrimaryUserDefinedNetworks:
            // Check if this controller manages any selected NADs
            // ...
        }
    }
    return false, nil
}
```

### 6. Zone Awareness

The controller only processes **source pods in the local zone**:

**Source Pod Matching**:
```go
if c.isPodScheduledinLocalZone(pod) {
    if matchSource := nqosState.matchSourceSelector(pod); matchSource {
        // Pod's labels match source selector, add to source address set
        err = nqosState.configureSourcePod(c, pod, addresses)
    }
} else {
    // Pod in remote zone, ensure it's not in source
    err = nqosState.removePodFromSource(c, fullPodName, addresses)
}
```

**Destination Pod Matching** (any zone):
```go
// Destination matching works for pods in any zone
return reconcilePodForDestinations(nqosState, namespace, pod, addresses, addressSetMap)
```

**Why?**:
- **Source pods** must be in local zone because QoS is bound to local logical switches
- **Destination pods** can be anywhere because they're just IPs in address sets

---

## Configuration

### NetworkQoS Spec

See [API Reference](#api-reference) for complete spec.

**Key Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `networkSelectors` | NetworkSelectors | No | Networks to apply QoS (default: default network) |
| `podSelector` | LabelSelector | No | Source pods (default: all pods in namespace) |
| `priority` | int (0-100) | Yes | NetworkQoS priority for rule ordering |
| `egress` | []Rule | Yes | Egress rules (max 20) |

### Egress Rule Spec

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `dscp` | int (0-63) | Yes | DSCP marking value |
| `classifier.to` | []Destination | No | Destination selectors (default: all) |
| `classifier.ports` | []Port | No | Protocol/port selectors |
| `bandwidth.rate` | int (kbps) | No | Bandwidth rate limit |
| `bandwidth.burst` | int (kilobits) | No | Bandwidth burst limit |

### Examples

**Example 1: DSCP marking for database traffic**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: database-qos
  namespace: prod
spec:
  priority: 80
  podSelector:
    matchLabels:
      tier: web
  egress:
  - dscp: 46  # EF (Expedited Forwarding)
    classifier:
      to:
      - podSelector:
          matchLabels:
            tier: database
      ports:
      - protocol: TCP
        port: 5432
```

**Example 2: Bandwidth limiting for backup traffic**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: backup-qos
  namespace: prod
spec:
  priority: 20
  podSelector:
    matchLabels:
      app: backup
  egress:
  - dscp: 8  # CS1 (Scavenger)
    bandwidth:
      rate: 10000     # 10 Mbps
      burst: 50000    # 50 Mb
    classifier:
      to:
      - ipBlock:
          cidr: 10.1.0.0/16
```

**Example 3: Multi-destination with protocol matching**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: multi-dest-qos
  namespace: default
spec:
  priority: 50
  egress:
  - dscp: 32  # AF41 (Multimedia Streaming)
    classifier:
      to:
      - ipBlock:
          cidr: 192.168.1.0/24
          except:
          - 192.168.1.1
      - namespaceSelector:
          matchLabels:
            environment: staging
        podSelector:
          matchLabels:
            app: api
      ports:
      - protocol: TCP
        port: 8080
      - protocol: UDP
        port: 8080
```

---

## Testing

### Unit Tests

Located in `go-controller/pkg/ovn/controller/network_qos/network_qos_test.go`.

**Test Coverage**:
- NetworkQoS add/update/delete
- Pod source/destination matching
- Namespace label changes
- Address set creation and cleanup
- QoS match generation
- Priority calculation
- Multi-network selector logic

**Running tests**:
```bash
# All Network QoS tests
make test GINKGO_FOCUS="Network QoS Controller"

# Specific test
go test -v ./go-controller/pkg/ovn/controller/network_qos -run TestNetworkQoS
```

### Integration Tests

Uses libovsdb test harness to verify NBDB operations.

**Test Scenarios**:
1. **Basic QoS Creation**: Verify QoS objects are created in NBDB
2. **Address Set Management**: Verify source/dest address sets are populated
3. **Switch Binding**: Verify QoS rules are bound to correct logical switches
4. **Cleanup**: Verify stale QoS and address sets are deleted
5. **Multi-Rule**: Verify multiple rules with different priorities
6. **Destination Types**: Verify IPBlock, podSelector, namespaceSelector
7. **Bandwidth Policing**: Verify rate/burst are set correctly

### E2E Tests

Located in `test/e2e/`.

**Test Scenarios**:
1. **DSCP Marking**: Verify DSCP is applied to egress traffic
2. **Bandwidth Limiting**: Verify traffic is rate-limited
3. **Destination Matching**: Verify traffic to specific destinations is marked
4. **Pod Selector**: Verify only matching source pods are affected
5. **Multi-Network**: Verify QoS works on UDN and NAD

**Running E2E tests**:
```bash
# All Network QoS E2E tests
make test-e2e GINKGO_FOCUS="Network QoS"
```

---

## Metrics

The controller exposes the following Prometheus metrics on port **9108**:

### Custom Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovn_kubernetes_networkqos_count` | Gauge | `controller` | Number of active NetworkQoS objects |
| `ovn_kubernetes_networkqos_reconcile_duration_milliseconds` | Histogram | `controller` | NetworkQoS reconciliation latency |
| `ovn_kubernetes_networkqos_pod_reconcile_duration_milliseconds` | Histogram | `controller` | Pod reconciliation latency |
| `ovn_kubernetes_networkqos_status_patch_duration_milliseconds` | Histogram | `controller` | Status update latency |
| `ovn_kubernetes_networkqos_ovn_operation_duration_milliseconds` | Histogram | `controller`, `operation` | OVN operation latency (add/remove QoS) |

### Common Controller Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `workqueue_depth` | Gauge | `name` | Work queue depth (networkQoS, nqosNamespaces, nqosPods, nqosNodes) |
| `workqueue_adds_total` | Counter | `name` | Work queue items added |
| `workqueue_retries_total` | Counter | `name` | Work queue retries |

### Example Queries

**Active NetworkQoS count**:
```promql
ovn_kubernetes_networkqos_count{controller="default-network-controller"}
```

**NetworkQoS reconciliation latency (p95)**:
```promql
histogram_quantile(0.95, rate(ovn_kubernetes_networkqos_reconcile_duration_milliseconds_bucket[5m]))
```

**QoS binding rate to switches**:
```promql
rate(ovn_kubernetes_networkqos_ovn_operation_duration_milliseconds_count{operation="add"}[5m])
```

**Pod reconciliation rate**:
```promql
rate(ovn_kubernetes_networkqos_pod_reconcile_duration_milliseconds_count[5m])
```

---

## Troubleshooting

### Scenario 1: NetworkQoS Not Applied to Pods

**Symptoms**:
- NetworkQoS status shows `Ready-In-Zone-{zone}: True`
- Traffic from pods is not DSCP-marked or rate-limited

**Diagnosis**:

1. **Check pod selector**:
   ```bash
   kubectl get networkqos my-qos -n default -o yaml | grep -A 5 podSelector

   # Check if pod labels match
   kubectl get pod my-pod -n default --show-labels
   ```

2. **Check address sets in OVN**:
   ```bash
   # Get source address set name
   ovn-nbctl find Address_Set external_ids:owner_type=NetworkQoS external_ids:object_name=default:my-qos

   # Verify pod IPs are in address set
   ovn-nbctl get Address_Set {uuid} addresses
   ```

3. **Check QoS rules in OVN**:
   ```bash
   # List QoS rules for NetworkQoS
   ovn-nbctl find QoS external_ids:owner_type=NetworkQoS external_ids:object_name=default:my-qos

   # Verify match and action
   ovn-nbctl get QoS {uuid} match action bandwidth
   ```

4. **Check logical switch binding**:
   ```bash
   # Get pod's node
   kubectl get pod my-pod -n default -o jsonpath='{.spec.nodeName}'

   # Check if QoS is bound to switch
   ovn-nbctl get Logical_Switch default_node-{nodeName} qos_rules
   ```

**Resolution**:

- **Pod selector mismatch**: Update NetworkQoS podSelector or pod labels
- **Address set empty**: Check if pods are in local zone (`kubectl get node -o yaml | grep ovn-node-zone-name`)
- **QoS not bound to switch**: Check controller logs for switch binding errors
- **Match incorrect**: Verify destination selectors and protocol/port classifiers

**Prevention**:
- Use `podSelector: {}` to match all pods in namespace
- Test with simple rules first (no destination/port filters)
- Monitor `ovn_kubernetes_networkqos_count` metric

### Scenario 2: Destination Selector Not Working

**Symptoms**:
- Traffic to specific destinations is not marked
- Address sets are empty or missing destination IPs

**Diagnosis**:

1. **Check destination selector syntax**:
   ```bash
   kubectl get networkqos my-qos -n default -o yaml | grep -A 10 "classifier:"
   ```

2. **Check destination address set**:
   ```bash
   # Find destination address set (ruleIndex=0, destIndex=0)
   ovn-nbctl find Address_Set external_ids:owner_type=NetworkQoS \
     external_ids:object_name=default:my-qos \
     external_ids:rule_index=0 \
     external_ids:ip_block_index=0

   # Check addresses
   ovn-nbctl get Address_Set {uuid} addresses
   ```

3. **Check if destination pods exist**:
   ```bash
   # If using podSelector
   kubectl get pods -n default -l tier=database

   # If using namespaceSelector
   kubectl get namespaces -l environment=staging
   kubectl get pods -n staging-namespace
   ```

4. **Check pod IPs in OVN**:
   ```bash
   kubectl get pod my-dest-pod -n default -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'
   ```

**Resolution**:

- **Selector mismatch**: Update destination selector to match existing pods/namespaces
- **Pod not annotated**: Wait for pod to be scheduled and annotated with IPs
- **Namespace doesn't exist**: Create namespace or update namespaceSelector
- **IPBlock typo**: Fix CIDR syntax (e.g., `10.244.0.0/16`)

**Prevention**:
- Test selectors with `kubectl get pods -l <selector>`
- Use IPBlock for external destinations
- Monitor destination address set population

### Scenario 3: Bandwidth Limiting Not Working

**Symptoms**:
- Bandwidth exceeds specified rate limit
- No policing observed in traffic

**Diagnosis**:

1. **Check QoS bandwidth configuration**:
   ```bash
   ovn-nbctl find QoS external_ids:object_name=default:my-qos
   ovn-nbctl get QoS {uuid} bandwidth
   ```

   Expected: `{burst=50000, rate=10000}`

2. **Check if bandwidth is set in spec**:
   ```bash
   kubectl get networkqos my-qos -n default -o jsonpath='{.spec.egress[0].bandwidth}'
   ```

3. **Check OVN OpenFlow rules**:
   ```bash
   # On the node where pod is running
   ovs-ofctl dump-flows br-int table=0 | grep -i meter
   ```

4. **Verify meter table**:
   ```bash
   ovs-ofctl dump-meters br-int
   ```

**Resolution**:

- **Bandwidth not specified**: Add `bandwidth.rate` and `bandwidth.burst` to NetworkQoS spec
- **Rate too high**: OVN has limits on meter values, reduce rate if > 4294967295 kbps
- **OVN version**: Bandwidth policing requires OVN 20.06+
- **Direction issue**: Bandwidth is applied to egress (to-lport direction)

**Prevention**:
- Always specify both `rate` and `burst`
- Test with measurable rate limits (e.g., 1000 kbps)
- Monitor with `iperf3` or similar tools

### Scenario 4: Priority Not Working as Expected

**Symptoms**:
- Lower priority rules are evaluated before higher priority
- Traffic matches wrong rule

**Diagnosis**:

1. **Check NetworkQoS priority**:
   ```bash
   kubectl get networkqos -n default -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.priority}{"\n"}{end}'
   ```

2. **Check OVN QoS priorities**:
   ```bash
   ovn-nbctl find QoS external_ids:owner_type=NetworkQoS | grep priority
   ```

3. **Calculate expected priority**:
   ```
   Expected = 10000 + (NetworkQoS.priority * 10) + ruleIndex
   ```

4. **Check rule order in spec**:
   ```bash
   kubectl get networkqos my-qos -n default -o jsonpath='{.spec.egress[*].dscp}'
   ```

**Resolution**:

- **Priority calculation**: First rule in `spec.egress` gets ruleIndex=0, second gets ruleIndex=1, etc.
- **Rule order**: OVN evaluates higher priority first, so arrange rules in NetworkQoS by specificity (most specific first)
- **Multiple NetworkQoS**: Higher `spec.priority` NetworkQoS is evaluated first

**Prevention**:
- Document rule order in comments
- Use distinct DSCP values per rule to identify which rule matched
- Test with overlapping rules to verify order

### Scenario 5: Stale QoS Rules Not Cleaned Up

**Symptoms**:
- Old QoS rules remain after NetworkQoS is deleted
- Address sets not deleted
- Logical switches have stale qos_rules references

**Diagnosis**:

1. **Check for orphaned QoS rules**:
   ```bash
   ovn-nbctl find QoS external_ids:owner_type=NetworkQoS
   ```

2. **Check for orphaned address sets**:
   ```bash
   ovn-nbctl find Address_Set external_ids:owner_type=NetworkQoS
   ```

3. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | grep -i "network qos"
   ```

4. **Check if controller is running**:
   ```bash
   kubectl get pods -n ovn-kubernetes -l app=ovnkube-node
   ```

**Resolution**:

- **Restart controller**: Delete ovnkube-node pod to restart controller
  ```bash
  kubectl delete pod -n ovn-kubernetes ovnkube-node-{pod}
  ```

- **Manual cleanup**:
  ```bash
  # Remove QoS from logical switch
  ovn-nbctl clear Logical_Switch {switch} qos_rules

  # Delete QoS rules
  ovn-nbctl destroy QoS {uuid}

  # Delete address sets
  ovn-nbctl destroy Address_Set {uuid}
  ```

- **Run repair loop**: Repair runs at controller startup to clean up stale objects

**Prevention**:
- Monitor controller health
- Check for OVN NBDB transaction errors in logs
- Ensure controller has write access to NBDB

---

## Performance

### Resource Requirements

| Component | CPU | Memory | Disk |
|-----------|-----|--------|------|
| **NetworkQoS Controller** (per zone) | 10-50m | 50-200 MB | N/A |
| **NBDB Storage** (per NetworkQoS) | N/A | ~10 KB | ~10 KB |

**Scaling Factors**:
- Number of NetworkQoS objects
- Number of pods matching selectors
- Number of namespaces with matching labels
- Rule count per NetworkQoS (max 20)

### Latency

**NetworkQoS Reconciliation**:
- **Add NetworkQoS**: 50-200ms (depends on pod count)
- **Update NetworkQoS**: 100-500ms (resync all pods)
- **Delete NetworkQoS**: 50-100ms (cleanup)

**Pod Reconciliation**:
- **Pod add**: 5-20ms (determine affected NetworkQoSes)
- **Pod update**: 5-20ms (label/IP changes)
- **Pod delete**: 5-20ms (remove from address sets)

**OVN Operations**:
- **QoS creation**: 10-50ms (libovsdb transaction)
- **Address set update**: 5-20ms (add/remove IPs)
- **Switch binding**: 10-30ms (update qos_rules)

### Throughput

**Steady State** (no changes):
- No reconciliation (event-driven)

**Pod Churn**:
- 100 pods/sec → ~2 CPU cores (determining affected NetworkQoSes)
- 1000 pods/sec → ~20 CPU cores

**NetworkQoS Creation**:
- 10 NetworkQoS/sec → ~500ms per NetworkQoS (sequential)
- Parallelism: Per-zone, per-NetworkQoS (independent)

### Scalability Limits

| Resource | Soft Limit | Hard Limit | Notes |
|----------|------------|------------|-------|
| **NetworkQoS per namespace** | 10 | 1000 | CRD has no limit, but impacts reconciliation time |
| **Rules per NetworkQoS** | 10 | 20 | Validated by CRD |
| **Pods matching podSelector** | 1000 | 10000 | Affects address set size |
| **Destination selectors per rule** | 5 | 100 | Creates address sets |
| **Total QoS rules in OVN** | 1000 | 10000 | Affects OVN performance |

### Optimization Strategies

1. **Limit pod selectors**: Use broader selectors to reduce address set updates
2. **Consolidate rules**: Combine similar rules into one NetworkQoS with higher priority
3. **Use IPBlock for external destinations**: Avoid pod selector overhead
4. **Monitor queue depth**: High queue depth indicates slow reconciliation

---

## Interconnect Mode Specifics

### Database Scope

In **Interconnect Mode** (default), the Network QoS controller operates on:

- **NBDB**: **Per-zone** (local standalone database)
- **SBDB**: **Global** (shared across all zones)

**Impact**:
- QoS rules are **zone-local** (not replicated to other zones)
- Each zone controller independently manages QoS for pods in its zone
- Status is **per-zone** (`Ready-In-Zone-{zone}` condition)

### NBDB Operations

The controller performs the following NBDB operations:

1. **Create/Update QoS**:
   ```go
   ops, err := libovsdbops.CreateOrUpdateQoSesOps(c.nbClient, ops, qoses...)
   _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
   ```

2. **Bind QoS to Logical Switch**:
   ```go
   ops, err := libovsdbops.AddQoSesToLogicalSwitchOps(c.nbClient, ops, switchName, newQoSes...)
   _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
   ```

3. **Create/Update Address Sets**:
   ```go
   as, err := addressSetFactory.EnsureAddressSet(dbIDs)
   err = as.AddAddresses(addresses)
   ```

4. **Delete QoS**:
   ```go
   ops, err := libovsdbops.DeleteQoSesOps(c.nbClient, nil, qoses...)
   _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
   ```

5. **Delete Address Sets**:
   ```go
   ops, err := libovsdbops.DeleteAddressSetsOps(c.nbClient, nil, staleAddressSets...)
   _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
   ```

### Multi-Zone Coordination

**No coordination needed**:
- Each zone controller processes pods in its zone independently
- QoS rules are local to the zone
- Address sets contain only local pod IPs for source, but can contain remote pod IPs for destinations

**Status Aggregation** (application level):
- Each zone updates its own condition: `Ready-In-Zone-zone1`, `Ready-In-Zone-zone2`, etc.
- Application monitors all zone conditions to determine overall readiness

---

## Code-Level Details

### Data Structures

**networkQoSState** (cache entry):
```go
type networkQoSState struct {
    sync.RWMutex
    name      string
    namespace string

    SrcAddrSet  addressset.AddressSet       // Source pod IPs
    Pods        sync.Map                     // pods name -> ips in srcAddrSet
    SwitchRefs  sync.Map                     // switch name -> list of source pods
    PodSelector labels.Selector              // Source pod selector

    EgressRules []*GressRule                 // Egress rules
}
```

**GressRule**:
```go
type GressRule struct {
    Priority   int                // OVN QoS priority
    Dscp       int                // DSCP marking value (0-63)
    Classifier *Classifier        // Destination and protocol/port selectors
    Rate       *int               // Bandwidth rate (kbps)
    Burst      *int               // Bandwidth burst (kilobits)
}
```

**Classifier**:
```go
type Classifier struct {
    Destinations []*Destination                // Destination selectors
    Ports        []*networkqosv1alpha1.Port    // Protocol/port selectors
}
```

**Destination**:
```go
type Destination struct {
    IpBlock           *knet.IPBlock          // CIDR destination
    DestAddrSet       addressset.AddressSet  // Destination pod IPs
    PodSelector       labels.Selector        // Destination pod selector
    Pods              sync.Map               // pods name -> ips in destAddrSet
    NamespaceSelector labels.Selector        // Destination namespace selector
}
```

### Key Methods

**Controller.syncNetworkQoS** (main reconciliation):
```go
func (c *Controller) syncNetworkQoS(key string) error {
    // 1. Get NetworkQoS from lister
    nqos, err := c.nqosLister.NetworkQoSes(nqosNamespace).Get(nqosName)

    // 2. Handle deletion
    if nqos == nil || !nqos.DeletionTimestamp.IsZero() {
        return c.clearNetworkQos(nqosNamespace, nqosName)
    }

    // 3. Check if network is managed by this controller
    if networkManagedByMe, err := c.networkManagedByMe(nqos.Spec.NetworkSelectors); !networkManagedByMe {
        return c.clearNetworkQos(nqos.Namespace, nqos.Name)
    }

    // 4. Ensure NetworkQoS (create/update)
    if err := c.ensureNetworkQos(nqos); err != nil {
        c.updateNQOSStatusToNotReady(nqos.Namespace, nqos.Name, "failed to reconcile", err)
        return err
    }

    return nil
}
```

**Controller.ensureNetworkQos** (reconcile logic):
```go
func (c *Controller) ensureNetworkQos(nqos *networkqosapi.NetworkQoS) error {
    // 1. Parse selectors and create desired state
    desiredNQOSState := &networkQoSState{...}

    // 2. Initialize address sets
    if err := desiredNQOSState.initAddressSets(c.addressSetFactory, c.controllerName); err != nil {
        return err
    }

    // 3. Resync pods (populate address sets)
    if err := c.resyncPods(desiredNQOSState); err != nil {
        return err
    }

    // 4. Cleanup stale OVN objects
    if err := c.cleanupStaleOvnObjects(desiredNQOSState); err != nil {
        return err
    }

    // 5. Update cache and status
    c.nqosCache.Store(key, desiredNQOSState)
    return c.updateNQOSStatusToReady(nqos.Namespace, nqos.Name)
}
```

**Controller.resyncPods** (populate address sets):
```go
func (c *Controller) resyncPods(nqosState *networkQoSState) error {
    pods, err := c.nqosPodLister.List(labels.Everything())

    addressSetMap := map[string]sets.Set[string]{}
    for _, pod := range pods {
        // Skip host network pods and deleting pods
        if pod.Spec.HostNetwork || pod.DeletionTimestamp != nil {
            continue
        }

        // Get namespace (for destination matching)
        ns, err := c.nqosNamespaceLister.Get(pod.Namespace)

        // Set pod for NetworkQoS (source + destination matching)
        if err := c.setPodForNQOS(pod, nqosState, ns, addressSetMap); err != nil {
            return err
        }
    }

    // Cleanup stale addresses from address sets
    return nqosState.cleanupStaleAddresses(addressSetMap)
}
```

**Controller.setPodForNQOS** (match pod to source/destination):
```go
func (c *Controller) setPodForNQOS(pod *corev1.Pod, nqosState *networkQoSState, namespace *corev1.Namespace, addressSetMap map[string]sets.Set[string]) error {
    // Get pod addresses
    addresses, err := getPodAddresses(pod, c.NetInfo, c.podNetworkResolver())

    // Source matching (only for pods in local zone)
    if c.isPodScheduledinLocalZone(pod) {
        if matchSource := nqosState.matchSourceSelector(pod); matchSource {
            // Add pod to source address set and bind QoS to switch
            err = nqosState.configureSourcePod(c, pod, addresses)
        } else {
            // Remove pod from source
            err = nqosState.removePodFromSource(c, fullPodName, addresses)
        }
    }

    // Destination matching (for all pods)
    return reconcilePodForDestinations(nqosState, namespace, pod, addresses, addressSetMap)
}
```

**Controller.addQoSToLogicalSwitch** (create QoS and bind to switch):
```go
func (c *Controller) addQoSToLogicalSwitch(qosState *networkQoSState, switchName string) error {
    // 1. Find logical switch
    lsw, err := c.findLogicalSwitch(switchName)

    // 2. Construct QoS objects
    qoses := []*nbdb.QoS{}
    ipv4Enabled, ipv6Enabled := c.IPMode()
    for index, rule := range qosState.EgressRules {
        qos := &nbdb.QoS{
            Action:      map[string]int{nbdb.QoSActionDSCP: rule.Dscp},
            Bandwidth:   map[string]int{},
            Direction:   nbdb.QoSDirectionToLport,
            ExternalIDs: dbIDs.GetExternalIDs(),
            Match:       generateNetworkQoSMatch(qosState, rule, ipv4Enabled, ipv6Enabled),
            Priority:    rule.Priority,
        }
        if rule.Rate != nil && *rule.Rate > 0 {
            qos.Bandwidth[nbdb.QoSBandwidthRate] = *rule.Rate
        }
        if rule.Burst != nil && *rule.Burst > 0 {
            qos.Bandwidth[nbdb.QoSBandwidthBurst] = *rule.Burst
        }
        qoses = append(qoses, qos)
    }

    // 3. Create/update QoS objects
    ops, err := libovsdbops.CreateOrUpdateQoSesOps(c.nbClient, ops, qoses...)

    // 4. Bind QoS to logical switch (if not already bound)
    newQoSes := []*nbdb.QoS{}
    for _, qos := range qoses {
        if !slices.Contains(lsw.QOSRules, qos.UUID) {
            newQoSes = append(newQoSes, qos)
        }
    }
    if len(newQoSes) > 0 {
        ops, err = libovsdbops.AddQoSesToLogicalSwitchOps(c.nbClient, ops, switchName, newQoSes...)
    }

    // 5. Execute transaction
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    return err
}
```

### Event Handlers

**onNQOSAdd/Update/Delete**:
```go
func (c *Controller) onNQOSAdd(obj any) {
    key, _ := cache.MetaNamespaceKeyFunc(obj)
    c.nqosQueue.Add(key)
}

func (c *Controller) onNQOSUpdate(oldObj, newObj any) {
    oldNQOS := oldObj.(*networkqosapi.NetworkQoS)
    newNQOS := newObj.(*networkqosapi.NetworkQoS)

    // Skip resync and objects marked for deletion
    if oldNQOS.ResourceVersion == newNQOS.ResourceVersion || !newNQOS.GetDeletionTimestamp().IsZero() {
        return
    }

    // Only process if spec changed
    if reflect.DeepEqual(oldNQOS.Spec, newNQOS.Spec) {
        return
    }

    key, _ := cache.MetaNamespaceKeyFunc(newObj)
    c.nqosQueue.Add(key)
}

func (c *Controller) onNQOSDelete(obj interface{}) {
    key, _ := cache.MetaNamespaceKeyFunc(obj)
    c.nqosQueue.Add(key)
}
```

**onNQOSPodAdd/Update/Delete**:
```go
func (c *Controller) onNQOSPodUpdate(oldObj, newObj interface{}) {
    oldPod := oldObj.(*corev1.Pod)
    newPod := newObj.(*corev1.Pod)

    // Skip resync and deleting pods
    if oldPod.ResourceVersion == newPod.ResourceVersion || !newPod.GetDeletionTimestamp().IsZero() {
        return
    }

    // Only process if labels or IPs changed
    oldPodLabels := labels.Set(oldPod.Labels)
    newPodLabels := labels.Set(newPod.Labels)
    oldPodIPs, _ := util.GetPodIPsOfNetwork(oldPod, c.NetInfo, resolver)
    newPodIPs, _ := util.GetPodIPsOfNetwork(newPod, c.NetInfo, resolver)

    if labels.Equals(oldPodLabels, newPodLabels) && len(oldPodIPs) == len(newPodIPs) {
        return
    }

    c.nqosPodQueue.Add(newEventData(oldPod, newPod))
}
```

**onNQOSNamespaceUpdate**:
```go
func (c *Controller) onNQOSNamespaceUpdate(oldObj, newObj interface{}) {
    oldNamespace := oldObj.(*corev1.Namespace)
    newNamespace := newObj.(*corev1.Namespace)

    // Skip if labels haven't changed
    oldNamespaceLabels := labels.Set(oldNamespace.Labels)
    newNamespaceLabels := labels.Set(newNamespace.Labels)
    if labels.Equals(oldNamespaceLabels, newNamespaceLabels) {
        return
    }

    c.nqosNamespaceQueue.Add(newEventData(oldNamespace, newNamespace))
}
```

---

## API Reference

### NetworkQoS

**Group**: `k8s.ovn.org`
**Version**: `v1alpha1`
**Kind**: `NetworkQoS`
**Scope**: Namespaced

#### Spec

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `networkSelectors` | []NetworkSelector | No | Default network | Networks to apply QoS |
| `podSelector` | LabelSelector | No | All pods | Source pod selector |
| `priority` | int | Yes | - | NetworkQoS priority (0-100) |
| `egress` | []Rule | Yes | - | Egress rules (max 20) |

#### NetworkSelector

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `networkSelectionType` | string | Yes | `DefaultNetwork`, `PrimaryUserDefinedNetworks`, `SecondaryUserDefinedNetworks`, `ClusterUserDefinedNetworks`, `NetworkAttachmentDefinitions` |
| `primaryUserDefinedNetworkSelector` | NetworkSelector | Conditional | Required if type is `PrimaryUserDefinedNetworks` |
| `secondaryUserDefinedNetworkSelector` | NetworkSelector | Conditional | Required if type is `SecondaryUserDefinedNetworks` |
| `clusterUserDefinedNetworkSelector` | NetworkSelector | Conditional | Required if type is `ClusterUserDefinedNetworks` |
| `networkAttachmentDefinitionSelector` | NetworkSelector | Conditional | Required if type is `NetworkAttachmentDefinitions` |

#### Rule

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `dscp` | int | Yes | - | DSCP marking value (0-63) |
| `classifier` | Classifier | No | Match all | Traffic classifier |
| `bandwidth` | Bandwidth | No | No limit | Bandwidth policing |

#### Classifier

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `to` | []Destination | No | All destinations | Destination selectors |
| `ports` | []Port | No | All protocols/ports | Protocol/port selectors |

#### Destination

**Exactly one of** `ipBlock`, `podSelector`, or `namespaceSelector` **must be set**.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `ipBlock` | IPBlock | No | CIDR destination |
| `podSelector` | LabelSelector | No | Pod selector (with optional namespaceSelector) |
| `namespaceSelector` | LabelSelector | No | Namespace selector (with optional podSelector) |

#### IPBlock

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `cidr` | string | Yes | CIDR (e.g., `10.244.0.0/16`) |
| `except` | []string | No | Exception CIDRs |

#### Port

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `protocol` | string | Yes | `TCP`, `UDP`, or `SCTP` |
| `port` | int | No | Port number (1-65535) |

#### Bandwidth

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `rate` | int | No | Rate limit in kbps (1-4294967295) |
| `burst` | int | No | Burst limit in kilobits (1-4294967295) |

#### Status

| Field | Type | Description |
|-------|------|-------------|
| `status` | string | Overall status message |
| `conditions` | []Condition | Per-zone readiness conditions |

#### Condition

| Field | Type | Description |
|-------|------|-------------|
| `type` | string | `Ready-In-Zone-{zone}` |
| `status` | string | `True` or `False` |
| `reason` | string | `Success` or `Failed` |
| `message` | string | Details or error message |
| `lastTransitionTime` | Time | Last status change time |

### Examples

**Example 1: VoIP Traffic (High Priority DSCP)**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: voip-qos
  namespace: communications
spec:
  priority: 90
  podSelector:
    matchLabels:
      app: voip-client
  egress:
  - dscp: 46  # EF (Expedited Forwarding) for voice
    classifier:
      to:
      - podSelector:
          matchLabels:
            app: voip-server
      ports:
      - protocol: UDP
        port: 5060  # SIP signaling
      - protocol: UDP
        port: 5061  # SIP over TLS
```

**Example 2: Database Traffic with Bandwidth Limit**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: db-qos
  namespace: prod
spec:
  priority: 70
  podSelector:
    matchLabels:
      tier: web
  egress:
  - dscp: 34  # AF41 (Assured Forwarding)
    bandwidth:
      rate: 100000   # 100 Mbps
      burst: 500000  # 500 Mb
    classifier:
      to:
      - namespaceSelector:
          matchLabels:
            environment: prod
        podSelector:
          matchLabels:
            tier: database
      ports:
      - protocol: TCP
        port: 5432
```

**Example 3: External API (IPBlock Destination)**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: external-api-qos
  namespace: default
spec:
  priority: 50
  egress:
  - dscp: 26  # AF31
    classifier:
      to:
      - ipBlock:
          cidr: 192.0.2.0/24
          except:
          - 192.0.2.1  # Exclude gateway
      ports:
      - protocol: TCP
        port: 443
```

**Example 4: Multi-Network QoS (UDN)**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: tenant-qos
  namespace: tenant-a
spec:
  networkSelectors:
  - networkSelectionType: PrimaryUserDefinedNetworks
    primaryUserDefinedNetworkSelector:
      namespaceSelector:
        matchLabels:
          tenant: tenant-a
  priority: 60
  egress:
  - dscp: 40
    bandwidth:
      rate: 50000
      burst: 250000
```

**Example 5: All Namespace Traffic (No Pod Selector)**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: namespace-default-qos
  namespace: prod
spec:
  priority: 10
  # No podSelector → applies to all pods in namespace
  egress:
  - dscp: 0  # Best effort
    bandwidth:
      rate: 10000    # 10 Mbps per pod
      burst: 50000   # 50 Mb
```

---

## Related Documentation

### Controllers

- **Default Network Controller** - Creates logical switches for QoS binding
- **Network Policy Controller** - Shares namespace address sets
- **Services Controller** - Independent (no interaction)
- **EgressQoS Controller** - Similar but namespace-scoped, different priority range

### Architecture

- **C3: OVN Controller Component** - [diagram](../../architecture/c4/components/ovn-controller.md)
- **C2: Container Diagram** - [overview](../../architecture/c4/container.md)

### CRDs

- **NetworkQoS** - This controller's primary resource
- **UserDefinedNetwork** - For multi-network QoS
- **NetworkAttachmentDefinition** - For multi-network QoS

### External Documentation

- **OVN QoS**: https://www.ovn.org/support/dist-docs/ovn-nb.5.html (search for `QoS`)
- **DSCP Values**: https://tools.ietf.org/html/rfc2474
- **Kubernetes NetworkPolicy**: https://kubernetes.io/docs/concepts/services-networking/network-policies/

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Network QoS Controller documentation |

---

**Status**: Production
**Maintained by**: OVN-Kubernetes Team
