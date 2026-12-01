# C3: Node Infrastructure Component Diagram

> **Level**: Component (C3) - the node-level half of `ovnkube-controller` and the host
> networking it manages

This page covers what OVN-Kubernetes configures on the host itself: the CNI server, the
management port, the external bridge, host routes and nftables. That code lives under
`go-controller/pkg/node/` and `go-controller/pkg/cni/` and is started by `--init-node`. In the
default deployment it runs in the same `ovnkube-controller` process as the zone controllers
described in [C3: OVN Controller](ovn-controller.md).

Each controller has its own page under
[Controllers](../../../controllers/index.md#node-level-controllers-ovnkube-node). The host data
path itself is described in [Gateway Modes](../../../design/gateway-modes.md),
[Bridge Flows](../../../design/bridge-flows.md) and [Traffic Flows](../../../design/traffic-flows.md),
which are authoritative; this page shows which component owns which piece.

---

## Component Diagram

```mermaid
graph TB
    Runtime[Container runtime]
    Plugin[ovn-k8s-cni-overlay<br/>CNI plugin binary]

    subgraph "ovnkube-controller: node controllers"
        NCM[NodeControllerManager<br/>process wiring]
        CNIServer[CNI server]
        DNNC[Default node network controller]
        Gateway[Gateway<br/>external bridge, service rules]
        OFM[OpenFlow manager]
        MgmtPort[Management port controller]
        UDNNode[User defined node network controller<br/>one per network]
        Feature[Feature controllers<br/>see table below]
        Helpers[Host helpers<br/>routes, ip rules, VRFs,<br/>link addresses, nftables elements]
    end

    subgraph "Host"
        BrInt[br-int]
        BrEx[External bridge]
        Mp0[ovn-k8s-mp0]
        NFT[nftables table<br/>inet ovn-kubernetes]
        Kernel[Routes, ip rules, VRFs]
        Uplink[Uplink NIC]
        PodNS[Pod network namespace]
    end

    OVNCtrl[ovn-controller]

    Runtime -->|exec| Plugin
    Plugin -->|HTTP over Unix socket| CNIServer
    CNIServer -->|veth, addresses, routes| PodNS
    CNIServer -->|Port with iface-id| BrInt

    NCM --> DNNC
    NCM --> UDNNode
    DNNC --> CNIServer
    DNNC --> Gateway
    DNNC --> MgmtPort
    DNNC --> Feature
    Gateway --> OFM
    OFM -->|OpenFlow| BrEx
    Gateway --> NFT
    MgmtPort --> Mp0
    MgmtPort --> NFT
    Feature --> Helpers
    UDNNode --> Helpers
    Helpers --> Kernel
    Helpers --> NFT

    OVNCtrl -->|OpenFlow| BrInt
    Mp0 --- BrInt
    BrInt ---|patch ports| BrEx
    BrEx --- Uplink
```

---

## Process Wiring

`NodeControllerManager` (`go-controller/pkg/controllermanager/node_controller_manager.go`) is
created for `--init-node`. It creates the shared host helpers, the
`DefaultNodeNetworkController` and, through the network manager, one
`UserDefinedNodeNetworkController` per user-defined network present on the node.

`DefaultNodeNetworkController` (`go-controller/pkg/node/default_node_network_controller.go`)
does the default network's node setup in two steps:

- `Init()` creates the management port, starts the CNI server (`cni.NewCNIServer()`) and
  prepares the gateway (`initGatewayPreStart()`).
- `Start()` finishes the gateway (`initGatewayMainStart()`), starts the node-level feature
  controllers and writes the CNI configuration file (`config.WriteCNIConfig()`), which is
  what tells the container runtime that the node's network is ready.

See [Default Node Network Controller](../../../controllers/node/default-node-network-controller.md).

---

## Components

### CNI server and plugin

The plugin binary `ovn-k8s-cni-overlay` is a thin client. The container runtime executes it
and it forwards the request to the CNI server over the Unix socket
`/var/run/ovn-kubernetes/cni/ovn-cni-server.sock`.

The server (`go-controller/pkg/cni/cniserver.go`, request handling in
`go-controller/pkg/cni/cni.go`) handles an ADD as follows:

1. Wait for the pod's `k8s.ovn.org/pod-networks` annotation, written by the zone controller.
2. `setupInterface()` in `go-controller/pkg/cni/helper_linux.go` creates a veth pair. The pod
   end gets the interface name requested by the runtime and the MAC address from the
   annotation; the host end is named after the first 15 characters of the sandbox ID.
   `setupNetwork()` sets the addresses and routes inside the pod namespace.
3. `ConfigureOVS()` adds the host end to `br-int` with `external_ids:iface-id` set to the
   logical port name, so that `ovn-controller` binds it.
4. Wait until `ovn-controller` sets `external_ids:ovn-installed` on the OVS interface, then
   return the result.

The network namespace and the pod's `/etc/resolv.conf` belong to the container runtime;
OVN-Kubernetes only configures the interface inside the namespace.

Variants: with `--unprivileged-mode` the server only returns the addresses and the plugin
does the plumbing itself; for SR-IOV and DPU the pod gets a VF and its representor is added
to `br-int` instead of a veth (`setupSriovInterface()`). A primary user-defined network adds
a second interface, `ovn-udn1`, to the pod. See
[Pod Creation Workflow](../../../design/pod-creation-workflow.md).

### Management port

The management port is the host's own leg into the node's logical switch: the OVS internal
port `ovn-k8s-mp0` on `br-int`, bound to the logical port `k8s-<node-name>`. Host-networked
processes reach pods through it, and in local gateway mode pod egress traffic enters the host
stack through it. `go-controller/pkg/node/managementport/` creates the port, its address and
routes, and the nftables chain `mgmtport-snat`. Each primary user-defined network gets its own
management port.

### Gateway

`go-controller/pkg/node/gateway_init.go` and `go-controller/pkg/node/gateway_shared_intf.go`
set up the node's external connectivity for both gateway modes. They:

- resolve the gateway interface to an OVS external bridge, creating the bridge around the
  uplink with `util.NicToBridge()` when the interface is not a bridge yet
  (`go-controller/pkg/node/bridgeconfig/bridgeconfig.go`),
- publish the gateway configuration in the node's `k8s.ovn.org/l3-gateway-config` annotation,
  from which the zone controller builds the gateway router `GR_<node-name>`,
- program the external bridge's OpenFlow table,
- program the host's service rules in nftables.

Local gateway mode adds `initLocalGateway()` (`go-controller/pkg/node/gateway_localnet.go`),
which installs the masquerade rules for pod traffic that leaves through the host stack.
`go-controller/pkg/node/gateway_udn.go` repeats the per-network parts for primary
user-defined networks.

How packets traverse these pieces in each mode is described in
[Gateway Modes](../../../design/gateway-modes.md).

### OpenFlow manager

`go-controller/pkg/node/openflow_manager.go` owns the flows on the external bridge, and on
additional uplink bridges when they exist. The flows are generated by
`go-controller/pkg/node/bridgeconfig/bridgeflows.go` and by the node port watcher in
`go-controller/pkg/node/gateway_shared_intf.go` for per-Service flows, kept in a flow cache
and re-applied when the bridge changes. `br-int` is not touched here; its flows belong to
`ovn-controller`. See [Bridge Flows](../../../design/bridge-flows.md).

### Host helpers

Small controllers that own one kind of host state on behalf of the others:

| Helper | Code | Owns |
|--------|------|------|
| Route manager | `go-controller/pkg/node/routemanager/` | Kernel routes |
| IP rule manager | `go-controller/pkg/node/iprulemanager/` | `ip rule` entries |
| VRF manager | `go-controller/pkg/node/vrfmanager/` | VRF devices |
| Link manager | `go-controller/pkg/node/linkmanager/` | Addresses on links |
| Netlink device manager | `go-controller/pkg/node/netlinkdevicemanager/` | Netlink devices (EVPN) |
| nftables element manager | `go-controller/pkg/node/nftelementmanager/` | Elements of nftables sets and maps |

---

## What Is Programmed Where

Which mechanism carries a given function on the host:

| Mechanism | Owner | Used for |
|-----------|-------|----------|
| OpenFlow on `br-int` | `ovn-controller` | Everything expressed in the OVN logical topology: pod-to-pod, tunnels, ACLs, load balancers, gateway router NAT |
| OpenFlow on the external bridge | OpenFlow manager | Steering between the uplink, the host and the patch ports to OVN, including per-Service flows for NodePort, external IP and load balancer traffic |
| nftables | Gateway, management port and feature controllers | Host-side DNAT for services, masquerading, UDN isolation, EgressService and EgressIP on secondary host networks |
| Kernel routes, ip rules, VRFs | Host helpers | Routes to the cluster and service networks, per-network VRFs, policy routing for EgressIP and EgressService |

### nftables

Rules live in the table `inet ovn-kubernetes`
(`go-controller/pkg/node/nftables/helpers.go`). The main chains:

| Chains | Created by | Purpose |
|--------|-----------|---------|
| `services-prerouting`, `services-output`, `services`, `services-etp`, `services-etp-no-nodeport`, `services-itp` | `initGatewayNFTables()` in `go-controller/pkg/node/gateway_nftables.go`, when NodePort support is enabled | DNAT of NodePort, external IP and load balancer traffic arriving at or originating from the host, with the special cases for `externalTrafficPolicy: Local` and `internalTrafficPolicy: Local`. Entries are kept in maps such as `nodeports-v4` and `external-ips-v4`. |
| `mgmtport-snat` | `go-controller/pkg/node/managementport/port_linux.go` | SNAT of traffic leaving the host through the management port (comment in code: "OVN SNAT to Management Port") |
| `ovn-kube-local-gw-masq`, `ovn-kube-pod-subnet-masq`, `ovn-kube-udn-masq` | `go-controller/pkg/node/gateway_nftables.go` | Local gateway mode: masquerade pod traffic that leaves through the host |
| `udn-isolation`, `udn-service-prerouting`, `udn-service-output`, `udn-service-mark` | `go-controller/pkg/node/udn_isolation.go` and `go-controller/pkg/node/gateway_shared_intf.go` | Isolation of primary user-defined network pods from the host, and marking of UDN service traffic |
| `no-pmtud` | `go-controller/pkg/node/node_nftables.go` | Blocks path MTU discovery packets from being sent to other cluster nodes |

A second table, `netdev ovn-kubernetes-egressip`, holds the `egressip-drop` chain, which
blocks ARP and NDP replies for egress IPs on the uplink during graceful shutdown
(`SetupEgressIPARPBlockNFT()`).

### iptables

iptables is no longer used for services or masquerading. What remains in
`go-controller/pkg/node/gateway_iptables.go`:

- Cleanup of the legacy chains `OVN-KUBE-NODEPORT`, `OVN-KUBE-EXTERNALIP`, `OVN-KUBE-ETP`,
  `OVN-KUBE-ITP` and `OVN-KUBE-SNAT-MGMTPORT`.
- `filter/FORWARD` accept rules for the cluster, service and masquerade subnets and for the
  management port. They are installed only when `nodeutil.NeedIPTablesForwardingRules()` is
  true, that is for IPv6 with global forwarding disabled on a kernel without per-interface
  IPv6 forwarding, and removed otherwise.

---

## Controllers

| Controller | Purpose |
|------------|---------|
| [Default Node Network Controller](../../../controllers/node/default-node-network-controller.md) | Gateway, management port and CNI server for the default network |
| [User Defined Node Network Controller](../../../controllers/node/userdefinednode-network-controller.md) | Node-side setup for a user-defined network |
| [EgressIP Node Controller](../../../controllers/node/egressip-node-controller.md) | Addresses, routes and rules for egress IPs hosted on secondary host networks |
| [EgressService Node Controller](../../../controllers/node/egressservice-node-controller.md) | nftables SNAT and routing rules for EgressService |
| [APB Route Node Controller](../../../controllers/node/apbroute-node-controller.md) | Conntrack cleanup when external gateways change |
| [EVPN Node Controller](../../../controllers/node/evpn-node-controller.md), [EVPN Pod Controller](../../../controllers/node/evpn-pod-controller.md) | Bridges, VXLAN devices and neighbour entries for EVPN networks |
| [Uplink Node Controller](../../../controllers/node/uplink-node-controller.md) | UplinkState for the node's uplinks |
| [MAC Binding Node Controller](../../../controllers/node/macbinding-node-controller.md) | MAC binding mirroring between gateway routers |
| [DPU Node Controller](../../../controllers/node/dpu-node-controller.md), [Management Port Device Controller](../../../controllers/node/mgmtportdevice-node-controller.md) | DPU mode only |
| [Hybrid Overlay Node Controller](../../../controllers/node/hybrid-overlay-node-controller.md) | Hybrid overlay only |

The default node network controller also runs the EgressIP health check server that the
cluster manager probes (`startEgressIPHealthCheckingServer()`), listening on the management
port address.

---

## Open vSwitch

The `ovs-node` DaemonSet runs `ovsdb-server` and `ovs-vswitchd` in the `ovs-daemons`
container. OVN-Kubernetes relies on two kinds of bridge:

- **`br-int`**, the OVN integration bridge. Pod interfaces, management ports and tunnel ports
  are attached to it. `ovn-controller` creates the tunnel ports and all flows.
- **The external bridge**, which holds the node's uplink. `ovn-controller` connects it to
  `br-int` with patch ports for the gateway router's external port. Additional uplink bridges
  can exist for localnet networks and Uplink objects.

Tunnels between nodes use GENEVE on UDP port 6081 by default (`OVN_ENCAP_PORT` in
`dist/images/ovnkube.sh`). EVPN and no-overlay networks use other transports; see
[EVPN](../../../features/bgp-integration/evpn.md) and
[No-Overlay](../../../features/bgp-integration/no-overlay.md).

---

## References

- **Parent**: [C2: Container Diagram](../container.md)
- **Related**: [C3: Cluster Manager](cluster-manager.md), [C3: OVN Controller](ovn-controller.md)
- [Gateway Modes](../../../design/gateway-modes.md), [Bridge Flows](../../../design/bridge-flows.md),
  [Traffic Flows](../../../design/traffic-flows.md), [Masquerade IPs](../../../design/masquerade-ips.md)
- [Controllers](../../../controllers/index.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
