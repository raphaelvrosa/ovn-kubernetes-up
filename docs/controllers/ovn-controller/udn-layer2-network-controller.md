# Layer2 UDN Network Controller

> **Status**: Complete
> **Last Updated**: 2026-04-29
> **Author**: Documentation Team  
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Manages Layer2 topology for User Defined Networks (UDN) by creating and maintaining OVN logical switches, gateway routers, load balancers, and network policies for secondary networks with Layer2 connectivity semantics.

**Deployment**:
- **Component**: ovnkube-controller
- **Replicas**: 1 per node (DaemonSet)
- **Scope**: Per-zone (creates resources in local NBDB)
- **Network Type**: Secondary network (User Defined Network)
- **Topology**: Layer2 (flat network, single broadcast domain)

**API Versions**:
- k8s.ovn.org/v1 (UserDefinedNetwork)
- k8s.cni.cncf.io/v1 (NetworkAttachmentDefinition)

**Source Files**:
- Primary: `go-controller/pkg/ovn/layer2_user_defined_network_controller.go:1-1541`
- Base Implementation: `go-controller/pkg/ovn/base_network_controller_user_defined.go:1-1052`
- Base Layer2: `go-controller/pkg/ovn/base_secondary_layer2_network_controller.go`
- Event Handlers: Embedded in `layer2_user_defined_network_controller.go:46-297`
- Controller Manager: `go-controller/pkg/controllermanager/controller_manager.go:87-88`

**Metrics Endpoint**: `:9108/metrics`

**Feature Flags**: 
- `--enable-multi-network` (required)
- `--enable-network-segmentation` (for primary UDNs)
- `--enable-dynamic-udn-allocation` (optional, for dynamic network assignment)

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["Layer2 UDN Network Controller"]
        direction TB
        Main[Main Controller]
        NodeMgr[Node Manager]
        PodMgr[Pod Manager]
        SvcMgr[Service Manager]
        PolicyMgr[Network Policy Manager]
        GWMgr[Gateway Manager]
        LSMgr[Logical Switch Manager]
        LBMgr[Load Balancer Manager]
        ASMgr[Address Set Manager]

        Main --> NodeMgr
        Main --> PodMgr
        Main --> SvcMgr
        Main --> PolicyMgr
        Main --> GWMgr
        Main --> LSMgr
        Main --> LBMgr
        Main --> ASMgr
    end

    subgraph K8sResources["Kubernetes Resources"]
        NAD[NetworkAttachmentDefinition]
        UDN[UserDefinedNetwork CRD]
        Pods[Pods]
        Services[Services]
        NetPol[NetworkPolicy]
        Nodes[Nodes]
    end

    subgraph NBDB["OVN NBDB (Zone-Local)"]
        LS[Logical Switch<br/>network-name]
        LSP[Logical Switch Ports<br/>pod connections]
        GR[Gateway Routers<br/>per-node]
        LB[Load Balancers<br/>for Services]
        ACL[ACLs<br/>NetworkPolicy enforcement]
        AS[Address Sets<br/>pod selectors]
        PG[Port Groups<br/>policy targets]
    end

    NAD --> Main
    UDN --> Main
    Pods --> PodMgr
    Services --> SvcMgr
    NetPol --> PolicyMgr
    Nodes --> NodeMgr

    LSMgr --> LS
    PodMgr --> LSP
    GWMgr --> GR
    LBMgr --> LB
    PolicyMgr --> ACL
    ASMgr --> AS
    PolicyMgr --> PG

    LSP -.->|Attached to| LS
    ACL -.->|Protects| PG
    LB -.->|Attached to| LS
    LB -.->|Attached to| GR

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef k8s fill:#00C851,stroke:#fff,stroke-width:2px,color:#fff
    classDef ovn fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff

    class Main,NodeMgr,PodMgr,SvcMgr,PolicyMgr,GWMgr,LSMgr,LBMgr,ASMgr controller
    class NAD,UDN,Pods,Services,NetPol,Nodes k8s
    class LS,LSP,GR,LB,ACL,AS,PG ovn
