#!/usr/bin/env python3
# ABOUT: Imports controllers, CRDs, traffic flows and controller watch relations from the merged
# ABOUT: ontology into Neo4j as :ArchitecturalEntity nodes (not wired into the must-gather pipeline).
"""
Architectural Ontology Importer

Extracts architectural entities (Controllers, CRDs, TrafficFlows) from
ovnk-merged.ttl and imports them to Neo4j as ArchitecturalEntity nodes.

This creates the design-time layer of the unified knowledge graph. Nothing in the
must-gather pipeline links runtime nodes to these entities yet.

Usage:
    python3 import_architectural_ontology.py \
        --ontology ../schema/merged/ovnk-merged.ttl \
        --neo4j-uri bolt://localhost:7687 \
        --neo4j-user neo4j \
        --neo4j-password <password>
"""

import argparse
import logging
import sys
from pathlib import Path
from rdflib import Graph, RDF, RDFS, Namespace, Literal

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")
FLOW = Namespace("http://ovn-kubernetes.io/ontology/flow#")

# Process roles a controller can be typed with, besides ovnk:Controller
CONTROLLER_LAYERS = [OVNK.ClusterController, OVNK.ZoneController, OVNK.NodeController]

# Traffic flow classes imported as :TrafficFlow nodes
TRAFFIC_FLOW_TYPES = [OVNK.PodTraffic, OVNK.ServiceTraffic]


def local_name(uri) -> str:
    """Return the part of an IRI after '#'."""
    return str(uri).split('#')[-1]


