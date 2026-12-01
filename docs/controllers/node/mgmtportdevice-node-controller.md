# Management Port Device Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Node-Level (ovnkube-node), DPU mode, one instance per primary user-defined network
> **Architecture Mode**: Interconnect
> **Enabled By**: `--ovnkube-node-mode=dpu` together with network segmentation

---

## Overview

On a DPU, the management port of a primary user-defined network is a VF
representor. Which representor to use is derived from the device the host
reserved for that network and published in the node annotation
`k8s.ovn.org/node-mgmt-port`. The host can move the network to another device
while the port is already plumbed. This controller watches the node object
and, when the device published for its network changes, asks the management
port to re-plumb itself so the DPU follows the host.

It is a small trigger: all plumbing lives in the owner,
`UDNManagementPortController`.

### Key Characteristics

| Property | Value |
|----------|-------|
| **Type** | `mgmtportdevice.Controller` |
| **Package** | `go-controller/pkg/node/controllers/mgmtportdevice` |
| **Owner** | `managementport.UDNManagementPortController` (`go-controller/pkg/node/managementport/port_udn_linux.go`) |
| **Controller name** | `<network>-mgmt-port-device-controller` |
| **Workers** | 1 |
| **Retries** | Unlimited (`controller.InfiniteAttempts`) |
| **Writes** | Nothing directly; calls `ManagementPort.Reconcile` |
| **Metrics** | No dedicated metrics |

---

## Deployment

`NewUDNManagementPortController` creates the controller only in the
`types.NodeModeDPU` branch. In `full` and `dpu-host` modes the device is
resolved locally and `deviceController` stays nil; `Start` and `Stop` are
written to be safe on a nil receiver for that reason.

The default network's management port does not use this controller.

Lifecycle, driven by the UDN gateway (`go-controller/pkg/node/gateway_udn.go`):

| Owner call | Effect on this controller |
|------------|---------------------------|
| `UDNManagementPortController.Create` | Plumbs the ports, then `Start` |
| `UDNManagementPortController.Stop` | `Stop`; ports stay plumbed (process shutdown) |
| `UDNManagementPortController.Delete` | `Stop`, then the ports are removed |

Starting after the ports exist means the first event reconciles against
plumbed state. Stopping before teardown drains any in-flight reconcile so it
cannot re-plumb a port that is being deleted.

---

## Source Code

- [`go-controller/pkg/node/controllers/mgmtportdevice/mgmtportdevice.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/mgmtportdevice/mgmtportdevice.go)
- [`go-controller/pkg/node/controllers/mgmtportdevice/mgmtportdevice_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/controllers/mgmtportdevice/mgmtportdevice_test.go)
- [`go-controller/pkg/node/managementport/port_udn_linux.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/node/managementport/port_udn_linux.go) - owner and `Reconcile` implementation

```go
// ManagementPort is a management port that has to be re-plumbed when the
// device published for it changes.
type ManagementPort interface {
	Reconcile() error
}

func NewController(nodeName, network string, nodeInformer coreinformers.NodeInformer, mgmtPort ManagementPort) *Controller

func (c *Controller) Start() error
func (c *Controller) Stop()
```

---

## Watches

A single `Node` informer, filtered by `needsUpdate`:

```go
func (c *Controller) needsUpdate(oldNode, newNode *corev1.Node) bool
```

- Only the node named `nodeName` is considered.
- The initial add is always reconciled, because the device may have moved
  before the controller started.
- On update, the raw `k8s.ovn.org/node-mgmt-port` annotation must differ, and
  after parsing with `util.ParseNodeManagementPortAnnotation` the entry for
  this controller's network must differ. The annotation carries every
  network, so allocations for other networks do not wake this one.
- A parse failure yields a nil map, which reads as "nothing published".

The annotation is a JSON map from network name to device details:

```go
type NetworkDeviceDetails struct {
	DeviceId string `json:"DeviceId"`
	PfId     int    `json:"PfId"`
	FuncId   int    `json:"FuncId"`
}

type NetworkDeviceDetailsMap map[string]*NetworkDeviceDetails
```

---

## Reconciliation Logic

The controller's `reconcile` ignores the key and calls `mgmtPort.Reconcile()`.
The work is in the owner:

```go
func (c *UDNManagementPortController) Reconcile() error
```

1. Returns immediately if the network has no representor port.
2. Reads the node from the lister and parses the management port annotation.
3. If nothing is published for the network, returns without changes. Tearing
   down here would disrupt a working port; a deleted network is handled by
   `Delete`.
4. Resolves the representor with
   `util.GetDPUOps().GetPortRepresentor(PfId, FuncId)`.
5. If it differs from the one in use, deletes the old representor port and
   records the new one before plumbing it.
6. Calls `create()` on the (possibly new) representor port. Plumbing is
   idempotent, so an unchanged device is simply re-asserted and a previously
   failed attempt is completed.

Errors are returned to the work queue and retried without limit.

---

## Testing

`TestNeedsUpdate` in `mgmtportdevice_test.go` is a table test for the event
filter. The re-plumb path is exercised through the owner's tests in
`go-controller/pkg/node/managementport`.

```bash
cd go-controller
go test ./pkg/node/controllers/mgmtportdevice/...
```

---

## Troubleshooting

Check what the host published for the network:

```bash
kubectl get node <node> \
  -o jsonpath='{.metadata.annotations.k8s\.ovn\.org/node-mgmt-port}'
```

On the DPU side, look for the re-plumb message logged by the owner
(`Management port representor for network ... changed from ... to ...,
re-plumbing`) or for `failed to get management port representor` errors:

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-dpu-pod> -c ovnkube-controller | grep -i "management port representor"
```

If the annotation has no entry for the network in `dpu` or `dpu-host` mode,
`NewUDNManagementPortController` fails with `management port resource not
allocated for network <name>`.

---

## References

- [DPU Node Controller](dpu-node-controller.md) - node modes
- [User Defined Node Network Controller](userdefinednode-network-controller.md)
- [DPU support](../../features/hardware-offload/dpu-support.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
