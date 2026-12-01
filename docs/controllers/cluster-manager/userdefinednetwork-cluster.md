# User Defined Network Cluster Controller

> **Status**: Complete
> **Last Updated**: 2026-04-16
> **Author**: Documentation Team
> **Architecture Mode**: **Interconnect (DEFAULT)** - See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## Overview

**Purpose**: Manages User Defined Network (UDN) and Cluster User Defined Network (CUDN) Custom Resource lifecycle and creates NetworkAttachmentDefinition (NAD) manifests for secondary networks with Layer2, Layer3, or Localnet topology.

**Deployment**:
- **Component**: ovnkube-cluster-manager
- **Replicas**: 3 for HA with leader election (active-passive)
- **Scope**: Cluster-wide

**API Versions**:
- k8s.ovn.org/v1 (UserDefinedNetwork, ClusterUserDefinedNetwork)
- k8s.cni.cncf.io/v1 (NetworkAttachmentDefinition)

**Source Files**:
- Primary: `go-controller/pkg/clustermanager/userdefinednetwork/controller.go` (1065 lines)
- Supporting: `go-controller/pkg/clustermanager/userdefinednetwork/controller_helper.go` (204 lines)
- Supporting: `go-controller/pkg/clustermanager/userdefinednetwork/nad.go` (56 lines)
- Manager: `go-controller/pkg/clustermanager/user_defined_network_cluster_manager.go` (163 lines)
- Tests: `go-controller/pkg/clustermanager/userdefinednetwork/controller_test.go`

**Metrics Endpoint**: address given with `--metrics-bind-address` (no built-in default); `<node IP>:9411` when started by `ovnkube.sh ovn-cluster-manager` (helm deployment; the port is fixed in the script)

---

## Configuration

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-preconfigured-udn-addresses` | `false` | Enable workloads to connect to user-defined networks with preconfigured addresses |
| `--advertised-udn-isolation-mode` | `"strict"` | Pod isolation for BGP advertised UDN networks. Valid values: `strict`, `loose` |
| `--enable-dynamic-udn-allocation` | `false` | Enable dynamic UDN allocation feature |
| `--udn-deletion-grace-period` | `2m0s` | Delay before removing a UDN when using dynamic allocation |
| `--udn-allowed-default-services` | `"default/kubernetes,kube-system/kube-dns"` | List of default cluster network services accessible from primary UDNs (comma-separated `namespace/service` names) |

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flags
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep udn

# Current settings in this cluster:
# --advertised-udn-isolation-mode=strict
# --udn-deletion-grace-period (default: 2m0s)
```

### Environment Variables

**UDN Feature Configuration**:

- `OVN_PRE_CONF_UDN_ADDR_ENABLE` - Set to `"true"` to enable preconfigured UDN addresses (default: unset/false)
- `OVN_DYNAMIC_UDN_ALLOCATION` - Set to `"true"` to enable dynamic UDN allocation (default: `"false"`)
- `OVN_DYNAMIC_UDN_GRACE_PERIOD` - Grace period duration (default: `"120s"`)
- `OVN_ADVERTISED_UDN_ISOLATION_MODE` - Isolation mode for BGP advertised UDNs: `"strict"` or `"loose"` (default: `"strict"`)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_.*UDN"

# Output:
# OVN_PRE_CONF_UDN_ADDR_ENABLE=
# OVN_DYNAMIC_UDN_ALLOCATION=false
# OVN_DYNAMIC_UDN_GRACE_PERIOD=120s
# OVN_ADVERTISED_UDN_ISOLATION_MODE=strict
```

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph UDNController["User Defined Network Controller"]
        UDNReconciler[UDN Reconciler]
        CUDNReconciler[CUDN Reconciler]
        NADNotifier[NAD Notifier]
        NSNotifier[Namespace Notifier]
        VTEPNotifier[VTEP Notifier]
        VIDAllocator[VID Allocator]
        NSTracker[Namespace Tracker]
    end

    subgraph K8sResources[Kubernetes Resources]
        UDN[UserDefinedNetwork CRD]
        CUDN[ClusterUserDefinedNetwork CRD]
        NAD[NetworkAttachmentDefinition]
        NS[Namespace]
        Pod[Pod]
        VTEP[VTEP CRD]
    end

    subgraph NetworkMgr[Network Manager]
        NetCtrl[Network Controllers]
    end

    UDN --> UDNReconciler
    CUDN --> CUDNReconciler
    NAD --> NADNotifier
    NS --> NSNotifier
    VTEP --> VTEPNotifier

    UDNReconciler --> NAD
    CUDNReconciler --> NAD
    CUDNReconciler --> VIDAllocator
    CUDNReconciler --> NSTracker

    NADNotifier --> UDNReconciler
    NADNotifier --> CUDNReconciler
    NSNotifier --> CUDNReconciler
    VTEPNotifier --> CUDNReconciler

    UDNReconciler -.-> NetCtrl
    CUDNReconciler -.-> NetCtrl

    UDNReconciler --> Pod
    CUDNReconciler --> Pod

    style UDNController fill:#e1f5ff
    style K8sResources fill:#fff4e1
    style NetworkMgr fill:#e8f5e9
```

*For detailed C4 diagram, see: [architecture/c4/components/cluster-manager.md](../../architecture/c4/components/cluster-manager.md)*

### Watches

Resources monitored by this controller:

- **UserDefinedNetwork CRD** (namespace-scoped)
  - Purpose: Namespace-scoped secondary network definition
  - Events: Add, Update, Delete
  - Creates NAD in the same namespace as UDN

- **ClusterUserDefinedNetwork CRD** (cluster-scoped)
  - Purpose: Cluster-wide secondary network definition
  - Events: Add, Update, Delete
  - Creates NADs in all namespaces matching NamespaceSelector

- **NetworkAttachmentDefinition** (NAD)
  - Purpose: Track NAD lifecycle and ownership
  - Events: Add, Update, Delete
  - Re-reconciles owning UDN/CUDN when NAD changes

- **Namespace**
  - Purpose: Dynamic NAD creation for CUDN when namespace labels change
  - Events: Add, Update
  - Only for CUDN: re-evaluates which namespaces match CUDN selector

- **Pod**
  - Purpose: Validate NAD not in use before deletion
  - Events: List only (during deletion validation)
  - Prevents NAD deletion if pods are attached

- **VTEP CRD** (EVPN only)
  - Purpose: Validate VTEP exists for EVPN networks
  - Events: Add, Update, Delete
  - Re-reconciles CUDNs referencing the VTEP

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - **NetworkAttachmentDefinition**: CNI configuration manifest for secondary networks
  - **UserDefinedNetwork.Status**: NetworkCreated condition (True/False)
  - **ClusterUserDefinedNetwork.Status**: NetworkCreated condition with affected namespaces

- **OVN Resources**:
  - **NONE** - This is a cluster-level coordination controller with NO OVN database access
  - Zone controllers create OVN resources based on NADs

- **VID Allocator State**:
  - **EVPN VID Allocations**: Cluster-wide VLAN ID allocations (1-4094) for EVPN MAC-VRF and IP-VRF
  - **VID Reservations**: VID 0 and VID 1 are reserved (IEEE 802.1Q standard)

### Dependencies

- **Upstream Controllers**: None (this is a cluster-level controller)
- **Downstream Controllers**:
  - **Network Manager**: Starts/stops network controllers based on NAD creation/deletion
  - **Zone Network Controllers**: Consume NADs to create network topology in local NBDB
- **External Services**: None

---

## Reconciliation Logic

### UserDefinedNetwork (UDN) Reconciliation

#### Algorithm

High-level reconciliation flow for namespace-scoped UDN:

1. **Trigger**: UDN create/update/delete or NAD change
2. **Fetch**: Retrieve UDN from lister (if exists)
3. **Deletion Path**:
   - If DeletionTimestamp is set:
     a. Delete NAD in the same namespace
     b. Wait for network controller to stop (via NetworkManager.GetActiveNetwork)
     c. Remove finalizer from UDN
     d. Decrement UDN count metric
     e. Return
4. **Creation/Update Path**:
   - If finalizer not present:
     a. Add finalizer to UDN
     b. Increment UDN count metric
   - Render NAD manifest from UDN spec
   - Allocate EVPN VIDs if needed (for EVPN transport)
   - Create or update NAD in UDN namespace
5. **Status Update**:
   - Set NetworkCreated condition to True if NAD created successfully
   - Set NetworkCreated condition to False if sync error or NAD deleted
6. **Error Handling**:
   - Sync error and status update error are joined and returned; the work queue retries indefinitely with exponential backoff (100ms base, 5s cap)
   - This includes the "network in use" error, since nothing enqueues the UDN when its last pod leaves or its network controller stops

#### Code Example

```go
// Reconcile UDN by creating/updating/deleting NAD
func (c *Controller) reconcileUDN(ctx context.Context, key string) error {
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }

    udn, err := c.udnLister.UserDefinedNetworks(namespace).Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to get UserDefinedNetwork %q from cache: %v", key, err)
    }

    udnCopy := udn.DeepCopy()

    nadCopy, syncErr := c.syncUserDefinedNetwork(ctx, udnCopy)

    updateStatusErr := c.updateUserDefinedNetworkStatus(ctx, udnCopy, nadCopy, syncErr)

    return errors.Join(syncErr, updateStatusErr)
}

// Sync NAD for UDN
func (c *Controller) syncUserDefinedNetwork(ctx context.Context, udn *userdefinednetworkv1.UserDefinedNetwork) (*netv1.NetworkAttachmentDefinition, error) {
    if udn == nil {
        return nil, nil
    }

    var role, topology string
    if udn.Spec.Layer2 != nil {
        role = string(udn.Spec.Layer2.Role)
    } else if udn.Spec.Layer3 != nil {
        role = string(udn.Spec.Layer3.Role)
    }
    topology = string(udn.Spec.Topology)

    if !udn.DeletionTimestamp.IsZero() { // udn is being  deleted
        if controllerutil.ContainsFinalizer(udn, template.FinalizerUserDefinedNetwork) {
            if err := c.deleteNAD(ctx, udn, udn.Namespace); err != nil {
                return nil, fmt.Errorf("failed to delete NetworkAttachmentDefinition [%s/%s]: %w", udn.Namespace, udn.Name, err)
            }

            // Ensure that the network controller is stopped(GetActiveNetwork returns nil) before allowing the UDN
            // to be removed.
            if c.networkManager.GetActiveNetwork(util.GenerateUDNNetworkName(udn.Namespace, udn.Name)) != nil {
                return nil, &networkInUseError{err: fmt.Errorf("cannot remove UDN, controller for network %s is still running", util.GenerateUDNNetworkName(udn.Namespace, udn.Name))}
            }

            controllerutil.RemoveFinalizer(udn, template.FinalizerUserDefinedNetwork)
            udn, err := c.udnClient.K8sV1().UserDefinedNetworks(udn.Namespace).Update(ctx, udn, metav1.UpdateOptions{})
            if err != nil {
                return nil, fmt.Errorf("failed to remove finalizer to UserDefinedNetwork: %w", err)
            }
            klog.Infof("Finalizer removed from UserDefinedNetworks [%s/%s]", udn.Namespace, udn.Name)
            metrics.DecrementUDNCount(role, topology)
            metrics.DeleteDynamicUDNNodeCount(util.GenerateUDNNetworkName(udn.Namespace, udn.Name))

            if config.Metrics.EnableScaleMetrics {
                // Clean up UDN metric time series to prevent cardinality explosion
                networkName := util.GenerateUDNNetworkName(udn.Namespace, udn.Name)
                metrics.CleanupUDNMetrics(networkName)
            }
        }

        return nil, nil
    }

    if finalizerAdded := controllerutil.AddFinalizer(udn, template.FinalizerUserDefinedNetwork); finalizerAdded {
        udn, err := c.udnClient.K8sV1().UserDefinedNetworks(udn.Namespace).Update(ctx, udn, metav1.UpdateOptions{})
        if err != nil {
            return nil, fmt.Errorf("failed to add finalizer to UserDefinedNetwork: %w", err)
        }
        klog.Infof("Added Finalizer to UserDefinedNetwork [%s/%s]", udn.Namespace, udn.Name)
        metrics.IncrementUDNCount(role, topology)
    }

    return c.updateNAD(ctx, udn, udn.Namespace)
}
```

