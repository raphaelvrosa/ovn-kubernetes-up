# Network Policies

## Overview

**NetworkPolicies** in OVN-Kubernetes provide L3/L4 traffic filtering for pods, implementing Kubernetes network security controls. They function as a distributed firewall, enforcing ingress and egress rules at the OVN layer using ACLs (Access Control Lists).

**Key Features:**
- **Pod-Level Firewall**: Ingress/egress traffic control per pod
- **Label-Based Selection**: Select pods and peers using Kubernetes labels
- **Namespace Isolation**: Isolate traffic between namespaces
- **Stateful Enforcement**: Connection tracking for bidirectional flows
- **Default-Deny Capability**: Explicit allow-list security model
- **OVN ACL Implementation**: High-performance filtering at virtual switch layer

**Policy Types:**
- **Ingress**: Controls incoming traffic TO selected pods
- **Egress**: Controls outgoing traffic FROM selected pods

---

## Architecture

### Components Involved

| Component | Role | Location |
|-----------|------|----------|
| **NetworkPolicy Controller** | Watches NetworkPolicy CRDs, creates OVN ACLs | ovnkube-controller (per-node) |
| **Address Set Manager** | Groups pod IPs by label selectors | ovnkube-controller |
| **OVN ACLs** | Firewall rules on logical switches | NBDB (per-node) |
| **Port Groups** | Groups of Logical Switch Ports for policy application | NBDB |
| **ovn-controller** | Translates ACLs to OpenFlow rules | Every node |
| **OVS** | Enforces OpenFlow rules (packet filtering) | Every node (br-int) |

### High-Level Flow

**NetworkPolicy Creation:**
1. **User creates** NetworkPolicy via `kubectl apply`
2. **Kubernetes API** stores NetworkPolicy in etcd
3. **NetworkPolicy Controller** (per-node) watches for NetworkPolicy events
4. **Controller** converts NetworkPolicy to OVN ACLs:
   - Creates **Port_Group** for podSelector
   - Creates **Address_Set** for peer selectors (namespaceSelector, podSelector)
   - Creates **ACL** rules with match expressions
5. **OVN NBDB** stores ACLs
6. **ovn-northd** translates ACLs to logical flows (SBDB)
7. **ovn-controller** programs OpenFlow rules in br-int
8. **OVS** enforces rules on pod traffic

**Packet Enforcement:**
- **Ingress**: Evaluated when packet enters pod's Logical Switch Port
- **Egress**: Evaluated when packet exits pod's Logical Switch Port
- **Action**: allow-related (allow + connection tracking) or drop

---

## OVN ACL Implementation

### ACL Structure

An OVN ACL is a firewall rule with:
- **Match Expression**: Packet match criteria (IP, port, protocol)
- **Action**: `allow-related`, `drop`, `reject`
- **Direction**: `to-lport` (ingress), `from-lport` (egress)
- **Priority**: 1-32767 (higher = evaluated first)
- **Applied To**: Port_Group (set of Logical Switch Ports)

**Example ACL:**

```text
ACL: 1001
  Direction: to-lport (ingress)
  Match: outport == @pg_default_deny_all && ip4
  Action: drop
  Priority: 1000
  Log: false
```

**Translation to English:**
"Drop all IPv4 traffic TO pods in Port_Group 'pg_default_deny_all'"

---

### Port Groups

**Port_Group** is an OVN object that groups Logical Switch Ports (pods) by label selectors.

**Purpose**: Apply ACLs to all pods matching a podSelector without updating ACL for each pod.

**Example:**

```bash
# NetworkPolicy targets pods with label app=web
ovn-nbctl list Port_Group
# Output:
# name: "pg_app_web"
# ports: [<uuid-pod1>, <uuid-pod2>, <uuid-pod3>]
# acls: [<uuid-acl1>, <uuid-acl2>]

# When new pod with app=web starts, it's automatically added to Port_Group
# ACLs apply immediately without reconfiguration
```

---

### Address Sets

**Address_Set** is an OVN object that stores a set of IP addresses for policy matching.

**Purpose**: Represent "peers" in NetworkPolicy (podSelector, namespaceSelector) as IP sets.

**Example:**

