# E2E Test Catalog

> **Generated**: 2026-12-01

> **Auto-generated**: Do not edit manually - regenerate with `python3 docs/scripts/generate-e2e-catalog.py`


---

## Overview

This catalog documents all E2E tests in OVN-Kubernetes.


**Statistics**:

- **Test Suites**: 70
- **Test Cases**: 265
- **Table Entries**: 238
- **Features Covered**: 28
- **Test Files**: 45


---

## Tests by Feature

### AdminNetworkPolicy

**Test Suites**: 1


#### ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy

- **File**: `test/e2e/acl_logging.go`
- **Features**: AdminNetworkPolicy, BaselineNetworkPolicy
- **Test Cases**: 1

**Tests**:
- the ANP ACL logs have the expected log level

### BaselineNetworkPolicy

**Test Suites**: 1


#### ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy

- **File**: `test/e2e/acl_logging.go`
- **Features**: AdminNetworkPolicy, BaselineNetworkPolicy
- **Test Cases**: 1

**Tests**:
- the ANP ACL logs have the expected log level

### DHCPIPAM

**Test Suites**: 1


#### Localnet DHCP IPAM

- **File**: `test/e2e/dhcp_ipam.go`
- **Features**: DHCPIPAM
- **Test Cases**: 4

**Tests**:
- assigns DHCP addresses to VMs and reports them in the pod annotation
- enforces MultiNetworkPolicy with pod selector peers on DHCP-assigned addresses
- applies NetworkQoS DSCP marking to VM traffic on the DHCP localnet
- assigns a regular pod its address via the delegated dhcp IPAM plugin

### DPU

**Test Suites**: 1


#### DPU host node deletion

- **File**: `test/e2e/dpu_host_node_deletion.go`
- **Features**: DPU
- **Test Cases**: 1

**Tests**:
- restarts the DPU-side ovnkube-node and re-initializes the node once it is registered again

### DisablePacketMTUCheck

**Test Suites**: 1


#### Check whether gateway-mtu-support annotation on node is set based on disable-pkt-mtu-check value

- **File**: `test/e2e/gateway_mtu.go`
- **Features**: DisablePacketMTUCheck
- **Test Cases**: 1

**Tests**:
- Verify whether gateway-mtu-support annotation is not set on nodes when DisablePacketMTUCheck is either not set or set to false

### EgressFirewall

**Test Suites**: 2


#### ACL Logging for EgressFirewall

- **File**: `test/e2e/acl_logging.go`
- **Features**: EgressFirewall
- **Test Cases**: 18

**Tests**:
- the logs should have the expected log level
- the logs should have the expected log level
- the logs should have the expected log level
- the logs should have the expected log level
- the logs should have the expected log level
- there should be no trace in the ACL logs
- there should be no trace in the ACL logs
- there should be no trace in the ACL logs
- there should be no trace in the ACL logs
- there should be no trace in the ACL logs
- ... and 8 more tests

#### Status manager validation

- **File**: `test/e2e/status_manager.go`
- **Features**: EgressFirewall
- **Test Cases**: 1

**Tests**:
- Should validate the egress firewall status when adding a new node zone

### EgressIP

**Test Suites**: 1


#### e2e egress IP validation

- **File**: `test/e2e/egressip.go`
- **Features**: EgressIP
- **Test Cases**: 23

**Tests**:
- [OVN network] Should validate the egress IP SNAT functionality against host-networked pods
  - **Table Entries**: 13
- Should validate the egress IP SNAT functionality for stateful-sets
- Should validate egress IP logic when one pod is managed by more than one egressIP object
- Should re-assign egress IPs when node readiness / reachability goes down/up
- Should validate the egress IP functionality against remote hosts with egress firewall applied
- of replies to egress IP packets that require fragmentation [LGW][IPv4]
- [secondary-host-eip] Using different methods to disable a node or pod availability for egress
- [secondary-host-eip] Multiple EgressIP objects and their Egress IP hosted on the same interface
- [secondary-host-eip] uses VRF routing table if EIP assigned interface is VRF slave
- [secondary-host-eip] should send address advertisements for EgressIP
- ... and 13 more tests

### EgressQos

**Test Suites**: 1


#### e2e EgressQoS validation

- **File**: `test/e2e/egressqos.go`
- **Features**: EgressQos
- **Test Cases**: 1

**Tests**:
- Should deny resources with bad values
  - **Table Entries**: 6

### EgressService

**Test Suites**: 1