### ClusterUserDefinedNetwork (CUDN) Reconciliation

#### Algorithm

High-level reconciliation flow for cluster-scoped CUDN:

1. **Trigger**: CUDN create/update/delete, NAD change, or Namespace label change
2. **Fetch**: Retrieve CUDN from lister (if exists)
3. **Namespace Tracking**: Lock namespace tracker (map of CUDN → affected namespaces)
4. **Deletion Path**:
   - If DeletionTimestamp is set:
     a. Delete NADs in all affected namespaces
     b. Wait for network controller to stop
     c. Remove finalizer from CUDN
     d. `releaseClusterUDN`: delete namespace tracker entry, uncount the CUDN metric, release EVPN VIDs and VNI reservations
     e. Return
5. **Creation/Update Path**:
   - If finalizer not present:
     a. Add finalizer to CUDN
     b. Increment CUDN count metric
   - Reject `spec.uplinks` when the Uplink feature is disabled
   - Apply the EVPN validation result computed by `validateEVPN` (feature enabled, local gateway mode, VTEP exists and is accepted). If the VTEP is not accepted but NADs already exist, the existing NADs are left untouched
   - Get selected namespaces matching NamespaceSelector
   - Calculate namespace diff:
     - **To delete**: Namespaces in tracker but not in selected set
     - **To update**: Namespaces in selected set
   - Delete NADs in obsolete namespaces
   - Create/update NADs in selected namespaces
   - Update namespace tracker
6. **Status Update**:
   - Set NetworkCreated condition with list of affected namespaces
   - Set condition to False if VTEP not found (with specific reason)
   - Set condition to False if other sync error
7. **Error Handling**:
   - If VTEP not found or not accepted: update status, do NOT re-queue (VTEPNotifier will trigger reconciliation)
   - Otherwise (including "network in use"): return sync error and status update error; the work queue retries with exponential backoff (100ms base, 5s cap)
   - A CUDN that disappeared without the finalizer is released with `releaseClusterUDN`
   - The `TransportAccepted` condition is computed by `setTransportStatusCondition` and written together with `NetworkCreated`

#### Code Example

```go
// Reconcile CUDN by creating/updating/deleting NADs in selected namespaces
func (c *Controller) reconcileCUDN(ctx context.Context, key string) error {
    _, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }

    cudn, err := c.cudnLister.Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to get ClusterUserDefinedNetwork %q from cache: %v", key, err)
    }
    if cudn == nil {
        // A CUDN can disappear without this controller's finalizer; release
        // whatever this controller still holds for it.
        c.namespaceTrackerLock.Lock()
        c.releaseClusterUDN(name)
        c.namespaceTrackerLock.Unlock()
        return nil
    }

    cudnCopy := cudn.DeepCopy()

    // Validate EVPN configuration once and pass the result to both sync and
    // transport status so they see the same VTEP snapshot.
    evpnErr := c.validateEVPN(cudnCopy)

    nads, syncErr := c.syncClusterUDN(ctx, cudnCopy, evpnErr)

    // Set transport status condition (TransportAccepted) on cudnCopy
    // The actual status update will be performed by updateClusterUDNStatus() below
    transportUpdated, transportErr := c.setTransportStatusCondition(cudnCopy, evpnErr)
    if transportErr != nil {
        return fmt.Errorf("failed to validate transport for ClusterUserDefinedNetwork %q: %v", cudnCopy.Name, transportErr)
    }

    // Update status with ALL conditions (TransportAccepted + NetworkCreated) in a single API call
    updateStatusErr := c.updateClusterUDNStatus(ctx, cudnCopy, nads, syncErr, transportUpdated)

    // vtepNotFoundError / vtepNotAcceptedError are non-fatal: the status has
    // been updated to reflect the VTEP issue, and the VTEPNotifier will
    // re-queue this CUDN when the VTEP is created or becomes accepted.
    var vtepNotFound *vtepNotFoundError
    var vtepNotAccepted *vtepNotAcceptedError
    if errors.As(syncErr, &vtepNotFound) || errors.As(syncErr, &vtepNotAccepted) {
        return updateStatusErr
    }

    return errors.Join(syncErr, updateStatusErr)
}

// Sync NADs for CUDN in all selected namespaces
func (c *Controller) syncClusterUDN(ctx context.Context, cudn *userdefinednetworkv1.ClusterUserDefinedNetwork, evpnErr error) ([]netv1.NetworkAttachmentDefinition, error) {
    c.namespaceTrackerLock.Lock()
    defer c.namespaceTrackerLock.Unlock()

    if cudn == nil {
        return nil, nil
    }

    cudnName := cudn.Name
    affectedNamespaces := c.namespaceTracker[cudnName]

    if !cudn.DeletionTimestamp.IsZero() {
        if controllerutil.ContainsFinalizer(cudn, template.FinalizerUserDefinedNetwork) {
            var errs []error
            for _, nsToDelete := range sets.List(affectedNamespaces) {
                if err := c.deleteNAD(ctx, cudn, nsToDelete); err != nil {
                    errs = append(errs, fmt.Errorf("failed to delete NetworkAttachmentDefinition [%s/%s]: %w",
                        nsToDelete, cudnName, err))
                } else {
                    c.namespaceTracker[cudnName].Delete(nsToDelete)
                }
            }

            if len(errs) > 0 {
                return nil, errors.Join(errs...)
            }

            // Ensure that the network controller is stopped(GetActiveNetwork returns nil) before allowing the cUDN
            // to be removed.
            if c.networkManager.GetActiveNetwork(util.GenerateCUDNNetworkName(cudn.Name)) != nil {
                return nil, &networkInUseError{err: fmt.Errorf("cannot remove cluster UDN, controller for network %s is still running", util.GenerateCUDNNetworkName(cudn.Name))}
            }

            var err error
            controllerutil.RemoveFinalizer(cudn, template.FinalizerUserDefinedNetwork)
            cudn, err = c.udnClient.K8sV1().ClusterUserDefinedNetworks().Update(ctx, cudn, metav1.UpdateOptions{})
            if err != nil {
                return nil, fmt.Errorf("failed to remove finalizer from ClusterUserDefinedNetwork %q: %w",
                    cudnName, err)
            }
            klog.Infof("Finalizer removed from ClusterUserDefinedNetwork %q", cudn.Name)
            c.releaseClusterUDN(cudnName)
        }

        return nil, nil
    }

    // The Uplink is always a part of the CUDN CRD, but it is optional.
    // Reject a CUDN that references an Uplink while the feature is disabled instead of silently ignoring spec.uplinks.
    if len(cudn.Spec.Uplinks) > 0 && !util.IsUplinkEnabled() {
        return nil, fmt.Errorf("spec.uplinks is set but the Uplink feature is disabled, ignoring this CUDN")
    }

    if _, exist := c.namespaceTracker[cudnName]; !exist {
        c.namespaceTracker[cudnName] = sets.Set[string]{}
    }

    if finalizerAdded := controllerutil.AddFinalizer(cudn, template.FinalizerUserDefinedNetwork); finalizerAdded {
        var err error
        cudn, err = c.udnClient.K8sV1().ClusterUserDefinedNetworks().Update(ctx, cudn, metav1.UpdateOptions{})
        if err != nil {
            return nil, fmt.Errorf("failed to add finalizer to ClusterUserDefinedNetwork %q: %w", cudnName, err)
        }
        klog.Infof("Added Finalizer to ClusterUserDefinedNetwork %q", cudnName)
        c.cudnMetricCounted(cudnName, &cudn.Spec.Network)
    }

    if evpnErr != nil {
        var vtepNA *vtepNotAcceptedError
        if errors.As(evpnErr, &vtepNA) && len(c.namespaceTracker[cudnName]) > 0 {
            // NADs already exist — don't tear down the working network,
            // but also don't propagate any further changes (spec updates,
            // new namespaces, etc.) while the VTEP is unhealthy.
            // Return the existing NADs so NetworkCreated stays True.
            klog.Warningf("VTEP %q is not accepted; freezing NADs for ClusterUserDefinedNetwork %q until VTEP is accepted again", vtepNA.vtepName, cudnName)
            return c.getExistingNADs(cudn, c.namespaceTracker[cudnName])
        }
        return nil, evpnErr
    }

    selectedNamespaces, err := c.getSelectedNamespaces(cudn.Spec.NamespaceSelector)
    if err != nil {
        return nil, fmt.Errorf("failed to get selected namespaces: %w", err)
    }

    var errs []error
    for _, nsToDelete := range sets.List(affectedNamespaces.Difference(selectedNamespaces)) {
        if err := c.deleteNAD(ctx, cudn, nsToDelete); err != nil {
            errs = append(errs, fmt.Errorf("failed to delete NetworkAttachmentDefinition [%s/%s]: %w",
                nsToDelete, cudnName, err))
        } else {
            c.namespaceTracker[cudnName].Delete(nsToDelete)
        }
    }

    var nads []netv1.NetworkAttachmentDefinition
    for nsToUpdate := range selectedNamespaces {
        nad, err := c.updateNAD(ctx, cudn, nsToUpdate)
        if err != nil {
            errs = append(errs, err)
        } else {
            c.namespaceTracker[cudn.Name].Insert(nsToUpdate)
            nads = append(nads, *nad)
        }
    }

    return nads, errors.Join(errs...)
}
```

### NAD Creation/Update Logic

#### Primary Network Validation

For primary networks (Role=Primary), `updateNAD` requires the UDN namespace label and `createNAD` enforces (best effort, from the informer cache, under `createNetworkLock`) that only ONE primary NAD can exist per namespace:

```go
// NAD create/update
func (c *Controller) updateNAD(ctx context.Context, obj client.Object, namespace string) (_ *netv1.NetworkAttachmentDefinition, err error) {
    start := time.Now()
    defer func() {
        if err != nil || !config.Metrics.EnableScaleMetrics {
            return
        }
        duration := time.Since(start)
        // Record workflow phase metric for NAD sync
        // Use network-scoped name to avoid collisions between same-name UDNs in different namespaces
        networkName := obj.GetName()
        switch o := obj.(type) {
        case *userdefinednetworkv1.UserDefinedNetwork:
            networkName = util.GenerateUDNNetworkName(o.Namespace, o.Name)
        case *userdefinednetworkv1.ClusterUserDefinedNetwork:
            networkName = util.GenerateCUDNNetworkName(o.Name)
        }
        metrics.RecordUDNNADSyncDuration(networkName, duration.Seconds())
    }()
    if utiludn.IsPrimaryNetwork(template.GetSpec(obj)) {
        // check if required UDN label is on namespace
        ns, err := c.namespaceInformer.Lister().Get(namespace)
        if err != nil {
            return nil, fmt.Errorf("failed to get namespace %q: %w", namespace, err)
        }

        if _, exists := ns.Labels[types.RequiredUDNNamespaceLabel]; !exists {
            // No Required label set on namespace while trying to render NAD for primary network on this namespace
            return nil, util.NewInvalidPrimaryNetworkError(namespace)
        }
    }

    existingNAD, err := c.nadLister.NetworkAttachmentDefinitions(namespace).Get(obj.GetName())
    if err != nil && !apierrors.IsNotFound(err) {
        return nil, fmt.Errorf("failed to get NetworkAttachmentDefinition %s/%s from cache: %v", namespace, obj.GetName(), err)
    }

    renderOpts, err := c.allocateEVPNIDsIfNeeded(obj)
    if err != nil {
        return nil, fmt.Errorf("failed to allocate EVPN IDs: %w", err)
    }

    desiredNAD, err := c.renderNadFn(obj, namespace, renderOpts...)
    if err != nil {
        return nil, fmt.Errorf("failed to generate NetworkAttachmentDefinition: %w", err)
    }

    nadCopy := existingNAD.DeepCopy()

    if nadCopy == nil {
        nadCopy, err = c.createNAD(ctx, obj, namespace, desiredNAD)
        if err != nil {
            return nil, err
        }
        klog.Infof("Created NetworkAttachmentDefinition [%s/%s]", nadCopy.Namespace, nadCopy.Name)
    }

    if !metav1.IsControlledBy(nadCopy, obj) {
        return nil, fmt.Errorf("foreign NetworkAttachmentDefinition with the desired name already exist [%s/%s]", nadCopy.Namespace, nadCopy.Name)
    }

    if nadCopy.Spec.Config != desiredNAD.Spec.Config || !reflect.DeepEqual(nadCopy.Labels, desiredNAD.Labels) {
        nadCopy.Spec.Config = desiredNAD.Spec.Config
        nadCopy.Labels = desiredNAD.Labels
        nadCopy, err = c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(namespace).
            Update(ctx, nadCopy, metav1.UpdateOptions{})
        if err != nil {
            return nil, fmt.Errorf("failed to update NetworkAttachmentDefinition: %w", err)
        }
    }

    return c.applyNADAnnotations(ctx, nadCopy, desiredNAD.Annotations)
}

// NAD creation with primary network validation
func (c *Controller) createNAD(ctx context.Context, obj client.Object, namespace string, desiredNAD *netv1.NetworkAttachmentDefinition) (*netv1.NetworkAttachmentDefinition, error) {
    // Serialize the primary-network check and creation with other NAD creators.
    c.createNetworkLock.Lock()
    defer c.createNetworkLock.Unlock()

    if utiludn.IsPrimaryNetwork(template.GetSpec(obj)) {
        actualNads, err := c.nadLister.NetworkAttachmentDefinitions(namespace).List(labels.Everything())
        if err != nil {
            return nil, fmt.Errorf("failed to list NetworkAttachmentDefinition: %w", err)
        }
        // The informer cache makes this a best-effort check for an existing primary NAD.
        if err := PrimaryNetAttachDefNotExist(actualNads); err != nil {
            return nil, err
        }
    }

    if cudn, ok := obj.(*userdefinednetworkv1.ClusterUserDefinedNetwork); ok {
        c.namespaceTracker[cudn.Name].Insert(namespace)
    }
    newNAD, err := c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(namespace).Create(ctx, desiredNAD, metav1.CreateOptions{})
    if err != nil {
        return nil, fmt.Errorf("failed to create NetworkAttachmentDefinition: %w", err)
    }

    return newNAD, nil
}
```

### NAD Deletion Logic

NAD deletion is protected by a "network in use" check that prevents deletion if pods are attached:

```go
// Delete NAD with network-in-use validation
func (c *Controller) deleteNAD(ctx context.Context, obj client.Object, namespace string) error {
    nad, err := c.nadLister.NetworkAttachmentDefinitions(namespace).Get(obj.GetName())
    if err != nil {
        if !apierrors.IsNotFound(err) {
            return fmt.Errorf("failed to get NetworkAttachmentDefinition %s/%s from cache: %v", namespace, obj.GetName(), err)
        }
        // Informer caches may lag object creation/deletion. Confirm a cache miss against the API
        // before treating the NAD as absent and allowing cleanup bookkeeping to proceed.
        nad, err = c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(namespace).Get(ctx, obj.GetName(), metav1.GetOptions{})
        if err != nil {
            if apierrors.IsNotFound(err) {
                return nil
            }
            return fmt.Errorf("failed to get NetworkAttachmentDefinition %s/%s from api: %v", namespace, obj.GetName(), err)
        }
    }
    nadCopy := nad.DeepCopy()

    if nadCopy == nil ||
        !metav1.IsControlledBy(nadCopy, obj) ||
        !controllerutil.ContainsFinalizer(nadCopy, template.FinalizerUserDefinedNetwork) {
        return nil
    }

    pods, err := c.podInformer.Lister().Pods(nadCopy.Namespace).List(labels.Everything())
    if err != nil {
        return fmt.Errorf("failed to list pods at target namespace %q: %w", nadCopy.Namespace, err)
    }
    // This is best-effort check no pod using the subject NAD,
    // noting prevent a from being pod creation right after this check.
    if err := NetAttachDefNotInUse(nadCopy, pods); err != nil {
        return &networkInUseError{err: err}
    }

    controllerutil.RemoveFinalizer(nadCopy, template.FinalizerUserDefinedNetwork)
    updatedNAD, err := c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(nadCopy.Namespace).Update(ctx, nadCopy, metav1.UpdateOptions{})
    if err != nil {
        return fmt.Errorf("failed to remove NetworkAttachmentDefinition finalizer: %w", err)
    }
    klog.Infof("Finalizer removed from NetworkAttachmentDefinition [%s/%s]", updatedNAD.Namespace, updatedNAD.Name)

    err = c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(updatedNAD.Namespace).Delete(ctx, updatedNAD.Name, metav1.DeleteOptions{})
    if err != nil && !apierrors.IsNotFound(err) {
        return err
    }
    klog.Infof("Deleted NetworkAttachmetDefinition [%s/%s]", updatedNAD.Namespace, updatedNAD.Name)

    return nil
}

// Check if NAD is in use by any pod
func NetAttachDefNotInUse(nad *netv1.NetworkAttachmentDefinition, pods []*corev1.Pod) error {
    nadName := util.GetNADName(nad.Namespace, nad.Name)
    var connectedPods []string
    for _, pod := range pods {
        podNetworks, err := util.UnmarshalPodAnnotationAllNetworks(pod.Annotations)
        if err != nil && !util.IsAnnotationNotSetError(err) {
            return fmt.Errorf("failed to verify NAD not in use [%[1]s/%[2]s]: failed to unmarshal pod annotation [%[1]s/%[3]s]: %[4]w",
                nad.Namespace, nad.Name, pod.Name, err)
        }
        if _, ok := podNetworks[nadName]; ok {
            connectedPods = append(connectedPods, pod.Namespace+"/"+pod.Name)
        }
    }
    if len(connectedPods) > 0 {
        // Sort the connected pods to ensure a consistent error
        slices.Sort(connectedPods)
        return fmt.Errorf("network in use by the following pods: %v", connectedPods)
    }
    return nil
}
```

### EVPN VID Allocation

For EVPN networks, the controller allocates cluster-wide VLAN IDs (VIDs) for MAC-VRF and IP-VRF and reserves the VNIs per VTEP (`reserveVNIs`), so that two networks sharing a VTEP cannot use the same VNI:

#### VID Allocation Algorithm

```go
// Allocate VIDs and reserve VNIs for EVPN networks
func (c *Controller) allocateEVPNIDsIfNeeded(obj client.Object) ([]template.RenderOption, error) {
    spec := template.GetSpec(obj)
    if spec.GetTransport() != userdefinednetworkv1.TransportOptionEVPN {
        return nil, nil
    }

    // EVPN transport is requested - ensure the feature is enabled.
    if !util.IsEVPNEnabled() {
        return nil, fmt.Errorf("EVPN transport requested but EVPN feature is not enabled")
    }

    evpnCfg := spec.GetEVPN()
    if evpnCfg == nil {
        return nil, nil
    }

    networkName := obj.GetName()

    // ptr.Deref yields zero-value VRFConfig for nil VRFs, reserveVNIs skips VNI 0
    if err := c.reserveVNIs(networkName, evpnCfg.VTEP, ptr.Deref(evpnCfg.MACVRF, userdefinednetworkv1.VRFConfig{}).VNI, ptr.Deref(evpnCfg.IPVRF, userdefinednetworkv1.VRFConfig{}).VNI); err != nil {
        return nil, fmt.Errorf("failed to reserve VNIs: %w", err)
    }

    var macVRFVID, ipVRFVID int
    // Allocate VID for MAC-VRF if present
    if evpnCfg.MACVRF != nil {
        vid, err := c.vidAllocator.AllocateID(macVRFKey(networkName))
        if err != nil {
            return nil, fmt.Errorf("failed to allocate VID for MAC-VRF: %w", err)
        }
        macVRFVID = vid
        klog.V(4).InfoS("Allocated VID for MAC-VRF", "network", networkName, "vid", vid)
    }

    // Allocate VID for IP-VRF if present
    if evpnCfg.IPVRF != nil {
        vid, err := c.vidAllocator.AllocateID(ipVRFKey(networkName))
        if err != nil {
            return nil, fmt.Errorf("failed to allocate VID for IP-VRF: %w", err)
        }
        ipVRFVID = vid
        klog.V(4).InfoS("Allocated VID for IP-VRF", "network", networkName, "vid", vid)
    }

    // Return render options with allocated VIDs.
    // Note: API validation ensures at least one of macVRF or ipVRF is specified,
    // so at least one VID will be allocated if we reach here.
    return []template.RenderOption{template.WithEVPNVIDs(macVRFVID, ipVRFVID)}, nil
}

// VID allocator keys
func macVRFKey(networkName string) string {
    return networkName + "/macvrf"
}

func ipVRFKey(networkName string) string {
    return networkName + "/ipvrf"
}
```

