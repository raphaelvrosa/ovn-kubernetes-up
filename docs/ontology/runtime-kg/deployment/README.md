# OVN-Kubernetes Validation Runner Deployment

**Phase**: Phase 2 - Automated Validation  
**Week**: Week 11  
**Status**: Production Ready

---

## Overview

This directory contains everything needed to deploy the OVN-Kubernetes Runtime Knowledge Graph validation runner as a scheduled Kubernetes CronJob.

### Components

- **Docker Container**: Validation runner packaged as container image
- **Kubernetes CronJob**: Scheduled validation runs every 6 hours
- **Alertmanager Integration**: Posts violations as alerts
- **RBAC**: Minimal permissions for Neo4j access
- **ConfigMap**: Validation query configuration

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Kubernetes Cluster                        │
│                                                               │
│  ┌────────────────────────────────────────────────────────┐ │
│  │ Namespace: ovn-kubernetes                               │ │
│  │                                                          │ │
│  │  ┌──────────────┐         ┌─────────────┐              │ │
│  │  │              │         │             │              │ │
│  │  │  CronJob     │  Creates│   Job Pod   │              │ │
│  │  │ (every 6h)   │────────▶│  Validator  │              │ │
│  │  │              │         │             │              │ │
│  │  └──────────────┘         └──────┬──────┘              │ │
│  │                                   │                      │ │
│  │                                   │ Queries              │ │
│  │                         ┌─────────▼────────┐            │ │
│  │                         │                  │            │ │
│  │                         │    Neo4j         │            │ │
│  │                         │  (bolt://7687)   │            │ │
│  │                         │                  │            │ │
│  │                         └──────────────────┘            │ │
│  │                                   │                      │ │
│  │                                   │ Posts Alerts         │ │
│  │                         ┌─────────▼────────┐            │ │
│  │                         │                  │            │ │
│  │                         │  Alertmanager    │            │ │
│  │                         │   (:9093)        │            │ │
│  │                         │                  │            │ │
│  │                         └──────┬───────────┘            │ │
│  │                                │                         │ │
│  │                                │ Routes                  │ │
│  │                    ┌───────────┴───────────┐            │ │
│  │                    │                       │            │ │
│  │              ┌─────▼──────┐         ┌──────▼──────┐    │ │
│  │              │            │         │             │    │ │
│  │              │   Slack    │         │  PagerDuty  │    │ │
│  │              │            │         │             │    │ │
│  │              └────────────┘         └─────────────┘    │ │
│  │                                                          │ │
│  └──────────────────────────────────────────────────────────┘ │
│                                                               │
└───────────────────────────────────────────────────────────────┘
```

---

## Quick Start

### Prerequisites

1. **Kubernetes/OpenShift cluster** with ovn-kubernetes
2. **Neo4j database** with Runtime Knowledge Graph data loaded
3. **Alertmanager** deployed (optional, for alerts)
4. **Docker/Podman** for building container image
5. **kubectl/oc** CLI access to cluster

### 1. Build Container Image

```bash
cd docs/ontology/runtime-kg

# Build image
./deployment/build-image.sh v1.0.0

# Test image locally
docker run --rm quay.io/ovn-kubernetes/validation-runner:v1.0.0 --help
```

### 2. Push to Registry

```bash
# Login to registry
docker login quay.io

# Push image
./deployment/push-image.sh v1.0.0
```

### 3. Create Neo4j Secret

```bash
# Create secret with your Neo4j password
oc create secret generic neo4j-credentials \
  --from-literal=password='your-neo4j-password' \
  -n ovn-kubernetes
```

### 4. Deploy to Kubernetes

```bash
cd deployment/k8s

# Deploy all resources
oc apply -k .

# Or deploy individually
oc apply -f validation-rbac.yaml
oc apply -f validation-configmap.yaml
oc apply -f validation-cronjob.yaml
```

### 5. Verify Deployment

```bash
# Check CronJob status
oc get cronjob ovnk-validation -n ovn-kubernetes

# Trigger manual run
oc create job --from=cronjob/ovnk-validation ovnk-validation-manual -n ovn-kubernetes

# Watch job execution
oc get jobs -n ovn-kubernetes -w

# Check pod logs
oc logs -f job/ovnk-validation-manual -n ovn-kubernetes
```

---

## Configuration

### CronJob Schedule

Edit `validation-cronjob.yaml` to change schedule:

```yaml
spec:
  # Run every 6 hours
  schedule: "0 */6 * * *"
  
  # Other examples:
  # schedule: "0 * * * *"      # Every hour
  # schedule: "*/30 * * * *"   # Every 30 minutes
  # schedule: "0 0 * * *"      # Daily at midnight
  # schedule: "0 0 * * 0"      # Weekly on Sunday
```

### Validation Queries

Edit `validation-configmap.yaml` to enable/disable queries or change thresholds:

```yaml
data:
  validation-config.json: |
    {
      "queries": {
        "orphaned_lsps_validation": {
          "enabled": true,          # Toggle query on/off
          "severity": "WARNING",    # CRITICAL or WARNING
          "threshold": 5,           # Alert if violations > threshold
          "timeout_seconds": 30     # Query timeout
        }
      }
    }
```

### Resource Limits

Adjust container resources in `validation-cronjob.yaml`:

```yaml
resources:
  requests:
    memory: "512Mi"   # Increase for large clusters
    cpu: "250m"
  limits:
    memory: "1Gi"     # Increase if OOMKilled
    cpu: "500m"
```

### Alertmanager Integration

Configure Alertmanager URL in `validation-cronjob.yaml`:

```yaml
env:
- name: ALERTMANAGER_URL
  value: "http://alertmanager.ovn-kubernetes.svc.cluster.local:9093"
```

To disable Alertmanager integration, remove the `--alertmanager-url` argument.

---

## Files

### Container Build

- **`Dockerfile`**: Multi-stage container image definition
- **`.dockerignore`**: Exclude unnecessary files from image
- **`build-image.sh`**: Script to build container image
- **`push-image.sh`**: Script to push image to registry

### Application Code

- **`validation_entrypoint.py`**: Main entrypoint for container
- **`alertmanager_client.py`**: Alertmanager API client

### Kubernetes Manifests

- **`k8s/validation-cronjob.yaml`**: CronJob definition
- **`k8s/validation-rbac.yaml`**: ServiceAccount, Role, RoleBinding
- **`k8s/validation-configmap.yaml`**: Validation query configuration
- **`k8s/neo4j-secret.yaml`**: Secret template for Neo4j credentials
- **`k8s/kustomization.yaml`**: Kustomize configuration

---

## Operational Guide

### Manual Validation Run

Trigger a validation run manually:

```bash
# Create one-off Job from CronJob
oc create job --from=cronjob/ovnk-validation ovnk-validation-manual -n ovn-kubernetes

# Watch execution
oc logs -f job/ovnk-validation-manual -n ovn-kubernetes

# Clean up
oc delete job ovnk-validation-manual -n ovn-kubernetes
```

### View Validation Results

Results are written to pod logs:

```bash
# Get latest job
JOB=$(oc get jobs -n ovn-kubernetes -l app=ovnk-validator --sort-by=.metadata.creationTimestamp | tail -1 | awk '{print $1}')

# Get pod name
POD=$(oc get pods -n ovn-kubernetes -l job-name=$JOB -o jsonpath='{.items[0].metadata.name}')

# View logs
oc logs $POD -n ovn-kubernetes

# Or directly
oc logs -l app=ovnk-validator -n ovn-kubernetes --tail=100
```

### Check Alerts in Alertmanager

```bash
# Port-forward to Alertmanager
oc port-forward svc/alertmanager 9093:9093 -n ovn-kubernetes

# Open in browser
open http://localhost:9093

# Or query API
curl http://localhost:9093/api/v2/alerts | jq '.[] | select(.labels.component=="ovn-kubernetes")'
```

### Suspend CronJob

Temporarily disable scheduled runs:

```bash
# Suspend
oc patch cronjob ovnk-validation -n ovn-kubernetes -p '{"spec":{"suspend":true}}'

# Resume
oc patch cronjob ovnk-validation -n ovn-kubernetes -p '{"spec":{"suspend":false}}'
```

### Update Configuration

Update validation config without redeploying:

```bash
# Edit ConfigMap
oc edit configmap validation-queries -n ovn-kubernetes

# Changes take effect on next CronJob run
# Or trigger manual job to test immediately
oc create job --from=cronjob/ovnk-validation test-config -n ovn-kubernetes
```

### Update Container Image

Roll out new image version:

```bash
# Build and push new image
./deployment/build-image.sh v1.1.0
./deployment/push-image.sh v1.1.0

# Update CronJob
oc set image cronjob/ovnk-validation validator=quay.io/ovn-kubernetes/validation-runner:v1.1.0 -n ovn-kubernetes

# Or update kustomization.yaml and reapply
cd deployment/k8s
# Edit kustomization.yaml: newTag: v1.1.0
oc apply -k .
```

---

## Troubleshooting

### Pod Not Starting

**Symptoms**: CronJob creates Job but pod stays in Pending/CrashLoopBackOff

**Checks**:
```bash
# Check pod status
oc get pods -n ovn-kubernetes -l app=ovnk-validator

# Describe pod for events
oc describe pod <pod-name> -n ovn-kubernetes

# Common issues:
# - Image pull error: Check image name and registry auth
# - Secret not found: Verify neo4j-credentials secret exists
# - Resource limits: Increase memory/CPU limits
```

### Neo4j Connection Failed

**Symptoms**: Pod starts but fails with "Cannot connect to Neo4j"

**Checks**:
```bash
# Check Neo4j service exists
oc get svc neo4j -n ovn-kubernetes

# Verify Neo4j password in secret
oc get secret neo4j-credentials -n ovn-kubernetes -o jsonpath='{.data.password}' | base64 -d

# Test connection from pod
oc run -it --rm neo4j-test --image=python:3.11-slim -n ovn-kubernetes -- bash
pip install neo4j
python3 -c "from neo4j import GraphDatabase; driver = GraphDatabase.driver('bolt://neo4j:7687', auth=('neo4j', 'password')); driver.verify_connectivity(); print('OK')"
```

### Query Timeout

**Symptoms**: Logs show "Query timeout after Xs"

**Solutions**:
1. Increase timeout in ConfigMap:
   ```yaml
   "orphaned_lsps_validation": {
     "timeout_seconds": 60  # Increase from 30
   }
   ```

2. Increase global default:
   ```yaml
   "global": {
     "default_timeout_seconds": 120  # Increase from 60
   }
   ```

3. Optimize Neo4j indexes (see loader/README.md)

### Alertmanager Not Receiving Alerts

**Symptoms**: Validation runs but no alerts in Alertmanager

**Checks**:
```bash
# Check Alertmanager URL is correct
oc get cronjob ovnk-validation -n ovn-kubernetes -o yaml | grep ALERTMANAGER_URL

# Check Alertmanager is reachable
oc run -it --rm curl-test --image=curlimages/curl -n ovn-kubernetes -- \
  curl -s http://alertmanager:9093/-/healthy

# Check pod logs for alert posting errors
oc logs -l app=ovnk-validator -n ovn-kubernetes | grep -i alert
```

### High Memory Usage

**Symptoms**: Pod OOMKilled, evicted

**Solutions**:
1. Increase memory limits:
   ```yaml
   resources:
     limits:
       memory: "2Gi"  # Increase from 1Gi
   ```

2. Reduce concurrent queries:
   ```yaml
   "global": {
     "max_concurrent_queries": 3  # Reduce from 5
   }
   ```

3. Disable heavy queries temporarily:
   ```yaml
   "port_group_consistency_validation": {
     "enabled": false  # Disable until optimized
   }
   ```

---

## Security Considerations

### RBAC Permissions

The validator ServiceAccount has minimal permissions:
- **Namespace-scoped**: Only access to ovn-kubernetes namespace
- **Read-only**: No write permissions
- **Specific resources**: Only ConfigMaps and Secrets needed

Optional ClusterRole grants cluster-wide read access for:
- Nodes (Chassis-Node mapping validation)
- Pods, Services (Kubernetes-OVN correlation)
- NetworkPolicies, CRDs (Policy enforcement validation)

### Secret Management

**Neo4j credentials** are stored in Kubernetes Secret:
- Use external secret managers (Vault, Sealed Secrets) for production
- Rotate credentials regularly
- Limit secret access to validator ServiceAccount only

### Network Policies

Restrict validator pod network access:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: ovnk-validator-netpol
  namespace: ovn-kubernetes
spec:
  podSelector:
    matchLabels:
      app: ovnk-validator
  policyTypes:
  - Egress
  egress:
  # Allow Neo4j access
  - to:
    - podSelector:
        matchLabels:
          app: neo4j
    ports:
    - protocol: TCP
      port: 7687
  # Allow Alertmanager access
  - to:
    - podSelector:
        matchLabels:
          app: alertmanager
    ports:
    - protocol: TCP
      port: 9093
  # Allow DNS
  - to:
    - namespaceSelector:
        matchLabels:
          name: openshift-dns
    ports:
    - protocol: UDP
      port: 53
```

### Container Security

Container runs as non-root user (UID 1000):
- **allowPrivilegeEscalation**: false
- **runAsNonRoot**: true
- **capabilities**: ALL dropped
- **readOnlyRootFilesystem**: false (needs /tmp writable for results)

---

## Monitoring

### Metrics (Week 12)

Prometheus metrics will be exposed in Week 12:
- `ovnk_validation_violations_total` - Total violations by query
- `ovnk_validation_query_duration_seconds` - Query execution time
- `ovnk_validation_run_status` - Validation run status

### Grafana Dashboard (Week 13)

Pre-built dashboard for visualization:
- Violation trends over time
- Query performance
- Cluster health score
- Alert history

---

## Next Steps

**Week 12**: Metrics Exporter + Prometheus Integration
- Implement Prometheus metrics in runner
- Create ServiceMonitor for scraping
- Test metrics collection

**Week 13**: Grafana Dashboard
- Design dashboard layout
- Create visualization panels
- Import to Grafana deployment

**Week 14**: Report Generator
- HTML/PDF report generation
- Email notification
- Diff reports (compare runs)

---

## References

- **Validation Queries**: `../queries/validation/README.md`
- **Phase 2 Plan**: `../PHASE2_AUTOMATED_VALIDATION_PLAN_REFINED.md`
- **Week 10 Progress**: `../WEEK10_PROGRESS.md`
- **Neo4j Loader**: `../loader/README.md`
- **Alertmanager Docs**: https://prometheus.io/docs/alerting/latest/alertmanager/
- **Kubernetes CronJobs**: https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/
