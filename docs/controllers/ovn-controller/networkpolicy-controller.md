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
- Numeric port and port range (`endPort`) matching for ingress/egress rules (named ports are not resolved)
- Default deny behavior (implicit isolation when any policy selects a pod)
- ACL logging via namespace annotations
- Stateless ACL support via policy annotation (requires `--enable-stateless-netpol`)

**Relationship to Other Policy Types**:
```
Policy Evaluation Order (OVN ACL tiers, lower tier is evaluated first):
1. AdminNetworkPolicy          → ACL tier 1 (DefaultANPACLTier)
2. NetworkPolicy               → ACL tier 2 (DefaultACLTier), priorities 1001 (allow) and 1000 (default deny)  ← This controller
3. BaselineAdminNetworkPolicy  → ACL tier 3 (DefaultBANPACLTier)
```

The ordering between the three policy types comes from the ACL **tier**, not from the ACL priority number: NetworkPolicy ACLs are evaluated **after** AdminNetworkPolicy ACLs and **before** BaselineAdminNetworkPolicy ACLs. The tiers are defined in `go-controller/pkg/types/const.go`.

**Default Deny Semantics**:
- If **no NetworkPolicy** selects a pod, all traffic is allowed (implicit allow-all)
- If **any NetworkPolicy** selects a pod, unmatched traffic is denied (implicit default deny)
- Default deny is implemented per-namespace via shared Port_Groups

### Deployment

**Pod**: `ovnkube-node` (DaemonSet)
**Container**: `ovnkube-controller` (shared with other zone controllers)
**Replicas**: 1 per node (zone-scoped)
**Metrics Port**: Set with `--metrics-bind-address` (no built-in default); `<node IP>:9410` in the helm deployment (`OVN_METRICS_WORKER_PORT` in `dist/images/ovnkube.sh`)
**Leader Election**: No (zone-local reconciliation)

### API Versions

| CRD | API Version | Group | Scope |
|-----|-------------|-------|-------|
| NetworkPolicy | `v1` (GA) | `networking.k8s.io` | Namespace |

### Source Code

**Primary Files**:
```
go-controller/pkg/ovn/
├── base_network_controller_policy.go            # Core policy logic, default deny port groups, local pod membership
├── default_network_controller_policy.go         # WatchNetworkPolicy for the default network
├── gress_policy.go                              # Ingress/egress rule management
├── addresssetmanager/addressset_manager.go      # Shared peer address set management (AddressSetManager)
└── base_network_controller_multipolicy.go       # Multi-network policy support
```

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
            LOCALQ[Pod handler<br/>reconcileNetworkPolicyPortGroups]
            PEERQ[AddressSetManager<br/>pod reconcile]
            NSQ[AddressSetManager<br/>namespace reconcile]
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

    NPQ -->|Publish podSelector index| LOCALQ
    NPQ -->|EnsureAddressSet| PEERQ
    NPQ -->|EnsureAddressSet| NSQ

    LOCALQ -->|Pod events<br/>matched against podSelector| POD
    PEERQ -->|Pod events<br/>matched against peer selectors| POD
    NSQ -->|Namespace events<br/>matched against peer selectors| NS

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

The controller only uses **static** watches. No watcher is created per NetworkPolicy:

#### Static Watches

| Resource | Trigger Event | Action Taken |
|----------|---------------|--------------|
| `NetworkPolicy` | Add/Update/Delete | Create/update/delete policy infrastructure |
| `Namespace` | Update (annotations) | Update ACL logging levels for all policies in namespace |
| `Pod` (network controller pod handler) | Add/Update/Delete | `reconcileNetworkPolicyPortGroups` / `deletePodNetworkPolicyMembership` add or remove the pod's port from the port groups of the policies in its namespace |

#### Selector Evaluation (Per NetworkPolicy)

| Selector | How it is evaluated | Lifecycle |
|----------|---------------------|-----------|
| Policy `podSelector` | Stored as `np.localPodSelector`; matched against pods on every pod event and once when the policy is created | Indexed on policy add, removed on policy delete |
| Peer `namespaceSelector` / `podSelector` | Registered with the shared `AddressSetManager` through `EnsureAddressSet`; the manager's own pod, namespace and node reconcilers keep the address set contents up to date | Reference added per rule peer, released with `DeleteAddressSet` on policy delete |

**Example**:
```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: web-policy
  namespace: prod
spec:
  podSelector:
    matchLabels: {app: web}  # np.localPodSelector, matched against pods in "prod" namespace
  ingress:
  - from:
    - namespaceSelector:      # peer selectors are handed to AddressSetManager.EnsureAddressSet,
        matchLabels: {tier: frontend}
      podSelector:            # which maintains one address set for this selector pair
        matchLabels: {app: client}
```

### Manages

**OVN Northbound Database Objects**:

| NBDB Object | Purpose | Naming | Lifecycle |
|-------------|---------|--------|-----------|
| `Port_Group` (per namespace and direction) | Default deny for pods selected by any policy | Hashed name; `external_ids`: `k8s.ovn.org/owner-type=NetpolNamespace`, `k8s.ovn.org/name=<namespace>`, `direction=Ingress\|Egress` | Created with the first policy in the namespace, deleted with the last |
| `Port_Group` (per policy) | Groups LSPs matching policy's podSelector | Hashed name; `external_ids`: `k8s.ovn.org/owner-type=NetworkPolicy`, `k8s.ovn.org/name=<namespace>:<policy-name>` | Per NetworkPolicy |
| `ACL` (default deny) | Drop unmatched traffic for isolated pods | ACL name `NP:<namespace>:<Ingress\|Egress>`; `external_ids`: owner type `NetpolNamespace`, `direction`, `type=defaultDeny` | Per namespace (ingress/egress) |
| `ACL` (ARP allow) | Allow ARP/ND for isolated pods | Same as default deny with `type=arpAllow` | Per namespace (ingress/egress) |
| `ACL` (ICMP allow) | Allow ICMP/ICMPv6 for isolated pods | Same as default deny with `type=icmpAllow` | Per namespace (ingress/egress), only with `--allow-icmp-network-policy` |
| `ACL` (per rule) | Allow traffic matching policy rules | ACL name `NP:<namespace>:<policy-name>:<Ingress\|Egress>:<rule-idx>`; `external_ids`: owner type `NetworkPolicy`, `direction`, `gress-index`, `port-policy-protocol`, `ip-block-index` | Per ingress/egress rule and protocol |
| `ACL` (hairpin allow) | Allow service hairpin traffic | `external_ids`: owner type `NetpolDefault`, `k8s.ovn.org/name=allow-hairpinning`, `direction`; attached to the cluster port group | Two per network (ingress/egress), created at sync |
| `ACL` (allow from node) | Allow traffic from the node's management port IP to the pods of that node (kubelet probes), regardless of policies | `external_ids`: owner type `NetpolNode`, `k8s.ovn.org/name=<node switch name>`, `ip=<management port IP>`; attached to the node logical switch by `addAllowACLFromNode` | One per management port IP, created with the node switch and garbage collected with it |
| `Address_Set` | Peer IP addresses for rule matching | Hashed name; `external_ids`: `k8s.ovn.org/owner-type=PodSelector`, `k8s.ovn.org/name=<selector key>`, `ip-family` | Owned by the shared `AddressSetManager`, shared by all users of the same selector |
| `Logical_Switch_Port` | Referenced for policy subjects and peers | (existing LSPs) | Referenced only (not managed) |

ACL names are only set for the default deny and per-rule ACLs (`GetACLName`) and are cropped to 63 characters; the other ACLs have no name. Port group and address set names are hashes (`a<number>`, `util.HashForOVN`) of the object's primary ID, so objects are looked up by `external_ids`, not by a readable name. The ID types are defined in `go-controller/pkg/libovsdb/ops/db_object_types.go`.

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

