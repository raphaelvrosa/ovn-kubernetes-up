# ABOUT: Checks on the KIND sample in Neo4j that OVN rows are linked to the controllers that write
# ABOUT: them, and only to those: owner type, default versus user defined network, load balancer kind.


def _ids(session, query, **params):
    return sorted(r["id"] for r in session.run(query, **params))


def test_every_row_with_an_owner_type_has_a_controller(driver):
    with driver.session() as session:
        orphans = session.run("""
            MATCH (row) WHERE row.owner_type IS NOT NULL AND row.owner_type <> ''
              AND NOT (row)-[:MANAGED_BY]->(:Controller)
            RETURN labels(row)[0] AS label, row.owner_type AS owner_type, count(*) AS rows""").data()
        linked = session.run("MATCH (row)-[:MANAGED_BY]->(:Controller) RETURN count(DISTINCT row) AS n").single()["n"]
    assert orphans == []
    assert linked > 0


def test_network_policy_acl_belongs_to_the_network_policy_controller_only(driver):
    with driver.session() as session:
        ids = _ids(session, """
            MATCH (:ACL {owner_type: 'NetworkPolicy', owner_name: 'demo:allow-web'})-[:MANAGED_BY]->(c)
            RETURN DISTINCT c.id AS id""")
    assert ids == ["networkpolicy-controller"]


def test_default_network_namespace_port_group_is_not_linked_to_udn_controllers(driver):
    with driver.session() as session:
        ids = _ids(session, """
            MATCH (:PortGroup {owner_type: 'Namespace', owner_name: 'demo',
                               owner_controller: 'default-network-controller'})-[:MANAGED_BY]->(c)
            RETURN DISTINCT c.id AS id""")
    assert ids == ["default-network-controller"]


def test_udn_rows_are_not_linked_to_the_default_network_controller(driver):
    with driver.session() as session:
        ids = _ids(session, """
            MATCH (row)-[:MANAGED_BY]->(c)
            WHERE row.owner_controller = 'tenant-blue_blue-network-controller'
            RETURN DISTINCT c.id AS id""")
    assert ids
    assert "default-network-controller" not in ids


def test_service_load_balancers_belong_to_the_services_controller(driver):
    with driver.session() as session:
        ids = _ids(session, """
            MATCH (:LoadBalancer {owner: 'demo/web'})-[:MANAGED_BY]->(c) RETURN DISTINCT c.id AS id""")
    assert ids == ["services-controller"]


def test_rows_without_owner_keys_have_no_controller(driver):
    with driver.session() as session:
        count = session.run("""
            MATCH (ls:LogicalSwitch)-[:MANAGED_BY]->() RETURN count(*) AS n""").single()["n"]
    assert count == 0
