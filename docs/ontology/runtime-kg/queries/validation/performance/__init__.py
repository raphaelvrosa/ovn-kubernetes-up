# ABOUT: Performance validations: port group size and consistency.
# ABOUT: Disabled in config/validation-config.json (port membership not extracted).
"""Performance validation queries."""

from .port_group_consistency import PortGroupConsistencyValidation

__all__ = [
    'PortGroupConsistencyValidation'
]
