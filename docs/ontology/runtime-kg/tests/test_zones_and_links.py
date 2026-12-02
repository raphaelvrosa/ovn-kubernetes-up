# ABOUT: Tests zone attribution of OVN rows dumped per node, the pod hostNetwork flag and the
# ABOUT: cross-reference rules that link pods to their ports and stay inside one zone.

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_k8s_resources import K8sResourceExtractor  # noqa: E402
from extractors.extract_ovn_nbdb import OVNNBDBExtractor  # noqa: E402
from extractors.extract_ovn_sbdb import OVNSBDBExtractor  # noqa: E402
from extractors import ovn_cross_references  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def _copy(src: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / src, dest)


def test_nbdb_rows_dumped_per_node_carry_the_zone(tmp_path):
    _copy("ovn-nbctl-list-logical-switch-port.txt",
          tmp_path / "network_logs/ovn-kubernetes/ovn-worker/ovn-nbctl-list-logical-switch-port.txt")
    extractor = OVNNBDBExtractor(tmp_path)
    extractor.extract_logical_switch_ports()
    assert extractor.cypher_statements
    assert all("zone: 'ovn-worker'" in s for s in extractor.cypher_statements)


def test_rows_outside_a_per_node_directory_have_an_empty_zone(tmp_path):
    _copy("ovn-nbctl-list-logical-switch.txt",
          tmp_path / "network_logs/ovn-kubernetes/ovn-nbctl-list-logical-switch.txt")
    extractor = OVNNBDBExtractor(tmp_path)
    extractor.extract_logical_switches()
    assert extractor.cypher_statements
    assert all("zone: ''" in s for s in extractor.cypher_statements)


def test_sbdb_rows_dumped_per_node_carry_the_zone(tmp_path):
    _copy("ovn-sbctl-list-port-binding.txt",
          tmp_path / "network_logs/ovn-kubernetes/ovn-worker2/ovn-sbctl-list-port-binding.txt")
    extractor = OVNSBDBExtractor(tmp_path)
    extractor.extract_port_bindings()
    assert extractor.cypher_statements
    assert all("zone: 'ovn-worker2'" in s for s in extractor.cypher_statements)


@pytest.mark.parametrize("host_network, expected", [(True, "hostNetwork: true"), (None, "hostNetwork: false")])
def test_pod_records_host_network(tmp_path, host_network, expected):
    spec = "  nodeName: ovn-worker\n" + ("  hostNetwork: true\n" if host_network else "")
    pod = tmp_path / "namespaces/demo/core/pods/web.yaml"
    pod.parent.mkdir(parents=True)
    pod.write_text("apiVersion: v1\nkind: Pod\nmetadata:\n  name: web\n  namespace: demo\n"
                   f"spec:\n{spec}status:\n  podIP: 10.244.1.3\n", encoding="utf-8")
    extractor = K8sResourceExtractor(tmp_path)
    extractor.extract_pods()
    assert len(extractor.cypher_statements) >= 1
    assert expected in extractor.cypher_statements[0]


def _statement(text: str, marker: str) -> str:
    """Return the one statement of a cross-reference block that contains marker."""
    matches = [s for s in text.split(";") if marker in s]
    assert len(matches) == 1, marker
    return matches[0]


def test_pod_link_uses_pod_external_id_and_matches_user_defined_network_ports():
    rule = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "MERGE (p)-[:MAPPED_TO]->(lsp)")
    assert "pod=" in rule
    # Reason: a primary UDN port is named <network prefix>_<namespace>_<pod>.
    assert "right(lsp.name" in rule
    # Reason: Neo4j may plan ENDS WITH on the range index of LogicalSwitchPort.name
    # and fail with "STRING_SUFFIX predicate is not allowed for a RANGE index".
    code = "\n".join(line for line in rule.splitlines() if not line.lstrip().startswith("//"))
    assert "ENDS WITH" not in code


def test_name_based_sbdb_links_stay_in_one_zone():
    binds = _statement(ovn_cross_references.SBDB_CROSS_REFERENCES, "(pb)-[:BINDS]->(lsp)")
    assert "zone: pb.zone" in binds
    mac = _statement(ovn_cross_references.SBDB_CROSS_REFERENCES, "BINDS_TO")
    assert "zone: mb.zone" in mac


def test_empty_optional_reference_is_stored_as_empty_string(tmp_path):
    dump = tmp_path / "network_logs/ovn-kubernetes/ovn-worker/ovn-sbctl-list-port-binding.txt"
    dump.parent.mkdir(parents=True)
    dump.write_text(
        "_uuid               : 0f6c3a1e-0000-4000-8000-000000000001\n"
        "chassis             : []\n"
        "datapath            : 0f6c3a1e-0000-4000-8000-0000000000aa\n"
        "logical_port        : rtos-ovn-worker\n"
        "tunnel_key          : 2\n"
        "type                : patch\n", encoding="utf-8")
    extractor = OVNSBDBExtractor(tmp_path)
    extractor.extract_port_bindings()
    assert len(extractor.cypher_statements) == 1
    statement = extractor.cypher_statements[0]
    # Reason: a patch port has no chassis; '[]' would look like a dangling reference.
    assert "chassis: ''" in statement
    assert "datapath: '0f6c3a1e-0000-4000-8000-0000000000aa'" in statement


LB1 = "11111111-0000-4000-8000-000000000001"
LB2 = "11111111-0000-4000-8000-000000000002"
NAT1 = "22222222-0000-4000-8000-000000000001"


def _nbdb_dump(tmp_path, name: str, text: str) -> Path:
    dump = tmp_path / "network_logs/ovn-kubernetes/ovn-worker" / name
    dump.parent.mkdir(parents=True, exist_ok=True)
    dump.write_text(text, encoding="utf-8")
    return dump


def test_switch_and_router_store_their_load_balancer_and_nat_columns(tmp_path):
    _nbdb_dump(tmp_path, "ovn-nbctl-list-logical-switch.txt",
               "_uuid               : 33333333-0000-4000-8000-000000000001\n"
               f"load_balancer       : [{LB1}, {LB2}]\n"
               "name                : ovn-worker\n")
    _nbdb_dump(tmp_path, "ovn-nbctl-list-logical-router.txt",
               "_uuid               : 33333333-0000-4000-8000-000000000002\n"
               "load_balancer       : []\n"
               "name                : GR_ovn-worker\n"
               f"nat                 : [{NAT1}]\n")
    extractor = OVNNBDBExtractor(tmp_path)
    extractor.extract_logical_switches()
    extractor.extract_logical_routers()
    switch, router = extractor.cypher_statements
    assert f"load_balancer: ['{LB1}', '{LB2}']" in switch
    # Reason: an empty column becomes an empty list, never the text '[]'.
    assert "load_balancer: []" in router
    assert f"nat: ['{NAT1}']" in router


@pytest.mark.parametrize("relationship, column", [("HAS_LOAD_BALANCER", "load_balancer"), ("HAS_NAT", "nat")])
def test_load_balancer_and_nat_links_follow_the_columns_inside_one_zone(relationship, column):
    rules = [s for s in ovn_cross_references.NBDB_CROSS_REFERENCES.split(";")
             if f"[:{relationship}]" in s and "svc" not in s]
    assert rules, relationship
    for rule in rules:
        assert f".{column}" in rule and "zone:" in rule, rule
        assert "external_ids CONTAINS" not in rule
