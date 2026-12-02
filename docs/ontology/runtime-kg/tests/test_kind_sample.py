# ABOUT: Parses the committed KIND must-gather sample and checks what the R4 gate needs from it.
# ABOUT: NBDB and SBDB rows are present and every pod-network pod has its port in its node's zone.

import re
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))
from loader.parse_must_gather import MustGatherParser  # noqa: E402

SAMPLE = Path(__file__).parent.parent / "samples" / "kind" / "must-gather"


@pytest.fixture(scope="module")
def statements():
    return MustGatherParser(SAMPLE).parse_all()


def _pods():
    for path in sorted(SAMPLE.glob("namespaces/*/core/pods/*.yaml")):
        yield yaml.safe_load(path.read_text())


def _ports(statements):
    """Return the (name, zone) of every Logical_Switch_Port statement."""
    pattern = re.compile(r"CREATE \(lsp:LogicalSwitchPort \{\s*uuid: '[^']*',\s*zone: '([^']*)',\s*name: '([^']*)'")
    return {(m.group(2), m.group(1)) for s in statements for m in [pattern.search(s)] if m}


def test_sample_has_nbdb_and_sbdb_rows_for_every_zone(statements):
    zones = {p.name for p in (SAMPLE / "network_logs" / "ovn-kubernetes").iterdir()}
    assert zones == {"ovn-control-plane", "ovn-worker", "ovn-worker2"}
    for label in ("LogicalSwitch", "LogicalSwitchPort", "LogicalRouter", "ACL", "PortBinding", "Chassis"):
        for zone in zones:
            assert any(f"CREATE (" in s and f":{label} " in s and f"zone: '{zone}'" in s for s in statements), \
                (label, zone)


def test_every_pod_network_pod_has_its_port_in_its_node_zone(statements):
    ports = _ports(statements)
    pod_network = [p for p in _pods() if not p["spec"].get("hostNetwork")]
    assert len(pod_network) >= 6
    for pod in pod_network:
        name = f"{pod['metadata']['namespace']}_{pod['metadata']['name']}"
        assert (name, pod["spec"]["nodeName"]) in ports, name


def test_primary_udn_pod_also_has_a_port_on_its_network(statements):
    names = {name for name, _ in _ports(statements)}
    assert "tenant.blue.blue_tenant-blue_blue-a" in names


def test_host_network_pods_are_flagged(statements):
    host = [s for s in statements if "CREATE (p:Pod" in s and "hostNetwork: true" in s]
    assert host, "the sample has host-network pods such as ovnkube-node"
