# EgressIP Traffic Flow

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document egress traffic flow with EgressIP SNAT

---

## Overview

When a pod with an assigned EgressIP accesses external networks, OVN performs SNAT (Source Network Address Translation) at the gateway router to replace the pod's IP with the EgressIP. This ensures external destinations see traffic coming from the predictable EgressIP rather than the node's IP.

**Key Concepts**:
- **SNAT**: Source NAT from Pod IP to EgressIP at gateway router
- **Policy Routing**: Routes matching pods through gateway router
- **External Routing**: External network must route EgressIP back to correct node
- **Return Traffic**: Un-SNAT happens automatically via conntrack

---

## Traffic Flow Scenario

**Topology**:
```
┌─────────────────────────────────────────────────────────────────┐
│ Node 1                                                          │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ Backend Pod  │                                               │
│  │ (with        │                                               │
│  │ EgressIP)    │                                               │
│  │              │                                               │
│  │ 10.128.0.10  │                                               │
│  └──────┬───────┘                                               │
│         │                                                       │
│         │ Access external:                                      │
│         │ curl https://api.example.com                          │
│         │                                                       │
│         │           Node Switch (node1)                         │
│         │     ┌──────────────────────────┐                      │
│         └────►│ Route to gateway router  │                      │
│               └────────┬─────────────────┘                      │
│                        │                                        │
│               ┌────────▼─────────┐                              │
│               │ Gateway Router   │                              │
│               │ (GR_node1)       │                              │
│               │                  │                              │
│               │ NAT Rule:        │                              │
│               │ 10.128.0.10 →    │                              │
│               │ 203.0.113.10     │                              │
│               │ (SNAT)           │                              │
│               └────────┬─────────┘                              │
│                        │                                        │
│               ┌────────▼─────────┐                              │
│               │ External Switch  │                              │
│               │ eth0 (node1)     │                              │
│               │ 192.168.1.10     │                              │
│               │                  │                              │
│               │ EgressIP:        │                              │
│               │ 203.0.113.10/32  │                              │
│               └────────┬─────────┘                              │
└─────────────────────────┼─────────────────────────────────────────┘
                          │
                          │ Source IP: 203.0.113.10
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│ External Network                                                │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ External     │                                               │
│  │ Destination  │                                               │
│  │              │                                               │
│  │ api.example. │                                               │
│  │ com          │                                               │
│  │ 198.51.100.10│                                               │
│  └──────────────┘                                               │
└─────────────────────────────────────────────────────────────────┘

EgressIP CR: production-egressip
  Pod Selector: env=production
  EgressIP: 203.0.113.10
  Assigned Node: node1
```

**Test Setup**:

```bash
# Create EgressIP
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  egressIPs:
  - 203.0.113.10
  podSelector:
    matchLabels:
      env: production
EOF

# Wait for assignment
kubectl get egressip production-egressip
NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10     node1           203.0.113.10

# Create pod with matching label
kubectl run backend --image=curlimages/curl --labels=env=production \
  --command -- sleep 3600

# Test external access
kubectl exec backend -- curl -v https://api.example.com
```

---

## Packet Flow - Pod to External (with EgressIP)

### Scenario 1: Pod on Same Node as Assigned EgressIP

**Pod accesses external destination**:

