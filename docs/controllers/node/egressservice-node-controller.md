---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# EgressService Node Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Node-Level (ovnkube-node)
> **Scope**: Per-node
> **API Version**: k8s.ovn.org/v1
> **Status**: Production

---

## Overview

The **EgressService Node Controller** implements **node-local** configuration for EgressService, creating **nftables SNAT rules** and **IP routing rules** to change the source IP of **LoadBalancer service endpoint pods' egress traffic** to the **service's LoadBalancer ingress IP**.

This is the **third tier** in the three-tier EgressService architecture:
- **Tier 1** (Cluster Manager): Assigns service to an egress node → `EgressService.status.host`
- **Tier 2** (Zone Controller): Configures **OVN routing** (Logical Router Policies)
- **Tier 3** (Node Controller): Configures **nftables SNAT** to LoadBalancer IP (this controller)

### Purpose

Enable LoadBalancer service endpoints to use the **service's LoadBalancer IP** as their egress source IP by:
- **SNATing** endpoint pod traffic to LoadBalancer IP via **nftables maps**
- **Routing** endpoint pod traffic to the correct network via **IP routing rules**
- **Handling** ExternalTrafficPolicy=Local NodePort traffic with MASQUERADE IPs
- **Avoiding** SNAT for local traffic marked with OVN's return mark

### Key Difference from EgressIP Node Controller

| Feature | EgressIP Node | EgressService Node |
|---------|---------------|---------------------|
| **IP Assignment** | Adds EgressIP to secondary network interface | No IP assignment (uses LoadBalancer IP) |
| **SNAT Mechanism** | iptables rules in OVN-KUBE-EGRESS-IP-MULTI-NIC | nftables maps in egress-services chain |
| **IP Rule Priority** | 6000 | 5000 |
| **Traffic Marking** | No mark check | Checks OVN return mark |
| **Multi-NIC** | Supports multiple interfaces | Single network per service |
| **Configuration** | Per pod IP → EgressIP | Per endpoint IP → LoadBalancer IP |

### Deployment

| Attribute | Value |
|-----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` (shared with zone controllers) |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Per-node (local nftables rules) |
| **Metrics Port** | 9107 |
| **Leader Election** | No (per-node independent operation) |

### API Versions

- **EgressService**: `k8s.ovn.org/v1` (CRD, namespace-scoped)

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/node/controllers/egressservice/egressservice_node.go` | Main node controller (reconciliation, event handlers, nftables, IP rules) |
| `go-controller/pkg/node/controllers/egressservice/egressservice_node_service.go` | Service event handling |
| `go-controller/pkg/node/controllers/egressservice/egressservice_node_endpointslice.go` | EndpointSlice event handling |
| `go-controller/pkg/crd/egressservice/v1/types.go` | EgressService CRD type definitions |

### Metrics Port

Exposes Prometheus metrics on port **9107** (shared with other node controllers).

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph "Cluster Manager (Tier 1)"
        ESVC[EgressService Cluster Controller]
    end

    subgraph "Zone Controller (Tier 2)"
        ESVZ[EgressService Zone Controller]
    end

    subgraph "Node Controller (Tier 3, ovnkube-node)"
        ESVN[EgressService Node Controller]
        NFT[nftables Helper]
        IPR[IP Rule Manager]
    end

    subgraph "Kubernetes API"
        ESV[EgressService CRD]
        SVC[Service]
        EPS[EndpointSlice]
    end

    subgraph "Linux Kernel (Node)"
        NFTABLES[nftables]
        ROUTING[IP Routing Rules]
    end

    ESVC -->|assigns status.host| ESV
    ESVZ -->|creates LRPs| OVN[OVN NBDB]

    ESVN -->|watches| ESV
    ESVN -->|watches| SVC
    ESVN -->|watches| EPS

    ESVN -->|configures| NFT
    ESVN -->|configures| IPR

    NFT -->|manages| NFTABLES
    IPR -->|manages| ROUTING

    NFTABLES -->|SNATs to LoadBalancer IP| PKT[Egress Packets]
    ROUTING -->|routes to network| PKT

    style ESVN fill:#326CE5,stroke:#FFF,color:#FFF
    style NFT fill:#8B4513,stroke:#FFF,color:#FFF
    style IPR fill:#8B4513,stroke:#FFF,color:#FFF
```

### Watches

The EgressService node controller watches:

| Resource | Event Types | Purpose |
|----------|-------------|---------|
| **EgressService** | Add/Update/Delete | Status changes from cluster controller |
| **Service** | Add/Update/Delete | LoadBalancer IP changes, NodePort changes |
| **EndpointSlice** | Add/Update/Delete | Endpoint pod IP changes |

### Manages

The controller manages the following Linux resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| **nftables chain** (egress-services) | Global | Postrouting SNAT chain |
| **nftables map** (egress-service-snat-v4) | Global | IPv4 endpoint → LoadBalancer IP mappings |
| **nftables map** (egress-service-snat-v6) | Global | IPv6 endpoint → LoadBalancer IP mappings |
| **IP routing rule** | Per endpoint/cluster IP | Route to correct network table |
| **IP routing rule** (NodePort) | Per NodePort (ETP=Local) | Route MASQUERADE IP + port to network table |

### Dependencies

**Upstream** (depends on):
- **EgressService Cluster Controller** - Assigns service to this node (`status.host == thisNode`)
- **EgressService Zone Controller** - Reroutes endpoint pod traffic to this node
- **Kubernetes API Server** - EgressService CRD, Service, EndpointSlice
- **nftables** - SNAT rule management
- **iproute2** - IP routing rule management

**Downstream** (consumed by):
- **Kernel nftables** - Applies SNAT rules to egress packets
- **Kernel routing** - Routes traffic to correct network via routing rules

---

## Reconciliation Logic

### EgressService Reconciliation Flow

```mermaid
stateDiagram-v2
    [*] --> Dequeue: EgressService event
    Dequeue --> GetResources: Get EgressService + Service
    GetResources --> Validate: Validate resources exist

    Validate --> CheckHost: status.host == thisNode?
    CheckHost --> NotAssigned: No / NoSNAT
    NotAssigned --> CheckCache: Service in cache?
    CheckCache --> Delete: Yes, cleanup needed
    Delete --> ClearRules: Delete SNAT + IP rules
    ClearRules --> RemoveFromCache: Remove from cache
    RemoveFromCache --> [*]

    CheckCache --> [*]: No, nothing to do

    CheckHost --> Assigned: Yes, assigned to this node
    Assigned --> GetLBIPs: Get LoadBalancer ingress IPs
    GetLBIPs --> CheckLBChange: LoadBalancer IP changed?
    CheckLBChange --> ClearSNAT: Yes, stale SNAT rules
    ClearSNAT --> UpdateCache: Clear SNAT cache

    CheckLBChange --> UpdateCache: No change
    UpdateCache --> GetEndpoints: Get endpoint pod IPs
    GetEndpoints --> DiffEndpoints: Compare with cache
    DiffEndpoints --> UpdateNFTables: Add/delete SNAT map entries
    UpdateNFTables --> CheckNetwork: Network changed?
    CheckNetwork --> ClearIPRules: Yes, stale IP rules
    ClearIPRules --> CreateIPRules: Create new IP rules

    CheckNetwork --> CreateIPRules: No change
    CreateIPRules --> AddEndpointRules: For each endpoint + cluster IP
    AddEndpointRules --> CheckETP: ETP=Local?
    CheckETP --> AddNodePortRules: Yes, add NodePort rules
    AddNodePortRules --> UpdateState: Update service state

    CheckETP --> UpdateState: No, skip NodePort
    UpdateState --> [*]
```

### Service Event Flow

```mermaid
stateDiagram-v2
    [*] --> ServiceEvent: Service changed
    ServiceEvent --> CheckType: LoadBalancer type?
    CheckType --> NotLB: No
    NotLB --> [*]: Skip

    CheckType --> IsLB: Yes
    IsLB --> CheckES: EgressService exists?
    CheckES --> NoES: No
    NoES --> [*]: Skip

    CheckES --> HasES: Yes
    HasES --> Requeue: Requeue EgressService
    Requeue --> [*]
```

### EndpointSlice Event Flow

```mermaid
stateDiagram-v2
    [*] --> EPSEvent: EndpointSlice changed
    EPSEvent --> GetService: Get service from label
    GetService --> CheckCache: Service in cache?
    CheckCache --> NotCached: No
    NotCached --> [*]: Not an EgressService

    CheckCache --> Cached: Yes
    Cached --> Requeue: Requeue EgressService
    Requeue --> [*]
