# libovsdb Operations Patterns

> **Last Updated**: 2026-04-17
> **Package**: `github.com/ovn-org/ovn-kubernetes/go-controller/pkg/libovsdb/ops`
> **Purpose**: Idempotent OVSDB operation builders for integration testing
> **Pattern**: Build ops → Transact → Validate

---

## Overview

The **libovsdb ops package** provides high-level operation builders for interacting with OVSDB. These are essential for integration testing as they abstract the complexity of low-level OVSDB operations.

**Key Concepts**:
- **Operations** (`ovsdb.Operation`) - Low-level OVSDB commands (Insert, Update, Delete, Mutate)
- **Ops Builders** (`*Ops` functions) - High-level functions that build operation lists
- **Transact** (`TransactAndCheck`) - Execute operations against NBDB/SBDB
- **Idempotent** - Operations can be safely retried

**Package Location**: `go-controller/pkg/libovsdb/ops/`

---

## Architecture

### Two-Phase Pattern

All OVSDB interactions follow this pattern:

```
Phase 1: Build Operations          Phase 2: Execute Transaction
┌─────────────────────────┐        ┌──────────────────────────┐
│ CreateOrUpdate*Ops()    │───────>│ TransactAndCheck()       │
│                         │        │                          │
│ Returns:                │        │ Executes operations      │
│ []ovsdb.Operation       │        │ against NBDB/SBDB        │
│ error                   │        │                          │
└─────────────────────────┘        └──────────────────────────┘
```

**Why separate build and execute?**
1. **Composability**: Combine multiple ops before transaction
2. **Testability**: Can test op building without NBDB
3. **Efficiency**: Batch multiple changes in single transaction
4. **Idempotency**: Easier to retry failed transactions

### Example Flow

```go
// Phase 1: Build operations
lsp := &nbdb.LogicalSwitchPort{
    Name: "pod1",
    Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
}

ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, lsp)
if err != nil {
    return err
}

// Phase 2: Execute transaction
_, err = libovsdbops.TransactAndCheck(nbClient, ops)
if err != nil {
    return err
}
```

---

## Core Operations Functions

### CreateOrUpdate Pattern

Most common pattern - creates if not exists, updates if exists:

```go
// Load Balancer
func CreateOrUpdateLoadBalancersOps(
    nbClient libovsdbclient.Client,
    ops []ovsdb.Operation,  // Existing ops to append to (pass nil for new)
    lbs ...*nbdb.LoadBalancer,
) ([]ovsdb.Operation, error)

// Logical Switch Port
func CreateOrUpdateLogicalSwitchPortOps(
    nbClient libovsdbclient.Client,
    ops []ovsdb.Operation,
    lsp *nbdb.LogicalSwitchPort,
) ([]ovsdb.Operation, error)

// ACL
func CreateOrUpdateACLsOps(
    nbClient libovsdbclient.Client,
    ops []ovsdb.Operation,
    acls ...*nbdb.ACL,
) ([]ovsdb.Operation, error)
```

**Usage Example**:

```go
It("should create load balancer", func() {
    lb := &nbdb.LoadBalancer{
        Name: "Service_default/foo_TCP",
        Protocol: &nbdb.LoadBalancerProtocolTCP,
        Vips: map[string]string{
            "192.168.1.1:80": "10.128.0.2:8080",
        },
    }

    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate
    retrieved, err := libovsdbops.GetLoadBalancer(nbClient, lb.Name)
    Expect(err).NotTo(HaveOccurred())
    Expect(retrieved.Vips).To(HaveKeyWithValue("192.168.1.1:80", "10.128.0.2:8080"))
})
```

### Delete Operations

Delete specific OVSDB objects:

```go
func DeleteLoadBalancersOps(
    nbClient libovsdbclient.Client,
    ops []ovsdb.Operation,
    lbs ...*nbdb.LoadBalancer,
) ([]ovsdb.Operation, error)

func DeleteACLsOps(
    nbClient libovsdbclient.Client,
    ops []ovsdb.Operation,
    acls ...*nbdb.ACL,
) ([]ovsdb.Operation, error)
```

**Usage Example**:

```go
It("should delete load balancer", func() {
    // First create
    lb := &nbdb.LoadBalancer{Name: "Service_default/foo_TCP"}
    ops, _ := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
    libovsdbops.TransactAndCheck(nbClient, ops)

    // Then delete
    ops, err := libovsdbops.DeleteLoadBalancersOps(nbClient, nil, lb)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate deletion
    Eventually(func() bool {
        _, err := libovsdbops.GetLoadBalancer(nbClient, lb.Name)
        return err != nil  // Should not exist
    }).Should(BeTrue())
})
```

### List and Get Operations

Query OVSDB cache:

