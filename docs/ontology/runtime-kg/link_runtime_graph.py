#!/usr/bin/env python3
"""
Runtime Knowledge Graph Linker
================================
Merges K8s, NBDB, SBDB RDF files and adds cross-resource relationships.

Usage:
    python3 link_runtime_graph.py \
        --k8s k8s-runtime.ttl \
        --nbdb nbdb-runtime.ttl \
        --sbdb sbdb-runtime.ttl \
        --output runtime-kg-linked.ttl
"""

import argparse
import sys
from pathlib import Path
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
RUNTIME = Namespace("http://ovn-kubernetes.io/runtime#")  # Fixed: use # not /

class RuntimeGraphLinker:
    """Links runtime resources across K8s, NBDB, SBDB."""

    def __init__(self):
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('runtime', RUNTIME)
        self.stats = {
            'pod_to_lsp': 0,
            'lsp_to_ls': 0,
            'lsp_to_pb': 0,
            'pb_to_chassis': 0,
            'pod_to_node': 0,
            'errors': 0
        }

    def load_graphs(self, k8s_file: Path, nbdb_file: Path, sbdb_file: Path):
        """Load all RDF files."""
        print("Loading RDF files...")

        if k8s_file.exists():
            print(f"  Loading {k8s_file}...")
            self.graph.parse(str(k8s_file), format='turtle')
        else:
            print(f"  Warning: {k8s_file} not found", file=sys.stderr)

        if nbdb_file.exists():
            print(f"  Loading {nbdb_file}...")
            self.graph.parse(str(nbdb_file), format='turtle')
        else:
            print(f"  Warning: {nbdb_file} not found", file=sys.stderr)

        if sbdb_file.exists():
            print(f"  Loading {sbdb_file}...")
            self.graph.parse(str(sbdb_file), format='turtle')
        else:
            print(f"  Warning: {sbdb_file} not found", file=sys.stderr)

        print(f"  Total triples loaded: {len(self.graph)}")

    def link_pods_to_lsps(self):
        """Link Pods to Logical Switch Ports by matching pod namespace_name to LSP name."""
        print("\nLinking Pods → LSPs...")

        # Query for pods and LSPs, match on name pattern
        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX runtime: <http://ovn-kubernetes.io/runtime/>

        SELECT ?pod ?pod_name ?pod_namespace ?lsp ?lsp_name
        WHERE {
            ?pod a ovnk:Pod ;
                 ovnk:name ?pod_name ;
                 ovnk:namespace ?pod_namespace .

            ?lsp a ovnk:LogicalSwitchPort ;
                 ovnk:name ?lsp_name .

            # Match LSP naming convention: {namespace}_{pod-name}
            FILTER(STRSTARTS(?lsp_name, CONCAT(?pod_namespace, "_")))
            FILTER(STRENDS(?lsp_name, ?pod_name) ||
                   CONTAINS(?lsp_name, CONCAT("_", ?pod_name, "_")) ||
                   ?lsp_name = CONCAT(?pod_namespace, "_", ?pod_name))
        }
        """

        linked_pairs = set()  # Track unique pod→lsp pairs to avoid duplicates

        for row in self.graph.query(query):
            # Verify exact match: lsp_name should be namespace_podname
            expected_lsp_name = f"{row.pod_namespace}_{row.pod_name}"
            if str(row.lsp_name) == expected_lsp_name:
                pair = (str(row.pod), str(row.lsp))
                if pair not in linked_pairs:
                    # Add relationship
                    self.graph.add((row.pod, OVNK.mappedTo, row.lsp))
                    self.graph.add((row.lsp, OVNK.representsPod, row.pod))
                    linked_pairs.add(pair)
                    self.stats['pod_to_lsp'] += 1

        print(f"  Linked {self.stats['pod_to_lsp']} Pod → LSP relationships")

    def link_lsps_to_switches(self):
        """Link LSPs to Logical Switches (already done by extractors, just count)."""
        print("\nCounting LSP → LS relationships...")

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

        SELECT ?lsp ?ls
        WHERE {
            ?lsp ovnk:attachedTo ?ls .
            ?lsp a ovnk:LogicalSwitchPort .
            ?ls a ovnk:LogicalSwitch .
        }
        """

        count = 0
        for row in self.graph.query(query):
            count += 1
        self.stats['lsp_to_ls'] = count

        print(f"  Found {self.stats['lsp_to_ls']} LSP → LS relationships")

    def link_lsps_to_port_bindings(self):
        """Link LSPs to Port Bindings by matching logical port names."""
        print("\nLinking LSPs → Port Bindings...")

        # Query for LSPs and Port Bindings, match on logical_port name
        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>
        PREFIX runtime: <http://ovn-kubernetes.io/runtime/>

        SELECT ?lsp ?lsp_name ?pb ?pb_logical_port
        WHERE {
            ?lsp a ovnk:LogicalSwitchPort ;
                 ovnk:name ?lsp_name .

            ?pb a ovnk:PortBinding ;
                ovnk:logicalPort ?pb_logical_port .

            # Match on logical port name
            FILTER(?lsp_name = ?pb_logical_port)
        }
        """

        linked_pairs = set()

        for row in self.graph.query(query):
            pair = (str(row.lsp), str(row.pb))
            if pair not in linked_pairs:
                self.graph.add((row.lsp, OVNK.hasBinding, row.pb))
                self.graph.add((row.pb, OVNK.bindsPort, row.lsp))
                linked_pairs.add(pair)
                self.stats['lsp_to_pb'] += 1

        print(f"  Linked {self.stats['lsp_to_pb']} LSP → PortBinding relationships")

    def link_port_bindings_to_chassis(self):
        """Link Port Bindings to Chassis (already done by extractors, just count)."""
        print("\nCounting PortBinding → Chassis relationships...")

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

        SELECT ?pb ?chassis
        WHERE {
            ?pb ovnk:boundTo ?chassis .
            ?pb a ovnk:PortBinding .
            ?chassis a ovnk:Chassis .
        }
        """

        count = 0
        for row in self.graph.query(query):
            count += 1
        self.stats['pb_to_chassis'] = count

        print(f"  Found {self.stats['pb_to_chassis']} PortBinding → Chassis relationships")

    def link_pods_to_nodes(self):
        """Count existing Pod → Node relationships."""
        print("\nCounting Pod → Node relationships...")

        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

        SELECT ?pod ?node
        WHERE {
            ?pod ovnk:scheduledOn ?node .
            ?pod a ovnk:Pod .
            ?node a ovnk:Node .
        }
        """

        count = 0
        for row in self.graph.query(query):
            count += 1
        self.stats['pod_to_node'] = count

        print(f"  Found {self.stats['pod_to_node']} Pod → Node relationships")

    def add_inferred_relationships(self):
        """Add inferred transitive relationships."""
        print("\nAdding inferred relationships...")

        # Pod → Chassis (via Pod → LSP → PB → Chassis)
        query = """
        PREFIX ovnk: <http://ovn-kubernetes.io/ontology#>

        SELECT ?pod ?chassis
        WHERE {
            ?pod a ovnk:Pod ;
                 ovnk:mappedTo ?lsp .
            ?lsp ovnk:hasBinding ?pb .
            ?pb ovnk:boundTo ?chassis .
        }
        """

        inferred_count = 0
        for row in self.graph.query(query):
            self.graph.add((row.pod, OVNK.runningOnChassis, row.chassis))
            inferred_count += 1

        print(f"  Added {inferred_count} inferred Pod → Chassis relationships")

    def link_all(self):
        """Link all resources."""
        print("=" * 60)
        print("Runtime Knowledge Graph Linking")
        print("=" * 60)

        self.link_pods_to_lsps()
        self.link_lsps_to_switches()
        self.link_lsps_to_port_bindings()
        self.link_port_bindings_to_chassis()
        self.link_pods_to_nodes()
        self.add_inferred_relationships()

        print("\n" + "=" * 60)
        print("Linking Statistics:")
        print("=" * 60)
        for relationship, count in self.stats.items():
            if relationship != 'errors' or count > 0:
                print(f"  {relationship.replace('_', ' → ').upper()}: {count}")
        # Add stub controller nodes for bridge relationships
        self.create_stub_controllers()

        print(f"\nTotal triples in linked graph: {len(self.graph)}")
        print("=" * 60)

        return self.graph

    def create_stub_controllers(self):
        """
        Create stub Controller nodes for any controllers referenced in bridge relationships.
        This allows the Neo4j importer to create the bridge relationships even though
        the full controller data comes from the architectural ontology import.
        """
        from rdflib import URIRef, RDF, RDFS, Literal
        from controller_inference import ControllerInference

        print("\nCreating stub controller nodes for bridge relationships...")

        controllers_referenced = set()

        # Find all controllers referenced in managedBy, generatedBy, etc.
        for s, p, o in self.graph:
            pred_str = str(p)
            if 'managedBy' in pred_str or 'generatedBy' in pred_str or 'createdBy' in pred_str or 'watchedBy' in pred_str:
                if isinstance(o, URIRef) and 'controller' in str(o):
                    controllers_referenced.add(o)

        # Create minimal stub nodes for each controller
        for controller_uri in controllers_referenced:
            controller_name = str(controller_uri).split('/')[-1]

            # Add minimal triples so the node exists
            self.graph.add((controller_uri, RDF.type, OVNK.Controller))
            self.graph.add((controller_uri, OVNK.name, Literal(controller_name)))
            self.graph.add((controller_uri, RDFS.label, Literal(f"Controller: {controller_name}")))

        if controllers_referenced:
            print(f"  Created {len(controllers_referenced)} stub controller nodes")
        else:
            print(f"  No bridge relationships found")


def main():
    parser = argparse.ArgumentParser(
        description='Link runtime knowledge graph resources'
    )
    parser.add_argument(
        '--k8s',
        type=Path,
        required=True,
        help='K8s runtime RDF file'
    )
    parser.add_argument(
        '--nbdb',
        type=Path,
        required=True,
        help='NBDB runtime RDF file'
    )
    parser.add_argument(
        '--sbdb',
        type=Path,
        required=True,
        help='SBDB runtime RDF file'
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path('runtime-kg-linked.ttl'),
        help='Output linked RDF file'
    )

    args = parser.parse_args()

    linker = RuntimeGraphLinker()
    linker.load_graphs(args.k8s, args.nbdb, args.sbdb)
    graph = linker.link_all()

    # Serialize to Turtle
    print(f"\nWriting linked graph to {args.output}...")
    graph.serialize(destination=str(args.output), format='turtle')
    print(f"✅ Linking complete: {args.output}")

    sys.exit(0)


if __name__ == '__main__':
    main()
