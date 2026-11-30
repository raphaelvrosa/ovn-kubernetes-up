# OVN-Kubernetes Validation Grafana Dashboard

**Phase**: Phase 2 - Automated Validation  
**Week**: Week 13  
**Status**: Production Ready

---

## Overview

Pre-built Grafana dashboard for visualizing OVN-Kubernetes validation metrics. Provides real-time and historical views of validation health, violations, query performance, and alerting status.

### Dashboard Features

- **Multi-cluster support** with cluster selector variable
- **Auto-refresh** every 5 minutes
- **Time range selector** (1h, 6h, 24h, 7d, 30d)
- **10 visualization panels** across 4 categories
- **Drill-down capability** to validation pod logs
- **Responsive layout** adapts to screen size

---

## Dashboard Sections

### 1. Overview (4 panels)

**Cluster Health Score** (Gauge)
- Formula: `(queries_passed / queries_total) * 100`
- Thresholds:
  - Red: 0-70%
  - Orange: 70-85%
  - Yellow: 85-95%
  - Green: 95-100%
- Shows overall validation health

**Total Violations** (Stat)
- Current total violations from last run
- Color-coded by severity
- Mini trend graph showing recent history

**Query Status Distribution** (Pie Chart)
- Passed queries (green)
- Failed queries (orange)
- Errored queries (red)
- Shows percentage breakdown

**Time Since Last Run** (Stat)
- Seconds since last validation run
- Thresholds:
  - Green: < 6 hours
  - Yellow: 6-12 hours
  - Orange: 12-24 hours
  - Red: > 24 hours

---

### 2. Violation Trends (3 panels)

**Total Violations Over Time** (Time Series)
- Total violations per cluster
- Shows trend over selected time range
- Legend shows: last, max, mean
- Multi-cluster comparison support

**Violations by Severity** (Stacked Time Series)
- CRITICAL violations (red)
- WARNING violations (orange)
- Stacked area chart
- Shows severity distribution over time

**Violations by Category** (Stacked Time Series)
- Invariant, Consistency, Configuration, Security, Performance, Infrastructure
- Stacked area chart
- Identifies problem areas

---

### 3. Query Performance (2 panels)

**Query Duration Heatmap**
- Histogram heatmap of query execution times
- X-axis: Time
- Y-axis: Duration buckets (0.1s to 300s)
- Color intensity: Query frequency
- Identifies slow queries and patterns

**Query Duration (p99)** (Time Series)
- 99th percentile latency per query
- One line per query
- Legend shows: last, max, mean
- Helps identify queries needing optimization

---

### 4. Top Violations & Query Details (1 panel)

**Top Violations by Query** (Table)
- Top 15 queries by violation count
- Columns: Query, Severity, Category, Violations
- Color-coded violation count (gradient)
- Sortable by any column
- Click to drill-down (future enhancement)

---

## Dashboard Variables

### Datasource Variable

- **Name**: `datasource`
- **Type**: Datasource
- **Query**: `prometheus`
- **Purpose**: Select Prometheus datasource
- **Default**: Auto-detected Prometheus

### Cluster Variable

- **Name**: `cluster`
- **Type**: Query
- **Query**: `label_values(ovnk_validation_run_status, cluster)`
- **Multi-select**: Yes
- **Include All**: Yes
- **Purpose**: Filter by cluster(s)
- **Default**: All clusters

---

## Deployment Options

### Option 1: Grafana Operator (Recommended)

For clusters with Grafana Operator installed:

```bash
# Deploy GrafanaDashboard CRD
oc apply -f deployment/k8s/grafana-dashboard.yaml

# Dashboard automatically appears in Grafana
# No manual import needed
```

**Requirements**:
- Grafana Operator v4.0+
- GrafanaDashboard CRD installed
- Grafana instance with label `dashboards: cluster`

**Verification**:
```bash
# Check GrafanaDashboard resource
oc get grafanadashboard ovnk-validation-dashboard -n ovn-kubernetes

# Check Grafana Operator logs
oc logs -n grafana-operator deployment/grafana-operator
```

---

### Option 2: Manual Import

For clusters without Grafana Operator:

**Step 1: Access Grafana**
```bash
# Port-forward to Grafana
oc port-forward -n grafana svc/grafana 3000:3000

# Or get route
oc get route grafana -n grafana
```

