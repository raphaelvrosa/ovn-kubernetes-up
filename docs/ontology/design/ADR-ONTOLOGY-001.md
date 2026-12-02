# ADR-ONTOLOGY-001: OVN-Kubernetes Ontology Design

> **Status note.** The decisions below (OWL/Turtle, the `ovnk:`, `ctrl:`,
> `crd:`, `ovn:` and `flow:` namespaces) still hold, but the files this record
> names were replaced; see [../schema/README.md](../schema/README.md):
>
> | Named here | Replaced by |
> |---|---|
> | `base.ttl` | `schema/core.ttl`, the only hand-written file that declares `ovnk:` classes and properties |
> | `controller.ttl` | `schema/generated/controllers.ttl`, generated from `docs/controllers/controllers.yaml`, plus `schema/handwritten/controller-relations.ttl` for watch, write and dependency relations |
> | `crd.ttl` | `schema/generated/crds.ttl`, generated from `helm/ovn-kubernetes/crds` and `go-controller/pkg/crd` |
> | `ovn.ttl` | `schema/generated/ovn-nbdb.ttl` and `ovn-sbdb.ttl` (table classes from the libovsdb models) plus `schema/handwritten/ovn-topology.ttl` (topology roles) |
> | `traffic-flow.ttl` | `schema/handwritten/traffic-flow.ttl` |
> | `riot --validate ...` | `make -C docs/ontology check` (`scripts/check_ontology.py`) |
>
> Everything is merged into `schema/merged/ovnk-merged.ttl` by
> `scripts/build_ontology.py` (`make -C docs/ontology ontology`). The modules do
> not import each other. Counts of controllers, CRDs, tables and flows below are
> from when the record was written, and its Turtle and SPARQL examples use
> terms and individuals the current ontology does not define (for example
> `ovnk:hasE2ETest`, `ovnk:latency`, `ctrl:pod-zone-controller`). For the current
> terms, query the merged file as in [../SPARQL_QUERY_GUIDE.md](../SPARQL_QUERY_GUIDE.md).

**Status**: Accepted
**Date**: 2026-04-20
**Deciders**: Documentation Team
**Context**: Phase 6 (Week 25-26) - Ontology Schema Creation

---

## Context and Problem Statement

OVN-Kubernetes is a complex networking solution with 26 controllers, 11 CRDs, ~35 OVN resource types, and 23 documented traffic flows. To create a machine-readable knowledge representation that supports automated documentation, validation, and reasoning, we need to select an ontology format and design approach that:

1. Accurately models the domain (controllers, CRDs, OVN resources, traffic flows)
2. Supports semantic queries (SPARQL) for automated documentation generation
3. Enables reasoning and validation (e.g., "which controllers watch deprecated CRDs?")
4. Integrates with existing W3C Semantic Web standards
5. Remains maintainable as the codebase evolves

**Decision Required**: Choose ontology format, URI scheme, class hierarchy, relationship properties, and annotation strategy.

---

## Decision Drivers

- **Machine Readability**: Must support automated extraction and validation
- **Query Power**: Must enable complex queries across controllers, CRDs, and OVN resources
- **Reasoning**: Must support inference (e.g., "if controller C creates resource R, and R is attached to switch S, then C indirectly affects S")
- **Standard Compliance**: Must align with W3C Semantic Web standards (OWL, RDF, SPARQL)
- **Documentation Integration**: Must support existing SKOS annotations from Phase 4-5
- **Maintainability**: Must be updatable as controllers and CRDs evolve
- **Tool Ecosystem**: Must work with standard RDF tools (Apache Jena, rdflib, Protégé)

---

## Considered Options

### 1. Ontology Format

#### Option A: OWL/Turtle (Selected)
- **Pros**: W3C standard, human-readable, supports reasoning, rich tool ecosystem
- **Cons**: More verbose than JSON-LD for simple cases
- **Rationale**: Turtle syntax is more readable than RDF/XML, and OWL provides richer semantics than RDFS alone

#### Option B: JSON-LD
- **Pros**: Familiar JSON syntax, easy to embed in web pages
- **Cons**: Less human-readable for complex ontologies, limited reasoning support
- **Rationale**: Rejected because ontology schemas benefit from Turtle's prefix abbreviations

#### Option C: RDF/XML
- **Pros**: Original RDF format, maximum tool support
- **Cons**: Extremely verbose, difficult to read and maintain
- **Rationale**: Rejected due to poor human readability

