# ABOUT: Tests the OVSDB map parsing and the NBDB properties and cross references the validation
# ABOUT: checks rely on: owners, port group members, router port peers and load balancer backends.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors import ovn_cross_references  # noqa: E402
from extractors.extract_ovn_nbdb import OVNNBDBExtractor  # noqa: E402
from extractors.ovn_dump import OVNDumpExtractor, lb_backend_ips, lsp_ips  # noqa: E402

ZONE_DIR = "network_logs/ovn-kubernetes/ovn-worker"


def _dump(tmp_path: Path, table_file: str, text: str) -> OVNNBDBExtractor:
    path = tmp_path / ZONE_DIR / table_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return OVNNBDBExtractor(tmp_path)


def _statement(text: str, marker: str) -> str:
    """Return the one statement of a cross-reference block that contains marker."""
    matches = [s for s in text.split(";") if marker in s]
    assert len(matches) == 1, marker
    return matches[0]


# --- OVSDB map parsing -------------------------------------------------------

def test_parse_map_reads_quoted_and_bare_keys_and_values():
    parsed = OVNDumpExtractor(Path("."))._parse_map(
        '{direction=Ingress, "k8s.ovn.org/name"="demo:allow-web", "k8s.ovn.org/owner-type"=NetworkPolicy}')
    assert parsed == {"direction": "Ingress", "k8s.ovn.org/name": "demo:allow-web",
                      "k8s.ovn.org/owner-type": "NetworkPolicy"}


def test_parse_map_keeps_commas_and_escaped_quotes_inside_quoted_values():
    parsed = OVNDumpExtractor(Path("."))._parse_map(
        '{"10.96.0.10:53"="10.244.2.3:53,10.244.2.4:53", note="say \\"hi\\""}')
    assert parsed == {"10.96.0.10:53": "10.244.2.3:53,10.244.2.4:53", "note": 'say "hi"'}


@pytest.mark.parametrize("value", ["{}", [], "", None, "plain", "[a, b]"])
def test_parse_map_returns_empty_dict_for_empty_or_non_map_values(value):
    assert OVNDumpExtractor(Path("."))._parse_map(value) == {}


# --- address helpers ---------------------------------------------------------

def test_lsp_ips_reads_every_address_after_the_mac():
    assert lsp_ips(["0a:58:0a:f4:01:03 10.244.1.3 fd00:10:244:2::3"]) == ["10.244.1.3", "fd00:10:244:2::3"]


@pytest.mark.parametrize("addresses", [["router"], ["unknown"], ["dynamic"], [], "{}"])
def test_lsp_ips_is_empty_for_ports_without_static_addresses(addresses):
    assert lsp_ips(addresses) == []


def test_lb_backend_ips_reads_ipv4_and_bracketed_ipv6_backends_once():
    vips = {"10.96.0.10:53": "10.244.2.3:53,10.244.2.4:53",
            "10.96.0.10:9153": "10.244.2.3:9153",
            "[fd00:10:96::a]:53": "[fd00:10:244:2::3]:53"}
    assert lb_backend_ips(vips) == ["10.244.2.3", "10.244.2.4", "fd00:10:244:2::3"]


def test_lb_backend_ips_skips_empty_backends_and_template_variables():
    # Reason: a service without endpoints keeps its VIP with no backends, and
    # node port templates use ^variables that are resolved per chassis.
    assert lb_backend_ips({"10.96.5.5:80": "", "^NODEIP_v4:30080": "^svc_backends_v4"}) == []


# --- properties on NBDB nodes ------------------------------------------------

def test_acl_records_owner_type_and_name(tmp_path):
    extractor = _dump(tmp_path, "ovn-nbctl-list-acl.txt",
                      '_uuid               : 187d8491-a03f-4238-a907-e4856da65f87\n'
                      'action              : allow-related\n'
                      'direction           : to-lport\n'
                      'external_ids        : {direction=Ingress, "k8s.ovn.org/name"="demo:allow-web", '
                      '"k8s.ovn.org/owner-type"=NetworkPolicy}\n'
                      'match               : "ip4"\n'
                      'priority            : 1001\n')
    extractor.extract_acls()
    assert len(extractor.cypher_statements) == 1
    assert "owner_type: 'NetworkPolicy'" in extractor.cypher_statements[0]
    assert "owner_name: 'demo:allow-web'" in extractor.cypher_statements[0]


def test_row_without_owner_external_ids_has_empty_owner(tmp_path):
    extractor = _dump(tmp_path, "ovn-nbctl-list-port-group.txt",
                      '_uuid               : 404f0307-229c-400d-a9cd-79bcebfdb136\n'
                      'acls                : []\n'
                      'external_ids        : {}\n'
                      'name                : a4743249366342378346\n'
                      'ports               : []\n')
    extractor.extract_port_groups()
    assert "owner_type: ''" in extractor.cypher_statements[0]
    assert "owner_name: ''" in extractor.cypher_statements[0]


