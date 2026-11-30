# OVN-Kubernetes Migration Guides

**Last Updated**: 2026-04-20
**Purpose**: Comprehensive guides for migrating between OVN-Kubernetes CRD API versions

---

## Overview

This directory contains migration guides, compatibility matrices, and helper scripts for upgrading OVN-Kubernetes CRD resources between API versions.

**Current Status** (2026-04-20):
- ✅ **10/11 CRDs at v1** (stable, production-ready)
- ⚠️ **1/11 CRD at v1alpha1** (NetworkQoS - alpha, not production-ready)
- ✅ **No deprecated fields** in any v1 CRD
- ✅ **9-month minimum deprecation window** for future changes

---

## Quick Links

### Essential Documentation

| Document | Purpose | When to Use |
|----------|---------|-------------|
| **[API Versions Overview](api-versions.md)** | API version stability guarantees | Before using any CRD |
| **[Compatibility Matrix](compatibility-matrix.md)** | Version compatibility reference | Planning upgrades |
| **[Deprecated Fields](deprecated-fields.md)** | Deprecated field tracking | Auditing manifests |

### Migration Guides

| Guide | Status | Audience |
|-------|--------|----------|
| **[NetworkQoS v1alpha1→v1](networkqos-v1alpha1-to-v1.md)** | ⏳ Future (v1 not yet available) | NetworkQoS users |
| **[Migration Guide Template](migration-guide-template.md)** | ✅ Available | Documentation contributors |

### Helper Scripts

| Script | Purpose | Documentation |
|--------|---------|---------------|
| **[validate-crd-manifests.sh](scripts/validate-crd-manifests.sh)** | Validate YAML manifests | [Scripts README](scripts/README.md) |
| **[check-version-compatibility.sh](scripts/check-version-compatibility.sh)** | Check cluster compatibility | [Scripts README](scripts/README.md) |
| **[migrate-networkqos-v1alpha1-to-v1.sh](scripts/migrate-networkqos-v1alpha1-to-v1.sh)** | Migrate NetworkQoS (future) | [Scripts README](scripts/README.md) |

---

## Migration Decision Tree

```
┌─────────────────────────────────────────┐
│ Are you using NetworkQoS v1alpha1?      │
└───────────────┬─────────────────────────┘
                │
        ┌───────┴───────┐
        │               │
       YES             NO
        │               │
        ▼               ▼
┌─────────────────┐  ┌─────────────────────────────────┐
│ In production?  │  │ All other CRDs are v1 (stable) │
└────┬───────┬────┘  │ No migration needed            │
     │       │       └─────────────────────────────────┘
    YES     NO
     │       │
     ▼       ▼
  ⚠️ NOT    ✅ OK
  RECOMMENDED  For dev/test
  │            │
  ▼            ▼
Wait for v1  Monitor for
(Q3 2026)    v1 release
             and migrate
```

---

## Getting Started

### For New Users

If you're new to OVN-Kubernetes CRDs:

1. **Read [API Versions Overview](api-versions.md)** to understand stability guarantees
2. **Check [Compatibility Matrix](compatibility-matrix.md)** for your Kubernetes version
3. **Use [Example Manifests](../examples/)** to get started
4. **Avoid v1alpha1 APIs** in production (currently: NetworkQoS)

### For Existing Users

If you're already using OVN-Kubernetes CRDs:

1. **Run [check-version-compatibility.sh](scripts/check-version-compatibility.sh)** to verify your cluster
2. **Audit manifests** with [validate-crd-manifests.sh](scripts/validate-crd-manifests.sh)
3. **Review [Deprecated Fields](deprecated-fields.md)** for any usage of deprecated features (currently: none)
4. **Subscribe to release notes** for future deprecation announcements

### For Administrators Planning Upgrades

Before upgrading OVN-Kubernetes:

1. **Check [Compatibility Matrix](compatibility-matrix.md)** for version requirements
2. **Review release notes** for breaking changes
3. **Test in staging** with [validation scripts](scripts/)
4. **Backup resources** before migration:
   ```bash
   kubectl get egressip,egressfirewall,egressqos,networkqos,etc --all-namespaces -o yaml > ovn-k8s-backup.yaml
   ```

