# 0012 Vendor snapshot and an invented second load

Status: accepted

## Problem
`dim_vendor` shows the vendor master of the latest load only. A vendor that is renamed or gets new payment terms overwrites the old value, so a reader cannot see what was true before. The synthetic data comes as one load, so a snapshot has no history to record unless a second load exists.

## Options
1. Leave `dim_vendor` as it is. No new model, but there is no history.
2. Add a type 2 dimension built by hand in SQL. Full control, but the close and open logic for each row is written and tested here.
3. Use a dbt snapshot with the check strategy on the vendor columns, and add a script that makes a second load with a few invented changes on a copy of the data.
4. Use the timestamp strategy. It needs a reliable updated time in the source. The vendor file has none, and `loaded_at` changes on every load for every vendor.

## Decision
Use option 3.

- `snapshots/snap_vendor.yml` reads `stg_vendors` with `unique_key: vendor_id`, `strategy: check` and `check_cols: [vendor_name, category, terms_days]`. The columns `loaded_at` and `source_sha256` are not checked, because they change on every load. dbt-core 1.12.8 with dbt-duckdb 1.11.1 writes `snap_vendor` in the main schema, with `dbt_valid_from` and `dbt_valid_to`. A row is current while `dbt_valid_to` is null.
- `dim_vendor` is not changed. It stays the current view of the vendor master and reads staging. The snapshot is a separate table.
- `scripts/make_second_load.py <synthbiz folder> <new folder>` copies a synthbiz folder and changes `vendors.csv`: the first vendor gets the suffix " Group" on its name, the second gets 15 more days of terms, and one vendor, V-9001, is added. The manifest hash of `vendors.csv` is updated, the manifest gets `invented_second_load: true` and a note file says the changes are invented. The source folder is not touched, symlinks are copied as links (a source `vendors.csv`, `manifest.json` or note file that is a symlink is refused, so the script never writes through a link), a destination that exists (a dangling symlink too) is refused, and a destination that is left half written by an error is removed. The copy loads with the normal loader, so the loader checks apply to it as well.
- Every change is invented and is marked as synthetic in DATA.md. Real vendor changes are not modeled.
- Tests on the snapshot: `unique` on `vendor_id` where `dbt_valid_to` is null (one current row per vendor), `not_null` on the key and on `dbt_valid_from`, and a generic test `validity_windows_are_clean` (macros). It fails when a row's `dbt_valid_to` differs from the `dbt_valid_from` of the next row of the same vendor (an overlap or a gap), or when the last row of a vendor is closed.
- tests/test_snapshots.py runs the first load, the snapshot, the second load and the snapshot again, then checks against the CSV files: one current row per vendor, two rows for each changed vendor with the old and the new values, one row for each unchanged vendor and for the new vendor, unchanged `dbt_valid_from` for the vendors that did not change, and no new rows on a third run. A change of the category alone adds a row, so the category is in `check_cols`. It also breaks a copy of the snapshot table six ways (two current rows, an overlap, a gap, a closed last row, a null key, a null `dbt_valid_from`) and checks that the matching test fails.

## Complexity
The check strategy compares every checked column of every vendor with the current snapshot row. With V vendors that is one join and one hash comparison over V rows, O(V) per run. Not measured.

## Consequences
- History only exists from the first snapshot run on. A change that happens between two runs is seen as one change, and a value that changes and changes back between runs is not seen.
- A vendor that disappears from the source keeps its open row, because the snapshot does not set `invalidate_hard_deletes`.
- The staging view has to exist before `dbt snapshot` runs. The test run builds `stg_vendors` first.
- Only the vendor master is snapshotted. A customer snapshot is not built.
- `dbt_valid_from` is the time of the dbt run, not the time of the change in the source.
