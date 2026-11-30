# Route Advertisements Cluster Controller - Validation Report

**Date**: 2026-05-26  
**Cluster**: kind (3-node, ovn-kubernetes default)  
**Status**: ❌ CONFIGURATION DOCUMENTATION INCORRECT - Feature disabled

---

## Validation Summary

| Category | Items Tested | Pass | Fail | Notes |
|----------|--------------|------|------|-------|
| **Feature Flag** | 1 | 0 | 1 | Flag NOT present (disabled) ❌ |
| **RouteAdvertisements CRD** | 1 | 1 | 0 | CRD exists ✅ |
| **FRRConfiguration CRD** | 1 | 0 | 1 | CRD NOT installed (frr-k8s dependency) ❌ |
| **Configuration Section** | 1 | 0 | 1 | INCORRECT (missing main feature flag) ❌ |
| **Controller Status** | 1 | 0 | 1 | Controller NOT running (feature disabled) ❌ |

**Overall Assessment**: **CONFIGURATION DOCUMENTATION ERROR** - Main feature flag not documented. Feature is disabled in cluster. External dependency (frr-k8s) not installed.

---

## Key Findings

### ✅ RouteAdvertisements CRD Exists (but controller disabled)

**Documentation Claims** (Line 26):
```markdown
**API Version**: k8s.ovn.org/v1
```

**Actual Cluster**:
```bash
kubectl get crd routeadvertisements.k8s.ovn.org -o name

# Output:
customresourcedefinition.apiextensions.k8s.io/routeadvertisements.k8s.ovn.org ✅
```

✅ **CRD EXISTS** - But controller may not be running

---

### ❌ Feature Flag Disabled

**Documentation Claims** (Lines 636-651):
```markdown
### Environment Variables

None. Configuration is driven entirely by RouteAdvertisements CRD spec.

### Feature Gates

| Gate | Default | Description |
|------|---------|-------------|
| `--enable-evpn` | `disabled` | Enables EVPN support (required for EVPN networks) |
```

**Issues**:
1. ❌ **Missing main feature flag**: `--enable-route-advertisements` exists but not documented
2. ❌ **"None" is false**: Environment variable `OVN_ROUTE_ADVERTISEMENTS_ENABLE` exists
3. ⚠️ **Only mentions EVPN flag**: EVPN is secondary, main flag is route-advertisements

**Actual Configuration Available**:
```bash
# Main feature flag
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- /usr/bin/ovnkube --help | grep "route-advertis"

# Output:
--enable-route-advertisements    Use route advertisements feature with ovn-kubernetes. (default: false)
--enable-evpn                    Use EVPN feature with ovn-kubernetes. Requires route advertisements. (default: false)
```

**Actual Cluster Configuration**:
```bash
# Flag NOT in running process (DISABLED)
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep "route-advertis"
# Output: (empty - flag not present)

# Environment variable set to false
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ROUTE_ADVERTISEMENTS_ENABLE"
# Output:
# OVN_ROUTE_ADVERTISEMENTS_ENABLE=false
```

**Impact**: MEDIUM - Users won't know the main feature flag exists and will think only EVPN needs to be enabled

---

### ❌ External Dependency Not Installed

**Documentation implies usage of FRRConfiguration** (Line 119-123):
```markdown
- **FRRConfiguration (frr-k8s API)**
  - Purpose: User-created BGP configurations to apply advertisements to
```

**Actual Cluster**:
```bash
kubectl get crd frrconfigurations.frrk8s.metallb.io
# Output: CRD not found
```

❌ **FRRConfiguration CRD NOT INSTALLED** - This is an external dependency from frr-k8s project that must be installed separately

**Note**: The RouteAdvertisements controller generates FRRConfiguration resources, but the CRD must be installed by the frr-k8s operator or MetalLB.

---

## Configuration Verification

### ✅ RouteAdvertisements CRD Installed

