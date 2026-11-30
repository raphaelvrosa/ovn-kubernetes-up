# User Defined Node Network Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Node-Level (ovnkube-node)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-multi-network`, `--enable-network-segmentation`

---

## Overview

The **User Defined Node Network Controller** manages node-level networking configuration for User Defined Networks (UDNs). It creates network-specific management ports, VRF (Virtual Routing and Forwarding) devices for network isolation, IP routing rules, and integrates with the default gateway for traffic forwarding.

### Purpose

- **UDN Management Ports**: Create network-specific management interfaces (`ovn-k8s-mpX`) for each UDN
- **VRF Management**: Configure VRF devices to isolate UDN routing tables from default network
- **IP Rules**: Configure IP routing rules for VRF-based routing table selection
- **Packet Marking**: Create nftables chains to mark UDN traffic for routing
- **Gateway Integration**: Coordinate with default gateway for OpenFlow rules and traffic forwarding
- **Network Advertisement**: Handle BGP advertisement configuration for UDNs
- **DPU Support**: Manage pod networking for DPU-enabled UDNs

### Key Characteristics

| Property | Value |
|----------|-------|
| **Controller Name** | `user-defined-node-network-controller` |
| **Package** | `go-controller/pkg/node` |
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node, 1 controller per UDN) |
| **Scope** | Node-local (per-UDN configuration) |
| **Metrics Port** | 9107 (shared with default node controller) |
| **Primary Networks Only** | Currently invoked only for primary UDNs (network segmentation) |

---

## Architecture

### High-Level Design

```mermaid
graph TB
    subgraph "User Defined Network (primary-udn)"
        UDN_CTRL[UDN Node Controller]
        UDN_GW[UDN Gateway]
        UDN_MGMT[UDN Management Port<br/>ovn-k8s-mp1]
    end

    subgraph "Node Infrastructure"
        VRF[VRF Device<br/>vrf-primary-udn]
        RT[Routing Table<br/>table 1001]
        RULES[IP Rules<br/>priority 2000]
        NFT[NFTables<br/>packet marking]
        BREX[br-ex<br/>default gateway]
    end

    subgraph "Default Network"
        DEF_GW[Default Gateway]
        OF_MGR[OpenFlow Manager]
    end

    UDN_CTRL -->|Create| UDN_MGMT
    UDN_CTRL -->|Manage| UDN_GW
    UDN_GW -->|Configure| VRF
    UDN_GW -->|Configure| RT
    UDN_GW -->|Configure| RULES
    UDN_GW -->|Configure| NFT
    UDN_GW -->|Leverage| DEF_GW
    UDN_GW -->|Add flows| OF_MGR
    UDN_MGMT -->|Attach to| VRF
    VRF -->|Use| RT
    RULES -->|Select| RT
    NFT -->|Mark packets| BREX

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef infra fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff
    classDef def fill:#AA66CC,stroke:#fff,stroke-width:2px,color:#fff

    class UDN_CTRL,UDN_GW controller
    class VRF,RT,RULES,NFT,BREX,UDN_MGMT infra
    class DEF_GW,OF_MGR def
```

### Component Interactions

```mermaid
sequenceDiagram
    participant NM as Network Manager
    participant CTRL as UDN Controller
    participant GW as UDN Gateway
    participant VRF_MGR as VRF Manager
    participant RULE_MGR as IP Rule Manager
    participant DEF_GW as Default Gateway
    participant LINUX as Linux Kernel

    Note over NM,LINUX: UDN Creation
    NM->>CTRL: NewUserDefinedNodeNetworkController(primary-udn)
    CTRL->>GW: NewUserDefinedNetworkGateway()
    GW->>GW: Allocate masquerade IPs (169.254.169.10-13)
    GW->>GW: Calculate marks (ctMark=3+netID, pktMark=4096+netID)

    Note over CTRL,LINUX: Controller Start
    CTRL->>CTRL: Start()
    CTRL->>GW: AddNetwork()

    GW->>GW: Create UDN Management Port Controller
    GW->>LINUX: Create ovn-k8s-mp1 interface

    GW->>VRF_MGR: AddVRF(vrf-primary-udn, ovn-k8s-mp1, table=1001)
    VRF_MGR->>LINUX: ip link add vrf-primary-udn type vrf table 1001
    VRF_MGR->>LINUX: ip link set ovn-k8s-mp1 master vrf-primary-udn

    GW->>GW: Compute VRF routes
    GW->>VRF_MGR: AddVRFRoutes([service route, default route, masq route])
    VRF_MGR->>LINUX: ip route add 10.96.0.0/12 via 169.254.169.4 table 1001
    VRF_MGR->>LINUX: ip route add default via <node-gw> table 1001
    VRF_MGR->>LINUX: ip route add 169.254.169.10/32 dev ovn-k8s-mp1 table 1001

    GW->>RULE_MGR: UpdateUDNVRFIPRules()
    RULE_MGR->>LINUX: ip rule add from <udn-subnet> table 1001 priority 2000
    RULE_MGR->>LINUX: ip rule add to <masq-ip> table 1001 priority 2000

    GW->>GW: addMarkChain()
    GW->>LINUX: nft add chain ovn-kubernetes udn-mark-0x1001
    GW->>LINUX: nft add rule ovn-kubernetes udn-mark-0x1001 meta mark set 0x1001

    GW->>DEF_GW: openflowManager.addNetwork()
    DEF_GW->>DEF_GW: Add UDN flows to br-ex

    GW->>GW: Wait for patch port creation (30s timeout)
    GW->>DEF_GW: Reconcile()
    DEF_GW->>LINUX: Install OpenFlow rules for UDN
```

