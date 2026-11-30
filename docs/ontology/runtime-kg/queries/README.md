# Debugging Queries for OVN-Kubernetes Knowledge Graph

Pre-built Cypher queries for troubleshooting OVN-Kubernetes networking issues using the runtime knowledge graph.

## Overview

This directory contains:
- **debug_queries.py** - Library of 10 debugging queries
- **run_debug_query.py** - CLI tool to execute queries
- **README.md** - This documentation

## Quick Start

### List Available Queries

```bash
python3 run_debug_query.py list
```

### Run a Query

```bash
# Check connectivity between two pods
python3 run_debug_query.py connectivity \
  --pod1 default/nginx \
  --pod2 kube-system/coredns \
  --neo4j-password yourpassword

# Find orphaned LogicalSwitchPorts
python3 run_debug_query.py orphaned-lsps \
  --neo4j-password yourpassword

# Check service endpoints
python3 run_debug_query.py service-endpoints \
  --namespace default \
  --service my-service \
  --neo4j-password yourpassword
```

## Available Queries

### 1. Pod Connectivity Path

**Purpose:** Trace network path between two pods through OVN infrastructure

**Shows:** Pod → LSP → LogicalSwitch → LogicalRouter → ... → Pod

**Usage:**
```bash
python3 run_debug_query.py connectivity \
  --pod1 default/nginx-abc123 \
  --pod2 default/postgres-xyz456
```

**When to Use:**
- Debugging pod-to-pod connectivity issues
- Understanding routing between pods
- Verifying OVN infrastructure is correctly configured

**Example Output:**
```
src_namespace | src_pod      | src_ip     | src_lsp              | src_switch | router      | dst_switch | dst_lsp              | dst_ip     | dst_pod
default       | nginx-abc123 | 10.128.0.5 | default_nginx-abc123 | join       | GR_node1    | join       | default_postgres-... | 10.128.0.6 | postgres-xyz456
```

---

### 2. Orphaned LogicalSwitchPorts

**Purpose:** Find LSPs not mapped to any Pod

**Indicates:**
- Deleted pods whose LSPs weren't cleaned up
- OVN resource leaks
- Sync issues between Kubernetes and OVN

**Usage:**
```bash
python3 run_debug_query.py orphaned-lsps
```

**When to Use:**
- Investigating OVN resource leaks
- After mass pod deletions
- Troubleshooting sync issues

**Example Output:**
```
lsp_uuid                              | lsp_name                  | addresses        | lsp_type | switch_name
a1b2c3d4-5678-90ab-cdef-123456789abc | default_old-pod-abc123    | 0a:58:0a:80:00:05| (empty)  | join
```

---

### 3. Missing ACLs for Pod

**Purpose:** Check if a pod has expected ACLs from NetworkPolicies

**Shows:**
- NetworkPolicies that should apply to the pod
- ACLs that exist for the pod's LogicalSwitchPort
- Gaps between policy and ACLs

**Usage:**
```bash
python3 run_debug_query.py missing-acls \
  --namespace default \
  --pod nginx-abc123
```

**When to Use:**
- Debugging NetworkPolicy not taking effect
- Verifying ACL creation
- Troubleshooting policy enforcement

**Example Output:**
```
pod_namespace | pod_name      | network_policies    | acls
default       | nginx-abc123  | ["deny-all", ...]   | [{direction: "to-lport", priority: 1000, ...}]
```

---

### 4. NAT Rules for Pod

**Purpose:** List NAT rules affecting a specific pod

**Shows:** SNAT/DNAT rules that apply to pod traffic

**Usage:**
```bash
python3 run_debug_query.py nat-rules \
  --namespace default \
  --pod nginx-abc123
```

**When to Use:**
- Debugging egress IP issues
- Verifying SNAT configuration
- Troubleshooting external connectivity

**Example Output:**
```
pod_namespace | pod_name      | pod_ip     | router   | nat_rules
default       | nginx-abc123  | 10.128.0.5 | GR_node1 | [{type: "snat", logical_ip: "10.128.0.5", external_ip: "192.168.1.100"}]
```

---

### 5. Service Endpoint Mapping

**Purpose:** Show how a Service maps to backend Pods

**Shows:** Service → LoadBalancer → Backend Pods

