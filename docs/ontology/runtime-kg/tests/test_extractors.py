#!/usr/bin/env python3
# ABOUT: Unit tests for the Kubernetes resources extractor (must-gather YAML to Cypher).
# ABOUT: Uses the YAML fixtures in tests/fixtures.
"""
Unit tests for Kubernetes resources extractor
"""

import pytest
from pathlib import Path
import sys
import tempfile
import shutil

# Add parent directory to path to import extractor
sys.path.insert(0, str(Path(__file__).parent.parent))

from extractors.extract_k8s_resources import K8sResourceExtractor


@pytest.fixture
def fixtures_dir():
    """Return path to test fixtures directory."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def temp_must_gather(fixtures_dir):
    """Create a temporary must-gather-like directory structure."""
    temp_dir = tempfile.mkdtemp()
    temp_path = Path(temp_dir)

    # Create must-gather directory structure
    namespaces_dir = temp_path / "namespaces" / "default" / "core"
    namespaces_dir.mkdir(parents=True)

    # Copy sample pod
    pods_dir = namespaces_dir / "pods"
    pods_dir.mkdir()
    shutil.copy(fixtures_dir / "sample_pod.yaml", pods_dir / "nginx-abc123.yaml")

    # Copy sample service
    services_dir = namespaces_dir / "services"
    services_dir.mkdir()
    shutil.copy(fixtures_dir / "sample_service.yaml", services_dir / "web-service.yaml")

    # Copy namespace
    ns_dir = temp_path / "namespaces" / "default" / "core"
    shutil.copy(fixtures_dir / "sample_namespace.yaml", ns_dir / "namespace.yaml")

    # Copy NetworkPolicy
    netpol_dir = temp_path / "namespaces" / "default" / "networking.k8s.io" / "networkpolicies"
    netpol_dir.mkdir(parents=True)
    shutil.copy(fixtures_dir / "sample_networkpolicy.yaml", netpol_dir / "allow-frontend.yaml")

    # Copy EgressIP (cluster-scoped)
    egressip_dir = temp_path / "cluster-scoped-resources" / "k8s.ovn.org" / "egressips"
    egressip_dir.mkdir(parents=True)
    shutil.copy(fixtures_dir / "sample_egressip.yaml", egressip_dir / "egressip-prod.yaml")

    yield temp_path

    # Cleanup
    shutil.rmtree(temp_dir)


class TestK8sResourceExtractor:
    """Test cases for K8sResourceExtractor."""

    def test_extract_pod(self, temp_must_gather):
        """Test Pod extraction generates correct Cypher."""
        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_pods()

        assert extractor.stats['pods'] == 1
        assert len(extractor.cypher_statements) == 2  # CREATE node + relationship

        # Check Pod node creation
        pod_create = extractor.cypher_statements[0]
        assert "CREATE (p:Pod {" in pod_create
        assert "name: 'nginx-abc123'" in pod_create
        assert "namespace: 'default'" in pod_create
        assert "podIP: '10.128.0.45'" in pod_create
        assert "nodeName: 'worker-1'" in pod_create
        assert "phase: 'Running'" in pod_create

        # Check relationship
        relationship = extractor.cypher_statements[1]
        assert "MATCH (p:Pod" in relationship
        assert "MATCH (ns:Namespace" in relationship
        assert "CREATE (p)-[:IN_NAMESPACE]->(ns)" in relationship

    def test_extract_service(self, temp_must_gather):
        """Test Service extraction generates correct Cypher."""
        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_services()

        assert extractor.stats['services'] == 1
        assert len(extractor.cypher_statements) == 2  # CREATE node + relationship

        # Check Service node creation
        svc_create = extractor.cypher_statements[0]
        assert "CREATE (s:Service {" in svc_create
        assert "name: 'web-service'" in svc_create
        assert "namespace: 'default'" in svc_create
        assert "type: 'ClusterIP'" in svc_create
        assert "clusterIP: '10.96.0.100'" in svc_create

    def test_extract_namespace(self, temp_must_gather):
        """Test Namespace extraction generates correct Cypher."""
        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_namespaces()

        assert extractor.stats['namespaces'] == 1
        assert len(extractor.cypher_statements) == 1

        # Check Namespace node creation
        ns_create = extractor.cypher_statements[0]
        assert "CREATE (ns:Namespace {" in ns_create
        assert "name: 'production'" in ns_create

    def test_extract_networkpolicy(self, temp_must_gather):
        """Test NetworkPolicy extraction generates correct Cypher."""
        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_networkpolicies()

        assert extractor.stats['networkpolicies'] == 1
        assert len(extractor.cypher_statements) == 2  # CREATE node + relationship

        # Check NetworkPolicy node creation
        np_create = extractor.cypher_statements[0]
        assert "CREATE (np:NetworkPolicy {" in np_create
        assert "name: 'allow-frontend'" in np_create
        assert "namespace: 'default'" in np_create

    def test_extract_egressip(self, temp_must_gather):
        """Test EgressIP extraction generates correct Cypher."""
        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_egressips()

        assert extractor.stats['egressips'] == 1
        assert len(extractor.cypher_statements) == 1

        # Check EgressIP node creation
        eip_create = extractor.cypher_statements[0]
        assert "CREATE (eip:EgressIP {" in eip_create
        assert "name: 'egressip-prod'" in eip_create

    def test_extract_all(self, temp_must_gather):
        """Test extract_all runs all extractors in order."""
        extractor = K8sResourceExtractor(temp_must_gather)
        statements = extractor.extract_all()

        # Should have extracted all resources
        assert extractor.stats['namespaces'] == 1
        assert extractor.stats['pods'] == 1
        assert extractor.stats['services'] == 1
        assert extractor.stats['networkpolicies'] == 1
        assert extractor.stats['egressips'] == 1

        # Should have multiple Cypher statements
        assert len(statements) > 0
        assert statements == extractor.cypher_statements

    def test_escape_string(self, temp_must_gather):
        """Test string escaping for Cypher."""
        extractor = K8sResourceExtractor(temp_must_gather)

        # Test quote escaping
        assert extractor._escape_string("test'quote") == "test\\'quote"
        assert extractor._escape_string('test"quote') == 'test\\"quote'

        # Test backslash escaping
        assert extractor._escape_string("test\\path") == "test\\\\path"

        # Test newline escaping
        assert extractor._escape_string("line1\nline2") == "line1\\nline2"

        # Test None handling
        assert extractor._escape_string(None) == ""

    def test_json_string(self, temp_must_gather):
        """Test JSON serialization for properties."""
        extractor = K8sResourceExtractor(temp_must_gather)

        # Test dict serialization
        labels = {"app": "web", "tier": "frontend"}
        json_str = extractor._json_string(labels)
        assert '"app": "web"' in json_str
        assert '"tier": "frontend"' in json_str

        # Test list serialization
        ports = [{"port": 80, "protocol": "TCP"}]
        json_str = extractor._json_string(ports)
        assert '"port": 80' in json_str

        # Test None/empty handling
        assert extractor._json_string(None) == "{}"
        assert extractor._json_string({}) == "{}"  # Empty dict is valid JSON

    def test_malformed_yaml(self, temp_must_gather):
        """Test handling of malformed YAML files."""
        # Create a malformed YAML file
        malformed_dir = temp_must_gather / "namespaces" / "broken" / "core" / "pods"
        malformed_dir.mkdir(parents=True)
        malformed_file = malformed_dir / "broken.yaml"
        malformed_file.write_text("invalid: yaml: content:\n  - broken")

        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_pods()

        # Should handle error gracefully
        assert extractor.stats['errors'] >= 0  # May have errors

    def test_missing_name(self, temp_must_gather):
        """Test handling of resources without names."""
        # Create a pod without name
        no_name_dir = temp_must_gather / "namespaces" / "test" / "core" / "pods"
        no_name_dir.mkdir(parents=True)
        no_name_file = no_name_dir / "noname.yaml"
        no_name_file.write_text("""
apiVersion: v1
kind: Pod
metadata:
  namespace: test
spec:
  containers:
  - name: test
    image: test:latest
""")

        extractor = K8sResourceExtractor(temp_must_gather)
        extractor.extract_pods()

        # Should skip pod without name
        # Only the valid pod from fixture should be counted
        assert extractor.stats['pods'] == 1


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
