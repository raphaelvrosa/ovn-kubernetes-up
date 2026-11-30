# IPAM (IP Address Management) Flow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document IP and MAC address allocation for pods

---

## Overview

**IPAM (IP Address Management)** in OVN-Kubernetes is responsible for allocating unique IP addresses and MAC addresses to pods. In Interconnect Mode, IPAM is distributed - each zone controller manages its own subnet allocation.

**Key Concepts**:
- **Cluster Network**: Overall pod network CIDR (e.g., `10.128.0.0/14`)
- **Node Subnet**: Per-node subnet allocated from cluster network (e.g., `10.128.0.0/24`)
- **IP Allocation**: Per-pod IP from node subnet
- **MAC Allocation**: Derived MAC address (OUI: `0a:58`)

---

## IPAM Architecture

### Interconnect Mode IPAM

```
┌────────────────────────────────────────────────────────────────┐
│ Cluster Manager (ovnkube-cluster-manager)                      │
│                                                                 │
│ Subnet Allocator:                                              │
│ - Cluster Network: 10.128.0.0/14                               │
│ - Allocate /24 subnets to each node                            │
│   • node1: 10.128.0.0/24                                       │
│   • node2: 10.128.1.0/24                                       │
│   • node3: 10.128.2.0/24                                       │
└────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌────────────────────────────────────────────────────────────────┐
│ Zone Controller (ovnkube-controller, per-node)                 │
│                                                                 │
│ Node: node1                                                     │
│ Subnet: 10.128.0.0/24                                          │
│                                                                 │
│ IP Allocator:                                                  │
│ - Available IPs: 10.128.0.2 - 10.128.0.254                     │
│   (10.128.0.1 reserved for cluster router)                     │
│ - Allocated IPs:                                               │
│   • 10.128.0.2: ovn-k8s-mp0 (management port)                  │
│   • 10.128.0.5: nginx-pod                                      │
│   • 10.128.0.6: redis-pod                                      │
│   • ...                                                        │
│                                                                 │
│ MAC Allocator:                                                 │
│ - Generate MAC from IP: 0a:58:<IP-in-hex>                      │
│   • 10.128.0.5 → 0a:58:0a:80:00:05                             │
└────────────────────────────────────────────────────────────────┘
```

---

## IPAM Flow

### Phase 1: Cluster-Level Subnet Allocation

**Step 1.1**: Cluster manager watches Node creation

When a node joins the cluster, the cluster manager allocates a subnet from the cluster network.

```go
// go-controller/pkg/clustermanager/network_cluster_controller.go
func (c *NetworkClusterController) allocateNodeSubnet(node *corev1.Node) error {
    // Allocate /24 subnet from cluster network
    subnet, err := c.allocator.AllocateSubnet(node.Name, clusterNetwork)

    // Example: clusterNetwork = 10.128.0.0/14
    // Allocates: 10.128.0.0/24 for node1

    // Annotate node with allocated subnet
    node.Annotations["k8s.ovn.org/node-subnets"] = `{
        "default": ["10.128.0.0/24"]
    }`

    return c.kube.CoreV1().Nodes().Update(ctx, node, metav1.UpdateOptions{})
}
```

**Node Annotation After Subnet Allocation**:

```bash
kubectl get node node1 -o yaml | grep "k8s.ovn.org/node-subnets" -A3

annotations:
  k8s.ovn.org/node-subnets: |
    {
      "default": ["10.128.0.0/24"]
    }
```

**Cluster Manager Allocator State**:

```bash
# View allocated subnets (cluster manager logs)
kubectl logs -n ovn-kubernetes ovnkube-cluster-manager-<id> | grep "allocated subnet"

# Example output:
# allocated subnet 10.128.0.0/24 to node node1
# allocated subnet 10.128.1.0/24 to node node2
# allocated subnet 10.128.2.0/24 to node node3
```

### Phase 2: Zone Controller Initialization

**Step 2.1**: Zone controller reads node subnet

On startup, the zone controller reads its node's subnet annotation.

