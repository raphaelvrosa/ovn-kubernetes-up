#!/usr/bin/env python3
"""
Neo4j Loader - Load Cypher statements into Neo4j
=================================================
Loads Cypher statements from file or list into Neo4j database.

Usage:
    python3 load_to_neo4j.py --input runtime_graph.cql --neo4j-url bolt://localhost:7687
"""

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import List, Optional
from tqdm import tqdm

try:
    from neo4j import GraphDatabase
    from neo4j.exceptions import ServiceUnavailable, AuthError
except ImportError:
    print("ERROR: neo4j package not installed. Install with: pip install neo4j")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class Neo4jLoader:
    """Loads Cypher statements into Neo4j database."""

    def __init__(self, uri: str, user: str, password: str):
        self.uri = uri
        self.user = user
        self.driver = None
        self.stats = {
            'nodes_created': 0,
            'relationships_created': 0,
            'statements_executed': 0,
            'errors': 0
        }

        try:
            self.driver = GraphDatabase.driver(uri, auth=(user, password))
            # Test connection
            self.driver.verify_connectivity()
            logger.info(f"Connected to Neo4j at {uri}")
        except AuthError:
            logger.error("Authentication failed. Check username and password.")
            raise
        except ServiceUnavailable:
            logger.error(f"Cannot connect to Neo4j at {uri}. Is Neo4j running?")
            raise
        except Exception as e:
            logger.error(f"Failed to connect to Neo4j: {e}")
            raise

    def close(self):
        """Close Neo4j driver connection."""
        if self.driver:
            self.driver.close()
            logger.debug("Neo4j connection closed")

    def clear_database(self):
        """Clear all nodes and relationships from database."""
        logger.warning("Clearing all data from Neo4j database...")

        with self.driver.session() as session:
            # Delete all relationships and nodes
            session.run("MATCH (n) DETACH DELETE n")
            logger.info("✓ Database cleared")

    def create_indexes(self):
        """Create indexes on key properties for query performance."""
        logger.info("Creating indexes...")

        indexes = [
            # K8s resources
            "CREATE INDEX pod_name_ns IF NOT EXISTS FOR (p:Pod) ON (p.namespace, p.name)",
            "CREATE INDEX service_name_ns IF NOT EXISTS FOR (s:Service) ON (s.namespace, s.name)",
            "CREATE INDEX namespace_name IF NOT EXISTS FOR (n:Namespace) ON (n.name)",

            # OVN NBDB
            "CREATE INDEX lsp_uuid IF NOT EXISTS FOR (lsp:LogicalSwitchPort) ON (lsp.uuid)",
            "CREATE INDEX lsp_name IF NOT EXISTS FOR (lsp:LogicalSwitchPort) ON (lsp.name)",
            "CREATE INDEX ls_uuid IF NOT EXISTS FOR (ls:LogicalSwitch) ON (ls.uuid)",
            "CREATE INDEX lr_uuid IF NOT EXISTS FOR (lr:LogicalRouter) ON (lr.uuid)",

            # OVN SBDB
            "CREATE INDEX pb_uuid IF NOT EXISTS FOR (pb:PortBinding) ON (pb.uuid)",
            "CREATE INDEX pb_logical_port IF NOT EXISTS FOR (pb:PortBinding) ON (pb.logical_port)",
            "CREATE INDEX chassis_uuid IF NOT EXISTS FOR (ch:Chassis) ON (ch.uuid)",
            "CREATE INDEX chassis_hostname IF NOT EXISTS FOR (ch:Chassis) ON (ch.hostname)",
            "CREATE INDEX dp_uuid IF NOT EXISTS FOR (dp:DatapathBinding) ON (dp.uuid)",
        ]

        with self.driver.session() as session:
            for index_query in tqdm(indexes, desc="Creating indexes"):
                try:
                    session.run(index_query)
                except Exception as e:
                    logger.warning(f"Failed to create index: {e}")

        logger.info(f"✓ Created {len(indexes)} indexes")

    def load_cypher_file(self, file_path: Path, batch_size: int = 100, create_indexes: bool = True):
        """
        Load Cypher statements from file.

        Args:
            file_path: Path to Cypher file
            batch_size: Number of statements to execute per batch
            create_indexes: Whether to auto-create indexes before loading (default: True)
                           Set to False when loading schema files that define their own
                           constraints, as Neo4j 5.x constraints implicitly create indexes

        Note on Neo4j 5.x Index/Constraint Behavior:
            In Neo4j 5.x, creating a UNIQUE constraint automatically creates a backing index.
            If a regular index already exists on a property, attempting to create a unique
            constraint on that same property will fail with:
            "There already exists an index. A constraint cannot be created until the
             index has been dropped."

            Therefore:
            - Use create_indexes=True (default) for runtime data files
            - Use create_indexes=False for schema files containing UNIQUE constraints
        """
        logger.info(f"Loading Cypher from file: {file_path}")

        if not file_path.exists():
            logger.error(f"File not found: {file_path}")
            raise FileNotFoundError(f"File not found: {file_path}")

        # Read and parse Cypher statements
        statements = []
        current_statement = []

        with open(file_path, 'r') as f:
            for line in f:
                line = line.strip()

                # Skip comments and empty lines
                if not line or line.startswith('//'):
                    continue

                current_statement.append(line)

                # Statement ends with semicolon
                if line.endswith(';'):
                    statement = ' '.join(current_statement)
                    statements.append(statement)
                    current_statement = []

        logger.info(f"Parsed {len(statements)} Cypher statements from file")

        # Load statements
        self.load_cypher_statements(statements, batch_size)

    def load_cypher_statements(self, statements: List[str], batch_size: int = 100):
        """Load list of Cypher statements into Neo4j."""
        logger.info(f"Loading {len(statements)} Cypher statements...")

        # Split into CREATE and MATCH statements
        create_statements = []
        match_statements = []

        for stmt in statements:
            if stmt.strip().startswith('CREATE'):
                create_statements.append(stmt)
            elif stmt.strip().startswith('MATCH') or stmt.strip().startswith('MERGE'):
                match_statements.append(stmt)
            else:
                # Unknown statement type - treat as CREATE
                create_statements.append(stmt)

        logger.info(f"  CREATE statements: {len(create_statements)}")
        logger.info(f"  MATCH/MERGE statements: {len(match_statements)}")

        # Execute CREATE statements first (nodes)
        self._execute_batch(create_statements, "Creating nodes", batch_size)

        # Execute MATCH/MERGE statements (relationships)
        self._execute_batch(match_statements, "Creating relationships", batch_size)

        logger.info(f"✓ Loaded {len(statements)} statements")
        self._log_stats()

    def _execute_batch(self, statements: List[str], description: str, batch_size: int):
        """Execute statements in batches."""
        if not statements:
            return

        with self.driver.session() as session:
            for i in tqdm(range(0, len(statements), batch_size), desc=description):
                batch = statements[i:i+batch_size]

                for stmt in batch:
                    try:
                        result = session.run(stmt)
                        summary = result.consume()

                        # Update stats
                        self.stats['nodes_created'] += summary.counters.nodes_created
                        self.stats['relationships_created'] += summary.counters.relationships_created
                        self.stats['statements_executed'] += 1

                    except Exception as e:
                        logger.error(f"Failed to execute statement: {e}")
                        logger.debug(f"Statement: {stmt[:100]}...")
                        self.stats['errors'] += 1

    def _log_stats(self):
        """Log loading statistics."""
        logger.info("=" * 60)
        logger.info("Neo4j Loading Statistics:")
        logger.info(f"  Statements executed: {self.stats['statements_executed']}")
        logger.info(f"  Nodes created: {self.stats['nodes_created']}")
        logger.info(f"  Relationships created: {self.stats['relationships_created']}")
        logger.info(f"  Errors: {self.stats['errors']}")
        logger.info("=" * 60)

    def validate_graph(self):
        """Run validation queries to check graph consistency."""
        logger.info("Validating knowledge graph...")

        validations = [
            ("Total nodes", "MATCH (n) RETURN count(n) as count"),
            ("Total relationships", "MATCH ()-[r]->() RETURN count(r) as count"),
            ("Pods", "MATCH (p:Pod) RETURN count(p) as count"),
            ("Logical Switch Ports", "MATCH (lsp:LogicalSwitchPort) RETURN count(lsp) as count"),
            ("Port Bindings", "MATCH (pb:PortBinding) RETURN count(pb) as count"),
            ("Chassis", "MATCH (ch:Chassis) RETURN count(ch) as count"),
            ("Orphaned LSPs (no pod)", "MATCH (lsp:LogicalSwitchPort) WHERE NOT (lsp)<-[:MAPPED_TO]-(:Pod) RETURN count(lsp) as count"),
            ("Orphaned PortBindings (no LSP)", "MATCH (pb:PortBinding) WHERE NOT (pb)-[:BINDS]->(:LogicalSwitchPort) RETURN count(pb) as count"),
        ]

        logger.info("Validation Results:")
        with self.driver.session() as session:
            for name, query in validations:
                try:
                    result = session.run(query)
                    count = result.single()['count']
                    logger.info(f"  {name}: {count}")
                except Exception as e:
                    logger.warning(f"  {name}: Failed - {e}")

        logger.info("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description='Load Cypher statements into Neo4j database',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Load schema file (with UNIQUE constraints) - SKIP auto-indexes
  python3 load_to_neo4j.py --input neo4j_schema.cql --skip-auto-indexes \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

  # Load runtime data file - auto-create indexes
  python3 load_to_neo4j.py --input runtime_data.cql \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

  # Clear database first, then load
  python3 load_to_neo4j.py --input runtime_graph.cql --clear-first \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

  # Load and validate
  python3 load_to_neo4j.py --input runtime_graph.cql --validate \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

Note on Neo4j 5.x:
  When loading schema files containing UNIQUE constraints, always use --skip-auto-indexes.
  In Neo4j 5.x, UNIQUE constraints implicitly create backing indexes. If regular indexes
  are created first, constraint creation will fail with "index already exists" error.
"""
    )
    parser.add_argument(
        '--input',
        required=True,
        type=Path,
        help='Input Cypher file (.cql)'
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
        required=True,
        help='Neo4j password'
    )
    parser.add_argument(
        '--batch-size',
        type=int,
        default=100,
        help='Batch size for loading statements (default: 100)'
    )
    parser.add_argument(
        '--clear-first',
        action='store_true',
        help='Clear database before loading (DESTRUCTIVE!)'
    )
    parser.add_argument(
        '--validate',
        action='store_true',
        help='Run validation queries after loading'
    )
    parser.add_argument(
        '--skip-auto-indexes',
        action='store_true',
        help='Skip automatic index creation (use when loading schema files with UNIQUE constraints). '
             'In Neo4j 5.x, UNIQUE constraints implicitly create indexes, so pre-creating regular '
             'indexes will cause constraint creation to fail.'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    # Create loader
    try:
        loader = Neo4jLoader(
            uri=args.neo4j_url,
            user=args.neo4j_user,
            password=args.neo4j_password
        )
    except Exception:
        sys.exit(1)

    try:
        # Clear database if requested
        if args.clear_first:
            response = input("⚠️  This will DELETE ALL DATA in Neo4j. Continue? (yes/no): ")
            if response.lower() != 'yes':
                logger.info("Aborted")
                sys.exit(0)
            loader.clear_database()

        # Create indexes (unless skipped for schema files)
        if not args.skip_auto_indexes:
            loader.create_indexes()
        else:
            logger.info("Skipping automatic index creation (--skip-auto-indexes specified)")
            logger.info("Note: Schema file should define its own constraints/indexes")

        # Load Cypher file
        loader.load_cypher_file(args.input, batch_size=args.batch_size, create_indexes=not args.skip_auto_indexes)

        # Validate if requested
        if args.validate:
            loader.validate_graph()

        # Check for errors
        if loader.stats['errors'] > 0:
            logger.warning(f"⚠ Completed with {loader.stats['errors']} errors")
            sys.exit(1)
        else:
            logger.info("✓ Loading completed successfully")

    finally:
        loader.close()


if __name__ == '__main__':
    main()
