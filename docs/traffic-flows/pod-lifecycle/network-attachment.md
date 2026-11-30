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

### Step 1: Create veth Pair

The CNI server creates a virtual ethernet pair - one end stays on the host, the other moves to the pod's network namespace.

```go
// go-controller/pkg/cni/cni.go
func setupInterface(netns string, ifName string, mtu int) (hostVeth string, err error) {
    // Generate unique veth name for host side
    hostVeth = fmt.Sprintf("veth%s", generateRandomID())

    // Create veth pair
    veth := &netlink.Veth{
        LinkAttrs: netlink.LinkAttrs{
            Name:  hostVeth,
            MTU:   mtu,
        },
        PeerName: ifName,  // Usually "eth0"
    }

    if err := netlink.LinkAdd(veth); err != nil {
        return "", err
    }

    return hostVeth, nil
}
```

**Host Command Equivalent**:

```bash
# Create veth pair
ip link add veth1a2b3c4d type veth peer name eth0

# Verify creation
ip link show veth1a2b3c4d
ip link show eth0
```

**State After Creation** (both ends on host):

```bash
(host)$ ip link show
...
9: eth0@veth1a2b3c4d: <BROADCAST,MULTICAST> mtu 1500 qdisc noop state DOWN mode DEFAULT
    link/ether 0a:58:0a:80:00:05 brd ff:ff:ff:ff:ff:ff
10: veth1a2b3c4d@eth0: <BROADCAST,MULTICAST> mtu 1500 qdisc noop state DOWN mode DEFAULT
    link/ether fe:1a:2b:3c:4d:5e brd ff:ff:ff:ff:ff:ff
```

### Step 2: Move Pod End to Network Namespace

The `eth0` end of the veth pair moves into the pod's network namespace.

```go
// go-controller/pkg/cni/cni.go
func moveInterfaceToNetns(ifName string, netns string) error {
    // Get the link
    link, err := netlink.LinkByName(ifName)
    if err != nil {
        return err
    }

    // Open target netns
    targetNs, err := ns.GetNS(netns)
    if err != nil {
        return err
    }
    defer targetNs.Close()

    // Move link to target netns
    if err := netlink.LinkSetNsFd(link, int(targetNs.Fd())); err != nil {
        return err
    }

    return nil
}
```

**Host Command Equivalent**:

```bash
# Move eth0 to pod's netns
ip link set eth0 netns /var/run/netns/cni-1a2b3c4d

# Verify eth0 is gone from host
ip link show eth0
# Device "eth0" does not exist
```

**State After Move**:

```bash
# Host side
(host)$ ip link show
...
10: veth1a2b3c4d@if9: <BROADCAST,MULTICAST> mtu 1500 qdisc noop state DOWN mode DEFAULT
    link/ether fe:1a:2b:3c:4d:5e brd ff:ff:ff:ff:ff:ff link-netnsid 0

# Pod side (in netns)
(host)$ ip netns exec cni-1a2b3c4d ip link show
...
9: eth0@if10: <BROADCAST,MULTICAST> mtu 1500 qdisc noop state DOWN mode DEFAULT
    link/ether 0a:58:0a:80:00:05 brd ff:ff:ff:ff:ff:ff link-netnsid 0
```

**Note**: `@if9` and `@if10` show the peer interface index.

### Step 3: Configure IP Address in Pod Netns

The pod's eth0 interface gets its IP address, which was allocated by the zone controller.

```go
// go-controller/pkg/cni/cni.go
func configureInterface(netns string, ifName string, result *current.Result) error {
    return ns.WithNetNSPath(netns, func(hostNS ns.NetNS) error {
        // Get interface
        link, err := netlink.LinkByName(ifName)
        if err != nil {
            return err
        }

        // Set link up
        if err := netlink.LinkSetUp(link); err != nil {
            return err
        }

        // Add IP address
        for _, ip := range result.IPs {
            addr := &netlink.Addr{
                IPNet: &ip.Address,
            }
            if err := netlink.AddrAdd(link, addr); err != nil {
                return err
            }
        }

        return nil
    })
}
```

**Pod Netns Command Equivalent**:

```bash
# Enter pod netns and configure interface
ip netns exec cni-1a2b3c4d bash

# Set eth0 up
ip link set eth0 up

# Add IP address (from zone controller allocation)
ip addr add 10.128.0.5/24 dev eth0

# Verify
ip addr show eth0
9: eth0@if10: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP
    link/ether 0a:58:0a:80:00:05 brd ff:ff:ff:ff:ff:ff link-netnsid 0
    inet 10.128.0.5/24 scope global eth0
       valid_lft forever preferred_lft forever
```

