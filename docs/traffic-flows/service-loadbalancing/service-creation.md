# Service Creation Workflow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document Service creation and OVN Load_Balancer programming

---

## Overview

Service creation in OVN-Kubernetes involves translating Kubernetes Service objects into OVN Load_Balancer resources in NBDB. The Services controller watches Service and EndpointSlice objects and maintains Load_Balancer state.

**Key Concepts**:
- **Service**: Kubernetes abstraction for exposing applications (ClusterIP, NodePort, LoadBalancer)
- **EndpointSlice**: Kubernetes objects representing service backends (pods or external endpoints)
- **Load_Balancer**: OVN NBDB object implementing L4 load balancing
- **VIP (Virtual IP)**: Service ClusterIP that gets DNAT'd to backend endpoints

---

## High-Level Flow

```
┌──────────────┐      ┌─────────────────┐      ┌──────────────┐
│              │      │                 │      │              │
│ K8s Service  │─────>│ Services        │─────>│ NBDB         │
│              │Watch │ Controller      │Create│ Load_Balancer│
│              │      │ (ovnkube-       │      │              │
└──────────────┘      │  controller)    │      └──────────────┘
                      └─────────────────┘             │
                               │                      │
                               ▼                      ▼
                      ┌─────────────────┐      ┌──────────────┐
                      │                 │      │              │
                      │ EndpointSlice   │      │ Attach to:   │
                      │ Watch           │      │ - node switch│
                      │                 │      │ - GW router  │
                      └─────────────────┘      └──────────────┘
                               │
                               ▼
                      ┌─────────────────┐
                      │ Update VIPs:    │
                      │ ClusterIP:port  │
                      │ → backends      │
                      └─────────────────┘
```

---

## Detailed Workflow

### Phase 1: Service Creation in Kubernetes

**Step 1.1**: User creates Service manifest

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
  namespace: default
spec:
  type: ClusterIP
  selector:
    app: nginx
  ports:
  - name: http
    protocol: TCP
    port: 80
    targetPort: 8080
```

**Step 1.2**: API server validates and stores Service

```bash
kubectl apply -f service.yaml

# Service is created with allocated ClusterIP
kubectl get svc nginx-service
NAME            TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
nginx-service   ClusterIP   10.96.0.100    <none>        80/TCP    5s
```

**Service Object After Creation**:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
  namespace: default
spec:
  clusterIP: 10.96.0.100          # Allocated by K8s
  clusterIPs:
  - 10.96.0.100
  ipFamilies:
  - IPv4
  ports:
  - name: http
    port: 80
    protocol: TCP
    targetPort: 8080
  selector:
    app: nginx
  type: ClusterIP
```

### Phase 2: EndpointSlice Creation

**Step 2.1**: Endpoint controller creates EndpointSlice

Kubernetes endpoint controller watches for pods matching service selector and creates EndpointSlice objects.

```bash
# Pods matching selector app=nginx
kubectl get pods -l app=nginx -o wide
NAME          READY   STATUS    RESTARTS   AGE   IP            NODE
nginx-pod-1   1/1     Running   0          1m    10.128.0.10   node1
nginx-pod-2   1/1     Running   0          1m    10.128.0.11   node1
nginx-pod-3   1/1     Running   0          1m    10.128.1.10   node2
```

**Step 2.2**: EndpointSlice contains backend pod IPs

```yaml
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: nginx-service-abc123
  namespace: default
  labels:
    kubernetes.io/service-name: nginx-service
addressType: IPv4
endpoints:
- addresses:
  - 10.128.0.10
  conditions:
    ready: true
  nodeName: node1
  targetRef:
    kind: Pod
    name: nginx-pod-1
    namespace: default
- addresses:
  - 10.128.0.11
  conditions:
    ready: true
  nodeName: node1
  targetRef:
    kind: Pod
    name: nginx-pod-2
    namespace: default
- addresses:
  - 10.128.1.10
  conditions:
    ready: true
  nodeName: node2
  targetRef:
    kind: Pod
    name: nginx-pod-3
    namespace: default
ports:
- name: http
  port: 8080
  protocol: TCP
```

### Phase 3: Services Controller Watches Service

**Step 3.1**: Services controller receives Service event

Each zone controller watches for Services (all controllers process all Services in Interconnect Mode).

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
func (c *Controller) WatchServices() {
    c.watchFactory.AddServiceHandler(
        cache.ResourceEventHandlerFuncs{
            AddFunc: func(obj interface{}) {
                svc := obj.(*corev1.Service)
                c.syncService(svc)
            },
        },
    )
}
```

**Step 3.2**: Controller determines Load_Balancer name

```go
// Generate Load_Balancer name from service
// Format: "Service_<namespace>/<name>_<protocol>_<scope>_<zone>"
lbName := fmt.Sprintf("Service_%s/%s_TCP_node_router+switch_%s",
    service.Namespace,
    service.Name,
    c.zone,  // e.g., "node1"
)

