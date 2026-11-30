# [Controller Name] Controller

> **Status**: Draft  
> **Last Updated**: YYYY-MM-DD  
> **Author**: [Author Name]

---

## Overview

**Purpose**: [Single-sentence description of what this controller does]

**Deployment**: [Which component: ovnkube-cluster-manager / ovnkube-controller / ovnkube-node]

**API Version**: [CRD version if applicable, e.g., k8s.ovn.org/v1]

**Source Files**:
- Primary: `[path/to/primary/controller.go:line]`
- Supporting: `[path/to/supporting/file.go]`

---

## Architecture

### C4 Component Diagram

```mermaid
graph TB
    subgraph Controller["[Controller Name] Controller"]
        Informer[Informer]
        Lister[Lister]
        Queue[Work Queue]
        Reconciler[Reconciler]
    end
    
    K8sAPI[Kubernetes API] --> Informer
    Informer --> Lister
    Informer --> Queue
    Queue --> Reconciler
    Reconciler --> OVN[(OVN Database)]
    
    style Controller fill:#e1f5ff
    style OVN fill:#fff4e1
```

*Link to detailed C4 diagram: [architecture/c4/components/controller-name.md]*

### Watches

Resources monitored by this controller:

- **[Resource Type 1]** (e.g., EgressIP CRDs)
  - Purpose: [Why this resource is watched]
  - Events: Add, Update, Delete
  
- **[Resource Type 2]** (e.g., Nodes)
  - Purpose: [Why this resource is watched]
  - Events: Add, Update, Delete

### Manages

Resources created/updated by this controller:

- **Kubernetes Resources**:
  - [Resource Type]: [Description]
  
- **OVN Resources**:
  - [Table Name] (e.g., ACL, Load_Balancer): [Description]
  - [Table Name]: [Description]

### Dependencies

- **Upstream Controllers**: [Controllers this depends on]
- **Downstream Controllers**: [Controllers that depend on this]
- **External Services**: [External dependencies, e.g., cloud provider APIs]

---

## Reconciliation Logic

### Algorithm

High-level reconciliation flow:

1. **Trigger**: [What triggers reconciliation]
   ```
   [Detailed trigger description]
   ```

2. **Validation**: [What is validated]
   ```
   [Validation steps]
   ```

3. **State Computation**: [How desired state is computed]
   ```
   [State computation logic]
   ```

4. **Reconciliation**: [How state is applied]
   ```
   [Reconciliation steps]
   ```

5. **Status Update**: [How status is updated]
   ```
   [Status update logic]
   ```

### State Machine

*If applicable, describe controller state transitions*

```mermaid
stateDiagram-v2
    [*] --> Initial
    Initial --> Processing: Resource Created
    Processing --> Active: Reconciliation Success
    Processing --> Failed: Reconciliation Failed
    Failed --> Processing: Retry
    Active --> Processing: Resource Updated
    Active --> [*]: Resource Deleted
```

### Concurrency & Synchronization

- **Locking Strategy**: [Global mutex / per-resource lock / lock-free]
- **Concurrency Level**: [Number of worker goroutines]
- **Thread Safety**: [How thread safety is ensured]

**Example**:
```go
// Example of locking pattern used
mutex.Lock()
defer mutex.Unlock()
// ... critical section
```

### Error Handling

- **Retry Strategy**: [Exponential backoff / fixed interval / rate limiting]
  - Max retries: [number]
  - Initial delay: [duration]
  - Max delay: [duration]

- **Partial Failure Handling**: [How partial failures are handled]

- **Error Reporting**: 
  - Kubernetes Events: [When events are generated]
  - Status Updates: [How errors appear in status]
  - Logs: [Error log patterns]

---

## OVN Database Operations

### Resources & Tables

| OVN Table | Operation | Purpose |
|-----------|-----------|---------|
| [Table Name] | Create/Update/Delete | [Description] |
| [Table Name] | Create/Update/Delete | [Description] |

### Transaction Patterns