def test_nat_records_owner_type_and_name(tmp_path):
    extractor = _dump(tmp_path, "ovn-nbctl-list-nat.txt",
                      '_uuid               : a260a78e-0541-4436-a040-85fe3eb71d69\n'
                      'external_ids        : {"k8s.ovn.org/name"="demo-egress_demo/web-a", '
                      '"k8s.ovn.org/owner-type"=EgressIP}\n'
                      'external_ip         : "172.18.0.200"\n'
                      'logical_ip          : "10.244.1.3"\n'
                      'type                : snat\n')
    extractor.extract_nats()
    assert "owner_type: 'EgressIP'" in extractor.cypher_statements[0]
    assert "owner_name: 'demo-egress_demo/web-a'" in extractor.cypher_statements[0]


def test_logical_switch_port_records_ips_and_router_port(tmp_path):
    extractor = _dump(tmp_path, "ovn-nbctl-list-logical-switch-port.txt",
                      '_uuid               : 0f6c3a1e-0000-4000-8000-000000000001\n'
                      'addresses           : ["0a:58:0a:f4:01:03 10.244.1.3"]\n'
                      'name                : demo_web-a\n'
                      'options             : {requested-chassis=ovn-worker}\n'
                      'type                : ""\n'
                      '\n'
                      '_uuid               : 0f6c3a1e-0000-4000-8000-000000000002\n'
                      'addresses           : [router]\n'
                      'name                : stor-ovn-worker\n'
                      'options             : {arp_proxy="0a:58:a9:fe:01:01 169.254.1.1", router-port=rtos-ovn-worker}\n'
                      'type                : router\n')
    extractor.extract_logical_switch_ports()
    pod_port, router_port = extractor.cypher_statements
    assert "ips: ['10.244.1.3']" in pod_port
    assert "router_port: ''" in pod_port
    assert "ips: []" in router_port
    assert "router_port: 'rtos-ovn-worker'" in router_port


@pytest.mark.parametrize("peer, expected", [("[]", "peer: ''"), ("rtotr-GR_ovn-worker", "peer: 'rtotr-GR_ovn-worker'")])
def test_logical_router_port_records_peer(tmp_path, peer, expected):
    extractor = _dump(tmp_path, "ovn-nbctl-list-logical-router-port.txt",
                      '_uuid               : a24d3bd9-2d52-4fe5-9fa8-925c2c74e97d\n'
                      'mac                 : "0a:58:64:58:00:03"\n'
                      'name                : rtotr-x\n'
                      'networks            : ["100.88.0.3/16"]\n'
                      f'peer                : {peer}\n')
    extractor.extract_logical_router_ports()
    assert expected in extractor.cypher_statements[0]


def test_load_balancer_records_owner_kind_and_backend_ips(tmp_path):
    extractor = _dump(tmp_path, "ovn-nbctl-list-load-balancer.txt",
                      '_uuid               : c21f1120-0b34-442e-afb2-f53c08c276a0\n'
                      'external_ids        : {"k8s.ovn.org/kind"=Service, "k8s.ovn.org/owner"="demo/web"}\n'
                      'name                : "Service_demo/web_TCP_cluster"\n'
                      'protocol            : tcp\n'
                      'vips                : {"10.96.143.205:80"="10.244.1.3:8080,10.244.2.6:8080"}\n')
    extractor.extract_load_balancers()
    statement = extractor.cypher_statements[0]
    assert "owner: 'demo/web'" in statement
    assert "kind: 'Service'" in statement
    assert "backend_ips: ['10.244.1.3', '10.244.2.6']" in statement


# --- cross references --------------------------------------------------------

def test_port_group_membership_stays_in_the_port_group_zone():
    rule = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "MEMBER_OF")
    assert "zone: pg.zone" in rule
    assert "pg.ports CONTAINS lsp.uuid" in rule


def test_router_port_links_stay_in_one_zone():
    switch_side = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "(lsp)-[:CONNECTED_TO]->(lrp)")
    assert "name: lsp.router_port, zone: lsp.zone" in switch_side
    router_side = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "(lrp)-[:CONNECTED_TO]->(peer)")
    assert "name: lrp.peer, zone: lrp.zone" in router_side


def test_backend_link_matches_pod_port_addresses():
    rule = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "BACKEND_FOR")
    assert "ip IN lsp.ips" in rule
    assert "MAPPED_TO" in rule


def test_policy_acl_link_uses_namespace_colon_name():
    rule = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "GENERATES")
    assert "owner_type: 'NetworkPolicy'" in rule
    assert "np.namespace + ':' + np.name" in rule


def test_service_load_balancer_link_uses_namespace_slash_name():
    rule = _statement(ovn_cross_references.NBDB_CROSS_REFERENCES, "(svc)-[:HAS_LOAD_BALANCER]->(lb)")
    assert "kind: 'Service'" in rule
    assert "svc.namespace + '/' + svc.name" in rule
