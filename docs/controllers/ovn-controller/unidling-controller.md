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

| Property | Unidling controller | Unidled-at annotation controller |
|----------|---------------------|----------------------------------|
| **Pod** | `ovnkube-node` | `ovnkube-control-plane` |
| **Container** | `ovnkube-controller` | `ovnkube-cluster-manager` |
| **Workload** | DaemonSet (one per node, one zone per node in interconnect mode) | Deployment (leader-elected) |
| **Started by** | `DefaultNetworkController.run` | `NewClusterManager` |
| **Scope** | The zone's OVN SB `Controller_Event` rows | All Services in the cluster |
| **Enabled by** | `--ovn-empty-lb-events` | `--ovn-empty-lb-events` |

### API Versions

| Resource | Group | Version | Kind |
|----------|-------|---------|------|
| Service | core | v1 | Service |
| Event | core | v1 | Event |

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/unidling/unidle.go` | Unidling controller (SB event handling, `NeedPods` events) |
| `go-controller/pkg/ovn/controller/unidling/unidled_annotation_controller.go` | Unidled-at annotation controller, `HasIdleAt`, `IsOnGracePeriod` |
| `go-controller/pkg/ovn/controller/services/lb_config.go` | Load balancer options configuration (sets event=true for idled services) |

---

## Architecture

### Two-Controller Design

The unidling feature consists of **two independent controllers** that run in different components:

1. **Unidling Controller** (ovnkube-controller, this doc): Monitors OVN SBDB events, generates `NeedPods` Kubernetes events
2. **Unidled-At Annotation Controller** (ovnkube-cluster-manager): Sets `k8s.ovn.org/unidled-at` when a service loses its `*/idled-at` annotation, which the services controller uses for a 30-second grace period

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

    subgraph "Unidling Controller (ovnkube-controller)"
        CACHE[Service VIP Cache<br/>map VIP → Service Name]
        QUEUE[Event Queue<br/>chan ControllerEvent]
        HANDLER[Event Handler<br/>Process empty_lb_backends]
    end

    subgraph "Unidled-At Controller (ovnkube-cluster-manager)"
        WATCHER[Service Watcher<br/>idled-at annotation]
        ANNOTATOR[Annotation Manager<br/>Set/remove unidled-at]
    end

    subgraph "Services Controller (ovnkube-controller)"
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
- **Service** (unidled-at): Registers only an update handler; it acts only when the presence of a `*/idled-at` annotation differs between the old and new object
- **ControllerEvent**: Only processes events with `event_type = "empty_lb_backends"`

### Manages

| Resource | Ownership | Lifecycle |
|----------|-----------|-----------|
| **Kubernetes Event** (NeedPods) | Emitted on the Service each time an `empty_lb_backends` row is handled | Ephemeral (retention is the API server's event TTL) |
| **Service Annotation** (`k8s.ovn.org/unidled-at`) | Set when the `*/idled-at` annotation is removed, removed when it is added again | Updated by the unidled-at controller in cluster manager |

**No OVN Resource Ownership**: The unidling controller only *reads* the OVN SBDB `Controller_Event` table and *deletes* the rows it handles. It does not create or own any OVN resources. The `event` and `reject` options on the load balancers are written by the services controller.

### Dependencies

**Upstream Dependencies**:
- **Services Controller**: Configures OVN Load_Balancer rows with `event=true`, `reject=false` for idled services (`lbOpts` in `lb_config.go`)
- **Southbound client**: `NewController` fails if the SB client is not connected (it needs the client cache to register its handler)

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

**On Service Update**: there is no separate update method. `NewController` registers an inline
`UpdateFunc` that removes the old object's VIPs and adds the new object's VIPs:
```go
UpdateFunc: func(old, new interface{}) {
    uc.onServiceDelete(old)
    uc.onServiceAdd(new)
},
```

**On Service Delete**:
```go
func (uc *unidlingController) onServiceDelete(obj interface{}) {
    svc, ok := obj.(*corev1.Service)
    if !ok {
        // ... unwrap cache.DeletedFinalStateUnknown tombstone, report and return on failure
    }

    // Remove all VIPs for this service from cache
    if util.ServiceTypeHasClusterIP(svc) && util.IsClusterIPSet(svc) {
        for _, ip := range util.GetClusterIPs(svc) {
            for _, svcPort := range svc.Spec.Ports {
                vip := util.JoinHostPortInt32(ip, svcPort.Port)
                uc.DeleteServiceVIPToName(vip, svcPort.Protocol)
            }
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
    // STEP 1: Delete the event row from SBDB
    op, err := uc.sbClient.Where(&event).Delete()
    if err != nil {
        return err
    }
    ctx, cancel := context.WithTimeout(context.Background(), config.Default.OVSDBTxnTimeout)
    defer cancel()
    result, err := uc.sbClient.Transact(ctx, op...)
    if err != nil {
        return err  // Logged by Run; the event is not re-queued
    }
    _, err = ovsdb.CheckOperationResults(result, op)
    if err != nil {
        return err
    }

    // STEP 2: Extract VIP and protocol from event
    vip, ok := event.EventInfo["vip"]  // e.g., "10.96.0.1:80"
    if !ok {
        return fmt.Errorf("vip not found in controller event %s with event_info %v", event.UUID, event.EventInfo)
    }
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
    klog.V(5).Infof("Sending a NeedPods event for service %s in namespace %s.", serviceName.Name, serviceName.Namespace)
    uc.eventRecorder.Eventf(&serviceRef, corev1.EventTypeNormal, "NeedPods", "The service %s needs pods", serviceName.Name)

    return nil
}
```

**Event Structure** (OVN SBDB `Controller_Event` row, as modelled by `sbdb.ControllerEvent`):
```
Controller_Event {
    _uuid: "abc123..."
    chassis: <chassis uuid, optional>
    event_type: "empty_lb_backends"
    event_info: {
        "vip": "10.96.0.1:80",
        "protocol": "tcp",
        "load_balancer": "<Load_Balancer UUID>"
    }
    seq_num: 42
}
```

The controller reads only the `vip` and `protocol` keys of `event_info`.

#### Unidled-At Annotation Controller

This controller runs in `ovnkube-cluster-manager`. It is created by `NewUnidledAtController`,
which only registers an `UpdateFunc` on the Service informer.

**Detect Unidling**:
```go
func (uac *unidledAtController) onServiceUpdate(old, new interface{}) {
    oldSvc := old.(*corev1.Service)
    newSvc := new.(*corev1.Service)

    oldSvcIdleAt := HasIdleAt(oldSvc)  // Check for */idled-at annotation
    newSvcIdleAt := HasIdleAt(newSvc)

    if oldSvcIdleAt && !newSvcIdleAt {
        // Service has been unidled, fill the unidled-at annotation with timing
        err := uac.setUnidleAtAnnotation(newSvc)
        if err != nil {
            utilruntime.HandleError(err)
        }
        return
    }

    if !oldSvcIdleAt && newSvcIdleAt {
        // Service has been idled, remove unidled-at annotation
        err := uac.removeUnidleAtAnnotation(newSvc)
        if err != nil {
            utilruntime.HandleError(err)
        }
        return
    }
}
```

**Set Unidled-At Annotation**:
```go
func (uac *unidledAtController) setUnidleAtAnnotation(svc *corev1.Service) error {
    nowStr := time.Now().Format(time.RFC3339)
    err := uac.kube.SetAnnotationsOnService(svc.Namespace, svc.Name, map[string]interface{}{
        UnidledAtAnnotation: nowStr,  // "k8s.ovn.org/unidled-at"
    })
    if err != nil {
        return fmt.Errorf("can't set service [%s/%s] unidle-at annotation to [%s]: %w", svc.Namespace, svc.Name, nowStr, err)
    }

    return nil
}
```

**Grace Period Check** (called by the services controller in ovnkube-controller):
```go
func IsOnGracePeriod(svc *corev1.Service) bool {
    ok, unidledAtStr := getUnidleAt(svc)
    if !ok {
        return false
    }

    unidledAtTime, err := time.Parse(time.RFC3339, unidledAtStr)
    if err != nil {
        klog.Warningf("Bad value [%s] for [%s] annotation on service [%s/%s]", unidledAtStr, UnidledAtAnnotation, svc.Namespace, svc.Name)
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
    eventRecorder record.EventRecorder
    // Map of load balancers to service namespace
    serviceVIPToName     map[ServiceVIPKey]types.NamespacedName
    serviceVIPToNameLock sync.Mutex
    sbClient             libovsdbclient.Client
}
```

**Threadiness**: one goroutine (`Run`) drains `eventQueue`. The libovsdb cache `AddFunc` and the
start-up goroutine that replays already-present rows both send on the unbuffered channel, so they
block until `Run` picks the event up.

**VIP Cache Locking**:
```go
// All cache operations are protected by mutex
func (uc *unidlingController) AddServiceVIPToName(vip string, protocol corev1.Protocol, namespace, name string) {
    uc.serviceVIPToNameLock.Lock()
    defer uc.serviceVIPToNameLock.Unlock()
    uc.serviceVIPToName[ServiceVIPKey{vip, protocol}] = types.NamespacedName{Namespace: namespace, Name: name}
}
```

**Unidled-At Controller**: No worker queue; the annotation patch is issued directly from the informer's update handler.

### Error Handling

**ControllerEvent Processing Errors**: every error returned by `handleLbEmptyBackendsEvent` is
logged by `Run` with `klog.Error` and the event is dropped:

- building or committing the SB delete transaction fails;
- the row has no `vip` key in `event_info`;
- the VIP/protocol pair is not in the cache (`can't find service for vip <protocol>:<vip>`). At
  this point the row has already been deleted from SBDB.

**Service Event Errors**: `onServiceDelete` unwraps `cache.DeletedFinalStateUnknown` tombstones and
reports unexpected objects with `utilruntime.HandleError`.

**Annotation Update Errors**: `onServiceUpdate` of the unidled-at controller reports failures with
`utilruntime.HandleError`. There is no requeue; the annotation is only attempted again if another
update flips the presence of `*/idled-at`.

**No Retry Mechanism**: the controller's own comment is "we only process events on unidling, there
is no reconciliation". A failed event is not re-queued. If the SB delete failed, the row stays in
the database and is picked up again only by the list done in `NewController` at the next start.
Further traffic to the VIP makes OVN raise a new event.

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
    // ...
    serviceVIPToName map[ServiceVIPKey]types.NamespacedName
    // Example content:
    //   {"10.96.0.1:80", TCP}:    {Namespace: "default", Name: "web"},
    //   {"10.96.0.1:443", TCP}:   {Namespace: "default", Name: "web"},
    //   {"10.96.0.2:53", UDP}:    {Namespace: "kube-system", Name: "kube-dns"},
    //   {"[fd00::1]:80", TCP}:    {Namespace: "default", Name: "web-ipv6"},
}
```

**Population**: `onServiceAdd` adds one entry per ClusterIP and service port
(`util.JoinHostPortInt32(ip, svcPort.Port)` keyed with `svcPort.Protocol`), for services that have
a ClusterIP set.

**Lookup**: `handleLbEmptyBackendsEvent` calls `GetServiceVIPToName(vip, protocol)` with the `vip`
and mapped `protocol` of the event; a miss returns the error `can't find service for vip <protocol>:<vip>`.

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

**Initial Population** (in `NewController`):
```go
var controllerEvents []sbdb.ControllerEvent
ctx, cancel := context.WithTimeout(context.Background(), config.Default.OVSDBTxnTimeout)
defer cancel()
err := sbClient.List(ctx, &controllerEvents)
if err != nil {
    return nil, err
}
go func() {
    for _, event := range controllerEvents {
        uc.eventQueue <- event
    }
}()
```

**Why Initial Population?**
- The handler is registered after the SB monitor is already set up (see the `FIXME` in `NewController`), so rows that already exist would not trigger `AddFunc`
- An event may therefore be queued twice; the second attempt fails to delete the row and only logs an error
- The listed rows are not filtered by `event_type`; `empty_lb_backends` is the only type the SB schema model allows

**Event Deletion**: the row is deleted as the first step of `handleLbEmptyBackendsEvent`, before
the service lookup.

**SB monitor**: `Controller_Event` is one of the SB tables the ovnkube-controller client monitors
(`go-controller/pkg/libovsdb/libovsdb.go`, commented "used by unidling controller").

**How Events Are Created**:
1. Services Controller sets OVN Load_Balancer option `event=true` for idled services
2. Traffic arrives at load balancer with no backends
3. OVN automatically creates `Controller_Event` row in SBDB
4. Unidling controller detects event via libovsdb cache event handler

### 3. NeedPods Event Generation

**Purpose**: Create Kubernetes Event with type `NeedPods` for the service, signaling external controllers to scale up the deployment.

**Event Structure** (illustrative):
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
source:
  component: ovnk-controlplane
```

The object reference carries only kind, namespace and name (no UID).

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

**Event Recorder**: the `record.EventRecorder` passed in by the default network controller. It is
built by `util.EventRecorder` with event source component `ovnk-controlplane`. Repeated identical
events from the same process are aggregated by client-go (the `count` field is incremented).

**Who Watches NeedPods Events?**
- **OpenShift Unidling Controller**: Watches `NeedPods` events and scales the idled workloads back up
- **Custom Controllers**: Any controller can watch `NeedPods` events

**Example Usage**:
```bash
# Watch NeedPods events
kubectl get events --field-selector reason=NeedPods --watch

# Check service events
kubectl describe service my-service
# Events:
#   Type    Reason     Age   From               Message
#   ----    ------     ----  ----               -------
#   Normal  NeedPods   5s    ovnk-controlplane  The service my-service needs pods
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
    # Any annotation key ending with /idled-at marks the service as idled.
    # The e2e test uses k8s.ovn.org/idled-at; OpenShift uses its own prefix.
    k8s.ovn.org/idled-at: "true"
    idling.alpha.openshift.io/idled-at: "2026-04-17T11:00:00Z"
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
- Only the `/idled-at` suffix is checked, so the prefix and the value are free
- OpenShift uses `idling.alpha.openshift.io/idled-at`; the upstream e2e test uses `k8s.ovn.org/idled-at`

**Integration with Services Controller** (`go-controller/pkg/ovn/controller/services/lb_config.go`):
```go
func lbOpts(service *corev1.Service) LBOpts {
    // ...
    lbOptions.Reject = true          // Default: reject connections to empty LB
    lbOptions.EmptyLBEvents = false  // Default: don't generate events

    if config.Kubernetes.OVNEmptyLbEvents {
        if unidling.HasIdleAt(service) {
            lbOptions.Reject = false
            lbOptions.EmptyLBEvents = true
        }

        if unidling.IsOnGracePeriod(service) {
            lbOptions.Reject = false
            // OVN does not support <no_backends> event=false reject=false
            lbOptions.EmptyLBEvents = true
        }
    }
    // ...
    return lbOptions
}
```

**OVN Load_Balancer Options** (written by `buildLB` in `loadbalancer.go`; the name follows
`Service_<namespace>/<name>_<protocol>_<scope>`):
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
        "reject":      "true",   // Reject connections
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

    # Unidled-at controller (cluster manager) sets this
    k8s.ovn.org/unidled-at: "2026-04-17T12:00:00Z"
```

**Grace Period Check**: `IsOnGracePeriod` (shown above) returns true while the current time is
before the `*/unidled-at` timestamp plus `GracePeriodDuration` (30 seconds). An unparsable value is
logged as a warning and treated as "not in grace period".

**Grace Period Behavior**:
```
Service unidled (idled-at removed)
  → unidled-at controller sets k8s.ovn.org/unidled-at to the current time
  → that service update makes the services controller re-sync the service;
    lbOpts sees IsOnGracePeriod() == true → LB options reject=false, event=true

Backends not Ready yet, traffic arrives
  → not rejected; OVN raises empty_lb_backends (because event=true)
  → unidling controller emits another NeedPods event

Backends become Ready
  → LB has backends, traffic is load balanced, no more events

More than 30 seconds after unidled-at
  → the next time the services controller syncs this service, lbOpts returns
    reject=true, event=false
```

`lbOpts` is only evaluated when the services controller syncs the service. Nothing schedules a
re-sync when the 30 seconds elapse, so the load balancer keeps `reject=false, event=true` until the
next sync of that service (for example an EndpointSlice or Service change).

**Why Grace Period?**
- Gives time for pods to start and become Ready after unidling
- Prevents connection rejections during pod startup (the e2e spec `Should connect to an unidled backend at the first attempt` covers this)

**OVN Limitation**: OVN does not support `reject=false` together with `event=false`
(https://bugzilla.redhat.com/show_bug.cgi?id=2177173), so `lbOpts` sets `EmptyLBEvents = true`
during the grace period even though the events are not needed.

### 6. Protocol Mapping

**Purpose**: Convert between OVN protocol strings and Kubernetes protocol enums.

**OVN to Kubernetes** (in `handleLbEmptyBackendsEvent`):
```go
proto := event.EventInfo["protocol"]
var protocol corev1.Protocol
if proto == "udp" {
    protocol = corev1.ProtocolUDP
} else if proto == "sctp" {
    protocol = corev1.ProtocolSCTP
} else {
    protocol = corev1.ProtocolTCP
}
```

Anything other than `udp` or `sctp`, including a missing key, is treated as TCP.

**Why Protocol Matters?**
- The same IP:port can be exposed over more than one protocol (for example DNS on `10.96.0.10:53` TCP and UDP), so the cache key is the pair (VIP, protocol)

---

## Configuration

### Feature Flag

**Enable OVN Empty LB Events**: the feature is controlled by one boolean option,
`config.Kubernetes.OVNEmptyLbEvents`.

```bash
# CLI flag (both ovnkube-controller and ovnkube-cluster-manager need it)
--ovn-empty-lb-events
```

```ini
# Config file
[kubernetes]
ovn-empty-lb-events=true
```

The upstream image entrypoint (`ovnkube.sh` under `dist/images/`) adds the flag when the
`OVN_EMPTY_LB_EVENTS` environment variable is `true`; `contrib/kind.sh` exposes it as
`-el | --ovn-empty-lb-events`.

**Default**: `false` (feature disabled)

**Impact When Disabled**:
- Neither the unidling controller nor the unidled-at controller is started
- All service load balancers get `reject=true`, `event=false`, regardless of `idled-at` annotations
- No `NeedPods` events generated

### Service Annotations

**Idling Annotation** (set by external controller):
```yaml
apiVersion: v1
kind: Service
metadata:
  name: my-service
  namespace: default
  annotations:
    # Any annotation key ending with /idled-at works
    idling.alpha.openshift.io/idled-at: "2026-04-17T11:00:00Z"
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
unidled-at set, pods starting
  - LB: reject=false, event=true
  - Connections are not rejected while there are no backends
  - Extra NeedPods events may be generated
Pods become Ready, endpoints created
  - LB has backends now, connections succeed
After 30 seconds
  - the next sync of the service sets LB: reject=true, event=false
```

---

## Testing

### Unit Tests

**File**: `go-controller/pkg/ovn/controller/unidling/unidle_test.go`

The file holds one Ginkgo suite, `Unidling Controller`, registered by `TestUnidlingContoller`
(the misspelling is in the code). It runs against the libovsdb test harness and has three specs:

- `should fail creation when the SB client is not connected`: `NewController` returns an error
  when the southbound client has no cache.
- `should respond to a controller event`: a `Controller_Event` row in the southbound database
  for an idled service produces a `NeedPods` Kubernetes event and the row is deleted.
- `should update unidled-at annotation when unidling`: the `k8s.ovn.org/unidled-at` annotation is
  written on the service with a timestamp no earlier than the start of the test.

The service VIP cache (`AddServiceVIPToName`, `GetServiceVIPToName`, `DeleteServiceVIPToName`) has
no dedicated unit test; it is exercised through the controller event spec.

### Integration Tests

There is no separate integration suite. The unit specs above run the controller against the
libovsdb test harness (a real in-memory OVSDB server for the southbound schema).

### E2E Tests

**File**: `test/e2e/unidling.go` (`Describe("Unidling", feature.Unidle, ...)`). The suite needs a
cluster deployed with `--ovn-empty-lb-events`. It simulates idling by annotating the service with
`k8s.ovn.org/idled-at` and removing its backend pods.

**Specs**:

- Top level: `Should generate a NeedPods event for traffic destined to idled services` (annotated
  service, backend created then deleted, traffic must not be refused and a `NeedPods` event must appear).
- Context `With annotated service`:
    - `Should generate a NeedPods event for traffic destined to idled services`
    - `Should not generate a NeedPods event when removing the annotation` (skipped: not supported by
      OVN, see https://bugzilla.redhat.com/show_bug.cgi?id=2177173)
    - `Should not generate a NeedPods event when has backend`
    - `Should generate a NeedPods event when backends were added and then removed`
    - `Should connect to an unidled backend at the first attempt` (grace period)
- Context `With non annotated service`:
    - `Should not generate a NeedPods event for traffic destined to idled services`
    - `Should generate a NeedPods event when adding the annotation`
    - `Should not generate a NeedPods event when has backend`
    - `Should not generate a NeedPods event when backends were added and then removed`

**Running Tests**:
```bash
# Unit tests (from go-controller/)
go test ./pkg/ovn/controller/unidling/...
```

For e2e, see `docs/developer-guide/local_testing_guide.md`.

---

## Metrics & Observability

### Prometheus Metrics

The unidling and unidled-at controllers do not register any Prometheus metrics of their own.

### Logging

**Log Levels**:
- **Info**: Controller start-up
- **V(5)**: NeedPods event generation
- **Error**: any failure while handling a controller event

**Key Log Messages**:
```go
// Start-up (default network controller, then NewController)
klog.Infof("Starting unidling controllers")
klog.Info("Registering OVN SB ControllerEvent handler")
klog.Info("Populating initial ControllerEvent events")
klog.Info("Setting up event handlers for services")

// Event processing
klog.V(5).Infof("Sending a NeedPods event for service %s in namespace %s.", serviceName.Name, serviceName.Namespace)

// Errors
klog.Error(err)  // ControllerEvent processing error
klog.Warningf("Bad value [%s] for [%s] annotation on service [%s/%s]", unidledAtStr, UnidledAtAnnotation, svc.Namespace, svc.Name)
```

**Example**:
```bash
# Unidling controller (zone)
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -i "needpods\|unidl\|can't find service for vip"

# Unidled-at controller (cluster manager)
kubectl logs -n ovn-kubernetes deployment/ovnkube-control-plane -c ovnkube-cluster-manager | grep -i "unidle-at"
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
Source:
  component: ovnk-controlplane
```

**Viewing Events**:
```bash
# All NeedPods events in namespace
kubectl get events -n default --field-selector reason=NeedPods

# Service-specific events
kubectl describe service my-service
```

### OVN Database Inspection

In the upstream interconnect deployment the zone databases run in the `nb-ovsdb` and `sb-ovsdb`
containers of the `ovnkube-node` pod. The `ovn-nbctl` / `ovn-sbctl` commands on this page are meant
to be run there, for example
`kubectl exec -n ovn-kubernetes ovnkube-node-xxxxx -c nb-ovsdb -- ovn-nbctl ...`.

**Check Load Balancer Options**:
```bash
# List load balancers with event option
ovn-nbctl find Load_Balancer options:event=true

# Show one service load balancer (name is Service_<namespace>/<name>_<protocol>_<scope>)
ovn-nbctl find Load_Balancer name="Service_default/my-service_TCP_cluster"
```

**Check ControllerEvents** (OVN SBDB):
```bash
# List all controller events
ovn-sbctl list Controller_Event

# Show empty_lb_backends events
ovn-sbctl find Controller_Event event_type=empty_lb_backends
```

Rows normally disappear immediately because the controller deletes them as it handles them.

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
# Check the flag on the zone controller and on cluster manager
kubectl get pod -n ovn-kubernetes ovnkube-node-xxxxx -o yaml | grep -A1 OVN_EMPTY_LB_EVENTS
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Starting unidling controllers"

# Check service annotation
kubectl get service my-service -o jsonpath='{.metadata.annotations}' | jq
# Expected: annotation ending with "/idled-at"

# Check load balancer options
ovn-nbctl find Load_Balancer name="Service_default/my-service_TCP_cluster"
# Expected: options: {"event": "true", "reject": "false"}

# Check for controller events in SBDB
ovn-sbctl list Controller_Event
# Rows that stay here are not being consumed

# Check unidling controller logs (the NeedPods line is logged at verbosity 5)
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -i "needpods\|can't find service for vip"
```

**Root Cause**:
- `--ovn-empty-lb-events` not set on ovnkube-controller (controller not started, load balancers keep `reject=true`)
- Service annotation key doesn't end with `/idled-at`
- Service still has endpoints (events are only raised for a VIP with no backends)
- VIP/protocol of the event not found in the service cache (error logged)

**Resolution**:
```bash
# Enable the feature: start ovnkube-controller and ovnkube-cluster-manager with
# --ovn-empty-lb-events (OVN_EMPTY_LB_EVENTS=true with the upstream images), then
# restart the pods

# Verify annotation format
kubectl annotate service my-service k8s.ovn.org/idled-at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Send traffic to the service to trigger an event
kubectl run -it --rm debug --image=nicolaka/netshoot -- curl http://my-service:80
```

**Prevention**:
- Set the flag in the initial deployment
- Verify load balancer options after annotating the service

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

# Check controller logs for the lookup error
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "can't find service for vip"

# Check service ClusterIP, port and protocol
kubectl get service my-service -o jsonpath='{.spec.clusterIP}:{.spec.ports[0].port}/{.spec.ports[0].protocol}'
# Should match the <protocol>:<vip> printed in the error
```

The `Controller_Event` row itself is already gone at this point: it is deleted before the lookup.

**Root Cause**:
- Service deleted (or its ClusterIP/ports changed) between ControllerEvent creation and processing
- The event's VIP is not a ClusterIP VIP. The cache only holds `ClusterIP:port` entries, so an event raised for another VIP of the service (for example a NodePort or external IP VIP) is not resolved

**Resolution**:
```bash
# Retry traffic to the ClusterIP to generate a new ControllerEvent
kubectl run -it --rm debug --image=nicolaka/netshoot -- curl http://my-service:80
```

**Prevention**:
- Services that exist before the controller starts are added to the cache when the Service informer handler is registered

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
ovn-nbctl find Load_Balancer name="Service_default/my-service_TCP_cluster"
# Expected during grace period: options: {"event": "true", "reject": "false"}

# Check cluster manager logs for annotation errors
kubectl logs -n ovn-kubernetes deployment/ovnkube-control-plane -c ovnkube-cluster-manager | grep -i "unidle-at"

# Check ovnkube-controller logs for a bad annotation value
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Bad value"
```

**Root Cause**:
- `unidled-at` annotation not set: `--ovn-empty-lb-events` missing on ovnkube-cluster-manager, or the annotation patch failed
- `unidled-at` annotation is not RFC3339 (parsing fails, warning logged)
- Grace period already expired (>30 seconds since unidling) and the service was synced again

**Resolution**:
```bash
# Manually set unidled-at annotation (the service update triggers a services controller sync)
kubectl annotate service my-service k8s.ovn.org/unidled-at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" --overwrite

# Verify load balancer options updated
ovn-nbctl find Load_Balancer name="Service_default/my-service_TCP_cluster" | grep options
```

**Prevention**:
- Pass `--ovn-empty-lb-events` to both ovnkube-controller and ovnkube-cluster-manager
- Verify annotation format matches RFC3339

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
ovn-nbctl find Load_Balancer name="Service_default/my-service_TCP_cluster"
# Expected: vips: {"10.96.0.1:80": "10.244.1.5:8080,10.244.2.3:8080"}

# Check for remaining ControllerEvents in SBDB
ovn-sbctl find Controller_Event event_type=empty_lb_backends
```

**Root Cause**:
- Grace period: the load balancer keeps `event=true` after unidling, so traffic arriving before the backends are programmed still raises events
- Several `Controller_Event` rows raised before the workload was scaled up (each handled row produces one `NeedPods` event)
- Traffic hitting the VIP in several zones: each zone's controller emits its own event

**Resolution**: none needed; once the load balancer has backends OVN stops raising events.

**Prevention**:
- Accept duplicate events as normal
- External controllers should be idempotent (handle duplicate NeedPods events)

---

## Performance

No benchmark or scale data for this controller exists in the repository. What the code shows:

- Events are handled serially by one goroutine reading an unbuffered channel.
- Each handled event costs one SB transaction (the row delete), one map lookup under a mutex and
  one Kubernetes event.
- The VIP cache holds one entry per (ClusterIP, port, protocol) of every ClusterIP service; lookups
  are map lookups.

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

Both the cache handler and the row delete use the `sbClient` passed to `NewController`, which is
the ovnkube-controller's connection to its own zone's southbound database. Events of other zones
are never seen.

**Why Zone-Local Events?**
- Service load balancers are programmed in every zone
- OVN raises the event in the zone where the traffic hit the empty load balancer
- The resulting `NeedPods` Kubernetes event is created in the service's namespace through the API server

### Multi-Zone Behavior

**Scenario**: Service idled, traffic arrives from different zones

```
Zone 1:
  Client pod sends traffic to service VIP
  → OVN LB in zone 1 has no backends
  → Zone 1 SBDB: Controller_Event created
  → Zone 1 unidling controller: NeedPods event emitted

Zone 2 (simultaneously):
  Client pod sends traffic to same service VIP
  → OVN LB in zone 2 has no backends
  → Zone 2 SBDB: Controller_Event created
  → Zone 2 unidling controller: NeedPods event emitted

Result:
  Each zone's ovnkube-controller emits its own NeedPods event for the service
```

Consumers of `NeedPods` should therefore be idempotent.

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
- **Returns**: Error if processing fails (logged by `Run`, not retried)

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

**NeedPods Event** (illustrative):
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
source:
  component: ovnk-controlplane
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
        "load_balancer": "<Load_Balancer UUID>"
    }
    seq_num:     42
    chassis:     [] or [<chassis-uuid>]
}
```

---

## References

### Related Controllers

- **Services Controller**: Configures OVN Load_Balancer with `event=true`, `reject=false` for idled services
- **Default Network Controller**: Starts the unidling controller when `--ovn-empty-lb-events` is set
- **Cluster Manager**: Hosts the unidled-at annotation controller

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

<!-- code-validated: d1130b92a 2026-12-01 -->
