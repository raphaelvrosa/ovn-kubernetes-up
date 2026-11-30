# Phase 4R - Traffic Flow Validation - Execution Plan

**Phase**: 4R (Traffic Flow Documentation Review)
**Duration**: 3 weeks (Weeks 11-13 from revision roadmap)
**Status**: Starting
**Date**: June 30, 2026

---

## Executive Summary

Phase 4R validates all 23 traffic flow documents against OVN 26.03 and current OVN-Kubernetes codebase. Critical for Phase 6R ontology work (runtime knowledge graph depends on accurate flow documentation).

**Scope**: 23 traffic flow documents across 4 categories
**Last Updated**: April-May 2026 (67-97 days ago)
**Current OVN Version**: 26.03 (from Dockerfile.base)
**Assessment Window**: April 28 → June 30, 2026

---

## Objectives

1. **Technical Accuracy**: Validate all packet flows, OVN table matches, priority schemes
2. **Code Alignment**: Verify all flows match current controller reconciliation logic
3. **Performance Metrics**: Re-measure latencies, throughput on OVN 26.03
4. **Command Validation**: Test all ovn-nbctl/ovn-sbctl examples
5. **Cross-Reference**: Link flows to assessed controllers (21 from Phase 2R)

---

## Traffic Flow Inventory

### Category 1: Pod Lifecycle (4 docs)
1. **pod-creation.md** - Pod network setup, MAC derivation, IPAM
2. **pod-deletion.md** - Cleanup flows, port removal
3. **ipam-flow.md** - IP allocation, address set updates
4. **network-attachment.md** - CNI ADD/DEL operations

**Last Modified**: April 28, 2026
**Controllers**: default-network-zone, default-network-node

---

### Category 2: Service Load Balancing (5 docs)
1. **service-creation.md** - LB creation, VIP assignment
2. **clusterip-flow.md** - Cluster VIP DNAT
3. **nodeport-flow.md** - NodePort DNAT, hairpin
4. **loadbalancer-flow.md** - External LB integration
5. **endpoint-sync.md** - EndpointSlice → LB backend sync

**Last Modified**: April 28, 2026
**Controllers**: services, endpointslicemirror

---

### Category 3: Egress Traffic (5 docs)
1. **../../architecture/c4/code/egressip-allocation.md** - EgressIP assignment algorithm
2. **../../traffic-flows/egress-traffic/egressip-traffic.md** - Pod → EgressIP SNAT flow
3. **../../traffic-flows/egress-traffic/egressservice.md** - EgressService SNAT flows
4. **../../traffic-flows/egress-traffic/egressfirewall.md** - ACL priority, rule evaluation
5. **../../traffic-flows/egress-traffic/egressqos.md** - DSCP marking flows

**Last Modified**: April 28, 2026
**Controllers**: egressip-zone, egressip-node, egressservice-zone, egressfirewall-zone

---

### Category 4: Advanced Flows (8 docs)
1. **adminnetworkpolicy.md** - ANP ACL priorities (0-99, 1000-1999)
2. **network-connect.md** - Cross-network routing
3. **bgp-routes.md** - BGP/EVPN route advertisement
4. **udn-traffic.md** - UDN overview
5. **udn-layer2-traffic.md** - L2 UDN flat network
6. **udn-layer3-traffic.md** - L3 UDN routed topology
7. **udn-localnet-traffic.md** - Localnet underlay connectivity
8. **index.md** - Category index

**Last Modified**: May 5, 2026 (advanced-flows most recent)
**Controllers**: adminnetworkpolicy, networkconnect, routeadvertisements, udn-layer2, udn-layer3, udn-localnet

**Note**: 1 overview doc (ovn_kubernetes_traffic_flows.md) + 4 index docs = 5 non-flow docs

**Total Flow Docs**: 22 (not 23 - subtract overview/indexes)

---

## Assessment Methodology

### Per-Flow Validation Checklist

#### Step 1: Identify Source Controllers
```bash
# Map flow doc to controller(s)
grep -l "controller" docs/traffic-flows/<category>/<flow>.md
```

#### Step 2: Check Code Drift Since Doc Date
```bash
# Get last modified date from doc
# Check git history for relevant controllers
git log --since="<doc-date>" --oneline -- go-controller/pkg/ovn/controller/<controller>/
```

