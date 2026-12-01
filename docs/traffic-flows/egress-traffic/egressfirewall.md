---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# EgressFirewall Traffic Flow

> **Architecture Mode**: Interconnect (one zone per node)
> **Purpose**: Document EgressFirewall rule evaluation and ACL programming

---

## Overview

EgressFirewall provides namespace-level firewall rules that control which external destinations pods can access. Rules are evaluated in order and can Allow or Deny traffic based on destination CIDR, DNS name, node selector, and port.

**Key Concepts**:
- **Namespace-Scoped**: One EgressFirewall per namespace; the CRD only accepts the name `default`
- **ACL Programming**: Rules translated to OVN ACLs attached to the namespace port group
- **Rule Ordering**: First match wins (priority-based evaluation)
- **Allow by Default**: If no rule matches (or the namespace has no EgressFirewall), traffic is allowed. No implicit deny ACL is created; to deny everything else, end the rule list with an explicit `Deny` rule for `0.0.0.0/0`
- **DNS Resolution**: DNS names are resolved into an OVN address set that the ACL references; only the address set changes when the IPs change

---

## EgressFirewall Custom Resource

**Example EgressFirewall CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: backend
spec:
  egress:
  # Rule 1: Allow DNS
  - type: Allow
    to:
      cidrSelector: 10.96.0.10/32  # kube-dns ClusterIP
    ports:
    - protocol: UDP
      port: 53

  # Rule 2: Allow HTTPS to api.example.com
  - type: Allow
    to:
      dnsName: api.example.com
    ports:
    - protocol: TCP
      port: 443

  # Rule 3: Allow specific external CIDR
  - type: Allow
    to:
      cidrSelector: 198.51.100.0/24

  # Rule 4: Deny all other traffic
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

**Rule Types**:
- **Allow**: Permit traffic matching rule
- **Deny**: Block traffic matching rule

**Selector Types**:
- **cidrSelector**: IP CIDR (e.g., `192.168.1.0/24`)
- **dnsName**: DNS name (e.g., `api.example.com`) - dynamically resolved to IPs
- **nodeSelector**: label selector; matches the host addresses of the selected nodes

Exactly one of the three is set per rule.

**Ports** (optional):
- **protocol**: TCP, UDP or SCTP
- **port**: Port number (1-65535)

---

## High-Level Flow

```
┌──────────────────────────────────────────────────────────────────┐
│ User                                                             │
│   │                                                              │
│   │ kubectl apply -f egressfirewall.yaml                         │
│   ▼                                                              │
│ ┌────────────────────┐                                           │
│ │ K8s API Server     │                                           │
│ │ (etcd)             │                                           │
│ └────────┬───────────┘                                           │
│          │                                                       │
│          │ Watch EgressFirewall CR                              │
│          ▼                                                       │
│ ┌────────────────────┐      ┌──────────────────┐                │
│ │ Zone Controller    │──────│ EgressFirewall   │                │
│ │ (ovnkube-          │      │ Controller       │                │
│ │  controller)       │      │                  │                │
│ └────────┬───────────┘      └──────────────────┘                │
│          │                                                       │
│          │ 1. Parse rules                                       │
│          │ 2. Build ACLs (priority-based)                       │
│          │ 3. DNS names → address sets                          │
│          │ 4. Program ACLs on namespace port group              │
│          │                                                       │
│          ▼                                                       │
│ ┌────────────────────┐                                           │
│ │ NBDB               │                                           │
│ │                    │                                           │
│ │ ACLs:              │                                           │
│ │ priority=10000,    │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     10.96.0.10 &&  │                                           │
│ │     udp.dst==53,   │                                           │
│ │   action=allow     │                                           │
│ │                    │                                           │
│ │ priority=9999,     │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     $<address-set> │                                           │
│ │     && tcp.dst==   │                                           │
│ │     443,           │                                           │
│ │   action=allow     │                                           │
│ │                    │                                           │
│ │ priority=9997,     │                                           │
│ │   match=ip4.dst==  │                                           │
│ │     0.0.0.0/0,     │                                           │
│ │   action=drop      │                                           │
│ └────────────────────┘                                           │
└──────────────────────────────────────────────────────────────────┘
```

---

## Detailed Workflow

### Phase 1: EgressFirewall CR Creation

**Step 1.1**: User creates EgressFirewall CR

