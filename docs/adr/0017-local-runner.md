# 0017 Local pipeline runner

Status: accepted

## Problem
The steps from data to docs should run in a fixed order with one command, stop on the first failure and show where the time goes. The repo has no scheduler.

## Options
1. Install Airflow or Dagster in this repo. It adds a scheduler setup for six steps in a line, and running a scheduler is outside the scope of this repo.
2. Make targets that call dbt directly. The order and the dbt settings would live in the Makefile, and a timing line per step would need shell code.
3. A small Python runner that reuses the loader, the site writer and the dbt settings of the site build, with Make targets as short names for it.

## Decision
Use option 3.

- `src/ledgermart_dbt/pipeline.py` holds the steps in one ordered table: generate, load-raw, snapshot, source-freshness, build, docs-generate. `scripts/run_pipeline.py` calls it. `--steps` picks steps and the table fixes their order.
- `scripts/build_site.py` takes its synthbiz command, dbt settings and argument rules from the same module.
- A failed dbt or synthbiz command ends the run with that exit code, or with 1 when a signal ended the command. An error inside a step or a refused work folder ends it with 1. A signal sent to the runner itself is not turned into 1. A wrong argument ends it with 2.
- `--months` takes 2 to 60. At one month with seed 1, the small and medium sizes have a table with no rows, and dbt source freshness fails on it. `build_site.py` runs no freshness check and keeps 1 to 60.
- `build` uses `--full-refresh`, so a second run in one work folder does not keep rows of the earlier data in the incremental table.
- The runner stops before any step when one of its output names in the work folder is a link, when an output folder holds a link, or when the resolved work path holds `*`, `?`, `[`, `]`, `#` or a backslash.
- The runner removes no folder. A run can change or replace a file that already has a name a step writes, and `source/` has its own rule. synthbiz replaces its files in `source/` only when the marker `source.owner` holds the hash of the current `source/manifest.json` and that manifest says it is synthetic. It then deletes every file it knows by name, `.parquet` files included. The marker is written after a generate step succeeds.
- synthbiz runs with `python -P`, so the current folder is not added to the import path. Folders listed in `PYTHONPATH` still apply, and an empty entry there means the current folder.
- Make targets: `data`, `build` (runs `data` first), `docs` (runs `build` first), `all` (one run of every step), `test` (pytest) and `bench` (writes the benchmark to the work folder, so the committed file stays as it is).

## Consequences
- After `make setup`, which runs `dbt deps`, one command builds the data, runs every dbt test and writes the site.
- `make check` stays the command for lint, types and tests. `make all` does not run pytest.
- There is no schedule, retry or alert. docs/orchestration.md maps the steps to scheduler tasks, and no scheduler was run.

## Checks
- tests/test_pipeline.py and tests/test_orchestration.py.
