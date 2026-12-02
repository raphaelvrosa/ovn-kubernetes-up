# ABOUT: Tests the generator that builds ovn-nbdb.ttl and ovn-sbdb.ttl from the libovsdb model packages.
# ABOUT: Uses small fixture packages in tmp_path and checks known facts against the real repository.

import shutil
import sys
from pathlib import Path

import pytest
from rdflib import OWL, RDF, RDFS, Graph, Literal, Namespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_ovn_tables  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
OVNK = Namespace("http://ovn-kubernetes.io/ontology#")
MODULE = "github.com/ovn-kubernetes/ovn-kubernetes/go-controller"


def _table_file(package: str, struct: str, table: str, fields: str) -> str:
    return (f"package {package}\n\n"
            f"const {struct}Table = \"{table}\"\n\n"
            "type (\n\tKind = string\n)\n\n"
            f"// {struct} defines an object in {table} table\n"
            f"type {struct} struct {{\n{fields}}}\n\n"
            f"func (a *{struct}) GetUUID() string {{\n\treturn a.UUID\n}}\n")


def _model_file(package: str, database: str, entries: dict) -> str:
    rows = "".join(f'\t\t"{table}": &{struct}{{}},\n' for table, struct in entries.items())
    return (f"package {package}\n\n"
            "func FullDatabaseModel() (model.ClientDBModel, error) {\n"
            f'\treturn model.NewClientDBModel("{database}", map[string]model.Model{{\n{rows}\t}})\n}}\n\n'
            f'var schema = `{{\n  "name": "{database}",\n  "version": "1.0.0"\n}}`\n')


UUID = '\tUUID string `ovsdb:"_uuid"`\n'
NAME = '\tName string `ovsdb:"name" validate:"max=63"`\n'


def _write_package(repo: Path, package: str, database: str, tables: dict) -> None:
    """tables maps struct name to (table name, struct field lines); replaces any earlier package."""
    directory = repo / "go-controller/pkg" / package
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    (directory / "gen.go").write_text(f"package {package}\n", encoding="utf-8")
    (directory / "model.go").write_text(
        _model_file(package, database, {table: struct for struct, (table, _) in tables.items()}), encoding="utf-8")
    for struct, (table, fields) in tables.items():
        (directory / f"{table.lower()}.go").write_text(_table_file(package, struct, table, fields), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "go-controller").mkdir()
    (tmp_path / "go-controller/go.mod").write_text("module example.org/mod/go-controller\n", encoding="utf-8")
    _write_package(tmp_path, "nbdb", "OVN_Northbound", {
        "LogicalSwitch": ("Logical_Switch", UUID + NAME + '\tPorts []string `ovsdb:"ports"`\n'),
        "LoadBalancer": ("Load_Balancer", UUID + NAME),
    })
    _write_package(tmp_path, "sbdb", "OVN_Southbound", {
        "LoadBalancer": ("Load_Balancer", UUID + '\tDatapaths []string `ovsdb:"datapaths"`\n'),
        "PortBinding": ("Port_Binding", UUID + '\tLogicalPort string `ovsdb:"logical_port"`\n'),
    })
    return tmp_path


def _graphs(texts):
    return (Graph().parse(data=texts["ovn-nbdb.ttl"], format="turtle"),
            Graph().parse(data=texts["ovn-sbdb.ttl"], format="turtle"))


def _columns(graph, cls):
    return {str(obj) for obj in graph.objects(cls, OVNK.hasColumn)}


def test_fixture_tables_become_classes(repo):
    northbound, southbound = _graphs(generate_ovn_tables.generate(repo))
    switch = OVNK.LogicalSwitch
    assert set(northbound.subjects(RDF.type, OWL.Class)) == {switch, OVNK.LoadBalancer}
    assert northbound.value(switch, RDFS.subClassOf) == OVNK.NBDBResource
    assert northbound.value(switch, OVNK.ovsdbTable) == Literal("Logical_Switch")
    assert northbound.value(switch, OVNK.ovsdbDatabase) == Literal("OVN_Northbound")
    assert northbound.value(switch, OVNK.goPackage) == Literal("example.org/mod/go-controller/pkg/nbdb")
    assert _columns(northbound, switch) == {"_uuid", "name", "ports"}
    assert northbound.value(switch, RDFS.comment) == Literal("A row of the Logical_Switch table of OVN_Northbound.")

    binding = OVNK.PortBinding
    assert southbound.value(binding, RDFS.subClassOf) == OVNK.SBDBResource
    assert southbound.value(binding, OVNK.ovsdbDatabase) == Literal("OVN_Southbound")
    assert southbound.value(binding, OVNK.goPackage) == Literal("example.org/mod/go-controller/pkg/sbdb")


