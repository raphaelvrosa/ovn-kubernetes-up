#!/usr/bin/env python3
# ABOUT: Builds docs/ontology/schema/merged/ovnk-merged.ttl, the union of the core, hand-written and generated Turtle files.
# ABOUT: Output is deterministic (sorted, no timestamps, no blank nodes); --check reports a stale merged file.
"""Merge the ontology sources into one Turtle file.

Usage:
    build_ontology.py [--schema-dir DIR] [--check]

Sources, in this order: core.ttl, handwritten/*.ttl, generated/*.ttl.
The merged file is written with ttl_writer, so the same statements always
give the same bytes. Each source's owl:Ontology header (and owl:imports)
describes that one file and is left out of the union.

The build fails when a source does not parse, contains a blank node, uses a
namespace without a known prefix, or uses a literal other than a plain
string, an integer or a boolean.
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, XSD

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ttl_writer  # noqa: E402  pylint: disable=wrong-import-position

SCHEMA_REL = "docs/ontology/schema"
MERGED_FILE = "merged/ovnk-merged.ttl"
GENERATOR = "docs/ontology/scripts/build_ontology.py"

KNOWN_PREFIXES = {
    "ovnk": ttl_writer.OVNK,
    "ctrl": ttl_writer.CTRL,
    "crd": ttl_writer.CRD,
    "ovn": ttl_writer.OVN,
    "flow": ttl_writer.FLOW,
    "owl": ttl_writer.OWL,
    "rdfs": ttl_writer.RDFS,
    "rdf": str(RDF),
    "xsd": str(XSD),
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "dcterms": "http://purl.org/dc/terms/",
}
_INTEGER_TYPES = {XSD.integer, XSD.int, XSD.long, XSD.nonNegativeInteger, XSD.positiveInteger}


class BuildError(Exception):
    """A source file cannot be merged."""


def sources(schema_dir: Path) -> List[Path]:
    """Return the source files in merge order."""
    core = schema_dir / "core.ttl"
    if not core.is_file():
        raise BuildError(f"{core}: missing")
    return ([core]
            + sorted((schema_dir / "handwritten").glob("*.ttl"))
            + sorted((schema_dir / "generated").glob("*.ttl")))


def parse(path: Path) -> Graph:
    """Parse one Turtle file, turning any parser error into a BuildError."""
    try:
        return Graph().parse(path, format="turtle")
    except Exception as err:  # noqa: BLE001  rdflib raises several unrelated types
        raise BuildError(f"{path}: does not parse: {err}") from err


def _qname(term: URIRef, where: Path) -> str:
    text = str(term)
    best: Tuple[int, str] = (0, "")
    for prefix, namespace in KNOWN_PREFIXES.items():
        if text.startswith(namespace) and len(namespace) > best[0]:
            best = (len(namespace), prefix)
    if not best[1]:
        raise BuildError(f"{where}: no known prefix for <{text}>")
    try:
        return ttl_writer.qname(best[1], text[best[0]:])
    except ttl_writer.TurtleError as err:
        raise BuildError(f"{where}: {err}") from err


def _object(term, where: Path) -> str:
    if isinstance(term, URIRef):
        return _qname(term, where)
    if isinstance(term, Literal):
        if term.language:
            raise BuildError(f"{where}: language-tagged literal {term!r}; use a plain string")
        if term.datatype is None or term.datatype == XSD.string:
            return ttl_writer.literal(str(term))
        if term.datatype == XSD.boolean:
            return ttl_writer.literal(bool(term.toPython()))
        if term.datatype in _INTEGER_TYPES:
            return ttl_writer.literal(int(term.toPython()))
        raise BuildError(f"{where}: literal {str(term)!r} has datatype <{term.datatype}>; "
                         "use a plain string, an integer or a boolean")
    raise BuildError(f"{where}: blank node in object position")


def statements(graph: Graph, where: Path) -> Iterable[Tuple[str, List[Tuple[str, str]]]]:
    """Yield (subject, pairs) for every statement of one source graph."""
    headers: Set = set(graph.subjects(RDF.type, OWL.Ontology))
    for subject, predicate, obj in graph:
        if isinstance(subject, BNode) or isinstance(obj, BNode):
            raise BuildError(f"{where}: blank nodes are not allowed ({predicate})")
        if subject in headers or predicate == OWL.imports:
            continue
        pred = "a" if predicate == RDF.type else _qname(predicate, where)
        yield _qname(subject, where), [(pred, _object(obj, where))]


def _used_prefixes(subjects: List[Tuple[str, List[Tuple[str, str]]]]) -> Dict[str, str]:
    used = set()
    for subject, pairs in subjects:
        for term in [subject] + [part for pair in pairs for part in pair]:
            if term != "a" and not term.startswith('"') and ":" in term:
                used.add(term.split(":", 1)[0])
    return {prefix: KNOWN_PREFIXES[prefix] for prefix in used if prefix in KNOWN_PREFIXES}


def build(schema_dir: Path) -> str:
    """Return the text of the merged ontology."""
    files = sources(schema_dir)
    subjects: List[Tuple[str, List[Tuple[str, str]]]] = []
    for path in files:
        subjects.extend(statements(parse(path), path))
    inputs = [f"{SCHEMA_REL}/{path.relative_to(schema_dir).as_posix()}" for path in files]
    return ttl_writer.render(_used_prefixes(subjects), subjects, generator=GENERATOR, inputs=inputs)


def main(argv: Optional[Sequence[str]] = None) -> int:
    default_schema = Path(__file__).resolve().parents[1] / "schema"
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--schema-dir", type=Path, default=default_schema,
                        help="schema directory holding core.ttl, handwritten/ and generated/ (default: %(default)s)")
    parser.add_argument("--check", action="store_true",
                        help="do not write; exit 1 if the merged file differs from a fresh build")
    args = parser.parse_args(argv)
    try:
        text = build(args.schema_dir)
    except (BuildError, ttl_writer.TurtleError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    return ttl_writer.write_or_check({args.schema_dir / MERGED_FILE: text}, args.check)


if __name__ == "__main__":
    sys.exit(main())
