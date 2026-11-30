# Runtime Knowledge Graph Tests

Unit and integration tests for the runtime knowledge graph extractors and loaders.

## Directory Structure

```
tests/
├── fixtures/              # Sample YAML files for testing
│   ├── sample_pod.yaml
│   ├── sample_service.yaml
│   ├── sample_namespace.yaml
│   ├── sample_networkpolicy.yaml
│   └── sample_egressip.yaml
├── test_extractors.py     # Unit tests for K8s/OVN extractors
└── README.md              # This file
```

## Running Tests

### Prerequisites

Activate the Python virtual environment and install test dependencies:

```bash
cd "$(git rev-parse --show-toplevel)"
source docs-venv/bin/activate
pip install -r docs/ontology/runtime-kg/requirements.txt
```

### Run All Tests

```bash
# From project root
python3 -m pytest docs/ontology/runtime-kg/tests/ -v

# Or from this directory
cd docs/ontology/runtime-kg/tests
python3 -m pytest -v
```

### Run Specific Test File

```bash
python3 -m pytest docs/ontology/runtime-kg/tests/test_extractors.py -v
```

### Run Specific Test

```bash
python3 -m pytest docs/ontology/runtime-kg/tests/test_extractors.py::TestK8sResourceExtractor::test_extract_pod -v
```

### Run with Coverage

```bash
python3 -m pytest docs/ontology/runtime-kg/tests/ --cov=../extractors --cov-report=html
```

Coverage report will be generated in `htmlcov/index.html`.

## Test Fixtures

Test fixtures are minimal valid YAML files representing Kubernetes resources:

- **sample_pod.yaml** - Pod with 2 containers, OVN annotations
- **sample_service.yaml** - ClusterIP service with 2 ports
- **sample_namespace.yaml** - Namespace with labels and annotations
- **sample_networkpolicy.yaml** - NetworkPolicy with ingress/egress rules
- **sample_egressip.yaml** - EgressIP with namespace/pod selectors

These fixtures are used to create temporary must-gather directory structures for testing.

## Test Coverage

Current test coverage for `extract_k8s_resources.py`:

- ✅ Pod extraction
- ✅ Service extraction
- ✅ Namespace extraction
- ✅ NetworkPolicy extraction
- ✅ EgressIP extraction
- ✅ Full extraction pipeline (extract_all)
- ✅ String escaping for Cypher
- ✅ JSON serialization
- ✅ Error handling (malformed YAML)
- ✅ Missing required fields (name)

## Writing New Tests

### Test Structure

```python
def test_extract_resource_type(temp_must_gather):
    """Test extraction of ResourceType."""
    extractor = K8sResourceExtractor(temp_must_gather)
    extractor.extract_resource_type()
    
    # Verify statistics
    assert extractor.stats['resource_type'] == 1
    
    # Verify Cypher statements generated
    assert len(extractor.cypher_statements) > 0
    
    # Verify Cypher content
    cypher = extractor.cypher_statements[0]
    assert "CREATE (r:ResourceType {" in cypher
    assert "name: 'expected-name'" in cypher
```

### Adding Test Fixtures

1. Create YAML file in `fixtures/` directory
2. Use minimal valid YAML that covers test case
3. Follow Kubernetes API structure exactly
4. Include metadata.name (required for most resources)

### Testing Must-Gather Structure

The `temp_must_gather` fixture creates a directory structure like:

```
temp_must_gather/
├── namespaces/
│   └── <namespace>/
│       ├── core/
│       │   ├── pods/
│       │   ├── services/
│       │   └── namespace.yaml
│       ├── networking.k8s.io/
│       │   └── networkpolicies/
│       └── k8s.ovn.org/
│           ├── egressfirewalls/
│           └── egressservices/
└── cluster-scoped-resources/
    ├── k8s.ovn.org/
    │   └── egressips/
    └── policy.networking.k8s.io/
        └── adminnetworkpolicies/
```

## Future Test Additions

- [ ] Integration tests with real must-gather samples
- [ ] OVN NBDB extractor tests
- [ ] OVN SBDB extractor tests
- [ ] Neo4j loader tests (requires Neo4j instance)
- [ ] End-to-end pipeline tests
- [ ] Performance/benchmark tests
