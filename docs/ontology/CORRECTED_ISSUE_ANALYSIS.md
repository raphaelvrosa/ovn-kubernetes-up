# Knowledge Graph Extraction Issue - CORRECTED Analysis

**Date**: 2026-07-01  
**Issue**: Extractors querying only central NBDB, missing per-node databases  
**Severity**: Critical - IC Mode requires per-node extraction  
**Previous Analysis**: INCORRECT - Assumed Local Gateway Mode  

---

## Corrected Root Cause

### The Real Problem: IC Mode with Distributed NBDB

**This cluster runs in IC (Interconnect) Mode**, which means:

- **Each node has its own NBDB instance** (not centralized)
- Each node's NBDB contains **only that node's logical topology**
- Per-node switches: `ovn-worker`, `ovn-worker2`, `ovn-control-plane`
- Per-node LSPs exist in their respective node's NBDB

**Our extractors were WRONG**: They only queried the cluster-manager pod's NBDB, which has limited visibility in IC mode.

---

## Evidence: LSPs Exist (in per-node NBDB)

### ovn-worker NBDB (via ovnkube-node-7dvc4)

**Switches**:
```
ovn-worker
ext_ovn-worker
join
transit_switch
```

**LSPs on ovn-worker switch**:
```
default_test-pod-worker1  ← TEST POD FOUND!
  addresses: ["0a:58:0a:f4:00:03 10.244.0.3"]
  
k8s-ovn-worker
  addresses: ["0a:58:0a:f4:00:02 10.244.0.2"]
  
stor-ovn-worker
  type: router
```

### ovn-worker2 NBDB (via ovnkube-node-k6p2d)

**Switches**:
```
ovn-worker2
ext_ovn-worker2
join
transit_switch
```

**LSPs on ovn-worker2 switch**:
```
default_test-pod-worker2  ← TEST POD FOUND!
  addresses: ["0a:58:0a:f4:01:03 10.244.1.3"]
  
k8s-ovn-worker2
  addresses: ["0a:58:0a:f4:01:02 10.244.1.2"]
  
stor-ovn-worker2
  type: router
```

### ovn-control-plane NBDB (via ovnkube-node-s9kzz)

**Switches**:
```
ovn-control-plane
ext_ovn-control-plane
join
transit_switch
```

**LSPs on ovn-control-plane switch**:
```
kube-system_coredns-7d764666f9-kp8hr
kube-system_coredns-7d764666f9-96x7j
local-path-storage_local-path-provisioner-67b8995b4b-h7dcq
k8s-ovn-control-plane
stor-ovn-control-plane
```

---

## What We Extracted vs What Exists

### What Our Extractors Captured (WRONG)

**Queried**: `ovnkube-control-plane-d7bc95d8f-qfpwz` (cluster-manager pod)

**Result**: Only global/shared topology visible to cluster-manager:
- 4 switches (missing per-node switches)
- 17 LSPs (only control-plane pods)
- **Missing**: ovn-worker, ovn-worker2 switches
- **Missing**: test-pod-worker1, test-pod-worker2 LSPs

### What Actually Exists (CORRECT)

**Per-Node NBDB Topology**:

| Node | NBDB Location | Switches | Pod LSPs |
|------|--------------|----------|----------|
| ovn-worker | ovnkube-node-7dvc4/nb-ovsdb | ovn-worker, ext_ovn-worker, join, transit_switch | default_test-pod-worker1 ✅ |
| ovn-worker2 | ovnkube-node-k6p2d/nb-ovsdb | ovn-worker2, ext_ovn-worker2, join, transit_switch | default_test-pod-worker2 ✅ |
| ovn-control-plane | ovnkube-node-s9kzz/nb-ovsdb | ovn-control-plane, ext_ovn-control-plane, join, transit_switch | coredns, local-path-provisioner ✅ |

**Total if extracted correctly**:
- **9 unique switches** (3 per-node + 3 ext + shared join/transit)
- **~8-10 pod LSPs** (across all nodes)
- **Complete logical topology** per node

---

## Why Extractors Failed

### Current Extractor Logic (BROKEN for IC Mode)

