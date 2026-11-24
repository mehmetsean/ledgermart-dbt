# Design

Status: the raw loader, the staging views, the intermediate models, the four dimensions, the general ledger line fact, the monthly trial balance, the income statement and the balance sheet are built (see README). The other facts, the aging reports and the rest are planned. This page describes the planned design.

## Problem
A reader who wants to see how a ledger is modeled in dbt has to find a small project that runs without a cloud account and checks accounting rules (planned). This project is planned to be that reference, built on synthetic data.

## Constraints
- It is planned to run on a laptop with no account, with CI on the same code path.
- Every claim in the docs is planned to have a command that checks it.
- It is planned to be small enough to read in a short session.

## Planned layers
1. Raw tables loaded by a small Python script (scripts/load_raw.py), which adds a load time and a source hash to every row.
2. Staging views, one per source table, no joins. Built: rename, cast and trim, money stays in integer cents, descriptions and generic tests on every model.
3. Intermediate tables for shared logic. Built: signed amounts (`int_journal_lines_enriched`), entry totals, month ends, open AR and AP items per month end, and the cash bridge per month end. Open items and the bridge compare dates by posting date, and keep only invoices with a non-zero open amount. Lines with an unknown account are kept with a null signed amount, so the staging relationship test is the one that flags them.
4. Marts. Built: the dimensions `dim_date`, `dim_account`, `dim_customer` and `dim_vendor`, as tables with enforced contracts and natural keys. Built: `fct_gl_line` at journal line grain, an incremental table with an enforced contract (ADR 0006). Built: `fct_trial_balance_monthly` at account by period grain, a table with an enforced contract and a full grid of accounts and months (ADR 0007). Built: `rpt_income_statement_monthly` and `rpt_balance_sheet_monthly` at account by period grain with enforced contracts (ADR 0008). Planned: the other facts and the aging reports. Facts at line grain use the posting date, facts at account by period grain use the period label (see ADR 0005).

## Checks
- Generic dbt tests on keys (built for staging, the dimensions, `fct_gl_line`, `fct_trial_balance_monthly` and the two statements).
- Singular SQL tests for accounting rules (tests/singular). Built: every journal entry balances, trial balance debits equal credits per period, the trial balance totals equal those of the general ledger line fact, no journal line has an unknown account, assets equal liabilities plus equity at each month end, and the cumulative net income on the income statement equals the balance sheet row. The AR, AP and cash rules are planned.
- Unit tests with fixed inputs for edge cases. Built for the intermediate models: credit-normal signs, period assignment, zero-amount lines, open items, overpayments and the cash bridge. Aging bucket edges are planned. Built for `dim_date`: a leap February, a close-window line, the year end and a quarter boundary. Built for `fct_gl_line`: a full run, the one period lookback, the lookback across a year end and an empty table. Built for `fct_trial_balance_monthly`: two accounts over two months, a quiet month and an account with no lines, and a close-window line across a year end. Built for the two statements: signs on the income statement, and the equity row on the balance sheet.
- Python tests that plant a break in the data and assert the matching test fails (built for staging, intermediate models and dimensions: tests/test_staging.py, tests/test_intermediate.py and tests/test_marts.py). tests/test_fct_gl_line.py compares an incremental run with a full refresh. tests/test_trial_balance.py plants a break for each trial balance test. tests/test_statements.py breaks a copy of each statement model and checks that the matching singular test fails.

## Decisions
See the records in [docs/adr](adr).