---

## Reconciliation Logic

### Controller Initialization

```
1. CREATION
   ├─ NewUserDefinedNodeNetworkController(netInfo, ...)
   ├─ If network segmentation enabled AND primary network:
   │  └─ NewUserDefinedNetworkGateway(netInfo, node, ...)
   │     ├─ Allocate masquerade IPs
   │     │  ├─ IPv4: 169.254.169.(10+networkID*4) - 169.254.169.(13+networkID*4)
   │     │  └─ IPv6: fd69::(2+networkID*4) - fd69::(5+networkID*4)
   │     ├─ Calculate conntrack mark: 3 + networkID
   │     ├─ Calculate packet mark: 4096 + networkID
   │     └─ Get default gateway reference
   └─ Return controller instance

2. START
   ├─ If DPU mode: watchPodsDPU()
   └─ If network segmentation AND primary network:
      └─ gateway.AddNetwork()
         ├─ Create UDN Management Port Controller
         ├─ Create management port interface (ovn-k8s-mpX)
         ├─ Create VRF device (vrf-<network-name>)
         ├─ Attach management port to VRF
         ├─ Add VRF routes (service, default, masquerade)
         ├─ Add IP rules for VRF table selection
         ├─ Create nftables packet marking chain
         ├─ Add OpenFlow rules to default gateway
         ├─ Wait for patch port creation (30s timeout)
         └─ Reconcile gateway flows

3. RECONCILE (on network config changes)
   ├─ Check if advertisement status changed
   └─ If changed AND gateway exists:
      └─ gateway.Reconcile()
         ├─ Update advertisement status
         ├─ Update VRF IP rules
         ├─ Update isolation rules (if advertised)
         ├─ Update VRF IP routes
         └─ Reconcile default gateway flows
```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Created: NewUserDefinedNodeNetworkController()

    Created --> InitializingGateway: network segmentation enabled
    Created --> Ready: network segmentation disabled

    InitializingGateway --> GatewayInitialized: Masquerade IPs allocated
    GatewayInitialized --> Starting: Start()

    Starting --> CreatingMgmtPort: AddNetwork()
    CreatingMgmtPort --> CreatingVRF: ovn-k8s-mpX created
    CreatingVRF --> AttachingToVRF: VRF device created
    AttachingToVRF --> AddingRoutes: Management port attached
    AddingRoutes --> AddingIPRules: VRF routes configured
    AddingIPRules --> AddingMarkChain: IP rules created
    AddingMarkChain --> AddingOpenFlows: NFTables chain added
    AddingOpenFlows --> WaitingForPatchPort: Flows added to gateway
    WaitingForPatchPort --> ReconcilGateway: Patch port created
    WaitingForPatchPort --> Error: Timeout (30s)
    ReconcilGateway --> Running: Gateway reconciled

    Running --> Reconciling: Network config change
    Reconciling --> UpdatingRules: Advertisement changed
    UpdatingRules --> UpdatingRoutes: IP rules updated
    UpdatingRoutes --> ReconcilGateway2: IP routes updated
    ReconcilGateway2 --> Running: Gateway reconciled

    Running --> Cleanup: Stop() + Cleanup()
    Cleanup --> DeletingIPRules: DelNetwork()
    DeletingIPRules --> DeletingVRF: IP rules deleted
    DeletingVRF --> DeletingOpenFlows: VRF deleted
    DeletingOpenFlows --> DeletingMarkChain: Flows deleted
    DeletingMarkChain --> DeletingMgmtPort: NFTables chain deleted
    DeletingMgmtPort --> [*]: Management port deleted

    Error --> [*]: Failed to initialize
