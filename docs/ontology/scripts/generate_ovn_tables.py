#!/usr/bin/env python3
# ABOUT: Generates docs/ontology/schema/generated/ovn-nbdb.ttl and ovn-sbdb.ttl, one class per OVN table.
# ABOUT: Reads the libovsdb modelgen output under go-controller/pkg/nbdb and go-controller/pkg/sbdb with regular expressions.
"""Build the OVN database part of the ontology from the code.

Usage:
    generate_ovn_tables.py [--repo-root DIR] [--output-dir DIR] [--check]

Every fact comes from the generated Go models:
- <package>/<table>.go: the `const <Struct>Table = "<Table_Name>"` line, the
  `type <Struct> struct` block and its `ovsdb:"<column>"` field tags.
- <package>/model.go: the database name passed to NewClientDBModel and the
  table-to-struct map, which must agree with the per-table files.
- go-controller/go.mod: the module path the Go import path starts with.

A Southbound struct that has the same name as a Northbound struct gets the
class name prefix "SB" (LoadBalancer -> SBLoadBalancer). Any other clash
between class names stops the generator.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ttl_writer  # noqa: E402  pylint: disable=wrong-import-position

GO_MODULE_DIR = "go-controller"
OUTPUT_DIR = "docs/ontology/schema/generated"
GENERATOR = "docs/ontology/scripts/generate_ovn_tables.py"
SB_PREFIX = "SB"
# Files of a model package that describe the database, not one table.
NON_TABLE_FILES = ("gen.go", "model.go")

PREFIXES = {
    "ovnk": ttl_writer.OVNK,
    "owl": ttl_writer.OWL,
    "rdfs": ttl_writer.RDFS,
}

_TABLE_CONST_RE = re.compile(r'^const (\w+)Table = "([^"]+)"$', re.MULTILINE)
_STRUCT_RE = re.compile(r"^type (\w+) struct \{\n(.*?)^\}", re.MULTILINE | re.DOTALL)
_COLUMN_RE = re.compile(r'`ovsdb:"([^"]+)"')
_DATABASE_RE = re.compile(r'NewClientDBModel\("([^"]+)"')
_MODEL_ENTRY_RE = re.compile(r'^\s*"([^"]+)":\s*&(\w+)\{\},$', re.MULTILINE)


class GeneratorError(Exception):
    """The inputs do not have the shape the generator relies on."""


class Table(NamedTuple):
    struct: str
    name: str
    columns: Tuple[str, ...]


class Database(NamedTuple):
    package_dir: str     # repo-relative directory of the Go package
    parent_class: str    # upper class the table classes are subclasses of
    output_file: str


NORTHBOUND = Database("go-controller/pkg/nbdb", "NBDBResource", "ovn-nbdb.ttl")
SOUTHBOUND = Database("go-controller/pkg/sbdb", "SBDBResource", "ovn-sbdb.ttl")


def read_go_module(repo_root: Path) -> str:
    """Return the module path declared in go-controller/go.mod."""
    go_mod = repo_root / GO_MODULE_DIR / "go.mod"
    match = re.search(r"^module\s+(\S+)$", go_mod.read_text(encoding="utf-8"), re.MULTILINE)
    if not match:
        raise GeneratorError(f"{go_mod}: no module line")
    return match.group(1)


def parse_table_file(path: Path) -> Table:
    """Return the table a modelgen file defines."""
    text = path.read_text(encoding="utf-8")
    constants = _TABLE_CONST_RE.findall(text)
    if len(constants) != 1:
        raise GeneratorError(f"{path}: expected one table name constant, found {len(constants)}")
    struct, table_name = constants[0]
    bodies = [body for name, body in _STRUCT_RE.findall(text) if name == struct]
    if len(bodies) != 1:
        raise GeneratorError(f"{path}: expected one struct named {struct}, found {len(bodies)}")
    columns = _COLUMN_RE.findall(bodies[0])
    if not columns:
        raise GeneratorError(f"{path}: struct {struct} has no ovsdb column tags")
    if len(set(columns)) != len(columns):
        raise GeneratorError(f"{path}: struct {struct} repeats a column tag")
    return Table(struct, table_name, tuple(columns))


def parse_package(package: Path) -> Tuple[str, List[Table]]:
    """Return the database name and the tables of one model package."""
    model_file = package / "model.go"
    model_text = model_file.read_text(encoding="utf-8")
    names = _DATABASE_RE.findall(model_text)
    if len(names) != 1:
        raise GeneratorError(f"{model_file}: expected one NewClientDBModel call, found {len(names)}")

    tables = [parse_table_file(path) for path in sorted(package.glob("*.go"))
              if path.name not in NON_TABLE_FILES and not path.name.endswith("_test.go")]
    if not tables:
        raise GeneratorError(f"{package}: no table files")

    # Reason: model.go lists every table the client registers; a table file
    # that it does not list, or the reverse, means the package is half
    # regenerated and the output would describe a schema that does not exist.
    registered = dict(_MODEL_ENTRY_RE.findall(model_text))
    from_files = {table.name: table.struct for table in tables}
    if len(from_files) != len(tables):
        raise GeneratorError(f"{package}: two files define the same table")
    if registered != from_files:
        differing = sorted(set(registered.items()) ^ set(from_files.items()))
        raise GeneratorError(f"{model_file}: table map disagrees with the table files: {differing}")
    return names[0], tables


def class_names(northbound: Sequence[Table], southbound: Sequence[Table]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Return struct-to-class-name maps for both databases, applying the SB prefix rule."""
    nb_names = {table.struct: table.struct for table in northbound}
    sb_names = {table.struct: (SB_PREFIX + table.struct if table.struct in nb_names else table.struct)
                for table in southbound}
    for names, label in ((nb_names, "Northbound"), (sb_names, "Southbound")):
        if len(set(names.values())) != len(names):
            raise GeneratorError(f"{label} class names are not unique")
    clashes = sorted(set(nb_names.values()) & set(sb_names.values()))
    if clashes:
        raise GeneratorError(f"class name used by both databases after the {SB_PREFIX} prefix: {clashes}")
    # Reason: a prefixed name can still land on another Southbound struct
    # (struct Global in both packages next to Southbound SBGlobal); the
    # uniqueness check above catches it because both map to one class name.
    return nb_names, sb_names


