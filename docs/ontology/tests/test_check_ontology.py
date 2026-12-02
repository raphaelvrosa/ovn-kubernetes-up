# ABOUT: Tests the ontology consistency check, with one fixture per kind of problem it reports.
# ABOUT: Uses small schema directories in tmp_path; the drift test copies the real schema.

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_ontology  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_SCHEMA = REPO_ROOT / "docs/ontology/schema"

HEAD = """\
@prefix ovnk: <http://ovn-kubernetes.io/ontology#> .
@prefix ctrl: <http://ovn-kubernetes.io/ontology/controller#> .
@prefix flow: <http://ovn-kubernetes.io/ontology/flow#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
"""

CORE = HEAD + """
ovnk:Controller a owl:Class ; rdfs:label "Controller" ; rdfs:comment "A controller." .
ovnk:Pod a owl:Class ; rdfs:label "Pod" ; rdfs:comment "A pod." ; ovnk:neo4jLabel "Pod" .
ovnk:Namespace a owl:Class ; rdfs:label "Namespace" ; rdfs:comment "A namespace." ; ovnk:neo4jLabel "Namespace" .
ovnk:dependsOn a owl:ObjectProperty ; rdfs:label "depends on" ; rdfs:comment "Depends." .
ovnk:inNamespace a owl:ObjectProperty ; rdfs:label "in namespace" ; rdfs:comment "In." ;
    ovnk:neo4jRelationship "IN_NAMESPACE" .
ovnk:hasDocumentation a owl:DatatypeProperty ; rdfs:label "doc" ; rdfs:comment "Doc." .
ovnk:neo4jLabel a owl:AnnotationProperty ; rdfs:label "label" ; rdfs:comment "Label." .
ovnk:neo4jRelationship a owl:AnnotationProperty ; rdfs:label "rel" ; rdfs:comment "Rel." .
ovnk:ovsdbTable a owl:AnnotationProperty ; rdfs:label "table" ; rdfs:comment "Table." .
ovnk:NBDBResource a owl:Class ; rdfs:label "NB" ; rdfs:comment "NB row." .
ovnk:writesOwnerType a owl:DatatypeProperty ; rdfs:label "writes owner type" ; rdfs:comment "Owner type." .
"""

GENERATED = HEAD + """
ctrl:a a ovnk:Controller ; rdfs:label "A" ; ovnk:hasDocumentation "docs/page.md" .
ctrl:b a ovnk:Controller ; rdfs:label "B" .
ovnk:LogicalSwitch a owl:Class ; rdfs:label "Logical_Switch" ; ovnk:ovsdbTable "Logical_Switch" ;
    rdfs:comment "A row of the Logical_Switch table of OVN_Northbound." ; rdfs:subClassOf ovnk:NBDBResource .
"""

RELATIONS = HEAD + """
ctrl:a ovnk:dependsOn ctrl:b ; ovnk:writesOwnerType "EgressIP" .
"""

GO_OWNER_TYPES = '''\
const (
	EgressIPOwnerType ownerType = "EgressIP"
	// NetworkPolicyPortIndexOwnerType is the old version of NetworkPolicyOwnerType, kept for sync only
	NetworkPolicyPortIndexOwnerType ownerType = "NetworkPolicyPortIndexOwnerType"
)
'''

EXTRACTOR = '''\
CYPHER = """
CREATE (p:Pod {name: 'x'});
MATCH (p:Pod), (ns:Namespace)
CREATE (p)-[:IN_NAMESPACE]->(ns);
"""
'''


