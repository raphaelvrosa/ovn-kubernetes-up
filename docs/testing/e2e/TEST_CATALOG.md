# E2E Test Catalog

> **Generated**: 2026-04-28

> **Auto-generated**: Do not edit manually - regenerate with `make e2e-catalog`


---

## Overview

This catalog documents all E2E tests in OVN-Kubernetes.


**Statistics**:

- **Test Suites**: 80
- **Test Cases**: 555
- **Table Entries**: 2705
- **Features Covered**: 22
- **Test Files**: 33


---

## Tests by Feature

### AdminNetworkPolicy

**Test Suites**: 1


#### ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy

- **File**: `e2e/acl_logging.go:177`
- **Features**: AdminNetworkPolicy, BaselineNetworkPolicy
- **Test Cases**: 23

**Tests**:
- the logs have the expected log level (`e2e/acl_logging.go:85`)
- the ACL logs are updated accordingly (`e2e/acl_logging.go:122`)
- ACL logging is disabled (`e2e/acl_logging.go:150`)
- ACL logging is disabled (`e2e/acl_logging.go:166`)
- the ANP ACL logs have the expected log level (`e2e/acl_logging.go:237`)
- the logs should have the expected log level (`e2e/acl_logging.go:584`)
- the logs should have the expected log level (`e2e/acl_logging.go:600`)
- the logs should have the expected log level (`e2e/acl_logging.go:623`)
- the logs should have the expected log level (`e2e/acl_logging.go:639`)
- the logs should have the expected log level (`e2e/acl_logging.go:662`)
- ... and 13 more tests

### BaselineNetworkPolicy

**Test Suites**: 1


#### ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy

- **File**: `e2e/acl_logging.go:177`
- **Features**: AdminNetworkPolicy, BaselineNetworkPolicy
- **Test Cases**: 23

**Tests**:
- the logs have the expected log level (`e2e/acl_logging.go:85`)
- the ACL logs are updated accordingly (`e2e/acl_logging.go:122`)
- ACL logging is disabled (`e2e/acl_logging.go:150`)
- ACL logging is disabled (`e2e/acl_logging.go:166`)
- the ANP ACL logs have the expected log level (`e2e/acl_logging.go:237`)
- the logs should have the expected log level (`e2e/acl_logging.go:584`)
- the logs should have the expected log level (`e2e/acl_logging.go:600`)
- the logs should have the expected log level (`e2e/acl_logging.go:623`)
- the logs should have the expected log level (`e2e/acl_logging.go:639`)
- the logs should have the expected log level (`e2e/acl_logging.go:662`)
- ... and 13 more tests

### DisablePacketMTUCheck

**Test Suites**: 1


#### Check whether gateway-mtu-support annotation on node is set based on disable-pkt-mtu-check value

- **File**: `e2e/gateway_mtu.go:14`
- **Features**: DisablePacketMTUCheck
- **Test Cases**: 1

**Tests**:
- Verify whether gateway-mtu-support annotation is not set on nodes when DisablePacketMTUCheck is either not set or set to false (`e2e/gateway_mtu.go:25`)

### EVPN

**Test Suites**: 1


#### EVPN: VTEP API validations

- **File**: `e2e/vtep_api_validations.go:14`
- **Features**: RouteAdvertisements, EVPN
- **Test Cases**: 0


### EgressFirewall

**Test Suites**: 2


#### ACL Logging for EgressFirewall

- **File**: `e2e/acl_logging.go:492`
- **Features**: EgressFirewall
- **Test Cases**: 23

**Tests**:
- the logs have the expected log level (`e2e/acl_logging.go:85`)
- the ACL logs are updated accordingly (`e2e/acl_logging.go:122`)
- ACL logging is disabled (`e2e/acl_logging.go:150`)
- ACL logging is disabled (`e2e/acl_logging.go:166`)
- the ANP ACL logs have the expected log level (`e2e/acl_logging.go:237`)
- the logs should have the expected log level (`e2e/acl_logging.go:584`)
- the logs should have the expected log level (`e2e/acl_logging.go:600`)
- the logs should have the expected log level (`e2e/acl_logging.go:623`)
- the logs should have the expected log level (`e2e/acl_logging.go:639`)
- the logs should have the expected log level (`e2e/acl_logging.go:662`)
- ... and 13 more tests

#### Status manager validation

