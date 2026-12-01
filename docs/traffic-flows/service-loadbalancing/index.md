# Service & Load Balancing Traffic Flows

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Status**: Phase 4, Week 18 - **COMPLETE**
> **Purpose**: Complete documentation of Kubernetes Service traffic flows and OVN Load_Balancer implementation

---

## Overview

This section documents how Kubernetes Services are implemented in OVN-Kubernetes using OVN Load_Balancers. Services provide stable virtual IPs (VIPs) for accessing groups of pods, with OVN handling DNAT-based load balancing.

**Service Types Covered**:
1. **ClusterIP** - Internal cluster access via ClusterIP VIP
2. **NodePort** - External access via NodeIP:NodePort
3. **LoadBalancer** - External access via cloud-allocated external IP

**Key Components**:
- **OVN Load_Balancer** - NBDB object implementing L4 load balancing
- **VIPs** - Virtual IP:Port combinations (ClusterIP:Port, NodeIP:NodePort, ExternalIP:Port)
- **DNAT** - Destination NAT from VIP to backend pod IPs
- **Connection Tracking** - OVS conntrack maintains connection state
- **EndpointSlice** - Kubernetes objects representing service backends

---

## Service & Load Balancing Documents

### 1. Service Creation Workflow

**End-to-end Service creation and Load_Balancer programming**

[📄 Service Creation Workflow](service-creation.md)

**Key Topics**:
- Service manifest → API server → Services controller
- EndpointSlice creation by endpoint controller
- VIP map construction (ClusterIP:Port → PodIP:TargetPort)
- Load_Balancer creation in NBDB with VIPs
- Attachment to node switch and gateway router
- ovn-northd translation to SBDB logical flows
- Service types: ClusterIP, NodePort, LoadBalancer

**Timeline**: ~200ms from Service creation to Load_Balancer programmed

**Example NBDB Load_Balancer**:
```bash
name: "Service_default/nginx-service_TCP_node_router+switch_node1"
vips: {
  "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
}
```

---

### 2. EndpointSlice Synchronization

**Real-time VIP updates as backends change**

[📄 EndpointSlice Synchronization](endpoint-sync.md)

**Key Topics**:
- EndpointSlice events: endpoint added, removed, ready state changes
- Services controller watches and rebuilds VIP map
- Load_Balancer VIP updates in NBDB
- Rolling deployment with zero downtime
- Multiple EndpointSlice handling (>100 endpoints per slice)
- Readiness probe integration

**Timeline**: ~200ms from endpoint ready to Load_Balancer VIP updated

**Synchronization Scenarios**:
```
Scenario 1: New pod added
  ├─ Scale deployment 2→3 replicas
  ├─ EndpointSlice updated with new endpoint (ready: true)
  ├─ Services controller rebuilds VIP map
  └─ Load_Balancer VIPs updated with new backend

Scenario 2: Pod fails readiness probe
  ├─ Pod readiness: true → false
  ├─ EndpointSlice updated (ready: false)
  ├─ Services controller excludes not-ready endpoint
  └─ Load_Balancer VIPs updated (backend removed)
```

---

### 3. ClusterIP Traffic Flow

**Pod-to-service traffic with DNAT**

[📄 ClusterIP Traffic Flow](clusterip-flow.md)

**Key Topics**:
- ClusterIP VIP (e.g., 10.96.0.100:80)
- DNAT at node switch (pod-to-service on same node)
- DNAT + cross-zone routing (pod-to-service on different node)
- Connection tracking for return traffic (un-DNAT)
- Round-robin vs session affinity load balancing
- DNS service (UDP) example
- Performance metrics and scalability limits

**Same-Node Traffic Flow**:
```
Client pod (10.128.0.12) → Service VIP (10.96.0.100:80)
  ├─ Node switch: Match Load_Balancer VIP
  ├─ Node switch: DNAT to backend (10.128.0.10:8080)
  └─ Backend pod receives request

Backend pod replies → Client pod
  ├─ Node switch: Conntrack match
  ├─ Node switch: Un-DNAT (source restored to 10.96.0.100:80)
  └─ Client pod receives reply from service VIP
```

