# Phase 7 Week 25: Navigation Structure Design

## Overview

This document outlines the enhanced navigation structure for the OVN-Kubernetes documentation site, integrating all content from Phases 1-6.

## Current Status

**Existing navigation**: 9 sections (Overview, Getting Started, Developer Guide, API Reference, Features, Troubleshooting, Observability, Enhancement Proposals, Blog)

**Missing from navigation**:
- 26 controller documentation files (Phase 2)
- Complete architecture documentation with C1-C4 diagrams (Phase 1)
- Testing documentation (unit, integration, E2E, coverage) (Phase 3)
- 23 traffic flow documents (Phase 4)
- 11 CRD detailed documentation files (Phase 5)
- Ontology documentation and reports (Phase 6)
- Migration guides and compatibility matrices (Phase 5)

## Enhanced Navigation Design

### 1. Overview (Enhanced)
- Keep existing content
- Add link to Documentation Initiative section

### 2. Architecture (NEW - Phase 1)
```yaml
- Architecture:
  - Overview: architecture/index.md
  - C4 Model:
    - C1 Context: architecture/c4/context.md
    - C2 Container: architecture/c4/container.md
    - C3 Components:
      - Cluster Manager: architecture/c4/components/cluster-manager.md
      - OVN Controller: architecture/c4/components/ovn-controller.md
      - Node: architecture/c4/components/node.md
    - C4 Code:
      - EgressIP Allocation: architecture/c4/code/egressip-allocation.md
      - Service Load Balancing: architecture/c4/code/service-load-balancing.md
  - Architecture Decision Records:
    - ADR-001: Interconnect Mode Only: architecture/adr/ADR-001-interconnect-mode-only.md
```

### 3. Controllers (NEW - Phase 2)
```yaml
- Controllers:
  - Overview: controllers/index.md
  - Cross-Reference Matrix: controllers/CROSS_REFERENCE_MATRIX.md
  - Cluster Manager Tier (9 controllers):
    - Default Network Cluster: controllers/cluster-manager/default-network-cluster.md
    - DNS Name Resolver Cluster: controllers/cluster-manager/dnsnameresolver-cluster.md
    - EgressIP Cluster: controllers/cluster-manager/egressip-cluster.md
    - EgressService Cluster: controllers/cluster-manager/egressservice-cluster.md
    - EndpointSlice Mirror Cluster: controllers/cluster-manager/endpointslicemirror-cluster.md
    - Network Connect Cluster: controllers/cluster-manager/networkconnect-cluster.md
    - Route Advertisements Cluster: controllers/cluster-manager/routeadvertisements-cluster.md
    - User Defined Network Cluster: controllers/cluster-manager/userdefinednetwork-cluster.md
    - Zone Cluster: controllers/cluster-manager/zone-cluster.md
  - OVN Controller Tier (12 controllers):
    - Admin Network Policy: controllers/ovn-controller/adminnetworkpolicy-controller.md
    - APB Route Master: controllers/ovn-controller/apbroute-master-controller.md
    - Default Network: controllers/ovn-controller/default-network-controller.md
    - Egress Firewall: controllers/ovn-controller/egressfirewall-controller.md
    - EgressIP Zone: controllers/ovn-controller/egressip-zone-controller.md
    - EgressService Zone: controllers/ovn-controller/egressservice-zone-controller.md
    - Network Connect: controllers/ovn-controller/networkconnect-controller.md
    - Network Policy: controllers/ovn-controller/networkpolicy-controller.md
    - Network QoS: controllers/ovn-controller/networkqos-controller.md
    - Services: controllers/ovn-controller/services-controller.md
    - UDN Enabled Services: controllers/ovn-controller/udnenabledsvc-controller.md
    - Unidling: controllers/ovn-controller/unidling-controller.md
  - Node Tier (5 controllers):
    - APB Route Node: controllers/node/apbroute-node-controller.md
    - Default Node Network: controllers/node/default-node-network-controller.md
    - EgressIP Node: controllers/node/egressip-node-controller.md
    - EgressService Node: controllers/node/egressservice-node-controller.md
    - User Defined Node Network: controllers/node/userdefinednode-network-controller.md
```

