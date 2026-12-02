#!/usr/bin/env python3
# ABOUT: Renders RDF statements as deterministic Turtle text for the ontology generators.
# ABOUT: Also holds the shared write-or-check step that backs each generator's --check flag.
"""Deterministic Turtle output for the generators under docs/ontology/scripts.

The same statements always produce the same bytes: prefixes, subjects,
predicates and objects are sorted, duplicates are dropped, and the header
carries no timestamp and no commit hash.

API (terms are plain strings holding Turtle syntax):

    qname(prefix, local)   -> "prefix:local"; rejects a local name that is
                              not safe to write without escaping.
    literal(value)         -> a quoted, escaped string literal for str;
                              a bare token for bool and int.
    render(prefixes, subjects, generator, inputs) -> the whole document.
        prefixes   {"ovnk": "http://ovn-kubernetes.io/ontology#", ...}
        subjects   iterable of (subject, [(predicate, object), ...]); a
                   subject may appear more than once, its pairs are merged.
        generator  repo-relative path of the generating script (header).
        inputs     repo-relative paths or globs the output is built from
                   (header).
        Predicate "a" is rdf:type and is written first. Every prefixed name
        must use a prefix from `prefixes`, otherwise TurtleError is raised.
    write_or_check(outputs, check) -> process exit code.
        outputs    {Path: text}. Without check, writes every file. With
                   check, writes nothing, prints a diff summary for each
                   file that differs from its text, and returns 1 if any
                   does.

Example:

    text = render(
        {"ovnk": OVNK, "crd": CRD},
        [(qname("crd", "EgressIP"), [("a", qname("ovnk", "CRD")),
                                     (qname("ovnk", "kind"), literal("EgressIP"))])],
        generator="docs/ontology/scripts/generate_crds.py",
        inputs=["helm/ovn-kubernetes/crds/*.yaml"],
    )
"""

import difflib
import re
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple, Union

OVNK = "http://ovn-kubernetes.io/ontology#"
CTRL = "http://ovn-kubernetes.io/ontology/controller#"
CRD = "http://ovn-kubernetes.io/ontology/crd#"
OVN = "http://ovn-kubernetes.io/ontology/ovn#"
FLOW = "http://ovn-kubernetes.io/ontology/flow#"
OWL = "http://www.w3.org/2002/07/owl#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"

Pair = Tuple[str, str]

_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_LOCAL_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")
_QNAME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):[A-Za-z0-9_][A-Za-z0-9_-]*$")
_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}
# Lines of unified diff shown per differing file before the summary is cut.
_DIFF_LINES = 40


class TurtleError(ValueError):
    """A term or prefix cannot be written as valid Turtle."""


def qname(prefix: str, local: str) -> str:
    """Return the prefixed name prefix:local."""
    if not _PREFIX_RE.match(prefix):
        raise TurtleError(f"invalid prefix: {prefix!r}")
    if not _LOCAL_RE.match(local):
        raise TurtleError(f"invalid local name for prefix {prefix}: {local!r}")
    return f"{prefix}:{local}"


def literal(value: Union[str, bool, int]) -> str:
    """Return the Turtle form of a string, boolean or integer literal."""
    # Reason: bool is a subclass of int, so it has to be tested first.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, str):
        raise TurtleError(f"unsupported literal type: {type(value).__name__}")
    return '"' + "".join(_ESCAPES.get(ch, ch) for ch in value) + '"'


def _is_literal(term: str) -> bool:
    return term.startswith('"') or term in ("true", "false") or re.fullmatch(r"-?\d+", term) is not None


def _check_term(term: str, prefixes: Dict[str, str], allow_literal: bool) -> None:
    if allow_literal and _is_literal(term):
        return
    match = _QNAME_RE.match(term)
    if not match:
        raise TurtleError(f"not a prefixed name or literal: {term!r}")
    if match.group(1) not in prefixes:
        raise TurtleError(f"undeclared prefix in {term!r}")


def _predicate_key(predicate: str) -> Tuple[int, str]:
    return (0, "") if predicate == "a" else (1, predicate)


def render(prefixes: Dict[str, str],
           subjects: Iterable[Tuple[str, Sequence[Pair]]],
           generator: str,
           inputs: Sequence[str]) -> str:
    """Return a Turtle document with a stable header, prefix block and body."""
    for prefix in prefixes:
        if not _PREFIX_RE.match(prefix):
            raise TurtleError(f"invalid prefix: {prefix!r}")

    merged: Dict[str, Dict[str, set]] = {}
    for subject, pairs in subjects:
        _check_term(subject, prefixes, allow_literal=False)
        by_predicate = merged.setdefault(subject, {})
        for predicate, obj in pairs:
            if predicate != "a":
                _check_term(predicate, prefixes, allow_literal=False)
            _check_term(obj, prefixes, allow_literal=True)
            by_predicate.setdefault(predicate, set()).add(obj)

    lines: List[str] = [
        f"# ABOUT: Generated by {generator}. Do not edit.",
        "# ABOUT: Regenerate with that script; inputs:",
    ]
    lines += [f"#   {item}" for item in inputs]
    lines.append("")
    lines += [f"@prefix {prefix}: <{prefixes[prefix]}> ." for prefix in sorted(prefixes)]

    for subject in sorted(merged):
        by_predicate = merged[subject]
        if not by_predicate:
            continue
        lines.append("")
        lines.append(subject)
        predicates = sorted(by_predicate, key=_predicate_key)
        for index, predicate in enumerate(predicates):
            end = " ." if index == len(predicates) - 1 else " ;"
            objects = sorted(by_predicate[predicate])
            if len(objects) == 1:
                lines.append(f"    {predicate} {objects[0]}{end}")
                continue
            lines.append(f"    {predicate}")
            for obj_index, obj in enumerate(objects):
                sep = end if obj_index == len(objects) - 1 else " ,"
                lines.append(f"        {obj}{sep}")
    return "\n".join(lines) + "\n"


def write_or_check(outputs: Dict[Path, str], check: bool) -> int:
    """Write the outputs, or with check report the files that would change."""
    if not check:
        for path in sorted(outputs):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(outputs[path], encoding="utf-8")
            print(f"wrote {path}")
        return 0

    stale = 0
    for path in sorted(outputs):
        expected = outputs[path]
        if not path.is_file():
            print(f"DRIFT {path}: file is missing")
            stale += 1
            continue
        actual = path.read_text(encoding="utf-8")
        if actual == expected:
            continue
        stale += 1
        diff = list(difflib.unified_diff(
            actual.splitlines(), expected.splitlines(),
            fromfile=f"{path} (on disk)", tofile=f"{path} (generated)", lineterm="", n=1))
        added = sum(1 for line in diff[2:] if line.startswith("+"))
        removed = sum(1 for line in diff[2:] if line.startswith("-"))
        print(f"DRIFT {path}: {added} line(s) to add, {removed} line(s) to remove")
        for line in diff[:_DIFF_LINES]:
            print(f"  {line}")
        if len(diff) > _DIFF_LINES:
            print(f"  ... {len(diff) - _DIFF_LINES} more diff line(s)")
    if stale:
        print(f"{stale} generated file(s) out of date; rerun the generator without --check")
        return 1
    print(f"{len(outputs)} generated file(s) up to date")
    return 0