- **File**: `e2e/status_manager.go:20`
- **Features**: EgressFirewall
- **Test Cases**: 2

**Tests**:
- Should validate the egress firewall status when adding an unknown zone (`e2e/status_manager.go:65`)
- Should validate the egress firewall status when adding a new zone (`e2e/status_manager.go:82`)

### EgressIP

**Test Suites**: 1


#### e2e egress IP validation

- **File**: `e2e/egressip.go:416`
- **Features**: EgressIP
- **Test Cases**: 14

**Tests**:
- [OVN network] Should validate the egress IP SNAT functionality against host-networked pods (`e2e/egressip.go:1126`)
  - **Table Entries**: 13
- Should validate the egress IP SNAT functionality for stateful-sets (`e2e/egressip.go:1319`)
- Should validate egress IP logic when one pod is managed by more than one egressIP object (`e2e/egressip.go:1433`)
- Should re-assign egress IPs when node readiness / reachability goes down/up (`e2e/egressip.go:1771`)
- Should validate the egress IP functionality against remote hosts with egress firewall applied (`e2e/egressip.go:1943`)
- of replies to egress IP packets that require fragmentation [LGW][IPv4] (`e2e/egressip.go:2087`)
- [secondary-host-eip] Using different methods to disable a node or pod availability for egress (`e2e/egressip.go:2504`)
- [secondary-host-eip] Multiple EgressIP objects and their Egress IP hosted on the same interface (`e2e/egressip.go:2761`)
- [secondary-host-eip] uses VRF routing table if EIP assigned interface is VRF slave (`e2e/egressip.go:2877`)
- [secondary-host-eip] should send address advertisements for EgressIP (`e2e/egressip.go:2995`)
- ... and 4 more tests

### EgressQos

**Test Suites**: 1


#### e2e EgressQoS validation

- **File**: `e2e/egressqos.go:23`
- **Features**: EgressQos
- **Test Cases**: 1

**Tests**:
- Should deny resources with bad values (`e2e/egressqos.go:256`)
  - **Table Entries**: 6

### EgressService

**Test Suites**: 1


#### EgressService

- **File**: `e2e/egress_services.go:36`
- **Features**: EgressService
- **Test Cases**: 0


### ExternalGateway

**Test Suites**: 1


#### External Gateway

- **File**: `e2e/external_gateways.go:88`
- **Features**: ExternalGateway
- **Test Cases**: 3

**Tests**:
- Should validate connectivity without vxlan before and after updating the namespace annotation to a new external gateway (`e2e/external_gateways.go:128`)
  - **Table Entries**: 99
- Should validate ingress connectivity from an external gateway (`e2e/external_gateways.go:343`)
- Should update the status of a successful and failed CRs (`e2e/external_gateways.go:2909`)

### Interconnect

**Test Suites**: 1


#### Multi node zones interconnect

- **File**: `e2e/multi_node_zones_interconnect.go:91`
- **Features**: Interconnect
- **Test Cases**: 1

**Tests**:
- Pod interconnectivity (`e2e/multi_node_zones_interconnect.go:147`)

### MultiHoming

**Test Suites**: 1


#### Multi Homing

- **File**: `e2e/multihoming.go:45`
- **Features**: MultiHoming
- **Test Cases**: 10

**Tests**:
- eventually configures pods that were added to an already existing network before the nad (`e2e/multihoming.go:748`)
  - **Table Entries**: 48
- correctly sets the MTU on the pod (`e2e/multihoming.go:1238`)
- can communicate over a localnet secondary network from pod to the underlay service (`e2e/multihoming.go:1258`)
- sets the new MTU on the pod after NetworkAttachmentDefinition reconcile (`e2e/multihoming.go:1292`)
- allocates the pod's secondary interface IP in the new range after NetworkAttachmentDefinition reconcile (`e2e/multihoming.go:1315`)
- can no longer communicate over a localnet secondary network from pod to the underlay service (`e2e/multihoming.go:1341`)
- can now communicate over a localnet secondary network from pod to the underlay service (`e2e/multihoming.go:1372`)
- can not communicate over a localnet secondary network from pod to the underlay service (`e2e/multihoming.go:1426`)
- the same bridge mapping can be shared by a separate VLAN by using the physical network name attribute (`e2e/multihoming.go:1601`)
- features two different IPs from the same subnet (`e2e/multihoming.go:2369`)

### Multicast

**Test Suites**: 1