**Cross-Node Traffic Flow**:
```
Client pod (node1) → Service VIP (10.96.0.100:80) → Backend pod (node2)
  ├─ Node switch (node1): DNAT to backend on node2 (10.128.1.10:8080)
  ├─ Cluster router (node1): Route to node2 subnet
  ├─ Transit switch: Cross-zone tunnel (Geneve)
  ├─ Cluster router (node2): Receive from transit
  └─ Node switch (node2): Route to backend pod

Return path: Backend (node2) → Transit → Node1 → Un-DNAT → Client
```

---

### 4. NodePort Traffic Flow

**External-to-service traffic via NodeIP:NodePort**

[📄 NodePort Traffic Flow](nodeport-flow.md)

**Key Topics**:
- NodePort range (30000-32767)
- External traffic → NodeIP:NodePort VIP
- DNAT at gateway router
- externalTrafficPolicy: Cluster vs Local
- Source IP preservation (Local policy)
- Health check endpoint (:10256/healthz)
- SNAT for cross-node traffic (Cluster policy)
- Multiple node entry points

**External Traffic Flow (externalTrafficPolicy: Cluster)**:
```
External client (203.0.113.50) → Node1 IP:NodePort (192.168.1.10:30080)
  ├─ Gateway router (node1): Match NodePort VIP
  ├─ Gateway router: DNAT to backend (may be on different node)
  ├─ If backend on node2: SNAT to node1 IP (ensure return path)
  ├─ Transit switch: Cross-zone if needed
  └─ Backend pod receives request

Return path: Backend → Node1 gateway router → Un-DNAT → External client
  (Client sees reply from 192.168.1.10:30080)
```

**Local Policy (externalTrafficPolicy: Local)**:
```
External client → Node1 IP:NodePort (192.168.1.10:30080)
  ├─ Gateway router (node1): DNAT to LOCAL backend only
  ├─ No SNAT (source IP preserved)
  └─ Backend sees real client IP (203.0.113.50)

Health check:
  ├─ Node1 with local backends: :10256/healthz → 200 OK
  └─ Node3 without local backends: :10256/healthz → 503 Unavailable
```

---

### 5. LoadBalancer Traffic Flow

**External-to-service traffic via external IP**

[📄 LoadBalancer Traffic Flow](loadbalancer-flow.md)

**Key Topics**:
- Cloud provider integration (AWS ELB, GCP LB, Azure LB)
- MetalLB for bare metal (L2 and BGP modes)
- External IP allocation and VIP programming
- Cloud LB → NodePort → OVN DNAT → Backend (double NAT)
- MetalLB L2 mode: Direct ExternalIP VIP processing
- externalTrafficPolicy: Local for source IP preservation
- IP assignment modes: auto-assigned, requested, shared

**Cloud Provider Flow**:
```
External client → Cloud LB (203.0.113.10:80)
  ├─ Cloud LB: Forward to NodeIP:NodePort (192.168.1.10:30080)
  ├─ Gateway router (node1): DNAT to backend
  └─ Backend pod receives request

Return path:
  ├─ Backend → Node1 gateway router → Un-DNAT (→ NodeIP:NodePort)
  ├─ Cloud LB: Un-NAT (→ ExternalIP:80)
  └─ Client receives reply from 203.0.113.10:80
```

**MetalLB L2 Mode Flow**:
```
External client → MetalLB external IP (203.0.113.10:80)
  ├─ ARP resolves to node1 MAC (MetalLB speaker announces)
  ├─ Traffic arrives at node1 eth0 with dst=203.0.113.10:80
  ├─ Gateway router (node1): Match ExternalIP VIP directly
  ├─ Gateway router: DNAT to backend
  └─ Backend pod receives request

No cloud LB NAT - OVN processes ExternalIP VIP directly
```

---

## Quick Reference

### Service Types Comparison

| Type | VIPs | Access From | Use Case |
|------|------|-------------|----------|
| **ClusterIP** | ClusterIP:Port | Internal pods, nodes | Internal service access |
| **NodePort** | ClusterIP:Port<br>NodeIP:NodePort | Internal + External | Dev/test, small-scale external access |
| **LoadBalancer** | ClusterIP:Port<br>NodeIP:NodePort<br>ExternalIP:Port | Internal + External | Production external access |

