# 0013 Failed rows in a separate schema, a test summary and mutation tests

Status: accepted

## Problem
A failed data test shows a count in the dbt log. A reader who wants the rows has to rerun the test SQL by hand. There is also no single place that says how many tests passed, failed or were skipped. The accounting tests only prove something if they fail when the books are broken, so each one needs a planted break that shows it.

## Options
1. Keep the log output. Nothing to build, but the failed rows are lost after the run.
2. Turn on `store_failures` for every data test. dbt writes the rows of a failed test to a table. The project gets one table per test.
3. Option 2, plus a hook that saves each test result to one table and a view that counts the results.
4. Read `run_results.json` in Python and report from there. The result stays outside the warehouse and cannot be queried with SQL next to the models.

## Decision
Use option 3.

- `dbt_project.yml` sets `+store_failures: true` and `+schema: dq_failures` for all data tests. `macros/generate_schema_name.sql` uses the custom schema as given, so the tables land in `dq_failures` and not in a schema named after the target. Models keep the target schema.
- The hook `create_dq_results` (on-run-start) creates the schema `dq_failures` and the table `dq_failures.dq_test_results` if they are missing. The hook `save_test_results` (on-run-end) deletes the rows of the tests that ran and inserts one row each: test name, kind (generic or singular), model, result, failures, invocation id and time. It runs after the tests, also when a test fails. A run without tests writes nothing.
- `dq_test_summary` is a view with an enforced contract and a description on every column. It has one row for each result (pass, fail, warn, error, skipped), with the test count and the stored failed rows, zero counts included. A view is used because inside `dbt build` the model is built before the tests run. The view reads the table when it is queried, so it shows the finished run.
- Unit tests are not counted. They run on fixed inputs and have no stored rows.
- A twelfth singular test, `assert_no_mart_period_is_outside_the_journal_range`, covers the last invariant of the spec: no mart row has a period outside the first and the last period of the journal.
- tests/test_mutations.py has one planted break for each of the twelve singular tests: a data break on a copy of the raw tables, or an edit of a model in a copy of the project. For each, the named test fails, its table in `dq_failures` holds exactly the planted rows where the break is on raw data or a mart period, and the summary counts the failures. Some breaks also fail other tests that read the same data; the expected list is written next to each break. The range test has a break for each of the nine marts above the last period, two below the first period and two with a null period. A clean build passes all twelve, their `dq_failures` tables are empty, and the summary counts every data test as a pass. Further tests cover a warn severity test and a test that cannot run (counted as warn and error), that only `dq_failures` tables use a custom schema, the empty summary, a second run that replaces the first rows, and skipped tests after a failure.

## Complexity
The hook deletes and inserts one row per test that ran, O(T) for T tests. The summary groups T rows into five. Not measured.

## Consequences
- `dq_failures` holds one table per data test. They are replaced on every run of the test.
- `dq_test_results` keeps the latest result of each test name. A test that is removed from the project keeps its old row until the table is dropped. History across runs is not kept.
- A partial run, for example one selected test, updates only the rows of the tests that ran. The summary then mixes the latest results of different runs.
- The mutation tests plant breaks that were chosen by hand. They show that each test can fail. They do not prove that no other break goes unseen.
- Great Expectations or Soda style checks are not part of this project.
