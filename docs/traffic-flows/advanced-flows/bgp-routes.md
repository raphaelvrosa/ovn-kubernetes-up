# BGP Route Advertisement

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document BGP route advertisement for LoadBalancer IPs and EgressIPs

---

## Overview

BGP (Border Gateway Protocol) route advertisement enables external routers to learn routes to Kubernetes Service LoadBalancer IPs and EgressIPs. This allows external traffic to reach services and enables predictable source IPs for egress traffic. OVN-Kubernetes can integrate with BGP implementations like MetalLB or FRRouting to advertise these routes dynamically.

**Key Concepts**:
- **BGP Advertisement**: Announce IP prefixes to external BGP peers
- **LoadBalancer IP**: Service external IP advertised to external routers
- **EgressIP**: Pod egress IP advertised for return traffic routing
- **BGP Peering**: Connection between Kubernetes node and external router
- **Route Advertisement**: Dynamic route updates via BGP updates

**Use Cases**:
- External access to LoadBalancer Services
- External routing to EgressIP sources
- Multi-datacenter connectivity
- On-premises integration

---

## BGP Architecture

### Components

```
┌─────────────────────────────────────────────────────────────┐
│ Kubernetes Cluster                                          │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ Node (BGP Speaker)                                    │  │
│  │                                                       │  │
│  │  ┌──────────────┐         ┌────────────────────┐    │  │
│  │  │ FRRouting    │  BGP    │ OVN-Kubernetes     │    │  │
│  │  │ (BGP daemon) │ ◄─────► │ BGP Controller     │    │  │
│  │  └──────┬───────┘         └────────────────────┘    │  │
│  │         │                                            │  │
│  │         │ BGP Session                                │  │
│  │         │ (AS 64512)                                 │  │
│  └─────────┼────────────────────────────────────────────┘  │
│            │                                               │
└────────────┼───────────────────────────────────────────────┘
             │
             │ BGP Peering (eBGP)
             │ (AS 64512 → AS 65000)
             ▼
    ┌────────────────┐
    │ External Router│
    │ (AS 65000)     │
    │                │
    │ Routes learned:│
    │ - 203.0.113.10 via node1 (EgressIP)
    │ - 203.0.113.20 via node1 (LoadBalancer IP)
    └────────────────┘
```

**Components**:
1. **BGP Controller** (OVN-Kubernetes): Monitors Services and EgressIPs, triggers advertisements
2. **BGP Speaker** (FRRouting/MetalLB): Runs BGP daemon, peers with external routers
3. **External Router**: Receives BGP updates, installs routes

---

## BGP Advertisement Workflow

### LoadBalancer Service Advertisement

**Step-by-step flow**:

| Step | Component | Action | Duration |
|------|-----------|--------|----------|
| 1 | User | Create LoadBalancer Service | - |
| 2 | Cloud Provider | Allocate external IP (203.0.113.20) | ~1-5s |
| 3 | Service Controller | Update Service status with LoadBalancer IP | ~100ms |
| 4 | BGP Controller | Detect Service with LoadBalancer IP | ~100ms |
| 5 | BGP Controller | Select node for IP assignment | ~50ms |
| 6 | BGP Speaker | Advertise route to external peers | ~500ms |
| 7 | External Router | Receive BGP UPDATE, install route | ~100ms |
| 8 | External Router | Forward traffic to node | - |
| **Total** | | **Route advertised** | **~2-6s** |

**Service Example**:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: backend-api
  namespace: backend
spec:
  type: LoadBalancer
  selector:
    app: backend
  ports:
  - port: 80
    targetPort: 8080
status:
  loadBalancer:
    ingress:
    - ip: 203.0.113.20
      # ↑ This IP is advertised via BGP
```

**BGP Advertisement**:

```
BGP UPDATE message:
  Origin: IGP
  AS Path: 64512
  Next Hop: 192.168.1.10 (node1 IP)
  NLRI: 203.0.113.20/32

Route installed on external router:
  203.0.113.20/32 via 192.168.1.10 (node1)
