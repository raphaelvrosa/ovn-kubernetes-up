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
- Cluster subnet exclusion (internal traffic always allowed)
- ACL logging via namespace annotations
- Singleton policy per namespace (named `default`)

**Relationship to Other Policy Types**:
```
Egress Traffic Evaluation Order:
1. AdminNetworkPolicy Egress Rules (priority 30000-20100)
2. NetworkPolicy Egress Rules (priority 1001)
3. Egress Firewall Rules (priority 10000-2000)  ← This controller
4. BaselineAdminNetworkPolicy Egress Rules (priority 20000)
```

Egress Firewall rules have **lower priority** than ANP/NetworkPolicy egress rules.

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
**Metrics Port**: 9108
**Leader Election**: No (zone-local reconciliation)

### API Versions

| CRD | API Version | Group | Scope |
|-----|-------------|-------|-------|
| EgressFirewall | `v1` | `k8s.ovn.org` | Namespace |

### Source Code

**Primary Files**:
```
go-controller/pkg/ovn/controller/egressfirewall/
├── egressfirewall.go                  # Main controller logic, reconciliation
└── egressfirewall_sync_test.go        # Integration tests

go-controller/pkg/crd/egressfirewall/v1/
└── types.go                           # CRD types

go-controller/pkg/ovn/dns_name_resolver/
└── dns_name_resolver.go               # DNS resolution for DNS-based rules

go-controller/pkg/util/
└── egressfirewall.go                  # Validation utilities
```

**Lines of Code**: ~1500 lines across 4 files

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
        subgraph "Egress Firewall Controller"
            EFC[EF Controller]
            NODEC[Node Controller]
            NADC[NAD Reconciler]
            CACHE[Namespace Cache<br/>hasNodeSelector, pgName, subnetsKey]
            DNS[DNSNameResolver]
        end
    end

    subgraph "OVN Northbound Database (Local)"
        NSPG[Namespace Port_Group]
        ACL[ACL<br/>per rule]
        AS[Address_Sets<br/>for DNS names]
    end

    EF -->|Watch| EFC
    NODE -->|Watch| NODEC
    NAD -->|Trigger Reconcile| NADC
    NS -->|ACL Logging Annotation| EFC

    EFC -->|Update| CACHE
    EFC -->|Resolve DNS| DNS
    DNS -->|Create/Update| AS

    NODEC -->|Node label/IP change<br/>→ Reconcile EFs with node selectors| EFC

    EFC -->|Create/Update/Delete| ACL
    ACL -.->|Attached to| NSPG
    ACL -.->|References for DNS rules| AS
```

### Watches

The controller uses **three watch types**:

#### Static Watches

| Resource | Trigger Event | Action Taken |
|----------|---------------|--------------|
| `EgressFirewall` | Add/Update/Delete | Create/update/delete egress firewall ACLs |
| `Namespace` | Update (annotations) | Update ACL logging levels for egress firewall |

#### Dynamic Watches

| Resource | Trigger Event | Action Taken | Lifecycle |
|----------|---------------|--------------|-----------|
| `Node` | Update (labels, host CIDRs) | Re-evaluate rules with node selectors | Persistent |
| `NetworkAttachmentDefinition` | Add/Update/Delete | Reconcile EgressFirewall for namespace | Via NAD reconciler |

**Update Filters**:
- **EgressFirewall**: Only `spec` changes trigger reconciliation (not metadata changes)
- **Node**: Only label changes or `k8s.ovn.org/host-cidrs` annotation changes
- **Namespace**: ACL logging annotation changes (`k8s.ovn.org/acl-logging`)

### Manages

**OVN Northbound Database Objects**:

| NBDB Object | Purpose | Naming | Lifecycle |
|-------------|---------|--------|-----------|
| `ACL` | Egress filtering rules | `<namespace>_<rule-index>` | Per EgressFirewall rule |
| `Address_Set` (for DNS rules) | IP addresses resolved from DNS names | `egress-firewall.<namespace>.<dns-fqdn>.<hash>` | Per DNS-based rule |
| `Port_Group` (namespace) | Groups all LSPs in namespace | `<network>_<namespace>` | Per namespace (created by namespace controller) |

**Kubernetes Status Updates**:
- `EgressFirewall.status.status`: `"EgressFirewall Rules applied"` or error message
- `EgressFirewall.status.messages`: List of error/warning messages

### Dependencies

**Upstream Dependencies**:
1. **Default Network Controller** (Tier 2): Creates namespace Port_Groups that ACLs attach to
2. **DNSNameResolver** (Tier 2): Resolves DNS names to IP addresses for DNS-based rules
3. **Cluster Manager** (Tier 1): DNSNameResolver Controller creates DNSNameResolver CRDs

**Downstream Dependencies**:
- None (terminal controller for egress filtering)

**External Dependencies**:
- **OVN Northbound Database**: Local zone NBDB for ACL/Address_Set operations
- **DNS Server**: For resolving DNS names in rules

---

## Reconciliation Logic

### Main Reconciliation Algorithm

The controller uses a **singleton pattern**: only one EgressFirewall named `default` can exist per namespace.

```mermaid
stateDiagram-v2
    [*] --> EFSync: EgressFirewall event

    EFSync --> LoadFromAPI: Get EgressFirewall "default"
    LoadFromAPI --> CheckNetwork: EF exists
    LoadFromAPI --> Delete: EF not found

    CheckNetwork --> GetActiveNetwork: Determine primary network
    GetActiveNetwork --> ValidateRules: Network ready
    GetActiveNetwork --> SkipSync: Network not ready (UDN processing)
    GetActiveNetwork --> ErrorStatus: Invalid network config

    ValidateRules --> BuildRules: Parse egress rules
    BuildRules --> ResolveDestinations: For each rule

    ResolveDestinations --> ResolveCIDR: Destination = CIDR
    ResolveDestinations --> ResolveDNS: Destination = DNS name
    ResolveDestinations --> ResolveNodeSelector: Destination = Node selector

    ResolveCIDR --> CheckClusterSubnet: Parse CIDR, check for cluster subnet intersection
    CheckClusterSubnet --> CreateMatchTarget: Store CIDR + intersection info

    ResolveDNS --> DNSResolver: Call DNSNameResolver.Add()
    DNSResolver --> CreateAddressSet: Create/update Address_Set with resolved IPs
    CreateAddressSet --> CreateMatchTarget

    ResolveNodeSelector --> ListNodes: List nodes matching selector
    ListNodes --> GetNodeIPs: Extract host addresses
    GetNodeIPs --> CreateMatchTarget: One match target per node IP

    CreateMatchTarget --> BuildACL: Generate ACL match
    BuildACL --> SetPriority: Priority = 10000 - rule_index
    SetPriority --> AttachToPG: Attach ACL to namespace Port_Group

    AttachToPG --> CheckCacheChange: Compare with cached entry
    CheckCacheChange --> SkipUpdate: No changes (same resourceVersion, pgName, subnetsKey, logHash)
    CheckCacheChange --> ApplyACLs: Changes detected

    ApplyACLs --> TransactNBDB: Create/Update ACLs in transaction
    TransactNBDB --> UpdateCache: Store new cache entry
    UpdateCache --> DeleteStaleACLs: Remove ACLs for deleted rules
    DeleteStaleACLs --> UpdateStatus: Set status.status = "Rules applied"
    UpdateStatus --> [*]

    Delete --> FindACLs: Get all ACLs for namespace
    FindACLs --> DeleteACLs: Remove from namespace Port_Group
    DeleteACLs --> DeleteAddressSets: Remove DNS-based address sets
    DeleteAddressSets --> DeleteCache: Remove cache entry
    DeleteCache --> [*]

    SkipSync --> [*]
    ErrorStatus --> UpdateStatus
