#!/usr/bin/env python3
"""
Neo4j Loader
============
Load extracted data into Neo4j database.

Minimal implementation for Week 18 validation testing.

Usage:
    python3 load_to_neo4j.py \
        --input /tmp/extracted \
        --neo4j-uri bolt://localhost:7687 \
        --neo4j-user neo4j \
        --neo4j-password password
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from neo4j import GraphDatabase

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class Neo4jLoader:
    """Load extracted data into Neo4j."""

    def __init__(self, uri: str, user: str, password: str):
        """Initialize Neo4j connection."""
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.nodes_created = 0
        self.relationships_created = 0

    def close(self):
        """Close Neo4j connection."""
        self.driver.close()

    def load_k8s_resources(self, data: dict):
        """Load Kubernetes resources."""
        logger.info("Loading Kubernetes resources...")

        with self.driver.session() as session:
            # Load pods
            for pod in data.get('pods', []):
                result = session.run(
                    """
                    MERGE (p:Pod {name: $name, namespace: $namespace})
                    SET p.node = $node,
                        p.phase = $phase,
                        p.pod_ip = $pod_ip,
                        p.labels = $labels,
                        p.containers = $containers,
                        p.host_network = $host_network
                    RETURN p
                    """,
                    name=pod['name'],
                    namespace=pod['namespace'],
                    node=pod.get('node', ''),
                    phase=pod.get('phase', ''),
                    pod_ip=pod.get('pod_ip', ''),
                    labels=json.dumps(pod.get('labels', {})),
                    containers=pod.get('containers', []),
                    host_network=pod.get('host_network', False)
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(data.get('pods', []))} pods")

            # Load services
            for service in data.get('services', []):
                result = session.run(
                    """
                    MERGE (s:Service {name: $name, namespace: $namespace})
                    SET s.cluster_ip = $cluster_ip,
                        s.type = $type,
                        s.selector = $selector
                    RETURN s
                    """,
                    name=service['name'],
                    namespace=service['namespace'],
                    cluster_ip=service.get('cluster_ip', ''),
                    type=service.get('type', 'ClusterIP'),
                    selector=json.dumps(service.get('selector', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(data.get('services', []))} services")

            # Load nodes
            for node in data.get('nodes', []):
                result = session.run(
                    """
                    MERGE (n:Node {name: $name})
                    SET n.labels = $labels,
                        n.hostname = $hostname,
                        n.internal_ip = $internal_ip,
                        n.addresses = $addresses,
                        n.conditions = $conditions
                    RETURN n
                    """,
                    name=node['name'],
                    labels=json.dumps(node.get('labels', {})),
                    hostname=node.get('hostname', ''),
                    internal_ip=node.get('internal_ip', ''),
                    addresses=json.dumps(node.get('addresses', [])),
                    conditions=json.dumps(node.get('conditions', []))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(data.get('nodes', []))} nodes")

            # Create relationships between pods and nodes
            result = session.run(
                """
                MATCH (p:Pod), (n:Node)
                WHERE p.node = n.name AND p.node <> ''
                MERGE (p)-[r:RUNS_ON]->(n)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} pod->node relationships")

            # Create relationships between pods and services (via selectors)
            # This is simplified - would need proper label matching in production
            for service in data.get('services', []):
                if service.get('selector'):
                    # For now, just create a service node
                    # Full implementation would match pods by labels
                    pass

    def load_nbdb(self, data: dict):
        """Load NBDB data."""
        logger.info("Loading OVN NBDB data...")

        nbdb = data.get('nbdb', {})

        with self.driver.session() as session:
            # Load Logical Switch Ports
            lsps = nbdb.get('logical_switch_ports', [])
            for lsp in lsps:
                result = session.run(
                    """
                    MERGE (lsp:LogicalSwitchPort {uuid: $uuid})
                    SET lsp.name = $name,
                        lsp.type = $type,
                        lsp.addresses = $addresses,
                        lsp.external_ids = $external_ids,
                        lsp.enabled = $enabled,
                        lsp.up = $up
                    RETURN lsp
                    """,
                    uuid=lsp.get('uuid', ''),
                    name=lsp.get('name', ''),
                    type=lsp.get('type', ''),
                    addresses=json.dumps(lsp.get('addresses', [])),
                    external_ids=json.dumps(lsp.get('external_ids', {})),
                    enabled=lsp.get('enabled', True),
                    up=lsp.get('up', False)
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(lsps)} LSPs")

            # Load Logical Switches
            lss = nbdb.get('logical_switches', [])
            for ls in lss:
                # Extract port UUIDs from OVSDB format
                port_uuids = self._extract_port_uuids(ls.get('ports', []))

                result = session.run(
                    """
                    MERGE (ls:LogicalSwitch {uuid: $uuid})
                    SET ls.name = $name,
                        ls.external_ids = $external_ids,
                        ls.port_uuids = $port_uuids
                    RETURN ls
                    """,
                    uuid=ls.get('uuid', ''),
                    name=ls.get('name', ''),
                    external_ids=json.dumps(ls.get('external_ids', {})),
                    port_uuids=port_uuids
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(lss)} logical switches")

            # Load Logical Routers
            lrs = nbdb.get('logical_routers', [])
            for lr in lrs:
                result = session.run(
                    """
                    MERGE (lr:LogicalRouter {uuid: $uuid})
                    SET lr.name = $name,
                        lr.external_ids = $external_ids
                    RETURN lr
                    """,
                    uuid=lr.get('uuid', ''),
                    name=lr.get('name', ''),
                    external_ids=json.dumps(lr.get('external_ids', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(lrs)} logical routers")

            # Load ACLs
            acls = nbdb.get('acls', [])
            for acl in acls:
                result = session.run(
                    """
                    MERGE (acl:ACL {uuid: $uuid})
                    SET acl.match = $match,
                        acl.action = $action,
                        acl.direction = $direction,
                        acl.priority = $priority,
                        acl.external_ids = $external_ids
                    RETURN acl
                    """,
                    uuid=acl.get('uuid', ''),
                    match=acl.get('match', ''),
                    action=acl.get('action', ''),
                    direction=acl.get('direction', ''),
                    priority=acl.get('priority', 0),
                    external_ids=json.dumps(acl.get('external_ids', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(acls)} ACLs")

            # Load Port Groups
            pgs = nbdb.get('port_groups', [])
            for pg in pgs:
                result = session.run(
                    """
                    MERGE (pg:PortGroup {uuid: $uuid})
                    SET pg.name = $name,
                        pg.external_ids = $external_ids
                    RETURN pg
                    """,
                    uuid=pg.get('uuid', ''),
                    name=pg.get('name', ''),
                    external_ids=json.dumps(pg.get('external_ids', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(pgs)} port groups")

            # Create Pod -> LSP relationships
            # Match pods to LSPs by naming convention: namespace_podname
            result = session.run(
                """
                MATCH (p:Pod), (lsp:LogicalSwitchPort)
                WHERE lsp.name = p.namespace + '_' + p.name
                MERGE (p)-[r:HAS_LSP]->(lsp)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} pod->LSP relationships")

            # Create LogicalSwitch -> LSP relationships
            # Match by port UUIDs stored in ls.port_uuids
            result = session.run(
                """
                MATCH (ls:LogicalSwitch), (lsp:LogicalSwitchPort)
                WHERE lsp.uuid IN ls.port_uuids
                MERGE (ls)-[r:HAS_LSP]->(lsp)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} LogicalSwitch->LSP relationships")

    def load_sbdb(self, data: dict):
        """Load SBDB data."""
        logger.info("Loading OVN SBDB data...")

        sbdb = data.get('sbdb', {})

        with self.driver.session() as session:
            # Load Chassis
            chassis_list = sbdb.get('chassis', [])
            for chassis in chassis_list:
                result = session.run(
                    """
                    MERGE (c:Chassis {uuid: $uuid})
                    SET c.name = $name,
                        c.hostname = $hostname,
                        c.external_ids = $external_ids,
                        c.other_config = $other_config
                    RETURN c
                    """,
                    uuid=chassis.get('uuid', ''),
                    name=chassis.get('name', ''),
                    hostname=chassis.get('hostname', ''),
                    external_ids=json.dumps(chassis.get('external_ids', {})),
                    other_config=json.dumps(chassis.get('other_config', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(chassis_list)} chassis")

            # Load Datapath Bindings
            dp_bindings = sbdb.get('datapath_bindings', [])
            for dpb in dp_bindings:
                result = session.run(
                    """
                    MERGE (dpb:DatapathBinding {uuid: $uuid})
                    SET dpb.tunnel_key = $tunnel_key,
                        dpb.type = $type,
                        dpb.external_ids = $external_ids,
                        dpb.nb_uuid = $nb_uuid
                    RETURN dpb
                    """,
                    uuid=dpb.get('uuid', ''),
                    tunnel_key=dpb.get('tunnel_key', 0),
                    type=dpb.get('type', ''),
                    external_ids=json.dumps(dpb.get('external_ids', {})),
                    nb_uuid=self._extract_uuid(dpb.get('nb_uuid', ''))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(dp_bindings)} datapath bindings")

            # Load Port Bindings
            port_bindings = sbdb.get('port_bindings', [])
            for pb in port_bindings:
                result = session.run(
                    """
                    MERGE (pb:PortBinding {uuid: $uuid})
                    SET pb.logical_port = $logical_port,
                        pb.type = $type,
                        pb.tunnel_key = $tunnel_key,
                        pb.mac = $mac,
                        pb.chassis_uuid = $chassis_uuid,
                        pb.datapath_uuid = $datapath_uuid,
                        pb.external_ids = $external_ids
                    RETURN pb
                    """,
                    uuid=pb.get('uuid', ''),
                    logical_port=pb.get('logical_port', ''),
                    type=pb.get('type', ''),
                    tunnel_key=pb.get('tunnel_key', 0),
                    mac=json.dumps(pb.get('mac', [])),
                    chassis_uuid=self._extract_uuid(pb.get('chassis')),
                    datapath_uuid=self._extract_uuid(pb.get('datapath')),
                    external_ids=json.dumps(pb.get('external_ids', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(port_bindings)} port bindings")

            # Create LogicalSwitch → DatapathBinding relationships
            result = session.run(
                """
                MATCH (ls:LogicalSwitch), (dpb:DatapathBinding)
                WHERE ls.uuid = dpb.nb_uuid
                MERGE (ls)-[r:HAS_DATAPATH]->(dpb)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} LogicalSwitch->DatapathBinding relationships")

            # Create PortBinding → Chassis relationships
            result = session.run(
                """
                MATCH (pb:PortBinding), (c:Chassis)
                WHERE pb.chassis_uuid <> '' AND pb.chassis_uuid = c.uuid
                MERGE (pb)-[r:BOUND_TO]->(c)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} PortBinding->Chassis relationships")

            # Create LogicalSwitchPort → PortBinding relationships
            result = session.run(
                """
                MATCH (lsp:LogicalSwitchPort), (pb:PortBinding)
                WHERE lsp.name = pb.logical_port
                MERGE (lsp)-[r:HAS_BINDING]->(pb)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} LSP->PortBinding relationships")

    def _extract_uuid(self, field):
        """Extract UUID from OVSDB reference format."""
        if not field:
            return ''
        if isinstance(field, list) and len(field) == 2 and field[0] == 'uuid':
            return field[1]
        return ''

    def _extract_port_uuids(self, ports_field):
        """Extract port UUIDs from LogicalSwitch ports field.

        Handles two OVSDB formats:
        - Single port: ['uuid', 'xxx']
        - Multiple ports: ['set', [['uuid', 'xxx'], ['uuid', 'yyy'], ...]]
        """
        if not ports_field:
            return []

        # Single port: ['uuid', 'xxx']
        if isinstance(ports_field, list) and len(ports_field) == 2 and ports_field[0] == 'uuid':
            return [ports_field[1]]

        # Multiple ports: ['set', [['uuid', 'xxx'], ...]]
        if isinstance(ports_field, list) and len(ports_field) == 2 and ports_field[0] == 'set':
            port_list = ports_field[1]
            if isinstance(port_list, list):
                return [p[1] for p in port_list if isinstance(p, list) and len(p) == 2 and p[0] == 'uuid']

        return []

    def load_udn(self, data: dict):
        """Load UDN resources."""
        logger.info("Loading User Defined Network resources...")

        with self.driver.session() as session:
            # Load namespace-scoped UDNs
            for udn in data.get('namespace_scoped_udns', []):
                result = session.run(
                    """
                    MERGE (u:UserDefinedNetwork {name: $name, namespace: $namespace})
                    SET u.topology = $topology,
                        u.role = $role,
                        u.subnets = $subnets,
                        u.labels = $labels,
                        u.kind = 'UserDefinedNetwork'
                    RETURN u
                    """,
                    name=udn['name'],
                    namespace=udn['namespace'],
                    topology=udn.get('topology', ''),
                    role=udn.get('role', ''),
                    subnets=udn.get('subnets', []),
                    labels=json.dumps(udn.get('labels', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(data.get('namespace_scoped_udns', []))} namespace-scoped UDNs")

            # Load cluster-scoped UDNs
            for cudn in data.get('cluster_scoped_udns', []):
                result = session.run(
                    """
                    MERGE (cu:ClusterUserDefinedNetwork {name: $name})
                    SET cu.topology = $topology,
                        cu.role = $role,
                        cu.subnets = $subnets,
                        cu.namespace_selector = $namespace_selector,
                        cu.labels = $labels,
                        cu.kind = 'ClusterUserDefinedNetwork'
                    RETURN cu
                    """,
                    name=cudn['name'],
                    topology=cudn.get('topology', ''),
                    role=cudn.get('role', ''),
                    subnets=cudn.get('subnets', []),
                    namespace_selector=json.dumps(cudn.get('namespace_selector', {})),
                    labels=json.dumps(cudn.get('labels', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(data.get('cluster_scoped_udns', []))} cluster-scoped UDNs")

            # Load NetworkAttachmentDefinitions
            for nad in data.get('network_attachment_definitions', []):
                result = session.run(
                    """
                    MERGE (nad:NetworkAttachmentDefinition {name: $name, namespace: $namespace})
                    SET nad.network_name = $network_name,
                        nad.network_id = $network_id,
                        nad.cni_type = $cni_type,
                        nad.cni_subnets = $cni_subnets,
                        nad.cni_join_subnet = $cni_join_subnet,
                        nad.topology = $topology,
                        nad.role = $role,
                        nad.labels = $labels
                    RETURN nad
                    """,
                    name=nad['name'],
                    namespace=nad['namespace'],
                    network_name=nad.get('network_name', ''),
                    network_id=nad.get('network_id', ''),
                    cni_type=nad.get('cni_type', ''),
                    cni_subnets=nad.get('cni_subnets', ''),
                    cni_join_subnet=nad.get('cni_join_subnet', ''),
                    topology=nad.get('topology', ''),
                    role=nad.get('role', ''),
                    labels=json.dumps(nad.get('labels', {}))
                )
                if result.single():
                    self.nodes_created += 1

            logger.info(f"  Loaded {len(data.get('network_attachment_definitions', []))} NetworkAttachmentDefinitions")

            # Create relationships: UDN -> NAD
            result = session.run(
                """
                MATCH (u:UserDefinedNetwork), (nad:NetworkAttachmentDefinition)
                WHERE u.name = nad.name AND u.namespace = nad.namespace
                MERGE (u)-[r:HAS_NAD]->(nad)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} UDN->NAD relationships")

            # Create relationships: LogicalSwitch -> UDN (via network name in external_ids)
            # This links OVN logical switches to their UDN
            # Note: NAD network_name uses dashes (e.g., blue_blue-network)
            #       LogicalSwitch names use dots (e.g., blue_blue.network_join)
            #       We need to normalize by replacing dash with dot
            result = session.run(
                """
                MATCH (ls:LogicalSwitch), (nad:NetworkAttachmentDefinition)
                WHERE nad.network_name <> ''
                  AND ls.name CONTAINS replace(nad.network_name, '-', '.')
                MERGE (ls)-[r:BELONGS_TO_UDN]->(nad)
                RETURN count(r) as count
                """
            )
            record = result.single()
            if record:
                self.relationships_created += record['count']
                logger.info(f"  Created {record['count']} LogicalSwitch->UDN relationships")


def main():
    parser = argparse.ArgumentParser(description='Load extracted data into Neo4j')
    parser.add_argument('--input', type=Path, required=True, help='Input directory with extracted data')
    parser.add_argument('--neo4j-uri', required=True, help='Neo4j URI')
    parser.add_argument('--neo4j-user', required=True, help='Neo4j user')
    parser.add_argument('--neo4j-password', required=True, help='Neo4j password')

    args = parser.parse_args()

    logger.info(f"Loading data from {args.input} into Neo4j at {args.neo4j_uri}")

    # Initialize loader
    loader = Neo4jLoader(args.neo4j_uri, args.neo4j_user, args.neo4j_password)

    try:
        # Load K8s resources
        k8s_file = list(args.input.glob("*_k8s_resources.json"))
        if k8s_file:
            with open(k8s_file[0]) as f:
                k8s_data = json.load(f)
            loader.load_k8s_resources(k8s_data)

        # Load NBDB
        nbdb_file = list(args.input.glob("*_nbdb.json"))
        if nbdb_file:
            with open(nbdb_file[0]) as f:
                nbdb_data = json.load(f)
            loader.load_nbdb(nbdb_data)

        # Load SBDB
        sbdb_file = list(args.input.glob("*_sbdb.json"))
        if sbdb_file:
            with open(sbdb_file[0]) as f:
                sbdb_data = json.load(f)
            loader.load_sbdb(sbdb_data)

        # Load UDN
        udn_file = list(args.input.glob("*_udn.json"))
        if udn_file:
            with open(udn_file[0]) as f:
                udn_data = json.load(f)
            loader.load_udn(udn_data)

        logger.info("=" * 60)
        logger.info(f"Loading complete:")
        logger.info(f"  Nodes created: {loader.nodes_created}")
        logger.info(f"  Relationships created: {loader.relationships_created}")
        logger.info("=" * 60)

        # Print summary for integration layer to parse
        print(f"Created {loader.nodes_created} nodes")
        print(f"Created {loader.relationships_created} relationships")

        return 0

    except Exception as e:
        logger.error(f"Failed to load data: {e}", exc_info=True)
        return 1

    finally:
        loader.close()


if __name__ == '__main__':
    sys.exit(main())
