# C3: OVN Controller Component Diagram

> **Level**: Component (C3)
> **Last Updated**: 2026-04-16
> **Parent Container**: ovnkube-controller (zone controller, per-node)
> **Description**: Internal structure of the ovnkube-controller container running on each node

---

## Overview

The **ovnkube-controller** (zone controller) runs on every node and manages the zone-specific network topology, policies, and services. This diagram shows its internal components (controllers, managers, handlers) and their responsibilities.

**Key Characteristics**:
- Runs 1 instance per node (part of ovnkube-node pod)
- Manages **local** OVN NBDB (no remote database access)
- Processes zone-relevant K8s objects (local pods + cluster-wide policies/services)
- Handles CNI ADD/DEL requests for pod network setup

---

## Component Diagram

```mermaid
graph TB
    subgraph "ovnkube-controller Container (Per-Node/Zone)"
        direction TB

        subgraph "Core Infrastructure"
            WatchFactory[Watch Factory<br/>👁️ K8s API Event Listeners<br/>Pods, Services, Policies, Nodes]
            NBDBClient[NBDB Client<br/>💾 Local OVN NB Database Access<br/>libovsdb]
            SBDBClient[SBDB Client<br/>💾 Local OVN SB Database Access<br/>libovsdb]
            CNIServer[CNI Server<br/>🔌 CNI ADD/DEL Handler<br/>Unix socket]
            Recorder[Event Recorder<br/>📢 K8s Events]
        end

        subgraph "Network Topology"
            TopologyMgr[Default Network Controller<br/>🏗️ Zone Topology<br/>Logical switches, routers]
            LogicalSwitchMgr[Logical Switch Manager<br/>🔀 Per-switch subnets<br/>Pod IP allocators]
            GatewayTopologyFactory[Gateway Manager and<br/>Gateway Topology Factory<br/>🚪 Gateway router, cluster router,<br/>join switch setup]
            IPAM[Subnet IP Allocator<br/>📋 Pod IP Allocation<br/>From node subnet]
        end

        subgraph "Pod & Endpoint Management"
            PodController[Pod Controller<br/>📦 Pod Network Setup<br/>LSP creation, IP assignment]
            MulticastController[Multicast Support<br/>📡 Multicast ACLs and<br/>IGMP snooping settings]
        end

        subgraph "Service & Load Balancing"
            SvcController[Services Controller<br/>⚖️ Service Load Balancing<br/>OVN Load_Balancer]
            UnidlingController[Unidling Controller<br/>⏰ Idle Service Scaling]
        end

        subgraph "Policy Enforcement"
            ANPController[Admin Network Policy Controller<br/>🛡️ ANP/BANP Enforcement<br/>Cluster-wide policies]
            NetworkPolicyController[Network Policy Controller<br/>🔒 Namespace NetworkPolicy<br/>ACL programming]
            EgressFirewallController[Egress Firewall Controller<br/>🚫 Namespace Egress Filtering<br/>ACL for egress]
        end

        subgraph "Egress Traffic Management"
            EgressIPZoneController[EgressIP Zone Controller<br/>🔀 EgressIP Local Configuration<br/>Reroute policies, SNATs]
            EgressServiceController[EgressService Zone Controller<br/>🎯 EgressService Local Rules<br/>Source IP control]
            EgressQoSController[EgressQoS Controller<br/>⏱️ DSCP Marking]
            NetworkQoSController[NetworkQoS Controller<br/>⏱️ DSCP Marking<br/>Traffic shaping]
        end

        subgraph "Multi-Network Support"
            UDNController[UDN Zone Controller<br/>🔧 Secondary Network Topology]
            NetworkConnectController[Network Connect Controller<br/>🔗 Inter-UDN Connectivity]
            UDNServicesController[UDN Enabled Services Controller<br/>📡 Multi-network LBs]
        end

        subgraph "Routing & External Connectivity"
            APBRouteController[APB Route Zone Controller<br/>🗺️ Policy-Based Routing<br/>Admin Policy Based Routes]
            ZoneICHandler[Zone Interconnect Handler<br/>🌐 Inter-Zone Connectivity<br/>Transit switch management]
            ZoneChassisHandler[Zone Chassis Handler<br/>🖥️ Chassis Registration<br/>SBDB chassis entries]
            RouteImport[Route Import Controller<br/>🗺️ BGP routes from host VRF<br/>to gateway router]
        end

        subgraph "Utilities & Helpers"
            DNSNameResolver[DNS Name Resolver Consumer<br/>🌐 DNS IP Resolution<br/>For egress firewall]
            AddressSetFactory[Address Set Factory<br/>📇 IP Set Management<br/>For policy matching]
            RetryFramework[Retry Framework<br/>🔁 Failed Operation Retry<br/>EgressIP, Nodes, Pods]
            ExternalIDsSyncer[External IDs Syncer<br/>🔗 NAT, LRP sync<br/>Annotation to OVN]
        end
    end

    subgraph "External Systems"
        K8sAPI[Kubernetes API Server]
        LocalNBDB[(Local OVN NBDB<br/>Standalone)]
        LocalSBDB[(Local OVN SBDB<br/>Standalone)]
        Kubelet[Kubelet<br/>CNI requests]
    end

    %% Watch Factory interactions
    WatchFactory -.->|Watch Pods,<br/>Services,<br/>NetworkPolicies| K8sAPI
    WatchFactory -->|Pod Events| PodController
    WatchFactory -->|Service Events| SvcController
    WatchFactory -->|NetworkPolicy Events| NetworkPolicyController
    WatchFactory -->|Node Events| TopologyMgr
    WatchFactory -->|EgressIP Events| EgressIPZoneController
    WatchFactory -->|EgressFirewall Events| EgressFirewallController
    WatchFactory -->|ANP Events| ANPController

    %% CNI Server
    Kubelet -->|CNI ADD/DEL| CNIServer
    CNIServer -->|Allocate IP| IPAM
    CNIServer -->|Create LSP| PodController
    CNIServer -->|Setup interface| PodController

    %% NBDB Client interactions
    TopologyMgr -->|Create LS, LR| NBDBClient
    LogicalSwitchMgr -->|Create LSP| NBDBClient
    SvcController -->|Create Load_Balancer| NBDBClient
    NetworkPolicyController -->|Create ACL| NBDBClient
    EgressFirewallController -->|Create ACL| NBDBClient
    ANPController -->|Create ACL| NBDBClient
    EgressIPZoneController -->|Create LRP, NAT| NBDBClient
    EgressQoSController -->|Create QoS| NBDBClient
    NetworkQoSController -->|Create QoS| NBDBClient
    RouteImport -->|Create static routes| NBDBClient
    GatewayTopologyFactory -->|Create Gateway LR| NBDBClient
    ZoneICHandler -->|Create Transit LS| NBDBClient

    NBDBClient <-->|OVSDB protocol| LocalNBDB

    %% SBDB Client interactions
    ZoneChassisHandler -->|Register Chassis| SBDBClient
    SBDBClient <-->|OVSDB protocol| LocalSBDB

    %% Address Sets
    NetworkPolicyController -.->|Use| AddressSetFactory
    EgressFirewallController -.->|Use| AddressSetFactory
    ANPController -.->|Use| AddressSetFactory
    AddressSetFactory -->|Create Address_Set| NBDBClient

    %% DNS Resolver
    EgressFirewallController -.->|Query DNS IPs| DNSNameResolver
    DNSNameResolver -.->|Watch DNSNameResolver CRD| WatchFactory

    %% Retry Framework
    EgressIPZoneController -.->|Retry failed ops| RetryFramework
    PodController -.->|Retry failed ops| RetryFramework
    TopologyMgr -.->|Retry failed ops| RetryFramework

    %% External IDs Syncer
    EgressIPZoneController -.->|Sync NAT external IDs| ExternalIDsSyncer
    ExternalIDsSyncer -->|Update NAT| NBDBClient

    %% Inter-controller coordination
    SvcController -.->|Service endpoints| PodController
    EgressIPZoneController -.->|Egress pod matching| PodController
    EgressQoSController -.->|Pod DSCP marking| PodController
    NetworkConnectController -.->|UDN routing| UDNController

    %% Event Recorder
    PodController -.->|Post events| Recorder
    EgressIPZoneController -.->|Post events| Recorder
    Recorder -->|Create events| K8sAPI

    %% Styling
    classDef core fill:#E8F4F8,stroke:#4A90E2,stroke-width:3px,color:#000
    classDef topology fill:#FFF4E6,stroke:#F39C12,stroke-width:2px,color:#000
    classDef policy fill:#FADBD8,stroke:#E74C3C,stroke-width:2px,color:#000
    classDef service fill:#E8F8F5,stroke:#27AE60,stroke-width:2px,color:#000
    classDef external fill:#D6EAF8,stroke:#2874A6,stroke-width:2px,color:#000
    classDef util fill:#F4ECF7,stroke:#8E44AD,stroke-width:2px,color:#000

    class WatchFactory,NBDBClient,SBDBClient,CNIServer,Recorder core
    class TopologyMgr,LogicalSwitchMgr,GatewayTopologyFactory,IPAM topology
    class ANPController,NetworkPolicyController,EgressFirewallController policy
    class SvcController,UnidlingController,PodController,MulticastController service
    class K8sAPI,LocalNBDB,LocalSBDB,Kubelet external
    class DNSNameResolver,AddressSetFactory,RetryFramework,ExternalIDsSyncer,ZoneICHandler,ZoneChassisHandler util
```

