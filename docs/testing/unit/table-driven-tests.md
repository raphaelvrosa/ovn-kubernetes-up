---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Table-Driven Tests

> **Patterns**: Ginkgo `DescribeTable` + `Entry`, and plain Go case slices with `t.Run`
> **Purpose**: Run the same test logic over a list of named cases

---

## Overview

A table-driven test writes the test logic once and lists the cases as data. Two forms are used under `go-controller/`:

- **Ginkgo tables** in packages that use Ginkgo: `DescribeTable` holds the test body and each `Entry` supplies a name and the arguments.
- **Plain Go tables** in packages that use `func TestXxx(t *testing.T)`: a slice of anonymous structs and a loop that runs each case as a subtest with `t.Run`.

Follow the style of the package you are changing. See [Ginkgo/Gomega Patterns](ginkgo-gomega.md) for the framework itself and for how to run the tests.

---

## Ginkgo Tables

### DescribeTable and Entry

`DescribeTable` takes a description, a function, and the entries. Each `Entry` takes a description followed by the arguments for the function; Ginkgo generates one spec per entry, named after the table and the entry. The `BeforeEach` and `AfterEach` blocks of the enclosing containers run for every entry.

From `go-controller/pkg/config/config_test.go`:

```go
var _ = Describe("completeOvnKubeNodeConfig", func() {
    AfterEach(func() {
        OvnKubeNode.KubeletCgroupPath = ""
    })

    DescribeTable("normalizes the kubelet cgroup path",
        func(configured, expected string) {
            OvnKubeNode.KubeletCgroupPath = configured

            gomega.Expect(completeOvnKubeNodeConfig()).To(gomega.Succeed())
            gomega.Expect(OvnKubeNode.KubeletCgroupPath).To(gomega.Equal(expected))
        },
        Entry("unset", "", ""),
        Entry("relative path", "kubelet.slice/kubelet.service", "kubelet.slice/kubelet.service"),
        Entry("leading slash is trimmed", "/podruntime/kubelet", "podruntime/kubelet"),
        // a leftover leading slash would be counted as another level by the nftables
        // match, producing a rule that never matches.
        Entry("repeated leading slashes are trimmed", "//podruntime/kubelet", "podruntime/kubelet"),
        // ...
    )

    DescribeTable("rejects a kubelet cgroup path that cannot be matched safely",
        func(configured, expectedError string) {
            OvnKubeNode.KubeletCgroupPath = configured

            gomega.Expect(completeOvnKubeNodeConfig()).To(gomega.MatchError(gomega.ContainSubstring(expectedError)))
        },
        // the cgroup root holds every host process, so matching on it would let all of
        // them reach primary UDN pods.
        Entry("cgroup root", "/", "must not be the cgroup root"),
        // ...
    )
})
```

Things to note:

- Valid and invalid inputs are two tables with different assertions, instead of one table with a flag that selects the assertion.
- The `AfterEach` restores the global value that every entry changes.
- A comment above an entry explains why the case exists.

### Varying the Configuration

Abbreviated from `go-controller/pkg/ovn/dns_name_resolver/external_dns_test.go`. The first parameter selects the IP mode, the remaining ones are the input and the expected result:

```go
ginkgo.Context("on dns name resolver resource creation", func() {
    type ipMode string
    const (
        ipV4Mode      ipMode = "ipv4"
        ipV6Mode      ipMode = "ipv6"
        dualStackMode ipMode = "dual-stack"
    )
    ginkgo.DescribeTable("Should add addresses for different ip modes with cluster subnet/without cluster subnet", func(mode ipMode, addresses []string, ignoreClusterSubnet bool, expectedAddresses []string) {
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

        dnsNameResolver := newDNSNameResolverObject("dns-default", config.Kubernetes.OVNConfigNamespace, dnsName, addresses)

        _, err := fakeClient.OCPNetworkClient.NetworkV1alpha1().DNSNameResolvers(dnsNameResolver.Namespace).
            Create(context.TODO(), dnsNameResolver, metav1.CreateOptions{})
        gomega.Expect(err).NotTo(gomega.HaveOccurred())

        expectDNSNameWithAddresses(extEgDNS, dnsName, expectedAddresses)
    },
        ginkgo.Entry("Should add IPv4 addresses", ipV4Mode, []string{"1.1.1.1", "2.2.2.2"}, true, []string{"1.1.1.1", "2.2.2.2"}),
        ginkgo.Entry("Should add IPv6 address", ipV6Mode, []string{"2001:0db8:85a3:0000:0000:8a2e:0370:7334"}, true, []string{"2001:0db8:85a3:0000:0000:8a2e:0370:7334"}),
        // ...
        ginkgo.Entry("Should not add IP addresses matching cluster subnet", ipV4Mode, []string{"10.128.0.1"}, true, []string{}),
        ginkgo.Entry("Should add IP addresses matching cluster subnet", ipV4Mode, []string{"10.128.0.1"}, false, []string{"10.128.0.1"}),
        // ...
    )
})
```

