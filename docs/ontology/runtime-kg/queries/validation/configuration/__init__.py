"""Configuration validation queries."""

from .egress_ip_assignment import EgressIPAssignmentValidation
from .service_endpoint import ServiceEndpointValidation

__all__ = [
    'EgressIPAssignmentValidation',
    'ServiceEndpointValidation'
]
