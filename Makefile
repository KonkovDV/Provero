PYTHON ?= python

.PHONY: astra-check astra-image scale speed differential mutation install install-site check lint types security test bench bsl lab-report evidence evidence-update claims ai-demo ai-replay \
	site site-check examples deck submission docker-smoke hooks clean

# Tools only from hash-pinned locks, the package itself on top without dependencies (requirements/README.md).
install:
	$(PYTHON) -m pip install --require-hashes -r requirements/dev.lock -r requirements/build.lock
	$(PYTHON) -m pip install --no-deps --no-build-isolation -e .

# Playwright with Chromium (requirements/site.lock) and axe-core (scripts/package-lock.json) for the site
# check. The build itself needs only Pyodide, Python for the demo page: `make site` installs it.
install-site:
	$(PYTHON) -m pip install --require-hashes -r requirements/site.lock
	$(PYTHON) -m playwright install chromium
	npm ci --prefix scripts --ignore-scripts --no-audit --no-fund

# Everything CI checks, in the same order.
check: lint types security test bench evidence claims

lint:
	$(PYTHON) -m ruff check provero provero_ai reliability_lab tests scripts site
	$(PYTHON) -m ruff format --check provero provero_ai reliability_lab tests scripts site

types:
	$(PYTHON) -m mypy provero provero_ai reliability_lab site/demo.py site/lot.py

security:
	$(PYTHON) -m bandit -r provero provero_ai -ll -q

# A text read or written without its encoding is an error here: on Windows it would be cp1252.
test:
	$(PYTHON) -X warn_default_encoding -W error::EncodingWarning -m pytest

# The modules for 1C against the development standards of 1C: BSL Language Server on its default settings, one
# remark is a failure. Needs Java 21. The jar is downloaded once to var/ and compared with its pinned SHA-256;
# BSL_JAR=<file> takes one that is there already.
bsl:
	$(PYTHON) scripts/lint_bsl.py $(if $(BSL_JAR),--jar $(BSL_JAR))

# The 1 050-case lab with CI gates; the committed report is left alone (see lab-report).
bench:
	$(PYTHON) -m reliability_lab.runner --enforce-gates --out-dir var/bench

# Time on large acts and on a year's archive of one object: reliability_lab/reports/SCALE_REPORT.md.
scale:
	$(PYTHON) -m reliability_lab.scale

# Where the time of a call from 1C goes, the Rust probe (with Cargo) and Amdahl's bound:
# reliability_lab/reports/SPEED_REPORT.md. SPEED_BASE=<revision> also compares with that version.
speed:
	$(PYTHON) -m reliability_lab.speed $(if $(SPEED_BASE),--base $(SPEED_BASE))

# Every result and error of this tree against an earlier revision, on one corpus of inputs:
# reliability_lab/reports/differential/<base>..<head>.md. Usage: make differential BASE=<revision>
# [HEAD=<revision>] [EXPECT="<finding types a change adds, space-separated>"] [NEW="<result fields it adds>"]
# [MODEL=1]: every changed answer is held to the reference model of the later revision.
differential:
	$(PYTHON) -m reliability_lab.differential --base $(BASE) $(if $(HEAD),--head $(HEAD)) $(foreach t,$(EXPECT),--expect $(t)) \
		$(foreach f,$(NEW),--new-field $(f)) $(if $(MODEL),--reference-model)

# Every small mistake in the core made in turn, and who notices it (about ten minutes in four processes):
# reliability_lab/reports/MUTATION_REPORT.md.
mutation:
	$(PYTHON) -m reliability_lab.mutation --out-dir reliability_lab/reports

# Rewrites reliability_lab/reports/: the p95 the texts quote changes with it (make evidence shows where).
lab-report:
	$(PYTHON) -m reliability_lab.runner --enforce-gates

# evidence.json against the code, and every test count, module count and p95 in the texts against evidence.json.
evidence:
	$(PYTHON) scripts/build_evidence.py --verify

# The module's proposals for the training act, made again with the model (needs pip install -e .[ai]
# and python -m provero_ai fetch). The committed examples/ai_demo_matches.json also holds an estimator's
# confirmations; this target writes fresh, unconfirmed proposals to var/.
ai-demo:
	mkdir -p var
	$(PYTHON) -m provero_ai match --gge examples/lsr_bim_1_09.gge --ks2 examples/ks2_codes_missing.xml \
		--out var/ai_demo_matches.json --review var/ai_demo_review.md

# The AI module's report recomputed from the stored shortlists, without the model (about a minute).
ai-replay:
	$(PYTHON) -m provero_ai evaluate --replay --check