### One Step That Differs

A table also fits a scenario in which a single step differs between the cases. Abbreviated from `go-controller/pkg/ovn/controller/apbroute/external_controller_pod_test.go`, where the gateway pod either gets a deletion timestamp or becomes not ready, and the expected outcome is the same:

```go
DescribeTable("reconciles a pod gateway in terminating or not ready state that matches two policies", func(
    terminating bool,
) {
    initController([]runtime.Object{namespaceGW, namespaceTarget, namespaceTarget2, targetPod1, targetPod2, pod1},
        []runtime.Object{dynamicPolicy, dynamicPolicyDiffTargetNS})

    // ...
    eventuallyExpectNumberOfPolicies(2)
    eventuallyExpectConfig(dynamicPolicy.Name, expectedPolicy1, expectedRefs1)
    eventuallyExpectConfig(dynamicPolicyDiffTargetNS.Name, expectedPolicy2, expectedRefs2)

    if terminating {
        By("Setting deletion timestamp for the ex gw pod")
        setPodDeletionTimestamp(pod1, &metav1.Time{Time: time.Now().Add(1000 * time.Second)}, fakeClient)
    } else {
        By("Updating the ex gw pod status to mark it as not ready")
        setPodConditionReady(pod1, corev1.ConditionFalse, fakeClient)
    }

    // ...
    eventuallyExpectNumberOfPolicies(2)
    eventuallyExpectConfig(dynamicPolicy.Name, expectedPolicy1, expectedRefs1)
    eventuallyExpectConfig(dynamicPolicyDiffTargetNS.Name, expectedPolicy2, expectedRefs2)
},
    Entry("Gateway pod in terminating state", true),
    Entry("Gateway pod in not ready state", false),
)
```

### Struct Parameters

When a case has many inputs, pass one struct so that entries name the fields they set and leave the others at their zero value. Abbreviated from `go-controller/pkg/node/controllers/egressip/nftables_test.go`:

```go
type initNFTablesTestCase struct {
    v4               bool
    v6               bool
    v4CIDRs          []string
    v6CIDRs          []string
    logLevel         int
    gatewayModeLocal bool
    expectInitErr    string
}

var _ = ginkgo.DescribeTable("initNFTables", func(tc initNFTablesTestCase) {
    fake := nodenft.SetFakeNFTablesHelper()
    // ...
    c := &Controller{v4: tc.v4, v6: tc.v6}

    err := c.initNFTables()
    if tc.expectInitErr != "" {
        gomega.Expect(err).Should(gomega.MatchError(tc.expectInitErr))
        return
    }
    gomega.Expect(err).ShouldNot(gomega.HaveOccurred())
    // ...
    gomega.Expect(nodenft.MatchNFTRules(expectedChain, fake.Dump())).To(gomega.Succeed())
},
    ginkgo.Entry("dual-stack single CIDRs", initNFTablesTestCase{
        v4: true, v6: true,
        v4CIDRs: []string{"5.5.5.0/24"},
        v6CIDRs: []string{"2001:0:0:1::/64"},
    }),
    ginkgo.Entry("IPv4 only", initNFTablesTestCase{
        v4: true, v6: false,
        v4CIDRs: []string{"10.128.0.0/14"},
    }),
    // ...
    ginkgo.Entry("IPv4 enabled but no CIDRs configured", initNFTablesTestCase{
        v4: true, v6: false,
        v4CIDRs:       nil,
        expectInitErr: "IPv4 enabled but no cluster pod CIDRs configured",
    }),
    // ...
)
```

