# ABOUT: Runs every debugging query in queries/debug_queries.py against the KIND sample in Neo4j
# ABOUT: and checks the rows it returns for known pods, services, policies and port groups.
"""Debug queries against Neo4j.

Uses the `driver` fixture from conftest.py (the KIND sample, loaded once).
Queries that should report a defect run inside a transaction that plants it
and is rolled back.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import neo4j_settings

RUNTIME_KG = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RUNTIME_KG))
from queries.debug_queries import DebugQueries  # noqa: E402

# Port group of NetworkPolicy demo/allow-web in the sample (its name is a hash).
ALLOW_WEB_PG = "a545722896612785607"


def _rows(runner, query_dict):
    return [record.data() for record in runner.run(query_dict["query"], query_dict["params"])]


def _run(driver, query_dict, mutation=None):
    """Run a debug query, after a mutation that is rolled back when one is given."""
    with driver.session() as session:
        if mutation is None:
            return _rows(session, query_dict)
        tx = session.begin_transaction()
        try:
            tx.run(mutation).consume()
            return _rows(tx, query_dict)
        finally:
            tx.rollback()


def test_every_debug_query_is_tested_here():
    tested = {"pod_connectivity_path", "missing_acls_for_pod", "nat_rules_for_pod",
              "service_endpoint_mapping", "network_policy_impact", "egress_ip_assignment",
              "port_group_membership"}
    assert set(DebugQueries.list_queries()) == tested


# pod_connectivity_path

def test_connectivity_between_pods_on_two_nodes_crosses_the_transit_switch(driver):
    rows = _run(driver, DebugQueries.pod_connectivity_path("demo", "web-a", "demo", "web-b"))
    assert rows == [{
        "src_namespace": "demo", "src_pod": "web-a", "src_node": "ovn-worker", "src_zone": "ovn-worker",
        "src_ips": ["10.244.2.3"], "src_lsp": "demo_web-a", "src_switch": "ovn-worker",
        "src_router_port": "rtos-ovn-worker", "src_router": "ovn_cluster_router",
        "transit_switch": "transit_switch", "dst_transit_port": "tstor-ovn-worker2",
        "remote_port_in_src_zone": "tstor-ovn-worker2",
        "dst_router": "ovn_cluster_router", "dst_router_port": "rtos-ovn-worker2",
        "dst_switch": "ovn-worker2", "dst_lsp": "demo_web-b", "dst_ips": ["10.244.0.6"],
        "dst_zone": "ovn-worker2", "dst_node": "ovn-worker2", "dst_pod": "web-b", "dst_namespace": "demo",
    }]


def test_connectivity_gives_a_row_per_port_of_a_pod_on_a_user_defined_network(driver):
    rows = _run(driver, DebugQueries.pod_connectivity_path("tenant-blue", "blue-a", "demo", "web-a"))
    by_port = {row["src_lsp"]: row for row in rows}
    assert set(by_port) == {"tenant-blue_blue-a", "tenant.blue.blue_tenant-blue_blue-a"}
    default = by_port["tenant-blue_blue-a"]
    assert (default["src_switch"], default["src_router"], default["dst_router"]) == (
        "ovn-worker", "ovn_cluster_router", "ovn_cluster_router")
    # Same node, so the path does not leave the zone.
    assert default["transit_switch"] is None and default["remote_port_in_src_zone"] is None
    udn = by_port["tenant.blue.blue_tenant-blue_blue-a"]
    assert (udn["src_switch"], udn["src_router"], udn["src_ips"]) == (
        "tenant.blue_blue_ovn-worker", "tenant.blue_blue_ovn_cluster_router", ["10.20.2.3"])


def test_connectivity_shows_a_missing_remote_transit_port(driver):
    mutation = ("MATCH (l:LogicalSwitchPort {name: 'tstor-ovn-worker2', zone: 'ovn-worker', type: 'remote'}) "
                "DETACH DELETE l")
    rows = _run(driver, DebugQueries.pod_connectivity_path("demo", "web-a", "demo", "web-b"), mutation)
    assert len(rows) == 1
    assert rows[0]["dst_transit_port"] == "tstor-ovn-worker2"
    assert rows[0]["remote_port_in_src_zone"] is None


def test_connectivity_for_an_unknown_pod_has_no_rows(driver):
    assert _run(driver, DebugQueries.pod_connectivity_path("demo", "web-a", "demo", "nope")) == []


# missing_acls_for_pod

def test_acls_for_a_pod_come_from_its_port_groups(driver):
    rows = _run(driver, DebugQueries.missing_acls_for_pod("demo", "web-a"))
    assert len(rows) == 1
    row = rows[0]
    assert (row["lsp_name"], row["switch_name"], row["zone"]) == ("demo_web-a", "ovn-worker", "ovn-worker")
    assert row["network_policies"] == ["allow-web"]
    assert row["policies_missing_port_group"] == []
    assert {(pg["owner_type"], pg["owner_name"]) for pg in row["port_groups"]} == {
        ("NetworkPolicy", "demo:allow-web"), ("NetpolNamespace", "demo"), ("Namespace", "demo")}
    assert {(a["owner_type"], a["action"], a["priority"]) for a in row["acls"]} == {
        ("NetworkPolicy", "allow-related", 1001), ("NetpolNamespace", "allow", 1001),
        ("NetpolNamespace", "drop", 1000), ("EgressFirewall", "drop", 10000)}


def test_acls_for_a_pod_name_a_policy_whose_port_group_lacks_the_port(driver):
    mutation = (f"MATCH (:LogicalSwitchPort {{name: 'demo_web-a'}})-[r:MEMBER_OF]->(:PortGroup {{name: '{ALLOW_WEB_PG}'}}) "
                "DELETE r")
    rows = _run(driver, DebugQueries.missing_acls_for_pod("demo", "web-a"), mutation)
    assert rows[0]["policies_missing_port_group"] == ["allow-web"]
    assert all(a["owner_type"] != "NetworkPolicy" for a in rows[0]["acls"])


# nat_rules_for_pod

def test_nat_rules_for_a_pod_include_its_egress_ip_snat_on_the_egress_node(driver):
    rows = _run(driver, DebugQueries.nat_rules_for_pod("demo", "web-a"))
    assert rows == [{
        "pod_namespace": "demo", "pod_name": "web-a", "pod_node": "ovn-worker", "pod_ip": "10.244.2.3",
        "zone": "ovn-worker2", "router": "GR_ovn-worker2", "type": "snat",
        "logical_ip": "10.244.2.3", "external_ip": "172.18.0.200", "logical_port": "k8s-ovn-worker2",
        "owner_type": "EgressIP", "owner_name": "demo-egress_demo/web-a",
    }]


def test_nat_rules_skip_subnet_wide_snat(driver):
    # blue-a is only covered by the cluster and node subnet SNATs (logical_ip is a CIDR).
    assert _run(driver, DebugQueries.nat_rules_for_pod("tenant-blue", "blue-a")) == []


# service_endpoint_mapping

def test_service_endpoints_list_each_zone_load_balancer_and_its_backend_pods(driver):
    rows = _run(driver, DebugQueries.service_endpoint_mapping("demo", "web"))
    assert [row["zone"] for row in rows] == ["ovn-control-plane", "ovn-worker", "ovn-worker2"]
    for row in rows:
        assert row["cluster_ip"] == "10.96.37.202"
        assert row["load_balancer"] == "Service_demo/web_TCP_cluster"
        assert sorted(row["backend_ips"]) == ["10.244.0.6", "10.244.2.3"]
        assert sorted((p["pod"], p["node"], tuple(p["ips"])) for p in row["backend_pods"]) == [
            ("web-a", "ovn-worker", ("10.244.2.3",)), ("web-b", "ovn-worker2", ("10.244.0.6",))]
        assert row["backends_without_pod_port"] == []
        # Cluster-wide load balancers are attached through the zone's Load_Balancer_Group.
        node = row["zone"]
        assert sorted(row["attached_to"]) == [f"LogicalRouter:GR_{node} via clusterLBGroup",
                                              f"LogicalSwitch:{node} via clusterLBGroup"]


def test_service_endpoints_show_host_backends_and_attachments(driver):
    rows = _run(driver, DebugQueries.service_endpoint_mapping("default", "kubernetes"))
    by_zone = {row["zone"]: row for row in rows}
    worker = by_zone["ovn-worker"]
    assert worker["backends_without_pod_port"] == ["172.18.0.4"]
    assert worker["backend_pods"] == []
    assert sorted(worker["attached_to"]) == ["LogicalRouter:GR_ovn-worker", "LogicalSwitch:ovn-worker"]


def test_service_endpoints_for_an_unknown_service_have_no_rows(driver):
    assert _run(driver, DebugQueries.service_endpoint_mapping("demo", "nope")) == []


# network_policy_impact

def test_network_policy_impact_lists_selected_pods_and_acls(driver):
    rows = _run(driver, DebugQueries.network_policy_impact("demo", "allow-web"))
    assert len(rows) == 1
    row = rows[0]
    assert row["policy_types"] == '["Ingress"]'
    assert sorted((p["pod"], p["node"], p["lsp"], p["zone"], p["in_policy_port_group"])
                  for p in row["affected_pods"]) == [
        ("web-a", "ovn-worker", "demo_web-a", "ovn-worker", True),
        ("web-b", "ovn-worker2", "demo_web-b", "ovn-worker2", True)]
    assert sorted(a["zone"] for a in row["acls"]) == ["ovn-control-plane", "ovn-worker", "ovn-worker2"]


def test_network_policy_impact_flags_a_pod_missing_from_the_port_group(driver):
    mutation = (f"MATCH (:LogicalSwitchPort {{name: 'demo_web-a'}})-[r:MEMBER_OF]->(:PortGroup {{name: '{ALLOW_WEB_PG}'}}) "
                "DELETE r")
    rows = _run(driver, DebugQueries.network_policy_impact("demo", "allow-web"), mutation)
    flags = {p["pod"]: p["in_policy_port_group"] for p in rows[0]["affected_pods"]}
    assert flags == {"web-a": False, "web-b": True}


# egress_ip_assignment

def test_egress_ip_assignment_for_a_namespace(driver):
    rows = _run(driver, DebugQueries.egress_ip_assignment("demo"))
    assert len(rows) == 1
    row = rows[0]
    assert (row["egress_ip_name"], row["egress_ips"]) == ("demo-egress", ["172.18.0.200"])
    assert row["assignments"] == [{"egress_ip": "172.18.0.200", "node": "ovn-worker2", "on_primary_network": True}]
    pods = {p["pod"]: p for p in row["pods"]}
    assert set(pods) == {"web-a", "web-b"}
    for name, ip in (("web-a", "10.244.2.3"), ("web-b", "10.244.0.6")):
        assert pods[name]["snat"] == [{"zone": "ovn-worker2", "router": "GR_ovn-worker2",
                                       "logical_ip": ip, "external_ip": "172.18.0.200"}]


def test_egress_ip_assignment_shows_a_pod_without_snat(driver):
    mutation = "MATCH (n:NAT {owner_type: 'EgressIP', logical_ip: '10.244.2.3'}) DETACH DELETE n"
    rows = _run(driver, DebugQueries.egress_ip_assignment("demo"), mutation)
    assert {p["pod"]: len(p["snat"]) for p in rows[0]["pods"]} == {"web-a": 0, "web-b": 1}


def test_egress_ip_assignment_for_an_unselected_namespace_has_no_rows(driver):
    assert _run(driver, DebugQueries.egress_ip_assignment("kube-system")) == []


# port_group_membership

def test_port_group_membership_per_zone(driver):
    rows = _run(driver, DebugQueries.port_group_membership(ALLOW_WEB_PG))
    assert [(r["zone"], r["owner_type"], r["owner_name"], r["acl_count"]) for r in rows] == [
        ("ovn-control-plane", "NetworkPolicy", "demo:allow-web", 1),
        ("ovn-worker", "NetworkPolicy", "demo:allow-web", 1),
        ("ovn-worker2", "NetworkPolicy", "demo:allow-web", 1)]
    members = {r["zone"]: r["members"] for r in rows}
    assert members["ovn-control-plane"] == []
    assert members["ovn-worker"] == [{"lsp": "demo_web-a", "pod": "web-a", "namespace": "demo",
                                      "ips": ["10.244.2.3"]}]
    assert members["ovn-worker2"] == [{"lsp": "demo_web-b", "pod": "web-b", "namespace": "demo",
                                       "ips": ["10.244.0.6"]}]


def test_port_group_membership_lists_ports_without_a_pod(driver):
    rows = _run(driver, DebugQueries.port_group_membership("a13298398610555951118"))
    worker = next(r for r in rows if r["zone"] == "ovn-worker")
    assert worker["members"] == [{"lsp": "k8s-ovn-worker", "pod": None, "namespace": None,
                                  "ips": ["10.244.2.2"]}]


# run_debug_query.py

def test_runner_prints_rows_as_json(driver):  # driver: the sample must be loaded
    url, user, password = neo4j_settings()
    script = RUNTIME_KG / "queries" / "run_debug_query.py"
    result = subprocess.run(
        [sys.executable, "-W", "error", str(script), "service-endpoints", "--namespace", "demo",
         "--service", "web", "--format", "json", "--neo4j-url", url, "--neo4j-user", user],
        capture_output=True, text=True, check=False, timeout=120,
        env={"NEO4J_PASSWORD": password, "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1",
             "PYTHONPATH": ":".join(sys.path)})
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    payload = result.stdout[result.stdout.index("["):result.stdout.rindex("]") + 1]
    assert [row["zone"] for row in json.loads(payload)] == ["ovn-control-plane", "ovn-worker", "ovn-worker2"]
