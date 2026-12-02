#!/usr/bin/env python3
# ABOUT: Checks docs/controllers/controllers.yaml against the Go code and renders the controller index tables.
# ABOUT: Fails when a controller type in the code is unaccounted for or a registry entry points at nothing.
"""
Controller Index Generator for OVN-Kubernetes documentation

Reads docs/controllers/controllers.yaml and:
  1. checks that every entry's source file defines its symbol and its page exists;
  2. finds every controller type in the code and checks the registry accounts
     for it, as a documented controller or as one listed without a page;
  3. checks that every page under docs/controllers/ is in the registry;
  4. renders the tables between the controller-index markers in
     docs/controllers/index.md.

Usage:
    ./generate-controller-index.py            # check and rewrite index.md
    ./generate-controller-index.py --check    # check only; exit 1 if anything is off
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CONTROLLERS_DIR = REPO_ROOT / 'docs' / 'controllers'
REGISTRY = CONTROLLERS_DIR / 'controllers.yaml'
INDEX = CONTROLLERS_DIR / 'index.md'
START = '<!-- controller-index:start -->'
END = '<!-- controller-index:end -->'

# A struct type whose name says it is a controller.
CONTROLLER_TYPE = re.compile(r'^type\s+([A-Za-z0-9_]*[cC]ontroller[A-Za-z0-9_]*)\s+struct\b', re.MULTILINE)
SKIP_PARTS = ('vendor', 'mocks', 'testing')
PAGES_OUTSIDE_REGISTRY = {'index.md', 'CROSS_REFERENCE_MATRIX.md'}
KINDS = ('reconciler', 'helper', 'wiring', 'client', 'database-model')
PROCESSES = ('cluster-manager', 'zone', 'node', 'identity')

TIERS = [
    ('cluster-manager', 'Cluster-Level Controllers (ovnkube-cluster-manager)',
     'Run once per cluster in the `ovnkube-cluster-manager` container of the '
     '`ovnkube-control-plane` pod, behind leader election.'),
    ('zone', 'Zone-Level Controllers (ovnkube-controller)',
     'Run once per zone in the `ovnkube-controller` container. In the default '
     'deployment a zone is one node and the container is part of the `ovnkube-node` pod.'),
    ('node', 'Node-Level Controllers (ovnkube-node)',
     'Run on every node and program the host: interfaces, routes, nftables and Open vSwitch.'),
    ('network-manager', 'Network Manager (shared infrastructure)',
     'The `go-controller/pkg/networkmanager` package runs inside the cluster manager, '
     'the zone controller and the node process.'),
]


def discover_controller_types() -> Set[Tuple[str, str]]:
    """Return (file, type) for every controller struct in the project's own Go code."""
    out = subprocess.run(['git', 'ls-files', 'go-controller'], cwd=REPO_ROOT, check=True,
                         capture_output=True, text=True).stdout
    found: Set[Tuple[str, str]] = set()
    for path in out.splitlines():
        if not path.endswith('.go') or path.endswith('_test.go'):
            continue
        if any(part in SKIP_PARTS for part in path.split('/')) or 'fake' in path.rsplit('/', 1)[-1]:
            continue
        text = (REPO_ROOT / path).read_text(encoding='utf-8', errors='replace')
        for name in CONTROLLER_TYPE.findall(text):
            found.add((path, name))
    return found


def defines(source: str, symbol: str) -> bool:
    """True if the Go file defines symbol as a type, function or method."""
    path = REPO_ROOT / source
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8', errors='replace')
    name = re.escape(symbol)
    return bool(re.search(rf'^type\s+{name}\b', text, re.MULTILINE)
                or re.search(rf'^func\s+(?:\([^)]*\)\s*)?{name}\s*[\[(]', text, re.MULTILINE))


def anchors(entry: Dict) -> List[Tuple[str, str]]:
    pairs = [(entry['source'], entry['symbol'])]
    pairs.extend((extra['source'], extra['symbol']) for extra in entry.get('also', []))
    return pairs


def check_runs_in(name: str, runs_in) -> List[str]:
    """Return the problems with one entry's runs_in list."""
    if not isinstance(runs_in, list) or not runs_in:
        return [f"{name}: runs_in must be a non-empty list"]
    problems = [f"{name}: runs_in value {process!r} is not one of {', '.join(PROCESSES)}"
                for process in runs_in if process not in PROCESSES]
    if len(set(runs_in)) != len(runs_in):
        problems.append(f"{name}: runs_in lists a process more than once")
    return problems


