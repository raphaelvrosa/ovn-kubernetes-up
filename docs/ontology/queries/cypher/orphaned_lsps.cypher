// ABOUT: Orphaned Logical Switch Ports (Neo4j)
// ABOUT: LSPs not mapped to any pod

MATCH (lsp:LogicalSwitchPort)
WHERE NOT EXISTS((lsp)<-[:MAPPED_TO]-(:Pod))
  AND NOT lsp.name CONTAINS 'stor-'
  AND NOT lsp.name CONTAINS 'jtor-'
  AND NOT lsp.name CONTAINS 'tstor-'
RETURN lsp.name AS orphaned_lsp,
       lsp.uuid AS uuid
ORDER BY lsp.name;
