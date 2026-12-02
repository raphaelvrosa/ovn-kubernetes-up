# ABOUT: Builds and checks the OVN-Kubernetes ontology under docs/ontology/schema.
# ABOUT: Targets: ontology (generate, then merge), check (consistency and drift), test, test-neo4j.

PYTHON ?= python3
SCRIPTS := scripts

.PHONY: ontology check test test-neo4j

ontology:
	$(PYTHON) $(SCRIPTS)/generate_crds.py
	$(PYTHON) $(SCRIPTS)/generate_ovn_tables.py
	$(PYTHON) $(SCRIPTS)/generate_controllers.py
	$(PYTHON) $(SCRIPTS)/build_ontology.py

check:
	$(PYTHON) $(SCRIPTS)/check_ontology.py

test:
	$(PYTHON) -m pytest -p no:cacheprovider tests runtime-kg/tests

# Needs a running Neo4j and NEO4J_PASSWORD (see runtime-kg/samples/kind/README.md);
# it clears that database and loads the KIND sample into it.
test-neo4j:
	$(PYTHON) -m pytest -p no:cacheprovider runtime-kg/tests_neo4j
