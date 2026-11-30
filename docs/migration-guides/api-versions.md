# OVN-Kubernetes CRD API Versions

**Status**: Living Document
**Last Updated**: 2026-04-20
**Audience**: Platform Administrators, Developers, Operators

---

## Overview

This document provides a comprehensive overview of all OVN-Kubernetes Custom Resource Definition (CRD) API versions, their stability guarantees, and versioning policies.

---

## Current API Versions

### Production-Ready (v1) CRDs

The following CRDs are at **v1** (stable) and follow Kubernetes API versioning guarantees:

| CRD | API Version | Status | Introduced | Notes |
|-----|-------------|--------|------------|-------|
| **EgressIP** | `k8s.ovn.org/v1` | ✅ Stable | v0.3.0 | Production-ready |
| **EgressFirewall** | `k8s.ovn.org/v1` | ✅ Stable | v0.3.0 | Production-ready |
| **EgressQoS** | `k8s.ovn.org/v1` | ✅ Stable | v0.4.0 | Production-ready |
| **EgressService** | `k8s.ovn.org/v1` | ✅ Stable | v0.5.0 | Production-ready |
| **RouteAdvertisements** | `k8s.ovn.org/v1` | ✅ Stable | v0.6.0 | Production-ready |
| **VTEP** | `k8s.ovn.org/v1` | ✅ Stable | v0.7.0 | Production-ready |
| **UserDefinedNetwork** | `k8s.ovn.org/v1` | ✅ Stable | v0.7.0 | Production-ready |
| **ClusterUserDefinedNetwork** | `k8s.ovn.org/v1` | ✅ Stable | v0.7.0 | Production-ready |
| **ClusterNetworkConnect** | `k8s.ovn.org/v1` | ✅ Stable | v0.8.0 | Production-ready |
| **AdminPolicyBasedExternalRoute** | `k8s.ovn.org/v1` | ✅ Stable | v0.6.0 | Production-ready |

**Total: 10/11 CRDs at v1 (stable)**

---

### Alpha CRDs

| CRD | API Version | Status | Introduced | Notes |
|-----|-------------|--------|------------|-------|
| **NetworkQoS** | `k8s.ovn.org/v1alpha1` | ⚠️ Alpha | v0.9.0 | Subject to change, see [Migration Guide](networkqos-v1alpha1-to-v1.md) |

**Total: 1/11 CRDs at v1alpha1 (alpha)**

---

## API Stability Guarantees

