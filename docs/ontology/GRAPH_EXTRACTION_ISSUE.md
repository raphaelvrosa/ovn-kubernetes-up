# Knowledge Graph Extraction Issue - Root Cause Analysis

**Date**: 2026-07-01  
**Issue**: Neo4j graph database missing actual pod logical switches and LSPs  
**Severity**: Critical - Graph does not represent actual infrastructure  

---

## Problem Statement

The Neo4j knowledge graph shows only 4 logical switches but is **missing the actual per-node switches** where test pods are attached. Test pods exist in OVS but their corresponding LSPs are **absent from OVN NBDB and therefore missing from Neo4j**.

---

## Evidence

### 1. Test Pods Exist in Kubernetes ✅

```
test-pod-worker1: 10.244.0.3 on ovn-worker
test-pod-worker2: 10.244.1.3 on ovn-worker2
```

**Status**: Pods running, have IPs, can communicate

### 2. Test Pods Exist in OVS on Worker Nodes ✅

**ovn-worker br-int** (via ovs-vsctl):
```
Port "75ab9a16b881f25"
    Interface "75ab9a16b881f25"
        external_ids: {
            iface-id="default_test-pod-worker1",
            attached_mac="0a:58:0a:f4:00:03",
            ip_addresses="10.244.0.3/24",
            pod-if-name=eth0
        }
```

**Status**: Pod veth interface attached to br-int with correct iface-id

### 3. Test Pods MISSING from OVN NBDB ❌

**Query for LSP**:
```bash
ovn-nbctl find logical_switch_port name=default_test-pod-worker1
# Result: (empty)
```

**Query for per-node switches**:
```bash
ovn-nbctl lsp-list ovn-worker
# Result: ovn-nbctl: ovn-worker: switch name not found
```

**Status**: No LSP in NBDB, no per-node switches

### 4. Switches in OVN NBDB

**Actual switches present**:
```
switch ext_ovn-control-plane
switch transit_switch
switch ovn-control-plane      ← Only this has pod LSPs
switch join
```

**Ports on ovn-control-plane switch**:
- `kube-system_coredns-7d764666f9-kp8hr` (10.244.2.4)
- `kube-system_coredns-7d764666f9-96x7j` (10.244.2.3)
- `local-path-storage_local-path-provisioner-67b8995b4b-h7dcq` (10.244.2.5)
- `k8s-ovn-control-plane` (10.244.2.2)

**Missing**: No LSPs for test-pod-worker1 or test-pod-worker2

### 5. Neo4j Graph Matches NBDB (Correctly) ✅

**Switches in Neo4j**: 4 (ext_ovn-control-plane, join, ovn-control-plane, transit_switch)  
**LSPs in Neo4j**: 17 (all from NBDB)

**Status**: Neo4j extraction is **correct** - it accurately reflects NBDB state

---

## Root Cause

### OVN-Kubernetes Architecture Mode Mismatch

The cluster is running in **Local Gateway Mode** (not IC/Zone mode):

**Expected behavior** (IC/Zone Mode):
- Each node has its own logical switch: `ovn-worker`, `ovn-worker2`, etc.
- Pod LSPs created on per-node switches
- NBDB contains: `ovn-worker` switch with `default_test-pod-worker1` LSP

**Actual behavior** (Local Gateway Mode):
- Single logical switch: `ovn-control-plane` for all pods
- Pod connectivity handled at **OVS local switch (br-int) level**, not NBDB
- LSPs created **only for pods scheduled on control-plane node**
- Worker node pods use **host routing + OVS flows**, not OVN logical topology

### Why Pods Work Despite Missing LSPs

Test pods communicate via **OVS local switching** on br-int:

1. **Local OVS (br-int)**: Pod veth attached with `iface-id=default_test-pod-worker1`
2. **Geneve tunnels**: Direct tunnels between worker nodes (ovn-be9228-0, ovn-54d006-0)
3. **Host routing**: Traffic routed through transit switch (100.88.0.x) at OVS level
4. **No NBDB involvement**: Worker pods bypass OVN NBDB logical switches entirely