---

## Migration Workflows

### Workflow 1: Validate Existing Manifests

Before applying manifests to production:

```bash
# Navigate to scripts directory
cd docs/migration-guides/scripts

# Validate all manifests
./validate-crd-manifests.sh /path/to/manifests/

# Check exit code
if [ $? -eq 0 ]; then
  echo "All manifests valid - safe to apply"
else
  echo "Validation errors found - review output"
fi
```

**See**: [Scripts README](scripts/README.md) for detailed usage

---

### Workflow 2: Check Cluster Compatibility

Before upgrading OVN-Kubernetes:

```bash
# Check current cluster versions
cd docs/migration-guides/scripts
./check-version-compatibility.sh --detailed

# Review output for:
# - Installed CRD versions
# - Alpha API warnings
# - Missing CRDs
```

**See**: [Compatibility Matrix](compatibility-matrix.md)

---

### Workflow 3: Migrate NetworkQoS to v1 (Future)

When NetworkQoS v1 is released (Q3 2026):

```bash
# 1. Backup existing resources
kubectl get networkqos --all-namespaces -o yaml > networkqos-backup.yaml

# 2. Migrate manifests
cd docs/migration-guides/scripts
./migrate-networkqos-v1alpha1-to-v1.sh ../networkqos-backup.yaml > networkqos-v1.yaml

# 3. Validate migrated output
./validate-crd-manifests.sh networkqos-v1.yaml

# 4. Test in staging
kubectl apply -f networkqos-v1.yaml --dry-run=server

# 5. Apply to production
kubectl delete -f networkqos-backup.yaml
kubectl apply -f networkqos-v1.yaml
```

**See**: [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md)

---

## API Version Status

### Production-Ready (v1)

These CRDs are **stable** and **production-ready**:

- ✅ EgressIP
- ✅ EgressFirewall
- ✅ EgressQoS
- ✅ EgressService
- ✅ RouteAdvertisements
- ✅ VTEP
- ✅ UserDefinedNetwork
- ✅ ClusterUserDefinedNetwork
- ✅ ClusterNetworkConnect
- ✅ AdminPolicyBasedExternalRoute

**Guarantee**: No breaking changes. Backward compatibility maintained indefinitely.

