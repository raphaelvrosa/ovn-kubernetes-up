# ABOUT: Tests the deterministic Turtle writer shared by the ontology generators.
# ABOUT: Covers term helpers, stable rendering, rdflib round-trip and the write-or-check step.

import sys
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ttl_writer  # noqa: E402

PREFIXES = {"ovnk": ttl_writer.OVNK, "crd": ttl_writer.CRD}


def _render(subjects):
    return ttl_writer.render(PREFIXES, subjects, generator="scripts/gen.py", inputs=["in/*.yaml"])


def test_render_parses_and_keeps_every_statement():
    text = _render([
        ("crd:EgressIP", [("a", "ovnk:CRD"),
                          ("ovnk:kind", ttl_writer.literal("EgressIP")),
                          ("ovnk:hasField", ttl_writer.literal("spec.egressIPs")),
                          ("ovnk:hasField", ttl_writer.literal("status.items"))]),
    ])
    graph = Graph().parse(data=text, format="turtle")
    subject = URIRef(ttl_writer.CRD + "EgressIP")
    assert len(graph) == 4
    assert set(graph.objects(subject, URIRef(ttl_writer.OVNK + "hasField"))) == {
        Literal("spec.egressIPs"), Literal("status.items")}


def test_render_is_independent_of_input_order_and_duplicates():
    one = _render([
        ("crd:B", [("ovnk:kind", '"B"'), ("a", "ovnk:CRD")]),
        ("crd:A", [("ovnk:hasField", '"z"'), ("ovnk:hasField", '"a"'), ("a", "ovnk:CRD")]),
    ])
    other = _render([
        ("crd:A", [("a", "ovnk:CRD"), ("ovnk:hasField", '"a"')]),
        ("crd:B", [("a", "ovnk:CRD"), ("ovnk:kind", '"B"'), ("ovnk:kind", '"B"')]),
        ("crd:A", [("ovnk:hasField", '"z"')]),
    ])
    assert one == other
    assert one.index("crd:A") < one.index("crd:B")
    assert one.index('"a"') < one.index('"z"')


def test_header_names_generator_and_inputs_without_volatile_data():
    text = _render([("crd:A", [("a", "ovnk:CRD")])])
    header = text.split("\n\n", 1)[0]
    assert "scripts/gen.py" in header and "in/*.yaml" in header and "Do not edit" in header
    assert not any(ch.isdigit() for ch in header)
    # Reason: every code file in the repository opens with two grep-able ABOUT lines.
    assert [line.startswith("# ABOUT: ") for line in header.splitlines()[:3]] == [True, True, False]


def test_literal_escapes_round_trip():
    value = 'say "hi"\\ on\ttwo\nlines'
    text = _render([("crd:A", [("ovnk:kind", ttl_writer.literal(value))])])
    graph = Graph().parse(data=text, format="turtle")
    assert list(graph.objects()) == [Literal(value)]


def test_literal_bool_and_int_are_bare_tokens():
    assert ttl_writer.literal(True) == "true"
    assert ttl_writer.literal(7) == "7"


def test_render_without_subjects_is_only_header_and_prefixes():
    text = _render([])
    assert len(Graph().parse(data=text, format="turtle")) == 0
    assert text.endswith("> .\n")


@pytest.mark.parametrize("local", ["", "has space", "a.b", "x:y"])
def test_qname_rejects_unsafe_local_names(local):
    with pytest.raises(ttl_writer.TurtleError):
        ttl_writer.qname("ovnk", local)


def test_render_rejects_undeclared_prefix():
    with pytest.raises(ttl_writer.TurtleError, match="undeclared prefix"):
        _render([("ctrl:x", [("a", "ovnk:Controller")])])


def test_literal_rejects_unsupported_type():
    with pytest.raises(ttl_writer.TurtleError):
        ttl_writer.literal(1.5)


def test_write_or_check_writes_then_reports_up_to_date(tmp_path, capsys):
    target = tmp_path / "nested" / "out.ttl"
    assert ttl_writer.write_or_check({target: "a\n"}, check=False) == 0
    assert target.read_text(encoding="utf-8") == "a\n"
    assert ttl_writer.write_or_check({target: "a\n"}, check=True) == 0
    assert "up to date" in capsys.readouterr().out


def test_write_or_check_reports_drift_without_writing(tmp_path, capsys):
    stale = tmp_path / "stale.ttl"
    stale.write_text("old\n", encoding="utf-8")
    missing = tmp_path / "missing.ttl"
    assert ttl_writer.write_or_check({stale: "fresh\n", missing: "x\n"}, check=True) == 1
    out = capsys.readouterr().out
    assert f"DRIFT {stale}: 1 line(s) to add, 1 line(s) to remove" in out
    assert f"DRIFT {missing}: file is missing" in out
    assert stale.read_text(encoding="utf-8") == "old\n"
    assert not missing.exists()
