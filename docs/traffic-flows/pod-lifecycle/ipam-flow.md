# IPAM (IP Address Management) Flow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document IP and MAC address allocation for pods

---

## Overview

**IPAM (IP Address Management)** in OVN-Kubernetes is responsible for allocating unique IP addresses and MAC addresses to pods. In Interconnect Mode, IPAM is distributed - the cluster manager allocates a subnet to each node, and each zone controller allocates pod IPs from the subnets of its own nodes.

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

When a node joins the cluster, the cluster manager allocates a subnet from the cluster network. The network cluster controller (`go-controller/pkg/clustermanager/network_cluster_controller.go`, `networkClusterController.ReconcileNode`) hands node add/update events to its `NodeAllocator`:

```go
// go-controller/pkg/clustermanager/node/node_allocator.go
func (na *NodeAllocator) HandleAddUpdateNodeEvent(ctx context.Context, node *corev1.Node) error {
    defer na.recordSubnetUsage()

    if util.NoHostSubnet(node) {
        // ... hybrid overlay handling, no OVN host subnet is allocated
        return nil
    }

    return na.syncNodeNetworkAnnotations(ctx, node)
}
```

`syncNodeNetworkAnnotations` parses the node's existing `k8s.ovn.org/node-subnets` annotation and calls `allocateNodeSubnets`, then writes the result back with `updateNodeNetworkAnnotationsWithRetry`:

```go
// allocateNodeSubnets either validates existing node subnets against the allocators
// ranges, or allocates new subnets if the node doesn't have any yet, or returns an error
func (na *NodeAllocator) allocateNodeSubnets(allocator SubnetAllocator, nodeName string, existingSubnets []*net.IPNet, ipv4Mode, ipv6Mode bool) ([]*net.IPNet, []*net.IPNet, error) {
    allocatedSubnets := []*net.IPNet{}

    // OVN can work in single-stack or dual-stack only.
    expectedHostSubnets := 1
    // if dual-stack mode we expect one subnet per each IP family
    if ipv4Mode && ipv6Mode {
        expectedHostSubnets = 2
    }

    // ... mark valid existing subnets as allocated, release the others

    // Node has enough valid subnets already allocated
    if len(existingSubnets) == expectedHostSubnets {
        return existingSubnets, allocatedSubnets, nil
    }

    // ... allocate one subnet for each missing IP family,
    //     releasing what was allocated if anything fails
}
```

Example: with `clusterNetwork = 10.128.0.0/14` and a host subnet length of 24, node1 gets `10.128.0.0/24`.

**Node Annotation After Subnet Allocation**:

```bash
kubectl get node node1 -o yaml | grep "k8s.ovn.org/node-subnets" -A3

annotations:
  k8s.ovn.org/node-subnets: |
    {
      "default": ["10.128.0.0/24"]
    }
```

### Phase 2: Zone Controller Initialization

**Step 2.1**: Zone controller reads node subnet

When the zone controller (ovnkube-controller) processes its node, it parses the node subnet annotation and creates the node's logical switch. At the end of `BaseNetworkController.createNodeLogicalSwitch` (`go-controller/pkg/ovn/base_network_controller.go`) the switch and its subnets are registered with the logical switch manager, which owns the per-switch IP allocators:

```go
// go-controller/pkg/ovn/logical_switch_manager/logical_switch_manager.go
// AddOrUpdateSwitch adds/updates a switch to the logical switch manager for subnet
// and IPAM management, restoring initial allocations with their owners atomically.
func (manager *LogicalSwitchManager) AddOrUpdateSwitch(switchName string, hostSubnets []*net.IPNet, reservedSubnets []*net.IPNet,
    initialAllocations map[string][]*net.IPNet, excludeSubnets ...*net.IPNet,
) error {
    if manager.reserveIPs {
        for _, hostSubnet := range hostSubnets {
            gwIP, _ := util.MatchFirstIPNetFamily(knet.IsIPv6CIDR(hostSubnet), manager.gatewayIPs)
            if gwIP == nil {
                gwIP = util.GetNodeGatewayIfAddr(hostSubnet)
            }

            mgmtIP, _ := util.MatchFirstIPNetFamily(knet.IsIPv6CIDR(hostSubnet), manager.mgmtIPs)
            if mgmtIP == nil {
                mgmtIP = util.GetNodeManagementIfAddr(hostSubnet)
            }

            // ... add gwIP and mgmtIP to excludeSubnets
        }
    }
    return manager.allocator.AddOrUpdateSubnet(subnet.SubnetConfig{
        Name:               switchName,
        Subnets:            hostSubnets,
        ReservedSubnets:    reservedSubnets,
        ExcludeSubnets:     excludeSubnets,
        InitialAllocations: initialAllocations,
    })
}
```

**Step 2.2**: Reserve cluster router IP

The first IP in the subnet is the node switch gateway (cluster router port) address. `util.GetNodeGatewayIfAddr` returns the ".1" address (10.128.0.0/24 → 10.128.0.1) and `AddOrUpdateSwitch` excludes it from allocation.

**Step 2.3**: Reserve management port IP

The second IP is used for the ovn-k8s-mp0 management port. `util.GetNodeManagementIfAddr` returns the ".2" address (10.128.0.0/24 → 10.128.0.2), which is excluded in the same way.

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

Pods are watched by the network controller itself (`BaseNetworkController.WatchPods` in `go-controller/pkg/ovn/base_network_controller_pods.go`), through the retry framework. For a pod scheduled on a node of this zone, the add path reaches `addLogicalPortToNetwork`, which calls `allocatePodAnnotation` for the default network.

