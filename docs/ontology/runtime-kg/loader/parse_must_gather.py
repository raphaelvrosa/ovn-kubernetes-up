#!/usr/bin/env python3
# ABOUT: Runs every extractor (Kubernetes, OVN NBDB/SBDB, UDN, routing, controllers) over a must-gather
# ABOUT: and writes the Cypher statements to a file or loads them into Neo4j with the loader.
"""
Must-Gather Parser - Orchestrates all extractors
================================================
Orchestrates the K8s, OVN NBDB, OVN SBDB, UDN, route advertisement and EVPN, and
controller extractors to generate the knowledge graph. The controller extractor
reads the ontology of this repository (docs/ontology/schema/merged/ovnk-merged.ttl).

Usage:
    python3 parse_must_gather.py --input /path/to/must-gather --output runtime_graph.cql
    python3 parse_must_gather.py --input /path/to/must-gather --load-to-neo4j --neo4j-url bolt://localhost:7687
"""

import argparse
import logging
import sys
import tempfile
from pathlib import Path
from typing import List, Dict, Optional
from tqdm import tqdm

# Add parent directory to import extractors
sys.path.insert(0, str(Path(__file__).parent.parent))

from extractors.extract_k8s_resources import K8sResourceExtractor
from extractors.extract_ovn_nbdb import OVNNBDBExtractor
from extractors.extract_ovn_sbdb import OVNSBDBExtractor
from extractors.extract_udn import UDNExtractor
from extractors.extract_routing import RoutingExtractor
from extractors.extract_controllers import ControllerExtractor
from loader.load_to_neo4j import Neo4jLoader

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class MustGatherParser:
    """Orchestrates extraction of all resources from must-gather."""

    def __init__(self, must_gather_path: Path):
        self.must_gather_path = must_gather_path
        self.cypher_statements = []
        self.stats = {
            'k8s': {},
            'nbdb': {},
            'sbdb': {},
            'udn': {},
            'routing': {},
            'controllers': {},
            'total_statements': 0,
            'total_errors': 0
        }

    def parse_all(self) -> List[str]:
        """Parse all resources from must-gather and return Cypher statements."""
        logger.info(f"Parsing must-gather: {self.must_gather_path}")

        # Detect must-gather structure
        if not self._validate_must_gather():
            logger.error("Invalid must-gather directory structure")
            sys.exit(1)

        # Run extractors with progress bar
        extractors = [
            ("Kubernetes Resources", self._extract_k8s),
            ("OVN Northbound DB", self._extract_nbdb),
            ("OVN Southbound DB", self._extract_sbdb),
            ("User Defined Networks", self._extract_udn),
            ("Route Advertisements and EVPN", self._extract_routing),
            ("Controllers", self._extract_controllers),
        ]

        with tqdm(total=len(extractors), desc="Extracting resources") as pbar:
            for name, extractor_func in extractors:
                pbar.set_description(f"Extracting {name}")
                try:
                    extractor_func()
                except Exception as e:
                    logger.error(f"Error extracting {name}: {e}")
                    self.stats['total_errors'] += 1
                pbar.update(1)

        self.stats['total_statements'] = len(self.cypher_statements)

        logger.info(f"Extraction complete. Generated {len(self.cypher_statements)} Cypher statements")
        self._log_summary()

        return self.cypher_statements

    def _validate_must_gather(self) -> bool:
        """
        Validate must-gather directory structure with auto-detection of nested paths.

        Must-gather archives often have nested structure:
          must-gather.local.*/
            quay-io-openshift-origin-must-gather-sha256-*/
              namespaces/
              cluster-scoped-resources/
              network_logs/

        This method auto-detects and suggests the correct inner path.
        """
        if not self.must_gather_path.exists():
            logger.error(f"❌ Path does not exist: {self.must_gather_path}")
            logger.error("   Check that the must-gather archive has been extracted")
            return False

        if not self.must_gather_path.is_dir():
            logger.error(f"❌ Path is not a directory: {self.must_gather_path}")

            # Check if it's a tarball that needs extraction
            if self.must_gather_path.suffix in ['.gz', '.tar', '.tgz', '.bz2']:
                logger.error("   This appears to be a compressed archive")
                logger.error("   Please extract it first:")
                logger.error(f"     tar -xzf {self.must_gather_path}")
            return False

        # Expected must-gather directories
        expected_dirs = {
            "namespaces": "Kubernetes resources (pods, services, etc.)",
            "cluster-scoped-resources": "Cluster-wide resources (nodes, CRDs)",
            "network_logs": "OVN NBDB/SBDB dumps"
        }

        # Check if expected directories exist at current path
        found_dirs = {name: (self.must_gather_path / name).exists() for name in expected_dirs}

        if any(found_dirs.values()):
            # Found expected structure at this level
            missing = [name for name, exists in found_dirs.items() if not exists]
            if missing:
                logger.warning(f"⚠️  Must-gather may be incomplete - missing directories: {', '.join(missing)}")
                logger.warning("   This is OK if your cluster has no relevant resources in these directories")
            return True

        # Expected dirs not found - check for nested structure
        logger.warning(f"⚠️  Expected directories not found at: {self.must_gather_path}")
        logger.info("🔍 Checking for nested must-gather structure...")

        nested_path = self._find_nested_must_gather(self.must_gather_path)

        if nested_path:
            logger.error(f"❌ Must-gather data found in nested directory:")
            logger.error(f"   {nested_path}")
            logger.error("")
            logger.error(f"   Please run the command again with the correct path:")
            logger.error(f"   python3 {sys.argv[0]} --input {nested_path} ...")
            return False

        # No nested structure found - directory is invalid
        logger.error("❌ This does not appear to be a valid must-gather directory")
        logger.error(f"   Expected to find one of: {', '.join(expected_dirs.keys())}")
        logger.error("")
        logger.error("   Valid must-gather directory should contain:")
        for name, desc in expected_dirs.items():
            logger.error(f"     - {name}/  ({desc})")
        logger.error("")
        logger.error("   If you extracted a must-gather, check the directory structure:")
        logger.error(f"     ls -la {self.must_gather_path}")

        return False

    def _find_nested_must_gather(self, base_path: Path) -> Optional[Path]:
        """
        Search for nested must-gather directories.

        Common patterns:
          must-gather.local.*/quay-io-*-must-gather-sha256-*/
          must-gather/timestamp/

        Returns path to inner directory containing expected dirs, or None.
        """
        expected_dirs = ["namespaces", "cluster-scoped-resources", "network_logs"]

        # Search up to 2 levels deep
        for depth in range(1, 3):
            for item in base_path.rglob('*' if depth == 1 else '**/*'):
                if not item.is_dir():
                    continue

                # Check if this directory contains expected must-gather structure
                if any((item / expected_dir).exists() for expected_dir in expected_dirs):
                    return item

                # Don't search too deep (performance)
                if item.relative_to(base_path).parts.__len__() >= 2:
                    break

        return None

    def _extract_k8s(self):
        """Extract Kubernetes resources."""
        logger.info("Extracting Kubernetes resources...")

        extractor = K8sResourceExtractor(self.must_gather_path)
        statements = extractor.extract_all()

        self.cypher_statements.extend(statements)
        self.stats['k8s'] = extractor.stats

        logger.info(f"K8s extraction: {len(statements)} statements, {extractor.stats.get('errors', 0)} errors")

    def _extract_nbdb(self):
        """Extract OVN Northbound DB resources."""
        logger.info("Extracting OVN NBDB resources...")

        extractor = OVNNBDBExtractor(self.must_gather_path)
        statements = extractor.extract_all()

        self.cypher_statements.extend(statements)
        self.stats['nbdb'] = extractor.stats

        logger.info(f"NBDB extraction: {len(statements)} statements, {extractor.stats.get('errors', 0)} errors")

    def _extract_sbdb(self):
        """Extract OVN Southbound DB resources."""
        logger.info("Extracting OVN SBDB resources...")

        extractor = OVNSBDBExtractor(self.must_gather_path)
        statements = extractor.extract_all()

        self.cypher_statements.extend(statements)
        self.stats['sbdb'] = extractor.stats

        logger.info(f"SBDB extraction: {len(statements)} statements, {extractor.stats.get('errors', 0)} errors")

    def _extract_udn(self):
        """Extract UserDefinedNetwork, ClusterUserDefinedNetwork and NAD resources."""
        logger.info("Extracting User Defined Network resources...")

        extractor = UDNExtractor(self.must_gather_path)
        statements = extractor.extract_all()

        self.cypher_statements.extend(statements)
        self.stats['udn'] = extractor.stats

        logger.info(f"UDN extraction: {len(statements)} statements, {extractor.stats.get('errors', 0)} errors")

    def _extract_routing(self):
        """Extract RouteAdvertisements, frr-k8s and VTEP resources."""
        logger.info("Extracting route advertisement and EVPN resources...")

        extractor = RoutingExtractor(self.must_gather_path)
        statements = extractor.extract_all()

        self.cypher_statements.extend(statements)
        self.stats['routing'] = extractor.stats

        logger.info(f"Routing extraction: {len(statements)} statements, {extractor.stats.get('errors', 0)} errors")

    def _extract_controllers(self):
        """Add the controllers of the ontology and link OVN rows to the ones that write them."""
        logger.info("Extracting controllers from the ontology...")

        extractor = ControllerExtractor()
        statements = extractor.extract_all()

        self.cypher_statements.extend(statements)
        self.stats['controllers'] = extractor.stats

        logger.info(f"Controller extraction: {len(statements)} statements, {extractor.stats.get('errors', 0)} errors")

    def _log_summary(self):
        """Log extraction summary."""
        logger.info("=" * 60)
        logger.info("Extraction Summary:")
        logger.info(f"  Total Cypher statements: {self.stats['total_statements']}")
        logger.info(f"  Total errors: {self.stats['total_errors']}")
        logger.info("")

        logger.info("Kubernetes Resources:")
        for resource_type, count in self.stats['k8s'].items():
            if resource_type != 'errors' and count > 0:
                logger.info(f"  {resource_type.capitalize()}: {count}")

        logger.info("")
        logger.info("OVN NBDB Resources:")
        for resource_type, count in self.stats['nbdb'].items():
            if resource_type != 'errors' and count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")

        logger.info("")
        logger.info("OVN SBDB Resources:")
        for resource_type, count in self.stats['sbdb'].items():
            if resource_type != 'errors' and count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")

        logger.info("")
        logger.info("User Defined Networks:")
        for resource_type, count in self.stats['udn'].items():
            if resource_type != 'errors' and count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")

        logger.info("")
        logger.info("Route Advertisements and EVPN:")
        for resource_type, count in self.stats['routing'].items():
            if resource_type != 'errors' and count > 0:
                logger.info(f"  {resource_type.replace('_', ' ').title()}: {count}")

        logger.info("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description='Parse must-gather and generate Neo4j knowledge graph',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Extract to Cypher file
  python3 parse_must_gather.py --input /path/to/must-gather --output runtime_graph.cql

  # Extract and load to Neo4j
  python3 parse_must_gather.py --input /path/to/must-gather --load-to-neo4j \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

  # Extract to stdout (pipe to cypher-shell)
  python3 parse_must_gather.py --input /path/to/must-gather --output - | \\
    cypher-shell -u neo4j -p password
"""
    )
    parser.add_argument(
        '--input',
        required=True,
        type=Path,
        help='Path to must-gather directory'
    )
    parser.add_argument(
        '--output',
        type=Path,
        help='Output file for Cypher statements (.cql). Use "-" for stdout.'
    )
    parser.add_argument(
        '--load-to-neo4j',
        action='store_true',
        help='Load Cypher statements directly into Neo4j'
    )
    parser.add_argument(
        '--neo4j-url',
        default='bolt://localhost:7687',
        help='Neo4j connection URL (default: bolt://localhost:7687)'
    )
    parser.add_argument(
        '--neo4j-user',
        default='neo4j',
        help='Neo4j username (default: neo4j)'
    )
    parser.add_argument(
        '--neo4j-password',
        help='Neo4j password (required if --load-to-neo4j)'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    # Validate arguments
    if not args.output and not args.load_to_neo4j:
        parser.error("Either --output or --load-to-neo4j must be specified")

    if args.load_to_neo4j and not args.neo4j_password:
        parser.error("--neo4j-password required when using --load-to-neo4j")

    # Parse must-gather
    mg_parser = MustGatherParser(args.input)
    cypher_statements = mg_parser.parse_all()

    # Write output file if requested
    if args.output:
        if str(args.output) == '-':
            # Write to stdout
            for statement in cypher_statements:
                print(statement)
                print()
        else:
            logger.info(f"Writing Cypher statements to: {args.output}")
            with open(args.output, 'w') as f:
                f.write("// Runtime Knowledge Graph\n")
                f.write(f"// Source: {args.input}\n")
                f.write(f"// Generated by: parse_must_gather.py\n")
                f.write("//\n\n")

                for statement in cypher_statements:
                    f.write(statement)
                    f.write("\n\n")

            logger.info(f"✓ Successfully wrote {len(cypher_statements)} Cypher statements")
            logger.info(f"✓ Output file: {args.output}")

    # Load to Neo4j if requested
    if args.load_to_neo4j:
        logger.info("Loading Cypher statements into Neo4j...")

        try:
            loader = Neo4jLoader.connect(args.neo4j_url, args.neo4j_user, args.neo4j_password)
        except Exception as e:
            logger.error(f"Failed to connect to Neo4j: {e}")
            sys.exit(1)

        try:
            loader.load_cypher_statements(cypher_statements)
            logger.info("✓ Successfully loaded data into Neo4j")
        except Exception as e:
            logger.error(f"Failed to load data into Neo4j: {e}")
            sys.exit(1)
        finally:
            loader.close()

    # Exit with error code if there were errors
    if mg_parser.stats['total_errors'] > 0:
        logger.warning(f"⚠ Completed with {mg_parser.stats['total_errors']} errors")
        sys.exit(1)
    else:
        logger.info("✓ Parsing completed successfully with no errors")


if __name__ == '__main__':
    main()
