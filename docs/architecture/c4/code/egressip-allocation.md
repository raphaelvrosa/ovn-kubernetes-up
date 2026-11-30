# C4: EgressIP Allocation Code Diagram

> **Level**: Code (C4)
> **Last Updated**: 2026-04-16
> **Scenario**: EgressIP allocation and configuration flow
> **Description**: Detailed code-level flow for EgressIP from cluster-manager assignment to zone controller SNAT configuration

---

## Overview

This diagram shows the detailed code-level interactions when an EgressIP is created and assigned to nodes. The flow involves **two controllers**:

1. **EgressIP Cluster Controller** (cluster-manager): Assigns EgressIPs to nodes
2. **EgressIP Zone Controller** (ovnkube-controller per node): Configures local SNAT

**Key Characteristics**:
- Cluster-manager selects nodes based on labels and capacity
- Zone controllers watch EgressIP assignments and configure local NBDB
- Distributed configuration (each zone configures its own SNAT)
- Health monitoring for node reachability

---

## Scenario: EgressIP Creation and Assignment

**Given**:
- Kubernetes cluster with 3 worker nodes
- Node-1 labeled: `k8s.ovn.org/egress-assignable: ""`
- Node-2 labeled: `k8s.ovn.org/egress-assignable: ""`
- Namespace `production` with pods running on various nodes

**EgressIP CRD**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: prod-egressip
spec:
  egressIPs:
  - 192.168.1.100
  namespaceSelector:
    matchLabels:
      name: production
```

**Expected Result**:
- Cluster-manager assigns `192.168.1.100` to Node-1 (or Node-2)
- Zone controller on assigned node:
  1. Creates Logical_Router_Policy to reroute traffic from `production` pods
  2. Creates NAT rule to SNAT to `192.168.1.100`
  3. Configures secondary IP on node interface (cloud integration)

---

## Code-Level Sequence Diagram

```mermaid
sequenceDiagram
    participant User as kubectl
    participant KubeAPI as kube-apiserver
    participant WF_CM as WatchFactory<br/>(Cluster Manager)
    participant EIPCluster as EgressIPClusterController<br/>(cluster-manager)
    participant HealthCheck as Health Check
    participant WF_Zone as WatchFactory<br/>(Zone 1)
    participant EIPZone as EgressIPZoneController<br/>(Zone 1)
    participant NBDB as Local NBDB<br/>(Zone 1)

    Note over User,NBDB: EgressIP Creation Phase

    User->>KubeAPI: kubectl create -f egressip.yaml
    KubeAPI-->>User: EgressIP created

    KubeAPI->>WF_CM: EgressIP ADDED event
    WF_CM->>EIPCluster: onEgressIPAdd(egressIP)

    EIPCluster->>EIPCluster: Code: reconcileEgressIP(egressIP)

    EIPCluster->>KubeAPI: List nodes with<br/>label: k8s.ovn.org/egress-assignable
    KubeAPI-->>EIPCluster: [node-1, node-2]

    EIPCluster->>EIPCluster: Code: selectNodeForEgressIP(nodes, egressIP)
    EIPCluster->>EIPCluster: Check node capacity:<br/>- Current EgressIP count<br/>- Max capacity (default: unlimited)

    EIPCluster->>HealthCheck: Check node reachability
    HealthCheck->>HealthCheck: gRPC health check to node-1<br/>or TCP check to mgmt IP
    HealthCheck-->>EIPCluster: node-1: Healthy

    EIPCluster->>EIPCluster: Select node-1<br/>(lowest EgressIP count, healthy)

    EIPCluster->>KubeAPI: Update EgressIP status<br/>status.items[0].node: "node-1"<br/>status.items[0].egressIP: "192.168.1.100"
    KubeAPI-->>EIPCluster: Success

    Note over User,NBDB: Zone Controller Configuration Phase

    KubeAPI->>WF_Zone: EgressIP UPDATED event<br/>(status changed)
    WF_Zone->>EIPZone: onEgressIPUpdate(old, new)

    EIPZone->>EIPZone: Code: syncEgressIP(egressIP)
    EIPZone->>EIPZone: Check if this node is assigned:<br/>status.items[].node == "node-1" ✓

    EIPZone->>KubeAPI: List namespaces matching<br/>namespaceSelector
    KubeAPI-->>EIPZone: [namespace: production]

    EIPZone->>KubeAPI: List pods in namespace "production"
    KubeAPI-->>EIPZone: [pod-1, pod-2, pod-3]

    EIPZone->>EIPZone: Code: createEgressIPReroutePolicy(pods)
    EIPZone->>EIPZone: For each pod:<br/>Build Logical_Router_Policy

    EIPZone->>NBDB: OVSDB Transaction:<br/>Logical_Router_Policy INSERT<br/>match: "ip4.src == 10.244.1.5"<br/>action: "reroute" nexthop: "192.168.1.100"<br/>priority: 101

    NBDB-->>EIPZone: Policy UUID: lrp-uuid-123

    EIPZone->>EIPZone: Code: createEgressIPSNAT(egressIP)
    EIPZone->>NBDB: OVSDB Transaction:<br/>NAT INSERT<br/>type: "snat"<br/>logical_ip: "10.244.1.5"<br/>external_ip: "192.168.1.100"

    NBDB-->>EIPZone: NAT UUID: nat-uuid-456

    EIPZone->>EIPZone: Code: setupEgressIPOnNode(egressIP)<br/>(Cloud integration)
    EIPZone->>EIPZone: Configure secondary IP<br/>192.168.1.100 on node interface<br/>(AWS: attach ENI, Azure: assign IP)

    EIPZone->>KubeAPI: Update EgressIP status<br/>status.items[0].conditions:<br/>- type: Ready, status: True

    Note over NBDB: northd translates to flows,<br/>ovn-controller programs OVS<br/>(not shown for brevity)
