# LoadBalancer Traffic Flow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document external-to-service traffic via LoadBalancer type with external IP

---

## Overview

LoadBalancer services provision an external load balancer (via cloud provider or MetalLB) that allocates an external IP. This external IP is then programmed as a VIP in OVN Load_Balancers, allowing external clients to access services via a dedicated IP address.

**Key Concepts**:
- **External IP**: Public/external IP allocated by cloud provider or MetalLB
- **LoadBalancer Service**: Superset of NodePort (includes both external IP and NodePort)
- **Cloud Integration**: Cloud controller manager provisions external LB
- **MetalLB**: Software load balancer for bare metal clusters
- **Triple VIPs**: Service has ClusterIP, NodePort, and ExternalIP VIPs

---

## Traffic Flow Scenario

**Topology**:
```
┌─────────────────────────────────────────────────────────────────┐
│ Internet / External Network                                     │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ External     │                                               │
│  │ Client       │                                               │
│  │              │                                               │
│  │ (anywhere)   │                                               │
│  └──────┬───────┘                                               │
│         │                                                       │
│         │ HTTP GET                                              │
│         │ 203.0.113.10:80  ◄── External IP                      │
└─────────┼───────────────────────────────────────────────────────┘
          │
          │
┌─────────┼───────────────────────────────────────────────────────┐
│ Cloud   │ External Load Balancer (managed by cloud provider)   │
│ Provider│                                                       │
│         │ Backend Pool:                                         │
│         │   - 192.168.1.10:30080 (node1)                        │
│         │   - 192.168.1.11:30080 (node2)                        │
│         │   - 192.168.1.12:30080 (node3)                        │
└─────────┼───────────────────────────────────────────────────────┘
          │
          │ Forward to NodeIP:NodePort
          ▼
┌─────────────────────────────────────────────────────────────────┐
│ Kubernetes Cluster (OVN-Kubernetes)                            │
│                                                                 │
│  ┌──────────────────────────────────────────────┐              │
│  │ Node 1 (192.168.1.10)                        │              │
│  │                                               │              │
│  │  ┌────────────────┐    ┌──────────────────┐  │              │
│  │  │ Gateway Router │───►│ Load_Balancer    │  │              │
│  │  │ (GR_node1)     │    │                  │  │              │
│  │  │                │    │ VIPs:            │  │              │
│  │  │ Receives:      │    │ - ClusterIP:80   │  │              │
│  │  │ 192.168.1.10:  │    │ - NodeIP:30080   │  │              │
│  │  │   30080        │    │ - ExternalIP:80  │  │              │
│  │  └────────────────┘    └────────┬─────────┘  │              │
│  │                                 │            │              │
│  │                        ┌────────▼─────────┐  │              │
│  │                        │ Backend Pods     │  │              │
│  │                        │ 10.128.0.10:8080 │  │              │
│  │                        │ 10.128.0.11:8080 │  │              │
│  │                        └──────────────────┘  │              │
│  └──────────────────────────────────────────────┘              │
└─────────────────────────────────────────────────────────────────┘

Service: nginx-service (LoadBalancer)
  ClusterIP: 10.96.0.100:80
  NodePort: 30080
  ExternalIP: 203.0.113.10:80 (allocated by cloud/MetalLB)
  TargetPort: 8080
  Backends: 10.128.0.10:8080, 10.128.0.11:8080, 10.128.1.10:8080
```

**Test Setup**:

```bash
# Create nginx deployment
kubectl create deployment nginx --image=nginx --replicas=3

# Expose as LoadBalancer service
kubectl expose deployment nginx --name=nginx-service --type=LoadBalancer \
  --port=80 --target-port=8080

# Wait for external IP allocation
kubectl get svc nginx-service --watch
NAME            TYPE           CLUSTER-IP     EXTERNAL-IP     PORT(S)        AGE
nginx-service   LoadBalancer   10.96.0.100    <pending>       80:30080/TCP   5s
nginx-service   LoadBalancer   10.96.0.100    203.0.113.10    80:30080/TCP   30s

# Test from external client
curl http://203.0.113.10:80
```