#### VID Recovery on Startup

The controller recovers VID allocations from existing NADs on startup to maintain stability:

```go
// Recover VIDs and VNI reservations from existing EVPN CUDNs on controller startup
func (c *Controller) recoverEVPNIDs(cudnNADs cudnToNADs) {
    // Extract EVPN CUDNs with NADs into a slice for deterministic ordering.
    evpnCUDNs := make([]*cudnWithNADs, 0, len(cudnNADs))
    for _, entry := range cudnNADs {
        if entry.cudn.Spec.Network.Transport != userdefinednetworkv1.TransportOptionEVPN {
            continue
        }
        if len(entry.nads) == 0 {
            klog.V(4).Infof("EVPN CUDN %s has no NADs, skipping VID recovery", entry.cudn.Name)
            continue
        }
        evpnCUDNs = append(evpnCUDNs, entry)
    }

    // Sort by creation timestamp (oldest first) for deterministic conflict resolution.
    // When two CUDNs have conflicting VIDs, the oldest one wins.
    // Use name as tie-breaker when timestamps are equal for consistent ordering.
    slices.SortFunc(evpnCUDNs, func(a, b *cudnWithNADs) int {
        if a.cudn.CreationTimestamp.Before(&b.cudn.CreationTimestamp) {
            return -1
        }
        if b.cudn.CreationTimestamp.Before(&a.cudn.CreationTimestamp) {
            return 1
        }
        return strings.Compare(a.cudn.Name, b.cudn.Name)
    })

    for _, entry := range evpnCUDNs {
        if err := c.recoverEVPNIDsForCUDN(entry.cudn.Name); err != nil {
            klog.Errorf("VID recovery failed for EVPN CUDN %s: %v. "+
                "The CUDN will be reconciled and existing NAD VIDs will be preserved if possible.",
                entry.cudn.Name, err)
            c.cudnController.Reconcile(entry.cudn.Name)
        }
    }
}

// Recover IDs for a single CUDN using NetworkManager's cache
func (c *Controller) recoverEVPNIDsForCUDN(cudnName string) error {
    networkName := util.GenerateCUDNNetworkName(cudnName)

    // Use NetworkManager's cached NetInfo - it has already parsed the NAD
    netInfo := c.networkManager.GetNetwork(networkName)
    if netInfo == nil {
        // NetworkManager doesn't have this network cached. This can happen if:
        // - NetworkManager failed to parse the NAD (corrupted)
        // - NAD doesn't exist yet
        return fmt.Errorf("network %s not found in NetworkManager cache", networkName)
    }

    if err := c.reserveVNIs(cudnName, netInfo.EVPNVTEPName(), netInfo.EVPNMACVRFVNI(), netInfo.EVPNIPVRFVNI()); err != nil {
        return fmt.Errorf("failed to reserve VNIs for cudn %s: %w", cudnName, err)
    }

    macVRFVID := netInfo.EVPNMACVRFVID()
    ipVRFVID := netInfo.EVPNIPVRFVID()
    // Check if this network has EVPN VIDs allocated
    if macVRFVID == 0 && ipVRFVID == 0 {
        klog.V(4).Infof("EVPN CUDN %s has no VIDs allocated yet, skipping recovery", cudnName)
        return nil // No VIDs to recover
    }

    if err := c.reserveRecoveredVIDs(cudnName, macVRFVID, ipVRFVID); err != nil {
        return fmt.Errorf("failed to reserve VIDs for cudn %s: %w", cudnName, err)
    }

    klog.V(4).Infof("Recovered VIDs for CUDN %s (macVRF=%d, ipVRF=%d)", cudnName, macVRFVID, ipVRFVID)
    return nil
}

// Reserve recovered VIDs
func (c *Controller) reserveRecoveredVIDs(networkName string, macVRFVID, ipVRFVID int) error {
    var errs []error

    if macVRFVID > 0 {
        if err := c.vidAllocator.ReserveID(macVRFKey(networkName), macVRFVID); err != nil {
            errs = append(errs, fmt.Errorf("failed to reserve VID %d for MAC-VRF of network %s: %w", macVRFVID, networkName, err))
        } else {
            klog.V(4).Infof("Recovered VID %d for MAC-VRF of network %s", macVRFVID, networkName)
        }
    }
    if ipVRFVID > 0 {
        if err := c.vidAllocator.ReserveID(ipVRFKey(networkName), ipVRFVID); err != nil {
            errs = append(errs, fmt.Errorf("failed to reserve VID %d for IP-VRF of network %s: %w", ipVRFVID, networkName, err))
        } else {
            klog.V(4).Infof("Recovered VID %d for IP-VRF of network %s", ipVRFVID, networkName)
        }
    }

    return errors.Join(errs...)
}
```

#### VID Release

VIDs and VNI reservations are released when a CUDN is deleted (`releaseClusterUDN` calls `releaseEVPNIDsForNetwork`):

```go
// Release VIDs and VNIs for deleted network
func (c *Controller) releaseEVPNIDsForNetwork(networkName string) {
    macVID := c.vidAllocator.ReleaseID(macVRFKey(networkName))
    ipVID := c.vidAllocator.ReleaseID(ipVRFKey(networkName))
    if macVID >= 0 || ipVID >= 0 {
        klog.V(4).Infof("Released VIDs for network %s: MAC-VRF=%d, IP-VRF=%d", networkName, macVID, ipVID)
    }
    c.releaseVNIs(networkName)
}
```

**VID Range**: 1-4094
- VID 0: Reserved per IEEE 802.1Q (priority tagging)
- VID 1: Reserved by convention (default VLAN on many switches)
- VID 2-4094: Available for allocation

**Allocation Strategy**:
- Monotonic allocation (lowest available VID first)
- Idempotent: re-allocating same key returns same VID
- Recovery on startup: preserves existing allocations from NADs
- Conflict resolution: oldest CUDN wins (by creation timestamp)

### VTEP Validation (EVPN Only)

For EVPN networks, the controller validates that EVPN is enabled, that the gateway mode is local, and that the referenced VTEP CR exists and is accepted:

```go
// Validate EVPN configuration
func (c *Controller) validateEVPN(cudn *userdefinednetworkv1.ClusterUserDefinedNetwork) error {
    if cudn.Spec.Network.Transport != userdefinednetworkv1.TransportOptionEVPN {
        return nil // Not an EVPN network
    }

    if !config.OVNKubernetesFeature.EnableEVPN {
        return &evpnConfigError{msg: "EVPN transport requested but EVPN feature is not enabled"}
    }
    if config.Gateway.Mode != config.GatewayModeLocal {
        return &evpnConfigError{msg: "EVPN transport requested but EVPN feature is only supported in local gateway mode"}
    }

    return c.validateVTEP(cudn)
}

// Validate that the VTEP exists and is accepted (transport_validation.go)
func (c *Controller) validateVTEP(cudn *userdefinednetworkv1.ClusterUserDefinedNetwork) error {
    if cudn.Spec.Network.EVPN == nil || cudn.Spec.Network.EVPN.VTEP == "" {
        return nil
    }

    vtepName := cudn.Spec.Network.EVPN.VTEP
    vtep, err := c.vtepLister.Get(vtepName)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return &vtepNotFoundError{vtepName: vtepName}
        }
        return fmt.Errorf("failed to get VTEP %q: %w", vtepName, err)
    }

    if !notifier.IsVTEPAccepted(vtep.Status.Conditions) {
        return &vtepNotAcceptedError{vtepName: vtepName}
    }

    return nil
}

// Re-queue CUDNs when VTEP is created/deleted
func (c *Controller) ReconcileVTEP(vtepName string) error {
    cudns, err := c.cudnLister.List(labels.Everything())
    if err != nil {
        return fmt.Errorf("failed to list CUDNs: %w", err)
    }

    for _, cudn := range cudns {
        if cudnReferencesVTEP(cudn, vtepName) {
            klog.V(4).InfoS("Re-queueing CUDN following VTEP event", "cudn", cudn.Name, "vtep", vtepName)
            c.cudnController.Reconcile(cudn.Name)
        }
    }

    return nil
}

func cudnReferencesVTEP(cudn *userdefinednetworkv1.ClusterUserDefinedNetwork, vtepName string) bool {
    if cudn.Spec.Network.Transport != userdefinednetworkv1.TransportOptionEVPN {
        return false
    }
    return cudn.Spec.Network.EVPN.VTEP == vtepName
}
```

---

## Three-Tier Separation

**Cluster-Level (this controller)**:
- Creates NetworkAttachmentDefinition (NAD) manifests
- Allocates EVPN VIDs (cluster-wide VLAN IDs)
- Validates namespace selectors for CUDN
- Tracks which namespaces have NADs
- NO OVN database access
- NO network topology creation

**Zone-Level (ovnkube-controller)**:
- Network Manager starts per-network controllers based on NADs
- Network controllers create OVN resources in local NBDB:
  - Logical switches (Layer2/Localnet)
  - Logical routers (Layer3)
  - Logical switch ports
  - ACLs, Load Balancers, etc.
- Per-zone network topology management

**Node-Level (ovnkube-node)**:
- CNI plugin reads NAD to configure pod interfaces
- Creates veth pairs, OVS ports
- Configures local networking
- No involvement in NAD lifecycle

**Example Flow**:
1. User creates ClusterUserDefinedNetwork "tenant-net" with NamespaceSelector matching "tenant: blue"
2. **Cluster-Manager (this controller)**:
   - Finds namespaces "tenant-blue-prod" and "tenant-blue-dev" matching selector
   - Creates NAD "tenant-net" in both namespaces
   - Allocates EVPN VID 100 for MAC-VRF (if EVPN transport)
3. **Zone Controllers**:
   - Network Manager detects NADs in both namespaces
   - Starts network controllers for "tenant-net" network
   - Network controllers create logical switches in local NBDB
4. **Node-Level**:
   - Pod created with `k8s.v1.cni.cncf.io/networks: tenant-net` annotation
   - CNI plugin reads NAD "tenant-net"
   - Configures veth pair and OVS port for pod

---

## Startup and Initialization

### Controller Initialization