class ArchitecturalOntologyImporter:
    """
    Import architectural entities from the merged OWL ontology to Neo4j.

    Creates nodes for:
    - Controllers (ctrl: individuals)
    - CRDs (crd: individuals)
    - TrafficFlows (flow: individuals typed ovnk:PodTraffic or ovnk:ServiceTraffic)

    All nodes labeled as :ArchitecturalEntity for separation from runtime instances.
    """

    def __init__(self, ontology_path: Path, driver):
        """
        Initialize importer.

        Args:
            ontology_path: Path to ovnk-merged.ttl
            driver: an open neo4j driver; the importer closes it in close()
        """
        self.ontology_path = Path(ontology_path)
        self.graph = Graph()
        self.driver = driver
        self.stats = {
            'controllers': 0,
            'crds': 0,
            'traffic_flows': 0,
            'relationships': 0,
        }

        if not self.ontology_path.exists():
            raise FileNotFoundError(f"Ontology not found: {self.ontology_path}")

        self._load_ontology()

    def _load_ontology(self):
        """Load ontology from file."""
        logger.info(f"Loading ontology: {self.ontology_path}")
        self.graph.parse(str(self.ontology_path), format='turtle')
        logger.info(f"Loaded {len(self.graph)} triples")

    def _controllers(self):
        """Controller individuals in the ctrl: namespace."""
        return sorted(c for c in self.graph.subjects(RDF.type, OVNK.Controller)
                      if str(c).startswith(str(CTRL)))

    def import_controllers(self):
        """Import Controller individuals; layer lists their process roles."""
        logger.info("Importing Controllers...")

        with self.driver.session() as session:
            for controller_uri in self._controllers():
                layers = [local_name(t) for t in CONTROLLER_LAYERS
                          if (controller_uri, RDF.type, t) in self.graph]

                session.run("""
                    MERGE (c:Controller:ArchitecturalEntity {id: $id})
                    SET c.name = $name,
                        c.file_path = $file_path,
                        c.layer = $layer,
                        c.description = $description,
                        c.uri = $uri,
                        c.entity_type = 'Controller'
                """, id=local_name(controller_uri),
                     name=self._get_literal(controller_uri, RDFS.label) or local_name(controller_uri),
                     file_path=self._get_literal(controller_uri, OVNK.sourceFile),
                     layer=','.join(layers),
                     description=self._get_literal(controller_uri, RDFS.comment),
                     uri=str(controller_uri))

                self.stats['controllers'] += 1

        logger.info(f"  Imported {self.stats['controllers']} controllers")

    def import_crds(self):
        """Import CRD individuals (crd: namespace, typed ovnk:CRD)."""
        logger.info("Importing CRDs...")

        with self.driver.session() as session:
            for crd_uri in sorted(self.graph.subjects(RDF.type, OVNK.CRD)):
                if not str(crd_uri).startswith(str(CRD)):
                    continue

                session.run("""
                    MERGE (crd:CRD:ArchitecturalEntity {id: $id})
                    SET crd.name = $id,
                        crd.kind = $kind,
                        crd.apiGroup = $api_group,
                        crd.apiVersion = $api_version,
                        crd.uri = $uri,
                        crd.entity_type = 'CRD'
                """, id=local_name(crd_uri),
                     kind=self._get_literal(crd_uri, OVNK.kind),
                     api_group=self._get_literal(crd_uri, OVNK.apiGroup),
                     api_version=self._get_literal(crd_uri, OVNK.apiVersion),
                     uri=str(crd_uri))

                self.stats['crds'] += 1

        logger.info(f"  Imported {self.stats['crds']} CRDs")

    def import_traffic_flows(self):
        """Import TrafficFlow individuals (label, source, destination, description)."""
        logger.info("Importing TrafficFlows...")

        with self.driver.session() as session:
            for flow_type in TRAFFIC_FLOW_TYPES:
                for flow_uri in sorted(self.graph.subjects(RDF.type, flow_type)):
                    flow_id = local_name(flow_uri)

                    session.run("""
                        MERGE (flow:TrafficFlow:ArchitecturalEntity {id: $id})
                        SET flow.name = $id,
                            flow.label = $label,
                            flow.source = $source,
                            flow.destination = $destination,
                            flow.description = $description,
                            flow.uri = $uri,
                            flow.entity_type = 'TrafficFlow',
                            flow.flow_type = $flow_type
                    """, id=flow_id,
                         label=self._get_literal(flow_uri, RDFS.label),
                         source=self._get_literal(flow_uri, OVNK.hasSource),
                         destination=self._get_literal(flow_uri, OVNK.hasDestination),
                         description=self._get_literal(flow_uri, RDFS.comment),
                         uri=str(flow_uri),
                         flow_type=local_name(flow_type))

                    self.stats['traffic_flows'] += 1

        logger.info(f"  Imported {self.stats['traffic_flows']} traffic flows")

    def import_relationships(self):
        """
        Import relationships between architectural entities.

        Relationships:
        - Controller -[:WATCHES]-> CRD               (ovnk:watches a crd: individual)
        - Controller -[:WATCHESRESOURCE]-> K8sResource (ovnk:watches an ovnk: class, e.g. ovnk:Node)
        - Controller.creates = [OVN table class names] (ovnk:creates)
        """
        logger.info("Importing relationships...")

        with self.driver.session() as session:
            for controller_uri in self._controllers():
                controller_id = local_name(controller_uri)

                for target in sorted(self.graph.objects(controller_uri, OVNK.watches)):
                    if str(target).startswith(str(CRD)):
                        session.run("""
                            MATCH (controller:Controller {id: $controller_id})
                            MATCH (crd:CRD {id: $crd_id})
                            MERGE (controller)-[:WATCHES]->(crd)
                        """, controller_id=controller_id, crd_id=local_name(target))
                    elif str(target).startswith(str(OVNK)):
                        # Kubernetes and OVN resource types are classes, so they
                        # become shared K8sResource nodes keyed by class name.
                        session.run("""
                            MERGE (k8s:K8sResource {id: $resource_id})
                            WITH k8s
                            MATCH (controller:Controller {id: $controller_id})
                            MERGE (controller)-[:WATCHESRESOURCE]->(k8s)
                        """, controller_id=controller_id, resource_id=local_name(target))
                    else:
                        continue
                    self.stats['relationships'] += 1

                for resource_uri in sorted(self.graph.objects(controller_uri, OVNK.creates)):
                    if not str(resource_uri).startswith(str(OVNK)):
                        continue

                    # Store as property since resource types are classes, not instances
                    session.run("""
                        MATCH (controller:Controller {id: $controller_id})
                        SET controller.creates = coalesce(controller.creates, []) + $resource_type
                    """, controller_id=controller_id, resource_type=local_name(resource_uri))

                    self.stats['relationships'] += 1

        logger.info(f"  Imported {self.stats['relationships']} relationships")

    def _get_literal(self, subject, predicate):
        """Get literal value from graph."""
        for obj in self.graph.objects(subject, predicate):
            if isinstance(obj, Literal):
                return str(obj)
        return None

    def create_constraints(self):
        """Create Neo4j constraints for architectural entities."""
        logger.info("Creating constraints...")

        constraints = [
            "CREATE CONSTRAINT controller_id IF NOT EXISTS FOR (n:Controller) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT crd_id IF NOT EXISTS FOR (n:CRD) REQUIRE n.id IS UNIQUE",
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
        print(f"Traffic flows imported: {self.stats['traffic_flows']}")
        print(f"Relationships created:  {self.stats['relationships']}")
        print("="*80)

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
    parser.add_argument('--neo4j-uri', default='bolt://localhost:7687',
                       help='Neo4j bolt URI (default: bolt://localhost:7687)')
    parser.add_argument('--neo4j-user', default='neo4j',
                       help='Neo4j username (default: neo4j)')
    parser.add_argument('--neo4j-password', required=True,
                       help='Neo4j password')
    parser.add_argument('--clear', action='store_true',
                       help='Delete existing :ArchitecturalEntity nodes before import')

    args = parser.parse_args()

    from neo4j import GraphDatabase
    driver = GraphDatabase.driver(args.neo4j_uri, auth=(args.neo4j_user, args.neo4j_password))

    try:
        importer = ArchitecturalOntologyImporter(args.ontology, driver)
    except Exception as e:
        logger.error(f"Import failed: {e}")
        driver.close()
        sys.exit(1)

    try:
        if args.clear:
            logger.info("Clearing existing architectural entities...")
            with driver.session() as session:
                session.run("MATCH (n:ArchitecturalEntity) DETACH DELETE n")

        importer.create_constraints()
        importer.import_controllers()
        importer.import_crds()
        importer.import_traffic_flows()
        importer.import_relationships()
        importer.print_summary()

    except Exception as e:
        logger.error(f"Import failed: {e}")
        sys.exit(1)
    finally:
        importer.close()


if __name__ == '__main__':
    main()
