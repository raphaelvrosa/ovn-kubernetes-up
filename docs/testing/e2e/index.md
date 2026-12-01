---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# E2E Testing Patterns

> **Test Location**: `test/e2e/`
> **Framework**: Ginkgo v2 + Kubernetes E2E Framework
> **Infrastructure**: KIND (Kubernetes in Docker)

How to set up a cluster and run the tests is described in the
[local testing guide](../../developer-guide/local_testing_guide.md). This page
describes how the tests are written.

---

## Overview

**End-to-End (E2E) tests** validate OVN-Kubernetes behavior in a real Kubernetes cluster. Unlike unit tests, E2E tests run against an actual cluster and verify complete user-facing workflows.

**Key Characteristics**:
- Real Kubernetes cluster (KIND-based)
- Multi-node scenarios
- Real network traffic validation
- External container testing
- Full controller integration

**Test Organization**:
```
test/
├── Makefile                     # control-plane, shard-*, conformance, test-crd targets
├── scripts/                     # e2e-cp.sh, e2e-kind.sh, install-kind.sh, ...
├── crd-integration/             # CRD admission tests (envtest, no cluster)
└── e2e/                         # A single Go package and Ginkgo suite
    ├── e2e_suite_test.go        # Suite setup (TestMain, BeforeSuite, TestE2E)
    ├── util.go, e2e.go          # Common helpers (wrappedTestFramework, pod creation, ...)
    ├── service.go               # Service E2E tests
    ├── pod.go                   # Pod networking E2E tests
    ├── egressip.go              # EgressIP E2E tests
    ├── ...                      # Additional feature tests
    ├── feature/                 # Feature labels
    ├── label/                   # Label construction
    ├── images/                  # Test image names
    ├── infraprovider/           # Infrastructure abstraction
    │   ├── api/                 # Provider interface
    │   ├── engine/              # Container engine helpers
    │   └── providers/kind/      # KIND-specific implementation
    └── deploymentconfig/        # Deployment abstraction
        ├── api/
        └── configs/kind/        # KIND configuration
```

