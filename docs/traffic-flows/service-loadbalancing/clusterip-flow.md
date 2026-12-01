# ClusterIP Traffic Flow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document pod-to-service traffic flow with Load_Balancer DNAT

---

## Overview

ClusterIP is the default Kubernetes Service type, providing a stable virtual IP (VIP) for accessing a set of backend pods. In OVN-Kubernetes, ClusterIP traffic is handled by OVN Load_Balancers which perform DNAT (Destination Network Address Translation) to backend pod IPs.

**Key Concepts**:
- **ClusterIP**: Virtual IP allocated from service CIDR (e.g., 10.96.0.0/12)
- **VIP**: ClusterIP:ServicePort combination (e.g., 10.96.0.100:80)
- **DNAT**: Destination NAT from VIP to backend PodIP:TargetPort
- **Connection Tracking**: OVS conntrack maintains connection state for return traffic
- **Load Balancing**: Round-robin selection across healthy backends

---

## Traffic Flow Scenario

**Topology**:
```
┌─────────────────────────────────────────────────────────────────┐
│ Node 1                                                          │
│                                                                 │
│  ┌──────────────┐                    ┌──────────────┐          │
│  │ Client Pod   │                    │ Backend Pod  │          │
│  │ nginx-client │                    │ nginx-pod-1  │          │
│  │              │                    │              │          │
│  │ 10.128.0.12  │                    │ 10.128.0.10  │          │
│  └──────┬───────┘                    └───────▲──────┘          │
│         │                                    │                 │
│         │                                    │                 │
│         │           Node Switch (node1)      │                 │
│         │     ┌──────────────────────────┐   │                 │
│         └────►│ Load_Balancer DNAT       │───┘                 │
│               │ 10.96.0.100:80 →         │                     │
│               │ 10.128.0.10:8080         │                     │
│               └──────────────────────────┘                     │
└─────────────────────────────────────────────────────────────────┘

Service: nginx-service
  ClusterIP: 10.96.0.100
  Port: 80 → TargetPort: 8080
  Backends: 10.128.0.10:8080, 10.128.0.11:8080, 10.128.1.10:8080
```

**Test Setup**:

```bash
# Create nginx deployment with 3 replicas
kubectl create deployment nginx --image=nginx --replicas=3

# Expose as ClusterIP service
kubectl expose deployment nginx --name=nginx-service --port=80 --target-port=8080

# Get service details
kubectl get svc nginx-service
NAME            TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
nginx-service   ClusterIP   10.96.0.100    <none>        80/TCP    1m

# Get endpoints
kubectl get endpoints nginx-service
NAME            ENDPOINTS                                           AGE
nginx-service   10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080  1m

# Create client pod
kubectl run nginx-client --image=curlimages/curl --command -- sleep 3600
```

---

## Packet Flow - Same Node (Client and Backend on Node 1)

### Scenario 1: Pod-to-Service (ClusterIP)

**Client pod sends request to service VIP**:

