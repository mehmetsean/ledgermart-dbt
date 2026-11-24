from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import ROOT, copy_project, run_dbt

WITHHELD = {
    "new_period": "period = (SELECT max(period) FROM raw.journal_lines)",
    "late_line": (
        "line_id = (SELECT min(line_id) FROM raw.journal_lines "
        "WHERE period = (SELECT min(period) FROM raw.journal_lines))"
    ),
}
SAME = "SELECT count(*) FROM (({a} EXCEPT {b}) UNION ALL ({b} EXCEPT {a}))"


def query(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def run_twice(
    db: Path, tmp_path: Path, case: str, project: Path | None = None
) -> dict[str, int]:
    where = project or ROOT
    con = duckdb.connect(str(db))
    con.execute(
        "CREATE TABLE withheld AS SELECT * FROM raw.journal_lines "
        f"WHERE {WITHHELD[case]}"
    )
    con.execute(f"DELETE FROM raw.journal_lines WHERE {WITHHELD[case]}")
    con.close()
    assert run_dbt("run", db, tmp_path, project=where)["exit"] == "0"
    before = query(db, "SELECT count(*) FROM fct_gl_line")[0][0]
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO raw.journal_lines SELECT * FROM withheld")
    con.close()
    assert run_dbt("run", db, tmp_path, project=where)["exit"] == "0"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE incremental_result AS SELECT * FROM fct_gl_line")
    con.close()
    full = run_dbt(
        "run --select fct_gl_line --full-refresh", db, tmp_path, project=where
    )
    assert full["exit"] == "0"
    diff = SAME.format(
        a="SELECT * FROM incremental_result", b="SELECT * FROM fct_gl_line"
    )
    return {
        "before": before,
        "withheld": query(db, "SELECT count(*) FROM withheld")[0][0],
        "full": query(db, "SELECT count(*) FROM fct_gl_line")[0][0],
        "incremental": query(db, "SELECT count(*) FROM incremental_result")[0][0],
        "diff": query(db, diff)[0][0],
    }


@pytest.mark.parametrize("case", sorted(WITHHELD))
def test_incremental_run_equals_full_refresh(
    fresh: Path, tmp_path: Path, case: str
) -> None:
    got = run_twice(fresh, tmp_path, case)
    assert got["withheld"] > 0
    assert got["before"] + got["withheld"] == got["full"]
    assert got["incremental"] == got["full"]
    assert got["diff"] == 0


def test_without_the_lookback_a_late_line_is_missed(
    fresh: Path, tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "fct_gl_line.sql"
    text = model.read_text(encoding="utf-8")
    old = "interval 1 month"
    assert old in text
    model.write_text(text.replace(old, "interval 0 month"), encoding="utf-8")
    got = run_twice(fresh, tmp_path, "late_line", project)
    assert got["incremental"] < got["full"]
    assert got["diff"] == got["full"] - got["incremental"]


def test_fact_matches_the_journal_and_balances(built: dict[str, Path]) -> None:
    same = SAME.format(
        a="SELECT line_id, je_id, posting_date, period, account_id, debit_cents, "
        "credit_cents FROM fct_gl_line",
        b="SELECT line_id, je_id, posting_date, period, account_id, debit_cents, "
        "credit_cents FROM stg_journal_lines",
    )
    assert query(built["db"], same) == [(0,)]
    got = query(
        built["db"],
        "SELECT count(*), sum(debit_cents) - sum(credit_cents) FROM fct_gl_line",
    )
    assert got[0][0] > 0
    assert got[0][1] == 0
