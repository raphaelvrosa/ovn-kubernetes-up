# OVSDB Test Harness

> **Package**: `go-controller/pkg/testing/libovsdb`
> **Purpose**: In-memory OVSDB server with a real libovsdb client, for testing code that reads and writes NBDB, SBDB or the Open vSwitch database

---

## Overview

The test harness starts an OVSDB server backed by an in-memory database inside the test process, serves it on a unix socket in the temporary directory, and connects a real libovsdb client to it. Code under test receives the same `libovsdbclient.Client` it uses in production, built by the constructors in `go-controller/pkg/libovsdb/libovsdb.go`.

- No OVN or OVS process is needed.
- Every harness is a new server with its own database, so tests do not share database state.
- Nothing translates one database into another: there is no `ovn-northd`, so writing to NBDB never produces SBDB rows, and no `ovs-vswitchd`.

The import path and the alias used throughout the repository:

```go
import (
    libovsdbclient "github.com/ovn-kubernetes/libovsdb/client"

    "github.com/ovn-kubernetes/ovn-kubernetes/go-controller/pkg/nbdb"
    libovsdbtest "github.com/ovn-kubernetes/ovn-kubernetes/go-controller/pkg/testing/libovsdb"
)
```

---

## Quick Start

Abbreviated from `go-controller/pkg/ovn/address_set/address_set_test.go`. `BeforeEach` starts an empty NBDB, `AfterEach` stops it, and the test compares the database with the expected rows:

```go
var _ = ginkgo.Describe("OVN Address Set operations", func() {
    // ...
    var (
        app          *cli.App
        asFactory    AddressSetFactory
        testdbCtx    *libovsdbtest.Context
        nbClient     libovsdbclient.Client
        addrsetDbIDs = getEgressServiceAddrSetDbIDs(addrsetName, controllerName)
    )

    ginkgo.BeforeEach(func() {
        // Restore global default values before each testcase
        gomega.Expect(config.PrepareTestConfig()).To(gomega.Succeed())
        // ...
        var err error
        nbClient, testdbCtx, err = libovsdbtest.NewNBTestHarness(libovsdbtest.TestSetup{}, nil)
        gomega.Expect(err).NotTo(gomega.HaveOccurred())
    })

    ginkgo.AfterEach(func() {
        testdbCtx.Cleanup()
    })

    ginkgo.It("creates a new address set and sets IPs", func() {
        app.Action = func(ctx *cli.Context) error {
            // ...
            asFactory = NewOvnAddressSetFactory(nbClient, config.IPv4Mode, config.IPv6Mode)

            expectedDatabaseState := getDbAsV4(addrsetDbIDs, []string{ipAddress1, ipAddress2})
            _, err = asFactory.NewAddressSet(addrsetDbIDs, []string{ipAddress1, ipAddress2})
            gomega.Eventually(nbClient).Should(libovsdbtest.HaveDataIgnoringUUIDs(expectedDatabaseState))
            // ...
            return nil
        }
        // ...
    })
})
```

---

## Test Setup Structure

From `go-controller/pkg/testing/libovsdb/libovsdb.go`:

```go
type TestSetup struct {
    // IgnoreConstraints, when true, ignores constraints validation errors
    // when adding data to the database, allowing a testcase to force
    // addition of invalid data (like duplicate indexes).
    IgnoreConstraints bool

    NBData  []TestData
    SBData  []TestData
    OVSData []TestData
}

type TestData interface{}
```

Each element is a pointer to a generated model: `*nbdb.X` in `NBData`, `*sbdb.X` in `SBData`, `*vswitchd.X` in `OVSData`. A model that does not belong to the database of its field makes the harness constructor return an error.

Each constructor reads only its own field, so one `TestSetup` can describe several databases.

---

## Harness Creation Functions

