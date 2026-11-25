# Orchestration

Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.

`scripts/run_pipeline.py` is the local orchestrator. This page also shows how its steps could map to a scheduler. No scheduler was run in this repo. There is no Airflow DAG or Dagster code here, and the two scheduler columns below are an untested plan.

## Run it

The runner needs the repo checkout and the editable install that `make setup` makes.

1. `make setup`
2. `make all`

`make all` runs the six steps with the work folder `build/pipeline` (12 months, small size, seed 1). `--months` takes 2 to 60, because with one month a small or medium data set has a table with no rows, and source freshness fails on it. `make all WORK=<folder>` picks another folder. The script can also run by itself: `.venv/bin/python scripts/run_pipeline.py --work <folder> --months 2`. Without `--work` it makes a new temporary folder (set `TMPDIR` to choose where), prints its path and keeps it.

## Steps

| Step | Command | Airflow task | Dagster op | Runs after |
| --- | --- | --- | --- | --- |
| generate | `python scripts/run_pipeline.py --work <folder> --steps generate` | generate | generate | nothing |
| load-raw | `python scripts/run_pipeline.py --work <folder> --steps load-raw` | load_raw | load_raw | generate |
| snapshot | `python scripts/run_pipeline.py --work <folder> --steps snapshot` | snapshot | snapshot | load-raw |
| source-freshness | `python scripts/run_pipeline.py --work <folder> --steps source-freshness` | source_freshness | source_freshness | snapshot |
| build | `python scripts/run_pipeline.py --work <folder> --steps build` | build | build | source-freshness |
| docs-generate | `python scripts/run_pipeline.py --work <folder> --steps docs-generate` | docs_generate | docs_generate | build |

What each step does:

- generate: synthbiz writes the synthetic CSV files to `source/`.
- load-raw: the raw loader checks the files and loads them into `pipeline.duckdb`.
- snapshot: `dbt run --select stg_vendors`, then `dbt snapshot`. The snapshot reads that view.
- source-freshness: `dbt source freshness`. It warns when the load is more than 1 day old and fails when it is more than 7 days old.
- build: `dbt build --full-refresh`, which runs the models and tests. dbt build also runs the snapshot again.
- docs-generate: `dbt docs generate --static`, then the static site in `site/`.

## Exit codes and output

- The run stops at the first failed step. Later steps do not start.
- The exit code is 0 when every chosen step passed. A failed dbt or synthbiz command passes its own exit code on. A command ended by a signal, and an error inside the script, give 1. A wrong argument gives 2. `make` reports its own exit code when a command fails.
- Each step that ran prints one line with its name, result and seconds. The output of dbt and synthbiz appears between these lines.

## Work folder

The script writes `source/`, `source.owner`, `pipeline.duckdb`, `target/`, `logs/` and `site/` in the work folder, and replaces files of those names on a later run. The script itself deletes nothing, and it stops when one of these names is a link. synthbiz replaces its own files in `source/` only when `source.owner` shows that an earlier run started with a missing or empty `source/`. A `source/` folder with other content and no `source.owner` stops the generate step. A second run in the same folder reloads the raw tables, rebuilds the incremental table from the start and keeps the snapshot history.

## Mapping to a scheduler (not run)

- Airflow: one task per row, each running the command in the table, chained in the order of the last column.
- Dagster: one op per row, each running the same command, with the same chain in one job.
- Every task needs the same work folder on a disk that all of them can reach. The steps share one DuckDB file, so the chain has no parallel branch.
- A retry rule, a schedule, alerts and secrets are not part of this plan.

## Checks

`pytest tests/test_pipeline.py tests/test_orchestration.py` checks the step order, the exit codes, the work folder rules, one full run and a second run in the same folder, a stale load that stops at source freshness, the make targets and the table above against the code.
