# Architecture Documentation Requirements

**Status**: MANDATORY
**Last Updated**: 2026-04-16
**Applies To**: All architecture documentation, diagrams, and code examples

---

## ⚠️ CRITICAL REQUIREMENT

**ALL documentation MUST use Interconnect Mode Architecture ONLY.**

### What is Interconnect Mode?

Interconnect Mode is the **DEFAULT and ONLY supported architecture** for ovn-kubernetes starting from release 1.2.

**Central Mode is DEPRECATED and will be removed in future releases.**

---

## Architecture Mode: Interconnect (DEFAULT)

### Component Structure

#### Control Plane Nodes

**Pod**: `ovnkube-control-plane`

**Container**:
- `ovnkube-cluster-manager`
  - Watches K8s API for nodes
  - Allocates pod subnets to each node
  - Allocates join subnet IPs
  - Allocates transit subnet IPs
  - Consolidates zone statuses across all nodes

#### All Nodes (Control Plane + Worker)

**Pod**: `ovnkube-node`

**Containers**:
1. `ovnkube-controller`
   - OVN-Kubernetes component (zone controller)
   - Allocates pod IPs from pod subnet (IPAM)
   - Watches K8s API for objects (nodes, pods, services, endpoints, network policies, CRs)
   - Translates K8s objects into OVN logical entities
   - Stores OVN entities in local NBDB
   - Runs CNI executable (CNI ADD/DEL)
   - Creates veth pairs for pods
   - Creates OVS ports on bridge
   - Programs iptables and gateway flows

2. `nbdb`
   - Native OVN component
   - Runs OVN Northbound Database
   - **LOCAL to this node** (standalone, no RAFT)
   - Stores logical elements created by ovnkube-controller

3. `northd`
   - Native OVN component
   - Converts NBDB logical elements to SBDB logical flows

4. `sbdb`
   - Native OVN component
   - Stores logical flows created by northd
   - **LOCAL to this node** (standalone, no RAFT)

5. `ovn-controller`
   - Native OVN component
   - Connects to **local** SBDB
   - Converts SBDB logical flows to OpenFlow
   - Programs OVS

**Pod**: `ovs-node`

**Container**:
- `ovs-daemons`
  - OVS daemon and database
  - Virtual switch for packet forwarding

---

## Key Architecture Principles

### 1. Distributed Control Plane

**Each node is a "zone"** (default: 1 node = 1 zone)

- OVN databases (NBDB, SBDB) run **locally on each node**
- No RAFT consensus needed
- No centralized database cluster
- Each node is self-contained

### 2. Local Database Storage

**OVN Northbound DB**:
- Runs on **every node**
- Standalone mode (no RAFT)
- Contains information **local to this node only**

**OVN Southbound DB**:
- Runs on **every node**
- Standalone mode (no RAFT)
- Contains information **local to this node only**

### 3. Zone-Based Controller

**ovnkube-controller**:
- Runs on **every node** (inside ovnkube-node pod)
- Processes K8s objects **relevant to its zone**
- Stores topology in **local NBDB**

### 4. Interconnection

Nodes/zones communicate via:
- OVN-managed GENEVE tunnels
- Transit switch architecture
- OVN Interconnect feature (not ovn-ic daemon)

---

## Why Interconnect Mode?

Reference: `docs/architecture/index.md`

### Stability
- Local databases eliminate RAFT split-brain issues
- Database failure impact isolated to single node
- Improved overall stack stability

### Scale
- Each SBDB handles only **one connection** (local ovn-controller)
- Linear horizontal scaling with node count
- No centralized database bottleneck

### Performance
- Controller processes only **node-relevant objects**
- Reduced data processing per node
- Lower operational latency
- Lighter control plane

### Security
- Infrastructure traffic contained **within each node**
- Reduced cross-node chatter
- Better traffic isolation

---

## Documentation Guidelines

### ✅ CORRECT - Use These Terms

- "Interconnect Mode" or "Distributed Architecture"
- "ovnkube-cluster-manager" (cluster-level coordination)
- "ovnkube-controller" (zone controller, runs per-node)
- "Local NBDB/SBDB" (per-node databases)
- "Zone" (default: 1 node = 1 zone)
- "Standalone database" (no RAFT)

### ❌ INCORRECT - Do NOT Use

- "Central Mode" (deprecated)
- "ovnkube-master" (deprecated component)
- "Centralized databases" (incorrect for interconnect)
- "RAFT database cluster" (not used in interconnect)
- "Control plane database" (databases are per-node)

---

## Diagram Requirements

### All Architecture Diagrams MUST Show

1. **Control Plane Nodes**:
   - `ovnkube-control-plane` pod
   - `ovnkube-cluster-manager` container
   - `ovnkube-node` pod (same as workers)
   - `ovs-node` pod (same as workers)

2. **Worker Nodes**:
   - `ovnkube-node` pod with 5 containers:
     - ovnkube-controller
     - nbdb (local)
     - sbdb (local)
     - northd
     - ovn-controller
   - `ovs-node` pod with ovs-daemons

3. **Database Topology**:
   - Show NBDB and SBDB as **per-node** (not centralized)
   - Mark as "standalone" or "local"
   - Do NOT show RAFT connections

4. **Interconnection**:
   - Show GENEVE tunnels between nodes
   - Show transit switch architecture (if detailed)

---

## Code Examples

### ✅ CORRECT Pod References

```yaml
# Cluster manager (control plane only)
apiVersion: v1
kind: Pod
metadata:
  name: ovnkube-control-plane-abc123
  namespace: ovn-kubernetes
spec:
  containers:
  - name: ovnkube-cluster-manager
```

```yaml
# Node controller (all nodes)
apiVersion: v1
kind: Pod
metadata:
  name: ovnkube-node-xyz789
  namespace: ovn-kubernetes
spec:
  containers:
  - name: ovnkube-controller
  - name: nbdb
  - name: sbdb
  - name: northd
  - name: ovn-controller
```

### ❌ INCORRECT References

```yaml
# DO NOT USE - this is deprecated central mode
apiVersion: v1
kind: Pod
metadata:
  name: ovnkube-master-abc123  # WRONG - deprecated
```

---

## Validation Checklist

Before publishing any architecture documentation, verify:

- [ ] Uses "Interconnect Mode" terminology
- [ ] Shows ovnkube-cluster-manager (not ovnkube-master)
- [ ] Shows ovnkube-controller running per-node
- [ ] Shows NBDB/SBDB as local to each node
- [ ] Does NOT show RAFT database clustering
- [ ] Does NOT reference deprecated central mode
- [ ] Diagrams match `docs/architecture/index.md`
- [ ] References the correct image files:
  - `images/ovnkube-distributed-components.png`
  - `images/ovnkube-distributed-arch-cp.png`
  - `images/ovnkube-distributed-arch-dp.png`

---

## Enforcement

**This is a MANDATORY requirement for ALL documentation.**

Any documentation, diagram, or example that references central mode or deprecated components:
- ❌ MUST be rejected in code review
- ⚠️ MUST be flagged for immediate correction
- 🔄 MUST be updated before merging

---

## References

- **Primary Source**: `docs/architecture/index.md`
- **OVN Interconnect**: https://docs.ovn.org/en/latest/tutorials/ovn-interconnection.html
- **ovn-ic man page**: https://man7.org/linux/man-pages/man8/ovn-ic.8.html

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial requirements - Interconnect Mode mandatory |
