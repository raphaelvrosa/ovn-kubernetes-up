# OVN-Kubernetes Compatibility Matrix

**Last Updated**: 2026-04-20
**Audience**: Platform Administrators, Release Managers

---

## Overview

This document provides comprehensive compatibility matrices for OVN-Kubernetes CRD API versions, Kubernetes versions, OVN versions, and feature availability across releases.

---

## CRD API Version Matrix

### Current Release (v0.9.x)

| CRD | API Version | Kubernetes Min | Kubernetes Max | Status | Notes |
|-----|-------------|----------------|----------------|--------|-------|
| **EgressIP** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Production-ready |
| **EgressFirewall** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Production-ready |
| **EgressQoS** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Production-ready |
| **EgressService** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Production-ready |
| **NetworkQoS** | `k8s.ovn.org/v1alpha1` | 1.28 | 1.34 | ⚠️ Alpha | Dev/test only |
| **RouteAdvertisements** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Requires FRR/MetalLB |
| **VTEP** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | EVPN support |
| **UserDefinedNetwork** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Multi-tenancy |
| **ClusterUserDefinedNetwork** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | Multi-tenancy |
| **ClusterNetworkConnect** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | UDN interconnection |
| **AdminPolicyBasedExternalRoute** | `k8s.ovn.org/v1` | 1.28 | 1.34 | ✅ Stable | External routing with BFD |

---

### Historical Releases

| OVN-K Version | Release Date | CRDs at v1 | CRDs at v1alpha1 | Kubernetes Versions |
|---------------|--------------|------------|------------------|---------------------|
| **v0.9.x** | 2025-12 | 10 | 1 (NetworkQoS) | 1.28 - 1.34 |
| **v0.8.x** | 2025-06 | 9 | 1 (NetworkQoS) | 1.26 - 1.30 |
| **v0.7.x** | 2024-12 | 7 | 3 (NetworkQoS, VTEP, UDN) | 1.24 - 1.28 |
| **v0.6.x** | 2024-06 | 5 | 5 | 1.22 - 1.26 |
| **v0.5.x** | 2023-12 | 4 | 3 | 1.20 - 1.24 |

---

## Kubernetes Version Compatibility

### Supported Kubernetes Versions

| OVN-Kubernetes Version | Minimum K8s | Maximum K8s | Recommended K8s | Notes |
|------------------------|-------------|-------------|-----------------|-------|
| **v0.9.x** | 1.28 | 1.34 | 1.34 | Current release |
| **v0.8.x** | 1.26 | 1.30 | 1.30 | Security updates only |
| **v0.7.x** | 1.24 | 1.28 | 1.28 | EOL 2026-06 |
| **v0.6.x** | 1.22 | 1.26 | 1.26 | EOL 2025-12 |

**Recommendation**: Use the latest OVN-Kubernetes version compatible with your Kubernetes cluster.

---

### Kubernetes API Dependencies

| Feature | Requires K8s Version | Reason |
|---------|---------------------|--------|
| **Multi-tenancy (UDN)** | 1.26+ | NetworkAttachmentDefinition v1 |
| **AdminNetworkPolicy** | 1.28+ | ANP API v1alpha1 |
| **IPv6 Dual-Stack** | 1.23+ | Dual-stack Services GA |
| **EndpointSlice** | 1.21+ | EndpointSlice GA (replaces Endpoints) |
| **Server-Side Apply** | 1.22+ | SSA for CRD status updates |

---

## OVN Version Compatibility

### OVN Version Requirements

| OVN-Kubernetes Version | Minimum OVN | Maximum OVN | Recommended OVN | Key Features |
|------------------------|-------------|-------------|-----------------|--------------|
| **v0.9.x** | 24.03 | 24.09 | 24.09 | EVPN, NoOverlay, BFD |
| **v0.8.x** | 23.09 | 24.03 | 24.03 | Multi-tenancy, VTEP |
| **v0.7.x** | 23.06 | 23.09 | 23.09 | UDN, Layer2/Layer3 |
| **v0.6.x** | 23.03 | 23.06 | 23.06 | RouteAdvertisements |

**Note**: Using a newer OVN version than recommended may work but is not officially tested.

---

### OVN Feature Requirements

| OVN-Kubernetes Feature | Minimum OVN Version | OVN Feature Dependency |
|------------------------|---------------------|------------------------|
| **EVPN Transport** | 24.03 | EVPN support in ovn-controller |
| **NoOverlay Transport** | 24.03 | Direct routing without Geneve |
| **BFD (AdminPolicyBasedExternalRoute)** | 23.09 | BFD protocol support |
| **VTEP** | 23.06 | VXLAN tunnel endpoints |
| **QoS Bandwidth Policing** | 23.03 | QoS policing actions |

---

## OpenShift Compatibility

### OpenShift Container Platform (OCP)

| OCP Version | OVN-Kubernetes Version | Kubernetes Version | OVN Version | Notes |
|-------------|------------------------|--------------------| ------------|-------|
| **4.18** | v0.9.x | 1.34 | 24.09 | Current |
| **4.17** | v0.8.x | 1.30 | 24.03 | Supported |
| **4.16** | v0.7.x | 1.28 | 23.09 | Supported |
| **4.15** | v0.6.x | 1.26 | 23.06 | EOL soon |

