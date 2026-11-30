---
# Code samples on this page contain Go composite literals and Go template
# expressions ({{...}}) that the mkdocs-macros plugin would try to evaluate.
render_macros: false
---

# Integration Testing in OVN-Kubernetes

> **Last Updated**: 2026-04-17
> **Status**: Phase 3 - Week 14
> **Focus**: Testing component interactions with OVSDB and Kubernetes API
> **Pattern**: libovsdb operations + OVSDB harness validation

---

## Overview

**Integration tests** verify that multiple components work together correctly, testing interactions between:
- Controllers and NBDB/SBDB via libovsdb
- Controllers and Kubernetes API
- Multiple controllers coordinating together
- Complete reconciliation loops (K8s → Controller → OVSDB)

**Difference from Unit Tests**:
- **Unit tests**: Test single component in isolation (use mocks/fakes)
- **Integration tests**: Test real interactions between components

**OVN-Kubernetes Integration Test Characteristics**:
- Use real OVSDB harness (in-memory NBDB/SBDB)
- Use Kubernetes fake clients
- Test complete create → reconcile → validate flows
- Verify OVSDB state after controller operations

---

## Test Structure

### Typical Integration Test Flow

```
1. Setup: Create OVSDB harness + K8s fake client
2. Initialize: Start controller with test clients
3. Act: Create/Update/Delete K8s resource
4. Assert: Verify OVSDB state matches expectations
5. Cleanup: Stop controller, cleanup harness
```

### Basic Integration Test Template

```go
var _ = Describe("Services Controller Integration", func() {
    var (
        fakeClient *fake.Clientset
        nbClient   libovsdbclient.Client
        cleanup    *libovsdbtest.Context
        controller *Controller
    )

    BeforeEach(func() {
        // 1. Setup OVSDB harness
        dbSetup := libovsdbtest.TestSetup{
            NBData: []libovsdbtest.TestData{
                &nbdb.LogicalSwitch{UUID: "ls-uuid", Name: "node1"},
            },
        }
        var err error
        nbClient, cleanup, err = libovsdbtest.NewNBTestHarness(dbSetup, nil)
        Expect(err).NotTo(HaveOccurred())

        // 2. Setup K8s fake client
        fakeClient = fake.NewSimpleClientset()

        // 3. Initialize controller
        controller = NewController(fakeClient, nbClient)
        err = controller.Start()
        Expect(err).NotTo(HaveOccurred())
    })

    AfterEach(func() {
        controller.Stop()
        cleanup.Cleanup()
    })

    It("should create load balancer when service is created", func() {
        // 4. Act: Create K8s resource
        service := &corev1.Service{
            ObjectMeta: metav1.ObjectMeta{Name: "test-svc", Namespace: "default"},
            Spec: corev1.ServiceSpec{
                Type: corev1.ServiceTypeClusterIP,
                ClusterIP: "192.168.1.1",
                Ports: []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP}},
            },
        }

        _, err := fakeClient.CoreV1().Services("default").Create(
            context.TODO(), service, metav1.CreateOptions{})
        Expect(err).NotTo(HaveOccurred())

        // 5. Assert: Verify OVSDB state
        Eventually(func() bool {
            lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
            return len(lbs) == 1
        }).Should(BeTrue())

        // Detailed validation
        lbs, err := libovsdbops.ListLoadBalancers(nbClient)
        Expect(err).NotTo(HaveOccurred())
        Expect(lbs[0].Name).To(Equal("Service_default/test-svc_TCP"))
        Expect(lbs[0].Vips).To(HaveKeyWithValue("192.168.1.1:80", ContainSubstring(":")))
    })
})
```

---

## libovsdb Operations Pattern

### Overview

OVN-Kubernetes uses a **two-phase pattern** for OVSDB operations:

1. **Build operations** (`*Ops` functions) - Create operation list
2. **Transact** (`TransactAndCheck`) - Execute operations against NBDB

**Why this pattern?**
- **Idempotent**: Operations can be retried safely
- **Transactional**: Multiple changes in single transaction
- **Testable**: Can build ops without executing

### CreateOrUpdate Pattern

