# Localnet User Defined Network Controller

## Overview

The **Localnet User Defined Network Controller** manages network infrastructure for localnet-topology User Defined Networks (UDNs). Localnet networks provide direct connectivity to the physical underlay network, allowing pods to communicate with external systems without requiring NAT or routing through gateway nodes.

This controller is the simplest of the three UDN controller types (Layer2, Layer3, Localnet), inheriting most functionality from `BaseLayer2UserDefinedNetworkController` while adding localnet-specific port configuration.

### Related Documentation
- **Parent Controller**: [UDN-Enabled Service Controller](./udnenabledsvc-controller.md) (manages service endpoints)
- **Related Controllers**: 
  - [Layer2 UDN Network Controller](./udn-layer2-network-controller.md) (flat network topology)
  - [Layer3 UDN Network Controller](./udn-layer3-network-controller.md) (routed topology)
- **Key Differences**: See [comparison table](#comparison-with-other-udn-controllers) below

## Key Differences from Layer2 UDN Controller

| Aspect | Layer2 UDN | Localnet UDN |
|--------|-----------|--------------|
| **Switch Name** | `<network>_cluster_wide_switch` | `<network>_localnet_switch` |
| **External Connectivity** | Via gateway routers with NAT | Direct to underlay network (no NAT) |
| **Localnet Port** | Not created | Learning switch port with type "localnet" |
| **VLAN Tagging** | Not supported | Optional VLAN tag on localnet port |
| **Physical Network** | Not required | Maps to physical network name |
| **Load Balancers** | Attached to switch | Not attached (relies on underlay) |
| **Use Case** | Isolated overlay networks | Provider networks, legacy workloads |

## Controller Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Instantiation
    Instantiation --> Start
    Start --> Init
    Init --> Run
    Run --> WatchingResources
    WatchingResources --> ReconciliationLoop
    ReconciliationLoop --> ReconciliationLoop: Resource events
    ReconciliationLoop --> Stop: Context cancelled
    Stop --> Cleanup
    Cleanup --> [*]
    
    note right of Instantiation
        Created by ControllerManager
        for each localnet NAD
    end note
    
    note right of Init
        - Create localnet switch
        - Create localnet port (type: localnet)
        - Configure VLAN (if specified)
    end note
    
    note right of Run
        - Watch namespaces and pods
        - Watch MultiNetworkPolicies (if enabled)
        - Start NetworkQoS controller (if enabled)
    end note
```

### Instantiation

**Location**: `go-controller/pkg/controllermanager/controller_manager.go` (`NewNetworkController`)

The localnet controller is instantiated by the `ControllerManager` when a `NetworkAttachmentDefinition` (NAD) with localnet topology is created:

```go
// From controller_manager.go (NewNetworkController)
case ovntypes.LocalnetTopology:
    oc := ovn.NewLocalnetUserDefinedNetworkController(cnci, nInfo, cm.networkManager.Interface(), cm.addressSetManager,
        cm.nodeController)
    return oc, nil
```

**Constructor**: `go-controller/pkg/ovn/localnet_user_defined_network_controller.go` (`NewLocalnetUserDefinedNetworkController`)

```go
func NewLocalnetUserDefinedNetworkController(
    cnci *CommonNetworkControllerInfo,
    netInfo util.NetInfo,
    networkManager networkmanager.Interface,
    addressSetManager *addresssetmanager.AddressSetManager,
    nodeReconciler *nodecontroller.NodeController,
) *LocalnetUserDefinedNetworkController
```

**Parameters**:
- `cnci`: Shared components (watch factory, kube client, OVN NBDB client)
- `netInfo`: Network configuration (name, topology, subnets, VLAN)
- `networkManager`: Manages network lifecycle across the cluster
- `addressSetManager`: Shared address set manager, used to clean up the controller's address sets
- `nodeReconciler`: Shared node controller; the localnet controller only uses its node annotation cache and does not register a node handler

**Struct Definition** (`localnet_user_defined_network_controller.go`):

```go
type LocalnetUserDefinedNetworkController struct {
    BaseLayer2UserDefinedNetworkController
}
```

**Key Properties Inherited**:
- `BaseUserDefinedNetworkController`: Core UDN functionality
- `BaseNetworkController`: Common network operations
- `logicalPortCache`: Pod to OVN port mapping
- `addressSetFactory`: Creates OVN address sets for NetworkPolicies
- `podAnnotationAllocator`: Allocates IP addresses (set only when `allocatesPodAnnotation()` is true)

### Start Phase

**Method**: `Start(ctx context.Context) error`  
**Location**: `localnet_user_defined_network_controller.go`

```go
func (oc *LocalnetUserDefinedNetworkController) Start(ctx context.Context) error {
    klog.Infof("Starting controller for UDN %s", oc.GetNetworkName())
    // ... (logs how long the start took)

    if err := oc.init(); err != nil {
        return err
    }
    if err := oc.run(ctx); err != nil {
        return err
    }
    return nil
}
```

**Sequence**:
1. **Initialization** (`init()`) - Creates OVN logical entities
2. **Run** (`run()`) - Starts resource watchers and reconciliation loops

### Initialization Phase

**Method**: `init() error`  
**Location**: `localnet_user_defined_network_controller.go`

The initialization creates the localnet switch and localnet port that bridges to the physical network:

```go
func (oc *LocalnetUserDefinedNetworkController) init() error {
    // Create the localnet switch (inherits subnet configuration from NAD)
    switchName := oc.GetNetworkScopedSwitchName(types.OVNLocalnetSwitch)
    logicalSwitch, err := oc.initializeLogicalSwitch(
        switchName, 
        oc.Subnets(),        // From NAD spec
        oc.ExcludeSubnets(), 
        oc.ReservedSubnets(), 
        "",                  // No load balancer groups for localnet
        "",
    )
    
    // Create localnet port - the gateway to physical network
    logicalSwitchPort := nbdb.LogicalSwitchPort{
        Name:      oc.GetNetworkScopedName(types.OVNLocalnetPort),
        Addresses: []string{"unknown"},  // Learning port
        Type:      "localnet",           // Special port type
        Options:   oc.localnetPortNetworkNameOptions(),
    }
    
    // Add VLAN tag if specified in NAD
    intVlanID := int(oc.Vlan())
    if intVlanID != 0 {
        logicalSwitchPort.TagRequest = &intVlanID
    }
    
    // Create the port on the switch
    err = libovsdbops.CreateOrUpdateLogicalSwitchPortsOnSwitch(
        oc.nbClient, 
        logicalSwitch, 
        &logicalSwitchPort,
    )
    
    return nil
}
```

**Created OVN Resources**:
1. **Logical Switch** (`<network>_localnet_switch`)
   - Acts as bridge between OVN overlay and physical underlay
   - Configured with subnets from NAD
2. **Localnet Logical Switch Port** (`<network>_localnet_port`)
   - Type: `localnet` (special OVN port type)
   - Addresses: `unknown` (learning switch port)
   - Maps to physical network via `network_name` option
   - Optional VLAN tag for network segmentation

**Localnet Port Options** (`localnetPortNetworkNameOptions()`):

```go
func (oc *LocalnetUserDefinedNetworkController) localnetPortNetworkNameOptions() map[string]string {
    localnetLSPOptions := map[string]string{
        "network_name": oc.GetNetworkName(),
    }
    // Use physical network name if specified in NAD
    if oc.PhysicalNetworkName() != "" {
        localnetLSPOptions["network_name"] = oc.PhysicalNetworkName()
    }
    return localnetLSPOptions
}
```

### Run Phase

**Method**: `run(ctx context.Context) error`  
**Location**: `localnet_user_defined_network_controller.go`

```go
func (oc *LocalnetUserDefinedNetworkController) run(ctx context.Context) error {
    return oc.BaseLayer2UserDefinedNetworkController.run(ctx)
}
```

Delegates to base controller (`go-controller/pkg/ovn/base_secondary_layer2_network_controller.go`) which starts watchers for:
- **Namespaces**: Required for MultiNetworkPolicy support (only registered when multi-network policy is enabled)
- **Pods**: Creates logical switch ports for pod interfaces
- **MultiNetworkPolicies**: Creates ACLs and port groups (if multi-network policy is enabled)

It also starts the NetworkQoS controller when `EnableNetworkQoS` is set. The localnet controller does not watch nodes or IPAMClaims; IPAMClaims are handled by cluster manager.

### Stop Phase

**Method**: `Stop()`  
**Location**: `localnet_user_defined_network_controller.go`

```go
func (oc *LocalnetUserDefinedNetworkController) Stop() {
    klog.Infof("Stopping controller for UDN %s", oc.GetNetworkName())
    oc.BaseLayer2UserDefinedNetworkController.stop()
}
```

**Actions**:
1. Stops all resource watchers
2. Cancels context to stop reconciliation loops
3. Waits for goroutines to complete
4. Does **not** delete OVN resources (handled by `Cleanup()`)

### Cleanup Phase

**Method**: `Cleanup(_ context.Context) error`  
**Location**: `localnet_user_defined_network_controller.go`

```go
func (oc *LocalnetUserDefinedNetworkController) Cleanup(_ context.Context) error {
    return oc.BaseLayer2UserDefinedNetworkController.cleanup()
}
```

Called when the `NetworkAttachmentDefinition` is deleted. Deletes all OVN resources:
- Logical switch (`<network>_localnet_switch`)
- Localnet port (`<network>_localnet_port`)
- All pod logical switch ports
- Address sets (for NetworkPolicies)
- Port groups (for NetworkPolicies)

## OVN Logical Topology

### Localnet Topology Example

```
┌─────────────────────────────────────────────────────────────┐
│                   Physical Underlay Network                  │
│                    (e.g., VLAN 100, 192.168.1.0/24)         │
└────────────────────┬────────────────────────────────────────┘
                     │
                     │ bridge mapping (br-ex)
                     │
           ┌─────────▼──────────┐
           │  Localnet Port     │  Type: localnet
           │  Addresses: unknown│  VLAN: 100
           │  Name: net1_localnet_port
           └─────────┬──────────┘
                     │
           ┌─────────▼──────────────────────────────────┐
           │    Logical Switch                          │
           │    net1_localnet_switch                    │
           │    Subnet: 192.168.1.0/24                  │
           └─┬───────────┬───────────┬─────────────────┘
             │           │           │
        ┌────▼────┐ ┌────▼────┐ ┌────▼────┐
        │ Pod LSP │ │ Pod LSP │ │ Pod LSP │
        │ pod-a   │ │ pod-b   │ │ pod-c   │
        │ .1.10   │ │ .1.20   │ │ .1.30   │
        └─────────┘ └─────────┘ └─────────┘
```

**Traffic Flow**:
- Pod-to-Pod: Switched directly on logical switch (same as Layer2)
- Pod-to-External: Flows through localnet port → physical network
- External-to-Pod: Physical network → localnet port → pod LSP
- **No NAT**: Pod IPs are visible on physical network

### VLAN Tagging Example

When NAD specifies `vlanID: 100`:

```yaml
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: provider-net
spec:
  config: |
    {
      "cniVersion": "0.4.0",
      "name": "provider-net",
      "type": "ovn-k8s-cni-overlay",
      "topology": "localnet",
      "subnets": "192.168.1.0/24",
      "vlanID": 100,
      "netAttachDefName": "default/provider-net"
    }
```

OVN configuration:
```
Logical_Switch_Port: net1_localnet_port
    addresses: ["unknown"]
    type: localnet
    options: {network_name="provider-net"}
    tag_request: 100  ← VLAN tag applied
```

## Resource Reconciliation

### Pod Reconciliation

**Trigger**: Pod created/updated with `k8s.v1.cni.cncf.io/networks` annotation referencing this NAD

**Actions**:
1. **IP Allocation** (if IPAM enabled):
   - Allocates IP from localnet subnet pool
   - For persistent IPs: the IPAMClaim is handled by cluster manager, which writes the allocated IPs to the pod annotation
2. **Logical Switch Port Creation**:
   ```
   Name: <namespace>_<pod-name>
   Addresses: <mac> <ip>
   Parent: <network>_localnet_switch
   ```
3. **Address Set Updates**: Adds pod IP to address sets (for NetworkPolicies)

**Differences from Layer2**:
- Same pod port creation logic
- No gateway routing required
- Pod IPs must be within localnet subnet (typically managed by external IPAM)

### MultiNetworkPolicy Reconciliation

**Trigger**: MultiNetworkPolicy created/updated targeting pods on this network

**Actions**:
1. Creates OVN Address Sets for pod selectors
2. Creates OVN Port Groups for policy targets
3. Creates OVN ACLs with:
   - Priority based on policy specificity
   - Matches using address sets (`ip4.src == $address_set`)
   - Actions: `allow-related` or `drop`

**Inherited from Layer2**: Full NetworkPolicy implementation

## Comparison with Other UDN Controllers

| Feature | Layer2 | Layer3 | Localnet |
|---------|--------|--------|----------|
| **Topology** | Single cluster-wide switch | Per-node switches + cluster router | Single switch + localnet port |
| **Routing** | None (L2 switching) | Inter-node via cluster router | Via physical network |
| **External Access** | Gateway routers + NAT | Gateway routers + NAT | Direct (no NAT) |
| **IP Allocation** | Cluster-wide pool | Per-node subnets | Typically external IPAM |
| **Gateway Routers** | Yes (for external traffic) | Yes (for external + inter-node) | No |
| **Join Switch** | No | Yes (primary UDNs only) | No |
| **Use Case** | Isolated tenant networks | Scalable multi-node routing | Provider networks, physical integration |
| **Pod Visibility** | Only within OVN overlay | Only within OVN overlay | Visible on physical network |
| **VLAN Support** | No | No | Yes |
| **Complexity** | Medium | High | Low |

## Retry Framework

### Watched Resources

```go
func (oc *LocalnetUserDefinedNetworkController) initRetryFramework() {
    oc.retryPods = oc.newRetryFramework(factory.PodType)

    // MultiNetworkPolicy support
    if util.IsMultiNetworkPoliciesSupportEnabled() {
        oc.retryNamespaces = oc.newRetryFramework(factory.NamespaceType)
        oc.retryMultiNetworkPolicies = oc.newRetryFramework(factory.MultiNetworkPolicyType)
    }
}
```

### Retry Strategy

- **Exponential backoff**: 30s → 1m → 2m → 4m → 8m (max)
- **Failed resources**: Re-queued until successful or resource deleted
- **Event handler**: `LocalnetUserDefinedNetworkControllerEventHandler`

## Troubleshooting

### Common Issues

#### 1. Pod Cannot Reach Physical Network

**Symptoms**:
- Pod can reach other pods on same localnet network
- Pod cannot reach physical network hosts

**Debug Steps**:
```bash
# Check localnet port exists
ovn-nbctl find Logical_Switch_Port type=localnet

# Expected output:
# name: "net1_localnet_port"
# type: "localnet"
# options: {network_name="provider-net"}

# Check bridge mapping on nodes
ovs-vsctl show | grep -A5 br-ex

# Check VLAN configuration (if applicable)
ovn-nbctl get Logical_Switch_Port net1_localnet_port tag_request
```

**Causes**:
- Missing or incorrect bridge mapping in OVS (`ovs-vsctl set Open_vSwitch . external-ids:ovn-bridge-mappings=...`)
- Incorrect physical network name in NAD spec
- VLAN mismatch between OVN and physical network

#### 2. VLAN Tag Not Applied

**Symptoms**:
- Traffic not reaching correct VLAN on physical network

**Debug Steps**:
```bash
# Check VLAN configuration
ovn-nbctl get Logical_Switch_Port <network>_localnet_port tag_request

# Should return VLAN ID, not empty

# Check NAD configuration
kubectl get network-attachment-definitions <nad-name> -o yaml | grep vlanID
```

**Causes**:
- `vlanID` not specified or set to 0 in NAD
- Bridge mapping doesn't support VLAN trunking

#### 3. IP Address Conflicts

**Symptoms**:
- Pods receive IP addresses already in use on physical network
- Connectivity intermittent or fails

**Debug Steps**:
```bash
# Check pod IP allocation
kubectl get pod <pod-name> -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/pod-networks}'

