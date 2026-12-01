# NodePort Traffic Flow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document external-to-service traffic via NodePort

---

## Overview

NodePort services expose applications on a static port (30000-32767) on every node's IP address. External clients can access the service by connecting to `<NodeIP>:<NodePort>`, and OVN-Kubernetes Load_Balancers DNAT the traffic to backend pods.

**Key Concepts**:
- **NodePort**: Static port allocated from range 30000-32767
- **External Access**: Traffic from outside cluster to NodeIP:NodePort
- **Gateway Router**: Entry point for external traffic
- **Dual VIPs**: Service has both ClusterIP VIP and NodePort VIP(s)
- **SNAT**: Source NAT may be applied for external traffic

---

## Traffic Flow Scenario

**Topology**:
```
┌─────────────────────────────────────────────────────────────────┐
│ External Network                                                │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ External     │                                               │
│  │ Client       │                                               │
│  │              │                                               │
│  │ 203.0.113.50 │                                               │
│  └──────┬───────┘                                               │
│         │                                                       │
│         │ HTTP GET                                              │
│         │ 192.168.1.10:30080                                    │
└─────────┼───────────────────────────────────────────────────────┘
          │
          │
┌─────────┼───────────────────────────────────────────────────────┐
│ Node 1  │                                                       │
│         │                                                       │
│  ┌──────▼───────┐       ┌──────────────────┐                   │
│  │ eth0         │       │ Gateway Router   │                   │
│  │ 192.168.1.10 │──────►│ (GR_node1)       │                   │
│  └──────────────┘       │                  │                   │
│                         │ Load_Balancer:   │                   │
│                         │ 192.168.1.10:    │                   │
│                         │   30080 →        │                   │
│                         │ 10.128.0.10:8080 │                   │
│                         └────────┬─────────┘                   │
│                                  │                             │
│                         ┌────────▼─────────┐                   │
│                         │ Node Switch      │                   │
│                         │ (node1)          │                   │
│                         └────────┬─────────┘                   │
│                                  │                             │
│                         ┌────────▼─────────┐                   │
│                         │ Backend Pod      │                   │
│                         │ nginx-pod-1      │                   │
│                         │                  │                   │
│                         │ 10.128.0.10      │                   │
│                         └──────────────────┘                   │
└─────────────────────────────────────────────────────────────────┘

Service: nginx-service (NodePort)
  ClusterIP: 10.96.0.100:80
  NodePort: 30080
  TargetPort: 8080
  Backends: 10.128.0.10:8080, 10.128.0.11:8080, 10.128.1.10:8080
```

**Test Setup**:

```bash
# Create nginx deployment
kubectl create deployment nginx --image=nginx --replicas=3

# Expose as NodePort service
kubectl expose deployment nginx --name=nginx-service --type=NodePort \
  --port=80 --target-port=8080

# Get NodePort
kubectl get svc nginx-service
NAME            TYPE       CLUSTER-IP     EXTERNAL-IP   PORT(S)        AGE
nginx-service   NodePort   10.96.0.100    <none>        80:30080/TCP   1m

# Get node IP
kubectl get node node1 -o wide
NAME    STATUS   ROLES    AGE   VERSION   INTERNAL-IP     EXTERNAL-IP
node1   Ready    master   10d   v1.28.0   192.168.1.10    <none>

# Test from external client
curl http://192.168.1.10:30080
```

---

## Packet Flow - External to Backend on Same Node

### Scenario 1: External Client → NodePort → Backend (Same Node)

**External client sends request to NodeIP:NodePort**:

```bash
# From external client
curl http://192.168.1.10:30080
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | srcMAC | dstMAC | Comment |
|------|-------|------------|------------|---------|---------|---------|
| 1 | External network | 203.0.113.50:54321 | 192.168.1.10:30080 | <ext-mac> | <node-mac> | External client sends |
| 2 | Node eth0 (node1) | 203.0.113.50:54321 | 192.168.1.10:30080 | <ext-mac> | <node-mac> | Packet arrives at node |
| 3 | Gateway router (ingress) | 203.0.113.50:54321 | 192.168.1.10:30080 | <ext-mac> | <node-mac> | Enter GR_node1 |
| 4 | Gateway router (lr_in_lb) | 203.0.113.50:54321 | 192.168.1.10:30080 | <ext-mac> | <node-mac> | Match Load_Balancer |
| 5 | Gateway router (ct_lb) | 203.0.113.50:54321 | 192.168.1.10:30080 | <ext-mac> | <node-mac> | **DNAT** |
| 6 | Gateway router (post-DNAT) | 203.0.113.50:54321 | **10.128.0.10:8080** | <ext-mac> | 0a:58:0a:80:00:0a | Dest changed to backend |
| 7 | Join switch | 203.0.113.50:54321 | 10.128.0.10:8080 | <ext-mac> | 0a:58:0a:80:00:0a | GR → join → node switch |
| 8 | Node switch (routing) | 203.0.113.50:54321 | 10.128.0.10:8080 | <ext-mac> | 0a:58:0a:80:00:0a | Route to backend pod |
| 9 | OVS br-int | 203.0.113.50:54321 | 10.128.0.10:8080 | <ext-mac> | 0a:58:0a:80:00:0a | Output to backend veth |
| 10 | Backend pod netns | 203.0.113.50:54321 | 10.128.0.10:8080 | <ext-mac> | 0a:58:0a:80:00:0a | Backend receives |

**Return Traffic (Backend → External Client)**:

| Step | Where | srcIP:port | dstIP:port | srcMAC | dstMAC | Comment |
|------|-------|------------|------------|---------|---------|---------|
| 1 | Backend pod netns | 10.128.0.10:8080 | 203.0.113.50:54321 | 0a:58:0a:80:00:0a | <ext-mac> | Backend sends reply |
| 2 | OVS br-int | 10.128.0.10:8080 | 203.0.113.50:54321 | 0a:58:0a:80:00:0a | <ext-mac> | Packet enters switch |
| 3 | Node switch | 10.128.0.10:8080 | 203.0.113.50:54321 | 0a:58:0a:80:00:0a | <ext-mac> | Route to gateway |
| 4 | Join switch | 10.128.0.10:8080 | 203.0.113.50:54321 | 0a:58:0a:80:00:0a | <ext-mac> | Node switch → GR |
| 5 | Gateway router (conntrack) | 10.128.0.10:8080 | 203.0.113.50:54321 | 0a:58:0a:80:00:0a | <ext-mac> | Match existing conn |
| 6 | Gateway router (un-DNAT) | **192.168.1.10:30080** | 203.0.113.50:54321 | <node-mac> | <ext-mac> | **Source restored** |
| 7 | Node eth0 (node1) | 192.168.1.10:30080 | 203.0.113.50:54321 | <node-mac> | <ext-mac> | Exit to external |
| 8 | External network | 192.168.1.10:30080 | 203.0.113.50:54321 | <node-mac> | <ext-mac> | Client receives reply |

**Key Observations**:
- **DNAT happens at Gateway Router**: Load_Balancer attached to GR_node1 performs DNAT
- **Un-DNAT on return**: Source IP changed from backend (10.128.0.10:8080) to NodeIP:NodePort (192.168.1.10:30080)
- **External client sees NodeIP**: Reply appears to come from 192.168.1.10:30080
- **No SNAT needed**: Backend pod can respond directly to external IP

---

## Packet Flow - External to Backend on Different Node

### Scenario 2: External Client → Node1:NodePort → Backend on Node2

**External client connects to node1, traffic goes to backend on node2**:

```bash
# From external client
curl http://192.168.1.10:30080