**Usage:**
```bash
python3 run_debug_query.py service-endpoints \
  --namespace default \
  --service my-service
```

**When to Use:**
- Debugging service discovery issues
- Verifying load balancer configuration
- Troubleshooting endpoint updates

**Example Output:**
```
service_name | cluster_ip  | selector           | backend_pods
my-service   | 10.96.0.100 | {app: "my-app"}    | [{pod: "my-app-1", ip: "10.128.0.5", ...}, ...]
```

---

### 6. NetworkPolicy Impact

**Purpose:** Show which pods are affected by a NetworkPolicy

**Usage:**
```bash
python3 run_debug_query.py network-policy \
  --namespace default \
  --policy deny-all
```

**When to Use:**
- Understanding policy scope
- Verifying pod selector matches
- Debugging policy behavior

**Example Output:**
```
policy_name | pod_selector    | policy_types       | affected_pods
deny-all    | {app: "web"}    | ["Ingress", ...]   | [{pod: "web-1", ip: "10.128.0.5", ...}, ...]
```

---

### 7. EgressIP Assignment

**Purpose:** Show EgressIP assignments for a namespace

**Usage:**
```bash
python3 run_debug_query.py egress-ip \
  --namespace production
```

**When to Use:**
- Debugging EgressIP configuration
- Verifying IP assignment
- Troubleshooting egress routing

**Example Output:**
```
egress_ip_name | egress_ips           | namespace_selector | pods                    | egress_nodes
prod-egress    | ["192.168.1.100"]    | ["production"]     | ["app-1", "app-2", ...] | ["node1", "node2"]
```

---

### 8. PortGroup Membership

**Purpose:** Show which LogicalSwitchPorts are in a PortGroup

**Note:** PortGroups are used by NetworkPolicies to group pods

**Usage:**
```bash
python3 run_debug_query.py port-group \
  --port-group my-port-group
```

**When to Use:**
- Understanding NetworkPolicy implementation
- Debugging ACL application
- Verifying pod grouping

**Example Output:**
```
port_group     | external_ids                        | members
my-port-group  | {name: "default_deny-all"}          | [{lsp: "default_nginx-...", pod: "nginx", ...}, ...]
```

---

### 9. Router Path Trace

**Purpose:** Trace routing between two namespaces

**Shows:** LogicalRouter paths between namespace networks

**Usage:**
```bash
python3 run_debug_query.py router-path \
  --pod1 default/nginx \
  --pod2 kube-system/coredns
```

**When to Use:**
- Debugging cross-namespace connectivity
- Understanding routing topology
- Verifying router configuration

**Example Output:**
```
src_namespace | dst_namespace | src_switch | dst_switch  | routers         | router_ports
default       | kube-system   | join       | join        | ["GR_node1"]    | ["rtoj-GR_node1", "jtor-GR_node1"]
```

---

### 10. NBDB-SBDB Consistency

**Purpose:** Check consistency between Northbound and Southbound databases

**Verifies:**
- Every LogicalSwitchPort has a PortBinding
- Every PortBinding references an existing LSP
- Chassis assignments are valid

**Usage:**
```bash
python3 run_debug_query.py consistency
```

**When to Use:**
- Diagnosing OVN sync issues
- After cluster maintenance
- Troubleshooting unexpected behavior

**Example Output:**
```
lsps_missing_port_binding              | port_bindings_missing_lsp | port_bindings_missing_chassis
[{lsp: "default_orphan", ...}]         | []                        | [{pb: "stale-pb", chassis: "node-deleted"}]
```

---

## Output Formats

### Table (Default)

```bash
python3 run_debug_query.py orphaned-lsps --format table
```

Human-readable table format.

### JSON

```bash
python3 run_debug_query.py orphaned-lsps --format json
```

Machine-readable JSON output for automation.

### CSV

```bash
python3 run_debug_query.py orphaned-lsps --format csv
```

CSV format for spreadsheet analysis.

---

## Environment Setup

### Set Neo4j Password

```bash
export NEO4J_PASSWORD=yourpassword
python3 run_debug_query.py orphaned-lsps
```

### Custom Neo4j URL