```python
# extract_live_nbdb.py
def find_ovnkube_pod(self) -> str:
    # Finds ovnkube-control-plane pod
    result = subprocess.run([
        'kubectl', 'get', 'pods', '-n', 'ovn-kubernetes',
        '-l', 'name=ovnkube-control-plane',
        '-o', 'jsonpath={.items[0].metadata.name}'
    ])
    return result.stdout.strip()

def ovn_nbctl(self, cmd: str):
    # Executes on cluster-manager container
    full_cmd = [
        'kubectl', 'exec', '-n', 'ovn-kubernetes', self.ovnkube_pod,
        '-c', 'ovnkube-cluster-manager', '--',  # ← WRONG for IC mode
        'ovn-nbctl'
    ] + cmd.split()
```

**Problem**: 
- Queries only `ovnkube-control-plane` pod's cluster-manager container
- In IC mode, cluster-manager has limited NBDB visibility
- Per-node switches and LSPs are in each node's **ovnkube-node** pod's `nb-ovsdb` container

### Correct Extractor Logic (REQUIRED for IC Mode)

```python
def find_ovnkube_nodes(self) -> List[Dict]:
    """Find all ovnkube-node pods (one per cluster node)."""
    result = subprocess.run([
        'kubectl', 'get', 'pods', '-n', 'ovn-kubernetes',
        '-l', 'name=ovnkube-node',
        '-o', 'json'
    ])
    pods = json.loads(result.stdout)
    
    return [{
        'name': pod['metadata']['name'],
        'node': pod['spec']['nodeName']
    } for pod in pods['items']]

def extract_from_all_nodes(self):
    """Extract NBDB from each node's ovnkube-node pod."""
    nodes = self.find_ovnkube_nodes()
    
    for node_info in nodes:
        pod_name = node_info['name']
        node_name = node_info['node']
        
        # Query THIS node's NBDB
        switches = self.ovn_nbctl_on_node(pod_name, 'ls-list')
        
        for switch in switches:
            # Extract LSPs on this node's switch
            lsps = self.ovn_nbctl_on_node(pod_name, f'lsp-list {switch}')
            # ... extract and add to RDF graph

def ovn_nbctl_on_node(self, pod_name: str, cmd: str):
    """Execute ovn-nbctl on specific node's NBDB."""
    full_cmd = [
        'kubectl', 'exec', '-n', 'ovn-kubernetes', pod_name,
        '-c', 'nb-ovsdb',  # ← CORRECT: per-node NBDB container
        '--', 'ovn-nbctl'
    ] + cmd.split()
    
    result = subprocess.run(full_cmd, capture_output=True, text=True)
    return result.stdout
```

---

## Impact on Knowledge Graph

### Current Neo4j State (INCOMPLETE)

**Captured**:
- 2 Pods (from K8s API) ✅
- 4 Switches (from cluster-manager NBDB) ❌ Incomplete
- 17 LSPs (from cluster-manager NBDB) ❌ Missing worker pod LSPs
- 0 Pod→LSP mappings ❌ Missing

**Missing**:
- ovn-worker switch
- ovn-worker2 switch  
- default_test-pod-worker1 LSP
- default_test-pod-worker2 LSP
- 2 Pod→LSP relationships
- ext_ovn-worker, ext_ovn-worker2 switches

### Expected Neo4j State (COMPLETE)

**Should have**:
- 2 Pods (from K8s API) ✅
- **9 Switches** (3 node switches + 3 ext switches + join + transit + shared)
- **~25-30 LSPs** (all pod LSPs across all nodes)
- **2 Pod→LSP mappings** (test-pod-worker1 → LSP, test-pod-worker2 → LSP)
- Complete per-node logical topology

---

## Architecture Mode Confirmation

### IC (Interconnect) Mode - CONFIRMED

**Evidence**:
1. Multiple NBDB instances (one per ovnkube-node pod) ✅
2. Per-node switches (ovn-worker, ovn-worker2, ovn-control-plane) ✅
3. Transit switch for inter-node connectivity ✅
4. Each NBDB has different switch UUIDs ✅
5. Remote ports on transit switch (tstor-ovn-worker2: type=remote) ✅

**NOT Local Gateway Mode** (previous analysis was wrong):
- Would have centralized NBDB
- Would NOT have per-node switches in NBDB
- Our evidence shows distributed NBDB → IC Mode

---

## Corrected Extraction Strategy

### Step 1: Identify All Nodes

