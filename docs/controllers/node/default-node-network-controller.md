# Default Node Network Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Node-Level (ovnkube-node)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: None (always active for default network)

---

## Overview

The **Default Node Network Controller** is the primary node-level controller responsible for configuring local pod networking on each node. It manages the management port, gateway, CNI server, OVS bridge configuration, and coordinates several sub-controllers for node-specific networking tasks.

### Purpose

- **Pod Network Setup**: Handle CNI ADD/DEL requests from kubelet to configure pod networking
- **Management Port**: Create and manage ovn-k8s-mp0 management port for OVN overlay traffic
- **Gateway Configuration**: Initialize and manage gateway (shared or local) for external connectivity
- **OVS Configuration**: Set up Open vSwitch (ovs-vswitchd, ovn-controller) for local data plane
- **Conntrack Management**: Clean up stale UDP conntrack entries when service endpoints are removed
- **Sub-Controller Coordination**: Manage node-level EgressIP, EgressService, and APB Route controllers
- **PMTUD Handling**: Configure Path MTU Discovery blocking for remote nodes

### Key Characteristics

| Property | Value |
|----------|-------|
| **Controller Name** | `default-node-network-controller` |
| **Package** | `go-controller/pkg/node` |
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Node-local (configures local interfaces, OVS, management port) |
| **Sub-Controllers** | EgressIP Node, EgressService Node, APB Route Node |
| **Metrics Port** | Set with `--metrics-bind-address` (no built-in default); `<node IP>:9410` in the helm deployment (`ovnkube.sh ovnkube-controller-with-node` / `ovn-node`); OVN/OVS metrics on `--ovn-metrics-bind-address` (`<node IP>:9476`, `OVN_METRICS_BIND_PORT`) |
| **CNI Socket** | `/var/run/ovn-kubernetes/cni/ovn-cni-server.sock` |

---

## Architecture

### High-Level Design

```mermaid
graph TB
    subgraph "Kubelet"
        KUBELET[Kubelet]
        CNI_SHIM[CNI Shim<br/>ovn-k8s-cni-overlay]
    end

    subgraph "Default Node Network Controller"
        CTRL[Controller Core]
        CNI_SERVER[CNI Server]
        MGMT_PORT[Management Port Controller]
        GW[Gateway Controller]
        SUB_CTRL[Sub-Controllers]
    end

    subgraph "Sub-Controllers"
        EIP_NODE[EgressIP Node Controller]
        ESVC_NODE[EgressService Node Controller]
        APB_NODE[APB Route Node Controller]
        UDN_ISO[UDN Host Isolation Manager]
    end

    subgraph "Local Node Infrastructure"
        OVS[OVS<br/>br-int, br-ex]
        VETH[veth pairs<br/>pod interfaces]
        MGMT_IF[ovn-k8s-mp0<br/>management interface]
        GW_IF[Gateway Interface<br/>physical NIC]
        NFT[nftables rules]
        ROUTES[Routing tables]
    end

    KUBELET -->|CNI ADD/DEL| CNI_SHIM
    CNI_SHIM -->|Unix socket| CNI_SERVER
    CNI_SERVER -->|Create/Delete| VETH
    CNI_SERVER -->|Configure| OVS

    CTRL -->|Manage| MGMT_PORT
    CTRL -->|Manage| GW
    CTRL -->|Coordinate| SUB_CTRL

    MGMT_PORT -->|Create| MGMT_IF
    MGMT_PORT -->|Configure routes| ROUTES
    GW -->|Manage| GW_IF
    GW -->|Configure| OVS
    GW -->|Configure| NFT

    SUB_CTRL -->|Control| EIP_NODE
    SUB_CTRL -->|Control| ESVC_NODE
    SUB_CTRL -->|Control| APB_NODE
    SUB_CTRL -->|Control| UDN_ISO

    EIP_NODE -->|Configure| GW_IF
    ESVC_NODE -->|Configure| NFT
    APB_NODE -->|Configure| ROUTES
    UDN_ISO -->|Configure| NFT

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef infra fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff
    classDef subctrl fill:#AA66CC,stroke:#fff,stroke-width:2px,color:#fff

    class CTRL,CNI_SERVER,MGMT_PORT,GW controller
    class OVS,VETH,MGMT_IF,GW_IF,NFT,ROUTES infra
    class EIP_NODE,ESVC_NODE,APB_NODE,UDN_ISO subctrl
```

### Component Interactions

```mermaid
sequenceDiagram
    participant Kubelet
    participant CNI_Shim as CNI Shim
    participant CNI_Server as CNI Server
    participant CTRL as Controller
    participant MgmtPort as Management Port
    participant GW as Gateway
    participant OVS as OVS/OVN

    Note over CTRL,OVS: Controller Initialization
    CTRL->>CTRL: Init()
    CTRL->>OVS: bootstrapOVSFlows()
    CTRL->>OVS: setupOVNNode() (set external_ids)
    CTRL->>MgmtPort: createNodeManagementPortController()
    MgmtPort->>OVS: Create ovn-k8s-mp0 port
    MgmtPort->>OVS: Configure routes to pod subnet
    CTRL->>GW: initGateway()
    GW->>OVS: Configure br-ex, flows
    GW->>OVS: Setup SNAT/masquerade

    Note over CTRL,OVS: Controller Start
    CTRL->>CTRL: Start()
    CTRL->>MgmtPort: Start()
    CTRL->>GW: Start()
    CTRL->>CNI_Server: Start() (Unix socket)
    CNI_Server-->>CTRL: Listening on socket

    Note over Kubelet,OVS: Pod Creation (CNI ADD)
    Kubelet->>CNI_Shim: CNI ADD (pod netns, ifname)
    CNI_Shim->>CNI_Server: HTTP POST /cni (PodRequest)
    CNI_Server->>CNI_Server: Validate request
    CNI_Server->>OVS: Create veth pair
    CNI_Server->>OVS: Add port to br-int
    CNI_Server->>OVS: Configure pod IPs, routes
    CNI_Server-->>CNI_Shim: CNI Result (IPs, routes, DNS)
    CNI_Shim-->>Kubelet: Success

    Note over Kubelet,OVS: Pod Deletion (CNI DEL)
    Kubelet->>CNI_Shim: CNI DEL (pod netns, ifname)
    CNI_Shim->>CNI_Server: HTTP POST /cni (Delete PodRequest)
    CNI_Server->>OVS: Delete port from br-int
    CNI_Server->>OVS: Delete veth pair
    CNI_Server-->>CNI_Shim: Success
    CNI_Shim-->>Kubelet: Success
```

---

## Reconciliation Logic

The Default Node Network Controller uses a **two-phase initialization** pattern:

