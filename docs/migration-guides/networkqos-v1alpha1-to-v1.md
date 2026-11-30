# NetworkQoS Migration Guide: v1alpha1 → v1

**Status**: Forward-Looking (v1 not yet available)
**Last Updated**: 2026-04-20
**Target Release**: OVN-Kubernetes v1.0.0 (Q3 2026)
**Audience**: Platform Administrators, Network Engineers

---

## Overview

This migration guide documents the planned migration path from `NetworkQoS` v1alpha1 (current) to v1 (future stable). While NetworkQoS v1 is not yet available, this guide helps you prepare for the eventual migration.

**Current Status**:
- ✅ **v1alpha1**: Available (alpha, subject to change)
- ⏳ **v1**: Planned for Q3 2026 (target: OVN-Kubernetes v1.0.0)

**Migration Complexity**: **Medium**
**Breaking Changes**: Expected (field renames, validation changes)
**Automated Tools**: Will be provided upon v1 release

---

## Why Migrate?

### Current v1alpha1 Limitations

⚠️ **Alpha API limitations**:
- Subject to breaking changes without notice
- No backward compatibility guarantees
- May have incomplete validation or edge case bugs
- Limited production support
- Could be disabled by default in future releases

### v1 Benefits

✅ **Stable API benefits**:
- Full backward compatibility guarantees
- Production-ready with comprehensive testing
- Kubernetes API versioning guarantees
- Automated conversion webhooks (planned)
- 9-month minimum deprecation window for changes
- Enhanced validation and error messages

---

## Pre-Migration Checklist

Before NetworkQoS v1 is released, prepare your manifests:

### 1. Inventory Your NetworkQoS Resources

```bash
# List all NetworkQoS resources across namespaces
kubectl get networkqos --all-namespaces

# Export all NetworkQoS manifests for backup
for ns in $(kubectl get networkqos --all-namespaces -o jsonpath='{range .items[*]}{.metadata.namespace}{"\n"}{end}' | sort -u); do
  kubectl get networkqos -n $ns -o yaml > networkqos-backup-${ns}.yaml
done
```

---

### 2. Document Current Configurations

Create an inventory CSV:

```bash
echo "Namespace,Name,Priority,RuleCount,HasBandwidthLimits" > networkqos-inventory.csv
kubectl get networkqos --all-namespaces -o json | jq -r '
  .items[] |
  [
    .metadata.namespace,
    .metadata.name,
    .spec.priority,
    (.spec.egress | length),
    (any(.spec.egress[].bandwidth; . != null))
  ] | @csv' >> networkqos-inventory.csv
```

---

### 3. Review Alpha Feature Usage

Check if you're using features that may change:

```bash
# Check for NetworkSelector usage (may change in v1)
kubectl get networkqos --all-namespaces -o json | \
  jq '.items[] | select(.spec.networkSelectors != null) | {ns:.metadata.namespace, name:.metadata.name, networkSelectors:.spec.networkSelectors}'

# Check for complex classifiers (may have validation changes)
kubectl get networkqos --all-namespaces -o json | \
  jq '.items[] | select(any(.spec.egress[].classifier; . != null)) | {ns:.metadata.namespace, name:.metadata.name}'
```

---

## Expected Breaking Changes

> **Note**: These are **anticipated** changes based on alpha API stabilization patterns. Actual v1 API may differ.

### Field Renames (Expected)

| v1alpha1 Field | Expected v1 Field | Reason |
|----------------|-------------------|--------|
| `spec.egress` | `spec.egressRules` | More explicit naming |
| `classifier.to` | `classifier.destinations` | Clearer semantics |
| `bandwidth.rate` | `bandwidth.rateLimitKbps` | Explicit unit in field name |
| `bandwidth.burst` | `bandwidth.burstKilobits` | Explicit unit in field name |

**Example Migration**:

```yaml
# v1alpha1 (current)
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: rate-limiting
  namespace: production
spec:
  priority: 100
  egress:
  - dscp: 26
    bandwidth:
      rate: 10000
      burst: 1000

# v1 (expected)
apiVersion: k8s.ovn.org/v1
kind: NetworkQoS
metadata:
  name: rate-limiting
  namespace: production
spec:
  priority: 100
  egressRules:  # Renamed from 'egress'
  - dscp: 26
    bandwidth:
      rateLimitKbps: 10000  # Explicit unit
      burstKilobits: 1000   # Explicit unit
```

---

### Validation Changes (Expected)

#### Stricter DSCP Validation

**v1alpha1** (current):
```yaml
spec:
  egress:
  - dscp: 99  # ❌ Accepted but invalid DSCP value
```

