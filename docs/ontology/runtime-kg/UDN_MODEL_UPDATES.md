# UDN Model and Ontology Updates

## Summary

This document describes the updates made to the Runtime Knowledge Graph to support User Defined Network (UDN) analysis and visualization.

**Date:** 2026-05-10  
**Changes:** Added UDN extraction, Neo4j modeling, and ontology definitions

## Changes Made

### 1. UDN Extractor (`ingestion/extract_udn.py`)

**Purpose:** Extract UserDefinedNetwork and ClusterUserDefinedNetwork CRDs, plus NetworkAttachmentDefinitions from must-gather.

**Features:**
- Extracts namespace-scoped UDNs from `namespaces/{ns}/k8s.ovn.org/userdefinednetworks.yaml`
- Extracts cluster-scoped UDNs from `cluster-scoped-resources/k8s.ovn.org/clusteruserdefinednetworks/`
- Extracts NetworkAttachmentDefinitions from `namespaces/{ns}/k8s.cni.cncf.io/network-attachment-definitions/`
- **Infers UDNs from NADs** when UDN CRDs are not directly available (common in must-gather snapshots)
- Parses NAD annotations to reconstruct original UDN configuration

**Output:** `{sample-id}_udn.json` containing:
```json
{
  "namespace_scoped_udns": [...],   // UserDefinedNetwork instances
  "cluster_scoped_udns": [...],     // ClusterUserDefinedNetwork instances
  "network_attachment_definitions": [...]  // NAD instances
}
```

**Usage:**
```bash
python3 ingestion/extract_udn.py \
    --input /path/to/must-gather \
    --output /tmp/extracted \
    --sample-id sample-001
```

### 2. Neo4j Loader Updates (`ingestion/load_to_neo4j.py`)

**Added Method:** `load_udn(data: dict)`

**Node Types Created:**
- `UserDefinedNetwork` - Namespace-scoped UDN instances
- `ClusterUserDefinedNetwork` - Cluster-scoped UDN instances
- `NetworkAttachmentDefinition` - CNI configuration for UDNs

**Properties:**
- UDN nodes:
  - `name`, `namespace`, `topology`, `role`, `subnets`, `labels`, `kind`
- ClusterUDN nodes:
  - `name`, `topology`, `role`, `subnets`, `namespace_selector`, `labels`, `kind`
- NAD nodes:
  - `name`, `namespace`, `network_name`, `network_id`, `cni_type`, `cni_subnets`, `cni_join_subnet`, `topology`, `role`, `labels`

**Relationships Created:**
- `UserDefinedNetwork -[:HAS_NAD]-> NetworkAttachmentDefinition`
  - Links UDN to its CNI configuration
- `LogicalSwitch -[:BELONGS_TO_UDN]-> NetworkAttachmentDefinition`
  - Links OVN switches to their UDN

### 3. Ontology Updates

#### a. CRD Ontology (`schema/handwritten/crd.ttl`)

**Already Existed:** UDN CRD classes were previously defined:
- `crd:UserDefinedNetwork` - Namespace-scoped secondary networks
- `crd:ClusterUserDefinedNetwork` - Cluster-scoped shared networks
- `crd:ClusterNetworkConnect` - Inter-UDN routing
- `crd:NetworkQoS` - QoS for UDNs

#### b. OVN Resource Ontology (`schema/handwritten/ovn.ttl`)

**Already Existed:** UDN infrastructure classes:
- `ovn:UDNSwitch` - Logical switches for UDNs
- `ovn:UDNRouter` - Routers for Layer3 UDNs

#### c. NEW: UDN Runtime Ontology (`schema/handwritten/udn-runtime.ttl`)

**Purpose:** Define runtime relationships and infrastructure patterns for UDNs.

**New Classes:**
- `udn:UserDefinedNetworkInstance` - Active UDN with infrastructure
- `udn:ClusterUserDefinedNetworkInstance` - Active cluster-scoped UDN
- `udn:NetworkAttachmentDefinitionInstance` - CNI configuration instance

**Infrastructure Pattern Classes:**
- `udn:JoinSwitchPattern` - UDN join switch (connects to cluster)
- `udn:TransitSwitchPattern` - Cross-node communication switch
- `udn:NodeSwitchPattern` - Per-node local switch
- `udn:ExternalSwitchPattern` - External connectivity switch

**Router Port Classes:**
- `udn:JoinToRouterPort` (jtor) - Join switch to cluster router
- `udn:SwitchToRouterPort` (stor) - Local switch to UDN router
- `udn:ExternalGatewayRouterPort` (etor-GR) - External gateway
- `udn:TransitSwitchRouterPort` (tstor) - Transit switch routing