```bash
# From pod (10.128.0.10) on node1
kubectl exec backend -- curl https://api.example.com
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Pod netns | 10.128.0.10:54321 | 198.51.100.10:443 | Pod sends to external |
| 2 | veth (host side) | 10.128.0.10:54321 | 198.51.100.10:443 | Packet enters OVS br-int |
| 3 | Node switch (ingress) | 10.128.0.10:54321 | 198.51.100.10:443 | Port security check |
| 4 | Node switch (routing) | 10.128.0.10:54321 | 198.51.100.10:443 | Route to gateway router |
| 5 | Cluster router | 10.128.0.10:54321 | 198.51.100.10:443 | Forward to gateway router |
| 6 | Join switch | 10.128.0.10:54321 | 198.51.100.10:443 | Cluster router → GR |
| 7 | Gateway router (ingress) | 10.128.0.10:54321 | 198.51.100.10:443 | Enter GR_node1 |
| 8 | Gateway router (NAT match) | 10.128.0.10:54321 | 198.51.100.10:443 | Match SNAT rule |
| 9 | Gateway router (SNAT) | **203.0.113.10:12345** | 198.51.100.10:443 | **Source changed to EgressIP** |
| 10 | External switch | 203.0.113.10:12345 | 198.51.100.10:443 | Exit via eth0 |
| 11 | eth0 (node1) | 203.0.113.10:12345 | 198.51.100.10:443 | Packet on physical network |
| 12 | External network | 203.0.113.10:12345 | 198.51.100.10:443 | Route to destination |
| 13 | External destination | 203.0.113.10:12345 | 198.51.100.10:443 | Destination receives |

**Return Traffic (External → Pod)**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | External destination | 198.51.100.10:443 | 203.0.113.10:12345 | Reply sent |
| 2 | External network | 198.51.100.10:443 | 203.0.113.10:12345 | Route to node1 (203.0.113.10) |
| 3 | eth0 (node1) | 198.51.100.10:443 | 203.0.113.10:12345 | Packet arrives at node |
| 4 | External switch | 198.51.100.10:443 | 203.0.113.10:12345 | Enter OVN |
| 5 | Gateway router (conntrack) | 198.51.100.10:443 | 203.0.113.10:12345 | Match existing connection |
| 6 | Gateway router (un-SNAT) | 198.51.100.10:443 | **10.128.0.10:54321** | **Dest restored to pod IP** |
| 7 | Join switch | 198.51.100.10:443 | 10.128.0.10:54321 | GR → cluster router |
| 8 | Cluster router | 198.51.100.10:443 | 10.128.0.10:54321 | Route to node switch |
| 9 | Node switch | 198.51.100.10:443 | 10.128.0.10:54321 | Route to pod |
| 10 | OVS br-int | 198.51.100.10:443 | 10.128.0.10:54321 | Output to veth |
| 11 | Pod netns | 198.51.100.10:443 | 10.128.0.10:54321 | Pod receives reply |

**Key Observations**:
- **SNAT at step 9**: Pod IP (10.128.0.10) → EgressIP (203.0.113.10)
- **Source port allocated**: 12345 (translated from 54321, managed by conntrack)
- **External destination sees**: Source IP = 203.0.113.10 (EgressIP)
- **Return traffic**: Routed to node1 (where 203.0.113.10 is configured)
- **Un-SNAT at step 6**: Connection tracking restores destination to pod IP

---

## Packet Flow - Pod on Different Node than Assigned EgressIP

### Scenario 2: Pod on Node2, EgressIP Assigned to Node1

**Pod on node2 accesses external, but EgressIP is on node1**:

```bash
# Pod on node2 (10.128.1.10)
# EgressIP (203.0.113.10) assigned to node1

kubectl exec backend -- curl https://api.example.com
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Pod netns (node2) | 10.128.1.10:54321 | 198.51.100.10:443 | Pod sends to external |
| 2 | OVS br-int (node2) | 10.128.1.10:54321 | 198.51.100.10:443 | Packet enters switch |
| 3 | Node switch (node2) | 10.128.1.10:54321 | 198.51.100.10:443 | Check EgressIP policy |
| 4 | Node switch (node2) | 10.128.1.10:54321 | 198.51.100.10:443 | **Redirect to node1 GR** |
| 5 | Cluster router (node2) | 10.128.1.10:54321 | 198.51.100.10:443 | Route to transit switch |
| 6 | Transit switch | 10.128.1.10:54321 | 198.51.100.10:443 | **Cross-zone tunnel (Geneve)** |
| 7 | Cluster router (node1) | 10.128.1.10:54321 | 198.51.100.10:443 | Receive from transit |
| 8 | Join switch (node1) | 10.128.1.10:54321 | 198.51.100.10:443 | Route to GR_node1 |
| 9 | Gateway router (node1) | 10.128.1.10:54321 | 198.51.100.10:443 | Enter GR_node1 |
| 10 | Gateway router (SNAT) | **203.0.113.10:12345** | 198.51.100.10:443 | **SNAT to EgressIP** |
| 11 | eth0 (node1) | 203.0.113.10:12345 | 198.51.100.10:443 | Exit via node1 interface |
| 12 | External network | 203.0.113.10:12345 | 198.51.100.10:443 | Route to destination |
| 13 | External destination | 203.0.113.10:12345 | 198.51.100.10:443 | Destination receives |