#### Multicast

- **File**: `e2e/multicast.go:28`
- **Features**: Multicast
- **Test Cases**: 2

**Tests**:
- should be able to send multicast UDP traffic between nodes (`e2e/multicast.go:61`)
- should be able to receive multicast IGMP query (`e2e/multicast.go:64`)

### NetworkConnect

**Test Suites**: 3


#### ClusterNetworkConnect ClusterManagerController

- **File**: `e2e/cluster_network_connect.go:462`
- **Features**: NetworkConnect
- **Test Cases**: 19

**Tests**:
- has only tunnel ID annotation (`e2e/cluster_network_connect.go:479`)
  - **Table Entries**: 20
- full matrix (2x each type) - has all 8 networks in subnet annotation (`e2e/cluster_network_connect.go:639`)
- full matrix created after CNC - annotations are updated with all 8 networks (`e2e/cluster_network_connect.go:869`)
- adding mixed networks (P-UDN + P-CUDN) to existing CNC - all networks appear (`e2e/cluster_network_connect.go:1036`)
- deleting mixed networks (P-UDN + P-CUDN) - annotations update correctly (`e2e/cluster_network_connect.go:1198`)
- widening then narrowing CUDN selector - count increases then decreases (`e2e/cluster_network_connect.go:1265`)
- widening then narrowing PUDN namespace selector - count increases then decreases (`e2e/cluster_network_connect.go:1312`)
- adding and removing PUDN selector from CNC - count increases then decreases (`e2e/cluster_network_connect.go:1359`)
- adding and removing CUDN selector from CNC - count increases then decreases (`e2e/cluster_network_connect.go:1408`)
- CUDN label mutation - adding then removing label changes CNC count (`e2e/cluster_network_connect.go:1469`)
- ... and 9 more tests

#### ClusterNetworkConnect OVN-Kubernetes Controller

- **File**: `e2e/cluster_network_connect.go:1989`
- **Features**: NetworkConnect
- **Test Cases**: 19

**Tests**:
- has only tunnel ID annotation (`e2e/cluster_network_connect.go:479`)
  - **Table Entries**: 20
- full matrix (2x each type) - has all 8 networks in subnet annotation (`e2e/cluster_network_connect.go:639`)
- full matrix created after CNC - annotations are updated with all 8 networks (`e2e/cluster_network_connect.go:869`)
- adding mixed networks (P-UDN + P-CUDN) to existing CNC - all networks appear (`e2e/cluster_network_connect.go:1036`)
- deleting mixed networks (P-UDN + P-CUDN) - annotations update correctly (`e2e/cluster_network_connect.go:1198`)
- widening then narrowing CUDN selector - count increases then decreases (`e2e/cluster_network_connect.go:1265`)
- widening then narrowing PUDN namespace selector - count increases then decreases (`e2e/cluster_network_connect.go:1312`)
- adding and removing PUDN selector from CNC - count increases then decreases (`e2e/cluster_network_connect.go:1359`)
- adding and removing CUDN selector from CNC - count increases then decreases (`e2e/cluster_network_connect.go:1408`)
- CUDN label mutation - adding then removing label changes CNC count (`e2e/cluster_network_connect.go:1469`)
- ... and 9 more tests

#### ClusterNetworkConnect: API validations

- **File**: `e2e/cluster_network_connect_validations.go:14`
- **Features**: NetworkConnect
- **Test Cases**: 0


### NetworkPolicy

**Test Suites**: 1


#### ACL Logging for NetworkPolicy

- **File**: `e2e/acl_logging.go:30`
- **Features**: NetworkPolicy
- **Test Cases**: 23

**Tests**:
- the logs have the expected log level (`e2e/acl_logging.go:85`)
- the ACL logs are updated accordingly (`e2e/acl_logging.go:122`)
- ACL logging is disabled (`e2e/acl_logging.go:150`)
- ACL logging is disabled (`e2e/acl_logging.go:166`)
- the ANP ACL logs have the expected log level (`e2e/acl_logging.go:237`)
- the logs should have the expected log level (`e2e/acl_logging.go:584`)
- the logs should have the expected log level (`e2e/acl_logging.go:600`)
- the logs should have the expected log level (`e2e/acl_logging.go:623`)
- the logs should have the expected log level (`e2e/acl_logging.go:639`)
- the logs should have the expected log level (`e2e/acl_logging.go:662`)
- ... and 13 more tests

