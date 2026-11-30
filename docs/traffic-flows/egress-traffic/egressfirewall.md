---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# EgressFirewall Traffic Flow

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document EgressFirewall rule evaluation and ACL programming

---

## Overview

EgressFirewall provides namespace-level firewall rules that control which external destinations pods can access. Rules are evaluated in order and can Allow or Deny traffic based on destination CIDR, DNS name, or port.

**Key Concepts**:
- **Namespace-Scoped**: One EgressFirewall per namespace
- **ACL Programming**: Rules translated to OVN ACLs on node switch
- **Rule Ordering**: First match wins (priority-based evaluation)
- **Deny by Default**: If no Allow rule matches, traffic is denied (optional default policy)
- **DNS Resolution**: Dynamic ACL updates when DNS names resolve to IPs

---

## EgressFirewall Custom Resource

**Example EgressFirewall CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default-egressfirewall
  namespace: backend
spec:
  egress:
  # Rule 1: Allow DNS
  - type: Allow
    to:
      cidrSelector: 10.96.0.10/32  # kube-dns ClusterIP
    ports:
    - protocol: UDP
      port: 53

  # Rule 2: Allow HTTPS to api.example.com
  - type: Allow
    to:
      dnsName: api.example.com
    ports:
    - protocol: TCP
      port: 443

  # Rule 3: Allow specific external CIDR
  - type: Allow
    to:
      cidrSelector: 198.51.100.0/24

  # Rule 4: Deny all other traffic
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Rule Types**:
- **Allow**: Permit traffic matching rule
- **Deny**: Block traffic matching rule

**Selector Types**:
- **cidrSelector**: IP CIDR (e.g., `192.168.1.0/24`)
- **dnsName**: DNS name (e.g., `api.example.com`) - dynamically resolved to IPs

**Ports** (optional):
- **protocol**: TCP or UDP
- **port**: Port number

---

## High-Level Flow

```
┌──────────────────────────────────────────────────────────────────┐
│ User                                                             │
│   │                                                              │
│   │ kubectl apply -f egressfirewall.yaml                         │
│   ▼                                                              │
│ ┌────────────────────┐                                           │
│ │ K8s API Server     │                                           │
│ │ (etcd)             │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressFirewall CR                              │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Zone Controller    │──────│ EgressFirewall   │                │
│ │ (ovnkube-          │      │ Controller       │                │
│ │  controller)       │      │                  │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Parse rules                                       │
│          │ 2. Build ACLs (priority-based)                       │
│          │ 3. Resolve DNS names → IPs                           │
│          │ 4. Program ACLs on node switch                       │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐                                           │
│ │ NBDB               │                                           │
│ │                    │                                           │
│ │ ACLs:              │                                           │
│ │ priority=1002,     │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     10.96.0.10 &&  │                                           │
│ │     udp.dst==53,   │                                           │
│ │   action=allow     │                                           │
│ │                    │                                           │
│ │ priority=1001,     │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     198.51.100.10  │                                           │
│ │     && tcp.dst==   │                                           │
│ │     443,           │                                           │
│ │   action=allow     │                                           │
│ │                    │                                           │
│ │ priority=1000,     │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     0.0.0.0/0,     │                                           │
│ │   action=drop      │                                           │
│ └────────────────────┘                                           │
└──────────────────────────────────────────────────────────────────┘
```

---

## Detailed Workflow

### Phase 1: EgressFirewall CR Creation

**Step 1.1**: User creates EgressFirewall CR

```bash
kubectl apply -f egressfirewall.yaml -n backend
```

**Step 1.2**: API server validates CR

- **Validation**: Only one EgressFirewall per namespace
- **Conflict check**: Rejects if namespace already has EgressFirewall

```bash
# Check existing EgressFirewall
kubectl get egressfirewall -n backend
NAME                      AGE
default-egressfirewall    5s
```

### Phase 2: Zone Controller Watches EgressFirewall

**Step 2.1**: EgressFirewall controller receives event

```go
// go-controller/pkg/ovn/controller/egressfirewall/egressfirewall.go
func (c *EgressFirewallController) WatchEgressFirewall() {
    c.watchFactory.AddEgressFirewallHandler(
        cache.ResourceEventHandlerFuncs{
            AddFunc: func(obj interface{}) {
                ef := obj.(*egressfirewallv1.EgressFirewall)
                c.syncEgressFirewall(ef)
            },
        },
    )
}
```

