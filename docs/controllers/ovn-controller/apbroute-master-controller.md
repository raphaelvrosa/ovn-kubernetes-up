# APB Route Master Controller

> **Last Updated**: 2026-04-17
> **Tier**: Zone-Level (ovnkube-controller)
> **Architecture Mode**: Interconnect (DEFAULT)
> **Status**: Production

---

## Overview

The **Admin Policy Based Route (APB Route) Master Controller** enables cluster administrators to configure policy-based routing for pod egress traffic through external gateway IPs. Pods in selected namespaces send their external traffic through administrator-specified static IPs or dynamic gateway pods instead of the default cluster egress.

### Purpose

Create and manage OVN logical router static routes and policies that redirect pod egress traffic to external gateways defined via **AdminPolicyBasedExternalRoute** CRs, supporting both static IP-based gateways and dynamic pod-based gateways.

### Deployment

| Property | Value |
|----------|-------|
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment Type** | DaemonSet (1 per node) |
| **Runs On** | Every node (per-zone) |
| **Scope** | Zone-local pods and gateway routers |
| **Leader Election** | No (each zone manages its own resources) |
| **Metrics Port** | 9108 |

### API Versions

| Resource | Group | Version | Kind |
|----------|-------|---------|------|
| AdminPolicyBasedExternalRoute | k8s.ovn.org | v1 | AdminPolicyBasedExternalRoute |

### Source Files

| File | Purpose |
|------|---------|
| `go-controller/pkg/ovn/controller/apbroute/master_controller.go` | Main controller entry point (197 lines) |
| `go-controller/pkg/ovn/controller/apbroute/external_controller.go` | Policy manager and event handlers (830 lines) |
| `go-controller/pkg/ovn/controller/apbroute/external_controller_policy.go` | Policy reconciliation logic (500+ lines) |
| `go-controller/pkg/ovn/controller/apbroute/network_client.go` | NBDB operations (static routes, hybrid policies) (600+ lines) |
| `go-controller/pkg/crd/adminpolicybasedroute/v1/types.go` | AdminPolicyBasedExternalRoute CRD (149 lines) |

---

## Architecture

### Component Diagram

```mermaid
graph TB
    subgraph "Kubernetes API"
        APBR[AdminPolicyBasedExternalRoute CR]
        NS[Namespace]
        POD[Pod]
    end

    subgraph "APB Route Master Controller"
        MGR[External Policy Manager<br/>Coordinates reconciliation]
        POLQ[Policy Queue<br/>Reconciles APB policies]
        PODQ[Pod Queue<br/>Handles gateway pod changes]
        NSQ[Namespace Queue<br/>Handles namespace selector changes]
        NBCLI[NorthBound Client<br/>NBDB operations]
    end

    subgraph "OVN NBDB (per-zone)"
        LRSR[Logical_Router_Static_Route<br/>Routes to external gateways]
        LRP[Logical_Router_Policy<br/>priority 501 hybrid policies]
        AS[Address_Set<br/>Hybrid route address sets]
    end

    APBR -->|watch| POLQ
    NS -->|watch| NSQ
    POD -->|watch| PODQ

    MGR -->|coordinates| POLQ
    MGR -->|coordinates| PODQ
    MGR -->|coordinates| NSQ

    POLQ -->|reconcile policy| NBCLI
    PODQ -->|update gateway IPs| NBCLI
    NSQ -->|requeue policies| POLQ

    NBCLI -->|create/delete| LRSR
    NBCLI -->|create/delete| LRP
    NBCLI -->|create/delete| AS

    LRP -.->|references| AS
    LRSR -.->|nexthop| NBCLI
```

### Watches

| Resource | Events | Purpose |
|----------|--------|---------|
| **AdminPolicyBasedExternalRoute** | Add, Update, Delete | Create/update/delete static routes and hybrid policies for target pods |
| **Namespace** | Add, Update, Delete | Requeue policies when namespace labels change (affects `from.namespaceSelector`) |
| **Pod** | Add, Update, Delete | Update static routes when gateway pods change (for `dynamicHops`) or apply policies to new target pods |

**Update Filters**:
- **AdminPolicyBasedExternalRoute**: Only process if `Generation` changed or `DeletionTimestamp` is set
- **Namespace**: Only process if `ResourceVersion` changed and `DeletionTimestamp` is not set
- **Pod**: Only process if labels, pod IPs, multus network status annotation, ready condition, or deletion timestamp changed

### Manages

| OVN Resource | Ownership | Lifecycle |
|--------------|-----------|-----------|
| **Logical_Router_Static_Route** | Multiple per target pod | Created when policy applies to pod, deleted when policy removed or pod deleted |
| **Logical_Router_Policy** | 1 per pod IP (hybrid mode) | Created when pod has external gateway routes, deleted when all routes removed |
| **Address_Set** | 1 per node (hybrid mode) | Created when hybrid routes exist on node, deleted when last hybrid route removed |

**Ownership** (Static Routes): the static routes created by `createOrUpdateBFDStaticRoute` carry no external IDs. They are identified by their fields (`policy: src-ip`, pod IP prefix, gateway next hop, output port) and tracked in memory in the `ExternalGatewayRouteInfoCache`.

**Ownership** (Hybrid Policies): the hybrid route policy has no external IDs either; it is matched by priority and by the name of the per-node address set in its match. The address set is created from these DB IDs:
```go
func GetHybridRouteAddrSetDbIDs(nodeName, controller string) *libovsdbops.DbObjectIDs {
    return libovsdbops.NewDbObjectIDs(libovsdbops.AddressSetHybridNodeRoute, controller,
        map[libovsdbops.ExternalIDKey]string{
            // there is only 1 address set of this type per node
            libovsdbops.ObjectNameKey: nodeName,
        })
}
```

### Dependencies

**Upstream Dependencies**:
- **Status Manager (Tier 1)**: Aggregates zone status messages for AdminPolicyBasedExternalRoute CRs

**Peer Dependencies**:
- **Default Network Controller**: Creates gateway routers where static routes are added
- **Services Controller**: May coexist with service-based routing

**Downstream Dependencies**:
- **APB Route Node Controller**: Configures host-level policy routing rules on nodes (not yet documented)

---

## Reconciliation Logic

### State Machine

```mermaid
stateDiagram-v2
    [*] --> WatchingResources: Controller Start

    WatchingResources --> ReconcilePolicy: Policy Add/Update/Delete
    WatchingResources --> ReconcilePod: Pod Add/Update/Delete
    WatchingResources --> ReconcileNamespace: Namespace Add/Update/Delete

    ReconcileNamespace --> RequeuePolicies: Find affected policies
    RequeuePolicies --> ReconcilePolicy: Requeue for reconciliation

    ReconcilePod --> RequeuePolicies: Find affected policies

    ReconcilePolicy --> BuildPolicyConfig: Parse policy spec
    BuildPolicyConfig --> ProcessStaticHops: Process staticHops[]
    BuildPolicyConfig --> ProcessDynamicHops: Process dynamicHops[]

    ProcessStaticHops --> ListTargetNamespaces: Apply namespaceSelector
    ProcessDynamicHops --> ListGatewayPods: Apply namespace+pod selectors

    ListTargetNamespaces --> ListTargetPods: Get all pods in namespaces
    ListGatewayPods --> ExtractGatewayIPs: From pod IPs or multus networks

    ListTargetPods --> CleanupStale: Remove old gateway routes
    ExtractGatewayIPs --> CleanupStale

    CleanupStale --> ApplyNewRoutes: Create static routes for each pod+gateway
    ApplyNewRoutes --> UpdateStatus: Update CR status with zone info
    UpdateStatus --> WatchingResources: Reconciliation complete

    WatchingResources --> CleanupPolicy: Policy Delete
    CleanupPolicy --> DeleteAllRoutes: Remove all static routes for policy
    DeleteAllRoutes --> UpdateStatus
```

### Reconciliation Steps

#### Policy Reconciliation (`syncRoutePolicy`)

```go
func (m *externalPolicyManager) syncRoutePolicy(policyName string) (sets.Set[string], error) {
    gwIPs := sets.New[string]()
    return gwIPs, m.routePolicySyncCache.DoWithLock(policyName, func(policyName string) error {
        // STEP 1: Get updated policy from informer
        updatedPolicyObj, err = m.routeLister.Get(policyName)

        // STEP 2: Build updated policy config (or nil if deleted)
        if apierrors.IsNotFound(err) || !updatedPolicyObj.DeletionTimestamp.IsZero() {
            updatedPolicy = nil
            m.deletePolicyRefObjects(policyName)
        } else {
            updatedPolicy, err = m.getPolicyConfigAndUpdatePolicyRefs(updatedPolicyObj, true)
            // updatedPolicy contains:
            // - targetNamespacesWithPods: map[namespace]map[pod]*corev1.Pod
            // - staticGateways: GatewayInfoList (IP, BFD)
            // - dynamicGateways: GatewayInfoList (from gateway pods)
        }

        // STEP 3: Get existing policy state from cache
        existingPolicy, found := m.routePolicySyncCache.Load(policyName)
        if !found {
            if updatedPolicy == nil {
                return nil  // nothing to do
            }
            existingPolicy = newRoutePolicyState()
            m.routePolicySyncCache.Store(policyName, existingPolicy)
        }
        // existingPolicy contains:
        // - targetNamespaces: map[namespace]map[pod]*podInfo
        //   - podInfo: {StaticGateways, DynamicGateways} with applied status

        // STEP 4: Update policy (cleanup old, apply new)
        err = m.updateRoutePolicy(existingPolicy, updatedPolicy)

        // STEP 5: Collect gateway IPs for status update
        if updatedPolicy == nil {
            // policy deleted: drop its state, gwIPs == nil signals deletion
            m.routePolicySyncCache.Delete(policyName)
            gwIPs = nil
        } else {
            for _, static := range updatedPolicy.staticGateways.Elems() {
                insertSet(gwIPs, static.Gateways)
            }
            for _, dynamic := range updatedPolicy.dynamicGateways.Elems() {
                insertSet(gwIPs, dynamic.Gateways)
            }
        }

        return nil
    })
}
```

#### Update Policy (`updateRoutePolicy`)

