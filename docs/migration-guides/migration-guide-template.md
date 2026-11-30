# [CRD Name] Migration Guide: [SourceVersion] → [TargetVersion]

**Status**: [Draft | Review | Published]
**Last Updated**: YYYY-MM-DD
**Target Release**: OVN-Kubernetes vX.Y.Z (QX YYYY)
**Audience**: [Platform Administrators | Network Engineers | Developers]

---

## Overview

This migration guide documents the migration path from `[CRD Name]` [SourceVersion] to [TargetVersion].

**Current Status**:
- ✅/⏳/❌ **[SourceVersion]**: [Available | Deprecated | Removed]
- ✅/⏳/❌ **[TargetVersion]**: [Available | Planned | Not Yet Available]

**Migration Complexity**: **[Low | Medium | High]**
**Breaking Changes**: [None | Expected | Confirmed]
**Automated Tools**: [Available | Planned | Not Available]

---

## Why Migrate?

### [SourceVersion] Limitations

⚠️ **Current limitations**:
- [Limitation 1]
- [Limitation 2]
- [Limitation 3]

### [TargetVersion] Benefits

✅ **New benefits**:
- [Benefit 1]
- [Benefit 2]
- [Benefit 3]

---

## Pre-Migration Checklist

Before migrating to [TargetVersion], complete these preparation steps:

### 1. Inventory Your Resources

```bash
# List all [CRD Name] resources across namespaces
kubectl get [crd-resource-name] --all-namespaces

# Export all manifests for backup
for ns in $(kubectl get [crd-resource-name] --all-namespaces -o jsonpath='{range .items[*]}{.metadata.namespace}{"\n"}{end}' | sort -u); do
  kubectl get [crd-resource-name] -n $ns -o yaml > [crd-name]-backup-${ns}.yaml
done
```

---

### 2. Document Current Configurations

Create an inventory spreadsheet or CSV:

```bash
echo "Namespace,Name,[Field1],[Field2],[Field3]" > [crd-name]-inventory.csv
kubectl get [crd-resource-name] --all-namespaces -o json | jq -r '
  .items[] |
  [
    .metadata.namespace,
    .metadata.name,
    .spec.[field1],
    .spec.[field2],
    .spec.[field3]
  ] | @csv' >> [crd-name]-inventory.csv
```

---

### 3. Review Feature Usage

Check if you're using features that may change:

```bash
# Check for [feature1] usage
kubectl get [crd-resource-name] --all-namespaces -o json | \
  jq '.items[] | select(.spec.[feature1] != null) | {ns:.metadata.namespace, name:.metadata.name, feature1:.spec.[feature1]}'

# Check for [feature2] usage
kubectl get [crd-resource-name] --all-namespaces -o json | \
  jq '.items[] | select(.spec.[feature2] != null) | {ns:.metadata.namespace, name:.metadata.name}'
```

---

## Breaking Changes

> **Note**: Document all breaking changes between [SourceVersion] and [TargetVersion].

### Field Renames

| [SourceVersion] Field | [TargetVersion] Field | Reason |
|----------------------|----------------------|--------|
| `spec.oldField1` | `spec.newField1` | [Reason for change] |
| `spec.oldField2` | `spec.newField2` | [Reason for change] |

**Example Migration**:

```yaml
# [SourceVersion] (before)
apiVersion: k8s.ovn.org/[source-version]
kind: [CRDName]
metadata:
  name: example
  namespace: production
spec:
  oldField1: value1
  oldField2: value2

# [TargetVersion] (after)
apiVersion: k8s.ovn.org/[target-version]
kind: [CRDName]
metadata:
  name: example
  namespace: production
spec:
  newField1: value1  # Renamed from oldField1
  newField2: value2  # Renamed from oldField2
```

---

### Field Removals

| Removed Field | Replacement | Migration Path |
|---------------|-------------|----------------|
| `spec.deprecatedField` | `spec.replacementField` | [How to migrate] |

