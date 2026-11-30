# Phase 2: Automated Validation - Implementation Plan

**Start Date**: 2026-05-07  
**Project**: OVN-Kubernetes Runtime Knowledge Graph - Phase 2  
**Duration**: 8 weeks (May 7 - July 2, 2026)  
**Goal**: Continuous cluster validation with automated detection of invariant violations

---

## Executive Summary

Phase 2 builds on the Phase 1 MVP (must-gather import pipeline) to enable **continuous automated validation** of OVN-Kubernetes clusters. The system will detect configuration errors, resource leaks, and inconsistencies before they cause outages.

**Key Deliverables:**
- 15+ validation queries detecting common cluster issues
- Kubernetes CronJob for scheduled validation
- Alertmanager integration for notifications
- Grafana dashboard for validation metrics
- Automated report generation
- Validation on 10+ real must-gather samples

**Success Criteria**: Detect 90%+ of known invariant violations in test corpus

---

## Background: Phase 1 Accomplishments

Phase 1 delivered a complete end-to-end pipeline:
- ✅ 3 data extractors (K8s, OVN NBDB, OVN SBDB)
- ✅ Must-gather parser and Neo4j loader
- ✅ OWL ontology → Neo4j schema converter
- ✅ 10 debugging queries for troubleshooting
- ✅ CLI tool for query execution
- ✅ Comprehensive documentation
- ✅ 82 unit tests (100% passing)
- ✅ Integration test with real must-gather
- ✅ Neo4j 5.x compatibility fixes

**Limitations of Phase 1:**
- Manual execution required (no automation)
- No alerting on detected issues
- No historical trend tracking
- Limited query library (10 queries)
- No scheduled validation

**Phase 2 Addresses:**
- Automated scheduled validation
- Alert notifications for violations
- Metrics and dashboards for trends
- Expanded query library (15+ queries)
- Testing on diverse cluster states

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
└──────────────┘            │ - Orphan     │          └──────────────┘
                            │   detection  │
                            └──────┬───────┘
                                   │
                                   ▼
                            ┌──────────────┐          ┌──────────────┐
                            │ Neo4j        │          │ Grafana      │
                            │ Knowledge    │────────▶ │ Dashboard    │
                            │ Graph        │          │              │
                            └──────────────┘          │ - Metrics    │
                                                      │ - Trends     │
                                                      │ - History    │
                                                      └──────────────┘

4. SCHEDULING
┌──────────────┐
│ Kubernetes   │
│ CronJob      │────────────▶ Trigger validation every N hours
│              │
│ - Daily      │
│ - On-demand  │
└──────────────┘
```

---

## Phase 2 Detailed Schedule

### Week 9-10: Validation Query Library (15+ Queries)

**Goal**: Expand from 10 debugging queries to 15+ validation queries covering common failure modes

**Deliverables:**

#### Week 9: Invariant Validation Queries (7 queries)
1. **orphaned_lsps_validation** - LSPs without matching pods (resource leak)
2. **orphaned_pods_validation** - Pods without LSPs (networking failure)
3. **duplicate_ips_validation** - Multiple pods with same IP (conflict)
4. **missing_nat_rules_validation** - Pods requiring SNAT but no NAT entry
5. **acl_policy_mismatch_validation** - NetworkPolicy exists but no ACLs created
6. **port_group_consistency_validation** - Port groups with dangling LSP references
7. **chassis_binding_validation** - PortBindings referencing non-existent Chassis

**Technical Approach:**
```cypher
// Example: Orphaned LSPs validation
MATCH (lsp:LogicalSwitchPort)
WHERE NOT (lsp)<-[:MAPPED_TO]-(:Pod)
  AND lsp.type = 'local'
  AND NOT lsp.name STARTS WITH 'etor-'
  AND NOT lsp.name STARTS WITH 'stor-'
