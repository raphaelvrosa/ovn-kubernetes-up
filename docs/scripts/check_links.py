#!/usr/bin/env python3
"""Simple internal markdown link checker for OVN-Kubernetes documentation."""

import os
import re
from pathlib import Path
from collections import defaultdict

def extract_md_links(file_path):
    """Extract markdown links from a file."""
    with open(file_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Match [text](path.md) or [text](path.md#anchor)
    pattern = r'\[([^\]]+)\]\(([^\)]+\.md[^\)]*)\)'
    matches = re.findall(pattern, content)

    links = []
    for text, link in matches:
        # Skip external links
        if link.startswith('http://') or link.startswith('https://'):
            continue

        # Remove anchor
        link_path = link.split('#')[0]
        links.append((text, link_path, link))

    return links

def resolve_link(source_file, link_path):
    """Resolve relative link to absolute path."""
    source_dir = os.path.dirname(source_file)

    if link_path.startswith('/'):
        # Absolute from repo root
        target = os.path.join('docs', link_path.lstrip('/'))
    else:
        # Relative to source file
        target = os.path.join(source_dir, link_path)

    # Normalize path
    target = os.path.normpath(target)
    return target

def main():
    docs_dir = Path('docs')

    all_links = []
    broken_links = []
    valid_links = []

    print("Scanning markdown files...")
    md_files = list(docs_dir.rglob('*.md'))
    print(f"Found {len(md_files)} markdown files")

    print("Extracting links...")
    for md_file in md_files:
        links = extract_md_links(md_file)
        for text, link_path, full_link in links:
            target = resolve_link(md_file, link_path)
            all_links.append((str(md_file), text, link_path, target, full_link))

    print(f"Found {len(all_links)} internal markdown links")

    print("Validating links...")
    for source, text, link_path, target, full_link in all_links:
        if os.path.exists(target):
            valid_links.append((source, text, target))
        else:
            broken_links.append((source, text, link_path, target, full_link))

    # Print summary
    print(f"\n{'='*60}")
    print(f"VALIDATION SUMMARY")
    print(f"{'='*60}")
    print(f"Total links:  {len(all_links)}")
    print(f"Valid links:  {len(valid_links)} ({len(valid_links)*100//len(all_links) if all_links else 0}%)")
    print(f"Broken links: {len(broken_links)} ({len(broken_links)*100//len(all_links) if all_links else 0}%)")
    print(f"{'='*60}\n")

    if broken_links:
        print(f"BROKEN LINKS ({len(broken_links)}):\n")

        # Group by source file
        by_file = defaultdict(list)
        for source, text, link_path, target, full_link in broken_links:
            by_file[source].append((text, link_path, target))

        for source in sorted(by_file.keys()):
            print(f"\n{source}:")
            for text, link_path, target in by_file[source]:
                print(f"  ❌ [{text}]({link_path})")
                print(f"     Target: {target} (NOT FOUND)")

    # Write report
    report_path = 'docs/revision/LINK_VALIDATION_REPORT.md'
    with open(report_path, 'w') as f:
        f.write(f"# Link Validation Report\n\n")
        f.write(f"**Generated**: 2026-06-30\n\n")
        f.write(f"## Summary\n\n")
        f.write(f"| Metric | Count | Percentage |\n")
        f.write(f"|--------|-------|------------|\n")
        f.write(f"| Total Links | {len(all_links)} | 100% |\n")
        f.write(f"| Valid Links | {len(valid_links)} | {len(valid_links)*100//len(all_links) if all_links else 0}% |\n")
        f.write(f"| Broken Links | {len(broken_links)} | {len(broken_links)*100//len(all_links) if all_links else 0}% |\n\n")

        if broken_links:
            f.write(f"## Broken Links ({len(broken_links)})\n\n")
            for source in sorted(by_file.keys()):
                short_source = source.replace('docs/', '')
                f.write(f"\n### {short_source}\n\n")
                for text, link_path, target in by_file[source]:
                    f.write(f"- ❌ `[{text}]({link_path})`\n")
                    f.write(f"  - Target: `{target}` (NOT FOUND)\n")
        else:
            f.write(f"## Status\n\n")
            f.write(f"✅ **All internal links are valid!**\n")

    print(f"\nReport written to: {report_path}")

    return len(broken_links)

if __name__ == '__main__':
    exit(main())