```bash
# From client pod
kubectl exec nginx-client -- curl http://10.96.0.100:80
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | srcMAC | dstMAC | Comment |
|------|-------|------------|------------|---------|---------|---------|
| 1 | Client pod netns | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Pod sends to default gateway |
| 2 | veth pair (host side) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Packet enters OVS br-int |
| 3 | OVS br-int (ingress) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Port security check passes |
| 4 | Node switch (ls_in_lb) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Match Load_Balancer VIP |
| 5 | Node switch (ct_lb) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | **Connection tracking + DNAT** |
| 6 | Node switch (post-DNAT) | 10.128.0.12:12345 | **10.128.0.10:8080** | 0a:58:0a:80:00:0c | **0a:58:0a:80:00:0a** | Destination changed to backend |
| 7 | Node switch (routing) | 10.128.0.12:12345 | 10.128.0.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:0a | Route to backend on same switch |
| 8 | OVS br-int (egress) | 10.128.0.12:12345 | 10.128.0.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:0a | Output to backend veth |
| 9 | Backend pod netns | 10.128.0.12:12345 | 10.128.0.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:0a | Backend receives request |

**Return Traffic (Backend → Client)**:

| Step | Where | srcIP:port | dstIP:port | srcMAC | dstMAC | Comment |
|------|-------|------------|------------|---------|---------|---------|
| 1 | Backend pod netns | 10.128.0.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:00:0a | 0a:58:0a:80:00:0c | Backend sends reply |
| 2 | veth pair (host side) | 10.128.0.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:00:0a | 0a:58:0a:80:00:0c | Packet enters OVS br-int |
| 3 | OVS br-int (ingress) | 10.128.0.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:00:0a | 0a:58:0a:80:00:0c | Port security check passes |
| 4 | Node switch (conntrack) | 10.128.0.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:00:0a | 0a:58:0a:80:00:0c | Match existing connection |
| 5 | Node switch (un-DNAT) | **10.96.0.100:80** | 10.128.0.12:12345 | **0a:58:0a:60:00:64** | 0a:58:0a:80:00:0c | **Source restored to VIP** |
| 6 | Node switch (routing) | 10.96.0.100:80 | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | Route to client on same switch |
| 7 | OVS br-int (egress) | 10.96.0.100:80 | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | Output to client veth |
| 8 | Client pod netns | 10.96.0.100:80 | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | Client receives reply |

**Key Observations**:
- **DNAT happens in step 5-6**: VIP (10.96.0.100:80) → Backend (10.128.0.10:8080)
- **Connection tracking** maintains state for return traffic
- **Un-DNAT in return path**: Backend IP is replaced with VIP so client sees reply from 10.96.0.100:80
- **MAC address changes**: dstMAC updated from gateway MAC to backend MAC after DNAT
- **All traffic stays on node switch**: No routing needed for same-node communication

---

## Packet Flow - Cross-Node (Client on Node 1, Backend on Node 2)

### Scenario 2: Pod-to-Service Across Nodes

**Client pod on node1 → Backend pod on node2**:

```bash
# Client on node1
kubectl exec nginx-client -- curl http://10.96.0.100:80

# Traffic goes to backend on node2 (10.128.1.10:8080)
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | srcMAC | dstMAC | Comment |
|------|-------|------------|------------|---------|---------|---------|
| 1 | Client pod (node1) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Pod sends to gateway |
| 2 | OVS br-int (node1) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Packet enters switch |
| 3 | Node switch (node1) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | Load_Balancer match |
| 4 | Node switch (ct_lb) | 10.128.0.12:12345 | 10.96.0.100:80 | 0a:58:0a:80:00:0c | 0a:58:0a:80:00:01 | **DNAT to node2 backend** |
| 5 | Node switch (post-DNAT) | 10.128.0.12:12345 | **10.128.1.10:8080** | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Backend on node2 |
| 6 | Cluster router (node1) | 10.128.0.12:12345 | 10.128.1.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Route to node2 subnet |
| 7 | Transit switch | 10.128.0.12:12345 | 10.128.1.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Cross-zone tunnel |
| 8 | Cluster router (node2) | 10.128.0.12:12345 | 10.128.1.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Receive from transit |
| 9 | Node switch (node2) | 10.128.0.12:12345 | 10.128.1.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Route to backend pod |
| 10 | OVS br-int (node2) | 10.128.0.12:12345 | 10.128.1.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Output to backend veth |
| 11 | Backend pod (node2) | 10.128.0.12:12345 | 10.128.1.10:8080 | 0a:58:0a:80:00:0c | 0a:58:0a:80:01:0a | Backend receives request |

**Return Traffic (Backend on Node 2 → Client on Node 1)**:

| Step | Where | srcIP:port | dstIP:port | srcMAC | dstMAC | Comment |
|------|-------|------------|------------|---------|---------|---------|
| 1 | Backend pod (node2) | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Backend sends reply |
| 2 | OVS br-int (node2) | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Packet enters switch |
| 3 | Node switch (node2) | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Route to node1 subnet |
| 4 | Cluster router (node2) | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Forward to transit |
| 5 | Transit switch | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Cross-zone tunnel |
| 6 | Cluster router (node1) | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Receive from transit |
| 7 | Node switch (node1) | 10.128.1.10:8080 | 10.128.0.12:12345 | 0a:58:0a:80:01:0a | 0a:58:0a:80:00:0c | Conntrack match |
| 8 | Node switch (un-DNAT) | **10.96.0.100:80** | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | **Source restored to VIP** |
| 9 | Node switch (routing) | 10.96.0.100:80 | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | Route to client pod |
| 10 | OVS br-int (node1) | 10.96.0.100:80 | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | Output to client veth |
| 11 | Client pod (node1) | 10.96.0.100:80 | 10.128.0.12:12345 | 0a:58:0a:60:00:64 | 0a:58:0a:80:00:0c | Client receives reply |

**Key Observations**:
- **DNAT happens on source node (node1)**: Load_Balancer on node1 performs DNAT before routing
- **Transit switch** used for cross-zone communication (Interconnect Mode)
- **Geneve tunnel** encapsulates packets between nodes
- **Un-DNAT on return** happens on original node (node1) where connection was tracked
- **Connection state maintained** on source node for entire connection lifecycle

---

## OVN Database State

### NBDB Load_Balancer Configuration

```bash
# Show Load_Balancer for nginx-service
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl list load_balancer | grep -A20 nginx-service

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
selection_fields    : []  # Round-robin load balancing
vips                : {
    "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
}
```

**VIPs Explanation**:
- **Key**: `10.96.0.100:80` (ClusterIP:ServicePort)
- **Value**: `10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080` (Backends)
- **selection_fields**: Empty = round-robin algorithm
- **options.reject**: True = reject connections if no backends available

### NBDB Load_Balancer Attachment

```bash
# Show Load_Balancer attached to node switch
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl ls-lb-list node1

UUID                                    LB                                                              PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080

# Show Load_Balancer attached to gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-lb-list GR_node1

UUID                                    LB                                                              PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080
```

**Why Attached to Both?**
- **Node switch**: For pod-to-service traffic (pods on this node accessing service)
- **Gateway router**: For external-to-service traffic (NodePort, LoadBalancer types)

---

## SBDB Logical Flows

### Ingress Load Balancer Flow

```bash
# Show logical flows for Load_Balancer on node1
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep -A2 "10.96.0.100.*80"

table=11(ls_in_lb), priority=110, match=(ct.new && ip4.dst == 10.96.0.100 && tcp.dst == 80),
    action=(ct_lb(backends=10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080);)
```

**Flow Breakdown**:
- **table=11**: `ls_in_lb` (Logical Switch Ingress Load Balancer)
- **priority=110**: High priority for service VIP matches
- **match**:
  - `ct.new`: New connection (not established)
  - `ip4.dst == 10.96.0.100`: Destination is ClusterIP
  - `tcp.dst == 80`: Destination port is service port
- **action**:
  - `ct_lb(backends=...)`: Connection tracking load balance
  - Selects one backend (round-robin) and performs DNAT

### Egress Load Balancer Flow (Return Traffic)

```bash
# Show egress flow for established connections
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep "ls_out_lb"

table=4(ls_out_lb), priority=100, match=(ct.est && ip4 && tcp),
    action=(next;)
```

**Flow Breakdown**:
- **table=4**: `ls_out_lb` (Logical Switch Egress Load Balancer)
- **match**:
  - `ct.est`: Established connection (has conntrack entry)
  - `ip4 && tcp`: IPv4 TCP traffic
- **action**:
  - `next;`: Continue to next table (un-DNAT handled by conntrack automatically)

---

## OpenFlow Rules in OVS

### Load Balancer OpenFlow Table

```bash
# Show OpenFlow flows for service VIP
ovs-ofctl dump-flows br-int table=11 | grep "nw_dst=10.96.0.100"

table=11, priority=110, ct_state=+new+trk, tcp, nw_dst=10.96.0.100, tp_dst=80
    actions=ct(commit,table=12,nat(dst=10.128.0.10:8080))
    # Or randomly select 10.128.0.11:8080 or 10.128.1.10:8080
```

