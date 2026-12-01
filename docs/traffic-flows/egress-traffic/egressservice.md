# EgressService Traffic Flow

> **Last Updated**: 2026-04-20
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document EgressService source IP assignment for service traffic

---

## Overview

EgressService assigns a specific source IP to egress traffic from a Kubernetes Service's endpoints. Unlike EgressIP (which applies to pods), EgressService applies to traffic from service backends, providing a stable source IP for service-level egress.

**Key Concepts**:
- **Service-Level**: Applies to all pods behind a service (via service selector)
- **Node Assignment**: EgressService IP assigned to specific node
- **SNAT Override**: Service backend traffic SNATted to EgressService IP (not node IP or EgressIP)
- **Use Case**: When external systems need to allowlist based on service identity (not pod identity)

---

## EgressService Custom Resource

**Example EgressService CR**:

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api-egress
  namespace: backend
spec:
  # Reference to Service
  sourceIPBy: LoadBalancerIP  # Or: Network

  # Node selector for EgressService IP assignment
  nodeSelector:
    matchLabels:
      egress-zone: us-east-1a

status:
  host: node1  # Node where EgressService IP is assigned
```

**Spec Fields**:
- **sourceIPBy**:
  - `LoadBalancerIP`: Use Service's LoadBalancer external IP as source
  - `Network`: Allocate new IP from network pool
- **nodeSelector** (optional): Restrict EgressService IP to specific nodes

**Status Fields**:
- **host**: Node where EgressService IP is assigned

---

## Difference: EgressIP vs EgressService

### EgressIP
**Scope**: Pod-level

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
spec:
  podSelector:
    matchLabels:
      app: backend
  egressIPs:
  - 203.0.113.10
```

**Behavior**:
- All pods with `app=backend` label → source IP = 203.0.113.10
- Applied to **pod identity** (pod labels)

### EgressService
**Scope**: Service-level

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-egress
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP
```

**Behavior**:
- All traffic from **Service endpoints** → source IP = Service LoadBalancer IP
- Applied to **service identity** (service backends)

**Key Difference**: EgressService uses service's external IP as source for egress traffic from service backends.

---

## Traffic Flow Scenario

**Topology**:
```
┌─────────────────────────────────────────────────────────────────┐
│ Node 1                                                          │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ Service      │                                               │
│  │ Backend Pod  │                                               │
│  │              │                                               │
│  │ 10.128.0.10  │                                               │
│  └──────┬───────┘                                               │
│         │                                                       │
│         │ Accesses external API:                               │
│         │ curl https://partner-api.example.com                 │
│         │                                                       │
│         │           Node Switch (node1)                         │
│         │     ┌──────────────────────────┐                      │
│         └────►│ Identify as service      │                      │
│               │ backend                  │                      │
│               └────────┬─────────────────┘                      │
│                        │                                        │
│               ┌────────▼─────────┐                              │
│               │ Gateway Router   │                              │
│               │ (GR_node1)       │                              │
│               │                  │                              │
│               │ NAT Rule:        │                              │
│               │ Service backend  │                              │
│               │ 10.128.0.10 →    │                              │
│               │ 203.0.113.20     │                              │
│               │ (LoadBalancer IP)│                              │
│               └────────┬─────────┘                              │
│                        │                                        │
│               ┌────────▼─────────┐                              │
│               │ eth0 (node1)     │                              │
│               │ 203.0.113.20/32  │                              │
│               └────────┬─────────┘                              │
└─────────────────────────┼─────────────────────────────────────────┘
                          │
                          │ Source IP: 203.0.113.20
                          │ (Service LoadBalancer IP)
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│ External Network                                                │
│                                                                 │
│  ┌──────────────┐                                               │
│  │ Partner API  │                                               │
│  │              │                                               │
│  │ Allowlist:   │                                               │
│  │ 203.0.113.20 │                                               │
│  └──────────────┘                                               │
└─────────────────────────────────────────────────────────────────┘

Service: backend-api (LoadBalancer)
  ClusterIP: 10.96.0.100
  LoadBalancer IP: 203.0.113.20
  Backends: 10.128.0.10, 10.128.0.11

EgressService: backend-api-egress
  sourceIPBy: LoadBalancerIP
  Assigned Node: node1
```

**Test Setup**:

```bash
# Create LoadBalancer service
kubectl expose deployment backend --name=backend-api --type=LoadBalancer \
  --port=80 --target-port=8080