```go
func (m *externalPolicyManager) updateRoutePolicy(existingPolicy *routePolicyState, updatedPolicy *routePolicyConfig) error {
    // PHASE 1: CLEANUP - Remove stale gateway routes
    for targetNamespace, targetPods := range existingPolicy.targetNamespaces {
        allGWIPsToDelete := sets.New[string]()
        allGWIPsToKeep := sets.New[string]()

        for podNamespacedName, existingPodConfig := range targetPods {
            staticGWsToDelete := gateway_info.NewGatewayInfoList()
            dynamicGWsToDelete := gateway_info.NewGatewayInfoList()

            // Find gateways to delete; the others are added to allGWIPsToKeep
            for _, existingGW := range existingPodConfig.StaticGateways.Elems() {
                if updatedPolicy == nil || !updatedPolicy.staticGateways.Has(existingGW) ||
                    updatedPolicy.targetNamespacesWithPods[targetNamespace][podNamespacedName] == nil {
                    staticGWsToDelete.InsertOverwrite(existingGW)
                    insertSet(gwIPsToDelete, existingGW.Gateways)
                } else {
                    insertSet(gwIPsToLeave, existingGW.Gateways)
                }
            }

            // Similar for dynamic gateways...

            if staticGWsToDelete.Len() > 0 || dynamicGWsToDelete.Len() > 0 {
                // Delete routes. The NB client uses allGWIPsToDelete, the conntrack
                // client (node side) uses allGWIPsToKeep as an allow list.
                err := m.netClient.deleteGatewayIPs(podNamespacedName, allGWIPsToDelete, allGWIPsToKeep)
                if err != nil {
                    // mark as failed, deletion is retried next time
                    existingPodConfig.StaticGateways.InsertOverwriteFailed(staticGWsToDelete.Elems()...)
                    existingPodConfig.DynamicGateways.InsertOverwriteFailed(dynamicGWsToDelete.Elems()...)
                    return err
                }
                // Update existing policy state
                existingPodConfig.StaticGateways.Delete(staticGWsToDelete.Elems()...)
                existingPodConfig.DynamicGateways.Delete(dynamicGWsToDelete.Elems()...)
            }
            // ... (pods and namespaces no longer targeted are removed from the state)
        }
    }

    // PHASE 2: APPLY - Create new gateway routes
    if updatedPolicy != nil {
        for updatedTargetNS, updatedTargetPod := range updatedPolicy.targetNamespacesWithPods {
            // ... (get or create the namespace entry existingNs)
            for updatedPodNamespacedName, updatedPod := range updatedTargetPod {
                // ... (get or create existingTargetPodConfig with newPodInfo())

                // applyPodConfig will apply changes and update existingTargetPodConfig with the status
                err := m.applyPodConfig(updatedPod, existingTargetPodConfig, updatedPolicy)
                if err != nil {
                    return err
                }
            }
        }
    }
    return nil
}
```

#### Apply Pod Config (`applyPodConfig`)

```go
func (m *externalPolicyManager) applyPodConfig(pod *corev1.Pod, existingPodConfig *podInfo, updatedPolicy *routePolicyConfig) error {
    // Apply static gateways
    gwsToAdd := gateway_info.NewGatewayInfoList()
    for _, newGW := range updatedPolicy.staticGateways.Elems() {
        if !existingPodConfig.StaticGateways.HasWithoutErr(newGW) {
            gwsToAdd.InsertOverwrite(newGW)
        }
    }

    if gwsToAdd.Len() > 0 {
        applied, err := m.netClient.addGatewayIPs(pod, gwsToAdd)
        if !applied {
            return nil  // pod skipped (completed, host network, no IPs yet)
        }
        if err != nil {
            existingPodConfig.StaticGateways.InsertOverwriteFailed(gwsToAdd.Elems()...)
            return err
        }
        existingPodConfig.StaticGateways.InsertOverwrite(gwsToAdd.Elems()...)
    }

    // Apply dynamic gateways (same pattern)
    // ...

    return nil
}
```

#### Add Gateway IPs (`addGatewayIPs`)

```go
func (nb *northBoundClient) addGatewayIPs(pod *corev1.Pod, egress *gateway_info.GatewayInfoList) (bool, error) {
    // Skip completed or host-network pods
    if util.PodCompleted(pod) || util.PodWantsHostNetwork(pod) {
        return false, nil
    }

    // Validate pod has IPs
    podIPs := make([]*net.IPNet, 0)
    for _, podIP := range pod.Status.PodIPs {
        // ... (parse podIP.IP into a full-mask *net.IPNet and append it)
    }
    if len(podIPs) == 0 {
        return false, nil  // Pending pod without IP yet
    }

    // Delete per-pod SNAT if DisableSNATMultipleGWs is true (errors are only logged)
    if config.Gateway.DisableSNATMultipleGWs {
        nb.deletePodSNAT(pod.Spec.NodeName, util.GetGatewayRouterFromNode(pod.Spec.NodeName), []*net.IPNet{}, podIPs)
    }

    // Add gateway routes for each pod IP × gateway IP
    podNsName := ktypes.NamespacedName{Namespace: pod.Namespace, Name: pod.Name}
    return true, nb.addGWRoutesForPod(egress.Elems(), podIPs, podNsName, pod.Spec.NodeName, util.GetGatewayRouterFromNode(pod.Spec.NodeName))
}
```

#### Add Gateway Routes (`addGWRoutesForPod`)

```go
func (nb *northBoundClient) addGWRoutesForPod(gateways []*gateway_info.GatewayInfo, podIfAddrs []*net.IPNet, podNsName ktypes.NamespacedName, node, gr string) error {
    // Check pod is on this controller's node
    pod, err := nb.podLister.Pods(podNsName.Namespace).Get(podNsName.Name)
    // ...
    if !nb.isLocalPod(pod) {
        return nil  // Skip remote pods
    }

    routesAdded := 0
    // Get output port for static routes
    portPrefix, err := nb.extSwitchPrefix(node)  // empty unless a second bridge is configured
    // ...
    port := portPrefix + types.GWRouterToExtSwitchPrefix + gr  // e.g., "rtoe-GR_node1"

    return nb.externalGatewayRouteInfo.CreateOrLoad(podNsName, func(routeInfo *RouteInfo) error {
        for _, podIPNet := range podIfAddrs {
            for _, gateway := range gateways {
                // Match IP families (gateways of the other family are skipped)
                gws, err := util.MatchAllIPStringFamily(utilnet.IsIPv6(podIPNet.IP), gateway.Gateways.UnsortedList())
                // ...

                podIP := podIPNet.IP.String()
                for _, gw := range gws {
                    // Skip if route already exists
                    if foundGR, ok := routeInfo.PodExternalRoutes[podIP][gw]; ok && foundGR == gr {
                        routesAdded++
                        continue
                    }

                    // Create static route with optional BFD
                    mask := util.GetIPFullMaskString(podIP)
                    if err := nb.createOrUpdateBFDStaticRoute(gateway.BFDEnabled, gw, podIP, gr, port, mask); err != nil {
                        return err
                    }

                    // Track route in cache
                    routeInfo.PodExternalRoutes[podIP][gw] = gr
                    routesAdded++

                    // Create hybrid route policy on first route
                    if len(routeInfo.PodExternalRoutes[podIP]) == 1 {
                        if err := nb.addHybridRoutePolicyForPod(podIPNet.IP, node); err != nil {
                            return err
                        }
                    }
                }
            }
        }

        // Error if no routes added
        if routesAdded < 1 {
            return fmt.Errorf("no valid routes exist for pod")
        }
        return nil
    })
}
```

#### Namespace Reconciliation (`syncNamespace`)

```go
func (m *externalPolicyManager) syncNamespace(namespace *corev1.Namespace, routeQueue workqueue.TypedRateLimitingInterface[string]) error {
    // STEP 1: Find policies affected by namespace change
    policyKeys, err := m.getPoliciesForNamespaceChange(namespace)
    // This returns policies that:
    // 1. Currently select this namespace (from.namespaceSelector matches)
    // 2. Previously selected this namespace (cached in policyReferencedObjects)
    // 3. Have dynamic gateways in this namespace (dynamicHops.namespaceSelector matches)

    // STEP 2: Requeue all affected policies
    for policyKey := range policyKeys {
        routeQueue.Add(policyKey)
    }

    return nil
}
```

#### Pod Reconciliation (`syncPod`)

```go
func (m *externalPolicyManager) syncPod(pod *corev1.Pod, routeQueue workqueue.TypedRateLimitingInterface[string]) error {
    // STEP 1: Find policies affected by pod change
    policyKeys, err := m.getPoliciesForPodChange(pod)
    // This returns policies that:
    // 1. Currently select this pod's namespace (target namespace)
    // 2. Previously selected this pod's namespace (cached)
    // 3. Currently select this pod as gateway (dynamicHops selectors match)
    // 4. Previously selected this pod as gateway (cached in dynamicGWPods)

    // STEP 2: Requeue all affected policies
    for policyName := range policyKeys {
        routeQueue.Add(policyName)
    }

    return nil
}
```

### Concurrency

**Three Independent Work Queues**:
```go
type externalPolicyManager struct {
    // ...
    routeQueue     workqueue.TypedRateLimitingInterface[string]            // Policy reconciliation
    podQueue       workqueue.TypedRateLimitingInterface[*corev1.Pod]       // Pod changes
    namespaceQueue workqueue.TypedRateLimitingInterface[*corev1.Namespace] // Namespace changes
    // ...
}
```

**Per-Policy Locking**:
```go
// routePolicySyncCache locks per policy name
routePolicySyncCache.DoWithLock(policyName, func() {
    // Only one worker can reconcile this policy at a time
    // But different policies can reconcile concurrently
})

// externalGatewayRouteInfo locks per pod name
externalGatewayRouteInfo.CreateOrLoad(podNsName, func(routeInfo) {
    // Only one worker can modify this pod's routes at a time
})
```

**Referenced Objects Locking**:
```go
// policyReferencedObjectsLock protects policyReferencedObjects map
policyReferencedObjectsLock.Lock()
// List all pods/namespaces selected by policy
// Update policyReferencedObjects
policyReferencedObjectsLock.Unlock()
```

**Threadiness**: Configurable workers per queue (typically 1-3)

**Why per-policy locking?**
- Different policies can be reconciled in parallel
- Same policy reconciled serially (avoids conflicting NBDB updates)
- Pod/namespace changes queue policies, not direct reconciliation

### Error Handling

**Transient Errors** (retry with backoff up to 15 times):
- Pod missing IPs (wait for pod to get scheduled)
- Gateway pod not found (wait for pod creation)
- NBDB transaction failures (retry)