#### EgressService

- **File**: `test/e2e/egress_services.go`
- **Features**: EgressService
- **Test Cases**: 0


### ExternalGateway

**Test Suites**: 1


#### External Gateway

- **File**: `test/e2e/external_gateways.go`
- **Features**: ExternalGateway
- **Test Cases**: 1

**Tests**:
- Should update the status of a successful and failed CRs
  - **Table Entries**: 44

### MACSecurity

**Test Suites**: 1


#### Network Segmentation: MAC security

- **File**: `test/e2e/network_segmentation_mac_security.go`
- **Features**: NetworkSegmentation, MACSecurity
- **Test Cases**: 0


### Metrics

**Test Suites**: 1


#### e2e OVN/OVS metrics

- **File**: `test/e2e/metrics.go`
- **Features**: Metrics
- **Test Cases**: 4

**Tests**:
- delivers OVN controller and northd metrics, including the loop-collected ones
- delivers OVS metrics from the standalone exporter
- keeps the endpoint responsive to repeated scrapes
- sets the leader metric when the cluster manager is the leader

### MultiHoming

**Test Suites**: 2


#### Multi Homing

- **File**: `test/e2e/multihoming.go`
- **Features**: MultiHoming
- **Test Cases**: 10

**Tests**:
- eventually configures pods that were added to an already existing network before the nad
  - **Table Entries**: 49
- correctly sets the MTU on the pod
- can communicate over a localnet secondary network from pod to the underlay service
- sets the new MTU on the pod after NetworkAttachmentDefinition reconcile
- allocates the pod's secondary interface IP in the new range after NetworkAttachmentDefinition reconcile
- can no longer communicate over a localnet secondary network from pod to the underlay service
- can now communicate over a localnet secondary network from pod to the underlay service
- can not communicate over a localnet secondary network from pod to the underlay service
- the same bridge mapping can be shared by a separate VLAN by using the physical network name attribute
- features two different IPs from the same subnet

#### Multi Homing persistent IPAM claims

- **File**: `test/e2e/ipam_claim.go`
- **Features**: MultiHoming, PersistentIPs
- **Test Cases**: 0


### Multicast

**Test Suites**: 1


#### Multicast

- **File**: `test/e2e/multicast.go`
- **Features**: Multicast
- **Test Cases**: 2

**Tests**:
- should be able to send multicast UDP traffic between nodes
- should be able to receive multicast IGMP query

### NetworkConnect

**Test Suites**: 3


#### ClusterNetworkConnect ClusterManagerController

- **File**: `test/e2e/cluster_network_connect.go`
- **Features**: NetworkConnect
- **Test Cases**: 18

**Tests**:
- has only tunnel ID annotation
  - **Table Entries**: 20
- full matrix (2x each type) - has all 8 networks in subnet annotation
- full matrix created after CNC - annotations are updated with all 8 networks
- adding mixed networks (P-UDN + P-CUDN) to existing CNC - all networks appear
- deleting mixed networks (P-UDN + P-CUDN) - annotations update correctly
- widening then narrowing CUDN selector - count increases then decreases
- widening then narrowing PUDN namespace selector - count increases then decreases
- adding and removing PUDN selector from CNC - count increases then decreases
- adding and removing CUDN selector from CNC - count increases then decreases
- CUDN label mutation - adding then removing label changes CNC count
- ... and 8 more tests

#### ClusterNetworkConnect OVN-Kubernetes Controller

- **File**: `test/e2e/cluster_network_connect.go`
- **Features**: NetworkConnect
- **Test Cases**: 8

**Tests**:
- should manage cross-network connectivity through CNC lifecycle
- should connect cross-node UDN pods and retain terminating node state
- should maintain non-transitive connectivity when a network is selected by multiple CNCs
- should maintain non-transitive service connectivity when a network is selected by multiple CNCs
- should maintain service connectivity when both CNCs select the exact same networks
- should manage cross-network service connectivity through CNC lifecycle
- pod and service connectivity through CNC connectivity types toggling
- should maintain cross-network service connectivity after service protocol update

#### ClusterNetworkConnect ValidatingAdmissionPolicy

- **File**: `test/e2e/cluster_network_connect.go`
- **Features**: NetworkConnect
- **Test Cases**: 5

**Tests**:
- should reject CREATE with managed annotations pre-set
- should allow CREATE with unmanaged annotations
- should reject regular admin adding network-connect-subnet annotation
- should reject modifying or removing connect-router-tunnel-key once set
- should reject regular user modifying or removing network-connect-subnet annotation

