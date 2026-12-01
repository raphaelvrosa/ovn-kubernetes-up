# OVN-Kubernetes Architecture Overview

OVN-Kubernetes is a Kubernetes CNI network plugin built on OVN (Open Virtual
Network) and OVS (Open vSwitch). It translates Kubernetes objects (pods,
services, network policies, and the `k8s.ovn.org` custom resources) into OVN
logical network objects, and OVN programs OVS on every node.

The authoritative description of the components is
[OVN-Kubernetes Architecture](../design/architecture.md). The pages under
`docs/architecture/` add detail on top of it.

---

## Architecture Mode: Interconnect

OVN-Kubernetes has a single deployment architecture: OVN interconnect with
**one zone per node**. Central mode (one RAFT-clustered pair of OVN databases
for the whole cluster) and multi-node zones have been removed from the code;
see [ADR-001](adr/ADR-001-interconnect-mode-only.md) and
[ADR-002](adr/ADR-002-zone-configuration-strategies.md).

What that means on a running cluster:

- Every node runs its own standalone OVN Northbound and Southbound databases,
  `ovn-northd`, `ovn-controller` and an `ovnkube-controller`. They talk to each
  other over local Unix sockets.
- The zone of a node is the node itself; its name is the Kubernetes node name.
  The `--zone` flag still parses but is deprecated and ignored.
- `ovnkube-controller` only creates logical switch ports for pods on its own
  node. Other nodes appear in the local databases as "remote" ports on a
  transit switch plus static routes (see [Topology](topology.md)).
- `ovnkube-cluster-manager` is the only cluster-wide component. It allocates
  per-node resources (node subnets, node IDs, join and transit switch
  addresses) and runs the cluster-scoped controllers.

### Deployed workloads

From the Helm chart (`helm/ovn-kubernetes`, values file
`values-single-node-zone.yaml`):

| Workload | Kind | Containers |
|----------|------|------------|
| `ovnkube-control-plane` | Deployment | `ovnkube-cluster-manager` |
| `ovnkube-node` | DaemonSet | `nb-ovsdb`, `sb-ovsdb`, `ovn-northd`, `ovnkube-controller`, `ovn-controller`, `ovs-metrics-exporter` |
| `ovs-node` | DaemonSet | `ovs-daemons` |
| `ovnkube-identity` | DaemonSet | node identity admission webhook |

The `ovnkube-controller` container runs `ovnkube.sh ovnkube-controller-with-node`:
one `ovnkube` process that hosts both the zone network controllers
(`--init-ovnkube-controller`) and the node controllers and CNI server
(`--init-node`). There is no separate CNI server container.

DPU deployments use the `ovnkube-single-node-zone-dpu` and
`ovnkube-node-dpu-host` charts instead (`values-single-node-zone-dpu.yaml`).

---

## Where to read next

| Topic | Page |
|-------|------|
| Components and why interconnect | [design/architecture.md](../design/architecture.md) |
| OVN logical topology (switches, routers, ports, routes) | [Topology](topology.md), [design/topology.md](../design/topology.md) |
| Shared and local gateway modes | [Gateway Modes](gateway-modes.md), [design/gateway-modes.md](../design/gateway-modes.md) |
| OVS bridges, management port, pod interfaces, nftables | [Data Plane Implementation](data-plane-implementation.md), [design/bridge-flows.md](../design/bridge-flows.md) |
| ACL usage and priorities | [design/acls.md](../design/acls.md) |
| Individual controllers | [Controllers](../controllers/index.md) |
| CRDs | [API reference](../api-reference/index.md) |
| Packet walks | [Traffic flows](../traffic-flows/index.md) |

### C4 pages

- [C1: Context](c4/context.md)
- [C2: Containers](c4/container.md)
- C3: [Cluster Manager](c4/components/cluster-manager.md),
  [OVN Controller](c4/components/ovn-controller.md),
  [Node](c4/components/node.md)
- C4: [Service load balancing](c4/code/service-load-balancing.md)
  (`Controller.syncService()` and `Controller.syncServiceForNetwork()` in
  `go-controller/pkg/ovn/controller/services/services_controller.go`, `EnsureLBs()` in
  `go-controller/pkg/ovn/controller/services/loadbalancer.go`),
  [EgressIP allocation](c4/code/egressip-allocation.md)
  (`egressIPClusterController.reconcileEgressIP()` in
  `go-controller/pkg/clustermanager/egressip_controller.go`,
  `EgressIPController.reconcileEgressIP()` in `go-controller/pkg/ovn/egressip.go`)

### Feature pages

- [Pod Networking](features/pod-networking.md)
- [Network Policies](features/network-policies.md)
- [Egress Firewall](features/egress-firewall.md)

### ADRs

- [ADR-001: Interconnect Mode Only](adr/ADR-001-interconnect-mode-only.md)
- [ADR-002: Zone Configuration Strategies](adr/ADR-002-zone-configuration-strategies.md)
- [ADR-003: Multi-Zone Deployments](adr/ADR-003-multi-zone-deployments.md)

