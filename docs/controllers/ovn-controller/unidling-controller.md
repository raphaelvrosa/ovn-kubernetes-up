# Unidling Controller

> **Last Updated**: 2026-04-17
> **Tier**: Zone-Level (ovnkube-controller)
> **Architecture Mode**: Interconnect (DEFAULT)
> **Status**: Production

---

## Overview

The **Unidling Controller** enables automatic unidling of idled Kubernetes services by monitoring OVN load balancer events and generating `NeedPods` events when traffic arrives for services with zero endpoints. This integrates with OpenShift's application idling feature to wake up scaled-down applications on-demand.

### Purpose

Monitor OVN Southbound Database `ControllerEvent` table for `empty_lb_backends` events and generate Kubernetes `NeedPods` events for the corresponding services, triggering external controllers (like OpenShift's unidling controller) to scale up deployments from 0 to N replicas.

### Deployment

| Property | Value |
|----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment Type** | DaemonSet (1 per node) |
| **Runs On** | Every node (per-zone) |
| **Scope** | Zone-local OVN SB events |
| **Leader Election** | No (each zone processes its own events) |
| **Metrics Port** | 9108 |

### API Versions

| Resource | Group | Version | Kind |
|----------|-------|---------|------|
| Service | core | v1 | Service |
| Event | core | v1 | Event |

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/unidling/unidle.go` | Main unidling controller (223 lines) |
| `go-controller/pkg/ovn/controller/unidling/unidled_annotation_controller.go` | Unidled-at annotation controller (164 lines) |
| `go-controller/pkg/ovn/controller/services/lb_config.go` | Load balancer options configuration (sets event=true for idled services) |

---

## Architecture

### Two-Controller Design

The unidling feature consists of **two independent controllers**:

1. **Unidling Controller** (this doc): Monitors OVN SBDB events, generates `NeedPods` Kubernetes events
2. **Unidled-At Annotation Controller**: Tracks unidling timestamps, manages grace period

```mermaid
graph TB
    subgraph "OVN Southbound Database (per-zone)"
        SBDB[ControllerEvent Table<br/>empty_lb_backends events]
        LB[Load_Balancer<br/>with event=true option]
    end

    subgraph "Kubernetes API"
        SVC[Service<br/>with idled-at annotation]
        NEEDPODS[Event: NeedPods]
    end

    subgraph "Unidling Controller"
        CACHE[Service VIP Cache<br/>map VIP → Service Name]
        QUEUE[Event Queue<br/>chan ControllerEvent]
        HANDLER[Event Handler<br/>Process empty_lb_backends]
    end

    subgraph "Unidled-At Controller"
        WATCHER[Service Watcher<br/>idled-at annotation]
        ANNOTATOR[Annotation Manager<br/>Set/remove unidled-at]
    end

    subgraph "Services Controller"
        LBCONFIG[LB Config Generator<br/>Sets event=true if idled]
    end

    SVC -->|watch| CACHE
    SVC -->|watch| WATCHER

    CACHE -->|VIP → Name mapping| HANDLER

    SBDB -->|add event| QUEUE
    QUEUE -->|process| HANDLER
    HANDLER -->|delete event| SBDB
    HANDLER -->|lookup service| CACHE
    HANDLER -->|create| NEEDPODS

    WATCHER -->|detect unidling| ANNOTATOR
    ANNOTATOR -->|set k8s.ovn.org/unidled-at| SVC

    SVC -->|idled-at present?| LBCONFIG
    LBCONFIG -->|configure| LB

    LB -->|traffic arrives<br/>no backends| SBDB

    style NEEDPODS fill:#90EE90
    style SBDB fill:#FFE4B5
```

### Component Diagram

```mermaid
graph TB
    subgraph "Traffic Flow"
        CLIENT[Client Pod]
        OVNLB[OVN Load Balancer<br/>event=true reject=false]
        OVNSB[OVN SB Controller_Event]
    end

    subgraph "Controllers"
        UC[Unidling Controller]
        UAC[Unidled-At Controller]
        SC[Services Controller]
    end

    subgraph "Kubernetes"
        SVC[Service<br/>idled-at: 2026-04-17T10:00:00Z]
        EVENT[Event: NeedPods]
        EXTERNAL[External Controller<br/>e.g., OpenShift Unidling]
    end

    CLIENT -->|traffic to VIP| OVNLB
    OVNLB -->|no backends<br/>creates event| OVNSB

    OVNSB -->|watch| UC
    UC -->|generate| EVENT

    SVC -->|watch| UC
    SVC -->|watch| UAC
    SVC -->|watch| SC

    SC -->|configure LB options| OVNLB

    EVENT -->|watch| EXTERNAL
    EXTERNAL -->|scale deployment 0→N| SVC

    UAC -->|set unidled-at| SVC
```

### Watches

| Resource | Events | Purpose |
|----------|--------|---------|
| **Service** (unidling controller) | Add, Update, Delete | Maintain VIP → service name mapping cache |
| **Service** (unidled-at controller) | Update | Detect idled-at annotation changes, set/remove unidled-at |
| **ControllerEvent** (OVN SBDB) | Add | Detect empty_lb_backends events from OVN |

**Update Filters**:
- **Service** (unidling): Processes all add/update/delete to maintain VIP cache
- **Service** (unidled-at): Only processes updates where `idled-at` annotation changes
- **ControllerEvent**: Only processes events with `event_type = "empty_lb_backends"`

### Manages

| Resource | Ownership | Lifecycle |
|----------|-----------|-----------|
| **Kubernetes Event** (NeedPods) | Created per service when traffic arrives | Ephemeral (auto-deleted by Kubernetes after 1 hour) |
| **Service Annotation** (unidled-at) | Set when service unidled, removed when re-idled | Updated by unidled-at controller |

**No OVN Resource Ownership**: This controller only *reads* OVN SBDB `ControllerEvent` table and *deletes* processed events. It does not create or own any OVN resources.

### Dependencies

**Upstream Dependencies**:
- **Services Controller**: Configures OVN Load_Balancer with `event=true` option for idled services

**Peer Dependencies**:
- **Services Controller**: Must be running to create load balancers
- **Default Network Controller**: Creates cluster router where load balancers attach

**Downstream Dependencies**:
- **External Unidling Controller** (e.g., OpenShift): Watches `NeedPods` events and scales deployments

---

## Reconciliation Logic

### State Machine

```mermaid
stateDiagram-v2
    [*] --> WatchingEvents: Controller Start

    WatchingEvents --> PopulateCache: Service Add
    PopulateCache --> WatchingEvents: VIP cached

    WatchingEvents --> UpdateCache: Service Update
    UpdateCache --> WatchingEvents: VIP updated

    WatchingEvents --> RemoveCache: Service Delete
    RemoveCache --> WatchingEvents: VIP removed

    WatchingEvents --> ProcessEvent: ControllerEvent Add

    ProcessEvent --> ParseEvent: Parse event info
    ParseEvent --> LookupService: Extract VIP and protocol

    LookupService --> ServiceNotFound: VIP not in cache
    LookupService --> GenerateNeedPods: Service found

    ServiceNotFound --> DeleteEvent: Log error
    GenerateNeedPods --> CreateK8sEvent: Create Event: NeedPods
    CreateK8sEvent --> DeleteEvent: Event created
    DeleteEvent --> WatchingEvents: Event deleted from SBDB

    state "Unidled-At Controller" as UAC {
        [*] --> WatchingServices: Controller Start
        WatchingServices --> IdledAtRemoved: idled-at removed
        IdledAtRemoved --> SetUnidledAt: Set unidled-at annotation
        SetUnidledAt --> WatchingServices: Timestamp recorded

        WatchingServices --> IdledAtAdded: idled-at added
        IdledAtAdded --> RemoveUnidledAt: Remove unidled-at annotation
        RemoveUnidledAt --> WatchingServices: Annotation cleared
    }
```

### Reconciliation Steps

#### Service Event Handling (VIP Cache)

**On Service Add**:
```go
func (uc *unidlingController) onServiceAdd(obj interface{}) {
    svc := obj.(*corev1.Service)

    // Only cache services with ClusterIP
    if !util.ServiceTypeHasClusterIP(svc) || !util.IsClusterIPSet(svc) {
        return
    }

    // Add VIP → Service mapping for each ClusterIP:Port combination
    for _, ip := range util.GetClusterIPs(svc) {
        for _, svcPort := range svc.Spec.Ports {
            vip := util.JoinHostPortInt32(ip, svcPort.Port)  // e.g., "10.96.0.1:80"
            uc.AddServiceVIPToName(vip, svcPort.Protocol, svc.Namespace, svc.Name)
            // Cache: {"10.96.0.1:80", TCP} → {Namespace: "default", Name: "my-service"}
        }
    }
}
```

**On Service Update**:
```go
func (uc *unidlingController) onServiceUpdate(old, new interface{}) {
    // Delete old VIPs from cache
    uc.onServiceDelete(old)

    // Add new VIPs to cache
    uc.onServiceAdd(new)
    // This handles ClusterIP changes, port changes, etc.
}
```

**On Service Delete**:
```go
func (uc *unidlingController) onServiceDelete(obj interface{}) {
    svc := obj.(*corev1.Service)

    // Remove all VIPs for this service from cache
    for _, ip := range util.GetClusterIPs(svc) {
        for _, svcPort := range svc.Spec.Ports {
            vip := util.JoinHostPortInt32(ip, svcPort.Port)
            uc.DeleteServiceVIPToName(vip, svcPort.Protocol)
        }
    }
}
```

#### ControllerEvent Handling (Unidling)

**Event Processing Loop**:
```go
func (uc *unidlingController) Run(stopCh <-chan struct{}) {
    for {
        select {
        case event := <-uc.eventQueue:
            if err := uc.handleLbEmptyBackendsEvent(event); err != nil {
                klog.Error(err)
            }
        case <-stopCh:
            return
        }
    }
}
```

**Handle Empty LB Backends Event**:
```go
func (uc *unidlingController) handleLbEmptyBackendsEvent(event sbdb.ControllerEvent) error {
    // STEP 1: Delete the event from SBDB (acknowledge processing)
    op := uc.sbClient.Where(&event).Delete()
    ctx, cancel := context.WithTimeout(context.Background(), OVSDBTxnTimeout)
    defer cancel()
    result, err := uc.sbClient.Transact(ctx, op...)
    if err != nil {
        return err  // Event remains in SBDB, will be retried
    }

    // STEP 2: Extract VIP and protocol from event
    vip := event.EventInfo["vip"]  // e.g., "10.96.0.1:80"
    proto := event.EventInfo["protocol"]  // "tcp", "udp", or "sctp"

    var protocol corev1.Protocol
    if proto == "udp" {
        protocol = corev1.ProtocolUDP
    } else if proto == "sctp" {
        protocol = corev1.ProtocolSCTP
    } else {
        protocol = corev1.ProtocolTCP
    }

    // STEP 3: Lookup service name from VIP cache
    serviceName, ok := uc.GetServiceVIPToName(vip, protocol)
    if !ok {
        return fmt.Errorf("can't find service for vip %s:%s", protocol, vip)
    }

    // STEP 4: Generate Kubernetes NeedPods event
    serviceRef := corev1.ObjectReference{
        Kind:      "Service",
        Namespace: serviceName.Namespace,
        Name:      serviceName.Name,
    }

    klog.V(5).Infof("Sending a NeedPods event for service %s in namespace %s.",
        serviceName.Name, serviceName.Namespace)

    uc.eventRecorder.Eventf(&serviceRef, corev1.EventTypeNormal, "NeedPods",
        "The service %s needs pods", serviceName.Name)

    return nil
}
```

**Event Structure** (OVN SBDB):
```
ControllerEvent {
    _uuid: "abc123..."
    event_type: "empty_lb_backends"
    event_info: {
        "vip": "10.96.0.1:80",
        "protocol": "tcp",
        "load_balancer": "Service_default/my-service_TCP_cluster"
    }
    seq_num: 42
}
```

#### Unidled-At Annotation Controller

**Detect Unidling**:
```go
func (uac *unidledAtController) onServiceUpdate(old, new interface{}) {
    oldSvc := old.(*corev1.Service)
    newSvc := new.(*corev1.Service)

    oldSvcIdleAt := HasIdleAt(oldSvc)  // Check for */idled-at annotation
    newSvcIdleAt := HasIdleAt(newSvc)

    // Service has been unidled (idled-at annotation removed)
    if oldSvcIdleAt && !newSvcIdleAt {
        setUnidleAtAnnotation(newSvc)
        // Sets k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"
        return
    }

    // Service has been idled (idled-at annotation added)
    if !oldSvcIdleAt && newSvcIdleAt {
        removeUnidleAtAnnotation(newSvc)
        // Removes k8s.ovn.org/unidled-at
        return
    }
}
```

**Set Unidled-At Annotation**:
```go
func (uac *unidledAtController) setUnidleAtAnnotation(svc *corev1.Service) error {
    nowStr := time.Now().Format(time.RFC3339)  // "2026-04-17T12:00:00Z"

    err := uac.kube.SetAnnotationsOnService(svc.Namespace, svc.Name, map[string]interface{}{
        UnidledAtAnnotation: nowStr,  // "k8s.ovn.org/unidled-at"
    })
    if err != nil {
        return fmt.Errorf("can't set service [%s/%s] unidle-at annotation to [%s]: %w",
            svc.Namespace, svc.Name, nowStr, err)
    }

    return nil
}
```

**Grace Period Check**:
```go
func IsOnGracePeriod(svc *corev1.Service) bool {
    ok, unidledAtStr := getUnidleAt(svc)
    if !ok {
        return false
    }

    unidledAtTime, err := time.Parse(time.RFC3339, unidledAtStr)
    if err != nil {
        return false
    }

    endOfGracePeriod := unidledAtTime.Add(GracePeriodDuration)  // 30 seconds

    return time.Now().Before(endOfGracePeriod)
}
```

### Concurrency

**Unidling Controller**:
```go
type unidlingController struct {
    eventQueue    chan sbdb.ControllerEvent  // Unbuffered channel
    serviceVIPToName     map[ServiceVIPKey]types.NamespacedName
    serviceVIPToNameLock sync.Mutex  // Protects serviceVIPToName map
}
```

**Threadiness**: 1 worker (single goroutine processes event queue)

**VIP Cache Locking**:
```go
// All cache operations are protected by mutex
func (uc *unidlingController) AddServiceVIPToName(vip, protocol, namespace, name) {
    uc.serviceVIPToNameLock.Lock()
    defer uc.serviceVIPToNameLock.Unlock()
    uc.serviceVIPToName[ServiceVIPKey{vip, protocol}] = NamespacedName{namespace, name}
}
```

**Unidled-At Controller**: No explicit concurrency control (uses informer event handlers, processed serially by informer)

### Error Handling

**ControllerEvent Processing Errors**:
```go
// Error deleting event from SBDB
if err := uc.sbClient.Transact(ctx, deleteOps...); err != nil {
    return err  // Event remains in SBDB, will be retried when controller restarts
}

// Service not found in cache
if !ok {
    return fmt.Errorf("can't find service for vip %s:%s", protocol, vip)
    // Logged but event is already deleted from SBDB (best effort)
}

// Event recording failure
uc.eventRecorder.Eventf(&serviceRef, ...)
// Event recorder handles errors internally, no explicit error handling needed
```

**Service Event Errors**:
```go
// Tombstone object
if !ok {
    utilruntime.HandleError(fmt.Errorf("couldn't get object from tombstone %#v", obj))
    return
}
```

**Annotation Update Errors**:
```go
// Annotation set/remove failure
if err != nil {
    utilruntime.HandleError(err)  // Logged, will retry on next service update
    return
}
```

**No Retry Mechanism**: Once a `ControllerEvent` is deleted from SBDB, it's gone. If subsequent steps fail (service lookup, event creation), the event is not retried. This is acceptable because:
- Service lookup failure is rare (service deleted between event creation and processing)
- Event creation failure is very rare (API server issue)
- Missing a single unidling event is not critical (next traffic will trigger another event)

---

## Detailed Components

### 1. Service VIP Cache

**Purpose**: Map service VIPs (IP:Port) to Kubernetes service names for fast lookup when processing empty_lb_backends events.

**Data Structure**:
```go
type ServiceVIPKey struct {
    vip      string          // "10.96.0.1:80"
    protocol corev1.Protocol // TCP, UDP, or SCTP
}

type unidlingController struct {
    serviceVIPToName map[ServiceVIPKey]types.NamespacedName
    // Example:
    // {
    //   {"10.96.0.1:80", TCP}:    {Namespace: "default", Name: "web"},
    //   {"10.96.0.1:443", TCP}:   {Namespace: "default", Name: "web"},
    //   {"10.96.0.2:53", UDP}:    {Namespace: "kube-system", Name: "kube-dns"},
    //   {"fd00::1:80", TCP}:      {Namespace: "default", Name: "web-ipv6"},
    // }
}
```

**Population**:
```go
// On service add/update
for _, ip := range service.Spec.ClusterIPs {  // ["10.96.0.1", "fd00::1"]
    for _, port := range service.Spec.Ports {  // [{Port: 80, Protocol: TCP}, {Port: 443, Protocol: TCP}]
        vip := JoinHostPortInt32(ip, port.Port)  // "10.96.0.1:80"
        cache[ServiceVIPKey{vip, port.Protocol}] = NamespacedName{service.Namespace, service.Name}
    }
}
```

**Lookup**:
```go
// On empty_lb_backends event
vip := event.EventInfo["vip"]  // "10.96.0.1:80"
protocol := parseProtocol(event.EventInfo["protocol"])  // TCP
serviceName, ok := cache[ServiceVIPKey{vip, protocol}]
if !ok {
    return fmt.Errorf("service not found for VIP %s", vip)
}
```

**Cache Invalidation**:
- **Service Delete**: Remove all VIPs for service
- **Service Update**: Remove old VIPs, add new VIPs (handles ClusterIP changes)
- **No TTL**: Cache entries persist until service is deleted

**Thread Safety**: All cache operations protected by `serviceVIPToNameLock` mutex

### 2. OVN ControllerEvent Monitoring

**Purpose**: Watch OVN Southbound Database `Controller_Event` table for `empty_lb_backends` events created when traffic arrives at a load balancer with no backends.

**Event Handler Setup**:
```go
sbClient.Cache().AddEventHandler(&libovsdbcache.EventHandlerFuncs{
    AddFunc: func(_ string, m model.Model) {
        if event, ok := m.(*sbdb.ControllerEvent); ok {
            if event.EventType == sbdb.ControllerEventEventTypeEmptyLbBackends {
                uc.eventQueue <- *event
            }
        }
    },
})
```

**Initial Population** (on controller start):
```go
// Fetch existing events from SBDB
var controllerEvents []sbdb.ControllerEvent
ctx, cancel := context.WithTimeout(context.Background(), OVSDBTxnTimeout)
defer cancel()
err := sbClient.List(ctx, &controllerEvents)

// Process existing events asynchronously
go func() {
    for _, event := range controllerEvents {
        uc.eventQueue <- event
    }
}()
```

**Why Initial Population?**
- libovsdb event handlers should be added before Monitor is set
- Manually populate current events to avoid missing events during startup
- May get duplicate events (event added before Monitor starts + from initial population)
- Duplicates are harmless: extra NeedPods event logged but no side effects

**Event Deletion**:
```go
// After processing, delete event from SBDB
op := uc.sbClient.Where(&event).Delete()
result := uc.sbClient.Transact(ctx, op...)
// Event is removed from SBDB, won't be processed again
```

**OVN SBDB Schema**:
```
Controller_Event {
    _uuid:       <uuid>
    event_type:  "empty_lb_backends"
    event_info:  map<string, string> {
        "vip":          "10.96.0.1:80"
        "protocol":     "tcp"
        "load_balancer": "Service_default/my-service_TCP_cluster"
    }
    seq_num:     <integer>
}
```

**How Events Are Created**:
1. Services Controller sets OVN Load_Balancer option `event=true` for idled services
2. Traffic arrives at load balancer with no backends
3. OVN automatically creates `Controller_Event` row in SBDB
4. Unidling controller detects event via libovsdb cache event handler

### 3. NeedPods Event Generation

**Purpose**: Create Kubernetes Event with type `NeedPods` for the service, signaling external controllers to scale up the deployment.

**Event Structure**:
```yaml
apiVersion: v1
kind: Event
metadata:
  name: my-service.17abc123
  namespace: default
type: Normal
reason: NeedPods
message: "The service my-service needs pods"
involvedObject:
  kind: Service
  namespace: default
  name: my-service
  uid: "abc-123-def"
firstTimestamp: "2026-04-17T12:00:00Z"
lastTimestamp: "2026-04-17T12:00:05Z"
count: 3
```

**Event Creation**:
```go
serviceRef := corev1.ObjectReference{
    Kind:      "Service",
    Namespace: serviceName.Namespace,
    Name:      serviceName.Name,
}

uc.eventRecorder.Eventf(&serviceRef, corev1.EventTypeNormal, "NeedPods",
    "The service %s needs pods", serviceName.Name)
```

**Event Recorder**: Uses Kubernetes `record.EventRecorder` interface
- Automatically de-duplicates events (same reason + object within 10 minutes)
- Increments `count` field instead of creating new event
- Events auto-expire after 1 hour (Kubernetes default)

**Who Watches NeedPods Events?**
- **OpenShift Unidling Controller**: Watches `NeedPods` events, scales Deployment/ReplicaSet from 0 to configured replicas
- **Custom Controllers**: Any controller can watch `NeedPods` events to implement auto-scaling

**Example Usage**:
```bash
# Watch NeedPods events
kubectl get events --field-selector reason=NeedPods --watch

# Check service events
kubectl describe service my-service
# Events:
#   Type    Reason     Age   From                   Message
#   ----    ------     ----  ----                   -------
#   Normal  NeedPods   5s    ovnkube-controller     The service my-service needs pods
```

### 4. Idled-At Annotation Detection

**Purpose**: Identify services that should generate empty_lb_backends events (services with idled-at annotation).

**Annotation Pattern**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
  namespace: default
  annotations:
    # OpenShift sets this when idling a service
    idling.alpha.openshift.io/idled-at: "2026-04-17T11:00:00Z"
    # or any other annotation ending with /idled-at
    custom.io/idled-at: "2026-04-17T11:00:00Z"
```

**Detection Logic**:
```go
func HasIdleAt(svc *corev1.Service) bool {
    if svc == nil || svc.Annotations == nil {
        return false
    }

    // Check for any annotation key ending with "/idled-at"
    for annotationKey := range svc.Annotations {
        if strings.HasSuffix(annotationKey, IdledAtSuffix) {  // "/idled-at"
            return true
        }
    }

    return false
}
```

**Why Suffix Matching?**
- OpenShift uses `idling.alpha.openshift.io/idled-at`
- Other controllers may use different prefixes
- Allows flexibility for custom idling implementations

**Integration with Services Controller**:
```go
func lbOpts(service *corev1.Service) LBOpts {
    lbOptions := LBOpts{
        Reject:       true,   // Default: reject connections to empty LB
        EmptyLBEvents: false,  // Default: don't generate events
    }

    if config.Kubernetes.OVNEmptyLbEvents {  // Feature flag
        if unidling.HasIdleAt(service) {
            lbOptions.Reject = false        // Don't reject, let traffic through
            lbOptions.EmptyLBEvents = true  // Generate empty_lb_backends event
        }

        if unidling.IsOnGracePeriod(service) {
            lbOptions.Reject = false        // Don't reject during grace period
            lbOptions.EmptyLBEvents = true  // Keep generating events (OVN limitation)
        }
    }

    return lbOptions
}
```

**OVN Load_Balancer Options**:
```
# Idled service (has idled-at annotation)
Load_Balancer {
    name: "Service_default/my-service_TCP_cluster"
    vips: {"10.96.0.1:80": ""}  // Empty backends
    options: {
        "reject":      "false",  // Don't reject connections
        "event":       "true",   // Generate empty_lb_backends event
        "skip_snat":   "false",
        ...
    }
}

# Normal service (no idled-at annotation)
Load_Balancer {
    name: "Service_default/normal-service_TCP_cluster"
    vips: {"10.96.0.2:80": ""}  // Empty backends
    options: {
        "reject":      "true",   // Reject connections (TCP RST)
        "event":       "false",  // No events
        "skip_snat":   "false",
        ...
    }
}
```

### 5. Unidled-At Annotation Management

**Purpose**: Track when a service was unidled to implement a 30-second grace period where the service doesn't reject connections even if backends are not yet ready.

**Annotation Set** (when service unidled):
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
  namespace: default
  annotations:
    # OpenShift removes idled-at when unidling
    # idling.alpha.openshift.io/idled-at: <removed>

    # Unidled-at controller sets this
    k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"
```

**Grace Period Check**:
```go
const GracePeriodDuration = 30 * time.Second

func IsOnGracePeriod(svc *corev1.Service) bool {
    unidledAtStr := svc.Annotations["k8s.ovn.org/unidled-at"]
    unidledAtTime, _ := time.Parse(time.RFC3339, unidledAtStr)

    endOfGracePeriod := unidledAtTime.Add(GracePeriodDuration)
    return time.Now().Before(endOfGracePeriod)
    // Returns true if unidled less than 30 seconds ago
}
```

**Grace Period Behavior**:
```
T+0s:  Service unidled (idled-at removed)
       → unidled-at controller sets k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"
       → Services controller sets LB options: reject=false, event=true

T+5s:  Deployment scaled to 1 replica
       → Pod starting, not yet Ready
       → Traffic arrives: no backends yet
       → LB generates empty_lb_backends event (because event=true)
       → Unidling controller generates NeedPods event (again, harmless)

T+15s: Pod becomes Ready, endpoint created
       → LB now has backends
       → No more empty_lb_backends events

T+30s: Grace period ends
       → Services controller checks IsOnGracePeriod() → false
       → LB options: reject=true, event=false (normal service)

T+35s: Pod crashes, no backends again
       → LB rejects connections (TCP RST)
       → No empty_lb_backends events (service no longer idled)
```

**Why Grace Period?**
- Gives time for pods to start and become Ready after unidling
- Prevents connection rejections during pod startup
- Avoids race condition: service unidled but pods not ready yet

**OVN Limitation**:
```go
// OVN does not support: reject=false AND event=false
// Bug: https://bugzilla.redhat.com/show_bug.cgi?id=2177173
// Workaround: Set event=true during grace period even though we don't need events
if IsOnGracePeriod(service) {
    lbOptions.Reject = false
    lbOptions.EmptyLBEvents = true  // Required by OVN, extra events harmless
}
```

### 6. Protocol Mapping

**Purpose**: Convert between OVN protocol strings and Kubernetes protocol enums.

**OVN to Kubernetes**:
```go
proto := event.EventInfo["protocol"]  // "tcp", "udp", "sctp" (lowercase)

var protocol corev1.Protocol
switch proto {
case "udp":
    protocol = corev1.ProtocolUDP
case "sctp":
    protocol = corev1.ProtocolSCTP
default:  // "tcp" or empty
    protocol = corev1.ProtocolTCP
}
```

**Kubernetes to OVN**:
```go
// Used when building VIP cache key
vipKey := ServiceVIPKey{
    vip:      "10.96.0.1:80",
    protocol: service.Spec.Ports[0].Protocol,  // corev1.ProtocolTCP
}
```

**Why Protocol Matters?**
- Same IP:Port can have different services for TCP vs UDP
- Example:
  - `10.96.0.1:53` TCP → `kube-dns` (DNS queries)
  - `10.96.0.1:53` UDP → `kube-dns` (DNS queries)
- Cache must distinguish by protocol to avoid conflicts

---

## Configuration

### Feature Flag

**Enable OVN Empty LB Events**:
```yaml
# ovnkube-config ConfigMap
apiVersion: v1
kind: ConfigMap
metadata:
  name: ovnkube-config
  namespace: ovn-kubernetes
data:
  ovn-empty-lb-events: "true"  # Enable unidling feature
```

**Default**: `false` (feature disabled)

**Impact When Disabled**:
- Services with `idled-at` annotation still have `reject=true`
- Connections to idled services are rejected (TCP RST)
- No `empty_lb_backends` events generated
- No `NeedPods` events generated
- Unidling does not work

### Service Annotations

**Idling Annotation** (set by external controller):
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
  namespace: default
  annotations:
    # Standard OpenShift idling annotation
    idling.alpha.openshift.io/idled-at: "2026-04-17T11:00:00Z"

    # Alternative: any annotation ending with /idled-at works
    custom.example.com/idled-at: "2026-04-17T11:00:00Z"
```

**Unidled Annotation** (set by unidled-at controller):
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
  namespace: default
  annotations:
    # Set when service is unidled (idled-at removed)
    k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"

    # Removed when service is re-idled (idled-at added back)
```

### Example Workflow

**1. Initial State (Service Running)**:
```yaml
apiVersion: v1
kind: Service
metadata:
  name: web
  namespace: default
spec:
  clusterIP: 10.96.0.1
  ports:
    - port: 80
      protocol: TCP
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  namespace: default
spec:
  replicas: 3
```

**2. Service Idled** (OpenShift controller scales deployment to 0):
```yaml
# OpenShift sets annotation
apiVersion: v1
kind: Service
metadata:
  name: web
  namespace: default
  annotations:
    idling.alpha.openshift.io/idled-at: "2026-04-17T11:00:00Z"
---
# Deployment scaled to 0
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
spec:
  replicas: 0
```

**3. Traffic Arrives**:
```bash
# Client tries to connect
curl http://10.96.0.1:80

# OVN Load_Balancer has no backends
# → Creates ControllerEvent in SBDB:
#   {
#     event_type: "empty_lb_backends",
#     event_info: {"vip": "10.96.0.1:80", "protocol": "tcp"}
#   }
```

**4. Unidling Controller Processes Event**:
```bash
# Kubernetes Event created
kubectl get events
# NAMESPACE   TYPE     REASON     OBJECT          MESSAGE
# default     Normal   NeedPods   service/web     The service web needs pods
```

**5. External Controller Scales Up**:
```yaml
# OpenShift unidling controller sees NeedPods event
# → Removes idled-at annotation
# → Scales deployment back to previous replicas
apiVersion: v1
kind: Service
metadata:
  name: web
  annotations:
    # idled-at removed
    k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"  # Set by unidled-at controller
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
spec:
  replicas: 3  # Scaled back up
```

**6. Grace Period**:
```
T+0s:  unidled-at set, pods starting
T+0-30s: Grace period active
         - LB: reject=false, event=true
         - Connections timeout (no backends yet)
         - Extra NeedPods events may be generated (harmless)
T+10s: Pods become Ready, endpoints created
       - LB has backends now
       - Connections succeed
T+30s: Grace period ends
       - LB: reject=true, event=false (back to normal)
```

---

## Testing

### Unit Tests

**File**: `go-controller/pkg/ovn/controller/unidling/unidle_test.go`

**Test Coverage**:
- Service VIP cache operations (add, update, delete)
- Protocol mapping (TCP, UDP, SCTP)
- ControllerEvent parsing
- Service lookup by VIP
- Annotation detection (HasIdleAt, getUnidleAt)
- Grace period calculation (IsOnGracePeriod)

**Example Test**:
```go
func TestServiceVIPCache(t *testing.T) {
    uc := &unidlingController{
        serviceVIPToName: map[ServiceVIPKey]types.NamespacedName{},
    }

    // Add service VIP
    uc.AddServiceVIPToName("10.96.0.1:80", corev1.ProtocolTCP, "default", "web")

    // Lookup should succeed
    name, ok := uc.GetServiceVIPToName("10.96.0.1:80", corev1.ProtocolTCP)
    assert.True(t, ok)
    assert.Equal(t, "default", name.Namespace)
    assert.Equal(t, "web", name.Name)

    // Different protocol should not match
    _, ok = uc.GetServiceVIPToName("10.96.0.1:80", corev1.ProtocolUDP)
    assert.False(t, ok)
}
```

### Integration Tests

**Test Scenarios** (with OVSDB harness):

1. **ControllerEvent to NeedPods**:
   - Inject ControllerEvent into SBDB cache
   - Verify: Event deleted from SBDB, NeedPods event created

2. **Service VIP Cache Population**:
   - Create service with ClusterIP
   - Verify: VIP added to cache

3. **Unidled-At Annotation**:
   - Create service with idled-at annotation
   - Remove idled-at annotation
   - Verify: unidled-at annotation set with current timestamp

4. **Grace Period**:
   - Set unidled-at annotation
   - Check IsOnGracePeriod immediately → true
   - Wait 31 seconds
   - Check IsOnGracePeriod → false

### E2E Tests

**File**: `test/e2e/unidling.go`

**Test Scenarios**:

1. **Generate NeedPods for Idled Service**:
   - Create service with `idled-at` annotation
   - Create backend pod
   - Delete backend pod (simulate idling)
   - Send traffic to service
   - Verify: `NeedPods` event generated

2. **No NeedPods When Annotation Removed** (skipped due to OVN limitation):
   - Create idled service
   - Remove `idled-at` annotation
   - Send traffic
   - Verify: No new `NeedPods` events (grace period behavior)

3. **No NeedPods When Has Backend**:
   - Create idled service
   - Add backend pod
   - Send traffic
   - Verify: Traffic succeeds, no `NeedPods` events

4. **NeedPods When Backends Added Then Removed**:
   - Create idled service
   - Add backend pod
   - Delete backend pod
   - Send traffic
   - Verify: New `NeedPods` event generated

**Running Tests**:
```bash
# Unit tests
make test GINKGO_FOCUS="Unidling"

# E2E tests
make test-e2e GINKGO_FOCUS="Unidling"

# Specific scenario
make test-e2e GINKGO_FOCUS="Should generate a NeedPods event for traffic destined to idled services"
```

---

## Metrics & Observability

### Prometheus Metrics

**Endpoint**: `http://ovnkube-node:9108/metrics`

**Controller-Specific Metrics** (not currently exposed, potential additions):
```
# Number of cached service VIPs
ovnkube_controller_unidling_cached_vips_total{zone="local"} 42

# ControllerEvents processed
ovnkube_controller_unidling_events_processed_total{zone="local"} 15

# NeedPods events generated
ovnkube_controller_unidling_needpods_events_generated_total{zone="local"} 12

# Service cache misses (VIP not found)
ovnkube_controller_unidling_cache_misses_total{zone="local"} 3
```

**General Metrics**:
```
# Controller running status
ovnkube_controller_ready{controller="unidling"} 1
```

### Logging

**Log Levels**:
- **Info**: Controller lifecycle events
- **V(5)**: NeedPods event generation

**Key Log Messages**:
```go
// Controller initialization
klog.Info("Registering OVN SB ControllerEvent handler")
klog.Info("Populating Initial ControllerEvent events")
klog.Info("Setting up event handlers for services")

// Event processing
klog.V(5).Infof("Sending a NeedPods event for service %s in namespace %s.", serviceName, serviceName.Namespace)

// Errors
klog.Error(err)  // ControllerEvent processing error
klog.Warningf("Bad value [%s] for [%s] annotation on service [%s/%s]", ...)
```

**Structured Logging Example**:
```bash
# Follow unidling events
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep -i "needpods\|unidl"

# Check service cache updates
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "service.*add\|service.*delete"
```

### Events

**Kubernetes Events** (on Service):
```yaml
# NeedPods event
Type: Normal
Reason: NeedPods
Message: "The service my-service needs pods"
InvolvedObject:
  kind: Service
  name: my-service
  namespace: default
FirstTimestamp: 2026-04-17T12:00:00Z
Count: 3
```

**Viewing Events**:
```bash
# All NeedPods events in namespace
kubectl get events -n default --field-selector reason=NeedPods

# Service-specific events
kubectl describe service my-service
```

### OVN Database Inspection

**Check Load Balancer Options**:
```bash
# List load balancers with event option
ovn-nbctl --db=tcp:127.0.0.1:6641 find Load_Balancer options:event=true

# Show load balancer details
ovn-nbctl --db=tcp:127.0.0.1:6641 list Load_Balancer Service_default/my-service_TCP_cluster
```

**Check ControllerEvents** (OVN SBDB):
```bash
# List all controller events
ovn-sbctl --db=tcp:127.0.0.1:6642 list Controller_Event

# Show empty_lb_backends events
ovn-sbctl --db=tcp:127.0.0.1:6642 find Controller_Event event_type=empty_lb_backends
```

---

## Troubleshooting

### Scenario 1: NeedPods Events Not Generated

**Symptoms**:
- Service has `idled-at` annotation
- Service has no endpoints
- Traffic sent to service
- No `NeedPods` events created

**Diagnosis**:
```bash
# Check feature flag
kubectl get configmap ovnkube-config -n ovn-kubernetes -o yaml | grep ovn-empty-lb-events
# Expected: ovn-empty-lb-events: "true"

# Check service annotation
kubectl get service my-service -o jsonpath='{.metadata.annotations}' | jq
# Expected: annotation ending with "/idled-at"

# Check load balancer options
ovn-nbctl --db=tcp:127.0.0.1:6641 find Load_Balancer name~my-service
# Expected: options: {"event": "true", "reject": "false"}

# Check for controller events in SBDB
ovn-sbctl --db=tcp:127.0.0.1:6642 list Controller_Event
# Expected: event_type: "empty_lb_backends"

# Check unidling controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep -i needpods
```

**Root Cause**:
- Feature flag `ovn-empty-lb-events` not set to `true`
- Service annotation doesn't end with `/idled-at`
- Load balancer has `event=false` (Services Controller not detecting idled-at)
- ControllerEvent created but not processed (controller not running)

**Resolution**:
```bash
# Enable feature flag
kubectl patch configmap ovnkube-config -n ovn-kubernetes --type=merge -p '
data:
  ovn-empty-lb-events: "true"'

# Restart ovnkube-controller pods to pick up config
kubectl delete pods -n ovn-kubernetes -l app=ovnkube-node

# Verify annotation format
kubectl annotate service my-service idling.alpha.openshift.io/idled-at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Force traffic to service to trigger event
kubectl run -it --rm debug --image=nicolaka/netshoot -- curl http://my-service:80
```

**Prevention**:
- Set feature flag in initial deployment
- Use standard OpenShift idling annotations
- Verify load balancer options after service creation

### Scenario 2: NeedPods Events Generated But Service Not Unidled

**Symptoms**:
- `NeedPods` events created successfully
- Service remains scaled to 0
- No pods created

**Diagnosis**:
```bash
# Check NeedPods events
kubectl get events --field-selector reason=NeedPods
# Expected: Events for the service

# Check for external unidling controller (OpenShift)
kubectl get pods -n openshift-controller-manager | grep controller-manager
# Expected: controller-manager pods running

# Check deployment replicas
kubectl get deployment my-app -o jsonpath='{.spec.replicas}'
# Expected: Still 0

# Check deployment annotations (OpenShift stores previous replicas)
kubectl get deployment my-app -o jsonpath='{.metadata.annotations}' | jq
```

**Root Cause**:
- External unidling controller not running (OpenShift only)
- External controller not watching `NeedPods` events
- Deployment missing annotations for previous replica count

**Resolution**:
```bash
# Manual unidling (if external controller not available)
# 1. Remove idled-at annotation
kubectl annotate service my-service idling.alpha.openshift.io/idled-at-

# 2. Scale deployment manually
kubectl scale deployment my-app --replicas=1

# For OpenShift: check controller manager logs
oc logs -n openshift-controller-manager deployment/controller-manager | grep -i unidl
```

**Prevention**:
- Deploy external unidling controller (or implement custom controller)
- Test unidling workflow in development before production
- Monitor `NeedPods` events for anomalies

### Scenario 3: Service VIP Not Found in Cache

**Symptoms**:
- ControllerEvent created in SBDB
- Event processed by unidling controller
- Error logged: "can't find service for vip X:Y"
- No `NeedPods` event created

**Diagnosis**:
```bash
# Check service exists
kubectl get service my-service
# Expected: Service exists with ClusterIP

# Check controller logs for cache operations
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "VIP\|cache"

# Check if service was created before controller started
kubectl get service my-service -o jsonpath='{.metadata.creationTimestamp}'
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | head -1
# Compare timestamps

# Check ControllerEvent VIP format
ovn-sbctl --db=tcp:127.0.0.1:6642 list Controller_Event
# Expected event_info: {"vip": "10.96.0.1:80", "protocol": "tcp"}

# Check service ClusterIP and port
kubectl get service my-service -o jsonpath='{.spec.clusterIP}:{.spec.ports[0].port}'
# Should match VIP in ControllerEvent
```

**Root Cause**:
- Service created before unidling controller started (cache not populated)
- Service deleted between ControllerEvent creation and processing
- VIP format mismatch (IPv6 with brackets vs without)
- Protocol mismatch (service has TCP, event has UDP)

**Resolution**:
```bash
# Force service update to repopulate cache
kubectl annotate service my-service force-update="$(date +%s)" --overwrite

# Restart unidling controller to repopulate cache
kubectl delete pod -n ovn-kubernetes ovnkube-node-xxxxx

# Wait for cache population
sleep 5

# Retry traffic to generate new ControllerEvent
kubectl run -it --rm debug --image=nicolaka/netshoot -- curl http://my-service:80
```

**Prevention**:
- Initial population logic handles services created before controller start
- Ensure controller starts before services are created (deployment order)
- Monitor cache miss metrics

### Scenario 4: Grace Period Not Working

**Symptoms**:
- Service unidled (idled-at annotation removed)
- Pods not yet Ready
- Connections rejected (TCP RST) instead of timing out

**Diagnosis**:
```bash
# Check unidled-at annotation
kubectl get service my-service -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/unidled-at}'
# Expected: Recent timestamp (within last 30 seconds)

# Parse timestamp
unidled_at=$(kubectl get service my-service -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/unidled-at}')
echo "Unidled at: $unidled_at"
echo "Current time: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Check load balancer options
ovn-nbctl --db=tcp:127.0.0.1:6641 find Load_Balancer name~my-service
# Expected during grace period: options: {"event": "true", "reject": "false"}

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -i "grace\|unidl"
```

**Root Cause**:
- `unidled-at` annotation not set (unidled-at controller not running)
- `unidled-at` annotation has wrong format (parsing fails)
- Services Controller not checking `IsOnGracePeriod()`
- Grace period already expired (>30 seconds since unidling)

**Resolution**:
```bash
# Manually set unidled-at annotation
kubectl annotate service my-service k8s.ovn.org/unidled-at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" --overwrite

# Force services controller to reconcile
kubectl annotate service my-service force-reconcile="$(date +%s)" --overwrite

# Verify load balancer options updated
ovn-nbctl --db=tcp:127.0.0.1:6641 find Load_Balancer name~my-service | grep options
```

**Prevention**:
- Ensure both unidling and unidled-at controllers are running
- Verify annotation format matches RFC3339
- Monitor grace period expirations

### Scenario 5: Duplicate NeedPods Events

**Symptoms**:
- Multiple `NeedPods` events created for same service
- Events have increasing `count` field
- Deployment already scaled up but events keep coming

**Diagnosis**:
```bash
# Check NeedPods events count
kubectl get events --field-selector reason=NeedPods,involvedObject.name=my-service
# Expected: count > 1

# Check service endpoints
kubectl get endpoints my-service
# Expected: Endpoints exist (pods Ready)

# Check load balancer backends
ovn-nbctl --db=tcp:127.0.0.1:6641 find Load_Balancer name~my-service
# Expected: vips: {"10.96.0.1:80": "10.244.1.5:8080,10.244.2.3:8080"}

# Check for remaining ControllerEvents in SBDB
ovn-sbctl --db=tcp:127.0.0.1:6642 find Controller_Event event_type=empty_lb_backends
```

**Root Cause**:
- Grace period active: service still has `event=true` even with backends
- Endpoints not yet synced to load balancer (lag between endpoint creation and LB update)
- Multiple ControllerEvents created before first event processed
- OVN limitation: `event=true` continues generating events until option changed

**Resolution**:
```bash
# Check if in grace period
unidled_at=$(kubectl get service my-service -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/unidled-at}')
echo "Unidled at: $unidled_at (grace period: 30 seconds)"

# Wait for grace period to expire
sleep 35

# Wait for endpoints to sync
kubectl wait --for=condition=Ready pod -l app=my-app --timeout=60s

# Verify load balancer has backends and event=false
ovn-nbctl --db=tcp:127.0.0.1:6641 find Load_Balancer name~my-service
```

**Prevention**:
- Accept duplicate events as normal during grace period
- Event recorder de-duplicates automatically (increments count)
- External controllers should be idempotent (handle duplicate NeedPods events)

---

## Performance

### Resource Requirements

**CPU**:
- **Baseline**: 1-5m (idle, no events)
- **Event Processing**: 1-2m per event
- **Service Cache Update**: <1m per service

**Memory**:
- **Baseline**: 10-20 MB
- **VIP Cache**: ~100 bytes per service port
- **Event Queue**: Unbuffered channel (minimal overhead)

**SBDB Transaction Load**:
- **Event Deletion**: 1 transaction per event (after processing)

### Latency

**End-to-End Unidling Latency**:
```
Client sends traffic
  ↓
OVN detects empty backends (immediate)
  ↓
OVN creates ControllerEvent in SBDB (~10ms)
  ↓
libovsdb cache event handler triggers (~50ms)
  ↓
Event added to queue (immediate)
  ↓
Unidling controller processes event (~5ms)
  - SBDB transaction to delete event (~10ms)
  - VIP cache lookup (<1ms)
  - Kubernetes Event creation (~50ms)
  ↓
External controller sees NeedPods event (~100ms)
  ↓
External controller scales deployment (~200ms)
  ↓
Pods scheduled and started (~5-30 seconds)
  ↓
Endpoints created and synced to LB (~2-5 seconds)
  ↓
Traffic succeeds

Total: ~7-35 seconds (dominated by pod startup)
```

**Event Processing Latency**:
```
ControllerEvent created in SBDB
  ↓ ~50ms (libovsdb cache sync)
Event added to queue
  ↓ immediate (unbuffered channel)
Event processed
  ↓ ~65ms (SBDB delete + K8s event create)
NeedPods event visible

Total: ~115ms
```

### Throughput

**Event Processing Throughput**:
- **Events per second**: ~10-20 (single worker)
- **Typical load**: <1 event per minute (idling is rare)

**VIP Cache Operations**:
- **Updates per second**: ~100-200 (service add/update/delete)
- **Typical load**: 1-5 per minute (service churn)

### Scalability

**Limits**:
- **Max services**: No hard limit (cache scales linearly with services)
- **Max VIPs per service**: No limit (dual-stack + multiple ports = multiple VIPs)
- **Max concurrent events**: No limit (queue unbuffered, but processed serially)

**Scaling Factors**:

| Factor | Impact | Mitigation |
|--------|--------|------------|
| Number of services | Linear (VIP cache size) | Minimal memory footprint per service |
| Number of idled services | Linear (event rate) | Events are rare (only on first traffic) |
| Number of ports per service | Linear (VIPs per service) | Cache lookup is O(1) hash map |
| Event processing failures | None (events deleted before processing) | Best-effort, no retry |

---

## Interconnect Mode Specifics

### Database Scope

**SBDB**: **Per-Zone** (local standalone database)

```
Zone 1:
  Controller_Event table contains events for LBs in zone 1 only
  Unidling controller processes zone 1 events only

Zone 2:
  Controller_Event table contains events for LBs in zone 2 only
  Unidling controller processes zone 2 events only
```

**Key Differences from Central Mode**:
- Each zone has its own OVN SB Controller_Event table
- Events created based on traffic in that zone
- No cross-zone event sharing (events are zone-local)

### SBDB Operations

**ControllerEvent Monitoring** (zone-local):
```go
// Each zone's controller monitors its own SBDB
sbClient.Cache().AddEventHandler(&EventHandlerFuncs{
    AddFunc: func(_ string, m model.Model) {
        if event, ok := m.(*sbdb.ControllerEvent); ok {
            // Only events from local SBDB
            uc.eventQueue <- *event
        }
    },
})
```

**Event Deletion** (zone-local):
```go
// Delete event from local SBDB only
op := uc.sbClient.Where(&event).Delete()
uc.sbClient.Transact(ctx, op...)
// Event deleted from zone's SBDB, other zones unaffected
```

**Why Zone-Local Events?**
- Load balancers are distributed (exist in all zones)
- Traffic can arrive at any zone
- Each zone generates events independently based on local traffic
- NeedPods events are cluster-scoped (visible to all zones)

### Multi-Zone Behavior

**Scenario**: Service idled, traffic arrives from different zones

```
Zone 1:
  Client pod sends traffic to service VIP
  ↓
  OVN LB in zone 1 has no backends
  ↓
  Zone 1 SBDB: ControllerEvent created
  ↓
  Zone 1 unidling controller: NeedPods event created

Zone 2 (simultaneously):
  Client pod sends traffic to same service VIP
  ↓
  OVN LB in zone 2 has no backends
  ↓
  Zone 2 SBDB: ControllerEvent created
  ↓
  Zone 2 unidling controller: NeedPods event created

Result:
  2 NeedPods events created (one per zone)
  Kubernetes Event de-duplication: count=2
  External controller sees 1 event with count=2
```

**Why Multiple Events Are Acceptable**:
- Event recorder de-duplicates by reason + object + 10-minute window
- External controller should be idempotent (scaling 0→1 twice = 1 replica)
- Multiple zones ensure high availability (if one zone's controller fails, other zone can still unidle)

---

## Code-Level Details

### Data Structures

**unidlingController**:
```go
type unidlingController struct {
    eventQueue           chan sbdb.ControllerEvent  // Unbuffered
    eventRecorder        record.EventRecorder       // Kubernetes event recorder
    serviceVIPToName     map[ServiceVIPKey]types.NamespacedName
    serviceVIPToNameLock sync.Mutex                 // Protects serviceVIPToName
    sbClient             libovsdbclient.Client      // OVN SB client
}
```

**ServiceVIPKey**:
```go
type ServiceVIPKey struct {
    vip      string          // "10.96.0.1:80"
    protocol corev1.Protocol // TCP, UDP, or SCTP
}
```

**unidledAtController**:
```go
type unidledAtController struct {
    kube kube.Interface  // Kubernetes client for annotation updates
}
```

### Key Methods

**NewController**:
```go
func NewController(
    recorder record.EventRecorder,
    serviceInformer cache.SharedIndexInformer,
    sbClient libovsdbclient.Client,
) (*unidlingController, error)
```
- **Purpose**: Create unidling controller
- **Setup**: Registers SBDB event handler, service event handlers, initial event population
- **Returns**: Controller instance, error

**Run**:
```go
func (uc *unidlingController) Run(stopCh <-chan struct{})
```
- **Purpose**: Main event processing loop
- **Blocking**: Yes (runs until stopCh closed)
- **Pattern**: Select on eventQueue and stopCh

**handleLbEmptyBackendsEvent**:
```go
func (uc *unidlingController) handleLbEmptyBackendsEvent(event sbdb.ControllerEvent) error
```
- **Purpose**: Process single ControllerEvent
- **Steps**: Delete event from SBDB, lookup service, generate NeedPods event
- **Returns**: Error if processing fails (logged, event already deleted)

**HasIdleAt** (exported, used by Services Controller):
```go
func HasIdleAt(svc *corev1.Service) bool
```
- **Purpose**: Check if service has idled-at annotation
- **Pattern**: Suffix matching (`strings.HasSuffix(key, "/idled-at")`)
- **Returns**: True if any annotation key ends with `/idled-at`

**IsOnGracePeriod** (exported, used by Services Controller):
```go
func IsOnGracePeriod(svc *corev1.Service) bool
```
- **Purpose**: Check if service is within 30-second grace period after unidling
- **Algorithm**: Parse `unidled-at` annotation, add 30 seconds, compare with current time
- **Returns**: True if current time < unidled-at + 30 seconds

---

## API Reference

### Service Annotations

**Idled-At Annotation** (set by external controller):
```yaml
# Standard OpenShift pattern
idling.alpha.openshift.io/idled-at: "2026-04-17T11:00:00Z"

# Alternative patterns (any suffix matching "/idled-at" works)
custom.example.com/idled-at: "2026-04-17T11:00:00Z"
```

**Unidled-At Annotation** (set by unidled-at controller):
```yaml
k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"
```

### Kubernetes Event

**NeedPods Event**:
```yaml
apiVersion: v1
kind: Event
metadata:
  name: my-service.17abc123
  namespace: default
type: Normal
reason: NeedPods
message: "The service my-service needs pods"
involvedObject:
  kind: Service
  namespace: default
  name: my-service
  uid: "abc-123-def"
  apiVersion: v1
firstTimestamp: "2026-04-17T12:00:00Z"
lastTimestamp: "2026-04-17T12:00:05Z"
count: 3
source:
  component: ovnkube-controller
```

### OVN Southbound ControllerEvent

**empty_lb_backends Event**:
```
Controller_Event {
    _uuid:       "12345678-1234-5678-1234-567812345678"
    event_type:  "empty_lb_backends"
    event_info:  map {
        "vip":          "10.96.0.1:80"
        "protocol":     "tcp"
        "load_balancer": "Service_default/my-service_TCP_cluster"
    }
    seq_num:     42
    chassis:     [] or [<chassis-uuid>]
}
```

---

## References

### Related Controllers

- **Services Controller** (Tier 2): Configures OVN Load_Balancer with `event=true` option for idled services
- **Default Network Controller** (Tier 2): Creates cluster router where load balancers attach

### Architecture Documents

- [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)
- [C2: Container Diagram](../../architecture/c4/container.md)
- [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

- [OVN Load Balancer](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Load_Balancer_TABLE)
- [OVN Controller Events](https://www.ovn.org/support/dist-docs/ovn-sb.5.html#Controller_Event_TABLE)
- [OpenShift Application Idling](https://docs.openshift.com/container-platform/latest/applications/idling-applications.html)
- [Kubernetes Events](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/event-v1/)

### Code References

- [Unidling Controller](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/unidling/unidle.go)
- [Unidled-At Controller](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/unidling/unidled_annotation_controller.go)
- [LB Config (Idling Options)](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/services/lb_config.go)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Unidling Controller documentation |