```

*Link to detailed C4 diagram: [architecture/c4/components/ovn-controller.md](../../architecture/c4/components/ovn-controller.md)*

### Watches

Resources monitored by this controller:

- **Nodes**
  - Purpose: Create gateway routers, management ports, zone interconnect
  - Events: Add, Update, Delete
  - Handler: `layer2UserDefinedNetworkControllerEventHandler.AddResource` (Node type)
  - Filter: Only nodes with active NAD for this network (when dynamic allocation enabled)
  - Reconciliation: Gateway, management port, cluster router port, EIP reroute, zone IC

- **Pods**
  - Purpose: Create logical switch ports for pod interfaces
  - Events: Add, Update, Delete
  - Handler: `layer2UserDefinedNetworkControllerEventHandler.AddResource` (Pod type)
  - Filter: Only scheduled pods with network attachment for this UDN
  - Reconciliation: LSP creation, IP allocation, port security, ACL application

- **Services** (if ServiceController enabled)
  - Purpose: Create load balancers for service endpoints
  - Events: Add, Update, Delete
  - Handler: `svcController.Run` (embedded service controller)
  - Filter: ClusterIP and NodePort services
  - Reconciliation: Load balancer VIPs, backend endpoints

- **NetworkPolicies** (for primary UDNs)
  - Purpose: Enforce ingress/egress rules via ACLs
  - Events: Add, Update, Delete
  - Handler: `retryNetworkPolicies` framework
  - Filter: Only for namespaces using this UDN as primary network
  - Reconciliation: ACL creation, port group membership, address set updates

- **Namespaces** (for primary UDNs)
  - Purpose: Namespace-level network policy and isolation
  - Events: Add, Update, Delete
  - Handler: `retryNamespaces` framework
  - Filter: Only namespaces with this UDN as primary network
  - Reconciliation: Namespace address sets, port groups

- **IPAMClaims** (if persistent IPs enabled)
  - Purpose: Track persistent IP allocations
  - Events: Add, Update, Delete
  - Handler: `retryIPAMClaims` framework
  - Filter: Only when `allocatesPodAnnotation() && AllowsPersistentIPs()`
  - Reconciliation: IP claim status updates

### Creates

OVN Northbound Database resources:

1. **Logical Switch**
   - Name: `<network-name>`
   - Type: Single cluster-wide switch
   - Purpose: Layer2 broadcast domain for all pods on this UDN
   - Subnet Configuration: From UserDefinedNetwork spec
   - IPAM: Excludes management port and infrastructure subnets
   - Load Balancer Groups: Cluster, switch, router LB groups attached

2. **Logical Switch Ports (LSP)**
   - Per-pod: `<network-name>_<namespace>_<pod-name>`
   - Type: Pod interface
   - MAC/IP: Allocated from subnet pool
   - Port Security: Enabled (restricts spoofing)
   - External IDs: Namespace, pod name, network info

3. **Gateway Routers (per node)**
   - Name: `GR_<network-name>_<node-name>`
   - Type: Distributed gateway router
   - Purpose: Egress routing, external connectivity
   - Ports: LRP to cluster switch, external port to host
   - Load Balancer Group: Router LB group for NodePort

4. **Load Balancers**
   - Cluster-wide: For ClusterIP services
   - Node-local: For NodePort services
   - Protocol: TCP, UDP, SCTP
   - Backend: Pod IPs from EndpointSlices
   - Templates: Not used for UDNs (OVN bug FDP-988)

5. **Load Balancer Groups**
   - Cluster Group: Attached to cluster switch + all GRs
   - Switch Group: Attached to cluster switch only
   - Router Group: Attached to all GRs only
   - Purpose: Shared load balancer attachment point

6. **ACLs (for NetworkPolicies)**
   - Priority: Based on policy specificity
   - Match: IP addresses, ports, protocols
   - Action: allow, drop, allow-related
   - Applied to: Port groups containing pod LSPs
   - Direction: Ingress, egress

7. **Port Groups**
   - Namespace-level: All pods in namespace
   - Policy-level: Pods matching NetworkPolicy selectors
   - Purpose: Efficient ACL application
   - Dynamic: Updated as pods added/removed

8. **Address Sets**
   - Pod selectors: For NetworkPolicy rules
   - Namespace selectors: For namespace-based rules
   - UDN-enabled services: For cross-network access
   - Purpose: Efficient IP-based matching in ACLs

9. **COPP (Control Plane Protection)**
   - Default COPP UUID: Created once per cluster
   - Purpose: Rate-limit control plane traffic to routers
   - Applied to: All gateway routers

10. **Management Ports** (for primary UDNs)
    - One per node
    - Purpose: Node-to-pod communication
    - IP: From management port subnet
    - ACLs: Configured for UDN isolation

11. **Transit Router** (if Layer2 transit enabled)
    - Name: `<network-name>-transit`
    - Purpose: Inter-switch routing for layer2 with transit
    - Tunnel Keys: 2 keys required (cluster switch + transit)
    - Condition: `config.Layer2UsesTransitRouter && IsPrimaryNetwork()`

### Reconciliation

#### Node Reconciliation

When a node event occurs:

```go
type nodeSyncs struct {
    syncMgmtPort          bool  // Recreate management port
    syncGw                bool  // Recreate gateway router
    syncReroute           bool  // Sync EgressIP reroute policies
    syncClusterRouterPort bool  // Sync cluster router connection
}
```

**Full Node Add** (all syncs = true):
1. Create/update gateway router
2. Create/update gateway router ports (LRP, external)
3. Create/update management port (primary UDNs only)
4. Create/update cluster router port
5. Sync EgressIP reroute policies
6. Sync zone interconnect (if enabled)

**Selective Node Update** (from retry loop):
- Only sync failed components based on tracked failures
- Failures stored in sync.Map: `mgmtPortFailed`, `gatewaysFailed`, etc.
- Prevents redundant work on transient failures

#### Pod Reconciliation

1. **Verify Pod Schedulability**
   - Check `pod.Spec.NodeName` is set
   - Verify node exists and is local to this zone

2. **Allocate IP Address**
   - From subnet pool (excludes infrastructure IPs)
   - Respects IPAMClaim for persistent IPs
   - Handles dual-stack (IPv4 + IPv6)

3. **Create Logical Switch Port**
   - Name: `<network-name>_<namespace>_<pod-name>`
   - Type: Empty (standard pod port)
   - MAC: Generated or from annotation
   - IP: Allocated IP address
   - Port Security: `<mac> <ip>` (anti-spoofing)

4. **Update Pod Annotations**
   - `k8s.ovn.org/pod-networks`: Network attachment status
   - IP, MAC, gateway, routes
   - Persistent across pod restarts

5. **Apply Network Policies**
   - Add LSP to relevant port groups
   - Update address sets for pod selectors
   - Trigger ACL reconciliation

#### Service Reconciliation

Handled by embedded `svcController`:

1. **Create/Update Load Balancer**
   - VIP: Service ClusterIP or NodePort
   - Protocol: TCP, UDP, SCTP (from service spec)
   - Backends: Pod IPs from mirrored EndpointSlices (UDN-specific)

2. **Attach to Load Balancer Groups**
   - ClusterIP: Add to switch LB group
   - NodePort: Add to router LB group (all GRs)

3. **Handle Service Deletion**
   - Remove load balancer from OVN
   - Clean up LB group references
   - Update template variables (if used)

#### NetworkPolicy Reconciliation

1. **Create Port Groups**
   - For policy's `podSelector`: All matching pods
   - For `from`/`to` selectors: Network peers

2. **Create Address Sets**
   - For `podSelector`: IPs of matching pods
   - For `namespaceSelector`: IPs in matching namespaces
   - For `ipBlock`: CIDR ranges

3. **Create ACLs**
   - Ingress rules: Match dst IP in address set
   - Egress rules: Match src IP in address set
   - Priority: Higher for more specific rules
   - Action: `allow-related` (allows established connections)

4. **Apply to Port Groups**
   - ACLs reference port groups
   - Efficient: Single ACL applies to all pods in group
   - Dynamic: Port group membership auto-updates

---

## Lifecycle

### Instantiation

Created by `ControllerManager.NewNetworkController()` when a NetworkAttachmentDefinition references a UserDefinedNetwork with Layer2 topology:

```go
// go-controller/pkg/controllermanager/controller_manager.go:87-88
func (cm *ControllerManager) NewNetworkController(nInfo util.NetInfo) (networkmanager.NetworkController, error) {
    cnci, err := cm.newCommonNetworkControllerInfo(cm.watchFactory.ShallowClone())
    if err != nil {
        return nil, fmt.Errorf("failed to create network controller info %w", err)
    }
    
    topoType := nInfo.TopologyType()
    switch topoType {
    case ovntypes.Layer2Topology:
        return ovn.NewLayer2UserDefinedNetworkController(
            cnci,
            nInfo,
            cm.networkManager.Interface(),
            cm.routeImportManager,
            cm.portCache,
            cm.eIPController,
        )
    // ...
    }
}
```

**Constructor Parameters**:
- `cnci *CommonNetworkControllerInfo`: Shared resources (nbClient, watchFactory, recorder, etc.)
- `netInfo util.NetInfo`: Network configuration from NAD/UDN
- `networkManager networkmanager.Interface`: Multi-network manager
- `routeImportManager routeimport.Manager`: Route import coordination
- `portCache *PortCache`: Shared logical port cache
- `eIPController *EgressIPController`: EgressIP controller reference

**Initialization Steps**:
1. Create shallow clone of watch factory (multiplexes informers)
2. Create address set factory (IPv4/IPv6 support)
3. Create logical switch manager (L2 or L2-UDN-primary specific)
4. Initialize base controller structs (BaseNetworkController, BaseUserDefinedNetworkController)
5. Initialize service controller (if LoadBalancer support enabled)
6. Initialize gateway topology factory
7. Initialize retry frameworks (one per resource type)

### Execution

#### Start Phase

Called by NetworkManager when NAD is created/activated:

```go
func (oc *Layer2UserDefinedNetworkController) Start(ctx context.Context) error {
    klog.Infof("Starting controller for UDN %s", oc.GetNetworkName())
    
    // Initialize OVN resources
    if err := oc.init(); err != nil {
        return err
    }
    
    // Start resource watchers and reconciliation loops
    return oc.run()
}
```

**Init Phase** (`oc.init()`):
1. Create default COPP (router control plane protection)
2. Create transit router (if `Layer2UsesTransitRouter && IsPrimaryNetwork`)
3. Initialize load balancer groups (cluster, switch, router)
4. Create cluster-wide logical switch
5. Setup cluster port groups (for primary UDNs with network segmentation)
6. Sync default multicast policies (for primary UDNs)

**Run Phase** (`oc.run()`):
1. Call `BaseLayer2UserDefinedNetworkController.run()`
   - Start retry frameworks for nodes, pods, namespaces, policies
   - Start event handlers for all watched resources
   - Initialize workers for reconciliation queues
2. Start service controller (`oc.StartServiceController`)
   - 5 workers (default)
   - Run repair loop (reconciles existing services)
   - Use LB groups (if available)
   - **Note**: Templates disabled for UDNs (OVN bug FDP-988)

#### Runtime Loop

Each resource type has dedicated event handler:

**Node Events**:
```
Node Add/Update → NodeEventHandler.AddResource
  ↓