#### Step 3: Validate OVN Operations
```bash
# Extract all ovn-nbctl/ovn-sbctl commands from doc
# Test commands against running cluster
# Verify output matches documented examples
```

#### Step 4: Verify Packet Transformations
- Check MAC rewrite rules
- Verify IP transformations (SNAT/DNAT)
- Validate port rewrites
- Confirm priority schemes (ACLs, LBs, routes)

#### Step 5: Cross-Reference Controllers
- Link flow to assessed controllers from Phase 2R
- Verify controller reconciliation logic matches flow
- Check for undocumented flows in controller assessments

#### Step 6: Performance Validation
- Re-measure latencies (pod creation, service response)
- Test throughput claims
- Validate timing metrics

#### Step 7: Classify Drift Level
- **ZERO**: No code changes, flow accurate
- **LOW**: Minor enhancements, flow fundamentally accurate
- **MEDIUM**: New features, flow needs updates
- **HIGH**: Major refactoring, flow needs rewrite

#### Step 8: Document Findings
Create `WEEK<N>_<FLOW>_DRIFT.md`

---

## Quality Standards (Phase 2R Methodology)

### Strict Validation Checklist

**OVN Commands**:
- ✅ Every ovn-nbctl command tested
- ✅ Every ovn-sbctl command tested
- ✅ Output matches documented examples

**Packet Flows**:
- ✅ MAC transformations verified
- ✅ IP transformations verified
- ✅ Port transformations verified
- ✅ Priority schemes validated

**Cross-References**:
- ✅ All controller links valid
- ✅ All CRD references accurate
- ✅ All code examples current

**Performance**:
- ✅ Latencies re-measured
- ✅ Throughput validated
- ✅ Timing metrics updated

---

## Phase 4R Schedule

### Week 11 (June 30 - July 6): Pod Lifecycle + Service Flows

**Day 1-2 (June 30-July 1)**: Pod Lifecycle (4 docs)
- Assess pod-creation.md (MAC derivation, IPAM, timing)
- Assess pod-deletion.md (cleanup flows)
- Assess ipam-flow.md (IP allocation)
- Assess network-attachment.md (CNI operations)
- Cross-reference: default-network-zone, default-network-node

**Day 3-5 (July 2-4)**: Service Load Balancing (5 docs)
- Assess service-creation.md (LB creation)
- Assess clusterip-flow.md (VIP DNAT)
- Assess nodeport-flow.md (NodePort DNAT)
- Assess loadbalancer-flow.md (external LB)
- Assess endpoint-sync.md (backend sync)
- Cross-reference: services, endpointslicemirror

**Expected Output**:
- 9 flow drift reports
- Week 11 summary
- Cross-controller validation matrix

---

### Week 12 (July 7-13): Egress Flows

**Day 1-2 (July 7-8)**: EgressIP Flows (2 docs)
- Assess ../../architecture/c4/code/egressip-allocation.md (assignment algorithm)
- Assess ../../traffic-flows/egress-traffic/egressip-traffic.md (SNAT flows)
- Cross-reference: egressip-zone, egressip-node (Phase 2R Week 2)

**Day 3 (July 9)**: EgressService + EgressFirewall (2 docs)
- Assess ../../traffic-flows/egress-traffic/egressservice.md (SNAT flows)
- Assess ../../traffic-flows/egress-traffic/egressfirewall.md (ACL priorities)
- Cross-reference: egressservice-zone, egressfirewall-zone (Phase 2R Week 2)

**Day 4 (July 10)**: EgressQoS (1 doc)
- Assess ../../traffic-flows/egress-traffic/egressqos.md (DSCP marking)
- Cross-reference: egressqos-zone (GAP from Phase 2R Week 2)

**Day 5 (July 11)**: Week 12 Summary
- Create week 12 summary
- Identify egress flow patterns
- Cross-reference with Week 2 controller assessments

**Expected Output**:
- 5 egress flow drift reports
- Week 12 summary
- EgressQoS gap analysis (flow doc exists, controller doc missing)

---

### Week 13 (July 14-20): Advanced Flows + Phase 4R Completion