```

---

## Code Components

### EgressIP Cluster Controller (cluster-manager)

**File**: `go-controller/pkg/clustermanager/egressip/egressip_cluster_controller.go`

#### `onEgressIPAdd(obj interface{})`

```go
func (c *EgressIPClusterController) onEgressIPAdd(obj interface{}) {
    egressIP := obj.(*egressipv1.EgressIP)

    // Queue EgressIP for processing
    c.egressIPQueue.Add(egressIP.Name)
}
```

**Purpose**: Handle EgressIP ADDED events

---

#### `reconcileEgressIP(name string)`

```go
func (c *EgressIPClusterController) reconcileEgressIP(name string) error {
    egressIP, err := c.egressIPLister.Get(name)

    // Get assignable nodes
    nodes, err := c.getAssignableNodes()

    // Assign each EgressIP to a node
    items := []egressipv1.EgressIPStatusItem{}
    for _, egressIPAddr := range egressIP.Spec.EgressIPs {
        node, err := c.selectNodeForEgressIP(nodes, egressIPAddr)
        if err != nil {
            klog.Errorf("Failed to select node for EgressIP %s: %v", egressIPAddr, err)
            continue
        }

        items = append(items, egressipv1.EgressIPStatusItem{
            Node:     node.Name,
            EgressIP: egressIPAddr,
        })
    }

    // Update EgressIP status
    egressIP.Status.Items = items
    _, err = c.client.K8sOvnV1().EgressIPs().UpdateStatus(context.TODO(), egressIP, metav1.UpdateOptions{})

    return err
}
```

**Purpose**: Assign EgressIPs to nodes and update status

---

#### `getAssignableNodes()`

```go
func (c *EgressIPClusterController) getAssignableNodes() ([]*corev1.Node, error) {
    // List all nodes with label: k8s.ovn.org/egress-assignable
    selector := labels.SelectorFromSet(labels.Set{
        "k8s.ovn.org/egress-assignable": "",
    })

    nodes, err := c.nodeLister.List(selector)

    // Filter out unhealthy nodes
    healthyNodes := []*corev1.Node{}
    for _, node := range nodes {
        if c.isNodeHealthy(node) {
            healthyNodes = append(healthyNodes, node)
        }
    }

    return healthyNodes, nil
}
```

**Purpose**: Get list of nodes eligible for EgressIP assignment

---

#### `selectNodeForEgressIP(nodes, egressIP)`

```go
func (c *EgressIPClusterController) selectNodeForEgressIP(
    nodes []*corev1.Node,
    egressIP string,
) (*corev1.Node, error) {

    // Count current EgressIPs per node
    nodeCounts := make(map[string]int)
    for _, node := range nodes {
        nodeCounts[node.Name] = 0
    }

    // Count existing assignments
    egressIPs, _ := c.egressIPLister.List(labels.Everything())
    for _, eip := range egressIPs {
        for _, item := range eip.Status.Items {
            nodeCounts[item.Node]++
        }
    }

    // Select node with lowest count
    var selectedNode *corev1.Node
    minCount := int(^uint(0) >> 1) // Max int

    for _, node := range nodes {
        count := nodeCounts[node.Name]
        if count < minCount {
            minCount = count
            selectedNode = node
        }
    }

    if selectedNode == nil {
        return nil, fmt.Errorf("no assignable node found")
    }

    return selectedNode, nil
}
```

**Purpose**: Select best node for EgressIP assignment (load balancing)

**Algorithm**:
1. Count current EgressIPs per node
2. Select node with lowest EgressIP count
3. Tie-breaking: First node alphabetically

---

#### `isNodeHealthy(node)`

```go
func (c *EgressIPClusterController) isNodeHealthy(node *corev1.Node) bool {
    // Check if health check is enabled
    if c.healthCheckTimeout == 0 {
        return true  // No health check, assume healthy
    }

    // Get node management IPs
    mgmtIPs := getNodeManagementIPs(node)

    // gRPC health check (if enabled)
    if c.healthCheckPort != 0 {
        return c.isReachableViaGRPC(mgmtIPs, c.healthCheckPort, c.healthCheckTimeout)
    }

    // Legacy TCP check
    return c.isReachableViaLegacy(node.Name, mgmtIPs, c.healthCheckTimeout)
}
```

**Purpose**: Check if node is reachable for EgressIP assignment

**Health Check Methods**:
1. **gRPC** (default): gRPC health check on port 9107
2. **Legacy**: TCP connection to management IP with timeout

---

### EgressIP Zone Controller (ovnkube-controller)

**File**: `go-controller/pkg/ovn/egressip.go`

#### `syncEgressIP(name string)`

```go
func (c *EgressIPZoneController) syncEgressIP(name string) error {
    egressIP, err := c.egressIPLister.Get(name)

    // Check if this node is assigned any EgressIP
    assignedIPs := []string{}
    for _, item := range egressIP.Status.Items {
        if item.Node == c.nodeName {
            assignedIPs = append(assignedIPs, item.EgressIP)
        }
    }

    if len(assignedIPs) == 0 {
        // This node is not assigned, cleanup any existing config
        return c.cleanupEgressIP(egressIP)
    }

    // Get namespaces matching selector
    namespaces, err := c.getMatchingNamespaces(egressIP.Spec.NamespaceSelector)

    // Get pods in matching namespaces
    pods := []corev1.Pod{}
    for _, ns := range namespaces {
        nsPods, _ := c.podLister.Pods(ns.Name).List(labels.Everything())
        pods = append(pods, nsPods...)
    }

    // Configure reroute policies for pods
    for _, pod := range pods {
        for _, egressIPAddr := range assignedIPs {
            err = c.createReroutePolicy(pod, egressIPAddr)
        }
    }

    // Configure SNAT
    for _, egressIPAddr := range assignedIPs {
        err = c.createSNAT(egressIPAddr, pods)
    }

    // Setup EgressIP on node (cloud integration)
    for _, egressIPAddr := range assignedIPs {
        err = c.setupEgressIPOnNode(egressIPAddr)
    }

    return nil
}
```

**Purpose**: Configure local NBDB for assigned EgressIPs

---

#### `createReroutePolicy(pod, egressIP)`

```go
func (c *EgressIPZoneController) createReroutePolicy(
    pod corev1.Pod,
    egressIP string,
) error {

    // Get pod IP
    podIP := pod.Status.PodIP
    if podIP == "" {
        return nil  // Pod not ready
    }

    // Build Logical_Router_Policy
    ipFamily := IPFamilyValueV4
    if utilnet.IsIPv6String(podIP) {
        ipFamily = IPFamilyValueV6
    }

    lrp := &nbdb.LogicalRouterPolicy{
        Priority: types.EgressIPReroutePriority,  // 101
        Match:    fmt.Sprintf("ip%s.src == %s", ipFamilyToVersion(ipFamily), podIP),
        Action:   nbdb.LogicalRouterPolicyActionReroute,
        Nexthops: []string{egressIP},
        ExternalIDs: map[string]string{
            "EgressIP":     egressIP.Name,
            "pod":          fmt.Sprintf("%s/%s", pod.Namespace, pod.Name),
        },
    }

    // Create in NBDB
    ops, err := libovsdbops.CreateOrUpdateLogicalRouterPolicyOps(c.nbClient, nil, lrp,
        &lrp.Match, &lrp.Priority, &lrp.Action, &lrp.Nexthops)
    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)

    return err
}
```

**Purpose**: Create Logical_Router_Policy to reroute pod traffic

**Logical_Router_Policy**:
- **Priority**: 101 (higher than default routing)
- **Match**: `ip4.src == <pod-ip>`
- **Action**: `reroute`
- **Nexthops**: `[<egressip>]`

---

#### `createSNAT(egressIP, pods)`

```go
func (c *EgressIPZoneController) createSNAT(
    egressIP string,
    pods []corev1.Pod,
) error {

    // For each pod, create SNAT rule
    for _, pod := range pods {
        podIP := pod.Status.PodIP
        if podIP == "" {
            continue
        }

        nat := &nbdb.NAT{
            Type:        nbdb.NATTypeSNAT,
            LogicalIP:   podIP,
            ExternalIP:  egressIP,
            ExternalIDs: map[string]string{
                "EgressIP": egressIP.Name,
                "pod":      fmt.Sprintf("%s/%s", pod.Namespace, pod.Name),
            },
        }

        // Create in NBDB
        ops, err := libovsdbops.CreateOrUpdateNATOps(c.nbClient, nil, nat)
        _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    }

    return nil
}
```

**Purpose**: Create NAT SNAT rules for pods

**NAT Object**:
- **Type**: `snat`
- **Logical_IP**: Pod IP (e.g., 10.244.1.5)
- **External_IP**: EgressIP (e.g., 192.168.1.100)

---

#### `setupEgressIPOnNode(egressIP)`

```go
func (c *EgressIPZoneController) setupEgressIPOnNode(egressIP string) error {
    // This is for cloud integration (AWS, Azure, GCP)
    // Configures secondary IP on node interface

    // For AWS: Attach Elastic Network Interface (ENI)
    // For Azure: Assign secondary IP to NIC
    // For GCP: Add alias IP range

    // Implementation varies by cloud provider
    // Uses cloud provider SDK

    if config.Kubernetes.CloudProvider == "aws" {
        return c.setupEgressIPOnAWS(egressIP)
    } else if config.Kubernetes.CloudProvider == "azure" {
        return c.setupEgressIPOnAzure(egressIP)
    }

    // For bare metal, EgressIP must be routable (no secondary IP needed)
    return nil
}
```

**Purpose**: Configure EgressIP on node network interface (cloud integration)

---

## NBDB Schema

### Logical_Router_Policy Table

```
Logical_Router_Policy {
    uuid        : "lrp-uuid-123"
    priority    : 101
    match       : "ip4.src == 10.244.1.5"
    action      : "reroute"
    nexthops    : ["192.168.1.100"]
    external_ids: {
        "EgressIP": "prod-egressip",
        "pod": "production/pod-1",
    }
}
```

**Purpose**: Reroute traffic from pod to EgressIP node

**Logical Flow** (generated by northd):
```
table=lr_in_policy, priority=101, match=(ip4.src == 10.244.1.5), action=(reroute(192.168.1.100))
```

---

### NAT Table

```
NAT {
    uuid        : "nat-uuid-456"
    type        : "snat"
    logical_ip  : "10.244.1.5"
    external_ip : "192.168.1.100"
    external_ids: {
        "EgressIP": "prod-egressip",
        "pod": "production/pod-1",
    }
}
```

**Purpose**: SNAT pod traffic to EgressIP

**Logical Flow** (generated by northd):
```
table=lr_out_snat, priority=100, match=(ip4.src == 10.244.1.5), action=(ct_snat(192.168.1.100))
```

---

## EgressIP CRD Status

**Before Assignment**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: prod-egressip
spec:
  egressIPs:
  - 192.168.1.100
  namespaceSelector:
    matchLabels:
      name: production
status: {}
```

