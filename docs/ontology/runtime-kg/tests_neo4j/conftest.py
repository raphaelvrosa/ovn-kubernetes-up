# ABOUT: Shared fixture for the Neo4j-backed tests: clears the database and loads the schema
# ABOUT: and the KIND sample once per test session, then hands out the driver.
"""Neo4j test fixtures.

Needs a running Neo4j (see samples/kind/README.md) and NEO4J_PASSWORD set;
NEO4J_URL and NEO4J_USER default to bolt://localhost:7687 and neo4j. Tests
that change the graph do it inside a transaction they roll back, so every
module sees the sample as loaded.
"""

import os
import sys
from pathlib import Path

import pytest

RUNTIME_KG = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RUNTIME_KG))
from loader.load_to_neo4j import Neo4jLoader  # noqa: E402
from loader.parse_must_gather import MustGatherParser  # noqa: E402

SAMPLE = RUNTIME_KG / "samples" / "kind" / "must-gather"


def neo4j_settings():
    """Return (url, user, password) from the environment; fail the test without a password."""
    password = os.environ.get("NEO4J_PASSWORD")
    if not password:
        pytest.fail("set NEO4J_PASSWORD (and NEO4J_URL, NEO4J_USER if not the defaults) to run these tests")
    return (os.environ.get("NEO4J_URL", "bolt://localhost:7687"),
            os.environ.get("NEO4J_USER", "neo4j"), password)


@pytest.fixture(scope="session")
def driver():
    loader = Neo4jLoader.connect(*neo4j_settings())
    try:
        with loader.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n").consume()
        loader.load_cypher_file(RUNTIME_KG / "schema" / "neo4j_schema.cql")
        loader.load_cypher_statements(MustGatherParser(SAMPLE).parse_all())
        assert loader.stats["errors"] == 0
        yield loader.driver
    finally:
        loader.close()
