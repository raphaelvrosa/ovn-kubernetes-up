# Network QoS Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Scope**: Per-zone
> **API Version**: k8s.ovn.org/v1alpha1
> **Status**: Production

---

## Overview

The **Network QoS Controller** provides **DSCP marking** and **bandwidth policing** for pod egress traffic based on **destination**, **protocol**, and **port** classifiers.

A NetworkQoS object is namespace-scoped and several objects may exist in the same namespace. Each one provides:
- **Pod-level source selection** via podSelector
- **Flexible destination matching** (CIDR, pod/namespace selectors)
- **Protocol/port classification** (TCP/UDP/SCTP with specific ports)
- **Per-rule bandwidth limits** (rate in kbps, burst in kilobits)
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
| **Scope** | One instance per network controller (default network, and each Layer3/Layer2/Localnet user defined network) on each node |
| **Feature flag** | `--enable-network-qos` (`OVNKubernetesFeature.EnableNetworkQoS`) |
| **Leader Election** | No (each node's instance operates independently) |

### API Versions

- **NetworkQoS**: `k8s.ovn.org/v1alpha1` (CRD, namespace-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/network_qos/network_qos_controller.go` | Main controller initialization and event handlers |
| `go-controller/pkg/ovn/controller/network_qos/network_qos.go` | NetworkQoS reconciliation logic |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_pod.go` | Pod event handling |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_namespace.go` | Namespace event handling |
| `go-controller/pkg/ovn/controller/network_qos/network_qos_ovnnb.go` | OVN NBDB operations (QoS, Address_Set) |
| `go-controller/pkg/ovn/controller/network_qos/types.go` | Data structures and state management |
| `go-controller/pkg/ovn/controller/network_qos/utils.go` | Helper functions (match generation) |
| `go-controller/pkg/ovn/controller/network_qos/repair.go` | Startup repair and reconciliation |
| `go-controller/pkg/ovn/controller/network_qos/metrics.go` | Prometheus metrics |
| `go-controller/pkg/crd/networkqos/v1alpha1/types.go` | NetworkQoS CRD type definitions |

### Startup

Each network controller calls `newNetworkQoSController()` (`go-controller/pkg/ovn/base_network_controller.go`) when `EnableNetworkQoS` is set and then runs the controller with one worker per queue (`Run(1, stopCh)`). `Run` waits for the NetworkQoS, Namespace, Pod (and, with multi-network enabled, NAD) informer caches, calls `repairNetworkQoSes()`, and only then starts the workers.

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph "ovnkube-controller (per network controller)"
        NQC[Network QoS Controller]
        NQ[nqosQueue]
        NSQ[nqosNamespaceQueue]
        PQ[nqosPodQueue]
    end

    subgraph "Kubernetes API"
        NQOS[NetworkQoS CRD]
        NS[Namespace]
        POD[Pod]
        NAD[NetworkAttachmentDefinition]
    end

    subgraph "OVN NBDB"
        QOS[QoS]
        AS[Address_Set]
        LSW[Logical_Switch]
    end

    NQOS -->|events| NQ
    NS -->|events| NSQ
    POD -->|events| PQ
    NSQ -->|enqueue affected NetworkQoS| NQ
    PQ -->|enqueue affected NetworkQoS| NQ
    NQ --> NQC
    NQC -->|lists| NAD

    NQC -->|creates/updates| QOS
    NQC -->|creates/updates| AS
    NQC -->|adds QoS to qos_rules| LSW

    style NQC fill:#326CE5,stroke:#FFF,color:#FFF
```

### Watches

The controller registers event handlers on three informers, each feeding its own work queue. Namespace and Pod events never touch OVN directly; their workers only work out which NetworkQoS objects are affected and add those keys to the NetworkQoS queue.

| Queue | Watches | Triggers |
|-------|---------|----------|
| `networkQoS` | NetworkQoS CRD | Add, delete, and updates that change `spec` |
| `nqosNamespaces` | Namespace | Add, delete, and label changes |
| `nqosPods` | Pod | Add, delete, and updates that change labels, the pod's IPs on this network, or completed state. Host-network pods are ignored |

NetworkAttachmentDefinitions are not watched for events; the NAD lister is only consulted to resolve `spec.networkSelectors`. There is no Node watch.

Namespace and Pod handlers return early while no NetworkQoS object exists (`hasNetworkQoS()`); pods that were skipped this way are picked up by `resyncPods` when the first NetworkQoS reconciles.

### Manages

The controller manages the following resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **QoS** | Per-rule | DSCP marking and bandwidth policing in OVN |
| **Address_Set** | One source set per NetworkQoS, one per destination that uses a pod/namespace selector | Source and destination IP sets for QoS match |
| **Logical_Switch.qos_rules** | Per-switch | Binds QoS rules to logical switches |
| **NetworkQoS.Status.Conditions** | Per node | `Ready-In-Zone-<nodeName>` condition, applied with the node name as field manager |

### Dependencies

**Upstream** (depends on):
- **Kubernetes API Server** - NetworkQoS CRD, Namespace, Pod, NAD
- **OVN NBDB** - Logical switches must exist

**Downstream** (consumed by):
- **OVN Northd** - Converts QoS rows to logical flows
- **ovn-controller** - Programs the resulting OpenFlow flows and meters
- **cluster-manager status manager** - Aggregates the per-node conditions into `status.status`

---

## Reconciliation Logic

### NetworkQoS Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> Dequeue: NetworkQoS key
    Dequeue --> Validate: Lock key, get NetworkQoS from lister
    Validate --> CheckNetwork: NetworkQoS exists
    CheckNetwork --> ParseSpec: Network managed by this controller
    ParseSpec --> InitAddressSets: Build desired state from spec
    InitAddressSets --> ResyncPods: Ensure source/dest address sets
    ResyncPods --> CleanupStale: Fill address sets, create QoS and bind to switches of local source pods
    CleanupStale --> UpdateStatus: Remove stale QoS bindings and address sets
    UpdateStatus --> [*]: Apply Ready-In-Zone condition

    Validate --> Delete: NetworkQoS deleted
    CheckNetwork --> Delete: Network not managed
    Delete --> RemoveQoS: Unbind and delete QoS rows
    RemoveQoS --> RemoveAddressSets: Delete address sets
    RemoveAddressSets --> [*]: Remove from cache
```

### Algorithm

1. **NetworkQoS Event**:
   - Dequeue NetworkQoS `namespace/name` key from the queue
   - Lock the key in `nqosCache`
   - Fetch NetworkQoS from lister

2. **Validation** (`syncNetworkQoS`):
   - If the NetworkQoS is gone or being deleted → `clearNetworkQos` (step 7)
   - `networkManagedByMe(spec.networkSelectors)` decides whether this network controller handles the object
   - If the network is not managed by this controller → `clearNetworkQos`

3. **Spec Parsing** (`ensureNetworkQos`):
   - `spec.podSelector` → source pod selector (left nil when empty, which matches every pod in the namespace)
   - `spec.egress[].classifier.to[]` → destinations; a destination with both `ipBlock` and a pod/namespace selector is rejected
   - `spec.egress[].classifier.ports[]` → protocol/port classifiers
   - Each rule gets priority `10000 + spec.priority * 10 + ruleIndex`

4. **Address Set Initialization** (`initAddressSets`):
   - **Source address set**: always ensured, one per NetworkQoS (rule index `src`, ip-block index `0`)
   - **Destination address sets**: one for each destination that has a pod or namespace selector; `ipBlock` destinations and destinations without selectors get none

5. **Pod Resync** (`resyncPods` → `setPodForNQOS`):
   - List all pods from the informer; skip host-network pods, pods being deleted, and pods whose namespace is missing or terminating
   - Skip pods that have no addresses on this network yet
   - **Source matching**: only for pods scheduled on this controller's node (`pod.Spec.NodeName == nodeName`). If the pod is in the NetworkQoS namespace and matches the pod selector:
     - Add pod IPs to the source address set
     - Determine the pod's logical switch
     - If this is the first source pod seen on that switch, call `addQoSToLogicalSwitch`, which creates or updates one QoS row per egress rule and adds them to `Logical_Switch.qos_rules` in a single transaction
   - Pods that no longer match, or are on another node, are removed from the source address set
   - **Destination matching** (pods on any node): for each selector-based destination, add or remove the pod's IPs
   - Finally remove addresses from the address sets that no listed pod contributed

   QoS rows are therefore only created once at least one local source pod exists. Each QoS row has:
     - **Priority**: `10000 + spec.priority * 10 + ruleIndex`
     - **Direction**: `to-lport`
     - **Match**: source address set match, plus the classifier's destination and protocol/port match when present
     - **Action**: `dscp` (0-63)
     - **Bandwidth**: `rate` (kbps) and `burst` (kilobits) when greater than zero

6. **Cleanup** (`cleanupStaleOvnObjects`):
   - Find QoS rows owned by this NetworkQoS and the switches that reference them
   - Remove from a switch any row whose rule index is no longer within `len(spec.egress)`, and any row on a switch that no longer has source pods in the new state
   - Delete address sets owned by this NetworkQoS that the new state does not use
   - Store the new state in `nqosCache`

7. **Deletion** (`clearNetworkQos` → `deleteByName`):
   - Find QoS rows by owner controller, owner type `NetworkQoS` and name `<namespace>:<name>`
   - Remove them from every logical switch that references them, then delete them
   - Delete the address sets with the same owner and name

8. **Status Update**:
   - Server-side apply of condition type `Ready-In-Zone-<nodeName>` on the NetworkQoS status, with the node name as field manager
   - `True` / reason `Success` on success, `False` / reason `Failed` with the error in the message on failure
   - The cluster-manager status manager turns these conditions into `status.status` (`NetworkQoS Destinations applied` or `NetworkQoS Destinations not correctly applied`)

### Pod Event Handling

When a pod event is dequeued (`syncNetworkQoSPod` → `getNetworkQosForPodChange`), every NetworkQoS in the informer is checked and enqueued if:

- the pod is in the NetworkQoS namespace and matches `spec.podSelector` (source), or
- the pod matches a pod/namespace selector of any egress destination, or
- on update, the label change flips whether the pod matches the source selector or any destination pod selector.

If the pod's namespace is already gone, all NetworkQoS objects are enqueued so stale addresses are removed. The NetworkQoS reconciliation then resyncs all pods.

### Namespace Event Handling

When a namespace event is dequeued (`syncNetworkQoSNamespace` → `getNetworkQosForNamespaceChange`), a NetworkQoS is enqueued if:

- the namespace matches the namespace selector of one of its `networkSelectors`, or a label change flips that match, or
- the namespace matches the `namespaceSelector` of an egress destination (a destination without a namespace selector matches every namespace), or a label change flips that match.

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

**Evaluation Order** (higher OVN priority wins):
1. NetworkQoS with higher `spec.priority`
2. Within the same NetworkQoS, later rules (higher index) take precedence over earlier ones

Two NetworkQoS objects with the same `spec.priority` produce rows with equal OVN priorities; the controller does not order them.

**Code**:
```go
func getQoSRulePriority(qosPriority, ruleIndex int) int {
    return 10000 + qosPriority*10 + ruleIndex
}
```

### 2. Address Set Management

Address sets store source and destination IP addresses. They are created through the address set factory, so the `Address_Set.name` in NBDB is a hash (`a<number>`); the identifying data is in `external_ids`:

| external_ids key | Value |
|------------------|-------|
| `k8s.ovn.org/owner-controller` | controller name, e.g. `default-network-controller` |
| `k8s.ovn.org/owner-type` | `NetworkQoS` |
| `k8s.ovn.org/name` | `<namespace>:<nqosName>` |
| `rule-index` | `src` for the source set, otherwise the egress rule index |
| `ip-block-index` | `0` for the source set, otherwise the index of the destination within `classifier.to` |
| `ip-family` | `v4` or `v6` |

#### Source Address Set

One source address set is always created per NetworkQoS, whether or not `podSelector` is set. It contains the IPs of pods that are in the NetworkQoS namespace, match `podSelector` (an empty selector matches all), and are scheduled on this controller's node. The namespace address set is not reused.

#### Destination Address Sets

One per egress destination that has a `podSelector` and/or `namespaceSelector`. It contains the IPs of matching pods on any node:

- both selectors: pods matching `podSelector` in namespaces matching `namespaceSelector`
- only `podSelector`: matching pods in the NetworkQoS namespace
- only `namespaceSelector`: all pods in matching namespaces

**Code**:
```go
func GetNetworkQoSAddrSetDbIDs(nqosNamespace, nqosName, ruleIndex, ipBlockIndex, controller string) *libovsdbops.DbObjectIDs {
    return libovsdbops.NewDbObjectIDs(libovsdbops.AddressSetNetworkQoS, controller,
        map[libovsdbops.ExternalIDKey]string{
            libovsdbops.ObjectNameKey: joinMetaNamespaceAndName(nqosNamespace, nqosName, ":"),
            // rule index is the unique id for address set within given objectName
            libovsdbops.RuleIndex:       ruleIndex,
            libovsdbops.IpBlockIndexKey: ipBlockIndex,
        })
}
```

### 3. QoS Match Generation

The OVN QoS `match` field determines which traffic is affected:

`$a<v4>` / `$a<v6>` below stand for the hashed address set names.

**Source Match** (always present; only the enabled IP families are emitted):
```
(ip4.src == {$a<v4>} || ip6.src == {$a<v6>})   // dual-stack
ip4.src == {$a<v4>}                             // IPv4 only
```

**Destination Match** (per destination; several destinations are joined with `||`):

**IPBlock** (`ip6.dst` for an IPv6 CIDR):
```
ip4.dst == 10.244.0.0/16
ip4.dst == 10.244.0.0/16 && ip4.dst != {10.244.0.0,10.244.0.255}   // with except
```

**Pod/Namespace Selector**:
```
(ip4.dst == {$a<v4>} || ip6.dst == {$a<v6>})
```

**Destination entry with neither ipBlock nor selectors**:
```
ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0
```

When `classifier.to` is empty no destination term is added at all.

**Protocol/Port Match** (ports are grouped by lower-cased protocol, protocols sorted alphabetically):
```
tcp && tcp.dst == 8080
udp && udp.dst == {53,5353}
tcp                                               // protocol without port
((tcp && tcp.dst == 8080) || (udp && udp.dst == 53))  // multiple protocols
```

The combined destination term is wrapped in an extra pair of parentheses whenever it contains `||`.

**Full Example** (IPv4 only, one selector destination, one port):
```
ip4.src == {$a<src-v4>} && ip4.dst == {$a<dst-v4>} && tcp && tcp.dst == 8080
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

#### Layer3 Topology (default network and Layer3 UDNs)

- **One logical switch per node**: the node name for the default network, the network-scoped node switch name for a UDN
- **Bind only when source pods exist**: the QoS rows are created and added to the switch when the first matching source pod is seen on it
- **Unbind when empty**: when the last source pod is removed, the rows are removed from the switch's `qos_rules`

Because source pods are limited to the controller's own node, in practice each ovnkube-controller binds QoS to its own node switch.

**Code**:
```go
func (nqosState *networkQoSState) configureSourcePod(ctrl *Controller, pod *corev1.Pod, addresses []string) error {
    fullPodName := joinMetaNamespaceAndName(pod.Namespace, pod.Name)
    // ... drop addresses the pod no longer holds, then:
    if err := nqosState.SrcAddrSet.AddAddresses(addresses); err != nil {
        // ...
    }
    nqosState.Pods.Store(fullPodName, addresses)
    switchName := ctrl.getLogicalSwitchName(pod.Spec.NodeName)
    // ...
    podList := []string{}
    val, loaded := nqosState.SwitchRefs.Load(switchName)
    if loaded {
        podList = val.([]string)
    }

    if !loaded {
        // first source pod on this switch: create the QoS rows and bind them
        if err := ctrl.addQoSToLogicalSwitch(nqosState, switchName); err != nil {
            return err
        }
    }

    podList = append(podList, fullPodName)
    nqosState.SwitchRefs.Store(switchName, podList)
    return nil
}
```

#### Layer2 / Localnet Topology

- **One logical switch per network**: the network-scoped name of `ovn_layer2_switch` or `ovn_localnet_switch`
- QoS rows are added to that switch when the first local source pod is seen
- `removeZeroQoSNodes` only unbinds for Layer3 topology; on Layer2/Localnet the rows stay on the shared switch until the NetworkQoS is deleted or cleaned up as stale

QoS rows created by a user defined network controller also carry `k8s.ovn.org/network=<networkName>` in `external_ids`.

### 5. Multi-Network Support

`spec.networkSelectors` selects the networks the NetworkQoS applies to. It is immutable, and the CRD validation only admits two selection types:

| `networkSelectionType` | Selector Field | Description |
|------------------------|----------------|-------------|
| `ClusterUserDefinedNetworks` | `clusterUserDefinedNetworkSelector.networkSelector` | NADs matching the label selector that are owned by a ClusterUserDefinedNetwork |
| `NetworkAttachmentDefinitions` | `networkAttachmentDefinitionSelector` (`namespaceSelector`, `networkSelector`) | NADs matching the selectors |

With no `networkSelectors` the NetworkQoS applies to the default network. `networkManagedByMe` also has branches for `DefaultNetwork`, `PrimaryUserDefinedNetworks` and `SecondaryUserDefinedNetworks`, but the CRD's CEL rule rejects those types at admission.

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: my-qos
  namespace: default
spec:
  networkSelectors:
  - networkSelectionType: NetworkAttachmentDefinitions
    networkAttachmentDefinitionSelector:
      namespaceSelector:
        matchLabels:
          tenant: acme
      networkSelector:
        matchLabels:
          qos: enabled
  priority: 50
  egress:
  - dscp: 46
    # ...
```

**Controller Filtering**:
```go
func (c *Controller) networkManagedByMe(networkSelectors crdtypes.NetworkSelectors) (bool, error) {
    // return c.IsDefault() if multi-network is disabled or no selectors is provided in spec
    if c.nadLister == nil || len(networkSelectors) == 0 {
        return c.IsDefault(), nil
    }
    var selectedNads []*nadv1.NetworkAttachmentDefinition
    for _, networkSelector := range networkSelectors {
        switch networkSelector.NetworkSelectionType {
        case crdtypes.DefaultNetwork:
            return c.IsDefault(), nil
        case crdtypes.ClusterUserDefinedNetworks:
            // NADs matching the network selector that are controlled by a CUDN
            // ...
        case crdtypes.NetworkAttachmentDefinitions:
            // NADs matching the namespace and network selectors
            // ...
        // ...
        }
    }
    // true if the network name of any selected NAD is the network
    // handled by this controller
    // ...
    return false, nil
}
```

### 6. Node Locality

The controller only treats pods **scheduled on its own node** as source pods:

```go
func (c *Controller) isPodScheduledOnLocalNode(pod *corev1.Pod) bool {
    return util.PodScheduled(pod) && pod.Spec.NodeName == c.nodeName
}
```

**Source Pod Matching** (from `setPodForNQOS`):
```go
if c.isPodScheduledOnLocalNode(pod) {
    if matchSource := nqosState.matchSourceSelector(pod); matchSource {
        // pod's labels match source selector
        if err = nqosState.configureSourcePod(c, pod, addresses); err == nil {
            populateAddresses(addressSetMap, nqosState.SrcAddrSet.GetName(), addresses)
        }
    } else {
        // pod's labels don't match selector, but it probably matched previously
        err = nqosState.removePodFromSource(c, fullPodName, addresses)
    }
    // ...
} else {
    err = nqosState.removePodFromSource(c, fullPodName, addresses)
    // ...
}
```

**Destination Pod Matching** (any node):
```go
return reconcilePodForDestinations(nqosState, namespace, pod, addresses, addressSetMap)
```

**Why?**:
- **Source pods** must be local because the QoS rows are bound to the logical switch the pod is attached to in this controller's NBDB
- **Destination pods** can be anywhere because they are only IPs in address sets

---

## Configuration

### NetworkQoS Spec

See [API Reference](#api-reference) for complete spec.

**Key Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `networkSelectors` | NetworkSelectors | No | Networks to apply QoS (default: default network). Immutable; only `ClusterUserDefinedNetworks` and `NetworkAttachmentDefinitions` types are admitted |
| `podSelector` | LabelSelector | No | Source pods (default: all pods in namespace) |
| `priority` | int (0-100) | Yes | NetworkQoS priority; numerically higher takes precedence |
| `egress` | []Rule | Yes | Egress rules (max 20); later rules take precedence over earlier ones |

### Egress Rule Spec

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `dscp` | int (0-63) | Yes | DSCP marking value |
| `classifier.to` | []Destination | No | Destination selectors (default: all, max 100) |
| `classifier.ports` | []Port | No | Protocol/port selectors |
| `bandwidth.rate` | int (kbps) | No | Bandwidth rate limit |
| `bandwidth.burst` | int (kilobits) | No | Bandwidth burst limit (needs `rate`) |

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

Located in `go-controller/pkg/ovn/controller/network_qos/`:

| File | Coverage |
|------|----------|
| `network_qos_test.go` | Ginkgo suite (`TestNetworkQoS`) run against the libovsdb test harness: NetworkQoS add/update/delete, source and destination pod matching, address sets, QoS rows and switch binding, network selectors, DHCP-IPAM localnet pods |
| `network_qos_event_test.go` | Event filtering while no NetworkQoS exists, lister error handling |
| `network_qos_deletion_test.go` | NetworkQoS deletion events, pod events after namespace deletion |
| `network_qos_hostnetwork_test.go` | Host-network pod event filtering |
| `network_qos_lifecycle_test.go` | Handler registration cleanup, shutdown, per-controller metrics cleanup |

**Running tests**:
```bash
cd go-controller
go test ./pkg/ovn/controller/network_qos/...
```

### E2E Tests

Located in `test/e2e/networkqos.go` (`e2e NetworkQoS validation`, labelled with `feature.NetworkQos`).

**Test Scenarios** (each for IPv4 and IPv6):
1. DSCP value on overlay traffic
2. DSCP value on host network traffic
3. Rate limiting egress traffic to all target pods
4. Rate limiting traffic to an individual pod by protocol
5. Rate limiting traffic to a pod by protocol and port
6. Rate limiting by protocol and port without destinations

---

## Metrics

The metrics are defined in `go-controller/pkg/ovn/controller/network_qos/metrics.go` and registered with the default Prometheus registry, so they are served on the ovnkube-controller metrics endpoint (`--metrics-bind-address`).

### Custom Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_num_network_qoses` | Gauge | `network` | Number of NetworkQoS objects in the controller's cache |
| `ovnkube_controller_nqos_creation_duration_ms` | Histogram | `network` | Time spent reconciling a NetworkQoS event |
| `ovnkube_controller_nqos_deletion_duration_ms` | Histogram | `network` | Time spent reconciling a Pod event (the metric name says deletion, but it is observed by `recordPodReconcileDuration`) |
| `ovnkube_controller_nqos_ns_reconcile_duration_ms` | Histogram | `network` | Time spent reconciling a Namespace event |
| `ovnkube_controller_nqos_status_patch_duration_ms` | Histogram | `network` | Time spent patching NetworkQoS status |
| `ovnkube_controller_nqos_ovn_operation_duration_ms` | Histogram | `operation` (`add`, `remove`) | Time spent adding QoS to / removing QoS from logical switches |

The `network` label carries the controller name (for example `default-network-controller`). The per-network series are deleted when that controller stops.

### Example Queries

**NetworkQoS count**:
```promql
ovnkube_controller_num_network_qoses{network="default-network-controller"}
```

**NetworkQoS reconciliation latency (p95, milliseconds)**:
```promql
histogram_quantile(0.95, rate(ovnkube_controller_nqos_creation_duration_ms_bucket[5m]))
```

**QoS binding rate to switches**:
```promql
rate(ovnkube_controller_nqos_ovn_operation_duration_ms_count{operation="add"}[5m])
```

**Pod event reconciliation rate**:
```promql
rate(ovnkube_controller_nqos_deletion_duration_ms_count[5m])
```

---

## Troubleshooting

### Scenario 1: NetworkQoS Not Applied to Pods

**Symptoms**:
- NetworkQoS status shows `Ready-In-Zone-{nodeName}: True`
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
   # Run against the NBDB of the node where the source pod runs.
   # Source address sets (one per IP family)
   ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS' \
     'external_ids:"k8s.ovn.org/name"="default:my-qos"' external_ids:rule-index=src

   # Verify pod IPs are in address set
   ovn-nbctl get Address_Set {uuid} addresses
   ```

3. **Check QoS rules in OVN**:
   ```bash
   # List QoS rules for NetworkQoS
   ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS' \
     'external_ids:"k8s.ovn.org/name"="default:my-qos"'

   # Verify match and action
   ovn-nbctl get QoS {uuid} match action bandwidth
   ```

4. **Check logical switch binding**:
   ```bash
   # Get pod's node
   kubectl get pod my-pod -n default -o jsonpath='{.spec.nodeName}'

   # Check if QoS is bound to the node switch (default network: switch name = node name)
   ovn-nbctl get Logical_Switch {nodeName} qos_rules
   ```

**Resolution**:

- **Pod selector mismatch**: Update NetworkQoS podSelector or pod labels
- **Address set empty**: The source address set only holds pods scheduled on the node whose NBDB you are looking at, and only once the pod has its `k8s.ovn.org/pod-networks` annotation
- **QoS not bound to switch / no QoS rows**: QoS rows are only created when a local source pod exists; otherwise check controller logs for switch binding errors
- **Match incorrect**: Verify destination selectors and protocol/port classifiers

**Prevention**:
- Use `podSelector: {}` to match all pods in namespace
- Test with simple rules first (no destination/port filters)
- Monitor the `ovnkube_controller_num_network_qoses` metric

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
   ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS' \
     'external_ids:"k8s.ovn.org/name"="default:my-qos"' \
     external_ids:rule-index=0 \
     external_ids:ip-block-index=0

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
- **Pod not annotated**: Wait for pod to be scheduled and annotated with IPs (pods without the `k8s.ovn.org/pod-networks` annotation are skipped)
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
   ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/name"="default:my-qos"'
   ovn-nbctl get QoS {uuid} bandwidth
   ```

   Expected: `{burst=50000, rate=10000}`

2. **Check if bandwidth is set in spec**:
   ```bash
   kubectl get networkqos my-qos -n default -o jsonpath='{.spec.egress[0].bandwidth}'
   ```

3. **Check that the QoS row is bound to the pod's switch and its match selects the traffic** (see Scenario 1).

**Resolution**:

- **Bandwidth not specified**: Add `bandwidth.rate` (and optionally `bandwidth.burst`) to the NetworkQoS spec; values of 0 are not written to the QoS row
- **Value out of range**: The CRD accepts 1-4294967295 for both fields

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
   ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS' | grep priority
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
- **Rule order**: A higher OVN priority wins, so within one NetworkQoS later rules take precedence; put the most specific rules last
- **Multiple NetworkQoS**: Higher `spec.priority` NetworkQoS takes precedence; objects with equal `spec.priority` are not ordered against each other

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
   ovn-nbctl find QoS 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS'
   ```

2. **Check for orphaned address sets**:
   ```bash
   ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=NetworkQoS'
   ```

3. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | grep -i "networkqos\|network qos"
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
  # Remove one QoS from a logical switch (do not clear qos_rules: other features use it too)
  ovn-nbctl remove Logical_Switch {switch} qos_rules {uuid}

  # Delete QoS rules
  ovn-nbctl destroy QoS {uuid}

  # Delete address sets
  ovn-nbctl destroy Address_Set {uuid}
  ```

- **Repair at startup**: `repairNetworkQoSes()` runs before the workers start and deletes NetworkQoS-owned address sets of this controller whose NetworkQoS object no longer exists. Its QoS predicate skips rows whose owner type is `NetworkQoS`, so stale NetworkQoS QoS rows are not removed by repair; they are removed by `clearNetworkQos` when the delete event is processed

**Prevention**:
- Monitor controller health
- Check for OVN NBDB transaction errors in logs
- Ensure controller has write access to NBDB

---

## Performance

No benchmark figures for this controller are kept in the repository. The properties that follow from the code:

- Every NetworkQoS reconciliation lists **all pods** in the informer cache (`resyncPods`), so its cost grows with the number of pods in the cluster.
- Every Pod and Namespace event (while at least one NetworkQoS exists) iterates over **all NetworkQoS** objects to find the affected ones.
- Each of the three queues is served by a single worker per network controller (`Run(1, ...)`).
- Failed items are retried with rate limiting up to 15 times (`maxRetries`) before being dropped.
- CRD limits: 20 egress rules per NetworkQoS, 100 destinations per rule, 25 `except` entries per `ipBlock`.

---

## Interconnect Mode Specifics

### Database Scope

In interconnect mode the Network QoS controller only writes to the **local zone NBDB** of its ovnkube-controller. It does not use the SBDB.

**Impact**:
- QoS rows exist only in the NBDB of the node hosting the source pods
- Each ovnkube-controller independently manages QoS for source pods on its node
- Status is reported per node (`Ready-In-Zone-{nodeName}` condition; with one node per zone the node name is the zone name)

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
- Each ovnkube-controller processes source pods on its node independently
- QoS rows are local to that NBDB
- Address sets contain only local pod IPs for source, but can contain remote pod IPs for destinations

**Status Aggregation**:
- Each controller applies its own condition: `Ready-In-Zone-node1`, `Ready-In-Zone-node2`, etc.
- The status manager in cluster-manager (`go-controller/pkg/clustermanager/status_manager/networkqos_manager.go`) reads these conditions and sets `status.status` to `NetworkQoS Destinations not correctly applied` if any `Ready-In-Zone-*` condition is `False`, and to `NetworkQoS Destinations applied` once the expected zones have reported without failure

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
    IpBlock           *networkqosv1alpha1.IPBlock // CIDR destination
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
    nqosNamespace, nqosName, err := cache.SplitMetaNamespaceKey(key)
    // ...
    c.nqosCache.LockKey(key)
    defer c.nqosCache.UnlockKey(key) // abbreviated

    // 1. Get NetworkQoS from lister
    nqos, err := c.nqosLister.NetworkQoSes(nqosNamespace).Get(nqosName)
    if err != nil && !apierrors.IsNotFound(err) {
        return err
    }

    // 2. Handle deletion
    if nqos == nil || !nqos.DeletionTimestamp.IsZero() {
        return c.clearNetworkQos(nqosNamespace, nqosName)
    }

    // 3. Check if network is managed by this controller
    if networkManagedByMe, err := c.networkManagedByMe(nqos.Spec.NetworkSelectors); err != nil {
        return err
    } else if !networkManagedByMe {
        return c.clearNetworkQos(nqos.Namespace, nqos.Name)
    }

    // 4. Ensure NetworkQoS (create/update)
    if err := c.ensureNetworkQos(nqos); err != nil {
        c.nqosCache.Delete(key)
        c.updateNQOSStatusToNotReady(nqos.Namespace, nqos.Name, "failed to reconcile", err)
        return err
    }
    // record reconcile duration and NetworkQoS count metrics
    // ...
    return nil
}
```

**Controller.ensureNetworkQos** (reconcile logic):
```go
func (c *Controller) ensureNetworkQos(nqos *networkqosapi.NetworkQoS) error {
    // 1. Parse selectors and rules into the desired state
    desiredNQOSState := &networkQoSState{
        name:      nqos.Name,
        namespace: nqos.Namespace,
    }
    // ...

    // 2. Initialize address sets
    if err := desiredNQOSState.initAddressSets(c.addressSetFactory, c.controllerName); err != nil {
        return err
    }

    // 3. Resync pods (populate address sets, create and bind QoS)
    if err := c.resyncPods(desiredNQOSState); err != nil {
        return fmt.Errorf("failed to resync pods: %w", err)
    }

    // 4. Cleanup stale OVN objects
    if err := c.cleanupStaleOvnObjects(desiredNQOSState); err != nil {
        return fmt.Errorf("failed to delete stale QoSes: %w", err)
    }

    // 5. Update cache and status
    c.nqosCache.Store(joinMetaNamespaceAndName(nqos.Namespace, nqos.Name), desiredNQOSState)
    if e := c.updateNQOSStatusToReady(nqos.Namespace, nqos.Name); e != nil {
        return fmt.Errorf("successfully reconciled NetworkQoS %s/%s, but failed to patch status: %v", nqos.Namespace, nqos.Name, e)
    }
    return nil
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

        // Get namespace (for destination matching); pods whose namespace
        // is missing or terminating are skipped
        ns, err := c.nqosNamespaceLister.Get(pod.Namespace)
        // ...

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
    // Get pod addresses; return without retry if the pod has none on this network yet
    addresses, err := getPodAddresses(pod, c.NetInfo, c.podNetworkResolver())
    // ...
    fullPodName := joinMetaNamespaceAndName(pod.Namespace, pod.Name)

    // Source matching (only for pods scheduled on this node)
    if c.isPodScheduledOnLocalNode(pod) {
        if matchSource := nqosState.matchSourceSelector(pod); matchSource {
            // Add pod to source address set and bind QoS to switch
            if err = nqosState.configureSourcePod(c, pod, addresses); err == nil {
                populateAddresses(addressSetMap, nqosState.SrcAddrSet.GetName(), addresses)
            }
        } else {
            // Remove pod from source
            err = nqosState.removePodFromSource(c, fullPodName, addresses)
        }
        // ...
    } else {
        // Not local: make sure it is not in the source set
        err = nqosState.removePodFromSource(c, fullPodName, addresses)
        // ...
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
        dbIDs := qosState.getDbObjectIDs(c.controllerName, index)
        qos := &nbdb.QoS{
            Action:      map[string]int{},
            Bandwidth:   map[string]int{},
            Direction:   nbdb.QoSDirectionToLport,
            ExternalIDs: dbIDs.GetExternalIDs(),
            Match:       generateNetworkQoSMatch(qosState, rule, ipv4Enabled, ipv6Enabled),
            Priority:    rule.Priority,
        }
        if c.IsUserDefinedNetwork() {
            qos.ExternalIDs[types.NetworkExternalID] = c.GetNetworkName()
        }
        if rule.Dscp >= 0 {
            qos.Action[nbdb.QoSActionDSCP] = rule.Dscp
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
    ops := []ovsdb.Operation{}
    ops, err = libovsdbops.CreateOrUpdateQoSesOps(c.nbClient, ops, qoses...)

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
    if _, err := libovsdbops.TransactAndCheck(c.nbClient, ops); err != nil {
        return fmt.Errorf("failed to execute ops to add QoSes to switch %s, err: %w", switchName, err)
    }
    return nil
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
    key, _ := cache.DeletionHandlingMetaNamespaceKeyFunc(obj)
    c.nqosQueue.Add(key)
}
```

**onNQOSPodAdd/Update/Delete** (type assertions and nil checks omitted):
```go
func (c *Controller) onNQOSPodUpdate(oldObj, newObj interface{}) {
    if !c.hasNetworkQoS() {
        return
    }
    oldPod := oldObj.(*corev1.Pod)
    newPod := newObj.(*corev1.Pod)
    if oldPod.Spec.HostNetwork && newPod.Spec.HostNetwork {
        return
    }
    // don't process resync or objects that are marked for deletion
    if oldPod.ResourceVersion == newPod.ResourceVersion ||
        !newPod.GetDeletionTimestamp().IsZero() {
        return
    }
    // Only label changes, IP changes and completed-state changes matter
    oldPodLabels := labels.Set(oldPod.Labels)
    newPodLabels := labels.Set(newPod.Labels)
    resolver := c.podNetworkResolver()
    oldPodIPs, _ := util.GetPodIPsOfNetwork(oldPod, c.NetInfo, resolver)
    newPodIPs, _ := util.GetPodIPsOfNetwork(newPod, c.NetInfo, resolver)
    oldPodCompleted := util.PodCompleted(oldPod)
    newPodCompleted := util.PodCompleted(newPod)
    if labels.Equals(oldPodLabels, newPodLabels) &&
        util.IsIPsEqual(oldPodIPs, newPodIPs) &&
        oldPodCompleted == newPodCompleted {
        return
    }
    c.nqosPodQueue.Add(newEventData(oldPod, newPod))
}
```

**onNQOSNamespaceUpdate** (type assertions and nil checks omitted):
```go
func (c *Controller) onNQOSNamespaceUpdate(oldObj, newObj interface{}) {
    if !c.hasNetworkQoS() {
        return
    }
    oldNamespace := oldObj.(*corev1.Namespace)
    newNamespace := newObj.(*corev1.Namespace)
    if oldNamespace.ResourceVersion == newNamespace.ResourceVersion || !newNamespace.GetDeletionTimestamp().IsZero() {
        return
    }
    // If the labels have not changed, then there's no change that we care about: return.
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
| `networkSelectors` | []NetworkSelector | No | Default network | Networks to apply QoS (immutable) |
| `podSelector` | LabelSelector | No | All pods | Source pod selector |
| `priority` | int | Yes | - | NetworkQoS priority (0-100) |
| `egress` | []Rule | Yes | - | Egress rules (max 20) |

#### NetworkSelector

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `networkSelectionType` | string | Yes | NetworkQoS admits `ClusterUserDefinedNetworks` and `NetworkAttachmentDefinitions` only |
| `clusterUserDefinedNetworkSelector` | ClusterUserDefinedNetworkSelector | Conditional | Required if type is `ClusterUserDefinedNetworks` (`networkSelector` label selector) |
| `networkAttachmentDefinitionSelector` | NetworkAttachmentDefinitionSelector | Conditional | Required if type is `NetworkAttachmentDefinitions` (`namespaceSelector`, `networkSelector`) |

#### Rule

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `dscp` | int | Yes | - | DSCP marking value (0-63) |
| `classifier` | Classifier | No | Match all | Traffic classifier |
| `bandwidth` | Bandwidth | No | No limit | Bandwidth policing |

#### Classifier

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `to` | []Destination | No | All destinations | Destination selectors (max 100) |
| `ports` | []Port | No | All protocols/ports | Protocol/port selectors |

#### Destination

`ipBlock` cannot be combined with `podSelector` or `namespaceSelector`; the two selectors may be used together.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `ipBlock` | IPBlock | No | CIDR destination |
| `podSelector` | LabelSelector | No | Pod selector (with optional namespaceSelector) |
| `namespaceSelector` | LabelSelector | No | Namespace selector (with optional podSelector) |

#### IPBlock

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `cidr` | string | Yes | CIDR (e.g., `10.244.0.0/16`) or a single IP address |
| `except` | []string | No | CIDRs or IP addresses excluded from `cidr` (max 25) |

#### Port

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `protocol` | string | No | `TCP`, `UDP`, or `SCTP`. The controller ignores port entries without a protocol |
| `port` | int | No | Port number (1-65535) |

#### Bandwidth

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `rate` | int | No | Rate limit in kbps (1-4294967295) |
| `burst` | int | No | Burst limit in kilobits (1-4294967295) |

#### Status

| Field | Type | Description |
|-------|------|-------------|
| `status` | string | Overall status message, set by the cluster-manager status manager |
| `conditions` | []Condition | Per-node readiness conditions, set by each ovnkube-controller |

#### Condition

| Field | Type | Description |
|-------|------|-------------|
| `type` | string | `Ready-In-Zone-{nodeName}` |
| `status` | string | `True` or `False` |
| `reason` | string | `Success` or `Failed` |
| `message` | string | `NetworkQoS was applied successfully` or the error details |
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

**Example 4: Multi-Network QoS (ClusterUserDefinedNetwork)**:
```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: tenant-qos
  namespace: tenant-a
spec:
  networkSelectors:
  - networkSelectionType: ClusterUserDefinedNetworks
    clusterUserDefinedNetworkSelector:
      networkSelector:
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
      rate: 10000    # 10 Mbps
      burst: 50000   # 50 Mb
```

---

## Related Documentation

### Controllers

- **Default Network Controller** - Creates logical switches for QoS binding
- **Services Controller** - Independent (no interaction)
- **EgressQoS Controller** - Separate DSCP-marking feature with its own CRD; also writes QoS rows to `Logical_Switch.qos_rules`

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

<!-- code-validated: d1130b92a 2026-12-02 -->