### NetworkPolicy

**Test Suites**: 2


#### ACL Logging for NetworkPolicy

- **File**: `test/e2e/acl_logging.go`
- **Features**: NetworkPolicy
- **Test Cases**: 4

**Tests**:
- the logs have the expected log level
- the ACL logs are updated accordingly
- ACL logging is disabled
- ACL logging is disabled

#### Network Policy: ICMP bypass

- **File**: `test/e2e/network_policy_icmp.go`
- **Features**: NetworkPolicy
- **Test Cases**: 1

**Tests**:
- allows ICMP between pods with default deny policy on the default network

### NetworkQos

**Test Suites**: 1


#### e2e NetworkQoS validation

- **File**: `test/e2e/networkqos.go`
- **Features**: NetworkQos
- **Test Cases**: 0


### NetworkSegmentation

**Test Suites**: 18


#### Network Segmentation

- **File**: `test/e2e/network_segmentation.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 30

**Tests**:
- doesn't cause network name conflict
  - **Table Entries**: 40
- can perform east/west traffic between nodes on different CIDR
- can perform host to pod traffic via UDN VRF between nodes on different CIDR
- can perform host to pod traffic via UDN VRF between nodes on same CIDR
- can perform host to pod traffic via UDN VRF on same node
- add subnet not affecting existing node subnet assignment
- add bad subnet should not cause change on existing NAD
- should be able to create pod and it will attach to the cluster default network
- should not be able to update the namespace and add the UDN label
- should not be able to update the namespace and remove the UDN label
- ... and 20 more tests

#### Network Segmentation EndpointSlices mirroring

- **File**: `test/e2e/network_segmentation_endpointslices_mirror.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation Uplink DPU VF lifecycle

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 2

**Tests**:
- returns simulated VF netdevices to the host when the pod is deleted
- recovers the management port device after an ovnkube-node restart

#### Network Segmentation Uplink default-VRF egress

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 7

**Tests**:
- maps multiple CUDNs to the same Uplink bridge
- publishes the heaviest next hops of the lowest-metric default routes
- runs a CUDN without Uplink default gateways and adds its default routes when they appear
- recreates an UplinkState deleted out of band
- does not restore gateway readiness on an UplinkState recreated after deselection
- reprograms an active CUDN when the selected Uplink configuration changes
- keeps ovnkube-node running when the Uplink bridge is deleted under an active CUDN

#### Network Segmentation Uplink route advertisements

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, RouteAdvertisements, Uplink
- **Test Cases**: 2

**Tests**:
- uses the Uplink interface as the targetVRF auto BGP peering path
  - **Table Entries**: 4
- discovers a default gateway that appears in the CUDN VRF after enslavement

#### Network Segmentation Uplink route advertisements

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, RouteAdvertisements, Uplink
- **Test Cases**: 1

**Tests**:
- uses the default VRF as the BGP peering path

#### Network Segmentation Uplink split DPU status conditions

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 5

**Tests**:
- keeps one writer per condition and recovers a missing host interface
- recreates an UplinkState deleted out of band
- resolves the bridge by host function and falls back to host MAC
- runs a CUDN without Uplink default gateways and publishes them when they appear
- discovers a default gateway that appears in the host-side CUDN VRF after enslavement

#### Network Segmentation status.vrfName validation

- **File**: `test/e2e/network_segmentation.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 1

**Tests**:
- accepts a 15-character vrfName and rejects a 16-character one

#### Network Segmentation: Default network multus annotation

- **File**: `test/e2e/network_segmentation_default_network_annotation.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 1

**Tests**:
- should prevent adding, modifying and removing the default-network annotation on existing pods
  - **Table Entries**: 2

#### Network Segmentation: Localnet

- **File**: `test/e2e/network_segmentation_localnet.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 1

**Tests**:
- using ClusterUserDefinedNetwork CR, pods in different namespaces, should communicate over localnet topology
  - **Table Entries**: 2

#### Network Segmentation: MAC binding mirroring for multiple UDNs on same uplink

- **File**: `test/e2e/network_segmentation_noflood.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 7

**Tests**:
- designates exactly one CUDN gateway router as the ARP/NDP source of the uplink
- mirrors a binding resolved by the source CUDN onto every follower
- mirrors a binding resolved on behalf of a follower CUDN onto the source and the other followers
- keeps the uplink group's bindings stable and isolated while the traffic lasts
- backfills a CUDN that joins the uplink after the bindings were learned, and reaps it when it leaves
- re-designates the source and keeps the followers resolved when the source CUDN leaves the uplink
- ages out every binding on every member once the traffic stops

