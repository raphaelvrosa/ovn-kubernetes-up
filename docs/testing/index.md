# OVN-Kubernetes Testing Documentation

---

## Overview

OVN-Kubernetes is tested at these levels:

1. **Unit Tests** - Go tests under `go-controller/`, many of them written with Ginkgo/Gomega
2. **Controller tests against an in-memory OVSDB server** - Unit tests that run a controller with fake Kubernetes clients and the libovsdb test harness; these pages call them integration tests
3. **CRD Integration Tests** - CRD defaulting, validation and CEL rules against a real API server started by envtest (`test/crd-integration/`)
4. **E2E Tests** - End-to-end tests against a KIND cluster (`test/e2e/`)

**Testing Framework**: [Ginkgo v2](https://onsi.github.io/ginkgo/) + [Gomega](https://onsi.github.io/gomega/); versions are pinned in `go-controller/go.mod`, `test/e2e/go.mod` and `test/crd-integration/go.mod`
**OVSDB Testing**: test harness in `go-controller/pkg/testing/libovsdb`, built on [libovsdb](https://github.com/ovn-kubernetes/libovsdb)
**Kubernetes Fakes**: `k8s.io/client-go/kubernetes/fake` and the generated fake clientsets of the OVN-Kubernetes CRDs

How to run the E2E and CRD integration tests locally is described in the
[local testing guide](../developer-guide/local_testing_guide.md).

---

## Unit Testing Patterns

### Ginkgo/Gomega Framework

| Pattern | Description | Documentation |
|---------|-------------|---------------|
| **Test Structure** | Describe, Context, It blocks for BDD-style tests | [Ginkgo Patterns](unit/ginkgo-gomega.md) |
| **Matchers** | Gomega assertions (Expect, Eventually, Consistently) | [Ginkgo Patterns](unit/ginkgo-gomega.md#gomega-matchers) |
| **Setup/Teardown** | BeforeEach, AfterEach, BeforeSuite, AfterSuite | [Ginkgo Patterns](unit/ginkgo-gomega.md#setup-and-teardown) |
| **Table-Driven Tests** | DescribeTable, Entry for parameterized tests | [Table-Driven Tests](unit/table-driven-tests.md) |
| **Focus & Skip** | FDescribe, FIt, XDescribe, XIt for test selection | [Ginkgo Patterns](unit/ginkgo-gomega.md#focus-and-skip) |

### Mocking & Fakes

| Pattern | Description | Documentation |
|---------|-------------|---------------|
| **Kubernetes Fakes** | fake.Clientset for K8s API mocking | [Mocking Patterns](unit/mocking.md#kubernetes-fake-clients) |
| **Custom Fakes** | Hand-written fakes for interfaces | [Mocking Patterns](unit/mocking.md#custom-fakes) |
| **Generated Mocks** | mockery-generated testify mocks | [Mocking Patterns](unit/mocking.md#generated-mocks) |
| **OVSDB Harness** | libovsdb test harness for NBDB/SBDB testing | [OVSDB Testing](unit/ovsdb-harness.md) |

### Test Organization

```
go-controller/
├── hack/test-go.sh              # Unit test runner used by `make test`
├── pkg/
│   ├── clustermanager/          # Cluster manager tests
│   │   ├── *_test.go            # Unit tests
│   │   └── *_suite_test.go      # Ginkgo suite setup
│   ├── ovn/                     # OVN controller tests
│   │   ├── controller/          # Controllers in their own packages
│   │   └── *_test.go
│   ├── node/                    # Node tests
│   │   └── *_test.go
│   └── testing/                 # Shared test helpers
│       ├── libovsdb/            # OVSDB test harness and matchers
│       └── mocks/               # Generated mocks of third-party interfaces
test/
├── Makefile                     # E2E and CRD integration test targets
├── scripts/                     # E2E runner scripts
├── crd-integration/             # CRD integration tests (envtest)
└── e2e/                         # E2E tests
```

---

## Running Tests

### All Unit Tests

From `go-controller/`:

```bash
# Run all unit tests
make test

# Run the tests of selected packages
make test PKGS=./pkg/ovn/controller/services/...

# Run one package directly
go test -v ./pkg/ovn/controller/services/
```

`make test` (alias `make check`) runs `hack/test-go.sh` with the race detector. It runs inside a Go container when `podman` or `docker` is available and directly on the host otherwise. Packages that manipulate network namespaces need root; outside the container the script compiles them and runs the test binary with `sudo`.

### Focused Tests

```bash
# Ginkgo focus through the test script (packages using Ginkgo)
PKGS=./pkg/clustermanager hack/test-go.sh focus "EgressIP Operations"

# Ginkgo focus with go test
go test -v ./pkg/clustermanager/ -ginkgo.focus="EgressIP"

# A plain Go test by name
go test -v ./pkg/ovn/controller/services/ -run TestSyncServices
```

When the tests run in the container, `make test GINKGO_FOCUS="<text>"` passes the focus to the script. The host path of `make test` ignores `GINKGO_FOCUS`.

### Coverage Reports

```bash
# Generate a coverage profile for one package
go test -coverprofile=coverage.out ./pkg/ovn/controller/services/

# View coverage in browser
go tool cover -html=coverage.out
```

Setting `COVERALLS=1` makes `hack/test-go.sh` write one `<index>.coverprofile` file per package.

### Other Test Targets

```bash
# CRD integration tests (no cluster needed)
cd test && make test-crd

# E2E tests against an existing KIND cluster
cd test && make control-plane WHAT="<spec text>"
```

See the [local testing guide](../developer-guide/local_testing_guide.md) for the cluster setup and the environment variables.

---

## Unit Testing

| Document | Description |
|----------|-------------|
| [Ginkgo/Gomega Patterns](unit/ginkgo-gomega.md) | BDD test structure, matchers, async testing |
| [OVSDB Test Harness](unit/ovsdb-harness.md) | libovsdb harness for NBDB/SBDB testing |
| [Table-Driven Tests](unit/table-driven-tests.md) | DescribeTable and Entry patterns |
| [Mocking Patterns](unit/mocking.md) | Fake clientsets, custom fakes, generated mocks, fake exec |

---

## Integration Testing

| Document | Description |
|----------|-------------|
| [Integration Testing Overview](integration/index.md) | Controller-NBDB-K8s interaction patterns |
| [libovsdb Operations](integration/libovsdb-operations.md) | Operation builders and `TransactAndCheck` |

---

## E2E Testing

| Document | Description |
|----------|-------------|
| [E2E Test Patterns](e2e/index.md) | Common E2E patterns, infrastructure provider, debugging |
| [E2E Test Catalog](e2e/TEST_CATALOG.md) | Generated inventory of the specs in `test/e2e` |

The catalog is generated by `docs/scripts/generate-e2e-catalog.py`. Counts of
suites, specs and features are stated only there, so that they cannot drift
from the generated file.

---

## Coverage Analysis

| Document | Description |
|----------|-------------|
| [Coverage Matrix](coverage/matrix.md) | Generated matrix of controllers and the kinds of tests found for them |
| [Gap Analysis](coverage/gaps.md) | Generated list of controllers for which a kind of test was not found |

Both pages are generated by `docs/scripts/generate-coverage-matrix.py` from
file name and content heuristics; they do not measure code coverage. Refer to
them for the numbers.

---

## Testing Best Practices

### 1. Test Naming

```go
// ✅ Good: Descriptive, BDD-style
Describe("Services Controller", func() {
    Context("when creating a new service", func() {
        It("should create a load balancer in NBDB", func() {
            // test code
        })
    })
})

// ❌ Bad: Unclear, not BDD
It("test1", func() { ... })
```

### 2. Gomega Matchers

```go
// ✅ Good: Use specific matchers
Expect(pod.Name).To(Equal("test-pod"))
Expect(items).To(HaveLen(3))
Expect(err).NotTo(HaveOccurred())

// ❌ Bad: Use generic comparisons
Expect(pod.Name == "test-pod").To(BeTrue())
```

### 3. Async Testing

```go
// ✅ Good: Use Eventually for async operations
Eventually(func() error {
    _, err := fakeClient.CoreV1().Pods("default").Get(context.TODO(), "test-pod", metav1.GetOptions{})
    return err
}).Should(Succeed())

// ❌ Bad: Sleep and check once
time.Sleep(5 * time.Second)
```

### 4. OVSDB Setup

```go
// ✅ Good: Use test harness with initial data
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{Name: "test-switch"},
    },
}
nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(dbSetup, nil)
Expect(err).NotTo(HaveOccurred())
defer cleanup.Cleanup()
```

### 5. Test Placement

- CRD admission behavior (defaulting, validation, CEL rules) belongs in `test/crd-integration/`, not in `test/e2e/`.
- When adding an E2E spec, check that a CI lane selects it with its prerequisites enabled.
- Before adding a test, look for an existing test or table that the new case fits into.

---

## References

### External Documentation

- [Ginkgo Documentation](https://onsi.github.io/ginkgo/) - BDD testing framework
- [Gomega Matchers](https://onsi.github.io/gomega/#provided-matchers) - Assertion library
- [libovsdb](https://github.com/ovn-kubernetes/libovsdb) - OVSDB client library
- [Kubernetes Fake Client](https://pkg.go.dev/k8s.io/client-go/kubernetes/fake) - K8s API mocking

### Related Documentation

- [Local testing guide](../developer-guide/local_testing_guide.md) - Running E2E and CRD integration tests locally
- [Controller Documentation](../controllers/index.md) - Controller implementation details
- [Architecture Overview](../architecture/index.md) - System architecture

<!-- code-validated: d1130b92a 2026-12-01 -->
