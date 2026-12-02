# ABOUT: Tests the generator that builds crds.ttl from the CRD manifests and Go API packages.
# ABOUT: Uses small fixture repositories in tmp_path and checks known facts against the real repository.

import sys
import textwrap
from pathlib import Path

import pytest
from rdflib import Graph, Literal, Namespace, RDF

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_crds  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
CRD = Namespace("http://ovn-kubernetes.io/ontology/crd#")
MODULE = "github.com/ovn-kubernetes/ovn-kubernetes/go-controller"

WIDGET_CRD = """\
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata:
  name: widgets.k8s.ovn.org
spec:
  group: k8s.ovn.org
  names:
    kind: Widget
    plural: widgets
  scope: Namespaced
  versions:
  - name: v1beta1
    served: true
    storage: true
    schema:
      openAPIV3Schema:
        type: object
        properties:
          metadata:
            type: object
          spec:
            type: object
            properties:
              size:
                type: integer
              rules:
                type: array
                items:
                  type: object
                  properties:
                    port:
                      type: object
                      properties:
                        number:
                          type: integer
          status:
            type: object
            properties:
              phase:
                type: string
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    _write(tmp_path / "go-controller/go.mod", "module example.org/mod/go-controller\n\ngo 1.26\n")
    _write(tmp_path / "helm/ovn-kubernetes/crds/k8s.ovn.org_widgets.yaml", WIDGET_CRD)
    _write(tmp_path / "go-controller/pkg/crd/widget/v1beta1/types.go",
           "package v1beta1\n\ntype Widget struct {\n}\n\ntype WidgetList struct {\n}\n")
    return tmp_path


def _graph(text: str) -> Graph:
    return Graph().parse(data=text, format="turtle")


def test_fixture_crd_becomes_one_individual(repo):
    text, excluded = generate_crds.generate(repo)
    graph = _graph(text)
    widget = CRD.Widget
    assert excluded == []
    assert list(graph.subjects(RDF.type, OVNK.CRD)) == [widget]
    assert graph.value(widget, OVNK.kind) == Literal("Widget")
    assert graph.value(widget, OVNK.apiGroup) == Literal("k8s.ovn.org")
    assert graph.value(widget, OVNK.apiVersion) == Literal("v1beta1")
    assert graph.value(widget, OVNK.scope) == Literal("Namespaced")
    assert graph.value(widget, OVNK.plural) == Literal("widgets")
    assert graph.value(widget, OVNK.goPackage) == Literal("example.org/mod/go-controller/pkg/crd/widget/v1beta1")
    assert graph.value(widget, OVNK.hasDocumentation) is None


def test_fields_stop_two_levels_below_spec_and_status(repo):
    graph = _graph(generate_crds.generate(repo)[0])
    fields = {str(obj) for obj in graph.objects(CRD.Widget, OVNK.hasField)}
    # rules is a list of objects: its item fields count as the second level,
    # and port.number, a third level, is left out.
    assert fields == {"spec.size", "spec.rules", "spec.rules.port", "status.phase"}


def test_documentation_page_is_linked_when_it_exists(repo):
    _write(repo / "docs/api-reference/crds/widget.md", "# Widget\n")
    graph = _graph(generate_crds.generate(repo)[0])
    assert graph.value(CRD.Widget, OVNK.hasDocumentation) == Literal("docs/api-reference/crds/widget.md")


def test_other_groups_and_non_crd_documents_are_excluded(repo):
    _write(repo / "helm/ovn-kubernetes/crds/other.yaml",
           WIDGET_CRD.replace("group: k8s.ovn.org", "group: example.org").replace("Widget", "Gadget"))
    _write(repo / "helm/ovn-kubernetes/crds/zz-configmap.yaml", "apiVersion: v1\nkind: ConfigMap\n")
    text, excluded = generate_crds.generate(repo)
    assert list(_graph(text).subjects(RDF.type, OVNK.CRD)) == [CRD.Widget]
    assert excluded == ["other.yaml: group example.org is not k8s.ovn.org",
                        "zz-configmap.yaml: not a CustomResourceDefinition"]


def test_missing_go_package_is_an_error(repo):
    (repo / "go-controller/pkg/crd/widget/v1beta1/types.go").unlink()
    with pytest.raises(generate_crds.GeneratorError, match="Widget v1beta1.*no package"):
        generate_crds.generate(repo)


def test_kind_declared_in_two_packages_is_an_error(repo):
    _write(repo / "go-controller/pkg/crd/copy/v1beta1/types.go", "package v1beta1\n\ntype Widget struct {\n}\n")
    with pytest.raises(generate_crds.GeneratorError, match="exactly one Go API package"):
        generate_crds.generate(repo)


def test_directory_without_crds_is_an_error(repo, capsys):
    (repo / "helm/ovn-kubernetes/crds/k8s.ovn.org_widgets.yaml").unlink()
    assert generate_crds.main(["--repo-root", str(repo)]) == 2
    assert "no k8s.ovn.org CustomResourceDefinition" in capsys.readouterr().err


def test_check_detects_drift_and_does_not_write(repo, tmp_path, capsys):
    out_dir = tmp_path / "out"
    args = ["--repo-root", str(repo), "--output-dir", str(out_dir)]
    assert generate_crds.main(args + ["--check"]) == 1
    assert not out_dir.exists()
    assert generate_crds.main(args) == 0
    first = (out_dir / "crds.ttl").read_bytes()
    assert generate_crds.main(args + ["--check"]) == 0
    assert generate_crds.main(args) == 0
    assert (out_dir / "crds.ttl").read_bytes() == first

    (out_dir / "crds.ttl").write_text(first.decode().replace("widgets", "gadgets"), encoding="utf-8")
    capsys.readouterr()
    assert generate_crds.main(args + ["--check"]) == 1
    assert "DRIFT" in capsys.readouterr().out


def test_real_repository_facts():
    text, excluded = generate_crds.generate(REPO_ROOT)
    graph = _graph(text)
    kinds = {str(obj) for obj in graph.objects(None, OVNK.kind)}
    assert excluded == []
    assert len(set(graph.subjects(RDF.type, OVNK.CRD))) == 13
    assert kinds == {
        "AdminPolicyBasedExternalRoute", "ClusterNetworkConnect", "ClusterUserDefinedNetwork",
        "EgressFirewall", "EgressIP", "EgressQoS", "EgressService", "NetworkQoS",
        "RouteAdvertisements", "Uplink", "UplinkState", "UserDefinedNetwork", "VTEP"}

    assert graph.value(CRD.EgressIP, OVNK.scope) == Literal("Cluster")
    assert graph.value(CRD.EgressIP, OVNK.apiVersion) == Literal("v1")
    assert graph.value(CRD.EgressIP, OVNK.plural) == Literal("egressips")
    assert graph.value(CRD.EgressIP, OVNK.goPackage) == Literal(f"{MODULE}/pkg/crd/egressip/v1")
    assert graph.value(CRD.EgressIP, OVNK.hasDocumentation) == Literal("docs/api-reference/crds/egressip.md")
    assert Literal("spec.egressIPs") in set(graph.objects(CRD.EgressIP, OVNK.hasField))

    alpha = {str(subject).rsplit("#", 1)[1] for subject in graph.subjects(OVNK.apiVersion, Literal("v1alpha1"))}
    assert alpha == {"NetworkQoS", "Uplink", "UplinkState"}
    assert graph.value(CRD.UplinkState, OVNK.goPackage) == Literal(f"{MODULE}/pkg/crd/uplink/v1alpha1")
    assert graph.value(CRD.ClusterUserDefinedNetwork, OVNK.goPackage) == Literal(
        f"{MODULE}/pkg/crd/userdefinednetwork/v1")
    assert all((subject, OVNK.apiGroup, Literal("k8s.ovn.org")) in graph
               for subject in graph.subjects(RDF.type, OVNK.CRD))


def test_committed_file_matches_the_code():
    assert generate_crds.main(["--repo-root", str(REPO_ROOT), "--check"]) == 0
