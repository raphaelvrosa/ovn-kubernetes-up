# EgressIP Node Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Node-Level (ovnkube-node)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-egress-ip`

---

## Overview

The **EgressIP Node Controller** configures node-level infrastructure to support EgressIP functionality for secondary host network interfaces. It assigns EgressIP addresses to physical interfaces, configures routing tables, creates IP routing rules, and programs nftables SNAT map elements to ensure selected pods egress traffic appears to originate from the assigned EgressIP address.

### Purpose

- **IP Address Assignment**: Add EgressIP addresses to secondary network interfaces
- **Routing Configuration**: Create per-interface routing tables with routes to external networks
- **IP Routing Rules**: Direct pod traffic to correct routing table based on source IP
- **SNAT Configuration**: Add nftables map elements (table `inet ovn-kubernetes`, chain `egress-ip-snat`) to SNAT pod traffic to EgressIP address
- **Node Annotation**: Track assigned EgressIPs in node annotations for monitoring
- **Multi-NIC Support**: Support EgressIP on multiple network interfaces simultaneously

### Key Characteristics

| Property | Value |
|----------|-------|
| **Controller Name** | `egressip-node-controller` |
| **Package** | `go-controller/pkg/node/controllers/egressip` |
| **Pod** | `ovnkube-node` |
| **Container** | `ovnkube-controller` |
| **Deployment** | DaemonSet (1 per node) |
| **Scope** | Node-local (configures local interfaces, routes, IP rules, nftables) |
| **Metrics Port** | 9107 (shared with node controllers) |
| **Sub-Managers** | Route Manager, IP Rule Manager, NFT Element Manager, Link Manager |

---

## Architecture

### High-Level Design

```mermaid
graph TB
    subgraph "Kubernetes API"
        EIP[EgressIP CRD]
        NS[Namespaces]
        PODS[Pods]
        NODE[Node]
    end

    subgraph "EgressIP Node Controller"
        CTRL[Controller]
        EIP_Q[EgressIP Queue]
        NS_Q[Namespace Queue]
        POD_Q[Pod Queue]
        CACHE[State Cache]
    end

    subgraph "Sub-Managers"
        LINK_MGR[Link Manager<br/>IP addresses]
        ROUTE_MGR[Route Manager<br/>routing tables]
        RULE_MGR[IP Rule Manager<br/>policy routing]
        IPT_MGR[NFT Element Manager<br/>SNAT map elements]
    end

    subgraph "Node Infrastructure"
        ETH1[eth1<br/>192.168.1.100]
        ETH2[eth2<br/>10.0.0.50]
        RT1[Routing Table 1001<br/>eth1 routes]
        RT2[Routing Table 1002<br/>eth2 routes]
        RULES[IP Rules<br/>priority 6000]
        IPT[nftables chain egress-ip-snat<br/>maps egress-ip-snat-v4/v6]
    end

    EIP -->|Watch| EIP_Q
    NS -->|Watch| NS_Q
    PODS -->|Watch| POD_Q

    EIP_Q -->|Process| CTRL
    NS_Q -->|Process| CTRL
    POD_Q -->|Process| CTRL

    CTRL -->|Update state| CACHE
    CTRL -->|Configure| LINK_MGR
    CTRL -->|Configure| ROUTE_MGR
    CTRL -->|Configure| RULE_MGR
    CTRL -->|Configure| IPT_MGR

    LINK_MGR -->|Add IP| ETH1
    LINK_MGR -->|Add IP| ETH2
    ROUTE_MGR -->|Add routes| RT1
    ROUTE_MGR -->|Add routes| RT2
    RULE_MGR -->|Add rules| RULES
    IPT_MGR -->|Add SNAT| IPT

    CTRL -->|Update annotation| NODE

    classDef controller fill:#326CE5,stroke:#fff,stroke-width:2px,color:#fff
    classDef manager fill:#AA66CC,stroke:#fff,stroke-width:2px,color:#fff
    classDef infra fill:#FF6F00,stroke:#fff,stroke-width:2px,color:#fff
    classDef resource fill:#00C851,stroke:#fff,stroke-width:2px,color:#fff

    class CTRL,EIP_Q,NS_Q,POD_Q,CACHE controller
    class LINK_MGR,ROUTE_MGR,RULE_MGR,IPT_MGR manager
    class ETH1,ETH2,RT1,RT2,RULES,IPT infra
    class EIP,NS,PODS,NODE resource
```

### Component Interactions

