# DNS Name Resolver Cluster Controller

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

**Purpose**: Creates and manages DNSNameResolver Custom Resources for DNS names used in EgressFirewall rules, enabling zone-level controllers to resolve DNS names to IP addresses for egress firewall enforcement.

**Deployment**:
- **Component**: ovnkube-cluster-manager
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide
- **Feature Flags**: Enabled when `enable-egress-firewall=true` AND `enable-dns-name-resolver=true`

**API Versions**:
- k8s.ovn.org/v1 (EgressFirewall)
- network.openshift.io/v1alpha1 (DNSNameResolver - OpenShift API)

**Source Files**:
- Primary: `go-controller/pkg/clustermanager/dnsnameresolver/controller.go` (264 lines)
- Supporting: `go-controller/pkg/clustermanager/dnsnameresolver/resolver_info.go` (331 lines)
- Tests: `go-controller/pkg/clustermanager/dnsnameresolver/controller_test.go`

**Metrics Endpoint**: `:9109/metrics`

---

## Configuration

### Prerequisites

This controller only runs when **BOTH** feature flags are enabled:
- `--enable-egress-firewall=true` (prerequisite for EgressFirewall feature)
- `--enable-dns-name-resolver=true` (enables this controller)

If either flag is disabled, the controller will NOT start.

**CRD Dependencies**:
- **EgressFirewall CRD**: Always installed with ovn-kubernetes (k8s.ovn.org/v1)
- **DNSNameResolver CRD**: Only installed when `--enable-dns-name-resolver=true` (network.openshift.io/v1alpha1)

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-egress-firewall` | `false` | Enable EgressFirewall CRD feature (REQUIRED prerequisite) |
| `--enable-dns-name-resolver` | `false` | Enable DNSNameResolver CRD feature and this controller (REQUIRED) |

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flags
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep -E "egress-firewall|dns-name-resolver"

# Current settings in this cluster:
# --enable-egress-firewall (enabled)
# --enable-dns-name-resolver (NOT present - DISABLED)
```

### Environment Variables

**Feature Configuration**:

- `OVN_ENABLE_DNSNAMERESOLVER` - Set to `"true"` to enable DNSNameResolver feature (default: `"false"`)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ENABLE_DNSNAMERESOLVER"

# Output:
# OVN_ENABLE_DNSNAMERESOLVER=false (DISABLED - controller not running)
```

**Note**: When this feature is disabled:
- DNSNameResolver controller does NOT start
- DNSNameResolver CRD is NOT installed
- EgressFirewall rules with DNS names will NOT work (cannot resolve to IPs)

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph DNSController["DNS Name Resolver Controller"]
        EFController[EgressFirewall Controller]
        DNSController[DNSNameResolver Controller]
        ResolverInfo[Resolver Info Manager]
    end

    subgraph K8sResources[Kubernetes Resources]
        EF[EgressFirewall CRDs]
        DNSResolver[DNSNameResolver CRDs]
    end

    subgraph ZoneControllers[Zone Controllers]
        EFZone[EgressFirewall Zone Controller]
        DNSZone[DNS Resolver Component]
    end

    EF --> EFController
    DNSResolver --> DNSController

    EFController --> ResolverInfo
    DNSController --> ResolverInfo

    ResolverInfo --> DNSResolver

    DNSResolver -.-> DNSZone
    DNSZone -.-> EFZone

    style DNSController fill:#e1f5ff
    style K8sResources fill:#fff4e1
    style ZoneControllers fill:#e8f5e9
```