# Traffic is DNAT'd to backend on node2 (10.128.1.10:8080)
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | External network | 203.0.113.50:54321 | 192.168.1.10:30080 | Client sends to node1 |
| 2 | Node1 eth0 | 203.0.113.50:54321 | 192.168.1.10:30080 | Packet arrives |
| 3 | GR_node1 (ingress) | 203.0.113.50:54321 | 192.168.1.10:30080 | Enter gateway router |
| 4 | GR_node1 (ct_lb) | 203.0.113.50:54321 | 192.168.1.10:30080 | **DNAT to node2 backend** |
| 5 | GR_node1 (post-DNAT) | 203.0.113.50:54321 | **10.128.1.10:8080** | Backend on node2 selected |
| 6 | Cluster router (node1) | 203.0.113.50:54321 | 10.128.1.10:8080 | Route to node2 subnet |
| 7 | Transit switch | 203.0.113.50:54321 | 10.128.1.10:8080 | Cross-zone tunnel (Geneve) |
| 8 | Cluster router (node2) | 203.0.113.50:54321 | 10.128.1.10:8080 | Receive from transit |
| 9 | Node switch (node2) | 203.0.113.50:54321 | 10.128.1.10:8080 | Route to backend pod |
| 10 | Backend pod (node2) | 203.0.113.50:54321 | 10.128.1.10:8080 | Backend receives request |

**Return Traffic (Backend on Node2 → External Client)**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Backend pod (node2) | 10.128.1.10:8080 | 203.0.113.50:54321 | Backend sends reply |
| 2 | Node switch (node2) | 10.128.1.10:8080 | 203.0.113.50:54321 | Route to transit |
| 3 | Cluster router (node2) | 10.128.1.10:8080 | 203.0.113.50:54321 | Forward to transit |
| 4 | Transit switch | 10.128.1.10:8080 | 203.0.113.50:54321 | Cross-zone tunnel |
| 5 | Cluster router (node1) | 10.128.1.10:8080 | 203.0.113.50:54321 | Receive from transit |
| 6 | GR_node1 (conntrack) | 10.128.1.10:8080 | 203.0.113.50:54321 | Match existing connection |
| 7 | GR_node1 (un-DNAT) | **192.168.1.10:30080** | 203.0.113.50:54321 | **Source restored to NodeIP** |
| 8 | Node1 eth0 | 192.168.1.10:30080 | 203.0.113.50:54321 | Exit to external |
| 9 | External network | 192.168.1.10:30080 | 203.0.113.50:54321 | Client receives reply |

**Key Observations**:
- **DNAT on ingress node (node1)**: Gateway router selects backend before routing
- **Return traffic via same node**: Connection tracking on node1 ensures reply comes back through node1
- **Un-DNAT on node1**: Source IP restored from backend IP to node1 IP
- **Transit switch for cross-node**: Geneve tunnel between node1 and node2
- **Asymmetric routing avoided**: Reply follows reverse path through node1

---

## Scenario 3: Traffic to Different Node's NodePort

**External client connects to node2:30080, but service Load_Balancer is per-zone**:

```bash
# From external client
curl http://192.168.1.11:30080

# Traffic enters node2, DNAT happens on node2
```

**Key Difference**:
- Each node has its own Load_Balancer instance with `NodeIP:NodePort` VIP
- DNAT happens at the ingress node's gateway router
- Traffic may be load balanced to backend on any node

**NBDB Load_Balancer on Node 2**:

```bash
# Node2's Load_Balancer
ovn-nbctl list load_balancer | grep -A10 "Service_default/nginx-service.*node2"

name                : "Service_default/nginx-service_TCP_node_router+switch_node2"
vips                : {
    "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080",
    "192.168.1.11:30080"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
    # Node2's IP with NodePort
}
```

**Multiple Entry Points**:
```
External Client
  │
  ├──► 192.168.1.10:30080 (Node1) ──► Load_Balancer on node1 ──► Backends
  │
  ├──► 192.168.1.11:30080 (Node2) ──► Load_Balancer on node2 ──► Backends
  │
  └──► 192.168.1.12:30080 (Node3) ──► Load_Balancer on node3 ──► Backends
```

---

## OVN Database State

### NBDB Load_Balancer with NodePort VIPs

```bash
# Show Load_Balancer for nginx-service on node1
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list load_balancer | grep -A25 nginx-service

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
    "192.168.1.10:30080"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
    # NodePort VIP added
}
```

**VIPs Breakdown**:
- **ClusterIP VIP**: `10.96.0.100:80` (for internal cluster traffic)
- **NodePort VIP**: `192.168.1.10:30080` (for external traffic to this node)
- **Same backends**: Both VIPs point to same backend set

### NBDB Gateway Router Attachment