Check if local zone node
  ↓
Create gateway router, mgmt port, cluster router port
  ↓
Sync zone interconnect (if remote zone)
  ↓
Update retry framework on failure
```

**Pod Events**:
```
Pod Add/Update → PodEventHandler.AddResource
  ↓
Check if pod scheduled
  ↓
Allocate IP from subnet pool
  ↓
Create logical switch port
  ↓
Update pod annotations
  ↓
Apply network policies
  ↓
Update retry framework on failure
```

**Service Events**:
```
Service Add/Update → ServiceController
  ↓
Get mirrored EndpointSlices (UDN-specific)
  ↓
Build LB configuration (VIP + backends)
  ↓
Create/update load balancer in OVN
  ↓
Attach to LB groups (switch, router)
```

**NetworkPolicy Events** (primary UDNs only):
```
NetworkPolicy Add/Update → PolicyEventHandler
  ↓
Parse policy spec (ingress, egress rules)
  ↓
Create port groups for selectors
  ↓
Create address sets for IP ranges
  ↓
Create ACLs with match expressions
  ↓
Attach ACLs to port groups
```

### Termination

#### Stop Phase

Called by NetworkManager when NAD is deleted or network disabled:

```go
func (oc *Layer2UserDefinedNetworkController) Stop() {
    klog.Infof("Stopping controller for UDN %s", oc.GetNetworkName())
    oc.BaseLayer2UserDefinedNetworkController.stop()
}
```

**Stop Sequence**:
1. Close `stopChan` (signals goroutines to exit)
2. Wait for all workers to finish (`wg.Wait()`)
3. Cancel context (`cancelableCtx.Cancel()`)
4. Stop service controller (if running)
5. Stop all retry frameworks
6. Clean up event handlers

#### Cleanup Phase

Called to remove OVN resources (can be called from dummy controller):

```go
func (oc *Layer2UserDefinedNetworkController) Cleanup() error {
    networkName := oc.GetNetworkName()
    
    // Call base cleanup
    if err := oc.BaseLayer2UserDefinedNetworkController.cleanup(); err != nil {
        return fmt.Errorf("failed to cleanup network %q: %w", networkName, err)
    }
    
    // Cleanup gateway managers
    oc.gatewayManagers.Range(func(nodeName, value any) bool {
        gwManager := value.(*GatewayManager)
        if err := gwManager.Cleanup(); err != nil {
            klog.Errorf("Failed to cleanup GW manager for network %q on node %s: %v",
                networkName, nodeName, err)
        }
        return true
    })
    
    return nil
}
```

**Cleanup Sequence**:
1. Delete all logical switch ports (pods)
2. Delete all load balancers
3. Delete all ACLs and port groups
4. Delete all address sets
5. Delete gateway routers (per node)
6. Delete management ports (per node)
7. Delete cluster-wide logical switch
8. Delete load balancer groups
9. Delete transit router (if exists)
10. Delete COPP (if last network using it)

**Cleanup Guarantees**:
- Idempotent (safe to call multiple times)
- Best-effort (logs errors but continues)
- Can run from dummy controller (minimal initialization)

---

## Data Flow

### Pod Creation

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant Ctrl as Layer2 UDN Controller
    participant IPAM as IP Allocator
    participant NBDB as OVN NBDB

    K8s->>WF: Pod created
    WF->>Ctrl: onPodAdd event
    Ctrl->>Ctrl: Check scheduled, filter network
    Ctrl->>IPAM: Allocate IP
    IPAM-->>Ctrl: 10.244.1.5
    Ctrl->>NBDB: Create LSP<br/>name: net1_ns_pod-abc<br/>ip: 10.244.1.5<br/>mac: 0a:58:...
    NBDB-->>Ctrl: LSP UUID
    Ctrl->>K8s: Update pod annotations<br/>(IP, MAC, gateway)
    Ctrl->>Ctrl: Add to port groups<br/>(NetworkPolicy)
    Ctrl->>NBDB: Update address sets<br/>(pod selector matches)
```