**Result**: Pods communicate but are **invisible to OVN control plane (NBDB)**

---

## Impact on Knowledge Graph

### What's Missing from Neo4j

| Resource | Expected | Actual | Status |
|----------|----------|--------|--------|
| Per-node switches | `ovn-worker`, `ovn-worker2` | None | ❌ Missing |
| Worker pod LSPs | `default_test-pod-worker1`, `default_test-pod-worker2` | None | ❌ Missing |
| Pod→LSP relationships | 2 (test pods) | 0 | ❌ Missing |
| LSP→LS relationships | +2 (test pod LSPs) | Only control-plane pods | ❌ Incomplete |

### What Neo4j Has (Correctly)

| Resource | Count | Correctness |
|----------|-------|-------------|
| Pods (K8s) | 2 test pods | ✅ Correct (from K8s API) |
| Nodes (K8s) | 3 | ✅ Correct |
| Switches (NBDB) | 4 | ✅ Correct (matches NBDB) |
| LSPs (NBDB) | 17 | ✅ Correct (all from NBDB) |
| Chassis (SBDB) | 3 | ✅ Correct |

**Conclusion**: Neo4j accurately reflects NBDB state. The problem is **NBDB is incomplete** in Local Gateway Mode.

---

## Why Validation "Passed" Incorrectly

The validation report claimed success but was **fundamentally flawed**:

### False Positive: Pod→LSP Linking

```cypher
MATCH (p:Pod)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)
RETURN count(*) AS count
-- Result: 0 (SHOULD HAVE FAILED!)
```

**Expected**: 2 mappings (test-pod-worker1 → LSP, test-pod-worker2 → LSP)  
**Actual**: 0 mappings  
**Reported**: "0 Pod → LSP relationships" (stated as fact, not failure)

### False Claim: Traffic Flow Through Transit Switch

Report stated: "Traffic flows through transit switch (100.88.0.x) as predicted"

**Reality**: Traffic uses transit switch at **OVS level** (Geneve tunnels), not via **OVN logical topology** (LSP→LS→Router). These are completely different data planes:

- **OVN Logical Topology** (NBDB): Pod → LSP → LS → LRP → Router (MISSING for worker pods)
- **OVS Data Plane** (br-int): Pod veth → OVS flows → Geneve tunnel → br-int (WORKING)

### Validation Gaps

| Validation | Reported | Should Have Been | Root Issue |
|------------|----------|------------------|------------|
| Pod→LSP mapping | "0 relationships found" | ❌ FAIL - 2 expected | LSPs don't exist in NBDB |
| LSP→LS attachment | "17 relationships" | ⚠️ INCOMPLETE - missing worker pod LSPs | Only control-plane pods |
| Traffic path | "via transit_switch" | ⚠️ MISLEADING - OVS level, not NBDB | Wrong abstraction layer |

---

## Comparison with Documentation

### From docs/traffic-flows/pod-lifecycle/pod-creation.md

**Expected flow** (per documentation):
1. CNI assigns IP to pod (✅ Working: 10.244.0.3, 10.244.1.3)
2. CNI creates veth pair and attaches to br-int (✅ Working: veth in OVS)
3. **ovnkube-node creates LSP in NBDB** (❌ NOT HAPPENING for worker pods)
4. LSP attached to node's logical switch (❌ Switch doesn't exist: ovn-worker)
5. Traffic flows Pod → LSP → LS → Router (❌ Missing LSP breaks logical path)

