// Use Case 7: Orphaned OVN Resources
// ====================================
// Invariant: Every LogicalSwitchPort should belong to a Pod OR be a router port
//
// This query detects orphaned LSPs that are not linked to any pod or router.
// These can occur when:
// - Pods are deleted but LSPs remain in NBDB
// - Controller failures during cleanup
// - Race conditions in pod deletion
//
// Impact: IP address exhaustion, stale OVN resources
//
// Example Bug: "Pods deleted but LSPs remain in NBDB, causing IP exhaustion"

MATCH (lsp:LogicalSwitchPort)
WHERE NOT EXISTS((lsp)<-[:MAPPEDTO]-(:Pod))
  AND NOT EXISTS((lsp)<-[:REPRESENTSPOD]-(:Pod))
  AND NOT EXISTS((lsp)-[:PEERPORT]->(:LogicalRouterPort))
  AND lsp.portType <> "localnet"
  AND lsp.portType <> "router"
  AND lsp.portType <> "remote"
RETURN lsp.uuid AS lsp_uuid,
       lsp.name AS lsp_name,
       lsp.discoveredOnNode AS node,
       lsp.portType AS port_type
ORDER BY lsp.name