```bash
# NetworkPolicy allows traffic from pods with label role=frontend
ovn-nbctl list Address_Set
# Output:
# name: "as_role_frontend_v4"
# addresses: ["10.244.1.5", "10.244.2.3", "10.244.3.7"]

# ACL match uses this set:
# Match: ip4.src == $as_role_frontend_v4 && outport == @pg_app_web
```

**Dynamic Updates**:
- When pod with `role=frontend` is created, its IP is added to `as_role_frontend_v4`
- When pod is deleted, its IP is removed
- **No ACL reconfiguration needed** - Address_Set is updated in place

---

### ACL Priority Model

OVN-Kubernetes uses a **priority hierarchy** for ACLs:

| Priority Range | Purpose | Example |
|----------------|---------|---------|
| **2000-2999** | Default allow (before policies applied) | Allow DNS, localhost |
| **1000-1999** | **Ingress Allow** (NetworkPolicy allow rules) | Allow from frontend to backend |
| **1000-1999** | **Egress Allow** (NetworkPolicy allow rules) | Allow to DNS server |
| **1000** | **Default Deny** (if any policy selects pod) | Deny all ingress, deny all egress |
| **900-999** | **Default Allow Arp/Neighbor Discovery** | Allow ARP, IPv6 ND |
| **0-899** | Reserved for future use | - |

**Evaluation Order** (highest priority first):
1. **Default allow rules** (2000+) - DNS, localhost
2. **Explicit allow rules** (1000-1999) - NetworkPolicy ingress/egress
3. **Default deny rules** (1000) - If any policy selects pod, default deny others
4. **ARP/ND allow** (900-999) - Layer 2 discovery

**Key Concept: Default Deny is Implicit**

If **any** NetworkPolicy selects a pod (via podSelector), then:
- Default ACL with priority 1000 is created: **drop all ingress** (if ingress policy exists)
- Default ACL with priority 1000 is created: **drop all egress** (if egress policy exists)
- Only explicitly allowed traffic passes (allow-list model)

---

## NetworkPolicy Examples

### Example 1: Deny All Ingress

**Use Case**: Isolate namespace, block all incoming traffic.

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-ingress
  namespace: production
spec:
  podSelector: {}  # Selects all pods in namespace
  policyTypes:
  - Ingress
  # No ingress rules = deny all
```

**Resulting OVN ACLs:**

```bash
# Port Group for all pods in production namespace
Port_Group: "pg_production_all"
  ports: [<all-pod-lsps-in-production>]

# ACL: Drop all ingress
ACL: direction=to-lport priority=1000
  match: outport == @pg_production_all && ip
  action: drop
```

**Effect**: All pods in `production` namespace reject all incoming connections.

---

### Example 2: Allow Specific Ingress

**Use Case**: Allow traffic from `frontend` pods to `backend` pods on port 8080.

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-frontend-to-backend
  namespace: production
spec:
  podSelector:
    matchLabels:
      app: backend
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: frontend
    ports:
    - protocol: TCP
      port: 8080
```

**Resulting OVN ACLs:**

```bash
# Port Group for backend pods
Port_Group: "pg_production_backend"
  ports: [<backend-pod-lsps>]

# Address Set for frontend pods
Address_Set: "as_production_frontend_v4"
  addresses: ["10.244.1.5", "10.244.2.3"]

# ACL: Allow from frontend to backend:8080
ACL: direction=to-lport priority=1500
  match: ip4.src == $as_production_frontend_v4 && \
         outport == @pg_production_backend && \
         tcp.dst == 8080
  action: allow-related

# ACL: Default deny all other ingress
ACL: direction=to-lport priority=1000
  match: outport == @pg_production_backend && ip
  action: drop
```

**Effect:**
- Backend pods accept connections from frontend pods on TCP/8080
- All other ingress traffic to backend pods is dropped

---

### Example 3: Allow Egress to Specific CIDR

**Use Case**: Allow pods to reach external database at `192.168.100.5/32` on port 5432.

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-egress-to-db
  namespace: production
spec:
  podSelector:
    matchLabels:
      app: backend
  policyTypes:
  - Egress
  egress:
  - to:
    - ipBlock:
        cidr: 192.168.100.5/32
    ports:
    - protocol: TCP
      port: 5432
```

**Resulting OVN ACLs:**

```bash
# ACL: Allow egress to 192.168.100.5:5432
ACL: direction=from-lport priority=1500
  match: ip4.dst == 192.168.100.5/32 && \
         inport == @pg_production_backend && \
         tcp.dst == 5432
  action: allow-related

