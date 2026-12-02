#!/usr/bin/env python3
# ABOUT: Checks the ontology under docs/ontology/schema: generated and merged files are current, terms are declared,
# ABOUT: references resolve, paths exist, and every Neo4j label and relationship the extractors write is modelled.
"""Local consistency check for the OVN-Kubernetes ontology.

Usage:
    check_ontology.py [--repo-root DIR] [--schema-dir DIR] [--extractor-dir DIR ...]

Exit 1 with one line per problem when any of these holds:
- drift: a generated file differs from a fresh run of generate_crds.py,
  generate_ovn_tables.py or generate_controllers.py, or the merged file
  differs from a fresh run of build_ontology.py;
- parse: a .ttl file under the schema directory does not parse;
- undeclared: an ovnk: term is used but declared (given an rdf:type) neither
  in core.ttl nor in a generated file;
- dangling: a ctrl:, crd:, ovn: or flow: individual is referenced but never
  given an rdf:type;
- label: an ovnk: class or property has no rdfs:label, or no rdfs:comment;
- namespace: a file under the schema directory uses the retired runtime: or
  udn: namespaces;
- path: an ovnk:hasDocumentation, ovnk:hasTrafficFlowDocumentation or
  ovnk:sourceFile value is not an existing repository path;
- extractor: a Neo4j node label or relationship type in the must-gather
  extractor sources is not recorded as ovnk:neo4jLabel or
  ovnk:neo4jRelationship;
- owner-type: an OVN row owner type declared in the Go code has no controller
  with ovnk:writesOwnerType, or a recorded owner type is not in the code.
"""

import argparse
import contextlib
import io
import re
import sys
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_ontology  # noqa: E402  pylint: disable=wrong-import-position
import generate_controllers  # noqa: E402  pylint: disable=wrong-import-position
import generate_crds  # noqa: E402  pylint: disable=wrong-import-position
import generate_ovn_tables  # noqa: E402  pylint: disable=wrong-import-position
import ttl_writer  # noqa: E402  pylint: disable=wrong-import-position

OVNK = ttl_writer.OVNK
INDIVIDUAL_NAMESPACES = {"ctrl": ttl_writer.CTRL, "crd": ttl_writer.CRD,
                         "ovn": ttl_writer.OVN, "flow": ttl_writer.FLOW}
RETIRED_NAMESPACES = ("http://ovn-kubernetes.io/runtime", "http://ovn-kubernetes.io/ontology/udn")
PATH_PROPERTIES = ("hasDocumentation", "hasTrafficFlowDocumentation", "sourceFile")
TERM_TYPES = (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty, RDF.Property)
EXTRACTOR_DIRS = ("docs/ontology/runtime-kg/extractors", "docs/ontology/runtime-kg/loader")
EXTRACTOR_SUFFIXES = (".py", ".cql", ".cypher")
# Owner types of OVN rows (k8s.ovn.org/owner-type), declared as ownerType constants.
OWNER_TYPES_FILE = "go-controller/pkg/libovsdb/ops/db_object_types.go"
_OWNER_TYPE_RE = re.compile(r'ownerType\s*=\s*"([^"]+)"')
# Declared but never written: the comment on the constant says it is kept to sync old rows.
SYNC_ONLY_OWNER_TYPES = {"NetworkPolicyPortIndexOwnerType"}
GENERATORS: Tuple[Tuple[str, Callable[[Sequence[str]], int]], ...] = (
    ("generate_crds.py", generate_crds.main),
    ("generate_ovn_tables.py", generate_ovn_tables.main),
    ("generate_controllers.py", generate_controllers.main),
)

# Cypher node pattern "(var:Label" and relationship pattern "-[var:TYPE"; a
# relationship always follows a dash, which keeps Python slices out.
_LABEL_RE = re.compile(r"\((?:[a-z_][A-Za-z0-9_]*)?:([A-Z][A-Za-z0-9_]*)")
_REL_RE = re.compile(r"-\[(?:[a-z_][A-Za-z0-9_]*)?:([A-Z][A-Z0-9_]*)")

Graphs = Dict[Path, Graph]


def _short(term: URIRef) -> str:
    text = str(term)
    for prefix, namespace in list(INDIVIDUAL_NAMESPACES.items()) + [("ovnk", OVNK)]:
        if text.startswith(namespace):
            return f"{prefix}:{text[len(namespace):]}"
    return f"<{text}>"


def _run_quietly(func: Callable[[Sequence[str]], int], args: Sequence[str]) -> Tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = func(args)
    return code, out.getvalue()


