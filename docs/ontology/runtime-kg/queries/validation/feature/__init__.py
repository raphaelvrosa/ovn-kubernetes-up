# ABOUT: Feature validations: the OVN state EgressIP needs, and the Kubernetes and frr-k8s state
# ABOUT: route advertisements, BGP and EVPN need, over what the collector gathers.
"""Feature validation queries."""

from .bgp_sessions import BGPSessionsValidation
from .egress_ip_reroute import EgressIPRerouteValidation
from .evpn_vtep import EVPNVTEPValidation
from .route_advertisements import RouteAdvertisementsValidation

__all__ = [
    'BGPSessionsValidation',
    'EgressIPRerouteValidation',
    'EVPNVTEPValidation',
    'RouteAdvertisementsValidation',
]