```go
func (c *Controller) initializeController() error {
    // Reserve VID 0 and VID 1 to ensure they're never allocated to any network.
    // VID 0 is reserved per IEEE 802.1Q standard.
    // VID 1 is the default VLAN on many switches and avoided by convention.
    if err := c.vidAllocator.ReserveID(reservedVIDZeroKey, 0); err != nil {
        return fmt.Errorf("failed to reserve VID 0: %w", err)
    }
    if err := c.vidAllocator.ReserveID(reservedVIDOneKey, 1); err != nil {
        return fmt.Errorf("failed to reserve VID 1: %w", err)
    }

    cudnNADs, err := c.buildCUDNToNADs()
    if err != nil {
        return err
    }
    if len(cudnNADs) == 0 {
        return nil
    }

    c.initializeNamespaceTracker(cudnNADs)
    c.seedCUDNCountMetrics(cudnNADs)

    if util.IsEVPNEnabled() {
        // Recover VID allocations from existing EVPN CUDNs.
        // Recovery failures are logged and the affected CUDNs are enqueued for reconciliation,
        // but don't block startup - this prevents a DoS where a malicious NAD could
        // crash the entire cluster-manager.
        c.recoverEVPNIDs(cudnNADs)
    }

    return nil
}

// Build index of CUDNs to their owned NADs
func (c *Controller) buildCUDNToNADs() (cudnToNADs, error) {
    cudns, err := c.cudnLister.List(labels.Everything())
    if err != nil {
        return nil, err
    }
    if len(cudns) == 0 {
        return nil, nil
    }

    nads, err := c.nadLister.List(labels.Everything())
    if err != nil {
        return nil, err
    }

    cudnByUID := make(map[types.UID]*userdefinednetworkv1.ClusterUserDefinedNetwork, len(cudns))
    index := make(cudnToNADs, len(cudns))
    for _, cudn := range cudns {
        cudnByUID[cudn.UID] = cudn
        index[cudn.Name] = &cudnWithNADs{cudn: cudn}
    }

    for _, nad := range nads {
        if nad == nil {
            continue
        }
        controllerRef := metav1.GetControllerOfNoCopy(nad)
        if controllerRef == nil {
            continue
        }
        if cudn, ok := cudnByUID[controllerRef.UID]; ok {
            index[cudn.Name].nads = append(index[cudn.Name].nads, *nad.DeepCopy())
        }
    }

    return index, nil
}

// Initialize namespace tracker with existing NAD namespaces
func (c *Controller) initializeNamespaceTracker(cudnNADs cudnToNADs) {
    for cudnName, entry := range cudnNADs {
        c.namespaceTracker[cudnName] = sets.New[string]()
        for _, nad := range entry.nads {
            c.namespaceTracker[cudnName].Insert(nad.Namespace)
        }
    }
}
```

---

## Status Reporting

### UserDefinedNetwork Status

```go
func (c *Controller) updateUserDefinedNetworkStatus(ctx context.Context, udn *userdefinednetworkv1.UserDefinedNetwork, nad *netv1.NetworkAttachmentDefinition, syncError error) error {
    if udn == nil {
        return nil
    }

    networkCreatedCondition := newNetworkCreatedCondition(nad, syncError)

    updated := meta.SetStatusCondition(&udn.Status.Conditions, *networkCreatedCondition)

    vrfName := udnVRFName(udn, nad, syncError, nad != nil || c.nadStillExists(udn.Namespace, udn.Name))
    vrfNameUpdated := vrfName != ptr.Deref(udn.Status.VRFName, "")

    if !updated && !vrfNameUpdated {
        return nil
    }

    var err error
    conditionsApply := make([]*metaapplyv1.ConditionApplyConfiguration, len(udn.Status.Conditions))
    for i, condition := range udn.Status.Conditions {
        conditionsApply[i] = &metaapplyv1.ConditionApplyConfiguration{
            Type:               &condition.Type,
            Status:             &condition.Status,
            LastTransitionTime: &condition.LastTransitionTime,
            Reason:             &condition.Reason,
            Message:            &condition.Message,
        }
    }
    statusApply := udnapplyconfkv1.UserDefinedNetworkStatus().
        WithConditions(conditionsApply...)
    if vrfName != "" {
        statusApply = statusApply.WithVRFName(vrfName)
    }
    udnApplyConf := udnapplyconfkv1.UserDefinedNetwork(udn.Name, udn.Namespace).
        WithStatus(statusApply)
    opts := metav1.ApplyOptions{FieldManager: "user-defined-network-controller"}
    udn, err = c.udnClient.K8sV1().UserDefinedNetworks(udn.Namespace).ApplyStatus(ctx, udnApplyConf, opts)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return nil
        }
        return fmt.Errorf("failed to update UserDefinedNetwork status: %w", err)
    }
    klog.Infof("Updated status UserDefinedNetwork [%s/%s]", udn.Namespace, udn.Name)
    return nil
}

func newNetworkCreatedCondition(nad *netv1.NetworkAttachmentDefinition, syncError error) *metav1.Condition {
    now := metav1.Now()
    networkCreatedCondition := &metav1.Condition{
        Type:               conditionTypeNetworkCreated,
        Status:             metav1.ConditionTrue,
        Reason:             reasonNADCreated,
        Message:            "NetworkAttachmentDefinition has been created",
        LastTransitionTime: now,
    }

    if nad != nil && !nad.DeletionTimestamp.IsZero() {
        networkCreatedCondition.Status = metav1.ConditionFalse
        networkCreatedCondition.Reason = reasonNADDeleted
        networkCreatedCondition.Message = "NetworkAttachmentDefinition is being deleted"
    }
    if syncError != nil {
        networkCreatedCondition.Status = metav1.ConditionFalse
        networkCreatedCondition.Reason = reasonSyncError
        networkCreatedCondition.Message = syncError.Error()
    }

    return networkCreatedCondition
}
```

**Status Conditions**:
- **Type**: `NetworkCreated`
- **Status**: `True` (NAD created), `False` (NAD deleted or sync error)
- **Reasons**:
  - `NetworkAttachmentDefinitionCreated`: NAD successfully created
  - `NetworkAttachmentDefinitionDeleted`: NAD is being deleted
  - `SyncError`: Sync error (UDN)
  - `NetworkAttachmentDefinitionSyncError`: NAD sync error (CUDN)
  - `VTEPNotFound`, `VTEPNotAccepted`, `EVPNConfigError`: EVPN validation failures (CUDN)

When the network gets a VRF device, the status also publishes its name in `status.vrfName` (`udnVRFName`, `clusterUDNVRFName`).

### ClusterUserDefinedNetwork Status

```go
func (c *Controller) updateClusterUDNStatus(ctx context.Context, cudn *userdefinednetworkv1.ClusterUserDefinedNetwork, nads []netv1.NetworkAttachmentDefinition, syncError error, transportUpdated bool) error {
    if cudn == nil {
        return nil
    }

    // sort NADs by namespace names to avoid redundant updated due to inconsistent ordering
    slices.SortFunc(nads, func(a, b netv1.NetworkAttachmentDefinition) int {
        return strings.Compare(a.Namespace, b.Namespace)
    })

    networkCreatedCondition := newClusterNetworkCreatedCondition(nads, syncError)

    networkCreatedOrUpdated := meta.SetStatusCondition(&cudn.Status.Conditions, networkCreatedCondition)

    vrfName := clusterUDNVRFName(cudn, nads, syncError, c.hasTrackedNamespaces(cudn.Name))
    vrfNameUpdated := vrfName != ptr.Deref(cudn.Status.VRFName, "")

    // Apply status if the VRF name, the NetworkCreated condition or the TransportAccepted condition changed
    if !networkCreatedOrUpdated && !transportUpdated && !vrfNameUpdated {
        // Record the metric from the existing API-confirmed conditions so it is
        // populated after controller restarts, where the informer fires synthetic
        // creates for all CUDNs but the conditions haven't changed.
        recordCUDNConditionMetrics(cudn)
        return nil
    }
    conditionsApply := make([]*metaapplyv1.ConditionApplyConfiguration, len(cudn.Status.Conditions))
    for i, condition := range cudn.Status.Conditions {
        conditionsApply[i] = &metaapplyv1.ConditionApplyConfiguration{
            Type:               &condition.Type,
            Status:             &condition.Status,
            LastTransitionTime: &condition.LastTransitionTime,
            Reason:             &condition.Reason,
            Message:            &condition.Message,
        }
    }
    statusApply := udnapplyconfkv1.ClusterUserDefinedNetworkStatus().
        WithConditions(conditionsApply...)
    if vrfName != "" {
        statusApply = statusApply.WithVRFName(vrfName)
    }
    var err error
    applyConf := udnapplyconfkv1.ClusterUserDefinedNetwork(cudn.Name).
        WithStatus(statusApply)
    opts := metav1.ApplyOptions{FieldManager: "user-defined-network-controller"}
    cudnName := cudn.Name
    cudn, err = c.udnClient.K8sV1().ClusterUserDefinedNetworks().ApplyStatus(ctx, applyConf, opts)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return nil
        }
        return fmt.Errorf("failed to update ClusterUserDefinedNetwork status %q: %w", cudnName, err)
    }
    klog.Infof("Updated status ClusterUserDefinedNetwork %q", cudn.Name)
    recordCUDNConditionMetrics(cudn)

    return nil
}

func newClusterNetworkCreatedCondition(nads []netv1.NetworkAttachmentDefinition, syncError error) metav1.Condition {
    var namespaces []string
    for _, nad := range nads {
        namespaces = append(namespaces, nad.Namespace)
    }
    affectedNamespaces := strings.Join(namespaces, ", ")

    now := metav1.Now()
    condition := metav1.Condition{
        Type:               conditionTypeNetworkCreated,
        Status:             metav1.ConditionTrue,
        Reason:             reasonNADCreated,
        Message:            fmt.Sprintf("NetworkAttachmentDefinition has been created in following namespaces: [%s]", affectedNamespaces),
        LastTransitionTime: now,
    }

    var deletedNadKeys []string
    for _, nad := range nads {
        if nad.DeletionTimestamp != nil {
            deletedNadKeys = append(deletedNadKeys, nad.Namespace+"/"+nad.Name)
        }
    }
    if len(deletedNadKeys) > 0 {
        condition.Status = metav1.ConditionFalse
        condition.Reason = reasonNADDeleted
        condition.Message = fmt.Sprintf("NetworkAttachmentDefinition are being deleted: %v", deletedNadKeys)
    }

    if syncError != nil {
        condition.Status = metav1.ConditionFalse

        // Check for specific error types to provide better status reasons
        var vtepNotFound *vtepNotFoundError
        var vtepNotAccepted *vtepNotAcceptedError
        var evpnCfgErr *evpnConfigError
        if errors.As(syncError, &vtepNotFound) {
            condition.Reason = ReasonVTEPNotFound
            condition.Message = fmt.Sprintf("Cannot create network: VTEP '%s' does not exist. "+
                "Create the VTEP CR first or update the CUDN to reference an existing VTEP.",
                vtepNotFound.vtepName)
        } else if errors.As(syncError, &vtepNotAccepted) {
            condition.Reason = ReasonVTEPNotAccepted
            condition.Message = fmt.Sprintf("Cannot create network: VTEP '%s' exists but is not accepted. "+
                "The VTEP must be in Accepted status before the network can be created.",
                vtepNotAccepted.vtepName)
        } else if errors.As(syncError, &evpnCfgErr) {
            condition.Reason = ReasonEVPNConfigError
            condition.Message = evpnCfgErr.Error()
        } else {
            condition.Reason = reasonNADSyncError
            condition.Message = syncError.Error()
        }
    }

    return condition
}
```

