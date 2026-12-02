# ABOUT: Runs every enabled validation check against the KIND sample loaded into a real Neo4j.
# ABOUT: Each check must pass on the healthy sample and find the defect a small mutation plants.
"""Validation fixtures against Neo4j.

The `driver` fixture in conftest.py clears the database and loads the schema
and the KIND sample once; each failing fixture runs inside a transaction that
is rolled back.
"""

import json
import sys
from pathlib import Path

import pytest

RUNTIME_KG = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RUNTIME_KG))
from queries.validation.runner import ValidationRunner  # noqa: E402

CONFIG = RUNTIME_KG / "queries" / "validation" / "config" / "validation-config.json"

# check name -> (Cypher that plants the defect, a string the violations must mention)
MUTATIONS = {
    "orphaned_lsps_validation": (
        "MATCH (p:Pod {namespace: 'demo', name: 'web-a'}) DETACH DELETE p", "demo_web-a"),
    "orphaned_pods_validation": (
        "MATCH (l:LogicalSwitchPort {name: 'demo_web-a'}) DETACH DELETE l", "web-a"),
    "duplicate_ips_validation": (
        "MATCH (a:Pod {name: 'web-a'}), (b:Pod {name: 'web-b'}) SET b.podIP = a.podIP", "web-b"),
    "nbdb_sbdb_sync_validation": (
        "MATCH (pb:PortBinding {logical_port: 'demo_web-a'}) DETACH DELETE pb", "demo_web-a"),
    "datapath_binding_validation": (
        "MATCH (dp:DatapathBinding)-[:BINDS]->(:LogicalSwitch {name: 'ovn-worker', zone: 'ovn-worker'}) "
        "DETACH DELETE dp", "ovn-worker"),
    "chassis_binding_validation": (
        "MATCH (pb:PortBinding {logical_port: 'demo_web-a'})-[r:ON_CHASSIS]->() DELETE r "
        "SET pb.chassis = '00000000-0000-4000-8000-00000000dead'", "demo_web-a"),
    "udn_must_have_nad": (
        "MATCH (n:NetworkAttachmentDefinition {namespace: 'tenant-blue'}) DETACH DELETE n", "blue"),
    "udn_subnets_must_not_overlap": (
        "CREATE (:UserDefinedNetwork {namespace: 'tenant-red', name: 'red', topology: 'Layer3', "
        "role: 'Primary', subnets: ['10.20.128.0/17']})", "red"),
    "layer3_udn_must_have_router": (
        "MATCH (:NetworkAttachmentDefinition {namespace: 'tenant-blue'})<-[:BELONGS_TO_UDN]-(:LogicalSwitch)"
        "<-[:ATTACHED_TO]-(l:LogicalSwitchPort {type: 'router'}) DETACH DELETE l", "blue"),
    "missing_nat_rules_validation": (
        "MATCH (n:NAT {owner_type: 'EgressIP'}) WHERE n.owner_name ENDS WITH '_demo/web-a' DETACH DELETE n",
        "web-a"),
    "acl_policy_mismatch_validation": (
        "MATCH (a:ACL {zone: 'ovn-worker', owner_type: 'NetworkPolicy'}) DETACH DELETE a", "allow-web"),
    "router_port_connectivity_validation": (
        "MATCH (r:LogicalRouterPort {name: 'rtos-ovn-worker', zone: 'ovn-worker'}) DETACH DELETE r",
        "stor-ovn-worker"),
    "load_balancer_backend_validation": (
        "MATCH (l:LogicalSwitchPort {name: 'demo_web-b'}) DETACH DELETE l", "10.244.0.6"),
    "egress_ip_assignment_validation": (
        "CREATE (:EgressIP {name: 'demo-egress-copy', egressIPs: ['172.18.0.200']})", "demo-egress-copy"),
    "service_endpoint_validation": (
        "MATCH (lb:LoadBalancer {zone: 'ovn-worker', owner: 'demo/web'}) DETACH DELETE lb", "ovn-worker"),
    "network_policy_coverage_validation": (
        "MATCH (:LogicalSwitchPort {name: 'demo_web-a'})-[r:MEMBER_OF]->(:PortGroup {owner_type: 'NetworkPolicy'}) "
        "DELETE r", "web-a"),
    "port_group_consistency_validation": (
        "MATCH (np:NetworkPolicy {name: 'allow-web'}) DETACH DELETE np", "demo:allow-web"),
    "chassis_node_mapping_validation": (
        "MATCH (c:Chassis {hostname: 'ovn-worker2'}) DETACH DELETE c", "ovn-worker2"),
    "unattributed_ovn_rows_validation": (
        "MATCH (a:ACL {owner_type: 'NetworkPolicy', zone: 'ovn-worker'})-[r:MANAGED_BY]->() DELETE r",
        "NetworkPolicy"),
    "egress_ip_reroute_validation": (
        "MATCH (p:LogicalRouterPolicy {owner_type: 'EgressIP', priority: 100, owner_name: 'demo-egress_demo/web-a'}) "
        "DETACH DELETE p", "web-a"),
    "route_advertisements_validation": (
        "MATCH (ra:RouteAdvertisements {name: 'green'}) SET ra.accepted = false, ra.acceptedReason = 'ConfigurationError'",
        "green"),
    "bgp_sessions_validation": (
        "MATCH (s:BGPSessionState {node: 'ovn-worker', bgpStatus: 'Established'}) DETACH DELETE s", "ovn-worker"),
    "evpn_vtep_validation": (
        "MATCH (:Node {name: 'ovn-worker'})-[r:HAS_VTEP_ADDRESS]->() DELETE r", "ovn-worker"),
    "transit_switch_required_multi_node": (
        "MATCH (ls:LogicalSwitch {name: 'tenant.blue_blue_transit_switch', zone: 'ovn-worker'}) DETACH DELETE ls",
        "ovn-worker"),
}


def _enabled_checks():
    runner = ValidationRunner("bolt://unused", "unused", "unused", json.loads(CONFIG.read_text()))
    return {cls(None).name: cls for cls in runner.get_query_classes() if runner.is_query_enabled(cls(None).name)}


def _violations(tx, check_class):
    """Run one check; a query error fails the test instead of looking like a pass."""
    result = check_class(tx).execute()
    assert result.error is None, result.error
    return result.details


def test_every_enabled_check_has_a_failing_fixture():
    assert set(_enabled_checks()) == set(MUTATIONS)


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_check_passes_on_the_healthy_sample(driver, name):
    with driver.session() as session:
        assert _violations(session, _enabled_checks()[name]) == []


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_check_finds_the_planted_defect(driver, name):
    mutation, expected = MUTATIONS[name]
    with driver.session() as session:
        tx = session.begin_transaction()
        try:
            tx.run(mutation).consume()
            violations = _violations(tx, _enabled_checks()[name])
        finally:
            tx.rollback()
    assert violations, name
    assert any(expected in json.dumps(v.to_dict()) for v in violations), (name, violations)
