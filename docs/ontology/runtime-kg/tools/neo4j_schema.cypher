// Neo4j Schema Generated from OWL Ontology
// Source: ovnk-merged.ttl
// Classes: 30, Properties: 26
// Relationships: 20

// ============================================
// CONSTRAINTS (Unique Identifiers)
// ============================================

CREATE CONSTRAINT acl_id IF NOT EXISTS FOR (n:ACL) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT crd_id IF NOT EXISTS FOR (n:CRD) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT client_id IF NOT EXISTS FOR (n:Client) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT clustercontroller_id IF NOT EXISTS FOR (n:ClusterController) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT component_id IF NOT EXISTS FOR (n:Component) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT controller_id IF NOT EXISTS FOR (n:Controller) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT egresscrd_id IF NOT EXISTS FOR (n:EgressCRD) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT egresstraffic_id IF NOT EXISTS FOR (n:EgressTraffic) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT handler_id IF NOT EXISTS FOR (n:Handler) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ingresstraffic_id IF NOT EXISTS FOR (n:IngressTraffic) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT loadbalancer_id IF NOT EXISTS FOR (n:LoadBalancer) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT logicalrouter_id IF NOT EXISTS FOR (n:LogicalRouter) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT logicalrouterport_id IF NOT EXISTS FOR (n:LogicalRouterPort) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT logicalswitch_id IF NOT EXISTS FOR (n:LogicalSwitch) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT logicalswitchport_id IF NOT EXISTS FOR (n:LogicalSwitchPort) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT manager_id IF NOT EXISTS FOR (n:Manager) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT nat_id IF NOT EXISTS FOR (n:NAT) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT nbdbresource_id IF NOT EXISTS FOR (n:NBDBResource) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT networkcrd_id IF NOT EXISTS FOR (n:NetworkCRD) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT nodecontroller_id IF NOT EXISTS FOR (n:NodeController) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ovnresource_id IF NOT EXISTS FOR (n:OVNResource) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT podtraffic_id IF NOT EXISTS FOR (n:PodTraffic) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT portgroup_id IF NOT EXISTS FOR (n:PortGroup) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT qos_id IF NOT EXISTS FOR (n:QoS) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT reconciler_id IF NOT EXISTS FOR (n:Reconciler) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT routingcrd_id IF NOT EXISTS FOR (n:RoutingCRD) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT sbdbresource_id IF NOT EXISTS FOR (n:SBDBResource) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT servicetraffic_id IF NOT EXISTS FOR (n:ServiceTraffic) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT trafficflow_id IF NOT EXISTS FOR (n:TrafficFlow) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT zonecontroller_id IF NOT EXISTS FOR (n:ZoneController) REQUIRE n.id IS UNIQUE;

// ============================================
// INDEXES (Frequently Queried Properties)
// ============================================

CREATE INDEX component_namespace_idx IF NOT EXISTS FOR (n:Component) ON (n.namespace);

// ============================================
// RELATIONSHIPS (Documentation)
// ============================================
// These are created by importers, not schema DDL

// (OVNResource)-[:ATTACHED_TO]->(OVNResource)
// (OVNResource)-[:CONNECTED_TO]->(OVNResource)
// (Controller)-[:CREATES]->(OVNResource)
// (Controller)-[:DELETES]->(OVNResource)
// (Component)-[:DEPENDS_ON]->(Component)
// (TrafficFlow)-[:FLOWS_THROUGH]->(Unknown)
// (TrafficFlow)-[:HAS_DESTINATION]->(Unknown)
// (Controller)-[:HAS_DOCUMENTATION]->(Unknown)
// (Controller)-[:HAS_E2_E_TEST]->(Unknown)
// (Controller)-[:HAS_EXAMPLE]->(Unknown)
// (CRD)-[:HAS_FIELD]->(Unknown)
// (TrafficFlow)-[:HAS_SOURCE]->(Unknown)
// (Controller)-[:HAS_TRAFFIC_FLOW_DOCUMENTATION]->(Unknown)
// (Controller)-[:HAS_UNIT_TEST]->(Unknown)
// (TrafficFlow)-[:INVOLVES]->(Unknown)
// (Manager)-[:MANAGES]->(Component)
// (Controller)-[:MODIFIES]->(OVNResource)
// (CRD)-[:REFERENCES]->(CRD)
// (CRD)-[:VALIDATES]->(Unknown)
// (Controller)-[:WATCHES]->(CRD)

// End of schema