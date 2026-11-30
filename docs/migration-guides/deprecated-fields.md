# Deprecated and Removed Fields

**Last Updated**: 2026-04-20
**Audience**: Platform Administrators, Developers

---

## Overview

This document tracks deprecated and removed fields across all OVN-Kubernetes CRDs. As of 2026-04-20, **no fields are currently deprecated** in any v1 CRD.

**Current Status**:
- ✅ **All v1 CRDs**: No deprecated fields
- ⚠️ **NetworkQoS v1alpha1**: No deprecation guarantees (alpha API)

---

## Active Deprecations

**As of 2026-04-20: None**

All v1 CRDs maintain full backward compatibility with no deprecated fields.

---

## Historical Deprecations and Removals

### ClusterUserDefinedNetwork (CUDN)

#### Removed: `spec.network.transport` Explicit Geneve Option

**Status**: ✅ Removed
**Removed In**: v0.9.0
**Reason**: Simplified API - Geneve is the default transport, no need to specify explicitly

**Before (v0.8.x)**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: example
spec:
  network:
    topology: Layer3
    transport: Geneve  # ❌ Explicit Geneve option removed
    layer3:
      role: Primary
      subnets:
      - cidr: "10.150.0.0/16"
```

**After (v0.9.x+)**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: example
spec:
  network:
    topology: Layer3
    # transport: Geneve is now implicit (default)
    # Use transport: NoOverlay or transport: EVPN for non-default transports
    layer3:
      role: Primary
      subnets:
      - cidr: "10.150.0.0/16"
```

**Migration**:
- Simply remove the `transport: Geneve` line
- Geneve is the default and does not need to be specified
- For non-Geneve transports, use `transport: NoOverlay` or `transport: EVPN`

**Impact**: Low - automatic migration, no manifest changes required

---

## Deprecation Policy

OVN-Kubernetes follows a **minimum 9-month deprecation window** for v1 CRD fields:

### Deprecation Process

1. **Announcement**: Field marked as deprecated in release notes and API documentation
2. **Grace Period**: Minimum **3 minor releases** or **9 months** (whichever is longer)
3. **Removal**: Field removed in a major version bump (e.g., v2.0.0)

### Deprecation Markers

When a field is deprecated, it will be documented as:

```yaml
spec:
  oldField: "value"  # DEPRECATED in v1.2.0, removed in v2.0.0: Use newField instead
  newField: "value"  # Replacement
```

---

## How to Check for Deprecated Fields

### Static Analysis

```bash
# Search for deprecated fields in your manifests
grep -r "DEPRECATED\|deprecated" /path/to/manifests/

# Validate manifests against current API
kubectl apply --dry-run=server -f /path/to/manifest.yaml
```

---

### Cluster-Wide Audit

```bash
# Check for deprecated fields in EgressIP resources
kubectl get egressip --all-namespaces -o yaml | grep -i "deprecated"

# Check for deprecated fields in all OVN-Kubernetes CRDs
for crd in egressip egressfirewall egressqos egressservice networkqos routeadvertisements vtep userdefinednetwork clusteruserdefinednetwork clusternetworkconnect adminpolicybasedexternalroute; do
  echo "Checking $crd..."
  kubectl get $crd --all-namespaces -o yaml 2>/dev/null | grep -i "deprecated" && echo "Found deprecated usage in $crd"
done
```

---

## Alpha API Field Stability (NetworkQoS v1alpha1)

NetworkQoS is currently v1alpha1 (alpha) and does **not** follow the deprecation policy:

⚠️ **Alpha API Characteristics**:
- Fields may be renamed or removed without notice
- No deprecation window guaranteed
- Breaking changes allowed between releases

**Recommendation**: Do not use NetworkQoS v1alpha1 in production. Wait for v1 stable.

See [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md) for expected breaking changes when v1 is released.

---

## Monitoring for Deprecations

### Subscribe to Release Notes

Deprecations are announced in:

1. **GitHub Releases**: https://github.com/ovn-org/ovn-kubernetes/releases
2. **Changelog**: `CHANGELOG.md` in each release
3. **API Documentation**: Updated API reference docs
4. **Mailing List**: ovn-kubernetes-announce@lists.ovn.org

**Example Release Note Format**:
```
## Deprecations in v1.2.0

- **EgressIP**: `spec.oldField` is deprecated. Use `spec.newField` instead.
  Deprecated in v1.2.0, will be removed in v2.0.0 (minimum 9 months from now).
```

---

### Automated Validation