**OpenFlow Actions**:
- **ct(commit,...)**: Commit connection to conntrack
- **table=12**: Continue to table 12 after conntrack
- **nat(dst=10.128.0.10:8080)**: Perform DNAT to selected backend

**Connection Tracking Entry**:

```bash
# Show conntrack entry for this connection
ovs-appctl dpctl/dump-conntrack | grep "10.128.0.12"

tcp,orig=(src=10.128.0.12,dst=10.96.0.100,sport=12345,dport=80),
    reply=(src=10.128.0.10,dst=10.128.0.12,sport=8080,dport=12345),
    protoinfo=(state=ESTABLISHED)
```

**Conntrack Fields**:
- **orig**: Original direction (client → VIP)
- **reply**: Reply direction (backend → client)
- **NAT mapping**: VIP (10.96.0.100:80) ↔ Backend (10.128.0.10:8080)

---

## Load Balancing Algorithm

### Round-Robin (Default)

OVN uses round-robin selection when `selection_fields` is empty.

**Example with 3 backends**:

```
Connection 1: Client → 10.96.0.100:80 → DNAT → 10.128.0.10:8080 (Backend 1)
Connection 2: Client → 10.96.0.100:80 → DNAT → 10.128.0.11:8080 (Backend 2)
Connection 3: Client → 10.96.0.100:80 → DNAT → 10.128.1.10:8080 (Backend 3)
Connection 4: Client → 10.96.0.100:80 → DNAT → 10.128.0.10:8080 (Backend 1)
...
```

**Each new connection** (different source port) gets next backend in rotation.

### Session Affinity (Source IP Hash)

**Service with sessionAffinity: ClientIP**:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
spec:
  type: ClusterIP
  sessionAffinity: ClientIP  # Enable session affinity
  sessionAffinityConfig:
    clientIP:
      timeoutSeconds: 10800  # 3 hours
  ports:
  - port: 80
    targetPort: 8080
  selector:
    app: nginx
```

**NBDB Load_Balancer with Session Affinity**:

```bash
ovn-nbctl list load_balancer | grep -A20 nginx-service

selection_fields    : [ip_src]  # Hash based on source IP
```

**Behavior**:
- All connections from same client IP go to same backend
- Based on hash of source IP
- Persists for duration of connection or timeout

**Example**:

```
Client 10.128.0.12: All connections → 10.128.0.10:8080 (Backend 1)
Client 10.128.0.13: All connections → 10.128.0.11:8080 (Backend 2)
Client 10.128.0.14: All connections → 10.128.1.10:8080 (Backend 3)
```

---

## Traffic Capture Examples

### Capture at Client Pod

```bash
# Get client pod PID
POD_PID=$(crictl inspect $(crictl ps --name nginx-client -q) | jq -r '.info.pid')

# Enter pod netns and capture
nsenter -t $POD_PID -n tcpdump -i eth0 -nn port 80

# Sample output:
# 12:00:00.100 IP 10.128.0.12.12345 > 10.96.0.100.80: Flags [S], seq 1000, win 64240
# 12:00:00.105 IP 10.96.0.100.80 > 10.128.0.12.12345: Flags [S.], seq 2000, ack 1001, win 65160
# 12:00:00.106 IP 10.128.0.12.12345 > 10.96.0.100.80: Flags [.], ack 2001, win 64240
# 12:00:00.107 IP 10.128.0.12.12345 > 10.96.0.100.80: Flags [P.], seq 1001:1078, ack 2001
# 12:00:00.112 IP 10.96.0.100.80 > 10.128.0.12.12345: Flags [.], ack 1078, win 65160
```

**Client sees traffic to/from VIP (10.96.0.100)** - DNAT is transparent.

### Capture at Backend Pod

```bash
# Get backend pod PID
POD_PID=$(crictl inspect $(crictl ps --name nginx-pod-1 -q) | jq -r '.info.pid')

# Enter pod netns and capture
nsenter -t $POD_PID -n tcpdump -i eth0 -nn port 8080

