#!/usr/bin/env python3
# ABOUT: Loads Cypher statements (from a .cql file or from the extractors) into Neo4j,
# ABOUT: node statements first, then relationship statements; --dry-run only parses.
"""
Neo4j Loader - Load Cypher statements into Neo4j
=================================================
Loads Cypher statements from file or list into Neo4j database.

Usage:
    python3 load_to_neo4j.py --input runtime_graph.cql --dry-run
    python3 load_to_neo4j.py --input runtime_graph.cql --neo4j-url bolt://localhost:7687 \\
        --neo4j-password password
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import List, Tuple
from tqdm import tqdm

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def split_cypher_statements(text: str) -> List[str]:
    """
    Split Cypher text into single statements.

    Blank lines and lines starting with '//' are dropped. A statement ends at a
    line ending with ';'. Lines are joined with single spaces, so a statement
    must not rely on line breaks inside string literals. Text after the last
    ';' is kept as a final statement.
    """
    statements = []
    current_statement = []

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('//'):
            continue

        current_statement.append(line)
        if line.endswith(';'):
            statements.append(' '.join(current_statement))
            current_statement = []

    if current_statement:
        statements.append(' '.join(current_statement))

    return statements


def parse_cypher_file(file_path: Path) -> List[str]:
    """Read a .cql file and return its statements."""
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    return split_cypher_statements(file_path.read_text())


def order_statements(statements: List[str]) -> Tuple[List[str], List[str]]:
    """
    Split statements into (node statements, relationship statements).

    Relationship statements MATCH nodes created by node statements, so they
    must run afterwards. Each input string is split first, because the
    extractors emit their cross-references as one string holding several
    statements, and Neo4j runs only one statement per call.
    """
    node_statements = []
    relationship_statements = []

    for text in statements:
        for stmt in split_cypher_statements(text):
            if stmt.startswith('MATCH') or stmt.startswith('MERGE'):
                relationship_statements.append(stmt)
            else:
                # CREATE and any other statement type run with the nodes
                node_statements.append(stmt)

    return node_statements, relationship_statements


class Neo4jLoader:
    """Loads Cypher statements into Neo4j through a neo4j driver."""

    def __init__(self, driver):
        """
        Args:
            driver: an open neo4j driver (see connect()); the loader owns it
                    and closes it in close().
        """
        self.driver = driver
        self.stats = {
            'nodes_created': 0,
            'relationships_created': 0,
            'statements_executed': 0,
            'errors': 0
        }

    @classmethod
    def connect(cls, uri: str, user: str, password: str) -> 'Neo4jLoader':
        """Open a driver to Neo4j, verify connectivity and return a loader."""
        # Imported here so that parsing and --dry-run work without the driver package.
        from neo4j import GraphDatabase
        from neo4j.exceptions import ServiceUnavailable, AuthError

        driver = GraphDatabase.driver(uri, auth=(user, password))
        try:
            driver.verify_connectivity()
        except AuthError:
            logger.error("Authentication failed. Check username and password.")
            driver.close()
            raise
        except ServiceUnavailable:
            logger.error(f"Cannot connect to Neo4j at {uri}. Is Neo4j running?")
            driver.close()
            raise
        logger.info(f"Connected to Neo4j at {uri}")
        return cls(driver)

    def close(self):
        """Close Neo4j driver connection."""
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

    def load_cypher_file(self, file_path: Path, batch_size: int = 100):
        """
        Load Cypher statements from file.

        Note on Neo4j 5.x Index/Constraint Behavior:
            In Neo4j 5.x, creating a UNIQUE constraint automatically creates a backing index.
            If a regular index already exists on a property, attempting to create a unique
            constraint on that same property will fail with:
            "There already exists an index. A constraint cannot be created until the
             index has been dropped."

            Therefore call create_indexes() only for runtime data files, not before
            loading schema files containing UNIQUE constraints.
        """
        logger.info(f"Loading Cypher from file: {file_path}")
        statements = parse_cypher_file(file_path)
        logger.info(f"Parsed {len(statements)} Cypher statements from file")
        self.load_cypher_statements(statements, batch_size)

    def load_cypher_statements(self, statements: List[str], batch_size: int = 100):
        """Load a list of Cypher statements (or multi-statement strings) into Neo4j."""
        node_statements, relationship_statements = order_statements(statements)

        logger.info(f"  Node statements: {len(node_statements)}")
        logger.info(f"  Relationship statements: {len(relationship_statements)}")

        self._execute_batch(node_statements, "Creating nodes", batch_size)
        self._execute_batch(relationship_statements, "Creating relationships", batch_size)

        logger.info(f"✓ Loaded {len(node_statements) + len(relationship_statements)} statements")
        self._log_stats()

    def _execute_batch(self, statements: List[str], description: str, batch_size: int):
        """
        Execute statements in one session, one auto-commit call each.

        batch_size only sets the progress bar step. A failing statement is
        logged and counted in stats['errors']; the remaining statements still run.
        """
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
        """Run count queries to check graph consistency."""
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
  # Parse only: report statement counts, do not connect
  python3 load_to_neo4j.py --input runtime_data.cql --dry-run

  # Load schema file (with UNIQUE constraints) - SKIP auto-indexes
  python3 load_to_neo4j.py --input neo4j_schema.cql --skip-auto-indexes \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

  # Load runtime data file - auto-create indexes
  python3 load_to_neo4j.py --input runtime_data.cql \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

  # Clear database first (asks for confirmation), then load and validate
  python3 load_to_neo4j.py --input runtime_graph.cql --clear-first --validate \\
    --neo4j-url bolt://localhost:7687 --neo4j-user neo4j --neo4j-password password

Note on Neo4j 5.x:
  When loading schema files containing UNIQUE constraints, always use --skip-auto-indexes.
  In Neo4j 5.x, UNIQUE constraints implicitly create backing indexes. If regular indexes
  are created first, constraint creation will fail with "index already exists" error.
"""
    )
    parser.add_argument('--input', required=True, type=Path, help='Input Cypher file (.cql)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Parse the file and report statement counts without connecting to Neo4j')
    parser.add_argument('--neo4j-url', default='bolt://localhost:7687',
                        help='Neo4j connection URL (default: bolt://localhost:7687)')
    parser.add_argument('--neo4j-user', default='neo4j', help='Neo4j username (default: neo4j)')
    parser.add_argument('--neo4j-password', help='Neo4j password (required unless --dry-run)')
    parser.add_argument('--batch-size', type=int, default=100,
                        help='Statements per progress-bar step (default: 100)')
    parser.add_argument('--clear-first', action='store_true',
                        help='Clear database before loading (DESTRUCTIVE, asks for confirmation)')
    parser.add_argument('--validate', action='store_true', help='Run count queries after loading')
    parser.add_argument(
        '--skip-auto-indexes',
        action='store_true',
        help='Skip automatic index creation (use when loading schema files with UNIQUE constraints). '
             'In Neo4j 5.x, UNIQUE constraints implicitly create indexes, so pre-creating regular '
             'indexes will cause constraint creation to fail.'
    )
    parser.add_argument('--verbose', action='store_true', help='Enable verbose logging')

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    if args.dry_run:
        try:
            statements = parse_cypher_file(args.input)
        except FileNotFoundError as e:
            logger.error(str(e))
            sys.exit(1)
        node_statements, relationship_statements = order_statements(statements)
        print(f"{args.input}: {len(node_statements)} node statements, "
              f"{len(relationship_statements)} relationship statements (dry run, nothing loaded)")
        return

    if not args.neo4j_password:
        parser.error("--neo4j-password is required unless --dry-run is given")

    try:
        loader = Neo4jLoader.connect(args.neo4j_url, args.neo4j_user, args.neo4j_password)
    except Exception as e:
        logger.error(f"Failed to connect to Neo4j: {e}")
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

        try:
            loader.load_cypher_file(args.input, batch_size=args.batch_size)
        except FileNotFoundError as e:
            logger.error(str(e))
            sys.exit(1)

        if args.validate:
            loader.validate_graph()

        if loader.stats['errors'] > 0:
            logger.warning(f"⚠ Completed with {loader.stats['errors']} errors")
            sys.exit(1)
        logger.info("✓ Loading completed successfully")

    finally:
        loader.close()


if __name__ == '__main__':
    main()