### Step 4: Configure Routes in Pod Netns

The pod gets a default route pointing to the OVN cluster router's IP on the node switch.

```go
// go-controller/pkg/cni/cni.go
func configureRoutes(netns string, ifName string, result *current.Result) error {
    return ns.WithNetNSPath(netns, func(hostNS ns.NetNS) error {
        link, err := netlink.LinkByName(ifName)
        if err != nil {
            return err
        }

        // Add routes
        for _, route := range result.Routes {
            r := &netlink.Route{
                LinkIndex: link.Attrs().Index,
                Dst:       &route.Dst,
                Gw:        route.GW,
            }
            if err := netlink.RouteAdd(r); err != nil {
                return err
            }
        }

        return nil
    })
}
```

**Pod Netns Command Equivalent**:

```bash
# Add default route via cluster router (10.128.0.1)
ip netns exec cni-1a2b3c4d ip route add default via 10.128.0.1

# Verify routing table
ip netns exec cni-1a2b3c4d ip route
default via 10.128.0.1 dev eth0
10.128.0.0/24 dev eth0 proto kernel scope link src 10.128.0.5
```

**Routing Explanation**:
- **10.128.0.1**: OVN cluster router's IP on this node's switch
- **10.128.0.0/24**: Direct route to local subnet (auto-added by kernel)
- **default via 10.128.0.1**: All other traffic goes to cluster router

### Step 5: Add Static ARP Entry

A static ARP entry for the gateway prevents ARP broadcast storms in OVN.

```go
// go-controller/pkg/cni/cni.go
func addStaticNeighbor(netns string, ifName string, gwIP net.IP, gwMAC net.HardwareAddr) error {
    return ns.WithNetNSPath(netns, func(hostNS ns.NetNS) error {
        link, err := netlink.LinkByName(ifName)
        if err != nil {
            return err
        }

        neigh := &netlink.Neigh{
            LinkIndex:    link.Attrs().Index,
            IP:           gwIP,
            HardwareAddr: gwMAC,
            State:        netlink.NUD_PERMANENT,
        }

        return netlink.NeighAdd(neigh)
    })
}
```

**Pod Netns Command Equivalent**:

```bash
# Add static ARP for gateway
# MAC: 0a:58:0a:80:00:01 (derived from gateway IP 10.128.0.1)
ip netns exec cni-1a2b3c4d ip neigh add 10.128.0.1 \
  lladdr 0a:58:0a:80:00:01 dev eth0

# Verify ARP table
ip netns exec cni-1a2b3c4d ip neigh
10.128.0.1 dev eth0 lladdr 0a:58:0a:80:00:01 PERMANENT
```

**Why Static ARP?**
- Prevents ARP broadcast into OVN (reduces overhead)
- Gateway MAC is deterministic: `0a:58:<IP-in-hex>`
- Example: `10.128.0.1` → `0a:58:0a:80:00:01`

### Step 6: Attach Host Veth End to OVS br-int

The host end of the veth pair connects to the OVS integration bridge.

```go
// go-controller/pkg/cni/cni.go
func attachInterfaceToBridge(hostVeth string) error {
    // Add port to br-int
    cmd := exec.Command("ovs-vsctl", "add-port", "br-int", hostVeth)
    return cmd.Run()
}
```

**Host Command**:

```bash
# Add veth to br-int
ovs-vsctl add-port br-int veth1a2b3c4d

# Set interface up
ip link set veth1a2b3c4d up

# Verify port added
ovs-vsctl list-ports br-int | grep veth1a2b3c4d
veth1a2b3c4d
```

**OVS State After Addition**:

```bash
(host)$ ovs-vsctl show
Bridge br-int
    fail_mode: secure
    Port br-int
        Interface br-int
            type: internal
    Port veth1a2b3c4d
        Interface veth1a2b3c4d
    Port ovn-k8s-mp0
        Interface ovn-k8s-mp0
            type: internal
```

### Step 7: Set OVS External IDs

External IDs link the OVS port to the OVN Logical Switch Port.

```go
// go-controller/pkg/cni/cni.go
func setOVSPortExternalIDs(hostVeth string, podInfo *PodInterfaceInfo) error {
    // Set iface-id (matches LSP name in NBDB)
    ovs-vsctl set interface <hostVeth> \
        external_ids:iface-id=<lsp-name>

    // Set other metadata
    ovs-vsctl set interface <hostVeth> \
        external_ids:iface-id-ver=<pod-uid> \
        external_ids:ip_addresses=<pod-ip> \
        external_ids:mac_address=<pod-mac>

    return nil
}
```

