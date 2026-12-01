---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Admin Network Policy Controller

> **Last Updated**: 2026-04-16
> **Controller Type**: Zone-Level (ovnkube-controller)
> **API Group**: `policy.networking.k8s.io/v1alpha1`
> **Status**: Production

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Reconciliation Logic](#reconciliation-logic)
- [Detailed Components](#detailed-components)
- [Configuration](#configuration)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)
- [Metrics & Observability](#metrics-observability)
- [Performance](#performance)
- [Interconnect Mode Specifics](#interconnect-mode-specifics)
- [Code-Level Details](#code-level-details)
- [API Reference](#api-reference)
- [References](#references)

---

## Overview

### Purpose

The **Admin Network Policy Controller** implements the Kubernetes [AdminNetworkPolicy (ANP) and BaselineAdminNetworkPolicy (BANP) API](https://network-policy-api.sigs.k8s.io/), providing cluster-wide network policy enforcement with explicit priority ordering.

**Key Capabilities**:
- Cluster-scoped policies with priority levels (ANP: 0-99, BANP: fixed)
- Three policy actions: **Allow**, **Deny**, **Pass**
- Named port resolution for ingress/egress rules
- Per-rule address set management for scalable IP matching
- Namespace, pod, and node selector-based peer selection
- ACL logging with severity levels

**Relationship to Standard NetworkPolicy**:
```
Policy Evaluation Order:
1. AdminNetworkPolicy (priority 0 = highest → priority 99 = lowest)
2. NetworkPolicy (namespace-scoped)
3. BaselineAdminNetworkPolicy (cluster-wide default deny)
```

ANPs with **Pass** action allow traffic to "fall through" to NetworkPolicy or BANP rules.

### Deployment

**Pod**: `ovnkube-node` (DaemonSet)
**Container**: `ovnkube-controller` (shared with other zone controllers)
**Replicas**: 1 per node (zone-scoped)
**Metrics Port**: Set with `--metrics-bind-address` (no built-in default); `<node IP>:9410` in the helm deployment (`OVN_METRICS_WORKER_PORT` in `dist/images/ovnkube.sh`)
**Leader Election**: No (zone-local reconciliation)

### API Versions

| CRD | API Version | Group | Scope |
|-----|-------------|-------|-------|
| AdminNetworkPolicy | `v1alpha1` | `policy.networking.k8s.io` | Cluster |
| BaselineAdminNetworkPolicy | `v1alpha1` | `policy.networking.k8s.io` | Cluster (singleton) |

### Source Code

**Primary Files**:
```
go-controller/pkg/ovn/controller/admin_network_policy/
├── admin_network_policy_controller.go  # Controller setup, event handlers
├── admin_network_policy.go            # ANP reconciliation logic
├── baseline_admin_network_policy.go   # BANP reconciliation logic
├── admin_network_policy_namespace.go  # Namespace event handling
├── admin_network_policy_pod.go        # Pod event handling
├── admin_network_policy_node.go       # Node event handling
├── types.go                           # Internal state structures
├── metrics.go                         # Prometheus metrics
└── repair.go                          # Startup repair logic
```

**Lines of Code**: ~3500 lines across 9 files

---

## Architecture

### Component Diagram

```mermaid
graph TB
    subgraph "Kubernetes API Server"
        ANP[AdminNetworkPolicy]
        BANP[BaselineAdminNetworkPolicy]
        NS[Namespace]
        POD[Pod]
        NODE[Node]
    end

    subgraph "ovnkube-controller (per-node)"
        subgraph "ANP Controller"
            ANPQ[ANP Queue]
            BANPQ[BANP Queue]
            NSQ[Namespace Queue]
            PODQ[Pod Queue]
            NODEQ[Node Queue]
            SYNC[Sync Logic]
            CACHE[ANP/BANP Cache]
        end
    end

    subgraph "OVN Northbound Database (Local)"
        PG[Port_Group]
        ACL[ACL]
        AS[Address_Set]
        LSP[Logical_Switch_Port]
    end

    ANP -->|Watch| ANPQ
    BANP -->|Watch| BANPQ
    NS -->|Watch| NSQ
    POD -->|Watch| PODQ
    NODE -->|Watch| NODEQ

    ANPQ --> SYNC
    BANPQ --> SYNC
    NSQ --> SYNC
    PODQ --> SYNC
    NODEQ --> SYNC

    SYNC -->|Update| CACHE
    SYNC -->|Create/Update/Delete| PG
    SYNC -->|Create/Update/Delete| ACL
    SYNC -->|Create/Update/Delete| AS
    SYNC -->|Reference| LSP

    PG -.->|References| ACL
    ACL -.->|References| AS
    PG -.->|Contains| LSP
```

### Watches

The controller watches **five** resource types:

| Resource | Trigger Event | Action Taken |
|----------|---------------|--------------|
| `AdminNetworkPolicy` | Add/Update/Delete | Reconcile ANP: create/update Port_Group, ACLs, Address_Sets |
| `BaselineAdminNetworkPolicy` | Add/Update/Delete | Reconcile BANP: singleton policy with fixed priority |
| `Namespace` | Add/Update (labels)/Delete | Re-evaluate ANP subject/peer matches; update Port_Groups/Address_Sets |
| `Pod` | Add/Update (labels, IPs, status)/Delete | Update Port_Groups (subject) and Address_Sets (peers) |
| `Node` | Add/Update (labels, hostCIDRs)/Delete | Update Address_Sets for node-based egress peers |

**Update Filters**:
- **Namespace**: Only label changes trigger reconciliation
- **Pod**: Label changes, IP changes, running→completed transitions, zone switches
- **Node**: Label changes, `k8s.ovn.org/host-cidrs` annotation changes
- **ANP/BANP**: Spec changes, `k8s.ovn.org/acl-logging` annotation changes

### Manages

**OVN Northbound Database Objects**:

| NBDB Object | Purpose | Naming | Lifecycle |
|-------------|---------|--------|-----------|
| `Port_Group` | Groups LSPs matching ANP subject | `anp_<anp-name>` / `banp_default` | Per ANP/BANP |
| `ACL` | Policy rules (Allow/Deny/Pass) | `anp_<anp-name>_<direction>_<rule-index>_<protocol>` | Per rule (1-6 ACLs per rule) |
| `Address_Set` | Peer IP addresses | `anp_<anp-name>_<direction>_<rule-index>` | Per rule peer list |
| `Logical_Switch_Port` | Referenced for subject pods | (existing LSPs) | Referenced only (not managed) |

**Kubernetes Status Updates**:
- `AdminNetworkPolicy.status.conditions`: Ready/NotReady based on reconciliation success
- `BaselineAdminNetworkPolicy.status.conditions`: Ready/NotReady based on reconciliation success

### Dependencies

**Upstream Dependencies**:
1. **Default Network Controller** (Tier 2): Creates LSPs that ANP controller references in Port_Groups
2. **Cluster Manager** (Tier 1): Allocates node IDs, but ANP controller does not directly depend on it

**Downstream Dependencies**:
- None (terminal controller for policy enforcement)

**External Dependencies**:
- **OVN Northbound Database**: Local zone NBDB for ACL/Address_Set/Port_Group operations
- **Network Policy API CRD**: Third-party API from `sigs.k8s.io/network-policy-api`

---

## Reconciliation Logic

### Main Reconciliation Algorithm

The controller uses **five parallel work queues** with independent reconciliation paths:

```mermaid
stateDiagram-v2
    [*] --> ANPQueue: ANP event
    [*] --> BANPQueue: BANP event
    [*] --> NamespaceQueue: Namespace event
    [*] --> PodQueue: Pod event
    [*] --> NodeQueue: Node event

    ANPQueue --> SyncANP
    BANPQueue --> SyncBANP
    NamespaceQueue --> SyncNamespace
    PodQueue --> SyncPod
    NodeQueue --> SyncNode

    SyncANP --> EnsureANP: ANP exists
    SyncANP --> ClearANP: ANP deleted

    EnsureANP --> CreateANP: First time (not in cache)
    EnsureANP --> UpdateANP: Exists in cache

    CreateANP --> BuildSubject
    CreateANP --> BuildPeers
    CreateANP --> BuildACLs
    CreateANP --> TransactNBDB

    UpdateANP --> CompareState
    CompareState --> FullRecompute: Rule count changed
    CompareState --> IncrementalUpdate: Peer/subject changed
    CompareState --> NoOp: No changes (DeepEqual)

    FullRecompute --> DeleteStaleAS
    FullRecompute --> RecreateACLs
    FullRecompute --> TransactNBDB

    IncrementalUpdate --> UpdateAS: Add/Remove IPs
    IncrementalUpdate --> UpdatePG: Add/Remove ports
    IncrementalUpdate --> UpdateACLs: Action/port/priority changed
    IncrementalUpdate --> TransactNBDB

    ClearANP --> DeletePG
    ClearANP --> DeleteAS
    ClearANP --> RemoveCache

    SyncNamespace --> MatchSubject: Namespace matches ANP subject?
    SyncNamespace --> MatchPeer: Namespace matches ANP peer?
    MatchSubject --> RequeueANP: Yes
    MatchPeer --> RequeueANP: Yes

    SyncPod --> MatchSubject2: Pod matches ANP subject?
    SyncPod --> MatchPeer2: Pod matches ANP peer?
    MatchSubject2 --> RequeueANP2: Yes
    MatchPeer2 --> RequeueANP2: Yes

    SyncNode --> MatchNodePeer: Node matches egress peer?
    MatchNodePeer --> RequeueANP3: Yes

    RequeueANP --> ANPQueue
    RequeueANP2 --> ANPQueue
    RequeueANP3 --> ANPQueue

    TransactNBDB --> UpdateCache
    UpdateCache --> [*]

    SyncBANP --> [*]: (Similar to ANP, singleton)
```

### ANP Reconciliation Logic

**Entry Point**: `syncAdminNetworkPolicy(key string)`

```go
// Simplified reconciliation flow
func (c *Controller) syncAdminNetworkPolicy(key string) error {
    c.Lock()
    defer c.Unlock()

    anp, err := c.anpLister.Get(anpName)
    if anp == nil {
        // Deletion: Clean up all NBDB resources
        return c.clearAdminNetworkPolicy(anpName)
    }

    // Validate priority (0-99 supported by OVN-K)
    if anp.Spec.Priority > 99 {
        return ErrorANPPriorityUnsupported
    }

    // Create or update ANP
    return c.ensureAdminNetworkPolicy(anp)
}
```

**Step 1: Build Desired State**

```go
func (c *Controller) ensureAdminNetworkPolicy(anp *anpapi.AdminNetworkPolicy) error {
    // 1. Parse ANP spec into internal cache representation
    desiredANPState, err := newAdminNetworkPolicyState(anp)

    // 2. Convert ANP subject to list of LSPs (pods matching selectors)
    desiredPorts, err := c.convertANPSubjectToLSPs(desiredANPState)

    // 3. Expand peer selectors to IP addresses
    err = c.expandANPRulePeers(desiredANPState)

    // 4. Convert rules to ACLs
    desiredACLs := c.convertANPRulesToACLs(desiredANPState, currentANPState, portGroupName, &atLeastOneRuleUpdated, false)

    // 5. Create or update NBDB objects
    if !loaded {
        return c.createNewANP(desiredANPState, desiredACLs, desiredPorts, false)
    }
    return c.updateExistingANP(currentANPState, desiredANPState, atLeastOneRuleUpdated, hasPriorityChanged, false, desiredACLs)
}
```

**Step 2: Priority Mapping**

ANP priorities are mapped to OVN ACL priorities:

| ANP Priority | Description | OVN ACL Priority |
|--------------|-------------|------------------|
| 0 | Highest (most important) | 30000 |
| 1-98 | Mid-range | 29999 - 20101 |
| 99 | Lowest ANP priority | 20100 |
| N/A (NetworkPolicy) | Namespace-scoped | 1000-2000 range |
| N/A (BANP) | Baseline default deny | 20000 (fixed) |

**Formula**: `OVN_Priority = 30000 - (ANP_Priority * 100)`

Within a single ANP, rule ordering determines sub-priority:
- **Ingress Rule 0**: `OVN_Priority` (highest)
- **Ingress Rule 1**: `OVN_Priority - 1`
- **Egress Rule 0**: `OVN_Priority` (independent from ingress)

**Step 3: ACL Generation**

Each ANP rule can generate **1-6 ACLs** depending on port specifications:

| Port Config | ACL Count | Example |
|-------------|-----------|---------|
| No ports | 1 | All traffic |
| Ports (TCP only) | 1 | Port 80/TCP |
| Ports (TCP, UDP, SCTP) | 3 | Port 53 TCP+UDP |
| Named ports (TCP) | 1 | `http` → `8080/TCP` |
| Ports + Named ports | 6 (max) | Port 80 + `metrics` (TCP, UDP, SCTP) |

```go
// ACL match construction
func (c *Controller) convertANPRuleToACL(rule *gressRule, pgName, anpName string, aclLoggingParams *libovsdbutil.ACLLoggingLevels, isBanp bool) []*nbdb.ACL {
    // L3 match: Address set for peer IPs
    asIndex := GetANPPeerAddrSetDbIDs(anpName, rule.gressPrefix, fmt.Sprintf("%d", rule.gressIndex), c.controllerName, isBanp)
    l3Match := constructMatchFromAddressSet(rule.gressPrefix, asIndex)

    // L2 match: Port group for subject pods
    lportMatch := libovsdbutil.GetACLMatch(pgName, "", libovsdbutil.ACLDirection(rule.gressPrefix))

    // Generate ACLs per protocol
    for protocol, l4Match := range libovsdbutil.GetL4MatchesFromNetworkPolicyPorts(rule.ports) {
        match := fmt.Sprintf("%s && %s && %s", lportMatch, l3Match, l4Match)
        acl := libovsdbutil.BuildANPACL(
            getANPRuleACLDbIDs(...),
            int(rule.priority),
            match,
            rule.action,  // allow-related, drop, or pass
            libovsdbutil.ACLDirectionToACLPipeline(libovsdbutil.ACLDirection(rule.gressPrefix)),
            aclLoggingParams,
        )
        acls = append(acls, acl)
    }

    // Named ports generate separate ACLs with L3+L4 match
    for protocol, l3l4Match := range libovsdbutil.GetL3L4MatchesFromNamedPorts(rule.namedPorts) {
        // ...
    }

    return acls
}
```

**Example ACL Match**:
```
// Ingress rule: Allow TCP port 80 from namespace "frontend"
inport == @anp_web-policy &&
ip4.src == $anp_web-policy_ingress_0 &&
tcp && tcp.dst == 80

// Action: allow-related
// Priority: 29500 (ANP priority=5, ingress rule index=0)
```

**Step 4: Address Set Management**

Address sets store peer IP addresses for efficient OVN matching:

```go
func (c *Controller) expandRulePeers(rule *gressRule) error {
    for _, peer := range rule.peers {
        // 1. Select namespaces matching peer.namespaceSelector
        namespaces, err := c.anpNamespaceLister.List(peer.namespaceSelector)

        for _, namespace := range namespaces {
            // 2. Within each namespace, select pods matching peer.podSelector
            pods, err := c.anpPodLister.Pods(namespace.Name).List(peer.podSelector)

            for _, pod := range pods {
                // Skip host-networked, completed, or unscheduled pods
                if util.PodWantsHostNetwork(pod) || util.PodCompleted(pod) || !util.PodScheduled(pod) {
                    continue
                }

                // 3. Extract pod IPs
                podIPs, err := util.GetPodIPsOfNetwork(pod, &util.DefaultNetInfo{}, nil)
                rule.peerAddresses.Insert(util.StringSlice(podIPs)...)

                // 4. Resolve named ports
                for _, container := range pod.Spec.Containers {
                    for _, port := range container.Ports {
                        if _, ok := rule.namedPorts[port.Name]; ok {
                            rule.namedPorts[port.Name] = append(rule.namedPorts[port.Name], convertPodIPContainerPortToNNPP(port, podIPs)...)
                        }
                    }
                }
            }
        }

        // 5. Select nodes matching peer.nodeSelector (egress only)
        nodes, err := c.anpNodeLister.List(peer.nodeSelector)
        for _, node := range nodes {
            nodeIPs, err := util.GetNodeHostAddrs(node)
            rule.peerAddresses.Insert(nodeIPs...)
        }
    }
    return nil
}
```

**Address Set Naming**:
```
anp_<anp-name>_<direction>_<rule-index>_<controller-name>

Examples:
- anp_web-policy_ingress_0_ovnkube-controller
- anp_web-policy_egress_2_ovnkube-controller
- banp_default_ingress_0_ovnkube-controller
```

**Step 5: NBDB Transaction**

All NBDB changes are batched into a single transaction:

```go
func (c *Controller) createNewANP(desiredANPState *adminNetworkPolicyState, desiredACLs []*nbdb.ACL, desiredPorts []*nbdb.LogicalSwitchPort, isBanp bool) error {
    ops := []ovsdb.Operation{}

    // 1. Create/Update Address Sets
    addrSetOps, err := c.constructOpsForRuleChanges(desiredANPState, isBanp)
    ops = append(ops, addrSetOps...)

    // 2. Create/Update ACLs
    ops, err = libovsdbops.CreateOrUpdateACLsOps(c.nbClient, ops, c.GetSamplingConfig(), desiredACLs...)

    // 3. Create Port Group (with ACLs and ports)
    pgDbIDs := GetANPPortGroupDbIDs(desiredANPState.name, isBanp, c.controllerName)
    pg := libovsdbutil.BuildPortGroup(pgDbIDs, desiredPorts, desiredACLs)
    ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(c.nbClient, ops, pg)

    // 4. Execute transaction atomically
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    return err
}
```

**Step 6: Incremental Updates**

The controller optimizes updates to minimize NBDB churn:

```go
func (c *Controller) updateExistingANP(currentANPState, desiredANPState *adminNetworkPolicyState, atLeastOneRuleUpdated, hasPriorityChanged, isBanp bool, desiredACLs []*nbdb.ACL) error {
    var ops []ovsdb.Operation

    // Detect change type
    fullPeerRecompute := (len(currentANPState.egressRules) != len(desiredANPState.egressRules) ||
        len(currentANPState.ingressRules) != len(desiredANPState.ingressRules))

    if fullPeerRecompute {
        // Rule count changed: delete stale address sets, recreate all ACLs
        ops, err = c.constructOpsForRuleChanges(desiredANPState, isBanp)
    } else {
        // Incremental peer updates: add/remove IPs from address sets
        if !reflect.DeepEqual(desiredANPState.ingressRules, currentANPState.ingressRules) {
            addrOps, err := c.constructOpsForPeerChanges(desiredANPState.ingressRules, currentANPState.ingressRules, desiredANPState.name, isBanp)
            ops = append(ops, addrOps...)
        }
    }

    // Update ACLs if needed
    if fullPeerRecompute || atLeastOneRuleUpdated || hasPriorityChanged || hasACLLoggingParamsChanged {
        ops, err = libovsdbops.CreateOrUpdateACLsOps(c.nbClient, ops, c.GetSamplingConfig(), desiredACLs...)
        ops, err = libovsdbops.UpdatePortGroupSetACLsOps(c.nbClient, ops, portGroupName, desiredACLs)
    }

    // Update Port Group if subject changed
    subjectOps, err := c.constructOpsForSubjectChanges(currentANPState, desiredANPState, portGroupName)
    ops = append(ops, subjectOps...)

    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    return err
}
```

**Incremental Update Example**:
```
Scenario: New pod created matching ANP subject selector

1. Pod event → anpPodQueue
2. SyncPod checks if pod matches any ANP subject
3. If match found → requeue ANP key to anpQueue
4. SyncANP → UpdateExistingANP
5. constructOpsForSubjectChanges:
   - portsToAdd = {new_pod_lsp_uuid}
   - AddPortsToPortGroupOps(portGroupName, portsToAdd)
6. TransactAndCheck → Port Group updated in NBDB
7. OVN applies ACLs to new pod's LSP
```

### BANP Reconciliation Logic

**Baseline Admin Network Policy** is a **singleton cluster-scoped policy** with a fixed priority (20000 in OVN). Only one BANP named `default` can exist.

```go
func (c *Controller) syncBaselineAdminNetworkPolicy(key string) error {
    c.Lock()
    defer c.Unlock()

    banp, err := c.banpLister.Get(banpName)
    if banp == nil {
        return c.clearBaselineAdminNetworkPolicy(banpName)
    }

    return c.ensureBaselineAdminNetworkPolicy(banp)
}
```

**Differences from ANP**:
- No priority field in API (fixed OVN priority: 20000)
- Only **Allow** and **Deny** actions (no **Pass**)
- Singleton: `c.banpCache` is a single `adminNetworkPolicyState` object (not a map)
- Port Group name: `banp_default` instead of `anp_<name>`
- External ID type: `libovsdbops.AddressSetBaselineAdminNetworkPolicy` vs `libovsdbops.AddressSetAdminNetworkPolicy`

### Namespace/Pod/Node Event Handling

When a namespace, pod, or node changes, the controller determines which ANPs are affected:

```go
func (c *Controller) syncAdminNetworkPolicyNamespace(key string) error {
    c.Lock()
    defer c.Unlock()

    namespace, err := c.anpNamespaceLister.Get(name)
    existingANPs, err := c.anpLister.List(labels.Everything())

    if namespace == nil {
        // Namespace deleted: check which ANPs were managing it
        for _, anp := range existingANPs {
            anpObj, loaded := c.anpCache[anp.Name]
            if loaded {
                c.clearNamespaceForANP(name, anpObj, c.anpQueue)
            }
        }
        // Also check BANP
        banpObj := c.banpCache
        if banpObj.name != "" {
            c.clearNamespaceForANP(name, banpObj, c.banpQueue)
        }
        return nil
    }

    // Namespace created/updated: check if it matches any ANP
    for _, anp := range existingANPs {
        anpObj, loaded := c.anpCache[anp.Name]
        if loaded {
            c.setNamespaceForANP(namespace, anpObj, c.anpQueue)
        }
    }
    return nil
}
```

**Matching Logic** (`setNamespaceForANP`):

The controller checks if a namespace matches:
1. **ANP subject**: If yes, requeue ANP (Port_Group needs update)
2. **Ingress rule peer**: If yes, requeue ANP (Address_Set needs update)
3. **Egress rule peer**: If yes, requeue ANP (Address_Set needs update)

Early return optimization: As soon as a match is found, the ANP is requeued—no need to check remaining rules.

### Concurrency & Error Handling

**Global Lock**:
```go
// All sync functions acquire a global RWMutex
c.Lock()
defer c.Unlock()
```

This prevents race conditions when:
- ANP update modifies cache while namespace event is reading it
- Multiple pod events trigger overlapping ANP reconciliations

**Rate Limiting**:
```go
// Fast-slow rate limiter: 1s initial delay, 5s max delay, 5 failures before slow
c.anpQueue = workqueue.NewTypedRateLimitingQueueWithConfig(
    workqueue.NewTypedItemFastSlowRateLimiter[string](1*time.Second, 5*time.Second, 5),
    workqueue.TypedRateLimitingQueueConfig[string]{Name: "adminNetworkPolicy"},
)
```

**Retry Logic**:
```go
// Max 15 retries with exponential backoff: 5ms, 10ms, 20ms, ..., 82s
const maxRetries = 15

if c.anpQueue.NumRequeues(anpKey) < maxRetries {
    c.anpQueue.AddRateLimited(anpKey)
    return true
}

c.anpQueue.Forget(anpKey)  // Drop after 15 retries
```

**Error Handling Patterns**:
- **Unsupported Priority** (> 99): Emit event, update status to NotReady, do not retry
- **NBDB Transaction Failure**: Retry with exponential backoff
- **Pod Not Found**: Ignore (pod event will reconcile later)
- **LSP Not Found**: Ignore (pod may not be scheduled yet)

### Startup Repair

On controller startup, the repair loop reconciles NBDB state with Kubernetes API state:

```go
func (c *Controller) repairAdminNetworkPolicies() error {
    anps, err := c.anpLister.List(labels.Everything())

    for _, anp := range anps {
        klog.V(3).Infof("Repairing ANP %s", anp.Name)
        err = c.ensureAdminNetworkPolicy(anp)
        if err != nil {
            klog.Errorf("Failed to repair ANP %s: %v", anp.Name, err)
        }
    }

    return nil
}
```

**Repair Actions**:
- Stale Port_Groups → Deleted
- Missing ACLs → Created
- Stale Address_Sets (rule count decreased) → Deleted
- Port_Group ports out of sync → Updated

---

## Detailed Components

### Priority Collision Handling

If multiple ANPs have the same priority, OVN-K allows both but emits a warning:

```go
if existingName, loaded := c.anpPriorityMap[anp.Spec.Priority]; loaded && existingName != anp.Name {
    c.eventRecorder.Eventf(&corev1.ObjectReference{
        Kind: "AdminNetworkPolicy",
        Name: anp.Name,
    }, corev1.EventTypeWarning, ANPWithDuplicatePriorityEvent,
    "This ANP %s has a conflicting priority with ANP %s: "+
    "Please verify your rules are non-overlapping between all policies at same priority to avoid undefined behavior",
    anp.Name, existingName)
}
```

**Behavior**: Both ANPs are applied. If they have overlapping subjects/peers, OVN will randomly choose one ACL (both have same OVN priority). This is intentional to match upstream API spec.

### Named Port Resolution

Named ports allow referencing container ports by name instead of number:

**Example**:
```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: allow-http
spec:
  priority: 10
  subject:
    namespaceSelector:
      matchLabels: {tier: backend}
  ingress:
  - action: Allow
    from:
    - namespaceSelector:
        matchLabels: {tier: frontend}
    ports:
    - namedPort: http  # References container port named "http"
```

**Resolution Flow**:
```go
// For each pod matching the peer selector
for _, container := range pod.Spec.Containers {
    for _, port := range container.Ports {
        if port.Name == "http" {
            // Resolve to podIP:containerPort
            rule.namedPorts["http"] = append(rule.namedPorts["http"],
                convertPodIPContainerPortToNNPP(port, podIPs)...)
            // Result: {IP: "10.244.0.5", Port: 8080, Protocol: "TCP"}
        }
    }
}
```

**ACL Generation**:
```
// Named port generates L3+L4 match (no Port_Group for ingress named ports)
(ip4.src == 10.244.0.5 && tcp && tcp.src == 8080) ||
(ip4.src == 10.244.1.10 && tcp && tcp.src == 8080)
```

**Sorting**: Named port slices are sorted to ensure `DeepEqual` comparison works correctly during incremental updates.

### ACL Logging

ANPs support per-policy ACL logging via annotation:

```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: web-policy
  annotations:
    k8s.ovn.org/acl-logging: '{"deny":"alert", "allow":"notice", "pass":"info"}'
```

**OVN ACL Fields**:
```
ACL.log = true
ACL.severity = "alert" | "notice" | "info" | "warning" | "debug"
```

**Log Output** (OVN):
```
ovn-controller: ACL Action=allow-related Priority=29500 Match="inport == @anp_web-policy && ip4.src == $anp_web-policy_ingress_0 && tcp && tcp.dst == 80" Severity=notice
```

### Zone-Scoped Reconciliation

Each zone controller only processes subject pods **scheduled on its own node** (one node per zone):

```go
func (c *Controller) convertANPSubjectToLSPs(anp *adminNetworkPolicyState) ([]*nbdb.LogicalSwitchPort, error) {
    lsports := []*nbdb.LogicalSwitchPort{}
    // ... (for every namespace matching the subject namespace selector,
    //      list the pods matching the subject pod selector)
        for _, pod := range pods {
            // Skip host-networked pods, completed pods and pods not on the local node
            if util.PodWantsHostNetwork(pod) || util.PodCompleted(pod) || !c.isPodScheduledOnLocalNode(pod) {
                continue
            }
            logicalPortName := util.GetLogicalPortName(pod.Namespace, pod.Name)
            lsp := &nbdb.LogicalSwitchPort{Name: logicalPortName}
            lsp, err = libovsdbops.GetLogicalSwitchPort(c.nbClient, lsp)
            // ... (a missing LSP is skipped; the pod update event handles it later)
            lsports = append(lsports, lsp)
            // ... (records the port UUID, the pod in the namespace cache and named ports)
        }
    // ...
    return lsports, nil
}
```

**Local Node Determination**:
```go
// go-controller/pkg/ovn/controller/admin_network_policy/admin_network_policy.go
func (c *Controller) isPodScheduledOnLocalNode(pod *corev1.Pod) bool {
    return util.PodScheduled(pod) && pod.Spec.NodeName == c.nodeName
}
```

**Peer Address Sets**: Unlike Port_Groups, Address_Sets include IPs from **all zones** (cluster-wide). Each zone controller maintains the same Address_Set content to ensure consistent policy evaluation.

---

## Configuration

### Controller Configuration

**Initialization** (`newANPController` in `go-controller/pkg/ovn/ovn.go`):
```go
func (oc *DefaultNetworkController) newANPController() error {
    var err error
    oc.anpController, err = anpcontroller.NewController(
        ovntypes.DefaultNetworkControllerName,  // controllerName
        oc.nbClient,
        oc.kube.ANPClient,
        oc.watchFactory.ANPInformer(),
        oc.watchFactory.BANPInformer(),
        oc.watchFactory.NamespaceCoreInformer(),
        oc.watchFactory.PodCoreInformer(),
        oc.watchFactory.NodeCoreInformer(),
        oc.addressSetFactory,
        oc.nodeName,
        oc.recorder,
        oc.observManager,
    )
    return err
}
```

The controller is started from `DefaultNetworkController.run` with `oc.anpController.Run(1, oc.stopChan)` in its own goroutine.

**Worker Threads**: 1 thread per queue × 5 queues = **5 worker goroutines** total.

### CLI Flags & Environment Variables

No specific CLI flags. The controller respects:

**Global Flags**:
- `--metrics-bind-address`: Address and port of the ovnkube metrics server (no default in the binary; `<node IP>:9410` when the container is started with `ovnkube.sh ovnkube-controller-with-node`)

**Environment Variables**:
- `OVNKUBE_LOGLEVEL`: Log verbosity (inherited)

### Admission Control

No custom webhooks. ANP/BANP validation is handled by the upstream CRD schema.

---

## Testing

### Unit Tests

**Location**: `go-controller/pkg/ovn/admin_network_policy_test.go`, `baseline_admin_network_policy_test.go`

**Test Coverage**:
- ANP/BANP reconciliation with various subject/peer combinations
- Priority mapping (ANP 0-99 → OVN 30000-20100)
- Named port resolution
- Incremental updates (add/remove pods, namespaces, nodes)
- ACL generation for different port configurations
- Address set management
- Repair logic

**Run Unit Tests**:
```bash
cd go-controller
go test ./pkg/ovn/ -ginkgo.focus="OVN ANP Operations|OVN BANP Operations"
go test ./pkg/ovn/controller/admin_network_policy/...
```

### E2E Tests

`test/e2e/admin_network_policy.go` contains no specs. The only specs in `test/e2e/` that create AdminNetworkPolicy and BaselineAdminNetworkPolicy objects are the ACL logging specs in `test/e2e/acl_logging.go`.

**Run E2E Tests**:
```bash
# Local Kind cluster (from test/, created with contrib/kind.sh)
cd test
make control-plane WHAT="ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy"
```

### Manual Testing

**Create Test ANP**:
```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: deny-external-egress
spec:
  priority: 50
  subject:
    namespaces:
      matchLabels:
        security: restricted
  egress:
  - action: Deny
    to:
    - networks:
      - 0.0.0.0/0
  - action: Allow
    to:
    - namespaces:
        matchLabels:
          internal: "true"
```

**Verify Port Group**:
```bash
# Port group names are hashes, so look the port group up by external_ids.
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=deny-external-egress'

# Check ports in Port Group
ovn-nbctl --columns=ports find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=deny-external-egress'
```

**Verify ACLs**:
```bash
# List ACLs for ANP
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=deny-external-egress'

# Example output for the first egress rule (abbreviated, hashes are placeholders):
# action              : drop
# direction           : from-lport
# match               : "inport == @a9876543210 && ((ip4.dst == $a1234567890))"
# priority            : 25000
# external_ids        : {direction=Egress, "k8s.ovn.org/name"=deny-external-egress, "k8s.ovn.org/owner-controller"=default-network-controller, ...}
```

**Verify Address Set**:
```bash
# List Address Sets for ANP
ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=deny-external-egress'

# Check addresses of the second egress rule's address set
ovn-nbctl --columns=addresses find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=deny-external-egress' external_ids:direction=Egress external_ids:gress-index=1
```

**Check Metrics**:
```bash
# Query Prometheus metrics on the address given with --metrics-bind-address
curl -s <metrics-bind-address>/metrics | grep admin_network_policies
```

---

## Troubleshooting

### Scenario 1: ANP Not Enforcing (Traffic Still Passes)

**Symptoms**:
- Created ANP with Deny action, but traffic is not blocked
- No events on ANP object
- ANP status shows `Ready: True`

**Diagnosis**:
```bash
# 1. Check if ANP is reconciled
kubectl get anp web-deny-egress -o yaml

# 2. Check Port Group in NBDB
ovn-nbctl get Port_Group anp_web-deny-egress ports
# Expected: List of LSP UUIDs for matching pods

# 3. Check if subject selector matches any pods
kubectl get pods -A -l <subject-selector>

# 4. Check ACLs on Port Group
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=web-deny-egress'
# Expected: ACL with action=drop

# 5. Check if ACLs are attached to Port Group
ovn-nbctl get Port_Group anp_web-deny-egress acls
```

**Common Causes**:
1. **Subject selector doesn't match any pods**: Port_Group is empty
2. **Pod is host-networked**: ANP does not apply to host-networked pods
3. **Pod is not scheduled yet**: LSP not created, port not in Port_Group
4. **Zone mismatch**: Pod is on a different node; its port is added to the Port_Group by that node's controller (see `isPodScheduledOnLocalNode`)
5. **Priority conflict**: Another ANP with higher priority (lower number) has Allow/Pass action

**Resolution**:
```bash
# Fix subject selector
kubectl edit anp web-deny-egress

# Check pod scheduling
kubectl get pod <pod> -o jsonpath='{.spec.nodeName}'

# Check pod network mode
kubectl get pod <pod> -o jsonpath='{.spec.hostNetwork}'

# Check ANP priority conflicts
kubectl get anp --sort-by=.spec.priority
```

**Prevention**:
- Test subject selector with `kubectl get pods -A -l <selector>` before creating ANP
- Use `Pass` action sparingly to avoid priority conflicts
- Set ACL logging to debug policy evaluation order

---

### Scenario 2: Address Set Not Updating for New Pods

**Symptoms**:
- New pod created matching ANP peer selector
- Pod IP not added to Address_Set
- ANP rule not matching traffic from new pod

**Diagnosis**:
```bash
# 1. Check Address Set contents
ovn-nbctl get Address_Set anp_web-policy_ingress_0 addresses
# Expected: Should include new pod IP

# 2. Check pod status
kubectl get pod <new-pod> -o yaml | grep podIP

# 3. Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Admin Network Policy"

# 4. Check work queues
# Look for pod add event and ANP requeue
# Expected log:
# "Adding Pod in Admin Network Policy controller default/<new-pod>"
# "Namespace default started to match ANP web-policy ingress rule 0 peer, requeuing..."

# 5. Check ANP cache (via logs)
# Look for successful sync
# Expected log:
# "Finished syncing Admin Network Policy web-policy : <duration>"
```

**Common Causes**:
1. **Pod not running**: IP not allocated yet
2. **Pod failed `isPodScheduledOnLocalNode` check**: Controller ignores remote pods for subjects, but should include them in address sets
3. **Namespace selector doesn't match**: Peer selector has `namespaceSelector` AND `podSelector`, both must match
4. **Controller work queue backlog**: High churn rate causes slow reconciliation

**Resolution**:
```bash
# Wait for pod to be running
kubectl wait --for=condition=Ready pod/<new-pod> --timeout=60s

# Check namespace labels
kubectl get namespace <namespace> --show-labels

# Restart controller (if queue is stuck)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Manually trigger reconciliation by updating ANP annotation
kubectl annotate anp web-policy dummy=trigger --overwrite
```

**Prevention**:
- Monitor controller work queue depth: `ovnkube_controller_workqueue_depth{name="adminNetworkPolicy"}`
- Use `namespaceSelector: {}` (matches all namespaces) instead of empty selector (matches no namespaces)
- Test peer selector with `kubectl get pods -A -l <selector>` before creating ANP

---

### Scenario 3: ANP Priority Not Applied (Wrong ACL Priority)

**Symptoms**:
- ANP with priority 10 not taking precedence over priority 20
- Traffic blocked by lower-priority ANP instead of allowed by higher-priority ANP
- ACL priority in NBDB doesn't match expected value

**Diagnosis**:
```bash
# 1. Check ANP priority
kubectl get anp high-priority -o jsonpath='{.spec.priority}'
# Expected: 10 (lower number = higher priority)

# 2. Check ACL priority in NBDB
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=high-priority'
# Expected priority: 29000 (30000 - 10*100)

# 3. Check for priority collisions
kubectl get anp --sort-by=.spec.priority
# Look for multiple ANPs with same priority

# 4. Check ANP events
kubectl describe anp high-priority
# Look for "ANPWithDuplicatePriorityEvent" or "ANPWithUnsupportedPriorityEvent"
```

**Common Causes**:
1. **Priority > 99**: OVN-K only supports priorities 0-99
2. **Priority collision**: Multiple ANPs with same priority, OVN randomly picks one
3. **BANP priority confusion**: BANP has fixed priority 20000 (between ANP 99 and NetworkPolicy)

**Resolution**:
```bash
# Update ANP priority to supported range (0-99)
kubectl edit anp high-priority

# Resolve priority collision by changing one ANP's priority
kubectl patch anp conflicting-anp --type=merge -p '{"spec":{"priority":11}}'

# Verify ACL priority after update
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=high-priority'
```

**Prevention**:
- Use priority ranges to separate policy types (e.g., 0-9 for security, 10-19 for network isolation)
- Document priority allocation in cluster policy
- Monitor for `ANPWithDuplicatePriorityEvent` events

---

### Scenario 4: Named Ports Not Resolving

**Symptoms**:
- ANP ingress rule with `namedPort: http` not matching traffic
- Address Set or ACL not created for named port
- No error in controller logs

**Diagnosis**:
```bash
# 1. Check ANP rule configuration
kubectl get anp allow-http -o jsonpath='{.spec.ingress[0].ports}'
# Expected: [{"namedPort": "http"}]

# 2. Check pod container ports
kubectl get pod <peer-pod> -o jsonpath='{.spec.containers[*].ports}'
# Expected: Port with name "http"

# 3. Check ACL match in NBDB
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=allow-http'
# Expected: ACL with match like "ip4.src == 10.244.0.5 && tcp && tcp.src == 8080"

# 4. Check controller logs for named port resolution
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "namedPort"
```

**Common Causes**:
1. **No container port with matching name**: Pod has port 8080 but no `name: http`
2. **Pod not running**: Named port resolution requires pod IPs, which are allocated after pod is running
3. **Named port on egress with node/network peer**: Named ports only work with pod peers (not nodes or CIDR networks)
4. **Case mismatch**: Named port is case-sensitive (`http` ≠ `HTTP`)

**Resolution**:
```bash
# Fix container port name
kubectl edit pod <peer-pod>
# Add:
# ports:
# - name: http
#   containerPort: 8080
#   protocol: TCP

# Verify pod is running
kubectl wait --for=condition=Ready pod/<peer-pod> --timeout=60s

# Update ANP to use port number instead of named port
kubectl patch anp allow-http --type=json -p='[
  {"op": "replace", "path": "/spec/ingress/0/ports/0", "value": {"port": 8080, "protocol": "TCP"}}
]'
```

**Prevention**:
- Standardize named ports across deployments (e.g., `http`, `metrics`, `admin`)
- Use port numbers for node/network peers
- Document required container port names in ANP documentation

---

### Scenario 5: Stale ACLs After ANP Deletion

**Symptoms**:
- Deleted ANP, but ACLs still present in NBDB
- Port_Group still exists after ANP deletion
- Pods still affected by deleted policy

**Diagnosis**:
```bash
# 1. Verify ANP is deleted
kubectl get anp stale-policy
# Expected: Error from server (NotFound)

# 2. Check Port_Group in NBDB
ovn-nbctl list Port_Group | grep anp_stale-policy
# Expected: No results

# 3. Check for stale ACLs
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=stale-policy'
# Expected: No results

# 4. Check controller cache (via logs)
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Deleting Admin Network Policy stale-policy"
# Expected: "Deleting Admin Network Policy stale-policy"
```

**Common Causes**:
1. **Controller not running during deletion**: ANP deleted while controller was down
2. **NBDB transaction failure**: Delete operation failed but not retried
3. **Finalizer blocking deletion**: ANP has finalizer preventing Kubernetes deletion
4. **External ID mismatch**: Port_Group/ACL has different external IDs (wrong controller name)

**Resolution**:
```bash
# Manual cleanup of stale Port_Group
ovn-nbctl destroy Port_Group anp_stale-policy

# Manual cleanup of stale ACLs
for acl_uuid in $(ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=stale-policy' | grep _uuid | awk '{print $3}'); do
    ovn-nbctl destroy ACL $acl_uuid
done

# Manual cleanup of stale Address_Sets
for as_uuid in $(ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' 'external_ids:"k8s.ovn.org/name"=stale-policy' | grep _uuid | awk '{print $3}'); do
    ovn-nbctl destroy Address_Set $as_uuid
done

# Restart controller to trigger repair
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

**Prevention**:
- Monitor NBDB for orphaned objects: `ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy'`
- Run repair logic periodically (already happens on controller restart)
- Use `kubectl delete anp --wait` to ensure deletion completes

---

## Metrics & Observability

### Prometheus Metrics

The controller exposes custom metrics via Prometheus:

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_admin_network_policies_rules` | Gauge | `direction`, `action` | Total number of ANP rules across all ANPs |
| `ovnkube_controller_baseline_admin_network_policies_rules` | Gauge | `direction`, `action` | Total number of BANP rules |
| `ovnkube_controller_admin_network_policies` | Gauge | - | Number of ANPs in cluster |
| `ovnkube_controller_baseline_admin_network_policies` | Gauge | - | Number of BANPs in cluster (0 or 1) |

**Metric Labels**:
- `direction`: `ingress` or `egress`
- `action`: `Allow`, `Deny`, or `Pass` (ANP only; BANP has no `Pass`)

**Example Queries**:
```promql
# Total ANP rules by action
sum(ovnkube_controller_admin_network_policies_rules) by (action)

# Egress deny rules (potential security policies)
ovnkube_controller_admin_network_policies_rules{direction="egress", action="Deny"}

# Rule count per direction
sum(ovnkube_controller_admin_network_policies_rules) by (direction)
```

**Metrics Collection**:
```go
func (c *Controller) Collect(ch chan<- prometheus.Metric) {
    aRuleCount := c.fetchANPRuleCountMetric(false)
    for direction, actions := range aRuleCount {
        for action, count := range actions {
            ch <- prometheus.MustNewConstMetric(
                anpRuleCountDesc,
                prometheus.GaugeValue,
                float64(count),
                direction,
                action,
            )
        }
    }
    // ... BANP metrics ...
}
```

### Common Metrics

**Work Queue Metrics**: The client-go work queue metrics are registered with the `ovnkube_controller_workqueue_` prefix (`go-controller/pkg/metrics/workqueue.go`), and only when scale metrics are enabled (`--metrics-enable-scale`, helm value `global.enableMetricsScale`).

| Metric | Labels | Description |
|--------|--------|-------------|
| `ovnkube_controller_workqueue_depth` | `name="adminNetworkPolicy"` | Current number of items in ANP queue |
| `ovnkube_controller_workqueue_depth` | `name="baselineAdminNetworkPolicy"` | Current number of items in BANP queue |
| `ovnkube_controller_workqueue_depth` | `name="anpNamespaces"` | Current number of namespace events queued |
| `ovnkube_controller_workqueue_depth` | `name="anpPods"` | Current number of pod events queued |
| `ovnkube_controller_workqueue_depth` | `name="anpNodes"` | Current number of node events queued |
| `ovnkube_controller_workqueue_adds_total` | `name="adminNetworkPolicy"` | Total number of ANP events added |
| `ovnkube_controller_workqueue_retries_total` | `name="adminNetworkPolicy"` | Total number of ANP reconciliation retries |
| `ovnkube_controller_workqueue_longest_running_processor_seconds` | `name="adminNetworkPolicy"` | Longest running ANP reconciliation |

**Example Queries**:
```promql
# ANP queue backlog
ovnkube_controller_workqueue_depth{name="adminNetworkPolicy"}

# ANP reconciliation failure rate
rate(ovnkube_controller_workqueue_retries_total{name="adminNetworkPolicy"}[5m])

# Slow ANP reconciliations (> 5s)
ovnkube_controller_workqueue_longest_running_processor_seconds{name="adminNetworkPolicy"} > 5
```

### Logs

**Key Log Messages**:

| Log Level | Message Pattern | Meaning |
|-----------|-----------------|---------|
| `V(3)` | `Adding Admin Network Policy %s` | ANP created |
| `V(3)` | `Updating Admin Network Policy %s: anpPriority: %v, ...` | ANP spec updated |
| `V(3)` | `Deleting Admin Network Policy %s` | ANP deleted |
| `V(3)` | `ANP %s with priority %d was updated` | Full recompute triggered (rule count changed) |
| `V(4)` | `Namespace %s started to match ANP %s subject, requeuing...` | Namespace labels changed to match subject |
| `V(5)` | `Processing sync for Admin Network Policy %s` | Starting reconciliation |
| `V(5)` | `Finished syncing Admin Network Policy %s : %v` | Reconciliation completed (duration) |
| `V(5)` | `Adding peerAddresses %+v to address-set %s for ANP %s` | Incremental update to Address_Set |
| `Warning` | `Warning against attempting to add ANP %s with priority %d when at least one other ANP %s, exists with the same priority` | Priority collision detected |
| `Error` | `Failed to repair Admin Network Policy %s: %v` | Startup repair failed |

**Log Query Examples**:
```bash
# Check for ANP reconciliation errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i "error.*admin network policy"

# Check for slow reconciliations (> 1s)
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Finished syncing Admin Network Policy" | awk '$NF > 1s'

# Check for priority collisions
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "conflicting priority"

# Debug namespace/pod matching
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller --since=1h | grep -E "started to match|used to match"
```

### Events

The controller emits Kubernetes events on ANP objects:

| Event Type | Reason | Message | Trigger |
|------------|--------|---------|---------|
| `Warning` | `ANPWithUnsupportedPriorityEvent` | "This ANP %s has an unsupported priority %d; Please update the priority to a value between 0(highest priority) and 99(lowest priority)" | ANP priority > 99 |
| `Warning` | `ANPWithDuplicatePriorityEvent` | "This ANP %s has a conflicting priority with ANP %s: Please verify your rules are non-overlapping..." | Two ANPs with same priority |

**Query Events**:
```bash
# Check ANP events
kubectl describe anp <anp-name>

# All ANP warnings
kubectl get events -A --field-selector involvedObject.kind=AdminNetworkPolicy,type=Warning
```

### Health Checks

**Readiness**:
- Controller has no explicit readiness probe
- Considered ready when all informer caches are synced
- Check via controller startup logs:
  ```
  I0416 10:00:00.123456 1 admin_network_policy_controller.go:231] Waiting for informer caches to sync
  I0416 10:00:01.234567 1 admin_network_policy_controller.go:235] Repairing Admin Network Policies
  ```

**Liveness**:
- No explicit liveness probe
- If controller crashes, ovnkube-controller container restarts

**Manual Health Check**:
```bash
# Check if controller is processing events
kubectl annotate anp test-anp dummy=healthcheck --overwrite
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller --tail=10 | grep "test-anp"
# Expected: "Processing sync for Admin Network Policy test-anp"

# Check work queue depth (needs --metrics-enable-scale; <node IP>:9410 in the helm deployment)
curl -s http://<node IP>:9410/metrics | grep 'ovnkube_controller_workqueue_depth{name="adminNetworkPolicy"}'
```

---

## Performance

### Resource Requirements

**CPU Usage**:
- **Idle**: 5-10 mCPU (no ANP churn)
- **Steady State**: 20-50 mCPU (periodic namespace/pod updates)
- **Peak**: 200-500 mCPU (ANP creation with 1000s of matching pods)

**Memory Usage**:
- **Baseline**: 50-100 MB (controller overhead)
- **Per ANP**: 1-5 MB (cache for subject, peers, rules)
- **Per Rule**: 100-500 KB (peer address cache, named ports)
- **Typical Cluster** (10 ANPs, 50 rules total): 150-200 MB

**NBDB Impact**:
- **Per ANP**: 1 Port_Group + N ACLs + N Address_Sets (N = rule count)
- **Example**: ANP with 5 ingress rules, 3 egress rules → 1 PG + ~16 ACLs + 8 AS
- **ACL Count Formula**: `1-6 ACLs per rule` (depends on port config)

### Latency

**Reconciliation Times**:

| Operation | Typical Latency | Worst Case |
|-----------|-----------------|------------|
| ANP Create (empty subject) | 10-50ms | 200ms |
| ANP Create (100 subject pods) | 100-500ms | 2s |
| ANP Update (add 1 rule) | 50-200ms | 1s |
| Pod Add (matches 1 ANP subject) | 20-100ms | 500ms |
| Namespace Label Change (matches 5 ANPs) | 100-500ms | 2s |

**Factors Affecting Latency**:
- Number of matching pods (subject + peers)
- Number of rules per ANP
- Named port complexity (many containers × many ports)
- NBDB transaction time (network latency, NBDB load)

### Throughput

**Event Processing Rate**:

| Event Type | Max Rate (events/sec) | Bottleneck |
|------------|----------------------|------------|
| ANP Create/Update | 10-20/s | NBDB transactions |
| Pod Add/Update | 100-200/s | Peer address expansion |
| Namespace Update | 50-100/s | ANP requeuing |

**Scalability Limits**:

| Metric | Limit | Reason |
|--------|-------|--------|
| ANPs per cluster | 100-200 | Global lock contention, priority collision risk |
| Rules per ANP | 100 (API limit) | ACL count grows linearly |
| Subject pods per ANP | 10,000 | Port_Group size, reconciliation time |
| Peer pods per rule | 10,000 | Address_Set size |
| Named ports per rule | 100 | Combinatorial explosion |

### Optimization Strategies

**1. Incremental Updates**

The controller uses delta reconciliation to minimize NBDB operations:
```go
// Only update changed address set entries
addressesToAdd := desiredRule.peerAddresses.Difference(currentRule.peerAddresses)
addressesToRemove := currentRule.peerAddresses.Difference(desiredRule.peerAddresses)

if len(addressesToAdd) > 0 {
    addrOps, err := as.AddAddressesReturnOps(addressesToAdd.UnsortedList())
    ops = append(ops, addrOps...)
}
```

**2. Short-Circuit Evaluation**

Namespace/pod event handlers exit early when no ANP is affected:
```go
func (c *Controller) setNamespaceForANP(namespace *corev1.Namespace, anpCache *adminNetworkPolicyState, queue workqueue.TypedRateLimitingInterface[string]) {
    // Check subject first (most common case)
    if _, ok := anpCache.subject.namespaces[namespace.Name]; ok {
        queue.Add(anpCache.name)
        return  // Early exit, no need to check peers
    }
    // ... check peers ...
}
```

**3. Batching**

All NBDB operations are batched into a single transaction:
```go
ops := []ovsdb.Operation{}
ops = append(ops, addrSetOps...)
ops, err = libovsdbops.CreateOrUpdateACLsOps(c.nbClient, ops, desiredACLs...)
ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(c.nbClient, ops, pg)
_, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
```

**4. Caching**

Internal cache reduces Kubernetes API calls:
```go
// anpCache stores full ANP state to avoid re-parsing API objects
c.anpCache[anp.Name] = desiredANPState

// Pod/namespace/node caches in adminNetworkPolicyState
anp.subject.namespaces = map[string]sets.Set[string]{}  // namespace -> pod set
rule.peers[0].namespaces = map[string]sets.Set[string]{}  // namespace -> pod set
```

---

## Interconnect Mode Specifics

### Database Scope

**NBDB Access**: Local zone NBDB (per-node standalone database)

Each zone controller creates/updates ACLs and Port_Groups in its **local NBDB**. However, Address_Sets contain IPs from **all zones** to ensure consistent policy evaluation.

**Example**:
```
Zone A (Node 1):
  - Pod web-1 (10.244.0.5) in namespace "frontend"
  - Port_Group anp_allow-frontend contains web-1's LSP (zone-local)
  - Address_Set anp_allow-frontend_ingress_0 = {10.244.0.5, 10.244.1.10} (cluster-wide)

Zone B (Node 2):
  - Pod web-2 (10.244.1.10) in namespace "frontend"
  - Port_Group anp_allow-frontend contains web-2's LSP (zone-local)
  - Address_Set anp_allow-frontend_ingress_0 = {10.244.0.5, 10.244.1.10} (cluster-wide)
```

**Why Address_Sets are Cluster-Wide**:
- Traffic from pod in Zone A to pod in Zone B must match peer address set
- Each zone's NBDB needs the same address set content to evaluate ACLs correctly

### Cross-Zone Communication

ANP ACLs apply to **all traffic** (intra-zone and inter-zone):

**Intra-Zone** (Pod in Zone A → Pod in Zone A):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. OVN evaluates ACLs on web-1's LSP
3. ACL matches: inport == @anp_allow-frontend && ip4.dst == $anp_allow-frontend_ingress_0
4. Action: allow-related
5. Packet forwarded to destination LSP (same zone)
```

**Inter-Zone** (Pod in Zone A → Pod in Zone B):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. OVN evaluates ACLs on web-1's LSP (Zone A NBDB)
3. ACL matches: inport == @anp_allow-frontend && ip4.dst == $anp_allow-frontend_ingress_0
4. Action: allow-related
5. Packet forwarded via transit switch to Zone B
6. OVN in Zone B evaluates ACLs on destination LSP (Zone B NBDB)
7. ACL matches: ip4.src == $anp_allow-frontend_ingress_0 && ...
8. Packet delivered to destination pod
```

**Key Point**: ACLs are evaluated **twice** for inter-zone traffic (once on egress in source zone, once on ingress in destination zone).

### NBDB Operations

**Port_Group Operations**:
```go
// Create Port_Group (zone-local ports only)
pg := libovsdbutil.BuildPortGroup(pgDbIDs, desiredPorts, desiredACLs)
ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(c.nbClient, ops, pg)
```

**ACL Operations**:
```go
// Create/Update ACLs (attached to Port_Group)
ops, err = libovsdbops.CreateOrUpdateACLsOps(c.nbClient, ops, c.GetSamplingConfig(), desiredACLs...)
```

**Address_Set Operations**:
```go
// Create/Update Address_Set (cluster-wide IPs)
asIndex := GetANPPeerAddrSetDbIDs(anpName, "ingress", "0", c.controllerName, false)
_, addrSetOps, err := c.addressSetFactory.NewAddressSetOps(asIndex, rule.peerAddresses.UnsortedList())
ops = append(ops, addrSetOps...)
```

**Incremental Updates**:
```go
// Add IPs to existing Address_Set
as, err := c.addressSetFactory.GetAddressSet(asIndex)
addrOps, err := as.AddAddressesReturnOps(addressesToAdd.UnsortedList())
ops = append(ops, addrOps...)
```

---

## Code-Level Details

### Data Structures

**Controller Struct**:
```go
type Controller struct {
    controllerName string
    nbClient      libovsdbclient.Client

    // ANP/BANP caches
    anpCache       map[string]*adminNetworkPolicyState  // ANP name → state
    anpPriorityMap map[int32]string                     // Priority → ANP name (for collision detection)
    banpCache      *adminNetworkPolicyState             // Singleton BANP state

    // Work queues
    anpQueue           workqueue.TypedRateLimitingInterface[string]
    banpQueue          workqueue.TypedRateLimitingInterface[string]
    anpNamespaceQueue  workqueue.TypedRateLimitingInterface[string]
    anpPodQueue        workqueue.TypedRateLimitingInterface[string]
    anpNodeQueue       workqueue.TypedRateLimitingInterface[string]

    // Informers/Listers
    anpLister       anplister.AdminNetworkPolicyLister
    banpLister      anplister.BaselineAdminNetworkPolicyLister
    anpNamespaceLister corev1listers.NamespaceLister
    anpPodLister       corev1listers.PodLister
    anpNodeLister      corev1listers.NodeLister

    // Utilities
    addressSetFactory addressset.AddressSetFactory
    nodeName          string  // node managed by this controller
    eventRecorder     record.EventRecorder
    observManager     *observability.Manager
}
```

**adminNetworkPolicyState** (Internal Cache):
```go
type adminNetworkPolicyState struct {
    name         string                              // ANP name
    anpPriority  int32                               // API priority (0-99 for ANP, 0 for BANP)
    ovnPriority  int32                               // OVN ACL priority (30000-20100)
    subject      *adminNetworkPolicySubject          // Subject selector + matched pods
    ingressRules []*gressRule                        // Ingress rules
    egressRules  []*gressRule                        // Egress rules
    aclLoggingParams *libovsdbutil.ACLLoggingLevels  // ACL logging config
}

type adminNetworkPolicySubject struct {
    namespaceSelector labels.Selector            // Subject namespace selector
    podSelector       labels.Selector            // Subject pod selector
    namespaces        map[string]sets.Set[string]  // Namespace → pod set
    podPorts          sets.Set[string]           // LSP UUIDs
}

type gressRule struct {
    name          string
    priority      int32                          // OVN ACL priority
    gressIndex    int32                          // Rule index in API (0, 1, 2, ...)
    gressPrefix   string                         // "ingress" or "egress"
    action        string                         // "allow-related", "drop", "pass"
    peers         []*adminNetworkPolicyPeer      // Peer selectors
    ports         []*libovsdbutil.NetworkPolicyPort  // Port/protocol specs
    peerAddresses sets.Set[string]               // All peer IPs (cluster-wide)
    namedPorts    map[string][]libovsdbutil.NamedNetworkPolicyPort  // Named port resolutions
}

type adminNetworkPolicyPeer struct {
    namespaceSelector labels.Selector
    podSelector       labels.Selector
    nodeSelector      labels.Selector            // Egress only
    namespaces        map[string]sets.Set[string]  // Namespace → pod set
    nodes             sets.Set[string]           // Node names
}
```

### Key Methods

**NewController** (Initialization):
```go
func NewController(
    controllerName string,
    nbClient libovsdbclient.Client,
    anpClient anpclientset.Interface,
    anpInformer anpinformer.AdminNetworkPolicyInformer,
    banpInformer anpinformer.BaselineAdminNetworkPolicyInformer,
    namespaceInformer corev1informers.NamespaceInformer,
    podInformer corev1informers.PodInformer,
    nodeInformer corev1informers.NodeInformer,
    addressSetFactory addressset.AddressSetFactory,
    nodeName string,
    recorder record.EventRecorder,
    observManager *observability.Manager) (*Controller, error)
```

**Run** (Main Event Loop):
```go
func (c *Controller) Run(threadiness int, stopCh <-chan struct{}) {
    // Wait for caches to sync
    util.WaitForInformerCacheSyncWithTimeout(c.controllerName, stopCh, c.anpCacheSynced, c.banpCacheSynced, c.anpNamespaceSynced, c.anpPodSynced)

    // Run repair at startup
    c.repairAdminNetworkPolicies()
    c.repairBaselineAdminNetworkPolicy()

    // Start workers (threadiness goroutines per queue)
    for i := 0; i < threadiness; i++ {
        go c.runANPWorker(wg)
        go c.runBANPWorker(wg)
        go c.runANPNamespaceWorker(wg)
        go c.runANPPodWorker(wg)
        go c.runANPNodeWorker(wg)
    }

    <-stopCh
    c.anpQueue.ShutDown()
    // ...
}
```

**syncAdminNetworkPolicy** (Main Reconciliation Entry Point):
```go
func (c *Controller) syncAdminNetworkPolicy(key string) error {
    c.Lock()
    defer c.Unlock()

    _, anpName, err := cache.SplitMetaNamespaceKey(key)
    anp, err := c.anpLister.Get(anpName)

    if anp == nil {
        return c.clearAdminNetworkPolicy(anpName)
    }

    err = c.ensureAdminNetworkPolicy(anp)
    if err != nil {
        _ = c.updateANPStatusToNotReady(anp.Name, err.Error())
        return err
    }
    _ = c.updateANPStatusToReady(anp.Name)
    return nil
}
```

**ensureAdminNetworkPolicy** (Create or Update Logic):
```go
func (c *Controller) ensureAdminNetworkPolicy(anp *anpapi.AdminNetworkPolicy) error {
    // Validate priority
    if anp.Spec.Priority > ovnkSupportedPriorityUpperBound {
        return ErrorANPPriorityUnsupported
    }

    // Build desired state
    desiredANPState, err := newAdminNetworkPolicyState(anp)
    portGroupName := c.getANPPortGroupName(desiredANPState.name, false)
    desiredPorts, err := c.convertANPSubjectToLSPs(desiredANPState)
    err = c.expandANPRulePeers(desiredANPState)
    desiredACLs := c.convertANPRulesToACLs(desiredANPState, currentANPState, portGroupName, &atLeastOneRuleUpdated, false)

    // Create or update
    currentANPState, loaded := c.anpCache[anp.Name]
    if !loaded {
        err = c.createNewANP(desiredANPState, desiredACLs, desiredPorts, false)
        c.anpCache[anp.Name] = desiredANPState
        metrics.IncrementANPCount()
    } else {
        err = c.updateExistingANP(currentANPState, desiredANPState, atLeastOneRuleUpdated, hasPriorityChanged, false, desiredACLs)
        c.anpCache[anp.Name] = desiredANPState
    }

    return err
}
```

**createNewANP** (NBDB Transaction):
```go
func (c *Controller) createNewANP(desiredANPState *adminNetworkPolicyState, desiredACLs []*nbdb.ACL, desiredPorts []*nbdb.LogicalSwitchPort, isBanp bool) error {
    ops := []ovsdb.Operation{}

    // Create Address_Sets
    addrSetOps, err := c.constructOpsForRuleChanges(desiredANPState, isBanp)
    ops = append(ops, addrSetOps...)

    // Create ACLs
    ops, err = libovsdbops.CreateOrUpdateACLsOps(c.nbClient, ops, c.GetSamplingConfig(), desiredACLs...)

    // Create Port_Group
    pgDbIDs := GetANPPortGroupDbIDs(desiredANPState.name, isBanp, c.controllerName)
    pg := libovsdbutil.BuildPortGroup(pgDbIDs, desiredPorts, desiredACLs)
    ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(c.nbClient, ops, pg)

    // Execute transaction
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    return err
}
```

**clearAdminNetworkPolicy** (Cleanup on Deletion):
```go
func (c *Controller) clearAdminNetworkPolicy(anpName string) error {
    anp, loaded := c.anpCache[anpName]
    if !loaded {
        return nil
    }

    // Delete Port_Group (ACLs auto-deleted)
    portGroupName := c.getANPPortGroupName(anp.name, false)
    err := libovsdbops.DeletePortGroups(c.nbClient, portGroupName)

    // Delete Address_Sets
    err = c.clearASForPeers(anp.name, libovsdbops.AddressSetAdminNetworkPolicy)

    // Update caches
    delete(c.anpPriorityMap, anp.anpPriority)
    delete(c.anpCache, anpName)
    metrics.DecrementANPCount()

    return nil
}
```

### Update Filters

**ANP Update Filter**:
```go
func (c *Controller) onANPUpdate(oldObj, newObj interface{}) {
    oldANP := oldObj.(*anpapi.AdminNetworkPolicy)
    newANP := newObj.(*anpapi.AdminNetworkPolicy)

    // Ignore resync and deleted objects
    if oldANP.ResourceVersion == newANP.ResourceVersion || !newANP.GetDeletionTimestamp().IsZero() {
        return
    }

    // Only process spec or ACL logging annotation changes
    oldANPACLAnnotation := oldANP.Annotations[util.AclLoggingAnnotation]
    newANPACLAnnotation := newANP.Annotations[util.AclLoggingAnnotation]
    if reflect.DeepEqual(oldANP.Spec, newANP.Spec) && oldANPACLAnnotation == newANPACLAnnotation {
        return
    }

    c.anpQueue.Add(key)
}
```

**Namespace Update Filter**:
```go
func (c *Controller) onANPNamespaceUpdate(oldObj, newObj interface{}) {
    oldNamespace := oldObj.(*corev1.Namespace)
    newNamespace := newObj.(*corev1.Namespace)

    // Ignore resync and deleted objects
    if oldNamespace.ResourceVersion == newNamespace.ResourceVersion || !newNamespace.GetDeletionTimestamp().IsZero() {
        return
    }

    // Only process label changes
    oldNamespaceLabels := labels.Set(oldNamespace.Labels)
    newNamespaceLabels := labels.Set(newNamespace.Labels)
    if labels.Equals(oldNamespaceLabels, newNamespaceLabels) {
        return
    }

    c.anpNamespaceQueue.Add(key)
}
```

**Pod Update Filter**:
```go
func (c *Controller) onANPPodUpdate(oldObj, newObj interface{}) {
    oldPod := oldObj.(*corev1.Pod)
    newPod := newObj.(*corev1.Pod)

    // Ignore resync and deleted objects
    if oldPod.ResourceVersion == newPod.ResourceVersion || !newPod.GetDeletionTimestamp().IsZero() {
        return
    }

    // Only process label changes, IP changes, running state changes, completed state changes
    oldPodLabels := labels.Set(oldPod.Labels)
    newPodLabels := labels.Set(newPod.Labels)
    oldPodIPs, _ := util.GetPodIPsOfNetwork(oldPod, &util.DefaultNetInfo{}, nil)
    newPodIPs, _ := util.GetPodIPsOfNetwork(newPod, &util.DefaultNetInfo{}, nil)
    oldPodRunning := util.PodRunning(oldPod)
    newPodRunning := util.PodRunning(newPod)
    oldPodCompleted := util.PodCompleted(oldPod)
    newPodCompleted := util.PodCompleted(newPod)

    if labels.Equals(oldPodLabels, newPodLabels) &&
        len(oldPodIPs) == len(newPodIPs) &&
        oldPodRunning == newPodRunning &&
        oldPodCompleted == newPodCompleted {
        return
    }

    c.anpPodQueue.Add(key)
}
```

**Node Update Filter**:
```go
func (c *Controller) onANPNodeUpdate(oldObj, newObj interface{}) {
    oldNode := oldObj.(*corev1.Node)
    newNode := newObj.(*corev1.Node)

    // Ignore resync and deleted objects
    if oldNode.ResourceVersion == newNode.ResourceVersion || !newNode.GetDeletionTimestamp().IsZero() {
        return
    }

    // Only process label changes or host CIDR annotation changes
    oldNodeLabels := labels.Set(oldNode.Labels)
    newNodeLabels := labels.Set(newNode.Labels)
    isHostCIDRsAltered := util.NodeHostCIDRsAnnotationChanged(oldNode, newNode)

    if labels.Equals(oldNodeLabels, newNodeLabels) && !isHostCIDRsAltered {
        return
    }

    c.anpNodeQueue.Add(key)
}
```

---

## API Reference

### AdminNetworkPolicy API

**API Group**: `policy.networking.k8s.io/v1alpha1`
**Kind**: `AdminNetworkPolicy`
**Scope**: Cluster

**Spec Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `priority` | `int32` | Yes | Priority value (0-1000 in API, 0-99 supported by OVN-K). Lower number = higher priority. |
| `subject` | `AdminNetworkPolicySubject` | Yes | Pods to which this policy applies (via namespace/pod selectors). |
| `ingress` | `[]AdminNetworkPolicyIngressRule` | No | List of ingress rules (max 100). |
| `egress` | `[]AdminNetworkPolicyEgressRule` | No | List of egress rules (max 100). |

**AdminNetworkPolicySubject**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `namespaces` | `metav1.LabelSelector` | No | Namespace selector. If omitted, matches all namespaces. |
| `pods` | `metav1.LabelSelector` | No | Pod selector within matching namespaces. If omitted, matches all pods. |

**AdminNetworkPolicyIngressRule**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | `string` | No | Rule identifier (max 100 chars). |
| `action` | `AdminNetworkPolicyRuleAction` | Yes | `Allow`, `Deny`, or `Pass`. |
| `from` | `[]AdminNetworkPolicyIngressPeer` | Yes | List of ingress peers (min 1, max 100). |
| `ports` | `[]AdminNetworkPolicyPort` | No | Port/protocol specifications (max 100). |

**AdminNetworkPolicyIngressPeer**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `namespaces` | `metav1.LabelSelector` | No | Namespace selector for pod peers. |
| `pods` | `metav1.LabelSelector` | No | Pod selector within matching namespaces. |

**AdminNetworkPolicyEgressRule**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | `string` | No | Rule identifier (max 100 chars). |
| `action` | `AdminNetworkPolicyRuleAction` | Yes | `Allow`, `Deny`, or `Pass`. |
| `to` | `[]AdminNetworkPolicyEgressPeer` | Yes | List of egress peers (min 1, max 100). |
| `ports` | `[]AdminNetworkPolicyPort` | No | Port/protocol specifications (max 100). |

**AdminNetworkPolicyEgressPeer**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `namespaces` | `metav1.LabelSelector` | No | Namespace selector for pod peers. |
| `pods` | `metav1.LabelSelector` | No | Pod selector within matching namespaces. |
| `nodes` | `metav1.LabelSelector` | No | Node selector (egress only, for node host IPs). |
| `networks` | `[]CIDR` | No | CIDR ranges (e.g., `0.0.0.0/0` for internet). |

**AdminNetworkPolicyPort**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `port` | `intstr.IntOrString` | No | Port number (1-65535) or port range ("8000-9000"). |
| `namedPort` | `string` | No | Named port (references container port name). |
| `protocol` | `corev1.Protocol` | No | `TCP`, `UDP`, or `SCTP` (default: `TCP`). |

**Example YAML**:
```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: cluster-egress-policy
  annotations:
    k8s.ovn.org/acl-logging: '{"deny":"alert", "allow":"info"}'
spec:
  priority: 10
  subject:
    namespaceSelector:
      matchLabels:
        environment: production
  egress:
  - name: deny-external
    action: Deny
    to:
    - networks:
      - 0.0.0.0/0
  - name: allow-internal
    action: Allow
    to:
    - namespaceSelector:
        matchLabels:
          internal: "true"
    ports:
    - port: 443
      protocol: TCP
  - name: allow-dns
    action: Allow
    to:
    - namespaceSelector: {}  # All namespaces
      pods:
        matchLabels:
          app: coredns
    ports:
    - port: 53
      protocol: UDP
```

### BaselineAdminNetworkPolicy API

**API Group**: `policy.networking.k8s.io/v1alpha1`
**Kind**: `BaselineAdminNetworkPolicy`
**Scope**: Cluster (singleton, must be named `default`)

**Spec Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `subject` | `AdminNetworkPolicySubject` | Yes | Pods to which this policy applies. |
| `ingress` | `[]BaselineAdminNetworkPolicyIngressRule` | No | List of ingress rules (max 100). |
| `egress` | `[]BaselineAdminNetworkPolicyEgressRule` | No | List of egress rules (max 100). |

**Differences from ANP**:
- No `priority` field (fixed OVN priority: 20000)
- Only `Allow` and `Deny` actions (no `Pass`)
- Singleton object (must be named `default`)

**Example YAML**:
```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: BaselineAdminNetworkPolicy
metadata:
  name: default
spec:
  subject:
    namespaceSelector: {}  # All namespaces
  ingress:
  - action: Deny
    from:
    - networks:
      - 0.0.0.0/0
  egress:
  - action: Allow
    to:
    - namespaceSelector: {}  # Allow internal cluster traffic
```

---

## References

### Related Controllers

**Upstream Dependencies**:
- **Default Network Controller** (Tier 2): Creates LSPs referenced by ANP Port_Groups

**Peer Controllers** (Zone-Level):
- **Network Policy Controller**: Namespace-scoped NetworkPolicy (lower priority than ANP)
- **Egress Firewall Controller**: Namespace egress filtering (complementary to ANP egress rules)

**Downstream Dependencies**:
- None (terminal controller)

### Architecture Documents

- **C3 Component Diagram**: [ovn-controller.md](../../architecture/c4/components/ovn-controller.md)
- **C2 Container Diagram**: [container.md](../../architecture/c4/container.md)
- **Architecture Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

**Upstream API Spec**:
- [Network Policy API](https://network-policy-api.sigs.k8s.io/)
- [AdminNetworkPolicy KEP](https://github.com/kubernetes/enhancements/tree/master/keps/sig-network/2091-admin-network-policy)
- [API Reference](https://network-policy-api.sigs.k8s.io/reference/spec/)

**OVN Documentation**:
- [OVN ACL](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#ACL_TABLE)
- [OVN Port_Group](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Port_Group_TABLE)
- [OVN Address_Set](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Address_Set_TABLE)

**Related Issues**:
- [Priority Collision Behavior](https://github.com/kubernetes-sigs/network-policy-api/issues/216)
- [Network Policy API Feature Requests](https://github.com/kubernetes-sigs/network-policy-api/issues)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial Admin Network Policy controller documentation (Phase 2, Week 7-8) |

---

**Next Controller**: Network Policy Controller (namespace-scoped NetworkPolicy enforcement)

<!-- code-validated: d1130b92a 2026-12-02 -->
