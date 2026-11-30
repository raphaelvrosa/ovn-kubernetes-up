#!/usr/bin/env python3
"""
Documentation Sync Detector

Detects when code changes require documentation updates by mapping
source code files to their corresponding documentation.

Usage:
    ./detect-doc-sync.py [--pr <number>]
    ./detect-doc-sync.py --files <file1> <file2> ...
    ./detect-doc-sync.py --branch <branch>
    ./detect-doc-sync.py --format json

This script analyzes changed files and identifies documentation that
should be reviewed/updated based on code changes.

Exit Codes:
    0 - No sync issues or warnings only
    1 - Critical sync issues found
"""

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set, Tuple


@dataclass
class SyncIssue:
    """Represents a documentation sync issue"""
    severity: str  # 'critical', 'warning', 'info'
    changed_file: str
    related_docs: List[str]
    message: str
    suggestion: str

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'changed_file': self.changed_file,
            'related_docs': self.related_docs,
            'message': self.message,
            'suggestion': self.suggestion
        }


@dataclass
class SyncResult:
    """Results of sync detection"""
    critical: List[SyncIssue] = field(default_factory=list)
    warnings: List[SyncIssue] = field(default_factory=list)
    info: List[SyncIssue] = field(default_factory=list)
    files_analyzed: int = 0
    docs_affected: Set[str] = field(default_factory=set)

    def add_issue(self, severity: str, changed_file: str, related_docs: List[str],
                  message: str, suggestion: str):
        """Add a sync issue"""
        issue = SyncIssue(severity, changed_file, related_docs, message, suggestion)

        if severity == 'critical':
            self.critical.append(issue)
        elif severity == 'warning':
            self.warnings.append(issue)
        else:
            self.info.append(issue)

        self.docs_affected.update(related_docs)

    def has_critical(self) -> bool:
        """Check if there are critical issues"""
        return len(self.critical) > 0

    def has_warnings(self) -> bool:
        """Check if there are warnings"""
        return len(self.warnings) > 0


