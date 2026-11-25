# 00 — Orientation: BGP and EVPN for new engineers

A guided tour of the BGP route advertisement, VRF-Lite, no-overlay and EVPN
features, written for someone who has just joined the team and has not yet
read a line of the code.

The rest of this set (pages [01](01-concepts.md) to [20](20-review-checklist.md))
is reference material for people reviewing pull requests: precise, dense, and
organised per component. This page is the thing you read **first**, once, from
top to bottom. It answers three questions the reference pages assume you
already know the answer to:

1. What problem do these features solve, and for whom?
2. What does the system look like, as an architecture?
3. **Why** is the code shaped the way it is, rather than some other way?

## Contents

1. [Part 0 — The 60-second version](#part-0-the-60-second-version)
2. [Part 1 — The problem, as a story](#part-1-the-problem-as-a-story)
3. [Part 2 — Five ideas to hold in your head](#part-2-five-ideas-to-hold-in-your-head)
4. [Part 3 — Why the design looks like this](#part-3-why-the-design-looks-like-this)
5. [Part 4 — A C4 reference architecture](#part-4-a-c4-reference-architecture)
6. [Part 5 — The dataplane](#part-5-the-dataplane)
7. [Part 6 — Workflows, as sequence diagrams](#part-6-workflows-as-sequence-diagrams)
8. [Part 7 — Where it hurts: scale in one page](#part-7-where-it-hurts-scale-in-one-page)
9. [Part 8 — Your first week](#part-8-your-first-week)
10. [Appendix — Cheat sheet](#appendix-cheat-sheet)

### A note on citations

The reference pages pin line numbers to upstream `master` commit `654e2915f`.
This page deliberately names **symbols and files** instead, and links to the
reference page that carries the exact location. Line numbers rot; function
names and object names are the durable part. When this page says "see
[15](15-ovnkube-node-vrf-and-host-datapath.md#vrf-routes)", that page has the
precise coordinates.

---

## Part 0 — The 60-second version

Kubernetes pods normally live behind an overlay and a NAT. Nothing outside the
cluster knows a pod IP exists, and nothing outside the cluster can address one.
For a lot of workloads that is fine. For telco, storage, and multi-tenant
networking workloads it is not.

These features let the cluster **tell the physical network about its pod IPs,
using BGP**, so that pod addresses become real, routable addresses on the
fabric — and, with EVPN, so that each tenant network stays separate all the way
out into the fabric rather than only inside OVN.

OVN-Kubernetes does not implement BGP. It writes configuration objects that
[frr-k8s](https://github.com/metallb/frr-k8s) turns into FRR configuration, and
it adapts the OVN and Linux datapath so the routes FRR advertises are actually
usable.

Three shapes, picked by what the fabric on the other side can do:

| Shape | What the fabric sees | Tenant separation on the wire | Gateway mode |
|---|---|---|---|
| **Default VRF** | all advertised subnets in one routing domain | none — enforced inside the cluster only | local or shared |
| **VRF-Lite** | one BGP session per tenant, on a separate link | separate session and link per tenant | local; shared only with the Uplink feature |
| **EVPN** | one session carrying every tenant, tagged by VNI and route target | VNIs and route targets | local only |

Plus one consumer of the above, which is not an advertisement shape at all:
**no-overlay**, where pods are routed natively by the underlay instead of being
tunnelled over Geneve. It needs every node to advertise its host subnet and to
learn everyone else's.

And the translation table you will need on day one, because the networking
words and the CRD words are not the same words:

| A network engineer says | The API calls it |
|---|---|
| "advertise these prefixes" | `RouteAdvertisements` with `advertisements: [PodNetwork]` |
| "put this tenant in a VRF" | a primary `ClusterUserDefinedNetwork` — the VRF is automatic |
| "which VRF do I advertise into" | `RouteAdvertisements.spec.targetVRF` |
| "my BGP peer config" | a user-authored `FRRConfiguration` used as a *template* |
| "the tunnel source address" | the `VTEP` CRD plus the `k8s.ovn.org/vteps` node annotation |
| "the L2VNI / L3VNI" | `cudn.spec.network.evpn.macVRF.vni` / `.ipVRF.vni` |
| "don't tunnel east/west" | `transport: NoOverlay` |

---

## Part 1 — The problem, as a story

### Before

A pod on node A wants to reach a database at `172.26.5.5`, outside the cluster.

```mermaid
flowchart LR
    P["pod 10.244.1.7"] --> OVN["OVN gateway router"]
    OVN -->|"SNAT to node IP 192.168.1.10"| F["fabric"]
    F --> DB["database 172.26.5.5"]
    DB -->|"reply to 192.168.1.10"| F
```

The database sees `192.168.1.10`, the node. It has no idea a pod exists. Three
consequences the users of these features care about:

| Consequence | Why it is a problem |
|---|---|
| The pod's identity is lost | firewall rules, ACLs and audit logs on the fabric can only be written against node IPs, so every pod on a node looks the same |
| Nothing outside can initiate a connection to a pod | no external load balancer, no SIP signalling, no storage client reaching a specific replica |
| Two tenants look identical on the wire | both SNAT to the same node IP, so the fabric cannot apply different policy to them |

### After

```mermaid
flowchart LR
    P["pod 10.244.1.7"] --> OVN["OVN gateway router"]
    OVN -->|"no SNAT — source stays 10.244.1.7"| F["fabric"]
    F --> DB["database 172.26.5.5"]
    DB -->|"reply to 10.244.1.7"| F
    FRR["FRR on node A"] -.->|"BGP: 10.244.1.0/24 via 192.168.1.10"| F
```

FRR on node A told the fabric "I can reach `10.244.1.0/24`". The fabric now has
a route, so the reply finds its way back. The pod IP survives end to end.

Everything in this document set exists to make that picture true and keep it
true: to decide *which* prefixes to advertise, to generate the FRR
configuration that advertises them, to stop OVN from SNATing when it should
not, to let the return traffic back in, and — with EVPN — to do all of that
once per tenant rather than once per cluster.

### Four demands, four features

| A user wants | Feature | Page |
|---|---|---|
| "pods should keep their IP on the way out, and be reachable on the way in" | advertise in the default VRF | [03](03-api-routeadvertisements.md) |
| "each tenant must be a separate routing domain all the way to my provider edge" | VRF-Lite | [01](01-concepts.md#the-three-advertisement-shapes) |
| "I have an EVPN fabric and one session per tenant does not scale" | EVPN | [05](05-api-cudn-transport.md), [16](16-ovnkube-node-evpn-datapath.md) |
| "stop encapsulating east/west traffic, my underlay can route it" | no-overlay | [okep-5259](../../okeps/okep-5259-no-overlay.md) |

---

## Part 2 — Five ideas to hold in your head

You do not need to be a network engineer to work on this code, but five ideas
come up constantly. Here they are with the analogy first and the precision
afterwards; [01 — Concepts](01-concepts.md) is the rigorous version.

### 1. A VRF is a second routing table with a name

**Analogy.** An apartment building where each floor has its own mailroom. Two
flats on different floors can both be "number 3" because the mail is sorted per
floor, not per building.

**Precisely.** A Linux VRF is a routing table plus a master device. Interfaces
enslaved to the VRF device use that table. Two networks can use the same
addresses because each looks up in its own table.

**In the code.** Every primary UDN or CUDN gets one VRF on every node where it
is rendered — **whether or not BGP is involved**. The name is the CUDN name if
it fits in 15 bytes, else `mp<id>-udn-vrf` (`util.GetNetworkVRFName`). The
default network has no VRF; it owns the main table.

### 2. BGP is how routers gossip about prefixes

**Analogy.** Post offices telling each other which postcodes they can deliver
to, and who to hand a letter to for each one.

**Precisely.** Speakers with an AS number exchange prefixes with attributes.
The attributes that matter here: **next hop** (where to send traffic for the
prefix), **AS path** (loop prevention), **route target** (which VRF should
import a route).

**What BGP does not do.** It does not create interfaces, VRFs or tunnels. It
only moves routing information. Everything physical is somebody else's job —
in our case, zebra's and OVN-Kubernetes's.

### 3. VXLAN puts an Ethernet frame inside a UDP packet, and labels it

**Analogy.** Putting a letter in an envelope and writing a customer number on
the outside, so the sorting office can keep two customers' mail apart without
opening either envelope.

**Precisely.**

```text
+---------------------------------------------------------------------+
| outer Eth | outer IP          | UDP       | VXLAN   | inner Ethernet |
|           | src = VTEP A      | dst=4789  | VNI=100 | pod MACs       |
|           | dst = VTEP B      |           |         | pod IPs        |
+---------------------------------------------------------------------+
              ^ node addresses               ^ tenant selector
```

A **VTEP** is the tunnel endpoint address — in practice, an address on the
node. A **VNI** is a 24-bit number naming the tenant domain. **EVPN** is the
BGP address family (`l2vpn evpn`) that distributes "MAC X lives behind VTEP Y
in VNI Z" and "prefix P lives in IP-VRF with VNI Z".

The single most important scaling property in the whole feature set:

> **EVPN Type-2 routes scale with pods, not with nodes.** Every pod IP becomes
> one or two routes in the fabric.

### 4. Single VXLAN Device: one tunnel netdev, VLAN tags pick the tenant

**Analogy.** One conveyor belt out of the warehouse instead of one belt per
customer. Each parcel carries a sticker; the machine at the end of the belt
reads the sticker and writes the right customer number on the outgoing
envelope.

**Precisely.** Linux can either run one VXLAN netdev per VNI, or one netdev in
`external` (flow-based) mode with `vnifilter`, where the VLAN tag on a
VLAN-aware bridge selects the VNI. OVN-Kubernetes uses the second. This is
explained in detail in [Part 5.5](#55-vxlan-vlan-vni-and-vtep-how-they-fit-together),
because it is the part people most often get wrong.

### 5. Symmetric IRB: routing between L2 domains over an L3 VNI

**Analogy.** Each floor of the building has its own mailroom (MAC-VRF), and the
building has one goods lift (IP-VRF) used for anything crossing floors or
leaving the building.

**Precisely.** A Layer2 network with both a `macVRF` and an `ipVRF` bridges
traffic inside its L2 domain and *routes* anything leaving it, encapsulated
with the IP-VRF's VNI. In the datapath that is two SVIs: `svl2-<net>` anchors
neighbour entries, `svl3-<net>` carries the L3 VNI, and both are enslaved to
the network's VRF.

---

## Part 3 — Why the design looks like this

This is the part you cannot get from reading the code, and the part that makes
the code make sense. Each decision below has a force behind it; once you know
the force, the shape of the code stops looking arbitrary.

### The decisions, in one table

| # | Decision | What was rejected | The force behind it | Where you see it in code |
|---|---|---|---|---|
| 1 | OVN-Kubernetes never speaks BGP | implementing a BGP speaker | BGP is a huge, solved surface; FRR is the de-facto implementation | no `vtysh` call anywhere; the whole contract is `FRRConfiguration` objects ([06](06-frrconfiguration-contract.md)) |
| 2 | …and never reads FRR state back | a feedback loop from session state into RA status | it would make reconcile depend on fabric liveness and make status flap | `FRRNodeState` and `BGPSessionState` are never read; `Accepted=True` means "objects written", not "session up" |
| 3 | FRR runs in the host netns under frr-k8s | OpenPERouter: our own FRR in a separate netns, peered over veths | would block shared gateway and hardware offload, and double the debugging surface | [okep-5088 "Alternatives"](../../okeps/okep-5088-evpn.md) |
| 4 | One hand-off from cluster manager to datapath: the NAD annotation | every node process watching `RouteAdvertisements` directly | selection logic (selectors, node matching, VTEP validation) would be re-derived N times and could disagree | `k8s.ovn.org/route-advertisements` on the NAD; the zone controller has **no RA informer** ([11](11-network-manager-propagation.md), [12](12-ovnkube-controller-advertised-networks.md)) |
| 5 | A new `k8s.ovn.org/vteps` node annotation | reusing `host-cidrs`, or `VTEP.status.nodeAllocations` | users could not tell which IP was chosen without replaying the matching logic; per-node status at ~5000 nodes is too expensive | [okep-5088 "VTEP Design"](../../okeps/okep-5088-evpn.md); `setVTEPAnnotation` in the EVPN node controller |
| 6 | EVPN only in local gateway mode | supporting it in shared gateway too | the VXLAN encapsulation is done by the **kernel** bridge, which is only on the host path; in shared gateway traffic never leaves OVS | `util.IsEVPNEnabled()` returns false unless `Gateway.Mode == local` ([02](02-configuration-and-running-modes.md#derived-predicates)) |
| 7 | No transit switch for EVPN and no-overlay | keeping the Geneve interconnect and layering on top | the fabric *is* the interconnect; keeping both means encapsulating twice and leaking tunnel keys | `hasInterconnectTransport()` ([14](14-ovnkube-controller-evpn-topology.md)) |
| 8 | SNAT is made *conditional*, not removed | dropping SNAT outright for advertised networks | node-to-pod and NodePort reply paths still need SNAT toward other **nodes** | `GetNetworkScopedClusterSubnetSNATMatch` → `ip4.dst == $node-ips` ([12](12-ovnkube-controller-advertised-networks.md#snat-rules-for-advertised-networks)) |
| 9 | VLAN IDs allocated cluster-wide by the cluster manager | per-node or per-VTEP allocation | every node must map the same network to the same VID→VNI entry, and one allocator is the simplest way to guarantee it | `EVPN-VIDs` allocator in the CUDN controller ([10](10-cm-cudn-transport-and-no-overlay.md#evpn-vid-allocation-and-vni-reservation)) |
| 10 | `preserveAdvertisements` keeps stale maps on start-up | failing the network controller when the RA is not accepted yet | a network has no subnets until its controller runs, and the RA cannot be accepted until it has subnets — a deadlock | `preserveAdvertisements` in `networkmanager/network_controller.go` ([11](11-network-manager-propagation.md#deadlock-avoidance-preserveadvertisements)) |
| 11 | Route import is a full dump-and-diff, not incremental | applying each netlink event directly | netlink events can be missed or arrive out of order; the kernel table is the only source of truth | `syncNetwork` re-reads netlink on every sync ([13](13-ovnkube-controller-route-import.md)) |
| 12 | Generated objects cannot be used as templates | relying on labels alone | a label mistake would create a generation feedback loop | the `ovnk-generated-` name prefix is skipped when listing sources |

### Four of these, with the reasoning spelled out

#### Why "we do not speak BGP" shapes the whole cluster manager

Decisions 1 and 2 together mean the cluster manager is a **pure generator**: it
reads intent, computes a desired set of `FRRConfiguration` objects, and
diff-applies them. It has no protocol state machine, no timers, no retries tied
to a peer. That is why:

- generation is recomputed from scratch on every reconcile rather than patched
  incrementally — correctness is cheap when there is no hidden state;
- every input is **sorted** before use, and the apply path is a
  `reflect.DeepEqual` on the spec — non-deterministic output would rewrite
  every object on every reconcile;
- `Accepted=True` is an honest but limited promise. The single most common
  confusion for newcomers is "the RA says Accepted, so why is nothing
  advertised?" The answer is that acceptance is about *our* objects, and you
  need `kubectl get frrnodestates` and `vtysh` to learn about FRR's opinion.

#### Why the hand-off is one annotation on a NAD

Decision 4 is the architectural keystone. The cluster manager knows everything:
which RAs selected which networks, which nodes matched, which VTEPs validated.
The datapath processes need a tiny slice of that: "is network X advertised on
*this* node, and in which VRF?"

Shipping that slice as an annotation on the NAD means the network manager —
which already watches NADs to build `NetInfo` — is the only thing that needs to
change, and every downstream consumer keeps using the `NetInfo` it already had.
Hence the two predicates that the entire datapath is built on:

```go
util.IsPodNetworkAdvertisedAtNode(netInfo, nodeName)
util.IsPodNetworkAdvertisedAtNodeDefaultVRF(netInfo, nodeName)
```

Three legal combinations, and the whole node datapath is a switch on them:

| `…AtNode` | `…AtNodeDefaultVRF` | Meaning |
|---|---|---|
| false | false | not advertised: overlay only |
| true | true | advertised in the default VRF |
| true | false | advertised in its own VRF: VRF-Lite or EVPN |

#### Why EVPN is local gateway only

Decision 6 is not a policy choice, it is a consequence of where the
encapsulation happens:

| Transport | Who encapsulates | Where that is |
|---|---|---|
| Geneve overlay | `ovn-controller` / OVS | inside the OVS datapath |
| VXLAN for EVPN | the Linux kernel VXLAN device | on the **host** network stack |

In shared gateway mode, pod traffic goes OVN → gateway router → external
bridge, and never touches the host stack. There is no point at which a kernel
VXLAN device could see the frame. In local gateway mode, traffic leaves OVN via
the management port into the host, where the VRF, the bridge and the VXLAN
device are waiting for it. So EVPN requires local gateway — and, as a corollary,
EVPN is not hardware offloadable today.

#### Why VLAN IDs are a cluster-wide scarce resource

Decision 9 looks odd at first: VLAN tags never leave the node, so why allocate
them globally? Because the VID is one half of a translation table that must be
identical everywhere (see [Part 5.5](#55-vxlan-vlan-vni-and-vtep-how-they-fit-together)),
and a single cluster-scoped allocator in the leader-elected cluster manager is
the cheapest way to guarantee that without a distributed agreement protocol.

The price is a hard ceiling: 4093 usable VLAN IDs **for the whole cluster**,
and each EVPN CUDN consumes one or two. The kernel constraint is per bridge;
the implementation makes it cluster-wide. That is a deliberate trade and worth
knowing before you propose a change there.

---

### How the three features compose

It is tempting to read BGP, no-overlay and EVPN as a progression — each one
building on the last. They are not a chain. **BGP is the trunk, and no-overlay
and EVPN are two mutually exclusive branches off it**, which exist to answer
the same question in two different ways: *if east/west traffic is not carried
by Geneve, what carries it?*

```mermaid
flowchart TB
    BGP["BGP / RouteAdvertisements<br/>works entirely on its own<br/>east/west is untouched — only identity and reachability change"]
    NO["no-overlay<br/>east/west = native routing in the underlay"]
    EV["EVPN<br/>east/west = VXLAN, control plane = l2vpn evpn"]
    BGP --> NO
    BGP --> EV
    NO -.->|"mutually exclusive"| EV
```

The dependency is enforced, not conventional:

| Feature | Requires | Enforced by |
|---|---|---|
| BGP route advertisements | multi-network | `IsRouteAdvertisementsEnabled()` |
| no-overlay | route advertisements | startup validation: `enable-route-advertisements must be true when transport="no-overlay"` |
| EVPN | route advertisements **and** local gateway | `IsEVPNEnabled()` |

The exclusivity is enforced too, and mechanically rather than by a rule:
`transport` is a **single enum field** on the CUDN
(`crd/userdefinednetwork/v1/cudn.go`), with values `NoOverlay` and `EVPN` and
"omitted" meaning overlay. A network cannot be both because there is only one
field to put it in. `spec.network.noOverlay` is accepted only when transport is
`NoOverlay`, `spec.network.evpn` only when it is `EVPN`, and the field is
immutable.

#### Two axes, and why EVPN behaves differently from the other two

There are really two independent questions, and EVPN answers both at once —
which is why it feels less composable than the others:

| Axis | Question | Options |
|---|---|---|
| **Transport** | how does east/west traffic get between nodes? | overlay (Geneve), no-overlay, EVPN |
| **Advertisement shape** | how do prefixes reach the fabric, and how are tenants kept apart on the wire? | default VRF, VRF-Lite, EVPN |

| Transport ↓ \ shape → | Default VRF | VRF-Lite | EVPN |
|---|---|---|---|
| **overlay** | yes | yes | no |
| **no-overlay** | yes | yes | no |
| **EVPN** | no | no | yes |

- **no-overlay is a modifier.** It changes how east/west is carried and leaves
  the advertisement shape free: a no-overlay network can be advertised in the
  default VRF or through VRF-Lite.
- **EVPN is a bundle.** Choosing `transport: EVPN` fixes the datapath *and*
  pins the shape — the RA's `targetVRF` must be `auto` or the network's own
  VRF, and the VNIs live in `spec.network.evpn`, which only exists under that
  transport. There is nothing left to choose, which is exactly why it does not
  combine with anything but BGP itself.

Two more asymmetries worth knowing before you go looking for them:

| | Default network | CUDN |
|---|---|---|
| overlay | yes | yes |
| no-overlay | yes, via `[default] transport` | yes, via `spec.network.transport` |
| **EVPN** | **no** — rejected at startup, `Default.Transport` accepts only empty or `no-overlay` | yes |
| VRF-Lite | **no** — the default network has no VRF, it owns the main table | yes |

And the one place the two branches are treated as the same thing:

```go
// returns false for BOTH evpn and no-overlay
func (bnc *BaseNetworkController) hasInterconnectTransport() bool
```

That single predicate is the shared half of the answer — "do not build a Geneve
interconnect" — and it gates the transit switch, remote pod logical switch
ports, remote chassis routes and tunnel keys. Past that point the two branches
share nothing: no-overlay adds no devices at all and reuses the existing
gateway path, while EVPN builds a whole bridge, VXLAN device and SVI tree.

### The templates: where BGP peering is actually configured

Nothing in the OVN-Kubernetes API describes a BGP neighbour. That is not an
oversight — it is decision 1 made concrete. Peering is FRR's domain, so you
express it in **FRR's own API**, and point a `RouteAdvertisements` at it.

There is no `RATemplate` kind. A "template" is an ordinary, user-authored
**`FRRConfiguration`** (`frrk8s.metallb.io/v1beta1`) — the same object frr-k8s
consumes directly. "Template" is only the role it plays here.

| Object | Says | Written by |
|---|---|---|
| `FRRConfiguration` (template) | **who to peer with**: neighbours, ASNs, BFD, passwords, timers, `toReceive`, raw config | the administrator |
| `RouteAdvertisements` | **what to advertise, and from which nodes**: networks, `nodeSelector`, `targetVRF` | the administrator |
| `ovnk-generated-*` | the merge of the two, specialised to exactly one node | the RA controller |

#### Who writes them

- **Normally the cluster administrator**, by hand. They must carry labels,
  because a label selector is the only way to select them.
- **Except for no-overlay with `routing: managed`**, where the managed BGP
  controller writes one itself: `ovnk-managed-bgp`
  (`types.ManagedBGPConfigurationName`) in `config.ManagedBGP.FRRNamespace`,
  carrying every node's InternalIPs as neighbours. The administrator writes
  nothing. See [W9](#w9-no-overlay-from-config-to-datapath).
- MetalLB also creates `FRRConfiguration`s. Those are ordinary objects and
  *will* be selected if they happen to match your labels.

#### How they are selected — two stages

```mermaid
flowchart TB
    A["spec.frrConfigurationSelector<br/>a plain label selector, required"] --> B["list CLUSTER-WIDE<br/>no namespace scoping"]
    B --> C["sort by namespace/name<br/>for deterministic output"]
    C --> D["skip anything named ovnk-generated-*<br/>prevents a feedback loop"]
    D --> E["intersect each template's OWN nodeSelector<br/>with the RA's selected nodes"]
    E --> F["nodeToFRRConfig: node to list of templates"]
    F --> G["STAGE 2, per node and template:<br/>match routers[].vrf against targetVRF"]
    G --> H["no router matches: produce nothing for this pair"]
    G --> I["match: generate one object"]
```

Two details here bite people:

- **The selector is cluster-wide.** `frrConfigurationSelector` is a plain
  `metav1.LabelSelector` with no namespace field, and the controller calls
  `frrLister.List(selector)` across all namespaces. A template in *any*
  namespace can be selected, so label broadly at your peril.
- **Selecting zero templates is not an error, it is a wait.** The RA reports
  `Accepted=False / ConfigurationPending: no FRRConfigurations selected`,
  because only a new event can resolve it.

#### How they are rendered

Wholesale copy first, then surgery:

```go
new.Spec = source.Spec   // everything is inherited, including fields we do not interpret
```

| Field | What happens to it |
|---|---|
| `nodeSelector` | **replaced** with `kubernetes.io/hostname: <node>` — a generated object always selects exactly one node |
| `routers[]` | filtered by the `targetVRF` matching rule |
| `prefixes` | **replaced** with this node's prefixes for the matched networks |
| `toAdvertise` | the source's is **discarded** and rebuilt, filtered per neighbour's address family |
| `toReceive` | **untouched** — except no-overlay (`ge = le = hostSubnetLength` per pod subnet) and EVPN (the VTEP CIDRs) |
| `imports` | added when `targetVRF` is not `auto` |
| `raw` | **replaced** by the generated raw config whenever any is produced, at priority 10 |
| `bfdProfiles`, neighbour passwords, timers, `localASN`, everything else | inherited verbatim through the struct copy |

Identity is then stamped on: `generateName: ovnk-generated-`, the label
`k8s.ovn.org/route-advertisements: <ra>`, the identity annotation
`<ra>/<source>/<node>`, and the field manager
`clustermanager-routeadvertisements-controller` so the controller can ignore
its own events.

**Why the split works at all** is the frr-k8s merge: the template and the
generated object both re-declare the same `router bgp <asn>`, so frr-k8s
unions them on the node. The template keeps its `toReceive`, the generated
object contributes `toAdvertise`, and both end up on the same neighbour. If
frr-k8s ever changed those merge rules, this is the contract to re-verify —
[06](06-frrconfiguration-contract.md#merge-semantics-relied-upon) lists all
four behaviours relied upon.

#### How many, and where they live

| | How many | Namespace |
|---|---|---|
| Templates | as many as you write — **typically one**. Under `targetVRF: auto` every network active on a node must be matched by some router, so VRF-Lite across K tenants needs K routers, in one object or several | any; conventionally `frr-k8s-system` |
| Generated | **RA × node × matching template** — this is hypothesis H3, up to roughly 500,000 objects at the 500-node target | the **same namespace as their source** |

In the kind lab there is exactly one: the frr-k8s demo's `receive_all.yaml`,
patched to `mode: filtered` with the external server's prefix added, applied to
`frr-k8s-system`. With the Uplink feature a second one, `uplink-receive-all`,
is created and selected by the label `name: uplink-receive-all`.

```bash
kubectl get frrconfigurations -A                             # templates and generated, together
kubectl get frrconfigurations -A | grep -v ovnk-generated    # just the templates
kubectl -n frr-k8s-system get frrconfigurations \
  -l k8s.ovn.org/route-advertisements=<ra> \
  -o custom-columns='NAME:.metadata.name,KEY:.metadata.annotations.k8s\.ovn\.org/route-advertisements'
```

---

## Part 4 — A C4 reference architecture

[C4](https://c4model.com/) describes a system at four zoom levels: Context,
Containers, Components, Code. The boundaries below match the real process and
package boundaries in the repository.

### Level 1 — System context

```mermaid
flowchart TB
    ADMIN["Cluster admin<br/>writes RouteAdvertisements, VTEP,<br/>CUDN, FRRConfiguration templates"]
    NETENG["Network engineer<br/>configures the provider routers"]
    APP["Application owner<br/>runs pods on the networks"]

    subgraph SYS["OVN-Kubernetes BGP and EVPN"]
        CORE["Translate Kubernetes intent into<br/>FRR configuration, OVN state<br/>and Linux datapath"]
    end

    K8S["Kubernetes API server<br/>CRDs, NADs, Nodes, Pods"]
    FRR["frr-k8s and FRR<br/>the BGP speaker"]
    FABRIC["Physical fabric<br/>provider edge routers"]
    DP["OVN, OVS and the Linux kernel<br/>the datapath"]

    ADMIN --> K8S
    APP --> K8S
    NETENG --> FABRIC
    K8S <--> CORE
    CORE -->|"FRRConfiguration objects"| FRR
    CORE -->|"nbdb rows, netlink, nftables, OpenFlow"| DP
    FRR <-->|"BGP and EVPN sessions"| FABRIC
    FRR -->|"kernel routes, FDB, neighbours"| DP
    DP <-->|"data traffic"| FABRIC
```

Two things to notice, because they are the recurring sources of confusion:

- **FRR is outside the system boundary.** We configure it and we read the
  kernel state it produces. We never ask it anything.
- **There are two arrows into the fabric**: a control-plane one (BGP, owned by
  FRR) and a data-plane one (actual packets, owned by OVS and the kernel).
  Most bugs are a mismatch between what the first one promised and what the
  second one can actually do.

### Level 2 — Containers

```mermaid
flowchart TB
    API["Kubernetes API server"]

    subgraph CM["ovnkube-cluster-manager — one leader-elected pod"]
        CMC["Validates intent, generates FRRConfiguration,<br/>annotates NADs, allocates EVPN VIDs"]
    end

    subgraph NODEPOD["ovnkube-node pod — one per node"]
        ZC["ovnkube-controller<br/>one OVN zone per node<br/>writes nbdb"]
        ND["ovnkube-node<br/>privileged, host netns<br/>netlink, nftables, OVS"]
    end

    subgraph FRRPOD["frr-k8s pod — one per node"]
        FK["frr-k8s renders and reloads<br/>bgpd and zebra"]
    end

    NB["OVN nbdb and sbdb"]
    OVS["ovn-controller and ovs-vswitchd"]
    KERN["Linux kernel<br/>VRFs, bridge, VXLAN, routes, nftables"]

    API --> CMC
    CMC -->|"FRRConfiguration"| API
    CMC -->|"NAD annotation, statuses"| API
    API --> ZC
    API --> ND
    API --> FK
    ZC --> NB
    NB --> OVS
    ND --> KERN
    ND --> OVS
    FK --> KERN
    KERN -->|"netlink: proto bgp routes"| ZC
    ND -->|"node annotation k8s.ovn.org/vteps"| API
```

| Container | Runs as | Scope of knowledge | Privileges | Why it is its own process |
|---|---|---|---|---|
| ovnkube-cluster-manager | one leader-elected pod | the whole cluster | API only | cluster-wide decisions need exactly one writer; leader election provides that for free, so no conflict resolution is needed on generated objects, NAD annotations or VID allocation |
| ovnkube-controller | one per node (interconnect mode) | its own OVN zone | OVN nbdb | the OVN logical topology is per zone and needs a database connection, not host privileges |
| ovnkube-node | one per node | its own node | host netns, netlink, nftables, OVS | kernel programming needs privileges that the rest of the control plane should not have |
| frr-k8s + FRR | one per node | its own node | host netns | third-party; owns config merge, render and reload (decision 1) |

The three OVN-Kubernetes containers never call each other. Every interaction
goes through the API server or through observable kernel/OVN state. When you
are debugging, that is a feature: every hand-off is something you can `kubectl
get` or `ip`-show.

#### The three contracts

Everything between containers reduces to three hand-offs. Learn these and you
can place any bug.

| # | Contract | Written by | Read by | Shape |
|---|---|---|---|---|
| A | generated `FRRConfiguration` | cluster manager | frr-k8s | `ovnk-generated-*`, one per RA × node × template, labelled with the RA name |
| B | NAD annotation `k8s.ovn.org/route-advertisements` | cluster manager | network manager in every zone and node process | JSON list of RA names |
| C | node annotation `k8s.ovn.org/vteps` | ovnkube-node | cluster manager (RA and VTEP controllers) | `{"<vtep>": {"ips": [...]}}` |

Contract C is the only one that flows *upward*, from node to cluster manager.
That is why VTEP acceptance is eventually consistent and why a brand-new VTEP
is `Accepted=False` until the nodes report in.

### Level 3 — Components

#### Inside ovnkube-cluster-manager

```mermaid
flowchart LR
    subgraph CM["ovnkube-cluster-manager"]
        RA["RouteAdvertisements controller<br/>7 sub-controllers, 1 worker each"]
        MB["Managed BGP controller<br/>full-mesh template for no-overlay"]
        VT["VTEP controller<br/>validate, finalizer, status"]
        CU["CUDN controller<br/>TransportAccepted, VID alloc, VNI reservation"]
        NO["No-overlay validator<br/>events only, no status"]
    end
    RA -->|"FRRConfiguration, NAD annotation, RA status"| OUT["API"]
    MB -->|"ovnk-managed-bgp template + managed RAs"| RA
    VT -->|"VTEP Accepted"| CU
    CU -->|"NAD with transport, vid, vni"| RA
    RA -->|"RA Accepted"| CU
    NO --> OUT
```

| Component | Package | Responsibility | Page |
|---|---|---|---|
| RouteAdvertisements controller | `clustermanager/routeadvertisements` | the core: select networks, nodes and templates, generate FRR config, annotate NADs, write status | [07](07-cm-routeadvertisements-controller.md) |
| Managed BGP controller | `clustermanager/managedbgp` | for no-overlay managed routing: synthesise the full-mesh template and the RAs, so the user configures nothing | [08](08-cm-managed-bgp-controller.md) |
| VTEP controller | `clustermanager/vtep` | validate `VTEP` objects, hold the finalizer, set `Accepted` once nodes have annotated themselves | [09](09-cm-vtep-controller.md) |
| CUDN transport validation | `clustermanager/userdefinednetwork` | `TransportAccepted`, EVPN VID allocation, VNI uniqueness per VTEP | [10](10-cm-cudn-transport-and-no-overlay.md) |
| No-overlay validator | `clustermanager/nooverlay` | emit events on the default NAD; purely observational | [10](10-cm-cudn-transport-and-no-overlay.md#the-no-overlay-validation-controller) |

Notice the cycle between the RA controller and the CUDN controller: the CUDN's
`TransportAccepted` depends on the RA being accepted, and the RA cannot select
a network until the CUDN has rendered its NAD. This is resolved by **ordering
independence** — whichever object is created last triggers the other through a
notifier — not by sequencing. That is a deliberate design property; see
[10, "Sequence: EVPN CUDN acceptance"](10-cm-cudn-transport-and-no-overlay.md#sequence-evpn-cudn-acceptance).

#### Inside ovnkube-controller (the zone controller)

```mermaid
flowchart LR
    NM["network manager<br/>NAD + RA to NetInfo"]
    subgraph ZC["ovnkube-controller"]
        ADV["advertised-network reconcile<br/>SNAT conditionals, isolation ACLs"]
        RI["route import controller<br/>kernel routes to LRSRs"]
        EV["EVPN topology<br/>MAC-VRF port, ACLs, no transit switch"]
    end
    NM -->|"NetInfo with advertised VRFs per node"| ADV
    NM --> EV
    ADV --> NB["nbdb"]
    RI --> NB
    EV --> NB
    KERN["kernel routing tables"] -->|"netlink RTPROT_BGP"| RI
```

| Component | Package | Responsibility | Page |
|---|---|---|---|
| network manager | `networkmanager` | turn NADs + RA status into `NetInfo`, including the advertised-VRF maps | [11](11-network-manager-propagation.md) |
| advertised-network reconcile | `ovn` | conditional SNAT, isolation ACLs and port groups, no-overlay GR routes, EgressIP interactions | [12](12-ovnkube-controller-advertised-networks.md) |
| route import | `ovn/routeimport` | copy `proto bgp` kernel routes into gateway router static routes | [13](13-ovnkube-controller-route-import.md) |
| EVPN topology | `ovn` | the MAC-VRF logical switch port, ARP/NS suppression ACLs, and everything *not* created | [14](14-ovnkube-controller-evpn-topology.md) |

#### Inside ovnkube-node

```mermaid
flowchart LR
    NM2["network manager<br/>local node only"]
    subgraph ND["ovnkube-node"]
        UDG["UserDefinedNetworkGateway<br/>routes, ip rules, nftables, flows"]
        VRFM["VRF manager<br/>desired-state VRFs and slaves"]
        EVN["EVPN node controller<br/>VTEP IP, bridge, VXLAN, SVIs, OVS port"]
        EVP["EVPN pod controller<br/>FDB and neighbour per local pod"]
        NDM["netlink device manager<br/>generic link reconciler"]
    end
    NM2 --> UDG
    NM2 --> EVN
    UDG --> VRFM
    EVN --> NDM
    VRFM --> KERN2["kernel"]
    NDM --> KERN2
    EVP --> KERN2
    EVN --> OVSDB["OVS br-int"]
```

| Component | Package | Responsibility | Page |
|---|---|---|---|
| `UserDefinedNetworkGateway` | `node` | per-network VRF routes, policy rules, nftables, bridge flows, service marks | [15](15-ovnkube-node-vrf-and-host-datapath.md) |
| VRF manager | `node/vrfmanager` | desired-state reconciler for VRF devices and their slaves, with a 60 s resync and `Repair` | [15](15-ovnkube-node-vrf-and-host-datapath.md#vrf-creation-and-the-vrf-manager) |
| EVPN node controller | `node/controllers/evpn` | discover the VTEP IP, publish it, build bridge + VXLAN + SVIs + OVS port | [16](16-ovnkube-node-evpn-datapath.md) |
| EVPN pod controller | `node/controllers/evpn` | FDB and neighbour entries per local pod, KubeVirt migration hand-off | [16](16-ovnkube-node-evpn-datapath.md#the-pod-controller-fdb-and-neighbor-entries) |
| netlink device manager | `node/netlinkdevicemanager` | generic owned-device reconciler; everything it creates carries an `ovn-k8s-ndm:` alias | [16](16-ovnkube-node-evpn-datapath.md#the-netlink-device-manager) |

### Level 4 — Code: `generateFRRConfigurations`

One drill-down, chosen because it is simultaneously the heart of the feature
and the thing whose cost model you will be asked about.

It runs in six phases ([07](07-cm-routeadvertisements-controller.md#generatefrrconfigurations-in-detail)),
and the shape that matters is the nesting:

```text
generateFRRConfigurations(ra):
  phase 1  spec checks
  phase 2  select networks      -> O(NADs)
  phase 3  select nodes+templates -> O(nodes x templates)
  phase 4  EVPN prerequisites, VTEP validation and cross-RA conflicts
  phase 5  for each node:                      <-- N
             for each selected network:        <-- K
               gather prefixes
             for each attached template:       <-- S
               generateFRRConfiguration(...)   <-- copies routers x neighbors
  phase 6  return desired set
```

Three consequences fall straight out of that nesting, and all three are open
perf-scale hypotheses:

| Property | Consequence | Hypothesis |
|---|---|---|
| The whole desired set is recomputed per reconcile | cost is O(N × S × routers × neighbours) even for a one-field change | H2 |
| The output is one object per RA × node × template | up to 500,000 objects at the 500-node / 1000-CUDN target | H3 |
| Any node, NAD, FRRConfiguration or UplinkState event calls `ReconcileAll()` | the cost of *unrelated* cluster churn lands on every RA, serialised on one worker | H1, H12 |

H12 — the single worker — is the only one **confirmed by measurement** so far
(queue wait p99 ≈ 16 s against work p99 ≈ 1 s on a 6-node lane). The others are
reasoned from the code and still untested at scale. See
[18](18-performance-and-scale.md) and
[perf-scale/03-bottlenecks.md](../../perf-scale/bgp-evpn/03-bottlenecks.md).

---

## Part 5 — The dataplane

Everything up to here was control plane: objects, controllers, decisions. This
part is about **packets**: which device touches them, in which order, and who
created that device.

### 5.1 Three transports, three datapaths

| Transport | East/west between nodes | Encapsulated by | Transit switch in OVN | Gateway modes |
|---|---|---|---|---|
| **Overlay** (default) | Geneve tunnel | `ovn-controller` / OVS | yes | local, shared |
| **No-overlay** | native IP routing in the underlay | nothing | **no** | local, shared |
| **EVPN** | VXLAN tunnel | the **Linux kernel** VXLAN device | **no** | local only |

The middle column is the one to memorise. Geneve encapsulation happens inside
OVS; VXLAN encapsulation for EVPN happens in the kernel, on the host path. That
single fact explains decision 6 (EVPN is local-gateway only), explains why EVPN
is not hardware offloadable, and explains why the EVPN device tree in
[Part 5.5](#55-vxlan-vlan-vni-and-vtep-how-they-fit-together) lives entirely
outside OVS except for one patch-like internal port.

The right column's "no transit switch" is decision 7: for no-overlay and EVPN
the fabric carries east/west traffic, so OVN must not also build an
interconnect for it. One predicate, `hasInterconnectTransport()`, gates every
interconnect resource.

### 5.2 The fork in the road: local vs shared gateway

Before any BGP is involved, OVN-Kubernetes already has two ways for pod traffic
to leave a node. Nearly every difference in this feature set traces back to
which one is in use.

```mermaid
flowchart LR
    subgraph SGW["Shared gateway — traffic stays in OVS"]
        P1["pod"] --> LS1["logical switch"] --> GR1["gateway router"] --> BR1["breth0"] --> F1["fabric"]
    end
    subgraph LGW["Local gateway — traffic transits the host stack"]
        P2["pod"] --> LS2["logical switch"] --> GR2["gateway router"] --> MP["ovn-k8s-mp0<br/>management port"] --> HOST["host stack:<br/>VRF table, ip rules, nftables"] --> BR2["breth0"] --> F2["fabric"]
    end
```

| | Local gateway | Shared gateway |
|---|---|---|
| Who applies BGP-learned routes | the **kernel**, directly | **OVN**, via the route import controller |
| Ingress for an advertised prefix | bridge flow to `LOCAL`, then an `ip rule` into the VRF | bridge flow to the network's patch port |
| VRF-Lite | yes | only with the Uplink feature |
| EVPN | yes | no |
| Hardware offload | no | yes |

The asymmetry in the first row is worth dwelling on: in local gateway mode the
kernel already has the routes FRR installed, so there is nothing to do. In
shared gateway mode the packet never reaches the kernel, so somebody has to
copy those routes into OVN. That somebody is the route import controller, and
its entire existence is a consequence of shared gateway mode.

### 5.3 Packet walk: an advertised network, shared gateway

**Egress — pod to an external host, no SNAT.**

```mermaid
sequenceDiagram
    autonumber
    participant POD as pod 10.244.1.7
    participant LS as logical switch
    participant GR as gateway router GR_default_nodeA
    participant BR as breth0
    participant FAB as fabric
    POD->>LS: dst 172.26.5.5
    LS->>GR: routed
    Note over GR: SNAT rule matches only ip4.dst == $node-ips<br/>external dst does not match, so no SNAT
    GR->>BR: src still 10.244.1.7
    Note over BR: table 0 priority 104<br/>in_port=patch, nw_src=node subnet -> output:phys
    BR->>FAB: packet leaves with the pod IP
```

**Ingress — the fabric sends a packet to the pod.**

```mermaid
sequenceDiagram
    autonumber
    participant FAB as fabric
    participant BR as breth0
    participant GR as gateway router
    participant POD as pod 10.244.1.7
    FAB->>BR: dst 10.244.1.7
    Note over BR: table 0 priority 300<br/>in_port=phys, nw_dst=node subnet -> output:patch port
    BR->>GR: into OVN
    GR->>POD: delivered
```

The priority-300 flow is what makes a BGP advertisement *useful*. Without it,
FRR would happily tell the fabric "send me `10.244.1.0/24`" and the node would
then have nowhere to put the arriving packets. Advertising a prefix and being
able to receive it are two separate pieces of work, done by two different
processes — the cluster manager and ovnkube-node — and a bug in either one
produces the same symptom.

### 5.4 Packet walk: an advertised CUDN, local gateway

Now the same thing for a tenant network, where the host stack is involved.

**Ingress.**

```mermaid
flowchart LR
    FAB["fabric sends to 10.0.10.7"] --> BR["breth0<br/>table 0 prio 300: output:LOCAL"]
    BR --> HOST["host stack"]
    HOST --> RULE["ip rule prio 2000<br/>'to 10.0.10.0/24 lookup &lt;table&gt;'"]
    RULE --> VRF["VRF table for the CUDN"]
    VRF --> MP["route via ovn-k8s-mp&lt;id&gt;"]
    MP --> OVN["OVN logical switch"]
    OVN --> POD["pod 10.0.10.7"]
```

That `ip rule` is added **only when the network is advertised into the default
VRF**. For VRF-Lite and EVPN it is deliberately absent, for two reasons given
in [15](15-ovnkube-node-vrf-and-host-datapath.md#policy-routing-rules): arrival
is already inside the VRF through the VRF's own interfaces, and subnets may
overlap between tenant networks, so a `to <subnet>` rule in the main rule table
would be ambiguous.

**Egress, and the three-layer SNAT decision.**

The same question — "should this be SNATed?" — is asked in three places, and
they must agree:

| Layer | Component | Rule when advertised |
|---|---|---|
| OVN gateway router | ovnkube-controller | SNAT only when `ip4.dst == $node-ips` ([12](12-ovnkube-controller-advertised-networks.md#snat-rules-for-advertised-networks)) |
| OpenFlow on breth0 | ovnkube-node | priority 104: `nw_src=<node subnet>` → `output:phys`, bypassing SNAT ([15](15-ovnkube-node-vrf-and-host-datapath.md#openflow-on-the-external-bridge)) |
| host nftables | ovnkube-node | `ip saddr <subnet> ip daddr @remote-node-ips masquerade` — masquerade only toward other nodes ([15](15-ovnkube-node-vrf-and-host-datapath.md#nftables-masquerade)) |

All three narrow SNAT to "traffic going to another node", for the reason in
decision 8. If you ever add a fourth place that builds a SNAT, it must call
`GetNetworkScopedClusterSubnetSNATMatch` too — this is in the review checklist
for exactly that reason.

### 5.5 VXLAN, VLAN, VNI and VTEP: how they fit together

This is the section to read twice.

#### The three names for one tenant

| Name | Scope | Who assigns it | Lives in |
|---|---|---|---|
| **VLAN ID (VID)** | node-local, but allocated cluster-wide | ovnkube-cluster-manager (`EVPN-VIDs` allocator) | the bridge, as a VLAN tag |
| **VNI** | fabric-wide | the **user**, in `cudn.spec.network.evpn.*.vni` | the VXLAN header on the wire |
| **VRF** | node-local | ovnkube-node (`util.GetNetworkVRFName`) | the kernel routing table |

A common early mistake is to assume OVN-Kubernetes allocates VNIs. It does not:
the user chooses them, and the cluster manager only *reserves* them to enforce
uniqueness per VTEP (`reservedVNIs[vniKey{vtep, vni}]`). It allocates VIDs,
which the user never sees.

#### The device tree

One bridge and one VXLAN device **per VTEP**, shared by every network using
that VTEP. Per network, two SVIs and one OVS port.

```text
                        evbr-<vtep>      VLAN-aware bridge
                                         vlan_filtering 1, vlan_default_pvid 0
                                         created by: EVPN node controller via NDM
      ┌──────────────────────────────────────┬──────────────────────┐
      │                 │                    │                      │
 ovl2-blue          svl2-blue           svl3-blue              evx4-<vtep>
 (OVS internal      (L2 SVI,            (L3 SVI,               (one VXLAN netdev
  port on br-int,    vlan 2,             vlan 3,                external + vnifilter,
  pvid 2 untagged)   master vrf blue)    master vrf blue)       local <vtep ip>,
      │                                                         dstport 4789)
      │                                                               │
 iface-id = macvrf-<switch>                        bridge vlan tunnel mappings:
 binds the OVN logical switch port                   vid 2 -> vni 100   blue MAC-VRF
                                                     vid 3 -> vni 101   blue IP-VRF
                                                     vid 4 -> vni 200   red  MAC-VRF
                                                               │
                                                               ▼
                                                   UDP/4789 to remote VTEP IPs
```

#### Aside: what `pvid untagged` means, and the three kinds of VLAN attachment

`pvid untagged` appears all over this area, and it is two independent flags
that happen to be set together. Both describe a **port's VLAN membership** on a
VLAN-aware bridge, and they act in opposite directions:

| Flag | Direction | Rule |
|---|---|---|
| **pvid** (Port VLAN ID) | **ingress** | a frame arriving on this port with no VLAN tag is assigned this VLAN |
| **untagged** | **egress** | a frame in this VLAN leaving this port has its tag **stripped** |

Together they make an *access port*: whatever is on the far side is completely
unaware that VLANs exist. Drop either flag and it breaks differently — without
`pvid` an untagged incoming frame has no VLAN to belong to and is discarded,
because VLAN filtering is on; without `untagged` the frame would reach OVS
carrying an 802.1Q tag that OVS is not expecting.

On `ovl2-<net>` both are set, which is what makes the VLAN tag invisible
outside the bridge:

```text
          ovl2-blue (pvid 2, untagged)              evx4-<vtep> (tagged member)
 OVS  --> [untagged frame] --(pvid: tag 2)--> ... --(tunnel_info: 2 -> VNI 100)--> wire
 OVS  <-- [untagged frame] <--(untagged: strip 2)-- ... <--(VNI 100 -> vlan 2)---- wire
```

OVN emits an ordinary untagged frame; the bridge stamps it on the way in; the
tag exists only between `ovl2-` and `evx4-` *inside* `evbr-`; and it is removed
again before reaching OVS, or replaced by a VNI before reaching the wire. This
is the mechanism that makes "VLAN is the node-local name for a tenant"
literally true.

Three different VLAN attachments exist on this one bridge, and the code uses
all three. They are easy to conflate:

| What | Flags passed to `BridgeVlanAdd` | Role |
|---|---|---|
| `ovl2-` as a bridge port | `pvid=true, untagged=true, master=true` | access port, as above |
| `evx4-` as a bridge port | `pvid=false, untagged=false, master=true` | **tagged** member of every tenant VLAN — the tag is what `tunnel_info` converts into a VNI |
| the **bridge itself** | `self=true, master=false` | the "bridge self VLAN", which lets the bridge terminate that VLAN locally |

The SVIs are not bridge ports at all. `svl2-` and `svl3-` are VLAN **upper
devices** of the bridge — the equivalent of
`ip link add link evbr-<vtep> name svl3-blue type vlan id 3` — and they work
only *because* the bridge self VLAN exists. That is exactly why
`addVIDVNIMapping` adds the bridge self VID **last**, after the VXLAN-side VID,
the VNI filter and the tunnel info: once it is present, the whole mapping is
known to be complete, and orphan cleanup relies on that invariant.

#### Each device: who creates it, when, and what flows through it

All six are created by the **EVPN node controller** in
`node/controllers/evpn`, on the node itself. The links go through the netlink
device manager, which stamps each one with an `ovn-k8s-ndm:` alias so it will
never touch a device it did not create. `ovl2-` is the exception: it is created
through **both** libovsdb (the OVS port) and netlink (the bridge enslavement).

| Device | One per | Created by | Exists when | Deleted when |
|---|---|---|---|---|
| `evbr-<vtep>` | VTEP | `ensureDevices` | the VTEP resolves at least one of this node's addresses inside its CIDRs | the VTEP is deleted, or no address of any family remains |
| `evx4-<vtep>` | VTEP, IPv4 | `ensureVXLAN` | the VTEP has an **IPv4** address on this node | that address goes away — the controller explicitly deletes the device |
| `evx6-<vtep>` | VTEP, IPv6 | `ensureVXLAN` | the VTEP has an **IPv6** address on this node | as above |
| `svl2-<net>` | network | `reconcileSVIs` | the network has a **MAC-VRF** (`macVRFVID != 0`) | the network's last NAD is removed, or the VTEP is deleted |
| `svl3-<net>` | network | `reconcileSVIs` | the network has an **IP-VRF** (`ipVRFVID != 0`) | as above |
| `ovl2-<net>` | network | `ensureOVSPort` | the network has a **MAC-VRF** | as above |

Note that these are **independent** conditions. A Layer3 EVPN network gets only
`svl3-`; a Layer2 network with just a `macVRF` gets `svl2-` and `ovl2-`; a
Layer2 network with both gets all three.

And what actually moves through each one:

| Device | Egress — pod towards the fabric | Ingress — fabric towards the pod |
|---|---|---|
| `ovl2-<net>` | frames OVN sends out of the `macvrf-` logical switch port — i.e. everything with an unknown destination MAC — enter the bridge here and are tagged with the MAC-VRF VID by the port's `pvid` | bridged frames whose destination MAC the FDB maps to this port leave it **untagged** into `br-int`, where OVN delivers them to the pod |
| `svl2-<net>` | **nothing** | **nothing** |
| `svl3-<net>` | routed packets leave here, because the VRF route resolved to `dev svl3-<net>`; they enter the bridge tagged with the IP-VRF VID | decapsulated frames addressed to **this node's router MAC** are delivered here, and the kernel routes them in the VRF out of the management port into OVN |
| `evx4-` / `evx6-` | the **encapsulation point** for everything leaving the bridge toward a remote VTEP | the **decapsulation point**: UDP/4789 arrives from the underlay and the inner frame is injected into the bridge, in the VLAN derived from the VNI |

Five things about that table surprise people:

1. **`svl2-` carries no traffic at all.** It is a pure control-plane anchor: a
   device to hang neighbour entries on, so that zebra can originate Type-2
   MAC/IP routes for local pods and so that `neigh_suppress` has a table to
   answer ARP from. It has no IP address, because **OVN owns the pod's
   gateway**, not the SVI. That is also why the `DenyOnMACVRF-GatewayARP` and
   `-GatewayNS` ACLs exist: the gateway is reachable only locally, so an ARP
   for it must never leak into the fabric.
2. **`svl3-` does carry traffic**, and its MAC is the node's router MAC.
   `reconcileSVIs` creates it with no MAC and no IP, so the kernel assigns the
   MAC and FRR advertises it. See
   [5.7](#how-the-kernel-resolves-the-remote-router-mac).
3. **`evx4` versus `evx6` is about the outer header, not the pod's traffic.**
   The suffix is the family of the *underlay* VTEP address. An IPv6 pod frame
   is carried over `evx4-` quite happily if the node's VTEP address is IPv4.
   Two devices exist only when the underlay is dual-stack — and that is exactly
   when `Isolated: true` becomes necessary, to stop BUM arriving on one from
   being flooded out of the other.
4. **One VXLAN device carries everything.** The same `evx4-` carries bridged
   traffic (under an L2VNI) and routed traffic (under an L3VNI), for every
   tenant on that VTEP. The VNI is the only thing that differs between them.
5. **`ovl2-` is two things at once**, which is the whole reason it exists: an
   OVS internal port on `br-int` whose `iface-id` lets `ovn-controller` bind
   the `macvrf-<switch>` logical switch port to it, *and* a Linux bridge port
   on `evbr-<vtep>`, added as an access port with `pvid untagged` on the
   MAC-VRF VID. It is the literal stitch between the OVS datapath and the
   kernel datapath. A Layer3 EVPN network has no such stitch — its traffic
   reaches the kernel through the management port instead.

On naming: all six fall back when the name would exceed the 15-byte interface
limit. VTEP-derived names hash (`evbr.a3f2b1c9`), network-derived names use the
network ID (`svl3.42`), and the CUDN name is only used for cluster-scoped UDNs.
The separator differs between the two forms — `-` for names, `.` for hashes and
IDs — so the two can never collide.

#### Why a VLAN tag at all

Linux offers two ways to run VXLAN:

| Approach | Devices for 1000 networks | How the VNI is chosen |
|---|---|---|
| one VXLAN netdev per VNI | 1000 netdevs | baked into the device |
| **Single VXLAN Device (SVD)** | **1** netdev | the VLAN tag on the bridge selects it |

OVN-Kubernetes uses SVD. So inside the node, "which tenant" is expressed as a
**VLAN tag**; on the wire it is expressed as a **VNI**; and the bridge VLAN
tunnel mapping is the translation table between the two:

> **VLAN is the node-local name for a tenant. VNI is the fabric-wide name. The
> `vid → vni` mapping on the VXLAN port is the dictionary.**

Now decision 9 makes sense. Every node must translate "blue MAC-VRF" into VNI
100, and the device model gets there via the VID. Making the VID identical
cluster-wide keeps the NAD netconf (`evpn.macVRF.vid`) a single source of truth
that every node reads. The cost is the 4093 ceiling.

Two implementation details that follow directly from the model, both of which
have caught people out:

- The VXLAN bridge port is set `isolated on`. In dual-stack there are two VXLAN
  devices (`evx4-` and `evx6-`) on the same bridge; without isolation, BUM
  traffic arriving on one would be flooded out the other and loop between
  VTEPs.
- The mapping is programmed in a fixed order — VXLAN-side VID, VNI filter,
  tunnel info, and the bridge `self` VID **last** — so that the existence of a
  bridge self VLAN implies a complete mapping. Orphan cleanup relies on that
  invariant.

#### What a VXLAN "tunnel" actually is

Nothing. There is no tunnel object anywhere in the kernel.

This trips up almost everybody, because "tunnel" suggests something like a GRE
or IPsec tunnel: a device per peer, a handshake, state, keepalives. VXLAN has
none of that. It is **stateless encapsulation, decided per packet by table
lookups**. Two nodes "have a tunnel" only in the sense that each knows the
other's VTEP address and will encapsulate toward it.

| What people expect | What is actually there |
|---|---|
| a device per remote peer | **one** VXLAN netdev per node per address family, `evx4-<vtep>` / `evx6-<vtep>` |
| a device per VNI | one netdev for **all** VNIs — that is what SVD means |
| a session or handshake | nothing; the first packet is just encapsulated and sent |
| tunnel state to go down | no state to lose; if a peer disappears, BGP withdraws its routes and the lookup tables empty out |

What is on the wire, for an IPv4 underlay:

```text
| outer Eth | outer IP   | UDP        | VXLAN    | original inner Ethernet frame |
|  14 bytes | 20 bytes   | 8 bytes    | 8 bytes  |  the pod's actual frame       |
|           | src=VTEP A | dport=4789 | VNI      |  pod MACs, pod IPs, payload   |
|           | dst=VTEP B | sport=hash | 24 bits  |                               |
```

Three details to notice:

- The **outer IP addresses are node addresses**. The encapsulated packet is
  routed across the fabric like any other packet, which is why the VTEP `/32`s
  have to be advertised in the underlay — see
  [below](#where-the-vtep-address-comes-from).
- The **UDP source port is a hash of the inner flow**. That is the only reason
  there is a UDP header at all for a protocol with no concept of ports: it
  gives the fabric entropy so ECMP can spread tunnelled traffic over multiple
  links.
- The payload is a **complete Ethernet frame**, inner MACs included. That is
  what lets a MAC-VRF carry a real Layer2 domain across the fabric.

The port is `config.DefaultVXLANPort` (4789) and the netdev's MTU comes from
`config.Default.MTU` (1400 by default). Encapsulation costs 50 bytes on an
IPv4 underlay, so MTU is the usual first suspect when large packets fail and
small ones do not.

#### Where encapsulation and decapsulation happen

In the **Linux kernel**, on the host network stack, by the VXLAN netdev that is
a bridge port on `evbr-<vtep>`. Not in OVS, not by OVN, not by FRR. This is the
mechanical root of decision 6 in [Part 3](#part-3-why-the-design-looks-like-this):
in shared gateway mode the frame never reaches the host stack, so there is no
point at which this device could see it.

The device is created with these settings
(`node/controllers/evpn/evpn_node_controller.go`, `ensureVXLAN`):

| Setting | Value | What it means here |
|---|---|---|
| `FlowBased` (`ip link ... external`) | true | the device has **no VNI and no remote of its own**; both come per packet from metadata and the FDB |
| `VniFilter` | true | on ingress, accept only VNIs that have been configured |
| `SrcAddr` | the node's VTEP IP | the outer source address |
| `VLANTunnel` (bridge port) | true | translate between the VLAN tag and tunnel metadata |
| `Learning` (bridge port) | **false** | the FDB is never populated by observing traffic — only by FRR |
| `NeighSuppress` (bridge port) | true | answer ARP/ND from the neighbour table instead of flooding |

Now the mechanism. **Egress is two independent lookups:**

```mermaid
flowchart TB
    A["frame from the pod arrives on ovl2-blue<br/>access port, pvid 2, untagged"] --> B["bridge tags it internally: VLAN 2"]
    B --> C["LOOKUP A — FDB, scoped to VLAN 2<br/>destination MAC -> egress port evx4- AND remote VTEP IP<br/>written by zebra from a Type-2 route"]
    B --> D["LOOKUP B — VLAN to tunnel_info mapping<br/>VID 2 -> VNI 100<br/>because the port has vlan_tunnel on"]
    C --> E["VXLAN device builds the outer headers<br/>src = SrcAddr, dst = from lookup A, VNI = from lookup B"]
    D --> E
    E --> F["normal routing in the main table sends the<br/>UDP packet to the remote VTEP"]
```

> **The thing to unlearn: there is no VNI device, and traffic does not "flow
> into a VNI".** Traffic flows into a **VLAN on a bridge**. The VNI is a label
> written at encapsulation time, chosen by the VLAN tag. The peer is chosen
> separately, by the FDB. Say it as a sentence:
> **the VLAN selects the VNI, the FDB selects the peer.**

**Decapsulation is the mirror image:**

1. A UDP packet to port 4789 arrives on the node's underlay interface and is
   matched to the VXLAN device by its local address and port.
2. `VniFilter` accepts it only if the VNI is one we configured.
3. The same mapping, read backwards, turns VNI 100 into VID 2, and the inner
   frame enters the bridge tagged VLAN 2.
4. An FDB lookup in VLAN 2 finds the destination MAC on `ovl2-<net>` — a
   *static* entry written by the EVPN pod controller for the local pod — and
   the frame leaves untagged into `br-int`, where OVN delivers it.

Note what is *not* in that list: no decision about which tenant this traffic
belongs to beyond the VNI→VID mapping, and no per-peer state consulted at all.

#### The FDB: what it is, and who writes it

Lookup A above is the **FDB** — the *forwarding database*, the bridge's
MAC-address table. It is the single most important data structure in the EVPN
datapath, so it is worth understanding properly.

**What it is in general.** Every Ethernet bridge keeps a table mapping a
destination MAC address to the port it should be sent out of. On an ordinary
bridge this table is built by **learning**: the bridge watches the source MAC
of every frame that arrives on a port, concludes "that MAC is reachable via
this port", and writes an entry with an ageing timer (300 s by default). If a
destination MAC is not in the table, the bridge floods the frame out every
port and lets the reply teach it the answer.

**Two twists make it work for EVPN:**

| Twist | Effect |
|---|---|
| The bridge is **VLAN-aware** (`vlan_filtering 1`) | entries are keyed on **(MAC, VLAN)**, not just MAC. Two tenants can use the same MAC address and stay separate |
| An entry on a **VXLAN** port carries an extra field, `dst` | it names the remote **VTEP IP**. This is why lookup A returns *both* the egress port and the peer to encapsulate toward — that information lives in the FDB entry itself, not in any tunnel configuration |

**And one decision changes everything:** `Learning` is **false** on the VXLAN
port. The data plane never teaches the bridge anything. Every entry is put
there deliberately, by one of exactly two writers:

| Entry | Lives on | Written by | When | Flags |
|---|---|---|---|---|
| a **local pod's** MAC | the OVS access port `ovl2-<net>`, in the MAC-VRF VLAN | **ovnkube-node**, EVPN pod controller | the local pod's `k8s.ovn.org/pod-networks` annotation appears | `NTF_MASTER` + `NUD_NOARP` — what `bridge fdb` calls `master static` |
| a **remote pod's** MAC, with `dst = <remote VTEP>` | the VXLAN port `evx4-<vtep>` | **zebra**, from a received Type-2 route | the route arrives | `extern_learn` |
| the **BUM flood list**, zero-MAC entries with `dst = <remote VTEP>` | the VXLAN port, one per remote VTEP per VNI | **zebra**, from received Type-3 routes | the route arrives | `self` |
| a remote **router MAC**, with `dst = <remote VTEP>` | the VXLAN port, in the IP-VRF's VNI | **zebra**, for symmetric IRB | a remote VTEP appears in the L3VNI | `extern_learn` |

So the FDB is a **projection of two sources**: local endpoint facts written by
ovnkube-node, and remote endpoint facts written by FRR from BGP. Nothing else
should ever appear in it. If you see an entry in `bridge fdb show` that neither
the pod controller nor FRR put there, something is wrong — that is the
invariant the whole EVPN design rests on.

**Why the local entry must be `static`.** The comment on `ensurePodNeighbors`
states the reason directly: a learned entry would **age out** after five
minutes of silence from the pod. Zebra would see the MAC disappear, conclude
the endpoint is gone, and withdraw its Type-2 route — blackholing a perfectly
healthy pod. `static` entries never age.

Note the asymmetry in the flags, because it catches people reading the code:
the **FDB** entry is `NUD_NOARP` (`static`), while the **neighbour** entry the
same function writes is `NUD_PERMANENT` (`nud permanent`). Different tables,
different kernel conventions, same intent: "this is ours, never expire it".

```bash
bridge fdb show br evbr-<vtep>          # everything
bridge fdb show br evbr-<vtep> | grep static       # what we wrote
bridge fdb show br evbr-<vtep> | grep extern_learn # what FRR wrote
bridge vlan tunnelshow                   # the VID to VNI dictionary
ip neigh show dev svl2-<net>             # the companion neighbour table
```

#### From an FDB entry to a BGP route, and back

This is the round trip that makes EVPN work, and the place where the division
of labour between OVN-Kubernetes and FRR is clearest. **Nothing in
OVN-Kubernetes advertises a pod.** The pod controller writes two kernel
entries; zebra notices them; bgpd turns them into routes.

```mermaid
sequenceDiagram
    autonumber
    participant PC as EVPN pod controller (node 1)
    participant K1 as kernel on node 1
    participant Z1 as zebra / bgpd on node 1
    participant Z2 as zebra on node 2
    participant K2 as kernel on node 2
    PC->>K1: FDB: pod MAC on ovl2-blue, vlan 2, master static
    PC->>K1: neigh: pod IP to pod MAC on svl2-blue, nud permanent
    Note over Z1: both entries are flagged as LOCAL,<br/>so this node owns the endpoint
    Z1->>Z2: Type-2 MAC route, and Type-2 MAC+IP route
    Z2->>K2: FDB: pod MAC on evx4-, dst = node 1 VTEP, extern_learn
    Z2->>K2: neigh: pod IP to pod MAC on svl2-blue, extern_learn
    Note over K2: flagged REMOTE, so node 2 does not re-originate
```

The **flags are the entire mechanism**. They are how a node tells "an endpoint
I am responsible for" apart from "an endpoint I heard about":

| Flag | Means | Consequence |
|---|---|---|
| `static` / `permanent` | locally owned | zebra originates a Type-2 route for it |
| `extern_learn` | learned from BGP | zebra installs it for forwarding but **does not re-originate** it |

Without that distinction every node would re-advertise every MAC it learned,
and the fabric would fill with duplicate routes.

Three consequences fall out of this design:

- **Deletion is symmetric.** When the pod goes away, the pod controller removes
  its two entries, zebra sees the local endpoint disappear, and bgpd withdraws
  the routes. Remote nodes delete their `extern_learn` entries. There is no
  "withdraw" API in OVN-Kubernetes — removing kernel state *is* the withdrawal.
- **MAC mobility is a race resolved by sequence number.** If the same MAC shows
  up as local on another node, that node originates a Type-2 with a higher
  sequence number and wins.
- **Live migration has to be ordered carefully.** During a migration the same
  MAC is briefly legitimate on two nodes. If the target programmed its
  `permanent` entries while zebra still held `extern_learn` entries from the
  source's Type-2 route, the two would overwrite each other. So
  `shouldEnsureNeighbors` waits until the target domain is ready — by which
  point the source has withdrawn and the `extern_learn` entries are gone — and
  `podNeedsUpdate` fires on migration-status changes even for non-local pods so
  the source re-evaluates and deletes. The code comments at
  `evpn_pod_controller.go` state exactly this.

#### BUM traffic, and why you rarely see it

Broadcast, unknown unicast and multicast have no single FDB entry to match, so
lookup A fails. The kernel then falls back to the **flood list**: zero-MAC FDB
entries (`00:00:00:00:00:00 dev evx4-... dst <remote vtep>`), one per remote
VTEP per VNI, installed by zebra from Type-3 routes. One copy is sent to each
peer — **head-end replication**. No multicast group is configured on the
device.

In practice this path is quiet, for two reasons that are both deliberate:

- `NeighSuppress` means ARP and ND are answered locally from the neighbour
  table that Type-2 MAC/IP routes populate, so the most common broadcast never
  floods at all.
- Unknown unicast is rare too, because every remote pod MAC is already in the
  FDB from a Type-2 route before any traffic is sent to it.

And for the dual-stack case, `Isolated: true` on the VXLAN ports stops BUM
arriving on `evx4-` from being flooded back out of `evx6-`, which would
amplify into a loop between VTEPs.

#### Where the VTEP address comes from

The `VTEP` CRD does not contain an address. It contains **CIDRs**, and each
node discovers which of its own addresses falls inside them:

```mermaid
sequenceDiagram
    autonumber
    participant U as admin
    participant API as apiserver
    participant EN as EVPN node controller
    participant VC as VTEP controller (CM)
    participant RC as RA controller (CM)
    U->>API: VTEP {cidrs: [100.64.0.0/24], mode: Unmanaged}
    VC->>API: add finalizer, Accepted=False AllocationFailed
    EN->>EN: discoverUnmanagedVTEPIPs: which node address is in 100.64.0.0/24?
    Note over EN: keep the annotated IP if still valid,<br/>else filter out keepalived VIPs and secondaries,<br/>then lowest address wins for determinism
    EN->>API: node annotation k8s.ovn.org/vteps = {"vtep":{"ips":["100.64.0.1"]}}
    API-->>VC: node annotation changed
    VC->>API: Accepted=True Allocated
    API-->>RC: node annotation changed -> ReconcileAll
    RC->>API: FRRConfiguration now advertises 100.64.0.1/32 and accepts peers' /32s
```

The last step is easy to miss and important: **the VTEP address itself must be
routable in the underlay**, or the VXLAN packets have nowhere to go. So the RA
controller adds the node's VTEP address as a `/32` (or `/128`) host route to
the default-VRF router's `prefixes` and `toAdvertise`, and adds a `toReceive`
selector for the VTEP CIDRs so the node learns everyone else's. The EVPN
overlay rides on an underlay that the same feature set is responsible for
building.

### 5.6 Packet walk: pod to pod across nodes, Layer2 EVPN

```mermaid
sequenceDiagram
    autonumber
    participant A as pod A on node 1
    participant OVN1 as OVN on node 1
    participant BR1 as evbr-vtep on node 1
    participant VX as VXLAN
    participant BR2 as evbr-vtep on node 2
    participant OVN2 as OVN on node 2
    participant B as pod B on node 2
    A->>OVN1: frame to B's MAC
    Note over OVN1: B has no logical switch port here —<br/>remote pods are not created for EVPN.<br/>MAC is unknown, so it goes to the<br/>macvrf port with addresses=["unknown"]
    OVN1->>BR1: out ovl2-blue, tagged vlan 2
    Note over BR1: FDB has B's MAC pointing at the remote VTEP,<br/>installed by zebra from a Type-2 route
    BR1->>VX: encapsulate, vid 2 -> vni 100, dst = node 2 VTEP
    VX->>BR2: decapsulate, vni 100 -> vid 2
    Note over BR2: B's MAC is a static FDB entry on ovl2-blue,<br/>programmed by the EVPN pod controller
    BR2->>OVN2: into br-int on the macvrf port
    OVN2->>B: delivered
```

Two design points visible in this walk:

- **`addresses: ["unknown"]` on the MAC-VRF logical switch port** is the whole
  trick. OVN forwards any frame whose destination MAC it does not know to that
  port. Since remote pods have no LSP, every remote MAC is unknown, so
  everything destined off-node automatically leaves into the EVPN bridge, where
  the kernel FDB — populated by FRR — picks the right tunnel. No per-remote-pod
  state in OVN at all. That is why [14](14-ovnkube-controller-evpn-topology.md)
  warns that an isolation test expecting a drop for an unknown MAC must account
  for the fabric path.
- **ARP never floods.** The bridge has `neigh_suppress on`, so it answers from
  the neighbour table populated by Type-2 MAC/IP routes. Two extra drop ACLs
  (`DenyOnMACVRF-GatewayARP` / `-GatewayNS`) stop a pod's ARP for its *gateway*
  from leaking into the fabric, because the gateway is only reachable locally.

### 5.7 Packet walk: pod to external, Layer3 EVPN (symmetric IRB)

```mermaid
flowchart LR
    POD["pod A"] --> OVN["OVN: node switch -> cluster router -> gateway router"]
    OVN --> MP["management port ovn-k8s-mp&lt;id&gt;<br/>local gateway mode"]
    MP --> VRF["kernel VRF 'blue'"]
    VRF --> RT["route 10.1.0.0/24 via &lt;remote VTEP&gt; dev svl3-blue<br/>installed by zebra from a Type-5 route"]
    RT --> VX["evx4-&lt;vtep&gt;: encapsulate with the IP-VRF VNI<br/>and the remote router MAC"]
    VX --> FAB["fabric"]
```

Return traffic arrives on the L3 VNI, is routed inside VRF `blue` to the
management port, and OVN delivers it to the pod. No SNAT is applied, because
the network is advertised.

#### What is different from the bridged case

The encapsulation machinery is identical to
[5.6](#56-packet-walk-pod-to-pod-across-nodes-layer2-evpn) — same bridge, same
VXLAN device, same two lookups. Only the inputs change, and they change in two
ways that matter:

| | Bridged (MAC-VRF, 5.6) | Routed (IP-VRF, symmetric IRB) |
|---|---|---|
| Frame enters the bridge from | `ovl2-<net>`, the OVS access port | `svl3-<net>`, the L3 SVI — because the kernel **routed** it there |
| VLAN, and therefore VNI | the MAC-VRF's VID → L2VNI (e.g. 2 → 100) | the **IP-VRF's** VID → L3VNI (e.g. 3 → 101) |
| Inner destination MAC | the **destination pod's** MAC | the **remote router's** MAC |
| Inner TTL | untouched — it is bridging | decremented — it is routing |
| Needs a MAC-VRF on the far side | yes | **no** |

The third row is the one to internalise. **For routed traffic the destination
pod's MAC never appears on the wire.** The far side receives a frame addressed
to its own router MAC, decapsulates it, sees it is addressed to the router,
and routes the inner packet in the IP-VRF. That is precisely what distinguishes
routing from bridging in this model — and it is why a Layer3 EVPN network needs
no MAC-VRF, no `ovl2-` port and no per-pod FDB entries at all.

#### How the kernel resolves the remote router MAC

Three tables have to agree for that one packet to leave, and **zebra populates
all three** from the EVPN routes it receives:

```mermaid
flowchart TB
    A["1. VRF route table for 'blue'<br/>10.1.0.0/24 via &lt;remote VTEP IP&gt; dev svl3-blue<br/>from a Type-5 route"] --> B["2. neighbour table on svl3-blue<br/>&lt;remote VTEP IP&gt; to &lt;remote router MAC&gt;<br/>extern_learn"]
    B --> C["3. FDB on evx4-, in the IP-VRF VLAN<br/>&lt;remote router MAC&gt; dst = &lt;remote VTEP IP&gt;<br/>extern_learn"]
    C --> D["encapsulate: VNI 101, outer dst = remote VTEP"]
```

Read it as the normal Linux send path, which is exactly what it is: *route*
gives a next hop and an output device, *neighbour* turns the next hop into a
destination MAC, *FDB* turns that MAC into an egress port and — because the
port is a VXLAN device — a remote VTEP. Nothing EVPN-specific happens in the
kernel at all; EVPN's entire contribution is that **BGP filled in the tables
instead of ARP and MAC learning.**

**Where the local router MAC comes from.** It is simply the MAC address of
`svl3-<net>`. `reconcileSVIs` creates that SVI with a name, a VLAN ID and a
master VRF — and deliberately **no MAC and no IP**, so the kernel assigns one.
FRR picks it up and advertises it to peers as this node's router MAC for the
L3VNI. The SVI existing and being stable is therefore a correctness
requirement, not just plumbing: if it were recreated, the node's router MAC
would change and every peer would have to relearn it.

Verify the chain on a live node, in order:

```bash
ip route show vrf blue                        # 1. did the Type-5 route land?
ip neigh show dev svl3-blue                   # 2. do we know the remote router MAC?
bridge fdb show br evbr-<vtep> | grep <rmac>  # 3. do we know which VTEP it is behind?
vtysh -c "show evpn rmac vni <l3vni>"         # FRR's view of 2 and 3
vtysh -c "show evpn next-hops vni <l3vni>"
```

#### Why "symmetric"

Because both directions traverse an IP-VRF and use the **same** L3VNI. The
packet is routed out of the source IP-VRF, carried under the L3VNI, and routed
into the destination IP-VRF. The alternative — asymmetric IRB, where the
ingress node routes and the egress node only bridges — requires every node to
hold every destination MAC-VRF, which does not scale. Symmetric IRB is the
reason a Layer3 EVPN network's per-node state is proportional to the number of
**subnets** it talks to, not the number of remote **pods**.

### 5.8 Who creates what, and when

The single table to come back to. "Trigger" is the event that causes creation;
"removed when" is the event that causes deletion.

#### Interfaces and VRFs

| Artifact | Created by | Trigger | Removed when |
|---|---|---|---|
| VRF device (`<cudn>` or `mp<id>-udn-vrf`) | ovnkube-node → VRF manager | a primary UDN is rendered on the node — **regardless of BGP** | network gone; also `vrfManager.Repair` deletes unknown VRFs at startup |
| management port enslaved to the VRF | ovnkube-node | same as above; it is the VRF's only slave by default | with the VRF |
| Uplink gateway interface enslaved to the VRF | ovnkube-node | network advertised **only in its own VRF** and the Uplink feature is on | advertisement state flips |
| `evbr-<vtep>` bridge | ovnkube-node EVPN controller → netlink device manager | VTEP exists and a node address falls inside its CIDRs | VTEP deleted, or no address of any family remains |
| `evx4-<vtep>` / `evx6-<vtep>` VXLAN | same | per address family present on the VTEP | that family disappears, or VTEP deleted |
| `vid → vni` mappings | same | a network referencing this VTEP appears | its last NAD is removed |
| `svl2-<net>` / `svl3-<net>` SVIs | same | the network has a MAC-VRF / IP-VRF | last NAD removed, or VTEP deleted |
| `ovl2-<net>` OVS internal port | same, via libovsdb + netlink | the network has a MAC-VRF | same |
| logical switch port `macvrf-<switch>` | **ovnkube-controller** | EVPN Layer2 switch initialisation | network deleted, with the switch |

Note the split on the last two rows: ovnkube-controller creates the *logical*
port in nbdb, ovnkube-node creates the *physical* OVS port and sets its
`iface-id` to the logical port's name. The two processes never talk; the name
is a deterministic function of the switch name on both sides, and
`ovn-controller` binds them when the `iface-id` matches.

#### Host rules and flows

| Artifact | Created by | Trigger | Removed when |
|---|---|---|---|
| VRF routes: service CIDRs, masquerade IP, cluster subnet, `unreachable default` | ovnkube-node (`computeRoutesForUDN`) | network added to the node | network removed |
| VRF **default route** | ovnkube-node | present unless `advertised && !advertisedToDefaultVRF` | **removed** on flip to VRF-Lite or EVPN; restored on flip back |
| `ip rule` prio 2000 `from fwmark`, `to masquerade IP` | ovnkube-node → rule manager | always, per network | network removed |
| `ip rule` prio 2000 `to <subnet>` | ovnkube-node | only when advertised **to the default VRF** | advertisement state flips |
| nftables `ovn-kube-pod-subnet-masq` rules | ovnkube-node | rebuilt whenever the advertised state toggles | — |
| nftables `udn-bgp-drop` chain + sets | ovnkube-node | chain at startup; set elements when `isNetworkAdvertised` | elements removed on flip; chain persists |
| OpenFlow prio 300 / 104 / 550 on breth0 | ovnkube-node (`bridgeconfig`) | flow cache rebuild after `netConfig.Advertised` changes | same |
| FDB + neighbour entries per local pod | ovnkube-node EVPN **pod** controller | local pod's `k8s.ovn.org/pod-networks` annotation appears | pod deleted or completed; or it is the source of a live migration whose target is ready |

#### OVN and fabric state

| Artifact | Created by | Trigger | Removed when |
|---|---|---|---|
| conditional SNAT rows | ovnkube-controller | node sync, and every advertisement flip | flip back, or network deleted |
| isolation pass ACL + port group membership | ovnkube-controller | network advertised **and** mode is `strict` | flip, or mode is `loose` |
| imported `LogicalRouterStaticRoute` | ovnkube-controller route import | see [5.9](#59-routes-who-adds-them-who-removes-them-and-when) | the route leaves the kernel table |
| generated `FRRConfiguration` | ovnkube-cluster-manager | RA reconcile | RA deleted, node excluded, or validation withdraws the node |
| EVPN VID allocation | ovnkube-cluster-manager CUDN controller | CUDN NAD render | CUDN deleted |
| `k8s.ovn.org/vteps` annotation | ovnkube-node EVPN controller | address discovery succeeds | VTEP deleted |
| kernel routes `proto bgp` | **FRR / zebra** | a BGP UPDATE is accepted | withdrawn, or session down |
| FDB / neighbour `extern_learn` entries | **FRR / zebra** | a remote Type-2 route arrives | route withdrawn, or MAC mobility moves it |

A useful mental rule: **ovnkube-node owns the devices and the facts about local
endpoints; FRR owns the conversion of those facts into routes, and of remote
routes back into kernel state.** The pod controller does not advertise
anything — it writes an FDB entry and a neighbour entry, zebra notices, and
bgpd originates the Type-2. In the other direction, nothing in OVN-Kubernetes
installs a learned route into the kernel; zebra does, and we only *read* it.

### 5.9 Routes: who adds them, who removes them, and when

The "when" column is the one that matters for debugging, because almost every
"it works but takes a while" report lands on one of these rows.

| Route | Added by | **When, exactly** | Removed by | When |
|---|---|---|---|---|
| Our pod subnet, advertised to the fabric | FRR, from the generated `FRRConfiguration`'s `toAdvertise` | after: RA accepted → objects written → frr-k8s merges and reloads FRR. Not instant, and **not confirmed by the RA status** | FRR | RA deleted, node withdrawn by validation, or node removed |
| Our VTEP `/32` | same | as soon as any selected network is EVPN and the node is annotated | same | VTEP or RA gone |
| Fabric route → kernel table | zebra | on receipt of the BGP UPDATE, subject to the `toReceive` filter on the neighbour | zebra | on withdraw, or when the session drops |
| Fabric route → OVN gateway router (LRSR) | ovnkube-controller route import | **500 ms after** the first netlink event for that table, then a full dump-and-diff | same | the next sync, once the route is gone from the kernel dump |
| Remote host subnet in an EVPN IP-VRF | zebra, from a Type-5 route | on receipt; installed in the VRF table via `svl3-<net>` | zebra | on withdraw |
| Remote pod MAC / IP in an EVPN MAC-VRF | zebra, from a Type-2 route | on receipt; FDB entry plus neighbour entry | zebra | on withdraw, or superseded by a higher MAC mobility sequence |
| VRF default route | ovnkube-node | on network add, and restored when the network flips to "not advertised" or "advertised to default VRF" | ovnkube-node | on flip to VRF-Lite or EVPN |
| Remote node host subnets (no-overlay) | zebra, as plain unicast | once the full mesh or the fabric sessions come up | zebra | session down |

#### Why route import waits 500 ms and then re-reads everything

```mermaid
sequenceDiagram
    autonumber
    participant Z as zebra
    participant K as kernel table
    participant RI as route import controller
    participant NB as nbdb
    Z->>K: install 50 routes, proto bgp
    K-->>RI: netlink event (first of many)
    Note over RI: ReconcileAfter(network, 500ms)<br/>the workqueue coalesces the rest
    RI->>K: full filtered dump of the table
    RI->>NB: list LRSRs owned by "RouteImport" on GR_<net>_<node>
    Note over RI: set difference both ways
    RI->>NB: one transaction: add the new, delete the stale
```

Two design choices, both deliberate:

- **Coalescing (500 ms).** A peer reset re-sends every route. Without
  coalescing that is one sync per route. The workqueue de-duplicates the key,
  so a burst becomes one sync.
- **Full dump, not incremental.** The netlink event is used *only to decide
  which network to re-sync*; the kernel dump is the source of truth. Netlink
  events can be lost when the buffer overflows, and an incremental applier
  would then drift forever. An interrupted dump aborts the sync rather than
  applying a partial set.

The filtering rules are short and all have reasons:

| Rule | Why |
|---|---|
| only `proto bgp` routes | we must not import the node's own static or connected routes into OVN |
| skip destinations inside the network's own subnets — **except for no-overlay** | a route reflector will happily re-advertise our own pod subnets back to us; importing those would route a node's own pods via the fabric. For no-overlay that is precisely what we *do* want |
| skip routes with no gateway | a directly-connected route has no next hop for OVN to use |
| with an Uplink, keep only next hops on the Uplink bridge | the gateway router is attached only to that bridge, so other next hops are unreachable from it |

---

## Part 6 — Workflows, as sequence diagrams

Five of the eleven traced workflows in [17](17-end-to-end-workflows.md),
simplified. Each one ends with a note on *why* the ordering is what it is.

They are presented in the order of the reasoning in
[Part 3](#how-the-three-features-compose) — BGP alone, then each of its two
branches — so the labels (W1, W9, W4…) follow page 17's catalogue rather than
the order here.

### W1 — Advertise the default network

The simplest complete path, and the one to run first in a kind lab.

```mermaid
sequenceDiagram
    autonumber
    participant U as admin
    participant API as apiserver
    participant RC as RA controller (CM)
    participant FK as frr-k8s / FRR
    participant NM as network manager
    participant ZC as ovnkube-controller
    participant ND as ovnkube-node
    U->>API: RouteAdvertisements {DefaultNetwork, PodNetwork, selector name=receive-all}
    RC->>RC: resolve NADs, nodes and templates
    RC->>API: one FRRConfiguration per node, toAdvertise = that node's host subnet
    RC->>API: NAD annotation k8s.ovn.org/route-advertisements = ["default"]
    RC->>API: RA status Accepted=True
    API-->>FK: merge with the user template, reload — the node advertises its /24
    API-->>NM: NAD annotation changed -> NetInfo advertised maps
    NM->>ZC: Reconcile: SNAT becomes conditional on ip4.dst == $node-ips
    NM->>ND: Reconcile: bridge flows 300/104, nftables masquerade narrowed
```

**Why this order.** The RA controller writes the FRR objects *and* the NAD
annotation in the same reconcile, but they travel to different consumers by
different paths. There is no barrier between "FRR is now advertising" and "the
datapath is ready to receive" — they converge independently. A brief window
where the fabric has the route but the node has not yet installed the
priority-300 flow is normal and self-correcting.

### W9 — No-overlay, from config to datapath

The first branch. Note how little of it is new machinery: no new devices, no
new CRD, just BGP arranged so that every node learns every other node's host
subnet.

```mermaid
sequenceDiagram
    autonumber
    participant CFG as config
    participant MB as managed BGP controller (CM)
    participant RC as RA controller (CM)
    participant FK as frr-k8s / FRR
    participant ZC as ovnkube-controller
    participant ND as ovnkube-node
    CFG->>MB: transport=no-overlay, routing=managed, [bgp-managed]
    MB->>MB: ensureBaseFRRConfiguration: every node's InternalIPs as neighbors
    MB->>RC: template ovnk-managed-bgp + RA ovnk-managed-bgp-default
    RC->>FK: per-node objects: self-peer removed, prefixes = this node's host subnet
    Note over RC,FK: toReceive allows each pod subnet with ge = le = hostSubnetLength<br/>this is what lets node A accept node B's /24 out of a /16
    FK->>FK: N-1 iBGP sessions per node — each node learns every other node's /24
    ZC->>ZC: hasInterconnectTransport() false: no transit switch, no remote pod LSPs
    ZC->>ZC: GR routes only THIS node's host subnet to the distributed router
    ND->>ND: masquerade rules per outbound-snat
```

With `routing: unmanaged` the first three steps are the administrator's job
instead — the fabric supplies the sessions and the admin writes the template
and the RA. Everything from step 4 onward is identical.

**Why the `ge = le = hostSubnetLength` filter is the crux.** Every node
advertises a `/24` carved out of the same cluster `/16`. Without an exact
prefix-length match, a node would either accept the whole `/16` (and blackhole
its own pods through the fabric) or accept nothing. This one filter is what
makes native east/west routing safe, and it is also why route import
deliberately does **not** ignore pod subnets for no-overlay networks — here,
the cluster's own subnets arriving over BGP are precisely the routes you want.

### W4 — An EVPN CUDN from scratch

```mermaid
sequenceDiagram
    autonumber
    participant U as admin
    participant API as apiserver
    participant EN as EVPN node controller
    participant VC as VTEP controller (CM)
    participant CC as CUDN controller (CM)
    participant RC as RA controller (CM)
    participant ZC as ovnkube-controller
    participant FK as frr-k8s / FRR
    U->>API: VTEP {cidrs, Unmanaged}
    EN->>API: node annotation k8s.ovn.org/vteps
    EN->>EN: create evbr- and evx4- (no mappings yet)
    VC->>API: VTEP Accepted=True
    U->>API: RouteAdvertisements {targetVRF: auto, selector evpn=enabled}
    RC->>API: Accepted=False ConfigurationPending — no networks selected
    U->>API: CUDN {Layer2, transport EVPN, macVRF vni 100, ipVRF vni 101}
    CC->>CC: validate flag, local gateway, VTEP accepted — allocate VIDs 2 and 3
    CC->>API: NAD with transport=evpn and the VIDs
    RC->>API: per-node FRRConfiguration: VTEP /32, vrf router, raw l2vpn evpn
    RC->>API: NAD annotation, RA Accepted=True
    CC->>API: TransportAccepted=True
    API-->>EN: reconcile VTEP: vid->vni mappings, svl2-, svl3-, ovl2-
    API-->>ZC: Layer2 switch with the macvrf port, ARP/NS deny ACLs, no transit switch
    API-->>FK: reload: advertise-all-vni, Type-3 for VNI 100, Type-5 for the subnet
```

**Why this order.** It is not actually an order — it is a convergence. Create
the CUDN before the RA and you get the same end state by a different path,
because the RA notifier re-queues the CUDN and the NAD event re-queues the RA.
The `ConfigurationPending` status in step 6 is not an error; it is the system
honestly reporting that it is waiting for something that has not been created
yet.

### W5 — A pod appears on an EVPN network

This is the per-pod hot path, and the reason EVPN scales with pods.

```mermaid
sequenceDiagram
    autonumber
    participant CNI as CNI / ovnkube-controller
    participant API as apiserver
    participant EP as EVPN pod controller
    participant K as kernel
    participant Z as zebra / bgpd
    participant FAB as fabric
    CNI->>API: pod annotation k8s.ovn.org/pod-networks with MAC and IPs
    API-->>EP: podNeedsUpdate — resolve the namespace's primary NAD
    EP->>K: bridge fdb add <mac> dev ovl2-blue vlan 2 master static
    EP->>K: ip neigh add <ip> lladdr <mac> dev svl2-blue nud permanent
    K-->>Z: zebra observes a local MAC on VNI 100 and a neighbour on the SVI
    Z->>FAB: Type-2 MAC route, and Type-2 MAC/IP route
```

**Why `nud permanent` and `master static`.** They stop the kernel from ageing
the entries out, and they mark them as locally owned so zebra treats them as
*local* endpoints to originate routes for, rather than as learned state. During
a KubeVirt live migration the same MAC briefly exists on two nodes; the target
only programs its entries once the target domain is ready, because zebra's
`extern_learn` entries from the remote Type-2 route would otherwise overwrite
the permanent ones.

### W6 — A route is learned from the fabric

```mermaid
sequenceDiagram
    autonumber
    participant FAB as fabric peer
    participant Z as zebra
    participant K as kernel table
    participant RI as route import (shared gw only)
    participant NB as nbdb
    FAB->>Z: UPDATE 172.26.0.0/16, allowed by toReceive
    Z->>K: install proto bgp, in the main table or the CUDN VRF table
    Note over K: local gateway mode: done.<br/>The kernel routes pod egress directly.
    K-->>RI: netlink event (shared gateway mode only)
    RI->>NB: after 500 ms, dump + diff + one transaction
```

**Why there are two completely different answers.** See
[5.2](#52-the-fork-in-the-road-local-vs-shared-gateway). In local gateway mode
the packet reaches the kernel, so the kernel's own route is enough. In shared
gateway mode it never does, so the route has to be mirrored into OVN. Same
input, two mechanisms, because the datapaths differ.

---

## Part 7 — Where it hurts: scale in one page

Read [18](18-performance-and-scale.md) when you need the real cost models, and
[perf-scale/bgp-evpn/](../../perf-scale/bgp-evpn/index.md) for the
methodology and the measured results. The short version:

### What grows with what

| Thing | Grows with | At the 500-node / 1000-CUDN target |
|---|---|---|
| generated `FRRConfiguration` objects | RAs × nodes × templates | up to ~500,000 |
| EVPN Type-2 routes | **pods** (1–2 per pod IP) | 100,000–200,000 |
| EVPN Type-3 routes | nodes × VNI | |
| imported LRSRs per gateway router | routes learned per VRF | up to 500,000 |
| `BGPSessionState` objects | nodes × peers × VRFs | up to ~1,000,000 |
| VLAN IDs | 1–2 per EVPN CUDN, **cluster-wide** | **4093 is the hard ceiling** |

### The five things believed to break first

| # | Hypothesis | Status |
|---|---|---|
| H1 | `ReconcileAll()` fan-out makes an RA's cost a function of unrelated cluster churn | reasoned, untested under churn |
| H2 | `generateFRRConfigurations` recomputes everything from scratch each reconcile | real, but small next to apiserver round trips |
| H3 | Generated object count explodes at RA × node × template | untested at scale |
| H4/H5 | frr-k8s `FRRNodeState.runningConfig` size and `BGPSessionState` cardinality | frr-k8s side, untested |
| H12 | The RA controller's **single worker** starves the queue | **confirmed**: queue wait p99 ≈ 16 s vs work p99 ≈ 1 s |

Be careful with the word "measured". Only the last row has numbers behind it,
from a 6-node kind lane. Everything else is derived from reading the code. The
documentation set is deliberate about that distinction and you should be too.

### Where to look before changing a hot path

| If you touch | Re-read first |
|---|---|
| `generateFRRConfigurations` | the determinism requirement — non-deterministic output rewrites every object every reconcile |
| any `ObjNeedsUpdate` filter | every field you add is a new `ReconcileAll` trigger |
| the NAD annotation format | `updateNADs` parses **every** NAD in the cluster on every reconcile |
| EVPN pod entries | one netlink call per pod per event is the floor |
| VID allocation | it is cluster-wide, not per VTEP; changing that changes the node mapping contract |

---

## Part 8 — Your first week

### Get a lab running

```bash
cd contrib
./kind.sh -rae -mne -nse -evpn -adv -gm local -wk 2
kind export kubeconfig --name ovn
```

That brings up a kind cluster with route advertisements, multi-network, network
segmentation and EVPN enabled in local gateway mode, frr-k8s deployed, an
external FRR container acting as a route reflector in AS 64512, and a
`receive-all` template plus a default RA already created. The step-by-step tour
of what you get is
[perf-scale/bgp-evpn/06-local-lab.md](../../perf-scale/bgp-evpn/06-local-lab.md).

### The commands that show you live state

```bash
# intent
kubectl get routeadvertisements,vtep
kubectl get clusteruserdefinednetwork -o wide

# what we generated
kubectl -n frr-k8s-system get frrconfigurations
kubectl get net-attach-def -A -o json | jq '.items[].metadata.annotations["k8s.ovn.org/route-advertisements"]'

# what FRR made of it
kubectl get frrnodestates <node> -o jsonpath='{.status.lastConversionResult} {.status.lastReloadResult}'
P=$(kubectl -n frr-k8s-system get pod -o name --field-selector spec.nodeName=<node> | head -1)
kubectl -n frr-k8s-system exec $P -c frr -- vtysh -c "show bgp vrf all summary"
kubectl -n frr-k8s-system exec $P -c frr -- vtysh -c "show bgp l2vpn evpn"

# the host datapath
ip vrf show ; ip route show vrf <cudn> ; ip rule
bridge vlan tunnelshow ; bridge fdb show ; ip neigh show
nft list table inet ovn-kubernetes

# the OVN datapath
ovn-nbctl lr-route-list GR_<network>_<node>
ovs-ofctl dump-flows breth0 | grep priority=300
```

### Symptom → where to look

| Symptom | Start at |
|---|---|
| RA says `Accepted`, nothing is advertised | the RA status only means *our objects were written*. Check `frrnodestates` `lastConversionResult` and `lastReloadResult`, then `vtysh` — [06](06-frrconfiguration-contract.md#reading-frr-k8s-state-when-debugging) |
| RA stuck `ConfigurationPending` | something it selects does not exist yet: no networks, no nodes, no templates — [07](07-cm-routeadvertisements-controller.md#validation-and-error-classes) |
| Prefix is advertised but traffic does not arrive | the ingress side: bridge flow priority 300, and in local gateway the `ip rule` — [15](15-ovnkube-node-vrf-and-host-datapath.md) |
| Pod traffic still leaves SNATed | the three-layer SNAT decision in [5.4](#54-packet-walk-an-advertised-cudn-local-gateway) |
| EVPN pods cannot reach each other | [5.6](#56-packet-walk-pod-to-pod-across-nodes-layer2-evpn), then `bridge fdb show` and `vtysh -c "show bgp l2vpn evpn"` |
| CUDN stuck `TransportAccepted=False` | the decision tree in [10](10-cm-cudn-transport-and-no-overlay.md#transportaccepted-decision-tree) |
| Learned routes not in OVN (shared gw) | route import: is the VRF link up, is the table discovered — [13](13-ovnkube-controller-route-import.md) |

### Then read, in this order

1. [Glossary](glossary.md) — skim it, come back to it constantly
2. [01 — Concepts](01-concepts.md) — the rigorous version of Part 2
3. [02 — Configuration and running modes](02-configuration-and-running-modes.md) — which code even runs
4. [03](03-api-routeadvertisements.md), [04](04-api-vtep.md), [05](05-api-cudn-transport.md) — the three APIs
5. [06 — The FRRConfiguration contract](06-frrconfiguration-contract.md) — the output side
6. [17 — End-to-end workflows](17-end-to-end-workflows.md) — all eleven, in full detail
7. Then whichever component page matches the work you have been given, and
   [20 — Review checklist](20-review-checklist.md) before you open a PR

---

## Appendix — Cheat sheet

### Objects

| Object | Scope | Written by | Means |
|---|---|---|---|
| `RouteAdvertisements` | cluster | user or managed BGP controller | which networks are advertised, from which nodes, into which VRF, using which templates |
| `VTEP` | cluster | user | where VXLAN tunnel endpoint addresses come from |
| `ClusterUserDefinedNetwork` | cluster | user | the tenant network, including `transport`, `evpn` and `noOverlay` |
| `FRRConfiguration` (user) | namespaced | user | peering template |
| `FRRConfiguration` (`ovnk-generated-*`) | namespaced | RA controller | what we actually ask FRR to do |
| `NetworkAttachmentDefinition` | namespaced | CUDN controller | the per-namespace rendering; carries the RA annotation and the EVPN VIDs |

### Annotations

| Annotation | On | Written by | Content |
|---|---|---|---|
| `k8s.ovn.org/route-advertisements` | NAD | cluster manager | JSON list of RA names |
| `k8s.ovn.org/route-advertisements` | generated FRRConfiguration | cluster manager | identity key `<ra>/<source>/<node>` |
| `k8s.ovn.org/vteps` | Node | ovnkube-node | `{"<vtep>": {"ips": [...]}}` |
| `k8s.ovn.org/node-subnets` | Node | cluster manager | per-network host subnets — the source of Layer3 prefixes |

### Device names

Full detail in [5.5](#each-device-who-creates-it-when-and-what-flows-through-it).

| Name | What | Per | Created by | Carries |
|---|---|---|---|---|
| `<cudn>` or `mp<id>-udn-vrf` | VRF device | network, per node | ovnkube-node, VRF manager | the network's routing table |
| `ovn-k8s-mp<id>` | management port, the VRF's slave | network, per node | ovnkube-node | all pod traffic entering/leaving the host stack in local gateway mode |
| `evbr-<vtep>` | VLAN-aware EVPN bridge | VTEP | ovnkube-node, EVPN controller | everything EVPN, separated by VLAN |
| `evx4-<vtep>` / `evx6-<vtep>` | VXLAN device, SVD mode; suffix is the **underlay** family | VTEP, per family of the VTEP address | ovnkube-node, EVPN controller | encap on egress, decap on ingress — all tenants, both L2VNI and L3VNI |
| `svl2-<net>` | L2 SVI, MAC-VRF VLAN, no IP | network with a MAC-VRF | ovnkube-node, EVPN controller | **no traffic** — anchor for neighbour entries only |
| `svl3-<net>` | L3 SVI, IP-VRF VLAN, no IP; its MAC is the node's **router MAC** | network with an IP-VRF | ovnkube-node, EVPN controller | all routed (symmetric IRB) traffic |
| `ovl2-<net>` | OVS internal port on br-int **and** access port on `evbr-` | network with a MAC-VRF | ovnkube-node, EVPN controller | all bridged traffic; the stitch between OVS and the kernel |
| `macvrf-<switch>` | logical switch port with `addresses: ["unknown"]` | EVPN Layer2 network | **ovnkube-controller** (nbdb) | bound to `ovl2-` by `ovn-controller` via `iface-id` |
| `GR_<network>_<node>` | gateway router | network, per node | ovnkube-controller | north/south, and imported routes |

Names must fit 15 bytes; longer CUDN names fall back to hash- or ID-derived
forms, with `-` for names and `.` for hashes so the two can never collide.

### The two predicates the whole datapath hangs on

```go
util.IsPodNetworkAdvertisedAtNode(netInfo, nodeName)           // advertised at all?
util.IsPodNetworkAdvertisedAtNodeDefaultVRF(netInfo, nodeName) // in the default VRF?
```

Four places must stay consistent with them on the node side:
`getDefaultRouteExceptIfVRFLite`, `constructUDNVRFIPRules`,
`shouldAddUDNServiceMarkRules` and `shouldEnslaveUplinkGatewayToVRF`. Changing
one is changing the routing-domain decision, and must change all four.