// Example: "Service_default/nginx-service_TCP_node_router+switch_node1"
```

**Why "node_router+switch"?**
- Load_Balancer is attached to both:
  - **node switch** - for pod-to-service traffic
  - **gateway router** - for external-to-service traffic (NodePort, LoadBalancer)

### Phase 4: Services Controller Watches EndpointSlice

**Step 4.1**: Controller receives EndpointSlice event

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
func (c *Controller) WatchEndpointSlices() {
    c.watchFactory.AddEndpointSliceHandler(
        cache.ResourceEventHandlerFuncs{
            AddFunc: func(obj interface{}) {
                eps := obj.(*discoveryv1.EndpointSlice)

                // Get service name from label
                serviceName := eps.Labels["kubernetes.io/service-name"]

                // Sync service with new endpoints
                c.syncServiceForEndpoints(serviceName, eps)
            },
        },
    )
}
```

**Step 4.2**: Controller builds VIP map

```go
// Build VIP (Virtual IP) to backends map
// VIP format: "ClusterIP:ServicePort"
// Backends format: "PodIP1:TargetPort,PodIP2:TargetPort,..."

vips := make(map[string]string)

// ClusterIP VIP
clusterIPVIP := fmt.Sprintf("%s:%d", service.Spec.ClusterIP, servicePort.Port)
// "10.96.0.100:80"

// Build backends from EndpointSlice
backends := []string{}
for _, endpoint := range endpointSlice.Endpoints {
    if !endpoint.Conditions.Ready {
        continue  // Skip not-ready endpoints
    }

    for _, addr := range endpoint.Addresses {
        backend := fmt.Sprintf("%s:%d", addr, targetPort)
        backends = append(backends, backend)
    }
}

// "10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
vips[clusterIPVIP] = strings.Join(backends, ",")

// For NodePort services, also add NodeIP:NodePort VIPs
if service.Spec.Type == corev1.ServiceTypeNodePort {
    nodeIPVIP := fmt.Sprintf("%s:%d", c.nodeIP, servicePort.NodePort)
    // "192.168.1.10:30080"
    vips[nodeIPVIP] = strings.Join(backends, ",")
}
```

### Phase 5: Create/Update Load_Balancer in NBDB

**Step 5.1**: Controller creates Load_Balancer object

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
func (c *Controller) syncLoadBalancer(service *corev1.Service, vips map[string]string) error {
    lb := &nbdb.LoadBalancer{
        Name:     lbName,
        Protocol: &nbdb.LoadBalancerProtocolTCP,
        Vips:     vips,
        ExternalIDs: map[string]string{
            "k8s.ovn.org/kind":  "Service",
            "k8s.ovn.org/owner": fmt.Sprintf("%s/%s", service.Namespace, service.Name),
        },
        Options: map[string]string{
            "reject":     "true",      // Reject if no backends
            "event":      "false",     // Don't generate events
            "skip_snat":  "false",     // SNAT traffic
        },
    }

    // Create or update Load_Balancer in NBDB
    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(c.nbClient, nil, lb)
    if err != nil {
        return err
    }

    _, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
    return err
}
```

**Step 5.2**: NBDB Load_Balancer state

```bash
(northd)$ ovn-nbctl lb-list
UUID                                    LB                                                              PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080

(northd)$ ovn-nbctl list load_balancer abcd1234-5678-90ab-cdef-123456789abc
_uuid               : abcd1234-5678-90ab-cdef-123456789abc
external_ids        : {
    "k8s.ovn.org/kind"="Service",
    "k8s.ovn.org/owner"="default/nginx-service"
}
health_check        : []
ip_port_mappings    : {}
name                : "Service_default/nginx-service_TCP_node_router+switch_node1"
options             : {
    event="false",
    reject="true",
    skip_snat="false"
}
protocol            : tcp
selection_fields    : []  # Empty = round-robin
vips                : {
    "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
}
```

**Load_Balancer Fields**:
- **name**: Unique identifier for the Load_Balancer
- **protocol**: TCP or UDP
- **vips**: Map of VIP → backends (comma-separated)
- **selection_fields**: Load balancing algorithm (empty = round-robin, can be source IP hash)
- **options.reject**: Reject connections if no backends available
- **options.skip_snat**: Whether to SNAT source IP (false = apply SNAT)

### Phase 6: Attach Load_Balancer to OVN Components

**Step 6.1**: Attach to node switch

```go
// Attach Load_Balancer to node switch (for pod-to-service traffic)
ops, err := libovsdbops.AddLoadBalancersToLogicalSwitchOps(
    c.nbClient,
    nil,
    c.nodeSwitchName,  // e.g., "node1"
    lb,
)
```

**NBDB State - Switch with Load_Balancer**:

```bash
(northd)$ ovn-nbctl ls-lb-list node1
UUID                                    LB                                                              PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080