---

## Components

### Core Infrastructure

#### Watch Factory

**Purpose**: Listen to Kubernetes API events for zone-relevant resources

**Watched Resources**:
- **Pods**: All pods (zone processes all for NetworkPolicy, only local for LSP creation)
- **Services**: All services (cluster-wide load balancing)
- **Endpoints/EndpointSlices**: Service backend endpoints
- **NetworkPolicies**: All NetworkPolicies
- **Nodes**: All nodes (for inter-node connectivity)
- **Namespaces**: For network policy namespaces
- **CRDs**:
  - EgressIP (zone-specific assignment)
  - EgressFirewall (namespace egress rules)
  - EgressQoS (DSCP marking)
  - EgressService (zone-specific configuration)
  - AdminNetworkPolicy/BaselineAdminNetworkPolicy
  - UserDefinedNetwork (secondary networks)
  - ClusterNetworkConnect (UDN interconnection)
  - DNSNameResolver (DNS IP resolution)
  - AdminPolicyBasedExternalRoute

**Code**: `go-controller/pkg/factory/factory.go`

---

#### NBDB Client

**Purpose**: Access local OVN Northbound Database via OVSDB protocol

**Connection**:
- Target: Local NBDB (standalone, same node)
- Protocol: OVSDB (libovsdb library)
- Port: 6641 (local socket)