### VIP Programming Locations

| VIP Type | Attached To | Purpose |
|----------|-------------|---------|
| ClusterIP:Port | Node switch | Pod-to-service traffic |
| ClusterIP:Port | Gateway router | Host-to-service traffic |
| NodeIP:NodePort | Gateway router | External-to-service via NodePort |
| ExternalIP:Port | Gateway router | External-to-service via LoadBalancer (MetalLB L2) |

### Load Balancing Algorithms

| Algorithm | Configuration | Behavior |
|-----------|---------------|----------|
| **Round-robin** | `selection_fields: []` | Distribute connections evenly across backends |
| **Session affinity** | `selection_fields: [ip_src]`<br>`sessionAffinity: ClientIP` | All connections from same client IP → same backend |

---

## Common Workflows

### Create and Test ClusterIP Service

```bash
# Create deployment
kubectl create deployment nginx --image=nginx --replicas=3

# Expose as ClusterIP service
kubectl expose deployment nginx --name=nginx-service --port=80 --target-port=8080

# Get service
kubectl get svc nginx-service
NAME            TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
nginx-service   ClusterIP   10.96.0.100    <none>        80/TCP    1m

# Test from client pod
kubectl run test --rm -it --image=curlimages/curl -- curl http://nginx-service:80

# Check Load_Balancer in NBDB
ovn-nbctl lb-list | grep nginx-service

# Check VIPs
ovn-nbctl list load_balancer | grep -A5 "10.96.0.100:80"
```

### Create and Test NodePort Service

```bash
# Expose as NodePort
kubectl expose deployment nginx --name=nginx-nodeport --type=NodePort \
  --port=80 --target-port=8080

# Get NodePort
kubectl get svc nginx-nodeport
NAME             TYPE       CLUSTER-IP      EXTERNAL-IP   PORT(S)        AGE
nginx-nodeport   NodePort   10.96.100.200   <none>        80:30080/TCP   1m

# Test from external client
curl http://<node-ip>:30080

# Check NodePort VIP in NBDB
ovn-nbctl list load_balancer | grep -A10 nginx-nodeport
# Should show both ClusterIP and NodePort VIPs
```

### Create and Test LoadBalancer Service

```bash
# Expose as LoadBalancer
kubectl expose deployment nginx --name=nginx-lb --type=LoadBalancer \
  --port=80 --target-port=8080

# Wait for external IP
kubectl get svc nginx-lb --watch
NAME       TYPE           CLUSTER-IP      EXTERNAL-IP     PORT(S)        AGE
nginx-lb   LoadBalancer   10.96.100.300   <pending>       80:31234/TCP   5s
nginx-lb   LoadBalancer   10.96.100.300   203.0.113.10    80:31234/TCP   45s

# Test from external client
curl http://203.0.113.10:80

# Check external IP allocation
kubectl get svc nginx-lb -o jsonpath='{.status.loadBalancer.ingress}'
```

### Enable Source IP Preservation

```bash
# Patch service to use Local policy
kubectl patch svc nginx-nodeport -p '{"spec":{"externalTrafficPolicy":"Local"}}'

# Verify
kubectl get svc nginx-nodeport -o jsonpath='{.spec.externalTrafficPolicy}'
# Output: Local

# Check health check endpoint
curl http://<node-ip>:10256/healthz
# 200 OK = node has local backends
# 503 = no local backends
```

---

## Troubleshooting Guide

### Service Not Reachable from Pods

**Symptom**: `curl: (7) Failed to connect to 10.96.0.100 port 80`

**Debug Steps**:
```bash
# 1. Check service exists
kubectl get svc nginx-service

# 2. Check endpoints (backends)
kubectl get endpoints nginx-service

# 3. Check Load_Balancer in NBDB
ovn-nbctl lb-list | grep nginx-service

# 4. Check Load_Balancer VIPs
ovn-nbctl list load_balancer | grep "10.96.0.100:80"

# 5. Check logical flows
ovn-sbctl lflow-list node1 | grep "10.96.0.100"

# 6. Check if pods are ready
kubectl get pods -l app=nginx
```

