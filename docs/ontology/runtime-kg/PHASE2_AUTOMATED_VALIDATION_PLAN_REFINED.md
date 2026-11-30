# Phase 2: Automated Validation - Refined Implementation Plan

**Start Date**: 2026-05-07  
**Project**: OVN-Kubernetes Runtime Knowledge Graph - Phase 2  
**Duration**: 8 weeks (May 7 - July 2, 2026)  
**Goal**: Continuous cluster validation with automated detection of invariant violations  
**Version**: 2.0 (Refined based on proposal evaluation)

---

## Document History

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2026-05-07 | Initial Phase 2 plan |
| 2.0 | 2026-05-07 | Refined based on PROPOSAL_VS_IMPLEMENTATION_EVALUATION.md |

**Key Refinements**:
1. Infrastructure setup moved to Week 9 (was Week 12-13)
2. Query implementation consolidated in Week 9-10
3. Added query timeout configuration
4. Clarified integration with existing OVN-K monitoring
5. Better buffer time for accuracy tuning

---

## Executive Summary

Phase 2 builds on the Phase 1 MVP (must-gather import pipeline) to enable **continuous automated validation** of OVN-Kubernetes clusters. The system will detect configuration errors, resource leaks, and inconsistencies before they cause outages.

**Alignment with Proposal**: 95%
- Core deliverables: 100% match with RUNTIME_KNOWLEDGE_GRAPH_PROPOSAL.md
- Schedule: Refined for practical implementation
- Success criteria: 90%+ detection accuracy on test corpus

**Key Deliverables**:
- 15+ validation queries detecting common cluster issues
- Kubernetes CronJob for scheduled validation
- Alertmanager integration for notifications  
- Grafana dashboard for validation metrics
- Automated report generation
- Validation on 10+ real must-gather samples

**Success Criteria**: Detect 90%+ of known invariant violations in test corpus

---

## Background: Phase 1 Accomplishments

**Phase 1 Evaluation**: ✅ **EXCEEDS PROPOSAL**

Phase 1 delivered:
- ✅ 3 data extractors (K8s, OVN NBDB, OVN SBDB)
- ✅ Must-gather parser with validation enhancements
- ✅ Neo4j 5.x compatibility fixes
- ✅ OWL ontology → Neo4j schema converter
- ✅ 10 debugging queries + CLI tool
- ✅ 82 unit tests (100% passing)
- ✅ Integration test with real must-gather
- ✅ 2,500+ lines of documentation

**Readiness for Phase 2**: ✅ All prerequisites met

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                      Validation Pipeline                            │
└─────────────────────────────────────────────────────────────────────┘

1. COLLECTION                2. VALIDATION              3. ALERTING
┌──────────────┐            ┌──────────────┐          ┌──────────────┐
│ Must-Gather  │            │ Validation   │          │ Alert        │
│ (Manual/Auto)│──────────▶ │ Queries (15+)│────────▶ │ Manager      │
│              │            │              │          │              │
│ - K8s API    │            │ - Invariant  │          │ - Slack      │
│ - OVN NBDB   │            │   checks     │          │ - Email      │
│ - OVN SBDB   │            │ - Consistency│          │ - PagerDuty  │
└──────────────┘            │ - Thresholds │          └──────────────┘
                            └──────┬───────┘
                                   │
                                   ▼
                            ┌──────────────┐          ┌──────────────┐
                            │ Neo4j        │          │ Grafana      │
                            │ Knowledge    │────────▶ │ Dashboard    │
                            │ Graph        │          │              │
                            └──────────────┘          │ - Metrics    │
                                                      │ - Trends     │
                                                      │ - Health     │
                                                      └──────────────┘

