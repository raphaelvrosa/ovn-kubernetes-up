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
- **Pod**: `ovnkube-node-*` (both the `ovnkube-controller` container and the node-side conntrack controller run per node in interconnect mode)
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
func (m *externalPolicyManager) onPolicyUpdate(oldObj, newObj interface{}) {
    oldRoutePolicy, ok := oldObj.(*adminpolicybasedrouteapi.AdminPolicyBasedExternalRoute)
    // ...
    newRoutePolicy, ok := newObj.(*adminpolicybasedrouteapi.AdminPolicyBasedExternalRoute)
    // ...

    // Skip if the generation did not change or the policy is being deleted
    // (the delete handler takes care of deletions)
    if oldRoutePolicy.Generation == newRoutePolicy.Generation ||
        !newRoutePolicy.GetDeletionTimestamp().IsZero() {
        return
    }

    key, err := cache.MetaNamespaceKeyFunc(newObj)
    // ...
    m.routeQueue.Add(key)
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
func (m *externalPolicyManager) onNamespaceUpdate(oldObj, newObj interface{}) {
    oldNamespace, ok := oldObj.(*corev1.Namespace)
    // ...
    newNamespace, ok := newObj.(*corev1.Namespace)
    // ...

    // Skip resyncs and namespaces being deleted
    if oldNamespace.ResourceVersion == newNamespace.ResourceVersion || !newNamespace.GetDeletionTimestamp().IsZero() {
        return
    }
    m.namespaceQueue.Add(newNamespace)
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
func (m *externalPolicyManager) onPodUpdate(oldObj, newObj interface{}) {
    o, ok := oldObj.(*corev1.Pod)
    // ...
    n, ok := newObj.(*corev1.Pod)
    // ...

    // if labels AND assigned Pod IPs AND the multus network status annotations AND
    // pod PodReady condition AND deletion timestamp (PodTerminating) are
    // the same, skip processing changes to the pod.
    if reflect.DeepEqual(o.Labels, n.Labels) &&
        reflect.DeepEqual(o.Status.PodIPs, n.Status.PodIPs) &&
        reflect.DeepEqual(o.Annotations[nettypes.NetworkStatusAnnot], n.Annotations[nettypes.NetworkStatusAnnot]) &&
        reflect.DeepEqual(v1pod.GetPodReadyCondition(o.Status), v1pod.GetPodReadyCondition(n.Status)) &&
        reflect.DeepEqual(o.DeletionTimestamp, n.DeletionTimestamp) {
        return
    }
    m.podQueue.Add(n)
}

// onPodAdd additionally skips pods that have neither status.podIPs nor a
// multus network status annotation.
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
    → Gateway pod must be host-networked: use its Status.PodIPs
    → Otherwise the pod is rejected with an error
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
    → If YES: Fail the policy sync with an error (reported in the policy status, retried)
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
  
Update AdminPolicyBasedExternalRoute status (updateStatusAPBExternalRoute):
  → .status.messages gets a per-node message:
    "configured external gateway IPs: <list of IPs>" or the sync error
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
- **Handling**: The whole policy sync fails with an error (no Kubernetes event is recorded). The error is written to the policy status messages and the policy is retried.
  ```go
  // Inside getPolicyConfigAndUpdatePolicyRefs
  for policyName, refObjs := range m.policyReferencedObjects {
      if policyName == policy.Name {
          continue
      }
      if refObjs.targetNamespaces.Intersection(targetNsNames).Len() > 0 {
          return nil, fmt.Errorf("failed to update policy %s: namespaces %v are already affected by another policy: %s",
              policy.Name, refObjs.targetNamespaces.Intersection(targetNsNames).UnsortedList(), policyName)
      }
  }
  ```

---

#### Dynamic Gateway Pods Not Ready
- **Condition**: Gateway pod exists but Ready condition is false or terminating
- **Handling**: Filter out, use only Ready gateways
  ```go
  // Inside getExGwPodIPs
  if util.PodTerminating(gatewayPod) || !v1pod.IsPodReadyConditionTrue(gatewayPod.Status) {
      // ... (logged as a warning)
      return nil, nil // No gateway IPs from this pod
  }
  ```

---

#### Missing Multus Network Attachment
- **Error**: dynamicHop.networkAttachmentName specified but the pod's network status annotation doesn't list it, or no network attachment is given and the gateway pod is not host-networked
- **Handling**: `getExGwPodIPs` returns an error, which fails the policy sync; the error is reported in the policy status and the policy is retried
  ```go
  // Inside getExGwPodIPs
  if networkName != "" {
      return getMultusIPsFromNetworkName(gatewayPod, networkName)
  }
  if gatewayPod.Spec.HostNetwork {
      return getPodIPs(gatewayPod), nil
  }
  return nil, fmt.Errorf("ignoring pod %s as an external gateway candidate. Invalid combination "+
      "of host network: %t and network attachment name: %s", gatewayPod.Name, gatewayPod.Spec.HostNetwork,
      networkName)
  ```

---

### Route Creation Errors

#### Address Family Mismatch
- **Error**: Pod IPv4 but gateway IPv6 (or vice versa)
- **Handling**: Gateways of the other address family are skipped. If no route at all could be added for the pod, an error is returned.
  ```go
  // Inside northBoundClient.addGWRoutesForPod
  gws, err := util.MatchAllIPStringFamily(utilnet.IsIPv6(podIPNet.IP), gateway.Gateways.UnsortedList())
  if err != nil {
      // ... (logged)
      continue // No gateway of the pod IP's family
  }
  ```

---

#### NBDB Transaction Conflict
- **Error**: OVN NBDB transaction fails
- **Handling**: The policy is re-queued with rate limiting (max 15 retries)
  ```go
  // Inside processNextPolicyWorkItem
  gwIPs, err := m.syncRoutePolicy(key)
  // ... (the policy status is updated with the result)
  if err != nil {
      if m.routeQueue.NumRequeues(key) < maxRetries {
          m.routeQueue.AddRateLimited(key)
          return true
      }
      // Max retries exceeded, drop item
      klog.Warningf("Dropping policy %q out of the queue: %v", key, err)
      utilruntime.HandleError(err)
  }
  m.routeQueue.Forget(key)
  return true
  ```

---

### BFD Cleanup Protection

#### Multiple Routes Reference Same BFD
- **Condition**: Deleting a route that shares BFD with other routes
- **Handling**: Only delete BFD if no other routes reference it
  ```go
  // cleanUpBFDEntry checks if the BFD table entry related to the associated
  // gw router / port / gateway ip is referenced by other routing rules, and if
  // not removes the entry to avoid having dangling BFD entries.
  func (nb *northBoundClient) cleanUpBFDEntry(gatewayIP, gatewayRouter, prefix string) error {
      portName := prefix + types.GWRouterToExtSwitchPrefix + gatewayRouter
      p := func(item *nbdb.LogicalRouterStaticRoute) bool {
          if item.OutputPort != nil && *item.OutputPort == portName && item.Nexthop == gatewayIP && item.BFD != nil && *item.BFD != "" {
              return true
          }
          return false
      }
      logicalRouterStaticRoutes, err := libovsdbops.FindLogicalRouterStaticRoutesWithPredicate(nb.nbClient, p)
      // ...
      if len(logicalRouterStaticRoutes) > 0 {
          return nil // Other routes still using it
      }

      bfd := nbdb.BFD{
          LogicalPort: portName,
          DstIP:       gatewayIP,
      }
      err = libovsdbops.DeleteBFDs(nb.nbClient, &bfd)
      // ...
      return nil
  }
  ```

---

### Legacy Annotation Coexistence

#### Gateway IP from Legacy Annotation
- **Condition**: Namespace or pod uses the legacy `k8s.ovn.org/routing-external-gws` style annotations while a policy also targets the namespace
- **Handling**: The APB route controller does not inspect the legacy annotations. Coexistence is handled on the annotation side: the annotation-based logic asks this controller which gateway IPs a policy provides for a namespace and keeps those.
  ```go
  // go-controller/pkg/ovn/controller/apbroute/master_controller.go
  func (c *ExternalGatewayMasterController) GetDynamicGatewayIPsForTargetNamespace(namespaceName string) (sets.Set[string], error) {
      return c.mgr.getDynamicGatewayIPsForTargetNamespace(namespaceName)
  }

  func (c *ExternalGatewayMasterController) GetStaticGatewayIPsForTargetNamespace(namespaceName string) (sets.Set[string], error) {
      return c.mgr.getStaticGatewayIPsForTargetNamespace(namespaceName)
  }
  ```

**Benefit**: Allows gradual migration from annotation-based to CRD-based routing

---

## Code Flow

### Policy Reconciliation

```go
// Policy reconciliation (abbreviated), go-controller/pkg/ovn/controller/apbroute/external_controller_policy.go
// syncRoutePolicy syncs policy with a given name, returns gwIPS to update policy status and error.
// gwIPS == nil if the policy was deleted, and empty if error happened.
func (m *externalPolicyManager) syncRoutePolicy(policyName string) (sets.Set[string], error) {
    var updatedPolicyObj *adminpolicybasedrouteapi.AdminPolicyBasedExternalRoute
    // gwIPs are used to update policy status with the latest applied config
    gwIPs := sets.New[string]()
    // Step 1: Take a lock on the existing policy state
    return gwIPs, m.routePolicySyncCache.DoWithLock(policyName, func(policyName string) error {
        var err error
        // The policy is cluster scoped: the key is the policy name
        updatedPolicyObj, err = m.routeLister.Get(policyName)
        // ...

        // Step 2: Build the latest policy config and update the referenced objects
        var updatedPolicy *routePolicyConfig
        if apierrors.IsNotFound(err) || !updatedPolicyObj.DeletionTimestamp.IsZero() {
            // policy deleted
            updatedPolicy = nil
            m.deletePolicyRefObjects(policyName)
        } else {
            updatedPolicy, err = m.getPolicyConfigAndUpdatePolicyRefs(updatedPolicyObj, true)
            // ...
        }

        // get existing policy state and update routePolicySyncCache
        existingPolicy, found := m.routePolicySyncCache.Load(policyName)
        if !found {
            if updatedPolicy == nil {
                // nothing to do
                return nil
            }
            existingPolicy = newRoutePolicyState()
            m.routePolicySyncCache.Store(policyName, existingPolicy)
        }

        // Step 3: Apply the latest config on top of the existing state
        err = m.updateRoutePolicy(existingPolicy, updatedPolicy)
        // ...

        // Step 4: Return the applied gateway IPs, or drop the state of a deleted policy
        if updatedPolicy == nil {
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

`getPolicyConfigAndUpdatePolicyRefs` builds the `routePolicyConfig`:

1. `processStaticHopsGatewayInformation` parses the static hop IPs.
2. With `policyReferencedObjectsLock` held, `processDynamicHopsGatewayInformation` lists the gateway namespaces and pods of every dynamic hop and collects their gateway IPs with `getExGwPodIPs`.
3. The target namespaces of `spec.from.namespaceSelector` are listed together with all their pods, ignoring completed pods, host networked pods, unscheduled pods and pods without a status IP.
4. The sync fails if any target namespace is already targeted by another policy.
5. The referenced target namespaces, gateway namespaces and gateway pods are stored in `policyReferencedObjects`, which the namespace and pod handlers use to find affected policies.

`updateRoutePolicy` first removes, per target pod, the gateways that are no longer wanted (`m.netClient.deleteGatewayIPs`) and then applies the missing ones with `applyPodConfig` (`m.netClient.addGatewayIPs`). The state of every gateway, including a failed status, is recorded in the `routePolicyState` so that failed operations are retried on the next sync.

The policy status is not written by `syncRoutePolicy`. The policy worker passes the returned gateway IPs and error to `updatePolicyStatusFunc`, which in ovnkube-controller is `ExternalGatewayMasterController.updateStatusAPBExternalRoute` (server-side apply of a per-node status message).

In ovnkube-controller, `netClient` is the `northBoundClient`, which only programs pods on its own node:

```go
// handles adding all routes to gateways for a pod on a specific GR
func (nb *northBoundClient) addGWRoutesForPod(gateways []*gateway_info.GatewayInfo, podIfAddrs []*net.IPNet, podNsName ktypes.NamespacedName, node, gr string) error {
    pod, err := nb.podLister.Pods(podNsName.Namespace).Get(podNsName.Name)
    // ...
    if !nb.isLocalPod(pod) {
        return nil
    }

    routesAdded := 0
    portPrefix, err := nb.extSwitchPrefix(node)
    // ...
    port := portPrefix + types.GWRouterToExtSwitchPrefix + gr
    return nb.externalGatewayRouteInfo.CreateOrLoad(podNsName, func(routeInfo *RouteInfo) error {
        for _, podIPNet := range podIfAddrs {
            for _, gateway := range gateways {
                // validate the ip and gateway belong to the same address family
                gws, err := util.MatchAllIPStringFamily(utilnet.IsIPv6(podIPNet.IP), gateway.Gateways.UnsortedList())
                // ... (skip the gateway on mismatch)
                podIP := podIPNet.IP.String()
                for _, gw := range gws {
                    // if route was already programmed, skip it
                    if foundGR, ok := routeInfo.PodExternalRoutes[podIP][gw]; ok && foundGR == gr {
                        routesAdded++
                        continue
                    }
                    mask := util.GetIPFullMaskString(podIP)
                    if err := nb.createOrUpdateBFDStaticRoute(gateway.BFDEnabled, gw, podIP, gr, port, mask); err != nil {
                        return err
                    }
                    // ... (record the route in routeInfo.PodExternalRoutes)
                    routesAdded++
                    if len(routeInfo.PodExternalRoutes[podIP]) == 1 {
                        if err := nb.addHybridRoutePolicyForPod(podIPNet.IP, node); err != nil {
                            return err
                        }
                    }
                }
            }
        }
        // if no routes are added return an error
        // ...
        return nil
    })
}

// Create static route with BFD
func (nb *northBoundClient) createOrUpdateBFDStaticRoute(bfdEnabled bool, gw string, podIP, gr, port, mask string) error {
    lrsr := nbdb.LogicalRouterStaticRoute{
        Policy: &nbdb.LogicalRouterStaticRoutePolicySrcIP,
        Options: map[string]string{
            "ecmp_symmetric_reply": "true",
        },
        Nexthop:    gw,
        IPPrefix:   podIP + mask,
        OutputPort: &port,
    }

    ops := []ovsdb.Operation{}
    var err error
    // Add BFD if enabled
    if bfdEnabled {
        bfd := nbdb.BFD{
            DstIP:       gw,
            LogicalPort: port,
        }
        ops, err = libovsdbops.CreateOrUpdateBFDOps(nb.nbClient, ops, &bfd)
        // ...
        lrsr.BFD = &bfd.UUID
    }

    // p matches an existing route with the same prefix, next hop, output port and policy
    // ...
    ops, err = libovsdbops.CreateOrUpdateLogicalRouterStaticRoutesWithPredicateOps(nb.nbClient, ops, gr, &lrsr, p,
        &lrsr.Options)
    // ...

    _, err = libovsdbops.TransactAndCheck(nb.nbClient, ops)
    // ...
    return nil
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
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-controller | grep "syncRoutePolicy.*<policy>"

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
kubectl get apbr -o yaml | grep -B 2 -A 5 "already affected by another policy"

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
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-controller | grep "gateway.*<gateway-pod>"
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
kubectl logs -n ovn-kubernetes ovnkube-node-<xxx> -c ovnkube-controller | grep "Pod informer.*watch"

# Restart controller (last resort)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<xxx>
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
kubectl delete pod -n ovn-kubernetes ovnkube-node-<xxx>

# Verify NAT rules removed
ovn-nbctl --no-leader-only lr-nat-list GR_<node> | grep <pod-ip>
```

---

## Metrics

**Endpoint**: `:9109/metrics` (ovnkube-controller metrics server)

### APBRoute Controller Metrics

Currently, no dedicated Prometheus metrics exposed. Observability via:

1. **Logs**: Structured logging with V(5) for reconciliation details
2. **Policy Status**: `.status.messages` holds one message per node with the configured gateway IPs or the sync error (policy conflicts, gateway errors)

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

<!-- code-validated: d1130b92a 2026-12-01 -->