---

## Component Hierarchy

```
OVN-Kubernetes System
│
├── Control Plane (ovnkube-cluster-manager)
│   ├── Default Network Cluster Controller
│   ├── Node Allocation Controller
│   ├── EgressIP Cluster Controller
│   ├── EgressService Controller
│   ├── UDN Controller
│   ├── EndpointSlice Mirror Controller
│   ├── DNS Name Resolver Controller
│   ├── Network Connect Controller
│   ├── Route Advertisements Controller
│   ├── Managed BGP, No-Overlay, Uplink and VTEP Controllers (feature-gated)
│   ├── (shared: Status Manager, Network Manager)
│
├── Zone Controller (ovnkube-controller, per-node)
│   ├── Pod handling (LSP creation, IP allocation)
│   ├── Services Controller (Load Balancing)
│   ├── Network Policy Controller
│   ├── Admin Network Policy Controller
│   ├── Egress Firewall Controller
│   ├── EgressIP Zone Controller
│   ├── EgressService Zone Controller
│   ├── EgressQoS Controller
│   ├── NetworkQoS Controller
│   ├── UDN Layer2 Zone Controller
│   ├── UDN Layer3 Zone Controller
│   ├── UDN Localnet Zone Controller
│   ├── UDN Enabled Services Controller
│   ├── Network Connect Zone Controller
│   ├── APB Route Zone Controller
│   ├── Unidling Controller
│   ├── Multicast support
│   ├── Route Import Controller
│   ├── Zone Interconnect Handler
│   └── Zone Chassis Handler
│
├── Node Controllers (same ovnkube process, per-node)
│   ├── Default Node Network Controller
│   ├── Gateway Controller
│   ├── CNI Server
│   ├── EgressIP Node Controller
│   ├── EgressService Node Controller
│   ├── EVPN Node Controller
│   ├── EVPN Pod Controller
│   ├── APB Route Node Controller
│   └── UserDefinedNode Network Controller
│
├── OVN Infrastructure (per-node, containers of ovnkube-node)
│   ├── nb-ovsdb (local OVN Northbound DB, standalone)
│   ├── sb-ovsdb (local OVN Southbound DB, standalone)
│   ├── ovn-northd (NBDB → SBDB translator)
│   └── ovn-controller (programs OVS from the local SBDB)
│
└── Data Plane (per-node)
    ├── ovs-vswitchd and ovsdb-server (ovs-daemons container of ovs-node)
    ├── OVS kernel datapath
    └── Kernel networking (veth, netns, nftables/iptables, routing)
```

Each controller has its own page under [Controllers](../controllers/index.md).

---

## Defaults worth knowing

Values come from `go-controller/pkg/config/config.go` unless noted.

| Setting | Default | Flag |
|---------|---------|------|
| Encapsulation | Geneve, UDP port 6081 | `--encap-type`, `--encap-port` |
| Pod MTU | 1400 | `--mtu` |
| Join subnet | `100.64.0.0/16`, `fd98::/64` | `--gateway-v4-join-subnet`, `--gateway-v6-join-subnet` |
| Transit switch subnet | `100.88.0.0/16`, `fd97::/64` | `--cluster-manager-v4-transit-subnet`, `--cluster-manager-v6-transit-subnet` |
| Masquerade subnet | `169.254.169.0/29`, `fd69::/125` | `--gateway-v4-masquerade-subnet`, `--gateway-v6-masquerade-subnet` |
| Cluster subnets | none, required | `--cluster-subnets` (`<cidr>/<host-subnet-length>`; IPv4 host length defaults to 24) |
| Gateway mode | none in the binary; `shared` in the Helm chart (`global.gatewayMode`) | `--gateway-mode` |

Metrics endpoints are set by `dist/images/ovnkube.sh`: by default
`ovnkube-cluster-manager` listens on port 9411, the `ovnkube-controller`
container on 9410 (ovnkube metrics) and 9476 (OVN metrics), and
`ovs-metrics-exporter` on 9310. See [Observability](../observability/index.md)
for the metric catalogue.

---

## Running OVN commands

The OVN databases are per node, so run `ovn-nbctl` / `ovn-sbctl` in the
`ovnkube-node` pod of the node you are interested in:

```bash
# NBDB of one node
kubectl -n ovn-kubernetes exec <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl show

# SBDB of the same node
kubectl -n ovn-kubernetes exec <ovnkube-node-pod> -c sb-ovsdb -- ovn-sbctl show

# ovnkube logs (zone controllers, node controllers and CNI server)
kubectl -n ovn-kubernetes logs <ovnkube-node-pod> -c ovnkube-controller

# cluster manager logs
kubectl -n ovn-kubernetes logs deploy/ovnkube-control-plane -c ovnkube-cluster-manager
```

Objects that describe pods (logical switch ports, port group membership) only
exist in the databases of the node that hosts the pod.

<!-- code-validated: d1130b92a 2026-12-02 -->