```bash
# Show Load_Balancer attached to gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-lb-list GR_node1

UUID                                    LB                                                              PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        192.168.1.10:30080      10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080
```

**Why Gateway Router?**
- External traffic enters via gateway router
- NodePort VIP must be programmed on gateway router
- ClusterIP VIP also on gateway router for host-to-service traffic

---

## SBDB Logical Flows

### Ingress Load Balancer Flow (Gateway Router)

```bash
# Show logical flows for NodePort on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list GR_node1 | grep "192.168.1.10.*30080"

table=6(lr_in_lb), priority=110, match=(ct.new && ip4.dst == 192.168.1.10 && tcp.dst == 30080),
    action=(ct_lb(backends=10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080);)
```

**Flow Breakdown**:
- **table=6**: `lr_in_lb` (Logical Router Ingress Load Balancer)
- **priority=110**: High priority for NodePort VIP
- **match**:
  - `ct.new`: New connection
  - `ip4.dst == 192.168.1.10`: Destination is node IP
  - `tcp.dst == 30080`: Destination port is NodePort
- **action**:
  - `ct_lb(backends=...)`: Connection tracking load balance with DNAT

### Egress Load Balancer Flow (Return Traffic)

```bash
# Show egress flow for established connections
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list GR_node1 | grep "lr_out_lb"

table=2(lr_out_lb), priority=100, match=(ct.est && ip4 && tcp),
    action=(next;)
```

**Un-DNAT**: Handled automatically by conntrack on egress.

---

## OpenFlow Rules in OVS

### NodePort OpenFlow Table

```bash
# Show OpenFlow flows for NodePort VIP
ovs-ofctl dump-flows br-int table=6 | grep "nw_dst=192.168.1.10.*tp_dst=30080"

table=6, priority=110, ct_state=+new+trk, tcp, nw_dst=192.168.1.10, tp_dst=30080
    actions=ct(commit,table=7,nat(dst=10.128.0.10:8080))
    # Or randomly: 10.128.0.11:8080 or 10.128.1.10:8080
```

**Connection Tracking**:

```bash
# Show conntrack entry for NodePort connection
ovs-appctl dpctl/dump-conntrack | grep "192.168.1.10.*30080"

tcp,orig=(src=203.0.113.50,dst=192.168.1.10,sport=54321,dport=30080),
    reply=(src=10.128.0.10,dst=203.0.113.50,sport=8080,dport=54321),
    protoinfo=(state=ESTABLISHED)
```

**Conntrack Mapping**:
- **orig**: External client → NodeIP:NodePort
- **reply**: Backend → External client (before un-DNAT)
- **NAT**: NodePort (192.168.1.10:30080) ↔ Backend (10.128.0.10:8080)

---

## ExternalTrafficPolicy Modes

### externalTrafficPolicy: Cluster (Default)

**Default behavior**: Traffic can be load balanced to backends on any node.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: NodePort
  externalTrafficPolicy: Cluster  # Default
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080
  selector:
    app: nginx
```

**Behavior**:
- External traffic to any node can reach any backend
- Source IP is SNATted to node IP (backend sees node IP as source)
- Load balanced across all backends cluster-wide

**Example**:
```
External Client (203.0.113.50) → Node1:30080 → DNAT → Backend on Node2
Backend sees source: 10.244.0.1 (node1 internal IP, SNATted)
```

**SNAT Flow**:

| Step | srcIP | dstIP | Comment |
|------|-------|-------|---------|
| Before SNAT | 203.0.113.50 | 10.128.1.10:8080 | After DNAT, before SNAT |
| After SNAT | **10.244.0.1** | 10.128.1.10:8080 | **Source changed to node IP** |

**Why SNAT?**
- Ensures return traffic goes back through the same node (node1) for un-DNAT
- Without SNAT, backend on node2 would reply directly to external client, bypassing un-DNAT

### externalTrafficPolicy: Local

**Local-only routing**: Traffic only goes to backends on the same node.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: NodePort
  externalTrafficPolicy: Local  # Local-only
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080
  selector:
    app: nginx
```

**Behavior**:
- External traffic to node1:30080 only goes to backends on node1
- Source IP is preserved (no SNAT)
- If no local backend, connection fails (503 error)

