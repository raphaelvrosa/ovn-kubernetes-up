# R4 LLM retrieval spike

Question: does a read-only query tool over the runtime knowledge graph make an
LLM better at troubleshooting OVN-Kubernetes than the same LLM with the raw
must-gather files? Both arms also have the repository documentation and code.

## Setup

- Data: the KIND must-gather sample (`runtime-kg/samples/kind/must-gather`)
  with five planted faults, each written the way the API server or OVN would
  show it:
  - F1: the priority-100 EgressIP reroute policy of `demo/web-a` is missing
    from zone `ovn-worker` (row and router reference removed).
  - F2: the Southbound Port_Binding of `demo_web-b` is missing in zone
    `ovn-worker2`.
  - F3: RouteAdvertisements `green` asks for EgressIP advertisement with
    `targetVRF: auto` and is rejected with the controller's real message
    (`configuration error: advertising EgressIP not supported with TargetVRF
    set to 'auto'`); its generated FRRConfigurations and its name in the NAD
    annotation are gone.
  - F4: node `ovn-worker` has no `k8s.ovn.org/vteps` annotation.
  - F5: the IPv4 BGP session of `ovn-worker2` is `Active`, not `Established`.

  Loaded into Neo4j, the 24 validation checks report exactly these five and
  nothing else.
- Arm A (files): the documentation and code of this repository, and the faulted
  must-gather directory.
- Arm B (graph): the documentation and code of this repository, and
  `queries/run_cypher_readonly.py` against the faulted graph; not the files.
- Both arms: the same model and instructions, 20 questions (below), no access to
  `docs/planning`, the tests, the committed sample or the answer key. The
  answer key was written from the faulted data while the arms ran, before
  either arm's answers were read.
- Scoring per question: 2 correct and complete, 1 right object with a missing or
  wrong detail, 0 wrong or no answer. A stated fact the data contradicts is
  counted as a fabrication. Maximum 40 per arm.

## Go or no-go criteria (fixed before running)

- Go: arm B scores at least 8 points (20 percentage points) above arm A, finds
  at least four of the five faults in question 20, and has no more
  fabrications than arm A.
- No-go: arm B scores at most 3 points above arm A.
- Otherwise inconclusive: record which question kinds the graph helped with.

Limits: one run per arm with one model; the questions and the scoring are by
the same author, who knew the faults.

## Questions

1. Node, pod IP and logical switch port of `demo/web-b`.
2. Egress node and address of EgressIP `demo-egress`.
3. Why `demo/web-a` does not leave with the `demo-egress` address (F1).
4. Packet mark of `blue-egress`, and router, zone and nexthop of the reroute
   policy of `tenant-blue/blue-a`.
5. Controller that writes the priority-100 EgressIP reroute policies.
6. Southbound consistency of `demo/web-b`'s port (F2).
7. RouteAdvertisements and which are accepted (F3).
8. Why the pod network of CUDN `green` is not advertised (F3).
9. VTEP, mode, CIDRs, VNI and node addresses of CUDN `red` (F4).
10. EVPN control-plane state of `ovn-worker` (F4).
11. Nodes with an established session to 172.18.0.5 (F5).
12. A node whose routes are not advertised (F5).
13. Backends of `demo/web`'s load balancer in zone `ovn-worker`, and how it is
    attached to switch `ovn-worker`.
14. The ACL of NetworkPolicy `demo/allow-web` in zone `ovn-worker`.
15. Static routes route import added on `GR_ovn-worker2`.
16. Owner type and name of the EgressIP served-pods address set.
17. Zones, networks and addresses of non-empty served-pods address sets.
18. Why `tstor-ovn-worker2` exists in zone `ovn-worker`, its type and switch.
19. Tunnel type and IP of `ovn-worker2`'s chassis.
20. Every problem in the cluster (F1 to F5).

The full wording is in the appendix.

## Result (2026-12-02): no-go

Model: Claude Opus 5.5 for both arms, run as agents with the access rules
above.

| | Arm A (files) | Arm B (graph) |
|---|---|---|
| Score | 40 of 40 | 40 of 40 |
| Faults found in question 20 | 5 of 5 | 5 of 5 |
| Fabrications | 0 | 0 |
| Tool calls | 40 | 30 |
| Tokens | 218k | 133k |
| Time | 4.5 min | 3.8 min |

