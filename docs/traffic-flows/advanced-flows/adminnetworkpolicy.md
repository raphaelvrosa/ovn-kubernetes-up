# AdminNetworkPolicy Traffic Flow

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document AdminNetworkPolicy enforcement and ACL generation

---

## Overview

AdminNetworkPolicy (ANP) provides cluster-wide network policy enforcement with more granular control than standard NetworkPolicy. ANP is evaluated before NetworkPolicy and supports priority-based rule ordering, allowing administrators to enforce security policies that cannot be overridden by namespace-level NetworkPolicy.

**Key Concepts**:
- **Cluster-Scoped**: ANP applies cluster-wide (not namespace-scoped)
- **Priority-Based**: Multiple ANPs evaluated in priority order (0-99, lower = higher priority)
- **Actions**: Pass, Deny, Allow (Pass continues to next ANP, Deny/Allow terminates)
- **Baseline**: BaselineAdminNetworkPolicy provides default-deny after all ANPs
- **Advanced Selectors**: Pod selectors, namespace selectors, node selectors

---

## AdminNetworkPolicy Custom Resource

**Example AdminNetworkPolicy CR**:

```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: cluster-security-policy
spec:
  # Priority (0-99, lower number = higher priority)
  priority: 10

  # Subject: pods this policy applies to
  subject:
    namespaces:
      matchLabels:
        environment: production

  # Ingress rules
  ingress:
  # Rule 1: Allow from monitoring namespace (high priority)
  - name: allow-monitoring
    action: Allow
    from:
    - namespaces:
        matchLabels:
          role: monitoring
    ports:
    - portNumber:
        protocol: TCP
        port: 9090

  # Rule 2: Deny from untrusted zones
  - name: deny-untrusted
    action: Deny
    from:
    - namespaces:
        matchLabels:
          trust-level: untrusted

  # Rule 3: Pass to NetworkPolicy for same-namespace traffic
  - name: pass-same-namespace
    action: Pass
    from:
    - namespaces:
        matchLabels:
          environment: production

  # Egress rules
  egress:
  # Rule 1: Allow to DNS
  - name: allow-dns
    action: Allow
    to:
    - namespaces:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
    ports:
    - portNumber:
        protocol: UDP
        port: 53

  # Rule 2: Deny to external (internet)
  - name: deny-external
    action: Deny
    to:
    - networks:
      - 0.0.0.0/0
```

**Spec Fields**:
- **priority**: 0-99 (lower number = higher priority, evaluated first)
- **subject**: Pods/namespaces this policy applies to
- **ingress**: Ingress rules (who can connect to subject pods)
- **egress**: Egress rules (where subject pods can connect)

**Rule Actions**:
- **Allow**: Explicitly allow traffic (terminates evaluation)
- **Deny**: Explicitly deny traffic (terminates evaluation)
- **Pass**: Pass to next ANP or NetworkPolicy (continues evaluation)

---

## BaselineAdminNetworkPolicy

**Baseline provides default behavior** after all ANPs evaluated:

```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: BaselineAdminNetworkPolicy
metadata:
  name: default-baseline
spec:
  # Subject: all pods
  subject:
    namespaces: {}  # Empty = all namespaces

  # Ingress baseline
  ingress:
  # Default: deny all ingress not explicitly allowed
  - name: default-deny
    action: Deny
    from:
    - namespaces: {}

  # Egress baseline
  egress:
  # Default: allow all egress
  - name: default-allow
    action: Allow
    to:
    - networks:
      - 0.0.0.0/0
```

**Baseline is evaluated last** (after all ANPs with priority 0-99).

---

## Policy Evaluation Order

**Full evaluation chain**:

```
Packet arrives
  ↓
1. AdminNetworkPolicy (priority 0)
     Action: Pass → Continue
  ↓
2. AdminNetworkPolicy (priority 10)
     Action: Allow → ALLOW (terminate)
  ↓
(If all ANPs Pass or no match)
  ↓
3. NetworkPolicy (namespace-level)
     Match: Allow → ALLOW
     No match: Continue
  ↓
4. BaselineAdminNetworkPolicy
     Action: Deny → DENY (terminate)
```

