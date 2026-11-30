# OVN-Kubernetes Controllers

> **Last Updated**: 2026-04-17
> **Architecture Mode**: **Interconnect (DEFAULT)**
> **Status**: Phase 2 - **COMPLETE** 🎉
> **Controllers Documented**: 29/29 (100%)
> **Documentation Lines**: ~40,000
> **Completion Date**: 2026-04-17

---

## 🎉 Phase 2 Complete!

**All 29 OVN-Kubernetes controllers are now fully documented!**

This comprehensive documentation set includes:
- ✅ **Architecture diagrams** - Component relationships and data flows
- ✅ **Reconciliation logic** - State machines and event handling
- ✅ **Code-level details** - Key functions, data structures, and patterns
- ✅ **Troubleshooting guides** - 5+ scenarios per controller with debug commands
- ✅ **Metrics & monitoring** - Prometheus queries and alert examples
- ✅ **Testing guidance** - Unit test patterns and E2E test references

**Quick Navigation**:
- New to OVN-Kubernetes? Start with [Architecture Overview](../architecture/index.md)
- Looking for a specific controller? Use the tables below or Ctrl+F
- Understanding controller relationships? See [Common Patterns](#common-patterns)
- Troubleshooting an issue? Check controller-specific troubleshooting sections

---

## ⚠️ Architecture Note

All controller documentation is for **Interconnect Mode ONLY** (default, distributed architecture).

Central Mode is **DEPRECATED** and will be removed. See [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md).

---

## Overview

OVN-Kubernetes uses a **distributed three-tier controller architecture**:

```
Tier 1: Cluster-Level (ovnkube-cluster-manager)
  ├─ Cluster-wide coordination
  ├─ Resource allocation (subnets, IPs, Node IDs)
  └─ Zone status consolidation

Tier 2: Zone-Level (ovnkube-controller, per-node)
  ├─ Network topology management
  ├─ Service load balancing
  └─ Policy enforcement

Tier 3: Node-Level (ovnkube-node)
  ├─ Pod network setup (CNI)
  ├─ Local configuration
  └─ Gateway management
```

**Total Controllers**: 29 controllers across all tiers

**Documentation Progress**: ✅ **100% COMPLETE** (All 29 controllers documented)

---

## Cluster-Level Controllers (ovnkube-cluster-manager)

**Pod**: `ovnkube-control-plane`
**Container**: `ovnkube-cluster-manager`
**Deployment**: 3 replicas on control plane nodes (active-passive with leader election)
**Scope**: Cluster-wide

| # | Controller | Purpose | Status | Doc | Metrics Port |
|---|------------|---------|--------|-----|--------------|
| 1 | Default Network Cluster | IP/MAC/Subnet allocation for default network | ✅ Complete | [doc](cluster-manager/default-network-cluster.md) | 9109 |
| 2 | Zone Cluster | Node ID and Tunnel ID allocation | ✅ Complete | [doc](cluster-manager/zone-cluster.md) | 9109 |
| 3 | EgressIP Cluster | EgressIP node assignment and health monitoring | ✅ Complete | [doc](cluster-manager/egressip-cluster.md) | 9109 |
| 4 | EgressService Cluster | EgressService node coordination | ✅ Complete | [doc](cluster-manager/egressservice-cluster.md) | 9109 |
| 5 | User Defined Network | UDN lifecycle and NetworkAttachmentDefinition management | ✅ Complete | [doc](cluster-manager/userdefinednetwork-cluster.md) | 9109 |
| 6 | EndpointSlice Mirror | Cross-network EndpointSlice mirroring for UDN | ✅ Complete | [doc](cluster-manager/endpointslicemirror-cluster.md) | 9109 |
| 7 | DNS Name Resolver | DNS resolution for EgressFirewall rules | ✅ Complete | [doc](cluster-manager/dnsnameresolver-cluster.md) | 9109 |
| 8 | Network Connect Cluster | Inter-UDN connectivity via ClusterNetworkConnect | ✅ Complete | [doc](cluster-manager/networkconnect-cluster.md) | 9109 |
| 9 | Route Advertisements | BGP route generation for FRR | ✅ Complete | [doc](cluster-manager/routeadvertisements-cluster.md) | 9109 |

**Progress**: 9/9 complete (100%)

---

## Zone-Level Controllers (ovnkube-controller)

**Pod**: `ovnkube-node`
**Container**: `ovnkube-controller`
**Deployment**: 1 per node (DaemonSet)
**Scope**: Per-zone (default: 1 node = 1 zone)

| # | Controller | Purpose | Status | Doc | Metrics Port |
|---|------------|---------|--------|-----|--------------|
| 10 | Default Network Controller | Primary network topology and pod IPAM | ✅ Complete | [doc](ovn-controller/default-network-controller.md) | 9108 |
| 11 | Services Controller | Service load balancing via OVN Load_Balancer | ✅ Complete | [doc](ovn-controller/services-controller.md) | 9108 |
| 12 | Admin Network Policy Controller | ANP/BANP cluster-wide policy enforcement | ✅ Complete | [doc](ovn-controller/adminnetworkpolicy-controller.md) | 9108 |
| 13 | Network Policy Controller | Namespace-scoped NetworkPolicy enforcement | ✅ Complete | [doc](ovn-controller/networkpolicy-controller.md) | 9108 |
| 14 | Egress Firewall Controller | Namespace egress filtering via ACLs | ✅ Complete | [doc](ovn-controller/egressfirewall-controller.md) | 9108 |
| 15 | Network QoS Controller | DSCP marking and bandwidth shaping | ✅ Complete | [doc](ovn-controller/networkqos-controller.md) | 9108 |
| 16 | EgressIP Zone Controller | Local EgressIP SNAT configuration | ✅ Complete | [doc](ovn-controller/egressip-zone-controller.md) | 9108 |
| 17 | EgressService Zone Controller | Local EgressService routing | ✅ Complete | [doc](ovn-controller/egressservice-zone-controller.md) | 9108 |
| 18 | Network Connect Controller | Inter-UDN routing configuration | ✅ Complete | [doc](ovn-controller/networkconnect-controller.md) | 9108 |
| 19 | APB Route Master Controller | Policy-based routing for external gateways | ✅ Complete | [doc](ovn-controller/apbroute-master-controller.md) | 9108 |
| 20 | Unidling Controller | Idle service scaling (0 → N replicas) | ✅ Complete | [doc](ovn-controller/unidling-controller.md) | 9108 |
| 21 | UDN Enabled Services Controller | Multi-network service load balancing | ✅ Complete | [doc](ovn-controller/udnenabledsvc-controller.md) | 9108 |
| 22 | Layer2 UDN Network Controller | Layer2 topology UDN network infrastructure | ✅ Complete | [doc](ovn-controller/udn-layer2-network-controller.md) | 9108 |
| 23 | Layer3 UDN Network Controller | Layer3 topology UDN network infrastructure | ✅ Complete | [doc](ovn-controller/udn-layer3-network-controller.md) | 9108 |
| 24 | Localnet UDN Network Controller | Localnet topology UDN network infrastructure | ✅ Complete | [doc](ovn-controller/udn-localnet-network-controller.md) | 9108 |

**Progress**: 15/15 complete (100%)

---

## Node-Level Controllers (ovnkube-node)

**Pod**: `ovnkube-node`
**Container**: `ovnkube-controller` (shared with zone controllers)
**Deployment**: 1 per node (DaemonSet)
**Scope**: Per-node (local pod interfaces, gateway configuration)

| # | Controller | Purpose | Status | Doc | Metrics Port |
|---|------------|---------|--------|-----|--------------|
| 25 | Default Node Network Controller | Local pod network setup (veth, OVS ports) | ✅ Complete | [doc](node/default-node-network-controller.md) | 9107 |
| 26 | User Defined Node Network Controller | Secondary network pod setup | ✅ Complete | [doc](node/userdefinednode-network-controller.md) | 9107 |
| 27 | EgressIP Node Controller | Local EgressIP interface configuration | ✅ Complete | [doc](node/egressip-node-controller.md) | 9107 |
| 28 | EgressService Node Controller | Local EgressService nftables SNAT rules | ✅ Complete | [doc](node/egressservice-node-controller.md) | 9107 |
| 29 | APB Route Node Controller | Local policy routing conntrack cleanup | ✅ Complete | [doc](node/apbroute-node-controller.md) | 9107 |

**Progress**: 5/5 complete (100%)

---

## Controller Dependencies

### Tier 1 → Tier 2 Dependencies

```
Cluster Manager (Tier 1)
├─ Default Network Cluster → Default Network Controller (Tier 2)
│  └─ Allocates subnet → Controller uses for pod IPAM
├─ Zone Cluster → All Zone Controllers (Tier 2)
│  └─ Allocates Node ID → Controllers use for zone identification
├─ EgressIP Cluster → EgressIP Zone Controller (Tier 2)
│  └─ Assigns EgressIP to node → Controller configures SNAT
└─ EgressService Cluster → EgressService Zone Controller (Tier 2)
   └─ Assigns service to node → Controller configures routing
```

### Tier 2 → Tier 3 Dependencies

```
Zone Controllers (Tier 2)
├─ Default Network Controller → Default Node Network Controller (Tier 3)
│  └─ Creates LSP in NBDB → Node controller configures veth and OVS port
├─ EgressIP Zone Controller → EgressIP Node Controller (Tier 3)
│  └─ Requires EgressIP on node → Node controller configures interface
└─ Services Controller → (Independent)
   └─ No node-level component (load balancing in OVN)
```

---

## Architecture References

For architectural context, see:

- **C3: Cluster Manager Component** - [diagram](../architecture/c4/components/cluster-manager.md)
- **C3: OVN Controller Component** - [diagram](../architecture/c4/components/ovn-controller.md)
- **C3: Node Infrastructure** - [diagram](../architecture/c4/components/node.md)
- **C2: Container Diagram** - [overview](../architecture/c4/container.md)

---

## How to Use This Documentation

### For Users

**If you want to understand**:
- **How a feature works** → Find the controller in the table above
- **What CRD does** → Check the controller that manages it
- **Why something isn't working** → Check controller docs → Troubleshooting section

### For Developers

**If you want to**:
- **Modify a controller** → Read controller doc → Code-Level Details section
- **Add a new feature** → Find related controller → See reconciliation logic
- **Debug an issue** → Check controller doc → Metrics and Logs sections

### For Contributors

**If you want to document a controller**:
1. Use [controller-template.md](../templates/controller-template.md)
2. Read existing controller docs for examples
3. Follow [STYLE_GUIDE.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/STYLE_GUIDE.md) and [DIAGRAM_STANDARDS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/DIAGRAM_STANDARDS.md)
4. Submit PR following [CONTRIBUTING_DOCS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/CONTRIBUTING_DOCS.md)

---

## Documentation Status

| Week | Controllers | Status | Completion |
|------|-------------|--------|------------|
| **Week 5-6** | Cluster Manager (9) | ✅ Complete | 9/9 (100%) |
| **Week 7-8** | OVN Controllers (12) | ✅ Complete | 12/12 (100%) |
| **Week 9-10** | Node Controllers (5) | ✅ Complete | 5/5 (100%) |
| **Week 11-12** | Finalization | 🚧 In Progress | - |

**Overall Progress**: 29/29 (100%)
**Achieved**: Completed 2026-04-17, UDN controllers added 2026-05-05 (on schedule!)

---

## Metrics & Monitoring

All controllers expose Prometheus metrics:

| Component | Metrics Port | Endpoint |
|-----------|--------------|----------|
| ovnkube-cluster-manager | 9109 | `/metrics` |
| ovnkube-controller (zone) | 9108 | `/metrics` |
| ovnkube-node | 9107 | `/metrics` |

**Common Metrics** (all controllers):
- `controller_reconcile_duration_seconds` - Reconciliation latency
- `controller_reconcile_errors_total` - Reconciliation error count
- `controller_queue_depth` - Work queue depth

**Controller-specific metrics**: See individual controller documentation.

---

## Testing

All controllers have:
- **Unit tests**: `*_test.go` files (Ginkgo/Gomega)
- **Integration tests**: OVSDB harness tests
- **E2E tests**: `test/e2e/e2e_*.go`

**Running tests**:
```bash
# All controller tests
make test

# Specific controller
make test GINKGO_FOCUS="EgressIP Cluster Controller"

# E2E tests
make test-e2e
```

---

## Common Patterns

All controllers follow common patterns:

### 1. Watch-Queue-Reconcile Pattern

```go
// Event handler adds to queue
func (c *Controller) onResourceAdd(obj interface{}) {
    key, _ := cache.MetaNamespaceKeyFunc(obj)
    c.queue.Add(key)
}

// Worker processes from queue
func (c *Controller) processNextWorkItem() bool {
    key, quit := c.queue.Get()
    defer c.queue.Done(key)

    err := c.syncResource(key.(string))
    // Handle errors with exponential backoff
}

// Reconcile to desired state
func (c *Controller) syncResource(key string) error {
    // Get resource
    // Validate
    // Compute desired state
    // Apply to OVN/K8s
    // Update status
}
```

### 2. Leader Election (Cluster-Manager)

```go
// Only leader executes
if !c.isLeader() {
    return nil
}

// Leader-only operations
```

### 3. NBDB Operations (Zone Controllers)

```go
// Create OVN resource
lrp := &nbdb.Logical_Router_Policy{...}
ops, err := libovsdbops.CreateOrUpdateLogicalRouterPolicyOps(
    c.nbClient, nil, lrp,
)
_, err = libovsdbops.TransactAndCheck(c.nbClient, ops)
```

---

## References

- **Controller Template**: [templates/controller-template.md](../templates/controller-template.md)
- **Style Guide**: [STYLE_GUIDE.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/STYLE_GUIDE.md)
- **Contributing**: [CONTRIBUTING_DOCS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/standards/CONTRIBUTING_DOCS.md)
- **Architecture Requirements**: [ARCHITECTURE_REQUIREMENTS.md](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/docs/planning/roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial controllers index (Phase 2 start) |
| 2.0 | 2026-04-17 | Documentation Team | Phase 2 complete - All 26 controllers documented |

---

**🎉 Phase 2 COMPLETE**: All 29 OVN-Kubernetes controllers documented!
**Timeline**: Weeks 5-10 (Completed 2026-04-17), UDN controllers added Week 21 (2026-05-05)
**Next Phase**: Phase 3 - Testing & Coverage Documentation (Weeks 13-16)