**v1** (expected):
```yaml
spec:
  egressRules:
  - dscp: 46  # ✅ Must be valid DSCP value (0-63, recommended: EF, AF, CS)
```

**Migration**: Replace invalid DSCP values with standard values:
- High priority: 46 (EF - Expedited Forwarding)
- Medium priority: 34 (AF41), 26 (AF31), 18 (AF21)
- Low priority: 8 (CS1), 0 (BE - Best Effort)

---

#### Burst Requires Rate

**v1alpha1** (current):
```yaml
spec:
  egress:
  - dscp: 26
    bandwidth:
      burst: 1000  # ❌ May be accepted without 'rate'
```

**v1** (expected):
```yaml
spec:
  egressRules:
  - dscp: 26
    bandwidth:
      rateLimitKbps: 10000  # ✅ Required if burst is set
      burstKilobits: 1000
```

**Migration**: Always specify both `rate` and `burst` together.

---

#### NetworkSelector Immutability

**v1alpha1** (current):
```yaml
# NetworkSelectors can be changed after creation (may cause errors)
spec:
  networkSelectors:
    clusterUserDefinedNetworks:
    - network-a
```

**v1** (expected):
```yaml
# NetworkSelectors will be strictly immutable
spec:
  networkSelectors:
    clusterUserDefinedNetworks:
    - network-a
  # Cannot be modified - must recreate resource to change
```

**Migration**: To change network selectors, you must delete and recreate the NetworkQoS resource.

---

### Default Behavior Changes (Expected)

#### Priority Field

**v1alpha1**:
- Optional (defaults to 0 if omitted)

**v1** (expected):
- **Required field** (no default)

**Migration**:
```yaml
# v1alpha1 - priority defaults to 0
spec:
  egress: [...]

# v1 - priority must be explicit
spec:
  priority: 100  # Must be specified
  egressRules: [...]
```

---

## Migration Steps

### When v1 is Released

Follow these steps to migrate your NetworkQoS resources:

#### Step 1: Upgrade OVN-Kubernetes

```bash
# Upgrade to version with NetworkQoS v1 support
# (Exact procedure depends on deployment method)
kubectl apply -f ovn-kubernetes-v1.0.0.yaml
```

Verify both v1alpha1 and v1 are served:
```bash
kubectl get crd networkqoses.k8s.ovn.org -o jsonpath='{.spec.versions[*].name}'
# Expected output: v1alpha1 v1
```

---

#### Step 2: Validate Existing v1alpha1 Resources

Check for validation issues that will fail in v1:

```bash
# Run migration validator (script will be provided with v1 release)
./networkqos-migration-validator.sh
```

**Expected output**:
```
Checking NetworkQoS resources for v1 compatibility...

✅ production/rate-limiting: OK
⚠️  development/qos-test: Invalid DSCP value 99 (must be 0-63)
⚠️  staging/bandwidth-limit: Burst specified without rate
❌ test/qos-alpha: Uses removed field 'spec.deprecated'

Summary: 1 OK, 2 warnings, 1 error
```

---

#### Step 3: Fix Validation Issues

Update manifests to fix v1 validation errors:

```bash
# Edit problematic resources
kubectl edit networkqos -n development qos-test

# Or update from fixed YAML
kubectl apply -f networkqos-development-fixed.yaml
```

---

#### Step 4: Migrate to v1 (Two Options)

**Option A: In-Place Migration (if conversion webhook available)**

```bash
# Conversion webhook automatically converts v1alpha1 → v1
# No action needed - resources are served as both versions
kubectl get networkqos -n production rate-limiting -o yaml | grep apiVersion
# Output: apiVersion: k8s.ovn.org/v1alpha1 (stored version)

# Can be retrieved as v1
kubectl get networkqos.v1.k8s.ovn.org -n production rate-limiting
```

---

**Option B: Explicit Migration**

```bash
# Use migration script to convert manifests
./migrate-networkqos-to-v1.sh networkqos-backup-production.yaml > networkqos-v1-production.yaml

# Delete v1alpha1 resources
kubectl delete networkqos -n production rate-limiting

# Apply v1 resources
kubectl apply -f networkqos-v1-production.yaml
```

---

#### Step 5: Update CI/CD Pipelines

Update your GitOps/CI/CD manifests:

```yaml
# Before:
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS

# After:
apiVersion: k8s.ovn.org/v1
kind: NetworkQoS
```

Commit and push changes:
```bash
git add manifests/networkqos/
git commit -m "Migrate NetworkQoS from v1alpha1 to v1"
git push
```

---

#### Step 6: Monitor and Validate

After migration, verify QoS is still working:

```bash
# Check NetworkQoS status
kubectl get networkqos -n production -o yaml

# Verify DSCP marking (from pod)
kubectl exec -n production <pod> -- tcpdump -i eth0 -nn -v -c 5
# Look for: tos 0x68 (DSCP 26)

# Verify bandwidth limiting
kubectl exec -n production <pod> -- iperf3 -c <dest> -b 20M
# Should be limited to rate specified in NetworkQoS
```

---

## Migration Scripts

### Automated Migration Script (Available upon v1 Release)

```bash
#!/bin/bash
# migrate-networkqos-to-v1.sh
# Usage: ./migrate-networkqos-to-v1.sh <v1alpha1-manifest.yaml> > <v1-manifest.yaml>

set -e

V1ALPHA1_FILE="$1"

if [[ ! -f "$V1ALPHA1_FILE" ]]; then
  echo "Usage: $0 <v1alpha1-manifest.yaml>" >&2
  exit 1
fi

# Use yq to transform v1alpha1 → v1
yq eval '
  # Change API version
  .apiVersion = "k8s.ovn.org/v1" |

  # Rename spec.egress → spec.egressRules
  .spec.egressRules = .spec.egress | del(.spec.egress) |

  # Rename bandwidth.rate → bandwidth.rateLimitKbps
  (.. | select(has("bandwidth")) | .bandwidth) |= (
    .rateLimitKbps = .rate | del(.rate)
  ) |

  # Rename bandwidth.burst → bandwidth.burstKilobits
  (.. | select(has("bandwidth")) | .bandwidth) |= (
    .burstKilobits = .burst | del(.burst)
  ) |

  # Rename classifier.to → classifier.destinations
  (.. | select(has("classifier")) | .classifier) |= (
    .destinations = .to | del(.to)
  ) |

  # Ensure priority is set (default to 100 if missing)
  .spec.priority //= 100
' "$V1ALPHA1_FILE"

echo "# Migrated from v1alpha1 to v1 on $(date)" >&2
```

**Example Usage**:
```bash
./migrate-networkqos-to-v1.sh old-qos.yaml > new-qos.yaml
kubectl apply -f new-qos.yaml
```

---

### Validation Script

```bash
#!/bin/bash
# networkqos-migration-validator.sh
# Checks v1alpha1 resources for v1 compatibility

set -e

echo "Checking NetworkQoS resources for v1 compatibility..."
echo

OK=0
WARN=0
ERR=0

for resource in $(kubectl get networkqos --all-namespaces -o json | jq -r '.items[] | "\(.metadata.namespace)/\(.metadata.name)"'); do
  NS=$(echo "$resource" | cut -d/ -f1)
  NAME=$(echo "$resource" | cut -d/ -f2)

  MANIFEST=$(kubectl get networkqos -n "$NS" "$NAME" -o json)

  # Check DSCP range
  INVALID_DSCP=$(echo "$MANIFEST" | jq '[.spec.egress[].dscp] | map(select(. < 0 or . > 63)) | length')

  # Check burst without rate
  BURST_NO_RATE=$(echo "$MANIFEST" | jq '[.spec.egress[] | select(.bandwidth.burst != null and .bandwidth.rate == null)] | length')

  # Check priority
  HAS_PRIORITY=$(echo "$MANIFEST" | jq '.spec.priority != null')

  STATUS="✅"
  MESSAGES=""

  if [[ "$INVALID_DSCP" -gt 0 ]]; then
    STATUS="⚠️ "
    MESSAGES="Invalid DSCP value (must be 0-63)"
    ((WARN++))
  fi

  if [[ "$BURST_NO_RATE" -gt 0 ]]; then
    STATUS="⚠️ "
    MESSAGES="${MESSAGES}${MESSAGES:+; }Burst specified without rate"
    ((WARN++))
  fi

  if [[ "$HAS_PRIORITY" == "false" ]]; then
    STATUS="⚠️ "
    MESSAGES="${MESSAGES}${MESSAGES:+; }Priority not set (will be required in v1)"
    ((WARN++))
  fi

  if [[ "$STATUS" == "✅" ]]; then
    ((OK++))
  fi

  echo "$STATUS $resource: ${MESSAGES:-OK}"
done

echo
echo "Summary: $OK OK, $WARN warnings, $ERR errors"

if [[ "$WARN" -gt 0 || "$ERR" -gt 0 ]]; then
  exit 1
fi
```

---

## Rollback Plan

If migration causes issues:

### Rollback to v1alpha1

```bash
# 1. Restore v1alpha1 manifests from backup
kubectl apply -f networkqos-backup-production.yaml

# 2. Verify resources are working
kubectl get networkqos -n production -o wide

# 3. Verify QoS is applied
kubectl get networkqos -n production rate-limiting -o jsonpath='{.status.conditions}'
```

**Note**: If conversion webhook is enabled, resources will be served as both v1 and v1alpha1 simultaneously, so rollback is seamless.