### 2. URI Scheme

#### Option A: http://ovn-kubernetes.io/ontology# (Selected)
- **Pros**: Domain-based, clear namespace, supports subdomains for ontology modules
- **Cons**: Requires DNS ownership (documentation-only, not dereferenced)
- **Rationale**: Standard practice for ontologies; URLs don't need to resolve (they're identifiers, not locators)

**Module URIs**:
- Base: `http://ovn-kubernetes.io/ontology#`
- Controller: `http://ovn-kubernetes.io/ontology/controller#`
- CRD: `http://ovn-kubernetes.io/ontology/crd#`
- OVN: `http://ovn-kubernetes.io/ontology/ovn#`
- Flow: `http://ovn-kubernetes.io/ontology/flow#`

#### Option B: Relative URIs (e.g., `#Controller`)
- **Pros**: Simpler, no domain required
- **Cons**: Not globally unique, difficult to merge with external ontologies
- **Rationale**: Rejected due to lack of global uniqueness

### 3. Class Hierarchy

#### Option A: Flat Hierarchy (All classes direct subclasses of owl:Thing)
- **Pros**: Simple, no need to choose hierarchy
- **Cons**: Loses semantic information (e.g., "all controllers are components")

#### Option B: Domain-Driven Hierarchy (Selected)
- **Pros**: Reflects actual domain structure, enables reasoning (e.g., "all ClusterControllers are Controllers")
- **Cons**: Requires careful design to avoid over-nesting

**Selected Hierarchy**:
```
owl:Thing
├── ovnk:Controller
│   ├── ovnk:ClusterController (9 instances)
│   ├── ovnk:ZoneController (12 instances)
│   └── ovnk:NodeController (5 instances)
├── ovnk:CRD
│   ├── ovnk:EgressCRD (4 instances)
│   ├── ovnk:NetworkCRD (5 instances)
│   └── ovnk:RoutingCRD (2 instances)
├── ovnk:OVNResource
│   ├── ovnk:NBDBResource (~25 types)
│   └── ovnk:SBDBResource (~10 types)
├── ovnk:TrafficFlow
│   ├── ovnk:PodTraffic (9 instances)
│   ├── ovnk:ServiceTraffic (5 instances)
│   ├── ovnk:EgressTraffic (5 instances)
│   └── ovnk:IngressTraffic (4 instances)
└── ovnk:Component (watch-factory, nbdb-client, sbdb-client)
```

**Rationale**: Domain hierarchy mirrors actual system architecture (3-tier controller model, CRD categories, NBDB vs SBDB distinction).

### 4. Relationship Properties

#### Option A: Generic Relations (e.g., `relatedTo`)
- **Pros**: Simple, flexible
- **Cons**: Loses semantic precision (what kind of relationship?)

#### Option B: Domain-Specific Object Properties (Selected)
- **Pros**: Precise semantics, enables targeted queries
- **Cons**: Requires more properties to define

**Selected Properties**:
- **Controller → CRD**: `ovnk:watches` (controller watches Kubernetes resource)
- **Controller → OVNResource**: `ovnk:creates`, `ovnk:modifies`, `ovnk:deletes` (controller manipulates OVN resource)
- **Controller → Controller**: `ovnk:manages`, `ovnk:dependsOn` (controller hierarchy and dependencies)
- **CRD → CRD**: `ovnk:references` (cross-CRD dependencies like ClusterNetworkConnect → ClusterUserDefinedNetwork)
- **TrafficFlow → OVNResource**: `ovnk:flowsThrough` (traffic flows through OVN resource)
- **TrafficFlow → Controller**: `ovnk:involves` (traffic flow involves controller)
- **OVNResource → OVNResource**: `ovnk:attachedTo`, `ovnk:connectedTo` (OVN topology)

**Rationale**: Specific properties enable precise SPARQL queries like "which controllers create NAT rules?" (answer: `?controller ovnk:creates ovn:NAT`).

### 5. Annotation Strategy

#### Option A: RDFS Labels and Comments Only
- **Pros**: Simple, standard
- **Cons**: Limited semantic expressiveness

#### Option B: SKOS Annotations (Selected)
- **Pros**: Richer semantics (skos:definition, skos:example, skos:altLabel), integrates with existing Phase 4-5 documentation
- **Cons**: Additional vocabulary to learn