# Wait for external IP
kubectl get svc backend-api
NAME          TYPE           CLUSTER-IP     EXTERNAL-IP     PORT(S)
backend-api   LoadBalancer   10.96.0.100    203.0.113.20    80:30080/TCP

# Create EgressService
cat <<EOF | kubectl apply -f -
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api-egress
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP
EOF

# Test from backend pod (service endpoint)
kubectl exec -n backend backend-pod-1 -- curl https://partner-api.example.com
# Source IP seen by partner API: 203.0.113.20 (Service LoadBalancer IP)
```

---

## Packet Flow - Service Backend to External

### Scenario: Backend Pod Accesses External (with EgressService)

**Backend pod accesses external destination**:

```bash
# From service backend pod
kubectl exec -n backend backend-pod-1 -- curl https://partner-api.example.com
```

**Packet Flow Table**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Pod netns | 10.128.0.10:54321 | 198.51.100.50:443 | Backend pod sends |
| 2 | OVS br-int | 10.128.0.10:54321 | 198.51.100.50:443 | Packet enters switch |
| 3 | Node switch | 10.128.0.10:54321 | 198.51.100.50:443 | Check if service backend |
| 4 | Node switch | 10.128.0.10:54321 | 198.51.100.50:443 | **Match: Pod is service endpoint** |
| 5 | Cluster router | 10.128.0.10:54321 | 198.51.100.50:443 | Route to GR |
| 6 | Join switch | 10.128.0.10:54321 | 198.51.100.50:443 | Cluster router → GR |
| 7 | Gateway router | 10.128.0.10:54321 | 198.51.100.50:443 | Enter GR_node1 |
| 8 | Gateway router (SNAT) | **203.0.113.20:12345** | 198.51.100.50:443 | **SNAT to LoadBalancer IP** |
| 9 | eth0 (node1) | 203.0.113.20:12345 | 198.51.100.50:443 | Exit via node interface |
| 10 | External network | 203.0.113.20:12345 | 198.51.100.50:443 | Route to destination |
| 11 | Partner API | 203.0.113.20:12345 | 198.51.100.50:443 | API receives request |

**Return Traffic**:

| Step | Where | srcIP:port | dstIP:port | Comment |
|------|-------|------------|------------|---------|
| 1 | Partner API | 198.51.100.50:443 | 203.0.113.20:12345 | API sends reply |
| 2 | External network | 198.51.100.50:443 | 203.0.113.20:12345 | Route to node1 |
| 3 | eth0 (node1) | 198.51.100.50:443 | 203.0.113.20:12345 | Packet arrives |
| 4 | Gateway router | 198.51.100.50:443 | 203.0.113.20:12345 | Conntrack match |
| 5 | Gateway router (un-SNAT) | 198.51.100.50:443 | **10.128.0.10:54321** | **Dest restored to pod IP** |
| 6 | Join switch | 198.51.100.50:443 | 10.128.0.10:54321 | GR → cluster router |
| 7 | Cluster router | 198.51.100.50:443 | 10.128.0.10:54321 | Route to node switch |
| 8 | Node switch | 198.51.100.50:443 | 10.128.0.10:54321 | Route to pod |
| 9 | OVS br-int | 198.51.100.50:443 | 10.128.0.10:54321 | Output to veth |
| 10 | Pod netns | 198.51.100.50:443 | 10.128.0.10:54321 | Pod receives reply |

**Key Observations**:
- **Step 4**: Pod identified as service backend (matches service selector)
- **Step 8**: SNAT to LoadBalancer IP (203.0.113.20), not node IP or EgressIP
- **External API sees**: Source IP = 203.0.113.20 (Service identity)
- **Return traffic**: Routed to node1 (where LoadBalancer IP is assigned)

---

## sourceIPBy Modes

### Mode 1: LoadBalancerIP

**Use Service's LoadBalancer external IP as source**:

```yaml
spec:
  sourceIPBy: LoadBalancerIP
```

**Requirements**:
- Service must be type `LoadBalancer`
- Service must have `.status.loadBalancer.ingress[].ip` allocated

**Behavior**:
```
Service LoadBalancer IP: 203.0.113.20
Backend pod egress → SNAT to 203.0.113.20
```

**Advantages**:
- Reuses existing LoadBalancer IP (no additional IP needed)
- Source IP matches service's public identity

**Limitations**:
- Only works with LoadBalancer services (not ClusterIP or NodePort)
- LoadBalancer IP must be allocated

### Mode 2: Network

**Source IP decided by the host network the traffic is routed through**:

```yaml
spec:
  sourceIPBy: Network
  network: <network-name>  # Optional: specify network