Most common pattern in controller code:

```go
// Phase 1: Build operations
func buildLogicalSwitchPortOps(
    nbClient libovsdbclient.Client,
    existingOps []ovsdb.Operation,
    lsp *nbdb.LogicalSwitchPort,
) ([]ovsdb.Operation, error) {
    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(
        nbClient,
        existingOps,
        lsp,
    )
    if err != nil {
        return nil, err
    }
    return ops, nil
}

// Phase 2: Execute transaction
ops, err := buildLogicalSwitchPortOps(nbClient, nil, lsp)
if err != nil {
    return err
}

_, err = libovsdbops.TransactAndCheck(nbClient, ops)
if err != nil {
    return err
}
```

### Testing CreateOrUpdate Operations

**Pattern 1**: Test operation building separately

```go
It("should build correct LSP operations", func() {
    lsp := &nbdb.LogicalSwitchPort{
        Name: "pod1",
        Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
    }

    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(
        nbClient,
        nil,  // no existing ops
        lsp,
    )

    Expect(err).NotTo(HaveOccurred())
    Expect(ops).To(HaveLen(1))
    Expect(ops[0].Op).To(Equal(ovsdb.OperationInsert))
    Expect(ops[0].Table).To(Equal("Logical_Switch_Port"))
})
```

**Pattern 2**: Test end-to-end operation + validation

```go
It("should create LSP in NBDB", func() {
    lsp := &nbdb.LogicalSwitchPort{
        Name: "pod1",
        Addresses: []string{"0a:58:0a:80:00:02 10.128.0.2"},
    }

    // Build and execute
    ops, err := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, lsp)
    Expect(err).NotTo(HaveOccurred())

    _, err = libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Validate
    retrieved, err := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
    Expect(err).NotTo(HaveOccurred())
    Expect(retrieved.Addresses).To(Equal(lsp.Addresses))
})
```

---

## Common Integration Test Patterns

### Pattern 1: Create → Reconcile → Validate

Test that controller creates OVSDB resources when K8s resource is created:

```go
It("should create ACL when NetworkPolicy is created", func() {
    // Create NetworkPolicy
    np := &networkingv1.NetworkPolicy{
        ObjectMeta: metav1.ObjectMeta{Name: "deny-all", Namespace: "default"},
        Spec: networkingv1.NetworkPolicySpec{
            PodSelector: metav1.LabelSelector{},
            PolicyTypes: []networkingv1.PolicyType{networkingv1.PolicyTypeIngress},
        },
    }

    _, err := fakeClient.NetworkingV1().NetworkPolicies("default").Create(
        context.TODO(), np, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Wait for controller to reconcile
    Eventually(func() int {
        acls, _ := libovsdbops.ListACLs(nbClient)
        return len(acls)
    }).Should(BeNumerically(">", 0))

    // Validate ACL properties
    acls, err := libovsdbops.ListACLs(nbClient)
    Expect(err).NotTo(HaveOccurred())

    denyACL := findACL(acls, "default_deny-all")
    Expect(denyACL).NotTo(BeNil())
    Expect(denyACL.Action).To(Equal(nbdb.ACLActionDrop))
    Expect(denyACL.Direction).To(Equal(nbdb.ACLDirectionToLport))
})
```

### Pattern 2: Update → Reconcile → Validate

Test that controller updates OVSDB when K8s resource changes:

```go
It("should update load balancer when service ports change", func() {
    // Create initial service
    service := newService("test-svc", "default", corev1.ServiceTypeClusterIP,
        []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP}})

    _, err := fakeClient.CoreV1().Services("default").Create(
        context.TODO(), service, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Wait for LB creation
    Eventually(func() int {
        lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
        return len(lbs)
    }).Should(Equal(1))

    // Update service - add port 443
    service.Spec.Ports = append(service.Spec.Ports,
        corev1.ServicePort{Port: 443, Protocol: corev1.ProtocolTCP})

    _, err = fakeClient.CoreV1().Services("default").Update(
        context.TODO(), service, metav1.UpdateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Validate LB updated with new port
    Eventually(func() int {
        lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/test-svc_TCP")
        if lb == nil {
            return 0
        }
        return len(lb.Vips)
    }).Should(Equal(2))

    lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/test-svc_TCP")
    Expect(lb.Vips).To(HaveKey(ContainSubstring(":80")))
    Expect(lb.Vips).To(HaveKey(ContainSubstring(":443")))
})
```

