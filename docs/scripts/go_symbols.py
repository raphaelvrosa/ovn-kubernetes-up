#!/usr/bin/env python3
# ABOUT: Indexes the repository's files and the Go functions, methods and types they define.
# ABOUT: Used by validate-code-references.py to check that documentation cites real code.

import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set

# Matches "func Name(", "func (r *Recv) Name(" and generic variants.
FUNC_DEF = re.compile(r'^func\s+(?:\([^)]*\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*[\[(]', re.MULTILINE)
# Matches "type Name ..." at top level and inside a "type ( ... )" group.
TYPE_DEF = re.compile(r'^(?:type\s+|\t)([A-Za-z_][A-Za-z0-9_]*)(?:\[[^\]]*\])?\s+'
                      r'(?:struct|interface|func|map|chan|\[|\*|=|[A-Za-z_])', re.MULTILINE)
# Matches a method declared inside an interface body: a tab, a name, an argument list.
INTERFACE_METHOD = re.compile(r'^\t([A-Za-z_][A-Za-z0-9_]*)\(', re.MULTILINE)

# Directories whose Go code is not part of this project and is indexed separately.
VENDOR_PARTS = ('vendor',)


class RepoIndex:
    """Files tracked in the repository and the Go symbols they define."""

    def __init__(self, repo_root: Path):
        self.repo_root = repo_root.resolve()
        self.files: List[str] = self._tracked_files()
        self.file_set: Set[str] = set(self.files)
        self.basenames: Set[str] = {f.rsplit('/', 1)[-1] for f in self.files}
        self._suffixes: Optional[Set[str]] = None
        self._project: Optional[Dict[str, Set[str]]] = None
        self._vendor: Optional[Dict[str, Set[str]]] = None

    def _tracked_files(self) -> List[str]:
        # Reason: git is the source of truth for what exists; build output and
        # virtual environments on disk must not make a stale reference pass.
        out = subprocess.run(['git', 'ls-files'], cwd=self.repo_root, check=True,
                             capture_output=True, text=True).stdout
        return [line for line in out.splitlines() if line]

    def has_path(self, path: str) -> bool:
        """True if path names a tracked file, in full or as a trailing part of one."""
        path = path.strip('/')
        if path in self.file_set:
            return True
        if '/' not in path:
            return path in self.basenames
        if self._suffixes is None:
            self._suffixes = set()
            for f in self.files:
                parts = f.split('/')
                for i in range(1, len(parts) - 1):
                    self._suffixes.add('/'.join(parts[i:]))
        return path in self._suffixes

    def make_targets(self) -> Set[str]:
        """Targets defined by the project's own Makefiles."""
        if getattr(self, '_make_targets', None) is None:
            targets: Set[str] = set()
            for path in self._tracked_files():
                if path.rsplit('/', 1)[-1] != 'Makefile' or '/vendor/' in f"/{path}":
                    continue
                text = (self.repo_root / path).read_text(encoding='utf-8', errors='replace')
                for names in re.findall(r'^([A-Za-z0-9_.%-]+(?:[ \t]+[A-Za-z0-9_.%-]+)*)[ \t]*:(?!=)', text, re.MULTILINE):
                    targets.update(names.split())
            self._make_targets = targets
        return self._make_targets

    def has_make_target(self, name: str) -> bool:
        """True if a Makefile defines the target, directly or through a pattern rule."""
        targets = self.make_targets()
        if name in targets:
            return True
        # Reason: a rule such as "shard-%" defines every target with that prefix and suffix.
        for target in targets:
            if '%' in target:
                prefix, suffix = target.split('%', 1)
                if name.startswith(prefix) and name.endswith(suffix) and len(name) > len(prefix) + len(suffix):
                    return True
        return False

    def has_dir(self, path: str) -> bool:
        """True if path names a directory that holds tracked files."""
        prefix = path.strip('/') + '/'
        return any(f.startswith(prefix) or ('/' + prefix) in ('/' + f) for f in self.files)

    def _index(self, vendor: bool) -> Dict[str, Set[str]]:
        symbols: Dict[str, Set[str]] = {'func': set(), 'type': set()}
        for f in self.files:
            if not f.endswith('.go'):
                continue
            if any(part in VENDOR_PARTS for part in f.split('/')) != vendor:
                continue
            try:
                text = (self.repo_root / f).read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            symbols['func'].update(FUNC_DEF.findall(text))
            symbols['func'].update(INTERFACE_METHOD.findall(text))
            symbols['type'].update(TYPE_DEF.findall(text))
        return symbols

    @property
    def project(self) -> Dict[str, Set[str]]:
        if self._project is None:
            self._project = self._index(vendor=False)
        return self._project

    @property
    def vendor(self) -> Dict[str, Set[str]]:
        if self._vendor is None:
            self._vendor = self._index(vendor=True)
        return self._vendor

    def defines_func(self, name: str, include_vendor: bool = False) -> bool:
        if name in self.project['func']:
            return True
        return include_vendor and name in self.vendor['func']

    def defines_type(self, name: str, include_vendor: bool = False) -> bool:
        if name in self.project['type']:
            return True
        return include_vendor and name in self.vendor['type']
