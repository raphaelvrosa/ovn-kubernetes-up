#!/usr/bin/env python3
"""
Diagram Syntax Checker for OVN-Kubernetes

Validates Mermaid diagram syntax in markdown documentation:
- Syntax validation
- Common syntax errors
- Diagram type detection
- Node/edge validation
- Rendering preview (if mmdc available)

Usage:
    ./check-diagrams.py [file_or_directory]
    ./check-diagrams.py --all               # Check all documentation
    ./check-diagrams.py --render            # Test rendering with mmdc
    ./check-diagrams.py --format json       # Output JSON format

Exit Codes:
    0 - No diagram errors
    1 - Diagram errors found
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set


@dataclass
class DiagramIssue:
    """Represents a diagram issue"""
    severity: str  # 'error' or 'warning'
    issue_type: str  # 'syntax', 'structure', 'rendering'
    message: str
    file: str
    line: Optional[int] = None
    diagram_type: Optional[str] = None

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON output"""
        return {
            'severity': self.severity,
            'issue_type': self.issue_type,
            'message': self.message,
            'file': self.file,
            'line': self.line,
            'diagram_type': self.diagram_type
        }


@dataclass
class DiagramCheckResult:
    """Results of diagram checking operation"""
    errors: List[DiagramIssue] = field(default_factory=list)
    warnings: List[DiagramIssue] = field(default_factory=list)
    files_checked: int = 0
    diagrams_checked: int = 0
    diagrams_with_issues: int = 0
    diagram_types: Dict[str, int] = field(default_factory=dict)

    def add_error(self, issue_type: str, message: str, file: str,
                  line: Optional[int] = None, diagram_type: Optional[str] = None):
        """Add an error"""
        self.errors.append(DiagramIssue('error', issue_type, message, file, line, diagram_type))

    def add_warning(self, issue_type: str, message: str, file: str,
                   line: Optional[int] = None, diagram_type: Optional[str] = None):
        """Add a warning"""
        self.warnings.append(DiagramIssue('warning', issue_type, message, file, line, diagram_type))

    def has_issues(self) -> bool:
        """Check if there are any issues"""
        return len(self.errors) > 0 or len(self.warnings) > 0

    def error_count(self) -> int:
        """Get error count"""
        return len(self.errors)

    def warning_count(self) -> int:
        """Get warning count"""
        return len(self.warnings)