```
PHASE 1: Init() - Pre-Start Setup
├─ Configure global forwarding (IPv4/IPv6)
├─ Bootstrap OVS flows (if missing)
├─ Wait for node logical switch creation (by master)
├─ Parse node subnet annotation
├─ Setup OVN node configuration
│  ├─ Set external_ids:ovn-encap-type (geneve)
│  ├─ Set external_ids:ovn-encap-ip (node tunnel IP)
│  ├─ Set external_ids:ovn-remote-probe-interval
│  ├─ Set external_ids:ovn-is-interconn
│  └─ Set flow monitoring targets (NetFlow/SFlow/IPFIX)
├─ Create Management Port Controller
│  ├─ Create ovn-k8s-mp0 interface
│  ├─ Configure routes to pod subnet
│  └─ Export management port annotation
├─ Initialize Gateway (pre-start)
│  ├─ Determine gateway mode (shared/local)
│  ├─ Configure br-ex (if shared gateway)
│  ├─ Setup SNAT/masquerade IPs
│  └─ Initialize OpenFlow manager
├─ Setup UDN Host Isolation (if network segmentation enabled)
└─ Validate VTEP interface MTU

PHASE 2: Start() - Controller Activation
├─ Start Management Port Controller
├─ Start Gateway
│  ├─ Configure gateway flows
│  ├─ Setup SNAT rules
│  ├─ Configure host routes
│  └─ Setup service routes
├─ Start CNI Server (Unix socket)
├─ Write CNI configuration file (/etc/cni/net.d/10-ovn-kubernetes.conf)
├─ Start Sub-Controllers
│  ├─ EgressIP Node Controller (if enabled)
│  ├─ EgressService Node Controller (if enabled)
│  ├─ APB Route Node Controller (if enabled)
│  └─ UDN Host Isolation Manager (if enabled)
├─ Watch EndpointSlices (for conntrack cleanup)
├─ Watch Nodes (for PMTUD rules)
├─ Start EgressIP health check server (if enabled)
└─ Start CNI operation processing
```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Initializing: Controller Created

    Initializing --> BootstrappingOVS: Init()
    BootstrappingOVS --> WaitingForLogicalSwitch: OVS flows bootstrapped
    WaitingForLogicalSwitch --> ConfiguringOVN: Node subnet annotation present
    ConfiguringOVN --> CreatingManagementPort: OVN external_ids set
    CreatingManagementPort --> InitializingGateway: ovn-k8s-mp0 created
    InitializingGateway --> PreStartComplete: Gateway initialized

    PreStartComplete --> Starting: Start()
    Starting --> StartingManagementPort: Start phase 1
    StartingManagementPort --> StartingGateway: Management port started
    StartingGateway --> StartingCNI: Gateway started
    StartingCNI --> StartingSubControllers: CNI server listening
    StartingSubControllers --> WatchingResources: Sub-controllers started
    WatchingResources --> Running: Watches established

    Running --> ProcessingCNIAdd: CNI ADD request
    ProcessingCNIAdd --> Running: Pod interface created

    Running --> ProcessingCNIDel: CNI DEL request
    ProcessingCNIDel --> Running: Pod interface deleted

    Running --> CleaningConntrack: Periodic cleanup (1 minute)
    CleaningConntrack --> Running: Stale entries removed

    Running --> UpdatingPMTUD: Node add/update/delete
    UpdatingPMTUD --> Running: PMTUD rules updated

    Running --> Shutdown: Stop()
    Shutdown --> [*]
```

### Concurrency Model

**Initialization**:
- Sequential (Init → Start)
- Waits for dependencies (node logical switch, OVS readiness)
- Timeout: 300 seconds for logical switch creation

**Runtime**:
- CNI requests: Serial processing (one request at a time via Unix socket)
- Sub-controllers: Run independently with own work queues
- Retry frameworks: Independent retry loops for endpoint slices and nodes

**Cleanup Loops**:
- Conntrack cleanup: Every 60 seconds (periodic goroutine)
- Node PMTUD updates: Event-driven (watch-based)
- Gateway reconciliation: On network configuration changes

---

## Detailed Components

### 1. Management Port Controller

**Purpose**: Creates and manages the `ovn-k8s-mp0` management port interface on each node.

**What is ovn-k8s-mp0?**:
- Virtual interface attached to br-int
- Node's gateway to the OVN overlay network
- Assigned an IP from the node's subnet (e.g., 10.244.0.2/24)
- Used for overlay traffic between node and pods/services

**Creation Process**:
```go
func createNodeManagementPortController(
    ovsClient client.Client,
    node *corev1.Node,
    subnets []*net.IPNet,
    nodeAnnotator kube.Annotator,
    routeManager *routemanager.Controller,
    netInfo util.NetInfo,
) (managementport.Controller, error) {
    netdevName, rep, err := getMgmtPortAndRepName(node)
    if err != nil {
        return nil, err
    }

    if config.OvnKubeNode.MgmtPortDPResourceName == "" && config.IsModeDPUHost() {
        // this is called only when config.OvnKubeNode.MgmtPortDPResourceName is empty and in dpu-host mode:
        // 1. If config.OvnKubeNode.MgmtPortDPResourceName is not empty, management port annotation is taken care
        //    of by node controller manage.
        // 2. In full mode, representor interface is returned by calling getMgmtPortAndRepName(), not from the annotation.
        err := exportManagementPortAnnotation(netdevName, nodeAnnotator)
        if err != nil {
            return nil, err
        }
    }
    return managementport.NewManagementPortController(ovsClient, node, subnets, netdevName, rep, routeManager, netInfo)
}
```

**Configuration**:

1. **Full Mode** (default):
   ```
   ovn-k8s-mp0 (OVS internal port)
   ├─ Type: internal
   ├─ Bridge: br-int
   ├─ MAC: auto-generated
   ├─ IP: <node-subnet-gw-ip> (e.g., 10.244.0.2/24)
   ├─ MTU: config.Default.MTU (default: 1400)
   └─ Routes: to pod subnet via OVN
   ```

2. **DPU Mode**:
   ```
   ovn-k8s-mp0 (VF representor)
   ├─ Type: representor (SR-IOV VF)
   ├─ PF: derived from --mgmt-port-netdev
   ├─ VF: allocated from SR-IOV pool
   ├─ IP: <node-subnet-gw-ip>
   └─ Routes: to pod subnet via OVN
   ```

**Routes Configured**:
```bash
# Route to pod subnet via management port
ip route add 10.244.0.0/24 dev ovn-k8s-mp0 src 10.244.0.2

# Route to service CIDR via management port
ip route add 10.96.0.0/12 via 10.244.0.1 dev ovn-k8s-mp0
```

**Annotation Export** (DPU Host mode):
```yaml
apiVersion: v1
kind: Node
metadata:
  name: worker-1
  annotations:
    k8s.ovn.org/management-port/default: |
      {
        "pfId": 0,
        "funcId": 2,
        "resourceName": "openshift.io/dpu"
      }