### Service Load Balancing

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant SvcCtrl as Service Controller
    participant ES as EndpointSlice Mirror
    participant NBDB as OVN NBDB

    K8s->>SvcCtrl: Service created<br/>ClusterIP: 10.96.0.10
    K8s->>ES: EndpointSlices exist
    ES->>ES: Mirror EndpointSlices<br/>for UDN network
    SvcCtrl->>SvcCtrl: Build LB config<br/>VIP: 10.96.0.10:80<br/>Backends: pod IPs
    SvcCtrl->>NBDB: Create Load_Balancer<br/>vips: {"10.96.0.10:80": "10.244.1.5:8080, ..."}
    NBDB-->>SvcCtrl: LB UUID
    SvcCtrl->>NBDB: Add LB to LB groups<br/>(cluster, switch)
    NBDB-->>SvcCtrl: Success
```

### NetworkPolicy Enforcement

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant Ctrl as Layer2 UDN Controller
    participant AS as Address Set Factory
    participant NBDB as OVN NBDB

    K8s->>Ctrl: NetworkPolicy created<br/>podSelector: app=web<br/>ingress from: app=api
    Ctrl->>Ctrl: Parse policy spec
    Ctrl->>AS: Create address set<br/>"web-pods": [10.244.1.5, ...]
    AS->>NBDB: Create Address_Set
    Ctrl->>NBDB: Create Port_Group<br/>"web-pods-pg"
    Ctrl->>NBDB: Add LSPs to port group<br/>(matching app=web)
    Ctrl->>AS: Create address set<br/>"api-pods": [10.244.2.3, ...]
    AS->>NBDB: Create Address_Set
    Ctrl->>NBDB: Create ACL<br/>priority: 1001<br/>match: ip4.dst == $web-pods && ip4.src == $api-pods<br/>action: allow-related
    NBDB-->>Ctrl: ACL UUID
    Ctrl->>NBDB: Attach ACL to port group
```