```

**Behavior**:
- No IP is allocated and no node is selected: cluster-manager sets `status.host` to a special "no SNAT" value
- Each node keeps its local endpoints' egress traffic on that node and does not SNAT it to the LoadBalancer IP
- `network` names a host routing table (e.g. a VRF); ovnkube-node adds `ip rule` entries (priority 5000) so the endpoints' traffic is routed with that table, and the source IP is whatever that network's routing/masquerading yields
- Only supported in local gateway mode

**Advantages**:
- Works with any service type (ClusterIP, NodePort, LoadBalancer)
- Dedicated IP for service egress (independent of LoadBalancer IP)

**Limitations**:
- Requires additional IP allocation
- Must configure external routing for allocated IP

---

## OVN Database State

### NBDB NAT Rule for EgressService

```bash
# Show NAT rule on gateway router
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find NAT type=snat external_ip="203.0.113.20"

_uuid               : egresssvc-uuid
external_ip         : "203.0.113.20"  # Service LoadBalancer IP
external_mac        : []
logical_ip          : "10.128.0.10,10.128.0.11"  # Service backend IPs
logical_port        : []
options             : {
    stateless="false",
    egressservice="backend/backend-api-egress"
}
type                : snat

# List all SNAT rules
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-nat-list GR_node1

TYPE             EXTERNAL_IP        LOGICAL_IP            EXTERNAL_MAC         LOGICAL_PORT
snat             203.0.113.20       10.128.0.10           []                   []
snat             203.0.113.20       10.128.0.11           []                   []
```

**NAT Rule Fields**:
- **external_ip**: Service LoadBalancer IP (or Network-allocated IP)
- **logical_ip**: Service backend pod IPs
- **options.egressservice**: Reference to EgressService CR

### Identifying and Steering Service Backends

**EgressService identifies backends via the Service's EndpointSlices**. In ovnkube-controller (`go-controller/pkg/ovn/controller/egressservice/`), `Controller.syncEgressService` calls `allEndpointsFor`:

```go
// go-controller/pkg/ovn/controller/egressservice/egressservice_zone_service.go
// Returns cluster-networked endpoints for the given service grouped by IPv4/IPv6.
// v[4|6]LocalEndpoints contains endpoints hosted in the local zone.
// v[4|6]RemoteEndpoints contains endpoints hosted in remote zones.
func (c *Controller) allEndpointsFor(svc *corev1.Service) (
    v4LocalEndpoints, v6LocalEndpoints, v4RemoteEndpoints, v6RemoteEndpoints sets.Set[string],
    err error) {
    // Get the endpoint slices associated to the Service
    // ...
    endpointSlices, err := c.endpointSliceLister.EndpointSlices(svc.Namespace).List(esLabelSelector)
    // ...
    podIPs, err := util.EgressServicePodIPs(svc, c.podLister)
    // ...
    for _, eps := range endpointSlices {
        // ... skip FQDN slices, pick the v4 or v6 sets
        for _, ep := range eps.Endpoints {
            // ... ignore endpoints without a node or with an unknown zone
            for _, ip := range ep.Addresses {
                ipStr := utilnet.ParseIPSloppy(ip).String()
                if podIPs[ipStr] == *ep.NodeName && !services.IsHostEndpoint(ipStr, &util.DefaultNetInfo{}) {
                    // ... insert into the local or remote set
                }
            }
        }
    }
    return
}
```

Endpoint readiness is not checked. An endpoint address is only used if it belongs to a non-host-networked pod of the namespace that runs on the endpoint's node (`util.EgressServicePodIPs`).

For each endpoint the zone controller then creates a reroute logical router policy on the cluster router (`createOrUpdateLogicalRouterPoliciesOps`): match `ip4.src == <endpoint IP>`, priority `EgressSVCReroutePriority` (101), next hop the management port IP of the node in `status.host` when that node is in the local zone, or that node's transit switch IP when it is in a remote zone. This steers the backend's egress traffic to the host network stack of the selected node, where ovnkube-node performs the SNAT to the LoadBalancer IP.

---

## SBDB Logical Flows

### SNAT Flow for EgressService

```bash
# Show logical flows for EgressService SNAT
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-sbctl lflow-list GR_node1 | grep "nat_snat.*203.0.113.20"