**Operations**:
- Create/Update/Delete: Logical_Switch, Logical_Router, Logical_Switch_Port, Logical_Router_Port
- Create/Update/Delete: Load_Balancer, ACL, Address_Set, QoS, Port_Group
- Query: Existing topology for reconciliation

**Code**: client setup in `go-controller/pkg/libovsdb/libovsdb.go` (`NewNBClient()`); table operations in `go-controller/pkg/libovsdb/ops/` (for example `switch.go`, `router.go`, `loadbalancer.go`, `acl.go`); generated models in `go-controller/pkg/nbdb/`

---

#### SBDB Client

**Purpose**: Access local OVN Southbound Database for chassis registration

**Connection**:
- Target: Local SBDB (standalone, same node)
- Protocol: OVSDB (libovsdb library)
- Port: 6642 (local socket)

**Operations**:
- Create/Update: Chassis (local node registration)
- Query: Port_Binding, Chassis

**Code**: client setup in `go-controller/pkg/libovsdb/libovsdb.go` (`NewSBClient()`); chassis operations in `go-controller/pkg/libovsdb/ops/chassis.go`; generated models in `go-controller/pkg/sbdb/`

---

#### CNI Server

**Purpose**: Handle CNI ADD/DEL/CHECK requests from kubelet

**Interface**:
- Unix socket: `/run/ovn-kubernetes/cni/ovn-cni-server.sock`
- Protocol: CNI 1.0.0 spec

**Operations**:
- **CNI ADD**: Allocate IP, create LSP, setup pod interface
- **CNI DEL**: Remove LSP, release IP
- **CNI CHECK**: Verify pod network health

