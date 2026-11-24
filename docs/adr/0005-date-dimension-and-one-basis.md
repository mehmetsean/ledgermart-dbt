# 0005 Date dimension and one date basis

Status: accepted

## Problem
A journal line has a posting date and an accounting period label (YYYY-MM). They can differ. A line posted on 3 February can carry the period 2025-01 in a close window. Reports that mix the two bases do not tie. Facts need one clear rule, and the date dimension has to support it.

## Options
1. Posting date everywhere. Simple, but a January report would change when a close-window line is posted in February.
2. Period label everywhere. Matches how a ledger closes, but a line level view loses the real posting day.
3. Period label for facts at account by period grain, posting date for facts at line grain.

## Decision
Use option 3.

- `dim_date` has one row per calendar day, from the first day of the earliest month to the last day of the latest month in the journal. The range is taken from posting dates and period labels, so a close-window line never falls outside it.
- Facts at line grain (`fct_gl_line`, the general ledger line) join to `dim_date` on the posting date. They also keep the period label.
- Facts at account by period grain (the trial balance, the income statement and the balance sheet are built) group by the period label and join to `dim_date` on its `month_end` column, on the row where `is_month_end` is true. In `int_journal_lines_enriched` the same date is called `period_end`. These facts never use the posting date.
- The existing open item and cash bridge models compare dates as of a month end by posting, invoice, payment and receipt dates. That is an as-of rule for sub-ledgers and bank data, which have no period label. The tie to the control accounts on the posting date basis is tested. A later fact that compares the two bases has to show the close-window lines as a named difference.
- Dimension keys are the natural ids from the source. There is one source and one load, so surrogate keys would add joins and no safety.
- `dim_date` stops at the last journal month. Due dates and bank clearing dates can fall later, so they are not joined to it. Aging, which is planned, is to compare them to the month end, not to a dimension row.

## Consequences
- The date range depends on the journal. A report for a month with no lines is not in the spine.
- Two bases exist in the project, each with one stated use. The trial balance model description states the period label basis (ADR 0007). The singular tests for the balance sheet and the income statement use the period label basis too (ADR 0008).
- The unit tests for `dim_date` cover a leap February, a close-window line and the year end.