### NetworkQos

**Test Suites**: 1


#### e2e NetworkQoS validation

- **File**: `e2e/networkqos.go:26`
- **Features**: NetworkQos
- **Test Cases**: 0


### NetworkSegmentation

**Test Suites**: 9


#### Network Segmentation

- **File**: `e2e/network_segmentation.go:51`
- **Features**: NetworkSegmentation
- **Test Cases**: 17

**Tests**:
- doesn't cause network name conflict (`e2e/network_segmentation.go:767`)
  - **Table Entries**: 29
- should be able to create pod and it will attach to the cluster default network (`e2e/network_segmentation.go:997`)
- should not be able to update the namespace and add the UDN label (`e2e/network_segmentation.go:1007`)
- should not be able to update the namespace and remove the UDN label (`e2e/network_segmentation.go:1016`)
- should create NetworkAttachmentDefinition according to spec (`e2e/network_segmentation.go:1046`)
- should delete NetworkAttachmentDefinition when UserDefinedNetwork is deleted (`e2e/network_segmentation.go:1055`)
- cannot be deleted when being used (`e2e/network_segmentation.go:1087`)
- should correctly report subsystem error on node subnet allocation (`e2e/network_segmentation.go:1130`)
- when primary network exist, UserDefinedNetwork status should report not-ready (`e2e/network_segmentation.go:1196`)
- should create NAD according to spec in each target namespace and report active namespaces (`e2e/network_segmentation.go:1290`)
- ... and 7 more tests

#### Network Segmentation EndpointSlices mirroring

- **File**: `e2e/network_segmentation_endpointslices_mirror.go:26`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation: API validations

- **File**: `e2e/network_segmentation_api_validations.go:14`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation: Default network multus annotation

- **File**: `e2e/network_segmentation_default_network_annotation.go:24`
- **Features**: NetworkSegmentation
- **Test Cases**: 1

**Tests**:
- should prevent adding, modifying and removing the default-network annotation on existing pods (`e2e/network_segmentation_default_network_annotation.go:142`)
  - **Table Entries**: 2

#### Network Segmentation: Egress Firewall

- **File**: `e2e/egress_firewall.go:849`
- **Features**: NetworkSegmentation
- **Test Cases**: 6

**Tests**:
- Should validate the egress firewall policy functionality for allowed IP (`e2e/egress_firewall.go:301`)
  - **Table Entries**: 1
- Should validate the egress firewall policy functionality for allowed CIDR and port (`e2e/egress_firewall.go:335`)
- Should validate the egress firewall allows inbound connections (`e2e/egress_firewall.go:371`)
- Should validate the egress firewall doesn't affect internal connections (`e2e/egress_firewall.go:440`)
- Should validate that egressfirewall supports DNS name in caps (`e2e/egress_firewall.go:487`)
- Should validate that egressfirewall policy functionality for allowed DNS name (`e2e/egress_firewall.go:795`)

#### Network Segmentation: Localnet

- **File**: `e2e/network_segmentation_localnet.go:29`
- **Features**: NetworkSegmentation
- **Test Cases**: 2

**Tests**:
- using ClusterUserDefinedNetwork CR, pods in different namespaces, should communicate over localnet topology (`e2e/network_segmentation_localnet.go:40`)
- should preserve LSPs for IPAM-less localnet pods after ovnkube-node restart (`e2e/network_segmentation_localnet.go:147`)

#### Network Segmentation: Network Policies

- **File**: `e2e/network_segmentation_policy.go:23`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation: Preconfigured Layer2 UDN

- **File**: `e2e/network_segmentation_preconfigured_layer2.go:24`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


#### Network Segmentation: services

- **File**: `e2e/network_segmentation_services.go:34`
- **Features**: NetworkSegmentation
- **Test Cases**: 0


### NodeIPMACMigration

**Test Suites**: 1


#### Node IP and MAC address migration

- **File**: `e2e/node_ip_mac_migration.go:39`
- **Features**: NodeIPMACMigration
- **Test Cases**: 0


### OVSCPUPin

**Test Suites**: 1


#### OVS CPU affinity pinning

- **File**: `e2e/ovspinning.go:17`
- **Features**: OVSCPUPin
- **Test Cases**: 1

**Tests**:
- can be enabled on specific nodes by creating enable_dynamic_cpu_affinity file (`e2e/ovspinning.go:21`)