# Sample output:
# 12:00:00.103 IP 10.128.0.12.12345 > 10.128.0.10.8080: Flags [S], seq 1000, win 64240
# 12:00:00.104 IP 10.128.0.10.8080 > 10.128.0.12.12345: Flags [S.], seq 2000, ack 1001, win 65160
# 12:00:00.106 IP 10.128.0.12.12345 > 10.128.0.10.8080: Flags [.], ack 2001, win 64240
# 12:00:00.108 IP 10.128.0.12.12345 > 10.128.0.10.8080: Flags [P.], seq 1001:1078, ack 2001
# 12:00:00.111 IP 10.128.0.10.8080 > 10.128.0.12.12345: Flags [.], ack 1078, win 65160
```

**Backend sees traffic to/from actual pod IP (10.128.0.10)** - after DNAT.

### Capture on OVS Bridge

```bash
# Capture on br-int to see DNAT transformation
tcpdump -i br-int -nn 'host 10.96.0.100 or host 10.128.0.10'

# You will see:
# - Packets entering br-int with dst=10.96.0.100:80
# - Packets exiting br-int with dst=10.128.0.10:8080 (after DNAT)
```

---

## Connection Tracking Details

### Connection States

**New Connection (ct.new)**:
- First packet of new flow
- No conntrack entry exists
- Triggers Load_Balancer DNAT selection

**Established Connection (ct.est)**:
- Subsequent packets of existing flow
- Conntrack entry exists
- Uses existing NAT mapping (no backend re-selection)

**Related Connection (ct.rel)**:
- Related to existing connection (e.g., FTP data channel)
- Inherits NAT properties

### Conntrack Lifecycle

```bash
# View conntrack entry creation
ovs-appctl dpctl/dump-conntrack | grep "10.128.0.12.*10.96.0.100"

# New connection:
tcp,orig=(src=10.128.0.12,dst=10.96.0.100,sport=12345,dport=80),
    reply=(src=10.128.0.10,dst=10.128.0.12,sport=8080,dport=12345),
    protoinfo=(state=SYN_SENT)

# After handshake:
tcp,orig=(src=10.128.0.12,dst=10.96.0.100,sport=12345,dport=80),
    reply=(src=10.128.0.10,dst=10.128.0.12,sport=8080,dport=12345),
    protoinfo=(state=ESTABLISHED)

# After connection close:
tcp,orig=(src=10.128.0.12,dst=10.96.0.100,sport=12345,dport=80),
    reply=(src=10.128.0.10,dst=10.128.0.12,sport=8080,dport=12345),
    protoinfo=(state=TIME_WAIT)
```

**Timeout Values**:

```bash
# Show conntrack timeouts
ovs-vsctl get Open_vSwitch . other_config

# Typical values:
# - TCP established: 86400s (24 hours)
# - TCP time_wait: 120s
# - UDP: 60s
# - ICMP: 30s
```

---

## DNS Service Example (UDP)

**Special case**: kube-dns/CoreDNS service uses UDP.

**Service**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: kube-dns
  namespace: kube-system
spec:
  clusterIP: 10.96.0.10
  ports:
  - name: dns
    port: 53
    protocol: UDP  # UDP protocol
    targetPort: 53
  selector:
    k8s-app: kube-dns
```

**NBDB Load_Balancer for UDP**:

```bash
ovn-nbctl list load_balancer | grep -A10 kube-dns

name                : "Service_kube-system/kube-dns_UDP_node_router+switch_node1"
protocol            : udp  # UDP protocol
vips                : {
    "10.96.0.10:53"="10.128.0.5:53,10.128.0.6:53"
}
```

**SBDB Logical Flow for UDP**:

```bash
ovn-sbctl lflow-list node1 | grep "10.96.0.10.*53"

table=11(ls_in_lb), priority=110, match=(ct.new && ip4.dst == 10.96.0.10 && udp.dst == 53),
    action=(ct_lb(backends=10.128.0.5:53,10.128.0.6:53);)
```

