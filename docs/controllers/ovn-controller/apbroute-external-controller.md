# Admin Policy Based External Route Controller

> **Status**: Active
> **Last Updated**: 2026-06-30
> **Author**: Phase 2R Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Manages policy-based routing for pods via the AdminPolicyBasedExternalRoute CRD. Allows administrators to define static and dynamic gateway hops for egress traffic from selected namespaces. The controller watches policies, namespaces, and pods, then configures OVN logical router static routes and policies to redirect pod traffic through specified external gateways. Supports both static gateway IPs and dynamic gateway pods (with optional Multus network attachments), BFD-enabled routes for failure detection, and coexistence with legacy annotation-based routing.

**Deployment**:
- **Component**: `ovnkube-controller` (NBDB management) + `ovnkube-node` (conntrack management)
- **Pod**: `ovnkube-control-plane-*` (controller) + `ovnkube-node-*` (node)
- **Replicas**: 3 for HA (controller), 1 per node (DaemonSet)
- **Scope**: Cluster-wide policy management
- **Node placement**: Control plane (controller) + all nodes (conntrack cleanup)

**Source Files**:
- Primary: [`go-controller/pkg/ovn/controller/apbroute/external_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/external_controller.go)
- Policy Logic: [`go-controller/pkg/ovn/controller/apbroute/external_controller_policy.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/external_controller_policy.go)
- Namespace Logic: [`go-controller/pkg/ovn/controller/apbroute/external_controller_namespace.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/external_controller_namespace.go)
- Pod Logic: [`go-controller/pkg/ovn/controller/apbroute/external_controller_pod.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/external_controller_pod.go)
- Master: [`go-controller/pkg/ovn/controller/apbroute/master_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/master_controller.go)
- Node: [`go-controller/pkg/ovn/controller/apbroute/node_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/node_controller.go)

**Key Concepts**:
- **AdminPolicyBasedExternalRoute (APBR)**: CRD defining policy-based routing rules
- **Static Hops**: Fixed gateway IPs for egress traffic
- **Dynamic Hops**: Gateway pods selected by namespace/pod selectors
- **BFD (Bidirectional Forwarding Detection)**: Fast failure detection for gateway health
- **Policy-Based Routing**: Route selection based on source namespace/pod
- **Multus Integration**: Gateway pods can have IPs on secondary networks

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph APBRouteController["APBRoute External Controller"]
        direction TB
        PolicyQueue[Policy Queue]
        NamespaceQueue[Namespace Queue]
        PodQueue[Pod Queue]
        
        PolicyReconciler[Policy Reconciler]
        NamespaceReconciler[Namespace Reconciler]
        PodReconciler[Pod Reconciler]
        
        PolicyCache[Policy Cache<br/>routePolicySyncCache<br/>policyReferencedObjects]
        GatewayInfoCache[Gateway Info Cache<br/>ExternalGatewayRouteInfoCache]
        
        PolicyInformer[APBR Informer]
        NamespaceInformer[Namespace Informer]
        PodInformer[Pod Informer]
        
        PolicyInformer --> PolicyQueue
        NamespaceInformer --> NamespaceQueue
        PodInformer --> PodQueue
        
        PolicyQueue --> PolicyReconciler
        NamespaceQueue --> NamespaceReconciler
        PodQueue --> PodReconciler
        
        PolicyReconciler <--> PolicyCache
        PolicyReconciler <--> GatewayInfoCache
        
        NamespaceReconciler --> PolicyQueue
        PodReconciler --> PolicyQueue
    end
    
    subgraph OVNNBDB["OVN North Bound DB"]
        LogicalRouterStaticRoute[Logical Router Static Route]
        BFD[BFD]
        LogicalRouterPolicy[Logical Router Policy]
        AddressSet[Address Set]
        NAT[NAT]
    end
    
    K8sAPI[Kubernetes API] --> PolicyInformer
    K8sAPI --> NamespaceInformer
    K8sAPI --> PodInformer
    
    PolicyReconciler --> LogicalRouterStaticRoute
    PolicyReconciler --> BFD
    PolicyReconciler --> LogicalRouterPolicy
    PolicyReconciler --> AddressSet
    PolicyReconciler --> NAT
    
    style APBRouteController fill:#E1F5FF,stroke:#4A90E2,stroke-width:3px
    style PolicyReconciler fill:#FFF4E1,stroke:#F39C12
    style OVNNBDB fill:#E8F8F5,stroke:#16A085
