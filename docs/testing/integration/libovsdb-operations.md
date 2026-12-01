# libovsdb Operations Patterns

> **Package**: `github.com/ovn-kubernetes/ovn-kubernetes/go-controller/pkg/libovsdb/ops`
> **Purpose**: OVSDB operation builders used by the controllers and their tests
> **Pattern**: Build ops → Transact → Validate

---

## Overview

The **libovsdb ops package** provides high-level operation builders for interacting with OVSDB. Controllers use them to write to the OVN Northbound and Southbound databases; tests use them, together with the [OVSDB test harness](../unit/ovsdb-harness.md), to prepare and inspect database state.

**Key Concepts**:
- **Operations** (`ovsdb.Operation`) - Low-level OVSDB commands (Insert, Update, Delete, Mutate)
- **Ops Builders** (`*Ops` functions) - Functions that append operations to a list and return it
- **Transact** (`TransactAndCheck`) - Execute operations against NBDB/SBDB
- **Convenience wrappers** - Functions without the `Ops` suffix build the operations and transact them in one call

**Package Location**: `go-controller/pkg/libovsdb/ops/`

In the snippets below, `libovsdbops` is the usual import alias of this package and `libovsdbtest` the alias of `go-controller/pkg/testing/libovsdb`.

---

## Architecture

### Two-Phase Pattern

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
2. **Atomicity**: Related changes are committed in a single transaction
3. **Efficiency**: Batch multiple changes in single transaction

The builders need a connected client: they look up existing rows in the client cache to decide between insert and update.

### Example Flow

```go
// Phase 1: Build operations
sw := &nbdb.LogicalSwitch{Name: "node1"}
lsp := &nbdb.LogicalSwitchPort{
    Name:      "namespace1_pod1",
    Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
}

ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortsAndSwitchOps(nbClient, nil, sw, lsp)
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
// Load Balancer (go-controller/pkg/libovsdb/ops/loadbalancer.go)
func CreateOrUpdateLoadBalancersOps(nbClient libovsdbclient.Client, ops []ovsdb.Operation, lbs ...*nbdb.LoadBalancer) ([]ovsdb.Operation, error)

// Logical Switch Ports, added to a switch that is created if missing
// (go-controller/pkg/libovsdb/ops/switch.go)
func CreateOrUpdateLogicalSwitchPortsAndSwitchOps(nbClient libovsdbclient.Client, ops []ovsdb.Operation, sw *nbdb.LogicalSwitch, lsps ...*nbdb.LogicalSwitchPort) ([]ovsdb.Operation, error)

// ACL (go-controller/pkg/libovsdb/ops/acl.go)
func CreateOrUpdateACLsOps(nbClient libovsdbclient.Client, ops []ovsdb.Operation, samplingConfig *SamplingConfig, acls ...*nbdb.ACL) ([]ovsdb.Operation, error)
```

The `ops` argument is the list to append to; pass `nil` to start a new list.

**Usage Example**:

```go
It("should create load balancer", func() {
    protocol := nbdb.LoadBalancerProtocolTCP
    lb := &nbdb.LoadBalancer{
        Name:     "lb1",
        Protocol: &protocol,
        Vips: map[string]string{
            "192.168.1.1:80": "10.128.0.2:8080",
        },
    }

    ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate
    Eventually(nbClient).Should(libovsdbtest.HaveDataIgnoringUUIDs(lb))
})
```

### Delete Operations

Delete specific OVSDB objects:

```go
func DeleteLoadBalancersOps(nbClient libovsdbclient.Client, ops []ovsdb.Operation, lbs ...*nbdb.LoadBalancer) ([]ovsdb.Operation, error)

// Deletes the ports and removes them from the switch
func DeleteLogicalSwitchPortsOps(nbClient libovsdbclient.Client, ops []ovsdb.Operation, sw *nbdb.LogicalSwitch, lsps ...*nbdb.LogicalSwitchPort) ([]ovsdb.Operation, error)
```

**Usage Example**:

```go
It("should delete load balancer", func() {
    // lb exists in the initial data of the harness

    ops, err := libovsdbops.DeleteLoadBalancersOps(nbClient, nil, lb)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate deletion
    Eventually(nbClient).Should(libovsdbtest.HaveEmptyData())
})
```

### List and Get Operations

Query the client cache:

```go
// List all
func ListLoadBalancers(nbClient libovsdbclient.Client) ([]*nbdb.LoadBalancer, error)

// Get by index: the model passed in carries the index fields (for example Name)
func GetLogicalSwitch(nbClient libovsdbclient.Client, sw *nbdb.LogicalSwitch) (*nbdb.LogicalSwitch, error)
func GetLogicalSwitchPort(nbClient libovsdbclient.Client, lsp *nbdb.LogicalSwitchPort) (*nbdb.LogicalSwitchPort, error)

// Find with predicate
func FindLoadBalancersWithPredicate(nbClient libovsdbclient.Client, p loadBalancerPredicate) ([]*nbdb.LoadBalancer, error)
func FindACLsWithPredicate(nbClient libovsdbclient.Client, p aclPredicate) ([]*nbdb.ACL, error)
```

