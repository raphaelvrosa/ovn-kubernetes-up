# [CRD Name] CRD

> **Status**: Draft
> **Last Updated**: YYYY-MM-DD
> **Author**: [Author Name]

---

## Overview

**API Version**: `k8s.ovn.org/v[version]`
**Scope**: [Cluster / Namespace]
**Short Name**: `[shortname]`

**Purpose**: [Single-sentence description of what this CRD enables]

**Use Case**: [Primary use case and problem this CRD solves]

---

## API Specification

### Resource Definition

```yaml
apiVersion: k8s.ovn.org/v1
kind: [CRDName]
metadata:
  name: [resource-name]
  namespace: [namespace] # If namespaced
spec:
  # Specification fields
status:
  # Status fields
```

---

## Field Reference

### Spec Fields

| Field | Type | Required | Description | Default | Validation |
|-------|------|----------|-------------|---------|------------|
| `field1` | string | Yes | Field description | N/A | Constraints |
| `field2` | []string | No | Field description | `[]` | Constraints |
| `field3.subfield` | int | No | Nested field | `0` | Min/Max values |

**Detailed Field Descriptions**:

#### `spec.field1`

**Type**: `string`
**Required**: Yes
**Description**: [Detailed description of the field]

**Constraints**:
- [Validation rule 1]
- [Validation rule 2]

**Example**:
```yaml
spec:
  field1: "example-value"
```

#### `spec.field2`

**Type**: `[]string`
**Required**: No
**Description**: [Detailed description of the field]

**Constraints**:
- [Validation rule 1]
- [Validation rule 2]

**Example**:
```yaml
spec:
  field2:
    - "value1"
    - "value2"
```

### Status Fields

| Field | Type | Description |
|-------|------|-------------|
| `status.conditions` | []Condition | Standard Kubernetes conditions |
| `status.field1` | string | Status field description |

**Condition Types**:

| Type | Status | Reason | Description |
|------|--------|--------|-------------|
| Ready | True/False | [Reason] | Indicates resource is ready |
| [CustomCondition] | True/False | [Reason] | [Description] |

---

## Examples

### Basic Example

**Scenario**: [Describe the simple use case]

```yaml
apiVersion: k8s.ovn.org/v1
kind: [CRDName]
metadata:
  name: basic-example
  namespace: default
spec:
  field1: "simple-value"
  field2:
    - "option1"
```

**Expected Behavior**:
- [What happens when this is applied]
- [Observable effects]

**Verification**:
```bash
kubectl get [crdname] basic-example -o yaml
```

### Advanced Example

**Scenario**: [Describe the complex use case]

```yaml
apiVersion: k8s.ovn.org/v1
kind: [CRDName]
metadata:
  name: advanced-example
  namespace: production
  labels:
    environment: production
spec:
  field1: "complex-value"
  field2:
    - "option1"
    - "option2"
  field3:
    subfield: 100
  # Additional complex configuration
```

**Expected Behavior**:
- [What happens in this scenario]
- [Edge cases handled]

**Verification**:
```bash
kubectl get [crdname] advanced-example -o yaml
kubectl describe [crdname] advanced-example
```

### Multi-Instance Example

**Scenario**: [Describe scenario with multiple resources]

```yaml
# First resource
apiVersion: k8s.ovn.org/v1
kind: [CRDName]
metadata:
  name: instance-1
spec:
  field1: "value1"
---
# Second resource
apiVersion: k8s.ovn.org/v1
kind: [CRDName]
metadata:
  name: instance-2
spec:
  field1: "value2"
```

**Expected Behavior**:
- [Interactions between resources]
- [Conflict resolution if applicable]

---

## Validation Rules

### Field Validation

**`spec.field1`**:
- Must match pattern: `^[a-z0-9-]+$`
- Length: 1-253 characters
- Cannot be empty

**`spec.field2`**:
- Maximum 10 items
- Each item must be unique
- Each item length: 1-100 characters

### Cross-Field Validation

- If `field1` is set to "value", then `field2` must contain at least one item
- `field3.subfield` must be greater than 0 when `field1` is "production"

### Resource-Level Validation

- Only one instance per namespace (if applicable)
- Cannot have more than X resources per cluster

---

## Status Conditions

### Condition: Ready

**Meaning**: The resource is fully reconciled and operational

**Possible Statuses**:

| Status | Reason | Message | Action Required |
|--------|--------|---------|-----------------|
| True | Reconciled | Resource is ready | None |
| False | ValidationFailed | Field validation failed: [details] | Fix the spec |
| False | ConflictDetected | Conflicts with resource [name] | Resolve conflict |
| Unknown | Reconciling | Reconciliation in progress | Wait |