```

*Link to detailed C4 diagram: [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)*

---

## Watches

Resources monitored by this controller:

### AdminPolicyBasedExternalRoute (Primary)
- **Type**: `AdminPolicyBasedExternalRoute` (OVN-K CRD)
- **Purpose**: Define policy-based routing rules
- **Events**: Add, Update, Delete
- **Filter**: Updates by Generation field and deletion timestamp
- **Trigger**: Policy reconciliation

**Update Filter**:
```go
func onPolicyUpdate(oldObj, newObj interface{}) {
    oldPolicy := oldObj.(*apbroutetypes.AdminPolicyBasedExternalRoute)
    newPolicy := newObj.(*apbroutetypes.AdminPolicyBasedExternalRoute)
    
    // Only reconcile if generation changed or being deleted
    if oldPolicy.Generation != newPolicy.Generation ||
       !reflect.DeepEqual(oldPolicy.DeletionTimestamp, newPolicy.DeletionTimestamp) {
        c.policyQueue.Add(key)
    }
}
```

---

### Namespace
- **Type**: `corev1.Namespace`
- **Purpose**: Track namespace label changes for target and gateway namespace selectors
- **Events**: Add, Update, Delete
- **Filter**: Updates by ResourceVersion and deletion timestamp
- **Trigger**: Identifies affected policies, enqueues them

**Update Filter**:
```go
func onNamespaceUpdate(oldObj, newObj interface{}) {
    oldNS := oldObj.(*corev1.Namespace)
    newNS := newObj.(*corev1.Namespace)
    
    // Only reconcile if labels changed or being deleted
    if !reflect.DeepEqual(oldNS.Labels, newNS.Labels) ||
       oldNS.ResourceVersion != newNS.ResourceVersion ||
       !reflect.DeepEqual(oldNS.DeletionTimestamp, newNS.DeletionTimestamp) {
        c.namespaceQueue.Add(key)
    }
}
```

---

### Pod
- **Type**: `corev1.Pod`
- **Purpose**: Track pod changes for dynamic gateway selection and target pods
- **Events**: Add, Update, Delete
- **Filter**: Complex filter for relevant pod changes only
- **Trigger**: Identifies affected policies, enqueues them

**Update Filter** (Complex):
```go
func onPodUpdate(oldObj, newObj interface{}) {
    oldPod := oldObj.(*corev1.Pod)
    newPod := newObj.(*corev1.Pod)
    
    // Filter pods without IPs and without Multus annotations
    if len(newPod.Status.PodIPs) == 0 && 
       newPod.Annotations["k8s.v1.cni.cncf.io/network-status"] == "" {
        return
    }
    
    // Reconcile if:
    // - Labels changed (affects selector matching)
    // - PodIPs changed (gateway IP changed)
    // - Network status annotation changed (Multus IP changed)
    // - Ready condition changed (gateway availability)
    // - Deletion timestamp changed (gateway being deleted)
    
    labelsChanged := !reflect.DeepEqual(oldPod.Labels, newPod.Labels)
    ipsChanged := !reflect.DeepEqual(oldPod.Status.PodIPs, newPod.Status.PodIPs)
    networkStatusChanged := oldPod.Annotations["k8s.v1.cni.cncf.io/network-status"] !=
                           newPod.Annotations["k8s.v1.cni.cncf.io/network-status"]
    readyChanged := isPodReady(oldPod) != isPodReady(newPod)
    deletionChanged := !reflect.DeepEqual(oldPod.DeletionTimestamp, newPod.DeletionTimestamp)
    
    if labelsChanged || ipsChanged || networkStatusChanged || readyChanged || deletionChanged {
        c.podQueue.Add(key)
    }
}
```

---

## Creates/Manages

Resources created and managed by this controller:

### OVN NBDB Resources

#### LogicalRouterStaticRoute
- **Purpose**: Static routes for pod egress to external gateways
- **Configuration**:
  - Policy: `src-ip` (source IP based routing)
  - IP Prefix: Pod IP with full mask (/32 for IPv4, /128 for IPv6)
  - Nexthop: Gateway IP
  - Output Port: External switch port
  - Options: `ecmp_symmetric_reply=true`
- **Per-Pod**: One route per pod per gateway
- **BFD**: Optionally associated with BFD entry for health monitoring

**Example**:
```
ip_prefix: 10.244.1.5/32
nexthop: 192.168.1.1
policy: src-ip
output_port: rtoe-GR_node1
options: {ecmp_symmetric_reply: true}
bfd: <uuid>
```

---

#### BFD (Bidirectional Forwarding Detection)
- **Purpose**: Gateway health monitoring for fast failure detection
- **Creation**: When StaticHop or DynamicHop has `BFDEnabled: true`
- **Association**: Linked to LogicalRouterStaticRoute
- **Deletion**: Cleaned up when no routes reference it

**Configuration**:
```
dst_ip: 192.168.1.1
logical_port: rtoe-GR_node1
min_tx: 1000
min_rx: 1000
detect_mult: 3
```

---

#### LogicalRouterPolicy (Hybrid Route Mode)
- **Purpose**: Reroute pod traffic to gateway router in local gateway mode
- **Priority**: 501 (between default and network policy)
- **Usage**: Hybrid overlay or specific gateway configurations
- **Address Sets**: References address sets containing pod IPs

**Example**:
```
priority: 501
match: ip4.src == $apbr_pod_ips && ip4.dst != 10.244.0.0/16
action: reroute
nexthops: 100.64.0.1
```

---

#### AddressSet
- **Purpose**: Track pod IPs for hybrid route policies
- **Scope**: Per-node address sets
- **Contents**: Pod IPs requiring hybrid routing
- **Cleanup**: Removed when no policies reference it

**Example**:
```
name: apbr_hybrid_node1
addresses: [10.244.1.5, 10.244.1.6, 10.244.1.7]
```

---

#### NAT (SNAT Rule Deletion)
- **Purpose**: Delete per-pod SNAT rules when multiple gateways configured
- **Condition**: `DisableSNATMultipleGWs` feature enabled
- **Reason**: Prevent conflicts with egress IP controller
- **Operation**: Deletion only (does NOT create NAT rules)

---

### Internal State

#### Policy Sync Cache (`routePolicySyncCache`)
- **Structure**: Per-policy, per-pod applied status
- **Purpose**: Track which gateway routes are installed for each pod
- **Fields**:
  - Gateway IPs applied
  - Failed gateway IPs
  - Retry count
- **Usage**: Idempotent reconciliation, retry logic

#### Policy Referenced Objects (`policyReferencedObjects`)
- **Structure**: Per-policy set of referenced namespaces
- **Purpose**: Track past selections for change detection
- **Usage**: Identify affected policies when namespace labels change

---

## Reconciliation Logic

### Three-Queue Architecture

The controller implements **3 independent reconciliation queues**:

---

### Queue 1: Policy Queue (Primary)

**Trigger**: AdminPolicyBasedExternalRoute add/update/delete

**Reconciliation Steps**:

#### 1. Build Policy Configuration
```
Extract policy spec:
  → from.namespaceSelector: Select target namespaces
  → nextHops.staticHops: Static gateway IPs
  → nextHops.dynamicHops: Dynamic gateway pod selectors
  