```

### EgressFirewall Reconciliation Logic

**Entry Point**: `sync(key string)` triggered by EgressFirewall watch

```go
// Simplified reconciliation flow
func (oc *EFController) sync(key string) error {
    namespace, efName, err := cache.SplitMetaNamespaceKey(key)

    oc.cache.LockKey(namespace)
    defer oc.cache.UnlockKey(namespace)

    existingEntry, _ := oc.cache.Load(namespace)

    // Get EgressFirewall from API
    ef, err := oc.efLister.EgressFirewalls(namespace).Get(efName)
    if err != nil {
        // Deletion: Remove all ACLs and clean up
        if existingEntry != nil {
            err = oc.deleteEgressFirewall(namespace, existingEntry.pgName)
            oc.cache.Delete(namespace)
        }
        return nil
    }

    // Get active network for namespace (default or UDN)
    activeNetwork, err := oc.networkManager.GetActiveNetworkForNamespace(namespace)
    if err != nil {
        return err
    }

    // Get ACL logging configuration
    aclLoggingLevels, err := oc.getNamespaceACLLogging(namespace)

    // Build new cache entry
    newEntry := &cacheEntry{
        pgName:            getNamespacePortGroupName(namespace, activeNetwork),
        subnetsKey:        subnetsKeyForNetInfo(activeNetwork),
        efResourceVersion: ef.ResourceVersion,
        logHash:           aclLogHash(aclLoggingLevels),
    }

    // Skip update if nothing relevant changed
    if entriesEqual(existingEntry, newEntry) && !existingEntry.hasNodeSelector {
        return nil
    }

    // Apply EgressFirewall
    err = oc.addEgressFirewall(ef, newEntry)
    oc.cache.Store(namespace, newEntry)

    // Delete stale ACLs (rules removed from spec)
    err = oc.deleteStaleACLs(namespace, ef, newEntry.pgName)

    // Update status
    oc.setEgressFirewallStatus(ef, err)

    return err
}
```

**Step 1: Validate and Parse Rules**

```go
func (oc *EFController) buildEgressFirewallConstruct(egressFirewall *egressfirewallapi.EgressFirewall, entry *cacheEntry) (*egressFirewall, error) {
    ef := &egressFirewall{
        name:        egressFirewall.Name,
        namespace:   egressFirewall.Namespace,
        egressRules: []*egressFirewallRule{},
    }

    for i, rawRule := range egressFirewall.Spec.Egress {
        // Max rules check (10000 - 2000 = 8000 max rules)
        if i > types.EgressFirewallStartPriority - types.MinimumReservedEgressFirewallPriority {
            return nil, fmt.Errorf("too many rules, max allowed: %d", 8000)
        }

        efr, err := oc.newEgressFirewallRule(egressFirewall.Namespace, rawRule, i, entry)
        if err != nil {
            return nil, err
        }

        ef.egressRules = append(ef.egressRules, efr)
    }

    return ef, nil
}
```

**Step 2: Resolve Destinations**

Egress Firewall supports three destination types:

**A. CIDR Destination**:
```go
func (oc *EFController) validateAndGetEgressFirewallDestination(...) (...) {
    if len(egressFirewallDestination.CIDRSelector) > 0 {
        _, ipNet, err := net.ParseCIDR(egressFirewallDestination.CIDRSelector)
        cidrSelector = egressFirewallDestination.CIDRSelector

        // Check if CIDR intersects with cluster subnets
        netInfo, err := oc.networkManager.GetActiveNetworkForNamespace(namespace)
        subnets := netInfo.Subnets()
        for _, clusterSubnet := range subnets {
            if clusterSubnet.CIDR.Contains(ipNet.IP) || ipNet.Contains(clusterSubnet.CIDR.IP) {
                clusterSubnetIntersection = append(clusterSubnetIntersection, clusterSubnet.CIDR)
            }
        }
        return cidrSelector, "", clusterSubnetIntersection, nil, nil
    }
}
```

**Why Cluster Subnet Intersection?**
- If EgressFirewall rule targets `10.0.0.0/8` and cluster subnet is `10.244.0.0/16`, they intersect
- Internal cluster traffic should **always be allowed** (EgressFirewall only filters external traffic)
- ACL match will exclude cluster subnets: `ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16`

**B. DNS Name Destination**:
```go
func (oc *EFController) addEgressFirewallRules(ef *egressFirewall, pgName string, aclLogging *libovsdbutil.ACLLoggingLevels) error {
    for _, rule := range ef.egressRules {
        if len(rule.to.dnsName) > 0 {
            // Convert DNS name to FQDN (e.g., "example.com" → "example.com.")
            dnsName := util.LowerCaseFQDN(rule.to.dnsName)

            // Register with DNSNameResolver
            dnsNameAddressSets, err := oc.dnsNameResolver.Add(ef.namespace, dnsName)

            // Get Address_Set names for IPv4 and IPv6
            dnsNameIPv4ASHashName, dnsNameIPv6ASHashName := dnsNameAddressSets.GetASHashNames()

            // Create match targets referencing Address_Sets
            if dnsNameIPv4ASHashName != "" {
                matchTargets = append(matchTargets, matchTarget{
                    kind: matchKindV4AddressSet,
                    value: dnsNameIPv4ASHashName,
                    clusterSubnetIntersection: rule.to.clusterSubnetIntersection,
                })
            }
            // Similar for IPv6...
        }
    }
}
```

**DNS Resolution Flow**:
1. EgressFirewall rule specifies `dnsName: "www.example.com"`
2. Controller calls `dnsNameResolver.Add(namespace, "www.example.com.")`
3. DNSNameResolver creates DNSNameResolver CRD (if EnableDNSNameResolver feature enabled)
4. DNSNameResolver Controller resolves DNS name to IPs: `[93.184.216.34, 2606:2800:220:1:248:1893:25c8:1946]`
5. DNSNameResolver creates Address_Sets: `egress-firewall.prod.www.example.com.v4`, `egress-firewall.prod.www.example.com.v6`
6. EgressFirewall ACL matches on: `ip4.dst == $egress-firewall.prod.www.example.com.v4`

**C. Node Selector Destination**:
```go
func (oc *EFController) newEgressFirewallRule(...) (*egressFirewallRule, error) {
    if efr.to.nodeSelector != nil {
        entry.hasNodeSelector = true  // Mark in cache for node watch handling
        efr.to.nodeAddrs = map[string][]string{}

        selector, err := metav1.LabelSelectorAsSelector(rawEgressFirewallRule.To.NodeSelector)
        nodes, err := oc.nodeLister.List(selector)

        for _, node := range nodes {
            hostAddresses, err := util.GetNodeHostAddrs(node)
            efr.to.nodeAddrs[node.Name] = hostAddresses
            // e.g., {"worker-1": ["192.168.1.10", "fd00::10"], "worker-2": ["192.168.1.11"]}
        }
    }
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
func generateMatch(pgName string, matchTargets []matchTarget, ports []egressfirewallapi.EgressFirewallPort) string {
    // Base match: traffic from namespace Port_Group
    match := fmt.Sprintf("inport == @%s", pgName)

    // Build destination matches
    var l3Matches []string
    for _, target := range matchTargets {
        switch target.kind {
        case matchKindV4CIDR:
            l3Match := fmt.Sprintf("ip4.dst == %s", target.value)
            // Exclude cluster subnets
            for _, clusterSubnet := range target.clusterSubnetIntersection {
                l3Match += fmt.Sprintf(" && ip4.dst != %s", clusterSubnet.String())
            }
            l3Matches = append(l3Matches, l3Match)

        case matchKindV4AddressSet:
            l3Match := fmt.Sprintf("ip4.dst == $%s", target.value)
            // Note: DNSNameResolver won't add cluster subnet IPs to address set
            l3Matches = append(l3Matches, l3Match)

        case matchKindV6CIDR:
            l3Match := fmt.Sprintf("ip6.dst == %s", target.value)
            for _, clusterSubnet := range target.clusterSubnetIntersection {
                l3Match += fmt.Sprintf(" && ip6.dst != %s", clusterSubnet.String())
            }
            l3Matches = append(l3Matches, l3Match)

        case matchKindV6AddressSet:
            l3Match := fmt.Sprintf("ip6.dst == $%s", target.value)
            l3Matches = append(l3Matches, l3Match)
        }
    }

    // Combine L3 matches with OR
    l3MatchStr := strings.Join(l3Matches, " || ")
    match = fmt.Sprintf("%s && (%s)", match, l3MatchStr)

    // Add port/protocol matches if specified
    if len(ports) > 0 {
        var l4Matches []string
        for _, port := range ports {
            protocol := strings.ToLower(port.Protocol)
            l4Matches = append(l4Matches, fmt.Sprintf("(%s && %s.dst == %d)", protocol, protocol, port.Port))
        }
        l4MatchStr := strings.Join(l4Matches, " || ")
        match = fmt.Sprintf("%s && (%s)", match, l4MatchStr)
    }

    return match
}
```

**Example ACL Matches**:
```
// CIDR rule: Deny to 192.0.2.0/24, cluster subnet is 10.244.0.0/16
inport == @prod && (ip4.dst == 192.0.2.0/24)

// CIDR rule with cluster subnet intersection: Deny to 10.0.0.0/8
inport == @prod && (ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16)

// DNS rule: Allow to www.example.com (resolved IPs in address set)
inport == @prod && (ip4.dst == $egress-firewall.prod.www.example.com.v4)

// Node selector rule: Allow to worker nodes
inport == @prod && (ip4.dst == 192.168.1.10 || ip4.dst == 192.168.1.11 || ip6.dst == fd00::10)

// Port filtering: Allow TCP/443 to 0.0.0.0/0
inport == @prod && (ip4.dst == 0.0.0.0/0) && (tcp && tcp.dst == 443)
```

**Step 4: Create ACLs**

```go
func (oc *EFController) addEgressFirewallRules(ef *egressFirewall, pgName string, aclLogging *libovsdbutil.ACLLoggingLevels) error {
    var ops []ovsdb.Operation

    for _, rule := range ef.egressRules {
        // Determine action
        var action string
        if rule.access == egressfirewallapi.EgressFirewallRuleAllow {
            action = nbdb.ACLActionAllow
        } else {
            action = nbdb.ACLActionDrop
        }

        // Generate match
        match := generateMatch(pgName, matchTargets, rule.ports)

        // Calculate priority (first rule = highest priority)
        priority := types.EgressFirewallStartPriority - rule.id
        // Rule 0: priority 10000
        // Rule 1: priority 9999
        // ...
        // Rule 7999: priority 2001

        // Build ACL
        aclIDs := oc.GetEgressFirewallACLDbIDs(ef.namespace, rule.id)
        egressFirewallACL := &nbdb.ACL{
            Priority: priority,
            Match: match,
            Action: action,
            Direction: libovsdbutil.LportIngress,  // Egress from pod = ingress to OVN logical port
            Severity: aclLogging.Deny,  // or Allow depending on action
            ExternalIDs: aclIDs.GetExternalIDs(),
        }

        // Add to transaction
        ops, err = libovsdbops.CreateOrUpdateACLsOps(oc.nbClient, ops, oc.GetSamplingConfig(), egressFirewallACL)
        ops, err = libovsdbops.AddACLsToPortGroupOps(oc.nbClient, ops, pgName, egressFirewallACL)
    }

    _, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)
    return err
}
```

**Step 5: Delete Stale ACLs**

When rules are removed from the EgressFirewall spec:

```go
// After applying new ACLs, find and delete stale ACLs
p := libovsdbops.GetPredicate[*nbdb.ACL](oc.GetEgressFirewallACLDbIDsNoRule(namespace),
    func(acl *nbdb.ACL) bool {
        ruleIdxStr := acl.ExternalIDs[libovsdbops.RuleIndex.String()]
        ruleIdx, err := strconv.Atoi(ruleIdxStr)
        if err != nil {
            return true  // Invalid ACL, remove it
        }
        // Remove ACLs with rule index > current number of rules
        if ruleIdx >= len(ef.Spec.Egress) {
            return true
        }
        return false
    })