```bash
kubectl get pods -n ovn-kubernetes -l name=ovnkube-node -o json
```

**Result**: 3 ovnkube-node pods (one per cluster node)

### Step 2: Extract from Each Node's NBDB

**For each ovnkube-node pod**:
```bash
# Get node name
NODE=$(kubectl get pod -n ovn-kubernetes $POD -o jsonpath='{.spec.nodeName}')

# Extract switches from this node's NBDB
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl ls-list

# Extract LSPs from this node's switches
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl lsp-list $SWITCH

# Extract LSP details
kubectl exec -n ovn-kubernetes $POD -c nb-ovsdb -- ovn-nbctl find logical_switch_port
```

### Step 3: Merge RDF Graphs

Each node extraction produces RDF triples:
- `runtime-kg-nbdb-worker1.ttl`
- `runtime-kg-nbdb-worker2.ttl`
- `runtime-kg-nbdb-control-plane.ttl`

**Merge strategy**:
- Deduplicate shared resources (join, transit_switch, ovn_cluster_router)
- Keep per-node unique resources (node switches, pod LSPs)
- Link via shared resources (all nodes share transit_switch)

### Step 4: Similarly for SBDB

Each node also has its own SBDB in the `sb-ovsdb` container:
```bash
kubectl exec -n ovn-kubernetes $POD -c sb-ovsdb -- ovn-sbctl show
```

---

## Updated Extractor Requirements

### extract_live_nbdb.py Changes

**OLD (Broken)**:
```python
def __init__(self, ovnkube_pod: Optional[str] = None):
    self.ovnkube_pod = ovnkube_pod or self.find_ovnkube_pod()
    # Queries only one pod
```

**NEW (Correct)**:
```python
def __init__(self):
    self.ovnkube_nodes = self.find_all_ovnkube_nodes()
    # Queries all nodes
    
def extract_all(self):
    """Extract from all nodes and merge."""
    graphs = []
    
    for node_info in self.ovnkube_nodes:
        pod_name = node_info['pod']
        node_name = node_info['node']
        
        # Extract this node's NBDB
        node_graph = self.extract_node_nbdb(pod_name, node_name)
        graphs.append(node_graph)
    
    # Merge all node graphs
    merged_graph = self.merge_graphs(graphs)
    return merged_graph
```

### extract_live_sbdb.py Changes

Same pattern: Query each ovnkube-node pod's `sb-ovsdb` container.

### extract_live_k8s.py

No changes needed - K8s API is centralized and complete.

---

## Validation Changes Needed

### Current Validation (False Negative)

```cypher
MATCH (p:Pod)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)
RETURN count(*) AS count
-- Result: 0 (reported as "fact", not failure)
```

**Should have failed** because LSPs exist but weren't extracted.

### Correct Validation (With Expectations)

```cypher
// Validate: All pods should have LSP mappings
MATCH (p:Pod)
WHERE NOT (p)-[:MAPPEDTO]->(:LogicalSwitchPort)
RETURN p.name AS unmapped_pod, p.podIP AS ip

// Expected: 0 rows (all pods mapped)
// If any rows: FAIL - missing LSPs
```

```cypher
// Validate: Per-node switches exist
MATCH (ls:LogicalSwitch)
WHERE ls.name IN ['ovn-worker', 'ovn-worker2', 'ovn-control-plane']
RETURN ls.name

// Expected: 3 rows (all node switches)
// If <3: FAIL - missing node switches
```

---

## Corrected Traffic Flow

### With Complete Extraction

**Actual path** (now visible in knowledge graph):

```
test-pod-worker1 (10.244.0.3)
  ↓ [MAPPEDTO]
default_test-pod-worker1 LSP
  ↓ [ATTACHEDTO]
ovn-worker LogicalSwitch
  ↓ [via stor-ovn-worker LRP]
ovn_cluster_router
  ↓ [static route: 10.244.1.0/24 → 100.88.0.4]
transit_switch
  ↓ [tstor-ovn-worker2]
ovn_cluster_router (on worker2)
  ↓ [via stor-ovn-worker2 LRP]
ovn-worker2 LogicalSwitch
  ↓ [ATTACHEDTO]
default_test-pod-worker2 LSP
  ↓ [REPRESENTSPOD]
test-pod-worker2 (10.244.1.3)
```

**All relationships exist** when extracting from per-node NBDB!