**NBDB Load_Balancer with Local Policy**:

```bash
# Load_Balancer only includes local backends
ovn-nbctl list load_balancer | grep -A10 nginx-service

vips: {
    "192.168.1.10:30080"="10.128.0.10:8080,10.128.0.11:8080"
    # Only backends on node1 (10.128.0.x)
    # No cross-node backends (10.128.1.x)
}
```

**Packet Flow (Local Policy)**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | External network | 203.0.113.50:54321 | 192.168.1.10:30080 | Client sends |
| 2 | GR_node1 | 203.0.113.50:54321 | 192.168.1.10:30080 | DNAT to **local backend only** |
| 3 | GR_node1 (post-DNAT) | **203.0.113.50:54321** | 10.128.0.10:8080 | **Source IP preserved** |
| 4 | Backend pod (node1) | 203.0.113.50:54321 | 10.128.0.10:8080 | Backend sees real client IP |

**Advantages of Local Policy**:
- Source IP preservation (for access logs, IP-based auth)
- Lower latency (no cross-node hops)
- Reduced network bandwidth

**Disadvantages**:
- Uneven load distribution (depends on external load balancer)
- Service unavailable if node has no local backends

---

## Health Check Endpoint

**With externalTrafficPolicy: Local** on a LoadBalancer service, Kubernetes allocates `spec.healthCheckNodePort` and a health check endpoint is served on that port on each node.

**Health Check Endpoint**:
```bash
# Health check on node with local backends
curl http://192.168.1.10:<healthCheckNodePort>/healthz
# Returns: 200 OK (service has local endpoints)

# Health check on node WITHOUT local backends
curl http://192.168.1.11:<healthCheckNodePort>/healthz
# Returns: 503 Service Unavailable (no local endpoints)
```

**Purpose**:
- External load balancers (cloud LB, MetalLB) query this endpoint
- Only route traffic to nodes with healthy local backends
- Prevents traffic blackhole (node without backends)