# Check excludeSubnets in NAD (should exclude DHCP range, gateway, etc.)
kubectl get network-attachment-definitions <nad-name> -o yaml | grep excludeSubnets
```

**Causes**:
- OVN-K8s IPAM overlaps with external DHCP server
- Missing `excludeSubnets` in NAD to reserve physical network IPs
- Should use external IPAM (e.g., Whereabouts) for localnet networks

#### 4. MultiNetworkPolicy Not Enforced

**Symptoms**:
- Pods can communicate despite deny policy

**Debug Steps**:
```bash
# Check if port groups exist
ovn-nbctl find Port_Group external_ids:controller-name=<network>-network-controller

# Check ACLs on localnet switch
ovn-nbctl acl-list <network>_localnet_switch

# Check if MultiNetworkPolicy feature is enabled
kubectl get cm ovn-config -n ovn-kubernetes -o yaml | grep enable-multi-network-policy
```

**Causes**:
- MultiNetworkPolicy support not enabled (`enable-multi-network-policy: false`)
- Policy selector doesn't match pods on this network
- Policy in wrong namespace

## Debugging Commands

```bash
# List all localnet switches
ovn-nbctl --columns=name,other_config find Logical_Switch other_config:localnet=true

# Show localnet port details
ovn-nbctl find Logical_Switch_Port type=localnet