### 4. Testing (NEW - Phase 3)
```yaml
- Testing:
  - Overview: testing/index.md
  - Unit Testing:
    - Ginkgo & Gomega: testing/unit/ginkgo-gomega.md
    - Mocking Patterns: testing/unit/mocking.md
    - OVSDB Test Harness: testing/unit/ovsdb-harness.md
    - Table-Driven Tests: testing/unit/table-driven-tests.md
  - Integration Testing:
    - Overview: testing/integration/index.md
    - LibOVSDB Operations: testing/integration/libovsdb-operations.md
  - E2E Testing:
    - Overview: testing/e2e/index.md
    - Test Catalog: testing/e2e/TEST_CATALOG.md
  - Coverage Analysis:
    - Coverage Matrix: testing/coverage/matrix.md
    - Coverage Gaps: testing/coverage/gaps.md
```

### 5. Traffic Flows (NEW - Phase 4)
```yaml
- Traffic Flows:
  - Overview: traffic-flows/index.md
  - Pod Lifecycle:
    - Overview: traffic-flows/pod-lifecycle/index.md
    - IPAM Flow: traffic-flows/pod-lifecycle/ipam-flow.md
    - Network Attachment: traffic-flows/pod-lifecycle/network-attachment.md
    - Pod Creation: traffic-flows/pod-lifecycle/pod-creation.md
    - Pod Deletion: traffic-flows/pod-lifecycle/pod-deletion.md
  - Service & Load Balancing:
    - Overview: traffic-flows/service-loadbalancing/index.md
    - Service Creation: traffic-flows/service-loadbalancing/service-creation.md
    - ClusterIP Flow: traffic-flows/service-loadbalancing/clusterip-flow.md
    - NodePort Flow: traffic-flows/service-loadbalancing/nodeport-flow.md
    - LoadBalancer Flow: traffic-flows/service-loadbalancing/loadbalancer-flow.md
    - Endpoint Synchronization: traffic-flows/service-loadbalancing/endpoint-sync.md
  - Egress Traffic:
    - Overview: traffic-flows/egress-traffic/index.md
    - EgressIP Allocation: traffic-flows/egress-traffic/egressip-allocation.md
    - EgressIP Traffic: traffic-flows/egress-traffic/egressip-traffic.md
    - EgressService: traffic-flows/egress-traffic/egressservice-zone-controller.md
    - EgressFirewall: traffic-flows/egress-traffic/egressfirewall-controller.md
    - EgressQoS: traffic-flows/egress-traffic/egressqos-zone-controller.md
  - Advanced Flows:
    - Overview: traffic-flows/advanced-flows/index.md
    - Admin Network Policy: traffic-flows/advanced-flows/adminnetworkpolicy-controller.md
    - BGP Routes: traffic-flows/advanced-flows/bgp-routes.md
    - Network Connect: traffic-flows/advanced-flows/networkconnect-controller.md
    - UDN Traffic: traffic-flows/advanced-flows/udn-traffic.md
```

### 6. API Reference (Enhanced - Phase 5)
```yaml
- API Reference:
  - Overview: api-reference/introduction.md
  - API Specifications:
    - EgressIP: api-reference/egress-ip-api-spec.md
    - EgressService: api-reference/egress-service-api-spec.md
    - EgressQoS: api-reference/egress-qos-api-spec.md
    - EgressFirewall: api-reference/egress-firewall-api-spec.md
    - AdminPolicyBasedExternalRoutes: api-reference/admin-epbr-api-spec.md
    - UserDefinedNetwork: api-reference/userdefinednetwork-api-spec.md
    - RouteAdvertisements: api-reference/routeadvertisements-api-spec.md
  - Custom Resource Definitions:
    - AdminPolicyBasedExternalRoute: api-reference/crds/adminpolicybasedexternalroute.md
    - ClusterNetworkConnect: api-reference/crds/clusternetworkconnect.md
    - ClusterUserDefinedNetwork: api-reference/crds/clusteruserdefinednetwork.md
    - EgressFirewall: api-reference/crds/egressfirewall-controller.md
    - EgressIP: api-reference/crds/egressip.md
    - EgressQoS: api-reference/crds/egressqos-zone-controller.md
    - EgressService: api-reference/crds/egressservice-zone-controller.md
    - NetworkQoS: api-reference/crds/networkqos.md
    - RouteAdvertisements: api-reference/crds/routeadvertisements.md
    - UserDefinedNetwork: api-reference/crds/userdefinednetwork.md
    - VTEP: api-reference/crds/vtep.md
  - Migration Guides:
    - Overview: migration-guides/README.md
    - API Versions: migration-guides/api-versions.md
    - Compatibility Matrix: migration-guides/compatibility-matrix.md
    - Deprecated Fields: migration-guides/deprecated-fields.md
    - NetworkQoS v1alpha1 to v1: migration-guides/networkqos-v1alpha1-to-v1.md
```

