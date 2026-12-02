#!/usr/bin/env python3
# ABOUT: Unit tests for the must-gather parser that runs all extractors
# ABOUT: and validates the must-gather directory layout.
"""
Unit tests for must-gather parser
"""

import pytest
from pathlib import Path
import sys
import tempfile
import shutil

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from loader.parse_must_gather import MustGatherParser


@pytest.fixture
def fixtures_dir():
    """Return path to test fixtures directory."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def temp_must_gather(fixtures_dir):
    """Create a complete must-gather structure with all resource types."""
    temp_dir = tempfile.mkdtemp()
    temp_path = Path(temp_dir)

    # Create K8s structure
    k8s_dir = temp_path / "namespaces" / "default" / "core"
    k8s_dir.mkdir(parents=True)

    pods_dir = k8s_dir / "pods"
    pods_dir.mkdir()
    shutil.copy(fixtures_dir / "sample_pod.yaml", pods_dir / "nginx.yaml")

    services_dir = k8s_dir / "services"
    services_dir.mkdir()
    shutil.copy(fixtures_dir / "sample_service.yaml", services_dir / "web.yaml")

    shutil.copy(fixtures_dir / "sample_namespace.yaml", k8s_dir / "namespace.yaml")

    # Create NBDB structure
    nbdb_dir = temp_path / "network_logs" / "ovn-kubernetes"
    nbdb_dir.mkdir(parents=True)

    for nbdb_file in fixtures_dir.glob("ovn-nbctl-list-*.txt"):
        shutil.copy(nbdb_file, nbdb_dir / nbdb_file.name)

    # Create SBDB structure (same directory as NBDB)
    for sbdb_file in fixtures_dir.glob("ovn-sbctl-list-*.txt"):
        shutil.copy(sbdb_file, nbdb_dir / sbdb_file.name)

    yield temp_path

    # Cleanup
    shutil.rmtree(temp_dir)


class TestMustGatherParser:
    """Test cases for MustGatherParser."""

    def test_validate_must_gather_valid(self, temp_must_gather):
        """Test validation of valid must-gather structure."""
        parser = MustGatherParser(temp_must_gather)
        assert parser._validate_must_gather() is True

    def test_validate_must_gather_nonexistent(self):
        """Test validation of non-existent path."""
        parser = MustGatherParser(Path("/nonexistent/path"))
        assert parser._validate_must_gather() is False

    def test_validate_must_gather_file(self, tmp_path):
        """Test validation when path is a file, not directory."""
        test_file = tmp_path / "test.txt"
        test_file.write_text("test")

        parser = MustGatherParser(test_file)
        assert parser._validate_must_gather() is False

    def test_validate_must_gather_tarball(self, tmp_path):
        """Test validation provides helpful message for tarball files."""
        tarball = tmp_path / "must-gather.tar.gz"
        tarball.write_text("fake tarball")

        parser = MustGatherParser(tarball)
        assert parser._validate_must_gather() is False

    def test_find_nested_must_gather(self, tmp_path):
        """Test detection of nested must-gather structure."""
        # Create nested structure: must-gather.local.123/quay-io-*/namespaces/
        outer_dir = tmp_path / "must-gather.local.123"
        inner_dir = outer_dir / "quay-io-openshift-origin-must-gather-sha256-abc123"
        namespaces_dir = inner_dir / "namespaces"
        namespaces_dir.mkdir(parents=True)

        parser = MustGatherParser(outer_dir)
        found_path = parser._find_nested_must_gather(outer_dir)

        assert found_path is not None
        assert found_path == inner_dir

    def test_validate_must_gather_nested_structure(self, tmp_path):
        """Test validation detects and reports nested structure."""
        # Create nested structure
        outer_dir = tmp_path / "must-gather.local.123"
        inner_dir = outer_dir / "quay-io-openshift-origin-must-gather-sha256-abc123"
        namespaces_dir = inner_dir / "namespaces"
        namespaces_dir.mkdir(parents=True)

        # Validate outer directory (should fail but suggest inner path)
        parser = MustGatherParser(outer_dir)
        assert parser._validate_must_gather() is False

    def test_validate_must_gather_partial(self, tmp_path):
        """Test validation warns about partial must-gather but continues."""
        # Create structure with only namespaces/ (missing network_logs/)
        namespaces_dir = tmp_path / "namespaces"
        namespaces_dir.mkdir()

        parser = MustGatherParser(tmp_path)
        # Should return True (structure valid) but log warning
        assert parser._validate_must_gather() is True

    def test_parse_all_extracts_k8s(self, temp_must_gather):
        """Test that parse_all extracts Kubernetes resources."""
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        # Should have K8s resources
        assert parser.stats['k8s'].get('pods', 0) > 0
        assert parser.stats['k8s'].get('services', 0) > 0
        assert parser.stats['k8s'].get('namespaces', 0) > 0

    def test_parse_all_extracts_route_advertisements(self, temp_must_gather):
        ra = temp_must_gather / "cluster-scoped-resources/k8s.ovn.org/routeadvertisements/default.yaml"
        ra.parent.mkdir(parents=True)
        ra.write_text("apiVersion: k8s.ovn.org/v1\nkind: RouteAdvertisements\nmetadata:\n  name: default\n")
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()
        assert parser.stats['routing'].get('route_advertisements', 0) == 1
        assert any(s.startswith("CREATE (ra:RouteAdvertisements") for s in statements)

    def test_parse_all_adds_the_ontology_controllers_and_their_links(self, temp_must_gather):
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()
        assert parser.stats['controllers'].get('controllers', 0) > 0
        assert any(s.startswith("CREATE (c:Controller") and "id: 'default-network-controller'" in s
                   for s in statements)
        assert any("[:MANAGED_BY]" in s for s in statements)

    def test_parse_all_extracts_nbdb(self, temp_must_gather):
        """Test that parse_all extracts NBDB resources."""
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        # Should have NBDB resources
        assert parser.stats['nbdb'].get('logical_switches', 0) > 0
        assert parser.stats['nbdb'].get('logical_switch_ports', 0) > 0

    def test_parse_all_extracts_sbdb(self, temp_must_gather):
        """Test that parse_all extracts SBDB resources."""
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        # Should have SBDB resources
        assert parser.stats['sbdb'].get('chassis', 0) > 0
        assert parser.stats['sbdb'].get('port_bindings', 0) > 0

    def test_parse_all_generates_statements(self, temp_must_gather):
        """Test that parse_all generates Cypher statements."""
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        # Should have statements
        assert len(statements) > 0
        assert parser.stats['total_statements'] == len(statements)

        # Statements should be strings
        assert all(isinstance(s, str) for s in statements)

        # Statements should contain Cypher keywords
        all_text = ' '.join(statements)
        assert 'CREATE' in all_text or 'MATCH' in all_text

    def test_parse_all_extracts_udn(self, temp_must_gather):
        """Test that parse_all runs the UDN extractor."""
        udn_dir = temp_must_gather / "namespaces" / "blue" / "k8s.ovn.org"
        udn_dir.mkdir(parents=True)
        (udn_dir / "userdefinednetworks.yaml").write_text(
            "kind: UserDefinedNetwork\n"
            "metadata: {name: blue-network, namespace: blue}\n"
            "spec: {topology: Layer2, layer2: {role: Primary, subnets: [10.20.0.0/16]}}\n"
        )
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        assert parser.stats['udn']['udns'] == 1
        assert any('UserDefinedNetwork' in s for s in statements)

    def test_parse_all_tracks_errors(self, temp_must_gather):
        """Test that parse_all tracks errors correctly."""
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        # Should have error tracking
        assert 'total_errors' in parser.stats
        # With valid fixtures, should have no errors
        assert parser.stats['total_errors'] == 0

    def test_parse_all_combines_all_extractors(self, temp_must_gather):
        """Test that parse_all combines results from all extractors."""
        parser = MustGatherParser(temp_must_gather)
        statements = parser.parse_all()

        # Should have stats from all three extractors
        assert 'k8s' in parser.stats
        assert 'nbdb' in parser.stats
        assert 'sbdb' in parser.stats

        # Should have combined statements
        assert len(statements) > 0

        # Total should equal sum of individual extractor outputs
        # (Note: This is approximate due to relationship statements)
        assert parser.stats['total_statements'] > 0

    def test_partial_must_gather_k8s_only(self, fixtures_dir):
        """Test parser handles must-gather with only K8s data."""
        temp_dir = tempfile.mkdtemp()
        temp_path = Path(temp_dir)

        # Create only K8s structure
        k8s_dir = temp_path / "namespaces" / "default" / "core"
        k8s_dir.mkdir(parents=True)

        pods_dir = k8s_dir / "pods"
        pods_dir.mkdir()
        shutil.copy(fixtures_dir / "sample_pod.yaml", pods_dir / "nginx.yaml")

        try:
            parser = MustGatherParser(temp_path)
            statements = parser.parse_all()

            # Should still work, just with K8s data only
            assert parser.stats['k8s'].get('pods', 0) > 0
            assert parser.stats['nbdb'].get('logical_switches', 0) == 0
            assert parser.stats['sbdb'].get('chassis', 0) == 0

        finally:
            shutil.rmtree(temp_dir)

    def test_empty_must_gather(self):
        """Test parser handles empty must-gather gracefully."""
        temp_dir = tempfile.mkdtemp()
        temp_path = Path(temp_dir)

        # Create minimal structure
        (temp_path / "namespaces").mkdir()

        try:
            parser = MustGatherParser(temp_path)
            statements = parser.parse_all()

            # Should complete without crashing
            assert isinstance(statements, list)
            # May have 0 statements for empty must-gather
            assert parser.stats['total_statements'] >= 0

        finally:
            shutil.rmtree(temp_dir)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
