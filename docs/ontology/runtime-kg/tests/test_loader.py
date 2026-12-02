#!/usr/bin/env python3
# ABOUT: Unit tests for the Neo4j loader: statement splitting, ordering, batching,
# ABOUT: dry run and error handling, using a fake driver instead of a live Neo4j.

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from loader import load_to_neo4j
from loader.load_to_neo4j import (
    Neo4jLoader,
    order_statements,
    parse_cypher_file,
    split_cypher_statements,
)


class FakeResult:
    """Result object exposing the summary counters the loader reads."""

    def __init__(self, nodes=0, relationships=0):
        self._counters = SimpleNamespace(nodes_created=nodes, relationships_created=relationships)

    def consume(self):
        return SimpleNamespace(counters=self._counters)


class FakeSession:
    """Records statements; raises for statements containing a marker string."""

    def __init__(self, executed, fail_marker):
        self.executed = executed
        self.fail_marker = fail_marker

    def run(self, statement, **params):
        if self.fail_marker and self.fail_marker in statement:
            raise RuntimeError("syntax error")
        self.executed.append(statement)
        if statement.startswith("CREATE"):
            return FakeResult(nodes=1)
        return FakeResult(relationships=1)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeDriver:
    def __init__(self, fail_marker=None):
        self.executed = []
        self.sessions = 0
        self.closed = False
        self.fail_marker = fail_marker

    def session(self):
        self.sessions += 1
        return FakeSession(self.executed, self.fail_marker)

    def close(self):
        self.closed = True


class TestSplitCypherStatements:
    def test_splits_multi_line_statements_and_drops_comments(self):
        text = """// header comment
CREATE (p:Pod {
  name: 'a'
});

// Link pods
MATCH (p:Pod)
MATCH (ns:Namespace)
CREATE (p)-[:IN_NAMESPACE]->(ns);
"""
        assert split_cypher_statements(text) == [
            "CREATE (p:Pod { name: 'a' });",
            "MATCH (p:Pod) MATCH (ns:Namespace) CREATE (p)-[:IN_NAMESPACE]->(ns);",
        ]

    def test_keeps_trailing_statement_without_semicolon(self):
        assert split_cypher_statements("MATCH (n)\nRETURN n") == ["MATCH (n) RETURN n"]

    def test_empty_and_comment_only_input_yields_nothing(self):
        assert split_cypher_statements("") == []
        assert split_cypher_statements("// only\n\n// comments\n") == []


class TestOrderStatements:
    def test_nodes_before_relationships_and_multi_statement_strings_split(self):
        # Extractors emit their cross-references as one string holding several
        # statements; each must reach Neo4j as its own statement.
        statements = [
            "// Link\nMATCH (a:A)\nCREATE (a)-[:R]->(a);\n\nMATCH (b:B)\nMERGE (b)-[:S]->(b);",
            "CREATE (a:A {name: 'x'});",
        ]
        nodes, relationships = order_statements(statements)
        assert nodes == ["CREATE (a:A {name: 'x'});"]
        assert relationships == [
            "MATCH (a:A) CREATE (a)-[:R]->(a);",
            "MATCH (b:B) MERGE (b)-[:S]->(b);",
        ]

    def test_unknown_statement_type_runs_with_nodes(self):
        nodes, relationships = order_statements(["CALL db.labels();"])
        assert nodes == ["CALL db.labels();"]
        assert relationships == []


class TestParseCypherFile:
    def test_reads_statements_from_file(self, tmp_path):
        path = tmp_path / "graph.cql"
        path.write_text("CREATE (n:Node {name: 'a'});\nCREATE (n:Node {name: 'b'});\n")
        assert len(parse_cypher_file(path)) == 2

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            parse_cypher_file(tmp_path / "missing.cql")


class TestNeo4jLoader:
    def test_loads_nodes_then_relationships_and_counts(self):
        driver = FakeDriver()
        loader = Neo4jLoader(driver)
        loader.load_cypher_statements([
            "MATCH (a:A) CREATE (a)-[:R]->(a);",
            "CREATE (a:A);",
            "CREATE (b:B);",
        ], batch_size=1)

        assert driver.executed == [
            "CREATE (a:A);",
            "CREATE (b:B);",
            "MATCH (a:A) CREATE (a)-[:R]->(a);",
        ]
        assert loader.stats["nodes_created"] == 2
        assert loader.stats["relationships_created"] == 1
        assert loader.stats["statements_executed"] == 3
        assert loader.stats["errors"] == 0

    def test_failed_statement_is_counted_and_loading_continues(self):
        driver = FakeDriver(fail_marker="BROKEN")
        loader = Neo4jLoader(driver)
        loader.load_cypher_statements(["CREATE (a:BROKEN);", "CREATE (b:B);"])

        assert driver.executed == ["CREATE (b:B);"]
        assert loader.stats["errors"] == 1
        assert loader.stats["statements_executed"] == 1

    def test_empty_statement_list_opens_no_session(self):
        driver = FakeDriver()
        Neo4jLoader(driver).load_cypher_statements([])
        assert driver.sessions == 0

    def test_close_closes_driver(self):
        driver = FakeDriver()
        Neo4jLoader(driver).close()
        assert driver.closed


class TestMainDryRun:
    def test_dry_run_parses_without_connecting(self, tmp_path, monkeypatch, capsys):
        path = tmp_path / "graph.cql"
        path.write_text("CREATE (a:A);\nMATCH (a:A) CREATE (a)-[:R]->(a);\n")

        def refuse_connect(*args, **kwargs):
            raise AssertionError("dry run must not connect to Neo4j")

        monkeypatch.setattr(Neo4jLoader, "connect", classmethod(refuse_connect))
        monkeypatch.setattr(sys, "argv", ["load_to_neo4j.py", "--input", str(path), "--dry-run"])

        load_to_neo4j.main()

        out = capsys.readouterr().out
        assert "1 node statements" in out
        assert "1 relationship statements" in out

    def test_password_required_without_dry_run(self, tmp_path, monkeypatch):
        path = tmp_path / "graph.cql"
        path.write_text("CREATE (a:A);\n")
        monkeypatch.setattr(sys, "argv", ["load_to_neo4j.py", "--input", str(path)])

        with pytest.raises(SystemExit) as excinfo:
            load_to_neo4j.main()
        assert excinfo.value.code == 2