**Code**: `go-controller/pkg/cni/cniserver.go` (request handling in `go-controller/pkg/cni/cni.go`, interface setup in `go-controller/pkg/cni/helper_linux.go`). The CNI server is started by ovnkube-node, not by the ovnkube-controller code under `go-controller/pkg/ovn/`; see [C3: Node](node.md). The zone controller's part of pod setup is creating the Logical_Switch_Port and writing the pod annotation that the CNI server waits for.

---

### Network Topology

#### Topology (Default Network Controller)

**Purpose**: Create and manage OVN logical topology for the zone. There is no separate topology manager type; the default network controller builds the topology itself.

**Responsibilities**:
1. **Node Switch Creation**:
   - Creates Logical_Switch per node
   - Name: `<node-name>`
   - Subnet: Allocated by cluster-manager

2. **Gateway Router Creation**:
   - Creates Logical_Router for node gateway
   - Name: `GR_<node-name>`
   - Connects node switch to cluster router

3. **Cluster Router**:
   - Participates in cluster-wide distributed router
   - Name: `ovn_cluster_router`

4. **Join Switch**:
   - Connects gateway routers to the cluster router
   - Name: `join` (one per network)

**Code**: `go-controller/pkg/ovn/master.go` (`SetupMaster()`, `addNode()`, `syncNodes()`), with the router and join switch constructors in `go-controller/pkg/ovn/topology/topologyfactory.go`

---

#### Logical Switch Manager

**Purpose**: Track the subnets of each logical switch and allocate pod IPs from them

**Responsibilities**:
- Register each logical switch with its subnets
- Allocate and release pod IPs per switch (wraps the subnet allocator)
- Keep reserved subnets out of pod allocation

**Code**: `go-controller/pkg/ovn/logical_switch_manager/`

---

#### Gateway Manager and Gateway Topology Factory

**Purpose**: Configure gateway router topology

- `GatewayTopologyFactory` builds the cluster router, transit router and join switch (`NewClusterRouter()`, `NewTransitRouter()`, `NewJoinSwitch()`).
- `GatewayManager` creates and maintains the per-node gateway router `GR_<node-name>`, its ports, static routes and NAT.

**Gateway modes**: both shared and local gateway mode use one gateway router per node. The mode changes how egress traffic leaves the node (through the OVN gateway router and the external bridge, or through the management port and the host stack); see [Gateway Modes](../../gateway-modes.md).

**Code**: `go-controller/pkg/ovn/topology/topologyfactory.go` (`GatewayTopologyFactory`) and `go-controller/pkg/ovn/gateway.go` (`GatewayManager`)

---

#### IPAM Allocator

**Purpose**: Allocate pod IPs from node subnet

**Strategy**:
- Node subnet allocated by cluster-manager (e.g., 10.244.1.0/24)
- Zone controller allocates individual IPs (e.g., 10.244.1.5)
- Bitmap tracking of used IPs
- Automatic release on pod deletion

**Code**: `BaseNetworkController.allocatePodIPs()` in `go-controller/pkg/ovn/base_network_controller_pods.go`, backed by `go-controller/pkg/ovn/logical_switch_manager/` and the subnet allocator in `go-controller/pkg/allocator/ip/subnet/`

---

### Pod & Endpoint Management

#### Pod Controller

**Purpose**: Set up pod network interfaces

**Pod add** (driven by the Pod watch, not by a CNI request):
1. Allocate IPs from the node switch subnet
2. Create the Logical_Switch_Port in NBDB and set its addresses (MAC, IP)
3. Write the `k8s.ovn.org/pod-networks` annotation on the pod

The CNI server in ovnkube-node waits for that annotation, then creates the veth pair, adds the host end to `br-int` and configures the pod network namespace.

**Pod delete**:
1. Remove LSP from NBDB
2. Release IP to the allocator

**Code**: `go-controller/pkg/ovn/pods.go` and `go-controller/pkg/ovn/base_network_controller_pods.go` (`addLogicalPortToNetwork()`)

---

#### Multicast Support

**Purpose**: Handle multicast traffic (IGMP/MLD)

**Responsibilities**:
- Enable multicast snooping on logical switches and relay on the cluster router (if configured)
- Program default-deny multicast ACLs and per-namespace allow ACLs for namespaces that opt in