| Function | Starts | Reads |
|----------|--------|-------|
| `NewNBTestHarness(setup TestSetup, testCtx *Context) (libovsdbclient.Client, *Context, error)` | NBDB | `NBData` |
| `NewSBTestHarness(setup TestSetup, testCtx *Context) (libovsdbclient.Client, *Context, error)` | SBDB | `SBData` |
| `NewNBSBTestHarness(setup TestSetup) (libovsdbclient.Client, libovsdbclient.Client, *Context, error)` | NBDB and SBDB; returns the NB client first | `NBData`, `SBData` |
| `NewOVSTestHarness(setup TestSetup) (libovsdbclient.Client, *Context, error)` | Open vSwitch database | `OVSData` |

`NewNBTestHarness` and `NewSBTestHarness` take a `*Context`; tests pass `nil` to get a new one. `NewNBSBTestHarness` creates one context for both servers. `NewOVSTestHarness` does not honour `IgnoreConstraints`.

### Context and Cleanup

```go
type Context struct {
    // ...
    SBServer  *TestOvsdbServer
    NBServer  *TestOvsdbServer
    OVSServer *TestOvsdbServer
}

func (c *Context) Cleanup() {
    // Stop the client first to ensure we don't trigger reconnect behavior
    // due to a stopped server
    // ...
}
```

`Cleanup` closes the clients, then the servers, and waits for both. Call it once per context: in `AfterEach`, with `defer`, or with `t.Cleanup(cleanup.Cleanup)` in plain Go tests. Stop the code that uses the client first, as in `go-controller/pkg/ovn/controller/apbroute/external_controller_pod_test.go`:

```go
AfterEach(func() {
    shutdownController()
    nbsbCleanup.Cleanup()
})
```

### Which Harness to Use

