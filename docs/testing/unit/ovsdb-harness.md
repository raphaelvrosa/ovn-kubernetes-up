# OVSDB Test Harness

> **Last Updated**: 2026-04-17
> **Library**: libovsdb test harness
> **Usage**: 1,900+ test harness usages across ovn-kubernetes
> **Purpose**: In-memory OVSDB server for testing controller-database interactions

---

## Overview

The **libovsdb test harness** provides an in-memory OVSDB server (NBDB/SBDB) for testing OVN-Kubernetes controllers without requiring a real OVN database.

**Why use the test harness?**
- **Fast**: In-memory database, no external processes
- **Isolated**: Each test gets fresh database state
- **Deterministic**: No race conditions from external database
- **Complete**: Full OVSDB protocol support (CRUD, transactions, notifications)

**Package**: `github.com/ovn-org/ovn-kubernetes/go-controller/pkg/testing/libovsdb`

---

## Quick Start

### Basic NBDB Test

```go
package mycontroller

import (
    "testing"

    . "github.com/onsi/ginkgo/v2"
    . "github.com/onsi/gomega"

    libovsdbclient "github.com/ovn-kubernetes/libovsdb/client"
    "github.com/ovn-org/ovn-kubernetes/go-controller/pkg/nbdb"
    libovsdbtest "github.com/ovn-org/ovn-kubernetes/go-controller/pkg/testing/libovsdb"
)

var _ = Describe("My Controller", func() {
    var (
        nbClient libovsdbclient.Client
        cleanup  *libovsdbtest.Context
    )

    BeforeEach(func() {
        // Setup: Create in-memory NBDB with initial data
        dbSetup := libovsdbtest.TestSetup{
            NBData: []libovsdbtest.TestData{
                &nbdb.LogicalSwitch{
                    Name: "node1",
                    UUID: "node1-uuid",
                },
            },
        }

        var err error
        nbClient, cleanup, err = libovsdbtest.NewNBTestHarness(dbSetup, nil)
        Expect(err).NotTo(HaveOccurred())
    })

    AfterEach(func() {
        cleanup.Cleanup()  // Important: Clean up server and client
    })

    It("should create a logical switch port", func() {
        // Test code using nbClient...
        lsp := &nbdb.LogicalSwitchPort{
            Name: "pod1",
            Addresses: []string{"0a:58:0a:80:02:05 10.128.2.5"},
        }

        err := libovsdbops.CreateOrUpdateLogicalSwitchPort(nbClient, lsp)
        Expect(err).NotTo(HaveOccurred())

        // Verify
        Eventually(func() bool {
            lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
            return lsp != nil
        }).Should(BeTrue())
    })
})
```

---

## Test Setup Structure

### TestSetup - Initial Database State

```go
type TestSetup struct {
    NBData  []TestData  // Initial NBDB data
    SBData  []TestData  // Initial SBDB data
    OVSData []TestData  // Initial OVS data
    IgnoreConstraints bool  // Skip constraint validation (advanced)
}

type TestData interface{}  // Any libovsdb model (*nbdb.*, *sbdb.*)
```

**Example**:
```go
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{
            UUID: "ls-uuid",
            Name: "node1",
        },
        &nbdb.LogicalRouter{
            UUID: "lr-uuid",
            Name: "ovn_cluster_router",
        },
    },
}
```

---

## Harness Creation Functions

### NewNBTestHarness - NBDB Only

```go
func NewNBTestHarness(
    setup TestSetup,
    testCtx *Context,  // Optional: pass nil for new context
) (libovsdbclient.Client, *Context, error)
```

**Usage**:
```go
nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(dbSetup, nil)
Expect(err).NotTo(HaveOccurred())
defer cleanup.Cleanup()
```

### NewNBSBTestHarness - NBDB + SBDB

```go
func NewNBSBTestHarness(
    setup TestSetup,
) (nbClient, sbClient libovsdbclient.Client, cleanup *Context, err error)
```

**Usage**:
```go
nbClient, sbClient, cleanup, err := libovsdbtest.NewNBSBTestHarness(dbSetup)
Expect(err).NotTo(HaveOccurred())
defer cleanup.Cleanup()

// Now you have both NBDB and SBDB clients
```

**When to use NBDB+SBDB**:
- Testing controller logic that reads from both databases
- Testing OVN northbound → southbound propagation
- Advanced integration tests

---

## Populating Initial Data

### Named UUIDs

Use named UUIDs (strings) to reference objects before they're created:

```go
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{
            UUID: "switch-uuid",   // Named UUID
            Name: "node1",
            Ports: []string{"port1-uuid", "port2-uuid"},  // References
        },
        &nbdb.LogicalSwitchPort{
            UUID: "port1-uuid",    // Will be linked to switch
            Name: "pod1",
        },
        &nbdb.LogicalSwitchPort{
            UUID: "port2-uuid",
            Name: "pod2",
        },
    },
}
```

**Named UUIDs** are replaced with real UUIDs when the harness starts.

### Real Example from Codebase

From `apbroute/external_controller_pod_test.go`:

```go
initialDB = libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{
            UUID: "node",
            Name: "node",
        },
        &nbdb.LogicalRouter{
            UUID: "GR_node-UUID",
            Name: "GR_node",
        },
    },
}
nbClient, _, nbsbCleanup, err = libovsdbtest.NewNBSBTestHarness(initialDB)
Expect(err).NotTo(HaveOccurred())
```

---

## Validating Database State

### Custom Matchers

The test harness provides Gomega matchers for OVSDB validation:

| Matcher | Use Case | UUID Handling |
|---------|----------|---------------|
| `HaveData(...expected)` | Exact match with named UUIDs | Replaces named UUIDs |
| `HaveDataIgnoringUUIDs(...expected)` | Ignore all UUIDs | Ignores UUIDs completely |
| `HaveDataExact(...expected)` | Exact match including UUIDs | UUIDs must match exactly |
| `HaveDataSubset(...expected)` | Subset match (allows extra data) | Ignores UUIDs |
| `HaveEmptyData()` | Database is empty | N/A |

### HaveDataIgnoringUUIDs - Most Common

```go
It("should create load balancer", func() {
    // Controller creates a load balancer...
    createService(...)

    // Verify with Eventually
    expectedLB := &nbdb.LoadBalancer{
        Name: "Service_default/foo_TCP",
        Protocol: nbdb.LoadBalancerProtocolTCP,
        Vips: map[string]string{
            "192.168.1.1:80": "10.128.0.2:8080,10.128.0.3:8080",
        },
    }

    Eventually(func() error {
        return libovsdbtest.HaveDataIgnoringUUIDs(expectedLB).Match(nbClient)
    }).Should(Succeed())
})
```

