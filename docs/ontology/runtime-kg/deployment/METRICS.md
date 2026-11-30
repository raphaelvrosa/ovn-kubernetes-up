# OVN-Kubernetes Validation Metrics

**Phase**: Phase 2 - Automated Validation  
**Week**: Week 12  
**Status**: Production Ready

---

## Overview

The validation runner exports Prometheus metrics for monitoring validation health, tracking violations over time, and alerting on cluster state issues.

### Metrics Endpoint

- **Port**: 8000 (default, configurable)
- **Path**: `/metrics`
- **Format**: Prometheus text exposition format
- **Scrape interval**: 30 seconds (ServiceMonitor)

---

## Available Metrics

### Run-Level Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnk_validation_run_status` | Gauge | cluster | Validation run status (1=success, 0=failure) |
| `ovnk_validation_run_timestamp` | Gauge | cluster | Unix timestamp of last validation run |
| `ovnk_validation_run_duration_seconds` | Gauge | cluster | Total duration of validation run |
| `ovnk_validation_queries_total` | Gauge | cluster | Total queries executed in last run |
| `ovnk_validation_queries_passed` | Gauge | cluster | Number of queries that passed |
| `ovnk_validation_queries_failed` | Gauge | cluster | Number of queries that failed |
| `ovnk_validation_queries_errors` | Gauge | cluster | Number of queries that errored |
| `ovnk_validation_total_violations` | Gauge | cluster | Total violations found in last run |

### Query-Level Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnk_validation_violations_total` | Counter | cluster, query, severity, category | Cumulative violations by query |
| `ovnk_validation_query_duration_seconds` | Histogram | cluster, query, category | Query execution time distribution |

### Cluster Metadata

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `ovnk_validation_cluster_info` | Info | cluster_name, component, subsystem | Cluster identification |

---

## Example Queries

### PromQL Queries

**Total violations in last 24 hours**:
```promql
increase(ovnk_validation_violations_total[24h])
```

**Critical violations rate**:
```promql
rate(ovnk_validation_violations_total{severity="CRITICAL"}[5m])
```

**Query success rate**:
```promql
(ovnk_validation_queries_passed / ovnk_validation_queries_total) * 100
```

**P99 query latency**:
```promql
histogram_quantile(0.99, 
  rate(ovnk_validation_query_duration_seconds_bucket[5m])
)
```

**Violations by query**:
```promql
sum by (query) (ovnk_validation_violations_total)
```

**Failed queries**:
```promql
ovnk_validation_queries_failed > 0
```

**Time since last validation run**:
```promql
time() - ovnk_validation_run_timestamp
```

---

## Alert Rules

The `validation-prometheusrule.yaml` defines 10 alert rules:

### Critical Alerts

1. **OVNKCriticalViolations**: Critical severity violations detected
   - Fires when: Critical violations > 0 for 5 minutes
   - Indicates: Pods without networking, IP conflicts, policies not enforced

2. **OVNKOrphanedPodsDetected**: Pods without network connectivity
   - Fires when: Orphaned pods > 0 for 10 minutes
   - Indicates: Pods have no LSP, cannot communicate

### Warning Alerts

3. **OVNKValidationRunFailed**: Validation run status is failure
   - Fires when: run_status == 0 for 5 minutes
   - Indicates: Queries failed or errored

4. **OVNKHighViolationCount**: High number of total violations
   - Fires when: Total violations > 50 for 10 minutes
   - Indicates: Cluster state degradation

5. **OVNKMultipleQueriesFailing**: Multiple queries failing
   - Fires when: Failed queries > 3 for 10 minutes
   - Indicates: Widespread issues or connectivity problems

6. **OVNKValidationQueriesErroring**: Queries encountering errors
   - Fires when: Error count > 0 for 5 minutes
   - Indicates: Timeout, connectivity, or query bugs

7. **OVNKValidationStale**: No validation run in 24 hours
   - Fires when: Last run > 24 hours ago for 1 hour
   - Indicates: CronJob suspended or failing

8. **OVNKNBDBSBDBSyncIssue**: NBDB-SBDB synchronization problems
   - Fires when: Sync violations > 10 for 15 minutes
   - Indicates: ovn-northd or ovn-controller issues

### Info Alerts

9. **OVNKValidationQuerySlow**: Query taking too long
   - Fires when: P99 latency > 60s for 15 minutes
   - Indicates: Need to increase timeout or optimize query

---

## Grafana Dashboard (Week 13)

**Coming in Week 13**: Pre-built Grafana dashboard with panels for:
- Violation trends (time series)
- Query performance heatmap
- Cluster health score
- Alert history
- Top violations table

---

## Deployment

### Enable Metrics in CronJob

Metrics are enabled by default in `validation-cronjob.yaml`:

```yaml
env:
- name: ENABLE_METRICS
  value: "true"
- name: METRICS_PORT
  value: "8000"

args:
- "--enable-metrics"
- "--metrics-port=8000"

ports:
- name: metrics
  containerPort: 8000
```

### ServiceMonitor

Tells Prometheus to scrape validation pods:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: ovnk-validator
  namespace: ovn-kubernetes
spec:
  selector:
    matchLabels:
      app: ovnk-validator
  endpoints:
  - port: metrics
    interval: 30s
    path: /metrics
```

### PrometheusRule

Defines alert rules:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: ovnk-validation-alerts
  namespace: ovn-kubernetes
spec:
  groups:
  - name: ovnk-validation
    rules:
    - alert: OVNKCriticalViolations
      expr: sum(ovnk_validation_violations_total{severity="CRITICAL"}) > 0
      ...
```

### Deploy All Resources

```bash
cd deployment/k8s
oc apply -k .
```

---

## Verification

### Check Metrics HTTP Server

```bash
# Get validation pod
POD=$(oc get pods -n ovn-kubernetes -l app=ovnk-validator --no-headers | head -1 | awk '{print $1}')

# Port-forward
oc port-forward $POD 8000:8000 -n ovn-kubernetes

# Fetch metrics
curl http://localhost:8000/metrics | grep ovnk_validation
```

### Check Prometheus Scraping

```bash
# Port-forward to Prometheus
oc port-forward -n openshift-monitoring prometheus-k8s-0 9090:9090

# Open Prometheus UI
open http://localhost:9090

# Query: ovnk_validation_run_status
# Should see data if scraping is working
```

### Check ServiceMonitor

```bash
# Verify ServiceMonitor exists
oc get servicemonitor ovnk-validator -n ovn-kubernetes

# Check Prometheus targets
# In Prometheus UI: Status → Targets
# Look for: ovn-kubernetes/ovnk-validator/0
```

### Check Alert Rules

```bash
# Verify PrometheusRule exists
oc get prometheusrule ovnk-validation-alerts -n ovn-kubernetes

# Check rules in Prometheus UI
# Alerts → View all alerts
# Look for: OVNKValidationRunFailed, OVNKCriticalViolations, etc.
```

### Trigger Test Alert

```bash
# Force a validation failure to trigger alerts
oc create job --from=cronjob/ovnk-validation test-failure -n ovn-kubernetes

# Modify ConfigMap to set impossible threshold
oc edit configmap validation-queries -n ovn-kubernetes
# Set orphaned_pods_validation threshold to -1

# Wait for alert to fire (check Prometheus Alerts page)
```

---

## Metric Labels

### Common Labels

All metrics include:
- `cluster`: Cluster name (from `--cluster-name` arg)

### Query-Specific Labels

`ovnk_validation_violations_total` and `ovnk_validation_query_duration_seconds`:
- `query`: Query name (e.g., `orphaned_lsps_validation`)
- `category`: Query category (invariant, consistency, configuration, security, performance, infrastructure)
- `severity`: Violation severity (CRITICAL, WARNING, INFO)

---

## Example Metrics Output

```prometheus
# HELP ovnk_validation_run_status Validation run status (1=success, 0=failure)
# TYPE ovnk_validation_run_status gauge
ovnk_validation_run_status{cluster="production-cluster"} 1.0

# HELP ovnk_validation_run_timestamp Unix timestamp of last validation run
# TYPE ovnk_validation_run_timestamp gauge
ovnk_validation_run_timestamp{cluster="production-cluster"} 1715097600.0

# HELP ovnk_validation_queries_total Total validation queries executed in last run
# TYPE ovnk_validation_queries_total gauge
ovnk_validation_queries_total{cluster="production-cluster"} 15.0

# HELP ovnk_validation_queries_passed Number of validation queries that passed
# TYPE ovnk_validation_queries_passed gauge
ovnk_validation_queries_passed{cluster="production-cluster"} 12.0

# HELP ovnk_validation_queries_failed Number of validation queries that failed
# TYPE ovnk_validation_queries_failed gauge
ovnk_validation_queries_failed{cluster="production-cluster"} 3.0

# HELP ovnk_validation_total_violations Total violations found in last validation run
# TYPE ovnk_validation_total_violations gauge
ovnk_validation_total_violations{cluster="production-cluster"} 7.0

# HELP ovnk_validation_violations_total Total violations detected by validation queries
# TYPE ovnk_validation_violations_total counter
ovnk_validation_violations_total{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation",severity="WARNING"} 3.0
ovnk_validation_violations_total{category="invariant",cluster="production-cluster",query="duplicate_ips_validation",severity="CRITICAL"} 2.0

# HELP ovnk_validation_query_duration_seconds Validation query execution time in seconds
# TYPE ovnk_validation_query_duration_seconds histogram
ovnk_validation_query_duration_seconds_bucket{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation",le="0.1"} 0.0
ovnk_validation_query_duration_seconds_bucket{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation",le="0.5"} 1.0
ovnk_validation_query_duration_seconds_bucket{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation",le="1.0"} 1.0
ovnk_validation_query_duration_seconds_bucket{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation",le="+Inf"} 1.0
ovnk_validation_query_duration_seconds_sum{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation"} 0.245
ovnk_validation_query_duration_seconds_count{category="invariant",cluster="production-cluster",query="orphaned_lsps_validation"} 1.0
```

