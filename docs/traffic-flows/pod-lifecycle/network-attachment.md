# Pod Network Attachment Process

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Deep dive into veth pair creation, netns setup, and OVS integration

---

## Overview

The network attachment process is the physical implementation of pod networking, executed by the CNI server (ovnkube-node). This process creates the actual network interfaces and connections that allow a pod to communicate.

**Key Components**:
- **veth pair**: Virtual ethernet cable connecting pod netns to host
- **Network namespace (netns)**: Isolated network stack for the pod
- **OVS br-int**: Integration bridge where host veth end connects
- **iface-id**: External ID linking OVS port to OVN Logical Switch Port

---

## Network Attachment Workflow

The whole sequence is driven by `ConfigureInterface` in `go-controller/pkg/cni/helper_linux.go`, called from `getCNIResult` during CNI ADD. For a regular (non SR-IOV) pod it calls `setupInterface` (Steps 1-4) and then `ConfigureOVS` (Steps 6-7):

```go
// go-controller/pkg/cni/helper_linux.go
func (*defaultPodRequestInterfaceOps) ConfigureInterface(pr *PodRequest, ovsClient client.Client, getter PodInfoGetter, ifInfo *PodInterfaceInfo) ([]*current.Interface, error) {
    netns, err := ns.GetNS(pr.Netns)
    // ...
    if pr.CNIConf.DeviceID != "" {
        // SR-IOV Case
        hostIface, contIface, err = setupSriovInterface(netns, pr.SandboxID, pr.IfName, ifInfo, pr.CNIConf.DeviceID, pr.IsVFIO)
    } else {
        // General case
        hostIface, contIface, err = setupInterface(netns, pr.SandboxID, pr.IfName, ifInfo)
    }
    // ...
    if !ifInfo.IsDPUHostMode {
        err = ConfigureOVS(pr.ctx, ovsClient, pr.PodNamespace, pr.PodName, pr.IfName, hostIface.Name, ifInfo, pr.SandboxID, pr.CNIConf.DeviceID, pr.IsVFIO, getter)
        if err != nil {
            pr.deletePort(hostIface.Name, pr.PodNamespace, pr.PodName)
            return nil, err
        }
    }
    // ... for IPv6 addresses: disable DAD and wait for the addresses to settle

    return []*current.Interface{hostIface, contIface}, nil
}
```

### Step 1: Create veth Pair

The CNI server creates a virtual ethernet pair. The pair is created from inside the pod's network namespace; the pod end keeps the requested interface name (usually `eth0`) and gets the MAC from the pod annotation.

```go
func setupInterface(netns ns.NetNS, containerID, ifName string, ifInfo *PodInterfaceInfo) (*current.Interface, *current.Interface, error) {
    hostIface := &current.Interface{}
    contIface := &current.Interface{}
    // ...
    err := netns.Do(func(hostNS ns.NetNS) error {
        // create the veth pair in the container and move host end into host netns
        // set host interface name now for default network as it is already known; otherwise for secondary network,
        // host interface will be renamed later.
        if ifInfo.NetName == types.DefaultNetworkName {
            hostIface.Name = containerID[:15]
        } else {
            hostIface.Name = ""
        }
        contIface.Mac = ifInfo.MAC.String()
        hostVeth, containerVeth, err := ip.SetupVethWithName(ifName, hostIface.Name, ifInfo.MTU, contIface.Mac, hostNS)
        // ...
        link, err := util.GetNetLinkOps().LinkByName(contIface.Name)
        // ...
        err = setupNetwork(link, ifInfo)
        // ...
        return nil
    })
    // ... for non-default networks, rename the host end to
    //     <containerID prefix>_<pod interface index>

    return hostIface, contIface, nil
}
```

The host end is named after the first 15 characters of the sandbox (container) ID for the default network, not `veth<random>`. The examples below use `1a2b3c4d5e6f7a8` as the host interface name.