### Phase 3: Build ACLs from Rules

**Step 3.1**: Parse rules and assign priorities

```go
// Build ACLs from EgressFirewall rules
func (c *EgressFirewallController) buildACLs(ef *egressfirewallv1.EgressFirewall) []*nbdb.ACL {
    acls := []*nbdb.ACL{}
    basePriority := 1000

    // Process rules in order (first rule gets highest priority)
    for i, rule := range ef.Spec.Egress {
        priority := basePriority + (len(ef.Spec.Egress) - i)

        acl := &nbdb.ACL{
            Priority:  priority,
            Direction: nbdb.ACLDirectionFromLport,  // Egress from pod
            Match:     c.buildMatch(rule),
            Action:    c.buildAction(rule.Type),
            Log:       false,
            Severity:  "",
            ExternalIDs: map[string]string{
                "egressfirewall":  ef.Name,
                "namespace":       ef.Namespace,
            },
        }

        acls = append(acls, acl)
    }

    return acls
}
```

**Priority Assignment**:
```
Rule 1 (Allow DNS):        priority=1004 (highest)
Rule 2 (Allow HTTPS):      priority=1003
Rule 3 (Allow CIDR):       priority=1002
Rule 4 (Deny all):         priority=1001 (lowest)
```

**Step 3.2**: Build match expression

```go
// Build ACL match expression
func (c *EgressFirewallController) buildMatch(rule egressfirewallv1.EgressFirewallRule) string {
    match := ""

    // Match pods in namespace
    match += fmt.Sprintf("outport == @%s_egress_firewall && ", rule.Namespace)

    // Match destination
    if rule.To.CIDRSelector != "" {
        match += fmt.Sprintf("ip4.dst == %s", rule.To.CIDRSelector)
    } else if rule.To.DNSName != "" {
        // Resolve DNS name to IPs
        ips := c.resolveDNS(rule.To.DNSName)
        match += fmt.Sprintf("ip4.dst == {%s}", strings.Join(ips, ", "))
    }

    // Match ports
    if len(rule.Ports) > 0 {
        portMatches := []string{}
        for _, port := range rule.Ports {
            portMatches = append(portMatches, fmt.Sprintf("%s.dst == %d", strings.ToLower(port.Protocol), port.Port))
        }
        match += " && (" + strings.Join(portMatches, " || ") + ")"
    }

    return match
}
```

**Example Match Expressions**:

```
Rule 1 (Allow DNS):
  match: "outport == @backend_egress_firewall && ip4.dst == 10.96.0.10/32 && udp.dst == 53"

Rule 2 (Allow HTTPS to api.example.com):
  match: "outport == @backend_egress_firewall && ip4.dst == {198.51.100.10, 198.51.100.11} && tcp.dst == 443"
  # DNS resolved api.example.com to 2 IPs

Rule 3 (Allow CIDR):
  match: "outport == @backend_egress_firewall && ip4.dst == 198.51.100.0/24"

Rule 4 (Deny all):
  match: "outport == @backend_egress_firewall && ip4.dst == 0.0.0.0/0"
```

**Step 3.3**: Build action

```go
func (c *EgressFirewallController) buildAction(ruleType egressfirewallv1.EgressFirewallRuleType) string {
    switch ruleType {
    case egressfirewallv1.EgressFirewallRuleAllow:
        return nbdb.ACLActionAllowRelated
    case egressfirewallv1.EgressFirewallRuleDeny:
        return nbdb.ACLActionDrop
    default:
        return nbdb.ACLActionDrop
    }
}
```

**Actions**:
- **allow-related**: Allow matching traffic and related return traffic
- **drop**: Drop matching traffic

### Phase 4: DNS Resolution (for dnsName rules)

**Step 4.1**: Resolve DNS name to IPs

```go
// Resolve DNS name to IP addresses
func (c *EgressFirewallController) resolveDNS(dnsName string) []string {
    ips, err := net.LookupIP(dnsName)
    if err != nil {
        return []string{}
    }

    ipStrings := []string{}
    for _, ip := range ips {
        if ip.To4() != nil {
            ipStrings = append(ipStrings, ip.String())
        }
    }

    return ipStrings
}
```

