# EgressIP Allocation Flow

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document EgressIP allocation and assignment workflow

---

## Overview

EgressIP allows pods to use a specific, predictable source IP when accessing external networks. Instead of using the node's IP for SNAT, OVN programs the gateway router to use the assigned EgressIP. This is critical for firewall rules, allowlists, and audit trails that depend on source IP.

**Key Concepts**:
- **EgressIP CR**: Defines which pods get assigned EgressIPs and which IPs to use
- **Cluster-Wide Allocation**: Cluster manager assigns EgressIPs to nodes
- **Zone-Level Programming**: Zone controllers program gateway routers with EgressIP NAT rules
- **Node Selection**: Based on `nodeSelector` and node labels/capacity
- **IP Assignment**: EgressIPs assigned from pool, bound to node's external interface

---

## EgressIP Custom Resource

**Example EgressIP CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  # Pods matching this selector get assigned EgressIP
  podSelector:
    matchLabels:
      env: production

  # Namespace selector (optional)
  namespaceSelector:
    matchLabels:
      team: backend

  # List of EgressIPs to assign
  egressIPs:
  - 203.0.113.10
  - 203.0.113.11
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
  - egressIP: 203.0.113.11
    node: node2
```

**Fields**:
- **podSelector**: Pods that will use the EgressIP for egress traffic
- **namespaceSelector**: Limit to pods in matching namespaces
- **egressIPs**: List of IPs to assign (must be in subnet routable to external network)
- **status.items**: Assignment of each EgressIP to a node

---

## High-Level Flow

```
┌──────────────────────────────────────────────────────────────────┐
│ User                                                             │
│   │                                                              │
│   │ kubectl apply -f egressip.yaml                               │
│   ▼                                                              │
│ ┌────────────────────┐                                           │
│ │ K8s API Server     │                                           │
│ │ (etcd)             │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressIP CR                                    │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Cluster Manager    │──────│ EgressIP         │                │
│ │ (ovnkube-cluster-  │      │ Cluster          │                │
│ │  manager)          │      │ Controller       │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Find eligible nodes (capacity, labels)            │
│          │ 2. Assign EgressIP to node                           │
│          │ 3. Update EgressIP.status                            │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐                                           │
│ │ EgressIP Status    │                                           │
│ │ items:             │                                           │
│ │ - egressIP:        │                                           │
│ │     203.0.113.10   │                                           │
│ │   node: node1      │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressIP status update                         │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Zone Controller    │──────│ EgressIP Zone    │                │
│ │ (ovnkube-          │      │ Controller       │                │
│ │  controller)       │      │                  │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Configure EgressIP on node interface (if node1)   │
│          │ 2. Program SNAT rules in gateway router              │
│          │ 3. Add policy routes for pods                        │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ NBDB (node1)       │      │ Gateway Router   │                │
│ │                    │      │ (GR_node1)       │                │
│ │ NAT rules:         │      │                  │                │
│ │ - src=10.128.0.0/24│      │ SNAT:            │                │
│ │   → 203.0.113.10   │      │ Pod IP →         │                │
│ │   (for matching    │      │ 203.0.113.10     │                │
│ │    pods)           │      │                  │                │
│ └────────────────────┘      └──────────────────┘                │
└──────────────────────────────────────────────────────────────────┘
```

---

## Detailed Workflow

### Phase 1: EgressIP CR Creation

**Step 1.1**: User creates EgressIP CR

```bash
kubectl apply -f egressip.yaml
```

**Step 1.2**: API server stores EgressIP CR

```bash
kubectl get egressip production-egressip
NAME                  EGRESSIPS              ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10,203...    <none>          <none>
```

### Phase 2: Cluster Manager Assignment

**Step 2.1**: EgressIP cluster controller watches EgressIP CR

```go
// go-controller/pkg/ovn/controller/egressip/egressip_cluster.go
func (c *EgressIPClusterController) WatchEgressIP() {
    c.watchFactory.AddEgressIPHandler(
        cache.ResourceEventHandlerFuncs{
            AddFunc: func(obj interface{}) {
                eip := obj.(*egressipv1.EgressIP)
                c.assignEgressIPsToNodes(eip)
            },
        },
    )
}
```

**Step 2.2**: Controller finds eligible nodes

```go
// Find nodes eligible for EgressIP assignment
func (c *EgressIPClusterController) findEligibleNodes(eip *egressipv1.EgressIP) []string {
    eligibleNodes := []string{}

    // Get all nodes
    nodes, _ := c.nodeLister.List(labels.Everything())

    for _, node := range nodes {
        // Check node has k8s.ovn.org/egress-assignable annotation
        if node.Annotations["k8s.ovn.org/egress-assignable"] == "" {
            continue
        }

        // Check node capacity (max EgressIPs per node)
        capacity := getNodeEgressIPCapacity(node)
        assigned := c.countAssignedEgressIPs(node.Name)
        if assigned >= capacity {
            continue // Node full
        }

        // Check node selector (if specified in EgressIP CR)
        if eip.Spec.NodeSelector != nil {
            if !nodeMatchesSelector(node, eip.Spec.NodeSelector) {
                continue
            }
        }

        eligibleNodes = append(eligibleNodes, node.Name)
    }

    return eligibleNodes
}
```

**Step 2.3**: Controller assigns EgressIPs to nodes

```go
// Assign EgressIPs to nodes
func (c *EgressIPClusterController) assignEgressIPsToNodes(eip *egressipv1.EgressIP) error {
    eligibleNodes := c.findEligibleNodes(eip)

    // Assign each EgressIP to a node (round-robin or specific strategy)
    assignments := []egressipv1.EgressIPStatusItem{}

    for i, egressIP := range eip.Spec.EgressIPs {
        node := eligibleNodes[i % len(eligibleNodes)]

        assignments = append(assignments, egressipv1.EgressIPStatusItem{
            EgressIP: egressIP,
            Node:     node,
        })
    }

    // Update EgressIP status
    eip.Status.Items = assignments
    _, err := c.egressIPClient.UpdateStatus(context.TODO(), eip, metav1.UpdateOptions{})
    return err
}
```

**Step 2.4**: EgressIP status updated

```bash
kubectl get egressip production-egressip
NAME                  EGRESSIPS              ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10,203...    node1,node2     203.0.113.10,203.0.113.11

