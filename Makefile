# Parline build targets. Every target is safe to run at any stage of the build.

PY ?= python

.PHONY: setup test unit property integration progress lint typecheck sim offline pilot collect statement hosts clean

setup:            ## editable install with dev tools
	$(PY) -m pip install -e ".[dev]"

test:             ## all tests (red until implemented: that is the point)
	$(PY) -m pytest -q

unit:
	$(PY) -m pytest -q -m unit

property:
	$(PY) -m pytest -q -m property

integration:
	$(PY) -m pytest -q -m integration

progress:         ## one line per test file: passed / total
	$(PY) -m pytest -q -rN --no-header -p no:warnings 2>/dev/null | tail -1; \
	$(PY) -m pytest --co -q 2>/dev/null | tail -1

lint:
	$(PY) -m ruff check src agents tests sim tools

typecheck:
	$(PY) -m mypy

sim:              ## detector false-alarm / power table (Appendix B of the spec)
	$(PY) sim/detector_power.py --trials 200 --runs 40

offline:          ## wiring check: scripted model + fake GitHub, nothing leaves the machine
	rm -rf out/offline
	for r in v1 v2 v3; do $(PY) -m agents.repo_scout.run --release $$r --offline --rounds 2 || exit 1; done

pilot:            ## real services, 12 runs per release
	for r in v1 v2 v3; do $(PY) -m agents.repo_scout.run --release $$r --rounds 1; done

collect:          ## the full data collection: 40 runs per release (spec section 14)
	for r in v1 v2 v3; do $(PY) -m agents.repo_scout.run --release $$r --runs 40; done

statement:
	$(PY) -m parline.report.cli statement --jsonl out/runs.jsonl --from repo-scout@v1 --to repo-scout@v3

hosts:
	$(PY) -m parline.report.cli hosts --jsonl out/runs.jsonl

clean:
	rm -rf out .pytest_cache .mypy_cache .ruff_cache
