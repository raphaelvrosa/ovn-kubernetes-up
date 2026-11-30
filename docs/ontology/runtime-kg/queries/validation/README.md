# OVN-Kubernetes Validation Queries

**Phase**: Phase 2 - Automated Validation  
**Week**: Week 10  
**Status**: Complete Library (15 queries)

---

## Overview

This directory contains validation queries that check OVN-Kubernetes cluster state for invariant violations, consistency issues, and configuration errors.

---

## Query Categories

### Invariant Validations (Week 9: 5 queries)
Checks that should always be true:
- **orphaned_lsps_validation**: LSPs without matching Pods (UC7)
  - Severity: WARNING, Threshold: 5
  - Detects stale switch ports not cleaned up after pod deletion
- **orphaned_pods_validation**: Pods without LSPs (networking failure)
  - Severity: CRITICAL, Threshold: 0
  - Detects pods with no network connectivity
- **duplicate_ips_validation**: Multiple Pods with same IP
  - Severity: CRITICAL, Threshold: 0
  - Detects IP address conflicts that cause traffic misdirection
- **missing_nat_rules_validation**: Pods requiring SNAT but missing NAT rules (UC9)
  - Severity: WARNING, Threshold: 0
  - Detects EgressIP namespace pods without proper SNAT configuration
- **acl_policy_mismatch_validation**: NetworkPolicies without ACLs (UC8)
  - Severity: CRITICAL, Threshold: 0
  - Detects network policies not enforced in OVN

### Consistency Validations (Week 10: 5 queries)
Cross-layer synchronization checks between Kubernetes, NBDB, and SBDB:
- **nbdb_sbdb_sync_validation**: NBDB-SBDB synchronization (UC10)
  - Severity: WARNING, Threshold: 5
  - Detects LSPs marked 'up' in NBDB without PortBindings in SBDB
- **datapath_binding_validation**: LogicalSwitches without DatapathBindings
  - Severity: CRITICAL, Threshold: 0
  - No datapath means no traffic flow possible
- **chassis_binding_validation**: PortBindings with non-existent Chassis
  - Severity: WARNING, Threshold: 5
  - Detects bindings to deleted nodes or unregistered chassis
- **router_port_connectivity_validation**: LogicalRouterPorts with invalid peers
  - Severity: WARNING, Threshold: 0
  - Detects broken router-to-switch connectivity
- **load_balancer_backend_validation**: LoadBalancer VIPs with invalid backends
  - Severity: WARNING, Threshold: 5
  - Detects LoadBalancers pointing to non-existent pod IPs

### Configuration Validations (Week 10: 2 queries)
Configuration integrity checks:
- **egress_ip_assignment_validation**: Conflicting EgressIP assignments (UC15)
  - Severity: CRITICAL, Threshold: 0
  - Detects same IP assigned by multiple EgressIP resources
- **service_endpoint_validation**: Services without matching Pods
  - Severity: WARNING, Threshold: 3
  - Detects services with no LoadBalancer in OVN (no endpoints)

### Security Validations (Week 10: 1 query)
Security policy enforcement checks:
- **network_policy_coverage_validation**: Pods bypassing NetworkPolicy (UC12)
  - Severity: WARNING, Threshold: 0
  - Detects pods in protected namespaces without PortGroup membership

### Performance Validations (Week 10: 1 query)
Performance and scale issue detection:
- **port_group_consistency_validation**: PortGroups with excessive ACLs (UC11 variant)
  - Severity: WARNING, Threshold: 10
  - Detects PortGroups with >1000 ACLs or inconsistent state

### Infrastructure Validations (Week 10: 1 query)
Infrastructure mapping checks:
- **chassis_node_mapping_validation**: Node-Chassis mapping inconsistencies
  - Severity: WARNING, Threshold: 0
  - Detects nodes without chassis or chassis without nodes

---

## Usage

### Run All Validations

```bash
cd docs/ontology/runtime-kg/queries/validation

# Activate venv
source ../../../../docs-venv/bin/activate

# Run validation
python3 runner.py \
  --neo4j-url bolt://localhost:7687 \
  --neo4j-password yourpassword \
  --config config/validation-config.json \
  --output results.json
```

### Run Single Query

```python
from neo4j import GraphDatabase
from queries.validation.invariant import OrphanedLSPsValidation

driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "password"))

with driver.session() as session:
    validator = OrphanedLSPsValidation(session)
    result = validator.execute()
    
    print(f"Status: {result.status}")
    print(f"Violations: {result.violations}")
    
    for detail in result.details:
        print(f"  - {detail.issue}")

driver.close()
```

---

## Configuration

Edit `config/validation-config.json`:

```json
{
  "cluster_name": "your-cluster",
  "queries": {
    "orphaned_lsps_validation": {
      "enabled": true,
      "severity": "WARNING",
      "threshold": 5,
      "timeout_seconds": 30
    }
  },
  "global": {
    "default_timeout_seconds": 60,
    "max_concurrent_queries": 5
  }
}
```

**Parameters**:
- `enabled`: Whether to run this query
- `severity`: WARNING or CRITICAL
- `threshold`: Alert if violations > threshold (0 = any violation)
- `timeout_seconds`: Max query execution time

