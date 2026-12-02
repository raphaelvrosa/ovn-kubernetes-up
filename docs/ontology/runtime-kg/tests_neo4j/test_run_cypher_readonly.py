# ABOUT: Checks the read-only Cypher tool against the KIND sample in Neo4j: reads print JSON rows, and
# ABOUT: any statement that would change the graph is refused by Neo4j and leaves the graph unchanged.

import json
import subprocess
import sys
from pathlib import Path

from conftest import neo4j_settings

SCRIPT = Path(__file__).resolve().parent.parent / "queries" / "run_cypher_readonly.py"


def _run(driver, query):  # driver: the sample must be loaded
    url, user, password = neo4j_settings()
    return subprocess.run(
        [sys.executable, "-W", "error", str(SCRIPT), "--neo4j-url", url, "--neo4j-user", user, query],
        capture_output=True, text=True, check=False, timeout=120,
        env={"NEO4J_PASSWORD": password, "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1",
             "PYTHONPATH": ":".join(sys.path)})


def test_read_query_prints_rows_as_json(driver):
    result = _run(driver, "MATCH (p:Pod {namespace: 'demo'}) RETURN p.name AS name ORDER BY name")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [{"name": "web-a"}, {"name": "web-b"}]


def test_write_query_is_refused_and_changes_nothing(driver):
    result = _run(driver, "MATCH (p:Pod {namespace: 'demo', name: 'web-a'}) DETACH DELETE p")
    assert result.returncode == 1
    assert "error:" in result.stderr
    with driver.session() as session:
        assert session.run("MATCH (p:Pod {namespace: 'demo', name: 'web-a'}) RETURN count(p) AS n").single()["n"] == 1


def test_invalid_query_reports_the_error(driver):
    result = _run(driver, "MATCH (p:Pod RETURN p")
    assert result.returncode == 1 and "error:" in result.stderr


def test_unknown_property_gives_null_without_warnings(driver):
    result = _run(driver, "MATCH (p:Pod {namespace: 'demo', name: 'web-a'}) RETURN p.noSuchProperty AS x")
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(result.stdout) == [{"x": None}]