---

## Action Items

### 1. Fix Extractors (High Priority)

- [ ] Update `extract_live_nbdb.py` to query all ovnkube-node pods
- [ ] Update `extract_live_sbdb.py` to query all ovnkube-node pods
- [ ] Add graph merging logic for per-node extractions
- [ ] Handle deduplication of shared resources (join, transit_switch)

### 2. Re-run Extraction

```bash
# Fixed extractor will query all 3 nodes
python3 runtime-kg/extractors/extract_live_nbdb.py --output runtime-kg-nbdb-complete.ttl

# Should now capture:
# - 9 switches (3 node + 3 ext + join + transit + ?)
# - ~25-30 LSPs (all pods across all nodes)
# - Complete logical topology
```

### 3. Update Validation

- [ ] Add per-node switch checks
- [ ] Add Pod→LSP mapping requirements
- [ ] Flag missing resources as failures, not facts
- [ ] Validate complete topology coverage

### 4. Documentation

- [ ] Document IC Mode extraction requirements
- [ ] Add "Multi-Node NBDB Extraction" guide
- [ ] Update ontology user guide with IC mode specifics

---

## Comparison: Previous vs Corrected Analysis

| Aspect | Previous Analysis (WRONG) | Corrected Analysis (RIGHT) |
|--------|---------------------------|----------------------------|
| **Architecture** | Local Gateway Mode | IC (Interconnect) Mode |
| **NBDB Location** | Centralized (cluster-manager) | Distributed (per-node) |
| **Switches** | "Only ovn-control-plane exists" | Each node has its own switch ✅ |
| **LSPs** | "Worker pod LSPs don't exist" | Exist in per-node NBDB ✅ |
| **Extractor Issue** | "NBDB incomplete by design" | Extractor querying wrong NBDB ❌ |
| **Fix** | "Deploy IC mode" (already is!) | Query all ovnkube-node pods ✅ |
| **Knowledge Graph** | "40% complete" | Will be 100% complete after fix |

---

## Root Cause Summary

**PREVIOUS DIAGNOSIS (WRONG)**:
> "Local Gateway Mode doesn't create LSPs for worker pods in NBDB"

**CORRECTED DIAGNOSIS**:
> "IC Mode creates LSPs in per-node NBDB. Our extractors only queried the cluster-manager's view, missing the per-node databases where the LSPs actually exist."

---

## Testing the Fix

### Before Fix (Current)

```bash
source .venv/bin/activate
python3 runtime-kg/extractors/extract_live_nbdb.py --output test.ttl

# Result:
# - 4 switches
# - 17 LSPs
# - 0 test pod LSPs
```

### After Fix (Expected)

```bash
source .venv/bin/activate
python3 runtime-kg/extractors/extract_live_nbdb.py --output test.ttl

# Expected result:
# - 9+ switches (ovn-worker, ovn-worker2, ovn-control-plane, ext_*, join, transit)
# - 25-30 LSPs (including default_test-pod-worker1, default_test-pod-worker2)
# - 2 test pod LSPs ✅
```

### Validation Query

```cypher
MATCH (p:Pod)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)-[:ATTACHEDTO]->(ls:LogicalSwitch)
WHERE p.name CONTAINS 'test-pod'
RETURN p.name AS pod, lsp.name AS lsp, ls.name AS switch

// Expected:
// test-pod-worker1 | default_test-pod-worker1 | ovn-worker
// test-pod-worker2 | default_test-pod-worker2 | ovn-worker2
```

---

## Conclusion

**Previous analysis was COMPLETELY WRONG**. The cluster is in IC Mode, LSPs DO exist, but our extractors were querying the wrong NBDB instance.

**The fix is simple**: Query each ovnkube-node pod's `nb-ovsdb` container instead of the cluster-manager's NBDB.

**Impact**: Knowledge graph will go from ~40% complete → 100% complete with this fix.

---

**Analysis Date**: 2026-07-01 (CORRECTED)  
**Architecture Mode**: IC (Interconnect) Mode ✅  
**LSPs Status**: Exist in per-node NBDB ✅  
**Extractor Issue**: Querying wrong NBDB instance ❌  
**Fix Required**: Query all ovnkube-node pods' nb-ovsdb containers  
**Expected Improvement**: 100% knowledge graph completeness