**Example**:
```go
// Resolve api.example.com
ips := resolveDNS("api.example.com")
// Returns: ["198.51.100.10", "198.51.100.11"]

// Match expression
match := fmt.Sprintf("ip4.dst == {%s}", strings.Join(ips, ", "))
// "ip4.dst == {198.51.100.10, 198.51.100.11}"
```

**Step 4.2**: Periodic DNS re-resolution

```go
// Re-resolve DNS periodically (default: 5 minutes)
func (c *EgressFirewallController) startDNSRefresher() {
    ticker := time.NewTicker(5 * time.Minute)

    go func() {
        for range ticker.C {
            c.refreshDNSRules()
        }
    }()
}

func (c *EgressFirewallController) refreshDNSRules() {
    // Get all EgressFirewalls with DNS rules
    for _, ef := range c.listEgressFirewalls() {
        for _, rule := range ef.Spec.Egress {
            if rule.To.DNSName != "" {
                // Re-resolve and update ACL
                newIPs := c.resolveDNS(rule.To.DNSName)
                c.updateACLWithIPs(ef, rule, newIPs)
            }
        }
    }
}
```

### Phase 5: Create Port Group for Namespace Pods

**Step 5.1**: Create port group for namespace

```go
// Create port group containing all LSPs in namespace
func (c *EgressFirewallController) createNamespacePortGroup(namespace string) error {
    pgName := fmt.Sprintf("%s_egress_firewall", namespace)

    // Find all pod LSPs in namespace
    pods, _ := c.podLister.Pods(namespace).List(labels.Everything())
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
            "egressfirewall": namespace,
        },
    }

    ops, err := libovsdbops.CreateOrUpdatePortGroupsOps(c.nbClient, nil, pg)
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)

    return nil
}
```

**Port Group** (`@backend_egress_firewall`):
- Contains all pod LSPs in `backend` namespace
- Used in ACL match: `outport == @backend_egress_firewall`
- Automatically updated when pods are added/removed

### Phase 6: Program ACLs in NBDB

**Step 6.1**: Add ACLs to node switch

```go
// Add ACLs to node switch
func (c *EgressFirewallController) programACLs(namespace string, acls []*nbdb.ACL) error {
    // Get node switch name
    switchName := c.nodeName

    // Add ACLs to switch
    ops, err := libovsdbops.AddACLsToLogicalSwitchOps(c.nbClient, nil, switchName, acls...)
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)

    return nil
}
```

**Step 6.2**: NBDB ACL state

```bash
# Show ACLs on node switch
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL external_ids:egressfirewall=default-egressfirewall

# ACL 1: Allow DNS
_uuid               : acl1-uuid
action              : allow-related
direction           : from-lport
match               : "outport == @backend_egress_firewall && ip4.dst == 10.96.0.10/32 && udp.dst == 53"
priority            : 1004

# ACL 2: Allow HTTPS
_uuid               : acl2-uuid
action              : allow-related
direction           : from-lport
match               : "outport == @backend_egress_firewall && ip4.dst == {198.51.100.10, 198.51.100.11} && tcp.dst == 443"
priority            : 1003

# ACL 3: Allow CIDR
_uuid               : acl3-uuid
action              : allow-related
direction           : from-lport
match               : "outport == @backend_egress_firewall && ip4.dst == 198.51.100.0/24"
priority            : 1002

# ACL 4: Deny all
_uuid               : acl4-uuid
action              : drop
direction           : from-lport
match               : "outport == @backend_egress_firewall && ip4.dst == 0.0.0.0/0"
priority            : 1001
```

---

## Packet Flow with EgressFirewall

### Scenario: Pod Accesses Allowed Destination

**Pod in `backend` namespace accesses allowed destination**:

