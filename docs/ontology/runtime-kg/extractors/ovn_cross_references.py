#!/usr/bin/env python3
# ABOUT: Cypher statements that link the nodes created by the OVN NBDB and SBDB extractors
# ABOUT: to each other and to Kubernetes objects (Pod, Node, Service, NetworkPolicy), matched by name, UUID or external_ids.

# Each constant holds several statements; the loader splits them on ';' and runs
# them after all node statements, because they MATCH nodes from every extractor.

NBDB_CROSS_REFERENCES = """// Link Logical_Switch_Port to Pod
// A pod port has external_ids pod="true" and is named <namespace>_<pod> on the
// default network or <network prefix>_<namespace>_<pod> on a user defined
// network. Namespace and pod names cannot contain '_', so the suffix is exact.
// The suffix is compared with right() rather than ENDS WITH: Neo4j may plan
// ENDS WITH on the range index of LogicalSwitchPort.name, which rejects it.
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.external_ids CONTAINS 'pod='
MATCH (p:Pod)
WHERE lsp.name = p.namespace + '_' + p.name
   OR right(lsp.name, size(p.namespace) + size(p.name) + 2) = '_' + p.namespace + '_' + p.name
MERGE (p)-[:MAPPED_TO]->(lsp);

// Link Logical_Switch_Port to Logical_Switch
// This requires parsing the 'ports' array in Logical_Switch
// For now, we create a basic pattern
MATCH (lsp:LogicalSwitchPort)
MATCH (ls:LogicalSwitch)
WHERE ls.ports CONTAINS lsp.uuid
CREATE (lsp)-[:ATTACHED_TO]->(ls);

// Link Logical_Router_Port to Logical_Router
MATCH (lrp:LogicalRouterPort)
MATCH (lr:LogicalRouter)
WHERE lr.ports CONTAINS lrp.uuid
CREATE (lrp)-[:ATTACHED_TO]->(lr);

// Link Logical_Router to the NAT rows in its nat column (same zone)
MATCH (lr:LogicalRouter)
UNWIND lr.nat AS nat_uuid
MATCH (nat:NAT {uuid: nat_uuid, zone: lr.zone})
CREATE (lr)-[:HAS_NAT]->(nat);

// Link ACL to Port_Group
MATCH (acl:ACL)
MATCH (pg:PortGroup)
WHERE pg.acls CONTAINS acl.uuid
CREATE (pg)-[:HAS_ACL]->(acl);

// Link Logical_Switch and Logical_Router to the load balancers in their
// load_balancer column (same zone); load balancers they share through a
// Load_Balancer_Group are linked through the group below.
MATCH (ls:LogicalSwitch)
UNWIND ls.load_balancer AS lb_uuid
MATCH (lb:LoadBalancer {uuid: lb_uuid, zone: ls.zone})
CREATE (ls)-[:HAS_LOAD_BALANCER]->(lb);

MATCH (lr:LogicalRouter)
UNWIND lr.load_balancer AS lb_uuid
MATCH (lb:LoadBalancer {uuid: lb_uuid, zone: lr.zone})
CREATE (lr)-[:HAS_LOAD_BALANCER]->(lb);

// Link Logical_Router to the policies and static routes in its columns, Logical_Switch
// to the QoS rows in its qos_rules column, both to their load balancer groups, and
// a group to its load balancers (same zone).
MATCH (lr:LogicalRouter)
UNWIND lr.policies AS policy_uuid
MATCH (p:LogicalRouterPolicy {uuid: policy_uuid, zone: lr.zone})
CREATE (lr)-[:HAS_POLICY]->(p);

MATCH (lr:LogicalRouter)
UNWIND lr.static_routes AS route_uuid
MATCH (r:LogicalRouterStaticRoute {uuid: route_uuid, zone: lr.zone})
CREATE (lr)-[:HAS_STATIC_ROUTE]->(r);

MATCH (ls:LogicalSwitch)
UNWIND ls.qos_rules AS qos_uuid
MATCH (q:QoS {uuid: qos_uuid, zone: ls.zone})
CREATE (ls)-[:HAS_QOS]->(q);

MATCH (ls:LogicalSwitch)
UNWIND ls.load_balancer_group AS group_uuid
MATCH (g:LoadBalancerGroup {uuid: group_uuid, zone: ls.zone})
CREATE (ls)-[:HAS_LOAD_BALANCER_GROUP]->(g);

MATCH (lr:LogicalRouter)
UNWIND lr.load_balancer_group AS group_uuid
MATCH (g:LoadBalancerGroup {uuid: group_uuid, zone: lr.zone})
CREATE (lr)-[:HAS_LOAD_BALANCER_GROUP]->(g);

MATCH (g:LoadBalancerGroup)
UNWIND g.load_balancer AS lb_uuid
MATCH (lb:LoadBalancer {uuid: lb_uuid, zone: g.zone})
CREATE (g)-[:HAS_LOAD_BALANCER]->(lb);

// Link an ACL, router policy or QoS row to the address sets its match names as $<name> (same zone).
MATCH (row) WHERE row.address_sets IS NOT NULL
UNWIND row.address_sets AS set_name
MATCH (a:AddressSet {name: set_name, zone: row.zone})
CREATE (row)-[:USES_ADDRESS_SET]->(a);

// Link Logical_Switch_Port to the Port_Group whose ports column lists it.
// UUIDs are only meaningful inside the database they were read from, so the
// port must be in the port group's zone.
MATCH (pg:PortGroup)
MATCH (lsp:LogicalSwitchPort {zone: pg.zone})
WHERE pg.ports CONTAINS lsp.uuid
CREATE (lsp)-[:MEMBER_OF]->(pg);

// Link a router-type Logical_Switch_Port to the Logical_Router_Port named in
// its options:router-port (stor-<node> -> rtos-<node>). Port names repeat in
// every zone, so the match stays in the switch port's zone.
MATCH (lsp:LogicalSwitchPort {type: 'router'})
WHERE lsp.router_port <> ''
MATCH (lrp:LogicalRouterPort {name: lsp.router_port, zone: lsp.zone})
CREATE (lsp)-[:CONNECTED_TO]->(lrp);

// Link a Logical_Router_Port to the router port named in its peer column
// (router-to-router links such as a Layer2 network's gateway router to its
// transit router).
MATCH (lrp:LogicalRouterPort)
WHERE lrp.peer <> ''
MATCH (peer:LogicalRouterPort {name: lrp.peer, zone: lrp.zone})
CREATE (lrp)-[:CONNECTED_TO]->(peer);

// Link a pod's Logical_Switch_Port to every Load_Balancer that lists one of
// its addresses as a backend. In interconnect mode a load balancer in one zone
// also lists pods of other zones, whose ports exist only in their own zone, so
// this match crosses zones. It runs after the MAPPED_TO statement above.
MATCH (lb:LoadBalancer)
UNWIND lb.backend_ips AS ip
MATCH (:Pod)-[:MAPPED_TO]->(lsp:LogicalSwitchPort)
WHERE ip IN lsp.ips
MERGE (lsp)-[:BACKEND_FOR]->(lb);

// Link a NetworkPolicy to the ACLs built from its rules. OVN-Kubernetes sets
// k8s.ovn.org/owner-type=NetworkPolicy and k8s.ovn.org/name=<namespace>:<name>
// on them (libovsdbops.ACLNetworkPolicy, BuildNamespaceNameKey).
MATCH (acl:ACL {owner_type: 'NetworkPolicy'})
MATCH (np:NetworkPolicy)
WHERE acl.owner_name = np.namespace + ':' + np.name
CREATE (np)-[:GENERATES]->(acl);

// Link a Service to its load balancers: k8s.ovn.org/kind=Service and
// k8s.ovn.org/owner=<namespace>/<name>; each zone has its own copies.
MATCH (lb:LoadBalancer {kind: 'Service'})
MATCH (svc:Service)
WHERE lb.owner = svc.namespace + '/' + svc.name
CREATE (svc)-[:HAS_LOAD_BALANCER]->(lb);
"""