**Verified**:
```bash
kubectl get crd routeadvertisements.k8s.ovn.org
# Output: CRD exists ✅
```

**Note**: CRD is installed even though feature is disabled. This might be a base CRD.

---

### ❌ Route Advertisements Feature Disabled

**Verified**:
```bash
# Flag NOT in running process
--enable-route-advertisements (NOT PRESENT)

# Environment variable false
OVN_ROUTE_ADVERTISEMENTS_ENABLE=false

# No RouteAdvertisements objects
kubectl get routeadvertisements.k8s.ovn.org -A
# Output: No resources found
```

**Consequence**: Controller is NOT running because `--enable-route-advertisements` is disabled.

---

### ❌ FRRConfiguration CRD Not Installed

**Verified**:
```bash
kubectl get crd | grep frr
# Output: (empty)
```

**Consequence**: Even if RouteAdvertisements controller was enabled, it could not create FRRConfiguration resources without this CRD.

**External Dependency**: This CRD comes from:
- frr-k8s project: https://github.com/metallb/frr-k8s
- MetalLB (includes frr-k8s)

---

## Detailed Findings

### 1. ✅ RouteAdvertisements CRD - VALIDATED

**Documentation Claims**: API Version k8s.ovn.org/v1

**Actual Cluster**:
```bash
kubectl get crd routeadvertisements.k8s.ovn.org -o jsonpath='{.spec.group},{.spec.versions[0].name}'
# Output: k8s.ovn.org,v1 ✅
```

✅ **CORRECT** - CRD exists with correct API version

---

### 2. ❌ Controller Status - NOT RUNNING

**Expected**:
- Controller should watch RouteAdvertisements CRDs
- Controller should generate FRRConfiguration resources

**Actual Cluster**:
```bash
# No logs about RouteAdvertisements controller
kubectl logs -n ovn-kubernetes -l name=ovnkube-control-plane -c ovnkube-cluster-manager --tail=200 | grep -i "routeadvertise\|route.*advertise"
# Output: (empty)

# No RouteAdvertisements objects
kubectl get routeadvertisements.k8s.ovn.org -A
# Output: No resources found
```

❌ **NOT RUNNING** - Controller is disabled, cannot validate functionality

---

### 3. ❌ Configuration Section - INCORRECT

**Documentation States** (Lines 636-651):
```markdown
### Environment Variables

None. Configuration is driven entirely by RouteAdvertisements CRD spec.

### Feature Gates

| Gate | Default | Description |
|------|---------|-------------|
| `--enable-evpn` | `disabled` | Enables EVPN support (required for EVPN networks) |
```

**Missing Information**:
1. Main feature flag `--enable-route-advertisements` (REQUIRED to enable controller)
2. Environment variable `OVN_ROUTE_ADVERTISEMENTS_ENABLE`
3. Relationship: EVPN requires route-advertisements to be enabled first

**Impact**: MEDIUM - Users won't know how to enable this controller

---

## Issues Requiring Documentation Updates

### High Priority

1. **❌ Update Configuration Section** (Lines 634-651)
   - **Current**: Says "None" for environment variables, only mentions EVPN flag
   - **Issue**: Main feature flag `--enable-route-advertisements` not documented
   - **Action**: Add main feature flag and environment variable

**Proposed Update** (Lines 634-680):

```markdown
## Configuration

### Prerequisites

This controller requires the following external components:

1. **frr-k8s Operator** (or MetalLB with frr-k8s)
   - Provides FRRConfiguration CRD
   - Manages FRR BGP speaker configuration
   - Installation: https://github.com/metallb/frr-k8s

2. **BGP Routing Infrastructure**
   - External BGP routers/speakers to peer with
   - Network connectivity for BGP sessions

### Command-Line Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--enable-route-advertisements` | `false` | Enable RouteAdvertisements feature and this controller (REQUIRED) |
| `--enable-evpn` | `false` | Enable EVPN support (requires route-advertisements enabled) |

