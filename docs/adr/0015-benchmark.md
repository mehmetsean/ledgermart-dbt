# 0015 Benchmark against naive queries

Status: accepted

## Problem
The layered models (staging, intermediate, marts) cost a build step and extra tables. A reader should be able to see what the layers cost and whether they change any number. A claim of speed or of correctness needs a check a reader can run.

## Options
1. Compare only the final numbers against raw SQL. This shows equality but says nothing about cost.
2. Compare wall time only. Fast to write, but a wrong report would look good.
3. One naive, self-contained query per report on the raw tables, an equality check row for row, then timing at several sizes. Equality comes first, so a timing row never exists for a report that differs.
4. A dbt-native comparison with a package. It adds a dependency and hides the query that is compared.

## Decision
Use option 3, for the trial balance, the income statement and the balance sheet.

- `src/ledgermart_dbt/benchmark.py` holds the three naive queries. Each is one statement with common table expressions over `raw.chart_of_accounts` and `raw.journal_lines`. It builds its own month grid from the journal dates, so it shares no model with the layered build. `check_equal` compares the two row lists, in the same order, and raises `BenchmarkMismatch` with the report and the first differing row.
- `scripts/benchmark.py` generates synthbiz data (seed 1) for each case, loads it, measures and writes docs/benchmark.md. The default cases are 1 month small, 12 months small, 12 months large and 36 months large.
- Four times are recorded per report: the wall time of `dbt run --select +<model>` on a fresh copy of the raw database (median of three runs), the elapsed time dbt reports for the same run, a read of the built table, and the naive query. Tests are not part of the timed run.
- tests/test_benchmark.py checks the naive queries against hand-derived numbers on a four row ledger, checks that the layered marts equal the naive queries on generated data, and plants a difference in a mart and in the raw data to show that the check fails. It also checks that docs/benchmark.md holds the text of the script.

## Complexity
Each naive query is one scan of the journal lines, one hash aggregate by account and period, and one window sum over the account by period grid: O(N + A P log P) for N lines, A accounts and P periods. Not measured: the sizes tried are too small to show growth (see docs/benchmark.md).

## Reading
The layered build is slower than the naive query at every size tried, because it pays for dbt start up and for writing tables. That is a cost of the layers, and the file says so. The layers are justified by shared logic and by tests on each step, not by speed. The sizes stop at about thirty thousand journal lines, so nothing here says how the two compare on a ledger of millions of lines.

## Limits
- One machine and one seed. Numbers from another machine can differ.
- The recorded run was on a busy machine. The tables show medians of three runs with no spread, so the noise between runs is not in the file.
- The naive queries are written by the same author as the models and use the same account rules, so equality shows that the layering does not change the numbers. It does not show that the account rules are right. The hand-derived test covers the rules on a small ledger.
- Only DuckDB is measured.
- The timing includes dbt start up for each run, which a long-running service would not pay each time.