### RouteAdvertisements

**Test Suites**: 5


#### BGP: For a VRF-Lite configured network

- **File**: `e2e/route_advertisements.go:1787`
- **Features**: RouteAdvertisements
- **Test Cases**: 3

**Tests**:
- tests are run towards the external agnhost echo server (`e2e/route_advertisements.go:123`)
  - **Table Entries**: 69
- can connect to an external server and another cluster node after toggling default network advertisement off and back on (`e2e/route_advertisements.go:219`)
- Can reach KAPI service (`e2e/route_advertisements.go:2076`)

#### BGP: Pod to external server when CUDN network is advertised

- **File**: `e2e/route_advertisements.go:593`
- **Features**: RouteAdvertisements
- **Test Cases**: 3

**Tests**:
- tests are run towards the external agnhost echo server (`e2e/route_advertisements.go:123`)
  - **Table Entries**: 69
- can connect to an external server and another cluster node after toggling default network advertisement off and back on (`e2e/route_advertisements.go:219`)
- Can reach KAPI service (`e2e/route_advertisements.go:2076`)

#### BGP: When default podNetwork is advertised

- **File**: `e2e/route_advertisements.go:61`
- **Features**: RouteAdvertisements
- **Test Cases**: 3

**Tests**:
- tests are run towards the external agnhost echo server (`e2e/route_advertisements.go:123`)
  - **Table Entries**: 69
- can connect to an external server and another cluster node after toggling default network advertisement off and back on (`e2e/route_advertisements.go:219`)
- Can reach KAPI service (`e2e/route_advertisements.go:2076`)

#### BGP: isolation between advertised networks

- **File**: `e2e/route_advertisements.go:883`
- **Features**: RouteAdvertisements
- **Test Cases**: 3

**Tests**:
- tests are run towards the external agnhost echo server (`e2e/route_advertisements.go:123`)
  - **Table Entries**: 69
- can connect to an external server and another cluster node after toggling default network advertisement off and back on (`e2e/route_advertisements.go:219`)
- Can reach KAPI service (`e2e/route_advertisements.go:2076`)

#### EVPN: VTEP API validations

- **File**: `e2e/vtep_api_validations.go:14`
- **Features**: RouteAdvertisements, EVPN
- **Test Cases**: 0


### Service

**Test Suites**: 3


#### Load Balancer Service Tests with MetalLB

- **File**: `e2e/service.go:1742`
- **Features**: Service
- **Test Cases**: 19

**Tests**:
- Allow connection to an external IP using a source port that is equal to a node port (`e2e/service.go:78`)
- Creates a host-network service, and ensures that host-network pods can connect to it (`e2e/service.go:119`)
- Creates a service with session-affinity, and ensures it works after backend deletion (`e2e/service.go:170`)
- queries to the nodePort service shall work for TCP (`e2e/service.go:406`)
- queries to the nodePort service shall work for UDP (`e2e/service.go:468`)
- does not use host masquerade address as source IP address when communicating externally (`e2e/service.go:593`)
- All service features work when manually listening on a non-default address (`e2e/service.go:639`)
- should be able to preserve UDP traffic when server pod cycles for a NodePort service via a different node (`e2e/service.go:833`)
- should listen on each host addresses (`e2e/service.go:978`)
- should work on secondary node interfaces for ETP=local and ETP=cluster when backend pods are also served by EgressIP (`e2e/service.go:1160`)
- ... and 9 more tests

#### Service Hairpin SNAT

- **File**: `e2e/service.go:1644`
- **Features**: Service
- **Test Cases**: 19

**Tests**:
- Allow connection to an external IP using a source port that is equal to a node port (`e2e/service.go:78`)
- Creates a host-network service, and ensures that host-network pods can connect to it (`e2e/service.go:119`)
- Creates a service with session-affinity, and ensures it works after backend deletion (`e2e/service.go:170`)
- queries to the nodePort service shall work for TCP (`e2e/service.go:406`)
- queries to the nodePort service shall work for UDP (`e2e/service.go:468`)
- does not use host masquerade address as source IP address when communicating externally (`e2e/service.go:593`)
- All service features work when manually listening on a non-default address (`e2e/service.go:639`)
- should be able to preserve UDP traffic when server pod cycles for a NodePort service via a different node (`e2e/service.go:833`)
- should listen on each host addresses (`e2e/service.go:978`)
- should work on secondary node interfaces for ETP=local and ETP=cluster when backend pods are also served by EgressIP (`e2e/service.go:1160`)
- ... and 9 more tests

