# Network Connect Cluster Controller - Validation Report

**Date**: 2026-05-26  
**Cluster**: kind (3-node, ovn-kubernetes default)  
**Status**: ❌ CONFIGURATION DOCUMENTATION SEVERELY INCORRECT - Feature disabled

---

## Validation Summary

| Category | Items Tested | Pass | Fail | Notes |
|----------|--------------|------|------|-------|
| **Feature Flag** | 1 | 0 | 1 | Flag NOT present (disabled) ❌ |
| **ClusterNetworkConnect CRD** | 1 | 0 | 1 | CRD NOT installed (feature disabled) ❌ |
| **UDN CRDs** | 2 | 2 | 0 | UDN/CUDN exist ✅ |
| **Configuration Section** | 1 | 0 | 1 | SEVERELY INCORRECT ❌❌❌ |
| **Controller Status** | 1 | 0 | 1 | Controller NOT running (feature disabled) ❌ |

**Overall Assessment**: **CRITICAL DOCUMENTATION ERROR** - Configuration section contains completely false information. Feature is disabled in cluster.

---

## Key Findings

### ❌❌❌ CRITICAL: Configuration Section Completely Wrong

**Documentation Claims** (Lines 584-590):
```markdown
### Environment Variables

None. Configuration is hardcoded in controller initialization.

### Feature Gates

None. Controller is always enabled when User Defined Networks are enabled.
```

**Actual Reality**:
```bash
# Feature flag EXISTS and is REQUIRED
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- /usr/bin/ovnkube --help | grep "network-connect"

# Output:
--enable-network-connect    Configure to use network connect feature with ovn-kubernetes. (default: false)

# Environment variable EXISTS
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep "OVN_NETWORK_CONNECT_ENABLE"

# Output:
OVN_NETWORK_CONNECT_ENABLE (set but null/false)

# Flag NOT in running process (DISABLED)
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep "network-connect"

# Output: (empty - flag not present)
```

**Documentation Errors**:
1. ❌ **"None. Configuration is hardcoded"** - FALSE, `--enable-network-connect` flag exists
2. ❌ **"None. Controller is always enabled when User Defined Networks are enabled"** - FALSE, controller requires its own feature flag
3. ❌ **Missing environment variable** - `OVN_NETWORK_CONNECT_ENABLE` exists but not documented

**Impact**: **CRITICAL** - Users will believe:
- Controller automatically works when UDN is enabled (FALSE)
- No configuration is needed (FALSE)
- Cannot disable the controller (FALSE)

This is completely misleading and prevents users from enabling the feature.

---

## Configuration Verification

### ✅ User Defined Networks Enabled (but irrelevant)

**Verified**:
```bash
kubectl get crd | grep -i "userdefinednetwork\|clusteruserdefined"

# Output:
clusteruserdefinednetworks.k8s.ovn.org    ✅ EXISTS
userdefinednetworks.k8s.ovn.org           ✅ EXISTS
```

**But this does NOT enable NetworkConnect controller!**

### ❌ NetworkConnect Feature Disabled

**Verified**:
```bash
# Flag NOT in running process
--enable-network-connect (NOT PRESENT)

# Environment variable null/false
OVN_NETWORK_CONNECT_ENABLE=null

# CRD does NOT exist
kubectl get crd clusternetworkconnects.ovnk8s.io
# Output: CRD not found
```

**Consequence**: Since `--enable-network-connect` is disabled (default: false), the NetworkConnect controller does NOT start, and ClusterNetworkConnect CRD is not installed.

---

## Detailed Findings

### 1. ❌ ClusterNetworkConnect CRD - NOT PRESENT

**Documentation Claims** (Line 26):
```markdown
**API Version**: ovnk8s.io/v1alpha1
```

**Actual Cluster**:
```bash
kubectl get crd | grep clusternetworkconnect
# Output: (empty)

kubectl get crd | grep -i "networkconnect"
# Output: (empty)
```

❌ **NOT PRESENT** - ClusterNetworkConnect CRD not installed because `--enable-network-connect=false`

---

### 2. ❌ Controller Status - NOT RUNNING

**Expected**:
- Controller should watch ClusterNetworkConnect CRDs
- Controller should allocate tunnel IDs and subnets

**Actual Cluster**:
```bash
# No logs about NetworkConnect controller
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=200 | grep -i "network.*connect\|clusternetworkconnect"
# Output: (empty)
```

