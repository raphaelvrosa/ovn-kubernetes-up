# EndpointSlice Synchronization

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document how EndpointSlice changes update Load_Balancer VIPs

---

## Overview

EndpointSlice synchronization is the continuous process of updating OVN Load_Balancer VIPs (Virtual IPs) as backend pods are added, removed, or change readiness state. This ensures service traffic always routes to healthy, ready backends.

**Key Concepts**:
- **EndpointSlice**: Kubernetes object representing service backends (scalable replacement for Endpoints)
- **Ready Condition**: Endpoint is ready to receive traffic
- **VIP Update**: Modifying Load_Balancer VIPs map to add/remove backends
- **Zero-Downtime**: Updates happen without disrupting existing connections

---

## EndpointSlice Events

### Event Types

| Event | Trigger | Action |
|-------|---------|--------|
| **EndpointSlice Created** | New service with pods | Create Load_Balancer with initial backends |
| **Endpoint Added** | New pod matching selector | Add backend to VIPs map |
| **Endpoint Removed** | Pod deleted | Remove backend from VIPs map |
| **Endpoint Ready→NotReady** | Pod fails readiness probe | Remove backend from VIPs map |
| **Endpoint NotReady→Ready** | Pod passes readiness probe | Add backend to VIPs map |
| **EndpointSlice Deleted** | Service deleted | Delete Load_Balancer |

---

## Synchronization Workflow

### Scenario 1: New Pod Added (Endpoint Added)

**Initial State**:

```bash
# Service with 2 backends
kubectl get svc nginx-service
NAME            TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
nginx-service   ClusterIP   10.96.0.100    <none>        80/TCP    5m

# Current EndpointSlice
kubectl get endpointslice nginx-service-abc123 -o yaml
endpoints:
- addresses: ["10.128.0.10"]
  conditions: {ready: true}
- addresses: ["10.128.0.11"]
  conditions: {ready: true}
```

**NBDB Load_Balancer Before**:

```bash
(northd)$ ovn-nbctl list load_balancer | grep -A5 nginx-service
vips: {"10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080"}
```

**Step 1**: User scales Deployment (3 replicas)

```bash
kubectl scale deployment nginx --replicas=3

# New pod created
kubectl get pods -l app=nginx
NAME          READY   STATUS    RESTARTS   AGE   IP
nginx-pod-1   1/1     Running   0          5m    10.128.0.10
nginx-pod-2   1/1     Running   0          5m    10.128.0.11
nginx-pod-3   1/1     Running   0          5s    10.128.0.12  # New pod
```

**Step 2**: Endpoint controller updates EndpointSlice

```bash
# EndpointSlice updated with new endpoint
kubectl get endpointslice nginx-service-abc123 -o yaml
endpoints:
- addresses: ["10.128.0.10"]
  conditions: {ready: true}
- addresses: ["10.128.0.11"]
  conditions: {ready: true}
- addresses: ["10.128.0.12"]  # New endpoint
  conditions: {ready: true}
```

**Step 3**: Services controller receives EndpointSlice update event

```go
// go-controller/pkg/ovn/controller/services/services_controller.go
func (c *Controller) onEndpointSliceUpdate(prevObj, obj interface{}) {
    prevEndpointSlice := prevObj.(*discovery.EndpointSlice)
    endpointSlice := obj.(*discovery.EndpointSlice)

    // don't process resync or objects that are marked for deletion
    if prevEndpointSlice.ResourceVersion == endpointSlice.ResourceVersion ||
        !endpointSlice.GetDeletionTimestamp().IsZero() {
        return
    }
    c.enqueueServiceForEndpointSlice(endpointSlice)
}
```

The handler only enqueues the owning service's key. A worker then runs `syncService` → `syncServiceForNetwork`, which rebuilds the service's load balancers from scratch from the Service and all of its EndpointSlices.

**Step 4**: Controller rebuilds VIP map

`syncServiceForNetwork` calls `buildServiceLBConfigs`, which collects the endpoints per service port with `util.GetEndpointsForService` and then `buildClusterLBs` / `buildPerNodeLBs` / `buildTemplateLBs` turn them into LB rules (VIP → targets). Which endpoints are eligible is decided here:

```go
// go-controller/pkg/util/kube.go
func getSelectedEligibleEndpoints(endpoints []discovery.Endpoint, service *corev1.Service, condFn func(ep discovery.Endpoint) bool) []discovery.Endpoint {
    var readySelectedEndpoints []discovery.Endpoint
    var servingTerminatingSelectedEndpoints []discovery.Endpoint
    var eligibleEndpoints []discovery.Endpoint

    includeAllEndpoints := service != nil && service.Spec.PublishNotReadyAddresses

    for _, endpoint := range endpoints {
        // Apply precondition on endpoints, if provided
        if condFn == nil || condFn(endpoint) {
            // Assign to the ready or the serving&terminating slice for a later decision
            if includeAllEndpoints || IsEndpointReady(endpoint) {
                readySelectedEndpoints = append(readySelectedEndpoints, endpoint)
            } else if IsEndpointServing(endpoint) && IsEndpointTerminating(endpoint) {
                servingTerminatingSelectedEndpoints = append(servingTerminatingSelectedEndpoints, endpoint)
            }
        }
    }
    // Select eligible endpoints based on readiness
    eligibleEndpoints = readySelectedEndpoints
    // Fallback to serving terminating endpoints (ready=false, serving=true, terminating=true) only if none are ready
    if len(readySelectedEndpoints) == 0 {
        eligibleEndpoints = servingTerminatingSelectedEndpoints
    }

    return eligibleEndpoints
}
```

Result for the example: `"10.96.0.100:80" = "10.128.0.10:8080,10.128.0.11:8080,10.128.0.12:8080"`.

**Step 5**: Controller updates Load_Balancer in NBDB

If the newly built LBs differ from the cached ones (`LoadBalancersEqualNoUUID`), the controller applies them with `EnsureLBs` (`go-controller/pkg/ovn/controller/services/loadbalancer.go`):

```go
// in syncServiceForNetwork
if err := EnsureLBs(c.nbClient, service, existingLBs, lbs, state.netInfo); err != nil {
    return fmt.Errorf("failed to ensure service %s load balancers for network=%s: %w", key, state.netInfo.GetNetworkName(), err)
}
```

`EnsureLBs` updates the Load_Balancer rows (`CreateOrUpdateLoadBalancersOps`) together with any switch/router/group attachment changes in one transaction.

**NBDB Load_Balancer After**:

```bash
(northd)$ ovn-nbctl list load_balancer | grep -A5 nginx-service
vips: {"10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.0.12:8080"}
#                                                          ^^^^^^^^^^^^^^^^ New backend added
```

**Step 6**: ovn-northd updates SBDB logical flows

```bash
# Updated logical flow with 3 backends
(northd)$ ovn-sbctl lflow-list node1 | grep "10.96.0.100:80"
table=11(ls_in_lb), priority=110, match=(ct.new && ip4.dst == 10.96.0.100 && tcp.dst == 80),
    action=(ct_lb(backends=10.128.0.10:8080,10.128.0.11:8080,10.128.0.12:8080);)
#                                                            ^^^^^^^^^^^^^^^^ New backend
```

**Step 7**: ovn-controller updates OVS flows

ovn-controller detects SBDB change and updates OpenFlow rules to include new backend in load balancing.

**Timeline**: ~200ms from pod ready to Load_Balancer update

---

### Scenario 2: Pod Deleted (Endpoint Removed)

**Step 1**: User deletes pod or scales down

```bash
kubectl delete pod nginx-pod-3

# Or scale down
kubectl scale deployment nginx --replicas=2
```

**Step 2**: Endpoint controller updates EndpointSlice

```bash
# EndpointSlice updated - endpoint removed
kubectl get endpointslice nginx-service-abc123 -o yaml
endpoints:
- addresses: ["10.128.0.10"]
  conditions: {ready: true}
- addresses: ["10.128.0.11"]
  conditions: {ready: true}
# nginx-pod-3 (10.128.0.12) removed
```

**Step 3**: Services controller removes backend from VIPs

```go
// Rebuild VIP map without deleted endpoint
backends := []string{"10.128.0.10:8080", "10.128.0.11:8080"}
// 10.128.0.12:8080 not included (endpoint removed)

vips["10.96.0.100:80"] = "10.128.0.10:8080,10.128.0.11:8080"
```

**Step 4**: Load_Balancer updated in NBDB