```

### Repair Logic Flow (Startup)

```mermaid
stateDiagram-v2
    [*] --> RepairStart: Controller start
    RepairStart --> BuildCache: List all EgressServices
    BuildCache --> GetServices: Get matching Services
    GetServices --> FilterAssigned: Filter status.host == thisNode
    FilterAssigned --> GetEndpoints: Get endpoint IPs from EndpointSlice
    GetEndpoints --> BuildMaps: Build expected state maps
    BuildMaps --> RepairIPRules: List existing IP rules

    RepairIPRules --> ValidateIPRules: Validate each rule
    ValidateIPRules --> MatchEndpoint: Src matches endpoint/cluster IP?
    MatchEndpoint --> MatchService: Yes, rule belongs to service?
    MatchService --> MatchTable: Yes, table matches network?
    MatchTable --> KeepIPRule: Yes, keep rule
    MatchTable --> DeleteIPRule: No, delete stale
    MatchService --> DeleteIPRule: No, delete stale
    MatchEndpoint --> DeleteIPRule: No, delete stale

    KeepIPRule --> UpdateCacheIP: Update cache (don't recreate)
    DeleteIPRule --> RepairNFTables: Continue to nftables
    UpdateCacheIP --> RepairNFTables

    RepairNFTables --> CreateChain: Ensure egress-services chain exists
    CreateChain --> AddReturnRule: Add return mark check
    AddReturnRule --> ListMaps: List existing map elements
    ListMaps --> ValidateMaps: Validate each element
    ValidateMaps --> MatchEP: Key matches endpoint?
    MatchEP --> MatchSVC: Yes, element belongs to service?
    MatchSVC --> MatchLB: Yes, value matches LoadBalancer IP?
    MatchLB --> KeepElement: Yes, keep element
    MatchLB --> DeleteElement: No, delete stale
    MatchSVC --> DeleteElement: No, delete stale
    MatchEP --> DeleteElement: No, delete stale

    KeepElement --> UpdateCacheNFT: Update cache (don't recreate)
    UpdateCacheNFT --> [*]: Repair complete
    DeleteElement --> [*]: Repair complete
```

---

## Code-Level Details

### Controller Structure

```go
// go-controller/pkg/node/controllers/egressservice/egressservice_node.go

const (
    IPRulePriority = 5000  // Lower than EgressIP's 6000
    NFTablesChainName = "egress-services"
    NFTablesMapV4 = "egress-service-snat-v4"
    NFTablesMapV6 = "egress-service-snat-v6"
)

type Controller struct {
    stopCh <-chan struct{}
    sync.Mutex

    // Mark set by OVN LRP when pod is local and reaches another node
    // We don't want to SNAT this traffic
    returnMark string

    thisNode string  // Name of this node

    // Informers and listers
    egressServiceLister egressservicelisters.EgressServiceLister
    egressServiceSynced cache.InformerSynced
    egressServiceQueue  workqueue.TypedRateLimitingInterface[string]

    serviceLister  corelisters.ServiceLister
    servicesSynced cache.InformerSynced

    endpointSliceLister  discoverylisters.EndpointSliceLister
    endpointSlicesSynced cache.InformerSynced

    services map[string]*svcState  // Service key -> state cache
}

type svcState struct {
    v4LB        string           // IPv4 LoadBalancer IP
    v4Eps       sets.Set[string] // IPv4 endpoints with SNAT rules
    v6LB        string           // IPv6 LoadBalancer IP
    v6Eps       sets.Set[string] // IPv6 endpoints with SNAT rules
    net         string           // Network from spec.Network
    netEps      sets.Set[string] // Endpoints + cluster IPs with IP rules
    v4NodePorts sets.Set[int32]  // IPv4 NodePorts with IP rules (ETP=Local)
    v6NodePorts sets.Set[int32]  // IPv6 NodePorts with IP rules (ETP=Local)
    stale       bool             // Cleanup needed
}
```

### Key Functions

#### 1. Controller Initialization

```go
func NewController(stopCh <-chan struct{}, returnMark, thisNode string,
    esInformer egressserviceinformer.EgressServiceInformer,
    serviceInformer cache.SharedIndexInformer,
    endpointSliceInformer cache.SharedIndexInformer) (*Controller, error)
```

**Purpose**: Create and initialize the EgressService node controller.

**Parameters**:
- `returnMark`: OVN return mark (e.g., "0x4") to skip SNATing local traffic
- `thisNode`: Name of this node

**Returns**: Configured controller with event handlers registered.

**Event Handlers**:
- EgressService: Add/Update/Delete → Queue for reconciliation
- Service: Add/Update/Delete → Queue if LoadBalancer type and has EgressService
- EndpointSlice: Add/Update/Delete → Queue if service is cached (known EgressService)

---

#### 2. Repair Logic (Startup)

```go
func (c *Controller) repair() error
```

**Purpose**: Validate and clean up stale nftables SNAT rules and IP routing rules on startup.

**Process**:
1. **Build expected state**:
   - List all EgressServices and Services
   - Filter for `status.host == thisNode`
   - Get endpoints from EndpointSlices
   - Build maps: endpoint → service key, cluster IP → service key, NodePort → service key

2. **Repair IP routing rules**:
   - List all IP rules with priority 5000
   - Validate each rule:
     - **Src matches endpoint/cluster IP?** Check endpoint and cluster IP maps
     - **Service exists?** Check service cache
     - **Table matches network?** Compare with `EgressService.spec.Network`
   - Delete stale rules, update cache with valid rules

3. **Repair nftables**:
   - Ensure `egress-services` chain exists (postrouting, SNAT priority)
   - Add return mark check rule: `mark == returnMark → return`
   - List existing map elements (egress-service-snat-v4/v6)
   - Validate each element:
     - **Key matches endpoint?** Check endpoint map
     - **Service exists?** Check service cache
     - **Value matches LoadBalancer IP?** Compare with service's LoadBalancer ingress
   - Delete stale elements, update cache with valid elements

**Example**: On startup with existing stale rule:
```bash
# Existing rule (stale, service deleted):
ip rule show
# 5000: from 10.244.1.5 table network-1

# Controller repairs by deleting:
ip rule del prio 5000 from 10.244.1.5 table network-1
```

---

#### 3. EgressService Reconciliation

```go
func (c *Controller) syncEgressService(key string) error
```

**Purpose**: Reconcile EgressService to desired state (SNAT rules + IP routing rules).

**Process**:

1. **Get resources**:
   ```go
   es, _ := c.egressServiceLister.EgressServices(namespace).Get(name)
   svc, _ := c.serviceLister.Services(namespace).Get(name)
   cachedState := c.services[key]
   ```

2. **Check if cleanup needed**:
   - Service deleted? → Clear rules and remove from cache
   - EgressService deleted? → Clear rules and remove from cache
   - State marked stale? → Clear rules and retry
   - Not assigned to this node? → Clear rules and remove from cache

3. **Get LoadBalancer IPs**:
   ```go
   v4LB, v6LB := "", ""
   if es.Status.Host != types.EgressServiceNoSNATHost {
       for _, ip := range svc.Status.LoadBalancer.Ingress {
           if utilnet.IsIPv4String(ip.IP) {
               v4LB = ip.IP
           } else {
               v6LB = ip.IP
           }
       }
   }
   ```

4. **Handle LoadBalancer IP change**:
   ```go
   if cachedState != nil {
       lbsChanged := v4LB != cachedState.v4LB || v6LB != cachedState.v6LB
       if lbsChanged {
           // Clear all SNAT rules (will be recreated with new LB IP)
           c.clearServiceSNATRules(cachedState)
       }
   }
   ```

5. **Update nftables SNAT maps**:
   ```go
   v4Eps, v6Eps, _ := c.allEndpointsFor(svc, es.Status.Host == types.EgressServiceNoSNATHost)

   v4ToAdd := v4Eps.Difference(cachedState.v4Eps)
   v4ToDelete := cachedState.v4Eps.Difference(v4Eps)

   tx := nft.NewTransaction()

   if cachedState.v4LB != "" {
       for ep := range v4ToAdd {
           tx.Add(&knftables.Element{
               Map:     NFTablesMapV4,
               Key:     []string{ep},
               Value:   []string{cachedState.v4LB},
               Comment: knftables.PtrTo(key),
           })
       }
       for ep := range v4ToDelete {
           tx.Delete(&knftables.Element{
               Map: NFTablesMapV4,
               Key: []string{ep},
           })
       }
   }

   nft.Run(context.TODO(), tx)
   ```

6. **Handle network change**:
   ```go
   if es.Spec.Network != cachedState.net {
       // Clear all IP rules (will be recreated with new network)
       c.clearServiceIPRules(cachedState)
   }
   cachedState.net = es.Spec.Network
   ```

7. **Update IP routing rules for endpoints and cluster IPs**:
   ```go
   allEps := v4Eps.Union(v6Eps)
   for _, cip := range util.GetClusterIPs(svc) {
       allEps.Insert(cip)
   }

   ipRulesToAdd := allEps.Difference(cachedState.netEps)

   for ip := range ipRulesToAdd {
       family := "-4"
       if utilnet.IsIPv6String(ip) {
           family = "-6"
       }

       createIPRule(family, IPRulePriority, ip, cachedState.net)
       cachedState.netEps.Insert(ip)
   }
   ```

8. **Update IP routing rules for NodePorts (ETP=Local only)**:
   ```go
   if svc.Spec.ExternalTrafficPolicy == corev1.ServiceExternalTrafficPolicyLocal {
       allNodePorts := sets.New[int32]()
       for _, p := range svc.Spec.Ports {
           allNodePorts.Insert(p.NodePort)
       }

       hasV4Ingress := // check for IPv4 LoadBalancer IP
       hasV6Ingress := // check for IPv6 LoadBalancer IP

       if hasV4Ingress {
           v4NodePortIPRulesToAdd := allNodePorts.Difference(cachedState.v4NodePorts)
           for port := range v4NodePortIPRulesToAdd {
               createNodePortIPRule("-4", IPRulePriority,
                   config.Gateway.MasqueradeIPs.V4HostETPLocalMasqueradeIP.String(),
                   port, cachedState.net)
               cachedState.v4NodePorts.Insert(port)
           }
       }
   }
   ```

**Example reconciliation**:
```go
// EgressService: default/my-service
// Service: LoadBalancer IP 192.168.1.100
// Endpoints: 10.244.1.5, 10.244.2.10
// Network: network-1

// Creates nftables map elements:
// Map: egress-service-snat-v4
// { 10.244.1.5 : 192.168.1.100 }  // Endpoint 1 → LoadBalancer IP
// { 10.244.2.10 : 192.168.1.100 } // Endpoint 2 → LoadBalancer IP

// Creates IP routing rules:
// ip rule add prio 5000 from 10.244.1.5 table network-1
// ip rule add prio 5000 from 10.244.2.10 table network-1
// ip rule add prio 5000 from 10.96.0.100 table network-1  // Cluster IP
```

---

#### 4. IP Rule Management

```go
func createIPRule(family string, priority int32, src, table string) error

func createNodePortIPRule(family string, priority int32, src string, srcPort int32, table string) error

func deleteIPRule(family string, priority int32, src, table string) error

func deleteNodePortIPRule(family string, priority int32, src string, srcPort int32, table string) error
```

**Purpose**: Create/delete IP routing rules for EgressService.

**IP Rule Types**:

1. **Endpoint/Cluster IP rules**:
   ```bash
   # Format: ip rule add prio <priority> from <ip> table <network>
   ip -4 rule add prio 5000 from 10.244.1.5 table network-1
   ip -6 rule add prio 5000 from fd01::5 table network-1
   ```

2. **NodePort rules (ETP=Local)**:
   ```bash
   # Format: ip rule add prio <priority> from <masquerade_ip> sport <port> table <network>
   ip -4 rule add prio 5000 from 169.254.169.4 sport 30080 table network-1
   ip -6 rule add prio 5000 from fd69::4 sport 30080 table network-1
   ```

**Error Handling**:
- **Create**: Ignore "File exists" errors (rule already exists)
- **Delete**: Ignore "No such file or directory" errors (rule already deleted)

**Why NodePort rules?**

When `ExternalTrafficPolicy=Local`, return traffic from NodePort goes through the MASQUERADE IP. We need to route this traffic to the correct network so replies use the same path.

**Example**:
```
Client → NodeIP:30080 → Pod 10.244.1.5
Pod → External → Reply
Reply → MASQUERADE IP 169.254.169.4:30080 → Need to route to correct network
```

---

#### 5. nftables SNAT Configuration

```go
func (c *Controller) repairNFTables(v4EpsToServices, v6EpsToServices map[string]string) error
```

**Purpose**: Create nftables chain and maps for SNAT, repair stale elements.

**nftables Structure**:

```nft
# Chain (postrouting, SNAT priority)
chain egress-services {
    type nat hook postrouting priority srcnat;

    # Rule 1: Don't SNAT traffic with return mark (local pod to other node)
    mark == 0x4 return comment "DoNotSNAT"

    # Rule 2: SNAT using maps
    snat to ip saddr map @egress-service-snat-v4
    snat to ip6 saddr map @egress-service-snat-v6
}

# Maps (endpoint IP → LoadBalancer IP)
map egress-service-snat-v4 {
    type ipv4_addr : ipv4_addr;
    elements = {
        10.244.1.5 : 192.168.1.100 comment "default/my-service",
        10.244.2.10 : 192.168.1.100 comment "default/my-service"
    }
}

map egress-service-snat-v6 {
    type ipv6_addr : ipv6_addr;
    elements = {
        fd01::5 : 2001:db8::100 comment "default/my-service"
    }
}
```

**Repair Process**:
1. Create chain if doesn't exist
2. Flush chain rules
3. Add return mark rule
4. Add SNAT map rules
5. List existing map elements
6. Validate each element:
   - Key matches endpoint? Check endpoint map
   - Service exists? Check service cache
   - Value matches LoadBalancer IP? Compare with cached LB IP
7. Delete stale elements
8. Update cache with valid elements

**Why return mark check?**

OVN sets a return mark when a local pod sends traffic to another node. This traffic is already handled by OVN and should NOT be SNATed by the EgressService controller.

**Example scenario**:
```
Pod A (10.244.1.5) on Node1 → Node2 (192.168.2.1)
OVN LRP sets mark 0x4 on egress
nftables sees mark 0x4 → return (don't SNAT)
Packet source remains 10.244.1.5 (correct)

Pod A (10.244.1.5) on Node1 → External (8.8.8.8)
No mark set
nftables SNATs 10.244.1.5 → 192.168.1.100 (LoadBalancer IP)
Packet source becomes 192.168.1.100 (correct)
```

---

#### 6. Endpoint Discovery

```go
func (c *Controller) allEndpointsFor(svc *corev1.Service, localOnly bool) (sets.Set[string], sets.Set[string], error)
```

**Purpose**: Get all non-host endpoint IPs for a service, grouped by IPv4/IPv6.

**Process**:
1. Get EndpointSlices for service (using `discoveryv1.LabelServiceName`)
2. Filter out FQDN address type
3. If `localOnly` (for NoSNAT mode), filter for endpoints on this node
4. Filter out host endpoints (IP matches node IP)
5. Return IPv4 and IPv6 endpoint sets

**Example**:
```go
// Service: default/my-service
// EndpointSlice:
// - 10.244.1.5 (pod-1, node1)
// - 10.244.2.10 (pod-2, node2)
// - 192.168.1.10 (host endpoint, excluded)

// Returns:
// v4Endpoints = {10.244.1.5, 10.244.2.10}
// v6Endpoints = {}
```

---

#### 7. Cleanup Functions

```go
func (c *Controller) clearServiceSNATRules(state *svcState) error
func (c *Controller) clearServiceIPRules(state *svcState) error
func (c *Controller) clearServiceRulesAndRequeue(key string, state *svcState) error
```

**Purpose**: Clean up all nftables SNAT rules and IP routing rules for a service.

**Cleanup Process**:
1. **clearServiceSNATRules**:
   - Delete all nftables map elements for cached endpoints
   - Clear v4Eps, v6Eps, v4LB, v6LB from cache

2. **clearServiceIPRules**:
   - Delete IP rules for all cached endpoints and cluster IPs
   - Delete NodePort IP rules for all cached ports
   - Clear netEps, v4NodePorts, v6NodePorts from cache

3. **clearServiceRulesAndRequeue**:
   - Mark state as stale
   - Call clearServiceSNATRules
   - Call clearServiceIPRules
   - Remove service from cache
   - Requeue EgressService (in case cleanup failed, will retry)

**Why requeue after cleanup?**

If cleanup fails (e.g., network error), marking as stale and requeuing ensures the controller will retry cleanup on the next reconciliation instead of leaving stale rules.

---

#### 8. Service Assignment Check

```go
func (c *Controller) shouldConfigureEgressSVC(svc *corev1.Service, svcHost string) bool
```

**Purpose**: Determine if this controller should configure a service.

**Conditions**:
1. **Host assignment**: `svcHost == thisNode` OR `svcHost == types.EgressServiceNoSNATHost`
2. **Service type**: `svc.Spec.Type == corev1.ServiceTypeLoadBalancer`
3. **LoadBalancer IP exists**: `len(svc.Status.LoadBalancer.Ingress) > 0`

**NoSNAT Mode**:

When `status.host == "NoSNAT"`, the controller:
- **Creates IP routing rules** for correct network routing
- **Does NOT create nftables SNAT rules** (no LoadBalancer IP assignment)

This mode is used when the service has no available egress nodes but needs network routing.

**Example**:
```go
// Assigned to this node (node1):
// status.host = "node1"
// thisNode = "node1"
// Result: true (configure SNAT + IP rules)

// Assigned to other node:
// status.host = "node2"
// thisNode = "node1"
// Result: false (don't configure)

// NoSNAT mode:
// status.host = "NoSNAT"
// Result: true (configure IP rules only, no SNAT)
```

---

## Component Details

### 1. nftables SNAT Configuration

**Purpose**: Change source IP of endpoint pod egress traffic to LoadBalancer IP.

**Chain**: `egress-services`
- **Type**: nat
- **Hook**: postrouting
- **Priority**: srcnat (SNAT priority, after routing decision)

**Rules**:
1. **Return mark check**: `mark == returnMark → return`
   - Prevents SNATing local pod to other node traffic (handled by OVN)
   - Return mark set by OVN LRP for local traffic

2. **SNAT via maps**: `snat to ip saddr map @egress-service-snat-v4`
   - Maps endpoint IP to LoadBalancer IP
   - Separate maps for IPv4 and IPv6

**Map Format**:
```nft
map egress-service-snat-v4 {
    type ipv4_addr : ipv4_addr;
    elements = {
        <endpoint_ip> : <loadbalancer_ip> comment "<namespace>/<service>"
    }
}
```

**Lifecycle**:
1. **Initialization** (repair):
   - Create chain if doesn't exist
   - Flush chain rules
   - Add return mark rule and SNAT map rules
   - Validate and clean up stale map elements

2. **Reconciliation**:
   - Add map elements for new endpoints
   - Delete map elements for removed endpoints
   - Update all elements if LoadBalancer IP changes

3. **Cleanup**:
   - Delete all map elements when service deleted or unassigned

**Example**:
```nft
# Service: default/my-service
# LoadBalancer IP: 192.168.1.100
# Endpoints: 10.244.1.5, 10.244.2.10

table ip ovn-kubernetes {
    chain egress-services {
        type nat hook postrouting priority srcnat;

        # Don't SNAT OVN-marked traffic
        mark == 0x4 return comment "DoNotSNAT"

        # SNAT endpoint IPs to LoadBalancer IP
        snat to ip saddr map @egress-service-snat-v4
    }

    map egress-service-snat-v4 {
        type ipv4_addr : ipv4_addr;
        elements = {
            10.244.1.5 : 192.168.1.100 comment "default/my-service",
            10.244.2.10 : 192.168.1.100 comment "default/my-service"
        }
    }
}
```

**Packet Flow**:
```
Pod 10.244.1.5 → External 8.8.8.8
│
├─ Routing decision → egress interface
│
├─ Postrouting hook → nftables egress-services chain
│   ├─ Check mark == 0x4? → No
│   ├─ Lookup 10.244.1.5 in map → 192.168.1.100
│   └─ SNAT: 10.244.1.5 → 192.168.1.100
│
└─ Egress: src=192.168.1.100, dst=8.8.8.8
```

---

### 2. IP Routing Rules for Network Selection

**Purpose**: Route endpoint pod traffic to the correct network routing table.

**Rule Types**:

1. **Endpoint/Cluster IP rules**:
   - **Priority**: 5000 (lower than EgressIP's 6000)
   - **Match**: From specific IP (endpoint or cluster IP)
   - **Action**: Lookup in network-specific routing table

2. **NodePort rules (ETP=Local)**:
   - **Priority**: 5000
   - **Match**: From MASQUERADE IP + source port (NodePort)
   - **Action**: Lookup in network-specific routing table

**Format**:
```bash
# Endpoint/Cluster IP rule
ip rule add prio 5000 from <endpoint_ip> table <network>

# NodePort rule (ETP=Local)
ip rule add prio 5000 from <masquerade_ip> sport <nodeport> table <network>
```

**Why different rule types?**

1. **Endpoint/Cluster IP rules**: Direct pod traffic to correct network
2. **NodePort rules**: Handle return traffic for ETP=Local services through MASQUERADE IP

**Why priority 5000 vs EgressIP's 6000?**

Lower priority number = higher priority. EgressService uses 5000 to:
- Take precedence over EgressIP (6000) if both configured
- Ensure LoadBalancer service endpoints use LoadBalancer IP, not EgressIP

**Example**:
```bash
# Service: default/my-service
# Network: network-1
# Endpoints: 10.244.1.5, 10.244.2.10
# Cluster IP: 10.96.0.100
# NodePorts: 30080 (ETP=Local)
# MASQUERADE IP: 169.254.169.4

# Endpoint rules
ip -4 rule add prio 5000 from 10.244.1.5 table network-1
ip -4 rule add prio 5000 from 10.244.2.10 table network-1

# Cluster IP rule
ip -4 rule add prio 5000 from 10.96.0.100 table network-1

# NodePort rule (ETP=Local)
ip -4 rule add prio 5000 from 169.254.169.4 sport 30080 table network-1
```

**Lifecycle**:
1. **Initialization** (repair):
   - List all IP rules with priority 5000
   - Validate each rule (endpoint exists, service exists, table matches network)
   - Delete stale rules
   - Update cache with valid rules

2. **Reconciliation**:
   - Add rules for new endpoints/cluster IPs
   - Delete rules for removed endpoints/cluster IPs
   - Update NodePort rules if ETP changes or NodePorts change
   - Recreate all rules if network changes

3. **Cleanup**:
   - Delete all IP rules when service deleted or unassigned

---

### 3. ExternalTrafficPolicy=Local Handling

**Purpose**: Ensure return traffic for ETP=Local NodePort services uses the correct network.

**Problem**:

When `ExternalTrafficPolicy=Local`, NodePort traffic goes through MASQUERADE IP for return path:
```
Client → NodeIP:30080 → Pod 10.244.1.5 (local)
Pod → External → Reply
Reply → MASQUERADE IP 169.254.169.4:30080 → Need routing rule
```

Without the routing rule, return traffic might use the wrong network or default routing.

**Solution**:

Create IP routing rules matching **MASQUERADE IP + NodePort** to route to correct network:
```bash
# IPv4 MASQUERADE IP (from config.Gateway.MasqueradeIPs)
ip -4 rule add prio 5000 from 169.254.169.4 sport 30080 table network-1

# IPv6 MASQUERADE IP
ip -6 rule add prio 5000 from fd69::4 sport 30080 table network-1
```

**When created**:
- **ETP=Local**: Yes
- **LoadBalancer IP exists**: Yes (hasV4Ingress/hasV6Ingress)
- **NodePort defined**: Yes

**When NOT created**:
- **ETP=Cluster**: No (traffic goes through different path)
- **No LoadBalancer IP**: No (service not ready)
- **No NodePort**: No (ClusterIP service only)

**Example**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
spec:
  type: LoadBalancer
  externalTrafficPolicy: Local  # ETP=Local
  ports:
  - port: 80
    targetPort: 8080
    nodePort: 30080  # NodePort defined
status:
  loadBalancer:
    ingress:
    - ip: 192.168.1.100  # LoadBalancer IP exists
---
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: my-service
spec:
  network: network-1  # Custom network
status:
  host: node1  # Assigned to node1
```

**IP rules created on node1**:
```bash
# Endpoint rules
ip rule add prio 5000 from 10.244.1.5 table network-1  # Pod IP
ip rule add prio 5000 from 10.96.0.100 table network-1  # Cluster IP

# NodePort rule (ETP=Local)
ip rule add prio 5000 from 169.254.169.4 sport 30080 table network-1
```

**Traffic flow**:
```
# Ingress (NodePort)
Client → NodeIP:30080
    ↓
OVN → Pod 10.244.1.5 (local, ETP=Local)
    ↓
Pod → External 8.8.8.8
    ↓
Postrouting → nftables SNAT → 192.168.1.100 (LoadBalancer IP)
    ↓
External → Reply to 192.168.1.100

# Reply path
Reply → Node
    ↓
DNAT → MASQUERADE IP 169.254.169.4:30080
    ↓
IP rule match: from 169.254.169.4 sport 30080 → table network-1
    ↓
Routing via network-1
    ↓
OVN → Pod 10.244.1.5
```

---

### 4. Return Mark Handling

**Purpose**: Prevent SNATing traffic that OVN already handled (local pod to other node).

**Mark Source**: OVN Logical Router Port (LRP)

When a local pod sends traffic to another node, OVN sets a mark on the packet. This traffic should NOT be SNATed by the EgressService controller because:
1. It's cluster-internal traffic (pod to node)
2. OVN already handled the routing
3. SNATing would break the traffic

**Return Mark Value**: Configured during controller initialization (e.g., `"0x4"`)

**nftables Rule**:
```nft
chain egress-services {
    # First rule: Check return mark
    mark == 0x4 return comment "DoNotSNAT"

    # Second rule: SNAT (only if return mark not set)
    snat to ip saddr map @egress-service-snat-v4
}
```

**Traffic Scenarios**:

1. **Pod to External (SNAT)**:
   ```
   Pod 10.244.1.5 → External 8.8.8.8
   Mark: Not set (0x0)
   nftables: mark != 0x4 → SNAT to 192.168.1.100
   Result: Packet egresses with src=192.168.1.100 ✓
   ```

2. **Pod to Other Node (No SNAT)**:
   ```
   Pod 10.244.1.5 → Node2 192.168.2.1
   OVN LRP sets mark: 0x4
   nftables: mark == 0x4 → return (skip SNAT)
   Result: Packet egresses with src=10.244.1.5 ✓
   ```

3. **Pod to Pod on Other Node (No SNAT)**:
   ```
   Pod A (10.244.1.5) on Node1 → Pod B (10.244.2.10) on Node2
   OVN LRP sets mark: 0x4
   nftables: mark == 0x4 → return (skip SNAT)
   Result: Packet egresses with src=10.244.1.5 ✓
   ```

**Why this is important**:

Without the return mark check:
```
Pod A (10.244.1.5) → Node2 (192.168.2.1)
nftables: SNAT 10.244.1.5 → 192.168.1.100 (LoadBalancer IP)
Result: Node2 receives packet from LoadBalancer IP ✗
Problem: Node2 expects packet from pod IP, not LoadBalancer IP
```

**Configuration**:
```go
// Controller initialization
returnMark := "0x4"  // OVN return mark value
c := NewController(stopCh, returnMark, thisNode, ...)

// Used in nftables chain creation
tx.Add(&knftables.Rule{
    Chain: NFTablesChainName,
    Rule: knftables.Concat(
        "mark", "==", c.returnMark,
        "return",
    ),
    Comment: knftables.PtrTo("DoNotSNAT"),
})
```

**Related**: See [OVN architecture docs](https://github.com/ovn-org/ovn-kubernetes/pull/3064) for OVN return mark behavior.

---

### 5. NoSNAT Mode

**Purpose**: Enable network routing for services without SNAT (when no egress node available).

**Trigger**: `EgressService.status.host == types.EgressServiceNoSNATHost` (value: `"NoSNAT"`)

**Behavior**:

1. **IP Routing Rules**: Created (endpoints + cluster IPs)
2. **nftables SNAT Rules**: NOT created (no LoadBalancer IP assignment)

**Use Case**:

When the cluster controller can't assign a service to an egress node (e.g., no nodes match network selector), it sets `status.host = "NoSNAT"` to indicate:
- Service should still get network routing rules
- Service should NOT get SNAT rules (no egress node)

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: my-service
spec:
  network: network-1
  sourceIPBy: LoadBalancerIP
  nodeSelector:
    matchLabels:
      egress-node: "true"  # No nodes match!
status:
  host: NoSNAT  # No egress node available
```

**Controller behavior on node1**:
```go
// shouldConfigureEgressSVC returns true (status.host == "NoSNAT")
shouldConfigure := c.shouldConfigureEgressSVC(svc, "NoSNAT")  // true

// Get LoadBalancer IPs
v4LB, v6LB := "", ""
if es.Status.Host != types.EgressServiceNoSNATHost {
    // Skip: status.host == "NoSNAT"
}
// Result: v4LB = "", v6LB = "" (no LoadBalancer IP assignment)

// Update nftables SNAT maps
if cachedState.v4LB != "" {
    // Skip: cachedState.v4LB == "" (no SNAT rules created)
}

// Update IP routing rules
if es.Spec.Network != "" {
    // Create IP rules for endpoints and cluster IPs
    for ip := range allEps {
        createIPRule(family, IPRulePriority, ip, cachedState.net)
    }
}
```

**IP rules created** (network routing only):
```bash
# Endpoint rules
ip -4 rule add prio 5000 from 10.244.1.5 table network-1
ip -4 rule add prio 5000 from 10.244.2.10 table network-1

# Cluster IP rule
ip -4 rule add prio 5000 from 10.96.0.100 table network-1

# No NodePort rules (no LoadBalancer IP)
# No nftables SNAT map elements
```

**Traffic behavior**:
```
Pod 10.244.1.5 → External 8.8.8.8
│
├─ IP rule match: from 10.244.1.5 → table network-1
│
├─ Routing via network-1 (custom network)
│
├─ Postrouting → nftables egress-services chain
│   ├─ No map element for 10.244.1.5
│   └─ No SNAT (source remains 10.244.1.5)
│
└─ Egress: src=10.244.1.5, dst=8.8.8.8 (no SNAT)
```

**Why NoSNAT mode exists**:

1. **Graceful degradation**: Service still gets network routing even without egress node
2. **Transparent fallback**: Pods still use custom network, just no SNAT
3. **Clear semantics**: `status.host` indicates assignment status

**Transition**:
```
# Initial state: No egress node
status.host: NoSNAT
→ IP rules created, no SNAT rules

# Node becomes available
status.host: node1
→ IP rules remain, SNAT rules added

# Node becomes unavailable
status.host: NoSNAT
→ IP rules remain, SNAT rules removed
```

---

### 6. Repair and Validation Logic

**Purpose**: Ensure consistency between cached state and actual kernel state on controller startup.

**Triggers**:
- Controller startup
- Controller restart (pod restart)
- Node reboot (kernel state lost, cache reset)

**Process**:

#### Phase 1: Build Expected State

```go
// Maps: resource → service key
v4EndpointsToSvcKey := map[string]string{}  // IPv4 endpoint → service
v6EndpointsToSvcKey := map[string]string{}  // IPv6 endpoint → service
cipsToSvcKey := map[string]string{}         // Cluster IP → service
nodePortsToSvcKey := map[int32]string{}     // NodePort → service

// List all services and EgressServices
services := c.serviceLister.List(labels.Everything())
egressServices := c.egressServiceLister.List(labels.Everything())

for _, es := range egressServices {
    svc := services[key]
    if !c.shouldConfigureEgressSVC(svc, es.Status.Host) {
        continue  // Not assigned to this node
    }

    // Get endpoints from EndpointSlices
    v4, v6, _ := c.allEndpointsFor(svc, es.Status.Host == types.EgressServiceNoSNATHost)

    // Build maps
    for _, ep := range v4 {
        v4EndpointsToSvcKey[ep] = key
    }
    for _, cip := range svc.Spec.ClusterIPs {
        cipsToSvcKey[cip] = key
    }
    if svc.Spec.ExternalTrafficPolicy == corev1.ServiceExternalTrafficPolicyLocal {
        for _, port := range svc.Spec.Ports {
            nodePortsToSvcKey[port.NodePort] = key
        }
    }

    // Initialize service state cache
    c.services[key] = &svcState{
        v4LB: v4LB, v6LB: v6LB,
        net: es.Spec.Network,
        v4Eps: sets.New[string](),  // Empty, will populate from existing rules
        v6Eps: sets.New[string](),
        netEps: sets.New[string](),
        v4NodePorts: sets.New[int32](),
        v6NodePorts: sets.New[int32](),
    }
}
```

#### Phase 2: Repair IP Routing Rules

```go
// List all IP rules with priority 5000
stdout, _ := util.RunIP("-4", "--json", "rule", "show")
json.Unmarshal([]byte(stdout), &allIPRules)

for _, rule := range allIPRules {
    if rule.Priority != 5000 {
        continue  // Not our rule
    }

    if rule.SrcPort != 0 {
        // NodePort rule
        svcKey := nodePortsToSvcKey[rule.SrcPort]
        if svcKey == "" {
            deleteNodePortIPRule(...)  // Stale: no matching service
            continue
        }

        state := c.services[svcKey]
        if state.net != rule.Table {
            deleteNodePortIPRule(...)  // Stale: wrong routing table
            continue
        }

        // Valid rule: update cache
        if rule.Src == config.Gateway.MasqueradeIPs.V4HostETPLocalMasqueradeIP.String() {
            state.v4NodePorts.Insert(rule.SrcPort)
        }
    } else {
        // Endpoint/Cluster IP rule
        svcKey := epsToSvcKey[rule.Src]
        if svcKey == "" {
            svcKey = cipsToSvcKey[rule.Src]
            if svcKey == "" {
                deleteIPRule(...)  // Stale: no matching service
                continue
            }
        }

        state := c.services[svcKey]
        if state.net != rule.Table {
            deleteIPRule(...)  // Stale: wrong routing table
            continue
        }

        // Valid rule: update cache
        state.netEps.Insert(rule.Src)
    }
}
```

**Example**: Stale rule detection
```bash
# Existing IP rules
ip rule show
# 5000: from 10.244.1.5 table network-1  # Valid: endpoint exists
# 5000: from 10.244.2.99 table network-1  # Stale: endpoint deleted
# 5000: from 10.96.0.100 table network-2  # Stale: wrong network (should be network-1)

# Controller repairs:
# - Keeps rule for 10.244.1.5 (valid)
# - Deletes rule for 10.244.2.99 (endpoint gone)
# - Deletes rule for 10.96.0.100 (wrong network, will recreate with correct network)
```

#### Phase 3: Repair nftables SNAT Rules

```go
// Ensure chain exists
tx := nft.NewTransaction()
tx.Add(&knftables.Chain{
    Name: NFTablesChainName,
    Type: knftables.PtrTo(knftables.NATType),
    Hook: knftables.PtrTo(knftables.PostroutingHook),
    Priority: knftables.PtrTo(knftables.SNATPriority),
})
tx.Flush(&knftables.Chain{Name: NFTablesChainName})
tx.Add(&knftables.Rule{
    Chain: NFTablesChainName,
    Rule: knftables.Concat("mark", "==", c.returnMark, "return"),
    Comment: knftables.PtrTo("DoNotSNAT"),
})

// Add SNAT map rules
if config.IPv4Mode {
    tx.Add(&knftables.Map{Name: NFTablesMapV4, Type: "ipv4_addr : ipv4_addr"})
    tx.Add(&knftables.Rule{
        Chain: NFTablesChainName,
        Rule: knftables.Concat("snat to", "ip saddr map", "@", NFTablesMapV4),
    })
}

// List existing map elements
existing, _ := nft.ListElements(context.TODO(), "map", NFTablesMapV4)

for _, elem := range existing {
    ep := elem.Key[0]        // Endpoint IP
    lb := elem.Value[0]      // LoadBalancer IP
    svcKey := *elem.Comment  // Service key

    if svcKey != v4EpsToServices[ep] {
        tx.Delete(elem)  // Stale: wrong service
        continue
    }

    state := c.services[svcKey]
    if state == nil {
        tx.Delete(elem)  // Stale: service gone
        continue
    }

    if state.v4LB != lb {
        tx.Delete(elem)  // Stale: wrong LoadBalancer IP
        continue
    }

    // Valid element: update cache
    state.v4Eps.Insert(ep)
}

nft.Run(context.TODO(), tx)
```

**Example**: Stale map element detection
```nft
# Existing map elements
map egress-service-snat-v4 {
    elements = {
        10.244.1.5 : 192.168.1.100 comment "default/svc1",  # Valid
        10.244.2.99 : 192.168.1.100 comment "default/svc1", # Stale: endpoint gone
        10.244.3.10 : 192.168.2.100 comment "default/svc2", # Stale: LB IP changed to 192.168.2.200
    }
}

# Controller repairs:
# - Keeps 10.244.1.5 (valid)
# - Deletes 10.244.2.99 (endpoint gone)
# - Deletes 10.244.3.10 (wrong LoadBalancer IP, will recreate with 192.168.2.200)
```

#### Phase 4: Post-Repair State

After repair, controller cache reflects actual kernel state:
```go
// Service cache populated with existing valid rules
c.services = {
    "default/my-service": &svcState{
        v4LB: "192.168.1.100",
        v4Eps: {"10.244.1.5"},  // Endpoints with valid SNAT rules
        net: "network-1",
        netEps: {"10.244.1.5", "10.96.0.100"},  // IPs with valid IP rules
        v4NodePorts: {30080},  // NodePorts with valid IP rules
    },
}
```

Subsequent reconciliations will:
1. Compare desired state with cache
2. Only create/delete rules for differences
3. Avoid recreating existing valid rules

**Why repair is critical**:
- **Controller restart**: Cached state lost, but kernel state remains
- **Manual changes**: Admin deleted rules manually
- **Partial failures**: Previous reconciliation failed mid-operation
- **Orphaned rules**: EgressService deleted while controller was down

---

## Troubleshooting

### Issue 1: Endpoint traffic not SNATed to LoadBalancer IP

**Symptoms**:
```bash
# Pod egress traffic has pod IP, not LoadBalancer IP
tcpdump -i eth0 src 10.244.1.5
# Expected: src 192.168.1.100 (LoadBalancer IP)
# Actual: src 10.244.1.5 (pod IP)
```

**Diagnosis**:

1. **Check EgressService status**:
   ```bash
   kubectl get egressservice my-service -o yaml
   # Check status.host field
   ```
   - If `status.host` is empty → Cluster controller hasn't assigned
   - If `status.host == "NoSNAT"` → No egress node available
   - If `status.host == "other-node"` → Assigned to different node

2. **Check nftables map elements**:
   ```bash
   nft list map ip ovn-kubernetes egress-service-snat-v4
   # Should show: 10.244.1.5 : 192.168.1.100
   ```
   - If map empty → Controller hasn't created SNAT rules
   - If wrong LoadBalancer IP → Service LoadBalancer IP changed
   - If endpoint missing → EndpointSlice not synced

3. **Check nftables chain**:
   ```bash
   nft list chain ip ovn-kubernetes egress-services
   # Should show:
   # - mark == 0x4 return
   # - snat to ip saddr map @egress-service-snat-v4
   ```
   - If chain missing → Controller repair failed
   - If SNAT rule missing → Controller initialization failed

4. **Check return mark**:
   ```bash
   # Traffic to other node should have mark set
   tcpdump -i ovn-k8s-mp0 -v 'dst 192.168.2.1'
   # Check for mark in packet metadata
   ```
   - If mark == 0x4 → Return mark is set, SNAT skipped (correct for node traffic)
   - If mark != 0x4 and still no SNAT → Map element missing

**Resolution**:

1. **Verify service assignment**:
   ```bash
   kubectl get egressservice my-service -o jsonpath='{.status.host}'
   # Should be: <this-node-name>
   ```

2. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i egressservice
   # Look for errors creating nftables rules
   ```

3. **Manually verify nftables**:
   ```bash
   # Ensure chain exists
   nft list chain ip ovn-kubernetes egress-services

   # Ensure map element exists
   nft list map ip ovn-kubernetes egress-service-snat-v4 | grep 10.244.1.5
   ```

4. **Force reconciliation**:
   ```bash
   # Update EgressService to trigger reconciliation
   kubectl annotate egressservice my-service force-reconcile=$(date +%s)
   ```

5. **Restart controller** (if persistent failure):
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
   # Controller will repair on startup
   ```

**Common Causes**:
- EgressService not assigned to this node
- Service not LoadBalancer type
- LoadBalancer IP not populated (service pending)
- nftables permission error (selinux, apparmor)
- Controller initialization failed

---

### Issue 2: Traffic not routed to correct network

**Symptoms**:
```bash
# Pod traffic uses default routing table, not custom network
ip route get 8.8.8.8 from 10.244.1.5
# Expected: via custom network routing table
# Actual: via default route
```

**Diagnosis**:

1. **Check IP routing rules**:
   ```bash
   ip rule show | grep 5000
   # Should show: 5000: from 10.244.1.5 table network-1
   ```
   - If no rule → Controller hasn't created IP rules
   - If wrong table → EgressService.spec.Network incorrect or changed
   - If wrong priority → Different controller managing rules

2. **Check EgressService network**:
   ```bash
   kubectl get egressservice my-service -o jsonpath='{.spec.network}'
   # Should be: network-1
   ```
   - If empty → No network specified (default routing)
   - If changed → Old IP rules not cleaned up

3. **Check routing table**:
   ```bash
   ip route show table network-1
   # Should show routes for custom network
   ```
   - If table empty → Network not configured
   - If table doesn't exist → Network name typo

4. **Check controller cache**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "egress service.*network"
   # Should show: netEps contains endpoint IPs
   ```

**Resolution**:

1. **Verify IP rules exist**:
   ```bash
   ip -4 rule show | grep "from 10.244.1.5"
   # Expected: 5000: from 10.244.1.5 table network-1
   ```

2. **Manually create IP rule** (testing):
   ```bash
   ip rule add prio 5000 from 10.244.1.5 table network-1
   ip route get 8.8.8.8 from 10.244.1.5
   # Should now use network-1 routing table
   ```

3. **Check network configuration**:
   ```bash
   # Verify routing table exists
   cat /etc/iproute2/rt_tables | grep network-1

   # Verify routes in table
   ip route show table network-1
   ```

4. **Force IP rule recreation**:
   ```bash
   # Delete stale rules
   ip rule del prio 5000 from 10.244.1.5 table old-network

   # Update EgressService network
   kubectl patch egressservice my-service --type=merge -p '{"spec":{"network":"network-1"}}'
   ```

5. **Restart controller**:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
   # Controller will repair IP rules on startup
   ```

**Common Causes**:
- EgressService.spec.Network empty or incorrect
- Routing table not configured
- IP rule creation failed (permission error)
- Network changed but old IP rules not cleaned up

---

### Issue 3: NodePort ETP=Local traffic not working

**Symptoms**:
```bash
# NodePort traffic works initially but replies fail
curl http://<node-ip>:30080
# Hangs or times out
```

**Diagnosis**:

1. **Check service configuration**:
   ```bash
   kubectl get svc my-service -o yaml
   # Check:
   # - spec.type: LoadBalancer
   # - spec.externalTrafficPolicy: Local
   # - spec.ports[].nodePort: 30080
   # - status.loadBalancer.ingress[].ip: <LoadBalancer IP>
   ```

2. **Check NodePort IP rules**:
   ```bash
   ip rule show | grep 30080
   # Should show: 5000: from 169.254.169.4 sport 30080 table network-1
   ```
   - If no rule → Controller didn't create NodePort IP rule
   - If wrong MASQUERADE IP → Configuration mismatch
   - If wrong table → Network mismatch

3. **Check MASQUERADE IP**:
   ```bash
   # Should be configured in ovn-kubernetes config
   cat /etc/openvswitch/ovn-kubernetes.conf | grep -i masquerade
   # V4HostETPLocalMasqueradeIP: 169.254.169.4
   # V6HostETPLocalMasqueradeIP: fd69::4
   ```

4. **Check traffic flow**:
   ```bash
   # Ingress: Should reach pod
   tcpdump -i any port 30080 -n

   # Egress: Should use MASQUERADE IP
   tcpdump -i any src 169.254.169.4 and sport 30080 -n
   ```

**Resolution**:

1. **Verify ETP=Local**:
   ```bash
   kubectl get svc my-service -o jsonpath='{.spec.externalTrafficPolicy}'
   # Should be: Local
   ```

2. **Verify LoadBalancer IP exists**:
   ```bash
   kubectl get svc my-service -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
   # Should return IP address
   ```

3. **Manually create NodePort IP rule** (testing):
   ```bash
   ip rule add prio 5000 from 169.254.169.4 sport 30080 table network-1

   # Test traffic
   curl http://<node-ip>:30080
   ```

4. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "nodeport\|etp"
   # Look for errors creating NodePort IP rules
   ```

5. **Force reconciliation**:
   ```bash
   # Toggle ETP to trigger reconciliation
   kubectl patch svc my-service -p '{"spec":{"externalTrafficPolicy":"Cluster"}}'
   kubectl patch svc my-service -p '{"spec":{"externalTrafficPolicy":"Local"}}'
   ```

**Common Causes**:
- ETP changed from Local to Cluster (IP rules deleted)
- LoadBalancer IP not populated (service pending)
- MASQUERADE IP configuration mismatch
- NodePort IP rule creation failed

---

### Issue 4: Return mark not working (local traffic SNATed)

**Symptoms**:
```bash
# Local pod to other node traffic is SNATed (should not be)
# Pod A (10.244.1.5) on Node1 → Node2 (192.168.2.1)
# Packet source: 192.168.1.100 (LoadBalancer IP)
# Expected: 10.244.1.5 (pod IP)
```

**Diagnosis**:

1. **Check nftables return mark rule**:
   ```bash
   nft list chain ip ovn-kubernetes egress-services
   # Should show first rule: mark == 0x4 return comment "DoNotSNAT"
   ```
   - If rule missing → Controller repair failed
   - If wrong mark value → Configuration mismatch

2. **Check packet mark**:
   ```bash
   # Trace packet from pod to other node
   tcpdump -i ovn-k8s-mp0 dst 192.168.2.1 -vv -X
   # Look for mark in packet metadata
   ```
   - If mark == 0x4 → Mark set correctly, nftables rule issue
   - If mark != 0x4 → OVN not setting mark

3. **Check OVN LRP configuration**:
   ```bash
   ovn-nbctl list Logical_Router_Policy | grep -A 10 "match.*allow"
   # Should show policies setting mark for local traffic
   ```

4. **Check return mark configuration**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "return.*mark"
   # Should show: returnMark="0x4"
   ```

**Resolution**:

1. **Verify nftables rule order**:
   ```bash
   nft -a list chain ip ovn-kubernetes egress-services
   # Return mark rule should be FIRST (lowest handle number)
   ```

2. **Manually recreate chain** (testing):
   ```bash
   nft delete chain ip ovn-kubernetes egress-services
   nft add chain ip ovn-kubernetes egress-services '{ type nat hook postrouting priority srcnat; }'
   nft add rule ip ovn-kubernetes egress-services mark 0x4 return comment "DoNotSNAT"
   nft add rule ip ovn-kubernetes egress-services snat to ip saddr map @egress-service-snat-v4
   ```

3. **Check OVN return mark**:
   ```bash
   # Verify OVN sets mark for local traffic
   ovn-nbctl list Logical_Router_Policy | grep -i "mark.*0x4"
   ```

4. **Restart controller**:
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
   # Controller will recreate nftables chain with return mark rule
   ```

**Common Causes**:
- nftables rule order incorrect (SNAT rule before return mark rule)
- Return mark value mismatch (controller vs OVN)
- OVN LRP not setting mark
- nftables chain recreated without return mark rule

---

### Issue 5: Stale rules after service deletion

**Symptoms**:
```bash
# EgressService deleted but IP rules and nftables elements remain
ip rule show | grep 5000
# Shows rules for deleted service

nft list map ip ovn-kubernetes egress-service-snat-v4
# Shows elements for deleted service
```

**Diagnosis**:

1. **Check if service still exists**:
   ```bash
   kubectl get egressservice my-service
   # Should be: Error from server (NotFound)
   ```

2. **Check controller logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "delete.*my-service"
   # Should show deletion event processed
   ```

3. **Check for controller errors**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i error | tail -20
   # Look for errors during cleanup
   ```

4. **List stale rules**:
   ```bash
   # IP rules
   ip -4 rule show | grep 5000
   ip -6 rule show | grep 5000

   # nftables elements
   nft list map ip ovn-kubernetes egress-service-snat-v4
   nft list map ip6 ovn-kubernetes egress-service-snat-v6
   ```

**Resolution**:

1. **Restart controller** (triggers repair):
   ```bash
   kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
   # Controller will clean up stale rules on startup
   ```

2. **Manually clean up** (if controller restart doesn't help):
   ```bash
   # Delete IP rules
   ip rule del prio 5000 from 10.244.1.5 table network-1
   ip rule del prio 5000 from 169.254.169.4 sport 30080 table network-1

   # Delete nftables elements
   nft delete element ip ovn-kubernetes egress-service-snat-v4 { 10.244.1.5 }
   ```

3. **Check for finalizers**:
   ```bash
   # If service stuck in terminating state
   kubectl get egressservice my-service -o jsonpath='{.metadata.finalizers}'

   # Remove finalizers if stuck
   kubectl patch egressservice my-service --type=json -p='[{"op": "remove", "path": "/metadata/finalizers"}]'
   ```

4. **Force reconciliation of remaining services**:
   ```bash
   # List all EgressServices
   kubectl get egressservice --all-namespaces

   # Trigger reconciliation
   for es in $(kubectl get egressservice -o name); do
       kubectl annotate $es force-reconcile=$(date +%s)
   done
   ```

**Common Causes**:
- Controller was not running during deletion
- Cleanup failed due to permission error
- IP rule deletion failed (network error)
- nftables transaction failed
- Service cache marked as stale but not reconciled

**Prevention**:
- Ensure controller is running before deleting services
- Monitor controller logs for cleanup errors
- Use repair logic on controller restart to clean up stale rules

---

## Metrics

The EgressService node controller exposes Prometheus metrics on port **9107** (shared with other node controllers).

### Common Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `controller_reconcile_duration_seconds` | Histogram | Time to reconcile an EgressService (labels: `controller="egressservice-node"`) |
| `controller_reconcile_errors_total` | Counter | Total reconciliation errors (labels: `controller="egressservice-node"`, `error_type`) |
| `controller_queue_depth` | Gauge | Current work queue depth (labels: `controller="egressservice-node"`) |
| `controller_queue_adds_total` | Counter | Total items added to queue (labels: `controller="egressservice-node"`) |
| `controller_queue_retries_total` | Counter | Total retried items (labels: `controller="egressservice-node"`) |

### Controller-Specific Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `egressservice_node_snat_rules_total` | Gauge | Total nftables SNAT map elements (labels: `family="ipv4\|ipv6"`) |
| `egressservice_node_ip_rules_total` | Gauge | Total IP routing rules (labels: `family="ipv4\|ipv6"`, `type="endpoint\|nodeport"`) |
| `egressservice_node_services_total` | Gauge | Total services configured (labels: `has_lb_ip="true\|false"`) |
| `egressservice_node_nftables_operations_total` | Counter | Total nftables operations (labels: `operation="add\|delete"`, `result="success\|error"`) |
| `egressservice_node_ip_rule_operations_total` | Counter | Total IP rule operations (labels: `operation="add\|delete"`, `family="ipv4\|ipv6"`, `result="success\|error"`) |
| `egressservice_node_repair_duration_seconds` | Histogram | Time to complete repair (startup) |

### Example Queries

```promql
# Reconciliation latency (p95)
histogram_quantile(0.95,
  rate(controller_reconcile_duration_seconds_bucket{controller="egressservice-node"}[5m])
)

# Error rate
rate(controller_reconcile_errors_total{controller="egressservice-node"}[5m])

# Total SNAT rules per family
sum by (family) (egressservice_node_snat_rules_total)

# IP rule operation success rate
sum(rate(egressservice_node_ip_rule_operations_total{result="success"}[5m]))
/
sum(rate(egressservice_node_ip_rule_operations_total[5m]))

# Services configured with LoadBalancer IP
egressservice_node_services_total{has_lb_ip="true"}
```

### Alerts

Recommended Prometheus alerts:

```yaml
groups:
- name: egressservice-node
  rules:
  - alert: EgressServiceNodeHighErrorRate
    expr: |
      rate(controller_reconcile_errors_total{controller="egressservice-node"}[5m]) > 0.1
    for: 10m
    labels:
      severity: warning
    annotations:
      summary: "High error rate in EgressService node controller"
      description: "Node {{ $labels.node }} has {{ $value }} errors/s"

  - alert: EgressServiceNodeStalledQueue
    expr: |
      controller_queue_depth{controller="egressservice-node"} > 100
    for: 15m
    labels:
      severity: warning
    annotations:
      summary: "EgressService node controller queue is stalled"
      description: "Queue depth is {{ $value }} for 15 minutes"

  - alert: EgressServiceNodeNftablesFailure
    expr: |
      rate(egressservice_node_nftables_operations_total{result="error"}[5m]) > 0
    for: 5m
    labels:
      severity: critical
    annotations:
      summary: "nftables operations failing"
      description: "{{ $value }} nftables errors/s on node {{ $labels.node }}"

  - alert: EgressServiceNodeIPRuleFailure
    expr: |
      rate(egressservice_node_ip_rule_operations_total{result="error"}[5m]) > 0
    for: 5m
    labels:
      severity: critical
    annotations:
      summary: "IP rule operations failing"
      description: "{{ $value }} IP rule errors/s on node {{ $labels.node }}"
```

---

## Testing

### Unit Tests

```bash
# Run all EgressService node controller tests
make test WHAT=./go-controller/pkg/node/controllers/egressservice

# Run specific test
make test WHAT=./go-controller/pkg/node/controllers/egressservice GINKGO_FOCUS="repair"
```

**Test Coverage**:
- Controller initialization
- EgressService reconciliation
- Service event handling
- EndpointSlice event handling
- nftables SNAT map management
- IP routing rule management
- NodePort IP rule creation (ETP=Local)
- Return mark handling
- Repair logic
- Cleanup on service deletion
- NoSNAT mode

### Integration Tests

```bash
# Run integration tests with nftables mock
make test-integration WHAT=./go-controller/pkg/node/controllers/egressservice
```

**Test Scenarios**:
- Create/update/delete EgressService
- LoadBalancer IP changes
- Endpoint IP changes
- Network changes
- ETP=Local NodePort configuration
- Stale rule cleanup
- Multiple services

### E2E Tests

```bash
# Run E2E tests
make test-e2e GINKGO_FOCUS="EgressService"
```

**Test Scenarios**:
```ginkgo
Describe("EgressService Node Controller", func() {
    It("should SNAT endpoint traffic to LoadBalancer IP", func() {
        // Create EgressService and Service
        // Verify nftables map elements created
        // Verify pod egress traffic uses LoadBalancer IP
    })

    It("should route traffic to correct network", func() {
        // Create EgressService with custom network
        // Verify IP routing rules created
        // Verify traffic uses custom network routing
    })

    It("should handle NodePort with ETP=Local", func() {
        // Create Service with ETP=Local
        // Verify NodePort IP rules created
        // Verify NodePort traffic works
    })

    It("should skip SNAT for OVN-marked traffic", func() {
        // Verify return mark rule exists
        // Send traffic to other node (OVN sets mark)
        // Verify traffic not SNATed
    })

    It("should clean up stale rules on startup", func() {
        // Create stale IP rules and nftables elements
        // Restart controller
        // Verify stale rules deleted
    })
})
```

### Manual Testing

1. **Create EgressService**:
   ```bash
   cat <<EOF | kubectl apply -f -
   apiVersion: k8s.ovn.org/v1
   kind: EgressService
   metadata:
     name: test-egressservice
     namespace: default
   spec:
     sourceIPBy: LoadBalancerIP
     nodeSelector:
       matchLabels:
         egress-node: "true"
   ---
   apiVersion: v1
   kind: Service
   metadata:
     name: test-egressservice
     namespace: default
   spec:
     type: LoadBalancer
     selector:
       app: test
     ports:
     - port: 80
       targetPort: 8080
   EOF
   ```

2. **Label node**:
   ```bash
   kubectl label node <node-name> egress-node=true
   ```

3. **Wait for LoadBalancer IP**:
   ```bash
   kubectl get svc test-egressservice -w
   # Wait for EXTERNAL-IP
   ```

4. **Verify nftables SNAT rules**:
   ```bash
   nft list map ip ovn-kubernetes egress-service-snat-v4
   # Should show endpoint → LoadBalancer IP mappings
   ```

5. **Verify IP routing rules**:
   ```bash
   ip rule show | grep 5000
   # Should show rules for endpoint IPs and cluster IP
   ```

6. **Test traffic from pod**:
   ```bash
   kubectl exec -it test-pod -- curl -v http://httpbin.org/ip
   # Response should show LoadBalancer IP as origin
   ```

7. **Cleanup**:
   ```bash
   kubectl delete egressservice test-egressservice
   kubectl delete svc test-egressservice

   # Verify cleanup
   nft list map ip ovn-kubernetes egress-service-snat-v4
   ip rule show | grep 5000
   # Should be empty
   ```

---

## References

### Related Controllers

- **[EgressService Cluster Controller](../cluster-manager/egressservice-cluster.md)** - Assigns service to egress node
- **[EgressService Zone Controller](../ovn-controller/egressservice-zone-controller.md)** - Configures OVN routing (Logical Router Policies)
- **[Services Controller](../ovn-controller/services-controller.md)** - Manages service load balancing

### Related Concepts

- **[EgressIP Node Controller](egressip-node-controller.md)** - Similar node-level configuration for EgressIP
- **[User Defined Node Network Controller](userdefinednode-network-controller.md)** - VRF and routing for User Defined Networks

<!-- Future Feature Documentation (Phase 4):
- EgressService Architecture: docs/features/egress-service.md
- nftables Integration: docs/features/nftables.md
- IP Routing: docs/features/ip-routing.md
-->

### External References

- **nftables**: https://wiki.nftables.org/
- **iproute2**: https://man7.org/linux/man-pages/man8/ip-rule.8.html
- **OVN Return Mark**: https://github.com/ovn-org/ovn-kubernetes/pull/3064

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial EgressService node controller documentation |

---

**Navigation**: [Controllers Index](../index.md) | [Node Controllers](../index.md#node-level-controllers-ovnkube-node)

<!-- code-validated: d1130b92a 2026-12-01 -->