table=3(lr_out_snat), priority=125, match=(ip4 && ip4.src == 10.128.0.10),
    action=(ct_snat(203.0.113.20);)

table=3(lr_out_snat), priority=125, match=(ip4 && ip4.src == 10.128.0.11),
    action=(ct_snat(203.0.113.20);)
```

**Flow Breakdown**:
- **table=3**: `lr_out_snat` (Logical Router Egress SNAT)
- **priority=125**: Higher than EgressIP (120) and default node SNAT (100)
- **match**: Service backend pod IPs
- **action**: `ct_snat(203.0.113.20)` - SNAT to Service LoadBalancer IP

**Priority Hierarchy**:
```
Priority 125: EgressService SNAT (highest)
  ↓
Priority 120: EgressIP SNAT
  ↓
Priority 100: Default node IP SNAT (lowest)
```

**Why higher priority?**
- EgressService should override EgressIP and default SNAT for service backends
- Service identity takes precedence over pod or node identity

---

## Interaction with EgressIP

### Scenario: Pod has Both EgressIP and is Service Backend

**Setup**:

```yaml
# EgressIP for all production pods
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: production-egressip
spec:
  podSelector:
    matchLabels:
      env: production
  egressIPs:
  - 203.0.113.10

---
# EgressService for backend-api service
apiVersion: k8s.ovn.org/v1
kind: EgressService
metadata:
  name: backend-api-egress
  namespace: backend
spec:
  sourceIPBy: LoadBalancerIP  # Service IP: 203.0.113.20

---
# Backend pod (matches both EgressIP and is service endpoint)
apiVersion: v1
kind: Pod
metadata:
  name: backend-pod-1
  namespace: backend
  labels:
    env: production  # Matches EgressIP selector
    app: backend-api  # Service selector
```

**Which SNAT rule applies?**

**Answer**: **EgressService SNAT takes precedence** (priority 125 > 120)

**Behavior**:
```
Backend pod egress traffic → SNAT to 203.0.113.20 (Service LoadBalancer IP)
  (NOT 203.0.113.10 - EgressIP)
```

**NAT Rule Evaluation**:

| Source Pod | EgressIP Match? | EgressService Match? | SNAT Result |
|------------|-----------------|----------------------|-------------|
| backend-pod-1 | Yes (env=production) | Yes (service backend) | **203.0.113.20** (EgressService) |
| other-pod (env=production) | Yes | No | 203.0.113.10 (EgressIP) |
| another-pod (no labels) | No | No | 192.168.1.10 (node IP) |

---

## Node Assignment for EgressService IP

### Assignment Logic

**One node is selected as the egress host for each EgressService**. The selection is done centrally by cluster-manager (`go-controller/pkg/clustermanager/egressservice/`), in `Controller.syncEgressService`:

1. The EgressService and the Service with the same namespace/name are fetched. If `sourceIPBy` is `Network`, no node is selected: the status host is set to the special "no SNAT" value (only supported in local gateway mode) and the function returns.
2. If the Service has no LoadBalancer ingress IP, or has no cluster-networked endpoints (`backendNodesFor`), the status host is cleared.
3. Otherwise the node selector from `spec.nodeSelector` is used (restricted to the endpoints' nodes when the Service has `externalTrafficPolicy: Local`) and a node is picked with `selectNodeFor`.
4. The result is written to `status.host` (`setEgressServiceHost`) and the node is labelled for the service (`labelNodeForService`).

```go
// go-controller/pkg/clustermanager/egressservice/egressservice_cluster_node.go
// Returns the most suitable nodeState of the node for the given selector -
// The most suitable node being one that matches the selector with the
// least amount of allocations and is not in a "draining" state.
func (c *Controller) selectNodeFor(selector labels.Selector) (*nodeState, error) {
    nodes, err := c.watchFactory.GetNodesBySelector(selector)
    // ...
    allReadyNodes := sets.New[string]()
    for _, n := range nodes {
        if nodeIsReady(n) {
            allReadyNodes.Insert(n.Name)
        }
    }

    cachedNames, cachedStates := c.cachedNodesFor(selector)

    freeNodes := allReadyNodes.Difference(cachedNames)
    if freeNodes.Len() > 0 {
        // We have a matching node with 0 allocations, we can just use it
        // instead of using one from the cache.
        node, _ := freeNodes.PopAny()
        return c.nodeStateFor(node)
    }

    // ... otherwise sort cachedStates by number of allocations and return
    // the first node that is not draining

    return nil, fmt.Errorf("no suitable node for selector: %s", selector.String())
}
```

**Node Configuration**:

Cluster-manager does not configure any IP. The LoadBalancer ingress IP is not added to a node interface by OVN-Kubernetes; attracting return traffic for it to the selected node is left to the LoadBalancer implementation (the node label lets it announce the service only from that node). On the selected node, the ovnkube-node EgressService controller (`go-controller/pkg/node/controllers/egressservice/egressservice_node.go`, `Controller.syncEgressService`) programs the SNAT when `shouldConfigureEgressSVC` is true for this node:

```bash
# On assigned node (node1): endpoint IP -> LoadBalancer IP SNAT mappings
nft list map inet ovn-kubernetes egress-service-snat-v4