# ACL: Default deny all other egress
ACL: direction=from-lport priority=1000
  match: inport == @pg_production_backend && ip
  action: drop
```

**Effect:**
- Backend pods can connect to `192.168.100.5:5432` (PostgreSQL)
- All other egress traffic from backend pods is dropped (including DNS!)

**Common Pitfall**: Forgetting to allow DNS egress.

**Fix: Allow DNS explicitly:**

```yaml
egress:
- to:
  - namespaceSelector:
      matchLabels:
        name: kube-system
    podSelector:
      matchLabels:
        k8s-app: kube-dns
  ports:
  - protocol: UDP
    port: 53
- to:
  - ipBlock:
      cidr: 192.168.100.5/32
  ports:
  - protocol: TCP
    port: 5432
```

---

### Example 4: Namespace-to-Namespace Isolation

**Use Case**: Allow `frontend` namespace to talk to `backend` namespace, deny all other cross-namespace traffic.

**Frontend Namespace:**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-to-backend-ns
  namespace: frontend
spec:
  podSelector: {}
  policyTypes:
  - Egress
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          name: backend
```

**Backend Namespace:**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-from-frontend-ns
  namespace: backend
spec:
  podSelector: {}
  policyTypes:
  - Ingress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          name: frontend
```

**Resulting OVN ACLs:**

```bash
# Address Set for all pods in backend namespace
Address_Set: "as_ns_backend_v4"
  addresses: ["10.244.3.0/24"]  # All IPs in backend namespace

# ACL: Allow frontend egress to backend namespace
ACL: direction=from-lport priority=1500
  match: ip4.dst == $as_ns_backend_v4 && inport == @pg_frontend_all
  action: allow-related

# ACL: Allow backend ingress from frontend namespace
ACL: direction=to-lport priority=1500
  match: ip4.src == $as_ns_frontend_v4 && outport == @pg_backend_all
  action: allow-related
```

**Effect**: Pods in `frontend` can talk to pods in `backend`, but no other cross-namespace traffic is allowed.

---

## Stateful Connection Tracking

OVN ACLs use **connection tracking (conntrack)** for stateful firewall behavior.

### allow-related Action

When an ACL uses `action: allow-related`:

1. **First packet** (SYN for TCP) matches ACL → **allowed**
2. **Connection state created** in conntrack table
3. **Return packets** (SYN-ACK, ACK, data) match conntrack state → **allowed implicitly**
4. **No explicit return rule needed**

**Example:**

```text
# NetworkPolicy allows frontend → backend:8080 ingress
# ACL created:
ACL: priority=1500 direction=to-lport
  match: ip4.src == $frontend && tcp.dst == 8080
  action: allow-related

# Traffic flow:
# 1. Frontend sends SYN to backend:8080 → Matches ACL → allowed
# 2. Connection state created: (frontend_ip, backend_ip, 8080, ESTABLISHED)
# 3. Backend sends SYN-ACK → Matches conntrack state → allowed (no ACL needed)
# 4. Data packets → Matched by conntrack → allowed
```

### Conntrack Table

**Location**: Linux kernel conntrack table on each node

**Entries:**

```bash
# View conntrack entries
conntrack -L | grep 10.244.1.5

# Example entry:
tcp   ESTABLISHED src=10.244.1.5 dst=10.244.2.3 sport=48392 dport=8080 \
      src=10.244.2.3 dst=10.244.1.5 sport=8080 dport=48392 [ASSURED]
```

**Timeout**: 120 seconds idle (TCP), 30 seconds (UDP)

**Cleanup**: When connection closes (FIN/RST) or timeout, conntrack entry removed.

---

## Performance Characteristics

### ACL Evaluation Overhead

**Per-Packet Cost:**
- **No NetworkPolicies**: ~1-2 µs overhead (no ACL evaluation)
- **With NetworkPolicies**: ~5-10 µs overhead (ACL lookup + conntrack)

**Optimization**: OVS uses megaflows to cache ACL decisions, reducing per-packet cost.

### Scaling

| Metric | Limit | Notes |
|--------|-------|-------|
| **NetworkPolicies per namespace** | 100+ | Each creates ACLs |
| **ACLs per Port_Group** | 1000+ | OVN handles efficiently |
| **Address_Set size** | 10,000+ IPs | Dynamic updates are fast |
| **Port_Group size** | 1000+ pods | Re-evaluation on updates |

**Best Practice**: Use broad selectors (fewer Port_Groups) rather than many fine-grained policies.

---

## Logging and Auditing

### ACL Logging

Enable logging for NetworkPolicy enforcement:

```bash
# Enable logging on ACL (not exposed in NetworkPolicy API)
# Requires manual OVN NBDB manipulation

