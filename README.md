# ledgermart-dbt

ledgermart-dbt is a small, runnable dbt project that models a ledger as a finance star schema on DuckDB. The input is synthetic bookkeeping data. The trial balance, the income statement, the balance sheet, the AR and AP aging reports, the monthly cash bridge and a semantic layer with eight metrics are built, with tests that encode accounting rules (the control accounts tie to the open items, and GL cash ties to the bank plus reconciling items). One command is planned to build the models, run every test and write a static docs site. No cloud account is planned to be needed.

Not affiliated with dbt Labs. dbt and DuckDB are named only to say what the project runs on.

Status, built:

- Raw loader (scripts/load_raw.py): checks synthbiz files against their manifest, then loads them to DuckDB.
- Staging views (models/staging): one per raw table.
- Intermediate tables (models/intermediate): signed journal lines, entry totals, open AR and AP items and a cash to bank bridge.
- Dimensions (models/marts): dates, accounts, customers and vendors.
- Facts and reports (models/marts): `fct_gl_line`, `fct_trial_balance_monthly`, `fct_ar_open_item`, `fct_ap_open_item`, `fct_cash_bridge_monthly`, `rpt_income_statement_monthly`, `rpt_balance_sheet_monthly`, `rpt_ar_aging` and `rpt_ap_aging`.
- Semantic layer (`semantic_models.yml` and `metrics.yml` in models/marts): eight metrics.
- Vendor snapshot (`snapshots/snap_vendor.yml`) with a script for an invented second load.
- Twelve singular tests in tests/singular.
- Failed rows of every data test in the `audit` schema, and the view `dq_test_summary` (models/dq) with the test count by result.
- A planted break for each singular test (tests/test_mutations.py).
- Property-based tests over random seeds and month counts (tests/test_properties.py) and a golden file of key numbers for seed 1 (tests/golden, synthetic data) with `scripts/update_golden.py`.

The repo also holds the project config, the license, the checks and the design documents. The plan is in [docs/spec.md](docs/spec.md), the short design is in [docs/design.md](docs/design.md) and the decisions are in [docs/adr](docs/adr).

## Layout

```mermaid
flowchart LR
    raw[raw tables] --> stg[staging views]
    stg --> int[intermediate models]
    int --> dims[dimensions]
    int --> facts[facts]
    dims --> rpt[reports: statements and aging built]
    facts --> rpt
```

This diagram shows the layers and what is built. The raw layer (scripts/load_raw.py), the staging views (models/staging) and the intermediate tables (models/intermediate) and the dimensions, `fct_gl_line`, `fct_trial_balance_monthly`, `rpt_income_statement_monthly`, `rpt_balance_sheet_monthly`, `fct_ar_open_item`, `fct_ap_open_item`, `rpt_ar_aging` and `rpt_ap_aging` (models/marts) exist. Staging renames, casts and trims, has no joins and keeps money in integer cents. Every staging model and column has a description. Key and code columns have generic tests (unique, not_null, relationships, accepted_values). Source freshness is configured on the raw schema as a load-time check.

The intermediate models (models/intermediate) are tables. They hold the shared logic: `int_journal_lines_enriched` (each line with its account and a signed amount), `int_entry_totals` (debit and credit totals per entry), `int_month_ends`, `int_ar_open_items` and `int_ap_open_items` (invoices with an open amount at each month end) and `int_cash_bank_bridge` (GL cash against the bank balance plus reconciling items at each month end). Dates are compared by posting date, not by period label. They have descriptions, generic tests and thirteen dbt unit tests with fixed inputs (credit-normal signs, period assignment for a close-window line, zero-amount lines, open items to date, overpayments, early receipts and payments, the cash bridge).

The dimensions (models/marts) are tables with enforced contracts: `dim_date` (a day spine over the journal months, with period label, month end, quarter, year and a month end flag), `dim_account` (type, normal balance, role, statement and report section), `dim_customer` and `dim_vendor`. Keys have unique and not_null tests, code columns have accepted_values tests, and the intermediate models have relationships tests to `dim_date` and `dim_account`. Four dbt unit tests cover a leap February, a close-window line, the year end and a quarter boundary. `dim_vendor` reads staging and shows the current load. Facts at line grain use the posting date, and facts at account by period grain use the period label, see [ADR 0005](docs/adr/0005-date-dimension-and-one-basis.md).

`fct_gl_line` is an incremental table with grain one journal line and an enforced contract. A run reloads the latest period in the table and the one before it, so a late posting into the previous period is picked up. A full refresh is the reference. Four dbt unit tests cover the filter, including an empty table, and tests/test_fct_gl_line.py checks that a second run after adding a later period, or a late line, equals a full refresh, and that removing the lookback makes the result differ. See [ADR 0006](docs/adr/0006-incremental-fact.md).

