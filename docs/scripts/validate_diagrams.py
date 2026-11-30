#!/usr/bin/env python3
"""
Validate Mermaid diagrams in documentation.

Checks:
1. Mermaid syntax is valid (basic validation)
2. No deprecated Central Mode references in diagrams
3. Proper use of styling classes
"""

import os
import re
import sys
from pathlib import Path

# Deprecated terms that should not appear in diagrams
DEPRECATED_TERMS = [
    "ovnkube-master",
    "centralized database",
    "RAFT cluster",
    "central mode",
]

# Required terms for Interconnect Mode diagrams
REQUIRED_CONTEXT = {
    "Local NBDB",
    "Local SBDB",
    "Standalone",
    "Zone Controller",
}

def extract_mermaid_blocks(file_path):
    """Extract all Mermaid diagram blocks from a markdown file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Find all ```mermaid ... ``` blocks
    pattern = r'```mermaid\n(.*?)\n```'
    blocks = re.findall(pattern, content, re.DOTALL)
    return blocks

def validate_diagram(diagram_text, file_path):
    """Validate a single Mermaid diagram."""
    errors = []
    warnings = []

    # Check for deprecated terms
    for term in DEPRECATED_TERMS:
        if term.lower() in diagram_text.lower():
            errors.append(f"Found deprecated term '{term}' in diagram")

    # Check for basic Mermaid syntax
    first_line = diagram_text.strip().split('\n')[0]
    valid_start = any(first_line.startswith(prefix) for prefix in [
        'graph', 'sequenceDiagram', 'classDiagram', 'stateDiagram',
        'erDiagram', 'gantt', 'pie', 'flowchart'
    ])

    if not valid_start:
        errors.append(f"Diagram does not start with valid Mermaid syntax: {first_line}")

    # Check for proper subgraph usage (Interconnect Mode should use subgraphs for zones/nodes)
    if 'graph' in first_line and 'ovnkube-controller' in diagram_text.lower():
        if 'subgraph' not in diagram_text.lower():
            warnings.append("Consider using subgraphs for zone/node grouping in Interconnect Mode diagrams")

    # Check for styling
    if 'classDef' not in diagram_text and 'style' not in diagram_text:
        warnings.append("No styling defined. Consider adding classDef or style for better visualization")

    return errors, warnings

def main():
    """Main validation function."""
    docs_dir = Path(__file__).parent.parent
    architecture_dir = docs_dir / 'architecture'

    if not architecture_dir.exists():
        print(f"Architecture directory not found: {architecture_dir}")
        return 0

    total_diagrams = 0
    total_errors = 0
    total_warnings = 0

    # Find all markdown files in architecture directory
    md_files = list(architecture_dir.rglob('*.md'))

    for md_file in md_files:
        diagrams = extract_mermaid_blocks(md_file)

        if not diagrams:
            continue

        rel_path = md_file.relative_to(docs_dir)

        for i, diagram in enumerate(diagrams):
            total_diagrams += 1
            errors, warnings = validate_diagram(diagram, rel_path)

            if errors:
                print(f"\n❌ ERRORS in {rel_path} (diagram {i+1}):")
                for error in errors:
                    print(f"  - {error}")
                total_errors += len(errors)

            if warnings:
                print(f"\n⚠️  WARNINGS in {rel_path} (diagram {i+1}):")
                for warning in warnings:
                    print(f"  - {warning}")
                total_warnings += len(warnings)

    print(f"\n{'='*80}")
    print(f"Validation Summary:")
    print(f"  Total diagrams checked: {total_diagrams}")
    print(f"  Errors found: {total_errors}")
    print(f"  Warnings found: {total_warnings}")
    print(f"{'='*80}\n")

    # Return non-zero exit code if errors found
    return 1 if total_errors > 0 else 0

if __name__ == '__main__':
    sys.exit(main())