```

### Concurrency Model

**Initialization**:
- Sequential (controller creation → Start → AddNetwork)
- Waits for patch port creation (30-second timeout)

**Runtime**:
- Reconcile triggered by network configuration changes
- Single reconcile channel (buffered, size 1) prevents concurrent reconciliation
- VRF Manager and IP Rule Manager protected by locks (shared across all UDNs)

**Cleanup**:
- Sequential resource deletion
- Can be called multiple times on failure

---

## Detailed Components

### 1. UDN Management Port

**Purpose**: Create network-specific management interface for each UDN.

**Naming Convention**:
```
Management port name: ovn-k8s-mp<networkID>
Example: ovn-k8s-mp1 (for network ID 1)
```

**Creation**:
```go
func (udng *UserDefinedNetworkGateway) AddNetwork() error {
    // Get node subnets
    nodeSubnets, err := udng.getLocalSubnets()

    // Create management port controller
    udng.mgmtPortController, err = managementport.NewUDNManagementPortController(
        udng.nodeLister,
        udng.node.Name,
        nodeSubnets,      // e.g., [10.244.1.0/24]
        udng.NetInfo,
    )

    // Create management port interface
    err = udng.mgmtPortController.Create()

    return nil
}
```

**Interface Configuration**:
```bash
# Management port created for UDN "primary-udn" (network ID 1)
ip link show ovn-k8s-mp1
# ovn-k8s-mp1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
#     link/ether 02:00:00:00:00:01

# IP assigned from node subnet
ip addr show ovn-k8s-mp1
# inet 10.244.1.2/24 scope global ovn-k8s-mp1
```

**Purpose**:
- Gateway to OVN overlay network for UDN pods
- Source IP for UDN overlay traffic
- Attached to VRF for network isolation

---

### 2. VRF (Virtual Routing and Forwarding)

**Purpose**: Isolate UDN routing tables from default network.

**VRF Creation**:
```go
func (udng *UserDefinedNetworkGateway) AddNetwork() error {
    mplink, err := util.LinkByName(mgmtPortName)  // ovn-k8s-mp1

    // Calculate routing table ID
    vrfTableId := util.CalculateRouteTableID(mplink.Attrs().Index)
    // Formula: (linkIndex % 1000) + 1000
    // Example: linkIndex=123 → vrfTableId=1123

    vrfDeviceName := util.GetNetworkVRFName(udng.NetInfo)  // vrf-primary-udn

    // Create VRF device
    err = udng.vrfManager.AddVRF(
        vrfDeviceName,           // vrf-primary-udn
        mplink.Attrs().Name,     // ovn-k8s-mp1
        uint32(vrfTableId),      // 1123
        nil,
    )

    return nil
}
```

**VRF Configuration** (Linux kernel):
```bash
# Create VRF device
ip link add vrf-primary-udn type vrf table 1123

# Attach management port to VRF
ip link set ovn-k8s-mp1 master vrf-primary-udn

# Bring up VRF
ip link set vrf-primary-udn up
```

**Routing Table**:
```bash
# VRF routing table (table 1123)
ip route show table 1123

# Service CIDR route
10.96.0.0/12 via 169.254.169.4 dev breth0 mtu 1400

# Default route (to node gateway)
default via 172.18.0.1 dev breth0 mtu 1400

