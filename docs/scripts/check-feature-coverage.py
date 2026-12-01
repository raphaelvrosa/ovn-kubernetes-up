#!/usr/bin/env python3
# ABOUT: Checks that every feature in the AGENTS.md feature table and every CRD kind has a documentation page.
# ABOUT: Reads the mapping in docs/planning/validation/feature-coverage.yaml and fails on any gap.
"""
Feature Coverage Check for OVN-Kubernetes documentation

The feature list comes from the table under "Project Overview" in AGENTS.md
and the CRD kinds from helm/ovn-kubernetes/crds. Each must be mapped, in
docs/planning/validation/feature-coverage.yaml, to at least one page that exists.

Usage:
    ./check-feature-coverage.py
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS = REPO_ROOT / 'docs'
MAPPING = DOCS / 'planning' / 'validation' / 'feature-coverage.yaml'


def agents_features() -> List[str]:
    """Return the first column of the feature table in AGENTS.md."""
    features = []
    in_table = False
    for line in (REPO_ROOT / 'AGENTS.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('| Feature |'):
            in_table = True
            continue
        if in_table:
            if not line.startswith('|'):
                break
            name = line.split('|')[1].strip()
            if name and not set(name) <= set('-: '):
                features.append(name)
    return features


def crd_kinds() -> List[str]:
    kinds = []
    for path in sorted((REPO_ROOT / 'helm' / 'ovn-kubernetes' / 'crds').glob('*.yaml')):
        crd = yaml.safe_load(path.read_text(encoding='utf-8'))
        if isinstance(crd, dict) and crd.get('kind') == 'CustomResourceDefinition':
            kinds.append(crd['spec']['names']['kind'])
    return kinds


def check(section: str, names: List[str], mapping: Dict[str, List[str]]) -> List[str]:
    problems = []
    for name in names:
        pages = mapping.get(name) or []
        if not pages:
            problems.append(f"{section} '{name}' has no page in the mapping")
        for page in pages:
            if not (DOCS / page).is_file():
                problems.append(f"{section} '{name}': page does not exist: docs/{page}")
    for name in sorted(set(mapping) - set(names)):
        problems.append(f"{section} '{name}' is in the mapping but not in the repository")
    return problems


def main() -> int:
    argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    mapping = yaml.safe_load(MAPPING.read_text(encoding='utf-8'))
    features, kinds = agents_features(), crd_kinds()
    if not features:
        print("ERROR: no feature table found in AGENTS.md")
        return 1
    problems = check('feature', features, mapping.get('features', {}))
    problems += check('CRD kind', kinds, mapping.get('crds', {}))
    for problem in problems:
        print(f"ERROR: {problem}")
    print(f"{len(features)} features, {len(kinds)} CRD kinds, {len(problems)} problems.")
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
