#!/usr/bin/env python3
# ABOUT: Unit tests for import_architectural_ontology.py: controllers, CRDs, traffic flows
# ABOUT: and watch relationships read from a small ontology and sent to a fake Neo4j driver.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from import_architectural_ontology import ArchitecturalOntologyImporter

ONTOLOGY = """
@prefix ovnk: <http://ovn-kubernetes.io/ontology#> .
@prefix ctrl: <http://ovn-kubernetes.io/ontology/controller#> .
@prefix crd:  <http://ovn-kubernetes.io/ontology/crd#> .
@prefix flow: <http://ovn-kubernetes.io/ontology/flow#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

ctrl:egressip-cluster a ovnk:Controller, ovnk:ClusterController ;
    rdfs:label "EgressIP Cluster" ;
    rdfs:comment "EgressIP assignment to nodes" ;
    ovnk:sourceFile "go-controller/pkg/clustermanager/egressip_controller.go" ;
    ovnk:watches crd:EgressIP, ovnk:Node .

crd:EgressIP a ovnk:CRD ;
    ovnk:kind "EgressIP" ;
    ovnk:apiGroup "k8s.ovn.org" ;
    ovnk:apiVersion "v1" .

flow:pod-to-pod-same-node a ovnk:PodTraffic ;
    rdfs:label "Pod to pod, same node" ;
    ovnk:hasSource "Pod on node N" ;
    ovnk:hasDestination "Pod on node N" .
"""


class FakeSession:
    def __init__(self, calls):
        self.calls = calls

    def run(self, query, **params):
        self.calls.append((" ".join(query.split()), params))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeDriver:
    def __init__(self):
        self.calls = []
        self.closed = False

    def session(self):
        return FakeSession(self.calls)

    def close(self):
        self.closed = True


@pytest.fixture
def importer(tmp_path):
    path = tmp_path / "ovnk-merged.ttl"
    path.write_text(ONTOLOGY)
    driver = FakeDriver()
    return ArchitecturalOntologyImporter(path, driver), driver


def params_for(driver, fragment):
    return [params for query, params in driver.calls if fragment in query]


class TestArchitecturalOntologyImporter:
    def test_imports_controller_with_label_layer_and_source_file(self, importer):
        imp, driver = importer
        imp.import_controllers()

        [params] = params_for(driver, "MERGE (c:Controller:ArchitecturalEntity")
        assert params["id"] == "egressip-cluster"
        assert params["name"] == "EgressIP Cluster"
        assert params["layer"] == "ClusterController"
        assert params["file_path"] == "go-controller/pkg/clustermanager/egressip_controller.go"
        assert imp.stats["controllers"] == 1

    def test_imports_crd_and_traffic_flow(self, importer):
        imp, driver = importer
        imp.import_crds()
        imp.import_traffic_flows()

        [crd] = params_for(driver, "MERGE (crd:CRD:ArchitecturalEntity")
        assert (crd["id"], crd["kind"], crd["api_group"], crd["api_version"]) == \
            ("EgressIP", "EgressIP", "k8s.ovn.org", "v1")
        [flow] = params_for(driver, "MERGE (flow:TrafficFlow:ArchitecturalEntity")
        assert flow["id"] == "pod-to-pod-same-node"
        assert flow["flow_type"] == "PodTraffic"
        assert flow["source"] == "Pod on node N"

    def test_watches_link_crds_and_kubernetes_resources(self, importer):
        imp, driver = importer
        imp.import_relationships()

        [crd_watch] = params_for(driver, "MERGE (controller)-[:WATCHES]->(crd)")
        assert crd_watch == {"controller_id": "egressip-cluster", "crd_id": "EgressIP"}
        [resource_watch] = params_for(driver, "MERGE (controller)-[:WATCHESRESOURCE]->(k8s)")
        assert resource_watch == {"controller_id": "egressip-cluster", "resource_id": "Node"}
        assert imp.stats["relationships"] == 2

    def test_empty_ontology_imports_nothing(self, tmp_path):
        path = tmp_path / "empty.ttl"
        path.write_text("")
        driver = FakeDriver()
        imp = ArchitecturalOntologyImporter(path, driver)
        imp.import_controllers()
        imp.import_crds()
        imp.import_traffic_flows()
        imp.import_relationships()
        assert driver.calls == []

    def test_missing_ontology_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            ArchitecturalOntologyImporter(tmp_path / "missing.ttl", FakeDriver())