**Host Command Equivalent**:

```bash
# Inside the pod netns: create the pair, peer end goes to the host netns
ip netns exec cni-1a2b3c4d ip link add eth0 mtu 1400 address 0a:58:0a:80:00:05 \
  type veth peer name 1a2b3c4d5e6f7a8 netns 1
```

### Step 2: Move Host End to Host Network Namespace

There is no separate "move `eth0` into the pod" step for veth interfaces: `ip.SetupVethWithName` (from the CNI plugins library) creates the pair inside the pod netns and moves the *host* end into the host network namespace, bringing both ends up. (`moveIfToNetns` / `safeMoveIfToNetns` in the same file are only used for SR-IOV VF netdevices, which do have to be moved from the host into the pod.)

**State After Step 2**:

```bash
# Host side
(host)$ ip link show 1a2b3c4d5e6f7a8
10: 1a2b3c4d5e6f7a8@if2: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400 qdisc noqueue state UP mode DEFAULT
    link/ether fe:1a:2b:3c:4d:5e brd ff:ff:ff:ff:ff:ff link-netns cni-1a2b3c4d

# Pod side (in netns)
(host)$ ip netns exec cni-1a2b3c4d ip link show eth0
2: eth0@if10: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400 qdisc noqueue state UP mode DEFAULT
    link/ether 0a:58:0a:80:00:05 brd ff:ff:ff:ff:ff:ff link-netnsid 0
```

**Note**: `@if2` and `@if10` show the peer interface index.

### Step 3: Configure IP Address in Pod Netns

The pod's eth0 interface gets its IP address, which was allocated by the zone controller and read from the pod annotation into `PodInterfaceInfo`. This is the first part of `setupNetwork`, which runs inside the pod netns:

```go
func setupNetwork(link netlink.Link, ifInfo *PodInterfaceInfo) error {
    // make sure link is up
    if link.Attrs().Flags&net.FlagUp == 0 {
        if err := util.GetNetLinkOps().LinkSetUp(link); err != nil {
            return fmt.Errorf("failed to set up interface %s: %v", link.Attrs().Name, err)
        }
    }

    if ifInfo.SkipIPConfig {
        // ... live-migratable KubeVirt pods: no IP configuration
        return nil
    }

    // set the IP address
    for _, ip := range ifInfo.IPs {
        addr := &netlink.Addr{IPNet: ip}
        if err := util.GetNetLinkOps().AddrAdd(link, addr); err != nil {
            return fmt.Errorf("failed to add IP addr %s to %s: %v", ip, link.Attrs().Name, err)
        }
    }
    // ... gateway and pod routes (Step 4)
}
```

**Pod Netns Command Equivalent**:

```bash
# Enter pod netns and configure interface
ip netns exec cni-1a2b3c4d bash

# Add IP address (from zone controller allocation)
ip addr add 10.128.0.5/24 dev eth0

# Verify
ip addr show eth0
2: eth0@if10: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1400 qdisc noqueue state UP
    link/ether 0a:58:0a:80:00:05 brd ff:ff:ff:ff:ff:ff link-netnsid 0
    inet 10.128.0.5/24 scope global eth0
       valid_lft forever preferred_lft forever
```

### Step 4: Configure Routes in Pod Netns

The pod gets a default route pointing to the OVN cluster router's IP on the node switch, plus the routes listed in the pod annotation. This is the rest of `setupNetwork`:

```go
    // (continuation of setupNetwork)
    for _, gw := range ifInfo.Gateways {
        if err := addRoute(nil, gw, link, ifInfo.RoutableMTU, 0); err != nil {
            return fmt.Errorf("failed to add gateway route to link '%s': %v", link.Attrs().Name, err)
        }
    }

    // ... extra sysctls, ip rules and ECMP routes when the pod has several
    //     interfaces on the same secondary UDN

    for _, route := range ifInfo.Routes {
        if len(ifInfo.PodIfNamesOfSameNAD) == 0 {
            // if there is no other interface of the same NAD, just add route directly
            if err := addRoute(route.Dest, route.NextHop, link, ifInfo.RoutableMTU, 0); err != nil {
                return fmt.Errorf("failed to add pod route %v via %v: %v", route.Dest, route.NextHop, err)
            }
        } else {
            // ...
        }
    }

    return nil
```