```

### EgressIP Advertisement

**Step-by-step flow**:

| Step | Component | Action | Duration |
|------|-----------|--------|----------|
| 1 | User | Create EgressIP CR | - |
| 2 | Cluster Manager | Assign EgressIP to eligible node | ~5s |
| 3 | Zone Controller | Configure EgressIP on node interface | ~1s |
| 4 | BGP Controller | Detect EgressIP assignment | ~100ms |
| 5 | BGP Speaker | Advertise EgressIP route | ~500ms |
| 6 | External Router | Install route to node with EgressIP | ~100ms |
| **Total** | | **Route advertised** | **~7s** |

**EgressIP Example**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  egressIPs:
  - 203.0.113.10
  podSelector:
    matchLabels:
      env: production
status:
  items:
  - egressIP: 203.0.113.10
    node: node1
    # ↑ node1 advertises this EgressIP via BGP
```

**BGP Advertisement**:

```
BGP UPDATE message:
  Origin: IGP
  AS Path: 64512
  Next Hop: 192.168.1.10 (node1 IP)
  NLRI: 203.0.113.10/32

Route installed on external router:
  203.0.113.10/32 via 192.168.1.10 (node1)
```

**Why advertise EgressIP?**
External routers need to know how to reach the EgressIP for **return traffic** from external destinations.

---

## BGP Configuration

### FRRouting Configuration

**FRRouting (FRR) is a BGP daemon running on nodes**:

```bash
# Install FRR
apt-get install frr

# Enable BGP daemon
sed -i 's/bgpd=no/bgpd=yes/' /etc/frr/daemons

# Start FRR
systemctl start frr
```

**BGP Configuration (`/etc/frr/frr.conf`)**:

```
# FRR configuration
frr version 8.5
frr defaults traditional
hostname node1
log syslog informational

# BGP configuration
router bgp 64512
  bgp router-id 192.168.1.10

  # Peer with external router
  neighbor 192.168.1.1 remote-as 65000
  neighbor 192.168.1.1 description External Router

  # Address family IPv4
  address-family ipv4 unicast
    # Advertise LoadBalancer IPs and EgressIPs
    network 203.0.113.10/32
    network 203.0.113.20/32

    # Redistribute connected routes
    redistribute connected
  exit-address-family

# Line vty
line vty
```

**Key Settings**:
- **Local AS**: 64512 (cluster AS number)
- **Peer AS**: 65000 (external router AS)
- **Router ID**: Node IP (192.168.1.10)
- **Advertised routes**: LoadBalancer IPs and EgressIPs

### MetalLB Configuration

**MetalLB in BGP mode**:

```yaml
apiVersion: metallb.io/v1beta1
kind: BGPAdvertisement
metadata:
  name: ovn-kubernetes-bgp
  namespace: metallb-system
spec:
  # Advertise LoadBalancer IPs
  ipAddressPools:
  - loadbalancer-pool

  # BGP peers
  peers:
  - external-router

  # Communities
  communities:
  - 65000:100
---
apiVersion: metallb.io/v1beta2
kind: BGPPeer
metadata:
  name: external-router
  namespace: metallb-system
spec:
  # Peer ASN
  peerASN: 65000

  # Peer address
  peerAddress: 192.168.1.1

  # Local ASN
  myASN: 64512

  # Source address (node IP)
  sourceAddress: 192.168.1.10
---
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
  name: loadbalancer-pool
  namespace: metallb-system
spec:
  addresses:
  - 203.0.113.0/24
  autoAssign: true
```

**Key Settings**:
- **BGPPeer**: Defines external router peering
- **BGPAdvertisement**: Controls which IPs to advertise
- **IPAddressPool**: Pool of LoadBalancer IPs

---

## BGP Controller Implementation

### Controller Responsibilities

**Location**: `go-controller/pkg/clustermanager/routeadvertisements/`

OVN-Kubernetes does not run a BGP speaker and has no controller that pushes individual routes. The RouteAdvertisements controller runs in **cluster-manager**. For each `RouteAdvertisements` (RA) object it generates per-node `FRRConfiguration` objects; frr-k8s on each node turns those into FRR configuration and FRR advertises the prefixes. LoadBalancer Service IPs are not handled by this controller: they are advertised by the LoadBalancer implementation (for example MetalLB), not by OVN-Kubernetes.

**Key Functions**:

```go
// go-controller/pkg/clustermanager/routeadvertisements/controller.go

func (c *Controller) Start() error {
    // ... reconcile RAs when a selected network goes active or inactive on a node
    controllers := []controllerutil.Reconciler{
        c.frrController,
        c.nadController,
        c.nodeController,
        c.raController,
    }
    if util.IsUplinkEnabled() {
        controllers = append(controllers, c.uplinkStateController)
    }
    if config.OVNKubernetesFeature.EnableEgressIP {
        controllers = append(controllers, c.eipController, c.nsController)
    }
    return controllerutil.Start(controllers...)
}

func (c *Controller) reconcile(ctx context.Context, name string) error {
    // ... wait until this RA's own previous writes are visible in the cache
    ra, err := c.raLister.Get(name)
    // ...
    generated := c.generateFRRConfigurations(ctx, ra)
    hadUpdates, err := c.reconcileRouteAdvertisements(ctx, name, ra, &generated)
    // ...
    if err := c.updateRAStatus(ctx, ra, hadUpdates, generated); err != nil {
        // ...
        return err
    }
    // ... return an error for retryable per-node failures
    return nil
}

// reconcileEgressIPs requeues the RAs that advertise EgressIPs
func (c *Controller) reconcileEgressIPs(_ context.Context, _ string) error {
    // reconcile RAs that advertise EIPs
    ras, err := c.raLister.List(labels.Everything())
    if err != nil {
        return err
    }

    for _, ra := range ras {
        if sets.New(ra.Spec.Advertisements...).Has(ratypes.EgressIP) {
            c.raController.Reconcile(ra.Name)
        }
    }
    // ...
}
```

**Key Operations**:
1. **Watch inputs**: RouteAdvertisements, FRRConfigurations, NADs, Nodes, and (when EgressIP is enabled) EgressIPs and Namespaces. Changes to any of them requeue the affected RAs.
2. **Generate**: `generateFRRConfigurations` selects the networks (NADs) and the template `FRRConfiguration` objects matched by the RA, and builds one `FRRConfiguration` per node and template. With the `PodNetwork` advertisement the node's pod subnets for each selected network are advertised; with the `EgressIP` advertisement the EgressIPs currently assigned to that node (`getEgressIPsByNodesByNetworks`) are advertised.
3. **Apply**: `reconcileRouteAdvertisements` creates, updates and deletes the generated `FRRConfiguration` objects (`updateFRRConfigurations`) and records on the selected NADs which RAs advertise them (`applyNADUpdates`).
4. **Report**: `updateRAStatus` sets the RA's `Accepted` status.

The zone and node components read the NAD annotation written in step 3 to adapt the data path for advertised networks (for example, to stop SNATing advertised pod networks to the node IP).

---

## BGP Peering and Session

### BGP Session Establishment

**BGP session setup**:

```
Node (192.168.1.10)                External Router (192.168.1.1)
      │                                      │
      │  TCP SYN (port 179)                  │
      ├─────────────────────────────────────►│
      │                                      │
      │  TCP SYN-ACK                         │
      │◄─────────────────────────────────────┤
      │                                      │
      │  TCP ACK                             │
      ├─────────────────────────────────────►│
      │                                      │
      │  BGP OPEN (AS 64512)                 │
      ├─────────────────────────────────────►│
      │                                      │
      │  BGP OPEN (AS 65000)                 │
      │◄─────────────────────────────────────┤
      │                                      │
      │  BGP KEEPALIVE                       │
      ├─────────────────────────────────────►│
      │                                      │
      │  BGP KEEPALIVE                       │
      │◄─────────────────────────────────────┤
      │                                      │
      │  Session Established                 │
      │  (State: OpenConfirm → Established)  │
```

**BGP State Machine**:
1. **Idle**: No connection
2. **Connect**: TCP connection attempt
3. **OpenSent**: BGP OPEN sent
4. **OpenConfirm**: BGP OPEN received, KEEPALIVE sent
5. **Established**: Session active, exchanging routes

### BGP Route Advertisement

**After session established, advertise routes**:

```
Node (BGP Speaker)                   External Router
      │                                      │
      │  BGP UPDATE                          │
      │  - NLRI: 203.0.113.20/32             │
      │  - Next Hop: 192.168.1.10            │
      │  - AS Path: 64512                    │
      ├─────────────────────────────────────►│
      │                                      │
      │  BGP UPDATE (ACK)                    │
      │◄─────────────────────────────────────┤
      │                                      │
      │  Route installed:                    │
      │  203.0.113.20/32 via 192.168.1.10    │
```

**BGP UPDATE message fields**:
- **NLRI** (Network Layer Reachability Information): Advertised prefix (203.0.113.20/32)
- **Next Hop**: Node IP (192.168.1.10)
- **AS Path**: AS numbers traversed (64512)
- **Origin**: IGP (Interior Gateway Protocol)

---

## Traffic Flow with BGP

### Scenario: External Client → LoadBalancer Service

**Setup**:
- Service: backend-api (LoadBalancer IP: 203.0.113.20)
- Node: node1 (192.168.1.10)
- BGP advertises: 203.0.113.20/32 via 192.168.1.10
- External client: 198.51.100.50

**Packet Flow Table**:

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | External client | 198.51.100.50 | 203.0.113.20 | Client sends to LoadBalancer IP |
| 2 | External router | 198.51.100.50 | 203.0.113.20 | Route lookup: 203.0.113.20 → 192.168.1.10 |
| 3 | **External router** | 198.51.100.50 | 203.0.113.20 | **Forward to node1 (192.168.1.10)** |
| 4 | Node1 eth0 | 198.51.100.50 | 203.0.113.20 | Packet arrives at node |
| 5 | OVS br-ex | 198.51.100.50 | 203.0.113.20 | External bridge |
| 6 | Gateway Router (GR_node1) | 198.51.100.50 | 203.0.113.20 | **DNAT: 203.0.113.20 → pod IP** |
| 7 | Pod | 198.51.100.50 | 10.128.0.10 | Pod receives (after DNAT) |

**Key Observations**:
- **BGP route**: External router knows to forward 203.0.113.20 to node1
- **DNAT at GR**: Gateway router translates LoadBalancer IP to pod IP
- **Single node**: LoadBalancer IP handled by one node (node1)

### Scenario: EgressIP Return Traffic

**Setup**:
- Pod: 10.128.0.10 (with EgressIP 203.0.113.10)
- Node: node1 (192.168.1.10)
- BGP advertises: 203.0.113.10/32 via 192.168.1.10
- External destination: 198.51.100.50

**Outbound (Pod → External)**:

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | Pod | 10.128.0.10 | 198.51.100.50 | Pod sends |
| 2 | Gateway Router | 10.128.0.10 | 198.51.100.50 | **SNAT: 10.128.0.10 → 203.0.113.10** |
| 3 | External | **203.0.113.10** | 198.51.100.50 | External sees EgressIP as source |

**Return (External → Pod)**:

| Step | Where | srcIP | dstIP | Comment |
|------|-------|-------|-------|---------|
| 1 | External | 198.51.100.50 | 203.0.113.10 | Reply to EgressIP |
| 2 | External router | 198.51.100.50 | 203.0.113.10 | **Route lookup: 203.0.113.10 → 192.168.1.10** |
| 3 | **External router** | 198.51.100.50 | 203.0.113.10 | **Forward to node1 (BGP route)** |
| 4 | Node1 | 198.51.100.50 | 203.0.113.10 | Packet arrives |
| 5 | Gateway Router | 198.51.100.50 | 203.0.113.10 | **un-SNAT: 203.0.113.10 → 10.128.0.10** |
| 6 | Pod | 198.51.100.50 | 10.128.0.10 | Pod receives |

**Key Observations**:
- **BGP enables return traffic**: External router knows where to send packets to EgressIP
- **SNAT on egress**: Pod IP → EgressIP
- **un-SNAT on ingress**: EgressIP → Pod IP (via conntrack)

---

## BGP Failover

### LoadBalancer IP Failover

**Node failure scenario**:

```
Initial state:
  node1 (up) advertises 203.0.113.20/32
  External router: 203.0.113.20 → 192.168.1.10 (node1)

Node1 fails:
  1. BGP session timeout (~180s hold timer)
  2. External router removes route for 203.0.113.20
  3. BGP Controller detects node failure
  4. Selects new node (node2) for LoadBalancer IP
  5. node2 advertises 203.0.113.20/32
  6. External router installs new route: 203.0.113.20 → 192.168.1.20 (node2)

Total failover time: ~3 minutes (BGP hold timer + re-advertisement)
```

