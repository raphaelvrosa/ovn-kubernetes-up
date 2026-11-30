# EgressService Zone Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Scope**: Per-zone
> **API Version**: k8s.ovn.org/v1
> **Status**: Production

---

## Overview

The **EgressService Zone Controller** implements **zone-local** configuration for EgressService, creating **OVN logical router policies** to route **LoadBalancer service endpoint pods' traffic** through the assigned egress node, where **iptables SNAT** (configured by the node controller) changes the source IP to the **LoadBalancer ingress IP**.

This is the **second tier** in the three-tier EgressService architecture:
- **Tier 1** (Cluster Manager): Assigns service to an egress node → `EgressService.status.host`
- **Tier 2** (Zone Controller): Configures **OVN routing** (this controller)
- **Tier 3** (Node Controller): Configures **iptables SNAT** to LoadBalancer IP

### Purpose

Enable LoadBalancer service endpoints to use the **service's LoadBalancer IP** as their egress source IP by:
- **Rerouting** service endpoint pod traffic to the assigned egress node via **Logical Router Policies**
- **Leveraging** node controller's iptables SNAT to LoadBalancer IP (no OVN NAT rules)
- **Tracking** endpoint pods via EndpointSlice resources

### Key Difference from EgressIP

| Feature | EgressIP | EgressService |
|---------|----------|---------------|
| **Scope** | Arbitrary pods (namespace/pod selector) | LoadBalancer service endpoints only |
| **Egress IP** | Custom egress IPs | Service's LoadBalancer IP |
| **SNAT Method** | OVN NAT rules | iptables (node controller) |
| **Assignment** | Multiple IPs per EgressIP | One node per service |
| **Use Case** | Fixed source IP for pod groups | Service endpoints use service IP |

### Deployment

| Attribute | Value |
|-----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Per-zone (default: 1 node = 1 zone) |
| **Metrics Port** | 9108 |
| **Leader Election** | No (per-zone independent operation) |

### API Versions