**Pod Netns Command Equivalent**:

```bash
# Add default route via cluster router (10.128.0.1)
ip netns exec cni-1a2b3c4d ip route add default via 10.128.0.1

# Verify routing table (annotation routes omitted here, see pod-creation.md)
ip netns exec cni-1a2b3c4d ip route
default via 10.128.0.1 dev eth0
10.128.0.0/24 dev eth0 proto kernel scope link src 10.128.0.5
```

**Routing Explanation**:
- **10.128.0.1**: OVN cluster router's IP on this node's switch
- **10.128.0.0/24**: Direct route to local subnet (auto-added by kernel)
- **default via 10.128.0.1**: All other traffic goes to cluster router

### Step 5: Gateway Neighbor Resolution

The CNI code does not add a static ARP/neighbor entry for the gateway. The pod resolves the gateway MAC dynamically: its ARP request is answered by OVN's ARP responder flows for the router port on the node switch, so the entry appears as `REACHABLE`/`STALE`, not `PERMANENT`.

```bash
# ARP table in the pod after first traffic
ip netns exec cni-1a2b3c4d ip neigh
10.128.0.1 dev eth0 lladdr 0a:58:0a:80:00:01 REACHABLE
```

The gateway MAC is deterministic (`0a:58:<IP-in-hex>`, e.g. `10.128.0.1` → `0a:58:0a:80:00:01`) because the router port MAC is derived from its IP with `util.IPAddrToHWAddr`.

### Step 6: Attach Host Veth End to OVS br-int

The host end of the veth pair is added to the OVS integration bridge by `ConfigureOVS`, through `addOrUpdatePodPort`. In the normal (privileged ovnkube-node) path this is a single libovsdb transaction that creates the port and sets the interface external IDs together; `ovs-vsctl` is only used as a fallback when no OVS client is available (unprivileged CNI shim path).

```go
func addOrUpdatePodPort(ovsClient client.Client, hostIfaceName string,
    extIDs map[string]string, useDPDK bool, mtu int, stripDefaultNetIDs bool) error {
    if ovsClient != nil {
        iface := &vswitchd.Interface{ExternalIDs: extIDs}
        // ... DPDK interface type and MTU request if needed
        port := &vswitchd.Port{OtherConfig: map[string]string{"transient": "true"}}
        ops, err := ovsops.CreateOrUpdatePodPortOps(ovsClient, nil, "br-int", hostIfaceName, port, iface)
        // ...
        if _, err := ovsops.TransactAndCheck(ovsClient, ops); err != nil {
            return fmt.Errorf("failure in plugging pod interface: %v", err)
        }
        return nil
    }
    // ... fallback: ovs-vsctl --may-exist add-port br-int <hostIfaceName>
    //     other_config:transient=true -- set interface <hostIfaceName> external_ids:...
}
```

**Host Command Equivalent**:

```bash
# Add veth to br-int (transient: scrubbed by OVS on hard reboot)
ovs-vsctl --may-exist add-port br-int 1a2b3c4d5e6f7a8 other_config:transient=true

# Verify port added
ovs-vsctl list-ports br-int | grep 1a2b3c4d5e6f7a8
1a2b3c4d5e6f7a8
```

**OVS State After Addition**:

```bash
(host)$ ovs-vsctl show
Bridge br-int
    fail_mode: secure
    Port br-int
        Interface br-int
            type: internal
    Port 1a2b3c4d5e6f7a8
        Interface 1a2b3c4d5e6f7a8
    Port ovn-k8s-mp0
        Interface ovn-k8s-mp0
            type: internal
```