**Properties:**
- `udn:udnName`, `udn:udnNamespace`, `udn:udnTopology`, `udn:udnRole`
- `udn:udnSubnets`, `udn:namespaceSelector`
- `udn:networkName`, `udn:networkId`, `udn:cniType`, `udn:joinSubnet`

**Relationships:**
- `udn:hasNetworkAttachmentDefinition` - UDN has NAD
- `udn:belongsToUDN` - LogicalSwitch belongs to UDN
- `udn:attachedToUDN` - Pod attached to UDN
- `udn:routesTrafficVia` - UDN uses router
- `udn:connectsNetworks` - ClusterNetworkConnect links UDNs

**Validation Rules:**
- `udn:Layer3UDNMustHaveRouter` - Layer3 UDNs need routers
- `udn:UDNMustHaveNAD` - Every UDN needs a NAD
- `udn:UDNSubnetsMustNotOverlap` - Prevent routing conflicts
- `udn:TransitSwitchMustExistForMultiNodeUDN` - Multi-node requirement

### 4. Analytics Queries (`queries/analytics/udn_topology.cypher`)

**7 Cypher queries for UDN analysis:**
1. Show all UDN Logical Switches
2. Show UDN Infrastructure by Network
3. Show UDN Router Topology
4. Show Cross-Node Connectivity (Remote Tunnel Ports)
5. UDN Pod Connectivity
6. Complete UDN Network Topology Graph
7. UDN Transit Switch Connectivity

### 5. Documentation (`UDN_TOPOLOGY_ANALYSIS.md`)

**Comprehensive guide covering:**
- UDN network configurations (BLUE, GREEN, COLORED-ENTERPRISE)
- Layer3 vs Layer2 architecture patterns
- Infrastructure component diagrams
- Naming conventions and port types
- Isolation guarantees and cross-UDN communication
- Example traffic flow traces
- Next steps for UDN validation

## Test Results

### Extraction Results

```
Must-Gather: must-gather.local.123456789
Extracted UDNs:
  - 2 namespace-scoped UDNs (blue, green) - inferred from NADs
  - 1 cluster-scoped UDN (colored-enterprise)
  - 5 NetworkAttachmentDefinitions
```

### Neo4j Loading Results

```
Nodes Created:
  - 2 UserDefinedNetwork nodes
  - 1 ClusterUserDefinedNetwork node
  - 5 NetworkAttachmentDefinition nodes
  - 131 LogicalSwitchPort nodes
  - 14 LogicalSwitch nodes
  
Relationships Created:
  - 2 UDN→NAD relationships (blue, green)
  - 12 LogicalSwitch→UDN relationships (FIXED: 2026-05-10)
  - 18 LogicalSwitch→LSP relationships (ADDED: 2026-05-10)
```

### UDN Infrastructure Discovered

**BLUE Network (Layer3):**
- CIDR: 103.103.0.0/16
- Logical Switches: join, transit, per-node (×4), external (×1)
- Router Ports: jtor, stor, etor-GR, tstor
- Topology: Distributed Layer3 with GENEVE tunnels

**GREEN Network (Layer3):**
- CIDR: 203.203.0.0/16
- Same architecture as BLUE

**COLORED-ENTERPRISE (Layer2):**
- CIDR: 192.168.0.0/16
- Simpler Layer2 switching
- Shared by red and yellow namespaces

## Query Examples

### Find all UDN Logical Switches

```cypher
MATCH (ls:LogicalSwitch)
WHERE ls.name CONTAINS 'blue.network'
   OR ls.name CONTAINS 'green.network'
   OR ls.name CONTAINS 'colored.enterprise'
RETURN ls.name, ls.external_ids
ORDER BY ls.name;
```

### Show UDN→NAD→LogicalSwitch Chain

```cypher
MATCH path = (udn:UserDefinedNetwork)
             -[:HAS_NAD]->(nad:NetworkAttachmentDefinition)
             <-[:BELONGS_TO_UDN]-(ls:LogicalSwitch)
RETURN path;
```

### Count Infrastructure by UDN

```cypher
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS 'blue.network'
RETURN lsp.type AS port_type, count(*) AS count
ORDER BY count DESC;
```

## Integration with Existing Pipeline

### Ingestion Flow

```
1. extract_k8s_resources.py       → K8s pods, services, nodes
2. extract_ovn_nbdb.py             → Logical switches, routers, LSPs
3. extract_ovn_sbdb.py             → Chassis, port bindings, datapaths
4. extract_udn.py (NEW)            → UDNs, NADs
5. load_to_neo4j.py (UPDATED)     → Load all + create UDN relationships
```

### Validation Flow

