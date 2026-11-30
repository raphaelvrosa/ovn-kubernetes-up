# Validation Report Generation

Automated HTML/PDF report generation for OVN-Kubernetes validation results.

## Overview

The validation system can automatically generate professional reports in HTML and PDF formats. Three types of reports are available:

1. **Executive Summary** - High-level overview with key metrics and top violations
2. **Detailed Report** - Comprehensive analysis with violations by severity and category
3. **Diff Report** - Comparison between current and previous validation runs

## Report Types

### Executive Summary

A one-page overview suitable for management and stakeholders:

- Health score with color-coded status
- Total violations breakdown (critical/warning)
- Query execution statistics
- Top violations table
- Executive summary text

**Use case**: Daily status emails, management dashboards, quick health checks

### Detailed Report

Multi-page comprehensive analysis:

- Table of contents with navigation
- All violations grouped by severity (critical/warning)
- All violations grouped by category
- Sample violation details with remediation guidance
- Complete query result table
- Execution timing information

**Use case**: In-depth troubleshooting, compliance audits, detailed analysis

### Diff Report

Trend analysis comparing current vs. previous run:

- Health score trend (improving/degrading/stable)
- New violations since last run
- Resolved violations
- Persistent violations with change tracking
- Side-by-side metric comparison

**Use case**: Continuous monitoring, regression detection, tracking remediation progress

## Enabling Reports

### Command Line

```bash
python3 validation_entrypoint.py \
    --neo4j-password <password> \
    --generate-reports \
    --report-dir /reports \
    --report-format html,pdf
```

### Environment Variables

```bash
export GENERATE_REPORTS=1
export REPORT_DIR=/reports
export REPORT_FORMAT=html,pdf
```

### Kubernetes CronJob

Reports are automatically enabled in the default CronJob configuration:

```yaml
args:
- "--generate-reports"
- "--report-dir=/reports"
- "--report-format=html,pdf"
```

## Configuration Options

### `--generate-reports`

Enable report generation (disabled by default).

### `--report-dir <path>`

Directory where reports will be saved (default: `/reports`).

Reports are named:
- `executive-summary.html` / `executive-summary.pdf`
- `detailed-report.html` / `detailed-report.pdf`
- `diff-report.html` / `diff-report.pdf` (only if previous results exist)

### `--report-format <formats>`

Comma-separated list of output formats (default: `html,pdf`).

Options:
- `html` - Generate HTML reports only
- `pdf` - Generate PDF reports only
- `html,pdf` - Generate both HTML and PDF

## Dependencies

Report generation requires Phase 2 dependencies:

```bash
pip install -r infra/requirements-phase2.txt
```

Key dependencies:
- `jinja2>=3.1.2` - Template rendering
- `weasyprint>=60.0` - HTML to PDF conversion
- `plotly>=5.14.0` - Chart generation (future use)
- `matplotlib>=3.7.0` - Chart generation (future use)

If dependencies are missing, the validation runner will continue but skip report generation with a warning.

## Report Storage

### Local Development

```bash
mkdir -p /tmp/reports
python3 validation_entrypoint.py \
    --neo4j-password password \
    --generate-reports \
    --report-dir /tmp/reports
```

Reports will be saved to `/tmp/reports/`.

### Kubernetes Deployment

The CronJob uses PersistentVolumeClaims for report storage:

```yaml
# deployment/k8s/validation-pvc.yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: ovnk-validation-reports
spec:
  accessModes:
  - ReadWriteOnce
  resources:
    requests:
      storage: 5Gi
```

Apply with:

```bash
kubectl apply -f deployment/k8s/validation-pvc.yaml
```

## Accessing Reports

### Via Kubernetes Pod

```bash
# List reports
kubectl exec -n ovn-kubernetes deployment/ovnk-validator -c validator -- \
    ls -lh /reports

# Copy report to local machine
kubectl cp -n ovn-kubernetes \
    deployment/ovnk-validator:/reports/executive-summary.pdf \
    ./executive-summary.pdf
```

### Via Port Forward (if HTTP server added)

Future enhancement: Serve reports via HTTP server.

### Via PVC Mount

Mount the PVC to a temporary pod:

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: report-viewer
spec:
  containers:
  - name: viewer
    image: nginx:alpine
    volumeMounts:
    - name: reports
      mountPath: /usr/share/nginx/html
  volumes:
  - name: reports
    persistentVolumeClaim:
      claimName: ovnk-validation-reports
```

Access via port-forward:

```bash
kubectl port-forward pod/report-viewer 8080:80
# Open browser to http://localhost:8080
```

## Report Templates

HTML templates are located in `deployment/templates/`:

- `executive_summary.html` - Executive summary template
- `detailed_report.html` - Detailed report template
- `diff_report.html` - Diff report template

Templates use Jinja2 syntax and can be customized for branding or additional sections.

### Customizing Templates

1. Copy templates to a custom directory
2. Modify HTML/CSS as needed
3. Set `TEMPLATE_DIR` environment variable or pass to `ReportGenerator`:

```python
from deployment.report_generator import ReportGenerator