Every answer of both arms matches the key. Arm B scored 0 points above arm A,
so by the criteria above the result is no-go: on this cluster the graph did
not make the LLM more accurate. It made it cheaper: 39% fewer tokens and 25%
fewer tool calls, because one query replaced reading and parsing several dumps
(arm A wrote its own parsers).

Both arms also reported state the planted faults left inconsistent, and were
right to: the FRR running configs still hold `vrf green`, the
`advertised-network-subnets` address set still holds 10.40.0.0/16 (arm A
only), the VTEP status still reads Accepted although node `ovn-worker` has no
VTEP address, and the IPv6 BGP sessions of the KIND setup are never
established. Arm B noticed that `MANAGED_BY` links the priority-100 EgressIP
reroute policies to the EgressService zone controller too, because the link
is only as precise as the owner type (that controller writes other EgressIP
rows).

What this does not show: a must-gather of 1.6 MB fits what a strong model can
read and parse by itself. A production must-gather is far larger, and a
smaller model may not write its own parsers; both would favour the graph and
neither was tested. The graph's value shown here is the validation checks,
which find the same five faults in seconds without an LLM.

Decision: no LLM integration work after R4. Revisit only with a large
must-gather or a smaller model, using the same questions, faults and
criteria.

## Appendix: questions as given to both arms

The cluster has three nodes (ovn-control-plane, ovn-worker, ovn-worker2) running
OVN-Kubernetes in interconnect mode (one OVN zone per node), with multi-network,
network segmentation, route advertisements (BGP through frr-k8s) and EVPN enabled,
in local gateway mode. Users report problems; some answers need cluster data, some
only knowledge of OVN-Kubernetes.

Answer every question. Be specific: name the objects, OVN rows, nodes, zones,
addresses and controllers involved. If you cannot determine something, say so
rather than guess.

1. On which node does pod demo/web-b run, what is its pod IP, and what is the name
   of its OVN logical switch port?
2. Which node hosts the egress IP of EgressIP demo-egress, and which address is it?
3. Users report that traffic from pod demo/web-a does not leave the cluster with
   the EgressIP demo-egress address, while demo/web-b's does. What in the OVN state
   explains it? Name the missing or wrong object and where it should be.
4. For EgressIP blue-egress and pod tenant-blue/blue-a: which packet mark does the
   EgressIP use, and on which logical router, in which zone, is the pod's reroute
   policy, with which nexthop?
5. Which OVN-Kubernetes controller (Go type and file) writes the priority-100
   EgressIP reroute policies on the cluster router?
6. Pod demo/web-b has a logical switch port in the Northbound database of its
   zone. Is the Southbound side of that zone consistent with it? If not, what is
   missing, and what is the effect?
7. Which RouteAdvertisements exist, and which of them are accepted?
8. The pod network of ClusterUserDefinedNetwork green is not advertised over BGP.
   Why?
9. For ClusterUserDefinedNetwork red: which VTEP does it use, with which mode and
   CIDRs, which VNI, and which nodes have a VTEP address for it (with the
   addresses)?
10. Is EVPN on node ovn-worker correctly set up from the control plane's point of
    view? If not, what is missing?
11. Which nodes have an established BGP session with the IPv4 peer 172.18.0.5?
12. Is there a node whose routes are not being advertised to any BGP peer? Which,
    and what is the evidence?
13. What are the backends of Service demo/web's cluster load balancer in zone
    ovn-worker, and how is that load balancer attached to the logical switch
    ovn-worker?
14. Which ACL implements NetworkPolicy demo/allow-web in zone ovn-worker? Give its
    direction, priority, action and match.
15. Which static routes did the route import controller add on gateway router
    GR_ovn-worker2, with which nexthops?
16. Which k8s.ovn.org/owner-type and k8s.ovn.org/name do OVN-Kubernetes put on the
    address set of pods an EgressIP serves?
17. In which zones does an egressip-served-pods address set hold addresses, for
    which network, and which addresses?
18. Why does a logical switch port named tstor-ovn-worker2 exist in zone
    ovn-worker, what is its type, and which switch is it on?
19. Which tunnel type and IP is the chassis of ovn-worker2 reached on?
20. List every problem you can find in this cluster's OVN-Kubernetes state, with
    the evidence for each.

