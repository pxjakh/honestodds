PY ?= python3
VENV := .venv
BIN := $(VENV)/bin
export PYTHONPATH := src
export OMP_NUM_THREADS := 1

.PHONY: install run test verify evaluate reproduce charts site check-site hygiene

install: $(BIN)/uvicorn
$(BIN)/uvicorn: requirements.txt
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q -r requirements.txt
	@touch $@

run: install          ## open http://127.0.0.1:8000
	$(BIN)/python -m honestodds.api

test: install
	$(BIN)/python -m pytest

verify: install       ## one command: checksums, tests, live server check. No network needed.
	$(BIN)/python scripts/smoke.py

evaluate: install     ## recompute every published number (about a minute on 4 cores)
	$(BIN)/python -m honestodds.evaluate

reproduce: install    ## recompute and compare with the saved numbers
	$(BIN)/python -m honestodds.evaluate --check

charts: install
	$(BIN)/python scripts/charts.py

site: install         ## build the public website into site/
	$(BIN)/python scripts/build_site.py

check-site: site      ## compare the website with the Python app. Needs Node 18+.
	$(BIN)/python scripts/check_site.py

hygiene:
	$(PY) scripts/hygiene.py
