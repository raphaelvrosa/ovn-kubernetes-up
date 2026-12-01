# EgressQoS Traffic Flow

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document EgressQoS DSCP marking and QoS enforcement

---

## Overview

EgressQoS applies Quality of Service (QoS) marking to egress traffic from pods. It sets the DSCP (Differentiated Services Code Point) field in the IP header, allowing external networks to prioritize traffic based on application needs.

**Key Concepts**:
- **DSCP Marking**: Set IP DSCP field (6-bit value, 0-63)
- **Namespace-Scoped**: One EgressQoS per namespace
- **Pod Selector**: Apply QoS to specific pods
- **Priority-Based**: Rules evaluated in priority order
- **External QoS**: DSCP honored by external routers/switches for traffic shaping

---

## EgressQoS Custom Resource

**Example EgressQoS CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default  # the controller only processes an EgressQoS named "default"
  namespace: backend
spec:
  egress:
  # Rule 1: Voice traffic (highest priority)
  - dscp: 46  # EF (Expedited Forwarding)
    dstCIDR: 198.51.100.0/24
    podSelector:
      matchLabels:
        app: voip

  # Rule 2: Video traffic
  - dscp: 34  # AF41 (Assured Forwarding class 4, low drop)
    dstCIDR: 0.0.0.0/0
    podSelector:
      matchLabels:
        app: video-streaming

  # Rule 3: Bulk data transfer (low priority)
  - dscp: 8   # CS1 (Class Selector 1)
    podSelector:
      matchLabels:
        app: backup