This is a set of `BaseNetworkController` methods rather than a standalone controller.

**Feature Flag**: `EnableMulticast`

**Code**: `go-controller/pkg/ovn/base_network_controller_multicast.go`

---

### Service & Load Balancing

#### Services Controller

**Purpose**: Implement Kubernetes Services as OVN Load_Balancers

**Responsibilities**:
1. **Load_Balancer Creation**:
   - Creates OVN Load_Balancer for each Service
   - Maps ClusterIP → Endpoints (pod IPs)
   - Supports TCP, UDP, SCTP protocols

2. **Load Balancing Types**:
   - ClusterIP: Cluster-internal VIP
   - NodePort: Node IP + port
   - LoadBalancer: External IP (via cloud provider)
   - ExternalIPs: User-defined external IPs

3. **Load_Balancer_Group Association**:
   - Associates Load_Balancer with switches and routers
   - Cluster-wide load balancer groups
   - Per-node switch load balancer groups

4. **Session Affinity**:
   - Implements ClientIP session affinity via OVN

**Code**: `go-controller/pkg/ovn/controller/services/`

**NBDB Objects**:
- Load_Balancer (per Service)
- Load_Balancer_Group (cluster-wide, per-switch, per-router)

---

#### Unidling Controller

**Purpose**: Scale idle services from 0 → N replicas on traffic

**Responsibilities**:
1. Watch for empty Load_Balancers (services with 0 endpoints)
2. Install flows to detect traffic to idle services
3. Trigger service scaling via UnidledAt annotation
4. Remove flows when service has endpoints

**Feature Flag**: `OVNEmptyLbEvents`

**Code**: `go-controller/pkg/ovn/controller/unidling/`

---

### Policy Enforcement

#### Admin Network Policy Controller

**Purpose**: Enforce cluster-wide AdminNetworkPolicy (ANP) and BaselineAdminNetworkPolicy (BANP)

**Responsibilities**:
1. **ANP/BANP Creation**:
   - Creates ACLs in NBDB for admin policies
   - Priority: ANP (1000-4999) > NetworkPolicy (> 5000) > BANP (10000+)

2. **Subject Selection**:
   - Matches pods via namespaceSelector + podSelector
   - Creates Address_Sets for matched pods

3. **Rule Actions**:
   - Allow, Deny, Pass

4. **Port_Group Association**:
   - Uses Port_Groups for efficient ACL application

**Code**: `go-controller/pkg/ovn/controller/admin_network_policy/`

**NBDB Objects**:
- ACL (per ANP/BANP rule)
- Port_Group (per subject)
- Address_Set (for peer selection)

---

#### Network Policy Controller

**Purpose**: Enforce namespace-scoped Kubernetes NetworkPolicy

**Responsibilities**:
1. **NetworkPolicy Translation**:
   - Creates ACLs in NBDB for each policy
   - Ingress rules: Control pod inbound traffic
   - Egress rules: Control pod outbound traffic

2. **Pod Selection**:
   - Matches pods via podSelector
   - Creates Address_Sets for matched pods and peers

3. **ACL Priority**:
   - Higher priority than BANP (5000-9999)
   - Lower priority than ANP

4. **Default Deny**:
   - Implicit deny if NetworkPolicy exists but no rules match

**Code**: `go-controller/pkg/ovn/base_network_controller_policy.go` (policy logic) and `go-controller/pkg/ovn/default_network_controller_policy.go` (`WatchNetworkPolicy()`)

**NBDB Objects**:
- ACL (per NetworkPolicy rule)
- Address_Set (for pod/peer IPs)
- Port_Group (for policy subjects)

---

#### Egress Firewall Controller

**Purpose**: Enforce namespace-scoped EgressFirewall rules

**Responsibilities**:
1. **EgressFirewall Creation**:
   - Creates ACLs for egress traffic from namespace pods
   - Rules specify allowed/denied destinations (CIDR or DNS)

2. **DNS Name Resolution**:
   - Consumes DNSNameResolver CRDs created by cluster-manager
   - Resolves DNS names to IPs
   - Updates ACLs when IPs change

3. **Rule Types**:
   - Allow to CIDR
   - Deny to CIDR
   - Allow to DNS name
   - Deny to DNS name