**Selected SKOS Properties**:
- `skos:definition`: Formal definition (what is this resource?)
- `skos:example`: Concrete example (e.g., "10.244.0.1:80 -> 10.244.0.2:8080")
- `skos:altLabel`: Alternative names (e.g., "GR" for "Gateway Router")
- `rdfs:label`: Display name
- `rdfs:comment`: Additional notes

**Rationale**: SKOS annotations were already used in Phase 4-5 traffic flow documentation; reusing them provides consistency.

### 6. Literal Property Design

#### Option A: Typed Literals with XSD Datatypes (Selected)
- **Pros**: Type safety, enables range queries (e.g., "latency < 100µs")
- **Cons**: Slightly more verbose

**Selected Datatypes**:
- `xsd:string`: controllerName, namespace, apiVersion
- `xsd:integer`: priority
- `xsd:decimal`: latency (microseconds), throughput (Mbps)
- `xsd:boolean`: stability flags (e.g., alpha vs stable)

#### Option B: Untyped String Literals
- **Pros**: Simpler
- **Cons**: No type validation, cannot perform numeric queries

**Rationale**: Typed literals enable queries like "which traffic flows have latency > 1000µs?" using SPARQL FILTER.

---

## Decision Outcome

**Chosen Approach**: Modular OWL/Turtle ontology with domain-driven class hierarchy, specific object properties, and SKOS annotations.

### Ontology Structure

**Base Ontology** (`base.ttl`):
- Core classes: Controller, CRD, OVNResource, TrafficFlow, Component
- Core properties: watches, creates, modifies, deletes, manages, dependsOn, flowsThrough, involves
- Data properties: controllerName, apiVersion, priority, latency, namespace, etc.

**Controller Ontology** (`controller.ttl`):
- Imports: base.ttl
- Defines: 26 controller instances (9 cluster, 12 zone, 5 node)
- Dependencies: All zone controllers depend on watch-factory and nbdb-client

**CRD Ontology** (`crd.ttl`):
- Imports: base.ttl
- Defines: 11 CRD instances (4 egress, 4 network, 2 routing, 1 EVPN)
- Metadata: apiVersion, scope, stability, fields, validations
- Cross-references: EgressService → EgressIP, ClusterNetworkConnect → ClusterUserDefinedNetwork

**OVN Ontology** (`ovn.ttl`):
- Imports: base.ttl
- Defines: ~35 OVN resource types (NBDB logical topology, SBDB runtime state)
- Relationships: attachedTo (e.g., ACL attached to PortGroup), connectedTo (e.g., SwitchToRouterPort connected to RouterToSwitchPort)

**Traffic Flow Ontology** (`traffic-flow.ttl`):
- Imports: base.ttl, controller.ttl, ovn.ttl
- Defines: 23 traffic flow instances (4 pod lifecycle, 5 service, 4 egress, 6 advanced, 4 pod-to-pod)
- Metadata: latency, throughput, hasSource, hasDestination
- Relationships: flowsThrough (OVN resources), involves (controllers)

### Prefix Conventions

```turtle
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix ovnk: <http://ovn-kubernetes.io/ontology#> .
@prefix ctrl: <http://ovn-kubernetes.io/ontology/controller#> .
@prefix crd: <http://ovn-kubernetes.io/ontology/crd#> .
@prefix ovn: <http://ovn-kubernetes.io/ontology/ovn#> .
@prefix flow: <http://ovn-kubernetes.io/ontology/flow#> .
```

### Example Instance

```turtle
ctrl:egressip-cluster-controller
    a ovnk:ClusterController ;
    ovnk:controllerName "egressip-cluster-controller" ;
    ovnk:location "cluster-manager" ;
    ovnk:namespace "github.com/ovn-org/ovn-kubernetes/go-controller/pkg/ovn/controller/egressip" ;
    rdfs:label "EgressIP Cluster Controller" ;
    rdfs:comment "Cluster-level EgressIP controller managing IP allocation and node assignment" ;
    skos:definition "Allocates EgressIPs to nodes and coordinates zone controllers" ;
    ovnk:watches <http://ovn-kubernetes.io/ontology/crd#EgressIP> ;
    ovnk:manages ctrl:egressip-zone-controller .
```

---

## Consequences

### Positive