**Common Fixes**:
- No endpoints → Check pod selector matches deployment labels
- Load_Balancer not found → Restart Services controller
- VIPs empty → Check EndpointSlice has ready endpoints

### NodePort Not Accessible from External

**Symptom**: External client cannot reach NodeIP:NodePort

**Debug Steps**:
```bash
# 1. Check NodePort allocation
kubectl get svc <service> -o yaml | grep nodePort

# 2. Test from node itself
curl localhost:<nodeport>

# 3. Check firewall
firewall-cmd --list-ports | grep <nodeport>

# 4. Check Load_Balancer on gateway router
ovn-nbctl lr-lb-list GR_node1 | grep <nodeport>

# 5. Check logical flows on gateway router
ovn-sbctl lflow-list GR_node1 | grep <nodeport>
```

**Common Fixes**:
- Port blocked → Open NodePort range (30000-32767) in firewall
- Load_Balancer not on GR → Restart Services controller
- Test from node works → Firewall or network issue

### Source IP Not Preserved

**Symptom**: Backend logs show node IP instead of client IP

**Debug Steps**:
```bash
# 1. Check external traffic policy
kubectl get svc <service> -o jsonpath='{.spec.externalTrafficPolicy}'

# 2. Check backend logs
kubectl logs <backend-pod> | grep "Remote"

# 3. Check if backend is on different node than ingress
kubectl get pod <backend-pod> -o wide
```

**Fix**: Set `externalTrafficPolicy: Local`
```bash
kubectl patch svc <service> -p '{"spec":{"externalTrafficPolicy":"Local"}}'
```

### LoadBalancer External IP Pending

**Symptom**: `EXTERNAL-IP` shows `<pending>` indefinitely

**Debug Steps**:
```bash
# 1. Check cloud controller manager logs (if cloud provider)
kubectl logs -n kube-system -l app=cloud-controller-manager

# 2. Check MetalLB controller logs (if MetalLB)
kubectl logs -n metallb-system -l component=controller

# 3. Check MetalLB IP pools
kubectl get ipaddresspool -n metallb-system

# 4. Describe service for events
kubectl describe svc <service>
```

**Common Fixes**:
- No cloud provider → Install MetalLB
- MetalLB IP pool exhausted → Expand IP pool or delete unused services
- MetalLB not installed → Install MetalLB

---

## Performance Metrics

### Service Load Balancing Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **Service creation to LB programmed** | ~200ms | VIP map build + NBDB update |
| **Endpoint update to VIP change** | ~200ms | EndpointSlice sync latency |
| **DNAT latency (ClusterIP)** | ~50µs | OVS ct_lb action overhead |
| **DNAT latency (NodePort)** | ~100µs | Gateway router + node switch |
| **Round-robin selection** | ~10µs | Hash calculation |
| **Conntrack lookup** | ~20µs | Existing connection match |

### Scalability Limits

| Limit | Value | Notes |
|-------|-------|-------|
| **Max backends per VIP** | ~1000 | Practical limit (VIP string length) |
| **Max VIPs per Load_Balancer** | ~100 | Multiple ports per service |
| **Max Load_Balancers per zone** | 10,000+ | One per service per zone |
| **Max concurrent connections** | 1M+ | OVS conntrack table size |
| **VIP updates per second** | ~100 | Endpoint change rate limiting |

---

## Verification Commands Reference

### NBDB Queries

```bash
# List all Load_Balancers
ovn-nbctl lb-list

# Show Load_Balancer details
ovn-nbctl list load_balancer <uuid>

# Find Load_Balancer by service name
ovn-nbctl find load_balancer external_ids:k8s.ovn.org/owner="default/nginx-service"

# Check VIPs for specific ClusterIP
ovn-nbctl find load_balancer vips:10.96.0.100:80

# Check Load_Balancers attached to node switch
ovn-nbctl ls-lb-list node1

# Check Load_Balancers attached to gateway router
ovn-nbctl lr-lb-list GR_node1
```

### SBDB Queries

```bash
# Show logical flows for service VIP
ovn-sbctl lflow-list node1 | grep "10.96.0.100"

# Show load balancer flows (table 11 for switch, table 6 for router)
ovn-sbctl lflow-list node1 | grep "ls_in_lb"
ovn-sbctl lflow-list GR_node1 | grep "lr_in_lb"

# Count load balancer flows
ovn-sbctl lflow-list node1 | grep -c "ct_lb"
```

