# AGENTS.md

Rules for automated contributors (coding agents) working in this repository. Read
[CONTRIBUTING.md](CONTRIBUTING.md) first; everything there applies here too.

## Hard rules

1. Runtime stays on the Python 3.11+ standard library: `dependencies = []` in `pyproject.toml`.
   Tools go into `requirements/*.in` and the hash-pinned `*.lock` files (`uv pip compile --generate-hashes`).
2. Never type a number by hand. Test counts, Reliability Lab results and latency come from
   `evidence.json`: run `python scripts/build_evidence.py`, then fix every text the `--verify`
   gate names. The site takes the same numbers through `{{placeholders}}`.
3. No claims the code does not back: no customers, LoI, revenue or savings that did not happen,
   and no OCR, LLM, WORM storage or a `.cfe` extension in `v0.1`. `scripts/lint_claims.py` holds
   the banned phrases; extend it instead of working around it.
4. The source is open for evaluation under `LicenseRef-Provero-Evaluation`: never call it
   open source.
5. Do not touch or commit the local draft `provero-audit-report.md`.
6. A parser input error is a `ValueError` (the CLI turns it into a message); anything else from a
   contractor's file is a bug. `tests/test_fuzz_parsers.py` holds that line.
7. The anonymizer must not change findings: a field the parser reads money from goes into
   `gge_parser.MONEY_FIELDS`, and `tests/test_anonymizer_invariance.py` must stay green.
8. The site is built, not edited: change `site/*.html` templates and `site/assets/`, never `_site/`.
   See [site/README.md](site/README.md).
9. Work on a branch and open a pull request; do not push to `main` directly. Pin every new
   GitHub Action by commit SHA with the version in a comment.

## Checks before a push

```bash
make check        # ruff, mypy, bandit, pytest, Reliability Lab gates, evidence, claims
make site-check   # build the site, banned claims in _site, browser check at 8 widths, 2 themes, axe
python scripts/check_links.py && python scripts/check_repo.py && python scripts/check_application.py
```

`make docker-smoke` builds the image and runs the audit with no network and a read-only root.
CI runs all of this on every push (`.github/workflows/docs-audit.yml`, `pages.yml`).
