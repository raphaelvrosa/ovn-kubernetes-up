# C4: Service Load Balancing Code Diagram

> **Level**: Code (C4)
> **Last Updated**: 2026-04-16
> **Scenario**: Kubernetes Service implementation using OVN Load_Balancer
> **Description**: Detailed code-level flow for Service load balancing in Interconnect Mode

---

## Overview

This diagram shows the detailed code-level interactions when a Kubernetes Service is created and implemented using OVN Load_Balancer objects. In Interconnect Mode, **every zone controller** creates the same Load_Balancer configuration in its **local NBDB**, enabling distributed load balancing.

**Key Characteristics**:
- Distributed load balancing (each zone has full Service state)
- OVN Load_Balancer for L4 load balancing (TCP, UDP, SCTP)
- Session affinity support via OVN
- No centralized load balancer configuration

---

## Scenario: ClusterIP Service Creation

**Given**:
- Kubernetes cluster with 3 nodes (3 zones)
- Service: `my-service` with ClusterIP `10.96.0.100:80`
- 3 backend pods: `pod-1` (10.244.1.5), `pod-2` (10.244.2.5), `pod-3` (10.244.3.5)

**Expected Result**:
- Each zone controller creates Load_Balancer in local NBDB
- Load_Balancer maps `10.96.0.100:80` → `[10.244.1.5:8080, 10.244.2.5:8080, 10.244.3.5:8080]`
- Traffic to ClusterIP is load balanced to any backend pod

---

## Code-Level Sequence Diagram

```mermaid
sequenceDiagram
    participant User as kubectl
    participant KubeAPI as kube-apiserver
    participant WF1 as WatchFactory<br/>(Zone 1)
    participant SvcCtrl1 as services.Controller<br/>(Zone 1)
    participant LBManager1 as EnsureLBs()<br/>(Zone 1)
    participant NBDB1 as Local NBDB<br/>(Zone 1)
    participant Northd1 as northd<br/>(Zone 1)
    participant SBDB1 as Local SBDB<br/>(Zone 1)

    Note over User,SBDB1: Service Creation Phase

    User->>KubeAPI: kubectl create service<br/>my-service (ClusterIP)
    KubeAPI->>KubeAPI: Allocate ClusterIP<br/>10.96.0.100
    KubeAPI-->>User: Service created

    Note over WF1,LBManager1: Every zone controller watches Service events

    KubeAPI->>WF1: Service ADDED event
    WF1->>WF1: serviceInformer.Informer()<br/>.AddEventHandler()
    WF1->>SvcCtrl1: onServiceAdd(service)

    SvcCtrl1->>SvcCtrl1: Queue key per network,<br/>worker: syncService(key)
    SvcCtrl1->>SvcCtrl1: Code: syncServiceForNetwork(state, key)<br/>Type: ClusterIP<br/>Ports: [80/TCP]
    SvcCtrl1->>SvcCtrl1: Code: buildServiceLBConfigs()<br/>buildClusterLBs()

    SvcCtrl1->>LBManager1: EnsureLBs(<br/>  name: "Service_my-namespace/my-service_TCP_cluster"<br/>  vips: ["10.96.0.100:80"]<br/>  backends: []<br/>)

    LBManager1->>LBManager1: Code: libovsdbops.CreateOrUpdateLoadBalancersOps()<br/>libovsdbops.AddLoadBalancersToGroupOps()
    LBManager1->>NBDB1: OVSDB Transaction:<br/>Load_Balancer INSERT/UPDATE<br/>name: "Service_my-namespace/my-service_TCP_cluster"<br/>vips: {"10.96.0.100:80": ""}<br/>protocol: tcp<br/>clusterLBGroup.load_balancer += [new LB]

    NBDB1-->>LBManager1: UUID: lb-uuid-123
    LBManager1-->>SvcCtrl1: Load_Balancer created

    Note over User,SBDB1: Endpoint Creation Phase

    User->>KubeAPI: kubectl create deployment<br/>(3 replicas)
    KubeAPI->>KubeAPI: Create Pods
    KubeAPI->>KubeAPI: Create EndpointSlice<br/>endpoints: [10.244.1.5:8080, ...]

    KubeAPI->>WF1: EndpointSlice ADDED event
    WF1->>WF1: endpointSliceInformer.Informer()<br/>.AddEventHandler()
    WF1->>SvcCtrl1: onEndpointSliceAdd(eps)

    SvcCtrl1->>SvcCtrl1: Code: enqueueServiceForEndpointSlice(eps)<br/>worker: syncService(key)
    SvcCtrl1->>SvcCtrl1: Code: util.GetServiceEndpointSlices()<br/>all EndpointSlices<br/>for this Service

    SvcCtrl1->>SvcCtrl1: Code: buildServiceLBConfigs()<br/>endpoints: [<br/>  "10.244.1.5:8080",<br/>  "10.244.2.5:8080",<br/>  "10.244.3.5:8080"<br/>]

    SvcCtrl1->>LBManager1: EnsureLBs(<br/>  cached LB lb-uuid-123,<br/>  vips: {"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080"}<br/>)

    LBManager1->>NBDB1: OVSDB Transaction:<br/>Load_Balancer UPDATE<br/>uuid: lb-uuid-123<br/>vips: {"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080"}

    NBDB1-->>LBManager1: Success

    Note over Northd1,SBDB1: OVN Flow Translation

    NBDB1->>Northd1: OVSDB Notification:<br/>Load_Balancer changed
    Northd1->>Northd1: Code: build_lrouter_nat_flows_for_lb()<br/>Generate Logical_Flow entries
    Northd1->>SBDB1: OVSDB Transaction:<br/>Logical_Flow INSERT<br/>table: lr_in_dnat<br/>match: "ip4.dst == 10.96.0.100 && tcp.dst == 80"<br/>action: "ct_lb(10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080)"

    SBDB1-->>Northd1: Success

    Note over SBDB1: ovn-controller programs OVS flows<br/>(not shown for brevity)
```

