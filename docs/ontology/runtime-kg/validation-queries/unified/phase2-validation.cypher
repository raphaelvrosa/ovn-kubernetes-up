// Phase 2 Bridge Relationship Validation Query
// ========================================================================
// Validates that LogicalRouterPolicy and LogicalRouterStaticRoute resources
// have proper generatedBy relationships to controllers.
//
// Expected Results:
// - RouterPolicy → egressip-zone, default-network-cluster, etc.
// - Route (Static Route) → default-network-controller
//
// Usage: Run after Phase 2 implementation to verify bridge relationships

// Count RouterPolicy bridge relationships
MATCH (rp:RouterPolicy)-[:GENERATEDBY]->(controller:Controller)
WITH 'RouterPolicy' AS resource_type,
     count(DISTINCT rp) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT controller.name) AS controllers
RETURN resource_type, resource_count, controller_count, controllers

UNION

// Count Route (Static Route) bridge relationships
MATCH (route:Route)-[:GENERATEDBY]->(controller:Controller)
WITH 'Route (Static)' AS resource_type,
     count(DISTINCT route) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT controller.name) AS controllers
RETURN resource_type, resource_count, controller_count, controllers

UNION

// Summary: Total Phase 1 + Phase 2 bridge relationships
MATCH (resource)-[:GENERATEDBY]->(controller:Controller)
WHERE resource:LoadBalancer OR resource:AddressSet OR resource:PortGroup
   OR resource:RouterPolicy OR resource:Route
WITH 'TOTAL (Phase 1+2)' AS resource_type,
     count(DISTINCT resource) AS resource_count,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT labels(resource)[0]) AS resource_types
RETURN resource_type, resource_count, controller_count, resource_types AS controllers

ORDER BY resource_type

// Example output:
//   Route (Static)    | 15 | 1 | [default-network-controller]
//   RouterPolicy      | 12 | 2 | [egressip-zone, default-network-cluster]
//   TOTAL (Phase 1+2) | 79 | 6 | [LoadBalancer, AddressSet, PortGroup, RouterPolicy, Route]
