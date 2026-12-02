# ABOUT: Checks the route advertisement and EVPN part of the KIND sample in Neo4j: RouteAdvertisements,
# ABOUT: generated FRRConfigurations, BGP sessions, the VTEP and the EVPN network, and their links.

NODES = ["ovn-control-plane", "ovn-worker", "ovn-worker2"]


def _data(driver, query):
    with driver.session() as session:
        return session.run(query).data()


def test_each_route_advertisements_is_accepted_and_configures_every_node(driver):
    rows = _data(driver, """
        MATCH (ra:RouteAdvertisements)-[:PRODUCES]->(f:FRRConfiguration)-[:CONFIGURES]->(n:Node)
        MATCH (f)-[:DERIVED_FROM]->(src:FRRConfiguration)
        RETURN ra.name AS ra, ra.accepted AS accepted, collect(DISTINCT src.name) AS sources,
               collect(n.name) AS nodes ORDER BY ra""")
    assert [r["ra"] for r in rows] == ["default", "green", "red"]
    for row in rows:
        assert row["accepted"] is True
        assert row["sources"] == ["receive-all"]
        assert sorted(row["nodes"]) == NODES


def test_route_advertisements_advertise_the_nads_of_their_networks(driver):
    rows = _data(driver, """
        MATCH (ra:RouteAdvertisements)-[:ADVERTISES]->(nad:NetworkAttachmentDefinition)
        RETURN ra.name AS ra, nad.namespace + '/' + nad.name AS nad ORDER BY ra""")
    assert rows == [{"ra": "default", "nad": "ovn-kubernetes/default"},
                    {"ra": "green", "nad": "tenant-green/green"},
                    {"ra": "red", "nad": "tenant-red/red"}]


def test_evpn_network_uses_an_accepted_vtep_that_every_node_has_an_address_for(driver):
    rows = _data(driver, """
        MATCH (cudn:ClusterUserDefinedNetwork {name: 'red'})-[:USES_VTEP]->(v:VTEP)<-[r:HAS_VTEP_ADDRESS]-(n:Node)
        RETURN cudn.transport AS transport, cudn.mac_vrf_vni AS vni, v.accepted AS accepted,
               n.name AS node, r.ips AS ips ORDER BY node""")
    assert [r["node"] for r in rows] == NODES
    assert {(r["transport"], r["vni"], r["accepted"]) for r in rows} == {("EVPN", 10100, True)}
    assert all(len(r["ips"]) == 1 and r["ips"][0].startswith("172.18.") for r in rows)


def test_every_node_has_frr_state_and_an_established_ipv4_session(driver):
    rows = _data(driver, """
        MATCH (n:Node)-[:HAS_FRR_STATE]->(s:FRRNodeState)
        OPTIONAL MATCH (b:BGPSessionState {bgpStatus: 'Established'})-[:SESSION_ON]->(n)
        RETURN n.name AS node, s.lastReloadResult AS reload, collect(b.peer) AS established ORDER BY node""")
    assert [r["node"] for r in rows] == NODES
    for row in rows:
        assert row["reload"] == "success"
        assert row["established"] == ["172.18.0.5"]


def test_egress_ips_carry_their_packet_mark_and_only_the_labelled_node_is_assignable(driver):
    marks = _data(driver, "MATCH (e:EgressIP) RETURN e.name AS name, e.mark AS mark ORDER BY name")
    assert [m["name"] for m in marks] == ["blue-egress", "demo-egress"]
    assert all(m["mark"] for m in marks)
    nodes = _data(driver, "MATCH (n:Node {egressAssignable: true}) RETURN n.name AS name")
    assert nodes == [{"name": "ovn-worker2"}]
