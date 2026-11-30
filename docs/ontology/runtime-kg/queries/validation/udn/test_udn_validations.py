#!/usr/bin/env python3
"""
Test UDN Validation Queries
============================
Run all UDN validation queries and display results.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from neo4j import GraphDatabase
from queries.validation.udn import (
    Layer3UDNMustHaveRouterValidation,
    UDNMustHaveNADValidation,
    UDNSubnetsMustNotOverlapValidation,
    TransitSwitchRequiredMultiNodeValidation
)


def main():
    # Connect to Neo4j
    driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "password"))

    print("=" * 80)
    print("UDN VALIDATION TESTS")
    print("=" * 80)

    with driver.session() as session:
        # Test each validation query
        validations = [
            Layer3UDNMustHaveRouterValidation(session),
            UDNMustHaveNADValidation(session),
            UDNSubnetsMustNotOverlapValidation(session),
            TransitSwitchRequiredMultiNodeValidation(session),
        ]

        for validation in validations:
            print(f"\n{'-' * 80}")
            print(f"Validation: {validation.name}")
            print(f"Description: {validation.description}")
            print(f"Severity: {validation.severity}")
            print(f"{'-' * 80}")

            try:
                result = validation.execute()

                print(f"Status: {result.status}")
                print(f"Violations: {result.violations}")
                print(f"Execution Time: {result.execution_time_ms:.2f}ms")

                if result.error:
                    print(f"ERROR: {result.error}")
                elif result.violations > 0:
                    print(f"\nViolation Details:")
                    for i, detail in enumerate(result.details, 1):
                        print(f"\n  {i}. {detail.issue}")
                        if detail.resource_type and detail.resource_name:
                            print(f"     Resource: {detail.resource_type}/{detail.resource_name}")
                        if detail.namespace:
                            print(f"     Namespace: {detail.namespace}")
                        if detail.metadata:
                            print(f"     Metadata: {detail.metadata}")
                else:
                    print("✓ No violations found")

            except Exception as e:
                print(f"EXECUTION ERROR: {e}")
                import traceback
                traceback.print_exc()

    print("\n" + "=" * 80)
    print("UDN VALIDATION TESTS COMPLETE")
    print("=" * 80)

    driver.close()


if __name__ == "__main__":
    main()