**Day 1 (July 14)**: AdminNetworkPolicy + Network Connect (2 docs)
- Assess adminnetworkpolicy.md (ACL priorities 0-99, 1000-1999)
- Assess network-connect.md (cross-network routing)
- Cross-reference: adminnetworkpolicy, networkconnect

**Day 2 (July 15)**: BGP/EVPN (1 doc)
- Assess bgp-routes.md (route advertisement, FRR/MetalLB)
- Cross-reference: routeadvertisements (Phase 2R Week 1)

**Day 3 (July 16)**: UDN Flows (4 docs)
- Assess udn-traffic.md (overview)
- Assess udn-layer2-traffic.md (flat network)
- Assess udn-layer3-traffic.md (routed topology)
- Assess udn-localnet-traffic.md (underlay)
- Cross-reference: udn-layer2, udn-layer3, udn-localnet (Phase 2R Week 3)

**Day 4 (July 17)**: Cross-Reference Validation
- Traffic flows → controller links (validate 22 flows)
- Controller docs → traffic flow references (21 assessed controllers)
- Identify missing flows (controllers without flow docs)
- Identify orphaned flows (flow docs without controllers)

**Day 5 (July 18)**: Week 13 Summary + Phase 4R Completion
- Create week 13 summary
- Create PHASE4R_COMPLETION_SUMMARY.md
- Generate flow-to-controller dependency map
- Identify gaps for Phase 7R

**Expected Output**:
- 7 advanced flow drift reports
- Cross-reference validation matrix
- Week 13 summary
- Phase 4R completion report

---

## Expected Drift Patterns

### Pattern 1: IC-Only Cleanup (Expected 50-60%)
Based on Phase 2R Week 2-3 findings:
- Central mode removal affects flows
- IC-only assumptions in flows
- Minimal functional impact

### Pattern 2: UDN Integration (Expected 20-30%)
Based on Phase 2R Week 3 findings:
- UDN flows updated April 28-29 (services refactoring)
- Layer2/Layer3/Localnet flows may reference shared services
- SGW SNAT enhancement (May 28, commit 122ab5c23)

### Pattern 3: Performance Improvements (Expected 10-20%)
- Node filtering (services, May 11)
- Rate limiter upgrades
- Timing metrics may be stale

### Pattern 4: Bug Fixes (Expected 10%)
- EgressIP node-ips address set (May 18)
- ANP bug fix (June, commit 7965632a1)

---

## Cross-Controller Integration

### Phase 2R Assessed Controllers Available for Cross-Reference

**Cluster Manager (9)**:
- defaultnetwork, zone, egressip, udn, egressservice, endpointslicemirror, dnsnameresolvers, networkconnect, routeadvertisements

**Zone (12)**:
- defaultnetwork-zone, adminnetworkpolicy, egressfirewall, egressip-zone, egressservice-zone, udn-layer2, udn-layer3, udn-localnet, udnenabledsvc, networkpolicy, services, unidling

**Node (0 assessed, 7 documented)**:
- default-node-network, egressip-node, egressservice-node, userdefinednode-network, evpn-node, evpn-pod, apbroute-node

**Cross-Reference Strategy**:
- Map each flow to 1-3 controllers
- Validate flow accuracy against controller reconciliation logic
- Identify flows requiring node controller knowledge (defer or use doc only)

---

## Success Criteria

### Week 11 Goals
- ✅ All 9 pod/service flows assessed
- ✅ Drift level classified for each
- ✅ OVN commands tested
- ✅ Cross-reference with 4 controllers

### Week 12 Goals
- ✅ All 5 egress flows assessed
- ✅ EgressQoS gap documented (flow exists, controller doc missing)
- ✅ Cross-reference with 4 controllers

### Week 13 Goals
- ✅ All 8 advanced flows assessed
- ✅ Cross-reference validation complete
- ✅ Flow-to-controller map created
- ✅ Phase 4R completion report delivered

### Quality Metrics
- ✅ 100% OVN command validation
- ✅ 100% packet flow verification
- ✅ Cross-reference accuracy 100%
- ✅ Performance metrics updated