#### Network Segmentation: MAC binding mirroring with ARP/NDP flood disabled

- **File**: `test/e2e/network_segmentation_noflood.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 13

**Tests**:
- has no MAC bindings for the external containers before any traffic
- mirrors the binding learned by the CDN gateway router to every UDN
- mirrors a binding triggered by a UDN pod to the CDN and every other UDN
- binds node IPs statically on the UDNs instead of mirroring them
- never adds a static MAC binding to the default network gateway router
- does not mirror onto a secondary CUDN
- does not leak the bindings into the other nodes' zones
- keeps the mirrored bindings stable while the traffic lasts
- backfills a CUDN created after the bindings were learned, and reaps it on delete
- reconverges after ovnkube-node restarts, without leaving orphan static bindings
- ... and 3 more tests

#### Network Segmentation: MAC security

- **File**: `test/e2e/network_segmentation_mac_security.go`
- **Features**: NetworkSegmentation, MACSecurity
- **Test Cases**: 0


#### Network Segmentation: Network Policies

- **File**: `test/e2e/network_segmentation_policy.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation: Node Annotations

- **File**: `test/e2e/network_segmentation_node_annotations.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 4

**Tests**:
- should clean up tunnel ID annotations when UDN is deleted with transit router topology
- should have all nodes with transit router settings Layer2TopologyVersion set to 2.0
- should NOT allocate tunnel ID annotations for L3 networks
- should NOT allocate tunnel ID annotations for secondary L2 networks

#### Network Segmentation: Preconfigured Layer2 UDN

- **File**: `test/e2e/network_segmentation_preconfigured_layer2.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation: integration

- **File**: `test/e2e/network_segmentation_integration.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 1

**Tests**:
- should recover ovnkube pods after restart with primary and secondary UDN resources

#### Network Segmentation: services

- **File**: `test/e2e/network_segmentation_services.go`
- **Features**: NetworkSegmentation
- **Test Cases**: 1

**Tests**:
- replays NodePort programming when a namespace joins an active primary network
  - **Table Entries**: 3

### NoOverlay

**Test Suites**: 1


#### No-Overlay: Default network is enabled with no-overlay

- **File**: `test/e2e/no_overlay.go`
- **Features**: NoOverlay
- **Test Cases**: 3

**Tests**:
- should maintain pod2pod/pod2service/host2pod/host2service connectivity without overlay before and after ovnkube-node pod restarted
- should reconcile RA CR if manually deleted in managed mode
- should reconcile FRRConfiguration if manually deleted in managed mode

### NodeIPMACMigration

**Test Suites**: 1


#### Node IP and MAC address migration

- **File**: `test/e2e/node_ip_mac_migration.go`
- **Features**: NodeIPMACMigration
- **Test Cases**: 0


### OVSCPUPin

**Test Suites**: 1


#### OVS CPU affinity pinning

- **File**: `test/e2e/ovspinning.go`
- **Features**: OVSCPUPin
- **Test Cases**: 1

**Tests**:
- can be enabled on specific nodes by creating enable_dynamic_cpu_affinity file

### PersistentIPs

**Test Suites**: 1


#### Multi Homing persistent IPAM claims

- **File**: `test/e2e/ipam_claim.go`
- **Features**: MultiHoming, PersistentIPs
- **Test Cases**: 0


### RouteAdvertisements

**Test Suites**: 9


#### BGP partial node configuration failure

- **File**: `test/e2e/route_advertisements_partial_failure.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 1

**Tests**:
- withdraws failed node configurations and recovers without blocking healthy nodes

#### BGP: For BGP configured networks

- **File**: `test/e2e/route_advertisements.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 3

**Tests**:
- Can reach KAPI service
  - **Table Entries**: 44
- Both networks are isolated
- withdraws and restores VTEP advertisements after an invalid node annotation

#### BGP: Pod to external server when CUDN network is advertised

- **File**: `test/e2e/route_advertisements.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 1

**Tests**:
- restores overlay pod SNAT on withdrawal and skips it again while another node is degraded
  - **Table Entries**: 4

#### BGP: UDN service marks after advertisement updates

