# 0018 Slim CI on a local state folder

Status: accepted

## Problem
The state-based build of changed models should be runnable and testable offline. The repo has no production warehouse and no artifact store.

## Options
1. Document the dbt command only. Nothing would check it.
2. Point the run at an empty database that attaches the production file. It needs a second profile setup, and unit tests read parent columns from the run database.
3. A small script that copies the production database into the output folder and runs the command on that copy, with the production manifest in one local state folder.

## Decision
Use option 3.

- `scripts/slim_ci.py` calls `src/ledgermart_dbt/slim_ci.py`, which reuses the dbt settings of the runner.
- The command is `dbt build --select state:modified+ --defer --state <folder> --full-refresh`. The full refresh makes a changed incremental model apply to all rows.
- The inputs are one state folder with the production manifest and the production database file. The script only reads them. It copies the database into the output folder, and dbt writes only to that copy, so every run starts from a fresh copy. The run also runs the tests of the selected nodes.
- The state manifest is checked before dbt starts, so a missing or broken folder gives one clear line.
- The output path is resolved once, and the folder must be new or empty and outside the state folder, so the production manifest is not overwritten.
- The database must lie outside the state folder, and neither it nor a side file may be a symbolic link. It is refused when a `.wal`, `.wal.checkpoint` or `.wal.recovery` file lies next to it, because a copy of the main file alone could miss changes. It is refused when the part of its name before the first dot is a schema name (`main`, `raw`, `dq_failures`) or a DuckDB name (`system`, `temp`).

## Consequences
- The selection is checked by tests on local folders.
- `--defer` gives no benefit in this setup. Every parent that is not selected must already be in the production database file, and no tested run succeeds because of it. It stays in the command because the spec names it.
- An empty run database fails in tests/test_slim_ci.py. No other partial copy was tested.
- In the tested cases, a change to `macros/generate_schema_name.sql`, a change to `macros/dq_results.sql` and a new hook entry in `dbt_project.yml` select nothing, so such changes need a full build. tests/test_slim_ci.py checks each case.
- Each run needs free disk space for one more copy of the database.
- No remote artifact store was used.

## Checks
- tests/test_slim_ci.py.
