# ABOUT: Unit tests for the extractor of RouteAdvertisements, frr-k8s objects and VTEPs, and the
# ABOUT: links that tie them to nodes, NADs and ClusterUserDefinedNetworks.

import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_routing import RoutingExtractor  # noqa: E402

RA = {
    "apiVersion": "k8s.ovn.org/v1", "kind": "RouteAdvertisements", "metadata": {"name": "default"},
    "spec": {"advertisements": ["PodNetwork"], "frrConfigurationSelector": {"matchLabels": {"name": "receive-all"}},
             "networkSelectors": [{"networkSelectionType": "DefaultNetwork"}], "nodeSelector": {}},
    "status": {"status": "Accepted", "conditions": [
        {"type": "Accepted", "status": "True", "reason": "Accepted", "message": "ok"},
        {"type": "Degraded", "status": "False", "reason": "ConfigurationSucceeded", "message": ""}]},
}
SOURCE_FRR = {
    "apiVersion": "frrk8s.metallb.io/v1beta1", "kind": "FRRConfiguration",
    "metadata": {"name": "receive-all", "namespace": "frr-k8s-system", "labels": {"name": "receive-all"}},
    "spec": {"bgp": {"routers": [{"asn": 64512}]}},
}
GENERATED_FRR = {
    "apiVersion": "frrk8s.metallb.io/v1beta1", "kind": "FRRConfiguration",
    "metadata": {"name": "ovnk-generated-abcde", "namespace": "frr-k8s-system",
                 "labels": {"k8s.ovn.org/route-advertisements": "default",
                            "k8s.ovn.org/route-advertisements-node": "ovn-worker"},
                 "annotations": {"k8s.ovn.org/route-advertisements": "default/receive-all/ovn-worker",
                                 "k8s.ovn.org/route-advertisements-validated": "true"}},
    "spec": {"bgp": {"routers": [{"asn": 64512, "prefixes": ["10.244.1.0/24"]}]},
             "nodeSelector": {"matchLabels": {"kubernetes.io/hostname": "ovn-worker"}},
             "raw": {"priority": 5, "rawConfig": "router bgp 64512\n advertise-all-vni\n"}},
}
NODE_STATE = {
    "apiVersion": "frrk8s.metallb.io/v1beta1", "kind": "FRRNodeState", "metadata": {"name": "ovn-worker"},
    "status": {"runningConfig": "frr version 9\n", "lastConversionResult": "success",
               "lastReloadResult": "success"},
}
SESSION = {
    "apiVersion": "frrk8s.metallb.io/v1beta1", "kind": "BGPSessionState",
    "metadata": {"name": "ovn-worker-abcde", "namespace": "frr-k8s-system"},
    "status": {"node": "ovn-worker", "peer": "172.18.0.5", "vrf": "", "bgpStatus": "Established",
               "bfdStatus": "N/A"},
}
VTEP = {
    "apiVersion": "k8s.ovn.org/v1", "kind": "VTEP", "metadata": {"name": "evpn-vtep"},
    "spec": {"cidrs": ["100.64.0.0/24"], "mode": "Unmanaged"},
    "status": {"conditions": [{"type": "Accepted", "status": "True", "reason": "Allocated", "message": ""}]},
}
NODE = {
    "apiVersion": "v1", "kind": "Node",
    "metadata": {"name": "ovn-worker",
                 "annotations": {"k8s.ovn.org/vteps": json.dumps({"evpn-vtep": {"ips": ["100.64.0.2"]}})}},
}
NAD = {
    "apiVersion": "k8s.cni.cncf.io/v1", "kind": "NetworkAttachmentDefinition",
    "metadata": {"name": "default", "namespace": "ovn-kubernetes",
                 "annotations": {"k8s.ovn.org/route-advertisements": json.dumps(["default"])}},
    "spec": {"config": "{}"},
}
CUDN = {
    "apiVersion": "k8s.ovn.org/v1", "kind": "ClusterUserDefinedNetwork", "metadata": {"name": "red"},
    "spec": {"network": {"topology": "Layer2", "transport": "EVPN",
                         "evpn": {"vtep": "evpn-vtep", "macVRF": {"vni": 100}}}},
}


def _write(root: Path, relative: str, doc: dict) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")


