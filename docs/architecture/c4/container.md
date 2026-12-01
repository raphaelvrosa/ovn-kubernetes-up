# C2: Container Diagram

> **Level**: Container (C2) - the pods and containers that make up OVN-Kubernetes

This page lists the workloads OVN-Kubernetes deploys and how they talk to each other. Names
are taken from the Helm chart in `helm/ovn-kubernetes` for the default deployment, where every
node is its own zone (`values-single-node-zone.yaml`). The authoritative component description
is [OVN-Kubernetes Architecture](../../design/architecture.md).

---

## Container Diagram

```mermaid
graph TB
    K8sAPI[Kubernetes API server]

    subgraph "Control plane nodes"
        subgraph "ovnkube-control-plane (Deployment)"
            ClusterMgr[ovnkube-cluster-manager]
        end
        subgraph "ovnkube-identity (DaemonSet)"
            Identity[ovnkube-identity]
        end
    end

    subgraph "Every node"
        Runtime[Container runtime]
        CNI[ovn-k8s-cni-overlay<br/>CNI plugin binary]

        subgraph "ovnkube-node (DaemonSet)"
            Ctrl[ovnkube-controller<br/>zone controllers, node controllers,<br/>CNI server]
            NBDB[(nb-ovsdb)]
            Northd[ovn-northd]
            SBDB[(sb-ovsdb)]
            OVNCtrl[ovn-controller]
            Exporter[ovs-metrics-exporter]
        end

        subgraph "ovs-node (DaemonSet)"
            OVS[ovs-daemons<br/>ovsdb-server, ovs-vswitchd]
        end
    end

    OtherNodes[Other nodes]
    ExtNet[External networks]

    K8sAPI -.->|Watch| ClusterMgr
    ClusterMgr -->|Node annotations,<br/>CRD status, generated objects| K8sAPI
    K8sAPI -.->|Admission review| Identity
    K8sAPI -.->|Watch| Ctrl
    Ctrl -->|Pod and Node annotations,<br/>CRD status| K8sAPI

    Runtime -->|exec| CNI
    CNI -->|HTTP over Unix socket| Ctrl

    Ctrl -->|OVSDB, Unix socket| NBDB
    Ctrl -->|OVSDB, Unix socket| SBDB
    NBDB --> Northd
    Northd --> SBDB
    SBDB --> OVNCtrl
    OVNCtrl -->|OpenFlow on br-int| OVS
    Ctrl -->|OVSDB and OpenFlow<br/>on the external bridge| OVS

    OVS <-.->|GENEVE| OtherNodes
    OVS <-->|Uplink| ExtNet
```

---

## Workloads

All workloads use host networking.

| Workload | Kind | Runs on | Containers |
|----------|------|---------|------------|
| `ovnkube-control-plane` | Deployment | Control plane nodes (node affinity on `node-role.kubernetes.io/control-plane`); `replicas` defaults to 1 | `ovnkube-cluster-manager` |
| `ovnkube-identity` | DaemonSet | Control plane nodes | `ovnkube-identity` |
| `ovnkube-node` | DaemonSet | Every Linux node | `nb-ovsdb`, `sb-ovsdb`, `ovn-northd`, `ovnkube-controller`, `ovn-controller`, `ovs-metrics-exporter` |
| `ovs-node` | DaemonSet | Every Linux node that is not a DPU host | `ovs-daemons` |

The chart also contains `ovn-ipsec` (optional IPsec for tunnel traffic) and DPU variants
(`ovnkube-single-node-zone-dpu`, `ovnkube-node-dpu-host`); see
[DPU support](../../features/hardware-offload/dpu-support.md).

To run a command in one of these containers:

```bash
kubectl -n ovn-kubernetes exec <ovnkube-node-pod> -c nb-ovsdb -- ovn-nbctl show
kubectl -n ovn-kubernetes exec <ovnkube-node-pod> -c ovnkube-controller -- ovs-vsctl show
```

### ovnkube-cluster-manager

Go, `ovnkube --init-cluster-manager`. One replica is active at a time; the others wait on a
Kubernetes Lease. It only talks to the Kubernetes API: it never connects to an OVN database or
to OVS. What it allocates and which controllers it runs are in
[C3: Cluster Manager](components/cluster-manager.md).

### ovnkube-identity

Go. Serves the validating admission webhooks `ovn-kubernetes-admission-webhook-node`,
`ovn-kubernetes-admission-webhook-pod` and `ovn-kubernetes-admission-webhook-uplinkstate`,
which limit each `ovnkube-node` identity to the objects of its own node. See
[Node Identity](../../features/infrastructure-security-controls/node-identity.md).

### ovnkube-controller

Go, `ovnkube --init-ovnkube-controller <node> --init-node <node>`. The two flags start two
sets of controllers in the same process:

- **Zone controllers** translate Kubernetes objects into rows of the local Northbound
  database (logical switches and routers, ports, load balancers, ACLs, NAT, policies) and
  allocate pod IPs from the node's subnet. See [C3: OVN Controller](components/ovn-controller.md).
- **Node controllers** configure the host: the CNI server, the management port, the external
  bridge and its OpenFlow flows, host routes and nftables rules. See [C3: Node](components/node.md).

