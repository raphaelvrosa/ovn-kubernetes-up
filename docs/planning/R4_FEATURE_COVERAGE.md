# R4 feature coverage: EgressIP, route advertisements, EVPN

What the runtime graph holds for three features, what it misses, and what closing
the gaps needs. Every artifact below was traced in `go-controller/`; "graph"
means the must-gather and live-snapshot pipeline in `docs/ontology/runtime-kg/`.

The graph is built from a must-gather or a live cluster, and later from a live
stream. Each source must yield the same rows, so a gap is closed in the
collector and the extractors together.

## Layers

| Layer | Source | Collected today |
|---|---|---|
| Ontology | `schema/` (RDF) | CRDs and controllers of all three features |
| Kubernetes API | `kubectl get` | nodes, pods, services, network policies, EgressFirewall, EgressService, EgressIP, ANP, UDN, CUDN, NAD |
| OVN NBDB | `ovn-nbctl list` per zone | Logical_Switch, Logical_Switch_Port, Logical_Router, Logical_Router_Port, NAT, ACL, Load_Balancer, Port_Group |
| OVN SBDB | `ovn-sbctl list` per zone | Chassis, Datapath_Binding, Port_Binding, MAC_Binding |
| Node | `ip`, `nft`, `bridge`, `ovs-vsctl`, `vtysh` | nothing (decided: later than R4) |

## EgressIP

| Artifact | Layer | In graph |
|---|---|---|
| EgressIP spec, `status.items`, selected pods, assigned node | API | yes |
| `k8s.ovn.org/egressip-mark` annotation (UDN packet mark) | API | yes |
| Node label `k8s.ovn.org/egress-assignable` and all node labels | API | yes |
| Node `secondary-host-egress-ips`, `bridge-egress-ips` annotations | API | no |
| Events (`NoMatchingNodeFound`, `EgressIPConflict`, ...) | API | no |
| SNAT on `GR_<egress node>` (default network only) | NB NAT | yes |
| Reroute policy, priority 100, `<eip>_<ns>/<pod>` with nexthops | NB Logical_Router_Policy | yes |
| No-reroute policies, priority 102 (`EIP-No-Reroute-*`) | NB Logical_Router_Policy | yes |
| SNAT-mark policy, priority 95, on the UDN gateway router | NB Logical_Router_Policy | yes |
| Reply-traffic mark, priority 103 | NB QoS | yes |
| `egressip-served-pods` and `node-ips` address sets | NB Address_Set | yes |
| Source-IP static route to the gateway router | NB Logical_Router_Static_Route | yes |
| EgressIP address on the egress interface, ip rules 6000/4999, per-link tables | node | no |
| nftables `egress-ip-snat` maps, OVS bridge SNAT flows (UDN) | node | no |

Checks: `missing_nat_rules_validation`, `egress_ip_assignment_validation`,
`egress_ip_reroute_validation` (the reroute policy of every selected pod).

## Route advertisements

| Artifact | Layer | In graph |
|---|---|---|
| RouteAdvertisements spec and `Accepted`/`Degraded` conditions | API | yes |
| Generated FRRConfiguration, its RouteAdvertisements, source and node | API | yes |
| FRRNodeState (`runningConfig`, reload result), BGPSessionState | API (frr-k8s) | yes |
| NAD annotation `k8s.ovn.org/route-advertisements` (`ADVERTISES`) | API | yes; `-intent` no |
| Imported BGP routes (`owner-controller=RouteImport`) | NB Logical_Router_Static_Route | yes |
| Gateway-router SNAT limited to `$node-ips` when advertised | NB NAT match + Address_Set | yes |
| Advertised-UDN isolation (`AdvertisedNetwork` ACL, port group, address set) | NB | yes |
| VRF, ip rules priority 2000, BGP routes in VRF tables, `udn-bgp-drop` nftables | node | no |

Checks: `route_advertisements_validation`, `bgp_sessions_validation`.

## EVPN

| Artifact | Layer | In graph |
|---|---|---|
| VTEP spec, `Accepted` condition | API | yes |
| CUDN `transport: EVPN`, `evpn.vtep`, `macVRF`/`ipVRF` VNI and route target | API | yes |
| NAD config `transport`, `evpn` with allocated `vid` | API | yes |
| Node annotation `k8s.ovn.org/vteps` (`HAS_VTEP_ADDRESS`) | API | yes |
| EVPN raw FRR config in the generated FRRConfiguration | API | yes |
| MAC-VRF port `macvrf-<switch>` and its deny ACLs (Layer2) | NB | yes |
| Bridge `evbr-*`, VXLAN `evx4-*`/`evx6-*`, SVIs `svl2-*`/`svl3-*`, VID-VNI map, FDB | node | no |
| OVS port `ovl2-*` (`external_ids:evpn-vtep`) | node | no |

Checks: `evpn_vtep_validation`.

Every OVN row with a `k8s.ovn.org/owner-type`, load balancers by `k8s.ovn.org/kind`,
and rows that only name `k8s.ovn.org/owner-controller=RouteImport` are linked to
the controllers that write them (`MANAGED_BY`), from the owner types recorded in
`controller-relations.ttl` and checked against `db_object_types.go`.

## Gaps and the work to close them

1. **API objects** (done, except events and the NAD intent annotation):
   RouteAdvertisements, FRRConfiguration, FRRNodeState, BGPSessionState, VTEP;
   node labels, the EgressIP mark, NAD route advertisements and EVPN config, the
   CUDN EVPN fields and `k8s.ovn.org/vteps`.
2. **OVN tables** (done): NB Logical_Router_Policy, Logical_Router_Static_Route,
   Address_Set, QoS and Load_Balancer_Group; SB Logical_Flow on request
   (`--logical-flows`).
3. **Node state** (decided 2026-12-02: after R4): EgressIP addresses and rules, VRFs,
   BGP routes, EVPN devices and OVS ports exist only on the node. Collecting them
   means running `ip`, `nft`, `bridge`, `ovs-vsctl` and `vtysh` inside the
   ovnkube-node and frr-k8s pods.

Feature checks, and what they leave out:

- EgressIP (`egress_ip_reroute_validation`): every pod an assigned EgressIP
  selects has a reroute policy with nexthops in its own zone. Not checked:
  that the egress node holds the address (node layer).
- Route advertisements (`route_advertisements_validation`,
  `bgp_sessions_validation`): every RouteAdvertisements is accepted and not
  degraded and has generated configurations; FRR loaded them on every node;
  every configured node has an established BGP session. Not checked: that
  every node the node selector matches has its own configuration.
- EVPN (`evpn_vtep_validation`): every EVPN CUDN names an accepted VTEP;
  every node has an address for it; VNIs are unique across networks.

## Cluster needed

The current KIND cluster has the RouteAdvertisements and VTEP CRDs but the
features off. `contrib/kind-common.sh` requires `-mne` for `-rae`, `-rae` and
`-gm local` for `-evpn`; the EVPN fields of a CUDN are rendered by the UDN
controller, which runs only with `-nse`:

```bash
(cd contrib && ./kind.sh -mne -nse -rae -evpn -gm local -adv)
```

`-adv` makes Helm create the RouteAdvertisements `default` for the default
network; kind also starts the external `frr` and `bgpserver` containers and
installs frr-k8s.
