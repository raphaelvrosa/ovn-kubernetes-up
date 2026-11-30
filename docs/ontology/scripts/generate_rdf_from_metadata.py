#!/usr/bin/env python3
"""
Generate RDF Triples from Extracted Controller Metadata
========================================================
Converts controller_metadata.json to Turtle format.

Requirements:
    pip install rdflib

Usage:
    python3 generate_rdf_from_metadata.py
"""

import json
import sys
from pathlib import Path
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, OWL, XSD


# Ontology namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")
OVN = Namespace("http://ovn-kubernetes.io/ontology/ovn#")


# Map Kubernetes resource kinds to CRD URIs
K8S_RESOURCE_MAPPING = {
    # CRDs
    "EgressIP": CRD.EgressIP,
    "EgressFirewall": CRD.EgressFirewall,
    "EgressQoS": CRD.EgressQoS,
    "EgressService": CRD.EgressService,
    "NetworkQoS": CRD.NetworkQoS,
    "UserDefinedNetwork": CRD.UserDefinedNetwork,
    "ClusterUserDefinedNetwork": CRD.ClusterUserDefinedNetwork,
    "ClusterNetworkConnect": CRD.ClusterNetworkConnect,
    "RouteAdvertisements": CRD.RouteAdvertisements,
    "AdminPolicyBasedExternalRoute": CRD.AdminPolicyBasedExternalRoute,
    "VTEP": CRD.VTEP,

    # Core resources (use ovnk namespace for these)
    "Pod": OVNK.Pod,
    "Service": OVNK.Service,
    "Endpoints": OVNK.Endpoints,
    "Node": OVNK.Node,
    "Namespace": OVNK.Namespace,
    "NetworkPolicy": OVNK.NetworkPolicy,
    "AdminNetworkPolicy": OVNK.AdminNetworkPolicy,
    "BaselineAdminNetworkPolicy": OVNK.BaselineAdminNetworkPolicy,
    "StatefulSet": OVNK.StatefulSet,
}


# Map OVSDB table names to OVN resource URIs
OVSDB_TABLE_MAPPING = {
    # Logical switches and routers
    "Logical_Switch": OVN.NodeSwitch,
    "Logical_Router": OVN.ClusterRouter,
    "Logical_Switch_Port": OVN.PodLogicalSwitchPort,
    "Logical_Router_Port": OVN.SwitchToRouterPort,

    # Load balancers
    "Load_Balancer": OVN.ServiceLoadBalancer,

    # NAT rules
    "NAT": OVN.SNAT,

    # ACLs and port groups
    "ACL": OVN.NetworkPolicyACL,
    "Port_Group": OVN.NamespacePortGroup,

    # QoS
    "QoS": OVN.EgressQoSRule,

    # Address sets
    "Address_Set": OVN.AddressSet,

    # Router policies and static routes
    "Logical_Router_Policy": OVN.LogicalRouterPolicy,
    "Logical_Router_Static_Route": OVN.LogicalRouterStaticRoute,

    # DHCP and DNS
    "DHCP_Options": OVN.DHCPOptions,
    "DNS": OVN.DNS,

    # Meters and BFD
    "Meter": OVN.Meter,
    "BFD": OVN.BFD,

    # SBDB resources
    "Port_Binding": OVN.PortBinding,
    "Chassis": OVN.Chassis,
    "Datapath_Binding": OVN.Datapath,
    "Logical_Flow": OVN.LogicalFlow,
    "Multicast_Group": OVN.MulticastGroup,
    "MAC_Binding": OVN.MACBinding,
    "Service_Monitor": OVN.ServiceMonitor,
}