```mermaid
sequenceDiagram
    participant API as Kubernetes API
    participant CTRL as EgressIP Controller
    participant LINK as Link Manager
    participant ROUTE as Route Manager
    participant RULE as IP Rule Manager
    participant IPT as NFT Element Manager
    participant LINUX as Linux Kernel

    Note over API,LINUX: EgressIP Assignment
    API->>CTRL: EgressIP.status.items: node=worker-1, egressIP=192.168.1.100
    CTRL->>CTRL: Find matching namespaces (namespace selector)
    CTRL->>CTRL: Find matching pods (pod selector + namespace)
    CTRL->>CTRL: Find link for 192.168.1.100 (same subnet)
    CTRL->>CTRL: Generate configuration (addr, routes, rules, SNAT map elements)

    Note over CTRL,LINUX: Apply Configuration
    CTRL->>LINK: AddAddress(192.168.1.100, eth1)
    LINK->>LINUX: ip addr add 192.168.1.100/24 dev eth1

    CTRL->>ROUTE: Add routes (table 1001)
    ROUTE->>LINUX: ip route add default via 192.168.1.1 dev eth1 table 1001
    ROUTE->>LINUX: ip route add 10.96.0.0/12 via 169.254.169.4 dev breth0 table 1001

    CTRL->>RULE: Add IP rules (priority 6000)
    RULE->>LINUX: ip rule add from 10.244.1.5 table 1001 priority 6000

    CTRL->>IPT: Add SNAT map element
    IPT->>LINUX: nft add element inet ovn-kubernetes egress-ip-snat-v4 \<br/>{ 10.244.1.5 . eth1 : 192.168.1.100 }

    CTRL->>API: Update node annotation (k8s.ovn.org/secondary-host-egress-ips)

    Note over API,LINUX: Pod Traffic Flow
    LINUX->>LINUX: Pod 10.244.1.5 sends packet to 8.8.8.8
    LINUX->>LINUX: IP rule match: from 10.244.1.5 → table 1001
    LINUX->>LINUX: Route lookup in table 1001 → via eth1
    LINUX->>LINUX: nftables SNAT: 10.244.1.5 → 192.168.1.100
    LINUX->>LINUX: Packet egresses eth1 with src=192.168.1.100
```

---

## Reconciliation Logic

### Controller Algorithm

```
1. STARTUP
   ├─ Wait for informer sync (EgressIP, Namespace, Pod)
   ├─ Start sub-managers
   │  ├─ NFT Element Manager (SNAT map elements)
   │  └─ IP Rule Manager (owns priority 6000)
   ├─ initNFTables: create chain egress-ip-snat and maps egress-ip-snat-v4/v6,
   │  connmark chain egress-ip-connmark (LGW mode only),
   │  and chain egress-ip-sec-filter (drops pod traffic not yet SNATed)
   ├─ Create IP rule for node IP fwmark, priority 4999 (LGW mode only)
   ├─ Migrate address labels to the node annotation
   ├─ Repair node (cleanup stale configuration)
   └─ Start workers (3 queues: EgressIP, Namespace, Pod)

2. EGRESSIP EVENT (add/update/delete)
   ├─ Fetch EgressIP from lister
   ├─ Process EgressIP
   │  ├─ For each status.items entry:
   │  │  ├─ Check if assigned to this node
   │  │  ├─ Check if IP is on OVN network (skip if true)
   │  │  ├─ Find link on same network as EgressIP
   │  │  └─ If found: select this EgressIP (max 1 per EgressIP object)
   │  ├─ List namespaces matching namespace selector
   │  ├─ List pods matching pod selector in selected namespaces
   │  ├─ Filter pods (exclude host-networked, completed, not scheduled)
   │  ├─ Filter pods (UDN pods not supported)
   │  └─ Generate configuration
   │     ├─ Pod-specific: IP rules, nftables SNAT map element (per pod IP)
   │     └─ EgressIP-specific: IP address, routes
   ├─ Compare with existing state (cache)
   └─ Update node configuration
      ├─ Delete stale pod configs (IP rules, SNAT map elements)
      ├─ Delete stale EgressIP address (if IP changed or deleted)
      ├─ Delete stale routes (if no other EgressIP on same link)
      ├─ Add new pod configs (IP rules, SNAT map elements)
      ├─ Add EgressIP address to link
      ├─ Add routes to routing table
      └─ Update node annotation

3. NAMESPACE EVENT (add/update/delete)
   ├─ Find affected EgressIPs (using referencedObjects cache)
   └─ For each affected EgressIP: Queue.Add(egressIP.Name)

4. POD EVENT (add/update/delete)
   ├─ Find affected EgressIPs (using referencedObjects cache)
   └─ For each affected EgressIP: Queue.Add(egressIP.Name)

5. ERROR HANDLING
   ├─ Retry with rate limiting (max 15 retries)
   ├─ Fast-slow rate limiter: 1s initial, 5s after 5 failures
   └─ After 15 retries: drop from queue, log error
```

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Initializing: Controller Start

    Initializing --> StartingManagers: Sub-managers created
    StartingManagers --> ConfiguringNFTables: Managers started
    ConfiguringNFTables --> ConfiguringIPRules: Chains and maps created
    ConfiguringIPRules --> Repairing: IP rule for node IP added
    Repairing --> Running: Stale config cleaned up

    Running --> ProcessingEIP: EgressIP event
    ProcessingEIP --> FindingLink: Parse status.items
    FindingLink --> SelectingNamespaces: Link found for EgressIP
    FindingLink --> Running: No link found (skip)
    SelectingNamespaces --> SelectingPods: Namespace selector matched
    SelectingPods --> GeneratingConfig: Pod selector matched
    GeneratingConfig --> ComparingState: Config generated

    ComparingState --> DeletingStale: State differs
    ComparingState --> Running: State identical (no-op)

    DeletingStale --> DeletingPodConfigs: Compare existing vs new
    DeletingPodConfigs --> DeletingAddress: Pod configs removed
    DeletingAddress --> DeletingRoutes: EgressIP address removed (if changed)
    DeletingRoutes --> ApplyingNew: Stale routes removed

    ApplyingNew --> AddingPodConfigs: Apply new pod configs
    AddingPodConfigs --> AddingAddress: IP rules + SNAT map elements added
    AddingAddress --> AddingRoutes: EgressIP IP added to link
    AddingRoutes --> UpdatingAnnotation: Routes added to table
    UpdatingAnnotation --> UpdatingCache: Node annotation updated
    UpdatingCache --> Running: State cache updated

    ProcessingEIP --> Error: Link not found / Config error
    AddingPodConfigs --> Error: IP rule add failed
    AddingAddress --> Error: Link add address failed
    AddingRoutes --> Error: Route add failed

    Error --> Retrying: < 15 retries
    Error --> Dropped: >= 15 retries
    Retrying --> ProcessingEIP: Retry with backoff
    Dropped --> Running: Log error, give up

    Running --> Shutdown: Stop channel closed
    Shutdown --> [*]