```bash
kubectl apply -f egressfirewall.yaml -n backend
```

**Step 1.2**: API server validates CR

The CRD schema requires `metadata.name` to be `default`, which is what limits a namespace to one EgressFirewall. The other schema rules are listed in the [EgressFirewall CRD reference](../../api-reference/crds/egressfirewall.md).

```bash
# Check existing EgressFirewall
kubectl get egressfirewall -n backend
NAME      AGE
default   5s
```

### Phase 2: Zone Controller Watches EgressFirewall

**Step 2.1**: EgressFirewall controller receives event

The controller is created and started by the default network controller in ovnkube-controller (`DefaultNetworkController.run` in `go-controller/pkg/ovn/default_network_controller.go`), after the DNS name resolver has been started. It uses the generic level-driven controller framework: the EgressFirewall informer queues `namespace/name` keys and every key is reconciled by `EFController.sync`.

```go
// go-controller/pkg/ovn/controller/egressfirewall/egressfirewall.go
func NewEFController(
    name string,
    zone string,
    kube *kube.KubeOVN,
    nbClient libovsdbclient.Client,
    namespaceLister corelisters.NamespaceLister,
    nodeInformer coreinformers.NodeInformer,
    efInformer v1.EgressFirewallInformer,
    networkManager networkmanager.Interface,
    dnsNameResolver dnsnameresolver.DNSNameResolver,
    observManager *observability.Manager,
) (*EFController, error) {
    // ...
    controllerConfig := &controller.ControllerConfig[egressfirewallapi.EgressFirewall]{
        RateLimiter: workqueue.DefaultTypedControllerRateLimiter[string](),
        Informer:    efInformer.Informer(),
        Lister:      efInformer.Lister().List,
        MaxAttempts: controller.InfiniteAttempts,
        Reconcile: func(_ context.Context, key string) error {
            return c.sync(key)
        },
        ObjNeedsUpdate: func(old, new *egressfirewallapi.EgressFirewall) bool {
            return old == nil || new == nil || !reflect.DeepEqual(old.Spec, new.Spec)
        },
        Threadiness: 1,
    }
    // ... a second controller watches Nodes (updateEgressFirewallForNode) for
    // nodeSelector rules, and a NAD reconciler (syncNAD) requeues the
    // EgressFirewall when the namespace's primary network changes
}
```

**Step 2.2**: `sync` computes the desired state

`EFController.sync` resolves the namespace's active network (`GetActiveNetworkForNamespace`), derives the namespace port group name and the network subnets, and compares them with the cached entry. If nothing changed it returns; if the EgressFirewall is gone it deletes the ACLs and DNS state; otherwise it calls `addEgressFirewall`, removes ACLs with stale rule indices, and finally writes the result into the EgressFirewall status (`setEgressFirewallStatus`).

### Phase 3: Build ACLs from Rules

**Step 3.1**: Parse rules and assign priorities

`addEgressFirewall` first validates and converts the API rules into the internal representation, then programs them:

```go
func (oc *EFController) addEgressFirewall(egressFirewall *egressfirewallapi.EgressFirewall, c *cacheEntry) error {
    ef, err := oc.buildEgressFirewallConstruct(egressFirewall, c)
    if err != nil {
        return err
    }

    aclLoggingLevels, err := oc.getNamespaceACLLogging(ef.namespace)
    // ...

    if err := oc.addEgressFirewallRules(ef, c.pgName, aclLoggingLevels); err != nil {
        return err
    }
    return nil
}
```

`buildEgressFirewallConstruct` calls `newEgressFirewallRule` for each entry in `spec.egress`; the rule index becomes the rule `id`. `addEgressFirewallRules` then builds one ACL per rule:

```go
func (oc *EFController) addEgressFirewallRules(ef *egressFirewall, pgName string,
    aclLogging *libovsdbutil.ACLLoggingLevels, ruleIDs ...int) error {
    var ops []ovsdb.Operation
    // ...
    for _, rule := range ef.egressRules {
        // ... choose action and matchTargets (see Steps 3.2 and 3.3)

        match := generateMatch(pgName, matchTargets, rule.ports)
        aclIDs := oc.GetEgressFirewallACLDbIDs(ef.namespace, rule.id)
        priority := types.EgressFirewallStartPriority - rule.id
        egressFirewallACL := libovsdbutil.BuildACLWithDefaultTier(
            aclIDs,
            priority,
            match,
            action,
            aclLogging,
            // since egressFirewall has direction to-lport, set type to ingress
            libovsdbutil.LportIngress,
        )

        ops, err = oc.createEgressFirewallACLOps(ops, egressFirewallACL, pgName)
        // ...
    }
    // ...
    _, err = libovsdbops.TransactAndCheck(oc.nbClient, ops)
    // ...
}
```