```

**Rule Fields**:
- **dscp**: DSCP value to set (0-63)
- **dstCIDR** (optional): Destination CIDR to match
- **podSelector**: Pods to apply QoS marking

**Common DSCP Values**:

| DSCP | Name | PHB | Use Case |
|------|------|-----|----------|
| 46 | EF | Expedited Forwarding | VoIP, real-time voice |
| 34 | AF41 | Assured Forwarding 4, Low Drop | Video conferencing |
| 26 | AF31 | Assured Forwarding 3, Low Drop | Streaming media |
| 18 | AF21 | Assured Forwarding 2, Low Drop | Transactional data |
| 8 | CS1 | Class Selector 1 | Bulk data, backups |
| 0 | Default | Best Effort | Normal traffic |

---

## High-Level Flow

```
┌──────────────────────────────────────────────────────────────────┐
│ User                                                             │
│   │                                                              │
│   │ kubectl apply -f egressqos.yaml                              │
│   ▼                                                              │
│ ┌────────────────────┐                                           │
│ │ K8s API Server     │                                           │
│ │ (etcd)             │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressQoS CR                                   │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Zone Controller    │──────│ EgressQoS        │                │
│ │ (ovnkube-          │      │ Controller       │                │
│ │  controller)       │      │                  │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Parse rules                                       │
│          │ 2. Build QoS entries (priority-based)                │
│          │ 3. Program QoS on node switch                        │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐                                           │
│ │ NBDB               │                                           │
│ │                    │                                           │
│ │ QoS:               │                                           │
│ │ priority=1000,     │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     198.51.100.0/24│                                           │
│ │     && ip4.src==   │                                           │
│ │     $<voip AS>     │                                           │
│ │   action={dscp=46} │                                           │
│ │                    │                                           │
│ │ priority=999,      │                                           │
│ │   match=ip4.src==  │                                           │
│ │     $<video AS>    │                                           │
│ │   action={dscp=34} │                                           │
│ └────────────────────┘                                           │
└──────────────────────────────────────────────────────────────────┘
```

---

## Detailed Workflow

### Phase 1: EgressQoS CR Creation

**Step 1.1**: User creates EgressQoS CR

```bash
kubectl apply -f egressqos.yaml -n backend
```

**Step 1.2**: API server validates CR

- **Validation**: Only one EgressQoS per namespace
- **DSCP range check**: 0-63

```bash
# Check EgressQoS
kubectl get egressqos -n backend
NAME          AGE
default   5s
```

### Phase 2: Zone Controller Watches EgressQoS

**Step 2.1**: EgressQoS controller receives event

EgressQoS is implemented directly on the default network controller in ovnkube-controller (there is no separate controller package). `DefaultNetworkController.run` calls `initEgressQoSController` and then `runEgressQoSController`. The informer handlers only enqueue keys; the workers do the work.

```go
// go-controller/pkg/ovn/egressqos.go
func (oc *DefaultNetworkController) initEgressQoSController(
    eqInformer egressqosinformer.EgressQoSInformer,
    podInformer v1coreinformers.PodInformer,
    nodeInformer v1coreinformers.NodeInformer) error {
    // ...
    _, err := eqInformer.Informer().AddEventHandler(factory.WithUpdateHandlingForObjReplace(cache.ResourceEventHandlerFuncs{
        AddFunc:    oc.onEgressQoSAdd,
        UpdateFunc: oc.onEgressQoSUpdate,
        DeleteFunc: oc.onEgressQoSDelete,
    }))
    // ... pod handlers (onEgressQoSPodAdd/Update/Delete) feed the "egressqospods" queue
    // ... node handler (onEgressQoSNodeAdd) feeds the "egressqosnodes" queue
    return nil
}
```

The EgressQoS worker (`processNextEgressQoSWorkItem`) reads the object from the lister and calls `syncEgressQoS`, which always removes the namespace's existing QoS state first (`cleanEgressQoSNS`) and then, if the object still exists, calls `addEgressQoS`. An EgressQoS whose name is not `default` is ignored.

### Phase 3: Build QoS Entries from Rules

**Step 3.1**: Parse rules and assign priorities

```go
// shallow copies the EgressQoS object provided.
func (oc *DefaultNetworkController) cloneEgressQoS(raw *egressqosapi.EgressQoS) (*egressQoS, error) {
    eq := &egressQoS{
        name:      raw.Name,
        namespace: raw.Namespace,
        rules:     make([]*egressQoSRule, 0),
    }

    if len(raw.Spec.Egress) > EgressQoSFlowStartPriority {
        return nil, fmt.Errorf("cannot create EgressQoS with %d rules - maximum is %d", len(raw.Spec.Egress), EgressQoSFlowStartPriority)
    }

    var errs []error
    for i, rule := range raw.Spec.Egress {
        eqr, err := oc.cloneEgressQoSRule(rule, EgressQoSFlowStartPriority-i)
        // ... collect err and continue
        eq.rules = append(eq.rules, eqr)
    }

    return eq, utilerrors.Join(errs...)
}
```

**Priority Assignment** (`EgressQoSFlowStartPriority` is 1000, the first rule gets the highest priority):
```
Rule 1 (VoIP, dscp=46):     priority=1000 (highest)
Rule 2 (Video, dscp=34):    priority=999
Rule 3 (Backup, dscp=8):    priority=998 (lowest)
```

**Step 3.2**: Build match expression

```go
func generateEgressQoSMatch(eq *egressQoSRule, hashedAddressSetNameIPv4, hashedAddressSetNameIPv6 string) string {
    var src string
    var dst string

    switch {
    case config.IPv4Mode && config.IPv6Mode:
        src = fmt.Sprintf("(ip4.src == $%s || ip6.src == $%s)", hashedAddressSetNameIPv4, hashedAddressSetNameIPv6)
    case config.IPv4Mode:
        src = fmt.Sprintf("ip4.src == $%s", hashedAddressSetNameIPv4)
    case config.IPv6Mode:
        src = fmt.Sprintf("ip6.src == $%s", hashedAddressSetNameIPv6)
    }

    dst = "ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0" // if the dstCIDR field was not set we treat it as "any" destination
    if eq.destination != "" {
        dst = fmt.Sprintf("ip4.dst == %s", eq.destination)
        if utilnet.IsIPv6CIDRString(eq.destination) {
            dst = fmt.Sprintf("ip6.dst == %s", eq.destination)
        }
    }

    return fmt.Sprintf("(%s) && %s", dst, src)
}
```

Pods are matched by source IP through an address set, not by a port group.

**Example Match Expressions** (IPv4 single-stack; `$<as-N>` is the hashed address set name of rule N):

```
Rule 1 (VoIP):
  match: "(ip4.dst == 198.51.100.0/24) && ip4.src == $<as-1>"

Rule 2 (Video):
  match: "(ip4.dst == 0.0.0.0/0) && ip4.src == $<as-2>"

Rule 3 (Backup, no dstCIDR):
  match: "(ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0) && ip4.src == $<as-3>"
