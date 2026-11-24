# 0007 Monthly trial balance

Status: accepted

## Problem
A trial balance lists every account with its opening balance, the debits and credits of the period and its closing balance. It has to tie to the journal, show an account that has no lines in a month, and use one date basis (ADR 0005).

## Options
1. Only the account and period pairs that have lines. Smaller, but a quiet month has no row, so a balance sheet that reads it needs a gap fill.
2. A full grid of every account and every month, with zero rows where nothing happened.
3. A running balance computed at read time from `fct_gl_line`. No new table, but every report repeats the window logic.

## Decision
Use option 2. `fct_trial_balance_monthly` has one row for every account in `dim_account` and every month end in `dim_date`. Lines are grouped by the period label and `period_end` is the month end of that label, so the table never uses the posting date.

- Balances are net debit in integer cents: a debit balance is positive and a credit balance is negative. One sign rule keeps the table additive, so the sum over all accounts is zero.
- The opening balance is the sum of all earlier periods since the first journal month. There is no year end close, so revenue and expense accounts keep their balance across a year end. A report that needs a reset is to do it on top of this table.
- A line with an account that is not in `dim_account` is not in the table. The singular test `assert_no_line_has_an_unknown_account` flags it, and a planted unknown account in tests/test_trial_balance.py shows that the table sums then differ from the journal sums. The match test below also fails in that case.
- Period labels are in YYYY-MM form, so sorting them as text sorts them by month. The opening balance window and the previous period logic rely on that.
- The grid size is accounts times months. The window sum sorts by period inside each account, so it is O(A P log P) for A accounts and P periods.

## Consequences
- Four singular tests in tests/singular check the rules: every entry balances, the trial balance has equal debits and credits and zero opening and closing sums in each period, its debits and credits per period equal those of `fct_gl_line` (this catches a dropped period), and no line has an unknown account.
- tests/test_trial_balance.py plants a data break for the entry and account tests and breaks a copy of the model for the balance and match tests, and checks that each one fails.
- Three dbt unit tests hold values worked out by hand: two accounts over two months, a quiet month and an account with no lines, and a close-window line across a year end.
- The grid repeats a zero row for every idle account and month. The row count and run time on a large journal are not measured here.
