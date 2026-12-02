# ABOUT: Tests the generator that builds controllers.ttl from docs/controllers/controllers.yaml.
# ABOUT: Uses small fixture repositories in tmp_path and checks known facts against the real repository.

import sys
import textwrap
from pathlib import Path

import pytest
from rdflib import Graph, Literal, Namespace, RDF, RDFS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_controllers  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CTRL = Namespace("http://ovn-kubernetes.io/ontology/controller#")

REGISTRY = """\
controllers:
  - name: Widget Cluster
    tier: cluster-manager
    page: cluster-manager/widget-cluster.md
    e2e_features: [Widget]
    source: go-controller/pkg/clustermanager/widget/controller.go
    symbol: Controller
    purpose: Allocates widgets
  - name: Widget Tracker
    tier: network-manager
    page: networkmanager/widget-tracker.md
    tests:
      - go-controller/pkg/other/tracker_extra_test.go
    source: go-controller/pkg/networkmanager/tracker.go
    symbol: tracker
    purpose: Tracks widgets
  - name: Shared Watcher
    tier: zone
    page: ovn-controller/shared-watcher.md
    runs_in: [zone, cluster-manager]
    source: go-controller/pkg/controllers/watcher/watcher.go
    symbol: Watcher
    purpose: Shared watcher
not_documented:
  - {source: go-controller/pkg/node/routemanager/route_manager.go, symbol: Controller, kind: helper, runs_in: [node], reason: "Owns routes"}
  - {source: go-controller/pkg/node/vrfmanager/vrf_manager.go, symbol: Controller, kind: helper, runs_in: [node], reason: "Owns VRFs"}
  - {source: go-controller/pkg/csrapprover/approver.go, symbol: OVNKubeCSRController, kind: reconciler, runs_in: [identity], reason: "Approves CSRs"}
  - {source: go-controller/pkg/controllermanager/controller_manager.go, symbol: ControllerManager, kind: wiring, reason: "Wiring"}
"""

