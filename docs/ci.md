# CI and slim CI

Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.

## What runs locally

1. `make setup` installs the Python packages and runs `dbt deps`.
2. `. .venv/bin/activate && scripts/check_all.sh` runs ruff, the format check, mypy, sqlfluff, `dbt --version`, `dbt deps`, `git diff --exit-code package-lock.yml` (it fails when `dbt deps` changed the lock file) and pytest. `make check` runs the same script.
3. `make all` runs the data pipeline (see [orchestration.md](orchestration.md)). It does not run pytest.

## GitHub workflow

`.github/workflows/ci.yml` runs the lint, type and test commands on pushes to main and on pull requests. While the repository is public it runs on ubuntu-latest. It has no slim CI step of its own. pytest runs the slim CI tests on local folders.

## Slim CI

`scripts/slim_ci.py` takes two inputs: one local state folder with the production manifest (`--state`) and the production database file (`--db`). The script only reads them. It copies the database into the output folder (`--out`) as `database/<file name>`, and dbt writes only to that copy. Every run starts from a new copy, because `--out` must be new or empty. It runs this command:

`dbt build --select state:modified+ --defer --state <production artifacts> --full-refresh`

It builds the nodes that differ from the production manifest, and their children, and it runs their tests. When a report model is selected, the run results also list the exposure `finance_dashboard` as `no-op`. Use only a state folder from a run you trust. It was never run against a remote artifact store. Fetching and storing artifacts is not part of this repo.

### Try it

Run these from the repo folder, after `make setup` and `. .venv/bin/activate`.

1. Make the production data and artifacts: `make build WORK=build/prod`
2. Add the line `-- changed` at the end of `models/marts/rpt_ar_aging.sql`.
3. Run slim CI: `python scripts/slim_ci.py --state build/prod/target --db build/prod/pipeline.duckdb --out build/ci/run`
4. Undo the change: `git checkout -- models/marts/rpt_ar_aging.sql`

The run writes `database/` (the copy), `target/` (the new artifacts) and `logs/` inside `--out`. For another run, pick a new `--out` folder. The copy needs as much free disk space as the production file.

### Rules of the script

- `--state`, `--db` and `--out` are refused when the path as given is a symbolic link, or when it is one after `.` and `..` are removed from its text. A symbolic link used as a parent folder is followed.
- `--state` must be a folder with a `manifest.json` that is a regular file, at most 100 MB, and a dbt manifest.
- `--db` must be an existing regular file outside the state folder. A `.tmp` side folder or file next to it must not be a symbolic link or hold one.
- `--db` is refused when a `.wal`, `.wal.checkpoint` or `.wal.recovery` file or folder lies next to it. A database that was not closed cleanly can keep recent changes there, and a copy of the main file alone would miss them. Close every program that uses the database first. The script cannot detect a program that still has the database open.
- `--db` is refused when the part of its file name before the first dot, with leading dots ignored, is `main`, `raw`, `dq_failures`, `system` or `temp` (in any case). The database is named after that part. The project has schemas called `main`, `raw` and `dq_failures`, and DuckDB uses `system` and `temp` itself.
- The state folder and `--db` must come from the same production run. The script cannot check this.
- The resolved `--out` path must be new or an empty folder, and must not be the state folder or lie inside it. It must also not be, or lie inside, the path of a side file of `--db`. dbt writes a new `manifest.json`, and this keeps the production one.
- `--project` picks another project folder, which needs its own installed packages (`dbt deps`). The default is the repo, and the profile is always `profiles/duckdb`. The script runs from a repo checkout.
- No path may hold `*`, `?`, `[`, `]`, `#` or a backslash.
- The script deletes nothing.

### Exit codes

- 0: dbt finished without a failure, also when nothing was selected.
- 1: a path or file was refused or could not be used, or a dbt command ended by a signal.
- 2: a wrong argument.
- When dbt itself fails, the script passes the dbt exit code on.

### Limits

- `--defer` gives no benefit in this setup. Every parent that is not selected must already be in `--db`, and no tested run succeeds because of `--defer`. dbt reads a parent from the production name only when it is not in the database of the run ([dbt defer](https://docs.getdbt.com/reference/node-selection/defer)).
- An empty database does not work: in the tested case the run fails because a parent relation does not exist.
- `state:modified` compares the nodes of the project, such as models, tests and snapshots, with the manifest. It does not see every project file. In the tested cases, each of these changes selects nothing and the run ends with exit code 0:
  - a change in the input data,
  - a change to `macros/generate_schema_name.sql`,
  - a change to `macros/dq_results.sql`, the macros of the `on-run-start` and `on-run-end` hooks,
  - a new `on-run-start` or `on-run-end` entry in `dbt_project.yml`.

  For such a change, run a full `make build` instead. See the [dbt notes on state comparison](https://docs.getdbt.com/reference/node-selection/state-comparison-caveats) for other cases, such as `tags`, `meta` and environment variables.
- `--full-refresh` rebuilds a selected incremental model from the start, so the run does not show how an incremental update behaves.
- No time saving was measured.

## Checks

`pytest tests/test_slim_ci.py --no-cov` builds the project once on synthetic data and then checks that an unchanged project and changed input data select nothing, that a changed model selects it and its children, that a changed incremental model rewrites an old period, that the changes listed under Limits select nothing, that the state manifest and `--db` stay unchanged and that bad folders and files are refused.