- **Automated Validation**: Can query for missing test coverage (e.g., "which controllers have no E2E tests?")
- **Documentation Generation**: Can auto-generate reference docs from ontology (e.g., "which CRDs does this controller watch?")
- **Reasoning**: Can infer indirect relationships (e.g., "if controller C watches CRD X, and X creates resource Y, then C indirectly affects Y")
- **Consistency Checking**: Can validate that all CRD fields are documented, all controllers are tested
- **Integration**: Can merge with upstream Kubernetes ontologies (if they exist) or OVN ontologies

### Negative

- **Maintenance Burden**: Ontology must be updated when controllers/CRDs change
- **Learning Curve**: Team must learn OWL/Turtle and SPARQL
- **Tool Setup**: Requires SPARQL endpoint (Apache Jena Fuseki) for full query support

### Mitigation Strategies

- **Automated Extraction** (Week 27-30): Build tree-sitter parsers to auto-extract controller metadata from source code
- **CI Validation** (Week 32): Add ontology validation to CI pipeline (check for missing controllers, outdated CRD versions)
- **Documentation** (Week 32): Create SPARQL query cookbook for common use cases

---

## Alternatives Considered

### Alternative 1: JSON Schema

**Approach**: Define controllers, CRDs, and OVN resources in JSON Schema.

**Pros**:
- Familiar JSON syntax
- Strong validation tools (ajv, jsonschema)
- Easy to embed in web apps

**Cons**:
- Limited semantic expressiveness (no relationships, no reasoning)
- No standard query language (would need to write custom JavaScript)
- Difficult to model many-to-many relationships (controller watches multiple CRDs)

**Rejected Because**: Cannot express relationships like "controller watches CRD" or "traffic flow flows through resource" in JSON Schema.

### Alternative 2: GraphQL Schema

**Approach**: Define domain model in GraphQL schema, query via GraphQL endpoint.

**Pros**:
- Modern API design
- Strong typing
- Good developer experience