---

## Configuration

### Feature Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-multi-network` | `false` | Enable User Defined Network support |
| `--enable-network-segmentation` | `false` | Enable primary UDN with network isolation |
| `--enable-dynamic-udn-allocation` | `false` | Enable dynamic network assignment per node |
| `--layer2-uses-transit-router` | `false` | Use transit router for layer2 primary UDNs |

### Network Configuration (from UserDefinedNetwork CRD)

```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: example-layer2-network
spec:
  topology: Layer2
  layer2:
    role: Primary  # or Secondary
    subnets:
    - 10.100.0.0/16
    excludeSubnets:  # IPs not allocated to pods
    - 10.100.0.0/24   # Infrastructure
    mtu: 1400
    ipamLifecycle: Persistent  # or Transient
```

**Network Info Fields** (accessed via `oc.GetNetInfo()`):
- `GetNetworkName()`: Network name (from NAD)
- `TopologyType()`: `ovntypes.Layer2Topology`
- `Subnets()`: Pod IP ranges
- `ExcludeSubnets()`: Reserved IPs
- `MTU()`: Network MTU
- `IsPrimaryNetwork()`: Primary vs secondary role
- `AllowsPersistentIPs()`: IPAM lifecycle mode

### Runtime Configuration

**Load Balancer Groups** (auto-detected):
- Used if OVN version supports `Load_Balancer_Group` table
- Fallback to direct LB attachment if unsupported

