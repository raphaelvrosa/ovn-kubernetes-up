# AdminNetworkPolicy Traffic Flow

This page shows how `AdminNetworkPolicy` (ANP) and
`BaselineAdminNetworkPolicy` (BANP) objects become OVN ACLs and where those
ACLs sit in the path of a packet. User-facing behaviour and more examples are
in the [AdminNetworkPolicy feature documentation](../../features/network-security-controls/admin-network-policy.md);
the reconcile loop is described in the
[AdminNetworkPolicy controller](../../controllers/ovn-controller/adminnetworkpolicy-controller.md)
page.

The feature is enabled with `enable-admin-network-policy`. The API is
`policy.networking.k8s.io/v1alpha1`; both kinds are cluster-scoped, and the
only BANP allowed is the one named `default` (CEL rule on the CRD).

## Evaluation order

OVN evaluates ACLs tier by tier, and by priority inside a tier. OVN-Kubernetes
places the three kinds of policy in three tiers
(`go-controller/pkg/types/const.go`):

| Tier | Constant | Contents |
|------|----------|----------|
| 1 | `DefaultANPACLTier` | ANP rules |
| 2 | `DefaultACLTier` | NetworkPolicy (and other default-tier ACLs) |
| 3 | `DefaultBANPACLTier` | BANP rules |

```
Tier 1  ANP rules, highest OVN priority first
          Allow -> accepted, later tiers are not consulted
          Deny  -> dropped
          Pass  -> rest of tier 1 skipped, continue with tier 2
          no rule matched -> continue with tier 2
Tier 2  NetworkPolicy
          a verdict here is final; otherwise continue with tier 3
Tier 3  BANP rules (Allow or Deny only)
          no rule matched -> allowed (OVN default when no ACL matches)
```

A pod that is isolated by a NetworkPolicy gets that policy's default-deny in
tier 2, so the BANP is only reached for traffic that no NetworkPolicy has an
opinion about.

## From API objects to OVN objects

Each `ovnkube-controller` programs the policies in the NBDB of its own zone.
For every ANP (and for the BANP) `ensureAdminNetworkPolicy` /
`ensureBaselineAdminNetworkPolicy` build:

| OVN object | How many | Contents |
|------------|----------|----------|
| `Port_Group` | One per policy | The logical switch ports of the subject pods **scheduled on this node**. Host-network and completed pods are skipped (`convertANPSubjectToLSPs`) |
| `Address_Set` | One per rule and IP family | The IPs of the rule's peers, from all nodes: pod IPs of selected pods (host-network pods excluded), and for egress rules also node addresses (`nodes` peer) and CIDRs (`networks` peer) (`expandRulePeers`) |
| `ACL` | One per rule, or one per protocol when the rule has ports; named ports add one more per protocol | Attached to the policy's port group |

A new policy's address sets, ACLs and port group are created in a single
transaction (`createNewANP`).

Names are hashes of the object's IDs, so objects are looked up by
`external_ids`:

| Key | Value |
|-----|-------|
| `k8s.ovn.org/owner-type` | `AdminNetworkPolicy` or `BaselineAdminNetworkPolicy` |
| `k8s.ovn.org/owner-controller` | `default-network-controller` |
| `k8s.ovn.org/name` | Policy name |
| `direction` | `Ingress` or `Egress` (ACLs and address sets) |
| `gress-index` | Index of the rule in `spec.ingress` / `spec.egress` (ACLs and address sets) |
| `port-policy-protocol` | Protocol of the ACL (ACLs only) |
| `ip-family` | Address sets only |

Subjects and peers are resolved with the pods' IPs and logical switch ports on
the cluster default network.

### Priorities

Constants from `go-controller/pkg/ovn/controller/admin_network_policy/types.go`:

| Constant | Value |
|----------|-------|
| `ANPFlowStartPriority` | 30000 |
| `ANPMaxRulesPerObject` | 100 |
| `BANPFlowPriority` | 1750 |

- ANP: `base = 30000 - spec.priority * 100`. The rule at index `i` gets
  `base - i`, so the first rule wins. ANP priority 0 uses 30000..29901,
  priority 99 uses 20100..20001.
- BANP: the rule at index `i` gets `1750 - i`, in tier 3.
- Ingress and egress rules are numbered independently and may share a
  priority; they are evaluated in different pipelines.