`fct_trial_balance_monthly` has one row for every account and month: opening, debits, credits and closing in integer cents, as net debit (a credit balance is negative). It groups by the period label and has no year end close. Three dbt unit tests hold values worked out by hand. Four singular tests in tests/singular check, for the trial balance, that every journal entry balances, that the trial balance has equal debits and credits and zero opening and closing sums in each period, that its debits and credits per period equal those of `fct_gl_line`, and that no journal line has an unknown account. tests/test_trial_balance.py plants a data break for the entry and account tests, breaks a copy of the model for the balance and match tests, and checks that each one fails. See [ADR 0007](docs/adr/0007-trial-balance.md).

`rpt_income_statement_monthly` and `rpt_balance_sheet_monthly` are tables with enforced contracts, one row per account and period, built on the trial balance. Revenue, liabilities and equity are shown in their natural sign. The balance sheet has one extra row per period, `NET_INCOME_TO_DATE`, because there is no year end close. Two singular tests check that assets equal liabilities plus equity and that cumulative net income on the income statement equals that row. Two dbt unit tests hold values worked out by hand. See [ADR 0008](docs/adr/0008-financial-statements.md).

`fct_ar_open_item` and `fct_ap_open_item` have one row per open invoice at each month end, from the intermediate open item models, with days past due and an aging bucket (CURRENT, DAYS_1_30, DAYS_31_60, DAYS_61_90, OVER_90, or NO_DUE_DATE). `rpt_ar_aging` and `rpt_ap_aging` give the invoice count and the open amount for every bucket at every month end. All four have enforced contracts. Six dbt unit tests in marts plus two in intermediate hold values worked out by hand (bucket edges at 0, 30, 31, 60, 61 and 90 days, an overpayment, a null due date, report sums with a credit balance, an empty fact, and an early receipt and payment). Bucket totals in `rpt_ar_aging` and `rpt_ap_aging` are net of credit balances: an overpaid invoice reduces its bucket, and `invoice_count` still counts it. Four singular tests check that the AR and AP open items equal the control account balances and that each report equals its fact. tests/test_aging.py plants a break for each of them. See [ADR 0009](docs/adr/0009-open-items-and-aging.md).

`fct_cash_bridge_monthly` has one row per month end, from `int_cash_bank_bridge`, with GL cash, the bank balance, the reconciling items, the difference and a boolean `ties_to_bank` (the difference is zero). Money is in integer cents (bigint) and `month_end` has a relationship test to `dim_date`. It is a table with an enforced contract. One singular test checks that GL cash equals the bank balance plus the reconciling items at each month end, that `ties_to_bank` agrees with that, and that GL cash equals the trial balance closing of the CASH accounts. Two dbt unit tests hold values worked out by hand (a tie and a one-cent break). See [ADR 0010](docs/adr/0010-cash-bridge.md).

The semantic layer (models/marts/semantic_models.yml and models/marts/metrics.yml) defines five semantic models over the facts and reports and eight metrics: `revenue`, `operating_expense`, `net_income`, `open_ar`, `open_ap`, `ending_cash`, `total_debits` and `total_credits`, all in integer cents. `dim_date` is the time spine. The flows (revenue, expense) add up over time. The balances (open AR, open AP, GL cash) take the value at the last month end of the window. It is pinned to dbt-core 1.12.7 with dbt-metricflow 0.16.0, and `python scripts/validate_semantic_layer.py ledgermart.duckdb` runs `dbt parse` and `mf validate-configs` (which also checks the definitions against the DuckDB file). The same command checks the counts: the eight metric names, at least five semantic models and twelve files in tests/singular. It exits 1 with the tool output, or a clear message when dbt, mf or `semantic_manifest.json` is missing or invalid. tests/test_semantic_layer.py queries every metric with `mf query` and compares it with plain SQL on the reports (and, for revenue, expense, debits and credits, on the journal, and for ending cash on the closing balance of the CASH accounts in the trial balance). It also queries open AR by aging bucket and by customer, and revenue and expense by report section, and compares each with plain SQL. Then it plants a wrong measure, a data break, a bad column, an unknown measure and a dropped metric. A metric that sums the wrong lines passes the validation and fails the report comparison. See [ADR 0011](docs/adr/0011-semantic-layer.md).


The vendor snapshot (`snapshots/snap_vendor.yml`) records vendor history with the check strategy on vendor name, category and terms. The data has one load, so `python scripts/make_second_load.py <synthbiz folder> <new folder>` copies it and makes an invented second load: one vendor renamed, one with changed terms and one new vendor (invented, see DATA.md). After `python scripts/load_raw.py <new folder> ledgermart.duckdb`, a second `dbt snapshot` closes the old rows and opens new ones, with `dbt_valid_from` and `dbt_valid_to`. Run `dbt run --select stg_vendors` first, because the snapshot reads that view. Tests: one current row per vendor, windows without an overlap or a gap, a changed vendor with two rows and an unchanged one with one (tests/test_snapshots.py runs load, snapshot, second load, snapshot and changes the category alone, and breaks a copy six ways; tests/test_second_load.py covers the script). See [ADR 0012](docs/adr/0012-vendor-snapshot.md).

