# 0011 Semantic layer

Status: accepted

## Problem
The reports hold the numbers, but a reader who wants revenue or open AR for a month has to know which table and which filter to use. A metric file names each number once. It can drift from the reports unless a test compares the two.

## Options
1. Skip the semantic layer. No new dependency, but there is no single named definition of each number.
2. Write metrics in a dbt semantic layer file, pinned to one dbt version, with a validation script and tests that compare each metric with the matching report.
3. Write views named after the metrics. Plain SQL with no new dependency, but the month grain and the balance rule are written by hand in each view.

## Decision
Use option 2.

- Files: `models/marts/semantic_models.yml` and `models/marts/metrics.yml`. Pins: dbt-core 1.12.7 (parses the files and writes `semantic_manifest.json`) and dbt-metricflow 0.16.0 (the `mf` command). Both are in the `dbt` extra of pyproject.toml.
- Five semantic models: `trial_balance` (debits and credits), `income_statement` (revenue and expense), `ar_open_items`, `ap_open_items` and `cash_bridge`. Entities are account, period, customer and vendor, plus one primary entity per model. Each has a monthly time dimension.
- `dim_date` is the time spine (`time_spine` in `_marts.yml`, column `date_day`, day grain).
- Eight metrics: `revenue`, `operating_expense`, `net_income` (derived: revenue minus operating expense), `open_ar`, `open_ap`, `ending_cash`, `total_debits` and `total_credits`. All are in integer cents. `operating_expense` is every EXPENSE account, because the chart has no separate cost of sales type.
- Balances use a non-additive dimension on the month end with the maximum, so a quarter or a year shows the last month end and does not add the months.
- Metrics read the reports and facts, not the journal, so a metric and its report share the logic of the model underneath. The tests in tests/test_semantic_layer.py therefore also compare revenue, expense, debits and credits with the journal, ending cash with the closing balance of the CASH accounts in the trial balance, and net income with the balance sheet row. Three grouped queries (aging bucket, customer, report section) cover dimensions and entities.
- Validation: `python scripts/validate_semantic_layer.py <db>` runs `dbt parse`, then `mf validate-configs` (manifest checks and checks against the DuckDB file), then checks that the eight metric names are exactly the expected ones, that there are at least five semantic models and that tests/singular holds eleven tests. It exits 1 with the reason on any failure, including a missing dbt or mf binary and a missing or invalid `semantic_manifest.json`.
- Every measure is used by a metric, so `mf validate-configs` runs each one against the warehouse. A planted bad column is caught (tests/test_semantic_layer.py).

## Complexity
Each metric query is one scan and one group by over the rows of its model. With R rows in a model and M months the cost is O(R) for the scan and O(M) for the output. Not measured.

## Consequences
- A wrong measure expression passes the validation and fails the metric-versus-report comparison. A bad column or an unknown measure fails the validation script. The tests plant both.
- A change of the dbt-core pin needs a check of the semantic layer file against the spec of that version. An older dbt-core line may read these files differently, and this project does not test that.
- The metric time key is the first day of the month, and the reports use the month end. The tests compare by year and month.
- Only DuckDB is tested.