**Step 3.2**: Allocate IP address

If the pod has no usable `k8s.ovn.org/pod-networks` annotation yet and no existing LSP addresses to reuse, `allocatePodAnnotation` calls `assignPodAddresses`:

```go
// go-controller/pkg/ovn/base_network_controller_pods.go
func (bnc *BaseNetworkController) assignPodAddresses(switchName, owner string) (net.HardwareAddr, []*net.IPNet, error) {
    var (
        podMAC   net.HardwareAddr
        podCIDRs []*net.IPNet
        err      error
    )

    if !bnc.doesNetworkRequireIPAM() {
        // ... layer2 topology without subnet: only a random MAC is generated
    }
    podCIDRs, err = bnc.lsManager.AllocateNextIPs(switchName, owner)
    if err != nil {
        return nil, nil, err
    }
    if len(podCIDRs) > 0 {
        podMAC = util.IPAddrToHWAddr(podCIDRs[0].IP)
    }
    return podMAC, podCIDRs, nil
}
```

**IP Allocator Logic**:

`LogicalSwitchManager.AllocateNextIPs` delegates to the subnet allocator, which keeps one IPAM instance per subnet of the switch and records the owner of every allocated address:

```go
// go-controller/pkg/allocator/ip/subnet/allocator.go
func (allocator *allocator) AllocateNextIPs(name, owner string) ([]*net.IPNet, error) {
    allocator.Lock()
    defer allocator.Unlock()
    var ipnets []*net.IPNet
    var ip net.IP
    var err error
    subnetInfo, ok := allocator.cache[name]
    // ... fail if the switch is unknown or has no IPAM
    // ... on error, release the IPs allocated so far

    for idx, ipam := range subnetInfo.ipams {
        ip, err = ipam.AllocateNext()
        if err != nil {
            if errors.Is(err, ipallocator.ErrFull) {
                err = fmt.Errorf("failed to allocate new IPs for %s: %w", name, ipallocator.ErrFull)
            }
            return nil, err
        }
        ipnet := &net.IPNet{
            IP:   ip,
            Mask: subnetInfo.subnets[idx].Mask,
        }
        ipnets = append(ipnets, ipnet)
    }
    for _, ip := range ipnets {
        subnetInfo.owners[ip.IP.String()] = owner
    }
    return ipnets, nil
}
```

One IP is returned per subnet of the switch, so a dual-stack pod gets one IPv4 and one IPv6 address in a single call.

**Step 3.3**: Generate MAC address

MAC addresses are deterministically derived from the pod's first IP address using the prefix `0a:58`.

```go
// go-controller/pkg/util/net.go
// IPAddrToHWAddr takes the four octets of IPv4 address (aa.bb.cc.dd, for example) and uses them in creating
// a MAC address (0A:58:AA:BB:CC:DD).  For IPv6, create a hash from the IPv6 string and use that for MAC Address.
func IPAddrToHWAddr(ip net.IP) net.HardwareAddr {
    // Ensure that for IPv4, we are always working with the IP in 4-byte form.
    ip4 := ip.To4()
    if ip4 != nil {
        // safe to use private MAC prefix: 0A:58
        return net.HardwareAddr{0x0A, 0x58, ip4[0], ip4[1], ip4[2], ip4[3]}
    }

    hash := sha256.Sum256([]byte(ip.String()))
    return net.HardwareAddr{0x0A, 0x58, hash[0], hash[1], hash[2], hash[3]}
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

Still inside `allocatePodAnnotation`, the controller fills a `util.PodAnnotation` (IPs, MAC, gateways, routes, role) and writes it to the pod with `updatePodAnnotationWithRetry`, which wraps `util.UpdatePodAnnotationWithRetry`. If the update fails, the IPs allocated in this attempt are released again.

**Pod Annotation Result**:

```yaml
annotations:
  k8s.ovn.org/pod-networks: |
    {
      "default": {
        "ip_addresses": ["10.128.0.5/24"],
        "mac_address": "0a:58:0a:80:00:05",
        "gateway_ips": ["10.128.0.1"],
        "ip_address": "10.128.0.5/24",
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
    IP Allocator->>IP Allocator: Exclude 10.128.0.1 (gateway)
    IP Allocator->>IP Allocator: Exclude 10.128.0.2 (mgmt port)

    Pod->>Zone Controller: Pod created (Watch event)
    Zone Controller->>IP Allocator: AllocateNextIPs(switch, owner)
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
# The allocator state is in memory only; the persisted result is the pod annotation.
# At log level 5 the zone controller logs each pod add:
kubectl logs -n ovn-kubernetes ovnkube-node-<node1> -c ovnkube-controller | grep "addLogicalPort took"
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

# Error contains: failed to allocate new IPs for node1: <allocator full error>
```

**Solutions**:
1. **Expand cluster network**: Use larger CIDR (e.g., /14 allows 4 × /16 subnets = 262k IPs)
2. **Allocate larger node subnets**: Change from /24 to /23 (512 IPs per node)
3. **Add more nodes**: Distribute pods across more nodes

### Multiple Subnets Per Node

A node gets exactly one subnet per IP family (`allocateNodeSubnets` expects one subnet in single-stack and two in dual-stack). A second subnet of the same family is not allocated for pod density; extra or invalid subnets found in the annotation are released.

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

<!-- code-validated: d1130b92a 2026-12-01 -->