ovn-nbctl set ACL <acl-uuid> log=true severity=info name="allow-frontend"

# View logs
journalctl -u ovn-controller | grep ACL
```

**Log Format:**

```text
ACL: allow-frontend: action=allow-related, match=ip4.src==10.244.1.5 && tcp.dst==8080
```

**Use Cases:**
- Debugging denied traffic (why is my connection blocked?)
- Security auditing (who accessed what?)
- Compliance (log all access to PCI/HIPAA workloads)

**Warning**: Logging every packet is **expensive** (high CPU overhead). Use for debugging only.

---

## Default Policies

### Kubernetes Default: Allow All

**Without any NetworkPolicy:**
- All pods can communicate with all pods
- All pods can egress to internet
- This is the **Kubernetes default** (flat network)

**Why?** Usability - applications work out of the box without network configuration.

### Recommended Default: Deny All, Explicit Allow

For **production environments**, use a default-deny model:

**Step 1: Deny all ingress**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-ingress
  namespace: production
spec:
  podSelector: {}
  policyTypes:
  - Ingress
```

**Step 2: Deny all egress (except DNS)**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-egress
  namespace: production
spec:
  podSelector: {}
  policyTypes:
  - Egress
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          name: kube-system
    podSelector:
      matchLabels:
        k8s-app: kube-dns
    ports:
    - protocol: UDP
      port: 53
```

**Step 3: Add explicit allow rules**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-frontend-to-backend
  namespace: production
spec:
  podSelector:
    matchLabels:
      app: backend
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: frontend
    ports:
    - protocol: TCP
      port: 8080
```

**Effect**: Only explicitly allowed traffic is permitted (zero-trust network).

---

## Admin Network Policies (ANP)

**Admin Network Policies** are a cluster-wide extension of NetworkPolicies, providing:
- **Cluster-Wide Enforcement**: Override namespace-level NetworkPolicies
- **Baseline Policies**: Apply to all namespaces by default
- **Priority-Based**: Higher priority ANPs override lower priority

**Use Cases:**
- **Security Baselines**: "No namespace can egress to 10.0.0.0/8"
- **Compliance**: "PCI namespaces cannot talk to non-PCI namespaces"
- **Platform Enforcement**: "All pods must allow traffic from monitoring namespace"

**Status**: Alpha feature, requires API enablement.

For detailed ANP documentation, see [Admin Network Policy](../../features/network-security-controls/admin-network-policy.md).

---

## Integration with Other Features

### NetworkPolicy + Services

**Scenario**: NetworkPolicy allows traffic to `backend` pods, accessed via Service.

**Question**: Does NetworkPolicy match Service IP (ClusterIP) or pod IP?

**Answer**: **Pod IP only**

NetworkPolicies match on:
- Source IP: **Pod IP** (not Service IP)
- Destination IP: **Pod IP** (after DNAT by OVN Load_Balancer)

**Example:**

```yaml
# Service
apiVersion: v1
kind: Service
metadata:
  name: backend-service
spec:
  selector:
    app: backend
  clusterIP: 10.96.50.100
  ports:
  - port: 80
    targetPort: 8080

---
# NetworkPolicy
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-to-backend
spec:
  podSelector:
    matchLabels:
      app: backend
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: frontend
```

**Traffic Flow:**

```text
Frontend pod (10.244.1.5)
  ↓ Send to Service IP (10.96.50.100:80)
OVN Load_Balancer
  ↓ DNAT to backend pod IP (10.96.50.100 → 10.244.2.3:8080)
NetworkPolicy ACL Evaluation
  ↓ Match: src=10.244.1.5 (frontend), dst=10.244.2.3 (backend pod)
  ↓ ACL allows: ip4.src == $frontend && outport == @pg_backend
Backend pod (10.244.2.3:8080)
```

