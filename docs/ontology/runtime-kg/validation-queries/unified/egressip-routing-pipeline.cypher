// EgressIP Routing Pipeline Query
// ========================================================================
// Use Case: Trace EgressIP routing from NAT rules to routing policies
//
// Question: "Show me the complete EgressIP routing pipeline for a specific IP"
//
// This query bridges:
// - Runtime layer: NAT rules and routing policies
// - Architectural layer: Controllers that generated them
// - Bridge relationships: generatedBy
//
// Value: End-to-end EgressIP pipeline visualization

// Parameters:
// :param egress_ip => '192.168.1.100'

// Step 1: Find NAT rules for this EgressIP
MATCH (nat:NAT)-[:GENERATEDBY]->(nat_controller:Controller)
WHERE nat.externalIP = $egress_ip
WITH nat, nat_controller

// Step 2: Find routing policies for this EgressIP
MATCH (rp:RouterPolicy)-[:GENERATEDBY]->(rp_controller:Controller)
WHERE rp.match CONTAINS 'EgressIP' OR rp.match CONTAINS 'EIP'

RETURN {
    egress_ip: $egress_ip,
    nat_rules: collect(DISTINCT {
        uuid: nat.uuid,
        type: nat.natType,
        logical_ip: nat.logicalIP,
        external_ip: nat.externalIP,
        controller: nat_controller.name,
        controller_file: nat_controller.file_path
    }),
    routing_policies: collect(DISTINCT {
        uuid: rp.uuid,
        priority: rp.priority,
        match: rp.match,
        action: rp.action,
        controller: rp_controller.name,
        controller_file: rp_controller.file_path
    })
} AS pipeline

// Example output (when EgressIP exists):
//   egress_ip: 192.168.1.100
//   nat_rules: [
//     {
//       uuid: abc123,
//       type: snat,
//       logical_ip: 10.244.1.5,
//       external_ip: 192.168.1.100,
//       controller: egressip-cluster,
//       controller_file: go-controller/pkg/clustermanager/egressip_controller.go
//     }
//   ]
//   routing_policies: [
//     {
//       uuid: def456,
//       priority: 102,
//       match: "ip4.src == 10.244.1.5",
//       action: allow,
//       controller: default-network-cluster,
//       controller_file: go-controller/pkg/ovn/controller/zone_egressip.go
//     }
//   ]
//
// Value: Trace EgressIP from NAT → routing policy → source code in <1 second

// Alternative: Show all EgressIP pipelines (no parameter)
/*
MATCH (nat:NAT)-[:GENERATEDBY]->(nat_controller:Controller)
WHERE nat.natType = 'snat'
MATCH (rp:RouterPolicy)-[:GENERATEDBY]->(rp_controller:Controller)
WHERE rp.match CONTAINS 'EIP' OR rp.match CONTAINS 'EgressIP'
RETURN nat.externalIP AS egress_ip,
       count(DISTINCT nat) AS nat_count,
       count(DISTINCT rp) AS policy_count,
       collect(DISTINCT nat_controller.name) AS nat_controllers,
       collect(DISTINCT rp_controller.name) AS policy_controllers
ORDER BY egress_ip
*/
