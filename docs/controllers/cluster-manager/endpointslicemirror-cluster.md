# EndpointSlice Mirror Cluster Controller

> **Status**: Complete
> **Last Updated**: 2026-04-16
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## ⚠️ Architecture Note

This controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. Do NOT document Central Mode behavior.

---

## Overview

**Purpose**: Mirrors default EndpointSlices into user-defined network (UDN) EndpointSlices with pod IPs from the primary UDN network, enabling service discovery across network boundaries for namespaces using primary UDNs.

**Deployment**:
- **Component**: ovnkube-cluster-manager
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide
- **Feature Flag**: Enabled when `enable-multi-network=true` AND `enable-network-segmentation=true`

**API Version**: discovery.k8s.io/v1 (EndpointSlice)

**Source Files**:
- Primary: `go-controller/pkg/clustermanager/endpointslicemirror/endpointslice_mirror_controller.go` (455 lines)
- Tests: `go-controller/pkg/clustermanager/endpointslicemirror/endpointslice_mirror_controller_test.go`

**Metrics Endpoint**: `:9109/metrics`

---

## Configuration

### Prerequisites

This controller only runs when **BOTH** feature flags are enabled:
- `--enable-multi-network=true`
- `--enable-network-segmentation=true`

If either flag is disabled, the controller will NOT start.

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-multi-network` | `false` | Enable multiple NetworkAttachmentDefinition CRD feature (REQUIRED for this controller) |
| `--enable-network-segmentation` | `false` | Enable network segmentation feature (REQUIRED for this controller) |

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flags
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep -E "multi-network|network-segmentation"

# Current settings in this cluster:
# --enable-multi-network (enabled)
# --enable-network-segmentation (enabled)
```

### Environment Variables

**Feature Configuration**:

- `OVN_MULTI_NETWORK_ENABLE` - Set to `"true"` to enable multi-network feature (default: unset/false)
- `OVN_NETWORK_SEGMENTATION_ENABLE` - Set to `"true"` to enable network segmentation (default: unset/false)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_MULTI_NETWORK_ENABLE\|OVN_NETWORK_SEGMENTATION_ENABLE"

# Output:
# OVN_MULTI_NETWORK_ENABLE=true
# OVN_NETWORK_SEGMENTATION_ENABLE=true
```

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph EPSMirror["EndpointSlice Mirror Controller"]
        Queue[Work Queue]
        Reconciler[EndpointSlice Reconciler]
        PodIPResolver[Pod IP Resolver]
    end

    subgraph K8sResources[Kubernetes Resources]
        DefaultEPS[Default EndpointSlices<br/>managed-by: endpointslice-controller.k8s.io]
        MirroredEPS[Mirrored EndpointSlices<br/>managed-by: endpointslice-mirror-controller.k8s.ovn.org]
        Pod[Pods]
        NAD[NetworkAttachmentDefinitions]
    end

    subgraph NetworkMgr[Network Manager]
        PrimaryNet[Primary Network Tracker]
    end

    DefaultEPS --> Queue
    MirroredEPS --> Queue
    Queue --> Reconciler

    Reconciler --> NetworkMgr
    NetworkMgr --> PrimaryNet

    Reconciler --> PodIPResolver
    PodIPResolver --> Pod
    PodIPResolver --> NAD

    Reconciler --> MirroredEPS

    style EPSMirror fill:#e1f5ff
    style K8sResources fill:#fff4e1
    style NetworkMgr fill:#e8f5e9
```