```bash
# Pod in backend namespace
kubectl exec -n backend pod1 -- curl https://api.example.com
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | ACL Evaluation | Result |
|------|-------|------------|------------|----------------|--------|
| 1 | Pod netns | 10.128.0.10:54321 | 198.51.100.10:443 | - | Packet sent |
| 2 | OVS br-int | 10.128.0.10:54321 | 198.51.100.10:443 | - | Enter switch |
| 3 | Node switch (ACL table) | 10.128.0.10:54321 | 198.51.100.10:443 | **Evaluate ACLs** | - |
| 4 | ACL priority=1004 | 10.128.0.10:54321 | 198.51.100.10:443 | DNS rule? No (dst≠10.96.0.10) | Skip |
| 5 | ACL priority=1003 | 10.128.0.10:54321 | 198.51.100.10:443 | **HTTPS rule? Yes!** | **Allow** |
| 6 | Node switch (routing) | 10.128.0.10:54321 | 198.51.100.10:443 | - | Route to GR |
| 7 | Gateway router (SNAT) | <SNAT IP>:12345 | 198.51.100.10:443 | - | SNAT to node/EgressIP |
| 8 | External | <SNAT IP>:12345 | 198.51.100.10:443 | - | Packet delivered |

**Key Observations**:
- **ACL evaluation at step 3-5**: ACLs checked in priority order
- **First match wins**: ACL priority=1003 matched, action=allow-related
- **Subsequent rules skipped**: Priority=1002 and 1001 not evaluated
- **Traffic allowed**: Packet proceeds to gateway router

### Scenario: Pod Accesses Denied Destination

**Pod accesses denied destination (not in any Allow rule)**:

```bash
# Pod tries to access blocked destination
kubectl exec -n backend pod1 -- curl https://blocked.example.com
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | ACL Evaluation | Result |
|------|-------|------------|------------|----------------|--------|
| 1 | Pod netns | 10.128.0.10:54321 | 203.0.113.50:443 | - | Packet sent |
| 2 | OVS br-int | 10.128.0.10:54321 | 203.0.113.50:443 | - | Enter switch |
| 3 | Node switch (ACL table) | 10.128.0.10:54321 | 203.0.113.50:443 | **Evaluate ACLs** | - |
| 4 | ACL priority=1004 | 10.128.0.10:54321 | 203.0.113.50:443 | DNS rule? No | Skip |
| 5 | ACL priority=1003 | 10.128.0.10:54321 | 203.0.113.50:443 | HTTPS to api.example.com? No | Skip |
| 6 | ACL priority=1002 | 10.128.0.10:54321 | 203.0.113.50:443 | CIDR 198.51.100.0/24? No | Skip |
| 7 | ACL priority=1001 | 10.128.0.10:54321 | 203.0.113.50:443 | **0.0.0.0/0? Yes!** | **Drop** |
| 8 | - | - | - | **Packet dropped** | **Connection fails** |

**Key Observations**:
- **All Allow rules evaluated**: None matched
- **Deny all matched**: ACL priority=1001 (0.0.0.0/0) matched
- **Action=drop**: Packet dropped
- **Pod sees**: Connection timeout or refused

---

## SBDB Logical Flows

### ACL Flows on Node Switch

```bash
# Show ACL flows on node switch
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep "ls_out_acl"

# Allow DNS (priority=1004)
table=5(ls_out_acl), priority=2004, match=(outport == @backend_egress_firewall && ip4.dst == 10.96.0.10/32 && udp.dst == 53),
    action=(next;)

# Allow HTTPS to api.example.com (priority=1003)
table=5(ls_out_acl), priority=2003, match=(outport == @backend_egress_firewall && ip4.dst == {198.51.100.10, 198.51.100.11} && tcp.dst == 443),
    action=(next;)

# Allow CIDR (priority=1002)
table=5(ls_out_acl), priority=2002, match=(outport == @backend_egress_firewall && ip4.dst == 198.51.100.0/24),
    action=(next;)

# Deny all (priority=1001)
table=5(ls_out_acl), priority=2001, match=(outport == @backend_egress_firewall && ip4.dst == 0.0.0.0/0),
    action=(drop;)
```

**Flow Breakdown**:
- **table=5**: `ls_out_acl` (Logical Switch Egress ACL)
- **priority**: NBDB priority + 1000 (to avoid conflict with other ACLs)
- **match**: Port group + destination + ports
- **action**: `next;` (allow) or `drop;` (deny)

---

## DNS Name Resolution Updates

### Dynamic IP Updates

**When DNS resolves to new IPs**, ACL is automatically updated.

**Example Timeline**:

```
T+0min:  api.example.com resolves to 198.51.100.10, 198.51.100.11
         ACL match: "ip4.dst == {198.51.100.10, 198.51.100.11}"

T+5min:  DNS re-resolution (automatic)
         api.example.com now resolves to 198.51.100.10, 198.51.100.12 (IP changed)
         ACL match updated: "ip4.dst == {198.51.100.10, 198.51.100.12}"

T+10min: DNS re-resolution
         api.example.com resolves to 198.51.100.10, 198.51.100.12 (no change)
         ACL match unchanged
```