**Service Controller Workers**:
- Fixed: 5 workers (matches Kubernetes controller-manager)
- Shared work queue across all service types

**Retry Framework**:
- Exponential backoff: 1s → 2s → 4s → ... → max 30s
- Max retries: Unlimited (retry until success)
- Per-resource queues: Nodes, Pods, Namespaces, Policies, IPAMClaims

---

## Troubleshooting

### Common Issues

#### Issue 1: Pod IP Not Allocated

**Symptoms**:
- Pod stuck in `ContainerCreating`
- No IP annotation on pod

**Diagnosis**:
```bash
# Check if LSP exists
ovn-nbctl find Logical_Switch_Port name=<network-name>_<namespace>_<pod-name>

# Check retry queue
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "retry.*pod"
```

**Common Causes**:
1. Subnet exhausted (all IPs allocated)
2. Node not in local zone (pod scheduled on wrong node)
3. Network not active on node (dynamic UDN allocation)

**Fix**:
- Expand subnet in UserDefinedNetwork spec
- Verify node zone configuration
- Check NAD is deployed to node

#### Issue 2: Service Not Load Balanced

**Symptoms**:
- Traffic to ClusterIP fails
- No load balancer in OVN

**Diagnosis**:
```bash
# Check if load balancer exists
ovn-nbctl find Load_Balancer vips~"<service-clusterip>:"

# Check EndpointSlice mirroring
kubectl get endpointslices -A | grep <network-name>
```

**Common Causes**:
1. EndpointSlice Mirror Controller not running
2. No pods matching service selector
3. LB group not attached to switch

**Fix**:
- Verify EndpointSlice Mirror Controller is running
- Check service selector matches pods
- Verify load balancer group UUID is set

#### Issue 3: NetworkPolicy Not Enforced

**Symptoms**:
- Traffic allowed despite deny policy
- ACLs not applied

**Diagnosis**:
```bash
# Check ACLs
ovn-nbctl find ACL match~"<pod-ip>"

# Check port groups
ovn-nbctl find Port_Group name~"<network-name>"

# Check address sets
ovn-nbctl find Address_Set name~"<network-name>"
```

**Common Causes**:
1. Network not configured as primary UDN
2. NetworkPolicy in wrong namespace
3. Pod not added to port group

**Fix**:
- Verify `layer2.role: Primary` in UserDefinedNetwork
- Check NetworkPolicy namespace matches pod namespace
- Verify pod LSP is in port group (`ports` column)

#### Issue 4: Gateway Router Missing

**Symptoms**:
- No external connectivity from pods
- Node gateway router not created

**Diagnosis**:
```bash
# Check gateway routers
ovn-nbctl find Logical_Router name~"GR_<network-name>_"

# Check gateway manager sync failures
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "gatewaysFailed"
```

**Common Causes**:
1. Node add failed (transient error)
2. Gateway topology factory initialization failed
3. Control plane protection (COPP) creation failed

**Fix**:
- Check logs for specific error
- Restart ovnkube-controller on node (forces re-sync)
- Verify OVN NBDB connectivity

