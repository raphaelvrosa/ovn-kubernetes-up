#!/usr/bin/env python3
"""
Generate Watch Relationships for Architectural Ontology

Parses the CROSS_REFERENCE_MATRIX.md to extract which controllers watch which K8s resources,
then generates RDF triples with watchesResource relationships.

These are static architectural relationships (design-time), not runtime relationships.

Usage:
    python3 generate_watch_relationships.py --output watch-relationships.ttl
"""

import argparse
import re
from typing import Dict, List, Set
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS

# Define namespaces
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
K8S = Namespace("http://kubernetes.io/api#")

# Controller name mappings (from docs to URIs)
CONTROLLER_NAME_MAPPINGS = {
    # Exact matches
    'Default Network Cluster': 'default-network-cluster',
    'Zone Cluster': 'zone-cluster',
    'EgressIP Cluster': 'egressip-cluster',
    'EgressService Cluster': 'egressservice-cluster',
    'Default Network Controller': 'default-network-controller',
    'EgressIP Zone': 'egressip-zone',
    'EgressService Zone': 'egressservice-zone',
    'APB Route Master': 'apbroute-master-zone',
    'Network Policy': 'network-policy-zone',
    'Admin Network Policy': 'admin-network-policy-cluster',
    'Egress Firewall': 'egress-firewall-cluster',
    'Network QoS': 'network-qos-zone',
    'Default Node Network': 'default-node-network',
    'User Defined Node Network': 'udn-node-network',
    'Layer2 UDN Controller': 'layer2-udn-zone',
    'Layer3 UDN Controller': 'layer3-udn-zone',
    'Localnet UDN Controller': 'localnet-udn-zone',
    'Services Controller': 'service-zone',
    'UDN Enabled Services Controller': 'udn-enabled-services-zone',
    'Unidling Controller': 'unidling-zone',
    'EndpointSlice Mirror': 'endpointslice-mirror-cluster',
    'User Defined Network Cluster': 'udn-cluster',
    'Network Connect Cluster': 'network-connect-cluster',
    'Network Connect Controller': 'network-connect-zone',
    'DNS Name Resolver': 'dns-nameresolver-cluster',
    'Route Advertisements Cluster': 'route-advertisements-cluster',
    'EgressIP Node': 'egressip-node',
    'EgressService Node': 'egressservice-node',
    'APB Route Node': 'apbroute-node',

    # Variations
    'Network Policy Controller': 'network-policy-zone',
    'Admin Network Policy Controller': 'admin-network-policy-cluster',
    'Egress Firewall Controller': 'egress-firewall-cluster',
    'DNS Name Resolver Cluster': 'dns-nameresolver-cluster',
}

# K8s resource name mappings
K8S_RESOURCE_MAPPINGS = {
    'Node': 'Node',
    'Pod': 'Pod',
    'Service': 'Service',
    'Endpoints': 'Endpoints',
    'EndpointSlice': 'EndpointSlice',
    'Namespace': 'Namespace',
    'NetworkPolicy': 'NetworkPolicy',
    'AdminNetworkPolicy': 'AdminNetworkPolicy',
    'BaselineAdminNetworkPolicy': 'BaselineAdminNetworkPolicy',
    'EgressFirewall': 'EgressFirewall',
    'EgressIP': 'EgressIP',
    'EgressService': 'EgressService',
    'UserDefinedNetwork': 'UserDefinedNetwork',
    'ClusterUserDefinedNetwork': 'ClusterUserDefinedNetwork',
    'ClusterNetworkConnect': 'ClusterNetworkConnect',
    'NetworkAttachmentDefinition': 'NetworkAttachmentDefinition',
    'MultiNetworkPolicy': 'MultiNetworkPolicy',
    'IPAMClaim': 'IPAMClaim',
    'DNSNameResolver': 'DNSNameResolver',
    'RouteAdvertisement': 'RouteAdvertisement',
    'FRRConfiguration': 'FRRConfiguration',
}

