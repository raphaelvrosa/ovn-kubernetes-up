# EgressService Zone Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Scope**: Per-zone
> **API Version**: k8s.ovn.org/v1
> **Status**: Production

---

## Overview

The **EgressService Zone Controller** implements **zone-local** configuration for EgressService, creating **OVN logical router policies** to route **LoadBalancer service endpoint pods' traffic** to the management port of the assigned egress node, where **nftables SNAT** (configured by the EgressService controller in ovnkube-node) changes the source IP to the **LoadBalancer ingress IP**. It only handles the default network and only runs when `--enable-egress-service` is set.

This is the **second tier** in the three-tier EgressService architecture:
- **Tier 1** (Cluster Manager): Assigns service to an egress node → `EgressService.status.host`, and labels that node `egress-service.k8s.ovn.org/<svc-namespace>-<svc-name>: ""`
- **Tier 2** (Zone Controller): Configures **OVN routing** (this controller)
- **Tier 3** (Node Controller): Configures **nftables SNAT** to LoadBalancer IP and, when `spec.network` is set, `ip rule` entries on the host

### Purpose

Enable LoadBalancer service endpoints to use the **service's LoadBalancer IP** as their egress source IP by:
- **Rerouting** service endpoint pod traffic to the assigned egress node via **Logical Router Policies**
- **Leveraging** node controller's nftables SNAT to LoadBalancer IP (no OVN NAT rules)
- **Tracking** endpoint pods via EndpointSlice resources, validated against the pods in the Service's namespace

### Key Difference from EgressIP

| Feature | EgressIP | EgressService |
|---------|----------|---------------|
| **Scope** | Arbitrary pods (namespace/pod selector) | LoadBalancer service endpoints only |
| **Egress IP** | Custom egress IPs | Service's LoadBalancer IP |
| **SNAT Method** | OVN NAT rules | nftables (node controller) |
| **Assignment** | Multiple IPs per EgressIP | One node per service |
| **Use Case** | Fixed source IP for pod groups | Service endpoints use service IP |

### Deployment

| Attribute | Value |
|-----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Per-zone (1 node = 1 zone), default network only |
| **Enabled by** | `--enable-egress-service` (`enable-egress-service` in the `[ovnkubernetesfeature]` config section) |
| **Leader Election** | No (per-zone independent operation) |

### API Versions

