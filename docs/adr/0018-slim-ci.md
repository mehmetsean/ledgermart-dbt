# 0018 Slim CI on local artifact folders

Status: accepted

## Problem
The state-based build of changed models should be runnable and testable offline. The repo has no production warehouse and no artifact store.

## Options
1. Document the dbt command only. Nothing would check it.
2. Point the run at an empty database that attaches the production file. It needs a second profile setup, and unit tests read parent columns from the run database.
3. A small script that runs the command on a copy of the production database, with the production artifacts in one local folder and the new artifacts in another.

## Decision
Use option 3.

- `scripts/slim_ci.py` calls `src/ledgermart_dbt/slim_ci.py`, which reuses the dbt settings of the runner.
- The command is `dbt build --select state:modified+ --defer --state <folder> --full-refresh`. The full refresh makes a changed incremental model apply to all rows.
- The state manifest is checked before dbt starts, so a missing or broken folder gives one clear line.
- The output folder must be new or empty and outside the state folder, so the production manifest is not overwritten and no linked file is written through.

## Consequences
- The selection is proven by tests on local folders.
- With a full copy of the database, `--defer` finds every parent in the copy. It stays in the command so the command matches the usual slim CI form. A run database that is not a full copy did not pass a run here.
- No remote artifact store was used.

## Checks
- tests/test_slim_ci.py.
