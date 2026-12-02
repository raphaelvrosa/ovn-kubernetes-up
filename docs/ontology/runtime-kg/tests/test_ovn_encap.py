# ABOUT: Tests extraction of SB Encap rows, the tunnel endpoint each chassis uses, and the zone-local
# ABOUT: link from a chassis to its encapsulations.

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from extractors.extract_ovn_sbdb import OVNSBDBExtractor  # noqa: E402
from extractors import ovn_cross_references  # noqa: E402

ENCAP = """\
_uuid               : 91802ab8-1c17-4bb6-820c-3ae6478c92b6
chassis_name        : "bcc746c1-2913-4f97-86f8-bbbaab845cca"
ip                  : "172.18.0.3"
options             : {csum="true"}
type                : geneve
"""


def test_encap_records_chassis_type_and_tunnel_ip(tmp_path):
    dump = tmp_path / "network_logs/ovn-kubernetes/ovn-worker/ovn-sbctl-list-encap.txt"
    dump.parent.mkdir(parents=True)
    dump.write_text(ENCAP, encoding="utf-8")
    extractor = OVNSBDBExtractor(tmp_path)
    statements = [s for s in extractor.extract_all() if s.startswith("CREATE (e:Encap")]
    assert extractor.stats["encaps"] == 1 and extractor.stats["errors"] == 0
    assert len(statements) == 1
    encap = statements[0]
    assert "zone: 'ovn-worker'" in encap and "chassis_name: 'bcc746c1-2913-4f97-86f8-bbbaab845cca'" in encap
    assert "type: 'geneve'" in encap and "ip: '172.18.0.3'" in encap


def test_no_encap_dump_yields_no_encaps(tmp_path):
    extractor = OVNSBDBExtractor(tmp_path)
    extractor.extract_all()
    assert extractor.stats["encaps"] == 0


def test_chassis_links_its_encaps_inside_one_zone():
    rule = [s for s in ovn_cross_references.SBDB_CROSS_REFERENCES.split(";") if "(ch)-[:HAS_ENCAP]->(e)" in s]
    assert len(rule) == 1
    assert "name: e.chassis_name" in rule[0] and "zone: e.zone" in rule[0]
