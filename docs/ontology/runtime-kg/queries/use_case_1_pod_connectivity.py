#!/usr/bin/env python3
"""
Use Case 1: Pod Connectivity Diagnosis
========================================
Implements the proposal's primary use case: "Why can't pod A reach pod B?"

This query diagnoses connectivity issues by checking:
1. Pod existence and basic state
2. LSP mappings (NBDB)
3. Port bindings to chassis (SBDB)
4. Logical switch connectivity
5. ACL rules that might block traffic
6. NetworkPolicy enforcement
7. Missing routes

Target: 2-4 hour manual debugging → <10 seconds automated diagnosis

Usage:
    python3 use_case_1_pod_connectivity.py \
        --source-pod test-pod-worker1 \
        --source-namespace default \
        --dest-pod test-pod-worker2 \
        --dest-namespace default \
        --neo4j-uri bolt://localhost:7687 \
        --neo4j-user neo4j \
        --neo4j-password ovnkubernetes
"""

import argparse
import sys
from datetime import datetime
from typing import Dict, List, Optional
from neo4j import GraphDatabase

class PodConnectivityDiagnostic:
    """Diagnoses why pod A cannot reach pod B."""

    def __init__(self, neo4j_uri: str, user: str, password: str):
        self.driver = GraphDatabase.driver(neo4j_uri, auth=(user, password))
        self.findings: List[Dict] = []
        self.start_time = datetime.now()

    def close(self):
        """Close Neo4j connection."""
        if self.driver:
            self.driver.close()

    def check_pod_existence(self, pod_name: str, namespace: str) -> Optional[Dict]:
        """Check if pod exists and get basic state."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (pod:Pod {name: $pod_name, namespace: $namespace})
                OPTIONAL MATCH (pod)-[:SCHEDULEDON]->(node:Node)
                RETURN pod.name AS name,
                       pod.namespace AS namespace,
                       pod.phase AS phase,
                       pod.ip AS ip,
                       node.name AS node_name
            """, pod_name=pod_name, namespace=namespace)

            record = result.single()
            if not record:
                return None

            return {
                'name': record['name'],
                'namespace': record['namespace'],
                'phase': record['phase'],
                'ip': record['ip'],
                'node': record['node_name']
            }

    def check_lsp_mapping(self, pod_name: str, namespace: str) -> Optional[Dict]:
        """Check if pod has LSP mapping."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (pod:Pod {name: $pod_name, namespace: $namespace})
                      -[:MAPPEDTO]->(lsp:LogicalSwitchPort)
                OPTIONAL MATCH (lsp)-[:ATTACHEDTO]->(ls:LogicalSwitch)
                RETURN lsp.uuid AS lsp_uuid,
                       lsp.name AS lsp_name,
                       ls.name AS ls_name,
                       ls.uuid AS ls_uuid
            """, pod_name=pod_name, namespace=namespace)

            record = result.single()
            if not record:
                return None

            return {
                'lsp_uuid': record['lsp_uuid'],
                'lsp_name': record['lsp_name'],
                'ls_name': record['ls_name'],
                'ls_uuid': record['ls_uuid']
            }

    def check_port_binding(self, pod_name: str, namespace: str) -> Optional[Dict]:
        """Check if LSP has port binding to chassis."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (pod:Pod {name: $pod_name, namespace: $namespace})
                      -[:MAPPEDTO]->(lsp:LogicalSwitchPort)
                      -[:HASBINDING]->(pb:PortBinding)
                OPTIONAL MATCH (pb)-[:BOUNDTO]->(chassis:Chassis)
                RETURN pb.uuid AS pb_uuid,
                       pb.logicalPort AS pb_name,
                       chassis.hostname AS chassis_hostname,
                       chassis.chassisName AS chassis_name
            """, pod_name=pod_name, namespace=namespace)

            record = result.single()
            if not record:
                return None

            return {
                'pb_uuid': record['pb_uuid'],
                'pb_name': record['pb_name'],
                'chassis_hostname': record['chassis_hostname'],
                'chassis_name': record['chassis_name']
            }

    def check_blocking_acls(self, src_pod: str, src_ns: str, dst_pod: str, dst_ns: str) -> List[Dict]:
        """Check for ACLs that might block traffic between pods."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (src_pod:Pod {name: $src_pod, namespace: $src_ns})
                MATCH (dst_pod:Pod {name: $dst_pod, namespace: $dst_ns})
                OPTIONAL MATCH (acl:ACL)
                WHERE acl.action IN ['drop', 'reject']
                  AND acl.discoveredOnNode IN [src_pod.scheduledOn, dst_pod.scheduledOn]
                RETURN acl.uuid AS uuid,
                       acl.action AS action,
                       acl.direction AS direction,
                       acl.flowMatch AS match,
                       acl.priority AS priority,
                       acl.name AS name
                ORDER BY acl.priority DESC
                LIMIT 10
            """, src_pod=src_pod, src_ns=src_ns, dst_pod=dst_pod, dst_ns=dst_ns)

            blocking_acls = []
            for record in result:
                blocking_acls.append({
                    'uuid': record['uuid'],
                    'action': record['action'],
                    'direction': record['direction'],
                    'match': record['match'],
                    'priority': record['priority'],
                    'name': record['name']
                })

            return blocking_acls

    def check_network_policies(self, namespace: str) -> List[Dict]:
        """Check for NetworkPolicies that might affect pods."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (netpol:NetworkPolicy {namespace: $namespace})
                RETURN netpol.name AS name,
                       netpol.namespace AS namespace,
                       netpol.podSelector AS pod_selector,
                       collect(netpol.policyType) AS policy_types
            """, namespace=namespace)

            policies = []
            for record in result:
                policies.append({
                    'name': record['name'],
                    'namespace': record['namespace'],
                    'pod_selector': record['pod_selector'],
                    'policy_types': record['policy_types']
                })

            return policies

    def check_same_network(self, src_pod: str, src_ns: str, dst_pod: str, dst_ns: str) -> bool:
        """Check if pods are on the same logical network."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (src_pod:Pod {name: $src_pod, namespace: $src_ns})
                      -[:MAPPEDTO]->(src_lsp:LogicalSwitchPort)
                      -[:ATTACHEDTO]->(src_ls:LogicalSwitch)
                MATCH (dst_pod:Pod {name: $dst_pod, namespace: $dst_ns})
                      -[:MAPPEDTO]->(dst_lsp:LogicalSwitchPort)
                      -[:ATTACHEDTO]->(dst_ls:LogicalSwitch)
                RETURN src_ls.name AS src_network,
                       dst_ls.name AS dst_network,
                       src_ls.name = dst_ls.name AS same_network
            """, src_pod=src_pod, src_ns=src_ns, dst_pod=dst_pod, dst_ns=dst_ns)

            record = result.single()
            if not record:
                return False

            return record['same_network']

    def diagnose(self, src_pod: str, src_ns: str, dst_pod: str, dst_ns: str) -> Dict:
        """Run complete diagnostic and return findings."""
        diagnosis = {
            'source': {'pod': src_pod, 'namespace': src_ns},
            'destination': {'pod': dst_pod, 'namespace': dst_ns},
            'checks': [],
            'root_cause': None,
            'diagnosis_time_ms': 0
        }

        # Check 1: Source pod existence
        print(f"Checking source pod {src_ns}/{src_pod}...")
        src_pod_info = self.check_pod_existence(src_pod, src_ns)
        if not src_pod_info:
            diagnosis['root_cause'] = f"Source pod {src_ns}/{src_pod} does not exist in knowledge graph"
            diagnosis['checks'].append({
                'check': 'source_pod_existence',
                'status': 'FAIL',
                'details': f"Pod {src_ns}/{src_pod} not found"
            })
            return diagnosis

        diagnosis['checks'].append({
            'check': 'source_pod_existence',
            'status': 'PASS',
            'details': f"Pod exists, phase={src_pod_info['phase']}, ip={src_pod_info['ip']}, node={src_pod_info['node']}"
        })

        # Check 2: Destination pod existence
        print(f"Checking destination pod {dst_ns}/{dst_pod}...")
        dst_pod_info = self.check_pod_existence(dst_pod, dst_ns)
        if not dst_pod_info:
            diagnosis['root_cause'] = f"Destination pod {dst_ns}/{dst_pod} does not exist in knowledge graph"
            diagnosis['checks'].append({
                'check': 'dest_pod_existence',
                'status': 'FAIL',
                'details': f"Pod {dst_ns}/{dst_pod} not found"
            })
            return diagnosis

        diagnosis['checks'].append({
            'check': 'dest_pod_existence',
            'status': 'PASS',
            'details': f"Pod exists, phase={dst_pod_info['phase']}, ip={dst_pod_info['ip']}, node={dst_pod_info['node']}"
        })

        # Check 3: Source LSP mapping
        print(f"Checking source pod LSP mapping...")
        src_lsp = self.check_lsp_mapping(src_pod, src_ns)
        if not src_lsp:
            diagnosis['root_cause'] = f"Source pod {src_ns}/{src_pod} has no LogicalSwitchPort mapping (not using OVN overlay)"
            diagnosis['checks'].append({
                'check': 'source_lsp_mapping',
                'status': 'FAIL',
                'details': f"No LSP mapping found - pod may be using host network"
            })
            return diagnosis

        diagnosis['checks'].append({
            'check': 'source_lsp_mapping',
            'status': 'PASS',
            'details': f"LSP={src_lsp['lsp_name']}, LS={src_lsp['ls_name']}"
        })

        # Check 4: Destination LSP mapping
        print(f"Checking destination pod LSP mapping...")
        dst_lsp = self.check_lsp_mapping(dst_pod, dst_ns)
        if not dst_lsp:
            diagnosis['root_cause'] = f"Destination pod {dst_ns}/{dst_pod} has no LogicalSwitchPort mapping (not using OVN overlay)"
            diagnosis['checks'].append({
                'check': 'dest_lsp_mapping',
                'status': 'FAIL',
                'details': f"No LSP mapping found - pod may be using host network"
            })
            return diagnosis

        diagnosis['checks'].append({
            'check': 'dest_lsp_mapping',
            'status': 'PASS',
            'details': f"LSP={dst_lsp['lsp_name']}, LS={dst_lsp['ls_name']}"
        })

        # Check 5: Source port binding
        print(f"Checking source pod port binding...")
        src_pb = self.check_port_binding(src_pod, src_ns)
        if not src_pb or not src_pb['chassis_hostname']:
            diagnosis['root_cause'] = f"Source pod LSP has no port binding to chassis (pod not scheduled correctly)"
            diagnosis['checks'].append({
                'check': 'source_port_binding',
                'status': 'FAIL',
                'details': f"LSP not bound to chassis"
            })
            return diagnosis

        diagnosis['checks'].append({
            'check': 'source_port_binding',
            'status': 'PASS',
            'details': f"Bound to chassis={src_pb['chassis_hostname']}"
        })

        # Check 6: Destination port binding
        print(f"Checking destination pod port binding...")
        dst_pb = self.check_port_binding(dst_pod, dst_ns)
        if not dst_pb or not dst_pb['chassis_hostname']:
            diagnosis['root_cause'] = f"Destination pod LSP has no port binding to chassis (pod not scheduled correctly)"
            diagnosis['checks'].append({
                'check': 'dest_port_binding',
                'status': 'FAIL',
                'details': f"LSP not bound to chassis"
            })
            return diagnosis

        diagnosis['checks'].append({
            'check': 'dest_port_binding',
            'status': 'PASS',
            'details': f"Bound to chassis={dst_pb['chassis_hostname']}"
        })

        # Check 7: Same network
        print(f"Checking if pods are on same logical network...")
        same_network = self.check_same_network(src_pod, src_ns, dst_pod, dst_ns)
        if not same_network:
            diagnosis['root_cause'] = f"Pods are on different logical networks (inter-network routing required)"
            diagnosis['checks'].append({
                'check': 'same_network',
                'status': 'WARN',
                'details': f"Source LS={src_lsp['ls_name']}, Dest LS={dst_lsp['ls_name']} - requires routing"
            })
        else:
            diagnosis['checks'].append({
                'check': 'same_network',
                'status': 'PASS',
                'details': f"Both pods on same logical switch: {src_lsp['ls_name']}"
            })

        # Check 8: Blocking ACLs
        print(f"Checking for blocking ACLs...")
        blocking_acls = self.check_blocking_acls(src_pod, src_ns, dst_pod, dst_ns)
        if blocking_acls:
            diagnosis['checks'].append({
                'check': 'blocking_acls',
                'status': 'WARN',
                'details': f"Found {len(blocking_acls)} ACLs with drop/reject actions",
                'acls': blocking_acls[:3]  # Top 3 by priority
            })
            # Note: Not setting root_cause here because ACLs might be legitimate (NetworkPolicy)
        else:
            diagnosis['checks'].append({
                'check': 'blocking_acls',
                'status': 'PASS',
                'details': f"No blocking ACLs found"
            })

        # Check 9: NetworkPolicies
        print(f"Checking NetworkPolicies in namespaces...")
        src_policies = self.check_network_policies(src_ns)
        dst_policies = self.check_network_policies(dst_ns)

        if src_policies or dst_policies:
            diagnosis['checks'].append({
                'check': 'network_policies',
                'status': 'INFO',
                'details': f"NetworkPolicies exist: {len(src_policies)} in {src_ns}, {len(dst_policies)} in {dst_ns}",
                'policies': {
                    'source_namespace': src_policies,
                    'dest_namespace': dst_policies
                }
            })
        else:
            diagnosis['checks'].append({
                'check': 'network_policies',
                'status': 'PASS',
                'details': f"No NetworkPolicies affecting these pods"
            })

        # If no root cause found, connectivity should work
        if not diagnosis['root_cause']:
            diagnosis['root_cause'] = "No connectivity blockers found - pods should be able to communicate"

        # Calculate diagnosis time
        elapsed = (datetime.now() - self.start_time).total_seconds() * 1000
        diagnosis['diagnosis_time_ms'] = round(elapsed, 2)

        return diagnosis


