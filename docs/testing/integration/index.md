---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Integration Testing in OVN-Kubernetes

> **Focus**: Testing controller interactions with OVSDB and the Kubernetes API
> **Pattern**: fake Kubernetes clients + in-memory OVSDB server + database matchers

---

## Overview

The repository has no separate integration test suite for the controllers. What
this page calls **integration tests** are the tests under `go-controller/` that
start a real controller against fake Kubernetes clients and an in-memory OVSDB
server, and then check the resulting database. They are ordinary Go tests in
the same packages as the unit tests and run with `make test`.

They test interactions between:
- Controllers and NBDB/SBDB via libovsdb
- Controllers and the Kubernetes API (informers on fake clientsets)
- Complete reconciliation loops (K8s → Controller → OVSDB)

**Characteristics**:
- Use the [OVSDB test harness](../unit/ovsdb-harness.md) (in-memory NBDB/SBDB server and a real libovsdb client)
- Use Kubernetes fake clients
- Test complete create → reconcile → validate flows
- Verify OVSDB state after controller operations

A second kind of integration test lives outside `go-controller/`: the
**CRD integration tests** in `test/crd-integration/` run the CRD manifests
against a real kube-apiserver and etcd started by envtest (`make test-crd` from
`test/`). They cover CRD defaulting, validation and CEL rules and are described
in the
[local testing guide](../../developer-guide/local_testing_guide.md#crd-integration-tests).

---

## Test Structure

### Typical Integration Test Flow

```
1. Setup: Describe the initial NBDB/SBDB content and the initial K8s objects
2. Initialize: Start the harness, the fake clients and the controller
3. Act: Create/Update/Delete a K8s resource through the fake client
4. Assert: Verify OVSDB state matches expectations
5. Cleanup: Stop the controller and the harness
```

### Basic Integration Test Template

The tests of the default network controller in `go-controller/pkg/ovn/` use the
`FakeOVN` helper defined in `go-controller/pkg/ovn/ovn_test.go`. It creates the
fake clientsets, the watch factory, the OVSDB harness and a
`DefaultNetworkController`. Abbreviated from
`go-controller/pkg/ovn/egressqos_test.go`:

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
        app.Action = func(*cli.Context) error {
            namespaceT := *testing.NewNamespace("namespace1")
            node1Switch := &nbdb.LogicalSwitch{UUID: "node1-UUID", Name: node1Name}
            // ...

            // 1. Initial database content
            dbSetup := libovsdbtest.TestSetup{
                NBData: []libovsdbtest.TestData{
                    node1Switch,
                    // ...
                },
            }

            // 2. Start harness, fake clients and controller with initial K8s objects
            fakeOVN.startWithDBSetup(dbSetup,
                &corev1.NamespaceList{
                    Items: []corev1.Namespace{
                        namespaceT,
                    },
                },
            )

            // 3. Act: create a K8s resource
            eq := newEgressQoSObject("default", namespaceT.Name, []egressqosapi.EgressQoSRule{
                // ...
            })
            _, err := fakeOVN.fakeClient.EgressQoSClient.K8sV1().EgressQoSes(namespaceT.Name).Create(context.TODO(), eq, metav1.CreateOptions{})
            gomega.Expect(err).NotTo(gomega.HaveOccurred())

            gomega.Expect(fakeOVN.InitAndRunEgressQoSController()).To(gomega.Succeed())

            // 4. Assert: verify OVSDB state
            expectedDatabaseState := []libovsdbtest.TestData{
                node1Switch,
                // ...
            }
            gomega.Eventually(fakeOVN.nbClient).Should(libovsdbtest.HaveDataIgnoringUUIDs(expectedDatabaseState))

            return nil
        }
        err := app.Run([]string{app.Name})
        gomega.Expect(err).NotTo(gomega.HaveOccurred())
    })
})
```

Notes on this template:

- `FakeOVN.startWithDBSetup(dbSetup, objects...)` takes the initial Kubernetes
  objects as `*List` objects and sorts them into the fake clientset of their
  API group.
- The test body runs inside `app.Action` so that the configuration flags are
  parsed the same way as in the `ovnkube` binary.
- `FakeOVN.shutdown()` stops the watch factory, the controllers and the OVSDB
  harness.

Controllers that live in their own package build a smaller fixture. The
services controller tests, for example, create the harness and the controller
directly (`newControllerWithDBSetupForNetwork` in
`go-controller/pkg/ovn/controller/services/services_controller_test.go`):

```go
nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(dbSetup, nil)
// ...
client := util.GetOVNClientset().GetOVNKubeControllerClientset()