```bash
(northd)$ ovn-nbctl list load_balancer | grep -A5 nginx-service
vips: {"10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080"}
# 10.128.0.12:8080 removed
```

**Connection Handling**:
- **Existing connections** to 10.128.0.12:8080 are gracefully terminated
- **New connections** only go to remaining backends (.10 and .11)

---

### Scenario 3: Pod Fails Readiness Probe (Ready→NotReady)

**Step 1**: Pod fails readiness probe

```bash
# Pod fails readiness check
kubectl get pods
NAME          READY   STATUS    RESTARTS   AGE
nginx-pod-1   1/1     Running   0          10m
nginx-pod-2   0/1     Running   0          10m  # Not ready
nginx-pod-3   1/1     Running   0          5m
```

**Step 2**: Endpoint controller marks endpoint as not ready

```bash
# EndpointSlice updated with ready: false
kubectl get endpointslice nginx-service-abc123 -o yaml
endpoints:
- addresses: ["10.128.0.10"]
  conditions: {ready: true}
- addresses: ["10.128.0.11"]
  conditions: {ready: false}  # Changed to false
- addresses: ["10.128.0.12"]
  conditions: {ready: true}
```

**Step 3**: Services controller excludes not-ready endpoint

The endpoint with `ready: false` is no longer eligible (`getSelectedEligibleEndpoints` in `go-controller/pkg/util/kube.go`, shown in Scenario 1), so the rebuilt VIP map only contains .10 and .12:

```
"10.96.0.100:80" = "10.128.0.10:8080,10.128.0.12:8080"
```

Two exceptions apply: if the Service sets `publishNotReadyAddresses`, all endpoints are kept regardless of readiness; and if *no* endpoint is ready, endpoints that are serving and terminating are used as a fallback.

**NBDB Load_Balancer After**:

```bash
(northd)$ ovn-nbctl list load_balancer | grep -A5 nginx-service
vips: {"10.96.0.100:80"="10.128.0.10:8080,10.128.0.12:8080"}
# 10.128.0.11:8080 removed due to readiness failure
```

**Step 4**: Pod recovers (NotReady→Ready)

When pod passes readiness probe again, endpoint condition becomes `ready: true` and backend is re-added to VIPs.

```bash
# Pod recovers
kubectl get pods
NAME          READY   STATUS    RESTARTS   AGE
nginx-pod-1   1/1     Running   0          12m
nginx-pod-2   1/1     Running   0          12m  # Now ready
nginx-pod-3   1/1     Running   0          7m

# VIP map includes all 3 backends again
vips["10.96.0.100:80"] = "10.128.0.10:8080,10.128.0.11:8080,10.128.0.12:8080"
```

---

### Scenario 4: Service Selector Changed

**Step 1**: User updates service selector

```bash
kubectl edit svc nginx-service

# Change selector from app=nginx to app=nginx,version=v2
spec:
  selector:
    app: nginx
    version: v2  # New label requirement
```

**Step 2**: Endpoint controller creates new EndpointSlice

Only pods with both `app=nginx` AND `version=v2` labels are included.

```bash
# New EndpointSlice with filtered endpoints
kubectl get endpointslice
NAME                      ADDRESSTYPE   ENDPOINTS                         AGE
nginx-service-def456      IPv4          10.128.0.15,10.128.0.16           5s
```

**Step 3**: Services controller updates VIPs to new endpoints

```bash
# Old VIPs
vips: {"10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,10.128.0.12:8080"}

# New VIPs (only v2 pods)
vips: {"10.96.0.100:80"="10.128.0.15:8080,10.128.0.16:8080"}
```

---

## Synchronization Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant K8s API Server
    participant Endpoint Controller
    participant EndpointSlice
    participant Services Controller
    participant NBDB
    participant ovn-northd
    participant SBDB

    User->>K8s API Server: Scale deployment (3 replicas)
    K8s API Server->>K8s API Server: Create new pod (10.128.0.12)
    K8s API Server->>K8s API Server: Pod passes readiness probe

    Endpoint Controller->>K8s API Server: Watch pod ready event
    Endpoint Controller->>EndpointSlice: Add endpoint (10.128.0.12, ready: true)

    EndpointSlice->>Services Controller: EndpointSlice update event
    Services Controller->>Services Controller: Rebuild VIP map
    Services Controller->>Services Controller: Add 10.128.0.12:8080 to backends

    Services Controller->>NBDB: Update Load_Balancer VIPs
    NBDB-->>Services Controller: VIPs updated

    ovn-northd->>NBDB: Read updated Load_Balancer
    ovn-northd->>SBDB: Update logical flows (3 backends)

    Note over SBDB: New connections now load balanced across 3 backends