```go
// List all
func ListLoadBalancers(nbClient libovsdbclient.Client) ([]*nbdb.LoadBalancer, error)
func ListACLs(nbClient libovsdbclient.Client) ([]*nbdb.ACL, error)

// Get by name
func GetLoadBalancer(nbClient libovsdbclient.Client, name string) (*nbdb.LoadBalancer, error)
func GetLogicalSwitchPort(nbClient libovsdbclient.Client, name string) (*nbdb.LogicalSwitchPort, error)

// Find with predicate
func FindLoadBalancersWithPredicate(
    nbClient libovsdbclient.Client,
    p loadBalancerPredicate,
) ([]*nbdb.LoadBalancer, error)
```

**Usage Example**:

```go
It("should list all load balancers", func() {
    // Create multiple LBs
    lb1 := &nbdb.LoadBalancer{Name: "lb1"}
    lb2 := &nbdb.LoadBalancer{Name: "lb2"}

    ops, _ := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb1, lb2)
    libovsdbops.TransactAndCheck(nbClient, ops)

    // List all
    lbs, err := libovsdbops.ListLoadBalancers(nbClient)
    Expect(err).NotTo(HaveOccurred())
    Expect(lbs).To(HaveLen(2))

    // Get specific
    lb, err := libovsdbops.GetLoadBalancer(nbClient, "lb1")
    Expect(err).NotTo(HaveOccurred())
    Expect(lb.Name).To(Equal("lb1"))
})
```

---

## Composing Operations

### Batching Multiple Operations

Combine multiple ops in single transaction:

```go
It("should create switch with ports in single transaction", func() {
    ls := &nbdb.LogicalSwitch{Name: "node1"}
    lsp1 := &nbdb.LogicalSwitchPort{Name: "pod1"}
    lsp2 := &nbdb.LogicalSwitchPort{Name: "pod2"}

    // Build ops list
    var ops []ovsdb.Operation

    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchOps(nbClient, ops, ls)
    Expect(err).NotTo(HaveOccurred())

    ops, err = libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, ops, lsp1)
    Expect(err).NotTo(HaveOccurred())

    ops, err = libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, ops, lsp2)
    Expect(err).NotTo(HaveOccurred())

    // Single transaction
    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate all created
    lsCheck, _ := libovsdbops.GetLogicalSwitch(nbClient, "node1")
    Expect(lsCheck).NotTo(BeNil())

    lsp1Check, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
    Expect(lsp1Check).NotTo(BeNil())

    lsp2Check, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod2")
    Expect(lsp2Check).NotTo(BeNil())
})
```

### Cross-Resource Operations

Create objects with references:

```go
It("should link LSP to LogicalSwitch", func() {
    ls := &nbdb.LogicalSwitch{
        UUID: "ls-uuid",
        Name: "node1",
    }

    lsp := &nbdb.LogicalSwitchPort{
        UUID: "lsp-uuid",
        Name: "pod1",
    }

    // Build ops
    var ops []ovsdb.Operation

    // Create switch
    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchOps(nbClient, ops, ls)
    Expect(err).NotTo(HaveOccurred())

    // Create port
    ops, err = libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, ops, lsp)
    Expect(err).NotTo(HaveOccurred())

    // Add port to switch
    ls.Ports = []string{lsp.UUID}
    ops, err = libovsdbops.AddPortsToSwitchOps(nbClient, ops, ls, lsp)
    Expect(err).NotTo(HaveOccurred())

    // Execute
    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate link
    lsCheck, _ := libovsdbops.GetLogicalSwitch(nbClient, "node1")
    Expect(lsCheck.Ports).To(ContainElement(lsp.UUID))
})
```

---

## TransactAndCheck

### Overview

`TransactAndCheck` is the core function that executes operations:

```go
func TransactAndCheck(
    c client.Client,
    ops []ovsdb.Operation,
) ([]ovsdb.OperationResult, error)
```

**What it does**:
1. Executes operations with timeout (`config.Default.OVSDBTxnTimeout`)
2. Retries on `ErrNotConnected` (client disconnected)
3. Validates results using `ovsdb.CheckOperationResults`
4. Returns error if any operation failed

### Usage in Tests

```go
It("should handle transaction errors", func() {
    // Try to update non-existent object
    lb := &nbdb.LoadBalancer{
        UUID: "non-existent-uuid",
        Name: "fake-lb",
    }

    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
    Expect(err).NotTo(HaveOccurred())

    // Should fail
    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).To(HaveOccurred())
})
```

### TransactAndCheckAndSetUUIDs

Sets UUIDs on models after insert:

```go
It("should set UUID after insert", func() {
    lb := &nbdb.LoadBalancer{
        UUID: libovsdbops.BuildNamedUUID(),  // Named UUID
        Name: "Service_default/foo_TCP",
    }

    ops, _ := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)

    // UUID will be set on lb after transaction
    _, err := libovsdbops.TransactAndCheckAndSetUUIDs(nbClient, lb, ops)
    Expect(err).NotTo(HaveOccurred())

    // lb.UUID now contains real UUID (not named UUID)
    Expect(lb.UUID).NotTo(HavePrefix("_uuid"))
})
```

---

## Common Operation Patterns

### Pattern 1: Idempotent Create/Update

Safe to call multiple times:

```go
It("should be idempotent", func() {
    lsp := &nbdb.LogicalSwitchPort{
        Name: "pod1",
        Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
    }

    // First call - creates
    ops, _ := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, lsp)
    _, err := libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Second call - updates (no error)
    lsp.Addresses = []string{"0a:58:0a:80:00:03 10.128.0.3"}
    ops, _ = libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, lsp)
    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Verify update
    retrieved, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
    Expect(retrieved.Addresses).To(Equal(lsp.Addresses))
})
```

### Pattern 2: Conditional Operations

Only execute if precondition met:

```go
It("should only update if exists", func() {
    lb := &nbdb.LoadBalancer{Name: "Service_default/foo_TCP"}

    // Try to update non-existent LB
    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
    Expect(err).NotTo(HaveOccurred())

    // This will create it (CreateOrUpdate pattern)
    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Now exists
    retrieved, _ := libovsdbops.GetLoadBalancer(nbClient, lb.Name)
    Expect(retrieved).NotTo(BeNil())
})
```

### Pattern 3: Bulk Operations

Process multiple objects efficiently:

```go
It("should create multiple ACLs in one transaction", func() {
    acls := []*nbdb.ACL{
        {
            UUID: libovsdbops.BuildNamedUUID(),
            Direction: nbdb.ACLDirectionToLport,
            Match: "inport == @default_pod1",
            Action: nbdb.ACLActionAllowRelated,
            Priority: 1000,
        },
        {
            UUID: libovsdbops.BuildNamedUUID(),
            Direction: nbdb.ACLDirectionFromLport,
            Match: "outport == @default_pod1",
            Action: nbdb.ACLActionAllowRelated,
            Priority: 1000,
        },
    }

    // Single ops call for all ACLs
    ops, err := libovsdbops.CreateOrUpdateACLsOps(nbClient, nil, acls...)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate both created
    allACLs, _ := libovsdbops.ListACLs(nbClient)
    Expect(allACLs).To(HaveLen(2))
})
```

### Pattern 4: Delete with Cleanup

Remove object and references:

```go
It("should remove LSP from switch when deleting", func() {
    ls := &nbdb.LogicalSwitch{
        UUID: "ls-uuid",
        Name: "node1",
    }
    lsp := &nbdb.LogicalSwitchPort{
        UUID: "lsp-uuid",
        Name: "pod1",
    }

    // Create switch and port
    var ops []ovsdb.Operation
    ops, _ = libovsdbops.CreateOrUpdateLogicalSwitchOps(nbClient, ops, ls)
    ops, _ = libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, ops, lsp)
    ops, _ = libovsdbops.AddPortsToSwitchOps(nbClient, ops, ls, lsp)
    libovsdbops.TransactAndCheck(nbClient, ops)

    // Delete port (also removes from switch)
    ops, err := libovsdbops.DeleteLogicalSwitchPortOps(nbClient, nil, lsp)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate removal from switch
    lsCheck, _ := libovsdbops.GetLogicalSwitch(nbClient, "node1")
    Expect(lsCheck.Ports).NotTo(ContainElement(lsp.UUID))
})
```

---

## Testing libovsdb Operations

### Unit Testing Operation Building

Test operation construction without NBDB:

```go
It("should build correct insert operation", func() {
    // No NBDB client needed for this test
    lsp := &nbdb.LogicalSwitchPort{
        Name: "pod1",
        Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
    }

    // Create mock client (or use nil for ops-only testing)
    ops, err := buildLogicalSwitchPortOps(lsp)  // Hypothetical helper

    Expect(err).NotTo(HaveOccurred())
    Expect(ops).To(HaveLen(1))
    Expect(ops[0].Op).To(Equal(ovsdb.OperationInsert))
    Expect(ops[0].Table).To(Equal("Logical_Switch_Port"))
    Expect(ops[0].Row).To(HaveKey("name"))
})
```

### Integration Testing with OVSDB Harness

Test complete flow:

```go
It("should execute operations against NBDB", func() {
    dbSetup := libovsdbtest.TestSetup{NBData: []libovsdbtest.TestData{}}
    nbClient, cleanup, _ := libovsdbtest.NewNBTestHarness(dbSetup, nil)
    defer cleanup.Cleanup()

    // Build and execute
    lsp := &nbdb.LogicalSwitchPort{
        Name: "pod1",
        Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
    }

    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, lsp)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate using harness matcher
    Expect(nbClient).To(libovsdbtest.HaveDataIgnoringUUIDs(lsp))
})
```

---

## Common Mistakes

### ❌ Mistake 1: Not Checking Build Errors

```go
// Bad: Ignoring error from ops builder
ops, _ := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
_, err := libovsdbops.TransactAndCheck(nbClient, ops)
```

**Fix**: Always check errors:
```go
ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
Expect(err).NotTo(HaveOccurred())

_, err = libovsdbops.TransactAndCheck(nbClient, ops)
Expect(err).NotTo(HaveOccurred())
```

### ❌ Mistake 2: Multiple Transactions Instead of Batching

```go
// Bad: Multiple transactions
ops1, _ := libovsdbops.CreateOrUpdateLogicalSwitchOps(nbClient, nil, ls)
libovsdbops.TransactAndCheck(nbClient, ops1)

ops2, _ := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, lsp)
libovsdbops.TransactAndCheck(nbClient, ops2)
```

**Fix**: Batch operations:
```go
var ops []ovsdb.Operation
ops, _ = libovsdbops.CreateOrUpdateLogicalSwitchOps(nbClient, ops, ls)
ops, _ = libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, ops, lsp)
libovsdbops.TransactAndCheck(nbClient, ops)
```

### ❌ Mistake 3: Not Using Eventually for Async

```go
// Bad: Immediate check after K8s resource creation
createService(...)
lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
Expect(lbs).To(HaveLen(1))  // Race condition!
```

**Fix**: Use Eventually:
```go
createService(...)
Eventually(func() int {
    lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
    return len(lbs)
}).Should(Equal(1))
```

---

## Best Practices

### 1. Build Ops, Then Execute

```go
// ✅ Good: Separate build and execute
ops, err := buildOps(...)
Expect(err).NotTo(HaveOccurred())

_, err = libovsdbops.TransactAndCheck(nbClient, ops)
Expect(err).NotTo(HaveOccurred())

// ❌ Bad: Inline everything
_, err := libovsdbops.TransactAndCheck(nbClient, buildOps(...))
```

### 2. Validate After Transaction

```go
// ✅ Good: Explicit validation
ops, _ := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
_, err := libovsdbops.TransactAndCheck(nbClient, ops)
Expect(err).NotTo(HaveOccurred())

retrieved, err := libovsdbops.GetLoadBalancer(nbClient, lb.Name)
Expect(err).NotTo(HaveOccurred())
Expect(retrieved.Vips).To(HaveLen(1))

// ❌ Bad: No validation
libovsdbops.TransactAndCheck(nbClient, ops)
// Did it work? Who knows!
```

### 3. Use Type-Safe Builders

```go
// ✅ Good: Use builder functions
lb := libovsdbops.BuildLoadBalancer(
    "Service_default/foo_TCP",
    nbdb.LoadBalancerProtocolTCP,
    nil,  // selection fields
    map[string]string{"192.168.1.1:80": "10.128.0.2:8080"},
    nil,  // options
    map[string]string{"owner": "services-controller"},
)

// ❌ Bad: Manual struct construction (error-prone)
protocol := nbdb.LoadBalancerProtocolTCP
lb := &nbdb.LoadBalancer{
    Name: "Service_default/foo_TCP",
    Protocol: &protocol,  // Easy to forget pointer
    Vips: map[string]string{...},
}
```

---

## Summary

| Pattern | Use When | Example |
|---------|----------|---------|
| `CreateOrUpdateOps` | Creating/updating resources | Service → LoadBalancer |
| `DeleteOps` | Removing resources | Service deletion → Delete LB |
| `List` / `Get` | Querying cache | Validation in tests |
| Batching ops | Multiple related changes | Create switch + ports |
| `TransactAndCheck` | Executing operations | All tests |

**Key Takeaways**:
- ✅ Always build ops before executing
- ✅ Batch related operations
- ✅ Validate after transactions
- ✅ Use Eventually for async operations
- ✅ Check all errors

---

## See Also

- [Integration Testing Overview](index.md) - Integration test patterns
- [OVSDB Test Harness](../unit/ovsdb-harness.md) - In-memory NBDB/SBDB
- [NBDB Schema](https://www.ovn.org/support/dist-docs/ovn-nb.5.html) - OVN Northbound schema
- [libovsdb Documentation](https://github.com/ovn-org/libovsdb) - Upstream library

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial libovsdb operations documentation (Phase 3, Week 14) |