```

---

### 2. Gateway Controller

**Purpose**: Manages external connectivity for pods via gateway (shared or local gateway mode).

**Gateway Modes**:

1. **Shared Gateway Mode** (default):
   - Physical NIC attached to br-ex
   - All nodes share gateway configuration
   - SNAT via masquerade IPs
   - Used for production deployments

2. **Local Gateway Mode**:
   - No br-ex bridge
   - Direct routing via physical NIC
   - Used for single-node or development

**Shared Gateway Initialization**:
```go
// go-controller/pkg/node/gateway_init.go (abbreviated)
func (nc *DefaultNodeNetworkController) initGatewayPreStart(
    subnets []*net.IPNet,
    nodeAnnotator kube.Annotator,
    mgmtPort managementport.Interface,
) (*gateway, error) {
    // ...
    gatewayNextHops, gatewayIntf, err := getGatewayNextHops(nc.ovsClient)
    // ... resolve the egress gateway interface, the primary interface
    //     addresses, and annotate the node with them ...

    var gw *gateway
    switch config.Gateway.Mode {
    case config.GatewayModeLocal, config.GatewayModeShared:
        gw, err = newGateway(
            nc.name,
            subnets,
            gatewayNextHops,
            gatewayIntf,
            egressGWInterface,
            ifAddrs,
            nodeAnnotator,
            mgmtPort,
            nc.Kube,
            nc.watchFactory,
            nc.routeManager,
            nc.linkManager,
            nc.networkManager,
            config.Gateway.Mode,
            nc.ovsClient,
        )
    case config.GatewayModeDisabled:
        // ... no-op gateway, only the L3 gateway config annotation is set ...
    }
    // ...
}
```

**Gateway Configuration**:

```
br-ex (external bridge)
├─ Physical NIC: attached as port
├─ Masquerade IPs:
│  ├─ v4HostMasqueradeIP: 169.254.169.2 (SNAT source)
│  ├─ v6HostMasqueradeIP: fd69::2
│  ├─ v4DummyNextHopMasqueradeIP: 169.254.169.1 (fake gateway)
│  └─ v6DummyNextHopMasqueradeIP: fd69::1
├─ OpenFlow rules:
│  ├─ Service traffic SNAT
│  ├─ External traffic forwarding
│  └─ PMTUD blocking for remote nodes
└─ iptables/nftables rules:
   ├─ MASQUERADE for outbound traffic
   ├─ FORWARD policy
   └─ Service hairpin NAT
```

**Service Traffic Routing**:
```go
// go-controller/pkg/node/gateway_init.go
// Called from Start() in full mode with the gateway interface and DummyNextHopIPs().
// Adds one route per service CIDR, e.g.
//   10.96.0.0/16 via <dummy next hop masquerade IP> dev breth0 src <host masquerade IP> mtu <MTU>
func configureSvcRouteViaInterface(routeManager *routemanager.Controller, iface string, gwIPs []net.IP) error {
    link, err := util.LinkSetUp(iface)
    if err != nil {
        return fmt.Errorf("unable to get link for %s, error: %v", iface, err)
    }

    for _, subnet := range config.Kubernetes.ServiceCIDRs {
        isV6 := utilnet.IsIPv6CIDR(subnet)
        gwIP, err := util.MatchIPFamily(isV6, gwIPs)
        if err != nil {
            return fmt.Errorf("unable to find gateway IP for subnet: %v, found IPs: %v", subnet, gwIPs)
        }
        srcIP := config.Gateway.MasqueradeIPs.V4HostMasqueradeIP
        if isV6 {
            srcIP = config.Gateway.MasqueradeIPs.V6HostMasqueradeIP
        }
        // Remove MTU from service route once https://bugzilla.redhat.com/show_bug.cgi?id=2169839 is fixed.
        mtu := config.Default.MTU
        if config.Default.RoutableMTU != 0 {
            mtu = config.Default.RoutableMTU
        }
        subnetCopy := *subnet
        gwIPCopy := gwIP[0]
        err = routeManager.Add(netlink.Route{LinkIndex: link.Attrs().Index, Gw: gwIPCopy, Dst: &subnetCopy, Src: srcIP, MTU: mtu})
        if err != nil {
            return fmt.Errorf("unable to add gateway IP route for subnet: %v, %v", subnet, err)
        }
    }
    return nil
}
```

---

### 3. CNI Server

**Purpose**: Handle CNI ADD/DEL requests from kubelet to configure pod network interfaces.

**Unix Socket Server**:
```go
// go-controller/pkg/cni/cniserver_linux.go (abbreviated)
func (s *Server) Start(rundir string) error {
    socketPath := filepath.Join(rundir, serverSocketName) // /var/run/ovn-kubernetes/cni/ovn-cni-server.sock

    // Remove and re-create the socket directory with root-only permissions
    // ... (if the directory cannot be removed, verify owner and 0700 mode) ...

    // ... listen on the Unix socket and serve HTTP requests ...
}
```

**CNI ADD Flow** (`cmdAdd` in `go-controller/pkg/cni/cni.go`):

1. Validate the request and get the pod (`getPodWithAnnotations`)
2. Resolve the NAD key of the request (`GetCNINADKey`)
3. For DHCP IPAM, SR-IOV/VF devices and DPU-host mode: prepare the DHCP MAC annotation and DPU connection details
4. Wait until the pod carries a usable OVN pod annotation for the NAD (`isOvnReady`, combined with `isDPUReady` in DPU-host mode)
5. Build the `PodInterfaceInfo` from the annotation (`buildPodInterfaceInfo`)
6. Configure the interface and build the CNI result:

```go
func getCNIResult(pr *PodRequest, ovsClient client.Client, getter PodInfoGetter, podInterfaceInfo *PodInterfaceInfo) (*current.Result, error) {
    interfacesArray, err := podRequestInterfaceOps.ConfigureInterface(pr, ovsClient, getter, podInterfaceInfo)
    if err != nil {
        return nil, fmt.Errorf("failed to configure pod interface: %v", err)
    }

    gateways := map[string]net.IP{}
    for _, gw := range podInterfaceInfo.Gateways {
        if gw.To4() != nil && gateways["4"] == nil {
            gateways["4"] = gw
        } else if gw.To4() == nil && gateways["6"] == nil {
            gateways["6"] = gw
        }
    }

    // Build the result structure to pass back to the runtime
    ips := []*current.IPConfig{}
    for _, ipcidr := range podInterfaceInfo.IPs {
        ip := &current.IPConfig{
            Interface: current.Int(1),
            Address:   *ipcidr,
        }
        var ipVersion string
        if utilnet.IsIPv6CIDR(ipcidr) {
            ipVersion = "6"
        } else {
            ipVersion = "4"
        }
        ip.Gateway = gateways[ipVersion]
        ips = append(ips, ip)
    }

    return &current.Result{
        Interfaces: interfacesArray,
        IPs:        ips,
    }, nil
}
```

`ConfigureInterface` creates the veth pair (or moves the VF), attaches the host side to `br-int` with `external_ids:iface-id` set to the logical port name, and configures addresses, routes and MTU inside the pod network namespace.

**CNI DEL Flow** (`cmdDel` in `go-controller/pkg/cni/cni.go`): looks up the pod (a missing pod is not an error), resolves the NAD key, releases a DHCP lease if one was taken, and unconfigures the pod interface. It returns an empty result on success.

**Example veth Configuration**:
```
# Host side (on br-int)
ovs-vsctl show
Bridge br-int
    Port 12345678901234_eth0
        Interface 12345678901234_eth0
            external_ids: {iface-id="default_mypod"}

# Pod side (in pod netns)
ip addr show eth0
2: eth0@if123: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
    link/ether 0a:58:0a:f4:00:0a
    inet 10.244.0.10/24 scope global eth0
    inet6 fd00:10:244::a/64 scope global

