#!/usr/bin/env python3
# ABOUT: Turns the controllers of the merged ontology into Neo4j :Controller nodes and links OVN rows
# ABOUT: to the controllers that write them, by owner type, owner controller and load balancer kind.
"""
Controller extractor
====================
Reads the merged ontology (schema/merged/ovnk-merged.ttl) and emits:
- (:Controller {id, name, layer, network, ownerTypes, ownerControllers, ownerKinds})
  for every ctrl: individual; the owner lists come from ovnk:writesOwnerType,
  ovnk:writesOwnerController and ovnk:writesOwnerKind
- (row)-[:MANAGED_BY]->(:Controller) for every OVN row whose
  k8s.ovn.org/owner-type a controller writes; for a row without an owner type,
  by its k8s.ovn.org/owner-controller; for a load balancer, by k8s.ovn.org/kind

Several controllers can write the same owner type (an EgressIP no-reroute
policy comes from the EgressIP or the EgressService zone controller), so a row
can have several MANAGED_BY links; it is never linked to a controller that does
not write its owner type.

parse_must_gather.py runs it with the ontology of this repository.
"""

import logging
import sys
from pathlib import Path
from typing import List

from rdflib import Graph, Namespace, RDF, RDFS
from rdflib.exceptions import ParserError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extractors.extract_udn import _cypher_list, _escape

logger = logging.getLogger(__name__)

OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")
LAYERS = (OVNK.ClusterController, OVNK.ZoneController, OVNK.NodeController, OVNK.IdentityController)

DEFAULT_ONTOLOGY = Path(__file__).resolve().parents[2] / "schema" / "merged" / "ovnk-merged.ttl"

# The network controllers write k8s.ovn.org/owner-controller "default-network-controller"
# (go-controller/pkg/types/const.go) for the default network and "<network>-network-controller"
# (BaseNetworkController.getNetworkControllerName) for a user defined network.
NETWORK_CONTROLLERS = {
    "default-network-controller": "default",
    "udn-layer3-network-controller": "udn",
    "udn-layer2-network-controller": "udn",
    "udn-localnet-network-controller": "udn",
}

MANAGED_BY_RULES = [
    """// A row with an owner type: every controller that writes it, keeping default and UDN network rows apart.
MATCH (row) WHERE row.owner_type IS NOT NULL AND row.owner_type <> ''
MATCH (c:Controller) WHERE row.owner_type IN c.ownerTypes
  AND NOT (c.network = 'udn' AND row.owner_controller = 'default-network-controller')
  AND NOT (c.network = 'default' AND row.owner_controller <> '' AND row.owner_controller <> 'default-network-controller')
CREATE (row)-[:MANAGED_BY]->(c);""",
    """// A row without an owner type that names its owner controller (the route import controller).
MATCH (row) WHERE row.owner_type = '' AND row.owner_controller IS NOT NULL AND row.owner_controller <> ''
MATCH (c:Controller) WHERE row.owner_controller IN c.ownerControllers
CREATE (row)-[:MANAGED_BY]->(c);""",
    """// A load balancer, by the k8s.ovn.org/kind of its owner.
MATCH (lb:LoadBalancer) WHERE lb.kind <> ''
MATCH (c:Controller) WHERE lb.kind IN c.ownerKinds
CREATE (lb)-[:MANAGED_BY]->(c);""",
]


def _local(uri) -> str:
    return str(uri).split('#')[-1]


class ControllerExtractor:
    """Emits Controller nodes from the ontology and the MANAGED_BY rules."""

    def __init__(self, ontology_path: Path = DEFAULT_ONTOLOGY):
        self.ontology_path = Path(ontology_path)
        self.stats = {'controllers': 0, 'errors': 0}

    def extract_all(self) -> List[str]:
        graph = Graph()
        try:
            graph.parse(str(self.ontology_path), format='turtle')
        except (OSError, ParserError, SyntaxError) as e:
            logger.error(f"Cannot read ontology {self.ontology_path}: {e}")
            self.stats['errors'] += 1
            return []
        controllers = sorted(c for c in graph.subjects(RDF.type, OVNK.Controller) if str(c).startswith(str(CTRL)))
        statements = [self._statement(graph, c) for c in controllers]
        self.stats['controllers'] = len(statements)
        return statements + MANAGED_BY_RULES if statements else []

    def _statement(self, graph: Graph, controller) -> str:
        controller_id = _local(controller)
        layers = [_local(t) for t in LAYERS if (controller, RDF.type, t) in graph]
        values = {name: sorted(str(v) for v in graph.objects(controller, OVNK[name]))
                  for name in ('writesOwnerType', 'writesOwnerController', 'writesOwnerKind')}
        return f"""CREATE (c:Controller {{
  id: '{_escape(controller_id)}',
  name: '{_escape(graph.value(controller, RDFS.label) or controller_id)}',
  layer: '{_escape(','.join(layers))}',
  network: '{NETWORK_CONTROLLERS.get(controller_id, '')}',
  ownerTypes: {_cypher_list(values['writesOwnerType'])},
  ownerControllers: {_cypher_list(values['writesOwnerController'])},
  ownerKinds: {_cypher_list(values['writesOwnerKind'])}
}});"""