kubectl get egressip production-egressip -o yaml
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
  - egressIP: 203.0.113.11
    node: node2
```

### Phase 3: Node Interface Configuration

**Step 3.1**: Zone controller (node1) watches EgressIP status

```go
// go-controller/pkg/ovn/controller/egressip/egressip_zone.go
func (c *EgressIPZoneController) WatchEgressIP() {
    c.watchFactory.AddEgressIPHandler(
        cache.ResourceEventHandlerFuncs{
            UpdateFunc: func(oldObj, newObj interface{}) {
                eip := newObj.(*egressipv1.EgressIP)
                c.syncEgressIPForNode(eip)
            },
        },
    )
}
```

**Step 3.2**: Zone controller configures EgressIP on node interface

If EgressIP is assigned to this node, configure it on external interface:

```bash
# Zone controller executes (on node1)
ip addr add 203.0.113.10/32 dev eth0

# Verify
ip addr show eth0
2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP
    inet 192.168.1.10/24 brd 192.168.1.255 scope global eth0
    inet 203.0.113.10/32 scope global eth0  # ← EgressIP added
```

**Why /32?**
- EgressIP is a single IP, not a subnet
- Used as source IP for SNAT
- Must be routable by external network (requires external router/switch to have route)

**Step 3.3**: Send Gratuitous ARP

```bash
# Zone controller sends GARP to announce EgressIP
arping -c 3 -A -I eth0 203.0.113.10

