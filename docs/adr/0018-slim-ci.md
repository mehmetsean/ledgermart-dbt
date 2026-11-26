# 0018 Slim CI on a local state folder

Status: accepted

## Problem
The state-based build of changed models should be runnable and testable offline. The repo has no production warehouse and no artifact store.

## Options
1. Document the dbt command only. Nothing would check it.
2. Point the run at an empty database that attaches the production file. It needs a second profile setup, and unit tests read parent columns from the run database.
3. A small script that runs the command on a copy of the production database, with the production manifest in one local state folder and the output in another folder.

## Decision
Use option 3.

- `scripts/slim_ci.py` calls `src/ledgermart_dbt/slim_ci.py`, which reuses the dbt settings of the runner.
- The command is `dbt build --select state:modified+ --defer --state <folder> --full-refresh`. The full refresh makes a changed incremental model apply to all rows.
- The inputs are one state folder with the production manifest and a copy of the database. The output folder is the only other folder. The run also runs the tests of the selected nodes.
- The state manifest is checked before dbt starts, so a missing or broken folder gives one clear line.
- The output path is resolved once, and the folder must be new or empty and outside the state folder, so the production manifest is not overwritten.
- The database must lie outside the state folder, and neither it nor a side file may be a symbolic link. Hard links are not detected.

## Consequences
- The selection is checked by tests on local folders.
- `--defer` gives no benefit in this setup. Every parent must be in the database copy, and no tested run succeeds because of it. It stays in the command because the spec names it.
- An empty run database fails in tests/test_slim_ci.py. No other partial copy was tested.
- No remote artifact store was used.

## Checks
- tests/test_slim_ci.py.
