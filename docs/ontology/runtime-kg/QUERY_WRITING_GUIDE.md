# Query Writing Guide for OVN-Kubernetes Knowledge Graph

Guide to writing custom Cypher queries for the OVN-Kubernetes runtime knowledge graph.

## Table of Contents

1. [Graph Schema Overview](#graph-schema-overview)
2. [Basic Query Patterns](#basic-query-patterns)
3. [Relationship Traversal](#relationship-traversal)
4. [Filtering and Matching](#filtering-and-matching)
5. [Aggregation and Analytics](#aggregation-and-analytics)
6. [Advanced Patterns](#advanced-patterns)
7. [Performance Optimization](#performance-optimization)
8. [Common Query Templates](#common-query-templates)

---

## Graph Schema Overview

### Node Types

| Label | Description | Key Properties | Unique Constraint |
|-------|-------------|----------------|-------------------|
| `Pod` | Kubernetes Pod | namespace, name, podIP, phase, nodeName | (namespace, name) |
| `Service` | Kubernetes Service | namespace, name, clusterIP, type, selector | (namespace, name) |
| `NetworkPolicy` | Network policy | namespace, name, podSelector, policyTypes | (namespace, name) |
| `Node` | Kubernetes Node | name, labels, ready | name |
| `Namespace` | Kubernetes Namespace | name | name |
| `LogicalSwitch` | OVN L2 switch | uuid, name | uuid |
| `LogicalSwitchPort` | OVN switch port | uuid, name, addresses, type | uuid |
| `LogicalRouter` | OVN L3 router | uuid, name | uuid |
| `LogicalRouterPort` | OVN router port | uuid, name, networks, mac | uuid |
| `Chassis` | Physical host | uuid, hostname | uuid |
| `PortBinding` | Physical port binding | uuid, logical_port, chassis | uuid |
| `NAT` | NAT rule | uuid, type, logical_ip, external_ip | uuid |
| `ACL` | Access control rule | uuid, direction, priority, match, action | uuid |
| `LoadBalancer` | OVN load balancer | uuid, name, vips | uuid |
| `PortGroup` | Group of ports | uuid, name | uuid |

### Relationship Types

| Relationship | Source → Target | Description |
|--------------|----------------|-------------|
| `MAPPED_TO` | Pod → LogicalSwitchPort | Pod uses this LSP |
| `ATTACHED_TO` | LogicalSwitchPort → LogicalSwitch | LSP attached to switch |
| `ATTACHED_TO` | LogicalRouterPort → LogicalRouter | LRP attached to router |
| `ATTACHED_TO` | LogicalRouterPort → LogicalSwitch | LRP connects router to switch |
| `BINDS` | PortBinding → LogicalSwitchPort | Physical binding to LSP |
| `BOUND_TO` | PortBinding → Chassis | Bound on this chassis |
| `RUNS_ON` | Pod → Node | Pod scheduled on node |
| `RUNS_ON` | Chassis → Node | Chassis on this node |
| `APPLIED_TO` | ACL → LogicalSwitch | ACL applied to switch |
| `APPLIED_TO` | NAT → LogicalRouter | NAT on router |
| `BACKED_BY` | Service → LoadBalancer | Service uses LB |
| `CONTAINS` | PortGroup → LogicalSwitchPort | PortGroup contains LSP |

---

## Basic Query Patterns

### Find a Specific Node

```cypher
// Find pod by name
MATCH (p:Pod {namespace: 'default', name: 'nginx-abc123'})
RETURN p
```

```cypher
// Find all pods in a namespace
MATCH (p:Pod {namespace: 'kube-system'})
RETURN p.name, p.podIP, p.phase
ORDER BY p.name
```

### Count Nodes

```cypher
// Count all pods
MATCH (p:Pod)
RETURN count(p)
```

```cypher
// Count by namespace
MATCH (p:Pod)
RETURN p.namespace, count(*) as pod_count
ORDER BY pod_count DESC
```

### List All Node Types

```cypher
// Show node type distribution
MATCH (n)
RETURN labels(n)[0] as type, count(*) as count
ORDER BY count DESC
```

---

## Relationship Traversal

### Direct Relationship

```cypher
// Find pod and its LSP
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN p.name, lsp.name, lsp.addresses
```

### Multi-Hop Traversal

```cypher
// Pod → LSP → LogicalSwitch
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)
RETURN p.name, lsp.name, ls.name
```

### Variable-Length Path

```cypher
// Find all nodes within 3 hops of a pod
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
MATCH path = (p)-[*1..3]-()
RETURN path
LIMIT 25
```

### Shortest Path

```cypher
// Shortest path between two pods
MATCH (p1:Pod {namespace: 'default', name: 'nginx'})
MATCH (p2:Pod {namespace: 'default', name: 'postgres'})
MATCH path = shortestPath((p1)-[*]-(p2))
RETURN path
```

---

## Filtering and Matching

### Property Filters

```cypher
// Pods in Running phase
MATCH (p:Pod)
WHERE p.phase = 'Running'
RETURN p.namespace, p.name
```

```cypher
// Pods with specific label
MATCH (p:Pod)
WHERE p.labels.app = 'nginx'
RETURN p.namespace, p.name, p.labels
```

### Multiple Conditions

```cypher
// Running pods in specific namespace
MATCH (p:Pod)
WHERE p.namespace = 'production'
  AND p.phase = 'Running'
RETURN p.name, p.podIP
```

### Pattern Matching

```cypher
// Pods with name containing 'nginx'
MATCH (p:Pod)
WHERE p.name CONTAINS 'nginx'
RETURN p.namespace, p.name
```

```cypher
// Pods starting with 'web-'
MATCH (p:Pod)
WHERE p.name STARTS WITH 'web-'
RETURN p.namespace, p.name
```

### Optional Matching

```cypher
// Find pod, optionally find its service
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
OPTIONAL MATCH (s:Service {namespace: 'default'})
WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])
RETURN p.name, collect(s.name) as services
```

---

## Aggregation and Analytics

### Counting and Grouping

```cypher
// Pods per node
MATCH (p:Pod)
WHERE p.phase = 'Running'
RETURN p.nodeName, count(*) as pod_count
ORDER BY pod_count DESC
```

```cypher
// Pods per namespace per phase
MATCH (p:Pod)
RETURN p.namespace, p.phase, count(*) as count
ORDER BY p.namespace, p.phase
```

### Collecting Values

```cypher
// Services and their backend pods
MATCH (s:Service {namespace: 'default'})
MATCH (p:Pod {namespace: 'default'})
WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])
RETURN s.name, collect(p.name) as backend_pods
```

### Aggregation Functions

```cypher
// Min, Max, Avg (if numeric properties exist)
MATCH (p:Pod)
WHERE p.phase = 'Running'
RETURN
  count(*) as total,
  count(DISTINCT p.nodeName) as node_count,
  collect(DISTINCT p.namespace) as namespaces
```

---

## Advanced Patterns

### Conditional Logic

```cypher
// Categorize pods by phase
MATCH (p:Pod)
RETURN
  p.namespace,
  p.name,
  CASE p.phase
    WHEN 'Running' THEN 'Healthy'
    WHEN 'Pending' THEN 'Starting'
    ELSE 'Unhealthy'
  END as status
```

### List Comprehension

```cypher
// Find pods with specific label in array
MATCH (p:Pod)
WHERE 'production' IN keys(p.labels)
RETURN p.name, p.labels
```

### ALL/ANY/NONE/SINGLE Predicates

```cypher
// Pods where ALL labels match selector
MATCH (s:Service {namespace: 'default', name: 'my-service'})
MATCH (p:Pod {namespace: 'default'})
WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])
RETURN p.name
```

### UNION

```cypher
// Combine results from multiple queries
MATCH (p:Pod {namespace: 'default'})
RETURN p.name as resource_name, 'Pod' as type
UNION
MATCH (s:Service {namespace: 'default'})
RETURN s.name as resource_name, 'Service' as type
```

### WITH Clause (Query Chaining)

```cypher
// Find top 5 namespaces by pod count, then list their services
MATCH (p:Pod)
WITH p.namespace as ns, count(*) as pod_count
ORDER BY pod_count DESC
LIMIT 5

MATCH (s:Service {namespace: ns})
RETURN ns, pod_count, collect(s.name) as services
```

---

## Performance Optimization

### Use Indexes

```cypher
// Good - uses index on namespace
MATCH (p:Pod {namespace: 'default'})
RETURN p

// Bad - full scan
MATCH (p:Pod)
WHERE p.name CONTAINS 'nginx'
RETURN p
```

### Profile Queries

```cypher
PROFILE
MATCH (p:Pod {namespace: 'default'})
RETURN p
```

**Look for:** "db hits" count, "NodeByLabelScan" (index) vs "AllNodesScan" (full scan)

### Limit Early

```cypher
// Good - limit early
MATCH (p:Pod)
WITH p LIMIT 100
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN p.name, lsp.name

// Bad - limit late (processes all relationships first)
MATCH (p:Pod)
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN p.name, lsp.name
LIMIT 100
```

### Use EXISTS for Existence Checks

```cypher
// Good - efficient existence check
MATCH (lsp:LogicalSwitchPort)
WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
RETURN lsp

// Bad - collects all pods then checks
MATCH (lsp:LogicalSwitchPort)
OPTIONAL MATCH (lsp)<-[:MAPPED_TO]-(p:Pod)
WHERE p IS NULL
RETURN lsp
```

### Specify Direction

```cypher
// Good - specifies direction
MATCH (p:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN p, lsp

// Bad - checks both directions
MATCH (p:Pod)-[:MAPPED_TO]-(lsp:LogicalSwitchPort)
RETURN p, lsp
```

---

## Common Query Templates

### 1. Find Resource by Name/Namespace

```cypher
MATCH (resource:TYPE {namespace: $namespace, name: $name})
RETURN resource
```

**Parameters:**
- `$namespace`: Namespace name
- `$name`: Resource name

### 2. Find Related Resources

```cypher
MATCH (source:SOURCE_TYPE {namespace: $namespace, name: $name})
MATCH (source)-[:RELATIONSHIP]->(target:TARGET_TYPE)
RETURN source, target
```

### 3. Count by Category

```cypher
MATCH (n:TYPE)
RETURN n.category, count(*) as count
ORDER BY count DESC
```

### 4. Find Orphaned Resources

```cypher
MATCH (resource:TYPE)
WHERE NOT (resource)-[:RELATIONSHIP]-()
RETURN resource
```

### 5. Path Between Resources

```cypher
MATCH (r1:TYPE1 {name: $name1})
MATCH (r2:TYPE2 {name: $name2})
MATCH path = (r1)-[*1..5]-(r2)
RETURN path
LIMIT 10
```

### 6. Resource Health Check

```cypher
MATCH (resource:TYPE)
OPTIONAL MATCH (resource)-[:EXPECTED_RELATIONSHIP]->(related)
RETURN
  resource.name,
  CASE WHEN related IS NULL THEN 'Missing Relationship' ELSE 'OK' END as status
```

### 7. Diff Between Expected and Actual

```cypher
// Find resources that should exist but don't
MATCH (expected:EXPECTED_TYPE)
WHERE NOT EXISTS((expected)-[:MAPS_TO]->(:ACTUAL_TYPE))
RETURN expected

// Find resources that exist but shouldn't
MATCH (actual:ACTUAL_TYPE)
WHERE NOT EXISTS((actual)<-[:MAPS_TO]-(:EXPECTED_TYPE))
RETURN actual
```

---

## Example Queries by Use Case

### Use Case: Pod Troubleshooting

**Q: Which pods are not mapped to OVN infrastructure?**

```cypher
MATCH (p:Pod)
WHERE p.phase = 'Running'
  AND NOT EXISTS((p)-[:MAPPED_TO]->(:LogicalSwitchPort))
RETURN p.namespace, p.name, p.nodeName
```

**Q: Which nodes have the most pods?**

```cypher
MATCH (p:Pod)
WHERE p.phase = 'Running'
RETURN p.nodeName, count(*) as pod_count
ORDER BY pod_count DESC
```

### Use Case: Network Policy Analysis

**Q: Which pods are NOT covered by any NetworkPolicy?**

```cypher
MATCH (p:Pod {namespace: 'production'})
WHERE NOT EXISTS {
  MATCH (np:NetworkPolicy {namespace: 'production'})
  WHERE ALL(key IN keys(np.podSelector) WHERE p.labels[key] = np.podSelector[key])
}
RETURN p.name, p.labels
```

**Q: What's the effective policy for a pod?**

```cypher
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
MATCH (np:NetworkPolicy {namespace: 'default'})
WHERE ALL(key IN keys(np.podSelector) WHERE p.labels[key] = np.podSelector[key])
RETURN np.name, np.policyTypes, np.ingress, np.egress
```

### Use Case: Service Discovery

**Q: Find all services backed by a specific pod**

```cypher
MATCH (p:Pod {namespace: 'default', name: 'nginx-abc123'})
MATCH (s:Service {namespace: 'default'})
WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])
RETURN s.name, s.clusterIP, s.type
```

**Q: Find services with no backend pods**

```cypher
MATCH (s:Service)
WHERE NOT EXISTS {
  MATCH (p:Pod {namespace: s.namespace})
  WHERE ALL(key IN keys(s.selector) WHERE p.labels[key] = s.selector[key])
    AND p.phase = 'Running'
}
RETURN s.namespace, s.name, s.selector
```

### Use Case: OVN Infrastructure

**Q: Find all OVN resources for a specific pod**

```cypher
MATCH (p:Pod {namespace: 'default', name: 'nginx'})
MATCH (p)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)
OPTIONAL MATCH (lsp)<-[:BINDS]-(pb:PortBinding)
OPTIONAL MATCH (pb)-[:BOUND_TO]->(ch:Chassis)
RETURN p.name, lsp.name, ls.name, pb.chassis, ch.hostname
```

**Q: Find switch port count per switch**

```cypher
MATCH (ls:LogicalSwitch)<-[:ATTACHED_TO]-(lsp:LogicalSwitchPort)
RETURN ls.name, count(lsp) as port_count
ORDER BY port_count DESC
```

---

## Query Debugging

### Check Query Plan

```cypher
EXPLAIN
MATCH (p:Pod {namespace: 'default'})
RETURN p
```

### Profile Query Performance

```cypher
PROFILE
MATCH (p:Pod {namespace: 'default'})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
RETURN p.name, lsp.name
```

### Verify Indexes Are Used

```cypher
EXPLAIN
MATCH (p:Pod {namespace: 'default'})
RETURN p
```

**Look for:** "NodeIndexSeek" or "NodeUniqueIndexSeek" (good)
**Avoid:** "AllNodesScan" or "NodeByLabelScan" without index (slow)

---

## Best Practices

1. **Always specify node labels** - `MATCH (p:Pod)` not `MATCH (p)`
2. **Use parameters** - `{namespace: $ns}` not `{namespace: 'default'}`
3. **Limit result size** - Add `LIMIT` for exploratory queries
4. **Specify relationship direction** - `(a)-[:REL]->(b)` not `(a)-[:REL]-(b)`
5. **Use OPTIONAL MATCH** for optional relationships
6. **Profile before optimizing** - Use `PROFILE` to identify bottlenecks
7. **Create indexes** on frequently queried properties
8. **Use EXISTS** for existence checks, not `IS NULL`
9. **Avoid cartesian products** - Ensure patterns are connected
10. **Test with EXPLAIN** before running on large datasets

---

## See Also

- **Debugging Queries**: `queries/README.md`
- **Troubleshooting Guide**: `TROUBLESHOOTING_GUIDE.md`
- **Neo4j Cypher Manual**: https://neo4j.com/docs/cypher-manual/current/
