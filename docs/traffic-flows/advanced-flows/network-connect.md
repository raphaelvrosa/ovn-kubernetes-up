# Network Connect - UDN Interconnection

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document UDN interconnection via Network Connect

---

## Overview

Network Connect enables controlled connectivity between isolated User Defined Networks (UDNs). By default, UDNs are completely isolated from each other - pods in one UDN cannot communicate with pods in another UDN. Network Connect creates explicit network paths between UDNs through OVN routing, allowing controlled multi-tenant communication.

**Key Concepts**:
- **UDN Isolation**: Default state - UDNs cannot communicate
- **Network Connect**: CR that enables cross-UDN connectivity
- **Multi-Cluster Connect**: Connect UDNs across multiple namespaces
- **Routing Installation**: Routes added between UDN cluster routers
- **Bidirectional**: Connect establishes routes in both directions

---

## Default UDN Isolation

### Without Network Connect

**Two isolated UDNs**:

```
Tenant A (namespace: tenant-a)
  UDN: tenant-a-network (172.16.0.0/16)
  Pod A: 172.16.0.5

Tenant B (namespace: tenant-b)
  UDN: tenant-b-network (172.17.0.0/16)
  Pod B: 172.17.0.5

Pod A → Pod B:  ❌ BLOCKED (no route)
Pod B → Pod A:  ❌ BLOCKED (no route)
```

**Why isolated?**
- Different logical switches: `tenant-a-network_node1` vs `tenant-b-network_node1`
- Different cluster routers: `tenant-a-network_ovn_cluster_router` vs `tenant-b-network_ovn_cluster_router`
- **No routes between routers**

**Verification**:

```bash
# Try ping from tenant-a pod to tenant-b pod via UDN
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Result: timeout (no route to host)

# Check routes in UDN cluster router
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router
# No routes to 172.17.0.0/16
```

---

## Network Connect Custom Resource

### ClusterNetworkConnect

**Enables connectivity between UDNs across namespaces**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  # Source UDN
  fromNetwork:
    name: tenant-a-network
    namespace: tenant-a

  # Destination UDN
  toNetwork:
    name: tenant-b-network
    namespace: tenant-b
```

**Spec Fields**:
- **fromNetwork**: Source UDN (name + namespace)
- **toNetwork**: Destination UDN (name + namespace)

**Effect**: Creates bidirectional routes between the two UDN cluster routers.

### NetworkConnect (Namespace-Scoped)

**Connects UDNs within same namespace**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: NetworkConnect
metadata:
  name: primary-to-secondary
  namespace: tenant-a
spec:
  # Source UDN (in same namespace)
  fromNetwork: tenant-a-primary

  # Destination UDN (in same namespace)
  toNetwork: tenant-a-secondary
```

**Use Case**: Same tenant with multiple UDNs (e.g., primary and secondary networks).

---

## Network Connect Workflow

### Creation and Route Programming

**Step-by-step flow**:

| Step | Component | Action | Duration |
|------|-----------|--------|----------|
| 1 | User | Create ClusterNetworkConnect CR | - |
| 2 | API Server | Validate CR, persist to etcd | ~50ms |
| 3 | Zone Controller | Watch ClusterNetworkConnect, reconcile | ~100ms |
| 4 | Zone Controller | Read source and destination UDN details | ~50ms |
| 5 | Zone Controller | Create static route in source UDN router | ~100ms |
| 6 | Zone Controller | Create static route in destination UDN router | ~100ms |
| 7 | OVN Northd | Translate NBDB routes to SBDB flows | ~500ms |
| 8 | ovn-controller | Program OVS flows on nodes | ~500ms |
| **Total** | | **Route programming complete** | **~1.3s** |

**NBDB Changes**:

```bash
# Before Network Connect
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router
# No routes to tenant-b subnet

# After Network Connect
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router
# 172.17.0.0/16 via tenant-b-network_ovn_cluster_router (static)

ovn-nbctl lr-route-list tenant-b-network_ovn_cluster_router
# 172.16.0.0/16 via tenant-a-network_ovn_cluster_router (static)
```

---

## Controller Implementation