**Step 2: Import Dashboard**
1. Open Grafana UI: `http://localhost:3000`
2. Login (default: admin/admin)
3. Navigate to: **Dashboards** → **Import**
4. Click: **Upload JSON file**
5. Select: `deployment/grafana/ovnk-validation-dashboard.json`
6. Configure:
   - **Name**: OVN-Kubernetes Validation Dashboard
   - **Folder**: OVN-Kubernetes (or create new)
   - **UID**: `ovnk-validation`
   - **Prometheus datasource**: Select your Prometheus
7. Click: **Import**

**Step 3: Verify**
- Dashboard appears in Grafana
- Panels load with data
- Variables work (cluster selector)

---

### Option 3: ConfigMap with Sidecar

For Grafana with dashboard sidecar (common in Helm charts):

```bash
# Create ConfigMap with label
oc apply -f - <<EOF
apiVersion: v1
kind: ConfigMap
metadata:
  name: ovnk-validation-dashboard
  namespace: grafana
  labels:
    grafana_dashboard: "1"
data:
  ovnk-validation-dashboard.json: |
    $(cat deployment/grafana/ovnk-validation-dashboard.json)
EOF

# Sidecar automatically loads dashboard
# Check Grafana logs for confirmation
```

---

## Dashboard Customization

### Change Refresh Interval

Edit dashboard JSON or in Grafana UI:
```json
"refresh": "5m"  // Options: "", "5m", "15m", "30m", "1h"
```

### Change Default Time Range

```json
"time": {
  "from": "now-24h",  // Options: now-1h, now-6h, now-7d, now-30d
  "to": "now"
}
```

### Add Custom Panel

Example: Add validation run duration panel:

```json
{
  "datasource": {
    "type": "prometheus",
    "uid": "$datasource"
  },
  "targets": [
    {
      "expr": "ovnk_validation_run_duration_seconds{cluster=~\"$cluster\"}",
      "refId": "A"
    }
  ],
  "title": "Validation Run Duration",
  "type": "timeseries"
}
```

### Modify Thresholds

Example: Change health score thresholds:

```json
"thresholds": {
  "mode": "absolute",
  "steps": [
    { "color": "red", "value": null },
    { "color": "orange", "value": 80 },  // Changed from 70
    { "color": "yellow", "value": 90 },  // Changed from 85
    { "color": "green", "value": 98 }    // Changed from 95
  ]
}
```

---

## Panel Queries Reference

### Cluster Health Score
```promql
(ovnk_validation_queries_passed{cluster=~"$cluster"} / ovnk_validation_queries_total{cluster=~"$cluster"}) * 100
```

### Total Violations
```promql
ovnk_validation_total_violations{cluster=~"$cluster"}
```

### Violations by Severity
```promql
sum by (severity) (increase(ovnk_validation_violations_total{cluster=~"$cluster"}[$__range]))
```

### Violations by Category
```promql
sum by (category) (increase(ovnk_validation_violations_total{cluster=~"$cluster"}[$__range]))
```

### Query Duration Heatmap
```promql
sum by (le) (rate(ovnk_validation_query_duration_seconds_bucket{cluster=~"$cluster"}[$__rate_interval]))
```

### Query Duration p99
```promql
histogram_quantile(0.99, sum by (query, le) (rate(ovnk_validation_query_duration_seconds_bucket{cluster=~"$cluster"}[$__rate_interval])))
```

### Top Violations Table
```promql
topk(15, sum by (query, severity, category) (increase(ovnk_validation_violations_total{cluster=~"$cluster"}[$__range])))
```

---

## Troubleshooting

### Dashboard Shows "No Data"

**Symptoms**: All panels empty, "No data" message

**Checks**:
```bash
# 1. Verify Prometheus has metrics
curl http://prometheus:9090/api/v1/query?query=ovnk_validation_run_status

# 2. Check datasource variable
# In Grafana: Dashboard settings → Variables → datasource
# Should point to correct Prometheus

# 3. Verify cluster variable
# Should show available clusters in dropdown

# 4. Check time range
# Ensure validation has run within selected time range
```

**Solutions**:
- Wait for validation CronJob to run (check schedule)
- Adjust time range to include last validation run
- Verify Prometheus is scraping metrics (see METRICS.md)

---

### Cluster Variable Empty