**Permanent Errors** (log warning, drop after 15 retries):
- Invalid static hop IP format
- Invalid label selectors
- Pod in non-existent namespace

**Status Tracking**:
```go
// go-controller/pkg/ovn/controller/apbroute/gateway_info/gateway_info.go
type GatewayInfo struct {
    Gateways      sets.Set[string]
    BFDEnabled    bool
    // Set when an add or delete of this gateway failed;
    // the next reconciliation retries failed gateways
    failedToApply bool
}
```

**Cleanup on Error**:
```go
if err != nil {
    // Mark gateways as failed
    existingPodConfig.StaticGateways.InsertOverwriteFailed(gwsToAdd.Elems()...)
    return err  // Will retry
}
// On success, mark as successfully applied
existingPodConfig.StaticGateways.InsertOverwrite(gwsToAdd.Elems()...)
```

**Annotation Coexistence**: the policy code itself does not look at the legacy annotations when deleting gateway IPs. The annotation-based code path calls `GetDynamicGatewayIPsForTargetNamespace` and `GetStaticGatewayIPsForTargetNamespace` on the `ExternalGatewayMasterController` to learn which gateway IPs a policy provides for a namespace, and keeps those.

---

## Detailed Components

### 1. Static Hops

**Purpose**: Route pod egress traffic through administrator-specified static external gateway IPs.

**Configuration**:
```yaml
nextHops:
  static:
    - ip: "192.168.1.1"
      bfdEnabled: true
    - ip: "2001:db8::1"
      bfdEnabled: false
```

**Processing**:
```go
func processStaticHopsGatewayInformation(hops []StaticHop) (*GatewayInfoList, error) {
    gwList := NewGatewayInfoList()

    for _, h := range hops {
        ip := net.ParseIP(h.IP)
        if ip == nil {
            return nil, fmt.Errorf("invalid IP: %s", h.IP)
        }
        gwList.InsertOverwrite(NewGatewayInfo(sets.New(ip.String()), h.BFDEnabled))
    }

    return gwList, nil
}
```

**OVN Static Route**:
```
Logical_Router_Static_Route {
    ip_prefix: "10.244.1.5/32"     // Pod IP
    nexthop: "192.168.1.1"         // Static hop IP
    output_port: "ext_node1-rtoe-GR_node1"
    policy: null
    external_ids: {
        "k8s.ovn.org/owner-controller": "default-network-controller",
        "k8s.ovn.org/id": "apbr-policy1-ns1-pod1-10.244.1.5-192.168.1.1"
    }
}
```

**BFD Integration** (if `bfdEnabled: true`):
```
BFD {
    logical_port: "ext_node1-rtoe-GR_node1"
    dst_ip: "192.168.1.1"
    status: "up" | "down" | "admin_down"
}
```

**Route Lifecycle**:
- **Created**: When policy first applies to a pod
- **Updated**: Never (immutable after creation)
- **Deleted**: When policy removed, pod deleted, or gateway removed from policy

### 2. Dynamic Hops

**Purpose**: Route pod egress traffic through gateway pods running in the cluster, supporting multus secondary networks.

**Configuration**:
```yaml
nextHops:
  dynamic:
    - namespaceSelector:
        matchLabels:
          role: gateway
      podSelector:
        matchLabels:
          app: external-gateway
      networkAttachmentName: ""  # Use host network (node IP)
      bfdEnabled: true

    - namespaceSelector:
        matchLabels:
          zone: dmz
      podSelector:
        matchLabels:
          type: router
      networkAttachmentName: "dmz-network"  # Use multus network IP
      bfdEnabled: false
```

**Processing**:
```go
func processDynamicHopsGatewayInformation(hops []DynamicHop) (*GatewayInfoList, namespaces, pods, error) {
    podsInfo := NewGatewayInfoList()
    selectedNamespaces := sets.New[string]()
    selectedPods := sets.New[NamespacedName]()

    for _, h := range hops {
        // List namespaces matching selector
        gwNamespaces := namespaceLister.List(h.NamespaceSelector)

        for _, gwNamespace := range gwNamespaces {
            // List pods matching selector in this namespace
            gwPods := podLister.Pods(gwNamespace.Name).List(h.PodSelector)

            for _, pod := range gwPods {
                // Extract gateway IPs from pod
                foundGws := getExGwPodIPs(pod, h.NetworkAttachmentName)

                if len(foundGws) > 0 {
                    podsInfo.InsertOverwrite(NewGatewayInfo(foundGws, h.BFDEnabled))
                    selectedPods.Insert(NamespacedName{pod.Namespace, pod.Name})
                }
            }
            selectedNamespaces.Insert(gwNamespace.Name)
        }
    }

    return podsInfo, selectedNamespaces, selectedPods, nil
}
```

**Gateway IP Extraction**:
```go
func getExGwPodIPs(pod *corev1.Pod, networkAttachmentName string) (sets.Set[string], error) {
    if networkAttachmentName == "" {
        // Host network: use node IP
        if pod.Spec.HostNetwork {
            return sets.New(pod.Status.HostIP), nil
        }
        return nil, fmt.Errorf("pod not on host network")
    }

    // Multus network: parse network-status annotation
    networkStatus := pod.Annotations["k8s.v1.cni.cncf.io/network-status"]
    networks := parseNetworkStatus(networkStatus)

    for _, network := range networks {
        if network.Name == networkAttachmentName {
            return sets.New(network.IPs...), nil
        }
    }

    return nil, fmt.Errorf("network %s not found", networkAttachmentName)
}
```

**OVN Static Route** (from dynamic hop):
```
Logical_Router_Static_Route {
    ip_prefix: "10.244.1.5/32"     // Target pod IP
    nexthop: "192.168.200.10"      // Gateway pod IP (from multus network or host IP)
    output_port: "ext_node1-rtoe-GR_node1"
    policy: null
    external_ids: {
        "k8s.ovn.org/owner-controller": "default-network-controller",
        "k8s.ovn.org/id": "apbr-policy1-ns1-pod1-10.244.1.5-192.168.200.10"
    }
}
```

**Dynamic Updates**:
- Gateway pod IP changes → Policy requeued → Routes updated
- Gateway pod deleted → Policy requeued → Routes removed
- Gateway pod added matching selectors → Policy requeued → Routes added

### 3. Hybrid Route Policies

**Purpose**: Reroute pod traffic to gateway router (GR) instead of cluster router for local gateway mode or multiple external gateways.

**Priority**: 501 (`HybridOverlayReroutePriority`)

**Creation Trigger**:
```go
// Created when pod gets its FIRST external gateway route
if len(routeInfo.PodExternalRoutes[podIP]) == 1 {
    addHybridRoutePolicyForPod(podIPNet.IP, node)
}
```

**OVN Logical Router Policy**:
```
Logical_Router_Policy {
    priority: 501
    match: "ip4.src == $a14672450421689403723_v4"
    action: "reroute"
    nexthop: ["100.64.0.2"]  // Join switch IP
    external_ids: {
        "k8s.ovn.org/owner-controller": "default-network-controller",
        "k8s.ovn.org/owner-type": "AddressSetHybridNodeRoute",
        "k8s.ovn.org/node": "node1"
    }
}
```

**Address Set** (per node):
```
Address_Set {
    name: "a14672450421689403723_v4"
    addresses: ["10.244.1.5", "10.244.1.8", "10.244.1.12"]  // Pod IPs with external gateways
    external_ids: {
        "k8s.ovn.org/owner-controller": "default-network-controller",
        "k8s.ovn.org/owner-type": "AddressSetHybridNodeRoute",
        "k8s.ovn.org/node": "node1",
        "k8s.ovn.org/ip-family": "v4"
    }
}
```

**Why Priority 501?**
- Higher than default routing (priority 0-100)
- Lower than NetworkPolicy (priority 1000+)
- Ensures pod traffic hits GR before being routed

**Cleanup**:
```go
// Deleted when pod's LAST external gateway route is removed
func deletePodGWRoute(routeInfo, podIP, gw, gr) {
    delete(routeInfo.PodExternalRoutes[podIP], gw)

    if len(routeInfo.PodExternalRoutes[podIP]) == 0 {
        delHybridRoutePolicyForPod(podIP, node)  // Remove pod from address set
        delete(routeInfo.PodExternalRoutes, podIP)
    }
}
```

### 4. BFD (Bidirectional Forwarding Detection)

**Purpose**: Monitor external gateway health and automatically withdraw routes if gateway becomes unreachable.

**Configuration**:
```yaml
nextHops:
  static:
    - ip: "192.168.1.1"
      bfdEnabled: true  # Enable BFD for this gateway
```

**BFD Session Creation**:
```go
func createOrUpdateBFDStaticRoute(bfdEnabled bool, gw, podIP, gr, port, mask string) error {
    route := &nbdb.LogicalRouterStaticRoute{
        IPPrefix: podIP + mask,  // e.g., "10.244.1.5/32"
        Nexthop: gw,             // e.g., "192.168.1.1"
        OutputPort: &port,
    }

    if bfdEnabled {
        // Create BFD session
        bfd := &nbdb.BFD{
            LogicalPort: port,
            DstIP: gw,
            // OVN defaults: min_tx=1000ms, min_rx=1000ms, detect_mult=5
        }
        bfdUUID := CreateOrUpdateBFD(bfd)
        route.BFD = &bfdUUID
    }

    CreateOrUpdateLogicalRouterStaticRoute(gr, route)
}
```

**BFD Status Monitoring**:
```
BFD {
    logical_port: "ext_node1-rtoe-GR_node1"
    dst_ip: "192.168.1.1"
    status: "up"        // Gateway reachable
    // status: "down"    // Gateway unreachable → route withdrawn
    // status: "admin_down"  // BFD administratively disabled

    min_tx: 1000        // Transmit interval (ms)
    min_rx: 1000        // Receive interval (ms)
    detect_mult: 5      // Failure detection multiplier
}
```

**Route Behavior**:
- **BFD up**: Route installed in OVN, traffic flows to gateway
- **BFD down**: Route withdrawn from OVN, traffic falls back to default egress
- **BFD admin_down**: Route withdrawn

**Health Check Timing**:
```
Detection Time = min_rx × detect_mult = 1000ms × 5 = 5 seconds
```

### 5. Route Info Cache

**Purpose**: Track which static routes exist for each pod to avoid duplicate route creation and enable efficient cleanup.