---

## Code Components

### Services Controller

**File**: `go-controller/pkg/ovn/controller/services/services_controller.go` (type `Controller`)

**Key Methods**:

#### `onServiceAdd(obj interface{})`

```go
func (c *Controller) onServiceAdd(obj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(obj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("couldn't get key for object %+v: %v", obj, err))
        return
    }
    c.enqueueServiceKeyForNetworks(key, true)
}
```

**Purpose**: Handle Service ADDED events. The service key is queued once per registered network; the queue key carries the network name (`scopedServiceQueueKey()`).

EndpointSlice events go through `onEndpointSliceAdd()` / `onEndpointSliceUpdate()` / `onEndpointSliceDelete()`, which call `enqueueServiceForEndpointSlice()` to queue the owning Service for the slice's network.

---

#### `syncService(key string)`

```go
func (c *Controller) syncService(key string) error {
    networkName, serviceKey := parseScopedServiceQueueKey(key)
    if networkName == "" {
        return fmt.Errorf("service sync key %q is missing network scope", key)
    }
    return c.networkStates.DoWithLock(networkName, func(key string) error {
        state, ok := c.networkStates.Load(key)
        if !ok {
            // ...
            return nil
        }
        return c.syncServiceForNetwork(state, serviceKey)
    })
}
```

**Purpose**: Worker entry point; resolves the network and delegates to `syncServiceForNetwork()`.

---

#### `syncServiceForNetwork(state, key)`

```go
func (c *Controller) syncServiceForNetwork(state *networkState, key string) error {
    // ...
    service, err := c.serviceLister.Services(namespace).Get(name)
    // ... if the Service is gone or has no ClusterIP, delete its LBs:
    //     EnsureLBs(c.nbClient, service, existingLBs, nil, state.netInfo)

    endpointSlices, err := util.GetServiceEndpointSlices(namespace, service.Name, state.netInfo.GetNetworkName(), c.endpointSliceLister)
    // ...

    // Build the abstract LB configs for this service
    perNodeConfigs, templateConfigs, clusterConfigs := buildServiceLBConfigs(service, endpointSlices, nodeInfos, state.useLBGroups, state.useTemplates, state.netInfo)

    // Convert the LB configs in to load-balancer objects
    clusterLBs := buildClusterLBs(service, clusterConfigs, nodeInfos, state.useLBGroups, state.netInfo)
    templateLBs := buildTemplateLBs(service, templateConfigs, nodeInfos, state.nodeIPv4Templates, state.nodeIPv6Templates, state.netInfo)
    perNodeLBs := buildPerNodeLBs(service, perNodeConfigs, nodeInfos, state.netInfo)
    lbs := append(clusterLBs, templateLBs...)
    lbs = append(lbs, perNodeLBs...)

    // Short-circuit if nothing has changed
    // ...
    if alreadyAppliedKeyExists && LoadBalancersEqualNoUUID(existingLBs, lbs) {
        // ...
    } else {
        if err := EnsureLBs(c.nbClient, service, existingLBs, lbs, state.netInfo); err != nil {
            return fmt.Errorf("failed to ensure service %s load balancers for network=%s: %w", key, state.netInfo.GetNetworkName(), err)
        }
        // ... remember lbs in state.alreadyApplied
    }

    state.repair.serviceSynced(key)
    return nil
}
```