**CUDN Status Message Examples**:
- Success: `"NetworkAttachmentDefinition has been created in following namespaces: [tenant-blue-prod, tenant-blue-dev]"`
- VTEP Not Found: `"Cannot create network: VTEP 'vtep-east' does not exist. Create the VTEP CR first or update the CUDN to reference an existing VTEP."`
- Network In Use: `"network in use by the following pods: [tenant-blue-prod/web-1, tenant-blue-dev/db-2]"`

---

## Performance Characteristics

### Controller Scalability

- **UDN/CUDN Count**: O(1) reconciliation per UDN/CUDN
- **Namespace Count**: O(N) for CUDN reconciliation where N = selected namespaces
- **NAD Count**: O(N) for CUDN where N = selected namespaces
- **Pod Count**: O(P) during deletion validation where P = pods in namespace
- **VTEP Events**: O(C) where C = CUDNs referencing the VTEP (linear scan)

### Rate Limiting

```go
// from New()
udnCfg := &controller.ControllerConfig[userdefinednetworkv1.UserDefinedNetwork]{
    RateLimiter: workqueue.NewTypedItemExponentialFailureRateLimiter[string](
        reconcileBackoffBase, reconcileBackoffMax),
    MaxAttempts:    controller.InfiniteAttempts,
    Reconcile:      c.reconcileUDN,
    ObjNeedsUpdate: c.udnNeedUpdate,
    Threadiness:    1,
    Informer:       udnInformer.Informer(),
    Lister:         udnLister.List,
}
```

**Exponential Backoff** (same configuration for the CUDN controller):
- Base delay: 100ms (`reconcileBackoffBase`)
- Max delay: 5s (`reconcileBackoffMax`)
- Attempts: unlimited (`controller.InfiniteAttempts`), because nothing enqueues the owner when its last pod leaves or its network controller stops

### Memory Usage

- **Namespace Tracker**: O(C × N) where C = CUDNs, N = avg namespaces per CUDN
- **VID Allocator**: O(V) where V = allocated VIDs (max 4094)
- **Informer Caches**: O(U + C + N + P) where U = UDNs, C = CUDNs, N = NADs, P = Pods

---

## Metrics