---

## Cloud Provider Integration

### Cloud Controller Manager

**External IP allocation** is handled by cloud controller manager, not OVN-Kubernetes.

**Workflow**:

```
1. User creates LoadBalancer service
     ↓
2. Kubernetes API server creates Service with type: LoadBalancer
     ↓
3. Cloud controller manager detects new LoadBalancer service
     ↓
4. Cloud controller manager calls cloud provider API
   - AWS: Create ELB/ALB/NLB
   - GCP: Create Load Balancer
   - Azure: Create Azure Load Balancer
     ↓
5. Cloud provider allocates external IP (e.g., 203.0.113.10)
     ↓
6. Cloud controller manager updates Service.status.loadBalancer.ingress
     ↓
7. OVN-Kubernetes Services controller adds ExternalIP VIP to Load_Balancer
```

**Service Status After Allocation**:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: LoadBalancer
  clusterIP: 10.96.0.100
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080
status:
  loadBalancer:
    ingress:
    - ip: 203.0.113.10  # External IP allocated by cloud provider
```

### Cloud Load Balancer Configuration

**Cloud LB backend pool** points to NodeIP:NodePort on each node:

```
Cloud Load Balancer (203.0.113.10:80)
  ├─► Backend: 192.168.1.10:30080 (node1) - health check: /healthz
  ├─► Backend: 192.168.1.11:30080 (node2) - health check: /healthz
  └─► Backend: 192.168.1.12:30080 (node3) - health check: /healthz
```

**Traffic flow**:
```
External Client → Cloud LB (203.0.113.10:80)
                    ↓
              NodeIP:NodePort (e.g., 192.168.1.10:30080)
                    ↓
              OVN Load_Balancer DNAT
                    ↓
              Backend Pod (10.128.0.10:8080)
```

---

## Packet Flow - External Client to Backend

### Scenario: External Client → ExternalIP → Backend

**External client sends request to external IP**:

```bash
# From anywhere on internet
curl http://203.0.113.10:80
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Internet | 198.51.100.50:54321 | 203.0.113.10:80 | Client sends to external IP |
| 2 | Cloud Load Balancer | 198.51.100.50:54321 | 203.0.113.10:80 | Cloud LB receives |
| 3 | Cloud LB (NAT) | 198.51.100.50:54321 | **192.168.1.10:30080** | **Cloud LB forwards to NodePort** |
| 4 | Node1 eth0 | 198.51.100.50:54321 | 192.168.1.10:30080 | Packet arrives at node |
| 5 | GR_node1 (ingress) | 198.51.100.50:54321 | 192.168.1.10:30080 | Enter gateway router |
| 6 | GR_node1 (ct_lb) | 198.51.100.50:54321 | 192.168.1.10:30080 | **OVN DNAT** |
| 7 | GR_node1 (post-DNAT) | 198.51.100.50:54321 | **10.128.0.10:8080** | Backend selected |
| 8 | Node switch | 198.51.100.50:54321 | 10.128.0.10:8080 | Route to backend |
| 9 | Backend pod | 198.51.100.50:54321 | 10.128.0.10:8080 | Backend receives request |

**Return Traffic**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Backend pod | 10.128.0.10:8080 | 198.51.100.50:54321 | Backend sends reply |
| 2 | Node switch | 10.128.0.10:8080 | 198.51.100.50:54321 | Route to gateway |
| 3 | GR_node1 (conntrack) | 10.128.0.10:8080 | 198.51.100.50:54321 | Match existing connection |
| 4 | GR_node1 (un-DNAT) | **192.168.1.10:30080** | 198.51.100.50:54321 | **OVN un-DNAT** |
| 5 | Node1 eth0 | 192.168.1.10:30080 | 198.51.100.50:54321 | Exit to cloud LB |
| 6 | Cloud LB (un-NAT) | **203.0.113.10:80** | 198.51.100.50:54321 | **Cloud LB un-NAT** |
| 7 | Internet | 203.0.113.10:80 | 198.51.100.50:54321 | Client receives reply |