```

### Concurrency Model

**Workers**:
- 3 work queues (EgressIP, Namespace, Pod)
- Configurable worker threads (default: 1)
- Namespace/Pod events trigger EgressIP reconciliation

**State Management**:
- State cache: `syncmap.SyncMap[*state]` (thread-safe)
- Referenced objects cache: protected by `referencedObjectsLock` (RWMutex)
- Sub-managers handle retry and reconciliation independently

**Rate Limiting**:
- Fast-slow rate limiter: 1s → 5s after 5 failures
- Max 15 retries per item
- Per-queue rate limiting (independent)

---

## Detailed Components

### 1. EgressIP Address Assignment

**Purpose**: Add EgressIP address to network interface.

**Link Selection** (longest-prefix-match over the addresses of all local links):
```go
func findLinkOnSameNetworkAsIP(ip net.IP, v4, v6 bool) (bool, netlink.Link, error) {
    found, link, err := findLinkOnSameNetworkAsIPUsingLPM(ip, v4, v6)
    if err != nil {
        return false, nil, fmt.Errorf("failed to find network to host IP %s: %v", ip.String(), err)
    }
    return found, link, nil

}
```

**Address Addition** (end of `updateEIP`, after stale pod configs, address and routes were removed):
```go
if update != nil && update.eIPConfig != nil && update.eIPConfig.addr != nil && len(update.eIPConfig.routes) > 0 {
    // ... c.applyPodConfig() for every selected pod ...
    if err := c.addIPToAnnotation(update.eIPConfig.addr.IP.String()); err != nil {
        return fmt.Errorf("failed to add egress IP address to annotation: %v", err)
    }
    if err := c.linkManager.AddAddress(*update.eIPConfig.addr); err != nil {
        return fmt.Errorf("failed to add address to link: %v", err)
    }
    existing.eIPConfig.addr = update.eIPConfig.addr
    for _, routeToAdd := range update.eIPConfig.routes {
        if err := c.routeManager.Add(routeToAdd); err != nil {
            return err
        }
    }
    existing.eIPConfig.routes = update.eIPConfig.routes
}
```

**Example Configuration**:
```bash
# EgressIP 192.168.1.100 assigned to eth1
ip addr show eth1
# eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
#     inet 192.168.1.10/24 scope global eth1     # Primary IP
#     inet 192.168.1.100/32 scope global eth1    # EgressIP (added)
```

---

### 2. Routing Tables

**Purpose**: Create per-interface routing tables for EgressIP traffic.

**Routing Table ID Calculation** (`go-controller/pkg/util/net.go`):
```go
func CalculateRouteTableID(ifIndex int) int {
    return ifIndex + config.OvnKubeNode.RoutingTableIDStart
}

// config.OvnKubeNode.RoutingTableIDStart defaults to 1000
// (--ovnkube-node-routing-table-id-start).
// Example:
// eth1 ifIndex = 3 → routeTableID = 1003
// eth2 ifIndex = 4 → routeTableID = 1004
```

**Route Generation**:
```go
func generateRoutesForLink(link netlink.Link, isV6 bool) ([]netlink.Route, error) {
    routeTable := 254 // main table number
    // check if device is a slave to a VRF device and if so, use VRF devices associated routing table to lookup routes instead of main table
    if isVRFSlaveDevice(link) {
        vrfLink, err := util.GetNetLinkOps().LinkByIndex(link.Attrs().MasterIndex)
        if err != nil {
            return nil, fmt.Errorf("failed to get VRF link from interface index %d: %w", link.Attrs().MasterIndex, err)
        }
        vrf, ok := vrfLink.(*netlink.Vrf)
        if !ok {
            actualType := reflect.TypeOf(vrfLink)
            return nil, fmt.Errorf("expected link %s to be type VRF, instead received type %s", vrfLink.Attrs().Name, actualType)
        }
        routeTable = int(vrf.Table)
    }
    filterRoute, filterMask := filterRouteByLinkTable(link.Attrs().Index, routeTable)
    linkRoutes, err := util.GetNetLinkOps().RouteListFiltered(util.GetIPFamily(isV6), filterRoute, filterMask)
    if err != nil {
        return nil, fmt.Errorf("failed to get routes for link %s: %v", link.Attrs().Name, err)
    }
    linkRoutes = ensureAtLeastOneDefaultRoute(linkRoutes, link.Attrs().Index, isV6)
    overwriteRoutesTableID(linkRoutes, util.CalculateRouteTableID(link.Attrs().Index))
    clearSrcFromRoutes(linkRoutes)
    return linkRoutes, nil
}
```

**Example Routes** (table 1003 for eth1):
```bash
ip route show table 1003