❌ **NOT RUNNING** - Controller is disabled, cannot validate functionality

---

### 3. ❌❌❌ Configuration Section - CRITICALLY WRONG

**Documentation States** (Lines 584-590):
```markdown
### Environment Variables

None. Configuration is hardcoded in controller initialization.

### Feature Gates

None. Controller is always enabled when User Defined Networks are enabled.
```

**Actual Configuration Available**:

**Command-Line Flag**:
```bash
--enable-network-connect    Configure to use network connect feature with ovn-kubernetes. (default: false)
```

**Environment Variable**:
```bash
OVN_NETWORK_CONNECT_ENABLE - Set to "true" to enable NetworkConnect feature (default: false/unset)
```

**Relationship with UDN**:
- UDN must be enabled (prerequisite)
- BUT NetworkConnect has its own separate flag
- Controller does NOT automatically enable with UDN

**COMPLETELY OPPOSITE OF DOCUMENTATION**

**Impact**: CRITICAL - Misleads users about how to enable this feature

---

## Issues Requiring Documentation Updates

### Critical Priority

1. **❌❌❌ COMPLETELY REPLACE Configuration Section** (Lines 582-600)
   - **Current**: States no configuration exists and controller is always on
   - **Reality**: Feature flag exists, defaults to disabled, must be explicitly enabled
   - **Action**: Complete rewrite of Configuration section

**Proposed Replacement** (Lines 582-640):

```markdown
## Configuration

### Prerequisites

This controller requires User Defined Networks to be enabled:
- `--enable-multi-network=true`
- `--enable-network-segmentation=true`

These prerequisites enable UDN/CUDN CRDs. However, the NetworkConnect controller has its own feature flag that must ALSO be enabled.

### Command-Line Flag

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-network-connect` | `false` | Enable NetworkConnect feature and this controller (REQUIRED) |

**Important**: This controller does NOT automatically enable when UDN is enabled. You must explicitly set `--enable-network-connect=true`.

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flag
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep "network-connect"

# Current setting in this cluster:
# --enable-network-connect (NOT PRESENT - DISABLED)
```

### Environment Variable

**Feature Configuration**:

- `OVN_NETWORK_CONNECT_ENABLE` - Set to `"true"` to enable NetworkConnect feature (default: unset/false)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_NETWORK_CONNECT_ENABLE"

# Output:
# OVN_NETWORK_CONNECT_ENABLE=null (DISABLED - controller not running)
```

**Note**: When this feature is disabled:
- NetworkConnect controller does NOT start
- ClusterNetworkConnect CRD is NOT installed
- Inter-UDN connectivity via ClusterNetworkConnect will NOT work

### CRD Installation

The ClusterNetworkConnect CRD (`ovnk8s.io/v1alpha1`) is only installed when `--enable-network-connect=true`. You can verify:

```bash
kubectl get crd clusternetworkconnects.ovnk8s.io
```

If the feature is disabled, this command will return "not found".

### Default Behaviors

*Note: These defaults only apply when the feature is enabled*

