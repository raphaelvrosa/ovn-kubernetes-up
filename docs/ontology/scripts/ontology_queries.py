# ABOUT: Named SPARQL example queries over the merged ontology, used by query_ontology.py.
# ABOUT: Each query uses only terms declared in schema/core.ttl or the generated files.
"""Example queries for docs/ontology/schema/merged/ovnk-merged.ttl.

EXAMPLES maps a name to (category, description, query). PREFIXES is put in
front of every query.
"""

from typing import Dict, Tuple

PREFIXES = """\
PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
PREFIX ctrl: <http://ovn-kubernetes.io/ontology/controller#>
PREFIX crd: <http://ovn-kubernetes.io/ontology/crd#>
PREFIX ovn: <http://ovn-kubernetes.io/ontology/ovn#>
PREFIX flow: <http://ovn-kubernetes.io/ontology/flow#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""

EXAMPLES: Dict[str, Tuple[str, str, str]] = {
    "controllers": ("Controllers", "Documented controllers and the processes they run in", """
SELECT ?controller ?label (GROUP_CONCAT(?process; separator=", ") AS ?processes)
WHERE {
    ?controller a ovnk:Controller ; rdfs:label ?label ; ovnk:hasDocumentation ?page ;
                ovnk:runsIn ?p .
    ?p rdfs:label ?process .
}
GROUP BY ?controller ?label
ORDER BY ?label
"""),
    "controllers-without-page": ("Controllers", "Reconcilers and helpers without a documentation page", """
SELECT ?controller ?kind ?source
WHERE {
    ?controller a ovnk:Controller ; ovnk:controllerKind ?kind ; ovnk:sourceFile ?source .
}
ORDER BY ?kind ?controller
"""),
    "controllers-without-e2e": ("Controllers", "Documented controllers with no E2E feature label", """
SELECT ?controller ?label
WHERE {
    ?controller a ovnk:Controller ; rdfs:label ?label ; ovnk:hasDocumentation ?page .
    FILTER NOT EXISTS { ?controller ovnk:hasE2EFeature ?feature }
}
ORDER BY ?label
"""),
    "crds": ("CRDs", "CRDs with group, served versions and scope", """
SELECT ?kind ?group (GROUP_CONCAT(?version; separator=", ") AS ?versions) ?scope
WHERE {
    ?crd a ovnk:CRD ; ovnk:kind ?kind ; ovnk:apiGroup ?group ; ovnk:apiVersion ?version ;
         ovnk:scope ?scope .
}
GROUP BY ?kind ?group ?scope
ORDER BY ?kind
"""),
    "crd-fields": ("CRDs", "Field paths of the EgressIP CRD", """
SELECT ?field
WHERE { crd:EgressIP ovnk:hasField ?field . }
ORDER BY ?field
"""),
    "ovn-tables": ("OVN", "OVN table classes with their database and table name", """
SELECT ?class ?database ?table
WHERE { ?class ovnk:ovsdbDatabase ?database ; ovnk:ovsdbTable ?table . }
ORDER BY ?database ?table
"""),
    "ovn-roles": ("OVN", "Hand-written OVN topology roles and their table class", """
SELECT ?role ?class ?pattern
WHERE {
    ?role a ?class .
    ?class ovnk:ovsdbTable ?table .
    OPTIONAL { ?role ovnk:namePattern ?pattern }
    FILTER(STRSTARTS(STR(?role), "http://ovn-kubernetes.io/ontology/ovn#"))
}
ORDER BY ?class ?role
"""),
    "controller-watches": ("Relations", "Kinds each controller watches", """
SELECT ?controller ?kind
WHERE { ?controller ovnk:watches ?kind . }
ORDER BY ?controller ?kind
"""),
    "controller-writes": ("Relations", "OVN tables each controller creates, modifies, deletes or manages", """
SELECT ?controller ?operation ?table
WHERE {
    VALUES ?operation { ovnk:creates ovnk:modifies ovnk:deletes ovnk:manages }
    ?controller ?operation ?table .
    ?table ovnk:ovsdbTable ?name .
}
ORDER BY ?controller ?operation ?table
"""),
    "controller-dependencies": ("Relations", "dependsOn, registersWith and notifies between controllers", """
SELECT ?from ?relation ?to
WHERE {
    VALUES ?relation { ovnk:dependsOn ovnk:registersWith ovnk:notifies }
    ?from ?relation ?to .
}
ORDER BY ?from ?relation ?to
"""),
    "traffic-flows": ("Traffic flows", "Traffic flows with type, source and destination", """
SELECT ?flow ?type ?source ?destination
WHERE {
    ?flow a ?type ; ovnk:hasSource ?source ; ovnk:hasDestination ?destination .
    ?type rdfs:subClassOf ovnk:TrafficFlow .
}
ORDER BY ?type ?flow
"""),
    "flow-path": ("Traffic flows", "OVN roles and controllers of each traffic flow that names both", """
SELECT ?flow (GROUP_CONCAT(DISTINCT ?role; separator=", ") AS ?through)
       (GROUP_CONCAT(DISTINCT ?controller; separator=", ") AS ?involves)
WHERE {
    ?flow ovnk:flowsThrough ?role .
    ?flow ovnk:involves ?controller .
}
GROUP BY ?flow
ORDER BY ?flow
"""),
    "neo4j-labels": ("Runtime", "Classes behind each Neo4j node label of the must-gather graph", """
SELECT ?label ?class
WHERE { ?class ovnk:neo4jLabel ?label . }
ORDER BY ?label
"""),
}
