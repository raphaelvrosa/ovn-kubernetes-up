---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Mocking and Fakes in OVN-Kubernetes Tests

> **Last Updated**: 2026-04-17
> **Purpose**: Test doubles for isolating units under test
> **Patterns**: Kubernetes fakes, custom fakes, interface-based testing
> **Library**: `k8s.io/client-go/kubernetes/fake`

---

## Overview

**Test doubles** replace real dependencies with controlled implementations for testing.

**Types used in OVN-Kubernetes**:
1. **Fakes** - Lightweight in-memory implementations (e.g., `fake.Clientset`)
2. **Custom Fakes** - Hand-written fake implementations of interfaces
3. **OVSDB Harness** - In-memory OVSDB server (see [OVSDB Harness](ovsdb-harness.md))

**Why use fakes?**
- **Isolation**: Test one component without real dependencies
- **Speed**: In-memory implementations are fast
- **Control**: Inject specific scenarios (errors, edge cases)
- **Determinism**: No flaky tests from external systems

---

## Kubernetes Fake Clients

### Overview

Kubernetes provides fake implementations of clientsets for testing:

```go
import (
    "k8s.io/client-go/kubernetes/fake"
    corev1 "k8s.io/api/core/v1"
)

fakeClient := fake.NewSimpleClientset()
```

**What it provides**:
- In-memory storage of K8s resources
- CRUD operations (Create, Get, Update, Delete, List, Watch)
- No actual API server needed

### Basic Usage

```go
It("should create and retrieve a pod", func() {
    // Create fake client
    fakeClient := fake.NewSimpleClientset()

    // Create a pod
    pod := &corev1.Pod{
        ObjectMeta: metav1.ObjectMeta{
            Name:      "test-pod",
            Namespace: "default",
        },
        Spec: corev1.PodSpec{
            Containers: []corev1.Container{{Name: "app", Image: "nginx"}},
        },
    }

    _, err := fakeClient.CoreV1().Pods("default").Create(
        context.TODO(), pod, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Retrieve the pod
    retrieved, err := fakeClient.CoreV1().Pods("default").Get(
        context.TODO(), "test-pod", metav1.GetOptions{})
    Expect(err).NotTo(HaveOccurred())
    Expect(retrieved.Name).To(Equal("test-pod"))
})
```

### Pre-Populating Fake Client

Create client with initial objects:

```go
BeforeEach(func() {
    node1 := &corev1.Node{
        ObjectMeta: metav1.ObjectMeta{Name: "node1"},
    }
    node2 := &corev1.Node{
        ObjectMeta: metav1.ObjectMeta{Name: "node2"},
    }

    fakeClient = fake.NewSimpleClientset(node1, node2)
})

It("should list pre-populated nodes", func() {
    nodes, err := fakeClient.CoreV1().Nodes().List(
        context.TODO(), metav1.ListOptions{})
    Expect(err).NotTo(HaveOccurred())
    Expect(nodes.Items).To(HaveLen(2))
})
```

---

## OVN-Kubernetes Fake Clients

### OVNMasterClientset

OVN-Kubernetes provides a helper for creating multiple fake clients:

```go
import "github.com/ovn-org/ovn-kubernetes/go-controller/pkg/util"

fakeClient := util.GetOVNClientset().GetMasterClientset()
```

**Provides**:
- `KubeClient` - Kubernetes core client
- `EgressFirewallClient` - EgressFirewall CRD client
- `EgressIPClient` - EgressIP CRD client
- `EgressServiceClient` - EgressService CRD client

### Example: Creating OVNClientset

```go
var fakeClient *util.OVNMasterClientset

BeforeEach(func() {
    node := &corev1.Node{
        ObjectMeta: metav1.ObjectMeta{Name: "node1"},
    }

    fakeClient = util.GetOVNClientset(node).GetMasterClientset()
})

It("should access Kubernetes resources", func() {
    pods, err := fakeClient.KubeClient.CoreV1().Pods("default").List(
        context.TODO(), metav1.ListOptions{})
    Expect(err).NotTo(HaveOccurred())
})

It("should access EgressIP CRDs", func() {
    egressIP := &egressipv1.EgressIP{
        ObjectMeta: metav1.ObjectMeta{Name: "eip1"},
        Spec: egressipv1.EgressIPSpec{
            EgressIPs: []string{"192.168.1.100"},
        },
    }

    _, err := fakeClient.EgressIPClient.K8sV1().EgressIPs().Create(
        context.TODO(), egressIP, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())
})
```

