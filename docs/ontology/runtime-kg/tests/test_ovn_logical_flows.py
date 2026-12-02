# ABOUT: Tests extraction of SB Logical_Flow rows, collected on request, and their links to the
# ABOUT: datapath bindings they run on, directly or through a Logical_DP_Group.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_ovn_sbdb import OVNSBDBExtractor  # noqa: E402
from extractors import ovn_cross_references  # noqa: E402

FLOWS = r'''_uuid               : 88351400-a063-4d3c-a4f9-9e3e7ca5b59a
actions             : "eth.dst = eth.src; arp.op = 2; output;"
external_ids        : {source="northd.c:11125", stage-hint=e7c6e3cb, stage-name=ls_in_arp_rsp}
logical_datapath    : []
logical_dp_group    : e975d7ac-4c57-4729-801e-3a10c4331a04
match               : "arp.tpa == 100.88.0.2 && arp.op == 1"
pipeline            : ingress
priority            : 50
table_id            : 27

_uuid               : a3f70401-1edc-487c-83b1-dd714fb082f6
actions             : "reg0[18] = 1; next;"
external_ids        : {source="northd.c:6627", stage-hint="8281fc20", stage-name=ls_in_check_port_sec}
logical_datapath    : c654d7f9-b776-4864-9768-ee9472b73e1f
logical_dp_group    : []
match               : "inport == \"tstor-ovn-worker\""
pipeline            : ingress
priority            : 70
table_id            : 1
'''

GROUPS = '''_uuid               : e975d7ac-4c57-4729-801e-3a10c4331a04
datapaths           : [6978832c-c2cc-4b07-bfe6-6b3dc63e87b7, c654d7f9-b776-4864-9768-ee9472b73e1f]
'''


def _dump(root: Path, table: str, text: str) -> None:
    path = root / "network_logs/ovn-kubernetes/ovn-worker" / f"ovn-sbctl-list-{table}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def flows(tmp_path):
    _dump(tmp_path, "logical-flow", FLOWS)
    _dump(tmp_path, "logical-dp-group", GROUPS)
    extractor = OVNSBDBExtractor(tmp_path)
    statements = extractor.extract_all()
    assert extractor.stats["errors"] == 0 and extractor.stats["logical_flows"] == 2
    return {s.split("uuid: '")[1][:36]: s for s in statements if s.startswith("CREATE (lf:LogicalFlow")}


def test_flow_records_pipeline_table_stage_priority_match_and_actions(flows):
    flow = flows["a3f70401-1edc-487c-83b1-dd714fb082f6"]
    assert "zone: 'ovn-worker'" in flow and "pipeline: 'ingress'" in flow
    assert "table_id: 1" in flow and "priority: 70" in flow
    assert "stage_name: 'ls_in_check_port_sec'" in flow and "source: 'northd.c:6627'" in flow
    assert "actions: 'reg0[18] = 1; next;'" in flow
    assert "datapaths: ['c654d7f9-b776-4864-9768-ee9472b73e1f']" in flow


def test_flow_on_a_datapath_group_lists_every_datapath_of_the_group(flows):
    flow = flows["88351400-a063-4d3c-a4f9-9e3e7ca5b59a"]
    assert "datapaths: ['6978832c-c2cc-4b07-bfe6-6b3dc63e87b7', 'c654d7f9-b776-4864-9768-ee9472b73e1f']" in flow


def test_flow_with_an_unknown_group_has_no_datapaths(tmp_path):
    _dump(tmp_path, "logical-flow", FLOWS)
    statements = OVNSBDBExtractor(tmp_path).extract_all()
    grouped = [s for s in statements if "88351400-a063-4d3c-a4f9-9e3e7ca5b59a" in s]
    assert len(grouped) == 1 and "datapaths: []" in grouped[0]


def test_flows_link_to_their_datapaths_inside_one_zone():
    rule = [s for s in ovn_cross_references.SBDB_CROSS_REFERENCES.split(";") if "(lf)-[:IN_DATAPATH]->(dp)" in s]
    assert len(rule) == 1
    assert "UNWIND lf.datapaths" in rule[0] and "zone: lf.zone" in rule[0]


def test_no_flow_dump_yields_no_flows(tmp_path):
    extractor = OVNSBDBExtractor(tmp_path)
    extractor.extract_all()
    assert extractor.stats["logical_flows"] == 0 and extractor.stats["errors"] == 0
