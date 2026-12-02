# ABOUT: Checks on the KIND sample in Neo4j for router policies, static routes, address sets, QoS and
# ABOUT: load balancer groups, encaps: EgressIP reroute path, imported routes, shared load balancers, tunnels.


def _data(driver, query):
    with driver.session() as session:
        return session.run(query).data()


def test_egress_ip_reroute_policies_sit_on_each_network_router_in_the_pod_zone(driver):
    rows = _data(driver, """
        MATCH (lr:LogicalRouter)-[:HAS_POLICY]->(p:LogicalRouterPolicy {owner_type: 'EgressIP', priority: 100})
        RETURN p.owner_name AS owner, p.zone AS zone, lr.name AS router, p.pkt_mark AS mark,
               size(p.nexthops) AS nexthops ORDER BY owner""")
    assert [(r["owner"], r["zone"], r["router"]) for r in rows] == [
        ("blue-egress_tenant-blue/blue-a", "ovn-worker", "tenant.blue_blue_ovn_cluster_router"),
        ("demo-egress_demo/web-a", "ovn-worker", "ovn_cluster_router"),
        ("demo-egress_demo/web-b", "ovn-worker2", "ovn_cluster_router")]
    assert all(r["nexthops"] == 1 for r in rows)
    # Reason: a user defined network reroutes with the EgressIP's packet mark.
    marks = _data(driver, "MATCH (e:EgressIP {name: 'blue-egress'}) RETURN e.mark AS mark")
    assert rows[0]["mark"] == marks[0]["mark"] and rows[1]["mark"] == ""


def test_served_pods_address_set_holds_the_local_selected_pod(driver):
    rows = _data(driver, """
        MATCH (:QoS {owner_name: 'EgressIP-Mark-Reply-Traffic', zone: 'ovn-worker'})-[:USES_ADDRESS_SET]->
              (a:AddressSet {owner_name: 'egressip-served-pods', network: 'default'})
        RETURN DISTINCT a.addresses AS addresses""")
    assert rows == [{"addresses": ["10.244.2.3"]}]


def test_imported_bgp_routes_belong_to_the_route_import_controller(driver):
    rows = _data(driver, """
        MATCH (lr:LogicalRouter)-[:HAS_STATIC_ROUTE]->(r:LogicalRouterStaticRoute {ip_prefix: '172.26.0.0/16'})
        MATCH (r)-[:MANAGED_BY]->(c:Controller)
        RETURN lr.name AS router, c.id AS controller ORDER BY router""")
    assert rows
    assert {r["controller"] for r in rows} == {"routeimport-controller"}
    assert all(r["router"].startswith("GR_") for r in rows)


def test_cluster_load_balancers_are_reached_through_the_load_balancer_group(driver):
    rows = _data(driver, """
        MATCH (ls:LogicalSwitch {name: 'ovn-worker', zone: 'ovn-worker'})-[:HAS_LOAD_BALANCER_GROUP]->(g)
              -[:HAS_LOAD_BALANCER]->(lb:LoadBalancer {owner: 'demo/web'})
        RETURN g.name AS group, lb.name AS lb""")
    assert rows == [{"group": "clusterLBGroup", "lb": "Service_demo/web_TCP_cluster"}]


def test_every_chassis_is_reached_on_its_node_internal_ip(driver):
    rows = _data(driver, """
        MATCH (n:Node)<-[:RUNS_ON]-(ch:Chassis)-[:HAS_ENCAP]->(e:Encap)
        RETURN ch.zone AS zone, n.name AS node, e.type AS type, e.ip AS ip, n.internalIPs AS internal""")
    assert len(rows) == 9  # three zones, each with the three chassis
    assert all(r["type"] == "geneve" and r["ip"] in r["internal"] for r in rows)