- The API accepts `spec.priority` up to 1000 but OVN-Kubernetes only supports
  0-99. A higher value produces the event `ANPWithUnsupportedPriority`, the
  policy is not programmed and is not retried.
- Two ANPs with the same priority are both programmed; the event
  `ANPWithDuplicatePriority` warns that overlapping rules then have undefined
  precedence.

### Match

`convertANPRuleToACL` builds the match from three parts joined with `&&`:

| Part | Ingress rule | Egress rule |
|------|--------------|-------------|
| Subject (`GetACLMatch`) | `outport == @<pg>` | `inport == @<pg>` |
| Peers (`constructMatchFromAddressSet`) | `(ip4.src == $<as>)` | `(ip4.dst == $<as>)` |
| Ports (`GetL4MatchesFromNetworkPolicyPorts`) | e.g. `tcp && tcp.dst==9090` | same |

The peer part uses `ip6` for IPv6 and `(ip4.. == $<as-v4> || ip6.. == $<as-v6>)`
for dual-stack, and is wrapped in one more pair of parentheses.

| | Ingress rule | Egress rule |
|-|--------------|-------------|
| ACL `direction` | `to-lport` | `from-lport` with option `apply-after-lb=true` |

Because egress ACLs are applied after load balancing, an egress rule sees the
backend IP of a Service connection, not the ClusterIP.

Named ports are resolved to `(ip4.dst == <pod IP> && tcp.dst == <port>)` terms
per matching pod, in a separate ACL per protocol.

### Action

| Rule action | ACL action |
|-------------|------------|
| `Allow` | `allow-related` |
| `Deny` | `drop` |
| `Pass` (ANP only) | `pass` |

(`GetACLActionForANPRule`, `GetACLActionForBANPRule`.)

ACL logging is controlled per policy with the `k8s.ovn.org/acl-logging`
annotation (`allow`, `deny`, `pass` severities).

## Worked example

```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: AdminNetworkPolicy
metadata:
  name: cluster-security-policy
spec:
  priority: 10
  subject:
    namespaces:
      matchLabels:
        environment: production
  ingress:
  - name: allow-monitoring
    action: Allow
    from:
    - namespaces:
        matchLabels:
          role: monitoring
    ports:
    - portNumber:
        protocol: TCP
        port: 9090
  - name: deny-untrusted
    action: Deny
    from:
    - namespaces:
        matchLabels:
          trust-level: untrusted
  - name: pass-production
    action: Pass
    from:
    - namespaces:
        matchLabels:
          environment: production
  egress:
  - name: allow-dns
    action: Allow
    to:
    - namespaces:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
    ports:
    - portNumber:
        protocol: UDP
        port: 53
  - name: deny-everything-else
    action: Deny
    to:
    - networks:
      - 0.0.0.0/0
```

Note that `0.0.0.0/0` matches pod and node addresses as well as external ones.

ACLs created in each zone (IPv4 single-stack; `<pg>` is the hashed port group
name, `<as-…>` the hashed address set of that rule):

| Rule | Priority | Direction | Match | Action |
|------|----------|-----------|-------|--------|
| ingress 0 `allow-monitoring` | 29000 | `to-lport` | `outport == @<pg> && ((ip4.src == $<as-in0>)) && tcp && tcp.dst==9090` | `allow-related` |
| ingress 1 `deny-untrusted` | 28999 | `to-lport` | `outport == @<pg> && ((ip4.src == $<as-in1>))` | `drop` |
| ingress 2 `pass-production` | 28998 | `to-lport` | `outport == @<pg> && ((ip4.src == $<as-in2>))` | `pass` |
| egress 0 `allow-dns` | 29000 | `from-lport` | `inport == @<pg> && ((ip4.dst == $<as-eg0>)) && udp && udp.dst==53` | `allow-related` |
| egress 1 `deny-everything-else` | 28999 | `from-lport` | `inport == @<pg> && ((ip4.dst == $<as-eg1>))` | `drop` |

All five are in tier 1. `<as-eg1>` contains the CIDR `0.0.0.0/0`.

A BANP that denies all remaining ingress:

```yaml
apiVersion: policy.networking.k8s.io/v1alpha1
kind: BaselineAdminNetworkPolicy
metadata:
  name: default
spec:
  subject:
    namespaces: {}
  ingress:
  - name: default-deny-ingress
    action: Deny
    from:
    - namespaces: {}
```

