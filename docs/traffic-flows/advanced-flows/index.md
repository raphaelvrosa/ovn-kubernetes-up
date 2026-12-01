# Advanced Traffic Flows

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Status**: Phase 4, Week 20 - **COMPLETE**
> **Purpose**: Complete documentation of advanced networking features

---

## Overview

This section documents advanced OVN-Kubernetes networking features including cluster-scoped network policies (AdminNetworkPolicy), multi-tenancy with User Defined Networks (UDN), network interconnection (Network Connect), and external route advertisement (BGP). These features enable sophisticated network architectures, tenant isolation, and integration with external infrastructure.

**Advanced Features Covered**:
1. **AdminNetworkPolicy (ANP)** - Cluster-scoped network policies with priority-based evaluation
2. **User Defined Networks (UDN)** - Secondary networks for tenant isolation
3. **Network Connect** - UDN interconnection for controlled cross-tenant communication
4. **BGP Route Advertisement** - External routing for LoadBalancer IPs and EgressIPs

**Key Components**:
- **ANP Controller** - AdminNetworkPolicy and BaselineAdminNetworkPolicy enforcement
- **UDN Controller** - Secondary network creation and lifecycle
- **Network Connect Controller** - Cross-UDN routing
- **BGP Controller** - Route advertisement coordination with BGP speakers

---

## Advanced Flow Documents

### 1. AdminNetworkPolicy Enforcement

**Cluster-scoped network policies with priority-based evaluation**

[📄 AdminNetworkPolicy](adminnetworkpolicy.md)

**Key Topics**:
- AdminNetworkPolicy CR with priority 0-99 (lower number = higher priority)
- BaselineAdminNetworkPolicy for default deny
- Actions: Allow (allow-related), Deny (drop), Pass (allow-stateless)
- ACL generation with priority mapping: `32000 - (priority * 100)`
- Subject and peer selectors (namespace, pod labels)
- Port group creation for matching pods
- Evaluation chain: ANP → NetworkPolicy → Baseline ANP
- Priority-based rule processing (first match wins within ANP)

**Timeline**: ACL programming ~1s, ACL match ~20µs

**Example**:
```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: cluster-security
spec:
  priority: 10
  subject:
    namespaces:
      matchLabels:
        kubernetes.io/metadata.name: frontend
  ingress:
  - name: allow-backend
    action: Allow
    from:
    - namespaces:
        matchLabels:
          role: backend
    ports:
    - portNumber:
        protocol: TCP
        port: 8080
  egress:
  - name: deny-external
    action: Deny
    to:
    - networks:
      - 0.0.0.0/0
```

**ACL Priority Example**:
```
ANP priority 10 → OVN ACL priority = 32000 - (10 * 100) = 31000
  - Ingress allow: priority 31000 (to-lport)
  - Egress deny: priority 31000 (from-lport)

ANP priority 50 → OVN ACL priority = 27000 (lower priority, evaluated later)
```

---

### 2. User Defined Network Traffic Flow

**Secondary networks for tenant isolation and multi-tenancy**

[📄 UDN Traffic Flow](udn-traffic.md)

**Key Topics**:
- UserDefinedNetwork CR for namespace-scoped secondary networks
- Dual interfaces: eth0 (default network) + net1 (UDN)
- Per-UDN topology: dedicated switches, routers, gateway routers
- Network isolation: UDNs isolated from each other and default network
- Routing based on destination subnet in pod
- CNI creates both interfaces (default + UDN)
- UDN egress via dedicated gateway router
- Within-UDN and UDN-to-external packet flows

**Timeline**: UDN creation ~5s, within-UDN latency ~200µs

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - 172.16.0.0/16
    mtu: 1400
```

**Pod Interfaces**:
```
Pod in tenant-a namespace:
  eth0: 10.128.0.10/24 (default cluster network)
  net1: 172.16.0.5/16 (UDN: tenant-a-network)

Routes:
  default via 10.128.0.1 dev eth0           # Default → cluster network
  10.128.0.0/14 dev eth0                    # Cluster pods → eth0
  172.16.0.0/16 dev net1                    # UDN pods → net1
```

**OVN Topology**:
```
Default Network:
  Node Switch (node1)
    → Cluster Router (ovn_cluster_router)
    → Gateway Router (GR_node1)

UDN (tenant-a-network):
  UDN Switch (tenant-a-network_node1)
    → UDN Cluster Router (tenant-a-network_ovn_cluster_router)
    → UDN Gateway Router (tenant-a-network_GR_node1)