Being the same process is what lets the CNI server answer as soon as the zone controller has
written the pod's logical port. Other deployments can run the two halves as separate
processes; the code paths are the same.

### nb-ovsdb and sb-ovsdb

Standalone OVSDB servers for the OVN Northbound and Southbound databases of this zone. In
this deployment they listen on Unix sockets only (`ovnkube.sh local-nb-ovsdb` and
`local-sb-ovsdb`), so nothing outside the node connects to them.
There is no RAFT cluster and no replication between nodes.

`ovnkube-controller` writes the Northbound database. It also writes a few Southbound tables
directly, most notably `Chassis` rows for nodes in other zones.

### ovn-northd

Native OVN. Translates the Northbound logical topology into `Logical_Flow`, `Port_Binding` and
related rows in the Southbound database of the same zone.

### ovn-controller

Native OVN. Connects to the local Southbound database over a Unix socket, claims the port
bindings for the interfaces it finds on `br-int`, and programs `br-int` with OpenFlow. It also
creates the tunnel ports towards the other chassis it sees in the Southbound database.

### ovs-metrics-exporter

Exports Open vSwitch metrics. See [OVS metrics](../../observability/metrics/ovs.md).

### ovs-daemons

Native Open vSwitch: `ovsdb-server` for the local OVS configuration database and
`ovs-vswitchd` for forwarding. It is a separate DaemonSet from `ovnkube-node`.

### ovn-k8s-cni-overlay

Not a container. It is the CNI plugin binary that the `ovnkube-controller` container copies
to the host's CNI binary directory at startup; the CNI configuration file is written once the
node is ready. The container runtime executes it for every pod
sandbox; it forwards the request to the CNI server at
`/var/run/ovn-kubernetes/cni/ovn-cni-server.sock` and returns the result.

---

## Communication Paths

| From | To | Channel | What |
|------|----|---------|------|
| `ovnkube-cluster-manager` | Kubernetes API | HTTPS | Watches; node annotations; CRD status; generated objects such as NetworkAttachmentDefinition and FRRConfiguration |
| `ovnkube-controller` | Kubernetes API | HTTPS | Watches; pod and node annotations; per-zone CRD status |
| CNI plugin | `ovnkube-controller` | HTTP over a Unix socket | CNI ADD, DEL, CHECK |
| `ovnkube-controller` | `nb-ovsdb`, `sb-ovsdb` | OVSDB over Unix sockets | Logical topology; remote chassis |
| `ovn-northd` | `nb-ovsdb`, `sb-ovsdb` | OVSDB over Unix sockets | Logical flows |
| `ovn-controller` | `sb-ovsdb` | OVSDB over a Unix socket | Logical flows and port bindings |
| `ovn-controller` | `ovs-daemons` | OVSDB and OpenFlow over Unix sockets | `br-int` flows and tunnel ports |
| `ovnkube-controller` | `ovs-daemons` | OVSDB and OpenFlow over Unix sockets | Pod and management ports; external bridge flows |
| Node | Node | GENEVE (UDP 6081 by default) | Pod traffic between zones |

There is no direct control connection between zones. A zone learns about the others from Node
objects: the cluster manager writes each node's subnets, node ID and transit switch address
as annotations, and every zone controller builds its view of the remote nodes from them.

The sequence for a pod is in [C1](context.md#pod-creation) and, in full, in
[Pod Creation Workflow](../../design/pod-creation-workflow.md). For Services see
[C4: Service Load Balancing](code/service-load-balancing.md).

---

## Metrics Endpoints

Default ports set by `dist/images/ovnkube.sh` for this deployment:

| Port | Served by | Content |
|------|-----------|---------|
| 9411 | `ovnkube-cluster-manager` | Cluster manager metrics |
| 9410 | `ovnkube-controller` | Zone controller and node metrics |
| 9476 | `ovnkube-controller` | OVN metrics (`ovn-northd`, `ovn-controller`, databases) |
| 9310 | `ovs-metrics-exporter` | Open vSwitch metrics |

Metric names are documented under [Observability](../../observability/metrics/ovnkube-node.md).

---

## High Availability

- **ovnkube-cluster-manager** uses client-go leader election on the Lease
  `ovn-kubernetes-master`. Lease duration, renew deadline and retry period come from the
  `cluster-manager-ha-election-*` options (defaults 137, 107 and 26 seconds). While no
  instance holds the lease, cluster-wide allocation stops, but zones keep working with what
  is already allocated.
- **Everything in `ovnkube-node` and `ovs-node`** is one instance per node with no peer to
  fail over to. A failure affects that node only; on startup `ovnkube-controller` reconciles
  the local databases against the Kubernetes API.

---

## References

- **Previous level**: [C1: System Context](context.md)
- **Next level**: [C3: Cluster Manager](components/cluster-manager.md),
  [C3: OVN Controller](components/ovn-controller.md), [C3: Node](components/node.md)
- [OVN-Kubernetes Architecture](../../design/architecture.md) (authoritative)
- [Launching OVN-Kubernetes with Helm](../../installation/launching-ovn-kubernetes-with-helm.md)
- [Controllers](../../controllers/index.md) - one page per controller

<!-- code-validated: d1130b92a 2026-12-02 -->