**Key Observations**:
- **Double NAT**: Cloud LB NAT (ExternalIP → NodeIP:NodePort) + OVN DNAT (NodePort → Backend)
- **Double un-NAT on return**: OVN un-DNAT + Cloud LB un-NAT
- **Client sees ExternalIP**: Traffic appears to come from 203.0.113.10:80

---

## OVN Database State with ExternalIP

### NBDB Load_Balancer with ExternalIP VIP

```bash
# Show Load_Balancer for LoadBalancer service
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list load_balancer | grep -A30 nginx-service

_uuid               : abcd1234-5678-90ab-cdef-123456789abc
external_ids        : {
    "k8s.ovn.org/kind"="Service",
    "k8s.ovn.org/owner"="default/nginx-service"
}
name                : "Service_default/nginx-service_TCP_node_router+switch_node1"
options             : {
    event="false",
    reject="true",
    skip_snat="false"
}
protocol            : tcp
selection_fields    : []  # Round-robin
vips                : {
    "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080",
    "192.168.1.10:30080"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080",
    "203.0.113.10:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
    # ^^^ ExternalIP VIP added
}
```

**VIPs Summary**:
- **ClusterIP VIP**: `10.96.0.100:80` (internal cluster traffic)
- **NodePort VIP**: `192.168.1.10:30080` (direct NodePort access)
- **ExternalIP VIP**: `203.0.113.10:80` (via cloud LB)

**Note**: In practice, ExternalIP VIP may not be programmed in all deployments. Cloud LB typically forwards to NodePort, so ExternalIP VIP is optional. However, some configurations (MetalLB in L2 mode) require ExternalIP VIP.

---

## SBDB Logical Flows for ExternalIP

### Ingress Flow for ExternalIP

```bash
# Show logical flows for ExternalIP on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list GR_node1 | grep "203.0.113.10.*80"

table=6(lr_in_lb), priority=110, match=(ct.new && ip4.dst == 203.0.113.10 && tcp.dst == 80),
    action=(ct_lb(backends=10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080);)
```

**Flow Breakdown**:
- **match**: `ip4.dst == 203.0.113.10 && tcp.dst == 80` (ExternalIP VIP)
- **action**: Same as NodePort - DNAT to backends

**Note**: This flow may not be present if cloud LB handles ExternalIP → NodePort mapping.

---

## MetalLB Integration

**MetalLB** is a bare metal load balancer for Kubernetes clusters without cloud provider integration.

### MetalLB Modes

**1. Layer 2 (L2) Mode**:
- MetalLB assigns external IP to one node
- Node responds to ARP requests for external IP
- All traffic goes through single node (can be bottleneck)

**2. BGP Mode**:
- MetalLB advertises external IP via BGP to upstream routers
- Traffic routed to multiple nodes
- Supports equal-cost multi-path (ECMP)

### L2 Mode Configuration

**MetalLB IPAddressPool**:

```yaml
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
  name: production
  namespace: metallb-system
spec:
  addresses:
  - 203.0.113.10-203.0.113.50  # External IP range
```

**L2Advertisement**:

```yaml
apiVersion: metallb.io/v1beta1
kind: L2Advertisement
metadata:
  name: production
  namespace: metallb-system
spec:
  ipAddressPools:
  - production
```

**Service with MetalLB**:

```bash
# Create LoadBalancer service
kubectl expose deployment nginx --type=LoadBalancer --port=80

# MetalLB allocates IP from pool
kubectl get svc nginx
NAME    TYPE           CLUSTER-IP      EXTERNAL-IP     PORT(S)        AGE
nginx   LoadBalancer   10.96.100.200   203.0.113.10    80:32154/TCP   5s
```

**ARP Announcement**:

```bash
# MetalLB speaker on node1 announces external IP
# Responds to ARP: "Who has 203.0.113.10?" → "node1 MAC address"

# On network segment:
arp -a | grep 203.0.113.10
203.0.113.10 (203.0.113.10) at 52:54:00:12:34:56 [ether] on eth0
#                                ^^^^^^^^^^^^^^^^^^^ Node1 MAC
```

### MetalLB L2 Traffic Flow

**With MetalLB L2, traffic goes directly to node interface** (no cloud LB in middle):

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | External network | 198.51.100.50:54321 | 203.0.113.10:80 | Client sends to external IP |
| 2 | Network switch | 198.51.100.50:54321 | 203.0.113.10:80 | ARP resolves to node1 MAC |
| 3 | Node1 eth0 | 198.51.100.50:54321 | 203.0.113.10:80 | **Direct to node (no cloud LB)** |
| 4 | GR_node1 (ingress) | 198.51.100.50:54321 | 203.0.113.10:80 | Enter gateway router |
| 5 | GR_node1 (ct_lb) | 198.51.100.50:54321 | 203.0.113.10:80 | **OVN DNAT (ExternalIP VIP)** |
| 6 | GR_node1 (post-DNAT) | 198.51.100.50:54321 | **10.128.0.10:8080** | Backend selected |
| 7 | Backend pod | 198.51.100.50:54321 | 10.128.0.10:8080 | Backend receives |

**Key Difference from Cloud LB**:
- **No cloud LB NAT**: Traffic arrives at node with ExternalIP as destination
- **OVN processes ExternalIP directly**: Load_Balancer must have ExternalIP VIP programmed
- **Single node receives all traffic**: L2 mode assigns IP to one node

**OVN Load_Balancer MUST have ExternalIP VIP** in MetalLB L2 mode:

```bash
ovn-nbctl list load_balancer | grep "203.0.113.10:80"

vips: {
    "203.0.113.10:80"="10.128.0.10:8080,..."  # Required for MetalLB L2
}
```

---

## LoadBalancer Source IP Preservation

### Default Behavior (externalTrafficPolicy: Cluster)

**With cloud LB or MetalLB**:
- Traffic forwarded to NodePort on any node
- Source IP may be SNATted by OVN (if backend on different node)
- Backend sees node IP, not client IP

### externalTrafficPolicy: Local

**Preserves source IP**:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: LoadBalancer
  externalTrafficPolicy: Local  # Preserve source IP
  ports:
  - port: 80
    targetPort: 8080
```

**Behavior**:
- Cloud LB / MetalLB only routes to nodes with local backends
- No SNAT applied (source IP preserved)
- Backend sees real client IP

**Health Check**:
- Cloud LB / MetalLB queries `/healthz` endpoint on each node
- Only healthy nodes (with local backends) receive traffic

**Example**:

```
Cloud LB (203.0.113.10)
  ├─► Node1:30080 (2 local backends) ✅ Healthy → receives traffic
  ├─► Node2:30080 (1 local backend)  ✅ Healthy → receives traffic
  └─► Node3:30080 (0 local backends) ❌ Unhealthy → no traffic
```

---

## LoadBalancer IP Assignment Modes

### 1. Auto-Assigned IP (Cloud Provider / MetalLB)

**Default**: Cloud or MetalLB assigns IP from available pool.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: LoadBalancer
  # No loadBalancerIP specified - auto-assigned
  ports:
  - port: 80
    targetPort: 8080
```

**Result**:
```bash
kubectl get svc nginx-service
NAME            TYPE           CLUSTER-IP     EXTERNAL-IP     PORT(S)
nginx-service   LoadBalancer   10.96.0.100    203.0.113.15    80:30080/TCP
#                                              ^^^^^^^^^^^^ Auto-assigned
```

### 2. Requested IP (loadBalancerIP)

**Request specific IP** (deprecated in Kubernetes 1.24, use annotations instead):

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: LoadBalancer
  loadBalancerIP: 203.0.113.10  # Request specific IP
  ports:
  - port: 80
    targetPort: 8080
