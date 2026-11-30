# DNS Name Resolver Cluster Controller - Validation Report

**Date**: 2026-05-26  
**Cluster**: kind (3-node, ovn-kubernetes default)  
**Status**: ⚠️ CONFIGURATION-ONLY VALIDATION - Feature disabled in cluster

---

## Validation Summary

| Category | Items Tested | Pass | Fail | Notes |
|----------|--------------|------|------|-------|
| **Feature Flags** | 2 | 1 | 1 | egress-firewall enabled, dns-name-resolver disabled ✅/❌ |
| **EgressFirewall CRD** | 1 | 1 | 0 | CRD exists ✅ |
| **DNSNameResolver CRD** | 1 | 0 | 1 | CRD does NOT exist (feature disabled) ❌ |
| **Configuration** | 1 | 0 | 1 | Configuration section missing ❌ |
| **Controller Status** | 1 | 0 | 1 | Controller NOT running (feature disabled) ❌ |

**Overall Assessment**: **Cannot perform functional validation** because `--enable-dns-name-resolver` flag is disabled in the cluster. Configuration section is missing from documentation.

---

## Key Findings

### ❌ Feature Disabled in Cluster

**Documentation Claims** (Line 26):
> **Feature Flags**: Enabled when `enable-egress-firewall=true` AND `enable-dns-name-resolver=true`

**Actual Cluster Configuration**:
```bash
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep -E "egress-firewall|dns-name-resolver"

# Output:
--enable-egress-firewall     ✅ ENABLED
# --enable-dns-name-resolver NOT PRESENT (disabled)
```

**Environment Variable**:
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ENABLE_DNSNAMERESOLVER"

# Output:
OVN_ENABLE_DNSNAMERESOLVER=false    ❌ DISABLED
```

**Impact**: Controller is NOT running because one of the two required feature flags is disabled.

---

## Configuration Verification

### ✅ EgressFirewall Feature Enabled

**Verified**:
```bash
# Flag present in running process
--enable-egress-firewall    ✅

# CRD exists
kubectl get crd egressfirewalls.k8s.ovn.org
# Output: customresourcedefinition.apiextensions.k8s.io/egressfirewalls.k8s.ovn.org
```

### ❌ DNSNameResolver Feature Disabled

**Verified**:
```bash
# Flag NOT in running process (disabled)

# Environment variable set to false
OVN_ENABLE_DNSNAMERESOLVER=false

# CRD does NOT exist
kubectl get crd dnsnameresolver.k8s.ovn.org
# Output: CRD not found
```

**Consequence**: Since `--enable-dns-name-resolver` is disabled, the DNSNameResolver controller does NOT start, and DNSNameResolver CRD is not installed.

---

## Detailed Findings

### 1. ✅ EgressFirewall CRD - VALIDATED

**Documentation Claims**:
- EgressFirewall CRD (`k8s.ovn.org/v1.EgressFirewall`) is watched by controller

**Actual Cluster**:
```bash
kubectl get crd egressfirewalls.k8s.ovn.org -o jsonpath='{.metadata.name}'
# Output: egressfirewalls.k8s.ovn.org  ✅
```

✅ **CORRECT** - EgressFirewall CRD exists (part of base ovn-kubernetes, not dependent on dns-name-resolver flag)

---

### 2. ❌ DNSNameResolver CRD - NOT PRESENT

**Documentation Claims** (Line 29-30):
```markdown
**API Versions**:
- network.openshift.io/v1alpha1 (DNSNameResolver - OpenShift API)
```

**Actual Cluster**:
```bash
kubectl get crd | grep -i dnsnameresolver
# Output: (empty)
```

❌ **NOT PRESENT** - DNSNameResolver CRD not installed because `--enable-dns-name-resolver=false`

**Note**: The documentation correctly states this is an OpenShift API (`network.openshift.io/v1alpha1`), which may not be available in all clusters.

---

### 3. ❌ Controller Status - NOT RUNNING

**Expected**:
- Controller should create DNSNameResolver objects when EgressFirewall rules contain DNS names

**Actual Cluster**:
```bash
# No logs about DNSNameResolver controller
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=200 | grep -i "dnsnameresolver\|dns-name-resolver"
# Output: (empty)