- **NBDB only** for code that only writes logical network configuration. Example: the services controller tests (see [below](#services-controller)).
- **SBDB only** for code that only reads the southbound database. Example: `go-controller/pkg/ovn/controller/unidling/unidle_test.go` seeds `sbdb.ControllerEvent` rows.
- **NBDB and SBDB** when the code under test takes both clients. `FakeOVN` in `go-controller/pkg/ovn/ovn_test.go` uses `NewNBSBTestHarness` for all default network controller tests. Several tests call it and discard the SB client (`nbClient, _, cleanup, err := ...`).
- **Open vSwitch database** for node-side code, for example `go-controller/pkg/node/gateway_shared_intf_context_test.go`.

Since nothing derives SBDB content from NBDB, a test that needs southbound rows must provide them: in `SBData`, with the client, or with `CreateTransitSwitchPortBindings(sbClient libovsdbclient.Client, datapath string, names ...string) error` from `go-controller/pkg/testing/libovsdb/ops.go`, which creates a datapath binding and port bindings for transit switch ports.

---

## Populating Initial Data

### Named UUIDs

The `UUID` field of a model in the initial data is handled as follows:

- A string that is not a real UUID is a **name**. The row gets a generated UUID, and every reference to that name in the same data set is replaced with it.
- A real UUID is kept as the UUID of the row.
- An empty `UUID` gets a generated UUID.

Abbreviated from `go-controller/pkg/ovn/pods_test.go`: the switch refers to the port by the name of the port's `UUID`.

```go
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
```

The same model values are commonly reused in the expected state with `HaveData` (see below), so tests give every row a readable name such as `"node1-UUID"`.

### Adding Data After the Harness Has Started

`TestOvsdbServer.CreateTestData` inserts rows through the running server, so connected clients are notified:

```go
func (t *TestOvsdbServer) CreateTestData(data []TestData) error
```

The servers are reachable through the context. From `go-controller/pkg/ovn/address_set/address_set_test.go`:

```go
oldAS := getDbAsV4(addrsetDbIDs, []string{"10.10.10.10"})
err := testdbCtx.NBServer.CreateTestData([]libovsdbtest.TestData{oldAS})
gomega.Expect(err).NotTo(gomega.HaveOccurred())
```

Tests also write through the client with the functions of the ops package; see [libovsdb Operations](../integration/libovsdb-operations.md).

### Ignoring Constraints

`IgnoreConstraints` lets the initial data violate schema constraints, to test code that repairs such a database. Abbreviated from `TestEnsureDefaultCOPP` in `go-controller/pkg/ovn/copp_test.go`, where the initial data contains several `Copp` rows with the same empty name:

```go
{
    desc:      "cleans multiple empty-name default COPPs and adds named COPP",
    expectErr: false,
    initialNbdb: libovsdbtest.TestSetup{
        IgnoreConstraints: true,
        NBData:            multipleEmptyCOPPNameNBData,
    },
    expectedNbdb: libovsdbtest.TestSetup{
        NBData: expectedNBData,
    },
},
```

---

## Validating Database State

### Matchers

`go-controller/pkg/testing/libovsdb/matchers.go` provides Gomega matchers whose actual value is a `libovsdbclient.Client`. They compare the rows in the client cache with the expected models. The table of matchers is in [Integration Testing](../integration/index.md#database-matchers); this section describes how they compare.

- The matchers read the **client cache**, so they see the tables the client monitors. The NB client monitors all tables; the SB and OVS clients monitor the tables listed in `go-controller/pkg/libovsdb/libovsdb.go` (the SB test client additionally monitors `Datapath_Binding`).
- Only fields that map to an OVSDB column are compared. Slices are compared as unordered sets.
- `HaveData`, `HaveDataIgnoringUUIDs` and `HaveDataExact` require the cache to consist of exactly the expected rows. `HaveDataSubset` allows other rows.
- The expected rows are passed as separate arguments or as one `[]TestData` slice.

Because writes reach the cache asynchronously, and controllers reconcile asynchronously, wrap the matcher in `Eventually`:

```go
gomega.Eventually(fakeOvn.nbClient).Should(libovsdbtest.HaveData(expectData))
```

### HaveData - Named UUIDs

`HaveData` treats the `UUID` of every expected model as a name. It pairs each expected row with the actual row that is equal to it when UUIDs are ignored, then checks that references use the names consistently. In the example above, the test expects the stale port to be removed from the switch:

```go
expectData := []libovsdbtest.TestData{
    &nbdb.LogicalSwitch{
        UUID:  "ls-uuid",
        Name:  "node1",
        Ports: []string{},
    },
}

gomega.Eventually(fakeOvn.nbClient).Should(
    libovsdbtest.HaveData(expectData))
```

Consequences of this pairing:

- Every expected model needs a non-empty `UUID`; the matcher panics with `Expected model does not have a (named) UUID` otherwise.
- Two expected rows that differ only in their UUIDs cannot be paired; the matcher panics with `Can't infer named UUIDs`.

### HaveDataIgnoringUUIDs

`HaveDataIgnoringUUIDs` skips the `UUID` field, skips string fields that hold a real UUID on either side, and compares only the length of slices and maps that hold real UUIDs. References between rows are therefore not checked, only counted. Expected models do not need a `UUID`.

### HaveDataSubset and HaveEmptyData

`HaveDataSubset` ignores UUIDs in the same way and allows other rows. From `go-controller/pkg/ovn/pods_test.go`:

```go
gomega.Eventually(fakeOvn.nbClient).Should(libovsdbtest.HaveDataSubset(namespacePortGroup))
```

`HaveEmptyData` expects an empty cache. From `go-controller/pkg/observability/observability_test.go`:

```go
err := Cleanup(nbClient)
Expect(err).NotTo(HaveOccurred())
Eventually(nbClient).Should(libovsdbtest.HaveEmptyData())
```

### ConsistOfIgnoringUUIDs

`ConsistOfIgnoringUUIDs(expected ...TestData)` applies the UUID-ignoring comparison to a slice of models instead of a client, for example to models built by a function that does not write them. From `go-controller/pkg/ovn/policy_test.go`:

```go
actual, _ := gp.buildLocalPodACLs(pgName, &defaultAclLogging)
gomega.Expect(actual).To(libovsdbtest.ConsistOfIgnoringUUIDs(expected))
```

### Reading Single Rows

When only one row matters, read it with the functions of the ops package, as shown in [Integration Testing](../integration/index.md#reading-single-rows).

---

## Other Helpers

### RecordingClient

`NewRecordingClient(client libovsdbclient.Client) *RecordingClient` (`go-controller/pkg/testing/libovsdb/recording_client.go`) wraps a client and keeps the operations of every `Transact` call in its `Transactions` field. Use it to assert on what was written rather than on the resulting state. From `go-controller/pkg/ovn/master_test.go`:

```go
recordingClient := libovsdbtest.NewRecordingClient(nbClient)
oc.nbClient = recordingClient
// ...
expectRecordedClusterSNATInsertWithExemption(recordingClient, clusterCIDR, v4UUID)
```

### EmulateVSwitchdConfig

`EmulateVSwitchdConfig(ovsClient libovsdbclient.Client) func()` stands in for `ovs-vswitchd` acknowledging configuration changes: it advances `cur_cfg` of the `Open_vSwitch` row to `next_cfg`. The returned function stops it and must run before the harness cleanup. From `go-controller/pkg/libovsdb/ops/vswitchdb_context_test.go`:

```go
c, cleanup, err := libovsdbtest.NewOVSTestHarness(libovsdbtest.TestSetup{OVSData: []libovsdbtest.TestData{
    &vswitchd.OpenvSwitch{UUID: "root-ovs"},
}})
require.NoError(b, err)
b.Cleanup(cleanup.Cleanup)
b.Cleanup(libovsdbtest.EmulateVSwitchdConfig(c))
```

`b.Cleanup` runs the registered functions in reverse order, so the emulator stops first.

---

## Real Examples from Codebase

### Services Controller

Abbreviated from `newControllerWithDBSetupForNetwork` in `go-controller/pkg/ovn/controller/services/services_controller_test.go`. The helper starts the harness, builds the controller with the client, and keeps the context so that the test can stop the harness:

```go
type serviceController struct {
    *Controller
    serviceStore       cache.Store
    endpointSliceStore cache.Store
    libovsdbCleanup    *libovsdbtest.Context
}

func newControllerWithDBSetupForNetwork(dbSetup libovsdbtest.TestSetup, netInfo util.NetInfo, nadNamespace string) (*serviceController, error) {
    nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(dbSetup, nil)

    if err != nil {
        return nil, err
    }
    // ...
    client := util.GetOVNClientset().GetOVNKubeControllerClientset()

    factoryMock, err := factory.NewOVNKubeControllerWatchFactory(client, "test-node")
    // ...
    controller, err := NewController(client.KubeClient,
        nbClient,
        factoryMock.ServiceCoreInformer(),
        factoryMock.EndpointSliceCoreInformer(),
        factoryMock.NodeCoreInformer(),
        networkmanager.Default().Interface(),
        recorder,
        netInfo,
        nodeA,
    )
    // ...
    return &serviceController{
        controller,
        factoryMock.ServiceCoreInformer().Informer().GetStore(),
        factoryMock.EndpointSliceCoreInformer().Informer().GetStore(),
        cleanup,
    }, nil
}

func (c *serviceController) close() {
    c.libovsdbCleanup.Cleanup()
}
```

Tests call it with the initial data of the case and defer `controller.close()`.

### EgressFirewall Controller

Abbreviated from `go-controller/pkg/ovn/controller/egressfirewall/egress_firewall_test.go`:

```go
ginkgo.BeforeEach(func() {
    // ...
    nbClient, _, nbsbCleanup, err = libovsdbtest.NewNBSBTestHarness(initialDB)
    gomega.Expect(err).NotTo(gomega.HaveOccurred())
    networkManager := &fakenetworkmanager.FakeNetworkManager{}
    efController, err = NewEFController("test", "node1", kubeInterface, nbClient, iFactory.NamespaceInformer().Lister(),
        iFactory.NodeCoreInformer(), iFactory.EgressFirewallInformer(), networkManager, nil, nil)
    gomega.Expect(err).NotTo(gomega.HaveOccurred())
    err = iFactory.Start()
    gomega.Expect(err).NotTo(gomega.HaveOccurred())
})

ginkgo.AfterEach(func() {
    if iFactory != nil {
        iFactory.Shutdown()
    }
    nbsbCleanup.Cleanup()
})
```

### Default Network Controller

`FakeOVN` (`go-controller/pkg/ovn/ovn_test.go`) hides the harness: `fakeOvn.startWithDBSetup(dbSetup, objects...)` starts it with the given `TestSetup`, `fakeOvn.nbClient` and `fakeOvn.sbClient` are the clients, and `fakeOvn.shutdown()` cleans up. See [Integration Testing](../integration/index.md) for complete create, delete and repair-on-startup examples.

### One Harness per Table Case

Plain Go tests start a harness in every `t.Run` case and register `t.Cleanup(cleanup.Cleanup)`. See [Table-Driven Tests](table-driven-tests.md#one-harness-per-case).

---

## Troubleshooting

### The harness constructor returns an error

- `object of type ... is not part of the DBModel`: a model is in the wrong field of `TestSetup`, for example an `sbdb` model in `NBData`.
- `failed to insert test data ...`: the initial data was rejected, for example because of a constraint violation. If the invalid data is the point of the test, set `IgnoreConstraints`.

### HaveData panics or does not match after writing with the ops package

The functions of the ops package can replace the `UUID` of a model they are given with the real UUID of the row, after a lookup or an insert. A model that is later used as an expected row for `HaveData` must still carry its name. `go-controller/pkg/observability/observability_test.go` restores it after the call:

```go
namedUUID := acl.UUID
err := libovsdbops.CreateOrUpdateACLs(nbClient, samplingConfig, acl)
acl.UUID = namedUUID
```

Alternatively, compare with `HaveDataIgnoringUUIDs` when references between rows do not matter.

### An expected row is reported missing although the controller wrote it

Check that the client monitors the table (see [Matchers](#matchers)) and that the assertion is wrapped in `Eventually`.

### Unexpected rows

`HaveData` and `HaveDataIgnoringUUIDs` fail on rows that are not expected, which is how tests detect missing cleanup. Use `HaveDataSubset` only when the rest of the database is irrelevant to the test.

---

## Summary

| Aspect | Recommendation |
|--------|----------------|
| **Harness** | The constructor for the databases the code under test uses; `FakeOVN` in `go-controller/pkg/ovn/` |
| **Initial data** | Only the rows the scenario needs, with readable UUID names |
| **Validation** | `HaveData` to check references by name, `HaveDataIgnoringUUIDs` when they do not matter |
| **Timing** | `Eventually` around the matcher |
| **Cleanup** | Stop the code under test, then call `Cleanup` on the context |

---

## See Also

- [Ginkgo/Gomega Patterns](ginkgo-gomega.md) - Test framework and how to run the tests
- [Mocking Patterns](mocking.md) - Kubernetes fake clients
- [Table-Driven Tests](table-driven-tests.md) - Tables in Ginkgo and plain Go tests
- [Integration Testing](../integration/index.md) - Controller tests on top of the harness
- [libovsdb Operations](../integration/libovsdb-operations.md) - Functions of the ops package
- [libovsdb](https://github.com/ovn-kubernetes/libovsdb) - Client and server library
- [NBDB Schema](https://www.ovn.org/support/dist-docs/ovn-nb.5.html) - OVN Northbound schema
- [SBDB Schema](https://www.ovn.org/support/dist-docs/ovn-sb.5.html) - OVN Southbound schema

<!-- code-validated: d1130b92a 2026-12-01 -->