def check_drift(repo_root: Path, schema_dir: Path) -> List[str]:
    """Run every generator and the build with --check and report the stale ones."""
    problems = []
    runs = [(name, func, ["--repo-root", str(repo_root), "--output-dir",
                          str(schema_dir / "generated"), "--check"]) for name, func in GENERATORS]
    runs.append(("build_ontology.py", build_ontology.main, ["--schema-dir", str(schema_dir), "--check"]))
    for name, func, args in runs:
        code, output = _run_quietly(func, args)
        if code != 0:
            details = "; ".join(line.strip() for line in output.splitlines()
                                if line.startswith(("DRIFT", "error"))) or output.strip()
            problems.append(f"drift: {name} --check exited {code}: {details}")
    return problems


def schema_files(schema_dir: Path) -> List[Path]:
    """Return every Turtle file under the schema directory."""
    return sorted(schema_dir.rglob("*.ttl"))


def parse_all(schema_dir: Path) -> Tuple[Graphs, List[str]]:
    """Parse every source file (not the merged file) and report the ones that fail."""
    graphs: Graphs = {}
    problems = []
    for path in schema_files(schema_dir):
        try:
            graph = Graph().parse(path, format="turtle")
        except Exception as err:  # noqa: BLE001  rdflib raises several unrelated types
            problems.append(f"parse: {path.relative_to(schema_dir)}: {str(err).splitlines()[0]}")
            continue
        if path.parent.name != "merged":
            graphs[path] = graph
    return graphs, problems


def _declaring_files(schema_dir: Path, graphs: Graphs) -> List[Path]:
    return [path for path in graphs
            if path == schema_dir / "core.ttl" or path.parent == schema_dir / "generated"]


def _terms(graph: Graph) -> Iterable[URIRef]:
    for triple in graph:
        for term in triple:
            if isinstance(term, URIRef):
                yield term


def check_undeclared(schema_dir: Path, graphs: Graphs) -> List[str]:
    """Report ovnk: terms used anywhere but declared neither in core.ttl nor in a generated file."""
    declared: Set[URIRef] = set()
    for path in _declaring_files(schema_dir, graphs):
        declared.update(s for s in graphs[path].subjects(RDF.type, None) if str(s).startswith(OVNK))
    users: Dict[URIRef, Set[str]] = {}
    for path, graph in graphs.items():
        for term in _terms(graph):
            if str(term).startswith(OVNK) and term not in declared:
                users.setdefault(term, set()).add(path.relative_to(schema_dir).as_posix())
    return [f"undeclared: {_short(term)} used in {', '.join(sorted(files))}"
            for term, files in sorted(users.items())]


def _union(graphs: Graphs) -> Graph:
    union = Graph()
    for graph in graphs.values():
        union += graph
    return union


def check_dangling(schema_dir: Path, graphs: Graphs) -> List[str]:
    """Report ctrl:/crd:/ovn:/flow: individuals that are referenced but never typed."""
    defined = set(_union(graphs).subjects(RDF.type, None))
    users: Dict[URIRef, Set[str]] = {}
    for path, graph in graphs.items():
        for term in _terms(graph):
            if term not in defined and any(str(term).startswith(ns) for ns in INDIVIDUAL_NAMESPACES.values()):
                users.setdefault(term, set()).add(path.relative_to(schema_dir).as_posix())
    return [f"dangling: {_short(term)} is referenced in {', '.join(sorted(files))} but not defined"
            for term, files in sorted(users.items())]


def check_labels(graphs: Graphs) -> List[str]:
    """Report ovnk: classes and properties without a label or a comment."""
    union = _union(graphs)
    problems = []
    terms = {s for kind in TERM_TYPES for s in union.subjects(RDF.type, kind) if str(s).startswith(OVNK)}
    for term in sorted(terms):
        if union.value(term, RDFS.label) is None:
            problems.append(f"label: {_short(term)} has no rdfs:label")
        if union.value(term, RDFS.comment) is None:
            problems.append(f"label: {_short(term)} has no rdfs:comment")
    return problems


def check_retired_namespaces(schema_dir: Path) -> List[str]:
    """Report files under the schema directory that mention the runtime: or udn: namespaces."""
    problems = []
    for path in schema_files(schema_dir):
        text = path.read_text(encoding="utf-8", errors="replace")
        for namespace in RETIRED_NAMESPACES:
            if namespace in text:
                problems.append(f"namespace: {path.relative_to(schema_dir)} uses retired namespace {namespace}")
    return problems


def check_paths(repo_root: Path, graphs: Graphs) -> List[str]:
    """Report documentation and source paths that do not exist in the repository."""
    union = _union(graphs)
    problems = []
    for name in PATH_PROPERTIES:
        for subject, value in sorted(union.subject_objects(URIRef(OVNK + name))):
            path = str(value).split("#", 1)[0]
            if "://" in path or path.startswith("/") or not (repo_root / path).exists():
                problems.append(f"path: {_short(subject)} ovnk:{name} {str(value)!r} is not a repository path")
    return problems