# No EgressFirewall objects to trigger DNSNameResolver creation
kubectl get egressfirewalls.k8s.ovn.org -A
# Output: No resources found
```

❌ **NOT RUNNING** - Controller is disabled, cannot validate functionality

---

### 4. ❌ Configuration Section - MISSING

**Documentation**:
- **NONE** - No Configuration section exists in the documentation

**Actual Flags Available**:
```bash
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- /usr/bin/ovnkube --help | grep -A2 "egress-firewall\|dns-name-resolver"

# Output:
--enable-egress-firewall               Use EgressFirewall CRD feature with ovn-kubernetes. (default: false)
--enable-dns-name-resolver             Use DNSNameResolver CRD feature with ovn-kubernetes. (default: false)
```

**Issue**: Documentation has NO Configuration section documenting:
- `--enable-egress-firewall` flag (prerequisite)
- `--enable-dns-name-resolver` flag (required for this controller)
- `OVN_ENABLE_DNSNAMERESOLVER` environment variable
- Prerequisites that BOTH flags must be enabled

**Impact**: HIGH - Users don't know how to enable this controller

---

## Issues Requiring Documentation Updates

### High Priority

1. **❌ Missing Configuration Section** (Should be after "Overview", before "Architecture")
   - **Current**: No configuration section exists
   - **Issue**: 2 required command-line flags completely undocumented
   - **Action**: Add Configuration section with prerequisites

**Proposed Addition** (Insert after line 38, before "## Architecture"):

```markdown
## Configuration

### Prerequisites

This controller only runs when **BOTH** feature flags are enabled:
- `--enable-egress-firewall=true` (prerequisite for EgressFirewall feature)
- `--enable-dns-name-resolver=true` (enables this controller)

If either flag is disabled, the controller will NOT start.

**CRD Dependencies**:
- **EgressFirewall CRD**: Always installed with ovn-kubernetes (k8s.ovn.org/v1)
- **DNSNameResolver CRD**: Only installed when `--enable-dns-name-resolver=true` (network.openshift.io/v1alpha1)

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-egress-firewall` | `false` | Enable EgressFirewall CRD feature (REQUIRED prerequisite) |
| `--enable-dns-name-resolver` | `false` | Enable DNSNameResolver CRD feature and this controller (REQUIRED) |

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flags
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep -E "egress-firewall|dns-name-resolver"

# Current settings in this cluster:
# --enable-egress-firewall (enabled)
# --enable-dns-name-resolver (NOT present - DISABLED)
```

### Environment Variables

**Feature Configuration**:

- `OVN_ENABLE_DNSNAMERESOLVER` - Set to `"true"` to enable DNSNameResolver feature (default: `"false"`)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ENABLE_DNSNAMERESOLVER"

# Output:
# OVN_ENABLE_DNSNAMERESOLVER=false (DISABLED - controller not running)
```

**Note**: When this feature is disabled:
- DNSNameResolver controller does NOT start
- DNSNameResolver CRD is NOT installed
- EgressFirewall rules with DNS names will NOT work (cannot resolve to IPs)
```

---

## Validation Limitations

### Features Not Testable (Controller Disabled)

Since `--enable-dns-name-resolver=false` in this cluster, the following cannot be validated:

1. **DNSNameResolver CRD Installation**
   - Requires: Feature flag enabled
   - Status: Flag disabled, CRD not installed

2. **EgressFirewall DNS Name Extraction**
   - Requires: EgressFirewall object with DNS name in rule
   - Requires: DNSNameResolver controller running
   - Status: No EgressFirewall objects, controller not running

3. **DNSNameResolver Creation**
   - Requires: EgressFirewall with DNS names
   - Status: Cannot test without feature enabled

4. **Namespace Tracking**
   - Requires: Multiple EgressFirewalls using same DNS name
   - Status: Cannot test without controller

5. **DNSNameResolver Deletion**
   - Requires: Last EgressFirewall using DNS name deleted
   - Status: Cannot test without controller

### What Was Validated

