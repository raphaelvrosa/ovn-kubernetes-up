# ABOUT: Security validations: pods in namespaces with NetworkPolicies that are not
# ABOUT: in any port group. Disabled in config/validation-config.json.
"""Security validation queries."""

from .network_policy_coverage import NetworkPolicyCoverageValidation

__all__ = [
    'NetworkPolicyCoverageValidation'
]
