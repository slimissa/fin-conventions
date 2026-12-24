PYTHON ?= python3

.PHONY: test validate gate

test:
	$(PYTHON) -m pytest -q

validate:
	$(PYTHON) tools/validate.py

# The same commands, in the same order, as .github/workflows/validate.yml.
gate:
	$(PYTHON) tools/validate.py
	$(PYTHON) tools/vendor_snapshots.py --check
	$(PYTHON) tools/vendor_fpml.py --check
	$(PYTHON) tools/check_snapshot_freshness.py
	$(PYTHON) tools/check_recheck_dates.py
	$(PYTHON) tools/check_coverage.py
	$(PYTHON) tools/quantlib_oracle.py --check
	$(PYTHON) tools/check_mojibake.py
	$(PYTHON) tools/check_author_name.py
	$(PYTHON) tools/check_doc_links.py
	$(PYTHON) tools/gen_facts.py --check
	$(PYTHON) tools/check_release.py
	$(PYTHON) -m pytest -q