---

## Troubleshooting

### Metrics Not Appearing

**Symptoms**: No metrics at `/metrics` endpoint

**Checks**:
```bash
# Check pod logs for errors
oc logs -l app=ovnk-validator -n ovn-kubernetes | grep metrics

# Common issues:
# - Port 8000 already in use (change METRICS_PORT)
# - HTTP server failed to start (check permissions)
# - --enable-metrics flag missing (check CronJob args)
```

### Prometheus Not Scraping

**Symptoms**: Metrics endpoint works but no data in Prometheus

**Checks**:
```bash
# Verify ServiceMonitor exists
oc get servicemonitor ovnk-validator -n ovn-kubernetes

# Check Service exists
oc get svc ovnk-validator-metrics -n ovn-kubernetes

# Check Prometheus Operator is running
oc get pods -n openshift-monitoring | grep prometheus-operator

# Check Prometheus targets in UI
# Status → Targets → look for ovnk-validator
# If missing, check ServiceMonitor label selectors
```

### Alert Rules Not Loading

**Symptoms**: PrometheusRule exists but rules not in Prometheus

**Checks**:
```bash
# Verify PrometheusRule
oc get prometheusrule ovnk-validation-alerts -n ovn-kubernetes -o yaml

# Check Prometheus Operator logs
oc logs -n openshift-monitoring -l app.kubernetes.io/name=prometheus-operator

# Common issues:
# - Invalid PromQL syntax (check rule expr)
# - Label selector mismatch (check prometheus: k8s label)
# - Namespace not monitored by Prometheus
```

### Alerts Not Firing

**Symptoms**: Rules loaded but alerts never fire

**Checks**:
```bash
# Check alert definition in Prometheus UI
# Alerts → find your alert → check query

# Test query directly:
# Query: ovnk_validation_run_status
# Should return data

# Check 'for' duration:
# Alert may need to be true for 5m-15m before firing

# Check Alertmanager is configured:
oc get alertmanager -n openshift-monitoring
```

---

## Integration with Existing Monitoring

### OpenShift Monitoring Stack

If using OpenShift's built-in monitoring:

1. **ServiceMonitor** automatically discovered
2. **PrometheusRule** automatically loaded
3. **Alerts** routed through Alertmanager
4. **Grafana** dashboards available (Week 13)

### Custom Prometheus

If using custom Prometheus deployment:

1. Update ServiceMonitor label selectors to match your Prometheus
2. Ensure Prometheus has permissions to scrape ovn-kubernetes namespace
3. Configure Alertmanager routing for ovnk_validation alerts

---

## Best Practices

### Metric Retention

- **Prometheus**: Default 15 days (increase for long-term trends)
- **Thanos/Cortex**: Use for long-term metric storage
- **Grafana**: Create dashboard snapshots for reports

### Alert Tuning

- **Start conservative**: Use provided thresholds, tune based on your cluster
- **Avoid alert fatigue**: Adjust `for` duration to reduce noise
- **Correlate alerts**: Group related alerts (e.g., NBDB sync + query errors)

### Dashboard Best Practices

- **Multiple time ranges**: 1h, 6h, 24h, 7d views
- **Cluster comparison**: Compare multiple clusters side-by-side
- **Drill-down**: Link to validation pod logs from panels

---

## Next Steps

**Week 13**: Grafana Dashboard
- Pre-built dashboard JSON
- Violation trends visualization
- Query performance heatmap
- Cluster health score
- Alert history panel

---

## References

- **Prometheus Metrics**: https://prometheus.io/docs/concepts/metric_types/
- **PromQL**: https://prometheus.io/docs/prometheus/latest/querying/basics/
- **ServiceMonitor**: https://github.com/prometheus-operator/prometheus-operator/blob/main/Documentation/user-guides/getting-started.md
- **PrometheusRule**: https://github.com/prometheus-operator/prometheus-operator/blob/main/Documentation/user-guides/alerting.md
- **Alertmanager**: https://prometheus.io/docs/alerting/latest/alertmanager/
