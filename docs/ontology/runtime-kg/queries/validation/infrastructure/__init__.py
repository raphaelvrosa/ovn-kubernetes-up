# ABOUT: Infrastructure validations: Kubernetes Node to OVN Chassis mapping.
# ABOUT: Disabled in config/validation-config.json (Nodes are not extracted).
"""Infrastructure validation queries."""

from .chassis_node_mapping import ChassisNodeMappingValidation

__all__ = [
    'ChassisNodeMappingValidation'
]
