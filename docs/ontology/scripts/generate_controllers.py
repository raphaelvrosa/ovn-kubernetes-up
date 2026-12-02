#!/usr/bin/env python3
# ABOUT: Generates docs/ontology/schema/generated/controllers.ttl, one ovnk:Controller individual per registry entry.
# ABOUT: Reads docs/controllers/controllers.yaml, the Go files it names and go-controller/go.mod.
"""Build the controller part of the ontology from the controller registry.

Usage:
    generate_controllers.py [--repo-root DIR] [--output-dir DIR] [--check]

Inputs:
- docs/controllers/controllers.yaml: every entry under "controllers" becomes
  ctrl:<page file name without .md>; every "not_documented" entry of kind
  reconciler or helper becomes ctrl:<symbol in kebab-case>, or
  ctrl:<Go package directory> when the symbol is exactly "Controller".
  Any other collision of names is an error. Entries of kind wiring, client
  and database-model are not modelled.
- The processes a controller runs in come from its "runs_in" list, or else
  from its tier (network-manager means cluster-manager, zone and node).
  Modelled "not_documented" entries have no tier and must give "runs_in".
- go-controller/go.mod: the module path the Go import path starts with.
- The Go files themselves: the source must exist, and <source>_test.go next
  to it is recorded as a unit test when it exists.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_crds  # noqa: E402  pylint: disable=wrong-import-position
import ttl_writer  # noqa: E402  pylint: disable=wrong-import-position

REGISTRY = "docs/controllers/controllers.yaml"
PAGE_DIR = "docs/controllers"
GO_MODULE_DIR = "go-controller"
OUTPUT_DIR = "docs/ontology/schema/generated"
OUTPUT_FILE = "controllers.ttl"
GENERATOR = "docs/ontology/scripts/generate_controllers.py"

# Registry process name -> (ovnk:Process individual, per-process Controller subclass).
PROCESSES = {
    "cluster-manager": ("ClusterManager", "ClusterController"),
    "zone": ("OVNKubeController", "ZoneController"),
    "node": ("OVNKubeNode", "NodeController"),
    "identity": ("OVNKubeIdentity", "IdentityController"),
}
TIER_PROCESSES = {
    "cluster-manager": ["cluster-manager"],
    "zone": ["zone"],
    "node": ["node"],
    "network-manager": ["cluster-manager", "zone", "node"],
}
MODELLED_KINDS = ("reconciler", "helper")

PREFIXES = {
    "ctrl": ttl_writer.CTRL,
    "ovnk": ttl_writer.OVNK,
    "rdfs": ttl_writer.RDFS,
}

Pairs = List[Tuple[str, str]]


class GeneratorError(Exception):
    """The registry or the code does not have the shape the generator relies on."""


def kebab(symbol: str) -> str:
    """Return a Go identifier in kebab-case, keeping acronyms together."""
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1-\2", symbol)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", text)
    return text.lower()


def _ovnk(name: str) -> str:
    return ttl_writer.qname("ovnk", name)


def _code_pairs(repo_root: Path, module: str, source: str, symbol: str) -> Pairs:
    """Return the statements that anchor an entry in the Go code."""
    path = repo_root / source
    if not path.is_file():
        raise GeneratorError(f"{source}: source file does not exist")
    package_dir = Path(source).parent.as_posix()
    if not package_dir.startswith(GO_MODULE_DIR + "/"):
        raise GeneratorError(f"{source}: not under {GO_MODULE_DIR}/")
    pairs: Pairs = [
        (_ovnk("sourceFile"), ttl_writer.literal(source)),
        (_ovnk("goSymbol"), ttl_writer.literal(symbol)),
        # Reason: the module is rooted at go-controller, so that directory
        # is replaced by the module path to form the import path.
        (_ovnk("goPackage"), ttl_writer.literal(module + package_dir[len(GO_MODULE_DIR):])),
    ]
    sibling_test = path.with_name(path.stem + "_test.go")
    if sibling_test.is_file():
        pairs.append((_ovnk("hasUnitTest"), ttl_writer.literal(sibling_test.relative_to(repo_root).as_posix())))
    return pairs


def processes_of(entry: Dict) -> List[str]:
    """Return the registry process names an entry runs in."""
    name = entry.get("name", f"{entry.get('symbol')} in {entry.get('source')}")
    if "runs_in" in entry:
        runs_in = entry["runs_in"]
        if not isinstance(runs_in, list) or not runs_in:
            raise GeneratorError(f"{name}: runs_in must be a non-empty list")
        unknown = [value for value in runs_in if value not in PROCESSES]
        if unknown:
            raise GeneratorError(f"{name}: runs_in values {unknown} are not in {sorted(PROCESSES)}")
        return list(runs_in)
    tier = entry.get("tier")
    if tier is None:
        raise GeneratorError(f"{name}: runs_in is required when there is no tier")
    if tier not in TIER_PROCESSES:
        raise GeneratorError(f"{name}: unknown tier {tier!r}")
    return TIER_PROCESSES[tier]


def _process_pairs(entry: Dict) -> Pairs:
    """Return the runsIn statements and per-process Controller subclasses of an entry."""
    pairs: Pairs = []
    for process in processes_of(entry):
        individual, subclass = PROCESSES[process]
        pairs.append(("a", _ovnk(subclass)))
        pairs.append((_ovnk("runsIn"), _ovnk(individual)))
    return pairs


def describe_documented(repo_root: Path, module: str, entry: Dict) -> Pairs:
    """Return the statements for one entry under "controllers"."""
    page = f"{PAGE_DIR}/{entry['page']}"
    if not (repo_root / page).is_file():
        raise GeneratorError(f"{entry['name']}: page does not exist: {page}")
    pairs: Pairs = [
        ("a", _ovnk("Controller")),
        ("rdfs:label", ttl_writer.literal(entry["name"])),
        ("rdfs:comment", ttl_writer.literal(entry["purpose"])),
        (_ovnk("hasDocumentation"), ttl_writer.literal(page)),
    ]
    pairs += _process_pairs(entry)
    pairs += _code_pairs(repo_root, module, entry["source"], entry["symbol"])
    for test in entry.get("tests", []):
        if not (repo_root / test).is_file():
            raise GeneratorError(f"{entry['name']}: test file does not exist: {test}")
        pairs.append((_ovnk("hasUnitTest"), ttl_writer.literal(test)))
    for feature in entry.get("e2e_features", []):
        pairs.append((_ovnk("hasE2EFeature"), ttl_writer.literal(feature)))
    return pairs


def describe_undocumented(repo_root: Path, module: str, entry: Dict) -> Pairs:
    """Return the statements for one modelled entry under "not_documented"."""
    # Reason: several helpers share the symbol Controller, so the label
    # names the Go package as well, as in routemanager.Controller.
    package = Path(entry["source"]).parent.name
    pairs: Pairs = [
        ("a", _ovnk("Controller")),
        ("rdfs:label", ttl_writer.literal(f"{package}.{entry['symbol']}")),
        ("rdfs:comment", ttl_writer.literal(entry["reason"])),
        (_ovnk("controllerKind"), ttl_writer.literal(entry["kind"])),
    ]
    pairs += _process_pairs(entry)
    return pairs + _code_pairs(repo_root, module, entry["source"], entry["symbol"])


def undocumented_slug(entry: Dict) -> str:
    """Return kebab(symbol), or the package directory name when the symbol is just Controller."""
    # Reason: several node helpers are each named Controller in their own
    # package, so the package name is what tells them apart.
    if entry["symbol"] == "Controller":
        return Path(entry["source"]).parent.name
    return kebab(entry["symbol"])


def generate(repo_root: Path) -> str:
    """Return the text of controllers.ttl."""
    module = generate_crds.read_go_module(repo_root)
    registry = yaml.safe_load((repo_root / REGISTRY).read_text(encoding="utf-8")) or {}
    subjects: List[Tuple[str, Pairs]] = []
    taken: Dict[str, str] = {}

    def claim(slug: str, owner: str) -> str:
        if slug in taken:
            raise GeneratorError(f"slug {slug} is produced by both {taken[slug]} and {owner}")
        taken[slug] = owner
        return ttl_writer.qname("ctrl", slug)

    for entry in registry.get("controllers", []):
        subject = claim(Path(entry["page"]).stem, f"page {entry['page']}")
        subjects.append((subject, describe_documented(repo_root, module, entry)))

    modelled = [entry for entry in registry.get("not_documented", []) if entry.get("kind") in MODELLED_KINDS]
    for entry in modelled:
        subject = claim(undocumented_slug(entry), f"{entry['symbol']} in {entry['source']}")
        subjects.append((subject, describe_undocumented(repo_root, module, entry)))

    return ttl_writer.render(
        PREFIXES, subjects, generator=GENERATOR,
        inputs=[REGISTRY, f"{GO_MODULE_DIR}/go.mod", "the Go files and pages the registry names"])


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
        text = generate(repo_root)
    except (GeneratorError, generate_crds.GeneratorError, ttl_writer.TurtleError,
            OSError, yaml.YAMLError, KeyError) as err:
        print(f"error: {err!r}" if isinstance(err, KeyError) else f"error: {err}", file=sys.stderr)
        return 2
    return ttl_writer.write_or_check({output_dir / OUTPUT_FILE: text}, args.check)


if __name__ == "__main__":
    sys.exit(main())