**OpenShift-Specific Features**:
- Egress Router (replaces EgressIP in some scenarios)
- Hybrid Networking (OVN + OpenShift SDN)
- Network Policy logging (via EgressFirewall)

---

## Feature Availability Matrix

### Egress Features

| Feature | OVN-K Version | API Version | Production Ready | Notes |
|---------|---------------|-------------|------------------|-------|
| **EgressIP** | v0.3.0+ | v1 | ✅ Yes | Stable since v0.3.0 |
| **EgressFirewall** | v0.3.0+ | v1 | ✅ Yes | DNS support in v0.4.0+ |
| **EgressQoS** | v0.4.0+ | v1 | ✅ Yes | DSCP marking only |
| **EgressService** | v0.5.0+ | v1 | ✅ Yes | Service-level egress IP |
| **NetworkQoS** | v0.9.0+ | v1alpha1 | ⚠️ No | Alpha - bandwidth policing |

---

### Network Features

| Feature | OVN-K Version | API Version | Production Ready | Notes |
|---------|---------------|-------------|------------------|-------|
| **UserDefinedNetwork** | v0.7.0+ | v1 | ✅ Yes | Layer2, Layer3, Localnet |
| **ClusterUserDefinedNetwork** | v0.7.0+ | v1 | ✅ Yes | Multi-namespace networks |
| **ClusterNetworkConnect** | v0.8.0+ | v1 | ✅ Yes | UDN interconnection |
| **VTEP** | v0.7.0+ | v1 | ✅ Yes | EVPN integration |

---

### Routing Features

| Feature | OVN-K Version | API Version | Production Ready | Notes |
|---------|---------------|-------------|------------------|-------|
| **RouteAdvertisements** | v0.6.0+ | v1 | ✅ Yes | Requires FRR/MetalLB |
| **AdminPolicyBasedExternalRoute** | v0.6.0+ | v1 | ✅ Yes | BFD support in v0.8.0+ |
| **BGP Integration** | v0.6.0+ | External | ✅ Yes | Via FRRConfiguration (MetalLB) |

---

## Transport Mode Compatibility

### Overlay Transports

| Transport | OVN-K Version | OVN Version | Use Case | Performance |
|-----------|---------------|-------------|----------|-------------|
| **Geneve** | v0.1.0+ | 20.03+ | Default | ~50µs overhead |
| **STT** | v0.1.0+ | 20.03+ | Legacy | Similar to Geneve |
| **VXLAN** | v0.1.0+ | 20.03+ | Compatibility | Older hardware |

---

### No-Overlay Transports

| Transport | OVN-K Version | OVN Version | Use Case | Performance |
|-----------|---------------|-------------|----------|-------------|
| **NoOverlay** | v0.9.0+ | 24.03+ | Edge, low-latency | No encap overhead |
| **Localnet** | v0.7.0+ | 23.06+ | Provider networks | Direct host routing |

---

### EVPN Transport

| Transport | OVN-K Version | OVN Version | Use Case | Requirements |
|-----------|---------------|-------------|----------|--------------|
| **EVPN** | v0.9.0+ | 24.03+ | DC fabric integration | VTEP + external EVPN fabric |

---

## Platform Compatibility

### Cloud Providers

| Platform | OVN-K Version | Features | Notes |
|----------|---------------|----------|-------|
| **AWS** | v0.3.0+ | EgressIP, EgressFirewall, EgressQoS, RouteAdvertisements | EgressIP uses Elastic IPs |
| **Azure** | v0.3.0+ | EgressIP, EgressFirewall, EgressQoS | EgressIP uses Public IPs |
| **GCP** | v0.3.0+ | EgressIP, EgressFirewall, EgressQoS | EgressIP uses External IPs |
| **Bare-Metal** | v0.6.0+ | All features | RouteAdvertisements requires FRR |
| **VMware vSphere** | v0.7.0+ | UDN, VTEP, EVPN | EVPN for vSphere integration |

---

### Container Runtimes

| Runtime | OVN-K Version | Notes |
|---------|---------------|-------|
| **containerd** | v0.1.0+ | Recommended |
| **CRI-O** | v0.1.0+ | Default on OpenShift |
| **Docker** | v0.1.0 - v0.7.x | Removed in v0.8.0+ |

---

## Migration Paths

### CRD Version Migrations

| From | To | Migration Required | Conversion Webhook | Notes |
|------|----|--------------------|--------------------| ------|
| **NetworkQoS v1alpha1** | **v1** (future) | ✅ Yes | ⏳ Planned | See [Migration Guide](networkqos-v1alpha1-to-v1.md) |
| **All other v1 CRDs** | **v1.x** | ❌ No | N/A | Backward compatible |

---

### OVN-Kubernetes Version Upgrades