### Step 7: Set OVS External IDs

External IDs link the OVS port to the OVN Logical Switch Port. They are built in `ConfigureOVS` and written in the same transaction as the port (Step 6):

```go
// in ConfigureOVS
extIDs := map[string]string{
    "attached_mac": ifInfo.MAC.String(),
    "iface-id":     ifaceID,
    "iface-id-ver": initialPodUID,
    "sandbox":      sandboxID,
}

// pod interface name, used to identify CNI request with the same NAD
if podIfName != "" {
    extIDs["pod-if-name"] = podIfName
}
// ...
if len(ifInfo.IPs) > 0 {
    extIDs["ip_addresses"] = strings.Join(ipStrs, ",")
}
```

After the port is plugged, `ConfigureOVS` waits (`waitForPodInterface`) until ovn-controller has set `external_ids:ovn-installed=true` on the interface before CNI ADD returns.

**Host Command Equivalent**:

```bash
# Set external_ids
ovs-vsctl set interface 1a2b3c4d5e6f7a8 \
  external_ids:attached_mac="0a:58:0a:80:00:05" \
  external_ids:iface-id=default_nginx-pod \
  external_ids:iface-id-ver=abcd-1234-efgh-5678 \
  external_ids:sandbox=1a2b3c4d5e6f7a8... \
  external_ids:pod-if-name=eth0 \
  external_ids:ip_addresses="10.128.0.5/24"

# Verify external_ids
ovs-vsctl get interface 1a2b3c4d5e6f7a8 external_ids
{
    attached_mac="0a:58:0a:80:00:05",
    iface-id="default_nginx-pod",
    iface-id-ver="abcd-1234-efgh-5678",
    ip_addresses="10.128.0.5/24",
    pod-if-name="eth0",
    sandbox="1a2b3c4d5e6f7a8..."
}
```

**Key External IDs**:
- **iface-id**: Must match LSP name in NBDB (enables ovn-controller binding)
- **iface-id-ver**: Pod UID (for stale port detection)
- **ip_addresses**: Pod IPs with prefix length (for reference)
- **attached_mac**: Pod MAC (for reference)
- **sandbox**: Sandbox ID, used to find the port again on CNI DEL

---

## Network Attachment Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant CNI Server
    participant Host Network
    participant Pod Netns
    participant OVS br-int
    participant ovn-controller

    CNI Server->>Pod Netns: Create veth pair (eth0 ↔ 1a2b3c4d5e6f7a8) inside pod netns
    Pod Netns->>Host Network: Host end moved to host netns, both ends up

    CNI Server->>Pod Netns: Add IP: 10.128.0.5/24
    CNI Server->>Pod Netns: Add default route via 10.128.0.1
    CNI Server->>Pod Netns: Add routes from pod annotation

    CNI Server->>OVS br-int: Add port 1a2b3c4d5e6f7a8 with external_ids (iface-id=default_nginx-pod)

    OVS br-int-->>ovn-controller: Port added event (iface-id detected)
    ovn-controller->>ovn-controller: Match iface-id to LSP in NBDB
    ovn-controller->>ovn-controller: Claim port in SBDB
    ovn-controller->>OVS br-int: Program OpenFlow rules for port
    ovn-controller->>OVS br-int: Set external_ids:ovn-installed=true
    OVS br-int-->>CNI Server: ovn-installed observed, CNI ADD returns
```

---

## Verification Commands

### Check veth Pair

```bash
# List all veth pairs
ip link show type veth

# Check specific veth (host end is named after the first 15 chars of the sandbox ID)
ip link show 1a2b3c4d5e6f7a8

# Check peer interface index
ip link show 1a2b3c4d5e6f7a8 | grep -oP '@if\K[0-9]+'
```

### Check Pod Network Configuration

```bash
# Get pod's netns
POD_PID=$(crictl inspect <container-id> | jq -r '.info.pid')
POD_NETNS=/proc/$POD_PID/ns/net