```bash
python3 run_debug_query.py orphaned-lsps \
  --neo4j-url bolt://neo4j.example.com:7687 \
  --neo4j-user admin \
  --neo4j-password password
```

---

## Integration with Troubleshooting Workflow

### 1. Initial Diagnosis

Start with high-level queries:

```bash
# Check for orphaned resources
python3 run_debug_query.py orphaned-lsps

# Check NBDB-SBDB consistency
python3 run_debug_query.py consistency
```

### 2. Focused Investigation

Based on initial findings, drill down:

```bash
# If pod connectivity issue
python3 run_debug_query.py connectivity --pod1 ns/pod1 --pod2 ns/pod2

# If NetworkPolicy issue
python3 run_debug_query.py missing-acls --namespace ns --pod podname
python3 run_debug_query.py network-policy --namespace ns --policy policyname
```

### 3. Service Issues

```bash
# Check service endpoint mapping
python3 run_debug_query.py service-endpoints --namespace ns --service svcname
```

### 4. Egress Issues

```bash
# Check NAT rules
python3 run_debug_query.py nat-rules --namespace ns --pod podname

# Check EgressIP assignment
python3 run_debug_query.py egress-ip --namespace ns
```

---

## Programmatic Usage

### Python API

```python
from debug_queries import DebugQueries
from neo4j import GraphDatabase

# Connect to Neo4j
driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "password"))

# Get query
query_dict = DebugQueries.pod_connectivity_path("default", "nginx", "default", "postgres")

# Execute
with driver.session() as session:
    result = session.run(query_dict['query'], query_dict['params'])
    for record in result:
        print(record)

driver.close()
```

### Add Custom Query

```python
# In debug_queries.py
@staticmethod
def my_custom_query(param: str) -> Dict[str, Any]:
    """My custom debugging query."""
    query = """
    MATCH (n:Node)
    WHERE n.name = $param
    RETURN n
    """
    
    return {
        'name': 'my_custom_query',
        'description': 'My custom query',
        'query': query,
        'params': {'param': param}
    }
```

---

## Performance Tips

### Use Indexes

Ensure indexes are created:

```cypher
SHOW INDEXES
```

Expected indexes:
- `Pod.namespace`
- `LogicalSwitchPort.name`
- `PortBinding.logical_port`
- `Chassis.hostname`

### Limit Result Size

For large clusters, add LIMIT:

```python
query = """
MATCH (lsp:LogicalSwitchPort)
WHERE NOT (lsp)<-[:MAPPED_TO]-(:Pod)
RETURN lsp
LIMIT 100  // Add limit for performance
"""
```

### Query Profiling

Use EXPLAIN/PROFILE to optimize:

```cypher
PROFILE MATCH (p:Pod {namespace: 'default'})
RETURN p
```

---

## Troubleshooting

### Error: "Unable to connect to Neo4j"

**Fix:**
```bash
# Verify Neo4j is running
docker ps | grep neo4j

# Check connection
cypher-shell -u neo4j -p password
```

### Error: "Query returned no results"

**Possible causes:**
- Knowledge graph not loaded
- Wrong namespace/pod names
- Resources don't exist

**Fix:**
```cypher
// Verify data is loaded
MATCH (n) RETURN count(n)

// Check pod exists
MATCH (p:Pod {namespace: 'default', name: 'nginx'}) RETURN p
```

### Performance Issues

**Fix:**
```bash
# Check index usage
EXPLAIN MATCH (p:Pod {namespace: 'default'}) RETURN p

# Create missing indexes
CREATE INDEX pod_namespace IF NOT EXISTS FOR (p:Pod) ON (p.namespace);
```

---

## See Also

- **Query Writing Guide**: `../docs/QUERY_WRITING_GUIDE.md`
- **Troubleshooting Guide**: `../docs/TROUBLESHOOTING_GUIDE.md`
- **Neo4j Loader**: `../loader/load_to_neo4j.py`
- **Must-Gather Parser**: `../loader/parse_must_gather.py`

---

## References

- **Neo4j Cypher Manual**: https://neo4j.com/docs/cypher-manual/current/
- **OVN Architecture**: http://www.openvswitch.org/support/dist-docs/ovn-architecture.7.html
- **Kubernetes Networking**: https://kubernetes.io/docs/concepts/services-networking/