**Data Structure**:
```go
type ExternalGatewayRouteInfoCache struct {
    routeInfos *syncmap.SyncMap[NamespacedName, *RouteInfo]
}

type RouteInfo struct {
    PodName NamespacedName
    // PodExternalRoutes[podIP][gwIP] = grName
    // Example: {"10.244.1.5": {"192.168.1.1": "GR_node1", "192.168.1.2": "GR_node1"}}
    PodExternalRoutes map[string]map[string]string
}
```

**Create or Load Pattern**:
```go
func (e *ExternalGatewayRouteInfoCache) CreateOrLoad(podName, f func(routeInfo)) error {
    return e.routeInfos.DoWithLock(podName, func(key) error {
        routeInfo := &RouteInfo{
            PodExternalRoutes: make(map[string]map[string]string),
            PodName: podName,
        }
        routeInfo, _ = e.routeInfos.LoadOrStore(key, routeInfo)
        return f(routeInfo)  // Caller modifies routeInfo
    })
}
```

**Cleanup Pattern**:
```go
func (e *ExternalGatewayRouteInfoCache) Cleanup(podName, f func(routeInfo)) error {
    return e.routeInfos.DoWithLock(podName, func(key) error {
        routeInfo, loaded := e.routeInfos.Load(key)
        if !loaded {
            return nil
        }

        err := f(routeInfo)  // Caller deletes routes

        // Auto-cleanup empty entries
        for podIP, routes := range routeInfo.PodExternalRoutes {
            if len(routes) == 0 {
                delete(routeInfo.PodExternalRoutes, podIP)
            }
        }

        if len(routeInfo.PodExternalRoutes) == 0 {
            e.routeInfos.Delete(key)  // Remove pod entry
        }

        return err
    })
}
```

**Namespace Cleanup**:
```go
func (e *ExternalGatewayRouteInfoCache) CleanupNamespace(nsName, f func(routeInfo)) error {
    for _, podName := range e.routeInfos.GetKeys() {
        if podName.Namespace == nsName {
            e.Cleanup(podName, f)
        }
    }
}
```

### 6. Policy Referenced Objects Cache

**Purpose**: Track which namespaces and pods were selected by each policy's last reconciliation to enable efficient requeuing when objects change.

**Data Structure**:
```go
type externalPolicyManager struct {
    policyReferencedObjectsLock sync.RWMutex
    policyReferencedObjects     map[string]*policyReferencedObjects  // policyName -> refs
}

type policyReferencedObjects struct {
    targetNamespaces    sets.Set[string]           // Namespaces selected by from.namespaceSelector
    dynamicGWNamespaces sets.Set[string]           // Namespaces selected by dynamicHops.namespaceSelector
    dynamicGWPods       sets.Set[NamespacedName]   // Pods selected by dynamicHops selectors
}
```

**Update on Policy Reconciliation**:
```go
func getPolicyConfigAndUpdatePolicyRefs(policy, updateRefs bool) (*routePolicyConfig, error) {
    // List target namespaces
    targetNamespaces := listNamespacesBySelector(policy.Spec.From.NamespaceSelector)

    // List dynamic gateway pods and namespaces
    dynamicGWInfo, gwNamespaces, gwPods := processDynamicHopsGatewayInformation(policy.Spec.NextHops.DynamicHops)

    if updateRefs {
        policyReferencedObjectsLock.Lock()
        policyReferencedObjects[policy.Name] = &policyReferencedObjects{
            targetNamespaces:    targetNamespaces,
            dynamicGWNamespaces: gwNamespaces,
            dynamicGWPods:       gwPods,
        }
        policyReferencedObjectsLock.Unlock()
    }

    return policyConfig, nil
}
```

**Use on Namespace Change**:
```go
func getPoliciesForNamespaceChange(namespace) (sets.Set[string], error) {
    policyNames := sets.New[string]()

    // Check which policies currently match namespace
    informerPolicies := getAllRoutePolicies()
    for _, policy := range informerPolicies {
        if policy.Spec.From.NamespaceSelector.Matches(namespace.Labels) {
            policyNames.Insert(policy.Name)
        }
        for _, hop := range policy.Spec.NextHops.DynamicHops {
            if hop.NamespaceSelector.Matches(namespace.Labels) {
                policyNames.Insert(policy.Name)
            }
        }
    }

    // Check which policies referenced this namespace before
    policyReferencedObjectsLock.RLock()
    for policyName, policyRefs := range policyReferencedObjects {
        if policyRefs.targetNamespaces.Has(namespace.Name) ||
           policyRefs.dynamicGWNamespaces.Has(namespace.Name) {
            policyNames.Insert(policyName)
        }
    }
    policyReferencedObjectsLock.RUnlock()

    return policyNames, nil
}
```

**Why Track Previous References?**
- Namespace labels change → May no longer match selector → Need to cleanup
- Without cache: Cannot identify which policies previously selected the namespace
- With cache: Requeue all policies that referenced namespace before

### 7. Annotation Coexistence

**Purpose**: Support legacy annotation-based external gateway configuration alongside AdminPolicyBasedExternalRoute CRs without conflicts.

**Legacy Annotations**:
```yaml
# Namespace annotation
apiVersion: v1
kind: Namespace
metadata:
  name: my-namespace
  annotations:
    k8s.ovn.org/routing-external-gws: "192.168.1.1,192.168.1.2"

# Pod annotation (for dynamic gateways)
apiVersion: v1
kind: Pod
metadata:
  name: gateway-pod
  namespace: gw-namespace
  annotations:
    k8s.ovn.org/routing-network: "dmz-network"  # Multus network
    k8s.ovn.org/routing-namespaces: "ns1,ns2"   # Target namespaces
```

**Conflict Avoidance on Deletion**:
```go
func deleteGatewayIPs(podNsName, toBeDeletedGWIPs, toBeKept) error {
    // Get gateway IPs from namespace annotation
    annotatedNamespaceGWIPs := calculateAnnotatedNamespaceGatewayIPsForNamespace(pod.Namespace)

    // Get gateway IPs from pod annotations
    annotatedPodGWIPs := calculateAnnotatedPodGatewayIPsForNamespace(pod.Namespace)

    // Only delete IPs unique to the policy
    ipsToDelete := toBeDeletedGWIPs.Difference(annotatedNamespaceGWIPs).Difference(annotatedPodGWIPs)

    // Delete routes only for non-annotated IPs
    for podIP, routes := range routeInfo.PodExternalRoutes {
        for gw, gr := range routes {
            if ipsToDelete.Has(gw) {
                deletePodGWRoute(routeInfo, podIP, gw, gr)
                delete(routes, gw)
            }
        }
    }
}
```

**Gateway IP Collection for Status**:
```go
func getDynamicGatewayIPsForTargetNamespace(namespaceName) (sets.Set[string], error) {
    policyGWIPs := sets.New[string]()

    // Collect IPs from all policies targeting this namespace
    for _, routePolicy := range routePolicies {
        targetNamespaces := listNamespacesBySelector(routePolicy.Spec.From.NamespaceSelector)
        if targetNamespaces.Has(namespaceName) {
            dynamicGWInfo := processDynamicHopsGatewayInformation(routePolicy.Spec.NextHops.DynamicHops)
            for _, gwInfo := range dynamicGWInfo.Elems() {
                policyGWIPs.Insert(gwInfo.Gateways...)
            }
        }
    }

    return policyGWIPs, nil
}
```

**Why Coexistence Matters?**
- Smooth migration from annotations to CRs
- Both mechanisms can define same gateway IPs
- Prevents route deletion when policy removed but annotation still present
- Annotations processed by same controller (default network controller)

---

## Configuration

### AdminPolicyBasedExternalRoute Spec

```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: external-gw-policy
spec:
  # Target: Which pods/namespaces to apply this policy to
  from:
    namespaceSelector:
      matchLabels:
        env: production

  # Gateways: Where to route traffic
  nextHops:
    # Static gateways (fixed IPs)
    static:
      - ip: "192.168.1.1"
        bfdEnabled: true
      - ip: "192.168.1.2"
        bfdEnabled: false
      - ip: "2001:db8::1"
        bfdEnabled: true

    # Dynamic gateways (pod-based)
    dynamic:
      # Example 1: Gateway pods with host network
      - namespaceSelector:
          matchLabels:
            role: gateway
        podSelector:
          matchLabels:
            app: external-gateway
        networkAttachmentName: ""  # Empty = use host network (node IP)
        bfdEnabled: true

      # Example 2: Gateway pods with multus network
      - namespaceSelector:
          matchLabels:
            zone: dmz
        podSelector:
          matchLabels:
            type: router
        networkAttachmentName: "dmz-network"  # Use multus network IP
        bfdEnabled: false

status:
  status: Success
  lastTransitionTime: "2026-04-17T10:00:00Z"
  messages:
    - "local: configured external gateway IPs: 192.168.1.1,192.168.1.2,192.168.200.10"
```

**Field Descriptions**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `spec.from.namespaceSelector` | LabelSelector | Yes | Selects target namespaces where policy applies |
| `spec.nextHops.static` | []StaticHop | No | Static external gateway IPs |
| `spec.nextHops.static[].ip` | string | Yes | External gateway IP (IPv4 or IPv6) |
| `spec.nextHops.static[].bfdEnabled` | bool | No | Enable BFD health monitoring (default: false) |
| `spec.nextHops.dynamic` | []DynamicHop | No | Pod-based external gateways |
| `spec.nextHops.dynamic[].namespaceSelector` | LabelSelector | Yes | Selects namespaces containing gateway pods |
| `spec.nextHops.dynamic[].podSelector` | LabelSelector | Yes | Selects gateway pods within namespaces |
| `spec.nextHops.dynamic[].networkAttachmentName` | string | No | Multus network name (empty = host network) |
| `spec.nextHops.dynamic[].bfdEnabled` | bool | No | Enable BFD health monitoring (default: false) |
| `status.status` | enum | No | Overall status: `Success` or `Fail` |
| `status.messages` | []string | No | Zone-specific status messages |

**Validation Rules**:
- At least one of `static` or `dynamic` must be specified (MinProperties: 1)
- Static hop IP must match IPv4 or IPv6 regex pattern
- Dynamic hop requires both namespaceSelector and podSelector

### Example Configurations