**Symptoms**: Cluster dropdown shows "No options"

**Checks**:
```bash
# Query Prometheus directly
curl 'http://prometheus:9090/api/v1/label/cluster/values'

# Should return list of cluster names
```

**Solutions**:
- Ensure validation has run at least once
- Check CLUSTER_NAME environment variable in CronJob
- Verify metrics have `cluster` label

---

### Panels Show Errors

**Symptoms**: Red error boxes instead of panels

**Common Errors**:
1. **"Query timeout"**: Query too slow, increase timeout in panel settings
2. **"Template variables could not be initialized"**: Datasource variable misconfigured
3. **"Parse error"**: Invalid PromQL syntax

**Solutions**:
- Check Prometheus query in panel editor
- Test query directly in Prometheus UI
- Verify datasource is accessible from Grafana

---

### Permissions Issues

**Symptoms**: "Access denied" when importing dashboard

**Solutions**:
```bash
# Ensure user has Editor or Admin role
# Check Grafana RBAC settings

# For Grafana Operator:
# Verify GrafanaDashboard CRD has correct namespace
oc get grafanadashboard -n ovn-kubernetes
```

---

## Dashboard Export

### Export for Sharing

1. Open dashboard in Grafana
2. Click: **Dashboard settings** (gear icon)
3. Click: **JSON Model**
4. Copy JSON
5. Save to file: `ovnk-validation-dashboard-custom.json`

### Export with Variables

Ensure exported JSON includes:
```json
{
  "templating": {
    "list": [
      { "name": "datasource", ... },
      { "name": "cluster", ... }
    ]
  }
}
```

---

## Integration with Other Tools

### Link to Prometheus

Add link to Prometheus expression browser:

```json
{
  "links": [
    {
      "title": "Prometheus",
      "type": "link",
      "url": "http://prometheus:9090/graph?g0.expr=ovnk_validation_run_status"
    }
  ]
}
```

### Link to Alertmanager

Add link to active alerts:

```json
{
  "links": [
    {
      "title": "Alertmanager",
      "type": "link",
      "url": "http://alertmanager:9093/#/alerts?filter={component=\"ovn-kubernetes\"}"
    }
  ]
}
```

### Link to Validation Logs

Add panel link to pod logs (requires logging setup):

```json
{
  "fieldConfig": {
    "defaults": {
      "links": [
        {
          "title": "View Logs",
          "url": "/d/logs-dashboard?var-pod=${__field.labels.pod}"
        }
      ]
    }
  }
}
```

---

## Best Practices

### Dashboard Organization

- **Use folders**: Organize by team or component
- **Consistent naming**: Prefix with "OVN-Kubernetes"
- **Version control**: Keep JSON in git
- **Documentation**: Add panel descriptions

### Performance Optimization

- **Limit time range**: Don't query > 30 days by default
- **Use recording rules**: Pre-compute expensive queries
- **Reduce panel count**: Combine related metrics
- **Optimize queries**: Use `rate()` instead of `increase()` where possible

### Alerting Integration

- **Panel alerts**: Add alerts directly in panels (Grafana Alerting)
- **Alert annotations**: Show alert firing times on graphs
- **Silence periods**: Indicate maintenance windows

### Multi-Tenancy

- **Cluster variable**: Filter by cluster
- **Namespace variable**: Add namespace filter (future enhancement)
- **RBAC**: Use Grafana folders with permissions

---

## Future Enhancements

### Week 14+ Additions

1. **Drill-down to logs**: Click violation → view pod logs
2. **Historical comparison**: Compare current week vs. last week
3. **Anomaly detection**: Highlight unusual violation spikes
4. **Cost analysis**: Track validation resource usage
5. **SLO tracking**: Add SLO/SLI panels (query success rate, latency)
6. **Export to PDF**: Scheduled PDF reports (Grafana Enterprise)

---

## References

- **Grafana Dashboard Guide**: https://grafana.com/docs/grafana/latest/dashboards/
- **PromQL Guide**: https://prometheus.io/docs/prometheus/latest/querying/basics/
- **Grafana Operator**: https://github.com/grafana-operator/grafana-operator
- **Dashboard JSON Schema**: https://grafana.com/docs/grafana/latest/dashboards/json-model/
- **Validation Metrics**: `../METRICS.md`
