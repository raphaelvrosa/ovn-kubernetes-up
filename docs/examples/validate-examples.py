#!/usr/bin/env python3
"""
Example Manifest Validator

Validates YAML example manifests for OVN-Kubernetes CRDs:
- YAML syntax validation
- API version and kind checks
- Basic field validation
- CIDR and IP format validation
- Required field checks

Usage:
    python3 validate-examples.py [directory]

    If no directory specified, validates all examples in current directory tree.
"""

import os
import sys
import yaml
import ipaddress
import re
from pathlib import Path
from typing import Dict, List, Any, Tuple

# ANSI color codes for output
GREEN = '\033[92m'
RED = '\033[91m'
YELLOW = '\033[93m'
RESET = '\033[0m'
BOLD = '\033[1m'

# Supported CRD kinds and their API versions
SUPPORTED_CRDS = {
    'EgressIP': 'k8s.ovn.org/v1',
    'EgressFirewall': 'k8s.ovn.org/v1',
    'EgressQoS': 'k8s.ovn.org/v1',
    'EgressService': 'k8s.ovn.org/v1',
    'NetworkQoS': 'k8s.ovn.org/v1alpha1',
    'RouteAdvertisements': 'k8s.ovn.org/v1',
    'VTEP': 'k8s.ovn.org/v1',
    'UserDefinedNetwork': 'k8s.ovn.org/v1',
    'ClusterUserDefinedNetwork': 'k8s.ovn.org/v1',
    'ClusterNetworkConnect': 'k8s.ovn.org/v1',
    'AdminPolicyBasedExternalRoute': 'k8s.ovn.org/v1',
    'FRRConfiguration': 'frrk8s.metallb.io/v1beta1',  # MetalLB FRR
}

class ValidationError:
    """Represents a validation error"""
    def __init__(self, message: str, severity: str = 'error'):
        self.message = message
        self.severity = severity  # 'error', 'warning', 'info'

    def __str__(self):
        if self.severity == 'error':
            color = RED
        elif self.severity == 'warning':
            color = YELLOW
        else:
            color = RESET
        return f"{color}[{self.severity.upper()}]{RESET} {self.message}"


def validate_yaml_syntax(file_path: Path) -> Tuple[bool, List[Any], List[ValidationError]]:
    """Validate YAML syntax and load documents"""
    errors = []
    docs = []

    try:
        with open(file_path, 'r') as f:
            content = f.read()
            # Handle multi-document YAML (separated by ---)
            for doc in yaml.safe_load_all(content):
                if doc is not None:  # Skip empty documents
                    docs.append(doc)
    except yaml.YAMLError as e:
        errors.append(ValidationError(f"YAML syntax error: {e}"))
        return False, [], errors
    except Exception as e:
        errors.append(ValidationError(f"Error reading file: {e}"))
        return False, [], errors

    if not docs:
        errors.append(ValidationError("No valid YAML documents found", 'warning'))

    return len(errors) == 0, docs, errors


def validate_cidr(cidr_str: str) -> bool:
    """Validate CIDR notation"""
    try:
        ipaddress.ip_network(cidr_str, strict=True)
        return True
    except ValueError:
        return False


def validate_ip(ip_str: str) -> bool:
    """Validate IP address"""
    try:
        ipaddress.ip_address(ip_str)
        return True
    except ValueError:
        return False


def validate_resource(doc: Dict, file_path: Path) -> List[ValidationError]:
    """Validate a single Kubernetes resource"""
    errors = []

    # Check for apiVersion and kind
    if 'apiVersion' not in doc:
        errors.append(ValidationError("Missing 'apiVersion' field"))
        return errors

    if 'kind' not in doc:
        errors.append(ValidationError("Missing 'kind' field"))
        return errors

    kind = doc['kind']
    api_version = doc['apiVersion']

    # Check if it's a supported CRD
    if kind in SUPPORTED_CRDS:
        expected_version = SUPPORTED_CRDS[kind]
        if api_version != expected_version:
            errors.append(ValidationError(
                f"{kind}: Expected apiVersion '{expected_version}', got '{api_version}'"
            ))
    elif kind not in ['Namespace', 'Pod', 'Service', 'ConfigMap']:
        # Only warn for unknown kinds (might be valid Kubernetes resources)
        errors.append(ValidationError(
            f"Unknown kind '{kind}' (might be valid but not in CRD list)",
            'warning'
        ))

    # CRD-specific validations
    if kind == 'EgressIP':
        errors.extend(validate_egressip(doc))
    elif kind == 'EgressFirewall':
        errors.extend(validate_egressfirewall(doc))
    elif kind == 'EgressQoS' or kind == 'NetworkQoS':
        errors.extend(validate_qos(doc, kind))
    elif kind == 'UserDefinedNetwork' or kind == 'ClusterUserDefinedNetwork':
        errors.extend(validate_udn(doc, kind))
    elif kind == 'ClusterNetworkConnect':
        errors.extend(validate_clusternetworkconnect(doc))
    elif kind == 'VTEP':
        errors.extend(validate_vtep(doc))

    return errors