The failure case asserts the exact error, so another invalid input cannot make it pass by accident.

### DescribeTableSubtree

`DescribeTableSubtree` generates a container per entry instead of a spec, so its function contains `It` blocks. From `go-controller/pkg/tls/tls_test.go`:

```go
DescribeTableSubtree("with invalid",
    func(minVersion string, ciperSuites []string, curvePreferences []int) {
        It("should return an error", func() {
            applyOpts, err := ovntls.NewApplyConfigOptions(minVersion, ciperSuites, curvePreferences)
            Expect(err).To(HaveOccurred())
            Expect(applyOpts).To(BeNil())
        })
    },
    Entry("TLS version string", "InvalidTLSVersion", []string{}, []int{}),
    Entry("cipher suite name", "VersionTLS12", []string{
        "TLS_AES_128_GCM_SHA256",
        "InvalidCipherSuite",
        "TLS_AES_256_GCM_SHA384"}, []int{}),
    Entry("curve ID", "VersionTLS12", []string{}, []int{int(tls.CurveP256), 999}),
    Entry("curve ID, out of range", "VersionTLS12", []string{}, []int{1<<32 + 23}),
)
```

### Tables with the OVSDB Harness

Controller tests combine a table with the fixture created in `BeforeEach`: every entry gets a fresh `FakeOVN` and database. The table in `go-controller/pkg/ovn/egressqos_test.go` runs the same reconciliation for IPv4, IPv6 and dual-stack and compares the database with `HaveDataIgnoringUUIDs`; an abbreviated copy is in [Ginkgo/Gomega Patterns](ginkgo-gomega.md#table-driven-tests).

---

## Plain Go Tables

### Case Slice and t.Run

From `go-controller/pkg/ovn/healthcheck/egressip_healthcheck_test.go`:

```go
func TestEgressIPHealthServerCheck(t *testing.T) {
    t.Parallel()

    testCases := []struct {
        name          string
        service       string
        expectedState grpc_health_v1.HealthCheckResponse_ServingStatus
    }{
        {
            name:          "egress ip service is serving",
            service:       serviceEgressIPNode,
            expectedState: grpc_health_v1.HealthCheckResponse_SERVING,
        },
        {
            name:          "unknown service is not serving",
            service:       "unknown-service",
            expectedState: grpc_health_v1.HealthCheckResponse_NOT_SERVING,
        },
        {
            name:          "empty service is not serving",
            service:       "",
            expectedState: grpc_health_v1.HealthCheckResponse_NOT_SERVING,
        },
    }

    server := healthServer{}
    for _, tc := range testCases {
        t.Run(tc.name, func(t *testing.T) {
            t.Parallel()

            response, err := server.Check(context.Background(), &grpc_health_v1.HealthCheckRequest{Service: tc.service})
            if err != nil {
                t.Fatalf("expected no error, got %v", err)
            }
            if response.GetStatus() != tc.expectedState {
                t.Fatalf("expected status %s, got %s", tc.expectedState, response.GetStatus())
            }
        })
    }
}
```

The subtest name is the case name. To run one case, pass the test and the case name to `-run`, with spaces replaced by underscores. From `go-controller/`:

```bash
go test ./pkg/ovn/healthcheck/ -run 'TestEgressIPHealthServerCheck/unknown_service_is_not_serving'
```

`t.Parallel()` is safe here because the cases share no mutable state. Most tests in the repository change the global `config` package and do not run in parallel.

### One Harness per Case

Tests of code that writes to OVSDB put the initial and the expected database in the case and start a new [OVSDB test harness](ovsdb-harness.md) in every subtest. Abbreviated from `go-controller/pkg/ovn/copp_test.go`:

```go
func TestEnsureDefaultCOPP(t *testing.T) {
    // ...
    tests := []struct {
        desc         string
        expectErr    bool
        initialNbdb  libovsdbtest.TestSetup
        expectedNbdb libovsdbtest.TestSetup
    }{
        // ...
        {
            desc:      "updates existing named COPP",
            expectErr: false,
            initialNbdb: libovsdbtest.TestSetup{
                NBData: existingNamedCOPPNBData,
            },
            expectedNbdb: libovsdbtest.TestSetup{
                NBData: expectedNBData,
            },
        },
        // ...
    }
    for _, tt := range tests {
        t.Run(tt.desc, func(t *testing.T) {
            nbClient, cleanup, err := libovsdbtest.NewNBTestHarness(tt.initialNbdb, nil)
            if err != nil {
                t.Fatalf("test: \"%s\" failed to set up test harness: %v", tt.desc, err)
            }
            t.Cleanup(cleanup.Cleanup)

            _, err = EnsureDefaultCOPP(nbClient)
            if err != nil && !tt.expectErr {
                t.Fatal(fmt.Errorf("EnsureDefaultCOPP() error = %v", err))
            }

            matcher := libovsdbtest.HaveData(tt.expectedNbdb.NBData)
            success, err := matcher.Match(nbClient)
            // ...
        })
    }
}
```

`t.Cleanup` stops the harness when the subtest ends. The matcher is called directly through its `Match` method because the test has no Gomega fail handler; tests that create one with `gomega.NewWithT(t)` use `g.Expect(nbClient).To(...)` instead. The tests of the ops package have the same shape, see [libovsdb Operations](../integration/libovsdb-operations.md#testing-libovsdb-operations).

---

## When to Use a Table

The guidance in the AGENTS.md file at the repository root ("Test organization and reuse") is to prefer a named table case when the setup, lifecycle and assertions fit naturally, and a separate test otherwise.

A table fits when:

- The cases differ in data only: inputs, configuration, expected result.
- Every case starts from fresh state and has a descriptive name.
- A failing case can be identified from its name and message alone.

Use separate tests when:

- A case needs its own setup, lifecycle or synchronization.
- The table body accumulates mode flags and conditional branches to accommodate cases that do not really share logic.
- Cases would depend on state left behind by earlier ones. One lifecycle, such as failure followed by recovery, is one test with sequential steps.

---

## Best Practices

### 1. Name the Case After the Behavior

Entry and case names end up in the spec or subtest name, which is what a CI failure shows and what a focus expression or `-run` selects. `"repeated leading slashes are trimmed"` says what is expected; `"test 3"` does not.

### 2. Keep the Argument List Readable

Order positional parameters as inputs followed by expectations. When entries become long lists of unnamed booleans and strings, switch to a struct parameter as in [Struct Parameters](#struct-parameters).

### 3. Keep Failure Cases Distinct

Assert which error a failure case produces (`MatchError`, an expected message field), not only that an error occurred. When valid and invalid inputs need different assertions, use two tables.

### 4. Do Not Share State Between Cases

Reset globals in `BeforeEach`/`AfterEach` (or `t.Cleanup`) and build fixtures per case. Entry arguments are evaluated once, when the spec tree is built, so a pointer or slice passed to an `Entry` is the same object every time the entry runs, and variables assigned in `BeforeEach` are not yet set when the arguments are evaluated.

### 5. Do Not Commit Focused or Pending Entries

`FEntry` runs only the focused entries and `PEntry` marks an entry as pending. Both are useful while debugging; select specs from the command line instead, as described in [Ginkgo/Gomega Patterns](ginkgo-gomega.md#focus-and-skip).

---

## Quick Reference

| Component | Purpose |
|-----------|---------|
| `DescribeTable(description, func, entries...)` | One spec per entry |
| `DescribeTableSubtree(description, func, entries...)` | One container per entry; the function holds `It` blocks |
| `Entry(description, args...)` | A case |
| `FEntry` / `PEntry` | Focused / pending case |
| `t.Run(name, func(t *testing.T) { ... })` | Subtest per case in plain Go tests |

---

## See Also

- [Ginkgo/Gomega Patterns](ginkgo-gomega.md) - Framework basics and running tests
- [OVSDB Test Harness](ovsdb-harness.md) - In-memory OVSDB server and database matchers
- [libovsdb Operations](../integration/libovsdb-operations.md) - Table-driven tests of the ops package
- [Ginkgo Table Specs](https://onsi.github.io/ginkgo/#table-specs) - Official documentation

<!-- code-validated: d1130b92a 2026-12-01 -->