ip route
default via 10.244.0.1 dev eth0
10.244.0.0/24 dev eth0 proto kernel scope link src 10.244.0.10
```

---

### 4. OVS Configuration

**Bootstrap Flows**:

If the gateway bridge of the default network only has the default NORMAL flow, port security flows are installed on it before the gateway is initialized (`bootstrapOVSFlows` in `go-controller/pkg/node/openflow_manager.go`):

```go
func bootstrapOVSFlows(ovsClient libovsdbclient.Client, nodeName string) error {
    // ... list OVS interfaces and find the default network patch port
    //     (patch-<bridge>_<node>-to-br-int); return if there is none ...

    // get the current flows and if there is more than just default flow, we dont need to bootstrap
    flows, err := util.GetOFFlows(bridge)
    // ...
    if len(flows) > 1 {
        return nil
    }

    // ... get the ofport of the patch port and the bridge MAC address ...

    var dftFlows []string
    // table 0, check packets coming from OVN have the correct mac address
    dftFlows = append(dftFlows,
        fmt.Sprintf("cookie=%s, priority=10, table=0, in_port=%s, dl_src=%s, actions=output:NORMAL",
            nodetypes.DefaultOpenFlowCookie, ofportPatch, bridgeMACAddress))
    dftFlows = append(dftFlows,
        fmt.Sprintf("cookie=%s, priority=9, table=0, in_port=%s, actions=drop",
            nodetypes.DefaultOpenFlowCookie, ofportPatch))
    dftFlows = append(dftFlows, "priority=0, table=0, actions=output:NORMAL")

    _, stderr, err = util.ReplaceOFFlows(bridge, dftFlows)
    // ...
    return nil
}
```

**OVN Node Configuration**:

```go
func setupOVNNode(node *corev1.Node) error {
    // ... determine and validate the encap IP (defaults to the node primary IP) ...

    setExternalIdsCmd := []string{
        "set",
        "Open_vSwitch",
        ".",
        fmt.Sprintf("external_ids:ovn-encap-type=%s", config.Default.EncapType),
        fmt.Sprintf("external_ids:ovn-encap-ip=%s", config.Default.EffectiveEncapIP),
        fmt.Sprintf("external_ids:ovn-remote-probe-interval=%d",
            config.Default.InactivityProbe),
        fmt.Sprintf("external_ids:ovn-bridge-remote-probe-interval=%d",
            config.Default.OpenFlowProbe),
        fmt.Sprintf("other_config:bundle-idle-timeout=%d",
            config.Default.OpenFlowProbe),
        // Tell ovn-controller to make this node/chassis an interconnect gateway.
        "external_ids:ovn-is-interconn=true",
        fmt.Sprintf("external_ids:ovn-monitor-all=%t", config.Default.MonitorAll),
        fmt.Sprintf("external_ids:ovn-ofctrl-wait-before-clear=%d", config.Default.OfctrlWaitBeforeClear),
        fmt.Sprintf("external_ids:ovn-enable-lflow-cache=%t", config.Default.LFlowCacheEnable),
        // when creating tunnel ports set local_ip, helps ensures multiple interfaces and ipv6 will work
        "external_ids:ovn-set-local-ip=\"true\"",
    }
    // ... optional lflow cache limits; external_ids:hostname in full and DPU-host modes ...

    _, stderr, err := util.RunOVSVsctl(setExternalIdsCmd...)
    // ...

    // clear stale and set new ovs flow targets (NetFlow/sFlow/IPFIX) if needed
    err = clearOVSFlowTargets()
    // ...
    err = setOVSFlowTargets(node)
    // ...
    return nil
}
```

**Encap Port Configuration** (only when `config.Default.EncapPort` differs from the default):

```go
func setEncapPort(ctx context.Context) error {
    systemID, err := util.GetNodeChassisID()
    if err != nil {
        return err
    }
    var uuid string
    err = wait.PollUntilContextTimeout(ctx, 500*time.Millisecond, 300*time.Second, true,
        func(_ context.Context) (bool, error) {
            uuid, _, err = util.RunOVNSbctl("--data=bare", "--no-heading", "--columns=_uuid", "find", "Encap",
                fmt.Sprintf("chassis_name=%s", systemID))
            return len(uuid) != 0, err
        })
    if err != nil {
        return err
    }
    if len(uuid) == 0 {
        return fmt.Errorf("unable to find encap uuid to set geneve port for chassis %s", systemID)
    }
    _, stderr, errSet := util.RunOVNSbctl("set", "encap", uuid,
        fmt.Sprintf("options:dst_port=%d", config.Default.EncapPort),
    )
    if errSet != nil {
        return fmt.Errorf("error setting OVS encap-port: %v\n  %q", errSet, stderr)
    }
    return nil
}
```

**Flow Monitoring** (optional):

```yaml
# NetFlow/SFlow/IPFIX configuration
ovs-vsctl set bridge br-int \
  netflow=@netflow -- \
  --id=@netflow create netflow \
  targets="10.0.0.1:2056" \
  active_timeout=60