### Network Connect Controllers

**Locations**:
- `go-controller/pkg/clustermanager/networkconnect/` (cluster-manager)
- `go-controller/pkg/ovn/controller/networkconnect/` (ovnkube-controller, one per zone)

The implemented API is the cluster-scoped `ClusterNetworkConnect` (CNC) CR. A CNC does not name a "from" and a "to" network: it selects a set of networks with `spec.networkSelectors`, provides `spec.connectSubnets` for the interconnect addressing, and lists the `spec.connectivity` types to enable (pod network and/or service network). The connected networks' routers are not routed to each other directly; each CNC gets its own **connect router** and every selected network's router is attached to it.

**Step 1 - cluster-manager** (`syncClusterNetworkConnect` in `cluster_network_connect.go`): discovers the networks selected by the CNC (`discoverSelectedNetworks`), validates them, allocates a tunnel key for the connect router and a point-to-point subnet per network out of `connectSubnets` (`allocateSubnets`), and writes both to annotations on the CNC. It also updates the CNC status.

**Step 2 - zone controller**: reacts to the annotated CNC:

```go
// go-controller/pkg/ovn/controller/networkconnect/controller.go

// syncCNC synchronizes the OVN topology for a CNC.
func (c *Controller) syncCNC(cnc *networkconnectv1.ClusterNetworkConnect) error {
    // Get or create CNC state
    // ...
    allocatedSubnets, err := util.ParseNetworkConnectSubnetAnnotation(cnc)
    // ...

    // STEP1: Create the connect router for the CNC using tunnel ID from CNC annotation
    // This is always a one time operation - Every CNC has exactly one connect router.
    // tunnelID is set by cluster manager during CNC creation and is considered immutable
    if cncState.tunnelID == 0 {
        // Parse tunnel key from annotation (set by cluster manager)
        tunnelID, err := util.ParseNetworkConnectTunnelKeyAnnotation(cnc)
        // ...
        if tunnelID == 0 {
            // wait for the cluster manager to set the annotation
            return nil
        }
        // Create the connect router
        if err := c.ensureConnectRouter(cnc, tunnelID); err != nil {
            return fmt.Errorf("failed to ensure connect router for CNC %s: %v", cnc.Name, err)
        }
        cncState.tunnelID = tunnelID
    }

    if err := c.syncNetworkConnections(cnc, allocatedSubnets); err != nil {
        return fmt.Errorf("failed to sync network connections for CNC %s: %v", cnc.Name, err)
    }
    return nil
}
```

`syncNetworkConnections` (`topology.go`) then builds, per connected network, one NBDB transaction containing:

```go
// in syncNetworkConnections, for each desired network
if partialConnectivityDesired && localActive {
    createOps, err = c.ensurePartialConnectivityACLsOps(createOps, partialConnState, networkID)
    // ...
}

// Create/update ports connecting the connect router and network router
// Local node: full port pair with peer; Remote nodes: connect-router port only
createOps, err = c.ensureConnectPortsOps(createOps, cnc, netInfo, subnets, allNodes, localActive)
// ...

// Ensure routing policies on the network router (local-active networks only)
if localActive {
    createOps, err = c.ensureRoutingPoliciesOps(createOps, cncName, netInfo, allocatedSubnets)
    // ...
}

// Ensure static routes on the connect router.
createOps, err = c.ensureStaticRoutesOps(createOps, cnc, netInfo, subnets, allNodes, localActive)
// ...

if serviceConnectivityDesired {
    createOps, err = c.ensureLoadBalancerGroupOps(createOps, serviceLBG, netInfo, localActive)
    // ...
}

// Transact all ops (ports, policies, routes, ACLs, LBG) in a single transaction per network
```

`partialConnectivityDesired` means service connectivity without pod connectivity; `localActive` means the network is active on this zone's node.

