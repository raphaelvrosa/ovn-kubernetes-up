#!/usr/bin/env python3
"""
Documentation Link Checker for OVN-Kubernetes

Validates all links in markdown documentation:
- Internal links to other documentation files
- Anchor links within documents
- External URLs (with optional HTTP checks)
- Image references
- Relative vs absolute path correctness

Usage:
    ./check-links.py [file_or_directory]
    ./check-links.py --all                    # Check all documentation
    ./check-links.py --check-external         # Validate external URLs (slow)
    ./check-links.py --format json            # Output JSON format
    ./check-links.py --ignore-external        # Skip external URL validation

Exit Codes:
    0 - No broken links
    1 - Broken links found
"""

import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set, Tuple
from urllib.parse import urlparse, urljoin


@dataclass
class LinkIssue:
    """Represents a broken or problematic link"""
    severity: str  # 'error' or 'warning'
    link_type: str  # 'internal', 'anchor', 'external', 'image'
    message: str
    file: str
    line: Optional[int] = None
    link_text: Optional[str] = None
    target: Optional[str] = None

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'link_type': self.link_type,
            'message': self.message,
            'file': self.file,
            'line': self.line,
            'link_text': self.link_text,
            'target': self.target
        }


@dataclass
class LinkCheckResult:
    """Results of link checking operation"""
    errors: List[LinkIssue] = field(default_factory=list)
    warnings: List[LinkIssue] = field(default_factory=list)
    files_checked: int = 0
    links_checked: int = 0
    internal_links: int = 0
    external_links: int = 0
    anchor_links: int = 0
    image_links: int = 0

    def add_error(self, link_type: str, message: str, file: str,
                  line: Optional[int] = None, link_text: Optional[str] = None,
                  target: Optional[str] = None):
        """Add an error"""
        self.errors.append(LinkIssue('error', link_type, message, file, line, link_text, target))

    def add_warning(self, link_type: str, message: str, file: str,
                   line: Optional[int] = None, link_text: Optional[str] = None,
                   target: Optional[str] = None):
        """Add a warning"""
        self.warnings.append(LinkIssue('warning', link_type, message, file, line, link_text, target))

    def has_issues(self) -> bool:
        """Check if there are any issues"""
        return len(self.errors) > 0 or len(self.warnings) > 0

    def error_count(self) -> int:
        """Get error count"""
        return len(self.errors)

    def warning_count(self) -> int:
        """Get warning count"""
        return len(self.warnings)