```

---

## Multiple EndpointSlices

For services with many backends (>100 endpoints), Kubernetes creates multiple EndpointSlice objects.

**Example**:

```bash
kubectl get endpointslice -l kubernetes.io/service-name=nginx-service
NAME                      ADDRESSTYPE   ENDPOINTS
nginx-service-abc123      IPv4          10.128.0.10,10.128.0.11,... (100 endpoints)
nginx-service-def456      IPv4          10.128.0.110,10.128.0.111,... (100 endpoints)
nginx-service-ghi789      IPv4          10.128.0.210,10.128.0.211,... (50 endpoints)
```

**Services Controller Behavior**:

Every sync lists all EndpointSlices of the service and passes them together to the LB builders, so the slices are merged into one backend list per service port:

```go
// in syncServiceForNetwork (go-controller/pkg/ovn/controller/services/services_controller.go)
endpointSlices, err := util.GetServiceEndpointSlices(namespace, service.Name, state.netInfo.GetNetworkName(), c.endpointSliceLister)
if err != nil {
    return fmt.Errorf("service %s/%s for network=%s, %w", service.Namespace, service.Name, state.netInfo.GetNetworkName(), err)
}
// ...
perNodeConfigs, templateConfigs, clusterConfigs := buildServiceLBConfigs(service, endpointSlices, nodeInfos, state.useLBGroups, state.useTemplates, state.netInfo)
```

`util.GetEndpointsForService` (called by `buildServiceLBConfigs`) walks all slices, applies the eligibility rules and de-duplicates addresses per port. All 250 backends end up in a single VIP entry.

**NBDB Load_Balancer with Many Backends**:

```bash
(northd)$ ovn-nbctl list load_balancer | grep -A5 nginx-service
vips: {
  "10.96.0.100:80"="10.128.0.10:8080,10.128.0.11:8080,...,10.128.0.250:8080"
}
# All 250 backends in single comma-separated string
```

---

## Update Strategies

### Rolling Update

During rolling updates, old and new pod versions coexist.

**Step 1**: Deployment starts rolling update

```bash
kubectl set image deployment/nginx nginx=nginx:v2

# Pods in mixed state
kubectl get pods -l app=nginx
NAME                     READY   STATUS    RESTARTS   AGE
nginx-7d8c9-abcd (v1)    1/1     Running   0          10m
nginx-7d8c9-efgh (v1)    1/1     Running   0          10m
nginx-8f4b2-ijkl (v2)    1/1     Running   0          30s  # New version
```

**Step 2**: EndpointSlice includes both versions

```bash
# Endpoints include both v1 and v2 pods
kubectl get endpointslice nginx-service-abc123 -o yaml
endpoints:
- addresses: ["10.128.0.10"]  # v1 pod
  conditions: {ready: true}
- addresses: ["10.128.0.11"]  # v1 pod
  conditions: {ready: true}
- addresses: ["10.128.0.12"]  # v2 pod
  conditions: {ready: true}
```

**VIP Map During Rollout**:

```
Time T+0s:  "10.96.0.100:80" = "v1-pod1:8080,v1-pod2:8080,v1-pod3:8080"
Time T+30s: "10.96.0.100:80" = "v1-pod1:8080,v1-pod2:8080,v2-pod1:8080"
Time T+60s: "10.96.0.100:80" = "v1-pod1:8080,v2-pod1:8080,v2-pod2:8080"
Time T+90s: "10.96.0.100:80" = "v2-pod1:8080,v2-pod2:8080,v2-pod3:8080"
```

**Zero-Downtime**: Service remains available throughout rollout as at least one backend is always ready.

---

## Performance & Scaling

### Synchronization Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **EndpointSlice update latency** | ~50ms | From pod ready to EndpointSlice update |
| **VIP rebuild latency** | ~50ms | Services controller processes update |
| **NBDB update latency** | ~50ms | Load_Balancer VIPs updated |
| **SBDB propagation** | ~50ms | ovn-northd generates new flows |
| **Total sync time** | ~200ms | End-to-end from pod ready to load balancing |

### Scalability Limits

| Limit | Value | Notes |
|-------|-------|-------|
| **Max endpoints per EndpointSlice** | 100 | Kubernetes default |
| **Max EndpointSlices per service** | No limit | Scales to thousands |
| **Max backends per Load_Balancer** | ~1000 | Practical limit (VIP string length) |
| **VIP update frequency** | ~10/sec | Rate limiting in controller |

---

## Verification Commands

### Check EndpointSlice Updates

```bash
# Watch EndpointSlice changes
kubectl get endpointslice -l kubernetes.io/service-name=nginx-service -w

