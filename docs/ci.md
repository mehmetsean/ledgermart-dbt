# CI and slim CI

Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.

## What runs locally

1. `make setup`
2. `. .venv/bin/activate && scripts/check_all.sh` runs ruff, the format check, mypy, sqlfluff, `dbt --version` and pytest. `make check` runs the same script.
3. `make all` runs the data pipeline (see [orchestration.md](orchestration.md)). It does not run pytest.

## GitHub workflow

`.github/workflows/ci.yml` runs the lint, type and test commands on pushes to main and on pull requests. While the repository is public it runs on ubuntu-latest. It has no slim CI step of its own. pytest runs the slim CI tests on local folders.

## Slim CI

`scripts/slim_ci.py` takes two inputs: one local state folder with the production manifest (`--state`) and a copy of the production database (`--db`). The second folder (`--out`) is output only. It runs this command:

`dbt build --select state:modified+ --defer --state <production artifacts> --full-refresh`

It builds the nodes that differ from the production manifest, and their children, and it runs their tests. Use only a state folder from a run you trust. It was never run against a remote artifact store. Fetching and storing artifacts is not part of this repo.

### Try it

Run these from the repo folder, after `make setup` and `. .venv/bin/activate`.

1. Make the production data and artifacts: `make build WORK=build/prod`
2. Add the line `-- changed` at the end of `models/marts/rpt_ar_aging.sql`.
3. Make a folder for the copy: `mkdir -p build/ci`
4. Copy the database: `cp build/prod/pipeline.duckdb build/ci/pipeline.duckdb`
5. Run slim CI: `python scripts/slim_ci.py --state build/prod/target --db build/ci/pipeline.duckdb --out build/ci/run`

6. Undo the change: `git checkout -- models/marts/rpt_ar_aging.sql`

The run writes `target/` (the new artifacts) and `logs/` inside `--out`. For another run, pick a new `--out` folder.

### Rules of the script

- `--state` must be a folder, not a symbolic link, with a `manifest.json` that is a regular file, at most 100 MB, and a dbt manifest.
- `--db` must be an existing regular file outside the state folder, not a symbolic link. Its `.wal`, `.tmp`, `.wal.checkpoint` and `.wal.recovery` side files must not be symbolic links or hold any. Hard links are not detected. The script writes into it, so pass a copy and never the production file. The script cannot tell the two apart.
- `--out` is refused when the path as given is a symbolic link, or when it is one after `.` and `..` are removed from its text. A symbolic link used as a parent folder is followed. The resolved path must be new or an empty folder, and must not be the state folder or lie inside it. dbt writes a new `manifest.json`, and this keeps the production one.
- `--project` picks another project folder. The default is the repo, and the profile is always `profiles/duckdb`. The script runs from a repo checkout.
- No path may hold `*`, `?`, `[`, `]`, `#` or a backslash.
- The script deletes nothing.

### Exit codes

- 0: dbt finished without a failure, also when nothing was selected.
- 1: a path or file was refused or could not be used, or a dbt command ended by a signal.
- 2: a wrong argument.
- When dbt itself fails, the script passes the dbt exit code on.

### Limits

- `--defer` gives no benefit in this setup. Every parent must be in the database copy, and no tested run succeeds because of `--defer`. dbt reads a parent from the production name only when it is not in the database of the run ([dbt defer](https://docs.getdbt.com/reference/node-selection/defer)).
- An empty database does not work: in the tested case the run fails because a parent relation does not exist.
- `state:modified` compares project files with the manifest. In the tested case, a change in the input data alone selects nothing. See the [dbt notes on state comparison](https://docs.getdbt.com/reference/node-selection/state-comparison-caveats) for other cases, such as `tags`, `meta` and environment variables.
- `--full-refresh` rebuilds a selected incremental model from the start, so the run does not show how an incremental update behaves.
- No time saving was measured.

## Checks

`pytest tests/test_slim_ci.py --no-cov` builds the project once on synthetic data and then checks that an unchanged project and changed input data select nothing, that a changed model selects it and its children, that a changed incremental model rewrites an old period, that the state manifest stays unchanged and that bad folders and files are refused.