def validate_egressip(doc: Dict) -> List[ValidationError]:
    """Validate EgressIP resource"""
    errors = []

    if 'spec' not in doc:
        errors.append(ValidationError("EgressIP: Missing 'spec' field"))
        return errors

    spec = doc['spec']

    # Check egressIPs
    if 'egressIPs' not in spec:
        errors.append(ValidationError("EgressIP: Missing 'spec.egressIPs' field"))
    else:
        for ip in spec['egressIPs']:
            if not validate_ip(ip):
                errors.append(ValidationError(f"EgressIP: Invalid IP address '{ip}'"))

    # Check selectors
    if 'namespaceSelector' not in spec and 'podSelector' not in spec:
        errors.append(ValidationError(
            "EgressIP: Must have at least 'namespaceSelector' or 'podSelector'",
            'warning'
        ))

    return errors


def validate_egressfirewall(doc: Dict) -> List[ValidationError]:
    """Validate EgressFirewall resource"""
    errors = []

    if 'spec' not in doc:
        errors.append(ValidationError("EgressFirewall: Missing 'spec' field"))
        return errors

    spec = doc['spec']

    if 'egress' not in spec:
        errors.append(ValidationError("EgressFirewall: Missing 'spec.egress' field"))
        return errors

    for i, rule in enumerate(spec['egress']):
        if 'type' not in rule:
            errors.append(ValidationError(f"EgressFirewall: Rule {i}: Missing 'type' field"))
        elif rule['type'] not in ['Allow', 'Deny']:
            errors.append(ValidationError(f"EgressFirewall: Rule {i}: Invalid type '{rule['type']}'"))

        if 'to' in rule and 'cidrSelector' in rule['to']:
            cidr = rule['to']['cidrSelector']
            if not validate_cidr(cidr) and cidr != '0.0.0.0/0' and cidr != '::/0':
                errors.append(ValidationError(f"EgressFirewall: Rule {i}: Invalid CIDR '{cidr}'"))

    return errors


def validate_qos(doc: Dict, kind: str) -> List[ValidationError]:
    """Validate EgressQoS or NetworkQoS resource"""
    errors = []

    if 'spec' not in doc:
        errors.append(ValidationError(f"{kind}: Missing 'spec' field"))
        return errors

    spec = doc['spec']

    if 'egress' not in spec:
        errors.append(ValidationError(f"{kind}: Missing 'spec.egress' field"))
        return errors

    for i, rule in enumerate(spec['egress']):
        if 'dscp' not in rule:
            errors.append(ValidationError(f"{kind}: Rule {i}: Missing 'dscp' field"))
        else:
            dscp = rule['dscp']
            if not isinstance(dscp, int) or dscp < 0 or dscp > 63:
                errors.append(ValidationError(f"{kind}: Rule {i}: DSCP must be 0-63, got {dscp}"))

    # NetworkQoS-specific: priority and bandwidth
    if kind == 'NetworkQoS':
        if 'priority' in spec:
            priority = spec['priority']
            if not isinstance(priority, int) or priority < 0 or priority > 100:
                errors.append(ValidationError(f"{kind}: Priority must be 0-100, got {priority}"))

    return errors


def validate_udn(doc: Dict, kind: str) -> List[ValidationError]:
    """Validate UserDefinedNetwork or ClusterUserDefinedNetwork resource"""
    errors = []

    if 'spec' not in doc:
        errors.append(ValidationError(f"{kind}: Missing 'spec' field"))
        return errors

    spec = doc['spec']

    # ClusterUserDefinedNetwork requires namespaceSelector
    if kind == 'ClusterUserDefinedNetwork':
        if 'namespaceSelector' not in spec:
            errors.append(ValidationError(f"{kind}: Missing 'spec.namespaceSelector' field"))

    # Check network field
    network_field = 'network' if kind == 'ClusterUserDefinedNetwork' else 'spec'
    network = spec.get('network', spec) if kind == 'ClusterUserDefinedNetwork' else spec

    if 'topology' not in network:
        errors.append(ValidationError(f"{kind}: Missing 'topology' field"))
    else:
        topology = network['topology']
        if topology not in ['Layer2', 'Layer3', 'Localnet']:
            errors.append(ValidationError(f"{kind}: Invalid topology '{topology}'"))

        # Check matching config
        if topology == 'Layer2' and 'layer2' not in network:
            errors.append(ValidationError(f"{kind}: Topology 'Layer2' requires 'layer2' config"))
        if topology == 'Layer3' and 'layer3' not in network:
            errors.append(ValidationError(f"{kind}: Topology 'Layer3' requires 'layer3' config"))
        if topology == 'Localnet' and 'localnet' not in network:
            errors.append(ValidationError(f"{kind}: Topology 'Localnet' requires 'localnet' config"))

    return errors


