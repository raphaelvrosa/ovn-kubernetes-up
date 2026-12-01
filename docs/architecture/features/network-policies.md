# Network Policies

## Overview

Kubernetes `NetworkPolicy` objects are implemented with OVN ACLs, port groups
and address sets. The code is part of every network controller
(`go-controller/pkg/ovn/base_network_controller_policy.go` and
`go-controller/pkg/ovn/gress_policy.go`), so it runs in each node's
`ovnkube-controller` for the default network and for user-defined networks.

This page is an architectural summary. Details live in:

- user documentation: [features/network-security-controls/network-policy.md](../../features/network-security-controls/network-policy.md)
- controller internals, reconciliation and troubleshooting scenarios: [Network Policy controller](../../controllers/ovn-controller/networkpolicy-controller.md)
- all ACL users, stages and priorities: [design/acls.md](../../design/acls.md)
- AdminNetworkPolicy / BaselineAdminNetworkPolicy: [admin-network-policy.md](../../features/network-security-controls/admin-network-policy.md) and the [ANP controller](../../controllers/ovn-controller/adminnetworkpolicy-controller.md)

---

## Architecture

Each node is its own zone with its own NBDB. Every `ovnkube-controller`
processes every NetworkPolicy, but:

- port groups only contain the logical switch ports of pods **on that node**
  (`addLocalPodsToNetworkPolicy()`);
- peer address sets contain the IPs of matching pods **cluster-wide**, because
  a local pod may be allowed to talk to a pod on another node.

Enforcement therefore always happens on the node that hosts the selected pod.

---

## OVN ACL Implementation

### Objects per policy

| Object | Created for | Notes |
|--------|-------------|-------|
| Port group (policy) | each NetworkPolicy | Members: local pods matched by `spec.podSelector`. The name is a hash of the object IDs; find it through `external_ids` (`getNetworkPolicyPortGroupDbIDs()`). |
| ACLs (allow) | each ingress/egress rule, per L4 protocol, plus one for combined `ipBlock`s | Attached to the policy port group (`gressPolicy.buildLocalPodACLs()`). |
| Address sets | peer selectors | Managed by the shared address set manager and keyed by selector, so policies with the same peer selector share them. A peer that is only a `namespaceSelector` uses the namespaces' address sets. |
| Port groups (default deny) | each namespace that has at least one policy: one for ingress, one for egress | Shared by all policies of the namespace (`createDefaultDenyPGAndACLs()`). |

### Allow ACLs

| | Ingress rule | Egress rule |
|---|---|---|
| `direction` | `to-lport` | `from-lport` with `options:apply-after-lb=true` |
| Port match | `outport == @<policy port group>` | `inport == @<policy port group>` |
| Peer match | `ip4.src == {$<address set>, ...}` | `ip4.dst == {$<address set>, ...}` |
| `action` | `allow-related` (or `allow-stateless`, see below) | same |
| `priority` | 1001 (`DefaultAllowPriority`) | 1001 |

The full match is `<peer match> && <L4 match> && <port match>`; an `ipBlock`
peer is matched by CIDR with its `except` entries excluded. If a rule's peer
selectors currently match nothing, the ACL is not created.

### Default deny

A pod becomes isolated for a direction as soon as one policy with that
`policyType` selects it: its port is added to the namespace's default deny
port group for that direction, and removed when the last such policy stops
selecting it. `buildDenyACLs()` attaches to each default deny port group:

| ACL | Match | Action | Priority |
|-----|-------|--------|----------|
| Deny | `outport == @<ingress pg>` / `inport == @<egress pg>` | `drop` | 1000 (`DefaultDenyPriority`) |
| ARP/ND allow | same port match `&& (arp \|\| nd)` | `allow` | 1001 |
| ICMP allow (only with `--allow-icmp-network-policy`) | same port match with ICMP/ICMPv6 | `allow` | 1001 |

Pods not selected by any policy are in no default deny port group and are not
filtered. Multiple policies selecting a pod are additive: traffic is allowed
if any allow ACL matches.

### Always-allowed traffic

- **From the node**: an `allow-related` ACL on each node switch matches
  `ip4.src==<management port IP>` at priority 1001, so the host (kubelet
  probes) can always reach local pods (`addAllowACLFromNode()`).
- **Service hairpin**: two `allow-related` ACLs on the cluster port group
  match the OVN service hairpin masquerade IP as source, so a pod reaching
  itself through a service is not dropped (`addHairpinAllowACL()`).

### Relation to other policy types

All NetworkPolicy ACLs are in the default ACL tier (tier 2).
AdminNetworkPolicy ACLs are in tier 1 and are evaluated first;
BaselineAdminNetworkPolicy ACLs are in tier 3 and apply only if no
NetworkPolicy ACL matched. Other features share the ACL stages with
different priorities (multicast 1011–1013, egress firewall 2000–10000 in the
`to-lport` stage); see [design/acls.md](../../design/acls.md).

---

## Stateful Connection Tracking

Allow ACLs use `allow-related`, so reply packets of an allowed connection are
accepted without a matching rule in the other direction.

A policy annotated with `k8s.ovn.org/acl-stateless: "true"` gets
`allow-stateless` ACLs instead, provided `--enable-stateless-netpol` is set;
otherwise the annotation is ignored. Stateless policies need explicit rules
for both directions.

---

## Logging and Auditing

ACL logging is configured per namespace with the annotation
`k8s.ovn.org/acl-logging`, for example
`{"deny": "alert", "allow": "notice"}`. The deny level applies to the
namespace's default deny ACLs and the allow level to the policies' allow
ACLs. Log rate is limited by the `acl-logging` meter
(`--acl-logging-rate-limit`). See
[observability](../../observability/index.md) and the controller page for the
log format.

---

## Troubleshooting

Run the commands in the `nb-ovsdb` container of the `ovnkube-node` pod on the
node that hosts the **selected** pod.

```bash
# port groups: policy port groups and default deny port groups of a namespace
ovn-nbctl --columns=name,external_ids,ports,acls find Port_Group \
  'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy'
ovn-nbctl --columns=name,external_ids,ports find Port_Group \
  'external_ids:"k8s.ovn.org/owner-type"=NetpolNamespace' 'external_ids:"k8s.ovn.org/name"=<namespace>'

# allow ACLs of one policy
ovn-nbctl --columns=priority,direction,action,match find ACL \
  'external_ids:"k8s.ovn.org/owner-type"=NetworkPolicy' 'external_ids:"k8s.ovn.org/name"="<namespace>:<policy>"'

# is the pod's port in the port group?
ovn-nbctl --columns=_uuid find Logical_Switch_Port name=<namespace>_<pod>

# addresses behind a $a... address set referenced in a match
ovn-nbctl --columns=addresses find Address_Set name=<a...>

# simulate a packet (sb-ovsdb container)
ovn-trace <node> 'inport == "<namespace>_<src pod>" && eth.src == <mac> && ip4.src == <ip> && ip4.dst == <ip> && tcp.dst == <port> && ip.ttl == 64'
```

Things to keep in mind:

- The source pod's node is where **egress** rules are enforced; the
  destination pod's node is where **ingress** rules are enforced. Check each
  in its own NBDB.
- Egress ACLs run after load balancing, so they see the backend pod IP, not
  the service IP.
- Named ports and further scenarios are covered on the
  [controller page](../../controllers/ovn-controller/networkpolicy-controller.md#troubleshooting).

<!-- code-validated: d1130b92a 2026-12-02 -->