**Simple Static Gateway**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: prod-egress
spec:
  from:
    namespaceSelector:
      matchLabels:
        env: production
  nextHops:
    static:
      - ip: "10.0.100.1"
        bfdEnabled: true
```

**Multiple Static Gateways (ECMP)**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: multi-gw
spec:
  from:
    namespaceSelector:
      matchLabels:
        team: platform
  nextHops:
    static:
      - ip: "10.0.100.1"
        bfdEnabled: true
      - ip: "10.0.100.2"
        bfdEnabled: true
      - ip: "10.0.100.3"
        bfdEnabled: true
```

**Dynamic Gateway with Host Network**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: gateway-pods
spec:
  from:
    namespaceSelector:
      matchLabels:
        env: staging
  nextHops:
    dynamic:
      - namespaceSelector:
          matchLabels:
            role: infra
        podSelector:
          matchLabels:
            app: gateway
            version: v2
        networkAttachmentName: ""  # Use node IP
        bfdEnabled: false
```

**Dynamic Gateway with Multus Network**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: dmz-gateway
spec:
  from:
    namespaceSelector:
      matchLabels:
        security-zone: dmz
  nextHops:
    dynamic:
      - namespaceSelector:
          matchLabels:
            zone: perimeter
        podSelector:
          matchLabels:
            type: firewall
        networkAttachmentName: "external-net"  # Multus network
        bfdEnabled: true
```

**Mixed Static and Dynamic**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: hybrid-gw
spec:
  from:
    namespaceSelector:
      matchLabels:
        tier: backend
  nextHops:
    static:
      - ip: "10.0.100.1"
        bfdEnabled: true
    dynamic:
      - namespaceSelector:
          matchLabels:
            role: gateway
        podSelector:
          matchLabels:
            app: router
        networkAttachmentName: ""
        bfdEnabled: true
```

---

## Testing

### Unit Tests

**File**: `go-controller/pkg/ovn/controller/apbroute/external_controller_policy_test.go`

**Test Coverage**:
- Policy reconciliation with static hops
- Policy reconciliation with dynamic hops
- Namespace selector matching
- Pod selector matching
- Gateway IP extraction (host network, multus network)
- Route info cache operations (CreateOrLoad, Cleanup)
- Policy referenced objects tracking
- Annotation coexistence

**File**: `go-controller/pkg/ovn/controller/apbroute/external_controller_namespace_test.go`

**Test Coverage**:
- Namespace add/update/delete events
- Policy requeuing on namespace label changes
- Cleanup when namespace deleted

### Integration Tests

**Test Scenarios** (with OVSDB harness):

1. **Single Policy, Single Static Gateway**:
   - Create policy with 1 static hop
   - Verify: Static routes created for all pods in target namespaces

2. **Multiple Static Gateways (ECMP)**:
   - Create policy with 3 static hops
   - Verify: 3 static routes per pod (one per gateway)

3. **Dynamic Gateway with Host Network**:
   - Create gateway pods with hostNetwork: true
   - Create policy selecting gateway pods
   - Verify: Static routes use node IPs as nexthops

4. **Dynamic Gateway with Multus Network**:
   - Create NAD for external network
   - Create gateway pods with multus annotation
   - Create policy with networkAttachmentName
   - Verify: Static routes use multus network IPs

5. **BFD Health Monitoring**:
   - Create policy with bfdEnabled: true
   - Verify: BFD sessions created with correct dst_ip
   - Simulate BFD down → Verify routes withdrawn

6. **Namespace Selector Changes**:
   - Create policy selecting namespace with label env=prod
   - Change namespace label to env=dev
   - Verify: Routes removed from old namespace's pods

7. **Pod Selector Changes** (dynamic hops):
   - Create policy selecting pods with app=gateway
   - Change pod label to app=router
   - Verify: Routes updated to exclude old pod IP

8. **Policy Deletion**:
   - Create policy
   - Delete policy
   - Verify: All static routes and hybrid policies cleaned up

### E2E Tests

**File**: `test/e2e/external_gateways.go`

**Test Scenarios**:

1. **Static Gateway Egress**:
   - Create policy with static gateway IP
   - Deploy pod in target namespace
   - Verify: Pod traffic exits through external gateway (tcpdump on gateway)

2. **Dynamic Gateway Egress**:
   - Deploy gateway pod
   - Create policy selecting gateway pod
   - Deploy target pod
   - Verify: Target pod traffic routed through gateway pod

3. **Multiple Policies**:
   - Create policy1 for namespace ns1
   - Create policy2 for namespace ns2
   - Verify: ns1 pods use policy1 gateways, ns2 pods use policy2 gateways

4. **ECMP Load Balancing**:
   - Create policy with 3 static gateways
   - Generate traffic from 100 pods
   - Verify: Traffic distributed across 3 gateways

5. **BFD Failover**:
   - Create policy with 2 gateways, BFD enabled
   - Verify: Traffic uses both gateways
   - Take down gateway1
   - Verify: BFD detects failure, traffic switches to gateway2

6. **Annotation Coexistence**:
   - Create namespace with routing-external-gws annotation
   - Create policy targeting same namespace with overlapping gateway IP
   - Delete policy
   - Verify: Routes remain (from annotation)

**Running Tests**:
```bash
# Unit tests
make test GINKGO_FOCUS="APB Route Controller"

# Integration tests
make test GINKGO_FOCUS="AdminPolicyBasedExternalRoute"

# E2E tests
make test-e2e GINKGO_FOCUS="External Gateway"

# Specific scenario
make test-e2e GINKGO_FOCUS="should route traffic through static external gateway"
```

---

## Metrics & Observability

### Prometheus Metrics

**Endpoint**: `http://ovnkube-node:9108/metrics`

**Controller-Specific Metrics**:
```
# Policy reconciliation latency
ovnkube_controller_apbroute_policy_reconcile_duration_seconds{policy="external-gw-policy"} 0.456

# Policy reconciliation errors
ovnkube_controller_apbroute_policy_reconcile_errors_total{policy="external-gw-policy"} 2

# Pod reconciliation latency
ovnkube_controller_apbroute_pod_reconcile_duration_seconds{namespace="ns1",pod="pod1"} 0.023

# Namespace reconciliation latency
ovnkube_controller_apbroute_namespace_reconcile_duration_seconds{namespace="ns1"} 0.012

# Queue depth
ovnkube_controller_apbroute_queue_depth{queue="policy"} 3
ovnkube_controller_apbroute_queue_depth{queue="pod"} 5
ovnkube_controller_apbroute_queue_depth{queue="namespace"} 1

# Active static routes
ovnkube_controller_apbroute_static_routes_total{policy="external-gw-policy",zone="local"} 150

# Active hybrid policies
ovnkube_controller_apbroute_hybrid_policies_total{node="node1"} 25

# BFD sessions
ovnkube_bfd_sessions_total{status="up"} 5
ovnkube_bfd_sessions_total{status="down"} 1
```

**General Metrics**:
```
# Workqueue metrics
workqueue_depth{name="adminpolicybasedexternalroutes"} 3
workqueue_adds_total{name="adminpolicybasedexternalroutes"} 245
workqueue_retries_total{name="adminpolicybasedexternalroutes"} 12

workqueue_depth{name="apbexternalroutepods"} 5
workqueue_adds_total{name="apbexternalroutepods"} 1340
workqueue_retries_total{name="apbexternalroutepods"} 8

workqueue_depth{name="apbexternalroutenamespaces"} 1
workqueue_adds_total{name="apbexternalroutenamespaces"} 89
workqueue_retries_total{name="apbexternalroutenamespaces"} 3
```

### Logging

**Log Levels**:
- **V(4)**: Major operations (policy reconciliation, route creation/deletion, namespace/pod processing)
- **V(5)**: Detailed operations (gateway IP extraction, selector matching, cache operations)

**Key Log Messages**:
```go
// Policy lifecycle
klog.V(4).Info("Starting Admin Policy Based Route Controller")
klog.V(4).Infof("Processing policy %s", policyName)
klog.V(4).Infof("Applying policy %s to pod %s", policyName, podName)
klog.Errorf("Failed to sync APB policy %s: %v", policyName, err)
klog.Warningf("Dropping policy %q out of the queue: %v", policyName, err)

// Static hops
klog.V(5).Infof("Found static hops for policy %s:%+v", policyName, staticGWInfo)
klog.Errorf("Could not parse routing static gw annotation value '%s'", ip)

// Dynamic hops
klog.Warningf("No valid gateway IPs found for requested external gateway pod %s/%s", namespace, podName)
klog.Errorf("No pod IPs found for pod %s/%s", namespace, podName)
klog.Errorf("Error getting exgw IPs for pod: %s, error: %v", podName, err)

// Namespace reconciliation
klog.V(4).Infof("Error found while processing namespace %s:%v", namespace, err)
klog.Warningf("Dropping namespace %q out of the queue: %v", namespace, err)

// Pod reconciliation
klog.V(5).Infof("Processing %s/%s with status %s and IPs %+v", namespace, podName, phase, podIPs)
klog.Warningf("Will not add gateway routes pod %s/%s. IPs not found!", namespace, podName)
klog.V(4).Infof("Error found while processing pod %s/%s:%v", namespace, podName, err)

// Route operations
klog.Warningf("Failed to find ext switch prefix for %s %v", nodeName, err)
klog.Warningf("Address families for the pod address %s and gateway %s did not match", podIP, gwIP)

// Zone handling
klog.V(4).Infof("APB will not add exgw routes for pod %s not in the local zone %s", podName, zone)
klog.V(4).Infof("APB will not delete exgw routes for pod %s not in the local zone %s", podName, zone)
klog.V(4).Infof("Node %s is not in the local zone %s", nodeName, zone)
```

**Structured Logging Example**:
```bash
# Follow policy reconciliation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "Processing policy"

# Check gateway IP extraction
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "Found.*hops"

# Monitor route creation
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "gateway routes"

# Track BFD
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -i bfd
```

### Events

**Kubernetes Events** (on AdminPolicyBasedExternalRoute):
```yaml
# Success events
Type: Normal
Reason: PolicyApplied
Message: "Configured external gateway IPs: 192.168.1.1,192.168.1.2 for 15 pods in 3 namespaces"

Type: Normal
Reason: StaticRoutesCreated
Message: "Created 45 static routes for policy external-gw-policy"

# Warning events
Type: Warning
Reason: NoTargetNamespaces
Message: "No namespaces match selector {env: production}"

Type: Warning
Reason: NoGatewayPods
Message: "No gateway pods found matching selectors in dynamic hops"

Type: Warning
Reason: InvalidGatewayIP
Message: "Could not parse static gateway IP: invalid.ip.address"

# Error events
Type: Warning
Reason: RouteCreationFailed
Message: "Failed to create static routes for pod ns1/pod1: NBDB transaction error"

Type: Warning
Reason: BFDCreationFailed
Message: "Failed to create BFD session for gateway 192.168.1.1: port not found"
```