**Purpose**: Reconcile Service state to OVN Load_Balancer objects. Endpoints are collected by `util.GetServiceEndpointSlices()` and turned into abstract configs by `buildServiceLBConfigs()` in `go-controller/pkg/ovn/controller/services/lb_config.go`. A Service can produce three kinds of load balancer: cluster-wide, template, and per-node.

---

### Load balancer operations

**File**: `go-controller/pkg/ovn/controller/services/loadbalancer.go`

There is no separate load balancer manager type; the controller calls package-level functions that operate on the `LB` struct.

#### `EnsureLBs(nbClient, service, existingCacheLBs, LBs, netInfo)`

```go
func EnsureLBs(nbClient libovsdbclient.Client, service *corev1.Service, existingCacheLBs []LB, LBs []LB, netInfo util.NetInfo) error {
    // ... convert each wanted LB with buildLB() and diff its switches,
    // routers and groups against the cached LB of the same name

    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, toNBLoadBalancerList(tlbs)...)
    // ...
    // libovsdbops.AddLoadBalancersToLogicalSwitchOps / RemoveLoadBalancersFromLogicalSwitchOps
    // libovsdbops.AddLoadBalancersToLogicalRouterOps / RemoveLoadBalancersFromLogicalRouterOps
    // libovsdbops.AddLoadBalancersToGroupOps / RemoveLoadBalancersFromGroupOps
    // libovsdbops.DeleteLoadBalancersOps for cached LBs that are no longer wanted
    // ...
    _, err = libovsdbops.TransactAndCheckAndSetUUIDs(nbClient, toNBLoadBalancerList(tlbs), ops)
    // ...
    return nil
}
```

**Purpose**: Create, update and delete the Service's OVN Load_Balancers and their attachments to switches, routers and Load_Balancer_Groups, all in a single transaction.

---

#### Load_Balancer_Group association

Group membership is not a separate step. `buildClusterLBs()` sets `LB.Groups` to the network-scoped `clusterLBGroup` (`types.ClusterLBGroupName`) when LB groups are in use; otherwise it lists the node switch and gateway router in `LB.Switches` / `LB.Routers`. `EnsureLBs()` then adds the load balancer to those groups, switches and routers in the same transaction that creates it.

---

## NBDB Schema

### Load_Balancer Table

```
Load_Balancer {
    uuid            : "lb-uuid-123"
    name            : "Service_my-namespace/my-service_TCP_cluster"
    protocol        : "tcp"
    vips            : {"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080"}
    selection_fields: []  // Empty unless ClientIP affinity uses the maximum timeout
    options         : {"reject": "...", "event": "...", "skip_snat": "...", "neighbor_responder": "none", "hairpin_snat_ip": "..."}
    external_ids    : {"k8s.ovn.org/owner": "my-namespace/my-service", "k8s.ovn.org/kind": "Service"}
}
```

**Key Fields**:
- `name`: Unique identifier (namespace, service name, protocol, scope), built by `makeLBName()`
- `protocol`: tcp, udp, or sctp
- `vips`: Map of VIP:port → comma-separated backend list
- `selection_fields`: Fields used for hashing; set by `buildLB()` only for ClientIP affinity with the maximum timeout

---

### Load_Balancer_Group Table

```
Load_Balancer_Group {
    uuid            : "cluster-lb-group-uuid"
    name            : "clusterLBGroup"
    load_balancer   : ["lb-uuid-123", "lb-uuid-456", ...]
}
```

**Purpose**: Group Load_Balancers for association with multiple switches/routers

**Association**:
- **Logical_Switch** → Load_Balancer_Group (node switches)
- **Logical_Router** → Load_Balancer_Group (gateway routers)

---

## OVN Flow Translation (northd)

**File**: Native OVN component (ovn-northd)

### Logical Flow Generation

**Table**: `lr_in_dnat` (Logical Router DNAT table)

```
Logical_Flow {
    table_id    : 8  // lr_in_dnat
    priority    : 110
    match       : "ip4.dst == 10.96.0.100 && tcp.dst == 80"
    actions     : "ct_lb(10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080)"
}
```