### Debug Commands

```bash
# Show network topology
ovn-nbctl show <network-name>

# Show all LSPs for network
ovn-nbctl find Logical_Switch_Port external_ids:namespace=<namespace> external_ids:network=<network-name>

# Show load balancers
ovn-nbctl lb-list | grep <network-name>

# Show ACLs for pod
ovn-nbctl find ACL match~"<pod-ip>"

# Show controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller --tail=100 | grep "<network-name>"

# Show retry failures
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "retry.*failed"
```

---

## Metrics

Prometheus metrics exported on `:9108/metrics`:

| Metric | Type | Description |
|--------|------|-------------|
| `ovnkube_controller_sync_duration_seconds{service_<network-name>}` | Gauge | Time to sync services for this network |
| `ovnkube_controller_lsp_created_total{network="<network-name>"}` | Counter | Total LSPs created |
| `ovnkube_controller_lsp_deleted_total{network="<network-name>"}` | Counter | Total LSPs deleted |
| `ovnkube_controller_lb_created_total{network="<network-name>"}` | Counter | Total load balancers created |
| `ovnkube_controller_acl_created_total{network="<network-name>"}` | Counter | Total ACLs created |
| `ovnkube_controller_retry_queue_depth{network="<network-name>",type="pod"}` | Gauge | Retry queue depth for pods |

---

## Testing

### Unit Tests

**Test Files** (1,251+ lines of Layer2-specific tests):
- `go-controller/pkg/ovn/layer2_user_defined_network_controller_test.go` - Layer2 UDN controller unit tests
- `go-controller/pkg/ovn/base_network_controller_user_defined_test.go` - Base UDN controller shared logic (247 lines)
- `go-controller/pkg/clustermanager/user_defined_network_unit_test.go` - UDN resource management tests
- `go-controller/pkg/networkmanager/nad_controller_test.go` - NAD processing tests
- `go-controller/pkg/node/user_defined_node_network_controller_test.go` - Node-level UDN tests
- `go-controller/pkg/node/gateway_udn_test.go` - UDN gateway configuration tests

**Test Scenarios Covered**:

1. **Pod Lifecycle** (Primary & Secondary UDNs):
   - Pod creation/deletion on Layer2 UDN
   - Multi-homed pod operations (default + secondary network)
   - Pod migration between nodes
   - Pod restart with IP preservation (IPAMClaim integration)

2. **Network Topology**:
   - Secondary UDN (dual interfaces: eth0 + net1)
   - Primary UDN (single interface: eth0 on UDN, no default network)
   - Interconnect (IC) cluster scenarios
   - Dynamic UDN allocation across nodes

3. **Live Migration** (KubeVirt integration):
   - Source pod LSP enable/disable states
   - Target pod LSP states during migration phases
   - Migration failure handling and rollback
   - Pod phases: `Running` → `Succeeded` during migration

4. **Gateway Modes**:
   - Shared Gateway (SGW) mode
   - Local Gateway (LGW) mode
   - Per-pod SNAT enablement

5. **IPAM Integration**:
   - IPAMClaim CRD for persistent IPs across pod restarts
   - IP allocation from cluster-wide subnet pool
   - IP release on pod deletion

**Test Coverage**: ~75% (Layer2-specific logic + base controller shared code)

**Running Unit Tests**:
```bash
# Run all Layer2 UDN controller tests
cd go-controller
make test-go WHAT=./pkg/ovn TEST_ARGS="-ginkgo.focus='layer 2 network'"

# Run specific test suites
make test-go WHAT=./pkg/ovn TEST_ARGS="-ginkgo.focus='Multi-Homed pod'"
make test-go WHAT=./pkg/ovn TEST_ARGS="-ginkgo.focus='Live Migration'"
```

### E2E Tests

**Test Files** (4,878 lines across 9 network segmentation test files):
- `test/e2e/network_segmentation.go` (2,517 lines) - Main UDN E2E test suite
- `test/e2e/network_segmentation_services.go` (569 lines) - Service load balancing
- `test/e2e/network_segmentation_policy.go` (454 lines) - MultiNetworkPolicy enforcement
- `test/e2e/network_segmentation_preconfigured_layer2.go` (361 lines) - Pre-configured Layer2 networks
- `test/e2e/network_segmentation_endpointslices_mirror.go` (308 lines) - EndpointSlice mirroring
- `test/e2e/network_segmentation_default_network_annotation.go` (228 lines) - Default network annotations
- `test/e2e/network_segmentation_api_validations.go` (71 lines) - CRD API validation