# Masquerade IP route (reply traffic)
169.254.169.10/32 dev ovn-k8s-mp1 mtu 1400
```

**Why VRF?**:
- Network isolation: UDN pods have separate routing from default network
- Policy enforcement: Different routing policies per network
- Overlapping subnets: Multiple UDNs can use overlapping IP ranges

---

### 3. Masquerade IPs

**Purpose**: Provide unique source IPs for UDN traffic SNAT.

**Allocation**:
```go
func NewUserDefinedNetworkGateway(...) (*UserDefinedNetworkGateway, error) {
    networkID := netInfo.GetNetworkID()

    // Allocate IPv4 masquerade IPs
    if config.IPv4Mode {
        v4MasqIPs, err = udn.AllocateV4MasqueradeIPs(networkID)
        // Returns 4 IPs:
        // - ManagementPort.IP: 169.254.169.(10+networkID*4)
        // - HostMasqueradeIP: 169.254.169.(11+networkID*4)
        // - OVNMasqueradeIP: 169.254.169.(12+networkID*4)
        // - DummyNextHopMasqueradeIP: 169.254.169.(13+networkID*4)
    }

    // Allocate IPv6 masquerade IPs
    if config.IPv6Mode {
        v6MasqIPs, err = udn.AllocateV6MasqueradeIPs(networkID)
        // Returns 4 IPs:
        // - ManagementPort.IP: fd69::(2+networkID*4)
        // - HostMasqueradeIP: fd69::(3+networkID*4)
        // - OVNMasqueradeIP: fd69::(4+networkID*4)
        // - DummyNextHopMasqueradeIP: fd69::(5+networkID*4)
    }
}
```

**Example Allocation** (network ID 1):
```
IPv4:
├─ ManagementPort.IP: 169.254.169.10
├─ HostMasqueradeIP: 169.254.169.11 (SNAT source for host → UDN pod traffic)
├─ OVNMasqueradeIP: 169.254.169.12 (SNAT source for UDN pod → service traffic)
└─ DummyNextHopMasqueradeIP: 169.254.169.13 (fake gateway for service routes)

IPv6:
├─ ManagementPort.IP: fd69::2
├─ HostMasqueradeIP: fd69::3
├─ OVNMasqueradeIP: fd69::4
└─ DummyNextHopMasqueradeIP: fd69::5
```

**Usage**:
- HostMasqueradeIP: SNAT for traffic from host to UDN pods
- OVNMasqueradeIP: SNAT for traffic from UDN pods to services (via OVN)
- DummyNextHopMasqueradeIP: Fake next hop for service routes (actual routing by OpenFlow)

---

### 4. IP Rules (Routing Policy)

**Purpose**: Direct UDN traffic to correct VRF routing table.

**Rule Creation**:
```go
func (udng *UserDefinedNetworkGateway) updateUDNVRFIPRules() error {
    // Rule 1: Traffic FROM UDN subnet → VRF table
    for _, subnet := range nodeSubnets {
        rule := &netlink.Rule{
            Src:      subnet,           // 10.244.1.0/24
            Table:    udng.vrfTableId,  // 1123
            Priority: UDNMasqueradeIPRulePriority,  // 2000
        }
        udng.ruleManager.Insert(rule, metadata)
    }

    // Rule 2: Traffic TO masquerade IP → VRF table
    if masqIPv4 != nil {
        rule := &netlink.Rule{
            Dst:      masqIPv4,         // 169.254.169.10/32
            Table:    udng.vrfTableId,  // 1123
            Priority: UDNMasqueradeIPRulePriority,  // 2000
        }
        udng.ruleManager.Insert(rule, metadata)
    }
}
```

**Configured Rules**:
```bash
# IP rule list
ip rule list

# Priority 2000: From UDN subnet → VRF table
2000:	from 10.244.1.0/24 lookup 1123

# Priority 2000: To masquerade IP → VRF table
2000:	from all to 169.254.169.10 lookup 1123
```

**Why IP Rules?**:
- Policy routing: Select routing table based on source/destination
- VRF routing: Ensure UDN traffic uses VRF routing table
- Isolation: Keep UDN traffic separate from default network

---

### 5. Packet Marking (NFTables)

**Purpose**: Mark UDN packets for routing/SNAT decisions.

**Mark Values**:
```go
const (
    ctMarkUDNBase = 3        // Conntrack mark base
    pktMarkBase = 4096       // Packet mark base
)

// Per-network marks
masqCTMark := ctMarkUDNBase + networkID   // 3 + 1 = 4 (for network ID 1)
pktMark := pktMarkBase + networkID         // 4096 + 1 = 4097
```

**NFTables Chain Creation**:
```go
func (udng *UserDefinedNetworkGateway) addMarkChain() error {
    chain := &knftables.Chain{
        Name: GetUDNMarkChain(fmt.Sprintf("0x%x", udng.pktMark)),  // udn-mark-0x1001
        Comment: fmt.Sprintf("%s: UDN packet marking", udng.GetNetworkName()),
    }

    // Add rule to mark packets
    tx.Add(&knftables.Rule{
        Chain: chain.Name,
        Rule: knftables.Concat("meta mark set", fmt.Sprintf("0x%x", udng.pktMark)),
    })
}
```

**NFTables Configuration**:
```bash
# NFTables chain for UDN packet marking
nft list chain ip ovn-kubernetes udn-mark-0x1001