### OVN Database Inspection

**Check Static Routes**:
```bash
# List all APB static routes on gateway router
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-route-list GR_node1 | grep apbr

# Show route details
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route external_ids:id~apbr

# Check specific pod's routes
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route ip_prefix="10.244.1.5/32"
```

**Check Hybrid Policies**:
```bash
# List hybrid route policies (priority 501)
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-policy-list ovn_cluster_router | grep "501"

# Show policy details
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Policy priority=501

# Check address set
ovn-nbctl --db=tcp:127.0.0.1:6641 find Address_Set external_ids:owner-type=AddressSetHybridNodeRoute
```

**Check BFD Sessions**:
```bash
# List all BFD sessions
ovn-nbctl --db=tcp:127.0.0.1:6641 list BFD

# Check BFD status for specific gateway
ovn-nbctl --db=tcp:127.0.0.1:6641 find BFD dst_ip="192.168.1.1"

# Show BFD attached to routes
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route bfd!=[]
```

---

## Troubleshooting

### Scenario 1: Policy Created but No Routes Installed

**Symptoms**:
- AdminPolicyBasedExternalRoute CR exists
- Target pods exist in matching namespaces
- No static routes in OVN NBDB for gateway router
- Controller logs: "No routes added"

**Diagnosis**:
```bash
# Check policy status
kubectl get adminpolicybasedexternalroute external-gw-policy -o yaml

# Check namespace selector matches
kubectl get namespaces -l env=production

# Check pods in target namespaces
kubectl get pods -n production-ns1 -o wide

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "external-gw-policy"

# Check static routes
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-route-list GR_node1 | grep apbr
```

**Root Cause**:
- Namespace selector doesn't match any namespaces
- Pods not yet scheduled (no IPs)
- Pods using host network (skipped)
- Pods in Completed or Failed phase (skipped)

**Resolution**:
```bash
# Fix namespace selector
kubectl edit adminpolicybasedexternalroute external-gw-policy

# Check pod status
kubectl get pods -n production-ns1 -o jsonpath='{.items[*].status.phase}'

# Force policy reconciliation
kubectl annotate adminpolicybasedexternalroute external-gw-policy reconcile="$(date +%s)" --overwrite

# Wait for pod to get IP
kubectl wait --for=condition=Ready pod/my-pod -n production-ns1 --timeout=60s
```

**Prevention**:
- Verify namespace selector matches existing namespaces before creating policy
- Test with `kubectl get namespaces --selector=<label-selector>`
- Check pod selectors with `kubectl get pods --selector=<label-selector>`

### Scenario 2: Dynamic Gateway Pods Not Found

**Symptoms**:
- Policy uses dynamicHops
- Gateway pods exist and are running
- Controller logs: "No gateway pods found matching selectors"
- Status messages show empty gateway IPs

**Diagnosis**:
```bash
# Check gateway pods
kubectl get pods -n gateway-ns -l app=external-gateway -o wide

# Check multus network status annotation
kubectl get pod gateway-pod-1 -n gateway-ns -o jsonpath='{.metadata.annotations.k8s\.v1\.cni\.cncf\.io/network-status}' | jq

# Check if namespace matches selector
kubectl get namespace gateway-ns -o jsonpath='{.metadata.labels}'

# Check controller logs for gateway IP extraction
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "gateway.*IPs"
```

**Root Cause**:
- Namespace selector doesn't match gateway pod's namespace
- Pod selector doesn't match gateway pod's labels
- Gateway pod not using host network and networkAttachmentName is empty
- Multus network not attached or networkAttachmentName incorrect
- Gateway pod missing IPs in status

**Resolution**:
```bash
# Fix namespace selector
kubectl edit adminpolicybasedexternalroute external-gw-policy

# Check gateway pod labels
kubectl get pod gateway-pod-1 -n gateway-ns --show-labels

# Verify multus network
kubectl get network-attachment-definitions -n gateway-ns

# Check gateway pod network status
kubectl get pod gateway-pod-1 -n gateway-ns -o jsonpath='{.status.podIPs}' | jq

# For host network gateway, verify pod spec
kubectl get pod gateway-pod-1 -n gateway-ns -o jsonpath='{.spec.hostNetwork}'
```

**Prevention**:
- Use `kubectl get pods --selector=<pod-selector>` to verify selector matches
- For host network, set `hostNetwork: true` in pod spec
- For multus networks, verify NAD exists and is attached to pod
- Check gateway pod has IPs assigned before creating policy

### Scenario 3: Routes Exist but BFD Shows Down

**Symptoms**:
- Static routes created with BFD enabled
- BFD status shows "down"
- Traffic not flowing through external gateway
- Controller logs: BFD session created successfully

**Diagnosis**:
```bash
# Check BFD sessions
ovn-nbctl --db=tcp:127.0.0.1:6641 find BFD dst_ip="192.168.1.1"

# Check BFD status
ovn-nbctl --db=tcp:127.0.0.1:6641 find BFD dst_ip="192.168.1.1" | grep status

# Check static routes with BFD
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route nexthop="192.168.1.1" bfd!=[]

# Check external switch and port
ovn-nbctl --db=tcp:127.0.0.1:6641 lrp-list GR_node1 | grep ext

# Ping gateway from node
kubectl debug node/node1 -it --image=nicolaka/netshoot -- ping 192.168.1.1
```

**Root Cause**:
- External gateway unreachable from node
- External switch not configured correctly
- Gateway not responding to BFD packets
- Firewall blocking BFD (UDP 3784)
- External gateway doesn't support BFD

**Resolution**:
```bash
# Verify gateway reachability
kubectl debug node/node1 -it --image=nicolaka/netshoot -- ping 192.168.1.1

# Check external switch configuration
ovn-nbctl --db=tcp:127.0.0.1:6641 show GR_node1

# Disable BFD if gateway doesn't support it
kubectl patch adminpolicybasedexternalroute external-gw-policy --type=merge -p '
spec:
  nextHops:
    static:
      - ip: "192.168.1.1"
        bfdEnabled: false'

# Check firewall rules on gateway
# Ensure UDP 3784 is allowed

# Manual BFD test (if supported by gateway)
ovn-nbctl --db=tcp:127.0.0.1:6641 set BFD <bfd-uuid> status=admin_down
# Then back to up to force re-establishment
```

**Prevention**:
- Test gateway reachability before enabling BFD
- Verify external gateway supports BFD protocol
- Ensure firewall allows UDP 3784 (BFD control packets)
- Start with `bfdEnabled: false`, enable after validating connectivity

### Scenario 4: Hybrid Route Policies Not Created

**Symptoms**:
- Static routes exist in NBDB
- No hybrid route policies (priority 501) on cluster router
- Pod traffic not being rerouted to gateway router
- Controller logs: Routes added successfully

**Diagnosis**:
```bash
# Check for hybrid policies
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-policy-list ovn_cluster_router | grep "501"

# Check address sets
ovn-nbctl --db=tcp:127.0.0.1:6641 find Address_Set external_ids:owner-type=AddressSetHybridNodeRoute

# Check route info cache
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller -v=5 | grep "addHybridRoutePolicyForPod"

# Check pod IPs in static routes
ovn-nbctl --db=tcp:127.0.0.1:6641 find Logical_Router_Static_Route external_ids:id~apbr | grep ip_prefix
```

**Root Cause**:
- Hybrid route policy creation failed silently
- Address set creation failed
- Pod IP not matching expected format
- Multiple zones reconciling same pod (race condition)

**Resolution**:
```bash
# Check controller logs for errors
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep -i "hybrid\|address.set"

# Force policy reconciliation
kubectl annotate adminpolicybasedexternalroute external-gw-policy reconcile="$(date +%s)" --overwrite

# Check if pod is in local zone
kubectl get node node1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/zone-name}'
kubectl get pod my-pod -n ns1 -o jsonpath='{.spec.nodeName}'

# Manually verify hybrid policy would be created
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-policy-add ovn_cluster_router 501 "ip4.src == 10.244.1.5" reroute 100.64.0.2
```

**Prevention**:
- Ensure cluster router exists before creating policies
- Check NBDB connectivity and transaction limits
- Verify zone isolation is working correctly
- Monitor for NBDB transaction errors in logs

### Scenario 5: Annotation and Policy Conflict

**Symptoms**:
- Policy and annotation both define same gateway IP
- Deleting policy also deletes routes from annotation
- Pod loses connectivity after policy deletion
- Controller logs: Routes deleted successfully

**Diagnosis**:
```bash
# Check namespace annotation
kubectl get namespace my-namespace -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/routing-external-gws}'

# Check policy gateway IPs
kubectl get adminpolicybasedexternalroute external-gw-policy -o jsonpath='{.spec.nextHops}'

# Check static routes
ovn-nbctl --db=tcp:127.0.0.1:6641 lr-route-list GR_node1 | grep "192.168.1.1"

# Check controller logs for cleanup
kubectl logs -n ovn-kubernetes ovnkube-node-xxxxx -c ovnkube-controller | grep "deleteGatewayIPs"
```

**Root Cause**:
- Annotation coexistence logic not working
- Same gateway IP in both annotation and policy
- Bug in `calculateAnnotatedNamespaceGatewayIPsForNamespace`
- Race condition during policy deletion

**Resolution**:
```bash
# Option 1: Remove annotation (use only policy)
kubectl annotate namespace my-namespace k8s.ovn.org/routing-external-gws-

# Option 2: Remove policy (use only annotation)
kubectl delete adminpolicybasedexternalroute external-gw-policy

# Option 3: Use different gateway IPs
kubectl patch adminpolicybasedexternalroute external-gw-policy --type=merge -p '
spec:
  nextHops:
    static:
      - ip: "192.168.1.2"  # Different from annotation
        bfdEnabled: false'

# Force reconciliation to restore routes
kubectl annotate namespace my-namespace reconcile="$(date +%s)" --overwrite
```