```go
// go-controller/pkg/ovn/controller/default_network_controller.go
func (c *DefaultNetworkController) initNodeSubnet() error {
    node, err := c.kube.CoreV1().Nodes().Get(ctx, c.nodeName, metav1.GetOptions{})

    // Parse node subnet annotation
    subnetAnnotation := node.Annotations["k8s.ovn.org/node-subnets"]
    subnets := parseSubnetAnnotation(subnetAnnotation)

    // subnets["default"] = ["10.128.0.0/24"]

    // Initialize IP allocator with node subnet
    c.ipAllocator = NewIPAllocator(subnets["default"][0])

    return nil
}
```

**Step 2.2**: Reserve cluster router IP

The first IP in the subnet is reserved for the OVN cluster router.

```go
// Reserve .1 for cluster router
// 10.128.0.0/24 → gateway IP = 10.128.0.1
c.ipAllocator.Reserve("10.128.0.1", "cluster-router")
```

**Step 2.3**: Reserve management port IP

The second IP is typically used for the ovn-k8s-mp0 management port.

```go
// Reserve .2 for management port
// 10.128.0.0/24 → management port = 10.128.0.2
c.ipAllocator.Reserve("10.128.0.2", "ovn-k8s-mp0")
```

**Available IP Range**:

```
Subnet: 10.128.0.0/24
Total IPs: 256
Reserved:
  - 10.128.0.0:   Network address
  - 10.128.0.1:   Cluster router gateway
  - 10.128.0.2:   Management port (ovn-k8s-mp0)
  - 10.128.0.255: Broadcast address

Available for Pods: 10.128.0.3 - 10.128.0.254 (252 IPs)
```

### Phase 3: Pod IP Allocation

**Step 3.1**: Zone controller watches Pod creation

```go
// go-controller/pkg/ovn/controller/services/pod_handler.go
func (c *Controller) WatchPods() {
    c.watchFactory.AddPodHandler(
        cache.ResourceEventHandlerFuncs{
            AddFunc: func(obj interface{}) {
                pod := obj.(*corev1.Pod)
                if pod.Spec.NodeName == c.nodeName {
                    c.addPod(pod)
                }
            },
        },
    )
}
```

**Step 3.2**: Allocate IP address

```go
// go-controller/pkg/allocator/ip/allocator.go
func (c *DefaultNetworkController) allocateIPAddress(pod *corev1.Pod) (net.IP, error) {
    // Get next available IP from subnet
    ip, err := c.ipAllocator.AllocateNext()

    // Example: returns 10.128.0.5

    // Mark as allocated
    c.ipAllocator.MarkAllocated(ip, pod.UID)

    return ip, nil
}
```

**IP Allocator Logic**:

```go
// Simplified IP allocator
type IPAllocator struct {
    subnet     *net.IPNet
    allocated  map[string]bool  // IP → allocated?
    reserved   map[string]string  // IP → reason
}

func (a *IPAllocator) AllocateNext() (net.IP, error) {
    // Iterate through subnet IPs
    for ip := a.subnet.IP.Mask(a.subnet.Mask); a.subnet.Contains(ip); ip = nextIP(ip) {
        ipStr := ip.String()

        // Skip reserved and allocated
        if a.reserved[ipStr] != "" || a.allocated[ipStr] {
            continue
        }

        // Found available IP
        a.allocated[ipStr] = true
        return ip, nil
    }

    return nil, fmt.Errorf("no available IPs in subnet")
}
```

**Step 3.3**: Generate MAC address

MAC addresses are deterministically derived from IP addresses using OUI `0a:58`.

```go
// go-controller/pkg/util/net.go
func IPAddrToHWAddr(ip net.IP) net.HardwareAddr {
    // OUI for OVN-Kubernetes: 0a:58
    // Last 4 bytes: IP address in hex

    // Example: 10.128.0.5
    // IP bytes: 0x0a, 0x80, 0x00, 0x05
    // MAC: 0a:58:0a:80:00:05

    return net.HardwareAddr{0x0a, 0x58, ip[0], ip[1], ip[2], ip[3]}
}
```

**MAC Generation Examples**:

| IP Address | IP Hex | MAC Address |
|------------|--------|-------------|
| 10.128.0.1 | 0a.80.00.01 | 0a:58:0a:80:00:01 |
| 10.128.0.2 | 0a.80.00.02 | 0a:58:0a:80:00:02 |
| 10.128.0.5 | 0a.80.00.05 | 0a:58:0a:80:00:05 |
| 10.128.1.10 | 0a.80.01.0a | 0a:58:0a:80:01:0a |