invalidACLs, err := libovsdbops.FindACLsWithPredicate(oc.nbClient, p)
err = libovsdbops.DeleteACLsFromPortGroups(oc.nbClient, []string{pgName}, invalidACLs...)
```

### Node Event Handling

When a node's labels or host CIDRs change:

```go
func (oc *EFController) updateEgressFirewallForNode(nodeName string) error {
    // Find all namespaces with EgressFirewalls that have node selectors
    efNamespaces := oc.cache.GetKeys()

    for _, namespace := range efNamespaces {
        entry, ok := oc.cache.Load(namespace)
        if ok && entry.hasNodeSelector {
            // Reconcile EgressFirewall to update node IPs
            ef, err := oc.efLister.EgressFirewalls(namespace).Get("default")
            oc.controller.Reconcile(namespace + "/default")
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
| 7999 (max) | 2001 | Deny to 0.0.0.0/0 |

**Maximum Rules**: 8000 rules per EgressFirewall (10000 - 2000 = 8000)

**Comparison with Other Policies**:
- **ANP Egress** (30000-20100): Higher priority than EgressFirewall
- **NetworkPolicy Egress** (1001): Higher priority than EgressFirewall
- **EgressFirewall** (10000-2001): Mid-range priority
- **BANP Egress** (20000): Actually higher priority than EgressFirewall (confusing naming)

**Why This Matters**:
- ANP/NetworkPolicy egress rules can override EgressFirewall
- EgressFirewall provides namespace-wide default egress policy
- First matching EgressFirewall rule wins (no rule aggregation)

---

## Detailed Components

### Cluster Subnet Exclusion

**Problem**: EgressFirewall should only filter external traffic, not internal cluster traffic.

**Solution**: Automatically exclude cluster subnets from CIDR-based rules.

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
inport == @prod && (ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16)
```

**Without exclusion**: Traffic to cluster pods (10.244.x.x) would be denied, breaking internal communication.

**Implementation**:
```go
// Check if CIDR intersects with cluster subnets
for _, clusterSubnet := range subnets {
    if clusterSubnet.CIDR.Contains(ipNet.IP) || ipNet.Contains(clusterSubnet.CIDR.IP) {
        clusterSubnetIntersection = append(clusterSubnetIntersection, clusterSubnet.CIDR)
    }
}

// Add exclusion to ACL match
for _, clusterSubnet := range target.clusterSubnetIntersection {
    l3Match += fmt.Sprintf(" && ip4.dst != %s", clusterSubnet.String())
}
```

**Edge Cases**:
- Rule with `cidrSelector: 10.244.0.0/16` (exact cluster subnet) → Fully excluded, rule becomes no-op
- Rule with `cidrSelector: 10.244.1.0/24` (subset of cluster subnet) → Fully excluded
- Rule with `cidrSelector: 10.240.0.0/12` (superset of cluster subnet) → Partial exclusion

### DNS Name Resolution

**Feature**: Allow/Deny traffic to external services by DNS name instead of IP.

**Use Cases**:
- Allow egress to `api.github.com` (without knowing GitHub's IP ranges)
- Allow egress to `*.amazonaws.com` (wildcard DNS)
- Deny egress to `malicious-site.com`

**Architecture**:

```
EgressFirewall rule with dnsName
    ↓
EgressFirewall Controller calls dnsNameResolver.Add(namespace, dnsName)
    ↓
DNSNameResolver creates DNSNameResolver CRD (if feature enabled)
    ↓
DNSNameResolver Controller (Cluster Manager) periodically resolves DNS
    ↓
DNSNameResolver Controller creates/updates Address_Sets with resolved IPs
    ↓
EgressFirewall ACL matches on Address_Set: ip4.dst == $egress-firewall.ns.fqdn.v4
```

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

**Resolved Address_Set** (created by DNSNameResolver):
```
$ ovn-nbctl list Address_Set | grep api.github.com
name: egress-firewall.prod.api.github.com.v4
addresses: ["140.82.121.5", "140.82.121.6"]
```

**ACL Match**:
```
inport == @prod && (ip4.dst == $egress-firewall.prod.api.github.com.v4)
action: allow
priority: 10000
```

**DNS Resolution Frequency**: Configurable via DNSNameResolver, default 30s.

**Wildcard Support**: DNSNameResolver supports wildcard DNS (e.g., `*.example.com`).

**Stale Address Set Cleanup**: When EgressFirewall is deleted, controller calls `dnsNameResolver.DeleteStaleAddrSets()` to remove unreferenced Address_Sets.

### ACL Direction Confusion

**Important**: Egress Firewall ACLs have `direction: from-lport` (ingress to OVN), not `to-lport` (egress from OVN).

**Why?**
- From pod perspective: Traffic leaving pod = egress
- From OVN logical port perspective: Traffic entering logical port = ingress
- OVN ACL `from-lport` = traffic from pod to OVN = pod egress

**ACL Pipeline**:
```go
egressFirewallACL := libovsdbutil.BuildACLWithDefaultTier(
    aclIDs,
    priority,
    match,
    action,
    aclLogging,
    libovsdbutil.LportIngress,  // from-lport pipeline
)
```

**Verification**:
```bash
ovn-nbctl find ACL external_ids:owner-type=EgressFirewall
# Expected: direction="from-lport"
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
- EgressFirewall controller reads namespace annotation
- Applies log level to ACL `severity` field based on rule action
- Allow rules → `aclLogging.Allow` severity
- Deny rules → `aclLogging.Deny` severity

**Log Output** (OVN controller):
```
ovn-controller: ACL Action=drop Priority=9999 Match="inport == @prod && (ip4.dst == 192.0.2.0/24)" Severity=alert
```

### Cache Optimization

The controller caches EgressFirewall state per namespace to avoid redundant reconciliation:

```go
type cacheEntry struct {
    pgName            string  // Namespace Port_Group name
    hasNodeSelector   bool    // True if any rule has node selector
    subnetsKey        string  // Hash of cluster subnets (comma-separated CIDR list)
    efResourceVersion string  // EgressFirewall resourceVersion
    logHash           string  // Hash of ACL logging levels ("allow|deny")
}

// Skip reconciliation if nothing relevant changed
if entriesEqual(existingEntry, newEntry) && !existingEntry.hasNodeSelector {
    return nil
}
```

**Cache Invalidation Triggers**:
- EgressFirewall spec change (`efResourceVersion` differs)
- Namespace switched networks (`pgName` differs)
- Cluster subnets changed (`subnetsKey` differs)
- ACL logging annotation changed (`logHash` differs)
- Node event if rule has node selector (`hasNodeSelector=true`)

**Why `hasNodeSelector` Bypass?**
- Node events don't change EgressFirewall resourceVersion
- Cache comparison would skip reconciliation
- Controller must always reconcile when node selector rules exist

---

## Configuration

### Controller Configuration

**Initialization** (in `default_network_controller.go`):
```go
efController, err := egressfirewall.NewEFController(
    "egress-firewall",
    oc.zone,
    oc.kube,
    oc.nbClient,
    oc.watchFactory.NamespaceInformer().Lister(),
    oc.watchFactory.NodeInformer(),
    oc.watchFactory.EgressFirewallInformer(),
    oc.networkManager,
    oc.dnsNameResolver,
    oc.observabilityManager,
)

err = efController.Start()
```

**Worker Threads**: 1 worker per queue (EgressFirewall, Node, NAD queues).

### CLI Flags & Environment Variables

**Feature Flags**:
- `--enable-dns-name-resolver`: Enable DNSNameResolver integration (default: enabled)

**Global Flags** (inherited):
- `--metrics-bind-address=:9108`: Metrics port
- `--nbdb-address=unix:/var/run/ovn/ovnnb_db.sock`: NBDB socket

**Environment Variables**:
- `OVNKUBE_LOGLEVEL`: Log verbosity

### Admission Control

**Webhook Validation** (if enabled):
- Only one EgressFirewall named `default` per namespace
- At least one egress rule required
- Valid CIDR format for `cidrSelector`
- Valid DNS name format for `dnsName`
- Valid node selector syntax

**Manual Validation** (controller-side):
```go
func ValidateAndGetEgressFirewallDNSDestination(destination egressfirewallapi.EgressFirewallDestination) (string, error) {
    dnsName := destination.DNSName

    // Must end with dot (FQDN)
    if !strings.HasSuffix(dnsName, ".") {
        return "", fmt.Errorf("invalid DNS name %q: must end with '.'", dnsName)
    }

    // Length check
    if len(dnsName) > 255 {
        return "", fmt.Errorf("DNS name too long: %d chars", len(dnsName))
    }

    return dnsName, nil
}
```

---

## Testing

### Unit Tests

**Location**: `go-controller/pkg/ovn/controller/egressfirewall/egress_firewall_test.go`

**Test Coverage**:
- EgressFirewall reconciliation with CIDR destinations
- DNS-based rules with Address_Set creation
- Node selector rules with node IP resolution
- Priority ordering (first match wins)
- Cluster subnet exclusion
- ACL logging configuration
- Stale ACL cleanup
- Cache invalidation

**Run Unit Tests**:
```bash
make test GINKGO_FOCUS="EgressFirewall"
```

**Example Test**:
```go
var _ = Describe("Egress Firewall", func() {
    It("should create ACL with cluster subnet exclusion for CIDR rule", func() {
        // Cluster subnet: 10.244.0.0/16
        // EgressFirewall rule: Deny to 10.0.0.0/8

        ef := &egressfirewallapi.EgressFirewall{
            ObjectMeta: metav1.ObjectMeta{Name: "default", Namespace: "prod"},
            Spec: egressfirewallapi.EgressFirewallSpec{
                Egress: []egressfirewallapi.EgressFirewallRule{{
                    Type: egressfirewallapi.EgressFirewallRuleDeny,
                    To: egressfirewallapi.EgressFirewallDestination{
                        CIDRSelector: "10.0.0.0/8",
                    },
                }},
            },
        }

        err := fakeOvn.controller.WatchEgressFirewall()
        Eventually(fakeOvn.nbClient).Should(libovsdbtest.HaveData(
            &nbdb.ACL{
                Priority: 10000,
                Match: "inport == @prod && (ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16)",
                Action: nbdb.ACLActionDrop,
                Direction: "from-lport",
            },
        ))
    })
})
```

### Integration Tests

**E2E Test File**: `test/e2e/egress_firewall.go`

**Test Scenarios**:
- Allow egress to specific CIDR
- Deny egress to internet (0.0.0.0/0)
- Allow egress to DNS name (e.g., www.example.com)
- Allow egress to nodes with specific labels
- Priority ordering (first deny then allow = denied)
- Port filtering (allow TCP/443, deny all other ports)
- Update EgressFirewall (add/remove rules)
- Delete EgressFirewall (all traffic allowed again)

**Run E2E Tests**:
```bash
# Local Kind cluster
make test-e2e GINKGO_FOCUS="egress firewall"

# OpenShift cluster
make test-e2e-openshift GINKGO_FOCUS="EgressFirewall"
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
      dnsName: api.github.com.
    ports:
    - protocol: TCP
      port: 443
  # Deny all other egress
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Verify ACLs**:
```bash
# List ACLs for namespace
ovn-nbctl find ACL external_ids:owner-type=EgressFirewall external_ids:name=prod

# Example output:
# _uuid               : abcd-1234-5678
# action              : allow
# direction           : from-lport
# match               : "inport == @prod && (ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16)"
# priority            : 10000
# external_ids        : {name=prod, owner-controller=default-network-controller, owner-type=EgressFirewall, rule-idx="0"}

# Check namespace Port_Group
ovn-nbctl get Port_Group prod acls
# Expected: List of ACL UUIDs for egress firewall rules
```

**Verify Address Sets** (for DNS rules):
```bash
# List address sets for DNS rule
ovn-nbctl find Address_Set external_ids:dns-name=api.github.com.

# Check addresses
ovn-nbctl get Address_Set "egress-firewall.prod.api.github.com.v4" addresses
# Output: ["140.82.121.5", "140.82.121.6"]
```

**Check Status**:
```bash
kubectl get egressfirewall -n prod default -o yaml

# Expected status:
# status:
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
# 1. Check EgressFirewall exists
kubectl get egressfirewall -n prod default

# 2. Check status
kubectl get egressfirewall -n prod default -o jsonpath='{.status.status}'
# Expected: "EgressFirewall Rules applied"
# If error: Check .status.messages for details

# 3. Check namespace Port_Group exists
ovn-nbctl find Port_Group external_ids:owner-type=Namespace external_ids:name=prod
# Expected: Port_Group with name like "prod"

# 4. Check ACLs attached to Port_Group
ovn-nbctl get Port_Group prod acls
# Expected: List of ACL UUIDs

# 5. Check ACLs for EgressFirewall
ovn-nbctl find ACL external_ids:owner-type=EgressFirewall external_ids:name=prod
# Expected: ACLs with priorities 10000, 9999, etc.

# 6. Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i "egress.*firewall"
```

**Common Causes**:
1. **EgressFirewall name is not "default"**: Only name `default` is recognized per namespace
2. **Namespace network not ready**: UDN processing, primary network not assigned
3. **Port_Group doesn't exist**: Namespace controller failed to create Port_Group
4. **ACL creation failed**: Check controller logs for NBDB transaction errors
5. **Pods not in Port_Group**: Pod LSPs not added to namespace Port_Group

**Resolution**:
```bash
# Fix EgressFirewall name
kubectl delete egressfirewall -n prod <wrong-name>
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

# Check namespace network status
kubectl get namespace prod -o jsonpath='{.metadata.annotations}'

# Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Verify pod LSPs are in Port_Group
POD_LSP=$(ovn-nbctl find Logical_Switch_Port external_ids:pod="true" external_ids:namespace=prod external_ids:pod_name=test-pod | grep name | awk '{print $3}')
ovn-nbctl get Port_Group prod ports | grep $POD_LSP
```

**Prevention**:
- Always name EgressFirewall `default`
- Verify namespace has primary network assigned before creating EgressFirewall
- Monitor `egressfirewall_count` metric

---

### Scenario 2: DNS Rule Not Resolving

**Symptoms**:
- EgressFirewall rule with `dnsName` doesn't match traffic
- Address_Set for DNS name not created
- Status shows error: "error with DNSNameResolver"

**Diagnosis**:
```bash
# 1. Check if DNSNameResolver feature is enabled
kubectl get crd dnsnameResolvers.k8s.ovn.org
# Expected: CRD exists

# 2. Check DNSNameResolver object for namespace
kubectl get dnsnameresolver -n prod
# Expected: DNSNameResolver with name matching DNS name

# 3. Check DNSNameResolver status
kubectl get dnsnameresolver -n prod <dns-name-hash> -o yaml
# Expected: status.resolvedNames with IP addresses

# 4. Check Address_Set in NBDB
ovn-nbctl find Address_Set external_ids:dns-name=www.example.com.
# Expected: Address_Set with resolved IPs

# 5. Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "DNSNameResolver"
```

**Common Causes**:
1. **DNSNameResolver feature disabled**: `--enable-dns-name-resolver=false`
2. **Invalid DNS name format**: Must end with `.` (FQDN)
3. **DNS resolution failure**: DNS server unreachable or name doesn't exist
4. **Address_Set creation failed**: NBDB transaction error

**Resolution**:
```bash
# Fix DNS name format (must end with dot)
kubectl edit egressfirewall -n prod default
# Change: dnsName: "www.example.com"
# To:     dnsName: "www.example.com."

# Enable DNSNameResolver feature (if disabled)
# Edit ovnkube-node DaemonSet, add flag: --enable-dns-name-resolver=true

# Test DNS resolution manually
kubectl run -n prod test-dns --image=busybox --rm -it -- nslookup www.example.com

# Check DNSNameResolver Controller logs (on cluster-manager)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep DNSNameResolver

# Manually create Address_Set (temporary workaround)
ovn-nbctl create Address_Set name=egress-firewall.prod.www.example.com.v4 addresses='["93.184.216.34"]'
```

**Prevention**:
- Always use FQDN format with trailing dot for DNS names
- Test DNS resolution before creating EgressFirewall
- Monitor DNSNameResolver CRD status

---

### Scenario 3: Cluster Subnet Traffic Blocked

**Symptoms**:
- Created EgressFirewall rule with CIDR that includes cluster subnet
- Internal pod-to-pod communication broken
- Services unreachable

**Diagnosis**:
```bash
# 1. Check EgressFirewall rules
kubectl get egressfirewall -n prod default -o yaml

# 2. Check if rule CIDR includes cluster subnet
# Example: Rule CIDR is 10.0.0.0/8, cluster subnet is 10.244.0.0/16

# 3. Verify ACL match includes cluster subnet exclusion
ovn-nbctl find ACL external_ids:name=prod external_ids:rule-idx="0"
# Expected: Match includes "&& ip4.dst != 10.244.0.0/16"

# 4. If exclusion missing, check controller logs for subnet detection
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "clusterSubnetIntersection"

# 5. Get cluster subnets for namespace's network
kubectl get network <primary-network> -o jsonpath='{.spec.subnets}'
```

**Common Causes**:
1. **Controller failed to detect cluster subnet intersection**: Bug in intersection logic
2. **ACL created without exclusion**: NBDB transaction applied partial match
3. **Multiple cluster subnets, only some excluded**: Controller missed some subnets

**Resolution**:
```bash
# Delete and re-create EgressFirewall to trigger re-calculation
kubectl delete egressfirewall -n prod default
kubectl apply -f egressfirewall.yaml

# Manually fix ACL match (temporary workaround)
# Get ACL UUID
ACL_UUID=$(ovn-nbctl find ACL external_ids:name=prod external_ids:rule-idx="0" | grep _uuid | awk '{print $3}')

# Update match to include exclusion
ovn-nbctl set ACL $ACL_UUID match="inport == @prod && (ip4.dst == 10.0.0.0/8 && ip4.dst != 10.244.0.0/16)"

# Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

**Prevention**:
- Avoid CIDR rules that overlap with cluster subnets
- Use more specific CIDR ranges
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
ovn-nbctl find ACL external_ids:name=prod external_ids:rule-idx="0"
# Expected: Match includes all node IPs

# 4. Check cache entry for hasNodeSelector flag
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "hasNodeSelector"

# 5. Check if node watch triggered reconciliation
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Syncing egress firewall.*due to node.*change"
```

**Common Causes**:
1. **Node controller not running**: Node watch not started
2. **Cache `hasNodeSelector` not set**: Bug in rule parsing
3. **Node IP annotation missing**: `k8s.ovn.org/host-cidrs` not present
4. **Node reconciliation failed**: Check controller logs for errors

**Resolution**:
```bash
# Trigger manual reconciliation by updating EgressFirewall
kubectl annotate egressfirewall -n prod default dummy=trigger --overwrite

# Check node host CIDRs annotation
kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/host-cidrs}'
# Expected: JSON array of IP addresses

# Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>

# Verify node watch is active
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Starting.*node.*controller"
```

**Prevention**:
- Ensure nodes have `k8s.ovn.org/host-cidrs` annotation
- Monitor node controller health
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

# 2. Count ACLs in NBDB for namespace
ovn-nbctl find ACL external_ids:owner-type=EgressFirewall external_ids:name=prod | grep -c "^_uuid"
# Expected: Same count as .spec.egress

# If counts don't match, find stale ACLs:
# 3. List all rule indices
ovn-nbctl find ACL external_ids:name=prod | grep rule-idx
# Expected: rule-idx="0", "1", "2" (no "3", "4", etc. if only 3 rules)

# 4. Check controller logs for stale ACL cleanup
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "deleting stale ACLs"
```

**Common Causes**:
1. **Stale ACL cleanup failed**: NBDB transaction error
2. **Controller didn't reconcile after rule deletion**: Cache prevented update
3. **Rule index not stored in ACL external IDs**: Old ACLs from previous version

**Resolution**:
```bash
# Delete stale ACLs manually
# Get ACL UUIDs with rule index >= current rule count
for uuid in $(ovn-nbctl find ACL external_ids:name=prod | grep -A1 'rule-idx="3"' | grep _uuid | awk '{print $3}'); do
    ovn-nbctl --if-exists remove Port_Group prod acls $uuid
    ovn-nbctl destroy ACL $uuid
done

# Trigger reconciliation
kubectl annotate egressfirewall -n prod default dummy=force --overwrite

# Restart controller to trigger full sync
kubectl delete pod -n ovn-kubernetes ovnkube-node-<node>
```

**Prevention**:
- Monitor ACL count per namespace
- Verify stale ACL cleanup in controller logs after rule deletion
- Run periodic NBDB cleanup

---

## Metrics & Observability

### Prometheus Metrics

The controller exposes egress firewall-specific metrics:

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_egressfirewall_count` | Gauge | - | Number of EgressFirewalls in cluster |
| `ovnkube_controller_egressfirewall_rule_count` | Gauge | - | Total number of egress firewall rules across all namespaces |

**Example Queries**:
```promql
# Total EgressFirewalls
ovnkube_controller_egressfirewall_count

# Total egress firewall rules
ovnkube_controller_egressfirewall_rule_count

# Average rules per EgressFirewall
ovnkube_controller_egressfirewall_rule_count / ovnkube_controller_egressfirewall_count
```

**Metrics Updates**:
```go
// On EgressFirewall creation
metrics.IncrementEgressFirewallCount()
numRules := uint32(len(ef.Spec.Egress))
metrics.UpdateEgressFirewallRuleCount(float64(numRules))

// On EgressFirewall deletion
numRules, _ := oc.ruleCounter.Load(key)
metrics.UpdateEgressFirewallRuleCount(float64(-numRules.(uint32)))
metrics.DecrementEgressFirewallCount()
```

### Common Metrics

**Work Queue Metrics** (inherited from controller framework):

| Metric | Labels | Description |
|--------|--------|-------------|
| `workqueue_depth` | `name="egress-firewall"` | Current number of EgressFirewalls queued |
| `workqueue_depth` | `name="egress-firewall-node"` | Current number of node events queued |
| `workqueue_adds_total` | `name` | Total number of events added to queue |
| `workqueue_retries_total` | `name` | Total number of reconciliation retries |

### Logs

**Key Log Messages**:

| Log Level | Message Pattern | Meaning |
|-----------|-----------------|---------|
| `V(3)` | `Syncing node %q for egress firewall` | Node event triggered reconciliation check |
| `V(4)` | `Unable to decrement egress firewall rule count, cache miss for key: %s` | Metrics cache inconsistency (non-critical) |
| `V(5)` | `Syncing EgressFirewall %s` | Starting reconciliation |
| `V(5)` | `Skipping egress firewall %s/%s: primary network not ready` | Namespace network not assigned yet |
| `Info` | `Adding egressFirewall %s in namespace %s` | EgressFirewall created |
| `Info` | `Removing egress firewall %s` | EgressFirewall deleted |
| `Info` | `Syncing egress firewall %s due to node %q change` | Node event triggered specific EgressFirewall reconciliation |
| `Warning` | `Egress Firewall rule: %#v has no destination...ignoring` | Invalid rule (no CIDR, DNS, or node selector) |
| `Warning` | `Found multiple port groups associated with the same ACL %q` | Unexpected state during cleanup |
| `Error` | `cannot create EgressFirewall Rule to destination %s for namespace %s` | Rule validation failed |
| `Error` | `error with DNSNameResolver` | DNS resolution failed |

**Log Query Examples**:
```bash
# Check for reconciliation errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep -i "error.*egress.*firewall"

# Check for DNS resolution issues
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "DNSNameResolver"

# Check for node-triggered reconciliations
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "due to node.*change"

# Check for stale ACL cleanup
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "deleting stale ACLs"
```

### Events

The controller does **not** emit Kubernetes events directly. However, EgressFirewall **status** is updated:

```bash
kubectl get egressfirewall -n prod default -o yaml

# Example status:
# status:
#   status: "EgressFirewall Rules applied"
#   messages: []

# Error example:
# status:
#   status: ""
#   messages:
#   - "cannot create EgressFirewall Rule to destination 10.0.0.0/33: invalid CIDR"
```

### Health Checks

**Readiness**:
- Controller has no explicit readiness probe
- Considered ready when EgressFirewall informer cache is synced
- Check via controller startup logs:
  ```
  I0417 10:00:00.123456 1 egressfirewall.go:374] Starting EgressFirewall controller
  I0417 10:00:01.234567 1 egressfirewall.go:380] EgressFirewall controller started
  ```

**Liveness**:
- No explicit liveness probe
- If controller crashes, ovnkube-controller container restarts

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
ovn-nbctl find ACL external_ids:owner-type=EgressFirewall external_ids:name=default
# Expected: At least one ACL

# Clean up
kubectl delete egressfirewall -n default default
```

---

## Performance

### Resource Requirements

**CPU Usage**:
- **Idle**: 1-5 mCPU (no EgressFirewall churn)
- **Steady State**: 5-10 mCPU (occasional rule updates)
- **Peak**: 50-200 mCPU (EgressFirewall creation with many rules, DNS resolution)

**Memory Usage**:
- **Baseline**: 20-50 MB (controller overhead)
- **Per EgressFirewall**: 500KB-2MB (cache entry, rule parsing)
- **Per DNS Rule**: 1-5 MB (Address_Set, DNSNameResolver integration)
- **Typical Cluster** (20 namespaces with EgressFirewalls, 100 total rules): 100-150 MB

**NBDB Impact**:
- **Per EgressFirewall**: N ACLs (N = number of rules)
- **Per DNS Rule**: 2 Address_Sets (IPv4 + IPv6)
- **Example**: Namespace with 10 rules (5 CIDR, 3 DNS, 2 node selector) → 10 ACLs + 6 Address_Sets

### Latency

**Reconciliation Times**:

| Operation | Typical Latency | Worst Case |
|-----------|-----------------|------------|
| EgressFirewall Create (5 CIDR rules) | 50-200ms | 1s |
| EgressFirewall Create (5 DNS rules) | 200-1000ms | 5s (DNS resolution time) |
| EgressFirewall Update (add 1 rule) | 50-200ms | 1s |
| EgressFirewall Delete | 100-500ms | 2s (cleanup ACLs + Address_Sets) |
| Node Event (with node selector rules) | 100-500ms per affected EgressFirewall | 2s |

**Factors Affecting Latency**:
- Number of rules (more rules = more ACLs to create)
- DNS resolution time (depends on DNS server latency)
- Number of nodes matching node selector
- NBDB transaction time (network latency, NBDB load)

### Throughput

**Event Processing Rate**:

| Event Type | Max Rate (events/sec) | Bottleneck |
|------------|----------------------|------------|
| EgressFirewall Create/Update | 10-20/s | NBDB transactions, DNS resolution |
| Node Update | 50-100/s | EgressFirewall reconciliation for node selector rules |

**Scalability Limits**:

| Metric | Limit | Reason |
|--------|-------|--------|
| EgressFirewalls per cluster | 1000-2000 | One per namespace, NBDB ACL count |
| Rules per EgressFirewall | 8000 (hard limit) | Priority range (10000-2000) |
| DNS rules per cluster | 500-1000 | DNSNameResolver overhead, Address_Set count |
| Node selector rules per cluster | 100-200 | Node watch event amplification |

### Optimization Strategies

**1. Cache-Based Reconciliation**

Skip reconciliation if nothing relevant changed:

```go
// Compare cache entries to detect changes
if entriesEqual(existingEntry, newEntry) && !existingEntry.hasNodeSelector {
    return nil  // No changes, skip NBDB operations
}
```

**2. Batch ACL Operations**

All ACL operations are batched into a single NBDB transaction:

```go
var ops []ovsdb.Operation
for _, rule := range ef.egressRules {
    ops, err = libovsdbops.CreateOrUpdateACLsOps(oc.nbClient, ops, acl)
    ops, err = libovsdbops.AddACLsToPortGroupOps(oc.nbClient, ops, pgName, acl)
}
_, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)
```

**3. Cluster Subnet Intersection Pre-Calculation**

Cluster subnet exclusion is calculated once during rule parsing:

```go
// Store intersection info in matchTarget
clusterSubnetIntersection []*net.IPNet

// ACL match generation uses pre-calculated intersection
for _, clusterSubnet := range target.clusterSubnetIntersection {
    l3Match += fmt.Sprintf(" && ip4.dst != %s", clusterSubnet.String())
}
```

**4. Node Selector Optimization**

Only reconcile EgressFirewalls that have node selector rules on node events:

```go
for _, namespace := range efNamespaces {
    entry, ok := oc.cache.Load(namespace)
    if ok && entry.hasNodeSelector {
        // Only reconcile EgressFirewalls with hasNodeSelector=true
        oc.controller.Reconcile(namespace + "/default")
    }
}
```

---

## Interconnect Mode Specifics

### Database Scope

**NBDB Access**: Local zone NBDB (per-node standalone database)

Each zone controller creates/updates ACLs in its **local NBDB**. ACLs are attached to namespace Port_Groups, which contain only LSPs from the local zone.

**Example**:
```
Zone A (Node 1):
  - Pod web-1 (10.244.0.5) in namespace "prod"
  - Namespace Port_Group "prod" contains web-1's LSP (zone-local)
  - EgressFirewall ACL attached to "prod" Port_Group
  - ACL match: inport == @prod && (ip4.dst == 0.0.0.0/0)

Zone B (Node 2):
  - Pod web-2 (10.244.1.10) in namespace "prod"
  - Namespace Port_Group "prod" contains web-2's LSP (zone-local)
  - EgressFirewall ACL attached to "prod" Port_Group (same ACLs as Zone A)
  - ACL match: inport == @prod && (ip4.dst == 0.0.0.0/0)
```

**Address_Sets** (for DNS rules): Created in **local NBDB** but synchronized by DNSNameResolver controller across all zones.

### Cross-Zone Communication

EgressFirewall ACLs apply to **egress traffic only** (pod → external destination), not cross-zone pod-to-pod traffic.

**Intra-Zone Egress** (Pod in Zone A → External):
```
1. Packet originates from web-1 (10.244.0.5) in Zone A
2. OVN evaluates ACLs on web-1's LSP (Zone A NBDB)
3. EgressFirewall ACL matches: inport == @prod && ip4.dst == <external-ip>
4. Action: allow or drop
5. If allowed, packet forwarded to gateway router → external
```

**Inter-Zone Pod Traffic** (Pod in Zone A → Pod in Zone B):
```
1. Packet from web-1 (10.244.0.5) to web-2 (10.244.1.10)
2. Destination 10.244.1.10 is in cluster subnet (10.244.0.0/16)
3. EgressFirewall ACL match includes cluster subnet exclusion: "... && ip4.dst != 10.244.0.0/16"
4. ACL does NOT match (cluster subnet excluded)
5. Traffic proceeds without EgressFirewall filtering
```

**Key Point**: Cluster subnet exclusion ensures EgressFirewall never filters internal cluster traffic, regardless of zone boundaries.

### NBDB Operations

**ACL Operations**:
```go
// Create/Update ACLs
ops, err = libovsdbops.CreateOrUpdateACLsOps(oc.nbClient, ops, oc.GetSamplingConfig(), egressFirewallACL)

// Attach ACL to namespace Port_Group
ops, err = libovsdbops.AddACLsToPortGroupOps(oc.nbClient, ops, pgName, egressFirewallACL)

// Execute transaction
_, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)
```

**Address_Set Operations** (for DNS rules):
```go
// DNSNameResolver creates Address_Sets via DNSNameResolver Controller (cluster-manager)
// EgressFirewall controller just references them by name in ACL match
match = fmt.Sprintf("inport == @%s && (ip4.dst == $%s)", pgName, addressSetName)
```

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
    pgName            string  // Namespace Port_Group name
    hasNodeSelector   bool    // True if any rule has node selector
    subnetsKey        string  // Cluster subnets hash
    efResourceVersion string  // EgressFirewall resourceVersion
    logHash           string  // ACL logging levels hash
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

**sync** (Main Reconciliation Entry Point):
```go
func (oc *EFController) sync(key string) error {
    namespace, efName, err := cache.SplitMetaNamespaceKey(key)
    oc.cache.LockKey(namespace)
    defer oc.cache.UnlockKey(namespace)

    existingEntry, _ := oc.cache.Load(namespace)
    var newEntry *cacheEntry

    ef, err := oc.efLister.EgressFirewalls(namespace).Get(efName)
    if err != nil {
        // Deletion path
        if existingEntry != nil {
            err = oc.deleteEgressFirewall(namespace, existingEntry.pgName)
            oc.cache.Delete(namespace)
        }
        return nil
    }

    // Build new cache entry
    activeNetwork, err := oc.networkManager.GetActiveNetworkForNamespace(namespace)
    aclLoggingLevels, err := oc.getNamespaceACLLogging(namespace)
    newEntry = &cacheEntry{
        pgName:            getNamespacePortGroupName(namespace, activeNetwork),
        subnetsKey:        subnetsKeyForNetInfo(activeNetwork),
        efResourceVersion: ef.ResourceVersion,
        logHash:           aclLogHash(aclLoggingLevels),
    }

    // Skip if nothing changed
    if entriesEqual(existingEntry, newEntry) && !existingEntry.hasNodeSelector {
        return nil
    }

    // Apply EgressFirewall
    err = oc.addEgressFirewall(ef, newEntry)
    oc.cache.Store(namespace, newEntry)

    // Cleanup stale ACLs
    err = oc.deleteStaleACLs(namespace, ef, newEntry.pgName)

    return err
}
```

**addEgressFirewall** (Apply EgressFirewall):
```go
func (oc *EFController) addEgressFirewall(egressFirewall *egressfirewallapi.EgressFirewall, c *cacheEntry) error {
    // Parse and validate rules
    ef, err := oc.buildEgressFirewallConstruct(egressFirewall, c)

    // Get ACL logging configuration
    aclLoggingLevels, err := oc.getNamespaceACLLogging(ef.namespace)

    // Create ACLs
    err = oc.addEgressFirewallRules(ef, c.pgName, aclLoggingLevels)

    return err
}
```

**updateEgressFirewallForNode** (Node Event Handler):
```go
func (oc *EFController) updateEgressFirewallForNode(nodeName string) error {
    efNamespaces := oc.cache.GetKeys()

    for _, namespace := range efNamespaces {
        entry, ok := oc.cache.Load(namespace)
        if ok && entry.hasNodeSelector {
            // Reconcile EgressFirewall
            oc.controller.Reconcile(namespace + "/default")
        }
    }

    return nil
}
```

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
| `dnsName` | `string` | No | Fully qualified domain name (must end with `.`). |
| `nodeSelector` | `metav1.LabelSelector` | No | Node label selector (matches node host addresses). |

**EgressFirewallPort**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `protocol` | `string` | Yes | `TCP`, `UDP`, or `SCTP`. |
| `port` | `int32` | Yes | Port number (1-65535). |

**EgressFirewallStatus**:

| Field | Type | Description |
|-------|------|-------------|
| `status` | `string` | `"EgressFirewall Rules applied"` or error message. |
| `messages` | `[]string` | List of error/warning messages. |

**Example YAML**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: prod
spec:
  egress:
  # Allow internal cluster traffic
  - type: Allow
    to:
      cidrSelector: 10.0.0.0/8

  # Allow HTTPS to GitHub API
  - type: Allow
    to:
      dnsName: api.github.com.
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
- **Default Network Controller** (Tier 2): Creates namespace Port_Groups
- **DNSNameResolver Controller** (Tier 1): Resolves DNS names, creates Address_Sets

**Peer Controllers** (Zone-Level):
- **Network Policy Controller**: Namespace-scoped pod egress filtering (higher priority than EgressFirewall)
- **Admin Network Policy Controller**: Cluster-scoped egress filtering (higher priority than EgressFirewall)

**Downstream Dependencies**:
- None (terminal controller)

### Architecture Documents

- **C3 Component Diagram**: [ovn-controller.md](../../architecture/c4/components/ovn-controller.md)
- **C2 Container Diagram**: [container.md](../../architecture/c4/container.md)
- **Architecture Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

**OVN-Kubernetes Documentation**:
- [Egress Firewall](https://github.com/ovn-org/ovn-kubernetes/../features/egress-firewall.md)
- [DNS Name Resolver](https://github.com/ovn-org/ovn-kubernetes/../design/egress-firewall-dns.md)

**OVN Documentation**:
- [OVN ACL](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#ACL_TABLE)
- [OVN Port_Group](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Port_Group_TABLE)
- [OVN Address_Set](https://man7.org/linux/man-pages/man5/ovn-nb.5.html#Address_Set_TABLE)

**Related Resources**:
- [OVN-Kubernetes Egress Firewall Examples](https://github.com/ovn-org/ovn-kubernetes/tree/master/docs/features)
- [Kubernetes Network Policy SIG](https://github.com/kubernetes/community/tree/master/sig-network)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Egress Firewall controller documentation (Phase 2, Week 7-8) |

---

**Next Controller**: Network QoS Controller (DSCP marking and bandwidth shaping)