The controller combines three pieces:
- **Static retry framework** for NetworkPolicy CRUD operations
- **Pod-driven membership**: the network controller's pod handler adds/removes local pods to/from policy port groups
- **Shared `AddressSetManager`** for peer selectors (pod/namespace changes only update Address_Set contents)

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
    CreatePolicyPG --> StartPeerWatchers: Peer address sets ensured (AddressSetManager)
    StartPeerWatchers --> StartLocalPodWatcher: Publish podSelector index, sync existing pods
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
    AddToAddressSet --> UpdateACLs: ACLs unchanged (reference Address_Set by name)
    UpdateACLs --> [*]

    StartPeerWatchers --> PeerNamespaceAdd: Namespace matches selector
    PeerNamespaceAdd --> CreateNamespaceAddressSet: AddressSetManager reconciles affected Address_Sets
    CreateNamespaceAddressSet --> WatchPodsInNamespace: Pod IPs of the namespace added
    WatchPodsInNamespace --> [*]

    PolicyDelete --> StopWatchers: Mark deleted, remove from namespace index
    StopWatchers --> DeletePolicyPG: Delete policy Port_Group and ACLs
    DeletePolicyPG --> RemoveFromDefaultDenyPG2: Remove policy's pods from default deny
    RemoveFromDefaultDenyPG2 --> DeleteDefaultDenyPG: If last policy in namespace
    DeleteDefaultDenyPG --> DeleteAddressSets: Release peer Address_Set references
    DeleteAddressSets --> [*]

    NamespaceUpdate --> UpdateDefaultDenyACLs: Update ACL logging for default deny
    UpdateDefaultDenyACLs --> UpdatePolicyACLs: Update ACL logging for all policies in namespace
    UpdatePolicyACLs --> [*]
```

### NetworkPolicy Reconciliation Logic

**Entry Point**: Triggered by NetworkPolicy watch events. The network controller's event handler calls `addNetworkPolicy` for add events and `deleteNetworkPolicy` for delete events (`go-controller/pkg/ovn/base_network_controller_policy.go`).

```go
// Abbreviated reconciliation flow
func (bnc *BaseNetworkController) addNetworkPolicy(policy *knet.NetworkPolicy) error {
    // 1. Save the namespace ACL logging config, then release the namespace lock
    npKey := getPolicyKey(policy)  // "namespace/name"
    nsInfo, nsUnlock := bnc.getNamespaceLocked(policy.Namespace, true)
    if nsInfo == nil {
        return fmt.Errorf("unable to get namespace for network policy %s: namespace doesn't exist", npKey)
    }
    aclLogging := nsInfo.aclLogging
    nsUnlock()

    // 2. Create the network policy without the namespace lock.
    //    On failure, cleanupNetworkPolicy is attempted straight away (deferred).
    _, err := bnc.createNetworkPolicy(policy, &aclLogging)
    if err != nil {
        return fmt.Errorf("failed to create Network Policy %s: %v", npKey, err)
    }

    // 3. Lock the namespace again
    nsInfo, nsUnlock = bnc.getNamespaceLocked(policy.Namespace, false)
    // ... (error if the namespace was deleted meanwhile)
    defer nsUnlock()

    // 4. If the ACL logging levels changed while the policy was being created,
    //    update the default deny ACLs and/or the policy ACLs
    // ...

    // 5. Subscribe the policy to namespace update events
    nsInfo.relatedNetworkPolicies[npKey] = true
    return nil
}
```

`createNetworkPolicy` runs under the per-policy key lock of `bnc.networkPolicies` and performs the steps below. Allow ACLs are created before pods are added to the default deny port groups, to avoid disrupting existing connections.

**Step 1: Build Gress Policies**

The controller parses ingress and egress rules into `gressPolicy` objects (`go-controller/pkg/ovn/gress_policy.go`). This is done inline in `createNetworkPolicy`:

```go
// Inside createNetworkPolicy (abbreviated)
for i, ingressJSON := range policy.Spec.Ingress {
    ingress := newGressPolicy(knet.PolicyTypeIngress, i, policy.Namespace, policy.Name, bnc.controllerName, statelessNetPol, bnc.GetNetInfo())
    np.ingressPolicies = append(np.ingressPolicies, ingress)

    // Each ingress rule can have multiple ports to which we allow traffic.
    for _, portJSON := range ingressJSON.Ports {
        ingress.addPortPolicy(&portJSON)
    }

    for _, fromJSON := range ingressJSON.From {
        err := bnc.setupGressPolicy(np, ingress, fromJSON)
        if err != nil {
            return err
        }
    }
}

// Egress rules are handled the same way with knet.PolicyTypeEgress and egressJSON.To
// ...
```

`setupGressPolicy` handles one peer of a rule:

```go
func (bnc *BaseNetworkController) setupGressPolicy(np *networkPolicy, gp *gressPolicy,
    peer knet.NetworkPolicyPeer) error {
    // IP blocks are stored for direct ACL matching
    if peer.IPBlock != nil {
        gp.addIPBlock(peer.IPBlock)
        return nil
    }
    // ...
    // nil pod selector is equivalent to empty pod selector, which selects all
    podSelector := peer.PodSelector
    if podSelector == nil {
        podSelector = &metav1.LabelSelector{}
    }
    // Ask the shared AddressSetManager for the address set of this selector
    asKey, ipv4as, ipv6as, err := bnc.addressSetManager.EnsureAddressSet(
        podSelector, peer.NamespaceSelector, nil, np.namespace, np.getKeyWithKind(), bnc.controllerName, bnc.GetNetInfo(), useNamespaceAddrSet(peer))
    // The key is recorded even on error, for later cleanup or retry
    np.peerAddressSets = append(np.peerAddressSets, asKey)
    if err != nil {
        return fmt.Errorf("failed to ensure pod selector address set %s: %v", asKey, err)
    }
    gp.addPeerAddressSets(ipv4as, ipv6as)

    return nil
}
```

A peer with a `namespaceSelector` but no `podSelector` is handled in a legacy mode (`useNamespaceAddrSet`): host-networked pods are not added to its address set. Peer address sets are owned by the shared `AddressSetManager` (`go-controller/pkg/ovn/addresssetmanager/addressset_manager.go`), not by the policy. Policies with the same peer selector share one address set; the policy only holds a reference (`np.peerAddressSets`).

**Step 2: Create Default Deny Port Groups**

`addPolicyToDefaultPortGroups` registers the policy in the namespace's shared `defaultDenyPortGroups` entry. If this is the first NetworkPolicy in the namespace, it creates the default deny infrastructure:

```go
// must be called with defaultDenyPortGroups lock
func (bnc *BaseNetworkController) createDefaultDenyPGAndACLs(namespace, policy string, aclLogging *libovsdbutil.ACLLoggingLevels) error {
    ingressPGIDs := bnc.getDefaultDenyPolicyPortGroupIDs(namespace, libovsdbutil.ACLIngress)
    ingressPGName := libovsdbutil.GetPortGroupName(ingressPGIDs)
    ingressACLs := bnc.buildDenyACLs(namespace, ingressPGName, aclLogging, libovsdbutil.ACLIngress)
    egressPGIDs := bnc.getDefaultDenyPolicyPortGroupIDs(namespace, libovsdbutil.ACLEgress)
    egressPGName := libovsdbutil.GetPortGroupName(egressPGIDs)
    egressACLs := bnc.buildDenyACLs(namespace, egressPGName, aclLogging, libovsdbutil.ACLEgress)
    allACLs := append(ingressACLs, egressACLs...)
    ops, err := libovsdbops.CreateOrUpdateACLsOps(bnc.nbClient, nil, bnc.GetSamplingConfig(), allACLs...)
    // ...

    // Port groups start without ports; ports are added when local pods are selected
    ingressPG := libovsdbutil.BuildPortGroup(ingressPGIDs, nil, ingressACLs)
    egressPG := libovsdbutil.BuildPortGroup(egressPGIDs, nil, egressACLs)
    ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(bnc.nbClient, ops, ingressPG, egressPG)
    // ...
    _, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
    // ...
    return nil
}
```

`buildDenyACLs` builds, per direction, a drop ACL at `types.DefaultDenyPriority`, an ARP/ND allow ACL (`(arp || nd)`) at `types.DefaultAllowPriority`, and, when `config.OVNKubernetesFeature.AllowICMPNetworkPolicy` is set, an ICMP allow ACL (`(icmp || icmp6)`).

**Step 3: Create Policy Port Group and ACLs**

Still inside `createNetworkPolicy`, a Port_Group for pods matching the policy's podSelector is created together with the policy ACLs. The port group is created without ports:

```go
// Inside createNetworkPolicy (abbreviated)
pgDbIDs := bnc.getNetworkPolicyPortGroupDbIDs(policy.Namespace, policy.Name)
np.portGroupName = libovsdbutil.GetPortGroupName(pgDbIDs)
ops := []ovsdb.Operation{}