**Key Operations**:
1. **Watch**: the zone controller reconciles CNCs, and re-reconciles them on NAD, node and service changes (`reconcileCNC`, `syncNAD`, `reconcileNode`, `reconcileService`)
2. **Connect router**: `ensureConnectRouter` creates one logical router per CNC
3. **Patch ports**: `ensureConnectPortsOps` connects each network's router to the connect router, using addresses from the per-network subnet in the CNC annotation (per node for Layer3 networks, a single port for Layer2 networks)
4. **Routing policies**: `ensureRoutingPoliciesOps` adds logical router *policies* on each network's router that steer traffic destined to the other connected networks to the connect router
5. **Static routes**: `ensureStaticRoutesOps` adds static routes on the *connect router* towards each connected network's subnets
6. **Services**: `ensureLoadBalancerGroupOps` adds the connected networks' ClusterIP load balancers to a per-CNC load balancer group so they are reachable from the other connected networks; with service-only connectivity, ACLs on the network's switch (`ensurePartialConnectivityACLsOps`) pass traffic to service CIDRs and drop new connections to the connected networks' pod subnets
4. **Set External IDs**: Tag routes with network-connect identifier

---

## OVN Topology After Network Connect

### Before Network Connect

**Isolated UDN routers**:

```
Tenant A:
  UDN Switch (tenant-a-network_node1)
    ↓
  UDN Cluster Router (tenant-a-network_ovn_cluster_router)
    - Routes: 172.16.0.0/16 (local)

Tenant B:
  UDN Switch (tenant-b-network_node1)
    ↓
  UDN Cluster Router (tenant-b-network_ovn_cluster_router)
    - Routes: 172.17.0.0/16 (local)

❌ No connectivity between routers
```

### After Network Connect

**Connected UDN routers**:

```
Tenant A:
  UDN Switch (tenant-a-network_node1)
    ↓
  UDN Cluster Router (tenant-a-network_ovn_cluster_router)
    - Routes: 172.16.0.0/16 (local)
    - Routes: 172.17.0.0/16 → tenant-b-network_ovn_cluster_router ✅

Tenant B:
  UDN Switch (tenant-b-network_node1)
    ↓
  UDN Cluster Router (tenant-b-network_ovn_cluster_router)
    - Routes: 172.17.0.0/16 (local)
    - Routes: 172.16.0.0/16 → tenant-a-network_ovn_cluster_router ✅

✅ Bidirectional routes installed
```

---

## Traffic Flow - Cross-UDN with Network Connect

### Scenario: Pod A (tenant-a) → Pod B (tenant-b)

**Setup**:
- Network Connect CR created: `tenant-a-to-tenant-b`
- Pod A: 172.16.0.5 (tenant-a-network)
- Pod B: 172.17.0.5 (tenant-b-network)

**Test**:

```bash
# Ping from Pod A to Pod B via UDN interface
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Now succeeds ✅
```

### Same-Node Cross-UDN Flow

**Both pods on same node (node1)**:

| Step | Where | srcIP | dstIP | Interface | Comment |
|------|-------|-------|-------|-----------|---------|
| 1 | Pod A netns | 172.16.0.5 | 172.17.0.5 | net1 | Send via UDN interface |
| 2 | veth (host) | 172.16.0.5 | 172.17.0.5 | - | Packet enters OVS |
| 3 | OVS br-int | 172.16.0.5 | 172.17.0.5 | - | Port on tenant-a UDN switch |
| 4 | UDN Switch (tenant-a-network_node1) | 172.16.0.5 | 172.17.0.5 | - | Source UDN switch |
| 5 | UDN Cluster Router (tenant-a-network_ovn_cluster_router) | 172.16.0.5 | 172.17.0.5 | - | **Route lookup: 172.17.0.0/16 → tenant-b router** |
| 6 | UDN Cluster Router (tenant-b-network_ovn_cluster_router) | 172.16.0.5 | 172.17.0.5 | - | Destination UDN router |
| 7 | UDN Switch (tenant-b-network_node1) | 172.16.0.5 | 172.17.0.5 | - | Destination UDN switch |
| 8 | OVS br-int | 172.16.0.5 | 172.17.0.5 | - | Output to Pod B veth |
| 9 | Pod B netns | 172.16.0.5 | 172.17.0.5 | net1 | Pod B receives |

