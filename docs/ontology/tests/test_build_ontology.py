# ABOUT: Tests the build step that merges core, hand-written and generated Turtle into ovnk-merged.ttl.
# ABOUT: Uses small schema directories in tmp_path and checks that the real schema builds.

import sys
from pathlib import Path

import pytest
from rdflib import Graph, Literal, Namespace, RDF, RDFS
from rdflib.namespace import OWL

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_ontology  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")

HEAD = """\
@prefix ovnk: <http://ovn-kubernetes.io/ontology#> .
@prefix ctrl: <http://ovn-kubernetes.io/ontology/controller#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""


@pytest.fixture
def schema(tmp_path):
    (tmp_path / "handwritten").mkdir()
    (tmp_path / "generated").mkdir()
    (tmp_path / "core.ttl").write_text(HEAD + """
ovnk:Controller a owl:Class ; rdfs:label "Controller" ; rdfs:comment "A controller." .
""", encoding="utf-8")
    (tmp_path / "handwritten/relations.ttl").write_text(HEAD + """
<http://ovn-kubernetes.io/ontology/relations> a owl:Ontology ;
    owl:imports <http://ovn-kubernetes.io/ontology> .
ctrl:a ovnk:priority 10 ; ovnk:ready true .
""", encoding="utf-8")
    (tmp_path / "generated/controllers.ttl").write_text(HEAD + """
ctrl:a a ovnk:Controller ; rdfs:label "A" .
""", encoding="utf-8")
    return tmp_path


def _graph(text: str) -> Graph:
    return Graph().parse(data=text, format="turtle")


def test_build_merges_all_sources(schema):
    graph = _graph(build_ontology.build(schema))
    assert (OVNK.Controller, RDF.type, OWL.Class) in graph
    assert (CTRL.a, RDF.type, OVNK.Controller) in graph
    assert (CTRL.a, RDFS.label, Literal("A")) in graph
    assert (CTRL.a, OVNK.priority, Literal(10)) in graph
    assert (CTRL.a, OVNK.ready, Literal(True)) in graph


def test_build_drops_per_file_ontology_headers(schema):
    graph = _graph(build_ontology.build(schema))
    assert not list(graph.subjects(RDF.type, OWL.Ontology))
    assert not list(graph.objects(None, OWL.imports))


def test_build_is_deterministic_and_lists_inputs(schema):
    text = build_ontology.build(schema)
    assert text == build_ontology.build(schema)
    assert "#   docs/ontology/schema/handwritten/relations.ttl" in text
    assert text.index("core.ttl") < text.index("handwritten/") < text.index("generated/")


def test_check_reports_stale_merged_file(schema, capsys):
    args = ["--schema-dir", str(schema)]
    assert build_ontology.main(args) == 0
    assert build_ontology.main(args + ["--check"]) == 0
    merged = schema / build_ontology.MERGED_FILE
    merged.write_text(merged.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert build_ontology.main(args + ["--check"]) == 1
    assert "DRIFT" in capsys.readouterr().out


def test_empty_handwritten_directory_still_builds(schema):
    (schema / "handwritten/relations.ttl").unlink()
    assert "ctrl:a" in build_ontology.build(schema)


@pytest.mark.parametrize("body, message", [
    ("ctrl:a ovnk:namePattern [ rdfs:label \"x\" ] .", "blank node"),
    ("ctrl:a ovnk:extractedAt \"2026-01-01\"^^xsd:date .", "datatype"),
    ("ctrl:a rdfs:label \"x\"@en .", "language-tagged"),
    ("ctrl:a ovnk:watches <http://example.org/Pod> .", "no known prefix"),
    ("ctrl:a ovnk:watches .", "does not parse"),
])
def test_unsupported_input_fails(schema, body, message):
    (schema / "handwritten/bad.ttl").write_text(HEAD + body + "\n", encoding="utf-8")
    with pytest.raises(build_ontology.BuildError, match=message):
        build_ontology.build(schema)


def test_missing_core_fails(schema, capsys):
    (schema / "core.ttl").unlink()
    assert build_ontology.main(["--schema-dir", str(schema)]) == 2
    assert "core.ttl" in capsys.readouterr().err


def test_real_schema_builds():
    graph = _graph(build_ontology.build(SCHEMA_DIR))
    assert (OVNK.LogicalSwitch, RDFS.subClassOf, OVNK.NBDBResource) in graph
    assert (CTRL["node-controller"], OVNK.runsIn, OVNK.ClusterManager) in graph
