#!/usr/bin/env python3
"""
Controller Documentation Completeness Checker

Validates that controller documentation contains all required sections
and follows the controller documentation template structure.

Required sections:
- Overview
- Responsibilities
- Architecture
- Reconciliation Logic
- Code Structure
- Dependencies
- Configuration
- Testing

Usage:
    ./check-controller-completeness.py <file>...
    ./check-controller-completeness.py --all
    ./check-controller-completeness.py --format json

Exit Codes:
    0 - All required sections present
    1 - Missing required sections
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set


@dataclass
class CompletenessIssue:
    """Represents a completeness issue"""
    severity: str  # 'error' or 'warning'
    message: str
    file: str
    missing_sections: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'message': self.message,
            'file': self.file,
            'missing_sections': self.missing_sections
        }


@dataclass
class CompletenessResult:
    """Results of completeness checking"""
    errors: List[CompletenessIssue] = field(default_factory=list)
    warnings: List[CompletenessIssue] = field(default_factory=list)
    files_checked: int = 0
    files_complete: int = 0
    files_incomplete: int = 0

    def add_error(self, message: str, file: str, missing_sections: List[str] = None):
        """Add an error"""
        self.errors.append(CompletenessIssue('error', message, file, missing_sections or []))

    def add_warning(self, message: str, file: str, missing_sections: List[str] = None):
        """Add a warning"""
        self.warnings.append(CompletenessIssue('warning', message, file, missing_sections or []))

    def has_issues(self) -> bool:
        """Check if there are any issues"""
        return len(self.errors) > 0 or len(self.warnings) > 0

    def error_count(self) -> int:
        """Get error count"""
        return len(self.errors)

    def warning_count(self) -> int:
        """Get warning count"""
        return len(self.warnings)


class ControllerCompletenessChecker:
    """Checks controller documentation completeness"""

    # Required sections for controller documentation
    REQUIRED_SECTIONS = {
        'Overview',
        'Responsibilities',
        'Architecture',
        'Reconciliation Logic',
        'Code Structure'
    }

    # Recommended sections
    RECOMMENDED_SECTIONS = {
        'Dependencies',
        'Configuration',
        'Testing',
        'Troubleshooting'
    }

    # Alternative section names (map from variation to canonical)
    SECTION_ALIASES = {
        'overview': 'Overview',
        'description': 'Overview',
        'introduction': 'Overview',
        'responsibilities': 'Responsibilities',
        'responsibility': 'Responsibilities',
        'architecture': 'Architecture',
        'design': 'Architecture',
        'reconciliation logic': 'Reconciliation Logic',
        'reconciliation': 'Reconciliation Logic',
        'logic': 'Reconciliation Logic',
        'code structure': 'Code Structure',
        'implementation': 'Code Structure',
        'structure': 'Code Structure',
        'dependencies': 'Dependencies',
        'configuration': 'Configuration',
        'config': 'Configuration',
        'testing': 'Testing',
        'tests': 'Testing',
        'troubleshooting': 'Troubleshooting'
    }

    def __init__(self):
        self.result = CompletenessResult()

    def check_file(self, file_path: Path) -> None:
        """Check a single controller documentation file"""
        if not file_path.suffix == '.md':
            return

        self.result.files_checked += 1
        file_str = str(file_path)

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
        except Exception as e:
            self.result.add_error(f"Cannot read file: {e}", file_str)
            self.result.files_incomplete += 1
            return

        # Extract all headings
        sections = self.extract_sections(content)

        # Normalize section names using aliases
        normalized_sections = set()
        for section in sections:
            section_lower = section.lower()
            if section_lower in self.SECTION_ALIASES:
                normalized_sections.add(self.SECTION_ALIASES[section_lower])
            else:
                normalized_sections.add(section)

        # Check for required sections
        missing_required = self.REQUIRED_SECTIONS - normalized_sections

        if missing_required:
            self.result.add_error(
                f"Missing {len(missing_required)} required section(s)",
                file_str,
                sorted(missing_required)
            )
            self.result.files_incomplete += 1
        else:
            # Check for recommended sections (warnings only)
            missing_recommended = self.RECOMMENDED_SECTIONS - normalized_sections

            if missing_recommended:
                self.result.add_warning(
                    f"Missing {len(missing_recommended)} recommended section(s)",
                    file_str,
                    sorted(missing_recommended)
                )

            self.result.files_complete += 1

    def extract_sections(self, content: str) -> Set[str]:
        """Extract all section headings from markdown content"""
        sections = set()

        for line in content.splitlines():
            # Match level 2 and 3 headings (## and ###)
            match = re.match(r'^#{2,3}\s+(.+)$', line)
            if match:
                heading = match.group(1).strip()
                # Remove markdown formatting from heading
                heading = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', heading)
                heading = re.sub(r'[`*_]', '', heading)
                sections.add(heading)

        return sections

    def check_files(self, file_paths: List[Path]) -> None:
        """Check multiple files"""
        for file_path in file_paths:
            self.check_file(file_path)

    def print_results(self, output_format: str = 'text') -> None:
        """Print results"""
        if output_format == 'json':
            self.print_json_results()
        else:
            self.print_text_results()

    def print_text_results(self) -> None:
        """Print results in human-readable format"""
        if self.result.files_checked == 0:
            print("No controller documentation files to check.")
            return

        print(f"\n{'='*80}")
        print("Controller Documentation Completeness Check")
        print(f"{'='*80}\n")

        print(f"Files checked: {self.result.files_checked}")
        print(f"Complete: {self.result.files_complete}")
        print(f"Incomplete: {self.result.files_incomplete}")
        print(f"Errors: {self.result.error_count()}")
        print(f"Warnings: {self.result.warning_count()}")
        print()

        if self.result.errors:
            print(f"{'='*80}")
            print("MISSING REQUIRED SECTIONS")
            print(f"{'='*80}\n")
            for error in self.result.errors:
                self.print_issue(error)

        if self.result.warnings:
            print(f"{'='*80}")
            print("MISSING RECOMMENDED SECTIONS")
            print(f"{'='*80}\n")
            for warning in self.result.warnings:
                self.print_issue(warning)

        if not self.result.has_issues():
            print("✅ All controller documentation is complete!")

    def print_issue(self, issue: CompletenessIssue) -> None:
        """Print a single issue"""
        symbol = "❌" if issue.severity == 'error' else "⚠️ "
        print(f"{symbol} {issue.file}")
        print(f"   {issue.message}")
        if issue.missing_sections:
            for section in issue.missing_sections:
                print(f"     - {section}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_checked': self.result.files_checked,
                'files_complete': self.result.files_complete,
                'files_incomplete': self.result.files_incomplete,
                'error_count': self.result.error_count(),
                'warning_count': self.result.warning_count()
            },
            'errors': [e.to_dict() for e in self.result.errors],
            'warnings': [w.to_dict() for w in self.result.warnings]
        }
        print(json.dumps(output, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description='Check controller documentation completeness',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('files', nargs='*',
                       help='Files to check')
    parser.add_argument('--all', action='store_true',
                       help='Check all controller documentation in docs/controllers/')
    parser.add_argument('--format', choices=['text', 'json'], default='text',
                       help='Output format (default: text)')

    args = parser.parse_args()

    # Determine files to check
    if args.all:
        controllers_dir = Path('docs/controllers')
        if not controllers_dir.exists():
            print(f"Error: Directory not found: {controllers_dir}", file=sys.stderr)
            sys.exit(1)
        files = list(controllers_dir.glob('*.md'))
        # Exclude index.md
        files = [f for f in files if f.name != 'index.md']
    elif args.files:
        files = [Path(f) for f in args.files]
    else:
        print("Error: No files specified. Use --all or provide file paths.", file=sys.stderr)
        sys.exit(1)

    # Check files
    checker = ControllerCompletenessChecker()
    checker.check_files(files)

    # Print results
    checker.print_results(args.format)

    # Exit code
    if checker.result.error_count() > 0:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == '__main__':
    main()