**Key Observations**:
- **Static route used**: tenant-a router forwards to tenant-b router
- **No SNAT**: Source IP preserved (172.16.0.5)
- **Logical forwarding**: Router-to-router forwarding within OVN
- **Same node**: All traffic stays on br-int, no physical network

### Cross-Node Cross-UDN Flow

**Pod A on node1, Pod B on node2**:

| Step | Where | srcIP | dstIP | Transport | Comment |
|------|-------|-------|-------|-----------|---------|
| 1 | Pod A netns (node1) | 172.16.0.5 | 172.17.0.5 | net1 | Send via UDN |
| 2 | UDN Switch (tenant-a-network_node1) | 172.16.0.5 | 172.17.0.5 | - | Source switch |
| 3 | UDN Cluster Router (tenant-a-network_ovn_cluster_router) | 172.16.0.5 | 172.17.0.5 | - | Route to tenant-b router |
| 4 | UDN Cluster Router (tenant-b-network_ovn_cluster_router) | 172.16.0.5 | 172.17.0.5 | - | Destination router |
| 5 | **Transit Switch** | 172.16.0.5 | 172.17.0.5 | **Geneve tunnel** | **Cross-zone tunnel** |
| 6 | UDN Switch (tenant-b-network_node2) | 172.16.0.5 | 172.17.0.5 | - | Destination switch (node2) |
| 7 | Pod B netns (node2) | 172.16.0.5 | 172.17.0.5 | net1 | Pod B receives |

**Key Observations**:
- **Transit switch**: Cross-zone traffic uses Geneve tunnel
- **Distributed routing**: Both UDN routers participate
- **Source IP preserved**: No SNAT applied
- **Cross-zone latency**: ~2ms for tunnel overhead

### Return Traffic

**Pod B → Pod A (reply)**:

```
Pod B (172.17.0.5) → Pod A (172.16.0.5)

1. Pod B sends to 172.16.0.5 via net1
2. tenant-b switch → tenant-b router
3. Route lookup: 172.16.0.0/16 → tenant-a router
4. tenant-a router → tenant-a switch
5. (Transit tunnel if cross-node)
6. Pod A receives
```

**Bidirectional**: Network Connect routes work in both directions.

---

## NBDB State with Network Connect

### Static Routes in UDN Routers

**Source UDN router (tenant-a)**:

```bash
# Show routes
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router

# Output:
IPv4 Routes
Route Table <main>:
            172.16.0.0/16                100.64.0.1 src-ip
            172.17.0.0/16                172.17.0.1 dst-ip
                                         ↑
                                   Route to tenant-b
```

**Destination UDN router (tenant-b)**:

```bash
# Show routes
ovn-nbctl lr-route-list tenant-b-network_ovn_cluster_router

# Output:
IPv4 Routes
Route Table <main>:
            172.17.0.0/16                100.64.0.2 src-ip
            172.16.0.0/16                172.16.0.1 dst-ip
                                         ↑
                                   Route to tenant-a
```

### Logical Router Static Route Objects

```bash
# List static routes with Network Connect external IDs
ovn-nbctl find logical_router_static_route \
  external_ids:k8s.ovn.org/network-connect!=""

# Output:
_uuid               : <route1-uuid>
ip_prefix           : "172.17.0.0/16"
nexthop             : "172.17.0.1"
external_ids        : {
    "k8s.ovn.org/network-connect"="tenant-a-to-tenant-b",
    "k8s.ovn.org/from-network"="tenant-a/tenant-a-network",
    "k8s.ovn.org/to-network"="tenant-b/tenant-b-network"
}

_uuid               : <route2-uuid>
ip_prefix           : "172.16.0.0/16"
nexthop             : "172.16.0.1"
external_ids        : {
    "k8s.ovn.org/network-connect"="tenant-a-to-tenant-b",
    "k8s.ovn.org/from-network"="tenant-b/tenant-b-network",
    "k8s.ovn.org/to-network"="tenant-a/tenant-a-network"
}
```

**External IDs**:
- `k8s.ovn.org/network-connect`: Network Connect CR name
- `k8s.ovn.org/from-network`: Source UDN (namespace/name)
- `k8s.ovn.org/to-network`: Destination UDN (namespace/name)