RETURN lsp.uuid, lsp.name, lsp.addresses
```

**Output Format:**
```json
{
  "query": "orphaned_lsps_validation",
  "status": "FAIL",
  "violations": 3,
  "severity": "WARNING",
  "details": [
    {
      "lsp_uuid": "abc123...",
      "lsp_name": "default_nginx-abc123",
      "issue": "LSP exists but pod not found"
    }
  ],
  "remediation": "Check if pod was recently deleted or controller sync failed"
}
```

#### Week 10: Cross-Layer Consistency Queries (8 queries)
8. **nbdb_sbdb_sync_validation** - NBDB LSPs exist in SBDB PortBindings
9. **datapath_binding_validation** - All LogicalSwitches have Datapath Bindings
10. **router_port_connectivity_validation** - All LogicalRouterPorts have valid peer ports
11. **load_balancer_backend_validation** - LoadBalancer VIPs point to existing pods
12. **egress_ip_assignment_validation** - EgressIP assignments are unique per namespace
13. **network_policy_coverage_validation** - All pods with network-policy annotations have ACLs
14. **service_endpoint_validation** - Service selectors match existing pods
15. **chassis_node_mapping_validation** - All Chassis map to K8s Nodes

**File Structure:**
```
docs/ontology/runtime-kg/
├── queries/
│   ├── validation/
│   │   ├── invariant_checks.py       # Queries 1-7
│   │   ├── consistency_checks.py     # Queries 8-15
│   │   ├── validation_runner.py      # Execute all validations
│   │   └── README.md
│   └── debug_queries.py              # Existing Phase 1 queries
```

**Testing:**
- Unit tests for each query
- Fixtures with known violations
- Verify correct detection rate (90%+ target)

---

### Week 11: Kubernetes CronJob for Scheduled Validation

**Goal**: Deploy validation as a Kubernetes CronJob that runs periodically

**Deliverables:**

1. **Docker Container Image**
   - `Dockerfile` for validation runner
   - Includes Python 3.9+, Neo4j driver, query libraries
   - Base image: `python:3.9-slim`

2. **Kubernetes Manifests**
   - `validation-cronjob.yaml` - CronJob definition
   - `validation-configmap.yaml` - Query configuration
   - `validation-secret.yaml` - Neo4j credentials
   - `validation-rbac.yaml` - ServiceAccount, Role, RoleBinding

3. **Validation Runner Script**
   - `run_validation.py` - Main entrypoint
   - Connects to Neo4j
   - Executes all 15 validation queries
   - Outputs results to JSON
   - Posts results to metrics endpoint

**CronJob Example:**
```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: ovnk-validation
  namespace: ovn-kubernetes
spec:
  schedule: "0 */6 * * *"  # Every 6 hours
  jobTemplate:
    spec:
      template:
        spec:
          serviceAccountName: ovnk-validator
          containers:
          - name: validator
            image: quay.io/ovn-k/validation-runner:v1.0
            env:
            - name: NEO4J_URL
              value: "bolt://neo4j.ovn-kubernetes.svc:7687"
            - name: NEO4J_PASSWORD
              valueFrom:
                secretKeyRef:
                  name: neo4j-credentials
                  key: password
            - name: ALERTMANAGER_URL
              value: "http://alertmanager:9093"
            volumeMounts:
            - name: validation-config
              mountPath: /etc/validation
          volumes:
          - name: validation-config
            configMap:
              name: validation-queries
          restartPolicy: OnFailure
```

**Configuration:**
```yaml
# validation-configmap.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: validation-queries
data:
  config.json: |
    {
      "queries": [
        {"name": "orphaned_lsps_validation", "severity": "WARNING", "enabled": true},
        {"name": "orphaned_pods_validation", "severity": "CRITICAL", "enabled": true},
        {"name": "duplicate_ips_validation", "severity": "CRITICAL", "enabled": true},
        ...
      ],
      "thresholds": {
        "orphaned_lsps_max": 5,
        "orphaned_pods_max": 0
      }
    }
