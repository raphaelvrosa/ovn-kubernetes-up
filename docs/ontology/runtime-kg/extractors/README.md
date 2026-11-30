# Kubernetes Resources Extractor

Extract Kubernetes resources from must-gather dumps and generate Neo4j Cypher statements.

## Overview

`extract_k8s_resources.py` parses Kubernetes resource YAML files from must-gather directories and generates Neo4j Cypher CREATE statements for loading into a runtime knowledge graph.

## Supported Resources

### Namespaced Resources

1. **Pods** - Container runtime state
   - Properties: name, namespace, podIP, hostIP, nodeName, phase, labels, annotations, containerNames, containerImages
   - Relationship: `(Pod)-[:IN_NAMESPACE]->(Namespace)`

2. **Services** - Service discovery and load balancing
   - Properties: name, namespace, type, clusterIP, selector, ports
   - Relationship: `(Service)-[:IN_NAMESPACE]->(Namespace)`

3. **NetworkPolicies** - Ingress/egress traffic rules
   - Properties: name, namespace, podSelector, policyTypes, ingress, egress
   - Relationship: `(NetworkPolicy)-[:IN_NAMESPACE]->(Namespace)`

4. **EgressFirewalls** - Namespace-level egress filtering
   - Properties: name, namespace, egressRules
   - Relationship: `(EgressFirewall)-[:IN_NAMESPACE]->(Namespace)`

5. **EgressServices** - Egress IP assignment via LoadBalancer
   - Properties: name, namespace, sourceIPBy, nodeSelector, host
   - Relationship: `(EgressService)-[:IN_NAMESPACE]->(Namespace)`

### Cluster-Scoped Resources

6. **Namespaces** - Namespace definitions
   - Properties: name, labels, annotations

7. **EgressIPs** - Cluster-wide egress IP assignments
   - Properties: name, egressIPs, namespaceSelector, podSelector, statusItems

8. **AdminNetworkPolicies** - Cluster-wide network policies
   - Properties: name, priority, subject, ingress, egress

## Usage

### Basic Usage

```bash
python3 extract_k8s_resources.py \
  --input /path/to/must-gather.local.123456789/ \
  --output k8s_resources.cql
```

### With Verbose Logging

```bash
python3 extract_k8s_resources.py \
  --input /path/to/must-gather.local.123456789/ \
  --output k8s_resources.cql \
  --verbose
```

### Load Output into Neo4j

```bash
# Using cypher-shell
cypher-shell -u neo4j -p password < k8s_resources.cql

# Using Docker/Podman
docker exec -i neo4j cypher-shell -u neo4j -p password < k8s_resources.cql

# Using neo4j Python driver (see ../loader/load_to_neo4j.py)
python3 ../loader/load_to_neo4j.py --input k8s_resources.cql
```

## Must-Gather Directory Structure

Expected must-gather directory layout:

```
must-gather.local.123456789/
├── namespaces/
│   ├── <namespace>/
│   │   ├── core/
│   │   │   ├── pods/
│   │   │   │   ├── <pod-name>.yaml
│   │   │   │   └── ...
│   │   │   ├── services/
│   │   │   │   ├── <service-name>.yaml
│   │   │   │   └── ...
│   │   │   └── namespace.yaml
│   │   ├── networking.k8s.io/
│   │   │   └── networkpolicies/
│   │   │       ├── <policy-name>.yaml
│   │   │       └── ...
│   │   └── k8s.ovn.org/
│   │       ├── egressfirewalls/
│   │       │   └── <firewall-name>.yaml
│   │       └── egressservices/
│   │           └── <service-name>.yaml
│   └── ...
└── cluster-scoped-resources/
    ├── k8s.ovn.org/
    │   └── egressips/
    │       ├── <egressip-name>.yaml
    │       └── ...
    └── policy.networking.k8s.io/
        └── adminnetworkpolicies/
            └── <anp-name>.yaml
```

## Output Format

The extractor generates Cypher statements in this order:

1. **Namespace nodes** - Created first (referenced by other resources)
2. **Pod nodes** + `IN_NAMESPACE` relationships
3. **Service nodes** + `IN_NAMESPACE` relationships
4. **NetworkPolicy nodes** + `IN_NAMESPACE` relationships
5. **EgressIP nodes** (cluster-scoped, no relationships)
6. **EgressFirewall nodes** + `IN_NAMESPACE` relationships
7. **EgressService nodes** + `IN_NAMESPACE` relationships
8. **AdminNetworkPolicy nodes** (cluster-scoped, no relationships)

### Example Output

```cypher
// Namespace
CREATE (ns:Namespace {
  name: 'default',
  labels: '{"kubernetes.io/metadata.name": "default"}',
  annotations: '{}'
});

// Pod
CREATE (p:Pod {
  name: 'nginx-abc123',
  namespace: 'default',
  podIP: '10.128.0.45',
  hostIP: '192.168.1.10',
  nodeName: 'worker-1',
  phase: 'Running',
  labels: '{"app": "web"}',
  annotations: '{"k8s.ovn.org/pod-networks": "{...}"}',
  containerNames: '["nginx"]',
  containerImages: '["nginx:1.21"]'
});

MATCH (p:Pod {name: 'nginx-abc123', namespace: 'default'})
MATCH (ns:Namespace {name: 'default'})
CREATE (p)-[:IN_NAMESPACE]->(ns);

// Service
CREATE (s:Service {
  name: 'web-service',
  namespace: 'default',
  type: 'ClusterIP',
  clusterIP: '10.96.0.100',
  selector: '{"app": "web"}',
  ports: '[{"name": "http", "port": 80, "targetPort": 8080}]'
});

MATCH (s:Service {name: 'web-service', namespace: 'default'})
MATCH (ns:Namespace {name: 'default'})
CREATE (s)-[:IN_NAMESPACE]->(ns);
```