generator = ReportGenerator(template_dir='/path/to/custom/templates')
```

## Troubleshooting

### Reports Not Generated

**Symptom**: No reports in output directory

**Causes**:
1. `--generate-reports` flag not set
2. Dependencies not installed
3. Permission issues with report directory
4. Template files missing

**Solution**:

```bash
# Check if flag is set
echo $GENERATE_REPORTS

# Install dependencies
pip install -r infra/requirements-phase2.txt

# Verify templates exist
ls -l deployment/templates/*.html

# Check permissions
ls -ld /reports
```

### PDF Generation Fails

**Symptom**: HTML reports generated but PDF fails

**Causes**:
1. WeasyPrint dependencies missing
2. Font issues
3. Large report size

**Solution**:

```bash
# Install system dependencies for WeasyPrint
# Ubuntu/Debian:
sudo apt-get install python3-dev python3-pip python3-cffi \
    libcairo2 libpango-1.0-0 libpangocairo-1.0-0 \
    libgdk-pixbuf2.0-0 libffi-dev shared-mime-info

# RHEL/Fedora:
sudo dnf install python3-devel cairo pango gdk-pixbuf2

# Reinstall WeasyPrint
pip install --force-reinstall weasyprint
```

### Diff Report Not Generated

**Symptom**: Executive and detailed reports work but diff report missing

**Cause**: No previous validation results found

**Solution**: Run validation at least twice. The first run creates baseline, second run generates diff report.

### Template Rendering Errors

**Symptom**: Jinja2 template errors in logs

**Causes**:
1. Invalid template syntax
2. Missing template variables
3. Template file not found

**Solution**:

```bash
# Verify template syntax
python3 -c "
from jinja2 import Environment, FileSystemLoader
env = Environment(loader=FileSystemLoader('deployment/templates'))
template = env.get_template('executive_summary.html')
print('Template OK')
"

# Check template directory
export TEMPLATE_DIR=/path/to/templates
```

## Performance Considerations

### Report Generation Time

- **HTML generation**: ~100-500ms per report
- **PDF conversion**: ~1-3 seconds per report
- **Total overhead**: ~5-10 seconds for all reports

This is added to the validation execution time (typically 2-5 seconds).

### Storage Requirements

Per validation run:
- Executive summary: ~50-100 KB (HTML), ~100-200 KB (PDF)
- Detailed report: ~200-500 KB (HTML), ~300-700 KB (PDF)
- Diff report: ~100-200 KB (HTML), ~200-400 KB (PDF)

**Total per run**: ~500 KB - 1.5 MB

With 4 runs per day, 5 GB storage provides ~3-6 months of history.

### Cleanup Strategy

Implement periodic cleanup to manage storage:

```bash
# Keep last 30 days of reports
find /reports -type f -mtime +30 -delete

# Or keep last N reports
ls -t /reports/*.pdf | tail -n +100 | xargs rm
```

Add to CronJob as a separate cleanup job.

## Integration

### With Alertmanager

Reports are complementary to Alertmanager alerts:
- Alerts provide real-time notifications
- Reports provide historical analysis and trends

Both use the same validation results.

### With Prometheus/Grafana

Reports provide:
- Detailed violation information (Prometheus only tracks counts)
- Remediation guidance (not available in metrics)
- Exportable artifacts for compliance

Grafana dashboards provide:
- Real-time visualization
- Time-series trends
- Interactive exploration

Use both together for complete observability.

## Future Enhancements

Planned for future releases:

1. **Email Delivery**: Automatic email distribution of reports
2. **S3/Object Storage**: Upload reports to cloud storage
3. **Chart Generation**: Embedded charts in reports using Plotly/Matplotlib
4. **Custom Thresholds**: Configurable health score thresholds
5. **Report Scheduling**: Independent report generation schedule
6. **Report API**: RESTful API for report access
7. **Historical Trends**: Multi-run trend analysis

## Examples

### Generate Only HTML Reports

```bash
python3 validation_entrypoint.py \
    --neo4j-password password \
    --generate-reports \
    --report-format html
```

### Custom Report Directory

```bash
python3 validation_entrypoint.py \
    --neo4j-password password \
    --generate-reports \
    --report-dir /custom/path/reports
```

### Disable Reports in CronJob

Edit `deployment/k8s/validation-cronjob.yaml`:

```yaml
# Remove these lines:
# - "--generate-reports"
# - "--report-dir=/reports"
# - "--report-format=html,pdf"
```

Or set environment variable:

```yaml
env:
- name: GENERATE_REPORTS
  value: ""  # Empty = disabled
```

## See Also

- [Validation Runner Documentation](../queries/validation/README.md)
- Alertmanager Integration (TBD)
- [Prometheus Metrics](METRICS.md)
- Deployment Guide (TBD)
