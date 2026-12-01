#!/usr/bin/env python3
"""
Code Reference Validator for OVN-Kubernetes

Validates code references in documentation:
- File path references (e.g., `pkg/controller/foo.go`)
- Line number references (e.g., `foo.go:123`)
- Function/method references
- Code snippet accuracy
- Stale references detection

Usage:
    ./validate-code-references.py [file_or_directory ...]
    ./validate-code-references.py --all                  # Validate all docs
    ./validate-code-references.py --source-dir <path>    # Specify source directory
    ./validate-code-references.py --format json          # Output JSON format

Exit Codes:
    0 - No invalid references
    1 - Invalid references found
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set, Tuple

from code_ref_checks import check_page
from go_symbols import RepoIndex


@dataclass
class ReferenceIssue:
    """Represents a code reference issue"""
    severity: str  # 'error' or 'warning'
    ref_type: str  # 'file-path', 'line-number', 'function', 'code-snippet'
    message: str
    file: str
    line: Optional[int] = None
    reference: Optional[str] = None

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'ref_type': self.ref_type,
            'message': self.message,
            'file': self.file,
            'line': self.line,
            'reference': self.reference
        }


@dataclass
class ValidationResult:
    """Results of validation operation"""
    errors: List[ReferenceIssue] = field(default_factory=list)
    warnings: List[ReferenceIssue] = field(default_factory=list)
    files_checked: int = 0
    references_checked: int = 0
    references_with_issues: int = 0

    def add_error(self, ref_type: str, message: str, file: str,
                  line: Optional[int] = None, reference: Optional[str] = None):
        """Add an error"""
        self.errors.append(ReferenceIssue('error', ref_type, message, file, line, reference))

    def add_warning(self, ref_type: str, message: str, file: str,
                   line: Optional[int] = None, reference: Optional[str] = None):
        """Add a warning"""
        self.warnings.append(ReferenceIssue('warning', ref_type, message, file, line, reference))

    def has_issues(self) -> bool:
        """Check if there are any issues"""
        return len(self.errors) > 0 or len(self.warnings) > 0

    def error_count(self) -> int:
        """Get error count"""
        return len(self.errors)

    def warning_count(self) -> int:
        """Get warning count"""
        return len(self.warnings)


class CodeReferenceValidator:
    """Main code reference validator"""

    # File patterns to ignore
    IGNORE_PATTERNS = {
        'node_modules', '.git', 'site', '__pycache__',
        '.venv', 'docs-venv', 'build', 'dist'
    }

    # Example file patterns to exclude (not real files)
    EXCLUDE_PATTERNS = {
        'pkg/controller/foo.go',  # Example file used in documentation
        'example.go',
        'sample.go',
    }

    # Patterns for extracting code references
    # More specific: require path separator or specific context to avoid false positives
    # Go files are checked by code_ref_checks.check_page, which also reads code blocks and links.
    FILE_PATH_PATTERN = re.compile(r'`([a-zA-Z0-9_-]+/[a-zA-Z0-9_/-]+\.(yaml|json|sh|py))`')
    FILE_LINE_PATTERN = re.compile(r'`([a-zA-Z0-9_-]+/[a-zA-Z0-9_/-]+\.(yaml|json|sh|py)):(\d+)`')
    # Still check single-file .md references for docs (e.g., `STYLE_GUIDE.md`)
    DOC_FILE_PATTERN = re.compile(r'`([A-Z_][A-Z0-9_]*\.md)`')
    FUNCTION_PATTERN = re.compile(r'`([A-Z][a-zA-Z0-9_]*)\(\)`')  # Simplified function detection

    def __init__(self, source_dirs: List[Path], repo_root: Path):
        self.source_dirs = [d.resolve() for d in source_dirs]
        self.repo_index = RepoIndex(repo_root)
        self.result = ValidationResult()
        self.source_files_cache: Set[Path] = set()
        self.build_source_cache()

    def should_ignore(self, path: Path) -> bool:
        """Check if path should be ignored"""
        parts = path.parts
        return any(pattern in parts for pattern in self.IGNORE_PATTERNS)

    def build_source_cache(self) -> None:
        """Build cache of all source files from all source directories"""
        for source_dir in self.source_dirs:
            if not source_dir.exists():
                continue

            # Find all Go, YAML, JSON, shell, Python, and Markdown files
            for ext in ['*.go', '*.yaml', '*.yml', '*.json', '*.sh', '*.py', '*.md']:
                for file_path in source_dir.rglob(ext):
                    if not self.should_ignore(file_path):
                        # Store relative path from source_dir
                        rel_path = file_path.relative_to(source_dir)
                        self.source_files_cache.add(rel_path)

    def validate_file(self, file_path: Path) -> None:
        """Validate all code references in a markdown file"""
        if self.should_ignore(file_path):
            return

        if not file_path.suffix == '.md':
            return

        self.result.files_checked += 1
        file_str = str(file_path)

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                lines = content.splitlines()
        except Exception as e:
            self.result.add_error('file-read', f"Cannot read file: {e}", file_str)
            return

        check_page(self.repo_index, self.result, file_str, lines)

        # Validate references
        in_code_block = False
        for i, line in enumerate(lines, start=1):
            # Track code blocks
            if line.strip().startswith('```'):
                in_code_block = not in_code_block
                continue

            # Skip references inside code blocks (they're examples, not actual refs)
            if in_code_block:
                continue

            self.validate_line_references(file_str, i, line)

    def validate_line_references(self, file: str, line_num: int, line: str) -> None:
        """Validate code references in a single line"""
        # Check file:line references first (more specific)
        for match in self.FILE_LINE_PATTERN.finditer(line):
            file_path = match.group(1)
            line_number = int(match.group(3))
            reference = f"{file_path}:{line_number}"
            self.result.references_checked += 1

            self.validate_file_line_reference(file, line_num, reference, file_path, line_number)

        # Check file path references (source code with path separator)
        for match in self.FILE_PATH_PATTERN.finditer(line):
            file_path = match.group(1)

            # Skip if already checked as file:line reference
            if ':' in file_path:
                continue

            self.result.references_checked += 1
            self.validate_file_path_reference(file, line_num, file_path)

        # Check doc file references (ALL_CAPS.md pattern in docs/)
        for match in self.DOC_FILE_PATTERN.finditer(line):
            file_path = match.group(1)
            self.result.references_checked += 1
            # Prepend docs/ if not already there
            if not file_path.startswith('docs/'):
                file_path = f'docs/{file_path}'
            self.validate_file_path_reference(file, line_num, file_path)

        # Check function references (basic validation)
        for match in self.FUNCTION_PATTERN.finditer(line):
            function_name = match.group(1)
            self.result.references_checked += 1
            # Note: Full function validation would require parsing source code
            # This is a basic check - could be enhanced with AST parsing

    def validate_file_path_reference(self, file: str, line: int, file_path: str) -> None:
        """Validate a file path reference"""
        # Skip example/excluded files
        if file_path in self.EXCLUDE_PATTERNS:
            return

        # Try to find file in source cache
        path_obj = Path(file_path)

        # Reason: the tracked-file index is used instead of the directory walk,
        # which skips real directories such as dist/ and build/.
        found = self.repo_index.has_path(file_path)

        if not found:
            # Try without leading directory components
            for cached_path in self.source_files_cache:
                if cached_path.name == path_obj.name:
                    # Found file with same name but different path
                    self.result.add_warning('file-path',
                                          f"File '{file_path}' not found at exact path, "
                                          f"but exists at '{cached_path}'",
                                          file, line, file_path)
                    return

            # File not found at all
            self.result.add_error('file-path',
                                f"Referenced file not found: {file_path}",
                                file, line, file_path)
            self.result.references_with_issues += 1

    def validate_file_line_reference(self, file: str, line: int, reference: str,
                                     file_path: str, line_number: int) -> None:
        """Validate a file:line reference"""
        # Skip example/excluded files
        if file_path in self.EXCLUDE_PATTERNS:
            return

        # First check if file exists in any source directory
        path_obj = Path(file_path)

        source_file = None
        for source_dir in self.source_dirs:
            for cached_path in self.source_files_cache:
                if cached_path == path_obj or cached_path.name == path_obj.name:
                    potential_file = source_dir / cached_path
                    if potential_file.exists():
                        source_file = potential_file
                        break
            if source_file:
                break

        if not source_file:
            self.result.add_error('file-path',
                                f"Referenced file not found: {file_path}",
                                file, line, reference)
            self.result.references_with_issues += 1
            return

        # Check if line number is valid
        try:
            with open(source_file, 'r', encoding='utf-8') as f:
                source_lines = f.readlines()
        except Exception as e:
            self.result.add_warning('file-read',
                                  f"Cannot read source file to validate line number: {e}",
                                  file, line, reference)
            return

        if line_number > len(source_lines) or line_number < 1:
            self.result.add_error('line-number',
                                f"Line number {line_number} out of range "
                                f"(file has {len(source_lines)} lines)",
                                file, line, reference)
            self.result.references_with_issues += 1

    def validate_directory(self, directory: Path) -> None:
        """Recursively validate all markdown files in directory"""
        for item in directory.rglob('*.md'):
            if item.is_file():
                self.validate_file(item)

    def print_results(self, output_format: str = 'text') -> None:
        """Print validation results"""
        if output_format == 'json':
            self.print_json_results()
        else:
            self.print_text_results()

    def print_text_results(self) -> None:
        """Print results in human-readable format"""
        print(f"\n{'='*80}")
        print("Code Reference Validation Results")
        print(f"{'='*80}\n")

        print(f"Files checked: {self.result.files_checked}")
        print(f"References checked: {self.result.references_checked}")
        print(f"References with issues: {self.result.references_with_issues}")
        print(f"Source files in cache: {len(self.source_files_cache)}")
        print()
        print(f"Errors: {self.result.error_count()}")
        print(f"Warnings: {self.result.warning_count()}")
        print()

        if self.result.errors:
            print(f"{'='*80}")
            print("ERRORS")
            print(f"{'='*80}\n")
            for error in self.result.errors:
                self.print_issue(error)

        if self.result.warnings:
            print(f"{'='*80}")
            print("WARNINGS")
            print(f"{'='*80}\n")
            for warning in self.result.warnings:
                self.print_issue(warning)

        if not self.result.has_issues():
            print("✅ All code references are valid!")

    def print_issue(self, issue: ReferenceIssue) -> None:
        """Print a single issue"""
        location = f"{issue.file}"
        if issue.line:
            location += f":{issue.line}"

        symbol = "❌" if issue.severity == 'error' else "⚠️ "
        print(f"{symbol} {location}")
        print(f"   [{issue.ref_type}] {issue.message}")
        if issue.reference:
            print(f"   Reference: {issue.reference}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_checked': self.result.files_checked,
                'references_checked': self.result.references_checked,
                'references_with_issues': self.result.references_with_issues,
                'source_files_cached': len(self.source_files_cache),
                'error_count': self.result.error_count(),
                'warning_count': self.result.warning_count()
            },
            'errors': [e.to_dict() for e in self.result.errors],
            'warnings': [w.to_dict() for w in self.result.warnings]
        }
        print(json.dumps(output, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description='Validate code references in OVN-Kubernetes documentation',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('paths', nargs='*', default=['docs'],
                       help='Files or directories to validate (default: docs/)')
    parser.add_argument('--all', action='store_true',
                       help='Validate all documentation in docs/')
    parser.add_argument('--source-dir', type=str, action='append', dest='source_dirs',
                       help='Source code directory (can be specified multiple times)')
    parser.add_argument('--format', choices=['text', 'json'], default='text',
                       help='Output format (default: text)')

    args = parser.parse_args()

    # Reason: resolving against the script location lets the validator run from any directory.
    repo_root = Path(__file__).resolve().parent.parent.parent

    validate_paths = [Path('docs')] if args.all else [Path(p) for p in args.paths]
    for validate_path in validate_paths:
        if not validate_path.exists():
            print(f"Error: Path does not exist: {validate_path}", file=sys.stderr)
            sys.exit(1)

    # Determine source directories
    if args.source_dirs:
        source_dirs = [Path(d) for d in args.source_dirs]
    else:
        # Default: search current directory and go-controller if it exists
        source_dirs = [repo_root, repo_root / 'go-controller']

    # Validate source directories exist
    for source_dir in source_dirs:
        if not source_dir.exists():
            print(f"Error: Source directory does not exist: {source_dir}", file=sys.stderr)
            sys.exit(1)

    # Create validator and run
    validator = CodeReferenceValidator(source_dirs=source_dirs, repo_root=repo_root)

    for validate_path in validate_paths:
        if validate_path.is_file():
            validator.validate_file(validate_path)
        else:
            validator.validate_directory(validate_path)

    # Print results
    validator.print_results(args.format)

    # Determine exit code
    if validator.result.error_count() > 0:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == '__main__':
    main()
