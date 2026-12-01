# EgressQoS Controller

> **Last Updated**: 2026-12-01
> **Controller Type**: Zone-Level (ovnkube-controller), part of the default network controller
> **Architecture Mode**: Interconnect
> **Feature Flag**: `--enable-egress-qos`

---

## Overview

The EgressQoS controller turns namespaced `EgressQoS` objects into OVN `QoS`
rows that set a DSCP value on traffic leaving pods of the cluster default
network. It is not a separate type: it is a set of methods, queues and listers
on `DefaultNetworkController`, initialised by `initEgressQoSController` and
started by `runEgressQoSController`.

For what the feature does and how to use it see
[EgressQoS feature documentation](../../features/cluster-egress-controls/egress-qos.md)
and the [EgressQoS API reference](../../api-reference/crds/egressqos.md).

### Key Characteristics

| Property | Value |
|----------|-------|
| **Owner** | `DefaultNetworkController` (`go-controller/pkg/ovn`) |
| **Pod / Container** | `ovnkube-node` / `ovnkube-controller` |
| **Scope** | One instance per zone; handles only pods scheduled on its own node |
| **Work queues** | `egressqos`, `egressqospods`, `egressqosnodes` |
| **Workers** | 1 per queue |
| **Retries** | 10 rate-limited requeues per key (`maxEgressQoSRetries`), then the key is dropped |
| **Database** | NBDB: `QoS`, `Address_Set`, `Logical_Switch.qos_rules` |
| **Networks** | Cluster default network only |
| **Metrics** | No dedicated metrics |

---

## Deployment

The controller is started from `DefaultNetworkController.run` when
`config.OVNKubernetesFeature.EnableEgressQoS` is set. The same flag gates the
EgressQoS informer in the watch factory (`go-controller/pkg/factory/factory.go`).

| Mechanism | Setting |
|-----------|---------|
| CLI flag | `--enable-egress-qos` |
| Config file | `enable-egress-qos` in the `[ovnkubernetesfeature]` section |
| Image entrypoint (`dist/images/ovnkube.sh`) | `OVN_EGRESSQOS_ENABLE=true` |
| Helm | `global.enableEgressQos` |

---

## Source Code

