# 0008 Income statement and balance sheet

Status: accepted

## Problem
The monthly trial balance (ADR 0007) is in net debit with no year end close. A reader of financial statements expects natural signs, and a balance sheet that balances.

## Options
1. Read `fct_gl_line` again for each statement. Simple, but repeats the period grouping that the trial balance already holds.
2. Build both statements on `fct_trial_balance_monthly`, one row per account and period.
3. Build wide statements with one column per section. Easy to read, but harder to test and to join.

## Decision
Use option 2 with long tables.

- `rpt_income_statement_monthly` holds revenue and expense accounts. Revenue is credits minus debits and expenses are debits minus credits, so net income of a period is revenue minus expenses.
- `rpt_balance_sheet_monthly` holds balance sheet accounts at each month end. Assets are net debit. Liabilities and equity are net credit. One extra row per period, `NET_INCOME_TO_DATE`, is the cumulative net income in equity. Without it the sheet does not balance, because there is no year end close.
- Both use the period label, as in ADR 0005.

## Consequences
- Two singular tests: assets equal liabilities plus equity in each period, and the cumulative net income of the income statement equals the `NET_INCOME_TO_DATE` row.
- Two dbt unit tests hold values worked out by hand: signs on the income statement, and the equity row over two months on the balance sheet.
- The balance sheet treats every account that is not an asset as credit natural. The chart has the five account types in the accepted_values test on dim_account.account_type. A chart with contra accounts would need a different rule.
- Both reports keep the grain account by period, so a wide layout is a presentation step and not part of the models.