**Return Traffic (External → Pod on Node2)**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | External destination | 198.51.100.10:443 | 203.0.113.10:12345 | Reply sent |
| 2 | External network | 198.51.100.10:443 | 203.0.113.10:12345 | Route to node1 |
| 3 | eth0 (node1) | 198.51.100.10:443 | 203.0.113.10:12345 | Packet arrives |
| 4 | Gateway router (node1) | 198.51.100.10:443 | 203.0.113.10:12345 | Conntrack match |
| 5 | Gateway router (un-SNAT) | 198.51.100.10:443 | **10.128.1.10:54321** | **Dest → pod on node2** |
| 6 | Join switch (node1) | 198.51.100.10:443 | 10.128.1.10:54321 | Route to cluster router |
| 7 | Cluster router (node1) | 198.51.100.10:443 | 10.128.1.10:54321 | Route to node2 subnet |
| 8 | Transit switch | 198.51.100.10:443 | 10.128.1.10:54321 | **Cross-zone tunnel** |
| 9 | Cluster router (node2) | 198.51.100.10:443 | 10.128.1.10:54321 | Receive from transit |
| 10 | Node switch (node2) | 198.51.100.10:443 | 10.128.1.10:54321 | Route to pod |
| 11 | OVS br-int (node2) | 198.51.100.10:443 | 10.128.1.10:54321 | Output to veth |
| 12 | Pod netns (node2) | 198.51.100.10:443 | 10.128.1.10:54321 | Pod receives reply |

**Key Observations**:
- **Cross-zone redirect**: Pod on node2 → Transit switch → Node1 gateway router
- **SNAT on node1**: Only node1 has the EgressIP, so SNAT happens there
- **Return path**: Same route back (node1 → transit → node2)
- **Additional latency**: ~2ms for cross-node tunnel vs same-node

---

## OVN Database State

### NBDB NAT Rule for EgressIP

```bash
# Show NAT rule on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.10"

_uuid               : 12345678-1234-1234-1234-123456789abc
external_ip         : "203.0.113.10"
external_mac        : []
logical_ip          : "10.128.0.10"  # Pod IP with matching label
logical_port        : []
options             : {stateless="false"}
type                : snat

# List all SNAT rules
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-nat-list GR_node1

TYPE             EXTERNAL_IP        LOGICAL_IP            EXTERNAL_MAC         LOGICAL_PORT
snat             203.0.113.10       10.128.0.10
```

**NAT Rule Fields**:
- **type**: `snat` (Source NAT)
- **logical_ip**: Pod IP (or IP range) that matches EgressIP selector
- **external_ip**: EgressIP to use as source
- **options.stateless**: `false` = stateful SNAT (connection tracking)

### NBDB Logical Router Policies (Policy-Based Routing)

**Policy route to redirect cross-node traffic**:

```bash
# Show logical router policies for EgressIP redirect
kubectl exec -n ovn-kubernetes ovnkube-node-node2 -c northd -- \
  ovn-nbctl find logical_router_policy priority=102

_uuid               : abcd1234-5678-90ab-cdef-123456789abc
action              : reroute
match               : "ip4.src == 10.128.1.10 && ip4.dst != 10.128.0.0/14"
nexthops            : ["100.64.0.1"]  # Transit switch IP for node1
options             : {}
priority            : 102

# Explanation:
# - match: Traffic from pod 10.128.1.10 to external (not cluster network)
# - action: reroute via transit switch to node1
# - nexthops: Transit switch IP that routes to node1 gateway router
```