For Static Hops:
  → Extract IP addresses
  → Extract BFD configuration
  → Build gateway info list
  
For Dynamic Hops:
  → Query namespace selector → find gateway namespaces
  → Query pod selector within those namespaces → find gateway pods
  → Extract pod IPs (default or Multus network)
  → Filter: Only Ready pods, not terminating
  → Build gateway info list
  
Multus Network Handling:
  → If dynamicHop.networkAttachment specified:
    → Parse pod network-status annotation
    → Extract IP from specified network attachment
  → Else:
    → Use default pod IP (Status.PodIPs)
```

---

#### 2. Select Target Namespaces
```
Apply namespace selector from policy:
  → Query namespaceInformer with selector
  → Get list of matching namespaces
  
Enforce Single-Policy-Per-Namespace:
  → For each target namespace:
    → Check if another policy already affects it
    → If YES: Skip namespace, record event (policy conflict)
    → If NO: Proceed
  
Result: Set of target namespaces for this policy
```

---

#### 3. Compare Existing vs Desired State
```
For each target namespace:
  → List all pods in namespace
  → Filter: Skip host-networked, completed, unscheduled, pods without IPs
  
  For each pod:
    → Query routePolicySyncCache: What gateways are applied?
    → Compare with desired gateways from policy
    
    Stale Gateways (in cache but not in policy):
      → Delete static routes for these gateways
      → Remove from cache
    
    New Gateways (in policy but not in cache):
      → Create static routes for these gateways
      → Add to cache
    
    Existing Gateways (in both cache and policy):
      → No-op (idempotent reconciliation)