**Step 3.4**: Annotate Pod with network info

```go
func (c *DefaultNetworkController) annotatePod(pod *corev1.Pod, ip net.IP, mac net.HardwareAddr) error {
    annotation := &PodAnnotation{
        Default: NetworkInfo{
            IPAddresses: []string{fmt.Sprintf("%s/24", ip.String())},
            MACAddress:  mac.String(),
            GatewayIPs:  []string{"10.128.0.1"},
            IPAddress:   ip.String(),
            GatewayIP:   "10.128.0.1",
        },
    }

    annotationJSON, _ := json.Marshal(annotation)

    pod.Annotations["k8s.ovn.org/pod-networks"] = string(annotationJSON)

    return c.kube.CoreV1().Pods(pod.Namespace).Update(ctx, pod, metav1.UpdateOptions{})
}
```

**Pod Annotation Result**:

```yaml
annotations:
  k8s.ovn.org/pod-networks: |
    {
      "default": {
        "ip_addresses": ["10.128.0.5/24"],
        "mac_address": "0a:58:0a:80:00:05",
        "gateway_ips": ["10.128.0.1"],
        "ip_address": "10.128.0.5",
        "gateway_ip": "10.128.0.1"
      }
    }
```

---

## IPAM Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant Cluster Manager
    participant Node
    participant Zone Controller
    participant IP Allocator
    participant Pod

    Node->>Cluster Manager: Node joins cluster
    Cluster Manager->>Cluster Manager: Allocate /24 subnet from 10.128.0.0/14
    Cluster Manager->>Node: Annotate with subnet (10.128.0.0/24)

    Zone Controller->>Node: Read node subnet annotation
    Node-->>Zone Controller: Subnet: 10.128.0.0/24

    Zone Controller->>IP Allocator: Initialize with subnet
    IP Allocator->>IP Allocator: Reserve 10.128.0.1 (gateway)
    IP Allocator->>IP Allocator: Reserve 10.128.0.2 (mgmt port)

    Pod->>Zone Controller: Pod created (Watch event)
    Zone Controller->>IP Allocator: AllocateNext()
    IP Allocator-->>Zone Controller: IP: 10.128.0.5

    Zone Controller->>Zone Controller: Generate MAC from IP
    Zone Controller->>Zone Controller: MAC: 0a:58:0a:80:00:05

    Zone Controller->>Pod: Annotate with IP/MAC
    Pod-->>Zone Controller: Annotation updated
```

---

## IPAM Verification

### Check Cluster-Level Subnet Allocation

```bash
# View node subnet allocations
kubectl get nodes -o custom-columns=\
NAME:.metadata.name,\
SUBNET:.metadata.annotations.k8s\\.ovn\\.org/node-subnets

# Example output:
NAME    SUBNET
node1   {"default":["10.128.0.0/24"]}
node2   {"default":["10.128.1.0/24"]}
node3   {"default":["10.128.2.0/24"]}
```

### Check Pod IP Allocation

```bash
# Get pod IP from annotation
kubectl get pod nginx-pod -o yaml | grep "k8s.ovn.org/pod-networks" -A10

# Get pod IP from status
kubectl get pod nginx-pod -o wide
NAME        READY   STATUS    RESTARTS   AGE   IP            NODE
nginx-pod   1/1     Running   0          1m    10.128.0.5    node1
```

### Check IP Allocator State

```bash
# View zone controller logs for allocations
kubectl logs -n ovn-kubernetes ovnkube-node-<node1> -c ovnkube-controller | grep "allocated IP"

# Example output:
# allocated IP 10.128.0.5 to pod default/nginx-pod
# allocated IP 10.128.0.6 to pod default/redis-pod
```

### Verify MAC Address Derivation

```bash
# Get pod MAC
kubectl exec nginx-pod -- ip link show eth0 | grep link/ether
link/ether 0a:58:0a:80:00:05 brd ff:ff:ff:ff:ff:ff

