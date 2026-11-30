# IC Mode Architecture Analysis - Per-Node Resource Isolation

**Date**: 2026-07-01  
**Issue**: Shared resources being incorrectly deduplicated across nodes  
**Severity**: Critical - Graph loses per-node isolation  

---

## Problem Statement

In IC (Interconnect) Mode, each node has its own NBDB with **logically separate instances** of "shared" resources like `ovn_cluster_router`, `transit_switch`, and `join`. These have the **same name** but **different UUIDs** per node.

**Current extractor behavior**: Deduplicates by name → **merges 3 distinct resources into 1**

**Result**: Knowledge graph shows 1 ovn_cluster_router when there are actually 3 different instances.

---

## Evidence: Per-Node Resource Isolation

### 1. ovn_cluster_router (3 distinct instances)

| Node | UUID | Name |
|------|------|------|
| ovn-worker | `c4785608-1f71-4202-901a-b4f928b19877` | ovn_cluster_router |
| ovn-worker2 | `2ff1da93-2688-4894-adc5-23d3853703c8` | ovn_cluster_router |
| ovn-control-plane | `7efe4792-d69d-4fff-84dd-ca6f75622f16` | ovn_cluster_router |

**Status**: ❌ **3 different routers, same name**

### 2. transit_switch (3 distinct instances)

| Node | UUID | Name |
|------|------|------|
| ovn-worker | `1be3dd2d-929c-4602-9799-b5385ab510e1` | transit_switch |
| ovn-worker2 | `32a76876-8796-40c0-984e-43aeea74e79d` | transit_switch |
| ovn-control-plane | `2b006460-9264-4071-82cb-6edae051bb5c` | transit_switch |

**Status**: ❌ **3 different switches, same name**

### 3. join (3 distinct instances)

| Node | UUID | Name |
|------|------|------|
| ovn-worker | `b7b23912-8503-47d1-81ee-4596a3ef3f06` | join |
| ovn-worker2 | `0d997927-f610-48bf-8958-ec3194339f98` | join |
| ovn-control-plane | `8e3e67b3-d2f9-44ad-b4cf-164264198e16` | join |

**Status**: ❌ **3 different switches, same name**

---

## Current Deduplication Logic (WRONG)

```python
# In extract_live_nbdb_ic.py

# Skip if already processed (shared resources like join, transit_switch)
if name in self.processed_switches:
    continue  # ❌ WRONG - skips based on name, ignores UUID

self.processed_switches.add(name)
```

**Problem**: Uses `name` as unique key, but in IC mode **name is NOT unique across nodes**.

**Result**:
- First node's transit_switch: ✅ Extracted
- Second node's transit_switch: ❌ **SKIPPED** (name already seen)
- Third node's transit_switch: ❌ **SKIPPED** (name already seen)

**Impact**: Knowledge graph shows 1 transit_switch instead of 3.

---

## IC Mode Architecture

### Per-Node NBDB Isolation

In IC mode, each node runs:
1. **Local NBDB** (nb-ovsdb container in ovnkube-node pod)
2. **Local SBDB** (sb-ovsdb container in ovnkube-node pod)
3. **Local ovn-controller** (connects local NBDB to local OVS)

**Key principle**: Each node's NBDB is **independent** and contains only that node's view of the topology.

### Resource Categories

#### Category A: Truly Per-Node Resources (Unique Names)

These have unique names per node:

| Resource Type | Examples | UUID Uniqueness |
|---------------|----------|-----------------|
| Node switches | `ovn-worker`, `ovn-worker2`, `ovn-control-plane` | ✅ Unique name + UUID |
| External switches | `ext_ovn-worker`, `ext_ovn-worker2` | ✅ Unique name + UUID |
| Gateway routers | `GR_ovn-worker`, `GR_ovn-worker2` | ✅ Unique name + UUID |
| Pod LSPs | `default_test-pod-worker1` | ✅ Unique name + UUID |

**Current handling**: ✅ **Correct** - no deduplication issues

#### Category B: Per-Node Replicated Resources (Same Name, Different UUID)

These have the **same name** across nodes but **different UUIDs**:

| Resource Type | Name | Instances | Current Behavior |
|---------------|------|-----------|------------------|
| Cluster router | `ovn_cluster_router` | 3 (one per node) | ❌ Merged into 1 |
| Transit switch | `transit_switch` | 3 (one per node) | ❌ Merged into 1 |
| Join switch | `join` | 3 (one per node) | ❌ Merged into 1 |

**Current handling**: ❌ **WRONG** - incorrectly deduplicated by name

---

## Remote Ports: Inter-Node Connections