```

---

### 3. Network Connect - UDN Interconnection

**Controlled connectivity between isolated UDNs**

[📄 Network Connect](network-connect.md)

**Key Topics**:
- ClusterNetworkConnect CR for cross-namespace UDN connectivity
- NetworkConnect CR for same-namespace UDN connectivity
- Bidirectional route installation between UDN routers
- Static routes with network-connect external IDs
- Cross-UDN packet flow (same-node and cross-node)
- Transit switch for cross-zone UDN traffic
- Network Connect deletion and cleanup
- Multiple Network Connects (one-to-many, mesh topology)

**Timeline**: Route programming ~1.3s, cross-UDN latency (same-node) ~200µs

**Example**:
```yaml
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork:
    name: tenant-a-network
    namespace: tenant-a
  toNetwork:
    name: tenant-b-network
    namespace: tenant-b
```

**Routes Created**:
```
Before Network Connect:
  tenant-a router: 172.16.0.0/16 (local only)
  tenant-b router: 172.17.0.0/16 (local only)
  ❌ No connectivity

After Network Connect:
  tenant-a router:
    172.16.0.0/16 (local)
    172.17.0.0/16 → tenant-b-network_ovn_cluster_router ✅

  tenant-b router:
    172.17.0.0/16 (local)
    172.16.0.0/16 → tenant-a-network_ovn_cluster_router ✅

  ✅ Bidirectional connectivity
```

**Cross-UDN Flow**:
```
Pod A (tenant-a, 172.16.0.5) → Pod B (tenant-b, 172.17.0.5)

1. Pod A netns (net1)
2. tenant-a switch
3. tenant-a router → route lookup: 172.17.0.0/16 → tenant-b router
4. tenant-b router
5. tenant-b switch
6. (Transit tunnel if cross-node)
7. Pod B netns (net1)
```

---

### 4. BGP Route Advertisement

**External route advertisement for LoadBalancer IPs and EgressIPs**

[📄 BGP Routes](bgp-routes.md)

**Key Topics**:
- BGP integration with FRRouting or MetalLB
- LoadBalancer IP advertisement to external routers
- EgressIP advertisement for return traffic routing
- BGP peering and session establishment
- BGP UPDATE messages for route advertisement
- Route failover on node failure
- ECMP for load balancing across multiple nodes
- BGP verification and troubleshooting

**Timeline**: Route advertisement ~500ms, BGP session ~5s, failover ~30-180s

**Example**:
```yaml
# LoadBalancer Service
apiVersion: v1
kind: Service
metadata:
  name: backend-api
spec:
  type: LoadBalancer
  selector:
    app: backend
  ports:
  - port: 80
status:
  loadBalancer:
    ingress:
    - ip: 203.0.113.20
      # ↑ Advertised via BGP to external router
```

**BGP Advertisement**:
```
FRR Configuration:
  router bgp 64512
    neighbor 192.168.1.1 remote-as 65000
    address-family ipv4 unicast
      network 203.0.113.10/32  # EgressIP
      network 203.0.113.20/32  # LoadBalancer IP

BGP UPDATE to external router:
  NLRI: 203.0.113.20/32
  Next Hop: 192.168.1.10 (node1)
  AS Path: 64512

External router route table:
  203.0.113.20/32 via 192.168.1.10 (node1)
  203.0.113.10/32 via 192.168.1.10 (node1)
```

**Traffic Flow**:
```
External client (198.51.100.50) → LoadBalancer IP (203.0.113.20)