GO_FILES = {
    "go-controller/pkg/clustermanager/widget/controller.go": "package widget\n\ntype Controller struct{}\n",
    "go-controller/pkg/clustermanager/widget/controller_test.go": "package widget\n",
    "go-controller/pkg/networkmanager/tracker.go": "package networkmanager\n\ntype tracker struct{}\n",
    "go-controller/pkg/other/tracker_extra_test.go": "package other\n",
    "go-controller/pkg/controllers/watcher/watcher.go": "package watcher\n\ntype Watcher struct{}\n",
    "go-controller/pkg/node/routemanager/route_manager.go": "package routemanager\n\ntype Controller struct{}\n",
    "go-controller/pkg/node/vrfmanager/vrf_manager.go": "package vrfmanager\n\ntype Controller struct{}\n",
    "go-controller/pkg/csrapprover/approver.go": "package csrapprover\n\ntype OVNKubeCSRController struct{}\n",
    "go-controller/pkg/controllermanager/controller_manager.go": "package controllermanager\n\ntype ControllerManager struct{}\n",
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    _write(tmp_path / "go-controller/go.mod", "module example.org/mod/go-controller\n\ngo 1.26\n")
    _write(tmp_path / "docs/controllers/controllers.yaml", REGISTRY)
    for page in ("cluster-manager/widget-cluster.md", "networkmanager/widget-tracker.md",
                 "ovn-controller/shared-watcher.md"):
        _write(tmp_path / "docs/controllers" / page, "# page\n")
    for path, text in GO_FILES.items():
        _write(tmp_path / path, text)
    return tmp_path


def _graph(text: str) -> Graph:
    return Graph().parse(data=text, format="turtle")


def test_documented_controller_facts(repo):
    graph = _graph(generate_controllers.generate(repo))
    widget = CTRL["widget-cluster"]
    assert (widget, RDF.type, OVNK.Controller) in graph
    assert (widget, RDF.type, OVNK.ClusterController) in graph
    assert (widget, OVNK.runsIn, OVNK.ClusterManager) in graph
    assert (widget, RDFS.label, Literal("Widget Cluster")) in graph
    assert (widget, RDFS.comment, Literal("Allocates widgets")) in graph
    assert (widget, OVNK.goSymbol, Literal("Controller")) in graph
    assert (widget, OVNK.goPackage, Literal("example.org/mod/go-controller/pkg/clustermanager/widget")) in graph
    assert (widget, OVNK.hasDocumentation, Literal("docs/controllers/cluster-manager/widget-cluster.md")) in graph
    # Reason: the test file named after the source is found without being listed.
    assert (widget, OVNK.hasUnitTest,
            Literal("go-controller/pkg/clustermanager/widget/controller_test.go")) in graph
    assert (widget, OVNK.hasE2EFeature, Literal("Widget")) in graph


def test_network_manager_tier_runs_in_all_processes(repo):
    graph = _graph(generate_controllers.generate(repo))
    tracker = CTRL["widget-tracker"]
    assert set(graph.objects(tracker, OVNK.runsIn)) == {
        OVNK.ClusterManager, OVNK.OVNKubeController, OVNK.OVNKubeNode}
    assert {OVNK.ClusterController, OVNK.ZoneController, OVNK.NodeController} <= set(
        graph.objects(tracker, RDF.type))
    assert (tracker, OVNK.hasUnitTest, Literal("go-controller/pkg/other/tracker_extra_test.go")) in graph


def test_runs_in_overrides_tier(repo):
    graph = _graph(generate_controllers.generate(repo))
    watcher = CTRL["shared-watcher"]
    assert set(graph.objects(watcher, OVNK.runsIn)) == {OVNK.OVNKubeController, OVNK.ClusterManager}
    assert (watcher, RDF.type, OVNK.NodeController) not in graph


def test_undocumented_reconcilers_and_helpers(repo):
    graph = _graph(generate_controllers.generate(repo))
    csr = CTRL["ovn-kube-csr-controller"]
    assert (csr, RDF.type, OVNK.Controller) in graph
    assert (csr, OVNK.controllerKind, Literal("reconciler")) in graph
    assert not list(graph.objects(csr, OVNK.hasDocumentation))
    # Reason: helpers whose symbol is just Controller are named after their package.
    assert (CTRL["routemanager"], OVNK.controllerKind, Literal("helper")) in graph
    assert (CTRL["vrfmanager"], OVNK.controllerKind, Literal("helper")) in graph
    assert (CTRL["controller"], None, None) not in graph
    assert not list(graph.subjects(OVNK.goSymbol, Literal("ControllerManager")))


def test_undocumented_label_names_package_and_symbol(repo):
    graph = _graph(generate_controllers.generate(repo))
    # Reason: several helpers share the symbol Controller; the package tells them apart.
    assert (CTRL["routemanager"], RDFS.label, Literal("routemanager.Controller")) in graph
    assert (CTRL["ovn-kube-csr-controller"], RDFS.label, Literal("csrapprover.OVNKubeCSRController")) in graph


def test_undocumented_runs_in(repo):
    graph = _graph(generate_controllers.generate(repo))
    csr = CTRL["ovn-kube-csr-controller"]
    assert set(graph.objects(csr, OVNK.runsIn)) == {OVNK.OVNKubeIdentity}
    assert (csr, RDF.type, OVNK.IdentityController) in graph
    assert set(graph.objects(CTRL["routemanager"], OVNK.runsIn)) == {OVNK.OVNKubeNode}
    assert (CTRL["routemanager"], RDF.type, OVNK.NodeController) in graph


def test_undocumented_without_runs_in_fails(repo):
    registry = repo / "docs/controllers/controllers.yaml"
    text = registry.read_text(encoding="utf-8").replace("kind: helper, runs_in: [node], reason: \"Owns VRFs\"",
                                                       "kind: helper, reason: \"Owns VRFs\"")
    registry.write_text(text, encoding="utf-8")
    with pytest.raises(generate_controllers.GeneratorError, match="Controller.*runs_in"):
        generate_controllers.generate(repo)


def test_output_is_deterministic(repo):
    assert generate_controllers.generate(repo) == generate_controllers.generate(repo)


def test_kebab_case():
    assert generate_controllers.kebab("OVNKubeCSRController") == "ovn-kube-csr-controller"
    assert generate_controllers.kebab("managementPortController") == "management-port-controller"
    assert generate_controllers.kebab("UDNManagementPortController") == "udn-management-port-controller"


def test_undocumented_name_colliding_with_page_fails(repo):
    registry = repo / "docs/controllers/controllers.yaml"
    text = registry.read_text(encoding="utf-8").replace(
        "symbol: OVNKubeCSRController", "symbol: SharedWatcher")
    registry.write_text(text, encoding="utf-8")
    _write(repo / "go-controller/pkg/csrapprover/approver.go", "package csrapprover\n\ntype SharedWatcher struct{}\n")
    with pytest.raises(generate_controllers.GeneratorError, match="shared-watcher"):
        generate_controllers.generate(repo)


def test_duplicate_page_slug_fails(repo):
    registry = repo / "docs/controllers/controllers.yaml"
    text = registry.read_text(encoding="utf-8").replace(
        "page: ovn-controller/shared-watcher.md", "page: ovn-controller/widget-cluster.md")
    registry.write_text(text, encoding="utf-8")
    _write(repo / "docs/controllers/ovn-controller/widget-cluster.md", "# page\n")
    with pytest.raises(generate_controllers.GeneratorError, match="widget-cluster"):
        generate_controllers.generate(repo)


def test_invalid_runs_in_fails(repo):
    registry = repo / "docs/controllers/controllers.yaml"
    text = registry.read_text(encoding="utf-8").replace("runs_in: [zone, cluster-manager]", "runs_in: [master]")
    registry.write_text(text, encoding="utf-8")
    with pytest.raises(generate_controllers.GeneratorError, match="master"):
        generate_controllers.generate(repo)


def test_missing_source_fails(repo):
    (repo / "go-controller/pkg/networkmanager/tracker.go").unlink()
    with pytest.raises(generate_controllers.GeneratorError, match="tracker.go"):
        generate_controllers.generate(repo)


def test_check_reports_drift(repo, tmp_path_factory, capsys):
    out_dir = tmp_path_factory.mktemp("out")
    args = ["--repo-root", str(repo), "--output-dir", str(out_dir)]
    assert generate_controllers.main(args) == 0
    assert generate_controllers.main(args + ["--check"]) == 0
    (out_dir / "controllers.ttl").write_text("# stale\n", encoding="utf-8")
    assert generate_controllers.main(args + ["--check"]) == 1
    assert "DRIFT" in capsys.readouterr().out


def test_real_repository_known_facts():
    graph = _graph(generate_controllers.generate(REPO_ROOT))
    node = CTRL["node-controller"]
    assert set(graph.objects(node, OVNK.runsIn)) == {OVNK.OVNKubeController, OVNK.ClusterManager}
    assert (CTRL["egressip-cluster"], OVNK.goPackage,
            Literal("github.com/ovn-kubernetes/ovn-kubernetes/go-controller/pkg/clustermanager")) in graph
    assert len(set(graph.subjects(RDF.type, OVNK.Controller))) > 40
    # Reason: controller-relations.ttl refers to these names.
    for slug in ("ovn-kube-csr-controller", "management-port-controller",
                 "udn-management-port-controller", "routemanager", "iprulemanager"):
        assert (CTRL[slug], RDF.type, OVNK.Controller) in graph
    # Reason: the CSR approver is started by ovnkube-identity, not by ovnkube.
    assert set(graph.objects(CTRL["ovn-kube-csr-controller"], OVNK.runsIn)) == {OVNK.OVNKubeIdentity}
    for controller in set(graph.subjects(RDF.type, OVNK.Controller)):
        assert list(graph.objects(controller, OVNK.runsIn)), controller