```

---

#### 4. Apply Gateway Routes Per Pod
```
For each pod in target namespace:
  For each gateway in policy:
    
    Check InterConnect Mode (if enabled):
      → Is pod in local zone?
      → If NO: Skip (zone controller will handle)
    
    Address Family Validation:
      → Pod IP family (IPv4 or IPv6)
      → Gateway IP family
      → If MISMATCH: Skip (cannot route v4 to v6 gateway)
    
    Create/Update LogicalRouterStaticRoute:
      → ip_prefix: <pod-ip>/32 (or /128 for IPv6)
      → nexthop: <gateway-ip>
      → policy: src-ip
      → output_port: rtoe-GR_<node>
      → options: {ecmp_symmetric_reply: true}
      
    If BFD Enabled:
      → Create BFD entry (if not exists)
      → Associate with static route
    
    Update routePolicySyncCache:
      → Mark gateway as applied for this pod
      → Clear failure flag (if retry succeeded)
```

---

#### 5. Update Policy Status
```
Aggregate applied gateway IPs across all pods:
  → Collect unique set of gateway IPs successfully applied
  
Update AdminPolicyBasedExternalRoute status:
  → .status.appliedGatewayIPs = [list of IPs]
  → .status.lastTransitionTime = now
  
Write status to Kubernetes API
```

---

### Queue 2: Namespace Queue

**Trigger**: Namespace add/update/delete

**Reconciliation Steps**:

#### 1. Identify Affected Policies
```
For namespace <ns>:

Check Current Selections:
  → Iterate all policies
  → For each policy:
    → Apply policy.spec.from.namespaceSelector to <ns>
    → If MATCHES: Policy affected (target namespace changed)
    
    → Apply policy.spec.nextHops.dynamicHops[].namespaceSelector to <ns>
    → If MATCHES: Policy affected (gateway namespace changed)

Check Past Selections (policyReferencedObjects):
  → Iterate all policies
  → For each policy:
    → Check if <ns> in policyReferencedObjects[policy]
    → If YES: Policy affected (namespace was selected before, may no longer be)

Result: Set of affected policies
```

---

#### 2. Enqueue Affected Policies
```
For each affected policy:
  → Add to policyQueue
  → Policy reconciliation will recompute namespace selections
  → Old routes will be deleted (namespace no longer matches)
  → New routes will be added (namespace now matches)
```

---

### Queue 3: Pod Queue

**Trigger**: Pod add/update/delete

**Reconciliation Steps**:

#### 1. Identify Affected Policies
```
For pod <pod>:

Check Target Namespace:
  → Is pod in a namespace selected by any policy's from.namespaceSelector?
  → If YES: Policy affected (target pod changed)

Check Gateway Pod:
  → Does pod match any policy's nextHops.dynamicHops pod selector?
  → And is pod in a namespace matching dynamicHops.namespaceSelector?
  → If YES: Policy affected (gateway pod changed)

Result: Set of affected policies
```

---

#### 2. Enqueue Affected Policies
```
For each affected policy:
  → Add to policyQueue
  → Policy reconciliation will detect pod IP changes, ready state changes
  → Routes will be added/updated/deleted accordingly
```

---

## State Machine

```mermaid
stateDiagram-v2
    [*] --> PolicyPending: APBR Created
    PolicyPending --> SelectingTargets: Policy Reconciliation
    SelectingTargets --> SelectingGateways: Target Namespaces Selected
    SelectingGateways --> ApplyingRoutes: Gateway IPs Resolved
    ApplyingRoutes --> Active: Routes Applied to Pods
    
    Active --> Active: Namespace Updated (No Change)
    Active --> SelectingTargets: Namespace Labels Changed
    Active --> SelectingGateways: Pod Labels Changed (Target)
    Active --> SelectingGateways: Gateway Pod IP Changed
    Active --> ApplyingRoutes: New Pod in Target Namespace
    
    Active --> RemovingRoutes: Pod Deleted
    RemovingRoutes --> Active: Pod Routes Removed
    
    Active --> DeletingPolicy: APBR Deleted
    DeletingPolicy --> [*]: All Routes Removed
    
    SelectingTargets --> Failed: Namespace Conflict
    ApplyingRoutes --> Failed: Route Creation Error
    Failed --> SelectingTargets: Retry (Max 15 Attempts)
    Failed --> [*]: Max Retries Exceeded