✅ **EgressFirewall CRD Exists**: Base CRD installed  
✅ **Feature Flags Available**: Both flags exist in --help  
❌ **Controller Running**: NOT running (feature disabled)  
❌ **Configuration Section**: Missing from documentation

---

## Test Scenario (Hypothetical)

To fully validate this controller, you would need to:

1. **Enable the feature flags**:
   ```bash
   # In deployment or daemonset configuration
   --enable-egress-firewall=true
   --enable-dns-name-resolver=true
   
   # Or via environment variable
   OVN_ENABLE_DNSNAMERESOLVER=true
   ```

2. **Verify DNSNameResolver CRD is installed**:
   ```bash
   kubectl get crd dnsnameresolver.network.openshift.io
   ```

3. **Create an EgressFirewall with DNS name**:
   ```yaml
   apiVersion: k8s.ovn.org/v1
   kind: EgressFirewall
   metadata:
     name: test-dns-egress
     namespace: default
   spec:
     egress:
     - type: Allow
       to:
         dnsName: "www.example.com"
     - type: Deny
       to:
         cidrSelector: "0.0.0.0/0"
   ```

4. **Verify DNSNameResolver created**:
   ```bash
   kubectl get dnsnameresolver -n ovn-kubernetes
   # Should show a DNSNameResolver object with name like "dns-9w4k5b2d"
   
   kubectl get dnsnameresolver -n ovn-kubernetes <name> -o yaml
   # Should show:
   # spec:
   #   name: www.example.com
   # status:
   #   resolvedNames:
   #   - dnsName: www.example.com
   #     resolvedAddresses:
   #     - ip: "93.184.216.34"  # (example IP)
   ```

5. **Verify cleanup on deletion**:
   ```bash
   kubectl delete egressfirewall test-dns-egress -n default
   
   # DNSNameResolver should be deleted if no other EgressFirewall uses www.example.com
   kubectl get dnsnameresolver -n ovn-kubernetes
   ```

**Note**: This scenario was not executed because the feature is disabled in this cluster.

---

## Validation Test Suite

Commands that should work after enabling the feature:

```bash
#!/bin/bash
# DNSNameResolver Cluster Controller Validation Suite
# PREREQUISITE: --enable-dns-name-resolver=true

set -e

echo "1. Checking if feature flags are enabled..."
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep -E "enable-egress-firewall|enable-dns-name-resolver" || echo "WARNING: Feature flags not enabled"

echo "2. Checking if DNSNameResolver CRD exists..."
kubectl get crd dnsnameresolver.network.openshift.io -o name || echo "ERROR: DNSNameResolver CRD not installed"

echo "3. Listing EgressFirewalls..."
kubectl get egressfirewalls.k8s.ovn.org -A

echo "4. Listing DNSNameResolvers..."
kubectl get dnsnameresolver -n ovn-kubernetes

echo "5. Checking environment variable..."
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ENABLE_DNSNAMERESOLVER"

echo "✅ Validation commands complete (feature may be disabled)"
```

---

## Next Steps

1. **Immediate**:
   - ✅ Document that feature is disabled in this cluster
   - ⏳ Add Configuration section to documentation
   - ⏳ Document prerequisites clearly

2. **Future** (requires cluster with feature enabled):
   - Test DNSNameResolver creation from EgressFirewall
   - Validate namespace tracking for shared DNS names
   - Test DNSNameResolver deletion when no longer used
   - Validate reconciliation with zone-level DNS resolver

3. **Documentation Enhancement**:
   - Add note about OpenShift API dependency
   - Document behavior when feature is disabled
   - Add troubleshooting for "DNSNameResolver CRD not found"
   - Explain relationship with EgressFirewall Zone Controller

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-26 | Documentation Team | Configuration-only validation - feature disabled in cluster |

**Status**: ⚠️ **CONFIGURATION-ONLY VALIDATION** - Cannot test functionality with feature disabled  
**Feature Status**: DISABLED in this cluster (`OVN_ENABLE_DNSNAMERESOLVER=false`)  
**Documentation Score**: 0% (No Configuration section)  
**Next Controller**: NetworkConnect Cluster Controller (P3)