# Default route (copied from main table)
default via 192.168.1.1 dev eth1

# Service CIDR route (for pod → service traffic)
10.96.0.0/12 via 169.254.169.4 dev breth0

# Direct subnet route
192.168.1.0/24 dev eth1 scope link
```

**Route Application**:
```go
for _, routeToAdd := range update.eIPConfig.routes {
    if err := c.routeManager.Add(routeToAdd); err != nil {
        return err
    }
}
```

---

### 3. IP Routing Rules

**Purpose**: Direct pod traffic to per-interface routing table based on source IP.

**Rule Generation**:
```go
func generateIPRule(srcIP net.IP, isIPv6 bool, ifIndex int) iprulemanager.IPRule {
    family := netlink.FAMILY_V4
    if isIPv6 {
        family = netlink.FAMILY_V6
    }
    addr, _ := netip.AddrFromSlice(srcIP)
    addr = addr.Unmap()
    return iprulemanager.IPRule{
        Table:    util.CalculateRouteTableID(ifIndex),
        Priority: rulePriority,
        Family:   family,
        Src:      netip.PrefixFrom(addr, addr.BitLen()),
    }
}
```

**Example IP Rules**:
```bash
ip rule list

# Priority 6000: Pod traffic → per-interface table
6000:	from 10.244.1.5 lookup 1003       # Pod 1 → eth1 table
6000:	from 10.244.1.6 lookup 1003       # Pod 2 → eth1 table
6000:	from 10.244.1.7 lookup 1004       # Pod 3 → eth2 table
```

**Local Gateway Mode** (special handling):

```go
// Priority 4999 (ruleFwMarkPriority): bypass EgressService (5000) and EgressIP (6000)
// rules for traffic to node IPs, marked with fwmark 1008 (types.EgressIPConnmarkMark)
func getNodeIPFwMarkIPRule(ipFamily int) iprulemanager.IPRule {
    return iprulemanager.IPRule{
        Priority: ruleFwMarkPriority,
        Mark:     types.EgressIPConnmarkMark,
        Table:    254, // main
        Family:   ipFamily,
    }
}
```

**Why Priority 4999?**:
- In Local Gateway Mode, return traffic from cluster nodes has fwmark 1008
- Must use main routing table (not EgressIP table) to avoid RP filter failures
- Priority 4999 is evaluated before the EgressService (5000) and EgressIP (6000) rules
- A rule left at the former priority 5999 by an older version is removed on startup (`cleanupLegacyNodeIPFwMarkRules`)

---

### 4. nftables SNAT

**Purpose**: SNAT pod traffic to EgressIP address.

**Chain and Map Setup** (`initNFTables` in `nftables.go`, table `inet ovn-kubernetes`):
```go
tx.Add(&knftables.Chain{
    Name:     types.EgressIPNFTablesChainName, // "egress-ip-snat"
    Type:     knftables.PtrTo(knftables.NATType),
    Hook:     knftables.PtrTo(knftables.PostroutingHook),
    Priority: knftables.PtrTo(knftables.SNATPriority),
})
tx.Flush(&knftables.Chain{Name: types.EgressIPNFTablesChainName})

if c.v4 {
    tx.Add(&knftables.Map{
        Name: types.EgressIPNFTablesMapV4, // "egress-ip-snat-v4"
        Type: "ipv4_addr . ifname : ipv4_addr",
    })
    tx.Add(&knftables.Rule{
        Chain: types.EgressIPNFTablesChainName,
        Rule:  knftables.Concat("snat to", "ip saddr . meta oifname map", "@", types.EgressIPNFTablesMapV4),
    })
}
// ... same for IPv6 with types.EgressIPNFTablesMapV6 ("egress-ip-snat-v6") ...
```

**SNAT Element per Pod IP** (`generatePodConfig` fills the key and value, `applyPodConfig` programs it):
```go
func generatePodConfig(podIPs []net.IP, link netlink.Link, eIP net.IP, isEIPV6 bool) *podIPConfigList {
    newPodIPConfigs := newPodIPConfigList()
    for _, podIP := range podIPs {
        isPodIPv6 := utilnet.IsIPv6(podIP)
        if isPodIPv6 != isEIPV6 {
            continue
        }
        ipConfig := newPodIPConfig()
        ipConfig.snatKey = podIP.String()
        ipConfig.snatValue = eIP.String()
        ipConfig.ifName = link.Attrs().Name
        ipConfig.ipRule = generateIPRule(podIP, isPodIPv6, link.Attrs().Index)
        ipConfig.v6 = isPodIPv6
        newPodIPConfigs.elems = append(newPodIPConfigs.elems, ipConfig)
    }
    return newPodIPConfigs
}

