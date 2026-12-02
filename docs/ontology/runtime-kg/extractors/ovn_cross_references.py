#!/usr/bin/env python3
# ABOUT: Cypher statements that link the nodes created by the OVN NBDB and SBDB extractors
# ABOUT: to each other and to Kubernetes nodes (Pod, Node), matched by name, UUID or external_ids.

# Each constant holds several statements; the loader splits them on ';' and runs
# them after all node statements, because they MATCH nodes from every extractor.

NBDB_CROSS_REFERENCES = """// Link Logical_Switch_Port to Pod by name pattern
// Pattern: LSP.name = "<namespace>_<pod-name>"
// Example: "default_nginx-abc123" → Pod{namespace: "default", name: "nginx-abc123"}
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS '_'
WITH lsp, split(lsp.name, '_') AS parts
WHERE size(parts) >= 2
WITH lsp, parts[0] AS namespace,
     substring(lsp.name, size(parts[0]) + 1, size(lsp.name)) AS pod_name
MATCH (p:Pod {namespace: namespace, name: pod_name})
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

// Link NAT to Logical_Router
// NATs are typically attached to routers via external_ids
MATCH (nat:NAT)
MATCH (lr:LogicalRouter)
WHERE lr.external_ids CONTAINS nat.uuid OR nat.external_ids CONTAINS lr.uuid
CREATE (lr)-[:HAS_NAT]->(nat);

// Link ACL to Port_Group
MATCH (acl:ACL)
MATCH (pg:PortGroup)
WHERE pg.acls CONTAINS acl.uuid
CREATE (pg)-[:HAS_ACL]->(acl);

// Link Load_Balancer to Logical_Switch
// LBs are attached to switches via external_ids or options
MATCH (lb:LoadBalancer)
MATCH (ls:LogicalSwitch)
WHERE ls.external_ids CONTAINS lb.uuid OR lb.external_ids CONTAINS ls.uuid
CREATE (ls)-[:HAS_LOAD_BALANCER]->(lb);
"""

SBDB_CROSS_REFERENCES = """// Link Port_Binding to Logical_Switch_Port by logical_port name
// Port_Binding.logical_port = Logical_Switch_Port.name
MATCH (pb:PortBinding)
MATCH (lsp:LogicalSwitchPort {name: pb.logical_port})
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

// Link Chassis to Node by hostname
// Chassis.hostname matches Node.metadata.name
MATCH (ch:Chassis)
WHERE ch.hostname <> ''
MATCH (n:Node {name: ch.hostname})
CREATE (ch)-[:RUNS_ON]->(n);

// Link MAC_Binding to Port_Binding by logical_port
MATCH (mb:MACBinding)
WHERE mb.logical_port <> ''
MATCH (pb:PortBinding {logical_port: mb.logical_port})
CREATE (mb)-[:BINDS_TO]->(pb);

// Link MAC_Binding to Datapath_Binding by datapath UUID
MATCH (mb:MACBinding)
WHERE mb.datapath <> ''
MATCH (dp:DatapathBinding {uuid: mb.datapath})
CREATE (mb)-[:IN_DATAPATH]->(dp);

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