#### Services

- **File**: `e2e/service.go:57`
- **Features**: Service
- **Test Cases**: 19

**Tests**:
- Allow connection to an external IP using a source port that is equal to a node port (`e2e/service.go:78`)
- Creates a host-network service, and ensures that host-network pods can connect to it (`e2e/service.go:119`)
- Creates a service with session-affinity, and ensures it works after backend deletion (`e2e/service.go:170`)
- queries to the nodePort service shall work for TCP (`e2e/service.go:406`)
- queries to the nodePort service shall work for UDP (`e2e/service.go:468`)
- does not use host masquerade address as source IP address when communicating externally (`e2e/service.go:593`)
- All service features work when manually listening on a non-default address (`e2e/service.go:639`)
- should be able to preserve UDP traffic when server pod cycles for a NodePort service via a different node (`e2e/service.go:833`)
- should listen on each host addresses (`e2e/service.go:978`)
- should work on secondary node interfaces for ETP=local and ETP=cluster when backend pods are also served by EgressIP (`e2e/service.go:1160`)
- ... and 9 more tests

### Unidle

**Test Suites**: 1


#### Unidling

- **File**: `e2e/unidling.go:41`
- **Features**: Unidle
- **Test Cases**: 10

**Tests**:
- Should generate a NeedPods event for traffic destined to idled services (`e2e/unidling.go:59`)
- Should generate a NeedPods event for traffic destined to idled services (`e2e/unidling.go:157`)
- Should not generate a NeedPods event when removing the annotation (`e2e/unidling.go:167`)
- Should not generate a NeedPods event when has backend (`e2e/unidling.go:185`)
- Should generate a NeedPods event when backends were added and then removed (`e2e/unidling.go:196`)
- Should connect to an unidled backend at the first attempt (`e2e/unidling.go:211`)
- Should not generate a NeedPods event for traffic destined to idled services (`e2e/unidling.go:275`)
- Should generate a NeedPods event when adding the annotation (`e2e/unidling.go:285`)
- Should not generate a NeedPods event when has backend (`e2e/unidling.go:301`)
- Should not generate a NeedPods event when backends were added and then removed (`e2e/unidling.go:312`)

### VirtualMachineSupport

**Test Suites**: 1


#### Kubevirt Virtual Machines

- **File**: `e2e/kubevirt.go:103`
- **Features**: VirtualMachineSupport
- **Test Cases**: 9

**Tests**:
- should configure IPv4 and IPv6 using DHCP and NDP (`e2e/kubevirt.go:2211`)
  - **Table Entries**: 5
- should fail when creating second VM with duplicate static IP (`e2e/kubevirt.go:2520`)
- should fail when creating second VM with duplicate user requested MAC (`e2e/kubevirt.go:2553`)
- should fail when dual-stack network requests only IPv4 (`e2e/kubevirt.go:2621`)
- should fail when dual-stack network requests only IPv6 (`e2e/kubevirt.go:2639`)
- should fail when single-stack IPv4 network requests multiple IPv4 IPs (`e2e/kubevirt.go:2657`)
- should fail when single-stack IPv6 network requests multiple IPv6 IPs (`e2e/kubevirt.go:2672`)
- should succeed when dual-stack network requests correct IPs (1 IPv4 + 1 IPv6) (`e2e/kubevirt.go:2690`)
- should fail when subnet is exhausted (`e2e/kubevirt.go:2747`)

---

## All Test Suites