```

---

### 5. Conntrack Management

**Purpose**: Clean up stale conntrack entries when service endpoints are removed.

There is no periodic cleanup loop and no namespace watch in this controller. The only conntrack cleanup it performs is driven by EndpointSlice update and delete events (`WatchEndpointSlices`, full and DPU modes). Conntrack cleanup for external gateways is done by the APB Route node controller, see [APB Route Node Controller](apbroute-node-controller.md).

**Service Endpoint Conntrack Cleanup**:

```go
func (nc *DefaultNodeNetworkController) reconcileConntrackUponEndpointSliceEvents(oldEndpointSlice, newEndpointSlice *discovery.EndpointSlice) error {
    var errors []error
    if oldEndpointSlice == nil {
        // nothing to do upon an add event
        return nil
    }
    namespacedName, err := util.ServiceNamespacedNameFromEndpointSlice(oldEndpointSlice)
    if err != nil {
        return fmt.Errorf("cannot reconcile conntrack: %v", err)
    }
    svc, err := nc.watchFactory.GetService(namespacedName.Namespace, namespacedName.Name)
    if err != nil {
        if apierrors.IsNotFound(err) {
            // service is not found, likely deleted, flushing service conntrack entries will be handled at service reconciliation. No-op here.
            return nil
        }
        return fmt.Errorf("error while retrieving service for endpointslice %s/%s when reconciling conntrack: %v",
            oldEndpointSlice.Namespace, oldEndpointSlice.Name, err)
    }
    for _, oldPort := range oldEndpointSlice.Ports {
        if *oldPort.Protocol != corev1.ProtocolUDP { // flush conntrack only for UDP
            continue
        }
        for _, oldEndpoint := range oldEndpointSlice.Endpoints {
            for _, oldIP := range oldEndpoint.Addresses {
                oldIPStr := utilnet.ParseIPSloppy(oldIP).String()
                // upon an update event, remove conntrack entries for IP addresses that are no longer
                // in the endpointslice, skip otherwise
                if newEndpointSlice != nil && util.DoesEndpointSliceContainEligibleEndpoint(newEndpointSlice, oldIPStr, *oldPort.Port, *oldPort.Protocol, svc) {
                    continue
                }
                portName := ""
                if oldPort.Name != nil {
                    portName = *oldPort.Name
                }
                servicePort, err := util.FindServicePortForEndpointSlicePort(svc, portName, *oldPort.Protocol)
                if err != nil {
                    continue
                }
                // upon update and delete events, flush UDP conntrack for Service port
                if _, err := util.DeleteConntrackServicePort(oldIPStr, servicePort.Port, *oldPort.Protocol,
                    netlink.ConntrackReplyAnyIP, nil); err != nil {
                }

                // Flush UDP conntrack entries for NodePort (and LoadBalancer services that allocate NodePorts)
                // TODO: Once vishvananda/netlink support ConntrackFilterType '--reply-port-src', we can use one DeleteConntrackServicePort() call
                //       conntrack entries for both ClusterIP and NodePort.
                if util.ServiceTypeHasNodePort(svc) && servicePort.NodePort > 0 {
                    if _, err := util.DeleteConntrackServicePort(oldIPStr, servicePort.NodePort, *oldPort.Protocol,
                        netlink.ConntrackReplyAnyIP, nil); err != nil {
                    }
                }
            }
        }
    }
    return utilerrors.Join(errors...)

}
```

**Why Conntrack Cleanup?**:
- UDP services: No connection state, stale entries can blackhole traffic
- NodePort services: Backend changes require conntrack flush

---

### 6. PMTUD (Path MTU Discovery) Handling

**Purpose**: Block ICMP "Fragmentation Needed" messages from remote nodes to prevent MTU manipulation attacks.

**Node Add/Update**:

```go
func (nc *DefaultNodeNetworkController) addOrUpdateNode(node *corev1.Node) error {
    var nftElems []knftables.Object
    var addrs []string

    // Use GetNodeAddresses to get all node IPs (including current node for openflow)
    ipsv4, ipsv6, err := util.GetNodeAddresses(config.IPv4Mode, config.IPv6Mode, node)
    if err != nil {
        return fmt.Errorf("failed to get node addresses for node %q: %w", node.Name, err)
    }

    // Process IPv4 addresses
    for _, nodeIP := range ipsv4 {
        addrs = append(addrs, nodeIP.String())
        // Only add to nftables if this is remote node
        if (config.IsModeDPUHost() || config.IsModeFull()) && node.Name != nc.name {
            nftElems = append(nftElems, &knftables.Element{
                Set: types.NFTRemoteNodeIPsv4,
                Key: []string{nodeIP.String()},
            })
        }
    }

    // Process IPv6 addresses
    for _, nodeIP := range ipsv6 {
        addrs = append(addrs, nodeIP.String())
        // Only add to nftables if this is remote node
        if (config.IsModeDPUHost() || config.IsModeFull()) && node.Name != nc.name {
            nftElems = append(nftElems, &knftables.Element{
                Set: types.NFTRemoteNodeIPsv6,
                Key: []string{nodeIP.String()},
            })
        }
    }
    if (config.IsModeDPUHost() || config.IsModeFull()) && len(nftElems) > 0 {
        if err := nodenft.AddObjects(nftElems); err != nil {
            return fmt.Errorf("unable to update NFT elements for node %q, error: %w", node.Name, err)
        }
    }

    gw := nc.Gateway.(*gateway)
    gw.openflowManager.updateBridgePMTUDFlowCache(getPMTUDKey(node.Name), addrs)

    return nil
}
```

**nftables Rules**:

```bash
# Drop ICMP "Fragmentation Needed" from remote nodes
nft add rule ip ovn-kubernetes icmp_drop \
  icmp type destination-unreachable \
  icmp code frag-needed \
  ip saddr @remote_node_ips_v4 drop

nft add rule ip6 ovn-kubernetes icmp6_drop \
  icmpv6 type packet-too-big \
  ip6 saddr @remote_node_ips_v6 drop
```

**OpenFlow Rules** (on br-ex):

```
table=0,priority=100,icmp,icmp_type=3,icmp_code=4,nw_src=<remote-node-ip>,actions=drop
table=0,priority=100,icmp6,icmp_type=2,ipv6_src=<remote-node-ip>,actions=drop
```

**Why Block PMTUD?**:
- Security: Prevent malicious ICMP messages from manipulating MTU
- Stability: Avoid MTU black holes in overlay networks
- Geneve overhead: MTU already reduced by Geneve header size

---

### 7. Sub-Controllers

The Default Node Network Controller coordinates several node-level sub-controllers:

**EgressIP Node Controller**:
- Configures local gateway interface with EgressIP addresses
- Updates routing to use EgressIP for selected pods
- Location: `go-controller/pkg/node/controllers/egressip`

**EgressService Node Controller**:
- Configures nftables SNAT rules for EgressService
- Manages per-service SNAT to specific node IP
- Location: `go-controller/pkg/node/controllers/egressservice`

**APB Route Node Controller**:
- Configures local routing for Admin Policy Based External Routes
- Manages routes to external gateway pods
- Location: `go-controller/pkg/ovn/controller/apbroute` (node-level component)

**UDN Host Isolation Manager**:
- Enforces network segmentation for User Defined Networks
- Configures nftables rules to prevent UDN pods from accessing host
- Location: `go-controller/pkg/node` (udn_host_isolation.go)

---

## Configuration

### Node Mode

**Full Mode** (default):
```yaml
args:
  - --ovnkube-node-mode=full
```
- Standard deployment
- OVS running on node
- Management port as OVS internal port
- Gateway on br-ex

**DPU Mode**:
```yaml
args:
  - --ovnkube-node-mode=dpu
```
- OVS runs on DPU (Data Processing Unit)
- Management port as VF representor
- SR-IOV for pod connectivity

**DPU Host Mode**:
```yaml
args:
  - --ovnkube-node-mode=dpu-host
```
- Runs on host with DPU
- No OVS on host
- Coordinates with DPU-mode ovnkube-node

### Gateway Configuration

**Shared Gateway**:
```yaml
args:
  - --gateway-mode=shared
  - --gateway-interface=eth0
```

**Local Gateway**:
```yaml
args:
  - --gateway-mode=local
```

**Disable Forwarding**:
```yaml
args:
  - --disable-forwarding=true
```
- Sets FORWARD chain policy to DROP
- Restricts inter-pod communication

### Management Port

**Standard**:
```yaml
# Automatic OVS internal port creation
# No configuration needed
```

**DPU Mode**:
```yaml
args:
  - --mgmt-port-netdev=ens1f0v0  # VF for management
  - --mgmt-port-dp-resource-name=openshift.io/dpu
```

**Derive from Management Port**:
```yaml
args:
  - --gateway-interface=derive-from-mgmt-port
```
- Gateway interface = PF of management port VF

### MTU

**Default**:
```yaml
args:
  - --mtu=1400  # Pod MTU (Geneve overhead subtracted from 1500)
```

**Geneve Encap**:
- IPv4: 1500 - 100 (Geneve header) = 1400
- IPv6: 1500 - 120 (Geneve header) = 1380

### Flow Monitoring

**NetFlow**:
```yaml
args:
  - --netflow-targets=10.0.0.1:2056
```

**SFlow**:
```yaml
args:
  - --sflow-targets=10.0.0.1:6343
```

**IPFIX**:
```yaml
args:
  - --ipfix-targets=10.0.0.1:2055
  - --ipfix-sampling=100
  - --ipfix-cache-active-timeout=60
  - --ipfix-cache-max-flows=0
```

---

## Testing

### Unit Tests

**Test File**: `go-controller/pkg/node/default_node_network_controller_test.go`

**Test Scenarios**:

1. **Node Initialization**
2. **Conntrack Cleanup**

**Running Tests**:
```bash
# All tests of the node package
cd go-controller
make check PKGS=./pkg/node