### OVS Queries

```bash
# Show OpenFlow flows for service VIP
ovs-ofctl dump-flows br-int table=11 | grep "nw_dst=10.96.0.100"

# Show conntrack entries for service
ovs-appctl dpctl/dump-conntrack | grep "10.96.0.100"

# Count active service connections
ovs-appctl dpctl/dump-conntrack | grep -c "dst=10.96.0.100"
```

### Kubernetes Queries

```bash
# List services with types
kubectl get svc -A -o wide

# Show service endpoints
kubectl get endpoints <service>

# Show EndpointSlices
kubectl get endpointslice -l kubernetes.io/service-name=<service>

# Check service external traffic policy
kubectl get svc <service> -o jsonpath='{.spec.externalTrafficPolicy}'

# Get LoadBalancer external IP
kubectl get svc <service> -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
```

---

## Best Practices Summary

### 1. Service Configuration

✅ **Good**: Use readiness probes to ensure only healthy pods receive traffic
```yaml
spec:
  containers:
  - name: app
    readinessProbe:
      httpGet:
        path: /healthz
        port: 8080
```

✅ **Good**: Use `externalTrafficPolicy: Local` for source IP preservation
```yaml
spec:
  type: LoadBalancer
  externalTrafficPolicy: Local
```

✅ **Good**: Use session affinity for stateful applications
```yaml
spec:
  sessionAffinity: ClientIP
  sessionAffinityConfig:
    clientIP:
      timeoutSeconds: 10800
```

### 2. Monitoring and Alerting

✅ **Good**: Monitor endpoint count
```bash
kubectl get endpoints <service> -o json | \
  jq '.subsets[].addresses | length'
```

✅ **Good**: Alert on service without endpoints
```bash
kubectl get endpoints <service> -o json | \
  jq '.subsets | length'
# Alert if 0
```

✅ **Good**: Monitor external IP allocation time
```bash
# Alert if LoadBalancer external IP pending > 5 minutes
```

### 3. Deployment Strategy

✅ **Good**: Use rolling updates with appropriate maxUnavailable
```yaml
spec:
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxUnavailable: 1
      maxSurge: 1
```

✅ **Good**: Distribute pods across nodes (pod anti-affinity)
```yaml
spec:
  affinity:
    podAntiAffinity:
      preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        podAffinityTerm:
          labelSelector:
            matchLabels:
              app: nginx
          topologyKey: kubernetes.io/hostname
```

---

## See Also

### Related Traffic Flows

- [Pod Lifecycle Flows](../pod-lifecycle/index.md) - Pod creation, network attachment, deletion
- [Pod Traffic Flows](../pod-lifecycle/index.md) - Pod-to-pod, pod-to-external traffic
- [Egress Traffic](../egress-traffic/index.md) - EgressIP, EgressFirewall flows

### Controller Documentation

- [Services Controller](../../controllers/ovn-controller/services-controller.md) - Service reconciliation implementation
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md) - Zone controller overview

### Architecture

- [Architecture Overview](../../architecture/index.md) - OVN-Kubernetes architecture
- [Interconnect Mode](../../architecture/index.md#architecture-mode-interconnect) - Distributed zone architecture

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial service & load balancing index (Phase 4, Week 18) |

---

**Status**: ✅ **Week 18 COMPLETE**

**Service & Load Balancing Documentation**:
- ✅ Service Creation Workflow (626 lines)
- ✅ EndpointSlice Synchronization (583 lines)
- ✅ ClusterIP Traffic Flow (753 lines)
- ✅ NodePort Traffic Flow (844 lines)
- ✅ LoadBalancer Traffic Flow (784 lines)
- ✅ Service & Load Balancing Index (this document)

**Total**: 6 documents, 3,890+ lines of comprehensive service and load balancing documentation

**Next**: Week 19 - Egress Traffic Flows (EgressIP, EgressFirewall, EgressService, EgressQoS)

<!-- code-validated: d1130b92a 2026-12-01 -->
