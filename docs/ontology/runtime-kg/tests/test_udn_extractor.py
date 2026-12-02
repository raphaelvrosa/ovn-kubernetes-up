#!/usr/bin/env python3
# ABOUT: Unit tests for the UserDefinedNetwork / NetworkAttachmentDefinition extractor
# ABOUT: that turns must-gather YAML into Cypher statements.

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from extractors.extract_udn import UDNExtractor
from loader.load_to_neo4j import order_statements

UDN_YAML = """apiVersion: k8s.ovn.org/v1
kind: UserDefinedNetwork
metadata:
  name: blue-network
  namespace: blue
spec:
  topology: Layer3
  layer3:
    role: Primary
    subnets:
    - cidr: 10.20.0.0/16
      hostSubnet: 24
"""

CUDN_YAML = """apiVersion: k8s.ovn.org/v1
kind: ClusterUserDefinedNetwork
metadata:
  name: shared
spec:
  namespaceSelector:
    matchLabels:
      team: a
  network:
    topology: Layer2
    layer2:
      role: Secondary
      subnets:
      - 10.30.0.0/16
"""


def nad_yaml(name, namespace, labels=None, last_applied=None):
    annotations = {
        "k8s.ovn.org/network-name": f"{namespace}_{name}",
        "k8s.ovn.org/network-id": "2",
    }
    if last_applied:
        annotations["kubectl.kubernetes.io/last-applied-configuration"] = json.dumps(last_applied)
    config = {"type": "ovn-k8s-cni-overlay", "topology": "layer3",
              "role": "primary", "subnets": "10.20.0.0/16/24"}
    doc = {
        "apiVersion": "k8s.cni.cncf.io/v1",
        "kind": "NetworkAttachmentDefinition",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": labels or {}, "annotations": annotations},
        "spec": {"config": json.dumps(config)},
    }
    return json.dumps(doc)  # JSON is valid YAML


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def must_gather(tmp_path):
    write(tmp_path / "namespaces/blue/k8s.ovn.org/userdefinednetworks.yaml", UDN_YAML)
    write(tmp_path / "namespaces/blue/k8s.cni.cncf.io/network-attachment-definitions/blue-network.yaml",
          nad_yaml("blue-network", "blue"))
    write(tmp_path / "cluster-scoped-resources/k8s.ovn.org/clusteruserdefinednetworks/shared.yaml",
          CUDN_YAML)
    return tmp_path


class TestUDNExtractor:
    def test_extracts_udn_cudn_nad_and_relationships(self, must_gather):
        extractor = UDNExtractor(must_gather)
        statements = extractor.extract_all()
        text = "\n".join(statements)

        assert extractor.stats == {"udns": 1, "cluster_udns": 1, "nads": 1, "errors": 0}
        assert "CREATE (udn:UserDefinedNetwork {" in text
        assert "name: 'blue-network'" in text
        assert "topology: 'Layer3'" in text
        assert "role: 'Primary'" in text
        assert "subnets: ['10.20.0.0/16']" in text
        assert "CREATE (cudn:ClusterUserDefinedNetwork {" in text
        assert "subnets: ['10.30.0.0/16']" in text
        assert "CREATE (nad:NetworkAttachmentDefinition {" in text
        assert "network_name: 'blue_blue-network'" in text
        assert "cni_type: 'ovn-k8s-cni-overlay'" in text
        assert "MERGE (udn)-[:HAS_NAD]->(nad)" in text
        assert "MERGE (ls)-[:BELONGS_TO_UDN]->(nad)" in text
        # The loader must run the relationship statements after the nodes
        nodes, relationships = order_statements(statements)
        assert len(nodes) == 3
        assert len(relationships) == 2

    def test_udn_inferred_from_nad_annotation_without_duplicates(self, tmp_path):
        udn_config = {"apiVersion": "k8s.ovn.org/v1", "kind": "UserDefinedNetwork",
                      "metadata": {"name": "red", "namespace": "red"},
                      "spec": {"topology": "Layer2", "layer2": {"role": "Primary",
                                                               "subnets": ["10.40.0.0/16"]}}}
        labels = {"k8s.ovn.org/user-defined-network": ""}
        write(tmp_path / "namespaces/red/k8s.cni.cncf.io/network-attachment-definitions/red.yaml",
              nad_yaml("red", "red", labels=labels, last_applied=udn_config))
        # The same UDN is also present as a resource file; it must appear once.
        write(tmp_path / "namespaces/red/k8s.ovn.org/userdefinednetworks.yaml",
              json.dumps(udn_config))

        extractor = UDNExtractor(tmp_path)
        text = "\n".join(extractor.extract_all())

        assert extractor.stats["udns"] == 1
        assert text.count("CREATE (udn:UserDefinedNetwork {") == 1
        assert "subnets: ['10.40.0.0/16']" in text

    def test_empty_must_gather_yields_no_statements(self, tmp_path):
        extractor = UDNExtractor(tmp_path)
        assert extractor.extract_all() == []
        assert extractor.stats["errors"] == 0

    def test_malformed_yaml_is_counted_and_others_still_extracted(self, must_gather):
        write(must_gather / "namespaces/green/k8s.ovn.org/userdefinednetworks.yaml",
              "kind: UserDefinedNetwork\nmetadata: [unclosed\n")
        extractor = UDNExtractor(must_gather)
        text = "\n".join(extractor.extract_all())

        assert extractor.stats["errors"] == 1
        assert "name: 'blue-network'" in text

    def test_quotes_in_values_are_escaped(self, tmp_path):
        write(tmp_path / "namespaces/x/k8s.ovn.org/userdefinednetworks.yaml",
              UDN_YAML.replace("blue-network", "it's").replace("namespace: blue", "namespace: x"))
        text = "\n".join(UDNExtractor(tmp_path).extract_all())
        assert "name: 'it\\'s'" in text