@pytest.fixture
def must_gather(tmp_path):
    _write(tmp_path, "cluster-scoped-resources/k8s.ovn.org/routeadvertisements/default.yaml", RA)
    _write(tmp_path, "namespaces/frr-k8s-system/frrk8s.metallb.io/frrconfigurations/receive-all.yaml", SOURCE_FRR)
    _write(tmp_path, "namespaces/frr-k8s-system/frrk8s.metallb.io/frrconfigurations/ovnk-generated-abcde.yaml",
           GENERATED_FRR)
    _write(tmp_path, "cluster-scoped-resources/frrk8s.metallb.io/frrnodestates/ovn-worker.yaml", NODE_STATE)
    _write(tmp_path, "namespaces/frr-k8s-system/frrk8s.metallb.io/bgpsessionstates/ovn-worker-abcde.yaml", SESSION)
    _write(tmp_path, "cluster-scoped-resources/k8s.ovn.org/vteps/evpn-vtep.yaml", VTEP)
    _write(tmp_path, "cluster-scoped-resources/core/nodes/ovn-worker.yaml", NODE)
    _write(tmp_path, "namespaces/ovn-kubernetes/k8s.cni.cncf.io/network-attachment-definitions/default.yaml", NAD)
    _write(tmp_path, "cluster-scoped-resources/k8s.ovn.org/clusteruserdefinednetworks/red.yaml", CUDN)
    return tmp_path


def _one(statements, marker):
    found = [s for s in statements if marker in s]
    assert len(found) == 1, (marker, found)
    return found[0]


def test_route_advertisements_records_spec_and_conditions(must_gather):
    statement = _one(RoutingExtractor(must_gather).extract_all(), "CREATE (ra:RouteAdvertisements")
    assert "name: 'default'" in statement
    assert "advertisements: ['PodNetwork']" in statement
    assert "accepted: true" in statement and "degraded: false" in statement
    assert "status: 'Accepted'" in statement
    assert "DefaultNetwork" in statement


def test_generated_frr_configuration_records_its_origin_and_raw_config(must_gather):
    statements = RoutingExtractor(must_gather).extract_all()
    generated = _one(statements, "name: 'ovnk-generated-abcde'")
    assert "routeAdvertisements: 'default'" in generated
    assert "source: 'receive-all'" in generated
    assert "node: 'ovn-worker'" in generated
    assert "advertise-all-vni" in generated
    source = _one(statements, "name: 'receive-all'")
    assert "routeAdvertisements: ''" in source


@pytest.mark.parametrize("marker, relationship", [
    ("(ra)-[:PRODUCES]->(f)", "PRODUCES"),
    ("(f)-[:DERIVED_FROM]->(src)", "DERIVED_FROM"),
    ("(f)-[:CONFIGURES]->(n)", "CONFIGURES"),
    ("(n)-[:HAS_FRR_STATE]->(s)", "HAS_FRR_STATE"),
    ("(s)-[:SESSION_ON]->(n)", "SESSION_ON"),
])
def test_frr_links_are_emitted(must_gather, marker, relationship):
    statement = _one(RoutingExtractor(must_gather).extract_all(), marker)
    assert statement.startswith("MATCH"), relationship


def test_frr_node_state_and_bgp_session_are_recorded(must_gather):
    statements = RoutingExtractor(must_gather).extract_all()
    state = _one(statements, "CREATE (s:FRRNodeState")
    assert "lastReloadResult: 'success'" in state
    session = _one(statements, "CREATE (s:BGPSessionState")
    assert "bgpStatus: 'Established'" in session and "peer: '172.18.0.5'" in session


def test_nad_annotation_links_the_route_advertisements_to_the_nad(must_gather):
    statement = _one(RoutingExtractor(must_gather).extract_all(), "[:ADVERTISES]")
    assert "name: 'default'" in statement and "namespace: 'ovn-kubernetes'" in statement


def test_vtep_is_recorded_and_linked_to_nodes_and_networks(must_gather):
    statements = RoutingExtractor(must_gather).extract_all()
    vtep = _one(statements, "CREATE (v:VTEP")
    assert "cidrs: ['100.64.0.0/24']" in vtep and "mode: 'Unmanaged'" in vtep and "accepted: true" in vtep
    address = _one(statements, "[:HAS_VTEP_ADDRESS")
    assert "ips: ['100.64.0.2']" in address and "name: 'ovn-worker'" in address
    _one(statements, "[:USES_VTEP]")


def test_missing_conditions_are_not_accepted(tmp_path):
    ra = dict(RA, status={})
    _write(tmp_path, "cluster-scoped-resources/k8s.ovn.org/routeadvertisements/default.yaml", ra)
    statement = _one(RoutingExtractor(tmp_path).extract_all(), "CREATE (ra:RouteAdvertisements")
    assert "accepted: false" in statement and "degraded: false" in statement


def test_malformed_vtep_annotation_counts_an_error(tmp_path):
    node = {"apiVersion": "v1", "kind": "Node",
            "metadata": {"name": "ovn-worker", "annotations": {"k8s.ovn.org/vteps": "not json"}}}
    _write(tmp_path, "cluster-scoped-resources/core/nodes/ovn-worker.yaml", node)
    extractor = RoutingExtractor(tmp_path)
    statements = extractor.extract_all()
    assert extractor.stats["errors"] == 1
    assert not [s for s in statements if "HAS_VTEP_ADDRESS" in s]


def test_empty_must_gather_yields_nothing(tmp_path):
    extractor = RoutingExtractor(tmp_path)
    assert extractor.extract_all() == []
    assert extractor.stats["errors"] == 0