SBDB_CROSS_REFERENCES = """// Link Port_Binding to Logical_Switch_Port by logical_port name
// Port_Binding.logical_port = Logical_Switch_Port.name
// Names repeat across zones (tstor-<node> exists in every zone), so the
// match stays inside the zone the port binding was read from.
MATCH (pb:PortBinding)
MATCH (lsp:LogicalSwitchPort {name: pb.logical_port, zone: pb.zone})
CREATE (pb)-[:BINDS]->(lsp);

// Link Port_Binding to Chassis by chassis UUID
MATCH (pb:PortBinding)
WHERE pb.chassis <> ''
MATCH (ch:Chassis {uuid: pb.chassis})
CREATE (pb)-[:ON_CHASSIS]->(ch);

// Link Port_Binding to Datapath_Binding by datapath UUID
MATCH (pb:PortBinding)
WHERE pb.datapath <> ''
MATCH (dp:DatapathBinding {uuid: pb.datapath})
CREATE (pb)-[:HAS_DATAPATH]->(dp);

// Link Chassis to its Encap rows (tunnel endpoints) by chassis name, in one zone
MATCH (e:Encap)
MATCH (ch:Chassis {name: e.chassis_name, zone: e.zone})
CREATE (ch)-[:HAS_ENCAP]->(e);

// Link Chassis to Node by hostname
// Chassis.hostname matches Node.metadata.name
MATCH (ch:Chassis)
WHERE ch.hostname <> ''
MATCH (n:Node {name: ch.hostname})
CREATE (ch)-[:RUNS_ON]->(n);

// Link MAC_Binding to Port_Binding by logical_port
MATCH (mb:MACBinding)
WHERE mb.logical_port <> ''
MATCH (pb:PortBinding {logical_port: mb.logical_port, zone: mb.zone})
CREATE (mb)-[:BINDS_TO]->(pb);

// Link MAC_Binding to Datapath_Binding by datapath UUID
MATCH (mb:MACBinding)
WHERE mb.datapath <> ''
MATCH (dp:DatapathBinding {uuid: mb.datapath})
CREATE (mb)-[:IN_DATAPATH]->(dp);

// Link Logical_Flow to the datapath bindings it runs on (its logical_datapath, or
// every datapath of its Logical_DP_Group), in the zone it was read from.
MATCH (lf:LogicalFlow)
UNWIND lf.datapaths AS dp_uuid
MATCH (dp:DatapathBinding {uuid: dp_uuid, zone: lf.zone})
CREATE (lf)-[:IN_DATAPATH]->(dp);

// Link Datapath_Binding to Logical_Switch by external_ids
// Datapath external_ids contain logical-switch UUID
MATCH (dp:DatapathBinding)
WHERE dp.external_ids CONTAINS 'logical-switch'
MATCH (ls:LogicalSwitch)
WHERE dp.external_ids CONTAINS ls.uuid
CREATE (dp)-[:BINDS]->(ls);

// Link Datapath_Binding to Logical_Router by external_ids
// Datapath external_ids contain logical-router UUID
MATCH (dp:DatapathBinding)
WHERE dp.external_ids CONTAINS 'logical-router'
MATCH (lr:LogicalRouter)
WHERE dp.external_ids CONTAINS lr.uuid
CREATE (dp)-[:BINDS]->(lr);
"""
