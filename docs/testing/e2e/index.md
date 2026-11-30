---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# E2E Testing Patterns

> **Last Updated**: 2026-04-17
> **Test Location**: `test/e2e/`
> **Framework**: Ginkgo v2 + Kubernetes E2E Framework
> **Infrastructure**: KIND (Kubernetes in Docker)
> **Test Suites**: 80 suites covering 22 features

---

## Overview

**End-to-End (E2E) tests** validate OVN-Kubernetes behavior in a real Kubernetes cluster. Unlike unit and integration tests, E2E tests run against an actual cluster and verify complete user-facing workflows.

**Key Characteristics**:
- Real Kubernetes cluster (KIND-based)
- Multi-node scenarios (3+ node clusters)
- Real network traffic validation
- External container testing
- Full controller integration

**Test Organization**:
```
test/e2e/
├── e2e_suite_test.go           # Suite setup (BeforeSuite, TestMain)
├── e2e.go                       # Common helpers (pod creation, connectivity checks)
├── service.go                   # Service E2E tests
├── pod.go                       # Pod networking E2E tests
├── egressip.go                  # EgressIP E2E tests
├── networkpolicy.go             # Network Policy E2E tests
└── ...                          # Additional feature tests

infraprovider/                   # Infrastructure abstraction
├── providers/kind/              # KIND-specific implementation
└── api/                         # Provider interface

deploymentconfig/                # Deployment abstraction
└── configs/kind/                # KIND configuration
```

---

## E2E Test Structure

### Suite Setup

All E2E tests use a common suite setup pattern:

```go
package e2e

import (
    "testing"
    "github.com/onsi/ginkgo/v2"
    "github.com/onsi/gomega"
    "k8s.io/kubernetes/test/e2e/framework"
)

var _ = ginkgo.BeforeSuite(func() {
    // Verify kubeconfig is set
    gomega.Expect(framework.TestContext.KubeConfig).NotTo(gomega.Equal(""))

    // Load K8s clientset
    _, err := framework.LoadClientset()
    framework.ExpectNoError(err)

    // Initialize IP allocator for test IP ranges
    config, err := framework.LoadConfig()
    framework.ExpectNoError(err)
    client, err := clientset.NewForConfig(config)
    framework.ExpectNoError(err)

    err = ipalloc.InitPrimaryIPAllocator(client.CoreV1().Nodes())
    framework.ExpectNoError(err)
})

func TestE2E(t *testing.T) {
    gomega.RegisterFailHandler(framework.Fail)
    ginkgo.RunSpecs(t, "E2E Suite", label.ComponentName())
}
```

**What BeforeSuite does**:
1. Validates kubeconfig environment variable
2. Initializes Kubernetes client
3. Sets up IP allocator for test resources
4. Validates infrastructure provider (KIND)

### Test Framework Pattern

E2E tests use `wrappedTestFramework()` helper:

```go
var _ = ginkgo.Describe("Services", feature.Service, func() {
    f := wrappedTestFramework("services")

    var cs clientset.Interface

    ginkgo.BeforeEach(func() {
        cs = f.ClientSet
    })

    cleanupFn := func() {}

    ginkgo.AfterEach(func() {
        cleanupFn()
    })

    ginkgo.It("should create a ClusterIP service", func() {
        // Test implementation
    })
})
```

**What `wrappedTestFramework` provides**:
- `f.ClientSet` - Kubernetes client
- `f.Namespace` - Isolated test namespace (auto-created, auto-cleaned)
- `f.DynamicClient` - Dynamic K8s client for CRDs

**Cleanup Pattern**: Tests set `cleanupFn` to custom cleanup logic that runs in `AfterEach`.

---

## Infrastructure Provider (KIND)

### Overview

E2E tests run on **KIND (Kubernetes in Docker)** clusters:

```go
func TestMain(m *testing.M) {
    handleFlags()
    ProcessTestContextAndSetupLogging()

    // Verify KIND infrastructure
    if !infrakind.IsProvider() {
        klog.Fatal("Cluster provider must be KinD type")
    }
    infrastructure := infrakind.New()
    infraprovider.Set(infrastructure)

    os.Exit(m.Run())
}
```

### Infrastructure API

The `infraprovider` package abstracts infrastructure operations:

```go
import (
    "github.com/ovn-org/ovn-kubernetes/test/e2e/infraprovider"
    infraapi "github.com/ovn-org/ovn-kubernetes/test/e2e/infraprovider/api"
)

// Get infrastructure provider
provider := infraprovider.Get()

// Create test context
providerCtx := provider.NewTestContext()

// Create external container (runs in Docker)
externalContainer := infraapi.ExternalContainer{
    Name:    "echo-server",
    Image:   images.AgnHost(),
    Network: "kind",  // KIND Docker network
    CmdArgs: []string{"netexec", "--http-port", "8080"},
    ExtPort: 8080,
}
container, err := providerCtx.CreateExternalContainer(externalContainer)

// Execute commands in external container
output, err := provider.ExecExternalContainerCommand(
    container,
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
    serverPod := e2epod.NewAgnhostPod(namespace, "server", nil, nil, nil)
    e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Creating client pod")
    clientPod := e2epod.NewAgnhostPod(namespace, "client", nil, nil, nil)
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    ginkgo.By("Testing connectivity from client to server")
    serverIP := serverPod.Status.PodIP

    cmd := fmt.Sprintf("curl -s http://%s:8080/hostname", serverIP)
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

**Key helpers**:
- `e2epod.NewAgnhostPod()` - Create pod running agnhost image
- `e2epod.NewPodClient(f).CreateSync()` - Create pod and wait for Ready
- `e2epodoutput.RunHostCmdWithRetries()` - Execute command in pod with retries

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
            TargetPort: intstr.FromInt(8080),
        }}
    })
    framework.ExpectNoError(err)

    ginkgo.By("Creating backend pod")
    serverPod := e2epod.NewAgnhostPod(namespace, "backend", nil, nil, nil)
    serverPod.Labels = jig.Labels  // Match service selector
    e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Testing service connectivity")
    clientPod := e2epod.NewAgnhostPod(namespace, "client", nil, nil, nil)
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    svcIP := service.Spec.ClusterIP
    cmd := fmt.Sprintf("curl -s http://%s:80/hostname", svcIP)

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
- Use `e2eservice.NewTestJig()` for service creation
- Jig automatically generates labels and selectors
- Set `serverPod.Labels = jig.Labels` to select pod
- Use `Eventually` for service readiness

### Pattern 3: External Container Tests

Test pod-to-external communication:

```go
ginkgo.It("should connect to external service", func() {
    var externalContainer infraapi.ExternalContainer
    var providerCtx infraapi.Context

    ginkgo.BeforeEach(func() {
        providerCtx = infraprovider.Get().NewTestContext()
    })

    cleanupFn := func() {}

    ginkgo.AfterEach(func() {
        cleanupFn()
    })

    ginkgo.It("allows pod to external traffic", func() {
        ginkgo.By("Creating external server")
        providerNetwork, err := infraprovider.Get().PrimaryNetwork()
        framework.ExpectNoError(err)

        externalContainer = infraapi.ExternalContainer{
            Name:    "external-server",
            Image:   images.AgnHost(),
            Network: providerNetwork,
            CmdArgs: []string{"netexec", "--http-port", "8080"},
            ExtPort: 8080,
        }
        container, err := providerCtx.CreateExternalContainer(externalContainer)
        framework.ExpectNoError(err)

        externalIP := container.GetIPv4()
        gomega.Expect(externalIP).NotTo(gomega.BeEmpty())

        ginkgo.By("Creating client pod")
        clientPod := e2epod.NewAgnhostPod(f.Namespace.Name, "client", nil, nil, nil)
        e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

        ginkgo.By("Testing connectivity to external container")
        cmd := fmt.Sprintf("curl -s http://%s:8080/hostname", externalIP)

        stdout, err := e2epodoutput.RunHostCmdWithRetries(
            clientPod.Namespace,
            clientPod.Name,
            cmd,
            framework.Poll,
            60*time.Second,
        )
        framework.ExpectNoError(err)
        gomega.Expect(stdout).To(gomega.ContainSubstring("external-server"))
    })
})
```

**External container workflow**:
1. Create `providerCtx` in `BeforeEach`
2. Create external container with `CreateExternalContainer()`
3. Get container IP (`GetIPv4()` / `GetIPv6()`)
4. Test connectivity from pod to external IP
5. Container auto-cleanup on test completion

### Pattern 4: Multi-Node Tests

Test traffic across nodes:

```go
ginkgo.It("should route traffic between nodes", func() {
    ginkgo.By("Selecting 3 schedulable nodes")
    nodes, err := e2enode.GetBoundedReadySchedulableNodes(
        context.TODO(),
        f.ClientSet,
        3,
    )
    gomega.Expect(err).NotTo(gomega.HaveOccurred())
    gomega.Expect(len(nodes.Items)).To(gomega.BeNumerically(">", 2))

    node1 := nodes.Items[0].Name
    node2 := nodes.Items[1].Name

    ginkgo.By("Creating server pod on node1")
    serverPod := e2epod.NewAgnhostPod(f.Namespace.Name, "server", nil, nil, nil)
    serverPod.Spec.NodeName = node1  // Pin to node
    e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)

    ginkgo.By("Creating client pod on node2")
    clientPod := e2epod.NewAgnhostPod(f.Namespace.Name, "client", nil, nil, nil)
    clientPod.Spec.NodeName = node2  // Pin to different node
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    ginkgo.By("Testing cross-node connectivity")
    serverIP := serverPod.Status.PodIP
    cmd := fmt.Sprintf("ping -c 3 %s", serverIP)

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
- Use `e2enode.GetBoundedReadySchedulableNodes()` to get nodes
- Set `pod.Spec.NodeName` to pin pods to specific nodes
- Validate cross-node routing, tunnel encapsulation

### Pattern 5: Network Policy Tests

Test NetworkPolicy enforcement:

```go
ginkgo.It("should enforce NetworkPolicy", func() {
    namespace := f.Namespace.Name

    ginkgo.By("Creating server pod with label app=server")
    serverPod := e2epod.NewAgnhostPod(namespace, "server", nil, nil, nil)
    serverPod.Labels = map[string]string{"app": "server"}
    e2epod.NewPodClient(f).CreateSync(context.TODO(), serverPod)
    serverIP := serverPod.Status.PodIP

    ginkgo.By("Creating client pod")
    clientPod := e2epod.NewAgnhostPod(namespace, "client", nil, nil, nil)
    clientPod.Labels = map[string]string{"app": "client"}
    e2epod.NewPodClient(f).CreateSync(context.TODO(), clientPod)

    ginkgo.By("Verifying connectivity before NetworkPolicy")
    cmd := fmt.Sprintf("curl -s --max-time 5 http://%s:8080", serverIP)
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

    ginkgo.By("Verifying connectivity blocked after NetworkPolicy")
    gomega.Consistently(func() error {
        _, err := e2epodoutput.RunHostCmd(clientPod.Namespace, clientPod.Name, cmd)
        return err
    }, 10*time.Second, 2*time.Second).Should(gomega.HaveOccurred())
})
```

**NetworkPolicy patterns**:
- Test connectivity **before** and **after** policy creation
- Use `Consistently` to verify persistent blocking
- Use `Eventually` to verify policy application takes effect

---

## Feature Labels

E2E tests use feature labels for organization and filtering:

```go
import "github.com/ovn-org/ovn-kubernetes/test/e2e/feature"

var _ = ginkgo.Describe("EgressIP", feature.EgressIP, func() {
    // Tests labeled with EgressIP feature
})

var _ = ginkgo.Describe("Services", feature.Service, func() {
    // Tests labeled with Service feature
})
```

**Common feature labels**:
- `feature.Service` - Service tests
- `feature.EgressIP` - EgressIP tests
- `feature.EgressFirewall` - EgressFirewall tests
- `feature.NetworkPolicy` - NetworkPolicy tests
- `feature.AdminNetworkPolicy` - ANP tests
- `feature.MultiNetworkPolicy` - Multi-network policy
- `feature.RouteAdvertisements` - BGP/route advertisement
- `feature.NetworkSegmentation` - Network segmentation

**Run tests by feature**:
```bash
# Run only EgressIP tests
ginkgo --label-filter="EgressIP" test/e2e

# Run Service and NetworkPolicy tests
ginkgo --label-filter="Service || NetworkPolicy" test/e2e
```

---

## Running E2E Tests

### Prerequisites

```bash
# Install KIND
GO111MODULE="on" go install sigs.k8s.io/kind@latest

# Install kubectl
# Follow: https://kubernetes.io/docs/tasks/tools/install-kubectl/

# Build OVN-Kubernetes images
make
```

### Run All E2E Tests

```bash
# Run all E2E tests (creates KIND cluster)
make test-e2e
```

**What happens**:
1. Creates KIND cluster (3 nodes by default)
2. Builds OVN-Kubernetes images
3. Deploys OVN-Kubernetes to cluster
4. Runs Ginkgo E2E test suite
5. Collects logs on failure
6. Tears down cluster

### Run Specific Tests

```bash
# Run tests matching pattern
ginkgo --focus="Services" test/e2e

# Run tests by feature label
ginkgo --label-filter="EgressIP" test/e2e

# Run single test
ginkgo --focus="should create ClusterIP service" test/e2e

# Skip slow tests
ginkgo --skip="slow" test/e2e
```

### Run Against Existing Cluster

```bash
# Set kubeconfig
export KUBECONFIG=/path/to/kubeconfig

# Run E2E tests
ginkgo -v test/e2e
```

### Parallel Execution

```bash
# Run with parallelism (4 processes)
ginkgo -p -procs=4 test/e2e

# Note: Not all tests support parallelism
```

---

## Debugging E2E Tests

### Enable Verbose Output

```bash
# Verbose Ginkgo output
ginkgo -v test/e2e

# Extra verbose (trace level)
ginkgo -vv test/e2e
```

### Inspect Cluster State

When test fails, inspect cluster:

```bash
# Get pods
kubectl get pods -A

# Get OVN logs
kubectl logs -n ovn-kubernetes ovnkube-master-xxxxx -c ovnkube-master

# Get events
kubectl get events -A --sort-by='.lastTimestamp'

# Describe failing resources
kubectl describe pod <pod-name> -n <namespace>
```

### Collect Test Logs

E2E framework auto-collects logs on failure:

```bash
# Logs written to: /tmp/kind/logs
ls /tmp/kind/logs/
```

**Collected artifacts**:
- Pod logs
- OVN database dumps (NBDB, SBDB)
- Node logs
- Kernel logs
- OVS logs

### Use Focus for Quick Iteration

```bash
# Mark test with FDescribe for focus
var _ = ginkgo.FDescribe("Services", func() {
    // Only this suite runs
})

# Or FIt for single test
ginkgo.FIt("should create service", func() {
    // Only this test runs
})

# Remember to remove F prefix before committing!
```

### Pause Test for Manual Inspection

```go
ginkgo.It("should test something", func() {
    // Create resources
    pod := createPod()

    // Pause for manual inspection
    fmt.Println("Press enter to continue...")
    fmt.Scanln()

    // Continue test
    validatePod(pod)
})
```

---

## Common E2E Helpers

### Pod Helpers

```go
// Create agnhost pod
pod := e2epod.NewAgnhostPod(namespace, name, nil, nil, nil)

// Create and wait for Ready
e2epod.NewPodClient(f).CreateSync(context.TODO(), pod)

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

// Wait for pod Ready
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

// Create LoadBalancer service
svc, err := jig.CreateLoadBalancerService(context.TODO(), 5*time.Minute, nil)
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
cmd := fmt.Sprintf("curl -s --max-time 5 http://%s:%d", ip, port)
output, err := e2epodoutput.RunHostCmd(namespace, podName, cmd)

// Check UDP connectivity
cmd := fmt.Sprintf("nc -u -z -w 2 %s %d", ip, port)
_, err := e2epodoutput.RunHostCmd(namespace, podName, cmd)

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
pod, _ := f.ClientSet.CoreV1().Pods(namespace).Get(...)
```

### 2. Clean Up Resources

```go
// ✅ Good: Use cleanupFn pattern
cleanupFn := func() {}

ginkgo.AfterEach(func() {
    cleanupFn()
})

ginkgo.It("test with external container", func() {
    container, _ := createExternalContainer()

    cleanupFn = func() {
        deleteExternalContainer(container)
    }

    // Test logic
})

// Namespace cleanup is automatic via framework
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

// Output shows clear test progression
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

---

## E2E Test Catalog

For a comprehensive list of all E2E tests, see the auto-generated catalog:

📋 **[E2E Test Catalog](TEST_CATALOG.md)** - Auto-generated test inventory

The catalog includes:
- **80 test suites** across **22 features**
- **555 test cases** covering core OVN-Kubernetes functionality
- **2,705 table entries** for parameterized tests
- File locations and line numbers for all tests

**Regenerate catalog**:
```bash
Manual catalog maintenance
```

---

## Summary

| Pattern | Use Case | Example |
|---------|----------|---------|
| **Pod Connectivity** | Pod-to-pod communication | `e2epod.NewAgnhostPod()` |
| **Service Testing** | ClusterIP, NodePort, LoadBalancer | `e2eservice.NewTestJig()` |
| **External Containers** | Pod-to-external, egress testing | `CreateExternalContainer()` |
| **Multi-Node** | Cross-node routing | Pin pods with `NodeName` |
| **Network Policy** | Policy enforcement | Create policy, test before/after |
| **Feature Labels** | Organize tests by feature | `feature.EgressIP` |

**Key Takeaways**:
- ✅ E2E tests run on real KIND clusters
- ✅ Use `wrappedTestFramework()` for isolated namespaces
- ✅ External containers simulate external services
- ✅ Always use `Eventually` for async operations
- ✅ Clean up resources with `cleanupFn` pattern
- ✅ Use feature labels for test organization
- ✅ Collect logs from `/tmp/kind/logs` on failure

---

## See Also

- [E2E Test Catalog](TEST_CATALOG.md) - Complete test inventory
- [Unit Testing Patterns](../unit/ginkgo-gomega.md) - Ginkgo/Gomega fundamentals
- [Integration Testing](../integration/index.md) - Controller integration tests
- [KIND Documentation](https://kind.sigs.k8s.io/) - Kubernetes in Docker
- [Kubernetes E2E Framework](https://github.com/kubernetes/kubernetes/tree/master/test/e2e/framework) - Upstream framework

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial E2E testing patterns documentation (Phase 3, Week 15) |