# ip rules created when spec.network is set (priority 5000)
ip rule show | grep 5000
```

---

## Verification Commands

### Check EgressService Status

```bash
# Get EgressService
kubectl get egressservice -n backend backend-api-egress

# Check assigned node
kubectl get egressservice -n backend backend-api-egress -o jsonpath='{.status.host}'
# Output: node1
```

### Check Service LoadBalancer IP

```bash
# Get service LoadBalancer IP
kubectl get svc backend-api -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
# Output: 203.0.113.20
```

### Check NAT Rules

```bash
# List SNAT rules for EgressService
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl find NAT options:egressservice="backend/backend-api-egress"

# Check SNAT to Service LoadBalancer IP
kubectl exec -n ovn-kubernetes ovnkube-node-node1 -c northd -- \
  ovn-nbctl lr-nat-list GR_node1 | grep 203.0.113.20
```

### Test Source IP

```bash
# From service backend pod, check source IP
kubectl exec -n backend backend-pod-1 -- curl -s https://ifconfig.me
# Should return: 203.0.113.20 (Service LoadBalancer IP)

# From non-backend pod, check source IP
kubectl exec -n backend other-pod -- curl -s https://ifconfig.me
# Returns: node IP or EgressIP (not Service LoadBalancer IP)
```

---

## Common Issues

### Issue 1: Backend Pod Still Using Node IP

**Symptom**: Service backend egress shows node IP, not Service LoadBalancer IP

**Possible Causes**:
1. EgressService not created or not applied to service
2. Service doesn't have LoadBalancer IP allocated
3. NAT rule not created

**Debug**:

```bash
# Check EgressService status
kubectl get egressservice -n backend

# Check Service LoadBalancer IP
kubectl get svc backend-api -o yaml | grep -A5 loadBalancer

# Check NAT rules
ovn-nbctl lr-nat-list GR_node1 | grep <loadbalancer-ip>
```

**Fix**: Verify LoadBalancer IP allocated, restart EgressService controller.

### Issue 2: sourceIPBy: LoadBalancerIP but Service is ClusterIP

**Symptom**: EgressService not working, no SNAT rule created

**Cause**: sourceIPBy: LoadBalancerIP requires Service type LoadBalancer

**Fix**: Change Service to type LoadBalancer or use sourceIPBy: Network

```yaml
spec:
  sourceIPBy: Network
  network: default
```

### Issue 3: EgressService IP Not on Node Interface

**Symptom**: EgressService IP assigned but not configured on interface

**Debug**:

```bash
# Check assigned node
kubectl get egressservice <name> -o jsonpath='{.status.host}'

# On assigned node, check interface
ip addr show eth0 | grep <egressservice-ip>
```

**Fix**: Restart zone controller on assigned node, check permissions.

---

## See Also

- [EgressIP Traffic Flow](egressip-traffic.md) - Pod-level egress IP assignment
- [EgressFirewall](egressfirewall.md) - Firewall rules for egress traffic
- [EgressQoS](egressqos.md) - QoS marking for egress traffic
- [EgressService Controller](../../controllers/ovn-controller/egressservice-zone-controller.md) - Controller implementation

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-20 | Documentation Team | Initial EgressService flow (Phase 4, Week 19) |

<!-- code-validated: d1130b92a 2026-12-01 -->
