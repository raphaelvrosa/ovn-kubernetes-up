# User Defined Network Cluster Controller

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

**Metrics Endpoint**: `:9109/metrics`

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
   - If network in use: re-queue with rate limiting, return status update error only
   - Otherwise: return sync error and status update error

#### Code Example

```go
// Reconcile UDN by creating/updating/deleting NAD
func (c *Controller) reconcileUDN(key string) error {
    namespace, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }

    udn, err := c.udnLister.UserDefinedNetworks(namespace).Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to get UserDefinedNetwork %q from cache: %v", key, err)
    }

    udnCopy := udn.DeepCopy()

    // Sync NAD (create/update/delete based on UDN state)
    nadCopy, syncErr := c.syncUserDefinedNetwork(udnCopy)

    // Update status regardless of sync outcome
    updateStatusErr := c.updateUserDefinedNetworkStatus(udnCopy, nadCopy, syncErr)

    // Special handling for network in use - re-queue without backoff
    var networkInUse *networkInUseError
    if errors.As(syncErr, &networkInUse) {
        c.udnController.ReconcileRateLimited(key)
        return updateStatusErr
    }

    return errors.Join(syncErr, updateStatusErr)
}

// Sync NAD for UDN
func (c *Controller) syncUserDefinedNetwork(udn *userdefinednetworkv1.UserDefinedNetwork) (*netv1.NetworkAttachmentDefinition, error) {
    if udn == nil {
        return nil, nil
    }

    // Deletion path
    if !udn.DeletionTimestamp.IsZero() {
        if controllerutil.ContainsFinalizer(udn, template.FinalizerUserDefinedNetwork) {
            // Delete NAD
            if err := c.deleteNAD(udn, udn.Namespace); err != nil {
                return nil, fmt.Errorf("failed to delete NAD [%s/%s]: %w", udn.Namespace, udn.Name, err)
            }

            // Wait for network controller to stop
            if c.networkManager.GetActiveNetwork(util.GenerateUDNNetworkName(udn.Namespace, udn.Name)) != nil {
                return nil, &networkInUseError{err: fmt.Errorf("controller for network %s is still running",
                    util.GenerateUDNNetworkName(udn.Namespace, udn.Name))}
            }

            // Remove finalizer
            controllerutil.RemoveFinalizer(udn, template.FinalizerUserDefinedNetwork)
            udn, err := c.udnClient.K8sV1().UserDefinedNetworks(udn.Namespace).Update(context.Background(), udn, metav1.UpdateOptions{})
            if err != nil {
                return nil, fmt.Errorf("failed to remove finalizer: %w", err)
            }
            klog.Infof("Finalizer removed from UserDefinedNetwork [%s/%s]", udn.Namespace, udn.Name)

            // Update metrics
            var role, topology string
            if udn.Spec.Layer2 != nil {
                role = string(udn.Spec.Layer2.Role)
            } else if udn.Spec.Layer3 != nil {
                role = string(udn.Spec.Layer3.Role)
            }
            topology = string(udn.Spec.Topology)
            metrics.DecrementUDNCount(role, topology)
            metrics.DeleteDynamicUDNNodeCount(util.GenerateUDNNetworkName(udn.Namespace, udn.Name))
        }
        return nil, nil
    }

    // Creation/update path
    if finalizerAdded := controllerutil.AddFinalizer(udn, template.FinalizerUserDefinedNetwork); finalizerAdded {
        udn, err := c.udnClient.K8sV1().UserDefinedNetworks(udn.Namespace).Update(context.Background(), udn, metav1.UpdateOptions{})
        if err != nil {
            return nil, fmt.Errorf("failed to add finalizer: %w", err)
        }
        klog.Infof("Added Finalizer to UserDefinedNetwork [%s/%s]", udn.Namespace, udn.Name)

        // Update metrics
        var role, topology string
        if udn.Spec.Layer2 != nil {
            role = string(udn.Spec.Layer2.Role)
        } else if udn.Spec.Layer3 != nil {
            role = string(udn.Spec.Layer3.Role)
        }
        topology = string(udn.Spec.Topology)
        metrics.IncrementUDNCount(role, topology)
    }

    // Create or update NAD
    return c.updateNAD(udn, udn.Namespace)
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
     d. Release EVPN VIDs (if EVPN network)
     e. Delete namespace tracker entry
     f. Decrement CUDN count metric
     g. Return
5. **Creation/Update Path**:
   - If finalizer not present:
     a. Add finalizer to CUDN
     b. Increment CUDN count metric
   - Validate EVPN VTEP exists (if EVPN transport)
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
   - If network in use: re-queue with rate limiting
   - If VTEP not found: update status, do NOT re-queue (VTEPNotifier will trigger reconciliation)
   - Otherwise: return sync error and status update error

#### Code Example

```go
// Reconcile CUDN by creating/updating/deleting NADs in selected namespaces
func (c *Controller) reconcileCUDN(key string) error {
    _, name, err := cache.SplitMetaNamespaceKey(key)
    if err != nil {
        return err
    }

    cudn, err := c.cudnLister.Get(name)
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to get CUDN %q from cache: %v", key, err)
    }

    cudnCopy := cudn.DeepCopy()

    // Sync NADs in all selected namespaces
    nads, syncErr := c.syncClusterUDN(cudnCopy)

    // Update status
    updateStatusErr := c.updateClusterUDNStatus(cudnCopy, nads, syncErr)

    // Special handling for network in use
    var networkInUse *networkInUseError
    if errors.As(syncErr, &networkInUse) {
        c.cudnController.ReconcileRateLimited(key)
        return updateStatusErr
    }

    // Special handling for VTEP not found (non-fatal, status updated, wait for VTEP creation)
    var vtepNotFound *vtepNotFoundError
    if errors.As(syncErr, &vtepNotFound) {
        return updateStatusErr
    }

    return errors.Join(syncErr, updateStatusErr)
}