---

## Output Format

```json
{
  "cluster_name": "test-cluster",
  "timestamp": "2026-05-07T16:00:00.000Z",
  "duration_seconds": 12.5,
  "total_queries": 5,
  "passed": 3,
  "failed": 2,
  "errors": 0,
  "total_violations": 7,
  "results": [
    {
      "query": "orphaned_lsps_validation",
      "status": "FAIL",
      "violations": 3,
      "severity": "WARNING",
      "category": "invariant",
      "execution_time_ms": 245,
      "details": [
        {
          "issue": "LSP 'default_nginx-abc' exists but no matching pod found",
          "resource_type": "LogicalSwitchPort",
          "resource_name": "default_nginx-abc",
          "resource_uuid": "abc123...",
          "namespace": "default",
          "remediation": "Check if pod was recently deleted...",
          "metadata": {...}
        }
      ]
    }
  ]
}
```

---

## Writing New Queries

### 1. Create Query Class

```python
from queries.validation.base import InvariantValidation, ViolationDetail

class MyValidation(InvariantValidation):
    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.name = "my_validation"
        self.description = "Check something important"
        self.severity = "WARNING"
        self.threshold = 5
    
    def get_query_string(self) -> str:
        return """
        MATCH (node:Type)
        WHERE <violation condition>
        RETURN node.property AS value
        """
    
    def parse_results(self, cypher_results):
        violations = []
        for record in cypher_results:
            violation = ViolationDetail(
                issue=f"Problem with {record['value']}",
                resource_type="Type",
                resource_name=record['value'],
                remediation="How to fix..."
            )
            violations.append(violation)
        return violations
```

### 2. Add to __init__.py

```python
# queries/validation/invariant/__init__.py
from .my_validation import MyValidation

__all__ = [..., 'MyValidation']
```

### 3. Register in runner.py

```python
# In get_query_classes():
return [
    ...,
    MyValidation
]
```

### 4. Add Configuration

```json
{
  "queries": {
    "my_validation": {
      "enabled": true,
      "severity": "WARNING",
      "threshold": 10,
      "timeout_seconds": 30
    }
  }
}
```

---

## Testing

### Unit Tests

```bash
# TODO: Week 9 Day 5
pytest tests/test_validation_queries.py
```

### Integration Test

```bash
# Load test must-gather
python3 ../../loader/parse_must_gather.py \
  --input /path/to/must-gather \
  --load-to-neo4j \
  --neo4j-password password

# Run validation
python3 runner.py --neo4j-password password --output test-results.json

# Verify results
cat test-results.json | jq '.total_violations'
```

---

## Architecture

```
queries/validation/
├── base.py                              # Base classes
│   ├── ValidationQuery                  # Abstract base
│   ├── InvariantValidation              # Invariant checks
│   ├── ConsistencyValidation            # Sync checks
│   ├── PerformanceValidation            # Performance checks
│   └── SecurityValidation               # Security checks
│
├── invariant/                           # Week 9 (5 queries)
│   ├── __init__.py
│   ├── orphaned_lsps.py                 # UC7
│   ├── orphaned_pods.py
│   ├── duplicate_ips.py
│   ├── missing_nat_rules.py             # UC9
│   └── acl_policy_mismatch.py           # UC8
│
├── consistency/                         # Week 10 (5 queries)
│   ├── __init__.py
│   ├── nbdb_sbdb_sync.py                # UC10
│   ├── datapath_binding.py
│   ├── chassis_binding.py
│   ├── router_port_connectivity.py
│   └── load_balancer_backend.py
│
├── configuration/                       # Week 10 (2 queries)
│   ├── __init__.py
│   ├── egress_ip_assignment.py          # UC15
│   └── service_endpoint.py
│
├── security/                            # Week 10 (1 query)
│   ├── __init__.py
│   └── network_policy_coverage.py       # UC12
│
├── performance/                         # Week 10 (1 query)
│   ├── __init__.py
│   └── port_group_consistency.py        # UC11 variant
│
├── infrastructure/                      # Week 10 (1 query)
│   ├── __init__.py
│   └── chassis_node_mapping.py
│
├── config/
│   └── validation-config.json           # All 15 queries configured
│
├── runner.py                            # Main runner (15 queries registered)
└── README.md                            # This file
```

---

## Phase 2 Roadmap

- **Week 9**: 5 invariant queries + framework ✅
- **Week 10** (Current): 10 additional queries (15 total) ✅
- **Week 11**: Kubernetes CronJob deployment
- **Week 12**: Metrics exporter + Prometheus integration
- **Week 13**: Grafana dashboard
- **Week 14**: Report generator
- **Week 15-16**: Testing on 10+ must-gather samples

---

## References

- **Proposal**: `../../RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md`
- **Phase 2 Plan**: `../../PHASE2_AUTOMATED_VALIDATION_PLAN_REFINED.md`
- **Phase 1 Queries**: `../debug_queries.py` (debugging, not validation)
- **Evaluation**: `../../PROPOSAL_VS_IMPLEMENTATION_EVALUATION.md`