**Why Policy Route?**
- Pod on node2 needs to send egress traffic via node1 gateway router (where EgressIP is assigned)
- Normal routing would send directly from node2 → external (wrong source IP)
- Policy route overrides: node2 → transit → node1 → external (correct EgressIP SNAT)

---

## SBDB Logical Flows

### SNAT Flow at Gateway Router

```bash
# Show logical flows for SNAT on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list GR_node1 | grep "nat_snat"

table=3(lr_out_snat), priority=120, match=(ip4 && ip4.src == 10.128.0.10),
    action=(ct_snat(203.0.113.10);)
```

**Flow Breakdown**:
- **table=3**: `lr_out_snat` (Logical Router Egress SNAT)
- **priority=120**: High priority for EgressIP SNAT (overrides default node IP SNAT)
- **match**: `ip4.src == 10.128.0.10` (pod with EgressIP)
- **action**: `ct_snat(203.0.113.10)` - Connection tracking SNAT to EgressIP

### Policy Route Flow (Cross-Node)

```bash
# Show policy route flow on node2
kubectl exec -n ovn-kubernetes ovnkube-node-node2 -c northd -- \
  ovn-sbctl lflow-list ovn_cluster_router | grep "ip4.src == 10.128.1.10"

table=10(lr_in_policy), priority=102, match=(ip4.src == 10.128.1.10 && ip4.dst != 10.128.0.0/14),
    action=(ip.ttl--; reg8[0..15] = 0; reg0 = 100.64.0.1; reg1 = 100.64.0.1; eth.src = 0a:58:64:40:00:01; outport = "rtos-node1"; next;)
```

**Flow Breakdown**:
- **match**: Pod IP and destination is external (not cluster network)
- **action**: Reroute via transit switch to node1
- **reg0/reg1**: Next hop IP (transit switch)
- **outport**: `rtos-node1` (router-to-switch port to transit switch)

---

## OpenFlow Rules in OVS

### SNAT OpenFlow Table

```bash
# Show OpenFlow flows for SNAT on node1
ovs-ofctl dump-flows br-int table=3 | grep "nw_src=10.128.0.10"

table=3, priority=120, ip, nw_src=10.128.0.10
    actions=ct(commit,table=4,nat(src=203.0.113.10))
```

**OpenFlow Actions**:
- **ct(commit,...)**: Commit connection to conntrack
- **nat(src=203.0.113.10)**: Perform SNAT to EgressIP

**Connection Tracking Entry**:

```bash
# Show conntrack entry for EgressIP connection
ovs-appctl dpctl/dump-conntrack | grep "203.0.113.10"

tcp,orig=(src=10.128.0.10,dst=198.51.100.10,sport=54321,dport=443),
    reply=(src=198.51.100.10,dst=203.0.113.10,sport=443,dport=12345),
    protoinfo=(state=ESTABLISHED)
```

**Conntrack Mapping**:
- **orig**: Pod IP → External IP (before SNAT)
- **reply**: External IP → EgressIP (after SNAT, as seen by external)
- **Source port translation**: 54321 → 12345 (managed by conntrack)

---

## Traffic Capture Examples

### Capture at Pod

```bash
# Get pod PID
POD_PID=$(crictl inspect $(crictl ps --name backend -q) | jq -r '.info.pid')

# Enter pod netns and capture
nsenter -t $POD_PID -n tcpdump -i eth0 -nn host 198.51.100.10

# Sample output:
# 10:00:00.100 IP 10.128.0.10.54321 > 198.51.100.10.443: Flags [S], seq 1000
# 10:00:00.105 IP 198.51.100.10.443 > 10.128.0.10.54321: Flags [S.], seq 2000, ack 1001
```