4. **ACL Direction**:
   - Egress ACLs on namespace pods

**Code**: `go-controller/pkg/ovn/controller/egressfirewall/`

**NBDB Objects**:
- ACL (per EgressFirewall rule)
- Address_Set (for DNS-resolved IPs)

---

### Egress Traffic Management

#### EgressIP Zone Controller

**Purpose**: Configure local EgressIP routing and SNAT

**Responsibilities**:
1. **Read EgressIP Assignments**:
   - Cluster-manager assigns EgressIPs to nodes
   - Zone controller reads assignments from EgressIP status

2. **Local Configuration** (if this node is assigned):
   - Create Logical_Router_Policy for traffic rerouting
   - Create NAT rules for SNAT to EgressIP

3. **Pod Matching**:
   - Matches pods in namespaces via namespaceSelector
   - Reroutes matched pod traffic to EgressIP node

4. **High Availability**:
   - Multiple nodes can host same EgressIP
   - Active-backup failover

**Code**: `go-controller/pkg/ovn/egressip.go` (`EgressIPController`)

**NBDB Objects**:
- Logical_Router_Policy (reroute to EgressIP node)
- NAT (SNAT to EgressIP)

---

#### EgressService Zone Controller

**Purpose**: Configure local EgressService source IP control

**Responsibilities**:
1. **Read EgressService Assignments**:
   - Cluster-manager assigns EgressService to nodes
   - Zone controller reads assignments from EgressService status

2. **Local Configuration** (if this node hosts service pods):
   - Create Logical_Router_Policy for source IP override
   - SNAT traffic from service pods to configured IP

3. **Node Selection**:
   - Only nodes matching nodeSelector can host service pods

**Code**: `go-controller/pkg/ovn/controller/egressservice/`

**NBDB Objects**:
- Logical_Router_Policy (source IP override)
- NAT (SNAT to EgressService IP)

---

#### EgressQoS Controller

**Purpose**: Mark egress traffic with DSCP values

**Responsibilities**:
1. **EgressQoS Rules**:
   - Matches pods via podSelector
   - Marks egress traffic with DSCP value

2. **QoS Application**:
   - Uses OVN QoS objects attached to node logical switches

**Code**: `go-controller/pkg/ovn/egressqos.go`

**NBDB Objects**:
- QoS (DSCP marking)

---

#### NetworkQoS Controller

**Purpose**: Implement the NetworkQoS CRD (DSCP marking and traffic shaping)

**Code**: `go-controller/pkg/ovn/controller/network_qos/`

**NBDB Objects**:
- QoS (DSCP marking, rate and burst limits)

---

### Multi-Network Support

#### UDN Zone Controller

**Purpose**: Manage secondary UserDefinedNetwork topology in this zone

**Responsibilities**:
- Create secondary network logical topology (switches, routers)
- Allocate IPs from UDN subnet
- Handle pod attachment to secondary networks
- Similar to default network controller but for UDNs

**Code**: `go-controller/pkg/ovn/layer3_user_defined_network_controller.go`, `go-controller/pkg/ovn/layer2_user_defined_network_controller.go`, `go-controller/pkg/ovn/localnet_user_defined_network_controller.go`, sharing `go-controller/pkg/ovn/base_network_controller_user_defined.go`

---

#### Network Connect Controller

**Purpose**: Configure inter-UDN connectivity

**Responsibilities**:
- Read ClusterNetworkConnect CRDs
- Create routing between UDNs
- Configure transit logical routers

**Code**: `go-controller/pkg/ovn/controller/networkconnect/`

---

#### UDN Enabled Services Controller

**Purpose**: Enable Services to work across multiple networks

**Responsibilities**:
- Create Load_Balancers for Services in UDNs
- Handle cross-network service discovery

**Code**: `go-controller/pkg/ovn/controller/udnenabledsvc/`

---

### Routing & External Connectivity

#### APB Route Zone Controller

**Purpose**: Implement Admin Policy Based Routes (policy-based routing)

**Responsibilities**:
1. **APBRoute CRD Processing**:
   - Reads AdminPolicyBasedExternalRoute CRDs
   - Matches pods via namespaceSelector + podSelector

2. **Routing Policy Creation**:
   - Creates Logical_Router_Policy for matched traffic
   - Routes to external gateways or next hops