class LinkChecker:
    """Main link checker"""

    # File patterns to ignore
    IGNORE_PATTERNS = {
        'node_modules', '.git', 'site', '__pycache__',
        '.venv', 'docs-venv', 'build', 'dist'
    }

    # Common localhost/placeholder URLs to ignore
    IGNORE_URLS = {
        'http://localhost', 'https://localhost',
        'http://example.com', 'https://example.com',
        'http://127.0.0.1', 'https://127.0.0.1'
    }

    # Regex patterns for link extraction
    MARKDOWN_LINK_PATTERN = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
    ANCHOR_PATTERN = re.compile(r'^#[a-zA-Z0-9_-]+$')
    IMAGE_PATTERN = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')

    def __init__(self, check_external: bool = False, ignore_external: bool = False,
                 base_path: Path = Path('.')):
        self.check_external = check_external
        self.ignore_external = ignore_external
        self.base_path = base_path.resolve()
        self.result = LinkCheckResult()
        self.checked_urls: Dict[str, bool] = {}  # Cache for external URL checks
        self.anchors_cache: Dict[Path, Set[str]] = {}  # Cache for document anchors

    def should_ignore(self, path: Path) -> bool:
        """Check if path should be ignored"""
        parts = path.parts
        return any(pattern in parts for pattern in self.IGNORE_PATTERNS)

    def extract_anchors(self, file_path: Path) -> Set[str]:
        """Extract all valid anchors from a markdown file"""
        if file_path in self.anchors_cache:
            return self.anchors_cache[file_path]

        anchors = set()

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except Exception:
            return anchors

        for line in lines:
            # Extract headings
            match = re.match(r'^(#{1,6})\s+(.+)$', line)
            if match:
                heading_text = match.group(2).strip()
                # Convert heading to anchor (GitHub-style)
                anchor = self.heading_to_anchor(heading_text)
                anchors.add(anchor)

        self.anchors_cache[file_path] = anchors
        return anchors

    @staticmethod
    def heading_to_anchor(heading: str) -> str:
        """Convert heading text to GitHub-style anchor"""
        # Remove markdown formatting
        heading = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', heading)
        heading = re.sub(r'[`*_]', '', heading)

        # Convert to lowercase and replace spaces with hyphens
        anchor = heading.lower().strip()
        anchor = re.sub(r'[^\w\s-]', '', anchor)
        anchor = re.sub(r'[\s]+', '-', anchor)

        return anchor

    def check_file(self, file_path: Path) -> None:
        """Check all links in a single markdown file"""
        if self.should_ignore(file_path):
            return

        if not file_path.suffix == '.md':
            return

        self.result.files_checked += 1
        try:
            file_str = str(file_path.resolve().relative_to(self.base_path))
        except ValueError:
            file_str = str(file_path)

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                lines = content.splitlines()
        except Exception as e:
            self.result.add_error('file-read', f"Cannot read file: {e}", file_str)
            return

        # Extract and check all links
        in_code_block = False
        for i, line in enumerate(lines, start=1):
            # Track code blocks
            if line.strip().startswith('```'):
                in_code_block = not in_code_block
                continue

            if in_code_block:
                continue

            # Check markdown images
            for match in self.IMAGE_PATTERN.finditer(line):
                alt_text = match.group(1)
                target = match.group(2)
                self.check_link(file_path, file_str, i, alt_text, target, is_image=True)

            # Check markdown links
            for match in self.MARKDOWN_LINK_PATTERN.finditer(line):
                link_text = match.group(1)
                target = match.group(2)
                # Skip images (already handled)
                if not line[max(0, match.start()-1):match.start()] == '!':
                    self.check_link(file_path, file_str, i, link_text, target, is_image=False)

    def check_link(self, file_path: Path, file_str: str, line: int,
                   link_text: str, target: str, is_image: bool) -> None:
        """Check a single link"""
        self.result.links_checked += 1

        # Determine link type
        if target.startswith('http://') or target.startswith('https://'):
            # External URL
            self.result.external_links += 1
            if is_image:
                self.result.image_links += 1

            if not self.ignore_external:
                self.check_external_url(file_str, line, link_text, target, is_image)

        elif target.startswith('#'):
            # Anchor link within same document
            self.result.anchor_links += 1
            self.check_anchor_link(file_path, file_str, line, link_text, target)

        else:
            # Internal link (relative path)
            self.result.internal_links += 1
            if is_image:
                self.result.image_links += 1

            self.check_internal_link(file_path, file_str, line, link_text, target, is_image)

    def check_external_url(self, file_str: str, line: int, link_text: str,
                          url: str, is_image: bool) -> None:
        """Check if external URL is reachable"""
        # Skip ignored URLs
        for ignore_url in self.IGNORE_URLS:
            if url.startswith(ignore_url):
                return

        # Only actually check if --check-external flag is set
        if not self.check_external:
            return

        # Use cache
        if url in self.checked_urls:
            if not self.checked_urls[url]:
                link_type = 'image' if is_image else 'external'
                self.result.add_error(link_type, f"External URL not reachable: {url}",
                                    file_str, line, link_text, url)
            return

        # Check URL
        try:
            req = urllib.request.Request(url, method='HEAD')
            req.add_header('User-Agent', 'OVN-Kubernetes-Docs-Link-Checker/1.0')
            with urllib.request.urlopen(req, timeout=10) as response:
                success = response.status == 200
                self.checked_urls[url] = success

                if not success:
                    link_type = 'image' if is_image else 'external'
                    self.result.add_error(link_type,
                                        f"External URL returned status {response.status}: {url}",
                                        file_str, line, link_text, url)
        except Exception as e:
            self.checked_urls[url] = False
            link_type = 'image' if is_image else 'external'
            self.result.add_error(link_type, f"External URL not reachable: {url} ({e})",
                                file_str, line, link_text, url)

    def check_anchor_link(self, file_path: Path, file_str: str, line: int,
                         link_text: str, anchor: str) -> None:
        """Check if anchor exists in current document"""
        # Remove leading #
        anchor_name = anchor[1:]

        # Get all anchors in this document
        valid_anchors = self.extract_anchors(file_path)

        if anchor_name not in valid_anchors:
            self.result.add_error('anchor', f"Anchor not found in document: {anchor}",
                                file_str, line, link_text, anchor)

    def check_internal_link(self, file_path: Path, file_str: str, line: int,
                           link_text: str, target: str, is_image: bool) -> None:
        """Check if internal link target exists"""
        # Split target into path and anchor
        if '#' in target:
            path_part, anchor_part = target.split('#', 1)
            anchor = '#' + anchor_part
        else:
            path_part = target
            anchor = None

        # Resolve relative path
        if path_part:
            # Get directory of current file
            current_dir = file_path.parent

            # Resolve target path
            target_path = (current_dir / path_part).resolve()

            # Check if target exists
            if not target_path.exists():
                link_type = 'image' if is_image else 'internal'
                self.result.add_error(link_type, f"Target file not found: {path_part}",
                                    file_str, line, link_text, target)
                return

            # If there's an anchor, check it exists in target file
            if anchor and target_path.suffix == '.md':
                anchor_name = anchor[1:]
                valid_anchors = self.extract_anchors(target_path)

                if anchor_name not in valid_anchors:
                    self.result.add_error('anchor',
                                        f"Anchor not found in target file: {path_part}{anchor}",
                                        file_str, line, link_text, target)

    def check_directory(self, directory: Path) -> None:
        """Recursively check all markdown files in directory"""
        for item in directory.rglob('*.md'):
            if item.is_file():
                self.check_file(item)

    def print_results(self, output_format: str = 'text') -> None:
        """Print link checking results"""
        if output_format == 'json':
            self.print_json_results()
        else:
            self.print_text_results()

    def print_text_results(self) -> None:
        """Print results in human-readable format"""
        print(f"\n{'='*80}")
        print("Link Checking Results")
        print(f"{'='*80}\n")

        print(f"Files checked: {self.result.files_checked}")
        print(f"Links checked: {self.result.links_checked}")
        print(f"  Internal links: {self.result.internal_links}")
        print(f"  External links: {self.result.external_links}")
        print(f"  Anchor links: {self.result.anchor_links}")
        print(f"  Image links: {self.result.image_links}")
        print()
        print(f"Errors: {self.result.error_count()}")
        print(f"Warnings: {self.result.warning_count()}")
        print()

        if self.result.errors:
            print(f"{'='*80}")
            print("BROKEN LINKS")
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
            print("✅ All links are valid!")

    def print_issue(self, issue: LinkIssue) -> None:
        """Print a single issue"""
        location = f"{issue.file}"
        if issue.line:
            location += f":{issue.line}"

        symbol = "❌" if issue.severity == 'error' else "⚠️ "
        print(f"{symbol} {location}")
        print(f"   [{issue.link_type}] {issue.message}")
        if issue.link_text:
            print(f"   Link text: \"{issue.link_text}\"")
        if issue.target:
            print(f"   Target: {issue.target}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_checked': self.result.files_checked,
                'links_checked': self.result.links_checked,
                'internal_links': self.result.internal_links,
                'external_links': self.result.external_links,
                'anchor_links': self.result.anchor_links,
                'image_links': self.result.image_links,
                'error_count': self.result.error_count(),
                'warning_count': self.result.warning_count()
            },
            'errors': [e.to_dict() for e in self.result.errors],
            'warnings': [w.to_dict() for w in self.result.warnings]
        }
        print(json.dumps(output, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description='Check links in OVN-Kubernetes documentation',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('path', nargs='?', default='docs',
                       help='File or directory to check (default: docs/)')
    parser.add_argument('--all', action='store_true',
                       help='Check all documentation in docs/')
    parser.add_argument('--check-external', action='store_true',
                       help='Validate external URLs (slow, requires network)')
    parser.add_argument('--ignore-external', action='store_true',
                       help='Skip external URL validation entirely')
    parser.add_argument('--format', choices=['text', 'json'], default='text',
                       help='Output format (default: text)')

    args = parser.parse_args()

    # Determine path to check
    if args.all:
        check_path = Path('docs')
    else:
        check_path = Path(args.path)

    if not check_path.exists():
        print(f"Error: Path does not exist: {check_path}", file=sys.stderr)
        sys.exit(1)

    # Create checker and run
    checker = LinkChecker(
        check_external=args.check_external,
        ignore_external=args.ignore_external,
        base_path=Path.cwd()
    )

    if check_path.is_file():
        checker.check_file(check_path)
    else:
        checker.check_directory(check_path)

    # Print results
    checker.print_results(args.format)

    # Determine exit code
    if checker.result.error_count() > 0:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == '__main__':
    main()
