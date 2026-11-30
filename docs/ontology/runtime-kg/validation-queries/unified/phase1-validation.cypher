// Phase 1 Bridge Relationship Validation Query
// ========================================================================
// Validates that LoadBalancer, AddressSet, and PortGroup resources
// have proper generatedBy relationships to controllers.
//
// Expected Results:
// - LoadBalancer → service-zone or udn-enabled-services-zone
// - AddressSet → network-policy-zone, admin-network-policy-cluster, default-network-cluster, etc.
// - PortGroup → network-policy-zone, admin-network-policy-cluster, default-network-cluster
//
// Usage: Run after Phase 1 implementation to verify bridge relationships

// Count LoadBalancer bridge relationships
MATCH (lb:LoadBalancer)-[:GENERATEDBY]->(controller:Controller)
WITH 'LoadBalancer' AS resource_type,
     count(DISTINCT lb) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT controller.name) AS controllers
RETURN resource_type, resource_count, controller_count, controllers

UNION

// Count AddressSet bridge relationships
MATCH (as:AddressSet)-[:GENERATEDBY]->(controller:Controller)
WITH 'AddressSet' AS resource_type,
     count(DISTINCT as) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT controller.name) AS controllers
RETURN resource_type, resource_count, controller_count, controllers

UNION

// Count PortGroup bridge relationships
MATCH (pg:PortGroup)-[:GENERATEDBY]->(controller:Controller)
WITH 'PortGroup' AS resource_type,
     count(DISTINCT pg) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT controller.name) AS controllers
RETURN resource_type, resource_count, controller_count, controllers

UNION

// Summary: Total new bridge relationships from Phase 1
MATCH (resource)-[:GENERATEDBY]->(controller:Controller)
WHERE resource:LoadBalancer OR resource:AddressSet OR resource:PortGroup
WITH 'TOTAL (Phase 1)' AS resource_type,
     count(DISTINCT resource) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT labels(resource)[0]) AS resource_types
RETURN resource_type, resource_count, controller_count, resource_types AS controllers

ORDER BY resource_type

// Example output:
//   AddressSet        | 12 | 3 | [network-policy-zone, default-network-cluster, udn-enabled-services-zone]
//   LoadBalancer      | 10 | 2 | [service-zone, udn-enabled-services-zone]
//   PortGroup         | 30 | 3 | [network-policy-zone, admin-network-policy-cluster, default-network-cluster]
//   TOTAL (Phase 1)   | 52 | 4 | [LoadBalancer, AddressSet, PortGroup]