`store_failures` is on for every data test, so the rows of a failed test are written to a table of the same name in the schema `audit`. After each test run a hook (macros/dq_results.sql) saves one row per test to `audit.dq_test_results`: the latest result of each test name. `dq_test_summary` is a view with an enforced contract. It has one row for each result (pass, fail, warn, error, skipped) with the test count and the stored failed rows. `select * from dq_test_summary` shows it after `dbt build`. A twelfth singular test checks that no mart row has a period outside the journal range. tests/test_mutations.py plants one break for each of the twelve singular tests, checks that the test fails, that its `audit` table holds the planted rows (for the raw data and mart period breaks) and that the summary counts the failures, tries the range test on each of the nine marts with a period above the range, and with a null period on two of them, and checks that a clean build passes all twelve with empty `audit` tables. See [ADR 0013](docs/adr/0013-dq-summary-and-mutation-tests.md).

tests/test_properties.py runs hypothesis over a seed and a month count: it generates synthetic data, builds every model, and checks that every dbt test passes and that the trial balance, the balance sheet, `fct_gl_line` against the raw lines, and open AR and AP against the control accounts hold. The example count is small (six, fixed by `derandomize`) because each example is a full build. tests/golden/seed1_months2_small.json holds key numbers for seed 1 (synthetic data). `python scripts/update_golden.py` rewrites it, `--check` compares, and tests/test_golden.py fails with the line "golden file is stale" when it is out of date. See [ADR 0014](docs/adr/0014-property-and-golden-tests.md).

## Benchmark

`python scripts/benchmark.py` compares the layered build with one self-contained naive query per report (trial balance, income statement, balance sheet) on synthetic data. It stops if the two differ in any row, then writes [docs/benchmark.md](docs/benchmark.md). The recorded run on one machine (Apple M4) shows 3 to 6 seconds for a fresh `dbt run` of a report chain (dbt start up and a database copy included) against 10 to 30 milliseconds for the naive query, at 78 to 30814 journal lines. The layered build is slower at every size tried, so the layers are for shared logic and tests, not speed. The growth rate with size is not measured. See [ADR 0015](docs/adr/0015-benchmark.md).

## Check it

1. `uv venv .venv`
2. `uv pip install --python .venv/bin/python -e ".[dev,dbt]"`
3. `. .venv/bin/activate && scripts/check_all.sh`

Optional: set `LEDGERMART_LICENSE_TEMPLATE` to the path of the license template file to run the template comparison test. The full local check and CI do not set it, so that test is skipped by default and one skipped test in the pytest summary is expected. Set the variable to run it.

The staging tests load generated synthbiz data (synthetic), run `dbt build` on DuckDB in a temporary folder and check that every model and test passes. They also plant a break (a duplicate key, an orphan key, a bad value, a null, a duplicate composite key) and check that the matching test fails. The dimension tests (tests/test_marts.py) check keys, row counts against staging, the date spine, the enforced contracts, and plant a duplicate account, a duplicate customer, a null vendor name, a bad account type and an orphan account to check that the matching test fails. The intermediate tests (tests/test_intermediate.py) check that open items tie to the AR and AP control accounts (tests/test_aging.py does the same on the facts and plants a break for each tie) and that the cash bridge ties to zero on clean data, that a dropped receipt, a shifted bank amount and an unbalanced entry show up in the matching model, and that a unit test fails when the sign logic is broken. tests/test_cash_bridge.py checks the cash bridge fact on clean data and plants a shifted bank amount, a missing reconciling item and broken copies of the fact, and checks that the cash tie fails each time.

To run the models by hand: load the raw tables with `python scripts/load_raw.py <synthbiz folder> ledgermart.duckdb`, then `dbt build --profiles-dir profiles/duckdb`. The database path comes from the environment variable `LEDGERMART_DB` and defaults to `ledgermart.duckdb`. The profile holds no credentials.

The script runs ruff, the ruff format check, mypy in strict mode on `src`, sqlfluff, `dbt --version` and pytest. The same commands are in `.github/workflows/ci.yml`.

The checks run in a fresh virtual environment (steps 1 and 2 under Check it) on one Python version. The CI workflow runs the same commands as the local check.

## Honest limits

- The project is partly built. The raw loader, the staging views, the intermediate models, the dimensions, `fct_gl_line` and `fct_trial_balance_monthly`, the income statement, the balance sheet, the open item facts, the aging reports, the cash bridge fact, the semantic layer file, the vendor snapshot, the audit schema with the test summary, the mutation tests, the property-based and golden tests and the benchmark are built; the rest is planned.
- Only DuckDB is planned to be tested. Cloud warehouse profiles are planned as documentation only.
- Data is synthetic, generated by synthbiz at the pinned commit (see DATA.md), and from one fictional company. The models are a teaching and reference design. They are not a certified chart of accounts, GAAP or IFRS guidance, or a close or compliance tool.

## Disclaimer

Decision support only. Not legal, tax, accounting or assurance advice. No guarantee of compliance.

## Contributions

Outside code contributions are not accepted. Bug reports by issue are fine.

## License

All rights reserved. You may view the code and run it to evaluate it. Commercial use needs a paid license from Mehmet Tuzunkan: https://www.linkedin.com/in/mstuzunkan