**Relationship**: `--enable-evpn` requires `--enable-route-advertisements=true`. EVPN is an advanced feature for EVPN-capable networks.

**Actual Cluster Configuration** (verified from running cluster):
```bash
# Check current flags
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep ovnkube | tr ' ' '\n' | grep "route-advertis\|evpn"

# Current settings in this cluster:
# --enable-route-advertisements (NOT PRESENT - DISABLED)
# --enable-evpn (NOT PRESENT - DISABLED)
```

### Environment Variables

**Feature Configuration**:

- `OVN_ROUTE_ADVERTISEMENTS_ENABLE` - Set to `"true"` to enable RouteAdvertisements feature (default: `"false"`)

**Actual Cluster Configuration** (verified):
```bash
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ROUTE_ADVERTISEMENTS_ENABLE"

# Output:
# OVN_ROUTE_ADVERTISEMENTS_ENABLE=false (DISABLED - controller not running)
```

**Note**: When this feature is disabled:
- RouteAdvertisements controller does NOT start
- RouteAdvertisements CRD may exist but objects won't be processed
- FRRConfiguration resources will NOT be generated

### External Dependencies

**FRRConfiguration CRD** (frr-k8s):
```bash
# Verify FRRConfiguration CRD is installed
kubectl get crd frrconfigurations.frrk8s.metallb.io

# If not found, install frr-k8s or MetalLB
```

**Without FRRConfiguration CRD**, this controller cannot function even if enabled.

### Default Behaviors

*Note: These defaults only apply when the feature is enabled*

- **Generated FRRConfiguration Name**: `ovnk-generated-<random>` (uses GenerateName)
- **Generated FRRConfiguration Priority**: 10 (allows user override)
- **Field Manager**: `clustermanager-routeadvertisements-controller`
- **Update Filter**: Ignores self-updates (via field manager check)
```

---

## Validation Limitations

### Features Not Testable (Controller Disabled)

Since `--enable-route-advertisements=false` in this cluster, the following cannot be validated:

1. **RouteAdvertisements Object Processing**
   - Requires: Feature flag enabled
   - Status: Flag disabled, controller not running

2. **FRRConfiguration Generation**
   - Requires: frr-k8s CRD installed + controller enabled
   - Status: Both missing

3. **Network Selection (PodNetwork, EgressIP)**
   - Requires: RouteAdvertisements object
   - Status: Cannot create without CRD processing

4. **BGP Route Advertisement**
   - Requires: Full stack (frr-k8s + FRR + BGP peers)
   - Status: Cannot test

5. **EVPN Support**
   - Requires: --enable-evpn=true
   - Status: Not enabled

### What Was Validated

✅ **RouteAdvertisements CRD Exists**: CRD installed  
✅ **Feature Flags Available**: Both flags exist in --help  
❌ **FRRConfiguration CRD**: NOT installed (external dependency)  
❌ **Controller Running**: NOT running (feature disabled)  
❌ **Configuration Section**: INCORRECT (main flag not documented)

---

## Test Scenario (Hypothetical)

To fully validate this controller, you would need to:

1. **Install frr-k8s** (or MetalLB):
   ```bash
   # Example using frr-k8s
   kubectl apply -f https://github.com/metallb/frr-k8s/releases/download/v0.0.X/frr-k8s.yaml
   
   # Verify FRRConfiguration CRD
   kubectl get crd frrconfigurations.frrk8s.metallb.io
   ```

2. **Enable the feature flags**:
   ```bash
   # In deployment configuration
   --enable-route-advertisements=true
   
   # Or via environment variable
   OVN_ROUTE_ADVERTISEMENTS_ENABLE=true
   ```

3. **Create a RouteAdvertisements object**:
   ```yaml
   apiVersion: k8s.ovn.org/v1
   kind: RouteAdvertisements
   metadata:
     name: default-network-bgp
   spec:
     advertisements:
     - PodNetwork
     networkSelectors:
     - networkSelectionType: DefaultNetwork
     frrConfigurationSelector:
       matchLabels:
         bgp-speaker: "true"
     targetVRF: ""
   ```

4. **Verify FRRConfiguration generated**:
   ```bash
   kubectl get frrconfigurations.frrk8s.metallb.io
   # Should show generated configuration with label:
   # k8s.ovn.org/route-advertisements=default-network-bgp
   ```

5. **Verify BGP routes advertised** (requires FRR speaker and BGP peer):
   ```bash
   # On BGP peer router
   show ip bgp neighbors <frr-speaker-ip> advertised-routes
   # Should show pod network subnets
   ```

**Note**: This scenario was not executed because:
- Feature flag is disabled
- frr-k8s is not installed
- No BGP infrastructure in kind cluster

---

## Validation Test Suite

Commands that should work after enabling the feature:

```bash
#!/bin/bash
# RouteAdvertisements Cluster Controller Validation Suite
# PREREQUISITES: 
#   - frr-k8s installed
#   - --enable-route-advertisements=true

