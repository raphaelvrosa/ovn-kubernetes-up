# EgressQoS Traffic Flow

> **Architecture Mode**: Interconnect (one zone per node)
> **Purpose**: Document EgressQoS DSCP marking and QoS enforcement

---

## Overview

EgressQoS applies Quality of Service (QoS) marking to egress traffic from pods. It sets the DSCP (Differentiated Services Code Point) field in the IP header, allowing external networks to prioritize traffic based on application needs.

**Key Concepts**:
- **DSCP Marking**: Set IP DSCP field (6-bit value, 0-63)
- **Namespace-Scoped**: One EgressQoS per namespace, which must be named `default`
- **Pod Selector**: Apply QoS to specific pods (an empty selector matches all pods of the namespace)
- **Priority-Based**: The first matching rule in `spec.egress` wins
- **Marking only**: OVN only sets the DSCP field; any prioritization is done by devices outside the cluster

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
- **podSelector** (optional): Pods to apply QoS marking; all pods of the namespace when omitted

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

- **Name**: the CRD schema only accepts `metadata.name: default`, which limits a namespace to one EgressQoS
- **DSCP range check**: 0-63
- **dstCIDR**: must be a valid CIDR (`format: cidr`)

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

After each sync the controller sets a condition of type `Ready-In-Zone-<node-name>` on the EgressQoS, with reason `SetupSucceeded` or `SetupFailed`.

**Step 5.2**: NBDB QoS state

```bash
# Show EgressQoS rows for the namespace
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=backend

# Abridged output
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

The QoS rows are `to-lport` rules on the node switch, so they are evaluated in the switch egress pipeline for every packet the switch delivers to one of its ports, including the port towards the cluster router. A packet is marked when its source IP is in the rule's address set and its destination matches the rule; the rule does not distinguish cluster-internal from external destinations, only `dstCIDR` does.

Example: pod `voip-pod` (`10.128.0.10`, label `app=voip`) sends to `198.51.100.50`.

| Step | Where | DSCP | Comment |
|------|-------|------|---------|
| 1 | Pod | 0 | Pod sends with its own DSCP (0 here) |
| 2 | Node switch, egress QoS stage | **46** | Priority 1000 rule matches: `ip4.src` in `$<as-1>`, `ip4.dst` in `198.51.100.0/24` |
| 3 | Cluster router, gateway router or host, SNAT | 46 | Normal egress path of the pod; nothing on it rewrites DSCP |
| 4 | Node egress interface | 46 | Visible to the external network |

Return traffic is not modified: its source IP is not in the address set.

`syncEgressQoS` deletes and re-creates the namespace's QoS rows on every EgressQoS event, so packets can go unmarked for a short time while an EgressQoS is being updated.

To see the logical flows generated from the QoS rows (the stage name and table number depend on the OVN version):

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl lflow-list <node-name> | grep 'ip.dscp'
```

---

## Traffic Capture with DSCP

### Capture at Pod (Before QoS)

```bash
# On the node: capture in the pod netns
POD_PID=$(crictl inspect $(crictl ps --name <container-name> -q) | jq -r '.info.pid')
nsenter -t $POD_PID -n tcpdump -i eth0 -nn -v

# Sample output (DSCP=0, no marking yet):
# 10:00:00.100 IP (tos 0x0, ttl 64, ...) 10.128.0.10.54321 > 198.51.100.50.80
#                 ^^^ tos 0x0 = DSCP 0
```

### Capture at Node Interface (After QoS)

```bash
# Capture on the node's egress interface (after QoS marking)
tcpdump -i <egress-interface> -nn -v host 198.51.100.50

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
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=backend

# Show QoS details
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl list QoS <qos-uuid>
```

### Check Status

```bash
kubectl get egressqos -n backend default -o jsonpath='{.status.conditions}'
```

### Check Address Sets

```bash
# Show address sets for the namespace's rules (one per rule priority and IP family)
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find address_set external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=backend

# List pod IPs in an address set
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl get address_set <as-name> addresses
```

### Test DSCP Marking

```bash
# Capture on node interface and check DSCP
tcpdump -i <egress-interface> -nn -v -c 10 host <destination> | grep "tos"

# Look for TOS value matching expected DSCP:
# DSCP=46 → TOS=0xB8
# DSCP=34 → TOS=0x88
# DSCP=8  → TOS=0x20
```

---

## Common Issues

Run the `ovn-nbctl` commands in the `nb-ovsdb` container of the `ovnkube-node` pod on the pod's node.

### Issue 1: DSCP Not Set (Still 0)

**Possible Causes**:
1. The EgressQoS is not named `default`
2. Pod doesn't match the rule's `podSelector`, or the destination is outside `dstCIDR`
3. Address set empty: the pod is host-networked, completed, not scheduled, or not on this zone's node
4. The `Ready-In-Zone-<node-name>` condition reports `SetupFailed`

```bash
kubectl get pod -n <namespace> <pod> --show-labels
ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=<namespace>
ovn-nbctl find address_set external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS external_ids:\"k8s.ovn.org/name\"=<namespace>
ovn-nbctl get logical_switch <node-name> qos_rules
```

### Issue 2: Wrong DSCP Value

An earlier rule in `spec.egress` also matches the packet; it has the higher priority (1000 minus the rule index) and wins. Put the more specific rules first.

### Issue 3: External Network Not Honoring DSCP

If the DSCP value is correct on the node's egress interface, the remaining behaviour (trust, remarking, queueing) is decided by the external network.

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Egress IP assignment and SNAT
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic
- [EgressService](egressservice.md) - Service-level egress source IP
- [EgressQoS feature](../../features/cluster-egress-controls/egress-qos.md)
- [EgressQoS Controller](../../controllers/ovn-controller/egressqos-controller.md)
- [EgressQoS CRD](../../api-reference/crds/egressqos.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
