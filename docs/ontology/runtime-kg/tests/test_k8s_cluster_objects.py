# ABOUT: Tests label selector matching, Node extraction, EgressIP extraction and the SELECTS and
# ABOUT: ASSIGNED_TO links the Kubernetes extractor writes for EgressIPs and NetworkPolicies.

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_k8s_resources import K8sResourceExtractor  # noqa: E402
from extractors.k8s_selectors import host_masquerade_ips, normalize_ip, selector_matches  # noqa: E402

NODE = {
    "apiVersion": "v1", "kind": "Node",
    "metadata": {"name": "ovn-worker2", "annotations": {
        "k8s.ovn.org/node-chassis-id": "5aa4196f-3071-4f9c-b3b1-1e466d0738e3",
        "k8s.ovn.org/node-masquerade-subnet": '{"ipv4":"169.254.0.0/17","ipv6":"fd69::/112"}',
        "k8s.ovn.org/node-primary-ifaddr": '{"ipv4":"172.18.0.2/16"}'}},
    "status": {"addresses": [{"type": "InternalIP", "address": "172.18.0.2"},
                             {"type": "Hostname", "address": "ovn-worker2"}],
               "conditions": [{"type": "MemoryPressure", "status": "False"},
                              {"type": "Ready", "status": "True"}]},
}


def _write(root: Path, rel: str, doc: dict) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")


def _pod(ns: str, name: str, labels: dict, host_network: bool = False) -> dict:
    spec = {"nodeName": "ovn-worker", "hostNetwork": host_network}
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": ns, "labels": labels},
            "spec": spec, "status": {"phase": "Running", "podIP": "10.244.1.3"}}


def _namespace(name: str) -> dict:
    return {"apiVersion": "v1", "kind": "Namespace",
            "metadata": {"name": name, "labels": {"kubernetes.io/metadata.name": name}}}


