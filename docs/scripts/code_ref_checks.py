#!/usr/bin/env python3
# ABOUT: Page-level checks that documentation cites Go files, functions and types that exist.
# ABOUT: Called by validate-code-references.py; reads the repository through go_symbols.RepoIndex.

import re
from typing import List

from go_symbols import FUNC_DEF, RepoIndex

# A Go file path with at least one directory, optionally followed by a line reference.
GO_PATH = re.compile(
    r'(?<![A-Za-z0-9_./-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.go)\b'
    r'(?P<line>:\d+(?:-\d+)?|#L\d+(?:-L?\d+)?)?')
# The part of a GitHub URL or Go import path that precedes the in-repository path.
REPO_PREFIX = re.compile(
    r'^(?:https?://)?github\.com/(?:ovn-kubernetes|ovn-org)/ovn-kubernetes/(?:(?:blob|tree)/[^/]+/)?')
OTHER_HOST = re.compile(r'^(?:https?://)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/')
TYPE_LINE = re.compile(r'^type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b')
INLINE_CALL = re.compile(r'`((?:[A-Za-z_][A-Za-z0-9_]*\.)*([A-Za-z_][A-Za-z0-9_]*))\(\)`')

GO_BUILTINS = {
    'append', 'cap', 'clear', 'close', 'complex', 'copy', 'delete', 'imag', 'len', 'make',
    'max', 'min', 'new', 'panic', 'print', 'println', 'real', 'recover', 'main', 'init',
}
GO_FENCES = ('```go', '```golang')
# A make invocation at the start of a command line; captures the words after it.
MAKE_CMD = re.compile(r'^\s*(?:[$#]\s+)?(?:cd\s+\S+\s*&&\s*)?make\s+(.*)$')


def check_page(index: RepoIndex, result, file_str: str, lines: List[str]) -> None:
    """Record an error for every Go path, line reference, function or type that is not real."""
    in_block = False
    in_go_block = False
    for num, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_go_block = not in_block and stripped.lower().startswith(GO_FENCES)
            in_block = not in_block
            continue

        _check_paths(index, result, file_str, num, line)
        if in_go_block:
            _check_definitions(index, result, file_str, num, line)
        elif in_block:
            _check_make_target(index, result, file_str, num, line)
        elif not in_block:
            _check_inline_calls(index, result, file_str, num, line)


def _check_make_target(index: RepoIndex, result, file_str: str, num: int, line: str) -> None:
    """Record an error for a `make <target>` whose target no project Makefile defines."""
    match = MAKE_CMD.match(line)
    if not match:
        return
    words = match.group(1).split('#', 1)[0].split()
    skip_next = False
    for word in words:
        if skip_next:
            skip_next = False
            continue
        if word in ('-C', '-f', '-j'):
            skip_next = word != '-j'
            continue
        if word.startswith('-') or '=' in word or word in ('&&', '||', ';', '|'):
            if word in ('&&', '||', ';', '|'):
                break
            continue
        result.references_checked += 1
        if not index.has_make_target(word):
            result.add_error('make-target', f"No Makefile in the repository defines target '{word}'",
                             file_str, num, line.strip())
            result.references_with_issues += 1
        # Reason: words after the first target are usually quoted variable
        # values split on spaces, so only the first target is checked.
        break


def _check_paths(index: RepoIndex, result, file_str: str, num: int, line: str) -> None:
    for match in GO_PATH.finditer(line):
        raw = match.group(1)
        path = REPO_PREFIX.sub('', raw)
        if path == raw and OTHER_HOST.match(raw):
            continue  # a file in some other project
        path = re.sub(r'^(?:\.\.?/)+', '', path)
        result.references_checked += 1
        if not index.has_path(path):
            result.add_error('file-path', f"Referenced file not found: {path}",
                             file_str, num, raw)
            result.references_with_issues += 1
        elif match.group('line'):
            # Reason: line numbers go stale on the next edit of the source file,
            # so a page must name the function or type it means instead.
            result.add_error('line-number',
                             "Line reference will go stale; cite a function or type name instead",
                             file_str, num, raw + match.group('line'))
            result.references_with_issues += 1


def _check_definitions(index: RepoIndex, result, file_str: str, num: int, line: str) -> None:
    func = FUNC_DEF.match(line)
    if func:
        result.references_checked += 1
        name = func.group(1)
        if name not in GO_BUILTINS and not index.defines_func(name):
            result.add_error('function', f"Function not defined in this repository: {name}",
                             file_str, num, name)
            result.references_with_issues += 1
        return
    typ = TYPE_LINE.match(line)
    if typ:
        result.references_checked += 1
        name = typ.group(1)
        if not index.defines_type(name):
            result.add_error('type', f"Type not defined in this repository: {name}",
                             file_str, num, name)
            result.references_with_issues += 1


def _check_inline_calls(index: RepoIndex, result, file_str: str, num: int, line: str) -> None:
    for match in INLINE_CALL.finditer(line):
        result.references_checked += 1
        name = match.group(2)
        if name in GO_BUILTINS or index.defines_func(name, include_vendor=True):
            continue
        result.add_error('function', f"Function not defined in this repository: {name}",
                         file_str, num, match.group(1) + '()')
        result.references_with_issues += 1