| Suite | Features | Tests | File |
|-------|----------|-------|------|
| ACL Logging for AdminNetworkPolicy and BaselineAdminNetworkPolicy | AdminNetworkPolicy, BaselineNetworkPolicy | 23 | `e2e/acl_logging.go` |
| ACL Logging for EgressFirewall | EgressFirewall | 23 | `e2e/acl_logging.go` |
| ACL Logging for NetworkPolicy | NetworkPolicy | 23 | `e2e/acl_logging.go` |
| And a pod runs on the other network | - | 3 | `e2e/route_advertisements.go` |
| BGP: For a VRF-Lite configured network | RouteAdvertisements | 3 | `e2e/route_advertisements.go` |
| BGP: Pod to external server when CUDN network is advertised | RouteAdvertisements | 3 | `e2e/route_advertisements.go` |
| BGP: When default podNetwork is advertised | RouteAdvertisements | 3 | `e2e/route_advertisements.go` |
| BGP: isolation between advertised networks | RouteAdvertisements | 3 | `e2e/route_advertisements.go` |
| Backing a ClusterIP service | - | 3 | `e2e/route_advertisements.go` |
| Backing a ClusterIP service | - | 3 | `e2e/route_advertisements.go` |
| Check whether gateway-mtu-support annotation on node is set based on disable-pkt-mtu-check value | DisablePacketMTUCheck | 1 | `e2e/gateway_mtu.go` |
| ClusterNetworkConnect ClusterManagerController | NetworkConnect | 19 | `e2e/cluster_network_connect.go` |
| ClusterNetworkConnect OVN-Kubernetes Controller | NetworkConnect | 19 | `e2e/cluster_network_connect.go` |
| ClusterNetworkConnect: API validations | NetworkConnect | 0 | `e2e/cluster_network_connect_validations.go` |
| Creating a static pod on a node | - | 1 | `e2e/static_pods.go` |
| EVPN: VTEP API validations | RouteAdvertisements, EVPN | 0 | `e2e/vtep_api_validations.go` |
| EgressService | EgressService | 0 | `e2e/egress_services.go` |
| External Gateway | ExternalGateway | 3 | `e2e/external_gateways.go` |
| It cannot be reached by a cluster node | - | 3 | `e2e/route_advertisements.go` |
| Kubevirt Virtual Machines | VirtualMachineSupport | 9 | `e2e/kubevirt.go` |
| Load Balancer Service Tests with MetalLB | Service | 19 | `e2e/service.go` |
| Multi Homing | MultiHoming | 10 | `e2e/multihoming.go` |
| Multi node zones interconnect | Interconnect | 1 | `e2e/multi_node_zones_interconnect.go` |
| Multicast | Multicast | 2 | `e2e/multicast.go` |
| Multiple Networks, external clients sharing ip | - | 0 | `e2e/egress_services.go` |
| Network Segmentation | NetworkSegmentation | 17 | `e2e/network_segmentation.go` |
| Network Segmentation EndpointSlices mirroring | NetworkSegmentation | 0 | `e2e/network_segmentation_endpointslices_mirror.go` |
| Network Segmentation: API validations | NetworkSegmentation | 0 | `e2e/network_segmentation_api_validations.go` |
| Network Segmentation: Default network multus annotation | NetworkSegmentation | 1 | `e2e/network_segmentation_default_network_annotation.go` |
| Network Segmentation: Egress Firewall | NetworkSegmentation | 6 | `e2e/egress_firewall.go` |
| Network Segmentation: Localnet | NetworkSegmentation | 2 | `e2e/network_segmentation_localnet.go` |
| Network Segmentation: Network Policies | NetworkSegmentation | 0 | `e2e/network_segmentation_policy.go` |
| Network Segmentation: Preconfigured Layer2 UDN | NetworkSegmentation | 0 | `e2e/network_segmentation_preconfigured_layer2.go` |
| Network Segmentation: services | NetworkSegmentation | 0 | `e2e/network_segmentation_services.go` |
| Node IP and MAC address migration | NodeIPMACMigration | 0 | `e2e/node_ip_mac_migration.go` |
| Node Shutdown and Startup | - | 1 | `e2e/node_shutdown_startup.go` |
| OVS CPU affinity pinning | OVSCPUPin | 1 | `e2e/ovspinning.go` |
| Of type | - | 3 | `e2e/route_advertisements.go` |
| Pod to external server PMTUD | - | 6 | `e2e/pod.go` |
| Pod to pod TCP with low MTU | - | 6 | `e2e/pod.go` |
| Service Hairpin SNAT | Service | 19 | `e2e/service.go` |
| Services | Service | 19 | `e2e/service.go` |
| Status manager validation | EgressFirewall | 2 | `e2e/status_manager.go` |
| Unidling | Unidle | 10 | `e2e/unidling.go` |
| When a pod runs on the tested network | - | 3 | `e2e/route_advertisements.go` |
| When other pod runs on the tested network | - | 3 | `e2e/route_advertisements.go` |
| When the tested network is of type | - | 3 | `e2e/route_advertisements.go` |
| When there is other network | - | 3 | `e2e/route_advertisements.go` |
| [OVN network] Using different methods to disable a node's availability for egress | - | 14 | `e2e/egressip.go` |
| blocking ICMP needs frag | - | 6 | `e2e/pod.go` |
| created using | - | 17 | `e2e/network_segmentation.go` |
| created using | - | 17 | `e2e/network_segmentation.go` |
| created using | - | 0 | `e2e/network_segmentation_endpointslices_mirror.go` |
| created using | - | 0 | `e2e/network_segmentation_endpointslices_mirror.go` |
| e2e EgressQoS validation | EgressQos | 1 | `e2e/egressqos.go` |
| e2e NetworkQoS validation | NetworkQos | 0 | `e2e/networkqos.go` |
| e2e br-int flow monitoring export validation | - | 18 | `e2e/e2e.go` |
| e2e control plane | - | 18 | `e2e/e2e.go` |
| e2e delete databases | - | 18 | `e2e/e2e.go` |
| e2e egress IP validation | EgressIP | 14 | `e2e/egressip.go` |
| e2e ingress gateway traffic validation | - | 3 | `e2e/external_gateways.go` |
| e2e ingress to host-networked pods traffic validation | - | 18 | `e2e/e2e.go` |
| e2e ingress traffic validation | - | 18 | `e2e/e2e.go` |
| e2e multiple external gateway stale conntrack entry deletion validation | - | 3 | `e2e/external_gateways.go` |
| e2e multiple external gateway stale conntrack entry deletion validation | - | 3 | `e2e/external_gateways.go` |
| e2e multiple external gateway stale conntrack entry deletion validation | - | 3 | `e2e/external_gateways.go` |
| e2e multiple external gateway validation | - | 3 | `e2e/external_gateways.go` |
| e2e multiple external gateway validation | - | 3 | `e2e/external_gateways.go` |
| e2e multiple external gateway validation | - | 3 | `e2e/external_gateways.go` |
| e2e multiple external gateway validation | - | 3 | `e2e/external_gateways.go` |
| e2e network policy hairpinning validation | - | 18 | `e2e/e2e.go` |
| e2e non-vxlan external gateway and update validation | - | 3 | `e2e/external_gateways.go` |
| e2e non-vxlan external gateway through a dynamic hop | - | 3 | `e2e/external_gateways.go` |
| e2e non-vxlan external gateway through a gateway pod | - | 3 | `e2e/external_gateways.go` |
| e2e non-vxlan external gateway through a gateway pod | - | 3 | `e2e/external_gateways.go` |
| e2e non-vxlan external gateway through a gateway pod | - | 3 | `e2e/external_gateways.go` |
| e2e non-vxlan external gateway through an annotated gateway pod | - | 3 | `e2e/external_gateways.go` |
| test e2e inter-node connectivity between worker nodes | - | 18 | `e2e/e2e.go` |
| test e2e pod connectivity to host addresses | - | 18 | `e2e/e2e.go` |
| test node readiness according to its defaults interface MTU size | - | 18 | `e2e/e2e.go` |