| From | To | Breaking Changes | Notes |
|------|-----|------------------|-------|
| **v0.8.x** | **v0.9.x** | ❌ No | In-place upgrade supported |
| **v0.7.x** | **v0.9.x** | ⚠️ Minor | Test in staging first |
| **v0.6.x** | **v0.9.x** | ⚠️ Yes | Two-step upgrade recommended (→v0.8.x→v0.9.x) |

---

## Deprecation Timeline

### CRD API Versions

| API | Version | Status | Deprecated In | Removed In | Notes |
|-----|---------|--------|---------------|------------|-------|
| **NetworkQoS** | v1alpha1 | ⚠️ Alpha | N/A (not deprecated yet) | Q1 2027 (planned) | Will be replaced by v1 |
| **All v1 CRDs** | v1 | ✅ Stable | N/A | N/A | No deprecation planned |

**No deprecated CRD fields** exist in any v1 API as of 2026-04-20.

---

### Features

| Feature | Deprecated In | Removed In | Replacement | Notes |
|---------|---------------|------------|-------------|-------|
| **Docker Runtime** | v0.7.0 | v0.8.0 | containerd, CRI-O | Use containerd going forward |
| **Endpoints** | v0.6.0 | N/A (K8s deprecation) | EndpointSlice | Kubernetes native deprecation |

---

## Testing Compatibility

### How to Check Compatibility

#### Check CRD API Versions

```bash
# List all OVN-Kubernetes CRDs with versions
kubectl get crd -o custom-columns=NAME:.metadata.name,VERSIONS:.spec.versions[*].name | grep k8s.ovn.org
```

**Example Output**:
```
NAME                                              VERSIONS
adminpolicybasedexternalroutes.k8s.ovn.org        v1
egressips.k8s.ovn.org                             v1
networkqoses.k8s.ovn.org                          v1alpha1
```

---

#### Check OVN-Kubernetes Version

```bash
# From ovnkube-node pod
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -- ovnkube --version

# From deployment annotation
kubectl get deployment -n ovn-kubernetes ovnkube-master -o jsonpath='{.metadata.annotations.version}'
```

---

#### Check OVN Version

```bash
# From ovnkube-node pod
kubectl exec -n ovn-kubernetes ovnkube-node-<pod> -- ovn-nbctl --version

# Expected output:
ovn-nbctl (Open vSwitch) 24.09.0
```

---

#### Check Kubernetes Version

```bash
kubectl version --short

# Example output:
# Client Version: v1.34.1
# Server Version: v1.34.1
```

---

## Compatibility FAQs

### Q: Can I use OVN-Kubernetes v0.9.x with Kubernetes 1.27?

**A**: No. OVN-Kubernetes v0.9.x requires Kubernetes 1.28 or newer. Use OVN-Kubernetes v0.8.x for Kubernetes 1.26-1.30.

---

### Q: Can I upgrade directly from OVN-Kubernetes v0.6.x to v0.9.x?

**A**: Not recommended. Use a two-step upgrade: v0.6.x → v0.8.x → v0.9.x to minimize risk.

---

### Q: Will NetworkQoS v1alpha1 resources break when v1 is released?

**A**: No. v1alpha1 will continue to work during a 6-month deprecation period. However, you should migrate to v1 during this window.

---

### Q: Can I use EVPN transport on OVN 23.09?

**A**: No. EVPN transport requires OVN 24.03 or newer.

---

### Q: Do I need to upgrade OVN when upgrading OVN-Kubernetes?

**A**: Usually yes. Check the OVN Version Requirements table for the minimum OVN version required by your OVN-Kubernetes version.

---

### Q: Can I run multiple CRD API versions simultaneously?

**A**: NetworkQoS only serves v1alpha1 currently. When v1 is released, conversion webhooks (if implemented) will allow both v1 and v1alpha1 to be served simultaneously.

---

## Getting Help

- **Version Questions**: https://github.com/ovn-org/ovn-kubernetes/discussions
- **Compatibility Issues**: https://github.com/ovn-org/ovn-kubernetes/issues
- **Mailing List**: ovn-kubernetes@lists.ovn.org

---

## Related Documentation

- [API Versions Overview](api-versions.md)
- [NetworkQoS Migration Guide](networkqos-v1alpha1-to-v1.md)
- [CRD API References](../api-reference/crds/)
- [Release Notes](https://github.com/ovn-org/ovn-kubernetes/releases)

---

## Summary

- ✅ **10/11 CRDs at v1** (production-ready)
- ⚠️ **1/11 CRD at v1alpha1** (NetworkQoS - dev/test only)
- 🎯 **Kubernetes**: 1.28 - 1.34 supported (v0.9.x)
- 🎯 **OVN**: 24.03+ required (v0.9.x)
- ✅ **Backward compatible**: v1 CRDs maintain compatibility
- ⏳ **NetworkQoS v1**: Planned Q3 2026

**Next Steps**:
1. Verify your versions: `kubectl version && ovn-nbctl --version`
2. Check CRD API versions: `kubectl get crd | grep k8s.ovn.org`
3. Plan upgrades using compatibility matrix
4. Subscribe to release notes for updates