**Example Transaction**:
```go
// Example OVN transaction pattern
ops := []libovsdb.Operation{}
ops, err := libovsdbops.Create[TableName]Ops(nbClient, ops, object)
if err != nil {
    return err
}
_, err = libovsdbops.TransactAndCheck(nbClient, ops)
return err
```

### Indexes & Performance

- **Indexes Used**: [Which indexes are relied upon]
- **Performance Considerations**: [Batch operations, transaction sizes, etc.]
- **Optimization Patterns**: [Caching, incremental updates, etc.]

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `[VAR_NAME]` | `[default]` | [Description] |

### Feature Gates

| Gate | Default | Description |
|------|---------|-------------|
| `[GATE_NAME]` | `enabled/disabled` | [Description] |

### Default Behaviors

- [Default behavior 1]
- [Default behavior 2]

---

## Testing Strategy

### Unit Tests

**Location**: `[path/to/controller_test.go]`

**Coverage**: [XX%]

**Key Test Scenarios**:
1. [Test scenario 1]
   - File: `[test_file.go:line]`
   - Description: [What is tested]

2. [Test scenario 2]
   - File: `[test_file.go:line]`
   - Description: [What is tested]

**Example Test**:
```go
Describe("[Controller Name] Controller", func() {
    Context("when resource is created", func() {
        It("should reconcile successfully", func() {
            // Test implementation
        })
    })
})
```

### Integration Tests

**OVSDB Harness Usage**: [Yes/No]

**Test Files**: `[path/to/integration_test.go]`

**Key Scenarios**:
- [Integration test scenario 1]
- [Integration test scenario 2]

### E2E Tests

**Test Files**: `test/e2e/e2e_[feature].go`

**Scenarios Covered**:
- [E2E scenario 1]
- [E2E scenario 2]

**Running Tests**:
```bash
# Run all tests for this controller
make test GINKGO_FOCUS="[Controller Name]"

# Run specific test
make test GINKGO_FOCUS="[Specific Test Name]"
```

---

## Code Examples

### Basic Setup

**Example CRD manifest** (if applicable):
```yaml
apiVersion: k8s.ovn.org/v1
kind: [Resource]
metadata:
  name: example
spec:
  # ... configuration
```

**Expected Behavior**:
- [What happens when this is applied]

### Advanced Usage

**Complex scenario example**:
```yaml
# Advanced configuration example
```

**Expected Behavior**:
- [What happens in this scenario]

### Troubleshooting

**Common Issue 1**: [Issue description]

**Symptoms**:
- [Symptom 1]
- [Symptom 2]

**Resolution**:
```bash
# Steps to resolve
```

**Common Issue 2**: [Issue description]

**Symptoms**:
- [Symptom 1]

**Resolution**:
```bash
# Steps to resolve
```

---

## Metrics & Observability

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `[metric_name]` | Counter/Gauge/Histogram | [Description] |
| `[metric_name]` | Counter/Gauge/Histogram | [Description] |

**Example Query**:
```promql
# Useful PromQL query
rate([metric_name][5m])
```

### Logs

**Key Log Patterns**:

```
# Successful reconciliation
level=info msg="[Controller] reconciled successfully" resource=[name]

# Error pattern
level=error msg="[Controller] reconciliation failed" error=[error] resource=[name]
```

**Log Levels**:
- `error`: [When errors are logged]
- `warn`: [When warnings are logged]
- `info`: [When info is logged]
- `debug`: [When debug is logged]

### Kubernetes Events

**Events Generated**:

| Event | Reason | Type | When |
|-------|--------|------|------|
| [Event message] | [EventReason] | Normal/Warning | [When generated] |

**Viewing Events**:
```bash
kubectl get events --field-selector involvedObject.kind=[Resource]
```

---

## References

### API Documentation
- [Link to CRD API spec if applicable]

### Related Controllers
- [Link to related controller 1]
- [Link to related controller 2]

### External Documentation
- [OVN Documentation](https://docs.ovn.org/)
- [Kubernetes Controllers](https://kubernetes.io/docs/concepts/architecture/controller/)

### Source Code
- [GitHub link to controller implementation]

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | YYYY-MM-DD | [Author] | Initial documentation |

---

**Feedback**: [Link to issue tracker for documentation feedback]
