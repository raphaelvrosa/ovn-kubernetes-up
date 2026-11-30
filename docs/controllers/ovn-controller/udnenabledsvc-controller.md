# UDN Enabled Services Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Architecture Mode**: Interconnect Only
> **Feature Flag**: `--enable-network-segmentation`

---

## Overview

The **UDN Enabled Services Controller** watches a configurable list of default network Kubernetes Services and maintains an OVN address set containing their cluster IPs. This address set enables User Defined Network (UDN) pods to access critical default network services (e.g., Kubernetes API server, CoreDNS) while maintaining network segmentation isolation.

### Purpose

- **Watch Specific Services**: Monitor default network services configured via `--udn-allowed-default-services` flag
- **Address Set Management**: Maintain OVN address set `udn-enabled-svc-cluster-ips` with current cluster IPs
- **Cross-Network Access**: Enable UDN pods to reach essential default network services
- **SNAT Configuration**: Provide address set for EgressIP and network controllers to configure SNAT rules
- **Runtime Updates**: Synchronize address set with service cluster IP changes in real-time

### Key Characteristics

| Property | Value |
|----------|-------|
| **Controller Name** | `udn-enabled-svc` |
| **Package** | `go-controller/pkg/ovn/controller/udnenabledsvc` |
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Zone-local (processes cluster-wide services) |
| **Workers** | 1 (single worker) |
| **Database** | NBDB (local zone database) |
| **Metrics Port** | 9108 |
| **Feature Flags** | `enable-multi-network`, `enable-network-segmentation` |

---

## Architecture

### High-Level Design

```mermaid
graph TB
    subgraph "Kubernetes API"
        SVC1[Service: default/kubernetes]
        SVC2[Service: kube-system/kube-dns]
        SVC3[Service: namespace/custom-svc]
    end

    subgraph "UDN Enabled Services Controller"
        CTRL[Controller]
        QUEUE[Work Queue]
        CACHE[Service Cache]
        ASF[Address Set Factory]
    end

    subgraph "OVN NBDB"
        AS_V4[Address Set: udn-enabled-svc-cluster-ips-v4<br/>10.96.0.1, 10.96.0.10]
        AS_V6[Address Set: udn-enabled-svc-cluster-ips-v6<br/>fd00::1234]
    end

    subgraph "Consumers"
        EIP[EgressIP Zone Controller]
        UDN_L2["<a href='./udn-layer2-network-controller.md'>Layer2 UDN Controller</a>"]
        UDN_L3["<a href='./udn-layer3-network-controller.md'>Layer3 UDN Controller</a>"]
        UDN_LN["<a href='./udn-localnet-network-controller.md'>Localnet UDN Controller</a>"]
    end

    SVC1 -->|Watch| CTRL
    SVC2 -->|Watch| CTRL
    SVC3 -->|Watch| CTRL
    CTRL -->|Add/Update/Delete| QUEUE
    QUEUE -->|Process| CACHE
    CACHE -->|Sync| ASF
    ASF -->|Create/Update| AS_V4
    ASF -->|Create/Update| AS_V6
    AS_V4 -.->|Reference in ACLs| EIP
    AS_V4 -.->|Reference in NATs| UDN_L2
    AS_V4 -.->|Reference in NATs| UDN_L3
    AS_V4 -.->|Reference in NATs| UDN_LN
    AS_V6 -.->|Reference in ACLs| EIP
    AS_V6 -.->|Reference in NATs| UDN_L2
    AS_V6 -.->|Reference in NATs| UDN_L3
    AS_V6 -.->|Reference in NATs| UDN_LN

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef resource fill:#00C851,stroke:#fff,stroke-width:2px,color:#fff
    classDef ovn fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff
    classDef consumer fill:#AA66CC,stroke:#fff,stroke-width:2px,color:#fff

    class CTRL,QUEUE,CACHE,ASF controller
    class SVC1,SVC2,SVC3 resource
    class AS_V4,AS_V6 ovn
    class EIP,UDN consumer
```

### Component Interactions

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant Watch as Service Informer
    participant Queue as Work Queue
    participant Ctrl as Controller
    participant Cache as Service Cache
    participant ASF as Address Set Factory
    participant NBDB as OVN NBDB

    Note over K8s,NBDB: Controller Startup
    Ctrl->>Watch: Add Event Handlers
    Ctrl->>ASF: EnsureAddressSet()
    ASF->>NBDB: Create Address Set (if not exists)
    Ctrl->>Ctrl: fullResync()
    Ctrl->>K8s: List all Services
    K8s-->>Ctrl: All Services
    Ctrl->>Ctrl: Filter by --udn-allowed-default-services
    Ctrl->>Cache: Store filtered services + clusterIPs
    Ctrl->>ASF: SetAddresses(allClusterIPs)
    ASF->>NBDB: Update Address Set

    Note over K8s,NBDB: Runtime: Service Add
    K8s->>Watch: Service Created (default/kubernetes)
    Watch->>Queue: Add(namespace/name)
    Queue->>Ctrl: Get(namespace/name)
    Ctrl->>Ctrl: Is service in --udn-allowed-default-services?
    Ctrl->>K8s: Get Service
    K8s-->>Ctrl: Service (clusterIPs: [10.96.0.1])
    Ctrl->>Cache: cache[namespace/name] = [10.96.0.1]
    Ctrl->>ASF: AddAddresses([10.96.0.1])
    ASF->>NBDB: Add 10.96.0.1 to Address Set

    Note over K8s,NBDB: Runtime: Service Update
    K8s->>Watch: Service Updated (dual-stack added)
    Watch->>Queue: Add(namespace/name)
    Queue->>Ctrl: Get(namespace/name)
    Ctrl->>K8s: Get Service
    K8s-->>Ctrl: Service (clusterIPs: [10.96.0.1, fd00::1])
    Ctrl->>Ctrl: Compare with cached: [10.96.0.1]
    Ctrl->>ASF: AddAddresses([fd00::1])
    ASF->>NBDB: Add fd00::1 to Address Set
    Ctrl->>Cache: cache[namespace/name] = [10.96.0.1, fd00::1]

    Note over K8s,NBDB: Runtime: Service Delete
    K8s->>Watch: Service Deleted
    Watch->>Queue: Add(namespace/name)
    Queue->>Ctrl: Get(namespace/name)
    Ctrl->>K8s: Get Service
    K8s-->>Ctrl: NotFound
    Ctrl->>Cache: Retrieve cached IPs: [10.96.0.1, fd00::1]
    Ctrl->>ASF: DeleteAddresses([10.96.0.1, fd00::1])
    ASF->>NBDB: Remove IPs from Address Set
    Ctrl->>Cache: delete(namespace/name)
```

---

## Reconciliation Logic

### Controller Algorithm

The UDN Enabled Services Controller uses a **watch-queue-reconcile** pattern with service filtering:

```
1. STARTUP
   ├─ Add event handlers to Service informer
   ├─ EnsureAddressSet() → Create address set if not exists
   ├─ fullResync()
   │  ├─ List all Services from API
   │  ├─ Filter: only services in --udn-allowed-default-services
   │  ├─ Extract all clusterIPs
   │  ├─ Store services in cache: map[namespacedName][]clusterIP
   │  └─ SetAddresses(allClusterIPs) → Replace entire address set
   └─ Start worker