- **File**: `test/e2e/route_advertisements_service_marks.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 1

**Tests**:
- refreshes unchanged services when network selection changes

#### BGP: When default podNetwork is advertised

- **File**: `test/e2e/route_advertisements.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 2

**Tests**:
- tests are run towards the external agnhost echo server
- can connect to an external server and another cluster node after toggling default network advertisement off and back on

#### BGP: isolation

- **File**: `test/e2e/route_advertisements.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 0


#### BGP: managed self-peer filtering

- **File**: `test/e2e/route_advertisements_managed_peers.go`
- **Features**: RouteAdvertisements
- **Test Cases**: 1

**Tests**:
- filters InternalIPs and reconciles address changes without a primary address annotation

#### Network Segmentation Uplink route advertisements

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, RouteAdvertisements, Uplink
- **Test Cases**: 2

**Tests**:
- uses the Uplink interface as the targetVRF auto BGP peering path
  - **Table Entries**: 4
- discovers a default gateway that appears in the CUDN VRF after enslavement

#### Network Segmentation Uplink route advertisements

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, RouteAdvertisements, Uplink
- **Test Cases**: 1

**Tests**:
- uses the default VRF as the BGP peering path

### RouteAdvertisementsDynamicUDN

**Test Suites**: 2


#### BGP: When an advertised CUDN network is dynamically allocated

- **File**: `test/e2e/route_advertisements.go`
- **Features**: RouteAdvertisementsDynamicUDN
- **Test Cases**: 1

**Tests**:
- is accepted when the network is allocated on a subset of the nodes only

#### Uplink route advertisements with Dynamic UDN allocation

- **File**: `test/e2e/uplink.go`
- **Features**: RouteAdvertisementsDynamicUDN, Uplink
- **Test Cases**: 2

**Tests**:
- allows node-disjoint Dynamic CUDNs to share a targetVRF auto Uplink and rejects overlap
- rebuilds the CUDN gateway with the reallocated node subnets after an inactive interval

### Service

**Test Suites**: 3


#### Load Balancer Service Tests with MetalLB

- **File**: `test/e2e/service.go`
- **Features**: Service
- **Test Cases**: 6

**Tests**:
- Should ensure connectivity works on an external service when mtu changes in intermediate node
- Should ensure load balancer service works with pmtud
- Should ensure load balancer service works without node ports when ETP=local
- Should ensure load balancer service works without node ports when named targetPorts are used and ETP=local
- Should ensure load balancer service works when ETP=local and session affinity is set
- Should ensure load balancer service works when ETP=local and backend pods are also egressIP served pods

#### Service Hairpin SNAT

- **File**: `test/e2e/service.go`
- **Features**: Service
- **Test Cases**: 2

**Tests**:
- Should ensure service hairpin traffic is SNATed to hairpin masquerade IP; Switch LB
- Should ensure service hairpin traffic is NOT SNATed to hairpin masquerade IP; GR LB

#### Services

- **File**: `test/e2e/service.go`
- **Features**: Service
- **Test Cases**: 15

**Tests**:
- Allow connection to an external IP using a source port that is equal to a node port
- Creates a host-network service, and ensures that host-network pods can connect to it
- Creates a service with session-affinity, and ensures it works after backend deletion
- queries to the nodePort service shall work for TCP
- queries to the nodePort service shall work for UDP
- does not use host masquerade address as source IP address when communicating externally
- All service features work when manually listening on a non-default address
- should be able to preserve UDP traffic when server pod cycles for a NodePort service via a different node
- should listen on each host addresses
- should work on secondary node interfaces for ETP=local and ETP=cluster when backend pods are also served by EgressIP
- ... and 5 more tests

### Unidle

**Test Suites**: 1


#### Unidling

- **File**: `test/e2e/unidling.go`
- **Features**: Unidle
- **Test Cases**: 10

**Tests**:
- Should generate a NeedPods event for traffic destined to idled services
- Should generate a NeedPods event for traffic destined to idled services
- Should not generate a NeedPods event when removing the annotation
- Should not generate a NeedPods event when has backend
- Should generate a NeedPods event when backends were added and then removed
- Should connect to an unidled backend at the first attempt
- Should not generate a NeedPods event for traffic destined to idled services
- Should generate a NeedPods event when adding the annotation
- Should not generate a NeedPods event when has backend
- Should not generate a NeedPods event when backends were added and then removed

### Uplink

**Test Suites**: 7


#### Network Segmentation Uplink DPU VF lifecycle

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 2

**Tests**:
- returns simulated VF netdevices to the host when the pod is deleted
- recovers the management port device after an ovnkube-node restart

#### Network Segmentation Uplink default-VRF egress

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 7

**Tests**:
- maps multiple CUDNs to the same Uplink bridge
- publishes the heaviest next hops of the lowest-metric default routes
- runs a CUDN without Uplink default gateways and adds its default routes when they appear
- recreates an UplinkState deleted out of band
- does not restore gateway readiness on an UplinkState recreated after deselection
- reprograms an active CUDN when the selected Uplink configuration changes
- keeps ovnkube-node running when the Uplink bridge is deleted under an active CUDN

#### Network Segmentation Uplink route advertisements

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, RouteAdvertisements, Uplink
- **Test Cases**: 2

**Tests**:
- uses the Uplink interface as the targetVRF auto BGP peering path
  - **Table Entries**: 4
- discovers a default gateway that appears in the CUDN VRF after enslavement

#### Network Segmentation Uplink route advertisements

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, RouteAdvertisements, Uplink
- **Test Cases**: 1

**Tests**:
- uses the default VRF as the BGP peering path

#### Network Segmentation Uplink split DPU status conditions

- **File**: `test/e2e/uplink.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 5