```

**Testing:**
- Deploy to test cluster
- Verify CronJob runs successfully
- Check Pod logs for validation output
- Test with intentional violations

---

### Week 12: Alertmanager Integration

**Goal**: Send alerts when validation queries detect violations

**Deliverables:**

1. **Alertmanager Configuration**
   - Route configuration for OVN-K validation alerts
   - Severity-based routing (CRITICAL → PagerDuty, WARNING → Slack)
   - Alert grouping and throttling

2. **Alert Posting Module**
   - `alertmanager_client.py` - Post alerts to Alertmanager
   - Alert formatting (title, description, labels, annotations)
   - Retry logic and error handling

3. **Alert Templates**
   - Templates for each validation query type
   - Include remediation steps
   - Link to relevant documentation

**Alert Format:**
```json
[
  {
    "labels": {
      "alertname": "OrphanedLSPsDetected",
      "severity": "warning",
      "cluster": "prod-cluster-01",
      "component": "ovn-kubernetes"
    },
    "annotations": {
      "summary": "3 orphaned LogicalSwitchPorts detected",
      "description": "Found 3 LSPs without corresponding pods. This may indicate controller sync failure or pod deletion without cleanup.",
      "lsp_names": "default_nginx-abc, kube-system_dns-xyz",
      "remediation": "1. Check ovnkube-master logs for sync errors\n2. Run: oc exec ovnkube-master -- ovn-nbctl show\n3. See: https://docs.ovn-k.io/troubleshooting/orphaned-resources",
      "query": "orphaned_lsps_validation",
      "runbook_url": "https://runbooks.ovn-k.io/orphaned-lsps"
    }
  }
]
```

**Integration Points:**
- Prometheus Alertmanager HTTP API
- Slack webhook (via Alertmanager)
- Email notifications (via Alertmanager)
- PagerDuty integration (for CRITICAL alerts)

**Testing:**
- Test alert firing for each validation query
- Verify routing to correct channels
- Test alert silencing and acknowledgment

---

### Week 13: Metrics Dashboard (Grafana)

**Goal**: Visualize validation results and track trends over time

**Deliverables:**

1. **Prometheus Metrics Exporter**
   - `validation_metrics.py` - Export validation results as Prometheus metrics
   - Metrics endpoint: `/metrics` on port 8080
   - Deploy as sidecar to validation runner

2. **Metrics Definitions**
   ```
   # Validation query result count
   ovnk_validation_violations_total{query="orphaned_lsps_validation",severity="warning"} 3
   
   # Validation run status
   ovnk_validation_run_status{status="success"} 1
   ovnk_validation_run_duration_seconds 12.5
   ovnk_validation_last_run_timestamp 1683123456
   
   # Per-query metrics
   ovnk_validation_query_violations{query="duplicate_ips_validation"} 0
   ovnk_validation_query_duration_seconds{query="nbdb_sbdb_sync_validation"} 2.1
   ```

3. **Grafana Dashboard JSON**
   - Dashboard template: `grafana-validation-dashboard.json`
   - Panels:
     - Validation run history (success/failure timeline)
     - Violations by query (heatmap)
     - Violation trends (time series)
     - Top 10 violated queries (bar chart)
     - Cluster health score (single stat)
     - Alert firing rate (graph)

4. **Dashboard Sections:**
   - **Overview**: Cluster health score, recent violations, alert count
   - **Invariant Violations**: Orphaned resources, duplicate IPs, missing NAT rules
   - **Consistency Checks**: NBDB-SBDB sync, datapath bindings, chassis mappings
   - **Historical Trends**: 7-day, 30-day, 90-day violation trends
   - **Performance**: Query execution time, validation run duration

**Dashboard Preview:**
```
┌─────────────────────────────────────────────────────────────┐
│ OVN-Kubernetes Cluster Validation Dashboard                │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  Cluster Health:  98.5%  │  Last Run: 2h ago  │  Alerts: 2 │
│                                                             │
├─────────────────────────────────────────────────────────────┤
│  Violations (Last 7 Days)                                   │
│  ┌─────────────────────────────────────────────────────┐   │
│  │                           ▁▃▅▇█                      │   │
│  │                       ▁▃▅▇█  ▃▇                      │   │
│  │                   ▁▃▅▇█      ▃                       │   │
│  │  Mon  Tue  Wed  Thu  Fri  Sat  Sun                  │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                             │
│  Current Violations:                                        │
│  - Orphaned LSPs: 3 (WARNING)                              │
│  - NBDB-SBDB Sync: 1 (WARNING)                             │
│  - All other checks: PASS                                   │
└─────────────────────────────────────────────────────────────┘
```

**Testing:**
- Deploy Grafana dashboard
- Verify metrics are scraped by Prometheus
- Test dashboard refresh and time range selection
- Validate drill-down functionality

---

### Week 14: Validation Report Generator

**Goal**: Generate human-readable validation reports for SREs

**Deliverables:**

1. **Report Generator Module**
   - `generate_validation_report.py` - Generate HTML/PDF/Markdown reports
   - Templates for different report types
   - Charts and visualizations (matplotlib/plotly)

2. **Report Types:**

   **Daily Summary Report** (Markdown):
   ```markdown
   # OVN-Kubernetes Validation Report
   **Cluster**: prod-cluster-01  
   **Date**: 2026-05-14  
   **Status**: ⚠️ 2 WARNINGS
   
   ## Summary
   - Total Validations: 15
   - Passed: 13 (87%)
   - Warnings: 2 (13%)
   - Critical: 0 (0%)
   
   ## Failed Validations
   
   ### ⚠️ Orphaned LSPs Detected
   **Severity**: WARNING  
   **Violations**: 3  
   **Details**:
   - `default_nginx-abc123` - No matching pod
   - `kube-system_dns-xyz456` - No matching pod
   - `openshift-ovn_router-789` - No matching pod
   
   **Remediation**:
   1. Check if pods were recently deleted
   2. Review ovnkube-master logs for sync errors
   3. Run: `oc exec ovnkube-master -- ovn-nbctl show`
   
   ### ⚠️ NBDB-SBDB Sync Mismatch
   **Severity**: WARNING  
   **Violations**: 1  
   **Details**:
   - LSP `default_web-123` exists in NBDB but missing PortBinding in SBDB
   
   **Remediation**:
   1. Check ovn-controller logs on relevant node
   2. Verify OVN southbound connection
   ```

   **Weekly Trend Report** (HTML):
   - Visualization of violations over 7 days
   - Top 5 most frequent violations
   - Cluster health score trend
   - Recommended actions

3. **Report Distribution:**
   - Email delivery (SMTP)
   - Slack posting (webhook)
   - S3 bucket upload (for archival)
   - In-cluster storage (ConfigMap)

4. **CLI Tool:**
   ```bash
   # Generate report for latest validation run
   python3 generate_validation_report.py --format html --output report.html
   
   # Generate report for specific date range
   python3 generate_validation_report.py \
     --start 2026-05-01 \
     --end 2026-05-14 \
     --format pdf \
     --output weekly-report.pdf
   
   # Email report
   python3 generate_validation_report.py \
     --format markdown \
     --email sre-team@example.com
   ```

**Testing:**
- Generate reports with sample data
- Verify all formats (HTML, PDF, Markdown)
- Test email delivery
- Validate chart rendering

---

### Week 15-16: Testing on 10+ Must-Gather Samples

**Goal**: Validate detection accuracy against known cluster issues

**Deliverables:**

1. **Test Corpus Collection**
   - Collect 10+ must-gather samples from:
     - Support cases with known issues
     - CI/CD test failures
     - Staged cluster failures (intentional violations)
     - Production incidents (anonymized)

2. **Test Categories:**
   - **Orphaned Resources** (3 samples)
     - Pods deleted but LSPs remain
     - LSPs without matching pods
     - PortBindings referencing deleted LSPs
   
   - **Configuration Errors** (3 samples)
     - NetworkPolicy without ACLs
     - Service selector not matching pods
     - EgressIP conflicts
   
   - **Sync Failures** (2 samples)
     - NBDB-SBDB inconsistencies
     - Missing datapath bindings
     - Chassis disconnections
   
   - **Resource Conflicts** (2 samples)
     - Duplicate IP assignments
     - Overlapping port group memberships

3. **Testing Methodology:**
   ```bash
   # For each must-gather sample:
   
   # 1. Import to Neo4j
   python3 parse_must_gather.py --input sample1/ --load-to-neo4j
   
   # 2. Run validation
   python3 run_validation.py --config validation-config.json --output results.json
   
   # 3. Compare with expected violations
   python3 test_validation_accuracy.py \
     --results results.json \
     --expected expected-violations.json
   
   # 4. Calculate metrics
   # - True Positives: violations correctly detected
   # - False Positives: violations incorrectly flagged
   # - False Negatives: violations missed
   # - Precision: TP / (TP + FP)
   # - Recall: TP / (TP + FN)
   ```

4. **Expected Violations Dataset:**
   ```json
   {
     "must_gather_id": "sample1-orphaned-lsps",
     "expected_violations": [
       {
         "query": "orphaned_lsps_validation",
         "violation_count": 3,
         "lsp_names": ["default_nginx-abc", "kube-system_dns-xyz", "openshift_router-123"]
       },
       {
         "query": "orphaned_pods_validation",
         "violation_count": 0
       }
     ]
   }
   ```

5. **Validation Accuracy Report:**
   ```
   Validation Accuracy Test Results
   ================================
   
   Test Corpus: 10 must-gather samples
   Total Expected Violations: 47
   
   Detection Results:
   - True Positives: 43 (91.5%)
   - False Positives: 2 (4.3%)
   - False Negatives: 4 (8.5%)
   
   Query-Level Accuracy:
   - orphaned_lsps_validation: 95% precision, 90% recall
   - orphaned_pods_validation: 100% precision, 100% recall
   - duplicate_ips_validation: 85% precision, 80% recall
   - nbdb_sbdb_sync_validation: 90% precision, 85% recall
   ...
   
   Success Criteria: ✅ PASSED (91.5% > 90% target)
   ```

6. **Documentation:**
   - `VALIDATION_TESTING_REPORT.md` - Test results and analysis
   - `test-corpus/README.md` - Description of each sample
   - `test-corpus/expected-violations.json` - Ground truth data

**Testing:**
- Run full validation suite on all 10 samples
- Calculate precision and recall for each query
- Identify false positives for query refinement
- Document any samples with <90% accuracy

---

## Success Criteria

### Functional Requirements
- [ ] 15+ validation queries implemented and tested
- [ ] Kubernetes CronJob runs successfully on schedule
- [ ] Alerts fire correctly for detected violations
- [ ] Grafana dashboard displays validation metrics
- [ ] Reports generated in HTML, PDF, and Markdown formats
- [ ] 90%+ detection accuracy on test corpus

### Performance Requirements
- [ ] Validation run completes in <5 minutes (100-node cluster)
- [ ] Query execution time <10 seconds per query
- [ ] Alert delivery latency <30 seconds
- [ ] Dashboard refresh time <5 seconds

### Reliability Requirements
- [ ] CronJob succeeds 99%+ of runs
- [ ] No false positive rate >5%
- [ ] No missed critical violations (false negative rate <2% for CRITICAL)

---

## Technical Stack

### New Dependencies
- **Prometheus Python Client**: Metrics export
- **Alertmanager Python Client**: Alert posting
- **Grafana**: Dashboard and visualization
- **ReportLab**: PDF generation
- **Matplotlib**: Chart generation
- **Jinja2**: Report templating

### Infrastructure Requirements
- **Neo4j**: Already deployed (Phase 1)
- **Prometheus**: Metrics collection
- **Alertmanager**: Alert routing
- **Grafana**: Dashboard hosting
- **Container Registry**: quay.io for validation runner image

---

## Risks and Mitigations

### Risk 1: False Positives Erode Trust
**Problem**: Too many false positive alerts cause alert fatigue

**Mitigation**:
- Set conservative thresholds initially
- Allow per-query threshold customization
- Implement alert throttling/grouping
- Weekly review and tuning based on feedback

### Risk 2: Performance Degradation on Large Clusters
**Problem**: Validation queries slow on 1000+ node clusters

**Mitigation**:
- Add query timeouts
- Optimize Cypher queries with EXPLAIN
- Use Neo4j indexes on key properties
- Implement query result caching

### Risk 3: Alert Routing Misconfiguration
**Problem**: Critical alerts not reaching on-call engineer

**Mitigation**:
- Test all alert routes in staging
- Implement heartbeat/watchdog alerts
- Document escalation procedures
- Provide manual trigger for testing

---

## Deliverables Summary

### Code
- `queries/validation/` - 15+ validation query modules
- `validation-runner/` - Docker image and K8s manifests
- `alertmanager-client/` - Alert posting library
- `metrics-exporter/` - Prometheus metrics exporter
- `report-generator/` - Report generation tool

### Documentation
- `VALIDATION_QUERIES.md` - Query catalog and descriptions
- `DEPLOYMENT.md` - CronJob deployment guide
- `ALERTING.md` - Alert configuration guide
- `DASHBOARD.md` - Grafana dashboard user guide
- `VALIDATION_TESTING_REPORT.md` - Test results

### Infrastructure
- CronJob YAML manifests
- Grafana dashboard JSON
- Prometheus scrape config
- Alertmanager routing config

---

## Timeline

| Week | Deliverable | Owner | Status |
|------|-------------|-------|--------|
| 9 | Invariant validation queries (7) | TBD | Not Started |
| 10 | Consistency validation queries (8) | TBD | Not Started |
| 11 | Kubernetes CronJob deployment | TBD | Not Started |
| 12 | Alertmanager integration | TBD | Not Started |
| 13 | Grafana dashboard | TBD | Not Started |
| 14 | Report generator | TBD | Not Started |
| 15-16 | Testing on 10+ samples | TBD | Not Started |

---

## Next Steps

### Immediate Actions (Week 9 - Day 1)
1. [ ] Set up Prometheus and Alertmanager in test environment
2. [ ] Create `queries/validation/` directory structure
3. [ ] Implement first 2 invariant validation queries
4. [ ] Write unit tests for validation queries
5. [ ] Test queries against Phase 1 test fixtures

### Week 9 Deliverable
- [ ] 7 invariant validation queries implemented
- [ ] Unit tests passing
- [ ] Tested with sample violations
- [ ] Documentation for each query

---

**Status**: Ready to begin implementation  
**Next**: Set up validation query framework and implement first queries