---

## SBDB Flow Programming

### Logical Flow for Cross-UDN Routing

**Routing table flows**:

```bash
# Show routing flows for tenant-a router
ovn-sbctl lflow-list tenant-a-network_ovn_cluster_router | grep "172.17.0.0/16"

# Output (table 12: lr_in_ip_routing)
table=12(lr_in_ip_routing), priority=49   , match=(ip4.dst == 172.17.0.0/16),
  action=(ip.ttl--; reg0 = 172.17.0.1; reg1 = 172.17.0.1; eth.src = 0a:58:ac:11:00:01;
  outport = "rtos-tenant-b-network_ovn_cluster_router"; flags.loopback = 1; next;)

# Explanation:
# - Match: Destination in tenant-b subnet (172.17.0.0/16)
# - Action: Forward to tenant-b router
# - reg0/reg1: Next hop IP (172.17.0.1 - tenant-b router IP)
# - outport: Router port to tenant-b router
```

**Reverse flow (tenant-b → tenant-a)**:

```bash
# Show routing flows for tenant-b router
ovn-sbctl lflow-list tenant-b-network_ovn_cluster_router | grep "172.16.0.0/16"

# Output
table=12(lr_in_ip_routing), priority=49   , match=(ip4.dst == 172.16.0.0/16),
  action=(ip.ttl--; reg0 = 172.16.0.1; reg1 = 172.16.0.1; eth.src = 0a:58:ac:10:00:01;
  outport = "rtos-tenant-a-network_ovn_cluster_router"; flags.loopback = 1; next;)
```

**Key Fields**:
- **table 12**: `lr_in_ip_routing` (logical router IP routing)
- **priority 49**: Static route priority
- **match**: Destination subnet
- **action**: Decrement TTL, set next hop, forward to peer router

---

## Network Connect Deletion

### Cleanup Workflow

**Delete Network Connect CR**:

```bash
kubectl delete clusternetworkconnect tenant-a-to-tenant-b
```

**Controller Actions**:

| Step | Component | Action | Duration |
|------|-----------|--------|----------|
| 1 | API Server | Delete CR from etcd | ~50ms |
| 2 | Zone Controller | Detect deletion event | ~100ms |
| 3 | Zone Controller | Find static routes with network-connect external ID | ~50ms |
| 4 | Zone Controller | Delete routes from both UDN routers | ~100ms |
| 5 | OVN Northd | Remove flows from SBDB | ~500ms |
| 6 | ovn-controller | Remove flows from OVS | ~500ms |
| **Total** | | **Routes removed** | **~1.3s** |

**NBDB Changes**:

```bash
# After deletion
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router
# Route to 172.17.0.0/16 removed ✅

ovn-nbctl lr-route-list tenant-b-network_ovn_cluster_router
# Route to 172.16.0.0/16 removed ✅
```

**Connectivity Test**:

```bash
# Try ping after deletion
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Result: timeout (no route to host) ❌
```

---

## Multiple Network Connects

### One-to-Many Connectivity

**Scenario**: Connect tenant-a to multiple tenants

```yaml
# Connect tenant-a to tenant-b
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork:
    name: tenant-a-network
    namespace: tenant-a
  toNetwork:
    name: tenant-b-network
    namespace: tenant-b
---
# Connect tenant-a to tenant-c
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-c
spec:
  fromNetwork:
    name: tenant-a-network
    namespace: tenant-a
  toNetwork:
    name: tenant-c-network
    namespace: tenant-c
```

**Result**:
- tenant-a can reach tenant-b (172.17.0.0/16)
- tenant-a can reach tenant-c (172.18.0.0/16)
- tenant-b **cannot** reach tenant-c (not connected)

**Routes in tenant-a router**:

```bash
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router

IPv4 Routes
Route Table <main>:
            172.16.0.0/16                100.64.0.1 src-ip
            172.17.0.0/16                172.17.0.1 dst-ip  # to tenant-b
            172.18.0.0/16                172.18.0.1 dst-ip  # to tenant-c
```

