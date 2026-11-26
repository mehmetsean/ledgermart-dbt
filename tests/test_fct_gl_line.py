import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from ledgermart_dbt.loader import load_raw

from .dbt_helpers import ROOT, copy_project, run_dbt

LATEST = "(SELECT max(period) FROM raw.journal_lines)"
EARLIEST = "(SELECT min(period) FROM raw.journal_lines)"
FIRST_LINE = "(SELECT min(line_id) FROM raw.journal_lines WHERE period = {period})"
SAME = "SELECT count(*) FROM (({a} EXCEPT {b}) UNION ALL ({b} EXCEPT {a}))"


@pytest.fixture(scope="module")
def three_months(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("synthbiz3")
    command = [sys.executable, "-P", "-m", "synthbiz", "generate", "--seed", "1"]
    command += ["--months", "3", "--size", "small", "--out", str(folder)]
    subprocess.run(command, check=True, capture_output=True)
    db = folder / "base.duckdb"
    load_raw(folder, db)
    return db


@pytest.fixture
def fresh3(three_months: Path, tmp_path: Path) -> Path:
    db = tmp_path / "work3.duckdb"
    shutil.copyfile(three_months, db)
    return db


def query(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def execute(db: Path, *statements: str) -> None:
    con = duckdb.connect(str(db))
    for sql in statements:
        con.execute(sql)
    con.close()


def count(db: Path, table: str) -> int:
    return int(query(db, f"SELECT count(*) FROM {table}")[0][0])  # type: ignore[call-overload]


def dbt_ok(command: str, db: Path, tmp_path: Path, project: Path = ROOT) -> None:
    assert run_dbt(command, db, tmp_path, project=project)["exit"] == "0"


def compare(
    db: Path,
    tmp_path: Path,
    hold: str,
    change: str | None = None,
    project: Path = ROOT,
) -> dict[str, int]:
    execute(
        db,
        f"CREATE TABLE withheld AS SELECT * FROM raw.journal_lines WHERE {hold}",
        f"DELETE FROM raw.journal_lines WHERE {hold}",
    )
    dbt_ok("run", db, tmp_path, project)
    before = count(db, "fct_gl_line")
    execute(db, "INSERT INTO raw.journal_lines SELECT * FROM withheld")
    if change:
        execute(db, change)
    dbt_ok("run", db, tmp_path, project)
    execute(db, "CREATE TABLE incremental_result AS SELECT * FROM fct_gl_line")
    dbt_ok("run --select fct_gl_line --full-refresh", db, tmp_path, project)
    diff = SAME.format(
        a="SELECT * FROM incremental_result", b="SELECT * FROM fct_gl_line"
    )
    return {
        "before": before,
        "withheld": count(db, "withheld"),
        "full": count(db, "fct_gl_line"),
        "incremental": count(db, "incremental_result"),
        "diff": int(query(db, diff)[0][0]),  # type: ignore[call-overload]
    }


def test_new_period_equals_full_refresh(fresh: Path, tmp_path: Path) -> None:
    got = compare(fresh, tmp_path, f"period = {LATEST}")
    assert got["withheld"] > 0
    assert got["before"] + got["withheld"] == got["full"]
    assert got["incremental"] == got["full"]
    assert got["diff"] == 0


def test_late_line_in_the_previous_period_equals_full_refresh(
    fresh: Path, tmp_path: Path
) -> None:
    got = compare(fresh, tmp_path, f"line_id = {FIRST_LINE.format(period=EARLIEST)}")
    assert got["withheld"] == 1
    assert got["incremental"] == got["full"]
    assert got["diff"] == 0


def test_changed_amount_in_the_window_is_corrected(fresh: Path, tmp_path: Path) -> None:
    dbt_ok("run", fresh, tmp_path)
    line = f"(SELECT min(line_id) FROM raw.journal_lines WHERE period = {LATEST})"
    old = query(fresh, f"SELECT debit_cents FROM fct_gl_line WHERE line_id = {line}")
    execute(
        fresh,
        f"UPDATE raw.journal_lines SET debit_cents = debit_cents + 100 "
        f"WHERE line_id = {line}",
    )
    dbt_ok("run", fresh, tmp_path)
    new = query(fresh, f"SELECT debit_cents FROM fct_gl_line WHERE line_id = {line}")
    assert new[0][0] == old[0][0] + 100  # type: ignore[operator]
    execute(fresh, "CREATE TABLE incremental_result AS SELECT * FROM fct_gl_line")
    dbt_ok("run --select fct_gl_line --full-refresh", fresh, tmp_path)
    diff = SAME.format(
        a="SELECT * FROM incremental_result", b="SELECT * FROM fct_gl_line"
    )
    assert query(fresh, diff) == [(0,)]


def test_line_two_periods_back_is_ignored_until_full_refresh(
    fresh3: Path, tmp_path: Path
) -> None:
    hold = f"line_id = {FIRST_LINE.format(period=EARLIEST)}"
    got = compare(fresh3, tmp_path, hold)
    assert got["withheld"] == 1
    assert got["incremental"] == got["full"] - 1
    assert got["diff"] == 1


def test_source_deleted_line_stays_until_full_refresh(
    fresh: Path, tmp_path: Path
) -> None:
    dbt_ok("run", fresh, tmp_path)
    line = f"(SELECT min(line_id) FROM raw.journal_lines WHERE period = {LATEST})"
    gone = str(query(fresh, f"SELECT {line}")[0][0])
    execute(fresh, f"DELETE FROM raw.journal_lines WHERE line_id = '{gone}'")
    dbt_ok("run", fresh, tmp_path)
    kept = f"SELECT count(*) FROM fct_gl_line WHERE line_id = '{gone}'"
    assert query(fresh, kept) == [(1,)]
    dbt_ok("run --select fct_gl_line --full-refresh", fresh, tmp_path)
    assert query(fresh, kept) == [(0,)]


def test_emptied_table_is_reloaded_by_the_next_run(fresh: Path, tmp_path: Path) -> None:
    dbt_ok("run", fresh, tmp_path)
    want = count(fresh, "fct_gl_line")
    assert want > 0
    execute(fresh, "DELETE FROM fct_gl_line")
    dbt_ok("run --select fct_gl_line", fresh, tmp_path)
    assert count(fresh, "fct_gl_line") == want


def test_without_the_lookback_a_late_line_is_missed(
    fresh: Path, tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "fct_gl_line.sql"
    text = model.read_text(encoding="utf-8")
    old = "interval 1 month"
    assert old in text
    model.write_text(text.replace(old, "interval 0 month"), encoding="utf-8")
    hold = f"line_id = {FIRST_LINE.format(period=EARLIEST)}"
    got = compare(fresh, tmp_path, hold, project=project)
    assert got["incremental"] < got["full"]
    assert got["diff"] == got["full"] - got["incremental"]


def test_fact_matches_the_journal_and_balances(built: dict[str, Path]) -> None:
    db = built["db"]
    cols = "line_id, je_id, posting_date, period, account_id, debit_cents, credit_cents"
    same = SAME.format(
        a=f"SELECT {cols} FROM fct_gl_line",
        b=f"SELECT {cols} FROM stg_journal_lines",
    )
    assert query(db, same) == [(0,)]
    got = query(
        db,
        "SELECT count(*), sum(debit_cents), sum(credit_cents) FROM fct_gl_line",
    )
    raw = query(
        db,
        "SELECT count(*), sum(debit_cents), sum(credit_cents) FROM raw.journal_lines",
    )
    assert got == raw
    assert got[0][0] > 0
    assert got[0][1] == got[0][2]
    wrong = query(
        db,
        "SELECT count(*) FROM fct_gl_line f JOIN dim_account a USING (account_id) "
        "WHERE f.signed_amount_cents <> CASE a.normal_balance "
        "WHEN 'DEBIT' THEN f.debit_cents - f.credit_cents "
        "ELSE f.credit_cents - f.debit_cents END",
    )
    assert wrong == [(0,)]