class DiagramChecker:
    """Main diagram checker"""

    # File patterns to ignore
    IGNORE_PATTERNS = {
        'node_modules', '.git', 'site', '__pycache__',
        '.venv', 'docs-venv', 'build', 'dist'
    }

    # Supported Mermaid diagram types
    MERMAID_DIAGRAM_TYPES = {
        'graph', 'flowchart', 'sequenceDiagram', 'classDiagram',
        'stateDiagram', 'stateDiagram-v2', 'erDiagram', 'gantt',
        'pie', 'journey', 'gitGraph', 'C4Context', 'C4Container',
        'C4Component', 'C4Dynamic', 'C4Deployment'
    }

    def __init__(self, test_render: bool = False):
        self.test_render = test_render
        self.result = DiagramCheckResult()
        self.has_mmdc = self.check_mmdc_available() if test_render else False

    def should_ignore(self, path: Path) -> bool:
        """Check if path should be ignored"""
        parts = path.parts
        return any(pattern in parts for pattern in self.IGNORE_PATTERNS)

    def check_mmdc_available(self) -> bool:
        """Check if mermaid-cli (mmdc) is available"""
        try:
            subprocess.run(['mmdc', '--version'], capture_output=True, check=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False

    def check_file(self, file_path: Path) -> None:
        """Check all diagrams in a markdown file"""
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

        # Extract and check diagrams
        self.extract_and_check_diagrams(file_str, lines)

    def extract_and_check_diagrams(self, file: str, lines: List[str]) -> None:
        """Extract and check Mermaid diagrams from markdown"""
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

                    # Check if it's a Mermaid diagram
                    if code_block_lang == 'mermaid':
                        self.check_diagram(file, code_block_start, '\n'.join(code_block_lines))

                    code_block_lang = None
                    code_block_lines = []
            elif in_code_block:
                code_block_lines.append(line)

    def check_diagram(self, file: str, line: int, content: str) -> None:
        """Check a single Mermaid diagram"""
        self.result.diagrams_checked += 1

        issues_before = self.result.error_count() + self.result.warning_count()

        # Detect diagram type
        diagram_type = self.detect_diagram_type(content)

        if diagram_type:
            # Count diagram types
            self.result.diagram_types[diagram_type] = \
                self.result.diagram_types.get(diagram_type, 0) + 1
        else:
            self.result.add_error('syntax', "Cannot detect Mermaid diagram type", file, line)
            self.result.diagrams_with_issues += 1
            return

        # Validate syntax based on diagram type
        self.validate_diagram_syntax(file, line, diagram_type, content)

        # Test rendering if requested
        if self.test_render and self.has_mmdc:
            self.test_diagram_rendering(file, line, diagram_type, content)

        issues_after = self.result.error_count() + self.result.warning_count()
        if issues_after > issues_before:
            self.result.diagrams_with_issues += 1

    def detect_diagram_type(self, content: str) -> Optional[str]:
        """Detect Mermaid diagram type"""
        # Get first non-empty line
        for line in content.strip().split('\n'):
            line = line.strip()
            if not line:
                continue

            # Check against known types
            for diagram_type in self.MERMAID_DIAGRAM_TYPES:
                if line.startswith(diagram_type):
                    return diagram_type

            # Handle special cases
            if line.startswith('graph ') or line.startswith('graph\n'):
                return 'graph'

            break

        return None

    def validate_diagram_syntax(self, file: str, line: int, diagram_type: str, content: str) -> None:
        """Validate diagram syntax based on type"""
        lines = content.strip().split('\n')

        # Common checks for all diagrams
        self.check_balanced_brackets(file, line, diagram_type, content)
        self.check_special_characters(file, line, diagram_type, content)

        # Type-specific checks
        if diagram_type in ['graph', 'flowchart']:
            self.check_graph_syntax(file, line, lines)
        elif diagram_type == 'sequenceDiagram':
            self.check_sequence_diagram_syntax(file, line, lines)
        elif diagram_type in ['C4Context', 'C4Container', 'C4Component', 'C4Dynamic', 'C4Deployment']:
            self.check_c4_diagram_syntax(file, line, lines)

    def check_balanced_brackets(self, file: str, line: int, diagram_type: str, content: str) -> None:
        """Check for balanced brackets, parentheses, and quotes"""
        brackets = {'[': ']', '(': ')', '{': '}'}
        stack = []

        for char in content:
            if char in brackets.keys():
                stack.append(char)
            elif char in brackets.values():
                if not stack:
                    self.result.add_error('syntax',
                                        f"Unmatched closing bracket: {char}",
                                        file, line, diagram_type)
                    return
                opening = stack.pop()
                if brackets[opening] != char:
                    self.result.add_error('syntax',
                                        f"Mismatched brackets: {opening} closed with {char}",
                                        file, line, diagram_type)
                    return

        if stack:
            self.result.add_error('syntax',
                                f"Unclosed brackets: {', '.join(stack)}",
                                file, line, diagram_type)

    def check_special_characters(self, file: str, line: int, diagram_type: str, content: str) -> None:
        """Check for problematic special characters"""
        # Check for tabs (Mermaid prefers spaces)
        if '\t' in content:
            self.result.add_warning('format',
                                  "Diagram contains tabs (use spaces for better compatibility)",
                                  file, line, diagram_type)

    def check_graph_syntax(self, file: str, line: int, lines: List[str]) -> None:
        """Check graph/flowchart specific syntax"""
        # Check for valid direction
        if len(lines) > 0:
            first_line = lines[0].strip()
            if first_line.startswith('graph') or first_line.startswith('flowchart'):
                parts = first_line.split()
                if len(parts) > 1:
                    direction = parts[1]
                    valid_directions = ['TB', 'TD', 'BT', 'RL', 'LR']
                    if direction not in valid_directions:
                        self.result.add_warning('syntax',
                                              f"Unusual graph direction: {direction} "
                                              f"(expected one of {', '.join(valid_directions)})",
                                              file, line, 'graph')

        # Check for common syntax errors
        for i, diagram_line in enumerate(lines[1:], start=1):  # Skip first line (type declaration)
            diagram_line = diagram_line.strip()
            if not diagram_line or diagram_line.startswith('%%'):  # Empty or comment
                continue

            # Check for dangling operators
            if diagram_line.endswith('-->') or diagram_line.endswith('---'):
                self.result.add_error('syntax',
                                    "Dangling edge operator (missing target node)",
                                    file, line + i, 'graph')

    def check_sequence_diagram_syntax(self, file: str, line: int, lines: List[str]) -> None:
        """Check sequence diagram specific syntax"""
        participants = set()

        for i, diagram_line in enumerate(lines[1:], start=1):
            diagram_line = diagram_line.strip()
            if not diagram_line or diagram_line.startswith('%%'):
                continue

            # Track participants
            if diagram_line.startswith('participant '):
                participant = diagram_line.split('participant ')[1].split(':')[0].strip()
                participants.add(participant)

            # Check message syntax
            if '->>' in diagram_line or '->' in diagram_line or '-->>' in diagram_line or '-->' in diagram_line:
                parts = re.split(r'(->>?|-->>?)', diagram_line)
                if len(parts) < 3:
                    self.result.add_error('syntax',
                                        "Invalid message syntax",
                                        file, line + i, 'sequenceDiagram')

    def check_c4_diagram_syntax(self, file: str, line: int, lines: List[str]) -> None:
        """Check C4 diagram specific syntax"""
        for i, diagram_line in enumerate(lines[1:], start=1):
            diagram_line = diagram_line.strip()
            if not diagram_line or diagram_line.startswith('%%'):
                continue

            # Check for common C4 elements
            c4_elements = ['Person', 'System', 'Container', 'Component', 'Rel', 'Boundary']
            has_c4_element = any(diagram_line.startswith(elem) for elem in c4_elements)

            if has_c4_element:
                # Check for balanced parentheses in function calls
                if '(' in diagram_line:
                    open_count = diagram_line.count('(')
                    close_count = diagram_line.count(')')
                    if open_count != close_count:
                        self.result.add_error('syntax',
                                            "Unbalanced parentheses in C4 element",
                                            file, line + i, 'C4')

    def test_diagram_rendering(self, file: str, line: int, diagram_type: str, content: str) -> None:
        """Test if diagram can be rendered with mmdc"""
        if not self.has_mmdc:
            return

        # Create temporary file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.mmd', delete=False) as tmp_file:
            tmp_file.write(content)
            tmp_path = tmp_file.name

        try:
            # Try to render
            result = subprocess.run(
                ['mmdc', '-i', tmp_path, '-o', '/dev/null'],
                capture_output=True,
                text=True,
                timeout=10
            )

            if result.returncode != 0:
                error_msg = result.stderr.strip() if result.stderr else "Unknown rendering error"
                self.result.add_error('rendering',
                                    f"Diagram fails to render: {error_msg}",
                                    file, line, diagram_type)
        except subprocess.TimeoutExpired:
            self.result.add_error('rendering',
                                "Diagram rendering timeout (diagram too complex?)",
                                file, line, diagram_type)
        except Exception as e:
            self.result.add_warning('rendering',
                                  f"Cannot test rendering: {e}",
                                  file, line, diagram_type)
        finally:
            # Clean up temporary file
            try:
                os.unlink(tmp_path)
            except:
                pass

    def check_directory(self, directory: Path) -> None:
        """Recursively check all markdown files in directory"""
        for item in directory.rglob('*.md'):
            if item.is_file():
                self.check_file(item)

    def print_results(self, output_format: str = 'text') -> None:
        """Print diagram checking results"""
        if output_format == 'json':
            self.print_json_results()
        else:
            self.print_text_results()

    def print_text_results(self) -> None:
        """Print results in human-readable format"""
        print(f"\n{'='*80}")
        print("Diagram Syntax Checking Results")
        print(f"{'='*80}\n")

        print(f"Files checked: {self.result.files_checked}")
        print(f"Diagrams checked: {self.result.diagrams_checked}")
        print(f"Diagrams with issues: {self.result.diagrams_with_issues}")
        print()

        if self.result.diagram_types:
            print("Diagram types found:")
            for dtype, count in sorted(self.result.diagram_types.items()):
                print(f"  {dtype}: {count}")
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
            print("✅ All diagrams are valid!")

    def print_issue(self, issue: DiagramIssue) -> None:
        """Print a single issue"""
        location = f"{issue.file}"
        if issue.line:
            location += f":{issue.line}"

        symbol = "❌" if issue.severity == 'error' else "⚠️ "
        print(f"{symbol} {location}")
        if issue.diagram_type:
            print(f"   Diagram type: {issue.diagram_type}")
        print(f"   [{issue.issue_type}] {issue.message}")
        print()

    def print_json_results(self) -> None:
        """Print results in JSON format"""
        output = {
            'summary': {
                'files_checked': self.result.files_checked,
                'diagrams_checked': self.result.diagrams_checked,
                'diagrams_with_issues': self.result.diagrams_with_issues,
                'diagram_types': self.result.diagram_types,
                'error_count': self.result.error_count(),
                'warning_count': self.result.warning_count()
            },
            'errors': [e.to_dict() for e in self.result.errors],
            'warnings': [w.to_dict() for w in self.result.warnings]
        }
        print(json.dumps(output, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description='Check Mermaid diagram syntax in OVN-Kubernetes documentation',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('path', nargs='?', default='docs',
                       help='File or directory to check (default: docs/)')
    parser.add_argument('--all', action='store_true',
                       help='Check all documentation in docs/')
    parser.add_argument('--render', action='store_true',
                       help='Test rendering with mmdc (requires mermaid-cli)')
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
    checker = DiagramChecker(test_render=args.render)

    if args.render and not checker.has_mmdc:
        print("Warning: mermaid-cli (mmdc) not found. Skipping render tests.", file=sys.stderr)
        print("Install with: npm install -g @mermaid-js/mermaid-cli", file=sys.stderr)
        print()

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