**See**: [API Versions Overview](api-versions.md#v1-stable-guarantees)

---

### Alpha (v1alpha1)

⚠️ **NetworkQoS** is the only CRD still at v1alpha1:

- **Status**: Alpha (not production-ready)
- **Breaking Changes**: Allowed without notice
- **Migration Timeline**: v1 planned for Q3 2026
- **Recommendation**: Use only in dev/test environments

**See**: [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md)

---

## Deprecation Policy

OVN-Kubernetes follows a **minimum 9-month deprecation window** for v1 APIs:

1. **Announcement**: Field/feature marked as deprecated in release notes
2. **Grace Period**: Minimum **3 minor releases** or **9 months** (whichever is longer)
3. **Removal**: Deprecated field removed in major version bump (e.g., v2.0.0)

**Current Status**: **No deprecated fields** in any v1 CRD as of 2026-04-20.

**See**: [Deprecated Fields](deprecated-fields.md)

---

## Compatibility Requirements

### Kubernetes Version

| OVN-Kubernetes | Minimum K8s | Maximum K8s | Recommended |
|----------------|-------------|-------------|-------------|
| **v0.9.x** | 1.28 | 1.34 | 1.34 |
| **v0.8.x** | 1.26 | 1.30 | 1.30 |
| **v0.7.x** | 1.24 | 1.28 | 1.28 |

**See**: [Compatibility Matrix](compatibility-matrix.md#kubernetes-version-compatibility)

---

### OVN Version

| OVN-Kubernetes | Minimum OVN | Recommended OVN |
|----------------|-------------|-----------------|
| **v0.9.x** | 24.03 | 24.09 |
| **v0.8.x** | 23.09 | 24.03 |
| **v0.7.x** | 23.06 | 23.09 |

**See**: [Compatibility Matrix](compatibility-matrix.md#ovn-version-compatibility)

---

## CI/CD Integration

### GitHub Actions Example

Add manifest validation to your CI pipeline:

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

**See**: [Scripts README](scripts/README.md#workflow-4-cicd-integration)

---

## Troubleshooting

### Common Issues

#### "no matches for kind 'NetworkQoS' in version 'k8s.ovn.org/v1'"

**Cause**: Using v1 API for NetworkQoS (which is v1alpha1).

**Solution**:
```yaml
# Wrong:
apiVersion: k8s.ovn.org/v1
kind: NetworkQoS

# Correct:
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
```

---

#### "the server doesn't have a resource type 'networkqos'"

**Cause**: NetworkQoS CRD not installed.

**Solution**:
```bash
# Check if CRD exists
kubectl get crd networkqoses.k8s.ovn.org

# If missing, verify OVN-Kubernetes installation
kubectl get pods -n ovn-kubernetes
```

---

#### "Version mismatch detected"

**Cause**: CRD API version doesn't match expected version.

**Solution**:
```bash
# Check installed versions
./scripts/check-version-compatibility.sh --detailed

# Upgrade OVN-Kubernetes if needed
kubectl apply -f ovn-kubernetes-vX.Y.Z.yaml
```

**See**: [Compatibility Matrix](compatibility-matrix.md)

---

## Getting Help

### Resources

- **Documentation**: https://github.com/ovn-org/ovn-kubernetes/tree/master/docs
- **GitHub Issues**: https://github.com/ovn-org/ovn-kubernetes/issues
- **Mailing List**: ovn-kubernetes@lists.ovn.org
- **Slack**: #ovn-kubernetes on Kubernetes Slack

### Reporting Issues

When reporting migration issues:

1. Include OVN-Kubernetes version: `ovnkube --version`
2. Include Kubernetes version: `kubectl version`
3. Include CRD versions: `./scripts/check-version-compatibility.sh`
4. Provide error messages and logs
5. Tag issue with `migration` label

---

## Contributing

### Adding Migration Guides

To add a new migration guide:

1. Copy [migration-guide-template.md](migration-guide-template.md)
2. Replace all placeholders with CRD-specific information
3. Test migration scripts thoroughly
4. Update this README with the new guide
5. Submit PR with `documentation` label

**See**: [Migration Guide Template](migration-guide-template.md#template-usage-instructions)

---

### Adding Scripts

To add a new migration script:

1. Follow existing script structure (see [scripts/](scripts/))
2. Add comprehensive error handling
3. Include usage documentation in script header
4. Update [scripts/README.md](scripts/README.md)
5. Make script executable: `chmod +x script.sh`

---

## Related Documentation

- **[CRD API References](../api-reference/crds/)** - Complete API specifications
- **[Example Manifests](../examples/)** - Ready-to-use YAML examples
- **[Traffic Flows](../traffic-flows/)** - Packet flow documentation
- **[Controller Documentation](../controllers/)** - Controller internals

---

## Changelog

| Version | Date | Changes |
|---------|------|---------|
| **1.0** | 2026-04-20 | Initial migration guides (Week 24) |
|  |  | - API versions overview |
|  |  | - Compatibility matrix |
|  |  | - NetworkQoS migration guide (future) |
|  |  | - Deprecated fields tracking |
|  |  | - Migration helper scripts (3 scripts) |
|  |  | - Migration guide template |

---

## Summary

- ✅ **10/11 CRDs at v1** (production-ready, backward compatible)
- ⚠️ **1/11 CRD at v1alpha1** (NetworkQoS - dev/test only)
- ✅ **No deprecated fields** in any v1 CRD
- ✅ **3 migration helper scripts** available
- 📋 **9-month minimum deprecation window** for future changes

**Next Steps**:
1. Run [check-version-compatibility.sh](scripts/check-version-compatibility.sh)
2. Validate manifests with [validate-crd-manifests.sh](scripts/validate-crd-manifests.sh)
3. Review [API Versions Overview](api-versions.md)
4. Bookmark [Compatibility Matrix](compatibility-matrix.md) for upgrades
