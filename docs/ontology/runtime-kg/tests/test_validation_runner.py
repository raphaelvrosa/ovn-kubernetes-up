#!/usr/bin/env python3
# ABOUT: Unit tests for the validation runner and its configuration, using a fake Neo4j
# ABOUT: driver: enabled/disabled queries, violations, query errors and the CLI report.

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from queries.validation import runner as runner_module
from queries.validation.runner import ValidationRunner, load_config

CONFIG_PATH = Path(__file__).parent.parent / "queries" / "validation" / "config" / "validation-config.json"


class FakeSession:
    """Returns canned records for queries containing a marker; can raise instead."""

    def __init__(self, records_by_marker=None, error_marker=None):
        self.records_by_marker = records_by_marker or {}
        self.error_marker = error_marker
        self.queries = []

    def run(self, query, **params):
        self.queries.append(query)
        if self.error_marker and self.error_marker in query:
            raise RuntimeError("Neo.ClientError.Statement.SyntaxError")
        for marker, records in self.records_by_marker.items():
            if marker in query:
                return list(records)
        return []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeDriver:
    def __init__(self, session):
        self._session = session
        self.closed = False

    def session(self):
        return self._session

    def close(self):
        self.closed = True


def make_runner(session, config=None):
    runner = ValidationRunner("bolt://unused", "neo4j", "unused", config or load_config(CONFIG_PATH))
    runner.driver = FakeDriver(session)
    return runner


def enabled_names(config):
    return {name for name, spec in config["queries"].items() if spec.get("enabled", True)}


class TestValidationConfig:
    def test_every_registered_query_is_configured(self):
        config = load_config(CONFIG_PATH)
        runner = ValidationRunner("bolt://unused", "neo4j", "unused", config)
        names = {cls(None).name for cls in runner.get_query_classes()}
        assert names == set(config["queries"])

    def test_disabled_queries_state_a_reason(self):
        config = load_config(CONFIG_PATH)
        for name, spec in config["queries"].items():
            if not spec["enabled"]:
                assert spec.get("disabled_reason"), name


class TestValidationRunner:
    def test_runs_only_enabled_queries_and_passes_on_empty_graph(self):
        config = load_config(CONFIG_PATH)
        report = make_runner(FakeSession(), config).run_all_validations()

        assert {r["query"] for r in report.results} == enabled_names(config)
        assert report.passed == report.total_queries
        assert report.failed == 0 and report.errors == 0

    def test_violation_makes_query_fail(self):
        records = [{"namespace": "blue", "name": "blue-network", "topology": "Layer3",
                    "role": "Primary", "subnets": ["10.20.0.0/16"]}]
        session = FakeSession(records_by_marker={"MATCH (udn:UserDefinedNetwork)\n        WHERE NOT EXISTS": records})
        report = make_runner(session).run_all_validations()

        result = next(r for r in report.results if r["query"] == "udn_must_have_nad")
        assert result["status"] == "FAIL"
        assert result["violations"] == 1
        assert report.total_violations == 1

    def test_query_error_is_reported_not_raised(self):
        session = FakeSession(error_marker="LogicalSwitchPort")
        report = make_runner(session).run_all_validations()

        assert report.errors > 0
        errored = [r for r in report.results if r["status"] == "ERROR"]
        assert all("SyntaxError" in r["error"] for r in errored)

    def test_missing_config_file_enables_everything(self, tmp_path):
        config = load_config(tmp_path / "missing.json")
        report = make_runner(FakeSession(), config).run_all_validations()
        assert report.total_queries == len(make_runner(FakeSession(), config).get_query_classes())


class TestRunnerMain:
    def test_main_writes_report_and_exits_zero_when_clean(self, tmp_path, monkeypatch):
        output = tmp_path / "report.json"

        def fake_connect(self):
            self.driver = FakeDriver(FakeSession())

        monkeypatch.setattr(ValidationRunner, "connect", fake_connect)
        monkeypatch.setattr(sys, "argv", ["runner.py", "--neo4j-password", "x", "--output", str(output)])

        runner_module.main()

        report = json.loads(output.read_text())
        assert report["failed"] == 0
        assert report["total_queries"] == len(enabled_names(load_config(CONFIG_PATH)))

    def test_main_exits_one_when_connection_fails(self, monkeypatch):
        def failing_connect(self):
            raise ConnectionError("Neo4j unavailable")

        monkeypatch.setattr(ValidationRunner, "connect", failing_connect)
        monkeypatch.setattr(sys, "argv", ["runner.py", "--neo4j-password", "x"])

        with pytest.raises(SystemExit) as excinfo:
            runner_module.main()
        assert excinfo.value.code == 1
