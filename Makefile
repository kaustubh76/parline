# Parline build targets. Every target is safe to run at any stage of the build.

PY ?= python
# OUT: which run's state the reports read (out, out/pilot, ...).
# TAG: evidence folder name, evidence/<TAG>-<date>/. (No trailing comments on these
# lines: make would keep the spaces before '#' in the value.)
OUT ?= out
TAG ?= collection
EVIDENCE ?= evidence
FROM ?= repo-scout@v1
TO ?= repo-scout@v3
# PILOT / COLLECT: where `make pilot` / `make collect` keep the run log and par/regression
# state. Both refuse a folder that already holds runs (see `fresh` below).
PILOT ?= out/pilot
COLLECT ?= out
# RUNS: runs per release in `make collect` (spec 14: 40). RESUME=1 continues each release
# where its run log stops (a collection split across days). PRICES=live prices each call
# from a live OpenRouter quote fetched before the first run: not for the collection, which
# is priced from the bundled snapshot (spec 14.1; `make numbers` refuses live prices).
RUNS ?= 40
RESUME ?=
PRICES ?= snapshot
DATE := $(shell date +%Y-%m-%d)

# $(call fresh,DIR,HINT): stop unless DIR has no run log yet. A second run into a used
# folder would inherit the first one's par and regression baseline and mix the two logs.
fresh = @test ! -e $(1)/runs.jsonl || { echo "$(1)/runs.jsonl already holds runs: par and regression state would carry over. Use a fresh folder, e.g. $(2)"; exit 1; }

.PHONY: setup test unit property integration progress lint typecheck sim offline preflight pilot collect statement hosts evidence numbers site-data site clean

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

preflight:        ## read-only: keys, GitHub token and reachability, model credit, Sentry alerts/dashboard
	$(PY) tools/preflight.py --pilot $(PILOT) --collect $(COLLECT)

pilot:            ## real services, 12 runs per release; environment "pilot", state in $(PILOT)
	$(call fresh,$(PILOT),PILOT=out/pilot-2)
	for r in v1 v2 v3; do SENTRY_ENVIRONMENT=pilot $(PY) -m agents.repo_scout.run --release $$r --rounds 1 --out $(PILOT) || exit 1; done

collect:          ## the data collection: RUNS per release (spec 14: 40), state in $(COLLECT); RESUME=1, PRICES=live
	$(if $(RESUME),,$(call fresh,$(COLLECT),COLLECT=out/collect-2 or RESUME=1))
	for r in v1 v2 v3; do $(PY) -m agents.repo_scout.run --release $$r --runs $(RUNS) $(if $(RESUME),--resume) $(if $(filter live,$(PRICES)),--live-prices) --out $(COLLECT) || exit 1; done

statement:
	$(PY) -m parline.report.cli statement --jsonl $(OUT)/runs.jsonl --from $(FROM) --to $(TO)

hosts:
	$(PY) -m parline.report.cli hosts --jsonl $(OUT)/runs.jsonl

evidence:         ## copy a run's state and reports to evidence/<TAG>-<date>/ (spec 14.5)
	@test -s $(OUT)/runs.jsonl || { echo "no run log at $(OUT)/runs.jsonl"; exit 1; }
	mkdir -p $(EVIDENCE)/$(TAG)-$(DATE)
	for f in runs.jsonl par.json regressions.json prices.json; do \
	  if [ -f $(OUT)/$$f ]; then cp $(OUT)/$$f $(EVIDENCE)/$(TAG)-$(DATE)/; fi; done
	$(PY) -m parline.report.cli statement --jsonl $(OUT)/runs.jsonl --from $(FROM) --to $(TO) \
	  > $(EVIDENCE)/$(TAG)-$(DATE)/statement.txt
	$(PY) -m parline.report.cli hosts --jsonl $(OUT)/runs.jsonl > $(EVIDENCE)/$(TAG)-$(DATE)/hosts.txt
	@echo "evidence written: $(EVIDENCE)/$(TAG)-$(DATE)/"; ls $(EVIDENCE)/$(TAG)-$(DATE)

numbers:          ## post numbers + story check: DIR=evidence/collection-<date> (ENV=pilot previews a pilot)
	@test -n "$(DIR)" || { echo "pass DIR=<folder with runs.jsonl>, e.g. DIR=$(EVIDENCE)/collection-$(DATE)"; exit 1; }
	$(PY) tools/post_numbers.py --evidence $(DIR) $(if $(ENV),--env $(ENV) --preview)

site-data:        ## regenerate site/src/data from the Python code; REAL=out builds every dataset from that run folder
	PYTHONPATH=src:. $(PY) tools/site_data.py $(if $(REAL),--from $(REAL)) $(if $(RUNS),--runs $(RUNS))

site:             ## landing page + onboarding: npm ci, then typecheck, lint, tests, build into site/dist
	cd site && npm ci && npm run check

clean:
	rm -rf out .pytest_cache .mypy_cache .ruff_cache
