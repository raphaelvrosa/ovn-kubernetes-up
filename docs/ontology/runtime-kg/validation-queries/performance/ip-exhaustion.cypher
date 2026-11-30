// Use Case 13: IP Address Exhaustion Detection
// ==============================================
// Capacity Issue: Detect logical switches approaching IP address exhaustion
//
// This query identifies switches with high IP utilization by:
// - Counting assigned LSPs per LogicalSwitch
// - Comparing against subnet capacity
// - Alerting at 90% threshold
//
// Root causes:
// - High pod churn without cleanup
// - Orphaned LSPs holding IPs
// - Undersized subnet for workload
//
// Impact: New pod creation fails with "no IPs available"
//
// Example Bug: "Pod creation fails - IP exhaustion on node subnet"

MATCH (ls:LogicalSwitch)
WHERE ls.cidr IS NOT NULL

WITH ls,
     // Extract prefix length from CIDR (e.g., "10.244.0.0/24" -> 24)
     toInteger(split(ls.cidr, '/')[1]) AS prefix_length

WITH ls, prefix_length,
     // Calculate subnet size: 2^(32 - prefix_length) - 2
     // Use Neo4j's 2.0^x syntax for power function
     toInteger(round(2.0^(32 - prefix_length))) - 2 AS subnet_size

MATCH (ls)-[:CONTAINS]->(lsp:LogicalSwitchPort)
WHERE lsp.portType IS NULL OR lsp.portType <> "router"

WITH ls, subnet_size, COUNT(DISTINCT lsp) AS used_ips

WHERE used_ips * 1.0 / subnet_size > 0.9  // 90% utilization threshold

RETURN ls.name AS switch_name,
       ls.cidr AS subnet_cidr,
       used_ips,
       subnet_size,
       round(used_ips * 100.0 / subnet_size, 2) AS utilization_percent,
       (subnet_size - used_ips) AS available_ips
ORDER BY utilization_percent DESC