**BGP Withdraw**:

```
Node1 (before failure)              External Router
      │                                    │
      │  BGP WITHDRAW                      │
      │  - NLRI: 203.0.113.20/32           │
      ├───────────────────────────────────►│
      │                                    │
      │  Route removed                     │
      │  (203.0.113.20/32 deleted)         │
```

**BGP Re-advertisement**:

```
Node2 (after failover)              External Router
      │                                    │
      │  BGP UPDATE                        │
      │  - NLRI: 203.0.113.20/32           │
      │  - Next Hop: 192.168.1.20 (node2)  │
      ├───────────────────────────────────►│
      │                                    │
      │  Route installed:                  │
      │  203.0.113.20 → 192.168.1.20       │
```

### EgressIP Failover

**EgressIP failover**:

```
Initial:
  node1 advertises 203.0.113.10/32

Node1 fails:
  1. Cluster Manager detects failure (~30s)
  2. Reassigns EgressIP to node2
  3. Zone Controller configures EgressIP on node2
  4. BGP Controller triggers advertisement from node2
  5. node2 advertises 203.0.113.10/32
  6. External router updates route: 203.0.113.10 → 192.168.1.20 (node2)

Total failover time: ~1 minute (30s detection + 30s BGP)
```

---

## Verification Commands

### Check BGP Session

```bash
# FRR - check BGP summary
vtysh -c "show bgp summary"

# Output:
BGP router identifier 192.168.1.10, local AS number 64512
IPv4 Unicast Summary:
Neighbor        V    AS MsgRcvd MsgSent   TblVer  InQ OutQ  Up/Down  State/PfxRcd
192.168.1.1     4 65000     150     145        0    0    0 01:15:23        5
                                                                       ↑
                                                              BGP session up
```

**Fields**:
- **Neighbor**: External router IP (192.168.1.1)
- **AS**: Peer AS number (65000)
- **State/PfxRcd**: Session established, 5 prefixes received

### Check Advertised Routes

```bash
# FRR - show advertised routes to peer
vtysh -c "show bgp neighbor 192.168.1.1 advertised-routes"

# Output:
BGP table version is 10, local router ID is 192.168.1.10
   Network          Next Hop            Metric LocPrf Weight Path
*> 203.0.113.10/32  192.168.1.10             0         32768 i
*> 203.0.113.20/32  192.168.1.10             0         32768 i
                    ↑                        ↑
              Advertised IPs            Next hop (this node)
```

**Routes**:
- `203.0.113.10/32`: EgressIP
- `203.0.113.20/32`: LoadBalancer IP

### Check Routes on External Router

```bash
# On external router - show BGP routes from peer
show bgp ipv4 unicast neighbors 192.168.1.10 routes

# Output:
   Network          Next Hop            Metric LocPrf Weight Path
*> 203.0.113.10/32  192.168.1.10             0             0 64512 i
*> 203.0.113.20/32  192.168.1.10             0             0 64512 i
                    ↑                                        ↑
              Next hop (node1)                        AS path (64512)
```

### Test External Connectivity

```bash
# From external client, test LoadBalancer IP
curl http://203.0.113.20
# Should reach Service

# Test EgressIP (check source IP from pod)
kubectl exec <pod> -- curl -s https://ifconfig.me
# Should return 203.0.113.10 (EgressIP)
```

---

## BGP with ECMP

### Equal-Cost Multi-Path

**Multiple nodes advertise same IP**:

```yaml
# Both node1 and node2 advertise LoadBalancer IP
# External router sees two equal-cost paths

BGP routes on external router:
  203.0.113.20/32 via 192.168.1.10 (node1)  ← Path 1
  203.0.113.20/32 via 192.168.1.20 (node2)  ← Path 2

External router installs both:
  203.0.113.20/32 via 192.168.1.10, 192.168.1.20 (ECMP)
```

**Traffic distribution**:
- External router uses ECMP to load-balance across node1 and node2
- Distribution based on flow hash (src/dst IP, port)