OVN-Kubernetes follows [Kubernetes API versioning conventions](https://kubernetes.io/docs/reference/using-api/#api-versioning):

### v1 (Stable) Guarantees

**v1** CRDs provide the following guarantees:

✅ **Backward Compatibility**: No breaking changes will be made to v1 APIs
✅ **Field Stability**: Existing fields will not be removed or renamed
✅ **Validation Stability**: Existing validation rules will not become more restrictive
✅ **Semantic Stability**: Field semantics and behavior will not change
✅ **Deprecation Policy**: Deprecated fields will be supported for at least 3 minor releases (9 months minimum)
✅ **Production-Ready**: Safe for production use

**Allowed Changes in v1**:
- Adding new optional fields
- Adding new validation (non-breaking, e.g., additional allowed values)
- Bug fixes that do not change semantics
- Performance improvements
- Documentation updates

**Example**:
```yaml
# This EgressIP v1 manifest will work across all future v1 versions
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: example
spec:
  egressIPs:
  - 203.0.113.10
  namespaceSelector:
    matchLabels:
      env: production
```

---

### v1alpha1 (Alpha) Stability

**v1alpha1** CRDs (NetworkQoS) have **limited stability guarantees**:

⚠️ **Breaking Changes Allowed**: Fields may be renamed, removed, or have semantics changed
⚠️ **No Backward Compatibility**: Upgrades may require manifest changes
⚠️ **Feature Gating**: May be disabled by default
⚠️ **Short Support Window**: May be removed in subsequent releases
⚠️ **Development Use Only**: Not recommended for production

**Alpha API Expectations**:
- APIs may change incompatibly between releases
- Controllers may have bugs or incomplete implementations
- Features may be dropped entirely
- Documentation may be incomplete
- No automated migration tools guaranteed

**Migration Path**: Alpha APIs will be promoted to v1beta1 (beta) or v1 (stable) once mature. See [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md) for future migration planning.

---

## Deprecation Policy

OVN-Kubernetes follows a **minimum 9-month deprecation window** for v1 APIs:

1. **Deprecation Announcement**: Field/feature marked as deprecated in release notes and API documentation
2. **Deprecation Period**: Minimum **3 minor releases** or **9 months** (whichever is longer)
3. **Removal**: Deprecated field/feature removed in a future major release (e.g., v2.0.0)

**Deprecation Markers**:
```yaml
spec:
  oldField: "value"  # DEPRECATED: Use newField instead (deprecated in v1.2.0, removed in v2.0.0)
  newField: "value"
```

**Current Status**: As of 2026-04-20, **no v1 CRD fields are deprecated**.

---

## API Version Lifecycle

```
┌──────────────┐
│  v1alpha1    │  Early development, breaking changes allowed
│   (Alpha)    │  ↓ Promotion (when feature stabilizes)
└──────────────┘

┌──────────────┐
│   v1beta1    │  Feature complete, API mostly stable
│   (Beta)     │  ↓ Promotion (after 2+ releases with no breaking changes)
└──────────────┘

┌──────────────┐
│      v1      │  Production-ready, full backward compatibility
│   (Stable)   │  ✅ Supported indefinitely
└──────────────┘
```

**Note**: OVN-Kubernetes has not used v1beta1 for any CRD. All CRDs went directly from v1alpha1 to v1 upon stabilization.

---

## Version Selection Best Practices

### For Production Workloads

✅ **Use v1 CRDs only**
✅ **Avoid v1alpha1 APIs in production**
✅ **Pin API versions in manifests** (avoid using `latest`)
✅ **Subscribe to release notes** for deprecation announcements
✅ **Test upgrades in staging** before production rollout

**Example Production Manifest**:
```yaml
# Explicitly specify v1 API version
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egress
spec:
  egressIPs:
  - 203.0.113.10
  namespaceSelector:
    matchLabels:
      env: production
```

---

### For Development/Testing

For non-production environments, you may use v1alpha1 APIs to test upcoming features:

```yaml
# Alpha API - may change incompatibly
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: dev-qos
  namespace: development
spec:
  priority: 100
  egress:
  - dscp: 46
    podSelector:
      matchLabels:
        app: test
```

⚠️ **Warning**: Alpha manifests may need to be rewritten when the API is promoted to v1.

---

## Multi-Version Support

OVN-Kubernetes CRDs do **not currently use conversion webhooks**. This means:

- Only one API version is served per CRD
- No automatic conversion between v1alpha1 and v1
- NetworkQoS v1alpha1→v1 migration will require manual manifest updates

**Future Enhancement**: Conversion webhooks may be added when NetworkQoS is promoted to v1, allowing seamless migration.

---

## Checking Installed API Versions

### List All OVN-Kubernetes CRDs

```bash
kubectl get crd | grep k8s.ovn.org
```

**Example Output**:
```
adminpolicybasedexternalroutes.k8s.ovn.org    2025-01-15T10:20:00Z
clusternetworkconnects.k8s.ovn.org            2025-01-15T10:20:00Z
clusteruserdefinednetworks.k8s.ovn.org        2025-01-15T10:20:00Z
egressfirewalls.k8s.ovn.org                   2025-01-15T10:20:00Z
egressips.k8s.ovn.org                         2025-01-15T10:20:00Z
egressqoses.k8s.ovn.org                       2025-01-15T10:20:00Z
egressservices.k8s.ovn.org                    2025-01-15T10:20:00Z
networkqoses.k8s.ovn.org                      2025-01-15T10:20:00Z
routeadvertisements.k8s.ovn.org               2025-01-15T10:20:00Z
userdefinednetworks.k8s.ovn.org               2025-01-15T10:20:00Z
vteps.k8s.ovn.org                             2025-01-15T10:20:00Z
```

---

### Check Specific CRD Version

```bash
kubectl get crd networkqoses.k8s.ovn.org -o jsonpath='{.spec.versions[*].name}'
```

**Example Output**:
```
v1alpha1
```

---

### Check All Served Versions

```bash
kubectl get crd egressips.k8s.ovn.org -o jsonpath='{.spec.versions[?(@.served==true)].name}'
```

**Example Output**:
```
v1
```

---

## Version Compatibility Matrix

### Kubernetes Version Requirements

| OVN-Kubernetes Version | Kubernetes Version | CRD API Versions |
|------------------------|-------------------|------------------|
| **v0.9.x** (current) | 1.28 - 1.34 | v1 (10 CRDs), v1alpha1 (NetworkQoS) |
| **v0.8.x** | 1.26 - 1.30 | v1 (9 CRDs), v1alpha1 (NetworkQoS) |
| **v0.7.x** | 1.24 - 1.28 | v1 (7 CRDs) |
| **v0.6.x** | 1.22 - 1.26 | v1 (5 CRDs) |

**Recommendation**: Use the latest OVN-Kubernetes version compatible with your Kubernetes cluster.

---

### OVN Version Requirements

| OVN-Kubernetes Version | OVN Version | Notes |
|------------------------|-------------|-------|
| **v0.9.x** | OVN 24.03+ | EVPN, NoOverlay transport support |
| **v0.8.x** | OVN 23.09+ | Multi-tenancy features |
| **v0.7.x** | OVN 23.06+ | User Defined Networks |

---

## Migration Guides

### NetworkQoS v1alpha1 → v1

**Status**: Planned (not yet available)

See [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md) for:
- Breaking changes between v1alpha1 and v1
- Field mapping and conversions
- Automated migration scripts
- Validation and testing procedures

**Expected Timeline**: NetworkQoS v1 is targeted for OVN-Kubernetes v1.0.0 (Q3 2026).

---

### Stable CRD Updates (v1 → v1)

v1 CRDs do not require migration guides because they maintain backward compatibility. However, new optional fields may be added.

**Example**: EgressIP v1.2.0 added `maxEgressIPs` field:

```yaml
# Old manifest (v1.1.0) - still works in v1.2.0+
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: example
spec:
  egressIPs:
  - 203.0.113.10

# New manifest (v1.2.0+) - uses new optional field
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: example
spec:
  egressIPs:
  - 203.0.113.10
  maxEgressIPs: 3  # New field, optional
```

---

## Troubleshooting

### Error: "the server doesn't have a resource type 'networkqos'"

**Cause**: NetworkQoS CRD not installed or wrong API version.

**Solution**:
```bash
# Check if CRD exists
kubectl get crd networkqoses.k8s.ovn.org

# Check API version
kubectl get crd networkqoses.k8s.ovn.org -o jsonpath='{.spec.versions[*].name}'

# Verify you're using v1alpha1 (not v1)
apiVersion: k8s.ovn.org/v1alpha1  # Correct
```

---

### Error: "no matches for kind 'NetworkQoS' in version 'k8s.ovn.org/v1'"

**Cause**: Using v1 API version for NetworkQoS (which is v1alpha1).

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

### Error: "field 'spec.oldField' is deprecated"

**Cause**: Using deprecated field in v1 CRD.

**Solution**: Check the CRD API reference for the replacement field and update your manifest.

**Current Status**: No deprecated fields exist in v1 CRDs as of 2026-04-20.

---

## Release Notes Subscription

Stay informed about API changes:

1. **GitHub Releases**: https://github.com/ovn-org/ovn-kubernetes/releases
2. **Release Notes**: Check `CHANGELOG.md` in each release
3. **Deprecation Announcements**: Search for "DEPRECATED" or "Breaking Change"
4. **Mailing List**: Subscribe to ovn-kubernetes-announce@lists.ovn.org

---

## Related Documentation

- [NetworkQoS v1alpha1→v1 Migration Guide](networkqos-v1alpha1-to-v1.md)
- [CRD API References](../api-reference/crds/)
- [Example Manifests](../examples/)
- [Kubernetes API Versioning](https://kubernetes.io/docs/reference/using-api/#api-versioning)

---

## Summary

- ✅ **10/11 CRDs are v1 (stable)** with full backward compatibility guarantees
- ⚠️ **1/11 CRD is v1alpha1 (alpha)**: NetworkQoS (subject to change)
- ✅ **No deprecated fields** in any v1 CRD as of 2026-04-20
- ✅ **9-month minimum deprecation window** for v1 APIs
- 📋 **Use v1 CRDs for production**, avoid v1alpha1

**Next Steps**:
1. Review [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md) if using NetworkQoS
2. Check [Example Manifests](../examples/) for up-to-date YAML examples
3. Subscribe to release notes for deprecation announcements
