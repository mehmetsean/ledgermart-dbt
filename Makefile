.PHONY: setup check data build test docs bench all

PYTHON = .venv/bin/python
DBT = .venv/bin/dbt
WORK = build/pipeline
RUN = $(PYTHON) scripts/run_pipeline.py --work "$(WORK)"

setup:
	uv venv --clear .venv
	uv pip install --python .venv/bin/python -e ".[dev,dbt]"
	$(DBT) deps

check:
	. .venv/bin/activate && scripts/check_all.sh

data:
	$(RUN) --steps generate load-raw

build: data
	$(RUN) --steps snapshot source-freshness build

test:
	$(PYTHON) -m pytest

docs: build
	$(RUN) --steps docs-generate

bench:
	test -n "$(strip $(WORK))"
	$(PYTHON) scripts/benchmark.py --out "$(WORK)/benchmark.md"

all:
	$(RUN)