### Condition: [CustomCondition]

**Meaning**: [What this condition indicates]

**Possible Statuses**: [Similar table as above]

---

## Troubleshooting

### Common Issues

#### Issue 1: [Common problem title]

**Symptoms**:
- [Observable symptom 1]
- [Observable symptom 2]

**Cause**: [Root cause explanation]

**Resolution**:
```bash
# Steps to resolve
kubectl [command]
```

**Prevention**: [How to avoid this issue]

---

#### Issue 2: Resource stuck in pending state

**Symptoms**:
- Status shows `Ready: Unknown` for extended period
- No error events visible

**Diagnosis**:
```bash
# Check resource status
kubectl get [crdname] [name] -o yaml

# Check controller logs
kubectl logs -n ovn-kubernetes [controller-pod] | grep [CRDName]

# Check events
kubectl get events --field-selector involvedObject.name=[name]
```

**Cause**: [Possible causes]

**Resolution**:
```bash
# Resolution steps
```

---

#### Issue 3: Validation errors

**Symptoms**:
- Resource creation fails with validation error

**Common Validation Errors**:

| Error Message | Cause | Fix |
|---------------|-------|-----|
| "field1: Invalid value" | Value doesn't match pattern | Use valid format: [format] |
| "field2: Required field" | Missing required field | Add field to spec |

**Example Fix**:
```yaml
# Before (invalid)
spec:
  field1: "Invalid Value!"

# After (valid)
spec:
  field1: "valid-value"
```

---

### Debugging

**Check resource status**:
```bash
kubectl get [crdname] -A
kubectl describe [crdname] [name]
```

**Check controller logs**:
```bash
kubectl logs -n ovn-kubernetes [controller-pod-name] | grep [CRDName]
```

**Check OVN database** (if applicable):
```bash
# Access OVN database
kubectl exec -it -n ovn-kubernetes [ovn-db-pod] -- ovn-nbctl show

# Look for related resources
kubectl exec -it -n ovn-kubernetes [ovn-db-pod] -- ovn-nbctl list [OVN_Table]
```

---

## Related Controllers

- **Controller 1**: [Link to controller documentation] - [What it does with this CRD]
- **Controller 2**: [Link to controller documentation] - [What it does with this CRD]

**Reconciliation Flow**:

```mermaid
sequenceDiagram
    participant User
    participant K8sAPI as Kubernetes API
    participant Controller
    participant OVN as OVN Database

    User->>K8sAPI: Create [CRDName]
    K8sAPI->>Controller: Watch event
    Controller->>Controller: Validate spec
    Controller->>OVN: Create/Update resources
    OVN-->>Controller: Success
    Controller->>K8sAPI: Update status
    K8sAPI-->>User: Resource ready
```

---

## Performance Considerations

### Limits

- Maximum [X] resources per cluster
- Maximum [Y] resources per namespace
- Rate limiting: [Z] operations per second

### Best Practices

- [Best practice 1]
- [Best practice 2]
- [Best practice 3]

### Resource Impact

- **CPU**: [Impact description]
- **Memory**: [Impact description]
- **Network**: [Impact description]

---

## Security Considerations

### RBAC

**Required Permissions**:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: [crdname]-user
rules:
  - apiGroups: ["k8s.ovn.org"]
    resources: ["[crdnames]"]
    verbs: ["get", "list", "create", "update", "delete"]
  - apiGroups: ["k8s.ovn.org"]
    resources: ["[crdnames]/status"]
    verbs: ["get", "update"]
```

### Security Best Practices

- [Security recommendation 1]
- [Security recommendation 2]
- [Security recommendation 3]

---

## Version History

### v1 (Current)

**Changes from v1alpha1**:
- [Change 1]
- [Change 2]

**Migration Guide**: [Link to migration guide if applicable]

### v1alpha1 (Deprecated)

**Deprecation Notice**: v1alpha1 is deprecated and will be removed in [version/date]

**Migration Path**: [Migration instructions]

---

## References

### Documentation
- [Link to related feature documentation]
- [Link to traffic flow documentation]
- [Link to troubleshooting guide]

### Source Code
- **CRD Definition**: `pkg/crd/[name]/v[version]/types.go`
- **Controller Implementation**: `pkg/[controller-path]/`
- **Tests**: `pkg/[controller-path]/[name]_test.go`

### External Resources
- [OVN Documentation]
- [Kubernetes CRD Documentation]

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | YYYY-MM-DD | [Author] | Initial documentation |

---

**Feedback**: [Link to issue tracker for documentation feedback]