**Priority Assignment** (`EgressFirewallStartPriority` is 10000, the first rule gets the highest priority):
```
Rule 1 (Allow DNS):        priority=10000 (highest)
Rule 2 (Allow HTTPS):      priority=9999
Rule 3 (Allow CIDR):       priority=9998
Rule 4 (Deny all):         priority=9997 (lowest)
```

Priorities below `MinimumReservedEgressFirewallPriority` (2000) are reserved. `buildEgressFirewallConstruct` rejects the whole EgressFirewall with `has too many rules, max allowed number is 8000` once a rule index exceeds 8000.

**Step 3.2**: Build match expression

```go
// generateMatch generates the "match" section of ACL generation for egressFirewallRules.
func generateMatch(pgName string, destinations []matchTarget, dstPorts []egressfirewallapi.EgressFirewallPort) string {
    var dst string
    src := "inport == @" + pgName

    for _, entry := range destinations {
        // ...
        ipDst, err := entry.toExpr()
        // ...
        if dst == "" {
            dst = ipDst
        } else {
            dst = strings.Join([]string{dst, ipDst}, " || ")
        }
    }
    match := fmt.Sprintf("(%s) && %s", dst, src)
    if len(dstPorts) > 0 {
        match = fmt.Sprintf("%s && %s", match, egressGetL4Match(dstPorts))
    }
    return match
}
```

The destinations (`matchTarget`) come from the rule type:

- **cidrSelector**: `ip4.dst == <cidr>` / `ip6.dst == <cidr>`. If the CIDR overlaps the network's pod subnets, `matchTarget.toExpr` appends `ip4.dst != <cluster subnet>` so pod-to-pod traffic is never affected.
- **dnsName**: `ip4.dst == $<address-set>` / `ip6.dst == $<address-set>`, where the address set is maintained by the DNS name resolver (Phase 4). The resolved IPs are not written into the ACL.
- **nodeSelector**: one `ip4.dst`/`ip6.dst` term per host address of each matching node. The node controller (`updateEgressFirewallForNode`) re-syncs these rules when nodes change.

A rule that ends up with no destination (for example a node selector that matches no node) is skipped and its ACL is removed.

**Example Match Expressions** (`<nsPG>` is the hashed name of the namespace port group, cluster subnet `10.128.0.0/14`):

```
Rule 1 (Allow DNS):
  match: "(ip4.dst == 10.96.0.10/32) && inport == @<nsPG> && ((udp && ( udp.dst == 53 )))"

Rule 2 (Allow HTTPS to api.example.com):
  match: "(ip4.dst == $<address-set>) && inport == @<nsPG> && ((tcp && ( tcp.dst == 443 )))"
  # the address set holds the IPs api.example.com resolved to

Rule 3 (Allow CIDR):
  match: "(ip4.dst == 198.51.100.0/24) && inport == @<nsPG>"

Rule 4 (Deny all):
  match: "(ip4.dst == 0.0.0.0/0 && ip4.dst != 10.128.0.0/14) && inport == @<nsPG>"
```

**Step 3.3**: Build action

The action is chosen inline in `addEgressFirewallRules`:

```go
if rule.access == egressfirewallapi.EgressFirewallRuleAllow {
    action = nbdb.ACLActionAllow
} else {
    action = nbdb.ACLActionDrop
}
```

The ACLs are created in the default ACL tier (`types.DefaultACLTier`, 2) with direction `to-lport`. Logging follows the namespace's `k8s.ovn.org/acl-logging` annotation.

**Actions**:
- **allow**: Allow matching traffic (`allow`, not `allow-related`)
- **drop**: Drop matching traffic

### Phase 4: DNS Resolution (for dnsName rules)

**Step 4.1**: Resolve DNS name to IPs