# External network learns: 203.0.113.10 is at node1's MAC address
```

### Phase 4: Gateway Router NAT Rules

**Step 4.1**: Zone controller programs SNAT rule in gateway router

```go
// Add SNAT rule for pods matching EgressIP
func (c *EgressIPZoneController) addEgressIPSNAT(eip *egressipv1.EgressIP) error {
    // Find pods matching podSelector and namespaceSelector
    pods := c.findMatchingPods(eip.Spec.PodSelector, eip.Spec.NamespaceSelector)

    // Build logical IP set for matching pods
    podIPs := []string{}
    for _, pod := range pods {
        podIPs = append(podIPs, pod.Status.PodIP)
    }

    // Create NAT rule in gateway router
    for _, assignment := range eip.Status.Items {
        if assignment.Node != c.nodeName {
            continue // Not assigned to this node
        }

        nat := &nbdb.NAT{
            Type:        nbdb.NATTypeSNAT,
            LogicalIP:   strings.Join(podIPs, ","),  // e.g., "10.128.0.10,10.128.0.11"
            ExternalIP:  assignment.EgressIP,        // e.g., "203.0.113.10"
            LogicalPort: nil,  // Apply to all ports
            Options: map[string]string{
                "stateless": "false",  // Stateful SNAT
            },
        }

        // Add NAT to gateway router
        ops, err := libovsdbops.CreateOrUpdateNATsOps(c.nbClient, nil, "GR_"+c.nodeName, nat)
        _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    }

    return nil
}
```

**Step 4.2**: NBDB NAT rule created

```bash
# Check NAT rules on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.10"

_uuid               : 12345678-1234-1234-1234-123456789abc
external_ip         : "203.0.113.10"
logical_ip          : "10.128.0.10,10.128.0.11"  # Pod IPs matching selector
logical_port        : []
options             : {stateless="false"}
type                : snat

# List all NAT rules on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-nat-list GR_node1

TYPE             EXTERNAL_IP        LOGICAL_IP            EXTERNAL_MAC         LOGICAL_PORT
snat             203.0.113.10       10.128.0.10
snat             203.0.113.10       10.128.0.11
```

### Phase 5: Logical Switch Port Group (Optimization)

**Step 5.1**: Create port group for matching pods

Instead of listing individual pod IPs in NAT rule, use port group for efficiency:

```go
// Create port group for EgressIP-matching pods
func (c *EgressIPZoneController) createEgressIPPortGroup(eip *egressipv1.EgressIP) error {
    pgName := fmt.Sprintf("egressip_%s", eip.Name)

    // Find matching pod LSPs
    matchingLSPs := []string{}
    for _, pod := range c.findMatchingPods(eip.Spec.PodSelector, eip.Spec.NamespaceSelector) {
        lspName := fmt.Sprintf("%s_%s", pod.Namespace, pod.Name)
        matchingLSPs = append(matchingLSPs, lspName)
    }

    // Create port group
    pg := &nbdb.PortGroup{
        Name:  pgName,
        Ports: matchingLSPs,
        ExternalIDs: map[string]string{
            "egressip": eip.Name,
        },
    }

    ops, err := libovsdbops.CreateOrUpdatePortGroupsOps(c.nbClient, nil, pg)
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)

    return nil
}
```

**Step 5.2**: Reference port group in policy routes

Port group allows efficient updates when pods are added/removed.

---

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant K8s API Server
    participant EgressIP Cluster Controller
    participant EgressIP Zone Controller (node1)
    participant NBDB (node1)
    participant Node Interface (eth0)
    participant Gateway Router

    User->>K8s API Server: Create EgressIP CR
    K8s API Server->>K8s API Server: Store EgressIP CR
    K8s API Server->>EgressIP Cluster Controller: Watch: EgressIP added

    EgressIP Cluster Controller->>EgressIP Cluster Controller: Find eligible nodes
    EgressIP Cluster Controller->>EgressIP Cluster Controller: Check node capacity
    EgressIP Cluster Controller->>EgressIP Cluster Controller: Apply node selector
    EgressIP Cluster Controller->>EgressIP Cluster Controller: Assign EgressIPs to nodes

    EgressIP Cluster Controller->>K8s API Server: Update EgressIP status
    K8s API Server->>EgressIP Zone Controller (node1): Watch: EgressIP status updated

    EgressIP Zone Controller (node1)->>EgressIP Zone Controller (node1): Check if assigned to node1
    EgressIP Zone Controller (node1)->>Node Interface (eth0): Add EgressIP (ip addr add)
    EgressIP Zone Controller (node1)->>Node Interface (eth0): Send Gratuitous ARP

    EgressIP Zone Controller (node1)->>EgressIP Zone Controller (node1): Find matching pods
    EgressIP Zone Controller (node1)->>NBDB (node1): Create port group for pods
    EgressIP Zone Controller (node1)->>NBDB (node1): Add SNAT rule (pod IPs → EgressIP)
    NBDB (node1)-->>EgressIP Zone Controller (node1): NAT rule created

    EgressIP Zone Controller (node1)->>Gateway Router: NAT rule programmed

    Note over Gateway Router: Egress traffic from matching pods now SNATted to 203.0.113.10
```