**Pod sees**: Source IP = 10.128.0.10 (pod IP), not EgressIP

### Capture at Node Interface (eth0)

```bash
# Capture on eth0 (external interface)
tcpdump -i eth0 -nn host 203.0.113.10

# Sample output:
# 10:00:00.102 IP 203.0.113.10.12345 > 198.51.100.10.443: Flags [S], seq 1000
# 10:00:00.105 IP 198.51.100.10.443 > 203.0.113.10.12345: Flags [S.], seq 2000, ack 1001
```

**External interface sees**: Source IP = 203.0.113.10 (EgressIP), after SNAT

### Capture at External Destination

```bash
# On external server (198.51.100.10)
tcpdump -i eth0 -nn host 203.0.113.10

# Sample output:
# 10:00:00.103 IP 203.0.113.10.12345 > 198.51.100.10.443: Flags [S], seq 1000
# 10:00:00.104 IP 198.51.100.10.443 > 203.0.113.10.12345: Flags [S.], seq 2000, ack 1001
```

**External destination sees**: Source IP = 203.0.113.10 (EgressIP)

---

## Comparison: With vs Without EgressIP

### Without EgressIP (Default SNAT)

**Default behavior**: Pod egress traffic is SNATted to node IP.

| Step | Where | srcIP | Comment |
|------|-------|-------|---------|
| 1 | Pod | 10.128.0.10 | Pod sends |
| 2 | Gateway router | **192.168.1.10** | **SNAT to node IP** |
| 3 | External | 192.168.1.10 | Destination sees node IP |

**External sees**: Source IP = 192.168.1.10 (node IP)

### With EgressIP

**EgressIP behavior**: Pod egress traffic is SNATted to EgressIP.

| Step | Where | srcIP | Comment |
|------|-------|-------|---------|
| 1 | Pod | 10.128.0.10 | Pod sends |
| 2 | Gateway router | **203.0.113.10** | **SNAT to EgressIP** |
| 3 | External | 203.0.113.10 | Destination sees EgressIP |

**External sees**: Source IP = 203.0.113.10 (EgressIP)

**Key Difference**: Predictable, stable source IP with EgressIP vs dynamic node IP.

---

## EgressIP Failover

### Node Failure Scenario

**What happens when node1 (with EgressIP) fails?**

```bash
# Before failure
kubectl get egressip production-egressip
NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10     node1           203.0.113.10

# Node1 goes down
kubectl get nodes
NAME    STATUS     ROLES    AGE
node1   NotReady   worker   10d  # ← Down
node2   Ready      worker   10d
node3   Ready      worker   10d
```

**Cluster manager detects node failure and reassigns**:

```bash
# After ~30s (default reconciliation period)
kubectl get egressip production-egressip
NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10     node2           203.0.113.10
#                                      ^^^^^ Reassigned to node2
```

**Timeline**:
1. **T+0s**: Node1 fails
2. **T+30s**: Cluster manager detects node1 NotReady
3. **T+30s**: EgressIP reassigned to node2
4. **T+31s**: Zone controller on node2 configures EgressIP on eth0
5. **T+31s**: Zone controller sends Gratuitous ARP
6. **T+32s**: NAT rule created on GR_node2
7. **T+35s**: Traffic resumes with EgressIP via node2

**Connection Impact**:
- **Existing connections**: Broken (source IP changed nodes)
- **New connections**: Establish successfully via node2
- **Downtime**: ~5-10 seconds for failover

---

## Verification Commands

### Check EgressIP SNAT Rules

```bash
# List NAT rules on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-nat-list GR_node1

# Check specific EgressIP SNAT rule
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.10"
```

### Test External Access from Pod

