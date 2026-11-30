# OVN-Kubernetes Troubleshooting Guide

Practical guide to diagnosing OVN-Kubernetes networking issues using the runtime knowledge graph.

## Table of Contents

1. [Pod Connectivity Issues](#pod-connectivity-issues)
2. [Service Discovery Issues](#service-discovery-issues)
3. [NetworkPolicy Not Working](#networkpolicy-not-working)
4. [EgressIP Issues](#egressip-issues)
5. [OVN Resource Leaks](#ovn-resource-leaks)
6. [NBDB-SBDB Sync Issues](#nbdb-sbdb-sync-issues)
7. [Performance Issues](#performance-issues)

---

## Pod Connectivity Issues

### Symptom

Pod cannot reach another pod.

### Diagnosis Steps

#### 1. Verify Both Pods Exist

```cypher
MATCH (p1:Pod {namespace: 'default', name: 'nginx-abc123'})
RETURN p1.podIP, p1.phase, p1.nodeName

MATCH (p2:Pod {namespace: 'default', name: 'postgres-xyz456'})
RETURN p2.podIP, p2.phase, p2.nodeName
```

**Expected:** Both pods should be in `Running` phase with assigned IPs.

#### 2. Trace Network Path

```bash
python3 run_debug_query.py connectivity \
  --pod1 default/nginx-abc123 \
  --pod2 default/postgres-xyz456
```

**Look for:**
- Missing LSP mapping: `src_lsp` or `dst_lsp` is NULL
- Missing switch: `src_switch` or `dst_switch` is NULL
- Missing router: `router` is NULL

#### 3. Check LogicalSwitchPort Mapping

```cypher
MATCH (p:Pod {namespace: 'default', name: 'nginx-abc123'})
OPTIONAL MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN p.name, lsp.name, lsp.addresses
```

**Expected:** Every running pod should have an LSP with matching IP address.

**Problem:** If LSP is NULL, pod is not mapped to OVN infrastructure.

#### 4. Check PortBinding

```cypher
MATCH (p:Pod {namespace: 'default', name: 'nginx-abc123'})
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
OPTIONAL MATCH (lsp)<-[:BINDS]-(pb:PortBinding)
OPTIONAL MATCH (pb)-[:BOUND_TO]->(ch:Chassis)
RETURN lsp.name, pb.chassis, ch.hostname
```

**Expected:** LSP should have PortBinding on chassis matching pod's node.

**Problem:** If PortBinding is missing, physical binding hasn't happened.

#### 5. Check for NetworkPolicy Blocking

```bash
python3 run_debug_query.py missing-acls \
  --namespace default \
  --pod nginx-abc123
```

**Look for:** ACLs with `action: "drop"` or `action: "reject"` that might block traffic.

### Common Root Causes

| Symptom | Root Cause | Solution |
|---------|-----------|----------|
| LSP is NULL | Pod not processed by ovnkube controller | Check ovnkube-master logs |
| PortBinding missing | ovn-controller on node not running | Check ovn-controller on pod's node |
| Chassis mismatch | PortBinding bound to wrong chassis | Check node name matches chassis hostname |
| ACL blocking | NetworkPolicy deny rule | Review NetworkPolicy rules |
| Router missing | Join switch not configured | Check ovnkube cluster initialization |

---

## Service Discovery Issues

### Symptom

Service cannot reach backend pods, or service IP not reachable.

### Diagnosis Steps

#### 1. Check Service Exists

```cypher
MATCH (s:Service {namespace: 'default', name: 'my-service'})
RETURN s.clusterIP, s.type, s.selector
```

**Expected:** Service should have a clusterIP and selector.

#### 2. Check Endpoint Mapping

```bash
python3 run_debug_query.py service-endpoints \
  --namespace default \
  --service my-service
```

**Look for:**
- `backend_pods` is empty: No pods match selector
- Backend pods in wrong phase: Pods exist but not Running

#### 3. Check LoadBalancer

```cypher
MATCH (s:Service {namespace: 'default', name: 'my-service'})
OPTIONAL MATCH (s)-[:BACKED_BY]->(lb:LoadBalancer)
RETURN s.name, lb.vips, lb.protocol
```

**Expected:** Service should have LoadBalancer with VIPs.

**Problem:** If LoadBalancer is NULL, OVN LB not created.

#### 4. Verify Pod Selector

```cypher
MATCH (s:Service {namespace: 'default', name: 'my-service'})
MATCH (p:Pod {namespace: 'default'})
WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])
RETURN p.name, p.podIP, p.phase
```

**Expected:** Should return running pods with matching labels.

### Common Root Causes

| Symptom | Root Cause | Solution |
|---------|-----------|----------|
| No backend pods | Selector doesn't match any pods | Fix service selector or pod labels |
| LoadBalancer NULL | OVN LB not created | Check ovnkube-master logs |
| Backend pods not Running | Pods crashed or pending | Fix pod issues |
| VIPs incorrect | Service clusterIP mismatch | Check service configuration |

---

## NetworkPolicy Not Working

### Symptom

NetworkPolicy defined but traffic not blocked/allowed as expected.

### Diagnosis Steps

#### 1. Check NetworkPolicy Exists

```cypher
MATCH (np:NetworkPolicy {namespace: 'default', name: 'deny-all'})
RETURN np.podSelector, np.policyTypes, np.ingress, np.egress
```

#### 2. Check Affected Pods

```bash
python3 run_debug_query.py network-policy \
  --namespace default \
  --policy deny-all
```

**Look for:**
- `affected_pods` is empty: podSelector doesn't match any pods
- Pods missing expected labels

#### 3. Check ACLs on LogicalSwitch

```cypher
MATCH (np:NetworkPolicy {namespace: 'default', name: 'deny-all'})
MATCH (p:Pod {namespace: 'default'})
WHERE ALL(key IN keys(np.podSelector) WHERE p.labels[key] = np.podSelector[key])
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)
OPTIONAL MATCH (ls)<-[:APPLIED_TO]-(acl:ACL)
RETURN p.name, ls.name, collect(acl.match) as acl_rules
```

**Expected:** ACLs should exist with match rules corresponding to NetworkPolicy.

#### 4. Check PortGroup Membership

```cypher
MATCH (np:NetworkPolicy {namespace: 'default', name: 'deny-all'})
// Find associated PortGroup (via external_ids)
OPTIONAL MATCH (pg:PortGroup)
WHERE pg.external_ids CONTAINS 'deny-all'
MATCH (pg)-[:CONTAINS]->(lsp:LogicalSwitchPort)
OPTIONAL MATCH (lsp)<-[:MAPPED_TO]-(p:Pod)
RETURN pg.name, collect(p.name) as member_pods
```

**Expected:** PortGroup should contain LSPs for pods matching podSelector.

### Common Root Causes

| Symptom | Root Cause | Solution |
|---------|-----------|----------|
| No ACLs | NetworkPolicy not processed | Check ovnkube-master logs |
| Wrong ACL match | Policy spec error | Review NetworkPolicy YAML |
| Empty PortGroup | No pods match selector | Fix podSelector |
| ACL wrong priority | Multiple policies conflict | Review ACL priorities |

---

## EgressIP Issues

### Symptom

Egress traffic from namespace not using expected IP address.

### Diagnosis Steps

#### 1. Check EgressIP Configuration

```bash
python3 run_debug_query.py egress-ip --namespace production
```

**Look for:**
- `egress_ips` is empty: No IPs assigned
- `egress_nodes` is empty: No nodes selected

#### 2. Check NAT Rules

```bash
python3 run_debug_query.py nat-rules \
  --namespace production \
  --pod my-app-abc123
```

**Expected:** Should see SNAT rule with `external_ip` matching EgressIP.

#### 3. Verify Node Assignment

```cypher
MATCH (eip:EgressIP {name: 'prod-egress'})
MATCH (n:Node)
WHERE n.name IN eip.egressIPs
RETURN n.name, n.labels, n.ready
```

**Expected:** Egress nodes should be Ready.

### Common Root Causes

| Symptom | Root Cause | Solution |
|---------|-----------|----------|
| No NAT rules | EgressIP not processed | Check ovnkube-node logs on egress nodes |
| Wrong egress node | nodeSelector doesn't match | Fix EgressIP nodeSelector |
| IP not assigned | IP conflict or invalid | Check IP availability |

---

## OVN Resource Leaks

### Symptom

Growing number of OVN resources (LSPs, PortBindings, etc.) that don't correspond to Kubernetes resources.

### Diagnosis Steps

#### 1. Find Orphaned LSPs

```bash
python3 run_debug_query.py orphaned-lsps
```

**Expected:** Should be empty or minimal.

**Problem:** Large number indicates cleanup issues.

#### 2. Check for Stale PortBindings

```cypher
MATCH (pb:PortBinding)
WHERE NOT (pb)-[:BINDS]->(:LogicalSwitchPort)
RETURN pb.logical_port, pb.chassis
```

#### 3. Check for Unused LoadBalancers

```cypher
MATCH (lb:LoadBalancer)
WHERE NOT (lb)<-[:BACKED_BY]-(:Service)
RETURN lb.name, lb.vips
```

### Common Root Causes

| Resource | Root Cause | Solution |
|----------|-----------|----------|
| Orphaned LSPs | Pod deletion not propagated | Manually delete LSPs or restart ovnkube |
| Stale PortBindings | Node went offline uncleanly | Clean up via ovn-sbctl |
| Unused LoadBalancers | Service deleted but LB remains | Delete via ovn-nbctl |

### Cleanup Procedure

```bash
# Get orphaned LSP UUIDs from knowledge graph
python3 run_debug_query.py orphaned-lsps --format json > orphaned.json

# Delete each LSP (on cluster with ovn-nbctl access)
for uuid in $(jq -r '.[].lsp_uuid' orphaned.json); do
  ovn-nbctl lsp-del $uuid
done
```

---

## NBDB-SBDB Sync Issues

### Symptom

Inconsistencies between Northbound DB (configuration) and Southbound DB (runtime state).

### Diagnosis Steps

#### 1. Run Consistency Check

```bash
python3 run_debug_query.py consistency
```

**Look for:**
- `lsps_missing_port_binding`: LSPs with no physical binding
- `port_bindings_missing_lsp`: PortBindings referencing non-existent LSPs
- `port_bindings_missing_chassis`: PortBindings with invalid chassis

#### 2. Check Specific LSP

```cypher
MATCH (lsp:LogicalSwitchPort {name: 'default_nginx-abc123'})
OPTIONAL MATCH (lsp)<-[:BINDS]-(pb:PortBinding)
OPTIONAL MATCH (pb)-[:BOUND_TO]->(ch:Chassis)
RETURN lsp.uuid, lsp.name, pb.chassis, ch.hostname
```

**Expected:** LSP should have PortBinding, PortBinding should reference valid Chassis.

### Common Root Causes

| Symptom | Root Cause | Solution |
|---------|-----------|----------|
| Missing PortBindings | ovn-controller not running on node | Restart ovn-controller |
| Stale PortBindings | Node removed but PB remains | Delete stale PortBindings |
| Chassis mismatch | Node renamed | Update chassis hostname |

---

## Performance Issues

### Symptom

Queries run slowly or time out.

### Diagnosis

#### 1. Check Index Usage

```cypher
EXPLAIN MATCH (p:Pod {namespace: 'default'}) RETURN p
```

**Look for:** "NodeByLabelScan" indicates index is used.

**Problem:** "AllNodesScan" indicates no index, full scan.

#### 2. Check Graph Size

```cypher
MATCH (n) RETURN count(n) as total_nodes
MATCH ()-[r]->() RETURN count(r) as total_relationships
```

#### 3. Profile Slow Query

```cypher
PROFILE 
MATCH (p1:Pod)-[:MAPPED_TO]->(lsp1:LogicalSwitchPort)
MATCH (lsp1)-[:ATTACHED_TO]->(ls:LogicalSwitch)
RETURN count(*)
```

**Look for:** "db hits" - high values indicate expensive operations.

### Solutions

| Issue | Solution |
|-------|----------|
| Missing indexes | Create indexes on frequently queried properties |
| Too many nodes | Consider archiving old data |
| Complex query | Simplify or break into multiple queries |
| No query cache | Warm up cache by running query twice |

### Create Missing Indexes

```cypher
CREATE INDEX pod_namespace IF NOT EXISTS FOR (p:Pod) ON (p.namespace);
CREATE INDEX service_namespace IF NOT EXISTS FOR (s:Service) ON (s.namespace);
CREATE INDEX lsp_name IF NOT EXISTS FOR (lsp:LogicalSwitchPort) ON (lsp.name);
CREATE INDEX pb_logical_port IF NOT EXISTS FOR (pb:PortBinding) ON (pb.logical_port);
```

---

## General Debugging Workflow

### Step 1: Validate Data Loading

```cypher
// Check all node types are loaded
MATCH (n)
RETURN labels(n)[0] as type, count(*) as count
ORDER BY type
```

**Expected:** Should see Pod, Service, LogicalSwitch, LogicalSwitchPort, etc.

### Step 2: Check Specific Resource

```cypher
// Find pod
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
RETURN p

// Trace relationships
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
MATCH path = (p)-[*1..3]-()
RETURN path
LIMIT 25
```

### Step 3: Use Pre-Built Queries

Use the debugging queries in `queries/` directory for common scenarios.

### Step 4: Examine Logs

If knowledge graph queries reveal issues (missing resources, wrong state), check:

- **ovnkube-master** logs: For NBDB updates
- **ovnkube-node** logs: For SBDB updates, local configuration
- **ovn-northd** logs: For NBDB→SBDB translation
- **ovn-controller** logs: For datapath programming

### Step 5: Compare with Direct OVN Query

```bash
# Check if resource exists in OVN NBDB
ovn-nbctl list Logical_Switch_Port | grep -A 10 "default_nginx"

# Check if PortBinding exists in OVN SBDB
ovn-sbctl list Port_Binding | grep -A 10 "default_nginx"
```

If resource exists in OVN but not in knowledge graph, reload the must-gather data.

---

## Getting Help

If issues persist after following this guide:

1. **Check logs** for error messages
2. **Capture must-gather** and re-load knowledge graph
3. **Compare** knowledge graph state with live OVN databases
4. **File issue** with reproduction steps and query results

---

## See Also

- **Query Writing Guide**: `QUERY_WRITING_GUIDE.md`
- **Debugging Queries**: `queries/README.md`
- **Runtime KG Implementation Plan**: `RUNTIME_KG_IMPLEMENTATION_PLAN.md`