### Pattern 3: Delete → Reconcile → Validate Cleanup

Test that controller cleans up OVSDB resources when K8s resource is deleted:

```go
It("should delete load balancer when service is deleted", func() {
    // Create service
    service := newService("test-svc", "default", corev1.ServiceTypeClusterIP,
        []corev1.ServicePort{{Port: 80, Protocol: corev1.ProtocolTCP}})

    _, err := fakeClient.CoreV1().Services("default").Create(
        context.TODO(), service, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Wait for LB
    Eventually(func() int {
        lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
        return len(lbs)
    }).Should(Equal(1))

    // Delete service
    err = fakeClient.CoreV1().Services("default").Delete(
        context.TODO(), "test-svc", metav1.DeleteOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Validate LB removed
    Eventually(func() int {
        lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
        return len(lbs)
    }).Should(Equal(0))
})
```

### Pattern 4: Repair-on-Startup

Test that controller repairs stale OVSDB state on startup:

```go
It("should cleanup stale logical switch ports on startup", func() {
    // Create stale LSP directly in NBDB (no corresponding pod)
    staleLSP := &nbdb.LogicalSwitchPort{
        Name: "stale-pod",
        UUID: "stale-uuid",
    }

    ops, _ := libovsdbops.CreateOrUpdateLogicalSwitchPortOps(nbClient, nil, staleLSP)
    _, err := libovsdbops.TransactAndCheck(nbClient, ops)
    Expect(err).NotTo(HaveOccurred())

    // Verify stale LSP exists
    lsp, err := libovsdbops.GetLogicalSwitchPort(nbClient, "stale-pod")
    Expect(err).NotTo(HaveOccurred())
    Expect(lsp).NotTo(BeNil())

    // Start controller (should trigger repair)
    controller := NewController(fakeClient, nbClient)
    err = controller.Start()
    Expect(err).NotTo(HaveOccurred())
    defer controller.Stop()

    // Validate stale LSP removed
    Eventually(func() bool {
        lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "stale-pod")
        return lsp == nil
    }).Should(BeTrue())
})
```

---

## Multi-Step Integration Tests

### Testing Complex Flows

Some scenarios require multiple K8s operations:

```go
It("should handle pod creation with EgressIP assignment", func() {
    // 1. Create EgressIP-eligible node
    node := &corev1.Node{
        ObjectMeta: metav1.ObjectMeta{
            Name: "node1",
            Labels: map[string]string{"k8s.ovn.org/egress-assignable": ""},
        },
    }
    _, err := fakeClient.CoreV1().Nodes().Create(
        context.TODO(), node, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 2. Create EgressIP
    egressIP := &egressipv1.EgressIP{
        ObjectMeta: metav1.ObjectMeta{Name: "eip1"},
        Spec: egressipv1.EgressIPSpec{
            EgressIPs: []string{"192.168.1.100"},
            NamespaceSelector: metav1.LabelSelector{
                MatchLabels: map[string]string{"env": "prod"},
            },
        },
    }
    _, err = fakeEgressIPClient.K8sV1().EgressIPs().Create(
        context.TODO(), egressIP, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 3. Wait for EgressIP assignment
    Eventually(func() string {
        eip, _ := fakeEgressIPClient.K8sV1().EgressIPs().Get(
            context.TODO(), "eip1", metav1.GetOptions{})
        if eip == nil || len(eip.Status.Items) == 0 {
            return ""
        }
        return eip.Status.Items[0].Node
    }).Should(Equal("node1"))

    // 4. Create namespace with matching label
    ns := &corev1.Namespace{
        ObjectMeta: metav1.ObjectMeta{
            Name: "prod-ns",
            Labels: map[string]string{"env": "prod"},
        },
    }
    _, err = fakeClient.CoreV1().Namespaces().Create(
        context.TODO(), ns, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 5. Create pod in namespace
    pod := &corev1.Pod{
        ObjectMeta: metav1.ObjectMeta{Name: "app-pod", Namespace: "prod-ns"},
        Spec: corev1.PodSpec{
            Containers: []corev1.Container{{Name: "app", Image: "nginx"}},
        },
    }
    _, err = fakeClient.CoreV1().Pods("prod-ns").Create(
        context.TODO(), pod, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // 6. Validate NBDB has NAT rule for pod egress
    Eventually(func() bool {
        nats, _ := libovsdbops.ListNATs(nbClient)
        for _, nat := range nats {
            if nat.ExternalIP == "192.168.1.100" {
                return true
            }
        }
        return false
    }).Should(BeTrue())
})
```

