#!/usr/bin/env python3
# ABOUT: Runs SPARQL queries, named examples or ad hoc, against the merged OVN-Kubernetes ontology.
# ABOUT: Prints the results as a text table, JSON, CSV or Markdown.
"""Query docs/ontology/schema/merged/ovnk-merged.ttl with SPARQL.

Usage:
    query_ontology.py --list
    query_ontology.py --example controllers [--format json]
    query_ontology.py --query "SELECT ?s WHERE { ?s a ovnk:CRD }"

Ad hoc queries get the ovnk:, ctrl:, crd:, ovn:, flow: and rdfs: prefixes
from ontology_queries.PREFIXES.
"""

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from rdflib import Graph

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ontology_queries import EXAMPLES, PREFIXES  # noqa: E402  pylint: disable=wrong-import-position

DEFAULT_ONTOLOGY = Path(__file__).resolve().parents[1] / "schema" / "merged" / "ovnk-merged.ttl"
FORMATS = ("table", "json", "csv", "markdown")

Rows = List[Dict[str, str]]


def run_query(graph: Graph, query: str) -> Rows:
    """Run one query, adding the standard prefixes, and return the rows as strings."""
    results = graph.query(PREFIXES + query)
    names = [str(var) for var in results.vars]
    return [{name: "" if row[name] is None else str(row[name]) for name in names} for row in results]


def format_rows(rows: Rows, fmt: str) -> str:
    """Return the rows in one of FORMATS."""
    if fmt == "json":
        return json.dumps(rows, indent=2)
    if not rows:
        return "No results."
    headers = list(rows[0])
    if fmt == "csv":
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=headers, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return out.getvalue().rstrip("\n")
    if fmt == "markdown":
        lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
        lines += ["| " + " | ".join(row[h] for h in headers) + " |" for row in rows]
        return "\n".join(lines)
    widths = {h: max(len(h), *(len(row[h]) for row in rows)) for h in headers}
    lines = ["  ".join(h.ljust(widths[h]) for h in headers),
             "  ".join("-" * widths[h] for h in headers)]
    lines += ["  ".join(row[h].ljust(widths[h]) for h in headers) for row in rows]
    return "\n".join(lines)


def list_examples() -> str:
    """Return the example names grouped by category."""
    lines = []
    for category in sorted({category for category, _, _ in EXAMPLES.values()}):
        lines.append(f"{category}:")
        lines += [f"  {name:28s} {description}"
                  for name, (cat, description, _) in sorted(EXAMPLES.items()) if cat == category]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY,
                        help="Turtle file to query (default: %(default)s)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="list the example queries")
    group.add_argument("--example", choices=sorted(EXAMPLES), help="run a named example query")
    group.add_argument("--query", help="run an ad hoc SPARQL query")
    parser.add_argument("--format", choices=FORMATS, default="table", help="output format")
    args = parser.parse_args(argv)

    if args.list:
        print(list_examples())
        return 0
    if not args.ontology.is_file():
        print(f"error: {args.ontology} does not exist; run make -C docs/ontology ontology", file=sys.stderr)
        return 1
    graph = Graph().parse(args.ontology, format="turtle")
    query = EXAMPLES[args.example][2] if args.example else args.query
    try:
        rows = run_query(graph, query)
    except Exception as err:  # noqa: BLE001  rdflib raises several parser and evaluation errors
        print(f"error: query failed: {err}", file=sys.stderr)
        return 1
    print(format_rows(rows, args.format))
    return 0


if __name__ == "__main__":
    sys.exit(main())