```

**Modern approach (MetalLB annotation)**:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
  annotations:
    metallb.universe.tf/address-pool: production
    metallb.universe.tf/loadBalancerIPs: 203.0.113.10
spec:
  type: LoadBalancer
  ports:
  - port: 80
    targetPort: 8080
```

### 3. Shared IP (Multiple Services)

**MetalLB supports sharing external IP** across multiple services (different ports):

```yaml
# Service 1: HTTP on port 80
apiVersion: v1
kind: Service
metadata:
  name: web-service
  annotations:
    metallb.universe.tf/allow-shared-ip: "shared-ip-1"
spec:
  type: LoadBalancer
  loadBalancerIP: 203.0.113.10
  ports:
  - name: http
    port: 80
    targetPort: 8080

---
# Service 2: HTTPS on port 443 (same IP)
apiVersion: v1
kind: Service
metadata:
  name: web-service-tls
  annotations:
    metallb.universe.tf/allow-shared-ip: "shared-ip-1"
spec:
  type: LoadBalancer
  loadBalancerIP: 203.0.113.10  # Same IP as web-service
  ports:
  - name: https
    port: 443
    targetPort: 8443
```

**Result**: Both services share 203.0.113.10, different ports.

---

## Verification Commands

### Check LoadBalancer Service Status

```bash
# Get service with external IP
kubectl get svc nginx-service
NAME            TYPE           CLUSTER-IP     EXTERNAL-IP     PORT(S)        AGE
nginx-service   LoadBalancer   10.96.0.100    203.0.113.10    80:30080/TCP   5m

# Check load balancer status
kubectl get svc nginx-service -o jsonpath='{.status.loadBalancer.ingress}'
[{"ip":"203.0.113.10"}]
```

### Check Cloud LB Backend Pool (AWS Example)

```bash
# AWS: Describe ELB
aws elb describe-load-balancers --load-balancer-names <lb-name>

# Check backend instances
aws elb describe-instance-health --load-balancer-name <lb-name>
```

### Check MetalLB Assignment (L2 Mode)

```bash
# Check MetalLB speaker logs
kubectl logs -n metallb-system -l component=speaker

# Look for IP assignment:
# {"caller":"main.go:123","event":"ipAllocated","ip":"203.0.113.10","msg":"IP address assigned","service":"default/nginx-service"}

# Check ARP announcement
kubectl logs -n metallb-system -l component=speaker | grep "ARP"
# {"caller":"layer2.go:456","interface":"eth0","ip":"203.0.113.10","msg":"announcing IP"}
```

### Test External Access

```bash
# From external client
curl http://203.0.113.10:80

# Check which backend responded
kubectl logs -l app=nginx | grep "GET /"
```

### Check ExternalIP VIP in OVN

```bash
# Check if ExternalIP is programmed as VIP
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find load_balancer vips:203.0.113.10:80

# Should show Load_Balancer with ExternalIP VIP (if configured)
```

---

## Common Issues

### Issue 1: External IP Stuck in Pending

**Symptom**:
```bash
kubectl get svc nginx-service
NAME            TYPE           CLUSTER-IP     EXTERNAL-IP   PORT(S)
nginx-service   LoadBalancer   10.96.0.100    <pending>     80:30080/TCP
```

**Possible Causes**:
1. No cloud provider configured (bare metal without MetalLB)
2. MetalLB not installed
3. MetalLB IPAddressPool exhausted
4. Cloud provider API error

**Debug**:

```bash
# Check cloud controller manager logs (cloud provider)
kubectl logs -n kube-system -l app=cloud-controller-manager

# Check MetalLB controller logs
kubectl logs -n metallb-system -l component=controller

# Check MetalLB IP pools
kubectl get ipaddresspool -n metallb-system
```

**Fix**: Install MetalLB or configure cloud provider, verify IP pool availability.

### Issue 2: External IP Not Reachable

**Symptom**: `curl: (7) Failed to connect to 203.0.113.10:80`

