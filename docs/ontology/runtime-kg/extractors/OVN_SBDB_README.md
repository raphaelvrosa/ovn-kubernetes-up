# OVN Southbound DB Extractor

Extract OVN SBDB resources from must-gather dumps and generate Neo4j Cypher statements.

## Overview

`extract_ovn_sbdb.py` parses OVN Southbound Database resources from must-gather directories and generates Neo4j Cypher CREATE statements for loading into a runtime knowledge graph.

The SBDB contains the physical realization of the logical network configuration from NBDB. It maps logical ports to physical chassis, tracks MAC bindings (ARP cache), and provides datapath bindings for packet forwarding.

## Supported Resources

### Core SBDB Resources

1. **Chassis** - Physical nodes running OVN
   - Properties: uuid, name, hostname, encaps, other_config, external_ids
   - Represents compute nodes where pods run

2. **Datapath_Binding** - Logical-to-physical datapath mapping
   - Properties: uuid, tunnel_key, external_ids, load_balancers
   - Maps logical switches/routers to physical datapaths
   - Contains references to logical switches/routers in external_ids

3. **Port_Binding** - Logical port to physical location mapping
   - Properties: uuid, logical_port, chassis, datapath, type, tunnel_key, mac, external_ids, options
   - Links Logical_Switch_Port (NBDB) to physical Chassis (SBDB)
   - Indicates where each pod is actually running

4. **MAC_Binding** - ARP/ND cache entries
   - Properties: uuid, logical_port, mac, ip, datapath
   - Stores learned MAC-to-IP mappings for neighbor discovery

## Usage

### Basic Usage

```bash
python3 extract_ovn_sbdb.py \
  --input /path/to/must-gather.local.123456789/ \
  --output ovn_sbdb.cql
```

### With Verbose Logging

```bash
python3 extract_ovn_sbdb.py \
  --input /path/to/must-gather.local.123456789/ \
  --output ovn_sbdb.cql \
  --verbose
```

### Combined with K8s + NBDB Extractors

```bash
# Extract K8s resources
python3 extract_k8s_resources.py \
  --input /path/to/must-gather/ \
  --output k8s.cql

# Extract OVN NBDB
python3 extract_ovn_nbdb.py \
  --input /path/to/must-gather/ \
  --output nbdb.cql

# Extract OVN SBDB
python3 extract_ovn_sbdb.py \
  --input /path/to/must-gather/ \
  --output sbdb.cql

# Load all into Neo4j
cat k8s.cql nbdb.cql sbdb.cql | cypher-shell -u neo4j -p password
```

## Must-Gather SBDB File Locations

Expected file locations in must-gather:

```
must-gather.local.123456789/
└── network_logs/
    └── ovn-kubernetes/
        ├── ovn-sbctl-list-chassis.txt
        ├── ovn-sbctl-list-datapath-binding.txt
        ├── ovn-sbctl-list-port-binding.txt
        └── ovn-sbctl-list-mac-binding.txt
```

Alternative locations:
- `**/ovnkube-master-*/sbdb.txt`
- `**/ovn/ovn-sbdb-show.txt`

## Output Format

The extractor generates Cypher statements in this order:

1. **Chassis nodes**
2. **Datapath_Binding nodes**
3. **Port_Binding nodes**
4. **MAC_Binding nodes**
5. **Cross-reference relationships** (PB → LSP, Chassis → Node, etc.)

### Example Output

```cypher
// Chassis (worker node)
CREATE (ch:Chassis {
  uuid: 'ch1-1234-5678-90ab-cdef12345678',
  name: 'worker-1',
  hostname: 'worker-1',
  encaps: '["enc1-1234-..."]',
  other_config: '{"datapath-type": "system"}',
  external_ids: '{}'
});

// Datapath Binding (logical switch → physical datapath)
CREATE (dp:DatapathBinding {
  uuid: 'dp1-1234-5678-90ab-cdef12345678',
  tunnel_key: 1,
  external_ids: '{"logical-switch": "e5f6g7h8-...", "name": "worker-1"}',
  load_balancers: '["lb-uuid-..."]'
});

// Port Binding (pod LSP → physical chassis)
CREATE (pb:PortBinding {
  uuid: 'pb1-1234-5678-90ab-cdef12345678',
  logical_port: 'default_nginx-abc123',
  chassis: 'ch1-1234-5678-90ab-cdef12345678',
  datapath: 'dp1-1234-5678-90ab-cdef12345678',
  type: '',
  tunnel_key: 1,
  mac: '["0a:58:0a:80:00:2d 10.128.0.45"]',
  external_ids: '{"namespace": "default", "pod": "true"}',
  options: '{}'
});

// MAC Binding (ARP cache)
CREATE (mb:MACBinding {
  uuid: 'mb1-1234-5678-90ab-cdef12345678',
  logical_port: 'rtos-worker-1',
  mac: '0a:58:0a:80:00:2d',
  ip: '10.128.0.45',
  datapath: 'dp2-1234-5678-90ab-cdef12345678'
});
```