# List pods on localnet network
ovn-nbctl find Logical_Switch_Port external_ids:nad=<namespace>/<nad-name>

# Show bridge mappings (node-local, run on node)
ovs-vsctl get Open_vSwitch . external-ids:ovn-bridge-mappings

# Check traffic on physical interface (node-local)
tcpdump -i <physical-interface> -n 'vlan 100'  # If VLAN 100

# View localnet switch ACLs (NetworkPolicies)
ovn-nbctl acl-list <network>_localnet_switch

# Check pod connectivity from within pod
kubectl exec <pod-name> -- ping <physical-network-host>
```

---

## Testing

### Unit Tests

**Test Files**:
- `go-controller/pkg/ovn/base_network_controller_user_defined_test.go` - Base UDN controller shared logic
- No dedicated localnet-specific unit test file (localnet inherits from `BaseLayer2UserDefinedNetworkController`)

**Test Scenarios Covered** (via base controller):
- Pod LSP lifecycle on localnet networks (`localnet DHCP IPAM pod lifecycle`, `localnet pod sync at startup`)

**Running Unit Tests**:
```bash
cd go-controller
go test ./pkg/ovn/ -ginkgo.focus="BaseUserDefinedNetworkController|localnet pod sync at startup"
```

### E2E Tests

**Test Files**:
- `test/e2e/network_segmentation_localnet.go` - Dedicated localnet E2E tests

**E2E Test Scenarios Covered**:

1. **ClusterUserDefinedNetwork with Localnet Topology**:
   - CUDN creation with `topology: localnet`
   - Pod communication across namespaces over the localnet
   - VLAN configuration (VLAN 200) on an underlay OVS bridge (`ovsbr-udn`) set up through the infrastructure provider
   - Pod IPs stay outside the configured exclude subnets

2. **ovnkube-node Restart**:
   - The LSP of a localnet pod is preserved after `ovnkube-node` restart, with no IPAM and with subnets

**Running E2E Tests**:
```bash
# Run all localnet E2E tests (from test/, against a KinD cluster created with contrib/kind.sh).
# "Network Segmentation" selects the suite by label; the text after it is the Ginkgo focus.
cd test
make control-plane WHAT="Network Segmentation Localnet"