---

## Custom Fakes

### When to Write Custom Fakes

Write custom fakes when:
- No standard fake exists for your interface
- You need specific behavior simulation
- You want to track method calls

### Pattern: Interface-Based Fake

**Step 1**: Define interface

```go
type HealthChecker interface {
    IsConnected() bool
    Connect(ctx context.Context, ips []net.IP, port int) bool
    Disconnect()
    Probe(ctx context.Context) bool
}
```

**Step 2**: Implement fake

```go
type fakeHealthChecker struct {
    connected        bool
    probeCount       int
    failProbe        bool
    mutex            sync.Mutex
}

func (f *fakeHealthChecker) IsConnected() bool {
    f.mutex.Lock()
    defer f.mutex.Unlock()
    return f.connected
}

func (f *fakeHealthChecker) Connect(ctx context.Context, ips []net.IP, port int) bool {
    f.mutex.Lock()
    defer f.mutex.Unlock()

    if f.failProbe {
        return false
    }

    f.connected = true
    return true
}

func (f *fakeHealthChecker) Disconnect() {
    f.mutex.Lock()
    defer f.mutex.Unlock()

    f.connected = false
    f.probeCount = 0
}

func (f *fakeHealthChecker) Probe(ctx context.Context) bool {
    f.mutex.Lock()
    defer f.mutex.Unlock()

    if f.connected && !f.failProbe {
        f.probeCount++
        return true
    }
    return false
}

// Test helper methods
func (f *fakeHealthChecker) getProbeCount() int {
    f.mutex.Lock()
    defer f.mutex.Unlock()
    return f.probeCount
}

func (f *fakeHealthChecker) setFailProbe(fail bool) {
    f.mutex.Lock()
    defer f.mutex.Unlock()
    f.failProbe = fail
}
```

**Step 3**: Use in tests

```go
It("should probe connected health checker", func() {
    fake := &fakeHealthChecker{}

    // Connect
    result := fake.Connect(context.TODO(), []net.IP{net.ParseIP("192.168.1.1")}, 8080)
    Expect(result).To(BeTrue())
    Expect(fake.IsConnected()).To(BeTrue())

    // Probe
    result = fake.Probe(context.TODO())
    Expect(result).To(BeTrue())
    Expect(fake.getProbeCount()).To(Equal(1))

    // Probe again
    result = fake.Probe(context.TODO())
    Expect(result).To(BeTrue())
    Expect(fake.getProbeCount()).To(Equal(2))
})

It("should fail probing when configured", func() {
    fake := &fakeHealthChecker{}
    fake.setFailProbe(true)

    result := fake.Connect(context.TODO(), nil, 0)
    Expect(result).To(BeFalse())
})
```

---

## Real Examples from Codebase

### Example 1: Fake EgressIP Health Client

From `go-controller/pkg/clustermanager/egressip_controller_test.go`:

```go
type fakeEgressIPHealthClient struct {
    Connected        bool
    ProbeCount       int
    FakeProbeFailure bool
    mutex            sync.Mutex
}

func (fehc *fakeEgressIPHealthClient) IsConnected() bool {
    fehc.mutex.Lock()
    defer fehc.mutex.Unlock()
    return fehc.Connected
}

func (fehc *fakeEgressIPHealthClient) Connect(context.Context, []net.IP, int) bool {
    fehc.mutex.Lock()
    defer fehc.mutex.Unlock()
    if fehc.FakeProbeFailure {
        return false
    }
    fehc.Connected = true
    return true
}

func (fehc *fakeEgressIPHealthClient) Disconnect() {
    fehc.mutex.Lock()
    defer fehc.mutex.Unlock()
    fehc.Connected = false
    fehc.ProbeCount = 0
}

func (fehc *fakeEgressIPHealthClient) Probe(context.Context) bool {
    fehc.mutex.Lock()
    defer fehc.mutex.Unlock()
    if fehc.Connected && !fehc.FakeProbeFailure {
        fehc.ProbeCount++
        return true
    }
    return false
}

// Test helper methods
func (fehc *fakeEgressIPHealthClient) getProbeCount() int {
    fehc.mutex.Lock()
    defer fehc.mutex.Unlock()
    return fehc.ProbeCount
}

func (fehc *fakeEgressIPHealthClient) setFakeProbeFailure(probeFailure bool) {
    fehc.mutex.Lock()
    defer fehc.mutex.Unlock()
    fehc.FakeProbeFailure = probeFailure
}
```

