.PHONY: check test lint types security bench evidence claims docker-smoke

PYTHON ?= python

check: lint types security test bench evidence claims

lint:
	$(PYTHON) -m ruff check provero reliability_lab tests scripts

types:
	$(PYTHON) -m mypy provero

security:
	$(PYTHON) -m bandit -r provero -ll

test:
	$(PYTHON) -m pytest -v

bench:
	$(PYTHON) -m reliability_lab.runner --enforce-gates --out-dir /tmp/provero-bench

evidence:
	$(PYTHON) scripts/build_evidence.py --verify

claims:
	$(PYTHON) scripts/lint_claims.py

docker-smoke:
	docker build -t provero-mvk:local .
	docker run --rm --read-only --network none provero-mvk:local audit \
		--gge examples/moscow_minstroy_rim_301.gge.xml \
		--ks2 examples/ks2_07_overpayment.xml \
		--ks6a examples/ks6a_prior.json \
		--format 1c-json