```

---

## Error Handling

### Policy Reconciliation Errors

#### Namespace Already Affected by Another Policy
- **Error**: Single-policy-per-namespace enforcement
- **Handling**: Skip namespace, record Kubernetes event
  ```go
  if existingPolicy := c.findPolicyForNamespace(namespace); existingPolicy != nil {
      c.recorder.Eventf(policy, corev1.EventTypeWarning, "NamespaceConflict",
          "Namespace %s already affected by policy %s", namespace, existingPolicy)
      return nil // Don't retry, user must fix policy
  }
  ```

---

#### Dynamic Gateway Pods Not Ready
- **Condition**: Gateway pod exists but Ready condition is false or terminating
- **Handling**: Filter out, use only Ready gateways
  ```go
  if !isPodReady(gwPod) || gwPod.DeletionTimestamp != nil {
      klog.V(5).Infof("Gateway pod %s not ready, skipping", gwPodKey)
      continue // Try other gateways
  }
  ```

---

#### Missing Multus Network Attachment
- **Error**: dynamicHop.networkAttachment specified but pod doesn't have it
- **Handling**: Log warning, skip pod as gateway
  ```go
  ip, err := extractMultusIP(pod, networkAttachment)
  if err != nil {
      klog.Warningf("Pod %s missing network attachment %s: %v", podKey, networkAttachment, err)
      return nil // Skip this gateway
  }
  ```

---

### Route Creation Errors

#### Address Family Mismatch
- **Error**: Pod IPv4 but gateway IPv6 (or vice versa)
- **Handling**: Skip route creation, log at V(5)
  ```go
  if podIPFamily != gatewayIPFamily {
      klog.V(5).Infof("Address family mismatch: pod %s (%s) gateway %s (%s)",
          podIP, podIPFamily, gatewayIP, gatewayIPFamily)
      return nil // Cannot route across IP families
  }
  ```

---

#### NBDB Transaction Conflict
- **Error**: OVN NBDB transaction fails due to concurrent modification
- **Handling**: Retry with exponential backoff (max 15 retries)
  ```go
  if err := c.nbClient.CreateOrUpdateLogicalRouterStaticRoute(...); err != nil {
      if c.queue.NumRequeues(key) < maxRetries {
          c.queue.AddRateLimited(key)
          return fmt.Errorf("route creation failed: %w", err)
      }
      // Max retries exceeded, drop item
      klog.Errorf("Max retries exceeded for %s", key)
      c.queue.Forget(key)
      return nil
  }
  ```

---

### BFD Cleanup Protection

#### Multiple Routes Reference Same BFD
- **Condition**: Deleting a route that shares BFD with other routes
- **Handling**: Only delete BFD if no other routes reference it
  ```go
  func (c *Controller) deleteBFD(bfdUUID string) error {
      // Query all routes referencing this BFD
      routes, err := c.nbClient.GetLogicalRouterStaticRoutesByBFD(bfdUUID)
      if err != nil {
          return err
      }
      
      if len(routes) > 0 {
          klog.V(5).Infof("BFD %s still referenced by %d routes, not deleting", bfdUUID, len(routes))
          return nil // Other routes still using it
      }
      
      // Safe to delete
      return c.nbClient.DeleteBFD(bfdUUID)
  }
  ```

---

### Legacy Annotation Coexistence

#### Gateway IP from Legacy Annotation
- **Condition**: Pod has legacy `k8s.ovn.org/routing-external-gws` annotation
- **Handling**: Exclude from deletion (coexistence mode)
  ```go
  func (c *Controller) isLegacyGateway(pod *corev1.Pod, gatewayIP string) bool {
      legacyGWs := pod.Annotations["k8s.ovn.org/routing-external-gws"]
      if legacyGWs == "" {
          return false
      }
      
      // Parse legacy annotation
      gws := strings.Split(legacyGWs, ",")
      for _, gw := range gws {
          if strings.TrimSpace(gw) == gatewayIP {
              return true // This is a legacy gateway, don't delete
          }
      }
      return false
  }
  ```

**Benefit**: Allows gradual migration from annotation-based to CRD-based routing

---

## Code Flow

### Policy Reconciliation

```go
// Policy Controller Reconciliation (Simplified)
func (c *Controller) syncRoutePolicy(key string) error {
    namespace, name, _ := cache.SplitMetaNamespaceKey(key)
    policy, err := c.policyLister.AdminPolicyBasedExternalRoutes(namespace).Get(name)
    if err != nil {
        if errors.IsNotFound(err) {
            return c.handlePolicyDeletion(key)
        }
        return err
    }
    
    // Step 1: Build gateway info from policy
    gateways := []GatewayInfo{}
    
    // Static hops
    for _, hop := range policy.Spec.NextHops.StaticHops {
        gateways = append(gateways, GatewayInfo{
            IP:         hop.IP,
            BFDEnabled: hop.BFDEnabled,
        })
    }
    
    // Dynamic hops
    for _, hop := range policy.Spec.NextHops.DynamicHops {
        // Select gateway namespaces
        gwNamespaces, err := c.selectNamespaces(hop.NamespaceSelector)
        if err != nil {
            return err
        }
        
        // Select gateway pods within those namespaces
        for _, gwNS := range gwNamespaces {
            pods, err := c.podLister.Pods(gwNS).List(hop.PodSelector)
            if err != nil {
                return err
            }
            
            for _, pod := range pods {
                // Filter: only ready, not terminating
                if !isPodReady(pod) || pod.DeletionTimestamp != nil {
                    continue
                }
                
                // Extract IP (default or Multus)
                var ip string
                if hop.NetworkAttachment != "" {
                    ip, err = extractMultusIP(pod, hop.NetworkAttachment)
                    if err != nil {
                        klog.Warningf("Pod %s missing network %s", pod.Name, hop.NetworkAttachment)
                        continue
                    }
                } else {
                    ip = pod.Status.PodIPs[0].IP
                }
                
                gateways = append(gateways, GatewayInfo{
                    IP:         ip,
                    BFDEnabled: hop.BFDEnabled,
                })
            }
        }
    }
    
    // Step 2: Select target namespaces
    targetNamespaces, err := c.selectNamespaces(policy.Spec.From.NamespaceSelector)
    if err != nil {
        return err
    }
    
    // Step 3: Apply routes to pods in target namespaces
    appliedGWs := map[string]bool{}
    
    for _, targetNS := range targetNamespaces {
        // Enforce single-policy-per-namespace
        if existingPolicy := c.findPolicyForNamespace(targetNS); existingPolicy != nil && existingPolicy != policy.Name {
            c.recorder.Eventf(policy, corev1.EventTypeWarning, "NamespaceConflict",
                "Namespace %s already affected by %s", targetNS, existingPolicy)
            continue
        }
        
        // Get all pods in namespace
        pods, err := c.podLister.Pods(targetNS).List(labels.Everything())
        if err != nil {
            return err
        }
        
        for _, pod := range pods {
            // Filter pods
            if pod.Spec.HostNetwork || isPodCompleted(pod) || 
               pod.Spec.NodeName == "" || len(pod.Status.PodIPs) == 0 {
                continue
            }
            
            // Skip if not in local zone (InterConnect mode)
            if c.isInterConnect && !c.isLocalPod(pod) {
                continue
            }
            
            podKey := fmt.Sprintf("%s/%s", pod.Namespace, pod.Name)
            
            // Get existing gateways from cache
            existingGWs := c.routePolicySyncCache.Get(podKey)
            
            // Delete stale gateways
            for _, existingGW := range existingGWs {
                if !contains(gateways, existingGW) {
                    if err := c.deleteStaticRoute(pod, existingGW); err != nil {
                        return err
                    }
                }
            }
            
            // Add new gateways
            for _, gw := range gateways {
                if contains(existingGWs, gw) {
                    // Already applied, mark as successful
                    appliedGWs[gw.IP] = true
                    continue
                }
                
                // Validate address family
                if !sameAddressFamily(pod.Status.PodIPs[0].IP, gw.IP) {
                    continue
                }
                
                // Create static route
                if err := c.createOrUpdateStaticRoute(pod, gw); err != nil {
                    c.routePolicySyncCache.MarkFailed(podKey, gw)
                    return err
                }
                
                c.routePolicySyncCache.MarkApplied(podKey, gw)
                appliedGWs[gw.IP] = true
            }
        }
    }
    
    // Step 4: Update policy status
    gwIPs := []string{}
    for ip := range appliedGWs {
        gwIPs = append(gwIPs, ip)
    }
    
    policy.Status.AppliedGatewayIPs = gwIPs
    policy.Status.LastTransitionTime = metav1.Now()
    
    return c.k8sClient.Status().Update(context.Background(), policy)
}

