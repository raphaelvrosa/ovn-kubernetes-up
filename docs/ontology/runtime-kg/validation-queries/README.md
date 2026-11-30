# Validation Query Library

Automated validation queries for OVN-Kubernetes knowledge graph.

## Structure

```
validation-queries/
├── invariants/          # Cluster state invariants that must hold
├── resource-leaks/      # Detection of orphaned or stale resources
├── security/            # Security policy violations
├── performance/         # Performance degradation indicators
└── compliance/          # Policy compliance checks
```

## Query Metadata Schema

Each query is accompanied by a JSON metadata file:

```json
{
  "query_id": "orphaned-lsps",
  "category": "invariants",
  "severity": "medium",
  "auto_fix": true,
  "fix_command": "ovn-nbctl lsp-del ${lsp_name}",
  "grace_period_seconds": 300,
  "description": "Detect Logical Switch Ports not linked to any pod",
  "cypher_file": "orphaned-lsps.cypher",
  "validation_tier": 3,
  "enabled": true
}
```

### Metadata Fields

- **query_id**: Unique identifier (kebab-case)
- **category**: One of: invariants, resource-leaks, security, performance, compliance
- **severity**: low, medium, high, critical
- **auto_fix**: true if automated fix is safe
- **fix_command**: Shell command to fix violation (template variables: ${var_name})
- **grace_period_seconds**: Wait time before auto-fix (0 = immediate)
- **description**: Human-readable description
- **cypher_file**: Relative path to .cypher file
- **validation_tier**: 1 (preventive), 2 (reactive), 3 (continuous)
- **enabled**: true to run this query

## Validation Tiers

Per proposal Section 5.1 (Approach D: Hybrid Validation Tiers):

**Tier 1 - Preventive** (Admission Webhook):
- Validate new resources before creation
- Block critical violations (IP conflicts, security gaps)
- Latency: <100ms

**Tier 2 - Reactive** (CronJob every 5 minutes):
- Detect slow drifts (orphaned resources, config drift)
- Alert but don't auto-fix
- Latency: <5 minutes

**Tier 3 - Continuous** (Real-time with auto-remediation):
- Monitor high-churn resources (pods, flows)
- Auto-fix safe violations (orphaned LSPs, NAT rules)
- Latency: <30 seconds

## Usage

### Execute Single Query
```bash
python3 ../validation_engine.py \
  --query validation-queries/invariants/orphaned-lsps.json
```

### Execute All Queries in Category
```bash
python3 ../validation_engine.py \
  --category invariants
```

### Execute by Tier
```bash
python3 ../validation_engine.py \
  --tier 2
```

### Dry-Run Mode (No Auto-Fix)
```bash
python3 ../validation_engine.py \
  --category invariants \
  --dry-run
```

## Query Development

### Creating a New Query

1. Write Cypher query:
```cypher
// File: invariants/orphaned-lsps.cypher
MATCH (lsp:LogicalSwitchPort)
WHERE NOT EXISTS((lsp)<-[:MAPPEDTO]-(:Pod))
  AND NOT EXISTS((lsp)-[:PEERPORT]->(:LogicalRouterPort))
  AND lsp.portType <> "localnet"
RETURN lsp.uuid AS lsp_uuid,
       lsp.name AS lsp_name,
       lsp.discoveredOnNode AS node
```

2. Create metadata file:
```json
{
  "query_id": "orphaned-lsps",
  "category": "invariants",
  "severity": "medium",
  "auto_fix": true,
  "fix_command": "kubectl exec -n ovn-kubernetes ovnkube-node-${node} -c nb-ovsdb -- ovn-nbctl lsp-del ${lsp_name}",
  "grace_period_seconds": 300,
  "description": "Detect LSPs not linked to pods or router ports",
  "cypher_file": "orphaned-lsps.cypher",
  "validation_tier": 3,
  "enabled": true
}
```

3. Test query:
```bash
cypher-shell -u neo4j -p ovnkubernetes < invariants/orphaned-lsps.cypher
```

4. Test auto-fix (dry-run first):
```bash
python3 ../validation_engine.py \
  --query invariants/orphaned-lsps.json \
  --dry-run
```

## Available Queries

### Invariants
- `orphaned-lsps.cypher` - LSPs not linked to pods or routers

### Resource Leaks
- (To be implemented)

### Security
- (To be implemented)

### Performance
- (To be implemented)

### Compliance
- (To be implemented)

## Safety Guidelines

**Auto-Fix Safety Rules**:
1. **Grace period**: Always set grace_period_seconds for deletions (recommended: 300s)
2. **Dry-run first**: Test new queries with --dry-run before enabling auto-fix
3. **Rate limiting**: ValidationEngine limits auto-fixes to 10/minute
4. **Audit log**: All auto-fixes logged to validation_audit.log
5. **Rollback**: Track deleted resources for 24 hours for recovery

**High-Risk Operations** (require manual approval):
- Deleting ACLs (security impact)
- Deleting NAT rules (connectivity impact)
- Deleting routes (routing impact)
- Force-pushing to git (data loss)

## Monitoring

ValidationEngine exports metrics to Prometheus:
- `ovn_kg_validation_queries_total` - Total queries executed
- `ovn_kg_validation_violations_total` - Total violations detected
- `ovn_kg_validation_autofixes_total` - Total auto-fixes applied
- `ovn_kg_validation_errors_total` - Total validation errors

## References

- Proposal: `RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md` Section 4 (Use Cases)
- Proposal: `RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md` Section 5.1 (Validation Approaches)
- Validation Engine: `../validation_engine.py`