evidence-update:
	$(PYTHON) scripts/build_evidence.py

# Banned claims (texts, slides, speaker notes), links and anchors, required files, application character counts.
claims:
	$(PYTHON) scripts/lint_claims.py
	$(PYTHON) scripts/lint_style.py
	$(PYTHON) scripts/check_links.py
	$(PYTHON) scripts/check_repo.py
	$(PYTHON) scripts/check_application.py
	$(PYTHON) scripts/check_nda.py

# Pyodide and axe-core, each version pinned by its hash; npm runs no script of a package.
scripts/node_modules/.package-lock.json: scripts/package-lock.json
	npm ci --prefix scripts --ignore-scripts --no-audit --no-fund

# The site from the templates in site/: numbers from evidence.json, the demo is the program of this commit.
site: scripts/node_modules/.package-lock.json
	$(PYTHON) scripts/build_site.py --out _site

# The built site in a browser: 8 widths, both themes, axe WCAG 2.2 AA, calculator, demo (make install-site first).
site-check: site
	$(PYTHON) scripts/lint_claims.py _site
	$(PYTHON) scripts/check_site.py _site

# The sample CFO report in examples/ from the demo package of the README (the site builds its own).
examples:
	mkdir -p var
	PROVERO_SIGNING_KEY=demo-key-for-examples-only-not-a-secret $(PYTHON) -m provero.cli audit \
		--gge examples/demo_estimate.gge \
		--ks2 examples/ks2_07_overpayment.xml \
		--ks6a examples/ks6a_prior.json \
		--format 1c-json --out var/sample_1c.json \
		--report-md examples/sample_shadow_audit_report.md \
		--report-html var/sample_report.html || test $$? -eq 2

# The 11-slide Academy deck and its МТС StartUp Hub variant (site/pitch.html), and the 13-slide deck for
# «1С / AI StartUP Challenge» (site/pitch-1c.html): one source for the web deck and the files, each PDF checked
# for page count, 16:9, embedded fonts, size and, in print layout, nothing cut off.
deck: site
	$(PYTHON) scripts/export_pitch_pdf.py
	$(PYTHON) scripts/export_pitch_pdf.py --target corp --out academy/3-other-programs/provero-mts-startup-hub-pitch.pdf
	$(PYTHON) scripts/export_pitch_pdf.py --deck 1c
	$(PYTHON) scripts/export_pitch_pdf.py --deck 1c-tech

submission: examples deck evidence claims

# The air-gapped container: read-only, no network; audit, anonymize and the Notary inside it.
docker-smoke:
	docker build -t provero-mvk:local .
	docker run --rm --read-only --network none provero-mvk:local --version
	docker run --rm --read-only --network none provero-mvk:local audit \
		--gge examples/demo_estimate.gge \
		--ks2 examples/ks2_07_overpayment.xml \
		--ks6a examples/ks6a_prior.json \
		--format 1c-json || test $$? -eq 2

# Astra Linux 1.8 with Python 3.11 from its own repository: the core on the system Python with nothing
# installed, then the whole test suite. Behind a TLS-inspecting proxy add the proxy and its certificate
# through ASTRA_DOCKER_ARGS (see scripts/astra_check.sh). `make astra-image ASTRA_TAR=<file>` pulls the image, adds
# Python from the Astra repository and keeps it as a file: CI has it in the cache, for neither the registry nor the
# repository always answers the runners.
ASTRA_IMAGE := registry.astralinux.ru/astra/ubi18@sha256:786169c9a41bfd3de0f5096f7c9e392abc0514284f780f15f6d2192658fa917a
astra-image:
	docker pull $(ASTRA_IMAGE)
	docker rm --force provero-astra-python >/dev/null 2>&1 || true
	docker run --name provero-astra-python $(ASTRA_DOCKER_ARGS) -v "$(CURDIR)/scripts":/src/scripts:ro $(ASTRA_IMAGE) sh /src/scripts/astra_python.sh
	docker commit provero-astra-python provero-astra:pinned
	docker rm provero-astra-python
	docker save --output $(ASTRA_TAR) provero-astra:pinned

astra-check:
	docker run --rm $(ASTRA_DOCKER_ARGS) -v "$(CURDIR)":/src:ro $(ASTRA_IMAGE) sh /src/scripts/astra_check.sh

# Pre-push hook: evidence.json and the numbers in the texts are compared before CI turns red.
hooks:
	git config core.hooksPath scripts/hooks

clean:
	rm -rf var _site build dist .pytest_cache .ruff_cache .mypy_cache *.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
