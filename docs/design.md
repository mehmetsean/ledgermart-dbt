# Design

Status: the raw loader, the staging views, the intermediate models, the four dimensions, the general ledger line fact, the monthly trial balance, the income statement, the balance sheet, the open item facts, the aging reports, the cash bridge fact, the semantic layer file, the vendor snapshot with an invented second load, the dq_failures schema with the test summary, the mutation tests, the property-based and golden tests, the benchmark, the static docs site, the local pipeline runner, the slim CI script, the dbt exposure, the doc blocks, one dbt_utils test and the Snowflake and Databricks profile files (never run on a real service) are built (see README). Parts of the first plan that are not built are listed under Honest limits in the README.

## Problem
A reader who wants to see how a ledger is modeled in dbt needs a small project that runs without a cloud account and checks accounting rules. This project is built for that, on synthetic data.

## Constraints
- It runs on a laptop with no account, and CI runs the same check commands.
- The aim is a command that checks each claim in the docs.
- The aim is a project small enough to read in a short session.

## Layers
1. Raw tables loaded by a small Python script (scripts/load_raw.py), which adds a load time and a source hash to every row.
2. Staging views, one per source table, no joins. Built: rename, cast and trim, money stays in integer cents, descriptions and generic tests on every model.
3. Intermediate tables for shared logic. Built: signed amounts (`int_journal_lines_enriched`), entry totals, month ends, open AR and AP items per month end, and the cash bridge per month end. Open items and the bridge compare dates by posting date, and keep only invoices with a non-zero open amount. Lines with an unknown account are kept with a null signed amount, so the staging relationship test is the one that flags them.
4. Marts. Built: the dimensions `dim_date`, `dim_account`, `dim_customer` and `dim_vendor`, as tables with enforced contracts and natural keys. Built: `fct_gl_line` at journal line grain, an incremental table with an enforced contract (ADR 0006). Built: `fct_trial_balance_monthly` at account by period grain, a table with an enforced contract and a full grid of accounts and months (ADR 0007). Built: `rpt_income_statement_monthly` and `rpt_balance_sheet_monthly` at account by period grain with enforced contracts (ADR 0008). Built: `fct_ar_open_item` and `fct_ap_open_item` at grain open invoice at month end with an aging bucket, and `rpt_ar_aging` and `rpt_ap_aging` at grain month end by bucket, all with enforced contracts (ADR 0009). Built: `fct_cash_bridge_monthly` at grain month end with an enforced contract (ADR 0010). Built: a semantic layer file with five semantic models and eight metrics over the marts, with `dim_date` as the time spine (ADR 0011). Built: a vendor snapshot `snap_vendor` (check strategy, one row per vendor and version) and a script for an invented second load on a copy of the data (ADR 0012); `dim_vendor` still shows the current load. Built: two model versions of `dim_customer`, where v2 renames `terms_days` to `payment_terms_days` (ADR 0019). Facts at line grain use the posting date, facts at account by period grain use the period label (see ADR 0005).

## Checks
- Generic dbt tests on keys (built for staging, the dimensions, `fct_gl_line`, `fct_trial_balance_monthly` and the two statements).
- Singular SQL tests for accounting rules (tests/singular). Built: every journal entry balances, trial balance debits equal credits per period, the trial balance totals equal those of the general ledger line fact, no journal line has an unknown account, assets equal liabilities plus equity at each month end, the cumulative net income on the income statement equals the balance sheet row, the AR and AP open items equal their control accounts at each month end, each aging report equals its fact, and GL cash equals the bank balance plus the reconciling items and the trial balance closing of the CASH accounts at each month end.
- Unit tests with fixed inputs for edge cases. Built for the intermediate models: credit-normal signs, period assignment, zero-amount lines, open items, overpayments and the cash bridge. Built for the open item facts and aging reports: bucket edges at 0, 30, 31, 60, 61 and 90 days, an overpayment, a null due date, report sums with a credit balance and an empty fact (six unit tests in marts, plus two in intermediate for an early receipt and an early payment). Built for `fct_cash_bridge_monthly`: a tie and a one-cent break (two unit tests in marts). Bucket totals in the aging reports are net of credit balances: an overpaid invoice reduces its bucket and `invoice_count` still counts it. Built for the intermediate models: an early receipt and an early payment. Built for `dim_date`: a leap February, a close-window line, the year end and a quarter boundary. Built for `fct_gl_line`: a full run, the one period lookback, the lookback across a year end and an empty table. Built for `fct_trial_balance_monthly`: two accounts over two months, a quiet month and an account with no lines, and a close-window line across a year end. Built for the two statements: signs on the income statement, and the equity row on the balance sheet.
- Python tests that plant a break in the data and assert the matching test fails (built for staging, intermediate models and dimensions: tests/test_staging.py, tests/test_intermediate.py and tests/test_marts.py). tests/test_fct_gl_line.py compares an incremental run with a full refresh. tests/test_trial_balance.py plants a break for each trial balance test. tests/test_statements.py breaks a copy of each statement model and checks that the matching singular test fails. tests/test_aging.py plants a break for each AR and AP tie. tests/test_cash_bridge.py plants a break for the cash tie. tests/test_semantic_layer.py compares each metric with plain SQL on the reports, queries three groupings, and plants five breaks in the layer. tests/test_snapshots.py runs the first load, the snapshot, the invented second load and the snapshot again, and breaks a copy of the snapshot table six ways.

## Package, exposure and doc blocks
`packages.yml` pins dbt_utils, used by one row count test on `stg_journal_lines`. Run `dbt deps` before building: it downloads the package, and without it dbt stops. models/docs.md holds doc blocks, and the exposure `finance_dashboard` names the report models.

## Docs site
`scripts/build_site.py` runs the whole chain once and writes `site/`: three plain HTML pages, one CSS file with the design tokens, and the dbt docs as one file. `src/ledgermart_dbt/site.py` reads the numbers from the built DuckDB file, so no number is typed in a page (ADR 0016).

## Local runner
`scripts/run_pipeline.py` runs six steps in a fixed order, from synthetic data to the docs site, and stops at the first failure (ADR 0017, [orchestration.md](orchestration.md)). No scheduler was run.

## Slim CI
`scripts/slim_ci.py` copies the production database into its output folder and builds the changed models and their children on that copy, with the production manifest in a local state folder, and runs their tests (ADR 0018, [ci.md](ci.md)).

## Profiles
DuckDB is the tested profile. The Snowflake and Databricks files were never run on a real service ([profiles.md](profiles.md)).

## Decisions
See the records in [docs/adr](adr).