def render_database(database: Database, db_name: str, tables: Sequence[Table],
                    names: Dict[str, str], module: str) -> str:
    """Return the Turtle text for one database."""
    ovnk = lambda name: ttl_writer.qname("ovnk", name)  # noqa: E731
    import_path = module + database.package_dir[len(GO_MODULE_DIR):]
    subjects = []
    for table in tables:
        pairs = [
            ("a", "owl:Class"),
            ("rdfs:subClassOf", ovnk(database.parent_class)),
            ("rdfs:label", ttl_writer.literal(table.name)),
            ("rdfs:comment", ttl_writer.literal(f"A row of the {table.name} table of {db_name}.")),
            (ovnk("ovsdbTable"), ttl_writer.literal(table.name)),
            (ovnk("ovsdbDatabase"), ttl_writer.literal(db_name)),
            (ovnk("goPackage"), ttl_writer.literal(import_path)),
        ]
        pairs += [(ovnk("hasColumn"), ttl_writer.literal(column)) for column in table.columns]
        subjects.append((ovnk(names[table.struct]), pairs))
    return ttl_writer.render(
        PREFIXES, subjects, generator=GENERATOR,
        inputs=[f"{database.package_dir}/*.go (libovsdb modelgen output)",
                f"{GO_MODULE_DIR}/go.mod"])


def generate(repo_root: Path) -> Dict[str, str]:
    """Return {output file name: text} for both databases."""
    module = read_go_module(repo_root)
    nb_name, nb_tables = parse_package(repo_root / NORTHBOUND.package_dir)
    sb_name, sb_tables = parse_package(repo_root / SOUTHBOUND.package_dir)
    nb_classes, sb_classes = class_names(nb_tables, sb_tables)
    return {
        NORTHBOUND.output_file: render_database(NORTHBOUND, nb_name, nb_tables, nb_classes, module),
        SOUTHBOUND.output_file: render_database(SOUTHBOUND, sb_name, sb_tables, sb_classes, module),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    default_root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo-root", type=Path, default=default_root,
                        help="repository root (default: derived from the script location)")
    parser.add_argument("--output-dir", type=Path, default=None,
                        help=f"directory for the two files (default: <repo-root>/{OUTPUT_DIR})")
    parser.add_argument("--check", action="store_true",
                        help="do not write; exit 1 if a file on disk differs from the generated text")
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    output_dir = args.output_dir or repo_root / OUTPUT_DIR
    try:
        texts = generate(repo_root)
    except (GeneratorError, ttl_writer.TurtleError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    return ttl_writer.write_or_check({output_dir / name: text for name, text in texts.items()}, args.check)


if __name__ == "__main__":
    sys.exit(main())