---

## Timeline

**Expected v1 Release Timeline**:

| Phase | Date | Action |
|-------|------|--------|
| **v1 Beta** | Q2 2026 | - v1beta1 API available<br>- Migration tools released<br>- Begin testing migration in dev/staging |
| **v1 GA** | Q3 2026 | - v1 API stable (OVN-Kubernetes v1.0.0)<br>- Conversion webhook enabled<br>- v1alpha1 deprecated |
| **v1alpha1 EOL** | Q1 2027 | - v1alpha1 removed<br>- v1 only supported |

**Migration Window**: 6 months (Q3 2026 - Q1 2027)

---

## Testing Your Migration

### 1. Create Test Environment

```bash
# Create test namespace
kubectl create namespace networkqos-migration-test

# Apply v1alpha1 NetworkQoS
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: test-qos
  namespace: networkqos-migration-test
spec:
  priority: 100
  egress:
  - dscp: 26
    bandwidth:
      rate: 10000
      burst: 1000
EOF
```

---

### 2. Run Migration Validator

```bash
./networkqos-migration-validator.sh
```

**Expected**:
```
✅ networkqos-migration-test/test-qos: OK
Summary: 1 OK, 0 warnings, 0 errors
```

---

### 3. Migrate to v1

```bash
# Export v1alpha1
kubectl get networkqos -n networkqos-migration-test test-qos -o yaml > test-qos-v1alpha1.yaml

# Migrate
./migrate-networkqos-to-v1.sh test-qos-v1alpha1.yaml > test-qos-v1.yaml

# Delete v1alpha1
kubectl delete networkqos -n networkqos-migration-test test-qos

# Apply v1
kubectl apply -f test-qos-v1.yaml
```

---

### 4. Verify Functionality

```bash
# Deploy test pod
kubectl run test-pod -n networkqos-migration-test --image=nicolaka/netshoot -- sleep 3600

# Verify DSCP marking
kubectl exec -n networkqos-migration-test test-pod -- tcpdump -i eth0 -nn -v -c 5

# Verify bandwidth limiting
kubectl exec -n networkqos-migration-test test-pod -- iperf3 -c <dest> -b 20M
# Should be limited to 10 Mbps
```

---

## FAQ

### Q: When will NetworkQoS v1 be available?

**A**: Targeted for OVN-Kubernetes v1.0.0 (Q3 2026). Follow [GitHub Releases](https://github.com/ovn-org/ovn-kubernetes/releases) for updates.

---

### Q: Can I use v1alpha1 in production today?

**A**: Not recommended. v1alpha1 APIs are subject to breaking changes. Wait for v1 stable for production workloads, or be prepared to migrate on short notice.

---

### Q: Will conversion webhooks be provided?

**A**: Planned for v1 GA. Conversion webhooks allow seamless migration by automatically converting v1alpha1 ↔ v1 resources.

---

### Q: Will my v1alpha1 resources break when v1 is released?

**A**: No. v1alpha1 will continue to work during a 6-month deprecation period (Q3 2026 - Q1 2027). However, you should migrate to v1 during this window.

---

### Q: What if I can't migrate by the v1alpha1 EOL date?

**A**: Contact the OVN-Kubernetes team via GitHub issues or mailing list to discuss your specific situation. Extensions may be possible for enterprise customers.

---

### Q: Will migration scripts handle all edge cases?

**A**: Migration scripts handle common cases. Complex configurations (custom annotations, multiple network selectors) may require manual review.

---

## Getting Help

- **GitHub Issues**: https://github.com/ovn-org/ovn-kubernetes/issues
- **Migration Questions**: Tag issues with `migration` and `networkqos`
- **Mailing List**: ovn-kubernetes@lists.ovn.org
- **Slack**: #ovn-kubernetes on Kubernetes Slack

---

## Related Documentation

- [API Versions Overview](api-versions.md)
- [NetworkQoS API Reference](../api-reference/crds/networkqos.md)
- [NetworkQoS Examples](../examples/by-feature/networkqos/)
- [Migration Guide Template](migration-guide-template.md)

---

## Summary

- ⏳ **v1 not yet available** (targeted Q3 2026)
- ⚠️ **v1alpha1 is alpha**: avoid production use
- 📋 **Prepare now**: Inventory resources, test validation
- 🔧 **Migration tools**: Will be provided with v1 release
- ⏱️ **6-month migration window**: Q3 2026 - Q1 2027
- ✅ **Conversion webhooks**: Planned for seamless migration

**Next Steps**:
1. Review [API Versions](api-versions.md) for stability guarantees
2. Test migration in dev/staging when v1 is released
3. Subscribe to release notes for v1 announcement