# Or use pre-existing netns link
POD_NETNS=/var/run/netns/cni-1a2b3c4d

# Check IP address
nsenter -t $POD_PID -n ip addr

# Check routes
nsenter -t $POD_PID -n ip route

# Check ARP table
nsenter -t $POD_PID -n ip neigh
```

### Check OVS Port

```bash
# Show all ports on br-int
ovs-vsctl list-ports br-int

# Show interface details
ovs-vsctl list interface 1a2b3c4d5e6f7a8

# Get external_ids
ovs-vsctl get interface 1a2b3c4d5e6f7a8 external_ids

# Show OVS topology
ovs-vsctl show
```

---

## Common Issues

### Issue 1: veth Pair Not Created

**Symptom**: CNI ADD fails with "link not found"

**Cause**: veth creation failed (name collision, permission issue)

**Debug**:
```bash
# Check for an existing interface named after the sandbox ID prefix
ip link show | grep <first-15-chars-of-sandbox-id>

# Check CNI server logs (the CNI server runs in the ovnkube-node process)
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller
```

**Fix**: Host interface names are derived from the sandbox ID, so collisions point to a stale sandbox that was not cleaned up; delete the stale pod sandbox.

### Issue 2: Pod Can't Reach Gateway

**Symptom**: Pod can't ping 10.128.0.1

**Cause**: Gateway MAC not resolved (OVS port not bound yet, so OVN's ARP responder flows are missing) or incorrect gateway IP

**Debug**:
```bash
# Check ARP table in pod
kubectl exec <pod> -- ip neigh

# Expected (dynamically learned, not PERMANENT):
# 10.128.0.1 dev eth0 lladdr 0a:58:0a:80:00:01 REACHABLE
```

**Fix**: Check that the OVS port is bound (Issue 3) or recreate pod.

### Issue 3: OVS Port Not Bound

**Symptom**: Pod network doesn't work, LSP shows `up: false`

**Cause**: OVS external_ids not set or iface-id mismatch

**Debug**:
```bash
# Check iface-id
ovs-vsctl get interface <veth> external_ids:iface-id

# Should match LSP name in NBDB
ovn-nbctl list logical_switch_port | grep <pod-name>
```

**Fix**: Set correct external_ids or recreate pod.

---

## Network Attachment Best Practices

### 1. Do Not Add Static ARP Entries for the Gateway

OVN-Kubernetes does not program a static neighbor entry in the pod; OVN answers ARP/ND for the gateway locally on the node, so the request is never flooded:

```bash
✅ Expected: 10.128.0.1 dev eth0 lladdr 0a:58:0a:80:00:01 REACHABLE
```

### 2. Verify veth Naming Uniqueness

Host interface names are unique because they are derived from the sandbox ID (`setupInterface`):

- Default network: first 15 characters of the sandbox ID
- Other networks: sandbox ID prefix plus `_<pod interface index>`, truncated to 15 characters

### 3. Set iface-id Before Port Bind

The port and its `iface-id` are written in one OVSDB transaction (`addOrUpdatePodPort`), so ovn-controller never sees the port without its `iface-id`:

```bash
# Equivalent single ovs-vsctl invocation
ovs-vsctl --may-exist add-port br-int 1a2b3c4d5e6f7a8 other_config:transient=true \
  -- set interface 1a2b3c4d5e6f7a8 external_ids:iface-id=default_nginx-pod
```

---

## See Also

- [Pod Creation Workflow](pod-creation.md) - Complete pod creation flow
- [IPAM Flow](ipam-flow.md) - IP and MAC allocation
- [Pod Deletion](pod-deletion.md) - Network cleanup

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial network attachment documentation (Phase 4, Week 17) |

<!-- code-validated: d1130b92a 2026-12-01 -->