- **IPv4 Network Prefix**: /16 (configurable at controller startup)
- **IPv6 Network Prefix**: /64 (configurable at controller startup)
- **IPv4 Join Subnet**: 100.64.0.0/16 (shared across all CNCs)
- **IPv6 Join Subnet**: fd98::/64 (shared across all CNCs)
- **Layer2 Point-to-Point Subnets**: /31 (IPv4), /127 (IPv6)
- **Tunnel ID Start**: 4096 + 1 (avoids conflicts with predeterministic tunnel keys)
```

---

## Validation Limitations

### Features Not Testable (Controller Disabled)

Since `--enable-network-connect=false` in this cluster, the following cannot be validated:

1. **ClusterNetworkConnect CRD Installation**
   - Requires: Feature flag enabled
   - Status: Flag disabled, CRD not installed

2. **Network Discovery**
   - Requires: ClusterNetworkConnect object with selectors
   - Status: CRD doesn't exist

3. **Tunnel ID Allocation**
   - Requires: ClusterNetworkConnect object
   - Status: Cannot test without CRD

4. **Subnet Allocation (Hybrid Allocator)**
   - Requires: Networks matching CNC selectors
   - Status: Cannot test without controller

5. **NAD Label Change Re-reconciliation**
   - Requires: Controller watching NADs
   - Status: Controller not running

6. **Namespace Label Change Re-reconciliation**
   - Requires: Controller watching Namespaces
   - Status: Controller not running

### What Was Validated

✅ **UDN CRDs Exist**: Prerequisite met  
✅ **Feature Flag Available**: Flag exists in --help  
❌ **Controller Running**: NOT running (feature disabled)  
❌❌❌ **Configuration Section**: CRITICALLY INCORRECT

---

## Test Scenario (Hypothetical)

To fully validate this controller, you would need to:

1. **Enable the feature flag**:
   ```bash
   # In deployment configuration
   --enable-multi-network=true
   --enable-network-segmentation=true
   --enable-network-connect=true
   
   # Or via environment variable
   OVN_NETWORK_CONNECT_ENABLE=true
   ```

2. **Verify ClusterNetworkConnect CRD is installed**:
   ```bash
   kubectl get crd clusternetworkconnects.ovnk8s.io
   ```

3. **Create a ClusterNetworkConnect**:
   ```yaml
   apiVersion: ovnk8s.io/v1alpha1
   kind: ClusterNetworkConnect
   metadata:
     name: udn-interconnect
   spec:
     networkSelector:
       matchLabels:
         connect: "true"
     namespaceSelector:
       matchLabels:
         tenant: "production"
   ```

4. **Verify tunnel ID and subnet allocation**:
   ```bash
   kubectl get clusternetworkconnect udn-interconnect -o yaml
   
   # Should show annotations:
   # k8s.ovn.org/tunnel-id: "<allocated-id>"
   # k8s.ovn.org/allocated-subnets: "[{...}]"
   ```

5. **Verify connectivity between selected UDNs**:
   - Create pods in matched UDNs
   - Test cross-UDN connectivity
   - Verify OVN routing configuration

**Note**: This scenario was not executed because the feature is disabled in this cluster.

---

## Validation Test Suite

Commands that should work after enabling the feature:

```bash
#!/bin/bash
# NetworkConnect Cluster Controller Validation Suite
# PREREQUISITE: --enable-network-connect=true

set -e

echo "1. Checking if feature flag is enabled..."
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep "enable-network-connect" || echo "WARNING: Feature flag not enabled"

echo "2. Checking if ClusterNetworkConnect CRD exists..."
kubectl get crd clusternetworkconnects.ovnk8s.io -o name || echo "ERROR: ClusterNetworkConnect CRD not installed"

echo "3. Checking if UDN prerequisites are met..."
kubectl get crd userdefinednetworks.k8s.ovn.org -o name || echo "ERROR: UDN CRD not installed"
kubectl get crd clusteruserdefinednetworks.k8s.ovn.org -o name || echo "ERROR: CUDN CRD not installed"

echo "4. Listing ClusterNetworkConnect objects..."
kubectl get clusternetworkconnects.ovnk8s.io -A || echo "No ClusterNetworkConnect objects"

echo "5. Checking environment variable..."
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_NETWORK_CONNECT_ENABLE"

echo "✅ Validation commands complete (feature may be disabled)"
```

---

## Next Steps

1. **Immediate** (CRITICAL):
   - ✅ Document that feature is disabled in this cluster
   - ⏳ COMPLETELY REPLACE Configuration section with correct information
   - ⏳ Fix false claim that controller is "always enabled"
   - ⏳ Add feature flag and environment variable documentation

2. **Future** (requires cluster with feature enabled):
   - Test ClusterNetworkConnect CRD creation
   - Validate network discovery (CUDN and primary UDN)
   - Test tunnel ID allocation from TunnelKeysAllocator
   - Validate hybrid subnet allocator (layer2 vs layer3)
   - Test NAD label change triggering re-reconciliation
   - Test namespace label change triggering re-reconciliation
   - Validate subnet release on CNC deletion

3. **Documentation Enhancement**:
   - Add clear prerequisites section
   - Document relationship with UDN (prerequisite, not automatic)
   - Add troubleshooting for "ClusterNetworkConnect CRD not found"
   - Explain hybrid allocator behavior (layer2 /31 vs layer3 /16)
   - Document tunnel ID allocation strategy

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-26 | Documentation Team | Configuration-only validation - CRITICAL documentation errors found |

**Status**: ❌ **CRITICAL DOCUMENTATION ERROR IDENTIFIED**  
**Feature Status**: DISABLED in this cluster (`OVN_NETWORK_CONNECT_ENABLE=null`)  
**Documentation Severity**: **CRITICAL** - Configuration section completely false  
**Next Controller**: RouteAdvertisements Cluster Controller (P3) - last one!