```bash
# From pod, check what source IP external destination sees
kubectl exec backend -- curl -s https://ifconfig.me
# Should return: 203.0.113.10 (EgressIP)

# Compare to pod without EgressIP
kubectl run test --rm -it --image=curlimages/curl -- curl -s https://ifconfig.me
# Returns: 192.168.1.10 (node IP)
```

### Check Connection Tracking

```bash
# On node1, show conntrack entries for EgressIP
ovs-appctl dpctl/dump-conntrack | grep "203.0.113.10"

# Look for SNAT mappings
# orig=(src=<pod-ip>,dst=<external-ip>,...) reply=(src=<external-ip>,dst=<egressip>,...)
```

### Check Policy Routes (Cross-Node)

```bash
# On node2, check policy route to redirect to node1
kubectl exec -n ovn-kubernetes ovnkube-node-node2 -c northd -- \
  ovn-nbctl find logical_router_policy match~"10.128.1.10"
```

---

## Common Issues

### Issue 1: Pod Still Using Node IP (Not EgressIP)

**Symptom**: Pod egress traffic shows node IP instead of EgressIP

```bash
kubectl exec backend -- curl -s https://ifconfig.me
# Returns: 192.168.1.10 (node IP) instead of 203.0.113.10 (EgressIP)
```

**Possible Causes**:
1. Pod doesn't match EgressIP selector
2. NAT rule not created
3. NAT rule priority too low (default SNAT takes precedence)

**Debug**:

```bash
# Check pod labels match selector
kubectl get pod backend --show-labels
kubectl get egressip production-egressip -o yaml | grep -A5 podSelector

# Check NAT rule exists
ovn-nbctl lr-nat-list GR_node1 | grep 203.0.113.10

# Check NAT rule priority (should be >100)
ovn-nbctl find NAT type=snat external_ip="203.0.113.10"
```

**Fix**: Verify pod labels, restart zone controller if NAT rule missing.

### Issue 2: External Routing Issue

**Symptom**: Packets leave with EgressIP but return traffic doesn't reach pod

**Possible Causes**:
1. External network doesn't have route to EgressIP
2. EgressIP not configured on node interface
3. Asymmetric routing (return path goes to wrong node)

**Debug**:

```bash
# Check EgressIP configured on interface
ip addr show eth0 | grep 203.0.113.10

# Ping EgressIP from external network
ping 203.0.113.10

# Check external router has route
# (on external router)
ip route | grep 203.0.113.10
```

**Fix**: Configure external route, verify EgressIP on interface, send GARP.

### Issue 3: Cross-Node Policy Route Not Working

**Symptom**: Pod on node2 can't access external (EgressIP on node1)

**Debug**:

```bash
# Check policy route exists
ovn-nbctl find logical_router_policy match~"<pod-ip>"

# Check transit switch connectivity
ovn-nbctl show | grep "rtos-node1"

# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-node2 -c ovnkube-controller | grep EgressIP
```

**Fix**: Verify transit switch configuration, check policy route priority.

---

## Performance Considerations

### SNAT Overhead

| Metric | Value | Notes |
|--------|-------|-------|
| **SNAT latency** | ~100µs | Gateway router NAT processing |
| **Conntrack lookup** | ~20µs | Existing connection match |
| **Cross-node redirect** | ~2ms | Additional latency for transit tunnel |

### Scalability

| Limit | Value | Notes |
|-------|-------|-------|
| **EgressIPs per node** | ~100 | Limited by node interface capacity |
| **Pods per EgressIP** | Unlimited | Single NAT rule can match many pods |
| **Concurrent connections** | 64k per EgressIP | NAT port exhaustion limit |

---

## See Also

- [EgressIP Allocation](egressip-allocation.md) - EgressIP assignment workflow
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic
- [EgressService](egressservice.md) - Service-level egress IP assignment
- [EgressIP Zone Controller](../../controllers/ovn-controller/egressip-zone-controller.md) - Zone-level programming

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial EgressIP traffic flow (Phase 4, Week 19) |

<!-- code-validated: d1130b92a 2026-12-01 -->