# Get current endpoints
kubectl get endpointslice nginx-service-abc123 -o jsonpath='{.endpoints[*].addresses}'

# Check ready conditions
kubectl get endpointslice nginx-service-abc123 -o jsonpath='{.endpoints[*].conditions.ready}'
```

### Check Load_Balancer VIPs

```bash
# Show current VIPs
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c northd -- \
  ovn-nbctl list load_balancer | grep -A10 nginx-service

# Count backends
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c northd -- \
  ovn-nbctl --bare --columns=vips list load_balancer | grep "10.96.0.100:80"
```

### Monitor Synchronization

```bash
# Services controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "EndpointSlice"

# Look for VIP update logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | grep "VIP.*updated"
```

---

## Common Issues

### Issue 1: Endpoint Not Added to VIP

**Symptom**: Pod is ready but not receiving traffic

**Cause**: EndpointSlice not updated or pod not matching selector

**Debug**:
```bash
# Check pod labels match service selector
kubectl get svc nginx-service -o yaml | grep selector -A5
kubectl get pod <pod-name> --show-labels

# Check EndpointSlice
kubectl get endpointslice -l kubernetes.io/service-name=nginx-service -o yaml
```

**Fix**: Verify labels or check endpoint controller logs.

### Issue 2: Stale Endpoint in VIP

**Symptom**: Traffic sent to deleted pod

**Cause**: EndpointSlice not updated or Services controller missed event

**Debug**:
```bash
# Check if pod exists
kubectl get pod <pod-name>

# Check EndpointSlice
kubectl get endpointslice -o yaml | grep <pod-ip>

# Check Load_Balancer VIPs
ovn-nbctl list load_balancer | grep <pod-ip>
```

**Fix**: Restart Services controller or manually update EndpointSlice.

### Issue 3: VIP Update Delay

**Symptom**: New pod ready but not receiving traffic for several seconds

**Cause**: Normal propagation delay (~200ms) or controller lag

**Debug**:
```bash
# Check Services controller event processing
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller | tail -100

# Check NBDB update timestamp
ovn-nbctl list load_balancer | grep -A20 nginx-service
```

**Fix**: Usually self-heals. If persistent, check controller CPU/memory.

---

## Best Practices

### 1. Use Readiness Probes

```yaml
# ✅ Good: Readiness probe ensures only healthy pods get traffic
spec:
  containers:
  - name: nginx
    readinessProbe:
      httpGet:
        path: /healthz
        port: 8080
      initialDelaySeconds: 5
      periodSeconds: 10
```

### 2. Configure Appropriate Update Strategy

```yaml
# ✅ Good: Rolling update with MaxUnavailable ensures availability
spec:
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxUnavailable: 1
      maxSurge: 1
```

### 3. Monitor Endpoint Count

```bash
# ✅ Good: Alert if endpoint count drops unexpectedly
kubectl get endpointslice -l kubernetes.io/service-name=nginx-service -o json | \
  jq '[.items[].endpoints[] | select(.conditions.ready == true)] | length'
```

---

## See Also

- [Service Creation Workflow](service-creation.md) - Load_Balancer creation
- [ClusterIP Traffic Flow](clusterip-flow.md) - Packet flow through Load_Balancer
- [NodePort Traffic Flow](nodeport-flow.md) - External access patterns
- [Services Controller](../../controllers/ovn-controller/services-controller.md) - Controller implementation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial EndpointSlice sync documentation (Phase 4, Week 18) |

<!-- code-validated: d1130b92a 2026-12-01 -->