def test_southbound_struct_sharing_a_northbound_name_gets_sb_prefix(repo):
    northbound, southbound = _graphs(generate_ovn_tables.generate(repo))
    assert _columns(northbound, OVNK.LoadBalancer) == {"_uuid", "name"}
    assert set(southbound.subjects(RDF.type, OWL.Class)) == {OVNK.SBLoadBalancer, OVNK.PortBinding}
    assert southbound.value(OVNK.SBLoadBalancer, OVNK.ovsdbTable) == Literal("Load_Balancer")
    assert _columns(southbound, OVNK.SBLoadBalancer) == {"_uuid", "datapaths"}


def test_prefixed_name_that_hits_another_struct_is_an_error(repo):
    _write_package(repo, "sbdb", "OVN_Southbound", {
        "LoadBalancer": ("Load_Balancer", UUID),
        "SBLoadBalancer": ("SB_Load_Balancer", UUID),
    })
    with pytest.raises(generate_ovn_tables.GeneratorError, match="Southbound class names are not unique"):
        generate_ovn_tables.generate(repo)


def test_model_map_that_disagrees_with_table_files_is_an_error(repo):
    (repo / "go-controller/pkg/nbdb/load_balancer.go").unlink()
    with pytest.raises(generate_ovn_tables.GeneratorError, match="table map disagrees"):
        generate_ovn_tables.generate(repo)


def test_table_file_without_struct_is_an_error(repo, capsys):
    path = repo / "go-controller/pkg/nbdb/logical_switch.go"
    path.write_text('package nbdb\n\nconst LogicalSwitchTable = "Logical_Switch"\n', encoding="utf-8")
    assert generate_ovn_tables.main(["--repo-root", str(repo)]) == 2
    assert "expected one struct named LogicalSwitch, found 0" in capsys.readouterr().err


def test_check_detects_drift_and_does_not_write(repo, tmp_path, capsys):
    out_dir = tmp_path / "out"
    args = ["--repo-root", str(repo), "--output-dir", str(out_dir)]
    assert generate_ovn_tables.main(args + ["--check"]) == 1
    assert not out_dir.exists()
    assert generate_ovn_tables.main(args) == 0
    first = {path.name: path.read_bytes() for path in out_dir.iterdir()}
    assert sorted(first) == ["ovn-nbdb.ttl", "ovn-sbdb.ttl"]
    assert generate_ovn_tables.main(args + ["--check"]) == 0
    assert generate_ovn_tables.main(args) == 0
    assert {path.name: path.read_bytes() for path in out_dir.iterdir()} == first

    with (repo / "go-controller/pkg/sbdb/port_binding.go").open("a", encoding="utf-8") as handle:
        handle.write('\ntype Extra struct {\n}\n')
    text = (repo / "go-controller/pkg/sbdb/port_binding.go").read_text(encoding="utf-8")
    (repo / "go-controller/pkg/sbdb/port_binding.go").write_text(
        text.replace('`ovsdb:"logical_port"`', '`ovsdb:"logical_port"`\n\tUp *bool `ovsdb:"up"`'), encoding="utf-8")
    capsys.readouterr()
    assert generate_ovn_tables.main(args + ["--check"]) == 1
    out = capsys.readouterr().out
    assert "DRIFT" in out and "ovn-sbdb.ttl" in out and "ovn-nbdb.ttl: " not in out


def test_real_repository_facts():
    northbound, southbound = _graphs(generate_ovn_tables.generate(REPO_ROOT))
    switch = OVNK.LogicalSwitch
    assert northbound.value(switch, OVNK.ovsdbTable) == Literal("Logical_Switch")
    assert northbound.value(switch, OVNK.ovsdbDatabase) == Literal("OVN_Northbound")
    assert northbound.value(switch, RDFS.subClassOf) == OVNK.NBDBResource
    assert northbound.value(switch, OVNK.goPackage) == Literal(f"{MODULE}/pkg/nbdb")
    assert {"ports", "name", "acls", "external_ids"} <= _columns(northbound, switch)

    assert southbound.value(OVNK.PortBinding, OVNK.ovsdbTable) == Literal("Port_Binding")
    assert southbound.value(OVNK.PortBinding, OVNK.ovsdbDatabase) == Literal("OVN_Southbound")
    assert southbound.value(OVNK.SBLoadBalancer, OVNK.ovsdbTable) == Literal("Load_Balancer")
    assert (OVNK.LoadBalancer, RDF.type, OWL.Class) not in southbound
    assert (OVNK.LoadBalancer, RDF.type, OWL.Class) in northbound

    nb_classes = set(northbound.subjects(RDF.type, OWL.Class))
    sb_classes = set(southbound.subjects(RDF.type, OWL.Class))
    assert not nb_classes & sb_classes
    # One class per table file of each package (gen.go and model.go excluded).
    assert len(nb_classes) == len(list((REPO_ROOT / "go-controller/pkg/nbdb").glob("*.go"))) - 2
    assert len(sb_classes) == len(list((REPO_ROOT / "go-controller/pkg/sbdb").glob("*.go"))) - 2


def test_committed_files_match_the_code():
    assert generate_ovn_tables.main(["--repo-root", str(REPO_ROOT), "--check"]) == 0