**Configuration**:

```
# FRR - enable ECMP
router bgp 64512
  bgp bestpath as-path multipath-relax
  maximum-paths 4
```

**Benefit**: Higher throughput and redundancy for LoadBalancer Services.

---

## Common Issues

### Issue 1: BGP Session Not Established

**Symptom**: `show bgp summary` shows peer in Idle or Active state

**Possible Causes**:
1. Network connectivity issue
2. Firewall blocking TCP port 179
3. Incorrect AS numbers
4. Peer IP mismatch

**Debug**:

```bash
# Check BGP session state
vtysh -c "show bgp neighbor 192.168.1.1"

# Check TCP connection
tcpdump -i eth0 port 179

# Check firewall
iptables -L -n | grep 179

# Ping peer
ping 192.168.1.1
```

**Fix**: Verify network connectivity, AS numbers, allow TCP port 179.

### Issue 2: Routes Not Advertised

**Symptom**: External router doesn't see routes from node

**Possible Causes**:
1. BGP session not established
2. Route not in FRR routing table
3. BGP export policy blocking advertisement

**Debug**:

```bash
# Check advertised routes
vtysh -c "show bgp neighbor <peer-ip> advertised-routes"

# Check FRR routing table
vtysh -c "show ip route"

# Check BGP Controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-node | grep BGP
```

**Fix**: Verify route in FRR table, check export policy, verify BGP session.

### Issue 3: External Traffic Not Reaching Service

**Symptom**: External client cannot reach LoadBalancer IP

**Possible Causes**:
1. Route not advertised via BGP
2. DNAT not configured on node
3. Service endpoints not ready
4. Firewall on node blocking traffic

**Debug**:

```bash
# Check route on external router
show ip route 203.0.113.20

# Check DNAT rules on node
iptables -t nat -L -n | grep 203.0.113.20

# Check Service endpoints
kubectl get endpoints <service-name>

# Capture traffic on node
tcpdump -i eth0 host 203.0.113.20
```

**Fix**: Verify BGP advertisement, check Service configuration, verify DNAT rules.

---

## Best Practices

### 1. Use Private AS Numbers

```
# ✅ Good: Private AS numbers for cluster
router bgp 64512  # Private AS (64512-65534)
  neighbor 192.168.1.1 remote-as 65000
```

**Why**: Private AS numbers avoid conflicts with public internet.

### 2. Set BGP Timers for Fast Failover

```
# ✅ Good: Short timers for faster failover
router bgp 64512
  neighbor 192.168.1.1 timers 10 30
  # Keepalive: 10s, Hold: 30s (default: 60s, 180s)
```

**Why**: Faster detection of peer failure (30s vs 180s).

### 3. Use Route Reflectors for Scale

```
# ✅ Good: Route reflector for large clusters
router bgp 64512
  neighbor 192.168.1.100 remote-as 64512
  neighbor 192.168.1.100 route-reflector-client
```

**Why**: Reduces full mesh iBGP sessions (N*(N-1)/2 → N).

### 4. Advertise /32 Prefixes

```
# ✅ Good: Advertise specific /32 for LoadBalancer IPs
network 203.0.113.20/32

# ❌ Bad: Aggregate into larger prefix
network 203.0.113.0/24  # Too broad
```

**Why**: /32 provides precise routing to specific node.

---

## Performance Metrics

| Metric | Value | Notes |
|--------|-------|-------|
| **BGP session establishment** | ~5s | TCP handshake + BGP OPEN |
| **Route advertisement** | ~500ms | BGP UPDATE to peer |
| **Route convergence** | ~1s | External router installs route |
| **BGP hold timer** | 180s (default) | Time to detect peer failure |
| **Fast failover (custom timers)** | 30s | With keepalive=10s, hold=30s |
| **ECMP route lookup** | ~50µs | Hash-based next-hop selection |

---

## See Also

- [EgressIP Traffic Flow](../egress-traffic/egressip-traffic.md) - EgressIP and SNAT
- [Service Load Balancing](../service-loadbalancing/index.md) - LoadBalancer Services

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial BGP route advertisement (Phase 4, Week 20) |

<!-- code-validated: d1130b92a 2026-12-01 -->