# Specific specs
go test -v ./pkg/node/ -ginkgo.focus="Node Operations"
```

### Manual Testing

1. **Verify Management Port**:
   ```bash
   # Check ovn-k8s-mp0 exists
   ip addr show ovn-k8s-mp0

   # Expected:
   # ovn-k8s-mp0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400
   #     inet 10.244.0.2/24 scope global ovn-k8s-mp0
   #     inet6 fd00:10:244::2/64 scope global

   # Check routes
   ip route show dev ovn-k8s-mp0
   # 10.244.0.0/24 dev ovn-k8s-mp0 proto kernel scope link src 10.244.0.2
   # 10.244.0.0/16 via 10.244.0.1 dev ovn-k8s-mp0
   ```

2. **Verify OVS Configuration**:
   ```bash
   # Check OVS external IDs
   ovs-vsctl get Open_vSwitch . external_ids

   # Expected:
   # {hostname="worker-1", ovn-encap-ip="192.168.1.10", ovn-encap-type=geneve, ...}

   # Check br-int ports
   ovs-vsctl list-ports br-int
   # ovn-k8s-mp0
   # <pod-veth-ports>

   # Check flows
   ovs-ofctl dump-flows br-int | head -20
   ```

3. **Test CNI ADD**:
   ```bash
   # Create test pod
   kubectl run test-pod --image=nginx

   # Check veth pair created (the OVS interface carries the pod as iface-id)
   ovs-vsctl --columns=name,external_ids find Interface external_ids:iface-id=default_test-pod

   # Check pod networking
   kubectl exec test-pod -- ip addr show eth0
   kubectl exec test-pod -- ip route
   kubectl exec test-pod -- ping -c3 10.96.0.1  # Kubernetes service
   ```

4. **Test CNI DEL**:
   ```bash
   # Delete pod
   kubectl delete pod test-pod

   # Verify port removed from OVS
   ovs-vsctl --columns=name find Interface external_ids:iface-id=default_test-pod  # Should be empty
   ```

5. **Verify Gateway**:
   ```bash
   # Check br-ex
   ovs-vsctl show | grep -A5 "Bridge br-ex"

   # Check physical NIC attached
   ovs-vsctl port-to-br eth0
   # br-ex

   # Test external connectivity from pod
   kubectl run test-pod --image=nginx
   kubectl exec test-pod -- curl -I https://www.google.com
   ```

6. **Verify PMTUD Rules**:
   ```bash
   # Check nftables sets
   nft list set inet ovn-kubernetes remote-node-ips-v4
   # set remote-node-ips-v4 {
   #   type ipv4_addr
   #   elements = { 192.168.1.11, 192.168.1.12 }
   # }

   # Check ICMP drop rules
   nft list chain inet ovn-kubernetes no-pmtud
   ```

### Manual Connectivity Checks
```bash
# Pod-to-pod (same node)
kubectl run pod1 --image=nginx
kubectl run pod2 --image=nginx
kubectl exec pod1 -- ping -c3 $(kubectl get pod pod2 -o jsonpath='{.status.podIP}')

# Pod-to-service
kubectl create deployment nginx --image=nginx
kubectl expose deployment nginx --port=80
kubectl exec pod1 -- curl http://nginx

# Pod-to-external
kubectl exec pod1 -- curl -I https://www.google.com
```

---

## Metrics & Observability

### Prometheus Metrics

**Metric Endpoint**: `http://<node-ip>:9410/metrics` in the helm deployment (`--metrics-bind-address`; no built-in default). OVN and OVS metrics (`ovn_*`, `ovs_*`) are served separately on `--ovn-metrics-bind-address` (`<node-ip>:9476`).

**Node-Level Metrics** (`go-controller/pkg/metrics/node.go`):

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnkube_node_cni_request_duration_seconds` | Histogram | `command`, `err` | Duration of CNI server requests |
| `ovnkube_node_ready_duration_seconds` | Gauge | | Duration for the node to get to ready state |
| `ovnkube_node_nodeport_enabled` | Gauge | | Whether node port is enabled on this node (1) or not (0) |
| `ovnkube_node_logfile_size_bytes` | Gauge | `logfile_name` | Size of the ovnkube log file on the node |
| `ovnkube_node_build_info` | Gauge | | Constant 1, labelled with build information |

The EgressIP, EgressService and APB route node sub-controllers define no metrics of their own.

### Logs

**Log Locations**: Node controller logs in `ovnkube-controller` container

**Startup Logs**:
```
I0417 10:00:00.000001       1 default_node_network_controller.go:709] Initializing the default node network controller
I0417 10:00:01.234567       1 default_node_network_controller.go:777] Node worker-1 ready for ovn initialization with subnet 10.244.1.0/24
I0417 10:00:02.345678       1 default_node_network_controller.go:943] Gateway and management port readiness took 1.2s
I0417 10:00:03.456789       1 default_node_network_controller.go:1098] Default node network controller initialized and ready.
```

**CNI Operation Logs**:
```
I0417 10:05:30.123456       1 cniserver.go:250] Handled CNI request ADD pod default/nginx-abc123 (took 45ms)
I0417 10:06:45.234567       1 cniserver.go:250] Handled CNI request DEL pod default/nginx-abc123 (took 15ms)
```

**Management Port Logs**:
```
I0417 10:00:01.500000       1 port_linux.go:123] Creating management port ovn-k8s-mp0 with IP 10.244.1.2/24
I0417 10:00:01.700000       1 port_linux.go:156] Management port created and configured
```

**Gateway Logs**:
```
I0417 10:00:02.000000       1 gateway_shared_intf.go:234] Initializing shared gateway on interface eth0
I0417 10:00:02.300000       1 gateway_shared_intf.go:456] Gateway initialization complete
```

**Error Logs**:
```
E0417 10:05:30.123456       1 cniserver.go:250] Error handling CNI ADD request: failed to create veth pair: operation not permitted
E0417 10:00:01.234567       1 default_node_network_controller.go:806] Timed out waiting for node's logical switch
W0417 10:10:00.123456       1 default_node_network_controller.go:1249] Unable to get pods from informer: connection refused
```

### Kubernetes Events

**Management Port Events**:
```bash
kubectl get events --field-selector involvedObject.kind=Node,involvedObject.name=worker-1
# Normal  ManagementPortReady   ovnkube-node  Management port ovn-k8s-mp0 configured successfully
```

**Gateway Events**:
```bash
# Normal  GatewayReady  ovnkube-node  Gateway initialized on interface eth0
```

**CNI Errors**:
```bash
# Warning  CNIError  ovnkube-node  Failed to configure pod default/nginx: timeout waiting for OVS port
```

---

## Troubleshooting

### Scenario 1: Management Port Not Created

**Symptoms**:
- ovn-k8s-mp0 interface missing
- Pods cannot reach services
- Node logs show "timed out waiting for node's logical switch"

**Diagnosis**:
```bash
# Check if node annotation exists
kubectl get node worker-1 -o yaml | grep k8s.ovn.org/node-subnets

# Check management port
ip addr show ovn-k8s-mp0  # Should exist

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "management port"
```

**Common Causes**:
1. Node logical switch not created by cluster manager
2. OVS not running
3. Insufficient permissions

**Resolution**:
```bash
# 1. Check cluster manager created node logical switch
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<pod> -c ovnkube-cluster-manager | grep worker-1

