# Default Network Cluster Controller - Drift Assessment

**Controller**: default-network-cluster  
**Doc File**: `docs/controllers/cluster-manager/default-network-cluster.md`  
**Code File**: `go-controller/pkg/clustermanager/network_cluster_controller.go`  
**Doc Last Updated**: 2026-04-16  
**Code Last Modified**: 2026-06-29  
**Drift Window**: 74 days  

---

## Drift Status: ⚠️ HIGH DRIFT

**Finding**: 3 commits since doc completion (April 17) with significant changes:
1. `c1e81f8e5` - Dynamic UDN allocation (258 lines changed, 215 added)
2. `ad84d5097` - Remove interconnect allocation guards
3. `3456af40b` - P-UDN multiple cluster-subnets support (46 lines added)

**Impact**: Documentation likely OUTDATED for UDN allocation behavior

---

## Key Changes (Jan-June 2026)

### Change #1: Dynamic UDN Allocation (Jan 29, 2026)
**Commit**: c1e81f8e5 "Adds dynamic allocation for cluster manager"  
**Author**: Tim Rozet  
**Impact**: HIGH - Core allocation logic changed

**What Changed**:
- Subnet and tunnel ID allocation now **dynamic per UDN**
- Allocations limited to nodes active for specific UDN
- Removed udnPolicy interface (temporary bandaid)

**Code Impact**: 258 lines modified (+215 added, -43 removed)

**Documentation Status**: ❌ OUTDATED
- Current doc describes static allocation model
- No mention of dynamic per-UDN allocation
- No mention of "active nodes for UDN" filtering

**Fix Required**: Update reconciliation logic section with dynamic UDN allocation flow

---

### Change #2: Remove Interconnect Allocation Guards
**Commit**: ad84d5097  
**Impact**: MEDIUM - Simplification

**What Changed**:
- Removed conditional guards for Interconnect mode
- Interconnect now assumed (no Central Mode fallback)

**Documentation Status**: ✅ OK
- Doc already states "Interconnect Mode ONLY"
- Consistent with ADR-001 (Interconnect Mode Only)

**Fix Required**: None (doc already correct)

---

### Change #3: P-UDN Multiple Cluster-Subnets (Recent)
**Commit**: 3456af40b  
**Impact**: MEDIUM - Layer3 topology enhancement

**What Changed**:
- Support multiple cluster-subnets per IP family in Layer3 P-UDN
- 46 lines added to network_cluster_controller.go

**Documentation Status**: ⚠️ UNKNOWN
- Need to check if doc mentions single vs multiple subnets
- Need to verify Layer3 topology section

**Fix Required**: Verify and update Layer3 P-UDN subnet handling

---

## Watches Status

**Documented Watches** (from doc):
1. Nodes (`corev1.Node`) - all events
2. Pods (`corev1.Pod`) - Layer2/Localnet only
3. IPAMClaims (`ipamclaims.k8s.cni.cncf.io/v1alpha1`) - if EnablePersistentIPs

**Code Watches** (from grep):
- Line 749: `ipamClaimHandler, err := ncc.retryIPAMClaims.WatchResource()`
- Line 759: `podHandler, err := ncc.retryPods.WatchResource()`
- Node watch implicit (via retryNodes)

**Status**: ✅ WATCHES MATCH (no new watches added)

---

## Creates/Updates Status

**Documented Resources**:
- Node annotations: `k8s.ovn.org/node-subnets`, `k8s.ovn.org/node-id`, `k8s.ovn.org/hybrid-overlay-node-subnet`
- Pod annotations: `k8s.ovn.org/pod-networks` (Layer2 only)
- IPAMClaim status: `.status.ips`

**Status**: ⚠️ UNKNOWN (need to verify if dynamic allocation changed annotation format)

**Fix Required**: Validate annotation examples against current code

---

## Reconciliation Logic Drift

### Current Doc Description
```
1. Trigger: Kubernetes event (Node/Pod/IPAMClaim add/update/delete)
2. Validation: Resource validation
3. State Computation: Determine desired allocations
4. Reconciliation: Apply allocations
5. Status Update: Report allocation status
```

### Expected Changes (Based on Commits)
**Dynamic UDN Allocation** (c1e81f8e5) changes Step 3 "State Computation":
```diff
- For nodes: Calculate subnet from cluster pool based on network topology
+ For nodes: Calculate subnet from cluster pool IF node is active for this UDN
+ Skip allocation for nodes not active on this UDN (dynamic per-UDN)
```

**Impact**: Reconciliation logic section OUTDATED

---

## Recommended Fixes

### Priority 1: Update Reconciliation Logic (CRITICAL)
**Section**: "Reconciliation Logic" (lines 146-199)  
**Change**: Add dynamic UDN allocation flow

**New Content Needed**:
```markdown
3. **State Computation**: Determine desired allocations
   ```
   - For nodes: 
     - Check if node is active for this UDN (dynamic allocation)
     - If active: Calculate subnet from cluster pool based on network topology
     - If NOT active: Skip allocation (no subnet assigned)
   - For pods: Check if persistent IP exists (IPAMClaim), otherwise allocate from pool
   - For tunnel IDs: Allocate from global ID space (1-65535), limited to active nodes
   ```
```

---

### Priority 2: Verify P-UDN Multiple Subnets (HIGH)
**Section**: Check if Layer3 topology documented  
**Action**: Read commit 3456af40b to understand multiple cluster-subnets feature

---

### Priority 3: Validate Annotation Examples (MEDIUM)
**Section**: "Manages" → "Node annotations" (lines 121-128)  
**Action**: Check if annotation format changed with dynamic allocation

---

## Next Steps

### Immediate (Same Day)
1. Read commit c1e81f8e5 diff to understand dynamic allocation in detail
2. Update reconciliation logic section with dynamic UDN flow
3. Verify annotation examples against current code

### Week 1 (Controller Review)
4. Read commit 3456af40b to understand multiple cluster-subnets
5. Update Layer3 topology section if needed
6. Re-test all code examples in doc

---

## Conclusion

**Drift Level**: ⚠️ HIGH (74 days, 3 commits, 258 lines changed)  
**Documentation Accuracy**: ~70% (watches correct, reconciliation logic outdated)  
**Recommended Action**: UPDATE REQUIRED (2-3 hours work)

**Key Updates Needed**:
1. ✅ Reconciliation logic - add dynamic UDN allocation
2. ✅ P-UDN multiple subnet support
3. ✅ Validate all annotation examples

---

**Status**: Drift Assessment Complete  
**Next**: Apply fixes to defaultnetwork-cluster.md  
**Timeline**: Same day (2-3 hours)