**Tests**:
- keeps one writer per condition and recovers a missing host interface
- recreates an UplinkState deleted out of band
- resolves the bridge by host function and falls back to host MAC
- runs a CUDN without Uplink default gateways and publishes them when they appear
- discovers a default gateway that appears in the host-side CUDN VRF after enslavement

#### Network Segmentation: MAC binding mirroring for multiple UDNs on same uplink

- **File**: `test/e2e/network_segmentation_noflood.go`
- **Features**: NetworkSegmentation, Uplink
- **Test Cases**: 7

**Tests**:
- designates exactly one CUDN gateway router as the ARP/NDP source of the uplink
- mirrors a binding resolved by the source CUDN onto every follower
- mirrors a binding resolved on behalf of a follower CUDN onto the source and the other followers
- keeps the uplink group's bindings stable and isolated while the traffic lasts
- backfills a CUDN that joins the uplink after the bindings were learned, and reaps it when it leaves
- re-designates the source and keeps the followers resolved when the source CUDN leaves the uplink
- ages out every binding on every member once the traffic stops

#### Uplink route advertisements with Dynamic UDN allocation

- **File**: `test/e2e/uplink.go`
- **Features**: RouteAdvertisementsDynamicUDN, Uplink
- **Test Cases**: 2

**Tests**:
- allows node-disjoint Dynamic CUDNs to share a targetVRF auto Uplink and rejects overlap
- rebuilds the CUDN gateway with the reallocated node subnets after an inactive interval

### VirtualMachineSupport

**Test Suites**: 1


#### Kubevirt Virtual Machines

- **File**: `test/e2e/kubevirt.go`
- **Features**: VirtualMachineSupport
- **Test Cases**: 11

**Tests**:
- should configure IPv4 and IPv6 using DHCP and NDP
  - **Table Entries**: 7
- should resolve the VM address from a peer after live migration with a northd recompute
- should start multiple VMs with same hostname
- should fail when creating second VM with duplicate static IP
- should fail when creating second VM with duplicate user requested MAC
- should fail when dual-stack network requests only IPv4
- should fail when dual-stack network requests only IPv6
- should fail when single-stack IPv4 network requests multiple IPv4 IPs
- should fail when single-stack IPv6 network requests multiple IPv6 IPs
- should succeed when dual-stack network requests correct IPs (1 IPv4 + 1 IPv6)
- ... and 1 more tests

---

## All Test Suites

