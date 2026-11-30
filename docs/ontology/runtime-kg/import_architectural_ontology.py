#!/usr/bin/env python3
"""
Architectural Ontology Importer

Extracts architectural entities (Controllers, CRDs, Components, TrafficFlows) from
ovnk-merged.ttl and imports them to Neo4j as ArchitecturalEntity nodes.

This creates the design-time layer of the unified knowledge graph.

Usage:
    python3 import_architectural_ontology.py \
        --ontology ../schema/merged/ovnk-merged.ttl \
        --neo4j-uri bolt://localhost:7687 \
        --neo4j-user neo4j \
        --neo4j-password ovnkubernetes
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Dict, List, Set
from rdflib import Graph, RDF, RDFS, OWL, Namespace, Literal
from neo4j import GraphDatabase

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
FLOW = Namespace("http://ovn-kubernetes.io/ontology/flow#")


class ArchitecturalOntologyImporter:
    """
    Import architectural entities from OWL ontology to Neo4j.

    Creates nodes for:
    - Controllers (26 total)
    - CRDs (12 total)
    - Components (architectural components)
    - TrafficFlows (26 documented flows)
    - Managers (controller managers)

    All nodes labeled as :ArchitecturalEntity for separation from runtime instances.
    """

    def __init__(self, ontology_path: str, neo4j_uri: str, neo4j_user: str, neo4j_password: str):
        """
        Initialize importer.

        Args:
            ontology_path: Path to ovnk-merged.ttl
            neo4j_uri: Neo4j bolt URI
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password
        """
        self.ontology_path = Path(ontology_path)
        self.graph = Graph()
        self.driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
        self.stats = {
            'controllers': 0,
            'crds': 0,
            'components': 0,
            'traffic_flows': 0,
            'managers': 0,
            'relationships': 0,
            'watch_relationships': 0,
            'k8s_resources': 0
        }

        if not self.ontology_path.exists():
            raise FileNotFoundError(f"Ontology not found: {self.ontology_path}")

        self._load_ontology()

    def _load_ontology(self):
        """Load ontology from file."""
        logger.info(f"Loading ontology: {self.ontology_path}")
        self.graph.parse(str(self.ontology_path), format='turtle')
        logger.info(f"Loaded {len(self.graph)} triples")

    def import_controllers(self):
        """
        Import Controller instances from ontology.

        Controllers are instances of:
        - ovnk:ClusterController
        - ovnk:ZoneController
        - ovnk:NodeController
        """
        logger.info("Importing Controllers...")

        controller_types = [OVNK.ClusterController, OVNK.ZoneController, OVNK.NodeController]

        with self.driver.session() as session:
            # Find all Controller instances across all types
            for controller_type in controller_types:
                for controller_uri in self.graph.subjects(RDF.type, controller_type):
                    # Controllers use /controller# namespace
                    if 'ovn-kubernetes.io/ontology' not in str(controller_uri):
                        continue

                    controller_id = str(controller_uri).split('#')[-1]
                    controller_layer = str(controller_type).split('#')[-1]

                    # Extract properties
                    name = self._get_literal(controller_uri, OVNK.name)
                    file_path = self._get_literal(controller_uri, OVNK.filePath)
                    description = self._get_literal(controller_uri, RDFS.comment)
                    label = self._get_literal(controller_uri, RDFS.label)

                    # Create Controller node
                    session.run("""
                        MERGE (c:Controller:ArchitecturalEntity {id: $id})
                        SET c.name = $name,
                            c.file_path = $file_path,
                            c.layer = $layer,
                            c.description = $description,
                            c.label = $label,
                            c.uri = $uri,
                            c.entity_type = 'Controller'
                    """, id=controller_id, name=name or controller_id, file_path=file_path,
                         layer=controller_layer, description=description, label=label,
                         uri=str(controller_uri))

                    self.stats['controllers'] += 1

        logger.info(f"  Imported {self.stats['controllers']} controllers")

    def import_crds(self):
        """
        Import CRD instances from ontology.

        CRDs are instances of:
        - ovnk:EgressCRD
        - ovnk:NetworkCRD
        - ovnk:RoutingCRD
        """
        logger.info("Importing CRDs...")

        crd_types = [OVNK.EgressCRD, OVNK.NetworkCRD, OVNK.RoutingCRD]

        with self.driver.session() as session:
            for crd_type in crd_types:
                for crd_uri in self.graph.subjects(RDF.type, crd_type):
                    # CRDs use /crd# namespace
                    if 'ovn-kubernetes.io/ontology' not in str(crd_uri):
                        continue

                    crd_id = str(crd_uri).split('#')[-1]
                    crd_category = str(crd_type).split('#')[-1]

                    name = self._get_literal(crd_uri, OVNK.name)
                    api_version = self._get_literal(crd_uri, OVNK.apiVersion)
                    kind = self._get_literal(crd_uri, OVNK.kind)
                    description = self._get_literal(crd_uri, RDFS.comment)
                    label = self._get_literal(crd_uri, RDFS.label)

                    session.run("""
                        MERGE (crd:CRD:ArchitecturalEntity {id: $id})
                        SET crd.name = $name,
                            crd.apiVersion = $api_version,
                            crd.kind = $kind,
                            crd.category = $category,
                            crd.description = $description,
                            crd.label = $label,
                            crd.uri = $uri,
                            crd.entity_type = 'CRD'
                    """, id=crd_id, name=name or crd_id, api_version=api_version,
                         kind=kind, category=crd_category, description=description,
                         label=label, uri=str(crd_uri))

                    self.stats['crds'] += 1

        logger.info(f"  Imported {self.stats['crds']} CRDs")

    def import_components(self):
        """Import Component instances from ontology."""
        logger.info("Importing Components...")

        with self.driver.session() as session:
            for component_uri in self.graph.subjects(RDF.type, OVNK.Component):
                if not str(component_uri).startswith(str(OVNK)):
                    continue

                component_id = str(component_uri).split('#')[-1]

                name = self._get_literal(component_uri, OVNK.name)
                namespace = self._get_literal(component_uri, OVNK.namespace)
                description = self._get_literal(component_uri, RDFS.comment)

                session.run("""
                    MERGE (comp:Component:ArchitecturalEntity {id: $id})
                    SET comp.name = $name,
                        comp.namespace = $namespace,
                        comp.description = $description,
                        comp.uri = $uri,
                        comp.entity_type = 'Component'
                """, id=component_id, name=name or component_id, namespace=namespace,
                     description=description, uri=str(component_uri))

                self.stats['components'] += 1

        logger.info(f"  Imported {self.stats['components']} components")

    def import_traffic_flows(self):
        """
        Import TrafficFlow instances from traffic-flow.ttl.

        TrafficFlows represent documented traffic patterns with properties:
        - name
        - source
        - destination
        - latency
        - involves (controllers)
        """
        logger.info("Importing TrafficFlows...")

        # Load traffic flow ontology
        flow_graph = Graph()
        flow_path = self.ontology_path.parent / 'handwritten' / 'traffic-flow.ttl'

        if not flow_path.exists():
            logger.warning(f"Traffic flow ontology not found: {flow_path}")
            return

        flow_graph.parse(str(flow_path), format='turtle')
        logger.info(f"Loaded traffic flows: {len(flow_graph)} triples")

        with self.driver.session() as session:
            # Find all traffic flow instances
            for flow_uri in flow_graph.subjects(RDF.type, OVNK.PodTraffic):
                flow_id = str(flow_uri).split('#')[-1]

                label = self._get_literal_from_graph(flow_graph, flow_uri, RDFS.label)
                source = self._get_literal_from_graph(flow_graph, flow_uri, OVNK.hasSource)
                destination = self._get_literal_from_graph(flow_graph, flow_uri, OVNK.hasDestination)
                latency = self._get_literal_from_graph(flow_graph, flow_uri, OVNK.latency)
                description = self._get_literal_from_graph(flow_graph, flow_uri, RDFS.comment)

                session.run("""
                    MERGE (flow:TrafficFlow:ArchitecturalEntity {id: $id})
                    SET flow.name = $name,
                        flow.label = $label,
                        flow.source = $source,
                        flow.destination = $destination,
                        flow.latency_ms = $latency,
                        flow.description = $description,
                        flow.uri = $uri,
                        flow.entity_type = 'TrafficFlow',
                        flow.flow_type = 'PodTraffic'
                """, id=flow_id, name=flow_id, label=label, source=source,
                     destination=destination, latency=float(latency) if latency else None,
                     description=description, uri=str(flow_uri))

                self.stats['traffic_flows'] += 1

            # Import ServiceTraffic flows
            for flow_uri in flow_graph.subjects(RDF.type, OVNK.ServiceTraffic):
                flow_id = str(flow_uri).split('#')[-1]

                label = self._get_literal_from_graph(flow_graph, flow_uri, RDFS.label)
                source = self._get_literal_from_graph(flow_graph, flow_uri, OVNK.hasSource)
                destination = self._get_literal_from_graph(flow_graph, flow_uri, OVNK.hasDestination)
                latency = self._get_literal_from_graph(flow_graph, flow_uri, OVNK.latency)
                description = self._get_literal_from_graph(flow_graph, flow_uri, RDFS.comment)

                session.run("""
                    MERGE (flow:TrafficFlow:ArchitecturalEntity {id: $id})
                    SET flow.name = $name,
                        flow.label = $label,
                        flow.source = $source,
                        flow.destination = $destination,
                        flow.latency_ms = $latency,
                        flow.description = $description,
                        flow.uri = $uri,
                        flow.entity_type = 'TrafficFlow',
                        flow.flow_type = 'ServiceTraffic'
                """, id=flow_id, name=flow_id, label=label, source=source,
                     destination=destination, latency=float(latency) if latency else None,
                     description=description, uri=str(flow_uri))

                self.stats['traffic_flows'] += 1

        logger.info(f"  Imported {self.stats['traffic_flows']} traffic flows")

    def import_watch_relationships(self, watch_file: str):
        """
        Import watchesResource relationships from watch-relationships.ttl.

        These are static architectural relationships showing which controllers
        watch which K8s resources (from CROSS_REFERENCE_MATRIX.md).

        Creates:
        - K8s Resource nodes (if not exist)
        - Controller -[:WATCHESRESOURCE]-> K8sResource relationships

        Args:
            watch_file: Path to watch-relationships.ttl
        """
        if not watch_file or not Path(watch_file).exists():
            logger.info("No watch relationships file provided, skipping...")
            return

        logger.info(f"Importing watch relationships from {watch_file}...")

        # Load watch relationships into a separate graph
        watch_graph = Graph()
        watch_graph.parse(watch_file, format='turtle')

        K8S = Namespace("http://kubernetes.io/api#")
        watch_count = 0
        k8s_resources = set()

        with self.driver.session() as session:
            # Find all watchesResource relationships
            for controller_uri in watch_graph.subjects(RDF.type, OVNK.Controller):
                controller_name = str(watch_graph.value(controller_uri, OVNK.name))
                controller_id = f"controller/{controller_name}"

                for k8s_resource_uri in watch_graph.objects(controller_uri, OVNK.watchesResource):
                    k8s_resource_name = str(k8s_resource_uri).split('#')[-1]
                    k8s_resources.add(k8s_resource_name)

                    # Create K8s resource node if it doesn't exist
                    session.run("""
                        MERGE (k8s:K8sResource {id: $resource_id})
                        ON CREATE SET
                            k8s.name = $resource_name,
                            k8s.resource_type = $resource_name,
                            k8s.uri = $resource_uri
                    """, resource_id=k8s_resource_name,
                         resource_name=k8s_resource_name,
                         resource_uri=str(k8s_resource_uri))

                    # Create watchesResource relationship
                    # Try to match controller by name since it may not have the full path yet
                    result = session.run("""
                        MATCH (controller:Controller)
                        WHERE controller.name = $controller_name OR controller.id = $controller_id
                        MATCH (k8s:K8sResource {id: $resource_id})
                        MERGE (controller)-[:WATCHESRESOURCE]->(k8s)
                    """, controller_name=controller_name,
                         controller_id=controller_id,
                         resource_id=k8s_resource_name)

                    watch_count += 1

        logger.info(f"  Imported {watch_count} watch relationships")
        logger.info(f"  Created {len(k8s_resources)} K8s resource nodes")
        self.stats['watch_relationships'] = watch_count
        self.stats['k8s_resources'] = len(k8s_resources)

    def import_relationships(self):
        """
        Import relationships between architectural entities.

        Relationships:
        - Controller -[:WATCHES]-> CRD
        - Controller -[:CREATES]-> OVNResource
        - Controller -[:MODIFIES]-> OVNResource
        - Controller -[:DELETES]-> OVNResource
        - Component -[:DEPENDS_ON]-> Component
        - TrafficFlow -[:INVOLVES]-> Controller
        """
        logger.info("Importing relationships...")

        with self.driver.session() as session:
            # Controller -[:WATCHES]-> CRD
            for controller_uri in self.graph.subjects(RDF.type, OVNK.Controller):
                if not str(controller_uri).startswith(str(OVNK)):
                    continue

                controller_id = str(controller_uri).split('#')[-1]

                for crd_uri in self.graph.objects(controller_uri, OVNK.watches):
                    if not str(crd_uri).startswith(str(OVNK)):
                        continue

                    crd_id = str(crd_uri).split('#')[-1]

                    session.run("""
                        MATCH (controller:Controller {id: $controller_id})
                        MATCH (crd:CRD {id: $crd_id})
                        MERGE (controller)-[:WATCHES]->(crd)
                    """, controller_id=controller_id, crd_id=crd_id)

                    self.stats['relationships'] += 1

            # Controller -[:CREATES]-> OVNResource (represented as resource type)
            for controller_uri in self.graph.subjects(RDF.type, OVNK.Controller):
                if not str(controller_uri).startswith(str(OVNK)):
                    continue

                controller_id = str(controller_uri).split('#')[-1]

                for resource_uri in self.graph.objects(controller_uri, OVNK.creates):
                    if not str(resource_uri).startswith(str(OVNK)):
                        continue

                    resource_type = str(resource_uri).split('#')[-1]

                    # Store as property since resource types are classes, not instances
                    session.run("""
                        MATCH (controller:Controller {id: $controller_id})
                        SET controller.creates = coalesce(controller.creates, []) + $resource_type
                    """, controller_id=controller_id, resource_type=resource_type)

                    self.stats['relationships'] += 1

            # Component -[:DEPENDS_ON]-> Component
            for component_uri in self.graph.subjects(RDF.type, OVNK.Component):
                if not str(component_uri).startswith(str(OVNK)):
                    continue

                component_id = str(component_uri).split('#')[-1]

                for dep_uri in self.graph.objects(component_uri, OVNK.dependsOn):
                    if not str(dep_uri).startswith(str(OVNK)):
                        continue

                    dep_id = str(dep_uri).split('#')[-1]

                    session.run("""
                        MATCH (comp:Component {id: $component_id})
                        MATCH (dep:Component {id: $dep_id})
                        MERGE (comp)-[:DEPENDS_ON]->(dep)
                    """, component_id=component_id, dep_id=dep_id)

                    self.stats['relationships'] += 1

        logger.info(f"  Imported {self.stats['relationships']} relationships")

    def _get_literal(self, subject, predicate):
        """Get literal value from graph."""
        for obj in self.graph.objects(subject, predicate):
            if isinstance(obj, Literal):
                return str(obj)
        return None

    def _get_literal_from_graph(self, graph, subject, predicate):
        """Get literal value from specific graph."""
        for obj in graph.objects(subject, predicate):
            if isinstance(obj, Literal):
                return str(obj)
        return None

    def create_constraints(self):
        """Create Neo4j constraints for architectural entities."""
        logger.info("Creating constraints...")

        constraints = [
            "CREATE CONSTRAINT controller_id IF NOT EXISTS FOR (n:Controller) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT crd_id IF NOT EXISTS FOR (n:CRD) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT component_id IF NOT EXISTS FOR (n:Component) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT trafficflow_id IF NOT EXISTS FOR (n:TrafficFlow) REQUIRE n.id IS UNIQUE",
        ]

        with self.driver.session() as session:
            for constraint in constraints:
                try:
                    session.run(constraint)
                    logger.debug(f"Created constraint: {constraint[:50]}...")
                except Exception as e:
                    logger.debug(f"Constraint already exists or failed: {e}")

        logger.info("  Constraints created")

    def print_summary(self):
        """Print import summary."""
        print("\n" + "="*80)
        print("ARCHITECTURAL ONTOLOGY IMPORT SUMMARY")
        print("="*80)
        print(f"Controllers imported:   {self.stats['controllers']}")
        print(f"CRDs imported:          {self.stats['crds']}")
        print(f"Components imported:    {self.stats['components']}")
        print(f"Traffic flows imported: {self.stats['traffic_flows']}")
        print(f"Relationships created:  {self.stats['relationships']}")
        print("="*80)
        print(f"\nArchitectural layer ready for unified queries!")
        print()

    def close(self):
        """Close Neo4j connection."""
        self.driver.close()


def main():
    parser = argparse.ArgumentParser(
        description='Import architectural ontology to Neo4j',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    parser.add_argument('--ontology', required=True,
                       help='Path to ovnk-merged.ttl')
    parser.add_argument('--watches', default=None,
                       help='Path to watch-relationships.ttl (optional)')
    parser.add_argument('--neo4j-uri', default='bolt://localhost:7687',
                       help='Neo4j bolt URI (default: bolt://localhost:7687)')
    parser.add_argument('--neo4j-user', default='neo4j',
                       help='Neo4j username (default: neo4j)')
    parser.add_argument('--neo4j-password', default='ovnkubernetes',
                       help='Neo4j password (default: ovnkubernetes)')
    parser.add_argument('--clear', action='store_true',
                       help='Clear existing architectural entities before import')

    args = parser.parse_args()

    try:
        importer = ArchitecturalOntologyImporter(
            args.ontology,
            args.neo4j_uri,
            args.neo4j_user,
            args.neo4j_password
        )

        # Clear existing architectural data if requested
        if args.clear:
            logger.info("Clearing existing architectural entities...")
            with importer.driver.session() as session:
                session.run("MATCH (n:ArchitecturalEntity) DETACH DELETE n")
            logger.info("  Cleared")

        # Create constraints
        importer.create_constraints()

        # Import entities
        importer.import_controllers()
        importer.import_crds()
        importer.import_components()
        importer.import_traffic_flows()

        # Import watch relationships (if provided)
        if args.watches:
            importer.import_watch_relationships(args.watches)

        # Import relationships
        importer.import_relationships()

        # Print summary
        importer.print_summary()

    except Exception as e:
        logger.error(f"Import failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        importer.close()


if __name__ == '__main__':
    main()