**Example**:

```yaml
# [SourceVersion] - deprecated field
spec:
  deprecatedField: "old-value"

# [TargetVersion] - use replacement
spec:
  replacementField: "new-value"
```

---

### Validation Changes

#### [Validation Change 1]

**[SourceVersion]**:
```yaml
spec:
  field: invalid-value  # ❌ Accepted but incorrect
```

**[TargetVersion]**:
```yaml
spec:
  field: valid-value  # ✅ Validation enforced
```

**Migration**: [How to fix validation issues]

---

### Default Behavior Changes

#### [Change 1]

**[SourceVersion]**:
- Field defaults to X if omitted

**[TargetVersion]**:
- Field is required (no default)

**Migration**:
```yaml
# [SourceVersion] - field optional
spec:
  otherFields: [...]

# [TargetVersion] - field required
spec:
  requiredField: explicit-value  # Must be specified
  otherFields: [...]
```

---

## Migration Steps

Follow these steps to migrate your [CRD Name] resources:

### Step 1: Upgrade OVN-Kubernetes

```bash
# Upgrade to version with [TargetVersion] support
# (Exact procedure depends on deployment method)
kubectl apply -f ovn-kubernetes-vX.Y.Z.yaml
```

Verify both [SourceVersion] and [TargetVersion] are served:
```bash
kubectl get crd [crd-plural-name].k8s.ovn.org -o jsonpath='{.spec.versions[*].name}'
# Expected output: [source-version] [target-version]
```

---

### Step 2: Validate Existing Resources

Check for validation issues that will fail in [TargetVersion]:

```bash
# Run migration validator
./[crd-name]-migration-validator.sh
```

**Expected output**:
```
Checking [CRD Name] resources for [TargetVersion] compatibility...

✅ production/resource1: OK
⚠️  development/resource2: [Warning details]
❌ test/resource3: [Error details]

Summary: X OK, Y warnings, Z errors
```

---

### Step 3: Fix Validation Issues

Update manifests to fix [TargetVersion] validation errors:

```bash
# Edit problematic resources
kubectl edit [crd-resource-name] -n [namespace] [name]

# Or update from fixed YAML
kubectl apply -f [crd-name]-[namespace]-fixed.yaml
```

---

### Step 4: Migrate to [TargetVersion] (Two Options)

**Option A: In-Place Migration (if conversion webhook available)**

```bash
# Conversion webhook automatically converts [SourceVersion] → [TargetVersion]
# No action needed - resources are served as both versions
kubectl get [crd-resource-name] -n production resource1 -o yaml | grep apiVersion
# Output: apiVersion: k8s.ovn.org/[source-version] (stored version)

# Can be retrieved as [TargetVersion]
kubectl get [crd-resource-name].[target-version].k8s.ovn.org -n production resource1
```

---

**Option B: Explicit Migration**

```bash
# Use migration script to convert manifests
./migrate-[crd-name]-to-[target-version].sh [crd-name]-backup.yaml > [crd-name]-[target-version].yaml

# Delete [SourceVersion] resources
kubectl delete [crd-resource-name] -n production resource1

# Apply [TargetVersion] resources
kubectl apply -f [crd-name]-[target-version].yaml
```

---

### Step 5: Update CI/CD Pipelines

Update your GitOps/CI/CD manifests:

```yaml
# Before:
apiVersion: k8s.ovn.org/[source-version]
kind: [CRDName]

# After:
apiVersion: k8s.ovn.org/[target-version]
kind: [CRDName]
```

Commit and push changes:
```bash
git add manifests/[crd-name]/
git commit -m "Migrate [CRD Name] from [SourceVersion] to [TargetVersion]"
git push
```

---

### Step 6: Monitor and Validate

After migration, verify functionality:

```bash
# Check resource status
kubectl get [crd-resource-name] -n production -o yaml

# Verify expected behavior
[Verification commands specific to this CRD]
```