**Usage Example**:

```go
// Get specific
sw, err := libovsdbops.GetLogicalSwitch(nbClient, &nbdb.LogicalSwitch{Name: "node1"})
Expect(err).NotTo(HaveOccurred())
Expect(sw.Name).To(Equal("node1"))

// A lookup of a row that does not exist returns libovsdbclient.ErrNotFound
_, err = libovsdbops.GetLogicalSwitch(nbClient, &nbdb.LogicalSwitch{Name: "missing"})
Expect(err).To(MatchError(libovsdbclient.ErrNotFound))

// Find with predicate
lbs, err := libovsdbops.FindLoadBalancersWithPredicate(nbClient, func(lb *nbdb.LoadBalancer) bool {
    return lb.ExternalIDs["owner"] == "test"
})
```

---

## Composing Operations

### Batching Multiple Operations

Combine multiple ops in single transaction by passing the list from one builder to the next:

```go
It("should create switch with ports and a load balancer in single transaction", func() {
    sw := &nbdb.LogicalSwitch{Name: "node1"}
    lsp1 := &nbdb.LogicalSwitchPort{Name: "pod1"}
    lsp2 := &nbdb.LogicalSwitchPort{Name: "pod2"}
    lb := &nbdb.LoadBalancer{Name: "lb1"}

    // Build ops list
    var ops []ovsdb.Operation

    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortsAndSwitchOps(nbClient, ops, sw, lsp1, lsp2)
    Expect(err).NotTo(HaveOccurred())

    ops, err = libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, ops, lb)
    Expect(err).NotTo(HaveOccurred())

    // Single transaction
    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())
})
```

### Cross-Resource Operations

Builders that take a parent object also maintain the reference from the parent. `CreateOrUpdateLogicalSwitchPortsAndSwitchOps` above inserts the ports and adds them to the `ports` column of the switch in the same transaction; `AddLoadBalancersToLogicalSwitchOps` and `AddACLsToLogicalSwitchOps` do the same for load balancers and ACLs.

---

## TransactAndCheck

### Overview

`TransactAndCheck` is the core function that executes operations (`go-controller/pkg/libovsdb/ops/transact.go`):

```go
func TransactAndCheck(c client.Client, ops []ovsdb.Operation) ([]ovsdb.OperationResult, error)
```

**What it does**:
1. Returns immediately when `ops` is empty
2. Executes operations with timeout (`config.Default.OVSDBTxnTimeout`)
3. Retries on `ErrNotConnected` (client disconnected)
4. Validates results using `ovsdb.CheckOperationResults`
5. Returns error if any operation failed

`TransactAndCheckWithContext` is the variant that also honors cancellation of a caller context.

### TransactAndCheckAndSetUUIDs

```go
func TransactAndCheckAndSetUUIDs(client client.Client, models interface{}, ops []ovsdb.Operation) ([]ovsdb.OperationResult, error)
```

Transacts like `TransactAndCheck` and then replaces the named UUID of each inserted model passed in `models` with the real UUID assigned by the server. Controllers use it when they need the UUID of a row they just created, for example the logical switch port of a pod.

---

## Common Operation Patterns

### Pattern 1: Idempotent Create/Update

Safe to call multiple times:

```go
It("should be idempotent", func() {
    sw := &nbdb.LogicalSwitch{Name: "node1"}
    lsp := &nbdb.LogicalSwitchPort{
        Name:      "pod1",
        Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
    }

    // First call - creates
    err := libovsdbops.CreateOrUpdateLogicalSwitchPortsOnSwitch(nbClient, sw, lsp)
    Expect(err).NotTo(HaveOccurred())

    // Second call - updates (no error)
    lsp.Addresses = []string{"0a:58:0a:80:00:03 10.128.0.3"}
    err = libovsdbops.CreateOrUpdateLogicalSwitchPortsOnSwitch(nbClient, sw, lsp)
    Expect(err).NotTo(HaveOccurred())

    // Verify update
    retrieved, err := libovsdbops.GetLogicalSwitchPort(nbClient, &nbdb.LogicalSwitchPort{Name: "pod1"})
    Expect(err).NotTo(HaveOccurred())
    Expect(retrieved.Addresses).To(Equal(lsp.Addresses))
})
```

`CreateOrUpdateLogicalSwitchPortsOnSwitch` requires the switch to exist; the harness in this example was started with `node1` in its initial data.

### Pattern 2: Bulk Operations

The variadic builders process multiple objects in one call:

```go
ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb1, lb2, lb3)
Expect(err).NotTo(HaveOccurred())

_, err = libovsdbops.TransactAndCheck(nbClient, ops)
Expect(err).NotTo(HaveOccurred())

lbs, err := libovsdbops.ListLoadBalancers(nbClient)
Expect(err).NotTo(HaveOccurred())
Expect(lbs).To(HaveLen(3))
```

