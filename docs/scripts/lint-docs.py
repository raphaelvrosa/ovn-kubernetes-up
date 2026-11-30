#!/usr/bin/env python3
"""
Documentation Linter for OVN-Kubernetes

Validates markdown documentation for:
- Frontmatter structure and required fields
- Heading hierarchy (no skipped levels)
- Markdown formatting consistency
- Line length limits
- Trailing whitespace
- File naming conventions
- Required sections
- Style guide compliance

Usage:
    ./lint-docs.py [file_or_directory]
    ./lint-docs.py --all           # Lint all documentation
    ./lint-docs.py --strict         # Fail on warnings
    ./lint-docs.py --format json    # Output JSON format

Exit Codes:
    0 - No errors
    1 - Errors found
    2 - Warnings found (only with --strict)
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set
import yaml


@dataclass
class LintIssue:
    """Represents a linting issue"""
    severity: str  # 'error' or 'warning'
    rule: str
    message: str
    file: str
    line: Optional[int] = None
    column: Optional[int] = None

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'rule': self.rule,
            'message': self.message,
            'file': self.file,
            'line': self.line,
            'column': self.column
        }


@dataclass
class LintResult:
    """Results of linting operation"""
    errors: List[LintIssue] = field(default_factory=list)
    warnings: List[LintIssue] = field(default_factory=list)
    files_checked: int = 0
    files_with_issues: int = 0

    def add_error(self, rule: str, message: str, file: str, line: Optional[int] = None):
        """Add an error"""
        self.errors.append(LintIssue('error', rule, message, file, line))

    def add_warning(self, rule: str, message: str, file: str, line: Optional[int] = None):
        """Add a warning"""
        self.warnings.append(LintIssue('warning', rule, message, file, line))

    def has_issues(self) -> bool:
        """Check if there are any issues"""
        return len(self.errors) > 0 or len(self.warnings) > 0

    def error_count(self) -> int:
        """Get error count"""
        return len(self.errors)

    def warning_count(self) -> int:
        """Get warning count"""
        return len(self.warnings)


class DocumentLinter:
    """Main documentation linter"""

    # Linting rules configuration
    MAX_LINE_LENGTH = 120
    REQUIRED_FRONTMATTER_FIELDS = {'title'}  # Minimal requirement
    VALID_FRONTMATTER_FIELDS = {
        'title', 'description', 'author', 'date', 'version',
        'status', 'tags', 'category', 'weight'
    }

    # File patterns to ignore
    IGNORE_PATTERNS = {
        'node_modules', '.git', 'site', '__pycache__',
        '.venv', 'docs-venv', 'build', 'dist'
    }

    # Documentation categories with expected sections
    CONTROLLER_SECTIONS = {
        'Overview', 'Responsibilities', 'Architecture',
        'Reconciliation Logic', 'Code Structure'
    }

    TRAFFIC_FLOW_SECTIONS = {
        'Overview', 'Flow Diagram', 'Steps', 'Verification'
    }

    def __init__(self, strict: bool = False):
        self.strict = strict
        self.result = LintResult()

    def should_ignore(self, path: Path) -> bool:
        """Check if path should be ignored"""
        parts = path.parts
        return any(pattern in parts for pattern in self.IGNORE_PATTERNS)

    def lint_file(self, file_path: Path) -> None:
        """Lint a single markdown file"""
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
            self.result.files_with_issues += 1
            return

        issues_before = self.result.error_count() + self.result.warning_count()

        # Run all checks
        self.check_frontmatter(file_str, content, lines)
        self.check_heading_hierarchy(file_str, lines)
        self.check_line_length(file_str, lines)
        self.check_trailing_whitespace(file_str, lines)
        self.check_file_naming(file_str, file_path)
        self.check_markdown_formatting(file_str, lines)
        self.check_required_sections(file_str, lines, file_path)

        issues_after = self.result.error_count() + self.result.warning_count()
        if issues_after > issues_before:
            self.result.files_with_issues += 1

    def check_frontmatter(self, file: str, content: str, lines: List[str]) -> None:
        """Check YAML frontmatter if present"""
        if not content.startswith('---\n'):
            # Frontmatter is optional for most docs
            return

        # Find end of frontmatter
        end_idx = None
        for i, line in enumerate(lines[1:], start=1):
            if line.strip() == '---':
                end_idx = i
                break

        if end_idx is None:
            self.result.add_error('frontmatter-unclosed',
                                "Frontmatter not properly closed with '---'", file, 1)
            return

        frontmatter_text = '\n'.join(lines[1:end_idx])

        try:
            frontmatter = yaml.safe_load(frontmatter_text)
        except yaml.YAMLError as e:
            self.result.add_error('frontmatter-invalid',
                                f"Invalid YAML in frontmatter: {e}", file, 1)
            return

        if not isinstance(frontmatter, dict):
            self.result.add_error('frontmatter-format',
                                "Frontmatter must be a YAML dictionary", file, 1)
            return

        # Check required fields
        for field in self.REQUIRED_FRONTMATTER_FIELDS:
            if field not in frontmatter:
                self.result.add_warning('frontmatter-missing-field',
                                      f"Missing recommended frontmatter field: {field}", file, 1)

        # Check for unknown fields
        for field in frontmatter.keys():
            if field not in self.VALID_FRONTMATTER_FIELDS:
                self.result.add_warning('frontmatter-unknown-field',
                                      f"Unknown frontmatter field: {field}", file, 1)

    def check_heading_hierarchy(self, file: str, lines: List[str]) -> None:
        """Check heading hierarchy (no skipped levels)"""
        headings = []
        in_code_block = False

        for i, line in enumerate(lines, start=1):
            # Track code blocks
            if line.strip().startswith('```'):
                in_code_block = not in_code_block
                continue

            if in_code_block:
                continue

            if line.startswith('#'):
                match = re.match(r'^(#{1,6})\s+(.+)$', line)
                if match:
                    level = len(match.group(1))
                    text = match.group(2)
                    headings.append((i, level, text))

        # Check for skipped levels
        for i in range(1, len(headings)):
            prev_level = headings[i-1][1]
            curr_level = headings[i][1]

            if curr_level > prev_level + 1:
                self.result.add_error('heading-skip-level',
                                    f"Heading level jumps from {prev_level} to {curr_level} "
                                    f"(skipped level {prev_level + 1})",
                                    file, headings[i][0])

        # Check for duplicate headings
        heading_texts = {}
        for line_num, level, text in headings:
            key = text.lower().strip()
            if key in heading_texts:
                self.result.add_warning('heading-duplicate',
                                      f"Duplicate heading: '{text}'",
                                      file, line_num)
            heading_texts[key] = line_num

    def check_line_length(self, file: str, lines: List[str]) -> None:
        """Check line length limits"""
        for i, line in enumerate(lines, start=1):
            # Skip code blocks, tables, links
            if line.strip().startswith('```') or line.strip().startswith('|') or \
               line.strip().startswith('http://') or line.strip().startswith('https://'):
                continue

            if len(line) > self.MAX_LINE_LENGTH:
                self.result.add_warning('line-too-long',
                                      f"Line exceeds {self.MAX_LINE_LENGTH} characters ({len(line)} chars)",
                                      file, i)

    def check_trailing_whitespace(self, file: str, lines: List[str]) -> None:
        """Check for trailing whitespace"""
        for i, line in enumerate(lines, start=1):
            if line.endswith(' ') or line.endswith('\t'):
                self.result.add_warning('trailing-whitespace',
                                      "Line has trailing whitespace",
                                      file, i)

    def check_file_naming(self, file: str, path: Path) -> None:
        """Check file naming conventions"""
        filename = path.name

        # Check for spaces in filename
        if ' ' in filename:
            self.result.add_error('filename-spaces',
                                "Filename contains spaces (use hyphens or underscores)",
                                file)

        # Check for uppercase in filename (except README.md, CONTRIBUTING.md, etc.)
        allowed_uppercase = {'README.md', 'CONTRIBUTING.md', 'LICENSE.md',
                           'CHANGELOG.md', 'AUTHORS.md', 'CODEOWNERS'}
        if filename not in allowed_uppercase:
            if filename != filename.lower() and not filename.isupper():
                self.result.add_warning('filename-case',
                                      "Filename should be lowercase or follow ALL_CAPS convention",
                                      file)

    def check_markdown_formatting(self, file: str, lines: List[str]) -> None:
        """Check markdown formatting consistency"""
        in_code_block = False

        for i, line in enumerate(lines, start=1):
            # Track code blocks
            if line.strip().startswith('```'):
                in_code_block = not in_code_block
                continue

            if in_code_block:
                continue

            # Check for tabs (should use spaces)
            if '\t' in line and not line.strip().startswith('|'):
                self.result.add_warning('tabs-used',
                                      "Use spaces instead of tabs for indentation",
                                      file, i)

            # Check list formatting
            if re.match(r'^\s*[-*+]\s+', line):
                # Check consistent list markers in file
                pass  # Could implement list marker consistency check

            # Check for multiple consecutive blank lines
            if i > 1 and not line.strip() and not lines[i-2].strip():
                self.result.add_warning('multiple-blank-lines',
                                      "Multiple consecutive blank lines",
                                      file, i)

    def check_required_sections(self, file: str, lines: List[str], path: Path) -> None:
        """Check for required sections based on document type"""
        # Extract all headings
        headings = set()
        for line in lines:
            match = re.match(r'^#{1,6}\s+(.+)$', line)
            if match:
                headings.add(match.group(1).strip())

        # Determine document type and check sections
        file_lower = str(path).lower()

        if 'controllers/' in file_lower and path.name != 'index.md':
            missing = self.CONTROLLER_SECTIONS - headings
            if missing:
                self.result.add_warning('missing-controller-section',
                                      f"Controller doc missing sections: {', '.join(missing)}",
                                      file)

        elif 'traffic-flows/' in file_lower and path.name != 'index.md':
            missing = self.TRAFFIC_FLOW_SECTIONS - headings
            if missing:
                self.result.add_warning('missing-traffic-flow-section',
                                      f"Traffic flow doc missing sections: {', '.join(missing)}",
                                      file)

    def lint_directory(self, directory: Path) -> None:
        """Recursively lint all markdown files in directory"""
        for item in directory.rglob('*.md'):
            if item.is_file():
                self.lint_file(item)

    def print_results(self, output_format: str = 'text') -> None:
        """Print linting results"""
        if output_format == 'json':
            self.print_json_results()
        else:
            self.print_text_results()

    def print_text_results(self) -> None:
        """Print results in human-readable format"""
        print(f"\n{'='*80}")
        print("Documentation Linting Results")
        print(f"{'='*80}\n")

        print(f"Files checked: {self.result.files_checked}")
        print(f"Files with issues: {self.result.files_with_issues}")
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
            print("✅ All checks passed!")

    def print_issue(self, issue: LintIssue) -> None:
        """Print a single issue"""
        location = f"{issue.file}"
        if issue.line:
            location += f":{issue.line}"

        symbol = "❌" if issue.severity == 'error' else "⚠️ "
        print(f"{symbol} {location}")
        print(f"   [{issue.rule}] {issue.message}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_checked': self.result.files_checked,
                'files_with_issues': self.result.files_with_issues,
                'error_count': self.result.error_count(),
                'warning_count': self.result.warning_count()
            },
            'errors': [e.to_dict() for e in self.result.errors],
            'warnings': [w.to_dict() for w in self.result.warnings]
        }
        print(json.dumps(output, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description='Lint OVN-Kubernetes documentation',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('path', nargs='?', default='docs',
                       help='File or directory to lint (default: docs/)')
    parser.add_argument('--all', action='store_true',
                       help='Lint all documentation in docs/')
    parser.add_argument('--strict', action='store_true',
                       help='Treat warnings as errors (exit code 2)')
    parser.add_argument('--format', choices=['text', 'json'], default='text',
                       help='Output format (default: text)')

    args = parser.parse_args()

    # Determine path to lint
    if args.all:
        lint_path = Path('docs')
    else:
        lint_path = Path(args.path)

    if not lint_path.exists():
        print(f"Error: Path does not exist: {lint_path}", file=sys.stderr)
        sys.exit(1)

    # Create linter and run
    linter = DocumentLinter(strict=args.strict)

    if lint_path.is_file():
        linter.lint_file(lint_path)
    else:
        linter.lint_directory(lint_path)

    # Print results
    linter.print_results(args.format)

    # Determine exit code
    if linter.result.error_count() > 0:
        sys.exit(1)
    elif args.strict and linter.result.warning_count() > 0:
        sys.exit(2)
    else:
        sys.exit(0)


if __name__ == '__main__':
    main()
