---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Table-Driven Tests with Ginkgo

> **Last Updated**: 2026-04-17
> **Pattern**: DescribeTable + Entry
> **Usage**: Parameterized testing across multiple scenarios
> **Purpose**: DRY testing with clear input → output mapping

---

## Overview

**Table-driven tests** execute the same test logic with different input parameters, reducing code duplication and making it easy to add new test cases.

**Ginkgo provides**:
- `DescribeTable` - Defines the test logic template
- `Entry` - Defines individual test cases with parameters

**Benefits**:
- **DRY** (Don't Repeat Yourself) - Write test logic once
- **Clarity** - Parameters and expectations are explicit
- **Easy to extend** - Add new test cases by adding `Entry` lines
- **Readability** - Each entry is a complete specification

---

## Basic Structure

### DescribeTable + Entry Syntax

```go
DescribeTable("description of what is being tested",
    func(param1 Type1, param2 Type2, expected TypeN) {
        // Test logic using parameters
        result := functionUnderTest(param1, param2)
        Expect(result).To(Equal(expected))
    },
    Entry("description of test case 1", value1a, value2a, expectedA),
    Entry("description of test case 2", value1b, value2b, expectedB),
    Entry("description of test case 3", value1c, value2c, expectedC),
)
```

**How it works**:
1. `DescribeTable` defines a function with test parameters
2. Each `Entry` calls that function with specific values
3. Ginkgo runs each `Entry` as a separate test

---

## Simple Example

### Testing String Manipulation

```go
DescribeTable("trimming whitespace",
    func(input string, expected string) {
        result := strings.TrimSpace(input)
        Expect(result).To(Equal(expected))
    },
    Entry("no whitespace", "hello", "hello"),
    Entry("leading whitespace", "  hello", "hello"),
    Entry("trailing whitespace", "hello  ", "hello"),
    Entry("both sides", "  hello  ", "hello"),
    Entry("empty string", "", ""),
)
```

**Output when running tests**:
```
• trimming whitespace no whitespace
• trimming whitespace leading whitespace
• trimming whitespace trailing whitespace
• trimming whitespace both sides
• trimming whitespace empty string
```

---

## Real Example from OVN-Kubernetes

### Example 1: DNS Name Resolver IP Modes

From `go-controller/pkg/ovn/dns_name_resolver/external_dns_test.go`:

```go
Context("on dns name resolver resource creation", func() {
    type ipMode string
    const (
        ipV4Mode      ipMode = "ipv4"
        ipV6Mode      ipMode = "ipv6"
        dualStackMode ipMode = "dual-stack"
    )

    DescribeTable("Should add addresses for different ip modes with cluster subnet/without cluster subnet",
        func(mode ipMode, addresses []string, ignoreClusterSubnet bool, expectedAddresses []string) {
            start()

            switch mode {
            case ipV4Mode:
                config.IPv4Mode = true
                config.IPv6Mode = false
            case ipV6Mode:
                config.IPv4Mode = false
                config.IPv6Mode = true
            case dualStackMode:
                config.IPv4Mode = true
                config.IPv6Mode = true
            }

            extEgDNS.dnsTracker.ignoreClusterSubnet = ignoreClusterSubnet

            dnsNameResolver := newDNSNameResolverObject(
                "dns-default",
                config.Kubernetes.OVNConfigNamespace,
                dnsName,
                addresses,
            )

            _, err := fakeClient.OCPNetworkClient.NetworkV1alpha1().DNSNameResolvers(dnsNameResolver.Namespace).
                Create(context.TODO(), dnsNameResolver, metav1.CreateOptions{})
            Expect(err).NotTo(HaveOccurred())

            expectDNSNameWithAddresses(extEgDNS, dnsName, expectedAddresses)
        },
        Entry("Should add IPv4 addresses",
            ipV4Mode,
            []string{"1.1.1.1", "2.2.2.2"},
            true,
            []string{"1.1.1.1", "2.2.2.2"}),
        Entry("Should add IPv6 address",
            ipV6Mode,
            []string{"2001:0db8:85a3:0000:0000:8a2e:0370:7334"},
            true,
            []string{"2001:0db8:85a3:0000:0000:8a2e:0370:7334"}),
        Entry("Should support dual stack",
            dualStackMode,
            []string{"1.1.1.1", "2.2.2.2", "2001:0db8:85a3:0000:0000:8a2e:0370:7334"},
            true,
            []string{"1.1.1.1", "2.2.2.2", "2001:0db8:85a3:0000:0000:8a2e:0370:7334"}),
        Entry("Should only add supported ipV4 addresses",
            ipV4Mode,
            []string{"1.1.1.1", "2.2.2.2", "2001:0db8:85a3:0000:0000:8a2e:0370:7334"},
            true,
            []string{"1.1.1.1", "2.2.2.2"}),
        Entry("Should only add supported ipV6 addresses",
            ipV6Mode,
            []string{"1.1.1.1", "2.2.2.2", "2001:0db8:85a3:0000:0000:8a2e:0370:7334"},
            true,
            []string{"2001:0db8:85a3:0000:0000:8a2e:0370:7334"}),
        Entry("Should not add IP addresses matching cluster subnet",
            ipV4Mode,
            []string{"10.128.0.1"},
            true,
            []string{}),
        Entry("Should add IP addresses matching cluster subnet",
            ipV4Mode,
            []string{"10.128.0.1"},
            false,
            []string{"10.128.0.1"}),
    )
})
```

**Why this is effective**:
- Tests 7 different scenarios with same test logic
- Each Entry is self-documenting (clear input → expected output)
- Easy to add new IP mode combinations

### Example 2: APB Route Pod Gateway States

From `go-controller/pkg/ovn/controller/apbroute/external_controller_pod_test.go`:

```go
DescribeTable("reconciles pod gateway in terminating or not ready state that matches two policies",
    func(isTerminating bool) {
        initController(
            []runtime.Object{namespaceGW, namespaceTarget, namespaceTarget2, targetPod1, targetPod2},
            []runtime.Object{dynamicPolicy, dynamicPolicyDiffTargetNS},
        )

        pod1 := newPod("pod_1", namespaceGW.Name, "192.168.10.1", map[string]string{"key": "pod"})

        if isTerminating {
            now := metav1.Now()
            pod1.DeletionTimestamp = &now
        } else {
            pod1.Status.Conditions = []corev1.PodCondition{
                {Type: corev1.PodReady, Status: corev1.ConditionFalse},
            }
        }

        _, err := fakeClient.CoreV1().Pods(pod1.Namespace).Create(
            context.Background(), pod1, metav1.CreateOptions{})
        Expect(err).NotTo(HaveOccurred())

        expectedPolicy1, expectedRefs1 := expectedPolicyStateAndRefs(
            []*namespaceWithPods{namespaceTarget2WithPod},
            nil,
            []*namespaceWithPods{namespaceGWWithoutPod},
            false,
        )

        eventuallyExpectNumberOfPolicies(2)
        eventuallyExpectConfig(dynamicPolicy.Name, expectedPolicy1, expectedRefs1)
    },
    Entry("Gateway pod in terminating state", true),
    Entry("Gateway pod in not ready state", false),
)
```

**Why this works**:
- Tests two pod states (terminating vs not ready) with identical logic
- Clear parameterization: `isTerminating bool`
- Avoids duplicating 50+ lines of test code

---

## Advanced Patterns

### Pattern 1: Multiple Return Values

Test functions with multiple outputs:

```go
DescribeTable("parsing IP addresses",
    func(input string, expectedIP string, expectedErr bool) {
        ip, err := net.ParseIP(input)

        if expectedErr {
            Expect(err).To(HaveOccurred())
        } else {
            Expect(err).NotTo(HaveOccurred())
            Expect(ip.String()).To(Equal(expectedIP))
        }
    },
    Entry("valid IPv4", "192.168.1.1", "192.168.1.1", false),
    Entry("valid IPv6", "fe80::1", "fe80::1", false),
    Entry("invalid IP", "not-an-ip", "", true),
    Entry("empty string", "", "", true),
)
```

### Pattern 2: Struct Parameters

Use structs for complex test cases:

```go
type testCase struct {
    description string
    input       *corev1.Service
    expectedLB  *nbdb.LoadBalancer
    shouldError bool
}

DescribeTable("creating load balancers",
    func(tc testCase) {
        result, err := createLoadBalancer(tc.input)

        if tc.shouldError {
            Expect(err).To(HaveOccurred())
        } else {
            Expect(err).NotTo(HaveOccurred())
            Expect(result.Name).To(Equal(tc.expectedLB.Name))
            Expect(result.Protocol).To(Equal(tc.expectedLB.Protocol))
        }
    },
    Entry("ClusterIP service", testCase{
        description: "Creates TCP load balancer",
        input: &corev1.Service{
            Spec: corev1.ServiceSpec{
                Type: corev1.ServiceTypeClusterIP,
                Ports: []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP}},
            },
        },
        expectedLB: &nbdb.LoadBalancer{
            Name:     "Service_default/foo_TCP",
            Protocol: nbdb.LoadBalancerProtocolTCP,
        },
        shouldError: false,
    }),
    Entry("NodePort service", testCase{
        description: "Creates TCP load balancer with NodePort",
        input: &corev1.Service{
            Spec: corev1.ServiceSpec{
                Type: corev1.ServiceTypeNodePort,
                Ports: []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP, NodePort: 30080}},
            },
        },
        expectedLB: &nbdb.LoadBalancer{
            Name:     "Service_default/foo_TCP",
            Protocol: nbdb.LoadBalancerProtocolTCP,
        },
        shouldError: false,
    }),
)
```

### Pattern 3: Custom Entry Descriptions

Use `Entry` description formatting for clarity:

```go
DescribeTable("EgressIP assignment",
    func(nodeLabels map[string]string, egressIP string, shouldAssign bool) {
        node := createNode("node1", nodeLabels)
        eip := createEgressIP("eip1", egressIP)

        result := controller.Reconcile(node, eip)

        if shouldAssign {
            Expect(result.Assigned).To(BeTrue())
        } else {
            Expect(result.Assigned).To(BeFalse())
        }
    },
    Entry("eligible node with matching IP",
        map[string]string{"k8s.ovn.org/egress-assignable": ""},
        "192.168.1.100",
        true),
    Entry("non-eligible node",
        map[string]string{},
        "192.168.1.100",
        false),
    Entry("eligible node with incompatible IP",
        map[string]string{"k8s.ovn.org/egress-assignable": ""},
        "10.0.0.1",  // Outside node subnet
        false),
)
```

---

## When to Use Table-Driven Tests

### ✅ Good Use Cases

1. **Multiple input variations with same logic**
   ```go
   DescribeTable("IP address validation",
       func(ip string, isValid bool) { ... },
       Entry(...), Entry(...), Entry(...),
   )
   ```

2. **Protocol/mode variations**
   ```go
   DescribeTable("service protocols",
       func(protocol corev1.Protocol, expected nbdb.LoadBalancerProtocol) { ... },
       Entry("TCP", corev1.ProtocolTCP, nbdb.LoadBalancerProtocolTCP),
       Entry("UDP", corev1.ProtocolUDP, nbdb.LoadBalancerProtocolUDP),
       Entry("SCTP", corev1.ProtocolSCTP, nbdb.LoadBalancerProtocolSCTP),
   )
   ```

3. **Edge cases and boundaries**
   ```go
   DescribeTable("port range validation",
       func(port int32, isValid bool) { ... },
       Entry("minimum valid", 1, true),
       Entry("maximum valid", 65535, true),
       Entry("zero", 0, false),
       Entry("too large", 65536, false),
   )
   ```

4. **Error handling scenarios**
   ```go
   DescribeTable("handling invalid configurations",
       func(config *Config, expectedError string) { ... },
       Entry("missing field", &Config{}, "field required"),
       Entry("invalid value", &Config{Value: -1}, "must be positive"),
   )
   ```

### ❌ When NOT to Use

1. **Tests with complex setup/teardown per case**
   ```go
   // ❌ Bad: Each test needs different NBDB state
   DescribeTable("complex scenarios", ...)

   // ✅ Better: Use separate It blocks
   It("scenario A", func() { /* custom setup */ })
   It("scenario B", func() { /* different setup */ })
   ```

2. **Tests requiring different assertions**
   ```go
   // ❌ Bad: Logic branches based on parameters
   DescribeTable("various checks",
       func(input int, checkA bool, checkB bool, checkC bool) {
           if checkA { /* assert A */ }
           if checkB { /* assert B */ }
           if checkC { /* assert C */ }
       }, ...)

   // ✅ Better: Separate tests
   It("checks A", func() { /* assert A */ })
   It("checks B", func() { /* assert B */ })
   ```

3. **Single test case**
   ```go
   // ❌ Bad: Unnecessary complexity
   DescribeTable("one test",
       func(input string) { ... },
       Entry("only case", "value"),
   )

   // ✅ Better: Regular It block
   It("single test", func() { ... })
   ```

---

## Combining with BeforeEach/AfterEach

### Shared Setup

```go
var (
    nbClient libovsdbclient.Client
    cleanup  *libovsdbtest.Context
)

BeforeEach(func() {
    dbSetup := libovsdbtest.TestSetup{NBData: []libovsdbtest.TestData{...}}
    nbClient, cleanup, _ = libovsdbtest.NewNBTestHarness(dbSetup, nil)
})

AfterEach(func() {
    cleanup.Cleanup()
})

DescribeTable("logical switch port creation",
    func(podName string, podIP string, expectedAddresses []string) {
        // nbClient is available from BeforeEach
        createPod(podName, podIP)

        Eventually(func() []string {
            lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, podName)
            if lsp == nil {
                return nil
            }
            return lsp.Addresses
        }).Should(ConsistOf(expectedAddresses))
    },
    Entry("IPv4 pod", "pod1", "10.128.0.2", []string{"0a:58:0a:80:00:02 10.128.0.2"}),
    Entry("IPv6 pod", "pod2", "fe80::1", []string{"0a:58:fe:80:00:01 fe80::1"}),
)
```

---

## Focusing and Skipping Entries

### Focus on Specific Entry

```go
DescribeTable("IP validation",
    func(ip string, isValid bool) { ... },
    Entry("valid IPv4", "192.168.1.1", true),
    FEntry("focus on this", "10.0.0.1", true),  // Only this runs
    Entry("valid IPv6", "fe80::1", true),
)
```

### Skip Specific Entry

```go
DescribeTable("IP validation",
    func(ip string, isValid bool) { ... },
    Entry("valid IPv4", "192.168.1.1", true),
    XEntry("skip this flaky test", "10.0.0.1", true),  // Skipped
    Entry("valid IPv6", "fe80::1", true),
)
```

### Pending Entry

```go
DescribeTable("IP validation",
    func(ip string, isValid bool) { ... },
    Entry("valid IPv4", "192.168.1.1", true),
    PEntry("TODO: add this test case"),  // Marked as pending
    Entry("valid IPv6", "fe80::1", true),
)
```

---

## Best Practices

### 1. Descriptive Entry Names

```go
// ✅ Good: Describes what is being tested
Entry("should assign EgressIP to eligible node with matching subnet",
    eligibleNode, "192.168.1.100", true)

// ❌ Bad: Vague, unclear
Entry("test 1", node1, ip1, true)
```

### 2. Keep Parameters Minimal

```go
// ✅ Good: 3-4 parameters max
DescribeTable("service validation",
    func(svcType corev1.ServiceType, ports int, isValid bool) { ... })

// ❌ Bad: Too many parameters, hard to read
DescribeTable("complex test",
    func(p1, p2, p3, p4, p5, p6, p7, p8, p9 Type) { ... })
```

**Fix**: Use struct for complex parameters:
```go
type testParams struct {
    serviceType corev1.ServiceType
    ports       []corev1.ServicePort
    expected    validationResult
}

DescribeTable("service validation",
    func(params testParams) { ... })
```

### 3. Order Parameters Logically

```go
// ✅ Good: inputs → expected output
func(input string, mode Mode, expected Result)

// ❌ Bad: expected in the middle
func(input string, expected Result, mode Mode)
```

### 4. Group Related Entries

```go
DescribeTable("EgressIP scenarios",
    func(...) { ... },

    // Valid scenarios
    Entry("eligible node with IPv4", ...),
    Entry("eligible node with IPv6", ...),

    // Invalid scenarios
    Entry("non-eligible node", ...),
    Entry("IP outside subnet", ...),

    // Edge cases
    Entry("empty labels", ...),
    Entry("nil node", ...),
)
```

---

## Testing Anti-Patterns

### ❌ Don't: Conditional Logic in Table Function

```go
// Bad: Branching based on parameters
DescribeTable("mixed tests",
    func(testType string, input interface{}) {
        if testType == "create" {
            // Create logic
        } else if testType == "update" {
            // Update logic
        } else {
            // Delete logic
        }
    }, ...)
```

**Fix**: Use separate DescribeTable blocks or It blocks.

### ❌ Don't: Entries with Side Effects

```go
// Bad: Modifying global state
var counter int

DescribeTable("incrementing",
    func(increment int) {
        counter += increment  // Side effect!
        Expect(counter).To(Equal(increment))
    },
    Entry("1", 1),  // Passes
    Entry("2", 2),  // Fails! counter is now 3
)
```

**Fix**: Reset state in `BeforeEach` or make tests independent.

### ❌ Don't: Over-Parameterize

```go
// Bad: Entry is just noise
DescribeTable("single test",
    func(value string) {
        Expect(strings.ToUpper(value)).To(Equal("FOO"))
    },
    Entry("only case", "foo"),
)
```

**Fix**: Use regular `It` block.

---

## Integration with OVSDB Harness

### Combining Table-Driven Tests with OVSDB

```go
var (
    nbClient libovsdbclient.Client
    cleanup  *libovsdbtest.Context
)

BeforeEach(func() {
    dbSetup := libovsdbtest.TestSetup{
        NBData: []libovsdbtest.TestData{
            &nbdb.LogicalSwitch{UUID: "ls-uuid", Name: "node1"},
        },
    }
    nbClient, cleanup, _ = libovsdbtest.NewNBTestHarness(dbSetup, nil)
})

AfterEach(func() {
    cleanup.Cleanup()
})

DescribeTable("ACL creation for different policy types",
    func(policyType string, expectedACLCount int, expectedPriority int) {
        createNetworkPolicy(policyType)

        Eventually(func() int {
            acls, _ := libovsdbops.ListACLs(nbClient)
            return len(acls)
        }).Should(Equal(expectedACLCount))

        acls, _ := libovsdbops.ListACLs(nbClient)
        Expect(acls[0].Priority).To(Equal(expectedPriority))
    },
    Entry("Ingress policy creates ingress ACL", "ingress", 1, 1000),
    Entry("Egress policy creates egress ACL", "egress", 1, 1000),
    Entry("Ingress+Egress creates two ACLs", "both", 2, 1000),
)
```

---

## Quick Reference

| Component | Purpose | Example |
|-----------|---------|---------|
| `DescribeTable` | Define test template | `DescribeTable("desc", func(p1, p2) { ... }, ...)` |
| `Entry` | Normal test case | `Entry("desc", val1, val2)` |
| `FEntry` | Focused test case | `FEntry("desc", val1, val2)` |
| `XEntry` | Skipped test case | `XEntry("desc", val1, val2)` |
| `PEntry` | Pending test case | `PEntry("desc")` |

---

## Summary

**Use table-driven tests when**:
- Testing same logic with different inputs
- Multiple scenarios share identical assertions
- Easy to enumerate all test cases
- Want clear parameter → outcome mapping

**Avoid when**:
- Each test needs unique setup/teardown
- Different assertion logic per case
- Only one test case exists

**Best practices**:
- Keep parameters minimal (≤4)
- Use descriptive Entry names
- Group related entries together
- Reset state in BeforeEach

---

## See Also

- [Ginkgo/Gomega Patterns](ginkgo-gomega.md) - BDD testing framework basics
- [OVSDB Test Harness](ovsdb-harness.md) - Database testing patterns
- [Ginkgo DescribeTable Docs](https://onsi.github.io/ginkgo/#table-specs) - Official documentation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial table-driven tests documentation (Phase 3, Week 13) |
