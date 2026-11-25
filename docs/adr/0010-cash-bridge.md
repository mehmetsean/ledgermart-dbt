# 0010 Cash bridge fact

Status: accepted

## Problem
`int_cash_bank_bridge` compares GL cash with the bank balance plus the reconciling items at each month end, but it is an intermediate table. A reader of the ledger needs a fact with a contract and a clear yes or no per month, and a test that fails when cash does not tie.

## Options
1. Add a test on the intermediate model only. No new model, but the mart layer has no cash rule, and the column types have no contract.
2. Add a fact at grain month end with a contract, a boolean `ties_to_bank`, and one singular test on it.
3. Add a row per bank transaction. More detail, but the bridge is a month end comparison and reconciling items are listed by month end, so the detail has no ledger side to compare with.

## Decision
Use option 2.

- `fct_cash_bridge_monthly` reads `int_cash_bank_bridge` and keeps its columns: `month_end`, `gl_cash_cents`, `bank_balance_cents`, `reconciling_item_count`, `reconciling_cents` and `difference_cents`. Money and counts are cast to bigint.
- `ties_to_bank` is true when `difference_cents` is 0. A difference of 1 cent or minus 1 cent is false.
- `month_end` is unique, not null and has a relationships test to `dim_date.month_end`. Dates compare by posting date, as in the intermediate model (ADR 0005).
- One singular test, `assert_gl_cash_ties_to_bank_plus_reconciling_items`, returns a row for a month end when GL cash differs from the bank balance plus the reconciling items, when `ties_to_bank` disagrees with that comparison, or when GL cash differs from the closing of the CASH accounts in `fct_trial_balance_monthly`. A month end with no trial balance row counts as zero.
- The trial balance side groups by the period label, and the bridge groups by the posting date. tests/test_cash_bridge.py checks that the two agree on the generated data. A cash line posted in a close window has no test.
- The tie test is not a generic test on `ties_to_bank`, so that a break fails one named test.

## Complexity
The fact is one projection of P month end rows, O(P). The singular test is one join of P bridge rows with the trial balance rows of the CASH accounts, O(P) with a hash join after one aggregate over the A cash account rows per period.

## Consequences
- A bank amount that is off by one cent fails the cash test and nothing else. A missing reconciling item does the same.
- A change to a trial balance copy that touches a cash account also fails the cash test, so tests/test_trial_balance.py lists it next to the trial balance tests.
- Planted break tests in tests/test_cash_bridge.py check a shifted bank amount, a deleted reconciling item, a fact shifted on both sides (the trial balance clause) and a fact with a wrong flag (the flag clause).
- Two dbt unit tests hold values worked out by hand: a tie with a reconciling item, and a break of plus one and minus one cent.
- The bridge says nothing about which bank transaction is missing.
