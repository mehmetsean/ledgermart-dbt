# 0009 Open item facts and aging reports

Status: accepted

## Problem
The intermediate models hold open AR and AP invoices at each month end. A reader of the ledger needs them as facts with an aging bucket, a report by bucket, and a check that the open items add up to the AR and AP control accounts in the general ledger.

## Options
1. Put the bucket in the report only. Short, but the invoice rows have no bucket to filter or test.
2. Add the bucket to a fact at grain open invoice at month end, and build one report per side on that fact.
3. Build a single report for AR and AP with a side column. Fewer models, but the two sides have different parties and different contract columns.

## Decision
Use option 2.

- `fct_ar_open_item` and `fct_ap_open_item` read `int_ar_open_items` and `int_ap_open_items` and add `days_past_due` (month end minus due date) and `aging_bucket`. Grain is month end by invoice.
- Buckets by days past due: CURRENT for 0 or less, DAYS_1_30, DAYS_31_60, DAYS_61_90, OVER_90 for 91 or more. A null due date gives NO_DUE_DATE and null days. Bucket edges are inclusive at the upper end, so 30 is in DAYS_1_30 and 31 is in DAYS_31_60.
- The `not_null` tests on `due_date` in `stg_ar_invoices` and `stg_ap_invoices` have severity warn, so a full `dbt build` flags a missing due date in the test results, `dq_test_summary` and `dq_failures`, and still builds the invoice into NO_DUE_DATE. With severity error, dbt build skips the models that depend on the failing test, so no invoice reaches this bucket. Before this change both tests had severity error (see `git show b3b364f:models/staging/_staging.yml`).
- The due date is compared with the month end as a posting date, not with a dimension row (ADR 0005).
- An overpaid invoice keeps its row with a negative open amount and its bucket, so a credit balance stays visible and the control account tie holds.
- `rpt_ar_aging` and `rpt_ap_aging` have one row per month end and bucket, with the invoice count and the open amount. All six buckets appear at every month end, with zeros, so a report reader never has to fill gaps.
- The bucket case expression is written in each fact model and not in a macro, because sqlfluff in this repo does not resolve macros.

## Complexity
With I open item rows over all month ends, each fact is one projection, O(I). Each report is one hash aggregate over the fact plus a cross join of P month ends with 6 buckets, so O(I + 6 P).

## Consequences
- Four singular tests: the AR open items equal the AR control account balance at each month end, the same for AP, and the report totals equal the fact totals for each side. The control account balance is the sum of signed journal lines with a posting date up to the month end and the role AR_CONTROL or AP_CONTROL, from `int_journal_lines_enriched`.
- Planted break tests in tests/test_aging.py check each test: a deleted receipt or payment and a changed invoice amount in the raw data fail the control tie, and a broken copy of a fact or a report fails the tie it feeds.
- Six dbt unit tests in marts plus two in intermediate hold values worked out by hand: bucket edges for each side, the report sums with a credit balance, an empty fact for each side, plus an early receipt and an early payment on the intermediate models.
- Bucket totals in `rpt_ar_aging` and `rpt_ap_aging` are net of credit balances: an overpaid invoice reduces its bucket, and `invoice_count` still counts it.
- A receipt dated before its invoice is counted once the invoice exists, so a prepayment appears as a reduced open amount and not as a credit.
- Aging is by due date. Aging by invoice date is not built.
- `test_null_due_date_warns_and_reaches_the_no_due_date_bucket` in tests/test_aging.py sets one raw due date to null for each side, runs a full `dbt build`, and checks that the build passes, the staging test warns and shows as a warn in `dq_test_summary` with the null row in `dq_failures`, every month end row of that invoice lands in NO_DUE_DATE with null days, and the report counts it.