*For detailed C4 diagram, see: [architecture/c4/components/cluster-manager.md](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **EndpointSlice** (discovery.k8s.io/v1)
  - Purpose: Watch both default and mirrored EndpointSlices
  - Events: Add, Update, Delete
  - Filters:
    - **Default EndpointSlices**: `endpointslice.kubernetes.io/managed-by=endpointslice-controller.k8s.io`
    - **Mirrored EndpointSlices**: `endpointslice.kubernetes.io/managed-by=endpointslice-mirror-controller.k8s.ovn.org`

- **Pod** (read-only via lister)
  - Purpose: Resolve pod IPs from primary UDN network
  - Events: None (accessed during reconciliation only)

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **Mirrored EndpointSlice**: Clone of default EndpointSlice with UDN pod IPs
    - Labels:
      - `endpointslice.kubernetes.io/managed-by: endpointslice-mirror-controller.k8s.ovn.org`
      - `k8s.ovn.org/service-name: <service-name>` (original service name)
    - Annotations:
      - `k8s.ovn.org/source-endpointslice: <default-endpointslice-name>`
      - `k8s.ovn.org/source-endpointslice-version: <resource-version>`
      - `k8s.ovn.org/endpointslice-network: <network-name>`

- **OVN Resources**:
  - **NONE** - This is a pure Kubernetes controller with NO OVN database access

### Dependencies

- **Upstream Controllers**:
  - **Kubernetes EndpointSlice Controller**: Creates default EndpointSlices
  - **User Defined Network Controller**: Creates primary UDN NADs
- **Downstream Controllers**:
  - **Services Controllers (zone-level)**: Consume mirrored EndpointSlices for service load balancing
- **External Services**:
  - **Network Manager**: Tracks which namespaces use primary UDNs

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow:

1. **Trigger**: EndpointSlice create/update/delete event
2. **Extract Key**: Get default EndpointSlice key
   - For default EndpointSlices: use `namespace/name`
   - For mirrored EndpointSlices: extract from `k8s.ovn.org/source-endpointslice` annotation
   - For other EndpointSlices: skip (not managed)
3. **Check Namespace**: Query NetworkManager for namespace's primary network
   - If namespace uses **default network**: skip (no mirroring needed)
   - If namespace uses **secondary UDN**: skip (no mirroring needed)
   - If namespace uses **primary UDN**: proceed with mirroring
4. **Fetch EndpointSlices**:
   - Fetch default EndpointSlice (source)
   - Find existing mirrored EndpointSlice (if any)
5. **Validation**:
   - If multiple mirrored EndpointSlices found: delete all, retry
   - If default EndpointSlice deleted: delete mirrored EndpointSlice
   - If default EndpointSlice is AddressType=FQDN: delete mirrored EndpointSlice (not supported)
   - If ResourceVersion unchanged: skip (already reconciled)
6. **Mirror Endpoints**:
   - For each endpoint in default EndpointSlice:
     - Resolve pod IP from primary UDN network
     - Replace endpoint addresses with UDN pod IPs
   - Preserve all other endpoint metadata (conditions, topology, etc.)
7. **Create/Update**:
   - If mirrored EndpointSlice doesn't exist: create
   - If mirrored EndpointSlice exists and changed: update
   - If no changes: skip

### Code Example

```go
// Sync default EndpointSlice to mirrored EndpointSlice
func (c *Controller) syncDefaultEndpointSlice(ctx context.Context, key string) error {
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }

    // Check if namespace uses primary UDN
    namespacePrimaryNetwork, err := c.networkManager.GetActiveNetworkForNamespace(namespace)
    if err != nil {
        return err
    }

    // Only mirror for namespaces with primary UDN
    if namespacePrimaryNetwork.IsDefault() || !namespacePrimaryNetwork.IsPrimaryNetwork() {
        return nil
    }

    klog.Infof("Processing %s/%s EndpointSlice in %q primary network",
        namespace, name, namespacePrimaryNetwork.GetNetworkName())

    // Get primary NAD for namespace
    nadKey, err := c.networkManager.GetPrimaryNADForNamespace(namespace)
    if err != nil {
        return err
    }
    if nadKey == types.DefaultNetworkName {
        return fmt.Errorf("no primary NAD found for namespace %s", namespace)
    }

    // Fetch default EndpointSlice
    defaultEndpointSlice, err := c.endpointSliceLister.EndpointSlices(namespace).Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return err
    }

    // Find existing mirrored EndpointSlice
    var mirroredEndpointSlice *v1.EndpointSlice
    slices, err := util.GetMirroredEndpointSlices(c.name, name, namespace, c.endpointSliceLister)
    if err != nil {
        return err
    }

    if len(slices) == 1 {
        mirroredEndpointSlice = slices[0]
    }
    if len(slices) > 1 {
        // Corruption detected: multiple mirrors for same source
        klog.Errorf("Found %d mirrored EndpointSlices for %s/%s, removing all",
            len(slices), namespace, name)
        var errorList []error
        for _, endpointSlice := range slices {
            if err := c.kubeClient.DiscoveryV1().EndpointSlices(namespace).Delete(
                ctx, endpointSlice.Name, metav1.DeleteOptions{}); err != nil {
                errorList = append(errorList, err)
            }
        }
        if len(errorList) != 0 {
            return utilerrors.Join(errorList...)
        }

        // Return error to trigger retry that will recreate correct mirror
        return fmt.Errorf("found and removed %d mirrored EndpointSlices for %s/%s",
            len(slices), namespace, name)
    }

    // Handle default EndpointSlice deletion
    if defaultEndpointSlice == nil {
        if mirroredEndpointSlice != nil {
            klog.Infof("Default EndpointSlice %s/%s no longer exists, removing mirrored one: %s",
                namespace, mirroredEndpointSlice.Annotations[types.SourceEndpointSliceAnnotation],
                cache.MetaObjectToName(mirroredEndpointSlice))
            return c.kubeClient.DiscoveryV1().EndpointSlices(namespace).Delete(
                ctx, mirroredEndpointSlice.Name, metav1.DeleteOptions{})
        }
        klog.Infof("Default EndpointSlice %s/%s no longer exists", namespace, name)
        return nil
    }

    // Skip FQDN EndpointSlices (not supported)
    if defaultEndpointSlice.AddressType == v1.AddressTypeFQDN {
        if mirroredEndpointSlice != nil {
            klog.Infof("Default EndpointSlice %s is of type %q, removing mirrored one: %s",
                cache.MetaObjectToName(defaultEndpointSlice), v1.AddressTypeFQDN,
                cache.MetaObjectToName(mirroredEndpointSlice))
            return c.kubeClient.DiscoveryV1().EndpointSlices(namespace).Delete(
                ctx, mirroredEndpointSlice.Name, metav1.DeleteOptions{})
        }
        return nil
    }

    // Skip if already reconciled this exact version
    if mirroredEndpointSlice != nil {
        if mirroredResourceVersion, ok := mirroredEndpointSlice.Annotations[types.LabelSourceEndpointSliceVersion]; ok {
            if mirroredResourceVersion == defaultEndpointSlice.ResourceVersion {
                return nil
            }
        }
    }

    // Mirror the EndpointSlice
    currentMirror, err := c.mirrorEndpointSlice(mirroredEndpointSlice, defaultEndpointSlice,
        namespacePrimaryNetwork, nadKey)
    if err != nil {
        return err
    }

    // Create or update mirrored EndpointSlice
    if !reflect.DeepEqual(currentMirror, mirroredEndpointSlice) {
        if currentMirror.Name == "" {
            klog.Infof("Creating mirrored EndpointSlice for: %s",
                cache.MetaObjectToName(defaultEndpointSlice))
            _, err := c.kubeClient.DiscoveryV1().EndpointSlices(namespace).Create(
                ctx, currentMirror, metav1.CreateOptions{})
            return err
        }
        klog.Infof("Updating mirrored EndpointSlice: %s for: %s",
            cache.MetaObjectToName(currentMirror), cache.MetaObjectToName(defaultEndpointSlice))
        _, err := c.kubeClient.DiscoveryV1().EndpointSlices(namespace).Update(
            ctx, currentMirror, metav1.UpdateOptions{})
        return err
    }
    return nil
}
```

### Pod IP Resolution

The core logic that resolves pod IPs from the primary UDN network:

```go
// Get pod IP from primary UDN network. The caller looks the pod up first:
//   pod, err := c.podLister.Pods(endpoint.TargetRef.Namespace).Get(endpoint.TargetRef.Name)
func getPodIP(pod *corev1.Pod, nadKey string, isIPv6 bool) (string, error) {
    var podIP string

    // Host-networked pods use default pod IP
    if pod.Spec.HostNetwork {
        podIPs, err := util.DefaultNetworkPodIPs(pod)
        if err != nil {
            return "", err
        }

        // Match IP family (IPv4 or IPv6)
        ipAddr, err := util.MatchFirstIPFamily(isIPv6, podIPs)
        if err != nil {
            return "", err
        }

        podIP = ipAddr.String()
    } else {
        // Extract pod IP from primary UDN annotation
        net, err := util.UnmarshalPodAnnotation(pod.Annotations, nadKey)
        if err != nil {
            return "", err
        }

        // Match IP family (IPv4 or IPv6)
        ipNet, err := util.MatchFirstIPNetFamily(isIPv6, net.IPs)
        if err != nil {
            return "", err
        }
        podIP = ipNet.IP.String()
    }

    return podIP, nil
}
```

**Pod Annotation Example**:
```json
{
  "k8s.ovn.org/pod-networks": {
    "tenant-ns/tenant-network": {
      "ip_addresses": ["10.200.1.5/24"],
      "mac_address": "0a:58:0a:c8:01:05",
      "gateway_ips": ["10.200.1.1"],
      "routes": [{"dest": "10.200.0.0/16", "nextHop": "10.200.1.1"}]
    }
  }
}
```

### Mirroring Logic

Creates or updates the mirrored EndpointSlice:

```go
// Mirror EndpointSlice with UDN pod IPs
func (c *Controller) mirrorEndpointSlice(mirroredEndpointSlice, defaultEndpointSlice *v1.EndpointSlice,
    network util.NetInfo, nadKey string) (*v1.EndpointSlice, error) {

    var currentMirror *v1.EndpointSlice
    if mirroredEndpointSlice != nil {
        currentMirror = mirroredEndpointSlice.DeepCopy()
    }
    if currentMirror == nil {
        currentMirror = &v1.EndpointSlice{
            ObjectMeta: metav1.ObjectMeta{
                Namespace:       defaultEndpointSlice.Namespace,
                OwnerReferences: defaultEndpointSlice.OwnerReferences,
            },
        }
    }
    if currentMirror.Labels == nil {
        currentMirror.Labels = map[string]string{}
    }
    if currentMirror.Annotations == nil {
        currentMirror.Annotations = make(map[string]string)
    }

    // Copy AddressType and Ports from default EndpointSlice
    currentMirror.AddressType = defaultEndpointSlice.AddressType
    currentMirror.Ports = defaultEndpointSlice.Ports

    // Set labels and annotations
    currentMirror.Labels[v1.LabelManagedBy] = c.name
    currentMirror.Labels[types.LabelUserDefinedServiceName] = defaultEndpointSlice.Labels[v1.LabelServiceName]
    currentMirror.Annotations[types.SourceEndpointSliceAnnotation] = defaultEndpointSlice.Name
    currentMirror.Annotations[types.LabelSourceEndpointSliceVersion] = defaultEndpointSlice.ResourceVersion
    currentMirror.Annotations[types.UserDefinedNetworkEndpointSliceAnnotation] = network.GetNetworkName()

    // Set GenerateName only for new objects
    if len(currentMirror.Name) == 0 {
        origGenName := defaultEndpointSlice.GenerateName
        if len(origGenName) == 0 {
            origGenName = defaultEndpointSlice.Name
        }
        currentMirror.GenerateName = getGenerateName(origGenName, network.GetNetworkName())
    }

    // Mirror endpoints with UDN pod IPs
    currentMirror.Endpoints = make([]v1.Endpoint, len(defaultEndpointSlice.Endpoints))
    isIPv6 := defaultEndpointSlice.AddressType == v1.AddressTypeIPv6
    for i, endpoint := range defaultEndpointSlice.Endpoints {
        if endpoint.TargetRef != nil && endpoint.TargetRef.Kind == "Pod" {
            // Resolve pod IP from primary UDN
            podIP, err := c.getPodIP(endpoint.TargetRef.Name, endpoint.TargetRef.Namespace, nadKey, isIPv6)
            if err != nil {
                return nil, fmt.Errorf("failed to determine Pod IP of %s/%s: %v",
                    endpoint.TargetRef.Namespace, endpoint.TargetRef.Name, err)
            }
            newEp := endpoint.DeepCopy()
            newEp.Addresses = []string{podIP}
            currentMirror.Endpoints[i] = *newEp
        }
    }
    return currentMirror, nil
}

// Generate name for mirrored EndpointSlice
func getGenerateName(name, network string) string {
    generateName := fmt.Sprintf("%s-%s", network, name)
    if errs := validation.NameIsDNSSubdomain(generateName, true); len(errs) != 0 {
        return name
    }
    return generateName
}
```

**GenerateName Examples**:
- Default EndpointSlice: `my-service-abc123` (managed by K8s)
- Mirrored EndpointSlice: `tenant-network-my-service-xyz456` (managed by this controller)

---

## Startup and Repair

### Initialization

The controller starts with a repair phase to synchronize existing state:

```go
func (c *Controller) Start(ctx context.Context, threadiness int) error {
    defer utilruntime.HandleCrash()

    ctx, cancel := context.WithCancel(ctx)
    c.cancel = cancel
    klog.Infof("Starting the EndpointSlice mirror controller")

    // Repair phase: sync all existing EndpointSlices
    klog.Infof("Repairing EndpointSlice mirrors")
    err := c.repair(ctx)
    if err != nil {
        klog.Errorf("Failed to repair EndpointSlice mirrors: %v", err)
    }

    // Start worker threads
    for i := 0; i < threadiness; i++ {
        c.wg.Add(1)
        go func() {
            defer c.wg.Done()
            wait.Until(func() {
                c.runEndpointSliceWorker(ctx, c.wg)
            }, time.Second, ctx.Done())
        }()
    }

    return nil
}

// Repair syncs all existing EndpointSlices
func (c *Controller) repair(ctx context.Context) error {
    endpointSlices, err := c.endpointSliceLister.List(labels.Everything())
    if err != nil {
        return err
    }
    for _, endpointSlice := range endpointSlices {
        if key := c.getDefaultEndpointSliceKey(endpointSlice); key != "" {
            if err := c.syncDefaultEndpointSlice(ctx, key); err != nil {
                return err
            }
        }
    }
    return nil
}
```

**Repair Phase Purpose**:
- Add missing mirrored EndpointSlices
- Remove stale mirrored EndpointSlices
- Update mirrored EndpointSlices with wrong pod IPs
- Ensures consistency after controller restart or namespace changes

---

## Performance Characteristics

### Controller Scalability

- **EndpointSlice Count**: O(E) where E = total EndpointSlices
- **Pod Count**: O(1) per endpoint (direct lister lookup)
- **Namespace Count**: O(1) per reconciliation (NetworkManager lookup)
- **Mirroring Overhead**: Only namespaces with primary UDNs (typically small subset)

### Rate Limiting

```go
c.queue = workqueue.NewTypedRateLimitingQueueWithConfig(
    workqueue.NewTypedItemFastSlowRateLimiter[string](1*time.Second, 5*time.Second, 5),
    workqueue.TypedRateLimitingQueueConfig[string]{Name: c.name},
)
```

**Fast/Slow Rate Limiter**:
- Fast delay: 1 second (for first 5 failures)
- Slow delay: 5 seconds (after 5 failures)
- Max retries: 10

### Memory Usage

- **Endpoint Mirroring**: O(E × P) where E = mirrored EndpointSlices, P = avg endpoints per slice
- **Informer Caches**: O(E + P) where E = EndpointSlices, P = Pods
- **Work Queue**: O(K) where K = pending reconciliations

---

## Metrics

All metrics exposed on `:9109/metrics`:

### Common Controller Metrics

```promql
# Reconciliation latency
histogram_quantile(0.99, rate(controller_reconcile_duration_seconds_bucket{controller="endpointslice-mirror-controller"}[5m]))

# Reconciliation error rate
rate(controller_reconcile_errors_total{controller="endpointslice-mirror-controller"}[5m]))

# Work queue depth
controller_queue_depth{controller="endpointslice-mirror-controller"}

# Work queue retries
rate(controller_queue_retries_total{controller="endpointslice-mirror-controller"}[5m]))
```

**No controller-specific metrics** - relies on standard controller metrics.

---

## Troubleshooting

### Scenario 1: Mirrored EndpointSlice Not Created

**Symptoms**:
```bash
$ kubectl get svc my-service -n tenant-ns
NAME         TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
my-service   ClusterIP   10.96.100.10   <none>        80/TCP    5m

$ kubectl get endpointslice -n tenant-ns
NAME                 ADDRESSTYPE   PORTS   ENDPOINTS   AGE
my-service-abc123    IPv4          80      10.244.1.5  5m
# Missing mirrored EndpointSlice

$ kubectl get pods -n tenant-ns -o wide
NAME        READY   STATUS    IP              NODE
app-pod-1   1/1     Running   10.200.1.5      node1
```

**Diagnosis**:

1. **Check if namespace uses primary UDN**:
   ```bash
   kubectl get namespace tenant-ns -o yaml | grep -A5 labels
   ```
   Look for label: `k8s.ovn.org/udn-mode=Userspace`

2. **Check if primary NAD exists**:
   ```bash
   kubectl get nad -n tenant-ns
   ```
   Should show a NAD with `role: Primary`

3. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep -i "endpointslice"
   ```
   Look for:
   - `"Processing <namespace>/<name> EndpointSlice in \"<network>\" primary network"`
   - `"Creating mirrored EndpointSlice for: <namespace>/<name>"`

4. **Check if feature is enabled**:
   ```bash
   kubectl get configmap -n ovn-kubernetes ovnkube-config -o yaml | grep -E "enable-multi-network|enable-network-segmentation"
   ```
   Both must be `"true"`

5. **Check NetworkManager state**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "primary network"
   ```

**Resolution**:

- **Namespace not using primary UDN**:
  ```bash
  # Label namespace for UDN
  kubectl label namespace tenant-ns k8s.ovn.org/udn-mode=Userspace

  # Create primary UDN
  kubectl apply -f tenant-network-udn.yaml

  # Restart pods to get UDN IPs
  kubectl delete pods -n tenant-ns --all
  ```

- **Feature flags disabled**:
  ```bash
  # Enable in ovnkube-config
  kubectl edit configmap -n ovn-kubernetes ovnkube-config
  # Set:
  #   enable-multi-network: "true"
  #   enable-network-segmentation: "true"

  # Restart cluster-manager
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
  ```

- **Primary NAD missing**:
  ```bash
  # Check UDN status
  kubectl describe udn -n tenant-ns

  # If UDN exists but NAD doesn't, UDN controller has issue
  # Check UDN controller logs
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "user-defined-network"
  ```

---

### Scenario 2: Mirrored EndpointSlice Has Wrong IPs

**Symptoms**:
```bash
$ kubectl get endpointslice -n tenant-ns
NAME                              ADDRESSTYPE   PORTS   ENDPOINTS     AGE
my-service-abc123                 IPv4          80      10.244.1.5    10m
tenant-network-my-service-xyz456  IPv4          80      10.244.1.5    10m
# ^ Mirrored EndpointSlice should have 10.200.1.5 (UDN IP), not 10.244.1.5 (default network IP)

$ kubectl get pod app-pod-1 -n tenant-ns -o jsonpath='{.metadata.annotations}'
{
  "k8s.ovn.org/pod-networks": "{\"tenant-ns/tenant-network\":{\"ip_addresses\":[\"10.200.1.5/24\"],\"mac_address\":\"0a:58:0a:c8:01:05\"}}"
}
```

**Diagnosis**:

1. **Check mirrored EndpointSlice annotations**:
   ```bash
   kubectl get endpointslice tenant-network-my-service-xyz456 -n tenant-ns -o yaml
   ```
   Look for:
   - `k8s.ovn.org/source-endpointslice: my-service-abc123`
   - `k8s.ovn.org/endpointslice-network: tenant-ns/tenant-network`
   - `k8s.ovn.org/source-endpointslice-version: <version>`

2. **Check pod annotations**:
   ```bash
   kubectl get pod app-pod-1 -n tenant-ns -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}' | jq .
   ```
   Should show IP address from primary UDN network

3. **Check cluster-manager logs for errors**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "failed to determine Pod IP"
   ```

4. **Check NAD key**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "primary NAD"
   ```

**Resolution**:

- **Pod not annotated with UDN IP**:
  ```bash
  # Pod may not have been restarted after UDN creation
  # Restart pod to get UDN IP
  kubectl delete pod app-pod-1 -n tenant-ns

  # Verify pod gets UDN IP
  kubectl get pod app-pod-1 -n tenant-ns -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}' | jq .
  ```

- **Wrong NAD key**:
  ```bash
  # Check which NAD is marked as primary
  kubectl get nad -n tenant-ns -o yaml | grep -A5 "role: Primary"

  # If multiple primary NADs (invalid), delete the wrong one
  kubectl delete nad <wrong-primary-nad> -n tenant-ns
  ```

- **Mirrored EndpointSlice out of sync**:
  ```bash
  # Delete mirrored EndpointSlice to trigger recreation
  kubectl delete endpointslice tenant-network-my-service-xyz456 -n tenant-ns

  # Controller will recreate with correct IPs
  # Verify after recreation:
  kubectl get endpointslice tenant-network-my-service-xyz456 -n tenant-ns -o yaml
  ```

---

### Scenario 3: Multiple Mirrored EndpointSlices for Same Service

**Symptoms**:
```bash
$ kubectl get endpointslice -n tenant-ns
NAME                               ADDRESSTYPE   PORTS   ENDPOINTS     AGE
my-service-abc123                  IPv4          80      10.244.1.5    20m
tenant-network-my-service-xyz456   IPv4          80      10.200.1.5    20m
tenant-network-my-service-def789   IPv4          80      10.200.1.5    5m
# ^ Two mirrored EndpointSlices for the same source!

$ kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "Found.*mirrored EndpointSlices"
Found 2 mirrored EndpointSlices for tenant-ns/my-service-abc123, removing all of them
```

**Diagnosis**:

1. **Check source EndpointSlice annotation on both mirrors**:
   ```bash
   kubectl get endpointslice tenant-network-my-service-xyz456 -n tenant-ns -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/source-endpointslice}'
   # Should output: my-service-abc123

   kubectl get endpointslice tenant-network-my-service-def789 -n tenant-ns -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/source-endpointslice}'
   # Should output: my-service-abc123
   ```

2. **Check cluster-manager logs for deletion**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep -A5 "removing all of them"
   ```
   Should see: `"found and removed 2 mirrored EndpointSlices for tenant-ns/my-service-abc123"`

3. **Wait for automatic recreation**:
   ```bash
   # Controller will retry and create single correct mirror
   kubectl get endpointslice -n tenant-ns -w
   ```

**Resolution**:

- **Automatic Recovery**:
  ```bash
  # Controller automatically detects corruption and fixes it:
  # 1. Deletes ALL duplicate mirrors
  # 2. Returns error to trigger retry
  # 3. Retry creates single correct mirror

  # No manual intervention needed!
  # Just wait ~5-10 seconds for controller to reconcile

  # Verify only one mirror exists:
  kubectl get endpointslice -n tenant-ns | grep tenant-network-my-service
  ```

- **Manual Recovery** (if automatic fails):
  ```bash
  # Delete all mirrored EndpointSlices manually
  kubectl delete endpointslice tenant-network-my-service-xyz456 tenant-network-my-service-def789 -n tenant-ns

  # Force reconciliation by updating default EndpointSlice
  kubectl annotate endpointslice my-service-abc123 -n tenant-ns force-sync="$(date +%s)" --overwrite

  # Verify single mirror created:
  kubectl get endpointslice -n tenant-ns | grep tenant-network-my-service
  ```

---

### Scenario 4: Service Discovery Not Working in Primary UDN

**Symptoms**:
```bash
# Pod in tenant-ns (using primary UDN) cannot reach service
$ kubectl exec -n tenant-ns client-pod -- curl my-service
curl: (6) Could not resolve host: my-service

$ kubectl get svc my-service -n tenant-ns
NAME         TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
my-service   ClusterIP   10.96.100.10   <none>        80/TCP    30m

$ kubectl get endpointslice -n tenant-ns
NAME                              ADDRESSTYPE   PORTS   ENDPOINTS     AGE
my-service-abc123                 IPv4          80      10.244.1.5    30m
tenant-network-my-service-xyz456  IPv4          80      10.200.1.5    30m
# Mirrored EndpointSlice exists with correct UDN IP
```

**Diagnosis**:

1. **Check DNS resolution**:
   ```bash
   kubectl exec -n tenant-ns client-pod -- nslookup my-service
   # Should resolve to ClusterIP
   ```

2. **Check if zone-level services controller is using mirrored EndpointSlice**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "my-service"
   ```
   Look for: `"Using mirrored EndpointSlice tenant-network-my-service-xyz456 for service my-service"`

3. **Check OVN load balancer configuration** (zone-level):
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i "load_balancer"
   ```

4. **Verify pod network connectivity**:
   ```bash
   # Test direct pod IP connectivity
   kubectl exec -n tenant-ns client-pod -- curl 10.200.1.5
   ```

**Resolution**:

- **DNS not working**:
  ```bash
  # This is NOT an EndpointSlice Mirror issue
  # Check CoreDNS pods
  kubectl get pods -n kube-system -l k8s-app=kube-dns

  # Check CoreDNS logs
  kubectl logs -n kube-system -l k8s-app=kube-dns
  ```

- **Zone controller not using mirrored EndpointSlice**:
  ```bash
  # Check if zone controller is running
  kubectl get pods -n ovn-kubernetes -l name=ovnkube-node

  # Check zone controller logs for service reconciliation
  kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "my-service"

  # Restart zone controller if necessary
  kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
  ```

- **Load balancer not configured**:
  ```bash
  # This is a zone-level services controller issue
  # Check services controller logs
  kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i service
  ```

---

### Scenario 5: Mirrored EndpointSlice Not Deleted After Namespace Switches to Default Network

**Symptoms**:
```bash
# Namespace switched from primary UDN back to default network
$ kubectl label namespace tenant-ns k8s.ovn.org/udn-mode-
namespace/tenant-ns unlabeled

$ kubectl delete udn tenant-network -n tenant-ns
userdefinednetwork.k8s.ovn.org "tenant-network" deleted

# Pods restarted and got default network IPs
$ kubectl get pods -n tenant-ns -o wide
NAME        READY   STATUS    IP            NODE
app-pod-1   1/1     Running   10.244.1.10   node1

# But mirrored EndpointSlice still exists!
$ kubectl get endpointslice -n tenant-ns
NAME                              ADDRESSTYPE   PORTS   ENDPOINTS     AGE
my-service-abc123                 IPv4          80      10.244.1.10   1h
tenant-network-my-service-xyz456  IPv4          80      10.200.1.5    1h
# ^ Stale mirrored EndpointSlice with old UDN IP
```

**Diagnosis**:

1. **Check if NetworkManager still reports namespace as primary UDN**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "tenant-ns"
   ```
   Look for: `"Processing tenant-ns/my-service-abc123 EndpointSlice in \"<network>\" primary network"`

2. **Check if NAD was deleted**:
   ```bash
   kubectl get nad -n tenant-ns
   # Should NOT show primary UDN NAD
   ```

3. **Force EndpointSlice reconciliation**:
   ```bash
   # Annotate default EndpointSlice to trigger reconciliation
   kubectl annotate endpointslice my-service-abc123 -n tenant-ns force-sync="$(date +%s)" --overwrite

   # Watch for deletion
   kubectl get endpointslice -n tenant-ns -w
   ```

**Resolution**:

- **Automatic Cleanup** (expected behavior):
  ```bash
  # Controller should automatically delete mirrored EndpointSlice when:
  # 1. Namespace no longer uses primary UDN
  # 2. Default EndpointSlice is reconciled

  # Wait for next reconciliation (should be automatic within minutes)
  # If not automatic, proceed to manual cleanup
  ```

- **Manual Cleanup**:
  ```bash
  # Safe to manually delete stale mirrored EndpointSlice
  kubectl delete endpointslice tenant-network-my-service-xyz456 -n tenant-ns

  # Verify it doesn't get recreated
  kubectl get endpointslice -n tenant-ns -w
  # (Should NOT recreate since namespace no longer uses primary UDN)
  ```

- **Controller Restart** (if issue persists):
  ```bash
  # Restart cluster-manager to trigger repair phase
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane

  # Repair phase will:
  # 1. Scan all EndpointSlices
  # 2. Delete mirrored EndpointSlices for namespaces not using primary UDN
  # 3. Create missing mirrored EndpointSlices for namespaces using primary UDN

  # Monitor logs:
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<new-pod> -c ovnkube-cluster-manager -f
  # Look for: "Repairing EndpointSlice mirrors"
  ```

---

## Common Log Messages

### Normal Operation

```
INFO: Starting the EndpointSlice mirror controller
INFO: Repairing EndpointSlice mirrors
INFO: Processing tenant-ns/my-service-abc123 EndpointSlice in "tenant-ns/tenant-network" primary network
INFO: Creating mirrored EndpointSlice for: tenant-ns/my-service-abc123
INFO: Updating mirrored EndpointSlice: tenant-ns/tenant-network-my-service-xyz456 for: tenant-ns/my-service-abc123
INFO: Default EndpointSlice tenant-ns/my-service-abc123 no longer exists, removing mirrored one: tenant-ns/tenant-network-my-service-xyz456
INFO: Default EndpointSlice tenant-ns/my-service-abc123 no longer exists
```

### Skip Messages (Normal)

```
# Namespace uses default network (no mirroring needed)
# No log message - silent skip

# Namespace uses secondary UDN (no mirroring needed)
# No log message - silent skip
```

### Errors

```
ERROR: tenant-ns/my-service-abc123 failed with: no primary NAD found for namespace tenant-ns
ERROR: tenant-ns/my-service-abc123 failed with: failed to determine Pod IP of tenant-ns/app-pod-1: pod "app-pod-1" not found
ERROR: tenant-ns/my-service-abc123 failed with: failed to determine Pod IP of tenant-ns/app-pod-1: network tenant-ns/tenant-network not found in pod annotation
ERROR: Found 2 mirrored EndpointSlices for tenant-ns/my-service-abc123, removing all of them
ERROR: tenant-ns/my-service-abc123 failed with: found and removed 2 mirrored EndpointSlices for tenant-ns/my-service-abc123
```

### Cleanup Messages

```
INFO: Default EndpointSlice tenant-ns/my-service-abc123 is of type "FQDN", removing mirrored one: tenant-ns/tenant-network-my-service-xyz456
WARN: Dropping EndpointSlice "tenant-ns/my-service-abc123" out of the queue: <error after 10 retries>
```

---

## EndpointSlice Manifest Examples

### Default EndpointSlice (Created by Kubernetes)

```yaml
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: my-service-abc123
  namespace: tenant-ns
  labels:
    endpointslice.kubernetes.io/managed-by: endpointslice-controller.k8s.io
    kubernetes.io/service-name: my-service
  ownerReferences:
  - apiVersion: v1
    kind: Service
    name: my-service
    uid: <service-uid>
    controller: true
addressType: IPv4
ports:
- port: 80
  protocol: TCP
endpoints:
- addresses:
  - "10.244.1.5"  # Default network pod IP
  conditions:
    ready: true
    serving: true
    terminating: false
  targetRef:
    kind: Pod
    name: app-pod-1
    namespace: tenant-ns
  nodeName: node1
  zone: us-east-1a
```

### Mirrored EndpointSlice (Created by this Controller)

```yaml
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: tenant-network-my-service-xyz456
  namespace: tenant-ns
  labels:
    endpointslice.kubernetes.io/managed-by: endpointslice-mirror-controller.k8s.ovn.org
    k8s.ovn.org/service-name: my-service
  annotations:
    k8s.ovn.org/source-endpointslice: my-service-abc123
    k8s.ovn.org/source-endpointslice-version: "12345"
    k8s.ovn.org/endpointslice-network: tenant-ns_tenant-network  # Format: namespace_network-name
  ownerReferences:
  - apiVersion: v1
    kind: Service
    name: my-service
    uid: <service-uid>
    controller: true
addressType: IPv4
ports:
- port: 80
  protocol: TCP
endpoints:
- addresses:
  - "10.200.1.5"  # Primary UDN pod IP (different from default!)
  conditions:
    ready: true
    serving: true
    terminating: false
  targetRef:
    kind: Pod
    name: app-pod-1
    namespace: tenant-ns
  nodeName: node1
  zone: us-east-1a
```

**Key Differences**:
1. **managed-by label**: Different controller
2. **Annotations**: Source EndpointSlice reference and network name
3. **Addresses**: UDN pod IP instead of default network pod IP
4. **GenerateName**: Prefixed with network name
5. **k8s.ovn.org/service-name label**: Added for tracking

---

## Code-Level Details

### File Organization

```
go-controller/pkg/clustermanager/endpointslicemirror/
├── endpointslice_mirror_controller.go           # Main controller (455 lines)
├── endpointslice_mirror_controller_test.go      # Unit tests
└── endpointslice_mirror_controller_suite_test.go  # Test suite
```

### Key Data Structures

```go
// Controller manages EndpointSlice mirroring
type Controller struct {
    kubeClient kubernetes.Interface
    wg         *sync.WaitGroup
    queue      workqueue.TypedRateLimitingInterface[string]
    name       string  // "endpointslice-mirror-controller.k8s.ovn.org"

    endpointSliceLister  discoverylisters.EndpointSliceLister
    endpointSlicesSynced cache.InformerSynced
    podLister            corelisters.PodLister
    podsSynced           cache.InformerSynced
    networkManager       networkmanager.Interface
    cancel               context.CancelFunc
}
```

### Event Handlers

```go
// EndpointSlice events → work queue
func (c *Controller) enqueueEndpointSlice(obj interface{}) {
    eps, ok := obj.(*v1.EndpointSlice)
    if !ok {
        // Handle tombstone (deleted object)
        tombstone, ok := obj.(cache.DeletedFinalStateUnknown)
        if !ok {
            utilruntime.HandleError(fmt.Errorf("object is neither EndpointSlice nor tombstone: %#v", obj))
            return
        }
        eps, ok = tombstone.Obj.(*v1.EndpointSlice)
        if !ok {
            utilruntime.HandleError(fmt.Errorf("tombstone contained object that is not EndpointSlice: %#v", obj))
            return
        }
    }
    if key := c.getDefaultEndpointSliceKey(eps); key != "" {
        c.queue.AddRateLimited(key)
    }
}

func (c *Controller) onEndpointSliceAdd(obj interface{}) {
    c.enqueueEndpointSlice(obj)
}

func (c *Controller) onEndpointSliceUpdate(_ interface{}, new interface{}) {
    c.enqueueEndpointSlice(new)
}

func (c *Controller) onEndpointSliceDelete(obj interface{}) {
    c.enqueueEndpointSlice(obj)
}

// Extract default EndpointSlice key
func (c *Controller) getDefaultEndpointSliceKey(endpointSlice *v1.EndpointSlice) string {
    if c.isManagedByController(endpointSlice) {
        // Mirrored EndpointSlice: extract source from annotation
        defaultEndpointSliceName, found := endpointSlice.Annotations[types.SourceEndpointSliceAnnotation]
        if !found {
            utilruntime.HandleError(fmt.Errorf("couldn't determine source EndpointSlice for %s",
                cache.MetaObjectToName(endpointSlice)))
            return ""
        }

        return cache.ObjectName{
            Namespace: endpointSlice.Namespace,
            Name:      defaultEndpointSliceName,
        }.String()
    }

    if isManagedByDefault(endpointSlice) {
        // Default EndpointSlice: use namespace/name
        key, err := cache.MetaNamespaceKeyFunc(endpointSlice)
        if err != nil {
            utilruntime.HandleError(fmt.Errorf("couldn't get key for object %+v: %v", endpointSlice, err))
            return ""
        }
        return key
    }

    // Not managed by either controller
    return ""
}

func (c *Controller) isManagedByController(endpointSlice *v1.EndpointSlice) bool {
    return c.name == endpointSlice.Labels[v1.LabelManagedBy]
}

func isManagedByDefault(endpointSlice *v1.EndpointSlice) bool {
    return types.EndpointSliceDefaultControllerName == endpointSlice.Labels[v1.LabelManagedBy]
}
```

---

## Testing

### Unit Tests

```bash
# Run all EndpointSlice mirror controller tests
make test GINKGO_FOCUS="EndpointSlice Mirror Controller"

# Run specific test
make test GINKGO_FOCUS="should create mirrored EndpointSlice"
```

**Test Coverage**:
- Create mirrored EndpointSlice for primary UDN namespace
- Skip mirroring for default network namespace
- Skip mirroring for secondary UDN namespace
- Update mirrored EndpointSlice when default changes
- Delete mirrored EndpointSlice when default deleted
- Delete mirrored EndpointSlice for FQDN AddressType
- Handle multiple mirrored EndpointSlices (corruption recovery)
- Resolve pod IPs from primary UDN annotation
- Handle host-networked pods

### E2E Tests

```bash
# Run E2E tests for EndpointSlice mirroring
make test-e2e GINKGO_FOCUS="EndpointSlice Mirror"

# Run E2E tests for service discovery with primary UDN
make test-e2e GINKGO_FOCUS="Primary UDN Service Discovery"
```

**Test Scenarios**:
- Create service in primary UDN namespace → verify mirrored EndpointSlice created
- Scale service → verify mirrored EndpointSlice updated
- Delete service → verify mirrored EndpointSlice deleted
- Switch namespace from default to primary UDN → verify mirrored EndpointSlice created
- Switch namespace from primary UDN to default → verify mirrored EndpointSlice deleted
- Service connectivity from pod to service in same primary UDN namespace

### Manual Testing

**Create Primary UDN and Service**:
```bash
# Create namespace with UDN label
kubectl create namespace tenant-ns
kubectl label namespace tenant-ns k8s.ovn.org/udn-mode=Userspace

# Create primary UDN
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-network
  namespace: tenant-ns
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - "10.200.0.0/16"
EOF

# Create service and pods
kubectl create deployment web -n tenant-ns --image=nginx --replicas=2
kubectl expose deployment web -n tenant-ns --port=80

# Verify default EndpointSlice created
kubectl get endpointslice -n tenant-ns
# Should see: web-xxxxx (default)

# Wait for pods to restart and get UDN IPs
kubectl delete pods -n tenant-ns --all
kubectl wait --for=condition=ready pod -n tenant-ns --all

# Verify mirrored EndpointSlice created
kubectl get endpointslice -n tenant-ns
# Should see: tenant-network-web-xxxxx (mirrored)

# Check mirrored EndpointSlice has UDN IPs
kubectl get endpointslice -n tenant-ns -o yaml | grep -A10 "managed-by: endpointslice-mirror-controller"
```

**Test Service Discovery**:
```bash
# Create client pod in same namespace
kubectl run client -n tenant-ns --image=busybox --command -- sleep 3600

# Test service connectivity
kubectl exec -n tenant-ns client -- wget -O- http://web

# Should succeed and show nginx welcome page
```

**Test Namespace Transition**:
```bash
# Remove UDN from namespace
kubectl delete udn tenant-network -n tenant-ns
kubectl label namespace tenant-ns k8s.ovn.org/udn-mode-

# Restart pods to get default network IPs
kubectl delete pods -n tenant-ns --all
kubectl wait --for=condition=ready pod -n tenant-ns --all

# Verify mirrored EndpointSlice deleted
kubectl get endpointslice -n tenant-ns
# Should only see: web-xxxxx (default), NO mirrored EndpointSlice
```

---

## Related Documentation

- **Architecture**: [C4 Component: Cluster Manager](../../architecture/c4/components/cluster-manager.md)
- **User Defined Network Controller**: [UDN Cluster Controller](userdefinednetwork-cluster.md)
- **Services Controller** (zone-level): [Services Controller Documentation](../ovn-controller/services-controller.md)
- **EndpointSlice API**: [Kubernetes EndpointSlice](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/)
- **Controllers Index**: [All Controllers](../index.md)

---

## References

- **Kubernetes EndpointSlice Controller**: [EndpointSlice Controller](https://github.com/kubernetes/kubernetes/tree/master/pkg/controller/endpointslice)
- **Kubernetes Service Discovery**: [Service Discovery](https://kubernetes.io/docs/concepts/services-networking/service/)
- **Multi-Network Kubernetes**: [Network Custom Resource](https://github.com/k8snetworkplumbingwg/multi-net-spec)

---

## Document Control

| Version | Date       | Author              | Changes                                     |
|---------|------------|---------------------|---------------------------------------------|
| 1.0     | 2026-04-16 | Documentation Team  | Initial EndpointSlice Mirror controller doc |

---

**Next**: [DNS Name Resolver Controller](dnsnameresolver-cluster.md) (Week 5-6)

<!-- code-validated: d1130b92a 2026-12-01 -->