## Cross-Reference Relationships

The extractor generates relationship queries to link SBDB resources to NBDB and K8s:

### Port_Binding ↔ Logical_Switch_Port

```cypher
(:PortBinding)-[:BINDS]->(:LogicalSwitchPort)
```

**Matching Logic:**
- Port_Binding.logical_port = Logical_Switch_Port.name
- Example: `default_nginx-abc123`

### Port_Binding ↔ Chassis

```cypher
(:PortBinding)-[:ON_CHASSIS]->(:Chassis)
```

**Matching Logic:**
- Port_Binding.chassis (UUID) = Chassis.uuid
- Indicates which physical node hosts the pod

### Port_Binding ↔ Datapath_Binding

```cypher
(:PortBinding)-[:HAS_DATAPATH]->(:DatapathBinding)
```

**Matching Logic:**
- Port_Binding.datapath (UUID) = Datapath_Binding.uuid

### Chassis ↔ Node

```cypher
(:Chassis)-[:RUNS_ON]->(:Node)
```

**Matching Logic:**
- Chassis.hostname = Node.name (K8s node name)

### MAC_Binding ↔ Port_Binding

```cypher
(:MACBinding)-[:BINDS_TO]->(:PortBinding)
```

**Matching Logic:**
- MAC_Binding.logical_port = Port_Binding.logical_port

### MAC_Binding ↔ Datapath_Binding

```cypher
(:MACBinding)-[:IN_DATAPATH]->(:DatapathBinding)
```

**Matching Logic:**
- MAC_Binding.datapath (UUID) = Datapath_Binding.uuid

### Datapath_Binding ↔ Logical_Switch

```cypher
(:DatapathBinding)-[:BINDS]->(:LogicalSwitch)
```

**Matching Logic:**
- Datapath_Binding.external_ids contains `logical-switch=<ls-uuid>`

### Datapath_Binding ↔ Logical_Router

```cypher
(:DatapathBinding)-[:BINDS]->(:LogicalRouter)
```

**Matching Logic:**
- Datapath_Binding.external_ids contains `logical-router=<lr-uuid>`

## Complete Relationship Chain

**Pod → Physical Node:**
```cypher
(:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)
      <-[:BINDS]-(:PortBinding)
      -[:ON_CHASSIS]->(:Chassis)
      -[:RUNS_ON]->(:Node)
```

**Query Example:**
```cypher
MATCH path = (p:Pod {name: 'nginx-abc123'})-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
             <-[:BINDS]-(pb:PortBinding)
             -[:ON_CHASSIS]->(ch:Chassis)
             -[:RUNS_ON]->(n:Node)
RETURN p.name, lsp.name, ch.name, n.name
```

## Data Model

### Node Properties

All complex properties (arrays, dicts) are stored as JSON strings:

```cypher
encaps: '["enc1-uuid", "enc2-uuid"]'
mac: '["0a:58:0a:80:00:2d 10.128.0.45"]'
external_ids: '{"logical-switch": "uuid..."}'
```

### Tunnel Keys

Tunnel keys are integer values used for VXLAN/Geneve encapsulation:

```cypher
tunnel_key: 1  // Integer, not string
```

## Error Handling

### Graceful Degradation

- **Missing files**: Continue with available files, log warning
- **Malformed records**: Skip record, log error, increment error counter
- **Missing UUID**: Skip record (UUID required)
- **Missing logical_port** (Port_Binding): Skip record, log warning

### UUID Collision Detection

Same as NBDB extractor - prevents duplicate UUIDs across resource types.

## Performance

Typical extraction times (single-threaded):

| Cluster Size | Port Bindings | Chassis | Datapaths | Time |
|--------------|---------------|---------|-----------|------|
| Small (10 nodes) | ~100 | 10 | 12 | ~2s |
| Medium (50 nodes) | ~500 | 50 | 52 | ~7s |
| Large (100 nodes) | ~1000 | 100 | 102 | ~15s |

## Limitations

### Current Version

1. **Basic UUID matching** - Uses UUID string contains checks
2. **No encap details** - Encap UUIDs not expanded (future: extract Encap table)
3. **Static snapshots only** - No temporal tracking of port migrations
4. **MAC_Binding volatility** - ARP cache is transient, may not be useful for offline analysis

### Must-Gather Requirements

- SBDB files must be from `ovn-sbctl list <table>` output
- UUIDs must match between NBDB and SBDB (same must-gather collection)
- Chassis hostnames must match K8s Node names