```

### Phase 4: Create Address Sets for Pod Selectors

**Step 4.1**: Create an address set for each rule

```go
func (oc *DefaultNetworkController) createASForEgressQoSRule(podSelector metav1.LabelSelector, namespace string, priority int) (addressset.AddressSet, *sync.Map, error) {
    // ...
    podsCache := sync.Map{}
    asIndex := getEgressQosAddrSetDbIDs(namespace, fmt.Sprintf("%d", priority), oc.controllerName)
    addrSet, err = oc.addressSetFactory.EnsureAddressSet(asIndex)
    // ...
    pods, err := oc.watchFactory.GetPodsBySelector(namespace, podSelector)
    // ...
    podsIps := []net.IP{}
    for _, pod := range pods {
        // we don't handle HostNetworked or completed pods or not-scheduled pods or remote-zone pods
        if !util.PodWantsHostNetwork(pod) && !util.PodCompleted(pod) && util.PodScheduled(pod) && oc.isPodScheduledOnLocalNode(pod) {
            podIPs, err := util.GetPodIPsOfNetwork(pod, oc.GetNetInfo(), nil)
            // ...
            podsCache.Store(pod.Name, podIPs)
            podsIps = append(podsIps, podIPs...)
        }
    }
    err = addrSet.SetAddresses(util.StringSlice(podsIps))
    // ...
    return addrSet, &podsCache, nil
}
```

The address set is keyed by namespace and rule priority and holds the IPs of the matching pods that are local to this zone. Later pod add/update/delete events are handled by `syncEgressQoSPod`, which adds or removes the pod's IPs in the address set of every rule whose selector it matches.

### Phase 5: Program QoS in NBDB

**Step 5.1**: Add QoS to logical switches

```go
func (oc *DefaultNetworkController) addEgressQoS(eqObj *egressqosapi.EgressQoS) error {
    eq, err := oc.cloneEgressQoS(eqObj)
    // ...
    for _, rule := range eq.rules {
        rule.addrSet, rule.pods, err = oc.createASForEgressQoSRule(rule.podSelector, eq.namespace, rule.priority)
        // ...
    }

    logicalSwitches, err := oc.egressQoSSwitches()
    // ...
    allOps := []ovsdb.Operation{}
    qoses := []*nbdb.QoS{}
    for _, r := range eq.rules {
        hashedIPv4, hashedIPv6 := r.addrSet.GetASHashNames()
        match := generateEgressQoSMatch(r, hashedIPv4, hashedIPv6)
        qos := &nbdb.QoS{
            Direction:   nbdb.QoSDirectionToLport,
            Match:       match,
            Priority:    r.priority,
            Action:      map[string]int{nbdb.QoSActionDSCP: r.dscp},
            ExternalIDs: getEgressQoSRuleDbIDs(eq.namespace, r.priority).GetExternalIDs(),
        }
        qoses = append(qoses, qos)
    }

    ops, err := libovsdbops.CreateOrUpdateQoSesOps(oc.nbClient, nil, qoses...)
    // ...
    for _, sw := range logicalSwitches {
        ops, err := libovsdbops.AddQoSesToLogicalSwitchOps(oc.nbClient, nil, sw, qoses...)
        // ...
    }

    if _, err := libovsdbops.TransactAndCheck(oc.nbClient, allOps); err != nil {
        return fmt.Errorf("failed to create qos, err: %s", err)
    }
    // ...
}
```

`egressQoSSwitches` returns every logical switch in the zone's NBDB except the join, transit and external switches, so the same QoS rows are referenced from each local node switch. When a node switch appears later, `syncEgressQoSNode` attaches the existing QoS rows to it.

**Step 5.2**: NBDB QoS state

```bash
# Show EgressQoS rows for the namespace
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=backend

# QoS 1: VoIP (dscp=46)
_uuid               : qos1-uuid
action              : {dscp=46}
direction           : to-lport
match               : "(ip4.dst == 198.51.100.0/24) && ip4.src == $<as-1>"
priority            : 1000

# QoS 2: Video (dscp=34)
_uuid               : qos2-uuid
action              : {dscp=34}
direction           : to-lport
match               : "(ip4.dst == 0.0.0.0/0) && ip4.src == $<as-2>"
priority            : 999

# QoS 3: Backup (dscp=8)
_uuid               : qos3-uuid
action              : {dscp=8}
direction           : to-lport
match               : "(ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0) && ip4.src == $<as-3>"
priority            : 998
```

---

## Packet Flow with EgressQoS

### Scenario: VoIP Pod Accesses External Destination

**VoIP pod sends egress traffic**:

```bash
# From VoIP pod (app=voip label)
kubectl exec -n backend voip-pod -- curl http://198.51.100.50
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | DSCP | Comment |
|------|-------|------------|------------|------|---------|
| 1 | Pod netns | 10.128.0.10:54321 | 198.51.100.50:80 | 0 | Pod sends (default DSCP) |
| 2 | OVS br-int | 10.128.0.10:54321 | 198.51.100.50:80 | 0 | Enter switch |
| 3 | Node switch (QoS table) | 10.128.0.10:54321 | 198.51.100.50:80 | 0 | **Evaluate QoS rules** |
| 4 | QoS priority=1000 | 10.128.0.10:54321 | 198.51.100.50:80 | **46** | **Match! Set DSCP=46** |
| 5 | Node switch (routing) | 10.128.0.10:54321 | 198.51.100.50:80 | 46 | Route to GR |
| 6 | Gateway router (SNAT) | <SNAT IP>:12345 | 198.51.100.50:80 | 46 | SNAT (DSCP preserved) |
| 7 | eth0 | <SNAT IP>:12345 | 198.51.100.50:80 | 46 | Exit node |
| 8 | External network | <SNAT IP>:12345 | 198.51.100.50:80 | 46 | **DSCP=46 (EF) visible** |