1. Client sends to 203.0.113.20
2. External router: route lookup → forward to 192.168.1.10 (node1)
3. Node1 receives packet
4. Gateway Router DNAT: 203.0.113.20 → pod IP (10.128.0.10)
5. Pod receives
```

---

## Quick Reference

### Feature Comparison

| Feature | Scope | Purpose | OVN Component | Priority |
|---------|-------|---------|---------------|----------|
| **AdminNetworkPolicy** | Cluster-wide | Security policies with priority | ACL on switches | 0-99 (user-defined) |
| **BaselineAdminNetworkPolicy** | Cluster-wide | Default deny baseline | ACL on switches | 500 (fixed) |
| **UDN** | Namespace | Tenant isolation | Dedicated switches/routers | - |
| **Network Connect** | Cross-namespace | UDN interconnection | Static routes | - |
| **BGP** | Cluster-wide | External routing | Route advertisement | - |

### Controller Responsibilities

| Feature | Controller | Location | Key Responsibilities |
|---------|-----------|----------|---------------------|
| AdminNetworkPolicy | ANP Controller | ovn-controller | ACL generation, port group creation |
| UDN | UDN Controller | ovn-controller | Switch/router creation, LSP attachment |
| Network Connect | Network Connect Controller | ovn-controller | Cross-UDN route installation |
| BGP | BGP Controller | ovn-controller | Route advertisement triggering |

### OVN Programming

| Feature | NBDB Component | SBDB Table | Key Fields |
|---------|----------------|------------|-----------|
| ANP | ACL on node switch | `ls_in_acl` / `ls_out_acl` | match, action, priority |
| UDN | Logical Switch, Router | `ls_in_lookup` / `lr_in_ip_routing` | ports, routes |
| Network Connect | Static routes | `lr_in_ip_routing` | ip_prefix, nexthop |
| BGP | (External to OVN) | - | BGP speaker manages |

---

## Common Workflows

### Enforce Cluster-Wide Security Policy

```bash
# Create AdminNetworkPolicy for frontend isolation
cat <<EOF | kubectl apply -f -
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: frontend-isolation
spec:
  priority: 20
  subject:
    namespaces:
      matchLabels:
        tier: frontend
  ingress:
  - name: allow-from-ingress
    action: Allow
    from:
    - namespaces:
        matchLabels:
          role: ingress
  egress:
  - name: allow-to-backend
    action: Allow
    to:
    - namespaces:
        matchLabels:
          tier: backend
    ports:
    - portNumber:
        protocol: TCP
        port: 8080
  - name: pass-to-dns
    action: Pass
    to:
    - namespaces:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
    ports:
    - portNumber:
        protocol: UDP
        port: 53
EOF

# Test connectivity
kubectl exec -n frontend frontend-pod -- curl backend-service.backend:8080
# Should succeed (allowed by ANP)

kubectl exec -n frontend frontend-pod -- curl external-service.other:8080
# Should fail (not allowed)
```

### Create Tenant Isolation with UDN

```bash
# Create UDN for tenant-a
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - 172.16.0.0/16
EOF

# Create pod in tenant-a (gets both eth0 and net1)
kubectl run -n tenant-a pod-a --image=nginx

# Wait for pod ready
kubectl wait --for=condition=ready pod -n tenant-a pod-a

# Check interfaces in pod
kubectl exec -n tenant-a pod-a -- ip addr
# Should show:
#   eth0: 10.128.x.x (default network)
#   net1: 172.16.0.x (UDN)

# Test within-UDN connectivity
kubectl exec -n tenant-a pod-a -- ping -I net1 172.16.0.y
# Should succeed

# Create UDN for tenant-b
kubectl apply -f - <<EOF
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-b-network
  namespace: tenant-b
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - 172.17.0.0/16
EOF

# Test cross-UDN (should fail without Network Connect)
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Timeout (no route)
```

### Connect UDNs for Selective Communication

```bash
# Create Network Connect between tenant-a and tenant-b
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork:
    name: tenant-a-network
    namespace: tenant-a
  toNetwork:
    name: tenant-b-network
    namespace: tenant-b
EOF

# Wait for routes to be programmed (~1-2s)
sleep 2

# Test cross-UDN connectivity (should now succeed)
kubectl exec -n tenant-a pod-a -- ping -I net1 172.17.0.5
# Should succeed ✅

# Check routes
ovn-nbctl lr-route-list tenant-a-network_ovn_cluster_router
# Should show: 172.17.0.0/16 via tenant-b router

ovn-nbctl lr-route-list tenant-b-network_ovn_cluster_router
# Should show: 172.16.0.0/16 via tenant-a router
```

### Advertise LoadBalancer IPs via BGP

```bash
# Ensure FRR is configured on nodes
# (See bgp-routes.md for detailed setup)

# Create LoadBalancer Service
kubectl expose deployment backend --name=backend-api --type=LoadBalancer \
  --port=80 --target-port=8080

# Wait for external IP
kubectl get svc backend-api --watch
# NAME          TYPE           EXTERNAL-IP     PORT(S)
# backend-api   LoadBalancer   203.0.113.20    80:30080/TCP

# Check BGP advertisement (on node)
vtysh -c "show bgp neighbor 192.168.1.1 advertised-routes"
# Should show: 203.0.113.20/32

