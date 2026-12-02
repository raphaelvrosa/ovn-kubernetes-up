# ABOUT: Tests the SPARQL query tool and its named example queries.
# ABOUT: Runs every example against the merged ontology in the repository.

import json
import sys
from pathlib import Path

import pytest
from rdflib import Graph

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import query_ontology  # noqa: E402
from ontology_queries import EXAMPLES  # noqa: E402

MERGED = Path(__file__).resolve().parents[1] / "schema/merged/ovnk-merged.ttl"


@pytest.fixture(scope="module")
def graph():
    return Graph().parse(MERGED, format="turtle")


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_every_example_returns_rows(graph, name):
    assert query_ontology.run_query(graph, EXAMPLES[name][2])


def test_format_table_and_csv():
    rows = [{"a": "x", "b": "longer"}]
    assert query_ontology.format_rows(rows, "table").splitlines()[2] == "x  longer"
    assert query_ontology.format_rows(rows, "csv") == "a,b\nx,longer"
    assert query_ontology.format_rows(rows, "markdown").splitlines()[2] == "| x | longer |"


def test_format_empty_result():
    assert query_ontology.format_rows([], "table") == "No results."
    assert json.loads(query_ontology.format_rows([], "json")) == []


def test_bad_query_fails(capsys):
    assert query_ontology.main(["--ontology", str(MERGED), "--query", "SELECT WHERE"]) == 1
    assert "query failed" in capsys.readouterr().err


def test_missing_ontology_fails(tmp_path, capsys):
    assert query_ontology.main(["--ontology", str(tmp_path / "none.ttl"), "--example", "crds"]) == 1
    assert "does not exist" in capsys.readouterr().err