---

## Migration Scripts

### Automated Migration Script

```bash
#!/bin/bash
# migrate-[crd-name]-to-[target-version].sh
# Usage: ./migrate-[crd-name]-to-[target-version].sh <source-manifest.yaml> > <target-manifest.yaml>

set -e

SOURCE_FILE="$1"

if [[ ! -f "$SOURCE_FILE" ]]; then
  echo "Usage: $0 <source-manifest.yaml>" >&2
  exit 1
fi

# Use yq to transform [SourceVersion] → [TargetVersion]
yq eval '
  # Change API version
  .apiVersion = "k8s.ovn.org/[target-version]" |

  # Field renames
  .spec.newField1 = .spec.oldField1 | del(.spec.oldField1) |
  .spec.newField2 = .spec.oldField2 | del(.spec.oldField2) |

  # Add new required fields with defaults
  .spec.newRequiredField //= "default-value"
' "$SOURCE_FILE"

echo "# Migrated from [SourceVersion] to [TargetVersion] on $(date)" >&2
```

**Example Usage**:
```bash
./migrate-[crd-name]-to-[target-version].sh old-resource.yaml > new-resource.yaml
kubectl apply -f new-resource.yaml
```

---

### Validation Script

```bash
#!/bin/bash
# [crd-name]-migration-validator.sh
# Checks [SourceVersion] resources for [TargetVersion] compatibility

set -e

echo "Checking [CRD Name] resources for [TargetVersion] compatibility..."
echo

OK=0
WARN=0
ERR=0

for resource in $(kubectl get [crd-resource-name] --all-namespaces -o json | jq -r '.items[] | "\(.metadata.namespace)/\(.metadata.name)"'); do
  NS=$(echo "$resource" | cut -d/ -f1)
  NAME=$(echo "$resource" | cut -d/ -f2)

  MANIFEST=$(kubectl get [crd-resource-name] -n "$NS" "$NAME" -o json)

  # Validation checks
  [Add validation logic here]

  STATUS="✅"
  MESSAGES=""

  # [Check 1]
  # [Check 2]
  # [Check 3]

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

### Rollback to [SourceVersion]

```bash
# 1. Restore [SourceVersion] manifests from backup
kubectl apply -f [crd-name]-backup-production.yaml

# 2. Verify resources are working
kubectl get [crd-resource-name] -n production -o wide

# 3. Verify functionality
[Verification commands]
```

**Note**: If conversion webhook is enabled, resources will be served as both versions simultaneously, so rollback is seamless.

---

## Timeline

**Migration Timeline**:

| Phase | Date | Action |
|-------|------|--------|
| **Beta** | QX YYYY | - [TargetVersion] API available<br>- Migration tools released<br>- Begin testing in dev/staging |
| **GA** | QX YYYY | - [TargetVersion] stable<br>- Conversion webhook enabled<br>- [SourceVersion] deprecated |
| **EOL** | QX YYYY | - [SourceVersion] removed<br>- [TargetVersion] only |

**Migration Window**: X months (QX YYYY - QX YYYY)

---

## Testing Your Migration

### 1. Create Test Environment

```bash
# Create test namespace
kubectl create namespace [crd-name]-migration-test

# Apply [SourceVersion] resource
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/[source-version]
kind: [CRDName]
metadata:
  name: test-resource
  namespace: [crd-name]-migration-test
spec:
  [example fields]
EOF
```

---

### 2. Run Migration Validator

```bash
./[crd-name]-migration-validator.sh
```

---

### 3. Migrate to [TargetVersion]

```bash
# Export [SourceVersion]
kubectl get [crd-resource-name] -n [crd-name]-migration-test test-resource -o yaml > test-resource-source.yaml

# Migrate
./migrate-[crd-name]-to-[target-version].sh test-resource-source.yaml > test-resource-target.yaml