- Implementation: [`go-controller/pkg/ovn/egressqos.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/egressqos.go)
- Unit tests: [`go-controller/pkg/ovn/egressqos_test.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/egressqos_test.go)
- Start-up call site: [`go-controller/pkg/ovn/default_network_controller.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/go-controller/pkg/ovn/default_network_controller.go)
- API types: `go-controller/pkg/crd/egressqos/v1`
- E2E tests: [`test/e2e/egressqos.go`](https://github.com/ovn-kubernetes/ovn-kubernetes/blob/master/test/e2e/egressqos.go)

```go
func (oc *DefaultNetworkController) initEgressQoSController(
	eqInformer egressqosinformer.EgressQoSInformer,
	podInformer v1coreinformers.PodInformer,
	nodeInformer v1coreinformers.NodeInformer) error

func (oc *DefaultNetworkController) runEgressQoSController(wg *sync.WaitGroup, threadiness int, stopCh <-chan struct{}) error
```

In-memory state is kept in `oc.egressQoSCache`, a `sync.Map` keyed by
namespace:

```go
type egressQoS struct {
	sync.RWMutex
	name      string
	namespace string
	rules     []*egressQoSRule
	stale     bool
}

type egressQoSRule struct {
	priority    int
	dscp        int
	destination string
	addrSet     addressset.AddressSet
	pods        *sync.Map // pods name -> ips in the addrSet
	podSelector metav1.LabelSelector
}
```

---

## Watches

| Resource | Handlers | Filtering |
|----------|----------|-----------|
| `EgressQoS` (`k8s.ovn.org/v1`) | add, update, delete | Updates with an unchanged resource version or a deletion timestamp are ignored |
| `Pod` | add, update, delete | Add and delete are ignored unless the pod is scheduled on this controller's node. Updates are queued only when labels, the number of pod IPs, local/remote placement or completion state changed |
| `Node` | add only | Only nodes local to the zone (`isLocalNode`); deletions are a no-op because the node's logical switch goes away with it |

---

## Reconciliation Logic

### Start-up

`runEgressQoSController` waits for the three informer caches, runs
`repairEgressQoSes` once, then starts the workers.

`repairEgressQoSes` lists the existing `EgressQoS` objects and, for every
namespace that no longer has one:

- removes the namespace's `QoS` rows from the `qos_rules` of every switch
  returned by `egressQoSSwitches`;
- deletes the namespace's EgressQoS address sets.

### EgressQoS sync

`syncEgressQoS` handles a `namespace/name` key:

1. If the name is not `default`, an error is logged and the key is dropped
   without a requeue. (The CRD schema also restricts `metadata.name` to
   `default`.)
2. `cleanEgressQoSNS` removes everything cached for the namespace: the `QoS`
   rows are deleted and removed from the switches in one transaction, the
   address sets are deleted, the cache entry is removed and marked `stale`.
3. If the object no longer exists, the sync ends here.
4. `addEgressQoS` rebuilds the namespace from the current spec.

The object is always deleted and recreated; there is no in-place diff. A
`TODO` in the code notes that this leaves a window in which packets are not
marked.

`addEgressQoS`:

1. `cloneEgressQoS` copies the spec into an `egressQoS`. It rejects objects
   with more than 1000 rules (`EgressQoSFlowStartPriority`) and, through
   `cloneEgressQoSRule`, rules whose `dstCIDR` does not parse or whose
   `podSelector` is not a valid label selector. Any rejected rule fails the
   whole object.
2. The entry is stored in the cache with `stale = true`.
3. `createASForEgressQoSRule` creates one address set per rule and fills it
   with the IPs of the matching pods (see below).
4. One `QoS` row is built per rule and added to every switch returned by
   `egressQoSSwitches`, in a single transaction.
5. `stale` is cleared.

Rule `i` (zero based) of `spec.egress` gets priority `1000 - i`, so earlier
rules win.

### Which switches

`egressQoSSwitches` returns every logical switch in the zone's NBDB except
those whose name starts with `join_` or `ext_`, the `join` switch and
`transit_switch`. It does not filter by network.

### Pod sync

`syncEgressQoSPod` handles a `namespace/name` pod key. It returns immediately
when the namespace has no cached `egressQoS` or the entry is `stale`.

- Pod deleted or completed: its cached IPs are removed from every rule's
  address set.
- Host-network pods and pods not scheduled on this node are ignored.
- A pod without IPs on the default network yet is skipped; the IP update
  triggers another sync.
- Otherwise each rule's selector is evaluated against the pod labels (an
  empty selector matches every pod in the namespace). IPs are added to or
  removed from the rule's address set so that it matches, in one transaction
  for all rules, and the per-rule `pods` map is updated afterwards.

Pod syncs take the read lock of the namespace entry, so several pods can be
processed while no EgressQoS sync holds the write lock.

### Node sync

`syncEgressQoSNode` runs when a local node is added. It looks up the node's
logical switch (`GetNetworkScopedSwitchName`) and adds every existing
EgressQoS `QoS` row to it. A missing switch is an error and is retried.

---

## What it creates in NBDB

### QoS

One row per rule:

| Column | Value |
|--------|-------|
| `direction` | `to-lport` |
| `priority` | `1000 - <rule index>` |
| `action` | `dscp=<rule dscp>` |
| `match` | `(<destination>) && <source>` from `generateEgressQoSMatch` |
| `external_ids` | IDs of type `QoSEgressQoS`: owner type `EgressQoS`, owner controller `default-network-controller`, `k8s.ovn.org/name=<namespace>`, `priority=<priority>` |

```go
func generateEgressQoSMatch(eq *egressQoSRule, hashedAddressSetNameIPv4, hashedAddressSetNameIPv6 string) string
```

- Source: `ip4.src == $<v4 set>`, `ip6.src == $<v6 set>`, or both joined with
  `||` on dual-stack clusters.
- Destination: `ip4.dst == <dstCIDR>` or `ip6.dst == <dstCIDR>`; when
  `dstCIDR` is not set, `ip4.dst == 0.0.0.0/0 || ip6.dst == ::/0`.

Pods are matched only by source address set. No port groups are created.

### Address_Set

`createASForEgressQoSRule` creates one address set per rule, including rules
without a `podSelector`. Its IDs are of type `AddressSetEgressQoS`: owner type
`EgressQoS`, `k8s.ovn.org/name=<namespace>`, `priority=<rule priority>`, plus
the IP family. The initial content is the IPs of pods selected by the rule
that are scheduled on this node, are not host-networked and have not
completed.

### Logical_Switch

The `QoS` rows are referenced from `qos_rules` of every switch returned by
`egressQoSSwitches`.

---

## Status and conditions

After each EgressQoS sync the controller writes one condition to
`status.conditions` with server-side apply, using its node name as field
manager, so every zone owns its own entry.

| Field | Success | Failure |
|-------|---------|---------|
| `type` | `Ready-In-Zone-<node name>` | `Ready-In-Zone-<node name>` |
| `status` | `True` | `False` |
| `reason` | `SetupSucceeded` | `SetupFailed` |
| `message` | `EgressQoS Rules applied` | `EgressQoS Rules not correctly applied: <error>` |

The failure condition is written only after the key has exhausted its
retries. `lastTransitionTime` is set only when the condition is new or its
status changed.

---

## Example

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressQoS
metadata:
  name: default
  namespace: default
spec:
  egress:
  - dscp: 48
    dstCIDR: 1.2.3.0/24
    podSelector:
      matchLabels:
        app: voice
  - dscp: 20
```

On a single-stack IPv4 cluster this produces two `QoS` rows with priorities
1000 and 999 and two address sets.

---

## Testing

Unit tests are Ginkgo specs under `OVN EgressQoS Operations` in
`go-controller/pkg/ovn/egressqos_test.go`. They cover reconciliation with and
without pod selectors for IPv4, IPv6 and dual-stack, the failure condition for
an invalid selector, node and pod events, and local versus remote zone pods.

```bash
cd go-controller
go test ./pkg/ovn/ -ginkgo.focus "OVN EgressQoS Operations"
```

E2E specs are in `test/e2e/egressqos.go` (`e2e EgressQoS validation`, label
`feature.EgressQos`).

---

## Troubleshooting

Check the per-zone conditions first:

```bash
kubectl get egressqos default -n <namespace> -o jsonpath='{.status.conditions}'
```

A node that has no `Ready-In-Zone-<node name>` entry has not processed the
object, for example because the feature flag is off on that node.

Controller logs (messages come from `syncEgressQoS`, `syncEgressQoSPod` and
`syncEgressQoSNode`):

```bash
kubectl logs -n ovn-kubernetes <ovnkube-node-pod> -c ovnkube-controller | grep -i egressqos
```

Inspect the rows in the node's NBDB:

```bash
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find QoS external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS
kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb -- \
  ovn-nbctl find Address_Set external_ids:\"k8s.ovn.org/owner-type\"=EgressQoS
```

Things to keep in mind:

- Address sets only contain pods of the local node. A pod's IPs are found in
  the NBDB of the node the pod runs on.
- Any change to the object deletes and recreates all of the namespace's rows.
- A spec that fails validation in `cloneEgressQoS` leaves the namespace with
  no rows, because the previous ones were removed before the new spec was
  parsed.

---

## References

- [EgressQoS feature documentation](../../features/cluster-egress-controls/egress-qos.md)
- [EgressQoS API reference](../../api-reference/crds/egressqos.md)
- [Default Network Controller](default-network-controller.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
