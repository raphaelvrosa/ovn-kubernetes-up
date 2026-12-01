---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Egress Firewall Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **API Group**: `k8s.ovn.org/v1`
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

The **Egress Firewall Controller** implements egress traffic filtering for **entire namespaces**, allowing administrators to control which external destinations pods can reach.

**Key Capabilities**:
- Namespace-scoped egress filtering (applies to all pods in namespace)
- Three destination types: **CIDR**, **DNS name**, **Node selector**
- Allow/Deny rules with priority ordering (first match wins)
- DNS-based rules with automatic IP resolution
- Port/protocol filtering (TCP, UDP, SCTP)
- Cluster subnet exclusion (pod-network destinations are never matched)
- ACL logging via namespace annotations
- Singleton policy per namespace (named `default`)

**Relationship to Other Policy Types**:

Egress firewall ACLs are created with direction `to-lport` in the default ACL tier
(`types.DefaultACLTier`, tier 2), with priorities 10000 down to 2000. NetworkPolicy,
AdminNetworkPolicy and BaselineAdminNetworkPolicy *egress* rules are `from-lport` ACLs,
so they are evaluated in a different stage of the logical switch pipeline than the
egress firewall. The egress firewall therefore does not override, and is not overridden
by, those policies: a packet leaving a pod has to be allowed by both.