// Create static route with BFD
func (c *Controller) createOrUpdateStaticRoute(pod *corev1.Pod, gw GatewayInfo) error {
    routerName := fmt.Sprintf("GR_%s", pod.Spec.NodeName)
    
    route := &nbdb.LogicalRouterStaticRoute{
        IPPrefix: fmt.Sprintf("%s/32", pod.Status.PodIPs[0].IP),
        Nexthop:  gw.IP,
        Policy:   &nbdb.LogicalRouterStaticRoutePolicySrcIP,
        OutputPort: &rtoePortName,
        Options: map[string]string{
            "ecmp_symmetric_reply": "true",
        },
    }
    
    // Add BFD if enabled
    if gw.BFDEnabled {
        bfd, err := c.ensureBFD(gw.IP, rtoePortName)
        if err != nil {
            return err
        }
        route.BFD = &bfd.UUID
    }
    
    return c.nbClient.CreateOrUpdateLogicalRouterStaticRoute(routerName, route)
}
```

---

## Troubleshooting

### Issue #1: Policy created but routes not installed

**Symptoms**:
- AdminPolicyBasedExternalRoute CR exists
- Target namespaces selected correctly
- No static routes in OVN NBDB for pods

**Diagnosis**:
```bash
# Check policy status
kubectl get apbr <policy> -o yaml