**Implementation**:

```go
// Periodic DNS refresh (every 5 minutes)
func (c *EgressFirewallController) refreshDNSRule(ef *egressfirewallv1.EgressFirewall, rule egressfirewallv1.EgressFirewallRule) {
    // Resolve DNS
    newIPs := c.resolveDNS(rule.To.DNSName)

    // Get existing ACL
    oldACL := c.getACLForRule(ef, rule)
    oldIPs := c.extractIPsFromMatch(oldACL.Match)

    // Check if IPs changed
    if !ipsEqual(oldIPs, newIPs) {
        // Update ACL with new IPs
        newMatch := c.buildMatchWithIPs(rule, newIPs)
        oldACL.Match = newMatch

        // Update in NBDB
        c.updateACL(oldACL)

        log.Infof("Updated ACL for %s: %v → %v", rule.To.DNSName, oldIPs, newIPs)
    }
}
```

---

## Verification Commands

### Check EgressFirewall Status

```bash
# Get EgressFirewall in namespace
kubectl get egressfirewall -n backend

# Show EgressFirewall rules
kubectl get egressfirewall -n backend default-egressfirewall -o yaml | grep -A50 egress
```

### Check ACLs in NBDB

```bash
# List ACLs for EgressFirewall
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find ACL external_ids:egressfirewall=default-egressfirewall

# Show ACL details
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list ACL <acl-uuid>
```

### Check Port Group

```bash
# Show port group for namespace
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find port_group name="backend_egress_firewall"

# List ports in port group
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl get port_group backend_egress_firewall ports
```

### Test Firewall Rules

```bash
# Test allowed destination
kubectl exec -n backend pod1 -- curl -v --connect-timeout 5 https://api.example.com
# Should succeed

# Test denied destination
kubectl exec -n backend pod1 -- curl -v --connect-timeout 5 https://blocked.com
# Should timeout (connection refused)
```

---

## Common Issues

### Issue 1: All Egress Traffic Blocked

**Symptom**: Pods can't access any external destination, including allowed ones

**Possible Causes**:
1. Deny-all rule without preceding Allow rules
2. ACL match expression incorrect
3. Port group empty (no pods matched)

**Debug**:

```bash
# Check ACLs
ovn-nbctl find ACL external_ids:egressfirewall=<name>

# Check port group has pods
ovn-nbctl get port_group <namespace>_egress_firewall ports

# Check ACL priorities (higher priority rules should match first)
ovn-nbctl find ACL external_ids:egressfirewall=<name> | grep priority
```

**Fix**: Reorder rules (Allow before Deny), verify ACL match expressions.

### Issue 2: DNS Name Rule Not Working

**Symptom**: dnsName rule doesn't allow traffic

**Possible Causes**:
1. DNS resolution failed (name doesn't resolve)
2. DNS resolved to IPs but ACL not updated
3. Resolved IPs don't match actual destination

**Debug**:

```bash
# Manually resolve DNS name
nslookup api.example.com

# Check ACL match for DNS rule
ovn-nbctl find ACL match~"api.example.com"

# Check if resolved IPs are in ACL
ovn-nbctl list ACL <acl-uuid> | grep match
```

**Fix**: Verify DNS resolution, manually update ACL if needed, check DNS refresh interval.

### Issue 3: EgressFirewall Not Applied to Namespace

**Symptom**: EgressFirewall exists but pods not restricted

**Possible Causes**:
1. EgressFirewall controller not running
2. Port group not created
3. ACLs not attached to node switch

**Debug**:

```bash
# Check EgressFirewall controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep EgressFirewall

# Check port group exists
ovn-nbctl find port_group external_ids:egressfirewall=<namespace>

# Check node switch has ACLs
ovn-nbctl list logical_switch <node> | grep acls
```

**Fix**: Restart controller, verify namespace name matches.

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Egress traffic with EgressIP SNAT
- [EgressService](egressservice.md) - Service-level egress source IP
- [EgressQoS](egressqos.md) - QoS marking for egress traffic
- [EgressFirewall Controller](../../controllers/ovn-controller/egressfirewall-controller.md) - Controller implementation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial EgressFirewall flow (Phase 4, Week 19) |