(northd)$ ovn-nbctl list logical_switch node1
_uuid               : <switch-uuid>
load_balancer       : [abcd1234-5678-90ab-cdef-123456789abc]  # Load_Balancer attached
name                : "node1"
ports               : [...]
```

**Step 6.2**: Attach to gateway router (for NodePort/LoadBalancer)

```go
// Attach Load_Balancer to gateway router (for external-to-service traffic)
ops, err := libovsdbops.AddLoadBalancersToLogicalRouterOps(
    c.nbClient,
    ops,
    fmt.Sprintf("GR_%s", c.nodeName),  // e.g., "GR_node1"
    lb,
)
```

**NBDB State - Router with Load_Balancer**:

```bash
(northd)$ ovn-nbctl lr-lb-list GR_node1
UUID                                    LB                                                              PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_node_router+switch_node1      tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080

(northd)$ ovn-nbctl list logical_router GR_node1
_uuid               : <router-uuid>
load_balancer       : [abcd1234-5678-90ab-cdef-123456789abc]  # Load_Balancer attached
name                : "GR_node1"
ports               : [...]
```

### Phase 7: ovn-northd Translates to SBDB

**Step 7.1**: ovn-northd generates Datapath_Binding flows

ovn-northd running on each node reads NBDB and translates Load_Balancer into SBDB logical flows.

**SBDB Logical Flows for Load_Balancer**:

```bash
(northd)$ ovn-sbctl lflow-list node1 | grep "10.96.0.100:80"

# Ingress flow: Match VIP, DNAT to backend
table=11(ls_in_lb), priority=110, match=(ct.new && ip4.dst == 10.96.0.100 && tcp.dst == 80),
    action=(ct_lb(backends=10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080);)

# Egress flow: Allow return traffic
table=4(ls_out_lb), priority=100, match=(ct.est && ip4 && tcp),
    action=(next;)
```

**Logical Flow Explanation**:
- **ct.new**: New connection (not established)
- **ip4.dst == 10.96.0.100 && tcp.dst == 80**: Match service VIP
- **ct_lb()**: Connection tracking load balance action
- **backends**: List of backend endpoints (round-robin by default)

**Step 7.2**: ovn-controller programs OpenFlow rules

ovn-controller on each node reads SBDB logical flows and translates them to OpenFlow rules in OVS.

**OVS OpenFlow Rules**:

```bash
(host)$ ovs-ofctl dump-flows br-int | grep "10.96.0.100"

# Simplified example:
table=11, priority=110, tcp,nw_dst=10.96.0.100,tp_dst=80
    actions=ct(commit,table=12,nat(dst=10.128.0.10:8080))
    # Or 10.128.0.11:8080 or 10.128.1.10:8080 (round-robin)
```

---

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant K8s API Server
    participant Endpoint Controller
    participant Services Controller
    participant NBDB
    participant ovn-northd
    participant SBDB
    participant ovn-controller
    participant OVS

    User->>K8s API Server: Create Service
    K8s API Server->>K8s API Server: Allocate ClusterIP (10.96.0.100)
    K8s API Server->>Services Controller: Service created (Watch event)

    Endpoint Controller->>K8s API Server: Watch Pods (selector: app=nginx)
    Endpoint Controller->>K8s API Server: Create EndpointSlice (backends: 10.128.0.10, .11, .12)

    K8s API Server->>Services Controller: EndpointSlice created (Watch event)

    Services Controller->>Services Controller: Build VIP map
    Services Controller->>Services Controller: VIP: 10.96.0.100:80 → 10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080

    Services Controller->>NBDB: Create Load_Balancer
    Services Controller->>NBDB: Attach LB to node switch
    Services Controller->>NBDB: Attach LB to gateway router
    NBDB-->>Services Controller: Load_Balancer created

    ovn-northd->>NBDB: Read Load_Balancer
    ovn-northd->>SBDB: Generate logical flows (ct_lb action)
    SBDB-->>ovn-northd: Logical flows created

    ovn-controller->>SBDB: Read logical flows
    ovn-controller->>OVS: Program OpenFlow rules
    OVS-->>ovn-controller: Flows installed
```

---

## Service Types

### ClusterIP Service

**Default service type** - accessible only within cluster.

**VIP**: `ClusterIP:ServicePort`

**Attached to**:
- Node switch (pod-to-service)
- Gateway router (host-to-service via ovn-k8s-mp0)

**Example**:
```yaml
spec:
  type: ClusterIP
  clusterIP: 10.96.0.100
  ports:
  - port: 80
    targetPort: 8080
```