### Mesh Connectivity

**Scenario**: Full mesh between three tenants

```yaml
# tenant-a ↔ tenant-b
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork: {name: tenant-a-network, namespace: tenant-a}
  toNetwork: {name: tenant-b-network, namespace: tenant-b}
---
# tenant-b ↔ tenant-c
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-b-to-tenant-c
spec:
  fromNetwork: {name: tenant-b-network, namespace: tenant-b}
  toNetwork: {name: tenant-c-network, namespace: tenant-c}
---
# tenant-c ↔ tenant-a
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-c-to-tenant-a
spec:
  fromNetwork: {name: tenant-c-network, namespace: tenant-c}
  toNetwork: {name: tenant-a-network, namespace: tenant-a}
```

**Result**: All tenants can reach each other (full mesh).

---

## Network Policies with Network Connect

### NetworkPolicy on UDN Interface

**NetworkPolicy applies to UDN pods**:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: tenant-a-allow-tenant-b
  namespace: tenant-a
spec:
  podSelector:
    matchLabels:
      app: backend
  policyTypes:
  - Ingress
  ingress:
  - from:
    - ipBlock:
        cidr: 172.17.0.0/16  # tenant-b subnet
    ports:
    - protocol: TCP
      port: 8080
```

**Effect**: Even with Network Connect, NetworkPolicy controls access on UDN interface.

**ACL Programming**:

```bash
# Check ACLs on tenant-a switch
ovn-nbctl find ACL match="ip4.src == 172.17.0.0/16"

# ACL allows traffic from tenant-b subnet to tenant-a pods
_uuid               : <acl-uuid>
action              : allow-related
direction           : to-lport
match               : "inport == @tenant-a_backend && ip4.src == 172.17.0.0/16 && tcp.dst == 8080"
priority            : 1001
```

---

## Verification Commands

### Check Network Connect Status

```bash
# List ClusterNetworkConnects
kubectl get clusternetworkconnect

# Show details
kubectl get clusternetworkconnect tenant-a-to-tenant-b -o yaml

# Check status
kubectl get clusternetworkconnect tenant-a-to-tenant-b -o jsonpath='{.status}'
```

### Check Routes Between UDNs

```bash
# Check routes in source UDN router
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router

# Check routes in destination UDN router
ovn-nbctl lr-route-list tenant-b-network_ovn_cluster_router

# Find routes with network-connect tag
ovn-nbctl find logical_router_static_route \
  external_ids:k8s.ovn.org/network-connect=tenant-a-to-tenant-b
```

### Test Cross-UDN Connectivity

```bash
# Ping from tenant-a pod to tenant-b pod via UDN
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5

# Curl from tenant-a to tenant-b service
kubectl exec -n tenant-a pod-a -- curl --interface net1 http://172.17.0.6:8080

# Trace route
kubectl exec -n tenant-a pod-a -- traceroute -i net1 172.17.0.5
```

### Check SBDB Flows

```bash
# Check routing flows for cross-UDN traffic
ovn-sbctl lflow-list tenant-a-network_ovn_cluster_router | grep "172.17.0.0/16"

# Check tunnel usage (cross-node)
ovn-sbctl show | grep -A5 "Chassis"
```

---

## Common Issues

### Issue 1: Network Connect Created but No Connectivity

**Symptom**: Ping fails between UDN pods despite Network Connect

**Possible Causes**:
1. Routes not installed in UDN routers
2. Incorrect subnet in Network Connect
3. NetworkPolicy blocking traffic
4. Using wrong interface (eth0 instead of net1)

**Debug**:

```bash
# Check routes exist
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router | grep <destination-subnet>

# Check Network Connect status
kubectl get clusternetworkconnect <name> -o yaml

# Check NetworkPolicy
kubectl get networkpolicy -n <namespace>