**Key Differences from NetworkPolicy**:
- **Scope**: Entire namespace (not pod-specific)
- **Direction**: Egress only (no ingress rules)
- **Destinations**: Supports DNS names and node selectors (NetworkPolicy doesn't)
- **Action**: Allow or Deny (no Pass action)
- **Singleton**: Only one EgressFirewall named `default` per namespace

### Deployment

**Pod**: `ovnkube-node` (DaemonSet)
**Container**: `ovnkube-controller` (shared with other zone controllers)
**Replicas**: 1 per node (zone-scoped)
**Started by**: the default network controller, only when `--enable-egress-firewall` is set
**Leader Election**: No (zone-local reconciliation)

A single `EFController` instance serves the cluster default network and all primary
user-defined networks of the zone.

### API Versions

| CRD | API Version | Group | Scope |
|-----|-------------|-------|-------|
| EgressFirewall | `v1` | `k8s.ovn.org` | Namespace |

### Source Code

**Primary Files**:
```
go-controller/pkg/ovn/controller/egressfirewall/
├── egressfirewall.go                  # Controller, reconciliation, ACL generation
├── egress_firewall_test.go            # Match generation and destination validation tests
└── egressfirewall_sync_test.go        # sync() tests against a fake NBDB

go-controller/pkg/crd/egressfirewall/v1/
└── types.go                           # CRD types

go-controller/pkg/ovn/dns_name_resolver/
├── dns_name_resolver.go               # DNSNameResolver interface
├── dns.go                             # EgressDNS: in-process DNS lookups
├── external_dns.go                    # ExternalEgressDNS: driven by DNSNameResolver objects
└── external_dns_tracker.go            # DNS name -> address set bookkeeping for ExternalEgressDNS

go-controller/pkg/util/
├── egressfirewall.go                  # DNS destination validation utilities
└── dns.go                             # DNS lookup and TTL tracking used by EgressDNS
```

---

## Architecture

### Component Diagram

```mermaid
graph TB
    subgraph "Kubernetes API Server"
        EF[EgressFirewall]
        NS[Namespace]
        NODE[Node]
        NAD[NetworkAttachmentDefinition]
    end

    subgraph "ovnkube-controller (per-node)"
        NSH[Default network controller<br/>namespace handler]
        NADCTRL[NAD controller<br/>network manager]
        subgraph "Egress Firewall Controller"
            EFC[EF Controller]
            NODEC[Node Controller]
            NADC[NAD Reconciler]
            CACHE[Namespace Cache<br/>pgName, hasNodeSelector, subnets,<br/>efResourceVersion, logHash]
            DNS[DNSNameResolver<br/>EgressDNS or ExternalEgressDNS]
        end
    end

    subgraph "OVN Northbound Database (Local)"
        NSPG[Namespace Port_Group]
        ACL[ACL<br/>per rule]
        AS[Address_Sets<br/>for DNS names]
    end

    EF -->|Watch| EFC
    NODE -->|Watch| NODEC
    NAD --> NADCTRL
    NADCTRL -->|Queue NAD key| NADC
    NS --> NSH
    NSH -->|ACL logging annotation changed<br/>→ Reconcile| EFC
    NADC -->|Primary network change<br/>→ Reconcile namespace/default| EFC

    EFC -->|Update| CACHE
    EFC -->|Add / Delete DNS name| DNS
    DNS -->|Create/Update| AS

    NODEC -->|Node label/IP change<br/>→ Reconcile EFs with node selectors| EFC

    EFC -->|Create/Update/Delete| ACL
    ACL -.->|Attached to| NSPG
    ACL -.->|References for DNS rules| AS
```

### Watches

The controller is built from two informer-backed controllers and one reconciler that
has no informer of its own:

| Resource | Trigger Event | Action Taken |
|----------|---------------|--------------|
| `EgressFirewall` | Add/Update/Delete | `sync`: create/update/delete egress firewall ACLs |
| `Node` | Add/Update/Delete | `updateEgressFirewallForNode`: requeue every cached EgressFirewall that has a node selector rule |
| `NetworkAttachmentDefinition` | Keys queued by the NAD controller (`RegisterNADReconciler`) | `syncNAD`: requeue `<namespace>/default`, unless the NAD is known to be a non-primary network |

The controller does not watch `Namespace` objects. It reads the namespace through a
lister, and the default network controller's namespace update handler calls
`EFController.Reconcile` for the namespace's EgressFirewalls when the
`k8s.ovn.org/acl-logging` annotation changes.

**Update Filters**:
- **EgressFirewall**: Only `spec` changes trigger reconciliation (not metadata or status changes)
- **Node**: Only label changes or `k8s.ovn.org/host-cidrs` annotation changes

### Manages

**OVN Northbound Database Objects**:

| NBDB Object | Purpose | Naming | Lifecycle |
|-------------|---------|--------|-----------|
| `ACL` | Egress filtering rules | `name` = `EF:<namespace>:<rule-index>` (truncated to 63 characters) | Created per EgressFirewall rule by this controller |
| `Address_Set` (for DNS rules) | IP addresses resolved from a DNS name | Hashed name (`a<number>`); one per DNS name and IP family, shared by all namespaces using that name | Created by the DNS name resolver, removed when no ACL references it |
| `Port_Group` (namespace) | Groups all LSPs in namespace | Hashed name (`a<number>`) derived from `<network>-network-controller:Namespace:<namespace>` | Not managed here: created by the namespace handling of the network controller, the EF controller only adds/removes ACL references |

ACL `external_ids`:

| Key | Value |
|-----|-------|
| `k8s.ovn.org/owner-controller` | `default-network-controller` (also for namespaces served by a UDN, for legacy reasons) |
| `k8s.ovn.org/owner-type` | `EgressFirewall` |
| `k8s.ovn.org/name` | namespace name |
| `rule-index` | index of the rule in `spec.egress` |
| `k8s.ovn.org/id` | `default-network-controller:EgressFirewall:<namespace>:<rule-index>` |

DNS address sets use owner type `EgressFirewallDNS`, `k8s.ovn.org/name` set to the DNS
name and an `ip-family` key.

**Kubernetes Status Updates**:
- `EgressFirewall.status.messages`: the controller server-side-applies one message per zone,
  `<zone>: EgressFirewall Rules applied` or `<zone>: EgressFirewall Rules not correctly applied: <error>`,
  using the zone name as field manager.
- `EgressFirewall.status.status`: not written by this controller. The cluster manager's
  status manager aggregates the per-zone messages into this field.

### Dependencies

**Upstream Dependencies**:
1. **Network controllers** (default and primary UDN): create the namespace Port_Groups that ACLs attach to
2. **Network manager**: resolves the active (primary) network of a namespace and feeds NAD events
3. **DNS name resolver** (`dnsnameresolver.DNSNameResolver`): owns the address sets for DNS-based rules
4. **Cluster Manager** (only with `--enable-dns-name-resolver`): its DNSNameResolver controller creates
   `DNSNameResolver` objects for the DNS names used in EgressFirewalls

**Downstream Dependencies**:
- None (terminal controller for egress filtering)

**External Dependencies**:
- **OVN Northbound Database**: Local zone NBDB for ACL/Address_Set operations
- **DNS Server**: the nameservers in `/etc/resolv.conf` of the ovnkube-controller container, when
  `--enable-dns-name-resolver` is not set

---

## Reconciliation Logic

### Main Reconciliation Algorithm

The controller uses a **singleton pattern**: only one EgressFirewall named `default` can exist per namespace.
The work queue key is `<namespace>/<name>` and all work is serialized per namespace through the cache lock.

```mermaid
stateDiagram-v2
    [*] --> EFSync: EgressFirewall / NAD / node / namespace-logging trigger

    EFSync --> LoadFromLister: Get EgressFirewall
    LoadFromLister --> GetActiveNetwork: EF exists
    LoadFromLister --> CompareCache: EF not found (desired entry = nil)

    GetActiveNetwork --> BuildEntry: Active network resolved
    GetActiveNetwork --> CompareCache: No active network (desired entry = nil, no status update)
    GetActiveNetwork --> CompareCache: Error (desired entry = nil, error reported in status)

    BuildEntry --> CompareCache: pgName, subnets, resourceVersion, logHash

    CompareCache --> Done: Entries equal and no node selector rules
    CompareCache --> Delete: Desired entry is nil
    CompareCache --> BuildRules: Otherwise

    BuildRules --> ResolveDestinations: For each rule (validate, max rule count)
    ResolveDestinations --> BuildACL: CIDR + cluster subnet intersection
    ResolveDestinations --> BuildACL: DNS name → address set from DNSNameResolver.Add()
    ResolveDestinations --> BuildACL: Node selector → host addresses of matching nodes

    BuildACL --> TransactNBDB: priority = 10000 - rule index, ACL added to namespace Port_Group
    TransactNBDB --> UpdateCache: Store new cache entry
    UpdateCache --> DeleteStaleACLs: Remove ACLs for rules no longer in spec
    DeleteStaleACLs --> DetachOldPG: Port group changed → remove ACLs from previous Port_Group
    DetachOldPG --> DeleteStaleAddrSets: Remove DNS address sets no ACL references
    DeleteStaleAddrSets --> Done

    Delete --> DeleteACLs: Remove namespace's EF ACLs from cached Port_Group
    DeleteACLs --> DeleteCache: Remove cache entry
    DeleteCache --> DeleteDNS: DNSNameResolver.Delete(namespace)
    DeleteDNS --> Done: Decrement metrics

    Done --> [*]: Deferred status update (if EF exists)
```

### EgressFirewall Reconciliation Logic

**Entry Point**: `sync(key string)`, the reconcile function of the EgressFirewall controller

```go
// Abbreviated reconciliation flow
func (oc *EFController) sync(key string) (updateErr error) {
    namespace, efName, err := cache.SplitMetaNamespaceKey(key)
    // ...
    oc.cache.LockKey(namespace)
    defer oc.cache.UnlockKey(namespace)

    existingEntry, _ := oc.cache.Load(namespace)
    var newEntry *cacheEntry

    ef, err := oc.efLister.EgressFirewalls(namespace).Get(efName)
    if err != nil {
        // NotFound leaves newEntry nil; any other error is returned
    } else {
        // deferred: oc.setEgressFirewallStatus(ef, updateErr), unless skipStatusUpdate

        activeNetwork, netErr := oc.networkManager.GetActiveNetworkForNamespace(namespace)
        switch {
        case netErr != nil && !util.IsInvalidPrimaryNetworkError(netErr):
            updateErr = netErr
        case activeNetwork == nil:
            // nothing to program; clean up stale state without retrying or status update
            skipStatusUpdate = true
        default:
            aclLoggingLevels, logErr := oc.getNamespaceACLLogging(namespace)
            // ...
            ownerController := activeNetwork.GetNetworkName() + "-network-controller"
            newEntry = &cacheEntry{
                pgName:            libovsdbutil.GetPortGroupName(getNamespacePortGroupDbIDs(namespace, ownerController)),
                subnets:           subnetsForNetInfo(activeNetwork),
                efResourceVersion: ef.ResourceVersion,
                logHash:           aclLogHash(aclLoggingLevels),
            }
        }
    }

    // If nothing relevant changed since last apply, skip update.
    if existingEntry != nil && existingEntry.hasNodeSelector {
        // Node selector rules depend on node state; always recalculate.
    } else if entriesEqual(existingEntry, newEntry) {
        return updateErr
    }

    // Delete existing state if there is no desired state.
    if newEntry == nil {
        // remove the namespace's EF ACLs from existingEntry.pgName,
        // oc.cache.Delete(namespace), oc.dnsNameResolver.Delete(namespace), update metrics
        return updateErr
    }

    // Apply desired state.
    if err := oc.addEgressFirewall(ef, newEntry); err != nil {
        updateErr = err
        return updateErr
    }
    oc.cache.Store(namespace, newEntry)

    // remove stale ACLs from newEntry.pgName
    // if the port group changed, remove the ACLs from existingEntry.pgName
    // oc.dnsNameResolver.DeleteStaleAddrSets(oc.nbClient)
    return
}
```

**Step 1: Validate and Parse Rules**

```go
func (oc *EFController) buildEgressFirewallConstruct(egressFirewall *egressfirewallapi.EgressFirewall, entry *cacheEntry) (*egressFirewall, error) {
    ef := cloneEgressFirewall(egressFirewall)
    var errorList []error
    for i, egressFirewallRule := range egressFirewall.Spec.Egress {
        // EgressFirewallStartPriority (10000) - MinimumReservedEgressFirewallPriority (2000) = 8000
        if i > types.EgressFirewallStartPriority-types.MinimumReservedEgressFirewallPriority {
            errorList = append(errorList, fmt.Errorf("egressFirewall for namespace %s has too many rules, max allowed number is %v",
                egressFirewall.Namespace, types.EgressFirewallStartPriority-types.MinimumReservedEgressFirewallPriority))
            break
        }
        efr, err := oc.newEgressFirewallRule(egressFirewall.Namespace, egressFirewallRule, i, entry)
        if err != nil {
            errorList = append(errorList, /* wrapped err */)
            continue
        }
        ef.egressRules = append(ef.egressRules, efr)
    }
    if len(errorList) > 0 {
        return nil, utilerrors.Join(errorList...)
    }
    return ef, nil
}
```

Any invalid rule fails the whole EgressFirewall: no ACL is written and the error is
reported in the zone's status message.

**Step 2: Resolve Destinations**

Egress Firewall supports three destination types:

**A. CIDR Destination**:
```go
func (oc *EFController) validateAndGetEgressFirewallDestination(namespace string,
    egressFirewallDestination egressfirewallapi.EgressFirewallDestination, entry *cacheEntry) (
    cidrSelector string,
    dnsName string,
    clusterSubnetIntersection []*net.IPNet,
    nodeSelector *metav1.LabelSelector,
    err error) {
    if egressFirewallDestination.DNSName != "" {
        // util.ValidateAndGetEgressFirewallDNSDestination(...)
    } else if len(egressFirewallDestination.CIDRSelector) > 0 {
        _, ipNet, err := net.ParseCIDR(egressFirewallDestination.CIDRSelector)
        // ...
        cidrSelector = egressFirewallDestination.CIDRSelector
        // entry.subnets holds the subnets of the namespace's active network
        for _, clusterSubnet := range entry.subnets {
            if clusterSubnet.Contains(ipNet.IP) || ipNet.Contains(clusterSubnet.IP) {
                clusterSubnetIntersection = append(clusterSubnetIntersection, clusterSubnet)
            }
        }
    } else {
        // validate and return the node selector
    }
    return
}
```

**Why Cluster Subnet Intersection?**
- If EgressFirewall rule targets `10.0.0.0/8` and cluster subnet is `10.244.0.0/16`, they intersect
- Traffic to the pod network must not be affected (EgressFirewall only filters traffic leaving the pod network)
- ACL match will exclude cluster subnets: `ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16`

**B. DNS Name Destination** (inside `addEgressFirewallRules`):
```go
} else if len(rule.to.dnsName) > 0 {
    hasDNS = true
    dnsName := rule.to.dnsName
    if config.OVNKubernetesFeature.EnableDNSNameResolver {
        // Convert the DNS name to lower case fully qualified domain name.
        dnsName = util.LowerCaseFQDN(rule.to.dnsName)
    }
    dnsNameAddressSets, err := oc.dnsNameResolver.Add(ef.namespace, dnsName)
    if err != nil {
        return fmt.Errorf("error with DNSNameResolver - %v", err)
    }
    dnsNameIPv4ASHashName, dnsNameIPv6ASHashName := dnsNameAddressSets.GetASHashNames()
    if dnsNameIPv4ASHashName != "" {
        matchTargets = append(matchTargets, matchTarget{matchKindV4AddressSet, dnsNameIPv4ASHashName, rule.to.clusterSubnetIntersection})
    }
    if dnsNameIPv6ASHashName != "" {
        matchTargets = append(matchTargets, matchTarget{matchKindV6AddressSet, dnsNameIPv6ASHashName, rule.to.clusterSubnetIntersection})
    }
}
```

**DNS Resolution Flow**:
1. EgressFirewall rule specifies `dnsName: "www.example.com"`
2. Controller calls `dnsNameResolver.Add(namespace, dnsName)` and gets back the address set for that name
3. The resolver implementation keeps the address set up to date (see [DNS Name Resolution](#dns-name-resolution))
4. The ACL matches on the hashed address set names, e.g. `ip4.dst == $a10481622940199974102`

**C. Node Selector Destination**:
```go
func (oc *EFController) newEgressFirewallRule(namespace string, rawEgressFirewallRule egressfirewallapi.EgressFirewallRule,
    id int, entry *cacheEntry) (*egressFirewallRule, error) {
    // ...
    if efr.to.nodeSelector != nil {
        if entry != nil {
            entry.hasNodeSelector = true // node events must requeue this EgressFirewall
        }
        efr.to.nodeAddrs = map[string][]string{}
        selector, err := metav1.LabelSelectorAsSelector(rawEgressFirewallRule.To.NodeSelector)
        // ...
        nodes, err := oc.nodeLister.List(selector)
        // ...
        for _, node := range nodes {
            hostAddresses, err := util.GetNodeHostAddrs(node)
            // ...
            efr.to.nodeAddrs[node.Name] = hostAddresses
            // e.g., {"worker-1": ["192.168.1.10", "fd00::10"], "worker-2": ["192.168.1.11"]}
        }
    }
    efr.ports = rawEgressFirewallRule.Ports
    return efr, nil
}
```

**Node Selector Use Case**:
```yaml
# Allow egress to worker nodes (e.g., for host-based services)
- type: Allow
  to:
    nodeSelector:
      matchLabels:
        node-role.kubernetes.io/worker: ""
```

**Step 3: Build ACL Matches**

```go
func generateMatch(pgName string, destinations []matchTarget, dstPorts []egressfirewallapi.EgressFirewallPort) string {
    var dst string
    src := "inport == @" + pgName

    for _, entry := range destinations {
        // ...
        ipDst, err := entry.toExpr()
        // ...
        if dst == "" {
            dst = ipDst
        } else {
            dst = strings.Join([]string{dst, ipDst}, " || ")
        }
    }
    match := fmt.Sprintf("(%s) && %s", dst, src)
    if len(dstPorts) > 0 {
        match = fmt.Sprintf("%s && %s", match, egressGetL4Match(dstPorts))
    }
    return match
}
```

`matchTarget.toExpr()` renders one destination: `ip4.dst == <cidr>` / `ip6.dst == <cidr>`
(followed by `&& ip4.dst != <subnet>` for every intersecting cluster subnet of the same
family) or `ip4.dst == $<address set>` / `ip6.dst == $<address set>`. No cluster subnet
exclusion is added for address sets; the DNS resolver keeps cluster subnet IPs out of
them instead. `egressGetL4Match` groups the ports per protocol; a port value of `0`
matches the whole protocol.

**Example ACL Matches** (`a4743249366342378346` stands for the hashed namespace port group name):
```
// CIDR rule: Deny to 192.0.2.0/24, cluster subnet is 10.244.0.0/16
(ip4.dst == 192.0.2.0/24) && inport == @a4743249366342378346

// CIDR rule with cluster subnet intersection: Deny to 10.0.0.0/8
(ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16) && inport == @a4743249366342378346

// DNS rule: Allow to www.example.com (resolved IPs in a hashed address set)
(ip4.dst == $a10481622940199974102) && inport == @a4743249366342378346

// Node selector rule: Allow to worker nodes
(ip4.dst == 192.168.1.10 || ip4.dst == 192.168.1.11 || ip6.dst == fd00::10) && inport == @a4743249366342378346

// Port filtering: Allow TCP/443 to 0.0.0.0/0
(ip4.dst == 0.0.0.0/0 && ip4.dst != 10.244.0.0/16) && inport == @a4743249366342378346 && ((tcp && ( tcp.dst == 443 )))
```

**Step 4: Create ACLs**

```go
func (oc *EFController) addEgressFirewallRules(ef *egressFirewall, pgName string,
    aclLogging *libovsdbutil.ACLLoggingLevels, ruleIDs ...int) error {
    var ops []ovsdb.Operation
    var err error
    var hasDNS bool
    for _, rule := range ef.egressRules {
        // ...
        var action string
        var matchTargets []matchTarget
        if rule.access == egressfirewallapi.EgressFirewallRuleAllow {
            action = nbdb.ACLActionAllow
        } else {
            action = nbdb.ACLActionDrop
        }
        // build matchTargets from node addresses, the CIDR selector or the DNS address sets

        if len(matchTargets) == 0 {
            // e.g. a node selector that matches no node: make sure no ACL exists for the rule
            if err := oc.deleteEgressFirewallRule(ef.namespace, pgName, rule.id); err != nil {
                return err
            }
            continue
        }

        match := generateMatch(pgName, matchTargets, rule.ports)
        aclIDs := oc.GetEgressFirewallACLDbIDs(ef.namespace, rule.id)
        // Rule 0: priority 10000, rule 1: priority 9999, ...
        priority := types.EgressFirewallStartPriority - rule.id
        egressFirewallACL := libovsdbutil.BuildACLWithDefaultTier(
            aclIDs,
            priority,
            match,
            action,
            aclLogging,
            // since egressFirewall has direction to-lport, set type to ingress
            libovsdbutil.LportIngress,
        )

        ops, err = oc.createEgressFirewallACLOps(ops, egressFirewallACL, pgName)
        if err != nil {
            return err
        }
    }

    if !hasDNS {
        if err := oc.dnsNameResolver.Delete(ef.namespace); err != nil {
            return err
        }
    }

    _, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)
    // ...
    return nil
}
```

`createEgressFirewallACLOps` appends `CreateOrUpdateACLsOps` and `AddACLsToPortGroupOps`
for the ACL, so all rules of one EgressFirewall are written in a single transaction.
The action is `allow` (not `allow-related`) or `drop`.

**Step 5: Delete Stale ACLs**

When rules are removed from the EgressFirewall spec:

```go
// remove stale ACLs
p := libovsdbops.GetPredicate[*nbdb.ACL](oc.GetEgressFirewallACLDbIDsNoRule(namespace),
    func(acl *nbdb.ACL) bool {
        ruleIdxStr := acl.ExternalIDs[libovsdbops.RuleIndex.String()]
        if len(ruleIdxStr) == 0 {
            return true // invalid ACL without a rule index, remove it
        }
        ruleIdx, err := strconv.Atoi(ruleIdxStr)
        if err != nil {
            return true // invalid ACL with bad index, remove it
        }
        if ruleIdx > len(ef.Spec.Egress) {
            return true // all ACLs have been updated with indices respective to current EF. Higher indices are stale.
        }
        return false
    })
invalidACLs, findErr := libovsdbops.FindACLsWithPredicate(oc.nbClient, p)
// ...
removalErr := libovsdbops.DeleteACLsFromPortGroups(oc.nbClient, []string{newEntry.pgName}, invalidACLs...)
```

Note that the comparison is `ruleIdx > len(ef.Spec.Egress)`, so an ACL whose index equals
the new rule count is not selected by this predicate.

At startup, `initialSync` removes the ACLs of EgressFirewalls that no longer exist from
their port groups (in batches), seeds the cache with the port group of each existing
EgressFirewall's ACLs, and calls `dnsNameResolver.DeleteStaleAddrSets`.

### Node Event Handling

When a node is added or deleted, or its labels or host CIDRs change:

```go
func (oc *EFController) updateEgressFirewallForNode(nodeName string) error {
    efNamespaces := oc.cache.GetKeys()
    for _, namespace := range efNamespaces {
        if err := oc.cache.DoWithLock(namespace, func(key string) error {
            if entry, ok := oc.cache.Load(key); ok && entry.hasNodeSelector {
                ef, err := oc.efLister.EgressFirewalls(namespace).Get(egressFirewallName)
                // ... NotFound is ignored
                efKey, err := cache.MetaNamespaceKeyFunc(ef)
                // ...
                oc.controller.Reconcile(efKey)
            }
            return nil
        }); err != nil {
            return err
        }
    }
    return nil
}
```

**Why Node Watch?**
- EgressFirewall rule with node selector targets specific nodes
- If node labels change, nodes may enter/leave the selection
- If node host CIDRs change, ACL matches need updating
- Controller re-evaluates all EgressFirewalls with `hasNodeSelector=true`

### Priority Ordering

EgressFirewall rules are evaluated in order (first match wins):

| Rule Index | Priority | Example |
|------------|----------|---------|
| 0 (first rule) | 10000 | Allow to 10.0.0.0/8 |
| 1 | 9999 | Deny to 10.1.0.0/16 |
| 2 | 9998 | Allow to www.example.com |
| ... | ... | ... |
| 8000 (last accepted index) | 2000 | Deny to 0.0.0.0/0 |

**Maximum Rules**: the controller rejects an EgressFirewall once a rule index exceeds
`EgressFirewallStartPriority - MinimumReservedEgressFirewallPriority` (10000 - 2000 = 8000).

**Why This Matters**:
- EgressFirewall provides namespace-wide default egress policy
- First matching EgressFirewall rule wins (no rule aggregation)
- If no rule matches, the traffic is allowed
- The priorities only order egress firewall rules among themselves; see
  [Relationship to Other Policy Types](#purpose) for how they relate to NetworkPolicy and ANP

---

## Detailed Components

### Cluster Subnet Exclusion

**Problem**: EgressFirewall should only filter traffic leaving the pod network, not traffic to other pods.

**Solution**: Automatically exclude the subnets of the namespace's active network from CIDR-based rules.
For a namespace on the default network these are the cluster subnets; for a namespace with a
primary user-defined network they are that network's subnets.

**Example**:
```yaml
# Cluster subnet: 10.244.0.0/16
# EgressFirewall rule:
- type: Deny
  to:
    cidrSelector: 10.0.0.0/8
```

**Generated ACL Match**:
```
(ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16) && inport == @a4743249366342378346
```

**Without exclusion**: Traffic to cluster pods (10.244.x.x) would be denied, breaking internal communication.

**Implementation**: the intersection is computed in `validateAndGetEgressFirewallDestination`
(see Step 2) and rendered by `matchTarget.toExpr()`:

```go
case matchKindV4CIDR:
    match = fmt.Sprintf("ip4.dst == %s", m.value)
    if m.clusterSubnetIntersection != nil {
        match = fmt.Sprintf("%s && %s", match, getV4ClusterSubnetsExclusion(m.clusterSubnetIntersection))
    }
```

**Edge Cases**:
- Rule with `cidrSelector: 10.244.0.0/16` (exact cluster subnet) → Fully excluded, rule becomes no-op
- Rule with `cidrSelector: 10.244.1.0/24` (subset of cluster subnet) → Fully excluded
- Rule with `cidrSelector: 10.240.0.0/12` (superset of cluster subnet) → Partial exclusion
- Only pod subnets are excluded. Node IPs are not, so a `Deny` to `0.0.0.0/0` also drops traffic
  to node addresses unless an earlier `Allow` rule (for example with a `nodeSelector`) matches it
- When the subnets of the active network change, the cache entry differs and the ACLs are regenerated

### DNS Name Resolution

**Feature**: Allow/Deny traffic to external services by DNS name instead of IP.

**Use Cases**:
- Allow egress to `api.github.com` (without knowing GitHub's IP ranges)
- Allow egress to `*.example.com` (wildcard DNS, only with `--enable-dns-name-resolver`)
- Deny egress to `malicious-site.com`

**Architecture**:

The controller only talks to the `DNSNameResolver` interface (`Add`, `Delete`, `Run`,
`Shutdown`, `DeleteStaleAddrSets`). The default network controller picks one of two
implementations at startup:

```
--enable-dns-name-resolver not set: EgressDNS (dns.go)
    Add(namespace, dnsName) creates the address set and starts tracking the name
        ↓
    ovnkube-controller queries the nameservers from /etc/resolv.conf itself
        ↓
    Run() re-resolves the name whose TTL expires next; the wait between
    lookups is capped at 30 minutes (egressFirewallDNSDefaultDuration)
        ↓
    Address set is overwritten with the resolved IPs, minus IPs inside
    config.Default.ClusterSubnets

--enable-dns-name-resolver set: ExternalEgressDNS (external_dns.go)
    Cluster manager creates a DNSNameResolver object per DNS name
        ↓
    An external DNS component fills in the object's status with resolved addresses
        ↓
    ExternalEgressDNS watches DNSNameResolver objects ("dns-controller")
    and updates the address set from their status
```

In both cases the EgressFirewall ACL references the address set by its hashed name:
`ip4.dst == $<v4 address set>` and/or `ip6.dst == $<v6 address set>`.

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: prod
spec:
  egress:
  - type: Allow
    to:
      dnsName: api.github.com
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Resolved Address_Set**:
```
$ ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewallDNS' 'external_ids:"k8s.ovn.org/name"="api.github.com"'
name        : a10481622940199974102
addresses   : ["140.82.121.5", "140.82.121.6"]
```

**ACL**:
```
match:    (ip4.dst == $a10481622940199974102) && inport == @a4743249366342378346
action:   allow
priority: 10000
```

**DNS Resolution Frequency** (`EgressDNS`): per name, driven by the TTL of the DNS answer. A TTL
of zero or an unparsable TTL falls back to 5 seconds; after a failed lookup the previous TTL is
doubled up to 2 minutes (`pkg/util/dns.go`). There is no fixed global refresh interval other than
the 30 minute upper bound on the timer.

**Wildcard Support**: wildcard names (`*.example.com`) are rejected by
`ValidateAndGetEgressFirewallDNSDestination` unless `--enable-dns-name-resolver` is set.

**Shared Address Sets**: the address set is keyed by DNS name, not by namespace. Two namespaces
using the same name share it; `dnsNameResolver.Delete(namespace)` only drops that namespace's use.

**Stale Address Set Cleanup**: after every successful apply and during the initial sync, the
controller calls `dnsNameResolver.DeleteStaleAddrSets()` to remove `EgressFirewallDNS` address
sets that no ACL references.

### ACL Direction Confusion

**Important**: Egress Firewall ACLs have `direction: to-lport`, even though they filter traffic
*leaving* pods.

**Why?**
- The ACL identifies the source pods with `inport == @<namespace port group>` rather than by ACL direction
- `to-lport` ACLs run in the egress pipeline of the logical switch, i.e. after load balancing
  has rewritten a service VIP to a backend address, so the rule sees the real destination
- NetworkPolicy egress rules use `from-lport` ACLs instead, which is why the two do not share a priority space

**ACL Pipeline**:
```go
egressFirewallACL := libovsdbutil.BuildACLWithDefaultTier(
    aclIDs,
    priority,
    match,
    action,
    aclLogging,
    // since egressFirewall has direction to-lport, set type to ingress
    libovsdbutil.LportIngress,
)
```

**Verification**:
```bash
ovn-nbctl --columns=name,direction,priority,action,match find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall'
# Expected: direction : to-lport
```

### ACL Logging

ACL logging is configured per-namespace via annotation (same as NetworkPolicy):

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: prod
  annotations:
    k8s.ovn.org/acl-logging: '{"deny":"alert", "allow":"info"}'
```

**Log Levels**: `alert`, `warning`, `notice`, `info`, `debug`

**Application**:
- `getNamespaceACLLogging` reads the namespace annotation through the namespace lister;
  `parseACLLogging` disables logging for missing, unparsable or invalid values
- `BuildACL` sets the ACL `log` and `severity` columns from the rule action and uses the
  `acl-logging` meter
- Allow rules → `aclLogging.Allow` severity
- Deny rules → `aclLogging.Deny` severity
- A change of the annotation changes `logHash` in the cache entry, so the next reconcile
  (triggered by the namespace handler) rewrites the ACLs

The log lines themselves are written by `ovn-controller` on the node.

### Cache Optimization

The controller caches EgressFirewall state per namespace to avoid redundant reconciliation:

```go
type cacheEntry struct {
    pgName            string
    hasNodeSelector   bool
    subnets           []*net.IPNet
    efResourceVersion string
    logHash           string
}

// If nothing relevant changed since last apply, skip update.
if existingEntry != nil && existingEntry.hasNodeSelector {
    // Node selector rules depend on node state; always recalculate.
} else if entriesEqual(existingEntry, newEntry) {
    return updateErr
}
```

**Cache Invalidation Triggers**:
- EgressFirewall changed (`efResourceVersion` differs)
- Namespace switched networks (`pgName` differs)
- Subnets of the active network changed (`subnets` differs)
- ACL logging annotation changed (`logHash` differs, `"<allow>|<deny>"`)
- Any reconcile while the cached entry has `hasNodeSelector=true`

**Why `hasNodeSelector` Bypass?**
- Node events don't change EgressFirewall resourceVersion
- Cache comparison would skip reconciliation
- Controller must always reconcile when node selector rules exist

---

## Configuration

### Controller Configuration

**Initialization** (in `go-controller/pkg/ovn/default_network_controller.go`, when
`config.OVNKubernetesFeature.EnableEgressFirewall` is true):
```go
if config.OVNKubernetesFeature.EnableDNSNameResolver {
    oc.dnsNameResolver, err = dnsnameresolver.NewExternalEgressDNS(oc.addressSetFactory, oc.controllerName, true,
        oc.watchFactory.DNSNameResolverInformer().Informer(), oc.watchFactory.EgressFirewallInformer().Lister())
} else {
    oc.dnsNameResolver, err = dnsnameresolver.NewEgressDNS(oc.addressSetFactory, oc.controllerName, oc.stopChan, egressFirewallDNSDefaultDuration)
}
// ...
err = oc.dnsNameResolver.Run()
// ...
oc.efController, err = efcontroller.NewEFController("egress-firewall-controller", oc.nodeName, oc.kube, oc.nbClient,
    oc.watchFactory.NamespaceInformer().Lister(), oc.watchFactory.NodeCoreInformer(), oc.watchFactory.EgressFirewallInformer(),
    oc.networkManager, oc.dnsNameResolver, oc.observManager)
// ...
err = oc.efController.Start()
```

The second argument is used as the controller's zone: it prefixes the status message and
is the field manager of the status apply.

**Worker Threads**: 1 worker per queue (`egress-firewall-controller`,
`egress-firewall-controller-node`, `egress-firewall-controller-NAD`). The EgressFirewall
and NAD queues retry indefinitely.

### CLI Flags & Environment Variables

**Feature Flags** (`go-controller/pkg/config/config.go`, `[ovnkubernetesfeature]` section):
- `--enable-egress-firewall` (`enable-egress-firewall`): start the controller
- `--enable-dns-name-resolver` (`enable-dns-name-resolver`): use `DNSNameResolver` objects instead of
  in-process DNS lookups, and allow wildcard DNS names

**Related**:
- `--acl-logging-rate-limit` (default 20): rate limit of the `acl-logging` meter used by logged ACLs

### Admission Control

**CRD schema validation** (`go-controller/pkg/crd/egressfirewall/v1/types.go`):
- `metadata.name` must be `default` (the generated CRD pins it with the pattern `^default$`)
- `type` must be `Allow` or `Deny`
- `to` must have exactly one property (`cidrSelector`, `dnsName` or `nodeSelector`)
- `dnsName` must match `^(\*\.)?([A-Za-z0-9-]+\.)*[A-Za-z0-9-]+\.?$`
- `ports[].protocol` must be `TCP`, `UDP` or `SCTP`; `ports[].port` must be 1-65535

**Controller-side validation**:
- `cidrSelector` must parse as a CIDR
- `nodeSelector` must be a valid label selector
- DNS names:

```go
func ValidateAndGetEgressFirewallDNSDestination(egressFirewallDestination egressfirewallv1.EgressFirewallDestination) (
    dnsName string,
    err error) {
    if egressFirewallDestination.DNSName != "" {
        // Validate that DNS name is not wildcard when DNSNameResolver is not enabled.
        if !config.OVNKubernetesFeature.EnableDNSNameResolver && IsWildcard(egressFirewallDestination.DNSName) {
            return "", fmt.Errorf("wildcard dns name is not supported as rule destination, %s", egressFirewallDestination.DNSName)
        }
        // Validate that DNS name if DNSNameResolver is enabled.
        if config.OVNKubernetesFeature.EnableDNSNameResolver {
            exp := regexp.MustCompile(dnsRegex)
            if !exp.MatchString(egressFirewallDestination.DNSName) {
                return "", fmt.Errorf("invalid dns name used as rule destination, %s", egressFirewallDestination.DNSName)
            }
        }
        dnsName = egressFirewallDestination.DNSName
    }

    return
}
```

A trailing dot is not required. With the DNS name resolver enabled the controller
normalizes the name with `util.LowerCaseFQDN` before looking up its address set.

---

## Testing

### Unit Tests

**Locations**:
- `go-controller/pkg/ovn/controller/egressfirewall/egress_firewall_test.go`: match generation
  (`generateMatch`, L4 matches) and `TestValidateAndGetEgressFirewallDestination`
- `go-controller/pkg/ovn/controller/egressfirewall/egressfirewall_sync_test.go`: `sync` behaviour
  when the primary network's subnets change or stay the same
- `go-controller/pkg/ovn/egressfirewall_test.go`: Ginkgo suite "OVN EgressFirewall Operations"
  that runs the controller inside the default network controller against a fake NBDB
- `go-controller/pkg/ovn/dns_name_resolver/dns_test.go`, `external_dns_test.go`: DNS resolvers

**Test Coverage** (`pkg/ovn/egressfirewall_test.go`):
- Startup reconciliation of stale ACLs and DNS address sets
- CIDR rules for IPv4/IPv6, port matches, subnet exclusion
- Create, update, delete and retry paths, including namespaces on a primary UDN
- Node selector rules on node update and delete
- ACL logging updates
- Both DNS resolution methods, DNS name types and IP families

**Run Unit Tests**:
```bash
cd go-controller
go test ./pkg/ovn/controller/egressfirewall/...
PKGS=./pkg/ovn hack/test-go.sh focus "OVN EgressFirewall Operations"
```

### E2E Tests

**E2E Test File**: `test/e2e/egress_firewall.go` (label `feature.EgressFirewall`)

**Test Scenarios**:
- Policy functionality for an allowed IP
- Allowed CIDR and port
- Inbound connections are still allowed
- Internal (pod network) connections are not affected
- Cluster nodes selected with a node selector

**Run E2E Tests** (from `test/`, against a KinD cluster created with `contrib/kind.sh`):
```bash
make control-plane WHAT="e2e egress firewall policy validation"
```

### Manual Testing

**Create Test EgressFirewall**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: prod
spec:
  egress:
  # Allow egress to internal services
  - type: Allow
    to:
      cidrSelector: 10.0.0.0/8
  # Allow egress to specific external API
  - type: Allow
    to:
      dnsName: api.github.com
    ports:
    - protocol: TCP
      port: 443
  # Deny all other egress
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

The `ovn-nbctl` commands below run against the zone's local NBDB, for example with
`kubectl exec -n ovn-kubernetes <ovnkube-node pod> -c nb-ovsdb -- ovn-nbctl ...`.

**Verify ACLs**:
```bash
# List ACLs for namespace
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=prod'

# Example output (abbreviated):
# action              : allow
# direction           : to-lport
# match               : "(ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16) && inport == @a4743249366342378346"
# name                : "EF:prod:0"
# priority            : 10000
# tier                : 2
# external_ids        : {"k8s.ovn.org/id"="default-network-controller:EgressFirewall:prod:0", "k8s.ovn.org/name"=prod, "k8s.ovn.org/owner-controller"=default-network-controller, "k8s.ovn.org/owner-type"=EgressFirewall, rule-index="0"}

# Check namespace Port_Group (its name is a hash, look it up by external_ids)
ovn-nbctl --columns=name,acls find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=Namespace' 'external_ids:"k8s.ovn.org/name"=prod'
# Expected: acls contains the UUIDs of the egress firewall ACLs
```

**Verify Address Sets** (for DNS rules):
```bash
ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewallDNS'
# Expected: one address set per DNS name and IP family, k8s.ovn.org/name holds the DNS name
```

**Check Status**:
```bash
kubectl get egressfirewall -n prod default -o yaml

# Expected status:
# status:
#   messages:
#   - '<zone>: EgressFirewall Rules applied'     (one entry per zone)
#   status: EgressFirewall Rules applied
```

**Test Traffic**:
```bash
# From pod in "prod" namespace

# Should succeed (rule 0: allow to 10.0.0.0/8)
kubectl exec -n prod test-pod -- curl 10.1.1.1

# Should succeed (rule 1: allow to api.github.com)
kubectl exec -n prod test-pod -- curl https://api.github.com

# Should fail (rule 2: deny to 0.0.0.0/0)
kubectl exec -n prod test-pod -- curl https://www.google.com
```

---

## Troubleshooting

### Scenario 1: EgressFirewall Not Applied (Traffic Still Allowed)

**Symptoms**:
- Created EgressFirewall with Deny rules
- Pods can still reach denied destinations
- No ACLs created in NBDB

**Diagnosis**:
```bash
# 1. Check EgressFirewall exists and is named "default"
kubectl get egressfirewall -n prod

# 2. Check status
kubectl get egressfirewall -n prod default -o jsonpath='{.status}'
# Expected: status "EgressFirewall Rules applied" and one "<zone>: EgressFirewall Rules applied" message per zone
# On error: "<zone>: EgressFirewall Rules not correctly applied: <error>"

# 3. Check namespace Port_Group exists
ovn-nbctl find Port_Group 'external_ids:"k8s.ovn.org/owner-type"=Namespace' 'external_ids:"k8s.ovn.org/name"=prod'
# Expected: a Port_Group with a hashed name (a<number>) and the pods' ports

# 4. Check ACLs for EgressFirewall
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=prod'
# Expected: ACLs with priorities 10000, 9999, etc., whose UUIDs are listed in the Port_Group's acls column

# 5. Check controller logs
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep -i "egress.*firewall"
```

**Common Causes**:
1. **Feature not enabled**: `--enable-egress-firewall` is not set, so the controller is not started
2. **Invalid rule**: one rule failing validation (bad CIDR, wildcard DNS name without the DNS name
   resolver, too many rules) prevents all ACLs from being written; the error is in `status.messages`
3. **No active network for the namespace**: for example a primary UDN whose NAD is not there yet.
   The controller removes existing state and waits for the NAD reconciler to requeue the EgressFirewall
4. **ACL creation failed**: Check controller logs for NBDB transaction errors (`failed configure egress firewall`)
5. **Destination not covered**: pod subnets are always excluded; a node selector that matches no node produces no ACL

**Resolution**:
```bash
# Fix the reported rule, then re-apply
kubectl apply -f - <<EOF
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: prod
spec:
  egress:
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
EOF

# For a namespace with a primary UDN, check that its NetworkAttachmentDefinition exists
kubectl get net-attach-def -n prod
```

**Prevention**:
- Always name EgressFirewall `default`
- Check `status.messages` after creating or changing an EgressFirewall
- Monitor `ovnkube_controller_num_egress_firewalls`

---

### Scenario 2: DNS Rule Not Resolving

**Symptoms**:
- EgressFirewall rule with `dnsName` doesn't match traffic
- Address_Set for the DNS name is empty
- Status shows error: "error with DNSNameResolver" or "wildcard dns name is not supported as rule destination"

**Diagnosis**:
```bash
# 1. Check the address set in NBDB
ovn-nbctl find Address_Set 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewallDNS'
# Expected: address set(s) whose k8s.ovn.org/name is the DNS name, with resolved IPs

# 2. Check controller logs
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep -i "dns"

# Without --enable-dns-name-resolver:
# 3. Check that the name resolves with the nameservers the container uses
kubectl exec -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller -- cat /etc/resolv.conf

# With --enable-dns-name-resolver:
# 4. Check the DNSNameResolver objects (created in the OVN-Kubernetes namespace) and their status
kubectl get dnsnameresolvers -n ovn-kubernetes -o yaml
# 5. Check the cluster manager, which creates them
kubectl logs -n ovn-kubernetes <ovnkube-control-plane pod> -c ovnkube-cluster-manager | grep -i dnsnameresolver
```

**Common Causes**:
1. **Wildcard name without the DNS name resolver**: wildcards need `--enable-dns-name-resolver`
2. **DNS resolution failure**: nameserver unreachable from the ovnkube-controller container, or the name doesn't exist
3. **All resolved IPs are inside the cluster subnets**: such IPs are never added to the address set
4. **`DNSNameResolver` status not populated**: with `--enable-dns-name-resolver`, the addresses come from
   the object's status, which is filled in by an external DNS component (see
   [DNS name resolution](../../features/network-security-controls/dns-name-resolution.md))
5. **Pod and controller see different answers**: with in-process lookups, the pod may resolve the name to
   an IP the controller has not seen yet (short TTLs, round-robin DNS)

**Prevention**:
- Test DNS resolution before creating EgressFirewall
- Prefer CIDR rules for destinations with stable address ranges

---

### Scenario 3: Cluster Subnet Traffic Blocked

**Symptoms**:
- Created EgressFirewall rule with CIDR that includes cluster addresses
- Some in-cluster destinations become unreachable

**Diagnosis**:
```bash
# 1. Check EgressFirewall rules
kubectl get egressfirewall -n prod default -o yaml

# 2. Verify the ACL match includes the exclusion of the namespace network's subnets
ovn-nbctl --columns=priority,action,match find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=prod' 'external_ids:rule-index="0"'
# Expected: Match includes "&& ip4.dst != 10.244.0.0/16"

# 3. Check whether the blocked destination is a pod IP or a node IP
kubectl get pods -A -o wide | grep <destination-ip>
kubectl get nodes -o wide | grep <destination-ip>
```

**Common Causes**:
1. **Destination is a node IP or a host-network pod**: only the pod subnets of the namespace's active
   network are excluded. Node addresses match CIDR rules such as `0.0.0.0/0`
2. **Namespace is on a primary UDN**: the excluded subnets are the UDN's subnets, not the default
   cluster subnets

**Resolution**:
```yaml
# Add an Allow rule for the nodes before the Deny rule
- type: Allow
  to:
    nodeSelector:
      matchLabels:
        node-role.kubernetes.io/control-plane: ""
- type: Deny
  to:
    cidrSelector: 0.0.0.0/0
```

**Prevention**:
- Order rules so that required in-cluster, non-pod destinations are allowed before broad Deny rules
- Test internal communication after creating EgressFirewall

---

### Scenario 4: Node Selector Rule Not Updating

**Symptoms**:
- EgressFirewall rule with `nodeSelector`
- Node labels changed but ACL match not updated
- New nodes added to cluster not included in rule

**Diagnosis**:
```bash
# 1. Check EgressFirewall rule
kubectl get egressfirewall -n prod default -o jsonpath='{.spec.egress[0].to.nodeSelector}'

# 2. List nodes matching selector
kubectl get nodes -l <node-selector>

# 3. Check ACL match for node IPs
ovn-nbctl --columns=match find ACL 'external_ids:"k8s.ovn.org/name"=prod' 'external_ids:rule-index="0"'
# Expected: Match includes all host addresses of the matching nodes

# 4. Check if a node event triggered reconciliation
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep "Syncing egress firewall.*due to node.*change"

# 5. Check node host CIDRs annotation
kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/host-cidrs}'
```

**Common Causes**:
1. **Node host CIDRs annotation missing or invalid**: `k8s.ovn.org/host-cidrs` is the source of the
   node addresses; an error reading it fails the EgressFirewall and is reported in `status.messages`
2. **Selector matches no node**: no ACL is created for that rule
3. **Node reconciliation failed**: Check controller logs for errors

**Resolution**:
```bash
# Any spec change requeues the EgressFirewall; metadata-only changes (labels, annotations) do not
kubectl edit egressfirewall -n prod default
```

**Prevention**:
- Ensure nodes have `k8s.ovn.org/host-cidrs` annotation
- Test node selector rules after adding new nodes

---

### Scenario 5: Stale ACLs After Rule Deletion

**Symptoms**:
- Removed rules from EgressFirewall spec
- Old ACLs still present in NBDB
- Traffic still filtered by deleted rules

**Diagnosis**:
```bash
# 1. Check current EgressFirewall rules
kubectl get egressfirewall -n prod default -o jsonpath='{.spec.egress}' | jq length
# Example: 3 rules

# 2. List rule indices of the ACLs in NBDB for the namespace
ovn-nbctl --columns=name,priority,external_ids find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=prod'
# Expected: rule-index "0", "1", "2" if there are 3 rules

# 3. Check controller logs for cleanup errors
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep "error deleting stale ACLs"
```

**Common Causes**:
1. **Stale ACL cleanup failed**: NBDB transaction error, reported in the status message
2. **Off-by-one in the stale predicate**: `sync` only selects ACLs with `rule-index > len(spec.egress)`,
   so the ACL whose index equals the new rule count is not selected by that predicate
3. **EgressFirewall deleted while the controller was down**: handled by `initialSync` at the next start

**Resolution**:
```bash
# Restart the controller to run the initial sync
kubectl delete pod -n ovn-kubernetes <ovnkube-node pod>
```

**Prevention**:
- Verify the ACL list after removing rules

---

## Metrics & Observability

### Prometheus Metrics

The controller exposes egress firewall-specific metrics:

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_num_egress_firewalls` | Gauge | - | The number of egress firewall policies |
| `ovnkube_controller_num_egress_firewall_rules` | Gauge | - | The number of egress firewall rules defined |

**Example Queries**:
```promql
# Total EgressFirewalls
ovnkube_controller_num_egress_firewalls

# Total egress firewall rules
ovnkube_controller_num_egress_firewall_rules

# Average rules per EgressFirewall
ovnkube_controller_num_egress_firewall_rules / ovnkube_controller_num_egress_firewalls
```

Each ovnkube-controller counts the EgressFirewalls it has applied, so every zone reports
its own value.

**Metrics Updates**:
```go
// In setEgressFirewallStatus, after a successful apply
newCount := uint32(len(egressFirewall.Spec.Egress))
if prev, ok := oc.ruleCounter.Load(key); ok {
    // update: adjust rule count by delta
    // metrics.UpdateEgressFirewallRuleCount(float64(delta))
} else {
    // create: increment EF count and add all rules
    metrics.IncrementEgressFirewallCount()
    metrics.UpdateEgressFirewallRuleCount(float64(newCount))
}
oc.ruleCounter.Store(key, newCount)

// In sync, on deletion
numRules, ok := oc.ruleCounter.Load(key)
if ok {
    metrics.UpdateEgressFirewallRuleCount(float64(-numRules.(uint32)))
    oc.ruleCounter.Delete(key)
}
metrics.DecrementEgressFirewallCount()
```

### Common Metrics

**Work Queue Metrics** (registered by `go-controller/pkg/metrics/workqueue.go` with the
`ovnkube_controller_workqueue_` prefix and a `name` label):

| Metric | Labels | Description |
|--------|--------|-------------|
| `ovnkube_controller_workqueue_depth` | `name="egress-firewall-controller"` | Current number of EgressFirewalls queued |
| `ovnkube_controller_workqueue_depth` | `name="egress-firewall-controller-node"` | Current number of node events queued |
| `ovnkube_controller_workqueue_adds_total` | `name` | Total number of events added to queue |
| `ovnkube_controller_workqueue_retries_total` | `name` | Total number of reconciliation retries |

### Logs

**Key Log Messages**:

| Log Level | Message Pattern | Meaning |
|-----------|-----------------|---------|
| `V(3)` | `Syncing node %q for egress firewall` | Node event triggered reconciliation check |
| `V(4)` | `Unable to decrement egress firewall rule count, cache miss for key: %s` | No rule count recorded for a deleted EgressFirewall (non-critical) |
| `V(5)` | `Syncing EgressFirewall %s` | Starting reconciliation |
| `Info` | `Starting EgressFirewall controller` | Controller start |
| `Info` | `Adding egressFirewall %s in namespace %s` | EgressFirewall being applied |
| `Info` | `Removing egress firewall %s` | EgressFirewall state being removed |
| `Info` | `Syncing egress firewall %s due to node %q change` | Node event triggered specific EgressFirewall reconciliation |
| `Warning` | `Egress Firewall rule: %#v has no destination...ignoring` | Rule resolved to no destination (e.g. node selector matching no node) |
| `Warning` | `Found multiple port groups associated with the same ACL %q` | Unexpected state during startup cleanup |

Rule validation and DNS errors (`cannot create EgressFirewall Rule to destination ...`,
`error with DNSNameResolver - ...`) are returned from `sync`; they show up in the
controller framework's retry logging and in the EgressFirewall status message.

**Log Query Examples**:
```bash
# Check for reconciliation errors
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep -i "error.*egress.*firewall"

# Check for node-triggered reconciliations
kubectl logs -n ovn-kubernetes <ovnkube-node pod> -c ovnkube-controller | grep "due to node.*change"
```

### Events

The controller does **not** emit Kubernetes events. EgressFirewall **status** is updated instead:

```bash
kubectl get egressfirewall -n prod default -o yaml

# Example status:
# status:
#   messages:
#   - 'node-1: EgressFirewall Rules applied'
#   - 'node-2: EgressFirewall Rules applied'
#   status: EgressFirewall Rules applied

# Error example (message written by the zone that failed):
# status:
#   messages:
#   - 'node-1: EgressFirewall Rules not correctly applied: cannot create EgressFirewall Rule to destination 10.0.0.0/33 for namespace prod: invalid CIDR address: 10.0.0.0/33'
```

### Health Checks

The controller has no readiness or liveness probe of its own. It is started with
`controller.StartWithInitialSync`, which runs `initialSync` before the workers start; a
failure there fails the start of the default network controller.

**Manual Health Check**:
```bash
# Create test EgressFirewall
kubectl apply -f - <<EOF
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: default
spec:
  egress:
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0
EOF

# Check if ACLs created
ovn-nbctl find ACL 'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' 'external_ids:"k8s.ovn.org/name"=default'
# Expected: At least one ACL

# Clean up
kubectl delete egressfirewall -n default default
```

---

## Performance

### Resource Requirements

**NBDB Impact**:
- **Per EgressFirewall**: up to N ACLs (N = number of rules), in every zone
- **Per DNS name**: one address set per enabled IP family, shared by all namespaces using the name
- **Example**: Namespace with 10 rules (5 CIDR, 3 DNS, 2 node selector) on a dual-stack cluster → 10 ACLs + 6 Address_Sets

**Hard Limits**:
- Rule indices above 8000 are rejected (priority range 10000-2000)
- Stale ACL removal at startup is batched in groups of 80000 ACLs (`aclChangePGBatchSize`) to stay
  within the NBDB transaction timeout

### Optimization Strategies

**1. Cache-Based Reconciliation**

Skip reconciliation if nothing relevant changed:

```go
if existingEntry != nil && existingEntry.hasNodeSelector {
    // Node selector rules depend on node state; always recalculate.
} else if entriesEqual(existingEntry, newEntry) {
    return updateErr
}
```

**2. Batch ACL Operations**

All ACL operations of one EgressFirewall are batched into a single NBDB transaction:

```go
var ops []ovsdb.Operation
for _, rule := range ef.egressRules {
    // ...
    ops, err = oc.createEgressFirewallACLOps(ops, egressFirewallACL, pgName)
}
_, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)
```

**3. Cluster Subnet Intersection Pre-Calculation**

The intersection with the network's subnets is calculated once per rule during rule
parsing and carried in `matchTarget.clusterSubnetIntersection`; match generation only
renders it.

**4. Node Selector Optimization**

On node events only EgressFirewalls whose cache entry has `hasNodeSelector` set are
requeued (see [Node Event Handling](#node-event-handling)).

---

## Interconnect Mode Specifics

### Database Scope

**NBDB Access**: Local zone NBDB (per-node standalone database)

Each zone controller creates/updates ACLs in its **local NBDB**. ACLs are attached to namespace Port_Groups, which contain only LSPs from the local zone.

**Example**:
```
Zone A (Node 1):
  - Pod web-1 (10.244.0.5) in namespace "prod"
  - Namespace Port_Group for "prod" contains web-1's LSP (zone-local)
  - EgressFirewall ACLs attached to that Port_Group
  - ACL match: (ip4.dst == 0.0.0.0/0 && ip4.dst != 10.244.0.0/16) && inport == @<port group>

Zone B (Node 2):
  - Pod web-2 (10.244.1.10) in namespace "prod"
  - Namespace Port_Group for "prod" contains web-2's LSP (zone-local)
  - EgressFirewall ACLs attached to that Port_Group (same ACLs as Zone A)
  - ACL match: (ip4.dst == 0.0.0.0/0 && ip4.dst != 10.244.0.0/16) && inport == @<port group>
```

**Address_Sets** (for DNS rules): created and updated by each zone's own DNS name resolver in
its **local NBDB**. Without `--enable-dns-name-resolver` every zone resolves the names
independently, so the contents can differ briefly between zones. With it, all zones read the
same `DNSNameResolver` objects.

**Status**: every zone writes its own entry in `status.messages`; the cluster manager derives
`status.status` from them.

### Cross-Zone Communication

EgressFirewall ACLs apply to traffic leaving the pod network, not cross-zone pod-to-pod traffic.

**Egress** (Pod in Zone A → External):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. OVN evaluates the to-lport ACLs of web-1's logical switch (Zone A NBDB)
3. EgressFirewall ACL matches: inport == @<port group> && ip4.dst == <external-ip>
4. Action: allow or drop
5. If allowed, packet continues towards the cluster router and the gateway
```

**Inter-Zone Pod Traffic** (Pod in Zone A → Pod in Zone B):
```
1. Packet from web-1 (10.244.0.5) to web-2 (10.244.1.10)
2. Destination 10.244.1.10 is in cluster subnet (10.244.0.0/16)
3. EgressFirewall ACL match includes cluster subnet exclusion: "... && ip4.dst != 10.244.0.0/16"
4. ACL does NOT match (cluster subnet excluded)
5. Traffic proceeds without EgressFirewall filtering
```

**Key Point**: Cluster subnet exclusion keeps pod-to-pod traffic out of CIDR rules, regardless of zone boundaries.

### NBDB Operations

**ACL Operations**:
```go
// Create/Update ACLs
ops, err = libovsdbops.CreateOrUpdateACLsOps(oc.nbClient, ops, oc.GetSamplingConfig(), egressFirewallACL)

// Attach ACL to namespace Port_Group
ops, err = libovsdbops.AddACLsToPortGroupOps(oc.nbClient, ops, pgName, egressFirewallACL)

// Execute transaction
_, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)

// Removal: drop the references from the port group
err = libovsdbops.DeleteACLsFromPortGroups(oc.nbClient, []string{pgName}, egressFirewallACLs...)
```

**Address_Set Operations** (for DNS rules): performed by the DNS name resolver through the
address set factory (`NewAddressSet`, `SetAddresses`). The EgressFirewall controller only
references the address sets by hashed name in the ACL match.

---

## Code-Level Details

### Data Structures

**egressFirewall Struct**:
```go
type egressFirewall struct {
    name        string
    namespace   string
    egressRules []*egressFirewallRule
}
```

**egressFirewallRule Struct**:
```go
type egressFirewallRule struct {
    id     int  // Rule index (0, 1, 2, ...)
    access egressfirewallapi.EgressFirewallRuleType  // Allow or Deny
    ports  []egressfirewallapi.EgressFirewallPort
    to     destination
}
```

**destination Struct**:
```go
type destination struct {
    cidrSelector string
    dnsName      string
    clusterSubnetIntersection []*net.IPNet
    nodeAddrs    map[string][]string  // nodeName → nodeIPs
    nodeSelector *metav1.LabelSelector
}
```

**cacheEntry Struct**:
```go
type cacheEntry struct {
    pgName            string        // Namespace Port_Group name
    hasNodeSelector   bool          // True if any rule has node selector
    subnets           []*net.IPNet  // Subnets of the namespace's active network
    efResourceVersion string        // EgressFirewall resourceVersion
    logHash           string        // ACL logging levels, "<allow>|<deny>"
}
```

**matchTarget Struct**:
```go
type matchTarget struct {
    kind  matchKind  // V4CIDR, V6CIDR, V4AddressSet, V6AddressSet
    value string
    clusterSubnetIntersection []*net.IPNet
}

type matchKind int

const (
    matchKindV4CIDR matchKind = iota
    matchKindV6CIDR
    matchKindV4AddressSet
    matchKindV6AddressSet
)
```

### Key Methods

**sync** (Main Reconciliation Entry Point): see
[EgressFirewall Reconciliation Logic](#egressfirewall-reconciliation-logic).

**syncNAD** (NAD Reconciler):
```go
func (oc *EFController) syncNAD(key string) error {
    // ...
    namespace, _, err := cache.SplitMetaNamespaceKey(key)
    // ...
    // Only reconcile namespace EF for primary network changes. Secondary NADs are irrelevant for EF.
    if ni := oc.networkManager.GetNetInfoForNADKey(key); ni != nil && !ni.IsPrimaryNetwork() {
        return nil
    }
    // On delete, NAD controller has already removed the NAD from its cache, so we can't tell if it was
    // primary or secondary. Reconcile anyway as a safe fallback.
    oc.controller.Reconcile(namespace + "/" + egressFirewallName)
    return nil
}
```

**addEgressFirewall** (Apply EgressFirewall):
```go
func (oc *EFController) addEgressFirewall(egressFirewall *egressfirewallapi.EgressFirewall, c *cacheEntry) error {
    // Parse and validate rules
    ef, err := oc.buildEgressFirewallConstruct(egressFirewall, c)
    // ...
    // Get ACL logging configuration
    aclLoggingLevels, err := oc.getNamespaceACLLogging(ef.namespace)
    // ...
    // Create ACLs
    if err := oc.addEgressFirewallRules(ef, c.pgName, aclLoggingLevels); err != nil {
        return err
    }
    return nil
}
```

**updateEgressFirewallForNode** (Node Event Handler): see
[Node Event Handling](#node-event-handling).

### Update Filters

**EgressFirewall Update Filter**:
```go
ObjNeedsUpdate: func(old, new *egressfirewallapi.EgressFirewall) bool {
    return old == nil || new == nil || !reflect.DeepEqual(old.Spec, new.Spec)
},
```

**Node Update Filter**:
```go
func efNodeNeedsUpdate(oldNode, newNode *corev1.Node) bool {
    if oldNode == nil || newNode == nil {
        return true
    }
    return !reflect.DeepEqual(oldNode.Labels, newNode.Labels) ||
        util.NodeHostCIDRsAnnotationChanged(oldNode, newNode)
}
```

---

## API Reference

### EgressFirewall API

**API Group**: `k8s.ovn.org/v1`
**Kind**: `EgressFirewall`
**Scope**: Namespace

**Spec Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `egress` | `[]EgressFirewallRule` | Yes | List of egress rules (evaluated in order, first match wins). |

**EgressFirewallRule**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `type` | `EgressFirewallRuleType` | Yes | `Allow` or `Deny`. |
| `to` | `EgressFirewallDestination` | Yes | Destination for this rule. |
| `ports` | `[]EgressFirewallPort` | No | Port/protocol filter (if omitted, all ports). |

**EgressFirewallDestination** (exactly one must be specified):

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `cidrSelector` | `string` | No | CIDR notation (e.g., `192.0.2.0/24`, `2001:db8::/32`). |
| `dnsName` | `string` | No | Domain name; a trailing dot is optional. A leading `*.` wildcard matches exactly one label and requires the DNS name resolver feature. |
| `nodeSelector` | `metav1.LabelSelector` | No | Node label selector (matches node host addresses). |

**EgressFirewallPort**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `protocol` | `string` | Yes | `TCP`, `UDP`, or `SCTP`. |
| `port` | `int32` | Yes | Port number (1-65535). |

**EgressFirewallStatus**:

| Field | Type | Description |
|-------|------|-------------|
| `status` | `string` | Aggregated status written by the cluster manager, e.g. `"EgressFirewall Rules applied"`. |
| `messages` | `[]string` | One message per zone, `<zone>: EgressFirewall Rules applied` or `<zone>: EgressFirewall Rules not correctly applied: <error>`. |

**Example YAML**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: prod
spec:
  egress:
  # Allow traffic to internal, non-pod addresses
  - type: Allow
    to:
      cidrSelector: 10.0.0.0/8

  # Allow HTTPS to GitHub API
  - type: Allow
    to:
      dnsName: api.github.com
    ports:
    - protocol: TCP
      port: 443

  # Allow SSH to worker nodes
  - type: Allow
    to:
      nodeSelector:
        matchLabels:
          node-role.kubernetes.io/worker: ""
    ports:
    - protocol: TCP
      port: 22

  # Deny all other egress
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
  - type: Deny
    to:
      cidrSelector: ::/0
```

---

## References

### Related Controllers

**Upstream Dependencies**:
- **Default Network Controller / primary UDN controllers**: create namespace Port_Groups; the default
  network controller starts this controller and forwards ACL logging annotation changes
- **DNSNameResolver Controller** (cluster manager, only with `--enable-dns-name-resolver`): creates
  `DNSNameResolver` objects for the DNS names used in EgressFirewalls

**Peer Controllers** (Zone-Level):
- **Network Policy Controller**: pod-scoped egress filtering with `from-lport` ACLs, evaluated independently of the egress firewall
- **Admin Network Policy Controller**: cluster-scoped egress filtering in separate ACL tiers

**Downstream Dependencies**:
- None (terminal controller)

### Architecture Documents

- **C3 Component Diagram**: [ovn-controller.md](../../architecture/c4/components/ovn-controller.md)
- **C2 Container Diagram**: [container.md](../../architecture/c4/container.md)
- **Architecture Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

**OVN-Kubernetes Documentation**:
- [Egress Firewall](../../features/network-security-controls/egress-firewall.md)
- [DNS Name Resolution](../../features/network-security-controls/dns-name-resolution.md)

**OVN Documentation**:
- [OVN ACL](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#ACL_TABLE)
- [OVN Port_Group](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Port_Group_TABLE)
- [OVN Address_Set](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Address_Set_TABLE)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Egress Firewall controller documentation (Phase 2, Week 7-8) |

---

**Next Controller**: Network QoS Controller (DSCP marking and bandwidth shaping)

<!-- code-validated: d1130b92a 2026-12-02 -->