**Key Observations**:
- **Step 4**: QoS rule matched, DSCP set to 46 (EF - Expedited Forwarding)
- **DSCP preserved**: Through SNAT and external routing
- **External network sees**: DSCP=46, can prioritize traffic

---

## SBDB Logical Flows

### QoS Flows on Node Switch

```bash
# Show QoS flows on node switch
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep "ls_out_qos"

# VoIP QoS (priority=1000, dscp=46)
table=6(ls_out_qos_mark), priority=1000, match=((ip4.dst == 198.51.100.0/24) && ip4.src == $<as-1>),
    action=(ip.dscp = 46; next;)

# Video QoS (priority=999, dscp=34)
table=6(ls_out_qos_mark), priority=999, match=((ip4.dst == 0.0.0.0/0) && ip4.src == $<as-2>),
    action=(ip.dscp = 34; next;)

# Backup QoS (priority=998, dscp=8)
table=6(ls_out_qos_mark), priority=998, match=((ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0) && ip4.src == $<as-3>),
    action=(ip.dscp = 8; next;)
```

**Flow Breakdown**:
- **table=6**: `ls_out_qos_mark` (Logical Switch Egress QoS Mark)
- **priority**: same as the NBDB QoS priority
- **match**: Destination + pod source address set
- **action**: `ip.dscp = <value>; next;` - Set DSCP and continue

---

## OpenFlow Rules in OVS

### QoS OpenFlow Table

```bash
# Show OpenFlow flows for QoS on node1
ovs-ofctl dump-flows br-int table=6 | grep "set_field.*ip_dscp"

# VoIP QoS (dscp=46)
table=6, priority=1000, ip,nw_src=10.128.0.10,nw_dst=198.51.100.0/24
    actions=set_field:46->ip_dscp,resubmit(,7)

# Video QoS (dscp=34)
table=6, priority=999, ip,nw_src=10.128.0.20
    actions=set_field:34->ip_dscp,resubmit(,7)
```

**OpenFlow Actions**:
- **set_field:46->ip_dscp**: Set DSCP field to 46
- **resubmit(,7)**: Continue to next table

---

## DSCP Preservation

### DSCP Through SNAT

**DSCP is preserved through SNAT**:

```
Pod sends:        srcIP=10.128.0.10, DSCP=0
  ↓
QoS marks:        srcIP=10.128.0.10, DSCP=46
  ↓
SNAT:             srcIP=<node/egressip>, DSCP=46 (preserved)
  ↓
External sees:    srcIP=<node/egressip>, DSCP=46
```

**Implementation**: OVN preserves DSCP through NAT transformations.

### DSCP in Return Traffic

**Return traffic DSCP is independent**:
- Egress traffic: DSCP set by EgressQoS
- Return traffic (ingress): DSCP set by external server (not modified by OVN)

```
Egress (pod → external):  DSCP=46 (set by EgressQoS)
Ingress (external → pod): DSCP=<whatever external sets> (not modified)
```

---

## Traffic Capture with DSCP

### Capture at Pod (Before QoS)

```bash
# Capture in pod netns
POD_PID=$(crictl inspect $(crictl ps --name voip-pod -q) | jq -r '.info.pid')
nsenter -t $POD_PID -n tcpdump -i eth0 -nn -v

# Sample output (DSCP=0, no marking yet):
# 10:00:00.100 IP (tos 0x0, ttl 64, ...) 10.128.0.10.54321 > 198.51.100.50.80
#                 ^^^ tos 0x0 = DSCP 0
```

### Capture at Node Interface (After QoS)

```bash
# Capture on eth0 (after QoS marking)
tcpdump -i eth0 -nn -v host 198.51.100.50

# Sample output (DSCP=46, EF):
# 10:00:00.102 IP (tos 0xb8, ttl 63, ...) 203.0.113.10.12345 > 198.51.100.50.80
#                 ^^^ tos 0xb8 = DSCP 46 (EF)
```