| Suite | Features | Tests | File |
|-------|----------|-------|------|
| ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy | AdminNetworkPolicy, BaselineNetworkPolicy | 1 | `test/e2e/acl_logging.go` |
| ACL Logging for EgressFirewall | EgressFirewall | 18 | `test/e2e/acl_logging.go` |
| ACL Logging for NetworkPolicy | NetworkPolicy | 4 | `test/e2e/acl_logging.go` |
| BGP partial node configuration failure | RouteAdvertisements | 1 | `test/e2e/route_advertisements_partial_failure.go` |
| BGP: For BGP configured networks | RouteAdvertisements | 3 | `test/e2e/route_advertisements.go` |
| BGP: Pod to external server when CUDN network is advertised | RouteAdvertisements | 1 | `test/e2e/route_advertisements.go` |
| BGP: UDN service marks after advertisement updates | RouteAdvertisements | 1 | `test/e2e/route_advertisements_service_marks.go` |
| BGP: When an advertised CUDN network is dynamically allocated | RouteAdvertisementsDynamicUDN | 1 | `test/e2e/route_advertisements.go` |
| BGP: When default podNetwork is advertised | RouteAdvertisements | 2 | `test/e2e/route_advertisements.go` |
| BGP: isolation | RouteAdvertisements | 0 | `test/e2e/route_advertisements.go` |
| BGP: managed self-peer filtering | RouteAdvertisements | 1 | `test/e2e/route_advertisements_managed_peers.go` |
| Check whether gateway-mtu-support annotation on node is set based on disable-pkt-mtu-check value | DisablePacketMTUCheck | 1 | `test/e2e/gateway_mtu.go` |
| ClusterNetworkConnect ClusterManagerController | NetworkConnect | 18 | `test/e2e/cluster_network_connect.go` |
| ClusterNetworkConnect OVN-Kubernetes Controller | NetworkConnect | 8 | `test/e2e/cluster_network_connect.go` |
| ClusterNetworkConnect ValidatingAdmissionPolicy | NetworkConnect | 5 | `test/e2e/cluster_network_connect.go` |
| Creating a static pod on a node | - | 1 | `test/e2e/static_pods.go` |
| DPU host node deletion | DPU | 1 | `test/e2e/dpu_host_node_deletion.go` |
| EgressService | EgressService | 0 | `test/e2e/egress_services.go` |
| External Gateway | ExternalGateway | 1 | `test/e2e/external_gateways.go` |
| Hybrid-overlay subnet claims | - | 1 | `test/e2e/hybrid_overlay_subnet.go` |
| Kubevirt Virtual Machines | VirtualMachineSupport | 11 | `test/e2e/kubevirt.go` |
| Load Balancer Service Tests with MetalLB | Service | 6 | `test/e2e/service.go` |
| Localnet DHCP IPAM | DHCPIPAM | 4 | `test/e2e/dhcp_ipam.go` |
| Multi Homing | MultiHoming | 10 | `test/e2e/multihoming.go` |
| Multi Homing persistent IPAM claims | MultiHoming, PersistentIPs | 0 | `test/e2e/ipam_claim.go` |
| Multicast | Multicast | 2 | `test/e2e/multicast.go` |
| Network Policy: ICMP bypass | NetworkPolicy | 1 | `test/e2e/network_policy_icmp.go` |
| Network Segmentation | NetworkSegmentation | 30 | `test/e2e/network_segmentation.go` |
| Network Segmentation EndpointSlices mirroring | NetworkSegmentation | 0 | `test/e2e/network_segmentation_endpointslices_mirror.go` |
| Network Segmentation Uplink DPU VF lifecycle | NetworkSegmentation, Uplink | 2 | `test/e2e/uplink.go` |
| Network Segmentation Uplink default-VRF egress | NetworkSegmentation, Uplink | 7 | `test/e2e/uplink.go` |
| Network Segmentation Uplink route advertisements | NetworkSegmentation, RouteAdvertisements, Uplink | 2 | `test/e2e/uplink.go` |
| Network Segmentation Uplink route advertisements | NetworkSegmentation, RouteAdvertisements, Uplink | 1 | `test/e2e/uplink.go` |
| Network Segmentation Uplink split DPU status conditions | NetworkSegmentation, Uplink | 5 | `test/e2e/uplink.go` |
| Network Segmentation status.vrfName validation | NetworkSegmentation | 1 | `test/e2e/network_segmentation.go` |
| Network Segmentation: Default network multus annotation | NetworkSegmentation | 1 | `test/e2e/network_segmentation_default_network_annotation.go` |
| Network Segmentation: Localnet | NetworkSegmentation | 1 | `test/e2e/network_segmentation_localnet.go` |
| Network Segmentation: MAC binding mirroring for multiple UDNs on same uplink | NetworkSegmentation, Uplink | 7 | `test/e2e/network_segmentation_noflood.go` |
| Network Segmentation: MAC binding mirroring with ARP/NDP flood disabled | NetworkSegmentation | 13 | `test/e2e/network_segmentation_noflood.go` |
| Network Segmentation: MAC security | NetworkSegmentation, MACSecurity | 0 | `test/e2e/network_segmentation_mac_security.go` |
| Network Segmentation: Network Policies | NetworkSegmentation | 0 | `test/e2e/network_segmentation_policy.go` |
| Network Segmentation: Node Annotations | NetworkSegmentation | 4 | `test/e2e/network_segmentation_node_annotations.go` |
| Network Segmentation: Preconfigured Layer2 UDN | NetworkSegmentation | 0 | `test/e2e/network_segmentation_preconfigured_layer2.go` |
| Network Segmentation: integration | NetworkSegmentation | 1 | `test/e2e/network_segmentation_integration.go` |
| Network Segmentation: services | NetworkSegmentation | 1 | `test/e2e/network_segmentation_services.go` |
| No-Overlay: Default network is enabled with no-overlay | NoOverlay | 3 | `test/e2e/no_overlay.go` |
| Node IP and MAC address migration | NodeIPMACMigration | 0 | `test/e2e/node_ip_mac_migration.go` |
| Node Shutdown and Startup | - | 1 | `test/e2e/node_shutdown_startup.go` |
| Node subnet claims | - | 1 | `test/e2e/node_subnet.go` |
| OVS CPU affinity pinning | OVSCPUPin | 1 | `test/e2e/ovspinning.go` |
| Pod network annotation admission | - | 0 | `test/e2e/webhook_test.go` |
| Pod to external server PMTUD | - | 2 | `test/e2e/pod.go` |
| Pod to pod TCP with low MTU | - | 1 | `test/e2e/pod.go` |
| Service Hairpin SNAT | Service | 2 | `test/e2e/service.go` |
| Services | Service | 15 | `test/e2e/service.go` |
| Status manager validation | EgressFirewall | 1 | `test/e2e/status_manager.go` |
| Unidling | Unidle | 10 | `test/e2e/unidling.go` |
| Uplink route advertisements with Dynamic UDN allocation | RouteAdvertisementsDynamicUDN, Uplink | 2 | `test/e2e/uplink.go` |
| blocking ICMP needs frag | - | 3 | `test/e2e/pod.go` |
| e2e EgressQoS validation | EgressQos | 1 | `test/e2e/egressqos.go` |
| e2e NetworkQoS validation | NetworkQos | 0 | `test/e2e/networkqos.go` |
| e2e OVN/OVS metrics | Metrics | 4 | `test/e2e/metrics.go` |
| e2e br-int flow monitoring export validation | - | 0 | `test/e2e/e2e.go` |
| e2e control plane | - | 7 | `test/e2e/e2e.go` |
| e2e egress IP validation | EgressIP | 23 | `test/e2e/egressip.go` |
| e2e ingress to host-networked pods traffic validation | - | 1 | `test/e2e/e2e.go` |
| e2e ingress traffic validation | - | 5 | `test/e2e/e2e.go` |
| e2e network policy hairpinning validation | - | 1 | `test/e2e/e2e.go` |
| test e2e inter-node connectivity between worker nodes | - | 1 | `test/e2e/e2e.go` |
| test e2e pod connectivity to host addresses | - | 1 | `test/e2e/e2e.go` |