# Check route on external router
# (On external router)
show ip route 203.0.113.20
# Should show: 203.0.113.20/32 via <node-ip>

# Test from external client
curl http://203.0.113.20
# Should reach backend service
```

---

## Troubleshooting Guide

### AdminNetworkPolicy Issues

#### ANP Not Blocking Traffic

**Symptom**: Traffic allowed despite Deny rule

**Debug**:
```bash
# Check ANP exists and priority
kubectl get adminnetworkpolicy

# Check ACLs on node switch
ovn-nbctl find ACL external_ids:anp-name=<anp-name>

# Check port group membership
ovn-nbctl get port_group <anp-port-group> ports

# Check ACL priority
ovn-nbctl find ACL match~"<pattern>" | grep priority
```

**Fix**: Verify rule order (lower priority number = higher precedence), check subject/peer selectors.

#### Pass Action Not Working

**Symptom**: Pass rule doesn't delegate to NetworkPolicy

**Debug**:
```bash
# Check for NetworkPolicy
kubectl get networkpolicy -n <namespace>

# Check ACL action (should be "allow-stateless" for Pass)
ovn-nbctl find ACL action=allow-stateless

# Verify ACL chain order
ovn-sbctl lflow-list | grep "ls_in_acl"
```

**Fix**: Ensure NetworkPolicy exists, verify Pass ACL has lower priority than NetworkPolicy ACL.

### UDN Issues

#### Pod Missing net1 Interface

**Symptom**: Pod only has eth0, no UDN interface

**Debug**:
```bash
# Check UDN exists
kubectl get userdefinednetwork -n <namespace>

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server | grep UDN

# Check pod events
kubectl describe pod -n <namespace> <pod>
```

**Fix**: Create UDN in namespace, recreate pod.

#### Cross-UDN Traffic Fails

**Symptom**: Cannot ping between UDNs even with Network Connect

**Debug**:
```bash
# Check Network Connect exists
kubectl get clusternetworkconnect

# Check routes
ovn-nbctl lr-route-list <udn-router>

# Check interface used
kubectl exec -n <namespace> <pod> -- ip route get <dest-ip>
```

**Fix**: Create Network Connect, use `-I net1` to force UDN interface.

### Network Connect Issues

#### Routes Not Installed

**Symptom**: `lr-route-list` shows no cross-UDN routes

**Debug**:
```bash
# Check Network Connect status
kubectl get clusternetworkconnect <name> -o yaml

# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> | grep NetworkConnect

# Check UDN routers exist
ovn-nbctl show | grep <udn-name>
```

**Fix**: Verify UDN names in Network Connect spec, restart zone controller if needed.

### BGP Issues

#### BGP Session Not Established

**Symptom**: `show bgp summary` shows peer in Idle/Active

**Debug**:
```bash
# Check BGP neighbor config
vtysh -c "show bgp neighbor <peer-ip>"

# Check TCP connectivity
tcpdump -i eth0 port 179

# Check firewall
iptables -L -n | grep 179
```

**Fix**: Verify peer IP, AS numbers, allow TCP port 179.

#### Routes Not Advertised

**Symptom**: External router doesn't see routes

**Debug**:
```bash
# Check advertised routes
vtysh -c "show bgp neighbor <peer-ip> advertised-routes"

# Check FRR routing table
vtysh -c "show ip route"

# Check BGP Controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> | grep BGP
```

**Fix**: Verify BGP session established, check route in FRR table.

---

## Performance Metrics

### Advanced Features Performance

| Metric | Value | Notes |
|--------|-------|-------|
| **ANP ACL programming** | ~1s | Per AdminNetworkPolicy CR |
| **ANP ACL match** | ~20µs | ACL table lookup |
| **UDN creation** | ~5s | Switch, router, GR creation |
| **Within-UDN latency** | ~200µs | Same switch forwarding |
| **Cross-UDN latency (same-node)** | ~200µs | Router-to-router |
| **Cross-UDN latency (cross-node)** | ~2ms | Transit tunnel overhead |
| **Network Connect programming** | ~1.3s | Static route installation |
| **BGP route advertisement** | ~500ms | BGP UPDATE to peer |
| **BGP session establishment** | ~5s | TCP + BGP OPEN |
| **BGP failover (default)** | ~180s | Hold timer expiry |
| **BGP failover (fast)** | ~30s | Custom timers (10s/30s) |

### Scalability Limits

| Limit | Value | Notes |
|-------|-------|-------|
| **AdminNetworkPolicies per cluster** | ~100 | Practical limit |
| **ANP rules per policy** | ~100 | Ingress + egress rules |
| **UDNs per namespace** | ~10 | Practical limit |
| **Network Connects per UDN** | ~50 | Static routes |
| **BGP routes advertised** | ~1000 | LoadBalancer IPs + EgressIPs |
| **BGP peers per node** | ~10 | eBGP sessions |

---

## Verification Commands Reference

### AdminNetworkPolicy Commands

```bash
# List ANPs
kubectl get adminnetworkpolicy

