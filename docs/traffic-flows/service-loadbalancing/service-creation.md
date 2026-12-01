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

Each zone controller watches for Services (all controllers process all Services in Interconnect Mode). The services controller (`go-controller/pkg/ovn/controller/services/services_controller.go`) registers its informer handlers in `Controller.Run`; the handlers only enqueue the service key, and workers reconcile it in `syncService` → `syncServiceForNetwork`.

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
// onServiceAdd queues the Service for processing.
func (c *Controller) onServiceAdd(obj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(obj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("couldn't get key for object %+v: %v", obj, err))
        return
    }
    c.enqueueServiceKeyForNetworks(key, true)
}
```

**Step 3.2**: Controller determines Load_Balancer name

```go
// go-controller/pkg/ovn/controller/services/lb_config.go
// makeLBName creates the load balancer name - used to minimize churn
func makeLBName(service *corev1.Service, proto corev1.Protocol, scope string) string {
    return fmt.Sprintf("Service_%s/%s_%s_%s",
        service.Namespace, service.Name,
        proto, scope)
}
```

The `scope` depends on which kind of load balancer is being built:

| Scope | Built by | Used for |
|-------|----------|----------|
| `cluster` | `buildClusterLBs` | ClusterIP (and non-ETP-local external/LoadBalancer IP) VIPs with only pod-network endpoints |
| `node_router+switch_<node>`, `node_router_<node>`, `node_switch_<node>`, `node_local_router_<node>` | `buildPerNodeLBs` | NodePort, host-network endpoints, `externalTrafficPolicy: Local`, `internalTrafficPolicy: Local` |
| `node_switch_template_IPv4`, `node_router_template_IPv4` (and `IPv6`) | `buildTemplateLBs` | "Plain" NodePort services when LB groups and templates are in use |

The ClusterIP service of this example gets a single LB: `Service_default/nginx-service_TCP_cluster`.

### Phase 4: Services Controller Watches EndpointSlice

**Step 4.1**: Controller receives EndpointSlice event

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
// onEndpointSliceAdd queues a sync for the relevant Service for a sync
func (c *Controller) onEndpointSliceAdd(obj interface{}) {
    endpointSlice := obj.(*discovery.EndpointSlice)
    if endpointSlice == nil {
        utilruntime.HandleError(fmt.Errorf("invalid EndpointSlice provided to onEndpointSliceAdd()"))
        return
    }
    c.enqueueServiceForEndpointSlice(endpointSlice)
}
```

`enqueueServiceForEndpointSlice` reads the service name from the EndpointSlice labels and enqueues that service's key, so Service and EndpointSlice events converge on the same sync function.

**Step 4.2**: Controller builds VIP map

`syncServiceForNetwork` fetches the Service and all its EndpointSlices from the informer caches and converts them in two stages:

```go
// in syncServiceForNetwork
endpointSlices, err := util.GetServiceEndpointSlices(namespace, service.Name, state.netInfo.GetNetworkName(), c.endpointSliceLister)
// ...

// Build the abstract LB configs for this service
perNodeConfigs, templateConfigs, clusterConfigs := buildServiceLBConfigs(service, endpointSlices, nodeInfos, state.useLBGroups, state.useTemplates, state.netInfo)

// Convert the LB configs in to load-balancer objects
clusterLBs := buildClusterLBs(service, clusterConfigs, nodeInfos, state.useLBGroups, state.netInfo)
templateLBs := buildTemplateLBs(service, templateConfigs, nodeInfos, state.nodeIPv4Templates, state.nodeIPv6Templates, state.netInfo)
perNodeLBs := buildPerNodeLBs(service, perNodeConfigs, nodeInfos, state.netInfo)
```

`buildServiceLBConfigs` (`lb_config.go`) produces, per service port, an `lbConfig` (protocol, VIPs, port, endpoints). Endpoints are selected by `util.GetEndpointsForService`. For the ClusterIP config:

```go
// Build up list of vips and externalVips
vips := util.GetClusterIPs(service)
externalVips := util.GetExternalAndLBIPs(service)
// ...
clusterIPConfig := lbConfig{
    protocol:             svcPort.Protocol,
    inport:               svcPort.Port,
    vips:                 vips,
    clusterEndpoints:     clusterEndpoints,
    nodeEndpoints:        nodeEndpoints,
    externalTrafficLocal: false, // always false for ClusterIPs
    internalTrafficLocal: internalTrafficLocal,
    hasNodePort:          false,
}
// ...
if hasHostEndpoints(ips, netInfo) || internalTrafficLocal {
    perNodeConfigs = append(perNodeConfigs, clusterIPConfig)
} else {
    clusterConfigs = append(clusterConfigs, clusterIPConfig)
}
```

For services with a NodePort, a separate config with the placeholder VIP "all node IPs" is added to the per-node (or template) configs; the node's addresses are filled in when the per-node LBs are built.

Result for the example: VIP `10.96.0.100:80` → `10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080`.

### Phase 5: Create/Update Load_Balancer in NBDB

**Step 5.1**: Controller creates Load_Balancer object

If the built LBs differ from what was applied before (`LoadBalancersEqualNoUUID`), `syncServiceForNetwork` calls `EnsureLBs`, which creates/updates the LBs, attaches and detaches them, and deletes stale ones in a single NBDB transaction:

```go
// go-controller/pkg/ovn/controller/services/loadbalancer.go
func EnsureLBs(nbClient libovsdbclient.Client, service *corev1.Service, existingCacheLBs []LB, LBs []LB, netInfo util.NetInfo) error {
    externalIDs := getExternalIDsForLoadBalancer(service, netInfo)
    // ... index existing LBs by name, mark all of them for deletion

    for i, lb := range LBs {
        wantedByName[lb.Name] = &LBs[i]
        blb := buildLB(&lb)
        tlbs = append(tlbs, blb)
        // ... reuse the UUID of an existing LB with the same name and
        //     compute which switches, routers and groups to add/remove
    }

    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, toNBLoadBalancerList(tlbs)...)
    // ... template variables
    // ... AddLoadBalancersToLogicalSwitchOps / RemoveLoadBalancersFromLogicalSwitchOps
    // ... AddLoadBalancersToLogicalRouterOps / RemoveLoadBalancersFromLogicalRouterOps
    // ... AddLoadBalancersToGroupOps / RemoveLoadBalancersFromGroupOps
    // ... DeleteLoadBalancersOps for LBs that are no longer wanted

    _, err = libovsdbops.TransactAndCheckAndSetUUIDs(nbClient, toNBLoadBalancerList(tlbs), ops)
    // ...
    return nil
}
```

The NBDB row is produced by `buildLB`: options `reject`, `event` and `skip_snat` come from `lbOpts(service)`, and `neighbor_responder=none` and `hairpin_snat_ip` are always set. External IDs come from `getExternalIDsForLoadBalancer` (`k8s.ovn.org/kind=Service`, `k8s.ovn.org/owner=<namespace>/<name>`).

**Step 5.2**: NBDB Load_Balancer state

```bash
(northd)$ ovn-nbctl lb-list
UUID                                    LB                                           PROTO      VIP                     IPs
abcd1234-5678-90ab-cdef-123456789abc    Service_default/nginx-service_TCP_cluster    tcp        10.96.0.100:80          10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080

(northd)$ ovn-nbctl list load_balancer abcd1234-5678-90ab-cdef-123456789abc
_uuid               : abcd1234-5678-90ab-cdef-123456789abc
external_ids        : {
    "k8s.ovn.org/kind"="Service",
    "k8s.ovn.org/owner"="default/nginx-service"
}
health_check        : []
ip_port_mappings    : {}
name                : "Service_default/nginx-service_TCP_cluster"
options             : {
    event="false",
    hairpin_snat_ip="<v4 hairpin masquerade IP> <v6 hairpin masquerade IP>",
    neighbor_responder=none,
    reject="true",
    skip_snat="false"
}
protocol            : tcp
selection_fields    : []
vips                : {
    "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.1.10:8080"
}
```

**Load_Balancer Fields**:
- **name**: Unique identifier for the Load_Balancer
- **protocol**: tcp, udp or sctp
- **vips**: Map of VIP → backends (comma-separated)
- **selection_fields**: Empty by default; set to source/destination IP only for ClientIP session affinity with the maximum timeout (otherwise `options:affinity_timeout` is used)
- **options.reject**: Reject connections if no backends available
- **options.skip_snat**: Whether to skip the gateway router's LB SNAT (set per LB for `externalTrafficPolicy: Local`)

### Phase 6: Attach Load_Balancer to OVN Components

Attachment is part of the same `EnsureLBs` transaction; which objects an LB is attached to is decided when the LB is built (`LB.Switches`, `LB.Routers`, `LB.Groups`).

**Step 6.1**: Cluster-wide LBs

```go
// in buildClusterLBs
if useLBGroup {
    nodeSwitches = make([]string, 0)
    nodeRouters = make([]string, 0)
    groups = []string{netInfo.GetNetworkScopedLoadBalancerGroupName(types.ClusterLBGroupName)}
} else {
    // ...
    for _, node := range nodeInfos {
        nodeSwitches = append(nodeSwitches, node.switchName)
        // For shared gateway, add to the node's GWR as well.
        // ...
        if node.gatewayRouterName != "" {
            nodeRouters = append(nodeRouters, node.gatewayRouterName)
        }
    }
}
```

With load balancer groups (the normal case), the cluster LB is added to the `clusterLBGroup` Load_Balancer_Group. The node switch and the gateway router reference that group, so they pick up the LB without being modified per service.

**NBDB State - Load_Balancer_Group**:

```bash
(northd)$ ovn-nbctl --columns name,load_balancer find load_balancer_group name=clusterLBGroup
name                : clusterLBGroup
load_balancer       : [abcd1234-5678-90ab-cdef-123456789abc, ...]

(northd)$ ovn-nbctl --columns name,load_balancer_group list logical_switch node1
name                : node1
load_balancer_group : [<clusterLBGroup-uuid>, <clusterSwitchLBGroup-uuid>]
```

**Step 6.2**: Per-node LBs (NodePort, host-network endpoints, traffic policy Local)

Per-node LBs built by `buildPerNodeLBs` are attached directly to the node's switch and/or gateway router (`AddLoadBalancersToLogicalSwitchOps`, `AddLoadBalancersToLogicalRouterOps` in `EnsureLBs`). Their names carry the scope and node, e.g. `Service_default/nginx-service_TCP_node_router+switch_node1` for an LB that is on both `node1` and `GR_node1`. Template LBs for plain NodePort services are added to the `clusterSwitchLBGroup` / `clusterRouterLBGroup` groups instead.

```bash
# Per-node LBs attached directly to a gateway router
(northd)$ ovn-nbctl lr-lb-list GR_node1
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
    Services Controller->>NBDB: Add LB to clusterLBGroup (referenced by node switches and gateway routers)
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

<!-- code-validated: d1130b92a 2026-12-01 -->