produces one ACL: tier 3, priority 1750, `to-lport`,
`outport == @<banp-pg> && ((ip4.src == $<banp-as>))`, action `drop`. The
address set holds the IPs of all non-host-network pods, so this BANP does not
affect traffic from nodes or from outside the cluster.

## Where a packet meets the ACLs

ACLs of a port group are applied on the logical switch of each member port.
Subject pods are only added to the port group in their own zone, so:

- an **ingress** rule is evaluated on the **destination** (subject) pod's
  node, when the packet is about to be delivered to the pod's port;
- an **egress** rule is evaluated on the **source** (subject) pod's node, when
  the packet enters the switch from the pod's port, after load balancing.

Peers are matched by IP address only, which is why the peer's node does not
need any ANP object for that peer.

`prometheus` (namespace labelled `role: monitoring`, node A) connects to a
production pod on node B, port 9090, with the example ANP above:

| Step | Where | What |
|------|-------|------|
| 1 | Node A, switch of `prometheus` | Pod is not an ANP subject: no tier-1 ACL applies on its port. (If it were a subject, egress rules would be evaluated here) |
| 2 | Node A → node B | Normal pod-to-pod forwarding |
| 3 | Node B, switch of the production pod, towards the pod's port | Tier 1: ACL 29000 matches (`ip4.src` in `<as-in0>`, TCP 9090) → `allow-related`. Tiers 2 and 3 are not consulted |
| 4 | Production pod | Receives the connection; replies are allowed as part of the tracked connection |

Variants at step 3:

- Source in a `trust-level: untrusted` namespace: ACL 28999 → `drop`. The
  client sees a timeout.
- Source in another production namespace: ACL 28998 → `pass`. Tier 2 decides:
  if a NetworkPolicy selects the destination pod, the connection is allowed
  only if that policy allows it. If none does, tier 3 (BANP) decides, and if
  the BANP has no matching rule the connection is allowed.
- Source matching no ANP rule: same as `pass`.

## Status

Every zone reports its own condition on the policy
(`go-controller/pkg/ovn/controller/admin_network_policy/status.go`):

| Field | Value |
|-------|-------|
| `type` | `Ready-In-Zone-<zone name>` |
| `reason` | `SetupSucceeded` or `SetupFailed` |

## Verification

In the default interconnect deployment the NBDB of a node is reached through
the `nb-ovsdb` container of its `ovnkube-node` pod. Subject pods only appear
in the port group on the node where they run.

```bash
kubectl get adminnetworkpolicy
kubectl get baselineadminnetworkpolicy
kubectl get adminnetworkpolicy cluster-security-policy -o jsonpath='{.status.conditions}'

NB="kubectl exec -n ovn-kubernetes <ovnkube-node-pod> -c nb-ovsdb --"

# ACLs of an ANP (use owner-type BaselineAdminNetworkPolicy and name default for the BANP)
$NB ovn-nbctl --columns=priority,direction,match,action,tier find ACL \
  'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' \
  'external_ids:"k8s.ovn.org/name"=cluster-security-policy'

# Subject port group and its ports
$NB ovn-nbctl --columns=name,ports find Port_Group \
  'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' \
  'external_ids:"k8s.ovn.org/name"=cluster-security-policy'

# Peer address set of ingress rule 0
$NB ovn-nbctl --columns=name,addresses find Address_Set \
  'external_ids:"k8s.ovn.org/owner-type"=AdminNetworkPolicy' \
  'external_ids:"k8s.ovn.org/name"=cluster-security-policy' \
  external_ids:direction=Ingress external_ids:gress-index=0
```

Things to check when a rule does not seem to apply:

- The zone condition on the policy is `SetupSucceeded`, and there is no
  `ANPWithUnsupportedPriority` or `ANPWithDuplicatePriority` event.
- The port group on the **subject pod's node** contains the pod's port.
- The peer's IP is in the rule's address set.
- A rule earlier in the same policy, or an ANP with a lower `spec.priority`,
  matches first.
- After a `Pass`, the verdict comes from NetworkPolicy or the BANP.

## See Also

- [AdminNetworkPolicy feature documentation](../../features/network-security-controls/admin-network-policy.md)
- [AdminNetworkPolicy controller](../../controllers/ovn-controller/adminnetworkpolicy-controller.md)
- [NetworkPolicy](../../features/network-security-controls/network-policy.md)
- [EgressFirewall](../egress-traffic/egressfirewall.md)

<!-- code-validated: d1130b92a 2026-12-02 -->