**TOS to DSCP Conversion**:
```
TOS byte: 8 bits = [DSCP: 6 bits] [ECN: 2 bits]

DSCP=46 (EF):
  Binary: 101110
  TOS:    10111000 = 0xB8

DSCP=34 (AF41):
  Binary: 100010
  TOS:    10001000 = 0x88
```

---

## Verification Commands

### Check EgressQoS

```bash
# Get EgressQoS in namespace
kubectl get egressqos -n backend

# Show rules
kubectl get egressqos -n backend default -o yaml | grep -A50 egress
```

### Check QoS in NBDB

```bash
# List QoS entries
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=backend

# Show QoS details
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list QoS <qos-uuid>
```

### Check Address Sets

```bash
# Show address sets for the namespace's rules (one per rule priority and IP family)
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find address_set external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=backend

# List pod IPs in an address set
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl get address_set <as-name> addresses
```

### Test DSCP Marking

```bash
# Capture on node interface and check DSCP
tcpdump -i eth0 -nn -v -c 10 host <destination> | grep "tos"

# Look for TOS value matching expected DSCP:
# DSCP=46 → TOS=0xB8
# DSCP=34 → TOS=0x88
# DSCP=8  → TOS=0x20
```

---

## Common Issues

### Issue 1: DSCP Not Set (Still 0)

**Symptom**: Traffic shows DSCP=0 on external interface

**Possible Causes**:
1. Pod doesn't match QoS rule selector
2. QoS entry not created in NBDB
3. Address set empty (pod not local to the zone, host-networked, or completed)

**Debug**:

```bash
# Check pod labels match selector
kubectl get pod <pod> --show-labels
kubectl get egressqos <name> -o yaml | grep -A5 podSelector

# Check QoS entry exists
ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=<namespace>

# Check address set has the pod IPs
ovn-nbctl get address_set <as-name> addresses
```

**Fix**: Verify pod labels, restart EgressQoS controller.

### Issue 2: Wrong DSCP Value

**Symptom**: DSCP set but to wrong value

**Possible Causes**:
1. Multiple QoS rules matched (lower priority rule applied)
2. DSCP value misconfigured

**Debug**:

```bash
# Check QoS rule priorities
ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=<namespace> | grep priority

# Check which rule is matching
ovn-sbctl lflow-list node1 | grep "ls_out_qos" | grep <address-set-name>
```

**Fix**: Verify rule priorities (first match wins), check DSCP values.

### Issue 3: External Network Not Honoring DSCP

**Symptom**: DSCP set correctly but traffic not prioritized

**Possible Causes**:
1. External routers not configured for QoS
2. DSCP remarking at external boundary
3. Best-effort service on external network

**Debug**:

```bash
# Verify DSCP at node interface (before leaving cluster)
tcpdump -i eth0 -nn -v -c 5 | grep "tos"

# Check external router config (if accessible)
# Ensure QoS policies configured for DSCP values
```

**Fix**: Configure external network QoS policies, verify DSCP values align with external policy.

---

## Best Practices

### 1. Use Standard DSCP Values

```yaml
# ✅ Good: Standard DSCP values for common traffic types
spec:
  egress:
  - dscp: 46  # EF - VoIP, real-time voice
  - dscp: 34  # AF41 - Video conferencing
  - dscp: 26  # AF31 - Streaming media
  - dscp: 18  # AF21 - Transactional data
  - dscp: 8   # CS1 - Bulk data
```

### 2. Order Rules by Specificity

```yaml
# ✅ Good: More specific rules first (higher priority)
spec:
  egress:
  - dscp: 46
    dstCIDR: 198.51.100.0/24  # Specific destination
    podSelector:
      matchLabels:
        app: voip

  - dscp: 8
    podSelector:  # General (all destinations)
      matchLabels:
        app: backup
```

### 3. Monitor DSCP Effectiveness

```bash
# ✅ Good: Verify DSCP marking
tcpdump -i eth0 -nn -v -c 20 | grep "tos" | sort | uniq -c

# Example output:
#   15 IP (tos 0xb8, ...)  # 15 packets with DSCP=46 (EF)
#    5 IP (tos 0x88, ...)  #  5 packets with DSCP=34 (AF41)
```

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Egress IP assignment and SNAT
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic
- [EgressService](egressservice.md) - Service-level egress source IP

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial EgressQoS flow (Phase 4, Week 19) |

<!-- code-validated: d1130b92a 2026-12-01 -->