// Sync NADs for CUDN in all selected namespaces
func (c *Controller) syncClusterUDN(cudn *userdefinednetworkv1.ClusterUserDefinedNetwork) ([]netv1.NetworkAttachmentDefinition, error) {
    c.namespaceTrackerLock.Lock()
    defer c.namespaceTrackerLock.Unlock()

    if cudn == nil {
        return nil, nil
    }

    cudnName := cudn.Name
    affectedNamespaces := c.namespaceTracker[cudnName]

    // Deletion path
    if !cudn.DeletionTimestamp.IsZero() {
        if controllerutil.ContainsFinalizer(cudn, template.FinalizerUserDefinedNetwork) {
            var errs []error
            for nsToDelete := range affectedNamespaces {
                if err := c.deleteNAD(cudn, nsToDelete); err != nil {
                    errs = append(errs, fmt.Errorf("failed to delete NAD [%s/%s]: %w",
                        nsToDelete, cudnName, err))
                } else {
                    c.namespaceTracker[cudnName].Delete(nsToDelete)
                }
            }

            if len(errs) > 0 {
                return nil, errors.Join(errs...)
            }

            // Wait for network controller to stop
            if c.networkManager.GetActiveNetwork(util.GenerateCUDNNetworkName(cudn.Name)) != nil {
                return nil, &networkInUseError{err: fmt.Errorf("controller for network %s is still running",
                    util.GenerateCUDNNetworkName(cudn.Name))}
            }

            // Remove finalizer
            controllerutil.RemoveFinalizer(cudn, template.FinalizerUserDefinedNetwork)
            cudn, err := c.udnClient.K8sV1().ClusterUserDefinedNetworks().Update(context.Background(), cudn, metav1.UpdateOptions{})
            if err != nil {
                return nil, fmt.Errorf("failed to remove finalizer: %w", err)
            }
            klog.Infof("Finalizer removed from CUDN %q", cudn.Name)

            // Cleanup
            delete(c.namespaceTracker, cudnName)

            var role, topology string
            if cudn.Spec.Network.Layer2 != nil {
                role = string(cudn.Spec.Network.Layer2.Role)
            } else if cudn.Spec.Network.Layer3 != nil {
                role = string(cudn.Spec.Network.Layer3.Role)
            } else if cudn.Spec.Network.Localnet != nil {
                role = string(cudn.Spec.Network.Localnet.Role)
            }
            topology = string(cudn.Spec.Network.Topology)
            metrics.DecrementCUDNCount(role, topology)
            metrics.DeleteDynamicUDNNodeCount(util.GenerateCUDNNetworkName(cudn.Name))

            // Release EVPN VIDs
            c.releaseVIDForNetwork(cudnName)
        }
        return nil, nil
    }

    // Creation/update path
    if _, exist := c.namespaceTracker[cudnName]; !exist {
        c.namespaceTracker[cudnName] = sets.Set[string]{}
    }

    if finalizerAdded := controllerutil.AddFinalizer(cudn, template.FinalizerUserDefinedNetwork); finalizerAdded {
        var err error
        cudn, err = c.udnClient.K8sV1().ClusterUserDefinedNetworks().Update(context.Background(), cudn, metav1.UpdateOptions{})
        if err != nil {
            return nil, fmt.Errorf("failed to add finalizer: %w", err)
        }
        klog.Infof("Added Finalizer to CUDN %q", cudnName)

        var role, topology string
        if cudn.Spec.Network.Layer2 != nil {
            role = string(cudn.Spec.Network.Layer2.Role)
        } else if cudn.Spec.Network.Layer3 != nil {
            role = string(cudn.Spec.Network.Layer3.Role)
        } else if cudn.Spec.Network.Localnet != nil {
            role = string(cudn.Spec.Network.Localnet.Role)
        }
        topology = string(cudn.Spec.Network.Topology)
        metrics.IncrementCUDNCount(role, topology)
    }

    // Validate EVPN VTEP if EVPN transport
    if err := c.validateEVPNVTEP(cudn); err != nil {
        return nil, err
    }

    // Get selected namespaces
    selectedNamespaces, err := c.getSelectedNamespaces(cudn.Spec.NamespaceSelector)
    if err != nil {
        return nil, fmt.Errorf("failed to get selected namespaces: %w", err)
    }

    // Delete NADs in obsolete namespaces
    var errs []error
    for nsToDelete := range affectedNamespaces.Difference(selectedNamespaces) {
        if err := c.deleteNAD(cudn, nsToDelete); err != nil {
            errs = append(errs, fmt.Errorf("failed to delete NAD [%s/%s]: %w", nsToDelete, cudnName, err))
        } else {
            c.namespaceTracker[cudnName].Delete(nsToDelete)
        }
    }

    // Create/update NADs in selected namespaces
    var nads []netv1.NetworkAttachmentDefinition
    for nsToUpdate := range selectedNamespaces {
        nad, err := c.updateNAD(cudn, nsToUpdate)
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

For primary networks (Role=Primary), the controller enforces that only ONE primary NAD can exist per namespace:

```go
// Atomic NAD creation with primary network validation
func (c *Controller) updateNAD(obj client.Object, namespace string) (*netv1.NetworkAttachmentDefinition, error) {
    // Check if primary network requires UDN label on namespace
    if utiludn.IsPrimaryNetwork(template.GetSpec(obj)) {
        ns, err := c.namespaceInformer.Lister().Get(namespace)
        if err != nil {
            return nil, fmt.Errorf("failed to get namespace %q: %w", namespace, err)
        }

        if _, exists := ns.Labels[types.RequiredUDNNamespaceLabel]; !exists {
            return nil, util.NewInvalidPrimaryNetworkError(namespace)
        }
    }

    existingNAD, err := c.nadLister.NetworkAttachmentDefinitions(namespace).Get(obj.GetName())
    if err != nil && !apierrors.IsNotFound(err) {
        return nil, fmt.Errorf("failed to get NAD %s/%s: %v", namespace, obj.GetName(), err)
    }

    // Allocate EVPN VIDs if EVPN transport
    renderOpts, err := c.allocateEVPNVIDsIfNeeded(obj)
    if err != nil {
        return nil, fmt.Errorf("failed to allocate EVPN VIDs: %w", err)
    }

    // Render NAD manifest from UDN/CUDN spec
    desiredNAD, err := c.renderNadFn(obj, namespace, renderOpts...)
    if err != nil {
        return nil, fmt.Errorf("failed to render NAD: %w", err)
    }

    nadCopy := existingNAD.DeepCopy()

    // NAD creation path
    if nadCopy == nil {
        // Lock to prevent concurrent primary NAD creation
        c.createNetworkLock.Lock()
        defer c.createNetworkLock.Unlock()

        if utiludn.IsPrimaryNetwork(template.GetSpec(obj)) {
            actualNads, err := c.nadLister.NetworkAttachmentDefinitions(namespace).List(labels.Everything())
            if err != nil {
                return nil, fmt.Errorf("failed to list NADs: %w", err)
            }
            // Best-effort check: no primary NAD exists
            if err := PrimaryNetAttachDefNotExist(actualNads); err != nil {
                return nil, err
            }
        }

        newNAD, err := c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(namespace).Create(
            context.Background(), desiredNAD, metav1.CreateOptions{})
        if err != nil {
            return nil, fmt.Errorf("failed to create NAD: %w", err)
        }
        klog.Infof("Created NAD [%s/%s]", newNAD.Namespace, newNAD.Name)
        return newNAD, nil
    }

    // NAD update path
    if !metav1.IsControlledBy(nadCopy, obj) {
        return nil, fmt.Errorf("foreign NAD with desired name exists [%s/%s]", nadCopy.Namespace, nadCopy.Name)
    }

    // Preserve internal (k8s.ovn.org) annotations
    for k, v := range nadCopy.Annotations {
        if strings.HasPrefix(k, types.OvnK8sPrefix) {
            if desiredNAD.Annotations == nil {
                desiredNAD.Annotations = make(map[string]string)
            }
            desiredNAD.Annotations[k] = v
        }
    }

    // Skip update if no changes
    if reflect.DeepEqual(nadCopy.Spec.Config, desiredNAD.Spec.Config) &&
       reflect.DeepEqual(nadCopy.ObjectMeta.Labels, desiredNAD.ObjectMeta.Labels) &&
       reflect.DeepEqual(desiredNAD.Annotations, nadCopy.Annotations) {
        return nadCopy, nil
    }

    nadCopy.Spec.Config = desiredNAD.Spec.Config
    nadCopy.ObjectMeta.Labels = desiredNAD.ObjectMeta.Labels
    nadCopy.Annotations = desiredNAD.Annotations
    updatedNAD, err := c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(nadCopy.Namespace).Update(
        context.Background(), nadCopy, metav1.UpdateOptions{})
    if err != nil {
        return nil, fmt.Errorf("failed to update NAD: %w", err)
    }
    klog.Infof("Updated NAD [%s/%s]", updatedNAD.Namespace, updatedNAD.Name)

    return updatedNAD, nil
}
```

### NAD Deletion Logic

NAD deletion is protected by a "network in use" check that prevents deletion if pods are attached:

```go
// Delete NAD with network-in-use validation
func (c *Controller) deleteNAD(obj client.Object, namespace string) error {
    nad, err := c.nadLister.NetworkAttachmentDefinitions(namespace).Get(obj.GetName())
    if err != nil && !apierrors.IsNotFound(err) {
        return fmt.Errorf("failed to get NAD %s/%s: %v", namespace, obj.GetName(), err)
    }
    nadCopy := nad.DeepCopy()

    if nadCopy == nil ||
       !metav1.IsControlledBy(nadCopy, obj) ||
       !controllerutil.ContainsFinalizer(nadCopy, template.FinalizerUserDefinedNetwork) {
        return nil
    }

    // Validate no pods are using the NAD
    pods, err := c.podInformer.Lister().Pods(nadCopy.Namespace).List(labels.Everything())
    if err != nil {
        return fmt.Errorf("failed to list pods: %w", err)
    }

    // Best-effort check: NAD not in use
    if err := NetAttachDefNotInUse(nadCopy, pods); err != nil {
        return &networkInUseError{err: err}
    }

    // Remove finalizer
    controllerutil.RemoveFinalizer(nadCopy, template.FinalizerUserDefinedNetwork)
    updatedNAD, err := c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(nadCopy.Namespace).Update(
        context.Background(), nadCopy, metav1.UpdateOptions{})
    if err != nil {
        return fmt.Errorf("failed to remove NAD finalizer: %w", err)
    }
    klog.Infof("Finalizer removed from NAD [%s/%s]", updatedNAD.Namespace, updatedNAD.Name)

    // Delete NAD
    err = c.nadClient.K8sCniCncfIoV1().NetworkAttachmentDefinitions(updatedNAD.Namespace).Delete(
        context.Background(), updatedNAD.Name, metav1.DeleteOptions{})
    if err != nil && !apierrors.IsNotFound(err) {
        return err
    }
    klog.Infof("Deleted NAD [%s/%s]", updatedNAD.Namespace, updatedNAD.Name)

    return nil
}

// Check if NAD is in use by any pod
func NetAttachDefNotInUse(nad *netv1.NetworkAttachmentDefinition, pods []*corev1.Pod) error {
    nadName := util.GetNADName(nad.Namespace, nad.Name)
    var connectedPods []string
    for _, pod := range pods {
        podNetworks, err := util.UnmarshalPodAnnotationAllNetworks(pod.Annotations)
        if err != nil && !util.IsAnnotationNotSetError(err) {
            return fmt.Errorf("failed to verify NAD not in use: unmarshal pod annotation failed: %w", err)
        }
        if _, ok := podNetworks[nadName]; ok {
            connectedPods = append(connectedPods, pod.Namespace+"/"+pod.Name)
        }
    }
    if len(connectedPods) > 0 {
        slices.Sort(connectedPods)
        return fmt.Errorf("network in use by the following pods: %v", connectedPods)
    }
    return nil
}
```

### EVPN VID Allocation

For EVPN networks, the controller allocates cluster-wide VLAN IDs (VIDs) for MAC-VRF and IP-VRF:

#### VID Allocation Algorithm

```go
// Allocate VIDs for EVPN networks
func (c *Controller) allocateEVPNVIDsIfNeeded(obj client.Object) ([]template.RenderOption, error) {
    spec := template.GetSpec(obj)
    if spec.GetTransport() != userdefinednetworkv1.TransportOptionEVPN {
        return nil, nil
    }

    if !util.IsEVPNEnabled() {
        return nil, fmt.Errorf("EVPN transport requested but EVPN feature is not enabled")
    }

    evpnCfg := spec.GetEVPN()
    if evpnCfg == nil {
        return nil, nil
    }

    networkName := obj.GetName()
    var macVRFVID, ipVRFVID int

    // Allocate VID for MAC-VRF if present (Layer2 topology)
    if evpnCfg.MACVRF != nil {
        vid, err := c.vidAllocator.AllocateID(macVRFKey(networkName))
        if err != nil {
            return nil, fmt.Errorf("failed to allocate VID for MAC-VRF: %w", err)
        }
        macVRFVID = vid
        klog.V(4).InfoS("Allocated VID for MAC-VRF", "network", networkName, "vid", vid)
    }

    // Allocate VID for IP-VRF if present (Layer3 topology)
    if evpnCfg.IPVRF != nil {
        vid, err := c.vidAllocator.AllocateID(ipVRFKey(networkName))
        if err != nil {
            return nil, fmt.Errorf("failed to allocate VID for IP-VRF: %w", err)
        }
        ipVRFVID = vid
        klog.V(4).InfoS("Allocated VID for IP-VRF", "network", networkName, "vid", vid)
    }

    // Return render options with allocated VIDs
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
// Recover VIDs from existing EVPN NADs on controller startup
func (c *Controller) recoverEVPNVIDs(cudnNADs cudnToNADs) {
    // Extract EVPN CUDNs with NADs
    evpnCUDNs := make([]*cudnWithNADs, 0, len(cudnNADs))
    for _, entry := range cudnNADs {
        if entry.cudn.Spec.Network.Transport != userdefinednetworkv1.TransportOptionEVPN {
            continue
        }
        if len(entry.nads) == 0 {
            continue
        }
        evpnCUDNs = append(evpnCUDNs, entry)
    }

    // Sort by creation timestamp (oldest first) for deterministic conflict resolution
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
        if err := c.recoverEVPNVIDsForCUDN(entry.cudn.Name); err != nil {
            klog.Errorf("VID recovery failed for EVPN CUDN %s: %v. "+
                "The CUDN will be reconciled and existing NAD VIDs will be preserved if possible.",
                entry.cudn.Name, err)
            c.cudnController.Reconcile(entry.cudn.Name)
        }
    }
}

// Recover VIDs for a single CUDN using NetworkManager's cache
func (c *Controller) recoverEVPNVIDsForCUDN(cudnName string) error {
    networkName := util.GenerateCUDNNetworkName(cudnName)

    // Use NetworkManager's cached NetInfo (already parsed NAD)
    netInfo := c.networkManager.GetNetwork(networkName)
    if netInfo == nil {
        return fmt.Errorf("network %s not found in NetworkManager cache", networkName)
    }

    macVRFVID := netInfo.EVPNMACVRFVID()
    ipVRFVID := netInfo.EVPNIPVRFVID()

    if macVRFVID == 0 && ipVRFVID == 0 {
        klog.V(4).Infof("EVPN CUDN %s has no VIDs allocated yet", cudnName)
        return nil
    }

    if err := c.reserveRecoveredVIDs(cudnName, macVRFVID, ipVRFVID); err != nil {
        return fmt.Errorf("failed to reserve VIDs: %w", err)
    }

    klog.V(4).Infof("Recovered VIDs for CUDN %s (macVRF=%d, ipVRF=%d)", cudnName, macVRFVID, ipVRFVID)
    return nil
}

// Reserve recovered VIDs
func (c *Controller) reserveRecoveredVIDs(networkName string, macVRFVID, ipVRFVID int) error {
    var errs []error

    if macVRFVID > 0 {
        if err := c.vidAllocator.ReserveID(macVRFKey(networkName), macVRFVID); err != nil {
            errs = append(errs, fmt.Errorf("failed to reserve VID %d for MAC-VRF: %w", macVRFVID, err))
        } else {
            klog.V(4).Infof("Recovered VID %d for MAC-VRF of network %s", macVRFVID, networkName)
        }
    }
    if ipVRFVID > 0 {
        if err := c.vidAllocator.ReserveID(ipVRFKey(networkName), ipVRFVID); err != nil {
            errs = append(errs, fmt.Errorf("failed to reserve VID %d for IP-VRF: %w", ipVRFVID, err))
        } else {
            klog.V(4).Infof("Recovered VID %d for IP-VRF of network %s", ipVRFVID, networkName)
        }
    }

    return errors.Join(errs...)
}
```

#### VID Release

VIDs are released when a CUDN is deleted:

```go
// Release VIDs for deleted network
func (c *Controller) releaseVIDForNetwork(networkName string) {
    macVID := c.vidAllocator.ReleaseID(macVRFKey(networkName))
    ipVID := c.vidAllocator.ReleaseID(ipVRFKey(networkName))
    if macVID >= 0 || ipVID >= 0 {
        klog.V(4).Infof("Released VIDs for network %s: MAC-VRF=%d, IP-VRF=%d", networkName, macVID, ipVID)
    }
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

For EVPN networks, the controller validates that the referenced VTEP CR exists:

```go
// Validate EVPN VTEP exists
func (c *Controller) validateEVPNVTEP(cudn *userdefinednetworkv1.ClusterUserDefinedNetwork) error {
    if cudn.Spec.Network.Transport != userdefinednetworkv1.TransportOptionEVPN {
        return nil // Not an EVPN network
    }

    if !util.IsEVPNEnabled() {
        return fmt.Errorf("EVPN transport requested but EVPN feature is not enabled")
    }

    // CEL validation ensures EVPN is set when transport is EVPN
    vtepName := cudn.Spec.Network.EVPN.VTEP
    _, err := c.vtepLister.Get(vtepName)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return &vtepNotFoundError{vtepName: vtepName}
        }
        return fmt.Errorf("failed to get VTEP %q: %w", vtepName, err)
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
    // Reserve VID 0 and VID 1 (IEEE 802.1Q standard and convention)
    if err := c.vidAllocator.ReserveID(reservedVIDZeroKey, 0); err != nil {
        return fmt.Errorf("failed to reserve VID 0: %w", err)
    }
    if err := c.vidAllocator.ReserveID(reservedVIDOneKey, 1); err != nil {
        return fmt.Errorf("failed to reserve VID 1: %w", err)
    }

    // Build CUDN → NADs index
    cudnNADs, err := c.buildCUDNToNADs()
    if err != nil {
        return err
    }
    if len(cudnNADs) == 0 {
        return nil
    }

    // Initialize namespace tracker
    c.initializeNamespaceTracker(cudnNADs)

    // Recover EVPN VID allocations from existing NADs
    if util.IsEVPNEnabled() {
        c.recoverEVPNVIDs(cudnNADs)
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
func (c *Controller) updateUserDefinedNetworkStatus(udn *userdefinednetworkv1.UserDefinedNetwork, nad *netv1.NetworkAttachmentDefinition, syncError error) error {
    if udn == nil {
        return nil
    }

    networkCreatedCondition := newNetworkCreatedCondition(nad, syncError)

    updated := meta.SetStatusCondition(&udn.Status.Conditions, *networkCreatedCondition)
    if !updated {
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
    udnApplyConf := udnapplyconfkv1.UserDefinedNetwork(udn.Name, udn.Namespace).
        WithStatus(udnapplyconfkv1.UserDefinedNetworkStatus().
            WithConditions(conditionsApply...))
    opts := metav1.ApplyOptions{FieldManager: "user-defined-network-controller"}
    udn, err = c.udnClient.K8sV1().UserDefinedNetworks(udn.Namespace).ApplyStatus(context.Background(), udnApplyConf, opts)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return nil
        }
        return fmt.Errorf("failed to update UDN status: %w", err)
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
  - `SyncError`: Generic sync error
  - `VTEPNotFound`: EVPN VTEP does not exist
  - `NetworkAttachmentDefinitionSyncError`: NAD sync error

### ClusterUserDefinedNetwork Status

```go
func (c *Controller) updateClusterUDNStatus(cudn *userdefinednetworkv1.ClusterUserDefinedNetwork, nads []netv1.NetworkAttachmentDefinition, syncError error) error {
    if cudn == nil {
        return nil
    }

    // Sort NADs by namespace for consistent ordering
    slices.SortFunc(nads, func(a, b netv1.NetworkAttachmentDefinition) int {
        return strings.Compare(a.Namespace, b.Namespace)
    })

    networkCreatedCondition := newClusterNetworkCreatedCondition(nads, syncError)

    updated := meta.SetStatusCondition(&cudn.Status.Conditions, networkCreatedCondition)
    if !updated {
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
    var err error
    applyConf := udnapplyconfkv1.ClusterUserDefinedNetwork(cudn.Name).
        WithStatus(udnapplyconfkv1.ClusterUserDefinedNetworkStatus().
            WithConditions(conditionsApply...))
    opts := metav1.ApplyOptions{FieldManager: "user-defined-network-controller"}
    cudnName := cudn.Name
    cudn, err = c.udnClient.K8sV1().ClusterUserDefinedNetworks().ApplyStatus(context.Background(), applyConf, opts)
    if err != nil {
        if apierrors.IsNotFound(err) {
            return nil
        }
        return fmt.Errorf("failed to update CUDN status %q: %w", cudnName, err)
    }
    klog.Infof("Updated status ClusterUserDefinedNetwork %q", cudn.Name)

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

        // Check for specific error types
        var vtepNotFound *vtepNotFoundError
        if errors.As(syncError, &vtepNotFound) {
            condition.Reason = reasonVTEPNotFound
            condition.Message = fmt.Sprintf("Cannot create network: VTEP '%s' does not exist. "+
                "Create the VTEP CR first or update the CUDN to reference an existing VTEP.",
                vtepNotFound.vtepName)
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
// Default controller rate limiter
udnCfg := &controller.ControllerConfig[userdefinednetworkv1.UserDefinedNetwork]{
    RateLimiter:    workqueue.DefaultTypedControllerRateLimiter[string](),
    Reconcile:      c.reconcileUDN,
    ObjNeedsUpdate: c.udnNeedUpdate,
    Threadiness:    1,
    Informer:       udnInformer.Informer(),
    Lister:         udnLister.List,
}
```

**Exponential Backoff**:
- Base delay: 5ms
- Max delay: 1000s
- Network in use errors: custom re-queue without exponential backoff

### Memory Usage

- **Namespace Tracker**: O(C × N) where C = CUDNs, N = avg namespaces per CUDN
- **VID Allocator**: O(V) where V = allocated VIDs (max 4094)
- **Informer Caches**: O(U + C + N + P) where U = UDNs, C = CUDNs, N = NADs, P = Pods

---

## Metrics

All metrics exposed on `:9109/metrics`:

### UDN/CUDN Count Metrics

```go
// ovnkube_cluster_manager_udn_count - Number of UserDefinedNetworks by role and topology
// Labels: role (Primary/Secondary), topology (Layer2/Layer3)
metricUDNCount.WithLabelValues("Secondary", "Layer2").Inc()
metricUDNCount.WithLabelValues("Secondary", "Layer3").Inc()

// ovnkube_cluster_manager_cudn_count - Number of ClusterUserDefinedNetworks by role and topology
// Labels: role (Primary/Secondary), topology (Layer2/Layer3/Localnet)
metricCUDNCount.WithLabelValues("Primary", "Layer3").Inc()
metricCUDNCount.WithLabelValues("Secondary", "Localnet").Inc()
```

**Example Queries**:
```promql
# Total UDNs
sum(ovnkube_cluster_manager_udn_count)

# Total CUDNs
sum(ovnkube_cluster_manager_cudn_count)

# Layer2 networks
sum(ovnkube_cluster_manager_udn_count{topology="Layer2"})
sum(ovnkube_cluster_manager_cudn_count{topology="Layer2"})

# Primary networks
sum(ovnkube_cluster_manager_cudn_count{role="Primary"})
```

### Dynamic UDN Node Count Metrics

```go
// ovnkube_cluster_manager_dynamic_udn_node_count - Number of nodes with a CUDN/UDN active
// Label: network_name
metrics.SetDynamicUDNNodeCount(util.GenerateCUDNNetworkName(cudn.Name), float64(nodeCount))
metrics.DeleteDynamicUDNNodeCount(util.GenerateCUDNNetworkName(cudn.Name))
```

**Example Queries**:
```promql
# Nodes per network
ovnkube_cluster_manager_dynamic_udn_node_count

# Max nodes for any network
max(ovnkube_cluster_manager_dynamic_udn_node_count)
```

### Common Controller Metrics

```promql
# Reconciliation latency
histogram_quantile(0.99, rate(controller_reconcile_duration_seconds_bucket{controller="user-defined-network-controller"}[5m]))

# Reconciliation error rate
rate(controller_reconcile_errors_total{controller="user-defined-network-controller"}[5m])

# Work queue depth
controller_queue_depth{controller="user-defined-network-controller"}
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
    ipamLifecycle: Persistent  # or Ephemeral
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
      - "10.200.0.0/16"
    evpn:  # Only if transport: EVPN
      vtep: vtep-east
      macVRF:  # For Layer2
        vni: 10000
      ipVRF:  # For Layer3
        vni: 20000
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
    cudnController controller.Controller  // CUDN reconciler
    udnController  controller.Controller  // UDN reconciler
    nadNotifier    *notifier.NetAttachDefNotifier
    namespaceNotifier *notifier.NamespaceNotifier
    vtepNotifier   *notifier.VTEPNotifier  // EVPN only

    // Namespace tracker: CUDN name → affected namespaces
    namespaceTracker     map[string]sets.Set[string]
    namespaceTrackerLock sync.RWMutex

    // VID allocator for EVPN networks (1-4094)
    vidAllocator id.Allocator

    // Lock for atomic NAD creation (primary network validation)
    createNetworkLock sync.Mutex

    networkManager networkmanager.Interface

    udnClient         userdefinednetworkclientset.Interface
    udnLister         userdefinednetworklister.UserDefinedNetworkLister
    cudnLister        userdefinednetworklister.ClusterUserDefinedNetworkLister
    nadClient         netv1clientset.Interface
    nadLister         netv1lister.NetworkAttachmentDefinitionLister
    podInformer       corev1informer.PodInformer
    namespaceInformer corev1informer.NamespaceInformer
    vtepLister        vteplister.VTEPLister  // EVPN only

    eventRecorder     record.EventRecorder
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
```

### Informer Event Handlers

```go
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
# Run all UDN controller tests
make test GINKGO_FOCUS="User Defined Network Controller"

# Run specific test
make test GINKGO_FOCUS="should create NAD for UDN"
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
# Run E2E tests for UDN
make test-e2e GINKGO_FOCUS="UserDefinedNetwork"

# Run E2E tests for CUDN
make test-e2e GINKGO_FOCUS="ClusterUserDefinedNetwork"

# Run E2E tests for EVPN
make test-e2e GINKGO_FOCUS="EVPN"
```

**Test Scenarios**:
- Create UDN → verify NAD created → verify pod connectivity
- Create CUDN → verify NADs in selected namespaces → verify cross-namespace connectivity
- Update CUDN NamespaceSelector → verify NADs added/removed
- Delete UDN with running pods → verify deletion blocked → delete pods → verify UDN deleted
- Create EVPN CUDN → verify VID allocation → verify VID recovery on restart
- Create EVPN CUDN before VTEP → verify status VTEPNotFound → create VTEP → verify NADs created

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
kubectl get nad my-l2-network -n default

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
      - "10.200.0.0/16"
EOF

# Verify NADs created in selected namespaces
kubectl get nad backend-network -n tenant-a
kubectl get nad backend-network -n tenant-b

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
  vtepIP: "192.168.1.1"
  localIP: "192.168.1.10"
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

# Check logs for VID allocation
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "Allocated VID"

# Should see: "Allocated VID for MAC-VRF network=evpn-network vid=<number>"

# Verify NAD has VID in config
kubectl get nad evpn-network -n <evpn-enabled-namespace> -o jsonpath='{.spec.config}' | jq '.evpn.macVRF.vlanID'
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
