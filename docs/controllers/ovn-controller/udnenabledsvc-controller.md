# UDN Enabled Services Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Zone-Level (ovnkube-controller)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-multi-network` and `--enable-network-segmentation` (both required)

---

## Overview

The **UDN Enabled Services Controller** watches a configurable list of default network Kubernetes Services and maintains an OVN address set containing their cluster IPs. This address set enables User Defined Network (UDN) pods to access critical default network services (e.g., Kubernetes API server, CoreDNS) while maintaining network segmentation isolation.

### Purpose

- **Watch Specific Services**: Monitor default network services configured via `--udn-allowed-default-services` flag
- **Address Set Management**: Maintain OVN address set `udn-enabled-svc-cluster-ips` with current cluster IPs
- **Cross-Network Access**: Enable UDN pods to reach essential default network services
- **Consumer Lookups**: Provide the address set that the EgressIP controller (no-reroute router policies) and the Layer2/Layer3 UDN controllers (SNAT for advertised networks) look up by its DB IDs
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
| **Metrics Port** | Set by `--metrics-bind-address` (no built-in default); `<node IP>:9410` in the default `ovnkube-controller-with-node` deployment (`OVN_METRICS_WORKER_PORT` in the image's `ovnkube.sh`) |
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
        AS_V4[Address Set, ip-family=v4<br/>hashed name<br/>10.96.0.1, 10.96.0.10]
        AS_V6[Address Set, ip-family=v6<br/>hashed name<br/>fd00::1234]
    end

    subgraph "Consumers"
        EIP[EgressIP Zone Controller]
        UDN_L2["<a href='./udn-layer2-network-controller.md'>Layer2 UDN Controller</a>"]
        UDN_L3["<a href='./udn-layer3-network-controller.md'>Layer3 UDN Controller</a>"]
    end

    SVC1 -->|Watch| CTRL
    SVC2 -->|Watch| CTRL
    SVC3 -->|Watch| CTRL
    CTRL -->|Add/Update/Delete| QUEUE
    QUEUE -->|Process| CACHE
    CACHE -->|Sync| ASF
    ASF -->|Create/Update| AS_V4
    ASF -->|Create/Update| AS_V6
    AS_V4 -.->|Match in no-reroute router policy| EIP
    AS_V4 -.->|SNAT for advertised UDNs| UDN_L2
    AS_V4 -.->|SNAT for advertised UDNs| UDN_L3
    AS_V6 -.->|Match in no-reroute router policy| EIP
    AS_V6 -.->|SNAT for advertised UDNs| UDN_L2
    AS_V6 -.->|SNAT for advertised UDNs| UDN_L3

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef resource fill:#00C851,stroke:#fff,stroke-width:2px,color:#fff
    classDef ovn fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff
    classDef consumer fill:#AA66CC,stroke:#fff,stroke-width:2px,color:#fff

    class CTRL,QUEUE,CACHE,ASF controller
    class SVC1,SVC2,SVC3 resource
    class AS_V4,AS_V6 ovn
    class EIP,UDN_L2,UDN_L3 consumer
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
    Ctrl->>Watch: Wait for informer sync, then add event handlers
    Ctrl->>ASF: EnsureAddressSet()
    ASF->>NBDB: Create Address Set (if not exists)
    Ctrl->>Ctrl: fullResync()
    Ctrl->>Watch: Lister: list all Services
    Watch-->>Ctrl: All Services
    Ctrl->>Ctrl: Filter by --udn-allowed-default-services
    Ctrl->>Cache: Store filtered services + clusterIPs
    Ctrl->>ASF: SetAddresses(allClusterIPs)
    ASF->>NBDB: Update Address Set

    Note over K8s,NBDB: Runtime: Service Add
    K8s->>Watch: Service Created (default/kubernetes)
    Watch->>Queue: Add(namespace/name)
    Queue->>Ctrl: Get(namespace/name)
    Ctrl->>Ctrl: Is service in --udn-allowed-default-services?
    Ctrl->>Watch: Lister: get Service
    Watch-->>Ctrl: Service (clusterIPs: [10.96.0.1])
    Ctrl->>Cache: cache[namespace/name] = [10.96.0.1]
    Ctrl->>ASF: AddAddresses([10.96.0.1])
    ASF->>NBDB: Add 10.96.0.1 to Address Set

    Note over K8s,NBDB: Runtime: Service Update
    K8s->>Watch: Service Updated (dual-stack added)
    Watch->>Queue: Add(namespace/name)
    Queue->>Ctrl: Get(namespace/name)
    Ctrl->>Watch: Lister: get Service
    Watch-->>Ctrl: Service (clusterIPs: [10.96.0.1, fd00::1])
    Ctrl->>Ctrl: Compare with cached: [10.96.0.1]
    Ctrl->>ASF: AddAddresses([fd00::1])
    ASF->>NBDB: Add fd00::1 to Address Set
    Ctrl->>Cache: cache[namespace/name] = [10.96.0.1, fd00::1]

    Note over K8s,NBDB: Runtime: Service Delete
    K8s->>Watch: Service Deleted
    Watch->>Queue: Add(namespace/name)
    Queue->>Ctrl: Get(namespace/name)
    Ctrl->>Watch: Lister: get Service
    Watch-->>Ctrl: NotFound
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
1. STARTUP (Run)
   ├─ Wait for the Service informer to sync
   ├─ Add event handlers to Service informer
   ├─ ensureAddressSet() → Create address set if not exists
   ├─ fullResync()
   │  ├─ List all Services from the informer cache
   │  ├─ Filter: only services in --udn-allowed-default-services
   │  ├─ Extract all clusterIPs
   │  └─ SetAddresses(allClusterIPs) → Replace entire address set
   ├─ Wait for the event handler to sync
   └─ Start worker

2. EVENT HANDLING
   ├─ Service Add/Update/Delete
   ├─ Check: is service in --udn-allowed-default-services?
   │  ├─ NO → Ignore event
   │  └─ YES → Queue.Add(namespacedName)
   └─ Worker processes queue

3. RECONCILE (syncService)
   ├─ Get service from the informer cache (lister)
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
   ├─ Per-key exponential backoff: 5ms base, capped at 1 minute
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
- `controllerutil.DefaultRateLimiter`: per-item exponential backoff, 5ms base delay, 1 minute cap
- Only failed syncs are re-queued rate limited; event handlers use a plain `queue.Add`
- Max 15 retries before dropping

---

## Detailed Components

### 1. Service Filter

**Selection Criteria**:

Event handlers filter on the controller's own `services` set (built from the list passed to
`NewController`, which the controller manager fills from `config.Default.UDNAllowedDefaultServices`).
`fullResync` filters with the equivalent helper below:

```go
// Location: go-controller/pkg/util/util.go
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
// Location: go-controller/pkg/config/config.go
func parseServicesNamespacedNames(servicesRaw string) ([]string, error) {
    var services []string
    for _, udnEnabledSVC := range strings.Split(servicesRaw, ",") {
        svcKey := strings.TrimSpace(udnEnabledSVC)
        namespace, name, err := cache.SplitMetaNamespaceKey(strings.TrimSpace(svcKey))
        if namespace == "" {
            return nil, fmt.Errorf("UDN enabled service %q no namespace set: %v", svcKey, err)
        }
        if errs := validation.ValidateNamespaceName(namespace, false); len(errs) != 0 {
            return nil, fmt.Errorf("UDN enabled service %q has an invalid namespace: %v", svcKey, err)
        }
        if errs := validation.NameIsDNSSubdomain(name, false); len(errs) != 0 {
            return nil, fmt.Errorf("UDN enabled service %q has an invalid name: %v", svcKey, err)
        }
        services = append(services, svcKey)
    }
    return services, nil
}
```

An invalid entry makes configuration parsing fail with `UDN allowed services field is invalid`.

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

**Cache Operations** (all in `syncService`, shown in full under [Key Methods](#key-methods)):

1. **Add/Update Service**: if `service.Spec.ClusterIPs` equals the cached slice (order matters) nothing
   happens. Otherwise IPs present in the cache but not in the spec are deleted from the address set,
   IPs present in the spec but not in the cache are added, and the cache entry is replaced with a copy
   of `service.Spec.ClusterIPs`.
2. **Delete Service**: the lister returns NotFound; the cached IPs are deleted from the address set
   and the cache entry is removed. If the key was never cached there is nothing to do.

**Cache Characteristics**:
- **Ordered**: ClusterIPs stored in same order as `service.Spec.ClusterIPs`
- **Diff-based**: Only add/delete IPs that changed (incremental updates)
- **No runtime reconfiguration**: the selected service list is fixed at start; a changed
  `--udn-allowed-default-services` is only picked up by the full resync at the next start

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

One `Address_Set` row is created per enabled IP family. The row `name` is a hash of the primary ID
(`util.HashForOVN`), so the descriptive name only appears in `external_ids`:

```
Address_Set {
    name: "a<hash>"                                // hash of the k8s.ovn.org/id value
    addresses: ["10.96.0.1", "10.96.0.10"]         // Cluster IPs
    external_ids: {
        "k8s.ovn.org/id": "udn-enabled-svc:UDNEnabledService:udn-enabled-svc-cluster-ips:v4",
        "k8s.ovn.org/owner-type": "UDNEnabledService",
        "k8s.ovn.org/owner-controller": "udn-enabled-svc",
        "k8s.ovn.org/name": "udn-enabled-svc-cluster-ips",
        "ip-family": "v4"
    }
}

Address_Set {
    name: "a<hash>"
    addresses: ["fd00::1234"]
    external_ids: {
        "k8s.ovn.org/id": "udn-enabled-svc:UDNEnabledService:udn-enabled-svc-cluster-ips:v6",
        "k8s.ovn.org/owner-type": "UDNEnabledService",
        "k8s.ovn.org/owner-controller": "udn-enabled-svc",
        "k8s.ovn.org/name": "udn-enabled-svc-cluster-ips",
        "ip-family": "v6"
    }
}
```

**Operations**:

1. **Ensure Address Set** (startup):
   ```go
   func (c *Controller) ensureAddressSet() error {
       var err error
       c.addressSetMu.Lock()
       c.addressSet, err = c.addressSetFactory.EnsureAddressSet(GetAddressSetDBIDs())
       c.addressSetMu.Unlock()
       return err
   }
   ```

2. **Full Resync** (startup):
   ```go
   func (c *Controller) fullResync() error {
       services, err := c.serviceInformer.Lister().List(labels.Everything())
       // ...
       var allClusterIPs []string
       for _, service := range services {
           namespacedName := ktypes.NamespacedName{Namespace: service.Namespace, Name: service.Name}.String()
           if !util.IsUDNEnabledService(namespacedName) {
               continue
           }
           if len(service.Spec.ClusterIPs) == 0 {
               continue
           }
           allClusterIPs = append(allClusterIPs, service.Spec.ClusterIPs...)
           clusterIPs := make([]string, 0, len(service.Spec.ClusterIPs))
           copy(clusterIPs, service.Spec.ClusterIPs)
           c.cache[namespacedName] = clusterIPs
       }
       // Replace entire address set (cleanup stale entries)
       return c.addressSet.SetAddresses(allClusterIPs)
   }
   ```

   `copy` into a zero-length slice copies nothing, so the cache entries written here are empty.
   The event handlers are registered before the resync, so every selected service that already
   exists is also queued as an add; the first `syncService` for it re-adds its IPs (a no-op in
   NBDB) and stores the real cluster IPs in the cache.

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

`ensureDefaultNoRerouteUDNEnabledSvcPolicies` in `go-controller/pkg/ovn/egressip.go` (and its
ops-building twin `ensureDefaultNoRerouteUDNEnabledSvcPoliciesOps` in
`go-controller/pkg/ovn/egressip_ops.go`) looks the address set up by its DB IDs. The address set may
not exist yet when the EgressIP controller starts, so the lookup polls for up to 5 seconds:

```go
// Location: go-controller/pkg/ovn/egressip.go
func ensureDefaultNoRerouteUDNEnabledSvcPolicies(nbClient libovsdbclient.Client, addressSetFactory addressset.AddressSetFactory,
    ni util.NetInfo, controllerName, routerName string, v4, v6 bool) error {
    // ...
    dbIDs = udnenabledsvc.GetAddressSetDBIDs()
    var ipv4UDNEnabledSvcAS, ipv6UDNEnabledSvcAS string
    // address set maybe not created immediately
    err = wait.PollUntilContextTimeout(context.Background(), 100*time.Millisecond, 5*time.Second, true, func(_ context.Context) (done bool, err error) {
        as, err := addressSetFactory.GetAddressSet(dbIDs)
        if err != nil {
            return false, nil
        }
        ipv4UDNEnabledSvcAS, ipv6UDNEnabledSvcAS = as.GetASHashNames()
        if ipv4UDNEnabledSvcAS == "" && ipv6UDNEnabledSvcAS == "" { // only one IP family is required
            return false, nil
        }
        return true, nil
    })
    // ... the hash names are then used in the no-reroute logical router policies
}
```

The resulting policy (`EIP-No-Reroute-Pod-To-CDN-Svc`, priority 102, `types.DefaultNoRereoutePriority`)
matches `(ip4.src == $<egressip-served-pods> || ip4.src == $<egresssvc-served-pods>) && ip4.dst == $<udn-enabled-svc>`
(and the `ip6` equivalent), so traffic from EgressIP/EgressService served pods to these service
cluster IPs is not rerouted.

**Layer2 and Layer3 UDN Controllers** (SNAT for advertised networks):

`buildUDNEgressSNAT` is called by the Layer2 and Layer3 user-defined network controllers. Only when the
network is advertised (`isUDNAdvertised`) does it look up the address set, together with the cluster
node IPs address set. In shared gateway mode it builds one SNAT per address set with the address set
UUID in `allowed_ext_ips`; otherwise it appends a destination match on the address sets to the SNAT
match.

```go
// Location: go-controller/pkg/ovn/base_network_controller_user_defined.go
func (bsnc *BaseUserDefinedNetworkController) buildUDNEgressSNAT(localPodSubnets []*net.IPNet, outputPort string, isUDNAdvertised bool) ([]*nbdb.NAT, error) {
    // ...
    if isUDNAdvertised {
        // ...
        svcIPsASIDs := udnenabledsvc.GetAddressSetDBIDs()
        svcIPsAS, err = bsnc.addressSetFactory.GetAddressSet(svcIPsASIDs)
        // ...
    }

    for _, localPodSubnet := range localPodSubnets {
        // ...
        if isUDNAdvertised && config.Gateway.Mode == config.GatewayModeShared {
            // one SNAT per address set (nodeIPsAS, svcIPsAS) built with
            // libovsdbops.BuildSNATWithAllowedExtIPs
            // ...
            continue // move to the next pod subnet
        }

        if isUDNAdvertised {
            additionalSNATMatch := getClusterNodesDestinationBasedSNATMatch(ipFamily, nodeIPsAS, svcIPsAS)
            if additionalSNATMatch != "" {
                snatMatch = fmt.Sprintf("%s && %s", snatMatch, additionalSNATMatch)
            }
        }
        // ... the SNAT is built with snatMatch
    }
    // ...
}
```

**SNAT Match Construction**:
```go
// Location: go-controller/pkg/ovn/base_network_controller_user_defined.go
func getClusterNodesDestinationBasedSNATMatch(ipFamily utilnet.IPFamily, addressSets ...addressset.AddressSet) string {
    asMatches := make([]string, 0, len(addressSets))
    for _, as := range addressSets {
        asIPv4, asIPv6 := as.GetASHashNames()
        switch {
        case ipFamily == utilnet.IPv4 && asIPv4 != "":
            asMatches = append(asMatches, fmt.Sprintf("ip4.dst == $%s", asIPv4))
        case ipFamily == utilnet.IPv6 && asIPv6 != "":
            asMatches = append(asMatches, fmt.Sprintf("ip6.dst == $%s", asIPv6))
        }
    }
    switch len(asMatches) {
    case 0:
        return ""
    case 1:
        return asMatches[0]
    default:
        return fmt.Sprintf("(%s)", strings.Join(asMatches, " || "))
    }
}
```

**Why SNAT?** (from the comment in `buildUDNEgressSNAT`):
- Traffic from advertised UDN pods to the UDN-enabled default network service cluster IPs is SNATed to the network's masquerade IP
- Reply traffic then hits the masquerade IP rule rather than the UDN subnet IP rule
- This allows for overlapping subnets in VRF-Lite configurations

---

### 5. Event Handlers

All three handlers have the same shape: compute the `namespace/name` key, drop the event if the key
is not in the selected `services` set, otherwise `queue.Add(key)`.

```go
func (c *Controller) onServiceAdd(obj interface{}) {
    key, err := cache.MetaNamespaceKeyFunc(obj)
    if err != nil {
        utilruntime.HandleError(fmt.Errorf("service add event: couldn't get key for object %+v: %v", obj, err))
        return
    }
    if !c.services.Has(key) {
        return
    }
    c.queue.Add(key)
}

func (c *Controller) onServiceUpdate(_, newObj interface{}) {
    // ... same as onServiceAdd, using newObj
}

func (c *Controller) onServiceDelete(obj interface{}) {
    // ... same as onServiceAdd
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
    controllerutil.DefaultRateLimiter[string](),
    workqueue.TypedRateLimitingQueueConfig[string]{Name: "udnenabledservice"},
),
```

`DefaultRateLimiter` (`go-controller/pkg/controller/controller.go`) is
`workqueue.NewTypedItemExponentialFailureRateLimiter` with a 5ms base delay and a 1 minute cap.

**Worker Loop**:
```go
func (c *Controller) worker() {
    for c.processNextWorkItem() {
    }
}

func (c *Controller) processNextWorkItem() bool {
    key, done := c.queue.Get()
    if done {
        return false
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
        c.queue.Forget(keyStr)
        return
    }
    if c.queue.NumRequeues(keyStr) < 15 {
        klog.V(2).InfoS("Error syncing UDN enabled service %s, retrying: %v", key, err)
        c.queue.AddRateLimited(keyStr)
        return
    }
    klog.Warningf("Dropping UDN enabled service %s out of the queue: %v", key, err)
    c.queue.Forget(keyStr)
    utilruntime.HandleError(err)
}
```

**Retry Strategy**:
- Each failure re-queues the key with exponential backoff (5ms, 10ms, 20ms, ... capped at 1 minute)
- After 15 failures: drop from queue, log warning

---

## Configuration

### Feature Flags

**Required**:
```text
# Enable multi-network support
--enable-multi-network=true

# Enable network segmentation (UDN isolation)
--enable-network-segmentation=true
```

**Service Selection**:
```text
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

`TestUDNEnabledServices` is a table-driven Go test (no Ginkgo) that runs the controller against the
libovsdb NB test harness. Each case pre-populates services and/or address set contents, starts the
controller, optionally creates or updates services, and checks the union of addresses in both address
sets. Every case then deletes all services and expects the address sets to become empty.

| Case | Setup | Expected cluster IPs |
|------|-------|----------------------|
| `no services are specified or selected` | no services, empty selection | none |
| `add services before runtime` | `default/kubernetes` (2 IPs) and `dns/dns` exist; only `default/kubernetes` selected | the 2 IPs of `default/kubernetes` |
| `add services before and after runtime` | `default/kubernetes` exists, `dns/dns` created after start; both selected | all 3 IPs |
| `add services at runtime` | `dns/dns` created after start | the `dns/dns` IP |
| `update service at runtime` | `default/kubernetes` gains a second cluster IP after start | both IPs |
| `cleans up stale entries` | address set pre-populated with an IP that belongs to no service | only the IPs of `default/kubernetes` |
| `removes clusterIP` | `default/kubernetes` updated to have no cluster IPs | none |

**Running Tests**:
```bash
cd go-controller
go test -v ./pkg/ovn/controller/udnenabledsvc -run TestUDNEnabledServices
```

### Tests with OVN Databases

**Test Location**: `go-controller/pkg/ovn/egressip_udn_*_test.go`

The EgressIP UDN tests (`egressip_udn_l2_test.go`, `egressip_udn_l3_test.go`) start this controller
because the EgressIP controller depends on the address set being available:

```go
asf := addressset.NewOvnAddressSetFactory(fakeOvn.nbClient, true, false)
// watch EgressIP depends on UDN enabled svcs address set being available
c := udnenabledsvc.NewController(fakeOvn.nbClient, asf, fakeOvn.controller.watchFactory.ServiceCoreInformer(), []string{})
go func() {
    gomega.Expect(c.Run(ctx.Done())).Should(gomega.Succeed())
}()
// ...
gomega.Eventually(c.IsAddressSetAvailable).Should(gomega.BeTrue())
dbIDs := udnenabledsvc.GetAddressSetDBIDs()
udnEnabledSvcV4, _ := addressset.GetTestDbAddrSets(dbIDs, []string{})
```

### E2E Tests

No e2e suite in `test/e2e` targets this controller directly.

**Manual Testing**:

1. **Verify Address Set Creation**:
   ```bash
   # Connect to the ovnkube-controller container
   kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- bash

   # Check address set in NBDB (the row name is a hash; filter on external_ids)
   ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"

   # Expected output (one row per enabled IP family):
   # _uuid               : 1234-5678-...
   # addresses           : ["10.96.0.1", "10.96.0.10"]
   # external_ids        : {ip-family=v4, "k8s.ovn.org/name"=udn-enabled-svc-cluster-ips, "k8s.ovn.org/owner-type"=UDNEnabledService, ...}
   # name                : a<hash>
   ```

2. **Test Service Add/Delete**:
   ```bash
   # Start ovnkube with a test service in the list (the list is only read at start), e.g.
   #   --udn-allowed-default-services=default/kubernetes,kube-system/kube-dns,default/test-svc
   kubectl create service clusterip test-svc --tcp=80:80 -n default

   # The cluster IP of test-svc is added to the address set
   ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"

   # Delete the service and verify the IP is removed again
   kubectl delete service test-svc -n default
   ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
   ```

---

## Metrics & Observability

### Prometheus Metrics

**Metric Endpoint**: the ovnkube-controller metrics address (`--metrics-bind-address`; `<node IP>:9410` in the
default `ovnkube-controller-with-node` deployment, where the IP is `METRICS_IP` or else the node's host IP).

The controller defines no metrics of its own. Its work queue is named `udnenabledservice`, so it is
covered by the generic work queue metrics registered in `go-controller/pkg/metrics/workqueue.go` with
the `ovnkube_controller_workqueue_` prefix. They are only registered when scale metrics are enabled
(`--metrics-enable-scale`):

| Metric | Description |
|--------|-------------|
| `ovnkube_controller_workqueue_depth{name="udnenabledservice"}` | Current depth of workqueue |
| `ovnkube_controller_workqueue_adds_total{name="udnenabledservice"}` | Total number of adds handled by workqueue |
| `ovnkube_controller_workqueue_queue_duration_seconds{name="udnenabledservice"}` | How long an item stays in the queue before being requested |
| `ovnkube_controller_workqueue_work_duration_seconds{name="udnenabledservice"}` | How long processing an item takes |
| `ovnkube_controller_workqueue_unfinished_work_seconds{name="udnenabledservice"}` | Seconds of in-progress work not yet observed by work_duration |
| `ovnkube_controller_workqueue_longest_running_processor_seconds{name="udnenabledservice"}` | Seconds the longest running processor has been running |
| `ovnkube_controller_workqueue_retries_total{name="udnenabledservice"}` | Total number of retries handled by workqueue |

### Logs

**Log Locations**: Controller logs in `ovnkube-controller` container

**Log Statements**:
```go
// go-controller/pkg/ovn/controller/udnenabledsvc/udn_enabled_svc.go
klog.Info("Waiting for service informer to sync")
klog.Info("Performing full resync")
klog.Info("Waiting for handler to sync")
klog.Info("Starting worker")
klog.Info("UDN enabled services controller ended")
klog.V(2).InfoS("Error syncing UDN enabled service %s, retrying: %v", key, err)
klog.Warningf("Dropping UDN enabled service %s out of the queue: %v", key, err)

// go-controller/pkg/controllermanager/controller_manager.go (Run() returned an error)
klog.Errorf("UDN enabled service controller failed: %v", err)

// go-controller/pkg/ovn/egressip.go (consumer polling for the address set)
klog.V(5).Infof("Failed to get UDN enabled service address set, retrying: %v", err)
```

Successful reconciliations are not logged.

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
1. `--enable-multi-network` or `--enable-network-segmentation` not set (controller not started)
2. Controller failed during startup (check logs)
3. NBDB connection issues (libovsdb errors)

**Resolution**:
```bash
# 1. Enable multi-network and network segmentation
kubectl edit daemonset ovnkube-node -n ovn-kubernetes
# Add: --enable-multi-network and --enable-network-segmentation

# 2. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 3. Verify address set created
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
```

**Prevention**:
- Always enable network segmentation for UDN deployments
- Monitor controller startup logs for errors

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
  ovn-nbctl --columns=addresses find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "default/kubernetes"

# Check work queue metrics (needs --metrics-enable-scale; the server is bound to the node IP, not localhost)
curl -s http://<node IP>:9410/metrics | grep udnenabledservice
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

# 3. Restart ovnkube-controller (the full resync rebuilds the address set)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 4. Check reconciliation succeeded
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "UDN enabled"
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
  ovn-nbctl --columns=addresses find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"

# Compare with actual service cluster IPs
kubectl get service -A -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name}: {.spec.clusterIPs}{"\n"}{end}'

# Check when controller last restarted (full resync cleans stale entries)
kubectl get pod -n ovn-kubernetes ovnkube-node-<pod> -o jsonpath='{.status.startTime}'
```

**Common Causes**:
1. Service removed from `--udn-allowed-default-services` (only cleaned up by the full resync at start)
2. Delete from the address set failed and the key was dropped after 15 retries

**Resolution**:
```bash
# 1. Restart controller (triggers full resync)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 2. Verify full resync completed
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | \
  grep "Performing full resync"

# 3. Verify address set cleaned up
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl --columns=addresses find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
```

**Prevention**:
- Watch for `Dropping UDN enabled service ... out of the queue` warnings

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
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl --columns=addresses,external_ids find Address_Set external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
# One row has ip-family=v4, the other ip-family=v6
```

**Common Causes**:
1. Cluster is not dual-stack: the address set factory only creates the IPv6 address set when the
   cluster subnets include an IPv6 subnet (`config.IPv6Mode`)
2. Service missing IPv6 cluster IP allocation

**Resolution**:
```bash
# 1. Check the service has an IPv6 cluster IP
kubectl get service kubernetes -n default -o jsonpath='{.spec.clusterIPs}'

# 2. Verify IPv6 address set populated
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl --columns=addresses find Address_Set external_ids:ip-family=v6 external_ids:\"k8s.ovn.org/name\"=\"udn-enabled-svc-cluster-ips\"
```

**Prevention**:
- Validate service IP family configuration
- Monitor both IPv4 and IPv6 address sets

---

### Scenario 5: High Work Queue Retries

**Symptoms**:
- `ovnkube_controller_workqueue_retries_total{name="udnenabledservice"}` increasing
- Logs show repeated "Error syncing UDN enabled service ..., retrying" messages (verbosity 2)
- Address set updates delayed

**Diagnosis**:
```bash
# Check retry metrics
curl -s http://<node IP>:9410/metrics | grep -E 'workqueue_(retries|depth|longest).*udnenabledservice'

# Check controller logs for retry pattern
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | \
  grep -A3 "Error syncing.*retrying"

# Check NBDB connection
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovn-nbctl --timeout=5 show
```

**Common Causes**:
1. NBDB connection problems or slow libovsdb transactions

**Resolution**:
```bash
# 1. Check NBDB health
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller -- \
  ovsdb-client query unix:/var/run/ovn/ovnnb_db.sock '["_Server",{"op":"select","table":"Database","where":[],"columns":["name"]}]'

# 2. Restart the controller; the full resync at start rebuilds the address set
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 3. Verify metrics after restart
curl -s http://<node IP>:9410/metrics | grep 'workqueue_retries.*udnenabledservice'
```

**Prevention**:
- Monitor NBDB health
- Set alerts for sustained retry increases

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
    Address_Set { name: "a<hash>", external_ids: {ip-family=v4, ...}, addresses: ["10.96.0.1", "10.96.0.10"] }

Zone 2 (Node 2):
  NBDB Zone 2:
    Address_Set { name: "a<hash>", external_ids: {ip-family=v4, ...}, addresses: ["10.96.0.1", "10.96.0.10"] }

Zone 3 (Node 3):
  NBDB Zone 3:
    Address_Set { name: "a<hash>", external_ids: {ip-family=v4, ...}, addresses: ["10.96.0.1", "10.96.0.10"] }
```

**Why Per-Zone?**:
- Each zone has independent NBDB (no cross-zone sharing)
- Each zone's controllers need a local address set for their router policies and NAT rules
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
   - Each zone's router policies and NAT rules reference the local address set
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

Result: All zones have consistent address sets (eventual consistency)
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

**Address Set Interface** (methods used by this controller):
```go
// Location: go-controller/pkg/ovn/address_set/address_set.go
type AddressSet interface {
    // GetASHashNames returns the hashed name for v6 and v4 addressSets
    GetASHashNames() (string, string)
    // AddAddresses adds the slice of addresses to the address set
    AddAddresses(addresses []string) error
    // SetAddresses sets the address set to the given slice of addresses
    SetAddresses(addresses []string) error
    // DeleteAddresses deletes the provided slice of addresses from the address set
    DeleteAddresses(addresses []string) error
    // ...
}
```

### Key Methods

**Controller Initialization**:
```go
func NewController(nbClient libovsdbclient.Client, addressSetFactory addressset.AddressSetFactory,
    serviceInformer coreinformers.ServiceInformer, services []string) *Controller {

    serviceSet := sets.New[string]()
    serviceSet.Insert(services...)

    return &Controller{
        nbClient:          nbClient,
        addressSetFactory: addressSetFactory,
        addressSetMu:      &sync.Mutex{},
        serviceInformer:   serviceInformer,
        queue: workqueue.NewTypedRateLimitingQueueWithConfig(
            controllerutil.DefaultRateLimiter[string](),
            workqueue.TypedRateLimitingQueueConfig[string]{Name: "udnenabledservice"},
        ),
        cache:    make(map[string][]string),
        services: serviceSet,
    }
}
```

The controller manager starts it in a goroutine when network segmentation is enabled:

```go
// Location: go-controller/pkg/controllermanager/controller_manager.go
if util.IsNetworkSegmentationSupportEnabled() {
    addressSetFactory := addressset.NewOvnAddressSetFactory(cm.nbClient, config.IPv4Mode, config.IPv6Mode)
    go func() {
        if err := udnenabledsvc.NewController(cm.nbClient, addressSetFactory, cm.watchFactory.ServiceCoreInformer(),
            config.Default.UDNAllowedDefaultServices).Run(cm.stopChan); err != nil {
            klog.Errorf("UDN enabled service controller failed: %v", err)
        }
    }()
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
        return fmt.Errorf("failed to ensure UDN enabled services address set: %v", err)
    }

    // Perform full resync (populate address set with existing services)
    klog.Info("Performing full resync")
    if err = c.fullResync(); err != nil {
        return fmt.Errorf("failed to run UDN enabled services controller because repairing failed: %v", err)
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
        return fmt.Errorf("failed to split meta data for service from key %q: %v", key, err)
    }

    service, err := c.serviceInformer.Lister().Services(namespace).Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to list service %s/%s: %v", namespace, name, err)
    }

    cachedClusterIPs, ok := c.cache[key]
    if !ok {
        cachedClusterIPs = make([]string, 0, len(service.Spec.ClusterIPs))
    }

    // Service delete case
    if service == nil {
        if !ok {
            return nil  // Not cached, nothing to do
        }
        if err = c.deleteFromAddressSet(cachedClusterIPs...); err != nil {
            return fmt.Errorf("failed to delete clusterIP(s) from address set for service %s: %v", key, err)
        }
        delete(c.cache, key)
        return nil
    }

    // Service add or update case
    if slices.Equal(service.Spec.ClusterIPs, cachedClusterIPs) {
        return nil  // No change
    }

    // delete IPs which are present in cache but not in service spec clusterIPs
    ipsToDel := make([]string, 0)
    for _, cachedIP := range cachedClusterIPs {
        if slices.Contains(service.Spec.ClusterIPs, cachedIP) {
            continue
        }
        ipsToDel = append(ipsToDel, cachedIP)
    }
    if err = c.deleteFromAddressSet(ipsToDel...); err != nil {
        return fmt.Errorf("failed to add/update address set clusterIP(s) for service %s: %v", key, err)
    }
    // ensure any new IPs are added
    ipsToAdd := make([]string, 0)
    for _, wantedIP := range service.Spec.ClusterIPs {
        if slices.Contains(cachedClusterIPs, wantedIP) {
            continue
        }
        ipsToAdd = append(ipsToAdd, wantedIP)
    }
    if err = c.addToAddressSet(ipsToAdd...); err != nil {
        return fmt.Errorf("failed to add/update address set clusterIP(s) for service %s: %v", key, err)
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
        panic("Run() must be called before attempting to get address set hash names")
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
        utilruntime.HandleError(fmt.Errorf("service add event: couldn't get key for object %+v: %v", obj, err))
        return
    }

    // FILTER: Only queue if service is in --udn-allowed-default-services
    if !c.services.Has(key) {
        return  // Ignore event
    }

    c.queue.Add(key)
}
```

**Update Handler Filter**:
```go
// factory.WithUpdateHandlingForObjReplace wraps the handlers: when the old and new object of an
// update have different UIDs it calls the delete handler for the old object and then the add
// handler for the new one; otherwise it calls the update handler.
handler := factory.WithUpdateHandlingForObjReplace(
    cache.ResourceEventHandlerFuncs{
        AddFunc:    c.onServiceAdd,
        UpdateFunc: c.onServiceUpdate,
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
- **Layer2 / Layer3 UDN Network Controllers**: Consume the address set for SNAT of advertised networks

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

<!-- code-validated: d1130b92a 2026-12-02 -->