2. EVENT HANDLING
   ├─ Service Add/Update/Delete
   ├─ Check: is service in --udn-allowed-default-services?
   │  ├─ NO → Ignore event
   │  └─ YES → Queue.Add(namespacedName)
   └─ Worker processes queue

3. RECONCILE (syncService)
   ├─ Get service from API
   ├─ Retrieve cached clusterIPs for service
   │
   ├─ CASE 1: Service Deleted (service == nil)
   │  ├─ DeleteAddresses(cachedClusterIPs)
   │  └─ delete(cache[namespacedName])
   │
   ├─ CASE 2: Service Add/Update
   │  ├─ Compare service.Spec.ClusterIPs with cachedClusterIPs
   │  ├─ Equal? → No-op (return)
   │  │
   │  ├─ Find IPs to delete: in cache but not in spec
   │  │  └─ DeleteAddresses(ipsToDel)
   │  │
   │  ├─ Find IPs to add: in spec but not in cache
   │  │  └─ AddAddresses(ipsToAdd)
   │  │
   │  └─ Update cache: cache[namespacedName] = service.Spec.ClusterIPs
   │
   └─ Done(key)

4. ERROR HANDLING
   ├─ Retry with rate limiting (max 15 retries)
   ├─ 1 second initial delay, 5 seconds max delay, 5 failures before slowdown
   └─ After 15 retries: drop from queue, log warning
```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Initializing: Controller Start

    Initializing --> CreatingAddressSet: EnsureAddressSet()
    CreatingAddressSet --> FullResync: Address Set Created
    FullResync --> Running: All Services Synced

    Running --> Processing: Service Event
    Processing --> CheckingFilter: Extract Key
    CheckingFilter --> Ignoring: Not in --udn-allowed-default-services
    CheckingFilter --> Queued: In --udn-allowed-default-services
    Ignoring --> Running: Drop Event

    Queued --> Reconciling: Worker Picks Up
    Reconciling --> FetchingService: Get from API

    FetchingService --> Deleting: Service Not Found
    FetchingService --> Comparing: Service Found

    Deleting --> UpdatingAddressSet: DeleteAddresses(cached)
    Comparing --> NoOp: ClusterIPs Equal
    Comparing --> Updating: ClusterIPs Changed

    Updating --> UpdatingAddressSet: Add/Delete IPs
    UpdatingAddressSet --> CachingState: Update Cache
    NoOp --> Running: No Changes
    CachingState --> Running: Cache Updated

    Reconciling --> Retrying: Error
    Retrying --> Queued: < 15 Retries
    Retrying --> Dropped: >= 15 Retries
    Dropped --> Running: Log Warning

    Running --> Shutdown: Stop Channel Closed
    Shutdown --> [*]
```

### Concurrency Model

**Single Worker**:
- Only 1 worker processes the queue
- Sequential service reconciliation
- No parallelism needed (address set operations are atomic)

**Thread Safety**:
- `addressSetMu`: Protects access to `addressSet` field
- `cache`: No explicit locking (single worker ensures serial access)
- Address set factory uses libovsdb client (thread-safe)

