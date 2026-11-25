import csv
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import pytest

from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.second_load import NEW_VENDOR_ID, Change, make_second_load

from .dbt_helpers import failed, read_manifest, run_dbt

SNAPSHOT_TESTS = [
    "not_null_snap_vendor_dbt_valid_from",
    "not_null_snap_vendor_vendor_id",
    "unique_snap_vendor_vendor_id",
    "validity_windows_are_clean_snap_vendor_vendor_id",
]

History = dict[str, Any]


def snap_rows(db: Path) -> list[tuple[Any, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    sql = "select vendor_id, vendor_name, category, terms_days, dbt_valid_from, "
    sql += "dbt_valid_to from snap_vendor order by vendor_id, dbt_valid_from"
    out = con.execute(sql).fetchall()
    con.close()
    return out


def vendor_csv(folder: Path) -> dict[str, tuple[str, str, int]]:
    with (folder / "vendors.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return {
        r["vendor_id"]: (r["vendor_name"], r["category"], int(r["terms_days"]))
        for r in rows
    }


def snapshot_cycle(db: Path, work: Path) -> dict[str, str]:
    run_dbt("run --select stg_vendors", db, work)
    done = run_dbt("snapshot", db, work)
    assert done["exit"] == "0", done["out"]
    return run_dbt("test --select snap_vendor", db, work)


@pytest.fixture(scope="module")
def history(
    source: Path, loaded: Path, tmp_path_factory: pytest.TempPathFactory
) -> History:
    work = tmp_path_factory.mktemp("snap")
    db = work / "snap.duckdb"
    shutil.copyfile(loaded, db)
    first_tests = snapshot_cycle(db, work)
    first_rows = snap_rows(db)
    first_copy = work / "after_first.duckdb"
    shutil.copyfile(db, first_copy)
    second = work / "second"
    changes = make_second_load(source, second)
    load_raw(second, db)
    second_tests = snapshot_cycle(db, work)
    return {
        "work": work,
        "db": db,
        "first_copy": first_copy,
        "first_tests": first_tests,
        "first_rows": first_rows,
        "second_tests": second_tests,
        "second_rows": snap_rows(db),
        "changes": changes,
        "old": vendor_csv(source),
        "new": vendor_csv(second),
    }


def test_snapshot_tests_are_the_expected_four(history: History) -> None:
    manifest = read_manifest(history["work"])
    names = sorted(
        node["name"]
        for node in manifest["nodes"].values()
        if node["resource_type"] == "test"
        and node.get("attached_node", "").endswith("snap_vendor")
    )
    assert names == SNAPSHOT_TESTS
    for key in ("first_tests", "second_tests"):
        assert failed(history[key]) == []
        assert all(history[key][name] == "pass" for name in SNAPSHOT_TESTS)


def test_first_load_has_one_open_row_per_vendor(history: History) -> None:
    rows = history["first_rows"]
    assert len(history["old"]) > 3
    assert [r[0] for r in rows] == sorted(history["old"])
    assert all(r[5] is None for r in rows)
    for r in rows:
        assert (r[1], r[2], r[3]) == history["old"][r[0]]


def test_second_load_has_one_current_row_per_vendor(history: History) -> None:
    current = [r for r in history["second_rows"] if r[5] is None]
    assert sorted(r[0] for r in current) == sorted(history["new"])
    assert len({r[0] for r in current}) == len(current)
    for r in current:
        assert (r[1], r[2], r[3]) == history["new"][r[0]]


def test_changed_vendors_have_two_rows_and_the_rest_one(history: History) -> None:
    changes: list[Change] = history["changes"]
    changed = {c.vendor_id for c in changes if c.kind != "added"}
    assert len(changed) == 2
    by_id: dict[str, list[tuple[Any, ...]]] = {}
    for r in history["second_rows"]:
        by_id.setdefault(r[0], []).append(r)
    for vendor_id, rows in by_id.items():
        assert len(rows) == (2 if vendor_id in changed else 1), vendor_id
    assert len(history["second_rows"]) == len(history["old"]) + 1 + len(changed)


def test_history_rows_hold_old_and_new_values_and_touch(history: History) -> None:
    for change in history["changes"]:
        if change.kind == "added":
            continue
        old_row, new_row = [
            r for r in history["second_rows"] if r[0] == change.vendor_id
        ]
        assert (old_row[1], old_row[2], old_row[3]) == history["old"][change.vendor_id]
        assert (new_row[1], new_row[2], new_row[3]) == history["new"][change.vendor_id]
        assert old_row[5] == new_row[4]
        assert new_row[5] is None
        assert isinstance(old_row[4], datetime)
        assert old_row[4] < old_row[5]


def test_new_vendor_has_one_open_row_after_the_first_ones(history: History) -> None:
    rows = [r for r in history["second_rows"] if r[0] == NEW_VENDOR_ID]
    assert len(rows) == 1
    assert rows[0][5] is None
    first_seen = max(r[4] for r in history["first_rows"])
    assert rows[0][4] > first_seen


def test_unchanged_vendors_keep_their_first_valid_from(history: History) -> None:
    changed = {c.vendor_id for c in history["changes"]}
    first = {r[0]: r[4] for r in history["first_rows"]}
    kept = [r for r in history["second_rows"] if r[0] not in changed]
    assert len(kept) > 0
    assert all(r[4] == first[r[0]] for r in kept)


def test_a_third_run_without_a_change_adds_no_rows(
    history: History, tmp_path: Path
) -> None:
    db = tmp_path / "again.duckdb"
    shutil.copyfile(history["db"], db)
    snapshot_cycle(db, tmp_path)
    assert snap_rows(db) == history["second_rows"]


def broken(history: History, tmp_path: Path, sql: str) -> dict[str, str]:
    db = tmp_path / "broken.duckdb"
    shutil.copyfile(history["db"], db)
    con = duckdb.connect(str(db))
    con.execute(sql)
    con.close()
    return run_dbt("test --select snap_vendor", db, tmp_path)


CLOSED = (
    "dbt_valid_to is not null and vendor_id = (select min(vendor_id) from snap_vendor "
)
CLOSED += "where dbt_valid_to is not null)"


def test_two_current_rows_fail_the_unique_test(
    history: History, tmp_path: Path
) -> None:
    sql = f"update snap_vendor set dbt_valid_to = null where {CLOSED}"
    results = broken(history, tmp_path, sql)
    assert failed(results) == [
        "unique_snap_vendor_vendor_id",
        "validity_windows_are_clean_snap_vendor_vendor_id",
    ]


def test_overlapping_windows_fail_the_validity_test(
    history: History, tmp_path: Path
) -> None:
    sql = "update snap_vendor set dbt_valid_to = dbt_valid_to + interval 1 hour "
    sql += f"where {CLOSED}"
    results = broken(history, tmp_path, sql)
    assert failed(results) == ["validity_windows_are_clean_snap_vendor_vendor_id"]


def test_a_gap_between_windows_fails_the_validity_test(
    history: History, tmp_path: Path
) -> None:
    sql = "update snap_vendor set dbt_valid_to = dbt_valid_to - interval 1 hour "
    sql += f"where {CLOSED}"
    results = broken(history, tmp_path, sql)
    assert failed(results) == ["validity_windows_are_clean_snap_vendor_vendor_id"]


def test_a_closed_last_row_fails_the_validity_test(
    history: History, tmp_path: Path
) -> None:
    sql = "update snap_vendor set dbt_valid_to = dbt_valid_from + interval 1 hour "
    sql += "where dbt_valid_to is null and vendor_id = 'V-9001'"
    results = broken(history, tmp_path, sql)
    assert failed(results) == ["validity_windows_are_clean_snap_vendor_vendor_id"]


def test_first_load_alone_passes_every_snapshot_test(
    history: History, tmp_path: Path
) -> None:
    db = tmp_path / "first.duckdb"
    shutil.copyfile(history["first_copy"], db)
    results = run_dbt("test --select snap_vendor", db, tmp_path)
    assert failed(results) == []
    assert all(results[name] == "pass" for name in SNAPSHOT_TESTS)


def test_a_category_only_change_adds_a_row(history: History, tmp_path: Path) -> None:
    db = tmp_path / "category.duckdb"
    shutil.copyfile(history["db"], db)
    vendor = "V-0003"
    before = [r for r in history["second_rows"] if r[0] == vendor]
    assert len(before) == 1
    con = duckdb.connect(str(db))
    con.execute(
        "update raw.vendors set category = 'Invented Category' where vendor_id = ?",
        [vendor],
    )
    con.close()
    results = snapshot_cycle(db, tmp_path)
    assert failed(results) == []
    rows = [r for r in snap_rows(db) if r[0] == vendor]
    assert len(rows) == 2
    assert rows[0][2] == before[0][2]
    assert rows[1][2] == "Invented Category"
    assert (rows[1][1], rows[1][3]) == (before[0][1], before[0][3])
    assert rows[0][5] == rows[1][4]
    assert rows[1][5] is None


def test_a_null_key_fails_the_not_null_test(history: History, tmp_path: Path) -> None:
    sql = "update snap_vendor set vendor_id = null where vendor_id = 'V-0003'"
    results = broken(history, tmp_path, sql)
    assert failed(results) == ["not_null_snap_vendor_vendor_id"]


def test_a_null_valid_from_fails_the_not_null_test(
    history: History, tmp_path: Path
) -> None:
    sql = "update snap_vendor set dbt_valid_from = null where vendor_id = 'V-0003'"
    results = broken(history, tmp_path, sql)
    assert failed(results) == ["not_null_snap_vendor_dbt_valid_from"]