**Host Command**:

```bash
# Set external_ids
ovs-vsctl set interface veth1a2b3c4d \
  external_ids:iface-id=default_nginx-pod \
  external_ids:iface-id-ver=abcd-1234-efgh-5678 \
  external_ids:ip_addresses="10.128.0.5" \
  external_ids:mac_address="0a:58:0a:80:00:05"

# Verify external_ids
ovs-vsctl get interface veth1a2b3c4d external_ids
{
    iface-id="default_nginx-pod",
    iface-id-ver="abcd-1234-efgh-5678",
    ip_addresses="10.128.0.5",
    mac_address="0a:58:0a:80:00:05"
}
```

**Key External IDs**:
- **iface-id**: Must match LSP name in NBDB (enables ovn-controller binding)
- **iface-id-ver**: Pod UID (for stale port detection)
- **ip_addresses**: Pod IP (for reference)
- **mac_address**: Pod MAC (for reference)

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

    CNI Server->>Host Network: Create veth pair (veth1a2b3c4d ↔ eth0)
    Host Network-->>CNI Server: veth pair created (both ends on host)

    CNI Server->>Pod Netns: Move eth0 to pod netns
    Pod Netns-->>CNI Server: eth0 now in pod netns

    CNI Server->>Pod Netns: Set eth0 up
    CNI Server->>Pod Netns: Add IP: 10.128.0.5/24
    CNI Server->>Pod Netns: Add default route via 10.128.0.1
    CNI Server->>Pod Netns: Add static ARP for 10.128.0.1

    CNI Server->>Host Network: Set veth1a2b3c4d up
    CNI Server->>OVS br-int: Add port veth1a2b3c4d
    CNI Server->>OVS br-int: Set external_ids (iface-id=default_nginx-pod)

    OVS br-int-->>ovn-controller: Port added event (iface-id detected)
    ovn-controller->>ovn-controller: Match iface-id to LSP in NBDB
    ovn-controller->>ovn-controller: Claim port in SBDB
    ovn-controller->>OVS br-int: Program OpenFlow rules for port
```

---

## Verification Commands

### Check veth Pair

```bash
# List all veth pairs
ip link show type veth

# Check specific veth
ip link show veth1a2b3c4d

# Check peer interface index
ip link show veth1a2b3c4d | grep -oP '@if\K[0-9]+'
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
ovs-vsctl list interface veth1a2b3c4d

# Get external_ids
ovs-vsctl get interface veth1a2b3c4d external_ids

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
# Check for existing veth with same name
ip link show | grep veth

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server
```

**Fix**: CNI server should use unique veth names. Restart CNI server if stuck.

### Issue 2: Pod Can't Reach Gateway

**Symptom**: Pod can't ping 10.128.0.1

**Cause**: Missing static ARP or incorrect gateway IP

**Debug**:
```bash
# Check ARP table in pod
kubectl exec <pod> -- ip neigh

# Expected:
# 10.128.0.1 dev eth0 lladdr 0a:58:0a:80:00:01 PERMANENT
```

**Fix**: Manually add ARP entry or recreate pod.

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

### 1. Always Use Static ARP for Gateway

Prevents ARP broadcasts in OVN:

```bash
✅ Good: ip neigh add 10.128.0.1 lladdr 0a:58:0a:80:00:01 dev eth0
❌ Bad: Rely on dynamic ARP (causes broadcast storms)
```

### 2. Verify veth Naming Uniqueness

Avoid veth name collisions:

```go
// ✅ Good: Use unique identifier
hostVeth := fmt.Sprintf("veth%s", podUID[:8])

// ❌ Bad: Static name
hostVeth := "veth0"
```

### 3. Set iface-id Before Port Bind

Ensures ovn-controller can immediately bind port:

```bash
# ✅ Good: Set external_ids before adding to bridge
ovs-vsctl set interface veth1a2b3c4d external_ids:iface-id=default_nginx-pod
ovs-vsctl add-port br-int veth1a2b3c4d

# ⚠️ Acceptable: Set after (may have brief delay)
ovs-vsctl add-port br-int veth1a2b3c4d
ovs-vsctl set interface veth1a2b3c4d external_ids:iface-id=default_nginx-pod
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