# Rule: Mark packets with UDN-specific mark
meta mark set 0x1001
```

**Mark Usage**:
- Packet mark (0x1001): Used in OpenFlow rules to route traffic to correct network
- Conntrack mark (4): Used in SNAT rules to identify UDN traffic

---

### 6. OpenFlow Integration

**Purpose**: Add UDN flows to default gateway bridges (br-int, br-ex).

**Flow Addition**:
```go
func (udng *UserDefinedNetworkGateway) AddNetwork() error {
    // Add network to OpenFlow manager
    err = udng.openflowManager.addNetwork(
        udng.NetInfo,
        nodeSubnets,     // [10.244.1.0/24]
        mgmtIPs,         // [10.244.1.2/24]
        udng.masqCTMark, // 4
        udng.pktMark,    // 4097
        udng.v6MasqIPs,
        udng.v4MasqIPs,
    )

    // Wait for patch port creation (by OVN)
    waiter := newStartupWaiterWithTimeout(30 * time.Second)
    waiter.AddWait(readyFunc, postFunc)
    err = waiter.Wait()

    return nil
}
```

**OpenFlow Rules** (br-ex):

```
# Example flows for UDN "primary-udn" (network ID 1, packet mark 0x1001)

# Table 0: Classify UDN traffic by packet mark
table=0,priority=100,pkt_mark=0x1001,actions=load:0x1->NXM_NX_REG0[],resubmit(,1)

# Table 1: Forward to UDN patch port
table=1,priority=100,reg0=0x1,actions=output:<patch-port-to-udn-1>

# Table 5: SNAT for UDN traffic (egress)
table=5,priority=100,ct_state=+trk,ct_mark=0x4,ip,nw_src=10.244.1.0/24,actions=ct(commit,table=6,nat(src=169.254.169.11))
```

**Patch Port**:
- Created by OVN zone controller
- Connects br-int to br-ex for UDN traffic
- Named: `patch-br-int-to-udn-<network-name>`

---

### 7. Network Advertisement (BGP)

**Purpose**: Handle BGP advertisement configuration for UDNs.

**Advertisement Status Update**:
```go
func (udng *UserDefinedNetworkGateway) updateAdvertisementStatus() {
    // Check if network is advertised via BGP
    udng.isNetworkAdvertised = util.IsPodNetworkAdvertised(udng.NetInfo)

    // Check if advertised to default VRF
    udng.isNetworkAdvertisedToDefaultVRF = util.IsPodNetworkAdvertisedAtNode(udng.NetInfo, udng.node.Name)
}
```

**Isolation Rules for Advertised Networks**:

When a UDN is advertised via BGP, additional isolation rules are needed:

```go
func (udng *UserDefinedNetworkGateway) updateAdvertisedUDNIsolationRules() error {
    if !udng.isNetworkAdvertised {
        return nil  // Not advertised, no isolation needed
    }

    // Create NFTables rules to prevent UDN pods from accessing:
    // 1. Default network pods (except via services)
    // 2. Node interfaces (except management port)
    // 3. Other UDN pods (except via services)

    // Add isolation rules to prevent direct pod-to-pod across networks
}
```

**Why Advertisement Matters?**:
- Advertised UDNs can be reached from external networks
- Need stricter isolation to prevent bypassing network policies
- Must prevent direct access to other networks' pods

---

## Configuration

### Feature Flags

**Required**:
```yaml
# Enable multi-network support
--enable-multi-network=true

# Enable network segmentation (for primary UDNs)
--enable-network-segmentation=true
```

### Network Types

**Primary UDN** (network segmentation):
```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: primary-udn
  namespace: default
spec:
  topology: Layer3
  role: Primary  # Triggers node controller
  layer3:
    subnets:
      - cidr: 10.100.0.0/16
```

**Secondary UDN** (multi-network):
```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: secondary-udn
  namespace: default
spec:
  topology: Layer2
  role: Secondary  # No node controller (zone controller only)
  layer2:
    subnets:
      - cidr: 10.200.0.0/16