# Run specific localnet scenarios
make control-plane WHAT="Network Segmentation ClusterUserDefinedNetwork.*localnet"

# Run IPAM-less LSP persistence test
make control-plane WHAT="Network Segmentation should preserve the LSP of a localnet pod after ovnkube-node restart with no IPAM"
```

---

## Key Source Files

| File | Lines | Description |
|------|-------|-------------|
| `localnet_user_defined_network_controller.go` | 187-370 | Main controller implementation |
| `base_network_controller_user_defined.go` | 1-1052 | Base UDN controller shared code |
| `controller_manager.go` | 90 | Controller instantiation |
| `localnet_user_defined_network_controller.go` | 30-184 | Event handler implementation |

## Related CRDs

- **NetworkAttachmentDefinition** (`k8s.cni.cncf.io/v1`): Defines localnet network configuration
  - See [API Reference](https://github.com/k8snetworkplumbingwg/multus-cni/blob/master/docs/how-to-use.md)
- **MultiNetworkPolicy** (`k8s.cni.cncf.io/v1beta1`): Network policies for secondary networks
  - See API Reference (multi-network-policy - TBD)
- **IPAMClaim** (`k8s.cni.cncf.io/v1alpha1`): Persistent IP allocations
  - See API Reference (ipam-claim - TBD)

## Performance Considerations

- **Overhead**: Minimal - simpler than Layer2/Layer3 (no gateway routers, no NAT)
- **Scalability**: Depends on physical network capacity, not limited by OVN
- **Node Failure**: No impact on connectivity (stateless, no per-node resources)
- **IPAM**: External IPAM recommended for production (avoids conflicts with physical network)

## Security Considerations

- **Pod Exposure**: Pod IPs visible on physical network (no NAT isolation)
- **VLAN Isolation**: VLAN tagging provides L2 segmentation
- **MultiNetworkPolicy**: Enforced at OVN level before traffic reaches physical network
- **External Firewall**: Physical network firewall should complement OVN policies
- **Trust Boundary**: Localnet networks should only be used for trusted workloads or with strong NetworkPolicies

## Use Cases

1. **Provider Networks**: Cloud provider networks where pods need physical network IPs
2. **Legacy Application Migration**: Applications requiring L2 adjacency to physical servers
3. **Performance-Critical Workloads**: Bypassing OVN overlay for low-latency requirements
4. **Hardware Appliance Integration**: Pods need direct communication with physical appliances
5. **NFV Workloads**: Network function virtualization requiring provider network access

## Future Enhancements

- **Multi-VLAN Support**: Multiple localnet networks per NAD with different VLANs
- **External IPAM Integration**: Native integration with IPAM providers (Infoblox, Bluecat)
- **Load Balancer Integration**: Localnet-aware service load balancing
- **Advanced Policies**: Hardware offload for NetworkPolicy enforcement

<!-- code-validated: d1130b92a 2026-12-02 -->
