#!/usr/bin/env python3
"""
API Example Validator for OVN-Kubernetes

Validates YAML/JSON examples in API reference documentation:
- Syntax validation (valid YAML/JSON)
- Schema compliance (against CRD definitions)
- Required fields presence
- Field type correctness
- Example completeness

Usage:
    ./validate-api-examples.py [file_or_directory ...]
    ./validate-api-examples.py --all                # Validate all API docs
    ./validate-api-examples.py --crd-dir <path>     # Specify CRD directory
    ./validate-api-examples.py --format json        # Output JSON format

Exit Codes:
    0 - No invalid examples
    1 - Invalid examples found
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set, Any
import yaml

from crd_schema import schema_for, served_versions, validate_object


@dataclass
class ValidationIssue:
    """Represents a validation issue"""
    severity: str  # 'error' or 'warning'
    issue_type: str  # 'syntax', 'schema', 'required-field', 'type-mismatch'
    message: str
    file: str
    line: Optional[int] = None
    example_name: Optional[str] = None

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'issue_type': self.issue_type,
            'message': self.message,
            'file': self.file,
            'line': self.line,
            'example_name': self.example_name
        }


@dataclass
class ValidationResult:
    """Results of validation operation"""
    errors: List[ValidationIssue] = field(default_factory=list)
    warnings: List[ValidationIssue] = field(default_factory=list)
    files_checked: int = 0
    examples_checked: int = 0
    objects_checked: int = 0  # objects compared with a CRD schema
    examples_with_issues: int = 0

    def add_error(self, issue_type: str, message: str, file: str,
                  line: Optional[int] = None, example_name: Optional[str] = None):
        """Add an error"""
        self.errors.append(ValidationIssue('error', issue_type, message, file, line, example_name))

    def add_warning(self, issue_type: str, message: str, file: str,
                   line: Optional[int] = None, example_name: Optional[str] = None):
        """Add a warning"""
        self.warnings.append(ValidationIssue('warning', issue_type, message, file, line, example_name))

    def has_issues(self) -> bool:
        """Check if there are any issues"""
        return len(self.errors) > 0 or len(self.warnings) > 0

    def error_count(self) -> int:
        """Get error count"""
        return len(self.errors)

    def warning_count(self) -> int:
        """Get warning count"""
        return len(self.warnings)


class APIExampleValidator:
    """Main API example validator"""

    # File patterns to ignore
    IGNORE_PATTERNS = {
        'node_modules', '.git', 'site', '__pycache__',
        '.venv', 'docs-venv', 'build', 'dist'
    }

    # Code fence languages that indicate YAML/JSON
    YAML_LANGUAGES = {'yaml', 'yml'}
    JSON_LANGUAGES = {'json'}

    # Required Kubernetes fields
    K8S_REQUIRED_FIELDS = {'apiVersion', 'kind', 'metadata'}

    SHELL_LANGUAGES = {'bash', 'sh', 'shell', 'console', 'zsh'}
    HEREDOC_START = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")

    def __init__(self, crd_dir: Optional[Path] = None):
        self.crd_dir = crd_dir
        self.result = ValidationResult()
        self.crds: Dict[str, Dict] = {}  # Cache for CRD schemas

        if crd_dir and crd_dir.exists():
            self.load_crds()

    def should_ignore(self, path: Path) -> bool:
        """Check if path should be ignored"""
        # Reason: templates hold placeholders such as [CRDName], not examples to copy.
        if path.name.endswith('-template.md'):
            return True
        parts = path.parts
        return any(pattern in parts for pattern in self.IGNORE_PATTERNS)

    def load_crds(self) -> None:
        """Load CRD definitions from directory"""
        if not self.crd_dir:
            return

        for crd_file in self.crd_dir.glob('**/*.yaml'):
            try:
                with open(crd_file, 'r', encoding='utf-8') as f:
                    crd = yaml.safe_load(f)
                    if crd and isinstance(crd, dict):
                        kind = crd.get('spec', {}).get('names', {}).get('kind')
                        group = crd.get('spec', {}).get('group')
                        if crd.get('kind') == 'CustomResourceDefinition' and kind and group:
                            self.crds[f"{group}/{kind}"] = crd
            except Exception as e:
                print(f"Warning: Could not load CRD from {crd_file}: {e}", file=sys.stderr)

    def validate_file(self, file_path: Path) -> None:
        """Validate all API examples in a markdown file"""
        if self.should_ignore(file_path):
            return

        if file_path.suffix not in ('.md', '.yaml', '.yml'):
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

        if file_path.suffix == '.md':
            # Extract and validate code blocks
            self.extract_and_validate_examples(file_str, lines)
        else:
            self.validate_example(file_str, 1, 'yaml', content)

    def extract_and_validate_examples(self, file: str, lines: List[str]) -> None:
        """Extract and validate YAML/JSON code blocks"""
        in_code_block = False
        code_block_lang = None
        code_block_start = 0
        code_block_lines = []

        for i, line in enumerate(lines, start=1):
            # Check for code fence start
            if line.strip().startswith('```'):
                if not in_code_block:
                    # Starting code block
                    in_code_block = True
                    code_block_start = i
                    code_block_lines = []

                    # Extract language
                    lang = line.strip()[3:].strip().lower()
                    code_block_lang = lang if lang else 'unknown'
                else:
                    # Ending code block
                    in_code_block = False

                    # Validate if YAML or JSON
                    if code_block_lang in self.YAML_LANGUAGES or code_block_lang in self.JSON_LANGUAGES:
                        self.validate_example(file, code_block_start, code_block_lang,
                                             '\n'.join(code_block_lines))
                    elif code_block_lang in self.SHELL_LANGUAGES:
                        self.validate_heredocs(file, code_block_start, code_block_lines)

                    code_block_lang = None
                    code_block_lines = []
            elif in_code_block:
                code_block_lines.append(line)

    def validate_heredocs(self, file: str, block_start: int, block_lines: List[str]) -> None:
        """Validate manifests passed to a command through a here-document (cat <<EOF | kubectl apply -f -)"""
        delimiter = None
        start = 0
        body: List[str] = []
        for offset, line in enumerate(block_lines, start=1):
            if delimiter is None:
                match = self.HEREDOC_START.search(line)
                if match:
                    delimiter, start, body = match.group(1), block_start + offset, []
            elif line.strip() == delimiter:
                content = '\n'.join(body)
                # Reason: here-documents also carry scripts and configuration files;
                # only those that hold a Kubernetes object are examples to check.
                if re.search(r'^apiVersion:', content, re.MULTILINE):
                    self.validate_example(file, start, 'yaml', content)
                delimiter = None
            else:
                body.append(line)

    def validate_example(self, file: str, line: int, lang: str, content: str) -> None:
        """Validate a single YAML/JSON example"""
        self.result.examples_checked += 1

        # Try to parse as YAML/JSON; a YAML example may hold several documents
        try:
            if lang in self.YAML_LANGUAGES:
                documents = list(yaml.safe_load_all(content))
            else:  # JSON
                documents = [json.loads(content)]
        except yaml.YAMLError as e:
            self.result.add_error('syntax', f"Invalid YAML syntax: {e}", file, line)
            self.result.examples_with_issues += 1
            return
        except json.JSONDecodeError as e:
            self.result.add_error('syntax', f"Invalid JSON syntax: {e}", file, line)
            self.result.examples_with_issues += 1
            return
        except Exception as e:
            self.result.add_error('syntax', f"Cannot parse example: {e}", file, line)
            self.result.examples_with_issues += 1
            return

        issues_before = self.result.error_count() + self.result.warning_count()

        for data in documents:
            # Skip lists, scalars and configuration snippets that are not Kubernetes resources
            if not isinstance(data, dict) or ('apiVersion' not in data and 'kind' not in data):
                continue

            # Validate Kubernetes structure
            self.validate_k8s_structure(file, line, data)

            # Validate against CRD if available
            kind = data.get('kind')
            api_version = data.get('apiVersion')
            if isinstance(kind, str) and isinstance(api_version, str) and '/' in api_version:
                crd = self.crds.get(f"{api_version.split('/', 1)[0]}/{kind}")
                if crd:
                    self.validate_against_crd(file, line, data, crd)

        issues_after = self.result.error_count() + self.result.warning_count()
        if issues_after > issues_before:
            self.result.examples_with_issues += 1

    def validate_k8s_structure(self, file: str, line: int, data: Dict) -> None:
        """Validate basic Kubernetes resource structure"""
        example_name = f"{data.get('kind', 'unknown')}"

        # Check required fields
        for field in self.K8S_REQUIRED_FIELDS:
            if field not in data:
                self.result.add_error('required-field',
                                    f"Missing required field: {field}",
                                    file, line, example_name)

        # Validate apiVersion format
        if 'apiVersion' in data:
            api_version = data['apiVersion']
            if not isinstance(api_version, str) or '/' not in api_version:
                # Some core resources don't have group (like Pod: v1)
                if api_version not in ['v1', 'v1beta1', 'v1alpha1']:
                    self.result.add_warning('format',
                                          f"Unusual apiVersion format: {api_version}",
                                          file, line, example_name)

        # Validate kind
        if 'kind' in data:
            kind = data['kind']
            if not isinstance(kind, str):
                self.result.add_error('type-mismatch',
                                    "Field 'kind' must be a string",
                                    file, line, example_name)
            elif not kind[0].isupper():
                self.result.add_warning('format',
                                      "Kind should start with uppercase letter",
                                      file, line, example_name)

        # Validate metadata
        if 'metadata' in data:
            metadata = data['metadata']
            if not isinstance(metadata, dict):
                self.result.add_error('type-mismatch',
                                    "Field 'metadata' must be an object",
                                    file, line, example_name)
            else:
                # Check for name
                if 'name' not in metadata and 'generateName' not in metadata:
                    self.result.add_warning('required-field',
                                          "Metadata should have 'name' or 'generateName'",
                                          file, line, example_name)

    def validate_against_crd(self, file: str, line: int, data: Dict, crd: Dict) -> None:
        """Validate resource against CRD schema"""
        example_name = f"{data.get('kind', 'unknown')}/{data.get('metadata', {}).get('name', 'unnamed')}"

        schema = schema_for(crd, data['apiVersion'])
        if not schema:
            self.result.add_error('schema',
                                  f"apiVersion {data['apiVersion']} is not a version of this CRD "
                                  f"(served: {', '.join(served_versions(crd))})",
                                  file, line, example_name)
            return

        self.result.objects_checked += 1
        for message in validate_object(data, schema):
            self.result.add_error('schema', message, file, line, example_name)

    def validate_directory(self, directory: Path) -> None:
        """Recursively validate all markdown files in directory"""
        for pattern in ('*.md', '*.yaml', '*.yml'):
            for item in sorted(directory.rglob(pattern)):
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
        print("API Example Validation Results")
        print(f"{'='*80}\n")

        print(f"Files checked: {self.result.files_checked}")
        print(f"Examples checked: {self.result.examples_checked}")
        print(f"Objects checked against a CRD schema: {self.result.objects_checked}")
        print(f"Examples with issues: {self.result.examples_with_issues}")
        print(f"CRDs loaded: {len(self.crds)}")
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
            print("✅ All API examples are valid!")

    def print_issue(self, issue: ValidationIssue) -> None:
        """Print a single issue"""
        location = f"{issue.file}"
        if issue.line:
            location += f":{issue.line}"

        symbol = "❌" if issue.severity == 'error' else "⚠️ "
        print(f"{symbol} {location}")
        if issue.example_name:
            print(f"   Example: {issue.example_name}")
        print(f"   [{issue.issue_type}] {issue.message}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_checked': self.result.files_checked,
                'examples_checked': self.result.examples_checked,
                'objects_checked': self.result.objects_checked,
                'examples_with_issues': self.result.examples_with_issues,
                'crds_loaded': len(self.crds),
                'error_count': self.result.error_count(),
                'warning_count': self.result.warning_count()
            },
            'errors': [e.to_dict() for e in self.result.errors],
            'warnings': [w.to_dict() for w in self.result.warnings]
        }
        print(json.dumps(output, indent=2))


# Every tree whose pages show manifests a reader may copy.
DEFAULT_PATHS = ['docs/api-reference', 'docs/examples', 'docs/controllers', 'docs/architecture',
                 'docs/traffic-flows', 'docs/testing', 'docs/migration-guides']


def main():
    parser = argparse.ArgumentParser(
        description='Validate API examples in OVN-Kubernetes documentation',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('paths', nargs='*', default=DEFAULT_PATHS,
                       help='Files or directories to validate '
                            '(default: the validated documentation trees and docs/examples/)')
    parser.add_argument('--all', action='store_true',
                       help='Validate all documentation in docs/')
    parser.add_argument('--crd-dir', type=str,
                       help='Directory containing CRD YAML files '
                            '(default: helm/ovn-kubernetes/crds)')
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

    # The Helm chart carries the generated CRDs for every k8s.ovn.org kind.
    crd_dir = Path(args.crd_dir) if args.crd_dir else repo_root / 'helm' / 'ovn-kubernetes' / 'crds'
    if not crd_dir.exists():
        print(f"Error: CRD directory does not exist: {crd_dir}", file=sys.stderr)
        sys.exit(1)

    # Create validator and run
    validator = APIExampleValidator(crd_dir=crd_dir)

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