### Pattern 3: Delete with Cleanup

Remove object and references:

```go
It("should remove LSP from switch when deleting", func() {
    // sw "node1" with port lsp exists in the initial data of the harness

    // Delete port (also removes it from the switch)
    ops, err := libovsdbops.DeleteLogicalSwitchPortsOps(nbClient, nil, sw, lsp)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate removal from switch
    Eventually(nbClient).Should(libovsdbtest.HaveData(
        &nbdb.LogicalSwitch{UUID: "node1-UUID", Name: "node1"},
    ))
})
```

---

## Testing libovsdb Operations

The tests of the ops package itself (`go-controller/pkg/libovsdb/ops/*_test.go`) are table-driven Go tests. Each case starts a harness with an initial database, calls the function under test and compares the resulting database with the expected one. Abbreviated from `go-controller/pkg/libovsdb/ops/switch_test.go`:

```go
func TestRemoveACLsFromSwitches(t *testing.T) {
    // ...
    tests := []struct {
        desc         string
        expectErr    bool
        initialNbdb  libovsdbtest.TestSetup
        expectedNbdb libovsdbtest.TestSetup
    }{
        // ...
    }
    for _, tt := range tests {
        t.Run(tt.desc, func(t *testing.T) {
            nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(tt.initialNbdb, nil)
            if err != nil {
                t.Fatalf("test: \"%s\" failed to set up test harness: %v", tt.desc, err)
            }
            t.Cleanup(cleanup.Cleanup)

            // ...
            p := func(*nbdb.LogicalSwitch) bool { return true }
            err = RemoveACLsFromLogicalSwitchesWithPredicate(nbClient, p, ACLs...)
            if err != nil && !tt.expectErr {
                t.Fatal(fmt.Errorf("RemoveACLFromNodeSwitches() error = %v", err))
            }

            matcher := libovsdbtest.HaveData(tt.expectedNbdb.NBData)
            success, err := matcher.Match(nbClient)
            // ...
        })
    }
}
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
// Bad: two transactions for changes that belong together
ops1, _ := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, nil, lb)
libovsdbops.TransactAndCheck(nbClient, ops1)

ops2, _ := libovsdbops.AddLoadBalancersToLogicalSwitchOps(nbClient, nil, sw, lb)
libovsdbops.TransactAndCheck(nbClient, ops2)
```

**Fix**: Batch operations:
```go
var ops []ovsdb.Operation
ops, err := libovsdbops.CreateOrUpdateLoadBalancersOps(nbClient, ops, lb)
// ...
ops, err = libovsdbops.AddLoadBalancersToLogicalSwitchOps(nbClient, ops, sw, lb)
// ...
_, err = libovsdbops.TransactAndCheck(nbClient, ops)
```

### ❌ Mistake 3: Not Using Eventually

A controller reconciles asynchronously, and the client cache is updated asynchronously after a transaction. Assert on the database with `Eventually`:

```go
Eventually(nbClient).Should(libovsdbtest.HaveData(expectedDatabaseState))
```

---

## Best Practices

### 1. Validate the Whole Database

Prefer the harness matchers over reading single rows: `HaveData` fails on unexpected leftovers as well as on missing rows.

```go
Eventually(nbClient).Should(libovsdbtest.HaveData(expectedDatabaseState))
```

### 2. Use the Builder Functions for Models

```go
// ✅ Good: Use builder functions
lb := libovsdbops.BuildLoadBalancer(
    "lb1",
    nbdb.LoadBalancerProtocolTCP,
    nil,  // selection fields
    map[string]string{"192.168.1.1:80": "10.128.0.2:8080"},
    nil,  // options
    map[string]string{"owner": "test"},
)

// Manual construction needs a pointer for optional columns
protocol := nbdb.LoadBalancerProtocolTCP
lb := &nbdb.LoadBalancer{
    Name:     "lb1",
    Protocol: &protocol,
}
```

---

## Summary

| Pattern | Use When | Example |
|---------|----------|---------|
| `CreateOrUpdate*Ops` | Creating/updating resources | `CreateOrUpdateLoadBalancersOps` |
| `Delete*Ops` | Removing resources | `DeleteLoadBalancersOps` |
| `List*` / `Get*` / `Find*WithPredicate` | Querying cache | `GetLogicalSwitch` |
| Batching ops | Multiple related changes | Create switch + ports |
| `TransactAndCheck` | Executing operations | All builders |

---

## See Also

- [Integration Testing Overview](index.md) - Controller tests against the OVSDB harness
- [OVSDB Test Harness](../unit/ovsdb-harness.md) - In-memory NBDB/SBDB
- [NBDB Schema](https://www.ovn.org/support/dist-docs/ovn-nb.5.html) - OVN Northbound schema
- [libovsdb](https://github.com/ovn-kubernetes/libovsdb) - The library

<!-- code-validated: d1130b92a 2026-12-01 -->
