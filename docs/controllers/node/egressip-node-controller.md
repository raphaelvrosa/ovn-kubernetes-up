# EgressIP Node Controller

> **Last Updated**: 2026-04-17
> **Controller Type**: Node-Level (ovnkube-node)
> **Architecture Mode**: Interconnect Only
> **Feature Flags**: `--enable-egress-ip`

---

## Overview

The **EgressIP Node Controller** configures node-level infrastructure to support EgressIP functionality for secondary host network interfaces. It assigns EgressIP addresses to physical interfaces, configures routing tables, creates IP routing rules, and sets up iptables SNAT rules to ensure selected pods egress traffic appears to originate from the assigned EgressIP address.

### Purpose

- **IP Address Assignment**: Add EgressIP addresses to secondary network interfaces
- **Routing Configuration**: Create per-interface routing tables with routes to external networks
- **IP Routing Rules**: Direct pod traffic to correct routing table based on source IP
- **SNAT Configuration**: Configure iptables rules to SNAT pod traffic to EgressIP address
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
| **Scope** | Node-local (configures local interfaces, routes, iptables) |
| **Metrics Port** | 9107 (shared with node controllers) |
| **Sub-Managers** | Route Manager, IP Rule Manager, IPTables Manager, Link Manager |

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
        IPT_MGR[IPTables Manager<br/>SNAT rules]
    end

    subgraph "Node Infrastructure"
        ETH1[eth1<br/>192.168.1.100]
        ETH2[eth2<br/>10.0.0.50]
        RT1[Routing Table 1001<br/>eth1 routes]
        RT2[Routing Table 1002<br/>eth2 routes]
        RULES[IP Rules<br/>priority 6000]
        IPT[IPTables NAT<br/>OVN-KUBE-EGRESS-IP-MULTI-NIC]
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
    participant IPT as IPTables Manager
    participant LINUX as Linux Kernel

    Note over API,LINUX: EgressIP Assignment
    API->>CTRL: EgressIP.status.items: node=worker-1, egressIP=192.168.1.100
    CTRL->>CTRL: Find matching namespaces (namespace selector)
    CTRL->>CTRL: Find matching pods (pod selector + namespace)
    CTRL->>CTRL: Find link for 192.168.1.100 (same subnet)
    CTRL->>CTRL: Generate configuration (addr, routes, rules, iptables)

    Note over CTRL,LINUX: Apply Configuration
    CTRL->>LINK: AddAddress(192.168.1.100, eth1)
    LINK->>LINUX: ip addr add 192.168.1.100/24 dev eth1

    CTRL->>ROUTE: Add routes (table 1001)
    ROUTE->>LINUX: ip route add default via 192.168.1.1 dev eth1 table 1001
    ROUTE->>LINUX: ip route add 10.96.0.0/12 via 169.254.169.4 dev breth0 table 1001

    CTRL->>RULE: Add IP rules (priority 6000)
    RULE->>LINUX: ip rule add from 10.244.1.5 table 1001 priority 6000

    CTRL->>IPT: Add SNAT rule
    IPT->>LINUX: iptables -t nat -A OVN-KUBE-EGRESS-IP-MULTI-NIC \<br/>-s 10.244.1.5 -o eth1 -j SNAT --to-source 192.168.1.100

    CTRL->>API: Update node annotation (k8s.ovn.org/node-egress-assignable-ips)

    Note over API,LINUX: Pod Traffic Flow
    LINUX->>LINUX: Pod 10.244.1.5 sends packet to 8.8.8.8
    LINUX->>LINUX: IP rule match: from 10.244.1.5 → table 1001
    LINUX->>LINUX: Route lookup in table 1001 → via eth1
    LINUX->>LINUX: IPTables SNAT: 10.244.1.5 → 192.168.1.100
    LINUX->>LINUX: Packet egresses eth1 with src=192.168.1.100
