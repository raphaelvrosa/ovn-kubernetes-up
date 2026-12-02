#!/usr/bin/env python3
# ABOUT: Base classes for validation queries: a Cypher check plus parsing of its rows into
# ABOUT: violations, with PASS/FAIL/ERROR results.
"""
Validation Query Base Classes
==============================
Foundation classes for OVN-Kubernetes cluster validation queries.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
import time


@dataclass
class ViolationDetail:
    """Details about a specific violation."""
    issue: str
    resource_type: str = ""
    resource_name: str = ""
    resource_uuid: str = ""
    namespace: str = ""
    remediation: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "issue": self.issue,
            "resource_type": self.resource_type,
            "resource_name": self.resource_name,
            "resource_uuid": self.resource_uuid,
            "namespace": self.namespace,
            "remediation": self.remediation,
            "metadata": self.metadata
        }


@dataclass
class ValidationResult:
    """Result of a validation query execution."""
    query: str
    status: str  # PASS, FAIL, ERROR
    violations: int
    severity: str  # WARNING, CRITICAL
    category: str  # invariant, consistency, performance, security
    execution_time_ms: float
    details: List[ViolationDetail] = field(default_factory=list)
    error: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "query": self.query,
            "status": self.status,
            "violations": self.violations,
            "severity": self.severity,
            "category": self.category,
            "execution_time_ms": self.execution_time_ms,
            "details": [d.to_dict() for d in self.details],
            "error": self.error,
            "timestamp": self.timestamp
        }


class ValidationQuery(ABC):
    """
    Base class for all validation queries.

    A validation query checks a specific invariant or consistency rule
    and returns violations if the cluster state doesn't satisfy the rule.
    """

    def __init__(self, neo4j_session):
        """
        Initialize validation query.

        Args:
            neo4j_session: Neo4j driver session for executing Cypher queries
        """
        self.session = neo4j_session
        self.name = self.__class__.__name__.replace("Validation", "").lower()
        self.description = ""
        self.severity = "WARNING"  # WARNING, CRITICAL
        self.category = "invariant"  # invariant, consistency, performance, security
        self.remediation_template = ""
        self.timeout_seconds = 60
        self.threshold = 0  # Max violations before triggering alert (0 = any violation)

    @abstractmethod
    def get_query_string(self) -> str:
        """
        Return the Cypher query string.

        Returns:
            Cypher query that detects violations
        """
        pass

    @abstractmethod
    def parse_results(self, cypher_results) -> List[ViolationDetail]:
        """
        Parse Cypher query results into violation details.

        Args:
            cypher_results: Results from Neo4j query execution

        Returns:
            List of ViolationDetail objects
        """
        pass

    def execute(self) -> ValidationResult:
        """
        Execute the validation query.

        Returns:
            ValidationResult with violations found (if any)
        """
        start_time = time.time()

        try:
            # Execute Cypher query
            query_string = self.get_query_string()
            result = self.session.run(query_string)

            # Parse results into violations
            violations = self.parse_results(result)

            # Calculate execution time
            execution_time_ms = (time.time() - start_time) * 1000

            # Determine status
            if len(violations) == 0:
                status = "PASS"
            elif self.threshold == 0 or len(violations) > self.threshold:
                status = "FAIL"
            else:
                status = "PASS"  # Below threshold

            return ValidationResult(
                query=self.name,
                status=status,
                violations=len(violations),
                severity=self.severity,
                category=self.category,
                execution_time_ms=execution_time_ms,
                details=violations
            )

        except Exception as e:
            execution_time_ms = (time.time() - start_time) * 1000
            return ValidationResult(
                query=self.name,
                status="ERROR",
                violations=0,
                severity=self.severity,
                category=self.category,
                execution_time_ms=execution_time_ms,
                error=str(e)
            )

    def get_remediation(self, violation: ViolationDetail) -> str:
        """
        Get remediation steps for a violation.

        Args:
            violation: The violation to remediate

        Returns:
            Remediation steps as string
        """
        if violation.remediation:
            return violation.remediation
        return self.remediation_template


class InvariantValidation(ValidationQuery):
    """
    Base class for invariant validation queries.

    Invariant validations check rules that should always be true
    (e.g., "every Pod should have an LSP").
    """

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.category = "invariant"


class ConsistencyValidation(ValidationQuery):
    """
    Base class for consistency validation queries.

    Consistency validations check that different parts of the system
    are in sync (e.g., "NBDB and SBDB should match").
    """

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.category = "consistency"


class PerformanceValidation(ValidationQuery):
    """
    Base class for performance validation queries.

    Performance validations check for conditions that degrade performance
    (e.g., "port groups with >1000 ACLs").
    """

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.category = "performance"


class SecurityValidation(ValidationQuery):
    """
    Base class for security validation queries.

    Security validations check for security policy violations
    (e.g., "pods bypassing NetworkPolicy").
    """

    def __init__(self, neo4j_session):
        super().__init__(neo4j_session)
        self.category = "security"
        self.severity = "CRITICAL"  # Security issues are critical by default