# Delete [SourceVersion]
kubectl delete [crd-resource-name] -n [crd-name]-migration-test test-resource

# Apply [TargetVersion]
kubectl apply -f test-resource-target.yaml
```

---

### 4. Verify Functionality

```bash
# Check resource status
kubectl get [crd-resource-name] -n [crd-name]-migration-test test-resource -o yaml

# Verify expected behavior
[Specific verification commands]
```

---

## FAQ

### Q: When will [TargetVersion] be available?

**A**: [Timeline and release information]

---

### Q: Can I use [SourceVersion] in production today?

**A**: [Production readiness guidance]

---

### Q: Will conversion webhooks be provided?

**A**: [Conversion webhook availability]

---

### Q: Will my [SourceVersion] resources break when [TargetVersion] is released?

**A**: [Backward compatibility guarantees]

---

### Q: What if I can't migrate by the EOL date?

**A**: [Extension or support options]

---

### Q: Will migration scripts handle all edge cases?

**A**: [Script limitations and manual review guidance]

---

## Getting Help

- **GitHub Issues**: https://github.com/ovn-org/ovn-kubernetes/issues
- **Migration Questions**: Tag issues with `migration` and `[crd-name]`
- **Mailing List**: ovn-kubernetes@lists.ovn.org
- **Slack**: #ovn-kubernetes on Kubernetes Slack

---

## Related Documentation

- [API Versions Overview](api-versions.md)
- [Compatibility Matrix](compatibility-matrix.md)
- `[CRD Name]` API Reference - link to `../api-reference/crds/[crd-filename].md`
- `[CRD Name]` Examples - link to `../examples/by-feature/[crd-name]/`

---

## Summary

- ⏳/✅/❌ **[TargetVersion] Status**: [Not yet available | Available | Deprecated]
- ⚠️/✅ **[SourceVersion] Status**: [Alpha | Beta | Stable | Deprecated]
- 📋 **Migration Complexity**: [Low | Medium | High]
- 🔧 **Automated Tools**: [Available | Planned | Manual only]
- ⏱️ **Migration Window**: [Duration and dates]
- ✅/⏳ **Conversion Webhooks**: [Available | Planned | Not available]

**Next Steps**:
1. [Step 1]
2. [Step 2]
3. [Step 3]

---

## Template Usage Instructions

**For Documentation Authors**:

1. **Copy this template** to create a new migration guide
2. **Replace all placeholders** in [brackets] with actual values
3. **Remove this section** before publishing
4. **Fill in all sections** with CRD-specific information
5. **Test migration scripts** before documenting them
6. **Review with subject matter experts** before publishing

**Placeholders to Replace**:
- `[CRD Name]` - Full CRD name (e.g., "NetworkQoS")
- `[SourceVersion]` - Source API version (e.g., "v1alpha1")
- `[TargetVersion]` - Target API version (e.g., "v1")
- `[crd-resource-name]` - Plural kubectl resource name (e.g., "networkqoses")
- `[crd-plural-name]` - CRD plural name (e.g., "networkqoses")
- `[crd-filename]` - API reference filename (e.g., "networkqos")
- `[source-version]` - Source version (e.g., "v1alpha1")
- `[target-version]` - Target version (e.g., "v1")
- All `[Field1]`, `[Field2]`, etc. - Actual field names
- All `YYYY-MM-DD` and `QX YYYY` - Actual dates

**Sections to Customize**:
- Breaking Changes - Add all actual breaking changes
- Migration Scripts - Write working scripts for this CRD
- Validation Script - Add CRD-specific validation logic
- Testing - Add CRD-specific verification commands
- FAQ - Add CRD-specific common questions

**Style Guide**:
- Use ✅ for stable/complete features
- Use ⏳ for planned/in-progress features
- Use ⚠️ for alpha/beta/warning items
- Use ❌ for removed/unsupported features
- Keep code examples concise and realistic
- Provide both automated and manual migration paths