**Example evaluation**:

```
Packet: monitoring-pod → production-pod:9090

Step 1: ANP priority=10 (cluster-security-policy)
  Rule: allow-monitoring
  Match: from monitoring namespace, to port 9090
  Action: Allow → ALLOW (terminate)

Result: Traffic allowed (NetworkPolicy not evaluated)
```

```
Packet: untrusted-pod → production-pod:8080

Step 1: ANP priority=10 (cluster-security-policy)
  Rule: deny-untrusted
  Match: from untrusted namespace
  Action: Deny → DENY (terminate)

Result: Traffic denied (NetworkPolicy not evaluated)
```

```
Packet: production-pod-1 → production-pod-2:8080

Step 1: ANP priority=10 (cluster-security-policy)
  Rule: pass-same-namespace
  Match: from production namespace
  Action: Pass → Continue

Step 2: NetworkPolicy (namespace-level)
  Match: Allow same-namespace → ALLOW

Result: Traffic allowed (via NetworkPolicy)
```

---

## OVN ACL Generation

### ACL Priority Mapping

**AdminNetworkPolicy priority → OVN ACL priority**:

**Formula**: `OVN ACL Priority = 30000 - (ANP Priority × 100)`

```
ANP priority 0  → OVN ACL priority 30000 (highest)
ANP priority 10 → OVN ACL priority 29000
ANP priority 50 → OVN ACL priority 25000
ANP priority 99 → OVN ACL priority 20100 (lowest ANP priority)
NetworkPolicy   → OVN ACL priority 1000-2000
Baseline ANP    → OVN ACL priority 1750-1651 (tier 3)
```

**Note**: Verified against OVN-Kubernetes 0.9.x with OVN 26.03. Priority constants defined in `go-controller/pkg/ovn/controller/admin_network_policy/types.go`.