// in applyPodConfig, after the IP rule was added:
if err := c.nftElementManager.Add(&knftables.Element{
    Map:   mapName, // egress-ip-snat-v4 or egress-ip-snat-v6
    Key:   []string{newPodIPConfig.snatKey, newPodIPConfig.ifName},
    Value: []string{newPodIPConfig.snatValue},
}); err != nil {
    // ...
}
```

**Example nftables State**:
```bash
nft list map inet ovn-kubernetes egress-ip-snat-v4

# SNAT pod traffic egressing eth1 to 192.168.1.100
# elements = { 10.244.1.5 . "eth1" : 192.168.1.100,
#              10.244.1.6 . "eth1" : 192.168.1.100,
#              10.244.1.7 . "eth2" : 10.0.0.50 }
```

**Local Gateway Mode** (additional chain `egress-ip-connmark`, prerouting hook at mangle priority):

```go
tx.Add(&knftables.Rule{
    Chain: types.EgressIPNFTablesConnmarkChainName,
    // restore conntrack mark to packet mark (for RP filter)
    Rule: knftables.Concat("meta mark", 0, "meta mark set ct mark"),
})
tx.Add(&knftables.Rule{
    Chain: types.EgressIPNFTablesConnmarkChainName,
    // save packet mark to conntrack (for return traffic)
    Rule: knftables.Concat("meta mark", types.EgressIPConnmarkMark, "ct mark set meta mark"),
})
```

`initNFTables` also creates the chain `egress-ip-sec-filter` (postrouting, priority `srcnat + 1`), which drops marked traffic from cluster pod CIDRs that has not been SNATed yet.

---

### 5. Node Annotation Management

**Purpose**: Track assigned EgressIPs in node annotations for monitoring and debugging.

**Annotation Name**: `k8s.ovn.org/secondary-host-egress-ips`

**Add IP to Annotation**:
```go
func (c *Controller) addIPToAnnotation(ip string) error {
    if !isValidIP(ip) {
        return fmt.Errorf("invalid IP %q", ip)
    }
    return retry.OnError(retry.DefaultRetry, util.IsNodeAnnotationPatchRetryable, func() error {
        node, err := c.nodeLister.Get(c.nodeName)
        if err != nil {
            return err
        }
        existingIPs, err := util.ParseNodeSecondaryHostEgressIPsAnnotation(node)
        if err != nil {
            if util.IsAnnotationNotSetError(err) {
                existingIPs = sets.New[string]()
            } else {
                return fmt.Errorf("failed to parse annotation key %q from node object: %v", util.OVNNodeSecondaryHostEgressIPs, err)
            }
        }
        if existingIPs.Has(ip) {
            return nil
        }
        existingIPs.Insert(ip)
        patch, err := json.Marshal(existingIPs.UnsortedList())
        if err != nil {
            return err
        }
        nodeToUpdate := node.DeepCopy()
        if nodeToUpdate.Annotations == nil {
            nodeToUpdate.Annotations = map[string]string{}
        }
        nodeToUpdate.Annotations[util.OVNNodeSecondaryHostEgressIPs] = string(patch)
        return c.kube.PatchNodeStatusAnnotations(context.TODO(), node, nodeToUpdate)
    })
}
```

**Remove IP from Annotation**: `deleteIPFromAnnotation` is the mirror image of `addIPToAnnotation` (removes the IP from the set and patches the annotation).

**Example Annotation**:
```yaml
apiVersion: v1
kind: Node
metadata:
  annotations:
    k8s.ovn.org/secondary-host-egress-ips: '["192.168.1.100","10.0.0.50"]'