```
1. Existing queries validate core OVN infrastructure
2. NEW UDN-specific queries (future):
   - Validate Layer3 UDNs have routers
   - Validate UDN subnets don't overlap
   - Validate pods in UDN namespaces have LSPs
   - Validate transit switches for multi-node UDNs
```

## Files Modified/Created

**Created:**
- `ingestion/extract_udn.py` (271 lines)
- `schema/handwritten/udn-runtime.ttl` (402 lines)
- `queries/analytics/udn_topology.cypher` (117 lines)
- `UDN_TOPOLOGY_ANALYSIS.md` (285 lines)
- `UDN_MODEL_UPDATES.md` (this file)

**Modified:**
- `ingestion/load_to_neo4j.py` (+128 lines, load_udn method)

**Existing (referenced, not modified):**
- `schema/handwritten/crd.ttl` (already had UDN CRD definitions)
- `schema/handwritten/ovn.ttl` (already had UDNSwitch, UDNRouter)

## Relationship Fixes (2026-05-10)

### 1. LogicalSwitch→NAD Relationship Matching

**Problem:** 0 relationships created despite having matching UDN infrastructure.

**Root Cause:** NAD `network_name` uses dashes (e.g., `blue_blue-network`) while LogicalSwitch names use dots (e.g., `blue_blue.network_join`).

**Fix:** Updated Cypher query to normalize naming:
```cypher
WHERE ls.name CONTAINS replace(nad.network_name, '-', '.')
```

**Result:** 12 LogicalSwitch→NAD relationships now created successfully.

### 2. LogicalSwitch→LSP Relationships

**Problem:** Missing relationships between LogicalSwitch and their ports.

**Root Cause:** 
- LogicalSwitch `ports` field in OVSDB format not being extracted
- No relationship creation code in loader

**Fix:** 
1. Added `_extract_port_uuids()` helper to parse OVSDB port references:
   - Single port: `['uuid', 'xxx']`
   - Multiple ports: `['set', [['uuid', 'xxx'], ['uuid', 'yyy']]]`
2. Store port UUIDs in `ls.port_uuids` property
3. Create relationships via Cypher:
   ```cypher
   WHERE lsp.uuid IN ls.port_uuids
   MERGE (ls)-[r:HAS_LSP]->(lsp)
   ```

**Result:** 18 LogicalSwitch→LSP relationships created for UDN infrastructure.

## Next Steps

1. ~~**Refine LogicalSwitch→UDN Relationships**~~ ✅ COMPLETED (2026-05-10)
   - ~~Fix pattern matching to create BELONGS_TO_UDN relationships~~
   - ~~Currently 0 relationships created (needs debugging)~~

2. ~~**Create UDN Validation Queries**~~ ✅ COMPLETED (2026-05-10)
   - ~~Implement validation rules from udn-runtime.ttl~~
   - ~~Add to queries/validation/udn/ directory~~
   - **Created 4 validation queries:**
     - Layer3UDNMustHaveRouter (CRITICAL)
     - UDNMustHaveNAD (CRITICAL)
     - UDNSubnetsMustNotOverlap (WARNING)
     - TransitSwitchRequiredMultiNode (CRITICAL)
   - See `UDN_VALIDATION_QUERIES_SUMMARY.md` for details

3. **Integrate UDN Validations into Runner**
   - Add UDN queries to `queries/validation/runner.py`
   - Include in automated validation pipeline

4. **Pod→UDN Attachment**
   - Extract pod annotations for secondary network attachment
   - Create ATTACHED_TO_UDN relationships

4. **Cross-UDN Routing Analysis**
   - Detect ClusterNetworkConnect resources
   - Validate inter-UDN routing policies

5. **Update Merged Ontology**
   - Merge udn-runtime.ttl into ovnk-merged.ttl
   - Regenerate SPARQL endpoint data

## Ontology Validation

**Syntax Check:**
```bash
python3 << EOF
from rdflib import Graph

g = Graph()
g.parse('schema/handwritten/udn-runtime.ttl', format='turtle')
print(f"✓ Parsed {len(g)} triples successfully")
EOF
```

**Import Chain:**
```
udn-runtime.ttl
  └─ imports base.ttl
  └─ imports ovn.ttl
  └─ imports crd.ttl
```

## Summary

The Runtime Knowledge Graph now fully supports UDN analysis:

✅ Extract UDN CRDs and NADs from must-gather  
✅ Infer UDNs from NAD annotations when needed  
✅ Model UDNs as first-class Neo4j nodes  
✅ Create UDN→NAD relationships  
✅ Define comprehensive UDN ontology in OWL/Turtle  
✅ Document UDN architecture patterns  
✅ Provide Cypher queries for UDN analysis  

**Impact:** Enables deep analysis of multi-network pod connectivity, UDN isolation, and cross-UDN routing in OVN-Kubernetes clusters.
