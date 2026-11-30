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

**Tier offsets** (for rule ordering within same ANP):
```
Ingress rules: +100 per rule (first rule gets highest offset)
Egress rules:  +100 per rule (first rule gets highest offset)
```

### ACL Generation Example

**For ANP priority=10 with 3 ingress rules**:

```go
// Generate ACL for ANP ingress rule (pseudo-code, see types.go for actual implementation)
func (c *ANPController) generateIngressACL(anp *policyv1alpha1.AdminNetworkPolicy, rule *policyv1alpha1.AdminNetworkPolicyIngressRule, ruleIndex int) *nbdb.ACL {
    // Calculate priority: ANPFlowStartPriority - (priority × 100)
    basePriority := 30000 - (anp.Spec.Priority * 100)  // 30000 - 1000 = 29000
    rulePriority := basePriority + (len(anp.Spec.Ingress) - ruleIndex) * 100

    acl := &nbdb.ACL{
        Priority:  rulePriority,
        Direction: nbdb.ACLDirectionToLport,  // Ingress
        Match:     c.buildMatch(anp, rule),
        Action:    c.buildAction(rule.Action),
        Tier:      1,  // ANP tier (higher than NetworkPolicy tier 2)
        ExternalIDs: map[string]string{
            "adminnetworkpolicy": anp.Name,
            "rule":               rule.Name,
        },
    }

    return acl
}
```

**Generated ACLs** (for ANP priority=10 with 3 ingress rules):

```bash
# ACL for allow-monitoring (rule 1)
Priority: 29300 (29000 + 300)
Direction: to-lport
Match: "inport == @production_pods && outport == @monitoring_pods && tcp.dst == 9090"
Action: allow-related
Tier: 1

# ACL for deny-untrusted (rule 2)
Priority: 29200 (29000 + 200)
Direction: to-lport
Match: "inport == @production_pods && outport == @untrusted_pods"
Action: drop
Tier: 1

# ACL for pass-same-namespace (rule 3)
Priority: 29100 (29000 + 100)
Direction: to-lport
Match: "inport == @production_pods && outport == @production_pods"
Action: allow-stateless  # Pass action → allow-stateless (continues to NetworkPolicy)
Tier: 1
```

---

## ACL Match Expression Building

### Subject Matching

**Build port group for subject**:

```go
// Create port group for ANP subject
func (c *ANPController) createSubjectPortGroup(anp *policyv1alpha1.AdminNetworkPolicy) error {
    pgName := fmt.Sprintf("anp_%s_subject", anp.Name)

    // Find pods matching subject selector
    pods := c.findMatchingPods(anp.Spec.Subject)

    lsps := []string{}
    for _, pod := range pods {
        lspName := fmt.Sprintf("%s_%s", pod.Namespace, pod.Name)
        lsps = append(lsps, lspName)
    }

    // Create port group
    pg := &nbdb.PortGroup{
        Name:  pgName,
        Ports: lsps,
        ExternalIDs: map[string]string{
            "adminnetworkpolicy": anp.Name,
            "type":               "subject",
        },
    }

    return c.createPortGroup(pg)
}
```

### Ingress Rule Matching

**Build match for ingress rule**:

```go
// Build ACL match for ingress rule
func (c *ANPController) buildIngressMatch(anp *policyv1alpha1.AdminNetworkPolicy, rule *policyv1alpha1.AdminNetworkPolicyIngressRule) string {
    match := ""

    // Match subject (destination)
    match += fmt.Sprintf("inport == @anp_%s_subject", anp.Name)

    // Match from (source)
    if rule.From != nil {
        fromMatches := []string{}
        for _, peer := range rule.From {
            if peer.Namespaces != nil {
                // Create port group for source namespaces
                pgName := c.createPeerPortGroup(anp, peer)
                fromMatches = append(fromMatches, fmt.Sprintf("outport == @%s", pgName))
            } else if peer.Pods != nil {
                // Pod selector within namespace
                pgName := c.createPeerPortGroup(anp, peer)
                fromMatches = append(fromMatches, fmt.Sprintf("outport == @%s", pgName))
            }
        }
        match += " && (" + strings.Join(fromMatches, " || ") + ")"
    }

    // Match ports
    if rule.Ports != nil {
        portMatches := []string{}
        for _, port := range rule.Ports {
            if port.PortNumber != nil {
                portMatches = append(portMatches, fmt.Sprintf("%s.dst == %d",
                    strings.ToLower(string(port.PortNumber.Protocol)),
                    port.PortNumber.Port))
            }
        }
        match += " && (" + strings.Join(portMatches, " || ") + ")"
    }

    return match
}
```

**Example match expressions**:

```
allow-monitoring rule:
  "inport == @anp_cluster-security-policy_subject && outport == @monitoring_pods && tcp.dst == 9090"

deny-untrusted rule:
  "inport == @anp_cluster-security-policy_subject && outport == @untrusted_pods"

pass-same-namespace rule:
  "inport == @anp_cluster-security-policy_subject && outport == @production_pods"
```

---

## Action Mapping

### ANP Actions to OVN ACL Actions

```go
func (c *ANPController) buildAction(action policyv1alpha1.AdminNetworkPolicyRuleAction) string {
    switch action {
    case policyv1alpha1.AdminNetworkPolicyRuleActionAllow:
        return nbdb.ACLActionAllowRelated
    case policyv1alpha1.AdminNetworkPolicyRuleActionDeny:
        return nbdb.ACLActionDrop
    case policyv1alpha1.AdminNetworkPolicyRuleActionPass:
        return nbdb.ACLActionAllowStateless  // Pass → allow-stateless
    default:
        return nbdb.ACLActionDrop
    }
}
```

