# ABOUT: Tests extraction of the NB Logical_Router_Policy, Logical_Router_Static_Route, Address_Set, QoS
# ABOUT: and Load_Balancer_Group tables, and the zone-scoped links from routers and switches to them.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_ovn_nbdb import OVNNBDBExtractor  # noqa: E402
from extractors import ovn_cross_references  # noqa: E402

ZONE = "ovn-worker"

POLICY = """\
_uuid               : 2fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
action              : reroute
external_ids        : {ip-family=ip4, "k8s.ovn.org/id"="default-network-controller:EgressIP:100:demo-egress_demo/web-a:ip4", "k8s.ovn.org/name"="demo-egress_demo/web-a", "k8s.ovn.org/owner-controller"=default-network-controller, "k8s.ovn.org/owner-type"=EgressIP, priority="100"}
match               : "ip4.src == 10.244.2.3"
nexthop             : []
nexthops            : ["100.88.0.3", "100.88.0.4"]
options             : {}
priority            : 100

_uuid               : 2fa7dfd0-7f12-4cfe-a00e-bbd2e281b898
action              : allow
external_ids        : {"k8s.ovn.org/name"=EIP-No-Reroute-Pod-To-CDN-Svc, "k8s.ovn.org/owner-controller"=default-network-controller, "k8s.ovn.org/owner-type"=EgressIP, network=tenant-blue_blue}
match               : "(ip4.src == $a13034631766585475295 || ip4.src == $a13607449821398607916) && ip4.dst == $a3613486944346402462"
nexthop             : []
nexthops            : []
options             : {pkt_mark="1008"}
priority            : 102
"""

ROUTE = """\
_uuid               : 3fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
external_ids        : {"k8s.ovn.org/owner-controller"=RouteImport}
ip_prefix           : "172.26.0.0/16"
nexthop             : "172.18.0.5"
output_port         : "rtoe-GR_ovn-worker"
policy              : []
route_table         : ""
"""

ADDRESS_SET = """\
_uuid               : 4fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
addresses           : ["10.244.2.3", "10.244.0.6"]
external_ids        : {ip-family=v4, "k8s.ovn.org/name"=egressip-served-pods, "k8s.ovn.org/owner-controller"=default-network-controller, "k8s.ovn.org/owner-type"=EgressIP, network=tenant-blue_blue}
name                : a13034631766585475295

_uuid               : 4fa7dfd0-7f12-4cfe-a00e-bbd2e281b898
addresses           : []
external_ids        : {"k8s.ovn.org/name"=node-ips, "k8s.ovn.org/owner-type"=ClusterNodeIPs}
name                : a3613486944346402462
"""

QOS = """\
_uuid               : 5fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
action              : {mark=42}
direction           : from-lport
external_ids        : {"k8s.ovn.org/name"=EgressIP-Mark-Reply-Traffic, "k8s.ovn.org/owner-type"=EgressIP}
match               : "ip4.src == $a13034631766585475295 && ct.trk && ct.rpl"
priority            : 103
"""

LB_GROUP = """\
_uuid               : 6fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
load_balancer       : [7fa7dfd0-7f12-4cfe-a00e-bbd2e281b897, 7fa7dfd0-7f12-4cfe-a00e-bbd2e281b898]
name                : clusterLBGroup
"""

ROUTER = """\
_uuid               : 8fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
load_balancer_group : [6fa7dfd0-7f12-4cfe-a00e-bbd2e281b897]
name                : ovn_cluster_router
policies            : [2fa7dfd0-7f12-4cfe-a00e-bbd2e281b897, 2fa7dfd0-7f12-4cfe-a00e-bbd2e281b898]
static_routes       : [3fa7dfd0-7f12-4cfe-a00e-bbd2e281b897]
"""

SWITCH = """\
_uuid               : 9fa7dfd0-7f12-4cfe-a00e-bbd2e281b897
load_balancer_group : [6fa7dfd0-7f12-4cfe-a00e-bbd2e281b897]
name                : ovn-worker
qos_rules           : [5fa7dfd0-7f12-4cfe-a00e-bbd2e281b897]
"""


def _dump(root: Path, table: str, text: str) -> None:
    path = root / "network_logs/ovn-kubernetes" / ZONE / f"ovn-nbctl-list-{table}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def statements(tmp_path):
    for table, text in (("logical-router-policy", POLICY), ("logical-router-static-route", ROUTE),
                        ("address-set", ADDRESS_SET), ("qos", QOS), ("load-balancer-group", LB_GROUP),
                        ("logical-router", ROUTER), ("logical-switch", SWITCH)):
        _dump(tmp_path, table, text)
    extractor = OVNNBDBExtractor(tmp_path)
    result = extractor.extract_all()
    assert extractor.stats["errors"] == 0
    return result


def _node(statements, label, marker):
    found = [s for s in statements if s.startswith(f"CREATE (") and f":{label} " in s and marker in s]
    assert len(found) == 1, (label, marker)
    return found[0]