**Key Point**: NetworkPolicy matches **after** Service DNAT, so it sees the real pod IP.

---

### NetworkPolicy + EgressIP

**Scenario**: Pod with NetworkPolicy also has EgressIP for outbound traffic.

**Question**: What source IP does egress traffic have after SNAT?

**Answer**: **EgressIP** (not pod IP)

**NetworkPolicy Match:**
- Egress ACL matches **before** SNAT (sees pod IP as source)
- After NetworkPolicy allows, EgressIP SNAT happens at Gateway Router
- External destination sees EgressIP as source

**Example:**

```yaml
# NetworkPolicy allows egress to 8.8.8.8:53
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-dns
spec:
  podSelector:
    matchLabels:
      app: frontend
  egress:
  - to:
    - ipBlock:
        cidr: 8.8.8.8/32
    ports:
    - protocol: UDP
      port: 53

---
# EgressIP
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: frontend-egressip
spec:
  egressIPs:
  - 172.18.0.100
  namespaceSelector:
    matchLabels:
      name: production
  podSelector:
    matchLabels:
      app: frontend
```

**Traffic Flow:**

```text
Frontend pod (10.244.1.5)
  ↓ Send to 8.8.8.8:53
NetworkPolicy ACL
  ↓ Match: dst=8.8.8.8:53, src=10.244.1.5
  ↓ Allow egress
EgressIP Reroute
  ↓ Reroute to node with EgressIP (172.18.0.100)
Gateway Router SNAT
  ↓ SNAT: 10.244.1.5 → 172.18.0.100
Internet
  ↓ Sees source IP: 172.18.0.100
```

---

## Troubleshooting

### Pod Traffic Being Blocked

**Symptoms:**
- Connection timeout from source pod to destination pod
- `curl` returns "connection refused" or "no route to host"

**Diagnosis:**

```bash
# 1. Check if any NetworkPolicy selects destination pod
kubectl get networkpolicy -n <namespace> -o yaml

# 2. Check OVN Port_Group for destination pod
POD_IP=$(kubectl get pod <pod-name> -n <namespace> -o jsonpath='{.status.podIP}')
ovn-nbctl find Logical_Switch_Port addresses | grep $POD_IP

# Get LSP UUID
LSP_UUID=$(ovn-nbctl find Logical_Switch_Port addresses | grep -B1 $POD_IP | head -1 | awk '{print $1}')

# Find Port_Groups containing this LSP
ovn-nbctl find Port_Group ports | grep $LSP_UUID

# 3. Check ACLs on that Port_Group
ovn-nbctl list ACL | grep -A10 "<port-group-uuid>"

# 4. Check for matching ACL
# Look for ACL with:
#   - direction=to-lport (ingress) or from-lport (egress)
#   - match expression including source/dest IP
#   - action=allow-related or drop

# 5. Test with ovn-trace
ovn-trace --detailed <logical-switch> \
  'inport == "<source-lsp>" && \
   eth.src == <src-mac> && eth.dst == <dst-mac> && \
   ip4.src == <src-ip> && ip4.dst == <dst-ip> && \
   tcp.dst == <port>'
```

**Common Causes:**
- **No allow rule matches**: Default deny is dropping traffic
- **DNS egress blocked**: Pod cannot resolve domain names (add DNS egress rule)
- **Wrong label selector**: podSelector or namespaceSelector doesn't match expected pods

---

### NetworkPolicy Not Enforced

**Symptoms:**
- Created NetworkPolicy but traffic still flows (expected to be blocked)

**Diagnosis:**

```bash
# 1. Check NetworkPolicy was created
kubectl get networkpolicy -n <namespace>

# 2. Check NetworkPolicy Controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller | grep NetworkPolicy

# 3. Verify ACLs were created
ovn-nbctl list ACL

# 4. Check if podSelector matches any pods
kubectl get pods -n <namespace> --show-labels

# 5. Verify ovn-controller is running
kubectl get pods -n ovn-kubernetes | grep ovnkube-node
```

**Common Causes:**
- **podSelector doesn't match**: No pods have the labels specified in podSelector
- **Empty policyTypes**: NetworkPolicy must specify `policyTypes: [Ingress]` or `[Egress]`
- **Controller not running**: ovnkube-controller crashed or not started

