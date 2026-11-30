# OVN Northbound DB Extractor

Extract OVN NBDB resources from must-gather dumps and generate Neo4j Cypher statements.

## Overview

`extract_ovn_nbdb.py` parses OVN Northbound Database resources from must-gather directories and generates Neo4j Cypher CREATE statements for loading into a runtime knowledge graph.

The extractor also creates cross-reference relationships between OVN resources and Kubernetes resources (e.g., Logical_Switch_Port → Pod).

## Supported Resources

### Core OVN Resources

1. **Logical_Switch** - Virtual network segments
   - Properties: uuid, name, ports, other_config, external_ids
   - Typical names: node names (worker-1, worker-2), join, transit

2. **Logical_Switch_Port** - Virtual network interfaces
   - Properties: uuid, name, addresses, type, options, external_ids, enabled
   - Types: "" (default/pod port), "router" (router attachment), "localport", "patch"
   - Name pattern for pods: `<namespace>_<pod-name>`

3. **Logical_Router** - Virtual routers
   - Properties: uuid, name, ports, policies, external_ids, options
   - Typical: ovn_cluster_router, GR_* (gateway routers)

4. **Logical_Router_Port** - Router interfaces
   - Properties: uuid, name, mac, networks, options, external_ids
   - Connect routers to switches or external networks

### Policy and NAT Resources

5. **NAT** - Network Address Translation rules
   - Properties: uuid, type, logical_ip, external_ip, external_mac, logical_port, external_ids
   - Types: snat, dnat, dnat_and_snat

6. **ACL** - Access Control List rules
   - Properties: uuid, action, direction, match, priority, log, severity, external_ids
   - Actions: allow, allow-related, allow-stateless, drop, reject
   - Directions: from-lport, to-lport

### Load Balancing Resources

7. **Load_Balancer** - Service load balancers
   - Properties: uuid, name, vips, protocol, external_ids, options
   - Maps ClusterIP/NodePort services to pod endpoints

8. **Port_Group** - Logical grouping of ports for NetworkPolicy
   - Properties: uuid, name, ports, acls, external_ids
   - Groups LSPs affected by same NetworkPolicy

## Usage

### Basic Usage

```bash
python3 extract_ovn_nbdb.py \
  --input /path/to/must-gather.local.123456789/ \
  --output ovn_nbdb.cql
```

### With Verbose Logging

```bash
python3 extract_ovn_nbdb.py \
  --input /path/to/must-gather.local.123456789/ \
  --output ovn_nbdb.cql \
  --verbose
```

### Combined with K8s Extractor

```bash
# Extract K8s resources
python3 extract_k8s_resources.py \
  --input /path/to/must-gather/ \
  --output k8s.cql

# Extract OVN NBDB
python3 extract_ovn_nbdb.py \
  --input /path/to/must-gather/ \
  --output nbdb.cql

# Load both into Neo4j
cat k8s.cql nbdb.cql | cypher-shell -u neo4j -p password
```

## Must-Gather NBDB File Locations

Expected file locations in must-gather:

```
must-gather.local.123456789/
└── network_logs/
    └── ovn-kubernetes/
        ├── ovn-nbctl-list-logical-switch.txt
        ├── ovn-nbctl-list-logical-switch-port.txt
        ├── ovn-nbctl-list-logical-router.txt
        ├── ovn-nbctl-list-logical-router-port.txt
        ├── ovn-nbctl-list-nat.txt
        ├── ovn-nbctl-list-acl.txt
        ├── ovn-nbctl-list-load-balancer.txt
        └── ovn-nbctl-list-port-group.txt
```

Alternative locations:
- `**/ovnkube-master-*/nbdb.txt`
- `**/ovn/ovn-nbdb-show.txt`

## Output Format

The extractor generates Cypher statements in this order:

1. **Logical_Switch nodes**
2. **Logical_Switch_Port nodes**
3. **Logical_Router nodes**
4. **Logical_Router_Port nodes**
5. **NAT nodes**
6. **ACL nodes**
7. **Load_Balancer nodes**
8. **Port_Group nodes**
9. **Cross-reference relationships** (LSP → Pod, LSP → LS, etc.)

