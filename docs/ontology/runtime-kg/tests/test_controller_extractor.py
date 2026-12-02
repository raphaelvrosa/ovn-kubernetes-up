# ABOUT: Unit tests for the extractor that turns the ontology's controllers into Neo4j nodes and
# ABOUT: links OVN rows to them by owner type, owner controller and load balancer kind.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_controllers import ControllerExtractor  # noqa: E402
from extractors.extract_ovn_nbdb import OVNNBDBExtractor  # noqa: E402

ONTOLOGY = """\
@prefix ovnk: <http://ovn-kubernetes.io/ontology#> .
@prefix ctrl: <http://ovn-kubernetes.io/ontology/controller#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ctrl:egressip-zone-controller a ovnk:Controller , ovnk:ZoneController ;
    rdfs:label "EgressIP Zone Controller" ;
    ovnk:writesOwnerType "EgressIP" , "ClusterNodeIPs" .
ctrl:default-network-controller a ovnk:Controller , ovnk:ZoneController ;
    rdfs:label "Default Network Controller" ;
    ovnk:writesOwnerType "Namespace" .
ctrl:udn-layer3-network-controller a ovnk:Controller , ovnk:ZoneController ;
    rdfs:label "Layer3 UDN Controller" ;
    ovnk:writesOwnerType "Namespace" .
ctrl:routeimport-controller a ovnk:Controller ;
    rdfs:label "Route Import" ;
    ovnk:writesOwnerController "RouteImport" .
ctrl:services-controller a ovnk:Controller ;
    rdfs:label "Services" ;
    ovnk:writesOwnerKind "Service" .
"""


@pytest.fixture
def ontology(tmp_path):
    path = tmp_path / "ovnk-merged.ttl"
    path.write_text(ONTOLOGY, encoding="utf-8")
    return path


def _controller(statements, controller_id):
    found = [s for s in statements if s.startswith("CREATE (c:Controller") and f"id: '{controller_id}'" in s]
    assert len(found) == 1, controller_id
    return found[0]


def test_controllers_carry_what_they_write(ontology):
    statements = ControllerExtractor(ontology).extract_all()
    egressip = _controller(statements, "egressip-zone-controller")
    assert "ownerTypes: ['ClusterNodeIPs', 'EgressIP']" in egressip
    assert "name: 'EgressIP Zone Controller'" in egressip and "layer: 'ZoneController'" in egressip
    assert "ownerControllers: ['RouteImport']" in _controller(statements, "routeimport-controller")
    assert "ownerKinds: ['Service']" in _controller(statements, "services-controller")


@pytest.mark.parametrize("controller_id, network", [
    ("default-network-controller", "default"),
    ("udn-layer3-network-controller", "udn"),
    ("egressip-zone-controller", ""),
])
def test_network_controllers_record_which_networks_they_serve(ontology, controller_id, network):
    assert f"network: '{network}'" in _controller(ControllerExtractor(ontology).extract_all(), controller_id)


def _rule(statements, marker):
    found = [s for s in statements if "[:MANAGED_BY]" in s and marker in s]
    assert len(found) == 1, marker
    return found[0]


def test_owner_type_rule_keeps_default_and_udn_network_rows_apart(ontology):
    rule = _rule(ControllerExtractor(ontology).extract_all(), "row.owner_type IN c.ownerTypes")
    # Reason: "default-network-controller" is the owner controller of every default network row,
    # "<network>-network-controller" of a user defined network row.
    assert "c.network = 'udn' AND row.owner_controller = 'default-network-controller'" in rule
    assert "c.network = 'default'" in rule


def test_owner_controller_rule_applies_only_to_rows_without_an_owner_type(ontology):
    rule = _rule(ControllerExtractor(ontology).extract_all(), "row.owner_controller IN c.ownerControllers")
    assert "row.owner_type = ''" in rule


def test_load_balancer_kind_rule(ontology):
    _rule(ControllerExtractor(ontology).extract_all(), "lb.kind IN c.ownerKinds")


def test_missing_ontology_counts_an_error_and_yields_nothing(tmp_path):
    extractor = ControllerExtractor(tmp_path / "missing.ttl")
    assert extractor.extract_all() == []
    assert extractor.stats["errors"] == 1


def test_ontology_without_controllers_yields_no_rules(tmp_path):
    path = tmp_path / "empty.ttl"
    path.write_text("@prefix ovnk: <http://ovn-kubernetes.io/ontology#> .\n", encoding="utf-8")
    extractor = ControllerExtractor(path)
    assert extractor.extract_all() == []
    assert extractor.stats["errors"] == 0


def test_owner_includes_the_owner_controller(tmp_path):
    record = {"external_ids": '{"k8s.ovn.org/owner-controller"=default-network-controller, '
                              '"k8s.ovn.org/owner-type"=Namespace, "k8s.ovn.org/name"=demo}'}
    assert OVNNBDBExtractor(tmp_path)._owner(record) == {
        "owner_type": "Namespace", "owner_name": "demo", "owner_controller": "default-network-controller"}