# 2. Check OVS running
systemctl status ovs-vswitchd
systemctl status ovsdb-server

# 3. Restart ovnkube-node
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 4. Verify management port created
ip addr show ovn-k8s-mp0
```

**Prevention**:
- Monitor node annotation for subnet allocation
- Ensure OVS starts before ovnkube-node
- Check cluster manager logs for errors

---

### Scenario 2: CNI ADD Failures

**Symptoms**:
- Pods stuck in ContainerCreating
- Events show "failed to create pod sandbox" or "CNI failed"
- No veth pairs created

**Diagnosis**:
```bash
# Check pod events
kubectl describe pod <pod-name>

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep CNI

# Check CNI socket
ls -la /var/run/ovn-kubernetes/cni/ovn-cni-server.sock

# Check OVS ports
ovs-vsctl show | grep -A3 "Port.*<pod-name>"
```

**Common Causes**:
1. CNI server not running
2. OVS port creation failed
3. Pod network not configured by zone controller
4. Timeout waiting for LSP creation

**Resolution**:
```bash
# 1. Check CNI server running
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "Starting CNI server"

# 2. Check zone controller created LSP
ovn-nbctl show | grep -A5 <pod-namespace>_<pod-name>

# 3. Manually trigger CNI cleanup and retry
kubectl delete pod <pod-name>

# 4. Check OVS health
ovs-vsctl show
ovs-ofctl dump-flows br-int | head -10

# 5. Restart ovnkube-node if needed
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

**Prevention**:
- Monitor CNI request metrics for failures
- Alert on sustained CNI ADD failures
- Ensure zone controller is healthy

---

### Scenario 3: Gateway Not Working

**Symptoms**:
- Pods cannot reach external IPs
- br-ex bridge missing or misconfigured
- Physical NIC not attached to br-ex

**Diagnosis**:
```bash
# Check br-ex exists
ovs-vsctl show | grep "Bridge br-ex"

# Check physical NIC attached
ip link show eth0 | grep master
# Should show: master br-ex

# Check gateway flows
ovs-ofctl dump-flows br-ex | head -20

# Check masquerade IPs
ip addr show br-ex | grep 169.254.169
```

**Common Causes**:
1. Gateway interface not found
2. Interface already in use
3. Gateway initialization failed
4. Missing flows or SNAT rules

**Resolution**:
```bash
# 1. Check gateway configuration
kubectl get daemonset ovnkube-node -n ovn-kubernetes -o yaml | grep gateway

# 2. Verify interface exists and not in use
ip link show eth0

# 3. Check gateway initialization logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep -i gateway

# 4. Manually recreate br-ex (if safe)
ovs-vsctl del-br br-ex
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>

# 5. Test external connectivity
kubectl run test --image=nginx --rm -it -- curl -I https://www.google.com
```

**Prevention**:
- Validate gateway interface configuration before deployment
- Monitor gateway readiness metric
- Alert on gateway initialization failures

---

### Scenario 4: Stale Conntrack Entries

**Symptoms**:
- UDP service traffic blackholed after endpoint changes
- Connections to old backend IPs even after pod deletion
- Service latency spikes

**Diagnosis**:
```bash
# Check conntrack table
conntrack -L | grep <service-ip>

# Check EndpointSlice
kubectl get endpointslice -n <namespace>

# Check if cleanup ran
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep conntrack
```

**Common Causes**:
1. Conntrack cleanup disabled
2. EndpointSlice watch not working
3. Endpoint still considered eligible in the new EndpointSlice

**Resolution**:
```bash
# 1. Manually flush conntrack for service
conntrack -D -p udp --dport <service-port>

# 2. Check EndpointSlice watch
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "Watch.*EndpointSlice"

# 3. Restart ovnkube-node
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

**Prevention**:
- Monitor conntrack table size
- Alert on sustained conntrack growth
- Ensure periodic cleanup runs every 60 seconds

---

### Scenario 5: OVS Not Ready

**Symptoms**:
- Controller stuck in "Waiting for OVS"
- No flows in br-int
- ovn-controller not connected

**Diagnosis**:
```bash
# Check OVS daemons running
systemctl status ovs-vswitchd
systemctl status ovsdb-server

# Check ovn-controller connection
ovn-appctl connection-status
# Should show: connected

# Check br-int exists
ovs-vsctl br-exists br-int
echo $?  # Should be 0

# Check flow count
ovs-ofctl dump-aggregate br-int
# Should show flow_count > 0
```

**Common Causes**:
1. OVS daemons not started
2. ovn-controller cannot connect to SBDB
3. br-int not created
4. ovn-controller crashed

**Resolution**:
```bash
# 1. Start OVS daemons
systemctl start openvswitch
systemctl start ovn-controller

# 2. Check SBDB connection
ovn-sbctl show  # Should not error

# 3. Verify OVS external IDs
ovs-vsctl get Open_vSwitch . external_ids

# 4. Recreate br-int (if missing)
ovs-vsctl add-br br-int

# 5. Restart ovnkube-node
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

**Prevention**:
- Monitor OVS daemon health
- Alert on ovn-controller disconnection
- Ensure OVS starts before ovnkube-node

---

## Performance Characteristics

### Resource Requirements

**CPU**:
- **Idle**: 50-100m (periodic cleanup, event processing)
- **Startup**: 200-500m (gateway init, management port setup)
- **CNI ADD**: 20-50m per operation
- **Recommendation**: 200m request, 1000m limit

**Memory**:
- **Base**: 200-300 MB (controller + caches)
- **Per Pod**: ~1 KB (CNI state tracking)
- **Per Node**: ~10 KB (PMTUD flow cache)
- **Example**: 100 pods/node = ~300 MB
- **Recommendation**: 512Mi request, 2Gi limit

**Network**:
- **CNI Operations**: ~10 KB per ADD, ~1 KB per DEL
- **OVS Transactions**: ~1 KB per port add/delete
- **Typical Load**: 10-50 KB/s

### Scalability

**Pod Scale**:
- **Maximum Pods/Node**: Limited by node subnet size (typically /24 = 254 pods)
- **Typical Deployment**: 110 pods/node (Kubernetes default)
- **CNI Throughput**: 10-20 pod creations/second

**Performance Metrics**:
| Operation | Latency (p50) | Latency (p99) | Notes |
|-----------|---------------|---------------|-------|
| CNI ADD | 50-100ms | 200ms | Includes veth creation, OVS port add |
| CNI DEL | 20-50ms | 100ms | OVS port delete, veth cleanup |
| Management Port Setup | 500ms-1s | 2s | One-time on startup |
| Gateway Init | 1-2s | 5s | One-time on startup |
| Conntrack Cleanup | 100-500ms | 1s | Every 60 seconds |

---

## Interconnect Mode Specifics

### Zone-Local Operation

**SBDB Access**:
- Controller connects to **zone-local SBDB** (ovn-sbctl)
- No cross-zone SBDB access
- Chassis registration in local SBDB only

**Management Port**:
- Created in **local NBDB** (by zone controller)
- Controller waits for LSP creation by zone controller
- IP allocated from node subnet (annotated by cluster manager)

**Gateway**:
- Zone-local gateway configuration
- No coordination with other zones
- Shared gateway if multiple nodes in same zone