### Example Output

```cypher
// Logical Switch
CREATE (ls:LogicalSwitch {
  uuid: 'e5f6g7h8-1234-5678-90ab-cdef12345678',
  name: 'worker-1',
  ports: '["a1b2c3d4-...", "b2c3d4e5-..."]',
  other_config: '{"subnet": "10.128.0.0/23"}',
  external_ids: '{"k8s-node-name": "worker-1"}'
});

// Logical Switch Port (Pod)
CREATE (lsp:LogicalSwitchPort {
  uuid: 'a1b2c3d4-1234-5678-90ab-cdef12345678',
  name: 'default_nginx-abc123',
  addresses: '["0a:58:0a:80:00:2d 10.128.0.45"]',
  type: '',
  options: '{}',
  external_ids: '{"pod": "true", "namespace": "default"}',
  enabled: true
});

// Cross-reference: LSP → Pod
MATCH (lsp:LogicalSwitchPort {name: 'default_nginx-abc123'})
MATCH (p:Pod {namespace: 'default', name: 'nginx-abc123'})
MERGE (p)-[:MAPPED_TO]->(lsp);

// Cross-reference: LSP → LS
MATCH (lsp:LogicalSwitchPort {uuid: 'a1b2c3d4-...'})
MATCH (ls:LogicalSwitch)
WHERE ls.ports CONTAINS lsp.uuid
CREATE (lsp)-[:ATTACHED_TO]->(ls);
```

## Cross-Reference Relationships

The extractor generates relationship queries to link OVN resources:

### Pod ↔ Logical_Switch_Port

```cypher
(:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)
```

**Matching Logic:**
- LSP name pattern: `<namespace>_<pod-name>`
- Example: `default_nginx-abc123` → Pod{namespace: "default", name: "nginx-abc123"}

### Logical_Switch_Port ↔ Logical_Switch

```cypher
(:LogicalSwitchPort)-[:ATTACHED_TO]->(:LogicalSwitch)
```

**Matching Logic:**
- Logical_Switch.ports array contains LSP.uuid

### Logical_Router_Port ↔ Logical_Router

```cypher
(:LogicalRouterPort)-[:ATTACHED_TO]->(:LogicalRouter)
```

**Matching Logic:**
- Logical_Router.ports array contains LRP.uuid

### Logical_Router ↔ NAT

```cypher
(:LogicalRouter)-[:HAS_NAT]->(:NAT)
```

**Matching Logic:**
- NAT.external_ids or Logical_Router.external_ids contain cross-references

### Port_Group ↔ ACL

```cypher
(:PortGroup)-[:HAS_ACL]->(:ACL)
```

**Matching Logic:**
- Port_Group.acls array contains ACL.uuid

### Logical_Switch ↔ Load_Balancer

```cypher
(:LogicalSwitch)-[:HAS_LOAD_BALANCER]->(:LoadBalancer)
```

**Matching Logic:**
- Load_Balancer.external_ids or Logical_Switch.external_ids contain cross-references

## Data Model

### Node Properties

All complex properties (arrays, dicts) are stored as JSON strings:

```cypher
ports: '["uuid-1", "uuid-2"]'
vips: '{"10.96.0.100:80": "10.128.0.45:8080"}'
external_ids: '{"k8s-service": "default/web-service"}'
```

### UUID Deduplication

The extractor tracks UUIDs to prevent duplicate nodes:
- Each UUID can only be created once
- Subsequent occurrences are skipped
- Warning logged if UUID collision detected

## Parsing OVN-nbctl Output

The extractor parses `ovn-nbctl list <table>` output format:

```
_uuid               : a1b2c3d4-5678-90ab-cdef-123456789012
name                : "example"
ports               : [uuid-1, uuid-2]
other_config        : {key="value"}
external_ids        : {}
```

### Parsing Rules

1. **Key-value pairs**: `key : value`
2. **Quoted strings**: `"value"` → unquoted
3. **Arrays**: `[item1, item2]` → JSON array
4. **Dicts**: `{key="value"}` → preserved as string
5. **Empty record separator**: blank line

## Error Handling

### Graceful Degradation