```

---

### 6. Repair/Cleanup Logic

**Purpose**: Clean up stale configuration on controller startup.

**Repair Process** (`repairNode`, abbreviated):
```go
func (c *Controller) repairNode() error {
    // 1. Gather assigned resources
    assignedAddr := sets.New[addrLink]()    // addresses listed in the node annotation and present on links
    assignedIPRoutes := sets.New[string]()  // routes in the per-interface routing tables
    assignedIPRules := sets.New[string]()   // IP rules at priority 6000
    // ...

    // 2. Gather expected resources (from EgressIP CRDs)
    expectedAddrs := sets.New[addrLink]()
    expectedIPRoutes := sets.New[string]()
    expectedIPRules := sets.New[string]()
    expectedV4Elems := map[string]snatElem{} // podIP -> {egressIP, ifName}
    expectedV6Elems := map[string]snatElem{} // podIP -> {egressIP, ifName}
    egressIPs, err := c.getAllEIPs()
    // ... for each status item assigned to this node: find the link, generate
    //     routes, select namespaces and pods, fill the expected sets ...

    // 3. Delete stale resources
    staleAddresses := assignedAddr.Difference(expectedAddrs)
    if err := c.removeStaleAddresses(staleAddresses, assignedAddrStrToAddrs); err != nil {
        return fmt.Errorf("failed to remove stale Egress IP address(es) (%+v): %v", staleAddresses, err)
    }
    staleIPRoutes := assignedIPRoutes.Difference(expectedIPRoutes)
    if err := c.removeStaleIPRoutes(staleIPRoutes, assignedIPRouteStrToRoutes); err != nil {
        return fmt.Errorf("failed to remove stale IP route(s) (%+v): %v", staleIPRoutes, err)
    }
    staleIPRules := assignedIPRules.Difference(expectedIPRules)
    if err := c.removeStaleIPRules(staleIPRules, assignedIPRulesStrToRules); err != nil {
        return fmt.Errorf("failed to remove stale IP rule(s) (%+v): %v", staleIPRules, err)
    }

    // 4. Repair nftables: recreate chains/maps/rules, then hand the expected
    //    SNAT elements to the element manager, which removes stale elements
    //    from the maps it owns
    if err := c.initNFTables(); err != nil {
        return fmt.Errorf("failed to repair nftables: %w", err)
    }
    // ...
    if err := c.nftElementManager.OwnMaps(ownedMaps, expectedElems...); err != nil {
        // ...
    }
    return nil
}
```

**When is Repair Needed?**:
- Controller crash/restart (stale config left behind)
- EgressIP object deleted while controller down
- Manual intervention (admin deleted EgressIP without updating CRD)

---

## Configuration

### Feature Flags

**Required**:
```yaml
# Enable EgressIP feature
--enable-egress-ip=true
```

**Exclusion**:
```yaml
# EgressIP for secondary host interfaces NOT supported on cloud providers
# (cloud providers use OVN network for EgressIP)
# Platform types that skip node controller: AWS, Azure, GCP, OpenStack
```

### Gateway Mode Considerations

**Shared Gateway Mode**:
- Standard configuration
- No special handling

**Local Gateway Mode**:
- Additional nftables chain `egress-ip-connmark` (mark save/restore)
- Additional IP rule at priority 4999 (for node IP fwmark)
- Sysctl: `net.ipv4.conf.all.src_valid_mark=1`

**Configuration**:
```yaml
args:
  - --gateway-mode=local  # or shared (default)
```

### Network Interface Requirements

**Interface Selection**:
- Must have IP address
- Must be on same subnet as EgressIP
- Must not be OVN management interface (`ovn-k8s-mp*`)
- Can be VRF slave (routes copied from VRF table)

**Example**:
```bash
# Node has two interfaces
ip addr
# eth1: 192.168.1.10/24  → Can host EgressIPs in 192.168.1.0/24
# eth2: 10.0.0.10/24     → Can host EgressIPs in 10.0.0.0/24
```

---

## Testing

### Unit Tests

**Test File**: `go-controller/pkg/node/controllers/egressip/egressip_test.go`

**Test Scenarios**:
1. EgressIP assignment to single pod
2. EgressIP assignment to multiple pods
3. EgressIP reassignment (different IP)
4. EgressIP deletion
5. Namespace selector changes
6. Pod selector changes
7. Multi-interface EgressIP

**Running Tests**:
```bash
make test GINKGO_FOCUS="EgressIP Node Controller"
```

### Manual Testing

**Verify IP Address**:
```bash
# Check EgressIP added to interface
ip addr show eth1 | grep 192.168.1.100
# inet 192.168.1.100/32 scope global eth1

# Check node annotation
kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/secondary-host-egress-ips}'
# ["192.168.1.100"]
```

**Verify Routing Table**:
```bash
# Check routing table exists
ip route show table 1003
# default via 192.168.1.1 dev eth1
# 10.96.0.0/12 via 169.254.169.4 dev breth0
# 192.168.1.0/24 dev eth1 scope link
```

**Verify IP Rules**:
```bash
# Check IP rules created
ip rule list | grep 6000
# 6000:	from 10.244.1.5 lookup 1003
```

**Verify nftables**:
```bash
# Check SNAT map elements
nft list map inet ovn-kubernetes egress-ip-snat-v4
# elements = { 10.244.1.5 . "eth1" : 192.168.1.100 }
```

**Test Traffic**:
```bash
# From pod, test egress IP
kubectl exec <pod> -- curl -s https://ifconfig.me
# Should return: 192.168.1.100

# Check conntrack
conntrack -L | grep 192.168.1.100
```

---

## Metrics & Observability

### Prometheus Metrics

**Metric Endpoint**: `http://<node-ip>:9107/metrics`

**Controller Metrics**:
```
# Work queue depth
workqueue_depth{name="eipeip"} 0
workqueue_depth{name="eipnamespace"} 0
workqueue_depth{name="eippods"} 0

# Work queue processing
workqueue_adds_total{name="eipeip"} 15
workqueue_retries_total{name="eipeip"} 2

# Sub-manager metrics
route_manager_routes_total 42
ip_rule_manager_rules_total 8
```

