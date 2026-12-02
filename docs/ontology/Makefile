# ABOUT: Builds and checks the OVN-Kubernetes ontology under docs/ontology/schema.
# ABOUT: Targets: ontology (generate, then merge), check (consistency and drift), test (pytest).

PYTHON ?= python3
SCRIPTS := scripts

.PHONY: ontology check test

ontology:
	$(PYTHON) $(SCRIPTS)/generate_crds.py
	$(PYTHON) $(SCRIPTS)/generate_ovn_tables.py
	$(PYTHON) $(SCRIPTS)/generate_controllers.py
	$(PYTHON) $(SCRIPTS)/build_ontology.py

check:
	$(PYTHON) $(SCRIPTS)/check_ontology.py

test:
	$(PYTHON) -m pytest -p no:cacheprovider tests runtime-kg/tests
