#!/usr/bin/env python3
# ABOUT: Runs one Cypher query against the runtime graph in a read-only session and prints the rows
# ABOUT: as JSON; Neo4j refuses any statement that would write, so the tool cannot change the graph.
"""Read-only Cypher for people and tools (such as an LLM) that should only read the graph.

Usage:
    NEO4J_PASSWORD=<pw> run_cypher_readonly.py [--neo4j-url URL] [--neo4j-user USER] 'MATCH ... RETURN ...'

The query runs in a session opened with READ access, inside a read
transaction: Neo4j rejects CREATE, MERGE, SET, DELETE and schema changes there.
Exit 0 with the rows as a JSON list on stdout; exit 1 with "error: ..." on
stderr when the query fails or is refused.
"""

import argparse
import json
import os
import sys
from typing import List, Optional, Sequence

from neo4j import READ_ACCESS, GraphDatabase
from neo4j.exceptions import Neo4jError


def read_rows(driver, query: str) -> List[dict]:
    """Return the rows of query, run in a read transaction of a READ session."""
    with driver.session(default_access_mode=READ_ACCESS) as session:
        return session.execute_read(lambda tx: [record.data() for record in tx.run(query)])


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("query", help="the Cypher query")
    parser.add_argument("--neo4j-url", default="bolt://localhost:7687")
    parser.add_argument("--neo4j-user", default="neo4j")
    args = parser.parse_args(argv)
    password = os.environ.get("NEO4J_PASSWORD")
    if not password:
        print("error: set NEO4J_PASSWORD", file=sys.stderr)
        return 1
    # Reason: server notifications (an unknown property, say) go to stderr as log lines that a
    # caller parsing the output cannot tell from errors; the rows are the whole answer.
    driver = GraphDatabase.driver(args.neo4j_url, auth=(args.neo4j_user, password),
                                  notifications_min_severity="OFF")
    try:
        rows = read_rows(driver, args.query)
    except Neo4jError as e:
        print(f"error: {e.code}: {e.message}", file=sys.stderr)
        return 1
    finally:
        driver.close()
    print(json.dumps(rows, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
