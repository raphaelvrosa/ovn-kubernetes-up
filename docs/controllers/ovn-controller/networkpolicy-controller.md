---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Network Policy Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **API Group**: `networking.k8s.io/v1`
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

The **Network Policy Controller** implements the standard Kubernetes [NetworkPolicy API](https://kubernetes.io/docs/concepts/services-networking/network-policies/), providing **namespace-scoped** network isolation and traffic filtering.

**Key Capabilities**:
- Namespace-scoped pod selection (podSelector within namespace)
- Ingress and egress traffic filtering
- Peer selection via pod/namespace selectors and IP blocks (CIDR)
- Named port resolution for ingress/egress rules
- Default deny behavior (implicit isolation when any policy selects a pod)
- ACL logging via namespace annotations
- Stateless ACL support via policy annotation

**Relationship to Other Policy Types**:
```
Policy Evaluation Order:
1. AdminNetworkPolicy (priority 0-99 → OVN 30000-20100)
2. NetworkPolicy (namespace-scoped → OVN 1000-2000 range)  ← This controller
3. BaselineAdminNetworkPolicy (cluster default → OVN 20000)
```

NetworkPolicy rules have **lower priority** than AdminNetworkPolicy but **higher priority** than BaselineAdminNetworkPolicy.

**Default Deny Semantics**:
- If **no NetworkPolicy** selects a pod, all traffic is allowed (implicit allow-all)
- If **any NetworkPolicy** selects a pod, unmatched traffic is denied (implicit default deny)
- Default deny is implemented per-namespace via shared Port_Groups

### Deployment

**Pod**: `ovnkube-node` (DaemonSet)
**Container**: `ovnkube-controller` (shared with other zone controllers)
**Replicas**: 1 per node (zone-scoped)
**Metrics Port**: 9108
**Leader Election**: No (zone-local reconciliation)

### API Versions

| CRD | API Version | Group | Scope |
|-----|-------------|-------|-------|
| NetworkPolicy | `v1` (GA) | `networking.k8s.io` | Namespace |

### Source Code

**Primary Files**:
```
go-controller/pkg/ovn/
├── base_network_controller_policy.go            # Core policy logic, default deny port groups
├── network_controller_policy_event_handler.go   # Event handlers for dynamic watchers
├── default_network_controller_policy.go         # NetworkPolicy CRUD operations
├── gress_policy.go                              # Ingress/egress rule management
├── address_set.go                               # Peer address set management
└── base_network_controller_multipolicy.go       # Multi-network policy support
```

**Lines of Code**: ~4500 lines across 6 files

---

## Architecture

### Component Diagram

```mermaid
graph TB
    subgraph "Kubernetes API Server"
        NP[NetworkPolicy]
        NS[Namespace]
        POD[Pod]
    end

    subgraph "ovnkube-controller (per-node)"
        subgraph "Network Policy Controller"
            NPQ[NetworkPolicy<br/>RetryFramework]
            LOCALQ[LocalPodSelector<br/>Handlers per policy]
            PEERQ[PeerSelector<br/>Handlers per rule]
            NSQ[Namespace Handlers<br/>per namespace selector]
            CACHE[Policy Cache<br/>+ localPods map]
        end
    end

    subgraph "OVN Northbound Database (Local)"
        DDPG[Default Deny Port_Groups<br/>per namespace]
        NPPG[NetworkPolicy Port_Groups<br/>per policy]
        ACL[ACL<br/>per rule]
        AS[Address_Sets<br/>per peer selector]
        LSP[Logical_Switch_Port]
    end

    NP -->|Watch| NPQ
    NS -->|Watch ACL Logging| NPQ

    NPQ -->|Create Policy| LOCALQ
    NPQ -->|Create Dynamic Watchers| PEERQ
    NPQ -->|Create Dynamic Watchers| NSQ

    LOCALQ -->|Watch Pods<br/>Matching podSelector| POD
    PEERQ -->|Watch Pods<br/>Matching peer selectors| POD
    NSQ -->|Watch Namespaces<br/>Matching peer selectors| NS

    LOCALQ -->|Update| CACHE
    PEERQ -->|Update| CACHE

    CACHE -->|Create/Update/Delete| DDPG
    CACHE -->|Create/Update/Delete| NPPG
    CACHE -->|Create/Update/Delete| ACL
    CACHE -->|Create/Update/Delete| AS
    CACHE -->|Reference| LSP

    DDPG -.->|Contains| LSP
    NPPG -.->|Contains| LSP
    NPPG -.->|References| ACL
    ACL -.->|References| AS
```

### Watches

The controller uses both **static** and **dynamic** watches:

#### Static Watches

| Resource | Trigger Event | Action Taken |
|----------|---------------|--------------|
| `NetworkPolicy` | Add/Update/Delete | Create/update/delete policy infrastructure |
| `Namespace` | Update (annotations) | Update ACL logging levels for all policies in namespace |

#### Dynamic Watches (Per NetworkPolicy)

| Watcher Type | Purpose | Lifecycle |
|--------------|---------|-----------|
| `LocalPodSelectorType` | Watches pods matching policy's `podSelector` | Created on policy add, deleted on policy delete |
| `PeerNamespaceSelectorType` | Watches namespaces matching peer's `namespaceSelector` | Created per rule with namespace selector |
| `AddressSetPodSelectorType` | Watches pods matching peer's `podSelector` (namespace-agnostic) | Created per rule with pod selector only |
| `AddressSetNamespaceAndPodSelectorType` | Watches namespaces for rules with both namespace and pod selectors | Created per rule with both selectors |

**Example**:
```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: web-policy
  namespace: prod
spec:
  podSelector:
    matchLabels: {app: web}  # LocalPodSelectorType watches pods in "prod" namespace
  ingress:
  - from:
    - namespaceSelector:      # PeerNamespaceSelectorType watches all namespaces
        matchLabels: {tier: frontend}
      podSelector:            # AddressSetNamespaceAndPodSelectorType watches pods in matching namespaces
        matchLabels: {app: client}
```

### Manages

**OVN Northbound Database Objects**:

| NBDB Object | Purpose | Naming | Lifecycle |
|-------------|---------|--------|-----------|
| `Port_Group` (per namespace) | Default deny for pods selected by any policy | `<network>_<namespace>_<ingress|egress>` | Created on first policy in namespace |
| `Port_Group` (per policy) | Groups LSPs matching policy's podSelector | `<network>_<namespace>_<policy-name>` | Per NetworkPolicy |
| `ACL` (default deny) | Drop unmatched traffic for isolated pods | `<namespace>_<direction>_defaultDeny` | Per namespace (ingress/egress) |
| `ACL` (ARP allow) | Allow ARP/ND for isolated pods | `<namespace>_<direction>_arpAllow` | Per namespace (ingress/egress) |
| `ACL` (per rule) | Allow traffic matching policy rules | `<namespace>_<policy-name>_<direction>_<rule-idx>_<protocol>` | Per ingress/egress rule |
| `Address_Set` | Peer IP addresses for rule matching | `<namespace>.<policy-name>.<direction>.<rule-idx>.<hash>` | Per peer selector |
| `Logical_Switch_Port` | Referenced for policy subjects and peers | (existing LSPs) | Referenced only (not managed) |

**Kubernetes Status Updates**:
- None (NetworkPolicy v1 API has no status field)

### Dependencies

**Upstream Dependencies**:
1. **Default Network Controller** (Tier 2): Creates LSPs referenced in Port_Groups
2. **Namespace Controller** (Tier 2): Provides namespace annotations for ACL logging

**Downstream Dependencies**:
- None (terminal controller for namespace-scoped policy enforcement)

**External Dependencies**:
- **OVN Northbound Database**: Local zone NBDB for ACL/Address_Set/Port_Group operations

---

## Reconciliation Logic

### Main Reconciliation Algorithm

The controller uses a **hybrid architecture**:
- **Static retry framework** for NetworkPolicy CRUD operations
- **Dynamic watchers** (per policy) for pod/namespace changes

```mermaid
stateDiagram-v2
    [*] --> PolicyAdd: NetworkPolicy created
    [*] --> PolicyDelete: NetworkPolicy deleted
    [*] --> NamespaceUpdate: Namespace annotation changed

    PolicyAdd --> CreatePolicy
    CreatePolicy --> BuildGressPolicies: Parse ingress/egress rules
    BuildGressPolicies --> CreateAddressSets: For peer selectors
    CreateAddressSets --> CreateDefaultDenyPG: If first policy in namespace
    CreateDefaultDenyPG --> CreatePolicyPG: With ACLs attached
    CreatePolicyPG --> StartPeerWatchers: For namespace/pod selectors
    StartPeerWatchers --> StartLocalPodWatcher: For podSelector
    StartLocalPodWatcher --> [*]

    StartLocalPodWatcher --> LocalPodAdd: Pod matches podSelector
    LocalPodAdd --> AddToPolicyPG: Add LSP to policy Port_Group
    AddToPolicyPG --> AddToDefaultDenyPG: Add LSP to default deny Port_Groups
    AddToDefaultDenyPG --> [*]

    StartLocalPodWatcher --> LocalPodDelete: Pod removed
    LocalPodDelete --> RemoveFromPolicyPG: Remove LSP from policy Port_Group
    RemoveFromPolicyPG --> RemoveFromDefaultDenyPG: Remove LSP from default deny Port_Groups
    RemoveFromDefaultDenyPG --> [*]

    StartPeerWatchers --> PeerPodAdd: Pod matches peer selector
    PeerPodAdd --> AddToAddressSet: Add pod IPs to Address_Set
    AddToAddressSet --> UpdateACLs: Rebuild ACLs with updated Address_Set refs
    UpdateACLs --> [*]

    StartPeerWatchers --> PeerNamespaceAdd: Namespace matches selector
    PeerNamespaceAdd --> CreateNamespaceAddressSet: Create Address_Set for namespace
    CreateNamespaceAddressSet --> WatchPodsInNamespace: Start pod watcher for namespace
    WatchPodsInNamespace --> [*]

    PolicyDelete --> StopWatchers: Stop all dynamic watchers
    StopWatchers --> DeletePolicyPG: Delete policy Port_Group and ACLs
    DeletePolicyPG --> RemoveFromDefaultDenyPG2: Remove policy's pods from default deny
    RemoveFromDefaultDenyPG2 --> DeleteDefaultDenyPG: If last policy in namespace
    DeleteDefaultDenyPG --> DeleteAddressSets: Delete all Address_Sets for policy
    DeleteAddressSets --> [*]

    NamespaceUpdate --> UpdateDefaultDenyACLs: Update ACL logging for default deny
    UpdateDefaultDenyACLs --> UpdatePolicyACLs: Update ACL logging for all policies in namespace
    UpdatePolicyACLs --> [*]
```

### NetworkPolicy Reconciliation Logic

**Entry Point**: Triggered by NetworkPolicy watch events

```go
// Simplified reconciliation flow
func (bnc *BaseNetworkController) handleNetworkPolicyAdd(policy *knet.NetworkPolicy) error {
    npKey := getPolicyKey(policy)  // "namespace/name"

    // Get ACL logging config from namespace
    nsInfo, err := bnc.waitForNamespaceLocked(policy.Namespace)
    aclLogging := nsInfo.aclLogging

    // Create network policy infrastructure
    np, err := bnc.createNetworkPolicy(policy, &aclLogging)

    // Track policy in namespace
    nsInfo.relatedNetworkPolicies[npKey] = true

    return nil
}
```

**Step 1: Build Gress Policies**

The controller parses ingress and egress rules into `gressPolicy` objects:

```go
func (bnc *BaseNetworkController) buildNetworkPolicyGressPolicies(
    policy *knet.NetworkPolicy, statelessNetPol bool) ([]*gressPolicy, []*gressPolicy, []*policyHandler, error) {

    ingressPolicies := []*gressPolicy{}
    egressPolicies := []*gressPolicy{}
    policyHandlers := []*policyHandler{}

    // Build ingress policies
    for i, ingressJSON := range policy.Spec.Ingress {
        // Create gressPolicy object
        gp := newGressPolicy(knet.PolicyTypeIngress, i, policy.Namespace, policy.Name, bnc.controllerName, statelessNetPol)

        // Parse ports
        gp.portPolicies = convertPorts(ingressJSON.Ports)

        // Parse peers (pod/namespace selectors, IP blocks)
        for _, peer := range ingressJSON.From {
            if peer.NamespaceSelector != nil || peer.PodSelector != nil {
                // Create address set for peer
                asIndex := bnc.GetNetworkPolicyPeerAddrSetDbIDs(...)
                as, err := bnc.addressSetFactory.NewAddressSet(asIndex, nil)

                // Store address set reference
                gp.addPeerAddressSet(as)
                gp.hasPeerSelector = true

                // Track handler for dynamic watches
                policyHandlers = append(policyHandlers, &policyHandler{
                    gress: gp,
                    namespaceSelector: peer.NamespaceSelector,
                })
            }

            if peer.IPBlock != nil {
                // Store IP block for direct ACL matching
                gp.ipBlocks = append(gp.ipBlocks, peer.IPBlock)
            }
        }

        ingressPolicies = append(ingressPolicies, gp)
    }

    // Build egress policies (similar logic)
    // ...

    return ingressPolicies, egressPolicies, policyHandlers, nil
}
```

**Step 2: Create Default Deny Port Groups**

If this is the first NetworkPolicy in the namespace, create default deny infrastructure:

```go
func (bnc *BaseNetworkController) createDefaultDenyPGAndACLs(namespace, policy string, aclLogging *libovsdbutil.ACLLoggingLevels) error {
    // Create ingress default deny Port_Group
    ingressPGName := bnc.defaultDenyPortGroupName(namespace, libovsdbutil.ACLIngress)
    ingressDenyACL := &nbdb.ACL{
        Priority: 1000,  // types.DefaultDenyPriority
        Match: fmt.Sprintf("inport == @%s", ingressPGName),
        Action: nbdb.ACLActionDrop,
        Severity: aclLogging.Deny,
    }
    ingressAllowACL := &nbdb.ACL{
        Priority: 1001,  // types.DefaultAllowPriority
        Match: fmt.Sprintf("inport == @%s && (arp || nd)", ingressPGName),
        Action: nbdb.ACLActionAllow,
    }

    ingressPG := &nbdb.PortGroup{
        Name: ingressPGName,
        ACLs: []*nbdb.ACL{ingressDenyACL, ingressAllowACL},
        Ports: []string{},  // Populated by local pod handlers
    }

    // Create egress default deny Port_Group (similar)
    // ...

    ops, err := libovsdbops.CreateOrUpdatePortGroupsOps(bnc.nbClient, nil, ingressPG, egressPG)
    _, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
    return err
}
```

**Step 3: Create Policy Port Group and ACLs**

Create a Port_Group for pods matching the policy's podSelector:

```go
func (bnc *BaseNetworkController) createNetworkPolicy(policy *knet.NetworkPolicy, aclLogging *libovsdbutil.ACLLoggingLevels) (*networkPolicy, error) {
    // Build gress policies (from Step 1)
    ingressPolicies, egressPolicies, policyHandlers, err := bnc.buildNetworkPolicyGressPolicies(policy, statelessNetPol)

    // Create port group for this policy
    np.portGroupName = bnc.getNetworkPolicyPGName(policy.Namespace, policy.Name)

    // Build ACLs for all rules
    acls := []*nbdb.ACL{}
    for _, gp := range ingressPolicies {
        acls = append(acls, gp.buildACLs(np.portGroupName, aclLogging)...)
    }
    for _, gp := range egressPolicies {
        acls = append(acls, gp.buildACLs(np.portGroupName, aclLogging)...)
    }

    // Create Port_Group with ACLs
    pg := &nbdb.PortGroup{
        Name: np.portGroupName,
        ACLs: acls,
        Ports: []string{},  // Populated by local pod handlers
    }

    ops, err := libovsdbops.CreateOrUpdatePortGroupsOps(bnc.nbClient, nil, pg)
    _, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)

    return np, nil
}
```

**Step 4: ACL Generation**

Each ingress/egress rule generates ACLs based on ports and peers:

```go
func (gp *gressPolicy) buildACLs(pgName string, aclLogging *libovsdbutil.ACLLoggingLevels) []*nbdb.ACL {
    acls := []*nbdb.ACL{}

    // Base match: traffic to/from policy's Port_Group
    lportMatch := libovsdbutil.GetACLMatch(pgName, "", gp.aclDirection())

    // Build L3 match from peer selectors and IP blocks
    l3Matches := []string{}

    // Add matches for peer address sets
    gp.peerV4AddressSets.Range(func(key, value interface{}) bool {
        asName := value.(string)
        l3Matches = append(l3Matches, fmt.Sprintf("ip4.src == $%s", asName))
        return true
    })

    // Add matches for IP blocks
    for _, ipBlock := range gp.ipBlocks {
        cidrMatch := buildCIDRMatch(ipBlock.CIDR, ipBlock.Except)
        l3Matches = append(l3Matches, cidrMatch)
    }

    // If no peers specified, allow from anywhere
    if len(l3Matches) == 0 && !gp.hasPeerSelector {
        l3Matches = []string{"ip4", "ip6"}
    }

    // Build ACLs for each protocol
    for protocol, l4Match := range libovsdbutil.GetL4MatchesFromNetworkPolicyPorts(gp.portPolicies) {
        for _, l3Match := range l3Matches {
            match := fmt.Sprintf("%s && %s && %s", lportMatch, l3Match, l4Match)

            acl := &nbdb.ACL{
                Priority: 1001,  // types.DefaultAllowPriority (higher than default deny)
                Match: match,
                Action: nbdb.ACLActionAllowRelated,  // or ACLActionAllow for stateless
                Severity: aclLogging.Allow,
                Direction: gp.aclPipeline,
            }
            acls = append(acls, acl)
        }
    }

    return acls
}
```

**Example ACL Matches**:
```
// Ingress rule: Allow TCP port 80 from namespace "frontend"
inport == @prod_web-policy &&
ip4.src == $prod.web-policy.ingress.0.hash123 &&
tcp && tcp.dst == 80

// Egress rule: Allow to 10.0.0.0/8 except 10.1.0.0/16
outport == @prod_web-policy &&
(ip4.dst == 10.0.0.0/8 && ip4.dst != 10.1.0.0/16)

// Action: allow-related (stateful) or allow (stateless)
// Priority: 1001 (higher than default deny at 1000)
```

**Step 5: Start Dynamic Watchers**

Create dynamic watchers for pod/namespace selectors:

```go
// Start peer namespace watchers
for _, handler := range policyHandlers {
    if handler.namespaceSelector != nil {
        sel, _ := metav1.LabelSelectorAsSelector(handler.namespaceSelector)

        retryFramework := bnc.newNetpolRetryFramework(
            factory.PeerNamespaceSelectorType,
            nil,  // No sync function
            &NetworkPolicyExtraParameters{np: np, gp: handler.gress},
            np.cancelableContext.Done(),
        )

        nsHandler, err := retryFramework.WatchResourceFiltered("", sel)
        np.reconcilePeerNamespaces = append(np.reconcilePeerNamespaces, &peerNamespacesRetry{
            retryFramework: retryFramework,
            handler: nsHandler,
        })
    }
}

// Start local pod watcher
sel, _ := metav1.LabelSelectorAsSelector(&policy.Spec.PodSelector)
retryLocalPods := bnc.newNetpolRetryFramework(
    factory.LocalPodSelectorType,
    syncFunc,
    &NetworkPolicyExtraParameters{np: np},
    np.cancelableContext.Done(),
)
podHandler, err := retryLocalPods.WatchResourceFiltered(policy.Namespace, sel)
np.localPodHandler = podHandler
```

**Step 6: Local Pod Event Handling**

When a pod matching the policy's podSelector is added:

```go
func (bnc *BaseNetworkController) handleLocalPodSelectorAddFunc(np *networkPolicy, objs ...interface{}) error {
    np.RLock()
    defer np.RUnlock()
    if np.deleted {
        return nil
    }

    // Get LSP UUIDs for new pods
    portNamesToUUIDs, policyPortUUIDs, errs := bnc.getNewLocalPolicyPorts(np, objs...)

    if len(portNamesToUUIDs) > 0 {
        ops := []ovsdb.Operation{}

        // Add pods to policy port group
        ops, err := libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, ops, np.portGroupName, policyPortUUIDs...)

        // Add pods to default deny port groups (ingress and/or egress)
        err = bnc.denyPGAddPorts(np, portNamesToUUIDs, ops)

        // Update np.localPods cache
        for portName, portUUID := range portNamesToUUIDs {
            np.localPods.Store(portName, portUUID)
        }
    }

    return nil
}
```

**Default Deny Port Group Reference Counting**:

The controller uses reference counting to manage default deny port groups:

```go
type defaultDenyPortGroups struct {
    // ingressPortToPolicies maps port name → set of policy keys
    ingressPortToPolicies map[string]sets.Set[string]
    egressPortToPolicies  map[string]sets.Set[string]
    // policies is a map of all policies using this port group
    policies map[string]bool
}

func (sharedPGs *defaultDenyPortGroups) addPortsForPolicy(np *networkPolicy, portNamesToUUIDs map[string]string) (ingressDenyPorts, egressDenyPorts []string) {
    if np.isIngress {
        for portName, portUUID := range portNamesToUUIDs {
            // Only add to port group if this is the first policy selecting this pod
            if sharedPGs.ingressPortToPolicies[portName].Len() == 0 {
                ingressDenyPorts = append(ingressDenyPorts, portUUID)
                sharedPGs.ingressPortToPolicies[portName] = sets.Set[string]{}
            }
            // Increment reference count
            sharedPGs.ingressPortToPolicies[portName].Insert(np.getKey())
        }
    }
    // Similar for egress...
    return
}
```

**Why Reference Counting?**
- Multiple policies in the same namespace may select the same pod
- Default deny Port_Group should contain a pod if **any** policy selects it
- Reference counting prevents premature removal

**Step 7: Peer Event Handling**

When a pod matching a peer selector is added:

```go
func (bnc *BaseNetworkController) handlePodAddUpdate(peerAS *PodSelectorAddrSetHandlerInfo, obj interface{}) error {
    pod := obj.(*corev1.Pod)

    // Get pod IPs
    podIPs, err := util.GetPodIPsOfNetwork(pod, &util.DefaultNetInfo{}, nil)

    // Add IPs to address set
    err = peerAS.addressSet.AddIPs(podIPs)

    // Update gress policy's cached address set
    peerAS.gp.addPeerAddressSet(peerAS.addressSet)

    // Rebuild ACLs with updated address set references
    err = bnc.updateACLsForPolicy(peerAS.np, peerAS.gp)

    return nil
}
```

### Policy Deletion Logic

When a NetworkPolicy is deleted:

```go
func (bnc *BaseNetworkController) cleanupNetworkPolicy(np *networkPolicy) error {
    np.Lock()
    defer np.Unlock()

    // 1. Mark as deleted to signal handlers to stop
    np.deleted = true

    // 2. Stop all dynamic watchers
    np.cancelableContext.Cancel()

    // 3. Wait for handlers to finish
    // (handlers check np.deleted and return immediately)

    // 4. Delete all peer address sets
    for _, asKey := range np.peerAddressSets {
        err := bnc.addressSetFactory.DestroyAddressSet(asKey)
    }

    // 5. Delete policy port group (ACLs auto-deleted)
    err := libovsdbops.DeletePortGroups(bnc.nbClient, np.portGroupName)

    // 6. Remove ports from default deny port groups
    err = bnc.denyPGDeletePorts(np, nil, true, nil)

    // 7. Check if this was the last policy in namespace
    err = bnc.delPolicyFromDefaultPortGroups(np)
    // This deletes default deny port groups if no policies remain

    // 8. Remove from bnc.networkPolicies cache
    bnc.networkPolicies.Delete(np.getKey())

    return nil
}
```

### Priority Levels

NetworkPolicy ACLs use fixed priorities:

| ACL Type | Priority | Purpose | OVN Action |
|----------|----------|---------|------------|
| Policy Allow Rules | 1001 (`DefaultAllowPriority`) | Allow matching traffic | `allow-related` (stateful) or `allow` (stateless) |
| Default Deny | 1000 (`DefaultDenyPriority`) | Drop unmatched traffic for isolated pods | `drop` |
| ARP Allow | 1001 (`DefaultAllowPriority`) | Allow ARP/ND for isolated pods | `allow` |

**Comparison with Other Policy Types**:
- **AdminNetworkPolicy** (ANP): 30000-20100 (much higher priority)
- **NetworkPolicy**: 1000-2000 range
- **BaselineAdminNetworkPolicy** (BANP): 20000 (between ANP and NetworkPolicy)

**Why This Matters**:
- ANP rules are evaluated first, can override NetworkPolicy
- NetworkPolicy default deny (1000) is lower than policy allow rules (1001)
- ARP always allowed to prevent connectivity breakage

---

## Detailed Components

### Default Deny Behavior

**Implicit vs Explicit Isolation**:

```
Scenario 1: No NetworkPolicy in namespace
  → All pods can communicate freely (implicit allow-all)

Scenario 2: One NetworkPolicy selects pod A
  → Pod A is isolated (default deny for unmatched traffic)
  → Pod B (not selected) remains open (allow-all)

Scenario 3: Two NetworkPolicies select pod A
  → Pod A's traffic is allowed if it matches ANY policy
  → Union semantics (not intersection)
```

**Implementation**:
- Per-namespace **ingress** and **egress** default deny Port_Groups
- Pods are added to default deny PG when first policy selects them
- Pods are removed from default deny PG when last policy unselects them

**Default Deny ACLs**:
```
// Ingress default deny
inport == @prod_ingress && (arp || nd)  → allow (priority 1001)
inport == @prod_ingress → drop (priority 1000)

// Egress default deny
outport == @prod_egress && (arp || nd) → allow (priority 1001)
outport == @prod_egress → drop (priority 1000)
```

### Hairpin Traffic Allowance

The controller creates special ACLs to allow service hairpin traffic (pod accessing service VIP that resolves to itself):

```go
func (bnc *BaseNetworkController) addHairpinAllowACL() error {
    match := fmt.Sprintf("ip4.src == %s || ip6.src == %s",
        config.Gateway.MasqueradeIPs.V4OVNServiceHairpinMasqueradeIP,
        config.Gateway.MasqueradeIPs.V6OVNServiceHairpinMasqueradeIP)

    ingressACL := &nbdb.ACL{
        Priority: 1001,  // DefaultAllowPriority
        Match: match,
        Action: nbdb.ACLActionAllowRelated,
        Direction: libovsdbutil.LportIngress,
    }

    // Attach to cluster-wide port group
    ops, err := libovsdbops.AddACLsToPortGroupOps(bnc.nbClient, ops, "clusterPortGroup", ingressACL)
    _, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
    return err
}
```

**Why Hairpin Allowance?**
- Without it, pod→service→same-pod traffic would be blocked by egress rules
- Hairpin masquerade IP is used as source IP for return traffic
- This ACL bypasses NetworkPolicy egress filtering for hairpin traffic

### Stateless NetworkPolicy Support

The controller supports **stateless** ACLs via annotation:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: stateless-policy
  annotations:
    k8s.ovn.org/acl-stateless: "true"
spec:
  # ...
```

**Stateful vs Stateless**:
- **Stateful** (default): `allow-related` action, connection tracking enabled
  - Return traffic automatically allowed
  - Higher overhead (conntrack state)
- **Stateless**: `allow` action, no connection tracking
  - Both directions must be explicitly allowed
  - Lower overhead, better performance

**When to Use Stateless**:
- High packet rate scenarios (e.g., UDP streaming)
- Bidirectional policies where both ingress and egress are defined
- Performance-critical workloads

### ACL Logging

ACL logging is configured per-namespace via annotation:

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: prod
  annotations:
    k8s.ovn.org/acl-logging: '{"deny":"alert", "allow":"info"}'
```

**Log Levels**: `alert`, `warning`, `notice`, `info`, `debug`

**Update Logic**:
```go
func (bnc *BaseNetworkController) handleNetPolNamespaceUpdate(namespace string, nsInfo *namespaceInfo) error {
    // Update default deny ACLs
    err := bnc.updateACLLoggingForDefaultACLs(namespace, nsInfo)

    // Update all network policy ACLs in namespace
    for npKey := range nsInfo.relatedNetworkPolicies {
        np, found := bnc.networkPolicies.Load(npKey)
        if found {
            err = bnc.updateACLLoggingForPolicy(np, &nsInfo.aclLogging)
        }
    }
    return nil
}
```

### Named Port Resolution

Named ports work identically to AdminNetworkPolicy controller:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-metrics
spec:
  podSelector:
    matchLabels: {app: web}
  ingress:
  - from:
    - podSelector:
        matchLabels: {app: monitoring}
    ports:
    - port: metrics  # References container port named "metrics"
      protocol: TCP
```

**Resolution**:
```go
// For each pod matching peer selector
for _, container := range pod.Spec.Containers {
    for _, port := range container.Ports {
        if port.Name == "metrics" {
            // Add to ACL match: (ip4.src == <podIP> && tcp && tcp.src == <port.ContainerPort>)
        }
    }
}
```

### Zone-Scoped Reconciliation

Like AdminNetworkPolicy controller, NetworkPolicy controller only manages pods in its local zone:

```go
func (bnc *BaseNetworkController) getNewLocalPolicyPorts(np *networkPolicy, objs ...interface{}) (map[string]string, []string, []error) {
    for _, obj := range objs {
        pod := obj.(*corev1.Pod)

        // Skip unscheduled pods
        if pod.Spec.NodeName == "" {
            continue
        }

        // Skip pods in other zones
        if !bnc.isPodScheduledinLocalZone(pod) {
            continue
        }

        // Skip host-networked pods, completed pods
        if !bnc.podExpectedInLogicalCache(pod) {
            continue
        }

        // Get LSP from local cache
        portInfo, err := bnc.logicalPortCache.get(pod, nadKey)
        // ...
    }
}
```

**Peer Address Sets**: Unlike Port_Groups, Address_Sets include IPs from **all zones** (cluster-wide) to ensure policy evaluation works for cross-zone traffic.

---

## Configuration

### Controller Configuration

**Initialization** (in `default_network_controller.go`):
```go
// NetworkPolicy controller is embedded in BaseNetworkController
// No separate initialization, uses shared infrastructure

// Add static NetworkPolicy watcher
bnc.retryNetworkPolicies = bnc.newNetpolRetryFramework(
    factory.NetworkPolicyType,
    bnc.syncNetworkPolicies,
    nil,
    bnc.stopChan,
)
_, err = bnc.retryNetworkPolicies.WatchResource()
```

**Worker Threads**: Shared with other controllers in ovnkube-controller.

### CLI Flags & Environment Variables

**Feature Flags**:
- `--enable-stateless-netpol`: Enable stateless NetworkPolicy support (default: enabled)

**Global Flags** (inherited):
- `--metrics-bind-address=:9108`: Metrics port
- `--nbdb-address=unix:/var/run/ovn/ovnnb_db.sock`: NBDB socket

**Environment Variables**:
- `OVNKUBE_LOGLEVEL`: Log verbosity
- `ENABLE_SCALE_METRICS`: Enable detailed performance metrics

### Admission Control

No custom webhooks. NetworkPolicy validation is handled by the Kubernetes API server.

---

## Testing

### Unit Tests

**Location**: `go-controller/pkg/ovn/*_test.go`

**Test Coverage**:
- NetworkPolicy reconciliation with various podSelector/peer combinations
- Default deny port group reference counting
- ACL generation for different port configurations
- Address set management
- Ingress/egress rule processing
- IP block CIDR matching
- Named port resolution
- Stateless policy support

**Run Unit Tests**:
```bash
make test GINKGO_FOCUS="NetworkPolicy"
```

**Example Test**:
```go
var _ = Describe("OVN NetworkPolicy", func() {
    It("should create default deny port groups for first policy in namespace", func() {
        policy := &knet.NetworkPolicy{
            ObjectMeta: metav1.ObjectMeta{Name: "test-policy", Namespace: "default"},
            Spec: knet.NetworkPolicySpec{
                PodSelector: metav1.LabelSelector{MatchLabels: map[string]string{"app": "web"}},
                Ingress: []knet.NetworkPolicyIngressRule{{
                    From: []knet.NetworkPolicyPeer{{
                        PodSelector: &metav1.LabelSelector{MatchLabels: map[string]string{"app": "client"}},
                    }},
                }},
            },
        }

        err := fakeOvn.controller.WatchNetworkPolicy()
        Eventually(fakeOvn.nbClient).Should(libovsdbtest.HaveData(
            &nbdb.PortGroup{
                Name: "default_ingress",
                ACLs: []*nbdb.ACL{
                    {Priority: 1000, Action: nbdb.ACLActionDrop},  // Default deny
                    {Priority: 1001, Action: nbdb.ACLActionAllow}, // ARP allow
                },
            },
            &nbdb.PortGroup{
                Name: "default_test-policy",
                ACLs: []*nbdb.ACL{
                    {Priority: 1001, Action: nbdb.ACLActionAllowRelated},  // Policy allow
                },
            },
        ))
    })
})
```

### Integration Tests

**E2E Test File**: `test/e2e/e2e.go` (various NetworkPolicy scenarios scattered throughout)

**Test Scenarios**:
- Basic ingress/egress allow
- Default deny behavior (isolated vs non-isolated pods)
- Multiple policies selecting same pod (union semantics)
- Namespace selector peers
- IP block peers with exceptions
- Named ports
- Policy update/delete
- ACL logging

**Run E2E Tests**:
```bash
# Local Kind cluster
make test-e2e GINKGO_FOCUS="should enforce network policy"

# OpenShift cluster
make test-e2e-openshift GINKGO_FOCUS="NetworkPolicy"
```

### Manual Testing

**Create Test Policy**:
```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: web-allow-frontend
  namespace: prod
spec:
  podSelector:
    matchLabels:
      app: web
  policyTypes:
  - Ingress
  - Egress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          tier: frontend
    ports:
    - protocol: TCP
      port: 80
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          tier: backend
    ports:
    - protocol: TCP
      port: 3306
  - to:
    - podSelector:
        matchLabels:
          app: dns
    ports:
    - protocol: UDP
      port: 53
```

**Verify Port Groups**:
```bash
# List default deny port groups
ovn-nbctl find Port_Group external_ids:owner-type=NetpolNamespace external_ids:namespace=prod

# Check policy port group
ovn-nbctl find Port_Group external_ids:owner-type=NetworkPolicy external_ids:name=prod/web-allow-frontend

# Check ports in port groups
ovn-nbctl get Port_Group prod_ingress ports
ovn-nbctl get Port_Group prod_web-allow-frontend ports
```

**Verify ACLs**:
```bash
# List ACLs for policy
ovn-nbctl find ACL external_ids:name=prod/web-allow-frontend

# Example output:
# _uuid               : abcd-1234-5678
# action              : allow-related
# direction           : from-lport
# match               : "inport == @prod_web-allow-frontend && ip4.src == $prod.web-allow-frontend.ingress.0.hash && tcp && tcp.dst == 80"
# priority            : 1001

# Check default deny ACLs
ovn-nbctl find ACL external_ids:owner-type=NetpolNamespace external_ids:namespace=prod
```

**Verify Address Sets**:
```bash
# List address sets for policy
ovn-nbctl find Address_Set external_ids:name=prod/web-allow-frontend

# Check addresses
ovn-nbctl get Address_Set "prod.web-allow-frontend.ingress.0.hash123" addresses
# Output: ["10.244.1.5", "10.244.2.10"]
```

**Check Metrics**:
```bash
# Query Prometheus metrics
curl -s localhost:9108/metrics | grep netpol

# Example output:
# ovnkube_controller_netpol_local_pod_event_duration_seconds_sum{event="add"} 2.5
# ovnkube_controller_netpol_local_pod_event_duration_seconds_count{event="add"} 150
```

---

## Troubleshooting

### Scenario 1: Policy Not Applied (Pod Can Still Communicate)

**Symptoms**:
- Created NetworkPolicy but pod traffic is not restricted
- No events on NetworkPolicy object
- Pod can reach services/pods that should be blocked

**Diagnosis**:
```bash
# 1. Check if policy exists
kubectl get networkpolicy -n prod web-allow-frontend

# 2. Check if pod matches podSelector
kubectl get pods -n prod -l app=web

# 3. Check policy port group in NBDB
ovn-nbctl find Port_Group external_ids:name=prod/web-allow-frontend
# Expected: Port_Group with LSP UUIDs

# 4. Check if pod's LSP is in port group
POD_LSP=$(ovn-nbctl find Logical_Switch_Port external_ids:pod="true" external_ids:namespace=prod external_ids:pod_name=web-abc | grep name | awk '{print $3}')
ovn-nbctl get Port_Group prod_web-allow-frontend ports | grep $POD_LSP
# Expected: Pod's LSP UUID should be present

# 5. Check ACLs
ovn-nbctl find ACL external_ids:name=prod/web-allow-frontend
# Expected: ACLs with priority 1001, action allow-related

# 6. Check default deny port group
ovn-nbctl get Port_Group prod_ingress ports | grep $POD_LSP
# Expected: Pod's LSP UUID should be present
```

**Common Causes**:
1. **PodSelector doesn't match any pods**: Check label selector
2. **Pod not scheduled yet**: LSP not created
3. **Pod is host-networked**: NetworkPolicy doesn't apply to host-network pods
4. **Policy is ingress-only but testing egress**: Check `policyTypes` field
5. **Zone mismatch**: Pod in different zone (should still work, verify logs)

**Resolution**:
```bash
# Fix podSelector
kubectl edit networkpolicy -n prod web-allow-frontend

# Wait for pod to be running
kubectl wait --for=condition=Ready pod/web-abc -n prod --timeout=60s

# Check pod network mode
kubectl get pod web-abc -n prod -o jsonpath='{.spec.hostNetwork}'

# Verify policyTypes includes expected direction
kubectl get networkpolicy -n prod web-allow-frontend -o jsonpath='{.spec.policyTypes}'
```

**Prevention**:
- Test podSelector with `kubectl get pods -l <selector>` before creating policy
- Always specify `policyTypes` explicitly
- Monitor controller logs for policy reconciliation errors

---

### Scenario 2: Default Deny Not Working (Pod Allows All Traffic)

**Symptoms**:
- Created NetworkPolicy selecting a pod, but pod allows traffic from everywhere
- Expected default deny behavior not enforced
- Default deny port group exists but pod not in it

**Diagnosis**:
```bash
# 1. Check if pod is in default deny port group
POD_LSP=$(ovn-nbctl find Logical_Switch_Port external_ids:pod="true" external_ids:namespace=prod external_ids:pod_name=web-abc | grep name | awk '{print $3}')
ovn-nbctl get Port_Group prod_ingress ports | grep $POD_LSP
# Expected: Pod LSP should be present

# 2. Check default deny ACLs
ovn-nbctl find ACL external_ids:owner-type=NetpolNamespace external_ids:namespace=prod external_ids:direction=Ingress
# Expected: ACL with priority 1000, action drop

# 3. Check reference counting
# (Requires controller logs)
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "default deny port group"
```

**Common Causes**:
1. **Local pod handler failed**: LSP not added to policy or default deny port groups
2. **Reference counting bug**: Port added to policy PG but not default deny PG
3. **NBDB transaction failure**: Add to port group failed silently
4. **Port group doesn't exist**: Default deny PG not created

**Resolution**:
```bash
# Restart controller to trigger repair
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Manually add pod to default deny port group (temporary fix)
ovn-nbctl add Port_Group prod_ingress ports $POD_LSP

# Re-create policy to force reconciliation
kubectl delete networkpolicy -n prod web-allow-frontend
kubectl apply -f policy.yaml
```

**Prevention**:
- Monitor `workqueue_depth{name="LocalPodSelector"}` for backlog
- Enable scale metrics to track local pod event latency
- Check for NBDB errors in controller logs

---

### Scenario 3: Address Set Not Updating for Peer Pods

**Symptoms**:
- New pod created matching peer selector
- Pod IP not added to Address_Set
- Policy rule not matching traffic from new pod

**Diagnosis**:
```bash
# 1. Check address set contents
ovn-nbctl find Address_Set external_ids:name=prod/web-allow-frontend
ovn-nbctl get Address_Set "prod.web-allow-frontend.ingress.0.hash123" addresses
# Expected: Should include new pod IP

# 2. Check pod status
kubectl get pod frontend-abc -n frontend -o yaml | grep podIP

# 3. Check controller logs for peer handler events
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "AddressSetPodSelectorType"

# 4. Verify dynamic watcher is running
# (Check for watcher creation log)
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "WatchResourceFiltered.*AddressSetPodSelectorType"
```

**Common Causes**:
1. **Pod not running**: IP not allocated yet
2. **Namespace selector doesn't match**: Both namespace and pod selectors must match (if both specified)
3. **Dynamic watcher not started**: Policy creation failed partway
4. **Peer handler retry loop stuck**: Check retry framework logs

**Resolution**:
```bash
# Wait for pod to be running
kubectl wait --for=condition=Ready pod/frontend-abc -n frontend --timeout=60s

# Check namespace labels
kubectl get namespace frontend --show-labels

# Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Manually trigger policy update
kubectl annotate networkpolicy -n prod web-allow-frontend dummy=trigger --overwrite
```

**Prevention**:
- Test peer selectors with `kubectl get pods -A -l <selector>`
- Use namespace selectors carefully (empty selector = match none, not match all)
- Monitor `workqueue_depth{name="AddressSetPodSelector"}` for backlog

---

### Scenario 4: ACL Logging Not Working

**Symptoms**:
- Set namespace annotation for ACL logging
- No logs appearing in OVN controller
- ACLs created without `log` field set

**Diagnosis**:
```bash
# 1. Check namespace annotation
kubectl get namespace prod -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/acl-logging}'
# Expected: {"deny":"alert", "allow":"info"}

# 2. Check ACL log settings in NBDB
ovn-nbctl find ACL external_ids:name=prod/web-allow-frontend
# Expected: log=true, severity=<level>

# 3. Check default deny ACL logging
ovn-nbctl find ACL external_ids:owner-type=NetpolNamespace external_ids:namespace=prod
# Expected: log=true for default deny ACLs

# 4. Check OVN controller logs
ssh <node>
tail -f /var/log/ovn/ovn-controller.log | grep ACL
```

**Common Causes**:
1. **Invalid JSON in annotation**: Parsing failed silently
2. **Namespace update not triggering reconciliation**: Namespace controller issue
3. **ACLs created before annotation**: Annotation only applies to new ACLs
4. **Log level not supported**: Invalid severity level

**Resolution**:
```bash
# Fix annotation JSON
kubectl annotate namespace prod k8s.ovn.org/acl-logging='{"deny":"alert", "allow":"info"}' --overwrite

# Trigger policy ACL update
kubectl delete networkpolicy -n prod web-allow-frontend
kubectl apply -f policy.yaml

# Verify OVN controller is logging
ssh <node>
ovs-appctl vlog/set ovn-controller:acl:dbg
```

**Prevention**:
- Validate JSON before applying annotation
- Use valid log levels: `alert`, `warning`, `notice`, `info`, `debug`
- Test logging with a simple policy first

---

### Scenario 5: Stale ACLs After Policy Deletion

**Symptoms**:
- Deleted NetworkPolicy but ACLs still present in NBDB
- Port_Group still exists after policy deletion
- Pods still isolated after all policies deleted

**Diagnosis**:
```bash
# 1. Verify policy is deleted
kubectl get networkpolicy -n prod web-allow-frontend
# Expected: Error from server (NotFound)

# 2. Check for stale policy port group
ovn-nbctl find Port_Group external_ids:name=prod/web-allow-frontend
# Expected: No results

# 3. Check for stale default deny port group
kubectl get networkpolicy -n prod
# If no policies exist, default deny PG should not exist
ovn-nbctl find Port_Group external_ids:owner-type=NetpolNamespace external_ids:namespace=prod

# 4. Check for stale ACLs
ovn-nbctl find ACL external_ids:name=prod/web-allow-frontend
# Expected: No results

# 5. Check controller logs for deletion
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "cleanupNetworkPolicy.*web-allow-frontend"
```

**Common Causes**:
1. **Controller not running during deletion**: Policy deleted while controller down
2. **NBDB transaction failure**: Delete operation failed
3. **Dynamic watchers not stopped**: Handlers still updating address sets
4. **Reference counting error**: Default deny PG not deleted when last policy removed

**Resolution**:
```bash
# Manual cleanup of stale policy port group
ovn-nbctl destroy Port_Group prod_web-allow-frontend

# Manual cleanup of stale ACLs
for acl_uuid in $(ovn-nbctl find ACL external_ids:name=prod/web-allow-frontend | grep _uuid | awk '{print $3}'); do
    ovn-nbctl destroy ACL $acl_uuid
done

# Manual cleanup of stale address sets
for as_uuid in $(ovn-nbctl find Address_Set external_ids:name=prod/web-allow-frontend | grep _uuid | awk '{print $3}'); do
    ovn-nbctl destroy Address_Set $as_uuid
done

# Manually delete default deny port group if no policies remain
kubectl get networkpolicy -n prod
# If empty:
ovn-nbctl destroy Port_Group prod_ingress
ovn-nbctl destroy Port_Group prod_egress

# Restart controller to trigger repair
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

**Prevention**:
- Ensure controller is healthy before deleting policies
- Monitor NBDB for orphaned objects periodically
- Use `kubectl delete networkpolicy --wait` to ensure deletion completes

---

## Metrics & Observability

### Prometheus Metrics

The controller exposes performance metrics when `ENABLE_SCALE_METRICS=true`:

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_netpol_local_pod_event_duration_seconds` | Histogram | `event` | Duration of local pod add/delete events |
| `workqueue_depth` | Gauge | `name="LocalPodSelector"` | Number of local pod events queued |
| `workqueue_depth` | Gauge | `name="AddressSetPodSelector"` | Number of peer pod events queued |
| `workqueue_depth` | Gauge | `name="PeerNamespaceSelector"` | Number of peer namespace events queued |
| `workqueue_adds_total` | Counter | `name` | Total number of events added to queue |
| `workqueue_retries_total` | Counter | `name` | Total number of event retries |

**Metric Labels**:
- `event`: `add` or `delete`
- `name`: Queue name (e.g., `LocalPodSelector`, `AddressSetPodSelector`)

**Example Queries**:
```promql
# Average local pod event latency
rate(ovnkube_controller_netpol_local_pod_event_duration_seconds_sum[5m]) /
rate(ovnkube_controller_netpol_local_pod_event_duration_seconds_count[5m])

# Local pod event backlog
workqueue_depth{name="LocalPodSelector"}

# Peer pod handler retry rate
rate(workqueue_retries_total{name="AddressSetPodSelectorType"}[5m])
```

### Common Metrics

**Work Queue Metrics** (inherited from Kubernetes client-go):

Shared infrastructure with Admin Network Policy controller. See ANP controller documentation for common workqueue metrics.

### Logs

**Key Log Messages**:

| Log Level | Message Pattern | Meaning |
|-----------|-----------------|---------|
| `V(3)` | `Adding network policy %s/%s` | NetworkPolicy created |
| `V(3)` | `Updating network policy %s/%s` | NetworkPolicy spec updated |
| `V(3)` | `Deleting network policy %s/%s` | NetworkPolicy deleted |
| `V(4)` | `ACL logging for network policy %s in namespace %s set to deny=%s, allow=%s` | ACL logging configured |
| `V(5)` | `Setting network policy ACLs for ns: %s` | Namespace ACL logging update |
| `V(5)` | `Processing NetworkPolicy %s/%s to add %d local pods...` | Local pod add event |
| `V(5)` | `Processing NetworkPolicy %s/%s to delete %d local pods...` | Local pod delete event |
| `V(5)` | `Fresh LSP %s for network policy %s found in cache` | LSP successfully retrieved for policy |
| `Warning` | `Stale LSP %s for network policy %s found in cache` | LSP scheduled for deletion, will retry |
| `Error` | `Failed to get get LSP for pod %s/%s for networkPolicy %s` | LSP not found in cache |
| `Error` | `Netpol was deleted from cache, but not from namespace related objects` | Inconsistent state (should not happen) |

**Log Query Examples**:
```bash
# Check for policy reconciliation errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i "error.*network policy"

# Check for slow local pod events
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Processing NetworkPolicy.*local pods"

# Check for default deny port group operations
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "default deny port group"

# Debug dynamic watcher creation
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "WatchResourceFiltered"
```

### Events

The controller does **not** emit Kubernetes events (NetworkPolicy v1 API has no status field for event reporting).

### Health Checks

**Readiness**:
- Controller has no explicit readiness probe
- Considered ready when NetworkPolicy informer cache is synced
- Check via controller startup logs:
  ```
  I0417 10:00:00.123456 1 base_network_controller_policy.go:210] Waiting for informer caches to sync
  I0417 10:00:01.234567 1 base_network_controller_policy.go:235] Network policy controller ready
  ```

**Liveness**:
- No explicit liveness probe
- If controller crashes, ovnkube-controller container restarts

**Manual Health Check**:
```bash
# Create test policy
kubectl apply -f - <<EOF
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: health-check
  namespace: default
spec:
  podSelector:
    matchLabels: {app: test}
  policyTypes:
  - Ingress
EOF

# Check if port group created
ovn-nbctl find Port_Group external_ids:name=default/health-check
# Expected: Port_Group with name default_health-check

# Clean up
kubectl delete networkpolicy -n default health-check
```

---

## Performance

### Resource Requirements

**CPU Usage**:
- **Idle**: 5-10 mCPU (no policy churn)
- **Steady State**: 20-50 mCPU (periodic pod add/delete)
- **Peak**: 500-1000 mCPU (bulk pod creation, policy with 1000s of matching pods)

**Memory Usage**:
- **Baseline**: 100-150 MB (controller overhead)
- **Per NetworkPolicy**: 2-10 MB (cache for local pods, peer address sets, dynamic watchers)
- **Per Dynamic Watcher**: 500KB-2MB (informer cache, retry framework)
- **Typical Cluster** (50 policies, 200 dynamic watchers): 500-700 MB

**NBDB Impact**:
- **Per Namespace** (with policies): 2 Port_Groups (ingress/egress default deny) + 4 ACLs
- **Per NetworkPolicy**: 1 Port_Group + N ACLs + M Address_Sets
  - N = number of rules × protocols (1-6 ACLs per rule)
  - M = number of peer selectors
- **Example**: Namespace with 5 policies, 10 rules total, 15 peer selectors → 2 + 5 = 7 PGs, ~30 ACLs, 15 ASes

### Latency

**Reconciliation Times**:

| Operation | Typical Latency | Worst Case |
|-----------|-----------------|------------|
| NetworkPolicy Create (no pods) | 20-100ms | 500ms |
| NetworkPolicy Create (100 subject pods) | 200-1000ms | 5s |
| Local Pod Add (to 1 policy) | 10-50ms | 200ms |
| Local Pod Add (to 10 policies) | 100-500ms | 2s |
| Peer Pod Add (to 1 address set) | 20-100ms | 500ms |
| Namespace Add (matching 5 policy peers) | 100-500ms | 2s |

**Factors Affecting Latency**:
- Number of policies selecting a pod (reference counting overhead)
- Number of dynamic watchers (informer cache size)
- NBDB transaction time (network latency, NBDB load)
- Pod IP resolution (host subnet lookup)

### Throughput

**Event Processing Rate**:

| Event Type | Max Rate (events/sec) | Bottleneck |
|------------|----------------------|------------|
| NetworkPolicy Create/Update | 10-20/s | Dynamic watcher setup, NBDB transactions |
| Local Pod Add/Update | 200-500/s | Default deny PG reference counting |
| Peer Pod Add/Update | 100-300/s | Address set updates |
| Namespace Update | 50-100/s | Policy ACL rebuilding |

**Scalability Limits**:

| Metric | Limit | Reason |
|--------|-------|--------|
| NetworkPolicies per namespace | 100-200 | Reference counting overhead, port group size |
| Total NetworkPolicies per cluster | 1000-2000 | Dynamic watcher count, memory usage |
| Local pods per policy | 10,000 | Port_Group size, add/delete latency |
| Peer pods per rule | 10,000 | Address_Set size |
| Dynamic watchers per controller | 1000-2000 | Informer cache size, goroutine count |

### Optimization Strategies

**1. Reference Counting for Default Deny**

Prevents redundant NBDB operations when multiple policies select the same pod:

```go
// Only add to default deny PG if reference count goes from 0 to 1
if sharedPGs.ingressPortToPolicies[portName].Len() == 0 {
    ingressDenyPorts = append(ingressDenyPorts, portUUID)
    sharedPGs.ingressPortToPolicies[portName] = sets.Set[string]{}
}
// Increment reference count
sharedPGs.ingressPortToPolicies[portName].Insert(np.getKey())
```

**2. Dynamic Watchers**

Avoids processing all pods in the cluster for every policy:

```go
// Instead of watching all pods globally...
// Watch only pods matching policy's podSelector (LocalPodSelector)
// Watch only pods matching peer selectors (AddressSetPodSelector)
// Watch only namespaces matching peer selectors (PeerNamespaceSelector)
```

**3. Batch Operations**

All NBDB operations are batched into transactions:

```go
ops := []ovsdb.Operation{}
ops, err = libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, ops, np.portGroupName, policyPortUUIDs...)
ops, err = libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, ops, ingressDenyPGName, ingressDenyPorts...)
ops, err = libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, ops, egressDenyPGName, egressDenyPorts...)
_, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
```

**4. Caching**

Internal caches reduce Kubernetes API and NBDB calls:

```go
// np.localPods stores port name → UUID mapping (sync.Map for concurrent access)
np.localPods.Store(portName, portUUID)

// sharedNetpolPortGroups caches default deny PG state per namespace
sharedPGs, loaded := bnc.sharedNetpolPortGroups.Load(namespace)
```

**5. Early Exit for Deleted Policies**

All event handlers check deletion flag to avoid unnecessary work:

```go
func (bnc *BaseNetworkController) handleLocalPodSelectorAddFunc(np *networkPolicy, objs ...interface{}) error {
    np.RLock()
    defer np.RUnlock()
    if np.deleted {
        return nil  // Early exit, policy is being deleted
    }
    // ... process event ...
}
```

---

## Interconnect Mode Specifics

### Database Scope

**NBDB Access**: Local zone NBDB (per-node standalone database)

Each zone controller creates/updates ACLs and Port_Groups in its **local NBDB**. However, Address_Sets contain IPs from **all zones** to ensure consistent policy evaluation.

**Example**:
```
Zone A (Node 1):
  - Pod web-1 (10.244.0.5) in namespace "prod", selected by policy
  - Default Deny Port_Group prod_ingress contains web-1's LSP (zone-local)
  - Policy Port_Group prod_web-policy contains web-1's LSP (zone-local)
  - Address_Set prod.web-policy.ingress.0.hash = {10.244.0.5, 10.244.1.10} (cluster-wide)

Zone B (Node 2):
  - Pod web-2 (10.244.1.10) in namespace "prod", selected by policy
  - Default Deny Port_Group prod_ingress contains web-2's LSP (zone-local)
  - Policy Port_Group prod_web-policy contains web-2's LSP (zone-local)
  - Address_Set prod.web-policy.ingress.0.hash = {10.244.0.5, 10.244.1.10} (cluster-wide)
```

### Cross-Zone Communication

NetworkPolicy ACLs apply to **all traffic** (intra-zone and inter-zone):

**Intra-Zone** (Pod in Zone A → Pod in Zone A):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. OVN evaluates ACLs on web-1's LSP (Zone A NBDB)
3. Egress ACL matches: outport == @prod_web-policy && ip4.dst == $prod.web-policy.egress.0.hash
4. Action: allow-related
5. Packet forwarded to destination LSP (same zone)
6. Ingress ACL matches: inport == @prod_web-policy && ip4.src == $prod.web-policy.ingress.0.hash
7. Action: allow-related
```

**Inter-Zone** (Pod in Zone A → Pod in Zone B):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. OVN evaluates egress ACLs on web-1's LSP (Zone A NBDB)
3. Egress ACL matches: outport == @prod_web-policy && ip4.dst == $prod.web-policy.egress.0.hash
4. Action: allow-related
5. Packet forwarded via transit switch to Zone B
6. OVN in Zone B evaluates ingress ACLs on destination LSP (Zone B NBDB)
7. Ingress ACL matches: inport == @prod_web-policy && ip4.src == $prod.web-policy.ingress.0.hash
8. Packet delivered to destination pod
```

**Key Point**: ACLs are evaluated **twice** for inter-zone traffic (once on egress in source zone, once on ingress in destination zone), similar to ANP.

### NBDB Operations

**Port_Group Operations**:
```go
// Create default deny Port_Group (zone-local ports only)
ingressPG := &nbdb.PortGroup{
    Name: "prod_ingress",
    ACLs: []*nbdb.ACL{ingressDenyACL, ingressAllowACL},
    Ports: []string{},  // LSP UUIDs for pods in this zone
}
ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(bnc.nbClient, ops, ingressPG)
```

**ACL Operations**:
```go
// Create/Update ACLs (attached to Port_Group)
ops, err = libovsdbops.CreateOrUpdateACLsOps(bnc.nbClient, ops, bnc.GetSamplingConfig(), acls...)
```

**Address_Set Operations**:
```go
// Create/Update Address_Set (cluster-wide IPs)
asIndex := bnc.GetNetworkPolicyPeerAddrSetDbIDs(...)
as, err := bnc.addressSetFactory.NewAddressSet(asIndex, podIPs)
```

**Incremental Updates**:
```go
// Add pod IPs to existing Address_Set
err = addressSet.AddIPs([]net.IP{podIP})

// Remove pod IPs from Address_Set
err = addressSet.DeleteIPs([]net.IP{podIP})
```

---

## Code-Level Details

### Data Structures

**networkPolicy Struct**:
```go
type networkPolicy struct {
    sync.RWMutex

    name            string
    namespace       string
    ingressPolicies []*gressPolicy
    egressPolicies  []*gressPolicy
    isIngress       bool  // Has ingress rules
    isEgress        bool  // Has egress rules

    // Dynamic watchers
    localPodHandler *factory.Handler
    reconcilePeerNamespaces []*peerNamespacesRetry

    // Peer address sets (for cleanup)
    peerAddressSets []string

    // Local pods affected by this policy
    // map of portName(string): portUUID(string)
    localPods sync.Map

    portGroupName string

    // Set to true when policy is being deleted
    deleted bool

    cancelableContext *util.CancelableContext
}
```

**gressPolicy Struct**:
```go
type gressPolicy struct {
    controllerName  string
    policyNamespace string
    policyName      string
    policyType      knet.PolicyType  // Ingress or Egress
    aclPipeline     libovsdbutil.ACLPipelineType
    idx             int  // Rule index

    // Peer address sets
    peerV4AddressSets *sync.Map  // map[hash]asName
    peerV6AddressSets *sync.Map  // map[hash]asName
    hasPeerSelector bool

    // Port specifications
    portPolicies []*libovsdbutil.NetworkPolicyPort

    // IP blocks (CIDR ranges)
    ipBlocks []*knet.IPBlock

    // Stateless flag
    isNetPolStateless bool

    // IP mode
    ipv4Mode bool
    ipv6Mode bool
}
```

**defaultDenyPortGroups Struct**:
```go
type defaultDenyPortGroups struct {
    // Reference counting: portName → set of policy keys
    ingressPortToPolicies map[string]sets.Set[string]
    egressPortToPolicies  map[string]sets.Set[string]

    // All policies using this port group
    policies map[string]bool
}
```

### Key Methods

**syncNetworkPolicies** (Startup Sync):
```go
func (bnc *BaseNetworkController) syncNetworkPolicies(networkPolicies []interface{}) error {
    expectedPolicies := make(map[string]map[string]bool)
    for _, npInterface := range networkPolicies {
        policy := npInterface.(*knet.NetworkPolicy)
        expectedPolicies[policy.Namespace][policy.Name] = true
    }

    // Cleanup stale policies
    err := bnc.syncNetworkPoliciesCommon(expectedPolicies)

    // Add hairpin allow ACL
    err = bnc.addHairpinAllowACL()

    return nil
}
```

**createNetworkPolicy** (Main Creation Logic):
```go
func (bnc *BaseNetworkController) createNetworkPolicy(policy *knet.NetworkPolicy, aclLogging *libovsdbutil.ACLLoggingLevels) (*networkPolicy, error) {
    npKey := getPolicyKey(policy)

    // Build gress policies
    ingressPolicies, egressPolicies, policyHandlers, err := bnc.buildNetworkPolicyGressPolicies(policy, statelessNetPol)

    // Add policy to default deny port groups
    err = bnc.addPolicyToDefaultPortGroups(np, aclLogging)

    // Build ACLs and create policy port group
    // ...

    // Start peer watchers
    for _, handler := range policyHandlers {
        // Start namespace watcher, pod watcher, etc.
    }

    // Start local pod watcher
    err = bnc.addLocalPodHandler(policy, np)

    return np, nil
}
```

**handleLocalPodSelectorAddFunc** (Local Pod Add):
```go
func (bnc *BaseNetworkController) handleLocalPodSelectorAddFunc(np *networkPolicy, objs ...interface{}) error {
    np.RLock()
    defer np.RUnlock()
    if np.deleted {
        return nil
    }

    // Get LSP info for new pods
    portNamesToUUIDs, policyPortUUIDs, errs := bnc.getNewLocalPolicyPorts(np, objs...)

    if len(portNamesToUUIDs) > 0 {
        ops := []ovsdb.Operation{}

        // Add pods to policy port group
        ops, err = libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, ops, np.portGroupName, policyPortUUIDs...)

        // Add pods to default deny port groups
        err = bnc.denyPGAddPorts(np, portNamesToUUIDs, ops)

        // Update local pods cache
        for portName, portUUID := range portNamesToUUIDs {
            np.localPods.Store(portName, portUUID)
        }
    }

    return utilerrors.Join(errs...)
}
```

**cleanupNetworkPolicy** (Deletion):
```go
func (bnc *BaseNetworkController) cleanupNetworkPolicy(np *networkPolicy) error {
    np.Lock()
    defer np.Unlock()

    np.deleted = true
    np.cancelableContext.Cancel()  // Stop dynamic watchers

    // Delete peer address sets
    for _, asKey := range np.peerAddressSets {
        err := bnc.addressSetFactory.DestroyAddressSet(asKey)
    }

    // Delete policy port group
    err := libovsdbops.DeletePortGroups(bnc.nbClient, np.portGroupName)

    // Remove from default deny port groups
    err = bnc.denyPGDeletePorts(np, nil, true, nil)

    // Delete default deny PGs if last policy
    err = bnc.delPolicyFromDefaultPortGroups(np)

    bnc.networkPolicies.Delete(np.getKey())

    return nil
}
```

### Update Filters

**NetworkPolicy Update Filter**:
```go
// NetworkPolicy controller doesn't have explicit update filter
// All updates trigger reconciliation (spec changes, annotation changes)
// This is handled by the retry framework
```

**Namespace Update Filter**:
```go
// Namespace updates trigger ACL logging update
func (bnc *BaseNetworkController) handleNamespaceUpdate(oldNs, newNs *corev1.Namespace) {
    // Only process ACL logging annotation changes
    oldAnnotation := oldNs.Annotations["k8s.ovn.org/acl-logging"]
    newAnnotation := newNs.Annotations["k8s.ovn.org/acl-logging"]
    if oldAnnotation == newAnnotation {
        return
    }

    // Update all policies in namespace
    bnc.handleNetPolNamespaceUpdate(newNs.Name, nsInfo)
}
```

**Local Pod Update Filter**:
```go
// handleLocalPodSelectorAddFunc uses getNewLocalPolicyPorts which filters:
// - Unscheduled pods (pod.Spec.NodeName == "")
// - Pods in other zones (!bnc.isPodScheduledinLocalZone(pod))
// - Host-networked pods (!bnc.podExpectedInLogicalCache(pod))
// - Pods already in np.localPods (already processed)
```

**Peer Pod Update Filter**:
```go
// handlePodAddUpdate filters:
// - Completed pods (util.PodCompleted(pod))
// - Pods without IPs (util.ErrNoPodIPFound)
// Updates address set with pod IPs
```

---

## API Reference

### NetworkPolicy API

**API Group**: `networking.k8s.io/v1` (GA)
**Kind**: `NetworkPolicy`
**Scope**: Namespace

**Spec Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `podSelector` | `metav1.LabelSelector` | Yes | Selects pods within namespace to which policy applies. Empty selector = all pods. |
| `policyTypes` | `[]PolicyType` | No | List of rule types: `Ingress`, `Egress`. If not set, defaults based on rules present. |
| `ingress` | `[]NetworkPolicyIngressRule` | No | List of ingress rules. Empty list = deny all ingress. |
| `egress` | `[]NetworkPolicyEgressRule` | No | List of egress rules. Empty list = deny all egress. |

**NetworkPolicyIngressRule**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `from` | `[]NetworkPolicyPeer` | No | List of sources. Empty = allow from anywhere. |
| `ports` | `[]NetworkPolicyPort` | No | List of ports. Empty = allow all ports. |

**NetworkPolicyEgressRule**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `to` | `[]NetworkPolicyPeer` | No | List of destinations. Empty = allow to anywhere. |
| `ports` | `[]NetworkPolicyPort` | No | List of ports. Empty = allow all ports. |

**NetworkPolicyPeer**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `podSelector` | `metav1.LabelSelector` | No | Selects pods in policy's namespace (if no namespaceSelector) or in matching namespaces. |
| `namespaceSelector` | `metav1.LabelSelector` | No | Selects namespaces. Empty selector = all namespaces. |
| `ipBlock` | `IPBlock` | No | CIDR range (e.g., `10.0.0.0/8`). |

**NetworkPolicyPort**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `port` | `intstr.IntOrString` | No | Port number (1-65535), port name, or port range. |
| `protocol` | `corev1.Protocol` | No | `TCP`, `UDP`, or `SCTP` (default: `TCP`). |
| `endPort` | `int32` | No | End of port range (requires `port` as start). |

**IPBlock**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `cidr` | `string` | Yes | CIDR notation (e.g., `10.0.0.0/8`, `2001:db8::/32`). |
| `except` | `[]string` | No | CIDR ranges to exclude from `cidr`. |

**Example YAML**:
```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: web-policy
  namespace: prod
  annotations:
    k8s.ovn.org/acl-stateless: "true"  # Optional: enable stateless ACLs
spec:
  podSelector:
    matchLabels:
      app: web
  policyTypes:
  - Ingress
  - Egress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          tier: frontend
      podSelector:
        matchLabels:
          app: client
    - ipBlock:
        cidr: 10.0.0.0/8
        except:
        - 10.1.0.0/16
    ports:
    - protocol: TCP
      port: 80
    - protocol: TCP
      port: 443
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          tier: backend
    ports:
    - protocol: TCP
      port: 3306
  - to:
    - podSelector:
        matchLabels:
          app: dns
    ports:
    - protocol: UDP
      port: 53
```

**Namespace Annotation** (ACL Logging):
```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: prod
  annotations:
    k8s.ovn.org/acl-logging: '{"deny":"alert", "allow":"info"}'
```

---

## References

### Related Controllers

**Upstream Dependencies**:
- **Default Network Controller** (Tier 2): Creates LSPs referenced by policy Port_Groups

**Peer Controllers** (Zone-Level):
- **Admin Network Policy Controller**: Cluster-scoped policy (higher priority than NetworkPolicy)
- **Egress Firewall Controller**: Namespace egress filtering (complementary to NetworkPolicy egress)

**Downstream Dependencies**:
- None (terminal controller)

### Architecture Documents

- **C3 Component Diagram**: [ovn-controller.md](../../architecture/c4/components/ovn-controller.md)
- **C2 Container Diagram**: [container.md](../../architecture/c4/container.md)
- **Architecture Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

**Kubernetes Documentation**:
- [Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- [Declare Network Policy](https://kubernetes.io/docs/tasks/administer-cluster/declare-network-policy/)
- [NetworkPolicy API Reference](https://kubernetes.io/docs/reference/kubernetes-api/policy-resources/network-policy-v1/)

**OVN Documentation**:
- [OVN ACL](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#ACL_TABLE)
- [OVN Port_Group](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Port_Group_TABLE)
- [OVN Address_Set](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Address_Set_TABLE)

**Related Issues**:
- [Kubernetes NetworkPolicy Examples](https://github.com/ahmetb/kubernetes-network-policy-recipes)
- [OVN-Kubernetes Network Policy Implementation](https://github.com/ovn-org/ovn-kubernetes/../design/network-policy.md)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Network Policy controller documentation (Phase 2, Week 7-8) |

---

**Next Controller**: Egress Firewall Controller (namespace egress filtering)
