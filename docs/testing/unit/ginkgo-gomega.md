---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Ginkgo/Gomega Testing Patterns

> **Framework**: Ginkgo v2 + Gomega (versions pinned in `go-controller/go.mod`)
> **Purpose**: BDD-style unit testing with expressive assertions

---

## Overview

Many test packages under `go-controller/` use **Ginkgo** (BDD testing framework) together with **Gomega** (matcher/assertion library). Other packages use plain Go tests (`func TestXxx(t *testing.T)`, often table-driven with `t.Run`), with Gomega through `gomega.NewWithT(t)` or with testify assertions. Follow the style of the package you are changing.

**Why Ginkgo/Gomega?**
- **BDD Style**: Tests read like specifications ("Describe → Context → It")
- **Expressive Matchers**: Rich assertion library (Eventually, HaveLen, ContainElement, etc.)
- **Async Testing**: Built-in Eventually/Consistently for polling assertions
- **Rich Output**: Detailed failure messages with context

**External Documentation**:
- [Ginkgo Documentation](https://onsi.github.io/ginkgo/)
- [Gomega Matchers](https://onsi.github.io/gomega/#provided-matchers)

Both import styles exist in the repository: dot imports (`Describe`, `Expect`) and named imports (`ginkgo.Describe`, `gomega.Expect`). The snippets on this page use whichever style the quoted file uses; generic snippets use dot imports for brevity.

---

## Running the Tests

From `go-controller/`:

```bash
# All unit tests (runs hack/test-go.sh, in a container when podman or docker is available)
make test

# Selected packages
make test PKGS=./pkg/ovn/...

# Selected packages and a Ginkgo focus, without the container
PKGS=./pkg/ovn hack/test-go.sh focus "OVN EgressQoS Operations"

# A single plain Go test
go test ./pkg/libovsdb/ops/ -run TestRemoveACLsFromSwitches
```

`hack/test-go.sh` adds `-ginkgo.v` and a JUnit report under `_artifacts/` for packages that use Ginkgo, raises the timeout for `pkg/ovn`, and compiles the packages that manipulate network namespaces (for example `pkg/node`) into a test binary that it runs with `sudo`.

---

## Basic Test Structure

### Ginkgo Test Suite

A package that uses Ginkgo has one Go test function that runs all specs of the package, usually in a `*_suite_test.go` file. From `go-controller/pkg/ovn/ovn_suite_test.go`:

```go
package ovn

func TestClusterNode(t *testing.T) {
    // ...
    gomega.RegisterFailHandler(ginkgo.Fail)
    ginkgo.RunSpecs(t, "OVN Operations Suite")
}
```

**Key Components**:
- `RegisterFailHandler(Fail)` - Connects Gomega failures to Ginkgo
- `RunSpecs(t, "Suite Name")` - Runs all specs in the package

---

## Test Organization

### Describe, Context, It

Abbreviated from `go-controller/pkg/ovn/egressqos_test.go`:

```go
var _ = ginkgo.Describe("OVN EgressQoS Operations", func() {
    var (
        app     *cli.App
        fakeOVN *FakeOVN
    )

    ginkgo.BeforeEach(func() {
        // Restore global default values before each testcase
        gomega.Expect(config.PrepareTestConfig()).To(gomega.Succeed())
        config.OVNKubernetesFeature.EnableEgressQoS = true

        app = cli.NewApp()
        app.Name = "test"
        app.Flags = config.Flags

        fakeOVN = NewFakeOVN(true, node1Name)
    })

    ginkgo.AfterEach(func() {
        fakeOVN.shutdown()
    })

    ginkgo.It("Validate status with invalid QoS Object", func() {
        // ...
    })

    ginkgo.It("should respond to node events correctly", func() {
        // ...
    })
})
```

**Structure**:
- **Describe** - Top-level grouping (usually per controller or component)
- **Context** - Scenarios or conditions ("when X happens", "with Y configuration")
- **It** - Individual test case

---

## Setup and Teardown

### BeforeEach / AfterEach

Runs before/after **every** `It` block, as in the example above: `BeforeEach` resets the global configuration and builds a fresh fixture, `AfterEach` shuts it down.

Tests share the global `config` package, so reset it with `config.PrepareTestConfig()` before setting the feature flags a test needs.

### BeforeSuite / AfterSuite

Runs **once** before/after the entire test suite:

```go
var _ = BeforeSuite(func() {
    // Setup shared by all specs of the package
})

var _ = AfterSuite(func() {
    // Final cleanup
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

### Numeric Matchers

```go
Expect(count).To(BeNumerically(">", 0))
Expect(value).To(BeNumerically(">=", 10))
Expect(delta).To(BeNumerically("~", 100, 5))  // Within 5 of 100
```

### Collection Matchers

```go
// Slices/Arrays
Expect(items).To(ContainElements("a", "b"))  // Subset
Expect(items).To(ConsistOf("a", "b", "c"))   // Exact match

// Maps
Expect(labels).To(HaveKey("app"))
Expect(labels).To(HaveKeyWithValue("app", "nginx"))

// Nested matching
Expect(pods).To(ContainElement(HaveField("Name", "pod-1")))
```

### OVSDB Matchers

The repository adds matchers that compare the content of an OVSDB client cache with expected models (`go-controller/pkg/testing/libovsdb/matchers.go`), for example `HaveData`. See [OVSDB Test Harness](ovsdb-harness.md).

```go
gomega.Eventually(fakeOVN.nbClient).Should(libovsdbtest.HaveDataIgnoringUUIDs(expectedDatabaseState))
```

---

## Async Testing with Eventually

### Eventually - Polling Until Success

Use `Eventually` for operations that take time (e.g., reconciliation loops):

```go
Eventually(func() int {
    pods, _ := fakeClient.CoreV1().Pods(namespace).List(context.TODO(), metav1.ListOptions{})
    return len(pods.Items)
}).Should(Equal(1))
```

**How it works**:
- Calls function repeatedly until the matcher succeeds or the timeout expires
- Gomega default timeout: 1 second
- Gomega default poll interval: 10ms

### Custom Timeout and Interval

```go
Eventually(func() bool {
    pod, err := fakeClient.CoreV1().Pods(namespace).Get(context.TODO(), "test-pod", metav1.GetOptions{})
    return err == nil && pod.Status.Phase == corev1.PodRunning
}, "5s", "100ms").Should(BeTrue())
//   ^^^    ^^^^
//  timeout interval
```

A bare number is a number of seconds, as in `gomega.Eventually(f, 2)`.

### Eventually with Assertions

Take a `Gomega` argument to make several assertions that are retried together:

```go
Eventually(func(g Gomega) {
    pod, err := fakeClient.CoreV1().Pods(namespace).Get(context.TODO(), "test-pod", metav1.GetOptions{})
    g.Expect(err).NotTo(HaveOccurred())
    g.Expect(pod.Status.Phase).To(Equal(corev1.PodRunning))
}).Should(Succeed())
```

### Real Example from Codebase

From `go-controller/pkg/ovn/egressip_udn_l2_test.go`, a closure that returns the polled function:

```go
getEgressIPStatusLen := func(egressIPName string) func() int {
    return func() int {
        tmp, err := fakeOvn.fakeClient.EgressIPClient.K8sV1().EgressIPs().Get(context.TODO(), egressIPName, metav1.GetOptions{})
        gomega.Expect(err).NotTo(gomega.HaveOccurred())
        return len(tmp.Status.Items)
    }
}

// ...
gomega.Eventually(getEgressIPStatusLen(eIP.Name)).Should(gomega.Equal(1))
```

---

## Consistently - Ensuring Stability

Use `Consistently` to verify something **remains** true:

```go
// From go-controller/pkg/ovn/hybrid_test.go: the database stays unchanged for 2 seconds
gomega.Consistently(libovsdbOvnNBClient, 2).Should(libovsdbtest.HaveData(expectedDatabaseStateWithHybridNode))
```

**Use Cases**:
- Ensure state doesn't regress
- Verify that an event the controller must ignore changes nothing
- Check idempotency

---

## Table-Driven Tests

### DescribeTable and Entry

For testing multiple scenarios with same logic. Abbreviated from `go-controller/pkg/ovn/egressqos_test.go`:

```go
ginkgo.DescribeTable("reconciles existing and non-existing egressqoses without PodSelectors",
    func(ipv4Mode, ipv6Mode bool, dst1, dst2, match1, match2 string) {
        app.Action = func(*cli.Context) error {
            config.IPv4Mode = ipv4Mode
            config.IPv6Mode = ipv6Mode
            // ...
            return nil
        }
        // ...
    },
    ginkgo.Entry("ipv4", true, false, "1.2.3.4/32", "5.6.7.8/32",
        // ...
    ),
    // ...
)
```

See [Table-Driven Tests](table-driven-tests.md) for more.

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

// Pending test
PIt("should handle edge case", func() {})
```

**Command Line**:
```bash
# Run specs matching pattern
go test ./pkg/ovn/ -ginkgo.focus="EgressQoS"

# Skip specs matching pattern
go test ./pkg/ovn/ -ginkgo.skip="EgressQoS"
```

**⚠️ Warning**: Don't commit focused tests (`FIt`, `FDescribe`).

### Tests That Need Privileges

`OnSupportedPlatformsIt` from `go-controller/pkg/testing/testing.go` replaces `It` for specs that need root or `CAP_NET_ADMIN`; it skips the spec when the tests run with `NOROOT=TRUE`:

```go
func OnSupportedPlatformsIt(description string, f interface{})
```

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
```

### 3. Eventually for Async Operations

```go
// ✅ Good: Eventually handles timing
gomega.Eventually(fakeOVN.nbClient).Should(libovsdbtest.HaveData(expectedDatabaseState))

// ❌ Bad: Race conditions, flaky
time.Sleep(100 * time.Millisecond)
gomega.Expect(fakeOVN.nbClient).To(libovsdbtest.HaveData(expectedDatabaseState))
```

### 4. Test Isolation

Build the fixture in `BeforeEach` and tear it down in `AfterEach`, so that no spec depends on the state left by another one.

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

Controller tests start a controller against fake Kubernetes clients and an in-memory OVSDB server, change objects through the fake client and wait for the expected database content. The patterns (create, delete, repair on startup) are shown with real examples in [Integration Testing](../integration/index.md).

---

## Advanced Techniques

### Custom Matchers

`WithTransform` builds a matcher from a function and an existing matcher. The OVSDB matchers are built this way; from `go-controller/pkg/testing/libovsdb/matchers.go`:

```go
func HaveEmptyData() gomegatypes.GomegaMatcher {
    transform := func(client libovsdbclient.Client) []TestData {
        return getTestDataFromClientCache(client)
    }
    return gomega.WithTransform(transform, gomega.BeEmpty())
}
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

---

## Debugging Failed Tests

### Verbose Output

```bash
# Show each spec as it runs
go test ./pkg/ovn/ -ginkgo.v

# Show full stack trace on failure
go test ./pkg/ovn/ -ginkgo.trace
```

### Using GinkgoWriter

```go
// From go-controller/pkg/clustermanager/egressip_controller_test.go
ginkgo.GinkgoWriter.Printf("Mismatch in egressIP lists, got: %+v, expected: %+v\n", gotEgressIPs, expectedEgressIPs)
```

**Note**: Output written to `GinkgoWriter` is shown for failed specs, or for all specs in verbose mode.

---

## Testing Anti-Patterns

### ❌ Don't: Sleep Instead of Eventually

```go
// Bad
time.Sleep(1 * time.Second)
Expect(items).To(HaveLen(1))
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
Expect(items).NotTo(BeEmpty())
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

Gomega defaults: `Eventually` polls every 10ms for up to 1s; `Consistently` polls every 10ms for 100ms.

| Function | Usage | Duration | Interval |
|----------|-------|----------|----------|
| `Eventually` | `Eventually(fn).Should(matcher)` | 1s | 10ms |
| `Eventually` | `Eventually(fn, "5s").Should(matcher)` | 5s | 10ms |
| `Eventually` | `Eventually(fn, "5s", "100ms").Should(matcher)` | 5s | 100ms |
| `Consistently` | `Consistently(fn, "2s").Should(matcher)` | 2s | 10ms |

---

## See Also

- [OVSDB Test Harness](ovsdb-harness.md) - libovsdb testing patterns
- [Table-Driven Tests](table-driven-tests.md) - DescribeTable/Entry patterns
- [Mocking Patterns](mocking.md) - Fakes and mocks
- [Integration Testing](../integration/index.md) - Controller tests against the OVSDB harness
- [Ginkgo Documentation](https://onsi.github.io/ginkgo/) - Official Ginkgo docs
- [Gomega Matchers](https://onsi.github.io/gomega/#provided-matchers) - Complete matcher list

<!-- code-validated: d1130b92a 2026-12-01 -->