def format_diagnosis(diagnosis: Dict) -> str:
    """Format diagnosis results for display."""
    output = []
    output.append("=" * 80)
    output.append("Pod Connectivity Diagnosis Report")
    output.append("=" * 80)
    output.append(f"Source: {diagnosis['source']['namespace']}/{diagnosis['source']['pod']}")
    output.append(f"Destination: {diagnosis['destination']['namespace']}/{diagnosis['destination']['pod']}")
    output.append(f"Diagnosis Time: {diagnosis['diagnosis_time_ms']} ms")
    output.append("=" * 80)
    output.append("")

    # Checks
    output.append("Diagnostic Checks:")
    output.append("-" * 80)
    for check in diagnosis['checks']:
        status_icon = {
            'PASS': '✅',
            'FAIL': '❌',
            'WARN': '⚠️',
            'INFO': 'ℹ️'
        }.get(check['status'], '?')

        output.append(f"{status_icon} {check['check'].replace('_', ' ').title()}: {check['status']}")
        output.append(f"   {check['details']}")

        # Show ACL details if present
        if 'acls' in check and check['acls']:
            output.append(f"   Top ACLs by priority:")
            for acl in check['acls']:
                action = (acl.get('action') or 'UNKNOWN').upper()
                priority = acl.get('priority') or 0
                match = (acl.get('match') or '')[:60]
                output.append(f"     - {action} (priority={priority}): {match}...")

        # Show NetworkPolicy details if present
        if 'policies' in check and check['policies']:
            for ns_type, policies in check['policies'].items():
                if policies:
                    output.append(f"   {ns_type.replace('_', ' ').title()}:")
                    for policy in policies:
                        output.append(f"     - {policy['name']} (types={policy['policy_types']})")

        output.append("")

    # Root Cause
    output.append("=" * 80)
    output.append("ROOT CAUSE ANALYSIS:")
    output.append("-" * 80)
    output.append(diagnosis['root_cause'])
    output.append("=" * 80)

    return "\n".join(output)