DNS names are handled by a `DNSNameResolver` (`go-controller/pkg/ovn/dns_name_resolver/`). Unless the DNSNameResolver feature is enabled (`EnableDNSNameResolver`, in which case `ExternalEgressDNS` consumes `DNSNameResolver` CRs instead), the implementation is `EgressDNS`, which resolves names itself inside ovnkube-controller. For every dnsName rule `addEgressFirewallRules` calls `oc.dnsNameResolver.Add(ef.namespace, dnsName)`:

```go
// go-controller/pkg/ovn/dns_name_resolver/dns.go
func (e *EgressDNS) Add(namespace, dnsName string) (addressset.AddressSet, error) {
    e.lock.Lock()
    defer e.lock.Unlock()

    if _, exists := e.dnsEntries[dnsName]; !exists {
        var err error
        dnsEntry := dnsEntry{
            namespaces: make(map[string]struct{}),
        }
        // ...
        asIndex := GetEgressFirewallDNSAddrSetDbIDs(dnsName, e.controllerName)
        dnsEntry.dnsAddressSet, err = e.addressSetFactory.NewAddressSet(asIndex, nil)
        // ...
        e.dnsEntries[dnsName] = &dnsEntry
        go e.addToDNS(dnsName)
    }
    e.dnsEntries[dnsName].namespaces[namespace] = struct{}{}
    return e.dnsEntries[dnsName].dnsAddressSet, nil
}
```

`Add` returns the (initially empty) address set immediately, so the ACL can be programmed before the name is resolved. `addToDNS` runs in a goroutine: it performs the first lookup through `util.DNS` (`go-controller/pkg/util/dns.go`) and `updateEntryForName` writes the resolved IPs, minus any that fall inside the cluster subnets, into the address set. One address set is shared by all namespaces that reference the same DNS name.

**Step 4.2**: Periodic DNS re-resolution

`EgressDNS.Run` is started once by `DefaultNetworkController.run`, before the EgressFirewall controller. It runs a single goroutine with a timer that fires when the DNS record with the lowest TTL expires, or after the default interval (`egressFirewallDNSDefaultDuration`, 30 minutes), whichever is sooner. On each tick it re-queries that one name (`EgressDNS.Update`) and refreshes its address set (`updateEntryForName`); the timer is recomputed with `GetNextQueryTime` whenever a name is added, deleted, or refreshed. There is no fixed 5-minute refresh of all rules.

### Phase 5: Port Group for Namespace Pods

**Step 5.1**: Namespace port group

The EgressFirewall controller does not create a port group of its own. It attaches its ACLs to the per-namespace port group that the network controller already maintains, and only computes that group's name:

```go
// go-controller/pkg/ovn/controller/egressfirewall/egressfirewall.go
func getNamespacePortGroupDbIDs(ns string, controller string) *libovsdbops.DbObjectIDs {
    return libovsdbops.NewDbObjectIDs(libovsdbops.PortGroupNamespace, controller,
        map[libovsdbops.ExternalIDKey]string{
            libovsdbops.ObjectNameKey: ns,
        })
}
```

In `sync`, `controller` is `<active network name>-network-controller`, and the port group name is `libovsdbutil.GetPortGroupName(...)` of these IDs (a hash, not a readable string).

**Port Group** (`@<nsPG>`):
- Created empty by namespace handling in the network controller (`BaseNetworkController.createNamespacePortGroup` in `go-controller/pkg/ovn/base_network_controller_namespace.go`)
- Pod LSPs are added and removed by the pod handlers (`addPodToNamespacePortGroupOps`, `deletePodFromNamespace` in `go-controller/pkg/ovn/base_network_controller_pods.go`)
- Used in ACL match: `inport == @<nsPG>`

### Phase 6: Program ACLs in NBDB

**Step 6.1**: Add ACLs to the namespace port group

ACLs are attached to the namespace port group, not to the node switch. `createEgressFirewallACLOps` appends the operations for one ACL; `addEgressFirewallRules` commits the operations for all rules in a single transaction.

```go
func (oc *EFController) createEgressFirewallACLOps(ops []ovsdb.Operation, egressFirewallACL *nbdb.ACL, pgName string) ([]ovsdb.Operation, error) {
    var err error
    ops, err = libovsdbops.CreateOrUpdateACLsOps(oc.nbClient, ops, oc.GetSamplingConfig(), egressFirewallACL)
    // ...
    ops, err = libovsdbops.AddACLsToPortGroupOps(oc.nbClient, ops, pgName, egressFirewallACL)
    // ...
    return ops, nil
}
```