**Cons**:
- Not a knowledge representation format (it's an API schema)
- No reasoning support
- Requires custom resolver implementation for queries
- Not designed for semantic web integration

**Rejected Because**: GraphQL is for APIs, not knowledge graphs. We need semantic reasoning, not API endpoints.

### Alternative 3: SQL Database Schema

**Approach**: Model controllers, CRDs, and resources in relational database (PostgreSQL).

**Pros**:
- Mature query language (SQL)
- Strong consistency guarantees
- Excellent tool support

**Cons**:
- Difficult to model hierarchies and many-to-many relationships (requires junction tables)
- No standard for exporting knowledge graphs
- Cannot integrate with Semantic Web tools
- Rigid schema (difficult to extend)

**Rejected Because**: Relational databases are not designed for knowledge graphs. Representing "controller C watches CRD X which creates resource Y which is attached to switch Z" requires complex joins.

---

## Design Patterns

### Pattern 1: Hierarchical Controllers

**Problem**: Cluster controllers manage zone controllers (e.g., egressip-cluster-controller manages egressip-zone-controller).

**Solution**: Use `ovnk:manages` property:
```turtle
ctrl:egressip-cluster-controller
    ovnk:manages ctrl:egressip-zone-controller .
```

**Query**: "Which zone controllers are managed by cluster controllers?"
```sparql
SELECT ?cluster ?zone WHERE {
    ?cluster a ovnk:ClusterController .
    ?cluster ovnk:manages ?zone .
    ?zone a ovnk:ZoneController .
}
```

### Pattern 2: CRD Lifecycle

**Problem**: Controllers watch CRDs and create OVN resources.

**Solution**: Use `ovnk:watches` and `ovnk:creates`:
```turtle
ctrl:egressip-zone-controller
    ovnk:watches crd:EgressIP ;
    ovnk:creates ovn:NAT .
```

**Query**: "Which OVN resources does EgressIP create?"
```sparql
SELECT ?resource WHERE {
    ?controller ovnk:watches crd:EgressIP .
    ?controller ovnk:creates ?resource .
}
```

### Pattern 3: Traffic Flow Topology

**Problem**: Traffic flows through multiple OVN resources (switch → router → gateway).

**Solution**: Use `ovnk:flowsThrough` property:
```turtle
flow:clusterip-cross-node
    ovnk:flowsThrough ovn:NodeSwitch ;
    ovnk:flowsThrough ovn:ServiceLoadBalancer ;
    ovnk:flowsThrough ovn:ClusterRouter .
```

**Query**: "Which traffic flows use the ClusterRouter?"
```sparql
SELECT ?flow WHERE {
    ?flow ovnk:flowsThrough ovn:ClusterRouter .
}
```

### Pattern 4: Priority Hierarchy

**Problem**: EgressService (priority 125) overrides EgressIP (priority 120).

**Solution**: Model priority as data property:
```turtle
crd:EgressService
    ovnk:priority 125 .

crd:EgressIP
    ovnk:priority 120 .
```

**Query**: "Which egress CRDs have higher priority than EgressIP?"
```sparql
SELECT ?crd ?priority WHERE {
    ?crd a ovnk:EgressCRD .
    ?crd ovnk:priority ?priority .
    FILTER(?priority > 120)
}
ORDER BY DESC(?priority)
```

---

## Validation Strategy

### Structural Validation (Week 25-26)

**Tool**: Apache Jena Riot or rdflib
**Command**: `riot --validate base.ttl controller.ttl crd.ttl ovn.ttl traffic-flow.ttl`

**Checks**:
- Syntax correctness (valid Turtle)
- Prefix resolution (all prefixes defined)
- URI validity (no broken references)

### Semantic Validation (Week 32)

**Tool**: HermiT or Pellet reasoner
**Checks**:
- Class consistency (no contradictions)
- Property domain/range violations (e.g., ovnk:watches must link Controller to CRD)
- Cardinality constraints (e.g., controller must watch at least one resource)

**Example Constraint**:
```turtle
ovnk:Controller
    rdfs:subClassOf [
        a owl:Restriction ;
        owl:onProperty ovnk:controllerName ;
        owl:cardinality 1 ;  # exactly one controllerName
    ] .
```

### Completeness Validation (Week 32)

**Query**: "Which controllers have no E2E tests?" (requires test metadata extraction in Week 29)
```sparql
SELECT ?controller WHERE {
    ?controller a ovnk:Controller .
    FILTER NOT EXISTS { ?controller ovnk:hasE2ETest ?test }
}
```

---

## Future Extensions

### Extension 1: Kubernetes Core Resources

**Goal**: Model Pods, Services, Nodes as ontology instances, link to controllers.

**Example**:
```turtle
k8s:Pod
    a ovnk:KubernetesResource ;
    ovnk:apiVersion "v1" ;
    ovnk:watchedBy ctrl:pod-zone-controller .
```

### Extension 2: Performance Metrics

**Goal**: Link traffic flows to actual measured latency/throughput from benchmarks.

**Example**:
```turtle
flow:pod-to-pod-same-node
    ovnk:latency 30.0 ;  # design spec
    ovnk:measuredLatency 28.5 ;  # actual benchmark
    ovnk:benchmark <http://ovn-kubernetes.io/benchmark#2026-04-20> .
```

### Extension 3: Dependency Graph

**Goal**: Visualize controller dependencies (e.g., "zone controllers depend on watch-factory").

**Query**: "Which controllers depend on nbdb-client?"
```sparql
SELECT ?controller WHERE {
    ?controller ovnk:dependsOn ctrl:nbdb-client .
}
```

**Visualization**: Generate DOT graph for Graphviz.

---

## References

- **OWL 2 Web Ontology Language Primer**: https://www.w3.org/TR/owl2-primer/
- **SKOS Simple Knowledge Organization System**: https://www.w3.org/TR/skos-reference/
- **SPARQL 1.1 Query Language**: https://www.w3.org/TR/sparql11-query/
- **Apache Jena**: https://jena.apache.org/
- **rdflib (Python)**: https://rdflib.readthedocs.io/
- **Dublin Core Metadata**: https://www.dublincore.org/specifications/dublin-core/dcmi-terms/
- **FOAF (Friend of a Friend)**: http://xmlns.com/foaf/spec/

---

## Appendix: Complete Class Hierarchy

```
owl:Thing
├── ovnk:Controller
│   ├── ovnk:ClusterController
│   │   ├── ctrl:egressip-cluster-controller
│   │   ├── ctrl:egressservice-cluster-controller
│   │   ├── ctrl:node-zone-interconnect-controller
│   │   ├── ctrl:persistentips-cluster-controller
│   │   ├── ctrl:ipam-cluster-controller
│   │   ├── ctrl:admin-network-policy-cluster-controller
│   │   ├── ctrl:namespace-cluster-controller
│   │   ├── ctrl:clusteruserdefinednetwork-cluster-controller
│   │   └── ctrl:clusternetworkconnect-cluster-controller
│   ├── ovnk:ZoneController
│   │   ├── ctrl:egressip-zone-controller
│   │   ├── ctrl:egressfirewall-zone-controller
│   │   ├── ctrl:egressqos-zone-controller
│   │   ├── ctrl:networkqos-zone-controller
│   │   ├── ctrl:service-zone-controller
│   │   ├── ctrl:pod-zone-controller
│   │   ├── ctrl:namespace-zone-controller
│   │   ├── ctrl:node-zone-controller
│   │   ├── ctrl:network-policy-zone-controller
│   │   ├── ctrl:userdefinednetwork-zone-controller
│   │   ├── ctrl:clusteruserdefinednetwork-zone-controller
│   │   └── ctrl:admin-network-policy-zone-controller
│   └── ovnk:NodeController
│       ├── ctrl:cni-node-controller
│       ├── ctrl:gateway-node-controller
│       ├── ctrl:node-manager
│       ├── ctrl:egressservice-node-controller
│       └── ctrl:egressip-node-controller
├── ovnk:CRD
│   ├── ovnk:EgressCRD
│   │   ├── crd:EgressIP
│   │   ├── crd:EgressFirewall
│   │   ├── crd:EgressQoS
│   │   └── crd:EgressService
│   ├── ovnk:NetworkCRD
│   │   ├── crd:UserDefinedNetwork
│   │   ├── crd:ClusterUserDefinedNetwork
│   │   ├── crd:ClusterNetworkConnect
│   │   ├── crd:NetworkQoS
│   │   └── crd:VTEP
│   └── ovnk:RoutingCRD
│       ├── crd:RouteAdvertisements
│       └── crd:AdminPolicyBasedExternalRoute
├── ovnk:OVNResource
│   ├── ovnk:NBDBResource
│   │   ├── ovnk:LogicalSwitch
│   │   │   ├── ovn:NodeSwitch
│   │   │   ├── ovn:JoinSwitch
│   │   │   ├── ovn:TransitSwitch
│   │   │   └── ovn:UDNSwitch
│   │   ├── ovnk:LogicalRouter
│   │   │   ├── ovn:ClusterRouter
│   │   │   ├── ovn:GatewayRouter
│   │   │   ├── ovn:TransitRouter
│   │   │   └── ovn:UDNRouter
│   │   ├── ovnk:LogicalSwitchPort
│   │   │   ├── ovn:PodLogicalSwitchPort
│   │   │   ├── ovn:RouterToSwitchPort
│   │   │   └── ovn:LocalnetPort
│   │   ├── ovnk:LogicalRouterPort
│   │   │   ├── ovn:SwitchToRouterPort
│   │   │   ├── ovn:GatewayRouterPort
│   │   │   └── ovn:DistributedGatewayPort
│   │   ├── ovnk:LoadBalancer
│   │   │   ├── ovn:ServiceLoadBalancer
│   │   │   └── ovn:IdlingLoadBalancer
│   │   ├── ovnk:NAT
│   │   │   ├── ovn:SNAT
│   │   │   ├── ovn:EgressIPSNAT
│   │   │   ├── ovn:EgressServiceSNAT
│   │   │   └── ovn:DNAT
│   │   ├── ovnk:ACL
│   │   │   ├── ovn:EgressFirewallACL
│   │   │   ├── ovn:NetworkPolicyACL
│   │   │   ├── ovn:AdminNetworkPolicyACL
│   │   │   └── ovn:DefaultDenyACL
│   │   ├── ovnk:PortGroup
│   │   │   ├── ovn:NamespacePortGroup
│   │   │   ├── ovn:NetworkPolicyPortGroup
│   │   │   └── ovn:EgressFirewallPortGroup
│   │   ├── ovnk:QoS
│   │   │   ├── ovn:EgressQoSRule
│   │   │   └── ovn:NetworkQoSRule
│   │   ├── ovn:AddressSet
│   │   ├── ovn:LogicalRouterStaticRoute
│   │   ├── ovn:LogicalRouterPolicy
│   │   ├── ovn:DHCPOptions
│   │   ├── ovn:DNS
│   │   ├── ovn:Meter
│   │   └── ovn:BFD
│   └── ovnk:SBDBResource
│       ├── ovn:PortBinding
│       ├── ovn:Chassis
│       ├── ovn:Datapath
│       ├── ovn:LogicalFlow
│       ├── ovn:MulticastGroup
│       ├── ovn:MACBinding
│       └── ovn:ServiceMonitor
├── ovnk:TrafficFlow
│   ├── ovnk:PodTraffic
│   │   ├── flow:pod-creation
│   │   ├── flow:network-attachment
│   │   ├── flow:ipam-allocation
│   │   ├── flow:pod-deletion
│   │   ├── flow:admin-network-policy
│   │   ├── flow:udn-layer3-traffic
│   │   ├── flow:udn-interconnect
│   │   ├── flow:evpn-integration
│   │   └── flow:pod-to-pod-same-node
│   ├── ovnk:ServiceTraffic
│   │   ├── flow:service-creation
│   │   ├── flow:clusterip-same-node
│   │   ├── flow:clusterip-cross-node
│   │   ├── flow:nodeport-traffic
│   │   └── flow:loadbalancer-traffic
│   ├── ovnk:EgressTraffic
│   │   ├── flow:egressip-allocation
│   │   ├── flow:egressip-same-node
│   │   ├── flow:egressip-cross-node
│   │   ├── flow:egressfirewall-evaluation
│   │   └── flow:pod-to-external
│   └── ovnk:IngressTraffic
│       ├── flow:bgp-route-advertisement
│       ├── flow:external-gateway-routing
│       ├── flow:pod-to-pod-cross-node-same-zone
│       └── flow:pod-to-pod-cross-zone
└── ovnk:Component
    ├── ctrl:watch-factory
    ├── ctrl:nbdb-client
    └── ctrl:sbdb-client
```

---

## Appendix: Complete Property Catalog

### Object Properties (Relationships)

| Property | Domain | Range | Description |
|----------|--------|-------|-------------|
| `ovnk:watches` | Controller | CRD | Controller watches Kubernetes resource |
| `ovnk:creates` | Controller | OVNResource | Controller creates OVN resource |
| `ovnk:modifies` | Controller | OVNResource | Controller modifies OVN resource |
| `ovnk:deletes` | Controller | OVNResource | Controller deletes OVN resource |
| `ovnk:manages` | Controller | Controller | Controller manages another controller |
| `ovnk:dependsOn` | Controller | Component | Controller depends on component |
| `ovnk:references` | CRD | CRD | CRD references another CRD |
| `ovnk:flowsThrough` | TrafficFlow | OVNResource | Traffic flows through resource |
| `ovnk:involves` | TrafficFlow | Controller | Traffic flow involves controller |
| `ovnk:attachedTo` | OVNResource | OVNResource | Resource attached to another |
| `ovnk:connectedTo` | OVNResource | OVNResource | Resource connected to another |

### Data Properties (Literals)

| Property | Domain | Range | Description |
|----------|--------|-------|-------------|
| `ovnk:controllerName` | Controller | xsd:string | Controller identifier |
| `ovnk:namespace` | Controller | xsd:string | Go package namespace |
| `ovnk:location` | Controller | xsd:string | Deployment location (cluster-manager, master, node) |
| `ovnk:kind` | CRD | xsd:string | Kubernetes kind (e.g., "EgressIP") |
| `ovnk:apiVersion` | CRD | xsd:string | API version (e.g., "k8s.ovn.org/v1") |
| `ovnk:scope` | CRD | xsd:string | Scope (Cluster or Namespaced) |
| `ovnk:stability` | CRD | xsd:string | Stability level (stable, alpha, beta) |
| `ovnk:hasField` | CRD | xsd:string | CRD spec field path |
| `ovnk:validates` | CRD | xsd:string | Validation rule |
| `ovnk:ovsdbTable` | OVNResource | xsd:string | OVSDB table name |
| `ovnk:priority` | OVNResource, CRD | xsd:integer | Priority value |
| `ovnk:matchExpression` | ACL, LogicalFlow | xsd:string | OVN match expression |
| `ovnk:latency` | TrafficFlow | xsd:decimal | Latency in microseconds |
| `ovnk:throughput` | TrafficFlow | xsd:decimal | Throughput in Mbps |
| `ovnk:hasSource` | TrafficFlow | xsd:string | Traffic source |
| `ovnk:hasDestination` | TrafficFlow | xsd:string | Traffic destination |
| `ovnk:protocol` | TrafficFlow | xsd:string | Network protocol (TCP, UDP, VXLAN) |

---

**Last Updated**: 2026-04-20
**Version**: 1.0.0
**Status**: Accepted
