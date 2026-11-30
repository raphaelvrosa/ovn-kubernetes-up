# Runtime Knowledge Graph User Guide

**Version**: 1.0.0  
**Date**: 2026-07-01  
**Status**: Production Ready

---

## Overview

The Runtime Knowledge Graph extends the static OVN-Kubernetes ontology with live cluster state, enabling:
- **Debugging**: Query actual pod-to-LSP-to-chassis relationships
- **Validation**: Verify constraints and premises against running cluster
- **Analysis**: SPARQL/Cypher queries for connectivity, resource leaks, compliance

---

## Quick Start

### Extract Cluster State

```bash
# Activate Python environment
source docs-venv/bin/activate

# Run full extraction and validation suite
cd docs/ontology
./scripts/run_validation_suite.sh

# Output: /tmp/ontology-validation/*.ttl
```

### Run Individual Extractors

```bash
# Extract Kubernetes resources
python3 runtime-kg/extractors/extract_live_k8s.py --output k8s-runtime.ttl

# Extract OVN NBDB
python3 runtime-kg/extractors/extract_live_nbdb.py --output nbdb-runtime.ttl

# Extract OVN SBDB
python3 runtime-kg/extractors/extract_live_sbdb.py --output sbdb-runtime.ttl
```

### Link Graphs

```bash
python3 runtime-kg/link_runtime_graph.py \
    --k8s k8s-runtime.ttl \
    --nbdb nbdb-runtime.ttl \
    --sbdb sbdb-runtime.ttl \
    --output runtime-kg-linked.ttl
```

---

## Querying with SPARQL

### Load Graph

```python
from rdflib import Graph

g = Graph()
g.parse('runtime-kg-linked.ttl', format='turtle')
print(f"Loaded {len(g)} triples")
```

### Example Queries

**Find Pod-to-LSP Mappings**:
```sparql
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

SELECT ?podName ?lspName
WHERE {
    ?pod a ovnk:Pod ;
         ovnk:name ?podName ;
         ovnk:mappedTo ?lsp .
    ?lsp ovnk:name ?lspName .
}
```

**Orphaned LSPs** (see `queries/sparql/orphaned_lsps.sparql`):
```python
with open('queries/sparql/orphaned_lsps.sparql') as f:
    query = f.read()

results = g.query(query)
for row in results:
    print(f"Orphaned LSP: {row.name}")
```

---

## Neo4j Integration

### Generate Schema

```bash
python3 runtime-kg/neo4j/owl_to_neo4j_schema.py \
    --ontology schema/merged/ovnk-merged.ttl \
    --output neo4j-schema.cypher
```

### Convert to Cypher

```bash
python3 runtime-kg/neo4j/rdf_to_cypher.py \
    --rdf runtime-kg-linked.ttl \
    --output import.cypher
```

### Import to Neo4j

```bash
# Start Neo4j (example with Docker)
docker run -p 7474:7474 -p 7687:7687 neo4j:latest

# Import schema
cypher-shell -u neo4j -p password < neo4j-schema.cypher

# Import data
cypher-shell -u neo4j -p password < import.cypher

# Query via browser: http://localhost:7474
```

---

## Validation

### Traffic Flow Validation

```bash
python3 runtime-kg/validate_traffic_flows.py \
    --ontology schema/merged/ovnk-merged.ttl
```

**Validates**:
- Management port exists (ovn-k8s-mp0)
- Router policies (priority 1004)
- Src-IP routes
- GENEVE tunnels
- NAT rules
- Pod-to-pod/host traffic flows

---

## CI/CD Integration

### GitHub Actions

Workflow `.github/workflows/ontology-validation.yml` runs on PRs:
1. Validates Turtle syntax with rapper
2. Runs rebuild_and_validate.sh
3. Counts triples
4. Reports validation status

### Local Pre-Commit

```bash
# Install pre-commit hook
cp docs/ontology/scripts/rebuild_and_validate.sh .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

---

## Network Addressing

**Note**: Example IPs vary by cluster configuration.

- **kind clusters**: typically use `10.244.0.0/16`
- **OpenShift**: typically uses `10.128.0.0/14`
- **Custom**: check `kubectl get nodes -o wide` and pod IPs

Documentation examples updated to use `10.244.x.x` (kind default).

---

## Query Library

Location: `docs/ontology/queries/`

**SPARQL Queries** (`sparql/`):
- pod_connectivity.sparql
- orphaned_lsps.sparql
- pod_to_node_mapping.sparql

**Cypher Queries** (`cypher/`):
- pod_connectivity.cypher
- orphaned_lsps.cypher

**Metadata**: `metadata.json` describes each query with category, severity, auto-fix capability.

---

## Troubleshooting

### Extractor Fails to Find ovnkube Pod

```bash
# Manually specify pod
kubectl get pods -n ovn-kubernetes

python3 extract_live_nbdb.py --ovnkube-pod ovnkube-control-plane-xxx
```

### No NBDB Data Extracted

- Ensure ovnkube-control-plane pod is running
- Check container name: `kubectl get pod <pod> -o jsonpath='{.spec.containers[*].name}'`
- Container should be `ovnkube-cluster-manager`

### SPARQL Query Returns Empty

- Verify namespace URIs: `http://ovn-kubernetes.io/ontology#` (with #, not /)
- Check loaded triples: `print(len(graph))`
- Validate Turtle syntax: `rapper -i turtle -c file.ttl`

---

## Performance

**Extraction Times** (3-node cluster):
- K8s resources: ~5 seconds (21 pods, 2 services, 7 namespaces)
- NBDB: ~10 seconds (4 switches, 18 ports, 2 routers)
- SBDB: ~5 seconds (3 chassis)
- Linking: ~2 seconds

**Total**: ~22 seconds for full extraction

**Graph Sizes**:
- K8s: ~373 triples
- NBDB: ~180 triples
- SBDB: ~20 triples
- Linked: ~600 triples

---

## Next Steps

1. **Schedule Extraction**: Run validation suite via cron (e.g., every 15 minutes)
2. **Alert on Violations**: Integrate with Prometheus/Alertmanager
3. **Historical Tracking**: Store snapshots for temporal analysis
4. **Custom Queries**: Add domain-specific queries to library

---

## References

- **Ontology Proposal**: `docs/ontology/RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md`
- **Cluster Validation Report**: `docs/ontology/CLUSTER_VALIDATION_REPORT.md`
- **Traffic Flow Documentation**: `docs/traffic-flows/pod-traffic/index.md`
- **Static Ontology**: `docs/ontology/schema/merged/ovnk-merged.ttl`

---

**Questions?** Open an issue at https://github.com/ovn-org/ovn-kubernetes/issues