factoryMock, err := factory.NewOVNKubeControllerWatchFactory(client, "test-node")
// ...
controller, err := NewController(client.KubeClient,
    nbClient,
    factoryMock.ServiceCoreInformer(),
    factoryMock.EndpointSliceCoreInformer(),
    factoryMock.NodeCoreInformer(),
    // ...
)
```

---

## libovsdb Operations Pattern

Controllers write to OVSDB in two phases:

1. **Build operations** (`*Ops` functions) - Create operation list
2. **Transact** (`TransactAndCheck`) - Execute operations against NBDB

Tests use the same functions to prepare state that cannot be expressed as
initial data and to read back single rows. See
[libovsdb Operations](libovsdb-operations.md) for the functions and their
signatures.

---

## Common Integration Test Patterns

The examples below are abbreviated from `go-controller/pkg/ovn/pods_test.go`.
`fakeOvn`, `app` and `initialDB` are set up in `BeforeEach` as in the template
above.

### Pattern 1: Create → Reconcile → Validate

Test that the controller creates OVSDB resources for a K8s resource:

```go
ginkgo.It("reconciles a deleted pod", func() {
    app.Action = func(*cli.Context) error {
        namespaceT := *ovntest.NewNamespace("namespace1")
        // Setup an assigned pod
        t := newTPod(
            "node1",
            "10.128.1.0/24",
            "10.128.1.2",
            "10.128.1.1",
            "myPod",
            "10.128.1.3",
            "0a:58:0a:80:01:03",
            namespaceT.Name,
        )

        fakeOvn.startWithDBSetup(initialDB,
            &corev1.NamespaceList{
                Items: []corev1.Namespace{
                    namespaceT,
                },
            },
            &corev1.NodeList{
                Items: []corev1.Node{
                    *newNode(node1Name, "192.168.126.202/24"),
                },
            },
            &corev1.PodList{
                Items: []corev1.Pod{
                    *ovntest.NewPod(t.namespace, t.podName, t.nodeName, t.podIP),
                },
            },
        )
        t.populateLogicalSwitchCache(fakeOvn)

        err := fakeOvn.controller.WatchNamespaces()
        gomega.Expect(err).NotTo(gomega.HaveOccurred())
        err = fakeOvn.controller.WatchPods()
        gomega.Expect(err).NotTo(gomega.HaveOccurred())

        // The controller annotates the pod ...
        gomega.Eventually(func() string {
            return getPodAnnotations(fakeOvn.fakeClient.KubeClient, t.namespace, t.podName)
        }, 2).Should(gomega.MatchJSON(t.getAnnotationsJson()))

        // ... and creates its logical switch port
        gomega.Eventually(fakeOvn.nbClient).Should(libovsdbtest.HaveData(getDefaultNetExpectedPodsAndSwitches([]testPod{t}, []string{"node1"})))

        // continued in Pattern 2
```

### Pattern 2: Delete → Reconcile → Validate Cleanup

The same test then deletes the pod and expects the port to be removed:

```go
        err = fakeOvn.fakeClient.KubeClient.CoreV1().Pods(t.namespace).Delete(context.TODO(), t.podName, *metav1.NewDeleteOptions(0))
        gomega.Expect(err).NotTo(gomega.HaveOccurred())

        gomega.Eventually(fakeOvn.nbClient).Should(libovsdbtest.HaveData(getDefaultNetExpectedPodsAndSwitches([]testPod{}, []string{"node1"})))
        return nil
    }

    err := app.Run([]string{app.Name})
    gomega.Expect(err).NotTo(gomega.HaveOccurred())
})
```

Updates follow the same shape: change the object through the fake client
(`Update` or `Patch`) and wait for the new expected database state.

### Pattern 3: Repair-on-Startup

Test that the controller repairs stale OVSDB state on startup. The stale row is
part of the initial database content:

```go
ginkgo.It("reconciles an existing logical switch port without an existing pod", func() {
    app.Action = func(*cli.Context) error {
        namespaceT := *ovntest.NewNamespace("namespace1")
        // create ovsdb with no pod
        initialDB = libovsdbtest.TestSetup{
            NBData: []libovsdbtest.TestData{
                &nbdb.LogicalSwitchPort{
                    UUID:      "namespace1_non-existing-pod-UUID",
                    Name:      "namespace1_non-existing-pod",
                    Addresses: []string{"0a:58:0a:80:02:03", "10.128.2.3"},
                    ExternalIDs: map[string]string{
                        "pod": "true",
                    },
                },
                &nbdb.LogicalSwitch{
                    UUID:  "ls-uuid",
                    Name:  "node1",
                    Ports: []string{"namespace1_non-existing-pod-UUID"},
                },
            },
        }

        // ...
        fakeOvn.startWithDBSetup(initialDB,
            // namespace and node, no pods
        )

        // ...
        err = fakeOvn.controller.WatchNamespaces()
        gomega.Expect(err).NotTo(gomega.HaveOccurred())
        err = fakeOvn.controller.WatchPods()
        gomega.Expect(err).NotTo(gomega.HaveOccurred())

        // expect stale logical switch port removed and stale logical switch port removed from logical switch
        expectData := []libovsdbtest.TestData{
            &nbdb.LogicalSwitch{
                UUID:  "ls-uuid",
                Name:  "node1",
                Ports: []string{},
            },
        }

        gomega.Eventually(fakeOvn.nbClient).Should(
            libovsdbtest.HaveData(expectData))

        return nil
    }
    // ...
})
```

---

## Validation Techniques

### Database Matchers

`go-controller/pkg/testing/libovsdb/matchers.go` provides Gomega matchers that
compare the content of a client cache with expected models:

| Matcher | Comparison |
|---------|------------|
| `HaveData(expected ...TestData)` | Exact set of rows; UUIDs in `expected` are names that are matched consistently across references |
| `HaveDataIgnoringUUIDs(expected ...TestData)` | Exact set of rows, UUIDs ignored |
| `HaveDataExact(expected ...TestData)` | Exact set of rows including UUIDs |
| `HaveDataSubset(expected ...TestData)` | All expected rows exist, extra rows allowed, UUIDs ignored |
| `HaveEmptyData()` | No rows |

All of them take either the models as arguments or a single `[]TestData` slice.

```go
gomega.Eventually(fakeOVN.nbClient).Should(libovsdbtest.HaveData(expectedDatabaseState))
```

### References Between Rows

With `HaveData`, a reference is checked by using the same UUID name in both
rows, as in the stale port example above: the switch lists
`"namespace1_non-existing-pod-UUID"` in `Ports` and the port carries it as its
`UUID`.

### Reading Single Rows

When only one row matters, read it with the functions of the ops package:

```go
sw, err := libovsdbops.GetLogicalSwitch(nbClient, &nbdb.LogicalSwitch{Name: "node1"})
gomega.Expect(err).NotTo(gomega.HaveOccurred())
gomega.Expect(sw.Ports).To(gomega.BeEmpty())
```

---

## Best Practices

### 1. Test Complete Flows

Drive the controller through the Kubernetes API (fake client) and assert on the
database, instead of calling internal sync functions and inspecting the
operations they build.

### 2. Use Eventually for Async Operations

```go
// ✅ Good: Wait for reconciliation
gomega.Eventually(fakeOVN.nbClient).Should(libovsdbtest.HaveData(expectedDatabaseState))