### 7. Ontology (NEW - Phase 6)
```yaml
- Ontology:
  - SPARQL Query Guide: ontology/SPARQL_QUERY_GUIDE.md
  - Coverage Report: ontology/ONTOLOGY_COVERAGE_REPORT.md
  - Validation Report: ontology/VALIDATION_REPORT.md
  - Weekly Reports:
    - Week 27-28 Extraction: ontology/WEEK_27-28_EXTRACTION_REPORT.md
    - Week 29 Test & Doc Parsing: ontology/WEEK_29_TEST_DOC_REPORT.md
    - Week 30 RDF Merging: ontology/WEEK_30_RDF_MERGING_REPORT.md
    - Week 31 SPARQL Interface: ontology/WEEK_31_SPARQL_INTERFACE_REPORT.md
    - Week 32 Validation: ontology/WEEK_32_VALIDATION_REPORT.md
  - Design Documents:
    - ADR-ONTOLOGY-001: ontology/design/ADR-ONTOLOGY-001.md
  - Schema Documentation:
    - Schema Overview: ontology/schema/README.md
    - Handwritten Ontology: ontology/schema/handwritten/README.md
    - Extracted Ontology: ontology/schema/extracted/README.md
    - Merged Ontology: ontology/schema/merged/README.md
```

### 8. Getting Started (Keep existing)

### 9. Developer Guide (Keep existing)

### 10. Features (Keep existing)

### 11. Troubleshooting (Keep existing)

### 12. Observability (Keep existing)

### 13. Enhancement Proposals (Keep existing)

### 14. Blog (Keep existing)

## Navigation Ordering

Recommended order for optimal user experience:

1. **Overview** - Entry point
2. **Getting Started** - New users start here
3. **Architecture** - Understanding the system design (Phase 1)
4. **Controllers** - Deep dive into components (Phase 2)
5. **Traffic Flows** - How data flows through the system (Phase 4)
6. **Testing** - Quality assurance and testing (Phase 3)
7. **API Reference** - CRDs and API specs (Phase 5)
8. **Features** - Feature documentation
9. **Ontology** - Machine-readable knowledge graph (Phase 6)
10. **Developer Guide** - Contributing and development
11. **Troubleshooting** - Problem solving
12. **Observability** - Monitoring and metrics
13. **Enhancement Proposals** - Future direction
14. **Blog** - Updates and articles

## Implementation Notes

### Considerations
- Total pages in navigation: ~150+ pages
- All Phase 1-6 documentation will be accessible
- Maintains existing structure while adding new sections
- Logical grouping by functional area
- Hierarchical organization (up to 3 levels deep)

### Testing Required
- Verify all links work
- Check all pages render correctly
- Test navigation usability
- Validate search functionality includes all content
- Check mobile responsiveness

### Performance Impact
- Large navigation may affect build time
- Search index will be comprehensive
- May need to optimize for faster builds

## Success Criteria

- ✅ All 150+ documentation pages accessible via navigation
- ✅ Logical organization by functional area
- ✅ All Phase 1-6 content integrated
- ✅ No broken links in navigation
- ✅ Build completes successfully
- ✅ Search indexes all content

## Next Steps

1. Implement enhanced navigation in mkdocs.yml
2. Test local build with new navigation
3. Fix any broken links or issues
4. Optimize navigation structure based on testing
5. Document navigation design decisions