Transit switches have **remote-type ports** that represent connections to other nodes:

### transit_switch on ovn-worker

```
Port: tstor-ovn-worker
  type: router
  addresses: [router]
  → Local router port (THIS node)

Port: tstor-ovn-control-plane
  type: remote  ← CONNECTION TO REMOTE NODE
  addresses: ["0a:58:64:58:00:02 100.88.0.2/16"]
  → Points to ovn-control-plane's transit switch

Port: tstor-ovn-worker2
  type: remote  ← CONNECTION TO REMOTE NODE
  addresses: ["0a:58:64:58:00:04 100.88.0.4/16"]
  → Points to ovn-worker2's transit switch
```

**Meaning**: 
- `type: router` = local connection (this node's router)
- `type: remote` = **inter-node tunnel** (Geneve tunnel to remote node's transit switch)

---

## What Should Be in Knowledge Graph

### Current (WRONG)

```
Neo4j:
  LogicalRouter: ovn_cluster_router (1 node)
  LogicalSwitch: transit_switch (1 node)
  LogicalSwitch: join (1 node)
```

**Total**: 1 + 1 + 1 = 3 "shared" resources

### Correct (IC Mode)

```
Neo4j:
  LogicalRouter: ovn_cluster_router@ovn-worker (UUID: c478...)
  LogicalRouter: ovn_cluster_router@ovn-worker2 (UUID: 2ff1...)
  LogicalRouter: ovn_cluster_router@ovn-control-plane (UUID: 7efe...)
  
  LogicalSwitch: transit_switch@ovn-worker (UUID: 1be3...)
  LogicalSwitch: transit_switch@ovn-worker2 (UUID: 32a7...)
  LogicalSwitch: transit_switch@ovn-control-plane (UUID: 2b00...)
  
  LogicalSwitch: join@ovn-worker (UUID: b7b2...)
  LogicalSwitch: join@ovn-worker2 (UUID: 0d99...)
  LogicalSwitch: join@ovn-control-plane (UUID: 8e3e...)
```

**Total**: 3 + 3 + 3 = 9 distinct resources (one per node)

**Plus inter-node connections**:
```
transit_switch@ovn-worker
  -[HAS_REMOTE_PORT]-> tstor-ovn-control-plane
    -[TUNNELS_TO]-> transit_switch@ovn-control-plane
  -[HAS_REMOTE_PORT]-> tstor-ovn-worker2
    -[TUNNELS_TO]-> transit_switch@ovn-worker2
```

---

## Interconnection Mechanisms

### 1. Geneve Tunnels (Transit Switch Remote Ports)

**Purpose**: Connect transit switches across nodes for pod-to-pod traffic

**Mechanism**: `type: remote` ports on transit_switch

**Example**:
```
transit_switch@ovn-worker:
  Port: tstor-ovn-worker2 (type=remote, addr=100.88.0.4/16)
    → Geneve tunnel to worker2's transit_switch

transit_switch@ovn-worker2:
  Port: tstor-ovn-worker (type=remote, addr=100.88.0.3/16)
    → Geneve tunnel back to worker1's transit_switch
```

**Ontology representation**:
```turtle
runtime:ovn/lsp/tstor-ovn-worker2@worker
    a ovnk:LogicalSwitchPort ;
    ovnk:portType "remote" ;
    ovnk:tunnelTo runtime:ovn/ls/transit_switch@worker2 .
```

### 2. Join Switch Interconnection

**Purpose**: Connect gateway routers and cluster routers

**Mechanism**: Each node's join switch has router-type ports connecting to:
- Local `ovn_cluster_router`
- Local `GR_*` router

**NOT interconnected across nodes** (each join is local to its node)

### 3. Cluster Router Replication

**Purpose**: Each node has its own ovn_cluster_router for local routing decisions

**Interconnection**: Via transit switch (routers connect to their local transit_switch, which tunnels to remote nodes)

**NOT directly connected** router-to-router across nodes

---

## Required Fixes

### Fix 1: UUID-Based Deduplication

**Change from name-based to UUID-based deduplication**:

```python
# WRONG (current)
if name in self.processed_switches:
    continue
self.processed_switches.add(name)

# CORRECT (fix)
resource_key = f"{uuid}"  # UUID is globally unique
if resource_key in self.processed_switches:
    continue
self.processed_switches.add(resource_key)
```

### Fix 2: Node-Scoped Resource URIs

**Add node scope to resource URIs**:

```python
# WRONG (current)
switch_uri = RUNTIME[f"ovn/ls/{name}"]  # transit_switch

# CORRECT (fix)
switch_uri = RUNTIME[f"ovn/ls/{name}@{node_name}"]  # transit_switch@ovn-worker
```

**Alternative**: Use UUID in URI (always unique):
```python
switch_uri = RUNTIME[f"ovn/ls/{uuid}"]
```

### Fix 3: Extract Remote Port Tunnel Connections

**Detect `type: remote` ports and create tunnel relationships**:

```python
if port_type == 'remote':
    # Extract remote node from port name: tstor-ovn-worker2 → ovn-worker2
    remote_node = extract_remote_node(lsp_name)
    
    # Create tunnel relationship
    remote_switch_uri = RUNTIME[f"ovn/ls/transit_switch@{remote_node}"]
    self.graph.add((lsp_uri, OVNK.tunnelsTo, remote_switch_uri))
```

### Fix 4: Track Discovered Node in Resource ID

**Include discoveredOnNode in unique key**:

```python
# Resource identity in IC mode
resource_id = f"{name}@{discovered_node}"  # transit_switch@ovn-worker

# Or use UUID (simpler)
resource_id = uuid  # Already globally unique
```

---

## Complete Resource Inventory

### Resources to De-duplicate by UUID (not name)

| Resource Type | Name Pattern | Instances | Strategy |
|---------------|--------------|-----------|----------|
| LogicalRouter | `ovn_cluster_router` | 3 | UUID or name@node |
| LogicalRouter | `GR_*` | 3 | Already unique name ✅ |
| LogicalSwitch | `transit_switch` | 3 | UUID or name@node |
| LogicalSwitch | `join` | 3 | UUID or name@node |
| LogicalSwitch | `ext_*` | 3 | Already unique name ✅ |
| LogicalSwitch | `ovn-*` (node switches) | 3 | Already unique name ✅ |
| LogicalSwitchPort | Router/remote types | Many | Check by UUID |
| LogicalRouterPort | On ovn_cluster_router | 3+ per node | Check by UUID |

### Remote Ports Requiring Tunnel Relationships

| Port Name Pattern | Type | Source | Target | Connection Type |
|-------------------|------|--------|--------|-----------------|
| `tstor-ovn-worker` | remote | transit_switch@worker2 | transit_switch@worker | Geneve tunnel |
| `tstor-ovn-worker2` | remote | transit_switch@worker | transit_switch@worker2 | Geneve tunnel |
| `tstor-ovn-control-plane` | remote | transit_switch@worker | transit_switch@control-plane | Geneve tunnel |

---

## Impact Analysis

### Current State (WRONG)

```
Neo4j count by type:
  LogicalRouter: 4
    - ovn_cluster_router (MERGED 3→1) ❌
    - GR_ovn-worker ✅
    - GR_ovn-worker2 ✅
    - GR_ovn-control-plane ✅

  LogicalSwitch: 8
    - transit_switch (MERGED 3→1) ❌
    - join (MERGED 3→1) ❌
    - ovn-worker ✅
    - ovn-worker2 ✅
    - ovn-control-plane ✅
    - ext_ovn-worker ✅
    - ext_ovn-worker2 ✅
    - ext_ovn-control-plane ✅
```

**Missing**: 2 ovn_cluster_routers, 2 transit_switches, 2 joins = **6 resources**

### After Fix (CORRECT)

```
Neo4j count by type:
  LogicalRouter: 7  (+3)
    - ovn_cluster_router@ovn-worker ✅
    - ovn_cluster_router@ovn-worker2 ✅
    - ovn_cluster_router@ovn-control-plane ✅
    - GR_ovn-worker ✅
    - GR_ovn-worker2 ✅
    - GR_ovn-control-plane ✅
    - (1 more if there's a shared router)

  LogicalSwitch: 14  (+6)
    - transit_switch@ovn-worker ✅
    - transit_switch@ovn-worker2 ✅
    - transit_switch@ovn-control-plane ✅
    - join@ovn-worker ✅
    - join@ovn-worker2 ✅
    - join@ovn-control-plane ✅
    - ovn-worker ✅
    - ovn-worker2 ✅
    - ovn-control-plane ✅
    - ext_ovn-worker ✅
    - ext_ovn-worker2 ✅
    - ext_ovn-control-plane ✅
```

**Plus**: 6-9 tunnel relationships (remote ports)

---

## Ontology Extensions Needed

### New Relationship: tunnelsTo

```turtle
ovnk:tunnelsTo
    a owl:ObjectProperty ;
    rdfs:domain ovnk:LogicalSwitchPort ;
    rdfs:range ovnk:LogicalSwitch ;
    rdfs:comment "Remote-type LSP tunnels (via Geneve) to a LogicalSwitch on another node" .
```

### Property: discoveredOnNode

Already exists, but should be used in resource identity:

```turtle
ovnk:discoveredOnNode
    a owl:DatatypeProperty ;
    rdfs:domain ovnk:OVNResource ;
    rdfs:range xsd:string ;
    rdfs:comment "The Kubernetes node where this OVN resource was discovered" .
```

### Enhanced Resource Identity

**Option 1: Node-scoped URIs**
```turtle
runtime:ovn/lr/ovn_cluster_router@ovn-worker
runtime:ovn/lr/ovn_cluster_router@ovn-worker2
```

**Option 2: UUID-based URIs** (recommended)
```turtle
runtime:ovn/lr/c4785608-1f71-4202-901a-b4f928b19877
runtime:ovn/lr/2ff1da93-2688-4894-adc5-23d3853703c8
```

Both include `ovnk:name` and `ovnk:discoveredOnNode` as properties.

---

## Recommended Solution

### Approach: UUID-Based Resource Identity

**Why**: 
- UUIDs are guaranteed unique across all nodes
- No naming conflicts
- Matches OVN's internal identity model
- Simpler deduplication logic

**Implementation**:

1. **Use UUID as primary key** (not name)
2. **Add name and node as properties**
3. **Create tunnel relationships** for remote ports
4. **No deduplication** by name (only by UUID)

### Code Changes Required

```python
class ICModeNBDBExtractor:
    def __init__(self):
        # Change from name-based to UUID-based tracking
        self.processed_resources: Set[str] = set()  # UUIDs

    def extract_switches(self, pod_name, node_name):
        for line in output.split('\n'):
            uuid = parts[0]
            name = parts[1].strip('()')
            
            # UUID-based deduplication (not name)
            if uuid in self.processed_resources:
                continue
            
            self.processed_resources.add(uuid)
            
            # UUID-based URI
            switch_uri = RUNTIME[f"ovn/ls/{uuid}"]
            
            # Properties include name and node
            self.graph.add((switch_uri, OVNK.uuid, Literal(uuid)))
            self.graph.add((switch_uri, OVNK.name, Literal(name)))
            self.graph.add((switch_uri, OVNK.discoveredOnNode, Literal(node_name)))
```

---

## Testing Plan

### 1. Verify Resource Count

```cypher
// Should be 3 ovn_cluster_routers (one per node)
MATCH (lr:LogicalRouter)
WHERE lr.name = "ovn_cluster_router"
RETURN lr.uuid, lr.discoveredOnNode
// Expected: 3 rows
```

### 2. Verify Transit Switch Interconnections

```cypher
// Should find remote ports tunneling between transit switches
MATCH (ts1:LogicalSwitch {name: "transit_switch"})<-[:ATTACHEDTO]-(lsp:LogicalSwitchPort {portType: "remote"})
      -[:TUNNELSTO]->(ts2:LogicalSwitch {name: "transit_switch"})
WHERE ts1.discoveredOnNode <> ts2.discoveredOnNode
RETURN ts1.discoveredOnNode AS source_node, 
       lsp.name AS tunnel_port,
       ts2.discoveredOnNode AS target_node
// Expected: 6 rows (bidirectional tunnels: 3 nodes × 2 directions)
```

### 3. Verify Per-Node Isolation

```cypher
// Each node should have its own set of "shared" resources
MATCH (n {name: "transit_switch"})
RETURN n.discoveredOnNode AS node, count(DISTINCT n.uuid) AS instances
// Expected: 3 nodes, 1 instance each
```

---

## Summary

**Problem**: IC mode creates per-node instances of "shared" resources (ovn_cluster_router, transit_switch, join) with same name but different UUIDs. Current extractor deduplicates by name, **merging 3 distinct resources into 1**.

**Impact**: 
- 6 missing resources (2 routers + 2 transit switches + 2 joins)
- Lost per-node isolation
- Missing inter-node tunnel connections

**Solution**:
1. Use UUID (not name) for deduplication
2. Use UUID-based URIs for resources
3. Extract remote-type ports and create tunnel relationships
4. Preserve per-node resource instances

**Expected improvement**: 
- Resources: 85 → ~91 nodes (+6)
- Relationships: 73 → ~82 (+6-9 tunnel connections)
- Topology accuracy: 100%

---

**Analysis Date**: 2026-07-01  
**Resources Affected**: ovn_cluster_router (3), transit_switch (3), join (3)  
**Missing Connections**: ~6-9 inter-node tunnels  
**Recommended Fix**: UUID-based deduplication + tunnel relationship extraction
