# Pod Lifecycle Traffic Flows

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Status**: Phase 4, Week 17 - **COMPLETE**
> **Purpose**: Complete documentation of pod network lifecycle

---

## Overview

This section documents the complete lifecycle of pod networking in OVN-Kubernetes, from creation to deletion. Understanding these flows is essential for debugging pod networking issues and understanding how OVN-Kubernetes integrates with Kubernetes.

**Lifecycle Phases**:
1. **Pod Creation** - K8s API → Zone Controller → CNI → OVN LSP
2. **Network Attachment** - veth pair, netns, OVS integration
3. **IP Allocation (IPAM)** - Subnet allocation, IP/MAC assignment
4. **Pod Deletion** - Cleanup and resource release

---

## Pod Lifecycle Documents

### 1. Pod Creation Workflow

**Complete end-to-end pod creation flow**

[📄 Pod Creation Workflow](pod-creation.md)

**Key Topics**:
- Kubernetes pod scheduling and assignment
- Zone controller watches and IP/MAC allocation
- LSP creation in NBDB
- CNI ADD request handling
- OVS port binding and OpenFlow programming
- Sequence diagram of complete flow

**Typical Timeline**: ~550ms from pod creation to Running status

**Covered Steps**:
```
User creates Pod
  ↓
API server stores Pod
  ↓
Scheduler assigns to node
  ↓
Zone controller allocates IP/MAC
  ↓
Zone controller creates LSP in NBDB
  ↓
Kubelet creates pod sandbox
  ↓
CNI ADD request
  ↓
veth pair created, netns configured
  ↓
OVS port added with iface-id
  ↓
ovn-controller binds port
  ↓
Pod status: Running
```

---

### 2. Network Attachment Process

**Deep dive into physical network setup**

[📄 Network Attachment Process](network-attachment.md)

**Key Topics**:
- veth pair creation and configuration
- Network namespace isolation
- IP address and route configuration in pod netns
- Static ARP entry for gateway
- OVS br-int port attachment
- External IDs linking OVS to OVN

**Typical Timeline**: ~150ms for veth/netns/OVS setup

**Physical Components Created**:
```
veth pair: veth1a2b3c4d (host) ↔ eth0 (pod)
  ↓
Pod netns: /var/run/netns/cni-1a2b3c4d
  ↓
eth0 in pod netns with IP 10.128.0.5/24
  ↓
veth1a2b3c4d attached to OVS br-int
  ↓
external_ids:iface-id=default_nginx-pod
```

---

### 3. IPAM (IP Address Management)

**IP and MAC address allocation**

[📄 IPAM Flow](ipam-flow.md)

**Key Topics**:
- Cluster-level subnet allocation (cluster manager)
- Node subnet assignment (/24 per node)
- Zone-level IP allocation from node subnet
- Deterministic MAC generation (0a:58:IP-hex)
- IP allocator state management
- Dual-stack IPAM (IPv4 + IPv6)

**Allocation Hierarchy**:
```
Cluster Network: 10.128.0.0/14 (262k IPs)
  ↓
Node Subnet: 10.128.0.0/24 (252 usable IPs)
  ↓
Reserved IPs:
  - 10.128.0.0: Network address
  - 10.128.0.1: Cluster router gateway
  - 10.128.0.2: Management port (ovn-k8s-mp0)
  - 10.128.0.255: Broadcast
  ↓
Pod IPs: 10.128.0.3 - 10.128.0.254
  ↓
Example allocation:
  - Pod nginx-pod: 10.128.0.5
  - MAC: 0a:58:0a:80:00:05 (derived from IP)
```

---

### 4. Pod Deletion Workflow

**Network cleanup and resource release**

[📄 Pod Deletion Workflow](pod-deletion.md)

**Key Topics**:
- Graceful vs forced pod deletion
- CNI DEL request handling
- OVS port and veth removal
- ovn-controller port unbinding
- LSP deletion from NBDB
- IP/MAC release back to allocator
- Orphaned resource detection and cleanup

**Typical Timeline**: ~30.4s with graceful shutdown (400ms for network cleanup)

**Cleanup Steps**:
```
kubectl delete pod
  ↓
deletionTimestamp set
  ↓
SIGTERM → container (30s grace period)
  ↓
CNI DEL request
  ↓
OVS port removed from br-int
  ↓
ovn-controller unbinds port
  ↓
Zone controller deletes LSP
  ↓
IP/MAC released to allocator
  ↓
Network namespace deleted
  ↓
Pod removed from etcd
```

---

## Quick Reference

### Pod Creation Commands

```bash
# Create pod
kubectl apply -f pod.yaml

# Check pod IP
kubectl get pod nginx-pod -o wide

# View pod annotation
kubectl get pod nginx-pod -o yaml | grep "k8s.ovn.org/pod-networks" -A10

# Check LSP in NBDB
ovn-nbctl list logical_switch_port | grep nginx-pod

# Check OVS port
ovs-vsctl show | grep -A5 veth
```

### Network Attachment Verification

```bash
# Check veth pair
ip link show type veth

# Check pod netns
ip netns list

# Enter pod netns
POD_PID=$(crictl inspect <container-id> | jq -r '.info.pid')
nsenter -t $POD_PID -n ip addr

# Check OVS external_ids
ovs-vsctl get interface <veth> external_ids
```

### IPAM Verification

```bash
# Check node subnet allocation
kubectl get node node1 -o yaml | grep "k8s.ovn.org/node-subnets"

# Check pod IP allocation
kubectl get pods --all-namespaces -o wide | grep <node>

# Verify MAC derivation
# IP: 10.128.0.5 → MAC: 0a:58:0a:80:00:05
kubectl exec <pod> -- ip link show eth0
```