# Show details
kubectl get adminnetworkpolicy <name> -o yaml

# Check ACLs
ovn-nbctl find ACL external_ids:anp-name=<name>

# Check port groups
ovn-nbctl list port_group | grep anp

# Test connectivity
kubectl exec -n <ns1> <pod1> -- curl <pod2-ip>:<port>
```

### UDN Commands

```bash
# List UDNs
kubectl get userdefinednetwork -A

# Show UDN details
kubectl get userdefinednetwork -n <namespace> <name> -o yaml

# Check pod interfaces
kubectl exec -n <namespace> <pod> -- ip addr

# Check UDN switch
ovn-nbctl ls-list | grep <udn-name>

# Check UDN router
ovn-nbctl lr-list | grep <udn-name>

# Test within-UDN
kubectl exec -n <namespace> <pod> -- ping -I net1 <dest-ip>
```

### Network Connect Commands

```bash
# List Network Connects
kubectl get clusternetworkconnect

# Show details
kubectl get clusternetworkconnect <name> -o yaml

# Check routes
ovn-nbctl lr-route-list <udn-router>

# Check static routes with tag
ovn-nbctl find logical_router_static_route \
  external_ids:k8s.ovn.org/network-connect=<name>

# Test cross-UDN
kubectl exec -n <ns1> <pod1> -- ping -I net1 <ns2-pod-ip>
```

### BGP Commands

```bash
# Check BGP summary
vtysh -c "show bgp summary"

# Check BGP session
vtysh -c "show bgp neighbor <peer-ip>"

# Check advertised routes
vtysh -c "show bgp neighbor <peer-ip> advertised-routes"

# Check received routes
vtysh -c "show bgp neighbor <peer-ip> routes"

# Check FRR routing table
vtysh -c "show ip route"
```

---

## Best Practices Summary

### 1. AdminNetworkPolicy Best Practices

✅ **Good**: Use priority ranges for different policy types
```yaml
# Priority 0-19: Critical security (deny malicious)
# Priority 20-49: Application-level (allow/deny app traffic)
# Priority 50-99: General policies
```

✅ **Good**: Use Pass action for delegation to NetworkPolicy
```yaml
egress:
- name: pass-to-networkpolicy
  action: Pass
  to:
  - namespaces:
      matchLabels:
        tier: backend
```

### 2. UDN Best Practices

✅ **Good**: Use non-overlapping subnets
```yaml
# tenant-a: 172.16.0.0/16
# tenant-b: 172.17.0.0/16
# tenant-c: 172.18.0.0/16
```

✅ **Good**: Document interface usage
```yaml
metadata:
  annotations:
    description: "eth0 for cluster services, net1 for tenant workloads"
```

### 3. Network Connect Best Practices

✅ **Good**: Use hub-and-spoke topology for scale
```yaml
# Hub: shared-services-network
# Spokes: tenant-a → hub, tenant-b → hub, tenant-c → hub
# Avoids N*(N-1)/2 Network Connects
```

✅ **Good**: Combine with NetworkPolicy for access control
```yaml
# Network Connect: enables routing
# NetworkPolicy: controls access
```

### 4. BGP Best Practices

✅ **Good**: Use private AS numbers
```
router bgp 64512  # Private AS (64512-65534)
```

✅ **Good**: Configure fast failover timers
```
neighbor <peer> timers 10 30  # 10s keepalive, 30s hold
```

---

## Integration Patterns

### ANP + NetworkPolicy

**Defense-in-depth with policy layers**:

```yaml
# Cluster-level (ANP): Deny cross-tier traffic
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: tier-isolation
spec:
  priority: 10
  subject:
    namespaces:
      matchLabels:
        tier: frontend
  egress:
  - name: deny-to-backend
    action: Deny
    to:
    - namespaces:
        matchLabels:
          tier: backend