## Troubleshooting

### Issue: "No SBDB files found"

**Cause:** Must-gather doesn't have SBDB data or uses different directory structure

**Fix:** Use `--verbose` to see which patterns are being searched:
```bash
python3 extract_ovn_sbdb.py --input <path> --output out.cql --verbose
```

Check for SBDB files in `network_logs/ovn-kubernetes/`.

### Issue: "Port_Binding without logical_port"

**Cause:** SBDB output missing `logical_port` field

**Fix:** This is a warning. The extractor skips Port_Bindings without logical_port.

### Issue: "No cross-references created"

**Cause:** NBDB and SBDB extracted separately, UUIDs don't match

**Fix:** Extract NBDB and SBDB from the same must-gather. UUIDs must be consistent.

### Issue: "Chassis hostname doesn't match Node"

**Cause:** Chassis uses different hostname than K8s Node name

**Fix:** Check that `Chassis.hostname` field matches `Node.metadata.name`. In some clusters, they may differ (e.g., FQDN vs short hostname).

## Example Queries (Neo4j)

### Find which node a pod is running on

```cypher
MATCH (p:Pod {name: 'nginx-abc123', namespace: 'default'})
      -[:MAPPED_TO]->(lsp:LogicalSwitchPort)
      <-[:BINDS]-(pb:PortBinding)
      -[:ON_CHASSIS]->(ch:Chassis)
RETURN p.name, ch.name, ch.hostname
```

### List all pods on a specific chassis

```cypher
MATCH (ch:Chassis {name: 'worker-1'})
      <-[:ON_CHASSIS]-(pb:PortBinding)
      -[:BINDS]->(lsp:LogicalSwitchPort)
      <-[:MAPPED_TO]-(p:Pod)
RETURN p.name, p.namespace, p.podIP
```

### Find port bindings without chassis (unscheduled pods)

```cypher
MATCH (pb:PortBinding)
WHERE pb.chassis = ''
MATCH (lsp:LogicalSwitchPort {name: pb.logical_port})
OPTIONAL MATCH (p:Pod)-[:MAPPED_TO]->(lsp)
RETURN pb.logical_port, p.name, p.namespace
```

### Trace datapath for a pod

```cypher
MATCH (p:Pod {name: 'nginx-abc123'})
      -[:MAPPED_TO]->(lsp:LogicalSwitchPort)
      <-[:BINDS]-(pb:PortBinding)
      -[:HAS_DATAPATH]->(dp:DatapathBinding)
      -[:BINDS]->(ls:LogicalSwitch)
RETURN p.name, lsp.name, pb.tunnel_key, dp.tunnel_key, ls.name
```

### Find MAC bindings for a logical port

```cypher
MATCH (pb:PortBinding {logical_port: 'rtos-worker-1'})
      <-[:BINDS_TO]-(mb:MACBinding)
RETURN mb.mac, mb.ip, mb.datapath
```

## Integration with NBDB

**NBDB provides:** Logical configuration (what should exist)
**SBDB provides:** Physical realization (where it actually exists)

**Combined Queries:**

### Find logical and physical state for a pod

```cypher
MATCH (p:Pod {name: 'nginx-abc123'})
      -[:MAPPED_TO]->(lsp:LogicalSwitchPort)  // NBDB
      <-[:BINDS]-(pb:PortBinding)              // SBDB
      -[:ON_CHASSIS]->(ch:Chassis)             // SBDB
MATCH (lsp)-[:ATTACHED_TO]->(ls:LogicalSwitch)  // NBDB
RETURN p.name AS pod,
       lsp.name AS logical_port,
       ls.name AS logical_switch,
       ch.name AS physical_chassis
```

### Debug: Logical ports without physical bindings

```cypher
MATCH (lsp:LogicalSwitchPort)
WHERE NOT (lsp)<-[:BINDS]-(:PortBinding)
OPTIONAL MATCH (p:Pod)-[:MAPPED_TO]->(lsp)
RETURN lsp.name, p.name, p.phase
```

## See Also

- **K8s Resources Extractor** - `extract_k8s_resources.py` (Week 1-2)
- **OVN NBDB Extractor** - `extract_ovn_nbdb.py` (Week 3-4)
- **Must-Gather Parser** - `../loader/parse_must_gather.py` (Week 6)
- **Test Suite** - `../tests/test_ovn_sbdb_extractor.py`

## References

- **OVN SBDB Schema**: https://www.ovn.org/support/dist-docs/ovn-sb.5.html
- **Neo4j Cypher Manual**: https://neo4j.com/docs/cypher-manual/current/
- **Implementation Plan**: `../RUNTIME_KG_IMPLEMENTATION_PLAN.md`