**Note**: `HaveDataIgnoringUUIDs` is preferred because:
- Controllers generate UUIDs dynamically (can't predict them)
- Focuses on business logic, not implementation details

### HaveData - With Named UUIDs

Use when you need to validate UUID references:

```go
expectedData := []libovsdbtest.TestData{
    &nbdb.LogicalSwitch{
        UUID: "switch-uuid",
        Name: "node1",
        Ports: []string{"port-uuid"},  // Reference
    },
    &nbdb.LogicalSwitchPort{
        UUID: "port-uuid",
        Name: "pod1",
    },
}

Expect(nbClient).To(libovsdbtest.HaveData(expectedData))
```

The matcher **automatically maps** named UUIDs (`"switch-uuid"`) to real UUIDs in the database.

### Direct Validation via libovsdbops

Alternative: Use `libovsdbops` helpers directly:

```go
Eventually(func() bool {
    lbs, err := libovsdbops.ListLoadBalancers(nbClient)
    if err != nil {
        return false
    }
    return len(lbs) == 1 && lbs[0].Name == "Service_default/foo_TCP"
}).Should(BeTrue())
```

**When to use**:
- Simple checks (count, existence)
- Custom validation logic
- Debugging (can add GinkgoWriter output)

---

## Common Patterns

### Pattern 1: Create → Verify

```go
It("should create logical switch port", func() {
    // 1. Execute controller action
    pod := &corev1.Pod{...}
    _, err := fakeClient.CoreV1().Pods("default").Create(context.TODO(), pod, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 2. Wait for controller to reconcile
    Eventually(func() bool {
        lsp, err := libovsdbops.GetLogicalSwitchPort(nbClient, "pod-name")
        return err == nil && lsp != nil
    }).Should(BeTrue())

    // 3. Validate final state
    lsp, err := libovsdbops.GetLogicalSwitchPort(nbClient, "pod-name")
    Expect(err).NotTo(HaveOccurred())
    Expect(lsp.Addresses).To(HaveLen(1))
    Expect(lsp.Addresses[0]).To(ContainSubstring("10.128."))
})
```

### Pattern 2: Update → Verify

```go
It("should update load balancer when service changes", func() {
    // 1. Create initial service
    createService("test-svc", 80)

    Eventually(func() int {
        lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
        return len(lbs)
    }).Should(Equal(1))

    // 2. Update service - add port
    service.Spec.Ports = append(service.Spec.Ports, corev1.ServicePort{Port: 443})
    _, err := fakeClient.CoreV1().Services("default").Update(context.TODO(), service, metav1.UpdateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 3. Verify load balancer updated
    Eventually(func() int {
        lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/test-svc_TCP")
        if lb == nil {
            return 0
        }
        return len(lb.Vips)
    }).Should(Equal(2))
})
```

### Pattern 3: Delete → Verify Cleanup

```go
It("should clean up NBDB resources when pod is deleted", func() {
    // 1. Create pod
    createPod("test-pod")

    Eventually(func() bool {
        lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "test-pod")
        return lsp != nil
    }).Should(BeTrue())

    // 2. Delete pod
    err := fakeClient.CoreV1().Pods("default").Delete(context.TODO(), "test-pod", metav1.DeleteOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 3. Verify LSP removed
    Eventually(func() bool {
        lsp, err := libovsdbops.GetLogicalSwitchPort(nbClient, "test-pod")
        return err != nil || lsp == nil
    }).Should(BeTrue())
})
```

### Pattern 4: Repair-On-Startup Validation

Test controllers that repair state on startup:

```go
It("should repair stale NBDB state on startup", func() {
    // 1. Create stale state directly in NBDB
    staleLSP := &nbdb.LogicalSwitchPort{
        Name: "stale-pod",
        UUID: "stale-uuid",
    }
    ops, _ := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, staleLSP)
    _, err := libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // 2. Start controller (should clean up stale resources)
    controller := NewController(fakeClient, nbClient)
    err = controller.Start()
    Expect(err).NotTo(HaveOccurred())

    // 3. Verify stale resources removed
    Eventually(func() bool {
        lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "stale-pod")
        return lsp == nil
    }).Should(BeTrue())
})
```

---

## Advanced Usage

### Adding Data After Harness Creation

Use `CreateTestData()` to add data after the harness is started:

```go
It("should handle new logical switch", func() {
    // Harness already started in BeforeEach

    // Add new data mid-test
    newSwitch := &nbdb.LogicalSwitch{
        UUID: "new-switch-uuid",
        Name: "new-switch",
    }

    err := cleanup.NBServer.CreateTestData([]libovsdbtest.TestData{newSwitch})
    Expect(err).NotTo(HaveOccurred())

    // Controller should detect and process new switch...
})
```

**When to use**:
- Simulating external changes (e.g., another controller's actions)
- Testing watch/event handling
- Mid-test state injection

### Ignoring Constraints

For testing error handling or invalid states:

```go
dbSetup := libovsdbtest.TestSetup{
    IgnoreConstraints: true,  // Allow duplicate indexes, etc.
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{Name: "duplicate"},
        &nbdb.LogicalSwitch{Name: "duplicate"},  // Normally forbidden!
    },
}
```

**⚠️ Use sparingly**: Only for testing edge cases.

### Shared Test Context

Share a test context across multiple harnesses:

```go
BeforeEach(func() {
    testCtx := libovsdbtest.newContext()

    nbClient, _, err := libovsdbtest.NewNBTestHarness(dbSetup, testCtx)
    Expect(err).NotTo(HaveOccurred())

    sbClient, _, err := libovsdbtest.NewSBTestHarness(dbSetup, testCtx)
    Expect(err).NotTo(HaveOccurred())

    // Single cleanup cleans both
})

AfterEach(func() {
    testCtx.Cleanup()
})
```

---

## NBDB vs SBDB Testing

### When to Use NBDB Only

Most controller tests use **NBDB only** because:
- Zone controllers interact with NBDB
- Cluster Manager controllers use K8s API + annotations (not OVSDB)
- Node controllers interact with kernel (not OVSDB)

**Controllers that use NBDB**:
- Services Controller (creates `Load_Balancer`)
- Network Policy Controller (creates `ACL`, `Address_Set`)
- EgressIP Zone Controller (creates `NAT`, `Logical_Router_Policy`)
- All other zone controllers

### When to Use NBDB + SBDB

Use **both databases** when testing:
- Southbound propagation (NBDB → SBDB)
- Port binding logic
- Chassis/node-level interactions
- Integration between multiple controllers

**Example**:
```go
nbClient, sbClient, cleanup, err := libovsdbtest.NewNBSBTestHarness(dbSetup)
Expect(err).NotTo(HaveOccurred())
defer cleanup.Cleanup()

// Test that NBDB LSP creates SBDB Port_Binding
createLogicalSwitchPort(nbClient, "pod1")

Eventually(func() bool {
    pb, _ := getSBPortBinding(sbClient, "pod1")
    return pb != nil
}).Should(BeTrue())
```

---

## Real Examples from Codebase

### Example 1: Services Controller Test

From `go-controller/pkg/ovn/controller/services/services_controller_test.go`:

```go
func newControllerWithDBSetupForNetwork(
    dbSetup libovsdbtest.TestSetup,
    netInfo util.NetInfo,
    nadNamespace string,
) (*serviceController, error) {
    // Create NBDB harness
    nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(dbSetup, nil)
    if err != nil {
        return nil, err
    }

    // Configure features
    config.OVNKubernetesFeature.EnableInterconnect = true

    // Create fake K8s client
    client := util.GetOVNClientset().GetOVNKubeControllerClientset()

    // Create controller
    controller, err := NewController(
        client.KubeClient,
        nbClient,
        factoryMock.ServiceCoreInformer(),
        factoryMock.EndpointSliceCoreInformer(),
        factoryMock.NodeCoreInformer(),
        networkmanager.Default().Interface(),
        recorder,
        netInfo,
    )

    return &serviceController{
        Controller: controller,
        libovsdbCleanup: cleanup,
    }, nil
}

// Usage in test:
It("creates ClusterIP service", func() {
    controller, err := newControllerWithDBSetupForNetwork(
        libovsdbtest.TestSetup{NBData: initialDb},
        netInfo,
        ns,
    )
    Expect(err).NotTo(HaveOccurred())
    defer controller.close()

    // Test logic...
})
```

### Example 2: EgressFirewall Controller Test

From `go-controller/pkg/ovn/controller/egressfirewall/egress_firewall_test.go`:

```go
var (
    initialDB   libovsdbtest.TestSetup
    nbClient    libovsdbclient.Client
    nbsbCleanup *libovsdbtest.Context
)

BeforeEach(func() {
    // Setup NBDB+SBDB harness
    nbClient, _, nbsbCleanup, err = libovsdbtest.NewNBSBTestHarness(initialDB)
    Expect(err).NotTo(HaveOccurred())

    // Create controller
    efController, err = NewEFController(
        "test",
        "global",
        kubeInterface,
        nbClient,
        iFactory.NamespaceInformer().Lister(),
        iFactory.NodeCoreInformer(),
        iFactory.EgressFirewallInformer(),
        networkManager,
        nil,
        nil,
    )
    Expect(err).NotTo(HaveOccurred())
})

AfterEach(func() {
    nbsbCleanup.Cleanup()
})
```

### Example 3: APB Route Controller Test

From `go-controller/pkg/ovn/controller/apbroute/external_controller_pod_test.go`:

```go
BeforeEach(func() {
    Expect(config.PrepareTestConfig()).To(Succeed())
    config.OVNKubernetesFeature.EnableMultiExternalGateway = true

    // Define initial NBDB state
    initialDB = libovsdbtest.TestSetup{
        NBData: []libovsdbtest.TestData{
            &nbdb.LogicalSwitch{
                UUID: "node",
                Name: "node",
            },
            &nbdb.LogicalRouter{
                UUID: "GR_node-UUID",
                Name: "GR_node",
            },
        },
    }

    nbClient, _, nbsbCleanup, err = libovsdbtest.NewNBSBTestHarness(initialDB)
    Expect(err).NotTo(HaveOccurred())
    stopChan = make(chan struct{})
})

It("processes pod gateway with multiple matching policies", func() {
    // Controller creates Logical_Router_Policy entries
    createPod(pod1)

    // Validate with custom validation function
    Eventually(func() int {
        lrps, _ := listLogicalRouterPolicies(nbClient, "GR_node")
        return len(lrps)
    }).Should(Equal(2))
})
```

---

## Troubleshooting

### Issue: Test Hangs on Cleanup

**Symptom**: Test never completes, hangs in `AfterEach`

**Cause**: Forgot to call `cleanup.Cleanup()`

**Fix**:
```go
AfterEach(func() {
    cleanup.Cleanup()  // Don't forget!
})
```

### Issue: "Context canceled" Errors

**Symptom**: Random "context canceled" errors

**Cause**: Client or server stopped prematurely

**Fix**: Ensure cleanup happens in correct order:
```go
AfterEach(func() {
    // Stop controller first
    controller.Stop()

    // Then cleanup harness
    cleanup.Cleanup()
})
```

### Issue: UUID Mismatches in Validation

**Symptom**: `HaveData()` fails with UUID differences

**Fix**: Use `HaveDataIgnoringUUIDs()` instead:
```go
// ❌ Bad: UUIDs won't match
Expect(nbClient).To(libovsdbtest.HaveData(&nbdb.LogicalSwitch{
    UUID: "unknown-uuid",  // Can't predict this!
    Name: "node1",
}))

// ✅ Good: Ignore UUIDs
Expect(nbClient).To(libovsdbtest.HaveDataIgnoringUUIDs(&nbdb.LogicalSwitch{
    Name: "node1",
}))
```

### Issue: Constraint Violations

**Symptom**: `failed to insert test data: constraint violation`

**Cause**: Initial data violates OVSDB schema (e.g., duplicate keys)

**Fix**: Check your `NBData` for duplicates or invalid references

### Debugging Tips

1. **Dump NBDB state**:
```go
It("test", func() {
    // ... test code ...

    // Dump current NBDB state for debugging
    if testing.Verbose() {
        dumpNBDB(nbClient)
    }
})

func dumpNBDB(nbClient libovsdbclient.Client) {
    lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
    for _, lb := range lbs {
        fmt.Fprintf(GinkgoWriter, "LB: %s, VIPs: %v\n", lb.Name, lb.Vips)
    }

    lsps, _ := libovsdbops.ListLogicalSwitchPorts(nbClient)
    for _, lsp := range lsps {
        fmt.Fprintf(GinkgoWriter, "LSP: %s, Addresses: %v\n", lsp.Name, lsp.Addresses)
    }
}
```

2. **Use Eventually with verbose errors**:
```go
Eventually(func(g Gomega) {
    lbs, err := libovsdbops.ListLoadBalancers(nbClient)
    g.Expect(err).NotTo(HaveOccurred())
    g.Expect(lbs).To(HaveLen(1), "Expected 1 load balancer, found %d", len(lbs))
    g.Expect(lbs[0].Name).To(Equal("expected-name"))
}).Should(Succeed())
```

---

## Best Practices

### 1. Always Clean Up

```go
// ✅ Good
AfterEach(func() {
    cleanup.Cleanup()
})

// ❌ Bad: Memory leaks, port conflicts
```

### 2. Use Eventually for Async Operations

```go
// ✅ Good: Wait for controller to reconcile
Eventually(func() bool {
    lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
    return lsp != nil
}).Should(BeTrue())

// ❌ Bad: Race condition
lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
Expect(lsp).NotTo(BeNil())
```

### 3. Minimize Initial Data

```go
// ✅ Good: Only what's needed
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{Name: "node1"},
    },
}

// ❌ Bad: Excessive setup data makes tests hard to understand
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        // 50 objects...
    },
}
```

### 4. Test One Thing Per It Block

```go
// ✅ Good
It("should create load balancer", func() { /* test creation */ })
It("should update load balancer", func() { /* test update */ })
It("should delete load balancer", func() { /* test deletion */ })

// ❌ Bad: Multiple concerns in one test
It("should handle load balancer lifecycle", func() {
    // create, update, delete all in one test - hard to debug
})
```

### 5. Use Named UUIDs for Readability

```go
// ✅ Good: Readable UUIDs
&nbdb.LogicalSwitch{
    UUID: "node1-switch",
    Ports: []string{"pod1-port", "pod2-port"},
}

// ❌ Bad: Meaningless UUIDs
&nbdb.LogicalSwitch{
    UUID: "abc123",
    Ports: []string{"def456", "ghi789"},
}
```

---

## Summary

| Aspect | Recommendation |
|--------|----------------|
| **Harness Type** | Use `NewNBTestHarness` for most tests |
| **Validation** | Use `HaveDataIgnoringUUIDs` for final state validation |
| **Timing** | Use `Eventually` for async controller operations |
| **Cleanup** | Always call `cleanup.Cleanup()` in `AfterEach` |
| **Initial Data** | Keep minimal, use named UUIDs |
| **Debugging** | Use `GinkgoWriter` and `dumpNBDB()` helpers |

---

## See Also

- [Ginkgo/Gomega Patterns](ginkgo-gomega.md) - BDD testing framework
- [Mocking Patterns](mocking.md) - Kubernetes fake clients
- [libovsdb Documentation](https://github.com/ovn-org/libovsdb) - Upstream library
- [NBDB Schema](https://www.ovn.org/support/dist-docs/ovn-nb.5.html) - OVN Northbound schema
- [SBDB Schema](https://www.ovn.org/support/dist-docs/ovn-sb.5.html) - OVN Southbound schema

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial OVSDB test harness documentation (Phase 3, Week 13) |
