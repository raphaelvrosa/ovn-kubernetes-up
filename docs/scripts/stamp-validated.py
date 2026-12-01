#!/usr/bin/env python3
# ABOUT: Records on each documentation page the code commit its code references were checked against.
# ABOUT: Only pages that pass validate-code-references.py with no errors are stamped.
"""
Validation Stamp Writer for OVN-Kubernetes documentation

Runs the code reference checks on each page and, for pages with no errors,
writes or refreshes a trailing HTML comment of the form:

    <!-- code-validated: <commit> <date> -->

The stamp lets a later run tell how far the code has moved since a page was
last checked (git log <commit>..HEAD -- go-controller).

Usage:
    ./stamp-validated.py --commit <sha> [file_or_directory ...]
    ./stamp-validated.py --commit <sha> --dry-run docs/controllers
"""

import argparse
import importlib.util
import re
import sys
from datetime import date
from pathlib import Path

STAMP = re.compile(r'\n*<!-- code-validated: [0-9a-f]+ \d{4}-\d{2}-\d{2} -->\n*\Z')


def load_validator_module():
    # Reason: the validator's file name contains hyphens, so it cannot be imported by name.
    path = Path(__file__).resolve().parent / 'validate-code-references.py'
    spec = importlib.util.spec_from_file_location('validate_code_references', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('paths', nargs='+', help='Files or directories to stamp')
    parser.add_argument('--commit', required=True,
                        help='Commit of the code the pages were validated against')
    parser.add_argument('--dry-run', action='store_true',
                        help='Report what would be stamped without writing')
    args = parser.parse_args()

    if not re.fullmatch(r'[0-9a-f]{7,40}', args.commit):
        print(f"Error: not a commit hash: {args.commit}", file=sys.stderr)
        return 2

    module = load_validator_module()
    repo_root = Path(__file__).resolve().parent.parent.parent

    pages = []
    for raw in args.paths:
        path = Path(raw)
        if not path.exists():
            print(f"Error: Path does not exist: {path}", file=sys.stderr)
            return 2
        pages.extend(sorted(path.rglob('*.md')) if path.is_dir() else [path])

    stamp = f"<!-- code-validated: {args.commit} {date.today().isoformat()} -->"
    stamped, skipped = 0, 0
    # One validator is reused so the repository index is built once.
    validator = module.CodeReferenceValidator(
        source_dirs=[repo_root, repo_root / 'go-controller'], repo_root=repo_root)
    for page in pages:
        before = validator.result.error_count()
        validator.validate_file(page)
        if validator.result.error_count() > before:
            print(f"skip   {page} (has code reference errors)")
            skipped += 1
            continue
        if not args.dry_run:
            text = page.read_text(encoding='utf-8')
            page.write_text(STAMP.sub('', text).rstrip('\n') + f"\n\n{stamp}\n", encoding='utf-8')
        stamped += 1

    print(f"{'Would stamp' if args.dry_run else 'Stamped'} {stamped} pages, skipped {skipped}.")
    return 1 if skipped else 0


if __name__ == '__main__':
    sys.exit(main())
