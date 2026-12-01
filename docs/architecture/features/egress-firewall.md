# Egress Firewall

## Overview

An `EgressFirewall` (`k8s.ovn.org/v1`) restricts which destinations **outside
the pod network** the pods of a namespace may reach. It is namespaced, there is
at most one per namespace and it must be named `default`. It applies to every
pod of the namespace; there is no pod selector.

This page is an architectural summary. Details live in:

- user documentation: [features/network-security-controls/egress-firewall.md](../../features/network-security-controls/egress-firewall.md)
- controller internals: [EgressFirewall controller](../../controllers/ovn-controller/egressfirewall-controller.md)
- API: [EgressFirewall CRD reference](../../api-reference/crds/egressfirewall.md)
- ACL stages and priorities: [design/acls.md](../../design/acls.md)

---

## Architecture

| Component | Role |
|-----------|------|
| `EFController` (`go-controller/pkg/ovn/controller/egressfirewall`), in every `ovnkube-controller` | Translates the EgressFirewall of each namespace into ACLs in the node's NBDB and writes its per-zone status message |
| Network controller (default or primary UDN) | Owns the namespace port group that the ACLs are attached to and adds pod ports to it |
| DNS name resolver (`go-controller/pkg/ovn/dns_name_resolver`) | Maintains one address set per `dnsName` |
| `ovnkube-cluster-manager` status manager | Aggregates the per-zone messages into `status.status` |

Because every node is its own zone, each node has its own copy of the ACLs,
and the namespace port group on a node only contains the pods of that node.

---

## OVN ACL Implementation

### Enforcement Point

Rules become ACLs on the **namespace port group**, not on the gateway router
and not on a router port. One ACL is created per rule
(`EFController.addEgressFirewallRules()`):

| ACL field | Value |
|-----------|-------|
| `direction` | `to-lport` |
| tier | default tier (`BuildACLWithDefaultTier`) |
| `priority` | `EgressFirewallStartPriority` (10000) minus the rule index |
| `action` | `allow` for `type: Allow`, `drop` for `type: Deny` |
| `match` | `(<destination>) && inport == @<namespace port group>` plus an optional L4 part |
| `external_ids` | `k8s.ovn.org/owner-type=EgressFirewall`, `k8s.ovn.org/name=<namespace>`, `rule-index` |

The source pods are selected by `inport == @<port group>`; the direction is
`to-lport` so that the ACLs are evaluated in the switch egress pipeline, after
load balancing and independently of egress NetworkPolicy ACLs (which are
`from-lport`). The port group name is a hash; look it up by its
`external_ids`.

### Destination match

`generateMatch()` builds the destination part from the rule's `to`:

| `to` | Match |
|------|-------|
| `cidrSelector` | `ip4.dst == <cidr>` / `ip6.dst == <cidr>`. If the CIDR overlaps a cluster subnet of the namespace's network, `&& ip4.dst != <cluster subnet>` is appended, so traffic inside the pod network is never affected. |
| `dnsName` | `ip4.dst == $<address set>` / `ip6.dst == $<address set>` |
| `nodeSelector` | `ip4.dst == <address> \|\| ...` over the host addresses of the selected nodes |

With `ports`, `egressGetL4Match()` appends a protocol/port expression, for
example `&& ((tcp && ( tcp.dst == 443 )))`. A port entry without a port number
matches the whole protocol.

Example matches (`a4743249366342378346` stands for the port group):

```text
(ip4.dst == 192.0.2.0/24) && inport == @a4743249366342378346
(ip4.dst == 0.0.0.0/0 && ip4.dst != 10.244.0.0/16) && inport == @a4743249366342378346
(ip4.dst == $a10481622940199974102) && inport == @a4743249366342378346
```

### Priority Model

- The first rule in `spec.egress` gets priority 10000, the next 9999, and so
  on. The first matching rule decides, whatever its type.
- There is **no implicit rule**. Traffic that matches no rule is allowed. To
  get allow-list behaviour, end the list with a `Deny` to `0.0.0.0/0` (and
  `::/0`).