3. **Static Routes**:
   - Configures static routes for external connectivity

**Code**: `go-controller/pkg/ovn/controller/apbroute/`

**NBDB Objects**:
- Logical_Router_Policy (policy-based routing)
- Logical_Router_Static_Route

---

#### Zone Interconnect Handler

**Purpose**: Manage inter-zone connectivity via OVN Interconnect

**Responsibilities**:
1. **Transit Switch Creation**:
   - Creates the transit Logical_Switch (`transit_switch`) in the local NBDB
   - Connects this zone to other zones

2. **Local and Remote Nodes**:
   - `AddLocalZoneNode()` connects the cluster router to the transit switch
   - `AddRemoteZoneNode()` creates a remote transit switch port for a node in another zone, using the node annotations written by cluster-manager

3. **Static Routes**:
   - Adds static routes on the cluster router for each remote node's subnets, with the remote node's transit switch port IP as next hop

**Code**: `go-controller/pkg/ovn/zone_interconnect/zone_ic_handler.go` (`ZoneInterconnectHandler`)

**NBDB Objects**:
- Logical_Switch (transit switch) and its Logical_Switch_Ports
- Logical_Router_Port (cluster router port to the transit switch)
- Logical_Router_Static_Route (routes to remote node subnets)

**Note**: ovn-kubernetes replaces `ovn-ic` daemon functionality

---

#### Zone Chassis Handler

**Purpose**: Maintain SBDB Chassis entries for nodes, in particular remote-zone nodes

**Responsibilities**:
1. **Remote Chassis Creation**:
   - `AddRemoteZoneNode()` creates a Chassis entry (marked remote) in the local SBDB for each node in another zone
   - Hostname, encap IP, encap type (GENEVE)

2. **Local Chassis**:
   - `AddLocalZoneNode()` creates or updates the local node's chassis record as a non-remote chassis

**Code**: `go-controller/pkg/ovn/zone_interconnect/chassis_handler.go`

**SBDB Objects**:
- Chassis (local node)
- Encap (GENEVE tunnel configuration)

---

### Utilities & Helpers

#### Route Import Controller

**Purpose**: Continuously reconcile BGP routes from each network's host VRF into that network's gateway router

**Code**: `go-controller/pkg/ovn/routeimport/`

---

#### DNS Name Resolver Consumer

**Purpose**: Consume DNSNameResolver CRDs for EgressFirewall DNS rules

**Responsibilities**:
- Watch DNSNameResolver CRDs created by cluster-manager
- Extract resolved IPs for DNS names
- Provide IPs to EgressFirewall controller

**Code**: `go-controller/pkg/ovn/dns_name_resolver/`

---

#### Address Set Factory

**Purpose**: Create and manage OVN Address_Sets for policy matching

**Responsibilities**:
- Create Address_Set for pod IPs
- Update Address_Set on pod changes
- Used by NetworkPolicy, EgressFirewall, ANP controllers

**Code**: `go-controller/pkg/ovn/address_set/`

**NBDB Objects**:
- Address_Set (IP lists for policies)

---

#### Retry Framework

**Purpose**: Retry failed operations

**Retry Types**:
- Egress IP operations
- Egress IP Namespace operations
- Egress IP Pod operations
- Egress Node operations
- General pod operations
- Node operations

**Strategy**:
- Exponential backoff
- Maximum retry attempts
- Periodic reconciliation

**Code**: `go-controller/pkg/retry/`

---

#### External IDs Syncer

**Purpose**: Sync annotations to OVN external_ids

**Synced Objects**:
- NAT (EgressIP, EgressService)
- Logical_Router_Policy (APBRoute)

**Purpose**: Enable correlation between K8s objects and OVN objects

**Code**: `go-controller/pkg/ovn/external_ids_syncer/`

---

## Data Flows

### Pod Creation Flow (CNI ADD)