**Usage in test**:

```go
It("should handle health check failures", func() {
    healthClient := &fakeEgressIPHealthClient{}
    healthClient.setFakeProbeFailure(true)

    // Try to connect (will fail)
    connected := healthClient.Connect(context.TODO(), nil, 0)
    Expect(connected).To(BeFalse())

    // Fix the probe
    healthClient.setFakeProbeFailure(false)

    // Now should succeed
    connected = healthClient.Connect(context.TODO(), nil, 0)
    Expect(connected).To(BeTrue())

    // Probe should work
    result := healthClient.Probe(context.TODO())
    Expect(result).To(BeTrue())
    Expect(healthClient.getProbeCount()).To(Equal(1))
})
```

### Example 2: Fake Address Set Factory

From `go-controller/pkg/ovn/address_set/`:

```go
type FakeAddressSetFactory struct {
    // Stores created address sets
    addressSets map[string]AddressSet
    mutex       sync.Mutex
}

func NewFakeAddressSetFactory(controllerName string) *FakeAddressSetFactory {
    return &FakeAddressSetFactory{
        addressSets: make(map[string]AddressSet),
    }
}

func (f *FakeAddressSetFactory) NewAddressSet(
    dbIDs *libovsdbops.DbObjectIDs,
    ips []net.IP,
) (AddressSet, error) {
    f.mutex.Lock()
    defer f.mutex.Unlock()

    key := dbIDs.String()
    if _, exists := f.addressSets[key]; exists {
        return nil, fmt.Errorf("address set %s already exists", key)
    }

    as := &fakeAddressSet{
        name:      key,
        addresses: ips,
    }
    f.addressSets[key] = as
    return as, nil
}

func (f *FakeAddressSetFactory) GetAddressSet(name string) (AddressSet, bool) {
    f.mutex.Lock()
    defer f.mutex.Unlock()

    as, exists := f.addressSets[name]
    return as, exists
}
```

**Usage**:

```go
It("should create address set", func() {
    factory := addressset.NewFakeAddressSetFactory("test-controller")

    dbIDs := libovsdbops.NewDbObjectIDs(
        libovsdbops.AddressSetEgressFirewall,
        "test-controller",
        map[string]string{"name": "test-as"},
    )

    ips := []net.IP{net.ParseIP("192.168.1.1")}
    as, err := factory.NewAddressSet(dbIDs, ips)
    Expect(err).NotTo(HaveOccurred())

    // Verify it was stored
    retrieved, exists := factory.GetAddressSet(dbIDs.String())
    Expect(exists).To(BeTrue())
    Expect(retrieved).To(Equal(as))
})
```

---

## Fakes vs Mocks

### Fakes (What OVN-Kubernetes Uses)

**Characteristics**:
- Working implementation
- Simpler than real implementation
- No assertion logic

**Example**:
```go
type fakeDialer struct{}

func (f fakeDialer) dial(ip net.IP, timeout time.Duration) bool {
    // Always succeeds
    return true
}
```

**When to use**:
- Testing happy path
- Need realistic behavior
- Want to avoid brittle tests

### Mocks (Rarely Used)

**Characteristics**:
- Records method calls
- Has assertion logic
- Verifies interactions

**Example** (testify/mock):
```go
type mockDialer struct {
    mock.Mock
}

func (m *mockDialer) dial(ip net.IP, timeout time.Duration) bool {
    args := m.Called(ip, timeout)
    return args.Bool(0)
}

// In test:
mockDialer := new(mockDialer)
mockDialer.On("dial", net.ParseIP("192.168.1.1"), 5*time.Second).Return(true)

// ...use mockDialer...

mockDialer.AssertExpectations(t)  // Verify dial was called
```

**When to use**:
- Verifying specific method calls
- Testing call order
- Asserting arguments

**⚠️ OVN-Kubernetes Preference**: Use fakes over mocks. Mocks lead to brittle tests coupled to implementation details.

---

## Best Practices

### 1. Thread-Safe Fakes

Always use mutexes for shared state:

```go
// ✅ Good: Thread-safe
type fakeThing struct {
    value int
    mutex sync.Mutex
}

func (f *fakeThing) getValue() int {
    f.mutex.Lock()
    defer f.mutex.Unlock()
    return f.value
}

// ❌ Bad: Race condition
type fakeThing struct {
    value int
}

func (f *fakeThing) getValue() int {
    return f.value  // Race!
}
```