- Priorities below `MinimumReservedEgressFirewallPriority` (2000) are not
  used, which caps an EgressFirewall at 8000 rules; a longer list is rejected
  with a "too many rules" error in the status.

---

## DNS Name Resolution

Each `dnsName` is backed by an OVN address set that the ACL references. How
the addresses get there depends on the configuration:

- **Default**: `ovnkube-controller` resolves the names itself (`EgressDNS`)
  and re-resolves them based on the record TTL, at the latest after a default
  interval. Wildcard names are rejected ("wildcard dns name is not supported
  as rule destination").
- **`--enable-dns-name-resolver`**: resolution is delegated to CoreDNS through
  `DNSNameResolver` objects, which the cluster manager creates and each
  `ovnkube-controller` watches. Wildcards such as `*.example.com` are
  supported and match one label. See
  [dns-name-resolution.md](../../features/network-security-controls/dns-name-resolution.md).

In both cases the pods may resolve a name to an address that is not (yet) in
the address set; the upstream feature page warns about using DNS names in
`Deny` rules for that reason.

---

## EgressFirewall Example

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: prod
spec:
  egress:
  - type: Allow
    to:
      dnsName: www.openvswitch.org
  - type: Allow
    to:
      cidrSelector: 192.0.2.0/24
    ports:
    - protocol: TCP
      port: 443
  - type: Allow
    to:
      nodeSelector:
        matchLabels:
          node-role.kubernetes.io/control-plane: ""
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0
```

Resulting ACL priorities: 10000, 9999, 9998 and 9997. The last rule's match
excludes the cluster subnet, so pod-to-pod traffic keeps working. DNS queries
to the cluster DNS service are not affected either, because the service
address is load-balanced to a pod address before the ACLs run.

---

## Integration with Other Features

- **NetworkPolicy / AdminNetworkPolicy**: egress policy ACLs and egress
  firewall ACLs are evaluated in different ACL stages, so a connection has to
  be permitted by both. See [design/acls.md](../../design/acls.md).
- **EgressIP, egress gateways, gateway modes**: the ACLs are applied on the
  pod's logical switch port group, before the packet is routed or SNATed, so
  they always match on the original pod traffic and the destination IP.
- **User-defined networks**: for a namespace with a primary UDN the ACLs are
  attached to that network's namespace port group and the cluster-subnet
  exclusion uses that network's subnets.

---

## Status

`status.messages` holds one entry per zone (node), `<node>: EgressFirewall Rules applied`
or an error text; `status.status` is the aggregate written by the cluster
manager.

```bash
kubectl get egressfirewall -n <namespace> default -o yaml
```

## Troubleshooting

Run the OVN commands in the `nb-ovsdb` container of the `ovnkube-node` pod on
the node that hosts the affected pod.

```bash
# ACLs of the namespace's egress firewall, with priorities and matches
ovn-nbctl --columns=priority,action,direction,match find ACL \
  'external_ids:"k8s.ovn.org/owner-type"=EgressFirewall' \
  'external_ids:"k8s.ovn.org/name"=<namespace>'

# namespace port group (name is a hash) and the ACLs attached to it
ovn-nbctl --columns=name,acls,ports find Port_Group \
  'external_ids:"k8s.ovn.org/owner-type"=Namespace' \
  'external_ids:"k8s.ovn.org/name"=<namespace>'

# address set behind a dnsName rule: take the $a... name from the ACL match
ovn-nbctl --columns=addresses find Address_Set name=<a...>

# controller log
kubectl -n ovn-kubernetes logs <ovnkube-node-pod> -c ovnkube-controller | grep -i egressfirewall
```

More scenarios are on the
[controller page](../../controllers/ovn-controller/egressfirewall-controller.md).

## Limitations

- One EgressFirewall per namespace, named `default`; no per-pod rules.
- L3/L4 only; no inspection of application payload.
- Destinations inside the namespace network's cluster subnets cannot be
  matched with `cidrSelector`.
- DNS-based rules depend on the address set being in step with what the pod
  resolved.

<!-- code-validated: d1130b92a 2026-12-02 -->