def extractor_terms(sources: Iterable[Path]) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """Return {label: files} and {relationship type: files} found in Cypher text."""
    labels: Dict[str, Set[str]] = {}
    relationships: Dict[str, Set[str]] = {}
    for path in sources:
        text = path.read_text(encoding="utf-8", errors="replace")
        for found, pattern in ((labels, _LABEL_RE), (relationships, _REL_RE)):
            for name in pattern.findall(text):
                found.setdefault(name, set()).add(path.name)
    return labels, relationships


def extractor_sources(repo_root: Path, dirs: Sequence[str]) -> List[Path]:
    """Return the extractor source files under the given repository directories."""
    files = []
    for directory in dirs:
        files += [p for p in (repo_root / directory).rglob("*")
                  if p.suffix in EXTRACTOR_SUFFIXES and p.is_file() and "tests" not in p.parts]
    return sorted(files)


def check_extractors(graphs: Graphs, sources: Sequence[Path]) -> List[str]:
    """Report Neo4j labels and relationship types the extractors write but the ontology does not record."""
    union = _union(graphs)
    known_labels = {str(v) for v in union.objects(None, URIRef(OVNK + "neo4jLabel"))}
    known_rels = {str(v) for v in union.objects(None, URIRef(OVNK + "neo4jRelationship"))}
    labels, relationships = extractor_terms(sources)
    problems = [f"extractor: node label {name} (in {', '.join(sorted(files))}) has no class with ovnk:neo4jLabel"
                for name, files in sorted(labels.items()) if name not in known_labels]
    problems += [f"extractor: relationship {name} (in {', '.join(sorted(files))}) has no property "
                 "with ovnk:neo4jRelationship"
                 for name, files in sorted(relationships.items()) if name not in known_rels]
    return problems


def check_owner_types(repo_root: Path, graphs: Graphs) -> List[str]:
    """Report code owner types no controller writes, and recorded owner types the code does not declare."""
    go_file = repo_root / OWNER_TYPES_FILE
    if not go_file.is_file():
        return [f"owner-type: {OWNER_TYPES_FILE} not found"]
    declared = set(_OWNER_TYPE_RE.findall(go_file.read_text(encoding="utf-8")))
    recorded = sorted(_union(graphs).subject_objects(URIRef(OVNK + "writesOwnerType")))
    written = {str(value) for _, value in recorded}
    problems = [f"owner-type: {name} ({OWNER_TYPES_FILE}) has no controller with ovnk:writesOwnerType"
                for name in sorted(declared - SYNC_ONLY_OWNER_TYPES - written)]
    problems += [f"owner-type: {_short(subject)} ovnk:writesOwnerType {str(value)!r} is not an owner type "
                 f"in {OWNER_TYPES_FILE}" for subject, value in recorded if str(value) not in declared]
    return problems


def summary(graphs: Graphs) -> str:
    """Return a one-line count of the main kinds of terms."""
    union = _union(graphs)
    classes = sum(1 for s in union.subjects(RDF.type, OWL.Class) if str(s).startswith(OVNK))
    properties = sum(1 for kind in TERM_TYPES[1:] for s in union.subjects(RDF.type, kind)
                     if str(s).startswith(OVNK))
    controllers = len(set(union.subjects(RDF.type, URIRef(OVNK + "Controller"))))
    crds = len(set(union.subjects(RDF.type, URIRef(OVNK + "CRD"))))
    return (f"{len(union)} triples, {classes} classes, {properties} properties, "
            f"{controllers} controllers, {crds} CRDs")


def run(repo_root: Path, schema_dir: Path, extractor_dirs: Sequence[str]) -> List[str]:
    """Run every check and return the problems found."""
    problems = check_drift(repo_root, schema_dir)
    graphs, parse_problems = parse_all(schema_dir)
    problems += parse_problems
    problems += check_undeclared(schema_dir, graphs)
    problems += check_dangling(schema_dir, graphs)
    problems += check_labels(graphs)
    problems += check_retired_namespaces(schema_dir)
    problems += check_paths(repo_root, graphs)
    problems += check_extractors(graphs, extractor_sources(repo_root, extractor_dirs))
    problems += check_owner_types(repo_root, graphs)
    print(summary(graphs))
    return problems


def main(argv: Optional[Sequence[str]] = None) -> int:
    default_root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo-root", type=Path, default=default_root,
                        help="repository root (default: derived from the script location)")
    parser.add_argument("--schema-dir", type=Path, default=None,
                        help="schema directory (default: <repo-root>/docs/ontology/schema)")
    parser.add_argument("--extractor-dir", action="append", default=None,
                        help="repository-relative directory of extractor sources; repeatable "
                             f"(default: {', '.join(EXTRACTOR_DIRS)})")
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    schema_dir = (args.schema_dir or repo_root / "docs/ontology/schema").resolve()
    problems = run(repo_root, schema_dir, args.extractor_dir or EXTRACTOR_DIRS)
    for problem in problems:
        print(f"ERROR {problem}")
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