---
# Namespace-level (NetworkPolicy): Allow specific services
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-api-gateway
  namespace: frontend
spec:
  podSelector:
    matchLabels:
      app: web
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          tier: backend
      podSelector:
        matchLabels:
          app: api-gateway
    ports:
    - protocol: TCP
      port: 8080
```

**Evaluation**: ANP Deny blocks all frontend→backend, NetworkPolicy Allow does not apply (ANP takes precedence).

### UDN + Network Connect + NetworkPolicy

**Multi-tenant isolation with selective communication**:

```yaml
# Step 1: Create UDNs for each tenant
---
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-a-network
  namespace: tenant-a
spec:
  topology: Layer3
  layer3:
    subnets:
    - 172.16.0.0/16
---
apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: tenant-b-network
  namespace: tenant-b
spec:
  topology: Layer3
  layer3:
    subnets:
    - 172.17.0.0/16
---
# Step 2: Connect UDNs for API access
apiVersion: k8s.ovn.org/v1
kind: ClusterNetworkConnect
metadata:
  name: tenant-a-to-tenant-b
spec:
  fromNetwork: {name: tenant-a-network, namespace: tenant-a}
  toNetwork: {name: tenant-b-network, namespace: tenant-b}
---
# Step 3: Control access with NetworkPolicy
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-tenant-a-on-api-port
  namespace: tenant-b
spec:
  podSelector:
    matchLabels:
      app: api
  ingress:
  - from:
    - ipBlock:
        cidr: 172.16.0.0/16  # tenant-a subnet
    ports:
    - protocol: TCP
      port: 8080
```

**Result**: tenant-a can reach tenant-b API on port 8080, all other traffic blocked by NetworkPolicy.

### BGP + EgressIP

**External routing for predictable egress**:

```yaml
# Step 1: Create EgressIP
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  egressIPs:
  - 203.0.113.10
  podSelector:
    matchLabels:
      env: production
---
# Step 2: BGP advertises EgressIP
# (Automated by BGP Controller)

# External router learns:
#   203.0.113.10/32 via <node-ip>

# Result:
# - Egress traffic SNATted to 203.0.113.10
# - Return traffic routed to correct node via BGP
```

---

## See Also

### Related Traffic Flows

- [Pod Lifecycle Flows](../pod-lifecycle/index.md) - Pod creation, network attachment
- [Service Load Balancing](../service-loadbalancing/index.md) - Service traffic flows
- [Egress Traffic Flows](../egress-traffic/index.md) - EgressIP, EgressFirewall, EgressQoS
- [Pod Traffic Flows](../pod-lifecycle/index.md) - Pod-to-pod, pod-to-service

### Controller Documentation

- [AdminNetworkPolicy Controller](../../controllers/ovn-controller/adminnetworkpolicy-controller.md) - ANP enforcement
- [UDN Controller](../../controllers/ovn-controller/udnenabledsvc-controller.md) - UDN lifecycle
- [Network Connect Controller](../../controllers/ovn-controller/networkconnect-controller.md) - Cross-UDN routing

### Architecture

- [Architecture Overview](../../architecture/index.md) - OVN-Kubernetes architecture
- [Interconnect Mode](../../architecture/index.md#architecture-mode-interconnect) - Distributed zone architecture
- [Network Policy](../../features/network-security-controls/network-policy.md) - Policy enforcement model

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial advanced flows index (Phase 4, Week 20) |

---

**Status**: ✅ **Week 20 COMPLETE**

**Advanced Flows Documentation**:
- ✅ AdminNetworkPolicy (830+ lines)
- ✅ UDN Traffic Flow (680+ lines)
- ✅ Network Connect (850+ lines)
- ✅ BGP Route Advertisement (850+ lines)
- ✅ Advanced Flows Index (this document)

**Total**: 5 documents, 3,700+ lines of comprehensive advanced networking documentation

**Phase 4 Complete**: All 4 weeks finished (Weeks 17-20)
- Week 17: Pod Lifecycle Flows (6 docs, 3,207 lines)
- Week 18: Service & Load Balancing (6 docs, 3,890 lines)
- Week 19: Egress Traffic Flows (6 docs, 3,780 lines)
- Week 20: Advanced Flows (5 docs, 3,700+ lines)

**Total Phase 4**: 23 documents, 14,577+ lines

**Next**: Phase 4 wrap-up and Phase 5 planning

<!-- code-validated: d1130b92a 2026-12-01 -->