Set up CI/CD validation to catch deprecated field usage:

```yaml
# Example GitHub Actions workflow
name: Validate Manifests
on: [push, pull_request]
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
    - name: Checkout
      uses: actions/checkout@v3

    - name: Set up kubectl
      uses: azure/setup-kubectl@v3

    - name: Validate OVN-Kubernetes manifests
      run: |
        # Dry-run apply to catch deprecated fields
        kubectl apply --dry-run=server -f manifests/ || exit 1

        # Check for deprecation warnings in logs
        grep -ri "deprecated" manifests/ && echo "WARNING: Deprecated fields found" && exit 1
```

---

## Removed Features (Not Fields)

### Docker Runtime Support

**Status**: ✅ Removed
**Removed In**: v0.8.0
**Replacement**: containerd, CRI-O

**Migration**:
```bash
# Switch container runtime before upgrading to v0.8.0+
# Example for containerd:
systemctl stop kubelet
systemctl stop docker
systemctl enable containerd
systemctl start containerd
systemctl start kubelet
```

---

## Field Rename History

### No Field Renames in v1 CRDs

All v1 CRDs were stabilized with their current field names. No renames have occurred in v1 APIs.

**Future Renames**: If a field rename is necessary, the old field will be deprecated with a minimum 9-month window before removal.

---

## CRD Version Upgrades

### No v1alpha1 → v1 Migrations Yet

As of 2026-04-20, no CRD has completed a v1alpha1 → v1 migration requiring field changes.

**Upcoming**: NetworkQoS v1alpha1 → v1 is planned for Q3 2026. See [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md) for expected field changes.

---

## Validation Changes

### Stricter Validation (Non-Breaking)

Some CRDs have added stricter validation in newer versions (non-breaking changes):

#### EgressIP CIDR Validation

**v0.7.x and earlier**:
```yaml
spec:
  egressIPs:
  - "203.0.113.10/24"  # ✅ Accepted (but incorrect - should be /32)
```

**v0.8.x and later**:
```yaml
spec:
  egressIPs:
  - "203.0.113.10/24"  # ❌ Rejected: EgressIP must be /32 (single IP)
  - "203.0.113.10"     # ✅ Correct format
```

**Migration**: Remove CIDR notation from EgressIP addresses (e.g., `/24`, `/32`).

---

## FAQ

### Q: How do I know if my manifests use deprecated fields?

**A**: Run `kubectl apply --dry-run=server -f manifest.yaml`. Warnings will appear if deprecated fields are used.

---

### Q: What happens if I use a deprecated field?

**A**: The resource will be accepted, but you'll see a warning in the API server logs and CLI output. The field will continue to work until it's removed in a future major version.

---

### Q: How long do I have to migrate away from a deprecated field?

**A**: Minimum **9 months** or **3 minor releases** (whichever is longer) from the deprecation announcement.

---

### Q: Will conversion webhooks handle field renames automatically?

**A**: Potentially. Conversion webhooks (if implemented for NetworkQoS v1alpha1→v1) can automatically translate old field names to new ones. However, you should still update manifests to use the new field names.

---

### Q: Are there any deprecated fields in v1 CRDs right now?

**A**: No. As of 2026-04-20, all v1 CRDs have no deprecated fields.

---

## Reporting Deprecation Issues

If you discover an undocumented deprecation or field removal:

1. **Check Release Notes**: Verify the change was announced
2. **Search GitHub Issues**: See if others have reported it
3. **Open Issue**: If not documented, open a GitHub issue with:
   - CRD name and version
   - Field name and old/new values
   - OVN-Kubernetes version where it was removed
   - Impact on your workloads

**GitHub**: https://github.com/ovn-org/ovn-kubernetes/issues

---

## Related Documentation

- [API Versions Overview](api-versions.md)
- [Compatibility Matrix](compatibility-matrix.md)
- [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md)
- [CRD API References](../api-reference/crds/)

---

## Summary

- ✅ **No deprecated fields** in any v1 CRD as of 2026-04-20
- ✅ **9-month minimum deprecation window** for future changes
- ⚠️ **NetworkQoS v1alpha1**: No deprecation guarantees (alpha API)
- 📋 **Subscribe to release notes** to stay informed of deprecations
- 🔧 **Use `kubectl apply --dry-run`** to catch deprecated field usage

**Next Steps**:
1. Audit your manifests for deprecated fields (currently: none)
2. Subscribe to release notes for future announcements
3. Review [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md) if using v1alpha1