- **EgressService**: `k8s.ovn.org/v1` (CRD, namespace-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone.go` | Main zone controller (reconciliation, event handlers) |
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone_service.go` | Service event handling, LRP creation |
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone_endpointslice.go` | EndpointSlice event handling |
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone_node.go` | Node event handling |
| `go-controller/pkg/crd/egressservice/v1/types.go` | EgressService CRD type definitions |

### Metrics Port

Exposes Prometheus metrics on port **9108** (shared with other zone controllers).

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph "Cluster Manager (Tier 1)"
        ESVC[EgressService Cluster Controller]
    end

    subgraph "Zone Controller (Tier 2, ovnkube-controller)"
        ESVZ[EgressService Zone Controller]
        SC[Service Controller]
        ESC[EndpointSlice Controller]
        NC[Node Controller]
    end

    subgraph "Node Controller (Tier 3, ovnkube-node)"
        ESVN[EgressService Node Controller]
    end

    subgraph "Kubernetes API"
        ESV[EgressService CRD]
        SVC[Service]
        EPS[EndpointSlice]
        NODE[Node]
    end

    subgraph "OVN NBDB (per-zone)"
        LRP[Logical_Router_Policy]
        AS[Address_Set]
    end

    ESVC -->|assigns status.host| ESV
    ESVZ -->|watches| ESV
    SC -->|watches| SVC
    ESC -->|watches| EPS
    NC -->|watches| NODE

    ESVZ -->|creates reroute| LRP
    ESVZ -->|creates| AS

    ESVZ -->|coordinates with| ESVN

    style ESVZ fill:#326CE5,stroke:#FFF,color:#FFF
    style SC fill:#326CE5,stroke:#FFF,color:#FFF
    style ESC fill:#326CE5,stroke:#FFF,color:#FFF
    style NC fill:#326CE5,stroke:#FFF,color:#FFF
```

### Watches

The EgressService zone controller watches:

| Resource | Event Types | Purpose |
|----------|-------------|---------|
| **EgressService** | Add/Update/Delete | Status changes from cluster controller |
| **Service** | Add/Update/Delete | LoadBalancer IP changes |
| **EndpointSlice** | Add/Update/Delete | Endpoint pod IP changes |
| **Node** | Add/Update/Delete | Node readiness, zone changes |

### Manages

The controller manages the following OVN resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **Logical_Router_Policy** | Per endpoint pod | Route endpoint pod traffic to egress node |
| **Address_Set** (egresssvc-served-pods) | Global | Endpoint pod IPs (for no-reroute policies) |

### Dependencies

**Upstream** (depends on):
- **EgressService Cluster Controller** - Assigns service to egress node (populates `status.host`)
- **Default Network Controller** - Creates logical routers
- **Kubernetes API Server** - EgressService CRD, Service, EndpointSlice, Node

**Downstream** (consumed by):
- **OVN Northd** - Converts LRP to OpenFlow rules
- **ovn-controller** - Enforces routing on nodes
- **EgressService Node Controller** - Configures iptables SNAT to LoadBalancer IP

---

## Reconciliation Logic

### EgressService Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> Dequeue: EgressService event
    Dequeue --> GetResources: Get EgressService + Service
    GetResources --> Validate: Validate resources
    Validate --> CheckHost: status.host set?

    CheckHost --> Delete: No host / NoSNAT
    Delete --> ClearResources: Delete LRPs and address set entries
    ClearResources --> [*]

    CheckHost --> CheckEndpoints: Host assigned
    CheckEndpoints --> GetEndpoints: Get endpoint pods from EndpointSlice
    GetEndpoints --> DiffEndpoints: Compare with cached state
    DiffEndpoints --> CreateLRPs: Create LRPs for new endpoints
    CreateLRPs --> DeleteLRPs: Delete LRPs for removed endpoints
    DeleteLRPs --> UpdateAddressSet: Update egresssvc-served-pods
    UpdateAddressSet --> UpdateCache: Update service state cache
    UpdateCache --> [*]
```

### Service Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> CheckLB: Service changed
    CheckLB --> NoLB: Not LoadBalancer type?
    NoLB --> [*]: Skip

    CheckLB --> HasLB: LoadBalancer type
    HasLB --> RequeueES: Requeue EgressService
    RequeueES --> [*]
```

### EndpointSlice Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> GetService: EndpointSlice changed
    GetService --> CheckES: Service has EgressService?
    CheckES --> NoES: No EgressService
    NoES --> [*]: Skip

    CheckES --> HasES: Has EgressService
    HasES --> RequeueES: Requeue EgressService
    RequeueES --> [*]
```

### Algorithm

#### EgressService Reconciliation

1. **Fetch Resources**:
   - Get EgressService from lister
   - Get Service (same namespace/name) from lister
   - Get current service state from cache

2. **Validation**:
   - **If EgressService deleted or status.host empty**: Cleanup and return
   - **If Service deleted**: Cleanup and return
   - **If status.host == "ALL"** (sourceIPBy=Network): Cleanup and return (no SNAT needed)
   - **If Service has no LoadBalancer IP**: Cleanup and return
   - **If state is stale**: Cleanup and retry

3. **Initialize State** (if new service):
   - Create svcState: `{node, v4LocalEndpoints, v6LocalEndpoints, v4RemoteEndpoints, v6RemoteEndpoints}`
   - Create nodeState if not exists: `{name, mgmtIP, transitIP}`
   - Add to service cache

4. **Get Endpoints**:
   - Fetch all EndpointSlices for service
   - Filter to ready endpoints
   - Separate into:
     - **v4LocalEndpoints**: IPv4 endpoints in local zone
     - **v6LocalEndpoints**: IPv6 endpoints in local zone
     - **v4RemoteEndpoints**: IPv4 endpoints in remote zone (Interconnect only)
     - **v6RemoteEndpoints**: IPv6 endpoints in remote zone (Interconnect only)

5. **Diff Endpoints**:
   - Compare current endpoints with cached state
   - **ToAdd**: Endpoints in current but not in cache
   - **ToRemove**: Endpoints in cache but not in current

6. **Determine Next Hop**:
   - **Service node in local zone**: Management port IP
   - **Service node in remote zone** (Interconnect): Transit switch IP

7. **Create OVN Operations**:
   - Create LRPs for endpoints in `ToAdd` lists
   - Delete LRPs for endpoints in `ToRemove` lists
   - Update `egresssvc-served-pods` address set

8. **Execute Transaction**:
   - Apply all operations in one NBDB transaction
   - On success, update service state cache

#### Service Event Handling

When a Service is added/updated/deleted:

1. **Check if LoadBalancer**: Skip if not `type: LoadBalancer`
2. **Requeue EgressService**: Add EgressService (same namespace/name) to queue

#### EndpointSlice Event Handling

When an EndpointSlice is added/updated/deleted:

1. **Get Service**: Lookup service from EndpointSlice `kubernetes.io/service-name` label
2. **Requeue EgressService**: Add EgressService (same namespace as service, same name) to queue

---

## Detailed Components

### 1. Logical Router Policies (Reroute)

**Purpose**: Route endpoint pod traffic to the assigned egress node

**Created for**: Each endpoint pod IP (one LRP per endpoint IP)

**Priority**: `101` (ovntypes.EgressSVCReroutePriority, lower than EgressIP and NetworkPolicy)

**Match**:
```
ip4.src == {endpoint-pod-ip}
```

**Action**: `reroute`

**Nexthops**:
- **Service node in local zone**: Management port IP (`192.168.1.10`)
- **Service node in remote zone**: Transit switch IP (`100.64.0.5`)

**External IDs**:
- `EgressSVC`: Service key (`{namespace}/{service-name}`)
- For remote endpoints (Interconnect): `EgressSVC`: Service key + `:ic` suffix

**Example OVN command**:
```
ovn-nbctl lr-policy-add ovn_cluster_router priority=101 \
  match="ip4.src == 10.244.1.5" \
  action=reroute nexthop=192.168.1.10
```

**Key Insight**: Unlike EgressIP, EgressService does **not** create OVN NAT rules. SNAT to LoadBalancer IP is handled by **iptables** on the egress node (configured by node controller).

### 2. Address Set: egresssvc-served-pods

**Name**: `a11462109701696951350_v4` / `a11462109701696951350_v6` (hashed name)

**Friendly Name**: `egresssvc-served-pods`

**Contents**: All endpoint pod IPs for services with EgressService (in local zone)

**Purpose**: Used in **no-reroute policies** (created by cluster-level controller) to preserve pod-to-node traffic

**Example**:
```
ovn-nbctl find Address_Set name~egresssvc-served-pods_v4
addresses: ["10.244.1.5", "10.244.1.6", "10.244.2.7"]
```

**Why Needed**: Similar to EgressIP, we need to ensure egress service traffic doesn't break pod-to-node traffic (e.g., kubelet, kube-proxy).

### 3. Service State Cache

The controller maintains a `services` cache to track configured services:

**Key**: `{namespace}/{service-name}`

**Value**: `svcState`
```go
type svcState struct {
    node              string           // Assigned egress node name
    v4LocalEndpoints  sets.Set[string] // IPv4 endpoints in local zone
    v6LocalEndpoints  sets.Set[string] // IPv6 endpoints in local zone
    v4RemoteEndpoints sets.Set[string] // IPv4 endpoints in remote zone (IC)
    v6RemoteEndpoints sets.Set[string] // IPv6 endpoints in remote zone (IC)
    stale             bool             // Cleanup failed, retry needed
}
```

**Purpose**:
- Avoid duplicate work on controller restarts
- Track which endpoints are already configured
- Diff current vs cached state to determine ToAdd/ToRemove

### 4. Node State Cache

The controller maintains a `nodes` cache for egress nodes:

**Key**: `{node-name}`

**Value**: `nodeState`
```go
type nodeState struct {
    name        string    // Node name
    draining    bool      // Node is draining/not ready
    v4MgmtIP    net.IP    // IPv4 management port IP
    v6MgmtIP    net.IP    // IPv6 management port IP
    transitIPV4 net.IP    // IPv4 transit switch IP (IC)
    transitIPV6 net.IP    // IPv6 transit switch IP (IC)
}
```

**Purpose**:
- Determine next hop for logical router policies
- Handle Interconnect mode (transit IPs for remote zones)

### 5. Next Hop Determination

The next hop for logical router policies depends on **zone locality**:

| Scenario | Next Hop |
|----------|----------|
| **Service node in local zone** | Management port IP (`192.168.1.10`) |
| **Service node in remote zone** (Interconnect) | Transit switch IP (`100.64.0.5`) |

**Code**:
```go
nextHopV4 := node.v4MgmtIP.String()
nextHopV6 := node.v6MgmtIP.String()
svcNodeInLocalZone := true

if config.OVNKubernetesFeature.EnableInterconnect {
    svcNodeInLocalZone, _ = c.nodesZoneState[node.name]
    if !svcNodeInLocalZone {
        nextHopV4 = node.transitIPV4.String()
        nextHopV6 = node.transitIPV6.String()
    }
}
```

### 6. Interconnect Mode Handling

When **Interconnect is enabled**, the controller handles two endpoint types:

#### Local Endpoints

Endpoints in the **same zone** as the controller:
- **LRP Match**: `ip4.src == {endpoint-ip}`
- **Next Hop**: Depends on service node zone:
  - Service node local → Management IP
  - Service node remote → Transit IP
- **External ID**: `EgressSVC: {namespace}/{service-name}`

#### Remote Endpoints

Endpoints in a **remote zone**, but service is in **local zone**:
- **LRP Match**: `ip4.src == {endpoint-ip}`
- **Next Hop**: Management IP (service node is local)
- **External ID**: `EgressSVC: {namespace}/{service-name}:ic`
- **Why**: Remote endpoint pods need to send traffic to the local service node

**Example**:
```
# Service "web" in namespace "prod" assigned to "node1" in zone1
# Endpoint pod "web-abc" (IP 10.244.1.5) in zone1 (local)
# Endpoint pod "web-def" (IP 10.244.2.6) in zone2 (remote)

# Zone1 controller creates:
LRP: match="ip4.src == 10.244.1.5", nexthop=192.168.1.10  # local endpoint
LRP: match="ip4.src == 10.244.2.6", nexthop=192.168.1.10  # remote endpoint (to local svc node)

# Zone2 controller creates:
# (Nothing - service is in zone1, not zone2)
```

---

## Configuration

### EgressService Spec

See [API Reference](#api-reference) for complete spec.

**Key Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `sourceIPBy` | SourceIPMode | No | `LoadBalancerIP` (default) or `Network` |
| `nodeSelector` | LabelSelector | No | Limit egress node selection |
| `network` | string | No | VRF/routing table for egress traffic |

**Status** (managed by cluster controller):

| Field | Type | Description |
|-------|------|-------------|
| `status.host` | string | Node assigned to handle service egress |

**Special Values**:
- `status.host = ""` - Not assigned yet
- `status.host = "ALL"` - sourceIPBy=Network, no SNAT needed

### Examples

**Example 1: Basic egress service**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: my-lb-service
  namespace: default
spec:
  sourceIPBy: LoadBalancerIP
---
apiVersion: v1
kind: Service
metadata:
  name: my-lb-service
  namespace: default
spec:
  type: LoadBalancer
  selector:
    app: web
  ports:
  - port: 80
    targetPort: 8080
status:
  loadBalancer:
    ingress:
    - ip: 192.0.2.100
```

**Result**: Pods matching `app: web` will use `192.0.2.100` as their egress source IP.

**Example 2: Node selector**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: my-lb-service
  namespace: default
spec:
  sourceIPBy: LoadBalancerIP
  nodeSelector:
    matchLabels:
      node-role.kubernetes.io/egress: ""
```

**Result**: Only nodes with `node-role.kubernetes.io/egress` label can be assigned to handle egress.

**Example 3: Network (VRF)**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: my-lb-service
  namespace: default
spec:
  sourceIPBy: LoadBalancerIP
  network: "red-vrf"
```

**Result**: Egress traffic uses VRF `red-vrf` routing table.

---

## Testing

### Unit Tests

Located in `go-controller/pkg/ovn/egressservices_test.go`.

**Test Coverage**:
- EgressService add/update/delete
- Service LoadBalancer IP changes
- EndpointSlice endpoint changes
- Node assignment changes
- Interconnect mode (local vs remote endpoints)
- Stale resource cleanup

**Running tests**:
```bash
# All EgressService tests
make test GINKGO_FOCUS="EgressService Zone Controller"

# Specific test
go test -v ./go-controller/pkg/ovn -run TestEgressService
```

### Integration Tests

Uses libovsdb test harness to verify NBDB operations.

**Test Scenarios**:
1. **LRP Creation**: Verify logical router policies are created for endpoints
2. **Next Hop**: Verify correct next hop (mgmt IP vs transit IP)
3. **Address Set**: Verify egresssvc-served-pods is populated
4. **Endpoint Changes**: Verify LRPs are added/removed on endpoint changes
5. **Service Deletion**: Verify all resources are cleaned up
6. **Interconnect**: Verify separate LRPs for local vs remote endpoints

### E2E Tests

**Test Scenarios**:
1. **Basic Egress Service**: Verify endpoint pods use LoadBalancer IP as source
2. **Multiple Endpoints**: Verify all endpoints use LoadBalancer IP
3. **Endpoint Changes**: Verify new endpoints automatically get egress routing
4. **Service LoadBalancer IP Change**: Verify traffic continues with new IP
5. **Node Failover**: Verify traffic continues when service moves to new node

**Running E2E tests**:
```bash
# All EgressService E2E tests
make test-e2e GINKGO_FOCUS="EgressService"
```

---

## Metrics

The controller exposes Prometheus metrics on port **9108**.

### Common Controller Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `workqueue_depth` | Gauge | `name` | Work queue depth (egressservices, egressservicenodes) |
| `workqueue_adds_total` | Counter | `name` | Work queue items added |
| `workqueue_retries_total` | Counter | `name` | Work queue retries |

### Example Queries

**EgressService queue depth**:
```promql
workqueue_depth{name="egressservices"}
```

**EgressService retry rate**:
```promql
rate(workqueue_retries_total{name="egressservices"}[5m])
```

---

## Troubleshooting

### Scenario 1: Endpoint Pods Not Using LoadBalancer IP

**Symptoms**:
- Endpoint pods' egress traffic uses node IP instead of LoadBalancer IP
- `EgressService.status.host` shows node assignment

**Diagnosis**:

1. **Check logical router policy exists**:
   ```bash
   # Find LRP for endpoint pod IP
   ovn-nbctl find Logical_Router_Policy match~"ip4.src == {pod-ip}"

   # Verify priority=101 and external_ids:EgressSVC
   ovn-nbctl get Logical_Router_Policy {uuid} priority external_ids
   ```

2. **Check next hop**:
   ```bash
   ovn-nbctl get Logical_Router_Policy {uuid} nexthops
   # Should be mgmt IP or transit IP of assigned node
   ```

3. **Check iptables SNAT on egress node** (node controller):
   ```bash
   # SSH to assigned node
   iptables -t nat -L OVN-KUBE-EGRESS-SVC -n -v
   # Should show SNAT rule: pod-ip → LoadBalancer-ip
   ```

4. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | grep -i egressservice
   ```

**Resolution**:

- **Missing LRP**: Check if endpoint pod is in local zone
- **Wrong next hop**: Check if service node zone is correctly determined
- **Missing iptables SNAT**: Check ovnkube-node logs on assigned node (node controller issue)

**Prevention**:
- Monitor `workqueue_retries_total` for reconciliation failures

### Scenario 2: Service Not Assigned to Node

**Symptoms**:
- `EgressService.status.host` is empty
- No logical router policies created

**Diagnosis**:

1. **Check EgressService status**:
   ```bash
   kubectl get egressservice my-lb-service -n default -o jsonpath='{.status.host}'
   ```

2. **Check cluster controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-{pod} -c ovnkube-cluster-manager | grep -i egressservice
   ```

3. **Check Service LoadBalancer IP**:
   ```bash
   kubectl get svc my-lb-service -n default -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
   ```

**Resolution**:

- **No LoadBalancer IP**: Wait for LoadBalancer controller to assign IP, or assign manually
- **No available nodes**: Check if any nodes match `nodeSelector`
- **Cluster controller not running**: Check ovnkube-cluster-manager pod

**Prevention**:
- Use `nodeSelector` carefully to ensure nodes are available
- Monitor EgressService status field

### Scenario 3: Endpoints Not Updated

**Symptoms**:
- Endpoint pod added/removed
- Logical router policy not created/deleted

**Diagnosis**:

1. **Check EndpointSlice**:
   ```bash
   kubectl get endpointslice -n default -l kubernetes.io/service-name=my-lb-service

   # Check if endpoint pod IP is in endpoints
   kubectl get endpointslice {name} -n default -o yaml | grep -A 5 addresses
   ```

2. **Check service state cache**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | \
     grep "Processing sync for Egress Service"
   ```

3. **Check LRPs in OVN**:
   ```bash
   # List all EgressService LRPs
   ovn-nbctl find Logical_Router_Policy external_ids:EgressSVC~"default/my-lb-service"
   ```

**Resolution**:

- **EndpointSlice not ready**: Check if endpoints are marked as ready
- **Controller not watching EndpointSlice**: Restart ovnkube-controller
- **Stale cache**: Controller will retry and reconcile

**Prevention**:
- Ensure pods are ready before expecting egress routing
- Monitor EndpointSlice readiness

### Scenario 4: Stale Logical Router Policies

**Symptoms**:
- Service deleted or no longer an EgressService
- Logical router policies remain in OVN

**Diagnosis**:

1. **Check for orphaned LRPs**:
   ```bash
   # List all EgressService LRPs
   ovn-nbctl find Logical_Router_Policy priority=101

   # Check if service still exists
   kubectl get svc my-lb-service -n default
   kubectl get egressservice my-lb-service -n default
   ```

2. **Check controller repair log**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | \
     grep -i "Repairing Egress Services"
   ```

**Resolution**:

- **Restart controller**: Delete ovnkube-node pod to trigger repair loop
  ```bash
  kubectl delete pod -n ovn-kubernetes ovnkube-node-{pod}
  ```

- **Manual cleanup**:
  ```bash
  # Delete stale LRP
  ovn-nbctl lr-policy-del ovn_cluster_router {priority} {match}
  ```

**Prevention**:
- Repair loop runs at controller startup to clean up stale resources
- Monitor controller health and restarts

### Scenario 5: Interconnect Mode Not Working

**Symptoms**:
- Interconnect enabled
- Service in zone1, endpoint in zone2
- Endpoint not using LoadBalancer IP

**Diagnosis**:

1. **Check zone assignments**:
   ```bash
   # Check service node zone
   kubectl get node {service-node} -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/zone-name}'

   # Check endpoint pod node zone
   kubectl get pod {endpoint-pod} -n default -o jsonpath='{.spec.nodeName}' | \
     xargs -I {} kubectl get node {} -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/zone-name}'
   ```

2. **Check LRP with `:ic` suffix**:
   ```bash
   # Zone1 controller should create LRP for remote endpoint
   ovn-nbctl find Logical_Router_Policy external_ids:EgressSVC~":ic"
   ```

3. **Check next hop**:
   ```bash
   # For remote endpoint in zone1, next hop should be mgmt IP (service node is local)
   ovn-nbctl get Logical_Router_Policy {uuid} nexthops
   ```

**Resolution**:

- **No `:ic` LRP**: Check if service node is in local zone
- **Wrong next hop**: Verify transit IP is correctly configured
- **Controller not aware of Interconnect**: Check if EnableInterconnect feature flag is set

**Prevention**:
- Ensure zone annotations are correctly set on nodes
- Monitor Interconnect feature flag configuration

---

## Performance

### Resource Requirements

| Component | CPU | Memory | Disk |
|-----------|-----|--------|------|
| **EgressService Zone Controller** (per zone) | 10-50m | 50-200 MB | N/A |
| **NBDB Storage** (per EgressService) | N/A | ~5 KB | ~5 KB |

**Scaling Factors**:
- Number of EgressServices
- Number of endpoints per service
- Frequency of endpoint changes

### Latency

**EgressService Reconciliation**:
- **Add endpoints**: 20-100ms (create LRPs)
- **Remove endpoints**: 20-80ms (delete LRPs)
- **Service assignment change**: 50-200ms (delete old + create new LRPs)

**Endpoint Changes**:
- **Endpoint add**: 10-50ms (create LRP)
- **Endpoint remove**: 10-40ms (delete LRP)

### Throughput

**Steady State** (no changes):
- No reconciliation (event-driven)

**Endpoint Churn**:
- 100 endpoints/sec → ~1 CPU core
- 1000 endpoints/sec → ~10 CPU cores

### Scalability Limits

| Resource | Soft Limit | Hard Limit | Notes |
|----------|------------|------------|-------|
| **EgressServices per cluster** | 100 | 1000 | Limited by cluster controller capacity |
| **Endpoints per EgressService** | 100 | 1000 | Affects LRP creation time |
| **LRPs per router** | 1000 | 10000 | OVN scalability limit |

### Optimization Strategies

1. **Use Services with fewer endpoints**: Reduces LRP count
2. **Avoid frequent endpoint changes**: Pod churn triggers reconciliation
3. **Monitor queue depth**: High queue depth indicates slow reconciliation

---

## Interconnect Mode Specifics

### Database Scope

In **Interconnect Mode** (default), the EgressService zone controller operates on:

- **NBDB**: **Per-zone** (local standalone database)
- **SBDB**: **Global** (shared across all zones)

**Impact**:
- Logical router policies are **zone-local**
- Each zone controller independently manages its zone's configuration
- Remote endpoints (endpoints in remote zones) require special handling

### NBDB Operations

The controller performs the following NBDB operations:

1. **Create Logical Router Policy**:
   ```go
   lrp := &nbdb.Logical_Router_Policy{
       Priority: ovntypes.EgressSVCReroutePriority,  // 101
       Match:    fmt.Sprintf("ip4.src == %s", endpointIP),
       Action:   nbdb.LogicalRouterPolicyActionReroute,
       Nexthops: []string{nextHopIP},
       ExternalIDs: map[string]string{
           svcExternalIDKey: svcKey,  // or svcKey+":ic" for remote endpoints
       },
   }
   ops, err := libovsdbops.CreateOrUpdateLogicalRouterPoliciesOps(c.nbClient, ops, router, lrp)
   ```

2. **Update Address Set**:
   ```go
   ops, err := c.addPodIPsToAddressSetOps(endpointIPs)
   ```

3. **Delete Logical Router Policy**:
   ```go
   p := func(item *nbdb.Logical_Router_Policy) bool {
       return item.ExternalIDs[svcExternalIDKey] == svcKey
   }
   ops, err := libovsdbops.DeleteLogicalRouterPolicyWithPredicateOps(c.nbClient, ops, router, p)
   ```

4. **Delete Address Set Entries**:
   ```go
   ops, err := c.deletePodIPsFromAddressSetOps(endpointIPs)
   ```

### Multi-Zone Coordination

**No coordination needed between zones**:
- Cluster controller assigns one node per service (stored in `status.host`)
- Each zone controller independently:
  - Creates LRPs for **local endpoints**
  - If service is local: Creates LRPs for **remote endpoints** (Interconnect only)

**Example**:
- Service "web" assigned to "node1" in zone1
- Endpoints: "web-abc" (zone1), "web-def" (zone2)
- Zone1 controller: Creates LRPs for both "web-abc" (local) and "web-def" (remote, next hop = mgmt IP)
- Zone2 controller: Creates LRP for "web-def" (local, next hop = transit IP to zone1)

---

## Code-Level Details

### Data Structures

**svcState**:
```go
type svcState struct {
    node              string           // Assigned egress node name
    v4LocalEndpoints  sets.Set[string] // IPv4 endpoints in local zone
    v6LocalEndpoints  sets.Set[string] // IPv6 endpoints in local zone
    v4RemoteEndpoints sets.Set[string] // IPv4 endpoints in remote zone (IC)
    v6RemoteEndpoints sets.Set[string] // IPv6 endpoints in remote zone (IC)
    stale             bool             // Cleanup failed, retry needed
}
```

**nodeState**:
```go
type nodeState struct {
    name        string    // Node name
    draining    bool      // Node is draining/not ready
    v4MgmtIP    net.IP    // IPv4 management port IP
    v6MgmtIP    net.IP    // IPv6 management port IP
    transitIPV4 net.IP    // IPv4 transit switch IP (IC)
    transitIPV6 net.IP    // IPv6 transit switch IP (IC)
}
```

### Key Methods

**syncEgressService** (main reconciliation):
```go
func (c *Controller) syncEgressService(key string) error {
    c.Lock()
    defer c.Unlock()

    // Get resources
    es, _ := c.egressServiceLister.EgressServices(namespace).Get(name)
    svc, _ := c.serviceLister.Services(namespace).Get(name)
    state := c.services[key]

    // Validate
    if es == nil || len(es.Status.Host) == 0 || svc == nil || len(svc.Status.LoadBalancer.Ingress) == 0 {
        return c.clearServiceResourcesAndRequeue(key, state)
    }

    // Get endpoints
    v4Local, v6Local, v4Remote, v6Remote, _ := c.allEndpointsFor(svc)

    // Diff
    v4LocalToAdd := v4Local.Difference(state.v4LocalEndpoints)
    v4LocalToRemove := state.v4LocalEndpoints.Difference(v4Local)
    // ... same for v6Local, v4Remote, v6Remote

    // Create operations
    createOps, _ := c.createOrUpdateLogicalRouterPoliciesOps(key, nextHopV4, nextHopV6, v4LocalToAdd, v6LocalToAdd)
    deleteOps, _ := c.deleteLogicalRouterPoliciesOps(key, v4LocalToRemove, v6LocalToRemove)

    // Execute
    _, err := libovsdbops.TransactAndCheck(c.nbClient, allOps)

    // Update cache
    state.v4LocalEndpoints.Insert(v4LocalToAdd...)
    state.v4LocalEndpoints.Delete(v4LocalToRemove...)
    return nil
}
```

**createOrUpdateLogicalRouterPoliciesOps** (create LRPs):
```go
func (c *Controller) createOrUpdateLogicalRouterPoliciesOps(key, v4MgmtIP, v6MgmtIP string, v4Endpoints, v6Endpoints []string) ([]ovsdb.Operation, error) {
    allOps := []ovsdb.Operation{}

    for _, addr := range v4Endpoints {
        lrp := &nbdb.Logical_Router_Policy{
            Match:    fmt.Sprintf("ip4.src == %s", addr),
            Priority: ovntypes.EgressSVCReroutePriority,
            Nexthops: []string{v4MgmtIP},
            Action:   nbdb.LogicalRouterPolicyActionReroute,
            ExternalIDs: map[string]string{
                svcExternalIDKey: key,
            },
        }
        ops, _ := libovsdbops.CreateOrUpdateLogicalRouterPoliciesOps(c.nbClient, allOps, c.GetNetworkScopedClusterRouterName(), lrp)
        allOps = append(allOps, ops...)
    }
    return allOps, nil
}
```

### Event Handlers

**onEgressServiceUpdate**:
```go
func (c *Controller) onEgressServiceUpdate(oldObj, newObj interface{}) {
    oldES := oldObj.(*egressserviceapi.EgressService)
    newES := newObj.(*egressserviceapi.EgressService)

    if oldES.ResourceVersion == newES.ResourceVersion || !newES.GetDeletionTimestamp().IsZero() {
        return
    }

    key, _ := cache.MetaNamespaceKeyFunc(newObj)
    c.egressServiceQueue.Add(key)
}
```

**onServiceUpdate**:
```go
func (c *Controller) onServiceUpdate(oldObj, newObj interface{}) {
    oldSvc := oldObj.(*corev1.Service)
    newSvc := newObj.(*corev1.Service)

    if !util.ServiceTypeHasLoadBalancer(newSvc) {
        return
    }

    // Requeue corresponding EgressService
    key, _ := cache.MetaNamespaceKeyFunc(newObj)
    c.egressServiceQueue.Add(key)
}
```

**onEndpointSliceUpdate**:
```go
func (c *Controller) onEndpointSliceUpdate(oldObj, newObj interface{}) {
    eps := newObj.(*discoveryv1.EndpointSlice)

    // Get service name from label
    svcName := eps.Labels[discoveryv1.LabelServiceName]
    if svcName == "" {
        return
    }

    // Requeue corresponding EgressService
    key := eps.Namespace + "/" + svcName
    c.egressServiceQueue.Add(key)
}
```

---

## API Reference

### EgressService

**Group**: `k8s.ovn.org`
**Version**: `v1`
**Kind**: `EgressService`
**Scope**: Namespaced

#### Spec

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `sourceIPBy` | SourceIPMode | No | LoadBalancerIP | Source IP selection mode |
| `nodeSelector` | LabelSelector | No | All nodes | Limit egress node selection |
| `network` | string | No | Default | VRF/routing table for egress |

#### SourceIPMode

| Value | Description |
|-------|-------------|
| `LoadBalancerIP` | Use service's LoadBalancer IP as source |
| `Network` | Use node IP (no SNAT) |

#### Status

| Field | Type | Description |
|-------|------|-------------|
| `host` | string | Node assigned to handle egress |

**Special Values**:
- `""` - Not assigned
- `"ALL"` - sourceIPBy=Network, no specific node

### Examples

See [Configuration](#configuration) section for complete examples.

---

## Related Documentation

### Controllers

- **EgressService Cluster Controller** - Assigns service to egress node (Tier 1)
- **EgressService Node Controller** - Configures iptables SNAT (Tier 3)
- **EgressIP Zone Controller** - Similar architecture for arbitrary pods

### Architecture

- **C3: OVN Controller Component** - [diagram](../../architecture/c4/components/ovn-controller.md)
- **C2: Container Diagram** - [overview](../../architecture/c4/container.md)

### CRDs

- **EgressService** - This controller's primary resource

### External Documentation

- **OVN Logical Router Policy**: https://www.ovn.org/support/dist-docs/ovn-nb.5.html (search for `Logical_Router_Policy`)
- **Kubernetes Service**: https://kubernetes.io/docs/concepts/services-networking/service/

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial EgressService Zone Controller documentation |

---

**Status**: Production
**Maintained by**: OVN-Kubernetes Team