**After Assignment**:
```yaml
status:
  items:
  - node: node-1
    egressIP: 192.168.1.100
  conditions:
  - type: Ready
    status: "True"
    lastTransitionTime: "2026-04-16T10:00:00Z"
```

---

## Packet Flow (EgressIP Traffic)

```mermaid
sequenceDiagram
    participant Pod as Pod<br/>(10.244.1.5)<br/>production namespace
    participant OVS1 as OVS br-int<br/>(Node 1 - pod node)
    participant GR1 as Gateway Router<br/>(Node 1)
    participant OVS2 as OVS br-int<br/>(Node 2 - EgressIP node)
    participant GR2 as Gateway Router<br/>(Node 2 - has EgressIP)
    participant Internet as Internet

    Note over Pod,Internet: Pod on Node 1, EgressIP assigned to Node 2

    Pod->>OVS1: Send packet to 8.8.8.8<br/>src: 10.244.1.5
    OVS1->>GR1: Forward to gateway router

    GR1->>GR1: Match Logical_Router_Policy:<br/>ip4.src == 10.244.1.5<br/>Action: reroute nexthop 192.168.1.100

    Note over GR1: Reroute to Node 2 (EgressIP node)

    GR1->>OVS2: GENEVE tunnel to Node 2<br/>src: 10.244.1.5, dst: 8.8.8.8
    OVS2->>GR2: Forward to gateway router

    GR2->>GR2: Match NAT SNAT:<br/>ip4.src == 10.244.1.5<br/>Action: ct_snat(192.168.1.100)

    GR2->>GR2: SNAT: src = 192.168.1.100

    GR2->>Internet: Packet<br/>src: 192.168.1.100, dst: 8.8.8.8

    Note over Internet: Internet sees source IP = 192.168.1.100

    Internet->>GR2: Response<br/>dst: 192.168.1.100
    GR2->>GR2: Reverse SNAT: dst = 10.244.1.5
    GR2->>OVS2: dst: 10.244.1.5
    OVS2->>OVS1: GENEVE tunnel to Node 1
    OVS1->>Pod: Deliver response
```

