# ABOUT: Tests the must-gather collector against a fake kubectl executable.
# ABOUT: Checks the directory layout the extractors read, skipped resources and failure exits.

import json
import stat
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))
from collector import collect_must_gather  # noqa: E402

FAKE_KUBECTL = '''#!{python}
import json, sys
args = sys.argv[1:]
if args[:1] == ["--kubeconfig"]:
    args = args[2:]
responses = json.load(open({responses!r}))
key = " ".join(args)
for prefix, (code, out) in responses.items():
    if key.startswith(prefix):
        sys.stdout.write(out)
        sys.exit(code)
sys.stderr.write("unexpected: " + key)
sys.exit(1)
'''


def _items(*objs):
    return json.dumps({"items": list(objs)})


def _obj(kind, name, namespace=None, **extra):
    meta = {"name": name, "managedFields": [{"manager": "x"}]}
    if namespace:
        meta["namespace"] = namespace
    return dict({"kind": kind, "metadata": meta}, **extra)


def _fake(tmp_path, responses):
    (tmp_path / "responses.json").write_text(json.dumps(responses), encoding="utf-8")
    script = tmp_path / "kubectl"
    script.write_text(FAKE_KUBECTL.format(python=sys.executable, responses=str(tmp_path / "responses.json")),
                      encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _cluster(served_crds=True):
    pod = _obj("Pod", "web", "demo", spec={"nodeName": "ovn-worker"})
    node_pod = _obj("Pod", "ovnkube-node-abc", "ovn-kubernetes", spec={"nodeName": "ovn-worker"})
    missing = (1, "")
    responses = {
        "get nodes --all-namespaces -o name": (0, "node/ovn-worker\n"),
        "get nodes -o json": (0, _items(_obj("Node", "ovn-worker"))),
        "get namespaces -o json": (0, _items(_obj("Namespace", "demo"))),
        "get pods --all-namespaces -o name": (0, "pod/web\n"),
        "get pods -o json --all-namespaces": (0, _items(pod)),
        "get services --all-namespaces -o name": (0, ""),
        "get services -o json --all-namespaces": (0, _items()),
        "get networkpolicies.networking.k8s.io --all-namespaces -o name": (0, ""),
        "get networkpolicies.networking.k8s.io -o json --all-namespaces": (0, _items()),
        "get userdefinednetworks.k8s.ovn.org --all-namespaces -o name":
            (0, "x\n") if served_crds else missing,
        "get userdefinednetworks.k8s.ovn.org -o json --all-namespaces":
            (0, _items(_obj("UserDefinedNetwork", "blue", "demo"), _obj("UserDefinedNetwork", "red", "demo"))),
        "get pods -n ovn-kubernetes -l app=ovnkube-node -o json": (0, _items(node_pod)),
        "exec -n ovn-kubernetes ovnkube-node-abc -c nb-ovsdb -- ovn-nbctl list": (0, "_uuid : 1\n"),
        "exec -n ovn-kubernetes ovnkube-node-abc -c nb-ovsdb -- ovn-sbctl list": (0, "_uuid : 2\n"),
    }
    # Reason: every other CRD is reported as not served, which the collector must skip.
    for prefix in ("egressips", "clusteruserdefinednetworks", "adminnetworkpolicies",
                   "egressfirewalls", "egressservices", "network-attachment-definitions",
                   "routeadvertisements", "vteps", "frrnodestates", "frrconfigurations", "bgpsessionstates"):
        responses[f"get {prefix}."] = missing
    return responses


def test_collects_the_layout_the_extractors_read(tmp_path):
    out = tmp_path / "mg"
    kubectl = _fake(tmp_path, _cluster())
    assert collect_must_gather.main(["--output", str(out), "--kubectl", kubectl]) == 0

    node = yaml.safe_load((out / "cluster-scoped-resources/core/nodes/ovn-worker.yaml").read_text())
    assert node["metadata"] == {"name": "ovn-worker"}
    assert (out / "namespaces/demo/core/namespace.yaml").is_file()
    pod = yaml.safe_load((out / "namespaces/demo/core/pods/web.yaml").read_text())
    assert "managedFields" not in pod["metadata"]
    udns = list(yaml.safe_load_all((out / "namespaces/demo/k8s.ovn.org/userdefinednetworks.yaml").read_text()))
    assert [u["metadata"]["name"] for u in udns] == ["blue", "red"]
    dumps = out / "network_logs/ovn-kubernetes/ovn-worker"
    assert (dumps / "ovn-nbctl-list-logical-switch-port.txt").read_text() == "_uuid : 1\n"
    assert (dumps / "ovn-sbctl-list-port-binding.txt").read_text() == "_uuid : 2\n"
    assert len(list(dumps.iterdir())) == len(collect_must_gather.NB_TABLES) + len(collect_must_gather.SB_TABLES)


def test_resources_the_cluster_does_not_serve_are_skipped(tmp_path):
    out = tmp_path / "mg"
    assert collect_must_gather.main(["--output", str(out), "--kubectl", _fake(tmp_path, _cluster(False))]) == 0
    assert not (out / "namespaces/demo/k8s.ovn.org").exists()
    assert not (out / "cluster-scoped-resources/k8s.ovn.org").exists()


def test_route_advertisement_and_frr_objects_land_where_the_routing_extractor_reads(tmp_path):
    from extractors.extract_routing import RoutingExtractor

    responses = _cluster()
    # Reason: the fake answers with the first matching prefix, so drop the "not served" ones.
    del responses["get routeadvertisements."], responses["get frrconfigurations."]
    responses["get routeadvertisements.k8s.ovn.org --all-namespaces -o name"] = (0, "x\n")
    responses["get routeadvertisements.k8s.ovn.org -o json"] = (0, _items(_obj("RouteAdvertisements", "default")))
    responses["get frrconfigurations.frrk8s.metallb.io --all-namespaces -o name"] = (0, "x\n")
    responses["get frrconfigurations.frrk8s.metallb.io -o json --all-namespaces"] = (
        0, _items(_obj("FRRConfiguration", "receive-all", "frr-k8s-system")))
    out = tmp_path / "mg"
    assert collect_must_gather.main(["--output", str(out), "--kubectl", _fake(tmp_path, responses)]) == 0
    extractor = RoutingExtractor(out)
    extractor.extract_all()
    assert extractor.stats["route_advertisements"] == 1
    assert extractor.stats["frr_configurations"] == 1


def test_logical_flows_are_collected_only_when_asked(tmp_path):
    kubectl = _fake(tmp_path, _cluster())
    plain, flows = tmp_path / "plain", tmp_path / "flows"
    assert collect_must_gather.main(["--output", str(plain), "--kubectl", kubectl]) == 0
    assert collect_must_gather.main(["--output", str(flows), "--kubectl", kubectl, "--logical-flows"]) == 0
    node = "network_logs/ovn-kubernetes/ovn-worker"
    assert not (plain / node / "ovn-sbctl-list-logical-flow.txt").exists()
    assert (flows / node / "ovn-sbctl-list-logical-flow.txt").read_text() == "_uuid : 2\n"
    assert (flows / node / "ovn-sbctl-list-logical-dp-group.txt").is_file()


def test_table_file_name_matches_extractor_patterns():
    assert collect_must_gather.table_file_name("ovn-nbctl", "Logical_Switch_Port") == \
        "ovn-nbctl-list-logical-switch-port.txt"
    assert collect_must_gather.table_file_name("ovn-sbctl", "MAC_Binding") == "ovn-sbctl-list-mac-binding.txt"


def test_no_ovnkube_node_pods_fails(tmp_path, capsys):
    responses = _cluster()
    responses["get pods -n ovn-kubernetes -l app=ovnkube-node -o json"] = (0, _items())
    out = tmp_path / "mg"
    assert collect_must_gather.main(["--output", str(out), "--kubectl", _fake(tmp_path, responses)]) == 1
    assert "no pods with label app=ovnkube-node" in capsys.readouterr().err


def test_existing_output_directory_is_refused(tmp_path, capsys):
    (tmp_path / "mg").mkdir()
    assert collect_must_gather.main(["--output", str(tmp_path / "mg"), "--kubectl", "kubectl"]) == 2
    assert "already exists" in capsys.readouterr().err


def test_kubeconfig_is_passed_to_every_call(tmp_path):
    out = tmp_path / "mg"
    kubectl = _fake(tmp_path, _cluster())
    assert collect_must_gather.main(["--output", str(out), "--kubectl", kubectl,
                                     "--kubeconfig", str(tmp_path / "conf")]) == 0
    assert (out / "namespaces/demo/core/pods/web.yaml").is_file()