- **Missing files**: Continue with available files, log warning
- **Malformed records**: Skip record, log error, increment error counter
- **Missing UUID**: Skip record (UUID required for all resources)
- **Missing name**: Skip record, log warning (name required for most resources)

### UUID Collision Detection

If the same UUID appears in multiple files:
```
WARNING: UUID already seen, skipping duplicate: a1b2c3d4-...
```

## Performance

Typical extraction times (single-threaded):

| Cluster Size | LSPs | Switches | Routers | Time |
|--------------|------|----------|---------|------|
| Small (10 nodes) | ~100 | 12 | 2 | ~2s |
| Medium (50 nodes) | ~500 | 52 | 2 | ~8s |
| Large (100 nodes) | ~1000 | 102 | 2 | ~18s |

## Limitations

### Current Version

1. **Basic relationship matching** - Uses UUID/name contains checks (future: parse JSON arrays)
2. **No SBDB integration** - Southbound DB requires separate extractor
3. **Static snapshots only** - No temporal/event data
4. **Pattern-based LSP→Pod matching** - Assumes namespace_podname pattern

### Must-Gather Requirements

- NBDB files must be from `ovn-nbctl list <table>` output
- UUIDs must be unique across all resource types
- Name fields required for most resources

## Troubleshooting

### Issue: "No NBDB files found"

**Cause:** Must-gather doesn't have OVN data or uses different directory structure

**Fix:** Use `--verbose` to see which patterns are being searched:
```bash
python3 extract_ovn_nbdb.py --input <path> --output out.cql --verbose
```

Check for NBDB files in `network_logs/ovn-kubernetes/`.

### Issue: "Logical_Switch_Port without name"

**Cause:** NBDB output missing `name` field

**Fix:** This is a warning. The extractor skips LSPs without names. Verify source NBDB file:
```bash
grep -A 10 "_uuid.*<uuid>" <nbdb-file.txt>
```

### Issue: "No cross-references created"

**Cause:** LSP names don't match Pod naming pattern

**Fix:** Check LSP naming convention in your cluster. LSP names should be `<namespace>_<pod-name>`. Example:
```bash
# Expected: default_nginx-abc123
# Not: nginx-abc123 or default-nginx-abc123
```

### Issue: "UUID collision detected"

**Cause:** Same UUID in multiple resource files (shouldn't happen in real must-gather)

**Fix:** This indicates corrupted must-gather data. Re-collect must-gather.

## Example Queries (Neo4j)

### Find all pods on a specific node

```cypher
MATCH (ls:LogicalSwitch {name: 'worker-1'})<-[:ATTACHED_TO]-(lsp:LogicalSwitchPort)<-[:MAPPED_TO]-(p:Pod)
RETURN p.name, p.namespace, p.podIP
```

### Trace pod to service load balancer

```cypher
MATCH (p:Pod {name: 'nginx-abc123', namespace: 'default'})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
MATCH (ls:LogicalSwitch)-[:HAS_LOAD_BALANCER]->(lb:LoadBalancer)
WHERE ls.ports CONTAINS lsp.uuid
RETURN lb.name, lb.vips
```

### Find NetworkPolicy ACLs

```cypher
MATCH (np:NetworkPolicy {name: 'allow-frontend'})-[:IN_NAMESPACE]->(ns:Namespace)
MATCH (pg:PortGroup)<-[:HAS_ACL]-(acl:ACL)
WHERE pg.external_ids CONTAINS np.name
RETURN acl.action, acl.direction, acl.match, acl.priority
```

## See Also

- **K8s Resources Extractor** - `extract_k8s_resources.py` (Week 1-2)
- **OVN SBDB Extractor** - `extract_ovn_sbdb.py` (Week 5)
- **Must-Gather Parser** - `../loader/parse_must_gather.py` (Week 6)
- **Test Suite** - `../tests/test_ovn_nbdb_extractor.py`

## References

- **OVN NBDB Schema**: https://www.ovn.org/support/dist-docs/ovn-nb.5.html
- **Neo4j Cypher Manual**: https://neo4j.com/docs/cypher-manual/current/
- **Implementation Plan**: `../RUNTIME_KG_IMPLEMENTATION_PLAN.md`