### Logs

**Startup**:
```
I0417 10:00:00.000001       1 egressip.go:193] Starting Egress IP Controller
I0417 10:00:01.100000       1 iprulemanager.go:89] IP rule manager owning priority 6000
```

**EgressIP Processing**:
```
I0417 10:05:30.123456       1 egressip.go:456] Processing EgressIP my-egressip: found link eth1 for IP 192.168.1.100
I0417 10:05:30.234567       1 egressip.go:567] Selected 3 pods for EgressIP my-egressip
I0417 10:05:30.345678       1 egressip.go:802] Adding address 192.168.1.100 to link eth1
I0417 10:05:30.456789       1 egressip.go:807] Adding 5 routes to table 1003
I0417 10:05:30.567890       1 egressip.go:849] Adding IP rule: from 10.244.1.5 table 1003
```

**Errors**:
```
E0417 10:05:30.123456       1 egressip.go:554] Failed to find link for EgressIP my-egressip IP 192.168.1.100
W0417 10:05:30.234567       1 egressip.go:802] Failed to add address to link: address already exists
```

---

## Troubleshooting

### Scenario 1: EgressIP Not Assigned to Interface

**Symptoms**:
- EgressIP status shows node assignment
- IP address not visible on interface
- Node annotation missing EgressIP

**Diagnosis**:
```bash
# Check EgressIP status
kubectl get egressip my-egressip -o yaml | grep -A5 status

# Check interface
ip addr show eth1 | grep <egressip>

# Check node annotation
kubectl get node worker-1 -o jsonpath='{.metadata.annotations}'

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep EgressIP
```

**Common Causes**:
1. No interface on same subnet as EgressIP
2. Link manager failed to add address
3. Controller not running or crashed

**Resolution**:
```bash
# 1. Verify interface exists on same subnet
ip addr show | grep "inet.*192.168.1"

# 2. Manually add address (temporary)
ip addr add 192.168.1.100/32 dev eth1

# 3. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 2: IP Rules Not Created

**Symptoms**:
- Traffic not using EgressIP
- No IP rules at priority 6000
- Pod traffic using main routing table

**Diagnosis**:
```bash
# Check IP rules
ip rule list | grep 6000

# Check pod IP
kubectl get pod <pod> -o wide

# Check controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<pod> -c ovnkube-controller | grep "IP rule"
```

**Common Causes**:
1. IP rule manager not started
2. Failed to add IP rule (permission denied)
3. Pod not selected by EgressIP selectors

**Resolution**:
```bash
# 1. Check pod matches selectors
kubectl get egressip my-egressip -o yaml

# 2. Manually add IP rule (temporary)
ip rule add from 10.244.1.5 table 1003 priority 6000

# 3. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 3: SNAT Rules Missing

**Symptoms**:
- Traffic uses correct routing table
- But source IP not SNATed to EgressIP
- Outbound traffic has pod IP as source

**Diagnosis**:
```bash
# Check nftables SNAT chain
nft list chain inet ovn-kubernetes egress-ip-snat

# Check for the pod's SNAT map element
nft list map inet ovn-kubernetes egress-ip-snat-v4 | grep <pod-ip>

# Test from pod
kubectl exec <pod> -- curl -s https://ifconfig.me
```

**Common Causes**:
1. NFT element manager failed to add the map element
2. Chain `egress-ip-snat` or its `snat to ... map` rule missing
3. Wrong output interface in the map element key

**Resolution**:
```bash
# 1. Check the SNAT chain and its rule exist
nft list chain inet ovn-kubernetes egress-ip-snat

# 2. Manually add SNAT element (temporary)
nft add element inet ovn-kubernetes egress-ip-snat-v4 '{ 10.244.1.5 . "eth1" : 192.168.1.100 }'

# 3. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 4: Stale Configuration After Deletion

**Symptoms**:
- EgressIP deleted but IP still on interface
- Routes/rules/nftables elements remain
- Node annotation not updated

**Diagnosis**:
```bash
# Check EgressIP exists
kubectl get egressip my-egressip  # Should be NotFound

# Check interface still has IP
ip addr show eth1 | grep 192.168.1.100

# Check routing table
ip route show table 1003

# Check IP rules
ip rule list | grep 6000
```

**Common Causes**:
1. Controller didn't process deletion event
2. Deletion failed (partial cleanup)
3. Repair logic not triggered on restart

**Resolution**:
```bash
# 1. Manually delete address
ip addr del 192.168.1.100/32 dev eth1

# 2. Manually delete routing table routes
ip route flush table 1003

# 3. Manually delete IP rules
ip rule del from 10.244.1.5 table 1003

# 4. Manually delete nftables SNAT elements
nft delete element inet ovn-kubernetes egress-ip-snat-v4 '{ 10.244.1.5 . "eth1" : 192.168.1.100 }'

# 5. Restart controller (repair will clean up)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 5: Local Gateway Mode RP Filter Failures

**Symptoms**:
- Return traffic from cluster nodes dropped
- Logs show RP filter failures
- Connectivity issues with node-to-pod traffic