```

### DPU Mode

**DPU-Enabled UDN**:
```yaml
args:
  - --ovnkube-node-mode=dpu
  - --enable-multi-network=true
```

In DPU mode, the controller only watches pods for OVS port creation. No VRF, IP rules, or nftables configuration.

---

## Testing

### Unit Tests

**Test File**: `go-controller/pkg/node/user_defined_node_network_controller_test.go`

**Test Scenarios**:
1. Controller creation
2. Gateway initialization
3. Start/Stop lifecycle
4. Cleanup operations

**Running Tests**:
```bash
make test GINKGO_FOCUS="User Defined Node Network Controller"
```

### Manual Testing

**Verify Management Port**:
```bash
# Check management port exists
ip link show ovn-k8s-mp1

# Check IP assigned
ip addr show ovn-k8s-mp1
# Expected: 10.244.1.2/24 (from node subnet)
```

**Verify VRF**:
```bash
# Check VRF device
ip link show vrf-primary-udn
# master vrf-primary-udn

# Check management port attached to VRF
ip link show ovn-k8s-mp1 | grep master
# master vrf-primary-udn

# Check VRF routing table
ip route show table 1123
# 10.96.0.0/12 via 169.254.169.13 dev breth0
# default via 172.18.0.1 dev breth0
# 169.254.169.10/32 dev ovn-k8s-mp1
```

**Verify IP Rules**:
```bash
# Check IP routing rules
ip rule list | grep 2000
# 2000:	from 10.244.1.0/24 lookup 1123
# 2000:	from all to 169.254.169.10 lookup 1123
```

**Verify NFTables**:
```bash
# Check packet marking chain
nft list chain ip ovn-kubernetes udn-mark-0x1001
# meta mark set 0x1001
```

**Verify OpenFlow**:
```bash
# Check UDN flows on br-ex
ovs-ofctl dump-flows br-ex | grep 0x1001
# Should show flows for packet mark 0x1001
```

---

## Metrics & Observability

### Prometheus Metrics

**Shared with Default Controller** (port 9107):
```
# VRF management
vrf_devices_total 3
vrf_routes_total{vrf="vrf-primary-udn"} 5

# IP rule management
ip_rules_total{priority="2000"} 4

# NFTables management
nftables_chains_total{table="ovn-kubernetes"} 15
```

### Logs

**Controller Creation**:
```
I0417 10:00:00.000001       1 user_defined_node_network_controller.go:74] Starting UDN node network controller for network primary-udn
```

**Management Port Creation**:
```
I0417 10:00:01.000000       1 gateway_udn.go:233] Create management port for network primary-udn
```

**VRF Creation**:
```
I0417 10:00:01.100000       1 vrfmanager.go:123] Adding VRF device vrf-primary-udn with table 1123
```

**IP Rules**:
```
I0417 10:00:01.200000       1 iprulemanager.go:89] Adding IP rule: from 10.244.1.0/24 lookup 1123 priority 2000
```

**OpenFlow Integration**:
```
I0417 10:00:01.500000       1 gateway_udn.go:287] Adding network primary-udn to OpenFlow manager
I0417 10:00:01.600000       1 gateway_udn.go:295] Waiting for patch port creation for network primary-udn
I0417 10:00:02.000000       1 gateway_udn.go:297] Patch port created for network primary-udn
```

**Cleanup**:
```
I0417 10:10:00.000000       1 user_defined_node_network_controller.go:99] Stopping UDN node network controller for network primary-udn
I0417 10:10:00.100000       1 gateway_udn.go:340] Deleting network primary-udn
```

---

## Troubleshooting

### Scenario 1: Management Port Not Created

**Symptoms**:
- UDN pods cannot reach services
- `ovn-k8s-mpX` interface missing
- Controller logs show creation failures

**Diagnosis**:
```bash
# Check if management port exists
ip link show ovn-k8s-mp1  # Should exist

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "management port"

# Check node subnet annotation
kubectl get node worker-1 -o yaml | grep k8s.ovn.org/node-subnets
```

**Common Causes**:
1. Node subnet not allocated by cluster manager
2. OVS not running
3. Insufficient permissions

**Resolution**:
```bash
# 1. Verify cluster manager allocated subnet
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep "allocated subnet.*primary-udn"

# 2. Check OVS running
systemctl status ovs-vswitchd

# 3. Restart ovnkube-node
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 2: VRF Not Created

