// Use Case 10: NBDB vs SBDB Inconsistency
// =========================================
// Invariant: NBDB LogicalSwitchPort state should match SBDB PortBinding state
//
// This query detects split-brain scenarios where:
// - NBDB says LSP exists and is up
// - SBDB has no corresponding PortBinding
// - Pod is Running but traffic fails
//
// Root causes:
// - ovn-controller crash/restart
// - SBDB synchronization failure
// - Chassis connectivity issues
//
// Impact: Pod shows "Running" but network is non-functional
//
// Example Bug: "Pod Running but no SBDB binding, traffic fails"

MATCH (pod:Pod)
WHERE pod.phase = "Running"

WITH pod
MATCH (pod)-[:MAPPEDTO]->(lsp:LogicalSwitchPort)

WITH pod, lsp
OPTIONAL MATCH (lsp)-[:HASBINDING]->(pb:PortBinding)

WITH pod, lsp, pb
WHERE pb IS NULL

RETURN pod.namespace AS pod_namespace,
       pod.name AS pod_name,
       pod.phase AS pod_phase,
       lsp.uuid AS lsp_uuid,
       lsp.name AS lsp_name,
       lsp.discoveredOnNode AS lsp_node,
       'No PortBinding in SBDB' AS issue
ORDER BY pod.namespace, pod.name