- **EgressService**: `k8s.ovn.org/v1` (CRD, namespace-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone.go` | Main zone controller (`NewController`, `Run`, `repair`, `syncEgressService`) |
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone_service.go` | Service event handling, endpoint collection, LRP and address set ops |
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone_endpointslice.go` | EndpointSlice event handling |
| `go-controller/pkg/ovn/controller/egressservice/egressservice_zone_node.go` | Node event handling (`syncNode`, `nodeStateFor`) |
| `go-controller/pkg/crd/egressservice/v1/types.go` | EgressService CRD type definitions |

The controller is created by `InitEgressServiceZoneController` in `go-controller/pkg/ovn/ovn.go` and started from the default network controller with one worker per queue.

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
        SC[Service handlers]
        ESC[EndpointSlice handlers]
        NC[Node handlers + node queue]
        PC[Pod handler]
    end

    subgraph "Node Controller (Tier 3, ovnkube-node)"
        ESVN[EgressService Node Controller]
    end

    subgraph "Kubernetes API"
        ESV[EgressService CRD]
        SVC[Service]
        EPS[EndpointSlice]
        NODE[Node]
        POD[Pod]
    end

    subgraph "OVN NBDB (per-zone)"
        LRP[Logical_Router_Policy]
        AS[Address_Set]
    end

    ESVC -->|assigns status.host| ESV
    ESVC -->|labels egress node| NODE
    ESVZ -->|watches| ESV
    SC -->|watches| SVC
    ESC -->|watches| EPS
    NC -->|watches| NODE
    PC -->|watches| POD

    ESVZ -->|creates reroute| LRP
    ESVZ -->|updates| AS

    ESVN -->|watches| ESV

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
| **Service** | Add/Update/Delete | LoadBalancer services that have an EgressService of the same name |
| **EndpointSlice** | Add/Update/Delete | Endpoint changes; default-network slices only, and the service is queued only if it is already in the controller's `services` cache |
| **Pod** | Add/Update/Delete | Pod IP/node ownership changes that validate or invalidate endpoint addresses (`util.EgressServicePodEventHandler`) |
| **Node** | Add/Update/Delete | Node readiness, label and `k8s.ovn.org/host-cidrs` changes (separate `egressservicenodes` queue) |

### Manages

The controller manages the following OVN resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **Logical_Router_Policy** (priority 101) | Per endpoint pod IP, on `ovn_cluster_router` | Reroute endpoint pod traffic to the egress node |
| **Address_Set** (egresssvc-served-pods) | One per zone and IP family | Local endpoint pod IPs (referenced by the no-reroute policies) |

When the EgressIP feature is disabled, this controller also installs the shared priority-102 "no reroute" policies (`InitClusterEgressPolicies`, `ensureDefaultNoRerouteNodePolicies`) and the default route to external on the cluster router (`CreateDefaultRouteToExternal`). When EgressIP is enabled those are owned by the EgressIP controller and this controller is given no-op functions.

### Dependencies

**Upstream** (depends on):
- **EgressService Cluster Controller** - Assigns service to egress node (populates `status.host`)
- **Default Network Controller** - Creates logical routers
- **Kubernetes API Server** - EgressService CRD, Service, EndpointSlice, Node

**Downstream** (consumed by):
- **OVN Northd** - Converts LRP to OpenFlow rules
- **ovn-controller** - Enforces routing on nodes
- **EgressService Node Controller** - Configures nftables SNAT to LoadBalancer IP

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

    CheckLB --> CheckES: LoadBalancer type
    CheckES --> NoES: No EgressService with the same namespace/name
    NoES --> [*]: Skip
    CheckES --> RequeueES: EgressService exists
    RequeueES --> [*]
```

### EndpointSlice Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> GetService: EndpointSlice changed
    GetService --> CheckES: Service key in the services cache?
    CheckES --> NoES: Not cached
    NoES --> [*]: Skip

    CheckES --> HasES: Cached egress service
    HasES --> RequeueES: Requeue EgressService
    RequeueES --> [*]
```

### Algorithm

#### EgressService Reconciliation

1. **Fetch Resources**:
   - Get EgressService from lister
   - Get Service (same namespace/name) from lister
   - Get current service state from cache

2. **Validation** (in this order; "cleanup" is `clearServiceResourcesAndRequeue` and is skipped when nothing is cached for the service):
   - **If EgressService deleted or status.host empty**: Cleanup and return
   - **If Service deleted**: Cleanup and return
   - **If status.host == "ALL"** (sourceIPBy=Network): Cleanup and return (no reroute needed)
   - **If state is stale**: Cleanup and requeue
   - **If Service has no LoadBalancer ingress IP**: Cleanup and return
   - **If the service has no eligible endpoints** and is cached: Cleanup and return
   - After the state is initialized: **if the cached node differs from status.host**, or **the node is unknown or draining**: Cleanup and requeue

3. **Initialize State** (if new service):
   - Create svcState: `{node, v4LocalEndpoints, v6LocalEndpoints, v4RemoteEndpoints, v6RemoteEndpoints}`
   - Create nodeState if not exists: `{name, mgmtIP, transitIP}`
   - Add to service cache

4. **Get Endpoints**:
   - Fetch all EndpointSlices for service (`allEndpointsFor`); FQDN slices are skipped
   - Keep an address only if the endpoint has a `nodeName`, the address is the status IP of a non-host-network pod in the Service's namespace scheduled on that same node (`util.EgressServicePodIPs`), and it is not a host endpoint. Endpoint readiness is not considered.
   - Separate into:
     - **v4LocalEndpoints**: IPv4 endpoints in local zone
     - **v6LocalEndpoints**: IPv6 endpoints in local zone
     - **v4RemoteEndpoints**: IPv4 endpoints in remote zones
     - **v6RemoteEndpoints**: IPv6 endpoints in remote zones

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
   - If the service node is in the local zone, create LRPs (external ID key suffixed with `:ic`) for remote endpoints in `ToAdd`
   - Add/remove **local** endpoint IPs in the `egresssvc-served-pods` address set

8. **Execute Transaction**:
   - Apply all operations in one NBDB transaction
   - On success, update service state cache

#### Service Event Handling

When a Service is added/updated/deleted:

1. **Check if LoadBalancer**: Skip if not `type: LoadBalancer` (on add, also skip if it has no ingress IP yet; on update, skip only if neither old nor new is a LoadBalancer)
2. **Check EgressService**: Skip if no EgressService with the same namespace/name exists
3. **Requeue EgressService**: Add the key (same namespace/name) to queue

#### EndpointSlice Event Handling

When an EndpointSlice is added/updated/deleted:

1. **Get Service key**: From the EndpointSlice `kubernetes.io/service-name` label (`services.GetServiceKeyFromEndpointSliceForDefaultNetwork`)
2. **Check cache**: Skip if the key is not in the controller's `services` cache (not an egress service, or not reconciled yet)
3. **Requeue EgressService**: Add the key to queue

#### Node Event Handling

`syncNode` runs for every node add/delete and for updates that change readiness, labels or host CIDRs:

1. Record whether the node is in the local zone (`nodesZoneState`); remove the entry if the node is gone
2. Ensure the cluster node IPs address set and the node no-reroute policies (no-op when EgressIP owns them)
3. If the node is gone or not Ready and hosts egress services: mark it draining, clear every service configured on it and drop it from the `nodes` cache
4. If the node is Ready and local, ensure the default route to external (no-op when EgressIP owns it)
5. If the node is Ready but not in the `nodes` cache, requeue the services whose state points at it

---

## Detailed Components

### 1. Logical Router Policies (Reroute)

**Purpose**: Route endpoint pod traffic to the assigned egress node

**Created for**: Each endpoint pod IP (one LRP per endpoint IP)

**Priority**: `101` (`ovntypes.EgressSVCReroutePriority`). It sits between the shared no-reroute policies (`DefaultNoRereoutePriority`, 102) and the EgressIP reroute policies (`EgressIPReroutePriority`, 100), so an egress service takes precedence over EgressIP for the same pod.

**Router**: the default network cluster router (`ovn_cluster_router`)

**Match**:
```
ip4.src == {endpoint-pod-ip}
ip6.src == {endpoint-pod-ip}
```

**Action**: `reroute`

**Nexthops** (exactly one per policy):
- **Service node in local zone**: The node's management port IP (the `.2` address of the node's host subnet, e.g. `10.244.1.2`)
- **Service node in remote zone**: The node's transit switch port IP (from the `k8s.ovn.org/node-transit-switch-port-ifaddr` annotation, e.g. `100.88.0.3`)

**External IDs**:
- `EgressSVC`: Service key (`{namespace}/{service-name}`)
- For remote endpoints (Interconnect): `EgressSVC`: Service key + `:ic` suffix

**Equivalent OVN command**:
```
ovn-nbctl lr-policy-add ovn_cluster_router 101 "ip4.src == 10.244.1.5" reroute 10.244.1.2
```

**Key Insight**: Unlike EgressIP, EgressService does **not** create OVN NAT rules. SNAT to LoadBalancer IP is handled by **nftables** on the egress node (configured by node controller).

### 2. Address Set: egresssvc-served-pods

**Name**: The NBDB `name` column is a hash of the DB object IDs; the readable name `egresssvc-served-pods` (`EgressServiceServedPodsAddrSetName`) is stored in `external_ids`.

**DB IDs** (`GetEgressServiceAddrSetDbIDs`, type `AddressSetEgressService`): `k8s.ovn.org/owner-type=EgressService`, `k8s.ovn.org/owner-controller=default-network-controller`, `k8s.ovn.org/name=egresssvc-served-pods`, plus `ip-family`.

**Contents**: Endpoint pod IPs local to the zone, for services with a configured EgressService

**Purpose**: Referenced by the priority-102 **node no-reroute policy** (`ensureDefaultNoRerouteNodePolicies`, in ovnkube-controller), whose match is `(ip4.src == $<egressip-served-pods> || ip4.src == $<egresssvc-served-pods>) && ip4.dst == $<cluster node IPs>`.

**Example**:
```
ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=egresssvc-served-pods
```

**Why Needed**: Similar to EgressIP, the reroute must not capture traffic from served pods to node IPs.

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
- Track which endpoints are already configured
- Diff current vs cached state to determine ToAdd/ToRemove

The cache is in memory only. On startup `repair` rebuilds it from the listers and the existing priority-101 policies, deleting policies that no longer match a valid service, endpoint or next hop.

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
| **Service node in local zone** | Management port IP (e.g. `10.244.1.2`) |
| **Service node in remote zone** (Interconnect) | Transit switch port IP (e.g. `100.88.0.3`) |

**Code**:
```go
nextHopV4 := node.v4MgmtIP.String()
nextHopV6 := node.v6MgmtIP.String()
svcNodeInLocalZone, zoneKnown := c.nodesZoneState[node.name]
if !zoneKnown {
    return fmt.Errorf("failed to verify whether the svc node %s is in the local zone", node.name)
}
if !svcNodeInLocalZone {
    nextHopV4 = node.transitIPV4.String()
    nextHopV6 = node.transitIPV6.String()
}
```

A node is local when its name equals the zone name the controller was created with (`isNodeInLocalZone`).

### 6. Interconnect Mode Handling

The controller handles two endpoint types:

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
LRP: match="ip4.src == 10.244.1.5", nexthop=<node1 mgmt IP>  # local endpoint, EgressSVC=prod/web
LRP: match="ip4.src == 10.244.2.6", nexthop=<node1 mgmt IP>  # remote endpoint, EgressSVC=prod/web:ic

# Zone2 controller creates:
LRP: match="ip4.src == 10.244.2.6", nexthop=<node1 transit IP>  # its local endpoint, EgressSVC=prod/web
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
| `network` | string | No | VRF/routing table for egress traffic (implemented by ovnkube-node with `ip rule` entries, not by this controller) |

`sourceIPBy: Network` is only supported in local gateway mode: in shared gateway mode the cluster manager logs an error and leaves `status.host` empty. The `network` field relies on host routing (`ip rule` lookups created by ovnkube-node), which pod egress traffic bypasses in shared gateway mode.

The feature is enabled with `--enable-egress-service` (`enable-egress-service` under `[ovnkubernetesfeature]`); there are no other EgressService-specific flags.

**Status** (managed by cluster controller):

| Field | Type | Description |
|-------|------|-------------|
| `status.host` | string | Node assigned to handle service egress |

**Special Values**:
- `status.host = ""` - Not assigned yet
- `status.host = "ALL"` - sourceIPBy=Network, no reroute policies and no LoadBalancer SNAT (`ovntypes.EgressServiceNoSNATHost`)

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

**Result**: The pods backing the service's endpoints will use `192.0.2.100` as their egress source IP for traffic leaving the cluster.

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

**Result**: ovnkube-node on the egress host adds `ip rule` entries so the endpoints' egress traffic uses the `red-vrf` routing table. The zone controller's logical router policies are the same as in Example 1.

---

## Testing

### Unit Tests

Located in `go-controller/pkg/ovn/egressservices_test.go`.

The Ginkgo suite is `OVN Egress Service Operations`. It runs the controller against the libovsdb test harness and asserts on the resulting NBDB contents (logical router policies, next hops, address set), including interconnect cases with local and remote nodes. The startup repair specs are disabled (`XContext`).

**Running tests** (from `go-controller/`):
```bash
PKGS=./pkg/ovn hack/test-go.sh focus "OVN Egress Service Operations"
```

### E2E Tests

Located in `test/e2e/egress_services.go` (`Describe("EgressService", feature.EgressService, ...)`).

**Test Tables**:
1. Namespace ownership of manually managed EndpointSlices
2. Pods' egress is SNATed to the LB's ingress IP, without and with node selectors
3. `[LGW]` Pods' egress uses the node's IP when setting `Network` without SNAT
4. Egress service SNAT against host-networked pods
5. Egress service has higher priority than EgressIP when not assigned to the same node
6. A node with a local endpoint is selected when `externalTrafficPolicy: Local`
7. `[LGW]` Ingress reply traffic uses the `Network`
8. Backend pods on the egress host retain ClusterIP connectivity
9. `[LGW]` Multiple networks with external clients sharing an IP

---

## Metrics

The controller has no EgressService-specific metrics. Its two work queues are named (`egressservices`, `egressservicenodes`). The client-go work queue metrics are registered with the `ovnkube_controller_workqueue_` prefix (`go-controller/pkg/metrics/workqueue.go`), and only when scale metrics are enabled (`--metrics-enable-scale`, helm value `global.enableMetricsScale`). They are served on the ovnkube-controller metrics endpoint (`--metrics-bind-address`).

### Common Controller Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_controller_workqueue_depth` | Gauge | `name` | Work queue depth (egressservices, egressservicenodes) |
| `ovnkube_controller_workqueue_adds_total` | Counter | `name` | Work queue items added |
| `ovnkube_controller_workqueue_retries_total` | Counter | `name` | Work queue retries |

### Example Queries

**EgressService queue depth**:
```promql
ovnkube_controller_workqueue_depth{name="egressservices"}
```

**EgressService retry rate**:
```promql
rate(ovnkube_controller_workqueue_retries_total{name="egressservices"}[5m])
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
   # Run ovn-nbctl in the nb-ovsdb container of the ovnkube-node pod on the endpoint pod's node
   # Find LRP for endpoint pod IP
   ovn-nbctl find Logical_Router_Policy priority=101 match="\"ip4.src == {pod-ip}\""

   # Verify priority=101 and external_ids:EgressSVC
   ovn-nbctl get Logical_Router_Policy {uuid} priority external_ids
   ```

2. **Check next hop**:
   ```bash
   ovn-nbctl get Logical_Router_Policy {uuid} nexthops
   # Should be mgmt IP or transit IP of assigned node
   ```

3. **Check nftables SNAT on egress node** (node controller):
   ```bash
   # On the assigned node
   nft list chain inet ovn-kubernetes egress-services
   nft list map inet ovn-kubernetes egress-service-snat-v4
   # The map should contain an element: pod-ip : LoadBalancer-ip
   ```

4. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-{pod} -c ovnkube-controller | grep -i egressservice
   ```

**Resolution**:

- **Missing LRP**: Check if endpoint pod is in local zone
- **Wrong next hop**: Check if service node zone is correctly determined
- **Missing nftables SNAT**: Check the ovnkube-controller container logs of the ovnkube-node pod on the assigned node (node controller issue)

**Prevention**:
- Monitor `ovnkube_controller_workqueue_retries_total` (requires `--metrics-enable-scale`) for reconciliation failures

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
- **`sourceIPBy: Network` in shared gateway mode**: Not supported; the cluster manager leaves the host empty
- **Cluster controller not running**: Check the ovnkube-control-plane pod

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
   ovn-nbctl find Logical_Router_Policy external_ids:EgressSVC="default/my-lb-service"
   ```

**Resolution**:

- **Endpoint ignored**: The endpoint must set `nodeName`, and its address must be the status IP of a non-host-network pod in the Service's namespace scheduled on that node
- **Service not in cache**: EndpointSlice events are only acted on for services already reconciled as egress services; check `status.host` and the Service's ingress IP
- **Failed sync**: A key is retried up to 10 times with rate limiting, then dropped until the next event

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
  ovn-nbctl lr-policy-del ovn_cluster_router 101 "ip4.src == {pod-ip}"
  ```

**Prevention**:
- `repair` runs once at controller startup to clean up stale priority-101 policies and reset the address set

### Scenario 5: Interconnect Mode Not Working

**Symptoms**:
- Interconnect enabled
- Service in zone1, endpoint in zone2
- Endpoint not using LoadBalancer IP

**Diagnosis**:

1. **Check node placement** (each node is its own zone; the controller treats a node as local when its name equals its own zone name):
   ```bash
   # Service node
   kubectl get egressservice my-lb-service -n default -o jsonpath='{.status.host}'

   # Endpoint pod node
   kubectl get pod {endpoint-pod} -n default -o jsonpath='{.spec.nodeName}'

   # Transit switch port address of the service node (next hop used by remote zones)
   kubectl get node {service-node} -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-transit-switch-port-ifaddr}'
   ```

2. **Check LRP with `:ic` suffix**:
   ```bash
   # In the service node's zone: LRP for the remote endpoint
   ovn-nbctl find Logical_Router_Policy external_ids:EgressSVC="default/my-lb-service\:ic"
   ```

3. **Check next hop**:
   ```bash
   # In the service node's zone the next hop is its mgmt IP;
   # in the endpoint's zone the next hop is the service node's transit switch port IP
   ovn-nbctl get Logical_Router_Policy {uuid} nexthops
   ```

**Resolution**:

- **No `:ic` LRP**: It is only created in the zone of the service node
- **Wrong next hop**: Verify the `k8s.ovn.org/node-transit-switch-port-ifaddr` annotation on the service node

---

## Interconnect Mode Specifics

### Database Scope

The EgressService zone controller only writes to its zone's NBDB:

- **NBDB**: **Per-zone** (local standalone database)
- **SBDB**: **Per-zone** as well; the controller does not use it

**Impact**:
- Logical router policies are **zone-local**
- Each zone controller independently manages its zone's configuration
- Remote endpoints (endpoints in remote zones) require special handling

### NBDB Operations

The controller performs the following NBDB operations:

1. **Create Logical Router Policy**:
   ```go
   lrp := &nbdb.LogicalRouterPolicy{
       Match:    fmt.Sprintf("ip4.src == %s", addr),
       Priority: ovntypes.EgressSVCReroutePriority,  // 101
       Nexthops: []string{v4MgmtIP},
       Action:   nbdb.LogicalRouterPolicyActionReroute,
       ExternalIDs: map[string]string{
           svcExternalIDKey: key,  // key+":ic" for remote endpoints
       },
   }
   // p matches an existing policy with the same match, priority and service key
   allOps, err = libovsdbops.CreateOrUpdateLogicalRouterPolicyWithPredicateOps(c.nbClient, allOps, c.GetNetworkScopedClusterRouterName(), lrp, p)
   ```

2. **Update Address Set**:
   ```go
   createOps, err = c.addPodIPsToAddressSetOps(createIPAddressStringSlice(v4LocalToAdd, v6LocalToAdd))
   ```

3. **Delete Logical Router Policy**:
   ```go
   p := func(item *nbdb.LogicalRouterPolicy) bool {
       return item.Match == match && item.Priority == ovntypes.EgressSVCReroutePriority && item.ExternalIDs[svcExternalIDKey] == key
   }
   allOps, err = libovsdbops.DeleteLogicalRouterPolicyWithPredicateOps(c.nbClient, allOps, c.GetNetworkScopedClusterRouterName(), p)
   ```

4. **Delete Address Set Entries**:
   ```go
   deleteOps, err = c.deletePodIPsFromAddressSetOps(createIPAddressStringSlice(v4LocalToRemove, v6LocalToRemove))
   ```

### Multi-Zone Coordination

**No coordination needed between zones**:
- Cluster controller assigns one node per service (stored in `status.host`)
- Each zone controller independently:
  - Creates LRPs for **local endpoints**
  - If service is local: Creates LRPs for **remote endpoints**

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

**syncEgressService** (main reconciliation, abbreviated):
```go
func (c *Controller) syncEgressService(key string) error {
    c.Lock()
    defer c.Unlock()

    // ... fetch es and svc from the listers (NotFound is tolerated)
    state := c.services[key]

    // ... clearServiceResourcesAndRequeue (or return nil if state == nil) when:
    //     es is nil or has no host, svc is nil, host == "ALL",
    //     state is stale, svc has no ingress IP

    v4LocalEndpoints, v6LocalEndpoints, v4RemoteEndpoints, v6RemoteEndpoints, err := c.allEndpointsFor(svc)
    if err != nil {
        return err
    }

    // ... clear when there are no endpoints; create svcState/nodeState if new;
    //     clear when state.node != es.Status.Host or the node is missing/draining

    v4LocalToAdd := v4LocalEndpoints.Difference(state.v4LocalEndpoints).UnsortedList()
    v4LocalToRemove := state.v4LocalEndpoints.Difference(v4LocalEndpoints).UnsortedList()
    // ... same for v6Local, v4Remote, v6Remote

    // ... pick nextHopV4/nextHopV6: mgmt IP if the service node is local, transit IP otherwise

    allOps := []ovsdb.Operation{}
    createOps, err := c.createOrUpdateLogicalRouterPoliciesOps(key, nextHopV4, nextHopV6, v4LocalToAdd, v6LocalToAdd)
    // ... ":ic" policies for remote endpoints when the service node is local
    // ... addPodIPsToAddressSetOps for local endpoints
    deleteOps, err := c.deleteLogicalRouterPoliciesOps(key, v4LocalToRemove, v6LocalToRemove)
    // ... delete ":ic" policies for removed remote endpoints
    // ... deletePodIPsFromAddressSetOps for removed local endpoints

    if _, err := libovsdbops.TransactAndCheck(c.nbClient, allOps); err != nil {
        return fmt.Errorf("failed to update router policies for %s, err: %v", key, err)
    }

    state.v4LocalEndpoints.Insert(v4LocalToAdd...)
    state.v4LocalEndpoints.Delete(v4LocalToRemove...)
    // ... same for the other three sets
    return nil
}
```

**createOrUpdateLogicalRouterPoliciesOps** (create LRPs):
```go
func (c *Controller) createOrUpdateLogicalRouterPoliciesOps(key, v4MgmtIP, v6MgmtIP string, v4Endpoints, v6Endpoints []string) ([]ovsdb.Operation, error) {
    allOps := []ovsdb.Operation{}
    var err error

    for _, addr := range v4Endpoints {
        lrp := &nbdb.LogicalRouterPolicy{
            Match:    fmt.Sprintf("ip4.src == %s", addr),
            Priority: ovntypes.EgressSVCReroutePriority,
            Nexthops: []string{v4MgmtIP},
            Action:   nbdb.LogicalRouterPolicyActionReroute,
            ExternalIDs: map[string]string{
                svcExternalIDKey: key,
            },
        }
        p := func(item *nbdb.LogicalRouterPolicy) bool {
            return item.Match == lrp.Match && item.Priority == lrp.Priority && item.ExternalIDs[svcExternalIDKey] == key
        }
        allOps, err = libovsdbops.CreateOrUpdateLogicalRouterPolicyWithPredicateOps(c.nbClient, allOps, c.GetNetworkScopedClusterRouterName(), lrp, p)
        if err != nil {
            return nil, err
        }
    }
    // ... same for v6Endpoints with "ip6.src" and v6MgmtIP
    return allOps, nil
}
```

### Event Handlers

**onEgressServiceUpdate**:
```go
func (c *Controller) onEgressServiceUpdate(oldObj, newObj interface{}) {
    oldEQ := oldObj.(*egressserviceapi.EgressService)
    newEQ := newObj.(*egressserviceapi.EgressService)

    if oldEQ.ResourceVersion == newEQ.ResourceVersion ||
        !newEQ.GetDeletionTimestamp().IsZero() {
        return
    }

    key, err := cache.MetaNamespaceKeyFunc(newObj)
    if err == nil {
        c.egressServiceQueue.Add(key)
    }
}
```

**onServiceUpdate** (abbreviated):
```go
func (c *Controller) onServiceUpdate(oldObj, newObj interface{}) {
    oldService := oldObj.(*corev1.Service)
    newService := newObj.(*corev1.Service)

    // ... skip resyncs and objects marked for deletion

    // We only care about LoadBalancer service updates that enable/disable egress service functionality
    if !util.ServiceTypeHasLoadBalancer(oldService) && !util.ServiceTypeHasLoadBalancer(newService) {
        return
    }

    // ... compute key; return without queueing if no EgressService
    //     with the same namespace/name exists
    c.egressServiceQueue.Add(key)
}
```

**queueServiceForEndpointSlice** (called by the EndpointSlice add/update/delete handlers, abbreviated):
```go
func (c *Controller) queueServiceForEndpointSlice(endpointSlice *discovery.EndpointSlice) {
    key, err := services.GetServiceKeyFromEndpointSliceForDefaultNetwork(endpointSlice)
    if err != nil {
        // ... log and return
    }

    c.Lock()
    defer c.Unlock()

    _, cached := c.services[key]
    if !cached {
        return // we queue a service only if it's in the local caches
    }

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
| `network` | string | No | Host default routing | VRF/routing table for egress and ingress replies |

#### SourceIPMode

| Value | Description |
|-------|-------------|
| `LoadBalancerIP` | Use service's LoadBalancer IP as source |
| `Network` | Source IP is set by the outgoing interface of the `network` (existing masquerade rules, typically the node IP); no LoadBalancer SNAT. Local gateway mode only |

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
- **EgressService Node Controller** - Configures nftables SNAT and ip rules (Tier 3)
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

<!-- code-validated: d1130b92a 2026-12-02 -->
