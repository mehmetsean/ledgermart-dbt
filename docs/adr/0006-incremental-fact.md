# 0006 Incremental general ledger line

Status: accepted

## Problem
The general ledger line grows with every posted line. Rebuilding it on every run reads more rows as the journal grows. Late postings into the previous period can happen at a close, so a load that only appends the newest period would miss them.

## Options
1. Full refresh only. Simple, and it is the reference result, but every run reads every line.
2. Incremental with append only. Reads only new periods, but misses a late line in an older period.
3. Incremental by period with a lookback of one period and `delete+insert` on `line_id`. Reloads the latest period in the table and the one before it.

## Decision
Use option 3. The filter keeps lines with a period at or after one month before the latest period in the table. Rows with the same `line_id` are deleted and inserted again, so a changed line in the window is corrected. `on_schema_change` is `fail`, so a column change needs a full refresh on purpose. A full refresh is the reference result.

- A line that changes or arrives more than one period late is not picked up until a full refresh.
- A line deleted in the source stays in the table until a full refresh.
- An existing but empty table is treated as having no latest period, so the next run loads every line.
- A run after a gap of several periods loads every period from one before the latest period in the table onward, so no line after that period is missed.

## Consequences
- An incremental run is designed to read the lines of two periods plus the new ones, not the whole journal. The read volume is not measured yet.
- tests/test_fct_gl_line.py compares the incremental result with a full refresh after a new period, after a late line and after a changed amount in the window. It also checks that a line two periods back and a line deleted in the source are not touched until a full refresh, and that an emptied table is reloaded. A copy of the model without the lookback is checked to differ, so the test can see the failure.
- Four dbt unit tests fix the filter, including the year end and an empty table. They set `is_incremental` and the existing table by hand.
- The benchmark that compares incremental time with full refresh time is planned for a later change.