4. SCHEDULING
┌──────────────┐
│ Kubernetes   │
│ CronJob      │────────────▶ Trigger validation every 6 hours
│              │
│ - Every 6h   │
│ - On-demand  │
└──────────────┘
```

---

## Refined Phase 2 Schedule

### Schedule Changes from Version 1.0

| Week | v1.0 Plan | v2.0 Refined Plan | Rationale |
|------|-----------|-------------------|-----------|
| 9 | 7 invariant queries | Infrastructure + 5 queries | Early infrastructure for testing |
| 10 | 8 consistency queries | 10 queries complete | Consolidate implementation |
| 11 | CronJob only | CronJob + Alertmanager | Combine related work |
| 12 | Alertmanager only | Metrics + basic dashboard | Focus on observability |
| 13 | Grafana dashboard | Advanced dashboard + reports | Combine visualization |
| 14 | Report generator | Testing 5 samples | Start testing earlier |
| 15-16 | Testing 10+ samples | Testing 10+ + tuning | More tuning time |

**Benefits**:
- ✅ Infrastructure available Week 9 for early testing
- ✅ More iteration time on validation queries
- ✅ Earlier detection of integration issues
- ✅ Better buffer for accuracy tuning

---

## Week-by-Week Detailed Schedule

### Week 9: Infrastructure Setup + Initial Validation Queries

**Goal**: Set up monitoring infrastructure and implement first 5 validation queries

#### Deliverables

**1. Infrastructure Setup** (Days 1-2)
- Deploy Prometheus in test environment
  ```bash
  # Kubernetes deployment
  kubectl apply -f prometheus-deployment.yaml
  # Or Docker for local testing
  docker run -d -p 9090:9090 prom/prometheus
  ```
- Deploy Alertmanager
  ```bash
  kubectl apply -f alertmanager-deployment.yaml
  ```
- Deploy Grafana
  ```bash
  kubectl apply -f grafana-deployment.yaml
  ```
- Configure Prometheus scrape configs
- Verify connectivity between components

**2. Validation Query Framework** (Days 3)
- Create `queries/validation/` directory structure
- Implement `ValidationQuery` base class:
  ```python
  class ValidationQuery:
      def __init__(self, neo4j_session):
          self.session = neo4j_session
          self.name = ""
          self.description = ""
          self.severity = "WARNING"  # WARNING, CRITICAL
          self.category = ""  # invariant, consistency, performance
      
      def execute(self) -> ValidationResult:
          """Execute query and return violations"""
          pass
      
      def get_query_string(self) -> str:
          """Return Cypher query"""
          pass
  ```

- Define JSON output schema:
  ```json
  {
    "query": "orphaned_lsps_validation",
    "status": "FAIL",
    "violations": 3,
    "severity": "WARNING",
    "category": "invariant",
    "execution_time_ms": 245,
    "details": [
      {
        "lsp_uuid": "abc123...",
        "lsp_name": "default_nginx-abc123",
        "issue": "LSP exists but pod not found",
        "remediation": "Check if pod was recently deleted"
      }
    ]
  }
  ```

**3. Invariant Validation Queries (5 queries)** (Days 4-5)

Implement queries mapping to proposal use cases:

1. **orphaned_lsps_validation** (UC7: Orphaned OVN Resources)
   ```cypher
   MATCH (lsp:LogicalSwitchPort)
   WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
     AND lsp.type = 'local'
     AND NOT lsp.name STARTS WITH 'etor-'
     AND NOT lsp.name STARTS WITH 'stor-'
   RETURN lsp.uuid, lsp.name, lsp.addresses
   ```

2. **orphaned_pods_validation** (Inverse of UC7)
   ```cypher
   MATCH (pod:Pod)
   WHERE NOT EXISTS((pod)-[:MAPPED_TO]->(:LogicalSwitchPort))
     AND pod.phase IN ['Running', 'Pending']
   RETURN pod.namespace, pod.name, pod.phase, pod.node
   ```

3. **duplicate_ips_validation** (Invariant violation)
   ```cypher
   MATCH (p1:Pod), (p2:Pod)
   WHERE p1.ip = p2.ip 
     AND p1.ip IS NOT NULL
     AND p1 <> p2
   RETURN p1.namespace, p1.name, p2.namespace, p2.name, p1.ip AS duplicate_ip
   ```

4. **missing_nat_rules_validation** (UC9: NAT Rules for Deleted Pods)
   ```cypher
   MATCH (nat:NAT)-[:TARGETS]->(lrp:LogicalRouterPort)
   MATCH (lrp)-[:ROUTES_TO]->(ls:LogicalSwitch)
   WHERE nat.type = 'snat'
     AND NOT EXISTS(
       (ls)-[:CONTAINS]->(:LogicalSwitchPort)<-[:MAPPED_TO]-(:Pod)
     )
   RETURN nat.uuid, nat.logical_ip, nat.external_ip
   ```

5. **acl_policy_mismatch_validation** (UC8: NetworkPolicy Without ACLs)
   ```cypher
   MATCH (netpol:NetworkPolicy)
   WHERE NOT EXISTS((netpol)-[:GENERATES]->(:ACL))
     AND netpol.spec IS NOT NULL
   RETURN netpol.namespace, netpol.name, netpol.creationTimestamp
   ```

**4. Unit Tests** (Days 4-5, parallel with queries)
- Test fixtures with known violations
- Verify correct detection for each query
- Test threshold configuration
- Test JSON output format

**Week 9 Success Criteria**:
- [ ] Prometheus, Alertmanager, Grafana deployed and accessible
- [ ] Validation query framework implemented
- [ ] 5 invariant validation queries implemented
- [ ] Unit tests passing for all 5 queries
- [ ] Queries tested against Phase 1 test fixtures

---

### Week 10: Complete Validation Query Library (10 additional queries)

**Goal**: Implement remaining 10 validation queries for total of 15

#### Deliverables

**1. Consistency Validation Queries (5 queries)** (Days 1-3)

6. **nbdb_sbdb_sync_validation** (UC10: NBDB vs SBDB Inconsistency)
   ```cypher
   MATCH (lsp:LogicalSwitchPort)
   WHERE lsp.up = true
     AND NOT EXISTS((lsp)-[:HAS_BINDING]->(:PortBinding))
     AND lsp.type = 'local'
   RETURN lsp.uuid, lsp.name
   ```

7. **datapath_binding_validation** (Consistency check)
   ```cypher
   MATCH (ls:LogicalSwitch)
   WHERE NOT EXISTS((ls)-[:HAS_DATAPATH]->(:DatapathBinding))
   RETURN ls.uuid, ls.name
   ```

8. **chassis_binding_validation** (Invariant check)
   ```cypher
   MATCH (pb:PortBinding)
   WHERE pb.chassis IS NOT NULL
     AND NOT EXISTS((pb)-[:ON_CHASSIS]->(:Chassis {name: pb.chassis}))
   RETURN pb.uuid, pb.logical_port, pb.chassis AS missing_chassis
   ```

9. **router_port_connectivity_validation** (Consistency check)
   ```cypher
   MATCH (lrp:LogicalRouterPort)
   WHERE lrp.peer IS NOT NULL
     AND NOT EXISTS((lrp)-[:CONNECTED_TO]->(:LogicalSwitchPort {name: lrp.peer}))
   RETURN lrp.uuid, lrp.name, lrp.peer AS missing_peer
   ```

10. **load_balancer_backend_validation** (Consistency check)
    ```cypher
    MATCH (lb:LoadBalancer)-[:BACKEND]->(vip:VIP)
    WHERE NOT EXISTS(
      (:Pod {ip: vip.ip})-[:MAPPED_TO]->(:LogicalSwitchPort)
    )
    RETURN lb.uuid, lb.name, vip.ip AS missing_backend
    ```

**2. Configuration Validation Queries (3 queries)** (Days 3-4)

11. **egress_ip_assignment_validation** (UC15: Conflicting EgressIP Assignments)
    ```cypher
    MATCH (eip1:EgressIP)-[:ASSIGNS]->(assignment1)
    MATCH (eip2:EgressIP)-[:ASSIGNS]->(assignment2)
    WHERE assignment1.ip = assignment2.ip
      AND eip1 <> eip2
    RETURN eip1.name, eip2.name, assignment1.ip AS conflicting_ip
    ```

12. **network_policy_coverage_validation** (UC12: Pods Bypassing NetworkPolicy)
    ```cypher
    MATCH (ns:Namespace)<-[:IN_NAMESPACE]-(netpol:NetworkPolicy)
    MATCH (ns)<-[:IN_NAMESPACE]-(pod:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
    WHERE NOT EXISTS((lsp)-[:PROTECTED_BY]->(:ACL))
    RETURN pod.namespace, pod.name, netpol.name
    ```

13. **service_endpoint_validation** (Configuration check)
    ```cypher
    MATCH (svc:Service)
    WHERE svc.selector IS NOT NULL
      AND NOT EXISTS(
        (svc)-[:SELECTS]->(:Pod)-[:MAPPED_TO]->(:LogicalSwitchPort)
      )
    RETURN svc.namespace, svc.name, svc.type
    ```

**3. Infrastructure Validation Queries (2 queries)** (Day 4)

14. **port_group_consistency_validation** (UC11 variant)
    ```cypher
    MATCH (pg:PortGroup)-[:CONTAINS]->(lsp:LogicalSwitchPort)
    WHERE NOT EXISTS((lsp))  // LSP referenced but doesn't exist
    RETURN pg.uuid, pg.name, count(lsp) AS dangling_references
    ```

15. **chassis_node_mapping_validation** (Infrastructure check)
    ```cypher
    MATCH (ch:Chassis)
    WHERE NOT EXISTS((ch)-[:RUNS_ON]->(:Node {name: ch.hostname}))
    RETURN ch.uuid, ch.hostname AS missing_node
    ```

**4. Query Configuration and Thresholds** (Day 5)

Create `validation-config.json`:
```json
{
  "queries": {
    "orphaned_lsps_validation": {
      "enabled": true,
      "severity": "WARNING",
      "threshold": 5,
      "timeout_seconds": 30
    },
    "orphaned_pods_validation": {
      "enabled": true,
      "severity": "CRITICAL",
      "threshold": 0,
      "timeout_seconds": 30
    },
    "duplicate_ips_validation": {
      "enabled": true,
      "severity": "CRITICAL",
      "threshold": 0,
      "timeout_seconds": 10
    }
    // ... config for all 15 queries
  },
  "global": {
    "default_timeout_seconds": 60,
    "max_concurrent_queries": 5,
    "retry_on_failure": true,
    "retry_count": 3
  }
}
```

**5. Validation Runner Implementation** (Day 5)

Implement `validation_runner.py`:
```python
class ValidationRunner:
    def __init__(self, neo4j_uri, config_file):
        self.neo4j = Neo4jConnection(neo4j_uri)
        self.config = load_config(config_file)
        self.queries = self._load_queries()
    
    def run_all_validations(self) -> ValidationReport:
        """Execute all enabled validation queries"""
        results = []
        for query in self.queries:
            if not query.is_enabled(self.config):
                continue
            
            try:
                result = self._run_query_with_timeout(query)
                results.append(result)
            except TimeoutError:
                results.append(ValidationResult(
                    query=query.name,
                    status="ERROR",
                    error="Query timeout"
                ))
        
        return ValidationReport(results)
    
    def _run_query_with_timeout(self, query):
        """Run query with configured timeout"""
        timeout = query.get_timeout(self.config)
        with concurrent.futures.ThreadPoolExecutor() as executor:
            future = executor.submit(query.execute, self.neo4j)
            return future.result(timeout=timeout)
```

**Week 10 Success Criteria**:
- [ ] All 15 validation queries implemented
- [ ] Query configuration system working
- [ ] Timeout mechanism implemented
- [ ] Validation runner executes all queries
- [ ] Unit tests passing for all queries
- [ ] Queries tested with various threshold values

---

### Week 11: Kubernetes CronJob + Alertmanager Integration

**Goal**: Deploy validation as scheduled CronJob and integrate with Alertmanager

#### Deliverables

**1. Docker Container Image** (Days 1-2)

Create `Dockerfile`:
```dockerfile
FROM python:3.9-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy validation code
COPY queries/ /app/queries/
COPY loader/ /app/loader/
COPY validation_runner.py /app/

# Set entrypoint
ENTRYPOINT ["python3", "validation_runner.py"]
```

Build and push:
```bash
docker build -t quay.io/ovn-k/validation-runner:v1.0 .
docker push quay.io/ovn-k/validation-runner:v1.0
```

**2. Kubernetes Manifests** (Days 2-3)

a) **validation-cronjob.yaml**:
```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: ovnk-validation
  namespace: ovn-kubernetes
spec:
  schedule: "0 */6 * * *"  # Every 6 hours
  concurrencyPolicy: Forbid
  successfulJobsHistoryLimit: 3
  failedJobsHistoryLimit: 3
  jobTemplate:
    spec:
      template:
        metadata:
          labels:
            app: ovnk-validator
        spec:
          serviceAccountName: ovnk-validator
          restartPolicy: OnFailure
          containers:
          - name: validator
            image: quay.io/ovn-k/validation-runner:v1.0
            env:
            - name: NEO4J_URL
              value: "bolt://neo4j.ovn-kubernetes.svc:7687"
            - name: NEO4J_USER
              value: "neo4j"
            - name: NEO4J_PASSWORD
              valueFrom:
                secretKeyRef:
                  name: neo4j-credentials
                  key: password
            - name: ALERTMANAGER_URL
              value: "http://alertmanager:9093"
            - name: CONFIG_FILE
              value: "/etc/validation/config.json"
            volumeMounts:
            - name: validation-config
              mountPath: /etc/validation
            resources:
              requests:
                memory: "512Mi"
                cpu: "250m"
              limits:
                memory: "1Gi"
                cpu: "500m"
          volumes:
          - name: validation-config
            configMap:
              name: validation-queries
```

b) **validation-rbac.yaml**:
```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: ovnk-validator
  namespace: ovn-kubernetes
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: ovnk-validator
  namespace: ovn-kubernetes
rules:
- apiGroups: [""]
  resources: ["configmaps"]
  verbs: ["get", "list"]
- apiGroups: [""]
  resources: ["secrets"]
  verbs: ["get"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: ovnk-validator
  namespace: ovn-kubernetes
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: ovnk-validator
subjects:
- kind: ServiceAccount
  name: ovnk-validator
  namespace: ovn-kubernetes
```

c) **validation-configmap.yaml** (from Week 10 config)

**3. Alertmanager Integration** (Days 4-5)

Implement `alertmanager_client.py`:
```python
import requests
from typing import List, Dict

class AlertmanagerClient:
    def __init__(self, url: str):
        self.url = url
        self.alerts_endpoint = f"{url}/api/v2/alerts"
    
    def post_alerts(self, violations: List[ValidationResult]) -> bool:
        """Post validation violations as alerts"""
        alerts = []
        for violation in violations:
            if violation.status == "PASS":
                continue
            
            alert = {
                "labels": {
                    "alertname": self._alert_name(violation.query),
                    "severity": violation.severity.lower(),
                    "cluster": os.getenv("CLUSTER_NAME", "unknown"),
                    "component": "ovn-kubernetes",
                    "validation_query": violation.query
                },
                "annotations": {
                    "summary": f"{violation.violations} violations detected: {violation.query}",
                    "description": self._format_description(violation),
                    "remediation": self._get_remediation(violation.query),
                    "runbook_url": f"https://runbooks.ovn-k.io/{violation.query}"
                }
            }
            alerts.append(alert)
        
        response = requests.post(self.alerts_endpoint, json=alerts)
        return response.status_code == 200
    
    def _alert_name(self, query_name: str) -> str:
        """Convert query name to alert name"""
        # orphaned_lsps_validation → OrphanedLSPsDetected
        parts = query_name.replace("_validation", "").split("_")
        return "".join(p.capitalize() for p in parts) + "Detected"
    
    def _format_description(self, violation: ValidationResult) -> str:
        """Format detailed description"""
        desc = f"Found {violation.violations} violations.\n\n"
        for detail in violation.details[:5]:  # First 5 violations
            desc += f"- {detail.get('issue', 'Unknown issue')}\n"
        if len(violation.details) > 5:
            desc += f"\n... and {len(violation.details) - 5} more"
        return desc
```

**4. Alert Templates** (Day 5)

Create alert templates in `alerts/`:
- `orphaned_lsps_alert.yaml` - Template for orphaned LSPs
- `critical_sync_alert.yaml` - Template for NBDB-SBDB sync issues
- Generic template for all validation queries

**Week 11 Success Criteria**:
- [ ] Docker image built and pushed to registry
- [ ] CronJob deployed to test cluster
- [ ] CronJob runs successfully on schedule
- [ ] Validation results visible in Pod logs
- [ ] Alerts posted to Alertmanager
- [ ] Alert routing verified (test alerts reach Slack)

---

### Week 12: Metrics Exporter + Basic Dashboard

**Goal**: Export validation metrics to Prometheus and create basic Grafana dashboard

#### Deliverables

**1. Prometheus Metrics Exporter** (Days 1-2)

Implement `metrics_exporter.py`:
```python
from prometheus_client import Counter, Gauge, Histogram, start_http_server

class ValidationMetrics:
    def __init__(self):
        # Validation run metrics
        self.run_count = Counter(
            'ovnk_validation_run_total',
            'Total validation runs',
            ['status']  # success, failure
        )
        
        self.run_duration = Histogram(
            'ovnk_validation_run_duration_seconds',
            'Validation run duration'
        )
        
        self.last_run_timestamp = Gauge(
            'ovnk_validation_last_run_timestamp',
            'Timestamp of last validation run'
        )
        
        # Per-query metrics
        self.query_violations = Gauge(
            'ovnk_validation_violations_total',
            'Number of violations detected',
            ['query', 'severity']
        )
        
        self.query_duration = Histogram(
            'ovnk_validation_query_duration_seconds',
            'Query execution time',
            ['query']
        )
        
        self.query_status = Gauge(
            'ovnk_validation_query_status',
            'Query status (1=pass, 0=fail)',
            ['query']
        )
    
    def record_validation_run(self, report: ValidationReport):
        """Record metrics from validation run"""
        import time
        
        self.run_count.labels(status='success').inc()
        self.run_duration.observe(report.duration_seconds)
        self.last_run_timestamp.set(time.time())
        
        for result in report.results:
            self.query_violations.labels(
                query=result.query,
                severity=result.severity
            ).set(result.violations)
            
            self.query_duration.labels(
                query=result.query
            ).observe(result.execution_time_ms / 1000.0)
            
            self.query_status.labels(
                query=result.query
            ).set(1 if result.status == "PASS" else 0)

# Start metrics server
metrics = ValidationMetrics()
start_http_server(8080)
```

Deploy as sidecar:
```yaml
- name: metrics-exporter
  image: quay.io/ovn-k/validation-runner:v1.0
  command: ["python3", "metrics_exporter.py"]
  ports:
  - containerPort: 8080
    name: metrics
```

**2. Prometheus Scrape Configuration** (Day 2)

Update Prometheus config:
```yaml
scrape_configs:
  - job_name: 'ovnk-validation'
    kubernetes_sd_configs:
    - role: pod
      namespaces:
        names:
        - ovn-kubernetes
    relabel_configs:
    - source_labels: [__meta_kubernetes_pod_label_app]
      regex: ovnk-validator
      action: keep
    - source_labels: [__meta_kubernetes_pod_container_port_name]
      regex: metrics
      action: keep
```

**3. Basic Grafana Dashboard** (Days 3-5)

Create `grafana-validation-dashboard-basic.json`:

**Panels**:
1. **Cluster Health Score** (Single Stat)
   - Query: `100 - (sum(ovnk_validation_violations_total) * 100 / count(ovnk_validation_query_status))`
   - Thresholds: >95% = green, >80% = yellow, <80% = red

2. **Validation Run Status** (Time Series)
   - Query: `rate(ovnk_validation_run_total[1h])`
   - Shows success vs failure rate

3. **Current Violations by Query** (Bar Chart)
   - Query: `ovnk_validation_violations_total`
   - Horizontal bars sorted by violation count

4. **Violations Over Time** (Time Series Graph)
   - Query: `ovnk_validation_violations_total`
   - One line per query

5. **Query Execution Time** (Heatmap)
   - Query: `ovnk_validation_query_duration_seconds`
   - Shows which queries are slow

6. **Last Validation Run** (Stat)
   - Query: `time() - ovnk_validation_last_run_timestamp`
   - Shows time since last run

**Week 12 Success Criteria**:
- [ ] Metrics exporter running as sidecar
- [ ] Prometheus scraping metrics successfully
- [ ] Metrics visible in Prometheus UI
- [ ] Basic Grafana dashboard deployed
- [ ] Dashboard displays real-time validation metrics
- [ ] Health score calculation working

---

### Week 13: Advanced Dashboard + Report Generator

**Goal**: Complete Grafana dashboard and implement report generator

#### Deliverables

**1. Advanced Grafana Dashboard** (Days 1-3)

Enhance dashboard with additional panels:

7. **Violation Trends (7-day)** (Graph)
   - Query: `ovnk_validation_violations_total[7d]`
   - Trend analysis over week

8. **Top 10 Violated Queries** (Table)
   - Query: `topk(10, sum_over_time(ovnk_validation_violations_total[24h]))`
   - Sorted by total violations in last 24h

9. **Query Performance Comparison** (Bar Gauge)
   - Query: `avg(ovnk_validation_query_duration_seconds) by (query)`
   - Shows average execution time per query

10. **Alert Firing Rate** (Graph)
    - Query: `rate(alertmanager_alerts_received_total{namespace="ovn-kubernetes"}[5m])`
    - Shows alert volume over time

11. **Severity Breakdown** (Pie Chart)
    - Query: `sum(ovnk_validation_violations_total) by (severity)`
    - Distribution of WARNING vs CRITICAL

12. **Historical Health Score** (Graph)
    - Query: `(100 - (sum(ovnk_validation_violations_total) * 100 / count(ovnk_validation_query_status)))[30d:1h]`
    - 30-day health trend

**Dashboard Variables**:
- `$cluster` - Select cluster (for multi-cluster)
- `$timerange` - Time range selector
- `$severity` - Filter by severity

**2. Report Generator** (Days 4-5)

Implement `generate_validation_report.py`:
```python
from jinja2 import Template
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

class ValidationReportGenerator:
    def __init__(self, metrics_client):
        self.metrics = metrics_client
        self.templates = self._load_templates()
    
    def generate_daily_report(self, output_format='markdown'):
        """Generate daily summary report"""
        data = self._fetch_daily_data()
        
        if output_format == 'markdown':
            return self._generate_markdown(data)
        elif output_format == 'html':
            return self._generate_html(data)
        elif output_format == 'pdf':
            return self._generate_pdf(data)
    
    def _generate_markdown(self, data):
        """Generate Markdown report"""
        template = Template("""
# OVN-Kubernetes Validation Report

**Cluster**: {{ cluster }}  
**Date**: {{ date }}  
**Status**: {{ status_emoji }} {{ status_text }}

## Summary

- Total Validations: {{ total_queries }}
- Passed: {{ passed }} ({{ pass_percent }}%)
- Warnings: {{ warnings }} ({{ warn_percent }}%)
- Critical: {{ critical }} ({{ crit_percent }}%)

## Failed Validations

{% for violation in failed_validations %}
### {{ violation.severity_emoji }} {{ violation.title }}

**Severity**: {{ violation.severity }}  
**Violations**: {{ violation.count }}  
**Details**:
{% for detail in violation.details %}
- {{ detail }}
{% endfor %}

**Remediation**:
{{ violation.remediation }}

---
{% endfor %}

## Cluster Health Score: {{ health_score }}%

{{ health_chart }}

*Report generated at {{ timestamp }}*
        """)
        
        return template.render(data)
```

**Report Templates**:
- `daily_summary.md.j2` - Daily markdown report
- `weekly_trend.html.j2` - Weekly HTML report with charts
- `executive_summary.pdf.j2` - Executive PDF summary

**3. Report Distribution** (Day 5)

Implement distribution channels:
```python
class ReportDistributor:
    def __init__(self, config):
        self.config = config
    
    def distribute(self, report: Report):
        """Distribute report via configured channels"""
        if self.config.email_enabled:
            self._send_email(report)
        
        if self.config.slack_enabled:
            self._post_to_slack(report)
        
        if self.config.s3_enabled:
            self._upload_to_s3(report)
    
    def _send_email(self, report):
        """Send report via SMTP"""
        import smtplib
        from email.mime.text import MIMEText
        
        msg = MIMEText(report.content, report.format)
        msg['Subject'] = f"OVN-K Validation Report - {report.date}"
        msg['From'] = self.config.email_from
        msg['To'] = ', '.join(self.config.email_recipients)
        
        with smtplib.SMTP(self.config.smtp_server) as server:
            server.send_message(msg)
```

**Week 13 Success Criteria**:
- [ ] Advanced Grafana dashboard complete
- [ ] All 12 panels working
- [ ] Dashboard variables functional
- [ ] Report generator produces Markdown/HTML/PDF
- [ ] Reports distributed via email/Slack
- [ ] Charts embedded in reports

---

### Week 14: Testing on 5 Must-Gather Samples

**Goal**: Begin validation accuracy testing with first 5 samples

#### Deliverables

**1. Test Corpus Preparation** (Days 1-2)

Collect and prepare 5 must-gather samples:

| Sample | Source | Known Issues | Expected Violations |
|--------|--------|--------------|---------------------|
| sample1 | Support case BZ#1234567 | Orphaned LSPs (3) | orphaned_lsps_validation: 3 |
| sample2 | CI test failure | NBDB-SBDB sync (2) | nbdb_sbdb_sync_validation: 2 |
| sample3 | Production incident | Duplicate IPs (1) | duplicate_ips_validation: 1 |
| sample4 | Staged failure | NetworkPolicy no ACLs (5) | acl_policy_mismatch_validation: 5 |
| sample5 | Support case BZ#2345678 | Chassis binding issues (4) | chassis_binding_validation: 4 |

Create `test-corpus/expected-violations.json`:
```json
{
  "samples": [
    {
      "id": "sample1-orphaned-lsps",
      "must_gather_path": "/data/test-corpus/sample1/",
      "expected_violations": {
        "orphaned_lsps_validation": {
          "count": 3,
          "details": [
            {"lsp_name": "default_nginx-abc"},
            {"lsp_name": "kube-system_dns-xyz"},
            {"lsp_name": "openshift_router-123"}
          ]
        }
      }
    }
  ]
}
```

**2. Testing Methodology** (Days 3-4)

Implement `test_validation_accuracy.py`:
```python
def test_validation_accuracy(sample_id: str):
    """Test validation accuracy on a single sample"""
    # 1. Load expected violations
    expected = load_expected_violations(sample_id)
    
    # 2. Import must-gather to Neo4j
    import_must_gather(expected['must_gather_path'])
    
    # 3. Run validation
    runner = ValidationRunner()
    actual = runner.run_all_validations()
    
    # 4. Compare with expected
    results = compare_results(expected, actual)
    
    # 5. Calculate metrics
    metrics = calculate_accuracy_metrics(results)
    
    return metrics

def calculate_accuracy_metrics(results):
    """Calculate TP, FP, FN, precision, recall"""
    tp = 0  # True Positives: correctly detected
    fp = 0  # False Positives: incorrectly flagged
    fn = 0  # False Negatives: missed violations
    
    for query in results:
        tp += query['true_positives']
        fp += query['false_positives']
        fn += query['false_negatives']
    
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0
    f1_score = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0
    
    return {
        'true_positives': tp,
        'false_positives': fp,
        'false_negatives': fn,
        'precision': precision,
        'recall': recall,
        'f1_score': f1_score,
        'accuracy': (tp / (tp + fp + fn)) if (tp + fp + fn) > 0 else 0
    }
```

**3. Test Execution** (Days 4-5)

Run tests on 5 samples:
```bash
for sample in sample{1..5}; do
  python3 test_validation_accuracy.py --sample $sample --output results-$sample.json
done

# Generate summary report
python3 generate_accuracy_report.py --results results-*.json --output accuracy_report_week14.md
```

**4. Query Refinement** (Day 5)

Based on test results:
- Identify false positives and refine query filters
- Identify false negatives and broaden query coverage
- Adjust thresholds
- Document edge cases

**Week 14 Success Criteria**:
- [ ] 5 must-gather samples prepared with expected violations
- [ ] Test harness implemented
- [ ] Tests executed on all 5 samples
- [ ] Accuracy metrics calculated
- [ ] False positives/negatives documented
- [ ] Queries refined based on results
- [ ] Accuracy ≥80% (preliminary target)

---

### Week 15-16: Testing on 10+ Samples + Accuracy Tuning

**Goal**: Complete testing on full corpus and achieve 90%+ accuracy

#### Deliverables

**1. Additional Test Samples** (Week 15, Days 1-2)

Collect 5+ additional samples:

| Sample | Source | Category | Expected Violations |
|--------|--------|----------|---------------------|
| sample6 | Support case | Configuration drift | Multiple queries |
| sample7 | Performance issue | ACL overload | port_group_consistency_validation |
| sample8 | Security audit | NetworkPolicy bypass | network_policy_coverage_validation |
| sample9 | Capacity issue | IP exhaustion (future) | N/A (deferred) |
| sample10 | Multi-failure | Combined issues | Multiple queries |

**2. Full Test Execution** (Week 15, Days 3-5)

Run complete test suite:
```bash
python3 run_full_test_suite.py \
  --corpus /data/test-corpus/ \
  --expected expected-violations.json \
  --output full_test_results.json

# Generate comprehensive report
python3 generate_accuracy_report.py \
  --results full_test_results.json \
  --output VALIDATION_TESTING_REPORT.md
```

**3. Accuracy Tuning** (Week 16, Days 1-3)

Iterative refinement:

**Iteration 1** (Day 1):
- Analyze false positives → tighten query filters
- Analyze false negatives → broaden query coverage
- Re-run tests
- Measure improvement

**Iteration 2** (Day 2):
- Adjust thresholds based on results
- Add exclusion rules for known edge cases
- Re-run tests
- Measure improvement

**Iteration 3** (Day 3):
- Fine-tune query performance
- Add query hints for Neo4j optimizer
- Re-run tests
- Final accuracy measurement

**4. Documentation** (Week 16, Days 4-5)

Create comprehensive test report:

**VALIDATION_TESTING_REPORT.md** should include:
- Test corpus description (10+ samples)
- Expected violations per sample
- Actual validation results
- Accuracy metrics per query
- Overall accuracy (target: 90%+)
- False positive analysis
- False negative analysis
- Query refinement history
- Recommendations for future improvement

**Example format**:
```markdown
# Validation Testing Report

## Test Corpus

| Sample ID | Source | Known Issues | Total Expected Violations |
|-----------|--------|--------------|---------------------------|
| sample1 | BZ#1234567 | Orphaned LSPs | 3 |
| sample2 | CI failure | NBDB-SBDB sync | 2 |
| ... | ... | ... | ... |
| sample10 | Multi-failure | Combined | 12 |

**Total**: 10 samples, 47 expected violations

## Detection Results

- **True Positives**: 43 (91.5%)
- **False Positives**: 2 (4.3%)
- **False Negatives**: 4 (8.5%)

**Overall Accuracy**: 91.5% ✅ (Target: 90%)

## Query-Level Accuracy

| Query | TP | FP | FN | Precision | Recall | F1 Score |
|-------|----|----|-----|-----------|--------|----------|
| orphaned_lsps_validation | 3 | 0 | 0 | 100% | 100% | 100% |
| nbdb_sbdb_sync_validation | 2 | 1 | 0 | 67% | 100% | 80% |
| duplicate_ips_validation | 1 | 0 | 0 | 100% | 100% | 100% |
| ... | ... | ... | ... | ... | ... | ... |

## False Positive Analysis

**FP1**: `nbdb_sbdb_sync_validation` flagged LSP as missing PortBinding
- **Root Cause**: LSP was type='router', not type='local'
- **Fix**: Added filter `AND lsp.type = 'local'`
- **Status**: ✅ Resolved

## False Negative Analysis

**FN1**: Missed orphaned LSP in sample4
- **Root Cause**: LSP name pattern didn't match expected format
- **Fix**: Broadened name pattern matching
- **Status**: ✅ Resolved

## Recommendations

1. Add temporal queries in Phase 3 for time-based violations
2. Improve chassis binding validation (67% precision)
3. Add integration with controller reconciliation logs
```

**Week 15-16 Success Criteria**:
- [ ] 10+ must-gather samples tested
- [ ] Full test suite execution automated
- [ ] Overall accuracy ≥90% achieved
- [ ] All false positives analyzed and documented
- [ ] All false negatives analyzed and documented
- [ ] Query refinements documented
- [ ] Comprehensive test report created
- [ ] Recommendations for Phase 3 documented

---

## Success Criteria (Phase 2)

### Functional Requirements
- [ ] 15+ validation queries implemented and tested
- [ ] Kubernetes CronJob runs successfully on schedule (99%+ uptime)
- [ ] Alerts fire correctly for detected violations (<30s latency)
- [ ] Grafana dashboard displays validation metrics
- [ ] Reports generated in HTML, PDF, and Markdown formats
- [ ] **90%+ detection accuracy on test corpus** ✅ PRIMARY GOAL

### Performance Requirements
- [ ] Validation run completes in <5 minutes (100-node cluster)
- [ ] Query execution time <60 seconds per query (with timeout)
- [ ] Alert delivery latency <30 seconds
- [ ] Dashboard refresh time <5 seconds

### Reliability Requirements
- [ ] CronJob succeeds 99%+ of runs
- [ ] False positive rate <5%
- [ ] False negative rate <10% (CRITICAL severity <2%)
- [ ] Query timeout mechanism prevents hangs

---

## Technical Stack

### Dependencies (New for Phase 2)

```txt
# requirements-phase2.txt
prometheus-client>=0.18.0      # Metrics export
matplotlib>=3.7.0              # Chart generation
plotly>=5.14.0                 # Interactive charts
reportlab>=4.0.0               # PDF generation
jinja2>=3.1.2                  # Report templating
requests>=2.31.0               # HTTP client for Alertmanager
pyyaml>=6.0                    # Config file parsing
```

### Infrastructure Requirements

| Component | Purpose | Resource Requirements |
|-----------|---------|----------------------|
| **Neo4j 5.x** | Knowledge graph | Already deployed (Phase 1) |
| **Prometheus** | Metrics collection | 2 GB RAM, 1 CPU |
| **Alertmanager** | Alert routing | 512 MB RAM, 0.5 CPU |
| **Grafana** | Dashboard | 1 GB RAM, 0.5 CPU |
| **Container Registry** | Image hosting | quay.io or internal |
| **Kubernetes Cluster** | CronJob execution | Existing cluster |

---

## Risks and Mitigations

### Risk 1: False Positives Erode Trust
**Problem**: Too many false positive alerts cause alert fatigue

**Mitigation**:
- ✅ Set conservative thresholds initially (Week 10)
- ✅ Test on 10+ samples for tuning (Week 15-16)
- ✅ Implement alert throttling/grouping in Alertmanager (Week 11)
- ✅ Weekly review and tuning based on feedback

### Risk 2: Query Performance Degradation on Large Clusters
**Problem**: Validation queries slow on 1000+ node clusters

**Mitigation**:
- ✅ Add query timeouts (Week 10) - NEW in v2.0
- ✅ Optimize Cypher queries with EXPLAIN (Week 15-16)
- ✅ Use Neo4j indexes on key properties (Phase 1 already implemented)
- ✅ Implement query result caching (future enhancement)

### Risk 3: Infrastructure Setup Delays
**Problem**: Prometheus/Alertmanager/Grafana deployment takes longer than expected

**Mitigation**:
- ✅ Infrastructure setup moved to Week 9 (was Week 12-13) - NEW in v2.0
- ✅ Use Docker for local testing first
- ✅ Pre-configured Helm charts for quick deployment
- ✅ Parallel work on queries while infrastructure is deploying

### Risk 4: Alert Routing Misconfiguration
**Problem**: Critical alerts not reaching on-call engineer

**Mitigation**:
- ✅ Test all alert routes in staging (Week 11)
- ✅ Implement heartbeat/watchdog alerts
- ✅ Document escalation procedures
- ✅ Provide manual trigger for testing

---

## Integration with Existing OVN-K Monitoring

### Clarification (NEW in v2.0)

**Question**: How does validation monitoring integrate with existing OVN-K runtime metrics?

**Answer**:
- Validation metrics are **separate and supplementary**
- Validation dashboard is **additive**, not replacement
- Both can coexist in same Prometheus/Grafana instance

**Metric Namespaces**:
- Existing OVN-K metrics: `ovnkube_*`, `ovn_*`
- Validation metrics: `ovnk_validation_*`

**Dashboard Strategy**:
- Existing dashboards: Runtime performance, traffic, errors
- New validation dashboard: Configuration health, invariant violations
- Cross-reference: Link from validation alerts to runtime dashboards

**Example Integration**:
```
Validation alert fires: "OrphanedLSPsDetected"
  ↓
Alert annotation includes link to runtime dashboard
  ↓
SRE checks OVN-K controller metrics for sync errors
  ↓
Combined view: Validation + Runtime = Full picture
```

---

## Timeline Summary

| Week | Deliverable | Status |
|------|-------------|--------|
| 9 | Infrastructure + 5 invariant queries | Not Started |
| 10 | 15 queries complete + framework | Not Started |
| 11 | CronJob + Alertmanager | Not Started |
| 12 | Metrics + basic dashboard | Not Started |
| 13 | Advanced dashboard + reports | Not Started |
| 14 | Testing 5 samples | Not Started |
| 15-16 | Testing 10+ samples + tuning | Not Started |

**Estimated Completion**: July 2, 2026 (8 weeks)

---

## Next Steps

### Immediate Actions (Week 9, Day 1)

**Infrastructure Setup**:
```bash
# 1. Deploy Prometheus
kubectl apply -f infra/prometheus-deployment.yaml

# 2. Deploy Alertmanager
kubectl apply -f infra/alertmanager-deployment.yaml

# 3. Deploy Grafana
kubectl apply -f infra/grafana-deployment.yaml

# 4. Verify connectivity
curl http://prometheus:9090/-/healthy
curl http://alertmanager:9093/-/healthy
curl http://grafana:3000/api/health
```

**Code Setup**:
```bash
# 1. Create validation directory structure
cd docs/ontology/runtime-kg
mkdir -p queries/validation/{invariant,consistency,config}
mkdir -p infra/{prometheus,alertmanager,grafana}
mkdir -p test-corpus

# 2. Create base files
touch queries/validation/base.py
touch queries/validation/invariant/orphaned_lsps.py
touch queries/validation/runner.py
touch infra/requirements-phase2.txt
```

**Week 9 Day 1 Deliverable**:
- [ ] Prometheus, Alertmanager, Grafana deployed
- [ ] Connectivity verified
- [ ] Directory structure created
- [ ] First validation query skeleton implemented

---

**Status**: Ready to begin Week 9 implementation  
**Next**: Deploy infrastructure and implement first 2 validation queries  
**Goal**: Complete Phase 2 in 8 weeks with 90%+ detection accuracy

---

**Document Version**: 2.0 (Refined)  
**Last Updated**: 2026-05-07  
**Author**: Claude Code AI Assistant  
**Review**: Pending user approval