**Key Differences from TCP**:
- **Protocol**: `udp` instead of `tcp`
- **Conntrack**: Shorter timeout (60s for UDP vs 86400s for TCP)
- **No handshake**: UDP is connectionless, but conntrack still tracks flows

**DNS Query Flow**:

| Step | Where | srcIP:port | dstIP:port | Protocol | Comment |
|------|-------|------------|------------|----------|---------|
| 1 | Client pod | 10.128.0.12:54321 | 10.96.0.10:53 | UDP | DNS query |
| 2 | Node switch (DNAT) | 10.128.0.12:54321 | 10.128.0.5:53 | UDP | DNAT to CoreDNS pod |
| 3 | CoreDNS pod | 10.128.0.5:53 | 10.128.0.12:54321 | UDP | DNS response |
| 4 | Node switch (un-DNAT) | 10.96.0.10:53 | 10.128.0.12:54321 | UDP | Source restored to VIP |

---

## Performance Considerations

### Load Balancer Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **DNAT latency** | ~50µs | OVS ct_lb action overhead |
| **Backend selection** | ~10µs | Round-robin hash calculation |
| **Conntrack lookup** | ~20µs | Existing connection match |
| **Total overhead** | ~100µs | Compared to direct pod-to-pod |

### Scalability

| Limit | Value | Notes |
|-------|-------|-------|
| **Max backends per VIP** | ~1000 | Practical limit (VIP string length) |
| **Max concurrent connections** | 1M+ | Limited by conntrack table size |
| **VIP updates/sec** | ~100 | Endpoint changes trigger VIP rebuild |
| **Load_Balancer count** | 10,000+ | One per service (per zone in Interconnect Mode) |

### Optimization Tips

**1. Use Session Affinity for Long-Lived Connections**

```yaml
# Reduces conntrack churn
spec:
  sessionAffinity: ClientIP
  sessionAffinityConfig:
    clientIP:
      timeoutSeconds: 10800  # 3 hours
```

**2. Limit Number of Backends**

```yaml
# Use topology-aware hints for large services
metadata:
  annotations:
    service.kubernetes.io/topology-aware-hints: auto
```

**3. Monitor Conntrack Table**

```bash
# Check conntrack usage
ovs-appctl dpctl/dump-conntrack | wc -l

# Alert if approaching limit (default: 1M entries)
```

---

## Verification Commands

### Check Service VIP Programming

```bash
# Get service ClusterIP
kubectl get svc nginx-service -o jsonpath='{.spec.clusterIP}'

# Check Load_Balancer in NBDB
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find load_balancer vips:10.96.0.100:80

# Check logical flows in SBDB
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list node1 | grep "10.96.0.100.*80"
```

### Test Service Connectivity

```bash
# From client pod
kubectl exec nginx-client -- curl -v http://nginx-service:80

# Check which backend responded (from nginx logs)
kubectl logs -l app=nginx | grep "GET /"

# Test multiple times to verify load balancing
for i in {1..10}; do
  kubectl exec nginx-client -- curl -s http://nginx-service:80 | grep hostname
done
```

### Check Connection Tracking

```bash
# On node hosting client pod
ovs-appctl dpctl/dump-conntrack | grep "10.96.0.100"

# Look for ESTABLISHED connections
# Verify DNAT mapping (orig vs reply)
```

### Monitor Load Balancer Metrics

```bash
# Services controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-node1 -c ovnkube-controller | \
  grep "Load_Balancer.*updated"

# Count Load_Balancers per node
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lb-list | wc -l
```

---

## Common Issues

### Issue 1: Service Not Reachable

**Symptom**: `curl: (7) Failed to connect to 10.96.0.100 port 80`

**Possible Causes**:
1. No healthy backends (all pods not ready)
2. Load_Balancer not created in NBDB
3. Load_Balancer not attached to node switch
4. Logical flows not programmed

**Debug**:

```bash
# Check endpoints
kubectl get endpoints nginx-service

# Check Load_Balancer exists
ovn-nbctl lb-list | grep nginx-service

# Check Load_Balancer attached to switch
ovn-nbctl ls-lb-list node1 | grep nginx-service

# Check logical flows
ovn-sbctl lflow-list node1 | grep "10.96.0.100"

# Check OpenFlow rules
ovs-ofctl dump-flows br-int table=11 | grep "10.96.0.100"
```

**Fix**: Verify service has ready endpoints, restart Services controller if Load_Balancer missing.

### Issue 2: Traffic Goes to Wrong Backend

**Symptom**: All traffic goes to single backend despite multiple ready pods

**Possible Causes**:
1. Session affinity enabled
2. Only one backend in VIP map
3. Other backends not ready

**Debug**:

```bash
# Check session affinity
kubectl get svc nginx-service -o yaml | grep sessionAffinity

# Check VIP backends
ovn-nbctl list load_balancer | grep -A5 "10.96.0.100:80"

# Check endpoint ready conditions
kubectl get endpoints nginx-service -o yaml | grep -A3 conditions
```

**Fix**: Disable session affinity if not needed, verify all backends are ready.

### Issue 3: Intermittent Connection Failures

**Symptom**: Some requests succeed, others fail

**Possible Causes**:
1. Backend pod failing readiness probe (flapping)
2. Backend pod being terminated during request
3. Conntrack table full

**Debug**:

```bash
# Check pod events
kubectl get events --field-selector involvedObject.name=<backend-pod>

# Check readiness probe status
kubectl describe pod <backend-pod> | grep Readiness

# Check conntrack usage
ovs-appctl dpctl/dump-conntrack | wc -l
```

**Fix**: Tune readiness probe, implement connection draining, increase conntrack limit.

### Issue 4: DNS Lookups Fail (kube-dns Service)

**Symptom**: `nslookup` or `dig` fails from pods

**Possible Causes**:
1. kube-dns service Load_Balancer not programmed
2. UDP conntrack timeout too short
3. CoreDNS pods not ready

**Debug**:

```bash
# Check kube-dns service
kubectl get svc -n kube-system kube-dns

# Check Load_Balancer for kube-dns
ovn-nbctl lb-list | grep kube-dns

# Check CoreDNS pods
kubectl get pods -n kube-system -l k8s-app=kube-dns

# Test DNS from pod
kubectl exec nginx-client -- nslookup kubernetes.default.svc.cluster.local
```

**Fix**: Verify CoreDNS pods running, check UDP Load_Balancer configuration.

---

## Best Practices

### 1. Use Readiness Probes

```yaml
# ✅ Good: Readiness probe ensures only healthy backends receive traffic
spec:
  containers:
  - name: nginx
    readinessProbe:
      httpGet:
        path: /healthz
        port: 8080
      initialDelaySeconds: 5
      periodSeconds: 10
      failureThreshold: 3
```

### 2. Configure Appropriate Session Affinity

```yaml
# ✅ Good: Use session affinity for stateful apps
spec:
  sessionAffinity: ClientIP
  sessionAffinityConfig:
    clientIP:
      timeoutSeconds: 10800
```

```yaml
# ✅ Good: Disable for stateless apps (better load distribution)
spec:
  sessionAffinity: None
```

### 3. Monitor Service Endpoints

```bash
# ✅ Good: Alert when endpoint count drops
kubectl get endpoints nginx-service -o json | \
  jq '.subsets[].addresses | length'

# Alert if < expected count
```

### 4. Use Service Topology (Kubernetes 1.21+)

```yaml
# ✅ Good: Prefer same-node backends (reduce cross-node traffic)
metadata:
  annotations:
    service.kubernetes.io/topology-aware-hints: auto
```

---

## See Also

- [Service Creation Workflow](service-creation.md) - Load_Balancer programming
- [EndpointSlice Synchronization](endpoint-sync.md) - VIP updates
- [NodePort Traffic Flow](nodeport-flow.md) - External access via NodePort
- [LoadBalancer Traffic Flow](loadbalancer-flow.md) - External IP traffic

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial ClusterIP traffic flow (Phase 4, Week 18) |

<!-- code-validated: d1130b92a 2026-12-01 -->
