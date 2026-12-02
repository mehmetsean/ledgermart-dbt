# 0014 Property-based and golden tests

Status: accepted

## Problem
Every test so far runs on one data set, seed 1 with two months. A model can be right for that set and wrong for another one, for example for a single month or for a seed with an overpayment. The key numbers of the marts also have no fixed record, so a change that moves a total is only noticed when a rule test happens to see it.

## Options
1. Keep one data set and add more hand-written cases. Each case is exact, but only covers what the author thought of.
2. Property-based tests with hypothesis: draw a seed and a month count, generate data, build every model, and check invariants. The count of examples is a cost control, because each example is a full `dbt build`.
3. Option 2 plus a golden file: a small committed record of key numbers for seed 1, compared with the built marts.
4. Snapshot the whole mart tables. Large files, and a diff says little about why a number moved.

## Decision
Use option 3.

- tests/test_properties.py draws a seed from 1 to 40 and a month count from 1 to 3 (size small), runs `synthbiz generate`, loads the files with `load_raw` and runs `dbt build` in a temporary folder. Hypothesis runs six examples with `derandomize=True`, no example database and no deadline, so the same six runs happen on every machine. The test asserts that the build exits with 0, that no test failed, and that all twelve singular tests ran. It then checks invariants with SQL written against the raw tables, not by calling the singular tests again: trial balance debits equal credits in every period, the balance sheet balances in every period, the sums and the row count of `fct_gl_line` equal those of `raw.journal_lines` (and the count is above zero), and the open AR and open AP at every month end equal the control account balance computed from the raw lines. A second test deletes the open items of a copy and shows that the open item check fails.
- A fixed case (seed 1, 14 months, size small) runs the same checks on data that crosses a year end, and asserts the last three periods: 2025-12, 2026-01 and 2026-02.
- tests/golden/seed1_months2_small.json holds, for seed 1, two months, size small: debit and credit totals of the trial balance per period, net income per period, GL cash at each month end and the row count of each of the thirteen marts. The data is synthetic and the file says so.
- `scripts/update_golden.py` generates the data, builds the project and writes the file. With `--check` it compares and exits 1 with the changed keys and one line that names the fix. `ledgermart_dbt.golden` holds the query and compare code, so mypy strict and pytest see it.
- tests/test_golden.py compares the built marts with the file, and also compares the file with sums read from the raw tables by separate queries (totals per period, net income per period, GL cash at each month end, and the row counts that equal a raw table). A golden file that only repeats current output would prove little, so these values are re-derived from raw. The test also runs the script, once to write a file that must equal the committed one, and once with a file that has one changed count to show the stale message.

## Complexity
Each example costs one data generation, one load and one `dbt build`, so the time is linear in the number of examples and in the journal size. Not measured. The invariants are single aggregates, O(N) for N rows of a mart.

## Cost
Each example is a full `dbt build`, so the time grows with the number of examples. Run `pytest tests/test_properties.py tests/test_golden.py --no-cov --durations=5` to see the time on your machine. Timing is not recorded in the repo.

## Limits
- Six examples do not cover the seed space. They show that the models and the rules hold for those runs, not for every seed.
- Only the small size and one to three months are drawn. The one longer case is the fixed 14 month run. These tests do not try a larger size.
- The golden file pins seed 1. If the pinned synthbiz commit changes the data, the file must be regenerated and the new numbers read by a person.
- The golden file fails after any deliberate model change that moves a number. Run `python scripts/update_golden.py` and review the diff.