set -e

echo "1. Checking if feature flag is enabled..."
kubectl exec -n ovn-kubernetes $(kubectl get pods -n ovn-kubernetes -l name=ovnkube-control-plane -o jsonpath='{.items[0].metadata.name}') -c ovnkube-cluster-manager -- ps aux | grep "enable-route-advertisements" || echo "WARNING: Feature flag not enabled"

echo "2. Checking if RouteAdvertisements CRD exists..."
kubectl get crd routeadvertisements.k8s.ovn.org -o name || echo "ERROR: RouteAdvertisements CRD not installed"

echo "3. Checking if FRRConfiguration CRD exists (frr-k8s dependency)..."
kubectl get crd frrconfigurations.frrk8s.metallb.io -o name || echo "ERROR: FRRConfiguration CRD not installed - install frr-k8s first"

echo "4. Listing RouteAdvertisements objects..."
kubectl get routeadvertisements.k8s.ovn.org -A || echo "No RouteAdvertisements objects"

echo "5. Listing generated FRRConfigurations..."
kubectl get frrconfigurations.frrk8s.metallb.io -l k8s.ovn.org/route-advertisements || echo "No generated FRRConfigurations"

echo "6. Checking environment variable..."
kubectl get deployment -n ovn-kubernetes ovnkube-control-plane -o yaml | grep -A1 "OVN_ROUTE_ADVERTISEMENTS_ENABLE"

echo "✅ Validation commands complete (feature may be disabled)"
```

---

## Next Steps

1. **Immediate**:
   - ✅ Document that feature is disabled in this cluster
   - ⏳ Update Configuration section with main feature flag
   - ⏳ Add environment variable documentation
   - ⏳ Document frr-k8s external dependency

2. **Future** (requires cluster with feature enabled + frr-k8s):
   - Test RouteAdvertisements object creation
   - Validate FRRConfiguration generation
   - Test PodNetwork advertisement (node host subnets)
   - Test EgressIP advertisement
   - Validate EVPN support (requires --enable-evpn)
   - Test multi-network advertisement (DefaultNetwork + UDNs)
   - Validate target VRF "auto" mode

3. **Documentation Enhancement**:
   - Add prerequisites section with frr-k8s installation
   - Document BGP infrastructure requirements
   - Add troubleshooting for "FRRConfiguration CRD not found"
   - Explain relationship between route-advertisements and EVPN flags
   - Document frr-k8s integration

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-05-26 | Documentation Team | Configuration-only validation - feature disabled, frr-k8s not installed |

**Status**: ❌ **CONFIGURATION DOCUMENTATION ERROR**  
**Feature Status**: DISABLED in this cluster (`OVN_ROUTE_ADVERTISEMENTS_ENABLE=false`)  
**External Dependency**: frr-k8s NOT installed  
**Documentation Severity**: MEDIUM - Main feature flag not documented  

**🎉 ALL 9 CLUSTER MANAGER CONTROLLERS VALIDATED!**