### Example Multi-Zone Deployment

```
Zone 1 (worker-1, worker-2):
  worker-1:
    - Management Port: ovn-k8s-mp0 (10.244.1.2/24)
    - Gateway: br-ex (eth0 attached)
    - SBDB: local (zone 1)
  worker-2:
    - Management Port: ovn-k8s-mp0 (10.244.2.2/24)
    - Gateway: br-ex (eth0 attached)
    - SBDB: local (zone 1)

Zone 2 (worker-3):
  worker-3:
    - Management Port: ovn-k8s-mp0 (10.244.3.2/24)
    - Gateway: br-ex (eth0 attached)
    - SBDB: local (zone 2)
```

**No Cross-Zone Dependencies**:
- Each node operates independently
- Management port, gateway, CNI fully local
- Sub-controllers (EgressIP, EgressService) coordinate via Kubernetes API (cluster-wide)

---

## Code-Level Details

### Data Structures

**DefaultNodeNetworkController**:
```go
type DefaultNodeNetworkController struct {
    BaseNodeNetworkController

    mgmtPortController managementport.Controller
    Gateway            Gateway

    // Node healthcheck server for cloud load balancers
    healthzServer *proxierHealthUpdater
    routeManager  *routemanager.Controller
    linkManager   *linkmanager.Controller

    // retry framework for endpoint slices, used for the removal of stale conntrack entries for services
    retryEndpointSlices *retry.RetryFramework

    // retry framework for nodes, used for updating routes/nftables rules for node PMTUD guarding
    retryNodes *retry.RetryFramework

    dpuNodeLeaseManager *dpulease.Manager

    apbExternalRouteNodeController *apbroute.ExternalGatewayNodeController

    cniServer *cni.Server

    udnHostIsolationManager *UDNHostIsolationManager

    masqReconciler *masqueradeReconciler

    nodeAddress net.IP
}
```

The OVS client (`ovsClient`), the watch factory and the network manager live in the embedded `BaseNodeNetworkController`.

**CNI Server**:
```go
// go-controller/pkg/cni/types.go
type Server struct {
    http.Server
    clientSet      *ClientSet
    kubeAuth       *KubeAPIAuth
    networkManager networkmanager.Interface
    ovsClient      client.Client
    dpuHealth      DPUStatusProvider
}
```

### Key Methods

**Init** (Phase 1):
```go
// Order of operations (full mode); DPU and DPU-host modes skip some steps
func (nc *DefaultNodeNetworkController) Init(ctx context.Context) error {
    // 1. Configure global forwarding
    configureGlobalForwarding()

    // 2. Bootstrap OVS flows on the gateway bridge
    bootstrapOVSFlows(nc.ovsClient, nc.name)

    // 3. Setup OVN node configuration (OVS external IDs)
    config.OvnSouth.SetOVNRemote()
    setupOVNNode(node)

    // 4. Setup UDN host isolation (or clean it up when not enabled)
    if nc.udnHostIsolationManager != nil {
        nc.udnHostIsolationManager.Start(ctx)
    }

    // 5. Wait (up to 300s) for the node subnet annotation of the default network
    wait.PollUntilContextTimeout(ctx, 500*time.Millisecond, 300*time.Second, true, ...)

    // 6. Create the CNI server (started later, in Start)
    cniServer, err = cni.NewCNIServer(nc.watchFactory, kclient.KClient, nc.networkManager, nc.ovsClient, dpuHealth)

    // 7. Create management port controller
    nc.mgmtPortController, err = createNodeManagementPortController(...)

    // 8. Annotate the node (encap IPs) and run the node annotator
    nodeAnnotator.Run()

    // 9. Initialize gateway (pre-start)
    nc.Gateway, err = nc.initGatewayPreStart(subnets, nodeAnnotator, nc.mgmtPortController)

    return nil
}
```

**Start** (Phase 2):
```go
// Order of operations (full mode)
func (nc *DefaultNodeNetworkController) Start(ctx context.Context) (err error) {
    // 1. Complete gateway initialization
    nc.initGatewayMainStart(gw, waiter)

    // 2. Set the Geneve port if it is not the default
    setEncapPort(ctx)

    // 3. Wait for gateway and management port readiness, then start the gateway
    waiter.Wait()
    nc.Gateway.Start()

    // 4. Configure service routes
    configureSvcRouteViaInterface(nc.routeManager, nc.Gateway.GetGatewayIface(), DummyNextHopIPs())

    // 5. Start the hybrid overlay node controller (if enabled)

    // 6. Start management port controller
    nc.mgmtPortController.Start(nc.stopChan)

    // 7. Start the EgressIP health checking server (if EgressIP is enabled)
    nc.startEgressIPHealthCheckingServer(nc.mgmtPortController)

    // 8. Watch resources
    nc.WatchEndpointSlices()
    nc.WatchNodes()

    // 9. Start CNI server and write the CNI config file
    nc.cniServer.Start(cni.ServerRunDir)
    config.WriteCNIConfig()

    // 10. Start sub-controllers (each only if its feature is enabled)
    egressservice.NewController(...).Run(nc.wg, 1)
    nc.apbExternalRouteNodeController.Run(nc.wg, 1)
    egressip.NewController(...).Run(nc.stopChan, nc.wg, 1)

    // 11. Start the link manager and OVS CPU pinning
    nc.linkManager.Run(nc.stopChan, nc.wg)

    return nil
}
```

---

## References

### Related Controllers

**Tier 1: Cluster-Level**:
- **Default Network Cluster Controller**: Allocates node subnets (consumed by management port)

**Tier 2: Zone-Level**:
- **Default Network Controller**: Creates node logical switch and management LSP

**Tier 3: Node-Level** (Sub-Controllers):
- **EgressIP Node Controller**: [doc](egressip-node-controller.md) - Local EgressIP interface configuration
- **EgressService Node Controller**: [doc](egressservice-node-controller.md) - Local EgressService iptables rules
- **APB Route Node Controller**: [doc](apbroute-node-controller.md) - Local policy routing configuration

### Architecture Documentation

**C4 Diagrams**:
- **C3: Node Infrastructure**: [diagram](../../architecture/c4/components/node.md) - Node-level components
- **C2: Container Diagram**: [overview](../../architecture/c4/container.md) - ovnkube-node container architecture

### External Documentation

**OVN Documentation**:
- [OVN Geneve](https://www.ovn.org/support/dist-docs/ovn-architecture.7.html#Tunnel_Encapsulations) - Geneve encapsulation
- [ovn-controller](https://www.ovn.org/support/dist-docs/ovn-controller.8.html) - OVN controller daemon

**Kubernetes Documentation**:
- [CNI Specification](https://github.com/containernetworking/cni/blob/main/SPEC.md) - CNI plugin interface
- [Network Plugins](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/network-plugins/) - Kubernetes network plugin types

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Default Node Network Controller documentation |

---

**Navigation**:
- **Previous**: [UDN Enabled Services Controller](../ovn-controller/udnenabledsvc-controller.md)
- **Next**: [User Defined Node Network Controller](userdefinednode-network-controller.md)
- **Up**: [Node-Level Controllers](../index.md#node-level-controllers-ovnkube-node)

<!-- code-validated: d1130b92a 2026-12-02 -->