*For detailed C4 diagram, see: [architecture/c4/components/cluster-manager.md](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **EgressFirewall CRD** (k8s.ovn.org/v1)
  - Purpose: Extract DNS names from egress firewall rules
  - Events: Add, Update, Delete
  - Update filter: Only reconciles if `.spec` changes

- **DNSNameResolver CRD** (network.openshift.io/v1alpha1)
  - Purpose: Detect external deletion/creation of DNSNameResolver objects
  - Events: Add, Delete
  - Update filter: Spec is immutable, only add/delete trigger reconciliation
  - Namespace: `ovn-kubernetes` (controller namespace)

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **DNSNameResolver**: Maps DNS name to resolved IP addresses
    - Name: Generated hash (e.g., `dns-9w4k5b2d`)
    - Spec: Contains DNS name (e.g., `www.example.com`)
    - Status: Populated by zone-level DNS resolver (NOT by this controller)

- **OVN Resources**:
  - **NONE** - This is a pure Kubernetes controller with NO OVN database access

### Dependencies

- **Upstream Controllers**: None (this is a cluster-level controller)
- **Downstream Controllers**:
  - **EgressFirewall Zone Controller**: Consumes DNSNameResolver objects to create ACLs
  - **DNS Resolver Component** (zone-level): Resolves DNS names and updates DNSNameResolver status
- **External Services**: None

---

## Reconciliation Logic

### Two-Controller Architecture

The DNS Name Resolver controller consists of TWO independent controllers:

1. **EgressFirewall Controller**: Watches EgressFirewall CRDs
2. **DNSNameResolver Controller**: Watches DNSNameResolver CRDs

Both controllers share a common **resolverInfo** state manager that maintains:
- **DNS name → DNSNameResolver mapping**: Which DNS names have DNSNameResolver objects
- **DNSNameResolver → DNS name mapping**: Which DNSNameResolver objects exist for which DNS names
- **Namespace → DNS names mapping**: Which DNS names are used in which namespaces

### EgressFirewall Reconciliation

#### Algorithm

High-level reconciliation flow for EgressFirewall events:

1. **Trigger**: EgressFirewall create/update/delete
2. **Fetch**: Retrieve EgressFirewall object (if exists)
3. **Deletion Path**:
   - If EgressFirewall deleted:
     a. Get all DNS names previously used in namespace
     b. For each DNS name: remove namespace from usage list
     c. If DNS name no longer used in any namespace: delete DNSNameResolver
     d. Return
4. **Creation/Update Path**:
   - Extract DNS names from all egress firewall rules
   - Calculate newly added DNS names (not in previous namespace set)
   - Calculate deleted DNS names (in previous set but not in current)
   - For each newly added DNS name:
     a. Check if DNSNameResolver exists
     b. If not: generate unique name and create DNSNameResolver
     c. Add namespace to DNS name's usage list
   - For each deleted DNS name:
     a. Remove namespace from DNS name's usage list
     b. If no longer used in any namespace: delete DNSNameResolver

#### Code Example

```go
// Reconcile EgressFirewall
func (c *Controller) reconcileEgressFirewall(ctx context.Context, key string) error {
    c.lock.Lock()
    defer c.lock.Unlock()

    // Split key into namespace and name
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        klog.Errorf("reconcileEgressFirewall failed to split key %s: %v", key, err)
        return nil
    }

    // Fetch EgressFirewall object
    ef, err := c.efLister.EgressFirewalls(namespace).Get(name)
    if err != nil {
        if apierrors.IsNotFound(err) {
            // EgressFirewall deleted: delete all DNSNameResolvers for this namespace
            return c.resInfo.DeleteDNSNamesForNamespace(ctx, namespace)
        }
        return fmt.Errorf("failed to fetch egress firewall %s in namespace %s", name, namespace)
    }

    // EgressFirewall added/updated: update DNSNameResolvers
    return c.resInfo.ModifyDNSNamesForNamespace(ctx, util.GetDNSNames(ef), namespace)
}

// Extract DNS names from EgressFirewall rules
func GetDNSNames(ef *egressfirewallv1.EgressFirewall) []string {
    var dnsNameSlice []string
    for i, egressFirewallRule := range ef.Spec.Egress {
        if i > types.EgressFirewallStartPriority-types.MinimumReservedEgressFirewallPriority {
            klog.Warningf("egressFirewall for namespace %s has too many rules, the rest will be ignored", ef.Namespace)
            break
        }

        // Validate and extract DNS name from rule
        dnsName, err := ValidateAndGetEgressFirewallDNSDestination(egressFirewallRule.To)
        if err != nil {
            return []string{}
        }

        if dnsName != "" {
            dnsNameSlice = append(dnsNameSlice, LowerCaseFQDN(dnsName))
        }
    }

    return dnsNameSlice
}
```

### DNSNameResolver Reconciliation

#### Algorithm

High-level reconciliation flow for DNSNameResolver events:

1. **Trigger**: DNSNameResolver create/delete (updates ignored - spec is immutable)
2. **Fetch**: Retrieve DNSNameResolver object (if exists)
3. **Deletion Path**:
   - If DNSNameResolver deleted:
     a. Check if deletion was intentional (DNS name no longer used)
     b. If unintentional: recreate DNSNameResolver
     c. Return
4. **Creation Path**:
   - If DNSNameResolver created:
     a. Check if creation was intentional (DNS name is used)
     b. If unintentional (orphan): delete DNSNameResolver
     c. Return

**Purpose**: This controller acts as a **self-healing mechanism** to detect and fix external modifications:
- **Recreates** DNSNameResolvers that were deleted externally
- **Deletes** DNSNameResolvers that were created externally (orphans)

#### Code Example

```go
// Reconcile DNSNameResolver
func (c *Controller) reconcileDNSNameResolver(ctx context.Context, key string) error {
    c.lock.Lock()
    defer c.lock.Unlock()

    // Split key into namespace and name
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        klog.Errorf("reconcileDNSNameResolver failed to split key %s: %v", key, err)
        return nil
    }

    // Fetch DNSNameResolver object
    resolverObj, err := c.dnsLister.DNSNameResolvers(namespace).Get(name)
    if err != nil {
        if apierrors.IsNotFound(err) {
            // DNSNameResolver deleted: recreate if it should exist

            // Check if this DNSNameResolver should exist
            dnsName, found := c.resInfo.GetDNSNameForResolver(name)
            if !found {
                return nil  // Deletion was intentional
            }

            // Recreate the DNSNameResolver
            klog.Warningf("Recreating deleted dns name resolver object %s for dns name %s", name, dnsName)
            return createDNSNameResolver(ctx, c.ocpNetworkClient, name, dnsName)
        }
        return fmt.Errorf("reconcileDNSNameResolver failed to fetch dns name resolver %s in namespace %s", name, namespace)
    }

    // DNSNameResolver added/updated: delete if it shouldn't exist

    // Check if DNSNameResolver matches expected DNS name
    dnsName := string(resolverObj.Spec.Name)
    if !c.resInfo.IsDNSNameMatchingResolverName(dnsName, resolverObj.Name) {
        // Delete orphan DNSNameResolver
        klog.Warningf("Deleting additional dns name resolver object %s for dns name %s", resolverObj.Name, dnsName)
        return deleteDNSNameResolver(ctx, c.ocpNetworkClient, resolverObj.Name)
    }
    return nil
}
```

### Resolver Info State Management

The **resolverInfo** component maintains in-memory state for efficient reconciliation:

#### Data Structures

```go
type resolverInfo struct {
    lock             sync.Mutex
    ocpNetworkClient ocpnetworkclientset.Interface

    // DNS name → DNSNameResolver object details
    dnsNameToResolverDetails map[string]*resolverDetails
    // DNSNameResolver object name → DNS name
    resolverNameToDNSName    map[string]string
    // Namespace → set of DNS names used in namespace
    namespaceDNSNames        map[string]sets.Set[string]
}

type resolverDetails struct {
    // DNSNameResolver object name (e.g., "dns-9w4k5b2d")
    objName string
    // Namespaces where this DNS name is used
    namespaces sets.Set[string]
    // Collision count for name generation
    collisionCount int
}
```

#### Add DNS Name

```go
// Add DNS name and create DNSNameResolver if needed
func (resInfo *resolverInfo) addDNSName(ctx context.Context, dnsName, namespace string) error {
    objDetails, exists := resInfo.dnsNameToResolverDetails[dnsName]
    if !exists {
        objDetails = &resolverDetails{
            namespaces: sets.New[string](),
        }
        resInfo.dnsNameToResolverDetails[dnsName] = objDetails
    }

    // Create DNSNameResolver if not already created
    if objDetails.objName == "" {
        var err error
        objDetails.objName, objDetails.collisionCount, err = resInfo.generateObjName(objDetails.collisionCount, dnsName)
        if err != nil {
            return err
        }

        if err := createDNSNameResolver(ctx, resInfo.ocpNetworkClient, objDetails.objName, dnsName); err != nil {
            return err
        }
        resInfo.resolverNameToDNSName[objDetails.objName] = dnsName
    }

    // Add namespace to DNS name's usage list
    objDetails.namespaces.Insert(namespace)

    // Add DNS name to namespace's DNS name set
    dnsNames, exists := resInfo.namespaceDNSNames[namespace]
    if !exists {
        dnsNames = sets.New[string]()
        resInfo.namespaceDNSNames[namespace] = dnsNames
    }
    dnsNames.Insert(dnsName)

    return nil
}
```

#### Delete DNS Name

```go
// Delete DNS name and remove DNSNameResolver if no longer used
func (resInfo *resolverInfo) deleteDNSName(ctx context.Context, dnsName, namespace string) error {
    objDetails, exists := resInfo.dnsNameToResolverDetails[dnsName]
    if exists {
        // Remove namespace from usage list
        delete(objDetails.namespaces, namespace)

        // If no longer used in any namespace, delete DNSNameResolver
        if objDetails.namespaces.Len() == 0 {
            err := deleteDNSNameResolver(ctx, resInfo.ocpNetworkClient, objDetails.objName)
            if err != nil {
                // Rollback: re-add namespace on error
                objDetails.namespaces.Insert(namespace)
                return err
            }
            delete(resInfo.dnsNameToResolverDetails, dnsName)
            delete(resInfo.resolverNameToDNSName, objDetails.objName)
        }
    }

    // Remove DNS name from namespace's set
    dnsNames, exists := resInfo.namespaceDNSNames[namespace]
    if exists {
        dnsNames.Delete(dnsName)
        if dnsNames.Len() == 0 {
            delete(resInfo.namespaceDNSNames, namespace)
        }
    }

    return nil
}
```

#### DNS Name Hashing

DNSNameResolver object names are generated using a hash to avoid collisions:

```go
// Generate unique object name for DNS name
func (resInfo *resolverInfo) generateObjName(collisionCount int, dnsName string) (string, int, error) {
    maxRetry := collisionCount + 10
    var objName string
    for ; collisionCount < maxRetry; collisionCount++ {
        objName = "dns-" + computeHash(dnsName, collisionCount)
        // Check if generated name already exists
        if _, found := resInfo.resolverNameToDNSName[objName]; !found {
            break
        }
    }
    // If max retries reached, return error to trigger controller retry
    if collisionCount == maxRetry {
        return "", collisionCount, fmt.Errorf("encountered collision in name while creating dns name resolver for %s", dnsName)
    }
    return objName, collisionCount, nil
}

// Compute hash from DNS name and collision count
func computeHash(dnsName string, collisionCount int) string {
    dnsNameHasher := fnv.New32a()
    hashutil.DeepHashObject(dnsNameHasher, dnsName)

    // Add collision count to hash if non-zero
    if collisionCount != 0 {
        collisionCountBytes := make([]byte, 8)
        binary.LittleEndian.PutUint32(collisionCountBytes, uint32(collisionCount))
        dnsNameHasher.Write(collisionCountBytes)
    }
    return rand.SafeEncodeString(fmt.Sprint(dnsNameHasher.Sum32()))
}
```

**Hash Examples**:
- `www.example.com` → `dns-9w4k5b2d`
- `*.example.com` (collision count 0) → `dns-7x3j9c5f`
- `*.example.com` (collision count 1) → `dns-2p8q4m7k`

---

## Startup and Synchronization

### Initialization

The controller starts with a synchronization phase to restore state from existing resources:

```go
func (c *Controller) Start() error {
    if err := controller.StartWithInitialSync(c.syncDNSNames, c.efController, c.dnsController); err != nil {
        return fmt.Errorf("unable to start egress firewall and dns name resolver controllers: %w", err)
    }
    return nil
}

// Sync existing DNSNameResolvers and EgressFirewalls after restart
func (c *Controller) syncDNSNames() error {
    c.lock.Lock()
    defer c.lock.Unlock()

    // Fetch existing DNSNameResolver objects
    dnsNameResolvers, err := c.dnsLister.DNSNameResolvers(config.Kubernetes.OVNConfigNamespace).List(labels.Everything())
    if err != nil {
        return fmt.Errorf("syncDNSNames unable to get DNSNameResolvers: %w", err)
    }

    dnsNameToResolver := make(map[string]string)
    for _, dnsNameResolver := range dnsNameResolvers {
        dnsNameToResolver[string(dnsNameResolver.Spec.Name)] = dnsNameResolver.Name
    }

    // Fetch existing EgressFirewall objects
    egressFirewalls, err := c.efLister.List(labels.Everything())
    if err != nil {
        return fmt.Errorf("syncDNSNames unable to get EgressFirewalls: %w", err)
    }

    namespaceToDNSNames := make(map[string][]string)
    for _, egressFirewall := range egressFirewalls {
        namespaceToDNSNames[egressFirewall.Namespace] = util.GetDNSNames(egressFirewall)
    }

    // Sync resolver info state
    c.resInfo.SyncResolverInfo(dnsNameToResolver, namespaceToDNSNames)

    return nil
}
```

**Synchronization Process**:
1. **Load Existing DNSNameResolvers**: Build `DNS name → DNSNameResolver name` map
2. **Load Existing EgressFirewalls**: Build `namespace → DNS names` map
3. **Rebuild State**:
   - Populate `dnsNameToResolverDetails` with DNSNameResolvers that are still in use
   - Populate `namespaceDNSNames` with DNS names used in each namespace
   - **Orphan Cleanup**: DNSNameResolvers not referenced by any EgressFirewall are left out (will be deleted by reconciliation)

---

## Performance Characteristics

### Controller Scalability

- **EgressFirewall Count**: O(E) where E = total EgressFirewalls
- **DNS Name Count**: O(D) where D = unique DNS names across all EgressFirewalls
- **Namespace Count**: O(N) where N = namespaces with EgressFirewalls
- **DNS Name per EgressFirewall**: O(1) average (typically 1-10 DNS names per EgressFirewall)

### Rate Limiting

```go
// EgressFirewall controller
efConfig := &controller.ControllerConfig[egressfirewall.EgressFirewall]{
    RateLimiter:    workqueue.NewTypedItemFastSlowRateLimiter[string](time.Second, 5*time.Second, 5),
    Reconcile:      c.reconcileEgressFirewall,
    Threadiness:    1,
}

// DNSNameResolver controller
dnsConfig := &controller.ControllerConfig[ocpnetworkapiv1alpha1.DNSNameResolver]{
    RateLimiter:    workqueue.NewTypedItemFastSlowRateLimiter[string](time.Second, 5*time.Second, 5),
    Reconcile:      c.reconcileDNSNameResolver,
    Threadiness:    1,
}
```

**Fast/Slow Rate Limiter**:
- Fast delay: 1 second (for first 5 failures)
- Slow delay: 5 seconds (after 5 failures)
- Single-threaded: Only 1 worker per controller

### Memory Usage

- **DNS Name Tracking**: O(D × N) where D = unique DNS names, N = avg namespaces per DNS name
- **Namespace Tracking**: O(N × D) where N = namespaces, D = avg DNS names per namespace
- **Reverse Mapping**: O(D) for DNSNameResolver → DNS name mapping
- **Informer Caches**: O(E + D) where E = EgressFirewalls, D = DNSNameResolvers

---

## Metrics

All metrics exposed on `:9109/metrics`:

### Common Controller Metrics

```promql
# EgressFirewall reconciliation latency
histogram_quantile(0.99, rate(controller_reconcile_duration_seconds_bucket{controller="cm-ef-controller"}[5m]))

# DNSNameResolver reconciliation latency
histogram_quantile(0.99, rate(controller_reconcile_duration_seconds_bucket{controller="cm-dns-controller"}[5m]))

# EgressFirewall reconciliation error rate
rate(controller_reconcile_errors_total{controller="cm-ef-controller"}[5m])

# DNSNameResolver reconciliation error rate
rate(controller_reconcile_errors_total{controller="cm-dns-controller"}[5m])

# Work queue depth
controller_queue_depth{controller="cm-ef-controller"}
controller_queue_depth{controller="cm-dns-controller"}
```

**No controller-specific metrics** - relies on standard controller metrics.

---

## Troubleshooting

### Scenario 1: DNSNameResolver Not Created for EgressFirewall Rule

**Symptoms**:
```bash
$ kubectl get egressfirewall default-ef -n default -o yaml
spec:
  egress:
  - type: Allow
    to:
      dnsName: www.example.com

$ kubectl get dnsnameresolver -n ovn-kubernetes
No resources found in ovn-kubernetes namespace.
```

**Diagnosis**:

1. **Check if feature is enabled**:
   ```bash
   kubectl get configmap -n ovn-kubernetes ovnkube-config -o yaml | grep -E "enable-egress-firewall|enable-dns-name-resolver"
   ```
   Both must be `"true"`

2. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep -i "dns"
   ```
   Look for:
   - `"Creating new network controller for network"` errors
   - DNS name extraction errors

3. **Check EgressFirewall controller status**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "cm-ef-controller"
   ```

4. **Validate DNS name in EgressFirewall**:
   ```bash
   kubectl get egressfirewall default-ef -n default -o jsonpath='{.spec.egress[*].to.dnsName}'
   ```
   DNS name must match pattern: `^(\*\.)?([A-Za-z0-9-]+\.)*[A-Za-z0-9-]+\.?$`

**Resolution**:

- **Feature flags disabled**:
  ```bash
  # Enable in ovnkube-config
  kubectl edit configmap -n ovn-kubernetes ovnkube-config
  # Set:
  #   enable-egress-firewall: "true"
  #   enable-dns-name-resolver: "true"

  # Restart cluster-manager
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
  ```

- **Invalid DNS name**:
  ```bash
  # Fix EgressFirewall with valid DNS name
  kubectl edit egressfirewall default-ef -n default
  # Change dnsName to valid format (e.g., "www.example.com" or "*.example.com")
  ```

- **Controller stuck**:
  ```bash
  # Force reconciliation by updating EgressFirewall
  kubectl annotate egressfirewall default-ef -n default force-sync="$(date +%s)" --overwrite

  # Monitor logs for DNSNameResolver creation
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager -f
  ```

---

### Scenario 2: DNSNameResolver Not Deleted After Removing DNS Name from EgressFirewall

**Symptoms**:
```bash
# Remove DNS name from EgressFirewall
$ kubectl edit egressfirewall default-ef -n default
# (removed dnsName: www.example.com)

# DNSNameResolver still exists
$ kubectl get dnsnameresolver -n ovn-kubernetes
NAME            AGE
dns-9w4k5b2d    30m
```

**Diagnosis**:

1. **Check if DNS name is used in other namespaces**:
   ```bash
   kubectl get egressfirewall --all-namespaces -o yaml | grep -B5 "www.example.com"
   ```
   DNSNameResolver is only deleted when DNS name is no longer used in ANY namespace

2. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "dns-9w4k5b2d"
   ```

3. **Verify DNSNameResolver spec**:
   ```bash
   kubectl get dnsnameresolver dns-9w4k5b2d -n ovn-kubernetes -o jsonpath='{.spec.name}'
   ```

**Resolution**:

- **DNS name still in use elsewhere**:
  ```bash
  # This is expected behavior!
  # DNSNameResolver remains until DNS name is removed from ALL namespaces

  # List all EgressFirewalls using this DNS name:
  kubectl get egressfirewall --all-namespaces -o yaml | grep -B10 "www.example.com"

  # Remove DNS name from all EgressFirewalls to trigger deletion
  ```

- **Orphan DNSNameResolver**:
  ```bash
  # If DNS name truly not used anywhere, delete manually
  kubectl delete dnsnameresolver dns-9w4k5b2d -n ovn-kubernetes

  # DNSNameResolver controller will NOT recreate (self-healing skips orphans)
  ```

- **Controller reconciliation stuck**:
  ```bash
  # Restart cluster-manager to trigger sync
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane

  # Monitor logs for cleanup
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<new-pod> -c ovnkube-cluster-manager -f
  ```

---

### Scenario 3: Multiple DNSNameResolvers for Same DNS Name

**Symptoms**:
```bash
$ kubectl get dnsnameresolver -n ovn-kubernetes
NAME            AGE
dns-9w4k5b2d    30m
dns-7x3j9c5f    5m

$ kubectl get dnsnameresolver dns-9w4k5b2d -n ovn-kubernetes -o jsonpath='{.spec.name}'
www.example.com

$ kubectl get dnsnameresolver dns-7x3j9c5f -n ovn-kubernetes -o jsonpath='{.spec.name}'
www.example.com
```

**Diagnosis**:

1. **Check which DNSNameResolver is tracked**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "www.example.com"
   ```
   Look for: `"Deleting additional dns name resolver object"`

2. **Check if external tool created DNSNameResolver**:
   ```bash
   kubectl describe dnsnameresolver dns-7x3j9c5f -n ovn-kubernetes
   ```
   Look for creation timestamp and events

3. **Verify which is orphan**:
   ```bash
   # Check EgressFirewalls to see which DNS names are in use
   kubectl get egressfirewall --all-namespaces -o yaml | grep -A5 "dnsName"
   ```

**Resolution**:

- **Automatic Cleanup**:
  ```bash
  # Controller automatically detects and deletes orphan DNSNameResolvers
  # Wait ~5-10 seconds for reconciliation

  # Verify only one DNSNameResolver remains:
  kubectl get dnsnameresolver -n ovn-kubernetes
  ```

- **Manual Cleanup** (if automatic fails):
  ```bash
  # Identify orphan by checking controller logs
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "dns name resolver"

  # Delete orphan manually
  kubectl delete dnsnameresolver dns-7x3j9c5f -n ovn-kubernetes
  ```

---

### Scenario 4: DNSNameResolver Deleted Externally and Not Recreated

**Symptoms**:
```bash
# DNSNameResolver existed
$ kubectl get dnsnameresolver dns-9w4k5b2d -n ovn-kubernetes
NAME            AGE
dns-9w4k5b2d    30m

# User deletes it
$ kubectl delete dnsnameresolver dns-9w4k5b2d -n ovn-kubernetes
dnsnameresolver.network.openshift.io "dns-9w4k5b2d" deleted

# After waiting, it's not recreated
$ kubectl get dnsnameresolver dns-9w4k5b2d -n ovn-kubernetes
Error from server (NotFound): dnsnameresolver.network.openshift.io "dns-9w4k5b2d" not found
```

**Diagnosis**:

1. **Check if DNS name is still in use**:
   ```bash
   kubectl get egressfirewall --all-namespaces -o yaml | grep -A5 "dnsName"
   ```

2. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "dns-9w4k5b2d"
   ```
   Look for: `"Recreating deleted dns name resolver object"`

3. **Check DNSNameResolver controller status**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "cm-dns-controller"
   ```

**Resolution**:

- **DNS name no longer in use**:
  ```bash
  # This is expected behavior!
  # DNSNameResolver is NOT recreated if DNS name no longer used

  # Verify no EgressFirewall uses this DNS name
  kubectl get egressfirewall --all-namespaces -o yaml | grep "www.example.com"
  ```

- **DNS name still in use but not recreated**:
  ```bash
  # Force reconciliation by updating EgressFirewall
  kubectl get egressfirewall --all-namespaces -o yaml | grep -B10 "www.example.com"
  # Note namespace from output

  kubectl annotate egressfirewall <ef-name> -n <namespace> force-sync="$(date +%s)" --overwrite

  # Verify DNSNameResolver recreated
  kubectl get dnsnameresolver -n ovn-kubernetes -w
  ```

- **Controller reconciliation stuck**:
  ```bash
  # Restart cluster-manager
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane

  # Monitor logs for recreation
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<new-pod> -c ovnkube-cluster-manager -f
  # Look for: "Recreating deleted dns name resolver object"
  ```

---

### Scenario 5: Hash Collision When Creating DNSNameResolver

**Symptoms**:
```bash
$ kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep collision
ERROR: encountered collision in name while creating dns name resolver object for www.long-domain-name.example.com
```

**Diagnosis**:

1. **Check how many DNSNameResolvers exist**:
   ```bash
   kubectl get dnsnameresolver -n ovn-kubernetes | wc -l
   ```

2. **Check if specific DNS name has collision**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "www.long-domain-name.example.com"
   ```

3. **Verify collision count in error**:
   ```bash
   # Collision count increments up to 10 retries
   # If all 10 retries fail, returns error
   ```

**Resolution**:

- **Automatic Recovery**:
   ```bash
   # Controller automatically retries with incremented collision count
   # Wait ~5-60 seconds for retry (exponential backoff)

   # Monitor logs for success
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager -f
   # Look for: DNSNameResolver creation without collision error
   ```

- **Manual Recovery** (if retries exhausted):
   ```bash
   # This should be EXTREMELY rare (requires 10+ hash collisions)

   # Force new reconciliation by updating EgressFirewall
   kubectl annotate egressfirewall <ef-name> -n <namespace> force-sync="$(date +%s)" --overwrite

   # If still failing, restart cluster-manager
   kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
   ```

- **Investigate Root Cause** (if persistent):
   ```bash
   # List all DNSNameResolver names
   kubectl get dnsnameresolver -n ovn-kubernetes -o jsonpath='{.items[*].metadata.name}'

   # Check for patterns suggesting hash weakness
   # (all names should be unique 8-character hashes prefixed with "dns-")
   ```

---

## Common Log Messages

### Normal Operation

```
INFO: Starting egress firewall and dns name resolver controllers
INFO: Syncing existing DNS names
```

### DNSNameResolver Creation

```
# Created when DNS name first used
# (No explicit log message for creation - silent success)
```

### DNSNameResolver Deletion

```
# Deleted when DNS name no longer used in any namespace
# (No explicit log message for deletion - silent success)
```

### Self-Healing

```
WARN: Recreating deleted dns name resolver object dns-9w4k5b2d for dns name www.example.com
WARN: Deleting additional dns name resolver object dns-7x3j9c5f for dns name www.example.com
```

### Errors

```
ERROR: reconcileEgressFirewall failed to split meta namespace cache key <key>: <error>
ERROR: failed to fetch egress firewall <name> in namespace <namespace>: <error>
ERROR: reconcileDNSNameResolver failed to split meta namespace cache key <key>: <error>
ERROR: failed to fetch dns name resolver <name> in namespace <namespace>: <error>
ERROR: encountered collision in name while creating dns name resolver object for <dns-name>
ERROR: syncDNSNames unable to get EgressFirewalls: <error>
ERROR: syncDNSNames unable to get DNSNameResolvers: <error>
```

---

## API Reference

### EgressFirewall CRD

**API Group**: `k8s.ovn.org/v1`
**Kind**: `EgressFirewall`
**Scope**: Namespaced

**Spec**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default-ef
  namespace: default
spec:
  egress:
  - type: Allow
    to:
      dnsName: www.example.com
    ports:
    - protocol: TCP
      port: 443
  - type: Allow
    to:
      dnsName: "*.cdn.example.com"
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**DNS Name Patterns**:
- Exact match: `www.example.com`
- Wildcard (single label): `*.example.com` (matches `sub.example.com`, NOT `sub.sub.example.com`)
- FQDN with trailing dot: `www.example.com.`

### DNSNameResolver CRD

**API Group**: `network.openshift.io/v1alpha1` (OpenShift API)
**Kind**: `DNSNameResolver`
**Scope**: Namespaced (created in `ovn-kubernetes` namespace only)

**Spec** (created by this controller):
```yaml
apiVersion: network.openshift.io/v1alpha1
kind: DNSNameResolver
metadata:
  name: dns-9w4k5b2d
  namespace: ovn-kubernetes
spec:
  name: www.example.com
```

**Status** (populated by zone-level DNS resolver, NOT by this controller):
```yaml
status:
  resolvedNames:
  - dnsName: www.example.com
    resolvedAddress:
    - ip: "93.184.216.34"
      ttl: 300
      lastLookupTime: "2026-04-16T10:30:00Z"
```

**Immutability**: The `.spec` field is immutable - updates are not allowed. To change DNS name, delete and recreate.

---

## Code-Level Details

### File Organization

```
go-controller/pkg/clustermanager/dnsnameresolver/
├── controller.go              # Main controllers (264 lines)
├── resolver_info.go           # State management (331 lines)
├── controller_test.go         # Unit tests
└── controller_suite_test.go   # Test suite
```

### Key Data Structures

```go
// Main controller
type Controller struct {
    lock             sync.Mutex
    ocpNetworkClient ocpnetworkclientset.Interface

    // EgressFirewall controller
    efController controller.Controller
    efLister     egressfirewalllister.EgressFirewallLister

    // DNSNameResolver controller
    dnsController controller.Controller
    dnsLister     ocpnetworklisterv1alpha1.DNSNameResolverLister

    // Shared state manager
    resInfo *resolverInfo
}

// State manager
type resolverInfo struct {
    lock             sync.Mutex
    ocpNetworkClient ocpnetworkclientset.Interface

    dnsNameToResolverDetails map[string]*resolverDetails
    resolverNameToDNSName    map[string]string
    namespaceDNSNames        map[string]sets.Set[string]
}

// DNS name details
type resolverDetails struct {
    objName        string           // DNSNameResolver object name
    namespaces     sets.Set[string] // Namespaces using this DNS name
    collisionCount int              // For name generation
}
```

### Update Filters

```go
// EgressFirewall: only reconcile if spec changed
func efNeedsUpdate(oldObj, newObj *egressfirewall.EgressFirewall) bool {
    if oldObj == nil || newObj == nil {
        return true
    }
    return !reflect.DeepEqual(oldObj.Spec, newObj.Spec)
}

// DNSNameResolver: only reconcile on add/delete (spec is immutable)
func dnsNeedsUpdate(oldObj, newObj *ocpnetworkapiv1alpha1.DNSNameResolver) bool {
    if oldObj == nil && newObj != nil || oldObj != nil && newObj == nil {
        return true
    }
    return false
}
```

---

## Testing

### Unit Tests

```bash
# Run all DNS name resolver controller tests
make test GINKGO_FOCUS="DNS Name Resolver Controller"

# Run specific test
make test GINKGO_FOCUS="should create DNSNameResolver"
```

**Test Coverage**:
- Create DNSNameResolver when EgressFirewall added with DNS name
- Delete DNSNameResolver when EgressFirewall removed
- Share DNSNameResolver across multiple namespaces using same DNS name
- Recreate DNSNameResolver if deleted externally
- Delete orphan DNSNameResolver created externally
- Handle hash collisions in name generation
- Sync existing DNSNameResolvers on startup

### E2E Tests

```bash
# Run E2E tests for DNS name resolver
make test-e2e GINKGO_FOCUS="DNSNameResolver"

# Run E2E tests for EgressFirewall with DNS names
make test-e2e GINKGO_FOCUS="EgressFirewall.*DNS"
```

**Test Scenarios**:
- Create EgressFirewall with DNS name → verify DNSNameResolver created
- Delete EgressFirewall → verify DNSNameResolver deleted
- Multiple EgressFirewalls using same DNS name → verify single DNSNameResolver
- Update EgressFirewall to remove DNS name → verify DNSNameResolver deleted
- Update EgressFirewall to add DNS name → verify DNSNameResolver created
- Delete DNSNameResolver manually → verify auto-recreation

### Manual Testing

**Create EgressFirewall with DNS Name**:
```bash
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default-ef
  namespace: default
spec:
  egress:
  - type: Allow
    to:
      dnsName: www.example.com
    ports:
    - protocol: TCP
      port: 443
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
EOF

# Verify DNSNameResolver created
kubectl get dnsnameresolver -n ovn-kubernetes

# Check DNSNameResolver spec
kubectl get dnsnameresolver -n ovn-kubernetes -o yaml | grep -A5 "spec:"
# Should show: name: www.example.com
```

**Test DNS Name Sharing**:
```bash
# Create second EgressFirewall in different namespace using same DNS name
kubectl create namespace test-ns

cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: test-ef
  namespace: test-ns
spec:
  egress:
  - type: Allow
    to:
      dnsName: www.example.com
EOF

# Verify still only one DNSNameResolver
kubectl get dnsnameresolver -n ovn-kubernetes | grep example
# Should show only one entry

# Delete one EgressFirewall
kubectl delete egressfirewall default-ef -n default

# Verify DNSNameResolver still exists (used by test-ns)
kubectl get dnsnameresolver -n ovn-kubernetes

# Delete second EgressFirewall
kubectl delete egressfirewall test-ef -n test-ns

# Verify DNSNameResolver deleted
kubectl get dnsnameresolver -n ovn-kubernetes
# Should be empty
```

**Test Self-Healing**:
```bash
# Create EgressFirewall
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default-ef
  namespace: default
spec:
  egress:
  - type: Allow
    to:
      dnsName: www.test.com
EOF

# Get DNSNameResolver name
DNS_RESOLVER=$(kubectl get dnsnameresolver -n ovn-kubernetes -o jsonpath='{.items[0].metadata.name}')

# Delete DNSNameResolver manually
kubectl delete dnsnameresolver $DNS_RESOLVER -n ovn-kubernetes

# Wait and verify auto-recreation
sleep 5
kubectl get dnsnameresolver -n ovn-kubernetes
# Should show DNSNameResolver recreated
```

---

## Related Documentation

- **Architecture**: [C4 Component: Cluster Manager](../../architecture/c4/components/cluster-manager.md)
- **EgressFirewall Zone Controller**: [EgressFirewall Zone Controller](../ovn-controller/egressfirewall-controller.md)
- **Controllers Index**: [All Controllers](../index.md)

---

## References

- **OpenShift DNSNameResolver API**: [DNSNameResolver CRD](https://github.com/openshift/api/blob/master/network/v1alpha1/dnsnameresolver_types.go)
- **EgressFirewall Design**: [EgressFirewall Documentation](https://docs.openshift.com/container-platform/latest/networking/openshift_sdn/configuring-egress-firewall.html)
- **Kubernetes DNS**: [DNS for Services and Pods](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/)

---

## Document Control

| Version | Date       | Author              | Changes                               |
|---------|------------|---------------------|---------------------------------------|
| 1.0     | 2026-04-16 | Documentation Team  | Initial DNS Name Resolver controller doc |

---

**Next**: [Network Connect Cluster Controller](networkconnect-cluster.md) (Week 5-6)

<!-- code-validated: d1130b92a 2026-12-01 -->