### Documentation Deliverables
- ✅ 22 flow drift reports
- ✅ 3 weekly summaries
- ✅ 1 cross-reference validation matrix
- ✅ 1 flow-to-controller dependency map
- ✅ 1 Phase 4R completion report

---

## Integration with Overall Revision Plan

### Prior Phases
- ✅ Phase 2R: 21 controllers assessed (excellent quality baseline)
- ✅ Gaps: 2 controllers (EgressQoS, Multicast)

### Phase 4R Contribution
- Validate 22 traffic flows against OVN 26.03
- Cross-reference with 21 assessed controllers
- Identify flow gaps (controllers without flows)
- Total assessed: 22 flows + 21 controllers = 43 docs

### Future Phases Enabled
- **Phase 6R**: Ontology review (needs accurate flows for runtime KG)
- **Phase 7R**: Quality improvements (broken link fixes, deferred updates)
- **Knowledge Graph**: Runtime extraction (needs validated flows)

---

## Risk Register

### Risk #1: OVN 26.03 Changes May Invalidate Flows
**Probability**: MEDIUM (2.5 months since docs written)
**Impact**: MEDIUM (flows may need updates)
**Mitigation**: Test all commands against running cluster, update as needed

### Risk #2: Performance Metrics Stale
**Probability**: HIGH (hardware/version dependent)
**Impact**: LOW (metrics are informational)
**Mitigation**: Re-measure on current environment, note variance

### Risk #3: Node Flows Require Node Controller Knowledge
**Probability**: MEDIUM (7 node controllers not assessed)
**Impact**: LOW (can use controller docs without drift assessment)
**Mitigation**: Reference node controller docs directly, note assessment pending

### Risk #4: Cross-Reference Finds Missing Flows
**Probability**: LOW (Phase 4 was comprehensive)
**Impact**: MEDIUM (gaps need documentation)
**Mitigation**: Document gaps, defer to Phase 7R or future work

---

## Tools & Commands Reference

### Flow Validation
```bash
# Test NBDB commands
sudo ovn-nbctl show
sudo ovn-nbctl list Load_Balancer
sudo ovn-nbctl list ACL

# Test SBDB commands
sudo ovn-sbctl show
sudo ovn-sbctl lflow-list
sudo ovn-sbctl dump-flows

# Performance testing
kubectl create -f test-pod.yaml
time kubectl get pod test-pod -w  # Measure creation latency
kubectl delete pod test-pod
```

### Cross-Reference Validation
```bash
# Find controller references in flows
grep -r "controller" docs/traffic-flows/*.md

# Find flow references in controllers
grep -r "traffic-flows" docs/controllers/**/*.md

# Find ovn-nbctl commands in flows
grep -r "ovn-nbctl" docs/traffic-flows/*.md
```

---

## Adherence to User Guidance

**"Keep high quality"**:
- ✅ Maintain strict validation methodology from Phase 2R
- ✅ Test all OVN commands against live cluster
- ✅ Verify all packet transformations
- ✅ Cross-reference with assessed controllers

**"Continue without asking"**:
- ✅ Execute Phase 4R plan autonomously
- ✅ Create all deliverables
- ✅ Complete cross-reference validation

**Consistency with Phase 2R**:
- ✅ Same drift assessment format
- ✅ Same terminology (ZERO/LOW/MEDIUM/HIGH)
- ✅ Same 5-point quality rating
- ✅ Same cross-reference methodology

---

## Token Budget Management

**Remaining Budget**: 142K tokens
**Estimated Need**: 
- Week 11: 30-40K (9 flows, detailed validation)
- Week 12: 25-30K (5 flows, egress focus)
- Week 13: 35-45K (8 flows, cross-reference, completion)
- **Total**: 90-115K tokens

**Strategy**: 
- Efficient reporting (2,000-2,500 words per flow vs 3,000+ for controllers)
- Focus on drift, not full re-documentation
- Batch similar flows (pod lifecycle, services, UDN)

---

**Status**: Phase 4R Execution Plan Complete  
**Next**: Begin Week 11 Day 1 - Pod Lifecycle Flow Assessments  
**Approach**: Strict validation, OVN command testing, cross-controller integration

---

**Document Version**: 1.0  
**Date**: June 30, 2026  
**Owner**: Phase 4R Traffic Flow Validation Team