---

## High Availability

### Multiple Nodes for Same EgressIP

**EgressIP CRD**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: prod-egressip-ha
spec:
  egressIPs:
  - 192.168.1.100
  - 192.168.1.101  # Backup EgressIP
  namespaceSelector:
    matchLabels:
      name: production
```

**Status** (both assigned):
```yaml
status:
  items:
  - node: node-1
    egressIP: 192.168.1.100
  - node: node-2
    egressIP: 192.168.1.101
```

**Behavior**:
- Pods are assigned to **one** EgressIP (primary)
- If primary node fails, cluster-manager reassigns pods to backup EgressIP
- Automatic failover on node failure

---

### Node Failure Detection

**Health Check** (gRPC):
```go
// Cluster-manager periodically checks node health
func (c *EgressIPClusterController) checkNodeHealth() {
    for _, node := range c.assignedNodes {
        healthy := c.isNodeHealthy(node)
        if !healthy {
            // Reassign EgressIPs from this node
            c.reassignEgressIPsFromNode(node)
        }
    }
}
```

**Reassignment Flow**:
1. Cluster-manager detects node-1 is unhealthy
2. Removes node-1 from EgressIP status
3. Assigns EgressIP to node-2 (healthy node)
4. Zone controller on node-2 configures SNAT
5. Pods now egress via node-2

**Failover Time**: ~10-30 seconds (depends on health check interval)

---

## Cloud Provider Integration

### AWS (Elastic Network Interface)

**EgressIP Setup**:
1. Cluster-manager assigns EgressIP to node-1
2. Zone controller on node-1 calls AWS API:
   ```go
   // Attach secondary IP to ENI
   ec2.AssignPrivateIpAddresses(&ec2.AssignPrivateIpAddressesInput{
       NetworkInterfaceId: eni-id,
       PrivateIpAddresses: []*string{aws.String("192.168.1.100")},
   })
   ```

3. EgressIP now routable on node-1 interface

**Cleanup** (on reassignment):
```go
// Unassign secondary IP from ENI
ec2.UnassignPrivateIpAddresses(&ec2.UnassignPrivateIpAddressesInput{
    NetworkInterfaceId: eni-id,
    PrivateIpAddresses: []*string{aws.String("192.168.1.100")},
})
```

---

### Azure (Secondary IP)

**EgressIP Setup**:
```go
// Add secondary IP configuration to NIC
networkClient.InterfaceIPConfigurations.CreateOrUpdate(ctx,
    resourceGroup, nicName, ipConfigName,
    network.InterfaceIPConfiguration{
        PrivateIPAddress: to.StringPtr("192.168.1.100"),
    },
)
```

---

### GCP (Alias IP Range)

**EgressIP Setup**:
```go
// Add alias IP range to instance
instance.NetworkInterfaces[0].AliasIpRanges = append(
    instance.NetworkInterfaces[0].AliasIpRanges,
    &compute.AliasIpRange{
        IpCidrRange: "192.168.1.100/32",
    },
)
computeService.Instances.UpdateNetworkInterface(project, zone, instanceName, ...)
```

---

## Troubleshooting

### Check EgressIP Assignment

```bash
kubectl get egressip prod-egressip -o yaml
```

**Look for**:
- `status.items[].node`: Which node is assigned
- `status.conditions[]`: Ready condition

---

### Check Logical_Router_Policy

```bash
# On EgressIP node
ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find Logical_Router_Policy priority=101
```

**Expected**:
```
_uuid               : lrp-uuid-123
priority            : 101
match               : "ip4.src == 10.244.1.5"
action              : reroute
nexthops            : ["192.168.1.100"]
```

---

### Check NAT Rules

```bash
ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock find NAT type=snat external_ip="192.168.1.100"
```

**Expected**:
```
_uuid       : nat-uuid-456
type        : snat
logical_ip  : "10.244.1.5"
external_ip : "192.168.1.100"
```

---

### Verify Traffic

**From pod in production namespace**:
```bash
kubectl exec -it pod-1 -n production -- curl ifconfig.me
```

**Expected**: `192.168.1.100` (EgressIP, not node IP)

---

## Performance Characteristics

### Latency Overhead

- **Same node** (pod on EgressIP node): < 50 µs (no reroute)
- **Different node** (pod rerouted): +100-200 µs (GENEVE tunnel + SNAT)

### Throughput

- **No bottleneck**: EgressIP is distributed (not centralized NAT gateway)
- **Throughput**: Limited by node NIC (typically 1-10 Gbps)

---

## References

- **Parent**: [C3: Cluster Manager](../components/cluster-manager.md) - EgressIP Cluster Controller
- **Parent**: [C3: OVN Controller](../components/ovn-controller.md) - EgressIP Zone Controller
- **Code**:
  - Cluster Controller: `go-controller/pkg/clustermanager/egressip/`
  - Zone Controller: `go-controller/pkg/ovn/egressip.go`
- **CRD**: `go-controller/pkg/crd/egressip/v1/types.go`

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C4 Code - EgressIP Allocation (Interconnect Mode) |