### 2. Implement Full Interface

```go
// ✅ Good: Implements all methods
type fakeStore struct{}

func (f *fakeStore) Get(key string) (interface{}, bool) { return nil, false }
func (f *fakeStore) Set(key string, value interface{}) {}
func (f *fakeStore) Delete(key string) {}

var _ Store = (*fakeStore)(nil)  // Compile-time check

// ❌ Bad: Missing methods
type fakeStore struct{}

func (f *fakeStore) Get(key string) (interface{}, bool) { return nil, false }
// Missing Set and Delete!
```

### 3. Add Test Helper Methods

```go
type fakeHealthChecker struct {
    probeCount int
    // ...
}

// Public interface methods
func (f *fakeHealthChecker) Probe(ctx context.Context) bool { ... }

// Test helper methods (not part of interface)
func (f *fakeHealthChecker) getProbeCount() int {
    return f.probeCount
}

func (f *fakeHealthChecker) reset() {
    f.probeCount = 0
}
```

### 4. Keep Fakes Simple

```go
// ✅ Good: Simple, focused fake
type fakeDialer struct{}

func (f fakeDialer) dial(ip net.IP, timeout time.Duration) bool {
    return true  // Always succeeds
}

// ❌ Bad: Complex fake with business logic
type fakeDialer struct {
    connectionAttempts map[string]int
    blacklist          []net.IP
    maxRetries         int
}

func (f fakeDialer) dial(ip net.IP, timeout time.Duration) bool {
    // 50 lines of logic...
}
```

**Fix**: If fake gets complex, consider using real implementation or simplifying.

### 5. Reset State in BeforeEach

```go
var fakeClient *fake.Clientset

BeforeEach(func() {
    // Fresh client for each test
    fakeClient = fake.NewSimpleClientset()
})

// NOT:
var fakeClient = fake.NewSimpleClientset()  // Shared across tests!
```

---

## Common Patterns

### Pattern 1: Factory for Fakes

```go
type fakeHealthClientAllocator struct{}

func (f *fakeHealthClientAllocator) allocate(nodeName string) HealthClient {
    return &fakeHealthClient{}
}

// Usage:
allocator := &fakeHealthClientAllocator{}
client := allocator.allocate("node1")
```

### Pattern 2: Configurable Behavior

```go
type fakeStorage struct {
    shouldFailGet bool
    shouldFailSet bool
    data          map[string]interface{}
}

func (f *fakeStorage) Get(key string) (interface{}, error) {
    if f.shouldFailGet {
        return nil, fmt.Errorf("simulated error")
    }
    val, _ := f.data[key]
    return val, nil
}

// In test:
fake := &fakeStorage{data: make(map[string]interface{})}
fake.shouldFailGet = true  // Simulate error
_, err := fake.Get("key")
Expect(err).To(HaveOccurred())
```

### Pattern 3: Spy Pattern (Recording Calls)

```go
type fakeDialer struct {
    dialCalls []dialCall
    mutex     sync.Mutex
}

type dialCall struct {
    ip      net.IP
    timeout time.Duration
}

func (f *fakeDialer) dial(ip net.IP, timeout time.Duration) bool {
    f.mutex.Lock()
    defer f.mutex.Unlock()

    f.dialCalls = append(f.dialCalls, dialCall{ip, timeout})
    return true
}

func (f *fakeDialer) getDialCalls() []dialCall {
    f.mutex.Lock()
    defer f.mutex.Unlock()
    return append([]dialCall(nil), f.dialCalls...)  // Copy
}

// In test:
fake := &fakeDialer{}
fake.dial(net.ParseIP("192.168.1.1"), 5*time.Second)
fake.dial(net.ParseIP("192.168.1.2"), 5*time.Second)

calls := fake.getDialCalls()
Expect(calls).To(HaveLen(2))
Expect(calls[0].ip.String()).To(Equal("192.168.1.1"))
```

---

## Integration with Other Test Tools

### Combining Fakes with OVSDB Harness

```go
var (
    fakeClient *fake.Clientset
    nbClient   libovsdbclient.Client
    cleanup    *libovsdbtest.Context
)

BeforeEach(func() {
    // Fake K8s client
    fakeClient = fake.NewSimpleClientset()

    // Real OVSDB harness
    dbSetup := libovsdbtest.TestSetup{NBData: []libovsdbtest.TestData{...}}
    nbClient, cleanup, _ = libovsdbtest.NewNBTestHarness(dbSetup, nil)

    // Controller using both
    controller = NewController(fakeClient, nbClient)
})

AfterEach(func() {
    cleanup.Cleanup()
})
```