// ❌ Bad: Immediate check (race condition)
gomega.Expect(fakeOVN.nbClient).To(libovsdbtest.HaveData(expectedDatabaseState))
```

Use `Consistently` to check that nothing is written, for example after creating
an object that the controller must ignore.

### 3. Assert on the Whole Database

`HaveData` and `HaveDataIgnoringUUIDs` fail when unexpected rows are left
behind, which catches missing cleanup. Use `HaveDataSubset` only when the rest
of the database is irrelevant to the test.

### 4. Keep the Initial State Minimal

```go
// ✅ Good: only what the scenario needs
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{Name: "node1"},
    },
}
```

### 5. Reset Global Configuration

Tests share the global `config` package. Call `config.PrepareTestConfig()` in
`BeforeEach` and then set the feature flags the test needs.

---

## See Also

- [Unit Testing Patterns](../unit/ginkgo-gomega.md) - Ginkgo/Gomega basics
- [OVSDB Test Harness](../unit/ovsdb-harness.md) - In-memory OVSDB server
- [libovsdb Operations](libovsdb-operations.md) - Operation builders
- [E2E Testing](../e2e/index.md) - End-to-end cluster tests
- [Controller Documentation](../../controllers/index.md) - Controller implementation details

<!-- code-validated: d1130b92a 2026-12-01 -->
