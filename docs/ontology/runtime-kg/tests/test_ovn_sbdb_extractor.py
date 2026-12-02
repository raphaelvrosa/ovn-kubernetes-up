#!/usr/bin/env python3
# ABOUT: Unit tests for the OVN Southbound DB extractor (ovn-sbctl list dumps to Cypher).
# ABOUT: Uses the ovn-sbctl fixtures in tests/fixtures.
"""
Unit tests for OVN SBDB extractor
"""

import pytest
from pathlib import Path
import sys
import tempfile
import shutil

# Add parent directory to path to import extractor
sys.path.insert(0, str(Path(__file__).parent.parent))

from extractors.extract_ovn_sbdb import OVNSBDBExtractor


@pytest.fixture
def fixtures_dir():
    """Return path to test fixtures directory."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def temp_must_gather(fixtures_dir):
    """Create a temporary must-gather-like directory structure for SBDB data."""
    temp_dir = tempfile.mkdtemp()
    temp_path = Path(temp_dir)

    # Create must-gather directory structure for SBDB data
    ovn_dir = temp_path / "network_logs" / "ovn-kubernetes"
    ovn_dir.mkdir(parents=True)

    # Copy SBDB fixture files
    shutil.copy(
        fixtures_dir / "ovn-sbctl-list-chassis.txt",
        ovn_dir / "ovn-sbctl-list-chassis.txt"
    )
    shutil.copy(
        fixtures_dir / "ovn-sbctl-list-datapath-binding.txt",
        ovn_dir / "ovn-sbctl-list-datapath-binding.txt"
    )
    shutil.copy(
        fixtures_dir / "ovn-sbctl-list-port-binding.txt",
        ovn_dir / "ovn-sbctl-list-port-binding.txt"
    )
    shutil.copy(
        fixtures_dir / "ovn-sbctl-list-mac-binding.txt",
        ovn_dir / "ovn-sbctl-list-mac-binding.txt"
    )

    yield temp_path

    # Cleanup
    shutil.rmtree(temp_dir)


class TestOVNSBDBExtractor:
    """Test cases for OVNSBDBExtractor."""

    def test_parse_ovn_list_output_chassis(self):
        """Test parsing ovn-sbctl list Chassis output."""
        content = """_uuid               : ch1-1234
name                : "worker-1"
hostname            : "worker-1"
encaps              : [enc1]
other_config        : {}
"""
        extractor = OVNSBDBExtractor(Path("/tmp"))
        chassis_list = extractor._parse_ovn_list_output(content, "Chassis")

        assert len(chassis_list) == 1
        assert chassis_list[0]['_uuid'] == 'ch1-1234'
        assert chassis_list[0]['name'] == 'worker-1'
        assert chassis_list[0]['hostname'] == 'worker-1'

    def test_parse_ovn_list_output_multiple_records(self):
        """Test parsing multiple records from ovn-sbctl list output."""
        content = """_uuid               : ch1
name                : "chassis-1"