**Possible Causes**:
1. Cloud LB not routing to healthy nodes
2. MetalLB ARP not working (L2 mode)
3. Firewall blocking external IP
4. ExternalIP VIP not programmed in OVN (MetalLB L2)

**Debug**:

```bash
# Check cloud LB backend health
# AWS: aws elb describe-instance-health --load-balancer-name <lb-name>

# Check MetalLB speaker logs (L2 mode)
kubectl logs -n metallb-system -l component=speaker | grep "203.0.113.10"

# Test from node
curl http://localhost:30080  # Should work via NodePort

# Check OVN Load_Balancer VIPs
ovn-nbctl find load_balancer vips:203.0.113.10:80
```

**Fix**: Verify cloud LB health checks, check MetalLB ARP, verify OVN VIP.

### Issue 3: Source IP Lost

**Symptom**: Backend logs show internal IP instead of client IP

**Cause**: externalTrafficPolicy: Cluster (default) with cross-node traffic

**Debug**:

```bash
# Check external traffic policy
kubectl get svc nginx-service -o jsonpath='{.spec.externalTrafficPolicy}'

# Check backend logs
kubectl logs <backend-pod> | grep "Remote"
# Shows: 10.244.0.1 (node IP) instead of 198.51.100.50 (client IP)
```

**Fix**: Set `externalTrafficPolicy: Local` to preserve source IP.

```bash
kubectl patch svc nginx-service -p '{"spec":{"externalTrafficPolicy":"Local"}}'
```

### Issue 4: MetalLB IP Conflict

**Symptom**: Two services assigned same IP

**Cause**: Missing or incorrect `allow-shared-ip` annotation

**Debug**:

```bash
# Check MetalLB controller logs
kubectl logs -n metallb-system -l component=controller | grep "IP.*conflict"

# Check services with same IP
kubectl get svc -A -o json | jq '.items[] | select(.status.loadBalancer.ingress[0].ip=="203.0.113.10") | .metadata.name'
```

**Fix**: Either use different IPs or add `allow-shared-ip` annotation for intentional sharing.

---

## Best Practices

### 1. Use externalTrafficPolicy: Local for Source IP

```yaml
# ✅ Good: Preserve source IP for logging, IP-based auth
spec:
  type: LoadBalancer
  externalTrafficPolicy: Local
  ports:
  - port: 80
    targetPort: 8080
```

### 2. Configure Health Checks (Cloud LB)

```yaml
# ✅ Good: Cloud LB uses /healthz when externalTrafficPolicy: Local
# Automatically configured by Kubernetes
```

### 3. Use Annotations for MetalLB Configuration

```yaml
# ✅ Good: Explicit IP pool and sharing configuration
metadata:
  annotations:
    metallb.universe.tf/address-pool: production
    metallb.universe.tf/allow-shared-ip: "web-service-ip"
```

### 4. Monitor External IP Allocation

```bash
# ✅ Good: Alert if external IP is pending > 5 minutes
kubectl get svc -A -o json | \
  jq -r '.items[] | select(.spec.type=="LoadBalancer" and (.status.loadBalancer.ingress | length) == 0) | .metadata.name'
```

### 5. Use BGP Mode for High Availability (MetalLB)

```yaml
# ✅ Good: BGP mode distributes traffic across multiple nodes
apiVersion: metallb.io/v1beta1
kind: BGPAdvertisement
metadata:
  name: production
spec:
  ipAddressPools:
  - production
```

---

## See Also

- [Service Creation Workflow](service-creation.md) - Load_Balancer programming
- [NodePort Traffic Flow](nodeport-flow.md) - NodePort traffic details
- [ClusterIP Traffic Flow](clusterip-flow.md) - Internal cluster traffic
- [EndpointSlice Synchronization](endpoint-sync.md) - Backend updates

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial LoadBalancer traffic flow (Phase 4, Week 18) |

<!-- code-validated: d1130b92a 2026-12-01 -->