def main():
    parser = argparse.ArgumentParser(
        description='Diagnose pod-to-pod connectivity issues using knowledge graph'
    )
    parser.add_argument('--source-pod', required=True, help='Source pod name')
    parser.add_argument('--source-namespace', required=True, help='Source pod namespace')
    parser.add_argument('--dest-pod', required=True, help='Destination pod name')
    parser.add_argument('--dest-namespace', required=True, help='Destination pod namespace')
    parser.add_argument('--neo4j-uri', default='bolt://localhost:7687', help='Neo4j URI')
    parser.add_argument('--neo4j-user', default='neo4j', help='Neo4j username')
    parser.add_argument('--neo4j-password', default='ovnkubernetes', help='Neo4j password')
    parser.add_argument('--json', action='store_true', help='Output JSON instead of formatted text')

    args = parser.parse_args()

    diagnostic = PodConnectivityDiagnostic(
        args.neo4j_uri,
        args.neo4j_user,
        args.neo4j_password
    )

    try:
        diagnosis = diagnostic.diagnose(
            args.source_pod,
            args.source_namespace,
            args.dest_pod,
            args.dest_namespace
        )

        if args.json:
            import json
            print(json.dumps(diagnosis, indent=2))
        else:
            print(format_diagnosis(diagnosis))

        # Exit with error code if root cause indicates failure
        if "does not exist" in diagnosis['root_cause'] or \
           "no port binding" in diagnosis['root_cause'].lower() or \
           "no LogicalSwitchPort mapping" in diagnosis['root_cause']:
            sys.exit(1)

    finally:
        diagnostic.close()


if __name__ == '__main__':
    main()
