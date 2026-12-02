#!/usr/bin/env python3
# ABOUT: User Defined Network validations over the UDN, NAD and logical switch nodes
# ABOUT: emitted by extractors/extract_udn.py.
"""
UDN Validation Queries
======================
Validation queries specific to User Defined Networks (UDN).

Validates:
- UDN infrastructure completeness
- Layer3 routing requirements
- Subnet overlap detection
- Multi-node transit switch presence
"""

from .layer3_udn_must_have_router import Layer3UDNMustHaveRouterValidation
from .udn_must_have_nad import UDNMustHaveNADValidation
from .udn_subnets_must_not_overlap import UDNSubnetsMustNotOverlapValidation
from .transit_switch_required_multi_node import TransitSwitchRequiredMultiNodeValidation

__all__ = [
    'Layer3UDNMustHaveRouterValidation',
    'UDNMustHaveNADValidation',
    'UDNSubnetsMustNotOverlapValidation',
    'TransitSwitchRequiredMultiNodeValidation',
]