Served on the cluster manager metrics endpoint (see [Overview](#overview)). Defined in `go-controller/pkg/metrics/cluster_manager.go`:

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_clustermanager_user_defined_networks` | Gauge | `role`, `topology` | Total number of UserDefinedNetworks in the cluster |
| `ovnkube_clustermanager_cluster_user_defined_networks` | Gauge | `role`, `topology`, `transport` | Total number of ClusterUserDefinedNetworks in the cluster |
| `ovnkube_clustermanager_cluster_user_defined_network_condition` | Gauge | `name`, `condition`, `status` | Status condition of ClusterUserDefinedNetwork resources (1 for the active status, 0 otherwise) |
| `ovnkube_clustermanager_udn_nodes_rendered` | Gauge | `network_name` | Number of nodes on which a UDN/CUDN is currently rendered (set with `metrics.SetDynamicUDNNodeCount`; only with dynamic UDN allocation enabled) |
| `ovnkube_clustermanager_udn_update_node_annotation_duration_seconds` | Histogram | | Only with `--metrics-enable-scale` |
| `ovnkube_clustermanager_udn_nad_sync_duration_seconds` | Histogram | | Only with `--metrics-enable-scale` |

**Example Queries**:
```promql
# Total UDNs / CUDNs
sum(ovnkube_clustermanager_user_defined_networks)
sum(ovnkube_clustermanager_cluster_user_defined_networks)

# Nodes per network
ovnkube_clustermanager_udn_nodes_rendered
```

### Work Queue Metrics

The controllers are named `user-defined-network-controller` and `cluster-user-defined-network-controller`, which are also their work queue names. The cluster manager registers the client-go work queue metrics with the `ovnkube_clustermanager_workqueue_` prefix (`go-controller/pkg/metrics/workqueue.go`), labelled with the queue `name`, and only when scale metrics are enabled (`--metrics-enable-scale`).

```promql
ovnkube_clustermanager_workqueue_depth{name="user-defined-network-controller"}
```

---

## Troubleshooting

### Scenario 1: NAD Not Created for UDN

**Symptoms**:
```bash
$ kubectl get udn my-network -n tenant-ns
NAME         STATUS
my-network   NetworkCreated=False, Reason=SyncError

$ kubectl get nad my-network -n tenant-ns
Error from server (NotFound): networkattachmentdefinitions.k8s.cni.cncf.io "my-network" not found
```

**Diagnosis**:

1. **Check UDN status**:
   ```bash
   kubectl describe udn my-network -n tenant-ns
   ```
   Look for `Status.Conditions`:
   - `Reason: SyncError` → Generic sync error
   - `Reason: NetworkAttachmentDefinitionSyncError` → NAD rendering/creation failed

2. **Check for primary network conflict** (if UDN is primary):
   ```bash
   kubectl get nad -n tenant-ns
   ```
   Only ONE primary NAD allowed per namespace. If another primary NAD exists, UDN creation will fail.

3. **Check namespace label** (if UDN is primary):
   ```bash
   kubectl get namespace tenant-ns --show-labels
   ```
   Primary networks require label: `k8s.ovn.org/udn-mode=Userspace`

4. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "my-network"
   ```
   Look for:
   - `"foreign NAD with desired name exists"` → NAD not owned by UDN
   - `"failed to render NAD"` → Template rendering error
   - `"failed to create NAD"` → Kubernetes API error

**Resolution**:

- **Primary network conflict**:
  ```bash
  # Delete conflicting primary NAD
  kubectl delete nad <conflicting-nad> -n tenant-ns

  # UDN controller will reconcile and create new NAD
  ```

- **Missing namespace label**:
  ```bash
  kubectl label namespace tenant-ns k8s.ovn.org/udn-mode=Userspace

  # UDN controller will reconcile
  ```

- **Foreign NAD conflict**:
  ```bash
  # Delete foreign NAD (not owned by UDN)
  kubectl delete nad my-network -n tenant-ns

  # UDN controller will recreate owned NAD
  ```

---

### Scenario 2: CUDN Not Creating NADs in Selected Namespaces

**Symptoms**:
```bash
$ kubectl get cudn tenant-network
NAME             STATUS
tenant-network   NetworkCreated=True, Message="... in following namespaces: []"

$ kubectl get namespaces -l tenant=blue
NAME                STATUS
tenant-blue-prod    Active
tenant-blue-dev     Active

$ kubectl get nad tenant-network -n tenant-blue-prod
Error from server (NotFound): networkattachmentdefinitions.k8s.cni.cncf.io "tenant-network" not found
```

**Diagnosis**:

1. **Check CUDN NamespaceSelector**:
   ```bash
   kubectl get cudn tenant-network -o yaml | grep -A5 namespaceSelector
   ```
   Verify selector matches namespace labels.

2. **Check namespace labels**:
   ```bash
   kubectl get namespace tenant-blue-prod --show-labels
   ```
   Namespace must have labels matching CUDN selector.

3. **Check namespace tracker** (via logs):
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "tenant-network"
   ```
   Look for: `"Enqueue ClusterUDN \"tenant-network\" following namespace \"tenant-blue-prod\" event"`

4. **Check for NAD creation errors**:
   ```bash
   kubectl describe cudn tenant-network
   ```
   Look for `Status.Conditions.Reason: NetworkAttachmentDefinitionSyncError`

**Resolution**:

- **Namespace selector mismatch**:
  ```bash
  # Option 1: Fix namespace labels
  kubectl label namespace tenant-blue-prod tenant=blue

  # Option 2: Fix CUDN selector
  kubectl patch cudn tenant-network --type=merge -p '{"spec":{"namespaceSelector":{"matchLabels":{"tenant":"blue"}}}}'

  # Note: CUDN spec is immutable - must delete and recreate
  kubectl delete cudn tenant-network
  kubectl apply -f cudn-tenant-network.yaml
  ```

- **Reconciliation stuck**:
  ```bash
  # Delete CUDN and recreate to force reconciliation
  kubectl delete cudn tenant-network
  kubectl apply -f cudn-tenant-network.yaml
  ```

---

### Scenario 3: EVPN Network Fails with "VTEP Not Found"

**Symptoms**:
```bash
$ kubectl get cudn evpn-network
NAME            STATUS
evpn-network    NetworkCreated=False, Reason=VTEPNotFound

$ kubectl describe cudn evpn-network
Conditions:
  Type:    NetworkCreated
  Status:  False
  Reason:  VTEPNotFound
  Message: Cannot create network: VTEP 'vtep-east' does not exist. Create the VTEP CR first or update the CUDN to reference an existing VTEP.
```

**Diagnosis**:

1. **Check if VTEP exists**:
   ```bash
   kubectl get vtep
   ```
   VTEP CR must exist before CUDN can be created.

2. **Check CUDN VTEP reference**:
   ```bash
   kubectl get cudn evpn-network -o yaml | grep -A5 evpn
   ```
   Verify VTEP name matches existing VTEP CR.

3. **Check EVPN feature flag**:
   ```bash
   kubectl get configmap -n ovn-kubernetes ovnkube-config -o yaml | grep enable-evpn
   ```
   EVPN must be enabled cluster-wide.

4. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "VTEP"
   ```

**Resolution**:

- **VTEP does not exist**:
  ```bash
  # Create VTEP CR first
  kubectl apply -f vtep-east.yaml

  # CUDN controller will auto-reconcile when VTEP is created (VTEPNotifier)
  ```

- **Wrong VTEP name**:
  ```bash
  # CUDN spec is immutable - must delete and recreate
  kubectl delete cudn evpn-network

  # Edit CUDN to reference correct VTEP
  # spec.network.evpn.vtep: "vtep-east"
  kubectl apply -f cudn-evpn-network.yaml
  ```

- **EVPN feature disabled**:
  ```bash
  # Enable EVPN in ovnkube-config
  kubectl edit configmap -n ovn-kubernetes ovnkube-config
  # Set: enable-evpn: "true"

  # Restart cluster-manager pods
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane
  ```

---

### Scenario 4: UDN/CUDN Stuck in Deleting State

**Symptoms**:
```bash
$ kubectl delete udn my-network -n tenant-ns
userDefinedNetwork.k8s.ovn.org "my-network" deleted

$ kubectl get udn my-network -n tenant-ns
NAME         AGE
my-network   5m   (DeletionTimestamp set)

$ kubectl get pods -n tenant-ns
NAME    READY   STATUS    RESTARTS   AGE
web-1   1/1     Running   0          10m
```

**Diagnosis**:

1. **Check for pods using the network**:
   ```bash
   kubectl get pods -n tenant-ns -o yaml | grep k8s.v1.cni.cncf.io/networks
   ```
   If pods have annotation referencing the network, deletion is blocked.

2. **Check UDN finalizer**:
   ```bash
   kubectl get udn my-network -n tenant-ns -o yaml | grep finalizers
   ```
   Should have: `k8s.ovn.org/user-defined-network-protection`

3. **Check cluster-manager logs**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "my-network"
   ```
   Look for: `"network in use by the following pods: [tenant-ns/web-1]"`

4. **Check network controller status**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "controller for network.*is still running"
   ```

**Resolution**:

- **Pods using the network**:
  ```bash
  # Delete pods using the network
  kubectl delete pod web-1 -n tenant-ns

  # Wait for network controller to detect pod deletion
  # UDN controller will auto-reconcile and complete deletion
  ```

- **Network controller still running**:
  ```bash
  # Wait for network controller to stop (automatic)
  # Monitor logs:
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager -f

  # Should see: "Finalizer removed from UserDefinedNetwork [tenant-ns/my-network]"
  ```

- **Stuck finalizer** (last resort):
  ```bash
  # WARNING: Only if no pods are using the network and network controller is stopped
  kubectl patch udn my-network -n tenant-ns --type=json -p='[{"op": "remove", "path": "/metadata/finalizers"}]'
  ```

---

### Scenario 5: EVPN VID Allocation Conflict

**Symptoms**:
```bash
$ kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager
ERROR: failed to allocate VID for MAC-VRF: VID 100 already allocated to network-a/macvrf

$ kubectl get cudn evpn-network-b
NAME              STATUS
evpn-network-b    NetworkCreated=False, Reason=SyncError
```

**Diagnosis**:

1. **Check VID allocations**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "Allocated VID"
   ```
   Shows which VIDs are allocated to which networks.

2. **Check NAD config for VID**:
   ```bash
   kubectl get nad evpn-network-a -n <namespace> -o jsonpath='{.spec.config}' | jq '.evpn.macVRF.vlanID'
   ```

3. **Check VID recovery on startup**:
   ```bash
   kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "Recovered VID"
   ```

**Resolution**:

- **VID conflict** (should not happen in normal operation):
  ```bash
  # VID allocator is monotonic and should not allocate same VID twice
  # This indicates a bug or manual NAD modification

  # Restart cluster-manager to recover VIDs from NADs
  kubectl delete pod -n ovn-kubernetes -l name=ovnkube-control-plane

  # Check logs for VID recovery
  kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "VID recovery"
  ```

- **VID exhaustion** (4094 VIDs used):
  ```bash
  # Delete unused EVPN networks to free VIDs
  kubectl get cudn -o yaml | grep -A10 "transport: EVPN"

  kubectl delete cudn <unused-evpn-network>
  ```

- **Manual NAD VID modification** (unsupported):
  ```bash
  # DO NOT manually edit NAD spec.config to change VID
  # VID is allocated by cluster-manager and stored in allocator state
  # Manual changes will cause VID conflicts

  # If NAD was manually modified, delete CUDN and recreate:
  kubectl delete cudn <cudn-name>
  kubectl apply -f <cudn-manifest>.yaml
  ```

---

## Common Log Messages

### Normal Operation

```
INFO: Creating user-defined network cluster manager
INFO: Starting user-defined network controllers
INFO: Added Finalizer to UserDefinedNetwork [tenant-ns/my-network]
INFO: Created NAD [tenant-ns/my-network]
INFO: Updated status UserDefinedNetwork [tenant-ns/my-network]
INFO: Added Finalizer to ClusterUserDefinedNetwork "tenant-network"
INFO: Created NAD [tenant-blue-prod/tenant-network]
INFO: Created NAD [tenant-blue-dev/tenant-network]
INFO: Updated status ClusterUserDefinedNetwork "tenant-network"
INFO: Allocated VID for MAC-VRF network=evpn-net vid=100
INFO: Allocated VID for IP-VRF network=evpn-net vid=101
INFO: Recovered VIDs for CUDN evpn-net (macVRF=100, ipVRF=101)
```

### Deletion

```
INFO: Finalizer removed from NAD [tenant-ns/my-network]
INFO: Deleted NAD [tenant-ns/my-network]
INFO: Finalizer removed from UserDefinedNetwork [tenant-ns/my-network]
INFO: Released VIDs for network evpn-net: MAC-VRF=100, IP-VRF=101
INFO: Finalizer removed from ClusterUserDefinedNetwork "tenant-network"
```

### Errors

```
ERROR: failed to get selected namespaces: failed to list namespaces: <error>
ERROR: failed to create NAD: admission webhook denied the request: <reason>
ERROR: failed to allocate VID for MAC-VRF: VID 100 already allocated
ERROR: VID recovery failed for EVPN CUDN evpn-net: network evpn-net not found in NetworkManager cache
ERROR: failed to delete NAD [tenant-ns/my-network]: network in use by the following pods: [tenant-ns/web-1, tenant-ns/web-2]
ERROR: Cannot create network: VTEP 'vtep-east' does not exist
```

### Warnings

```
WARN: primary network already exist in namespace "tenant-ns": "existing-primary"
WARN: foreign NAD with desired name exists [tenant-ns/my-network]
WARN: cannot remove UDN, controller for network tenant-ns/my-network is still running
WARN: network in use by the following pods: [tenant-ns/web-1]
```

---

## API Reference

### UserDefinedNetwork CRD

**API Group**: `k8s.ovn.org/v1`
**Kind**: `UserDefinedNetwork`
**Scope**: Namespaced

**Spec**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: my-network
  namespace: tenant-ns
spec:
  topology: Layer2  # or Layer3
  layer2:
    role: Secondary  # or Primary
    subnets:
    - "10.100.0.0/16"
    mtu: 1400
    ipam:
      lifecycle: Persistent  # the only allowed value; omit for non-persistent IPs
```

**Status**:
```yaml
status:
  conditions:
  - type: NetworkCreated
    status: "True"  # or "False"
    reason: NetworkAttachmentDefinitionCreated
    message: "NetworkAttachmentDefinition has been created"
    lastTransitionTime: "2026-04-16T10:00:00Z"
```

### ClusterUserDefinedNetwork CRD

**API Group**: `k8s.ovn.org/v1`
**Kind**: `ClusterUserDefinedNetwork`
**Scope**: Cluster

**Spec**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: tenant-network
spec:
  namespaceSelector:
    matchLabels:
      tenant: blue
  network:
    topology: Layer3
    transport: EVPN  # Optional: NoOverlay, EVPN
    layer3:
      role: Primary
      subnets:
      - cidr: "10.200.0.0/16"
    evpn:  # Only if transport: EVPN
      vtep: vtep-east
      ipVRF:  # Required for Layer3
        vni: 20000
      # macVRF:  # Required for Layer2, forbidden for Layer3
      #   vni: 10000
```

**Status**:
```yaml
status:
  conditions:
  - type: NetworkCreated
    status: "True"
    reason: NetworkAttachmentDefinitionCreated
    message: "NetworkAttachmentDefinition has been created in following namespaces: [tenant-blue-prod, tenant-blue-dev]"
    lastTransitionTime: "2026-04-16T10:00:00Z"
```

### NetworkAttachmentDefinition (NAD)

**API Group**: `k8s.cni.cncf.io/v1`
**Kind**: `NetworkAttachmentDefinition`
**Scope**: Namespaced

**UDN-Generated NAD Config** (Layer3 Primary - validated from actual cluster):
```yaml
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: blue-network
  namespace: blue
  annotations:
    k8s.ovn.org/network-id: "11"
    k8s.ovn.org/network-name: blue_blue-network
    k8s.ovn.org/tunnel-keys: '[]'
  labels:
    k8s.ovn.org/user-defined-network: ""
  ownerReferences:
  - apiVersion: k8s.ovn.org/v1
    kind: UserDefinedNetwork
    name: blue-network
    controller: true
  finalizers:
  - k8s.ovn.org/user-defined-network-protection
spec:
  config: |
    {
      "cniVersion": "1.1.0",
      "type": "ovn-k8s-cni-overlay",
      "name": "blue_blue-network",
      "netAttachDefName": "blue/blue-network",
      "topology": "layer3",
      "role": "primary",
      "subnets": "103.103.0.0/16/24",
      "joinSubnet": "100.65.0.0/16,fd99::/64"
    }
```

**CUDN-Generated NAD Config** (Layer2 Primary with Persistent IPAM - validated from actual cluster):
```yaml
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: colored-enterprise
  namespace: red
  annotations:
    k8s.ovn.org/network-id: "13"
    k8s.ovn.org/network-name: cluster_udn_colored-enterprise
    k8s.ovn.org/tunnel-keys: '[16711696,16715779]'
  labels:
    k8s.ovn.org/user-defined-network: ""
  ownerReferences:
  - apiVersion: k8s.ovn.org/v1
    kind: ClusterUserDefinedNetwork
    name: colored-enterprise
    controller: true
  finalizers:
  - k8s.ovn.org/user-defined-network-protection
spec:
  config: |
    {
      "cniVersion": "1.1.0",
      "type": "ovn-k8s-cni-overlay",
      "name": "cluster_udn_colored-enterprise",
      "netAttachDefName": "red/colored-enterprise",
      "topology": "layer2",
      "role": "primary",
      "subnets": "192.168.0.0/16",
      "allowPersistentIPs": true,
      "joinSubnet": "100.65.0.0/16,fd99::/64",
      "transitSubnet": "100.88.0.0/16"
    }
```

**EVPN NAD Config** (documentation example - not validated):
```yaml
spec:
  config: |
    {
      "cniVersion": "1.1.0",
      "name": "evpn-network",
      "type": "ovn-k8s-cni-overlay",
      "topology": "layer2",
      "role": "primary",
      "transport": "evpn",
      "evpn": {
        "vtep": "vtep-east",
        "macVRF": {
          "vni": 10000,
          "vlanID": 100
        }
      },
      "subnets": "10.200.0.0/16",
      "joinSubnet": "100.65.0.0/16,fd99::/64",
      "netAttachDefName": "tenant-ns/evpn-network"
    }
```

---

## Code-Level Details

### File Organization

```
go-controller/pkg/clustermanager/userdefinednetwork/
├── controller.go              # Main controller logic (UDN/CUDN reconcilers)
├── controller_helper.go       # NAD create/update/delete logic
├── nad.go                     # NAD validation helpers
├── notifier/
│   ├── nad_notifier.go       # NAD event notifier
│   ├── namespace_notifier.go # Namespace event notifier
│   └── vtep_notifier.go      # VTEP event notifier (EVPN only)
├── template/
│   ├── net-attach-def-template.go  # NAD rendering from UDN/CUDN spec
│   └── render_options.go           # Template rendering options (VID injection)
└── controller_test.go         # Unit tests

go-controller/pkg/clustermanager/
└── user_defined_network_cluster_manager.go  # Manager/factory for UDN controllers
```

### Key Data Structures

```go
// Controller manages UDN and CUDN lifecycle
type Controller struct {
    // cudnController manage ClusterUserDefinedNetwork CRs.
    cudnController controller.Controller
    // udnController manage UserDefinedNetwork CRs.
    udnController controller.Controller
    // nadNotifier notifies subscribing controllers about NetworkAttachmentDefinition events.
    nadNotifier *notifier.NetAttachDefNotifier
    // namespaceInformer notifies subscribing controllers about Namespace events.
    namespaceNotifier *notifier.NamespaceNotifier
    // namespaceTracker tracks each CUDN CRs affected namespaces, enable finding stale NADs.
    // Keys are CR name, value is affected namespace names slice.
    namespaceTracker     map[string]sets.Set[string]
    namespaceTrackerLock sync.RWMutex
    // cudnMetricTracker tracks which CUDNs are counted in the CUDN gauge metric.
    // Maps (role, topology, transport) labels to the set of CUDN names sharing
    // that combination.
    // Only mutated from syncClusterUDN and initializeController (single-threaded).
    cudnMetricTracker map[cudnMetricKey]sets.Set[string]
    // renderNadFn render NAD manifest from given object, enable replacing in tests.
    renderNadFn RenderNetAttachDefManifest
    // createNetworkLock lock should be held when NAD is created to avoid having two components
    // trying to create an object with the same name.
    createNetworkLock sync.Mutex

    networkManager networkmanager.Interface

    // vidAllocator allocates cluster-wide VLAN IDs for EVPN networks.
    // VIDs are allocated per network name and stored in the NAD config JSON.
    vidAllocator id.Allocator

    // reservedVNIs tracks (VTEP, VNI) → network name to ensure no two networks
    // sharing the same VTEP use the same VNI.
    reservedVNIs     map[vniKey]string
    reservedVNIsLock sync.RWMutex

    udnClient         userdefinednetworkclientset.Interface
    udnLister         userdefinednetworklister.UserDefinedNetworkLister
    cudnLister        userdefinednetworklister.ClusterUserDefinedNetworkLister
    nadClient         netv1clientset.Interface
    nadLister         netv1lister.NetworkAttachmentDefinitionLister
    podInformer       corev1informer.PodInformer
    namespaceInformer corev1informer.NamespaceInformer
    // vtepLister provides read access to VTEP CRs for validating EVPN configuration.
    vtepLister vteplister.VTEPLister
    // vtepNotifier notifies subscribing controllers about VTEP events.
    vtepNotifier *notifier.VTEPNotifier
    // raLister provides read access to RouteAdvertisements CRs for validating no-overlay transport.
    raLister ralister.RouteAdvertisementsLister
    // raNotifier notifies subscribing controllers about RouteAdvertisements events.
    raNotifier *notifier.RouteAdvertisementsNotifier

    eventRecorder record.EventRecorder
}

// cudnToNADs maps CUDN name to its object and owned NADs
type cudnToNADs map[string]*cudnWithNADs

type cudnWithNADs struct {
    cudn *userdefinednetworkv1.ClusterUserDefinedNetwork
    nads []netv1.NetworkAttachmentDefinition
}

// Error types
type networkInUseError struct {
    err error
}

type vtepNotFoundError struct {
    vtepName string
}

type vtepNotAcceptedError struct {
    vtepName string
}

type evpnConfigError struct {
    msg string
}
```

### Informer Event Handlers

```go
// Simplified: error handling, owner lookups and the deleted-namespace path are omitted.
// RouteAdvertisements events are handled the same way by ReconcileRouteAdvertisements.

// UDN events → UDN controller queue
func (c *Controller) udnNeedUpdate(_, _ *userdefinednetworkv1.UserDefinedNetwork) bool {
    return true  // Always reconcile
}

// CUDN events → CUDN controller queue
func (c *Controller) cudnNeedUpdate(_ *userdefinednetworkv1.ClusterUserDefinedNetwork, _ *userdefinednetworkv1.ClusterUserDefinedNetwork) bool {
    return true  // Always reconcile
}

// NAD events → owning UDN/CUDN controller queue
func (c *Controller) ReconcileNetAttachDef(key string) error {
    namespace, name, _ := cache.SplitMetaNamespaceKey(key)
    nad, _ := c.nadLister.NetworkAttachmentDefinitions(namespace).Get(name)
    ownerRef := metav1.GetControllerOf(nad)
    if ownerRef == nil {
        return nil
    }

    switch ownerRef.Kind {
    case "ClusterUserDefinedNetwork":
        c.cudnController.Reconcile(ownerRef.Name)
    case "UserDefinedNetwork":
        c.udnController.Reconcile(namespace + "/" + ownerRef.Name)
    }
    return nil
}

// Namespace events → all CUDNs (check if namespace matches selector)
func (c *Controller) ReconcileNamespace(key string) error {
    namespace, _ := c.namespaceInformer.Lister().Get(key)
    namespaceLabels := labels.Set(namespace.Labels)

    c.namespaceTrackerLock.RLock()
    defer c.namespaceTrackerLock.RUnlock()

    for cudnName, affectedNamespaces := range c.namespaceTracker {
        affectedNamespace := affectedNamespaces.Has(key)

        cudn, _ := c.cudnLister.Get(cudnName)
        cudnSelector, _ := metav1.LabelSelectorAsSelector(&cudn.Spec.NamespaceSelector)
        selectedNamespace := cudnSelector.Matches(namespaceLabels)

        if affectedNamespace || selectedNamespace {
            c.cudnController.Reconcile(cudnName)
        }
    }
    return nil
}

// VTEP events → CUDNs referencing the VTEP (EVPN only)
func (c *Controller) ReconcileVTEP(vtepName string) error {
    cudns, _ := c.cudnLister.List(labels.Everything())

    for _, cudn := range cudns {
        if cudnReferencesVTEP(cudn, vtepName) {
            c.cudnController.Reconcile(cudn.Name)
        }
    }
    return nil
}
```

---

## Testing

### Unit Tests

```bash
# Run from go-controller/
# Run all UDN controller tests
go test ./pkg/clustermanager/userdefinednetwork/ -ginkgo.focus="User Defined Network Controller"

# Run specific test
go test ./pkg/clustermanager/userdefinednetwork/ -ginkgo.focus="should create NAD successfully"
```

**Test Coverage**:
- UDN create/update/delete
- CUDN create/update/delete
- NAD creation in multiple namespaces
- Namespace selector changes
- Primary network validation
- Network in use validation
- EVPN VID allocation and recovery
- VTEP validation
- Finalizer handling

### E2E Tests

```bash
# Run from test/ against a KIND cluster
# Run E2E tests for UDN (the focus also matches the CUDN CRD controller tests)
make control-plane WHAT="Network Segmentation UserDefinedNetwork CRD Controller"

# Run E2E tests for CUDN
make control-plane WHAT="Network Segmentation ClusterUserDefinedNetwork CRD Controller"

# Run E2E tests for EVPN
make control-plane WHAT="EVPN"
```

**Test Scenarios**:
- Create UDN → verify NAD created according to spec
- Create CUDN → verify NADs in each target namespace and active namespaces reported
- Update CUDN NamespaceSelector → verify NADs added/removed
- Delete UDN with running pods → verify deletion blocked → delete pods → verify UDN deleted

### Manual Testing

**Create Layer2 UDN**:
```bash
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: my-l2-network
  namespace: default
spec:
  topology: Layer2
  layer2:
    role: Secondary
    subnets:
    - "10.100.0.0/16"
    mtu: 1400
EOF

# Verify NAD created
kubectl get net-attach-def my-l2-network -n default

# Create pod using the network
cat <<EOF | kubectl apply -f -
apiVersion: v1
kind: Pod
metadata:
  name: test-pod
  namespace: default
  annotations:
    k8s.v1.cni.cncf.io/networks: my-l2-network
spec:
  containers:
  - name: test
    image: busybox
    command: ["sleep", "3600"]
EOF

# Verify pod has secondary interface
kubectl exec -n default test-pod -- ip addr
```

**Create Layer3 CUDN**:
```bash
# Label namespaces
kubectl label namespace tenant-a team=backend
kubectl label namespace tenant-b team=backend

cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: backend-network
spec:
  namespaceSelector:
    matchLabels:
      team: backend
  network:
    topology: Layer3
    layer3:
      role: Secondary
      subnets:
      - cidr: "10.200.0.0/16"
EOF

# Verify NADs created in selected namespaces
kubectl get net-attach-def backend-network -n tenant-a
kubectl get net-attach-def backend-network -n tenant-b

# Verify CUDN status
kubectl describe cudn backend-network
```

**Test EVPN VID Allocation**:
```bash
# Create VTEP first
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: VTEP
metadata:
  name: vtep-east
spec:
  cidrs:
  - "192.168.1.0/24"
EOF

# Create EVPN CUDN
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: evpn-network
spec:
  namespaceSelector:
    matchLabels:
      evpn: enabled
  network:
    topology: Layer2
    transport: EVPN
    layer2:
      role: Primary
      subnets:
      - "10.150.0.0/16"
    evpn:
      vtep: vtep-east
      macVRF:
        vni: 10000
EOF

# Check logs for VID allocation (logged at verbosity 4)
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "Allocated VID"

# Should see: "Allocated VID for MAC-VRF" network="cluster_udn_evpn-network" vid=<number>

# Verify NAD has VID in config
kubectl get net-attach-def evpn-network -n <evpn-enabled-namespace> -o jsonpath='{.spec.config}' | jq '.evpn.macVRF.vid'
```

---

## Related Documentation

- **Architecture**: [C4 Component: Cluster Manager](../../architecture/c4/components/cluster-manager.md)
- **NAD**: [NetworkAttachmentDefinition Specification](https://github.com/k8snetworkplumbingwg/network-attachment-definition-client)
- **Controllers Index**: [All Controllers](../index.md)

<!-- Future documentation (Phase 4-5):
- Network Manager Documentation: design/network-manager.md
- EVPN Design: design/evpn.md
- User Defined Network CRD Reference: api/userdefinednetwork.md
- Cluster User Defined Network CRD Reference: api/clusteruserdefinednetwork.md
-->

---

## References

- **Kubernetes Multi-Network**: [Kubernetes Network Custom Resource Definition](https://github.com/k8snetworkplumbingwg/multi-net-spec)
- **Multus CNI**: [Multus-CNI Documentation](https://github.com/k8snetworkplumbingwg/multus-cni)
- **OVN Multi-Homing**: [OVN Multi-Homing Design](http://docs.openvswitch.org/en/latest/topics/multi-homing/)
- **IEEE 802.1Q**: [VLAN Tagging Standard](https://en.wikipedia.org/wiki/IEEE_802.1Q)

---

## Document Control

| Version | Date       | Author              | Changes                                      |
|---------|------------|---------------------|----------------------------------------------|
| 1.0     | 2026-04-16 | Documentation Team  | Initial User Defined Network controller doc  |

---

**Next**: [EndpointSlice Mirror Controller](endpointslicemirror-cluster.md) (Week 5-6)

<!-- code-validated: d1130b92a 2026-12-02 -->
