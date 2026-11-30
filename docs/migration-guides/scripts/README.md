# Migration Helper Scripts

This directory contains helper scripts for migrating and validating OVN-Kubernetes CRD manifests.

---

## Available Scripts

### 1. `validate-crd-manifests.sh`

Validates OVN-Kubernetes CRD manifests for syntax, API version, and field correctness.

**Features**:
- YAML syntax validation
- API version checking
- Required field validation
- Field value validation (IP, CIDR, DSCP, etc.)
- Multi-document YAML support
- Color-coded output

**Usage**:
```bash
./validate-crd-manifests.sh <file-or-directory>
```

**Examples**:
```bash
# Validate all YAML files in a directory
./validate-crd-manifests.sh manifests/

# Validate a single file
./validate-crd-manifests.sh egressip.yaml

# Validate current directory
./validate-crd-manifests.sh .
```

**Requirements**:
- `kubectl`
- `yq` (https://github.com/mikefarah/yq)
- `jq`

**Exit Codes**:
- `0`: All validations passed
- `1`: Validation errors found
- `2`: Missing dependencies

---

### 2. `migrate-networkqos-v1alpha1-to-v1.sh`

Migrates NetworkQoS resources from v1alpha1 to v1 (FUTURE - v1 not yet available).

**Features**:
- Automatic field renaming (egress → egressRules)
- Bandwidth field migration (rate → rateLimitKbps, burst → burstKilobits)
- Classifier field migration (to → destinations)
- Priority field enforcement
- Migration annotations

**Usage**:
```bash
./migrate-networkqos-v1alpha1-to-v1.sh <v1alpha1-manifest.yaml> > <v1-manifest.yaml>
```

**Example**:
```bash
# Migrate a single NetworkQoS resource
./migrate-networkqos-v1alpha1-to-v1.sh networkqos-old.yaml > networkqos-new.yaml

# Review the output
cat networkqos-new.yaml

# Apply to cluster
kubectl apply -f networkqos-new.yaml
```

**⚠️ WARNING**: NetworkQoS v1 is not yet available (planned Q3 2026). This script is provided for future use.

**Requirements**:
- `yq` v4+ (https://github.com/mikefarah/yq)

**Exit Codes**:
- `0`: Migration successful
- `1`: Migration failed (invalid input)
- `2`: Missing dependencies

---

### 3. `check-version-compatibility.sh`

Checks OVN-Kubernetes CRD API version compatibility with the cluster.

**Features**:
- Verifies all OVN-Kubernetes CRDs are installed
- Checks installed API versions match expected versions
- Detects deprecated or alpha API usage
- Displays OVN-Kubernetes and Kubernetes versions
- Resource usage statistics (detailed mode)

**Usage**:
```bash
./check-version-compatibility.sh [OPTIONS]
```

**Options**:
- `--detailed`: Show detailed information for each CRD
- `-h, --help`: Show help message

**Examples**:
```bash
# Quick compatibility check
./check-version-compatibility.sh

# Detailed report with all CRD versions
./check-version-compatibility.sh --detailed
```

**Requirements**:
- `kubectl` with cluster access

**Exit Codes**:
- `0`: All versions compatible
- `1`: Version incompatibility found
- `2`: Missing dependencies or no cluster access

---

## Installation

### Make Scripts Executable

```bash
chmod +x validate-crd-manifests.sh
chmod +x migrate-networkqos-v1alpha1-to-v1.sh
chmod +x check-version-compatibility.sh
```

---

### Install Dependencies

**yq (YAML processor)**:
```bash
# macOS
brew install yq

# Linux (binary install)
wget https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -O /usr/local/bin/yq
chmod +x /usr/local/bin/yq

# Go install
go install github.com/mikefarah/yq/v4@latest
```

**jq (JSON processor)**:
```bash
# Debian/Ubuntu
sudo apt-get install jq

# RHEL/CentOS
sudo yum install jq

# macOS
brew install jq
```

**kubectl**:
- Follow official guide: https://kubernetes.io/docs/tasks/tools/

---

## Common Workflows

### Workflow 1: Validate Existing Manifests

Before applying manifests to a cluster:

```bash
# Validate all manifests in your repository
./validate-crd-manifests.sh /path/to/manifests/

# Check for errors
echo $?  # 0 = valid, 1 = errors found
```

---

### Workflow 2: Check Cluster Compatibility

Before upgrading OVN-Kubernetes:

```bash
# Check current cluster versions
./check-version-compatibility.sh --detailed

# Verify all CRDs are installed and compatible
# Review any alpha API warnings
```

---

### Workflow 3: Migrate NetworkQoS to v1 (Future)

When NetworkQoS v1 is released:

```bash
# Step 1: Backup existing resources
kubectl get networkqos --all-namespaces -o yaml > networkqos-backup.yaml

# Step 2: Migrate manifests
./migrate-networkqos-v1alpha1-to-v1.sh networkqos-backup.yaml > networkqos-v1.yaml

# Step 3: Review migrated output
cat networkqos-v1.yaml

# Step 4: Validate migrated manifests
./validate-crd-manifests.sh networkqos-v1.yaml

# Step 5: Apply to cluster
kubectl delete -f networkqos-backup.yaml
kubectl apply -f networkqos-v1.yaml
```

---

### Workflow 4: CI/CD Integration

Add validation to your CI/CD pipeline:

**GitHub Actions Example**:
```yaml
name: Validate OVN-Kubernetes Manifests
on: [push, pull_request]
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
    - uses: actions/checkout@v3

    - name: Install dependencies
      run: |
        sudo apt-get update
        sudo apt-get install -y jq
        wget https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -O /usr/local/bin/yq
        chmod +x /usr/local/bin/yq

    - name: Validate manifests
      run: |
        cd docs/migration-guides/scripts
        chmod +x validate-crd-manifests.sh
        ./validate-crd-manifests.sh ../../../manifests/
```

**GitLab CI Example**:
```yaml
validate-manifests:
  stage: test
  image: alpine:latest
  before_script:
    - apk add --no-cache bash jq
    - wget https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -O /usr/local/bin/yq
    - chmod +x /usr/local/bin/yq
  script:
    - cd docs/migration-guides/scripts
    - chmod +x validate-crd-manifests.sh
    - ./validate-crd-manifests.sh ../../../manifests/
```

---

## Troubleshooting

### Error: "yq not found"

**Solution**: Install yq from https://github.com/mikefarah/yq#install

**Quick Fix (Linux)**:
```bash
wget https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -O /usr/local/bin/yq
chmod +x /usr/local/bin/yq
```

---

### Error: "jq not found"

**Solution**: Install jq via your package manager

```bash
# Debian/Ubuntu
sudo apt-get install jq

# RHEL/CentOS
sudo yum install jq

# macOS
brew install jq
```

---

### Error: "Permission denied"

**Solution**: Make scripts executable

```bash
chmod +x *.sh
```

---

### Error: "Cannot connect to Kubernetes cluster"

**Solution**: Check your kubeconfig

```bash
# Verify cluster connectivity
kubectl cluster-info

# Check current context
kubectl config current-context

# List available contexts
kubectl config get-contexts
```

---

## Script Output Examples

### validate-crd-manifests.sh

```
╔════════════════════════════════════════════════╗
║  OVN-Kubernetes CRD Manifest Validator        ║
╚════════════════════════════════════════════════╝

Validating: egressip.yaml

━━━ Document #1: EgressIP/production-egressip ━━━
  ✓ Valid
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

╔════════════════════════════════════════════════╗
║  Validation Summary                            ║
╚════════════════════════════════════════════════╝

Total files:   1
Total docs:    1
Valid docs:    1

✓ All manifests are valid!
```

---

### check-version-compatibility.sh

```
╔════════════════════════════════════════════════╗
║  OVN-Kubernetes Version Compatibility Checker  ║
╚════════════════════════════════════════════════╝

╔════════════════════════════════════════════════╗
║  Cluster Version Information                   ║
╚════════════════════════════════════════════════╝

Kubernetes version: v1.34.1
OVN-Kubernetes version: v0.9.0
OVN version: ovn-nbctl (Open vSwitch) 24.09.0

╔════════════════════════════════════════════════╗
║  CRD API Version Check                         ║
╚════════════════════════════════════════════════╝

✓ egressips: k8s.ovn.org/v1
✓ egressfirewalls: k8s.ovn.org/v1
⚠  networkqoses: Alpha API (k8s.ovn.org/v1alpha1) - not recommended for production
✓ All other CRDs: k8s.ovn.org/v1

╔════════════════════════════════════════════════╗
║  Summary                                       ║
╚════════════════════════════════════════════════╝

Total CRDs checked: 11
Compatible: 11
Alpha APIs: 1 (not recommended for production)

⚠ Compatibility check passed with warnings
```

---

## Related Documentation

- [API Versions Overview](../api-versions.md)
- [Compatibility Matrix](../compatibility-matrix.md)
- [NetworkQoS Migration Guide](../networkqos-v1alpha1-to-v1.md)
- [Migration Guide Template](../migration-guide-template.md)

---

## Contributing

To add new migration scripts:

1. Follow the existing script structure
2. Add comprehensive error handling
3. Include usage documentation
4. Update this README with the new script
5. Add examples and troubleshooting guidance

---

## License

These scripts are part of the ovn-kubernetes project and follow the same license (Apache 2.0).