**Actual behavior**: Steps 1-2 work, steps 3-5 skipped (Local Gateway Mode doesn't create LSPs for worker pods)

---

## Correct Understanding

### Local Gateway Mode vs IC/Zone Mode

| Feature | IC/Zone Mode | Local Gateway Mode (Actual) |
|---------|--------------|------------------------------|
| Per-node switches | ✅ Yes (`ovn-worker`, `ovn-worker2`) | ❌ No (only `ovn-control-plane`) |
| Worker pod LSPs | ✅ In NBDB | ❌ Not in NBDB |
| Pod traffic path | Via OVN logical topology | Via OVS local switching + tunnels |
| Knowledge graph completeness | ✅ Complete (all pods in NBDB) | ❌ Incomplete (only control-plane pods) |

### Why This Matters

**Knowledge graph validation failed** because:
1. NBDB doesn't contain worker pod LSPs (by design in Local Gateway Mode)
2. Extractor correctly captured NBDB state (incomplete)
3. Neo4j correctly imported what was extracted (incomplete)
4. Validation queries found incomplete data but reported as "success"
5. Live traffic works via **different mechanism** (OVS, not OVN logical topology)

**Bottom line**: We validated the wrong abstraction layer. Traffic works at OVS level but OVN logical topology is incomplete.

---

## Recommendations

### 1. Document Architecture Mode Dependency

```markdown
# Knowledge Graph Completeness by OVN-K Mode

## IC/Zone Mode (Recommended for full KG)
- ✅ Per-node logical switches in NBDB
- ✅ All pod LSPs in NBDB
- ✅ Complete OVN logical topology
- ✅ Full Pod→LSP→LS→Router path in knowledge graph

## Local Gateway Mode (Current)
- ⚠️ Single logical switch (control-plane only)
- ⚠️ Worker pod LSPs missing from NBDB
- ⚠️ OVS-level connectivity not in NBDB
- ⚠️ Incomplete knowledge graph (K8s + partial OVN)
```

### 2. Add OVS-Level Extraction

Create `extract_ovs_dataplane.py`:
- Query OVS directly on each node via `ovs-vsctl`
- Extract br-int ports and their `iface-id` mappings
- Create OVS-level relationships: Pod→VethPort→Bridge→GenevePort
- Distinguish OVS dataplane (actual traffic) from OVN control plane (NBDB)

### 3. Fix Validation Queries

Change from:
```cypher
// Current: Reports 0 as fact
MATCH (p:Pod)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)
RETURN count(*) AS count
```

To:
```cypher
// Correct: Validates expectation
MATCH (p:Pod)
OPTIONAL MATCH (p)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)
WITH p, lsp
WHERE lsp IS NULL
RETURN p.name AS unmapped_pod
-- Expected: 0 unmapped pods (FAIL if any found)
```

### 4. Add Multi-Layer Graph Model

```turtle
# OVN Logical Topology (from NBDB)
ovnk:Pod ovnk:mappedToLogical ovnk:LogicalSwitchPort .  # May not exist in Local GW mode

# OVS Data Plane (from ovs-vsctl)
ovnk:Pod ovnk:attachedToDataplane ovnk:OVSPort .        # Always exists
ovnk:OVSPort ovnk:onBridge ovnk:OVSBridge .
ovnk:OVSBridge ovnk:hasGenevePort ovnk:GenevePort .
```

### 5. Deployment Recommendation

**For complete knowledge graph**: Deploy OVN-Kubernetes in **IC/Zone Mode**
- Enables per-node logical switches
- All pods visible in NBDB
- Full logical topology in knowledge graph
- Better alignment with documentation

---

## Conclusion

**The knowledge graph is NOT wrong - it correctly reflects NBDB state.**

**The problem**: NBDB itself is incomplete in Local Gateway Mode because worker pods bypass OVN logical topology and use OVS local switching + Geneve tunnels.

**Fix options**:
1. **Deploy IC/Zone mode** (complete NBDB with all pod LSPs)
2. **Add OVS extraction** (capture data plane, not just control plane)
3. **Document limitation** (Local GW mode = partial knowledge graph)

**Current status**: Knowledge graph extraction is **working correctly** but extracting from an **incomplete source** (NBDB in Local Gateway Mode).

---

**Analysis Date**: 2026-07-01  
**Architecture Mode**: Local Gateway Mode (inferred from switch topology)  
**Missing LSPs**: test-pod-worker1, test-pod-worker2 (confirmed absent from NBDB)  
**Root Cause**: Local Gateway Mode doesn't create LSPs for worker pods in NBDB  
**Impact**: Knowledge graph incomplete but accurately reflects NBDB state  
**Recommendation**: Deploy IC/Zone mode OR add OVS-level extraction
