PYTHON ?= python3

.PHONY: test validate

test:
	$(PYTHON) -m pytest -q

validate:
	$(PYTHON) tools/validate.py