---

## Node Eligibility and Capacity

### Node Annotation: egress-assignable

**Nodes must be annotated** to be eligible for EgressIP assignment:

```yaml
apiVersion: v1
kind: Node
metadata:
  name: node1
  annotations:
    k8s.ovn.org/egress-assignable: ""  # Empty value = assignable
```

**Mark node as assignable**:

```bash
kubectl annotate node node1 k8s.ovn.org/egress-assignable=""
```

**Mark node as NOT assignable** (remove EgressIPs):

```bash
kubectl annotate node node1 k8s.ovn.org/egress-assignable-
```

### Node Capacity

**Default capacity**: Unlimited (but constrained by available IPs on subnet)

**Custom capacity** (limit EgressIPs per node):

```yaml
apiVersion: v1
kind: Node
metadata:
  name: node1
  annotations:
    k8s.ovn.org/egress-assignable: ""
    k8s.ovn.org/egress-ip-capacity: "10"  # Max 10 EgressIPs on this node
```

**Capacity enforcement**:
```go
// Cluster controller checks capacity before assignment
capacity := getNodeEgressIPCapacity(node)  // Returns 10
assigned := countAssignedEgressIPs(node)   // Returns 8
available := capacity - assigned           // 2 slots available
```

---

## EgressIP Assignment Strategies

### Strategy 1: Round-Robin (Default)

Distribute EgressIPs evenly across eligible nodes.

```go
// Round-robin assignment
for i, egressIP := range eip.Spec.EgressIPs {
    node := eligibleNodes[i % len(eligibleNodes)]
    assign(egressIP, node)
}
```

**Example**:
```
EgressIPs: [203.0.113.10, 203.0.113.11, 203.0.113.12]
Eligible Nodes: [node1, node2]

Assignment:
- 203.0.113.10 → node1
- 203.0.113.11 → node2
- 203.0.113.12 → node1
```

### Strategy 2: Node Selector

**Assign only to nodes matching selector**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  nodeSelector:
    matchLabels:
      egress-zone: us-east-1a  # Only assign to nodes in this zone
  egressIPs:
  - 203.0.113.10
```

**Nodes must have matching label**:

```bash
kubectl label node node1 egress-zone=us-east-1a
```

### Strategy 3: Capacity-Aware

**Prefer nodes with more available capacity**:

```go
// Sort nodes by available capacity (descending)
sort.Slice(eligibleNodes, func(i, j int) bool {
    capI := getNodeCapacity(eligibleNodes[i]) - countAssigned(eligibleNodes[i])
    capJ := getNodeCapacity(eligibleNodes[j]) - countAssigned(eligibleNodes[j])
    return capI > capJ
})

// Assign to node with most capacity
for _, egressIP := range eip.Spec.EgressIPs {
    node := eligibleNodes[0]  // Node with most capacity
    assign(egressIP, node)
    updateCapacity(node)
}
```

---

## Pod Matching

### Pod Selector

**Match pods by label**:

```yaml
spec:
  podSelector:
    matchLabels:
      env: production
      tier: backend
```

**Matching logic**:
```go
func (c *EgressIPZoneController) findMatchingPods(podSelector *metav1.LabelSelector) []*corev1.Pod {
    selector, _ := metav1.LabelSelectorAsSelector(podSelector)
    pods, _ := c.podLister.List(selector)
    return pods
}
```

### Namespace Selector

**Limit to pods in matching namespaces**:

```yaml
spec:
  namespaceSelector:
    matchLabels:
      team: backend
  podSelector:
    matchLabels:
      env: production
```

**Combined logic**: Pod must match both selectors.

```go
// Pod must be in matching namespace AND have matching labels
func (c *EgressIPZoneController) findMatchingPods(
    podSelector *metav1.LabelSelector,
    namespaceSelector *metav1.LabelSelector,
) []*corev1.Pod {
    matchingPods := []*corev1.Pod{}

    // Get matching namespaces
    nsSelector, _ := metav1.LabelSelectorAsSelector(namespaceSelector)
    namespaces, _ := c.namespaceLister.List(nsSelector)

    // Get matching pods in those namespaces
    podSel, _ := metav1.LabelSelectorAsSelector(podSelector)
    for _, ns := range namespaces {
        pods, _ := c.podLister.Pods(ns.Name).List(podSel)
        matchingPods = append(matchingPods, pods...)
    }

    return matchingPods
}
```

---

## Verification Commands

### Check EgressIP Status

```bash
# Get EgressIP CR
kubectl get egressip production-egressip