---

### Performance Degradation with Many Policies

**Symptoms:**
- High CPU on ovnkube-controller
- Slow pod creation (CNI ADD takes > 5 seconds)
- High OpenFlow rule count in br-int

**Diagnosis:**

```bash
# 1. Count NetworkPolicies
kubectl get networkpolicy --all-namespaces | wc -l

# 2. Count OVN ACLs
ovn-nbctl list ACL | wc -l

# 3. Count Port_Groups
ovn-nbctl list Port_Group | wc -l

# 4. Count Address_Sets
ovn-nbctl list Address_Set | wc -l

# 5. Check OpenFlow rule count
ovs-ofctl dump-flows br-int | wc -l
```

**Optimization:**

1. **Consolidate Policies**: Merge similar NetworkPolicies to reduce ACL count
2. **Use Broad Selectors**: Prefer namespace-level policies over per-pod policies
3. **Limit Policy Churn**: Avoid frequently creating/deleting NetworkPolicies
4. **Monitor OVN CPU**: If ovn-northd CPU > 80%, consider fewer policies or larger nodes

---

## Best Practices

### 1. Start with Default Deny

Always create a baseline deny-all policy, then add explicit allows:

```yaml
# Base: Deny all ingress
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-ingress
spec:
  podSelector: {}
  policyTypes:
  - Ingress

---
# Allow specific traffic
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-frontend
spec:
  podSelector:
    matchLabels:
      app: backend
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: frontend
```

### 2. Always Allow DNS Egress

If using egress policies, **always** allow DNS:

```yaml
egress:
- to:
  - namespaceSelector:
      matchLabels:
        name: kube-system
  - podSelector:
      matchLabels:
        k8s-app: kube-dns
  ports:
  - protocol: UDP
    port: 53
```

### 3. Use Namespace Labels for Multi-Tenant Isolation

Label namespaces, then use `namespaceSelector`:

```bash
# Label namespaces
kubectl label namespace frontend tier=frontend
kubectl label namespace backend tier=backend

# NetworkPolicy: Allow frontend → backend
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-frontend-to-backend
  namespace: backend
spec:
  podSelector: {}
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          tier: frontend
```

### 4. Test Policies in Staging First

NetworkPolicies can **break applications** if misconfigured. Always:
1. Apply policy to staging environment
2. Test all application flows (frontend → backend, pod → external, etc.)
3. Monitor logs for denied traffic
4. Only then apply to production

### 5. Document Policy Intent

Add annotations to NetworkPolicies explaining their purpose:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-frontend-to-backend
  annotations:
    description: "Allow frontend tier to access backend API on port 8080"
    owner: "platform-team"
    jira: "SEC-1234"
spec:
  # ...
```

---

## Related Documentation

- **[Admin Network Policy](../../features/network-security-controls/admin-network-policy.md)** - Cluster-wide network policies
- **[Egress Firewall](egress-firewall.md)** - L3/L4 egress filtering (external destinations)
- **[Pod Networking](pod-networking.md)** - Pod connectivity and IP allocation
- **[Topology](../topology.md)** - OVN logical network topology

---

## Summary

OVN-Kubernetes NetworkPolicies provide:

✅ **Pod-Level Firewall** - Ingress/egress traffic filtering  
✅ **Label-Based Selection** - Dynamic policy application via labels  
✅ **Stateful Enforcement** - Connection tracking for bidirectional flows  
✅ **Default-Deny Capable** - Explicit allow-list security model  
✅ **High Performance** - OVN ACLs at OVS layer, <10 µs overhead  
✅ **Scalable** - 100+ policies, 10K+ IPs in Address_Sets  

**Key Technologies:**
- **OVN ACLs**: Firewall rules on Logical Switches
- **Port_Groups**: Group pods by label selectors for policy application
- **Address_Sets**: Store peer IPs for efficient matching
- **Connection Tracking**: Stateful firewall (allow-related action)

**Security Model:**
- Default: Allow all (Kubernetes flat network)
- Recommended: Default deny + explicit allow (zero-trust)
- Enforcement: At OVN Logical Switch layer (before routing)

For implementation details, see [NetworkPolicy Controller documentation](../../controllers/ovn-controller/networkpolicy-controller.md).

<!-- code-validated: d1130b92a 2026-12-01 -->