def validate(registry: Dict) -> List[str]:
    problems: List[str] = []
    accounted: Set[Tuple[str, str]] = set()
    pages: Set[str] = set()

    for entry in registry.get('controllers', []):
        page = entry['page']
        if page in pages:
            problems.append(f"{page}: listed more than once")
        pages.add(page)
        if not (CONTROLLERS_DIR / page).is_file():
            problems.append(f"{entry['name']}: page does not exist: docs/controllers/{page}")
        if entry['tier'] not in {tier for tier, _, _ in TIERS}:
            problems.append(f"{entry['name']}: unknown tier {entry['tier']}")
        if 'runs_in' in entry:
            problems += check_runs_in(entry['name'], entry['runs_in'])
        for test in entry.get('tests', []):
            if not (REPO_ROOT / test).is_file():
                problems.append(f"{entry['name']}: test file does not exist: {test}")
        for source, symbol in anchors(entry):
            if not defines(source, symbol):
                problems.append(f"{entry['name']}: {source} does not define {symbol}")
            accounted.add((source, symbol))

    for entry in registry.get('not_documented', []):
        if not defines(entry['source'], entry['symbol']):
            problems.append(f"not_documented: {entry['source']} does not define {entry['symbol']}")
        if entry.get('kind') not in KINDS:
            problems.append(f"not_documented: {entry['symbol']} in {entry['source']}: kind must be one of {', '.join(KINDS)}")
        if entry.get('kind') in ('reconciler', 'helper'):
            # Reason: the ontology models these and needs the process they run in.
            problems += check_runs_in(f"not_documented: {entry['symbol']} in {entry['source']}",
                                      entry.get('runs_in'))
        accounted.add((entry['source'], entry['symbol']))

    for source, symbol in sorted(discover_controller_types() - accounted):
        problems.append(f"controller type not in the registry: {symbol} in {source}")

    on_disk = {str(p.relative_to(CONTROLLERS_DIR)) for p in CONTROLLERS_DIR.rglob('*.md')}
    for page in sorted(on_disk - pages - PAGES_OUTSIDE_REGISTRY):
        problems.append(f"page not in the registry: docs/controllers/{page}")
    return problems


def render(registry: Dict) -> str:
    entries = registry.get('controllers', [])
    lines = [START,
             '<!-- Generated by docs/scripts/generate-controller-index.py from controllers.yaml. '
             'Do not edit by hand. -->', '',
             f"**Pages in this section**: {len(entries)}", '']
    for tier, title, blurb in TIERS:
        rows = [e for e in entries if e['tier'] == tier]
        lines += [f"## {title}", '', blurb, '',
                  '| Controller | Purpose | Code |', '|---|---|---|']
        for e in rows:
            lines.append(f"| [{e['name']}]({e['page']}) | {e['purpose']} | `{e['source']}` |")
        lines.append('')
    lines += ['## Controllers without a page', '',
              'Controller types that exist in the code and have no page of their own.', '',
              '| Type | Kind | Code | Why |', '|---|---|---|---|']
    for e in registry.get('not_documented', []):
        lines.append(f"| `{e['symbol']}` | {e['kind']} | `{e['source']}` | {e['reason']} |")
    lines += ['', END]
    return '\n'.join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true',
                        help='Do not write; exit 1 if the registry or the index is out of date')
    args = parser.parse_args()

    registry = yaml.safe_load(REGISTRY.read_text(encoding='utf-8'))
    problems = validate(registry)
    for problem in problems:
        print(f"ERROR: {problem}")

    text = INDEX.read_text(encoding='utf-8')
    if START not in text or END not in text:
        print(f"ERROR: {INDEX.relative_to(REPO_ROOT)} lacks the {START} / {END} markers")
        return 1
    before, rest = text.split(START, 1)
    _, after = rest.split(END, 1)
    updated = before + render(registry) + after

    stale = updated != text
    if args.check:
        if stale:
            print("ERROR: docs/controllers/index.md is out of date; run generate-controller-index.py")
    elif stale and not problems:
        INDEX.write_text(updated, encoding='utf-8')
        print("Updated docs/controllers/index.md")

    documented = len(registry.get('controllers', []))
    print(f"{documented} documented controllers, "
          f"{len(registry.get('not_documented', []))} listed without a page, {len(problems)} problems.")
    return 1 if problems or (args.check and stale) else 0


if __name__ == '__main__':
    sys.exit(main())