---

## Testing Cross-Controller Interactions

### Pattern: Multiple Controllers Coordinating

Test interactions between controllers that depend on each other:

```go
var _ = Describe("Network Policy and Services Integration", func() {
    var (
        fakeClient      *fake.Clientset
        nbClient        libovsdbclient.Client
        cleanup         *libovsdbtest.Context
        npController    *NetworkPolicyController
        svcController   *ServicesController
    )

    BeforeEach(func() {
        dbSetup := libovsdbtest.TestSetup{NBData: []libovsdbtest.TestData{...}}
        nbClient, cleanup, _ = libovsdbtest.NewNBTestHarness(dbSetup, nil)
        fakeClient = fake.NewSimpleClientset()

        // Start both controllers
        npController = NewNetworkPolicyController(fakeClient, nbClient)
        svcController = NewServicesController(fakeClient, nbClient)

        npController.Start()
        svcController.Start()
    })

    AfterEach(func() {
        npController.Stop()
        svcController.Stop()
        cleanup.Cleanup()
    })

    It("should apply network policy ACLs after load balancer", func() {
        // Create service (svcController creates LB)
        service := newService("web", "default", corev1.ServiceTypeClusterIP,
            []corev1.ServicePort{{Port: 80}})
        _, err := fakeClient.CoreV1().Services("default").Create(
            context.TODO(), service, metav1.CreateOptions{})
        Expect(err).NotTo(HaveOccurred())

        // Wait for LB
        Eventually(func() bool {
            lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/web_TCP")
            return lb != nil
        }).Should(BeTrue())

        // Create NetworkPolicy (npController creates ACLs)
        np := &networkingv1.NetworkPolicy{
            ObjectMeta: metav1.ObjectMeta{Name: "allow-web", Namespace: "default"},
            Spec: networkingv1.NetworkPolicySpec{
                PodSelector: metav1.LabelSelector{MatchLabels: map[string]string{"app": "web"}},
                Ingress: []networkingv1.NetworkPolicyIngressRule{{
                    Ports: []networkingv1.NetworkPolicyPort{{
                        Port: &intstr.IntOrString{IntVal: 80},
                    }},
                }},
            },
        }
        _, err = fakeClient.NetworkingV1().NetworkPolicies("default").Create(
            context.TODO(), np, metav1.CreateOptions{})
        Expect(err).NotTo(HaveOccurred())

        // Validate ACLs created with correct tier (after LB)
        Eventually(func() bool {
            acls, _ := libovsdbops.ListACLs(nbClient)
            for _, acl := range acls {
                if acl.Tier != nil && *acl.Tier == nbdb.ACLTierAfterLB {
                    return true
                }
            }
            return false
        }).Should(BeTrue())
    })
})
```

---

## Advanced Validation Techniques

### Validating Complex OVSDB State

**Pattern**: Use helper functions for complex validations

```go
func findACLByMatch(acls []*nbdb.ACL, match string) *nbdb.ACL {
    for _, acl := range acls {
        if strings.Contains(acl.Match, match) {
            return acl
        }
    }
    return nil
}

func findLoadBalancerWithVIP(lbs []*nbdb.LoadBalancer, vip string) *nbdb.LoadBalancer {
    for _, lb := range lbs {
        for vipKey := range lb.Vips {
            if strings.Contains(vipKey, vip) {
                return lb
            }
        }
    }
    return nil
}

It("should create ACL with pod selector match", func() {
    createNetworkPolicyWithPodSelector(...)

    Eventually(func() *nbdb.ACL {
        acls, _ := libovsdbops.ListACLs(nbClient)
        return findACLByMatch(acls, "inport == @default_allow-web_ingress")
    }).ShouldNot(BeNil())
})
```

