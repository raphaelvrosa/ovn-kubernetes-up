# ABOUT: Configuration validations: EgressIP assignment and Service to load balancer checks.
# ABOUT: Both are disabled in config/validation-config.json (data not extracted).
"""Configuration validation queries."""

from .egress_ip_assignment import EgressIPAssignmentValidation
from .service_endpoint import ServiceEndpointValidation

__all__ = [
    'EgressIPAssignmentValidation',
    'ServiceEndpointValidation'
]