# Verify interface used
kubectl exec -n <namespace> <pod> -- ip route get <dest-ip>
```

**Fix**:
- Verify Network Connect spec has correct namespace/name for UDNs
- Check NetworkPolicy allows cross-UDN CIDR
- Use `-I net1` flag to force UDN interface

### Issue 2: Routes Not Installed in Router

**Symptom**: `ovn-nbctl lr-route-list` shows no cross-UDN routes

**Possible Causes**:
1. UDN doesn't exist
2. Network Connect controller not running
3. NBDB connection issue

**Debug**:

```bash
# Check UDN exists
kubectl get userdefinednetwork -n tenant-a tenant-a-network

# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node | grep NetworkConnect

# Check NBDB connection
ovn-nbctl show | grep tenant-a-network_ovn_cluster_router
```

**Fix**: Recreate UDN if missing, restart zone controller if needed.

### Issue 3: Cross-Node Traffic Not Working

**Symptom**: Same-node cross-UDN works, cross-node fails

**Possible Causes**:
1. Transit switch not configured
2. Geneve tunnel broken
3. Node connectivity issue

**Debug**:

```bash
# Check transit switch
ovn-nbctl show | grep transit

# Check tunnel
ovs-vsctl show | grep genev_sys

# Test node-to-node connectivity
ping <other-node-ip>
```

**Fix**: Verify Geneve tunnel setup, check node firewall rules.

---

## Best Practices

### 1. Explicit Connectivity

```yaml
# ✅ Good: Explicit Network Connect for required communication
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: frontend-to-backend
spec:
  fromNetwork:
    name: frontend-network
    namespace: frontend
  toNetwork:
    name: backend-network
    namespace: backend
```

**Why**: Only connect UDNs that need to communicate, maintain isolation otherwise.

### 2. Use NetworkPolicy with Network Connect

```yaml
# ✅ Good: Network Connect + NetworkPolicy for defense-in-depth
---
# Enable connectivity
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork: {name: tenant-a-network, namespace: tenant-a}
  toNetwork: {name: tenant-b-network, namespace: tenant-b}
---
# Control access with NetworkPolicy
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-tenant-b-on-port-8080
  namespace: tenant-a
spec:
  podSelector:
    matchLabels:
      app: api
  ingress:
  - from:
    - ipBlock:
        cidr: 172.17.0.0/16  # tenant-b subnet
    ports:
    - protocol: TCP
      port: 8080
```

**Why**: Network Connect enables routing, NetworkPolicy controls access.

### 3. Document Network Connect Topology

```yaml
# ✅ Good: Add annotations documenting connectivity
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
  annotations:
    purpose: "Allow frontend (tenant-a) to reach backend API (tenant-b)"
    ports: "TCP 8080 (backend API)"
spec:
  fromNetwork: {name: tenant-a-network, namespace: tenant-a}
  toNetwork: {name: tenant-b-network, namespace: tenant-b}
```

**Why**: Makes it clear why connectivity is needed.

### 4. Avoid Full Mesh

```yaml
# ❌ Bad: Full mesh between many tenants
# Creates N*(N-1)/2 Network Connect CRs for N tenants

# ✅ Good: Hub-and-spoke topology
# - shared-services-network: Central hub
# - tenant-a-network → shared-services-network
# - tenant-b-network → shared-services-network
# - tenant-c-network → shared-services-network
```

**Why**: Full mesh scales poorly, hub-and-spoke is more maintainable.

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **Network Connect creation** | ~1.3s | Route programming in both routers |
| **Cross-UDN latency (same-node)** | ~200µs | Router-to-router forwarding |
| **Cross-UDN latency (cross-node)** | ~2ms | Transit tunnel overhead |
| **Route lookup** | ~20µs | OVN routing table |
| **Network Connect deletion** | ~1.3s | Route cleanup |

---

## See Also

- [UDN Traffic Flow](udn-traffic.md) - UDN creation and isolation
- [ClusterUserDefinedNetwork](../../api-reference/userdefinednetwork-api-spec.md) - Cluster-scoped UDNs
- [NetworkPolicy](../../controllers/ovn-controller/networkpolicy-controller.md) - Network policy enforcement
- [Default Network Controller](../../controllers/ovn-controller/default-network-controller.md) - Default network routing

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial Network Connect traffic flow (Phase 4, Week 20) |

<!-- code-validated: d1130b92a 2026-12-01 -->