**Symptoms**:
- UDN routing not working
- `vrf-<network-name>` device missing
- IP rules not selecting correct table

**Diagnosis**:
```bash
# Check VRF device
ip link show vrf-primary-udn  # Should exist

# Check VRF manager logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep VRF

# Check routing table
ip route show table 1123  # Should have routes
```

**Common Causes**:
1. VRF kernel module not loaded
2. Management port creation failed
3. VRF manager error

**Resolution**:
```bash
# 1. Load VRF kernel module
modprobe vrf

# 2. Check management port exists
ip link show ovn-k8s-mp1

# 3. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 3: IP Rules Not Working

**Symptoms**:
- UDN traffic not using VRF routing table
- Traffic going to default routing table
- Routing failures

**Diagnosis**:
```bash
# Check IP rules
ip rule list | grep 2000

# Check if rules reference correct table
ip rule list | grep 1123

# Test routing
ip route get 10.96.0.1 from 10.244.1.10  # Should use table 1123
```

**Common Causes**:
1. IP rules not created
2. Wrong priority (conflicts with other rules)
3. VRF not created

**Resolution**:
```bash
# 1. Manually add IP rule (temporary fix)
ip rule add from 10.244.1.0/24 table 1123 priority 2000

# 2. Check for conflicting rules
ip rule list | grep -E "priority (1999|2000|2001)"

# 3. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 4: OpenFlow Integration Failed

**Symptoms**:
- Timeout waiting for patch port
- No UDN flows in br-ex
- Logs show "Failed to set network's openflow ports"

**Diagnosis**:
```bash
# Check for timeout logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "timeout"

# Check patch port exists
ovs-vsctl show | grep patch.*primary-udn

# Check OpenFlow rules
ovs-ofctl dump-flows br-ex | grep 0x1001
```

**Common Causes**:
1. Zone controller didn't create patch port
2. Patch port created with wrong name
3. OpenFlow manager not initialized

**Resolution**:
```bash
# 1. Check zone controller created patch port
ovn-nbctl show | grep patch.*primary-udn

# 2. Wait and retry (patch port may be delayed)
# Controller will timeout after 30s and fail

# 3. Manually trigger reconcile
kubectl annotate udn primary-udn kubectl.kubernetes.io/restartedAt="$(date +%Y-%m-%dT%H:%M:%S)"

# 4. Restart ovnkube-node
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 5: Network Cleanup Incomplete

**Symptoms**:
- VRF still exists after UDN deletion
- IP rules remain after network removed
- NFTables chains not deleted

**Diagnosis**:
```bash
# Check VRF still exists
ip link show vrf-primary-udn  # Should NOT exist

# Check IP rules
ip rule list | grep primary-udn  # Should be empty

# Check NFTables chains
nft list chains | grep udn-mark  # Should not show deleted network
```

**Common Causes**:
1. Cleanup method not called
2. Partial failure during cleanup
3. Resources locked by other processes

**Resolution**:
```bash
# 1. Manually delete VRF
ip link delete vrf-primary-udn

# 2. Manually delete IP rules
ip rule del from 10.244.1.0/24 table 1123
ip rule del to 169.254.169.10 table 1123

# 3. Manually delete NFTables chain
nft delete chain ip ovn-kubernetes udn-mark-0x1001