```

---

## Reconciliation Logic

### Controller Algorithm

```
1. STARTUP
   ├─ Wait for informer sync (EgressIP, Namespace, Pod)
   ├─ Start sub-managers
   │  ├─ IPTables Manager (owns NAT chain OVN-KUBE-EGRESS-IP-MULTI-NIC)
   │  └─ IP Rule Manager (owns priority 6000)
   ├─ Create iptables jump rule (POSTROUTING → OVN-KUBE-EGRESS-IP-MULTI-NIC)
   ├─ Create iptables mark save/restore rules (LGW mode only)
   ├─ Create IP rule for node IP fwmark (LGW mode only)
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
   │     ├─ Pod-specific: IP rules, iptables SNAT (per pod IP)
   │     └─ EgressIP-specific: IP address, routes
   ├─ Compare with existing state (cache)
   └─ Update node configuration
      ├─ Delete stale pod configs (IP rules, iptables)
      ├─ Delete stale EgressIP address (if IP changed or deleted)
      ├─ Delete stale routes (if no other EgressIP on same link)
      ├─ Add new pod configs (IP rules, iptables)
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
    StartingManagers --> ConfiguringIPTables: Managers started
    ConfiguringIPTables --> ConfiguringIPRules: Jump rule added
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
    AddingPodConfigs --> AddingAddress: IP rules + iptables added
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

**Link Selection**:
```go
func findLinkOnSameNetworkAsIP(egressIP net.IP, v4, v6 bool) (bool, netlink.Link, error) {
    links, err := util.GetNetLinkOps().LinkList()

    for _, link := range links {
        // Skip OVN management interfaces
        if strings.HasPrefix(link.Attrs().Name, types.K8sMgmtIntfNamePrefix) {
            continue
        }

        // Get interface addresses
        addresses, err := util.GetFilteredInterfaceAddrs(link, v4, v6)

        // Check if egressIP is on same subnet as any interface address
        for _, addr := range addresses {
            if addr.Contains(egressIP) {
                return true, link, nil
            }
        }
    }

    return false, nil, nil
}
```

**Address Addition**:
```go
func (c *Controller) updateEIP(existing *state, update *config) error {
    if update != nil && update.eIPConfig != nil && update.eIPConfig.addr != nil {
        // Add EgressIP address to link
        if err := c.linkManager.AddAddress(*update.eIPConfig.addr); err != nil {
            return fmt.Errorf("failed to add address to link: %v", err)
        }

        // Update node annotation
        if err := c.addIPToAnnotation(update.eIPConfig.addr.IP.String()); err != nil {
            return fmt.Errorf("failed to add egress IP to annotation: %v", err)
        }
    }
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

**Routing Table ID Calculation**:
```go
// Formula: (linkIndex % 1000) + 1000
func util.CalculateRouteTableID(linkIndex int) int {
    return (linkIndex % 1000) + 1000
}