---

## Feature Coverage Matrix

| Feature | Suites | Test Cases |
|---------|--------|------------|
| AdminNetworkPolicy | 1 | 1 |
| BaselineNetworkPolicy | 1 | 1 |
| DHCPIPAM | 1 | 4 |
| DPU | 1 | 1 |
| DisablePacketMTUCheck | 1 | 1 |
| EgressFirewall | 2 | 19 |
| EgressIP | 1 | 23 |
| EgressQos | 1 | 1 |
| EgressService | 1 | 0 |
| ExternalGateway | 1 | 1 |
| MACSecurity | 1 | 0 |
| Metrics | 1 | 4 |
| MultiHoming | 2 | 10 |
| Multicast | 1 | 2 |
| NetworkConnect | 3 | 31 |
| NetworkPolicy | 2 | 5 |
| NetworkQos | 1 | 0 |
| NetworkSegmentation | 18 | 76 |
| NoOverlay | 1 | 3 |
| NodeIPMACMigration | 1 | 0 |
| OVSCPUPin | 1 | 1 |
| PersistentIPs | 1 | 0 |
| RouteAdvertisements | 9 | 12 |
| RouteAdvertisementsDynamicUDN | 2 | 3 |
| Service | 3 | 23 |
| Unidle | 1 | 10 |
| Uplink | 7 | 26 |
| VirtualMachineSupport | 1 | 11 |

---

## Document Control

| Date | Generator |
|------|-----------|
| 2026-12-01 | generate-e2e-catalog.py |