# Check assignments
kubectl get egressip production-egressip -o yaml | grep -A10 status

# Show which nodes have EgressIPs
kubectl get egressip -o custom-columns=NAME:.metadata.name,EGRESSIPS:.spec.egressIPs,NODES:.status.items[*].node
```

### Check Node Interface

```bash
# On node1, check if EgressIP is configured
ip addr show eth0 | grep 203.0.113.10

# Should show:
# inet 203.0.113.10/32 scope global eth0
```

### Check Gateway Router NAT Rules

```bash
# List NAT rules on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-nat-list GR_node1

# Check specific EgressIP SNAT rule
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.10"
```

### Check Port Group

```bash
# List port groups
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list port_group | grep egressip

# Show port group details
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find port_group external_ids:egressip=production-egressip
```

### Check Pod Matching

```bash
# Find pods matching EgressIP selectors
kubectl get pods -l env=production,tier=backend -A

# Check if pod's namespace matches namespace selector
kubectl get namespace backend -o yaml | grep -A5 labels
```

---

## Common Issues

### Issue 1: EgressIP Not Assigned to Any Node

**Symptom**:
```bash
kubectl get egressip production-egressip
NAME                  EGRESSIPS        ASSIGNED NODE   ASSIGNED EGRESSIPS
production-egressip   203.0.113.10     <none>          <none>
```

**Possible Causes**:
1. No nodes marked as egress-assignable
2. All nodes at capacity
3. Node selector doesn't match any nodes

**Debug**:

```bash
# Check which nodes are egress-assignable
kubectl get nodes -o json | jq -r '.items[] | select(.metadata.annotations["k8s.ovn.org/egress-assignable"] != null) | .metadata.name'

# Check node capacity
kubectl get nodes -o json | jq -r '.items[] | {name: .metadata.name, capacity: .metadata.annotations["k8s.ovn.org/egress-ip-capacity"], assignable: .metadata.annotations["k8s.ovn.org/egress-assignable"]}'

# Check cluster manager logs
kubectl logs -n ovn-kubernetes ovnkube-cluster-manager-<pod> | grep EgressIP
```

**Fix**: Annotate nodes as egress-assignable:

```bash
kubectl annotate node node1 k8s.ovn.org/egress-assignable=""
```

### Issue 2: EgressIP Not Configured on Node Interface

**Symptom**: EgressIP assigned but not on interface

```bash
ip addr show eth0 | grep 203.0.113.10
# (no output - IP not configured)
```

**Possible Causes**:
1. Zone controller not running on node
2. Zone controller doesn't have permissions
3. Interface name mismatch

**Debug**:

```bash
# Check zone controller logs on node
kubectl logs -n ovn-kubernetes ovnkube-node-node1 -c ovnkube-controller | grep EgressIP

# Check for errors configuring interface
kubectl logs -n ovn-kubernetes ovnkube-node-node1 -c ovnkube-controller | grep "ip addr add"
```

**Fix**: Restart zone controller or check permissions.

### Issue 3: NAT Rule Not Created

**Symptom**: EgressIP assigned and configured, but no NAT rule

**Debug**:

```bash
# Check NAT rules
ovn-nbctl lr-nat-list GR_node1 | grep 203.0.113.10

# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-node1 -c ovnkube-controller | grep SNAT
```

**Possible Causes**:
1. No matching pods found
2. NBDB connection issue

**Fix**: Verify pod selector matches pods, check NBDB connectivity.

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Packet flow with EgressIP SNAT
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic
- [EgressService](egressservice.md) - Service-level egress IP assignment
- [EgressIP Cluster Controller](../../controllers/cluster-manager/egressip-cluster.md) - Cluster-level assignment logic
- [EgressIP Zone Controller](../../controllers/ovn-controller/egressip-zone-controller.md) - Node-level programming

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial EgressIP allocation flow (Phase 4, Week 19) |