# Manually defined watch relationships from CROSS_REFERENCE_MATRIX.md
WATCH_RELATIONSHIPS = {
    'Node': [
        'Default Network Cluster',
        'Zone Cluster',
        'EgressIP Cluster',
        'EgressService Cluster',
        'Default Network Controller',
        'EgressIP Zone',
        'EgressService Zone',
        'APB Route Master',
    ],
    'Pod': [
        'Default Network Controller',
        'Network Policy',
        'Admin Network Policy',
        'Egress Firewall',
        'Network QoS',
        'Default Node Network',
        'User Defined Node Network',
        'Layer2 UDN Controller',
        'Layer3 UDN Controller',
        'Localnet UDN Controller',
    ],
    'Service': [
        'Services Controller',
        'UDN Enabled Services Controller',
        'Unidling Controller',
    ],
    'Endpoints': [
        'Services Controller',
    ],
    'EndpointSlice': [
        'Services Controller',
        'UDN Enabled Services Controller',
        'EndpointSlice Mirror',
    ],
    'Namespace': [
        'Network Policy',
        'Egress Firewall',
        'Network QoS',
        'User Defined Network Cluster',
        'Layer2 UDN Controller',
        'Layer3 UDN Controller',
        'Localnet UDN Controller',
    ],
    'NetworkPolicy': [
        'Network Policy Controller',
    ],
    'AdminNetworkPolicy': [
        'Admin Network Policy Controller',
    ],
    'BaselineAdminNetworkPolicy': [
        'Admin Network Policy Controller',
    ],
    'EgressFirewall': [
        'Egress Firewall Controller',
        'DNS Name Resolver',
    ],
    'EgressIP': [
        'EgressIP Cluster',
        'EgressIP Zone',
        'EgressIP Node',
    ],
    'EgressService': [
        'EgressService Cluster',
        'EgressService Zone',
        'EgressService Node',
    ],
    'UserDefinedNetwork': [
        'User Defined Network Cluster',
    ],
    'ClusterUserDefinedNetwork': [
        'User Defined Network Cluster',
    ],
    'ClusterNetworkConnect': [
        'Network Connect Cluster',
        'Network Connect Controller',
    ],
    'NetworkAttachmentDefinition': [
        'User Defined Network Cluster',
        'EndpointSlice Mirror',
        'Layer2 UDN Controller',
        'Layer3 UDN Controller',
        'Localnet UDN Controller',
    ],
    'MultiNetworkPolicy': [
        'Layer2 UDN Controller',
        'Layer3 UDN Controller',
        'Localnet UDN Controller',
    ],
    'IPAMClaim': [
        'Layer2 UDN Controller',
        'Layer3 UDN Controller',
        'Localnet UDN Controller',
    ],
    'DNSNameResolver': [
        'DNS Name Resolver Cluster',
    ],
    'RouteAdvertisement': [
        'Route Advertisements Cluster',
    ],
    'FRRConfiguration': [
        'Route Advertisements Cluster',
    ],
}


class WatchRelationshipGenerator:
    """Generate RDF triples for controller → K8s resource watch relationships."""

    def __init__(self):
        self.graph = Graph()
        self.graph.bind('ovnk', OVNK)
        self.graph.bind('k8s', K8S)

        self.stats = {
            'controllers': set(),
            'k8s_resources': set(),
            'watch_relationships': 0,
            'errors': []
        }

    def generate_watches(self):
        """Generate all watch relationships from the static matrix."""
        print("Generating watch relationships from CROSS_REFERENCE_MATRIX...")

        for k8s_resource, controllers in WATCH_RELATIONSHIPS.items():
            # Validate K8s resource
            if k8s_resource not in K8S_RESOURCE_MAPPINGS:
                self.stats['errors'].append(f"Unknown K8s resource: {k8s_resource}")
                continue

            k8s_resource_name = K8S_RESOURCE_MAPPINGS[k8s_resource]
            k8s_resource_uri = K8S[k8s_resource_name]

            # Create K8s resource node (minimal metadata)
            self.graph.add((k8s_resource_uri, RDF.type, K8S.Resource))
            self.graph.add((k8s_resource_uri, RDFS.label, Literal(k8s_resource_name)))
            self.stats['k8s_resources'].add(k8s_resource_name)

            for controller in controllers:
                # Map controller name to URI
                if controller not in CONTROLLER_NAME_MAPPINGS:
                    self.stats['errors'].append(f"Unknown controller: {controller}")
                    continue

                controller_name = CONTROLLER_NAME_MAPPINGS[controller]
                controller_uri = OVNK[f'controller/{controller_name}']

                # Create controller stub (will be populated by architectural ontology import)
                self.graph.add((controller_uri, RDF.type, OVNK.Controller))
                self.graph.add((controller_uri, OVNK.name, Literal(controller_name)))
                self.stats['controllers'].add(controller_name)

                # Create watchesResource relationship
                self.graph.add((controller_uri, OVNK.watchesResource, k8s_resource_uri))
                self.stats['watch_relationships'] += 1

        print(f"  Generated {self.stats['watch_relationships']} watch relationships")
        print(f"  Controllers: {len(self.stats['controllers'])}")
        print(f"  K8s Resources: {len(self.stats['k8s_resources'])}")

        if self.stats['errors']:
            print(f"\n  ⚠️  Errors encountered:")
            for error in self.stats['errors']:
                print(f"    - {error}")

    def write_rdf(self, output_file: str):
        """Write RDF graph to file."""
        self.graph.serialize(destination=output_file, format='turtle')
        print(f"\n✅ Wrote {len(self.graph)} triples to {output_file}")

    def print_summary(self):
        """Print generation summary."""
        print("\n" + "="*60)
        print("Watch Relationship Generation Summary")
        print("="*60)
        print(f"  Controllers with watches: {len(self.stats['controllers'])}")
        print(f"  K8s Resources watched: {len(self.stats['k8s_resources'])}")
        print(f"  Total watch relationships: {self.stats['watch_relationships']}")
        print(f"  Total RDF triples: {len(self.graph)}")
        if self.stats['errors']:
            print(f"  Errors: {len(self.stats['errors'])}")
        print("="*60)


def main():
    parser = argparse.ArgumentParser(description='Generate watch relationships for architectural ontology')
    parser.add_argument('--output', default='watch-relationships.ttl',
                        help='Output RDF file (default: watch-relationships.ttl)')

    args = parser.parse_args()

    generator = WatchRelationshipGenerator()
    generator.generate_watches()
    generator.write_rdf(args.output)
    generator.print_summary()

    return 0


if __name__ == '__main__':
    exit(main())