# 4. Check controller logs for cleanup errors
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "Cleanup"
```

---

## Performance Characteristics

### Resource Requirements

**CPU**:
- **Per UDN**: 10-20m (management port + VRF setup)
- **Steady state**: 5-10m (reconciliation loops)
- **Recommendation**: 50m per UDN

**Memory**:
- **Per UDN**: 10-20 MB
- **Recommendation**: 50Mi per UDN

### Scalability

**UDN Scale**:
- **Maximum UDNs/Node**: ~50 (limited by routing table count, VRF devices)
- **Typical Deployment**: 1-5 primary UDNs per cluster
- **Recommendation**: < 10 UDNs per node

**Performance Metrics**:
| Operation | Latency | Notes |
|-----------|---------|-------|
| Management Port Creation | 100-200ms | OVS port creation |
| VRF Creation | 50-100ms | Kernel VRF device |
| IP Rules Creation | 10-20ms | Per rule |
| NFTables Chain Creation | 20-50ms | Chain + rules |
| OpenFlow Integration | 500ms-1s | Waiting for patch port |

---

## Code-Level Details

### Data Structures

**UserDefinedNodeNetworkController**:
```go
type UserDefinedNodeNetworkController struct {
    BaseNodeNetworkController

    // Pod events factory handler (DPU mode only)
    podHandler *factory.Handler

    // UDN gateway (primary networks only)
    gateway *UserDefinedNetworkGateway

    // Management port device manager
    mpdm *managementport.MgmtPortDeviceManager
}
```

**UserDefinedNetworkGateway**:
```go
type UserDefinedNetworkGateway struct {
    util.NetInfo

    node          *corev1.Node
    nodeLister    listers.NodeLister
    kubeInterface kube.Interface

    // VRF manager (shared, locked)
    vrfManager *vrfmanager.Controller

    // Conntrack mark for this network (base + networkID)
    masqCTMark uint

    // Packet mark for this network (base + networkID)
    pktMark uint

    // Masquerade IPs
    v4MasqIPs *udn.MasqueradeIPs
    v6MasqIPs *udn.MasqueradeIPs

    // Default gateway (for OpenFlow integration)
    *gateway

    // IP rules manager (shared, locked)
    ruleManager iprulemanager.Interface

    // Management port controller
    mgmtPortController *managementport.UDNManagementPortController

    // Reconcile channel (buffered, size 1)
    reconcile chan struct{}

    // VRF routing table ID
    vrfTableId int

    // Gateway interface index
    gwInterfaceIndex int

    // Advertisement status (cached)
    isNetworkAdvertisedToDefaultVRF bool
    isNetworkAdvertised             bool
}
```

### Key Methods

**Start**:
```go
func (nc *UserDefinedNodeNetworkController) Start(_ context.Context) error {
    klog.Infof("Starting UDN node network controller for network %s", nc.GetNetworkName())

    // DPU mode: watch pods
    if config.OvnKubeNode.Mode == types.NodeModeDPU {
        handler, err := nc.watchPodsDPU()
        nc.podHandler = handler
    }

    // Primary network: add gateway
    if util.IsNetworkSegmentationSupportEnabled() && nc.IsPrimaryNetwork() {
        if err := nc.gateway.AddNetwork(); err != nil {
            return fmt.Errorf("failed to add network to node gateway: %w", err)
        }
    }

    return nil
}
```

**AddNetwork**:
```go
func (udng *UserDefinedNetworkGateway) AddNetwork() error {
    // 1. Create management port
    udng.mgmtPortController, err = managementport.NewUDNManagementPortController(...)
    err = udng.mgmtPortController.Create()

    // 2. Create VRF
    err = udng.vrfManager.AddVRF(vrfDeviceName, mplink.Attrs().Name, vrfTableId, nil)

    // 3. Add management port IPs
    err = udng.addUDNManagementPortIPs(mplink)

    // 4. Add VRF routes
    routes, err := udng.computeRoutesForUDN(mplink)
    err = udng.vrfManager.AddVRFRoutes(vrfDeviceName, routes)

    // 5. Add IP rules
    err = udng.updateUDNVRFIPRules()

    // 6. Add isolation rules (if advertised)
    err = udng.updateAdvertisedUDNIsolationRules()

    // 7. Add OpenFlow rules
    err = udng.openflowManager.addNetwork(...)

    // 8. Wait for patch port
    waiter := newStartupWaiterWithTimeout(30 * time.Second)
    err = waiter.Wait()

    // 9. Add packet marking chain
    err = udng.addMarkChain()

    // 10. Start reconciliation loop
    udng.run()

    return nil
}
```

---

## References

### Related Controllers

**Tier 1: Cluster-Level**:
- **User Defined Network Cluster Controller**: Allocates node subnets for UDNs

**Tier 2: Zone-Level**:
- **Default Network Controller (UDN)**: Creates UDN logical switches and management LSPs

**Tier 3: Node-Level**:
- **Default Node Network Controller**: Provides gateway infrastructure for UDN integration

### Architecture Documentation

- **C3: Node Infrastructure**: [diagram](../../architecture/c4/components/node.md)

<!-- Future Feature Documentation (Phase 4):
- User Defined Networks: features/multi-network.md
-->

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial User Defined Node Network Controller documentation |

---

**Navigation**:
- **Previous**: [Default Node Network Controller](default-node-network-controller.md)
- **Next**: [EgressIP Node Controller](egressip-node-controller.md)
- **Up**: [Node-Level Controllers](../index.md#node-level-controllers-ovnkube-node)