// Example:
// eth1 linkIndex = 3 → routeTableID = 1003
// eth2 linkIndex = 4 → routeTableID = 1004
```

**Route Generation**:
```go
func generateRoutesForLink(link netlink.Link, isV6 bool) ([]netlink.Route, error) {
    routeTable := 254  // main table

    // Check if link is VRF slave
    if isVRFSlaveDevice(link) {
        vrfLink, _ := util.GetNetLinkOps().LinkByIndex(link.Attrs().MasterIndex)
        vrf := vrfLink.(*netlink.Vrf)
        routeTable = int(vrf.Table)
    }

    // Get routes from main/VRF table for this link
    linkRoutes, err := util.GetNetLinkOps().RouteListFiltered(ipFamily, filterRoute, filterMask)

    // Ensure at least one default route
    linkRoutes = ensureAtLeastOneDefaultRoute(linkRoutes, link.Attrs().Index, isV6)

    // Overwrite table ID to per-interface table
    overwriteRoutesTableID(linkRoutes, util.CalculateRouteTableID(link.Attrs().Index))

    // Clear src from routes (will be set by SNAT)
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
func generateIPRule(podIP net.IP, isPodIPv6 bool, linkIndex int) netlink.Rule {
    return netlink.Rule{
        Src:      &net.IPNet{IP: podIP, Mask: util.GetIPFullMask(podIP)},  // /32 or /128
        Table:    util.CalculateRouteTableID(linkIndex),
        Priority: rulePriority,  // 6000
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
// Priority 5999: Skip EgressIP rules if dst is node IP (marked with fwmark 1008)
func getNodeIPFwMarkIPRule(ipFamily int) netlink.Rule {
    return netlink.Rule{
        Mark:     1008,      // Packet marked by iptables
        Table:    254,       // main table
        Priority: 5999,      // Higher priority than EgressIP rules
        Family:   ipFamily,
    }
}
```

**Why Priority 5999?**:
- In Local Gateway Mode, return traffic from cluster nodes has fwmark 1008
- Must use main routing table (not EgressIP table) to avoid RP filter failures
- Higher priority (5999) evaluated before EgressIP rules (6000)

---

### 4. IPTables SNAT Rules

**Purpose**: SNAT pod traffic to EgressIP address.

**IPTables Chain Setup**:
```go
// Chain name
const chainName = "OVN-KUBE-EGRESS-IP-MULTI-NIC"

// Create jump rule from POSTROUTING
iptJumpRule := iptables.RuleArg{Args: []string{"-j", chainName}}
c.iptablesManager.EnsureRule(utiliptables.TableNAT, utiliptables.ChainPostrouting, proto, iptJumpRule)
```

**SNAT Rule Generation**:
```go
func generateIPTablesSNATRuleArg(podIP net.IP, isPodIPv6 bool, linkName, egressIP string) iptables.RuleArg {
    return iptables.RuleArg{
        Args: []string{
            "-s", podIP.String(),           // Source: pod IP
            "-o", linkName,                  // Output interface: eth1
            "-j", "SNAT",
            "--to-source", egressIP,         // SNAT to: 192.168.1.100
        },
    }
}
```

**Example IPTables Rules**:
```bash
iptables -t nat -L OVN-KUBE-EGRESS-IP-MULTI-NIC -n -v

# SNAT pod traffic egressing eth1 to 192.168.1.100
Chain OVN-KUBE-EGRESS-IP-MULTI-NIC (1 references)
-A OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.5/32 -o eth1 -j SNAT --to-source 192.168.1.100
-A OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.6/32 -o eth1 -j SNAT --to-source 192.168.1.100
-A OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.7/32 -o eth2 -j SNAT --to-source 10.0.0.50
```

**Local Gateway Mode** (additional rules):

```bash
# Mangle table: Restore conntrack mark to packet mark (for RP filter)
iptables -t mangle -A PREROUTING -m mark --mark 0 -j CONNMARK --restore-mark

# Mangle table: Save packet mark to conntrack (for return traffic)
iptables -t mangle -A PREROUTING -m mark --mark 1008 -j CONNMARK --save-mark
```

---

### 5. Node Annotation Management

**Purpose**: Track assigned EgressIPs in node annotations for monitoring and debugging.

**Annotation Name**: `k8s.ovn.org/node-egress-assignable-ips`

**Add IP to Annotation**:
```go
func (c *Controller) addIPToAnnotation(ip string) error {
    return retry.RetryOnConflict(retry.DefaultRetry, func() error {
        node, err := c.kube.GetNode(c.nodeName)

        // Parse existing annotation
        existingIPs, err := c.getAnnotation()

        // Add new IP
        existingIPs.Insert(ip)

        // Update annotation
        ipsJSON, _ := json.Marshal(existingIPs.List())
        node.Annotations[util.OvnNodeEgressLabel] = string(ipsJSON)

        _, err = c.kube.UpdateNode(node)
        return err
    })
}
```

**Remove IP from Annotation**:
```go
func (c *Controller) deleteIPFromAnnotation(ip string) error {
    // Similar to addIPToAnnotation, but Delete(ip) instead of Insert(ip)
}
```

**Example Annotation**:
```yaml
apiVersion: v1
kind: Node
metadata:
  annotations:
    k8s.ovn.org/node-egress-assignable-ips: '["192.168.1.100","10.0.0.50"]'
```

---

### 6. Repair/Cleanup Logic

**Purpose**: Clean up stale configuration on controller startup.

**Repair Process**:
```go
func (c *Controller) repairNode() error {
    // 1. Gather assigned resources
    assignedAddrs := sets.New[addrLink]()           // From node annotation
    assignedRoutes := sets.New[string]()             // From routing tables 1000+
    assignedIPRules := sets.New[string]()            // Priority 6000
    assignedIPTablesV4Rules := sets.New[string]()    // Chain OVN-KUBE-EGRESS-IP-MULTI-NIC
    assignedIPTablesV6Rules := sets.New[string]()

    // 2. Gather expected resources (from EgressIP CRDs)
    expectedAddrs := sets.New[addrLink]()
    expectedRoutes := sets.New[string]()
    expectedIPRules := sets.New[string]()
    expectedIPTablesV4Rules := sets.New[string]()
    expectedIPTablesV6Rules := sets.New[string]()

    // Process all EgressIPs to build expected sets
    eips, _ := c.getAllEIPs()
    for _, eip := range eips {
        config, _ := c.getConfigAndUpdateRefs(eip, false)
        // Add config resources to expected sets
    }

    // 3. Delete stale resources
    staleAddrs := assignedAddrs.Difference(expectedAddrs)
    staleRoutes := assignedRoutes.Difference(expectedRoutes)
    staleIPRules := assignedIPRules.Difference(expectedIPRules)
    staleIPTablesV4 := assignedIPTablesV4Rules.Difference(expectedIPTablesV4Rules)
    staleIPTablesV6 := assignedIPTablesV6Rules.Difference(expectedIPTablesV6Rules)

    // Delete stale addresses
    for addrLink := range staleAddrs {
        addr := assignedAddrStrToAddrs[addrLink.addr]
        c.linkManager.DelAddress(addr)
        c.deleteIPFromAnnotation(addr.IP.String())
    }

    // Delete stale routes, IP rules, iptables rules...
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
- Additional iptables mangle rules (mark save/restore)
- Additional IP rule at priority 5999 (for node IP fwmark)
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
kubectl get node worker-1 -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-egress-assignable-ips}'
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

**Verify IPTables**:
```bash
# Check SNAT rules
iptables -t nat -L OVN-KUBE-EGRESS-IP-MULTI-NIC -n
# -A OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.5/32 -o eth1 -j SNAT --to-source 192.168.1.100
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
iptables_manager_rules_total{chain="OVN-KUBE-EGRESS-IP-MULTI-NIC"} 6
```

### Logs

**Startup**:
```
I0417 10:00:00.000001       1 egressip.go:193] Starting Egress IP Controller
I0417 10:00:01.000000       1 iptables.go:123] IPTables manager owning chain OVN-KUBE-EGRESS-IP-MULTI-NIC
I0417 10:00:01.100000       1 iprulemanager.go:89] IP rule manager owning priority 6000
```

**EgressIP Processing**:
```
I0417 10:05:30.123456       1 egressip.go:456] Processing EgressIP my-egressip: found link eth1 for IP 192.168.1.100
I0417 10:05:30.234567       1 egressip.go:567] Selected 3 pods for EgressIP my-egressip
I0417 10:05:30.345678       1 egressip.go:802] Adding address 192.168.1.100 to link eth1
I0417 10:05:30.456789       1 egressip.go:807] Adding 5 routes to table 1003
I0417 10:05:30.567890       1 egressip.go:849] Adding IP rule: from 10.244.1.5 table 1003
I0417 10:05:30.678901       1 egressip.go:854] Adding IPTables SNAT rule for pod 10.244.1.5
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
# Check iptables chain
iptables -t nat -L OVN-KUBE-EGRESS-IP-MULTI-NIC -n -v

# Check for SNAT rule
iptables -t nat -S OVN-KUBE-EGRESS-IP-MULTI-NIC | grep <pod-ip>

# Test from pod
kubectl exec <pod> -- curl -s https://ifconfig.me
```

**Common Causes**:
1. IPTables manager failed to create rule
2. Jump rule missing (POSTROUTING → OVN-KUBE-EGRESS-IP-MULTI-NIC)
3. Wrong output interface in rule

**Resolution**:
```bash
# 1. Check jump rule exists
iptables -t nat -L POSTROUTING -n | grep OVN-KUBE-EGRESS-IP-MULTI-NIC

# 2. Manually add SNAT rule (temporary)
iptables -t nat -A OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.5/32 -o eth1 -j SNAT --to-source 192.168.1.100

# 3. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

### Scenario 4: Stale Configuration After Deletion

**Symptoms**:
- EgressIP deleted but IP still on interface
- Routes/rules/iptables rules remain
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

# 4. Manually delete iptables rules
iptables -t nat -D OVN-KUBE-EGRESS-IP-MULTI-NIC -s 10.244.1.5/32 -o eth1 -j SNAT --to-source 192.168.1.100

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

# Check mangle rules
iptables -t mangle -L PREROUTING -n -v

# Check priority 5999 rule
ip rule list | grep 5999
```

**Common Causes**:
1. `src_valid_mark` not set to 1
2. Mangle rules (mark save/restore) missing
3. Priority 5999 IP rule missing

**Resolution**:
```bash
# 1. Set src_valid_mark
sysctl -w net.ipv4.conf.all.src_valid_mark=1

# 2. Add mangle rules
iptables -t mangle -A PREROUTING -m mark --mark 0 -j CONNMARK --restore-mark
iptables -t mangle -A PREROUTING -m mark --mark 1008 -j CONNMARK --save-mark

# 3. Add priority 5999 rule
ip rule add fwmark 1008 table main priority 5999

# 4. Restart controller
kubectl delete pod -n ovn-kubernetes ovnkube-node-<pod>
```

---

## Performance Characteristics

### Resource Requirements

**CPU**:
- **Per EgressIP**: 10-20m (config application)
- **Per Pod**: 5m (IP rule + iptables)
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
- **Maximum Pods/EgressIP**: 1000s (limited by iptables performance)
- **Typical Deployment**: 5-10 EgressIPs per node

**Performance Metrics**:
| Operation | Latency | Notes |
|-----------|---------|-------|
| Add EgressIP | 100-200ms | Link + routes + rules + iptables |
| Add Pod to EgressIP | 20-50ms | IP rule + iptables rule |
| Delete EgressIP | 100-200ms | Cleanup all resources |

---

## Code-Level Details

### Data Structures

**Controller**:
```go
type Controller struct {
    eIPLister         egressiplisters.EgressIPLister
    eIPQueue          workqueue.TypedRateLimitingInterface[string]
    namespaceQueue    workqueue.TypedRateLimitingInterface[*corev1.Namespace]
    podQueue          workqueue.TypedRateLimitingInterface[*corev1.Pod]

    // State cache: key = EgressIP name
    cache *syncmap.SyncMap[*state]

    // Referenced objects: key = EgressIP name
    referencedObjects map[string]*referencedObjects

    routeManager    *routemanager.Controller
    linkManager     *linkmanager.Controller
    ruleManager     *iprulemanager.Controller
    iptablesManager *iptables.Controller
}
```

**State** (per EgressIP):
```go
type state struct {
    // namespace -> pod -> pod IP configs
    namespacesWithPodIPConfigs map[string]map[ktypes.NamespacedName]*podIPConfigList

    // EgressIP-specific config (address, routes)
    eIPConfig *eIPConfig
}

type eIPConfig struct {
    addr   *netlink.Addr    // EgressIP address
    routes []netlink.Route  // Routing table routes
}

type podIPConfig struct {
    ipTableRule iptables.RuleArg  // SNAT rule
    ipRule      netlink.Rule       // IP routing rule
    v6          bool               // IPv6 flag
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