**E2E Test Scenarios Covered**:

1. **Layer2 Primary UDN**:
   - Pod creation with primary UDN (`role: Primary`)
   - Network-status annotation validation (interface `ovn-udn1`)
   - IP allocation from configured /16 subnet
   - Custom network configuration (custom gateway, reserved CIDRs, infrastructure CIDRs)

2. **Pod-to-Pod Connectivity**:
   - Same-node pod-to-pod communication (L2 switching)
   - Cross-node pod-to-pod communication (Geneve tunnels)
   - IPv4 and IPv6 dual-stack networking
   - Default network + secondary UDN multi-homing

3. **Service Load Balancing**:
   - ClusterIP service creation on Layer2 UDN
   - LoadBalancer service with external IPs
   - Service endpoint discovery via mirrored EndpointSlices
   - Multi-port services
   - Service-to-pod load balancing across nodes

4. **MultiNetworkPolicy Enforcement**:
   - Ingress policy enforcement on Layer2 UDN
   - Egress policy enforcement
   - Policy with pod selectors
   - Policy with CIDR-based rules
   - Policy deny-by-default behavior

5. **Multicast Support**:
   - Multicast UDP traffic between nodes on Layer2 UDN
   - IGMP query reception and response

6. **Integration with Other Features**:
   - Live migration with KubeVirt VMs
   - EgressIP on Layer2 UDN
   - EgressFirewall rules

7. **CRD Types** (NetworkAttachmentDefinition, UserDefinedNetwork, ClusterUserDefinedNetwork):
   - NAD-based Layer2 UDN creation
   - UserDefinedNetwork CRD-based creation
   - ClusterUserDefinedNetwork for multi-namespace sharing

**Running E2E Tests**:
```bash
# Run all network segmentation E2E tests
cd test/e2e
make test-e2e FOCUS="Network Segmentation"

# Run Layer2-specific tests
make test-e2e FOCUS="L2 primary UDN"

# Run service tests
make test-e2e FOCUS="network-segmentation-services"

# Run policy tests
make test-e2e FOCUS="network-segmentation-policy"
```

### Integration Tests

Layer2 UDN controller is tested via integration with:

- **Cluster Manager Controllers**: UDN CR creation triggers NAD generation and Layer2 controller instantiation
- **Node Controllers**: Gateway configuration for external connectivity
- **Service Controllers**: Load balancer synchronization with Layer2 network switches
- **Policy Controllers**: ACL generation from MultiNetworkPolicy CRDs

**Integration Coverage**: Verified through E2E tests that exercise full stack (Cluster Manager → OVN Controller → Node → OVN NBDB/SBDB)

---

## Related Components

### Upstream Dependencies

- [UserDefinedNetwork Cluster Controller](../cluster-manager/userdefinednetwork-cluster.md) - Creates NADs, manages UDN CRs
- [EndpointSlice Mirror Controller](../cluster-manager/endpointslicemirror-cluster.md) - Mirrors EndpointSlices for UDN services
- [UDN Enabled Services Controller](udnenabledsvc-controller.md) - Manages address sets for cross-network service access

### Downstream Consumers

- **Service Controller**: Uses load balancer groups created by this controller
- **EgressIP Controller**: Uses gateway routers for SNAT rules
- **Network Connect Controller**: Uses cluster switch for inter-UDN routing

### Shared Resources

- **Port Cache**: Shared LSP cache across all network controllers
- **Watch Factory**: Multiplexed informers for K8s resources
- **NBDB Client**: Shared libovsdb client for OVN NBDB access

---

## References

- [User Defined Networks Feature Guide](../../api-reference/userdefinednetwork-api-spec.md)
- [Layer2 UDN Network Controller Source](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/layer2_user_defined_network_controller.go)
- [Base UDN Controller Source](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/base_network_controller_user_defined.go)
- [Controller Manager Source](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/controllermanager/controller_manager.go)
- [UserDefinedNetwork CRD API](../../api-reference/userdefinednetwork-api-spec.md)

---

**Document Version**: 1.0.0  
**Last Validated**: 2026-04-29  
**Source Code Version**: main branch
