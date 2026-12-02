# ABOUT: Pure helpers for the Kubernetes extractor: label selector matching, IP normalisation
# ABOUT: and the Node facts (masquerade and primary-interface addresses) read from annotations.

import ipaddress
import json
from typing import Dict, List, Optional, Union

MASQUERADE_SUBNET_ANNOTATION = "k8s.ovn.org/node-masquerade-subnet"
PRIMARY_IFADDR_ANNOTATION = "k8s.ovn.org/node-primary-ifaddr"

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


def selector_matches(selector: Optional[Dict], labels: Dict[str, str]) -> bool:
    """Return whether a metav1.LabelSelector matches labels.

    An empty or missing selector matches everything, as it does for the
    NetworkPolicy podSelector and the EgressIP selectors (non-pointer fields).
    Raises ValueError for an operator Kubernetes does not define.
    """
    selector = selector or {}
    for key, value in (selector.get('matchLabels') or {}).items():
        if labels.get(key) != value:
            return False
    for expression in selector.get('matchExpressions') or []:
        key = expression.get('key')
        operator = expression.get('operator')
        values = expression.get('values') or []
        if operator == 'In':
            matched = key in labels and labels[key] in values
        elif operator == 'NotIn':
            matched = key not in labels or labels[key] not in values
        elif operator == 'Exists':
            matched = key in labels
        elif operator == 'DoesNotExist':
            matched = key not in labels
        else:
            raise ValueError(f"unknown label selector operator {operator!r}")
        if not matched:
            return False
    return True


def normalize_ip(value: str) -> str:
    """Return value as a compressed IP address, or unchanged if it is not one."""
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        return value


def _annotation_networks(annotation: str) -> List[Network]:
    """Parse a {"ipv4": "<cidr>", "ipv6": "<cidr>"} node annotation; [] if missing or invalid."""
    try:
        families = json.loads(annotation) if annotation else {}
        return [ipaddress.ip_interface(families[f]).network for f in ('ipv4', 'ipv6') if families.get(f)]
    except (ValueError, TypeError, AttributeError):
        return []


def host_masquerade_ips(annotation: str) -> List[str]:
    """Return the host masquerade IP of each family in a node-masquerade-subnet annotation.

    OVN-Kubernetes takes the second address after the subnet's network address
    (config.AllocateV4MasqueradeIPs: OVN masquerade IP, then host masquerade
    IP), e.g. 169.254.0.2 for 169.254.0.0/17. A gateway router load balancer
    uses it in place of a backend that is the node itself.
    """
    return [(network.network_address + 2).compressed for network in _annotation_networks(annotation)]


def primary_networks(annotation: str) -> List[Network]:
    """Return the subnets of a node's primary interface from its node-primary-ifaddr annotation."""
    return _annotation_networks(annotation)


def on_networks(ip: str, networks: List[Network]) -> bool:
    """Return whether ip lies in one of networks; False if ip is not an address."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address.version == n.version and address in n for n in networks)