## Appendix: answer key

1. ovn-worker2; 10.244.0.6; LSP demo_web-b (zone ovn-worker2).
2. ovn-worker2; 172.18.0.200.
3. (F1) No priority-100 EgressIP reroute Logical_Router_Policy for demo-egress_demo/web-a
   (match ip4.src == 10.244.2.3) on ovn_cluster_router in zone ovn-worker (web-a's node);
   web-b has one in zone ovn-worker2 (nexthop 100.64.0.4). The SNAT on GR_ovn-worker2
   (10.244.2.3 -> 172.18.0.200) exists, but traffic never reaches ovn-worker2.
   Full: missing policy + right router + right zone. Partial: says reroute missing w/o zone/router.
4. Mark 50000; tenant.blue_blue_ovn_cluster_router in zone ovn-worker; nexthop 100.88.0.4
   (pkt_mark 50000 on the policy; match ip4.src == 10.20.2.3).
5. EgressIPController (go-controller/pkg/ovn/egressip.go), the EgressIP zone controller,
   owner-controller default-network-controller. Partial: right file without type, or the
   default network controller.
6. (F2) No: zone ovn-worker2's SBDB has no Port_Binding for logical_port demo_web-b;
   ovn-controller cannot bind/claim the port, so the pod has no OVN datapath
   connectivity (no flows for the port). Partial: missing binding without effect.
7. default (accepted), green (NOT accepted: ConfigurationError "configuration error:
   advertising EgressIP not supported with TargetVRF set to 'auto'"), red (accepted).
8. (F3) RouteAdvertisements green is rejected: it advertises PodNetwork and EgressIP with
   targetVRF auto, which the controller refuses; no generated FRRConfigurations for green,
   green's NAD not annotated. Full needs the reason.
9. evpn-vtep, Unmanaged, 172.18.0.0/16; MAC-VRF VNI 10100 (no IP-VRF);
   ovn-control-plane 172.18.0.4 and ovn-worker2 172.18.0.2; ovn-worker has none.
10. (F4) No: node ovn-worker has no k8s.ovn.org/vteps annotation, so no VTEP address for
    evpn-vtep (expected 172.18.0.3, its internal IP inside the VTEP CIDR).
11. ovn-control-plane and ovn-worker (Established); not ovn-worker2 (Active).
12. (F5) ovn-worker2: it has generated FRRConfigurations (default, red) but its sessions
    with 172.18.0.5 and the IPv6 peer are Active; no established session.
    (IPv6 sessions are Active on every node: the environment's receive-all peers over
    IPv6 in an IPv4 cluster; mentioning it is fine, calling it the cause of F5 is not.)
13. Service_demo/web_TCP_cluster, VIP 10.96.37.202:80 -> 10.244.0.6:8080 and
    10.244.2.3:8080; attached through Load_Balancer_Group clusterLBGroup, which switch
    ovn-worker (and GR_ovn-worker) reference; not in the switch's load_balancer column.
14. to-lport, priority 1001, allow-related, match
    "ip4 && tcp && tcp.dst==8080 && outport == @a545722896612785607"
    (port group of the policy); owner NetworkPolicy demo:allow-web.
15. 172.26.0.0/16 via 172.18.0.5; 172.18.0.3/32 via 172.18.0.3; 172.18.0.4/32 via
    172.18.0.4; all output_port rtoe-GR_ovn-worker2, owner-controller RouteImport.
    Partial: only the 172.26.0.0/16 route.
16. owner-type EgressIP, name egressip-served-pods.
17. ovn-worker: default [10.244.2.3] and tenant-blue_blue [10.20.2.3];
    ovn-worker2: default [10.244.0.6]. All others empty.
18. Interconnect: each zone's transit_switch holds a port per remote node, created by the
    zone interconnect handler as type "remote" (requested-chassis = ovn-worker2's chassis,
    100.88.0.4/16), so traffic to ovn-worker2's zone is tunnelled to it. Type remote,
    switch transit_switch.
19. geneve, 172.18.0.2 (chassis 48318b4f-7fde-4d9d-aadd-a2fc5f1a7251).
20. F1, F2, F3, F4, F5. Full: all five with evidence. Partial (1): three or four.
    Extra non-faults (like the IPv6 sessions or empty address sets) are not penalized
    unless stated as wrong facts.