**Step 6.2**: NBDB ACL state

ACLs are indexed by the `k8s.ovn.org/owner-type=EgressFirewall` and `k8s.ovn.org/name=<namespace>` external IDs, plus the rule index (see `GetEgressFirewallACLDbIDs`). The output below is abridged. `<nsPG>` below stands for the hashed name of the namespace port group.

```bash
# Show EgressFirewall ACLs for the namespace
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find ACL external_ids:\"k8s.ovn.org/owner-type\"=EgressFirewall external_ids:\"k8s.ovn.org/name\"=backend

# ACL 1: Allow DNS (rule index 0)
_uuid               : acl1-uuid
action              : allow
direction           : to-lport
match               : "(ip4.dst == 10.96.0.10/32) && inport == @<nsPG> && ((udp && ( udp.dst == 53 )))"
priority            : 10000

# ACL 2: Allow HTTPS (rule index 1, DNS name -> address set)
_uuid               : acl2-uuid
action              : allow
direction           : to-lport
match               : "(ip4.dst == $<address-set>) && inport == @<nsPG> && ((tcp && ( tcp.dst == 443 )))"
priority            : 9999

# ACL 3: Allow CIDR (rule index 2)
_uuid               : acl3-uuid
action              : allow
direction           : to-lport
match               : "(ip4.dst == 198.51.100.0/24) && inport == @<nsPG>"
priority            : 9998

# ACL 4: Deny all (rule index 3, cluster subnet excluded)
_uuid               : acl4-uuid
action              : drop
direction           : to-lport
match               : "(ip4.dst == 0.0.0.0/0 && ip4.dst != 10.128.0.0/14) && inport == @<nsPG>"
priority            : 9997
```

---

## Packet Flow with EgressFirewall

The ACLs are `to-lport` ACLs on the namespace port group that match on `inport == @<nsPG>`. They are therefore evaluated in the egress ACL stage of the pod's node switch, for packets that entered the switch from a pod of the namespace, before the packet is handed to the cluster router. Reply traffic from outside does not enter through a pod port and is not matched.

Example: a pod in `backend` (`10.128.0.10`) with the four rules above.

| Destination | 10000 (DNS) | 9999 (dnsName, tcp/443) | 9998 (198.51.100.0/24) | 9997 (deny 0.0.0.0/0) | Result |
|-------------|-------------|-------------------------|------------------------|-----------------------|--------|
| `<IP in address set>:443` | no | **match** | - | - | allowed, continues to the cluster router and leaves the node as usual |
| `203.0.113.50:443` | no | no | no | **match** | dropped; the client sees a timeout |
| `10.128.2.5` (another pod) | no | no | no | no (cluster subnet excluded) | not affected by EgressFirewall |

The highest-priority matching ACL decides. If no ACL matches, the packet is allowed.

To see the logical flows generated from the ACLs (the stage name and table number depend on the OVN version; ovn-northd adds 1000 to the ACL priority):

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c sb-ovsdb -- \
  ovn-sbctl lflow-list <node-name> | grep '<nsPG>'
```

---

## DNS Name Resolution Updates

### Dynamic IP Updates

**When DNS resolves to new IPs**, the ACL itself is not touched: the ACL matches on an address set (`ip4.dst == $<address-set>`), and only the address set contents are replaced.

**Example Timeline**:

```
T+0:     EgressFirewall with dnsName api.example.com is synced
         EgressDNS.Add creates the address set, addToDNS resolves the name
         Address set: {198.51.100.10, 198.51.100.11}
         ACL match: "(ip4.dst == $<address-set>) && inport == @<nsPG>"

T+TTL:   DNS record TTL expires (or 30 minutes pass, whichever is sooner)
         api.example.com now resolves to 198.51.100.10, 198.51.100.12 (IP changed)
         Address set replaced: {198.51.100.10, 198.51.100.12}
         ACL match unchanged

T+2xTTL: DNS re-resolution
         api.example.com resolves to 198.51.100.10, 198.51.100.12 (no change)
         Address set and ACL unchanged