# Check if policy reconciled
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<xxx> -c ovnkube-controller | grep "syncRoutePolicy.*<policy>"

# Check OVN static routes
ovn-nbctl --no-leader-only lr-route-list GR_<node>

# Check for namespace conflicts
kubectl get apbr -A -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.from.namespaceSelector}{"\n"}{end}'
```

**Common Causes**:
1. **Namespace conflict**: Another policy already affects target namespace
2. **InterConnect zone mismatch**: Pods not in local zone (zone controller should handle)
3. **Gateway pod not ready**: Dynamic gateway pods are not Ready
4. **Address family mismatch**: Pod IPv4 but gateway IPv6

**Resolution**:
```bash
# Check for namespace conflicts
kubectl get apbr -A -o yaml | grep -A 5 "NamespaceConflict"

# Verify gateway pod status (for dynamic hops)
kubectl get pods -n <gateway-namespace> -l <gateway-selector> -o wide

# Check address families
kubectl get pods <target-pod> -o jsonpath='{.status.podIPs[0].ip}'
kubectl get pods <gateway-pod> -o jsonpath='{.status.podIPs[0].ip}'
```

---

### Issue #2: BFD not working, routes not removed on gateway failure

**Symptoms**:
- BFD enabled in policy (bfdEnabled: true)
- Gateway down but routes still present
- Traffic blackholed to failed gateway

**Diagnosis**:
```bash
# Check BFD status in OVN
ovn-nbctl --no-leader-only list BFD

# Check if BFD associated with routes
ovn-nbctl --no-leader-only find Logical_Router_Static_Route bfd!=[]

# Check BFD state on gateway router
ovn-sbctl --no-leader-only find BFD dst_ip=<gateway-ip>
```

**Common Causes**:
1. **BFD not created**: BFD entry missing in NBDB
2. **BFD parameters wrong**: min_tx/min_rx/detect_mult misconfigured
3. **Gateway not responding to BFD**: Gateway doesn't implement BFD protocol

**Resolution**:
```bash
# Verify BFD exists
ovn-nbctl --no-leader-only get BFD <uuid> dst_ip

# Check BFD parameters
ovn-nbctl --no-leader-only get BFD <uuid> min_tx min_rx detect_mult

# Test gateway BFD support (from OVN node)
ping <gateway-ip> # Basic connectivity
# BFD requires gateway to implement BFD protocol (check gateway docs)
```

---

### Issue #3: Dynamic gateway pod IP changes not detected

**Symptoms**:
- Gateway pod recreated with new IP
- Routes still point to old IP
- Traffic fails to reach gateway

**Diagnosis**:
```bash
# Check current gateway pod IP
kubectl get pod <gateway-pod> -o jsonpath='{.status.podIPs[0].ip}'

# Check routes in OVN
ovn-nbctl --no-leader-only lr-route-list GR_<node> | grep <old-ip>

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<xxx> -c ovnkube-controller | grep "gateway.*<gateway-pod>"
```

**Common Causes**:
1. **Pod update not triggering reconciliation**: Update filter missed the change
2. **Multus annotation parse error**: Failed to extract new IP from network-status
3. **Cache stale**: routePolicySyncCache still has old gateway

**Resolution**:
```bash
# Force policy reconciliation
kubectl annotate apbr <policy> force-sync=$(date +%s)

# Check pod informer watch
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<xxx> -c ovnkube-controller | grep "Pod informer.*watch"

# Restart controller (last resort)
kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-<xxx>
```

---

### Issue #4: Routes installed but traffic still SNAT'd

**Symptoms**:
- Static routes present in OVN
- Traffic egresses through gateway
- But source IP is SNAT'd (not pod IP)

**Diagnosis**:
```bash
# Check NAT rules
ovn-nbctl --no-leader-only lr-nat-list GR_<node>