### Pod Deletion Verification

```bash
# Delete pod
kubectl delete pod nginx-pod

# Verify OVS port removed
ovs-vsctl list-ports br-int

# Verify LSP deleted
ovn-nbctl list logical_switch_port | grep nginx-pod

# Check for orphaned LSPs
ovn-nbctl list logical_switch_port | grep "k8s.ovn.org/pod-name"
```

---

## Common Workflows

### Debug Pod Networking Issue

```bash
# 1. Check pod status
kubectl get pod <pod-name> -o yaml

# 2. Check pod annotation (IP/MAC)
kubectl get pod <pod-name> -o yaml | grep "k8s.ovn.org/pod-networks"

# 3. Check LSP in NBDB
ovn-nbctl list logical_switch_port | grep <pod-name>

# 4. Check OVS port binding
ovn-sbctl list port_binding | grep <pod-name>

# 5. Check veth and netns
ip link show type veth
ip netns list

# 6. Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server

# 7. Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller
```

### Force Pod Restart with Network Reset

```bash
# Delete pod (will trigger cleanup and recreation)
kubectl delete pod <pod-name>

# Or force delete if stuck
kubectl delete pod <pod-name> --grace-period=0 --force

# Recreate (if not managed by ReplicaSet/Deployment)
kubectl apply -f pod.yaml
```

### Cleanup Orphaned LSPs

```bash
# List all LSPs
ovn-nbctl list logical_switch_port

# Compare to running pods
kubectl get pods --all-namespaces -o custom-columns=NAME:.metadata.name

# Manually delete orphaned LSP
ovn-nbctl lsp-del <orphaned-lsp-name>
```

---

## Troubleshooting Guide

### Pod Stuck in ContainerCreating

**Possible Causes**:
1. No IP allocation (IPAM exhausted or zone controller down)
2. CNI ADD failure (veth creation or OVS port issue)
3. LSP not created in NBDB
4. ovn-controller not binding port

**Debug Steps**:
```bash
# 1. Check if pod has IP annotation
kubectl get pod <pod> -o yaml | grep "k8s.ovn.org/pod-networks"

# 2. Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller

# 3. Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server

# 4. Check LSP in NBDB
ovn-nbctl list logical_switch_port | grep <pod-name>

# 5. Check node subnet allocation
kubectl get node <node> -o yaml | grep "k8s.ovn.org/node-subnets"
```

### Pod Network Not Working

**Possible Causes**:
1. OVS port not bound (iface-id mismatch)
2. OpenFlow rules not programmed
3. Port security blocking traffic
4. Missing routes in pod netns

**Debug Steps**:
```bash
# 1. Check OVS port external_ids
ovs-vsctl get interface <veth> external_ids

# 2. Check port binding in SBDB
ovn-sbctl list port_binding | grep <pod-name>

# 3. Check OpenFlow rules
ovs-ofctl dump-flows br-int | grep <pod-mac>

# 4. Check routes in pod netns
kubectl exec <pod> -- ip route

# 5. Test connectivity
kubectl exec <pod> -- ping -c 1 10.128.0.1  # Gateway
kubectl exec <pod> -- ping -c 1 <another-pod-ip>
```

### Pod Stuck in Terminating

**Possible Causes**:
1. Finalizers preventing deletion
2. CNI DEL hung
3. Node failure (pod on unreachable node)

**Debug Steps**:
```bash
# 1. Check for finalizers
kubectl get pod <pod> -o yaml | grep finalizers

# 2. Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server

# 3. Check node status
kubectl get node <node>

# 4. Force delete if necessary
kubectl delete pod <pod> --grace-period=0 --force
```

---

## Performance Metrics

### Pod Creation Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **Zone controller IP allocation** | ~50ms | Allocate IP, create LSP |
| **CNI ADD processing** | ~100ms | veth, netns, OVS port |
| **ovn-controller binding** | ~100ms | Port bind, flow programming |
| **Total network setup** | ~550ms | From pod creation to Running |

**Factors Affecting Performance**:
- Node load (CPU/memory pressure)
- NBDB size (more LSPs = slower queries)
- OVS flow count (more flows = slower updates)
- Network latency to API server

### IPAM Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **Subnet allocation** | ~50ms | Cluster manager |
| **IP allocation** | ~10ms | Zone controller local allocator |
| **MAC generation** | <1ms | Deterministic from IP |

### Deletion Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **Graceful shutdown** | 30s (default) | Container termination |
| **CNI DEL processing** | ~50ms | OVS port removal |
| **LSP cleanup** | ~50ms | Zone controller NBDB update |
| **Total network cleanup** | ~400ms | Excluding graceful shutdown |

---

## See Also

### Related Traffic Flows

- [Pod Traffic Flows](../pod-lifecycle/index.md) - Pod-to-pod, pod-to-external traffic
- [Service Load Balancing](../service-loadbalancing/index.md) - Service traffic flows
- [Egress Traffic](../egress-traffic/index.md) - EgressIP, EgressFirewall flows

### Controller Documentation

- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md) - Zone controller pod handling
- [Network Cluster Controller](../../controllers/cluster-manager/default-network-cluster.md) - Subnet allocation

### Architecture

- [Architecture Overview](../../architecture/index.md) - OVN-Kubernetes architecture

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial pod lifecycle index (Phase 4, Week 17) |

---

**Status**: ✅ **Week 17 COMPLETE**

**Pod Lifecycle Documentation**:
- ✅ Pod Creation Workflow
- ✅ Network Attachment Process
- ✅ IPAM Flow
- ✅ Pod Deletion Workflow

**Next**: Week 18 - Service & Load Balancing Flows

<!-- code-validated: d1130b92a 2026-12-01 -->
