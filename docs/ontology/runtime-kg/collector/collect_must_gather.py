#!/usr/bin/env python3
# ABOUT: Collects a must-gather style directory from a running OVN-Kubernetes cluster with kubectl.
# ABOUT: Writes the Kubernetes objects and per-node OVN NBDB/SBDB table dumps that parse_must_gather.py reads.
"""Collect the inputs of the must-gather pipeline from a live cluster.

Usage:
    collect_must_gather.py --output DIR [--kubeconfig FILE] [--kubectl PATH]
                           [--ovn-namespace NS] [--logical-flows]

Layout written under DIR (the paths the extractors glob for):

    cluster-scoped-resources/<group>/<plural>/<name>.yaml
    namespaces/<ns>/core/namespace.yaml
    namespaces/<ns>/<group>/<plural>/<name>.yaml
    namespaces/<ns>/k8s.ovn.org/userdefinednetworks.yaml   (all UDNs of the namespace)
    network_logs/ovn-kubernetes/<node>/ovn-nbctl-list-<table>.txt
    network_logs/ovn-kubernetes/<node>/ovn-sbctl-list-<table>.txt

<group> is "core" for the core API group. Secrets and config maps are never
collected, and metadata.managedFields is dropped. In interconnect mode every
node runs its own OVN databases, so the dumps are read from the nb-ovsdb
container of each node's ovnkube-node pod and stored per node.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import yaml

# (kubectl resource, directory group, plural); a resource the cluster does not
# serve (its CRD is not installed) is skipped.
CLUSTER_RESOURCES = [
    ("nodes", "core", "nodes"),
    ("egressips.k8s.ovn.org", "k8s.ovn.org", "egressips"),
    ("clusteruserdefinednetworks.k8s.ovn.org", "k8s.ovn.org", "clusteruserdefinednetworks"),
    ("adminnetworkpolicies.policy.networking.k8s.io", "policy.networking.k8s.io", "adminnetworkpolicies"),
    ("routeadvertisements.k8s.ovn.org", "k8s.ovn.org", "routeadvertisements"),
    ("vteps.k8s.ovn.org", "k8s.ovn.org", "vteps"),
    ("frrnodestates.frrk8s.metallb.io", "frrk8s.metallb.io", "frrnodestates"),
]
NAMESPACED_RESOURCES = [
    ("pods", "core", "pods"),
    ("services", "core", "services"),
    ("networkpolicies.networking.k8s.io", "networking.k8s.io", "networkpolicies"),
    ("egressfirewalls.k8s.ovn.org", "k8s.ovn.org", "egressfirewalls"),
    ("egressservices.k8s.ovn.org", "k8s.ovn.org", "egressservices"),
    ("network-attachment-definitions.k8s.cni.cncf.io", "k8s.cni.cncf.io", "network-attachment-definitions"),
    ("frrconfigurations.frrk8s.metallb.io", "frrk8s.metallb.io", "frrconfigurations"),
    ("bgpsessionstates.frrk8s.metallb.io", "frrk8s.metallb.io", "bgpsessionstates"),
]
UDN_RESOURCE = "userdefinednetworks.k8s.ovn.org"

NB_TABLES = ["Logical_Switch", "Logical_Switch_Port", "Logical_Router", "Logical_Router_Port",
             "NAT", "ACL", "Load_Balancer", "Port_Group", "Logical_Router_Policy",
             "Logical_Router_Static_Route", "Address_Set", "QoS", "Load_Balancer_Group"]
SB_TABLES = ["Chassis", "Encap", "Datapath_Binding", "Port_Binding", "MAC_Binding"]
# Logical flows are about 1,600 rows and 800 KB per zone on a small KIND cluster,
# so they are collected only on request.
SB_FLOW_TABLES = ["Logical_Flow", "Logical_DP_Group"]
OVNKUBE_NODE_SELECTOR = "app=ovnkube-node"
DB_CONTAINER = "nb-ovsdb"


class CollectError(Exception):
    """kubectl failed in a way the collection cannot continue past."""


class Kubectl:
    """Runs kubectl with a fixed binary and kubeconfig; never through a shell."""

    def __init__(self, binary: str, kubeconfig: Optional[str]):
        self.base = [binary] + (["--kubeconfig", kubeconfig] if kubeconfig else [])

    def run(self, args: List[str]) -> str:
        result = subprocess.run(self.base + args, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise CollectError(f"kubectl {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout

    def served(self, resource: str) -> bool:
        """Return whether the API server serves the resource."""
        result = subprocess.run(self.base + ["get", resource, "--all-namespaces", "-o", "name"],
                                capture_output=True, text=True, check=False)
        return result.returncode == 0

    def items(self, resource: str, namespaced: bool) -> List[Dict]:
        args = ["get", resource, "-o", "json"] + (["--all-namespaces"] if namespaced else [])
        return json.loads(self.run(args)).get("items", [])


def clean(obj: Dict) -> Dict:
    """Drop server bookkeeping that only adds noise to the sample."""
    obj.get("metadata", {}).pop("managedFields", None)
    return obj


def table_file_name(tool: str, table: str) -> str:
    """Return the dump file name the extractors expect, e.g. ovn-nbctl-list-logical-switch-port.txt."""
    return f"{tool}-list-{table.lower().replace('_', '-')}.txt"


def _write_yaml(path: Path, docs: List[Dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump_all(docs, sort_keys=True), encoding="utf-8")


def collect_kubernetes(kubectl: Kubectl, out: Path) -> Dict[str, int]:
    """Write the cluster-scoped and namespaced objects; return a count per resource."""
    counts: Dict[str, int] = {}
    for resource, group, plural in CLUSTER_RESOURCES:
        if not kubectl.served(resource):
            continue
        items = kubectl.items(resource, namespaced=False)
        for item in items:
            name = item["metadata"]["name"]
            _write_yaml(out / "cluster-scoped-resources" / group / plural / f"{name}.yaml", [clean(item)])
        counts[plural] = len(items)

    namespaces = kubectl.items("namespaces", namespaced=False)
    for ns in namespaces:
        _write_yaml(out / "namespaces" / ns["metadata"]["name"] / "core" / "namespace.yaml", [clean(ns)])
    counts["namespaces"] = len(namespaces)

    for resource, group, plural in NAMESPACED_RESOURCES:
        if not kubectl.served(resource):
            continue
        items = kubectl.items(resource, namespaced=True)
        for item in items:
            meta = item["metadata"]
            path = out / "namespaces" / meta["namespace"] / group / plural / f"{meta['name']}.yaml"
            _write_yaml(path, [clean(item)])
        counts[plural] = len(items)

    if kubectl.served(UDN_RESOURCE):
        by_namespace: Dict[str, List[Dict]] = {}
        for item in kubectl.items(UDN_RESOURCE, namespaced=True):
            by_namespace.setdefault(item["metadata"]["namespace"], []).append(clean(item))
        for namespace, docs in sorted(by_namespace.items()):
            _write_yaml(out / "namespaces" / namespace / "k8s.ovn.org" / "userdefinednetworks.yaml", docs)
        counts["userdefinednetworks"] = sum(len(docs) for docs in by_namespace.values())
    return counts


def ovnkube_node_pods(kubectl: Kubectl, namespace: str) -> Dict[str, str]:
    """Return node name -> ovnkube-node pod name."""
    pods = json.loads(kubectl.run(["get", "pods", "-n", namespace, "-l", OVNKUBE_NODE_SELECTOR, "-o", "json"]))
    found = {pod["spec"]["nodeName"]: pod["metadata"]["name"] for pod in pods.get("items", [])}
    if not found:
        raise CollectError(f"no pods with label {OVNKUBE_NODE_SELECTOR} in namespace {namespace}")
    return found


def collect_ovn(kubectl: Kubectl, out: Path, namespace: str, logical_flows: bool = False) -> Dict[str, int]:
    """Write one dump per table and node; return the number of files per node."""
    written: Dict[str, int] = {}
    sb_tables = SB_TABLES + (SB_FLOW_TABLES if logical_flows else [])
    for node, pod in sorted(ovnkube_node_pods(kubectl, namespace).items()):
        node_dir = out / "network_logs" / "ovn-kubernetes" / node
        node_dir.mkdir(parents=True, exist_ok=True)
        for tool, tables in (("ovn-nbctl", NB_TABLES), ("ovn-sbctl", sb_tables)):
            for table in tables:
                text = kubectl.run(["exec", "-n", namespace, pod, "-c", DB_CONTAINER, "--",
                                    tool, "list", table])
                (node_dir / table_file_name(tool, table)).write_text(text, encoding="utf-8")
        written[node] = len(NB_TABLES) + len(sb_tables)
    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--output", type=Path, required=True, help="directory to write (must not exist)")
    parser.add_argument("--kubeconfig", help="kubeconfig file (default: kubectl's own resolution)")
    parser.add_argument("--kubectl", default="kubectl", help="kubectl binary (default: kubectl)")
    parser.add_argument("--ovn-namespace", default="ovn-kubernetes",
                        help="namespace of the ovnkube-node pods (default: ovn-kubernetes)")
    parser.add_argument("--logical-flows", action="store_true",
                        help="also dump the SB Logical_Flow and Logical_DP_Group tables")
    args = parser.parse_args(argv)

    if args.output.exists():
        print(f"error: {args.output} already exists", file=sys.stderr)
        return 2
    kubectl = Kubectl(args.kubectl, args.kubeconfig)
    try:
        counts = collect_kubernetes(kubectl, args.output)
        dumps = collect_ovn(kubectl, args.output, args.ovn_namespace, args.logical_flows)
    except (CollectError, OSError, json.JSONDecodeError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    for name, count in sorted(counts.items()):
        print(f"{name}: {count}")
    for node, files in dumps.items():
        print(f"ovn dumps for {node}: {files} tables")
    return 0


if __name__ == "__main__":
    sys.exit(main())