acls := bnc.buildNetworkPolicyACLs(np, aclLogging)
ops, err = libovsdbops.CreateOrUpdateACLsOps(bnc.nbClient, ops, bnc.GetSamplingConfig(), acls...)
// ...

pg := libovsdbutil.BuildPortGroup(pgDbIDs, nil, acls)
ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(bnc.nbClient, ops, pg)
// ...

_, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
```

**Step 4: ACL Generation**

`buildNetworkPolicyACLs` calls `buildLocalPodACLs` on every ingress and egress `gressPolicy`. Each rule generates ACLs based on ports and peers:

```go
func (gp *gressPolicy) buildLocalPodACLs(portGroupName string, aclLogging *libovsdbutil.ACLLoggingLevels) (createdACLs []*nbdb.ACL,
    skippedACLs []*nbdb.ACL) {
    // Base match: traffic to/from the policy's Port_Group
    var lportMatch string
    if gp.policyType == knet.PolicyTypeIngress {
        lportMatch = fmt.Sprintf("outport == @%s", portGroupName)
    } else {
        lportMatch = fmt.Sprintf("inport == @%s", portGroupName)
    }
    action := nbdb.ACLActionAllowRelated
    if gp.isNetPolStateless {
        action = nbdb.ACLActionAllowStateless
    }
    // One set of ACLs per protocol
    for protocol, l4Match := range libovsdbutil.GetL4MatchesFromNetworkPolicyPorts(gp.portPolicies) {
        if len(gp.ipBlocks) > 0 {
            // A single combined ACL for all IP blocks of the rule
            ipBlockMatch := gp.getMatchFromIPBlock(lportMatch, l4Match)
            aclIDs := gp.getNetpolACLDbIDs(ipBlockCombinedIdx, protocol)
            acl := libovsdbutil.BuildACLWithDefaultTier(aclIDs, types.DefaultAllowPriority, ipBlockMatch, action,
                aclLogging, gp.aclPipeline)
            createdACLs = append(createdACLs, acl)
        }
        // If there are pod/namespace selectors, allow packets from/to those address sets;
        // if the rule has no peers at all, allow from all sources or to all destinations.
        if gp.hasPeerSelector || gp.isEmpty() {
            var l3Match, addrSetMatch string
            if gp.isEmpty() {
                l3Match = gp.allIPsMatch()
            } else {
                l3Match = gp.getL3MatchFromAddressSet()
            }
            // addrSetMatch = "<l3Match> [&& <l4Match>] && <lportMatch>"
            // ...
            aclIDs := gp.getNetpolACLDbIDs(emptyIdx, protocol)
            acl := libovsdbutil.BuildACLWithDefaultTier(aclIDs, types.DefaultAllowPriority, addrSetMatch, action,
                aclLogging, gp.aclPipeline)
            // An ACL with an empty l3Match is returned in skippedACLs instead
            // ...
        }
    }
    return
}
```

**Example ACL Matches**:
```
// Ingress rule: Allow TCP port 80 from a peer selector (IPv4 single stack)
ip4.src == {$a1234567890} && tcp && tcp.dst==80 && outport == @a9876543210

// Egress rule: Allow to 10.0.0.0/8 except 10.1.0.0/16
(ip4.dst == 10.0.0.0/8 && ip4.dst != {10.1.0.0/16}) && inport == @a9876543210

// Port group and address set names are hashed names derived from their DB IDs
// Action: allow-related (stateful) or allow-stateless (stateless)
// Priority: 1001 (higher than default deny at 1000)
```

**Step 5: Publish the Local Pod Selector and Sync Existing Pods**

There are no per-policy pod or namespace watchers. After the port group exists, `createNetworkPolicy` stores the parsed `podSelector` in `np.localPodSelector`, indexes the policy by namespace, and adds the pods that already match:

```go
// Inside createNetworkPolicy (abbreviated)
sel, err := metav1.LabelSelectorAsSelector(&policy.Spec.PodSelector)
// ...
np.localPodSelector = sel
bnc.addNetworkPolicyToNamespaceIndex(np)

// Pod events observing the published policy wait on the policy lock until
// this initial snapshot is committed.
pods, err := bnc.watchFactory.GetPodsBySelector(policy.Namespace, policy.Spec.PodSelector)
// ...
if err := bnc.addLocalPodsToNetworkPolicy(np, objs...); err != nil {
    return fmt.Errorf("failed to sync local pods for network policy %s/%s: %w", policy.Namespace, policy.Name, err)
}
```

**Step 6: Local Pod Event Handling**

Local pod membership is driven by the network controller's regular pod handler. After a pod add/update is processed, the controller calls `reconcileNetworkPolicyPortGroups`, which checks the pod against every policy indexed for the pod's namespace:

```go
func (bnc *BaseNetworkController) reconcileNetworkPolicyPortGroups(pod *corev1.Pod) error {
    var errs []error
    for _, npKey := range bnc.getNetworkPolicyKeysForNamespace(pod.Namespace) {
        err := bnc.networkPolicies.DoWithLock(npKey, func(npKey string) error {
            np, ok := bnc.networkPolicies.Load(npKey)
            if !ok || np.deleted || np.localPodSelector == nil {
                return nil
            }
            if np.localPodSelector.Matches(labels.Set(pod.Labels)) {
                return bnc.addLocalPodsToNetworkPolicy(np, pod)
            }
            return bnc.deleteLocalPodsFromNetworkPolicy(np, pod)
        })
        // ... (errors are collected)
    }
    return utilerrors.Join(errs...)
}
```

On pod delete, `deletePodNetworkPolicyMembership` removes the pod from every policy of its namespace. Adding pods to a policy:

```go
func (bnc *BaseNetworkController) addLocalPodsToNetworkPolicy(np *networkPolicy, objs ...interface{}) error {
    // Get LSP UUIDs for new pods that are not listed in np.localPods
    // (only pods scheduled on a local zone node with a port in the logical port cache)
    portNamesToUUIDs, policyPortUUIDs, errs := bnc.getNewLocalPolicyPorts(np, objs...)

    if len(portNamesToUUIDs) > 0 {
        var err error
        // Add pods to policy port group
        var ops []ovsdb.Operation
        if !PortGroupHasPorts(bnc.nbClient, np.portGroupName, policyPortUUIDs) {
            ops, err = libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, nil, np.portGroupName, policyPortUUIDs...)
            // ...
        }
        // Add pods to default deny port groups (ingress and/or egress);
        // ops are transacted by denyPGAddPorts
        if err = bnc.denyPGAddPorts(np, portNamesToUUIDs, ops); err != nil {
            return fmt.Errorf("unable to add new pod to default deny port group: %v", err)
        }
        // All operations were successful, update np.localPods
        for portName, portUUID := range portNamesToUUIDs {
            np.localPods.Store(portName, portUUID)
        }
    }

    if len(errs) > 0 {
        return utilerrors.Join(errs...)
    }
    return nil
}
```

**Default Deny Port Group Reference Counting**:

The controller uses reference counting to manage default deny port groups:

```go
// defaultDenyPortGroups is a shared object and should be used by only 1 thread at a time
type defaultDenyPortGroups struct {
    // ingressPortToPolicies maps port name → set of policy keys
    ingressPortToPolicies map[string]sets.Set[string]
    egressPortToPolicies  map[string]sets.Set[string]
    // policies is a map of policies that use this port group
    policies map[string]bool
}