**Rule ordering within the same ANP**: each ANP owns a block of 100 OVN priorities (`ANPMaxRulesPerObject`). The rule at index `i` gets `ovnPriority - i`, so the first rule has the highest priority. Ingress and egress rules are numbered independently (both start at the ANP's base priority); they do not collide because they are evaluated in different pipelines.

```go
// go-controller/pkg/ovn/controller/admin_network_policy/types.go
func newAdminNetworkPolicyState(raw *anpapi.AdminNetworkPolicy) (*adminNetworkPolicyState, error) {
    anp := &adminNetworkPolicyState{
        name:         raw.Name,
        anpPriority:  raw.Spec.Priority,
        ovnPriority:  (ANPFlowStartPriority - raw.Spec.Priority*ANPMaxRulesPerObject),
        ingressRules: make([]*gressRule, 0),
        egressRules:  make([]*gressRule, 0),
    }
    // ...
    for i, rule := range raw.Spec.Ingress {
        anpRule, err := newAdminNetworkPolicyIngressRule(rule, int32(i), anp.ovnPriority-int32(i))
        // ...
        anp.ingressRules = append(anp.ingressRules, anpRule)
    }
    for i, rule := range raw.Spec.Egress {
        anpRule, err := newAdminNetworkPolicyEgressRule(rule, int32(i), anp.ovnPriority-int32(i))
        // ...
        anp.egressRules = append(anp.egressRules, anpRule)
    }
    // ...
}
```

### ACL Generation Example

`ensureAdminNetworkPolicy` (`admin_network_policy.go`) builds the desired state in three steps (subject pods → port group ports, rule peers → address sets, rules → ACLs) and then creates or updates everything in NBDB. Each rule is converted by `convertANPRuleToACL`:

```go
// go-controller/pkg/ovn/controller/admin_network_policy/admin_network_policy.go
// convertANPRuleToACL takes the given gressRule and converts it into an ACL(0 ports rule) or
// multiple ACLs(ports are set) and returns those ACLs for a given gressRule
func (c *Controller) convertANPRuleToACL(rule *gressRule, pgName, anpName string, aclLoggingParams *libovsdbutil.ACLLoggingLevels, isBanp bool) []*nbdb.ACL {
    // create match based on direction and address-set name
    asIndex := GetANPPeerAddrSetDbIDs(anpName, rule.gressPrefix, fmt.Sprintf("%d", rule.gressIndex), c.controllerName, isBanp)
    l3Match := constructMatchFromAddressSet(rule.gressPrefix, asIndex)
    // create match based on rule type (ingress/egress) and port-group
    lportMatch := libovsdbutil.GetACLMatch(pgName, "", libovsdbutil.ACLDirection(rule.gressPrefix))
    // ...
    for protocol, l4Match := range libovsdbutil.GetL4MatchesFromNetworkPolicyPorts(rule.ports) {
        if l4Match == libovsdbutil.UnspecifiedL4Match {
            // ...
            match = fmt.Sprintf("%s && %s", lportMatch, l3Match)
        } else {
            match = fmt.Sprintf("%s && %s && %s", lportMatch, l3Match, l4Match)
        }
        acl := libovsdbutil.BuildANPACL(
            getANPRuleACLDbIDs(anpName, rule.gressPrefix, fmt.Sprintf("%d", rule.gressIndex), protocol, c.controllerName, isBanp),
            int(rule.priority),
            match,
            rule.action,
            libovsdbutil.ACLDirectionToACLPipeline(libovsdbutil.ACLDirection(rule.gressPrefix)),
            aclLoggingParams,
        )
        acls = append(acls, acl)
    }
    // ... one more ACL per protocol for named ports, if any

    return acls
}
```

A rule without ports produces one ACL; a rule with ports produces one ACL per protocol. `BuildANPACL` sets the tier from the ACL type (`GetACLTier`): tier 1 for ANP, tier 3 for BANP; NetworkPolicy ACLs are in tier 2.

**Generated ACLs** (for ANP priority=10 with 3 ingress rules; `<pg>` is the hashed ANP port group name, `$<as-N>` the hashed peer address set of rule N):

```bash
# ACL for allow-monitoring (rule index 0)
Priority: 29000
Direction: to-lport
Match: "outport == @<pg> && ((ip4.src == $<as-0>)) && tcp && tcp.dst==9090"
Action: allow-related
Tier: 1

# ACL for deny-untrusted (rule index 1)
Priority: 28999
Direction: to-lport
Match: "outport == @<pg> && ((ip4.src == $<as-1>))"
Action: drop
Tier: 1

# ACL for pass-same-namespace (rule index 2)
Priority: 28998
Direction: to-lport
Match: "outport == @<pg> && ((ip4.src == $<as-2>))"
Action: pass  # skip the remaining tier-1 ACLs, continue with NetworkPolicy (tier 2)
Tier: 1
```

---

## ACL Match Expression Building

### Subject Matching

**One port group per ANP holds the subject pods**. Its name is a hash of the ANP's DB IDs, not a readable string:

```go
// go-controller/pkg/ovn/controller/admin_network_policy/utils.go
func GetANPPortGroupDbIDs(anpName string, isBanp bool, controller string) *libovsdbops.DbObjectIDs {
    idsType := libovsdbops.PortGroupAdminNetworkPolicy
    if isBanp {
        idsType = libovsdbops.PortGroupBaselineAdminNetworkPolicy
    }
    return libovsdbops.NewDbObjectIDs(idsType, controller,
        map[libovsdbops.ExternalIDKey]string{
            libovsdbops.ObjectNameKey: anpName,
        })
}

func (c *Controller) getANPPortGroupName(anpName string, isBanp bool) string {
    return libovsdbutil.GetPortGroupName(GetANPPortGroupDbIDs(anpName, isBanp, c.controllerName))
}
```

The ports are computed by `convertANPSubjectToLSPs`, which lists the namespaces and pods selected by the subject and collects the logical switch ports of the selected pods that are local to this zone. The port group, the ACLs and the peer address sets are created in one transaction by `createNewANP`.

In the ACL the subject is matched with `GetACLMatch`: `outport == @<pg>` for ingress rules (traffic delivered *to* the subject) and `inport == @<pg>` for egress rules (traffic sent *from* the subject).

### Ingress Rule Matching

**Peers are matched by IP address through an address set, not through peer port groups**. `expandANPRulePeers` resolves each rule's peers (namespaces, pods, and for egress rules also nodes and CIDRs) to IP addresses, which are stored in one address set per rule (`GetANPPeerAddrSetDbIDs`). The L3 part of the match is then:

```go
// go-controller/pkg/ovn/controller/admin_network_policy/utils.go
// constructMatchFromAddressSet returns the L3Match for an ACL constructed from a gressRule
func constructMatchFromAddressSet(gressPrefix string, addrSetIndex *libovsdbops.DbObjectIDs) string {
    hashedAddressSetNameIPv4, hashedAddressSetNameIPv6 := addressset.GetHashNamesForAS(addrSetIndex)
    var match string
    direction := getDirectionFromGressPrefix(gressPrefix)

    switch {
    case config.IPv4Mode && config.IPv6Mode:
        match = fmt.Sprintf("(ip4.%s == $%s || ip6.%s == $%s)", direction, hashedAddressSetNameIPv4, direction, hashedAddressSetNameIPv6)
    case config.IPv4Mode:
        match = fmt.Sprintf("(ip4.%s == $%s)", direction, hashedAddressSetNameIPv4)
    case config.IPv6Mode:
        match = fmt.Sprintf("(ip6.%s == $%s)", direction, hashedAddressSetNameIPv6)
    }

    return fmt.Sprintf("(%s)", match)
}
```

`direction` is `src` for ingress rules and `dst` for egress rules. Port matches come from `libovsdbutil.GetL4MatchesFromNetworkPolicyPorts`.

**Example match expressions** (IPv4 single-stack):

```
allow-monitoring rule:
  "outport == @<pg> && ((ip4.src == $<as-0>)) && tcp && tcp.dst==9090"

deny-untrusted rule:
  "outport == @<pg> && ((ip4.src == $<as-1>))"

pass-same-namespace rule:
  "outport == @<pg> && ((ip4.src == $<as-2>))"
```

---

## Action Mapping

### ANP Actions to OVN ACL Actions

```go
// go-controller/pkg/ovn/controller/admin_network_policy/utils.go
// GetACLActionForANPRule returns the corresponding OVN ACL action for a given ANP rule action
func GetACLActionForANPRule(action anpapi.AdminNetworkPolicyRuleAction) string {
    var ovnACLAction string
    switch action {
    case anpapi.AdminNetworkPolicyRuleActionAllow:
        ovnACLAction = nbdb.ACLActionAllowRelated
    case anpapi.AdminNetworkPolicyRuleActionDeny:
        ovnACLAction = nbdb.ACLActionDrop
    case anpapi.AdminNetworkPolicyRuleActionPass:
        ovnACLAction = nbdb.ACLActionPass
    default:
        panic(fmt.Sprintf("Failed to build ANP ACL: unknown acl action %s", action))
    }
    return ovnACLAction
}
```

BANP rules use `GetACLActionForBANPRule`, which only knows Allow and Deny.

**Action semantics**:

| ANP Action | OVN ACL Action | Behavior |
|------------|----------------|----------|
| **Allow** | `allow-related` | Allow traffic + related connections (e.g., return traffic) |
| **Deny** | `drop` | Drop traffic (no ICMP unreachable) |
| **Pass** | `pass` | Stop evaluating this tier and continue with the next tier |

**Pass action implementation**:
- `pass`: OVN skips the remaining ACLs of the current tier (tier 1, ANP)
- ACLs in the following tiers are still evaluated: NetworkPolicy (tier 2), then BANP (tier 3)
- If nothing matches in the later tiers, the traffic is allowed (OVN's default when no ACL matches)

---

## NBDB State

### ACLs for AdminNetworkPolicy

```bash
# Show ACLs for AdminNetworkPolicy
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL external_ids:\"k8s.ovn.org/owner-type\"=AdminNetworkPolicy external_ids:\"k8s.ovn.org/name\"=cluster-security-policy

# ACL 1: allow-monitoring
_uuid               : anp-acl1-uuid
action              : allow-related
direction           : to-lport
match               : "outport == @<pg> && ((ip4.src == $<as-0>)) && tcp && tcp.dst==9090"
priority            : 29000
tier                : 1

# ACL 2: deny-untrusted
_uuid               : anp-acl2-uuid
action              : drop
direction           : to-lport
match               : "outport == @<pg> && ((ip4.src == $<as-1>))"
priority            : 28999
tier                : 1

# ACL 3: pass-same-namespace
_uuid               : anp-acl3-uuid
action              : pass
direction           : to-lport
match               : "outport == @<pg> && ((ip4.src == $<as-2>))"
priority            : 28998
tier                : 1
```

### Port Group and Address Sets

```bash
# Subject port group of the ANP (name is a hash)
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find port_group external_ids:\"k8s.ovn.org/owner-type\"=AdminNetworkPolicy external_ids:\"k8s.ovn.org/name\"=cluster-security-policy

# Peer address sets of the ANP (one per rule and IP family)
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find address_set external_ids:\"k8s.ovn.org/owner-type\"=AdminNetworkPolicy external_ids:\"k8s.ovn.org/name\"=cluster-security-policy
```

The port group only contains the subject pods that are local to this zone; the address sets contain the IPs of all peers regardless of zone.

---

## SBDB Logical Flows

### Ingress ACL Flows

```bash
# Show logical flows for ANP ACLs
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep "ls_out_acl_eval" | grep "<pg>"

# Ingress ANP rules are to-lport ACLs, so they are evaluated in the switch egress
# pipeline (ls_out_acl_eval). Table numbers and exact actions depend on the OVN version.
# Logical flow priority = NBDB ACL priority + 1000.

# allow-monitoring (ACL priority 29000)
priority=30000, match=(... outport == @<pg> && ((ip4.src == $<as-0>)) && tcp && tcp.dst==9090)  # allow-related

# deny-untrusted (ACL priority 28999)
priority=29999, match=(... outport == @<pg> && ((ip4.src == $<as-1>)))  # drop

# pass-same-namespace (ACL priority 28998)
priority=29998, match=(... outport == @<pg> && ((ip4.src == $<as-2>)))  # pass: go on to the next tier
```

**Flow Priority Order**:
```
Tier 1: ANP rules      (ACL priority 30000 for ANP priority 0, 29000-28901 for ANP priority 10, ...)
Tier 2: NetworkPolicy  (evaluated only if no tier-1 ACL gave a verdict, or after a pass)
Tier 3: Baseline ANP   (ACL priority 1750-1651)
Tiers are evaluated in order; priorities only order ACLs within a tier.
```

---

## Packet Flow with AdminNetworkPolicy

### Scenario: Monitoring Pod → Production Pod

**Monitoring pod connects to production pod on port 9090**:

```bash
# From monitoring pod
kubectl exec -n monitoring prometheus -- curl http://production-pod:9090/metrics
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | ACL Evaluation | Result |
|------|-------|------------|------------|----------------|--------|
| 1 | Monitoring pod | 10.128.0.5:54321 | 10.128.1.10:9090 | - | Packet sent |
| 2 | Node switch (ingress) | 10.128.0.5:54321 | 10.128.1.10:9090 | - | Port security |
| 3 | Node switch (ACL table) | 10.128.0.5:54321 | 10.128.1.10:9090 | **Evaluate ANP** | - |
| 4 | ANP ACL priority=29000 | 10.128.0.5:54321 | 10.128.1.10:9090 | **Match allow-monitoring** | **Allow** |
| 5 | Node switch (routing) | 10.128.0.5:54321 | 10.128.1.10:9090 | - | Route to dest |
| 6 | Production pod | 10.128.0.5:54321 | 10.128.1.10:9090 | - | Receive |

**Key Observations**:
- **Step 4**: ANP rule matched (allow-monitoring, ACL priority 29000)
- **Action: Allow**: Traffic allowed, evaluation terminates
- **NetworkPolicy skipped**: ANP Allow terminates evaluation chain

### Scenario: Untrusted Pod → Production Pod (Denied)

**Untrusted pod tries to connect**:

```bash
# From untrusted pod
kubectl exec -n untrusted untrusted-pod -- curl http://production-pod:8080
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | ACL Evaluation | Result |
|------|-------|------------|------------|----------------|--------|
| 1 | Untrusted pod | 10.128.2.5:54321 | 10.128.1.10:8080 | - | Packet sent |
| 2 | Node switch (ACL table) | 10.128.2.5:54321 | 10.128.1.10:8080 | **Evaluate ANP** | - |
| 3 | ANP ACL priority=28999 | 10.128.2.5:54321 | 10.128.1.10:8080 | **Match deny-untrusted** | **Drop** |
| 4 | - | - | - | **Packet dropped** | **Connection fails** |

**Key Observations**:
- **Step 3**: ANP rule matched (deny-untrusted, ACL priority 28999)
- **Action: Deny**: Traffic dropped
- **Connection fails**: Client sees timeout

### Scenario: Same-Namespace Traffic (Pass to NetworkPolicy)

**Production pod-1 → Production pod-2**:

```bash
# From production pod
kubectl exec -n production pod-1 -- curl http://pod-2:8080
```

**Packet Flow Table**:

| Step | Where | ACL Evaluation | Result |
|------|-------|----------------|--------|
| 1 | Node switch (ACL) | **ANP ACL priority=28998 (pass-same-namespace)** | **Pass** (continue) |
| 2 | Node switch (ACL) | **NetworkPolicy (namespace-level)** | Match: Allow |
| 3 | Node switch (routing) | - | Route to pod-2 |

**Key Observations**:
- **Step 1**: ANP Pass action → evaluation continues
- **Step 2**: NetworkPolicy evaluated and allows traffic
- **Action: Pass** allows multi-tier policy enforcement

---

## Baseline AdminNetworkPolicy

### Default Deny with Baseline

**Baseline provides default-deny** for traffic not explicitly allowed:

```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: BaselineAdminNetworkPolicy
metadata:
  name: default-baseline
spec:
  subject:
    namespaces: {}  # All namespaces

  ingress:
  - name: default-deny-ingress
    action: Deny
    from:
    - namespaces: {}
```

**NBDB ACL**:

```bash
# Baseline ACL (low priority)
priority: 500
match: "inport == @all_pods"
action: drop
```

**Evaluation**:
```
If no ANP or NetworkPolicy allows traffic:
  ↓
Baseline ANP (priority=500): Deny
  ↓
Traffic dropped
```

---

## Verification Commands

### Check AdminNetworkPolicy

```bash
# List AdminNetworkPolicies
kubectl get adminnetworkpolicy

# Show ANP details
kubectl get adminnetworkpolicy cluster-security-policy -o yaml

# Check priority
kubectl get adminnetworkpolicy -o custom-columns=NAME:.metadata.name,PRIORITY:.spec.priority
```

### Check ACLs in NBDB

```bash
# List ACLs for ANP
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL external_ids:\"k8s.ovn.org/owner-type\"=AdminNetworkPolicy external_ids:\"k8s.ovn.org/name\"=cluster-security-policy

# Check ACL priority
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL tier=1 | grep priority
```

### Check Port Groups

```bash
# Show port groups for ANP
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find port_group external_ids:\"k8s.ovn.org/owner-type\"=AdminNetworkPolicy external_ids:\"k8s.ovn.org/name\"=cluster-security-policy

# List ports in subject port group
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl get port_group <pg> ports
```

### Test Traffic Enforcement

```bash
# Test allowed traffic (monitoring → production)
kubectl exec -n monitoring prometheus -- curl -v http://production-pod:9090/metrics
# Should succeed

# Test denied traffic (untrusted → production)
kubectl exec -n untrusted untrusted-pod -- curl -v --connect-timeout 5 http://production-pod:8080
# Should timeout (denied)
```

---

## Common Issues

### Issue 1: ANP Not Enforced

**Symptom**: Traffic flows despite Deny rule

**Possible Causes**:
1. Lower-priority ANP or NetworkPolicy allows traffic
2. Subject selector doesn't match pods
3. ACLs not generated

**Debug**:

```bash
# Check ANP subject matches pods
kubectl get pods -l environment=production --show-labels

# Check ACLs generated
ovn-nbctl find ACL external_ids:\"k8s.ovn.org/owner-type\"=AdminNetworkPolicy external_ids:\"k8s.ovn.org/name\"=<name>

# Check priority order
ovn-nbctl find ACL tier=1 | grep -A5 priority | sort -rn
```

**Fix**: Verify subject selector, check ANP priority order.

### Issue 2: Pass Action Not Working

**Symptom**: Pass action blocks traffic instead of continuing

**Possible Causes**:
1. No NetworkPolicy or Baseline to continue evaluation
2. ACL action incorrect (drop instead of pass)

**Debug**:

```bash
# Check ACL action for Pass rule
ovn-nbctl list ACL <acl-uuid> | grep action
# Should show: pass

# Check if NetworkPolicy exists
kubectl get networkpolicy -n <namespace>
```

**Fix**: Verify ACL action is `pass`, ensure NetworkPolicy or Baseline exists.

### Issue 3: Wrong Priority Order

**Symptom**: Lower-priority ANP evaluated before higher-priority

**Possible Causes**:
1. OVN ACL priority calculation incorrect
2. Multiple ANPs with same priority

**Debug**:

```bash
# Check ANP priorities
kubectl get adminnetworkpolicy -o custom-columns=NAME:.metadata.name,PRIORITY:.spec.priority

# Check OVN ACL priorities
ovn-nbctl find ACL tier=1 | grep -A10 priority | sort -rn
```

**Fix**: Ensure ANP priorities unique, verify ACL priority calculation.

---

## Best Practices

### 1. Use Lower Priority Numbers for Critical Policies

```yaml
# ✅ Good: High-priority (low number) for security-critical rules
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: critical-security
spec:
  priority: 0  # Highest priority
  subject:
    namespaces:
      matchLabels:
        security: critical
```

### 2. Use Pass Action for Layered Policies

```yaml
# ✅ Good: ANP allows broad categories, NetworkPolicy handles details
spec:
  ingress:
  - name: pass-to-networkpolicy
    action: Pass  # Continue to NetworkPolicy
    from:
    - namespaces:
        matchLabels:
          environment: production
```

### 3. Implement Default Deny with Baseline

```yaml
# ✅ Good: Baseline provides default-deny safety net
apiVersion: policy.networking.k8s.io/v1alpha1
kind: BaselineAdminNetworkPolicy
metadata:
  name: default-deny
spec:
  subject:
    namespaces: {}
  ingress:
  - name: default-deny
    action: Deny
    from:
    - namespaces: {}
```

---

## See Also

- [NetworkPolicy](../../features/network-security-controls/network-policy.md) - Standard Kubernetes NetworkPolicy
- [Baseline AdminNetworkPolicy](../../features/network-security-controls/admin-network-policy.md#baselineadminnetworkpolicy-sample-api) - Default policy configuration
- [EgressFirewall](../egress-traffic/egressfirewall.md) - Namespace-level egress firewall
- [AdminNetworkPolicy Controller](../../controllers/ovn-controller/adminnetworkpolicy-controller.md) - Controller implementation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial AdminNetworkPolicy flow (Phase 4, Week 20) |

<!-- code-validated: d1130b92a 2026-12-01 -->