_uuid               : ch2
name                : "chassis-2"
"""
        extractor = OVNSBDBExtractor(Path("/tmp"))
        records = extractor._parse_ovn_list_output(content, "Chassis")

        assert len(records) == 2
        assert records[0]['name'] == 'chassis-1'
        assert records[1]['name'] == 'chassis-2'

    def test_extract_chassis(self, temp_must_gather):
        """Test Chassis extraction generates correct Cypher."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_chassis()

        assert extractor.stats['chassis'] == 2
        assert len(extractor.cypher_statements) == 2

        # Check first chassis
        chassis_create = extractor.cypher_statements[0]
        assert "CREATE (ch:Chassis {" in chassis_create
        assert "name: 'worker-1'" in chassis_create
        assert "hostname: 'worker-1'" in chassis_create

    def test_extract_datapath_bindings(self, temp_must_gather):
        """Test Datapath_Binding extraction generates correct Cypher."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_datapath_bindings()

        assert extractor.stats['datapath_bindings'] == 2

        # Check datapath with logical-switch
        dp_create = extractor.cypher_statements[0]
        assert "CREATE (dp:DatapathBinding {" in dp_create
        assert "tunnel_key: 1" in dp_create
        assert "logical-switch" in dp_create

    def test_extract_port_bindings(self, temp_must_gather):
        """Test Port_Binding extraction generates correct Cypher."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_port_bindings()

        assert extractor.stats['port_bindings'] == 2

        # Check Pod port binding
        pb_create = extractor.cypher_statements[0]
        assert "CREATE (pb:PortBinding {" in pb_create
        assert "logical_port: 'default_nginx-abc123'" in pb_create
        assert "chassis:" in pb_create
        assert "datapath:" in pb_create

    def test_extract_mac_bindings(self, temp_must_gather):
        """Test MAC_Binding extraction generates correct Cypher."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_mac_bindings()

        assert extractor.stats['mac_bindings'] == 2

        # Check MAC binding
        mb_create = extractor.cypher_statements[0]
        assert "CREATE (mb:MACBinding {" in mb_create
        assert "logical_port: 'rtos-worker-1'" in mb_create
        assert "mac: '0a:58:0a:80:00:2d'" in mb_create
        assert "ip: '10.128.0.45'" in mb_create

    def test_extract_all(self, temp_must_gather):
        """Test extract_all runs all extractors in order."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        statements = extractor.extract_all()

        # Should have extracted all resource types
        assert extractor.stats['chassis'] == 2
        assert extractor.stats['datapath_bindings'] == 2
        assert extractor.stats['port_bindings'] == 2
        assert extractor.stats['mac_bindings'] == 2

        # Should have generated relationship queries
        assert extractor.stats['relationships'] == 1

        # All statements should be returned
        assert len(statements) > 0
        assert statements == extractor.cypher_statements

    def test_uuid_deduplication(self, temp_must_gather):
        """Test that duplicate UUIDs are not created."""
        extractor = OVNSBDBExtractor(temp_must_gather)

        # First call should succeed
        uuid1 = extractor._safe_uuid("test-uuid-456")
        assert uuid1 == "test-uuid-456"
        assert "test-uuid-456" in extractor.seen_uuids

        # Second call with same UUID should return None
        uuid2 = extractor._safe_uuid("test-uuid-456")
        assert uuid2 is None

    def test_escape_string(self, temp_must_gather):
        """Test string escaping for Cypher."""
        extractor = OVNSBDBExtractor(temp_must_gather)

        # Test quote escaping
        assert extractor._escape_string("test'quote") == "test\\'quote"
        assert extractor._escape_string('test"quote') == 'test\\"quote'

        # Test backslash escaping
        assert extractor._escape_string("test\\path") == "test\\\\path"

        # Test None handling
        assert extractor._escape_string(None) == ""

    def test_json_string(self, temp_must_gather):
        """Test JSON serialization for properties."""
        extractor = OVNSBDBExtractor(temp_must_gather)

        # Test dict serialization
        config = {"datapath-type": "system"}
        json_str = extractor._json_string(config)
        assert '"datapath-type"' in json_str or 'datapath-type' in json_str

        # Test list serialization
        encaps = ["enc1", "enc2"]
        json_str = extractor._json_string(encaps)
        assert '"enc1"' in json_str or 'enc1' in json_str

        # Test None/empty handling
        assert extractor._json_string(None) == "{}"
        assert extractor._json_string({}) == "{}"

    def test_cross_references_generated(self, temp_must_gather):
        """Test that cross-reference queries are generated."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.create_cross_references()

        assert extractor.stats['relationships'] == 1
        assert len(extractor.cypher_statements) == 1

        # Check that relationship query includes various bindings
        rel_query = extractor.cypher_statements[0]
        assert "BINDS" in rel_query
        assert "PortBinding" in rel_query
        assert "LogicalSwitchPort" in rel_query
        assert "Chassis" in rel_query
        assert "DatapathBinding" in rel_query

    def test_port_binding_to_lsp_mapping(self, temp_must_gather):
        """Test that Port_Binding logical_port matches LSP name."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_port_bindings()

        # Find the port binding with pod LSP name
        found_pod_pb = False
        for statement in extractor.cypher_statements:
            if "default_nginx-abc123" in statement:
                found_pod_pb = True
                # Should have logical_port field
                assert "logical_port:" in statement
                break

        assert found_pod_pb, "Should find Port_Binding with pod LSP name"

    def test_chassis_to_node_hostname_match(self, temp_must_gather):
        """Test that Chassis hostname can be matched to Node."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_chassis()

        # Check that chassis have hostnames
        found_hostname = False
        for statement in extractor.cypher_statements:
            if "hostname: 'worker-1'" in statement:
                found_hostname = True
                break

        assert found_hostname, "Chassis should have hostname for Node matching"

    def test_datapath_logical_switch_reference(self, temp_must_gather):
        """Test that Datapath_Binding contains logical-switch reference."""
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_datapath_bindings()

        # Check that at least one datapath has logical-switch in external_ids
        found_ls_ref = False
        for statement in extractor.cypher_statements:
            if "logical-switch" in statement:
                found_ls_ref = True
                break

        assert found_ls_ref, "Datapath should reference logical-switch in external_ids"

    def test_missing_logical_port(self, temp_must_gather):
        """Test handling of Port_Binding with missing logical_port."""
        # This is tested by the extractor logic - it should skip records without logical_port
        # The extractor logs a warning and continues
        extractor = OVNSBDBExtractor(temp_must_gather)
        extractor.extract_port_bindings()

        # Should still have valid port bindings
        assert extractor.stats['port_bindings'] == 2


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
