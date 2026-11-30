// UDN Topology Analysis Queries
// ==============================
// Queries to discover and visualize User Defined Network connectivity

// Query 1: Show all UDN Logical Switches
// ---------------------------------------
MATCH (ls:LogicalSwitch)
WHERE ls.name CONTAINS 'blue.network'
   OR ls.name CONTAINS 'green.network'
   OR ls.name CONTAINS 'colored.enterprise'
RETURN ls.name AS switch_name,
       ls.external_ids AS metadata,
       ls.uuid AS uuid
ORDER BY ls.name;

// Query 2: Show UDN Infrastructure by Network
// --------------------------------------------
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS 'blue.network'
RETURN 'blue' AS network,
       lsp.type AS port_type,
       count(*) AS count
ORDER BY count DESC

UNION ALL

MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS 'green.network'
RETURN 'green' AS network,
       lsp.type AS port_type,
       count(*) AS count
ORDER BY count DESC

UNION ALL

MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS 'colored.enterprise'
RETURN 'colored-enterprise' AS network,
       lsp.type AS port_type,
       count(*) AS count
ORDER BY count DESC;

// Query 3: Show UDN Router Topology
// ----------------------------------
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.type = 'router'
  AND (lsp.name CONTAINS 'blue.network'
    OR lsp.name CONTAINS 'green.network'
    OR lsp.name CONTAINS 'colored.enterprise')
RETURN lsp.name AS router_port,
       CASE
         WHEN lsp.name CONTAINS 'blue' THEN 'blue'
         WHEN lsp.name CONTAINS 'green' THEN 'green'
         ELSE 'colored-enterprise'
       END AS network,
       CASE
         WHEN lsp.name STARTS WITH 'jtor' THEN 'join-to-router'
         WHEN lsp.name STARTS WITH 'stor' THEN 'switch-to-router'
         WHEN lsp.name STARTS WITH 'etor' THEN 'external-gateway-router'
         WHEN lsp.name CONTAINS 'tstor' THEN 'transit-switch-router'
         ELSE 'other-router'
       END AS router_role
ORDER BY network, router_role;

// Query 4: Show Cross-Node Connectivity (Remote Tunnel Ports)
// ------------------------------------------------------------
MATCH (lsp:LogicalSwitchPort)
WHERE lsp.type = 'remote'
  AND (lsp.name CONTAINS 'blue.network'
    OR lsp.name CONTAINS 'green.network')
WITH lsp,
     CASE
       WHEN lsp.name CONTAINS 'blue' THEN 'blue'
       WHEN lsp.name CONTAINS 'green' THEN 'green'
       ELSE 'other'
     END AS network,
     // Extract node name from LSP name (e.g., "worker-0")
     split(lsp.name, 'tstor-')[1] AS node
RETURN network,
       node,
       count(*) AS tunnel_ports
ORDER BY network, node;

// Query 5: UDN Pod Connectivity (if pods use UDN-specific naming)
// ----------------------------------------------------------------
// Note: This assumes pods in blue/green namespaces use UDN LSPs
// For actual pod mapping, we'd need to extract namespace labels

MATCH (lsp:LogicalSwitchPort)
WHERE lsp.name CONTAINS '.colored.enterprise'
  AND lsp.type = '' // Default type indicates pod LSP
RETURN lsp.name AS pod_lsp,
       lsp.addresses AS pod_addresses,
       'colored-enterprise (Layer2)' AS network
ORDER BY lsp.name
LIMIT 10;

// Query 6: Complete UDN Network Topology Graph
// ---------------------------------------------
// Shows the full relationship graph for a UDN
MATCH path = (ls:LogicalSwitch)-[:HAS_DATAPATH]->(dpb:DatapathBinding)
              <-[:HAS_BINDING]-(lsp:LogicalSwitchPort)
WHERE ls.name CONTAINS 'blue.network'
RETURN path
LIMIT 50;

// Query 7: UDN Transit Switch Connectivity
// -----------------------------------------
// Shows how nodes connect via transit switches
MATCH (ls:LogicalSwitch)
WHERE ls.name CONTAINS 'transit_switch'
  AND (ls.name CONTAINS 'blue' OR ls.name CONTAINS 'green')
RETURN ls.name AS transit_switch,
       ls.external_ids AS metadata
ORDER BY ls.name;
