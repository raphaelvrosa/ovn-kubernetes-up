#!/usr/bin/env python3
# ABOUT: Shared command-line entry point for the must-gather extractors: runs one
# ABOUT: extractor over a must-gather directory and writes its Cypher statements to a file.

import argparse
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def run_extractor_cli(extractor_cls, description: str, title: str):
    """
    Parse --input/--output/--verbose, run extractor_cls(input).extract_all()
    and write the statements to --output. Exits 1 when the input is not a
    directory or the extractor counted errors.
    """
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--input', required=True, type=Path, help='Path to must-gather directory')
    parser.add_argument('--output', required=True, type=Path,
                        help='Output file for Cypher statements (.cql)')
    parser.add_argument('--verbose', action='store_true', help='Enable verbose logging')
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if not args.input.is_dir():
        logger.error(f"Must-gather path is not a directory: {args.input}")
        sys.exit(1)

    extractor = extractor_cls(args.input)
    statements = extractor.extract_all()

    logger.info(f"Writing Cypher statements to: {args.output}")
    with open(args.output, 'w') as f:
        f.write(f"// {title}\n")
        f.write(f"// Source: {args.input}\n")
        f.write("//\n\n")
        for statement in statements:
            f.write(statement)
            f.write("\n\n")

    logger.info(f"✓ Wrote {len(statements)} Cypher statements to {args.output}")

    if extractor.stats.get('errors', 0) > 0:
        logger.warning(f"⚠ Completed with {extractor.stats['errors']} errors")
        sys.exit(1)