@pytest.fixture
def repo(tmp_path):
    schema = tmp_path / "docs/ontology/schema"
    for sub in ("handwritten", "generated", "merged"):
        (schema / sub).mkdir(parents=True)
    (schema / "core.ttl").write_text(CORE, encoding="utf-8")
    (schema / "generated/controllers.ttl").write_text(GENERATED, encoding="utf-8")
    (schema / "handwritten/relations.ttl").write_text(RELATIONS, encoding="utf-8")
    (tmp_path / "docs/page.md").write_text("# page\n", encoding="utf-8")
    go_file = tmp_path / check_ontology.OWNER_TYPES_FILE
    go_file.parent.mkdir(parents=True)
    go_file.write_text(GO_OWNER_TYPES, encoding="utf-8")
    extractors = tmp_path / "extractors"
    extractors.mkdir()
    (extractors / "extract.py").write_text(EXTRACTOR, encoding="utf-8")
    return tmp_path


def _schema(repo: Path) -> Path:
    return repo / "docs/ontology/schema"


def _static_problems(repo: Path):
    """Run every check except drift, which needs the real generator inputs."""
    schema = _schema(repo)
    graphs, problems = check_ontology.parse_all(schema)
    problems += check_ontology.check_undeclared(schema, graphs)
    problems += check_ontology.check_dangling(schema, graphs)
    problems += check_ontology.check_labels(graphs)
    problems += check_ontology.check_retired_namespaces(schema)
    problems += check_ontology.check_paths(repo, graphs)
    problems += check_ontology.check_extractors(
        graphs, check_ontology.extractor_sources(repo, ["extractors"]))
    problems += check_ontology.check_owner_types(repo, graphs)
    return problems


def _append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_consistent_fixture_has_no_problems(repo):
    assert _static_problems(repo) == []


def test_parse_error(repo):
    (_schema(repo) / "handwritten/broken.ttl").write_text(HEAD + "ctrl:a ovnk:dependsOn .\n", encoding="utf-8")
    problems = _static_problems(repo)
    assert len(problems) == 1 and problems[0].startswith("parse: handwritten/broken.ttl")


def test_undeclared_term(repo):
    _append(_schema(repo) / "handwritten/relations.ttl", "ctrl:a ovnk:watches ovnk:Service .\n")
    problems = _static_problems(repo)
    assert "undeclared: ovnk:Service used in handwritten/relations.ttl" in problems
    assert "undeclared: ovnk:watches used in handwritten/relations.ttl" in problems
    assert len(problems) == 2


def test_term_declared_only_in_handwritten_file_is_undeclared(repo):
    _append(_schema(repo) / "handwritten/relations.ttl",
            'ovnk:notifies a owl:ObjectProperty ; rdfs:label "n" ; rdfs:comment "N." .\n')
    assert _static_problems(repo) == ["undeclared: ovnk:notifies used in handwritten/relations.ttl"]


def test_dangling_reference(repo):
    _append(_schema(repo) / "handwritten/relations.ttl", "ctrl:a ovnk:dependsOn ctrl:missing .\n")
    assert _static_problems(repo) == [
        "dangling: ctrl:missing is referenced in handwritten/relations.ttl but not defined"]


def test_dangling_flow_subject_without_type(repo):
    _append(_schema(repo) / "handwritten/relations.ttl", 'flow:f rdfs:label "F" .\n')
    assert _static_problems(repo) == [
        "dangling: flow:f is referenced in handwritten/relations.ttl but not defined"]


def test_missing_label_and_comment(repo):
    _append(_schema(repo) / "core.ttl", "ovnk:Node a owl:Class .\n")
    assert _static_problems(repo) == ["label: ovnk:Node has no rdfs:label",
                                      "label: ovnk:Node has no rdfs:comment"]


def test_generated_table_class_without_comment(repo):
    _append(_schema(repo) / "generated/controllers.ttl",
            'ovnk:ACL a owl:Class ; rdfs:label "ACL" ; ovnk:ovsdbTable "ACL" ; rdfs:subClassOf ovnk:NBDBResource .\n')
    assert _static_problems(repo) == ["label: ovnk:ACL has no rdfs:comment"]