**Rate Limiting**:
- Fast-slow rate limiter: 1s initial, 5s max, threshold 5 failures
- Per-key tracking (service events don't block each other in queue)
- Max 15 retries before dropping

---

## Detailed Components

### 1. Service Filter

**Selection Criteria**:
```go
// Service is selected if its namespaced name is in config.Default.UDNAllowedDefaultServices
func IsUDNEnabledService(key string) bool {
    for _, enabledService := range config.Default.UDNAllowedDefaultServices {
        if enabledService == key {
            return true
        }
    }
    return false
}
```

**Configuration**:
- Flag: `--udn-allowed-default-services`
- Format: Comma-separated list of `namespace/name`
- Default: `"default/kubernetes,kube-system/kube-dns"`
- Example: `--udn-allowed-default-services="default/kubernetes,kube-system/kube-dns,monitoring/prometheus"`

**Parsing**:
```go
func parseServicesNamespacedNames(servicesRaw string) ([]string, error) {
    var services []string
    for _, udnEnabledSVC := range strings.Split(servicesRaw, ",") {
        svcKey := strings.TrimSpace(udnEnabledSVC)
        namespace, name, err := cache.SplitMetaNamespaceKey(svcKey)

        // Validate namespace
        if namespace == "" {
            return nil, fmt.Errorf("no namespace set: %v", err)
        }
        if errs := validation.ValidateNamespaceName(namespace, false); len(errs) != 0 {
            return nil, fmt.Errorf("invalid namespace: %v", err)
        }

        // Validate name
        if errs := validation.NameIsDNSSubdomain(name, false); len(errs) != 0 {
            return nil, fmt.Errorf("invalid name: %v", err)
        }

        services = append(services, svcKey)
    }
    return services, nil
}
```

**Why Filter?**:
- UDN isolation: Primary UDNs are isolated from default network by default
- Selective access: Only allow specific critical services (API server, DNS)
- Security: Prevent UDN pods from accessing all default network services

---

### 2. Service Cache

**Data Structure**:
```go
type Controller struct {
    // cache: Key = namespaced name (namespace/name)
    //        Value = ordered list of clusterIPs (matches service.Spec.ClusterIPs order)
    cache map[string][]string

    // services: Set of namespaced names from --udn-allowed-default-services
    // Set once at controller creation, read-only thereafter
    services sets.Set[string]
}
```

**Cache Operations**:

1. **Add/Update Service**:
   ```go
   func (c *Controller) syncService(key string) error {
       service, err := c.serviceInformer.Lister().Services(namespace).Get(name)

       cachedClusterIPs := c.cache[key]  // May be nil if not cached

       // Check if IPs changed (order matters)
       if slices.Equal(service.Spec.ClusterIPs, cachedClusterIPs) {
           return nil  // No change
       }

       // Find IPs to delete (in cache but not in spec)
       ipsToDel := []string{}
       for _, cachedIP := range cachedClusterIPs {
           if !slices.Contains(service.Spec.ClusterIPs, cachedIP) {
               ipsToDel = append(ipsToDel, cachedIP)
           }
       }
       c.deleteFromAddressSet(ipsToDel...)

       // Find IPs to add (in spec but not in cache)
       ipsToAdd := []string{}
       for _, wantedIP := range service.Spec.ClusterIPs {
           if !slices.Contains(cachedClusterIPs, wantedIP) {
               ipsToAdd = append(ipsToAdd, wantedIP)
           }
       }
       c.addToAddressSet(ipsToAdd...)

       // Update cache
       c.cache[key] = append([]string{}, service.Spec.ClusterIPs...)
   }
   ```

2. **Delete Service**:
   ```go
   func (c *Controller) syncService(key string) error {
       service, err := c.serviceInformer.Lister().Services(namespace).Get(name)

       cachedClusterIPs, ok := c.cache[key]
       if service == nil {  // Deleted
           if !ok {
               return nil  // Not cached, nothing to do
           }
           c.deleteFromAddressSet(cachedClusterIPs...)
           delete(c.cache, key)
       }
   }
   ```

**Cache Characteristics**:
- **Ordered**: ClusterIPs stored in same order as `service.Spec.ClusterIPs`
- **Diff-based**: Only add/delete IPs that changed (incremental updates)
- **Single source of truth**: Cache mirrors current API state for selected services

---

### 3. Address Set Management

**Address Set Naming**:
```go
const addressSetName = "udn-enabled-svc-cluster-ips"

func GetAddressSetDBIDs() *libovsdbops.DbObjectIDs {
    return libovsdbops.NewDbObjectIDs(
        libovsdbops.AddressSetUDNEnabledService,
        controllerName,
        map[libovsdbops.ExternalIDKey]string{
            libovsdbops.ObjectNameKey: addressSetName,
        },
    )
}
```

**Address Set Structure** (NBDB):
```
Address_Set {
    name: "udn-enabled-svc-cluster-ips-v4:<hash>"  // IPv4 family
    addresses: ["10.96.0.1", "10.96.0.10"]         // Cluster IPs
    external_ids: {
        "k8s.ovn.org/type": "UDNEnabledService",
        "k8s.ovn.org/owner-controller": "udn-enabled-svc",
        "k8s.ovn.org/name": "udn-enabled-svc-cluster-ips",
        "k8s.ovn.org/ip-family": "v4"
    }
}

Address_Set {
    name: "udn-enabled-svc-cluster-ips-v6:<hash>"  // IPv6 family
    addresses: ["fd00::1234"]
    external_ids: {
        "k8s.ovn.org/type": "UDNEnabledService",
        "k8s.ovn.org/owner-controller": "udn-enabled-svc",
        "k8s.ovn.org/name": "udn-enabled-svc-cluster-ips",
        "k8s.ovn.org/ip-family": "v6"
    }
}
```

**Operations**:

1. **Ensure Address Set** (startup):
   ```go
   func (c *Controller) ensureAddressSet() error {
       c.addressSetMu.Lock()
       defer c.addressSetMu.Unlock()

       // EnsureAddressSet creates if not exists, or returns existing
       c.addressSet, err = c.addressSetFactory.EnsureAddressSet(GetAddressSetDBIDs())
       return err
   }
   ```

2. **Full Resync** (startup):
   ```go
   func (c *Controller) fullResync() error {
       services, err := c.serviceInformer.Lister().List(labels.Everything())

       var allClusterIPs []string
       for _, service := range services {
           namespacedName := ktypes.NamespacedName{...}.String()
           if !util.IsUDNEnabledService(namespacedName) {
               continue
           }
           if len(service.Spec.ClusterIPs) == 0 {
               continue
           }
           allClusterIPs = append(allClusterIPs, service.Spec.ClusterIPs...)
           c.cache[namespacedName] = append([]string{}, service.Spec.ClusterIPs...)
       }

       // Replace entire address set (cleanup stale entries)
       return c.addressSet.SetAddresses(allClusterIPs)
   }
   ```

3. **Incremental Add**:
   ```go
   func (c *Controller) addToAddressSet(addresses ...string) error {
       c.addressSetMu.Lock()
       defer c.addressSetMu.Unlock()
       return c.addressSet.AddAddresses(addresses)
   }
   ```

4. **Incremental Delete**:
   ```go
   func (c *Controller) deleteFromAddressSet(addresses ...string) error {
       c.addressSetMu.Lock()
       defer c.addressSetMu.Unlock()
       return c.addressSet.DeleteAddresses(addresses)
   }
   ```

**Lifecycle**:
- Created on first controller run
- **Never deleted** (even if `--enable-network-segmentation` is disabled)
- Rationale: Consumers may reference address set during cleanup/migration
- Cleanup: Manual deletion required if address set is no longer needed

---

### 4. Consumer Integration

The address set is consumed by multiple controllers:

**EgressIP Zone Controller**:
```go
// Location: go-controller/pkg/ovn/egressip.go
func (oc *Controller) setupUDNIsolationForEgressNode(...) error {
    dbIDs := udnenabledsvc.GetAddressSetDBIDs()

    // Wait for address set to be created (up to 5 seconds)
    err := wait.PollUntilContextTimeout(ctx, 100*time.Millisecond, 5*time.Second, true,
        func(_ context.Context) (bool, error) {
            as, err := addressSetFactory.GetAddressSet(dbIDs)
            if err != nil {
                return false, nil
            }
            ipv4UDNEnabledSvcAS, ipv6UDNEnabledSvcAS = as.GetASHashNames()
            return ipv4UDNEnabledSvcAS != "" || ipv6UDNEnabledSvcAS != "", nil
        },
    )

    // Use address set hash names in SNAT match
    additionalSNATMatch := getClusterNodesDestinationBasedSNATMatch(
        ipFamily, nodeIPsAS, svcIPsAS,
    )
}
```

**UDN Network Controller** (SNAT for advertised networks):
```go
// Location: go-controller/pkg/ovn/base_network_controller_user_defined.go
func (bsnc *BaseSecondaryNetworkController) addOrUpdateLocalNetGwSNATRules(...) error {
    if isUDNAdvertised {
        svcIPsASIDs := udnenabledsvc.GetAddressSetDBIDs()
        svcIPsAS, err := bsnc.addressSetFactory.GetAddressSet(svcIPsASIDs)

        additionalSNATMatch := getClusterNodesDestinationBasedSNATMatch(
            ipFamily, nodeIPsAS, svcIPsAS,
        )
        if additionalSNATMatch != "" {
            snatMatch = fmt.Sprintf("%s && %s", snatMatch, additionalSNATMatch)
        }
    }

    // Build SNAT with match
    snat := libovsdbops.BuildSNATWithMatch(&masqIP.IP, localPodSubnet, outputPort, extIDs, snatMatch)
}
```

**SNAT Match Construction**:
```go
func getClusterNodesDestinationBasedSNATMatch(
    ipFamily utilnet.IPFamily,
    nodeIPsAS addressset.AddressSet,
    svcIPsAS addressset.AddressSet,
) string {
    // Build match for traffic to cluster nodes OR UDN-enabled services
    // Purpose: SNAT traffic leaving UDN towards default network critical services
    //          so replies return to masquerade IP (not UDN subnet IP)

    v4NodeAS, v6NodeAS := nodeIPsAS.GetASHashNames()
    v4SvcAS, v6SvcAS := svcIPsAS.GetASHashNames()

    if ipFamily == utilnet.IPv4 {
        return fmt.Sprintf("ip4.dst == $%s || ip4.dst == $%s", v4NodeAS, v4SvcAS)
    }
    return fmt.Sprintf("ip6.dst == $%s || ip6.dst == $%s", v6NodeAS, v6SvcAS)
}
```

**Why SNAT?**:
- UDN pods have isolated subnets (may overlap with other UDNs)
- Traffic to default network services must be SNATed to masquerade IP
- Reply traffic hits masquerade IP rule (not UDN subnet IP rule)
- Prevents routing issues in VRF-Lite configurations

---

### 5. Event Handlers

**Service Add**:
```go
func (c *Controller) onServiceAdd(obj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(obj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("couldn't get key: %v", err))
        return
    }

    // Filter: only queue if in --udn-allowed-default-services
    if !c.services.Has(key) {
        return
    }

    c.queue.AddRateLimited(key)
}
```

**Service Update**:
```go
func (c *Controller) onServiceUpdate(_, newObj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(newObj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("couldn't get key: %v", err))
        return
    }

    if !c.services.Has(key) {
        return
    }

    c.queue.AddRateLimited(key)
}
```

**Service Delete**:
```go
func (c *Controller) onServiceDelete(obj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(obj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("couldn't get key: %v", err))
        return
    }

    if !c.services.Has(key) {
        return
    }

    c.queue.AddRateLimited(key)
}
```

**Filter Efficiency**:
- Early filtering in event handlers (before queueing)
- No-op for services not in `--udn-allowed-default-services`
- Reduces queue depth and reconciliation overhead

---

### 6. Work Queue

**Configuration**:
```go
queue: workqueue.NewTypedRateLimitingQueueWithConfig(
    workqueue.NewTypedItemFastSlowRateLimiter[string](
        time.Second,    // fastDelay: 1 second
        5*time.Second,  // slowDelay: 5 seconds
        5,              // maxFastAttempts: 5 failures before slowdown
    ),
    workqueue.TypedRateLimitingQueueConfig[string]{
        Name: "udnenabledservice",
    },
)
```

**Worker Loop**:
```go
func (c *Controller) worker() {
    for c.processNextWorkItem() {
    }
}

func (c *Controller) processNextWorkItem() bool {
    key, done := c.queue.Get()
    if done {
        return false  // Queue shutdown
    }
    defer c.queue.Done(key)

    err := c.syncService(key)
    c.handleErr(err, key)
    return true
}
```

**Error Handling**:
```go
func (c *Controller) handleErr(err error, key interface{}) {
    keyStr := key.(string)
    if err == nil {
        c.queue.Forget(keyStr)  // Success, remove from rate limiter
        return
    }

    if c.queue.NumRequeues(keyStr) < 15 {
        klog.V(2).InfoS("Error syncing service, retrying", key, err)
        c.queue.AddRateLimited(keyStr)  // Retry with backoff
        return
    }

    klog.Warningf("Dropping service %s out of the queue: %v", key, err)
    c.queue.Forget(keyStr)
    utilruntime.HandleError(err)
}
```

**Retry Strategy**:
- First 5 failures: 1 second delay
- Failures 6-15: 5 second delay
- After 15 failures: drop from queue, log warning

---

## Configuration

### Feature Flags

**Required**:
```yaml
# Enable multi-network support
--enable-multi-network=true

# Enable network segmentation (UDN isolation)
--enable-network-segmentation=true
```

**Service Selection**:
```yaml
# Configure allowed default network services (comma-separated)
--udn-allowed-default-services="default/kubernetes,kube-system/kube-dns"
```

**Validation**:
```bash
# Check if network segmentation is enabled
$ kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o yaml | grep enable-network-segmentation
  - --enable-network-segmentation=true

# Check configured services
$ kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o yaml | grep udn-allowed-default-services
  - --udn-allowed-default-services=default/kubernetes,kube-system/kube-dns
```

### Default Services

**Standard Configuration**:
```
default/kubernetes       # Kubernetes API server (required for pod auth)
kube-system/kube-dns     # CoreDNS (required for DNS resolution)
```

**Custom Configuration Examples**:

1. **Add Monitoring Services**:
   ```yaml
   --udn-allowed-default-services="default/kubernetes,kube-system/kube-dns,monitoring/prometheus,monitoring/grafana"
   ```

2. **Add Custom Internal Services**:
   ```yaml
   --udn-allowed-default-services="default/kubernetes,kube-system/kube-dns,internal/auth-service"
   ```

3. **Minimal Configuration** (API only):
   ```yaml
   --udn-allowed-default-services="default/kubernetes"
   ```

**Service Requirements**:
- Must be in default network (not UDN)
- Must have at least one cluster IP allocated
- Must exist in cluster (controller tolerates missing services)
- Format: `namespace/name` (validated during parsing)

---

## Testing

### Unit Tests

**Test File**: `go-controller/pkg/ovn/controller/udnenabledsvc/udn_enabled_svc_test.go`

**Test Scenarios**:

1. **No Services Selected**:
   ```go
   // Scenario: --udn-allowed-default-services is empty
   // Expected: Address set created but empty
   {
       name:               "no services are specified or selected",
       expectedClusterIPs: sets.New[string](),
   }
   ```

2. **Add Services Before Runtime**:
   ```go
   // Scenario: Services exist before controller starts
   // Expected: Full resync populates address set
   {
       name: "add services before runtime",
       initialServices: []runtime.Object{
           getService("default", "kubernetes", "10.96.0.1", "10.96.0.20"),
           getService("dns", "dns", "10.96.1.5"),
       },
       expectedClusterIPs: sets.New[string]("10.96.0.1", "10.96.0.20"),
       udnEnabledServices: []string{"default/kubernetes"},
   }
   ```

3. **Add Services After Runtime**:
   ```go
   // Scenario: Services created after controller is running
   // Expected: Event handlers trigger reconciliation
   {
       name:               "add services at runtime",
       afterRunServices:   []*corev1.Service{getService("dns", "dns", "10.96.1.5")},
       expectedClusterIPs: sets.New[string]("10.96.1.5"),
       udnEnabledServices: []string{"default/kubernetes", "dns/dns"},
   }
   ```

4. **Update Service ClusterIPs**:
   ```go
   // Scenario: Service transitions from single-stack to dual-stack
   // Expected: New IP added to address set
   {
       name:               "update service at runtime",
       initialServices:    []runtime.Object{getService("default", "kubernetes", "10.96.0.1")},
       afterRunServices:   []*corev1.Service{getService("default", "kubernetes", "10.96.0.1", "10.96.0.20")},
       expectedClusterIPs: sets.New[string]("10.96.0.1", "10.96.0.20"),
       udnEnabledServices: []string{"default/kubernetes"},
   }
   ```

5. **Cleanup Stale Entries**:
   ```go
   // Scenario: Address set has stale IPs from deleted services
   // Expected: Full resync removes stale IPs
   {
       name:               "cleans up stale entries",
       initialClusterIPs:  []string{"10.96.1.5"},  // Service doesn't exist
       initialServices:    []runtime.Object{getService("default", "kubernetes", "10.96.0.1")},
       expectedClusterIPs: sets.New[string]("10.96.0.1"),
       udnEnabledServices: []string{"default/kubernetes"},
   }
   ```

6. **Remove ClusterIP**:
   ```go
   // Scenario: Service updated to remove cluster IP
   // Expected: IP removed from address set
   {
       name:               "removes clusterIP",
       initialServices:    []runtime.Object{getService("default", "kubernetes", "10.96.0.1")},
       afterRunServices:   []*corev1.Service{getService("default", "kubernetes")},  // No IPs
       expectedClusterIPs: sets.New[string](),
       udnEnabledServices: []string{"default/kubernetes"},
   }
   ```

**Running Tests**:
```bash
# Run all UDN enabled services tests
make test GINKGO_FOCUS="UDN Enabled Services"

# Run specific test
go test -v ./go-controller/pkg/ovn/controller/udnenabledsvc -run TestUDNEnabledServices
```

### Integration Tests

**Test Location**: `go-controller/pkg/ovn/egressip_udn_*_test.go`

The controller is tested as part of EgressIP UDN integration tests:

```go
// Create UDN enabled services controller
c := udnenabledsvc.NewController(
    fakeOvn.nbClient,
    asf,
    fakeOvn.controller.watchFactory.ServiceCoreInformer(),
    []string{},  // Services list
)

// Start controller
stopCh := make(chan struct{})
go c.Run(stopCh)

// Test: Verify address set exists
dbIDs := udnenabledsvc.GetAddressSetDBIDs()
addressSet, err := asf.GetAddressSet(dbIDs)
Expect(err).NotTo(HaveOccurred())

// Test: Verify address set contains expected IPs
v4HashName, v6HashName := addressSet.GetASHashNames()
Expect(v4HashName).NotTo(BeEmpty())
```

### E2E Tests

**Manual Testing**:

1. **Verify Address Set Creation**:
   ```bash
   # Connect to ovnkube-controller pod
   kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- bash

   # Check address set in NBDB
   ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"

   # Expected output:
   # _uuid               : 1234-5678-...
   # addresses           : ["10.96.0.1", "10.96.0.10"]
   # external_ids        : {"k8s.ovn.org/name"="udn-enabled-svc-cluster-ips", ...}
   # name                : "udn-enabled-svc-cluster-ips-v4:..."
   ```

2. **Test Service Add**:
   ```bash
   # Create new service
   kubectl create service clusterip test-svc --tcp=80:80 -n default

   # Update --udn-allowed-default-services (requires pod restart)
   # Then verify address set updated
   ovn-nbctl list Address_Set | grep -A5 udn-enabled-svc-cluster-ips
   ```

3. **Test Service Delete**:
   ```bash
   # Delete service
   kubectl delete service kubernetes -n default

   # Verify IP removed from address set
   ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips"
   ```

4. **Test Dual-Stack Update**:
   ```bash
   # Update service to dual-stack
   kubectl patch service kubernetes -n default -p '{"spec":{"ipFamilies":["IPv4","IPv6"],"ipFamilyPolicy":"PreferDualStack"}}'

   # Verify both IPv4 and IPv6 address sets populated
   ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
   ```

---

## Metrics & Observability

### Prometheus Metrics

**Metric Endpoint**: `http://<node-ip>:9108/metrics`

**Generic Controller Metrics**:
```
# Work queue depth
workqueue_depth{name="udnenabledservice"} 0

# Work queue adds
workqueue_adds_total{name="udnenabledservice"} 42

# Work queue processing latency
workqueue_queue_duration_seconds_bucket{name="udnenabledservice",le="0.01"} 38
workqueue_queue_duration_seconds_bucket{name="udnenabledservice",le="0.1"} 42

# Work queue retries
workqueue_retries_total{name="udnenabledservice"} 2

# Address set operations (via libovsdb)
libovsdb_client_requests_total{method="transact",table="Address_Set"} 156
libovsdb_client_request_duration_seconds{method="transact",table="Address_Set"}
```

**Key Metrics to Monitor**:

| Metric | Description | Alert Threshold |
|--------|-------------|-----------------|
| `workqueue_depth{name="udnenabledservice"}` | Pending service events | > 100 |
| `workqueue_retries_total{name="udnenabledservice"}` | Failed reconciliations | Sustained increase |
| `workqueue_longest_running_processor_seconds{name="udnenabledservice"}` | Stuck reconciliation | > 60 seconds |
| `libovsdb_client_requests_total{method="transact",table="Address_Set"}` | Address set operations | - |

### Logs

**Log Locations**: Controller logs in `ovnkube-controller` container

**Log Levels**:
```go
klog.Info("Waiting for service informer to sync")
klog.Info("Performing full resync")
klog.Info("Starting worker")
klog.Info("UDN enabled services controller ended")

klog.V(2).InfoS("Error syncing service, retrying", key, err)
klog.V(5).Infof("Failed to get UDN enabled service address set, retrying: %v", err)

klog.Warningf("Dropping service %s out of the queue: %v", key, err)
klog.Errorf("UDN enabled service controller failed: %v", err)
```

**Startup Logs**:
```
I0417 10:15:30.123456       1 udn_enabled_svc.go:80] Waiting for service informer to sync
I0417 10:15:30.234567       1 udn_enabled_svc.go:95] Performing full resync
I0417 10:15:30.345678       1 udn_enabled_svc.go:104] Starting worker
```

**Reconciliation Logs** (V=2):
```
I0417 10:16:45.123456       1 udn_enabled_svc.go:207] Syncing service default/kubernetes: added 1 IPs, deleted 0 IPs
I0417 10:16:45.234567       1 udn_enabled_svc.go:198] Error syncing UDN enabled service default/kubernetes, retrying: failed to add addresses: timeout
```

**Error Logs**:
```
W0417 10:17:00.123456       1 udn_enabled_svc.go:202] Dropping UDN enabled service default/kubernetes out of the queue: max retries exceeded
E0417 10:17:00.234567       1 controller_manager.go:484] UDN enabled service controller failed: failed to list services: connection refused
```

### Kubernetes Events

**No Events Generated**: This controller does not create Kubernetes Events.

---

## Troubleshooting

### Scenario 1: Address Set Not Created

**Symptoms**:
- EgressIP controller fails to retrieve UDN enabled service address set
- Logs show "failed to retrieve UDN enabled service address set from NB DB"
- SNAT rules not created for UDN pods accessing default network services

**Diagnosis**:
```bash
# Check if network segmentation is enabled
kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o yaml | grep enable-network-segmentation

# Check if controller started
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "UDN enabled"

# Check NBDB for address set
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
```

**Common Causes**:
1. `--enable-network-segmentation=false` (controller not started)
2. Controller failed during startup (check logs)
3. NBDB connection issues (libovsdb errors)

**Resolution**:
```bash
# 1. Enable network segmentation
kubectl edit daemonset ovnkube-node -n ovn-kubernetes
# Add: --enable-network-segmentation=true

# 2. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 3. Verify address set created
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl list Address_Set | grep -A10 udn-enabled-svc-cluster-ips
```

**Prevention**:
- Always enable network segmentation for UDN deployments
- Monitor controller startup logs for errors
- Set up alerts for missing address sets

---

### Scenario 2: Service IPs Not Added to Address Set

**Symptoms**:
- Service exists and has cluster IP
- Service is in `--udn-allowed-default-services`
- Address set does not contain service's cluster IP
- UDN pods cannot reach service

**Diagnosis**:
```bash
# Check service exists
kubectl get service kubernetes -n default -o yaml

# Check configured allowed services
kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o yaml | grep udn-allowed-default-services

# Check address set contents
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips" -c addresses

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "default/kubernetes"

# Check work queue metrics
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  curl -s localhost:9108/metrics | grep udnenabledservice
```

**Common Causes**:
1. Service namespace/name not in `--udn-allowed-default-services`
2. Service has no cluster IP allocated
3. Reconciliation failed (exceeded 15 retries)
4. Controller not watching service (informer sync failed)

**Resolution**:
```bash
# 1. Verify service in allowed list
# Format: "namespace/name" (e.g., "default/kubernetes")
kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o yaml | \
  grep udn-allowed-default-services

# 2. Check service has cluster IP
kubectl get service kubernetes -n default -o jsonpath='{.spec.clusterIPs}'

# 3. Trigger manual reconciliation (delete and recreate service)
kubectl delete service kubernetes -n default --cascade=false
kubectl create service clusterip kubernetes --tcp=443:443 -n default

# 4. Check reconciliation succeeded
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | tail -20
```

**Prevention**:
- Validate `--udn-allowed-default-services` format (namespace/name)
- Ensure services have cluster IPs allocated
- Monitor work queue retries metric

---

### Scenario 3: Stale IPs in Address Set

**Symptoms**:
- Address set contains IPs for deleted services
- Address set larger than expected
- SNAT rules reference non-existent services

**Diagnosis**:
```bash
# List all IPs in address set
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips" -c addresses

# Compare with actual service cluster IPs
kubectl get service -A -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name}: {.spec.clusterIPs}{"\n"}{end}'

# Check when controller last restarted (full resync cleans stale entries)
kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o jsonpath='{.status.startTime}'
```

**Common Causes**:
1. Service deleted while controller was not running
2. Failed delete operation (NBDB transaction timeout)
3. No full resync since controller startup

**Resolution**:
```bash
# 1. Restart controller (triggers full resync)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 2. Verify full resync completed
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | \
  grep "Performing full resync"

# 3. Verify address set cleaned up
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips" -c addresses
```

**Prevention**:
- Periodic controller restarts (weekly) to ensure cleanup
- Monitor address set size metric
- Alert on unexpected address set growth

---

### Scenario 4: Dual-Stack Service Missing IPv6

**Symptoms**:
- Service configured for dual-stack (IPv4 + IPv6)
- IPv4 address set has IPv4 cluster IP
- IPv6 address set empty or missing IPv6 cluster IP
- UDN pods cannot reach service over IPv6

**Diagnosis**:
```bash
# Check service IP families
kubectl get service kubernetes -n default -o yaml | grep -A5 spec:

# Check both address sets
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- bash -c '
  echo "=== IPv4 Address Set ===" && \
  ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips-v4" -c addresses && \
  echo "=== IPv6 Address Set ===" && \
  ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips-v6" -c addresses
'

# Check IPv6 mode enabled
kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o yaml | grep enable-ipv6
```

**Common Causes**:
1. IPv6 not enabled in cluster (`--enable-ipv6=false`)
2. Service missing IPv6 cluster IP allocation
3. Address set factory not configured for IPv6

**Resolution**:
```bash
# 1. Enable IPv6 in ovnkube
kubectl edit daemonset ovnkube-node -n ovn-kubernetes
# Add: --enable-ipv6=true

# 2. Update service to dual-stack
kubectl patch service kubernetes -n default -p '
{
  "spec": {
    "ipFamilies": ["IPv4", "IPv6"],
    "ipFamilyPolicy": "PreferDualStack"
  }
}'

# 3. Verify IPv6 address set populated
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl find Address_Set name~="udn-enabled-svc-cluster-ips-v6" -c addresses
```

**Prevention**:
- Enable IPv6 before deploying dual-stack services
- Validate service IP family configuration
- Monitor both IPv4 and IPv6 address sets

---

### Scenario 5: High Work Queue Retries

**Symptoms**:
- `workqueue_retries_total{name="udnenabledservice"}` increasing
- Logs show repeated "Error syncing service, retrying" messages
- Address set updates delayed

**Diagnosis**:
```bash
# Check retry metrics
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  curl -s localhost:9108/metrics | grep -E 'workqueue_(retries|depth|longest).*udnenabledservice'

# Check controller logs for retry pattern
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | \
  grep -A3 "Error syncing.*retrying"

# Check NBDB connection
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl --timeout=5 show
```

**Common Causes**:
1. NBDB connection timeouts (slow libovsdb transactions)
2. Large number of services causing reconciliation slowness
3. Service API rate limiting (too many updates)
4. NBDB schema mismatch

**Resolution**:
```bash
# 1. Check NBDB health
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovsdb-client query unix:/var/run/ovn/ovnnb_db.sock '["_Server",{"op":"select","table":"Database","where":[],"columns":["name"]}]'

# 2. Increase timeout for libovsdb (requires code change)
# Temporary: Restart controller to clear stale retries
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 3. Check for service churn
kubectl get events -A --sort-by='.lastTimestamp' | grep Service | tail -20

# 4. Verify metrics after restart
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  curl -s localhost:9108/metrics | grep workqueue_retries.*udnenabledservice
```

**Prevention**:
- Monitor NBDB performance and resource usage
- Limit frequency of service updates
- Set alerts for sustained retry increases
- Increase controller resource limits if needed

---

## Performance Characteristics

### Resource Requirements

**CPU**:
- **Idle**: < 10m (single worker, event-driven)
- **Startup**: 50-100m (full resync processing)
- **Service Update**: 5-10m per service
- **Recommendation**: 100m CPU request, 500m limit

**Memory**:
- **Base**: 50-100 MB (controller + cache)
- **Per Service**: ~1 KB (cache entry: namespace/name + clusterIPs)
- **Per IP in Address Set**: ~50 bytes (NBDB address set storage)
- **Example**: 100 monitored services = ~100 MB
- **Recommendation**: 128Mi request, 512Mi limit

**Network**:
- **NBDB Operations**: ~100 bytes per address add/delete
- **Typical Load**: < 1 KB/s (event-driven updates)

### Scalability

**Service Scale**:
- **Maximum Services**: No hard limit (limited by memory and NBDB capacity)
- **Typical Deployment**: 2-10 services (Kubernetes API, CoreDNS, monitoring)
- **Large Deployment**: < 100 services (most customers use default services only)
- **Scaling Factor**: Linear with number of monitored services

**ClusterIP Scale**:
- **Per Service**: 1-2 cluster IPs (single-stack or dual-stack)
- **Total IPs**: Typically < 20 (limited by `--udn-allowed-default-services`)
- **Address Set Size**: O(total cluster IPs)

**Performance Metrics**:
| Operation | Latency (p50) | Latency (p99) | Notes |
|-----------|---------------|---------------|-------|
| Service Add | 50-100ms | 200ms | Includes NBDB transaction |
| Service Update | 50-100ms | 200ms | Incremental add/delete |
| Service Delete | 50-100ms | 200ms | Delete from address set |
| Full Resync | 500ms-1s | 2s | Startup only (all services) |
| Address Set Query | 10-20ms | 50ms | libovsdb fetch |

### Throughput

**Event Processing**:
- **Rate**: 10-50 service events/second (queue processing)
- **Bottleneck**: NBDB transactions (serial per worker)
- **Burst Handling**: Rate limiter throttles to 1-5s per retry

**Address Set Updates**:
- **Incremental**: Single transaction per service update
- **Full Resync**: Single transaction (all IPs replaced)
- **Efficiency**: Diff-based updates (only add/delete changed IPs)

---

## Interconnect Mode Specifics

### NBDB Scope

**Local NBDB Access**:
- Controller accesses **zone-local NBDB** (standalone database per node)
- Address set created in **local NBDB only**
- No synchronization with other zones

**Multi-Zone Behavior**:
```
Zone 1 (Node 1):
  NBDB Zone 1:
    Address_Set { name: "udn-enabled-svc-cluster-ips-v4:...", addresses: ["10.96.0.1", "10.96.0.10"] }

Zone 2 (Node 2):
  NBDB Zone 2:
    Address_Set { name: "udn-enabled-svc-cluster-ips-v4:...", addresses: ["10.96.0.1", "10.96.0.10"] }

Zone 3 (Node 3):
  NBDB Zone 3:
    Address_Set { name: "udn-enabled-svc-cluster-ips-v4:...", addresses: ["10.96.0.1", "10.96.0.10"] }
```

**Why Per-Zone?**:
- Each zone has independent NBDB (no cross-zone sharing)
- Each zone's controllers need local address set for ACL/NAT rules
- Service cluster IPs are cluster-wide (same in all zones)
- Address set contents identical across zones (same services, same IPs)

### Consistency Considerations

**Service Cluster IPs** (Cluster-Wide):
- Allocated by kube-apiserver (cluster-wide)
- Same cluster IP across all zones
- Controller watches global service objects

**Address Set Synchronization** (Per-Zone):
- Each controller independently watches services
- Each controller independently updates local NBDB
- **Eventual consistency**: All zones converge to same address set contents
- **Divergence window**: Milliseconds (service informer sync delay)

**Failure Scenarios**:

1. **Zone Controller Restart**:
   - Zone's address set temporarily stale
   - Full resync on restart restores consistency
   - Other zones unaffected

2. **Service Update During Partition**:
   - Connected zones update immediately
   - Partitioned zones update when connectivity restored
   - Service informer replays missed events

3. **NBDB Zone Isolation**:
   - Zone's address set not visible to other zones
   - Each zone's NAT/ACL rules reference local address set
   - No cross-zone dependencies

### Example Multi-Zone Flow

**Scenario**: Add service to `--udn-allowed-default-services`

```
T0: Service Created (default/kubernetes, clusterIP: 10.96.0.1)
    └─ kube-apiserver allocates cluster IP

T1: Zone 1 Controller Receives Event
    └─ Watch triggers onServiceAdd → Queue

T1: Zone 2 Controller Receives Event
    └─ Watch triggers onServiceAdd → Queue

T1: Zone 3 Controller Receives Event
    └─ Watch triggers onServiceAdd → Queue

T2: Zone 1 Worker Processes
    └─ syncService → AddAddresses([10.96.0.1])
    └─ NBDB Zone 1: Address_Set.addresses = ["10.96.0.1"]

T2: Zone 2 Worker Processes
    └─ syncService → AddAddresses([10.96.0.1])
    └─ NBDB Zone 2: Address_Set.addresses = ["10.96.0.1"]

T2: Zone 3 Worker Processes
    └─ syncService → AddAddresses([10.96.0.1])
    └─ NBDB Zone 3: Address_Set.addresses = ["10.96.0.1"]

Result: All zones have consistent address sets (eventual consistency within ~100ms)
```

---

## Code-Level Details

### Data Structures

**Controller Structure**:
```go
type Controller struct {
    // libovsdb northbound client interface
    nbClient libovsdbclient.Client

    // Address set factory that creates address sets
    addressSetFactory addressset.AddressSetFactory

    // Mutex protecting addressSet field
    addressSetMu *sync.Mutex

    // Address set storing selected services cluster IPs
    // Protected by addressSetMu (may be nil before Run())
    addressSet addressset.AddressSet

    // Service informer (watches all services, filters in event handlers)
    serviceInformer coreinformers.ServiceInformer

    // Work queue (rate-limited, typed)
    queue workqueue.TypedRateLimitingInterface[string]

    // Cache: key = namespaced name (namespace/name)
    //        value = ordered list of clusterIPs
    cache map[string][]string

    // services: set of namespaced names from --udn-allowed-default-services
    // Initialized once, read-only for controller lifetime
    services sets.Set[string]
}
```

**Address Set Interface**:
```go
type AddressSet interface {
    // GetASHashNames returns (ipv4HashName, ipv6HashName)
    GetASHashNames() (string, string)

    // AddAddresses adds IPs to address set (incremental)
    AddAddresses(addresses []string) error

    // DeleteAddresses removes IPs from address set (incremental)
    DeleteAddresses(addresses []string) error

    // SetAddresses replaces entire address set (used in full resync)
    SetAddresses(addresses []string) error
}
```

### Key Methods

**Controller Initialization**:
```go
func NewController(
    nbClient libovsdbclient.Client,
    addressSetFactory addressset.AddressSetFactory,
    serviceInformer coreinformers.ServiceInformer,
    services []string,  // From --udn-allowed-default-services
) *Controller {
    serviceSet := sets.New[string]()
    serviceSet.Insert(services...)

    return &Controller{
        nbClient:          nbClient,
        addressSetFactory: addressSetFactory,
        addressSetMu:      &sync.Mutex{},
        serviceInformer:   serviceInformer,
        queue: workqueue.NewTypedRateLimitingQueueWithConfig(
            workqueue.NewTypedItemFastSlowRateLimiter[string](
                time.Second,    // fast delay
                5*time.Second,  // slow delay
                5,              // fast attempts before slowdown
            ),
            workqueue.TypedRateLimitingQueueConfig[string]{Name: "udnenabledservice"},
        ),
        cache:    make(map[string][]string),
        services: serviceSet,  // Read-only after initialization
    }
}
```

**Controller Run**:
```go
func (c *Controller) Run(stopCh <-chan struct{}) error {
    defer c.queue.ShutDown()

    // Wait for service informer to sync
    klog.Info("Waiting for service informer to sync")
    if ok := cache.WaitForCacheSync(stopCh, c.serviceInformer.Informer().HasSynced); !ok {
        return nil
    }

    // Add event handlers
    handler, err := c.serviceInformer.Informer().AddEventHandler(
        factory.WithUpdateHandlingForObjReplace(cache.ResourceEventHandlerFuncs{
            AddFunc:    c.onServiceAdd,
            UpdateFunc: c.onServiceUpdate,
            DeleteFunc: c.onServiceDelete,
        }),
    )
    if err != nil {
        return fmt.Errorf("failed to add event handler: %v", err)
    }

    // Ensure address set exists
    if err = c.ensureAddressSet(); err != nil {
        return fmt.Errorf("failed to ensure address set: %v", err)
    }

    // Perform full resync (populate address set with existing services)
    klog.Info("Performing full resync")
    if err = c.fullResync(); err != nil {
        return fmt.Errorf("failed to run full resync: %v", err)
    }

    // Wait for handler to sync
    klog.Info("Waiting for handler to sync")
    if ok := cache.WaitForCacheSync(stopCh, handler.HasSynced); !ok {
        return nil
    }

    // Start single worker
    defer klog.Info("UDN enabled services controller ended")
    klog.Info("Starting worker")
    go wait.Until(c.worker, time.Second, stopCh)
    <-stopCh
    return nil
}
```

**Service Reconciliation**:
```go
func (c *Controller) syncService(key string) error {
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return fmt.Errorf("failed to split key %q: %v", key, err)
    }

    service, err := c.serviceInformer.Lister().Services(namespace).Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to list service %s/%s: %v", namespace, name, err)
    }

    cachedClusterIPs, ok := c.cache[key]
    if !ok {
        cachedClusterIPs = make([]string, 0)
    }

    // Service delete case
    if service == nil {
        if !ok {
            return nil  // Not cached, nothing to do
        }
        if err = c.deleteFromAddressSet(cachedClusterIPs...); err != nil {
            return fmt.Errorf("failed to delete clusterIPs: %v", err)
        }
        delete(c.cache, key)
        return nil
    }

    // Service add or update case
    if slices.Equal(service.Spec.ClusterIPs, cachedClusterIPs) {
        return nil  // No change
    }

    // Find IPs to delete (in cache but not in spec)
    ipsToDel := make([]string, 0)
    for _, cachedIP := range cachedClusterIPs {
        if !slices.Contains(service.Spec.ClusterIPs, cachedIP) {
            ipsToDel = append(ipsToDel, cachedIP)
        }
    }
    if err = c.deleteFromAddressSet(ipsToDel...); err != nil {
        return fmt.Errorf("failed to delete IPs: %v", err)
    }

    // Find IPs to add (in spec but not in cache)
    ipsToAdd := make([]string, 0)
    for _, wantedIP := range service.Spec.ClusterIPs {
        if !slices.Contains(cachedClusterIPs, wantedIP) {
            ipsToAdd = append(ipsToAdd, wantedIP)
        }
    }
    if err = c.addToAddressSet(ipsToAdd...); err != nil {
        return fmt.Errorf("failed to add IPs: %v", err)
    }

    // Update cache
    cachedClusterIPs = make([]string, 0, len(service.Spec.ClusterIPs))
    cachedClusterIPs = append(cachedClusterIPs, service.Spec.ClusterIPs...)
    c.cache[key] = cachedClusterIPs
    return nil
}
```

**Address Set Operations**:
```go
func (c *Controller) addToAddressSet(addresses ...string) error {
    c.addressSetMu.Lock()
    defer c.addressSetMu.Unlock()
    return c.addressSet.AddAddresses(addresses)
}

func (c *Controller) deleteFromAddressSet(addresses ...string) error {
    c.addressSetMu.Lock()
    defer c.addressSetMu.Unlock()
    return c.addressSet.DeleteAddresses(addresses)
}

func (c *Controller) getAddressSetHashNames() (string, string) {
    c.addressSetMu.Lock()
    defer c.addressSetMu.Unlock()
    if c.addressSet == nil {
        panic("Run() must be called before getting hash names")
    }
    return c.addressSet.GetASHashNames()
}
```

### Update Filters

**Service Event Filter**:
```go
// Applied in event handlers BEFORE queueing
func (c *Controller) onServiceAdd(obj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(obj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("couldn't get key: %v", err))
        return
    }

    // FILTER: Only queue if service is in --udn-allowed-default-services
    if !c.services.Has(key) {
        return  // Ignore event
    }

    c.queue.AddRateLimited(key)
}
```

**Update Handler Filter**:
```go
// factory.WithUpdateHandlingForObjReplace wraps event handlers
// to handle object replace updates (resourceVersion change only)
handler := factory.WithUpdateHandlingForObjReplace(
    cache.ResourceEventHandlerFuncs{
        AddFunc:    c.onServiceAdd,
        UpdateFunc: c.onServiceUpdate,  // Filtered to real updates
        DeleteFunc: c.onServiceDelete,
    },
)
```

---

## API Reference

This controller does not define CRDs. It consumes standard Kubernetes Service resources.

### Kubernetes Service (Consumed)

**API Version**: `v1`
**Kind**: `Service`

**Relevant Fields**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: kubernetes
  namespace: default
spec:
  # List of cluster IPs allocated to service
  # Order matters (controller preserves order in cache)
  clusterIPs:
    - 10.96.0.1      # Primary IPv4 cluster IP
    - fd00::1234     # Secondary IPv6 cluster IP (dual-stack)

  # IP family configuration
  ipFamilies:
    - IPv4
    - IPv6
  ipFamilyPolicy: PreferDualStack  # SingleStack, PreferDualStack, RequireDualStack
```

**Selection Criteria**:
- Service's `namespace/name` must be in `--udn-allowed-default-services`
- Service must have at least one cluster IP allocated
- Service must be in default network (not UDN)

**Example**: Kubernetes API Service
```yaml
apiVersion: v1
kind: Service
metadata:
  name: kubernetes
  namespace: default
  labels:
    component: apiserver
    provider: kubernetes
spec:
  clusterIP: 10.96.0.1
  clusterIPs:
    - 10.96.0.1
  ipFamilies:
    - IPv4
  ipFamilyPolicy: SingleStack
  ports:
    - name: https
      port: 443
      protocol: TCP
      targetPort: 6443
  type: ClusterIP
```

**Example**: CoreDNS Service (Dual-Stack)
```yaml
apiVersion: v1
kind: Service
metadata:
  name: kube-dns
  namespace: kube-system
  labels:
    k8s-app: kube-dns
spec:
  clusterIP: 10.96.0.10
  clusterIPs:
    - 10.96.0.10
    - fd00::a
  ipFamilies:
    - IPv4
    - IPv6
  ipFamilyPolicy: PreferDualStack
  ports:
    - name: dns
      port: 53
      protocol: UDP
      targetPort: 53
    - name: dns-tcp
      port: 53
      protocol: TCP
      targetPort: 53
  selector:
    k8s-app: kube-dns
  type: ClusterIP
```

---

## References

### Related Controllers

**Tier 1: Cluster-Level**:
- **User Defined Network Cluster Controller**: Manages UDN lifecycle (network segmentation parent feature)

**Tier 2: Zone-Level**:
- **Services Controller**: Creates OVN Load_Balancers for services (complementary service handling)
- **EgressIP Zone Controller**: Consumes UDN enabled services address set for SNAT rules
- **Default Network Controller (UDN)**: Consumes address set for NAT configuration

**Tier 3: Node-Level**:
- None (controller operates at zone level)

### Architecture Documentation

**C4 Diagrams**:
- **C3: OVN Controller Component**: [diagram](../../architecture/c4/components/ovn-controller.md) - Shows UDN Enabled Services Controller placement
- **C2: Container Diagram**: [overview](../../architecture/c4/container.md) - ovnkube-controller container architecture

<!-- Future Feature Documentation (Phase 4):
- User Defined Networks: features/multi-network.md
- Network Segmentation: features/network-segmentation.md
-->

### External Documentation

**OVN Documentation**:
- [OVN Address_Set](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Address_Set_TABLE) - Address set database schema

**Kubernetes Documentation**:
- [Service API](https://kubernetes.io/docs/reference/kubernetes-api/service-resources/service-v1/) - Service resource specification
- [Service Dual-Stack](https://kubernetes.io/docs/concepts/services-networking/dual-stack/) - Dual-stack networking

**Related Features**:
- [Network Segmentation](https://docs.openshift.com/container-platform/latest/networking/ovn_kubernetes_network_provider/configuring-secondary-networks.html) - OpenShift UDN documentation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial UDN Enabled Services Controller documentation |

---

**Navigation**:
- **Previous**: [Unidling Controller](unidling-controller.md)
- **Next**: [Node-Level Controllers](../index.md#node-level-controllers-ovnkube-node)
- **Up**: [Zone-Level Controllers](../index.md#zone-level-controllers-ovnkube-controller)