---

## Feature Coverage Matrix

| Feature | Suites | Test Cases |
|---------|--------|------------|
| AdminNetworkPolicy | 1 | 23 |
| BaselineNetworkPolicy | 1 | 23 |
| DisablePacketMTUCheck | 1 | 1 |
| EVPN | 1 | 0 |
| EgressFirewall | 2 | 25 |
| EgressIP | 1 | 14 |
| EgressQos | 1 | 1 |
| EgressService | 1 | 0 |
| ExternalGateway | 1 | 3 |
| Interconnect | 1 | 1 |
| MultiHoming | 1 | 10 |
| Multicast | 1 | 2 |
| NetworkConnect | 3 | 38 |
| NetworkPolicy | 1 | 23 |
| NetworkQos | 1 | 0 |
| NetworkSegmentation | 9 | 26 |
| NodeIPMACMigration | 1 | 0 |
| OVSCPUPin | 1 | 1 |
| RouteAdvertisements | 5 | 12 |
| Service | 3 | 57 |
| Unidle | 1 | 10 |
| VirtualMachineSupport | 1 | 9 |

---

## Document Control

| Version | Date | Generator | Changes |
|---------|------|-----------|---------|
| 1.0 | 2026-04-28 | generate-e2e-catalog.py | Initial catalog (Week 15) |