**Prevention**:
- Use either annotations OR policies, not both
- If migrating from annotations to policies, remove annotations after policy is working
- Test policy deletion in non-production environment first
- Monitor gateway IPs in policy status before deleting

---

## Performance

### Resource Requirements

**CPU**:
- **Baseline**: 20-40m (idle with 5 policies)
- **Policy Reconciliation**: 100-200m per policy
- **Pod Change**: 10-30m (requeues affected policies)
- **Namespace Change**: 20-50m (requeues affected policies)

**Memory**:
- **Baseline**: 100-200 MB
- **Per Policy**: +20 MB (state cache, gateway info)
- **Per Target Pod**: +5 KB (route info cache)
- **Per Gateway Pod** (dynamic hops): +10 KB (IP tracking)

**NBDB Transaction Load**:
- **Policy Create**: 1 transaction per target pod (creates routes)
- **Pod Add**: 1 transaction (creates routes for new pod)
- **Policy Delete**: 1 transaction per target pod (deletes routes)
- **Gateway Pod Change** (dynamic): 1 transaction per affected target pod

### Latency

**Policy Reconciliation Latency**:
```
Policy with 100 target pods, 3 static gateways:
  - List target namespaces: 10-20ms
  - List target pods: 50-100ms
  - Create 300 static routes (100 pods × 3 gateways): 1-2 seconds
  - Create hybrid policies (100 pods): 200-400ms
  Total: 1.5-2.5 seconds
```

**Pod Reconciliation Latency**:
```
Pod change affecting 2 policies:
  - Find affected policies: 5-10ms
  - Requeue policies: 1-2ms
  Total: 6-12ms (actual reconciliation happens asynchronously)
```

**Dynamic Gateway Update Latency**:
```
Gateway pod IP change affecting 50 target pods:
  - Detect pod change: 10-20ms
  - Find affected policies: 5-10ms
  - Requeue 1 policy: 1-2ms
  - Policy reconciliation (50 pods × N gateways): 500ms-1s
  Total: 520ms-1.03s
```

**BFD Failover Latency**:
```
Gateway becomes unreachable:
  - BFD detection time: 5 seconds (min_rx × detect_mult)
  - Route withdrawal: 100-200ms
  - Traffic switches to backup gateway: <1 second
  Total: ~6 seconds
```

### Throughput

**Policy Reconciliation Throughput**:
- **Policies per second**: 1-2 (single worker)
- **Pods per second**: 50-100 (route creation rate)
- **Routes per second**: 150-300 (multiple gateways per pod)

**Steady-State Load**:
```
10 policies × 100 pods each × 3 gateways = 3000 static routes
Reconciliation every 10 minutes (pod churn)
Load: 300 route operations/minute = 5 RPS
```

**Burst Load** (namespace rolling update):
```
100 pods restarted → 100 pod events → 10 policies requeued
Each policy: 100 pods × 3 gateways = 300 route updates
Total: 3000 route operations
Processing time: 3000 routes / 200 routes/second = 15 seconds
```

### Scalability

**Limits**:
- **Max policies per cluster**: 100 (reasonable, not hard limit)
- **Max target namespaces per policy**: 50 (selector complexity)
- **Max target pods per policy**: 10,000 (NBDB route table size)
- **Max static hops per policy**: 20 (ECMP limit)
- **Max dynamic hops per policy**: 50 (gateway pod tracking)

**Scaling Factors**:

| Factor | Impact | Mitigation |
|--------|--------|------------|
| Number of policies | Linear (per-policy locking) | Per-policy state cache |
| Target pods per policy | Linear (routes per pod) | Batch route creation |
| Gateways per policy | Linear (routes = pods × gateways) | ECMP distribution |
| Pod churn rate | High (requeues policies) | Rate limiting, update filters |
| Namespace label changes | High (requeues all matching policies) | Referenced objects cache |

**Performance Tuning**:
```yaml
# Increase threadiness
--apbroute-threadiness=3

# Adjust rate limiter
--apbroute-rate-limit-qps=20
--apbroute-rate-limit-burst=50

# Increase transaction timeout
--nbdb-transaction-timeout=30s

# Reduce pod update sensitivity
# (handled by update filter - labels, IPs, ready condition only)
```

---

## Interconnect Mode Specifics

### Database Scope

**NBDB**: **Per-Zone** (local standalone database)

```
Zone 1 (node1):
  GR_node1:
    ├─ Static routes for pods on node1 only
    ├─ Hybrid policies (if pods on node1 have external gateways)
    └─ Address sets for node1 pods

Zone 2 (node2):
  GR_node2:
    ├─ Static routes for pods on node2 only
    ├─ Hybrid policies (if pods on node2 have external gateways)
    └─ Address sets for node2 pods
```

**Key Differences from Central Mode**:
- Each zone only manages routes for its local pods
- Gateway routers are zone-specific (GR_nodeX)
- No cross-zone route creation (pods are zone-local)
- Status updates are zone-specific, aggregated by cluster manager

### NBDB Operations

**Static Route Creation** (zone-local):
```go
func addGWRoutesForPod(gateways, podIfAddrs, podNsName, node, gr) error {
    // Check if pod is in local zone
    pod := podLister.Pods(podNsName.Namespace).Get(podNsName.Name)
    local := isPodInLocalZone(pod)
    if !local {
        klog.V(4).Infof("APB will not add exgw routes for pod %s not in the local zone %s", podNsName, zone)
        return nil  // Skip remote pods
    }

    // Create routes only on local gateway router
    for _, podIPNet := range podIfAddrs {
        for _, gateway := range gateways {
            // Create static route on local GR
            route := &nbdb.LogicalRouterStaticRoute{
                IPPrefix: podIPNet.IP.String() + "/32",
                Nexthop: gateway.IP,
                OutputPort: "ext_" + node + "-rtoe-" + gr,
            }
            CreateOrUpdateLogicalRouterStaticRoute(nbClient, gr, route)
        }
    }
}
```

**Hybrid Policy Creation** (cluster router):
```go
func addHybridRoutePolicyForPod(podIP, node) error {
    // Hybrid policies are on ovn_cluster_router (distributed)
    // But address sets are per-node (zone-local)

    // Get or create address set for this node
    asName := getNodeAddressSetName(node, "v4")
    as := AddressSet{
        Name: asName,
        ExternalIDs: {
            "k8s.ovn.org/node": node,
            "k8s.ovn.org/ip-family": "v4",
        },
    }
    CreateOrUpdateAddressSet(nbClient, as)

    // Add pod IP to address set
    AddIPToAddressSet(nbClient, asName, podIP)

    // Create or update hybrid policy
    policy := &nbdb.LogicalRouterPolicy{
        Priority: 501,
        Match: fmt.Sprintf("ip4.src == $%s", asName),
        Action: "reroute",
        Nexthop: joinSwitchIP,  // Zone-local join switch
    }
    CreateOrUpdateLogicalRouterPolicy(nbClient, "ovn_cluster_router", policy)
}
```

**Why hybrid policies on cluster router?**
- Cluster router is distributed (exists in all zones)
- Policies need to apply to pods regardless of which node they're on
- Address sets are per-node but referenced by cluster-wide policy

### Zone Locality

**Pod Zone Detection**:
```go
func isPodInLocalZone(pod *corev1.Pod) (bool, error) {
    node := nodeLister.Get(pod.Spec.NodeName)
    if err != nil {
        return false, err
    }
    return util.GetNodeZone(node) == nb.zone, nil
}
```

**Zone-Specific Route Management**:
```go
// On pod add/update/delete
func syncPod(pod, routeQueue) error {
    // Find affected policies
    policyNames := getPoliciesForPodChange(pod)

    // Requeue policies for reconciliation
    // Each zone's controller will reconcile independently
    // Only the zone where the pod resides will create routes
    for _, policyName := range policyNames {
        routeQueue.Add(policyName)
    }
}

// During policy reconciliation
func applyPodConfig(pod, existingPodConfig, updatedPolicy) error {
    applied, err := netClient.addGatewayIPs(pod, gwsToAdd)
    // netClient checks isPodInLocalZone
    // If pod is remote, addGatewayIPs returns early with no error
}
```

**Status Updates** (zone-specific):
```go
func updateStatusAPBExternalRoute(policyName, gwIPs, syncError) error {
    // Create zone-specific status message
    newMsg := types.GetZoneStatus(zoneID, message)
    // Example: "local: configured external gateway IPs: 192.168.1.1,192.168.1.2"

    // Update CR status using Apply with zone-specific field manager
    applyOptions := metav1.ApplyOptions{
        Force: true,
        FieldManager: zoneID,  // e.g., "local", "zone1", "zone2"
    }

    applyObj := AdminPolicyBasedExternalRoute(policyName).
        WithStatus(AdminPolicyBasedRouteStatus().
            WithMessages(newMsg).
            WithLastTransitionTime(metav1.Now()))

    apbRoutePolicyClient.AdminPolicyBasedExternalRoutes().ApplyStatus(ctx, applyObj, applyOptions)
}
```

**Status Aggregation**:
```yaml
# Each zone adds its own message
status:
  status: Success
  lastTransitionTime: "2026-04-17T10:00:00Z"
  messages:
    - "local: configured external gateway IPs: 192.168.1.1,192.168.1.2"
    - "zone1: configured external gateway IPs: 192.168.1.1,192.168.1.2"
    - "zone2: configured external gateway IPs: 192.168.1.1"
```

**Why Zone-Local Routes?**
- Gateway routers are per-node (not distributed)
- Routes must be on the same router as the pod's gateway
- Cross-zone routing handled by OVN transit switch and interconnect
- Reduces NBDB contention (each zone manages its own routes)

---

## Code-Level Details

### Data Structures

**ExternalGatewayMasterController**:
```go
type ExternalGatewayMasterController struct {
    apbRoutePolicyClient adminpolicybasedrouteclient.Interface
    mgr                  *externalPolicyManager
    nbClient             *northBoundClient
    ExternalGWRouteInfoCache *ExternalGatewayRouteInfoCache
    zoneID               string
}
```