CRD admission behavior (defaulting, validation, CEL rules) is not tested here
but in `test/crd-integration/`; see
[CRD integration tests](../../developer-guide/local_testing_guide.md#crd-integration-tests).

---

## E2E Test Structure

### Suite Setup

The suite is set up in `test/e2e/e2e_suite_test.go`:

```go
var _ = ginkgo.BeforeSuite(func() {
    // Make sure the framework's kubeconfig is set.
    gomega.Expect(framework.TestContext.KubeConfig).NotTo(gomega.Equal(""))

    // Preload e2e test images into the cluster
    infraprovider.Get().PreloadImages(deploymentconfig.Get().GetRequiredImages())

    _, err := framework.LoadClientset()
    framework.ExpectNoError(err)
    config, err := framework.LoadConfig()
    framework.ExpectNoError(err)
    client, err := clientset.NewForConfig(config)
    framework.ExpectNoError(err, "k8 clientset is required to list nodes")

    // Skipped for the DPU Uplink e2e environment
    err = allocators.InitPrimaryIPAllocator(client.CoreV1().Nodes())
    framework.ExpectNoError(err, "failed to initialize node primary IP allocator")
})

func TestE2E(t *testing.T) {
    // ...
    gomega.RegisterFailHandler(framework.Fail)
    ginkgo.RunSpecs(t, "E2E Suite", label.ComponentName())
}
```

**What BeforeSuite does**:
1. Checks that a kubeconfig was given to the test framework
2. Preloads the test images into the cluster
3. Initializes a Kubernetes client
4. Initializes the allocator of node primary network IPs used by tests

### Test Framework Pattern

E2E tests use the `wrappedTestFramework()` helper:

```go
var _ = ginkgo.Describe("Services", feature.Service, func() {
    f := wrappedTestFramework("services")

    var (
        cs          clientset.Interface
        providerCtx infraapi.Context
    )

    ginkgo.BeforeEach(func() {
        cs = f.ClientSet
        providerCtx = infraprovider.Get().NewTestContext()
    })

    ginkgo.It("should create a ClusterIP service", func() {
        // Test implementation
    })
})
```

`wrappedTestFramework` returns a Kubernetes `*framework.Framework` with
privileged pod security, so tests get:

- `f.ClientSet` - Kubernetes client
- `f.Namespace` - Isolated test namespace (auto-created, auto-cleaned)
- `f.DynamicClient` - Dynamic K8s client for CRDs

It also registers a `JustAfterEach` that, when a spec fails or a coredump is
found, copies the OVS and OVN database files of every node to
`/var/log/e2e-dbs/` on that node, and aborts the suite if a coredump is found.

---

## Infrastructure Provider (KIND)

### Overview

E2E tests run on **KIND (Kubernetes in Docker)** clusters. `TestMain` selects
the KIND infrastructure provider and deployment configuration:

```go
func TestMain(m *testing.M) {
    // Register test flags, then parse flags.
    handleFlags()
    ProcessTestContextAndSetupLogging()

    infraprovider.Set(infraproviderkind.New())
    // ...
    deploymentconfig.Set(deploymentkind.New(restConfig))
    // ...
    os.Exit(m.Run())
}
```

### Infrastructure API

The `infraprovider` package abstracts infrastructure operations:

```go
import (
    "github.com/ovn-kubernetes/ovn-kubernetes/test/e2e/images"
    "github.com/ovn-kubernetes/ovn-kubernetes/test/e2e/infraprovider"
    infraapi "github.com/ovn-kubernetes/ovn-kubernetes/test/e2e/infraprovider/api"
)

// Per-test context: everything created through it is removed after the test
providerCtx := infraprovider.Get().NewTestContext()

// The network the cluster nodes are attached to
primaryProviderNetwork, err := infraprovider.Get().PrimaryNetwork()

// Create an external container (runs outside the cluster)
externalContainerPort := infraprovider.Get().GetExternalContainerPort()
externalContainer := infraapi.ExternalContainer{
    Name:    "echo-server",
    Image:   images.AgnHost(),
    Network: primaryProviderNetwork,
    CmdArgs: getAgnHostHTTPPortBindCMDArgs(externalContainerPort),
    ExtPort: externalContainerPort,
}
externalContainer, err = providerCtx.CreateExternalContainer(externalContainer)

// Execute commands in the external container
output, err := infraprovider.Get().ExecExternalContainerCommand(
    externalContainer,
    []string{"ip", "addr", "show"},
)
```

**Why external containers?**
- Simulate external services (outside cluster)
- Test egress traffic scenarios
- Test ingress from non-cluster sources
- Validate PMTUD (Path MTU Discovery)

---

## Common E2E Test Patterns

### Pattern 1: Pod Connectivity Tests

Test pod-to-pod communication:

```go
ginkgo.It("should allow pod-to-pod communication", func() {
    namespace := f.Namespace.Name

    ginkgo.By("Creating server pod")
    serverPod := e2epod.NewAgnhostPod(namespace, "server", nil, nil, nil, "netexec", "--http-port=8080")
    serverPod = e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Creating client pod")
    clientPod := e2epod.NewAgnhostPod(namespace, "client", nil, nil, nil)
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    ginkgo.By("Testing connectivity from client to server")
    serverIP := serverPod.Status.PodIP

    cmd := fmt.Sprintf("curl -s http://%s/hostname", net.JoinHostPort(serverIP, "8080"))
    stdout, err := e2epodoutput.RunHostCmdWithRetries(
        clientPod.Namespace,
        clientPod.Name,
        cmd,
        framework.Poll,
        60*time.Second,
    )
    framework.ExpectNoError(err)
    gomega.Expect(stdout).To(gomega.ContainSubstring("server"))
})
```

**Key helpers** (from `k8s.io/kubernetes/test/e2e/framework`):
- `e2epod.NewAgnhostPod` - Build a pod running the agnhost image
- `e2epod.NewPodClient(f).CreateSync` - Create pod, wait for it to be running, return the updated pod
- `e2epodoutput.RunHostCmdWithRetries` - Execute command in pod with retries

### Pattern 2: Service Testing

Test Kubernetes services:

```go
ginkgo.It("should create ClusterIP service and route traffic", func() {
    namespace := f.Namespace.Name
    serviceName := "test-service"

    ginkgo.By("Creating service")
    jig := e2eservice.NewTestJig(f.ClientSet, namespace, serviceName)

    service, err := jig.CreateTCPService(context.TODO(), func(svc *v1.Service) {
        svc.Spec.Type = v1.ServiceTypeClusterIP
        svc.Spec.Ports = []v1.ServicePort{{
            Name:       "http",
            Protocol:   v1.ProtocolTCP,
            Port:       80,
            TargetPort: intstr.FromInt32(8080),
        }}
    })
    framework.ExpectNoError(err)

    ginkgo.By("Creating backend pod")
    serverPod := e2epod.NewAgnhostPod(namespace, "backend", nil, nil, nil, "netexec", "--http-port=8080")
    serverPod.Labels = jig.Labels  // Match service selector
    e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Testing service connectivity")
    clientPod := e2epod.NewAgnhostPod(namespace, "client", nil, nil, nil)
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    cmd := fmt.Sprintf("curl -s http://%s/hostname", net.JoinHostPort(service.Spec.ClusterIP, "80"))

    gomega.Eventually(func() string {
        stdout, _ := e2epodoutput.RunHostCmd(
            clientPod.Namespace,
            clientPod.Name,
            cmd,
        )
        return stdout
    }, 60*time.Second, 2*time.Second).Should(gomega.ContainSubstring("backend"))
})
```

**Service patterns**:
- Use `e2eservice.NewTestJig` for service creation
- The jig generates labels and uses them as the service selector
- Set `serverPod.Labels = jig.Labels` to select pod
- Use `Eventually` for service readiness

### Pattern 3: External Container Tests

Test pod-to-external communication:

```go
var _ = ginkgo.Describe("External connectivity", func() {
    f := wrappedTestFramework("external")

    var providerCtx infraapi.Context

    ginkgo.BeforeEach(func() {
        providerCtx = infraprovider.Get().NewTestContext()
    })

    ginkgo.It("allows pod to external traffic", func() {
        ginkgo.By("Creating external server")
        primaryProviderNetwork, err := infraprovider.Get().PrimaryNetwork()
        framework.ExpectNoError(err, "failed to get primary network")

        externalContainerPort := infraprovider.Get().GetExternalContainerPort()
        externalContainer := infraapi.ExternalContainer{
            Name:    "external-server",
            Image:   images.AgnHost(),
            Network: primaryProviderNetwork,
            CmdArgs: getAgnHostHTTPPortBindCMDArgs(externalContainerPort),
            ExtPort: externalContainerPort,
        }
        externalContainer, err = providerCtx.CreateExternalContainer(externalContainer)
        framework.ExpectNoError(err, "external container %s must be created", externalContainer.Name)

        ginkgo.By("Creating client pod")
        clientPod := e2epod.NewAgnhostPod(f.Namespace.Name, "client", nil, nil, nil)
        e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

        ginkgo.By("Testing connectivity to external container")
        // Use GetIPv6() on an IPv6-only cluster
        cmd := fmt.Sprintf("curl -s http://%s/hostname",
            net.JoinHostPort(externalContainer.GetIPv4(), externalContainer.GetPortStr()))

        _, err = e2epodoutput.RunHostCmdWithRetries(
            clientPod.Namespace,
            clientPod.Name,
            cmd,
            framework.Poll,
            60*time.Second,
        )
        framework.ExpectNoError(err)
    })
})
```

**External container workflow**:
1. Create `providerCtx` in `BeforeEach`
2. Get a port with `GetExternalContainerPort()` and create the external container with `CreateExternalContainer()`
3. Get container IP (`GetIPv4()` / `GetIPv6()`)
4. Test connectivity from pod to external IP
5. The container is removed with the test context after the test

### Pattern 4: Multi-Node Tests

Test traffic across nodes:

```go
ginkgo.It("should route traffic between nodes", func() {
    ginkgo.By("Selecting schedulable nodes")
    nodes, err := e2enode.GetBoundedReadySchedulableNodes(
        context.TODO(),
        f.ClientSet,
        2,
    )
    framework.ExpectNoError(err)
    if len(nodes.Items) < 2 {
        e2eskipper.Skipf("Test requires at least 2 schedulable nodes")
    }

    node1 := nodes.Items[0].Name
    node2 := nodes.Items[1].Name

    ginkgo.By("Creating server pod on node1")
    serverPod := e2epod.NewAgnhostPod(f.Namespace.Name, "server", nil, nil, nil)
    serverPod.Spec.NodeName = node1  // Pin to node
    serverPod = e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Creating client pod on node2")
    clientPod := e2epod.NewAgnhostPod(f.Namespace.Name, "client", nil, nil, nil)
    clientPod.Spec.NodeName = node2  // Pin to different node
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    ginkgo.By("Testing cross-node connectivity")
    cmd := fmt.Sprintf("ping -c 3 %s", serverPod.Status.PodIP)

    _, err = e2epodoutput.RunHostCmdWithRetries(
        clientPod.Namespace,
        clientPod.Name,
        cmd,
        framework.Poll,
        60*time.Second,
    )
    framework.ExpectNoError(err)
})
```

**Multi-node patterns**:
- Use `e2enode.GetBoundedReadySchedulableNodes` to get nodes
- Set `pod.Spec.NodeName` to pin pods to specific nodes
- Validate cross-node routing, tunnel encapsulation

### Pattern 5: Network Policy Tests

Test NetworkPolicy enforcement:

```go
ginkgo.It("should enforce NetworkPolicy", func() {
    namespace := f.Namespace.Name

    ginkgo.By("Creating server pod with label app=server")
    serverPod := e2epod.NewAgnhostPod(namespace, "server", nil, nil, nil, "netexec", "--http-port=8080")
    serverPod.Labels = map[string]string{"app": "server"}
    serverPod = e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Creating client pod")
    clientPod := e2epod.NewAgnhostPod(namespace, "client", nil, nil, nil)
    clientPod.Labels = map[string]string{"app": "client"}
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    ginkgo.By("Verifying connectivity before NetworkPolicy")
    cmd := fmt.Sprintf("curl -s --max-time 5 http://%s", net.JoinHostPort(serverPod.Status.PodIP, "8080"))
    _, err := e2epodoutput.RunHostCmd(clientPod.Namespace, clientPod.Name, cmd)
    framework.ExpectNoError(err, "connectivity should work before policy")

    ginkgo.By("Creating NetworkPolicy denying ingress")
    np := &networkingv1.NetworkPolicy{
        ObjectMeta: metav1.ObjectMeta{
            Name:      "deny-ingress",
            Namespace: namespace,
        },
        Spec: networkingv1.NetworkPolicySpec{
            PodSelector: metav1.LabelSelector{
                MatchLabels: map[string]string{"app": "server"},
            },
            PolicyTypes: []networkingv1.PolicyType{
                networkingv1.PolicyTypeIngress,
            },
            Ingress: []networkingv1.NetworkPolicyIngressRule{},  // Deny all
        },
    }
    _, err = f.ClientSet.NetworkingV1().NetworkPolicies(namespace).Create(
        context.TODO(),
        np,
        metav1.CreateOptions{},
    )
    framework.ExpectNoError(err)

    ginkgo.By("Verifying connectivity is blocked after NetworkPolicy")
    gomega.Eventually(func() error {
        _, err := e2epodoutput.RunHostCmd(clientPod.Namespace, clientPod.Name, cmd)
        return err
    }, 30*time.Second, 2*time.Second).Should(gomega.HaveOccurred())
    gomega.Consistently(func() error {
        _, err := e2epodoutput.RunHostCmd(clientPod.Namespace, clientPod.Name, cmd)
        return err
    }, 10*time.Second, 2*time.Second).Should(gomega.HaveOccurred())
})
```

**NetworkPolicy patterns**:
- Test connectivity **before** and **after** policy creation
- Use `Eventually` to wait until the policy takes effect
- Use `Consistently` to verify persistent blocking

---

## Feature Labels

E2E tests use feature labels, defined in `test/e2e/feature/features.go`, for organization and filtering:

```go
import "github.com/ovn-kubernetes/ovn-kubernetes/test/e2e/feature"

var _ = ginkgo.Describe("e2e egress IP validation", feature.EgressIP, func() {
    // Tests labeled Feature:EgressIP
})

var _ = ginkgo.Describe("Services", feature.Service, func() {
    // Tests labeled Feature:Service
})
```

Each label has the form `Feature:<Name>`.

**Common feature labels**:
- `feature.Service` - Service tests
- `feature.EgressIP` - EgressIP tests
- `feature.EgressFirewall` - EgressFirewall tests
- `feature.NetworkPolicy` - NetworkPolicy tests
- `feature.AdminNetworkPolicy` - ANP tests
- `feature.MultiHoming` - Multi-homing tests
- `feature.RouteAdvertisements` - BGP/route advertisement
- `feature.NetworkSegmentation` - Network segmentation

`test/scripts/e2e-cp.sh` builds a Ginkgo label filter from these labels
depending on the features enabled in the cluster (for example it excludes
`Feature:PersistentIPs` unless `OVN_ENABLE_PERSISTENT_IPS=true`). When invoking
the test binary directly, pass the filter yourself, for example
`-ginkgo.label-filter='Feature:EgressIP'`.

---

## Running E2E Tests

The authoritative instructions, including the environment variables that
select cluster features, are in the
[local testing guide](../../developer-guide/local_testing_guide.md). In short:

### Prerequisites

Deploy a KIND cluster with OVN-Kubernetes (see
[OVN-Kubernetes KinD Setup](../../installation/launching-ovn-kubernetes-on-kind.md)):

```bash
cd contrib
./kind.sh
```

### Run All E2E Tests

```bash
cd test
make control-plane
```

This runs `test/scripts/e2e-cp.sh`, which runs `go test` in `test/e2e` against
the existing cluster (`KUBECONFIG`, default `${HOME}/ovn.conf`). It does not
create or delete the cluster. The script skips the suites whose feature is not
enabled through the corresponding environment variable, and some suites only
run when requested explicitly through `WHAT`.

### Run Specific Tests

```bash
cd test

# Run the specs whose text matches (used as the Ginkgo focus)
make control-plane WHAT="should be able to send multicast UDP traffic between nodes"
```

### Upstream Kubernetes Tests

```bash
cd test
make shard-network       # Kubernetes e2e network tests
make shard-conformance   # Kubernetes conformance tests
make conformance
```

These targets run the upstream Kubernetes `e2e.test` binary, not the specs in
`test/e2e`.

### Parallel Execution

`e2e-cp.sh` runs the suite with `go test`, which executes the specs serially
in one process. The only exception is the EVPN lane (`ENABLE_EVPN=true`), which
runs through `go tool ginkgo run -procs=3`.

---

## Debugging E2E Tests

### Inspect Cluster State

When test fails, inspect cluster:

```bash
# Get pods
kubectl get pods -A

# Get OVN-Kubernetes logs
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller
kubectl logs -n ovn-kubernetes <ovnkube-control-plane-pod>

# Get events
kubectl get events -A --sort-by='.lastTimestamp'

# Describe failing resources
kubectl describe pod <pod-name> -n <namespace>
```

See also the [debugging guide](../../developer-guide/debugging.md).

### Collect Test Artifacts

- JUnit reports are written to `test/_artifacts` (`E2E_REPORT_DIR`).
- On a spec failure, `wrappedTestFramework` copies the OVS and OVN database
  files to `/var/log/e2e-dbs/` on each node.
- The `-report-path` flag of the suite (default `/tmp/kind/logs`) is the
  directory used by the specs that dump additional failure information.
- Coredumps are looked up in `/tmp/kind/logs/coredumps`.

### Use Focus for Quick Iteration

```go
// Mark a container with FDescribe for focus
var _ = ginkgo.FDescribe("Services", func() {
    // Only this container runs
})

// Or FIt for single test
ginkgo.FIt("should create service", func() {
    // Only this test runs
})

// Remember to remove F prefix before committing!
```

---

## Common E2E Helpers

### Pod Helpers

```go
// Build agnhost pod
pod := e2epod.NewAgnhostPod(namespace, name, nil, nil, nil)

// Create and wait for it to be running
pod = e2epod.NewPodClient(f).CreateSync(context.TODO(), pod)

// Execute command in pod
output, err := e2epodoutput.RunHostCmd(namespace, podName, command)

// Execute with retries
output, err := e2epodoutput.RunHostCmdWithRetries(
    namespace,
    podName,
    command,
    interval,
    timeout,
)

// Wait for pod Running
err := e2epod.WaitForPodRunningInNamespace(context.TODO(), f.ClientSet, pod)
```

### Service Helpers

```go
// Create service jig
jig := e2eservice.NewTestJig(f.ClientSet, namespace, serviceName)

// Create TCP service
svc, err := jig.CreateTCPService(context.TODO(), func(s *v1.Service) {
    s.Spec.Type = v1.ServiceTypeClusterIP
})

// Create UDP service
svc, err := jig.CreateUDPService(context.TODO(), nil)
```

### Node Helpers

```go
// Get schedulable nodes
nodes, err := e2enode.GetReadySchedulableNodes(context.TODO(), f.ClientSet)

// Get bounded number of nodes
nodes, err := e2enode.GetBoundedReadySchedulableNodes(
    context.TODO(),
    f.ClientSet,
    3,  // Get up to 3 nodes
)

// Get node by name
node, err := f.ClientSet.CoreV1().Nodes().Get(
    context.TODO(),
    nodeName,
    metav1.GetOptions{},
)
```

### Connectivity Helpers

```go
// Check TCP connectivity
cmd := fmt.Sprintf("curl -s --max-time 5 http://%s", net.JoinHostPort(ip, port))
output, err := e2epodoutput.RunHostCmd(namespace, podName, cmd)

// Ping test
cmd := fmt.Sprintf("ping -c 3 %s", ip)
_, err := e2epodoutput.RunHostCmd(namespace, podName, cmd)
```

---

## Best Practices

### 1. Use Eventually for Async Operations

```go
// ✅ Good: Wait for condition
gomega.Eventually(func() bool {
    pod, err := f.ClientSet.CoreV1().Pods(namespace).Get(
        context.TODO(),
        podName,
        metav1.GetOptions{},
    )
    return err == nil && pod.Status.Phase == v1.PodRunning
}, 60*time.Second, 2*time.Second).Should(gomega.BeTrue())

// ❌ Bad: Sleep and hope
time.Sleep(30 * time.Second)
```

### 2. Clean Up Resources

```go
// Namespaces created by the framework are deleted by the framework.

// Infrastructure created through the provider test context (external
// containers, networks, attachments) is removed with the context. Additional
// cleanup can be registered on it:
providerCtx.AddCleanUpFn(func() error {
    // ...
    return nil
})

// Cluster-scoped objects need explicit cleanup
ginkgo.DeferCleanup(func() {
    // ...
})
```

### 3. Descriptive Test Names

```go
// ✅ Good: Clear intent
ginkgo.It("should route traffic from pod to ClusterIP service", func() {})

// ❌ Bad: Unclear
ginkgo.It("test1", func() {})
```

### 4. Use Ginkgo.By for Test Steps

```go
ginkgo.It("should create and access service", func() {
    ginkgo.By("Creating service")
    // Service creation

    ginkgo.By("Creating backend pod")
    // Pod creation

    ginkgo.By("Testing connectivity")
    // Connectivity test
})
```

### 5. Check Both IPv4 and IPv6

```go
// ✅ Good: Handle dual-stack
if isIPv4Supported(f.ClientSet) {
    // Test IPv4
}

if isIPv6Supported(f.ClientSet) {
    // Test IPv6
}

// ❌ Bad: Assume IPv4 only
serverIP := pod.Status.PodIP
```

### 6. Use Consistent Timeouts

```go
const (
    retryInterval = 1 * time.Second
    retryTimeout  = 40 * time.Second
)

gomega.Eventually(func() bool {
    // Check condition
}, retryTimeout, retryInterval).Should(gomega.BeTrue())
```

### 7. Make Sure a CI Lane Runs the Test

A new spec is only useful if a CI lane selects it with its prerequisites
enabled. Trace the lane in `.github/workflows/` through `test/Makefile` and
`test/scripts/` to the spec: focus and skip expressions, feature labels and
cluster feature flags.

---

## E2E Test Catalog

A list of the E2E tests is generated from the sources in `test/e2e`:

📋 **[E2E Test Catalog](TEST_CATALOG.md)** - Generated test inventory

**Regenerate catalog**:
```bash
python3 docs/scripts/generate-e2e-catalog.py
```

By default the script overwrites the catalog page and its JSON companion in
`docs/testing/e2e`; use `--output-dir` to write elsewhere.

---

## Summary

| Pattern | Use Case | Example |
|---------|----------|---------|
| **Pod Connectivity** | Pod-to-pod communication | `e2epod.NewAgnhostPod` |
| **Service Testing** | ClusterIP, NodePort, LoadBalancer | `e2eservice.NewTestJig` |
| **External Containers** | Pod-to-external, egress testing | `CreateExternalContainer()` |
| **Multi-Node** | Cross-node routing | Pin pods with `NodeName` |
| **Network Policy** | Policy enforcement | Create policy, test before/after |
| **Feature Labels** | Organize tests by feature | `feature.EgressIP` |

---

## See Also

- [Local testing guide](../../developer-guide/local_testing_guide.md) - Cluster setup and how to run the tests
- [E2E Test Catalog](TEST_CATALOG.md) - Generated test inventory
- [Unit Testing Patterns](../unit/ginkgo-gomega.md) - Ginkgo/Gomega fundamentals
- [Integration Testing](../integration/index.md) - Controller tests against an in-memory OVSDB server
- [KIND Documentation](https://kind.sigs.k8s.io/) - Kubernetes in Docker
- [Kubernetes E2E Framework](https://github.com/kubernetes/kubernetes/tree/master/test/e2e/framework) - Upstream framework

<!-- code-validated: d1130b92a 2026-12-01 -->