# Verify MAC matches IP
# IP: 10.128.0.5 → Hex: 0a.80.00.05 → MAC: 0a:58:0a:80:00:05 ✓
```

---

## IP Exhaustion Handling

### When Subnet Runs Out of IPs

If a node's /24 subnet is exhausted (>252 pods):

```bash
# Zone controller logs will show:
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller

# Error: no available IPs in subnet 10.128.0.0/24
```

**Solutions**:
1. **Expand cluster network**: Use larger CIDR (e.g., /14 allows 4 × /16 subnets = 262k IPs)
2. **Allocate larger node subnets**: Change from /24 to /23 (512 IPs per node)
3. **Add more nodes**: Distribute pods across more nodes

### Multiple Subnets Per Node

Nodes can have multiple subnets for high pod density:

```yaml
annotations:
  k8s.ovn.org/node-subnets: |
    {
      "default": [
        "10.128.0.0/24",
        "10.128.1.0/24"
      ]
    }
```

---

## IPAM Best Practices

### 1. Plan Cluster Network Size

```bash
# ✅ Good: Large enough cluster network for growth
clusterNetwork: 10.128.0.0/14  # 262,144 IPs

# ⚠️ Risky: Too small
clusterNetwork: 10.128.0.0/16  # 65,536 IPs (may exhaust with many nodes)
```

### 2. Appropriate Node Subnet Size

```bash
# ✅ Good for most deployments: /24 (252 usable IPs per node)
nodeSubnetSize: 24

# ✅ Good for high-density nodes: /23 (508 usable IPs per node)
nodeSubnetSize: 23

# ❌ Too large: /22 (1020 IPs) - wastes IP space
nodeSubnetSize: 22
```

### 3. Monitor IP Utilization

```bash
# Check pod count per node
kubectl get pods --all-namespaces -o wide | grep node1 | wc -l

# Compare to subnet size (252 max for /24)
# Alert if approaching 80% utilization
```

---

## Dual-Stack IPAM

For IPv4 + IPv6 dual-stack:

**Node Annotation**:

```yaml
annotations:
  k8s.ovn.org/node-subnets: |
    {
      "default": [
        "10.128.0.0/24",           # IPv4
        "fd00:10:128:0::/64"       # IPv6
      ]
    }
```

**Pod Annotation**:

```yaml
annotations:
  k8s.ovn.org/pod-networks: |
    {
      "default": {
        "ip_addresses": [
          "10.128.0.5/24",
          "fd00:10:128:0::5/64"
        ],
        "mac_address": "0a:58:0a:80:00:05",
        "gateway_ips": [
          "10.128.0.1",
          "fd00:10:128:0::1"
        ]
      }
    }
```

---

## Common Issues

### Issue 1: Pod Stuck in ContainerCreating (No IP)

**Symptom**: Pod doesn't get IP annotation

**Cause**: Zone controller not running or IPAM exhausted

**Debug**:
```bash
# Check zone controller
kubectl get pods -n ovn-kubernetes -o wide | grep ovnkube-node

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller
```

**Fix**: Restart zone controller or expand subnet.

### Issue 2: IP Conflict

**Symptom**: Multiple pods with same IP

**Cause**: IPAM state desync or manual IP assignment

**Debug**:
```bash
# Find pods with duplicate IPs
kubectl get pods --all-namespaces -o wide | sort -k 6
```

**Fix**: Delete one pod to force reallocation.

### Issue 3: Wrong MAC Address

**Symptom**: Pod MAC doesn't match expected format

**Cause**: Manual configuration or bug

**Debug**:
```bash
# Expected MAC format: 0a:58:<IP-hex>
kubectl exec <pod> -- ip link show eth0

# For IP 10.128.0.5, expect MAC 0a:58:0a:80:00:05
```

**Fix**: Recreate pod to get correct MAC.

---

## See Also

- [Pod Creation Workflow](pod-creation.md) - Complete pod creation flow
- [Network Attachment](network-attachment.md) - veth and netns setup
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md) - Zone controller IPAM
- [Network Cluster Controller](../../controllers/cluster-manager/default-network-cluster.md) - Cluster manager subnet allocation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial IPAM flow documentation (Phase 4, Week 17) |