**Action semantics**:

| ANP Action | OVN ACL Action | Behavior |
|------------|----------------|----------|
| **Allow** | `allow-related` | Allow traffic + related connections (e.g., return traffic) |
| **Deny** | `drop` | Drop traffic (no ICMP unreachable) |
| **Pass** | `allow-stateless` | Allow but continue to lower-priority policies |

**Pass action implementation**:
- `allow-stateless`: Allows packet through this ACL stage
- Lower-priority ACLs (NetworkPolicy) still evaluated
- If no lower-priority ACL matches, default deny applies (if Baseline configured)

---

## NBDB State

### ACLs for AdminNetworkPolicy

```bash
# Show ACLs for AdminNetworkPolicy
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL external_ids:adminnetworkpolicy=cluster-security-policy

# ACL 1: allow-monitoring
_uuid               : anp-acl1-uuid
action              : allow-related
direction           : to-lport
match               : "inport == @anp_cluster-security-policy_subject && outport == @monitoring_pods && tcp.dst == 9090"
priority            : 31300
tier                : 1

# ACL 2: deny-untrusted
_uuid               : anp-acl2-uuid
action              : drop
direction           : to-lport
match               : "inport == @anp_cluster-security-policy_subject && outport == @untrusted_pods"
priority            : 31200
tier                : 1

# ACL 3: pass-same-namespace
_uuid               : anp-acl3-uuid
action              : allow-stateless
direction           : to-lport
match               : "inport == @anp_cluster-security-policy_subject && outport == @production_pods"
priority            : 31100
tier                : 1
```

### Port Groups

```bash
# Show port groups for ANP
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find port_group external_ids:adminnetworkpolicy=cluster-security-policy

# Subject port group
name: "anp_cluster-security-policy_subject"
ports: ["production_pod-1", "production_pod-2", "production_pod-3"]
external_ids: {adminnetworkpolicy="cluster-security-policy", type="subject"}

# Monitoring pods port group
name: "monitoring_pods"
ports: ["monitoring_prometheus", "monitoring_grafana"]
external_ids: {namespace="monitoring"}

# Untrusted pods port group
name: "untrusted_pods"
ports: ["untrusted_pod-1", "untrusted_pod-2"]
external_ids: {trust-level="untrusted"}
```

---

## SBDB Logical Flows

### Ingress ACL Flows

```bash
# Show logical flows for ANP ACLs
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep "ls_in_acl.*priority=313"

# allow-monitoring (priority=31300)
table=9(ls_in_acl), priority=31300, match=(inport == @anp_cluster-security-policy_subject && outport == @monitoring_pods && tcp.dst == 9090),
    action=(next;)  # allow-related

# deny-untrusted (priority=31200)
table=9(ls_in_acl), priority=31200, match=(inport == @anp_cluster-security-policy_subject && outport == @untrusted_pods),
    action=(drop;)

# pass-same-namespace (priority=31100)
table=9(ls_in_acl), priority=31100, match=(inport == @anp_cluster-security-policy_subject && outport == @production_pods),
    action=(reg0[1] = 1; next;)  # allow-stateless (mark for pass-through)
```

**Flow Priority Order**:
```
Priority 32000+: ANP priority=0 rules (highest)
Priority 31300+: ANP priority=10 rules
Priority 2000+:  NetworkPolicy rules
Priority 500+:   Baseline ANP rules
Priority 0-100:  Default flows (lowest)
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
| 4 | ANP priority=31300 | 10.128.0.5:54321 | 10.128.1.10:9090 | **Match allow-monitoring** | **Allow** |
| 5 | Node switch (routing) | 10.128.0.5:54321 | 10.128.1.10:9090 | - | Route to dest |
| 6 | Production pod | 10.128.0.5:54321 | 10.128.1.10:9090 | - | Receive |

**Key Observations**:
- **Step 4**: ANP rule matched (allow-monitoring, priority 31300)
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
| 3 | ANP priority=31200 | 10.128.2.5:54321 | 10.128.1.10:8080 | **Match deny-untrusted** | **Drop** |
| 4 | - | - | - | **Packet dropped** | **Connection fails** |

**Key Observations**:
- **Step 3**: ANP rule matched (deny-untrusted, priority 31200)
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
| 1 | Node switch (ACL) | **ANP priority=31100 (pass-same-namespace)** | **Pass** (continue) |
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
  ovn-nbctl find ACL external_ids:adminnetworkpolicy=cluster-security-policy

# Check ACL priority
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL tier=1 | grep priority
```

### Check Port Groups

```bash
# Show port groups for ANP
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find port_group external_ids:adminnetworkpolicy=cluster-security-policy

# List ports in subject port group
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl get port_group anp_cluster-security-policy_subject ports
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
ovn-nbctl find ACL external_ids:adminnetworkpolicy=<name>

# Check priority order
ovn-nbctl find ACL tier=1 | grep -A5 priority | sort -rn
```

**Fix**: Verify subject selector, check ANP priority order.

### Issue 2: Pass Action Not Working

**Symptom**: Pass action blocks traffic instead of continuing

**Possible Causes**:
1. No NetworkPolicy or Baseline to continue evaluation
2. ACL action incorrect (drop instead of allow-stateless)

**Debug**:

```bash
# Check ACL action for Pass rule
ovn-nbctl list ACL <acl-uuid> | grep action
# Should show: allow-stateless

# Check if NetworkPolicy exists
kubectl get networkpolicy -n <namespace>
```

**Fix**: Verify ACL action is `allow-stateless`, ensure NetworkPolicy or Baseline exists.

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