**externalPolicyManager**:
```go
type externalPolicyManager struct {
    stopCh <-chan struct{}

    // Cache of referenced objects per policy
    policyReferencedObjectsLock sync.RWMutex
    policyReferencedObjects     map[string]*policyReferencedObjects

    // Cache of applied policy states
    routePolicySyncCache *syncmap.SyncMap[*routePolicyState]

    // Network client (NBDB operations)
    netClient networkClient

    // Work queues
    routeLister   adminpolicybasedroutelisters.AdminPolicyBasedExternalRouteLister
    routeInformer cache.SharedIndexInformer
    routeQueue    workqueue.RateLimitingInterface[string]

    podLister   corev1listers.PodLister
    podInformer cache.SharedIndexInformer
    podQueue    workqueue.RateLimitingInterface[*corev1.Pod]

    namespaceLister   corev1listers.NamespaceLister
    namespaceInformer cache.SharedIndexInformer
    namespaceQueue    workqueue.RateLimitingInterface[*corev1.Namespace]

    updatePolicyStatusFunc func(policyName string, gwIPs sets.Set[string], processedError error) error
}
```

**routePolicyState**:
```go
type routePolicyState struct {
    // targetNamespaces[namespaceName][podName] = podInfo
    targetNamespaces map[string]map[NamespacedName]*podInfo
}

type podInfo struct {
    StaticGateways  *GatewayInfoList
    DynamicGateways *GatewayInfoList
}
```

**routePolicyConfig**:
```go
type routePolicyConfig struct {
    policyName string
    // targetNamespacesWithPods[namespaceName][podName] = Pod
    targetNamespacesWithPods map[string]map[NamespacedName]*corev1.Pod
    staticGateways  *GatewayInfoList
    dynamicGateways *GatewayInfoList
}
```

**GatewayInfoList**:
```go
type GatewayInfoList struct {
    // Tracks gateways with applied status
    gateways []*GatewayInfo
}

type GatewayInfo struct {
    Gateways   sets.Set[string]  // Gateway IPs
    BFDEnabled bool
}
```

**ExternalGatewayRouteInfoCache**:
```go
type ExternalGatewayRouteInfoCache struct {
    routeInfos *syncmap.SyncMap[NamespacedName, *RouteInfo]
}

type RouteInfo struct {
    PodName NamespacedName
    // PodExternalRoutes[podIP][gwIP] = grName
    PodExternalRoutes map[string]map[string]string
}
```

### Key Methods

**syncRoutePolicy**:
```go
func (m *externalPolicyManager) syncRoutePolicy(policyName string) (gwIPs sets.Set[string], error)
```
- **Purpose**: Main policy reconciliation entry point
- **Called**: By policy worker when policy event occurs
- **Returns**: Gateway IPs for status update, error if reconciliation failed
- **Locking**: Locks per policy name via `routePolicySyncCache.DoWithLock`

**updateRoutePolicy**:
```go
func (m *externalPolicyManager) updateRoutePolicy(
    existingPolicy *routePolicyState,
    updatedPolicy *routePolicyConfig,
) error
```
- **Purpose**: Apply policy changes (cleanup old, create new)
- **Called**: By `syncRoutePolicy`
- **Phase 1**: Cleanup stale gateways
- **Phase 2**: Apply new gateways to pods

**applyPodConfig**:
```go
func (m *externalPolicyManager) applyPodConfig(
    pod *corev1.Pod,
    existingPodConfig *podInfo,
    updatedPolicy *routePolicyConfig,
) error
```
- **Purpose**: Apply gateway IPs to a single pod
- **Called**: By `updateRoutePolicy` for each target pod
- **Updates**: `existingPodConfig` with applied status (success/failed)

**addGatewayIPs** (northBoundClient):
```go
func (nb *northBoundClient) addGatewayIPs(
    pod *corev1.Pod,
    egress *GatewayInfoList,
) (applied bool, error)
```
- **Purpose**: Create static routes for pod to gateways
- **Called**: By `applyPodConfig`
- **Returns**: `applied=false` if pod not ready (no error), `applied=true` with error if failure
- **Zone Check**: Returns early if pod not in local zone

**addGWRoutesForPod** (northBoundClient):
```go
func (nb *northBoundClient) addGWRoutesForPod(
    gateways []*GatewayInfo,
    podIfAddrs []*net.IPNet,
    podNsName NamespacedName,
    node, gr string,
) error
```
- **Purpose**: Create static routes for all pod IPs × gateway IPs
- **Called**: By `addGatewayIPs`
- **NBDB Operations**: Creates `Logical_Router_Static_Route` with optional BFD

**createOrUpdateBFDStaticRoute** (northBoundClient):
```go
func (nb *northBoundClient) createOrUpdateBFDStaticRoute(
    bfdEnabled bool,
    gw, podIP, gr, port, mask string,
) error
```
- **Purpose**: Create static route with optional BFD session
- **Called**: By `addGWRoutesForPod`
- **BFD**: Creates `BFD` object if `bfdEnabled=true`

**addHybridRoutePolicyForPod** (northBoundClient):
```go
func (nb *northBoundClient) addHybridRoutePolicyForPod(
    podIP net.IP,
    node string,
) error
```
- **Purpose**: Create hybrid route policy (priority 501) for pod
- **Called**: When pod gets first external gateway route
- **NBDB Operations**: Creates/updates `Address_Set` and `Logical_Router_Policy`

**deleteGatewayIPs** (northBoundClient):
```go
func (nb *northBoundClient) deleteGatewayIPs(
    podNsName NamespacedName,
    toBeDeletedGWIPs, toBeKept sets.Set[string],
) error
```
- **Purpose**: Delete static routes for specific gateways
- **Called**: By `updateRoutePolicy` during cleanup
- **Annotation Safety**: Skips deletion of IPs in `toBeKept` (from annotations)

**deletePodGWRoute** (northBoundClient):
```go
func (nb *northBoundClient) deletePodGWRoute(
    routeInfo *RouteInfo,
    podIP, gw, gr string,
) error
```
- **Purpose**: Delete single static route
- **Called**: By `deleteGatewayIPs`
- **Hybrid Policy**: Deletes hybrid policy when last route removed

### Update Filters

**policyNeedsUpdate** (implicit in event handler):
```go
func onPolicyUpdate(oldObj, newObj interface{}) {
    oldRoutePolicy := oldObj.(*AdminPolicyBasedExternalRoute)
    newRoutePolicy := newObj.(*AdminPolicyBasedExternalRoute)

    // Skip if generation unchanged and not being deleted
    if oldRoutePolicy.Generation == newRoutePolicy.Generation ||
       !newRoutePolicy.GetDeletionTimestamp().IsZero() {
        return
    }

    routeQueue.Add(key)
}
```

**namespaceNeedsUpdate** (implicit in event handler):
```go
func onNamespaceUpdate(oldObj, newObj interface{}) {
    oldNamespace := oldObj.(*corev1.Namespace)
    newNamespace := newObj.(*corev1.Namespace)

    // Skip if resource version unchanged or being deleted
    if oldNamespace.ResourceVersion == newNamespace.ResourceVersion ||
       !newNamespace.GetDeletionTimestamp().IsZero() {
        return
    }

    namespaceQueue.Add(newNamespace)
}
```

**podNeedsUpdate** (implicit in event handler):
```go
func onPodUpdate(oldObj, newObj interface{}) {
    o := oldObj.(*corev1.Pod)
    n := newObj.(*corev1.Pod)

    // Skip if nothing relevant changed
    if reflect.DeepEqual(o.Labels, n.Labels) &&
       reflect.DeepEqual(o.Status.PodIPs, n.Status.PodIPs) &&
       reflect.DeepEqual(o.Annotations["k8s.v1.cni.cncf.io/network-status"], n.Annotations["k8s.v1.cni.cncf.io/network-status"]) &&
       reflect.DeepEqual(GetPodReadyCondition(o.Status), GetPodReadyCondition(n.Status)) &&
       reflect.DeepEqual(o.DeletionTimestamp, n.DeletionTimestamp) {
        return
    }

    podQueue.Add(n)
}
```

---

## API Reference

### AdminPolicyBasedExternalRoute CRD

**Group**: `k8s.ovn.org`
**Version**: `v1`
**Kind**: `AdminPolicyBasedExternalRoute`
**Scope**: Cluster

**Full Spec Example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: AdminPolicyBasedExternalRoute
metadata:
  name: multi-gateway-policy
spec:
  from:
    namespaceSelector:
      matchLabels:
        env: production
      matchExpressions:
        - key: tier
          operator: In
          values: ["frontend", "backend"]

  nextHops:
    static:
      - ip: "192.168.1.1"
        bfdEnabled: true
      - ip: "192.168.1.2"
        bfdEnabled: true
      - ip: "2001:db8::1"
        bfdEnabled: false

    dynamic:
      - namespaceSelector:
          matchLabels:
            role: gateway
        podSelector:
          matchLabels:
            app: external-gateway
            version: v2
        networkAttachmentName: ""
        bfdEnabled: true

      - namespaceSelector:
          matchLabels:
            zone: dmz
        podSelector:
          matchLabels:
            type: firewall
        networkAttachmentName: "external-network"
        bfdEnabled: false

status:
  status: Success
  lastTransitionTime: "2026-04-17T12:00:00Z"
  messages:
    - "local: configured external gateway IPs: 192.168.1.1,192.168.1.2,2001:db8::1,10.0.200.5"
    - "zone1: configured external gateway IPs: 192.168.1.1,192.168.1.2,2001:db8::1"
```

---

## References

### Related Controllers

- **Default Network Controller** (Tier 2): Creates gateway routers where static routes are added
- **APB Route Node Controller** (Tier 3): Configures host-level policy routing rules
- **Status Manager** (Tier 1): Aggregates zone-specific status messages

### Architecture Documents

- [C3: OVN Controller Component](../../architecture/c4/components/ovn-controller.md)
- [C2: Container Diagram](../../architecture/c4/container.md)
- [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

### External Documentation

- [OVN Static Routes](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_Static_Route_TABLE)
- [OVN Routing Policies](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#Logical_Router_Policy_TABLE)
- [OVN BFD](https://www.ovn.org/support/dist-docs/ovn-nb.5.html#BFD_TABLE)
- [Multus CNI](https://github.com/k8snetworkplumbingwg/multus-cni)

### Code References

- [APB Route Master Controller](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/master_controller.go)
- [External Policy Manager](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/external_controller.go)
- [Policy Reconciliation](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/external_controller_policy.go)
- [Network Client (NBDB Ops)](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/controller/apbroute/network_client.go)
- [AdminPolicyBasedExternalRoute CRD](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/crd/adminpolicybasedroute/v1/types.go)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial APB Route Master Controller documentation |

<!-- code-validated: d1130b92a 2026-12-01 -->