# Check DisableSNATMultipleGWs feature
kubectl get configmap -n ovn-kubernetes ovnkube-config -o yaml | grep DisableSNATMultipleGWs

# Check if per-pod SNAT exists
ovn-nbctl --no-leader-only find NAT external_ip=<pod-ip>
```

**Common Causes**:
1. **DisableSNATMultipleGWs not enabled**: Feature flag off, SNAT rules still present
2. **EgressIP conflict**: EgressIP controller created SNAT for same pod
3. **NAT rule priority**: SNAT rule takes precedence over static route

**Resolution**:
```bash
# Enable DisableSNATMultipleGWs
kubectl edit configmap -n ovn-kubernetes ovnkube-config
# Add: DisableSNATMultipleGWs: true

# Restart ovnkube components
kubectl delete pod -n ovn-kubernetes ovnkube-control-plane-<xxx>

# Verify NAT rules removed
ovn-nbctl --no-leader-only lr-nat-list GR_<node> | grep <pod-ip>
```

---

## Metrics

**Endpoint**: `:9109/metrics` (ovnkube-controller metrics server)

### APBRoute Controller Metrics

Currently, no dedicated Prometheus metrics exposed. Observability via:

1. **Kubernetes Events**: Policy conflicts, gateway errors
2. **Logs**: Structured logging with V(5) for reconciliation details
3. **Policy Status**: `.status.appliedGatewayIPs` shows successful gateways

**Future Enhancement**: Add metrics for:
- `apbroute_policies_total`: Count of APBR policies
- `apbroute_routes_total{policy}`: Static routes per policy
- `apbroute_reconcile_duration_seconds`: Reconciliation latency histogram
- `apbroute_reconcile_errors_total{type}`: Error counter by type
- `apbroute_gateway_health{gateway,bfd}`: Gateway health status

---

## Related Components

### Upstream Components
- **AdminPolicyBasedExternalRoute**: CRD defining policy-based routing
- **Namespace**: Labels determine policy applicability
- **Pod**: Target pods and dynamic gateway pods

### Peer Components
- **APBRoute Master Controller** ([apbroute-master-controller.md](apbroute-master-controller.md)): Manages internal routing policies
- **EgressIP Controller**: May conflict with SNAT rules (DisableSNATMultipleGWs coordination)

### Downstream Components
- **OVN NBDB**: Logical router static routes, BFD, policies
- **OVN SBDB**: BFD state propagation to chassis

---

## Performance Considerations

### Reconciliation Rate
- **Trigger**: Policy, namespace, or pod changes
- **Frequency**: High pod churn causes frequent reconciliations
- **Scale**: O(P × N × G) where P=policies, N=namespaces, G=gateways per policy

### Cache Efficiency
- **routePolicySyncCache**: Prevents duplicate route creation
- **policyReferencedObjects**: Fast lookup for affected policies
- **Benefit**: Idempotent reconciliation with minimal NBDB transactions

### NBDB Transaction Overhead
- **Per-Pod Routes**: One NBDB transaction per pod per gateway
- **Batching**: Multiple routes created in single transaction (if possible)
- **BFD Sharing**: Single BFD entry shared across multiple routes

---

## Security Considerations

### Single-Policy-Per-Namespace Enforcement
- **Purpose**: Prevent routing conflicts between policies
- **Protection**: First policy wins, subsequent policies warned

### Gateway IP Validation
- **Address Family**: Enforced at reconciliation (no v4→v6 routing)
- **IP Reachability**: Not validated (admin responsibility)

### Legacy Annotation Coexistence
- **Risk**: Mixed routing config (annotations + CRD)
- **Protection**: Legacy gateways excluded from deletion

---

## Future Enhancements

### Planned Features
1. **Prometheus Metrics**: Add policy count, route count, reconciliation latency
2. **Multi-Gateway Load Balancing**: ECMP across multiple gateways
3. **Gateway Health Dashboard**: Expose BFD status in policy status
4. **Namespace Priority**: Allow multiple policies with priority ordering

### Known Limitations
1. **Single Policy Per Namespace**: Cannot combine policies for same namespace
2. **No Gateway Validation**: Doesn't check if gateway IP is reachable
3. **BFD Requires Gateway Support**: Gateway must implement BFD protocol

---

**Document Version**: 1.0  
**Status**: Active (Phase 2R New Controller Documentation)  
**Last Updated**: 2026-06-30