func (sharedPGs *defaultDenyPortGroups) addPortsForPolicy(np *networkPolicy,
    portNamesToUUIDs map[string]string) (ingressDenyPorts, egressDenyPorts []string) {
    ingressDenyPorts = []string{}
    egressDenyPorts = []string{}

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

The NetworkPolicy code does not handle peer pod or namespace events itself. The shared `AddressSetManager` watches pods, namespaces and nodes (`reconcilePod`, `reconcileNamespace`, `reconcileNode`) and recomputes the affected address sets in `reconcileAddressSet`. Because the policy ACLs reference the address sets by name, peer changes update only the Address_Set contents; the ACLs are not rebuilt.

### Policy Deletion Logic

When a NetworkPolicy is deleted, `deleteNetworkPolicy` first removes the policy from `nsInfo.relatedNetworkPolicies` and then, under the policy key lock, calls `cleanupNetworkPolicy`:

```go
// cleanupNetworkPolicy should be retriable
// It updates bnc.networkPolicies on success, should be called with bnc.networkPolicies key locked.
func (bnc *BaseNetworkController) cleanupNetworkPolicy(np *networkPolicy) error {
    npKey := np.getKey()
    // 1. Prevent pod updates from using a policy whose cleanup is still pending
    np.deleted = true
    bnc.deleteNetworkPolicyFromNamespaceIndex(np)

    // 2. Delete the policy port group (ACLs are garbage collected with it), idempotent
    ops, err := libovsdbops.DeletePortGroupsOps(bnc.nbClient, nil, np.portGroupName)
    // ...

    // 3. Remove the policy's pods from the default deny port groups;
    //    this also transacts the port group deletion ops
    err = bnc.denyPGDeletePorts(np, nil, true, ops)
    // ...
    np.localPods = sync.Map{}

    // 4. Unregister the policy from the namespace default deny port groups.
    //    This deletes the default deny port groups if no policies remain.
    err = bnc.delPolicyFromDefaultPortGroups(np)
    // ...

    // 5. Release the peer address sets. This may delete an address set, so it is
    //    done after the ACLs are deleted to avoid ovn-controller errors.
    for i, asKey := range np.peerAddressSets {
        if err := bnc.addressSetManager.DeleteAddressSet(asKey, np.getKeyWithKind()); err != nil {
            // ... (keeps the remaining keys for retry)
            return fmt.Errorf("failed to delete network policy from peer address set %s: %v", asKey, err)
        }
    }
    np.peerAddressSets = nil

    // 6. Remove from bnc.networkPolicies cache; this is the signal that cleanup was successful
    bnc.networkPolicies.Delete(npKey)
    return nil
}
```

### Priority Levels

NetworkPolicy ACLs use fixed priorities:

| ACL Type | Priority | Purpose | OVN Action |
|----------|----------|---------|------------|
| Policy Allow Rules | 1001 (`DefaultAllowPriority`) | Allow matching traffic | `allow-related` (stateful) or `allow-stateless` (stateless) |
| Default Deny | 1000 (`DefaultDenyPriority`) | Drop unmatched traffic for isolated pods | `drop` |
| ARP Allow | 1001 (`DefaultAllowPriority`) | Allow ARP/ND for isolated pods | `allow` |
| ICMP Allow (optional) | 1001 (`DefaultAllowPriority`) | Allow ICMP/ICMPv6 for isolated pods when `--allow-icmp-network-policy` is set | `allow` |
| Hairpin Allow | 1001 (`DefaultAllowPriority`) | Allow service hairpin traffic (cluster port group) | `allow-related` |
| Allow From Node | 1001 (`DefaultAllowPriority`) | Allow traffic from the node management port IP (node switch) | `allow-related` |

All of these ACLs are built with `BuildACLWithDefaultTier`, i.e. in ACL tier 2 (`DefaultACLTier`).

**Comparison with Other Policy Types**:
- **AdminNetworkPolicy** (ANP): tier 1 (`DefaultANPACLTier`), evaluated before NetworkPolicy
- **NetworkPolicy**: tier 2 (`DefaultACLTier`), priorities 1000 and 1001
- **BaselineAdminNetworkPolicy** (BANP): tier 3 (`DefaultBANPACLTier`), evaluated after NetworkPolicy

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
- `spec.policyTypes` decides which default deny port group(s) a selected pod joins (`np.isIngress` / `np.isEgress`). The allow ACLs are built from all ingress and egress rules of the policy regardless of its policy types

**Default Deny ACLs** (`buildDenyACLs`; `<ingress-pg>` / `<egress-pg>` are the hashed names of the namespace's default deny port groups):
```
// Ingress default deny (direction to-lport)
outport == @<ingress-pg> && (arp || nd)  → allow (priority 1001)
outport == @<ingress-pg>                 → drop  (priority 1000)

// Egress default deny (direction from-lport, options apply-after-lb=true)
inport == @<egress-pg> && (arp || nd)    → allow (priority 1001)
inport == @<egress-pg>                   → drop  (priority 1000)

// Only with --allow-icmp-network-policy, per direction
<outport|inport> == @<pg> && (icmp || icmp6) → allow (priority 1001)
```

### Hairpin Traffic Allowance

The controller creates special ACLs to allow service hairpin traffic (pod accessing service VIP that resolves to itself):

```go
func (bnc *BaseNetworkController) addHairpinAllowACL() error {
    // match is "ip4.src == <V4 hairpin masquerade IP>", "ip6.src == <V6 hairpin masquerade IP>",
    // or both joined with "||", depending on config.IPv4Mode / config.IPv6Mode
    // ...

    ingressACLIDs := bnc.getNetpolDefaultACLDbIDs(string(knet.PolicyTypeIngress))
    ingressACL := libovsdbutil.BuildACLWithDefaultTier(ingressACLIDs, types.DefaultAllowPriority, match,
        nbdb.ACLActionAllowRelated, nil, libovsdbutil.LportIngress)

    egressACLIDs := bnc.getNetpolDefaultACLDbIDs(string(knet.PolicyTypeEgress))
    egressACL := libovsdbutil.BuildACLWithDefaultTier(egressACLIDs, types.DefaultAllowPriority, match,
        nbdb.ACLActionAllowRelated, nil, libovsdbutil.LportEgressAfterLB)

    ops, err := libovsdbops.CreateOrUpdateACLsOps(bnc.nbClient, nil, nil, ingressACL, egressACL)
    // ...

    // Attach to cluster-wide port group
    ops, err = libovsdbops.AddACLsToPortGroupOps(bnc.nbClient, ops, bnc.getClusterPortGroupName(types.ClusterPortGroupNameBase),
        ingressACL, egressACL)
    // ...

    _, err = libovsdbops.TransactAndCheck(bnc.nbClient, ops)
    // ...
    return nil
}
```

**Why Hairpin Allowance?**
- Hairpinned service traffic (pod→service→same pod) is SNATed to the OVN service hairpin masquerade IP, so it no longer carries the pod's own source IP
- Without these ACLs that traffic would hit the default deny ACLs of an isolated pod
- The ACLs match only on the masquerade source IP and are attached to the cluster port group, so they apply to every pod of the network

### Stateless NetworkPolicy Support

The controller supports **stateless** ACLs via annotation. The annotation is only honoured when the feature is enabled with `--enable-stateless-netpol` (`config.OVNKubernetesFeature.EnableStatelessNetPol`); otherwise it is ignored and the ACLs stay stateful:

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
- **Stateless**: `allow-stateless` action, no connection tracking
  - Both directions must be explicitly allowed

Changing the annotation value on an existing policy is treated like a spec change: the policy is deleted and added again.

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

The `deny` severity is applied to the default deny (`drop`) ACLs of the namespace, the `allow` severity to the policy allow ACLs. The ARP, ICMP and hairpin allow ACLs are never logged. An unparsable annotation or an invalid severity disables the corresponding logging and is reported as a warning in the ovnkube-controller log. Logged ACLs use the `acl-logging` meter (`types.OvnACLLoggingMeter`), whose rate is set with `--acl-logging-rate-limit` (default 20).

**Update Logic**:
```go
func (bnc *BaseNetworkController) handleNetPolNamespaceUpdate(namespace string, nsInfo *namespaceInfo) error {
    // Update default deny ACLs
    if err := bnc.updateACLLoggingForDefaultACLs(namespace, nsInfo); err != nil {
        return fmt.Errorf("failed to update default deny ACLs for namespace %s: %v", namespace, err)
    }
    // Update all network policy ACLs in namespace
    for npKey := range nsInfo.relatedNetworkPolicies {
        err := bnc.networkPolicies.DoWithLock(npKey, func(_ string) error {
            np, found := bnc.networkPolicies.Load(npKey)
            if !found {
                // ... (logged, not an error)
                return nil
            }
            return bnc.updateACLLoggingForPolicy(np, &nsInfo.aclLogging)
        })
        if err != nil {
            return fmt.Errorf("unable to update ACL for network policy %s: %v", npKey, err)
        }
    }
    return nil
}
```

### Named Port Resolution

Unlike the AdminNetworkPolicy controller, the NetworkPolicy implementation does not resolve named ports. `gressPolicy.addPortPolicy` only reads the numeric value of a rule port (`portJSON.Port.IntVal`) together with the optional `EndPort`; a port given by name, as in the following policy, is not translated to the container port number. Because `IntVal` is 0 for a named port, the rule is stored without a port and the resulting ACL matches every port of that protocol (for example `tcp` instead of `tcp && tcp.dst==<port>`):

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
    - port: metrics  # Named port: not resolved, the ACL allows all TCP ports from the peer
      protocol: TCP
```

**Port handling** (`go-controller/pkg/ovn/gress_policy.go`):
```go
// If the port is not specified, it implies all ports for that protocol
func (gp *gressPolicy) addPortPolicy(portJSON *knet.NetworkPolicyPort) {
    var pp *libovsdbutil.NetworkPolicyPort
    protocol := corev1.ProtocolTCP
    if portJSON.Protocol != nil {
        protocol = *portJSON.Protocol
    }
    if portJSON.Port != nil && portJSON.EndPort != nil {
        pp = libovsdbutil.GetNetworkPolicyPort(protocol, portJSON.Port.IntVal, *portJSON.EndPort)
    } else if portJSON.Port != nil {
        pp = libovsdbutil.GetNetworkPolicyPort(protocol, portJSON.Port.IntVal, 0)
    } else {
        pp = libovsdbutil.GetNetworkPolicyPort(protocol, 0, 0)
    }
    gp.portPolicies = append(gp.portPolicies, pp)
}
```

### Zone-Scoped Reconciliation

Like AdminNetworkPolicy controller, NetworkPolicy controller only manages pods in its local zone:

```go
func (bnc *BaseNetworkController) getNewLocalPolicyPorts(np *networkPolicy,
    objs ...interface{}) (policyPortsToUUIDs map[string]string, policyPortUUIDs []string, errs []error) {
    // ...
    for _, obj := range objs {
        pod := obj.(*corev1.Pod)

        // Skip unscheduled pods
        if pod.Spec.NodeName == "" {
            continue
        }

        // Skip pods that are not on a local zone node
        if !bnc.isPodScheduledOnLocalNode(pod) {
            continue
        }

        // Skip host-networked pods, overlay node pods, completed pods
        if !bnc.podExpectedInLogicalCache(pod) {
            continue
        }

        for _, nadKey := range bnc.getPodNADKeys(pod) {
            // Skip ports already recorded in np.localPods
            // ...

            // Get LSP from local cache; an error (or an LSP scheduled for
            // removal) is returned so the pod is retried
            portInfo, err := bnc.logicalPortCache.get(pod, nadKey)
            // ...
        }
    }

    return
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

// The retry framework for NetworkPolicy objects is created with the other
// retry frameworks of the network controller
oc.retryNetworkPolicies = oc.newRetryFramework(factory.PolicyType)

// go-controller/pkg/ovn/default_network_controller_policy.go
func (oc *DefaultNetworkController) WatchNetworkPolicy() error {
    _, err := oc.retryNetworkPolicies.WatchResource()
    return err
}
```

**Update handling**: NetworkPolicy has no dedicated update function in the retry framework. An update is ignored unless the `spec` or the `k8s.ovn.org/acl-stateless` annotation changed (`areResourcesEqual` in `go-controller/pkg/ovn/base_event_handler.go`); otherwise the old policy is deleted and the new one is added.

### CLI Flags & Environment Variables

**Feature Flags** (`go-controller/pkg/config/config.go`):
- `--enable-stateless-netpol`: Honour the `k8s.ovn.org/acl-stateless` policy annotation (`config.OVNKubernetesFeature.EnableStatelessNetPol`)
- `--allow-icmp-network-policy`: Allow ICMP/ICMPv6 traffic to bypass the NetworkPolicy default deny ACLs (`config.OVNKubernetesFeature.AllowICMPNetworkPolicy`)
- `--acl-logging-rate-limit`: Rate limit of the ACL logging meter, default 20 (`config.Logging.ACLLoggingRateLimit`)

**Global Flags** (inherited):
- `--metrics-bind-address`: Address and port of the ovnkube metrics server (no default in the binary; `<node IP>:9410` when the container is started with `ovnkube.sh ovnkube-controller-with-node`)
- `--metrics-enable-scale`: Register the scale metrics, including the NetworkPolicy latency histograms (`config.Metrics.EnableScaleMetrics`)

**Environment Variables** (read by the image entrypoint script `ovnkube.sh` and translated to the flags above):
- `OVNKUBE_LOGLEVEL`: Log verbosity
- `OVN_STATELESS_NETPOL_ENABLE`: Adds `--enable-stateless-netpol`
- `OVN_ALLOW_ICMP_NETPOL`: Adds `--allow-icmp-network-policy`
- `OVN_ACL_LOGGING_RATE_LIMIT`: Sets `--acl-logging-rate-limit`
- `OVNKUBE_METRICS_SCALE_ENABLE`: Adds `--metrics-enable-scale`

### Admission Control

No custom webhooks. NetworkPolicy validation is handled by the Kubernetes API server.

---

## Testing

### Unit Tests

**Location**: `go-controller/pkg/ovn/policy_test.go`, `go-controller/pkg/ovn/policy_stale_test.go`, `go-controller/pkg/ovn/gress_policy_test.go`

**Test Coverage**:
- NetworkPolicy reconciliation with various podSelector/peer combinations
- Default deny port group reference counting
- ACL generation for different port configurations
- Address set management
- Ingress/egress rule processing
- IP block CIDR matching
- Pod-driven local pod membership
- Stateless policy support

**Run Unit Tests** (from `go-controller/`):
```bash
PKGS=./pkg/ovn hack/test-go.sh focus "OVN NetworkPolicy Operations"
```

**Example Tests**: the main suite is `ginkgo.Describe("OVN NetworkPolicy Operations", ...)` in `go-controller/pkg/ovn/policy_test.go`. Its specs include "creates default hairpinning ACLs", "deletes stale port groups", "correctly creates and deletes a networkpolicy allowing a port to a local pod", "pod reconcile updates existing network policy local pod membership" and "reconciles a deleted networkpolicy". Each spec starts a fake OVN controller on a libovsdb test harness, creates the namespaces, pods and policies through a fake clientset, starts `WatchNetworkPolicy()`, and compares the NBDB contents (port groups, ACLs, address sets) with the expected data using `libovsdbtest.HaveData`. `gress_policy_test.go` (`TestGetMatchFromIPBlock`) covers IP block match generation, and `policy_stale_test.go` ("OVN Stale NetworkPolicy Operations") covers the cleanup of ACLs and address sets left by older versions.

### E2E Tests

**E2E Test Files** (in `test/e2e/`):
- `acl_logging.go`: "ACL Logging for NetworkPolicy"
- `network_policy_icmp.go`: "Network Policy: ICMP bypass" (`--allow-icmp-network-policy`)
- `network_segmentation_policy.go`: NetworkPolicy on user defined networks

The generic NetworkPolicy behaviour (allow rules, default deny, namespace and pod selectors, IP blocks) is covered by the upstream Kubernetes NetworkPolicy e2e specs. The shard script `test/scripts/e2e-kind.sh` selects upstream specs with the `[sig-network]` focus. That script skips the upstream named port specs (`named port.+\[Feature:NetworkPolicy\]`), because named ports are not implemented.

**Run E2E Tests** (from `test/`, against a KinD cluster created with `contrib/kind.sh`):
```bash
# OVN-Kubernetes specific specs in test/e2e
make control-plane WHAT="ACL Logging for NetworkPolicy"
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
# Port group names are hashes, so look the port groups up by external_ids.

# List default deny port groups (one with direction=Ingress, one with direction=Egress)
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod'

# Check policy port group (the "ports" column lists the selected LSP UUIDs)
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
```

**Verify ACLs**:
```bash
# List ACLs for policy
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'

# Example output for the ingress rule (abbreviated, hashes are placeholders):
# action              : allow-related
# direction           : to-lport
# match               : "ip4.src == {$a1234567890} && tcp && tcp.dst==80 && outport == @a9876543210"
# name                : "NP:prod:web-allow-frontend:Ingress:0"
# priority            : 1001
# tier                : 2

# Check default deny ACLs
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod'
```

**Verify Address Sets**:
```bash
# Peer address sets belong to the shared AddressSetManager and are keyed by selector, not by policy.
# List all of them and pick the one whose name is referenced in the ACL match:
ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=PodSelector'

# Check addresses of the address set referenced as $a1234567890 in the ACL match
ovn-nbctl get Address_Set a1234567890 addresses
```

**Check Metrics** (only registered with `--metrics-enable-scale`):
```bash
# Query Prometheus metrics on the address given with --metrics-bind-address
# (<node IP>:9410 in the helm deployment)
curl -s http://<node IP>:9410/metrics | grep network_policy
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

# Run the ovn-nbctl commands in the ovnkube-node pod of the node hosting the pod
# (each zone has its own NBDB and only contains the ports of its local pods).

# 3. Check policy port group in NBDB
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
# Expected: Port_Group with LSP UUIDs

# 4. Check if pod's LSP is in port group (the LSP of a default network pod is named <namespace>_<pod>)
POD_LSP=$(ovn-nbctl --bare --columns=_uuid find Logical_Switch_Port name=prod_web-abc)
ovn-nbctl --bare --columns=ports find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"' | grep $POD_LSP
# Expected: Pod's LSP UUID should be present

# 5. Check ACLs
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
# Expected: ACLs with priority 1001, action allow-related

# 6. Check default deny port group
ovn-nbctl --bare --columns=ports find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod' external_ids:direction=Ingress | grep $POD_LSP
# Expected: Pod's LSP UUID should be present
```

**Common Causes**:
1. **PodSelector doesn't match any pods**: Check label selector
2. **Pod not scheduled yet**: LSP not created
3. **Pod is host-networked**: NetworkPolicy doesn't apply to host-network pods
4. **Policy is ingress-only but testing egress**: Check `policyTypes` field
5. **Wrong zone inspected**: The pod's port is only added to the port groups in the NBDB of the zone hosting the pod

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
POD_LSP=$(ovn-nbctl --bare --columns=_uuid find Logical_Switch_Port name=prod_web-abc)
ovn-nbctl --bare --columns=ports find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod' external_ids:direction=Ingress | grep $POD_LSP
# Expected: Pod LSP should be present

# 2. Check default deny ACLs
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod' external_ids:direction=Ingress external_ids:type=defaultDeny
# Expected: ACL with priority 1000, action drop

# 3. Check controller logs for errors adding the pod
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "default deny port group"
```

**Common Causes**:
1. **Policy does not isolate that direction**: A pod is only added to the ingress (egress) default deny port group by policies whose `policyTypes` include `Ingress` (`Egress`)
2. **Pod's logical port not ready**: `getNewLocalPolicyPorts` returns an error when the LSP is not in the logical port cache yet; the pod event is retried
3. **NBDB transaction failure**: The error is returned to the retry framework and logged; the pod is not recorded in `np.localPods` until the transaction succeeds

**Resolution**:
```bash
# Re-create policy to force reconciliation
kubectl delete networkpolicy -n prod web-allow-frontend
kubectl apply -f policy.yaml

# Restart the ovnkube-node pod; on startup all policies are added again
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

**Prevention**:
- Enable scale metrics (`--metrics-enable-scale`) to track local pod event latency
- Check for NBDB errors in controller logs

---

### Scenario 3: Address Set Not Updating for Peer Pods

**Symptoms**:
- New pod created matching peer selector
- Pod IP not added to Address_Set
- Policy rule not matching traffic from new pod

**Diagnosis**:
```bash
# 1. Find the address set referenced by the policy ACL and check its contents
ovn-nbctl --columns=match find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
# The match contains the address set name, e.g. ip4.src == {$a1234567890}
ovn-nbctl get Address_Set a1234567890 addresses
# Expected: Should include new pod IP

# 2. Check pod status
kubectl get pod frontend-abc -n frontend -o yaml | grep podIP

# 3. Check which peer address sets the policy was added to
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "added to peer address sets"
```

**Common Causes**:
1. **Pod not running**: IP not allocated yet
2. **Namespace selector doesn't match**: Both namespace and pod selectors must match (if both specified)
3. **Policy creation failed partway**: `setupGressPolicy` returned an error; the policy is cleaned up and retried
4. **Address set reconcile failing**: The `AddressSetManager` reconciles pods, namespaces and nodes itself; check its errors in the controller log

**Resolution**:
```bash
# Wait for pod to be running
kubectl wait --for=condition=Ready pod/frontend-abc -n frontend --timeout=60s

# Check namespace labels
kubectl get namespace frontend --show-labels

# Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Re-create the policy (an annotation-only change does not trigger reconciliation)
kubectl delete networkpolicy -n prod web-allow-frontend
kubectl apply -f policy.yaml
```

**Prevention**:
- Test peer selectors with `kubectl get pods -A -l <selector>`
- Use namespace selectors carefully (an empty `namespaceSelector: {}` matches all namespaces)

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
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
# Expected: log=true, severity=<allow level>, meter=acl-logging

# 3. Check default deny ACL logging
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod' external_ids:type=defaultDeny
# Expected: log=true, severity=<deny level> (the arpAllow/icmpAllow ACLs are never logged)

# 4. Check for annotation parsing warnings
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "ACL logging contained malformed annotation"

# 5. Check OVN controller logs
ssh <node>
tail -f /var/log/ovn/ovn-controller.log | grep acl_log
```

**Common Causes**:
1. **Invalid JSON in annotation**: Logging is disabled and a warning is logged by ovnkube-controller
2. **Log level not supported**: An invalid severity disables logging for that verdict
3. **Only one verdict configured**: `deny` only affects the default deny ACLs, `allow` only the policy allow ACLs
4. **Rate limited**: Log messages above `--acl-logging-rate-limit` are dropped by the `acl-logging` meter

**Resolution**:
```bash
# Fix annotation JSON; existing ACLs are updated in place when the annotation changes
kubectl annotate namespace prod k8s.ovn.org/acl-logging='{"deny":"alert", "allow":"info"}' --overwrite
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
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
# Expected: No results

# 3. Check for stale default deny port group
kubectl get networkpolicy -n prod
# If no policies exist, default deny PG should not exist
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=prod'

# 4. Check for stale ACLs
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="prod:web-allow-frontend"'
# Expected: No results

# 5. Check controller logs for deletion
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Cleaning up network policy prod/web-allow-frontend"
```

**Common Causes**:
1. **Controller not running during deletion**: Policy deleted while controller down; cleaned up by `syncNetworkPolicies` at the next start
2. **NBDB transaction failure**: `cleanupNetworkPolicy` returned an error; the delete is retried by the retry framework
3. **Other policies still exist in the namespace**: The default deny port groups are only deleted with the last policy of the namespace

**Resolution**:
```bash
# Restart the ovnkube-node pod. At startup syncNetworkPolicies deletes the policy port groups
# (with their ACLs) of policies that no longer exist and the default deny port groups of
# namespaces without policies; the AddressSetManager removes unreferenced peer address sets.
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

**Prevention**:
- Check the controller log for failed deletions

---

## Metrics & Observability

### Prometheus Metrics

The NetworkPolicy latency histograms are defined in `go-controller/pkg/metrics/ovnkube_controller.go` and are only registered when scale metrics are enabled (`--metrics-enable-scale`, `config.Metrics.EnableScaleMetrics`):

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_network_policy_event_latency_seconds` | Histogram | `event` | Latency of full network policy event handling (`add`, `delete`). Recorded by `addNetworkPolicy` / `deleteNetworkPolicy` for the default network and primary user defined networks |
| `ovnkube_controller_network_policy_local_pod_event_latency_seconds` | Histogram | `event` | Latency of local pod handling (`add`, `delete`). Recorded by `addLocalPodsToNetworkPolicy` / `deleteLocalPodsFromNetworkPolicy` for the default network |

The peer-side histograms `ovnkube_controller_network_policy_peer_namespace_event_latency_seconds`, `ovnkube_controller_pod_selector_address_set_pod_event_latency_seconds` and `ovnkube_controller_pod_selector_address_set_namespace_event_latency_seconds` are still registered, but no non-test code calls their recorders (`RecordNetpolPeerNamespaceEvent`, `RecordPodSelectorAddrSetPodEvent`, `RecordPodSelectorAddrSetNamespaceEvent`), so they stay empty.

**Example Queries**:
```promql
# Average local pod event latency
rate(ovnkube_controller_network_policy_local_pod_event_latency_seconds_sum[5m]) /
rate(ovnkube_controller_network_policy_local_pod_event_latency_seconds_count[5m])

# 99th percentile of network policy add latency
histogram_quantile(0.99, rate(ovnkube_controller_network_policy_event_latency_seconds_bucket{event="add"}[5m]))
```

### Logs

**Key Log Messages**:

| Log Level | Message Pattern | Meaning |
|-----------|-----------------|---------|
| `Info` | `Adding network policy %s for network %s` | NetworkPolicy add started |
| `Info` | `Policy %s added to peer address sets %v` | Peer address sets ensured for all rules |
| `Info` | `Create network policy %s resources completed, update namespace loglevel` | Port group, ACLs and local pods created |
| `Info` | `Create network policy %s failed, try to cleanup` | Creation failed, immediate cleanup attempted |
| `Info` | `Cleaning up network policy %s` | NetworkPolicy deleted (or cleanup after failed create) |
| `Info` | `ACL logging for network policy %s in namespace %s set to deny=%s, allow=%s` | ACL logging levels used for the new policy |
| `Info` | `ACL for network policy: %s, updated to new log level: %s` | Policy ACLs updated after a namespace annotation change |
| `V(5)` | `Setting network policy ACLs for ns: %s` | Namespace ACL logging update |
| `Info` | `Processing NetworkPolicy %s/%s to delete %d local pods...` | Local pod removal |
| `V(5)` | `Fresh LSP %s for network policy %s found in cache` | LSP successfully retrieved for policy |
| `Warning` | `Stale LSP %s for network policy %s found in cache` | LSP scheduled for deletion, will retry |
| `Warning` | `Failed to get get LSP for pod %s/%s NAD key %s for networkPolicy %s, err: %v` | LSP not found in cache, will retry |
| `Error` | `Netpol was deleted from cache, but not from namespace related objects` | Inconsistent state (should not happen) |

**Log Query Examples**:
```bash
# Check for policy reconciliation errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i "error.*network policy"

# Check local pod removals
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Processing NetworkPolicy.*local pods"

# Check for default deny port group errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "default deny port group"
```

### Events

The NetworkPolicy code in `base_network_controller_policy.go` does **not** emit Kubernetes events or update any status; failures are only visible in the ovnkube-controller log.

### Health Checks

There is no NetworkPolicy-specific readiness or liveness check. NetworkPolicy handling starts with the network controller (`WatchNetworkPolicy`) and runs inside the `ovnkube-controller` container, so its health is the health of that container.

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
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="default:health-check"'
# Expected: one Port_Group (with a hashed name)

# Clean up
kubectl delete networkpolicy -n default health-check
```

---

## Performance

### NBDB Footprint

The repository contains no measured CPU, memory, latency or throughput figures for this controller; use the scale metrics above to measure a given cluster. The number of NBDB objects follows directly from the code:

- **Per Namespace** (with policies): 2 Port_Groups (ingress/egress default deny) + 4 ACLs (default deny and ARP allow per direction), or 6 ACLs with `--allow-icmp-network-policy`
- **Per NetworkPolicy**: 1 Port_Group + N ACLs
  - Per rule and protocol: one ACL for all selector peers (or for an empty peer list) and one combined ACL for all IP blocks
- **Peer Address_Sets**: one per distinct selector key and IP family, shared between all policies (and other `AddressSetManager` users) with the same selector
- **Per network**: 2 hairpin allow ACLs on the cluster port group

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

**2. Namespace Index and Shared Address Sets**

Avoids evaluating every policy for every pod event:

```go
// A pod event only visits the policies of the pod's namespace
for _, npKey := range bnc.getNetworkPolicyKeysForNamespace(pod.Namespace) {
    // ... match np.localPodSelector against pod.Labels
}

// Peer selectors are not watched per policy: policies with the same peer
// selector share one address set maintained by the AddressSetManager
```

**3. Batch Operations**

Adding a pod to the policy port group and to the default deny port groups is one transaction: `addLocalPodsToNetworkPolicy` builds the policy port group ops and hands them to `denyPGAddPorts`, which appends the default deny ops and transacts:

```go
// addLocalPodsToNetworkPolicy
ops, err = libovsdbops.AddPortsToPortGroupOps(bnc.nbClient, nil, np.portGroupName, policyPortUUIDs...)
// denyPGAddPorts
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
sharedPGs, ok := bnc.sharedNetpolPortGroups.Load(pgKey)
```

**5. Early Exit for Deleted Policies**

Pod-driven membership updates check the deletion flag under the policy key lock to avoid working on a policy whose cleanup is pending:

```go
// Inside reconcileNetworkPolicyPortGroups
err := bnc.networkPolicies.DoWithLock(npKey, func(npKey string) error {
    np, ok := bnc.networkPolicies.Load(npKey)
    if !ok || np.deleted || np.localPodSelector == nil {
        return nil  // Early exit, policy is gone or being deleted
    }
    // ... process pod ...
})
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
  - Default deny Port_Groups of "prod" contain web-1's LSP (zone-local)
  - Policy Port_Group contains web-1's LSP (zone-local)
  - Peer Address_Set = {10.244.0.5, 10.244.1.10} (cluster-wide)

Zone B (Node 2):
  - Pod web-2 (10.244.1.10) in namespace "prod", selected by policy
  - Default deny Port_Groups of "prod" contain web-2's LSP (zone-local)
  - Policy Port_Group contains web-2's LSP (zone-local)
  - Peer Address_Set = {10.244.0.5, 10.244.1.10} (cluster-wide)
```

### Cross-Zone Communication

NetworkPolicy ACLs match on the logical switch port of the selected pod, so each ACL is enforced in the zone that hosts that pod:

- **Egress ACLs** (`inport == @<policy-pg>`, direction `from-lport`, `apply-after-lb`) are enforced in the zone of the **source** pod.
- **Ingress ACLs** (`outport == @<policy-pg>`, direction `to-lport`) are enforced in the zone of the **destination** pod.

**Inter-Zone** (web-1 in Zone A → web-2 in Zone B, both selected by a policy with ingress and egress rules):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. Zone A evaluates the egress ACLs on web-1's LSP:
   ip4.dst == {$<peer-as>} && inport == @<policy-pg>  → allow-related
3. Packet forwarded via the transit switch to Zone B
4. Zone B evaluates the ingress ACLs on web-2's LSP:
   ip4.src == {$<peer-as>} && outport == @<policy-pg> → allow-related
5. Packet delivered to web-2
```

For intra-zone traffic both evaluations happen in the same zone. Because the peer address sets contain pod IPs from all zones, the match on the remote pod's IP works even though the remote pod has no logical switch port in the local zone.

### NBDB Operations

**Port_Group Operations**:
```go
// Create default deny Port_Groups (ports are added later, zone-local pods only).
// BuildPortGroup derives the hashed name and the external_ids from the DB IDs.
ingressPG := libovsdbutil.BuildPortGroup(ingressPGIDs, nil, ingressACLs)
egressPG := libovsdbutil.BuildPortGroup(egressPGIDs, nil, egressACLs)
ops, err = libovsdbops.CreateOrUpdatePortGroupsOps(bnc.nbClient, ops, ingressPG, egressPG)
```

**ACL Operations**:
```go
// Create/Update ACLs (attached to Port_Group)
ops, err = libovsdbops.CreateOrUpdateACLsOps(bnc.nbClient, ops, bnc.GetSamplingConfig(), acls...)
```

**Address_Set Operations**:
```go
// Ensure the peer Address_Set (cluster-wide IPs) through the shared AddressSetManager
asKey, ipv4as, ipv6as, err := bnc.addressSetManager.EnsureAddressSet(
    podSelector, peer.NamespaceSelector, nil, np.namespace, np.getKeyWithKind(), bnc.controllerName, bnc.GetNetInfo(), useNamespaceAddrSet(peer))
```

**Updates**: when a pod, namespace or node event affects a selector, `AddressSetManager.reconcileAddressSet` recomputes the full list of selected pod IPs and writes it with `SetAddresses`:
```go
// Inside AddressSetManager.reconcileAddressSet
err = psAddrSet.addressSet.SetAddresses(ips)
```

---

## Code-Level Details

### Data Structures

**networkPolicy Struct**:
```go
type networkPolicy struct {
    // Mutable state is protected by the corresponding bnc.networkPolicies key lock.
    name            string
    namespace       string
    ingressPolicies []*gressPolicy
    egressPolicies  []*gressPolicy
    isIngress       bool  // Policy type includes Ingress
    isEgress        bool  // Policy type includes Egress

    // localPodSelector mirrors the policy pod selector used by pod-driven membership reconciliation.
    localPodSelector labels.Selector

    // PodSelectorAddressSet keys of the peers (for cleanup)
    peerAddressSets []string

    // Local pods affected by this policy
    // map of portName(string): portUUID(string)
    localPods sync.Map

    portGroupName string

    // Prevent membership updates while failed policy cleanup is pending.
    deleted bool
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
    peerV4AddressSets *sync.Map  // keys are "$<address set hashed name>"
    peerV6AddressSets *sync.Map  // keys are "$<address set hashed name>"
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
func (bnc *BaseNetworkController) syncNetworkPolicies(_ context.Context, networkPolicies []interface{}) error {
    expectedPolicies := make(map[string]map[string]bool)
    for _, npInterface := range networkPolicies {
        policy, ok := npInterface.(*knet.NetworkPolicy)
        // ... (error on unexpected object)
        // expectedPolicies[policy.Namespace][policy.Name] = true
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

    err := bnc.networkPolicies.DoWithLock(npKey, func(npKey string) error {
        // 1. Cleanup old policy if it failed to be created
        // ...

        // 2. Build gress policies, ensure address sets for peers (setupGressPolicy)
        // ...

        // 3. Add policy to default deny port groups
        err = bnc.addPolicyToDefaultPortGroups(np, aclLogging)

        // 4. Build ACLs and create policy port group (without ports)
        // ...

        // 5. Publish the local pod selector index
        np.localPodSelector = sel
        bnc.addNetworkPolicyToNamespaceIndex(np)

        // 6. Sync existing local pods
        err = bnc.addLocalPodsToNetworkPolicy(np, objs...)
        return nil
    })
    return np, err
}
```

**addLocalPodsToNetworkPolicy** (Local Pod Add): called from `createNetworkPolicy` for the initial pod snapshot and from `reconcileNetworkPolicyPortGroups` on pod events, always with the policy key lock held. It resolves the pods' logical ports with `getNewLocalPolicyPorts`, adds them to the policy port group and, through `denyPGAddPorts`, to the default deny port groups in one transaction, and then records them in `np.localPods`. See [Step 6](#networkpolicy-reconciliation-logic) for the code.

**cleanupNetworkPolicy** (Deletion): marks the policy as deleted, removes it from the namespace index, deletes the policy port group, removes its ports from the default deny port groups (`denyPGDeletePorts`), unregisters it from the default deny port groups (`delPolicyFromDefaultPortGroups`), releases its peer address sets (`addressSetManager.DeleteAddressSet`) and finally removes it from `bnc.networkPolicies`. See [Policy Deletion Logic](#policy-deletion-logic) for the code.

### Update Filters

**NetworkPolicy Update Filter**:
```go
// go-controller/pkg/ovn/base_event_handler.go, areResourcesEqual (factory.PolicyType case):
// an update is skipped when the spec and the stateless annotation are unchanged
areEqual := apiequality.Semantic.DeepEqual(np1.Spec, np2.Spec) &&
    np1.Annotations[ovnStatelessNetPolAnnotationName] == np2.Annotations[ovnStatelessNetPolAnnotationName]
```

When they differ, the retry framework deletes the old policy and adds the new one (NetworkPolicy has no dedicated update function).

**Namespace Update Filter**:
```go
// Namespace updates trigger ACL logging update
// (go-controller/pkg/ovn/base_network_controller_namespace.go)
func (bnc *BaseNetworkController) updateNamespaceAclLogging(ns, aclAnnotation string, nsInfo *namespaceInfo) error {
    // Parse the k8s.ovn.org/acl-logging annotation into nsInfo.aclLogging
    // (malformed input disables logging and is logged as a warning)
    // ...

    // Update default deny ACLs and all policies in namespace
    if err := bnc.handleNetPolNamespaceUpdate(ns, nsInfo); err != nil {
        return err
    }
    return nil
}
```

The namespace update handler calls it only when the ACL logging annotation changed.

**Local Pod Update Filter**:
```go
// addLocalPodsToNetworkPolicy uses getNewLocalPolicyPorts which filters:
// - Unscheduled pods (pod.Spec.NodeName == "")
// - Pods on non-local nodes (!bnc.isPodScheduledOnLocalNode(pod))
// - Host-networked, overlay node or completed pods (!bnc.podExpectedInLogicalCache(pod))
// - Ports already in np.localPods (already processed)
```

**Peer Pod Update Filter**:
```go
// Peer pods are handled by the AddressSetManager (podNeedUpdate / getPodIPs), which skips:
// - Unscheduled pods (pod.Spec.NodeName == "")
// - Pods without IPs yet (no pod-networks annotation and no status.podIPs)
// - Completed pods (util.PodCompleted(pod)), treated as deleted
// and then updates the address set with the pod IPs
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
| `port` | `intstr.IntOrString` | No | Port number (1-65535). The API also accepts a port name, but this controller only uses the numeric value; named ports are not resolved. |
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
    k8s.ovn.org/acl-stateless: "true"  # Optional: stateless ACLs (needs --enable-stateless-netpol)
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
- **Admin Network Policy Controller**: Cluster-scoped policy (ANP ACLs in tier 1 are evaluated before NetworkPolicy, BANP ACLs in tier 3 after it)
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
- [OVN-Kubernetes Network Policy feature documentation](../../features/network-security-controls/network-policy.md)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Network Policy controller documentation (Phase 2, Week 7-8) |

---

**Next Controller**: Egress Firewall Controller (namespace egress filtering)

<!-- code-validated: d1130b92a 2026-12-02 -->