**Actions Explained**:
- `ct_lb(...)`: Connection tracking load balance
  - First packet: Select backend using hash of 5-tuple (src IP, dst IP, src port, dst port, protocol)
  - Subsequent packets: Use connection tracking to send to same backend (session affinity)
  - OVN handles connection tracking automatically

**Hashing Algorithm**:
```
backend_index = hash(src_ip, dst_ip, src_port, dst_port, proto) % num_backends
```

---

## Session Affinity (ClientIP)

**Service Spec**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
spec:
  clusterIP: 10.96.0.100
  ports:
  - port: 80
    targetPort: 8080
  sessionAffinity: ClientIP
  sessionAffinityConfig:
    clientIP:
      timeoutSeconds: 10800  # 3 hours
```

**OVN Load_Balancer Configuration**:
```
Load_Balancer {
    vips            : {"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080"}
    options         : {"affinity_timeout": "10800", ...}
}
```

**Effect**:
- All connections from same client IP go to same backend
- Timeout: 3 hours (configurable)
- When the timeout is the Kubernetes maximum (`MaxClientIPServiceAffinitySeconds`), `buildLB()` sets `selection_fields: ["ip_src", "ip_dst"]` instead of `affinity_timeout`

---

## Distributed Load Balancing (Interconnect Mode)

**Key Point**: In Interconnect Mode, **every zone controller** creates the **same Load_Balancer** in its **local NBDB**.

### Zone 1 (Node 1)

```
Local NBDB (Zone 1):
  Load_Balancer {
    name: "Service_my-namespace/my-service_TCP_cluster"
    vips: {"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080"}
  }

Logical_Router "GR_node-1":
  load_balancer_group → clusterLBGroup

Logical_Switch "node-1":
  load_balancer_group → clusterLBGroup
```

### Zone 2 (Node 2)

```
Local NBDB (Zone 2):
  Load_Balancer {
    name: "Service_my-namespace/my-service_TCP_cluster"
    vips: {"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080,10.244.3.5:8080"}
  }

Logical_Router "GR_node-2":
  load_balancer_group → clusterLBGroup

Logical_Switch "node-2":
  load_balancer_group → clusterLBGroup
```

**Benefits**:
- No centralized load balancer state
- Each zone can load balance independently
- Failure of one zone doesn't affect others
- Traffic doesn't need to hairpin through a central load balancer

---

## Packet Flow (Load Balanced Traffic)

```mermaid
sequenceDiagram
    participant Pod as Pod A<br/>(10.244.1.5)
    participant OVS as OVS br-int<br/>(Node 1)
    participant CT as Connection Tracking
    participant Backend as Pod B<br/>(10.244.2.5)

    Note over Pod,Backend: First Packet (new connection)

    Pod->>OVS: TCP SYN to 10.96.0.100:80
    OVS->>OVS: Match Logical_Flow:<br/>ip4.dst == 10.96.0.100 && tcp.dst == 80
    OVS->>OVS: Action: ct_lb(backends...)
    OVS->>CT: Create new connection entry
    CT->>CT: Hash 5-tuple:<br/>hash(10.244.1.5, 10.96.0.100, 54321, 80, TCP) % 3 = 1<br/>Select backend: 10.244.2.5:8080
    CT->>CT: Store connection:<br/>(10.244.1.5:54321 → 10.96.0.100:80) → 10.244.2.5:8080
    OVS->>OVS: DNAT: dst = 10.244.2.5:8080
    OVS->>Backend: TCP SYN to 10.244.2.5:8080

    Note over Pod,Backend: Subsequent Packets (same connection)

    Pod->>OVS: TCP ACK to 10.96.0.100:80
    OVS->>OVS: Match Logical_Flow
    OVS->>CT: Lookup connection
    CT-->>OVS: Found: 10.244.2.5:8080
    OVS->>OVS: DNAT: dst = 10.244.2.5:8080
    OVS->>Backend: TCP ACK to 10.244.2.5:8080

    Note over Pod,Backend: Return Traffic

    Backend->>OVS: TCP SYN-ACK from 10.244.2.5:8080
    OVS->>CT: Reverse lookup connection
    CT-->>OVS: Found: src = 10.96.0.100:80
    OVS->>OVS: Reverse DNAT: src = 10.96.0.100:80
    OVS->>Pod: TCP SYN-ACK from 10.96.0.100:80