def test_router_policy_records_match_action_nexthops_owner_and_address_sets(statements):
    reroute = _node(statements, "LogicalRouterPolicy", "uuid: '2fa7dfd0-7f12-4cfe-a00e-bbd2e281b897'")
    assert f"zone: '{ZONE}'" in reroute
    assert "priority: 100" in reroute and "action: 'reroute'" in reroute
    assert "nexthops: ['100.88.0.3', '100.88.0.4']" in reroute
    assert "owner_type: 'EgressIP'" in reroute and "owner_name: 'demo-egress_demo/web-a'" in reroute
    assert "address_sets: []" in reroute
    allow = _node(statements, "LogicalRouterPolicy", "uuid: '2fa7dfd0-7f12-4cfe-a00e-bbd2e281b898'")
    assert ("address_sets: ['a13034631766585475295', 'a13607449821398607916', 'a3613486944346402462']"
            in allow)
    assert "network: 'tenant-blue_blue'" in allow and "nexthops: []" in allow
    # Reason: pkt_mark ties a policy to an EgressIP mark (UDN) or the node mark 1008.
    assert "pkt_mark: '1008'" in allow and "pkt_mark: ''" in reroute


def test_static_route_records_prefix_nexthop_port_and_owner_controller(statements):
    route = _node(statements, "LogicalRouterStaticRoute", "ip_prefix: '172.26.0.0/16'")
    assert "nexthop: '172.18.0.5'" in route and "output_port: 'rtoe-GR_ovn-worker'" in route
    assert "owner_controller: 'RouteImport'" in route and "owner_type: ''" in route
    assert "policy: ''" in route


def test_address_set_records_name_addresses_and_owner(statements):
    served = _node(statements, "AddressSet", "name: 'a13034631766585475295'")
    assert "addresses: ['10.244.2.3', '10.244.0.6']" in served
    assert "owner_type: 'EgressIP'" in served and "owner_name: 'egressip-served-pods'" in served
    empty = _node(statements, "AddressSet", "name: 'a3613486944346402462'")
    assert "addresses: []" in empty


def test_qos_records_direction_priority_action_and_address_sets(statements):
    qos = _node(statements, "QoS", "priority: 103")
    assert "direction: 'from-lport'" in qos and "mark=42" in qos
    assert "address_sets: ['a13034631766585475295']" in qos


def test_load_balancer_group_and_the_new_router_and_switch_columns(statements):
    group = _node(statements, "LoadBalancerGroup", "name: 'clusterLBGroup'")
    assert "load_balancer: ['7fa7dfd0-7f12-4cfe-a00e-bbd2e281b897', '7fa7dfd0-7f12-4cfe-a00e-bbd2e281b898']" in group
    router = _node(statements, "LogicalRouter", "name: 'ovn_cluster_router'")
    assert "policies: ['2fa7dfd0-7f12-4cfe-a00e-bbd2e281b897', '2fa7dfd0-7f12-4cfe-a00e-bbd2e281b898']" in router
    assert "static_routes: ['3fa7dfd0-7f12-4cfe-a00e-bbd2e281b897']" in router
    assert "load_balancer_group: ['6fa7dfd0-7f12-4cfe-a00e-bbd2e281b897']" in router
    switch = _node(statements, "LogicalSwitch", "name: 'ovn-worker'")
    assert "qos_rules: ['5fa7dfd0-7f12-4cfe-a00e-bbd2e281b897']" in switch
    assert "load_balancer_group: ['6fa7dfd0-7f12-4cfe-a00e-bbd2e281b897']" in switch


@pytest.mark.parametrize("relationship, column", [
    ("HAS_POLICY", "policies"), ("HAS_STATIC_ROUTE", "static_routes"), ("HAS_QOS", "qos_rules"),
    ("HAS_LOAD_BALANCER_GROUP", "load_balancer_group"),
])
def test_column_links_stay_inside_one_zone(relationship, column):
    rules = [s for s in ovn_cross_references.NBDB_CROSS_REFERENCES.split(";") if f"[:{relationship}]" in s]
    assert rules, relationship
    for rule in rules:
        assert f".{column}" in rule and "zone:" in rule, rule


def test_load_balancer_group_links_its_load_balancers():
    rules = [s for s in ovn_cross_references.NBDB_CROSS_REFERENCES.split(";")
             if "(g)-[:HAS_LOAD_BALANCER]->(lb)" in s]
    assert len(rules) == 1 and "g.load_balancer" in rules[0] and "zone: g.zone" in rules[0]


def test_rows_link_the_address_sets_their_match_names():
    rule = [s for s in ovn_cross_references.NBDB_CROSS_REFERENCES.split(";") if "[:USES_ADDRESS_SET]" in s]
    assert len(rule) == 1
    assert "UNWIND row.address_sets" in rule[0] and "zone: row.zone" in rule[0]


def test_missing_tables_yield_no_rows(tmp_path):
    extractor = OVNNBDBExtractor(tmp_path)
    statements = extractor.extract_all()
    assert not [s for s in statements if s.startswith("CREATE (") and ":AddressSet " in s]
    assert extractor.stats["errors"] == 0