class RDFGenerator:
    """Generates RDF triples from extracted controller metadata."""

    def __init__(self, metadata_file: Path, output_file: Path):
        self.metadata_file = metadata_file
        self.output_file = output_file
        self.graph = Graph()

        # Bind namespaces
        self.graph.bind("ovnk", OVNK)
        self.graph.bind("ctrl", CTRL)
        self.graph.bind("crd", CRD)
        self.graph.bind("ovn", OVN)
        self.graph.bind("rdf", RDF)
        self.graph.bind("rdfs", RDFS)
        self.graph.bind("owl", OWL)
        self.graph.bind("xsd", XSD)

    def load_metadata(self):
        """Load controller metadata from JSON."""
        print("Loading controller metadata...")
        with open(self.metadata_file, "r") as f:
            self.metadata = json.load(f)
        print(f"  Loaded metadata for {len(self.metadata)} controllers")
        print()

    def generate_rdf(self):
        """Generate RDF triples from metadata."""
        print("Generating RDF triples...")
        print("-" * 80)

        for controller_name, meta in sorted(self.metadata.items()):
            print(f"Processing {controller_name}...")

            # Controller URI
            controller_uri = CTRL[controller_name]

            # Add watches relationships
            for resource_kind in meta.get("watches", []):
                resource_uri = self._get_resource_uri(resource_kind)
                if resource_uri:
                    self.graph.add((controller_uri, OVNK.watches, resource_uri))
                    print(f"  watches: {resource_kind}")

            # Add creates relationships
            for table_name in meta.get("creates", []):
                ovn_resource_uri = self._get_ovn_resource_uri(table_name)
                if ovn_resource_uri:
                    self.graph.add((controller_uri, OVNK.creates, ovn_resource_uri))
                    print(f"  creates: {table_name}")

            # Add modifies relationships
            for table_name in meta.get("modifies", []):
                ovn_resource_uri = self._get_ovn_resource_uri(table_name)
                if ovn_resource_uri:
                    self.graph.add((controller_uri, OVNK.modifies, ovn_resource_uri))
                    print(f"  modifies: {table_name}")

            # Add deletes relationships
            for table_name in meta.get("deletes", []):
                ovn_resource_uri = self._get_ovn_resource_uri(table_name)
                if ovn_resource_uri:
                    self.graph.add((controller_uri, OVNK.deletes, ovn_resource_uri))
                    print(f"  deletes: {table_name}")

        print()
        print(f"Generated {len(self.graph)} RDF triples")
        print()

    def _get_resource_uri(self, resource_kind: str) -> URIRef:
        """Get URI for a Kubernetes resource."""
        return K8S_RESOURCE_MAPPING.get(resource_kind, None)

    def _get_ovn_resource_uri(self, table_name: str) -> URIRef:
        """Get URI for an OVN resource."""
        return OVSDB_TABLE_MAPPING.get(table_name, None)

    def save_rdf(self):
        """Save RDF graph to Turtle file."""
        print(f"Saving RDF to {self.output_file}...")

        # Add header comment
        header = """# ============================================================================
# OVN-Kubernetes Controller Metadata (Extracted from Source Code)
# ============================================================================
# Description: Auto-generated RDF triples from controller source code analysis
# Generated: Week 27-28 (Source Code Extraction Phase)
# Source: controller_metadata.json
# ============================================================================
# This file contains extracted relationships:
# - ovnk:watches (controller → Kubernetes resource)
# - ovnk:creates (controller → OVN resource)
# - ovnk:modifies (controller → OVN resource)
# - ovnk:deletes (controller → OVN resource)
#
# To merge with hand-written ontology:
# 1. Load both controller.ttl and controller_extracted.ttl into SPARQL endpoint
# 2. Run validation queries to check consistency
# 3. Manually review discrepancies
# 4. Update controller.ttl with verified relationships
# ============================================================================

"""

        # Serialize to Turtle
        ttl_content = self.graph.serialize(format="turtle")

        # Write with header
        with open(self.output_file, "w") as f:
            f.write(header)
            f.write(ttl_content)

        print(f"  ✅ Saved {len(self.graph)} triples")
        print()

    def print_summary(self):
        """Print generation summary."""
        print("=" * 80)
        print("RDF Generation Summary")
        print("=" * 80)
        print()

        # Count relationships by type
        watches_count = len(list(self.graph.triples((None, OVNK.watches, None))))
        creates_count = len(list(self.graph.triples((None, OVNK.creates, None))))
        modifies_count = len(list(self.graph.triples((None, OVNK.modifies, None))))
        deletes_count = len(list(self.graph.triples((None, OVNK.deletes, None))))

        print(f"Total triples: {len(self.graph)}")
        print(f"  - ovnk:watches: {watches_count}")
        print(f"  - ovnk:creates: {creates_count}")
        print(f"  - ovnk:modifies: {modifies_count}")
        print(f"  - ovnk:deletes: {deletes_count}")
        print()

        # Count unique controllers
        controllers = set(s for s, p, o in self.graph.triples((None, None, None)))
        print(f"Controllers with extracted relationships: {len(controllers)}")
        print()


def main():
    """Main entry point."""
    script_dir = Path(__file__).parent
    data_dir = script_dir.parent / "data"
    output_dir = script_dir.parent / "schema"

    metadata_file = data_dir / "controller_metadata.json"
    output_file = output_dir / "controller_extracted.ttl"

    if not metadata_file.exists():
        print(f"❌ Metadata file not found: {metadata_file}")
        print("   Run extract_controller_metadata_v2.py first")
        sys.exit(1)

    # Generate RDF
    generator = RDFGenerator(metadata_file, output_file)
    generator.load_metadata()
    generator.generate_rdf()
    generator.save_rdf()
    generator.print_summary()


if __name__ == "__main__":
    main()