class DocSyncDetector:
    """Detects when code changes require documentation updates"""

    # Mapping of code patterns to documentation patterns
    CODE_TO_DOC_MAPPINGS = {
        # Controller code → Controller documentation
        r'pkg/controller/([^/]+)/.*\.go$': {
            'doc_pattern': 'docs/controllers/{}.md',
            'severity': 'critical',
            'message': 'Controller "{}" implementation changed',
            'suggestion': 'Review and update controller documentation for accuracy'
        },

        # CRD definitions → API reference
        r'config/crd/.*/(.*?)\..*\.yaml$': {
            'doc_pattern': 'docs/api-reference/crds/{}.md',
            'severity': 'critical',
            'message': 'CRD "{}" definition changed',
            'suggestion': 'Update API reference documentation and examples'
        },

        # E2E tests → Testing documentation
        r'test/e2e/(.*)_test\.go$': {
            'doc_pattern': 'docs/testing/{}.md',
            'severity': 'warning',
            'message': 'E2E test "{}" changed',
            'suggestion': 'Consider updating testing documentation if test scenarios changed'
        },

        # pkg/ovn changes → Traffic flows
        r'pkg/ovn/.*\.go$': {
            'doc_pattern': 'docs/traffic-flows/*.md',
            'severity': 'warning',
            'message': 'OVN integration code changed',
            'suggestion': 'Review traffic flow documentation for impacted flows'
        },

        # CNI changes → Architecture docs
        r'pkg/cni/.*\.go$': {
            'doc_pattern': 'docs/architecture/cni.md',
            'severity': 'warning',
            'message': 'CNI implementation changed',
            'suggestion': 'Review CNI architecture documentation'
        },

        # Configuration changes → Configuration docs
        r'pkg/config/.*\.go$': {
            'doc_pattern': 'docs/architecture/configuration.md',
            'severity': 'warning',
            'message': 'Configuration handling changed',
            'suggestion': 'Update configuration documentation'
        }
    }

    # Files that always require doc review
    CRITICAL_FILES = {
        'README.md': {
            'docs': ['docs/README.md', 'docs/architecture/index.md'],
            'message': 'Root README changed - main documentation may need updates'
        },
        'go.mod': {
            'docs': ['docs/architecture/dependencies.md'],
            'message': 'Dependencies changed - review dependency documentation'
        }
    }

    # Controller name mappings (code name → doc name)
    CONTROLLER_NAME_MAPPINGS = {
        'egressip': 'egress-ip-controller',
        'egressfirewall': 'egress-firewall-controller',
        'egressservice': 'egress-service-controller',
        'node': 'node-controller',
        'pod': 'pod-controller',
        'service': 'service-controller',
        'namespace': 'namespace-controller',
        'networkpolicy': 'network-policy-controller',
        'adminnetworkpolicy': 'admin-network-policy-controller',
        'egressqos': 'egress-qos-controller',
        'hybrid': 'hybrid-overlay-controller'
    }

    def __init__(self, base_path: Path = Path('.')):
        self.base_path = base_path.resolve()
        self.result = SyncResult()

    def get_changed_files(self, pr_number: Optional[int] = None,
                         branch: Optional[str] = None,
                         files: Optional[List[str]] = None) -> List[str]:
        """Get list of changed files"""
        if files:
            return files

        if pr_number:
            return self.get_pr_changed_files(pr_number)

        if branch:
            return self.get_branch_changed_files(branch)

        # Default: get staged + unstaged changes
        return self.get_git_changed_files()

    def get_git_changed_files(self) -> List[str]:
        """Get changed files from git (staged + unstaged)"""
        try:
            # Staged changes
            result = subprocess.run(
                ['git', 'diff', '--name-only', '--cached'],
                capture_output=True, text=True, check=True
            )
            staged = result.stdout.strip().split('\n') if result.stdout.strip() else []

            # Unstaged changes
            result = subprocess.run(
                ['git', 'diff', '--name-only'],
                capture_output=True, text=True, check=True
            )
            unstaged = result.stdout.strip().split('\n') if result.stdout.strip() else []

            # Combine and deduplicate
            changed = list(set(staged + unstaged))
            return [f for f in changed if f]
        except subprocess.CalledProcessError:
            return []

    def get_branch_changed_files(self, branch: str) -> List[str]:
        """Get changed files compared to a branch"""
        try:
            result = subprocess.run(
                ['git', 'diff', '--name-only', f'{branch}...HEAD'],
                capture_output=True, text=True, check=True
            )
            files = result.stdout.strip().split('\n') if result.stdout.strip() else []
            return [f for f in files if f]
        except subprocess.CalledProcessError:
            return []

    def get_pr_changed_files(self, pr_number: int) -> List[str]:
        """Get changed files from a PR using GitHub CLI"""
        try:
            result = subprocess.run(
                ['gh', 'pr', 'view', str(pr_number), '--json', 'files', '--jq', '.files.[].path'],
                capture_output=True, text=True, check=True
            )
            files = result.stdout.strip().split('\n') if result.stdout.strip() else []
            return [f for f in files if f]
        except (subprocess.CalledProcessError, FileNotFoundError):
            print("Error: gh CLI not available or PR not found", file=sys.stderr)
            return []

    def analyze_file(self, file_path: str) -> None:
        """Analyze a single file for doc sync issues"""
        self.result.files_analyzed += 1

        # Skip documentation files themselves
        if file_path.startswith('docs/'):
            return

        # Check critical files
        if file_path in self.CRITICAL_FILES:
            config = self.CRITICAL_FILES[file_path]
            self.result.add_issue(
                'warning',
                file_path,
                config['docs'],
                config['message'],
                'Review related documentation for updates'
            )
            return

        # Check code-to-doc mappings
        for pattern, config in self.CODE_TO_DOC_MAPPINGS.items():
            match = re.match(pattern, file_path)
            if match:
                # Extract component name from pattern
                component = match.group(1) if match.groups() else None

                if component:
                    # Handle controller name mappings
                    if 'controller' in pattern:
                        doc_name = self.CONTROLLER_NAME_MAPPINGS.get(component, component)
                    else:
                        doc_name = component

                    # Generate doc path
                    doc_pattern = config['doc_pattern'].format(doc_name)

                    # Check if doc exists
                    related_docs = []
                    if '*' in doc_pattern:
                        # Pattern match - find matching docs
                        pattern_path = Path(doc_pattern.replace('*', ''))
                        if pattern_path.parent.exists():
                            related_docs = [
                                str(p) for p in pattern_path.parent.glob('*.md')
                            ]
                    else:
                        related_docs = [doc_pattern]

                    # Filter to only existing docs
                    related_docs = [d for d in related_docs if Path(d).exists()]

                    if related_docs:
                        self.result.add_issue(
                            config['severity'],
                            file_path,
                            related_docs,
                            config['message'].format(component),
                            config['suggestion']
                        )
                break

    def analyze_files(self, files: List[str]) -> None:
        """Analyze multiple files"""
        for file_path in files:
            self.analyze_file(file_path)

    def print_results(self, output_format: str = 'text') -> None:
        """Print results"""
        if output_format == 'json':
            self.print_json_results()
        else:
            self.print_text_results()

    def print_text_results(self) -> None:
        """Print results in human-readable format"""
        print(f"\n{'='*80}")
        print("Documentation Sync Check")
        print(f"{'='*80}\n")

        print(f"Files analyzed: {self.result.files_analyzed}")
        print(f"Documentation affected: {len(self.result.docs_affected)}")
        print(f"Critical issues: {len(self.result.critical)}")
        print(f"Warnings: {len(self.result.warnings)}")
        print(f"Info: {len(self.result.info)}")
        print()

        if self.result.critical:
            print(f"{'='*80}")
            print("❌ CRITICAL - Documentation Update Required")
            print(f"{'='*80}\n")
            for issue in self.result.critical:
                self.print_issue(issue)

        if self.result.warnings:
            print(f"{'='*80}")
            print("⚠️  WARNINGS - Documentation Review Recommended")
            print(f"{'='*80}\n")
            for issue in self.result.warnings:
                self.print_issue(issue)

        if self.result.info:
            print(f"{'='*80}")
            print("ℹ️  INFO - Documentation May Need Review")
            print(f"{'='*80}\n")
            for issue in self.result.info:
                self.print_issue(issue)

        if not (self.result.critical or self.result.warnings or self.result.info):
            print("✅ No documentation sync issues detected")

    def print_issue(self, issue: SyncIssue) -> None:
        """Print a single issue"""
        symbol = "❌" if issue.severity == 'critical' else ("⚠️ " if issue.severity == 'warning' else "ℹ️ ")

        print(f"{symbol} {issue.changed_file}")
        print(f"   {issue.message}")
        print(f"   → {issue.suggestion}")

        if issue.related_docs:
            print(f"   Related documentation:")
            for doc in issue.related_docs:
                print(f"     - {doc}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_analyzed': self.result.files_analyzed,
                'docs_affected': len(self.result.docs_affected),
                'critical_count': len(self.result.critical),
                'warning_count': len(self.result.warnings),
                'info_count': len(self.result.info)
            },
            'critical': [i.to_dict() for i in self.result.critical],
            'warnings': [i.to_dict() for i in self.result.warnings],
            'info': [i.to_dict() for i in self.result.info],
            'affected_docs': sorted(self.result.docs_affected)
        }
        print(json.dumps(output, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description='Detect when code changes require documentation updates',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    # Input sources (mutually exclusive)
    input_group = parser.add_mutually_exclusive_group()
    input_group.add_argument('--pr', type=int,
                            help='PR number to check (requires gh CLI)')
    input_group.add_argument('--branch', type=str,
                            help='Branch to compare against (e.g., master)')
    input_group.add_argument('--files', nargs='+',
                            help='Specific files to check')

    # Output format
    parser.add_argument('--format', choices=['text', 'json'], default='text',
                       help='Output format (default: text)')

    # Strictness
    parser.add_argument('--strict', action='store_true',
                       help='Treat warnings as errors (exit code 1)')

    args = parser.parse_args()

    # Create detector
    detector = DocSyncDetector()

    # Get changed files
    changed_files = detector.get_changed_files(
        pr_number=args.pr,
        branch=args.branch,
        files=args.files
    )

    if not changed_files:
        print("No changed files to analyze", file=sys.stderr)
        sys.exit(0)

    # Analyze files
    detector.analyze_files(changed_files)

    # Print results
    detector.print_results(args.format)

    # Exit code
    if detector.result.has_critical():
        sys.exit(1)
    elif args.strict and detector.result.has_warnings():
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == '__main__':
    main()