**Implementation**:
The HTTP server itself is the service health check server in `go-controller/pkg/kube/healthcheck/` (derived from kube-proxy's), run by ovnkube-node. OVN-Kubernetes only feeds it the set of services with a `healthCheckNodePort` and the number of local ready endpoints per service:

```go
// go-controller/pkg/node/healthcheck_service.go
func (l *loadBalancerHealthChecker) AddService(svc *corev1.Service) error {
    if svc.Spec.HealthCheckNodePort != 0 {
        l.Lock()
        defer l.Unlock()
        name := ktypes.NamespacedName{Namespace: svc.Namespace, Name: svc.Name}
        l.services[name] = uint16(svc.Spec.HealthCheckNodePort)
        if err := l.server.SyncServices(l.services); err != nil {
            return fmt.Errorf("unable to sync service %v; err: %v", name, err)
        }
        // ...
        epSlices, err := l.watchFactory.GetServiceEndpointSlices(svc.Namespace, svc.Name, types.DefaultNetworkName)
        // ...
        namespacedName := ktypes.NamespacedName{Namespace: svc.Namespace, Name: svc.Name}
        l.endpoints[namespacedName] = l.CountLocalReadyEndpointAddresses(epSlices)
        if err = l.server.SyncEndpoints(l.endpoints); err != nil {
            return fmt.Errorf("unable to sync endpoint slice %v; err: %v", name, err)
        }
    }
    return nil
}
```

EndpointSlice changes update the count through `SyncEndPointSlices`. The server answers 200 when the count is greater than zero and 503 otherwise.

---

## Port Allocation and Management

### NodePort Range

**Default range**: 30000-32767 (configurable in kube-apiserver)

```bash
# Check NodePort range
kubectl cluster-info dump | grep service-node-port-range
--service-node-port-range=30000-32767
```

### Automatic Allocation

```bash
# Service without explicit NodePort (auto-allocated)
kubectl expose deployment nginx --type=NodePort --port=80

# Kubernetes allocates available port in range
kubectl get svc nginx
NAME    TYPE       CLUSTER-IP      EXTERNAL-IP   PORT(S)        AGE
nginx   NodePort   10.96.100.200   <none>        80:32154/TCP   5s
#                                                    ^^^^^ Auto-allocated
```

### Explicit NodePort

```yaml
# Service with explicit NodePort
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: NodePort
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080  # Explicitly request 30080
```

**Conflict Handling**:
```bash
# If port already in use
kubectl apply -f service.yaml
Error: Service "nginx-service" is invalid: spec.ports[0].nodePort: Invalid value: 30080: provided port is already allocated
```

---

## Multi-Node Deployment Example

**3-node cluster with NodePort service**:

```
Node 1: 192.168.1.10        Node 2: 192.168.1.11        Node 3: 192.168.1.12
  - nginx-pod-1 (backend)     - nginx-pod-3 (backend)     - (no backends)
  - nginx-pod-2 (backend)

External LB (e.g., cloud LB):
  - Backend pool: [192.168.1.10:30080, 192.168.1.11:30080, 192.168.1.12:30080]
  - Health checks: [192.168.1.10/healthz, 192.168.1.11/healthz, 192.168.1.12/healthz]

With externalTrafficPolicy: Local:
  - Node1: Healthy (2 local backends) → receives traffic
  - Node2: Healthy (1 local backend) → receives traffic
  - Node3: Unhealthy (0 local backends) → removed from pool
```

---

## Traffic Capture Examples

### Capture at Node Interface (eth0)

```bash
# Capture external traffic on node1 eth0
tcpdump -i eth0 -nn port 30080

# Sample output:
# 12:00:00.100 IP 203.0.113.50.54321 > 192.168.1.10.30080: Flags [S], seq 1000
# 12:00:00.105 IP 192.168.1.10.30080 > 203.0.113.50.54321: Flags [S.], seq 2000, ack 1001
# 12:00:00.106 IP 203.0.113.50.54321 > 192.168.1.10.30080: Flags [.], ack 2001
```

**External client sees NodeIP:NodePort**.

### Capture at Backend Pod

```bash
# Capture at backend pod
POD_PID=$(crictl inspect $(crictl ps --name nginx-pod-1 -q) | jq -r '.info.pid')
nsenter -t $POD_PID -n tcpdump -i eth0 -nn port 8080

# With externalTrafficPolicy: Cluster (SNAT applied):
# 12:00:00.103 IP 10.244.0.1.12345 > 10.128.0.10.8080: Flags [S], seq 1000
#                  ^^^^^^^^^^^ Node IP (SNATted), not external client IP

# With externalTrafficPolicy: Local (no SNAT):
# 12:00:00.103 IP 203.0.113.50.54321 > 10.128.0.10.8080: Flags [S], seq 1000
#                  ^^^^^^^^^^^^^ Real external client IP preserved
```

---

## Verification Commands

### Check NodePort Service

```bash
# Get service with NodePort
kubectl get svc nginx-service
NAME            TYPE       CLUSTER-IP     EXTERNAL-IP   PORT(S)        AGE
nginx-service   NodePort   10.96.0.100    <none>        80:30080/TCP   5m

# Show full service details
kubectl describe svc nginx-service | grep NodePort
Type:                     NodePort
NodePort:                 <unset>  30080/TCP
```

### Check Load_Balancer VIPs

```bash
# Check if NodePort VIP is programmed
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find load_balancer name~nginx-service

# Look for VIP: "192.168.1.10:30080"
```

### Test NodePort Access

```bash
# From external client or different network
curl http://<node-ip>:30080

# From within cluster (any pod)
kubectl run test --rm -it --image=curlimages/curl -- \
  curl http://192.168.1.10:30080
```

### Check externalTrafficPolicy

```bash
# Get external traffic policy
kubectl get svc nginx-service -o jsonpath='{.spec.externalTrafficPolicy}'

# If empty, default is "Cluster"
# If "Local", only local backends receive traffic
```

### Check Health Check Endpoint (Local Policy)

```bash
# Query health check endpoint
curl -v http://<node-ip>:<healthCheckNodePort>/healthz

# 200 OK = node has local backends
# 503 Service Unavailable = no local backends
```

---

## Common Issues

### Issue 1: NodePort Not Accessible

**Symptom**: `curl: (7) Failed to connect to 192.168.1.10:30080`

**Possible Causes**:
1. Firewall blocking NodePort range (30000-32767)
2. Load_Balancer not programmed on gateway router
3. No backends available
4. Node IP not reachable from external network

**Debug**:

```bash
# Check if port is open (from node)
ss -tlnp | grep 30080

# Check Load_Balancer on gateway router
ovn-nbctl lr-lb-list GR_node1 | grep nginx-service

# Check endpoints
kubectl get endpoints nginx-service

# Test from node itself
curl localhost:30080
```

**Fix**: Configure firewall, verify Load_Balancer, ensure backends ready.

### Issue 2: Traffic Only to One Backend (Local Policy)

**Symptom**: Only backends on one node receive traffic

**Cause**: externalTrafficPolicy: Local - traffic only goes to local backends

**Debug**:

```bash
# Check external traffic policy
kubectl get svc nginx-service -o yaml | grep externalTrafficPolicy

# Check which nodes have backends
kubectl get pods -l app=nginx -o wide

# Check health check endpoints
for ip in 192.168.1.10 192.168.1.11 192.168.1.12; do
  echo "$ip: $(curl -s -o /dev/null -w '%{http_code}' http://$ip:<healthCheckNodePort>/healthz)"
done
```

**Fix**: Either change policy to `Cluster` or ensure external LB uses health checks.

### Issue 3: Source IP Lost (SNAT Applied)

**Symptom**: Backend logs show node IP instead of client IP

**Cause**: externalTrafficPolicy: Cluster (default) applies SNAT

**Debug**:

```bash
# Check external traffic policy
kubectl get svc nginx-service -o jsonpath='{.spec.externalTrafficPolicy}'

# Check backend logs
kubectl logs <backend-pod> | grep "Remote Address"
# Shows: 10.244.0.1 (node IP) instead of 203.0.113.50 (client IP)
```

**Fix**: Change to `externalTrafficPolicy: Local` to preserve source IP.

```bash
kubectl patch svc nginx-service -p '{"spec":{"externalTrafficPolicy":"Local"}}'
```

### Issue 4: Uneven Load Distribution (Local Policy)

**Symptom**: Some nodes receive all traffic, others none

**Cause**: External LB not health-check aware, or backends unevenly distributed

**Debug**:

```bash
# Check pod distribution
kubectl get pods -l app=nginx -o wide

# Check health check endpoints
curl http://192.168.1.10:<healthCheckNodePort>/healthz
curl http://192.168.1.11:<healthCheckNodePort>/healthz
```

**Fix**:
- Ensure external LB uses health checks
- Use pod anti-affinity to distribute pods evenly
- Consider switching to `externalTrafficPolicy: Cluster`

---

## Best Practices

### 1. Use externalTrafficPolicy: Local for Source IP Preservation

```yaml
# ✅ Good: Preserve source IP for access logs, IP-based auth
spec:
  type: NodePort
  externalTrafficPolicy: Local
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080
```

### 2. Configure External Load Balancer with Health Checks

```yaml
# ✅ Good: External LB uses health checks
# Cloud provider LB automatically queries /healthz when externalTrafficPolicy: Local
```

### 3. Use Pod Anti-Affinity for Even Distribution

```yaml
# ✅ Good: Distribute pods across nodes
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

### 4. Configure Firewall for NodePort Range

```bash
# ✅ Good: Allow NodePort range in firewall
firewall-cmd --permanent --add-port=30000-32767/tcp
firewall-cmd --reload
```

### 5. Monitor NodePort Traffic

```bash
# ✅ Good: Monitor NodePort connections
ovs-appctl dpctl/dump-conntrack | grep -c "dst=192.168.1.10.*dport=30080"

# Alert on high connection count
```

---

## See Also

- [Service Creation Workflow](service-creation.md) - Load_Balancer programming
- [ClusterIP Traffic Flow](clusterip-flow.md) - Pod-to-service traffic
- [LoadBalancer Traffic Flow](loadbalancer-flow.md) - External IP traffic
- [EndpointSlice Synchronization](endpoint-sync.md) - Backend updates

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial NodePort traffic flow (Phase 4, Week 18) |

<!-- code-validated: d1130b92a 2026-12-01 -->