## Data Model

### Node Properties

All complex properties (labels, annotations, selectors, ports) are stored as JSON strings to preserve structure.

**Example:**
```cypher
labels: '{"app": "web", "tier": "frontend"}'
ports: '[{"name": "http", "port": 80}]'
```

To query JSON properties in Neo4j:
```cypher
// Find pods with label app=web
MATCH (p:Pod)
WHERE p.labels CONTAINS '"app": "web"'
RETURN p.name
```

### Relationship Patterns

```cypher
// Pod to Namespace
(:Pod)-[:IN_NAMESPACE]->(:Namespace)

// Service to Namespace
(:Service)-[:IN_NAMESPACE]->(:Namespace)

// NetworkPolicy to Namespace
(:NetworkPolicy)-[:IN_NAMESPACE]->(:Namespace)
```

## Error Handling

### Graceful Degradation

The extractor continues processing even if individual resources fail:

- **Malformed YAML** - Log error, increment error counter, continue
- **Missing required fields** - Log warning, skip resource, continue
- **File not found** - Log debug message, continue

### Statistics Reporting

At the end of extraction:

```
============================================================
Extraction Statistics:
  Pods: 152
  Services: 48
  Namespaces: 12
  Networkpolicies: 23
  Egressips: 3
  Egressfirewalls: 2
  Egressservices: 1
  Adminnetworkpolicies: 1
  Errors: 0
============================================================
```

## String Escaping

The extractor properly escapes strings for Cypher:

| Input | Escaped Output |
|-------|----------------|
| `test'quote` | `test\\'quote` |
| `test"quote` | `test\\"quote` |
| `test\path` | `test\\\\path` |
| `line1\nline2` | `line1\\nline2` |

## Performance

Typical extraction times (single-threaded):

| Cluster Size | Pods | Namespaces | Time |
|--------------|------|------------|------|
| Small (10 nodes) | 50 | 5 | ~5s |
| Medium (50 nodes) | 200 | 20 | ~15s |
| Large (100 nodes) | 500 | 50 | ~45s |

## Limitations

### Current Version

1. **No Pod-to-Service matching** - Service selectors not evaluated (requires graph queries)
2. **No NetworkPolicy-to-Pod matching** - Policy selectors not evaluated
3. **Static snapshots only** - No temporal/event data
4. **Single-file output** - All Cypher in one file (future: split by resource type)

### Must-Gather Requirements

- Must-gather must be complete (namespaces, core resources present)
- YAML files must be valid Kubernetes manifests
- Directory structure must match expected layout

## Development

### Running Tests

```bash
cd ../tests
python3 -m pytest test_extractors.py -v
```

### Adding Support for New Resource Types

1. Add extraction method: `def extract_resource_type(self):`
2. Add glob pattern: `self._find_yaml_files("**/path/to/resources/*.yaml")`
3. Parse YAML and generate Cypher CREATE statement
4. Add statistics tracking: `self.stats['resource_type'] += 1`
5. Call from `extract_all()` in correct order
6. Add test fixture in `../tests/fixtures/`
7. Add test case in `../tests/test_extractors.py`

## Troubleshooting

### Issue: "No files found matching pattern"

**Cause:** Must-gather directory structure doesn't match expected layout

**Fix:** Use `--verbose` to see which patterns are being searched:
```bash
python3 extract_k8s_resources.py --input <path> --output out.cql --verbose
```

Check must-gather directory structure matches expected layout.

### Issue: "Error loading YAML file"

**Cause:** Malformed YAML or non-YAML file in resource directory

**Fix:** The extractor continues processing. Check logs for specific file path. Verify YAML syntax:
```bash
python3 -c "import yaml; yaml.safe_load(open('problem-file.yaml'))"
```

### Issue: "Resource without name"

**Cause:** Kubernetes resource missing `metadata.name` field

**Fix:** This is a warning, not an error. The extractor skips resources without names. Check YAML file for valid metadata.

### Issue: "Cypher syntax error when loading"

**Cause:** Special characters in string properties not escaped

**Fix:** This is a bug. Please report with sample YAML that causes the issue.

## See Also

- **OVN NBDB Extractor** - `../extractors/extract_ovn_nbdb.py` (Week 3-4)
- **OVN SBDB Extractor** - `../extractors/extract_ovn_sbdb.py` (Week 5)
- **Must-Gather Parser** - `../loader/parse_must_gather.py` (Week 6)
- **Neo4j Loader** - `../loader/load_to_neo4j.py` (Week 6)
- **Test Suite** - `../tests/test_extractors.py`

## References

- **Implementation Plan**: `../RUNTIME_KG_IMPLEMENTATION_PLAN.md`
- **Neo4j Cypher Manual**: https://neo4j.com/docs/cypher-manual/current/
- **Kubernetes API Reference**: https://kubernetes.io/docs/reference/kubernetes-api/