def _egress_ip(status_items: list, egress_ips=("172.18.0.200",)) -> dict:
    return {"apiVersion": "k8s.ovn.org/v1", "kind": "EgressIP", "metadata": {"name": "demo-egress"},
            "spec": {"egressIPs": list(egress_ips),
                     "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "demo"}}},
            "status": {"items": status_items}}


@pytest.fixture
def cluster(tmp_path):
    """A must-gather with one node, namespaces demo and other, and three pods."""
    _write(tmp_path, "cluster-scoped-resources/core/nodes/ovn-worker2.yaml", NODE)
    for ns in ("demo", "other"):
        _write(tmp_path, f"namespaces/{ns}/core/namespace.yaml", _namespace(ns))
    _write(tmp_path, "namespaces/demo/core/pods/web-a.yaml", _pod("demo", "web-a", {"app": "web"}))
    _write(tmp_path, "namespaces/demo/core/pods/host.yaml", _pod("demo", "host", {"app": "web"}, True))
    _write(tmp_path, "namespaces/other/core/pods/web-c.yaml", _pod("other", "web-c", {"app": "web"}))
    return tmp_path


def _run(root: Path) -> K8sResourceExtractor:
    extractor = K8sResourceExtractor(root)
    extractor.extract_all()
    return extractor


# --- selector matching -------------------------------------------------------

@pytest.mark.parametrize("selector, labels, expected", [
    ({}, {"app": "web"}, True),
    (None, {}, True),
    ({"matchLabels": {"app": "web"}}, {"app": "web", "tier": "a"}, True),
    ({"matchLabels": {"app": "web"}}, {"app": "db"}, False),
    ({"matchExpressions": [{"key": "app", "operator": "In", "values": ["web", "db"]}]}, {"app": "db"}, True),
    ({"matchExpressions": [{"key": "app", "operator": "NotIn", "values": ["web"]}]}, {}, True),
    ({"matchExpressions": [{"key": "app", "operator": "NotIn", "values": ["web"]}]}, {"app": "web"}, False),
    ({"matchExpressions": [{"key": "app", "operator": "Exists"}]}, {"app": ""}, True),
    ({"matchExpressions": [{"key": "app", "operator": "DoesNotExist"}]}, {"app": ""}, False),
])
def test_selector_matches_follows_kubernetes_label_selector_rules(selector, labels, expected):
    assert selector_matches(selector, labels) is expected


def test_selector_with_unknown_operator_is_an_error():
    with pytest.raises(ValueError, match="Gt"):
        selector_matches({"matchExpressions": [{"key": "a", "operator": "Gt", "values": ["1"]}]}, {"a": "2"})


# --- small value helpers -----------------------------------------------------

def test_host_masquerade_ips_is_the_second_address_after_each_subnet():
    assert host_masquerade_ips('{"ipv4":"169.254.0.0/17","ipv6":"fd69::/112"}') == ["169.254.0.2", "fd69::2"]


@pytest.mark.parametrize("annotation", ["", "not json", '{"ipv4":"nonsense"}'])
def test_host_masquerade_ips_is_empty_when_the_annotation_is_missing_or_invalid(annotation):
    assert host_masquerade_ips(annotation) == []


@pytest.mark.parametrize("value, expected", [("fd00:0:0::0001", "fd00::1"), ("172.18.0.200", "172.18.0.200"),
                                             ("not-an-ip", "not-an-ip")])
def test_normalize_ip_compresses_addresses_and_keeps_other_text(value, expected):
    assert normalize_ip(value) == expected


# --- Node --------------------------------------------------------------------

def test_node_records_internal_ips_ready_chassis_and_masquerade_ips(cluster):
    statements = [s for s in _run(cluster).cypher_statements if s.startswith("CREATE (n:Node")]
    assert len(statements) == 1
    node = statements[0]
    assert "name: 'ovn-worker2'" in node
    assert "internalIPs: ['172.18.0.2']" in node
    assert "ready: true" in node
    assert "chassisID: '5aa4196f-3071-4f9c-b3b1-1e466d0738e3'" in node
    assert "hostMasqueradeIPs: ['169.254.0.2', 'fd69::2']" in node


def test_node_without_ready_condition_or_annotations_is_not_ready(tmp_path):
    _write(tmp_path, "cluster-scoped-resources/core/nodes/bare.yaml",
           {"apiVersion": "v1", "kind": "Node", "metadata": {"name": "bare"}})
    extractor = K8sResourceExtractor(tmp_path)
    extractor.extract_nodes()
    assert extractor.stats["nodes"] == 1
    node = extractor.cypher_statements[0]
    assert "ready: false" in node and "internalIPs: []" in node and "chassisID: ''" in node


def test_node_without_name_is_skipped(tmp_path):
    _write(tmp_path, "cluster-scoped-resources/core/nodes/broken.yaml",
           {"apiVersion": "v1", "kind": "Node", "metadata": {}})
    extractor = K8sResourceExtractor(tmp_path)
    extractor.extract_nodes()
    assert extractor.stats["nodes"] == 0
    assert extractor.cypher_statements == []


def test_node_records_labels_and_egress_assignable(tmp_path):
    node = dict(NODE, metadata=dict(NODE["metadata"], labels={"k8s.ovn.org/egress-assignable": "",
                                                              "kubernetes.io/hostname": "ovn-worker2"}))
    _write(tmp_path, "cluster-scoped-resources/core/nodes/ovn-worker2.yaml", node)
    extractor = K8sResourceExtractor(tmp_path)
    extractor.extract_nodes()
    statement = extractor.cypher_statements[0]
    assert "egressAssignable: true" in statement
    assert "kubernetes.io/hostname" in statement


def test_node_without_the_egress_assignable_label_is_not_assignable(cluster):
    node = [s for s in _run(cluster).cypher_statements if s.startswith("CREATE (n:Node")][0]
    assert "egressAssignable: false" in node and "labels: '{}'" in node


# --- EgressIP ----------------------------------------------------------------

def test_egress_ip_stores_spec_ips_as_a_list_and_links_assigned_node_and_selected_pods(cluster):
    _write(cluster, "cluster-scoped-resources/k8s.ovn.org/egressips/demo-egress.yaml",
           _egress_ip([{"egressIP": "172.18.0.200", "node": "ovn-worker2"}]))
    statements = _run(cluster).cypher_statements
    eip = [s for s in statements if s.startswith("CREATE (eip:EgressIP")]
    assert len(eip) == 1 and "egressIPs: ['172.18.0.200']" in eip[0]
    assigned = [s for s in statements if "ASSIGNED_TO" in s]
    assert len(assigned) == 1
    assert "{name: 'ovn-worker2'}" in assigned[0]
    assert "egressIP: '172.18.0.200', onPrimaryNetwork: true" in assigned[0]
    selects = [s for s in statements if "(eip)-[:SELECTS]->(p)" in s]
    # Reason: only demo matches the namespace selector, and host-network pods have no OVN address.
    assert len(selects) == 1 and "name: 'web-a'" in selects[0]


def test_egress_ip_outside_the_node_primary_network_is_marked(cluster):
    _write(cluster, "cluster-scoped-resources/k8s.ovn.org/egressips/demo-egress.yaml",
           _egress_ip([{"egressIP": "192.0.2.10", "node": "ovn-worker2"}], egress_ips=("192.0.2.10",)))
    assigned = [s for s in _run(cluster).cypher_statements if "ASSIGNED_TO" in s]
    assert len(assigned) == 1 and "onPrimaryNetwork: false" in assigned[0]


def test_egress_ip_status_naming_an_unknown_node_has_no_assignment(cluster):
    _write(cluster, "cluster-scoped-resources/k8s.ovn.org/egressips/demo-egress.yaml",
           _egress_ip([{"egressIP": "172.18.0.200", "node": "gone"}]))
    assert not [s for s in _run(cluster).cypher_statements if "ASSIGNED_TO" in s]


def test_egress_ip_with_invalid_selector_selects_nothing_and_counts_an_error(cluster):
    doc = _egress_ip([])
    doc["spec"]["podSelector"] = {"matchExpressions": [{"key": "app", "operator": "Gt", "values": ["1"]}]}
    _write(cluster, "cluster-scoped-resources/k8s.ovn.org/egressips/demo-egress.yaml", doc)
    extractor = _run(cluster)
    assert extractor.stats["egressips"] == 1
    assert extractor.stats["errors"] == 1
    assert not [s for s in extractor.cypher_statements if "SELECTS" in s]


# --- NetworkPolicy -----------------------------------------------------------

def _policy(ingress: list, egress: list, selector: dict) -> dict:
    return {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
            "metadata": {"name": "allow-web", "namespace": "demo"},
            "spec": {"podSelector": selector, "policyTypes": ["Ingress"], "ingress": ingress, "egress": egress}}


def test_network_policy_counts_rules_and_selects_pods_in_its_namespace(cluster):
    _write(cluster, "namespaces/demo/networking.k8s.io/networkpolicies/allow-web.yaml",
           _policy([{"ports": [{"port": 8080}]}], [{}], {"matchLabels": {"app": "web"}}))
    statements = _run(cluster).cypher_statements
    policy = [s for s in statements if s.startswith("CREATE (np:NetworkPolicy")]
    assert "ruleCount: 2" in policy[0]
    selects = [s for s in statements if "(np)-[:SELECTS]->(p)" in s]
    assert len(selects) == 1 and "name: 'web-a'" in selects[0]


def test_network_policy_without_rules_has_rule_count_zero(cluster):
    _write(cluster, "namespaces/demo/networking.k8s.io/networkpolicies/allow-web.yaml",
           _policy([], [], {}))
    policy = [s for s in _run(cluster).cypher_statements if s.startswith("CREATE (np:NetworkPolicy")]
    assert "ruleCount: 0" in policy[0]


def test_egress_ip_records_its_packet_mark(cluster):
    eip = _egress_ip([])
    eip["metadata"]["annotations"] = {"k8s.ovn.org/egressip-mark": "50000"}
    _write(cluster, "cluster-scoped-resources/k8s.ovn.org/egressips/demo-egress.yaml", eip)
    statement = [s for s in _run(cluster).cypher_statements if s.startswith("CREATE (eip:EgressIP")][0]
    assert "mark: '50000'" in statement


def test_egress_ip_without_a_mark_has_an_empty_mark(cluster):
    _write(cluster, "cluster-scoped-resources/k8s.ovn.org/egressips/demo-egress.yaml", _egress_ip([]))
    statement = [s for s in _run(cluster).cypher_statements if s.startswith("CREATE (eip:EgressIP")][0]
    assert "mark: ''" in statement