**Load_Balancer VIPs**:
```
"10.96.0.100:80" = "10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
```

### NodePort Service

**Exposes service on each node's IP** at a static port.

**VIPs**:
- `ClusterIP:ServicePort` (ClusterIP access)
- `NodeIP:NodePort` (external access via node IP)

**Attached to**:
- Node switch
- Gateway router

**Example**:
```yaml
spec:
  type: NodePort
  clusterIP: 10.96.0.100
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080
```

**Load_Balancer VIPs**:
```
"10.96.0.100:80" = "10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
"192.168.1.10:30080" = "10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
"192.168.1.11:30080" = "10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
...  # One VIP per node
```

### LoadBalancer Service

**Cloud provider external load balancer** (or MetalLB in bare metal).

**VIPs**:
- `ClusterIP:ServicePort`
- `NodeIP:NodePort`
- `ExternalIP:ServicePort` (allocated by cloud/MetalLB)

**Example**:
```yaml
spec:
  type: LoadBalancer
  clusterIP: 10.96.0.100
  externalIPs:
  - 203.0.113.10  # External IP allocated by cloud provider
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080
```

**Load_Balancer VIPs**:
```
"10.96.0.100:80" = "10.128.0.10:8080,..."
"192.168.1.10:30080" = "10.128.0.10:8080,..."
"203.0.113.10:80" = "10.128.0.10:8080,..."  # External IP
```

---

## Verification Commands

### Check Service and ClusterIP

```bash
# Get service
kubectl get svc nginx-service
NAME            TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
nginx-service   ClusterIP   10.96.0.100    <none>        80/TCP    1m

# Get service details
kubectl describe svc nginx-service
```

### Check EndpointSlice

```bash
# Get EndpointSlices for service
kubectl get endpointslice -l kubernetes.io/service-name=nginx-service

# View endpoints
kubectl get endpointslice nginx-service-abc123 -o yaml
```

### Check Load_Balancer in NBDB

```bash
# List all Load_Balancers
kubectl exec -n ovn-kubernetes ovnkube-node-<node1> -c northd -- ovn-nbctl lb-list

# Show Load_Balancer details
kubectl exec -n ovn-kubernetes ovnkube-node-<node1> -c northd -- \
  ovn-nbctl list load_balancer | grep -A20 "nginx-service"

# Check Load_Balancer on node switch
kubectl exec -n ovn-kubernetes ovnkube-node-<node1> -c northd -- \
  ovn-nbctl ls-lb-list node1

# Check Load_Balancer on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-<node1> -c northd -- \
  ovn-nbctl lr-lb-list GR_node1
```

### Check SBDB Logical Flows

```bash
# Show logical flows for Load_Balancer
kubectl exec -n ovn-kubernetes ovnkube-node-<node1> -c northd -- \
  ovn-sbctl lflow-list node1 | grep "10.96.0.100"
```

### Check OpenFlow Rules

```bash
# Show OpenFlow rules in OVS
ovs-ofctl dump-flows br-int | grep "10.96.0.100"
```

---

## Common Issues

### Issue 1: Service Has No Endpoints

**Symptom**: Service created but no traffic reaches backends

**Cause**: No pods match service selector or EndpointSlice not created

**Debug**:
```bash
# Check service selector
kubectl get svc nginx-service -o yaml | grep selector -A5

# Check if pods match selector
kubectl get pods -l app=nginx

# Check EndpointSlice
kubectl get endpointslice -l kubernetes.io/service-name=nginx-service
```

**Fix**: Create pods matching selector or fix selector.

### Issue 2: Load_Balancer Not in NBDB

**Symptom**: Service exists but no Load_Balancer in NBDB

**Cause**: Services controller not running or failed

**Debug**:
```bash
# Check Services controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "Service"

# Check for errors
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep ERROR
```

**Fix**: Restart ovnkube-controller or check NBDB connectivity.

### Issue 3: Traffic Not Load Balanced

**Symptom**: All traffic goes to one backend

**Cause**: selection_fields set incorrectly or only one backend ready

**Debug**:
```bash
# Check Load_Balancer selection_fields
ovn-nbctl list load_balancer | grep -A10 nginx-service

# Check EndpointSlice ready conditions
kubectl get endpointslice <eps-name> -o yaml | grep -A5 conditions
```

**Fix**: Ensure multiple backends are ready, check selection_fields.

---

## See Also

- [EndpointSlice Synchronization](endpoint-sync.md) - Endpoint updates and VIP changes
- [ClusterIP Traffic Flow](clusterip-flow.md) - Pod-to-service packet flow
- [NodePort Traffic Flow](nodeport-flow.md) - External-to-service via NodePort
- [Services Controller](../../controllers/ovn-controller/services-controller.md) - Controller implementation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial service creation workflow (Phase 4, Week 18) |