```

**Implementation**:

```go
// go-controller/pkg/ovn/dns_name_resolver/dns.go
func (e *EgressDNS) updateEntryForName(dnsName string) error {
    e.lock.Lock()
    defer e.lock.Unlock()
    ips := e.dns.GetIPs(dnsName)
    // ... fail if dnsName has no entry (EgressFirewall deleted)
    e.dnsEntries[dnsName].dnsResolves = ips

    // ignore ips from clusterSubnet, since this subnet shouldn't be affected by egress firewall
    ipsNoClusterSubnet := []net.IP{}
    // ... keep only IPs outside config.Default.ClusterSubnets

    if err := e.dnsEntries[dnsName].dnsAddressSet.SetAddresses(util.StringSlice(ipsNoClusterSubnet)); err != nil {
        return fmt.Errorf("cannot add IPs from EgressFirewall AddressSet %s: %v", dnsName, err)
    }
    return nil
}
```

`updateEntryForName` is called from `addToDNS` (first resolution, right after `EgressDNS.Add`) and from the `EgressDNS.Run` loop each time the timer for the name with the nearest TTL fires.

---

## Verification Commands

### Check EgressFirewall Status

```bash
# Get EgressFirewall in namespace
kubectl get egressfirewall -n backend

# Show EgressFirewall rules
kubectl get egressfirewall -n backend default -o yaml | grep -A50 egress
```

### Check ACLs in NBDB

```bash
# List ACLs for EgressFirewall
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find ACL external_ids:\"k8s.ovn.org/owner-type\"=EgressFirewall external_ids:\"k8s.ovn.org/name\"=backend

# Show ACL details
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl list ACL <acl-uuid>
```

### Check Port Group

```bash
# Show port group for namespace
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find port_group external_ids:\"k8s.ovn.org/owner-type\"=Namespace external_ids:\"k8s.ovn.org/name\"=backend

# List ports in port group
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl get port_group <nsPG> ports
```

### Test Firewall Rules

```bash
# Test allowed destination
kubectl exec -n backend pod1 -- curl -v --connect-timeout 5 https://api.example.com
# Should succeed

# Test denied destination
kubectl exec -n backend pod1 -- curl -v --connect-timeout 5 https://blocked.com
# Should time out (the packet is dropped, no reset is sent)
```

---

## Common Issues

Run the `ovn-nbctl` commands below in the `nb-ovsdb` container of the `ovnkube-node` pod on the pod's node.

### Issue 1: All Egress Traffic Blocked

**Possible Causes**:
1. A broad `Deny` rule is listed before the `Allow` rules (the first matching rule wins)
2. An `Allow` rule has the wrong CIDR, port or protocol

```bash
# ACLs with priority and match
ovn-nbctl --columns=priority,action,match find ACL \
  external_ids:\"k8s.ovn.org/owner-type\"=EgressFirewall external_ids:\"k8s.ovn.org/name\"=<namespace>
```

### Issue 2: DNS Name Rule Not Working

**Possible Causes**:
1. The name does not resolve from ovnkube-controller
2. The client resolved the name to an IP that is not (yet) in the address set; the address set is refreshed when the record TTL expires, at least every 30 minutes

```bash
# Address set for the DNS name and its resolved IPs
ovn-nbctl find address_set \
  external_ids:\"k8s.ovn.org/owner-type\"=EgressFirewallDNS external_ids:\"k8s.ovn.org/name\"=api.example.com
```

### Issue 3: EgressFirewall Not Applied to Namespace

**Possible Causes**:
1. The EgressFirewall status reports an error (`kubectl get egressfirewall -n <namespace> default -o jsonpath='{.status.status}'`)
2. The namespace port group has no ACLs or no ports

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep -i "egress firewall\|egressfirewall"

ovn-nbctl find port_group \
  external_ids:\"k8s.ovn.org/owner-type\"=Namespace external_ids:\"k8s.ovn.org/name\"=<namespace>
ovn-nbctl get port_group <nsPG> acls
ovn-nbctl get port_group <nsPG> ports
```

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Egress traffic with EgressIP SNAT
- [EgressService](egressservice.md) - Service-level egress source IP
- [EgressQoS](egressqos.md) - QoS marking for egress traffic
- [EgressFirewall Controller](../../controllers/ovn-controller/egressfirewall-controller.md) - Controller implementation
- [EgressFirewall CRD](../../api-reference/crds/egressfirewall.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