**Diagnosis**:
```bash
# Check RP filter setting
sysctl net.ipv4.conf.all.rp_filter

# Check src_valid_mark
sysctl net.ipv4.conf.all.src_valid_mark

# Check connmark rules
nft list chain inet ovn-kubernetes egress-ip-connmark

# Check priority 4999 rule
ip rule list | grep 4999
```

**Common Causes**:
1. `src_valid_mark` not set to 1
2. Connmark rules (mark save/restore) missing
3. Priority 4999 IP rule missing

**Resolution**:
```bash
# 1. Set src_valid_mark
sysctl -w net.ipv4.conf.all.src_valid_mark=1

# 2. Add priority 4999 rule
ip rule add fwmark 1008 table main priority 4999

# 3. Restart controller (recreates the egress-ip-connmark chain)
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

---

## Performance Characteristics

### Resource Requirements

**CPU**:
- **Per EgressIP**: 10-20m (config application)
- **Per Pod**: 5m (IP rule + nftables element)
- **Steady State**: 20-50m
- **Recommendation**: 100m request, 500m limit

**Memory**:
- **Per EgressIP**: 5-10 MB (state cache)
- **Per Pod**: ~1 KB
- **Example**: 10 EgressIPs × 50 pods = ~100 MB
- **Recommendation**: 128Mi request, 512Mi limit

### Scalability

**EgressIP Scale**:
- **Maximum EgressIPs/Node**: ~50 (limited by routing tables, IP rules)
- **Maximum Pods/EgressIP**: 1000s (one IP rule and one nftables map element per pod IP)
- **Typical Deployment**: 5-10 EgressIPs per node

**Performance Metrics**:
| Operation | Latency | Notes |
|-----------|---------|-------|
| Add EgressIP | 100-200ms | Link + routes + rules + nftables |
| Add Pod to EgressIP | 20-50ms | IP rule + nftables map element |
| Delete EgressIP | 100-200ms | Cleanup all resources |

---

## Code-Level Details

### Data Structures

**Controller**:
```go
type Controller struct {
    eIPLister         egressiplisters.EgressIPLister
    eIPInformer       cache.SharedIndexInformer
    eIPQueue          workqueue.TypedRateLimitingInterface[string]
    nodeLister        corelisters.NodeLister
    namespaceLister   corelisters.NamespaceLister
    namespaceInformer cache.SharedIndexInformer
    namespaceQueue    workqueue.TypedRateLimitingInterface[*corev1.Namespace]

    podLister                    corelisters.PodLister
    podInformer                  cache.SharedIndexInformer
    podQueue                     workqueue.TypedRateLimitingInterface[*corev1.Pod]
    getActiveNetworkForNamespace getActiveNetworkForNamespaceFn

    // cache is a cache of configuration states for EIPs, key is EgressIP Name.
    cache *syncmap.SyncMap[*state]

    // referencedObjects should only be accessed with referencedObjectsLock
    referencedObjectsLock sync.RWMutex
    // referencedObjects is a cache of objects that every EIP has selected for its config.
    // With this cache namespace and pod handlers may fetch affected EIP config.
    // key is EIP name.
    referencedObjects map[string]*referencedObjects

    routeManager      *routemanager.Controller
    linkManager       *linkmanager.Controller
    ruleManager       *iprulemanager.Controller
    nftElementManager *nftelementmanager.Controller
    kube              kube.Interface
    nodeName          string
    v4                bool
    v6                bool
}
```

**State** (per EgressIP):
```go
type state struct {
    // namespaceName -> pod ns/name -> pod IP configuration
    namespacesWithPodIPConfigs map[string]map[ktypes.NamespacedName]*podIPConfigList
    // eIPConfig IP contains all applied configuration for a given EgressIP IP. It does not contain any pod specific config
    eIPConfig *eIPConfig
}

type eIPConfig struct {
    // EgressIP IP
    addr   *netlink.Addr
    routes []netlink.Route
}

type podIPConfig struct {
    failed    bool // used for retry
    v6        bool
    snatKey   string // pod IP used as key in nftables SNAT map
    snatValue string // egress IP used as value in nftables SNAT map
    ifName    string // output interface name used as part of the nftables SNAT map concatenated key
    ipRule    iprulemanager.IPRule
}
```

---

## References

### Related Controllers

**Tier 1: Cluster-Level**:
- **EgressIP Cluster Controller**: Assigns EgressIPs to nodes

**Tier 2: Zone-Level**:
- **EgressIP Zone Controller**: Configures OVN SNAT for EgressIP

**Tier 3: Node-Level**:
- **Default Node Network Controller**: Provides gateway infrastructure

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial EgressIP Node Controller documentation |

---

**Navigation**:
- **Previous**: [User Defined Node Network Controller](userdefinednode-network-controller.md)
- **Next**: [EgressService Node Controller](egressservice-node-controller.md)
- **Up**: [Node-Level Controllers](../index.md#node-level-controllers-ovnkube-node)

<!-- code-validated: d1130b92a 2026-12-01 -->
