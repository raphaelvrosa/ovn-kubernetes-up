#!/usr/bin/env python3
# ABOUT: Generates docs/ontology/schema/generated/crds.ttl, one ovnk:CRD individual per k8s.ovn.org CRD.
# ABOUT: Reads the CRD manifests under helm/ovn-kubernetes/crds and the Go API packages under go-controller/pkg/crd.
"""Build the CRD part of the ontology from the code.

Usage:
    generate_crds.py [--repo-root DIR] [--output-dir DIR] [--check]

Every fact comes from one of these inputs:
- helm/ovn-kubernetes/crds/*.yaml: kind, group, plural, scope, versions and
  the OpenAPI schema the field paths are read from.
- go-controller/pkg/crd/<name>/<version>/*.go: the package that declares
  `type <Kind> struct` gives the Go package of the kind.
- go-controller/go.mod: the module path the Go import path starts with.
- docs/api-reference/crds/<kind in lower case>.md: linked when it exists.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ttl_writer  # noqa: E402  pylint: disable=wrong-import-position

API_GROUP = "k8s.ovn.org"
CRD_MANIFEST_DIR = "helm/ovn-kubernetes/crds"
GO_MODULE_DIR = "go-controller"
GO_API_DIR = "go-controller/pkg/crd"
DOC_PAGE_DIR = "docs/api-reference/crds"
OUTPUT_DIR = "docs/ontology/schema/generated"
OUTPUT_FILE = "crds.ttl"
GENERATOR = "docs/ontology/scripts/generate_crds.py"
# Field paths are recorded this many levels below spec and status.
FIELD_DEPTH = 2
FIELD_ROOTS = ("spec", "status")

PREFIXES = {
    "crd": ttl_writer.CRD,
    "ovnk": ttl_writer.OVNK,
    "rdfs": ttl_writer.RDFS,
}

Subject = Tuple[str, List[Tuple[str, str]]]


class GeneratorError(Exception):
    """The inputs do not have the shape the generator relies on."""


def read_go_module(repo_root: Path) -> str:
    """Return the module path declared in go-controller/go.mod."""
    go_mod = repo_root / GO_MODULE_DIR / "go.mod"
    match = re.search(r"^module\s+(\S+)$", go_mod.read_text(encoding="utf-8"), re.MULTILINE)
    if not match:
        raise GeneratorError(f"{go_mod}: no module line")
    return match.group(1)


def load_crds(repo_root: Path) -> Tuple[List[Dict], List[str]]:
    """Return the k8s.ovn.org CRD documents and a note per document left out."""
    crds: List[Dict] = []
    excluded: List[str] = []
    manifest_dir = repo_root / CRD_MANIFEST_DIR
    for path in sorted(manifest_dir.glob("*.yaml")):
        with path.open(encoding="utf-8") as handle:
            documents = list(yaml.safe_load_all(handle))
        for document in documents:
            if not isinstance(document, dict) or document.get("kind") != "CustomResourceDefinition":
                excluded.append(f"{path.name}: not a CustomResourceDefinition")
                continue
            group = document.get("spec", {}).get("group")
            if group != API_GROUP:
                excluded.append(f"{path.name}: group {group} is not {API_GROUP}")
                continue
            crds.append(document)
    if not crds:
        raise GeneratorError(f"{manifest_dir}: no {API_GROUP} CustomResourceDefinition found")
    return crds, excluded


def field_paths(schema: Dict) -> List[str]:
    """Return the dotted field paths FIELD_DEPTH levels below spec and status."""
    paths: List[str] = []

    def walk(node: Dict, prefix: str, level: int) -> None:
        # Reason: a list of objects keeps its fields under "items"; the path
        # names the field itself, so the list level adds no path segment.
        while node.get("type") == "array" and isinstance(node.get("items"), dict):
            node = node["items"]
        for name, child in (node.get("properties") or {}).items():
            path = f"{prefix}.{name}"
            paths.append(path)
            if level < FIELD_DEPTH:
                walk(child, path, level + 1)

    properties = schema.get("properties") or {}
    for root in FIELD_ROOTS:
        if root in properties:
            walk(properties[root], root, 1)
    return sorted(paths)


def find_go_package(repo_root: Path, kind: str, version: str) -> str:
    """Return the repo-relative directory whose Go files declare `type <kind> struct`."""
    pattern = re.compile(rf"^type {re.escape(kind)} struct\b", re.MULTILINE)
    found = set()
    for path in sorted((repo_root / GO_API_DIR).glob(f"*/{version}/*.go")):
        if path.name.startswith("zz_generated") or path.name.endswith("_test.go"):
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            found.add(path.parent.relative_to(repo_root).as_posix())
    if len(found) != 1:
        where = ", ".join(sorted(found)) or "no package"
        raise GeneratorError(
            f"{kind} {version}: expected exactly one Go API package under {GO_API_DIR}, found {where}")
    return found.pop()


def describe_crd(repo_root: Path, module: str, document: Dict) -> Subject:
    """Return the subject and statements for one CRD document."""
    spec = document["spec"]
    kind = spec["names"]["kind"]
    versions = spec.get("versions") or []
    served = [entry for entry in versions if entry.get("served")]
    storage = [entry for entry in versions if entry.get("storage")]
    if not served or len(storage) != 1:
        raise GeneratorError(f"{kind}: needs at least one served version and exactly one storage version")

    ovnk = lambda name: ttl_writer.qname("ovnk", name)  # noqa: E731
    pairs: List[Tuple[str, str]] = [
        ("a", ovnk("CRD")),
        ("rdfs:label", ttl_writer.literal(kind)),
        (ovnk("kind"), ttl_writer.literal(kind)),
        (ovnk("apiGroup"), ttl_writer.literal(spec["group"])),
        (ovnk("scope"), ttl_writer.literal(spec["scope"])),
        (ovnk("plural"), ttl_writer.literal(spec["names"]["plural"])),
    ]
    for entry in served:
        version = entry["name"]
        package_dir = find_go_package(repo_root, kind, version)
        # Reason: the module is rooted at go-controller, so that directory
        # is replaced by the module path to form the import path.
        import_path = module + package_dir[len(GO_MODULE_DIR):]
        pairs.append((ovnk("apiVersion"), ttl_writer.literal(version)))
        pairs.append((ovnk("goPackage"), ttl_writer.literal(import_path)))

    schema = (storage[0].get("schema") or {}).get("openAPIV3Schema") or {}
    for path in field_paths(schema):
        pairs.append((ovnk("hasField"), ttl_writer.literal(path)))

    page = f"{DOC_PAGE_DIR}/{kind.lower()}.md"
    if (repo_root / page).is_file():
        pairs.append((ovnk("hasDocumentation"), ttl_writer.literal(page)))
    return ttl_writer.qname("crd", kind), pairs


def generate(repo_root: Path) -> Tuple[str, List[str]]:
    """Return the text of crds.ttl and the notes about excluded documents."""
    module = read_go_module(repo_root)
    crds, excluded = load_crds(repo_root)
    subjects: List[Subject] = []
    seen: Dict[str, str] = {}
    for document in crds:
        subject, pairs = describe_crd(repo_root, module, document)
        plural = document["spec"]["names"]["plural"]
        if subject in seen:
            raise GeneratorError(f"kind of {plural} is also the kind of {seen[subject]}")
        seen[subject] = plural
        subjects.append((subject, pairs))
    text = ttl_writer.render(
        PREFIXES, subjects, generator=GENERATOR,
        inputs=[f"{CRD_MANIFEST_DIR}/*.yaml (group {API_GROUP})",
                f"{GO_API_DIR}/<name>/<version>/*.go",
                f"{GO_MODULE_DIR}/go.mod",
                f"{DOC_PAGE_DIR}/*.md"])
    return text, excluded


def main(argv: Optional[Sequence[str]] = None) -> int:
    default_root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo-root", type=Path, default=default_root,
                        help="repository root (default: derived from the script location)")
    parser.add_argument("--output-dir", type=Path, default=None,
                        help=f"directory for {OUTPUT_FILE} (default: <repo-root>/{OUTPUT_DIR})")
    parser.add_argument("--check", action="store_true",
                        help="do not write; exit 1 if the file on disk differs from the generated text")
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    output_dir = args.output_dir or repo_root / OUTPUT_DIR
    try:
        text, excluded = generate(repo_root)
    except (GeneratorError, ttl_writer.TurtleError, OSError, yaml.YAMLError, KeyError) as err:
        print(f"error: {err!r}" if isinstance(err, KeyError) else f"error: {err}", file=sys.stderr)
        return 2
    for note in excluded:
        print(f"excluded {note}")
    return ttl_writer.write_or_check({output_dir / OUTPUT_FILE: text}, args.check)


if __name__ == "__main__":
    sys.exit(main())