def validate_clusternetworkconnect(doc: Dict) -> List[ValidationError]:
    """Validate ClusterNetworkConnect resource"""
    errors = []

    if 'spec' not in doc:
        errors.append(ValidationError("ClusterNetworkConnect: Missing 'spec' field"))
        return errors

    spec = doc['spec']

    if 'connectSubnet' not in spec:
        errors.append(ValidationError("ClusterNetworkConnect: Missing 'spec.connectSubnet' field"))
    else:
        connect_subnet = spec['connectSubnet']
        if 'cidr' in connect_subnet:
            cidr = connect_subnet['cidr']
            if not validate_cidr(cidr):
                errors.append(ValidationError(f"ClusterNetworkConnect: Invalid CIDR '{cidr}'"))

    return errors


def validate_vtep(doc: Dict) -> List[ValidationError]:
    """Validate VTEP resource"""
    errors = []

    if 'spec' not in doc:
        errors.append(ValidationError("VTEP: Missing 'spec' field"))
        return errors

    spec = doc['spec']

    if 'cidrs' not in spec:
        errors.append(ValidationError("VTEP: Missing 'spec.cidrs' field"))
    else:
        cidrs = spec['cidrs']
        if not isinstance(cidrs, list) or len(cidrs) < 1 or len(cidrs) > 2:
            errors.append(ValidationError("VTEP: 'cidrs' must be a list with 1-2 entries"))
        else:
            for cidr in cidrs:
                if not validate_cidr(cidr):
                    errors.append(ValidationError(f"VTEP: Invalid CIDR '{cidr}'"))

    return errors


def validate_file(file_path: Path) -> Tuple[bool, int, List[ValidationError]]:
    """Validate a single YAML file"""
    # Parse YAML
    success, docs, errors = validate_yaml_syntax(file_path)

    if not success:
        return False, 0, errors

    # Validate each document
    for doc in docs:
        errors.extend(validate_resource(doc, file_path))

    # Determine overall success (no errors, warnings are okay)
    has_errors = any(e.severity == 'error' for e in errors)

    return not has_errors, len(docs), errors


def validate_directory(directory: Path) -> Dict:
    """Validate all YAML files in directory tree"""
    results = {
        'total_files': 0,
        'valid_files': 0,
        'invalid_files': 0,
        'total_docs': 0,
        'file_results': []
    }

    # Find all YAML files
    yaml_files = list(directory.rglob('*.yaml')) + list(directory.rglob('*.yml'))

    for file_path in yaml_files:
        results['total_files'] += 1

        success, doc_count, errors = validate_file(file_path)

        results['total_docs'] += doc_count

        if success:
            results['valid_files'] += 1
        else:
            results['invalid_files'] += 1

        results['file_results'].append({
            'file': file_path,
            'success': success,
            'doc_count': doc_count,
            'errors': errors
        })

    return results


def print_results(results: Dict):
    """Print validation results"""
    print(f"\n{BOLD}=== Validation Results ==={RESET}\n")

    # Summary
    print(f"Total files:   {results['total_files']}")
    print(f"Total docs:    {results['total_docs']}")
    print(f"{GREEN}Valid files:   {results['valid_files']}{RESET}")
    if results['invalid_files'] > 0:
        print(f"{RED}Invalid files: {results['invalid_files']}{RESET}")

    # Detailed results
    print(f"\n{BOLD}=== Detailed Results ==={RESET}\n")

    for result in results['file_results']:
        file_path = result['file']
        success = result['success']
        errors = result['errors']

        # Print file header
        if success:
            status = f"{GREEN}✓ PASS{RESET}"
        else:
            status = f"{RED}✗ FAIL{RESET}"

        print(f"{status} {file_path} ({result['doc_count']} doc(s))")

        # Print errors/warnings
        if errors:
            for error in errors:
                print(f"  {error}")

    # Final verdict
    print(f"\n{BOLD}=== Final Verdict ==={RESET}\n")
    if results['invalid_files'] == 0:
        print(f"{GREEN}{BOLD}✓ All examples are valid!{RESET}")
        return 0
    else:
        print(f"{RED}{BOLD}✗ {results['invalid_files']} file(s) failed validation{RESET}")
        return 1


def main():
    """Main entry point"""
    if len(sys.argv) > 1:
        directory = Path(sys.argv[1])
    else:
        directory = Path('.')

    if not directory.exists():
        print(f"{RED}Error: Directory '{directory}' does not exist{RESET}")
        return 1

    print(f"{BOLD}Validating examples in: {directory}{RESET}\n")

    results = validate_directory(directory)
    return print_results(results)


if __name__ == '__main__':
    sys.exit(main())