```

---

## Service Types

### ClusterIP (Internal)

**Scope**: Cluster-internal only
**Implementation**: OVN Load_Balancer with VIP = ClusterIP

```yaml
apiVersion: v1
kind: Service
spec:
  type: ClusterIP
  clusterIP: 10.96.0.100
```

---

### NodePort (External Access)

**Scope**: Accessible via `<NodeIP>:<NodePort>`
**Implementation**: OVN Load_Balancer + iptables DNAT

**Service**:
```yaml
apiVersion: v1
kind: Service
spec:
  type: NodePort
  clusterIP: 10.96.0.100
  ports:
  - port: 80
    nodePort: 30080
```

**OVN Load_Balancer**:
```
Load_Balancer {
    vips: {
        "10.96.0.100:80": "backends...",      // ClusterIP
        "node-1-ip:30080": "backends...",     // NodePort on node 1
        "node-2-ip:30080": "backends...",     // NodePort on node 2
    }
}
```

**iptables** (optional, for compatibility):
```bash
# DNAT NodePort to ClusterIP
-A PREROUTING -p tcp --dport 30080 -j DNAT --to 10.96.0.100:80
```

---

### LoadBalancer (Cloud Provider)

**Scope**: External IP allocated by cloud provider
**Implementation**: OVN Load_Balancer + Cloud LB

**Service**:
```yaml
apiVersion: v1
kind: Service
spec:
  type: LoadBalancer
  loadBalancerIP: 203.0.113.10  # Cloud-assigned external IP
```

**OVN Load_Balancer**:
```
Load_Balancer {
    vips: {
        "10.96.0.100:80": "backends...",      // ClusterIP
        "203.0.113.10:80": "backends...",     // LoadBalancer IP
    }
}
```

**Cloud Provider**:
- Allocates external IP (203.0.113.10)
- Configures cloud load balancer to forward to NodePorts or node IPs
- OVN handles internal load balancing

---

## Performance Characteristics

### Load Balancing Overhead

- **First packet**: ~50-100 µs (connection tracking setup)
- **Subsequent packets**: ~10-20 µs (cached flow)
- **Backend selection**: Consistent hashing (deterministic)

### Scalability

| Metric | Limit | Notes |
|--------|-------|-------|
| Services per cluster | 10,000+ | Each Service creates 1-3 Load_Balancers (TCP/UDP/SCTP) |
| Endpoints per Service | 1,000+ | OVN scales well with large endpoint lists |
| Connections per second | 100,000+ | OVS connection tracking is highly performant |

---

## Troubleshooting

### Check Load_Balancer in NBDB

```bash
# Connect to local NBDB
ovn-nbctl --db=unix:/var/run/ovn/ovnnb_db.sock list Load_Balancer

# Find Service load balancer
ovn-nbctl find Load_Balancer name="Service_my-namespace/my-service_TCP_cluster"

# Check VIPs
ovn-nbctl get Load_Balancer <uuid> vips
```

**Expected**:
```
{"10.96.0.100:80": "10.244.1.5:8080,10.244.2.5:8080"}
```

---

### Check Logical Flows

```bash
# Check DNAT flows for Service
ovn-sbctl --db=unix:/var/run/ovn/ovnsb_db.sock lflow-list | grep "10.96.0.100"
```

**Expected**:
```
table=8 (lr_in_dnat), priority=110, match=(ip4.dst == 10.96.0.100 && tcp.dst == 80), action=(ct_lb(10.244.1.5:8080,10.244.2.5:8080))
```

---

### Check OVS Flows

```bash
# Check OpenFlow flows for ClusterIP
ovs-ofctl dump-flows br-int | grep "10.96.0.100"
```

**Expected**:
```
priority=100,tcp,nw_dst=10.96.0.100,tp_dst=80 actions=ct(commit,table=8,zone=64000,nat(dst=10.244.1.5:8080))
```

---

## References

- **Parent**: [C3: OVN Controller](../components/ovn-controller.md) - Services Controller
- **Code**: `go-controller/pkg/ovn/controller/services/`
- **OVN Load_Balancer**: https://man7.org/linux/man-pages/man5/ovn-nb.5.html (Load_Balancer table)
- **Connection Tracking**: https://docs.openvswitch.org/en/latest/tutorials/ovs-conntrack/

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C4 Code - Service Load Balancing (Interconnect Mode) |

<!-- code-validated: d1130b92a 2026-12-01 -->
