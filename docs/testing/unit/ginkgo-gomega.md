---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Ginkgo/Gomega Testing Patterns

> **Last Updated**: 2026-04-17
> **Framework**: Ginkgo v2 + Gomega
> **Usage**: 125+ test suites across ovn-kubernetes
> **Purpose**: BDD-style unit testing with expressive assertions

---

## Overview

OVN-Kubernetes uses **Ginkgo** (BDD testing framework) and **Gomega** (matcher/assertion library) for all unit and integration tests.

**Why Ginkgo/Gomega?**
- **BDD Style**: Tests read like specifications ("Describe → Context → It")
- **Expressive Matchers**: Rich assertion library (Eventually, HaveLen, ContainElement, etc.)
- **Async Testing**: Built-in Eventually/Consistently for polling assertions
- **Parallel Execution**: Tests can run concurrently
- **Rich Output**: Detailed failure messages with context

**External Documentation**:
- [Ginkgo Documentation](https://onsi.github.io/ginkgo/)
- [Gomega Matchers](https://onsi.github.io/gomega/#provided-matchers)

---

## Basic Test Structure

### Ginkgo Test Suite

Every test package has a suite setup file `*_suite_test.go`:

```go
package services

import (
    "testing"

    . "github.com/onsi/ginkgo/v2"
    . "github.com/onsi/gomega"
)

func TestServices(t *testing.M) {
    RegisterFailHandler(Fail)
    RunSpecs(t, "Services Controller Suite")
}
```

**Key Components**:
- `RegisterFailHandler(Fail)` - Connects Ginkgo to Go's testing framework
- `RunSpecs(t, "Suite Name")` - Runs all specs in the package
- Dot imports (`. "github.com/onsi/ginkgo/v2"`) - Makes Ginkgo/Gomega functions available without prefix

---

## Test Organization

### Describe, Context, It

```go
var _ = Describe("Services Controller", func() {
    var (
        controller *Controller
        fakeClient *fake.Clientset
        nbClient   libovsdbclient.Client
    )

    BeforeEach(func() {
        // Setup before each test
        fakeClient = fake.NewSimpleClientset()
        nbClient, _ = setupNBDB()
        controller = NewController(fakeClient, nbClient)
    })

    AfterEach(func() {
        // Cleanup after each test
        nbClient.Close()
    })

    Context("when creating a ClusterIP service", func() {
        It("should create a load balancer in NBDB", func() {
            service := &corev1.Service{
                ObjectMeta: metav1.ObjectMeta{Name: "test-svc", Namespace: "default"},
                Spec: corev1.ServiceSpec{
                    Type: corev1.ServiceTypeClusterIP,
                    Ports: []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP}},
                },
            }

            _, err := fakeClient.CoreV1().Services("default").Create(
                context.TODO(), service, metav1.CreateOptions{})
            Expect(err).NotTo(HaveOccurred())

            Eventually(func() bool {
                lbs, _ := listLoadBalancers(nbClient)
                return len(lbs) == 1
            }).Should(BeTrue())
        })

        It("should add VIPs to the load balancer", func() {
            // Another test...
        })
    })

    Context("when deleting a service", func() {
        It("should remove the load balancer from NBDB", func() {
            // Test deletion...
        })
    })
})
```

**Structure**:
- **Describe** - Top-level grouping (usually per controller or component)
- **Context** - Scenarios or conditions ("when X happens", "with Y configuration")
- **It** - Individual test case (should be a complete sentence)

**Best Practice**: Nest Describe/Context to create readable test hierarchies.

---

## Setup and Teardown

### BeforeEach / AfterEach

Runs before/after **every** `It` block:

```go
var _ = Describe("EgressIP Controller", func() {
    var (
        controller *EgressIPController
        cleanup    func()
    )

    BeforeEach(func() {
        // Runs before EACH test
        config.OVNKubernetesFeature.EnableEgressIP = true
        nbClient, cleanup, _ := libovsdbtest.NewNBTestHarness(dbSetup, nil)
        controller = NewEgressIPController(nbClient)
    })

    AfterEach(func() {
        // Runs after EACH test
        cleanup.Cleanup()
        config.OVNKubernetesFeature.EnableEgressIP = false
    })

    It("test 1", func() { /* uses fresh controller */ })
    It("test 2", func() { /* uses another fresh controller */ })
})
```

### BeforeSuite / AfterSuite

Runs **once** before/after the entire test suite:

```go
var _ = BeforeSuite(func() {
    // Expensive setup that can be shared across tests
    initializeTestDatabase()
    loadTestFixtures()
})

var _ = AfterSuite(func() {
    // Final cleanup
    teardownTestDatabase()
})
```

**When to use**:
- `BeforeEach/AfterEach` - Most tests (ensures isolation)
- `BeforeSuite/AfterSuite` - Expensive shared setup (use sparingly)

---

## Gomega Matchers

### Basic Matchers

```go
// Equality
Expect(pod.Name).To(Equal("test-pod"))
Expect(count).To(BeNumerically("==", 5))

// Nil/Error checking
Expect(err).NotTo(HaveOccurred())
Expect(ptr).To(BeNil())

// Boolean
Expect(isReady).To(BeTrue())
Expect(isDeleted).To(BeFalse())

// Strings
Expect(message).To(ContainSubstring("error"))
Expect(name).To(HavePrefix("pod-"))
Expect(path).To(HaveSuffix(".yaml"))

// Collections
Expect(items).To(HaveLen(3))
Expect(list).To(BeEmpty())
Expect(slice).To(ContainElement("foo"))
Expect(slice).To(ConsistOf("a", "b", "c"))  // Exact match, any order
```

### Real Example from Codebase

```go
// From services_controller_test.go
Expect(err).NotTo(HaveOccurred())
Expect(lbs).To(HaveLen(1))
Expect(lbs[0].Name).To(Equal("Service_default/foo_TCP_default"))
Expect(lbs[0].ExternalIDs).To(HaveKeyWithValue("k8s.ovn.org/owner", "default/foo"))
```

### Numeric Matchers

```go
Expect(count).To(BeNumerically(">", 0))
Expect(value).To(BeNumerically(">=", 10))
Expect(delta).To(BeNumerically("~", 100, 5))  // Within 5 of 100

// Ranges
Expect(age).To(BeNumerically(">=", 18))
Expect(age).To(BeNumerically("<", 65))
```

### Collection Matchers

```go
// Slices/Arrays
Expect(items).To(ContainElements("a", "b"))  // Subset
Expect(items).To(ConsistOf("a", "b", "c"))   // Exact match
Expect(sorted).To(BeSorted())

// Maps
Expect(labels).To(HaveKey("app"))
Expect(labels).To(HaveKeyWithValue("app", "nginx"))

// Nested matching
Expect(pods).To(ContainElement(HaveField("Name", "pod-1")))
```

---

## Async Testing with Eventually

### Eventually - Polling Until Success

Use `Eventually` for operations that take time (e.g., reconciliation loops):

```go
Eventually(func() bool {
    lbs, _ := listLoadBalancers(nbClient)
    return len(lbs) == 1
}).Should(BeTrue())
```

**How it works**:
- Calls function repeatedly until it returns expected value
- Default timeout: 1 second
- Default poll interval: 10ms

### Custom Timeout and Interval

```go
Eventually(func() bool {
    pod, _ := client.Get(context.TODO(), "test-pod", metav1.GetOptions{})
    return pod != nil && pod.Status.Phase == corev1.PodRunning
}, "5s", "100ms").Should(BeTrue())
//   ^^^    ^^^^
//  timeout interval
```

### Eventually with Gomega Matchers

```go
// Simple value
Eventually(func() int {
    return len(controller.queue.items)
}).Should(Equal(0))

// Complex matcher
Eventually(func() *corev1.Pod {
    pod, _ := client.Get(context.TODO(), "test-pod", metav1.GetOptions{})
    return pod
}).Should(And(
    Not(BeNil()),
    HaveField("Status.Phase", corev1.PodRunning),
))
```

### Real Example from Codebase

```go
// From egressip_controller_test.go
Eventually(getEgressIPAllocatorSizeSafely).Should(Equal(2))
Eventually(isEgressAssignableNode(node1.Name)).Should(BeTrue())
Eventually(getEgressIPStatusLen(egressIPName)).Should(Equal(1))
```

---

## Consistently - Ensuring Stability

Use `Consistently` to verify something **remains** true:

```go
// Verify status doesn't change for 2 seconds
Consistently(func() int {
    return len(controller.cache)
}, "2s", "100ms").Should(Equal(5))
```

**Use Cases**:
- Ensure state doesn't regress
- Verify no spurious reconciliations
- Check idempotency

**Example**:
```go
// Create resource
_, err := client.Create(context.TODO(), pod, metav1.CreateOptions{})
Expect(err).NotTo(HaveOccurred())

// Verify it stabilizes at count=1 (doesn't get created twice)
Consistently(func() int {
    pods, _ := client.List(context.TODO(), metav1.ListOptions{})
    return len(pods.Items)
}, "1s", "100ms").Should(Equal(1))
```

---

## Table-Driven Tests

### DescribeTable and Entry

For testing multiple scenarios with same logic:

```go
DescribeTable("reconciles pod gateway in different states",
    func(isTerminating bool, expectedLRPCount int) {
        pod := newPod("gw-pod", "default", "192.168.1.1", nil)
        if isTerminating {
            now := metav1.Now()
            pod.DeletionTimestamp = &now
        } else {
            pod.Status.Conditions = []corev1.PodCondition{
                {Type: corev1.PodReady, Status: corev1.ConditionFalse},
            }
        }

        _, err := client.Create(context.TODO(), pod, metav1.CreateOptions{})
        Expect(err).NotTo(HaveOccurred())

        Eventually(func() int {
            lrps, _ := listLogicalRouterPolicies(nbClient)
            return len(lrps)
        }).Should(Equal(expectedLRPCount))
    },
    Entry("Gateway pod in terminating state", true, 0),
    Entry("Gateway pod in not ready state", false, 1),
)
```

**Benefits**:
- DRY (Don't Repeat Yourself)
- Easy to add new test cases
- Clear parameter-to-outcome mapping

---

## Focus and Skip

### Running Specific Tests

```go
// Focus on this test only (FDescribe, FContext, FIt)
FIt("should create load balancer", func() {
    // Only this test runs
})

// Skip tests (XDescribe, XContext, XIt)
XIt("flaky test", func() {
    // This test is skipped
})

// Pending test (no function body)
PIt("should handle edge case")
```

**Command Line**:
```bash
# Run tests matching pattern
go test -v -ginkgo.focus="EgressIP"

# Skip tests matching pattern
go test -v -ginkgo.skip="slow"
```

**⚠️ Warning**: Don't commit focused tests (`FIt`, `FDescribe`) to main branch!

---

## Best Practices

### 1. Descriptive Test Names

```go
// ✅ Good: Complete sentence, clear intent
It("should create a load balancer when service is created", func() { ... })

// ❌ Bad: Unclear, abbreviations
It("test LB create", func() { ... })
```

### 2. Use Specific Matchers

```go
// ✅ Good: Specific matcher gives better error messages
Expect(pods).To(HaveLen(3))

// ❌ Bad: Generic boolean check
Expect(len(pods) == 3).To(BeTrue())
// Error: "Expected <bool>: false to be true"
//  vs.
// "Expected <[]Pod> with length 2 to have length 3"
```

### 3. Eventually for Async Operations

```go
// ✅ Good: Eventually handles timing
Eventually(func() int {
    return controller.queue.Len()
}).Should(Equal(0))

// ❌ Bad: Race conditions, flaky
time.Sleep(100 * time.Millisecond)
Expect(controller.queue.Len()).To(Equal(0))
```

### 4. Test Isolation

```go
// ✅ Good: Each test has fresh state
BeforeEach(func() {
    controller = NewController()
})

// ❌ Bad: Tests share state, order-dependent
var controller *Controller  // Created once

It("test 1", func() {
    controller.Add(...)  // Affects next test!
})
```

### 5. Avoid Test Logic

```go
// ✅ Good: Simple, direct assertions
Expect(pod.Status.Phase).To(Equal(corev1.PodRunning))

// ❌ Bad: Complex logic in tests
if pod.Spec.Containers[0].Name == "nginx" {
    Expect(pod.Status.Phase).To(Equal(corev1.PodRunning))
} else {
    Expect(pod.Status.Phase).To(Equal(corev1.PodPending))
}
```

---

## Common Patterns in OVN-Kubernetes

### Pattern 1: Testing Controller Reconciliation

```go
It("should reconcile pod creation", func() {
    pod := &corev1.Pod{
        ObjectMeta: metav1.ObjectMeta{Name: "test-pod", Namespace: "default"},
        Spec: corev1.PodSpec{
            Containers: []corev1.Container{{Name: "app", Image: "nginx"}},
        },
    }

    // Create resource
    _, err := fakeClient.CoreV1().Pods("default").Create(
        context.TODO(), pod, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Wait for controller to reconcile
    Eventually(func() bool {
        lsp, err := libovsdbops.GetLogicalSwitchPort(nbClient, "test-pod")
        return err == nil && lsp != nil
    }).Should(BeTrue())

    // Verify final state
    lsp, err := libovsdbops.GetLogicalSwitchPort(nbClient, "test-pod")
    Expect(err).NotTo(HaveOccurred())
    Expect(lsp.Addresses).To(HaveLen(1))
})
```

### Pattern 2: Testing Error Handling

```go
It("should handle invalid configuration gracefully", func() {
    invalidService := &corev1.Service{
        Spec: corev1.ServiceSpec{
            Type: corev1.ServiceTypeLoadBalancer,
            Ports: []corev1.ServicePort{}, // Empty ports - invalid!
        },
    }

    _, err := fakeClient.CoreV1().Services("default").Create(
        context.TODO(), invalidService, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Verify no load balancer created
    Consistently(func() int {
        lbs, _ := listLoadBalancers(nbClient)
        return len(lbs)
    }, "1s").Should(Equal(0))
})
```

### Pattern 3: Testing Update Operations

```go
It("should update load balancer when service ports change", func() {
    // Create initial service
    service := newService("test-svc", "default", corev1.ServiceTypeClusterIP,
        []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP}})
    _, err := fakeClient.CoreV1().Services("default").Create(
        context.TODO(), service, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    Eventually(func() bool {
        lb, _ := getLoadBalancer(nbClient, "test-svc")
        return lb != nil && len(lb.Vips) == 1
    }).Should(BeTrue())

    // Update service - add port
    service.Spec.Ports = append(service.Spec.Ports,
        corev1.ServicePort{Port: 443, Protocol: corev1.ProtocolTCP})
    _, err = fakeClient.CoreV1().Services("default").Update(
        context.TODO(), service, metav1.UpdateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Verify load balancer updated
    Eventually(func() int {
        lb, _ := getLoadBalancer(nbClient, "test-svc")
        if lb == nil {
            return 0
        }
        return len(lb.Vips)
    }).Should(Equal(2))
})
```

---

## Advanced Techniques

### Custom Matchers

Create reusable matchers for domain-specific assertions:

```go
func HaveLoadBalancerWithVIP(vip string) types.GomegaMatcher {
    return WithTransform(func(lbs []*nbdb.LoadBalancer) bool {
        for _, lb := range lbs {
            for _, v := range lb.Vips {
                if strings.Contains(v, vip) {
                    return true
                }
            }
        }
        return false
    }, BeTrue())
}

// Usage:
Expect(loadBalancers).To(HaveLoadBalancerWithVIP("192.168.1.1:80"))
```

### Combining Matchers

```go
// And
Expect(pod).To(And(
    Not(BeNil()),
    HaveField("Name", "test-pod"),
    HaveField("Status.Phase", corev1.PodRunning),
))

// Or
Expect(status).To(Or(
    Equal("Ready"),
    Equal("Pending"),
))
```

### Async With Context

```go
Eventually(func(g Gomega) {
    pod, err := client.Get(context.TODO(), "test-pod", metav1.GetOptions{})
    g.Expect(err).NotTo(HaveOccurred())
    g.Expect(pod.Status.Phase).To(Equal(corev1.PodRunning))
}).Should(Succeed())
```

---

## Debugging Failed Tests

### Verbose Output

```bash
# Show Ginkgo progress
go test -v -ginkgo.v

# Show full trace
go test -v -ginkgo.trace
```

### Using GinkgoWriter

```go
It("should process pod", func() {
    fmt.Fprintf(GinkgoWriter, "Pod name: %s\n", pod.Name)
    fmt.Fprintf(GinkgoWriter, "Expected IPs: %v\n", expectedIPs)

    // Test assertions...
})
```

**Note**: `GinkgoWriter` only outputs on test failure, keeping successful test output clean.

### DumpState Helper

```go
func dumpNBDB(nbClient libovsdbclient.Client) {
    lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
    for _, lb := range lbs {
        fmt.Fprintf(GinkgoWriter, "LB: %s, VIPs: %v\n", lb.Name, lb.Vips)
    }
}

It("should create load balancer", func() {
    // ... test code ...

    if testing.Verbose() {
        dumpNBDB(nbClient)
    }
})
```

---

## Testing Anti-Patterns

### ❌ Don't: Sleep Instead of Eventually

```go
// Bad
_, err := client.Create(...)
time.Sleep(1 * time.Second)
lbs, _ := listLoadBalancers(nbClient)
Expect(lbs).To(HaveLen(1))
```

**Problem**: Flaky tests, wastes time

**Fix**: Use `Eventually`

### ❌ Don't: Brittle Assertions

```go
// Bad - assumes specific ordering
Expect(pods[0].Name).To(Equal("pod-1"))
```

**Fix**: Use `ContainElement` or sort before asserting

### ❌ Don't: Generic Error Messages

```go
// Bad
Expect(len(items) > 0).To(BeTrue())  // "Expected false to be true"
```

**Fix**: Use specific matchers
```go
Expect(items).NotTo(BeEmpty())  // "Expected [] not to be empty"
```

### ❌ Don't: Shared Mutable State

```go
// Bad
var globalPod *corev1.Pod

It("test 1", func() {
    globalPod.Name = "foo"  // Affects other tests!
})
```

**Fix**: Use `BeforeEach` for fresh state

---

## Examples from Codebase

### Example 1: Services Controller Test

From `go-controller/pkg/ovn/controller/services/services_controller_test.go`:

```go
It("creates a ClusterIP service", func() {
    service := &corev1.Service{
        ObjectMeta: metav1.ObjectMeta{
            Name:      serviceName,
            Namespace: ns,
        },
        Spec: corev1.ServiceSpec{
            Type:      corev1.ServiceTypeClusterIP,
            ClusterIP: serviceClusterIP,
            Selector:  map[string]string{"app": "test"},
            Ports: []corev1.ServicePort{{
                Port:       servicePort,
                Protocol:   corev1.ProtocolTCP,
                TargetPort: intstr.FromInt(8080),
            }},
        },
    }

    _, err := fakeClient.CoreV1().Services(ns).Create(
        context.TODO(), service, metav1.CreateOptions{})
    gomega.Expect(err).NotTo(gomega.HaveOccurred())

    gomega.Eventually(func() ([]*nbdb.LoadBalancer, error) {
        return libovsdbops.ListLoadBalancers(nbClient)
    }).Should(gomega.HaveLen(1))

    lbs, err := libovsdbops.ListLoadBalancers(nbClient)
    gomega.Expect(err).NotTo(gomega.HaveOccurred())
    gomega.Expect(lbs[0].Name).To(gomega.Equal(
        fmt.Sprintf("Service_%s/%s_TCP_default", ns, serviceName)))
})
```

### Example 2: EgressIP Controller Test

From `go-controller/pkg/clustermanager/egressip_controller_test.go`:

```go
It("assigns EgressIP to eligible node", func() {
    egressIP := "192.168.126.25"
    node := corev1.Node{
        ObjectMeta: metav1.ObjectMeta{
            Name: "node1",
            Labels: map[string]string{
                "k8s.ovn.org/egress-assignable": "",
            },
        },
    }

    _, err := fakeClient.CoreV1().Nodes().Create(
        context.TODO(), &node, metav1.CreateOptions{})
    gomega.Expect(err).NotTo(gomega.HaveOccurred())

    egressIPObj := &egressipv1.EgressIP{
        ObjectMeta: metav1.ObjectMeta{Name: "eip1"},
        Spec: egressipv1.EgressIPSpec{
            EgressIPs: []string{egressIP},
        },
    }

    _, err = fakeClient.EgressIPClient.K8sV1().EgressIPs().Create(
        context.TODO(), egressIPObj, metav1.CreateOptions{})
    gomega.Expect(err).NotTo(gomega.HaveOccurred())

    gomega.Eventually(getEgressIPStatusLen("eip1")).Should(gomega.Equal(1))
    egressIPs, nodes := getEgressIPStatus("eip1")
    gomega.Expect(nodes[0]).To(gomega.Equal("node1"))
    gomega.Expect(egressIPs[0]).To(gomega.Equal(egressIP))
})
```

---

## Quick Reference

### Common Matchers

| Matcher | Usage | Description |
|---------|-------|-------------|
| `Equal(x)` | `Expect(a).To(Equal(b))` | Deep equality |
| `BeNil()` | `Expect(ptr).To(BeNil())` | Nil check |
| `HaveOccurred()` | `Expect(err).NotTo(HaveOccurred())` | Error check |
| `BeTrue()` | `Expect(flag).To(BeTrue())` | Boolean true |
| `HaveLen(n)` | `Expect(slice).To(HaveLen(3))` | Length check |
| `ContainElement(x)` | `Expect(slice).To(ContainElement("foo"))` | Contains item |
| `HaveKey(k)` | `Expect(map).To(HaveKey("key"))` | Map has key |

### Async Assertions

| Function | Usage | Timeout | Interval |
|----------|-------|---------|----------|
| `Eventually` | `Eventually(fn).Should(matcher)` | 1s | 10ms |
| `Eventually` | `Eventually(fn, "5s").Should(matcher)` | 5s | 10ms |
| `Eventually` | `Eventually(fn, "5s", "100ms").Should(matcher)` | 5s | 100ms |
| `Consistently` | `Consistently(fn, "2s").Should(matcher)` | 2s | 10ms |

---

## See Also

- [OVSDB Test Harness](ovsdb-harness.md) - libovsdb testing patterns
- [Table-Driven Tests](table-driven-tests.md) - DescribeTable/Entry patterns
- [Mocking Patterns](mocking.md) - Fakes and mocks
- [Ginkgo Documentation](https://onsi.github.io/ginkgo/) - Official Ginkgo docs
- [Gomega Matchers](https://onsi.github.io/gomega/#provided-matchers) - Complete matcher list

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial Ginkgo/Gomega patterns documentation (Phase 3, Week 13) |