### Combining Fakes with Watch Factories

```go
var (
    fakeClient *util.OVNMasterClientset
    wf         *factory.WatchFactory
)

BeforeEach(func() {
    node := &corev1.Node{ObjectMeta: metav1.ObjectMeta{Name: "node1"}}
    fakeClient = util.GetOVNClientset(node).GetMasterClientset()

    var err error
    wf, err = factory.NewMasterWatchFactory(fakeClient)
    Expect(err).NotTo(HaveOccurred())

    err = wf.Start()
    Expect(err).NotTo(HaveOccurred())
})

AfterEach(func() {
    wf.Shutdown()
})
```

---

## Troubleshooting

### Issue: "Resource Already Exists"

**Symptom**: `AlreadyExists` error when creating resources

**Cause**: Fake client persists state across tests

**Fix**: Create fresh fake client in `BeforeEach`:
```go
BeforeEach(func() {
    fakeClient = fake.NewSimpleClientset()  // Fresh for each test
})
```

### Issue: Race Detector Failures

**Symptom**: `go test -race` fails with data race

**Cause**: Fake missing mutex protection

**Fix**: Add mutexes to fake:
```go
type fakeThing struct {
    value int
    mutex sync.Mutex  // Add this
}

func (f *fakeThing) setValue(v int) {
    f.mutex.Lock()
    defer f.mutex.Unlock()
    f.value = v
}
```

### Issue: Nil Pointer in Fake

**Symptom**: `panic: nil pointer dereference`

**Cause**: Fake not fully initialized

**Fix**: Initialize maps/slices:
```go
type fakeThing struct {
    data map[string]interface{}
}

func newFakeThing() *fakeThing {
    return &fakeThing{
        data: make(map[string]interface{}),  // Initialize!
    }
}
```

---

## Testing Anti-Patterns

### ❌ Don't: Overly Complex Fakes

```go
// Bad: Fake reimplements real logic
type fakeLoadBalancer struct {
    vips        map[string][]string
    healthchecks map[string]bool
    weights      map[string]int
    // 200 lines of logic...
}
```

**Fix**: Use real implementation or simplify fake behavior.

### ❌ Don't: Fakes with Side Effects

```go
// Bad: Fake modifies global state
var globalCounter int

type fakeThing struct{}

func (f *fakeThing) doSomething() {
    globalCounter++  // Side effect!
}
```

**Fix**: Keep state within fake struct, reset in `BeforeEach`.

### ❌ Don't: Returning Errors by Default

```go
// Bad: Fails by default
type fakeThing struct {
    shouldSucceed bool
}

func (f *fakeThing) operation() error {
    if !f.shouldSucceed {  // Defaults to failure!
        return fmt.Errorf("error")
    }
    return nil
}
```

**Fix**: Succeed by default, opt-in to failures:
```go
type fakeThing struct {
    shouldFail bool  // Defaults to false
}

func (f *fakeThing) operation() error {
    if f.shouldFail {
        return fmt.Errorf("error")
    }
    return nil
}
```

---

## Summary

| Type | When to Use | Example |
|------|-------------|---------|
| **K8s Fake Client** | Testing K8s API interactions | `fake.NewSimpleClientset()` |
| **Custom Fake** | No standard fake exists | `fakeHealthClient` |
| **OVSDB Harness** | Testing NBDB/SBDB operations | `libovsdbtest.NewNBTestHarness()` |

**Best Practices**:
- ✅ Use fakes over mocks
- ✅ Keep fakes simple
- ✅ Make fakes thread-safe
- ✅ Reset state in BeforeEach
- ✅ Add test helper methods

**Avoid**:
- ❌ Complex fake logic
- ❌ Global state in fakes
- ❌ Failing by default

---

## See Also

- [Ginkgo/Gomega Patterns](ginkgo-gomega.md) - BDD testing framework
- [OVSDB Test Harness](ovsdb-harness.md) - Database testing patterns
- [Table-Driven Tests](table-driven-tests.md) - Parameterized testing
- [Kubernetes Fake Client Docs](https://pkg.go.dev/k8s.io/client-go/kubernetes/fake) - Official documentation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial mocking patterns documentation (Phase 3, Week 13) |
