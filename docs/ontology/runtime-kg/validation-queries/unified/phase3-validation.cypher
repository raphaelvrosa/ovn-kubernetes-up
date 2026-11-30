// Phase 3 Watch Relationship Validation Queries
// ========================================================================
// Validates that Controllers have watchesResource relationships to K8s resources
//
// Expected Results:
// - Controllers watch K8s resources (Node, Pod, Service, NetworkPolicy, etc.)
// - High-impact resources (Node, Pod) watched by many controllers
// - Demonstrates watchedBy bridge relationships
//
// Usage: Run after Phase 3 implementation to verify watch relationships

// ========================================================================
// Query 1: K8s Resource Watch Summary
// ========================================================================
// Shows which K8s resources are watched by the most controllers
// High-impact resources will have many watchers

MATCH (controller:Controller)-[:WATCHESRESOURCE]->(k8s:K8sResource)
WITH k8s.name AS resource,
     count(DISTINCT controller) AS controller_count,
     collect(DISTINCT controller.name)[0..5] AS sample_controllers
RETURN resource, controller_count, sample_controllers
ORDER BY controller_count DESC

// Example output:
//   Node                    | 8  | [default-network-cluster, zone-cluster, egressip-cluster, ...]
//   Pod                     | 10 | [default-network-controller, network-policy-zone, ...]
//   Service                 | 3  | [service-zone, udn-enabled-services-zone, unidling-zone]
//   Namespace               | 7  | [network-policy-zone, egress-firewall-cluster, ...]


// ========================================================================
// Query 2: Controller Watch Summary
// ========================================================================
// Shows which controllers watch the most K8s resources
// Complex controllers will watch many resource types

MATCH (controller:Controller)-[:WATCHESRESOURCE]->(k8s:K8sResource)
WITH controller.name AS controller,
     count(DISTINCT k8s) AS resource_count,
     collect(DISTINCT k8s.name) AS resources
RETURN controller, resource_count, resources
ORDER BY resource_count DESC

// Example output:
//   layer2-udn-zone         | 5 | [IPAMClaim, MultiNetworkPolicy, Namespace, NetworkAttachmentDefinition, Pod]
//   layer3-udn-zone         | 5 | [IPAMClaim, MultiNetworkPolicy, Namespace, NetworkAttachmentDefinition, Pod]
//   localnet-udn-zone       | 5 | [IPAMClaim, MultiNetworkPolicy, Namespace, NetworkAttachmentDefinition, Pod]
//   udn-cluster             | 4 | [ClusterUserDefinedNetwork, Namespace, NetworkAttachmentDefinition, UserDefinedNetwork]


// ========================================================================
// Query 3: Node Change Impact Analysis
// ========================================================================
// Demonstrates watchedBy: Which controllers are impacted by Node changes?
// This is the inverse of watchesResource

MATCH (k8s:K8sResource {name: "Node"})<-[:WATCHESRESOURCE]-(controller:Controller)
RETURN k8s.name AS resource,
       count(controller) AS impacted_controllers,
       collect(controller.name) AS controllers
ORDER BY impacted_controllers DESC

// Example output:
//   Node | 8 | [default-network-cluster, zone-cluster, egressip-cluster, egressservice-cluster,
//              default-network-controller, egressip-zone, egressservice-zone, apbroute-master-zone]
//
// Value: When a Node is added/removed/modified, these 8 controllers must reconcile
//        Guides incident response and change management


// ========================================================================
// Query 4: Complete Bridge Relationship Summary (Phases 1-3)
// ========================================================================
// Shows all bridge relationships created across all 3 phases

CALL {
  // Phase 1: Policy/NAT resources
  MATCH (:ACL)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (ACL)' AS bridge_type, count(*) AS count
  UNION
  MATCH (:NAT)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (NAT)' AS bridge_type, count(*) AS count
  UNION
  MATCH (:AddressSet)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (AddressSet)' AS bridge_type, count(*) AS count
  UNION
  MATCH (:PortGroup)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (PortGroup)' AS bridge_type, count(*) AS count
  UNION
  // Phase 2: Routing resources
  MATCH (:RouterPolicy)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (RouterPolicy)' AS bridge_type, count(*) AS count
  UNION
  MATCH (:StaticRoute)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (StaticRoute)' AS bridge_type, count(*) AS count
  UNION
  MATCH (:LoadBalancer)-[:GENERATEDBY]->(:Controller)
  RETURN 'generatedBy (LoadBalancer)' AS bridge_type, count(*) AS count
  UNION
  // Phase 3: Watch relationships
  MATCH (:Controller)-[:WATCHESRESOURCE]->(:K8sResource)
  RETURN 'watchesResource' AS bridge_type, count(*) AS count
}
RETURN bridge_type, count
ORDER BY count DESC

// Example output:
//   generatedBy (ACL)           | 42
//   generatedBy (RouterPolicy)  | 15
//   generatedBy (NAT)           | 8
//   watchesResource             | 61
//   generatedBy (LoadBalancer)  | 3
//   generatedBy (AddressSet)    | 2
//   generatedBy (PortGroup)     | 1
//   generatedBy (StaticRoute)   | 0
//
// Value: Complete view of all bridge relationships connecting runtime to architectural layers


// ========================================================================
// Query 5: Cross-Layer Query Example (Watch + Generated)
// ========================================================================
// Demonstrates combining Phase 3 (watches) with Phase 1 (generated)
// Question: "Which controllers watch Pods AND generate ACLs?"

MATCH (controller:Controller)-[:WATCHESRESOURCE]->(k8s:K8sResource {name: "Pod"})
WHERE EXISTS {
  MATCH (controller)<-[:GENERATEDBY]-(:ACL)
}
RETURN controller.name AS controller,
       controller.file_path AS source_file,
       'Watches Pods and generates ACLs' AS capability

// Example output:
//   network-policy-zone | go-controller/pkg/ovn/zone_network_policy.go | Watches Pods and generates ACLs
//   admin-network-policy-cluster | go-controller/pkg/clustermanager/adminnetworkpolicy/ | Watches Pods and generates ACLs
//
// Value: Identifies controllers with combined watch + generation responsibilities