def test_retired_namespace(repo):
    _append(_schema(repo) / "handwritten/relations.ttl",
            "@prefix runtime: <http://ovn-kubernetes.io/runtime#> .\n")
    assert _static_problems(repo) == [
        "namespace: handwritten/relations.ttl uses retired namespace http://ovn-kubernetes.io/runtime"]


@pytest.mark.parametrize("value", ["docs/missing.md", "https://example.org/page", "/etc/hosts"])
def test_bad_documentation_path(repo, value):
    _append(_schema(repo) / "handwritten/relations.ttl", f'ctrl:b ovnk:hasDocumentation "{value}" .\n')
    assert _static_problems(repo) == [
        f"path: ctrl:b ovnk:hasDocumentation {value!r} is not a repository path"]


def test_documentation_path_with_anchor(repo):
    _append(_schema(repo) / "handwritten/relations.ttl", 'ctrl:b ovnk:hasDocumentation "docs/page.md#x" .\n')
    assert _static_problems(repo) == []


def test_unmodelled_extractor_label_and_relationship(repo):
    _append(repo / "extractors/extract.py",
            'MORE = "MATCH (r:Router) CREATE (r)-[:ROUTES_TO]->(p:Pod);"\n')
    assert _static_problems(repo) == [
        "extractor: node label Router (in extract.py) has no class with ovnk:neo4jLabel",
        "extractor: relationship ROUTES_TO (in extract.py) has no property with ovnk:neo4jRelationship"]


def test_owner_type_in_the_code_without_a_controller(repo):
    _append(repo / check_ontology.OWNER_TYPES_FILE, 'const EgressQoSOwnerType ownerType = "EgressQoS"\n')
    assert _static_problems(repo) == [
        f"owner-type: EgressQoS ({check_ontology.OWNER_TYPES_FILE}) has no controller with ovnk:writesOwnerType"]


def test_owner_type_recorded_but_absent_from_the_code(repo):
    _append(_schema(repo) / "handwritten/relations.ttl", 'ctrl:b ovnk:writesOwnerType "Gone" .\n')
    assert _static_problems(repo) == [
        f"owner-type: ctrl:b ovnk:writesOwnerType 'Gone' is not an owner type in {check_ontology.OWNER_TYPES_FILE}"]


def test_missing_owner_types_file_is_reported(repo):
    (repo / check_ontology.OWNER_TYPES_FILE).unlink()
    assert _static_problems(repo) == [f"owner-type: {check_ontology.OWNER_TYPES_FILE} not found"]


def test_extractor_scan_ignores_python_slices_and_type_hints():
    labels, relationships = check_ontology.extractor_terms([])
    assert labels == {} and relationships == {}
    text = "def f(path: Path):\n    return items[i:LIMIT]\n"
    assert check_ontology._LABEL_RE.findall(text) == []  # pylint: disable=protected-access
    assert check_ontology._REL_RE.findall(text) == []  # pylint: disable=protected-access


def test_drift_is_reported(tmp_path):
    schema = tmp_path / "schema"
    shutil.copytree(REAL_SCHEMA, schema)
    assert check_ontology.check_drift(REPO_ROOT, schema) == []
    _append(schema / "generated/crds.ttl", 'crd:EgressIP rdfs:comment "edited by hand" .\n')
    problems = check_ontology.check_drift(REPO_ROOT, schema)
    assert [p.split(" --check")[0] for p in problems] == [
        "drift: generate_crds.py", "drift: build_ontology.py"]


def test_main_exits_one_and_lists_problems(repo, capsys):
    _append(_schema(repo) / "handwritten/relations.ttl", "ctrl:a ovnk:dependsOn ctrl:missing .\n")
    code = check_ontology.main(["--repo-root", str(repo), "--extractor-dir", "extractors"])
    out = capsys.readouterr().out
    assert code == 1
    assert "ERROR dangling: ctrl:missing" in out
    # Reason: the fixture has no generator inputs, so every generator fails its check.
    assert "ERROR drift: generate_crds.py" in out