### Validating OVSDB References

Test that OVSDB objects reference each other correctly:

```go
It("should link LogicalSwitchPort to LogicalSwitch", func() {
    createPod("pod1", "10.128.0.2")

    Eventually(func() bool {
        lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
        return lsp != nil
    }).Should(BeTrue())

    // Get the logical switch
    ls, err := libovsdbops.GetLogicalSwitch(nbClient, "node1")
    Expect(err).NotTo(HaveOccurred())

    // Verify LSP is in switch's ports list
    lsp, _ := libovsdbops.GetLogicalSwitchPort(nbClient, "pod1")
    Expect(ls.Ports).To(ContainElement(lsp.UUID))
})
```

---

## Best Practices

### 1. Test Complete Flows, Not Just Operations

```go
// ✅ Good: Test end-to-end flow
It("should handle service lifecycle", func() {
    createService(...)
    validateLoadBalancerCreated()
    updateService(...)
    validateLoadBalancerUpdated()
    deleteService(...)
    validateLoadBalancerDeleted()
})

// ❌ Bad: Only test operation building
It("should build service ops", func() {
    ops, _ := buildServiceOps(...)
    Expect(ops).NotTo(BeEmpty())
})
```

### 2. Use Eventually for Async Operations

```go
// ✅ Good: Wait for reconciliation
Eventually(func() bool {
    lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/foo_TCP")
    return lb != nil
}).Should(BeTrue())

// ❌ Bad: Immediate check (race condition)
lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/foo_TCP")
Expect(lb).NotTo(BeNil())
```

### 3. Validate Both Presence and Properties

```go
// ✅ Good: Check existence and correctness
Eventually(func() bool {
    lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/foo_TCP")
    return lb != nil
}).Should(BeTrue())

lb, _ := libovsdbops.GetLoadBalancer(nbClient, "Service_default/foo_TCP")
Expect(lb.Protocol).To(Equal(nbdb.LoadBalancerProtocolTCP))
Expect(lb.Vips).To(HaveLen(1))

// ❌ Bad: Only check existence
Eventually(func() int {
    lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
    return len(lbs)
}).Should(Equal(1))
```

### 4. Clean Initial State

```go
// ✅ Good: Minimal initial state
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{Name: "node1"},
    },
}

// ❌ Bad: Excessive setup obscures test intent
dbSetup := libovsdbtest.TestSetup{
    NBData: []libovsdbtest.TestData{
        &nbdb.LogicalSwitch{...},
        &nbdb.LogicalRouter{...},
        &nbdb.LoadBalancer{...},
        // 20 more objects...
    },
}
```

### 5. Test Error Scenarios

```go
It("should handle invalid service configuration", func() {
    invalidSvc := &corev1.Service{
        Spec: corev1.ServiceSpec{
            Type: corev1.ServiceTypeLoadBalancer,
            Ports: []corev1.ServicePort{},  // Empty - invalid!
        },
    }

    _, err := fakeClient.CoreV1().Services("default").Create(
        context.TODO(), invalidSvc, metav1.CreateOptions{})
    Expect(err).NotTo(HaveOccurred())

    // Verify no LB created
    Consistently(func() int {
        lbs, _ := libovsdbops.ListLoadBalancers(nbClient)
        return len(lbs)
    }, "2s").Should(Equal(0))
})
```

---

## See Also

- [Unit Testing Patterns](../unit/ginkgo-gomega.md) - Ginkgo/Gomega basics
- [OVSDB Test Harness](../unit/ovsdb-harness.md) - In-memory OVSDB server
- [E2E Testing](../e2e/index.md) - End-to-end cluster tests
- [Controller Documentation](../../controllers/index.md) - Controller implementation details

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial integration testing overview (Phase 3, Week 14) |