```mermaid
sequenceDiagram
    participant Kubelet
    participant CNI as CNI Server
    participant IPAM
    participant PodCtrl as Pod Controller
    participant NBDB as Local NBDB
    participant OVS

    Note over PodCtrl: Pod ADDED event from the Watch Factory
    PodCtrl->>IPAM: Allocate IP from node subnet
    IPAM-->>PodCtrl: IP allocated (e.g., 10.244.1.5)
    PodCtrl->>NBDB: Create Logical_Switch_Port<br/>(name: pod-namespace_pod-name)
    PodCtrl->>NBDB: Set LSP addresses<br/>(MAC, IP)
    PodCtrl->>PodCtrl: Write pod-networks annotation

    Kubelet->>CNI: CNI ADD (pod namespace/name)
    CNI->>CNI: Wait for pod-networks annotation
    CNI->>CNI: Create veth pair<br/>(pod-side, ovs-side)
    CNI->>OVS: Add ovs-side to br-int<br/>(iface-id: pod-namespace_pod-name)
    CNI->>CNI: Configure pod netns<br/>(IP, routes, gateway)

    CNI-->>Kubelet: Return IP, gateway, routes
```

---

### NetworkPolicy Enforcement Flow

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant NPCtrl as NetworkPolicy Controller
    participant ASFactory as Address Set Factory
    participant NBDB as Local NBDB

    K8s->>WF: NetworkPolicy Created
    WF->>NPCtrl: NetworkPolicy event

    NPCtrl->>NPCtrl: Parse policy<br/>(podSelector, ingress/egress rules)
    NPCtrl->>ASFactory: Create Address_Set for matched pods
    ASFactory->>NBDB: Create Address_Set

    NPCtrl->>NBDB: Create ACLs for ingress rules<br/>(direction: to-lport)
    NPCtrl->>NBDB: Create ACLs for egress rules<br/>(direction: from-lport)
    NPCtrl->>NBDB: Create Port_Group for policy subject
    NPCtrl->>NBDB: Associate ACLs with Port_Group

    Note over NBDB: northd translates ACLs to flows
    Note over OVS: ovn-controller programs flows
```

---

### Service Load Balancing Flow

```mermaid
sequenceDiagram
    participant K8s as Kubernetes API
    participant WF as Watch Factory
    participant SvcCtrl as Services Controller
    participant NBDB as Local NBDB

    K8s->>WF: Service Created
    WF->>SvcCtrl: Service event

    SvcCtrl->>SvcCtrl: Determine ClusterIP, ports
    SvcCtrl->>NBDB: Create Load_Balancer<br/>(VIP:port → [])

    K8s->>WF: EndpointSlice Created
    WF->>SvcCtrl: Endpoints available

    SvcCtrl->>SvcCtrl: Collect endpoint IPs
    SvcCtrl->>NBDB: Update Load_Balancer<br/>(VIP:port → [ep1:port, ep2:port])

    SvcCtrl->>NBDB: Associate Load_Balancer<br/>with Load_Balancer_Group

    Note over NBDB: northd translates to flows
    Note over OVS: ovn-controller programs load balancing
```

---

## Scaling & Performance

### Resource Requirements

- **CPU**: 200m-1 core (depends on local pod count and policy count)
- **Memory**: 512Mi-2Gi (depends on local topology size)
- **Network**: Moderate (watches K8s API, local NBDB access)

### Performance Optimizations

1. **Incremental Updates**:
   - Only process changed objects (not full reconciliation)
   - OVSDB transactions are batched

2. **Address Set Caching**:
   - Reuse Address_Sets across policies
   - Reduces NBDB objects

3. **Local Processing**:
   - Most processing is local (no cluster-wide coordination)
   - Only local NBDB writes (no RAFT commits)

### Bottlenecks

- **Policy Count**: Many NetworkPolicies can create many ACLs
- **Pod Churn**: High pod creation/deletion rate stresses IPAM and LSP allocation
- **Service Endpoint Count**: Large services (100+ endpoints) stress Load_Balancer updates

---

## References

- **Parent**: [C2 Container Diagram](../container.md) - ovnkube-controller container
- **Next Level**: Internal controller logic (Week 5+ deep dive)
- **Code**: `go-controller/pkg/ovn/`
- **Related**:
  - [C3: Cluster Manager](cluster-manager.md) - Cluster-level coordination
  - [C3: Node](node.md) - Node-level components

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial C3 Component - OVN Controller (Interconnect Mode) |

<!-- code-validated: d1130b92a 2026-12-01 -->
